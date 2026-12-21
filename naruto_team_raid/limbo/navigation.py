"""轮墓边狱的房间选择。只计算下一次移动，过门后必须再看地图。"""
from .vision import BOSS_ROOM, CAMP, CELLS

# 第一只轮墓被击败前没有图标。先沿中排走，再查看上下两排。
SEARCH = ((2, 1), (3, 1), (3, 0), (2, 0), (1, 0), (1, 1), (1, 2), (2, 2), (3, 2))


def return_from_lower_room(phase, pos, feet, arrow_x=None):
    """第一阶段误入下方房间时，先到上沿，再根据新画面走到黄箭头。"""
    if phase != 1 or pos != (0, 1) or feet is None:
        return None
    x, y = feet
    if 350 < x < 690 and 600 < y < 750:
        if arrow_x is not None and arrow_x > x + 90:
            return 399, 580, 920
        if x > 430:
            return 255, 581, 777
    if 590 < x < 770 and 455 < y < 580:
        return 68, 760, 530
    if 900 < x < 1130 and 455 < y < 580:
        return 570, 696, 454


def _ghost_target(pos, mobs, visited, cleared):
    if pos == (0, 1):
        return 1, 1
    x, y = pos
    alive = [tile for tile in mobs if tile not in cleared]
    if alive:
        return min(alive, key=lambda tile: abs(x - tile[0]) + 1.35 * abs(y - tile[1]))
    for tile in SEARCH:
        if tile not in visited and tile not in cleared and (tile[0] == x or tile[1] == y):
            return tile
    return (2, 1) if pos != (2, 1) else (1, 1)


def direction(phase, pos, targets, *, visited=(), cleared=(), head_to_boss=False):
    """第二阶段找轮墓，第三阶段清白绝后经中排营地去斑所在的房间。"""
    if phase not in (2, 3) or (pos not in CELLS and (phase, pos) != (2, (0, 1))):
        return None
    x, y = pos
    mobs = [tile for tile in targets if tile != pos and tile in CELLS]
    if phase == 2:
        goal = _ghost_target(pos, mobs, visited, cleared)
    elif head_to_boss or not mobs:
        goal = BOSS_ROOM
        if x == CAMP[0] and y != CAMP[1]:
            return 'up' if y > CAMP[1] else 'down'
    else:
        goal = min(mobs, key=lambda tile: abs(x - tile[0]) + 2 * abs(y - tile[1]))
    if x != goal[0]:
        return 'right' if x < goal[0] else 'left'
    if y != goal[1]:
        return 'down' if y < goal[1] else 'up'
