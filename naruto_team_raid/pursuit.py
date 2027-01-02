"""团本追击。亮青色脚圈定位本号，橙色箭头指向屏幕外的敌人。"""
from math import hypot

import cv2
import numpy as np

from .combat import HealthWatch

_ARROW = np.zeros((76, 62), np.uint8)
cv2.fillPoly(_ARROW, [np.array([(2, 1), (60, 38), (2, 75), (15, 38)])], 255)
PLAYER_RING = cv2.ellipse(np.zeros((46, 112), np.uint8), (56, 23), (42, 14), 0, 0, 360, 255, 5)
_SMALL_RING = cv2.ellipse(np.zeros((38, 88), np.uint8), (44, 19), (31, 10), 0, 0, 360, 255, 4)


def player_glow(hsv):
    """本号脚下是亮青色。队友的深蓝色脚圈不参与定位。"""
    return cv2.inRange(hsv, (85, 37, 203), (99, 255, 255))


def edge_hit_pixels(frame, *, left, y):
    """靠墙处成串的黄字暴击。返回黄字面积，方便对比两帧，不能据此认定是本号打出的伤害。"""
    start = 0 if left else 1192
    area = frame.hsv[max(156, y-378):min(572, y-95), start:start+248]
    yellow = cv2.inRange(area, (17, 116, 184), (32, 255, 255))
    pixels = cv2.countNonZero(yellow)
    if pixels < 1720:
        return 0
    # 金色技能图标、聊天文字和整片火光不能当作带黑边的伤害数字。
    digits = sum(1 for _, _, w, h, n in cv2.connectedComponentsWithStats(yellow)[2][1:]
                 if 22 <= w <= 76 and 23 <= h <= 68 and 320 <= n <= 1530 and n < .72 * w * h)
    if digits < 3:
        return 0
    dark = cv2.inRange(area, (0, 0, 0), (179, 255, 55))
    border = cv2.dilate(yellow, np.ones((7, 7), np.uint8))
    return pixels if cv2.countNonZero(cv2.bitwise_and(border, dark)) >= 690 else 0


