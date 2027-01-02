"""金角五行预警。识别风、火偶忍，雷预警只取看清的卷轴。"""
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
    if not fire and _thunder_notice(frame):
        return 'thunder'


def _thunder_notice(frame):
    """预警在引号内和偶忍前各写一次雷。核对两处金字的雨字头、下方田字和间隔。"""
    _, (x, y) = frame.locate('war_puppet_hint')
    words = []
    for left in (x-309, x-145):
        word = cv2.inRange(frame.hsv[y-14:y+16, left:left+29], (12, 100, 135), (37, 255, 255))
        if (not 365 <= cv2.countNonZero(word) <= 555 or cv2.countNonZero(word[6:9]) < 65
                or cv2.countNonZero(word[15:17]) > 19 or cv2.countNonZero(word[17:20]) < 47
                or cv2.countNonZero(word[26:29]) < 46 or cv2.countNonZero(word[20:26, 12:15]) < 13):
            return False
        words.append(word)
    return cv2.countNonZero(cv2.bitwise_xor(*words)) < 100


def _thunder_feet(frame, scroll):
    """雷预警中队友的蓝白闪光也可能被定位成脚圈。复核亮青弧和外圈，使用实测圆心。"""
    feet = verified_squad_feet(frame)
    if not feet:
        return
    sx, sy = scroll
    blue = cv2.inRange(frame.hsv[sy-45:sy+46, sx-90:sx+91], (85, 54, 119), (119, 255, 255))
    if cv2.countNonZero(blue) >= 180:
        return
    field = frame.hsv[298:760]
    bright = player_glow(field)
    peak, x, y = field_circle(bright, PLAYER_RING)
    if peak < .30 or not 425 <= y <= 704 or abs(feet[0]-x) > 32 or abs(feet[1]-y) > 60:
        return
    dim = cv2.inRange(field, (85, 36, 149), (104, 255, 255))
    score, u, v = field_circle(dim, PLAYER_RING)
    if score < .36 or abs(u-x) > 18 or abs(v-y) > 12:
        return
    row = y - 298
    arc = bright[row-39:row+40, x-90:x+91]
    if (min(cv2.countNonZero(arc[:25, 15:-15]), cv2.countNonZero(arc[-25:, 15:-15])) < 180
            or cv2.countNonZero(arc[28:-28, 43:-43]) > 65):
        return
    bright[row-54:row+55, max(0, x-120):x+121] = 0
    if field_circle(bright, PLAYER_RING)[0] < .39:
        return u, v


def _scroll_paper(area, *, threshold=.71, unique=False):
    # 五行卷轴的纸面比十尾大。靠近倒计时时会被文字遮住一角，要求场上只有一个候选。
    scene = cv2.inRange(area, (0, 0, 152), (179, 84, 255))
    paper = cv2.resize(markers()['scroll_paper'], None, fx=1.4, fy=1.4, interpolation=cv2.INTER_NEAREST)
    scores = cv2.max(cv2.matchTemplate(scene, paper, cv2.TM_CCOEFF_NORMED),
                     cv2.matchTemplate(scene, cv2.flip(paper, 1), cv2.TM_CCOEFF_NORMED))
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    if score < threshold:
        return
    if unique:
        scores[max(0, y-32):y+33, max(0, x-38):x+39] = 0
        if scores.max() >= .56:
            return
    return x + paper.shape[1] // 2, y + paper.shape[0] // 2


def _scroll(frame, *, unique=False):
    point = _scroll_paper(frame.hsv[260:708, 100:1320], unique=unique)
    if not point:
        return
    x, y = 100 + point[0], 260 + point[1]
    if not 340 <= y <= 638 or (x > 1070 and y > 452):
        return
    gold = cv2.inRange(frame.hsv[y-38:y+86, x-65:x+66], (10, 110, 165), (34, 255, 255))
    if cv2.countNonZero(gold[:68, 32:-32]) >= 1100 and cv2.countNonZero(gold[80:122, 10:-10]) >= 1350:
        return x, y + 65


