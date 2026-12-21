"""橙色箭头指向屏幕外的敌人。两侧都亮时留在原地。"""
import cv2
import numpy as np

_ARROW = np.zeros((76, 62), np.uint8)
cv2.fillPoly(_ARROW, [np.array([(2, 1), (60, 38), (2, 75), (15, 38)])], 255)


def _visible(region):
    orange = cv2.inRange(region, (4, 122, 98), (24, 255, 255))
    if cv2.matchTemplate(orange, _ARROW, cv2.TM_CCOEFF_NORMED).max() > .76:
        return True
    # 忍界大战崖壁和火光会连上箭头。保留亮橙色部分后仍须完整匹配轮廓。
    bright = cv2.inRange(region, (4, 143, 165), (24, 255, 255))
    return cv2.matchTemplate(bright, _ARROW, cv2.TM_CCOEFF_NORMED).max() > .86


def enemy_side(frame):
    left = _visible(cv2.flip(frame.hsv[355:466, 15:129], 1))
    right = _visible(frame.hsv[355:466, 1202:1320])
    if left != right:
        return 'left' if left else 'right'


class Pursuit:
    """同一场战斗连续两帧指向同一侧才移动，避免特效闪过或连续冲过头。"""

    def __init__(self):
        self.side = None
        self.last_seen = 0
        self.next_move = 0

    def observe(self, frame, now):
        """摇杆冷却期间也记录方向，下一次可走位时用最新一帧复核。"""
        side = enemy_side(frame)
        confirmed = side is not None and side == self.side and 0 < now - self.last_seen < 2.8
        self.side, self.last_seen = side, now
        return confirmed

    def follow(self, frame, now):
        if not self.observe(frame, now) or now < self.next_move:
            return None
        self.next_move = now + 4
        side, self.side = self.side, None
        return (52 if side == 'left' else 603), 849, 920
