"""轮墓边狱的房间选择。只计算下一次移动，过门后必须再看地图。"""
from math import hypot

from ..combat import HealthWatch
from ..pursuit import Pursuit
from ..six_player import active_hud, fallen_before_return
from .vision import (
    BOSS_ROOM, CAMP, CELLS, cannot_leave_camp, covered_camp_gate, current_tile, ghost_corner, ghost_edge, left_exit_arc,
    player_ring, portal, respawn_feet, watching_offline,
)

# 第一只轮墓被击败前没有图标。先沿中排走，再查看上下两排。
SEARCH = ((2, 1), (3, 1), (3, 0), (2, 0), (1, 0), (1, 1), (1, 2), (2, 2), (3, 2))


def return_from_lower_room(phase, pos, feet, arrow_x=None):
    """第一阶段误入下方房间时，先到上沿，再根据新画面走到黄箭头。"""
    if phase != 1 or pos != (0, 1) or feet is None:
        return None
    x, y = feet
    # 右下出生时，左上方的门会被队友称号间歇挡住。仅凭本帧清晰且相邻的上门回场。
    if (900 < x < 1130 and 600 < y < 750 and arrow_x is not None
            and 760 <= arrow_x <= 1010 and 60 <= x - arrow_x <= 195):
        return 255, 581, 777
    if 350 < x < 690 and 600 < y < 750:
        if arrow_x is not None and arrow_x > x + 90:
            return 399, 580, 920
        if x > 430:
            return 255, 581, 777
    # 镜头回摆后站在门右边，沿上沿短推，避免冲过入口。
    if 450 <= x <= 550 and 480 <= y <= 520 and arrow_x is not None and 90 <= x - arrow_x <= 145:
        return _steer(arrow_x - x, -24, 340)
    if 590 < x < 770 and 455 < y < 580:
        return 68, 760, 530
    if 900 < x < 1130 and 455 < y < 580:
        return 570, 696, 454


def return_from_camp(frame, member, *, attempt=0):
    """复活后脚下光圈消失时，用本号名牌修正右门高度。只在三阶段营地调用。"""
    if frame.attack_button or cannot_leave_camp(frame) or player_ring(frame):
        return None
    feet = respawn_feet(frame, member)
    if not feet:
        return None
    x, y = feet
    if x < 1190:
        # 最左上出生点先下再平推会折返。直接沿已验证的右下斜线，下一帧重新找本号。
        if attempt == 0 and 310 <= x <= 365 and 455 <= y <= 490:
            return 628, 858, 1730
        # 复活点可能紧靠上沿。先短推离开上门一排，再按右门高度横穿营地。
        # 连续没能离开时交回常规过门流程，不能在同一位置反复按名牌推杆。
        if attempt < 2 and y < 510:
            return _steer(92, 568 - y, 620)
        # 复活后的前几步可能被拉回左上出生点。此时常规第四步朝上，会再贴一次上墙。
        if attempt == 3 and 310 <= x <= 455 and 455 <= y <= 490:
            return 628, 858, 1730
        # 走出出生点后若下门就在脚下，沿中间一排横穿，不再按次序往下走。
        if attempt == 4 and 390 <= x <= 460 and 520 <= y <= 565:
            score, gx, gy = portal(frame, 'down')
            if score >= .82 and abs(gx - x) <= 80 and 730 <= gy <= 780:
                return _steer(1920 - x, 548 - y, 3100)
        # 横穿后已能看到右门就直接调整高度，不必等走到第五步。
        if 2 <= attempt < 7 and x >= 500 and 510 <= y <= 610:
            score, gx, gy = portal(frame, 'right')
            gate = (gx, gy) if score >= .76 and gx >= 1190 else covered_camp_gate(frame)
            if gate and 450 <= gate[1] <= 500 and y - gate[1] > 34:
                gx, gy = gate
                return _steer(max(180, gx + 105 - x), gy - y, 1700)
        if attempt < 4 and 510 <= y <= 600:
            return _steer(min(1560, 1920 - x), 548 - y, 3100)
        return None
    # 贴右后角色不再横移。名牌估算的脚底高于 500 时可平推，否则先沿墙向上。
    if y > 500:
        return 485, 612, min(1340, max(343, int((y - 449) * 4.7)))
    return 625, 825, 996


