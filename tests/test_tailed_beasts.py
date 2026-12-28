"""尾兽战场的阶段提示、共享复活次数与开局走位。"""
import cv2
import numpy as np
import pytest

from naruto_team_raid.tailed_beasts.battle import (
    HostBattle, StatueBattle, TailBattle, _back_target, boss_notice, can_revive, final_stage, first_stage, second_stage,
)
from naruto_team_raid.tailed_beasts.navigation import select
from naruto_team_raid.tailed_beasts.raid import BeastFrame
from naruto_team_raid.captain import _avoid_menu
from naruto_team_raid.squad_battle import SquadBattle
from naruto_team_raid.vision import Frame, ORIGINS, markers


def scene(*labels, shift=0, dark=False, cross=False):
    image = np.zeros((810, 1440, 3), np.uint8)
    for name in labels:
        x, y = ORIGINS[name]
        mark = markers()[name]
        if name == 'masked_man':
            x += shift
        h, w = mark.shape
        value = 56 if dark and name == 'masked_man' else 255
        image[y:y+h, x:x+w] = mark[..., None] * value
    if cross:
        red = cv2.resize(markers()['red_cross'], (56, 56)) > 0
        image[31:87, 28:84][red] = (3, 19, 122)
    return Frame(image)


@pytest.mark.parametrize('shift', (0, 17))
def test_white_mask_notice_and_live_fight_are_distinct(shift):
    live = scene('masked_man', shift=shift)
    assert final_stage(live)
    assert not boss_notice(live)
    labels = ('masked_man', 'battle_notice', 'battle_notice_ok')
    notice = scene(*labels, shift=shift, dark=True)
    assert boss_notice(notice)
    assert not final_stage(notice)
    for absent in labels:
        assert not boss_notice(scene(*(t for t in labels if t != absent), dark=True))
    assert not boss_notice(scene(*labels, 'cancel', dark=True))


@pytest.mark.parametrize('case', [None, 'battle_notice', 'battle_notice_ok', 'gameplay_tab',
                                  'send_message', 'bright', 'mixed', 'confirm', 'cancel'])
def test_white_mask_notice_can_cover_chat_only_with_both_dim_controls(case):
    labels = [k for k in ('battle_notice', 'battle_notice_ok') if k != case]
    if case in ('confirm', 'cancel'):
        labels.append(case)
    image = scene(*labels).bgr
    for key in ('gameplay_tab', 'send_message'):
        if case == key:
            continue
        x, y = ORIGINS[key]
        m = markers()[key]
        h, w = m.shape
        value = 220 if case == 'bright' or (case == 'mixed' and key == 'send_message') else 56
        image[y:y+h, x:x+w] = m[..., None] * value
    assert bool(boss_notice(Frame(image))) == (case is None)


@pytest.mark.parametrize('count', ['squad_full_lives', 'squad_five_of_five', 'squad_four_of_five'])
def test_revive_requires_verified_count_defeat_and_current_target(count):
    labels = ('masked_man', 'squad_revive', 'squad_lives', count)
    assert can_revive(scene(*labels, dark=True, cross=True))
    for absent in labels:
        assert not can_revive(scene(*(t for t in labels if t != absent), dark=True, cross=True))
    assert not can_revive(scene(*labels, dark=True))
    assert not can_revive(scene(*labels, cross=True))
    for action in ('cancel', 'confirm'):
        assert not can_revive(scene(*labels, action, dark=True, cross=True))


def test_approach_before_attacking_and_stop_adjusting_on_hit():
    fight = StatueBattle()
    f = scene('masked_man')
    assert fight.step(f, .2, None) == 'wait'
    assert fight.step(f, 1.3, (438, 0)) == (336, 557, 685)
    assert fight.step(f, 2, None) is None
    assert fight.step(f, 3, (482, 0)) is None
    assert fight.step(f, 4, (482, 0)) is None
    assert fight.step(f, 5, (482, 0)) is None
    f.feet = (770, 691)
    assert fight.step(f, 5.5, (482, 0)) == (336, 557, 636)
    assert fight.step(f, 7, (438, 154)) is None
    for second in range(10, 17):
        assert fight.step(f, second, (438, 0)) is None


@pytest.mark.parametrize('x,side', [(315, 1), (1008, -1)])
def test_after_unknown_damage_wait_for_three_clear_reads(x, side):
    fight = StatueBattle()
    f = scene('masked_man')
    f.feet = (x, 597)
    assert fight.step(f, 1.3, (438, 0))
    for t, damage in [(5, (438, 0)), (6, None), (7, (438, 0)), (8, (438, 0))]:
        assert fight.step(f, t, damage) is None
    target = fight.step(f, 9, (438, 0))
    assert (target[0] - 328) * side > 0
    assert fight.step(f, 10, (438, 0)) is None
    assert StatueBattle().step(f, 1.5, (438, 133)) is None


def test_four_beasts_require_the_second_stage_header():
    f = scene('four_beasts')
    assert second_stage(f)
    assert not first_stage(f) and not final_stage(f)
    for name in ('six_hosts', 'masked_man', 'beast_tails_header', 'phase_2', 'kinkaku_beast'):
        assert not second_stage(scene(name))


@pytest.mark.parametrize('x,y', [(281, 745), (290, 768), (415, 724), (810, 745)])
def test_tail_blue_health_bar_is_not_a_player_or_spawn_side(x, y):
    image = scene('four_beasts').bgr
    image[y:y+17, x:x+125] = (241, 178, 86)
    frame = BeastFrame(image)
    assert frame.feet is None
    assert TailBattle().step(frame, 1.2, (480, 0)) is None


