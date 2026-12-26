"""用合成的脚圈、落地标记与上方血条复核魔像双脚房。"""
import cv2
import numpy as np
import pytest

from naruto_team_raid.tailed_beasts.battle import StatueBattle
from naruto_team_raid.tailed_beasts.legs import StatueLegs, _grounded_leg, _joystick_ring, _leg_bar, _skill_ring
from naruto_team_raid.vision import Frame, ORIGINS, markers


def stamp(bgr, key, offset=0):
    x, y = ORIGINS[key]
    mask = markers()[key]
    h, w = mask.shape
    bgr[y:y+h, x+offset:x+offset+w] = mask[..., None] * 255


def leg_scene(side='left', *, problem=None, green=149, shift=0):
    image = np.zeros((810, 1440, 3), np.uint8)
    if problem != 'stage':
        stamp(image, 'masked_man')
    if problem != 'missing':
        stamp(image, 'statue_leg_' + side, shift)
    if problem != 'no_icon':
        image[20:65, 1304:1360] = (251, 154, 25) if problem == 'orb' else (80, 115, 130)
    if problem != 'empty':
        image[46:50, 1126+shift:1281+shift] = (22, green, 248)
    x = 496 if side == 'left' else 890
    y = 278 if problem == 'raised' else 350
    if problem == 'swapped':
        x = 1400 - x
    if problem != 'no_cuff':
        cv2.ellipse(image, (x, y), (110, 52), 0, 0, 360, (73, 73, 73), -1)
    if problem == 'two':
        cv2.ellipse(image, (1400-x, y), (110, 52), 0, 0, 360, (73, 73, 73), -1)
    if problem != 'no_foot':
        x += 104 if side == 'left' else -104
        image[y+205:y+300, x-94:x+94] = (71, 88, 127)
        if problem == 'danger':
            cv2.ellipse(image, (x, y+270), (179, 47), 0, 0, 360, (5, 5, 179), 9)
    if problem not in ('obscured', 'no_player'):
        if side == 'right' or problem == 'both':
            color = (172, 86, 20) if problem == 'ally' else (127, 111, 78)
            cv2.ellipse(image, (242, 550), (54, 18), 0, 0, 360, color, 4)
        if side == 'left' or problem == 'both':
            color = (172, 86, 20) if problem == 'ally' else (238, 207, 84)
            cv2.ellipse(image, (1193, 686), (22, 17), 0, 114, 285, color, 6)
    if problem == 'elsewhere':
        cv2.ellipse(image, (733, 563), (84, 28), 0, 0, 360, (254, 217, 22), 10)
    if problem == 'flood':
        image[518:578, 158:330] = image[655:721, 1156:1226] = (212, 173, 61)
    f = Frame(image)
    f.impact_flash = problem == 'flash'
    f.attack_button = problem != 'blocked'
    return f


@pytest.mark.parametrize('side,shift', [('left', 0), ('right', 0), ('left', -2), ('right', 2)])
def test_leg_uses_current_foot_and_repeated_same_edge_after_hud_stalls(side, shift):
    f = leg_scene(side, shift=shift)
    assert _leg_bar(f)[0] == side and _grounded_leg(f, side)
    assert _joystick_ring(f) == (side == 'right')
    assert _skill_ring(f) == (side == 'left')
    corner = 'right' if side == 'left' else None
    watch = StatueLegs()
    for t in (1, 3):
        assert watch.step(f, t, corner) == 'attack'
    for t in (4, 5):
        assert watch.step(leg_scene(side, problem='obscured'), t, None) == 'attack'
    dx, dy, ms = watch.step(f, 6, corner)
    assert 520 <= ms <= 1050
    assert (dx < 328 and dy < 826) if side == 'left' else (dx > 328 and dy > 826)
    for t in (7, 9, 10, 15, 17, 19, 23):
        assert watch.step(f, t, corner) == 'attack'


@pytest.mark.parametrize('side', ['left', 'right'])
@pytest.mark.parametrize('problem', ['empty', 'no_icon', 'orb', 'no_cuff', 'raised', 'missing', 'swapped', 'two', 'no_foot',
                                     'danger', 'no_player', 'ally', 'both', 'elsewhere', 'flash', 'blocked', 'flood'])
def test_leg_rejects_ambiguous_positions_or_ground_warning(side, problem):
    f = leg_scene(side, problem=problem)
    watch = StatueLegs()
    for t in range(1, 12):
        assert watch.step(f, t, 'right' if side == 'left' else None) in (None, 'attack')


@pytest.mark.parametrize('cause', ['growth', 'switch', 'stale', 'gap', 'once', 'contradiction', 'dim_only'])
def test_leg_evidence_must_be_current_and_for_one_target(cause):
    watch = StatueLegs()
    f = leg_scene()
    for t in range(1, 6):
        g = leg_scene(problem='obscured') if cause == 'once' or cause == 'stale' and t > 1 else f
        if cause == 'growth':
            g = leg_scene(green=75+t*10)
        if cause == 'switch':
            g = leg_scene('right')
        assert watch.step(g, t, None if cause == 'dim_only' else 'right') == 'attack'
    corner = {'contradiction': 'left', 'dim_only': None}.get(cause, 'right')
    assert watch.step(f, 9 if cause == 'gap' else 6, corner) == 'attack'


def test_leg_shift_in_statue_battle_high_share_resets_when_target_switches():
    plan = StatueBattle()
    for t in range(1, 6):
        assert plan.step(leg_scene('right'), t, (386, 189)) is None
    move = plan.step(leg_scene('right'), 6, (386, 189))
    assert move[0] > 328 and move[1] > 826
    assert plan.step(leg_scene('right'), 7, (386, 189)) is None
    for t in (10, 12, 13, 14):
        assert plan.step(leg_scene('right', green=93), t, (386, 189)) is None
    assert plan.step(leg_scene('right', green=93), 15, (386, 189))[0] > 328


@pytest.mark.parametrize('problem', ['stage', 'no_player', 'raised'])
def test_leg_decisions_are_not_used_in_other_scenes(problem):
    plan = StatueBattle()
    for t in range(1, 11):
        assert plan.step(leg_scene('right', problem=problem), t, (386, 189)) is None


def faint_joystick():
    image = leg_scene('right', problem='no_player').bgr
    cv2.line(image, (187, 547), (187, 560), (129, 115, 74), 3)
    f = Frame(image)
    f.attack_button = True
    return f


def test_joystick_fragment_may_only_confirm_with_clear_current_frame():
    faint = faint_joystick()
    assert _joystick_ring(faint, partial=True) and not _joystick_ring(faint)
    guard = StatueLegs()
    for t in range(1, 10):
        assert guard.step(faint, t, None) == 'attack'
    assert guard.step(leg_scene('right'), 10, None)[0] > 328


def test_jitter_in_leg_health_does_not_change_targets_or_double_move():
    guard = StatueLegs()
    moves = []
    for t in range(1, 14):
        m = guard.step(leg_scene('left', green=145+t%3), t, 'right')
        if m != 'attack':
            moves.append((t, m))
    assert len(moves) == 1 and moves[0][0] == 6 and moves[0][1][0] < 328


def test_leg_confirmation_must_restart_if_another_player_is_visible():
    guard = StatueLegs()
    for t in range(1, 5):
        assert guard.step(leg_scene('right'), t, None) == 'attack'
    assert guard.step(leg_scene('right', problem='elsewhere'), 5, None) == 'attack'
    assert guard.step(leg_scene('right'), 6, None) == 'attack'
    assert guard.step(leg_scene('right'), 7, None)[0] > 328
