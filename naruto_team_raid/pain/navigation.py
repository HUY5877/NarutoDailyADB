"""佩恩入侵。只在本号已经是小队长时，为当前地图选一块目标牌。"""
from ..gameplay import map_phase
from ..vision import ORIGINS, markers

NAMES = {
    '人间道': 'pain_human', '饿鬼道': 'pain_preta', '天道': 'pain_deva',
    '地狱道': 'pain_naraka', '修罗道': 'pain_asura', '畜生道': 'pain_animal',
}


def _plate(frame, name):
    # 关卡牌随地图横向移动，纵向只允许少量偏差。
    key = NAMES[name]
    y = ORIGINS[key][1]
    height = markers()[key].shape[0]
    minimum = .58 if name in ('人间道', '饿鬼道', '天道') else .62
    return frame.find(key, (88, y - 24, 1392, y + height + 24), minimum)


def select(frame, squad, attempt):
    """返回目标和点击坐标。三元组表示移动地图，下一帧重新识别。"""
    if squad not in (1, 2, 3, 4) or frame.has('confirm') or frame.has('cancel'):
        return None
    phase = map_phase(frame)
    if phase == 1 and frame.has('pain_abilities', .68):
        order = ('人间道', '饿鬼道') if (attempt + squad) % 2 else ('饿鬼道', '人间道')
        for name in order:
            point = _plate(frame, name)
            if point:
                return name, point
        return '找佩恩', (610 if attempt % 2 == 0 else 36, 826, 1610)
    if phase == 2 and frame.has('pain_health', .80):
        # 天道挑战位置可能已满。尝试支援时轮换优先顺序，避免在同一块牌上反复点击。
        support = ('地狱道', '修罗道', '畜生道') if attempt % 3 == 1 else ('修罗道', '畜生道', '地狱道')
        order = ('天道', *support) if attempt % 3 == 0 else (*support, '天道')
        for name in order:
            point = _plate(frame, name)
            if point:
                return name, point
        return '找天道支援', (610 if attempt % 2 else 44, 826, 1670)