def field_circle(area, template):
    """十二人小战从画面第 298 行截取场地，在半分辨率下匹配并返回原图坐标。"""
    small = cv2.resize(area, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
    scores = cv2.matchTemplate(small, template, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    h, w = template.shape
    return score, 2 * x + w, 298 + 2 * y + h


def small_player_feet(frame, minimum=.40):
    """远景只认本号的亮青色小圈，排除队友的暗蓝圈和头顶特效。"""
    if frame.impact_flash:
        return
    score, x, y = field_circle(player_glow(frame.hsv[298:760]), _SMALL_RING)
    # 蓝白技能闪光也有弧形外沿。脚圈中央应能看到地面，整片发白时不据此转身。
    if score > minimum and y >= 432 and frame.hsv[y-10:y+11, x-39:x+40, 2].mean() < 220:
        return x, y


def squad_feet(frame):
    """小战镜头拉近时，较大的青色脚圈会超出常规脚圈模板。"""
    if frame.impact_flash:
        return
    feet = frame.feet
    if feet:
        # 近景里队友的暗蓝圈也可能符合常规模板。先核对这个位置有没有本号的亮青色。
        x, y = feet
        local = frame.hsv[y - 35:y + 36, max(0, x - 90):x + 91]
        if cv2.countNonZero(player_glow(local)) >= 150:
            return feet
    score, x, y = field_circle(player_glow(frame.hsv[298:759]), PLAYER_RING)
    if score > (.56 if feet else .42) and 425 <= y <= 704:
        return x, y
    return feet


def verified_squad_feet(frame):
    """复查低伤害时排除队友暗蓝圈和整片技能白光。"""
    feet = squad_feet(frame)
    if feet:
        x, y = feet
        glow = player_glow(frame.hsv[y-35:y+36, max(0, x-90):x+91])
        if (cv2.countNonZero(glow) >= 150
                and frame.hsv[y-10:y+11, max(0, x-39):x+40, 2].mean() < 220):
            return feet
    return small_player_feet(frame, .45)


def approach(feet, target):
    """按小战场地的纵向透视校正方向，近距离只走一小步。"""
    dx = target[0] - feet[0]
    dy = (target[1] - feet[1]) * 2.4
    distance = hypot(dx, dy)
    if distance < 80:
        return
    x = int(328 + 260 * dx / distance)
    y = min(1057, int(826 + 260 * dy / distance))
    return x, y, min(1050, max(360, int(1.32 * distance + 128)))


def _boss_ring(frame, marker=None):
    """六人团首领脚下的橙心红圈。排除技能图标、火光和多个候选。"""
    # 轮墓第一阶段斑在最上排时，橙心的中心可高至画面的第 465 行。
    ground = frame.hsv[428:730]
    orange = cv2.inRange(ground, (11, 75, 197), (31, 220, 255))
    found = None
    for x, y, w, h, size in cv2.connectedComponentsWithStats(orange)[2][1:]:
        if not (62 <= w <= 112 and 21 <= h <= 43 and 2*h <= w <= 4*h and size >= 1210):
            continue
        px, py = int(x + w//2), int(y + h//2 + 428)
        if not (89 <= px <= 1350 and 450 <= py <= 707):
            continue
        red = cv2.inRange(frame.hsv[py-42:py+43, px-89:px+90], (0, 100, 115), (7, 255, 255))
        if min(cv2.countNonZero(red[21:64, :55]), cv2.countNonZero(red[21:64, -55:])) < 320:
            continue
        if min(cv2.countNonZero(red[:31]), cv2.countNonZero(red[-31:])) < 120:
            continue
        if found:
            return
        found = px, py
    return found or (marker(frame) if marker else None)


def _side_lit_ring(hsv, glow):
    """贴右墙的半圈可能只亮在左侧。亮弧向右弯，上下蓝边仍须延伸至屏幕边缘。"""
    middle = glow[28:49]
    if cv2.countNonZero(middle[:, :28]) < 200 or hsv[30:47, -45:, 2].mean() >= 170:
        return False
    left = cv2.boundingRect(middle)[0]
    for end in (glow[:22], glow[-22:]):
        if cv2.countNonZero(end) < 40 or cv2.boundingRect(end)[0] < left + 5:
            return False
    blue = cv2.inRange(hsv[:, -30:], (85, 50, 100), (107, 255, 255))
    return (cv2.countNonZero(blue[28:49]) <= 20
            and min(cv2.countNonZero(blue[:26, -12:]), cv2.countNonZero(blue[-26:, -12:])) >= 45)


def _right_edge_feet(frame):
    """贴右墙时只能看到半个脚圈。避开技能键，核对延伸到屏幕边缘的上下两段青弧。"""
    edge = frame.hsv[410:740, 1360:]
    glow = player_glow(edge)
    rows = np.nonzero(glow)[0]
    if rows.size < 400 or not 40 <= rows[-1] - rows[0] <= 72:
        return
    y = int((rows[0] + rows[-1]) // 2)
    if not 100 <= y <= 287:
        return
    ring = glow[y-38:y+39]
    if cv2.countNonZero(ring[30:47, -48:]) > 26:
        return
    bright = all(cv2.countNonZero(arc[:, -48:]) >= 120 and cv2.countNonZero(arc[:, -16:]) >= 55
                 for arc in (ring[:30], ring[-30:]))
    if bright or _side_lit_ring(edge[y-38:y+39], ring):
        return 1439, 410 + y


def _visible_boss_step(frame, marker=None, *, turn=None):
    if not frame.attack_button or frame.impact_flash:
        return
    target = _boss_ring(frame, marker)
    if not target:
        return
    feet = verified_squad_feet(frame)
    if not feet and 1439 - target[0] >= 480:
        feet = _right_edge_feet(frame)
    if not feet:
        return
    x, y = feet
    dx = target[0] - x
    if not 510 <= y <= 765:
        return
    if abs(dx) < 480 and y - target[1] < 128 and not (turn and turn(frame, feet, target)):
        return
    # 普通站位要看到上下两道亮弧。贴底时血条会盖住上弧，额外要求本号脚圈模板吻合。
    glow = player_glow(frame.hsv[y-38:y+39, max(0, x-80):x+81])
    lower = cv2.countNonZero(glow[-32:])
    behind_bar = y >= 720 and frame.feet == feet and lower >= 270
    if min(cv2.countNonZero(glow[:32]), lower) < 90 and not behind_bar:
        return
    # 留出近战距离，避免冲过首领。向下只挪一小步，防止误进下门。
    aim_x = x if abs(dx) <= 150 else target[0] - (150 if dx > 0 else -150)
    return approach(feet, (aim_x, min(y + 50, target[1])))


def _visible(region):
    orange = cv2.inRange(region, (4, 122, 98), (24, 255, 255))
    if cv2.matchTemplate(orange, _ARROW, cv2.TM_CCOEFF_NORMED).max() > .76:
        return True
    # 忍界大战崖壁和火光会连上箭头。保留亮橙色部分后仍须完整匹配轮廓。
    bright = cv2.inRange(region, (4, 143, 165), (24, 255, 255))
    return cv2.matchTemplate(bright, _ARROW, cv2.TM_CCOEFF_NORMED).max() > .86


def _arrow_regions(frame):
    return cv2.flip(frame.hsv[355:466, 15:129], 1), frame.hsv[355:466, 1202:1320]


def enemy_side(frame):
    left, right = map(_visible, _arrow_regions(frame))
    if left != right:
        return 'left' if left else 'right'


def _dim_arrow(region):
    # 轮墓奥义压暗整幅画面时，原来的亮度下限会截断橙箭头。仅接受轮廓完整的暗橙色。
    orange = cv2.inRange(region, (4, 122, 75), (24, 255, 135))
    return cv2.matchTemplate(orange, _ARROW, cv2.TM_CCOEFF_NORMED).max() >= .90


def _arrow_peak(region):
    orange = cv2.inRange(region, (4, 122, 98), (24, 255, 255))
    _, score, _, point = cv2.minMaxLoc(cv2.matchTemplate(orange, _ARROW, cv2.TM_CCOEFF_NORMED))
    return score, point


def _ranked_left_arrow(frame):
    """左箭头穿过小队排行。避开首行橙条和两行名字，分别核对上下尖角和较完整的一翼。"""
    left, right = _arrow_regions(frame)
    if _visible(right) or _dim_arrow(right) or _arrow_peak(right)[0] >= .62:
        return False
    # 左侧区域已经镜像。箭头位于 (24, 19)，第 411 至 421 行被排行进度条遮盖。
    region = left[19:93, :100]

    def fits(color):
        orange = cv2.inRange(region, color, (24, 255, 255))

        def score(start, end):
            seen = orange[start:end]
            target = _ARROW[start:end]
            overlap = cv2.countNonZero(cv2.bitwise_and(seen[:, 24:86], target))
            return 2 * overlap / (cv2.countNonZero(seen) + cv2.countNonZero(target))

        return min(score(0, 14), score(48, 61)), max(score(0, 37), score(48, 74))

    tip, wing = fits((4, 122, 98))
    if tip >= .78 and wing >= .84:
        return True
    # 黄土地会连上暗橙色的部分，只取高饱和度后仍须保留两端及一侧轮廓。
    tip, wing = fits((6, 175, 125))
    return tip >= .65 and wing >= .88


class Pursuit:
    """默认只接受连续同侧箭头。确认停伤后可复核短时闪烁前后的两次完整轮廓。"""

    def __init__(self, *, confirm_dim=False, confirm_blink=False):
        self.confirm_dim = confirm_dim
        self.blink_health = HealthWatch() if confirm_blink else None
        self.blink = None
        self.side = None
        self.last_seen = 0
        self.next_move = 0

    def _reappeared(self, frame, now, side):
        previous, self.blink = self.blink, None
        # 十尾末房用首领血条核实停伤。多人小战由调用方逐帧确认本号低伤，只容许中断一帧。
        if self.blink_health is not None:
            window, gaps = 3.5, 2
            self.blink_health.stalled(frame, now)
            if self.blink_health.value is None:
                return False
            if previous and self.blink_health.since > previous[0]:
                previous = None
        else:
            window, gaps = 2.8, 1
        if frame.impact_flash:
            return False
        if previous and not self.last_seen < now < previous[0] + window:
            previous = None
        if not side and not previous:
            return False
        left, right = _arrow_regions(frame)
        direction = side or previous[1]
        same, other = (left, right) if direction == 'left' else (right, left)
        # 双向、对面露出的残影和暗箭头都不能当成空帧。空帧只计数，不能刷新时间或触发追击。
        if _arrow_peak(other)[0] >= .62 or (not side and _visible(other)) or _dim_arrow(other):
            return False
        if not side:
            if previous[3] < gaps:
                self.blink = (*previous[:3], previous[3] + 1)
            return False
        score, point = _arrow_peak(same)
        if score < .84:
            return False
        self.blink = now, side, point, 0
        if not previous or not previous[3] or previous[1] != side:
            return False
        if max(abs(a - b) for a, b in zip(previous[2], point)) > 4:
            return False
        # 本号已在箭头一侧时仍等连续帧，避免敌人换边前再冲一次。
        feet = verified_squad_feet(frame)
        return feet is None or (feet[0] >= 480 if side == 'left' else feet[0] <= 960)

    def observe(self, frame, now, *, member_stalled=False, ranked=False):
        """摇杆冷却期间也记录方向，下一次可走位时用最新一帧复核。"""
        side = enemy_side(frame)
        if not side and ranked and now >= self.next_move and _ranked_left_arrow(frame):
            side = 'left'
        if side:
            # 换边时另一侧的旧箭头可能已经压暗。两侧轮廓并存时，不用亮的一侧起算或确认追击。
            left, right = _arrow_regions(frame)
            if _dim_arrow(right if side == 'left' else left):
                self.side = self.blink = None
                self.last_seen = now
                return False
        fresh = 0 < now - self.last_seen < 2.8
        if (self.confirm_dim and self.side and not side and fresh and now >= self.next_move
                and not frame.impact_flash):
            # 暗箭头只复核上一帧的清晰方向，不能单独发起追击或在冷却期间延续方向。
            left, right = _arrow_regions(frame)
            same, other = (left, right) if self.side == 'left' else (right, left)
            if _dim_arrow(same) and not _visible(other) and not _dim_arrow(other):
                side = self.side
        confirmed = side is not None and side == self.side and fresh
        if self.blink_health is not None or member_stalled:
            if self._reappeared(frame, now, side):
                confirmed = True
        else:
            self.blink = None
        self.side, self.last_seen = side, now
        return confirmed

    def follow(self, frame, now, *, member_stalled=False, ranked=False):
        if not self.observe(frame, now, member_stalled=member_stalled, ranked=ranked) or now < self.next_move:
            return None
        self.next_move = now + 4
        self.blink = None
        side, self.side = self.side, None
        return (52 if side == 'left' else 603), 849, 920

    def follow_boss(self, frame, now, *, marker=None, turn=None):
        """首领仍在画面内时按本帧双方脚圈修正错位，近处另须确认反向出招。"""
        step = self.follow(frame, now)
        if step or self.side or self.blink or now < self.next_move:
            return step
        step = _visible_boss_step(frame, marker, turn=turn)
        if step and not any(_visible(r) or _dim_arrow(r) for r in _arrow_regions(frame)):
            self.next_move = now + 4
            return step
