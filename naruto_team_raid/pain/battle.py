"""佩恩入侵第二阶段。天道和支援小战都从左侧开场。"""
import cv2
import numpy as np

from ..pursuit import Pursuit

_RING = cv2.ellipse(np.zeros((38, 88), np.uint8), (44, 19), (31, 10), 0, 0, 360, 255, 4)


def second_stage(frame):
    # 小战的天道血量标题比团队地图向左约 17 像素。
    return frame.find('pain_health', (498, 0, 598, 45)) is not None


def _return_side(frame):
    # 只认本号的亮蓝圈。队友的大圈偏暗，技能特效也可能暂时遮住自己。
    blue = cv2.inRange(frame.hsv[298:760], (85, 37, 203), (99, 255, 255))
    small = cv2.resize(blue, (720, 231), interpolation=cv2.INTER_AREA)
    result = cv2.matchTemplate(small, _RING, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(result)
    if score <= .40 or y * 2 + 336 < 432:
        return 0
    x = x * 2 + 88
    return 1 if x < 412 else -1 if x > 1028 else 0


class PainBattle:
    """每次进小战单独计时。先接近目标，再根据追击箭头和本号站位判断是否需要移动。"""

    def __init__(self):
        self.pursuit = Pursuit()
        self.hit = False
        self.opened = False
        self.zeroes = 0
        self.last_move = 0
        self.last_side = 0
        self.last_seen = 0
        self.direction = 1

    def step(self, frame, elapsed, damage):
        if damage and damage[1] > 0:
            self.hit = True
        self.zeroes = self.zeroes + 1 if damage and damage[1] == 0 else 0
        if not self.opened and not self.hit and elapsed < 3:
            if elapsed < 1.12:
                return 'wait'
            self.opened = True
            self.last_move = elapsed
            # 开场敌人在右侧。站在下排时略向上，避免在角落先把技能放空。
            feet = frame.feet
            return 604, 752 if feet and feet[1] >= 675 else 816, 1120

        since = elapsed - self.last_move
        if since < 4:
            self.pursuit.observe(frame, elapsed)
            return
        move = self.pursuit.follow(frame, elapsed)
        if not move and not self.pursuit.side and damage is not None:
            if self.zeroes >= 3 and not self.hit:
                feet = frame.feet
                if feet and abs(feet[0] - 720) > 180:
                    self.direction = 1 if feet[0] < 720 else -1
                move = 328 + self.direction * 276, 818, 805
            elif self.hit and since >= 7:
                # 占比第一时橙条会一直满格，不能凭满格认定每秒都在命中。
                side = _return_side(frame)
                if side and side == self.last_side and 0 < elapsed - self.last_seen < 2.8:
                    move = 328 + side * 276, 827, 850
                self.last_side, self.last_seen = side, elapsed
                if not move:
                    return
        self.last_side = 0
        if move:
            self.direction = -1 if move[0] > 328 else 1
            self.last_move = elapsed
            self.zeroes = 0
        return move
