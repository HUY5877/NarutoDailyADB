"""忍界大战。只返回当前小战的走位建议，由调用者确认仍在战斗后执行。"""
import cv2
import numpy as np

from ..pursuit import PLAYER_RING, Pursuit, approach, field_circle, player_glow, squad_feet, verified_squad_feet
from ..vision import markers


def _zetsu_wave_feet(frame):
    # 「第 1 波来袭」会同时压暗角色和脚圈。只在横幅的红字横跨场中时复核暗下来的青圈。
    red = cv2.inRange(frame.hsv[272:400, 520:960], (0, 140, 130), (10, 255, 255))
    if not 5000 <= cv2.countNonZero(red) <= 23000 or any(
            cv2.countNonZero(part) < 650 for part in np.hsplit(red, 4)):
        return
    cyan = cv2.inRange(frame.hsv[298:759], (85, 37, 150), (99, 255, 255))
    score, x, y = field_circle(cyan, PLAYER_RING)
    if score >= .50 and frame.hsv[y-10:y+11, x-39:x+40, 2].mean() < 185:
        return x, y


def war_opening(frame, elapsed, *, zetsu=False):
    # 小战第三排从左下角出生，开场横幅还在时不能走。先靠近右上方的敌人，再放技能。
    # 只有看清白绝关卡时才把左侧其余两排也算作出生位。
    if zetsu:
        feet = verified_squad_feet(frame) or _zetsu_wave_feet(frame)
    else:
        score, x, y = field_circle(player_glow(frame.hsv[298:759]), PLAYER_RING)
        feet = (x, y) if score > .42 and 640 <= y <= 700 else None
    if feet and 350 <= feet[0] <= (630 if zetsu else 580) and 425 <= feet[1] <= 700:
        return 'wait' if elapsed < .75 else approach(feet, (916, 538))
    if zetsu:
        return

    # 队长可直接进入忍刀七人众，来不及看到第二阶段地图。战斗头像比地图左移 17 像素。
    # 开场黑带只露出半个头像时先等一帧，能确认后才从左侧往场中靠近。
    swords, _ = frame.locate('war_swords', (481, 0, 570, 64))
    if elapsed < 1.12:
        return 'wait' if swords >= .52 else None
    if swords >= .80:
        feet = squad_feet(frame)
        if not feet:
            return 575, 727, 690
        if feet[0] < 760:
            return approach(feet, (916, 538))


class ZetsuRecovery:
    """白绝小战连续零伤、没有追击箭头时，校正站位和朝向。"""

    def __init__(self):
        self.previous = None
        self.last_chase = None
        self.turn = 1

    def chased(self, move, elapsed):
        # 已沿箭头追过。箭头消失后若仍连续零伤且看不清脚圈，先短推回身，避免再次同向冲过头。
        self.previous = None
        self.last_chase = elapsed, move[0]

    def step(self, feet, elapsed):
        previous, self.previous = self.previous, None
        chase, self.last_chase = self.last_chase, None
        if feet:
            x, y = feet
            # 回场后仍在原地，短推反方向试一次。靠墙时不能向场外转身。
            unchanged = (previous and elapsed - previous[0] <= 6.5 and 420 <= x <= 1020
                         and abs(x - previous[1]) < 60 and abs(y - previous[2]) < 30)
            if not unchanged:
                move = approach(feet, (724, 538))
                if move:
                    self.previous = elapsed, x, y
                    self.turn = 1 if move[0] < 328 else -1
                    return move
        # 已经接近场中或技能遮挡脚圈时，不按固定时长横穿战场。
        if chase and 0 < elapsed - chase[0] <= 8:
            self.turn = -1 if chase[1] > 328 else 1
        side, self.turn = self.turn, -self.turn
        return 328 + side * 260, 826, 300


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


def upper_wall_ring(frame):
    """金银角战里角色会被顶到场地上边，站得比普通脚圈更高。只认靠墙的亮青色下弧。"""
    blue = player_glow(frame.hsv[298:490])
    score, x, y = field_circle(blue, PLAYER_RING)
    if score < .33 or not 370 <= y < 425 or abs(x - 720) <= 300:
        return
    row = y - 298
    if (cv2.countNonZero(blue[row+15:row+39, x-48:x+49]) >= 240
            and cv2.countNonZero(blue[row-7:row+7, x-40:x+41]) < 100):
        return x, y


def gourd_dodge(frame):
    """银角的红葫芦沿横向吸人。看清下半场的亮蓝脚圈时向下避开，其余向上。"""
    score, _, y = field_circle(player_glow(frame.hsv[298:759]), PLAYER_RING)
    return 328, 1057 if score > .42 and 560 <= y <= 704 else 555, 840


