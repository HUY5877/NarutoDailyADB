"""佩恩入侵选关只依赖本局地图和本队序号。"""
import numpy as np
import pytest

from naruto_team_raid.pain.navigation import select
from naruto_team_raid.vision import Frame, ORIGINS, markers


def scene(*labels, dx=0):
    frame = Frame(np.zeros((810, 1440, 3), np.uint8))
    for name in ('phase_time', *labels):
        x, y = ORIGINS[name]
        if name.startswith('pain_') and y > 100:
            x += dx
        mark = markers()[name]
        h, w = mark.shape
        frame.mask[y:y+h, x:x+w] = mark
    return frame


def test_alternate_two_visible_targets_or_use_remaining_plate():
    f = scene('phase_1', 'pain_abilities', 'pain_preta', 'pain_human', dx=-118)
    assert select(f, 1, 0) == ('人间道', (776, 446))
    assert select(f, 2, 0) == ('饿鬼道', (1128, 356))
    assert select(f, 1, 1) == select(f, 2, 0)
    only = scene('phase_1', 'pain_abilities', 'pain_human')
    assert select(only, 4, 0)[0] == '人间道'


def test_deva_first_then_visible_support_and_back_to_deva():
    f = scene('phase_2', 'pain_health', 'pain_deva', 'pain_naraka', 'pain_animal')
    assert [select(f, 1, i)[0] for i in range(4)] == ['天道', '地狱道', '畜生道', '天道']
    support = scene('phase_2', 'pain_health', 'pain_asura')
    assert select(support, 2, 0)[0] == '修罗道'


@pytest.mark.parametrize('phase,header', [('phase_1', 'pain_abilities'), ('phase_2', 'pain_health')])
def test_covered_plate_moves_map_but_wrong_phase_and_popups_stop(phase, header):
    blank = scene(phase, header)
    assert len(select(blank, 1, 0)[1]) == 3
    assert select(blank, None, 0) is None
    assert select(scene(phase, 'pain_deva'), 1, 0) is None
    assert select(scene('phase_3', header, 'pain_deva'), 1, 0) is None
    for label in ('confirm', 'cancel'):
        assert select(scene(phase, header, label, 'pain_human', 'pain_deva'), 1, 0) is None
