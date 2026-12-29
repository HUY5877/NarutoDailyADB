"""地图格从左上角 (0, 0) 开始。每次只决定一段摇杆移动，过门后重新读图。"""
from math import hypot

import cv2
import numpy as np

from ..pursuit import PLAYER_RING, edge_hit_pixels, player_glow, small_player_feet, verified_squad_feet
from ..vision import markers

JOYSTICK = (328, 826)
_HAND_RING = cv2.ellipse(np.zeros((48, 122), np.uint8), (61, 24), (45, 14), 0, 0, 360, 255, 7)
_SPLIT_RING = cv2.ellipse(np.zeros((58, 144), np.uint8), (72, 29), (54, 17), 0, 0, 360, 255, 8)


def steer(dx, dy):
    """场景纵向透视缩短，先换算成摇杆方向，再按距离估算按住的毫秒数。"""
    dy *= 2.45
    distance = max(1, hypot(dx, dy))
    return (round(328 + 227 * dx / distance), round(826 + 227 * dy / distance),
            round(max(128, min(2960, distance * 1.42 + 45))))


def _front_side(x):
    return x < 265 or x > 1175


def _player_arc(frame, px, py, front):
    # 冰和水的特效也带蓝边，脚圈上方不应大面积发白。
    above = frame.hsv[py-50:py+16, max(0, px-62):px+62, 2]
    if (above > 220).mean() > .35:
        return False
    patch = frame.hsv[py-28:py+28, max(0, px-62):px+62]
    halo = cv2.inRange(patch, (92, 55, 62), (120, 255, 201))
    arc = player_glow(patch)
    pixels = cv2.countNonZero(arc)
    if cv2.countNonZero(halo) < 1000 or pixels > 1050:
        return False
    if front and _front_side(px):
        # 正面房多人叠圈会把队友的蓝弧照亮，白色特效还会补齐弧度。
        # 横向回场前要求弧内有足够的高饱和亮青色，不能只凭轮廓和亮度。
        cyan = cv2.inRange(patch, (85, 95, 203), (95, 255, 255))
        if cv2.countNonZero(cyan) < .20 * pixels:
            return False
    # 冰雾和地面的蓝光也可能满足颜色条件，再核对脚圈弧度。靠墙时只剩半圈。
    padded = cv2.copyMakeBorder(arc, 20, 20, 56, 56, cv2.BORDER_CONSTANT)
    score = cv2.matchTemplate(padded, PLAYER_RING, cv2.TM_CCOEFF_NORMED).max()
    edge = px < 75 or px > 1365
    saturation = cv2.mean(patch, mask=arc)[1]
    # 正面房最下角只能看到一小截弧，再核对贴边位置和亮青色，排除白色闪光。
    if front and edge and py >= 700 and saturation > 120 and frame.hand_edge_ring(px < 75):
        return True
    return saturation >= 85 and score >= (.25 if edge else .29)


def _fire_jet(area):
    """从人物向外看，火焰应从窄到宽连续展开，排除整片爆炸和远处的技能。"""
    fire = cv2.inRange(area, (8, 135, 220), (36, 255, 255))
    for x, y, w, h, size in cv2.connectedComponentsWithStats(fire)[2][1:]:
        if not (20 <= x <= 80 and w >= 158 and 40 <= h <= 105 and size >= 4200):
            continue
        body = fire[y:y+h, x:x+w]
        start = cv2.countNonZero(body[:, :48])
        end = cv2.countNonZero(body[:, -48:])
        if 250 <= start and 2 * start < end:
            return True
    return False


def firing_away(frame, feet, target):
    """十尾末房，只有贴墙首领一侧出现成串伤害数字、本号却向另一侧喷火时才提前回身。"""
    x, y = feet
    tx, ty = target
    if 160 < tx < 1280 or not 320 <= abs(tx - x) < 480 or abs(ty - y) > 70:
        return False
    left = tx < x
    if not edge_hit_pixels(frame, left=left, y=ty) or edge_hit_pixels(frame, left=not left, y=ty):
        return False
    # 只看本号脚圈上方、紧邻人物的技能起点。两边同时有火焰时无法归属。
    level = frame.hsv[y-185:y-40]
    sides = cv2.flip(level[:, x-355:x-95], 1), level[:, x+95:x+355]
    toward, away = sides if left else sides[::-1]
    return _fire_jet(away) and not _fire_jet(toward)


def hand_hits(frame, column):
    """冲过手掌又看不到本号时，只用靠营地一侧、确实在变化的命中位置修正朝向。"""
    if column not in (0, 2) or frame.impact_flash or not frame.attack_button or frame.defeated():
        return 0
    left = column == 2
    hit = edge_hit_pixels(frame, left=left, y=550)
    if not hit or edge_hit_pixels(frame, left=not left, y=550):
        return 0
    # 已经能定位本号或有多个亮弧时，不追队友的伤害字样。上方蓝色技能图标在区域外。
    if cv2.countNonZero(player_glow(frame.hsv[533:740])) >= 100 or frame.feet:
        return 0
    return hit


