"""轮墓边狱。仅识别阶段、小地图位置、机会用尽和通关，不在这里操作模拟器。"""
import cv2
import numpy as np

from ..pursuit import player_glow
from ..six_player import active_hud
from ..vision import Frame, markers

CELLS = tuple((x, y) for x in range(1, 4) for y in range(3))
CAMP = (3, 1)
BOSS_ROOM = (4, 1)


def watching_offline(frame):
    """阵亡后有时先切到离线队友，血条会回满。核对暗头像中并排的两个红字。"""
    hsv = frame.hsv
    if hsv[27:38, 55:81, 2].max() > 75 or hsv[65:74, 59:78, 2].max() > 75:
        return False
    patch = hsv[35:68, 46:92]
    red = cv2.inRange(patch, (0, 90, 113), (9, 255, 255))
    red |= cv2.inRange(patch, (171, 90, 113), (179, 255, 255))
    glyphs = sorted((x, y, w, h) for x, y, w, h, n in cv2.connectedComponentsWithStats(red)[2][1:]
                    if 12 <= w <= 20 and 15 <= h <= 22 and 115 <= n <= 255 and n < .87 * w * h)
    if len(glyphs) != 2:
        return False
    (x, y, w, h), (xx, yy, _, hh) = glyphs
    return (1 <= x <= 9 and 20 <= xx <= 29 and 1 <= xx - x - w <= 7
            and abs(y - yy) < 4 and abs(h - hh) < 4 and active_hud(frame))


class LimboFrame(Frame):
    selected_page = 'limbo'
    question_label = 'limbo_question'
    mission_label = 'limbo_mission'
    lobby_label = 'limbo_title'
    selected_label = 'limbo_selected'
    story_label = 'limbo_story'

    @property
    def stage(self):
        return stage(self)

    def tile(self, phase):
        return current_tile(self, phase)

    @property
    def victory(self):
        return victory(self)


def stage(frame):
    # 轮墓的复活次数比通用位置低 6 像素，正好压在默认搜索框底部。再留 4 像素给缩放偏移。
    if not frame.find('map', (945, 100, 1070, 162), .65) or not frame.find('revive', (639, 112, 781, 155), .63):
        return None
    labels = ('limbo_one', 'limbo_two', 'limbo_three')
    hits = sorted((frame.locate(name)[0], i) for i, name in enumerate(labels, 1))
    score, index = hits[-1]
    if score > .68 and score - hits[-2][0] > .11:
        return index


def center(tile):
    x, y = tile
    return round(894 + 60.6 * x), round(260.5 + 60.6 * (y - 1))


def current_tile(frame, phase):
    """第一阶段有两格。二、三阶段的出生点和最右侧首领房不同。"""
    if phase == 1:
        cells = [((0, 0), (1012, 195)), ((0, 1), (1012, 256))]
    elif phase in (2, 3):
        extra = (0, 1) if phase == 2 else BOSS_ROOM
        cells = [(tile, center(tile)) for tile in (*CELLS, extra)]
    else:
        return None
    gold = cv2.inRange(frame.hsv[152:365, 850:1190], (21, 65, 166), (39, 255, 255))
    scores = []
    for pos, (x, y) in cells:
        x -= 850
        y -= 152
        cell = gold[y-29:y+29, x-29:x+29]
        border = cv2.countNonZero(cell) - cv2.countNonZero(cell[9:-9, 9:-9])
        scores.append((border, pos))
    scores.sort()
    best, position = scores[-1]
    # 寻找首只轮墓时，队友标点会短暂出现第二个完整金框。此时不把标点记成已走过的格子。
    if phase == 2 and scores[-2][0] >= 400:
        return None
    if best >= 125 and best > 1.2 * scores[-2][0]:
        return position


def gathered_teammates(frame, tile):
    """六个固定队号位中至少四个同时有金边和浅色数字。队号只供选路。"""
    x, y = center(tile)
    cell = frame.hsv[y-17:y+18, x-25:x+26]
    gold = cv2.inRange(cell, (14, 96, 110), (39, 255, 255))
    if cv2.countNonZero(gold) < 4 * 65:
        return False
    white = cv2.inRange(cell, (0, 0, 155), (179, 100, 255))
    count = 0
    for row in (0, 17):
        for col in (0, 17, 34):
            badge = gold[row:row+17, col:col+17]
            rim = cv2.countNonZero(badge) - cv2.countNonZero(badge[4:-4, 4:-4])
            digits = cv2.countNonZero(white[row+3:row+14, col+3:col+14])
            if rim >= 65 and 5 <= digits <= 48:
                count += 1
    return count >= 4