def _upper_wind_scroll(frame):
    """倒计时旁的风卷轴在常规搜索区上方。核对金筒和落点，并避开队友的脚圈。"""
    point = _scroll_paper(frame.hsv[212:366, 120:1300], threshold=.61, unique=True)
    if not point:
        return
    x, y = 120 + point[0], 212 + point[1]
    if not 240 <= y < 340:
        return
    gold = cv2.inRange(frame.hsv[y-34:y+35, x-34:x+35], (10, 110, 165), (34, 255, 255))
    halo = cv2.inRange(frame.hsv[y+42:y+91, x-65:x+66], (10, 66, 181), (36, 255, 255))
    blue = cv2.inRange(frame.hsv[y+20:y+103, x-90:x+91], (85, 54, 119), (119, 255, 255))
    if (cv2.countNonZero(gold) >= 1400 and 2700 <= cv2.countNonZero(halo) <= 5800
            and min(cv2.countNonZero(halo[:, :43]), cv2.countNonZero(halo[:, -43:])) >= 600
            and cv2.countNonZero(blue) < 180):
        return x, y + 65


def _lower_fire_scroll(frame):
    """底部血条挡住落点时，核对唯一纸面、金筒两端、青边和血条上方的金弧。"""
    point = _scroll_paper(frame.hsv[610:719, 230:1030], threshold=.76, unique=True)
    if not point:
        return
    x, y = 230 + point[0], 610 + point[1]
    if not 639 <= y <= 686:
        return
    body = frame.hsv[y-41:y+37, x-40:x+41]
    gold = cv2.inRange(body, (10, 110, 165), (34, 255, 255))
    rim = cv2.inRange(body, (82, 45, 100), (112, 255, 255))
    if (cv2.countNonZero(gold) < 2200 or cv2.countNonZero(gold[:27]) < 520
            or cv2.countNonZero(gold[-25:]) < 720 or cv2.countNonZero(rim) < 45):
        return
    # 血条本身也呈金色。只看上方露出的部分，有队友站在落点时不抢盾。
    ground = frame.hsv[y+38:min(y+78, 738), x-86:x+87]
    halo = cv2.inRange(ground[:, 21:-21], (10, 88, 172), (36, 255, 255))
    blue = cv2.inRange(ground, (85, 44, 115), (117, 255, 255))
    if (cv2.countNonZero(halo) >= 970 and cv2.countNonZero(halo[:, 33:-33]) >= 540
            and cv2.countNonZero(blue) < 160):
        return x, y + 65


def _edge_feet(frame, *, full_ring=False):
    # 右侧技能特效压住脚圈中央，只在卷轴或偶忍清楚时复核上下两弧。
    score, x, y = field_circle(player_glow(frame.hsv[298:759]), PLAYER_RING)
    if score < .26 or not (1020 <= x <= 1220 and 425 <= y <= 510):
        return
    ring = cv2.inRange(frame.hsv[y-39:y+40, x-85:x+86], (85, 39, 168), (100, 255, 255))
    if full_ring:
        if (score >= .32 and cv2.countNonZero(ring[:25, 20:-20]) >= 480
                and cv2.countNonZero(ring[-25:, 20:-20]) >= 480
                and cv2.countNonZero(ring[28:-28, 40:-40]) < 150):
            return x, y
        return
    if (cv2.countNonZero(ring[:25, 20:-20]) >= 85 and cv2.countNonZero(ring[-25:, 20:-20]) >= 350
            and cv2.countNonZero(ring[28:-28, 40:-40]) < 65):
        return x, y


def _scroll_feet(frame, scroll):
    """偶忍遮住中排脚圈时，仅在完整卷轴旁核对亮青弧与较暗的外圈。"""
    field = frame.hsv[298:759]
    bright = player_glow(field)
    peak, x, y = field_circle(bright, PLAYER_RING)
    if (peak < .23 or not (298 <= x <= 993 and 416 <= y <= 568)
            or abs(scroll[0] - x) > 485 or not 30 <= scroll[1] - y <= 185):
        return
    dim = cv2.inRange(field, (85, 36, 158), (103, 255, 255))
    score, u, v = field_circle(dim, PLAYER_RING)
    if score < .37 or abs(x-u) > 18 or abs(y-v) > 12:
        return
    row = y - 298
    arc = bright[row-40:row+41, x-100:x+101]
    if (min(cv2.countNonZero(arc[:26, 25:-25]), cv2.countNonZero(arc[-26:, 25:-25])) < 180
            or min(cv2.countNonZero(arc[:, :50]), cv2.countNonZero(arc[:, -50:])) < 275
            or cv2.countNonZero(arc[28:-28, 45:-45]) > 65):
        return
    dim[row-54:row+55, x-120:x+121] = 0
    if field_circle(dim, PLAYER_RING)[0] < .34:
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