def test_tail_blue_bar_does_not_hide_a_real_player_ring():
    image = scene('four_beasts').bgr
    image[745:762, 281:406] = (241, 178, 86)
    ring = markers()['ring']
    h, w = ring.shape
    image[640:640+h, 858:858+w][ring > 0] = (246, 223, 85)
    frame = BeastFrame(image)
    assert frame.feet == (858 + w // 2, 640 + h // 2)
    assert TailBattle().step(frame, 1.2, (480, 0))[0] < 328


def six_tails_flash(x, y, *, header='four_beasts'):
    image = scene(header).bgr
    image[y:y+14, 262:824] = (220, 108, 66)
    image[y:y+14, x:x+78] = (255, 211, 68)
    return image


@pytest.mark.parametrize('x', [253, 480, 734])
@pytest.mark.parametrize('y', [722, 738, 765])
def test_six_tails_flashing_bar_does_not_cause_opening_or_low_damage_move(x, y):
    frame = BeastFrame(six_tails_flash(x, y))
    before = frame.hsv.copy()
    assert frame.feet is None
    assert TailBattle().step(frame, 1.2, (480, 0)) is None
    assert TailBattle().step(frame, 15, (480, 16), low_share=True) is None
    assert np.array_equal(frame.hsv, before)


@pytest.mark.parametrize('x', [128, 378, 922, 1100])
def test_six_tails_bar_keeps_the_real_player_ring_just_above_it(x):
    image = six_tails_flash(482, 738)
    ring = markers()['ring']
    h, w = ring.shape
    image[650:650+h, x:x+w][ring > 0] = (246, 223, 85)
    frame = BeastFrame(image)
    assert frame.feet == (x + w // 2, 650 + h // 2)
    move = TailBattle().step(frame, 15, (480, 16), low_share=True)
    assert (move[0] - 328) * (724 - frame.feet[0]) > 0 and move[1] < 826


@pytest.mark.parametrize('other', ['six_hosts', 'masked_man', 'broken'])
def test_dark_blue_effects_need_a_continuous_bar_in_second_stage(other):
    image = six_tails_flash(480, 738, header='four_beasts' if other == 'broken' else other)
    if other == 'broken':
        # 分散的深蓝色光效不能拼成一条血条。
        image[738:752, 360:820:100] = 0
    frame = BeastFrame(image)
    assert cv2.countNonZero(frame.foot_ring_mask(660, 780)[78:92, 480:558]) == 78 * 14


@pytest.mark.parametrize('x,side', [(454, 1), (890, -1)])
def test_tail_opening_remembers_partial_ring_through_skill_flash(x, side):
    fight = TailBattle()
    f = scene('four_beasts')
    f.feet = None
    f.bgr[694:706, x:x + 34] = (255, 179, 60)
    assert fight.step(f, .02, None) == 'wait'
    clear = scene('four_beasts')
    assert fight.step(clear, .97, (482, 0)) == 'wait'
    move = fight.step(clear, 1.2, (482, 0))
    assert (move[0] - 328) * side > 0 and move[1] < 826
    assert fight.step(clear, 2, (482, 0)) is None
    assert fight.step(clear, 6, (482, 73)) is None


def test_tail_opening_stays_put_on_hit_or_ambiguous_blue_flash():
    f = scene('four_beasts')
    f.feet = (916, 690)
    assert TailBattle().step(f, 1.2, (438, 81)) is None
    assert TailBattle().step(f, 1.2, (438, 0))[0] < 328
    f.feet = None
    assert TailBattle().step(f, 1.2, (438, 0)) is None
    for x in (462, 886):
        f.bgr[688:701, x:x + 36] = (255, 179, 60)
    assert TailBattle().step(f, 1.2, (438, 0)) is None


def tail_ring(x, y, color=(246, 223, 85)):
    image = scene('four_beasts').bgr
    shape = markers()['ring']
    h, w = shape.shape
    left, top = x - w // 2, y - h // 2
    image[top:top+h, left:left+w][shape > 0] = color
    return BeastFrame(image)


@pytest.mark.parametrize('edge,sign', [(80, 1), (1360, -1)])
def test_tail_interrupted_opener_waits_for_edge_when_share_is_unreadable(edge, sign):
    fight = TailBattle()
    f = scene('four_beasts')
    f.feet = (411, 751)
    assert fight.step(f, 1.3, None)[0] > 328
    for elapsed, feet in [(7, None), (8, (774, 598))]:
        f.feet = feet
        assert fight.step(f, elapsed, (438, 0)) is None
    assert fight.step(f, 12, None) is None
    f = tail_ring(edge, 692)
    assert f.feet == (edge, 692)
    assert (fight.step(f, 13, None)[0] - 328) * sign > 0
    assert fight.step(f, 14, None) is None
    assert fight.step(f, 19, (438, 40)) is None
    assert fight.step(f, 26, None) is None
    assert (fight.step(f, 31, None)[0] - 328) * sign > 0


@pytest.mark.parametrize('x,side', [(81, 1), (1363, -1)])
def test_tail_low_share_checks_horizontal_walls_without_waiting_for_stall(x, side):
    fight = SquadBattle(140, phase=2)
    for t, width in [(10, 6), (11.1, 4), (12.1, 3), (13.4, 2)]:
        f = tail_ring(x, 594)
        # 本号位于第三行，第二行仍有可读的短橙条。
        for row, length in ((386, 189), (433, 12), (480, width)):
            f.bgr[row+27:row+34, 32:32+length] = (18, 83, 224)
        action = fight.step(f, t, (480, width))
        if t < 13:
            assert not fight.damage_watch.active and action is None
    assert fight.damage_watch.active
    assert (action[0] - 328) * side > 0 and action[2] <= 1050
    assert fight.step(f, 14.6, (480, 2)) is None


@pytest.mark.parametrize('damage', [None, (433, 2), (433, 0)])
@pytest.mark.parametrize('x,y', [(94, 739), (1357, 593)])
def test_tail_never_steers_by_a_dark_teammate_ring(x, y, damage):
    frame = tail_ring(x, y, color=(200, 116, 48))
    assert frame.feet == (x, y)
    fight = TailBattle()
    prior = damage if damage else (433, 2)
    assert fight.step(frame, 7, prior) is None
    assert fight.step(frame, 19, damage) is None
    assert fight.step(frame, 23, damage, low_share=bool(damage and damage[1])) is None
    assert fight.last_move == 0


def test_tail_tiny_share_disappears_and_only_own_current_ring_can_restart_pursuit():
    fight = TailBattle()
    assert fight.step(scene('four_beasts'), 15, (433, 2)) is None
    right = tail_ring(1363, 594)
    assert fight.step(right, 24.32, (433, 2), low_share=True) == (52, 843, 965)
    for t in (25, 32, 38):
        assert fight.step(scene('four_beasts'), t, None) is None
    left_ally = tail_ring(94, 739, color=(200, 116, 48))
    assert fight.step(left_ally, 42.62, None) is None
    assert fight.last_move == 24.32
    assert fight.step(right, 47.46, None) == (52, 843, 965)
    for t in (50.58, 52.74):
        assert fight.step(right, t, None) is None
    assert fight.step(tail_ring(995, 594), 62, None) is None


@pytest.mark.parametrize('case', ['dark', 'white', 'skill', 'flash', 'center', 'no_header', 'other_stage',
                                  'ground_fire', 'first_arrow', 'full_rank'])
def test_tail_unconfirmed_edge_cannot_force_a_turn(case, monkeypatch):
    f = tail_ring(1360, 594)
    if case == 'dark':
        f = tail_ring(94, 739, color=(189, 128, 41))
    elif case == 'white':
        f.bgr[582:606, 1319:1401] = 255
    elif case == 'skill':
        f = tail_ring(1300, 470)
    elif case == 'flash':
        f.bgr[490:560, 250:1080] = (246, 223, 85)
    elif case == 'center':
        f = tail_ring(1100, 580)
    elif case == 'no_header':
        f.bgr[:70] = 0
    elif case == 'other_stage':
        f.bgr[:70] = scene('six_hosts').bgr[:70]
    elif case == 'ground_fire':
        f.bgr[:340] = scene('tail_ground_fire', 'four_beasts').bgr[:340]
    elif case == 'first_arrow':
        monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda _: 'right')
    elif case == 'full_rank':
        f = scene('four_beasts')
    f = BeastFrame(f.bgr)
    fight = TailBattle()
    damage = (386, 189) if case == 'full_rank' else (433, 2)
    assert fight.step(scene('four_beasts'), 7, damage) is None
    assert fight.step(f, 22, damage, low_share=case != 'full_rank') is None
    assert fight.last_move == 0


def test_tail_with_multiple_rings_uses_current_bright_player_not_dark_template():
    dark = tail_ring(94, 739, color=(189, 128, 41))
    dark.bgr[:, 1120:] = tail_ring(1360, 594).bgr[:, 1120:]
    dark.feet = (94, 739)
    fight = TailBattle()
    assert fight.step(scene('four_beasts'), 11, (433, 2)) is None
    assert fight.step(dark, 22, None) == (52, 843, 965)


@pytest.mark.parametrize('other', [705, 1357])
def test_two_bright_tail_rings_cannot_decide_direction(other):
    image = tail_ring(94, 594).bgr
    image[:, 550:] = tail_ring(other, 594).bgr[:, 550:]
    frame = BeastFrame(image)
    fight = TailBattle()
    assert fight.step(frame, 9, (433, 2), low_share=True) is None
    assert fight.step(frame, 22, None) is None


def test_tail_retries_interrupted_diagonal_before_searching_blindly():
    f = tail_ring(440, 751)
    fight = TailBattle()
    assert fight.step(f, 1.34, (438, 0))[0] > 328
    assert fight.step(f, 9.34, (438, 0))[1] < 826
    f = tail_ring(393, 751)
    assert fight.step(f, 10.75, (438, 0)) is None
    x, y, _ = fight.step(f, 13.91, (438, 0))
    assert x > 328 and y < 826
    assert fight.step(f, 15, (438, 0)) is None
    assert fight.step(f, 18, (438, 35)) is None


@pytest.mark.parametrize('width,expected', [(0, (603, 849, 920)), (30, None), (None, None)])
def test_tail_follows_repeated_arrow_after_missed_move_only_on_confirmed_zero(width, expected):
    f = scene('four_beasts')
    f.feet = (886, 751)
    fight = TailBattle()
    assert fight.step(f, 1.34, (438, 0))[0] < 328
    arrow = scene('four_beasts')
    points = np.array([(1230, 376), (1288, 412), (1230, 449), (1243, 412)])
    cv2.fillPoly(arrow.bgr, [points], (11, 121, 250))
    damage = None if width is None else (438, width)
    assert fight.step(arrow, 2.9, damage) is None
    assert fight.step(arrow, 3.96, damage) == expected
    assert fight.step(arrow, 4.9, damage) is None


@pytest.mark.parametrize('width,expected', [(0, (603, 849, 920)), (9, None), (None, None)])
def test_host_early_pursuit_requires_confirmed_zero_and_repeated_arrow(width, expected):
    fight = HostBattle()
    assert fight.step(scene('six_hosts'), 1.2, (433, 0))[0] > 328
    frame = scene('six_hosts')
    points = np.array([(1230, 376), (1288, 412), (1230, 449), (1243, 412)])
    cv2.fillPoly(frame.bgr, [points], (11, 121, 250))
    damage = None if width is None else (433, width)
    assert fight.step(frame, 3.3, damage) is None
    assert fight.step(frame, 3.9, damage) == expected


def test_host_opening_and_stalled_damage_recovers_from_right():
    frame = scene('six_hosts')
    assert first_stage(frame)
    assert not first_stage(scene('masked_man'))
    assert not final_stage(frame)
    fight = HostBattle()
    assert fight.step(frame, 0, None) == 'wait'
    assert fight.step(frame, 1.2, (438, 0))[0] > 328
    assert fight.step(frame, 4, (438, 108)) is None
    assert fight.step(frame, 6, (438, 160)) is None
    assert fight.step(frame, 13, (438, 160)) is None
    assert fight.step(frame, 17, None) is None
    frame = host_rings((1336, 460))
    assert fight.step(frame, 18, (438, 160))[0] < 328
    assert fight.step(frame, 21, (438, 160)) is None
    frame = host_rings((188, 460))
    assert fight.step(frame, 28, (438, 160))[0] > 328


def recovery_scene(*, missing=None, feet=(1270, 544), pad_x=755, long_notice=False):
    names = ('six_hosts', 'roshi_burn', 'roshi_recovery')
    image = scene(*(name for name in names if name != missing)).bgr
    if long_notice:
        image[194:232, 353:495] = image[194:232, 542:684]
        image[194:232, 542:684] = 0
    pad = image[488:556, pad_x-105:pad_x+105]
    if missing != 'glow':
        cv2.ellipse(pad, (105, 34), (90, 24), 0, 0, 360, (245, 226, 64), -1)
    if missing != 'water':
        pad[markers()['roshi_water'] > 0] = 255
    frame = Frame(image)
    frame.feet = feet
    return frame


@pytest.mark.parametrize('x,sign', [(208, 1), (1260, -1)])
def test_burning_player_moves_once_per_recovery_window(x, sign):
    fight = HostBattle()
    f = recovery_scene(feet=(x, 542), pad_x=650, long_notice=True)
    move = fight.step(f, 13, (438, 72))
    assert (move[0] - 328) * sign > 0 and 360 <= move[2] <= 1050
    assert fight.step(f, 18, (438, 85)) is None
    assert fight.step(f, 31, (438, 91)) == move


@pytest.mark.parametrize('missing', ['six_hosts', 'roshi_burn', 'roshi_recovery', 'water', 'glow'])
def test_no_detour_when_another_player_is_burning_or_pad_is_unclear(missing):
    assert HostBattle().step(recovery_scene(missing=missing), 20, (438, 53)) is None


@pytest.mark.parametrize('feet', [None, (758, 530)])
def test_no_detour_when_feet_hidden_or_already_on_recovery_point(feet):
    assert HostBattle().step(recovery_scene(feet=feet), 20, (438, 53)) is None


def draw_host_stance(f, x, y, *, flying=False, dark=False, fire=False):
    color = (197, 150, 32) if dark else (255, 224, 75)
    cv2.ellipse(f.bgr, (x, y), (84, 28), 0, 0, 360, color, 9)
    if flying:
        return
    for offset in (-25, 25):
        cv2.rectangle(f.bgr, (x+offset-10, y-94), (x+offset+10, y-4), (177, 155, 160), -1)
    if fire:
        cv2.circle(f.bgr, (x, y-115), 27, (43, 61, 240), -1)
        cv2.circle(f.bgr, (x+12, y-94), 19, (32, 133, 255), -1)


def delayed_water(case=''):
    pad = 530 if case == 'far' else 847
    f = recovery_scene(feet=None, pad_x=pad, missing='roshi_burn')
    if case == 'no-water':
        f.bgr[488:556, pad-105:pad+105] = 0
    if case == 'no-notice':
        f.mask[180:245] = 0
    if case == 'no-stage':
        f.mask[:55] = 0
    if case != 'no-feet':
        draw_host_stance(f, 986, 456, flying=case == 'flying', dark=case == 'ally', fire=case != 'no-flame')
    if case == 'impact':
        f.impact_flash = True
    return f


def test_roshi_delayed_water_needs_recent_burn_and_visible_fire_on_grounded_player():
    b = HostBattle()
    assert b.step(scene('six_hosts', 'roshi_burn'), 6.98, (433, 12)) is None
    x, y, ms = b.step(delayed_water(), 15.81, (433, 20))
    assert 100 < x < 240 and y > 940 and 320 < ms < 550
    assert b.step(delayed_water(), 19.8, (433, 20)) is None
    assert b.step(delayed_water(), 25.2, (433, 21)) is None


@pytest.mark.parametrize('case', ['no-burn', 'no-flame', 'no-water', 'no-notice', 'no-stage', 'no-feet',
                                  'expired', 'ally', 'flying', 'impact', 'far', 'changed-stage'])
def test_roshi_delayed_water_rejects_teammate_fire_cutscene_and_expired_sign(case):
    b = HostBattle()
    if case != 'no-burn':
        b.step(scene('six_hosts', 'roshi_burn'), 7, (433, 13))
    if case == 'changed-stage':
        b.step(scene('four_beasts'), 8, (433, 15))
    assert b.step(delayed_water(case), 16.1 if case == 'expired' else 15, (433, 20)) is None


def full_host_scene(case='', *, own=784, target=488):
    f = scene('four_beasts' if case == 'stage' else 'six_hosts')
    if case != 'no-health':
        f.bgr[749:757, 269:810] = (23, 171 if case == 'progress' else 93, 255)
    if case != 'no-feet':
        draw_host_stance(f, own, 566, flying=case == 'air', dark=case == 'ally')
    if case != 'no-target':
        if case != 'no-rim':
            cv2.ellipse(f.bgr, (target, 540), (94, 34), 0, 0, 360, (36, 64, 200), -1)
        if case != 'no-core':
            cv2.ellipse(f.bgr, (target, 540), (74, 23), 0, 0, 360, (94, 196, 255), -1)
    if case == 'impact':
        f.impact_flash = True
    return f


@pytest.mark.parametrize('own,target,side', [(784, 488, -1), (520, 1000, 1)])
def test_full_damage_row_uses_stalled_boss_health_and_current_two_rings(own, target, side):
    battle = HostBattle()
    f = full_host_scene(own=own, target=target)
    for sec in (10, 12, 14, 16, 17.4):
        assert battle.step(f, sec, (386, 189)) is None
    x, y, ms = battle.step(f, 18, (386, 189))
    assert (x - 328) * side > 180 and 700 <= y <= 826 and 360 <= ms <= 1050
    for sec in (19, 20, 21, 22, 23, 24):
        assert battle.step(f, sec, (386, 189)) is None


@pytest.mark.parametrize('case', ['air', 'ally', 'no-feet', 'no-target', 'no-rim', 'no-core',
                                  'no-health', 'stage', 'progress', 'impact', 'aligned', 'skill', 'missing'])
def test_full_damage_row_does_not_send_blind_inputs(case):
    battle = HostBattle()
    f = full_host_scene()
    for sec in (10, 12, 14, 16):
        assert battle.step(f, sec, (386, 189)) is None
    f = full_host_scene(case, own=1138 if case == 'skill' else 784, target=850 if case == 'aligned' else 488)
    assert battle.step(f, 18, None if case == 'missing' else (386, 189)) is None


@pytest.mark.parametrize('gap', ['unknown', 'progress', 'timer', 'flash', 'stage', 'other-row'])
def test_full_damage_row_discards_stale_health_across_a_gap(gap):
    b = HostBattle()
    full = (386, 189)
    f = full_host_scene()
    for t in (10, 12, 14, 16):
        assert b.step(f, t, full) is None
    if gap != 'timer':
        d = {'unknown': None, 'other-row': (433, 25)}.get(gap, full)
        assert b.step(full_host_scene('impact' if gap == 'flash' else gap), 17, d) is None
    assert b.step(f, 20 if gap == 'timer' else 18, full) is None


def test_host_with_recent_burn_avoids_steering_during_knockback_then_rechecks():
    b = HostBattle()
    zero = (433, 0)
    assert b.step(scene('six_hosts', 'roshi_burn'), 4, zero) is None
    assert b.step(full_host_scene('air'), 10, zero) is None
    assert b.step(full_host_scene(), 11.2, zero)[0] < 328


def ground_fire_scene(*, warning=True, ring=True, fire=482, water=False, stage='four_beasts'):
    f = scene(stage, *(['tail_ground_fire'] if warning else []))
    f.feet = None
    if ring:
        for x in (304, 394):
            cv2.ellipse(f.bgr, (x, 797), (10, 12), 0, 0, 360, (246, 223, 85), -1)
        f.bgr[759:761, 826:829] = (246, 223, 85)
    if fire:
        f.bgr[770:, fire-57:fire+57] = (32, 95, 248)
        f.bgr[777:797, fire-43:fire+43] = (25, 190, 249)
    if water:
        f.bgr[488:556, 650:860] = recovery_scene().bgr[488:556, 650:860]
    return f


def test_four_tails_steps_off_visible_fire_once_or_heads_to_confirmed_water():
    fight = TailBattle()
    f = ground_fire_scene()
    x, y, ms = fight.step(f, 17, (386, 189))
    assert x == 328 and y < 650 and 400 < ms < 750
    assert fight.step(f, 23, (386, 189)) is None
    x, y, ms = fight.step(ground_fire_scene(water=True), 27, (386, 189))
    assert x > 400 and y < 826 and ms <= 1050


@pytest.mark.parametrize('case', ['near', 'no_warning', 'one_edge', 'solid', 'far', 'blocked'])
def test_four_tails_recognizes_large_clipped_flame_only_with_two_red_edges(case):
    f = ground_fire_scene(fire=None, warning=case != 'no_warning')
    x = 780 if case == 'far' else 474
    # 黄焰贯穿血条下方，面积超过普通小火圈。两边都应露出红边。
    f.bgr[767:, x-60:x+60] = (32, 95, 248)
    f.bgr[767:, x-40:x+40] = (25, 190, 249)
    f.bgr[767:770, x-60:x+60] = (25, 190, 249)
    if case == 'one_edge':
        f.bgr[770:, x-60:x-50] = (40, 36, 46)
        f.bgr[770:, x-50:x+30] = (25, 190, 249)
        f.bgr[770:, x+30:x+60] = (32, 95, 248)
    elif case == 'solid':
        f.bgr[767:, x-52:x+52] = (25, 190, 249)
    elif case == 'blocked':
        f.bgr[600:680, 310:405] = (30, 160, 249)
    move = TailBattle().step(f, 17, (433, 160))
    if case == 'near':
        assert move and move[0] == 328 and move[1] < 650 and 400 < move[2] < 750
    else:
        assert move is None


@pytest.mark.parametrize('case', ['no-notice', 'another-player', 'no-fire', 'no-ring', 'blocked',
                                  'wrong-stage', 'all-orange', 'no-red', 'ally'])
def test_fire_notice_never_guesses_water_or_steers_on_teammate_or_skill_effects(case):
    f = ground_fire_scene(warning=case != 'no-notice', ring=case != 'no-ring',
                          fire={'another-player': 840, 'no-fire': None}.get(case, 482),
                          water=case in ('another-player', 'no-fire', 'no-ring'),
                          stage='six_hosts' if case == 'wrong-stage' else 'four_beasts')
    if case == 'blocked':
        f.bgr[600:680, 310:405] = (30, 160, 249)
    if case == 'all-orange':
        f.bgr[767:, 422:1200] = (25, 190, 249)
    if case == 'no-red':
        f.bgr[767:, 422:550] = (40, 36, 46)
        f.bgr[777:797, 438:524] = (25, 190, 249)
    if case == 'ally':
        f.bgr[780:, 280:420] = (160, 104, 40)
    assert TailBattle().step(f, 17, (386, 189)) is None


def fire_at_one_side(side=1, case=None):
    f = ground_fire_scene(fire=349+side*113, water=case == 'water', warning=case != 'no-notice')
    f.attack_button = case != 'busy'
    f.impact_flash = case == 'flash'
    edge = 349 + side * 40
    if case != 'no-flame':
        f.bgr[629:656, edge-12:edge+12] = (25, 190, 249)
    else:
        f.bgr[629:656, 343:355] = (25, 190, 249)
    if case == 'blocked':
        f.bgr[620:660, 215:249] = (25, 190, 249)
    if case == 'both':
        f.bgr[770:, 179:293] = (32, 95, 248)
        f.bgr[777:797, 193:279] = (25, 190, 249)
    return f


@pytest.mark.parametrize('side', [-1, 1])
def test_four_tails_still_at_zero_can_step_diagonally_off_one_sided_ground_fire(side):
    fight = TailBattle()
    frame = fire_at_one_side(side)
    x, y, ms = fight.step(frame, 26, (480, 0))
    assert (x - 328) * side < 0 and y < 620 and 430 < ms < 760
    assert fight.step(frame, 31, (480, 0)) is None


@pytest.mark.parametrize('case', ['blocked', 'both', 'busy', 'flash', 'no-flame', 'no-notice',
                                  'hit', 'missing', 'water', 'after-hit'])
def test_four_tails_never_force_a_diagonal_without_a_clear_corridor_and_missed_hits(case):
    fight = TailBattle()
    if case == 'after-hit':
        fight.step(scene('four_beasts'), 20, (433, 57))
    frame = fire_at_one_side(case=case)
    damage = {'hit': (433, 10), 'missing': None}.get(case, (480, 0))
    move = fight.step(frame, 26, damage)
    if case == 'water':
        assert move and move[0] > 400
    elif case == 'no-notice':
        assert move is None or move[0] > 328
    else:
        assert move is None


def test_four_tails_waits_for_a_current_ring_after_the_ground_fire_warning():
    fight = TailBattle()
    assert fight.step(scene('four_beasts'), 6, (386, 189)) is None
    assert fight.step(ground_fire_scene(ring=False), 17, (386, 189)) is None
    assert fight.step(ground_fire_scene(warning=False, ring=False), 21, (386, 189)) is None
    assert fight.step(ground_fire_scene(warning=False), 23, (386, 189))[0] == 328
    other = TailBattle()
    assert other.step(ground_fire_scene(ring=False), 17, (386, 189)) is None
    assert other.step(ground_fire_scene(warning=False), 26, (386, 189)) is None


@pytest.mark.parametrize('obscured', [False, True])
def test_four_tails_does_not_search_blindly_in_a_flash_when_ranked_first(obscured):
    fight = TailBattle()
    f = scene('four_beasts')
    f.bgr[110:] = 249
    for elapsed in (6, 18, 32):
        if obscured and elapsed > 6:
            f.mask[:65] = 0
        assert fight.step(f, elapsed, (386, 189)) is None


def test_host_interrupted_opener_waits_for_feet_before_turning():
    f = scene('six_hosts')
    zero = (438, 0)
    fight = HostBattle()
    assert fight.step(f, .86, zero) == 'wait'
    assert fight.step(f, 1.3, None)[0] > 328
    assert fight.step(f, 4.3, zero) is None
    assert fight.step(f, 7.45, zero) is None
    f = host_rings((172, 534))
    f.feet = (172, 534)
    assert fight.step(f, 9.1, zero)[0] > 328


def test_host_obscured_opener_still_searches_within_ten_seconds():
    f = scene('six_hosts')
    fight = HostBattle()
    assert fight.step(f, 1.3, None)[0] > 328
    assert fight.step(f, 4, (438, 0)) is None
    assert fight.step(f, 9.5, (438, 0)) is None
    assert fight.step(f, 10, (438, 0)) is not None


def joined_host(case='right'):
    f = host_rings((410, 546)) if case == 'other' else scene('six_hosts')
    f.attack_button = case != 'blocked'
    f.impact_flash = case == 'flash'
    if case != 'bar_hidden':
        f.bgr[749:757, 269:810] = (23, 116, 251)
    if case != 'hidden':
        f.bgr[440:458, 1370:1393] = (254, 217, 22)
    if case == 'arrow':
        arrow = np.array([(1230, 376), (1288, 412), (1230, 449), (1243, 412)])
        cv2.fillPoly(f.bgr, [arrow], (11, 121, 250))
    return f


def test_late_host_recovers_left_after_two_right_wall_sightings():
    b, zero = HostBattle(), (480, 0)
    assert b.step(joined_host('hidden'), 0, zero) == 'wait'
    assert b.step(joined_host(), .41, zero) == 'wait'
    assert b.step(joined_host('hidden'), .83, zero) == 'wait'
    x, y, ms = b.step(joined_host('bar_hidden'), 1.23, zero)
    assert x < 328 and y > 826 and ms <= 1100
    assert b.step(joined_host(), 2.8, zero) is None


@pytest.mark.parametrize('case', ['single', 'hidden', 'other', 'blocked', 'flash', 'unknown', 'arrow', 'stale', 'hit'])
def test_late_host_never_assumes_left_spawn_or_trusts_uncertain_wall(case):
    b, zero = HostBattle(), (480, 0)
    assert b.step(joined_host('hidden' if case == 'single' else 'right'), .2, zero) == 'wait'
    bar = None if case == 'unknown' else (480, 13) if case == 'hit' else zero
    assert b.step(joined_host(case), 2 if case == 'stale' else 1.23, bar) is None
    assert b.step(joined_host('hidden'), 12, bar) is None


def test_late_host_follows_confirmed_arrow_before_any_wall_move():
    b, zero = HostBattle(), (480, 0)
    assert b.step(joined_host('arrow'), .41, zero) == 'wait'
    assert b.step(joined_host('arrow'), .81, zero)[0] > 328
    assert b.step(joined_host(), 1.23, zero) is None


def water_wall_scene(case='', *, y=621, target=370):
    f = scene('four_beasts' if case == 'stage' else 'six_hosts')
    f.attack_button = case != 'button'
    if case == 'arrow':
        points = np.array([(1230, 376), (1288, 412), (1230, 449), (1243, 412)])
        cv2.fillPoly(f.bgr, [points], (11, 121, 250))
    if case == 'flash':
        f.impact_flash = True
    if case == 'block':
        f.hsv[y-20:y+21, 1380:1418] = (91, 153, 240)
    elif case != 'hidden':
        hue = 112 if case == 'ally' else 91
        cv2.ellipse(f.hsv, (1310, y), (91, 26), 0, -43, 43, (hue, 153, 240), 9)
    if case == 'elsewhere':
        f.feet = 370, 516
    if case == 'ring':
        cv2.ellipse(f.hsv, (1094, 550), (94, 34), 0, 0, 360, (18, 171, 247), -1)
    if target:
        for x in (target, 730) if case == 'two' else (target,):
            if case != 'robe':
                f.hsv[418:590, x-47:x+48] = (101, 67, 205)
            if case != 'lapel':
                f.hsv[420:472, x-12:x+9] = (121, 153, 91)
            if case != 'sash':
                f.hsv[473:486, x-27:x+27] = (14, 180, 210)
    return f


@pytest.mark.parametrize('x', [317, 656, 824])
@pytest.mark.parametrize('gap', [False, True])
def test_low_utakata_tracks_the_same_outer_arc_through_water(x, gap):
    b = HostBattle()
    assert b.step(water_wall_scene(target=None), 27.25, (480, 41)) is None
    if gap:
        assert b.step(water_wall_scene('hidden'), 28.33, (480, 37)) is None
    move = b.step(water_wall_scene(target=x), 29.39, (480, 37), low_share=True)
    assert move[0] < 100 and 826 < move[1] < 870 and 640 < move[2] <= 1050
    assert b.lower_arc is None
    assert b.step(water_wall_scene(), 30.6, (480, 37), low_share=True) is None


def test_utakata_wall_follows_visible_enemy_ring_first():
    b = HostBattle()
    assert b.step(water_wall_scene(), 20, (480, 41)) is None
    x, y, ms = b.step(water_wall_scene('ring'), 22, (480, 37), low_share=True)
    assert x < 180 and y < 760 and ms < 600


@pytest.mark.parametrize('case', ['stage', 'ally', 'block', 'flash', 'button', 'elsewhere', 'two',
                                  'robe', 'lapel', 'sash', 'hidden', 'moved', 'once', 'gap', 'late',
                                  'no_bar', 'not_low', 'growing', 'burn', 'arrow', 'old_target'])
def test_utakata_wall_rejects_uncertain_or_outdated_cues(case):
    b = HostBattle()
    if case != 'once':
        assert b.step(water_wall_scene(), 20, (480, 41)) is None
    if case == 'gap':
        for elapsed in (20.7, 21.3):
            assert b.step(water_wall_scene('hidden'), elapsed, (480, 40)) is None
    f = water_wall_scene(case, y=656 if case == 'moved' else 621,
                         target=None if case == 'old_target' else 370)
    if case == 'burn':
        b.last_burn = 20
    bar = None if case == 'no_bar' else (480, 43 if case == 'growing' else 37)
    assert b.step(f, 23 if case == 'late' else 22, bar, low_share=case != 'not_low') is None


def host_rings(own, enemy=None):
    frame = scene('six_hosts')
    frame.feet = None
    cv2.ellipse(frame.bgr, own, (84, 28), 0, 0, 360, (252, 222, 85), 10)
    if enemy:
        cv2.ellipse(frame.bgr, enemy, (94, 34), 0, 0, 360, (58, 131, 243), -1)
    return frame


def missed_opener():
    battle = HostBattle()
    assert battle.step(scene('six_hosts'), 1.5, (433, 0))[0] > 328
    return battle


@pytest.mark.parametrize('lost', ['storm', 'hidden', 'ally', 'wrong-stage', 'unknown'])
def test_host_lost_after_knockback_does_not_reverse_blindly(lost):
    battle = missed_opener()
    assert battle.step(host_rings((308, 456)), 5.5, (433, 0)) is None
    frame = scene('four_beasts' if lost == 'wrong-stage' else 'six_hosts')
    if lost == 'storm':
        frame.bgr[220:715] = 251
    if lost == 'ally':
        cv2.ellipse(frame.bgr, (1320, 538), (84, 28), 0, 0, 360, (197, 150, 32), 10)
        frame.feet = (1320, 538)
    damage = None if lost == 'unknown' else (433, 0)
    for elapsed in (11.2, 17.3, 24.5, 29.6):
        assert battle.step(frame, elapsed, damage) is None


def test_host_fully_obscured_searches_only_once_toward_spawn_target():
    battle = missed_opener()
    frame = scene('six_hosts')
    assert battle.step(frame, 10, (433, 0))[0] > 328
    for elapsed in (16, 22, 28):
        assert battle.step(frame, elapsed, (433, 0)) is None
    assert battle.step(host_rings((1170, 460)), 29, (433, 0))[0] < 328


def high_host(own=(126, 463), *, case=None):
    frame = host_rings(own)
    if case == 'ally':
        frame.bgr[380:540] = 0
        cv2.ellipse(frame.bgr, own, (84, 28), 0, 0, 360, (197, 150, 32), 10)
        frame.feet = own
    if case != 'no-rim':
        cv2.ellipse(frame.bgr, (887, 255), (94, 34), 0, 0, 360, (36, 64, 200), -1)
    if case != 'no-center':
        cv2.ellipse(frame.bgr, (887, 255), (74, 23), 0, 0, 360, (94, 196, 255), -1)
    return frame


def clipped_host_scene(first, *, angle=35, position=(1310, 456), target=(487, 567),
                       change=None, stage='six_hosts'):
    f = scene(stage)
    if first and target:
        border = (21, 113, 245) if change == 'no_rim' else (4, 177, 236)
        cv2.ellipse(f.hsv, target, (94, 34), 0, 0, 360, border, -1)
        if change != 'no_core':
            cv2.ellipse(f.hsv, target, (63, 22), 0, 0, 360, (17, 112, 242), -1)
    if change not in ('no_player', 'button'):
        direction = 180 if first or change == 'same' else 0
        hue = 112 if change == 'teammate' else 94
        cv2.ellipse(f.hsv, position, (84, 28), 0, direction-angle, direction+angle, (hue, 173, 254), 9)
    if change == 'button':
        f.hsv[465:513, 1260:1330] = (94, 166, 247)
    return f


@pytest.mark.parametrize('left', [28, 36, 44])
@pytest.mark.parametrize('right', [29, 38, 46])
@pytest.mark.parametrize('target', [(487, 567), (714, 620)])
def test_low_host_uses_both_sides_of_same_clipped_ring(left, right, target):
    b = HostBattle()
    first = clipped_host_scene(True, angle=left, target=target)
    second = clipped_host_scene(False, angle=right)
    assert b.step(first, 13.5, (433, 3), low_share=True) is None
    assert b.clipped_host and abs(b.clipped_host[2][0] - target[0]) < 3
    move = b.step(second, 14.7, (433, 2), low_share=True)
    assert move[0] < 180 and move[1] > 850 and 750 < move[2] <= 1050
    assert not b.clipped_host
    assert b.step(second, 16, (433, 2), low_share=True) is None


@pytest.mark.parametrize('case', ['no_rim', 'no_core', 'no_player', 'button', 'teammate',
                                  'offscreen', 'stage', 'no_low', 'no_bar', 'other_player'])
def test_low_host_does_not_remember_weak_or_conflicting_first_frame(case):
    b = HostBattle()
    f = clipped_host_scene(True, change=case, target=(1003, 560) if case == 'offscreen' else (487, 567),
                           stage='four_beasts' if case == 'stage' else 'six_hosts')
    if case == 'other_player':
        f.feet = 606, 516
        f.hsv[492:511, 586:621] = (95, 145, 244)
    assert b.step(f, 13, None if case == 'no_bar' else (433, 4), low_share=case != 'no_low') is None
    assert not b.clipped_host
    assert b.step(clipped_host_scene(False), 14.4, (433, 4), low_share=True) is None


@pytest.mark.parametrize('case', ['same', 'no_player', 'teammate', 'lower', 'no_low', 'no_bar',
                                  'stale', 'same_time', 'progress', 'arrow', 'burn', 'flash', 'stage', 'button'])
def test_low_host_requires_current_outer_arc_without_conflicting_cues(case, monkeypatch):
    b = HostBattle()
    b.step(clipped_host_scene(True), 12, (433, 6), low_share=True)
    assert b.clipped_host
    f = clipped_host_scene(False, change=case, position=(1310, 502) if case == 'lower' else (1310, 456),
                           stage='four_beasts' if case == 'stage' else 'six_hosts')
    if case == 'arrow':
        monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda _: 'right')
    elif case == 'burn':
        b.last_burn = 11.5
    elif case == 'flash':
        f.impact_flash = True
    now = {'stale': 14.1, 'same_time': 12}.get(case, 13.2)
    d = {'no_bar': None, 'progress': (433, 7)}.get(case, (433, 6))
    assert b.step(f, now, d, low_share=case != 'no_low') is None
    assert not b.clipped_host
    move = b.step(clipped_host_scene(False), 14.4, (433, 6), low_share=True)
    assert move == ((603, 849, 920) if case == 'arrow' else None)