def fireball_dodge(frame):
    """金角追踪火球只标记一人。确认橙色火字在自己的亮蓝脚圈正上方，再斜向跑开。"""
    if not frame.has('war_fireball', .90):
        return
    sign = markers()['war_fire_sign']
    orange = cv2.inRange(frame.hsv[15:458], (10, 122, 175), (31, 255, 255))
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(orange, sign, cv2.TM_CCOEFF_NORMED))
    if score < .74:
        return
    x += sign.shape[1] // 2
    y += 15 + sign.shape[0] // 2
    feet = squad_feet(frame)
    if feet:
        if abs(feet[0] - x) > 72 or not 304 <= feet[1] - y <= 398:
            return
    else:
        # 红色预警圈会盖住蓝圈中间。两边都能看见弧光才允许走位。
        blue = player_glow(frame.hsv[y+303:y+398])
        left = cv2.countNonZero(blue[:, max(0, x-93):x-27])
        right = cv2.countNonZero(blue[:, x+28:x+94])
        if min(left, right) < 70:
            return
    return 554 if x < 720 else 102, 977 if y < 185 else 675, 1350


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
    # 出生在右下时，灰色技能键把本号脚圈截成两小段，单独一段不足以判断方向。
    if (cv2.countNonZero(blue[9:73, 848:923]) > 200 and cv2.countNonZero(blue[5:73, 1007:1072]) > 200
            and frame.hsv[700:747, 933:988, 1].mean() < 30):
        return 960, 713
    # 最右出生位的脚圈跨过另一枚技能键。左缘和右侧两道弧要同时在，避开技能亮光。
    if (cv2.countNonZero(blue[11:50, 1056:1096]) >= 24
            and cv2.countNonZero(blue[2:24, 1160:1200]) >= 36
            and cv2.countNonZero(blue[45:76, 1160:1238]) >= 120
            and cv2.countNonZero(blue[24:45, 1165:1238]) < 20
            and frame.hsv[700:744, 1110:1158, 1].mean() < 30):
        return 1152, 713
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


def _behind_skills(frame):
    """尾兽化金角把本号打到最右侧时，技能键会遮住脚圈上半部和左边。"""
    ring = markers()['glow']
    # 右下弧从圆心上方 4 像素开始，保留外侧拐点。
    arc = ring[ring.shape[0] // 2 - 4:, ring.shape[1] // 2:]
    blue = player_glow(frame.hsv[478:686, 1274:])
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(blue, arc, cv2.TM_CCOEFF_NORMED))
    if score >= .68:
        return x + 1274, y + 478 + 4


def _behind_joystick(frame):
    """被金角击退到左墙后，火焰和摇杆可能只留下脚圈左下弧。"""
    ring = markers()['glow']
    arc = ring[ring.shape[0] // 2 + 6:, :ring.shape[1] // 2]
    area = frame.hsv[495:700, :218]
    # 半透明特效压暗了弧线两端。先匹配完整轮廓，再核实弧线上有本号的亮青色。
    blue = cv2.inRange(area, (87, 49, 177), (99, 255, 255))
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(blue, arc, cv2.TM_CCOEFF_NORMED))
    if score >= .69:
        h, w = arc.shape
        glow = player_glow(area[y:y+h, x:x+w])
        if np.count_nonzero(glow[arc > 0]) >= 100:
            return x + w, y + 495 - 6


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
        # 开场后角色、特效开始移动，不用后来的光效覆盖出生位置。
        self.spawn = self.spawn or _spawn(frame)
        if elapsed < .68 or (elapsed < 2.25 and not _ready(frame)):
            return 'wait'
        self.opened = True
        feet = self.spawn or frame.feet
        if feet is None or feet[1] < 620 or 435 <= feet[0] <= 785:
            return 318, 557, 614
        return approach(feet, (653, 510))

    def _retry(self, feet):
        if feet and abs(feet[0] - 714) > 145:
            self.direction = 1 if feet[0] < 714 else -1
        side = self.direction
        self.direction = -side
        if not feet:
            return 328 + side * 245, 700, 710
        return approach(feet, (714, 525)) or (328 + side * 232, 780, 435)

    def step(self, frame, elapsed, damage, *, low_share=False):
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
                return approach(edge, (653, 510))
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
            elif not move and self.hit and elapsed - self.last_hit > (3 if low_share else 6):
                feet = verified_squad_feet(frame) if low_share else frame.feet
                if not feet and not frame.feet:
                    feet = _behind_skills(frame) or _behind_joystick(frame)
                if feet and (feet[0] < 405 or feet[0] > 1025):
                    move = approach(feet, (695, 505))
        if move:
            self.next_move = elapsed + 3.85
            self.zeroes = 0
            if self.hit:
                self.last_hit = elapsed
        return move
