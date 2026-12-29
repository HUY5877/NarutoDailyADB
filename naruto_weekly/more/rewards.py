"""先收取屏幕上的奖励，再把同一周、同一次检查的 21 档已领章按分值去重。"""
import logging

import cv2 as cv
import numpy as np

from naruto_daily.common.visual import VisualError
from .rules import period
from .vision import best, classify, markers


LOGGER = logging.getLogger('naruto_daily')
TIERS = frozenset(range(100, 2101, 100))
TIER_LABELS = tuple(f'tier_{n}' for n in range(1, 21))
DISMISS = (1800, 525)  # 任务面板之外的空白，不点宝箱或右上角退出


def weekly(frame):
    # 顶部可能被全服横幅遮住。挑战标签和左下角积分必须在前景。
    return bool(frame.find('challenge') and frame.find('points'))


def full(frame):
    return bool(frame.find('full', threshold=.95))


def partial(frame):
    """积分字体按数字宽度缩放。分子被遮挡或看不清分母时，不能推断为未满。"""
    area = frame.gray[890:950, 433:590]
    suffix = markers()['full'][2][:, 89:]  # /2100
    visible = any(best(area, cv.resize(suffix, None, fx=k, fy=k))[0] > .85
                  for k in (.90, .95, 1., 1.06, 1.12))
    gold = cv.inRange(frame.bgr[897:944, 409:436], (0, 145, 210), (110, 255, 255))
    return visible and cv.countNonZero(gold) > 60 and not frame.find('full', threshold=.90)


def _lit(patch):
    return cv.countNonZero(cv.inRange(patch, (0, 182, 240), (109, 255, 255))) > 380


def claimable(frame):
    if not weekly(frame):
        return None
    if full(frame) and _lit(frame.bgr[865:960, 1555:1655]):
        return 1600, 920
    point = frame.find('glow', (668, 875, 1458, 956), threshold=.72)
    if point:
        x, y = point
        if _lit(frame.bgr[y-51:y+23, x-42:x+42]):
            return point


def stamps(frame):
    """固定的 2100 大箱单独识别。小箱必须同时认出印章和下方分值。"""
    if not weekly(frame):
        return {}
    seen = {2100: 1600} if frame.find('last_stamp') else {}
    stamp = markers()['stamp'][2]
    scores = cv.matchTemplate(frame.gray[846:988, 652:1502], stamp, cv.TM_CCOEFF_NORMED)
    peaks = (scores == cv.dilate(scores, np.ones((21, 39), np.uint8))) & (scores > .82)
    for offset in np.where(peaks)[1]:
        x = int(offset) + 652 + stamp.shape[1] // 2
        label = classify(frame.bgr[950:968, x-19:x+34].min(axis=2), TIER_LABELS, .96)
        if label:
            seen[int(label[5:]) * 100] = x
    return seen


def _claim(session, point):
    session.tap(point, .62)
    frame = session.wait(lambda f: weekly(f) or f.find('multi_claim'), '宝箱领取结果')
    if frame.find('multi_claim'):
        button = frame.find('claim_all')
        if not button:
            raise VisualError('未确认一键领取，未点其他选项')
        session.tap(button, .85)
    return session.wait(weekly, '领取后的每周任务')


def _scroll(session, seen, *, right):
    # 从两个箱子之间拖动。起点压在宝箱上时游戏会吞掉整次滑动。
    centers = [x for score, x in seen.items() if score != 2100]
    if not centers:
        raise VisualError('无法定位宝箱间隔，未确认领完')
    base = 850 if right else 1280
    gap = round(centers[0] + 71.7)
    x = round(gap + 143.5 * round((base-gap)/143.5))
    session.swipe((x, 919), (x + (405 if right else -405), 919), 720, 1.)
    return session.wait(weekly, '横滑后的每周任务')


def collect_weekly(session, frame):
    """返回 True 只表示 21 档均已验证。满分但未核实不得继续匹配。"""
    start = period(session.now())
    verified = set()
    # 先往低分端找到 100，再往高分端查到 2000。仍有遗漏时反向复核一次。
    forward = retry = False
    for _ in range(24):
        if not weekly(frame):
            raise VisualError('未确认每周任务，停止匹配')
        if period(session.now()) != start:
            return False
        point = claimable(frame)
        if point:
            frame = _claim(session, point)
            continue
        if not full(frame):
            if verified or frame.find('last_stamp') or not partial(frame):
                raise VisualError('积分与领奖状态不一致，已停止匹配')
            return False
        page = stamps(frame)
        verified.update(page)
        if verified == TIERS:
            LOGGER.info('更多玩法周积分 2100/2100，已逐档核对全部 21 个宝箱')
            return True
        if 100 in page:
            if retry:
                break
            forward = True
        if forward and 2000 in page:
            retry = True
            forward = False
        frame = _scroll(session, page, right=not forward)
    missing = ', '.join(map(str, sorted(TIERS - verified)))
    raise VisualError(f'周宝箱尚未核实，停止匹配。未确认的分值为 {missing}')


def collect_achievements(session):
    """百忍结算后可领项排在最前。只在成就面板内点「领取」。"""
    session.tap((1807, 746), .6)
    for _ in range(16):
        panel = session.wait(lambda f: f.find('achievement'), '百忍成就面板')
        button = panel.find('achievement_claim', (1015, 178, 1190, 964))
        if not button:
            session.tap((1560, 526))
            return
        session.tap(button, .6)
        session.wait(lambda f: f.find('achievement_reward'), '百忍成就到账提示')
        session.tap((1575, 939), .6)
    raise VisualError('百忍成就面板未更新，已停止领取')