def test_upper_host_reacquired_on_right_after_storm_at_left_wall():
    battle = missed_opener()
    zero = (433, 0)
    assert battle.step(host_rings((308, 456)), 5.5, zero) is None
    assert battle.step(scene('six_hosts'), 11.2, zero) is None
    x, y, ms = battle.step(high_host(), 12.9, zero)
    assert x > 560 and 760 < y < 826 and 850 <= ms <= 1050
    assert battle.step(high_host(), 15.1, zero) is None
    assert battle.step(scene('six_hosts'), 19.4, zero) is None


@pytest.mark.parametrize('case', ['no-rim', 'no-center', 'ally', 'early', 'hit', 'unknown', 'right', 'flash'])
def test_high_host_recovery_requires_current_rings_and_confirmed_miss(case):
    battle = missed_opener()
    f = high_host((1176, 463) if case == 'right' else (126, 463), case=case)
    if case == 'flash':
        f.impact_flash = True
    damage = {'hit': (433, 7), 'unknown': None}.get(case, (433, 0))
    move = battle.step(f, 5.3 if case == 'early' else 12.9, damage)
    if case in ('ally', 'flash'):
        assert move is None
    assert move is None or move[1] >= 826


def test_host_confirmed_arrow_does_not_start_a_blind_search_later():
    battle = missed_opener()
    arrow = scene('six_hosts')
    points = np.array([(1230, 376), (1288, 412), (1230, 449), (1243, 412)])
    cv2.fillPoly(arrow.bgr, [points], (11, 121, 250))
    assert battle.step(arrow, 3.8, (433, 0)) is None
    assert battle.step(arrow, 5, (433, 0)) == (603, 849, 920)
    assert battle.step(scene('six_hosts'), 11, (433, 0)) is None
    assert battle.step(scene('six_hosts'), 12, (433, 40)) is None


def test_host_impact_flash_interrupts_arrow_tracking_before_turning():
    battle = missed_opener()
    arrow = scene('six_hosts')
    points = np.array([(1230, 376), (1288, 412), (1230, 449), (1243, 412)])
    cv2.fillPoly(arrow.bgr, [points], (11, 121, 250))
    assert battle.step(arrow, 3.8, (433, 0)) is None
    flash = high_host()
    flash.impact_flash = True
    assert battle.step(flash, 4.8, (433, 0)) is None
    assert battle.step(arrow, 5.9, (433, 0)) is None
    assert battle.step(arrow, 7, (433, 0)) == (603, 849, 920)


def upper_host_scene(*, rim=True, center=True):
    frame = host_rings((474, 620))
    if rim:
        cv2.ellipse(frame.bgr, (1262, 399), (96, 34), 0, 0, 360, (32, 60, 226), -1)
    if center:
        cv2.ellipse(frame.bgr, (1262, 399), (55, 19), 0, 0, 360, (91, 186, 252), -1)
    return frame


def test_upper_host_above_skill_button_is_reachable_from_lower_spawn():
    zero = (480, 0)
    for opened in (False, True):
        fight = HostBattle()
        if opened:
            fight.step(scene('six_hosts'), 1.2, None)
        x, y, duration = fight.step(upper_host_scene(), 2.9, zero)
        assert x > 328 and y < 826 and 700 <= duration <= 1100
        assert fight.step(upper_host_scene(), 3.3, zero) is None


@pytest.mark.parametrize('case', ['no-rim', 'no-center', 'hit', 'unknown', 'late', 'tail'])
def test_upper_host_needs_full_ring_and_early_miss(case):
    fight = HostBattle()
    fight.step(scene('six_hosts'), 1.2, None)
    frame = upper_host_scene(rim=case != 'no-rim', center=case != 'no-center')
    if case == 'tail':
        frame.bgr[:70] = scene('four_beasts').bgr[:70]
        frame = Frame(frame.bgr)
    damage = {'hit': (480, 4), 'unknown': None}.get(case, (480, 0))
    assert fight.step(frame, 4.4 if case == 'late' else 2.9, damage) is None


def airborne_host(case=None):
    f = scene('four_beasts' if case == 'tail' else 'six_hosts')
    if case != 'no-rim':
        cv2.ellipse(f.bgr, (1307, 255), (94, 34), 0, 0, 360, (41, 55, 221), -1)
    if case != 'no-center':
        cv2.ellipse(f.bgr, (1307, 255), (53, 20), 0, 0, 360, (91, 186, 252), -1)
    if case == 'bright':
        cv2.ellipse(f.bgr, (400, 614), (84, 28), 0, 0, 360, (252, 222, 85), 10)
    elif case == 'flash':
        f.bgr[600:690, :240] = (175, 156, 70)
    elif case != 'no-feet':
        arc = markers()['glow'][36:, 45:135]
        f.bgr[623:659, 84:174][arc > 0] = (177, 92, 25) if case == 'ally' else (175, 156, 70)
    f.feet = None
    return f


@pytest.mark.parametrize('case', ['bright', 'dim'])
def test_host_above_normal_field_recovers_after_interrupted_opener(case):
    fight = HostBattle()
    zero = (480, 0)
    assert fight.step(scene('six_hosts'), 1.3, zero)[0] > 328
    f = airborne_host(case)
    x, y, ms = fight.step(f, 16, zero)
    assert x > 500 and 670 < y < 795 and 700 <= ms <= 1050
    assert fight.step(f, 17, zero) is None
    assert fight.step(f, 21, (433, 40)) is None


@pytest.mark.parametrize('case', ['no-rim', 'no-center', 'no-feet', 'ally', 'flash', 'tail', 'hit', 'unknown'])
def test_host_above_field_needs_confirmed_zero_and_both_rings(case):
    fight = HostBattle()
    fight.step(scene('six_hosts'), 1.3, (480, 0))
    bar = {'hit': (433, 21), 'unknown': None}.get(case, (480, 0))
    move = fight.step(airborne_host(case), 16, bar)
    assert move is None or move[1] >= 826


def yagura_start(own=(476, 456), case=''):
    f = scene('four_beasts' if case == 'other-stage' else 'six_hosts')
    f.attack_button = case != 'no-attack'
    f.impact_flash = case == 'flash'
    f.feet = None
    draw_host_stance(f, *own, flying=case == 'air', dark=case == 'ally')
    if case != 'robe':
        f.hsv[426:486, 1113:1173] = (30, 95, 118)
    if case != 'collar':
        f.hsv[335:365, 1108:1158] = (30, 95, 118)
    if case != 'water':
        f.hsv[370:505, 1008:1083] = (95, 155, 207)
    if case != 'rim':
        f.hsv[557:580, 1012:1072] = (6, 188, 227)
    return f


@pytest.mark.parametrize('own', [(476, 456), (398, 544), (512, 621)])
def test_yagura_rechecks_the_spawn_after_start_banner_blocked_first_move(own):
    fight = missed_opener()
    f = yagura_start(own)
    assert fight.step(f, 2.25, (433, 0)) is None
    dx, dy, ms = fight.step(f, 3.05, (433, 0))
    assert dx > 550 and 800 <= ms <= 1050
    assert (dy > 826) == (own[1] < 556)
    assert fight.step(f, 3.91, (433, 0)) is None


@pytest.mark.parametrize('case', ['robe', 'collar', 'water', 'rim', 'ally', 'air', 'other-stage', 'flash',
                                  'no-attack', 'moved', 'hit', 'unknown', 'arrow', 'late'])
