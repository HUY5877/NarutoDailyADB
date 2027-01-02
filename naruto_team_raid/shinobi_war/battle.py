"""忍界大战。只返回当前小战的走位建议，由调用者确认仍在战斗后执行。"""
import cv2
import numpy as np

from ..member import RaidMember
from ..pursuit import (
    PLAYER_RING, Pursuit, approach, enemy_side, field_circle, player_glow, small_player_feet,
    squad_feet, verified_squad_feet,
)
from ..vision import markers


_ZETSU_UPPER = cv2.ellipse(np.zeros((79, 201), np.uint8), (100, 39), (83, 28), 0, 0, 360, 255, 13)


def _zetsu_upper_spawn(frame):
    """上排本号被下排队友的衣摆挡住。亮青弧必须同时露出两侧和下沿。"""
    glow = cv2.inRange(frame.hsv[478:585, 278:528], (85, 44, 217), (99, 255, 255))
    _, score, _, (u, v) = cv2.minMaxLoc(cv2.matchTemplate(glow, _ZETSU_UPPER, cv2.TM_CCOEFF_NORMED))
    if score < .15:
        return
    box = glow[v:v+79, u:u+201]
    ring = cv2.bitwise_and(box, _ZETSU_UPPER)
    if (cv2.countNonZero(ring) < max(215, .85 * cv2.countNonZero(glow))
            or min(cv2.countNonZero(side) for side in (ring[:, :50], ring[:, -50:])) < 50
            or cv2.countNonZero(ring[58:, 60:-60]) < 40 or cv2.countNonZero(box[28:51, 55:-55]) > 25):
        return
    x, y = u + 378, v + 517
    current = verified_squad_feet(frame)
    if current and (abs(current[0] - x) > 28 or abs(current[1] - y) > 18):
        return
    return x, y


def _zetsu_wave_banner(frame):
    # 「第 1 波来袭」会同时压暗角色和脚圈。只在横幅的红字横跨场中时复核暗下来的青圈。
    red = cv2.inRange(frame.hsv[272:400, 520:960], (0, 140, 130), (10, 255, 255))
    return 5000 <= cv2.countNonZero(red) <= 23000 and all(
        cv2.countNonZero(part) >= 650 for part in np.hsplit(red, 4))


def _zetsu_wave_feet(frame):
    if not _zetsu_wave_banner(frame):
        return
    cyan = cv2.inRange(frame.hsv[298:759], (85, 37, 150), (99, 255, 255))
    score, x, y = field_circle(cyan, PLAYER_RING)
    if score >= .50 and frame.hsv[y-10:y+11, x-39:x+40, 2].mean() < 185:
        return x, y


def _zetsu_skills(frame, *, enabled):
    """两枚技能键要一起从灰色变为彩色。留有明暗细节，排除遮罩和整片技能光。"""
    for x, y in ((1145, 560), (1125, 720)):
        key = frame.hsv[y-25:y+25, x-25:x+25]
        if np.count_nonzero(key[:, :, 2] < 96) < 420 or np.count_nonzero(key[:, :, 2] >= 162) < 125:
            return False
        if enabled:
            if cv2.countNonZero(cv2.inRange(key, (0, 40, 64), (179, 255, 255))) < 850:
                return False
        elif np.count_nonzero(key[:, :, 1] > 22) > 90:
            return False
    return True


def _zetsu_lower_spawn(frame):
    # 左下出生时，脚圈下沿会偏蓝一档。只在开场三人均为零伤且右侧有敌人时补认。
    if (not frame.attack_button or enemy_side(frame) != 'right' or brothers_banner(frame)
            or any(RaidMember._bar_at(frame, row) != (row, 0) for row in (386, 433, 480))):
        return
    return _zetsu_lower_ring(frame, recheck=False)


def _zetsu_lower_ring(frame, *, recheck):
    cyan = cv2.inRange(frame.hsv[298:759], (85, 37, 203), (100, 255, 255))
    score, x, y = field_circle(cyan, PLAYER_RING)
    if score < .38 or not (350 <= x <= 470 and 616 <= y <= 675):
        return
    # 同一圈上仍要有本号亮青色，能看到上下两段弧，且圈内不能是技能光斑。
    box = frame.hsv[y-38:y+39, x-99:x+100]
    row = y - 298
    ring = cyan[row-38:row+39, x-99:x+100]
    if cv2.countNonZero(ring[28:49, 60:139]) >= 50 or box[28:49, 60:139, 2].mean() >= 200:
        return
    right = cv2.countNonZero(player_glow(box[:, 149:]))
    top, bottom = cv2.countNonZero(ring[:24]), cv2.countNonZero(ring[52:])
    if score >= .45 and right >= 200 and top >= 85 and bottom >= 600:
        return x, y
    # 队友贴近后下沿变暗。只在已有出生位且两技能键亮起时核对左右亮弧与下方暗弧。
    if (not recheck or right < 650 or cv2.countNonZero(ring[:, :50]) < 120
            or top < 205 or bottom < 375 or not _zetsu_skills(frame, enabled=True)):
        return
    dim = cv2.inRange(frame.hsv[298:759], (85, 37, 150), (99, 255, 255))
    peak, u, v = field_circle(dim, PLAYER_RING)
    extra = cv2.countNonZero(dim[row+14:row+39, x-99:x+100]) - bottom
    if peak >= .42 and abs(u-x) <= 14 and abs(v-y) <= 8 and extra >= 340:
        return x, y


def swords_score(frame):
    # 队长可直接进入忍刀七人众，来不及看到第二阶段地图。战斗头像比地图左移 17 像素。
    return frame.locate('war_swords', (481, 0, 570, 64))[0]


def _swords_base_ally(frame, left, bottom):
    """队友脚圈和召唤光柱左下角连成一片时，核对暗蓝环和三行零伤。"""
    patch = frame.hsv[bottom-114:bottom+9, left:left+155]
    ring = cv2.inRange(patch, (97, 115, 127), (112, 255, 240))
    arcs = ring[16:47, 22:132], ring[30:78, :31], ring[72:105, 30:130], ring[30:80, 120:]
    return (min(cv2.countNonZero(arc) for arc in arcs) >= 200
            and cv2.countNonZero(ring[48:70, 40:116]) < 100 and patch[48:70, 40:116, 2].mean() < 165
            and all(RaidMember._bar_at(frame, row) == (row, 0) for row in (386, 433, 480)))