def _ghost_behind_badges(frame, x, y):
    """队号盖住头像时，按本帧露出的灰白头发复核，不沿用已消失的目标。"""
    cell = np.s_[y-21:y+21, x-21:x+21]
    hsv = frame.hsv[cell]
    # 避开当前房间外圈的金色高亮，只看格内队标。
    badges = cv2.inRange(hsv[4:-3], (15, 105, 110), (39, 255, 255))
    if cv2.countNonZero(badges) < 100:
        return False
    # 队号数字偏白，轮墓头发偏蓝灰。先去掉零碎笔画，再确认剩余轮廓与图标重合。
    bgr = frame.bgr[cell]
    hair = cv2.inRange(hsv, (0, 0, 125), (179, 60, 222))
    hair[cv2.subtract(bgr[:, :, 2], bgr[:, :, 0]) > 1] = 0
    hair = cv2.morphologyEx(hair, cv2.MORPH_OPEN, None)
    count = cv2.countNonZero(hair)
    if count < 90 or cv2.countNonZero(hair[5:32]) < 70:
        return False
    # 缩放后格心会偏移几像素。只计算可见部分落在头像内的比例。
    shape = np.pad(markers()['limbo_ghost'], 3)
    overlap = cv2.matchTemplate(shape, np.uint8(hair != 0), cv2.TM_CCORR)
    return overlap.max() >= .70 * count


def targets(frame, phase):
    if phase not in (2, 3):
        return []
    name = 'limbo_ghost' if phase == 2 else 'limbo_zetsu'
    result = []
    for cell in CELLS:
        x, y = center(cell)
        if (frame.find(name, (x - 25, y - 25, x + 25, y + 25), .58)
                or phase == 2 and _ghost_behind_badges(frame, x, y)):
            result.append(cell)
    return result


def cannot_leave_camp(frame):
    # 复活数为 10 时右侧也有一个 0，位置比单独的 0 右移 4 像素。
    return (frame.has('limbo_blocked', .89)
            or frame.find('limbo_empty', (794, 126, 815, 149), .93) is not None)


def victory(frame):
    return frame.has('back') and frame.has('clear_time') and frame.has('limbo_result', .83)


def respawn_feet(frame, member):
    """复活后蓝圈可能消失。在一阶段下方房间或三阶段营地，用本号名字估计脚下位置。"""
    return member.six_feet(frame, 241) if member else None


# 入口箭头的亮度会随背景和光效变化。模板只保留红蓝差值的低分辨率轮廓。
_GATE_WINDOWS = {
    # 下方只看场地，右下角的「统计」图标也有近似的黄色尖角。
    'up': (0, 330, 1440, 570), 'down': (0, 638, 1274, 810),
    'left': (0, 302, 598, 660), 'right': (850, 302, 1440, 660),
}
_GATE_SIZE = {'left': (101, 100), 'right': (87, 141), 'up': (144, 93), 'down': (127, 94)}


