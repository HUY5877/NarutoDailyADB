"""尾兽战场。队长根据地图上未变灰的头像和未点亮的星选择关卡。"""
import cv2

from ..gameplay import map_phase
from ..squad import plate

NAMES = {
    '羽高': 'beast_utakata', '枫': 'beast_fu', '老紫': 'beast_roshi',
    '汉': 'beast_han', '矢仓': 'beast_yagura', '二位由木人': 'beast_yugito',
    '四尾孙悟空': 'beast_songoku', '六尾犀犬': 'beast_saiken', '三尾矶抚': 'beast_isobu',
    '白面具': 'beast_mask', '七尾重明': 'beast_chomei', '魔像后背': 'beast_back',
    '魔像头部': 'beast_head', '魔像躯干': 'beast_trunk', '白面具主战': 'beast_mask_final',
}
HOSTS = (('汉', 761), ('矢仓', 810), ('老紫', 861), ('二位由木人', 910), ('枫', 964), ('羽高', 1008))
TAILS = (('四尾孙悟空', 754), ('六尾犀犬', 821), ('三尾矶抚', 889), ('七尾重明', 959))


def _alive(frame, portraits, threshold):
    return [name for name, x in portraits if frame.hsv[18:58, x - 15:x + 15, 1].mean() > threshold]


def _rotate(items, start):
    start %= len(items)
    return items[start:] + items[:start]


def _utakata_target(frame, point):
    # 羽高的名牌可能点不进。只有蓝衣、橙腰带完整露在队伍栏右侧时才点本人。
    x, y = point
    if x >= 450:
        body = frame.hsv[y + 22:y + 73, x - 130:x - 78]
        robe = cv2.inRange(body, (95, 42, 161), (112, 108, 237))
        belt = cv2.inRange(body, (5, 128, 118), (22, 255, 234))
        if cv2.countNonZero(robe) > 800 and cv2.countNonZero(belt) > 300:
            return x - 104, y + 46
    return point


def _han_target(frame, point):
    """核对右侧斗笠、抱臂的红甲和深色腰带，称号挡住时仍点名牌。"""
    x, y = point
    if not 280 <= x <= 1160:
        return point
    hsv = frame.hsv
    hat = hsv[y-89:y-69, x+61:x+122]
    arms = hsv[y-35:y+24, x+59:x+120]
    belt = hsv[y+53:y+86, x+60:x+116]
    if (cv2.countNonZero(cv2.inRange(hat, (154, 83, 70), (179, 255, 210))) > 840
            and cv2.countNonZero(cv2.inRange(arms, (154, 83, 70), (179, 255, 210))) > 1100
            and cv2.countNonZero(cv2.inRange(belt, (0, 0, 16), (179, 72, 116))) > 1430
            and cv2.countNonZero(cv2.inRange(hsv[y-59:y+35, x+36:x+148, 2], 190, 255)) < 710):
        return x + 90, y
    return point


def _fu_target(frame, point):
    x, y = point
    if not 140 <= x <= 1140:
        return point
    hair = frame.hsv[y-110:y-71, x+78:x+130]
    top = frame.hsv[y-66:y-27, x+77:x+148]
    red = (cv2.countNonZero(cv2.inRange(top, (155, 109, 114), (179, 255, 255)))
           + cv2.countNonZero(cv2.inRange(top, (0, 115, 130), (9, 255, 255))))
    if (cv2.countNonZero(cv2.inRange(hair, (76, 24, 115), (99, 116, 250))) > 505
            and cv2.countNonZero(cv2.inRange(top, (0, 0, 141), (179, 64, 234))) > 370 and red > 430):
        return x + 108, y - 42
    return point


def _hosts(frame, squad, attempt):
    alive = _alive(frame, HOSTS, 28)
    if not alive:
        return None
    order = ('羽高', '老紫', '枫', '汉', '矢仓', '二位由木人')
    if len(alive) == 1 or attempt % 3 != 2:
        visible = []
        for name in _rotate(order, squad - 1):
            if name in alive:
                point = plate(frame, NAMES[name], .58)
                if point:
                    visible.append((name, point))
        if visible:
            # 每第三次是移动。只轮换当前能看到的目标，避免第三队反复点汉、跳过矢仓。
            taps = attempt - attempt // 3
            name, point = visible[taps % len(visible)]
            # 牌子能看清却点不进时会白等一轮。能核实本体就先点本体，下一轮再试名牌。
            turn = attempt if len(alive) == 1 else taps // len(visible)
            body = {'羽高': _utakata_target, '汉': _han_target, '枫': _fu_target}.get(name)
            if body and turn % 2 == 0:
                point = body(frame, point)
            return name, point
    left = '二位由木人' in alive and ('汉' not in alive or attempt % 2)
    if attempt % 4 == 3:
        left = not left
    return '找人柱力', (42 if left else 602, 826, 1440)