def first_alignment(frame, column, near_gate):
    """一阶段用本号的亮青色弧和蓝色外圈判断是否被打下去，或突进冲过目标。"""
    front = column == 1
    field = frame.hsv[510:785 if front else 735]
    glow = player_glow(field)
    found = []
    for x, y, w, h, size in cv2.connectedComponentsWithStats(glow)[2][1:]:
        if not (22 <= w <= 120 and 7 <= h <= 38 and 100 <= size <= 960) or size > .84 * w * h:
            continue
        px, py = int(x + w // 2), int(y + h // 2 + 510)
        # 顶边脚圈会从两个技能键之间露出，避开上方蓝色技能图标即可。
        if py < 540 or not _player_arc(frame, px, py, front):
            continue
        if found and (abs(found[0][0] - px) > 125 or abs(found[0][1] - py) > 50):
            return
        found.append((px, py))
    if not found:
        return
    if front:
        # 正面房冲到外墙时脚圈会被技能键遮住一半，斜着回到上方，避免沿底边继续出招。
        x, y = found[0]
        if _front_side(x):
            return steer(720 - x, min(-65, 510 - y))
        if y >= 645:
            return 328, 550, 720
        return
    left_room = column == 0
    x, y = max(found) if left_room else min(found)
    # 看到营地蓝门时禁止向门走，仍可沿原地向上补位。
    past_hand = x <= 820 if left_room else x >= 620
    if near_gate or not past_hand:
        if y >= 605:
            return 328, 550, 670
        return
    dx = (1010 if left_room else 430) - x
    return steer(max(-620, min(620, dx)), min(-35, 540 - y))


# 正面房在最左、最右墙只能看到半边蓝圈，圆心还可能落在屏幕外。
_FRONT_ARC = cv2.ellipse(np.zeros((72, 111), np.uint8), (0, 36), (58, 19), 0, 0, 360, 255, 10)
_STRIKE = cv2.ellipse(np.zeros((44, 126), np.uint8), (63, 22), (49, 14), 0, 0, 360, 255, 5)


def _wall_arc(edge):
    blue = cv2.inRange(edge, (86, 39, 95), (108, 255, 255))
    if not 260 <= cv2.countNonZero(blue) <= 2020:
        return
    scores = cv2.matchTemplate(blue, _FRONT_ARC, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(scores[:, :17])
    h, w = _FRONT_ARC.shape
    if score < .31 or cv2.countNonZero(blue[y:y+h, x:x+w] & _FRONT_ARC) < 225:
        return
    patch = edge[y:y+h, x:x+w]
    halo = cv2.countNonZero(cv2.inRange(patch, (92, 58, 67), (117, 255, 210)))
    if halo < 310:
        return
    bright = cv2.inRange(patch, (85, 80, 193), (99, 255, 255))
    return 526 + y + h // 2, halo, cv2.countNonZero(bright & _FRONT_ARC) >= 28


def _front_gate(frame):
    # 只用下方蓝门与绿色向下箭头一起定位战场中线。目标在门的上方，不能直接进门。
    green = cv2.inRange(frame.hsv[550:636, 576:864], (33, 60, 124), (88, 255, 255))
    gates = []
    for x, y, w, h, n in cv2.connectedComponentsWithStats(green)[2][1:].tolist():
        if 12 <= w <= 27 and 15 <= h <= 32 and 115 <= n <= 375:
            cx = 576 + x + w // 2
            if frame.near_blue_door(cx, 716):
                gates.append(cx)
    if len(gates) == 1:
        return gates[0]


def _strike_path(frame, left):
    path = frame.hsv[520:630, 135:707] if left else frame.hsv[520:630, 733:1305]
    red = cv2.inRange(path, (0, 139, 69), (13, 255, 255))
    if cv2.countNonZero(red) > 470 or np.count_nonzero(path[..., 2] > 229) > 1600:
        return True
    # 暗红预警圈和十尾棕红色躯干重合时，压缩会抹掉饱和度。只在红色通道提取比附近背景亮的细线。
    area = np.s_[522:608, 186:988] if left else np.s_[522:608, 452:1254]
    lines = cv2.morphologyEx(frame.bgr[area][..., 2], cv2.MORPH_TOPHAT, np.ones((13, 13), np.uint8))
    return cv2.matchTemplate(lines, _STRIKE, cv2.TM_CCOEFF_NORMED).max() >= .46


def front_wall(frame, now, previous):
    """停伤后复查被聊天框或技能键遮挡的本号。不能用队友暗圈、静止画面或上次位置转向。"""
    if frame.impact_flash or not frame.attack_button:
        return None, None
    field = frame.hsv[526:661]
    left, right = _wall_arc(field[:, :130]), _wall_arc(field[:, -130:][:, ::-1])
    if bool(left) == bool(right) or verified_squad_feet(frame):
        return None, None
    on_left = bool(left)
    y, halo, bright = left or right
    same = (previous and 0 < now - previous[0] < 2.8 and previous[1] == on_left
            and abs(y - previous[2]) < 18)
    middle = _front_gate(frame)
    # 被扫过场地的雷光遮住时等下一帧，不能把旧门坐标当作现在的落点。
    if middle is None or _strike_path(frame, on_left):
        return None, previous if same else None
    if same and (bright or previous[4]) and halo != previous[3]:
        dx = middle - 80 if left else middle + 80 - 1440
        return steer(dx, min(-65, 510 - y)), None
    return None, (now, on_left, y, halo, bright)


def direction(frame, stage, pos):
    """返回下一扇门，fight 表示留在本格战斗，wait 表示等待传送或阶段切换。"""
    x, y = pos
    if stage == 1:
        if y == 0:
            return 'wait' if frame.defeated() else 'fight'
        if x != 1:
            if (frame.defeated() or (not frame.attack_button and frame.has('members', .70))
                    or frame.both_hands_cleared()):
                return 'right' if x == 0 else 'left'
            return 'fight'
        # 退回营地时，小地图可能先于手房的战斗画面切换。
        if frame.attack_button:
            return 'wait'
        if frame.first_camp_gate:
            return 'up'
        for col, side in ((0, 'left'), (2, 'right')):
            if frame.hand_present(col):
                return side
        return 'wait'
    if stage == 2:
        if pos == (1, 0):
            return 'wait' if frame.defeated() else 'fight'
        if frame.has('split') and not frame.defeated(split=True):
            return 'fight'
        if x != 1:
            return 'right' if x == 0 else 'left'
        return 'up'
    if pos == (4, 4):
        return 'wait' if frame.defeated() else 'fight'
    # 变身和复活后的营地在 (3, 3)，从这里同样先下再右。
    return 'down' if y < 4 else 'right'


def _below_left_gate(frame, *, split=False):
    """人物贴左墙时亮圈被左边或下沿裁掉。蓝门本身的竖直高光不能当成脚圈。"""
    if frame.impact_flash:
        return
    top = 700 if split else 710
    ring = _SPLIT_RING if split else _HAND_RING
    height, width = ring.shape
    field = frame.hsv[top:, :125]
    glow = player_glow(field)
    padded = cv2.copyMakeBorder(glow, 0, height // 2, width // 2, 0, cv2.BORDER_CONSTANT)
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(padded, ring, cv2.TM_CCOEFF_NORMED))
    if score < .34 or not 9 <= x <= 60:
        return
    band = padded[y:y+height, x:x+width]
    arc = band & ring
    if cv2.countNonZero(arc) < max(315, .77 * cv2.countNonZero(band)):
        return
    if split and min(cv2.countNonZero(arc[:29]), cv2.countNonZero(arc[29:])) < 100:
        return
    halo = cv2.inRange(field[y:y+height, :97], (93, 54, 66), (121, 255, 198))
    if cv2.countNonZero(halo) < 1100 or cv2.mean(field, mask=glow)[1] < 108:
        return
    bottom = top + y + height // 2
    if not frame.feet or (abs(frame.feet[0] - x) < 60 and abs(frame.feet[1] - bottom) < 45):
        return bottom


def _behind_stick(frame, arrow_y, *, edge=None):
    """摇杆压暗了脚圈。只认同一条青弧的两端和外侧的蓝边。"""
    stick = cv2.inRange(frame.hsv[585:645, 213:278], (10, 20, 165), (47, 130, 255))
    if frame.impact_flash or cv2.countNonZero(stick) < 2700:
        return
    if edge:
        # 只在已看到亮弧的位置上下左右各五像素复核暗弧，不能换成旁边的队友。
        left, top = edge[0] - 66, edge[1] - 29
        area = frame.hsv[top:top+58, left:left+132]
    else:
        left, top = 128, 525
        area = frame.hsv[525:660, 128:382]
    glow = cv2.inRange(area, (75, 45, 140), (99, 255, 255))
    _, score, _, (u, v) = cv2.minMaxLoc(cv2.matchTemplate(glow, _HAND_RING, cv2.TM_CCOEFF_NORMED))
    x, y = left + u + 61, top + v + 24
    if score < (.50 if edge else .36) or not 20 <= arrow_y - y <= 62:
        return
    if not edge and abs(x - 246) > 25:
        return
    arc = glow[v:v+48, u:u+122] & _HAND_RING
    rim = cv2.inRange(frame.hsv[y-15:y+15, x-70:x+70], (91, 63, 65), (112, 255, 160))
    if (min(cv2.countNonZero(arc[:, :37]), cv2.countNonZero(arc[:, -37:])) >= 140
            and min(cv2.countNonZero(rim[:, :22]), cv2.countNonZero(rim[:, -22:])) >= 220):
        dx, dy, duration = steer(40 - x, arrow_y - y)
        return dx, dy, 2 * duration


def _left_hand_exit(frame, attempt):
    """左手房的出口在聊天框下。高处直走会撞到门的上沿，先看箭头和本号的小亮圈。"""
    if not frame.defeated():
        return
    green = cv2.inRange(frame.hsv[600:655, 83:155], (35, 70, 143), (84, 255, 255))
    _, top, w, h = cv2.boundingRect(green)
    if not (16 <= w <= 30 and 14 <= h <= 26 and 115 <= cv2.countNonZero(green) <= 365):
        return
    # 门中间可能站着队友，上下两段蓝边仍要同时可见。
    blue = cv2.inRange(frame.hsv[530:728, :92], (90, 50, 170), (115, 255, 255))
    ends = min(cv2.countNonZero(blue[:52]), cv2.countNonZero(blue[-51:]))
    if ends < 365 or not 1800 <= cv2.countNonZero(blue) <= 12800:
        return
    arrow_y = 600 + top + h // 2
    if attempt:
        # 站在门下时身体会挡住蓝门下沿。每次纠偏都复查，不沿用向左下找门的循环。
        bottom = _below_left_gate(frame)
        if bottom:
            return steer(0, arrow_y - bottom)
    if attempt > 4 or ends < 550:
        return
    glow = player_glow(frame.hsv[504:770, 127:1200])
    scores = cv2.matchTemplate(glow, _HAND_RING, cv2.TM_CCOEFF_NORMED)
    _, score, _, (u, v) = cv2.minMaxLoc(scores)
    if score >= .43:
        scores[max(0, v-27):v+28, max(0, u-104):u+105] = 0
        ring = glow[v:v+48, u:u+122]
        sides = cv2.countNonZero(ring[:, :37]), cv2.countNonZero(ring[:, -37:])
        x, y = 127 + u + 61, 504 + v + 24
        if (scores.max() > score - .10 or frame.hsv[y-9:y+10, x-26:x+26, 2].mean() >= 210
                or (frame.feet and abs(frame.feet[0] - x) >= 100)):
            return
        if attempt > 1:
            # 死亡动画可能吃掉第一段移动，横穿一半才看到门。仍在远处且与门同排时
            # 直接对准箭头，避免按贴门时的上下短推反复偏离。靠墙后交回原来的微调。
            if (score >= .50 and min(sides) >= 120 and x >= 500 and abs(y - arrow_y) <= 45
                    and not frame.impact_flash and (not frame.feet or abs(frame.feet[1] - y) < 40)):
                dx, dy, duration = steer(40 - x, arrow_y - y)
                return dx, dy, min(2450, 2 * duration)
            return
        if (attempt == 1 and not frame.feet and 310 <= x <= 385
                and sides[0] < 140 <= sides[1] and cv2.countNonZero(blue) >= 7800):
            return _behind_stick(frame, arrow_y, edge=(x, y))
        if min(sides) >= 140 and x >= 365 and y < arrow_y - 18:
            # 首次横穿保留原时长。已经走过一段时按剩余距离缩短，避免斜穿到门下。
            dx, dy, duration = steer(40 - x, min(100, arrow_y + 60 - y))
            return dx, dy, min(2450, 2 * duration) if attempt else 2450
    elif attempt == 1 and not frame.feet and score < .25 and cv2.countNonZero(blue) >= 7800:
        correction = _behind_stick(frame, arrow_y)
        if correction:
            return correction
        # 已走过一段，门上方、聊天框下方仍露出一截衣摆，脚圈已被门遮住。
        above = cv2.inRange(frame.hsv[516:547, :45], (105, 22, 70), (133, 132, 175))
        if 580 <= cv2.countNonZero(above) <= 1150:
            return 171, 995, 640


def _right_hand_exit(frame):
    """右手房的回营蓝门在最右边。角色贴门后脚圈会被挡住，只剩门外沿一截亮带。"""
    if not frame.defeated() or (frame.feet and frame.feet[0] < 1290):
        return
    # 先确认完整蓝门，排除奥义按钮、击破瞬间的特效和还没走到出口的远景。
    blue = cv2.inRange(frame.hsv[520:705, 1340:], (90, 50, 170), (115, 255, 255))
    if (not 6200 <= cv2.countNonZero(blue) <= 13800
            or min(cv2.countNonZero(blue[:40]), cv2.countNonZero(blue[-40:])) < 800):
        return
    rim = cv2.inRange(frame.hsv[557:673, 1430:], (86, 0, 215), (123, 64, 255))
    upper, lower = cv2.countNonZero(rim[:41]), cv2.countNonZero(rim[68:])
    if upper >= 185 and lower < 120:
        return 550, 894, 710
    if lower >= 185 and upper < 120:
        return 548, 675, 515


def _bottom_ring(frame, *, right_gate=False):
    """末行战斗房的近景脚圈下沿会被屏幕裁掉。只在底部补黑边，核对亮青弧线两侧。"""
    # 靠近右门时，普攻键下方仍会露出完整亮弧。门和箭头都清晰才扩大搜索区。
    limit = 1340 if right_gate else 1190
    glow = player_glow(frame.hsv[720:, :limit])
    padded = cv2.copyMakeBorder(glow, 0, 42, 0, 0, cv2.BORDER_CONSTANT)
    small = cv2.resize(padded, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
    scores = cv2.matchTemplate(small, PLAYER_RING, cv2.TM_CCOEFF_NORMED)
    _, score, _, (u, v) = cv2.minMaxLoc(scores)
    x, y = 2 * u + PLAYER_RING.shape[1], 720 + 2 * v + PLAYER_RING.shape[0]
    if score < .39 or not 770 <= y <= 798:
        return
    scores[max(0, v-18):v+19, max(0, u-95):u+96] = 0
    if scores.max() > score - .08 or frame.hsv[y-12:y+8, x-32:x+32, 2].mean() > 210:
        return
    sides = cv2.countNonZero(glow[:, x-104:x-40]), cv2.countNonZero(glow[:, x+40:x+104])
    if min(sides) > 250 and max(sides) < 1500:
        return x, y


def _split_ring(frame, *, right_exit=False):
    """二阶段上门附近，小圈有时只露出技能键旁的半边。用原图核对亮弧和蓝色外圈。"""
    if frame.impact_flash:
        return
    field = frame.hsv[480:775]
    if right_exit:
        # 被击退到右门时小圈右半边会出屏。只在两扇门均已确认后补边复核。
        field = cv2.copyMakeBorder(field, 0, 0, 0, 72, cv2.BORDER_CONSTANT)
    glow = player_glow(field)
    # 蓝色技能图标自身带有一条亮弧，不能算作本号脚圈。
    cv2.circle(glow, (1294, 6), 64, 0, -1)
    scores = cv2.matchTemplate(glow, _SPLIT_RING, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    if score < (.28 if right_exit else .30):
        return
    if right_exit and not (1370 <= x + 72 <= 1420 and 620 <= y + 509 <= 735):
        return
    scores[max(0, y-32):y+33, max(0, x-90):x+91] = 0
    if scores.max() > score - .04:
        return
    patch = field[y:y+58, x:x+144]
    part = glow[y:y+58, x:x+144]
    arc = part & _SPLIT_RING
    # 竖直蓝门和大块特效会穿过椭圆。亮色应集中在弧上，且能看到至少两个象限。
    pixels = cv2.countNonZero(arc)
    if pixels < 270:
        return
    if pixels < .60 * cv2.countNonZero(part):
        # 下方蓝门的白光会连到脚圈上。红门在场时，复查底边脚圈两侧的饱和青色。
        if (right_exit or y + 509 < 700 or not frame.near_blue_door(x + 72, y + 509)
                or not frame.split_boss_gate()):
            return
        cyan = cv2.inRange(patch, (85, 110, 203), (99, 255, 255))
        rim = cyan & _SPLIT_RING
        if (cv2.countNonZero(rim) < max(270, .60 * cv2.countNonZero(cyan))
                or min(cv2.countNonZero(rim[:, :72]), cv2.countNonZero(rim[:, 72:])) < 100):
            return
    pieces = [cv2.countNonZero(arc[v:v+29, u:u+72]) for v in (0, 29) for u in (0, 72)]
    if sum(n >= 66 for n in pieces) < (2 if x + 72 >= 1090 else 3):
        return
    # 技能键和右门也有亮弧，要求对角两段同时露出，且亮度集中在椭圆上。
    if right_exit and (min(pieces[0], pieces[3]) < 105 or patch[19:40, 52:92, 2].mean() >= 220
                       or cv2.countNonZero(arc) < .70 * cv2.countNonZero(part)):
        return
    halo = cv2.inRange(patch, (92, 55, 62), (120, 255, 201))
    if cv2.countNonZero(halo) >= 1100 and cv2.mean(patch, mask=arc)[1] >= 110:
        return x + 72, y + 509


def _split_up_from_lower_gate(frame):
    """分裂体房镜头横移时，上门可能被小地图挡住。这个房间的上门在下门右侧约 635 像素。"""
    if frame.impact_flash:
        return
    green = cv2.inRange(frame.hsv[550:618, 364:716], (35, 70, 143), (84, 255, 255))
    green = cv2.morphologyEx(green, cv2.MORPH_CLOSE, np.ones((4, 4), np.uint8))
    arrows = [364 + int(x + w // 2) for x, y, w, h, size in cv2.connectedComponentsWithStats(green)[2][1:]
              if 19 <= w <= 28 and 23 <= h <= 34 and 195 <= size <= 410]
    if len(arrows) != 1:
        return
    x = arrows[0]
    gate = cv2.inRange(frame.hsv[623:807, x-70:x+70], (90, 50, 170), (115, 255, 255))
    left, _, width, height = cv2.boundingRect(gate)
    if not (100 <= width <= 130 and height >= 156 and abs(left + width // 2 - 70) <= 9
            and cv2.countNonZero(gate) >= 7800):
        return
    target = x + 635
    if not 1008 <= target <= 1210 and not frame.near_blue_door(target, 568):
        return
    feet = verified_squad_feet(frame)
    if feet and 45 <= target - feet[0] <= 390 and 570 <= feet[1] <= 710:
        return steer(target - feet[0], 568 - feet[1])


def _split_right_wall(frame, upper, right):
    """第三行中间房，脚圈被技能键或右门挡住时，从右墙向上门回拉。"""
    if (frame.impact_flash or not right or not 790 <= upper[0] <= 880
            or not 1300 <= right[0] <= 1410 or not 470 <= right[0] - upper[0] <= 560):
        return
    # 两枚箭头都要有对应的蓝门。右门仅取技能键外侧的竖条，避免把蓝色技能算成门。
    x = upper[0]
    for area, minimum in ((frame.hsv[380:570, x-66:x+66], 4100), (frame.hsv[506:664, 1354:1415], 1000)):
        blue = cv2.inRange(area, (90, 50, 170), (115, 255, 255))
        mid = len(blue) // 2
        if min(cv2.countNonZero(blue[:mid]), cv2.countNonZero(blue[mid:])) < minimum:
            return
    # 本格只有一个队员编号时，右侧的人物轮廓才可用于定位。多人、未清场或空格都不猜。
    tile = np.uint8(frame.hsv[259:298, 1089:1135, 2] > 112)
    badges = [(w, h) for _, _, w, h, n in cv2.connectedComponentsWithStats(tile)[2][1:] if n > 44]
    if len(badges) != 1 or not (8 <= badges[0][0] <= 19 and 11 <= badges[0][1] <= 20):
        return
    # 小地图右侧、技能键上方能看到头肩。人物挤出屏幕时仅露出右边缘的衣摆。
    gray = cv2.cvtColor(frame.bgr[286:477, 1215:], cv2.COLOR_BGR2GRAY)
    edges = cv2.morphologyEx(gray, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
    edges[124:, :150] = 0
    outline = np.uint8(edges >= 44)
    _, _, width, height = cv2.boundingRect(outline)
    if not (200 <= cv2.countNonZero(outline) <= 2700 and 14 <= width <= 150 and height >= 24):
        return
    player_x = 1215 + int(np.median(np.nonzero(outline)[1]))
    return steer(x - player_x, -18)


def _camp_right_gate(frame):
    """二阶段出生在营地右半边时，侧门和它左边的绿箭头会一起出现在画面中间。"""
    blue = cv2.inRange(frame.hsv[405:716], (90, 50, 170), (115, 255, 255))
    for x, y, w, h, size in cv2.connectedComponentsWithStats(blue)[2][1:]:
        if not (105 <= w <= 155 and 215 <= h <= 270 and size >= 13000):
            continue
        cx, cy = int(x + w // 2), int(y + h // 2 + 405)
        if 675 <= cx <= 1120 and 550 <= cy <= 590:
            # 动画中箭头中心离门心约 85 到 130 像素。按门心定位，左右都留够一个箭头的半宽。
            arrow = cv2.inRange(frame.hsv[cy-25:cy+26, cx-156:cx-57], (35, 70, 143), (84, 255, 255))
            left, top, width, height = cv2.boundingRect(arrow)
            if (24 <= width <= 39 and 19 <= height <= 32 and 0 < left < arrow.shape[1] - width
                    and abs(top + height // 2 - 25) <= 12 and cv2.countNonZero(arrow) >= 185):
                return True
    return False


def travel(frame, stage, pos, previous, way, attempt, member=None):
    """第一步按房间出生点走，没过门就根据脚下光圈和箭头纠正。"""
    if stage == 1 and pos[0] != 1 and not frame.attack_button:
        return (65 if way == 'left' else 590), 834, 470
    if stage == 1 and pos == (2, 1) and way == 'left':
        correction = _left_hand_exit(frame, attempt)
        if correction:
            return correction
    if stage == 1 and pos == (0, 1) and way == 'right' and 1 <= attempt <= 4:
        correction = _right_hand_exit(frame)
        if correction:
            return correction
    if stage == 1 and pos[0] != 1 and attempt == 1:
        # 手被击败后的动画会吃掉第一段移动。蓝门已亮时继续直走，别在半路上下探门。
        right = way == 'right'
        if frame.near_blue_door(1380 if right else 80, 650):
            return (636 if right else 30), 817, 2200
    if stage == 1 and way == 'up':
        gate = frame.first_camp_gate
        feet = frame.feet
        if not feet and gate and member and not frame.attack_button:
            # 从右手房回营地时，上门可能在左边。脚圈被挡住就按本号名牌定位。
            feet = member.six_feet(frame, 344)
        if feet and gate and (feet[1] < 720 or feet[0] > gate[0]):
            return steer(gate[0] - feet[0], gate[1] - feet[1])
    if stage == 2 and way == 'up' and pos[1] in (1, 2) and not frame.attack_button:
        # 同一格没有分裂体时地图会放大，出生点只看到下门和右门，上门在左侧屏外。
        gate = frame.doors(stage).get('up')
        if gate:
            # 镜头会跟着本号移动，上门在屏幕右半边仍可能在本号左侧。
            feet = frame.feet or (member and member.six_feet(frame, 344, under_map=True))
            if feet and feet[1] <= 810:
                return steer(gate[0] - feet[0], gate[1] - feet[1])
        if not attempt:
            return 78, 743, 1220
        if not gate:
            return (78, 805, 635) if attempt % 3 else (548, 826, 510)
        return (78, 835, 375) if gate[0] < 680 else (549, 825, 245)
    if (stage == 2 and pos == (1, 3) and previous in (None, (1, 0)) and way == 'up'
            and not frame.attack_button and attempt < 2):
        gate = frame.doors(stage).get('up')
        if not gate and _camp_right_gate(frame):
            if previous == (1, 0):
                return 78, 743, 1220
            # 换阶段也会从右门出生。第一步用本号名牌确认站位，避免贴着上沿直推。
            if attempt == 0 and member and not frame.feet:
                feet = member.six_feet(frame, 344, under_map=True)
                if feet and 300 <= feet[0] <= 720 and 590 <= feet[1] <= 650:
                    return 78, 743, 1220
        if gate and (previous == (1, 0) or attempt == 1):
            feet = frame.feet or (member and member.six_feet(frame, 344, under_map=True))
            if feet:
                return steer(gate[0] - feet[0], gate[1] - feet[1])
    if attempt == 0:
        if stage == 1 and way == 'up':
            return 600, 679, 816
        if stage == 2 and way == 'up' and pos == (1, 3):
            return 328, 570, 680
        if stage < 3 and way in ('left', 'right'):
            return (636 if way == 'right' else 30), 824, 2450
        if way == 'down':
            if pos == (0, 0):
                # 变身进第三阶段时偶尔已站在下门右侧。先核对本号名牌、绿箭头和蓝门，
                # 避免按固定路线冲到右门，之后还得横穿房间回来。
                if stage == 3 and previous is None and member and not frame.attack_button and not frame.feet:
                    gate = frame.doors(stage).get('down')
                    if gate and frame.near_blue_door(*gate):
                        feet = member.six_feet(frame, 344)
                        if feet and 535 <= feet[1] <= 725 and 65 <= feet[0] - gate[0] <= 720:
                            return steer(gate[0] - feet[0], gate[1] - feet[1])
                return 602, 950, 1860
            if pos == (3, 3) and previous != (3, 4):
                return 603, 945, 2402
            if pos[0] == 0:
                return 427, 1062, 765
        if stage == 3 and way == 'right':
            if pos[0] == 0 or (previous and previous[1] < pos[1]):
                # 从上门落地时出口在身后，原路线可直接向右下穿过。
                return 635, 859, 2540
            if frame.attack_button and frame.feet and frame.feet[0] < 500 and frame.feet[1] >= 680:
                # 战斗房远景中已在下沿，沿用长距离横穿。
                return 640, 832, 4100

    doors = frame.doors(stage)
    target = doors.get(way)
    if stage == 3 and pos == (3, 3) and way == 'down' and not target and 'left' in doors:
        # 复活后有时落在营地最左边。先沿底边向右走到下门可见，再按箭头微调。
        return 620, 875, 1700
    feet = frame.feet
    if stage == 3 and pos[1] == 4 and way == 'right':
        if not frame.attack_button:
            # 左门光效会被当作高处的脚圈，尤其是名牌和角色被聊天框遮住时。
            if feet and feet[0] < 270 and feet[1] < 545:
                feet = None
            crossing = attempt == 1 and not target and 1 <= pos[0] <= 3 and previous == (pos[0] - 1, 4)
            if member and (not feet or crossing):
                named = member.six_feet(frame, 344, right_edge=True)
                # 镜头跟着本号平移，右门尚在屏外时合并一次短推。脚圈可见时要和名牌位置相符。
                if crossing and named and 380 <= named[0] <= 480 and 645 <= named[1] <= 695:
                    if not feet or (abs(feet[0] - named[0]) <= 24 and abs(feet[1] - named[1]) <= 16
                                    and verified_squad_feet(frame) == feet):
                        return steer(1450, 650 - named[1])
                feet = feet or named
        elif not feet or feet[1] >= 700:
            # 贴底后继续向下或回左会原地绕圈。先沿下半场向右，等右门出现再对准门心。
            near = (target is not None and attempt > 0 and target[0] >= 1310 and 610 <= target[1] <= 690
                    and not frame.impact_flash and frame.near_blue_door(*target))
            bottom = _bottom_ring(frame, right_gate=near)
            if bottom:
                if not target:
                    return steer(min(930, 1390 - bottom[0]), 700 - bottom[1])
                feet = bottom
        # 从左门出生时直走会碰到途中的上门。先斜下到右门所在的下半场，
        # 每段后重读黄框和右门箭头。右门已近时保留精调。
        if feet and feet[0] < 1130 and feet[1] < 630 and (not target or target[0] - feet[0] > 650):
            return steer(min(690, 1370 - feet[0]), 690 - feet[1])
        if not attempt and not feet:
            return 605, 963, 1070
    if stage == 2 and pos in ((1, 2), (1, 1)) and way == 'up' and frame.attack_button:
        if not target and pos == (1, 2) and attempt:
            correction = _split_up_from_lower_gate(frame)
            if correction:
                return correction
        # 分裂体打完后仍是远景。站在门边时常规脚圈认不出，按本号的小亮圈微调。
        if not target and pos == (1, 1):
            target = frame.split_boss_gate()
        if target and not feet:
            feet = small_player_feet(frame)
            if pos == (1, 2) and frame.near_blue_door(*target):
                # 蓝门前的队友和技能光也可能匹配小圈。位置缺失或冲突时，复核唯一亮弧和外圈。
                ring = _split_ring(frame)
                if ring and (not feet or abs(ring[0] - feet[0]) > 100):
                    feet = ring
                if attempt and not feet:
                    correction = _split_right_wall(frame, target, doors.get('right'))
                    if correction:
                        return correction
        if pos == (1, 1) and not feet and (target or 'right' in doors):
            ring = _split_ring(frame)
            if not ring and target and frame.near_blue_door(1380, 650):
                red = frame.split_boss_gate()
                if red and abs(red[0] - target[0]) <= 40:
                    ring = _split_ring(frame, right_exit=True)
            # 红门被分裂体挡住时，仅在本号确实挤到右门附近才往上门中线回拉。
            if ring and (target or abs(doors['right'][0] - ring[0]) < 170 and ring[0] > 1130):
                feet = ring
    if target and not feet and member and not frame.attack_button:
        # 空房视角放大，传送门会盖住脚圈。用本号名牌下方约 344 像素处复核脚底。
        if (stage, way) in ((2, 'left'), (3, 'down')):
            feet = member.six_feet(frame, 344)
        elif stage == 2 and way == 'up' and pos == (1, 3) and attempt >= 2:
            feet = member.six_feet(frame, 344, under_map=True)
    if (stage == 3 and pos == (3, 3) and way == 'down' and attempt >= 3
            and not frame.attack_button and not feet and target and target[0] < 435):
        # 营地贴底时蓝圈会消失。下门已在左侧，向左贴着底边过门，避免原地左右交替。
        return 66, 840, 980
    if (stage == 2 and pos == (2, 1) and way == 'left' and attempt and frame.attack_button
            and not target and not feet):
        # 分裂体挡住左箭头时，蓝门上下两段和本号脚圈仍可见。先回到门高，避免贴墙往下推。
        blue = cv2.inRange(frame.hsv[470:708, :103], (90, 50, 170), (115, 255, 255))
        if min(cv2.countNonZero(blue[:120]), cv2.countNonZero(blue[120:])) >= 350:
            bottom = _below_left_gate(frame, split=True)
            if bottom:
                return steer(0, 649 - bottom)
    if stage == 2 and way == 'left' and target and target[0] < 72 and not feet:
        bottom = frame.left_ring_bottom()
        if bottom is not None:
            # 已在左门正下方，斜着走会沿屏幕边缘上下振荡。
            return 328, 570, 510 if bottom >= 760 else 275
    if target and feet:
        dx, dy = target[0] - feet[0], target[1] - feet[1]
        if way == 'right':
            dx -= 28
            if 65 < dx < 380 and dy > 50:
                return 645, 957, round(dx * 1.59 + 87)
        if abs(dx) < 45:
            dx = 0
        if abs(dy) < 23:
            dy = 0
        if dx or dy:
            return steer(dx, dy)
        # 已靠近但没有触发传送，向门内挪一步。
        return {'up': (328, 577, 135), 'down': (328, 1058, 135),
                'right': (111, 866, 147), 'left': (550, 866, 147)}[way]

    # 靠近屏幕边缘时光圈常被按钮遮挡。每次微调后重新看黄框。
    if way == 'up':
        if feet and pos != (1, 3):
            return steer(837 - feet[0], 568 - feet[1])
        if stage == 2 and pos[1] in (1, 2) and attempt and frame.clipped_ring_on_right():
            # 过门时向右走过头，切回上门所在的中线，再按下一帧的光圈精调。
            return 70, 852, 935
        if attempt == 0:
            return 491, 607, 940
        if pos == (1, 3):
            return (328, 562, 330) if attempt % 2 else (227, 570, 270)
        return ((87, 907, 320), (454, 592, 380), (558, 895, 425))[attempt % 3]
    if way == 'down':
        return (179, 997, 229) if attempt % 2 else (469, 1011, 312)
    if stage == 1 and way in ('right', 'left'):
        # 手房里右下角技能会遮住入口，交替修正上下位置，避免一直挤在下边缘。
        dx, y, duration = ((220, 675, 515), (222, 894, 710), (119, 1037, 365))[(attempt - 1) % 3]
        return 328 + (dx if way == 'right' else -dx), y, duration
    if way == 'right':
        if feet and not target and feet[0] < 1250:
            return steer(min(770, 1390 - feet[0]), 645 - feet[1])
        return ((639, 959, 510), (328, 1053, 177), (128, 826, 242),
                (635, 814, 920))[(attempt - 1) % 4]
    return (64, 915, 620) if attempt % 2 else (125, 706, 480)


def has_cover(frame):
    """确认白色护罩属于本号。卷轴、队友的罩子和整屏白光都不能证明已经取盾。"""
    feet = frame.cover_feet()
    if not feet or frame.impact_flash or verified_squad_feet(frame) != feet:
        return False
    x, y = feet
    torso = frame.hsv[y-222:y-60, max(0, x-70):x+70]
    if cv2.countNonZero(cv2.inRange(torso, (0, 0, 214), (179, 59, 255))) < 2300:
        return False
    distinct = _shield_rim(frame, x, y)
    # 左、上、右三段要同时成立，避免自己只站在队友护罩的边缘。
    return bool(distinct.sum() >= 42 and distinct.reshape(3, -1).sum(axis=1).min() >= 10)


def _shield_rim(frame, x, y):
    # 白罩中心比脚圈高约 93 像素。半径约 180，沿上半圆检查白边至外侧的亮度落差。
    angle = np.deg2rad(np.linspace(4, 176, 57))
    radius = np.arange(173, 199)[:, None]
    px = x + np.rint(np.cos(angle) * radius).astype(int)
    py = y - 93 - np.rint(np.sin(angle) * radius).astype(int)
    samples = frame.hsv[py, px.clip(0, 1439)]
    value = samples[..., 2]
    white = (samples[..., 1] < 72) & (px >= 0) & (px < 1440)
    rim = np.where(white[:17], value[:17], 0).max(axis=0)
    return (rim >= 180) & (rim - value[19:].mean(axis=0) >= 45)


def faint_scroll_pair(frame, scrolls):
    """队友护罩遮住本号时，只记录场内唯一的亮青断弧和附近上排卷轴。"""
    if len(scrolls) != 1:
        return
    tx, ty = scrolls[0]
    if not (105 < tx < 1310 and 475 < ty <= 503) or frame.near_blue_door(tx, ty):
        return
    glow = markers()['glow']
    h, w = glow.shape
    # 排除摇杆和最右侧的技能键。不要用队友更完整的暗蓝圈决定方向。
    cyan = player_glow(frame.hsv[425:750, 150:1240])
    scores = cv2.matchTemplate(cyan, glow, cv2.TM_CCOEFF_NORMED)
    _, score, _, (u, v) = cv2.minMaxLoc(scores)
    x, y = 150 + u + w // 2, 425 + v + h // 2
    if score < .30 or not (55 <= abs(tx-x) < 250 and 0 < y-ty < 110):
        return
    scores[max(0, v-h//2):v+h//2+1, max(0, u-w//2):u+w//2+1] = 0
    part = cyan[v:v+h, u:u+w]
    arc = part & glow
    # 上下均有亮弧，中心没有整片青光。疑似本号已有白罩时宁可停留。
    if (scores.max() >= .25 or cv2.countNonZero(arc) < 350 or cv2.boundingRect(arc)[2] < 125
            or min(cv2.countNonZero(arc[:h//2]), cv2.countNonZero(arc[h//2:])) < 32
            or cv2.countNonZero(part[26:-26, 50:-50]) > 100 or _shield_rim(frame, x, y).sum() >= 12):
        return
    return (x, y), (tx, ty)


def cover(frame):
    """只向能确认的近处卷轴移动，避免从上方出口误传出首领房。"""
    if has_cover(frame):
        return None
    plan = cover_plan(frame)
    return plan[0] if plan else None


def _veiled_scrolls(frame, feet, seen):
    """借用刚才看清的位置缩小搜索范围，卷轴的白纸花纹和金光都必须在当前帧重新出现。"""
    if not seen or frame.impact_flash or verified_squad_feet(frame) != feet:
        return []
    paper = markers()['scroll_paper']
    found = set()
    for x, y in seen:
        lower = x <= 360 and y >= 680 and 85 < y - feet[1] <= 155
        if not (105 < x < 1310 and 503 < y < 745 and abs(x - feet[0]) <= 230
                and (lower or abs(y - feet[1]) <= 85)):
            continue
        # 罩子能冲淡金边，还能从蓝色通道分出白纸和金壳。两种匹配必须落在同一位置。
        area = frame.hsv[y-70:y+4, x-34:x+34]
        # 压缩会让纸面边缘的亮度和饱和度跨过阈值，按接近白色的程度保留轮廓。
        if lower:
            # 摇杆下沿的金光会把卷轴染黄，纸面与蓝色通道都要看清。
            white = cv2.inRange(area, (0, 0, 152), (179, 84, 255)).astype(np.float32)
        else:
            _, saturation, value = cv2.split(area.astype(np.float32))
            white = np.clip((42 - saturation) / 32, 0, 1) * np.clip((value - 175) / 55, 0, 1)
        blue = frame.bgr[y-70:y+4, x-34:x+34, 0]
        for template in (paper, cv2.flip(paper, 1)):
            mask = cv2.matchTemplate(white, template.astype(np.float32), cv2.TM_CCOEFF_NORMED)
            detail = cv2.matchTemplate(blue, template, cv2.TM_CCOEFF_NORMED)
            _, score, _, (a, b) = cv2.minMaxLoc(mask)
            if score < (.70 if lower else .55) or detail[b, a] < (.65 if lower else .42):
                continue
            tx, ty = x - 34 + a + template.shape[1] // 2, y - 70 + b + 50
            if abs(tx - x) > 10 or abs(ty - y) > 16 or ty <= 503:
                continue
            glow = frame.hsv[ty-51:ty+9, tx-24:tx+25]
            if cv2.countNonZero(cv2.inRange(glow, (10, 110, 165), (34, 255, 255))) > 610:
                found.add((tx, ty))
    return list(found) if len(found) == 1 else []


def cover_plan(frame, seen=()):
    """保留第一步的脚圈和目标，用于镜头跟随后复核是否走到了同排卷轴。"""
    feet = frame.cover_feet()
    if not feet:
        return None
    scrolls = frame.scrolls() or _veiled_scrolls(frame, feet, seen)
    # 上排卷轴会浮到 y≈487。仅补走脚边的上排目标，不跨场追向上方出口。
    targets = [(x, y) for x, y in scrolls
               if 105 < x < 1310 and 475 < y < 745
               and (y > 503 or abs(x - feet[0]) < 250 and abs(y - feet[1]) < 110)
               and not frame.near_blue_door(x, y)]
    if not targets:
        return None
    tx, ty = min(targets, key=lambda p: hypot(p[0] - feet[0], (p[1] - feet[1]) * 2.45))
    dx, dy = tx - feet[0], ty - feet[1]
    if abs(dx) < 55 and abs(dy) < 25:
        return None
    x, y, ms = steer(dx, dy)
    return (x, y, min(ms, 1650)), feet, (tx, ty)


def clear_scroll_row(frame, feet, target):
    """只保留本号脚圈清晰、同排只有一卷的目标。"""
    return (not frame.impact_flash and verified_squad_feet(frame) == feet
            and sum(abs(y - target[1]) <= 24 for _, y in frame.scrolls()) == 1)


def closing_on_scroll(frame, start, target, plan):
    """第三步后只补同一排、同向且确实走近的卷轴，不能换目标或追向上门。"""
    command, feet, current = plan
    dx = target[0] - start[0]
    remaining = current[0] - feet[0]
    if (command[2] > 220 or min(target[1], current[1]) <= 503
            or abs(target[1] - start[1]) > 24 or abs(current[1] - feet[1]) > 24
            or abs(current[1] - target[1]) > 24 or abs(feet[0] - start[0]) > 105
            or not 100 <= abs(dx) <= 320 or remaining * dx <= 0
            or not 55 <= abs(remaining) <= min(110, abs(dx) - 30)):
        return False
    return clear_scroll_row(frame, feet, current)


def cover_correction(frame, start, target):
    """第一步后本号被特效遮住时，只向同排近处的卷轴横挪一次，不追别排或上门。"""
    x, y = start
    dx = target[0] - x
    if frame.feet or not 100 <= abs(dx) <= 320 or abs(target[1] - y) > 55:
        return
    row = [(tx, ty) for tx, ty in frame.scrolls()
           if 105 < tx < 1310 and 503 < ty < 745 and abs(ty - target[1]) <= 24]
    if len(row) != 1:
        return
    tx, ty = row[0]
    if frame.near_blue_door(tx, ty):
        return
    # 在卷轴两侧一起找，防止已经踩中时误把半圈匹配到后方。
    ring = markers()['ring']
    h, w = ring.shape
    left = max(0, tx - 212)
    top = ty - h // 2 - 18
    cyan = player_glow(frame.hsv[top:top+h+36, left:tx+213])
    scores = cv2.matchTemplate(cyan, ring, cv2.TM_CCOEFF_NORMED)
    _, score, _, (a, b) = cv2.minMaxLoc(scores)
    # 两处都有亮弧时不猜哪个是本号。只忽略同一脚圈附近的重叠匹配。
    scores[:, max(0, a - w // 2):a + w // 2 + 1] = 0
    px = left + a + w // 2
    remaining = tx - px
    if (score < .25 or scores.max() >= min(.25, score - .05)
            or abs(px - x) > 105 or remaining * dx <= 0
            or not 55 <= abs(remaining) <= min(110, abs(dx) - 30)):
        return
    # 护罩的白边和队友的暗圈都不能作为本号。要求上下两段亮青弧，中央没有整片青光。
    part = cyan[b:b+h, a:a+w]
    arc = part & ring
    if (cv2.countNonZero(arc) >= 110 and cv2.countNonZero(arc[:18]) >= 28
            and cv2.countNonZero(arc[-18:]) >= 28 and cv2.boundingRect(arc)[2] >= 60
            and cv2.countNonZero(part[18:36, 32:96]) < 25):
        return steer(remaining, 0)
