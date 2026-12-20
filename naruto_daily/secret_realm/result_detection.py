"""秘境失败结算字样的本地识别，不把其他弹窗或未知画面当成可关闭结算。"""
import cv2

from naruto_daily.common.battle_result import failure_banner_visible
from naruto_daily.common.visual import VisualError, _decode_gray_png


def secret_failure_visible(png: bytes) -> bool:
    """按16:9画面归一化，确认中央失败字样；解码或匹配不确定时不授权点击。"""
    if not isinstance(png, (bytes, bytearray)) or not png:
        return False
    try:
        screen = _decode_gray_png(png)
        height, width = screen.shape
        if height < 270 or abs(width / height - 16 / 9) > .04:
            return False
        return failure_banner_visible(screen)
    except (VisualError, cv2.error, ValueError):
        return False
