"""通用战斗动作。方向按画面坐标计算，移动时长用毫秒。"""
from dataclasses import dataclass
from math import copysign


GROUND_DODGE_INTERVAL = 1.2


@dataclass(frozen=True)
class Command:
    reason: str
    move: tuple[int, int, int] | None = None
    keys: tuple[str, ...] = ()


def walk(reason, dx, dy, duration):
    return Command(reason, (dx, dy, int(duration)))


def strike(reason, *keys):
    return Command(reason, keys=keys or ('一技能', '二技能', '大招', '普攻'))


def _direction(value):
    return int(copysign(1, value))


def _approach(reason, dx):
    # 横向追到目标前约 90 像素时停下，留出出招距离。
    return walk(reason, _direction(dx), 0, min(915, (abs(dx)-90)*3))


def _crosses_danger(scene, target):
    y, end = scene.player[1], target[1]
    return scene.danger is not None and min(y, end)-65 <= scene.danger <= max(y, end)+65


def _scroll_step(dx, dy, *, correction=False):
    # 斜走时横向速度约为纵向的四倍。按高度一直斜走会越过近处的卷轴。
    # 横向距离很短时先调高度，否则到卷轴所在列就停，再按新画面修正一次。
    horizontal = abs(dx) > 20 and (correction or abs(dx) >= 95 or abs(dx) >= 2*abs(dy))
    vertical = abs(dy) > 16 and (not horizontal or 8*abs(dy) > abs(dx))
    if horizontal:
        duration = abs(dx) * (3 if vertical else 3.4)
    else:
        duration = abs(dy) * 9
    return walk('按落脚位置补走到秘卷' if correction else '靠近掉落秘卷',
                _direction(dx) if horizontal else 0, _direction(dy) if vertical else 0,
                min(930 if horizontal else 1400, max(140, duration)))
