"""秘境结算识别，不把其他弹窗或未知画面当成可关闭结算。"""
from functools import lru_cache

import cv2
import numpy as np

from naruto_daily.common.visual import VisualError, _decode_gray_png, bundled_template, is_memory_error
from .hud import battle_cue


@lru_cache(maxsize=1)
def _reward_title():
    source = _decode_gray_png(bundled_template('secret_reward_overlay.png').read_bytes())
    return cv2.resize(source, (225, 56), interpolation=cv2.INTER_AREA)


def reward_under_lightning(gray) -> bool:
    """落雷倒计时有时盖住奖励标题中间。左右两端必须同时看到「恭」和「得」。"""
    if gray is None or battle_cue(gray, '雷霆秘境') not in ('countdown', 'lightning'):
        return False
    title = _reward_title()
    for offset in (0, 190):
        letter = title[5:50, offset:offset+35]
        region = gray[104:155, 364+offset:405+offset]
        if cv2.matchTemplate(region, letter, cv2.TM_CCOEFF_NORMED).max() < .77:
            return False
    return True


@lru_cache(maxsize=1)
def _failure_templates():
    try:
        data = bundled_template('secret_poison_failure.png').read_bytes()
    except OSError:
        return ()
    source = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
    if source is None:
        return ()
    # 「失败」两边露出的战场背景会随地图变色，取中间的固定笔画。放大动画也要及时停手。
    return tuple(cv2.resize(source[:, 62:265], None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
                 for scale in (1., .92, .96, .9, 1.04, 1.1))


@lru_cache(maxsize=1)
def _growing_failure_words():
    templates = _failure_templates()
    if not templates:
        return ()
    # 笔画模板宽度以 1200 为基准，战斗观察图宽 960。放大时字样下沿基本不动。
    words = []
    # 首帧的「失败」有时只有十几像素宽。小字相差一两个像素就会错过笔画。
    for percent in (*range(25, 101, 5), *range(9, 25)):
        scale = percent / 100
        word = cv2.resize(templates[0], None, fx=.8*scale, fy=.8*scale, interpolation=cv2.INTER_AREA)
        h, w = word.shape
        x, y = 480-round(4*scale)-w//2, 270-round(64*scale)-h//2
        words.append((np.s_[y-4:y+h+4, x-5:x+w+5], word))
    return tuple(words)


def failure_animation_pending(gray) -> bool:
    """暂停键变暗且失败字样正在放大，只暂停出招，不能据此结算或点击。"""
    if gray is None or gray[10:41, 915:952].max() >= 190:
        return False
    return any(cv2.matchTemplate(gray[region], word, cv2.TM_CCOEFF_NORMED).max() >= .80
               for region, word in _growing_failure_words())


def secret_failure_visible(png: bytes) -> bool:
    """按16:9画面归一化，确认中央失败字样；解码或匹配不确定时不授权点击。"""
    if not isinstance(png, (bytes, bytearray)) or not png:
        return False
    try:
        screen = _decode_gray_png(png)
        height, width = screen.shape
        if height < 270 or abs(width / height - 16 / 9) > .04:
            return False
        if (width, height) == (1920, 1080):
            # 失败字样围绕画面中上部放大。按 5/8 原比例只缩放中央区域，
            # 对应 1200×675 上的 x=400..800、y=130..380，保留动画偏移余量。
            region = cv2.resize(screen[208:608, 640:1280], (400, 250), interpolation=cv2.INTER_AREA)
        else:
            screen = cv2.resize(screen, (1200, 675), interpolation=cv2.INTER_AREA)
            region = screen[120:407, 285:895]
        return any(cv2.minMaxLoc(cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED))[1] >= .84
                   for template in _failure_templates())
    except (VisualError, cv2.error, ValueError) as exc:
        if is_memory_error(exc):
            raise
        return False