class GhostRoom:
    """击败轮墓后攻击键仍会亮。另有目标且此处连续四秒无图标、无血条才离开。"""

    def __init__(self):
        self.position = None
        self.since = self.last = 0
        self.reset_recovery()

    def reset_recovery(self):
        self.health = HealthWatch()
        self.edge = None
        self.adjusted = False
        self.chase = Pursuit()
        self.corner = None
        self.escaped_corner = False

    @staticmethod
    def has_health(frame):
        return frame.find('limbo_ghost_health', (756, 653, 917, 804), .68)

    def _escape_corner(self, frame, now):
        # 队友能继续削血。被打到左墙或最下角时，等同一处亮圈出现三次再回场一次。
        feet = player_ring(frame)
        if not feet:
            return
        side = ghost_corner(frame, feet)
        if not side:
            self.corner = None
            return
        if not self.corner or self.corner[0] != side or now - self.corner[2] > 3.2:
            self.corner = side, now, now, 1
            return
        _, since, _, hits = self.corner
        self.corner = side, since, now, hits + 1
        if hits >= 2 and now - since >= 2.8:
            self.escaped_corner = True
            self.chase.next_move = now + 4
            if side == 'left-wall':
                return 608, 818, 850
            return (572 if side == 'left' else 84), 674, 860

    def recenter(self, frame, now):
        """现身时按双方脚圈对位。隐身时只在贴角或卡墙后回场。"""
        previous, self.edge = self.edge, None
        stalled = self.health.stalled(frame, now)
        if not stalled:
            self.adjusted = False
        if (frame.impact_flash or not self.has_health(frame)
                or fallen_before_return(frame) or watching_offline(frame)):
            self.corner = None
            return
        if active_hud(frame):
            move = self.chase.follow_boss(frame, now)
            if move or self.chase.side or now < self.chase.next_move:
                self.corner = None
                return move
            if not self.escaped_corner:
                move = self._escape_corner(frame, now)
                if move:
                    return move
        else:
            self.corner = None
        if not stalled or self.adjusted:
            return
        edge = ghost_edge(frame)
        if not edge:
            return
        left, y = edge
        self.edge = left, y, now
        if (previous and previous[0] == left and abs(previous[1] - y) <= 52
                and 0 < now - previous[2] <= 2.7):
            self.adjusted = True
            return (608 if left else 48), 825, 680

    def finished(self, frame, position, targets, now):
        if (position not in CELLS or not targets or position in targets
                or self.has_health(frame)):
            self.position = None
            return False
        if position != self.position or now - self.last > 2.8:
            self.position, self.since = position, now
        self.last = now
        return now - self.since >= 4


def _ghost_target(pos, mobs, visited, cleared):
    if pos == (0, 1):
        return 1, 1
    x, y = pos
    alive = [tile for tile in mobs if tile not in cleared]
    if alive:
        return min(alive, key=lambda tile: abs(x - tile[0]) + 1.35 * abs(y - tile[1]))
    for tile in SEARCH:
        if tile not in visited and tile not in cleared and (tile[0] == x or tile[1] == y):
            return tile
    return (2, 1) if pos != (2, 1) else (1, 1)


def direction(phase, pos, targets, *, visited=(), cleared=(), head_to_boss=False):
    """第二阶段找轮墓，第三阶段清白绝后经中排营地去斑所在的房间。"""
    if phase not in (2, 3) or (pos not in CELLS and (phase, pos) != (2, (0, 1))):
        return None
    x, y = pos
    mobs = [tile for tile in targets if tile != pos and tile in CELLS]
    if phase == 2:
        goal = _ghost_target(pos, mobs, visited, cleared)
    elif head_to_boss or not mobs:
        goal = BOSS_ROOM
        if x == CAMP[0] and y != CAMP[1]:
            return 'up' if y > CAMP[1] else 'down'
    else:
        goal = min(mobs, key=lambda tile: abs(x - tile[0]) + 2 * abs(y - tile[1]))
    if x != goal[0]:
        return 'right' if x < goal[0] else 'left'
    if y != goal[1]:
        return 'down' if y < goal[1] else 'up'


