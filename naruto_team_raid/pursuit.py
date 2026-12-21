"""橙色箭头指向屏幕外的敌人。两侧都亮时留在原地。"""
import cv2
import numpy as np

_ARROW = np.zeros((76, 62), np.uint8)
cv2.fillPoly(_ARROW, [np.array([(2, 1), (60, 38), (2, 75), (15, 38)])], 255)


def _visible(region):
    orange = cv2.inRange(region, (4, 122, 98), (24, 255, 255))
    return cv2.matchTemplate(orange, _ARROW, cv2.TM_CCOEFF_NORMED).max() > .76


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

    def follow(self, frame, now):
        side = enemy_side(frame)
        confirmed = side is not None and side == self.side and now - self.last_seen < 2.8
        self.side, self.last_seen = side, now
        if not confirmed or now < self.next_move:
            return None
        self.next_move = now + 4
        self.side = None
        return (52 if side == 'left' else 603), 849, 920
