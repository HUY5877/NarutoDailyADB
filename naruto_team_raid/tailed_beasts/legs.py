"""魔像双脚房。右上血条用来确认目标和进度，走位按场内脚镣与本号青圈计算。"""
import cv2
import numpy as np

from ..pursuit import approach, verified_squad_feet


def _leg_bar(frame):
    # “后背左侧”和“左脚”缩小后字形相近。双脚房是木色魔像头像，后背房是蓝色雷球。
    portrait = cv2.inRange(frame.hsv[20:65, 1304:1360], (9, 30, 62), (34, 165, 240))
    if cv2.countNonZero(portrait) < 1620:
        return
    scores = []
    for side in ('left', 'right'):
        score, pos = frame.locate('statue_leg_' + side, (1228, 15, 1291, 44))
        scores.append((score, side, pos))
    scores.sort()
    score, side, (x, y) = scores[-1]
    if score < .69 or score - scores[0][0] < .09:
        return
    # 跳过层数数字和右侧头像。血条换层时还会短暂发白。
    bar = frame.bgr[y+17:y+21, x-135:x+20]
    warm = cv2.inRange(bar, (0, 18, 170), (110, 227, 255))
    if cv2.countNonZero(warm) > warm.size * .88:
        return side, cv2.mean(bar)[:3]


def _grounded_leg(frame, side):
    # 只取落地高度的金属脚镣。抬脚、脚下有红圈、两只脚同时入镜时都先等。
    metal = cv2.inRange(frame.hsv[234:494, 252:1190], (0, 0, 35), (179, 30, 196))
    cuffs = [(252 + x + w // 2, 234 + y + h // 2) for x, y, w, h, n in
             cv2.connectedComponentsWithStats(metal)[2][1:].tolist()
             if 188 <= w <= 286 and 90 <= h <= 152 and 11200 <= n <= 22100]
    if len(cuffs) != 1:
        return
    x, y = cuffs[0]
    if not (318 <= y <= 382 and (365 <= x <= 680 if side == 'left' else 745 <= x <= 1075)):
        return
    # 目标栏在换脚时可能滞后。再次确认脚镣下方露出的木质脚掌。
    x += 104 if side == 'left' else -104
    y += 270
    foot = cv2.inRange(frame.hsv[y-72:y+42, x-115:x+115], (0, 36, 55), (21, 139, 204))
    warning = cv2.inRange(frame.hsv[y-63:y+61, x-204:x+204], (0, 168, 78), (7, 255, 255))
    if cv2.countNonZero(foot) >= 12500 and cv2.countNonZero(warning) < 1900:
        return x, y


_JOYSTICK_ARC = cv2.ellipse(np.zeros((61, 180), np.uint8), (88, 33), (54, 18), 0, 0, 360, 255, 19)


def _joystick_ring(frame, *, partial=False):
    # 熔岩场景中摇杆上方的脚圈会被压暗，排除摇杆的白色箭头和中央整片发光。
    band = frame.hsv[517:578, 154:334]
    cyan = cv2.inRange(band, (83, 30, 65), (101, 255, 232))
    count = cv2.countNonZero(cyan)
    if not 50 <= count <= 1700 or cv2.countNonZero(cyan[27:41, 64:108]) > 45:
        return False
    deep = cv2.inRange(band, (85, 45, 86), (100, 255, 230))
    arc = cv2.countNonZero(cyan & _JOYSTICK_ARC)
    bright = cv2.countNonZero(deep & _JOYSTICK_ARC)
    if partial:
        return arc >= max(40, .55 * count) and bright >= 21
    return count >= 105 and arc >= max(84, .64 * count) and bright >= 42


def _skill_ring(frame):
    # 只剩技能键与普攻键之间的残弧时，还需另一次常规角落定位。
    blue = cv2.inRange(frame.hsv[651:725, 1156:1226], (84, 45, 127), (100, 255, 255))
    _, _, w, h = cv2.boundingRect(blue)
    return 110 <= cv2.countNonZero(blue) <= 900 and w >= 20 and h >= 19


class StatueLegs:
    """本号已满条时，同一段停伤只回场一次，换脚或血条恢复变化才能再次触发。"""

    def __init__(self):
        self.side = self.color = self.ring = None
        self.seen = self.since = -10
        self.moved = False

    def step(self, frame, elapsed, corner):
        bar = _leg_bar(frame)
        if not bar:
            self.ring = None
            self.seen = -10
            return
        side, color = bar
        changed = side != self.side or max(abs(a - b) for a, b in zip(color, self.color)) > 3
        if changed or not 0 < elapsed - self.seen <= 3:
            self.since, self.ring = elapsed, None
            if changed:
                self.side, self.color, self.moved = side, color, False
        self.seen = elapsed
        if self.moved or frame.impact_flash or not frame.attack_button:
            self.ring = None
            return 'attack'

        # 左脚在场地左边，本号应在右边缘才需回场。右脚反之。
        # 摇杆盖住一侧时，残弧只能作为上一次位置，本帧必须看清更长的青弧。
        left = _joystick_ring(frame, partial=True)
        right = _skill_ring(frame)
        if ((left and right) or corner == side or (left if side == 'left' else right)):
            self.ring = None
            return 'attack'
        if not (right if side == 'left' else left):
            return 'attack'
        feet = (1220, 688) if side == 'left' else (242, 550)
        own = verified_squad_feet(frame)
        if own and (abs(own[0] - feet[0]) > 125 or abs(own[1] - feet[1]) > 75):
            self.ring = None
            return 'attack'
        last = self.ring
        self.ring = elapsed, corner
        if (not last or not 0 < elapsed - last[0] <= 4.5 or elapsed - self.since < 4.5
                or (side == 'right' and not _joystick_ring(frame))
                or (side == 'left' and 'right' not in (last[1], corner))):
            return 'attack'
        target = _grounded_leg(frame, side)
        if not target:
            return 'attack'
        self.moved = True
        x, y = target
        return approach(own or feet, (x + (85 if side == 'left' else -85), y))
