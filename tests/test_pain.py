"""佩恩入侵的队长选关和小战走位。"""
import cv2
import numpy as np
import pytest

from naruto_team_raid.pain.battle import PainBattle, second_stage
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


@pytest.mark.parametrize('label,name,dx', [
    ('pain_preta', '饿鬼道', 594), ('pain_human', '人间道', 594),
    ('pain_first_animal', '畜生道', 68), ('pain_first_asura', '修罗道', 68),
])
def test_first_stage_changes_position_if_the_only_plate_did_not_open(label, name, dx):
    f = scene('phase_1', 'pain_abilities', label)
    assert select(f, 2, 3, previous=name) == ('换位再找' + name, (dx, 826, 766))
    assert select(f, 2, 4)[0] == name


def test_first_stage_prefers_another_available_target_and_drops_a_beaten_one():
    f = scene('phase_1', 'pain_abilities', 'pain_preta', 'pain_first_animal')
    assert select(f, 2, 2, previous='饿鬼道')[0] == '畜生道'
    f = scene('phase_1', 'pain_abilities', 'pain_preta')
    beaten = markers()['pain_beat']
    h, w = beaten.shape
    x, y = 1364 - w // 2, 173 - h // 2
    f.mask[y:y+h, x:x+w] = beaten
    assert select(f, 2, 2, previous='饿鬼道')[0] == '找佩恩'


@pytest.mark.parametrize('dx', [0, -118])
def test_first_stage_skips_defeated_plates_and_finds_asura(dx):
    f = scene('phase_1', 'pain_abilities', 'pain_preta', 'pain_human', 'pain_first_asura', dx=dx)
    sign = markers()['pain_beat']
    h, w = sign.shape

    def defeat(x, y):
        left, top = x + dx - w // 2, y - h // 2
        f.mask[top:top+h, left:left+w] = sign

    defeat(1009, 176)
    assert select(f, 1, 0)[0] == '饿鬼道'
    defeat(1364, 173)
    assert select(f, 1, 1) == ('修罗道', (508 + dx, 172))
    defeat(508, 141)
    assert select(f, 1, 2)[0] == '找佩恩'


def test_animal_plate_in_first_stage_has_separate_position_and_status():
    f = scene('phase_1', 'pain_abilities', 'pain_first_animal', dx=17)
    assert select(f, 2, 1) == ('畜生道', (652, 414))
    sign = markers()['pain_beat']
    h, w = sign.shape
    f.mask[224:224+h, 709:709+w] = sign
    assert select(f, 2, 1)[0] == '找佩恩'
    assert select(scene('phase_2', 'pain_health', 'pain_first_animal'), 2, 1)[0] == '找天道支援'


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


def battlefield(x=None):
    f = scene()
    x0, y0 = ORIGINS['pain_health']
    mark = markers()['pain_health']
    h, w = mark.shape
    f.mask[y0:y0+h, x0-17:x0-17+w] = mark
    if x:
        cv2.ellipse(f.bgr, (x, 604), (62, 20), 0, 0, 360, (255, 241, 50), 8)
    return f


def test_battle_header_differs_from_map_and_first_phase():
    assert second_stage(battlefield())
    assert not second_stage(scene('pain_health'))
    assert not second_stage(scene('pain_abilities'))


def test_support_and_deva_move_before_first_cast_and_retry_on_confirmed_zero():
    fight = PainBattle()
    f = battlefield()
    f.feet = (411, 702)
    assert fight.step(f, .7, None) == 'wait'
    zero = (480, 0)
    x, y, _ = fight.step(f, 1.15, zero)
    assert x > 328 and y < 800
    assert fight.step(f, 3, zero) is None
    assert fight.step(f, 5, zero) is None
    assert fight.step(f, 5.2, None) is None
    assert fight.step(f, 6, zero) is None
    assert fight.step(f, 7, zero) is None
    assert fight.step(f, 8, zero)[0] > 328
    assert fight.step(f, 9, zero) is None