def _steer(dx, dy, limit):
    if abs(dy) < 18:
        dy = 0
    if abs(dx) < 25:
        dx = 0
    dy *= 2.45
    distance = max(1, hypot(dx, dy))
    return (round(328 + 256 * dx / distance), min(1065, round(826 + 256 * dy / distance)),
            round(max(195, min(limit, distance * 1.54 + 104))))


def _horizontal(way, attempt, feet, gate, attack):
    score, _, y = gate
    sign = 1 if way == 'right' else -1
    if not feet:
        height, duration = ((821, 3130), (811, 2740), (858, 1730), (724, 900), (942, 1100))[attempt % 5]
        return 328 + sign * 300, height, duration
    x, foot_y = feet
    if way == 'right' and x > 1350 and attack:
        if foot_y > 612:
            return 535, 595, min(1165, (foot_y - 555) * 5)
        if foot_y < 505:
            return 559, 989, 526
        return 621, 823, 1070
    remaining = 1440 - x if sign == 1 else x
    if remaining > 240:
        dy = (560 if score < .54 else y + 65) - foot_y
        return _steer(sign * min(1560, remaining + 480), dy, 3100)
    if score > .73 and abs(y + 61 - foot_y) > 34:
        return _steer(sign * 51, y + 61 - foot_y, 605)
    height, duration = ((817, 953), (670, 640), (975, 780), (548, 573), (818, 1520))[attempt % 5]
    return 328 + sign * 298, height, duration


def _vertical(way, attempt, feet, gate, attack):
    score, x, _ = gate
    if attack and way == 'down' and score < .88:
        if feet and feet[0] < 830:
            return 578, 893, 1194
        return (577, 906, 782) if attempt % 4 == 3 else (328, 1065, 855)
    sign = 1 if way == 'down' else -1
    # 刚从侧门进房，横箭头有时也能匹配上箭头。先离门，再重新定位，避免走回上一格。
    if feet and (score < .74 or x < 220 or x > 1220):
        if feet[0] < 481:
            return 580, 826 + sign * 40, 1520
        if feet[0] > 960:
            return 75, 826 + sign * 40, 1510
    if score >= .73 and feet:
        dx, dy = x - feet[0], (456 if way == 'up' else 792) - feet[1]
        if abs(dx) < 126 and abs(dy) < 112:
            return 328, 531 if way == 'up' else 1069, 560
        return _steer(dx, dy, 2250)
    if score >= .73:
        if abs(x - 720) < 150:
            return 328, 826 + sign * 239, 720
        return 556 if x > 720 else 95, 826 + sign * 140, 548
    dx, dy, duration = ((81, 121, 1320), (38, 66, 1610), (580, 71, 2302), (617, 90, 1530))[attempt % 4]
    return dx, 826 + sign * dy, duration