def _swords_summon(frame, *, allow_wide=False):
    """忍刀开场的竖直蓝光包住棺木。用下沿估计落地高度，排除技能键和横向特效。"""
    blue = cv2.inRange(frame.hsv[182:732, 430:1220], (92, 30, 190), (126, 218, 255))
    found = None
    for x, y, w, h, n in cv2.connectedComponentsWithStats(blue)[2][1:]:
        if not (210 <= w <= 550 and 265 <= h <= 410 and 25000 <= n <= 86000):
            continue
        cx, bottom = int(430 + x + w // 2), int(182 + y + h)
        if w > 415:
            # 落地蓝光和脚圈连成一片时，下沿会偏宽。只按上端独立的窄光柱确定横坐标。
            if not allow_wide or h < 330 or bottom < 640:
                continue
            top = blue[y:y+h//5, x:x+w]
            stem = np.flatnonzero((top > 0).sum(axis=0) >= h//15)
            if (not 65 <= len(stem) <= 160
                    or stem[-1] - stem[0] > 175 or abs(stem.mean() - w//2) > 70
                    or cv2.countNonZero(top) > 13000):
                continue
            cx = int(430 + x + (stem[0] + stem[-1] + 1) // 2)
            # 比常规光柱还宽时，只有左侧被队友脚圈拖长才允许按右侧光柱定位。
            if w > 495 and (cx - (430 + x + w // 2) < 40 or not _swords_base_ally(frame, 430 + x, bottom)):
                continue
        if not (585 <= cx <= 1120 and 600 <= bottom <= 705):
            continue
        light = frame.hsv[bottom-284:bottom-40, cx-75:cx+75]
        if (cv2.countNonZero(cv2.inRange(light, (0, 0, 202), (179, 90, 255))) < 9500
                or cv2.countNonZero(blue[y:y+h//3, x:x+w]) < 6000):
            continue
        if found:
            return
        found = cx, min(650, bottom - 16)
    return found


def _swords_stacked_rings(frame, feet, ring):
    """下排队友的暗蓝圈更完整时，用上方青圈的左右弧和下沿复核本号。"""
    other = frame.feet
    if not other or abs(other[0] - feet[0]) > 45 or not 48 <= other[1] - feet[1] <= 90:
        return False
    x, y = other
    lower = frame.hsv[y-29:y+30, x-76:x+77]
    if (cv2.countNonZero(player_glow(lower)) >= 100
            or cv2.countNonZero(frame.foot_ring_mask(y-29, y+30)[:, x-76:x+77]) < 900):
        return False
    # 上排残光须贴合小圈轮廓，不能把队友身上的亮斑算成自己的脚圈。
    rim = cv2.ellipse(np.zeros_like(ring), (70, 31), (62, 20), 0, 0, 360, 255, 12)
    arcs = cv2.bitwise_and(ring, rim)
    return (cv2.countNonZero(arcs) >= max(380, .85 * cv2.countNonZero(ring))
            and min(cv2.countNonZero(part) for part in (arcs[:, :40], arcs[:, -40:], arcs[44:, 40:101])) >= 80)


_SHADED_RING = cv2.ellipse(np.zeros((77, 209), np.uint8), (104, 38), (98, 32), 0, 0, 360, 255, 7)


def _shaded_swords_spawn(frame):
    """队友盖住上排小圈时，在大圈的两段暗弧内侧复核本号残留的亮青色。"""
    if frame.impact_flash or verified_squad_feet(frame):
        return
    dim = cv2.inRange(frame.hsv[472:590, 270:552], (85, 40, 85), (111, 255, 210))
    _, score, _, (u, v) = cv2.minMaxLoc(cv2.matchTemplate(dim, _SHADED_RING, cv2.TM_CCOEFF_NORMED))
    if score < .28:
        return
    ring = cv2.bitwise_and(dim[v:v+77, u:u+209], _SHADED_RING)
    if min(cv2.countNonZero(ring[:, :55]), cv2.countNonZero(ring[:, -55:])) < 380:
        return
    x, y = u + 374, v + 510
    glow = player_glow(frame.hsv[y-33:y+34, x-88:x+89])
    # 小圈只剩一侧。亮点须聚在弧线上，不能把衣服中央的光斑当作本号。
    inner = glow[19:48, 5:34], glow[19:48, -34:-5]
    peak = max(int(cv2.connectedComponentsWithStats(part)[2][1:, 4].max(initial=0)) for part in inner)
    if peak < 16 or cv2.countNonZero(glow) > peak + 20:
        return
    # 同时确认前方和下排两个队友的深蓝圈。任一处有亮青色都放弃推断。
    for area in (frame.hsv[y+21:y+82, x+99:x+229], frame.hsv[y+55:y+126, x-83:x+83]):
        blue = cv2.inRange(area, (97, 88, 97), (112, 255, 226))
        if cv2.countNonZero(blue) < 1800 or cv2.countNonZero(player_glow(area)) > 60:
            return
    return x, y


def _covered_swords_spawn(frame, target):
    """忍刀战开场，队友可能先挡住上排或中排青圈的中段，随后完全盖住它。"""
    if target[0] < 925 or target[1] < 600 or brothers_banner(frame):
        return
    if any(RaidMember._bar_at(frame, row) != (row, 0) for row in (433, 480)):
        return
    feet = small_player_feet(frame, .30)
    if not feet:
        upper = _shaded_swords_spawn(frame)
        return approach(upper, target) if upper else None
    if not 350 <= feet[0] <= 470:
        return
    x, y = feet
    if not (510 <= y <= 550 or 565 <= y <= 590):
        return
    ring = player_glow(frame.hsv[y-31:y+32, x-70:x+71])
    center = cv2.countNonZero(ring[:, 45:96])
    weaker = min(cv2.countNonZero(ring[:, :40]), cv2.countNonZero(ring[:, -40:]))
    # 衣摆下可能露出一小段青圈。中段多于零星亮点时，两边都要比中段亮得多。
    covered = weaker >= 135 and center <= 60 and (center <= 24 or weaker >= 6 * center)
    if not covered and not _swords_stacked_rings(frame, feet, ring):
        return
    return approach(feet, target)


def _swords_strike(frame, target):
    """再不斩现身时蓝光尚未消失。光柱左侧地面出现向左的红色折角后即可出招。"""
    x, y = target
    ground = frame.hsv[y-160:y+20, x-390:x-110]
    red = cv2.inRange(ground, (0, 75, 130), (9, 255, 255))
    red |= cv2.inRange(ground, (173, 75, 130), (179, 255, 255))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(red)
    for index, (left, top, w, h, area) in enumerate(stats[1:], 1):
        if not (66 <= w <= 140 and 32 <= h <= 70 and 1.6 * h <= w <= 2.8 * h
                and .22 * w * h <= area <= .54 * w * h):
            continue
        # 尖端在左下，长边向右上延伸，短边折回。排除横带、衣服和反向的亮边。
        mark = labels[top:top+h, left:left+w] == index
        edge = np.argmax(mark, axis=1)
        tip = int(np.argmin(edge))
        if (.45 * h < tip < .8 * h and edge[h // 8] > .5 * w and edge[7 * h // 8] > .14 * w
                and not mark[tip, 3 * w // 5:].any()):
            return True
    return False


def _swords_crossing_step(frame):
    """前两行名牌重叠时只校正下排首步，不把遮住的那一行记成零伤。"""
    if (frame.impact_flash or brothers_banner(frame) or RaidMember._bar_at(frame, 433) is not None
            or RaidMember._bar_at(frame, 418) != (418, 0) or RaidMember._bar_at(frame, 480) != (480, 0)):
        return
    # 滑动中的两条名牌共用一段暗槽。任一位置已有橙条，或槽位被遮住，都保留原逻辑。
    board = frame.bgr[410:470, 29:221]
    if cv2.countNonZero(cv2.inRange(board, (0, 25, 135), (90, 180, 255))) >= 4:
        return
    dark = np.flatnonzero(board[:, 6:-5].max(axis=(1, 2)) < 48)
    if not (10 <= len(dark) <= 22 and 20 <= dark[0] and dark[-1] <= 47 and dark[-1] - dark[0] < len(dark) + 2):
        return
    feet = small_player_feet(frame, .48)
    if not feet or not (350 <= feet[0] <= 470 and 595 <= feet[1] <= 635) or squad_feet(frame):
        return
    x, y = feet
    ring = player_glow(frame.hsv[y-29:y+30, x-75:x+76])
    if (min(cv2.countNonZero(ring[:, :40]), cv2.countNonZero(ring[:, -40:])) < 250
            or cv2.countNonZero(ring[-17:, 35:-35]) < 200 or cv2.countNonZero(ring[20:39, 45:-45]) > 40):
        return
    target = _swords_summon(frame)
    if target and target[0] >= 925 and 0 <= target[1] - y <= 55:
        return approach(feet, target)


def swords_entry(frame, elapsed, last_move):
    """只在未见伤害、召唤光柱仍在时调整开场。首领出现后不沿用光柱位置。"""
    if (not .90 <= elapsed < 3.4 or not frame.attack_button or swords_score(frame) < .80
            or frame.has('war_charge', .78)):
        return
    first = RaidMember._bar_at(frame, 386)
    if first != (386, 0):
        # 开场排行逐行滑入。首行未到位时只在第一次走位前复读，重叠时单独核对下排出生位。
        if first is not None or last_move is not None or elapsed >= 1.8:
            return
        shifted = RaidMember._bar_at(frame, 396)
        if shifted is None and elapsed >= 1.12:
            return _swords_crossing_step(frame)
        if shifted != (396, 0) or RaidMember._bar_at(frame, 480) != (480, 0):
            return
        # 前两名换位时第二行会上浮。正常位置有伤害时不能拿上方的零覆盖它。
        second = RaidMember._bar_at(frame, 433)
        if second != (433, 0) and (second is not None or RaidMember._bar_at(frame, 418) != (418, 0)):
            return
    # 首步后光柱可能和已经出场的首领重叠，不能因为宽光柱而延迟出招。
    target = _swords_summon(frame, allow_wide=last_move is None and elapsed < 1.8)
    if not target:
        return
    if last_move is not None and elapsed >= 1.8 and _swords_strike(frame, target):
        return
    # 只在首次走位前、三行明确为零时，趁两侧青弧仍可见按出生位置靠近。
    if last_move is None and elapsed < 1.8 and first == (386, 0):
        move = _covered_swords_spawn(frame, target)
        if move:
            return move
    if elapsed < 1.12:
        return
    feet = verified_squad_feet(frame)
    if (feet and feet[0] > 580 and last_move is None and elapsed < 1.8
            and target[0] > 900 and target[1] >= 600):
        # 棺木蓝光擦到前排队友的暗圈时，复核后方出生位上更清晰的本号小圈。
        x, y = feet
        light = player_glow(frame.hsv[y-29:y+30, x-76:x+77])
        small = small_player_feet(frame, .48)
        if (cv2.countNonZero(light) < 250 and small and 350 <= small[0] <= 480
                and 590 <= small[1] <= 625 and x - small[0] > 150):
            feet = small
    if feet and 350 <= feet[0] <= 580 and 445 <= feet[1] <= 625 and target[0] - feet[0] > 145:
        # 先前按默认出生点走过，但仍明显在上排时，趁首领还在出场只补一次纵向偏差。
        if last_move is None or (elapsed - last_move > 1.2 and target[1] - feet[1] > 95):
            return approach(feet, target)
    if last_move is not None or elapsed >= 1.8:
        return 'wait'


def _upper_swords_feet(frame):
    """远景压缩会冲淡小圈。上排只补认中间暗、上下弧与两侧亮边都在的脚圈。"""
    feet = small_player_feet(frame, .36)
    if not feet or not (235 <= feet[0] <= 1170 and 475 <= feet[1] <= 550):
        return
    x, y = feet
    ring = player_glow(frame.hsv[y-30:y+31, x-70:x+71])
    if (cv2.countNonZero(ring[21:-21, 42:-42]) < 65
            and cv2.countNonZero(ring[:19, 28:-28]) >= 24
            and cv2.countNonZero(ring[-19:, 28:-28]) >= 80
            and min(cv2.countNonZero(ring[:, :38]), cv2.countNonZero(ring[:, -38:])) >= 95):
        return feet


def war_opening(frame, elapsed, *, zetsu=False, support=False):
    # 小战第三排从左下角出生，开场横幅还在时不能走。先靠近敌人，再放技能。
    # 只有看清白绝关卡时才把左侧其余两排也算作出生位。
    if zetsu:
        feet = verified_squad_feet(frame) or _zetsu_wave_feet(frame)
        if not feet and .75 <= elapsed < 1.8:
            feet = _zetsu_lower_spawn(frame)
    else:
        glow = player_glow(frame.hsv[298:759])
        score, x, y = field_circle(glow, PLAYER_RING)
        feet = (x, y) if score > .42 and 640 <= y <= 700 else None
        # 中排比阿斯玛落点高约一排。等开场横幅退出，复核本号亮圈与右侧召唤光柱。
        if support and elapsed >= 1.12 and score >= .38 and 365 <= x <= 530 and 551 <= y <= 587:
            own = war_feet(frame)
            if own and abs(own[0] - x) <= 22 and abs(own[1] - y) <= 15:
                pillar = cv2.inRange(frame.hsv[310:610, 1020:1335], (89, 80, 190), (126, 255, 255))
                row = y - 298
                glow[row-55:row+55, x-120:x+120] = 0
                if (np.count_nonzero((pillar > 0).sum(axis=0) > 175) >= 14
                        and field_circle(glow, PLAYER_RING)[0] < .38):
                    return approach(own, (960, 640))
    if feet and 350 <= feet[0] <= (630 if zetsu else 580) and 425 <= feet[1] <= 700:
        if elapsed < .75:
            return 'wait'
        # 阿斯玛的召唤落点在下排。沿用忍刀的右上走位会越过一整排，首轮技能全部打空。
        return approach(feet, (960, 640) if support else (916, 538))
    if zetsu:
        return

    # 开场黑带只露出半个头像时先等一帧，能确认后才从左侧往场中靠近。
    swords = swords_score(frame)
    if elapsed < 1.12:
        return 'wait' if swords >= .52 else None
    if swords >= .80:
        feet = squad_feet(frame)
        if not feet:
            # 远景上排出生时已经靠近上沿，不能再按左下出生位向右上走。
            small = _upper_swords_feet(frame)
            if small and 350 <= small[0] <= 580:
                return approach(small, (916, 550))
            return 575, 727, 690
        if feet[0] < 760:
            return approach(feet, (916, 538))


_SWORD_RING = cv2.ellipse(np.zeros((41, 101), np.uint8), (50, 20), (40, 12), 0, 0, 360, 255, -1)


def _swords_field(frame):
    field = cv2.inRange(frame.hsv[298:780], (0, 75, 125), (25, 255, 255))
    field[732-298:, 200:930] = 0
    field[372-298:530-298, :226] = 0
    field[600-298:, 940:] = 0
    field[427-298:, 1150:] = 0
    return field


def _swords_target(frame):
    """忍刀首领会在下沿贴近血条。只认两侧红边和中间黄光齐全的椭圆。"""
    field = _swords_field(frame)
    score, x, y = field_circle(field, _SWORD_RING)
    if score < .65 or not 429 <= y <= 720:
        return
    area = frame.hsv[y-27:y+28, x-83:x+84]
    rim = cv2.inRange(area, (0, 116, 105), (9, 255, 255))
    core = cv2.inRange(area[12:43, 44:-44], (9, 95, 204), (29, 255, 255))
    if (min(cv2.countNonZero(rim[:, :44]), cv2.countNonZero(rim[:, -44:])) >= 400
            and cv2.countNonZero(core) >= 850):
        return x, y


def swords_wall_ring(frame):
    """忍刀战贴住右墙时，衣摆会挡住上弧。下弧向右下延伸到边界，左侧还有较暗的蓝边。"""
    if not frame.attack_button or frame.impact_flash or swords_score(frame) < .80:
        return
    edge = frame.hsv[460:710, 1360:]
    glow = player_glow(edge)
    total = cv2.countNonZero(glow)
    if not 280 <= total <= 920:
        return
    _, labels, stats, _ = cv2.connectedComponentsWithStats(glow)
    for i, (x, y, w, h, n) in enumerate(stats[1:], 1):
        if not (x + w >= 79 and 49 <= w <= 76 and 12 <= h <= 24 and 280 <= n <= 760
                and 45 <= y <= 210 and total - n <= 135):
            continue
        # 三段都须连贯，弧线越靠右越平。排除水平亮线、斜向剑光和大片蓝光。
        arc = labels[y:y+h, x:x+w] == i
        bands = [np.nonzero(part)[0] for part in np.array_split(arc, 3, axis=1)]
        if min(len(part) for part in bands) < 55:
            continue
        a, b, c = (np.median(part) for part in bands)
        if not (3 <= b - a <= 10 and 1 <= c - b <= 6 and 6 <= c - a <= 15):
            continue
        rim = cv2.inRange(edge[y-32:y], (85, 50, 100), (107, 255, 255))
        if cv2.countNonZero(rim[:, :26]) < 75 or cv2.countNonZero(rim[-14:, -32:]) > 30:
            continue
        return 1439, 460 + int(y) - 12


def swords_corner_step(frame):
    """忍刀战奥义键挡住上排脚圈时，核对右侧两层青弧和左下摇杆后方的敌方红圈。"""
    if not frame.attack_button or frame.impact_flash or swords_score(frame) < .80:
        return
    edge = frame.hsv[430:570, 1360:]
    light = cv2.inRange(edge, (85, 60, 155), (99, 255, 255))
    if not 90 <= cv2.countNonZero(light) <= 410:
        return
    arcs = [r for r in cv2.connectedComponentsWithStats(light)[2][1:].tolist() if r[4] >= 85]
    if len(arcs) != 1:
        return
    x, y, w, h, n = arcs[0]
    if not (18 <= x <= 48 and 24 <= y <= 90 and 8 <= w <= 22 and 15 <= h <= 31
            and w < h and .30 * w * h <= n <= .84 * w * h):
        return
    # 鞋尖外侧还有一条向右上方延伸的蓝边。单独的暗斑或技能键不能定位本号。
    rim = cv2.inRange(edge, (97, 39, 103), (108, 255, 142))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(rim)
    for i, (u, v, a, b, size) in enumerate(stats[1:].tolist(), 1):
        if not (4 <= u - x - w <= 18 and -9 <= v - y - h <= 6
                and 12 <= a <= 32 and 8 <= b <= 24 and 36 <= size <= .5 * a * b):
            continue
        arc = labels[v:v+b, u:u+a] == i
        left, right = (np.nonzero(part)[0] for part in np.array_split(arc, 2, axis=1))
        if min(len(left), len(right)) >= 13 and 3 <= np.median(left) - np.median(right) <= 13:
            break
    else:
        return
    # 只用左下独立、两侧和上下红边均可见的红圈。刀光把橙心切成两半时仍须核对总面积。
    origin = 552
    field = frame.hsv[origin:774, :940]
    mask = (cv2.inRange(field, (0, 65, 125), (25, 255, 255))
            | cv2.inRange(field, (172, 80, 125), (179, 255, 255)))
    mask[732-origin:, 200:] = 0
    score, cx, row = field_circle(mask, _SWORD_RING)
    row -= 298
    cy = row + origin
    if score < .47 or not (110 <= cx <= 420 and 652 <= cy <= 720):
        return
    mask[row-46:row+46, cx-105:cx+105] = 0
    if field_circle(mask, _SWORD_RING)[0] >= .45:
        return
    patch = frame.hsv[cy-29:cy+30, cx-85:cx+86]
    red = (cv2.inRange(patch, (0, 95, 145), (9, 255, 255))
           | cv2.inRange(patch, (172, 95, 145), (179, 255, 255)))
    core = cv2.inRange(patch[9:49, 40:-40], (9, 53, 193), (31, 255, 255))
    if (min(cv2.countNonZero(red[:, :53]), cv2.countNonZero(red[:, -53:])) < 360
            or min(cv2.countNonZero(red[:23]), cv2.countNonZero(red[-23:])) < 510
            or cv2.countNonZero(core) < 510):
        return
    # 以脚圈横向半径估算被按键遮住的中心。
    feet = 1360 + x + w // 2 - 80, 430 + y + h // 2
    return approach(feet, (cx, cy))


def swords_side_step(frame):
    """右墙只露出脚圈左半边时，须同排左侧同时出现唯一的首领红圈。"""
    if (not frame.attack_button or frame.impact_flash or frame.has('war_charge', .78)
            or swords_score(frame) < .80):
        return
    edge = frame.hsv[515:685, 1360:]
    light = cv2.inRange(edge, (85, 42, 160), (100, 255, 255))
    total = cv2.countNonZero(light)
    if not 310 <= total <= 930:
        return
    # 上下两端向右展开，中间朝左凸。排除队友的暗圈、鞋尖、一条斜线和整片闪光。
    _, labels, stats, _ = cv2.connectedComponentsWithStats(light)
    for i, (u, v, w, h, n) in enumerate(stats[1:].tolist(), 1):
        if not (u <= 23 and 30 <= w <= 61 and 32 <= h <= 54 and 300 <= n <= 825
                and .16 * w * h <= n <= .49 * w * h and total - n <= 120):
            continue
        arc = labels[v:v+h, u:u+w] == i
        if arc[h//3:2*h//3, w//2:].any() or cv2.countNonZero(player_glow(edge[v:v+h, u:u+w])) < 70:
            return
        bands = [np.nonzero(part)[1] for part in np.array_split(arc, 3)]
        if min(len(band) for band in bands) < 60:
            return
        top, middle, bottom = (np.median(band) for band in bands)
        if middle > w * .28 or min(top, bottom) - middle < 7:
            return
        return _swords_side_target(frame, 515 + v + h // 2)


def _swords_side_target(frame, row):
    # 摇杆边上的红圈可能被队友盖住一半，须有上下两条红边、橙心及左右残边。
    field = _swords_field(frame)
    score, x, y = field_circle(field, _SWORD_RING)
    if score < .60 or not 270 <= x <= 535 or abs(y - row) > 40:
        return
    field[y-298-48:y-298+48, x-102:x+102] = 0
    if field_circle(field, _SWORD_RING)[0] >= .52:
        return
    area = frame.hsv[y-27:y+28, x-83:x+84]
    rim = (cv2.inRange(area, (0, 90, 165), (10, 255, 255))
           | cv2.inRange(area, (172, 95, 145), (179, 255, 255)))
    core = cv2.inRange(area[12:43, 44:-44], (9, 95, 204), (29, 255, 255))
    if (min(cv2.countNonZero(rim[:, :43]), cv2.countNonZero(rim[:, -43:])) >= 275
            and min(cv2.countNonZero(rim[:19]), cv2.countNonZero(rim[-19:])) >= 625
            and cv2.countNonZero(core) >= 850):
        return approach((1439, row), (x, y))


def swords_lane_step(frame, previous):
    """击退后脚圈被白光盖住时，用上一帧的位置核对本帧的亮弧，只追同排清楚的红圈。"""
    if not frame.attack_button or swords_score(frame) < .80:
        return
    feet = small_player_feet(frame, .32)
    if not feet:
        return
    x, y = feet
    if (not 235 <= x <= 1170 or not 550 < y < 650
            or abs(x - previous[0]) > 26 or abs(y - previous[1]) > 16):
        return
    ring = player_glow(frame.hsv[y-33:y+34, x-79:x+80])
    if (cv2.countNonZero(ring[22:-22, 44:-44]) > 64
            or cv2.countNonZero(ring[-21:, 25:-25]) < 150
            or min(cv2.countNonZero(ring[:, :38]), cv2.countNonZero(ring[:, -38:])) < 70):
        return
    target = _swords_target(frame)
    if target and abs(target[0] - x) > 200 and abs(target[1] - y) <= 55:
        return approach(feet, target)


def swords_turnaround(frame, last_x):
    """同排追击后首领可能穿到背后。只在双方位置重新看清时提前回身。"""
    if not frame.attack_button or frame.has('war_charge', .78) or swords_score(frame) < .80:
        return
    feet = verified_squad_feet(frame)
    target = feet and _swords_target(frame)
    if target and abs(target[0] - feet[0]) > 200 and (last_x - 328) * (target[0] - feet[0]) < 0:
        return approach(feet, target)


def swords_recovery(frame, *, zero=False, edge_only=False, chased=False):
    """忍刀战只按本帧可信的本号脚圈纠偏。冲撞预警中不能主动走进红带。"""
    # 较弱的预警只阻止回场，不据此主动躲避或暂停攻击。
    if frame.has('war_charge', .78) or frame.impact_flash:
        return
    feet = verified_squad_feet(frame)
    if not feet and zero:
        feet = _upper_swords_feet(frame)
    if not feet:
        return
    x, y = feet
    if edge_only and abs(x - 720) <= 570:
        return
    target = _swords_target(frame)
    if target:
        if abs(target[0] - x) > 165 or abs(target[1] - y) > 60:
            return approach(feet, target)
        return
    if chased:
        # 刚追到屏外的首领，虚弱时红圈会变暗。不能因为箭头消失就折返。
        return
    if not zero:
        # 已打出过伤害，低占比本身不足以换排。保留原来的贴边回场距离。
        return approach(feet, (724, 525)) if abs(x - 720) > 380 else None
    # 上下排与首领错开时，单纯左右横移始终打不到。靠近中线就只调整纵向。
    if abs(x - 720) > 380 or y <= 530 or y >= 650:
        return approach(feet, (x if abs(x - 720) < 170 else 720, 600))


class ZetsuRecovery:
    """白绝小战连续零伤、没有追击箭头时，校正站位和朝向。"""

    def __init__(self):
        self.previous = None
        self.last_chase = None
        self.turn = 1
        self.arrows = ()
        self.arrow_at = None
        self.wave = None

    def wave_opening(self, frame, elapsed, damage):
        """红字或灰色技能键下不提早走位。确认已开战后，按当前脚圈走一次。"""
        last, self.wave = self.wave, None
        if (not .75 <= elapsed < 4.8 or (not last and elapsed >= 1.8) or frame.impact_flash
                or not frame.attack_button or damage not in ((386, 0), (433, 0), (480, 0))
                or any(RaidMember._bar_at(frame, row) != (row, 0) for row in (386, 433, 480))):
            return
        if not last:
            side = enemy_side(frame)
            if side == 'left' or brothers_banner(frame):
                return
            if _zetsu_wave_banner(frame):
                feet = _zetsu_upper_spawn(frame)
                if not feet:
                    # 下排有完整亮圈时，先核对被第一波红字压暗的圈，避免用到邻排队友。
                    current = verified_squad_feet(frame)
                    if current and 350 <= current[0] <= 470 and 616 <= current[1] <= 675:
                        dim = _zetsu_wave_feet(frame)
                        if dim and abs(dim[0] - current[0]) <= 18 and abs(dim[1] - current[1]) <= 12:
                            feet = current
                if feet:
                    self.wave = elapsed, feet, 'wave'
                    return 'wait'
            elif not side and _zetsu_skills(frame, enabled=False):
                # 第一波红字已消失，开战横幅也可能落在两帧之间。此时摇杆尚未生效。
                feet = verified_squad_feet(frame)
                if feet and 350 <= feet[0] <= 470 and 616 <= feet[1] <= 675:
                    self.wave = elapsed, feet, 'gray'
                    return 'wait'
            return
        seen, (x, y), state = last
        lower = y >= 616
        if not 0 < elapsed - seen <= (2 if lower else 1.65):
            return
        side = enemy_side(frame)
        if side == 'left':
            return
        if brothers_banner(frame):
            self.wave = elapsed, (x, y), 'ready' if side == 'right' else state
            return 'wait'
        if state != 'ready':
            lit = (state == 'gray' and side == 'right' and 2.2 <= elapsed <= 3.8
                   and _zetsu_skills(frame, enabled=True))
            if not lit:
                if elapsed < 2.8:
                    self.wave = elapsed, (x, y), state
                    return 'wait'
                return
        # 开战后下排仍应看得见右箭头和原位亮弧，不能沿用开战前的位置。
        if lower and side != 'right':
            return
        feet = _zetsu_lower_ring(frame, recheck=True) if lower else _zetsu_upper_spawn(frame)
        if feet and abs(feet[0] - x) <= 18 and abs(feet[1] - y) <= 12:
            return approach(feet, (916, 538))

    def observe_arrow(self, side, elapsed):
        # 只记经过追击逻辑复核的方向，不保留画面。长停顿后的箭头另算。
        if self.arrow_at is None or not 0 < elapsed - self.arrow_at <= 1.3:
            self.arrows = ()
        self.arrows = (*self.arrows[-3:], side)
        self.arrow_at = elapsed

    def chased(self, move, elapsed):
        # 已沿箭头追过。箭头消失后若仍连续零伤且看不清脚圈，先短推回身，避免再次同向冲过头。
        self.previous = None
        self.last_chase = elapsed, move[0]
        self.arrows = ()

    def step(self, feet, elapsed):
        arrows, self.arrows = self.arrows, ()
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
        # 箭头按同一方向亮、灭、亮、灭时，恰好可能在灭的一帧反向试探。
        # 看不清脚圈时让过这一次反向短推。仍须连续确认两帧才能追击。
        opposite = 'right' if self.turn < 0 else 'left'
        if not feet and arrows == (opposite, None, opposite, None):
            return None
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


def war_feet(frame):
    """强光掠过排行时也会留下蓝色半圈。中心暗可能只是排行文字的遮罩。"""
    feet = verified_squad_feet(frame)
    if feet:
        x, y = feet
        area = frame.hsv[y-38:y+39, max(0, x-90):x+91]
        if cv2.countNonZero(cv2.inRange(area, (0, 0, 233), (179, 36, 255))) > area.shape[0] * area.shape[1] // 4:
            arc = player_glow(frame.hsv[y-38:y+39, max(0, x-51):x+52])
            if min(cv2.countNonZero(arc[:23]), cv2.countNonZero(arc[-23:])) < 55:
                return
    return feet


def _support_target(frame):
    """阿斯玛的地面红圈比忍刀的宽。只认同时露出橙黄中心和大片红边的单一落点。"""
    ground = frame.hsv[414:710, :1190]
    yellow = cv2.inRange(ground, (8, 92, 226), (31, 255, 255))
    _, _, stats, _ = cv2.connectedComponentsWithStats(yellow)
    found = None
    for x, y, w, h, n in stats[1:]:
        if not (55 <= w <= 158 and 18 <= h <= 56 and n >= 1250 and w > 2 * h):
            continue
        cx, cy = int(x + w//2), int(y + h//2 + 414)
        if (cx < 240 and cy < 560) or (cx > 910 and cy > 585):
            continue
        area = frame.hsv[cy-44:cy+44, max(0, cx-100):cx+100]
        red = cv2.inRange(area, (0, 122, 145), (7, 255, 255))
        mid = red.shape[1] // 2
        if (cv2.countNonZero(red) >= 2700
                and min(cv2.countNonZero(red[:, :mid]), cv2.countNonZero(red[:, mid:])) >= 650):
            if found:
                return
            found = cx, cy
    return found


def _asuma_dust_step(frame, feet):
    """本号被推到左边时，落地扬尘会盖住下排红圈的上半截。"""
    x, y = feet
    if not (215 <= x <= 340 and 520 <= y <= 595) or frame.impact_flash:
        return
    area = frame.hsv[570:733, 270:950]
    orange = cv2.inRange(area, (8, 85, 205), (32, 255, 255))
    targets = []
    for u, v, w, h, n in cv2.connectedComponentsWithStats(orange)[2][1:].tolist():
        if not (108 <= w <= 158 and 14 <= h <= 27 and n >= .44*w*h
                and 55 <= v <= 112 and 52 <= u and u+w+52 <= area.shape[1]):
            continue
        # 扁橙心上方紧贴横向浅色尘带，左右红边都要露出，排除火光和单边残影。
        dust = cv2.inRange(area[v-20:v, u:u+w], (0, 0, 173), (179, 68, 255))
        rim = cv2.inRange(area[v:v+34, u-52:u+w+52], (0, 105, 136), (9, 255, 255))
        if (cv2.countNonZero(dust) >= .75 * dust.size
                and min(cv2.countNonZero(rim[:, :52]), cv2.countNonZero(rim[:, -52:])) >= 320):
            targets.append((270 + u + w//2, 570 + v))
    if len(targets) == 1 and 130 <= targets[0][0] - x <= 470 and 63 <= targets[0][1] - y <= 158:
        return approach(feet, targets[0])


def asuma_portrait_step(frame, feet, *, checked=False):
    """阿斯玛落在下排时，队友和血条头像可能挡住红圈两端。只用上下红边都露出的橙心补纵向步。"""
    if not feet or not (390 <= feet[0] <= 1150 and 440 <= feet[1] <= 568):
        return
    if not checked and _support_target(frame):
        return
    area = frame.hsv[590:730, 240:840]
    core = cv2.inRange(area, (8, 92, 222), (32, 255, 255))
    red = cv2.inRange(area, (0, 85, 142), (9, 255, 255))
    target = None
    for u, v, w, h, n in cv2.connectedComponentsWithStats(core)[2][1:].tolist():
        if not (56 <= w <= 111 and 31 <= h <= 49 and w > 1.4 * h and 1200 <= n <= 4200
                and n >= .55 * w * h and v >= 26 and v + h <= 118):
            continue
        above = red[v-26:v, u:u+w]
        below = red[v+h:v+h+22, u:u+w]
        if (cv2.countNonZero(above) < 580 or cv2.countNonZero(below) < 225
                or above.any(axis=0).sum() < .70 * w or below.any(axis=0).sum() < .5 * w):
            continue
        if target:
            return
        target = 240 + u + w//2, 590 + v + h//2
    if target and 724 <= target[0] <= 803 and 95 <= target[1] - feet[1] <= 182:
        return approach(feet, target)


def _joystick_target(frame):
    """阿斯玛的红圈被摇杆挡住左半边时，核对剩余橙心、上下红边和右侧外沿。"""
    area = frame.hsv[552:733, 135:520]
    rim = cv2.inRange(area, (0, 122, 145), (7, 255, 255))
    found = None
    for x, y, w, h, n in cv2.connectedComponentsWithStats(rim)[2][1:]:
        if not (134 <= w <= 230 and 48 <= h <= 98 and w >= 2 * h and 2000 <= n <= 9100):
            continue
        cx, cy = int(x + w // 2), int(y + h // 2)
        if not (105 <= cx <= 220 and 62 <= cy <= 141):
            continue
        red = rim[y:y+h, x:x+w]
        core = cv2.inRange(area[cy-24:cy+26, cx-27:cx+67], (8, 92, 221), (32, 255, 255))
        if (cv2.countNonZero(core) < 780 or cv2.countNonZero(red[:h // 3]) < 450
                or cv2.countNonZero(red[-(h // 3):]) < 680 or cv2.countNonZero(red[:, 2 * w // 3:]) < 820):
            continue
        if found:
            return
        found = cx + 135, cy + 552
    return found


def _asuma_feet(frame):
    """左下队友的暗蓝圈被白光扫过时，下沿会短暂变青。不能据此向右回中。"""
    feet = war_feet(frame)
    if feet and feet[0] <= 225 and 545 <= feet[1] <= 660:
        x, y = feet
        patch = frame.hsv[y-38:y+39, max(0, x-90):x+91]
        glow = player_glow(patch)
        if (cv2.countNonZero(glow[:23]) < 30 and cv2.countNonZero(glow[-23:]) >= 125
                and cv2.countNonZero(cv2.inRange(patch, (85, 37, 216), (99, 255, 255))) < 65
                and cv2.countNonZero(cv2.inRange(patch, (96, 86, 86), (112, 255, 218))) >= 600):
            return
    return feet


def asuma_short_return(frame):
    """末名极短条消失后只认本帧的贴墙脚圈。目标已经靠近时不离开。"""
    feet = _asuma_feet(frame)
    if not feet or abs(feet[0] - 720) <= 550 or not 430 <= feet[1] <= 650:
        return
    target = _support_target(frame)
    if target and abs(target[0] - feet[0]) < 210:
        return
    return approach(feet, target or (724, 525))


def _support_below_buttons(frame, feet):
    """本号在奥义键后、阿斯玛在普攻键后时，分开核对上排青圈两侧和下排露出的半个红圈。"""
    if frame.impact_flash:
        return
    # 普攻键挡住了右半圈。左侧红边要包住橙心，避免把按钮边缘或横向火焰当成目标。
    area = frame.hsv[573:714, 1040:1200]
    red = cv2.inRange(area, (0, 86, 145), (9, 255, 255))
    parts = [box for box in cv2.connectedComponentsWithStats(red)[2][1:] if box[4] >= 650]
    if len(parts) != 1:
        return
    u, v, w, h, n = map(int, parts[0])
    if not (1400 <= n <= 3900 and 60 <= w <= 110 and 46 <= h <= 85
            and u + w >= 154 and v >= 4 and v + h < 138):
        return
    rim = red[v:v+h, u:u+w]
    core = cv2.inRange(area[v:v+h, u:u+w], (10, 92, 215), (31, 255, 255))
    if (min(cv2.countNonZero(rim[:h//3]), cv2.countNonZero(rim[-(h//3):])) < 260
            or cv2.countNonZero(rim[:, :w//3]) < 370
            or cv2.countNonZero(core[:, w//2:]) < 460 or cv2.countNonZero(core[:, :w//2]) > 70):
        return
    player = _support_button_feet(frame, feet)
    if player:
        # 从红圈左缘按地面圈半径估计中心，只纠正明显的上下错位。
        target = (1040 + u + 95, 573 + v + h//2)
        if 76 <= target[1] - player[1] <= 145:
            return approach(player, target)


def _support_button_feet(frame, feet, *, partial=False):
    """奥义键遮挡时核对青圈两翼、空心和其他候选。较短的弧只能用于跨帧复查。"""
    blue = player_glow(frame.hsv[298:759])
    score, x, y = field_circle(blue, PLAYER_RING)
    if score < .36 or not (1275 <= x <= 1335 and 490 <= y <= 550):
        return
    if feet and (abs(feet[0] - x) > 46 or abs(feet[1] - y) > 24):
        return
    row = y - 298
    arc = blue[row-36:row+35, x-100:x+100]
    left, right = cv2.countNonZero(arc[:, :52]), cv2.countNonZero(arc[:, -52:])
    if (min(left, right) < (180 if partial else 330) or left + right < 580
            or cv2.countNonZero(arc[26:47, 124:147]) > 70):
        return
    blue[row-55:row+55, x-120:x+120] = 0
    if field_circle(blue, PLAYER_RING)[0] >= .40:
        return
    return x, y


def _asuma_dim_target(frame):
    """暗色特效压低了橙心亮度。只认下排四边完整、中心仍有亮色的单个红圈。"""
    lane = frame.hsv[520:722, :1190]
    red = cv2.inRange(lane, (0, 122, 145), (7, 255, 255))
    found = None
    for x, y, w, h, n in cv2.connectedComponentsWithStats(red)[2][1:].tolist():
        if not (155 <= w <= 226 and 59 <= h <= 95 and 2 * h <= w <= 3 * h and 3800 <= n <= 8800):
            continue
        cx, cy = x + w // 2, y + h // 2
        rim = red[y:y+h, x:x+w]
        if min(cv2.countNonZero(edge) for edge in (rim[:h//3], rim[-(h//3):],
                                                    rim[:, :w//4], rim[:, -(w//4):])) < 800:
            continue
        core = lane[cy-23:cy+24, cx-52:cx+53]
        if (cv2.countNonZero(cv2.inRange(core, (8, 92, 205), (32, 255, 255))) < 2400
                or cv2.countNonZero(cv2.inRange(core, (8, 92, 215), (32, 255, 255))) < 1100):
            continue
        if found:
            return
        found = cx, cy + 520
    return found


def asuma_wall_return(frame, *, low):
    """只在右侧技能键外沿看清本号脚圈、左下方也有独立敌方红圈时回身。"""
    if frame.impact_flash or war_feet(frame):
        return
    target = _support_target(frame)
    if target is None and low:
        target = _joystick_target(frame)
    dim = low and target is None
    if dim:
        target = _asuma_dim_target(frame)
    if not target or target[0] > 432 or target[1] < 565:
        return
    blue = player_glow(frame.hsv[298:759])
    score, x, y = field_circle(blue, PLAYER_RING)
    if score < .27 or not (1270 <= x <= 1330 and 573 <= y <= 654 and abs(y - target[1]) <= 88):
        return
    # 技能键右侧需要同时看到上弧和外弧。暗场还要核对下弧和高亮段，排除倒地和队友。
    row = y - 298
    arc = blue[row-38:row+39, x:x+109]
    if dim:
        bright = cv2.inRange(frame.hsv[y-38:y+39, x:x+109], (85, 37, 216), (99, 255, 255))
        if cv2.countNonZero(bright) < 360 or cv2.countNonZero(arc[-22:]) < 110:
            return
    if (cv2.countNonZero(arc[:22]) < (60 if dim else 135) or cv2.countNonZero(arc[23:52, 49:]) < 280
            or cv2.countNonZero(arc[27:49, :42]) > 60 or cv2.countNonZero(arc) > 1830):
        return
    blue[row-50:row+50, x-114:x+119] = 0
    if field_circle(blue, PLAYER_RING)[0] >= .40:
        return
    return approach((x, y), target)


def _support_pair(frame, previous):
    """岩石遮住下排红圈时，复核上排的淡青圈及朝向它的红圈外沿。"""
    dim = cv2.inRange(frame.hsv[298:759], (86, 30, 142), (106, 255, 255))
    score, x, y = field_circle(dim, PLAYER_RING)
    if score < .40:
        if not previous:
            return
        score, x, y = field_circle(player_glow(frame.hsv[298:759]), PLAYER_RING)
        if score < .25:
            return
    if not 435 <= y <= 555:
        return
    row = y - 298
    area = dim[row-41:row+42, x-50:x+51]
    if (cv2.countNonZero(area[32:51]) > 95
            or min(cv2.countNonZero(area[:24]), cv2.countNonZero(area[-24:])) < 205
            or cv2.countNonZero(player_glow(frame.hsv[y-40:y+41, x-100:x+101])) < 125):
        return
    lane = frame.hsv[y+54:y+167, 240:1130]
    rim = cv2.inRange(lane, (0, 85, 135), (12, 255, 255)) | cv2.inRange(lane, (172, 85, 135), (179, 255, 255))
    _, _, stats, _ = cv2.connectedComponentsWithStats(rim)
    target = None
    for u, v, w, h, n in stats[1:]:
        if not (39 <= w <= 95 and 28 <= h <= 70 and w >= h and 730 <= n <= .84 * w * h):
            continue
        edge = int(u + 240 + w//2)
        if abs(edge - x) < 200:
            continue
        if target:
            return
        target = edge + (-70 if x > edge else 70), int(y + 54 + v + h//2)
    if target:
        return (x, y), target


def _support_dim_wall(frame):
    """奥义键下沿会遮住青圈。先核对较暗的两翼，回场前还要看清本号的亮弧。"""
    if frame.impact_flash:
        return
    if cv2.countNonZero(cv2.inRange(frame.hsv[480:675, 1020:1230], (0, 86, 145), (9, 255, 255))) >= 250:
        return
    dim = cv2.inRange(frame.hsv[298:759], (85, 38, 158), (102, 255, 255))
    score, x, y = field_circle(dim[158:340, 1160:], PLAYER_RING)
    x, y = x + 1160, y + 158
    if score < .38 or not (1280 <= x <= 1330 and 554 <= y <= 587):
        return
    row = y - 298
    arc = dim[row-36:row+35, x-100:x+100]
    if (min(cv2.countNonZero(arc[:, :52]), cv2.countNonZero(arc[:, -52:])) < 500
            or cv2.countNonZero(arc[26:47, 124:147]) > 70):
        return
    dim[row-55:row+55, x-120:x+120] = 0
    if field_circle(dim, PLAYER_RING)[0] >= .38:
        return
    glow = player_glow(frame.hsv[y-36:y+35, x-100:x+100])
    return (x, y), cv2.countNonZero(glow) >= 180


def _support_outer_arc(frame):
    """普攻键外只剩一截本号脚圈。上弧用于记位置，下弧只能复核上一帧。"""
    if frame.impact_flash:
        return None
    red = cv2.inRange(frame.hsv[530:730, 1010:1200], (0, 86, 145), (9, 255, 255))
    if cv2.countNonZero(red) >= 250:
        return None
    blue = player_glow(frame.hsv[298:759])
    arc = blue[277:382, 1354:]
    if (not 380 <= cv2.countNonZero(arc) <= 1050 or cv2.countNonZero(arc[:, 53:]) > 55
            or cv2.countNonZero(blue[299:335, 1344:1362]) > 85):
        return None
    score, x, y = field_circle(blue[220:420, 1120:], PLAYER_RING)
    x, y = x + 1120, y + 220
    if score < .24 or not (1290 <= x <= 1330 and 605 <= y <= 638):
        return None
    upper, lower = cv2.countNonZero(arc[:45]), cv2.countNonZero(arc[50:])
    if min(upper, lower) > 155 or max(upper, lower) < 330:
        # 脚圈上移时，固定分界会把下弧也切进上半边。按圆心重分，只用于复核上帧的上弧。
        mid = y - 575
        upper, lower = cv2.countNonZero(arc[:mid-4]), cv2.countNonZero(arc[mid+4:])
        if score < .30 or upper > 155 or lower < max(270, 2 * upper):
            return None
    blue[256:402, 1190:] = 0
    if field_circle(blue, PLAYER_RING)[0] >= .38:
        return None
    return (x, y), upper > lower


def asuma_recovery(frame, previous, *, low=False, falling=False):
    """先看双方站位。只有半圈时需连续两帧都看清位置，失去定位就不横穿场地。"""
    feet = _asuma_feet(frame)
    target = _support_target(frame)
    if low and not feet and not target:
        arc = _support_outer_arc(frame)
        if arc:
            wall, upper = arc
            if upper:
                return (wall, None), None
            if (previous and previous[1] is None and abs(previous[0][0] - wall[0]) <= 15
                    and abs(previous[0][1] - wall[1]) <= 12):
                return None, approach(wall, (724, 525))
    if falling and not feet and not target:
        edge = _support_dim_wall(frame)
        if edge:
            wall, bright = edge
            if (bright and previous and previous[1] is None and previous[0][1] >= 554
                    and abs(previous[0][0] - wall[0]) <= 18 and abs(previous[0][1] - wall[1]) <= 12):
                return None, approach(wall, (724, 525))
            return (wall, None), None
    if previous and previous[1] is None and previous[0][1] >= 554:
        previous = None
    if low and not target and (not feet or feet[0] >= 1230):
        step = _support_below_buttons(frame, feet)
        if step and not _joystick_target(frame):
            return None, step
        # 近处没有红圈时，连续两帧确认本号停在同一处才回中。缺失的目标不和敌我双圈拼接。
        if (not feet and not frame.impact_flash
                and cv2.countNonZero(cv2.inRange(frame.hsv[573:714, 1040:1200], (0, 86, 145), (9, 255, 255))) < 260):
            wall = _support_button_feet(frame, feet, partial=True)
            if wall:
                if (previous and previous[1] is None and abs(previous[0][0] - wall[0]) <= 22
                        and abs(previous[0][1] - wall[1]) <= 15):
                    return None, approach(wall, (724, 525))
                return (wall, None), None
    if previous and previous[1] is None:
        previous = None
    if low and feet and abs(feet[0] - 720) > 380:
        return None, approach(feet, (724, 525))
    if target:
        if not feet and frame.feet and abs(frame.feet[0] - 720) > 555:
            # 强光遮住靠墙的脚圈时，独立核对同处的上下亮弧。远端必须有完整的敌方红圈。
            x, y = frame.feet
            arc = player_glow(frame.hsv[y-68:y+28, max(0, x-95):x+96])
            if (435 <= y <= 628 and abs(target[0] - x) > 650
                    and min(cv2.countNonZero(arc[:32]), cv2.countNonZero(arc[-32:])) > 350
                    and cv2.countNonZero(arc[39:55]) < 190):
                feet = frame.feet
        if feet and (abs(target[0] - feet[0]) > 165 or abs(target[1] - feet[1]) > 60):
            return None, approach(feet, target)
        return None, None
    if feet:
        step = asuma_portrait_step(frame, feet, checked=True) or _asuma_dust_step(frame, feet)
        if step:
            return None, step
        if not low and (abs(feet[0] - 720) > 380 or feet[1] >= 640):
            return None, approach(feet, (724, 525))
        return None, None
    pair = _support_pair(frame, previous)
    if pair and previous and all(abs(x - u) <= 180 and abs(y - v) < 36
                                 for (x, y), (u, v) in zip(previous, pair)):
        return None, approach(*pair)
    return pair, None


def shadow_wall_ring(frame):
    """烟雾压暗部分脚圈。两侧和上下亮弧都要在，中心不能被技能填满。"""
    if frame.impact_flash:
        return
    blue = cv2.inRange(frame.hsv[298:722], (86, 30, 142), (106, 255, 255))
    score, x, y = field_circle(blue, PLAYER_RING)
    if score < .37 or not 112 <= x < 1328 or abs(x - 720) <= 380 or not 430 <= y <= 636:
        return
    area = frame.hsv[y-43:y+44, x-112:x+113]
    bright = player_glow(area)
    if (cv2.countNonZero(bright[34:52, 68:-68]) < 40 and area[34:52, 68:-68, 2].mean() < 195
            and min(cv2.countNonZero(bright[:25, 54:-54]), cv2.countNonZero(bright[-25:, 54:-54])) >= 75
            and min(cv2.countNonZero(bright[22:-22, 12:61]), cv2.countNonZero(bright[22:-22, -61:-12])) >= 255):
        return x, y


def upper_wall_ring(frame):
    """金银角战里角色会被顶到场地上边，站得比普通脚圈更高。只认靠墙的亮青色下弧。"""
    blue = player_glow(frame.hsv[298:759])
    score, x, y = field_circle(blue[:192], PLAYER_RING)
    if score < .33 or not 370 <= y < 425 or abs(x - 720) <= 300:
        return
    row = y - 298
    if (cv2.countNonZero(blue[row+15:row+39, x-48:x+49]) >= 240
            and cv2.countNonZero(blue[row-7:row+7, x-40:x+41]) < 100):
        # 上沿的强光圈可能抢走全屏匹配最高分。遮掉它后若还有完整青圈，无法确认本号。
        blue[row-44:row+45, x-110:x+111] = 0
        if field_circle(blue, PLAYER_RING)[0] < .40:
            return x, y


def gourd_dodge(frame):
    """银角的红葫芦沿横向吸人。看清下半场的亮蓝脚圈时向下避开，其余向上。"""
    score, _, y = field_circle(player_glow(frame.hsv[298:759]), PLAYER_RING)
    return 328, 1057 if score > .42 and 560 <= y <= 704 else 555, 840


def gourd_obscured(frame):
    """地爆天星会把场中染红，动画期间摇杆可能不生效。"""
    field = frame.hsv[242:703:3, 226:1149:3]
    red = (cv2.inRange(field, (0, 97, 45), (10, 255, 255)) |
           cv2.inRange(field, (170, 97, 45), (179, 255, 255)))
    return cv2.countNonZero(red) > red.size * .24


def _gourd_source(frame):
    # 银角吸人时头顶有一排等间距的金色菱形。只认一组完整标记。
    gold = cv2.inRange(frame.hsv[222:476, 180:1250], (12, 118, 206), (36, 255, 255))
    stats = cv2.connectedComponentsWithStats(gold)[2]
    points = sorted((x + w//2 + 180, y + h//2 + 222) for x, y, w, h, n in stats[1:].tolist()
                    if 11 <= w <= 17 and 15 <= h <= 23 and 95 <= n <= 220)
    if len(points) != 4:
        return
    xs, ys = zip(*points)
    if max(ys) - min(ys) <= 3 and all(18 <= v - u <= 25 for u, v in zip(xs, xs[1:])):
        return sum(xs)//4, sum(ys)//4 + 315


def _teammates_down(frame):
    red = cv2.inRange(frame.hsv[105:255, :103], (0, 140, 140), (15, 255, 255))
    cross = cv2.resize(markers()['red_cross'], (38, 38))
    return all(cv2.minMaxLoc(cv2.matchTemplate(slot, cross, cv2.TM_CCOEFF_NORMED))[1] >= .61
               for slot in (red[:70], red[70:]))


def gourd_retry(frame):
    """两名队友都倒下后，复核本号是否仍在银角的吸力正面。"""
    if not frame.attack_button or frame.impact_flash or gourd_obscured(frame):
        return
    pair = brothers(frame)
    if not pair or pair[:2] != (False, True):
        return
    if not _teammates_down(frame):
        return
    source = _gourd_source(frame)
    if not source:
        return
    cx, cy = source
    feet = war_feet(frame)
    if not feet:
        # 奥义收尾时黑烟常遮住半圈，只在两名队友均已阵亡时接受暗青弧。
        blue = cv2.inRange(frame.hsv[406:684, 180:1200], (85, 29, 128), (106, 255, 255))
        score, x, y = field_circle(blue, PLAYER_RING)
        if score < .23:
            return
        feet = x + 180, y + 108
    x, y = feet
    if not 560 <= y <= 704 or abs(y - cy) > 32 or abs(x - cx) < 275:
        return
    # 同一排也可能站在银角背后。确认两人之间有向这一侧展开的白色吸力。
    direction = 1 if x > cx else -1
    left, right = sorted((cx + direction * 165, cx + direction * min(320, abs(x - cx))))
    cone = cv2.inRange(frame.hsv[cy-205:cy-70, left:right], (0, 0, 185), (179, 45, 255))
    if cv2.countNonZero(cone) > cone.size * .18:
        return 328, 1057, 840


def _empty_sunlit_rows(frame):
    # 奥义结束后黄土地会整片超过白字阈值。两行从昵称到条尾都必须是地面，
    # 有字的黑边、橙条、白色笔画或技能闪光时不采信。
    if (not frame.attack_button or frame.impact_flash or not frame.has('war_fireball', .90)
            or not frame.find('kinkaku', (631, 0, 737, 73))):
        return False
    rows = frame.mask[427:517, 32:221]
    if cv2.countNonZero(rows) != rows.size:
        return False
    ground = cv2.inRange(frame.hsv[427:517, 32:221], (10, 32, 150), (29, 130, 220))
    return cv2.countNonZero(ground) == ground.size


def solo_damage(frame, damage, *, confirming=False):
    """第一名的橙条总是满格，还要核对完整的百分比和队友栏。"""
    if damage != (386, 189):
        return False
    # 即便队友是 0.00% 也不能当作单人。只看数字中部和高饱和度的条头，避开边缘火光。
    for y in (433, 480):
        bar = cv2.inRange(frame.hsv[y+25:y+35, 32:44], (1, 195, 190), (21, 255, 255))
        if cv2.countNonZero(bar) >= 12:
            return False
        if cv2.countNonZero(frame.mask[y-4:y+26, 175:207]) > 40:
            if not confirming or not _empty_sunlit_rows(frame):
                return False
            break
    zero = markers()['zero_damage']
    digits = frame.mask[382:412, 161:229]
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(digits, zero, cv2.TM_CCOEFF_NORMED))
    if score < .74 or not 6 <= x <= 10:
        return False
    # 100.00% 右端与 0.00% 重合，左侧还应紧跟一个 1 和一个 0。
    x, y = x + 161, y + 382
    prefix = frame.mask[y:y+zero.shape[0], x-12:x+3]
    return (cv2.countNonZero(prefix[3:15, :3]) >= 30
            and cv2.minMaxLoc(cv2.matchTemplate(prefix, zero[:, 1:13], cv2.TM_CCOEFF_NORMED))[1] >= .68)


_FIRE_RING = cv2.ellipse(np.zeros((75, 227), np.uint8), (113, 37), (107, 31), 0, 0, 360, 255, 2)


def _edge_fire_ring_dodge(frame):
    """火圈变宽后细线模板会失配。仅在两侧边缘以本号亮圈为中心复核红环和朝场内的退路。"""
    feet = verified_squad_feet(frame)
    if not feet:
        return
    x, y = feet
    if not 240 <= abs(x - 720) <= 480 or not 425 <= y <= 630:
        return
    glow = player_glow(frame.hsv[y-42:y+43, x-98:x+99])
    if (min(cv2.countNonZero(glow[:26]), cv2.countNonZero(glow[-26:])) < 155
            or cv2.countNonZero(glow[25:-25, 47:-47]) > 180):
        return

    # 宽红环中心略低于脚圈。四个象限都要有弧，中心和外围不能是一片火光。
    red = cv2.inRange(frame.hsv[y-74:y+91, x-232:x+233], (0, 125, 145), (10, 255, 255))
    outer = cv2.ellipse(np.zeros_like(red), (232, 82), (207, 61), 0, 0, 360, 255, -1)
    inner = cv2.ellipse(np.zeros_like(red), (232, 82), (168, 49), 0, 0, 360, 255, -1)
    ring = cv2.subtract(outer, inner)
    if (cv2.mean(red, mask=ring)[0] < 145 or cv2.mean(red, mask=inner)[0] > 55
            or cv2.mean(red, mask=cv2.bitwise_not(outer))[0] > 55):
        return
    for rows in (slice(0, 82), slice(82, None)):
        for cols in (slice(0, 232), slice(232, None)):
            if cv2.mean(red[rows, cols], mask=ring[rows, cols])[0] < 105:
                return
    # 两个亮青圈同时可见时，不能用警告范围反推哪个是本号。
    other = player_glow(frame.hsv[298:759])
    other[y-298-46:y-298+47, x-112:x+113] = 0
    if field_circle(other, PLAYER_RING)[0] >= .40:
        return

    # 只看往场内横移需要经过的区域，排除火焰、白屏和全黑遮挡。
    lane = frame.hsv[y-80:y+81, x-525:x-225] if x > 720 else frame.hsv[y-80:y+81, x+225:x+525]
    ground = cv2.inRange(lane, (0, 138, 121), (32, 255, 255))
    ground |= cv2.inRange(lane, (170, 138, 121), (179, 255, 255))
    flames = cv2.inRange(lane, (9, 170, 186), (32, 255, 255))
    if (not 55 <= lane[:, :, 2].mean() <= 196 or lane[:, :, 2].std() < 12
            or cv2.countNonZero(ground) > .06 * ground.size or cv2.countNonZero(flames) >= 200):
        return
    return (68 if x > 720 else 588), 826, 820


def _fire_ring_dodge(frame):
    """火字被特效遮住时，复核预警圈是否落在本号脚下，并检查退路。"""
    if (not frame.attack_button or frame.impact_flash
            or not frame.find('kinkaku', (631, 0, 737, 73))):
        return
    # 避开底部首领血条。地火和横扫技能也有红边，必须能围成唯一的大椭圆。
    red = cv2.inRange(frame.hsv[316:728], (0, 125, 145), (10, 255, 255))
    small = cv2.resize(red, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
    scores = cv2.matchTemplate(small, _FIRE_RING, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    if score < .26:
        return _edge_fire_ring_dodge(frame)
    scores[max(0, y-30):y+31, max(0, x-60):x+61] = 0
    if scores.max() >= .24:
        return
    h, w = _FIRE_RING.shape
    area = small[y:y+h, x:x+w]
    for rows in (slice(0, h//2), slice(h//2, h)):
        for cols in (slice(0, w//2), slice(w//2, w)):
            if cv2.mean(area[rows, cols], mask=_FIRE_RING[rows, cols])[0] < 70:
                return
    x, y = 2*x + w - 1, 316 + 2*y + h - 1
    feet = verified_squad_feet(frame)
    if feet and (abs(feet[0] - x) > 70 or abs(feet[1] - y) > 40):
        return
    glow = player_glow(frame.hsv[y-41:y+39, x-115:x+115])
    if (not 180 <= cv2.countNonZero(glow) <= 4000 or cv2.countNonZero(glow[:, 85:145]) > 90
            or min(cv2.countNonZero(glow[:, :85]), cv2.countNonZero(glow[:, 145:])) < 45):
        return

    rightward = _fire_exit_right(frame, x, y, gap=182)
    if rightward is not None:
        return (588 if rightward else 68), 826, 820


def _fire_exit_right(frame, x, y, *, gap):
    """左右各看一条退路。只有一侧着火、另一侧明确空旷时才给出方向。"""
    def lane(left, right):
        # 去掉摇杆和技能区。两边都着火、都没火或看不清退路时不猜方向。
        side = frame.hsv[y-87:y+80, max(228, left):min(1140, right)]
        if side.shape[1] < 120:
            return
        ground = cv2.inRange(side, (0, 146, 125), (32, 255, 255))
        flames = cv2.countNonZero(cv2.inRange(side, (9, 170, 186), (32, 255, 255)))
        if cv2.countNonZero(ground) > ground.size * .30 and flames >= 200:
            return 'fire'
        if cv2.countNonZero(ground) < ground.size * .12 and flames < 200:
            return 'clear'

    sides = lane(x-440, x-gap), lane(x+gap, x+440)
    if sides == ('fire', 'clear'):
        return True
    if sides == ('clear', 'fire'):
        return False


def _banner_fire_dodge(frame, sign):
    """提示横幅压暗火字上半部。只在同一位置核对横幅内的暗笔画和露出的撇捺。"""
    if not frame.attack_button or frame.impact_flash or not frame.find('kinkaku', (631, 0, 737, 73)):
        return
    # 第一行白字会盖住字头。下半字跨过横幅下沿，保留暗橙色笔画一起匹配。
    strip = cv2.inRange(frame.hsv[198:268, 240:1200], (10, 154, 36), (26, 255, 255))
    scores = cv2.matchTemplate(strip, sign[21:], cv2.TM_CCOEFF_NORMED)
    _, score, _, (u, v) = cv2.minMaxLoc(scores)
    if score < .76:
        return
    scores[:, max(0, u-22):u+23] = 0
    if scores.max() >= .64:
        return
    h, w = sign.shape
    left, top = u + 240, v + 198 - 21
    mark = frame.hsv[top:top+h, left:left+w]
    dim = cv2.inRange(mark[22:40], (10, 156, 33), (27, 255, 119))
    tail = cv2.inRange(mark[46:], (10, 122, 175), (31, 255, 255))
    if (cv2.matchTemplate(dim, sign[22:40], cv2.TM_CCOEFF_NORMED)[0, 0] < .73
            or cv2.matchTemplate(tail, sign[46:], cv2.TM_CCOEFF_NORMED)[0, 0] < .75):
        return
    x, y = left + w//2, top + h//2 + 345
    feet = verified_squad_feet(frame)
    blue = cv2.inRange(frame.hsv[298:759], (86, 30, 142), (106, 255, 255))
    strength, cx, cy = field_circle(blue, PLAYER_RING)
    if strength < .25 or abs(cx - x) > 32 or abs(cy - y) > 24:
        return
    blue[cy-298-50:cy-298+51, cx-112:cx+113] = 0
    if field_circle(blue, PLAYER_RING)[0] >= .35:
        return
    if feet:
        if abs(feet[0] - x) > 42 or abs(feet[1] - y) > 36:
            return
    else:
        # 转身白光可能只留下上弧。必须另有紧贴外侧的明火，才允许从残弧判断退路。
        glow = player_glow(frame.hsv[y-40:y+41, x-104:x+105])
        if (frame.feet or cv2.countNonZero(glow[:36]) < 170
                or cv2.countNonZero(glow[32:50, 74:135]) > 45):
            return
        outside = (frame.hsv[y-86:y+61, max(228, x-430):x-110] if x < 720
                   else frame.hsv[y-86:y+61, x+110:min(1198, x+430)])
        if outside.shape[1] < 110 or cv2.countNonZero(cv2.inRange(outside, (9, 152, 172), (32, 255, 255))) < 350:
            return
    lane = frame.hsv[y-86:y+61, x+110:x+430] if x < 720 else frame.hsv[y-86:y+61, x-430:x-110]
    ground = cv2.inRange(lane, (0, 130, 121), (32, 255, 255))
    flames = cv2.inRange(lane, (9, 152, 172), (32, 255, 255))
    if (55 <= lane[:, :, 2].mean() <= 196 and cv2.countNonZero(ground) < ground.size * .09
            and cv2.countNonZero(flames) < 200):
        return 554 if x < 720 else 102, 675, 1350


def fireball_dodge(frame, *, solo=False):
    """金角追踪火球只标记一人。确认火字或地面预警圈属于本号后再跑开。"""
    if not frame.has('war_fireball', .90):
        return
    sign = markers()['war_fire_sign']
    orange = cv2.inRange(frame.hsv[15:458], (10, 122, 175), (31, 255, 255))
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(orange, sign, cv2.TM_CCOEFF_NORMED))
    if score < .68:
        return _fire_ring_dodge(frame) or _banner_fire_dodge(frame, sign)
    if score < .74:
        if not solo:
            return
        # 火球的光晕也会染成橙色。只复核同一位置的高饱和度笔画，不在全屏换第二个目标。
        region = frame.hsv[15+y:15+y+sign.shape[0], x:x+sign.shape[1]]
        strokes = cv2.inRange(region, (12, 198, 210), (23, 255, 255))
        if cv2.matchTemplate(strokes, sign, cv2.TM_CCOEFF_NORMED)[0, 0] < .84:
            return
    x += sign.shape[1] // 2
    y += 15 + sign.shape[0] // 2
    feet = squad_feet(frame)
    if feet:
        if abs(feet[0] - x) > 72 or not 304 <= feet[1] - y <= 398:
            return
    elif not solo:
        # 红色预警圈会盖住蓝圈中间。未确认单人时仍要求两侧都能看见弧光。
        blue = player_glow(frame.hsv[y+303:y+398])
        left = cv2.countNonZero(blue[:, max(0, x-93):x-27])
        right = cv2.countNonZero(blue[:, x+28:x+94])
        if min(left, right) < 70:
            return
    rightward = x < 720
    # 火字在本号亮圈正上方时，用脚圈中心检查两侧，避免朝场中躲进地火。
    if (feet and score >= .80 and abs(feet[0] - 720) <= 120 and 420 <= feet[1] <= 615
            and abs(feet[0] - x) <= 32 and abs(feet[1] - y - 345) <= 25
            and frame.attack_button and not frame.impact_flash
            and frame.find('kinkaku', (631, 0, 737, 73)) and verified_squad_feet(frame) == feet):
        clear_right = _fire_exit_right(frame, *feet, gap=120)
        if clear_right is not None:
            rightward = clear_right
    if solo and abs(x - 720) < 160:
        # 站在场中时，优先避开紧挨一侧的大片火焰。全屏火光不提供方向。
        fire = cv2.inRange(frame.hsv[380:692, x-360:x+360], (7, 155, 190), (34, 255, 255))
        left, right = cv2.countNonZero(fire[:, :300]), cv2.countNonZero(fire[:, -300:])
        if max(left, right) > 10000 and min(left, right) < 2500:
            rightward = left > right
    return 554 if rightward else 102, 977 if y < 185 else 675, 1350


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


def brothers_banner(frame):
    # 开始战斗横幅尚未退场时摇杆可能无效。橙字和大面积白边要同时出现。
    area = frame.hsv[288:513, 290:1110]
    orange = cv2.inRange(area, (1, 110, 177), (31, 255, 255))
    return (all(cv2.countNonZero(part) > 4000 for part in np.hsplit(orange, 5))
            and cv2.countNonZero(cv2.inRange(area, (0, 0, 200), (179, 90, 255))) > 12000)


def _lit_fan(area, red):
    """白光下只取最大的连续扇缘。火墙、血条或多行伤害数字不能拼成一把扇子。"""
    _, labels, stats, _ = cv2.connectedComponentsWithStats(red)
    if len(stats) == 1:
        return
    index = 1 + np.argmax(stats[1:, cv2.CC_STAT_AREA])
    _, _, w, h, pixels = stats[index]
    if not (28 <= w <= 154 and 24 <= h <= 128 and pixels >= 550):
        return
    fan = labels == index
    if np.count_nonzero(area[:, :, 1][fan] >= 100) >= 100:
        return fan.astype(np.uint8) * 255


def _gold_candidates(hsv, *, glare=False):
    # 上排换边时头发会被顶部提示压住，复核时多留一段高度，避免把发顶截掉。
    top = 146 if glare else 176
    hair = cv2.inRange(hsv[top:505, 80:1360], (17, 40 if glare else 65, 206), (34, 183, 255))
    hair = cv2.morphologyEx(hair, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    targets = []
    for x, y, w, h, size in cv2.connectedComponentsWithStats(hair)[2][1:]:
        if not (28 <= w <= 132 and 22 <= h <= 98 and 480 <= size <= 7800):
            continue
        x, y = int(x + 80 + w // 2), int(y + top + h // 2)
        if glare:
            # 奥义白光能冲淡黄发和扇缘。只在头部旁有大片白光且原色仍可见时复核。
            head = hsv[y-h//2:y+(h+1)//2, x-w//2:x+(w+1)//2]
            light = hsv[y-55:y+80, max(0, x-120):x+121]
            if (cv2.countNonZero(cv2.inRange(head, (17, 60, 206), (34, 183, 255))) < 100
                    or cv2.countNonZero(cv2.inRange(light, (0, 0, 232), (179, 30, 255))) < 3500):
                continue
        left = max(0, x - 204)
        robe = cv2.inRange(hsv[y+26:y+186, left:x+205], (128, 32, 87), (148, 194, 245))
        moments = cv2.moments(robe, binaryImage=True)
        if not 1600 <= moments['m00'] <= 19000:
            continue
        cx = left + int(moments['m10'] / moments['m00'])
        cy = y + 26 + int(moments['m01'] / moments['m00'])
        if glare:
            if abs(cx - x) > 90 or not 60 <= cy - y <= 165:
                continue
            # 紫色技能圈可能横跨半屏，衣袍应当在头发下方连成一片。
            if not any(40 <= rw <= 220 and rh >= 32 and pixels >= 1600
                       for _, _, rw, rh, pixels in cv2.connectedComponentsWithStats(robe)[2][1:]):
                continue
        x0, y0 = max(0, cx - 184), cy - 118
        area = hsv[y0:cy+98, x0:cx+185]
        saturation = 60 if glare else 105
        red = cv2.inRange(area, (163, saturation, 90), (179, 255, 255))
        red |= cv2.inRange(area, (0, saturation, 90), (4, 255, 255))
        # 技能键的红边和白图案不能充当芭蕉扇。
        red[max(0, 422-y0):, max(0, 1210-x0):] = 0
        red[max(0, 510-y0):, max(0, 1075-x0):] = 0
        if glare:
            red = _lit_fan(area, red)
            if red is None:
                continue
        white = cv2.inRange(area, (0, 0, 188), (179, 51, 255))
        if (cv2.countNonZero(red) > 550
                and cv2.countNonZero(white & cv2.dilate(red, np.ones((19, 19), np.uint8))) > 420):
            targets.append((cx, cy + 100))
    return targets


def _upper_gold(hsv):
    """金角在上排举扇时扇面会出屏，只认黄发、白衣、紫腰带和分开站稳的双腿。"""
    belt = cv2.inRange(hsv[154:292, 100:1340], (126, 32, 75), (148, 181, 238))
    belt = cv2.morphologyEx(belt, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    found = None
    for x, y, w, h, n in cv2.connectedComponentsWithStats(belt)[2][1:]:
        if not (110 <= w <= 205 and 36 <= h <= 90 and 2150 <= n <= 8500):
            continue
        cx, top = int(x + 100 + w // 2), int(y + 154)
        # 从头像栏下方开始取色。两腿之间应当露出地面，飞行、侧身和倒地时不追。
        hair = cv2.inRange(hsv[76:top-24, cx-95:cx+96], (17, 56, 186), (34, 183, 255))
        vest = cv2.inRange(hsv[top-75:top+20, cx-62:cx+63], (0, 0, 185), (179, 60, 255))
        if cv2.countNonZero(hair) < 850 or cv2.countNonZero(vest) < 1900:
            continue
        legs = cv2.inRange(hsv[top+93:top+152, cx-134:cx+135], (109, 32, 57), (128, 145, 178))
        if (min(cv2.countNonZero(legs[:, :100]), cv2.countNonZero(legs[:, 169:])) < 650
                or cv2.countNonZero(legs[:, 100:169]) > 225):
            continue
        if found:
            return
        found = cx, top + 140
    return found


def _gold_position(frame, *, after_fire=False, edge_x=None):
    """优先核对金角的黄发、紫衣和红白扇。贴边且停伤时才复核上排站姿。"""
    targets = _gold_candidates(frame.hsv)
    if after_fire and not targets:
        targets = _gold_candidates(frame.hsv, glare=True)
    if len(targets) == 1:
        return targets[0]
    if edge_x is not None and not targets:
        high = _upper_gold(frame.hsv)
        if high and abs(high[0] - edge_x) > 165 and (edge_x - 720) * (edge_x - high[0]) > 0:
            return high


def _burning_lane(frame):
    # 只看地面的橙焰、黄芯和焦黑区域，避开技能键，排除全屏爆炸。
    ground = frame.hsv[470:685, 240:1050]
    fire = cv2.inRange(frame.hsv[350:730, 240:1050], (7, 175, 188), (34, 255, 255))
    if (2500 <= cv2.countNonZero(fire[120:335]) <= 24000
            and cv2.countNonZero(cv2.inRange(ground, (17, 163, 213), (34, 255, 255))) > 1000
            and np.count_nonzero(ground[:, :, 2] < 84) > 12000):
        return fire


def _silver_position(frame):
    """银角被连击时，复核白发、紫色上衣、肩膀、浅色腰带和附近成串的伤害数字。"""
    colors = frame.hsv
    vest = cv2.inRange(colors[173:467], (122, 40, 65), (136, 140, 174))
    # 倒计时横过肩部时上下两段会断开，只沿纵向接合，并核对原图的紫色面积。
    joined = cv2.morphologyEx(vest, cv2.MORPH_CLOSE, np.ones((17, 1), np.uint8))
    _, _, stats, _ = cv2.connectedComponentsWithStats(joined)
    found = None
    for x, y, w, h, n in stats[1:]:
        if (not (35 <= w <= 87 and 38 <= h <= 92 and 800 <= n <= 5400)
                or cv2.countNonZero(vest[y:y+h, x:x+w]) < 785):
            continue
        cx = int(x + w // 2)
        top = int(y + 173)
        if not (130 <= cx < 1250 and 212 <= top < 433):
            continue
        head = colors[top-54:top-14, cx-22:cx+50]
        shoulder = colors[top-10:top+24, cx-47:cx+64]
        waist = colors[top+h:top+h+36, cx-33:cx+46]
        white = cv2.countNonZero(cv2.inRange(head, (0, 0, 150), (179, 38, 241)))
        tan = cv2.countNonZero(cv2.inRange(shoulder, (0, 25, 130), (20, 117, 255)))
        gray = cv2.countNonZero(cv2.inRange(waist, (0, 0, 145), (179, 52, 251)))
        if white < 925 or tan < 230 or gray < 850:
            continue
        attack = colors[max(115, top-144):top+24, max(0, cx-95):min(1420, cx+275)]
        bright = cv2.inRange(attack, (0, 0, 190), (179, 58, 255))
        outline = cv2.morphologyEx(bright, cv2.MORPH_GRADIENT, np.ones((5, 5), np.uint8))
        contrast = cv2.countNonZero(outline & cv2.inRange(attack, (0, 0, 0), (179, 255, 112)))
        if contrast >= 1200:
            if found:
                return
            found = cx, top + 210
    return found


def _damage_digits(area):
    """只认一排大小相近的白色伤害数字。避开排行、倒计时和居中的机制提示。"""
    white = cv2.inRange(area, (0, 0, 190), (179, 58, 255))
    digits = [(x, y) for x, y, w, h, size in cv2.connectedComponentsWithStats(white)[2][1:].tolist()
              if 7 <= w <= 26 and 21 <= h <= 32 and 65 <= size <= 310]
    if not 4 <= len(digits) <= 24:
        return False
    return any(sum(abs(v - y) <= 3 and x <= u <= x + 90 for u, v in digits) >= 4 for x, y in digits)


def _gold_button_return(frame):
    """技能键截掉下弧时，核对本号上弧、左弧及远端的连击。只回到场中，不直接追数字。"""
    if (not frame.attack_button or frame.impact_flash or frame.feet or enemy_side(frame)
            or frame.has('war_puppet_hint', .83) or not frame.find('kinkaku', (631, 0, 737, 73))):
        return
    dim = cv2.inRange(frame.hsv[298:759], (86, 30, 142), (106, 255, 255))
    score, x, y = field_circle(dim, PLAYER_RING)
    if score < .42 or not (1100 <= x <= 1160 and 505 <= y <= 555):
        return
    arc = player_glow(frame.hsv[y-40:y+41, x-104:x+105])
    if cv2.countNonZero(arc[20:61, :55]) < 220 or cv2.countNonZero(arc[33:48, 63:146]) > 45:
        return
    top = cv2.countNonZero(arc[:24, 46:-46])
    if top < 260:
        # 角色脚下有扬尘时上弧只剩一小段，左侧转角必须在圆心上下都有连续亮色。
        if (score < .46 or top < 190 or cv2.countNonZero(arc[10:40, 7:54]) < 260
                or cv2.countNonZero(arc[40:75, 7:54]) < 260):
            return
    dim[y-298-52:y-298+53, x-118:x+119] = 0
    if field_circle(dim, PLAYER_RING)[0] >= .35 or _gold_position(frame):
        return
    if _damage_digits(frame.hsv[93:319, 234:468]) and not _damage_digits(frame.hsv[93:319, 983:1217]):
        return approach((x, y), (724, y))


def brothers_recovery(frame, *, after_fire=False, low_share=False, stalled_boss=False):
    """被击退时不沿地火反复横推。脚圈重现后按首领当前方向和高度追击。"""
    fire = _burning_lane(frame)
    feet = war_feet(frame)
    if not feet:
        if low_share and fire is None and not after_fire:
            return _gold_button_return(frame)
        return 'blocked' if fire is not None else None
    # 另一个角色和本号重叠时，常规模板可能落在脚圈上方。用同处的两道亮弧复核高度。
    ring = _opening_edge(frame, score_limit=.32, edge=250, pixels=110)
    if ring and abs(feet[0] - ring[0]) < 80 and abs(feet[1] - ring[1]) < 60:
        feet = ring
    x, y = feet
    if fire is not None:
        strip = fire[:, max(0, x-240-145):max(0, x-240+145)]
        if np.count_nonzero(strip[max(0, y-350-55):y-350+55]) > 300:
            for lane in (y-118, y+118):
                if (405 <= lane <= 680
                        and np.count_nonzero(strip[lane-350-45:lane-350+45]) < 100):
                    return approach(feet, (x, lane))
            return 'blocked'
    pair = brothers(frame)
    if not pair or enemy_side(frame):
        return
    if not pair[0]:
        if low_share and pair[1] and fire is None and not after_fire and not frame.impact_flash:
            target = _silver_position(frame)
            # 连击会使银角浮空。只在双方相隔很远且落点接近同排时短推，不追空中的纵坐标。
            if target and abs(target[0] - x) > 460 and abs(target[1] - y) < 80:
                dx = target[0] - x
                return approach(feet, (x + max(-550, min(550, dx)), y))
        return
    upper = (low_share and stalled_boss and fire is None and not after_fire and not frame.impact_flash
             and abs(x - 720) > 300 and y > 445)
    target = _gold_position(frame, after_fire=after_fire, edge_x=x if upper else None)
    if not target:
        return
    dx = target[0] - x
    if abs(dx) < 190 and abs(target[1] - y) < 65:
        return 'attack'
    # 留出近身攻击的距离。地火后首领已换边且不在同一排时，纵移也要朝向首领。
    gap = min(115, abs(dx) // 2) if after_fire and abs(dx) >= 60 else 115
    goal = x + (1 if dx > 0 else -1) * max(0, abs(dx) - gap)
    return approach(feet, (goal, target[1]))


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
    # 两枚灰色技能键之间只露出三段亮弧。队友深蓝圈的反光可能连成更大的一块。
    bright = cv2.inRange(frame.hsv[677:762], (85, 60, 225), (96, 255, 255))
    arcs = bright[8:30, 1006:1049], bright[:22, 1052:1096], bright[51:76, 1048:1096]
    if (min(cv2.countNonZero(arc) for arc in arcs) >= 100
            and cv2.countNonZero(bright[24:50, 1048:1096]) < 20
            and cv2.countNonZero(bright[:, :983]) < 100 and cv2.countNonZero(bright[:, 1163:]) < 100
            and frame.hsv[700:744, 1110:1158, 1].mean() < 30
            and frame.hsv[701:740, 962:995, 1].mean() < 30):
        return 1088, 713
    rings = []
    for x, y, w, h, size in cv2.connectedComponentsWithStats(blue)[2][1:]:
        center = int(x + w // 2), int(677 + y + h // 2)
        if w > 37 and size > 110 and 115 < center[0] < 1120 and center[1] > 680:
            rings.append((size, center))
    if rings:
        return max(rings)[1]


def _opening_edge(frame, *, score_limit=.36, edge=300, pixels=200):
    # 镜头移到首领所在横排后，本号可能已在技能键后面。要求上下两道亮弧都在。
    blue = player_glow(frame.hsv[298:759])
    score, x, y = field_circle(blue, PLAYER_RING)
    if score < score_limit or abs(x - 720) < edge or not 420 <= y < 645:
        return
    center = y - 298
    strip = blue[:, x - 76:x + 76]
    top = cv2.countNonZero(strip[center - 36:center - 21])
    bottom = cv2.countNonZero(strip[center + 21:center + 36])
    if min(top, bottom) > pixels and cv2.countNonZero(strip[center - 7:center + 8]) < min(top, bottom):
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


def _beast_wall_ring(frame):
    """尾兽化金角把本号推到技能键后。只接受右上、右下两道青弧与左侧的橙黑色目标同时出现。"""
    if frame.impact_flash or not frame.attack_button or not transformed(frame):
        return
    blue = player_glow(frame.hsv[298:759])
    score, x, y = field_circle(blue, PLAYER_RING)
    if score < .21 or not (1270 <= x <= 1332 and 502 <= y <= 630):
        return
    # 技能键后面有亮弧时，白绝、队友或场地也可能被普通脚圈模板命中。
    row = y - 298
    arc = blue[row-45:row+46, x-2:x+80]
    top = cv2.countNonZero(arc[4:31])
    bottom = cv2.countNonZero(arc[59:85])
    if top < 140 or bottom < 75 or cv2.countNonZero(arc[33:58, 7:-10]) > 65:
        return
    blue[row-45:row+46, x-112:x+113] = 0
    if field_circle(blue, PLAYER_RING)[0] >= .40:
        return
    if _beast_on_left(frame):
        return x, y


def _beast_on_left(frame):
    # 全屏白光与喷发的火柱也会染红场地。核对亮橙色轮廓紧邻的暗红色部分。
    area = frame.hsv[215:520, 245:960]
    hot = cv2.inRange(area, (2, 155, 130), (20, 255, 248))
    if not 8000 <= cv2.countNonZero(hot) <= .20 * hot.size:
        return False
    dark = cv2.inRange(area, (166, 105, 26), (179, 255, 136))
    dark |= cv2.inRange(area, (0, 100, 31), (10, 255, 123))
    return (cv2.countNonZero(dark) <= .23 * dark.size
            and cv2.countNonZero(cv2.dilate(hot, np.ones((11, 11), np.uint8)) & dark) >= 2600)


def _beast_split_ring(frame):
    """队友和技能键挡住脚圈正中时，两侧都要有向外弯的亮青弧。"""
    if (frame.feet or frame.impact_flash or not frame.attack_button or not transformed(frame)
            or not _beast_on_left(frame) or verified_squad_feet(frame) or _opposite_ring(frame, 1308)):
        return
    blue = player_glow(frame.hsv[298:759])
    score, x, y = field_circle(blue, PLAYER_RING)
    if score < .31 or not (1280 <= x <= 1330 and 525 <= y <= 620):
        return
    row = y - 298
    ring = blue[row-40:row+41, x-109:x+110]
    if cv2.countNonZero(ring[28:53, 62:157]) > 60:
        return
    for side in (ring[:, 109:], ring[:, 109::-1]):
        _, labels, stats, _ = cv2.connectedComponentsWithStats(side)
        arcs = [(i, a) for i, a in enumerate(stats[1:].tolist(), 1) if a[4] >= 225]
        if len(arcs) != 1:
            return
        i, (u, v, w, h, size) = arcs[0]
        if not (48 <= u <= 68 and 74 <= u + w <= 96 and 16 <= w <= 43 and 32 <= h <= 58
                and abs(v + h // 2 - 40) <= 6 and size < .61 * w * h):
            return
        arc = labels[v:v+h, u:u+w] == i
        top, _, mid, _, bottom = np.array_split(arc, 5)
        bands = [np.nonzero(part)[1] for part in (top, mid, bottom)]
        if min(map(len, bands)) < 35:
            return
        upper, center, lower = (np.median(part) for part in bands)
        if center - max(upper, lower) < 7 or abs(upper - lower) > 12:
            return
    blue[row-45:row+46, x-109:x+110] = 0
    if field_circle(blue, PLAYER_RING)[0] < .40:
        return x, y


def _survivor_arc(frame):
    """仅剩本号存活，金角在场中偏左，奥义键外仍露出亮青色右弧。"""
    if (frame.feet or frame.impact_flash or not frame.attack_button or not transformed(frame)
            or not _teammates_down(frame) or not _beast_on_left(frame)
            or verified_squad_feet(frame) or _opposite_ring(frame, 1350)):
        return
    blue = player_glow(frame.hsv[420:572, 1340:])
    _, labels, stats, _ = cv2.connectedComponentsWithStats(blue)
    for i, (x, y, w, h, n) in enumerate(stats[1:].tolist(), 1):
        if not (6 <= x <= 40 and 30 <= w <= 56 and 38 <= h <= 63 and 460 <= n <= 1560
                and 463 <= y + 420 + h//2 <= 524 and cv2.countNonZero(blue) - n <= 145):
            continue
        # 弧线中段向右凸，两端折回。排除键内蓝光、竖直光柱和实心光斑。
        arc = labels[y:y+h, x:x+w] == i
        top, _, mid, _, bottom = np.array_split(arc, 5)
        bands = [np.nonzero(part)[1] for part in (top, mid, bottom)]
        if min(map(len, bands)) < 65 or np.count_nonzero(mid[:, :w//3]) > 12:
            continue
        a, b, c = (np.median(part) for part in bands)
        if b >= .65 * w and b - max(a, c) >= 7 and abs(a - c) <= 12:
            return 1340 + x + w - 84, 420 + y + h//2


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


def _lit_arc(frame, x, y):
    # 核对上下弧，保留中心被奥义照白的本号，排除暗蓝队友和整片蓝光。
    glow = player_glow(frame.hsv[y-35:y+36, max(0, x-90):x+91])
    upper, lower = cv2.countNonZero(glow[:19]), cv2.countNonZero(glow[-19:])
    return upper + lower >= 150 and max(upper, lower) > cv2.countNonZero(glow[25:46])


def _opposite_ring(frame, x):
    # 奥义伤害数字下面的亮边也可能胜过脚圈。对侧还有近似脚圈时不据此转身。
    left = 0 if x > 1025 else 935
    area = frame.foot_ring_mask(430, 805)[:, left:left+505]
    for name in ('ring', 'glow'):
        ring = markers()[name]
        _, score, _, (dx, dy) = cv2.minMaxLoc(cv2.matchTemplate(area, ring, cv2.TM_CCOEFF_NORMED))
        if score >= .37 and _lit_arc(frame, left + dx + ring.shape[1] // 2, 430 + dy + ring.shape[0] // 2):
            return True
    return False


def _beast_return_feet(frame, *, low_share):
    """尾兽化金角停伤后先核对本号位置，避免同模队友的暗圈把方向带反。"""
    if frame.impact_flash:
        return
    if low_share:
        feet = verified_squad_feet(frame)
        if feet:
            return feet
    elif frame.feet:
        x, y = frame.feet
        if (x < 405 or x > 1025) and _lit_arc(frame, x, y) and not _opposite_ring(frame, x):
            return x, y
        return
    # 右墙技能键后的双弧还需核对左侧金角。已有普通定位时，不用单侧残弧覆盖它。
    edge = _beast_wall_ring(frame)
    if edge or frame.feet:
        return edge
    return _behind_skills(frame) or _behind_joystick(frame)


def _left_spawn_ring(frame):
    """尾兽战的镜头尚未稳定时，只认出生横排上唯一的亮青色脚圈。"""
    if frame.impact_flash:
        return
    glow = player_glow(frame.hsv[298:759])
    score, x, y = field_circle(glow, PLAYER_RING)
    if score < .48 or not (190 <= x <= 430 and 690 <= y <= 728) or not _lit_arc(frame, x, y):
        return
    glow[:, x-110:x+111] = 0
    glow[:360] = 0
    if field_circle(glow, PLAYER_RING)[0] < .42:
        return x, y


class KinkakuBattle:
    """每次进入尾兽化金角的小战都新建一个实例，不继承上一次的命中。"""

    def __init__(self):
        self.spawn = None
        self.left_ring = None
        self.opened = False
        self.corrected = False
        self.hit = False
        self.zeroes = 0
        self.direction = -1
        self.last_hit = self.recent_bar = None
        self.last_width = 0
        self.next_move = 0
        self.pursuit = Pursuit()

    def _opening(self, frame, elapsed):
        # 默认保留进场时的出生位。镜头可能把中排的本号移到左侧，须连续两帧确认。
        self.spawn = self.spawn or _spawn(frame)
        previous, self.left_ring = self.left_ring, None
        if self.spawn and 435 <= self.spawn[0] <= 785 and self.zeroes and elapsed < 2.25:
            ring = _left_spawn_ring(frame)
            if ring:
                self.left_ring = elapsed, ring
        if elapsed < .68 or (elapsed < 2.25 and not _ready(frame)):
            return 'wait'
        self.opened = True
        feet = self.spawn or frame.feet
        if previous and self.left_ring and 0 < elapsed - previous[0] <= 1:
            x, y = self.left_ring[1]
            last_x, last_y = previous[1]
            if 0 <= last_x - x <= 120 and abs(y - last_y) <= 16 and self.spawn[0] - x >= 90:
                return approach((x, y), (653, 510))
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
        previous = self.recent_bar
        self.recent_bar = (elapsed, damage) if damage and damage[1] else None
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
                feet = _beast_return_feet(frame, low_share=low_share)
                # 只有同一行连续两次非零且条宽稳定，才复核技能键附近的残弧。单侧弧还要求两位队友倒地。
                if (not feet and previous and self.recent_bar and elapsed - self.last_hit > 6
                        and 0 < elapsed - previous[0] <= 2 and damage[0] == previous[1][0] != 386
                        and abs(damage[1] - previous[1][1]) <= 1):
                    feet = _survivor_arc(frame) or _beast_split_ring(frame)
                if feet and (feet[0] < 405 or feet[0] > 1025):
                    move = approach(feet, (695, 505))
        if move:
            self.next_move = elapsed + 3.85
            self.zeroes = 0
            if self.hit:
                self.last_hit = elapsed
        return move