def test_partial_yagura_cues_do_not_interrupt_attacks_or_override_other_directions(case, monkeypatch):
    fight = missed_opener()
    f = yagura_start((652, 456) if case == 'moved' else (476, 456), case)
    if case == 'arrow':
        monkeypatch.setattr('naruto_team_raid.tailed_beasts.battle.enemy_side', lambda _: 'left')
    damage = {'hit': (433, 1), 'unknown': None}.get(case, (433, 0))
    assert fight.step(f, 4.4 if case == 'late' else 3.05, damage) is None


@pytest.mark.parametrize('case', ['clear', 'ally', 'air', 'no-rim', 'no-core', 'moved', 'far-left'])
def test_host_retries_a_short_opening_only_from_spawn_with_current_target(case):
    fight = missed_opener()
    f = full_host_scene(case, own=720 if case == 'moved' else 416, target=170 if case == 'far-left' else 914)
    f.attack_button = True
    move = fight.step(f, 3.05, (433, 0))
    if case == 'clear':
        assert move and move[0] > 550 and move[1] < 826
    else:
        assert move is None


def test_host_closes_vertical_gap_after_opener_when_enemy_ring_is_dim():
    fight = HostBattle()
    assert fight.step(scene('six_hosts'), 1.2, (386, 0)) == (606, 841, 1150)
    frame = host_rings((530, 620))
    cv2.ellipse(frame.bgr, (713, 545), (94, 34), 0, 0, 360, (44, 103, 186), -1)
    assert fight.step(frame, 2.1, (480, 0)) is None
    x, y, duration = fight.step(frame, 2.9, (480, 0))
    assert x > 328 and y < 826 and 280 <= duration <= 450
    assert fight.step(frame, 3.8, (480, 0)) is None


@pytest.mark.parametrize('enemy,damage', [
    (None, (480, 0)), ((713, 545), None), ((713, 545), (480, 3)),
    ((713, 600), (480, 0)), ((1180, 545), (480, 0)),
])
def test_host_does_not_interrupt_combo_for_uncertain_or_aligned_target(enemy, damage):
    fight = HostBattle()
    fight.step(scene('six_hosts'), 1.2, (386, 0))
    frame = host_rings((530, 620), enemy)
    assert fight.step(frame, 2.9, damage) is None
    assert fight.step(frame, 3.8, damage) is None


def right_host_scene(own=(828, 620), *, rim=True):
    f = host_rings(own)
    if rim:
        cv2.ellipse(f.bgr, (1410, 497), (108, 34), 0, 0, 360, (36, 64, 200), -1)
    cv2.ellipse(f.bgr, (1410, 497), (96, 21), 0, 0, 360, (94, 196, 255), -1)
    cv2.circle(f.bgr, (1290, 480), 65, (0, 0, 0), -1)
    return f


def test_stalled_host_uses_visible_part_of_ring_to_right_of_skill_button():
    fight = HostBattle()
    fight.step(scene('six_hosts'), 1.2, (386, 0))
    frame = right_host_scene()
    x, y, ms = fight.step(frame, 29, (480, 0))
    assert x > 328 and y < 826 and ms <= 1050
    assert fight.step(frame, 30, (480, 0)) is None


@pytest.mark.parametrize('case', ['no-rim', 'no-center', 'teammate', 'upper-row', 'hit', 'unknown', 'early'])
def test_right_edge_needs_both_colors_lower_player_and_stalled_zero(case):
    fight = HostBattle()
    fight.step(scene('six_hosts'), 1.2, (386, 0))
    f = right_host_scene((828, 530 if case == 'upper-row' else 620), rim=case != 'no-rim')
    if case == 'teammate':
        f.feet = (828, 620)
        cv2.ellipse(f.bgr, f.feet, (84, 28), 0, 0, 360, (164, 78, 42), 14)
    if case == 'no-center':
        f.bgr[475:520, 1360:] = (36, 64, 200)
    damage = {'hit': (480, 7), 'unknown': None}.get(case, (480, 0))
    move = fight.step(f, 5 if case == 'early' else 29, damage)
    assert move is None or move[1] >= 826


@pytest.mark.parametrize('own_x,side', [(1308, -1), (990, -1), (150, 1)])
def test_stalled_host_uses_bright_ring_to_turn_from_edge(own_x, side):
    frame = host_rings((own_x, 456))
    battle = HostBattle()
    assert battle.step(frame, 3, (438, 0)) is None
    assert battle.step(frame, 9, None) is None
    move = battle.step(frame, 10, (438, 0))
    assert (move[0] - 328) * side > 0
    assert battle.step(frame, 12, (438, 0)) is None


@pytest.mark.parametrize('y,enemy_y', [(458, 625), (625, 454)])
def test_host_already_visible_at_spawn_tracks_both_axes_once(y, enemy_y):
    frame = host_rings((378, y), (1118, enemy_y))
    battle = HostBattle()
    x, dy, ms = battle.step(frame, 0, (438, 0))
    assert x > 328 and (dy - 826) * (enemy_y - y) > 0 and ms <= 1100
    assert battle.step(frame, 1.3, (438, 0)) is None
    assert HostBattle().step(frame, .5, (438, 66)) is None


@pytest.mark.parametrize('own,enemy', [((380, 458), None), ((810, 470), (1120, 635)),
                                         ((386, 624), (520, 456)), ((386, 624), (1280, 680))])
def test_one_ring_or_wrong_side_cannot_skip_the_host_wait(own, enemy):
    f = host_rings(own, enemy)
    fight = HostBattle()
    assert fight.step(f, 0, None) == 'wait'
    assert fight.step(f, 1.3, None) == (606, 841, 1150)


def dim_tail_scene(x=353, y=723, *, dark=False, double=False, solid=False):
    f = scene('four_beasts')
    f.attack_button = True
    f.feet = None
    for cx in (x, 806) if double else (x,):
        patch = np.zeros((66, 158, 3), np.uint8)
        cv2.ellipse(patch, (79, 33), (63, 21), 0, 0, 360, (101, 198, 179), -1 if solid else 6)
        if not dark:
            cv2.ellipse(patch, (79, 33), (63, 21), 0, -57, 54, (99, 208, 221), 6)
        f.bgr[y-33:y+33, cx-79:cx+79] = cv2.cvtColor(patch, cv2.COLOR_HSV2BGR)
    return f


@pytest.mark.parametrize('x,sign', [(353, 1), (982, -1)])
def test_dim_tail_lower_ring_requires_two_fresh_low_share_frames(x, sign):
    fight = TailBattle()
    damage = (433, 22)
    assert fight.step(dim_tail_scene(x), 22.3, damage, low_share=True) is None
    move = fight.step(dim_tail_scene(x+9, 731), 23.55, damage, low_share=True)
    assert (move[0] - 328) * sign > 0 and move[1] < 720
    assert fight.step(dim_tail_scene(x), 24.7, damage, low_share=True) is None


@pytest.mark.parametrize('case', ['dark', 'double', 'solid', 'moved', 'higher', 'normal', 'missing',
                                  'zero', 'flash', 'stale', 'no_attack', 'different_feet'])
def test_dim_tail_lower_ring_does_not_override_ambiguous_evidence(case):
    fight = TailBattle()
    assert fight.step(dim_tail_scene(), 22, (433, 22), low_share=True) is None
    f = dim_tail_scene(548 if case == 'moved' else 353, 671 if case == 'higher' else 723,
                       dark=case == 'dark', double=case == 'double', solid=case == 'solid')
    f.attack_button = case != 'no_attack'
    f.impact_flash = case == 'flash'
    if case == 'different_feet':
        f.feet = (948, 512)
    damage = {'missing': None, 'zero': (433, 0)}.get(case, (433, 22))
    assert fight.step(f, 25 if case == 'stale' else 23, damage, low_share=case != 'normal') is None


def test_tail_zero_damage_at_lower_edge_returns_toward_center():
    f = tail_ring(448, 684)
    fight = TailBattle()
    assert fight.step(f, 1.3, (433, 0))
    assert fight.step(f, 5, (433, 0)) is None
    x, y, _ = fight.step(f, 9, (433, 0))
    assert x > 328 and y < 740
    assert fight.step(f, 10, (433, 0)) is None
    assert fight.step(f, 17, (433, 42)) is None


def clipped_top_right(color=(255, 226, 64), *, flash=False):
    frame = scene('six_hosts')
    cv2.ellipse(frame.bgr, (1306, 456), (84, 28), 0, 0, 360, color, 10)
    frame.bgr[407:509, 1205:1362] = 0  # 技能键挡住了大半圈。
    if flash:
        frame.bgr[390:525, 1363:1438] = color
    frame.feet = None
    return frame


def test_host_recovers_down_left_instead_of_reversing_into_top_right_wall():
    battle = HostBattle()
    z = (480, 0)
    battle.last_move = 10
    battle.opened = True
    frame = clipped_top_right()
    assert battle.step(frame, 11.5, z) is None
    x, y, ms = battle.step(frame, 14.2, z)
    assert x < 180 and y > 880 and 650 < ms <= 1050
    assert battle.step(frame, 15, z) is None


@pytest.mark.parametrize('options,width', [
    ({'flash': True}, 0), ({'color': (192, 138, 33)}, 0), ({}, 10), ({}, None),
])
def test_host_wall_correction_ignores_flash_ally_or_unconfirmed_zero(options, width):
    battle = HostBattle()
    frame = clipped_top_right(**options)
    damage = (433, width) if width is not None else None
    assert battle.step(frame, 3, damage) is None
    assert battle.step(frame, 4, damage) is None


@pytest.mark.parametrize('x, sign', [(512, 1), (928, -1)])
def test_host_does_not_reverse_outwards_when_skill_dims_own_ring(x, sign):
    # 老紫战伤害停住，上一段刚向场内走，技能压暗了脚圈。
    b = HostBattle()
    b.step(scene('six_hosts'), 4, (433, 119))
    first = b.step(host_rings((164 if sign > 0 else 1276, 546)), 14, (433, 119))
    assert (first[0] - 328) * sign > 0
    f = scene('six_hosts')
    f.feet = None
    f.attack_button = True
    draw_host_stance(f, x, 546)
    f.bgr[:] = f.bgr * .66
    move = b.step(f, 24, (433, 119))
    assert (move[0] - 328) * sign > 0
    assert b.step(f, 25, (433, 119)) is None


@pytest.mark.parametrize('case', ['hidden', 'ally', 'flying', 'middle', 'flash', 'no-bar', 'two'])
def test_host_after_hit_does_not_search_backwards_without_current_direction(case):
    b = HostBattle()
    b.step(scene('six_hosts'), 4, (433, 119))
    assert b.step(host_rings((164, 546)), 14, (433, 119))[0] > 328
    f = scene('six_hosts')
    f.feet = None
    f.attack_button = True
    if case != 'hidden':
        draw_host_stance(f, 720 if case == 'middle' else 512, 546,
                         flying=case == 'flying', dark=case == 'ally')
        if case == 'two':
            draw_host_stance(f, 955, 546)
        f.bgr[:] = f.bgr * .66
    f.impact_flash = case == 'flash'
    assert b.step(f, 24, None if case == 'no-bar' else (433, 119)) is None


def test_host_short_bar_keeps_tracking_only_when_both_rings_are_visible():
    # 老紫战首次命中后占比降至 1%，橙条不足五像素。本号和首领相隔一排。
    battle = HostBattle()
    assert battle.step(scene('six_hosts'), 13, (433, 9)) is None
    target = host_rings((1142, 456), (852, 536))
    assert battle.step(target, 21, None) is None
    assert battle.step(host_rings((1142, 456)), 23, None) is None
    assert battle.step(host_rings((720, 528), (814, 536)), 24, None) is None
    x, y, ms = battle.step(target, 25, None)
    assert x < 328 and y > 826 and 440 < ms < 600
    assert battle.step(target, 26, None) is None
    assert HostBattle().step(target, 30, None) is None


def test_stalled_host_tracks_visible_target_before_turning_back():
    battle = HostBattle()
    frame = host_rings((680, 456), (1016, 444))
    assert battle.step(frame, 3, (438, 0)) is None
    x, y, duration = battle.step(frame, 9, (438, 0))
    assert x > 328 and y == 826 and 390 < duration < 700
    frame = host_rings((558, 398), (574, 676))
    x, y, duration = battle.step(frame, 15, (438, 0))
    assert abs(x - 328) < 35 and 990 < y < 1080


def grounded_duel(own=(878, 456), enemy=(503, 665), *, flying=False, rim=True):
    f = scene('six_hosts')
    f.attack_button = True
    draw_host_stance(f, *own, flying=flying)
    if enemy:
        if rim:
            cv2.ellipse(f.bgr, enemy, (96, 35), 0, 0, 360, (31, 38, 198), -1)
        cv2.ellipse(f.bgr, enemy, (56, 21), 0, 0, 360, (76, 166, 249), -1)
    return f


@pytest.mark.parametrize('own,enemy,signs', [
    ((878, 456), (503, 665), (-1, 1)), ((944, 532), (829, 611), (-1, 1)),
    ((506, 534), (253, 477), (-1, -1)), ((462, 640), (920, 454), (1, -1)),
])
def test_missed_host_realigns_to_current_colored_target_before_stall(own, enemy, signs):
    battle = missed_opener()
    battle.last_move = 6
    f = grounded_duel(own, enemy)
    assert battle.step(f, 7, (433, 0)) is None
    x, y, ms = battle.step(f, 7.5, (433, 0))
    assert (np.sign(x - 328), np.sign(y - 826)) == signs and 360 <= ms <= 1050
    assert battle.step(f, 8.6, (433, 0)) is None


@pytest.mark.parametrize('problem', ['air', 'lost', 'aligned', 'flash', 'no_rim', 'no_bar', 'hit', 'skill'])
def test_early_realignment_requires_grounded_player_miss_and_boss_ring(problem):
    battle = missed_opener()
    battle.last_move = 6
    f = grounded_duel(enemy={'lost': None, 'aligned': (907, 492), 'skill': (1279, 679)}.get(problem, (503, 665)),
                      flying=problem == 'air', rim=problem != 'no_rim')
    f.impact_flash = problem == 'flash'
    damage = {'no_bar': None, 'hit': (480, 19)}.get(problem, (480, 0))
    assert battle.step(f, 7.5, damage) is None


def test_unchanged_bright_circle_without_grounded_character_does_not_reverse():
    battle = missed_opener()
    f = grounded_duel((980, 533), None, flying=True)
    assert battle.step(f, 12, (433, 0)) is None
    assert battle.step(f, 13, (433, 0)) is None
    landed = grounded_duel((980, 533), (1150, 600))
    assert battle.step(landed, 14, (433, 0))[0] > 328


def test_in_reach_stalled_host_attacks_in_place_then_rechecks():
    frame = host_rings((615, 456), (720, 454))
    battle = HostBattle()
    battle.step(frame, 3, (438, 0))
    assert battle.step(frame, 9, (438, 0)) is None
    frame = host_rings((645, 456), (414, 454))
    assert battle.step(frame, 10, (438, 0))[0] < 328


def test_stalled_host_ignores_teammate_and_ambiguous_skill_light():
    f = scene('six_hosts')
    f.feet = None
    cv2.ellipse(f.bgr, (1180, 455), (84, 28), 0, 0, 360, (197, 150, 32), 10)
    cv2.circle(f.bgr, (1290, 610), 81, (250, 225, 50), -1)
    battle = HostBattle()
    battle.step(f, 3, (438, 0))
    assert battle.step(f, 9, (438, 0))[0] > 328


def test_host_hit_before_opening_or_an_interrupted_fight():
    f = scene('six_hosts')
    assert HostBattle().step(f, .8, (438, 31)) is None
    assert HostBattle().step(f, 26, (438, 160)) is None
    assert HostBattle().step(f, 26, None) is None


@pytest.mark.parametrize('side,expected', [
    (0, (566, 665, 1290)), (1390, (114, 649, 1570)),
])
def test_statue_knockback_requires_stalled_damage_and_same_edge(side, expected):
    f = scene('masked_man')
    f.bgr[750:783, side:side+45] = (245, 180, 24)
    fight = StatueBattle()
    assert fight.step(f, 3, (471, 35)) is None
    assert fight.step(f, 9, (471, 42)) is None  # 伤害还在上升
    assert fight.step(f, 14, None) is None
    assert fight.step(f, 15, (471, 41)) is None
    assert fight.step(f, 16, (471, 41)) == expected
    assert fight.step(f, 17, (471, 41)) is None
    assert fight.step(f, 20, (471, 45)) is None


@pytest.mark.parametrize('center, expected', [(93, (566, 665, 1290)), (1346, (114, 649, 1570))])
def test_statue_reads_side_ring_before_the_other_players_glow_at_the_bottom(center, expected):
    f = scene('masked_man')
    ring = markers()['ring']
    h, w = ring.shape
    x = center - w // 2
    f.bgr[582:582+h, x:x+w][ring > 0] = (190, 172, 48)
    other = 1370 if center < 720 else 30
    f.bgr[752:797, other:other+42] = (248, 208, 42)
    fight = StatueBattle()
    assert fight.step(f, 3, (438, 80)) is None
    assert fight.step(f, 8, (438, 80)) == expected