@pytest.mark.parametrize('x,direction', [(1092, -1), (296, 1)])
def test_zero_damage_in_upper_lane_uses_own_ring_before_reversing(x, direction):
    f = battlefield()
    cv2.ellipse(f.bgr, (x, 448), (62, 20), 0, 0, 360, (255, 241, 50), 8)
    f.feet = (720 + direction * 300, 605)
    fight = PainBattle()
    fight.direction = -direction
    zero = (386, 0)
    assert fight.step(f, 7, zero) is None
    assert fight.step(f, 8, zero) is None
    assert (fight.step(f, 9, zero)[0] - 328) * direction > 0


def enemy(frame, at, *, rim=True):
    cv2.ellipse(frame.bgr, at, (80, 26), 0, 0, 360, (60, 149, 245), -1)
    if rim:
        cv2.ellipse(frame.bgr, at, (76, 22), 0, 0, 360, (42, 58, 211), 7)


@pytest.mark.parametrize('target,rim,attack', [
    ((598, 624), True, True), ((598, 624), False, False),
    ((860, 624), True, False), ((598, 475), True, False),
])
def test_opening_does_not_run_past_an_enemy_rushing_into_reach(target, rim, attack):
    battle = PainBattle()
    spawn = battlefield()
    spawn.feet = (416, 618)
    zero = (480, 0)
    assert battle.step(spawn, .88, zero) == 'wait'
    f = battlefield()
    enemy(f, target, rim=rim)
    assert battle.step(f, 1.31, zero) == (None if attack else (604, 816, 1120))
    assert battle.step(f, 2.3, zero) is None
    assert battle.step(f, 5.5, zero) is not None


def test_current_position_overrides_spawn_when_enemy_moves_in():
    battle = PainBattle()
    spawn = battlefield()
    spawn.feet = (416, 618)
    battle.step(spawn, .8, None)
    f = battlefield()
    enemy(f, (598, 624))
    f.feet = (366, 705)
    assert battle.step(f, 1.3, (480, 0)) == (604, 752, 1120)


@pytest.mark.parametrize('rim', [True, False])
def test_move_diagonally_to_red_circle_but_ignore_orange_effect(rim):
    f = battlefield(411)
    enemy(f, (582, 447), rim=rim)
    battle = PainBattle()
    for t in (6, 7, 8):
        move = battle.step(f, t, (386, 0))
    if rim:
        assert move[0] > 328 and move[1] < 700
    else:
        assert move == (604, 818, 805)


@pytest.mark.parametrize('target', [None, (145, 612), (858, 445)])
def test_low_share_needs_a_visible_enemy_outside_attack_range(target):
    f = battlefield(300)
    if target:
        enemy(f, target)
    battle = PainBattle()
    move = battle.step(f, 6, (480, 31), low_share=True)
    if target == (858, 445):
        assert move[0] > 328 and move[1] < 826
    else:
        assert move is None


def test_stay_at_edge_if_attacking_nearby_enemy():
    f = battlefield(300)
    enemy(f, (145, 612))
    battle = PainBattle()
    for t in (1, 7, 8, 9):
        assert battle.step(f, t, (386, 189)) is None


@pytest.mark.parametrize('x,direction', [(1129, -1), (280, 1)])
def test_full_damage_bar_still_recovers_from_the_edge(x, direction):
    fight = PainBattle()
    hit = (386, 189)
    f = battlefield(x)
    assert fight.step(f, 0, hit) is None
    assert fight.step(f, 7, hit) is None
    assert fight.step(f, 8, None) is None
    assert fight.step(f, 9, hit) is None
    assert fight.step(battlefield(720), 10, hit) is None
    assert fight.step(f, 11, hit) is None
    assert fight.step(f, 14, hit) is None
    assert (fight.step(f, 15, hit)[0] - 328) * direction > 0
    assert fight.step(f, 16, hit) is None