def travel(frame, way, attempt, *, spawn=False, camp=False):
    """每次只走一段。重新读小地图后，同一方向仍未过门时才增加尝试次数。"""
    if way not in ('up', 'down', 'left', 'right'):
        return None
    feet, gate = player_ring(frame), portal(frame, way)
    # 二阶段右门较高，接近入口时再向门心下方走 65 像素，会贴在门下沿。
    if (way == 'right' and not spawn and not camp and not frame.attack_button and attempt < 4
            and feet and 900 <= feet[0] < 1200 and 435 <= feet[1] <= 620
            and gate[0] >= .91 and 1220 <= gate[1] <= 1285 and 445 <= gate[2] <= 480
            and frame.stage == 2 and (tile := current_tile(frame, 2)) and tile[0] in (1, 2)):
        return _steer(1920 - feet[0], gate[2] - feet[1], 3100)
    if camp and way == 'right' and feet and not frame.attack_button and attempt < 7:
        # 三阶段营地的右门比普通侧门高。远处看清箭头时对准箭头本身，
        # 角色盖住箭头后只在右墙附近按当前脚圈调高，不把背景亮斑当成入口。
        score, x, y = gate
        visible = score >= .76 and x >= 1190 and 470 <= y <= 585
        if visible and feet[0] < 1200:
            return _steer(min(1560, 1920 - feet[0]), y - feet[1], 3100)
        if feet[0] >= 1200 and attempt:
            # 贴右墙后名牌挡住门，脚圈还在门口上方。先往下挪，避免反复水平推墙。
            if not visible and 1250 <= feet[0] <= 1355 and 470 <= feet[1] <= 505 and attempt <= 3:
                return _steer(51, 526 - feet[1], 380)
            dy = (y if visible else 540) - feet[1]
            if dy < -34 or (visible and dy > 34):
                return _steer(75, dy, 680)
            if visible or attempt <= 3:
                return 626, 818, 890
    # 第二阶段出生房只有右门。人物遮住箭头时先沿墙向上靠拢，避免在门下反复横移。
    if (spawn and way == 'right' and 0 < attempt < 5 and not frame.attack_button
            and feet and feet[0] > 1200 and gate[0] < .75):
        if feet[1] > 590:
            return _steer(66, 555 - feet[1], 605)
        if feet[1] >= 525:
            # 抵住门下沿连续平推无效时，向右上调整一次，再读地图。
            return (626, 670, 640) if attempt == 3 else (626, 818, 1050)
    # 二阶段左门会被聊天栏遮住。打完轮墓后攻击键仍亮，贴底时不能继续按次数轮换向左下推。
    if way == 'left' and attempt > 0 and gate[0] < .73 and frame.stage == 2:
        if not frame.attack_button and attempt <= 3 and feet and feet[0] < 180 and feet[1] >= 525:
            return 30, 548, 573
        if frame.attack_button:
            edge = feet or left_exit_arc(frame)
            if edge and edge[0] < 180 and edge[1] >= 600:
                # 场地左门在中排。按脚圈离门的高度分段上移，下一帧重新定位。
                return 30, 548, min(1100, (edge[1] - 540) * 5)
    if way == 'up' and attempt and not frame.attack_button and feet and 410 <= feet[1] <= 460:
        # 中排空房的上门会随镜头移到侧边。贴着上墙时先对准门心，
        # 避免原地直推或将高置信的上箭头当成侧门，反向离开。
        score, x, y = gate
        dx = x - feet[0]
        edge = x < 220 or x > 1220
        if (140 <= x <= 1300 and 405 <= y <= 450 and score >= (.91 if edge else .77)
                and 70 <= abs(dx) <= (260 if edge else 165) and frame.stage == 2
                and current_tile(frame, 2) in ((1, 1), (2, 1), (3, 1))):
            side = 'left' if x < 720 else 'right'
            if portal(frame, side)[0] + .04 < score:
                return _steer(dx, -32, 520)
    if way == 'down' and attempt and not frame.attack_button and feet and feet[1] >= 746:
        # 空房下门比直推的容差窄。脚圈已到下沿但偏离门心时，短斜推后重新读图。
        score, x, y = gate
        dx = x - feet[0]
        if (score >= .78 and 220 <= x <= 1220 and y >= 735
                and 64 <= abs(dx) < 126 and frame.stage == 2):
            return _steer(dx, 36, 345)
    if way == 'down' and attempt and frame.attack_button and frame.stage == 2:
        # 打完轮墓后技能键仍在。脚圈已经抵住右下角时，先离开墙角再找下门。
        score, x, y = gate
        if feet and feet[0] > 1320 and feet[1] > 745 and score < .73:
            return 75, 866, 1510
        # 镜头横移后脚圈容易被技能键盖住。仅接受下沿、远离技能键的清晰箭头。
        if not feet and .80 <= score < .88 and 180 < x < 930 and y > 735:
            return _vertical(way, attempt, feet, gate, False)
    steer = _horizontal if way in ('left', 'right') else _vertical
    move = steer(way, attempt, feet, gate, frame.attack_button)
    # 二阶段中排空房的右门偏高。人物盖住箭头时，向下或平推会让本号继续抵着门下沿。
    # 仅替换这几次尝试，保留已在上移的动作和下一轮寻门。
    if (way == 'right' and not spawn and not camp and attempt in (2, 4, 5) and move[1] >= 810
            and not frame.attack_button and feet and feet[0] >= 1240 and 515 <= feet[1] <= 590
            and .65 <= gate[0] < .80 and gate[1] >= 1030 and 445 <= gate[2] <= 480
            and frame.stage == 2 and current_tile(frame, 2) in ((1, 1), (2, 1))):
        return (626, 548, 573) if feet[1] > 560 else (626, 670, 640)
    return move
