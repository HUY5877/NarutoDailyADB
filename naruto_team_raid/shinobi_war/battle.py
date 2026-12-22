"""忍界大战。只返回当前小战的走位建议，由调用者确认仍在战斗后执行。"""
import math

import cv2
import numpy as np

from ..pursuit import PLAYER_RING, Pursuit, field_circle, player_glow, squad_feet


class HealthWatch:
    """单人小战的个人占比始终是 100%。看首领血条是否变化，只保存颜色均值。"""

    def __init__(self):
        self.value = None
        self.since = self.seen = 0

    def stalled(self, frame, elapsed):
        bar = frame.bgr[749:757, 269:810]
        colored = cv2.inRange(bar, (0, 18, 170), (110, 227, 255))
        if cv2.countNonZero(colored) < colored.size * .88:
            self.value = None
            return False
        # 血条在红、橙、黄之间逐层变化，绿色通道可以区分这三种颜色。
        value = cv2.mean(bar)[1]
        if self.value is None or elapsed - self.seen > 3 or abs(value - self.value) > 1.4:
            self.value, self.since = value, elapsed
        self.seen = elapsed
        return elapsed - self.since > 7.5


class FugukiCharge:
    """西瓜山先预警，约三秒后才锁定横向红带。等锁定再纵向躲一次。"""

    def __init__(self):
        self.warned = None
        self.dodged = None

    def step(self, frame, elapsed):
        if not frame.has('war_charge', .87):
            self.warned = None
            return
        if self.dodged is not None and elapsed - self.dodged < 6:
            # 提示可能连续显示近半分钟，撞完即可还手，不等整条提示消失。
            return 'wait' if elapsed - self.dodged < 2 else None
        if self.warned is None:
            self.warned = elapsed
        blue, green, red = cv2.split(frame.bgr[350:751, ::4].astype(np.int16))
        bright = (red > 77) & (red - green > 41) & (red - blue > 35)
        rows = np.flatnonzero(bright.sum(axis=1) >= 170) + 350
        # 上下两条长边相距约 120 像素。单条血条、技能红光都不能触发走位。
        if (len(rows) < 8 or not 98 <= rows[-1] - rows[0] <= 145
                or rows[3] - rows[0] > 15 or rows[-1] - rows[-4] > 15):
            return 'wait' if elapsed - self.warned < 4.2 else None
        feet = squad_feet(frame)
        if feet and not rows[0] - 15 <= feet[1] <= rows[-1] + 15:
            return 'wait'
        self.dodged = elapsed
        return 328, 555 if (rows[0] + rows[-1]) / 2 >= 550 else 1057, 840


def transformed(frame):
    # 选关页的头像比战斗页向右偏约 17 像素。血量和场景光效都可能变化。
    return frame.find('kinkaku_beast', (683, 0, 778, 55)) is not None


def brothers(frame):
    """金角或银角倒下后头像变灰。剩下的一人仍能用来定位封印。"""
    gold = frame.find('kinkaku', (631, 0, 737, 73))
    silver = frame.find('ginkaku', (724, 0, 838, 73))
    if gold or silver:
        x = gold[0] - 179 if gold else silver[0] - 276
        # 一颗菱形是两格，剩下半颗时下半格仍会发亮。封印超过六格才会弹出难度提醒。
        halves = []
        for i in range(x, x + 85, 17):
            for top in (40, 48):
                halves.append(np.count_nonzero(frame.hsv[top:top + 7, i - 4:i + 4, 2] > 186) >= 24)
        # 正常从右向左逐格点亮。伤害数字挡住封印时，仍可辨认在场的首领。
        seal = 10 * halves.count(True) if halves == sorted(halves) else None
        return gold is not None, silver is not None, seal


