"""佩恩入侵。只在本号已经是小队长时，为当前地图选一块目标牌。"""
from ..gameplay import map_phase
from ..squad import plate

NAMES = {
    '人间道': 'pain_human', '饿鬼道': 'pain_preta', '天道': 'pain_deva',
    '地狱道': 'pain_naraka', '修罗道': 'pain_asura', '畜生道': 'pain_animal',
}


def _plate(frame, name):
    minimum = .58 if name in ('人间道', '饿鬼道', '天道') else .62
    return plate(frame, NAMES[name], minimum)


def _beaten(frame, x, y):
    # 同一张地图上会同时有可挑战和已击败的首领，只检查当前目标头顶。
    if x > 1404:
        return True
    return frame.find('pain_beat', (x - 55, y - 29, min(x + 55, 1440), y + 29), .68) is not None


def select(frame, squad, attempt, *, previous=None):
    """返回目标和点击坐标。三元组表示移动地图，下一帧重新识别。"""
    if squad not in (1, 2, 3, 4) or frame.has('confirm') or frame.has('cancel'):
        return None
    phase = map_phase(frame)
    if phase == 1 and frame.has('pain_abilities', .68):
        order = ('人间道', '饿鬼道') if (attempt + squad) % 2 else ('饿鬼道', '人间道')
        retry = None
        for name in order:
            point = _plate(frame, name)
            if point and not _beaten(frame, point[0] + 115, 175):
                if name != previous:
                    return name, point
                retry = point
        # 第一阶段的畜生道名牌比第二阶段小，且击败标记相对名牌更低。
        animal = plate(frame, 'pain_first_animal', .69)
        if animal and not _beaten(frame, animal[0] + 93, 238):
            if previous != '畜生道':
                return '畜生道', animal
            retry = animal
        # 修罗道站在最左端，名牌常被队友遮住。
        face = plate(frame, 'pain_first_asura', .71)
        if face and not _beaten(frame, face[0], face[1] - 63):
            if previous != '修罗道':
                return '修罗道', (face[0], face[1] - 32)
            retry = face
        # 上次点了名牌仍留在地图。没有其他可选目标时先换站位，下一帧重找入口。
        if retry:
            return '换位再找' + previous, (594 if retry[0] >= 720 else 68, 826, 766)
        return '找佩恩', (36 if attempt % 2 == 0 else 610, 826, 1610)
    if phase == 2 and frame.has('pain_health', .80):
        # 天道挑战位置可能已满。尝试支援时轮换优先顺序，避免在同一块牌上反复点击。
        support = ('地狱道', '修罗道', '畜生道') if attempt % 3 == 1 else ('修罗道', '畜生道', '地狱道')
        order = ('天道', *support) if attempt % 3 == 0 else (*support, '天道')
        for name in order:
            point = _plate(frame, name)
            if point:
                return name, point
        return '找天道支援', (610 if attempt % 2 else 44, 826, 1670)