def portal(frame, way):
    """返回相似度和箭头中心。人物脚底通常落在水平箭头下方约 60 像素。"""
    x, y, right, bottom = _GATE_WINDOWS[way]
    area = frame.bgr[y:bottom, x:right]
    light = cv2.subtract(area[:, :, 2], area[:, :, 0])
    full = cv2.resize(markers()['limbo_gate_' + way] * 8, _GATE_SIZE[way])
    candidates = []
    for scale in (1, .8):
        label = cv2.resize(full, None, fx=scale, fy=scale)
        scores = cv2.matchTemplate(light, label, cv2.TM_CCOEFF_NORMED)
        _, score, _, (dx, dy) = cv2.minMaxLoc(scores)
        candidates.append((round(score, 2), x + dx + label.shape[1] // 2, y + dy + label.shape[0] // 2))
    return max(candidates)


def covered_return_gate(frame, feet):
    """一阶段下房的上门被聊天栏遮住时，只在本号名牌左下方找露出的金色箭尾。"""
    if not feet:
        return
    x, y = feet
    if not (450 <= x <= 550 and 480 <= y <= 520):
        return
    area = frame.bgr[510:581, x-174:x-57]
    light = cv2.subtract(area[:, :, 2], area[:, :, 0])
    tail = cv2.resize(markers()['limbo_gate_up'] * 8, _GATE_SIZE['up'])[46:, 38:105]
    _, score, _, (dx, dy) = cv2.minMaxLoc(cv2.matchTemplate(light, tail, cv2.TM_CCOEFF_NORMED))
    if score >= .80:
        h, w = tail.shape
        patch = frame.hsv[510+dy:510+dy+h, x-174+dx:x-174+dx+w]
        amber = cv2.inRange(patch, (10, 60, 111), (32, 255, 255))
        if np.count_nonzero(amber[tail > 95]) >= 480:
            return x - 174 + dx + w // 2


def covered_camp_gate(frame):
    """队友挡住营地右门尖端时，复核原尺寸箭头的左侧和金色亮边。"""
    area = frame.bgr[368:553, 1180:1332]
    light = cv2.subtract(area[:, :, 2], area[:, :, 0])
    gate = cv2.resize(markers()['limbo_gate_right'] * 8, _GATE_SIZE['right'])
    part = gate[:, :60]
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(light, part, cv2.TM_CCOEFF_NORMED))
    gx, gy = 1180 + x + gate.shape[1]//2, 368 + y + gate.shape[0]//2
    if score < .87 or not (1230 <= gx <= 1270 and 450 <= gy <= 476):
        return
    h, w = part.shape
    amber = cv2.inRange(frame.hsv[368+y:368+y+h, 1180+x:1180+x+w], (10, 75, 136), (29, 255, 255))
    if np.count_nonzero(amber[part > 120]) >= .7 * np.count_nonzero(part > 120):
        return gx, gy


def left_exit_arc(frame):
    """清房后贴左门时，本号可能只露出青圈右弧。仅在没有完整脚圈的寻门重试中调用。"""
    blue = cv2.inRange(frame.hsv[551:, :195], (86, 62, 169), (105, 255, 255))
    feet = None
    for x, y, w, h, n in cv2.connectedComponentsWithStats(blue)[2][1:]:
        if not (54 <= w < 68 and 34 <= h <= 62 and 800 <= n < .6 * w * h):
            continue
        arc = blue[y:y+h, x:x+w]
        if (cv2.countNonZero(arc[:, w//2:]) < n * .60
                or cv2.countNonZero(arc[h//4:3*h//4, :w//3]) > 55):
            continue
        if feet:
            return None
        feet = int(x + w // 2), int(551 + y + h // 2)
    return feet


def madara_marker(frame):
    """首房斑的脚圈常被技能键盖住。用头顶红色标记里的两只亮眼复核位置。"""
    yellow = cv2.inRange(frame.hsv[98:432], (12, 95, 206), (37, 255, 255))
    eyes = [(int(x + w//2), int(y + h//2 + 98))
            for x, y, w, h, size in cv2.connectedComponentsWithStats(yellow)[2][1:]
            if 8 <= w <= 15 and 7 <= h <= 15 and 48 <= size <= 136]
    found = None
    for x, y in eyes:
        for right, row in eyes:
            if not (15 <= right - x <= 21 and abs(y - row) <= 3):
                continue
            cx, cy = (x + right)//2, (y + row)//2
            if not 23 <= cx <= 1417:
                continue
            red = cv2.inRange(frame.hsv[cy-21:cy+19, cx-23:cx+23], (0, 99, 99), (11, 255, 255))
            if not 425 < cv2.countNonZero(red) < 1000 or cv2.countNonZero(red[19:36, 11:34]) < 160:
                continue
            if found:
                return
            # 标记会随动作上下浮动，只估算脚下所在的一排，不追到屏幕下沿。
            found = cx, min(710, cy + 335)
    return found


def player_ring(frame):
    """优先找脚下较大的亮蓝色圈。技能区只在贴最右边时保留一条窄边。"""
    blue = cv2.inRange(frame.hsv[410:], (86, 60, 163), (114, 255, 255))
    if frame.attack_button:
        rows = np.nonzero(blue[:, 1362:1410])[0]
        if rows.size > 147 and rows.max() - rows.min() < 122:
            return 1391, 410 + int((rows.max() + rows.min()) // 2)
        blue[:175, 1195:] = 0
        blue[135:, 970:] = 0
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (43, 19))
    blue = cv2.morphologyEx(blue, cv2.MORPH_CLOSE, kernel)
    rings = []
    for x, y, w, h, area in cv2.connectedComponentsWithStats(blue)[2][1:]:
        if 68 <= w <= 284 and 15 <= h <= 125 and area >= 540:
            rings.append((area, (int(x + w // 2), int(410 + y + h // 2))))
    return max(rings)[1] if rings else frame.feet


def edge_hits(frame, feet):
    """贴墙处仍有成串的黄字暴击时，首领也可能就在墙边。只用于阻止无目标回场。"""
    x, y = feet
    if y < 410:
        return False
    left = 0 if x < 115 else 1192
    area = frame.hsv[max(156, y-378):min(572, y-95), left:left+248]
    yellow = cv2.inRange(area, (17, 116, 184), (32, 255, 255))
    if cv2.countNonZero(yellow) < 1720:
        return False
    # 金色技能图标、聊天文字和整片火光不能当作带黑边的伤害数字。
    digits = sum(1 for _, _, w, h, n in cv2.connectedComponentsWithStats(yellow)[2][1:]
                 if 22 <= w <= 76 and 23 <= h <= 68 and 320 <= n <= 1530 and n < .72 * w * h)
    if digits < 3:
        return False
    dark = cv2.inRange(area, (0, 0, 0), (179, 255, 55))
    border = cv2.dilate(yellow, np.ones((7, 7), np.uint8))
    return cv2.countNonZero(cv2.bitwise_and(border, dark)) >= 690


def crossing_lower_exit(frame, *, moving_right):
    """一阶段首领房靠近下门时，血条会挡住脚圈中部。只认向场中移动的本号亮圈。"""
    if frame.impact_flash or not frame.feet:
        return False
    x, y = frame.feet
    distance = 720 - x if moving_right else x - 720
    if not (80 <= distance <= 460 and 735 <= y <= 765):
        return False
    glow = player_glow(frame.hsv[y-35:y+36, x-76:x+77])
    if cv2.countNonZero(glow[26:45]) > 50:
        return False
    # 排除队友暗圈、血条下方单独的蓝光和竖直贯穿的技能光柱。
    for arc in (glow[:25], glow[-25:]):
        left, _, width, height = cv2.boundingRect(arc)
        if not (left < 76 < left + width and width >= 48 and height <= 20
                and cv2.countNonZero(arc) >= 150):
            return False
    return True


def ghost_corner(frame, feet):
    """贴底时亮圈只剩一段弧，右侧只看技能键外面的窄条。"""
    if feet[0] < 110 and 690 <= feet[1] <= 748:
        # 左侧岩壁会盖住脚圈左端。起身时上弧被挡，仍可核实下弧和下方的暗带。
        if frame.feet and frame.feet[0] >= 115:
            return
        wall = frame.hsv[592:684, :20, 2]
        glow = player_glow(frame.hsv[727:777, :155])
        arc = glow[:26]
        x, _, width, height = cv2.boundingRect(arc)
        if (np.count_nonzero(wall <= 66) >= 1660 and x < 36 and 65 <= width <= 145
                and 7 <= height <= 22 and 280 <= cv2.countNonZero(arc) <= 980
                and cv2.countNonZero(glow[26:]) < 60):
            return 'left-wall'
        return
    if feet[1] < 762 or 115 <= feet[0] <= 1330:
        return
    left = feet[0] < 115
    strip = frame.hsv[750:, :148] if left else frame.hsv[750:, 1362:]
    glow = player_glow(strip)
    _, _, width, height = cv2.boundingRect(glow)
    if (110 <= cv2.countNonZero(glow) < glow.size * .45 and width >= 12 and 12 <= height <= 52):
        return 'left' if left else 'right'


def ghost_edge(frame):
    """第二阶段只认贴墙的亮青脚圈，右侧排除技能按钮覆盖的部分。"""
    feet = player_ring(frame)
    if not feet:
        return
    x, y = feet
    if 115 <= x <= 1330 or not 460 <= y <= 723:
        return
    left = x < 115
    start = max(0, x - 78) if left else 1362
    glow = player_glow(frame.hsv[y-44:y+45, start:x+79])
    if (300 if left else 150) <= cv2.countNonZero(glow) < glow.size * .55:
        return left, y
