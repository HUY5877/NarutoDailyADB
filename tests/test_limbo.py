"""轮墓边狱的阶段与小地图。仅构造局部游戏标记，不依赖玩家数据。"""
import cv2
import numpy as np
import pytest

from naruto_team_raid.limbo.vision import (
    BOSS_ROOM, CAMP, cannot_leave_camp, center, current_tile, stage, targets, victory,
)
from naruto_team_raid.vision import ORIGINS, Frame, markers


def stamp(frame, name, xy=None):
    x, y = xy or ORIGINS[name]
    mark = markers()[name]
    h, w = mark.shape
    frame.mask[y:y+h, x:x+w] = mark


def scene(*names):
    frame = Frame(np.zeros((810, 1440, 3), np.uint8))
    for name in names:
        stamp(frame, name)
    return frame


@pytest.mark.parametrize('number,header', [(1, 'limbo_one'), (2, 'limbo_two'), (3, 'limbo_three')])
def test_header_needs_both_map_and_lives(number, header):
    frame = scene(header)
    assert stage(frame) is None
    stamp(frame, 'revive')
    assert stage(frame) is None
    stamp(frame, 'map')
    assert stage(frame) is None
    stamp(frame, 'map', (970, 120))
    assert stage(frame) == number


def test_inconsistent_phase_waits_for_a_clear_frame():
    frame = scene('limbo_one', 'limbo_two', 'revive')
    stamp(frame, 'map', (970, 120))
    assert stage(frame) is None


def ring(frame, x, y):
    cv2.rectangle(frame.bgr, (x - 26, y - 26), (x + 26, y + 26), (20, 220, 238), 3)


@pytest.mark.parametrize('phase,position', [(1, (0, 0)), (1, (0, 1)), (2, (0, 1)), (2, (2, 0)),
                                             (3, (1, 2)), (3, CAMP), (3, BOSS_ROOM)])
def test_find_current_tile_by_outer_ring(phase, position):
    frame = scene()
    point = (1012, 195 + 61 * position[1]) if phase == 1 else center(position)
    ring(frame, *point)
    assert current_tile(frame, phase) == position
    assert current_tile(frame, None) is None


def test_boss_door_only_exists_in_third_stage():
    frame = scene()
    ring(frame, *center(BOSS_ROOM))
    assert current_tile(frame, 2) is None
    ring(frame, *center(CAMP))
    assert current_tile(Frame(frame.bgr), 3) is None


def test_scan_different_icons_for_each_stage():
    frame = scene()
    for name, pos in [('limbo_ghost', (3, 1)), ('limbo_zetsu', (1, 2))]:
        x, y = center(pos)
        stamp(frame, name, (x - 21, y - 21))
    assert targets(frame, 1) == []
    assert targets(frame, 2) == [(3, 1)]
    assert targets(frame, 3) == [(1, 2)]


def test_ten_revives_are_not_mistaken_for_zero():
    assert cannot_leave_camp(scene('limbo_blocked'))
    assert cannot_leave_camp(scene('limbo_empty'))
    frame = scene('revive')
    stamp(frame, 'limbo_empty', (799, 127))
    assert not cannot_leave_camp(frame)
    assert not cannot_leave_camp(scene())


def test_victory_needs_the_correct_title_time_and_back():
    labels = ('back', 'clear_time', 'limbo_result')
    assert victory(scene(*labels))
    for missing in labels:
        assert not victory(scene(*(name for name in labels if name != missing)))
    assert not victory(scene('back', 'clear_time', 'victory'))