def isobu_landing(x, y, *, own=None, case=None, stance=False):
    frame = scene('six_hosts' if case == 'stage' else 'four_beasts')
    frame.attack_button = case != 'no-attack'
    frame.impact_flash = case == 'flash'
    frame.feet = own
    if stance:
        draw_host_stance(frame, *own, flying=case == 'airborne')
    elif own:
        cv2.ellipse(frame.bgr, own, (84, 28), 0, 0, 360, (254, 217, 22), 10)
    if case != 'claw':
        mark = markers()['isobu_claw']
        h, w = mark.shape
        frame.mask[y-h//2:y-h//2+h, x-w//2:x-w//2+w] = mark
    if case != 'arm':
        frame.hsv[y-173:y-37, x-86:x+19] = (108, 24, 168)
    if case != 'shell':
        frame.hsv[y-292:y-190, x-378:x-244] = (170, 80, 157)
    return frame


@pytest.mark.parametrize('case', ['landed', 'missing-left', 'missing-right', 'no-face', 'airborne',
                                  'expired', 'no-claw', 'no-arm', 'no-shell', 'hit', 'still', 'no-attack'])
def test_isobu_hidden_claw_waits_for_the_pan_and_rechecks_the_player(case):
    fight = TailBattle()
    first = isobu_landing(910, 580, own=(398, 689), case='claw')
    first.hsv[225:490, :810] = 0
    if case != 'missing-left':
        first.hsv[288:455, 267:369] = (170, 80, 157)
    if case != 'missing-right':
        first.hsv[288:455, 567:669] = (170, 80, 157)
    if case != 'no-face':
        first.hsv[288:455, 412:524] = (108, 24, 168)
    move = fight.step(first, 5.70, (433, 0))
    if case in ('missing-left', 'missing-right', 'no-face'):
        assert move and move[0] > 328
        return
    assert move is None
    second = isobu_landing(935 if case == 'still' else 705, 581, own=(470, 632), stance=True,
                            case=case.removeprefix('no-'))
    second.attack_button = case != 'no-attack'
    move = fight.step(second, 8.1 if case == 'expired' else 6.91, (433, 4 if case == 'hit' else 0))
    if case == 'landed':
        assert move and move[0] < 200 and move[1] < 826
    else:
        assert move is None


@pytest.mark.parametrize('case', ['landed', 'dim', 'ally', 'one-side', 'other', 'ambiguous', 'glare',
                                  'air', 'shift', 'late', 'hit', 'arrow', 'no-arm', 'no-face'])
def test_isobu_pan_rechecks_the_previous_feet_when_only_the_lower_arc_survives(case):
    b, zero = TailBattle(), (433, 0)
    first = isobu_landing(910, 580, own=(397, 692), case='claw')
    first.hsv[225:490, :810] = 0
    first.hsv[288:455, 267:369] = first.hsv[288:455, 567:669] = (170, 80, 157)
    if case != 'no-face':
        first.hsv[288:455, 412:524] = (108, 24, 168)
    b.step(first, 5.83, zero)
    f = isobu_landing(783, 580, case='arm' if case == 'no-arm' else None)
    x = 527 if case == 'shift' else 444
    if case != 'air':
        for offset in (-25, 25):
            cv2.rectangle(f.bgr, (x+offset-10, 608), (x+offset+10, 672), (177, 155, 160), -1)
    arc = markers()['ring'][27:] > 0
    for cx in (x, 696) if case == 'ambiguous' else (x,):
        area = f.hsv[694:721, cx-64:cx+64]
        area[arc] = (110 if case == 'ally' else 94, 163, 174)
        if case != 'dim':
            area[arc & (np.indices(arc.shape)[1] >= 110), 2] = 232
        if case == 'one-side':
            area[:, :64] = 0
    if case == 'other':
        f.feet = 892, 675
    if case == 'glare':
        f.hsv[685:704, x-39:x+39, 2] = 247
    if case == 'arrow':
        cv2.fillPoly(f.hsv, [np.array([(1230, 376), (1288, 412), (1230, 449), (1243, 412)])], (14, 237, 250))
    move = b.step(f, 8.3 if case == 'late' else 6.86, (433, 1) if case == 'hit' else zero)
    if case == 'landed':
        dx, dy, ms = move
        assert dx < 328 and dy < 826 and 420 <= ms <= 550
    else:
        assert move is None


@pytest.mark.parametrize('x,own', [(686, (492, 695)), (725, (552, 677)), (670, (461, 702))])
def test_isobu_lands_left_of_the_player_before_the_boss_bar_appears(x, own):
    fight = TailBattle()
    assert fight.step(isobu_landing(875, 581), 6.84, (433, 0)) is None
    dx, dy, ms = fight.step(isobu_landing(x, 594, own=own), 8.03, (433, 0))
    assert dx < 200 and 575 < dy < 826 and 380 <= ms <= 745
    assert fight.step(isobu_landing(x, 594, own=own), 9.4, (433, 0)) is None


@pytest.mark.parametrize('case', ['one', 'stage', 'no-attack', 'flash', 'claw', 'arm', 'shell',
                                  'earlier-arm', 'earlier-claw', 'earlier-shell', 'late', 'expired', 'above',
                                  'not-moving', 'away', 'missing', 'hit', 'already-left', 'no-ring', 'moved'])
def test_isobu_landing_does_not_override_normal_rejoin_from_uncertain_frames(case):
    fight = TailBattle()
    t = 19 if case == 'late' else 8
    if case != 'one':
        prev = isobu_landing({'not-moving': 688, 'away': 610}.get(case, 875), 581,
                             case=case.removeprefix('earlier-') if case.startswith('earlier-') else None)
        assert fight.step(prev, t - (2.9 if case == 'expired' else 1.2), (433, 0)) is None
    if case == 'moved':
        fight.last_move = t - .8
    own = {'already-left': (166, 695), 'no-ring': None}.get(case, (492, 695))
    frame = isobu_landing(686, 535 if case == 'above' else 594, own=own, case=case)
    move = fight.step(frame, t, {'missing': None, 'hit': (433, 43)}.get(case, (433, 0)))
    assert move is None or move[0] > 328


def defended_isobu(case=None):
    labels = ['four_beasts' if case != 'stage' else 'six_hosts']
    if case != 'hint':
        labels.append('isobu_guard')
    f = scene(*labels)
    f.attack_button = case != 'button'
    f.impact_flash = case == 'flash'
    if case != 'tip':
        x = 285 if case == 'moved' else 213
        pattern = cv2.resize(markers()['isobu_tail_tip'], (120, 141))
        f.bgr[51:192, x:x+120] = (pattern // 4 + 92)[..., None]
    x = 321 if case == 'near' else 399
    f.feet = x, 594
    color = (160, 83, 36) if case == 'ally' else (254, 217, 22)
    cv2.ellipse(f.bgr, f.feet, (84, 28), 0, 0, 360, color, 10)
    if case != 'air':
        for i in (-1, 1):
            cv2.rectangle(f.bgr, (x+i*9, 497), (x+i*25, 596), (87, 143, 217), -1)
    return f


@pytest.mark.parametrize('case', ['landed', 'hint', 'stage', 'button', 'flash', 'air', 'ally', 'tip',
                                  'moved', 'near', 'expired', 'one', 'damage', 'missing'])
def test_isobu_defense_turns_left_after_landing_only_with_the_same_visible_tail(case):
    fight = TailBattle()
    if case != 'one':
        assert fight.step(defended_isobu('air'), 14.11, (433, 0)) is None
    damage = {'damage': (433, 6), 'missing': None}.get(case, (433, 0))
    move = fight.step(defended_isobu(case), 17 if case == 'expired' else 15.17, damage)
    if case == 'landed':
        dx, dy, ms = move
        assert dx < 150 and abs(dy - 826) < 18 and 330 <= ms <= 520
        assert fight.step(defended_isobu(), 16.2, damage) is None
    else:
        assert move is None


def isobu_view(x, *, bright=False, y=610, claw=True, stage=True, shell=False, other=False, glow=False):
    labels = (['four_beasts'] if stage else []) + (['isobu_claw'] if claw else [])
    f = scene(*labels)
    f.attack_button = True
    f.bgr[750:756, 269:809] = (232, 155, 81) if shell else (20, 162, 253)
    if bright:
        cv2.ellipse(f.bgr, (x, y), (84, 28), 0, 0, 360, (254, 217, 22), 10)
    else:
        ring = markers()['ring']
        h, w = ring.shape
        for at in (x, 1330) if other else (x,):
            f.bgr[y-h//2:y+h//2, at-w//2:at+w//2][ring > 0] = (115, 106, 77)
    if glow:
        f.bgr[547:688, 864:] = (150, 133, 86)
    return f


def test_isobu_push_requires_two_sightings_after_bright_ring_and_turns_once():
    fight = TailBattle()
    share = (386, 189)
    assert fight.step(isobu_view(840, bright=True, claw=False, shell=True), 20, share) is None
    assert fight.step(isobu_view(840, bright=True, claw=False), 32, share) is None
    assert fight.step(isobu_view(989), 33, share) is None
    x, y, ms = fight.step(isobu_view(1160), 34, share)
    assert x < 100 and 780 < y < 860 and 800 <= ms <= 1050
    assert fight.step(isobu_view(1160), 35, share) is None
    assert fight.step(isobu_view(1310), 46, share) is None


@pytest.mark.parametrize('case', [
    'dark-start', 'no-start', 'shell-start', 'shell-mid', 'shell-end', 'flash', 'other-ring',
    'no-claw-mid', 'no-claw-end', 'wrong-phase', 'whiteout', 'old-mid', 'old-end', 'short',
    'backwards', 'too-far', 'other-row', 'no-attack', 'changing-hp', 'damage-grew', 'missing-row',
    'short-bar', 'fresh-hit', 'moved', 'low-alone', 'duplicate-time', 'small-first', 'small-second',
])
def test_isobu_push_rejects_unconfirmed_or_interrupted_motion(case):
    fight = TailBattle()
    share = (386, 148 if case == 'short-bar' else 189)
    start = isobu_view(840, bright=case != 'dark-start', shell=case == 'shell-start', claw=False)
    middle = isobu_view(870 if case == 'small-first' else 989, claw=case != 'no-claw-mid',
                        shell=case == 'shell-mid', stage=case != 'wrong-phase')
    end = isobu_view({'short': 1060, 'backwards': 958, 'too-far': 1280, 'small-second': 1010}.get(case, 1160),
                     y=657 if case == 'other-row' else 610, claw=case != 'no-claw-end', shell=case == 'shell-end',
                     other=case == 'other-ring', glow=case == 'whiteout')
    if case == 'changing-hp':
        end.bgr[750:756, 269:809] = (9, 109, 249)
    if case == 'flash':
        middle.impact_flash = True
    if case == 'no-attack':
        end.attack_button = False
    assert fight.step(start, 28 if case in ('fresh-hit', 'low-alone') else 20, share) is None
    if case != 'no-start':
        assert fight.step(start, 30 if case == 'old-mid' else 32, share, low_share=case == 'low-alone') is None
    assert fight.step(middle, 33, None if case == 'missing-row' else share, low_share=case == 'low-alone') is None
    if case == 'moved':
        fight.last_move = 33
    elapsed = {'old-end': 36, 'duplicate-time': 33}.get(case, 34)
    last = (386, 193) if case == 'damage-grew' else share
    assert fight.step(end, elapsed, last, low_share=case == 'low-alone') is None


def clipped_ring(f, x, *, bright=True):
    # 被击退时中心在画面最下方，只有上半圈露出，中间一小段仍是亮青色。
    ring = markers()['ring']
    h, w = ring.shape
    arc = ring[:h // 2] > 0
    area = f.bgr[-h // 2:, x:x+w]
    area[arc] = (181, 172, 60)
    if bright:
        area[arc & (np.arange(w) < 27)] = (246, 223, 85)


def test_four_tails_knockback_to_bottom_left_must_not_search_further_left():
    fight = TailBattle()
    opening = scene('four_beasts')
    opening.feet = (400, 751)
    assert fight.step(opening, 1.3, (433, 0))[0] > 328
    frame = scene('four_beasts')
    frame.feet = None
    clipped_ring(frame, 0)
    dx, dy, _ = fight.step(frame, 12.3, (480, 0))
    assert dx > 328 and dy < 826


@pytest.mark.parametrize('x', [442, 987])
def test_tail_stalled_after_hit_returns_from_bottom_toward_center(x):
    fight = TailBattle()
    frame = scene('four_beasts')
    frame.feet = None
    for offset in (-40, 40):
        cv2.ellipse(frame.bgr, (x + offset, 798), (9, 13), 0, 0, 360, (246, 223, 85), -1)
    share = (386, 189)
    assert fight.step(frame, 22, share) is None
    assert fight.step(frame, 30, share) is None
    dx, dy, _ = fight.step(frame, 32, share)
    assert (dx - 328) * (724 - x) > 0 and dy < 740
    assert fight.step(frame, 33, share) is None


@pytest.mark.parametrize('case', ['progress', 'missing', 'one-end', 'flash', 'both-sides'])
def test_tail_after_hit_does_not_return_on_ambiguous_or_changing_status(case):
    fight = TailBattle()
    frame = scene('four_beasts')
    frame.feet = None
    color = (246, 223, 85)
    cv2.ellipse(frame.bgr, (402, 798), (9, 13), 0, 0, 360, color, -1)
    if case != 'one-end':
        cv2.ellipse(frame.bgr, (482, 798), (9, 13), 0, 0, 360, color, -1)
    if case == 'flash':
        frame.bgr[787:805, 402:482] = color
    if case == 'both-sides':
        frame.bgr[778:, 860:980] = frame.bgr[778:, 385:505]
    assert fight.step(frame, 22, (386, 189)) is None
    share = {'progress': (386, 196), 'missing': None}.get(case, (386, 189))
    move = fight.step(frame, 32, share)
    assert move is None or move[1] >= 826


@pytest.mark.parametrize('case', ['both-ends', 'one-end', 'dark', 'flash', 'higher', 'unknown', 'hit', 'other-ring'])
def test_tail_clipped_left_ring_needs_two_bright_ends_and_zero_damage(case):
    fight = TailBattle()
    opening = scene('four_beasts')
    opening.feet = (509, 751)
    assert fight.step(opening, 1.2, (433, 0))[0] > 328
    frame = scene('four_beasts')
    frame.feet = None
    y = 758 if case == 'higher' else 798
    color = (175, 133, 40) if case == 'dark' else (246, 223, 85)
    cv2.ellipse(frame.bgr, (107, y), (9, 13), -30, 0, 360, color, -1)
    if case != 'one-end':
        cv2.ellipse(frame.bgr, (26, y), (9, 13), 30, 0, 360, color, -1)
    if case == 'flash':
        frame.bgr[787:805, 25:110] = color
    if case == 'other-ring':
        clipped_ring(frame, 880)
    damage = {'unknown': None, 'hit': (433, 35)}.get(case, (480, 0))
    move = fight.step(frame, 12.3, damage)
    if case == 'both-ends':
        assert move[0] > 328 and move[1] < 826
    else:
        assert not move or move[0] < 328


@pytest.mark.parametrize('x,side', [(324, 1), (880, -1)])
def test_tail_tracks_the_half_ring_above_the_health_bar_when_opener_missed(x, side):
    fight = TailBattle()
    opening = scene('four_beasts')
    opening.feet = (x + 64, 751)
    assert (fight.step(opening, 1.2, (433, 0))[0] - 328) * side > 0
    frame = scene('four_beasts')
    frame.feet = None
    clipped_ring(frame, x)
    dx, dy, _ = fight.step(frame, 10, (480, 0))
    assert (dx - 328) * side > 0 and dy < 740
    assert fight.step(frame, 11, (480, 0)) is None
    assert fight.step(frame, 15, (480, 16)) is None


@pytest.mark.parametrize('case,x', [
    ('dark', 324), ('both', 324), ('buttons', 1250), ('unknown', 324), ('hit', 324),
    ('dark', 0), ('both', 0), ('unknown', 0), ('hit', 0),
])
def test_tail_does_not_steer_by_uncertain_half_ring_or_unconfirmed_zero(case, x):
    fight = TailBattle()
    f = scene('four_beasts')
    f.feet = None
    clipped_ring(f, x, bright=case != 'dark')
    if case == 'both':
        clipped_ring(f, 880)
    damage = {'hit': (433, 25), 'unknown': None}.get(case, (433, 0))
    assert fight.step(f, 6, damage) is None


def trunk_scene(side=None, *, width=14, green=80, title=True):
    f = scene('masked_man', *(['statue_trunk_bar'] if title else []))
    f.feet = None
    for y, length in zip((386, 433, 480), (189, 121, width)):
        f.bgr[y+27:y+34, 32:32+length] = (18, 83, 224)
    f.bgr[749:757, 284:755] = (17, green, 246)
    if side in ('left', 'both'):
        ring = markers()['ring']
        h, w = ring.shape
        f.bgr[736:736+h, 77:77+w][ring > 0] = (114, 100, 47)
    if side in ('right', 'both', 'partial', 'ally'):
        # 右侧普攻键外的上弧及其左下方露出的下弧。
        cv2.ellipse(f.bgr, (1404, 652), (8, 8), 0, 0, 360,
                    (171, 99, 35) if side == 'ally' else (164, 150, 69), -1)
        if side != 'partial':
            cv2.ellipse(f.bgr, (1380, 677), (14, 5), 0, 0, 360, (109, 102, 56), -1)
    return f


@pytest.mark.parametrize('side,x', [('left', 566), ('right', 114)])
def test_low_share_after_hit_checks_trunk_health_and_covered_player_ring(side, x):
    fight = SquadBattle(140, phase=3)
    assert fight.step(trunk_scene(width=116), 3, (480, 116)) is None
    assert fight.step(trunk_scene(width=49), 8, (480, 49)) is None
    assert fight.step(trunk_scene(width=17), 10, (480, 17)) is None
    move = fight.step(trunk_scene(side, green=125), 12, (480, 14))
    assert fight.damage_watch.active and move[0] == x and move[1] < 826
    assert fight.step(trunk_scene(side, green=148), 13, (480, 14)) is None


@pytest.mark.parametrize('case', ['partial', 'ally', 'both', 'flash', 'center', 'unreadable',
                                  'no-health-change', 'different-target', 'gaining', 'burst', 'ordinary'])
def test_share_alone_never_triggers_a_trunk_turn(case):
    fight = SquadBattle(140, phase=3)
    start = 110 if case in ('burst', 'ordinary') else 15
    assert fight.step(trunk_scene(width=start), 8, (480, start)) is None
    width = {'ordinary': 98, 'gaining': 30}.get(case, 14)
    f = trunk_scene(case if case in ('partial', 'ally', 'both') else 'right', width=width,
                    green=80 if case == 'no-health-change' else 125, title=case != 'different-target')
    if case == 'flash':
        f.bgr[610:702, 1360:] = (210, 195, 80)
    if case == 'center':
        f.feet = (710, 578)
    bar = None if case == 'unreadable' else (480, width)
    assert fight.step(f, 12, bar) is None


def covered_trunk_ring(*, y=547, green=127, case=None):
    f = trunk_scene(green=green, title=case != 'mask')
    f.attack_button = case != 'hidden'
    f.impact_flash = case == 'flash'
    ring = markers()['ring']
    h, w = ring.shape
    color = (151, 129, 54) if case == 'dim' else (242, 216, 51)
    f.bgr[y-h//2:y+h//2, 1356-w//2:1356+w//2][ring > 0] = color
    f.bgr[455:598, 1200:1330] = 0
    # 右边的特效会扩大整片蓝色的外接框，必须单独核对技能键右下方的弧。
    f.bgr[493:498, 1380:1390] = color
    if case == 'center':
        f.feet = (680, 526)
    if case == 'glare':
        f.bgr[508:574, 1350:] = color
    if case == 'bottom':
        clipped_ring(f, 800)
    if case == 'button':
        f.bgr[498:598, 1330:] = 0
        cv2.circle(f.bgr, (1292, 485), 52, color, -1)
    return f


def test_trunk_rechecks_the_arc_beside_the_ultimate_before_returning_horizontally():
    fight = StatueBattle()
    assert fight.step(trunk_scene(), 1, (480, 43)) is None
    assert fight.step(covered_trunk_ring(), 8, (480, 34), low_share=True) is None
    move = fight.step(covered_trunk_ring(y=538), 9.2, (480, 34), low_share=True)
    assert move and move[0] < 100 and 780 <= move[1] <= 826 and 850 <= move[2] <= 1050
    assert fight.step(covered_trunk_ring(), 10, (480, 30), low_share=True) is None


@pytest.mark.parametrize('case', ['dim', 'button', 'center', 'bottom', 'hidden', 'flash', 'glare',
                                  'mask', 'shifted', 'late', 'still', 'gaining', 'ordinary', 'missing'])
def test_trunk_ultimate_arc_needs_two_consistent_sightings_and_stalled_damage(case):
    fight = StatueBattle()
    fight.step(trunk_scene(), 1, (480, 43))
    green = 80 if case == 'still' else 127
    assert fight.step(covered_trunk_ring(green=green), 8, (480, 34), low_share=True) is None
    f = covered_trunk_ring(y=525 if case == 'shifted' else 545, green=green, case=case)
    bar = None if case == 'missing' else (480, 39 if case == 'gaining' else 33)
    assert fight.step(f, 12 if case == 'late' else 9.2, bar, low_share=case != 'ordinary') is None


def lower_trunk(x, y=662, *, case=None, green=142):
    f = trunk_scene(green=green, title=case != 'mask')
    f.attack_button = case != 'hidden'
    f.impact_flash = case == 'flash'
    if y >= 770:
        clipped_ring(f, x-64, bright=case != 'dark')
        if case == 'other':
            clipped_ring(f, 380)
    else:
        ring = markers()['ring']
        h, w = ring.shape
        color = (185, 121, 52) if case == 'dark' else (245, 215, 47)
        f.bgr[y-h//2:y+h//2, x-w//2:x+w//2][ring > 0] = color
        f.feet = x, y
        if case == 'other':
            f.bgr[473:473+h, 668:668+w][ring > 0] = color
    return f


@pytest.mark.parametrize('x', [466, 974])
def test_trunk_rechecks_a_low_lane_after_leaving_the_wall(x):
    fight = StatueBattle()
    assert fight.step(trunk_scene(), 2, (433, 41)) is None
    dx, dy, ms = fight.step(lower_trunk(x), 10, (433, 14), low_share=True)
    assert (dx - 328) * (720 - x) > 0 and dy < 675 and 465 < ms < 795
    assert fight.step(lower_trunk(x), 12.3, (433, 12), low_share=True) is None


@pytest.mark.parametrize('case', ['mask', 'hidden', 'flash', 'dark', 'other', 'middle', 'high', 'recent',
                                  'no_change', 'good', 'unknown', 'rising'])
def test_trunk_lane_rejoin_does_not_follow_damage_share_alone(case):
    fight = StatueBattle()
    assert fight.step(trunk_scene(), 2, (433, 41)) is None
    f = lower_trunk(721 if case == 'middle' else 466, 512 if case == 'high' else 662,
                    case=case, green=80 if case == 'no_change' else 142)
    damage = {'unknown': None, 'rising': (433, 58)}.get(case, (433, 14))
    assert fight.step(f, 7 if case == 'recent' else 10, damage, low_share=case != 'good') is None


@pytest.mark.parametrize('case', [None, 'flash', 'dark', 'other', 'mask', 'shift', 'stale', 'good',
                                  'hidden', 'unknown', 'rising'])
def test_trunk_clipped_feet_need_matching_positions_and_an_active_trunk(case):
    fight = StatueBattle()
    assert fight.step(trunk_scene(), 2, (433, 41)) is None
    assert fight.step(lower_trunk(1048, 798), 10, (433, 24), low_share=True) is None
    f = lower_trunk(896 if case == 'shift' else 1040, 799, case=case, green=160)
    damage = {'unknown': None, 'rising': (433, 29)}.get(case, (433, 23))
    move = fight.step(f, 13.7 if case == 'stale' else 11.3, damage, low_share=case != 'good')
    if case is None:
        assert move[:2] == (328, 566) and 775 <= move[2] <= 965
    else:
        assert move is None


def split_trunk_feet(x=255, *, green=127, case=None):
    f = trunk_scene(green=green, title=case != 'missing')
    f.attack_button = case != 'no_buttons'
    color = (191, 136, 45) if case == 'ally' else (239, 215, 45)
    for dx in (-48, 48):
        if case == 'single' and dx > 0:
            continue
        y = 774 if case == 'heights' and dx > 0 else 795
        cv2.ellipse(f.bgr, (x+dx, y), (5, 9), 0, 0, 360, color, -1)
    if case == 'storm':
        f.bgr[767:797, 125:230] = color
    if case == 'left_light':
        f.bgr[621:683, 124:128] = color
    if case == 'right_light':
        f.bgr[730:740, 1275:1295] = color
    if case == 'central':
        f.feet = 538, 504
    if case == 'impact':
        f.impact_flash = True
    if case == 'extra':
        cv2.ellipse(f.bgr, (x+121, 795), (5, 9), 0, 0, 360, color, -1)
    return f


@pytest.mark.parametrize('x1,x2', [(296, 263), (82, 114)])
@pytest.mark.parametrize('gap', [False, True])
def test_trunk_can_confirm_two_bottom_arcs_after_being_knocked_back(x1, x2, gap):
    fight = StatueBattle()
    assert fight.step(trunk_scene(), 1, (480, 42)) is None
    assert fight.step(split_trunk_feet(x1), 6, (480, 29), low_share=True) is None
    assert fight.trunk_arc == (x1, 6)
    if gap:
        flash = trunk_scene(title=False)
        flash.attack_button = True
        assert fight.step(flash, 7, (480, 28), low_share=True) is None
        assert fight.trunk_arc == (x1, 6)
    move = fight.step(split_trunk_feet(x2), 8.2, (480, 27), low_share=True)
    assert move == (566, 665, 1290) and fight.trunk_arc is None
    assert fight.step(split_trunk_feet(x2), 9.5, (480, 26), low_share=True) is None
    assert fight.trunk_arc is None


@pytest.mark.parametrize('case', ['single', 'ally', 'extra', 'heights', 'storm', 'central', 'left_light',
                                  'right_light', 'no_buttons', 'impact', 'missing', 'stale', 'distant',
                                  'no_health_change', 'recovering', 'no_low', 'unknown', 'away'])
def test_trunk_bottom_arcs_cannot_override_missing_or_conflicting_evidence(case):
    fight = StatueBattle()
    assert fight.step(trunk_scene(), 1, (480, 45)) is None
    green = 80 if case == 'no_health_change' else 127
    assert fight.step(split_trunk_feet(264, green=green), 6, (480, 30), low_share=True) is None
    last = split_trunk_feet({'distant': 115, 'away': 295}.get(case, 255), green=green, case=case)
    bar = None if case == 'unknown' else (480, 39 if case == 'recovering' else 28)
    assert fight.step(last, 9.3 if case == 'stale' else 7.2, bar, low_share=case != 'no_low') is None


@pytest.mark.parametrize('case', ['left_light', 'right_light', 'central', 'impact', 'no_buttons'])
def test_trunk_does_not_link_bottom_arcs_across_a_contradictory_middle_frame(case):
    fight = StatueBattle()
    fight.step(trunk_scene(), 1, (480, 36))
    assert fight.step(split_trunk_feet(), 5, (480, 30), low_share=True) is None
    assert fight.trunk_arc
    assert fight.step(split_trunk_feet(case=case), 6, (480, 29), low_share=True) is None
    assert fight.trunk_arc is None
    assert fight.step(split_trunk_feet(), 7.2, (480, 28), low_share=True) is None


@pytest.mark.parametrize('dy', [-3, 0, 3])
def test_trunk_retains_a_thin_compressed_arc_when_its_other_half_is_clear(dy):
    fight = StatueBattle()
    fight.step(trunk_scene(), 1, (480, 35))
    assert fight.step(split_trunk_feet(83), 5, (480, 22), low_share=True) is None
    f = trunk_scene(green=140)
    f.attack_button = True
    f.bgr[768+dy:774+dy, 65:81] = (245, 215, 58)
    f.bgr[770+dy:783+dy, 151:165] = (245, 215, 58)
    assert fight.step(f, 7.2, (480, 20), low_share=True) == (566, 665, 1290)


def test_disabled_statue_clears_old_corner_and_share_before_white_mask(monkeypatch):
    fight = SquadBattle(140, phase=3)
    assert fight.step(trunk_scene(width=25), 7, (480, 25)) is None
    right = trunk_scene(width=21)
    clipped_ring(right, 1301)
    assert fight.step(right, 11, (480, 21)) is None
    assert fight.damage_watch.active and fight.strategy.corner == ('right', 11)
    exhausted = trunk_scene('right', width=19, green=161)
    exhausted.mask[:260] = scene('masked_man', 'statue_exhausted').mask[:260]
    monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda f: 'left')
    fight.strategy.pursuit.side = 'left'
    fight.strategy.pursuit.last_seen = 12
    assert fight.step(exhausted, 13, (480, 19)) == 'wait'
    assert not fight.damage_watch.active and fight.strategy.trunk_bar is None
    assert fight.strategy.corner is None and fight.strategy.pursuit.side is None
    assert fight.step(exhausted, 14, (480, 19)) == 'wait'
    assert fight.step(trunk_scene(title=False), 15, (480, 18)) is None
    assert not fight.damage_watch.active


def white_mask_scene(own=(1353, 573), target=(595, 633), *, case=None):
    labels = ['masked_man']
    if case != 'label':
        labels.append('white_mask_bar')
    if case == 'exhausted':
        labels.append('statue_exhausted')
    image = scene(*labels).bgr
    if own:
        x, y = own
        image[y-27:y+27, x-64:x+64][markers()['ring'] > 0] = (
            (189, 128, 41) if case == 'teammate' else (246, 223, 85))
    if target:
        for x, y in ([target, (940, 548)] if case == 'two' else [target]):
            rim = (41, 60, 189) if case != 'rim' else (86, 170, 218)
            cv2.ellipse(image, (x, y), (76, 28), 0, 0, 360, rim, -1)
            if case != 'core':
                cv2.ellipse(image, (x, y), (36, 22), 0, 0, 360, (86, 170, 218), -1)
    for row, width in ((386, 189), (433, 158), (480, 40)):
        image[row+27:row+34, 32:32+width] = (18, 83, 224)
    return BeastFrame(image)


@pytest.mark.parametrize('own,target', [((1353, 573), (595, 633)), ((90, 633), (830, 565))])
def test_white_mask_low_share_uses_both_current_rings_to_rejoin(own, target):
    battle = SquadBattle(140, phase=3)
    start = white_mask_scene(own=None, target=None)
    assert battle.step(start, 1, (480, 42)) is None
    assert battle.step(start, 4.3, (480, 40)) is None
    f = white_mask_scene(own, target)
    x, y, ms = battle.step(f, 6.1, (480, 40))
    assert battle.damage_watch.active
    assert (x - 328) * (target[0] - own[0]) > 0 and (y - 826) * (target[1] - own[1]) > 0
    assert 800 <= ms <= 1050
    assert battle.step(f, 8.6, (480, 39)) is None


@pytest.mark.parametrize('case', ['label', 'teammate', 'two', 'rim', 'core', 'center', 'close', 'header',
                                  'unreadable', 'arrow', 'gaining', 'cooldown', 'normal', 'exhausted'])
def test_white_mask_cannot_chase_incomplete_or_conflicting_evidence(case, monkeypatch):
    battle = StatueBattle()
    assert battle.step(white_mask_scene(own=None), 1, (480, 41)) is None
    if case == 'arrow':
        monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda _: 'right')
    f = white_mask_scene((710, 573) if case == 'center' else (1353, 573),
                         (1063, 565) if case == 'close' else (595, 633), case=case)
    if case == 'header':
        f.mask[:65] = 0
    damage = {'unreadable': None, 'gaining': (480, 44)}.get(case, (480, 40))
    action = battle.step(f, 5.9 if case == 'cooldown' else 9, damage, low_share=case != 'normal')
    assert action == ('wait' if case == 'exhausted' else None)


@pytest.mark.parametrize('widths,should_turn', [
    ((37, 38, 37), True), ((37, 38, 38), True),
    ((37, 38, 39), False), ((37, 39, 37), False),
])
def test_statue_low_share_distinguishes_one_pixel_jitter_from_accumulated_gain(widths, should_turn):
    battle = StatueBattle()
    right = scene('masked_man')
    clipped_ring(right, 1301)
    assert battle.step(scene('masked_man'), 1, (480, widths[0]), low_share=True) is None
    assert battle.step(right, 5.6, (480, widths[1]), low_share=True) is None
    result = battle.step(right, 6.7, (480, widths[2]), low_share=True)
    assert result == ((114, 649, 1570) if should_turn else None)


@pytest.mark.parametrize('case', ['competing', 'full_screen'])
def test_white_mask_needs_one_current_player_ring(case):
    image = white_mask_scene().bgr
    if case == 'competing':
        image[:, :220] = white_mask_scene(own=(90, 580)).bgr[:, :220]
    else:
        image[445:505, 264:998] = (246, 223, 85)
    battle = StatueBattle()
    battle.step(scene('masked_man'), 1, (480, 41))
    assert battle.step(BeastFrame(image), 7, (480, 40), low_share=True) is None


def test_non_low_statue_still_treats_small_gain_as_progress():
    f = scene('masked_man')
    clipped_ring(f, 1301)
    battle = StatueBattle()
    assert battle.step(f, 3, (433, 80)) is None
    assert battle.step(f, 7.2, (433, 81)) is None
    assert battle.step(f, 8.7, (433, 80)) is None
    assert battle.last_progress == 7.2


def test_visible_player_in_field_overrides_false_right_corner_during_low_damage():
    fight = SquadBattle(140, phase=3)
    assert fight.step(trunk_scene(width=30), 4, (480, 30)) is None
    for t in [8, 11]:
        f = trunk_scene(width=25)
        clipped_ring(f, 1301)
        f.feet = (470, 647)
        cv2.ellipse(f.bgr, f.feet, (69, 21), 0, 0, 360, (245, 220, 80), 6)
        assert fight.step(f, t, (480, 25)) is None
        assert fight.damage_watch.active and fight.strategy.corner is None


def test_declining_share_rechecks_host_alignment_despite_changing_bar_width():
    fight = SquadBattle(140, phase=1)
    for t, width in [(4, 49), (6, 38), (8, 25)]:
        f = airborne_host('dim')
        f.bgr[413:420, 32:221] = (18, 83, 224)
        f.bgr[460:467, 32:162] = (18, 83, 224)
        move = fight.step(f, t, (480, width))
        if t < 8:
            assert move is None
    assert move[0] > 510 and move[1] < 826


@pytest.mark.parametrize('x,expected', [(11, (566, 665, 1290)), (1301, (114, 649, 1570))])
def test_statue_recovers_after_two_clipped_rings_on_stalled_damage(x, expected):
    f = scene('masked_man')
    clipped_ring(f, x)
    fight = StatueBattle()
    assert fight.step(scene('masked_man'), 3, (438, 91)) is None
    assert fight.step(f, 9, (438, 88)) is None
    assert fight.step(f, 10, (438, 86)) == expected
    assert fight.step(f, 11, (438, 86)) is None


def mask_bottom_arc(x=10, y=771, width=55, *, teammate=False, label='white_mask_bar'):
    f = scene('masked_man', label)
    arc = markers()['ring'][:27, :width]
    f.hsv[y:y+27, x:x+width][arc > 0] = (110 if teammate else 94, 140, 236)
    return f


def mask_first_contact():
    b = StatueBattle()
    assert b.step(scene('masked_man'), 2, (433, 62)) is None
    assert b.step(mask_bottom_arc(), 10, (433, 36), low_share=True) is None
    assert b.mask_arc
    return b


@pytest.mark.parametrize('case', ['same', 'ally', 'far', 'late', 'right', 'flash', 'gain', 'trunk', 'center',
                                  'faint', 'missing'])
def test_white_mask_rechecks_a_clipped_arc_immediately_after_a_clear_corner(case):
    battle = StatueBattle()
    assert battle.step(scene('masked_man'), 2, (433, 72)) is None
    start = mask_bottom_arc(x=15, y=772, label='statue_trunk_bar' if case == 'trunk' else 'white_mask_bar')
    assert battle.step(start, 10, (433, 72)) is None
    f = mask_bottom_arc(x=76 if case == 'far' else 65, y=756,
                        width=20 if case == 'faint' else 23, teammate=case == 'ally')
    if case == 'right':
        f.hsv[764:775, 1360:1410] = (94, 140, 236)
    elif case == 'flash':
        f.impact_flash = True
    elif case == 'center':
        cv2.ellipse(f.hsv, (650, 568), (84, 28), 0, 0, 360, (92, 110, 238), 11)
    damage = {'missing': None, 'gain': (433, 75)}.get(case, (433, 72))
    move = battle.step(f, 12.8 if case == 'late' else 11.08, damage)
    assert move == ((566, 665, 1290) if case == 'same' else None)


@pytest.mark.parametrize('x,y', [(10, 771), (31, 764), (2, 782)])
@pytest.mark.parametrize('width', [20, 21, 23])
def test_mask_rechecks_a_partial_lower_arc_between_clear_observations(x, y, width):
    b = mask_first_contact()
    for t, size in [(11, 0), (12, 0), (13.5, width), (14.6, 0), (15.7, 0)]:
        assert b.step(mask_bottom_arc(x, y, size), t, (433, 34), low_share=True) is None
    assert b.mask_arc[1] == 13.5
    assert b.step(mask_bottom_arc(), 16.9, (433, 35), low_share=True) == (566, 665, 1290)
    assert b.step(mask_bottom_arc(), 18, (433, 35), low_share=True) is None
    assert b.mask_arc is None


@pytest.mark.parametrize('case', ['no_midpoint', 'midpoint_only', 'ally', 'other_corner', 'center',
                                  'flash', 'interrupted', 'no_share', 'gain', 'arrow', 'shift', 'no_end',
                                  'timeout', 'no_bar', 'target', 'no_player'])
def test_mask_does_not_join_different_targets_players_or_stale_arcs(case, monkeypatch):
    b = mask_first_contact()
    f = mask_bottom_arc(x=68 if case == 'shift' else 10, width=0 if case == 'no_midpoint' else 22,
                        teammate=case == 'ally', label='statue_trunk_bar' if case == 'target' else 'white_mask_bar')
    if case == 'other_corner':
        f.hsv[764:775, 1360:1410] = (94, 140, 236)
    elif case == 'center':
        cv2.ellipse(f.hsv, (650, 568), (84, 28), 0, 0, 360, (92, 110, 238), 11)
    elif case == 'arrow':
        monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda _: 'left')
    elif case == 'flash':
        f.impact_flash = True
    elif case == 'interrupted':
        f = scene('masked_man', 'statue_exhausted')
    d = {'no_bar': None, 'gain': (433, 42)}.get(case, (433, 34))
    move = b.step(f, 13.2, d, low_share=case != 'no_share')
    assert move == ('wait' if case == 'interrupted' else None)
    if case == 'arrow':
        monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda _: None)
    end = mask_bottom_arc(width=22 if case == 'midpoint_only' else 55, teammate=case == 'no_player')
    if case == 'no_end':
        end = scene('masked_man', 'white_mask_bar')
    assert b.step(end, 18 if case == 'timeout' else 16.4, (433, 34), low_share=True) is None


def test_statue_does_not_combine_two_corner_sightings_after_a_long_gap():
    right = scene('masked_man')
    clipped_ring(right, 1301)
    fight = StatueBattle()
    assert fight.step(right, 2, (480, 50)) is None
    assert fight.step(right, 10, (480, 41)) is None
    assert fight.step(right, 11, (480, 40)) == (114, 649, 1570)


def test_statue_rechecks_the_same_edge_after_one_dim_frame():
    right = scene('masked_man')
    clipped_ring(right, 1301)
    fight = StatueBattle()
    assert fight.step(scene('masked_man'), 2, (438, 91)) is None
    assert fight.step(right, 9, (438, 64)) is None
    assert fight.step(scene('masked_man'), 10.08, (438, 63)) is None
    assert fight.step(right, 11.17, (438, 62)) == (114, 649, 1570)
    assert fight.step(right, 12, (438, 62)) is None


@pytest.mark.parametrize('gap', ['two', 'stale', 'opposite', 'damage', 'unknown', 'stage', 'center'])
def test_statue_does_not_steer_on_stale_or_conflicting_edge_evidence(gap):
    right, left, dim = [scene('masked_man') for _ in range(3)]
    clipped_ring(right, 1301)
    clipped_ring(left, 11)
    fight = StatueBattle()
    assert fight.step(dim, 2, (438, 91)) is None
    assert fight.step(right, 9, (438, 64)) is None
    middle = {'opposite': left, 'stage': scene('six_hosts')}.get(gap, dim)
    if gap == 'center':
        middle.__dict__['feet'] = (712, 640)
    damage = {'unknown': None, 'damage': (438, 71)}.get(gap, (438, 63))
    assert fight.step(middle, 10, damage) is None
    if gap == 'two':
        assert fight.step(dim, 10.5, damage) is None
    assert fight.step(right, 12.5 if gap == 'stale' else 11.2, (438, 62)) is None


@pytest.mark.parametrize('case', ['fading', 'alone', 'stale', 'ally', 'center', 'progress', 'opposite', 'unknown'])
def test_statue_only_uses_dim_lower_left_arc_to_confirm_a_recent_bright_ring(case):
    initial, first, dim = [scene('masked_man') for _ in range(3)]
    clipped_ring(first, 11)
    ring = markers()['ring']
    h, w = ring.shape
    dim.bgr[750:750+h, 16:16+w][ring > 0] = (180, 114, 40) if case == 'ally' else (172, 155, 62)
    if case == 'center':
        dim.feet = (710, 580)
    if case == 'opposite':
        clipped_ring(dim, 1301)
    fight = StatueBattle()
    assert fight.step(initial, 1, (433, 13)) is None
    assert fight.step(dim if case == 'alone' else first, 6, (433, 12)) is None
    damage = None if case == 'unknown' else (433, 15 if case == 'progress' else 10)
    action = fight.step(dim, 10 if case == 'stale' else 8, damage)
    if case == 'fading':
        assert action == (566, 665, 1290)
        assert fight.step(dim, 9, damage) is None
    else:
        assert action is None


def right_wall_arc(color=(247, 220, 76)):
    f = scene('masked_man')
    cv2.ellipse(f.bgr, (1350, 547), (58, 17), 0, -65, 65, color, 8)
    f.bgr[455:596, 1216:1377] = 0
    return f


def test_statue_returns_from_right_wall_when_only_the_arc_outside_a_skill_is_visible():
    fight = StatueBattle()
    f = right_wall_arc()
    assert fight.step(scene('masked_man'), 1, (433, 26)) is None
    assert fight.step(f, 8, (433, 13)) is None
    assert fight.step(f, 9, (433, 10)) == (114, 649, 1570)
    assert fight.step(f, 10, (433, 10)) is None


@pytest.mark.parametrize('case', ['behind-button', 'dark', 'flash', 'center', 'progress', 'shifted'])
def test_statue_checks_arc_between_attack_and_skill_after_knockback(case):
    frame = scene('masked_man')
    frame.feet = (700, 557) if case == 'center' else None
    color = (166, 137, 42) if case == 'dark' else (247, 223, 85)
    y = 646 if case == 'shifted' else 688
    cv2.ellipse(frame.bgr, (1218, y), (37, 14), 0, 118, 242, color, 5)
    if case == 'flash':
        frame.bgr[662:721, 1158:1200] = color
    fight = StatueBattle()
    assert fight.step(scene('masked_man'), 1, (433, 124)) is None
    assert fight.step(frame, 8, (433, 118)) is None
    move = fight.step(frame, 9, (433, 120 if case == 'progress' else 116))
    assert move == ((114, 649, 1570) if case == 'behind-button' else None)


@pytest.mark.parametrize('case', ['dim', 'flash', 'both', 'progress'])
def test_statue_requires_an_unambiguous_right_edge_and_stalled_damage(case):
    f = right_wall_arc((172, 146, 46)) if case == 'dim' else right_wall_arc()
    if case == 'flash':
        f.bgr[469:611, 1378:] = (250, 220, 40)
    if case == 'both':
        clipped_ring(f, 11)
    fight = StatueBattle()
    assert fight.step(f, 1, (433, 10)) is None
    assert fight.step(f, 8, (433, 11 if case == 'progress' else 10)) is None


def test_statue_rejects_dark_or_ambiguous_clipped_rings_and_skill_glow():
    dark, both, button = [scene('masked_man') for _ in range(3)]
    clipped_ring(dark, 11, bright=False)
    clipped_ring(both, 11)
    clipped_ring(both, 1301)
    ring = markers()['ring']
    h, w = ring.shape
    button.bgr[549:549+h, 1241:1241+w][ring > 0] = (235, 204, 57)
    for frame in (dark, both, button):
        fight = StatueBattle()
        assert fight.step(frame, 2, (438, 80)) is None
        assert fight.step(frame, 8, (438, 80)) is None


@pytest.mark.parametrize('center', [130, 1310])
@pytest.mark.parametrize('key', ['ring', 'glow'])
@pytest.mark.parametrize('case', ['storm', 'teammate', 'mixed', 'dim_player'])
def test_low_share_uses_color_on_the_arc_before_treating_blue_effects_as_player(center, key, case):
    fight = SquadBattle(140, phase=3)
    assert fight.step(trunk_scene(width=13, title=False), 3, (480, 13)) is None
    shape = markers()[key]
    h, w = shape.shape
    colors = {'storm': (252, 241, 201), 'teammate': (181, 132, 62),
              'mixed': (181, 132, 62), 'dim_player': (170, 153, 72)}
    for t, width in [(7, 12), (9, 13)]:
        f = trunk_scene(width=width, title=False)
        patch = f.bgr[616:616+h, center-w//2:center+w//2]
        patch[shape > 0] = colors[case]
        if case == 'mixed':
            # 队友圈上少量青光，弧线以外还有一片技能的高饱和青色。
            patch[(shape > 0) & (np.arange(w) < w//5)] = (239, 210, 88)
            patch[h//2-4:h//2+4, w//2-26:w//2+26] = (239, 210, 88)
        move = fight.step(f, t, (480, width))
        assert fight.damage_watch.active
        if case != 'dim_player':
            assert move is None and fight.strategy.corner is None
        elif t == 7:
            assert move is None and fight.strategy.corner is not None
        else:
            assert move == ((566, 665, 1290) if center < 720 else (114, 649, 1570))


def test_statue_ignores_dark_teammate_and_ambiguous_side_rings():
    f = scene('masked_man')
    f.bgr[748:798, 1370:1412] = (208, 131, 48)
    both = scene('masked_man')
    ring = markers()['ring']
    h, w = ring.shape
    for x in (8, 1440-w-8):
        both.bgr[589:589+h, x:x+w][ring > 0] = (235, 204, 57)
    for frame in (f, both):
        fight = StatueBattle()
        assert fight.step(frame, 2, (438, 80)) is None
        assert fight.step(frame, 8, (438, 80)) is None


def test_statue_ignore_both_edges_opposite_sides_and_unconfirmed_target():
    fight = StatueBattle()
    left, right, both, other = (scene('masked_man'), scene('masked_man'),
                                scene('masked_man'), scene('six_hosts'))
    for frame in (left, both, other):
        frame.bgr[760:797, 18:64] = (255, 194, 17)
    for frame in (right, both):
        frame.bgr[760:797, 1370:1410] = (255, 194, 17)
    for t, frame in enumerate([left, right, both, both, other, other, left, right, left]):
        assert fight.step(frame, t * 3, (487, 36)) is None


def target_map(phase, *labels, alive=()):
    header = ('beast_hosts_header', 'beast_tails_header', 'beast_statue_header')[phase - 1]
    f = scene('phase_time', 'phase_' + str(phase), header, *labels)
    for x in alive:
        f.bgr[18:58, x - 15:x + 15] = (27, 119, 190)
    return f


def back_scene(target='left', *, ring='bright', bar=True, stage='masked_man', shift=0):
    names = [stage]
    if bar:
        names.append('statue_back_bar')
    image = scene(*names).bgr
    if target:
        key = 'statue_back_' + target
        x, y = ORIGINS[key]
        mark = markers()[key]
        h, w = mark.shape
        image[y:y+h, x+shift:x+shift+w] = mark[..., None] * 255
    if ring:
        colors = {'dim': (173, 141, 36), 'ally': (197, 150, 32)}
        color = colors.get(ring, (255, 216, 60))
        cv2.ellipse(image, (1225, 525), (43, 17), 0, 0, 360, color, 6)
        image[460:527, 1223:] = 0
        image[527:592, 1250:] = 0
        image[524:590, 1100:1195] = 0
        if ring == 'upper':
            image[530:560] = 0
        if ring == 'lower':
            image[495:528] = 0
        if ring == 'flash':
            image[502:565, 1173:1255] = color
        if ring == 'second':
            cv2.ellipse(image, (660, 568), (84, 28), 0, 0, 360, color, 9)
    f = Frame(image)
    f.attack_button = True
    return f


def opening_back(target='left', x=399, *, ally=False):
    f = back_scene(target, ring=None, bar=False)
    if x is not None:
        color = (176, 90, 20) if ally else (255, 225, 74)
        cv2.ellipse(f.bgr, (x, 523), (84, 28), 0, 0, 360, color, 10)
    return f


@pytest.mark.parametrize('target,x,direction', [('left', 399, -1), ('right', 1020, 1), ('center', 1027, -1),
                                                ('center', 395, 1), ('left', 306, 0), ('center', 727, 0)])
def test_back_before_first_hit_checks_countdown_even_during_cooldown(target, x, direction):
    b = StatueBattle()
    zero = (386, 0)
    assert b.step(opening_back(None), 1.2, zero) == (336, 557, 685)
    assert b.step(opening_back(None), 3.3, zero) is None
    assert b.step(opening_back(target, None), 4.4, zero) is None
    move = b.step(opening_back(target, x), 5.4, zero)
    if direction:
        assert np.sign(move[0] - 328) == direction and move[1] == 826
        assert 360 <= move[2] <= 1050
    else:
        assert move is None
    # 短暂遮住提示时不套用通用试探步，也不重放之前的方向。
    for t in (6.8, 7.8, 8.8, 9.8, 11.6, 16):
        assert b.step(opening_back(None, 410), t, zero) is None
    assert b.step(opening_back('center', 1027), 17, zero) is None
    assert b.step(opening_back('center', 1027), 18, zero)[0] < 100


@pytest.mark.parametrize('case', ['clear', 'no-spawn', 'covered', 'one-side', 'late', 'dark', 'other'])
def test_back_opening_requires_current_bright_arcs_at_the_confirmed_spawn(case):
    from naruto_team_raid.tailed_beasts.battle import _back_feet

    b = StatueBattle()
    zero = (386, 0)
    assert b.step(opening_back(None), 1.2, zero)
    assert b.step(opening_back(None, None if case == 'no-spawn' else 400), 2.5, zero) is None
    assert b.step(opening_back(None, None), 3.5, zero) is None
    assert b.step(opening_back('left', None), 4.6, zero) is None
    f = opening_back('left', None)
    f.feet = (674, 520) if case == 'other' else None
    color = (176, 90, 20) if case == 'dark' else (255, 222, 53)
    f.bgr[508:519, 441:455] = color
    if case != 'one-side':
        f.bgr[529:540, 348:361] = color
    f.bgr[539:543, 382:436] = color
    if case == 'covered':
        f.bgr[520:531, 390:405] = color
    assert _back_feet(f) is None
    step = b.step(f, 6.8 if case == 'late' else 5.6, zero)
    if case == 'clear':
        assert step == (68, 826, 360)
    else:
        assert step is None


@pytest.mark.parametrize('case', ['missing', 'ally', 'change', 'late', 'unreadable', 'flash', 'buttons'])
def test_back_zero_never_chases_from_stale_or_incomplete_evidence(case):
    b = StatueBattle()
    zero = (386, 0)
    assert b.step(opening_back(None), 4, zero) is None
    f = opening_back('right' if case == 'change' else 'left')
    if case == 'flash':
        f.impact_flash = True
    if case == 'buttons':
        f.attack_button = False
    assert b.step(f, 5, None if case == 'unreadable' else zero) is None
    g = opening_back('left', None if case == 'missing' else 399, ally=case == 'ally')
    assert b.step(g, 8 if case == 'late' else 6, zero) is None


def test_back_zero_hint_cannot_complete_a_pair_after_first_hit():
    b = StatueBattle()
    assert b.step(opening_back(None), 4, (386, 0)) is None
    assert b.step(opening_back('left'), 5, (386, 0)) is None
    assert b.step(back_scene('left'), 6, (386, 189)) is None
    assert b.step(back_scene('left'), 7, (386, 189))[0] < 100


@pytest.mark.parametrize('target,shift', [('left', 0), ('left', 42), ('center', 5)])
def test_back_switch_checks_target_twice_at_high_share_and_moves_only_once(target, shift):
    b = StatueBattle()
    full = (386, 189)
    assert b.step(back_scene('right'), 32, full) is None
    assert b.step(back_scene('right'), 35, full) is None
    f = back_scene(target, shift=shift)
    assert b.step(f, 45, full) is None
    move = b.step(f, 46.2, full)
    assert move[0] < 90 and move[1] == 826
    assert 550 <= move[2] <= 1050
    assert b.step(f, 47.4, full) is None
    assert b.step(f, 53, full) is None
    assert b.step(f, 54, full) is None


@pytest.mark.parametrize('case', ['no-bar', 'no-hint', 'other-stage', 'ally', 'dim', 'upper', 'lower',
                                  'second', 'flash', 'impact', 'no-attack', 'exhausted', 'no-damage'])
def test_back_switch_does_not_chase_during_ambiguous_states(case):
    b = StatueBattle()
    bar = (433, 89)
    f = back_scene(None if case == 'no-hint' else 'left', bar=case != 'no-bar',
                   ring=case, stage='six_hosts' if case == 'other-stage' else 'masked_man')
    if case == 'impact':
        f.impact_flash = True
    if case == 'no-attack':
        f.attack_button = False
    if case == 'exhausted':
        x, y = ORIGINS['statue_exhausted']
        mark = markers()['statue_exhausted']
        f.mask[y:y+mark.shape[0], x:x+mark.shape[1]] = mark
    if case == 'no-damage':
        bar = None
    for t in (47, 48.2, 50.1):
        assert b.step(f, t, bar) in (None, 'wait')


@pytest.mark.parametrize('gap', ['absent', 'right', 'different', 'long', 'zero-time', 'lost-ring', 'flash'])
def test_back_switch_discards_unconfirmed_task_or_missing_current_feet(gap):
    b = StatueBattle()
    d = (433, 52)
    assert b.step(back_scene('left'), 47, d) is None
    if gap in ('absent', 'right', 'different', 'flash'):
        other = {'right': 'right', 'different': 'center', 'flash': 'left'}.get(gap)
        card = back_scene(other)
        card.impact_flash = gap == 'flash'
        assert b.step(card, 48, d) is None
    f = back_scene(ring=None if gap == 'lost-ring' else 'bright')
    assert b.step(f, {'zero-time':47, 'long':52}.get(gap, 49), d) is None


@pytest.mark.parametrize('shift', [0, 5, 42])
@pytest.mark.parametrize('width', [1440, 960, 720])
def test_last_right_back_keeps_its_direction_when_the_suffix_matches_left(shift, width):
    # 最后一个目标不再显示倒计时。实战中“侧后背”的笔画更接近左侧模板。
    f = back_scene('left', shift=shift)
    x, y = ORIGINS['statue_back_left']
    first = markers()['statue_back_right'][:, 11:37]
    f.bgr[y:y+32, x+shift+5:x+shift+31] = first[..., None] * 255
    small = cv2.resize(f.bgr, (width, width * 9 // 16), interpolation=cv2.INTER_AREA)
    view = Frame(cv2.resize(small, (1440, 810), interpolation=cv2.INTER_AREA))
    view.attack_button = True
    assert _back_target(view) == 'right'
    b = StatueBattle()
    for t in (34, 35.2, 36.4):
        assert b.step(view, t, (433, 129)) is None


@pytest.mark.parametrize('side,start', [('left', 5), ('center', 5), ('right', 11)])
def test_back_cannot_guess_the_direction_from_the_other_three_characters(side, start):
    f = back_scene(side)
    x, y = ORIGINS['statue_back_' + side]
    assert _back_target(f) == side
    f.mask[y:y+32, x+start:x+start+26] = 0
    assert _back_target(f) is None


def test_back_switch_rearms_for_center_and_left_with_two_confirmations_each():
    battle = StatueBattle()
    for t, side in [(51, 'left'), (68, 'center'), (84, 'left')]:
        assert battle.step(back_scene(side), t, (433, 158)) is None
        x, y, ms = battle.step(back_scene(side), t+1.2, (433, 151))
        assert x < 100 and y == 826
        assert ms < 900 if side == 'center' else ms > 900


def test_back_switch_right_from_confirmed_left_foot_and_no_turn_from_middle():
    b = StatueBattle()
    d = (386, 189)
    for x, ms in ((312, 64), (720, 90)):
        f = back_scene('right', ring=None)
        cv2.ellipse(f.bgr, (x, 545), (84, 28), 0, 0, 360, (255, 225, 74), 10)
        assert b.step(f, ms, d) is None
        move = b.step(f, ms+1, d)
        if x == 312:
            assert move[0] > 510 and move[1] == 826
        else:
            assert move is None


@pytest.mark.parametrize('target,expected', [('left', 1050), ('center', 793), ('right', None)])
def test_back_switch_resized_countdown_still_distinguishes_sides(target, expected):
    battle = StatueBattle()
    for elapsed, shift in [(34, 0), (35.3, 5)]:
        f = back_scene(target, shift=shift)
        small = cv2.resize(f.bgr, (720, 405), interpolation=cv2.INTER_AREA)
        # 二次插值会吃掉字的细笔画。
        view = Frame(cv2.resize(small, (1440, 810), interpolation=cv2.INTER_AREA))
        view.attack_button = True
        move = battle.step(view, elapsed, (433, 129))
        if elapsed == 34 or expected is None:
            assert move is None
        else:
            assert move == (68, 826, expected)


@pytest.mark.parametrize('missing', ['label', 'bar'])
def test_back_switch_low_res_does_not_accept_invalid_label_or_bar(missing):
    battle = StatueBattle()
    f = back_scene('left')
    key = 'statue_back_left' if missing == 'label' else 'statue_back_bar'
    x, y = ORIGINS[key]
    h, w = markers()[key].shape
    f.mask[y:y+h,x:x+w//2] = 0
    for elapsed in (34, 35.3):
        assert battle.step(f, elapsed, (386, 189)) is None


def test_hosts_rotate_only_through_colored_portraits():
    frame = target_map(1, 'beast_utakata', 'beast_roshi', alive=(1008, 861))
    assert select(frame, 1, 0) == ('羽高', (509, 176))
    assert select(frame, 2, 0)[0] == '老紫'
    assert select(frame, 1, 2)[0] == '找人柱力'
    frame = target_map(1, 'beast_utakata', 'beast_roshi', alive=(861,))
    assert select(frame, 1, 2)[0] == '老紫'
    assert select(target_map(1, 'beast_utakata'), 1, 0) is None


@pytest.mark.parametrize('squad', (1, 2, 3, 4))
def test_host_retry_cycles_visible_names_without_counting_search(squad):
    # 第三队在地图右侧只看得到汉和矢仓。每三次中有一次移动，不能把矢仓跳过去。
    frame = target_map(1, 'beast_han', 'beast_yagura', alive=(761, 810, 861, 910, 964, 1008))
    actions = [select(frame, squad, i)[0] for i in range(6)]
    assert actions == ['汉', '矢仓', '找人柱力'] * 2
    frame.hsv[18:58, 795:825, 1] = 0
    assert select(frame, squad, 1)[0] == '汉'


def red_armour_scene(*, missing=None, more=False):
    f = (target_map(1, 'beast_han', 'beast_yagura', alive=(761, 810))
         if more else target_map(1, 'beast_han', alive=(761,)))
    x, y = 436, 237
    red = (169, 175, 148)
    if missing != 'hat':
        f.hsv[y-88:y-70, x+65:x+117] = red
    if missing != 'arms':
        f.hsv[y-12:y+15, x+62:x+117] = red
    if missing != 'belt':
        f.hsv[y+54:y+85, x+60:x+116] = (118, 27, 89)
    if missing == 'title':
        f.hsv[y-50:y-30, x+57:x+119] = (15, 177, 239)
    return f


def test_han_prefers_verified_armour_before_retrying_its_nameplate():
    f = red_armour_scene()
    label, body = ('汉', (436, 237)), ('汉', (526, 237))
    assert [select(f, 4, t) for t in range(4)] == [body, label, body, label]
    f = red_armour_scene(more=True)
    assert select(f, 4, 0) == body
    assert select(f, 4, 1)[0] == '矢仓'
    assert select(f, 4, 2)[0] == '找人柱力'
    assert select(f, 4, 3) == label
    assert select(f, 4, 4)[0] == '矢仓'
    assert select(f, 4, 6) == body


def test_han_repeated_visible_host_skips_search_swipes_when_counting_taps():
    f = red_armour_scene()
    f.hsv[18:58, 994:1022] = (22, 163, 156)
    assert select(f, 4, 10) == ('汉', (436, 237))
    assert select(f, 4, 12) == ('汉', (526, 237))
    f.hsv[18:58, 746:776] = 0
    assert select(f, 4, 10)[0] != '汉'


@pytest.mark.parametrize('problem', ['hat', 'arms', 'belt', 'title'])
def test_han_retry_avoids_covered_or_unclear_armour(problem):
    assert select(red_armour_scene(missing=problem), 4, 0) == ('汉', (436, 237))


def test_utakata_uses_visible_robe_and_belt_even_with_other_targets():
    frame = target_map(1, 'beast_utakata', alive=(1008,))
    label = ('羽高', (509, 176))
    body = ('羽高', (405, 222))
    assert select(frame, 3, 0) == label
    patch = frame.hsv[198:249, 379:431]
    patch[:] = (102, 73, 205)
    assert select(frame, 3, 0) == label
    patch[10:21] = (13, 146, 180)
    assert [select(frame, 3, n) for n in range(4)] == [body, label, body, label]
    frame.hsv[18:58, 846:876, 1] = 150
    assert select(frame, 3, 0) == body
    assert select(frame, 3, 1) == label


@pytest.mark.parametrize('missing', [None, 'hair', 'coat', 'sash', 'defeated'])
def test_fu_body_requires_hair_white_top_and_red_sash(missing):
    f = target_map(1, 'beast_fu', alive=() if missing == 'defeated' else (964,))
    if missing != 'hair':
        f.hsv[161:185, 827:861] = (85, 66, 182)
    if missing != 'coat':
        f.hsv[204:224, 819:846] = (53, 19, 178)
    if missing != 'sash':
        f.hsv[200:223, 847:871] = (179, 149, 168)
    if missing == 'defeated':
        assert select(f, 3, 0) is None
    else:
        assert select(f, 3, 0) == ('枫', (739, 264) if missing else (847, 222))
        assert select(f, 3, 1) == ('枫', (739, 264))


def test_mask_support_then_remaining_beasts_only():
    frame = target_map(2, 'beast_mask', 'beast_isobu', alive=(754, 821, 889))
    assert select(frame, 4, 0)[0] == '白面具'
    assert select(frame, 2, 0) == ('三尾矶抚', (725, 428))
    assert select(frame, 4, 2)[0] == '三尾矶抚'
    frame = target_map(2, 'beast_mask', 'beast_isobu', alive=(889,))
    assert select(frame, 1, 0)[0] == '三尾矶抚'
    assert select(target_map(2, 'beast_isobu'), 3, 0) is None


def test_seven_tails_at_right_limit_does_not_loop_on_avoid_menu():
    frame = target_map(2, 'beast_chomei', alive=(959,))
    label = ('七尾重明', (1256, 386))
    assert _avoid_menu(select(frame, 4, 0)) == label
    assert _avoid_menu(select(frame, 4, 1)) == label
    frame.hsv[331:371, 1091:1131] = (109, 76, 161)
    assert _avoid_menu(select(frame, 4, 1)) == ('七尾重明', (1111, 351))
    frame.hsv[18:58, 944:974, 1] = 0
    assert select(frame, 4, 1) is None


def test_seven_tails_under_guide_never_taps_menu_or_unverified_body():
    frame = target_map(2, alive=(959,))
    x, y = ORIGINS['beast_chomei']
    marker = markers()['beast_chomei']
    h, w = marker.shape
    frame.mask[y:y + h, x + 36:x + 36 + w] = marker
    assert _avoid_menu(select(frame, 2, 0))[0] == '避开右侧菜单'
    frame.hsv[331:371, 1127:1167] = (109, 76, 161)
    assert _avoid_menu(select(frame, 2, 0)) == ('七尾重明', (1147, 351))


def test_last_four_tails_alternates_only_with_visible_red_body():
    frame = target_map(2, 'beast_songoku', alive=(754,))
    label = ('四尾孙悟空', (289, 464))
    assert select(frame, 4, 1) == label
    frame.hsv[415:455, 342:382] = (6, 246, 170)
    body = ('四尾孙悟空', (362, 435))
    assert [select(frame, 4, k) for k in range(4)] == [label, body, label, body]


def test_stars_skip_completed_parts_and_respect_hidden_final_label():
    labels = ('beast_head', 'beast_back', 'beast_trunk', 'beast_mask_final')
    f = target_map(3, *labels)
    assert [select(f, n, 0)[0] for n in range(1, 5)] == ['魔像头部', '魔像后背', '魔像躯干', '白面具主战']
    for number in range(1, 4):
        f = target_map(3, *labels)
        for point in (782, 866, 949)[:number]:
            f.bgr[45:68, point - 11:point + 11] = (0, 175, 255)
        assert select(f, 1, 0)[0] == ['魔像后背', '魔像躯干', '白面具主战'][number - 1]
    f = target_map(3, 'beast_head')
    f.bgr[45:68, 771:793] = (0, 175, 255)
    assert select(f, 4, 0) == ('白面具主战', (613, 407))


def test_fourth_squad_can_unlock_parts_when_the_mask_label_is_covered():
    f = target_map(3, 'beast_head', 'beast_back', 'beast_trunk')
    assert select(f, 4, 0) == ('白面具主战', (613, 407))
    assert select(f, 4, 1)[0] == '魔像头部'
    assert select(f, 2, 0)[0] == '魔像后背'
    assert select(target_map(3, 'beast_back'), 4, 0)[0] == '魔像后背'


def test_locked_statue_avoids_the_mask_if_a_squad_has_already_entered():
    f = target_map(3, 'beast_head', 'beast_back', 'beast_mask_final')
    f.bgr[214:232, 230:304] = (20, 170, 235)
    assert select(f, 3, 1, locked=True)[0] == '魔像头部'


def test_locked_statue_without_a_head_anchor_requires_the_mask_label():
    f = target_map(3, 'beast_back', 'beast_mask_final')
    assert select(f, 1, 1, locked=True) == ('白面具主战', (614, 407))
    assert select(target_map(3, 'beast_back'), 1, 1, locked=True) is None


@pytest.mark.parametrize('extra', ['cancel', 'confirm'])
def test_captain_map_does_not_choose_on_unrelated_screen(extra):
    assert select(target_map(3, 'beast_head', extra), 2, 0) is None
    assert select(target_map(3, 'beast_head'), None, 0) is None
    assert select(scene('phase_3', 'phase_time', 'beast_head', 'beast_tails_header'), 1, 0) is None
