"""轮墓边狱。仅识别阶段、小地图位置、机会用尽和通关，不在这里操作模拟器。"""
import cv2
import numpy as np

from ..vision import markers

CELLS = tuple((x, y) for x in range(1, 4) for y in range(3))
CAMP = (3, 1)
BOSS_ROOM = (4, 1)


def stage(frame):
    if not frame.find('map', (945, 100, 1070, 162), .65) or not frame.has('revive', .63):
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
    if best >= 125 and best > 1.2 * scores[-2][0]:
        return position


def targets(frame, phase):
    if phase not in (2, 3):
        return []
    name = 'limbo_ghost' if phase == 2 else 'limbo_zetsu'
    result = []
    for cell in CELLS:
        x, y = center(cell)
        if frame.find(name, (x - 25, y - 25, x + 25, y + 25), .58):
            result.append(cell)
    return result


def cannot_leave_camp(frame):
    # 复活数为 10 时右侧也有一个 0，位置比单独的 0 右移 4 像素。
    return (frame.has('limbo_blocked', .89)
            or frame.find('limbo_empty', (794, 126, 815, 149), .93) is not None)


def victory(frame):
    return frame.has('back') and frame.has('clear_time') and frame.has('limbo_result', .83)


def lower_room_feet(frame, member):
    """复活后蓝圈可能消失。仅在一阶段下方房间用本号名字估计脚下位置。"""
    if member is None:
        return None
    area = cv2.cvtColor(frame.bgr[198:505, 60:1370], cv2.COLOR_BGR2GRAY)
    match = cv2.matchTemplate(area, member.map_name, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(match)
    if score < .69:
        return None
    # 遮挡、重名或同一画面有两处相近候选时，不代入队友位置。
    match[max(0, y-23):y+23, max(0, x-100):x+100] = 0
    if match.max() > score - .10:
        return None
    return x + 60 + member.map_name.shape[1] // 2 - 33, y + 198 + 241


# 入口箭头的亮度会随背景和光效变化。模板只保留红蓝差值的低分辨率轮廓。
_GATE_WINDOWS = {
    'up': (0, 330, 1440, 570), 'down': (0, 638, 1440, 810),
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