def _tail_target(frame, name, point, attempt):
    x, y = point
    if name == '七尾重明' and x > 1256:
        # 走到最右端，名牌中心仍在 1269。先点牌内侧，重试时找左边蓝灰色的头部。
        if x > 1270 or attempt % 2:
            head = frame.hsv[y - 55:y - 15, x - 178:x - 138]
            if cv2.countNonZero(cv2.inRange(head, (92, 30, 96), (122, 150, 221))) > 950:
                return x - 158, y - 35
        if x <= 1270:
            return 1256, y
    if name == '四尾孙悟空' and (attempt % 2 or x < 132):
        # 名牌能认出但点不进时，只有右上方露出大片红色尾巴才改点本体。
        tails = frame.hsv[y - 49:y - 9, x + 53:x + 93]
        if cv2.countNonZero(cv2.inRange(tails, (0, 158, 88), (12, 255, 217))) > 950:
            return x + 73, y - 29
    return point


def _tails(frame, squad, attempt):
    alive = _alive(frame, TAILS, 9)
    if not alive:
        return None
    if squad in (1, 4) and len(alive) > 2 and attempt < 2:
        point = plate(frame, NAMES['白面具'], .61)
        if point:
            return '白面具', point
        if attempt == 0:
            return '找白面具', (610, 826, 900)
    if len(alive) == 1 or attempt % 4 != 3:
        for name in _rotate(alive, attempt + squad):
            point = plate(frame, NAMES[name], .57)
            if point:
                return name, _tail_target(frame, name, point, attempt)
    if '四尾孙悟空' in alive:
        anchor = plate(frame, NAMES['六尾犀犬'], .63)
        if anchor and anchor[0] > 784:
            return '四尾孙悟空', (anchor[0] - 652, 465)
    if attempt % 4 == 3:
        return '换一侧找尾兽', (610 if '四尾孙悟空' in alive else 38, 826, 1100)
    if '七尾重明' in alive and attempt % 4 < 2:
        dx = 609
    elif '四尾孙悟空' in alive:
        dx = 38
    else:
        dx = 605 if attempt % 2 else 45
    return '找其余尾兽', (dx, 826, 1130)


def _statue(frame, squad, attempt, locked):
    parts = ('魔像头部', '魔像后背', '魔像躯干', '白面具主战')
    completed = set()
    for name, x in zip(parts, (782, 866, 949)):
        star = cv2.inRange(frame.hsv[41:72, x - 13:x + 14], (10, 106, 152), (41, 255, 255))
        if cv2.countNonZero(star) > 90:
            completed.add(name)
    order = _rotate(parts, squad - 1 + attempt)
    unlock = locked and not completed
    if unlock:
        # 等待期间可能已有队友开战。左侧四行会从白色「待命中」变成金色挑战目标。
        fighting = cv2.inRange(frame.hsv[58:262, 230:316], (10, 106, 152), (41, 255, 255))
        if cv2.countNonZero(fighting) > 350:
            order = [name for name in order if name != '白面具主战']
        else:
            order = ('白面具主战',)
    for name in order:
        if name in completed:
            continue
        point = plate(frame, NAMES[name], .56)
        if name == '白面具主战':
            # 解锁时先点露在称号上方的面具。平时仍优先点名牌。
            if unlock or not point:
                head = plate(frame, NAMES['魔像头部'], .58)
                if head and head[0] > 337:
                    return name, (head[0] - 125, 324) if unlock else (head[0] - 205, 407)
            if point:
                return name, (point[0], point[1] + 23)
        elif point:
            return name, point


def select(frame, squad, attempt, *, locked=False):
    """每个阶段同时检查阶段数字和本阶段专属目标文字。"""
    if squad not in (1, 2, 3, 4) or frame.has('cancel') or frame.has('confirm'):
        return None
    phase = map_phase(frame)
    if phase == 1 and frame.has('beast_hosts_header', .71):
        return _hosts(frame, squad, attempt)
    if phase == 2 and frame.has('beast_tails_header', .71):
        return _tails(frame, squad, attempt)
    if phase == 3 and frame.has('beast_statue_header', .71):
        return _statue(frame, squad, attempt, locked)
