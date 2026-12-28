"""尾兽战场各阶段的开场走位、追击及白面具复活窗口。"""
from math import hypot

import cv2
import numpy as np

from ..combat import HealthWatch, boss_health_bar
from ..pursuit import (
    PLAYER_RING, Pursuit, approach, enemy_side, field_circle, player_glow, squad_feet, verified_squad_feet,
)
from ..vision import ORIGINS, markers
from .legs import StatueLegs


def first_stage(frame):
    """第一阶段目标栏显示击败六个人柱力。第二阶段的四只尾兽使用相似布局。"""
    return frame.find('six_hosts', (580, 0, 737, 56), .79) is not None


def second_stage(frame):
    # 只取“/4个尾兽”字样，左侧击败数和右侧头像均会在战斗中改变。
    return frame.find('four_beasts', (580, 0, 728, 52), .80) is not None


def mask_tail_bar(frame, region, top):
    """从脚圈候选区去掉尾兽血条。仅修改传入的掩码或局部副本。"""
    start, end = max(top, 710), min(top + len(region), 795)
    if start >= end or not second_stage(frame):
        return
    band = frame.hsv[start:end, 229:948]
    light = cv2.inRange(band, (100, 130, 205), (106, 194, 255))
    # 六尾血条左端会闪亮，压缩后很像脚圈下弧。深蓝部分必须有一整段连续横线。
    dark = cv2.inRange(band, (107, 130, 190), (115, 205, 255))
    line = cv2.erode(dark, np.ones((1, 180), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0)
    rows = (np.count_nonzero(light, axis=1) >= 45) | line.any(axis=1)
    region[start-top:end-top, 229:948][rows] = 0


def final_stage(frame):
    # 地图和战斗的目标栏相差约 17 像素。
    return frame.find('masked_man', (615, 0, 865, 49), .78) is not None


def _dark_header(frame):
    # 游戏弹窗会把下层画面亮度降到四分之一。
    gray = cv2.cvtColor(frame.bgr[:49, 615:865], cv2.COLOR_BGR2GRAY)
    if cv2.countNonZero(cv2.inRange(gray[7:39, 36:202], 98, 255)) > 50:
        return False
    mask = cv2.inRange(gray, 34, 255)
    return cv2.matchTemplate(mask, markers()['masked_man'], cv2.TM_CCOEFF_NORMED).max() > .80


def _dark_chat(frame):
    """聊天面板遮住目标栏时，玩法标签与发送键必须同时在弹窗下方变暗。"""
    for key in ('gameplay_tab', 'send_message'):
        x, y = ORIGINS[key]
        marker = markers()[key]
        h, w = marker.shape
        area = cv2.cvtColor(frame.bgr[y-5:y+h+5, x-5:x+w+5], cv2.COLOR_BGR2GRAY)
        if area.max() > 83:
            return False
        mask = cv2.inRange(area, 34, 255)
        if cv2.matchTemplate(mask, marker, cv2.TM_CCOEFF_NORMED).max() < .90:
            return False
    return True


def boss_notice(frame):
    """只处理白面具挑战说明或「挑战白面具失败，第三阶段重置」。"""
    if not frame.has('battle_notice_ok', .92) or frame.has('cancel') or frame.has('confirm'):
        return False
    # 重置提示也会覆盖小战加载页，此时没有地图上的白面具目标栏。
    return frame.has('mask_reset', .92) or (frame.has('battle_notice', .90)
                                           and (_dark_header(frame) or _dark_chat(frame)))


def revive_window(frame):
    """白面具战本号阵亡后，队伍复活窗口会一直保留到小战结束。"""
    if not (frame.has('squad_revive', .92) and frame.has('squad_lives', .90)):
        return False
    if frame.has('confirm') or frame.has('cancel') or not _dark_header(frame):
        return False
    red = cv2.inRange(frame.hsv[17:94, 14:111], (0, 100, 37), (15, 255, 255))
    cross = cv2.resize(markers()['red_cross'], (56, 56))
    return cv2.matchTemplate(red, cross, cv2.TM_CCOEFF_NORMED).max() > .57


def can_revive(frame):
    """只在实测过的 8/8、5/5 或 4/5 余量下使用小队复活。"""
    counts = ('squad_full_lives', 'squad_five_of_five', 'squad_four_of_five')
    return revive_window(frame) and any(frame.has(name, .94) for name in counts)


_HOST = cv2.ellipse(np.zeros((55, 127), np.uint8), (63, 27), (47, 17), 0, 0, 360, 255, -1)
_MASK_RING = cv2.ellipse(np.zeros((49, 107), np.uint8), (53, 24), (38, 14), 0, 0, 360, 255, -1)


def _nearby_fires(frame, feet):
    """四尾地火贴底时只看血条下方的黄焰和红边，排除技能按钮和全屏火光。"""
    x, y = feet
    if not (95 <= x <= 1135 and y >= 750):
        return []
    floor = frame.hsv[767:, :1140]
    centers = []
    yellow = cv2.inRange(floor, (13, 115, 230), (36, 255, 255))
    flames = cv2.morphologyEx(yellow, cv2.MORPH_CLOSE, np.ones((5, 7), np.uint8))
    for left, top, w, h, area in cv2.connectedComponentsWithStats(flames)[2][1:]:
        if not (65 <= w <= 135 and h >= 19 and area >= 550):
            continue
        if abs(left + w // 2 - x) > 170 or abs(767 + top + h // 2 - y) > 44:
            continue
        rim = cv2.inRange(floor[:, left:left+w], (3, 131, 180), (12, 255, 255))
        red = cv2.countNonZero(rim)
        if red < 500:
            continue
        if area > 3300:
            # 贴底的地火可能贯穿血条下整条可见区域。大块黄光需同时露出两侧红边。
            edge = w // 4
            if (h < 38 or top + h < len(floor) - 1 or area > .78 * w * h or red < 1000
                    or cv2.countNonZero(rim[:, :edge]) < 180 or cv2.countNonZero(rim[:, -edge:]) < 180):
                continue
        centers.append(left + w // 2)
    return centers


def _grounded_host(frame, feet):
    """击飞时青色脚圈仍留在地上。追加走位前核对上弧遮挡和圈上方的角色轮廓。"""
    x, y = feet
    if not (66 <= x <= 1373 and 425 <= y <= 700) or (x < 245 and y < 525) or (x > 1080 and y > 510):
        return False
    arc = cv2.inRange(frame.hsv[y-40:y-16, x-42:x+43], (85, 37, 165), (100, 255, 255))
    if np.count_nonzero(arc.any(axis=0)) >= 70:
        return False
    # 脚圈两侧都得有轮廓。空地或只有一侧被老紫的火光盖住时不推杆。
    area = frame.bgr[y-77:y-29, x-66:x+67]
    edges = cv2.Canny(cv2.cvtColor(area, cv2.COLOR_BGR2GRAY), 55, 135)
    return min(cv2.countNonZero(edges[:, :66]), cv2.countNonZero(edges[:, 67:])) >= 45


def _burning_host(frame):
    feet = verified_squad_feet(frame)
    if not feet or not _grounded_host(frame, feet):
        return
    x, y = feet
    body = frame.hsv[y-164:y-32, x-60:x+61]
    yellow = cv2.inRange(body, (8, 118, 188), (34, 255, 255))
    red = cv2.inRange(body, (0, 118, 162), (8, 255, 255))
    if 250 <= cv2.countNonZero(yellow) <= 5500 and cv2.countNonZero(red) >= 400:
        return feet


def _clear_burn(frame, ground_fire, *, recent_burn=False, missed_tail=False):
    """老紫的个人灼烧和四尾的全队地火提示分开判断。"""
    burning = frame.has('roshi_burn', .84)
    fires = []
    delayed = recent_burn and not burning
    if (burning or delayed) and first_stage(frame):
        if not frame.find('roshi_recovery', (308, 175, 750, 250), .83):
            return
        # 个人灼烧文字可能早于回复点消失。文字已消失时还须在本号身上看到火焰。
        feet = _burning_host(frame) if delayed else squad_feet(frame)
    elif ground_fire:
        # “靠近另外一侧的水元素”全队可见。只有本号身边有地火或已中灼烧才打断攻击。
        feet = verified_squad_feet(frame)
        if not feet and not frame.feet:
            feet = _tail_lower_feet(frame)
        fires = feet and _nearby_fires(frame, feet)
        if not burning and not fires:
            return
    else:
        return
    if not feet:
        return
    white = cv2.inRange(frame.bgr[298:759], (210, 210, 210), (255, 255, 255))
    water = cv2.resize(markers()['roshi_water'] * 255, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
    score, x, y = field_circle(white, water)
    if delayed and (score < .72 or abs(feet[0] - x) > 300 or abs(feet[1] - y) > 120):
        return
    if score >= .55 and cv2.countNonZero(player_glow(frame.hsv[y-24:y+24, x-82:x+82])) > 380:
        if abs(feet[0] - x) < 130 and abs(feet[1] - y) < 52:
            return
        return approach(feet, (x, y))
    if fires:
        # 水元素未入镜时不猜左右。在上方地面没有火光的情况下短移出贴底的火圈。
        x, y = feet
        above = frame.hsv[y-210:y-76, x-60:x+60]
        flames = cv2.inRange(above, (7, 146, 220), (36, 255, 255))
        if cv2.countNonZero(flames) < 120:
            return approach(feet, (x, y - 145))
        # 一侧火焰挡住正上方时，已读到零伤且脚下只有这一处地火才考虑斜退。
        if (missed_tail and frame.attack_button and not frame.impact_flash and len(fires) == 1
                and 270 <= x <= 953 and 60 <= abs(fires[0] - x) <= 125):
            away = -1 if fires[0] > x else 1
            hot = flames[:, -40:] if away < 0 else flames[:, :40]
            start, end = sorted((x + away * 20, x + away * 155))
            exit_lane = frame.hsv[y-210:y-76, start:end]
            if (cv2.countNonZero(hot) >= 460 and cv2.countNonZero(flames) - cv2.countNonZero(hot) <= 180
                    and cv2.countNonZero(cv2.inRange(exit_lane, (7, 146, 220), (36, 255, 255))) < 55):
                return approach(feet, (x + away * 110, y - 145))


def _host_ring_colors(frame, x, y, minimum, *, clipped=False):
    """检查首领脚圈两侧的红边和亮黄中心，排除火光及普通小怪。"""
    ring = frame.hsv[y-36:y+37, x-85:x+86]
    rim = cv2.inRange(ring, (0, 120, 135), (12, 255, 255))
    center = cv2.inRange(ring[18:54, 50:-50], (8, 68, 222), (31, 244, 255))
    edges = cv2.countNonZero(rim[:, :45]), cv2.countNonZero(rim[:, -45:])
    if clipped:
        # 汉的腿和飞石会压住一侧。另一侧、上下两段红弧和橙色中心必须同时清晰。
        return (min(edges) > minimum and max(edges) > 820 and cv2.countNonZero(center) > 1480
                and min(cv2.countNonZero(rim[:20]), cv2.countNonZero(rim[-20:])) > 300)
    return min(edges) > minimum and cv2.countNonZero(center) > 1100


def _upper_host_ring(frame, x, y):
    """枫跑到右上方时，确认技能键上方的橙圈。"""
    return (1150 <= x <= 1310 and 375 <= y <= 430 and first_stage(frame)
            and _host_ring_colors(frame, x, y, 800))


def _yagura_opening(frame):
    """矢仓开场的水镜和技能按钮会遮住大半脚圈。核对绿袍、衣领、身侧水光和左侧红弧。"""
    green = (20, 40, 60), (40, 175, 185)
    robe = cv2.inRange(frame.hsv[378:525, 825:1215], *green)
    for u, v, w, h, size in cv2.connectedComponentsWithStats(robe)[2][1:]:
        if not (57 <= w <= 90 and 56 <= h <= 84 and 2400 <= size <= 4300):
            continue
        x, y = int(825 + u + w // 2 - 22), int(378 + v + h // 2 + 100)
        collar = frame.hsv[y-232:y-172, x-20:x+45]
        water = frame.hsv[y-193:y-32, x-128:x-18]
        edge = frame.hsv[y-28:y+45, x-119:x-15]
        if (cv2.countNonZero(cv2.inRange(collar, *green)) > 725
                and cv2.countNonZero(cv2.inRange(water, (80, 60, 164), (108, 255, 255))) > 4800
                and cv2.countNonZero(cv2.inRange(edge, (0, 87, 152), (17, 255, 255))) > 750):
            return x, y


def _grounded_host_move(frame, *, missed=False, opening=False):
    """核对落地的本号与人柱力的距离。零伤时兼容被部分遮挡的红圈。"""
    feet = verified_squad_feet(frame)
    if not feet or not _grounded_host(frame, feet):
        return
    if opening:
        if not (320 <= feet[0] <= 520 and 425 <= feet[1] <= 660):
            return
        target = _yagura_opening(frame)
        if target:
            return approach(feet, target)
    orange = cv2.inRange(frame.hsv[298:759], (0, 65, 209), (32, 255, 255))
    score, x, y = field_circle(orange, _HOST)
    if opening and not 790 <= x <= 1170:
        return
    if missed:
        if not (.50 <= score and 95 <= x <= 1345 and 425 <= y <= 705) or (x > 1180 and y > 515):
            return
        if not _host_ring_colors(frame, x, y, 180, clipped=True):
            return
    elif score < .63 or not _host_ring_colors(frame, x, y, 500):
        return
    if abs(feet[0] - x) >= 160 or abs(feet[1] - y) >= 65:
        return approach(feet, (x, y))


def _airborne_host_move(frame, *, feet=None):
    """羽高和枫跃起时脚圈会高于常规搜索区。只追到地面上缘。"""
    upper_left = feet and feet[0] <= 500 and 425 <= feet[1] <= 500
    left = 680 if upper_left else 970
    orange = cv2.inRange(frame.hsv[150:360, left:], (0, 86, 152), (32, 255, 255))
    small = cv2.resize(orange, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(small, _HOST, cv2.TM_CCOEFF_NORMED))
    tx, ty = left + x * 2 + _HOST.shape[1], 150 + y * 2 + _HOST.shape[0]
    if score < .68 or not _host_ring_colors(frame, tx, ty, 580):
        return
    if upper_left:
        return approach(feet, (tx, 425))
    score, x, y = field_circle(player_glow(frame.hsv[298:759]), PLAYER_RING)
    if score < .42:
        if frame.feet:
            return
        # 水泡会压暗本号脚圈，摇杆盖住右端。仅在首领位置已确定时核对左侧下弧。
        ring = markers()['glow']
        h, w = ring.shape
        arc = ring[h//2:, w//4:3*w//4]
        cyan = cv2.inRange(frame.hsv[535:712, :560], (85, 40, 122), (99, 255, 255))
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(cyan, arc, cv2.TM_CCOEFF_NORMED))
        if score < .66 or cv2.countNonZero(cyan[y+h//2:y+h//2+10, x:x+arc.shape[1]]) > 230:
            return
        x, y = x + arc.shape[1] // 2, y + 535
    if x < 700 and 540 <= y <= 695:
        # 空中的红圈不代表可走到的纵坐标，只朝地面上缘靠拢。
        return approach((x, y), (tx, 425))


def _host_move(frame, *, opening=False, require_target=False, realign=False):
    """开场只认左侧出生点与右侧敌人。战斗中伤害停滞时也能从场边回场。"""
    field = frame.hsv[298:759]
    blue = player_glow(field)
    score, x, y = field_circle(blue, PLAYER_RING)
    if opening:
        if score < .33 or not (320 <= x <= 500 and 420 <= y <= 660):
            return
    elif score < .39:
        # 右侧技能遮住半个脚圈，按钮外还会留下亮蓝弧。
        if score < .29 or x < 1270 or cv2.countNonZero(blue[max(0, y - 334):y - 262, 1372:1420]) < 180:
            return
    orange = cv2.inRange(field, (0, 90, 170) if realign else (0, 65, 209), (32, 255, 255))
    confidence, tx, ty = field_circle(orange, _HOST)
    if ((opening or realign) and 320 <= x <= 610 and y >= 550 and score >= .4
            and confidence >= .60 and _upper_host_ring(frame, tx, ty)):
        return approach((x, y), (tx, ty))
    if realign and (confidence < .68 or abs(ty - y) < 55 or abs(tx - x) > 400):
        return
    if opening and not (720 <= tx <= 1200 and 410 <= ty <= 670):
        return
    if confidence >= (.60 if opening else .63):
        dx, dy = tx - x, ty - y
        if abs(dx) < 125 and abs(dy) < 55:
            return 'attack'
        # 斜向移动时，画面上的纵向位移约为横向的一半。
        dy = 0 if abs(dy) < 36 else dy * 2
        distance = hypot(dx, dy)
        return (round(328 + 260 * dx / distance), min(1060, round(826 + 260 * dy / distance)),
                round(min(1100, max(280, distance * 1.58))))
    if not opening and not require_target and abs(x - 720) > 220:
        return (52 if x > 720 else 604), 843, 965


def _dim_host_feet(frame):
    """技能压暗脚圈时，只用当前唯一的青色完整弧和落地轮廓复核站位。"""
    if not frame.attack_button:
        return
    cyan = cv2.inRange(frame.hsv[298:759], (86, 65, 135), (99, 255, 255))
    score, x, y = field_circle(cyan, PLAYER_RING)
    if score < .50 or not _grounded_host(frame, (x, y)):
        return
    cyan[:, max(0, x - 120):x + 120] = 0
    if field_circle(cyan, PLAYER_RING)[0] < .42:
        return x, y


def _right_host_move(frame):
    # 枫贴着右墙时技能键挡住了橙圈左半边。只看按键以外的亮黄中心和上下两道红边。
    strip = frame.hsv[360:595, 1360:]
    orange = cv2.inRange(strip, (0, 88, 164), (31, 255, 255))
    for _, top, width, height, area in cv2.connectedComponentsWithStats(orange)[2][1:]:
        if width < 68 or not 42 <= height <= 86 or area < 2600:
            continue
        y = 360 + int(top + height // 2)
        band = frame.hsv[y - 32:y + 33, 1360:]
        bright = cv2.inRange(band[13:52], (7, 78, 230), (31, 245, 255))
        red = cv2.inRange(band, (0, 120, 144), (12, 255, 255))
        if (cv2.countNonZero(bright) < 1200 or cv2.countNonZero(red[:13]) < 40
                or cv2.countNonZero(red[-13:]) < 40):
            continue
        score, px, py = field_circle(player_glow(frame.hsv[298:759]), PLAYER_RING)
        if score >= .42 and 450 <= px <= 1180 and py >= 590 and py - y >= 55:
            return approach((px, py), (1370, y))


def _upper_right_ring(frame):
    # 人柱力战上排被击退到右墙时，技能键外只剩脚圈最右侧的一小截。
    strip = player_glow(frame.hsv[390:535, 1362:1436])
    if (cv2.countNonZero(strip[:, 51:]) > 55
            or cv2.countNonZero(strip[:30]) + cv2.countNonZero(strip[104:]) > 45):
        return False
    blobs = cv2.connectedComponentsWithStats(strip[34:100, :44])[2][1:]
    return any(w >= 10 and h >= 8 and 95 <= size < 1250 for _, _, w, h, size in blobs)


def _clipped_host(frame, elapsed, previous):
    """技能键盖住上排脚圈。只把前帧的左弧与当前同处的右弧拼在一起。"""
    field = frame.hsv[298:759]
    blue = player_glow(field)
    score, x, y = field_circle(blue, PLAYER_RING)
    if score < .25 or not (1270 <= x <= 1345 and 425 <= y <= 490):
        return None, None
    feet = verified_squad_feet(frame)
    if feet and (abs(feet[0] - x) > 55 or abs(feet[1] - y) > 35):
        return None, None
    orange = cv2.inRange(field, (0, 65, 209), (32, 255, 255))
    confidence, tx, ty = field_circle(orange, _HOST)
    if confidence >= .60:
        # 本帧仍看得见目标时绝不沿用旧坐标。左弧须在按钮外，按钮自身会发蓝光。
        row = y - 298
        left = blue[row-34:row+35, x-105:min(x-51, 1255)]
        if (confidence >= .65 and 215 <= tx <= 900 and 420 <= ty <= 674
                and _host_ring_colors(frame, tx, ty, 620)
                and any(10 <= w <= 48 and 15 <= h <= 57 and 205 <= n <= 1150
                        for _, _, w, h, n in cv2.connectedComponentsWithStats(left)[2][1:])):
            return (elapsed, (x, y), (tx, ty)), None
    elif previous and _upper_right_ring(frame):
        seen, (px, py), target = previous
        if 0 < elapsed - seen <= 1.8 and abs(px - x) <= 32 and abs(py - y) <= 20:
            return None, approach((x, y), target)
    return None, None


def _lower_right_arc(frame):
    """下排被普攻键挡住时，键外的青弧上下两端都应发亮，整块水光不算。"""
    strip = frame.hsv[555:706, 1372:1438]
    cyan = cv2.inRange(strip, (84, 75, 170), (99, 255, 255))
    cyan = cv2.morphologyEx(cyan, cv2.MORPH_OPEN, None)
    x, y, w, h = cv2.boundingRect(cyan)
    if not (18 <= w <= 50 and 28 <= h <= 65 and 280 <= cv2.countNonZero(cyan) <= 1400):
        return
    if cv2.countNonZero(cyan) > .76 * w * h:
        return
    bright = player_glow(strip[y:y+h, x:x+w])
    if (min(cv2.countNonZero(bright[:h//2]), cv2.countNonZero(bright[h//2:])) < 40
            or cv2.countNonZero(cyan[y:y+h, x+2*w//3:x+w]) < 100):
        return
    return 555 + y + h // 2


def _utakata_position(frame):
    """水面会冲淡羽高的脚圈。保留原有脚圈识别的优先级。"""
    orange = cv2.inRange(frame.hsv[298:759], (0, 65, 209), (32, 255, 255))
    if field_circle(orange, _HOST)[0] >= .60:
        return
    # 橙色腰带、上下浅蓝长袍与深蓝衣襟缺一不可，避免追向白绝或同色特效。
    sash = cv2.inRange(frame.hsv[360:566, 228:920], (7, 145, 156), (26, 255, 255))
    target = None
    for u, v, width, height, n in cv2.connectedComponentsWithStats(sash)[2][1:]:
        if not (40 <= width <= 86 and 8 <= height <= 32 and width > 2 * height and 290 <= n <= 1200):
            continue
        cx, cy = int(228 + u + width // 2), int(360 + v + height // 2)
        robe = frame.hsv[cy-65:cy+152, cx-74:cx+74]
        pale = cv2.inRange(robe, (93, 29, 141), (116, 96, 239))
        lapel = cv2.inRange(robe, (112, 87, 55), (138, 225, 160))
        if (cv2.countNonZero(pale[:57]) < 1450 or cv2.countNonZero(pale[75:]) < 4800
                or cv2.countNonZero(lapel) < 520):
            continue
        if target:
            return
        target = cx, cy + 160
    return target


class HostBattle:
    """首轮人柱力在右侧出场。长时间没有新伤害时先从屏幕边缘回到战斗区。"""

    def __init__(self):
        self.opened = False
        self.hit = False
        self.width = None
        self.last_progress = 0
        self.last_move = 0
        self.last_recovery = -10
        self.last_burn = None
        self.health = None
        self.fire_until = -1
        self.right_ring = None
        self.clipped_host = None
        self.lower_arc = None
        self.can_search = True
        self.pursuit = Pursuit()

    def _opening(self, frame, elapsed, damage):
        if not self.can_search or (damage is not None and first_stage(frame) and boss_health_bar(frame) is not None):
            return self._join_host(frame, elapsed, damage)
        # 若加载结束时敌人已经落地，直接按敌我脚圈调整纵向距离。
        move = _host_move(frame, opening=True)
        if move:
            return move
        if elapsed < 1.15:
            return 'wait'
        return 606, 841, 1150

    def _join_host(self, frame, elapsed, damage):
        # 首帧就有血条时战斗已经开始，可能早已被击退，不能再假定本号从左边出生。
        self.can_search = False
        if damage is None or not frame.attack_button or frame.impact_flash or not first_stage(frame):
            self.right_ring = None
            self.pursuit.side = None
            return
        move = self.pursuit.follow(frame, elapsed)
        if move:
            return move
        if self.pursuit.side:
            self.right_ring = None
        elif verified_squad_feet(frame):
            self.right_ring = None
            move = _grounded_host_move(frame, missed=True)
            if move:
                return move
        elif _upper_right_ring(frame):
            # 允许特效短暂遮挡中间一帧，出手这一帧必须重新看见右墙亮弧。
            if self.right_ring is not None and 0 < elapsed - self.right_ring <= 1.3:
                return approach((1306, 456), (690, 560))
            self.right_ring = elapsed
        if elapsed < 1.15:
            return 'wait'

    def step(self, frame, elapsed, damage, *, low_share=False):
        previous_host, self.clipped_host = self.clipped_host, None
        previous_arc, self.lower_arc = self.lower_arc, None
        if damage is not None:
            width = damage[1]
            if self.width is not None and width > self.width:
                previous_host = previous_arc = None
            if width > 0:
                self.hit = True
            if width != self.width:
                self.width = width
                self.last_progress = elapsed
        if not self.opened and not self.hit and elapsed < 3:
            move = self._opening(frame, elapsed, damage)
            if move == 'wait':
                return move
            self.opened = True
            if move:
                self.last_move = elapsed
            return move
        # 老紫和尾兽都能打断开场走位。本号仍为零时，允许提前跟随连续出现的方向箭头。
        missed = not self.hit and damage is not None and damage[1] == 0
        missed_tail = missed and second_stage(frame)
        missed_host = missed and first_stage(frame)
        if damage is None or damage[1] < 180 or not first_stage(frame) or frame.impact_flash:
            self.health = None
        if frame.impact_flash and first_stage(frame):
            self.pursuit.side = None
            self.right_ring = None
            return
        if frame.has('roshi_burn', .84) and first_stage(frame):
            self.last_burn = elapsed
        if self.last_burn is not None and (elapsed - self.last_burn > 9 or not first_stage(frame)):
            self.last_burn = None
        if frame.has('tail_ground_fire', .62) and second_stage(frame):
            # 提示消失后场地仍可能有火，须在新帧重新定位本号和地火。
            self.fire_until = elapsed + 8
        ground_fire = elapsed <= self.fire_until and second_stage(frame)
        previous = self.right_ring
        self.right_ring = elapsed if missed_host and _upper_right_ring(frame) else None
        # 枫会迎面跑过来，开场直走后可能上下错开。仅在零伤且两个脚圈都清晰时斜移。
        if missed_host and self.opened and elapsed < 4 and elapsed - self.last_move >= 1.5:
            move = _host_move(frame, realign=True)
            # 「开始战斗」还在时首步可能只走了很短一段。从出生点再追一次，不能按上一帧猜方向。
            if not move and self.can_search and frame.attack_button and self.last_burn is None and not enemy_side(frame):
                move = _grounded_host_move(frame, missed=True, opening=True)
            if move:
                self.can_search = False
                self.last_move = elapsed
                return move
        # 连续零伤时不必再等五秒。只有当前双方都能定位且没有屏外箭头，才提前调整上下排。
        if (missed_host and frame.attack_button and self.last_burn is None and elapsed >= 4
                and elapsed - self.last_move >= 1.4 and elapsed >= self.pursuit.next_move):
            move = _grounded_host_move(frame, missed=True)
            if move and not enemy_side(frame):
                self.pursuit.side = None
                self.pursuit.next_move = elapsed + 3
                self.can_search = False
                self.last_move = elapsed
                return move
        if elapsed - self.last_move < (2 if missed_tail or missed_host else 4):
            self.pursuit.observe(frame, elapsed)
            return
        if elapsed - self.last_recovery > 9:
            recovery = _clear_burn(frame, ground_fire, recent_burn=self.last_burn is not None,
                                   missed_tail=missed_tail)
            if recovery:
                self.can_search = False
                self.last_burn = None
                self.last_recovery = self.last_move = elapsed
                return recovery
        move = self.pursuit.follow(frame, elapsed)
        if self.pursuit.side:
            return
        if ground_fire and not move:
            # 不能仅因伤害条暂停变化，就在地火中盲目左右搜索。
            return
        if (not move and self.right_ring is not None and previous is not None
                and self.last_move < previous and 0 < elapsed - previous < 3 and elapsed - self.last_move >= 3):
            # 两帧都卡在上排同一侧时斜向回场，不沿用上次搜索后的反方向。
            move = approach((1306, 456), (690, 560))
        if not move:
            stalled = elapsed - max(self.last_progress, self.last_move) > (9 if self.hit else 5)
            move = self._rejoin(frame, elapsed, damage, stalled, low_share, missed)
            if (not move and damage is not None and 0 < damage[1] < 96
                    and self.last_burn is None and first_stage(frame)):
                if low_share:
                    self.clipped_host, move = _clipped_host(frame, elapsed, previous_host)
                if not move and not self.clipped_host:
                    move = self._water_wall(frame, elapsed, previous_arc, low_share)
        if move:
            self.lower_arc = None
            self.can_search = False
            self.last_move = elapsed
        return move

    def _water_wall(self, frame, elapsed, previous, low_share):
        # 水花会短暂盖住脚圈。允许两次同位置的亮弧之间隔一帧，目标只能看当前帧。
        if not frame.attack_button or frame.feet or verified_squad_feet(frame):
            return
        y = _lower_right_arc(frame)
        recent = previous and 0 < elapsed - previous[0] <= 2.8
        if not y:
            if recent and not previous[2]:
                self.lower_arc = previous[0], previous[1], True
            return
        self.lower_arc = elapsed, y, False
        if low_share and recent and abs(y - previous[1]) <= 18:
            target = _utakata_position(frame)
            if target:
                return approach((1310, y), target)

    def _rejoin(self, frame, elapsed, damage, stalled, low_share, missed):
        move = None
        if not first_stage(frame):
            return
        if self.hit and self.width >= 180:
            if damage is None:
                return
            if self.health is None:
                self.health = HealthWatch()
            if self.health.stalled(frame, elapsed) and elapsed - self.last_move > 7.5:
                return _grounded_host_move(frame)
            return
        if missed:
            # 被击退或封印后，不能假定上次摇杆已把本号带到了另一侧。
            # 一旦看清过本号，后面只能靠新位置纠偏，不能沿旧方向来回搜索。
            feet = verified_squad_feet(frame)
            if feet:
                self.can_search = False
                # 被击飞时仍有完整蓝圈。场内看不到落地轮廓，不能仅凭蓝圈左右位置反向推杆。
                in_field = frame.attack_button and 245 <= feet[0] <= 1080 and 425 <= feet[1] <= 700
                if (in_field or self.last_burn is not None and feet[1] >= 525) and not _grounded_host(frame, feet):
                    return
        if low_share:
            # 占比仍在下降时条长每帧都可能改变。只有能定位首领才提前纠正，不靠条长猜方向。
            move = (_airborne_host_move(frame, feet=verified_squad_feet(frame))
                    or _right_host_move(frame) or _host_move(frame, require_target=True))
            if move == 'attack':
                return
        if not move and missed and elapsed - self.last_progress >= 5 and elapsed - self.last_move >= 3:
            move = _airborne_host_move(frame, feet=feet)
        if not move and missed and elapsed - self.last_progress >= 8:
            move = _right_host_move(frame)
        if not move and not low_share and stalled and (damage is not None or self.hit):
            # 占比很低时橙条会短到读不出来。已命中过人柱力时只依靠当前敌我脚圈追击。
            move = _host_move(frame, require_target=damage is None or missed)
            if move == 'attack':
                return
        if not move and damage is not None and stalled and not low_share:
            if missed:
                if feet and abs(feet[0] - 720) > 220:
                    return (604 if feet[0] < 720 else 52), 843, 965
                # 开局全程没有定位成功时只向首领出生侧试一次。暗圈不能代替本号。
                if self.can_search and not frame.feet and (not self.opened or elapsed >= 10):
                    return 604, 843, 965
                return
            # 上一次摇杆可能被击飞打断。看不清首领时只从当前所在侧回场，不按上次方向折返。
            feet = verified_squad_feet(frame) or _dim_host_feet(frame)
            if feet and abs(feet[0] - 720) > 185:
                return approach(feet, (720, feet[1]))
        return move


def _spawn_side(frame):
    feet = frame.feet
    if feet and 625 < feet[1] < 790 and 370 < feet[0] < 1070:
        return 1 if feet[0] < 720 else -1
    # 右侧技能按钮会盖住半个蓝圈。仅在开场两块出生区域寻找剩余的亮蓝弧。
    blue = frame.foot_ring_mask(660, 780)
    left = cv2.countNonZero(blue[:, 375:710])
    right = cv2.countNonZero(blue[:, 804:946])
    if 310 < left < 2600 and right < 160:
        return 1
    if 280 < right < 2100 and left < 160:
        return -1


def _isobu_face(frame):
    """落地第一帧前爪可能被队友遮住，灰色头部两侧仍各有一片粉色内壳。"""
    band = frame.hsv[288:455, :810]
    pink = cv2.inRange(band, (156, 55, 85), (179, 188, 235))
    gray = cv2.inRange(band, (81, 3, 126), (132, 57, 231))
    if cv2.countNonZero(pink) < 20000:
        return
    best, center = 8800, None
    for x in range(348, 576, 12):
        score = min(cv2.countNonZero(pink[:, x-201:x-99]),
                    cv2.countNonZero(pink[:, x+99:x+201]),
                    cv2.countNonZero(gray[:, x-56:x+56]))
        if score > best:
            best, center = score, x
    return center


def _isobu_lower_arc(frame, previous):
    """三尾落地震屏时，本号下排的亮圈会变暗。只复核上一帧完整脚圈附近的下弧。"""
    if not previous or previous[1] < 660 or frame.feet or verified_squad_feet(frame):
        return
    band = frame.hsv[622:749, 212:819]
    cyan = cv2.inRange(band, (86, 51, 122), (100, 255, 255))
    ring = markers()['ring']
    scores = cv2.matchTemplate(cyan, ring, cv2.TM_CCOEFF_NORMED)
    _, score, _, (u, v) = cv2.minMaxLoc(scores)
    h, w = ring.shape
    x, y = 212 + u + w // 2, 622 + v + h // 2
    if score < .36 or abs(x - previous[0]) > 72 or abs(y - previous[1]) > 20:
        return
    scores[max(0, v-38):v+39, max(0, u-97):u+98] = 0
    arc = (cyan[v:v+h, u:u+w] & ring)[h//2:]
    if (scores.max() < .30 and cv2.countNonZero(arc) >= 410
            and cv2.countNonZero(arc & player_glow(band[v+h//2:v+h, u:u+w])) >= 22
            and min(cv2.countNonZero(arc[:, :w//2]), cv2.countNonZero(arc[:, w//2:])) >= 80
            and band[v+18:v+36, u+25:u+w-25, 2].mean() < 194 and _grounded_host(frame, (x, y))):
        return x, y


class TailBattle(HostBattle):
    """第二阶段可能从任一侧出生，先朝场内靠近再出招。"""

    def __init__(self):
        super().__init__()
        self.direction = None
        self.knockback = None
        self.landing_target = None
        self.guard_tip = None
        self.lower_ring = None

    def _opening(self, frame, elapsed, damage):
        if self.direction is None:
            self.direction = _spawn_side(frame)
        if elapsed < 1.1:
            return 'wait'
        if self.direction:
            return 328 + 264 * self.direction, 738, 830

    def _rejoin(self, frame, elapsed, damage, stalled, low_share, missed):
        previous, self.knockback = self.knockback, None
        prior_target, self.landing_target = self.landing_target, None
        prior_tip, self.guard_tip = self.guard_tip, None
        prior_ring, self.lower_ring = self.lower_ring, None
        # 二阶段没有人柱力的目标脚圈。占比过低、条长停滞或开场被打断时只从边缘回场。
        if not (stalled or low_share and self.hit or missed and elapsed - self.last_move >= 4):
            return
        if not second_stage(frame):
            return
        feet = _tail_feet(frame, allow_lower=damage is not None)
        if missed and frame.attack_button and not frame.impact_flash and frame.has('isobu_guard', .82):
            move = self._isobu_guard(frame, elapsed, feet, prior_tip)
            if move:
                return move
        if missed and 4 <= elapsed <= 14 and frame.attack_button and not frame.impact_flash:
            # 正脸只作第一帧参照。先留在原位出招，下一帧必须用前爪复核实际落点。
            if not prior_target and feet and 354 <= feet[0] < 660 and 620 <= feet[1] <= 740:
                face = _isobu_face(frame)
                if face:
                    self.landing_target = elapsed, face, 595, feet
                    return
            move = self._isobu_landing(frame, elapsed, feet, prior_target)
            if move:
                return move
        if stalled and damage is not None and damage[1] >= 180 and frame.attack_button and not frame.impact_flash:
            move = self._isobu_push(frame, elapsed, feet, previous)
            if move:
                return move
        if (not feet and low_share and damage and 0 < damage[1] < 96
                and frame.attack_button and not frame.impact_flash and not frame.feet):
            # 特效会压暗脚圈。只在连续两帧看到本号仍在下沿同一位置时向内回场。
            ring = _dim_lower_ring(frame)
            if ring:
                self.lower_ring = elapsed, ring
                if prior_ring:
                    seen, (px, py) = prior_ring
                    if (self.last_move < seen < elapsed <= seen + 2.5
                            and abs(px - ring[0]) <= 60 and abs(py - ring[1]) <= 25):
                        return approach(ring, (724, 560))
        if not feet:
            return
        x, y = feet
        if damage is not None and y >= 650:
            return approach(feet, (724, 560))
        # 本号橙条缩至一像素以下仍能复核贴墙位置。不能直接采信可能属于队友的暗圈。
        if abs(x - 720) > 570:
            return (604 if x < 720 else 52), 843, 965

    def _isobu_landing(self, frame, elapsed, feet, previous):
        # 三尾落地时镜头向左推，贴底角色按场中回位会从首领右侧走远。
        # 震屏让爪子出现重影，爪子左上方还得有粉色内壳和灰色前臂。
        score, (x, y) = frame.locate('isobu_claw', (480, 492, 1090, 668))
        if score < .52 or not (610 <= x <= 972 and 555 <= y <= 622):
            return
        shell = frame.hsv[y-292:y-190, x-378:x-244]
        arm = frame.hsv[y-173:y-37, x-86:x+19]
        if (cv2.countNonZero(cv2.inRange(shell, (156, 55, 85), (179, 188, 235))) < 4900
                or cv2.countNonZero(cv2.inRange(arm, (81, 3, 126), (132, 57, 231))) < 5100):
            return
        target = x - 468, y + 14
        if score >= .60:
            self.landing_target = elapsed, *target, None
        if not previous:
            return
        seen, last_x, last_y, prior_feet = previous
        if not (self.last_move < seen < elapsed <= seen + 2 and 105 <= last_x - target[0] <= 310
                and abs(last_y - target[1]) <= 38):
            return
        if not feet and score >= .67:
            feet = _isobu_lower_arc(frame, prior_feet)
        if not feet or not (354 <= feet[0] < 660 and 620 <= feet[1] <= 740):
            return
        if feet[1] < 650 and not _grounded_host(frame, feet):
            return
        dx = feet[0] - target[0]
        if dx >= 165 or (prior_feet and dx >= 115 and feet[1] - target[1] >= 80):
            return approach(feet, target)

    def _isobu_guard(self, frame, elapsed, feet, previous):
        # 防御时爪子缩回壳中，左上方仍露出带折纹的尾尖。用灰度轮廓应对队友的火光。
        area = cv2.cvtColor(frame.bgr[:264, 108:561], cv2.COLOR_BGR2GRAY)
        small = cv2.resize(area, (151, 88), interpolation=cv2.INTER_AREA)
        scores = cv2.matchTemplate(small, markers()['isobu_tail_tip'], cv2.TM_CCOEFF_NORMED)
        _, score, _, (u, v) = cv2.minMaxLoc(scores)
        x, y = 168 + 3 * u, 70 + 3 * v
        if score >= .80:
            self.guard_tip = elapsed, x, y
        if not previous or score < .62 or not feet:
            return
        seen, px, py = previous
        if (self.last_move < seen < elapsed <= seen + 2 and abs(x - px) <= 36 and abs(y - py) <= 28
                and 90 <= feet[0] - x <= 355 and 540 <= feet[1] <= 640 and _grounded_host(frame, feet)):
            return approach(feet, (x - 65, feet[1]))

    def _isobu_push(self, frame, elapsed, feet, previous):
        # 三尾破壳结束后恢复橙色血条。占比接近满条时，用首领血条排除仍在命中的情况。
        bar = frame.hsv[750:756, 269:809]
        warm = cv2.inRange(bar, (0, 130, 150), (32, 255, 255))
        if cv2.countNonZero(warm) < warm.size * .88:
            return
        health = cv2.mean(frame.bgr[750:756, 269:809])[:3]
        if feet:
            if 680 <= feet[0] <= 980 and 565 <= feet[1] <= 645:
                self.knockback = elapsed, feet, health, False
            return
        if not previous:
            return
        when, (x, y), start, tracked = previous
        if not self.last_move < when < elapsed <= when + 1.8 or max(abs(a-b) for a, b in zip(start, health)) > 2:
            return
        claw = frame.find('isobu_claw', (0, 536, 225, 671), .84)
        if not claw:
            return
        # 技能键后方只剩暗弧。必须从本号亮圈起连续两次向右后退，同期左侧都能看到三尾的爪。
        arc = _fading_ring(frame)
        if not arc or not 50 <= arc[0] - x <= 265 or abs(arc[1] - y) > 35:
            return
        if tracked:
            if arc[0] >= 1110:
                return approach(arc, (claw[0] + 370, claw[1] + 28))
            return
        self.knockback = elapsed, arc, start, True


def _fading_ring(frame):
    # 保留起点左侧的弧，裁到半圈时模板会把同一位置错当作前进了半个身位。
    cyan = cv2.inRange(frame.hsv[547:688, 764:], (82, 26, 92), (101, 218, 255))
    if cv2.countNonZero(cyan) > 2700:
        return
    ring = markers()['ring']
    scores = cv2.matchTemplate(cyan, ring, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    h, w = ring.shape
    if score < .23 or cv2.countNonZero(cyan[y:y+h, x:x+w] & ring) < 135:
        return
    scores[max(0, y-41):y+42, max(0, x-82):x+83] = 0
    if scores.max() >= score - .06:
        return
    return x + 764 + w // 2, y + 547 + h // 2


def _dim_lower_ring(frame):
    """二阶段近景脚圈的边缘发蓝，只在弧上仍有足够亮青色时采用。"""
    band = frame.hsv[620:807, :1176]
    blue = cv2.inRange(band, (96, 145, 148), (103, 255, 255))
    mask_tail_bar(frame, blue, 620)
    joined = cv2.morphologyEx(blue, cv2.MORPH_CLOSE, np.ones((5, 15), np.uint8))
    candidate = None
    for x, y, w, h, _ in cv2.connectedComponentsWithStats(joined)[2][1:]:
        if not (123 <= w <= 144 and 45 <= h <= 58 and y + h // 2 >= 68):
            continue
        ring = blue[y:y+h, x:x+w]
        glow = player_glow(band[y:y+h, x:x+w])
        if (not 1250 <= cv2.countNonZero(ring) <= 2120 or cv2.countNonZero(ring & glow) < 240
                or min(cv2.countNonZero(ring[:, :25]), cv2.countNonZero(ring[:, -25:])) < 90
                or cv2.countNonZero(ring[:10, 20:-20]) < 120 or cv2.countNonZero(ring[-15:, 20:-20]) < 360
                or cv2.countNonZero(ring[h//2-6:h//2+6, 35:-35]) > 145):
            continue
        if candidate:
            return
        candidate = int(x + w // 2), int(620 + y + h // 2)
    return candidate


def _tail_feet(frame, *, allow_lower):
    """只用本帧亮青色脚圈。大招横扫全屏时，常规模板也可能误中技能的青色边缘。"""
    cyan = player_glow(frame.hsv[430:805])
    mask_tail_bar(frame, cyan, 430)
    if cv2.countNonZero(cyan) > 12000:
        return
    # 右侧大招按钮的圆弧会在冷却期间亮起。
    cyan[:95, 1210:] = 0
    feet = verified_squad_feet(frame)
    if feet and feet[0] > 1210 and feet[1] < 525:
        return
    # 贴墙时技能键和队友暗圈可能抢走常规模板的高分。只在亮青色图上寻找完整的小圈。
    ring = markers()['ring']
    matches = cv2.matchTemplate(cyan, ring, cv2.TM_CCOEFF_NORMED)
    _, score, _, (left, top) = cv2.minMaxLoc(matches)
    if score < .50:
        # 血条上方的残弧只能辅助已读到本人伤害行的贴底判断。
        return feet or (_tail_lower_feet(frame) if allow_lower else None)
    x, y = left + ring.shape[1] // 2, 430 + top + ring.shape[0] // 2
    if feet and (abs(feet[0] - x) > 90 or abs(feet[1] - y) > 45):
        return
    matches[max(0, top-45):top+46, max(0, left-90):left+91] = 0
    if matches.max() >= .50:
        return
    if feet:
        return feet
    if abs(x - 720) > 570 and frame.hsv[y-10:y+11, x-39:x+40, 2].mean() < 220:
        return x, y


def _bottom_ring(hsv):
    """贴底时只能看到上半圈。先找弧形，再确认弧线上有本号的亮青色。"""
    ring = markers()['ring']
    arc = ring[:ring.shape[0] // 2]
    cyan = cv2.inRange(hsv, (85, 40, 122), (99, 255, 255))
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(cyan, arc, cv2.TM_CCOEFF_NORMED))
    if score < .45:
        return
    part = hsv[y:y + arc.shape[0], x:x + arc.shape[1]]
    if cv2.countNonZero(player_glow(part) & arc) >= 20:
        return x + arc.shape[1] // 2, y + arc.shape[0]


def _tail_lower_feet(frame):
    # 被四尾击退后，亮弧可能贴着左边缘，在摇杆下方。右侧仍要避开技能键。
    lower = frame.hsv[730:, :1160].copy()
    mask_tail_bar(frame, lower, 730)
    left = _bottom_ring(lower[:, :720])
    right = _bottom_ring(lower[:, 720:])
    if left and not right:
        return left[0], left[1] + 730
    if right and not left:
        return right[0] + 720, right[1] + 730
    if left and right:
        return
    # 脚圈被画面底部截断，上半圈也被人物挡住时，只剩血条下方两侧的亮弧。
    strip = player_glow(lower[26:])
    # 首领血条末端偶尔有几颗亮青色像素，不能让它们把两段脚圈的外接框拉长。
    strip = cv2.morphologyEx(strip, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    x, y, w, h = cv2.boundingRect(strip)
    if (80 <= w <= 126 and 15 <= h <= 47 and y + h >= 44
            and cv2.countNonZero(strip[:, x:x + 30]) > 80
            and cv2.countNonZero(strip[:, x + w - 30:]) > 80
            and cv2.countNonZero(strip[:, x + 30:x + w - 30]) < 80):
        return x + w // 2, min(809, 756 + y + 16)


def _right_wall_ring(frame, blue):
    # 魔像右脚会把本号击退到普攻键后。左侧缝隙只露出一小段亮弧，不能拿队友暗圈补全。
    glow = player_glow(frame.hsv[620:735, 1150:1210])
    x, y, w, h = cv2.boundingRect(glow)
    if (19 <= x <= 35 and 45 <= y <= 65 and 12 <= w <= 32 and 17 <= h <= 40
            and 115 <= cv2.countNonZero(glow) <= 390 and not frame.feet):
        return True
    # 贴近右墙时脚圈中心正好在技能键后。只看按钮右边露出的青色弧，排除大块特效。
    strip = blue[:194, 1377:]
    x, y, w, h = cv2.boundingRect(strip)
    if not (20 <= w <= 55 and 20 <= h <= 60 and 69 <= y <= 119):
        return False
    arc = strip[y:y+h, x:x+w]
    bright = player_glow(frame.hsv[446+y:446+y+h, 1377+x:1377+x+w])
    return 240 <= cv2.countNonZero(arc) <= 1200 and cv2.countNonZero(bright & arc) >= 60


def _corner(frame):
    # 白面具常把人击退到伤害栏下方。先找两侧完整的脚圈，排除右侧技能按钮的蓝光。
    area = frame.hsv[446:734]
    blue = cv2.inRange(area, (85, 40, 122), (106, 255, 255))
    wall_ring = _right_wall_ring(frame, blue)
    # 技能键旁的半圈不能再当作完整脚圈参与打分，尤其是队友的暗蓝弧。
    blue[10:151, 1216:] = 0

    def ring(strip, colors):
        if cv2.countNonZero(strip) > 9000:
            return 0
        candidates = []
        for key in ('ring', 'glow'):
            scores = cv2.matchTemplate(strip, markers()[key], cv2.TM_CCOEFF_NORMED)
            _, score, _, point = cv2.minMaxLoc(scores)
            candidates.append((score, key, point))
        score, key, (x, y) = max(candidates)
        if score <= .34:
            return score
        # 风暴白边和队友的深蓝圈都能连续命中圆弧。只复核弧线本身，不能把上方技能键
        # 的青色算进去。受击时本号会变暗，但仍有一段饱和的青弧。
        shape = markers()[key]
        h, w = shape.shape
        arc = strip[y:y+h, x:x+w] & shape
        cyan = cv2.inRange(colors[y:y+h, x:x+w], (85, 70, 140), (99, 255, 255))
        if cv2.countNonZero(cyan & arc) < max(48, cv2.countNonZero(arc) / 3):
            return 0
        return score

    left = ring(blue[:, :285], area[:, :285])
    right = ring(blue[:, -285:], area[:, -285:])
    if max(left, right) > .34:
        if abs(left - right) > .08:
            return 'left' if left > right else 'right'
        return

    left = _bottom_ring(frame.hsv[-52:, :285])
    right = _bottom_ring(frame.hsv[-52:, -285:]) or wall_ring
    if left and right:
        return
    if left or right:
        return 'left' if left else 'right'

    # 脚圈被遮住时，仍可根据紧贴屏幕边缘的亮青色回场。
    bottom = player_glow(frame.hsv[738:])
    left, right = cv2.countNonZero(bottom[:, :114]), cv2.countNonZero(bottom[:, -115:])
    if 235 < left < 5000 and right < 180:
        return 'left'
    if 235 < right < 5000 and left < 180:
        return 'right'


def _dim_left_ring(frame):
    # 白面具的烟雾会压暗左下角脚圈。只用完整的青色弧线复核刚看见的亮圈。
    if (frame.feet and frame.feet[0] >= 285) or cv2.countNonZero(player_glow(frame.hsv[720:, -224:])) >= 180:
        return False
    cyan = cv2.inRange(frame.hsv[720:, :224], (85, 40, 122), (99, 255, 255))
    ring = markers()['ring']
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(cyan, ring, cv2.TM_CCOEFF_NORMED))
    h, w = ring.shape
    return score > .34 and y + h // 2 >= 45 and cv2.countNonZero(cyan[y:y+h, x:x+w] & ring) >= 200


def _trunk_left_ring(frame):
    """躯干战左下角的雨幕会压暗脚圈。底边被裁切时仍要看到本号的亮弧。"""
    area = frame.hsv[717:, :258]
    cyan = cv2.inRange(area, (85, 32, 90), (103, 255, 255))
    if cv2.countNonZero(cyan) > 3400:
        return False
    if _bottom_ring(area[-52:]):
        return True
    ring = markers()['ring']
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(cyan, ring, cv2.TM_CCOEFF_NORMED))
    h, w = ring.shape
    overlap = cyan[y:y+h, x:x+w] & ring
    return (score >= .42 and cv2.countNonZero(overlap[:, :w//2]) >= 135
            and cv2.countNonZero(overlap[:, w//2:]) >= 135)


def _trunk_bottom_arc(floor):
    """躯干房贴底时脚圈被血条和下沿分割，只取一对高度接近的亮青弧。"""
    parts = [(int(x + w//2), int(y + h//2))
             for x, y, w, h, size in cv2.connectedComponentsWithStats(floor)[2][1:]
             if 6 <= w <= 52 and 6 <= h <= 36 and 60 <= size <= 620 and y+h >= 16]
    pairs = [(x + u) // 2 for x, y in parts for u, v in parts
             if 60 <= u-x <= 126 and abs(y-v) <= 14 and max(y, v) >= 20]
    if len(pairs) == 1:
        return pairs[0]


def _trunk_right_ring(frame):
    """普攻键盖住右墙脚圈左半边。右上弧的左下方还应露出一段下弧。"""
    area = frame.hsv[595:730, 1360:]
    cyan = cv2.inRange(area, (84, 28, 85), (105, 255, 255))
    if cv2.countNonZero(cyan) > 2200:
        return False
    arc = cv2.inRange(area[:, 22:], (85, 40, 119), (100, 255, 255))
    for x, y, w, h, size in cv2.connectedComponentsWithStats(arc)[2][1:]:
        if not (11 <= w <= 36 and 10 <= h <= 29 and 80 <= size <= 580 and x + w < 54):
            continue
        center = int(y + h // 2)
        if (25 <= center <= 95 and cv2.countNonZero(cyan[center+14:center+37, 4:43]) >= 105
                and cv2.countNonZero(cyan[center-3:center+11, 4:25]) < 50
                and cv2.countNonZero(cyan[center+16:center+38, 50:]) < 65):
            return True
    return False


def _trunk_skill_arc(frame):
    """躯干把本号击退到奥义键右侧时，脚圈只剩下弧和右半圈。"""
    area = frame.hsv[498:598, 1330:]
    cyan = cv2.inRange(area, (85, 35, 92), (103, 255, 255))
    if cv2.countNonZero(cyan) > 1800:
        return
    ring = markers()['ring']
    # 避开按钮本体，仅保留中心左侧的 18 像素用于定位下弧。
    arc = ring[:, ring.shape[1]//2 - 18:]
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(cyan, arc, cv2.TM_CCOEFF_NORMED))
    if score < .38:
        return
    h, w = arc.shape
    right = arc[:, 18:] & cyan[y:y+h, x+18:x+w]
    glow = player_glow(area[y:y+h, x+18:x+w])
    if cv2.countNonZero(right) >= 250 and cv2.countNonZero(right & glow) >= 145:
        return 1330 + x + 18, 498 + y + h//2


def _trunk_lower_lane(frame, feet):
    """离开墙角后仍可能在躯干下排打空。核对完整青圈两侧，排除同场其他亮圈。"""
    x, y = feet
    if not (315 <= x <= 1125 and abs(x-720) >= 185 and 640 <= y <= 688):
        return
    blue = player_glow(frame.hsv[430:718, 170:1210])
    ring = markers()['ring']
    scores = cv2.matchTemplate(blue, ring, cv2.TM_CCOEFF_NORMED)
    _, score, _, (u, v) = cv2.minMaxLoc(scores)
    h, w = ring.shape
    if score < .40 or abs(u + w//2 + 170 - x) > 20 or abs(v + h//2 + 430 - y) > 12:
        return
    arc = blue[v:v+h, u:u+w] & ring
    scores[max(0, v-48):v+49, max(0, u-90):u+91] = 0
    if (min(cv2.countNonZero(arc[:, :w//2]), cv2.countNonZero(arc[:, w//2:])) >= 150
            and scores.max() < .34):
        return approach(feet, (650 if x < 720 else 790, 525))


def _trunk_edge(frame):
    if frame.feet and 285 <= frame.feet[0] <= 1155:
        return
    left, right = _trunk_left_ring(frame), _trunk_right_ring(frame)
    if left != right:
        side = 'left' if left else 'right'
        if not frame.feet or (frame.feet[0] < 285) == left:
            return side


def _mask_chase(frame, feet):
    """躯干退场后，核对白面具的血条名称和场中唯一的红边黄心脚圈。"""
    x, y = feet
    if abs(x - 720) <= 570 or not 525 <= y <= 730:
        return
    if not frame.find('white_mask_bar', (620, 666, 846, 756), .76):
        return
    if not _tail_feet(frame, allow_lower=False):
        # 同场有第二道亮圈或全屏青光时，不能用它来确定追击方向。
        return
    # 左右两侧是摇杆和技能按钮，下方是血条，不参与首领定位。
    orange = cv2.inRange(frame.hsv[350:716, 244:1172], (0, 80, 146), (33, 255, 255))
    small = cv2.resize(orange, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
    scores = cv2.matchTemplate(small, _MASK_RING, cv2.TM_CCOEFF_NORMED)
    _, score, _, (a, b) = cv2.minMaxLoc(scores)
    if score < .72:
        return
    scores[max(0, b-30):b+31, max(0, a-78):a+79] = 0
    if scores.max() >= .68:
        return
    tx, ty = 244 + a * 2 + _MASK_RING.shape[1], 350 + b * 2 + _MASK_RING.shape[0]
    ring = frame.hsv[ty-29:ty+30, tx-80:tx+81]
    rim = cv2.inRange(ring[10:46], (0, 72, 125), (13, 255, 255))
    core = cv2.inRange(ring[15:44, 52:109], (12, 58, 174), (32, 240, 255))
    if (min(cv2.countNonZero(rim[:, 14:45]), cv2.countNonZero(rim[:, -45:-14])) < 350
            or cv2.countNonZero(core) < 900):
        return
    if abs(tx - x) < 300 and abs(ty - y) < 65:
        return 'attack'
    return approach(feet, (tx + (100 if tx < x else -100), ty))


_BACK_X = {'left': 308, 'center': 720, 'right': 1132}


def _back_target(frame):
    """以雷球熄灭提示为准，右上角的血条在换边后仍可能显示上一个目标。"""
    if frame.impact_flash or not frame.attack_button:
        return
    # 计时从两位变一位，或只剩最后一块后背时，整行提示会向右移。
    field = (488, 174, 700, 218)
    # “左侧后背”和“右侧后背”有三个字相同，字重变化时整句最高分会选反。
    # 先定位完整词组，再对照首字。右侧模板左边比另两张多留了 6 像素。
    target = None
    for side, start in (('left', 5), ('center', 5), ('right', 11)):
        key = 'statue_back_' + side
        score, (x, y) = frame.locate(key, field)
        if score < .69:
            continue
        mark = markers()[key]
        h, w = mark.shape
        x, y = x - w // 2 + start, y - h // 2
        first = mark[2:-1, start:start+26]
        area = frame.mask[y:y+h, x-2:x+28]
        if cv2.matchTemplate(area, first, cv2.TM_CCOEFF_NORMED).max() < .72:
            continue
        if target:
            return
        target = side
    return target


def _back_feet(frame):
    feet = verified_squad_feet(frame)
    if not feet and frame.feet and frame.feet[0] < 1155:
        return
    # 右侧尽头的本号脚圈被两个技能键夹住。仅核对按键外的上弧和下弧，
    # 下弧要有亮青色且与中心、下方地面分离，排除队友暗圈与雷电特效。
    strip = frame.hsv[500:565, 1170:1255]
    arc = cv2.inRange(strip, (85, 37, 115), (101, 255, 255))
    lower = strip[31:52, 28:83]
    if (cv2.countNonZero(arc[:25, 7:46]) >= 40 and 100 <= cv2.countNonZero(arc[31:52, 28:83]) <= 550
            and cv2.countNonZero(arc[23:30, 42:70]) < 35 and cv2.countNonZero(arc[53:, 28:83]) < 50
            and cv2.countNonZero(player_glow(lower)) >= 50
            and cv2.countNonZero(cv2.inRange(lower, (85, 70, 165), (100, 255, 255))) >= 45):
        if feet and (abs(feet[0] - 1224) > 70 or abs(feet[1] - 525) > 40):
            return
        return 1224, 525
    # 这个位置只剩下半圈时，普通脚圈模板也可能给出高分，不能重复采信。
    if feet and 425 <= feet[1] <= 625 and not (feet[0] >= 1155 and feet[1] < 565):
        return feet


def _back_spawn_arc(frame, spawn):
    """开场原地出招会盖住上弧。只在刚定位过的出生位复核本帧左右亮边和下弧。"""
    if not spawn or frame.feet:
        return
    x, y = spawn
    ring = player_glow(frame.hsv[y-30:y+31, x-80:x+81])
    if (cv2.countNonZero(ring[24:37, 52:109]) > 14 or cv2.countNonZero(ring[:4]) > 15
            or cv2.countNonZero(ring[-4:]) > 15 or cv2.countNonZero(ring[:24]) < 80
            or cv2.countNonZero(ring[37:]) < 180):
        return
    left = np.nonzero(ring[:, :44])[1]
    right = np.nonzero(ring[:, 117:])[1]
    if min(len(left), len(right)) >= 90:
        center = (left.mean() + right.mean() + 117) / 2
        if abs(center - 80) <= 10:
            return x + round(center) - 80, y


class StatueBattle:
    """进场先向上贴近。用本号连续零伤害判断是否需要继续调整。"""

    def __init__(self):
        self.opened = False
        self.hit = False
        self.zeros = 0
        self.moves = 0
        self.side = 1
        self.next_move = 0
        self.last_width = 0
        self.last_progress = 0
        self.corner = self.obscured = None
        self.mask_arc = None
        self.trunk_arc = None
        self.trunk_floor = None
        self.pursuit = Pursuit()
        self.trunk_bar = None
        self.trunk_changed = -10
        self.back_hint = self.back_moved = None
        self.back_room = False
        self.back_spawn = None
        self.legs = StatueLegs()

    def _confirm_back(self, frame, elapsed, previous):
        target = _back_target(frame)
        if not target:
            return
        self.back_hint = target, elapsed
        if previous and previous[0] == target and 0 < elapsed - previous[1] < 2.8:
            return target

    def _follow_back(self, frame, elapsed, previous):
        # 后背是三个不同的攻击点。即使本号仍排第一，也要复核雷球换边。
        target = self._confirm_back(frame, elapsed, previous)
        if not target or self.back_moved == target:
            return
        self.back_moved = None
        feet = _back_feet(frame)
        if not feet:
            return
        x, y = feet
        if (x < 360 and target != 'left') or (x > 1080 and target != 'right'):
            self.back_moved = target
            return approach(feet, (_BACK_X[target], y))

    def _zero_step(self, frame, elapsed, back_target):
        if self.back_hint or self.back_room:
            # 后背的攻击点不会固定在中间。提示被遮住时继续出招，不按旧方向走，也不盲走回场中。
            if not back_target:
                return
            feet = _back_feet(frame)
            if not feet and elapsed < 6.5 and back_target == 'left':
                feet = _back_spawn_arc(frame, self.back_spawn)
            if feet:
                return approach(feet, (_BACK_X[back_target], feet[1]))
            return
        feet = frame.feet
        if (feet and feet[1] > 680) or self.moves % 3 == 2:
            move = (336, 557, 636)
        else:
            if feet and abs(feet[0] - 724) > 145:
                self.side = 1 if feet[0] < 724 else -1
            move = (328 + self.side * 268, 771, 810 if self.moves % 2 == 0 else 1220)
            self.side = -self.side
        self.moves += 1
        return move

    def _mask_corner(self, frame, elapsed, side, previous, *, low_share):
        """白面具战下沿会裁掉半个圈。两次清晰定位之间，只接受同一处的淡青弧。"""
        # 特效压暗血条时只能维持观察，开始和结束两帧必须看清白面具名称。
        label = frame.locate('white_mask_bar', (620, 666, 846, 756))[0]
        if (side == 'right' or frame.impact_flash or (frame.feet and frame.feet[0] >= 285)
                or label < .64
                or cv2.countNonZero(player_glow(frame.hsv[738:, -224:])) >= 180):
            return False
        if previous:
            start, seen, px, py = previous
            if not (0 < elapsed - seen <= 4 and elapsed - start <= 7.5):
                previous = None
        area = frame.hsv[739:, :205]
        blue = cv2.inRange(area, (85, 42, 118), (99, 255, 255))
        ring = markers()['ring']
        arc = ring[:ring.shape[0] // 2]
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(blue, arc, cv2.TM_CCOEFF_NORMED))
        h, w = arc.shape
        hits = cv2.countNonZero(player_glow(area[y:y+h, x:x+w]) & arc)
        # 被击退后，紧接着的一帧可能只剩左下角的半圈。即使伤害占比还高，
        # 也可用刚看清的亮圈定位。中间隔了特效时仍须走低伤复核。
        if (previous and start == seen and elapsed - seen <= 1.6 and label >= .76
                and score >= .40 and hits >= 75 and y + h >= 43
                and abs(x - px) <= 54 and abs(y - py) <= 18):
            return True
        if score < .29 or hits < (35 if score >= .32 else 45) or y + h < 47:
            if low_share:
                self.mask_arc = previous
            return False
        strong = side == 'left' and label >= .74 and score >= .38 and hits >= 115
        if low_share and previous and abs(x - px) <= 34 and abs(y - py) <= 14:
            if strong:
                return True
            self.mask_arc = start, elapsed, px, py
        elif strong:
            self.mask_arc = elapsed, elapsed, x, y
        return False

    def _trunk_bottom_return(self, frame, elapsed, previous, active):
        """第一帧要有躯干血条进展。第二帧允许标题被遮住一部分，仍需看清两侧亮弧。"""
        if (elapsed - self.trunk_changed > 3 or frame.feet or frame.impact_flash or not frame.attack_button
                or cv2.countNonZero(player_glow(frame.hsv[580:752, :410])) >= 180
                or cv2.countNonZero(player_glow(frame.hsv[720:, -224:])) >= 180
                or frame.find('white_mask_bar', (620, 666, 846, 756), .76)):
            return False
        if previous and not 0 < elapsed - previous[1] <= 2.8:
            previous = None
        floor = player_glow(frame.hsv[752:, :410])
        size = cv2.countNonZero(floor)
        if size < 140:
            # 闪光遮挡期间保留原观测时间，不能靠连续空帧延长。
            self.trunk_arc = previous
        elif size <= 1500:
            x = _trunk_bottom_arc(floor)
            if x is not None:
                if previous and x < 285 and abs(previous[0] - x) <= 55:
                    return active or bool(frame.find('statue_trunk_bar', (570, 672, 833, 754), .61))
                if active:
                    self.trunk_arc = x, elapsed
        return False

    def _trunk_rejoin(self, frame, elapsed, feet, previous):
        stalled = elapsed - self.last_progress
        if frame.impact_flash or not frame.attack_button or stalled < 5:
            return
        if feet and feet[0] < 1290:
            if stalled >= 7.5:
                return _trunk_lower_lane(frame, feet)
            return
        if (frame.feet and frame.feet[0] < 1290) or frame.find('white_mask_bar', (620, 666, 846, 756), .76):
            return
        floor = _tail_lower_feet(frame)
        # 下沿和右墙都要两次看清同一处。已有下沿脚圈时不能跟着技能键旁的蓝光走。
        if floor and not (stalled >= 7.5 and 325 <= floor[0] <= 1090 and floor[1] >= 770):
            return
        position = floor or _trunk_skill_arc(frame)
        if not position:
            return
        x, y = position
        if any(pt and (abs(pt[0]-x) > 44 or abs(pt[1]-y) > 16) for pt in (feet, frame.feet)):
            return
        if (previous and 0 < elapsed - previous[0] <= 3 and abs(previous[1] - x) <= 44
                and abs(previous[2] - y) <= 16 and stalled >= 7.5):
            return approach(position, (x, 552) if floor else (750, 525))
        self.trunk_floor = elapsed, x, y

    def _trunk_progress(self, frame, elapsed):
        # 白面具和魔像躯干共用顶部任务栏。只在躯干自身的血条仍有变化时追加回场判断。
        label = frame.find('statue_trunk_bar', (570, 672, 833, 754), .72)
        if not label:
            return False
        y = label[1]
        bar = frame.bgr[y+24:y+32, 284:755]
        if np.count_nonzero(bar.max(axis=2) > 151) < bar.shape[0] * bar.shape[1] * .65:
            return False
        color = cv2.mean(bar)[:3]
        if self.trunk_bar:
            last, previous = self.trunk_bar
            if 0 < elapsed - last <= 8 and max(abs(a - b) for a, b in zip(color, previous)) > 3:
                self.trunk_changed = elapsed
        self.trunk_bar = elapsed, color
        return elapsed - self.trunk_changed <= 3

    def step(self, frame, elapsed, damage, *, low_share=False):
        """返回摇杆终点和持续毫秒数，'wait' 表示暂停出招，None 表示正常出招。"""
        previous, obscured = self.corner, self.obscured
        self.corner = self.obscured = None
        mask_arc, self.mask_arc = self.mask_arc, None
        trunk_arc, self.trunk_arc = self.trunk_arc, None
        floor, self.trunk_floor = self.trunk_floor, None
        back, self.back_hint = self.back_hint, None
        if frame.has('statue_exhausted', .80) and final_stage(frame):
            # 魔像暂时无法战斗，切换白面具前不追旧箭头、不沿用上个目标的血条变化。
            self.pursuit = Pursuit()
            self.trunk_bar = None
            self.trunk_changed = -10
            self.back_moved = None
            self.back_room = False
            self.back_spawn = None
            self.legs = StatueLegs()
            self.last_progress = elapsed
            self.zeros = 0
            return 'wait'
        if damage is None:
            self.zeros = 0
            self.back_spawn = None
        elif damage[1] > 0:
            # 低占比时条长常在相邻两个像素间跳动。保留基准，让连续两次各涨一格仍计作进展。
            if not self.hit:
                back = None
            if not self.hit or damage[1] >= self.last_width + (2 if low_share else 1):
                self.last_progress = elapsed
                self.last_width = damage[1]
            else:
                self.last_width = min(self.last_width, damage[1])
            self.hit = True
            self.zeros = 0
        elif not self.hit:
            self.zeros += 1
        attacking_trunk = self._trunk_progress(frame, elapsed) if self.hit else False
        # 首伤前还没有后背血条。摇杆冷却期间也读雷球倒计时，不能看见左侧目标却按通用逻辑向右试探。
        back_target = None
        if self.zeros and self.opened and elapsed < 3.5 and final_stage(frame):
            feet = _back_feet(frame)
            if feet and 380 <= feet[0] <= 445 and 505 <= feet[1] <= 545:
                self.back_spawn = feet
        if self.zeros >= 2 and final_stage(frame):
            back_target = self._confirm_back(frame, elapsed, back)
            if back_target:
                self.back_room = True
        if elapsed < self.next_move:
            self.pursuit.observe(frame, elapsed)
            return
        if not self.hit and not self.opened and elapsed < 3.6:
            if elapsed < 1.14:
                return 'wait'
            self.opened = True
            move = (336, 557, 685)
        else:
            move = self.pursuit.follow(frame, elapsed)
            if self.pursuit.side:
                return
            if not move and self.hit and damage and damage[1] and final_stage(frame):
                if frame.find('statue_back_bar', (600, 669, 836, 754), .70):
                    move = self._follow_back(frame, elapsed, back)
                    if move:
                        self.next_move = elapsed + 3.85
                        self.last_progress = elapsed
                    return move
                edge = _trunk_edge(frame) if low_share and attacking_trunk else None
                side = _corner(frame)
                if damage[1] >= 180:
                    leg = self.legs.step(frame, elapsed, side)
                    if leg == 'attack':
                        return
                    if leg:
                        self.next_move = elapsed + 3.85
                        self.last_progress = elapsed
                        return leg
                if edge and side and edge != side:
                    return
                side = side or edge
                if (not side and previous and previous[0] == 'left' and 0 < elapsed - previous[1] <= 3
                        and elapsed - self.last_progress >= 5 and _dim_left_ring(frame)):
                    side = 'left'
                # 中间有清晰的本号脚圈时，技能键旁的蓝光不能当作另一个墙角的本号。
                feet = verified_squad_feet(frame) if low_share else None
                if side and feet and (feet[0] >= 285 if side == 'left' else feet[0] <= 1155):
                    return
                if low_share and attacking_trunk and not side:
                    move = self._trunk_rejoin(frame, elapsed, feet, floor)
                    if move:
                        self.next_move = elapsed + 3.85
                        self.last_progress = elapsed
                        return move
                if (low_share and not feet and not edge and side != 'right'
                        and elapsed - self.last_progress >= 3 and (attacking_trunk or trunk_arc)
                        and self._trunk_bottom_return(frame, elapsed, trunk_arc, attacking_trunk)):
                    side = edge = 'left'
                same_arc = (not attacking_trunk and elapsed - self.last_progress >= 5
                            and (side == 'left' or mask_arc) and (not feet or feet[0] < 285)
                            and self._mask_corner(frame, elapsed, side, mask_arc, low_share=low_share))
                if same_arc:
                    side = 'left'
                if feet and not attacking_trunk and elapsed - self.last_progress >= 5:
                    move = _mask_chase(frame, feet)
                    if move == 'attack':
                        return
                if move:
                    self.last_progress = elapsed
                elif side:
                    self.corner = side, elapsed
                    # 普攻键会隔帧遮住脚圈。仍须在当前帧看见同侧脚圈，才允许摇杆回场。
                    same = previous and previous[0] == side and 0 < elapsed - previous[1] <= 5
                    repeated = obscured and obscured[0] == side and elapsed - obscured[1] <= 2.8
                    verified = edge == side and elapsed - self.last_progress >= 3
                    if verified or same_arc or ((same or repeated) and elapsed - self.last_progress >= 5):
                        self.last_progress = elapsed
                        move = (566, 665, 1290) if side == 'left' else (114, 649, 1570)
                elif previous and elapsed - previous[1] <= 1.6:
                    feet = frame.feet
                    if not feet or (feet[0] < 285 if previous[0] == 'left' else feet[0] > 1155):
                        self.obscured = previous
            if not move and self.zeros >= 3 and elapsed > 3.3:
                move = self._zero_step(frame, elapsed, back_target)
        if move:
            self.zeros = 0
            self.back_spawn = None
            self.next_move = elapsed + 3.85
        return move
