"""佩恩入侵第二阶段。天道和支援小战都从左侧开场。"""
import cv2
import numpy as np

from ..pursuit import Pursuit, approach, field_circle, small_player_feet, squad_feet, verified_squad_feet

_ENEMY = cv2.ellipse(np.zeros((50, 110), np.uint8), (55, 25), (40, 13), 0, 0, 360, 255, -1)


def second_stage(frame):
    # 小战的天道血量标题比团队地图向左约 17 像素。
    return frame.find('pain_health', (498, 0, 598, 45)) is not None


def _enemy_feet(frame):
    warm = cv2.inRange(frame.hsv[298:759], (0, 65, 148), (26, 255, 255))
    score, x, y = field_circle(warm, _ENEMY)
    if score < .62 or not 420 <= y <= 695:
        return
    # 必须有红色外圈，排除与脚圈同形的橙色头像和技能特效。
    rim = frame.hsv[y-29:y+30, max(0, x-84):x+85]
    if cv2.countNonZero(cv2.inRange(rim, (0, 100, 152), (9, 255, 255))) > 750:
        return x, y


def _return_side(feet):
    if not feet:
        return 0
    x, _ = feet
    return 1 if x < 412 else -1 if x > 1028 else 0


def _in_range(feet, target):
    return abs(target[0] - feet[0]) <= 205 and abs(target[1] - feet[1]) <= 60


class PainBattle:
    """每次进小战单独计时。先接近目标，再根据追击箭头和本号站位判断是否需要移动。"""

    def __init__(self):
        self.pursuit = Pursuit()
        self.hit = False
        self.opened = False
        self.spawn = None
        self.zeroes = 0
        self.last_move = 0
        self.last_side = 0
        self.last_seen = 0
        self.direction = 1

    def step(self, frame, elapsed, damage, *, low_share=False):
        if damage and damage[1] > 0:
            self.hit = True
        self.zeroes = self.zeroes + 1 if damage and damage[1] == 0 else 0
        if not self.opened and not self.hit and elapsed < 3:
            if elapsed < 1.12:
                self.spawn = squad_feet(frame)
                return 'wait'
            self.opened = True
            self.last_move = elapsed
            # 支援战的敌人会主动冲到身边。红圈盖住本号时，用上一帧的站位判断是否可以直接出招。
            target = _enemy_feet(frame)
            if target:
                feet = squad_feet(frame) or self.spawn
                if feet and _in_range(feet, target):
                    return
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
                # 天道战上排的脚圈常高于通用模板搜索区。先核对本号，别往场外折返。
                feet = small_player_feet(frame)
                target = _enemy_feet(frame) if feet else None
                if target:
                    move = approach(feet, target)
                else:
                    feet = feet or frame.feet
                    if feet and abs(feet[0] - 720) > 180:
                        self.direction = 1 if feet[0] < 720 else -1
                    move = 328 + self.direction * 276, 818, 805
            elif low_share and self.hit:
                feet = verified_squad_feet(frame)
                target = _enemy_feet(frame) if feet else None
                if target and not _in_range(feet, target):
                    move = approach(feet, target)
            elif self.hit and since >= 7:
                # 占比第一时橙条会一直满格，不能凭满格认定每秒都在命中。
                feet = small_player_feet(frame)
                side = _return_side(feet)
                if side and side == self.last_side and 0 < elapsed - self.last_seen < 2.8:
                    target = _enemy_feet(frame)
                    if not target:
                        move = 328 + side * 276, 827, 850
                    elif not _in_range(feet, target):
                        move = approach(feet, target)
                self.last_side, self.last_seen = side, elapsed
                if not move:
                    return
        self.last_side = 0
        if move:
            self.direction = -1 if move[0] > 328 else 1
            self.last_move = elapsed
            self.zeroes = 0
        return move
