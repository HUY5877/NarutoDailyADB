"""金角五行预警。只在识别到风、火提示后寻找可确认的卷轴和同属性偶忍。"""
import cv2
import numpy as np

from ..pursuit import PLAYER_RING, approach, field_circle, player_glow, verified_squad_feet
from ..vision import markers


def _notice(frame):
    if not frame.has('war_puppet_hint', .83):
        return
    fire = frame.has('war_puppet_fire', .80)
    wind = frame.has('war_puppet_wind', .80)
    if fire != wind:
        return 'fire' if fire else 'wind'


def _scroll(frame):
    # 五行卷轴的纸面比十尾大。另核对金色筒身与下方发亮的落点，排除技能数字。
    scene = cv2.inRange(frame.hsv[260:708, 100:1320], (0, 0, 152), (179, 84, 255))
    paper = cv2.resize(markers()['scroll_paper'], None, fx=1.4, fy=1.4, interpolation=cv2.INTER_NEAREST)
    scores = cv2.max(cv2.matchTemplate(scene, paper, cv2.TM_CCOEFF_NORMED),
                     cv2.matchTemplate(scene, cv2.flip(paper, 1), cv2.TM_CCOEFF_NORMED))
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    if score < .71:
        return
    x, y = 100 + x + paper.shape[1] // 2, 260 + y + paper.shape[0] // 2
    if not 340 <= y <= 638 or (x > 1070 and y > 452):
        return
    gold = cv2.inRange(frame.hsv[y-38:y+86, x-65:x+66], (10, 110, 165), (34, 255, 255))
    if cv2.countNonZero(gold[:68, 32:-32]) >= 1100 and cv2.countNonZero(gold[80:122, 10:-10]) >= 1350:
        return x, y + 65


def _edge_feet(frame):
    # 右侧技能特效压住脚圈中央，只在地面卷轴清楚时复核上下两弧。
    score, x, y = field_circle(player_glow(frame.hsv[298:759]), PLAYER_RING)
    if score < .26 or not (1020 <= x <= 1220 and 425 <= y <= 510):
        return
    ring = cv2.inRange(frame.hsv[y-39:y+40, x-85:x+86], (85, 39, 168), (100, 255, 255))
    if (cv2.countNonZero(ring[:25, 20:-20]) >= 85 and cv2.countNonZero(ring[-25:, 20:-20]) >= 350
            and cv2.countNonZero(ring[28:-28, 40:-40]) < 65):
        return x, y


def _covered_scroll(frame, previous=None):
    """右下技能键会挡住纸面。找外露的卷轴左端，并复核青边与下方金色光圈。"""
    scores = cv2.matchTemplate(frame.mask[474:635, 947:1140], markers()['war_scroll_edge'],
                               cv2.TM_CCOEFF_NORMED)
    _, score, _, (dx, dy) = cv2.minMaxLoc(scores)
    if score < .70:
        return
    x, y = 947 + dx + 39, 474 + dy + 111
    rim = cv2.inRange(frame.hsv[y-105:y-57, x-42:x-7], (82, 45, 100), (112, 255, 255))
    gold = cv2.inRange(frame.hsv[y-23:y+23, x-46:x+47], (10, 110, 165), (34, 255, 255))
    pixels = cv2.countNonZero(gold)
    if cv2.countNonZero(rim) >= 10 and pixels >= 1350:
        return x, y
    # 压缩后细青边可能消失。只在刚确认的同一落点上复核卷轴轮廓与更亮的光圈。
    if (previous and score >= .73 and pixels >= 2900
            and abs(x - previous[0]) <= 5 and abs(y - previous[1]) <= 12):
        return x, y


def _fire_puppet(frame):
    """红围巾下方应有同色袖口、白头巾和深蓝衣服。不能只靠一团红光判断。"""
    area = cv2.inRange(frame.hsv[210:674], (0, 110, 82), (10, 242, 227))
    area[366-210:537-210, :227] = 0
    area[562-210:, 1020:] = 0
    area = cv2.morphologyEx(area, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    parts = [(x + w // 2, 210 + y + h // 2) for x, y, w, h, size in
             cv2.connectedComponentsWithStats(area)[2][1:].tolist()
             if 18 <= w <= 67 and 18 <= h <= 47 and 300 <= size <= 1600 and 120 <= x <= 1180]
    candidates = []
    for x, y in parts:
        for u, v in parts:
            if not (75 <= v - y <= 142 and abs(x - u) <= 85 and 350 <= v <= 598):
                continue
            head = frame.hsv[y-55:y+37, x-71:x+72]
            white = cv2.inRange(head, (0, 0, 139), (179, 52, 255))
            body = frame.hsv[y+12:v-5, min(x, u)-39:max(x, u)+40]
            cloth = cv2.inRange(body, (98, 38, 31), (138, 159, 121))
            if 430 <= cv2.countNonZero(white) <= 3200 and cv2.countNonZero(cloth) >= 1170:
                candidates.append((u, v + 86))
    if len(candidates) == 1:
        return candidates[0]


class PuppetGuard:
    """一轮预警最多追一次偶忍、走向一次卷轴。没有卷轴时不把击杀当作已经获得护盾。"""

    def __init__(self):
        self.kind = None
        self.seen = -10
        self.chased = self.attempted = False
        self.covered = None

    def _recheck_scroll(self, frame, elapsed):
        # 只剩一端时至少要两次读到相近落点。技能闪动可短暂漏掉一帧。
        last = self.covered
        fresh = last and 0 < elapsed - last[0] <= 2.7
        point = _covered_scroll(frame, last[1] if fresh else None)
        if not point:
            return
        if fresh:
            x, y = last[1]
            if abs(x - point[0]) <= 16 and abs(y - point[1]) <= 18:
                return point
        self.covered = elapsed, point

    def step(self, frame, elapsed):
        kind = _notice(frame)
        if kind:
            if kind != self.kind or elapsed - self.seen > 5:
                self.chased = self.attempted = False
                self.covered = None
            self.kind, self.seen = kind, elapsed
        elif elapsed - self.seen > 1.8 or frame.has('war_puppet_hint', .83):
            # 提示刚消失时卷轴可能仍在地面。短暂补看，不沿用上一帧的卷轴坐标。
            return
        if self.attempted or frame.impact_flash or frame.has('war_fireball', .90):
            return
        scroll = _scroll(frame)
        covered = not scroll
        if covered:
            scroll = self._recheck_scroll(frame, elapsed)
        if scroll:
            feet = verified_squad_feet(frame) or _edge_feet(frame)
            if not feet or (covered and (abs(scroll[0] - feet[0]) > 185 or not 25 < scroll[1] - feet[1] <= 230)):
                return
            self.attempted = True
            if abs(scroll[0] - feet[0]) > 55 or abs(scroll[1] - feet[1]) > 25:
                return approach(feet, scroll)
        elif kind == 'fire' and not self.chased:
            target = _fire_puppet(frame)
            feet = verified_squad_feet(frame) if target else None
            if feet and (abs(target[0] - feet[0]) > 140 or abs(target[1] - feet[1]) > 55):
                self.chased = True
                return approach(feet, target)
