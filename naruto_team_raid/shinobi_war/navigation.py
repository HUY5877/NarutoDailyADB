"""忍界大战的小队选关。与金角战斗本身的走位分开。"""
import cv2

from ..gameplay import map_phase
from ..squad import plate, plate_score
from ..vision import ORIGINS, markers
from .battle import brothers, transformed

BEAST_CENTER = (735, 152)

SWORDS = (
    ('再不斩', 'war_zabuza', 747), ('林檎', 'war_ameyuri', 818),
    ('西瓜山', 'war_fuguki', 878), ('鬼灯', 'war_mangetsu', 939),
)


def challenge_delay(frame):
    """只读取中间的再战提示。右上角的秽土转生秒数不限制继续选关。"""
    # 短于普通选关间隔的提示无需延长等待。游戏居中排字，两位数时后缀右移 6 像素。
    score, (x, _) = frame.locate('war_delay', (608, 380, 882, 426))
    if score < .80:
        return 0
    if x >= 746:
        if frame.has('war_delay_15', .80):
            return 15
        return 10 if frame.has('war_delay_10', .80) else 0
    for seconds in (9, 8):
        if frame.has(f'war_delay_{seconds}', .82):
            return seconds
    return 0


def _attempts_exhausted(frame):
    """尾兽化金角地图顶部的团队剩余挑战次数。只在完整读到 0/10 时停选。"""
    counter = frame.mask[79:103, 803:856]
    # 缩小后 0 和斜线可能相连。查找两个 0 内部狭长的空洞，避免把 6、8、9 当成 0。
    regions = cv2.connectedComponentsWithStats(1 - counter, connectivity=4)[2][1:]
    holes = sorted((x + w // 2, y + h // 2) for x, y, w, h, size in regions.tolist()
                   if 3 <= w <= 6 and 7 <= h <= 11 and size >= 21)
    if len(holes) != 2:
        return False
    (x, y), (other_x, other_y) = holes
    # 10/10 多一个前导 1，居中排版也使两个 0 一起右移。
    if not (11 <= x <= 15 and 10 <= y <= 14 and 26 <= other_x - x <= 30 and abs(y - other_y) <= 1):
        return False
    if cv2.countNonZero(counter[y-6:y+6, :x-6]) > 4:
        return False
    # 两个 0 中间还要看清斜线的右上、左下两端和分母 1 的竖笔。
    one = counter[y-6:y+6, x+15:x+21]
    return (cv2.countNonZero(counter[y-7:y-2, x+10:x+15]) >= 5
            and cv2.countNonZero(counter[y+2:y+7, x+5:x+10]) >= 5
            and int(one.sum(axis=0).max()) >= 10)


def _covered_fuguki(frame):
    """队员称号常挡住西瓜山名牌中部。用再不斩校对位置，仍需本牌文字和两侧金边。"""
    anchor = plate(frame, 'war_zabuza', .70)
    if not anchor:
        return
    score, (x, y) = plate_score(frame, 'war_fuguki')
    # 两块名牌等宽，同一张地图上中心相距 237 像素，高差 8 像素。
    if (score < .30 or abs(anchor[0] - x - 237) > 2 or abs(anchor[1] - y - 8) > 2
            or not 145 <= x <= 1305 or abs(y - 221) > 5):
        return
    label = markers()['war_fuguki']
    h, w = label.shape
    top, left = y - h//2, x - w//2
    box = frame.mask[top:top+h, left:left+w]
    head = cv2.matchTemplate(box[:43], label[:43], cv2.TM_CCOEFF_NORMED)[0, 0]
    if head < .78:
        tail = cv2.matchTemplate(box[-54:-8], label[-54:-8], cv2.TM_CCOEFF_NORMED)[0, 0]
        if head < .55 or tail < .68:
            return
    edges = cv2.inRange(frame.hsv[top:top+h, x-29:x+30], (11, 82, 70), (36, 255, 245))
    columns = (edges > 0).sum(axis=0)
    sides = columns[:12].max(), columns[-12:].max()
    if min(sides) >= 50 and max(sides) >= 85:
        return x, y


def _covered_zabuza(frame):
    """玩家称号挡住「桃地再不斩」首尾时，用两块邻牌校对中间的「地」「再」。"""
    score, (ax, ay) = plate_score(frame, 'war_ameyuri')
    x = ax - 233
    if score < .25 or abs(ay - 225) > 3 or not 145 <= x <= 1135:
        return
    for key, dx, y in (('war_mangetsu', 467, 198), ('war_fuguki', -237, 221)):
        anchor = plate(frame, key, .45)
        if anchor and abs(anchor[0] - x - dx) <= 2 and abs(anchor[1] - y) <= 3:
            break
    else:
        return
    label = markers()['war_zabuza']
    h, w = label.shape
    left, top = x - w//2, ORIGINS['war_zabuza'][1]

    def letter(start):
        box = frame.mask[top+start-3:top+start+35, left-3:left+w+3]
        return cv2.matchTemplate(box, label[start:start+32], cv2.TM_CCOEFF_NORMED)

    # 「地」常被称号压住上半边。「再」要清晰，两个字的位移必须一致。
    _, quality, _, (u, v) = cv2.minMaxLoc(cv2.min(2 * letter(32), letter(64)))
    if quality < .72:
        return
    x, top = x + u - 3, top + v - 3
    gold = cv2.inRange(frame.hsv[top:top+h, x-30:x+31], (11, 82, 70), (36, 255, 245))
    columns = (gold > 0).sum(axis=0)
    sides = columns[:11].max(), columns[-11:].max()
    if min(sides) >= 50 and max(sides) >= 75:
        return x, top + h//2


def _paired_challenge_length(frame, squad):
    """两支友队在挑战同一目标时，返回目标名字的字数。"""
    rows = cv2.inRange(frame.hsv[52:218, 140:322], (12, 112, 111), (36, 255, 255))
    seen = {}
    for i in range(4):
        if i + 1 == squad:
            continue
        line = rows[44*i:44*i + 34]
        # 「挑战」加三或四个字。残缺行、右侧混入地图文字时不判满。
        ink = [cv2.countNonZero(line[:, x:x+25]) for x in range(12, 162, 25)]
        if min(ink[:5]) < 165 or cv2.countNonZero(line[:, 163:171]) >= 63:
            continue
        if 106 <= ink[5] < 165:
            continue
        length = 3 if ink[5] < 106 else 4
        end = 137 if length == 3 else 162
        # 只比对目标名字，排除每行都有的「挑战」，允许上下左右少许偏移。
        for other in seen.setdefault(length, []):
            if cv2.matchTemplate(line[:, 55:end+5], other, cv2.TM_CCOEFF_NORMED).max() >= .81:
                return length
        seen[length].append(line[3:31, 61:end])


def _swordsmen(frame, squad, attempt):
    # 顶部尚未变暗的头像是可以选择的忍者。不同队伍从不同目标开始找。
    alive = [frame.hsv[5:56, x - 18:x + 18, 2].mean() > 104 for _, _, x in SWORDS]
    full = None
    # 「再不斩白」与「鬼灯满月」都是四字。只在存活头像能消除歧义时判断满员。
    last_zabuza = alive[0] and not any(alive[1:])
    if last_zabuza:
        if _paired_challenge_length(frame, squad) == 4:
            return None
    elif not any(alive[:2]) and any(alive[2:]):
        full = {3: 2, 4: 3}.get(_paired_challenge_length(frame, squad))
        if full is not None:
            alive[full] = False
    if not any(alive):
        return None
    for offset in range(4):
        i = (squad + 1 + attempt + offset) % 4
        if alive[i]:
            name, key, _ = SWORDS[i]
            point = plate(frame, key, .65 if name == '鬼灯' else .57)
            if point:
                if name == '鬼灯':
                    # 名牌下端容易被称号挡住，仅识别上方两个字。
                    point = point[0], point[1] + 47
                return name, point
    if last_zabuza:
        point = _covered_zabuza(frame)
        if point:
            return '再不斩', point
    if alive[2]:
        point = _covered_fuguki(frame)
        if point:
            return '西瓜山', point
        if full == 3 and plate(frame, 'war_mangetsu', .65):
            return '找西瓜山', (44, 826, 1150)
    if alive[-1] and not alive[1] and attempt % 3 != 2:
        return '找鬼灯', (610, 826, 1130)
    return '找忍刀七人众', (600 if attempt % 2 == 0 else 44, 826, 1150)


def _busy(frame, key):
    # 左侧四支队伍中任意一行显示「挑战金角」或「挑战银角」。
    area = cv2.inRange(frame.hsv[41:219, 196:266], (12, 112, 111), (36, 255, 255))
    label = markers()[key]
    return cv2.matchTemplate(area, label, cv2.TM_CCOEFF_NORMED).max() > .81


def _brother_plate(frame, key):
    score, point = plate_score(frame, key)
    if score >= .80:
        return score, point
    # 从阿斯玛回来时仅露出左边 30 像素，玩家称号又常挡住下半截。只找第一个字。
    marker = markers()[key]
    label = marker[:48, :26]
    area = frame.mask[169:266, 1350:]
    _, edge, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, label, cv2.TM_CCOEFF_NORMED))
    if edge >= .88:
        # 仍点名牌中部，避开右侧攻略按钮。
        return edge, (min(1428, 1350 + x + 18), 169 + y + marker.shape[0] // 2)
    return score, point


def _covered_asuma(frame):
    """称号能挡住竖牌首尾。分别比对中间的「阿」「斯」，还要看清两条长金边。"""
    label = markers()['war_asuma']
    top = ORIGINS['war_asuma'][1]

    # 两个字必须在同一块牌上，不能拼接不同位置的各自最高分。
    def letter(start, stop):
        area = frame.mask[top+start-12:top+stop+12, 88:1392]
        return cv2.matchTemplate(area, label[start:stop], cv2.TM_CCOEFF_NORMED)

    scores = cv2.min(letter(65, 98), letter(98, 130))
    _, score, _, (dx, dy) = cv2.minMaxLoc(scores)
    if score < .28:
        return None
    x, y = 88 + dx + label.shape[1] // 2, top - 12 + dy
    edges = cv2.inRange(frame.hsv[y:y+len(label), x-30:x+31], (11, 82, 70), (36, 255, 245))
    columns = (edges > 0).sum(axis=0)
    left, right = columns[:11].max(), columns[-11:].max()
    if min(left, right) >= 60 and max(left, right) >= 100:
        return score, (x, y + len(label) // 2)


def _brothers(frame, status, squad, attempt, support):
    gold, silver, seal = status
    if seal is None or not (gold or silver):
        return None
    asuma = plate(frame, 'war_asuma', .60)
    seek_support = seal > 60 and gold and silver and support < 2
    if seek_support:
        if asuma:
            return '阿斯玛', asuma
        covered = _covered_asuma(frame)
        if covered and covered[0] >= .75:
            return '阿斯玛', covered[1]
        anchor = plate(frame, 'war_gold', .63)
        if anchor and anchor[0] > 947:
            return '阿斯玛', (anchor[0] - 754, 244)
        if attempt % 3 < 2:
            # 严重遮挡只用来决定挪动方向。没有参照时每轮换边，避免在左墙反复向左找。
            right = covered[1][0] >= 680 if covered else attempt // 3 % 2 == 1
            return '找阿斯玛', (607 if right else 42, 826, 885)

    # 可以同时支援同一个首领。优先选没人打的，再看当前视野里能否支援另一队。
    busy = [_busy(frame, key) for key in ('war_busy_gold', 'war_busy_silver')]
    alive = [i for i, active in enumerate((gold, silver)) if active]
    plates = [_brother_plate(frame, key) for key in ('war_gold', 'war_silver')]
    names = ('金角', '银角')
    preferred = 0 if (squad + attempt) % 2 else 1
    for i in sorted(alive, key=lambda index: (busy[index], index != preferred)):
        # 金角和银角的下半部相似。同一张牌保留分数更高的一个。
        score, point = plates[i]
        other_score, other = plates[1 - i]
        if score >= .60 and (abs(point[0] - other[0]) >= 36 or score >= other_score):
            return names[i], point
        if other_score > .65:
            # 队友站在牌子上时，借另一张牌的固定间距，缩小范围再认一次。
            x = other[0] + (361 if i else -361)
            if 152 < x < 1292:
                key = ('war_gold', 'war_silver')[i]
                point = frame.find(key, (x - 32, 169, x + 33, 342), .50)
                if point:
                    return names[i], point

    if len(alive) == 1:
        i = alive[0]
        score, other = plates[1 - i]
        x = other[0] + (361 if i else -361)
        if score >= .62 and 152 < x < 1292:
            return names[i], (x, 255)
    if asuma:
        if gold and asuma[0] + 754 < 1260:
            return '金角', (asuma[0] + 754, 245)
        return '找金银角', (607, 826, 1210)
    sea = cv2.inRange(frame.hsv[235:480, 470:967], (77, 60, 84), (124, 254, 255))
    if cv2.countNonZero(sea) > .81 * sea.size:
        return '从海边向左返回', (42, 824, 1940)
    # 只剩搜索时与前两次支援搜寻共用三步周期。首领单独存活时沿用原来的搜寻方向。
    left = attempt // 3 % 2 == 0 if seek_support else gold and (not silver or attempt // 2 % 2)
    return '找金银角', (35 if left else 603, 826, 970)


def _beast_settling(frame):
    """胜利后地图还会停留几秒。核对「等待副本结算」的白边红字和末尾三个点。"""
    white = cv2.inRange(frame.bgr[114:173, 574:877], (130, 143, 193), (255, 255, 255))
    if cv2.countNonZero(white[21:37, 258:294]) < 120:
        return False
    band = frame.hsv[114:173, 574:877]
    red = cv2.inRange(band, (0, 120, 145), (9, 255, 255))
    red |= cv2.inRange(band, (168, 120, 145), (179, 255, 255))
    dots = cv2.connectedComponentsWithStats(red[17:41, 255:296])[2][1:]
    centers = sorted((x + w//2, y + h//2) for x, y, w, h, size in dots.tolist()
                     if 3 <= w <= 7 and 3 <= h <= 7 and 10 <= size <= 37)
    if len(centers) != 3 or any(abs(x - 10*i) > 2 or abs(y - 12) > 2
                                for i, (x, y) in enumerate(centers, 1)):
        return False
    return all(cv2.countNonZero(red[6:47, x:x+38]) >= 460
               and cv2.countNonZero(white[6:47, x:x+38]) >= 210 for x in range(27, 242, 38))


def can_select_beast(frame):
    return transformed(frame) and not _attempts_exhausted(frame) and not _beast_settling(frame)


def _covered_beast_left(frame, score, point):
    """镜头偏右时，左边人群上方露出红尾，下方仍能看到尾兽身体。"""
    red = cv2.inRange(frame.hsv[:320, :520], (0, 145, 100), (9, 255, 255))
    if cv2.countNonZero(red[:78, 345:510]) < 4500 or cv2.countNonZero(red[166:314, 260:425]) < 4500:
        return
    # 有时仅名牌下半部被称号盖住。复核上端文字后点原牌，不依赖人群密度。
    x, y = point
    label = markers()['war_beast']
    h, w = label.shape
    top, start = y - h//2, x - w//2
    if score >= .40 and 414 <= x <= 535 and abs(top - ORIGINS['war_beast'][1]) <= 5:
        head = label[:48]
        area = frame.mask[top:top+48, start:start+w]
        if cv2.matchTemplate(area, head, cv2.TM_CCOEFF_NORMED)[0, 0] >= .80:
            return point
    # 还要有密集的称号遮住左边入口。中央也被遮住时，不能确定入口偏向哪边。
    left = cv2.countNonZero(frame.mask[109:258, 367:603])
    center = cv2.countNonZero(frame.mask[109:258, 617:853])
    if left >= 9000 and left > 2 * center:
        return 485, 149


def select(frame, squad, attempt, *, support=0, stable_frames=0, recenter=False):
    """support 只数确实进入过的阿斯玛战，不把地图上的点击次数算进去。"""
    if squad not in (1, 2, 3, 4) or frame.has('confirm') or frame.has('cancel'):
        return None
    phase = map_phase(frame)
    if phase == 2 and frame.has('war_swords', .68):
        return _swordsmen(frame, squad, attempt)
    if phase == 3:
        status = brothers(frame)
        if status and not (status[2] == 0 and stable_frames < 4):
            return _brothers(frame, status, squad, attempt, support)
    if phase == 4 and can_select_beast(frame):
        score, target = plate_score(frame, 'war_beast')
        if score >= .52:
            return '金角尾兽化', target
        if stable_frames >= 3:
            # 先试中央。仍在地图且左侧入口被挡时才改点，避免反复点同一个空位。
            if attempt % 2 or recenter:
                left = _covered_beast_left(frame, score, target)
                if left:
                    return '金角尾兽化', left
            if recenter:
                return '回移复核金角入口', (72, 826, 770)
            return '金角尾兽化', BEAST_CENTER
