"""十二人小战与团队地图，按钮缺失时不能继续点。"""
import numpy as np
import pytest

from naruto_team_raid.squad import cleared, in_squad_battle, on_team_map
from naruto_team_raid.vision import Frame, ORIGINS, markers


def draw(*labels, attack=False):
    frame = Frame(np.zeros((810, 1440, 3), np.uint8))
    frame.attack_button = attack
    for name in labels:
        x, y = ORIGINS[name]
        label = markers()[name]
        h, w = label.shape
        frame.mask[y:y+h, x:x+w] = label
    return frame


@pytest.mark.parametrize('hint', ['squad_clock', 'squad_objective'])
def test_small_team_fight_needs_pause_attack_and_a_battle_clock_or_objective(hint):
    labels = ('squad_pause', hint)
    assert in_squad_battle(draw(*labels, attack=True))
    assert not in_squad_battle(draw(*labels))
    for missing in labels:
        assert not in_squad_battle(draw(missing, attack=True))
    for popup in ('confirm', 'cancel'):
        assert not in_squad_battle(draw(*labels, popup, attack=True))


def test_map_needs_team_column_and_both_buttons():
    labels = ('squad_stats', 'squad_switch', 'squad_column', 'phase_time', 'phase_1')
    map_frame = draw(*labels)
    assert on_team_map(map_frame)
    assert not in_squad_battle(map_frame)
    for missing in labels:
        assert not on_team_map(draw(*(k for k in labels if k != missing)))
    for popup in ('confirm', 'cancel'):
        assert not on_team_map(draw(*labels, popup))


def test_wrong_map_phase_or_other_buttons_never_start_a_squad_battle():
    f = draw('phase_time', 'squad_switch', 'squad_stats', 'squad_column', attack=True)
    assert not on_team_map(f)
    assert not in_squad_battle(f)
    assert not on_team_map(draw('phase_1', 'phase_time', 'squad_switch', 'squad_stats', 'confirm'))


def test_clear_needs_time_and_back_no_challenge_screen():
    assert cleared(draw('clear_time', 'back'))
    for labels in [('clear_time',), ('back',), ('clear_time', 'back', 'challenge')]:
        assert not cleared(draw(*labels))
