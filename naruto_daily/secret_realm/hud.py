"""秘境界面的小块字样。坐标统一为 960×540，不读玩家名字。"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from naruto_daily.common.visual import TemplateConfigurationError, VisualError, _decode_gray_png

REALMS = ('雷霆', '罡体', '阴阳', '水牢', '毒风', '落岩', '烈炎')


@lru_cache(maxsize=1)
def _templates():
    try:
        with np.load(Path(__file__).with_name('markers.npz'), allow_pickle=False) as data:
            return {key: data[key] for key in (*REALMS, 'prompt', 'pending', 'victory')}
    except (OSError, KeyError, ValueError) as exc:
        raise TemplateConfigurationError('秘境文字模板 markers.npz 缺失或损坏') from exc


def gray_frame(png: bytes) -> np.ndarray | None:
    if not isinstance(png, (bytes, bytearray)) or not png:
        return None
    try:
        screen = _decode_gray_png(png)
    except VisualError:
        return None
    height, width = screen.shape
    if height < 270 or abs(width / height - 16 / 9) > .04:
        return None
    return cv2.resize(screen, (960, 540), interpolation=cv2.INTER_AREA)


def _score(region, template):
    return float(cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED).max())


def has_dialog(gray) -> bool:
    # 提示框后仍能高分命中出战、暂停等按钮。必须先判断前景。
    return gray is not None and _score(gray[80:230, 360:600], _templates()['prompt']) >= .80


def dialog_visible(png: bytes) -> bool:
    return has_dialog(gray_frame(png))


def realm_title(gray) -> str | None:
    if gray is None:
        return None
    top = gray[:45, 420:540]
    templates = _templates()
    best, second, *_ = sorted(((_score(top, templates[name]), name) for name in REALMS), reverse=True)
    if best[0] >= .70 and best[0] - second[0] >= .10:
        return best[1] + '秘境'
    return None


def waiting_for_result(gray) -> bool:
    return gray is not None and _score(gray[95:180, 339:596], _templates()['pending']) >= .78


@lru_cache(maxsize=1)
def _victory_scales():
    word = _templates()['victory']
    return tuple(cv2.resize(word, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
                 for s in (1, .92, .8, .7, .6, .5, .45, .4, .3, .2, .175))


def victory_animation(gray) -> bool:
    """胜利放大动画只用于停手。它在无券练习中也会出现，不能据此报奖励。"""
    return gray is not None and any(_score(gray[60:320, 310:675], word) >= .70
                                    for word in _victory_scales())