def _spawn(frame):
    # 进场时技能区可能挡住右下方的脚底光圈，只在出生区域检查亮蓝色。
    blue = player_glow(frame.hsv[677:762])
    rings = []
    for x, y, w, h, size in cv2.connectedComponentsWithStats(blue)[2][1:]:
        center = int(x + w // 2), int(677 + y + h // 2)
        if w > 37 and size > 110 and 115 < center[0] < 1120 and center[1] > 680:
            rings.append((size, center))
    if rings:
        return max(rings)[1]


def _opening_edge(frame):
    # 镜头移到首领所在横排后，本号可能已在技能键后面。要求上下两道亮弧都在。
    blue = player_glow(frame.hsv[298:759])
    score, x, y = field_circle(blue, PLAYER_RING)
    if score < .36 or abs(x - 720) < 300 or not 420 <= y < 645:
        return
    center = y - 298
    strip = blue[:, x - 76:x + 76]
    top = cv2.countNonZero(strip[center - 36:center - 21])
    bottom = cv2.countNonZero(strip[center + 21:center + 36])
    if min(top, bottom) > 200 and cv2.countNonZero(strip[center - 7:center + 8]) < min(top, bottom):
        return x, y


def _approach(feet, target):
    dx = target[0] - feet[0]
    dy = (target[1] - feet[1]) * 2.4
    distance = math.hypot(dx, dy)
    if distance < 80:
        return
    x = int(328 + 260 * dx / distance)
    y = min(1057, int(826 + 260 * dy / distance))
    return x, y, min(1050, max(360, int(1.32 * distance + 128)))


def _ready(frame):
    return (np.count_nonzero(frame.hsv[539:588, 1127:1176, 1] > 110) > 580 or
            np.count_nonzero(frame.hsv[696:745, 1101:1150, 1] > 110) > 580)


class KinkakuBattle:
    """每次进入尾兽化金角的小战都新建一个实例，不继承上一次的命中。"""

    def __init__(self):
        self.spawn = None
        self.opened = False
        self.corrected = False
        self.hit = False
        self.zeroes = 0
        self.direction = -1
        self.last_hit = None
        self.last_width = 0
        self.next_move = 0
        self.pursuit = Pursuit()

    def _opening(self, frame, elapsed):
        self.spawn = _spawn(frame) or self.spawn
        if elapsed < .68 or (elapsed < 2.25 and not _ready(frame)):
            return 'wait'
        self.opened = True
        feet = self.spawn or frame.feet
        if feet is None or feet[1] < 620 or 435 <= feet[0] <= 785:
            return 318, 557, 614
        return _approach(feet, (653, 510))

    def _retry(self, feet):
        if feet and abs(feet[0] - 714) > 145:
            self.direction = 1 if feet[0] < 714 else -1
        side = self.direction
        self.direction = -side
        if not feet:
            return 328 + side * 245, 700, 710
        return _approach(feet, (714, 525)) or (328 + side * 232, 780, 435)

    def step(self, frame, elapsed, damage):
        """传入这轮开战后的秒数和本号伤害条。返回摇杆参数、'wait' 或 None（正常出招）。"""
        if damage is None:
            self.zeroes = 0
        elif damage[1] > 0:
            if not self.hit or damage[1] >= self.last_width + 2:
                self.last_hit = elapsed
            self.last_width = damage[1]
            self.hit = True
            self.zeroes = 0
        elif not self.hit:
            self.zeroes += 1

        # 残血重进有时不到六秒就结束。确认本轮仍为零时，按当前脚圈纠正一次开场方向。
        if self.zeroes and not self.corrected and 2.25 <= elapsed < 4:
            edge = _opening_edge(frame)
            if edge:
                self.opened = self.corrected = True
                self.next_move = elapsed + 3.85
                self.zeroes = 0
                return _approach(edge, (653, 510))
        if elapsed < self.next_move:
            self.pursuit.observe(frame, elapsed)
            return
        if not self.hit and not self.opened and elapsed < 4:
            move = self._opening(frame, elapsed)
            if move == 'wait':
                return move
        else:
            move = self.pursuit.follow(frame, elapsed)
            if self.pursuit.side:
                return
            if not move and self.zeroes >= 3 and elapsed > 3.3:
                move = self._retry(frame.feet)
            elif not move and self.hit and elapsed - self.last_hit > 6:
                feet = frame.feet
                if feet and (feet[0] < 405 or feet[0] > 1025):
                    move = _approach(feet, (695, 505))
        if move:
            self.next_move = elapsed + 3.85
            self.zeroes = 0
            if self.hit:
                self.last_hit = elapsed
        return move