def _wind_puppet(frame):
    # 风偶忍的头巾常被横幅挡住。改看绿围巾、同色袖口、白腰带和深蓝衣服。
    cloth = frame.hsv[210:674]
    area = cv2.inRange(cloth, (46, 61, 79), (78, 173, 245))
    area[:127, :252] = 0
    area[156:327, :227] = 0
    area[352:, 1020:] = 0
    area = cv2.morphologyEx(area, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    parts = [(x + w // 2, 210 + y + h // 2) for x, y, w, h, size in
             cv2.connectedComponentsWithStats(area)[2][1:].tolist()
             if 17 <= w <= 72 and 16 <= h <= 48 and 260 <= size <= 1660 and 110 <= x <= 1180]
    targets = []
    for x, y in parts:
        for u, v in parts:
            if not (75 <= v - y <= 142 and abs(x - u) <= 85 and 345 <= v <= 598):
                continue
            sash = frame.hsv[y+32:v+2, min(x, u)-60:max(x, u)+55]
            body = frame.hsv[y+12:v-5, min(x, u)-39:max(x, u)+40]
            white = cv2.inRange(sash, (0, 0, 139), (179, 52, 255))
            blue = cv2.inRange(body, (98, 38, 31), (138, 159, 121))
            if 480 <= cv2.countNonZero(white) <= 2400 and cv2.countNonZero(blue) >= 1650:
                targets.append((u, v + 86))
    if len(targets) == 1:
        return targets[0]


def _wind_defeated(frame):
    # 右上角血条只表示状态。风字、头像灰化、红叉同时出现才记为已击破。
    score, (x, y) = frame.locate('war_wind_unit', (1140, 6, 1196, 65))
    if score < .80:
        return False
    face = frame.hsv[y-12:y+41, x+146:x+195]
    cross = cv2.inRange(face, (0, 180, 170), (10, 255, 255))
    gray = cv2.inRange(face, (0, 0, 129), (179, 26, 255))
    green = cv2.inRange(face, (44, 50, 80), (81, 255, 255))
    ends = cross[:21, :22], cross[:21, 27:], cross[32:, :22], cross[32:, 27:]
    return (cv2.countNonZero(cross) >= 410 and cv2.countNonZero(gray) >= 270
            and cv2.countNonZero(green) < 40 and all(cv2.countNonZero(p) >= 20 for p in ends))


def _wind_landing(frame):
    """卷轴被技能键完全盖住时，复核下方金环与正上方露出的两段本号青弧。"""
    gold = cv2.inRange(frame.hsv[588:662, 1050:1210], (9, 93, 161), (37, 255, 255))
    fields = [(x, y, w, h) for x, y, w, h, size in cv2.connectedComponentsWithStats(gold)[2][1:].tolist()
              if 94 <= w <= 149 and 34 <= h <= 63 and 2450 <= size <= 5250 and x + w >= 135]
    if len(fields) != 1:
        return
    u, v, w, h = fields[0]
    # 光圈右侧被大招键遮住了一小段。记录中心黄环大小，下一帧复核它是否在闪动。
    x = 1050 + u + w // 2 + 12
    y = 588 + v + h - 20
    core = frame.hsv[y-8:y+9, x-23:x+24]
    if cv2.countNonZero(cv2.inRange(core, (11, 85, 220), (34, 245, 255))) < 540:
        return
    pulse = cv2.countNonZero(cv2.inRange(core, (19, 65, 224), (39, 245, 255)))
    band = frame.hsv[y-182:y-106, x-100:x+100]
    arcs = cv2.inRange(band, (84, 36, 159), (100, 255, 255))
    bright = cv2.inRange(band, (84, 45, 203), (100, 255, 255))
    if (not 240 <= cv2.countNonZero(arcs) <= 1500 or cv2.countNonZero(bright) < 105
            or cv2.countNonZero(arcs[:, :90]) < 95 or cv2.countNonZero(arcs[:, 132:]) < 30):
        return
    left, top, width, height = cv2.boundingRect(arcs)
    if not (105 <= width <= 192 and 23 <= height <= 72):
        return
    u, v = x - 100 + left + width // 2, y - 182 + top + height // 2
    # 整圈能定位在别处时，不能根据技能键附近的零碎亮边移动。
    feet = verified_squad_feet(frame)
    if feet and (abs(u - feet[0]) > 65 or abs(v - feet[1]) > 40):
        return
    return (x, y), (u, v), pulse


class PuppetGuard:
    """一轮预警最多追一次偶忍、走向一次卷轴。没有卷轴时不把击杀当作已经获得护盾。"""

    def __init__(self):
        self.kind = None
        self.seen = -10
        self.chased = self.attempted = False
        self.covered = None
        self.wind_fell = -10
        self.landing = None

    def _wind_step(self, frame, elapsed):
        if _wind_defeated(frame):
            recent = 0 < elapsed - self.wind_fell <= 3
            self.wind_fell = elapsed
            if recent:
                scroll = _upper_wind_scroll(frame)
                feet = verified_squad_feet(frame) if scroll else None
                if feet and (abs(scroll[0] - feet[0]) > 55 or abs(scroll[1] - feet[1]) > 25):
                    self.attempted = True
                    return approach(feet, scroll)
        if elapsed - self.wind_fell <= 6:
            # 只对连续两次看清的同一对脚圈和落点短移，不用血条猜方位。
            pair = _wind_landing(frame)
            if pair:
                (x, y), (u, v), pulse = pair
                last = self.landing
                self.landing = elapsed, x, y, u, v, pulse
                if (last and 0 < elapsed - last[0] <= 2.7
                        and abs(x - last[1]) <= 16 and abs(y - last[2]) <= 14
                        and abs(u - last[3]) <= 42 and abs(v - last[4]) <= 24
                        and abs(pulse - last[5]) >= 50):
                    self.attempted = True
                    return 328, 1057, 470
                return
        if not self.chased:
            target = _wind_puppet(frame)
            if target:
                feet = verified_squad_feet(frame) or _edge_feet(frame, full_ring=True)
                if feet and (abs(target[0] - feet[0]) > 140 or abs(target[1] - feet[1]) > 55):
                    self.chased = True
                    return approach(feet, target)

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
                self.wind_fell = -10
                self.landing = None
            self.kind, self.seen = kind, elapsed
        elif elapsed - self.seen > 1.8 or frame.has('war_puppet_hint', .83):
            # 提示刚消失时卷轴可能仍在地面。短暂补看，不沿用上一帧的卷轴坐标。
            return
        if self.attempted or frame.impact_flash or frame.has('war_fireball', .90):
            return
        if self.kind == 'thunder':
            # 仅在本帧预警、完整卷轴和本号脚圈同时可见时取盾，不盲追偶忍。
            scroll = _scroll(frame, unique=True) if kind else None
            feet = _thunder_feet(frame, scroll) if scroll else None
            if feet:
                self.attempted = True
                return approach(feet, scroll)
            return
        scroll = _scroll(frame)
        if not scroll and kind == 'fire':
            drop = _lower_fire_scroll(frame)
            if drop:
                feet = verified_squad_feet(frame)
                if feet and 25 < drop[1] - feet[1] <= 230 and abs(drop[0] - feet[0]) <= 485:
                    self.attempted = True
                    return approach(feet, drop)
                return
        covered = not scroll
        if covered:
            scroll = self._recheck_scroll(frame, elapsed)
        if scroll:
            feet = verified_squad_feet(frame) or _edge_feet(frame)
            if not feet and kind and not covered:
                feet = _scroll_feet(frame, scroll)
            if not feet or (covered and (abs(scroll[0] - feet[0]) > 185 or not 25 < scroll[1] - feet[1] <= 230)):
                return
            self.attempted = True
            if abs(scroll[0] - feet[0]) > 55 or abs(scroll[1] - feet[1]) > 25:
                return approach(feet, scroll)
        elif kind == 'wind':
            return self._wind_step(frame, elapsed)
        elif kind == 'fire' and not self.chased:
            target = _fire_puppet(frame)
            feet = verified_squad_feet(frame) if target else None
            if feet and (abs(target[0] - feet[0]) > 140 or abs(target[1] - feet[1]) > 55):
                self.chased = True
                return approach(feet, target)
