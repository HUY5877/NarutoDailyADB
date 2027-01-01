"""十二人小战与团队地图，按钮缺失时不能继续点。"""
import cv2
import numpy as np
import pytest

from naruto_team_raid.captain import SquadCaptain, _avoid_menu
from naruto_team_raid.pursuit import squad_feet
from naruto_team_raid.squad import cleared, in_squad_battle, on_team_map, waiting_for_result
from naruto_team_raid.squad_battle import SquadBattle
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


@pytest.mark.parametrize('dx', [-8, 0, 11])
def test_settlement_wait_disables_combat_even_when_all_controls_remain(dx):
    f = draw('squad_clock', 'squad_pause', 'squad_objective', attack=True)
    assert in_squad_battle(f) and not waiting_for_result(f)
    x, y = ORIGINS['squad_settling']
    mark = markers()['squad_settling']
    h, w = mark.shape
    f.mask[y:y+h, x+dx:x+dx+w] = mark
    assert waiting_for_result(f)
    assert not in_squad_battle(f) and not cleared(f)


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


def pain_map(*extra):
    return draw('squad_switch', 'squad_stats', 'squad_column', 'phase_time', 'phase_1',
                'pain_abilities', 'pain_human', *extra)


def test_member_requires_two_positive_flags_then_a_stable_map():
    captain = SquadCaptain(110, (2, 3))
    frame = pain_map()
    for moment, flag in enumerate((True, None, True), 1):
        assert captain.step(frame, moment, flag) is None
        assert not captain.is_captain
    assert captain.step(frame, 4, True) is None
    assert captain.is_captain
    assert captain.step(frame, 5, True)[0] == '人间道'
    assert captain.step(frame, 7, False) is None
    assert not captain.is_captain
    assert captain.step(frame, 13, None) is None


@pytest.mark.parametrize('name', ['squad_wait_captain', 'squad_not_captain'])
def test_explicit_lost_permission_overrides_old_position_and_flag(name):
    captain = SquadCaptain(110, (1, 1), is_captain=True)
    assert captain.step(pain_map(), 1, None) is None
    assert captain.step(pain_map(name), 2, True) is None
    assert not captain.is_captain
    assert captain.step(pain_map(), 3, None) is None


def test_loading_twice_and_unconfirmed_squad_cannot_assign_authority():
    captain = SquadCaptain(130, (2, 3), is_captain=True)
    captain.transition(1)
    captain.transition()
    captain.transition(1)
    assert captain.is_captain
    captain.transition(1)
    assert not captain.is_captain
    captain.transition(2)
    captain.transition(2)
    assert not captain.is_captain
    captain = SquadCaptain(110, None)
    frame = pain_map()
    for moment in range(4):
        captain.transition(1)
        assert captain.step(frame, moment, True) is None
    assert not captain.is_captain


def crowded_map(phase=2, *extra):
    return draw('squad_switch', 'squad_stats', 'squad_column', 'phase_time', f'phase_{phase}', *extra)


def test_war_swordsmen_crowded_return_steps_aside_once_and_needs_fresh_authority():
    captain = SquadCaptain(130, (4, 2))
    captain.battle()
    frame = crowded_map(2, 'war_swords', 'war_fuguki')
    frame.hsv[5:56, 860:896, 2] = 156
    for t in range(8):
        assert captain.step(frame, t, None, None) is None
    assert captain.step(frame, 8, None, None) == ('移出人群复核队号', (600, 794, 740))
    for t in range(9, 22):
        assert captain.step(frame, t, None, None) is None
    assert not captain.is_captain and not captain.attempt
    assert captain.step(frame, 22, False, 4) is None
    assert captain.step(frame, 23, True, 4) is None
    assert not captain.is_captain
    assert captain.step(frame, 24, True, 4) is None
    assert captain.is_captain
    assert captain.step(frame, 25, True, 4)[0] == '西瓜山'


@pytest.mark.parametrize('reason', ['phase', 'header', 'flag', 'member', 'squad', 'popup', 'gap', 'battle', 'wait'])
def test_war_swordsmen_step_aside_requires_continuous_unknown_role_on_same_map(reason):
    captain = SquadCaptain(130, (4, 2))
    frame = crowded_map(2, 'war_swords')
    for t in range(13):
        view, flag, squad = frame, None, None
        if t == 6:
            if reason == 'phase':
                view = crowded_map(3, 'war_swords')
            elif reason == 'header':
                view = crowded_map(2)
            elif reason in ('flag', 'member'):
                flag = reason == 'flag'
            elif reason == 'squad':
                squad = 4
            elif reason == 'battle':
                captain.battle()
            elif reason in ('popup', 'wait'):
                view = crowded_map(2, 'war_swords', 'confirm' if reason == 'popup' else 'squad_wait_captain')
        if reason == 'gap' and 5 <= t <= 8:
            continue
        assert captain.step(view, t, flag, squad) is None
    assert not captain.is_captain and not captain.attempt


@pytest.mark.parametrize('phase,header', [(3, 'kinkaku'), (3, 'ginkaku'), (4, 'kinkaku_beast')])
def test_late_war_crowd_checks_hidden_role_once_without_claiming_captain(phase, header):
    captain = SquadCaptain(130, (4, 3))
    frame = crowded_map(phase, header)
    for t in range(8):
        assert captain.step(frame, t, None) is None
    expected = (575, 946, 820) if phase == 4 else (600, 794, 740)
    assert captain.step(frame, 8, None) == ('移出人群复核队号', expected)
    for t in range(9, 20):
        assert captain.step(frame, t, None) is None
    assert captain.step(frame, 20, False, 2) is None
    assert captain.squad == 4
    assert captain.step(frame, 21, False, 2) is None
    assert captain.squad == 2 and not captain.is_captain and not captain.attempt


@pytest.mark.parametrize('phase,header', [(3, 'kinkaku'), (4, 'kinkaku_beast')])
@pytest.mark.parametrize('reason', ['header', 'member', 'squad', 'battle', 'popup', 'wait'])
def test_late_war_crowd_needs_continuous_unreadable_role_and_matching_boss(phase, header, reason):
    captain = SquadCaptain(130, (4, 3))
    frame = crowded_map(phase, header)
    for t in range(13):
        view, flag, squad = frame, None, None
        if t == 6:
            if reason == 'header':
                view = crowded_map(phase, 'kinkaku' if phase == 4 else 'kinkaku_beast')
            elif reason == 'member':
                flag = False
            elif reason == 'squad':
                squad = 4
            elif reason == 'battle':
                captain.battle()
            else:
                view = crowded_map(phase, header, 'confirm' if reason == 'popup' else 'squad_wait_captain')
        assert captain.step(view, t, flag, squad) is None
    assert not captain.is_captain and not captain.attempt


def shifted_final_captain():
    captain = SquadCaptain(130, (3, 3))
    frame = crowded_map(4, 'kinkaku_beast')
    for t in range(8):
        assert captain.step(frame, t, None) is None
    assert captain.step(frame, 8, None)[0] == '移出人群复核队号'
    for t in range(9, 12):
        assert captain.step(frame, t, True, 3) is None
    for t in (12, 18):
        assert captain.step(frame, t, True, 3) == ('金角尾兽化', (735, 152))
    return captain, frame


def test_final_map_returns_left_once_after_moving_aside_and_missing_center_twice():
    captain, frame = shifted_final_captain()
    assert captain.step(frame, 23, True, 3) is None
    assert captain.step(frame, 24, True, 3) == ('回移复核金角入口', (72, 826, 770))
    assert captain.last_tap is None
    assert captain.step(frame, 27, True, 3) is None
    for t in (28, 34, 40, 46):
        assert captain.step(frame, t, True, 3) == ('金角尾兽化', (735, 152))


def test_final_map_does_not_move_left_without_a_prior_step_aside():
    captain = SquadCaptain(130, (3, 1), is_captain=True)
    frame = crowded_map(4, 'kinkaku_beast')
    for t in (0, 1):
        assert captain.step(frame, t, True, 3) is None
    for t in (2, 8, 14, 20):
        assert captain.step(frame, t, True, 3) == ('金角尾兽化', (735, 152))


def test_final_map_return_is_abandoned_after_losing_the_captain_flag():
    captain, frame = shifted_final_captain()
    assert captain.step(frame, 24, False, 3) is None
    assert not captain.is_captain
    for t in (25, 26, 27):
        assert captain.step(frame, t, True, 3) is None
    for t in (28, 34, 40):
        assert captain.step(frame, t, True, 3) == ('金角尾兽化', (735, 152))


@pytest.mark.parametrize('reason', ['flag', 'member', 'squad', 'popup', 'battle', 'plate', 'wait'])
def test_final_map_return_checks_authority_and_visible_target(reason):
    captain, frame = shifted_final_captain()
    if reason == 'flag':
        # 暂时失去红旗时，不凭原来的队长身份回移。重新识别一帧仍不够。
        assert captain.step(frame, 22, None, 3) is None
        assert captain.step(frame, 24, True, 3) == ('金角尾兽化', (735, 152))
    elif reason in ('member', 'squad'):
        assert captain.step(frame, 24, reason != 'member', 2 if reason == 'squad' else 3) is None
        assert not captain.is_captain
    elif reason in ('popup', 'wait'):
        label = 'confirm' if reason == 'popup' else 'squad_wait_captain'
        assert captain.step(crowded_map(4, 'kinkaku_beast', label), 24, True, 3) is None
    elif reason == 'battle':
        captain.battle()
        for t in (24, 25):
            assert captain.step(frame, t, True, 3) is None
        for t in (26, 32, 38):
            assert captain.step(frame, t, True, 3) == ('金角尾兽化', (735, 152))
    else:
        visible = crowded_map(4, 'kinkaku_beast', 'war_beast')
        assert captain.step(visible, 24, True, 3) == ('金角尾兽化', (735, 164))
        assert captain.step(frame, 30, True, 3) == ('金角尾兽化', (735, 152))


def test_hidden_beast_member_steps_aside_once_per_phase_then_rechecks_identity():
    captain = SquadCaptain(140, (2, 3))
    for phase, start in ((2, 0), (3, 50)):
        f = crowded_map(phase)
        for t in range(start, start + 8):
            assert captain.step(f, t, None) is None
        assert captain.step(f, start + 8, None) == ('移出人群复核队号', (600, 794, 740))
        assert not captain.is_captain and not captain.attempt
        for t in range(start + 9, start + 22):
            assert captain.step(f, t, None) is None
    assert captain.step(f, 73, True, 4) is None
    assert not captain.is_captain
    assert captain.step(f, 74, True, 4) is None
    assert captain.is_captain and captain.squad == 4


def test_first_beast_map_checks_long_crowding_once_without_taking_the_captain_role():
    captain = SquadCaptain(140, (3, 3))
    frame = crowded_map(1, 'beast_hosts_header')
    for t in range(15):
        assert captain.step(frame, t, None) is None
    assert captain.step(frame, 15, None) == ('移出人群复核队号', (600, 794, 740))
    assert captain.step(frame, 16, False, 3) is None
    for t in range(17, 36):
        assert captain.step(frame, t, None) is None
    assert not captain.is_captain and not captain.attempt
    assert captain.step(frame, 36, True, 3) is None
    assert not captain.is_captain


@pytest.mark.parametrize('interruption', ['header', 'squad', 'member', 'battle'])
def test_first_beast_map_restarts_hidden_name_timer_after_interruption(interruption):
    captain = SquadCaptain(140, (3, 3))
    frame = crowded_map(1, 'beast_hosts_header')
    for t in range(24):
        if t == 12 and interruption == 'battle':
            captain.battle()
        view = crowded_map(1) if t == 12 and interruption == 'header' else frame
        flag = False if t == 12 and interruption == 'member' else None
        squad = 3 if t == 12 and interruption == 'squad' else None
        assert captain.step(view, t, flag, squad) is None


@pytest.mark.parametrize('reason', ['other_level', 'first', 'flag', 'squad', 'popup', 'gap', 'loading', 'wait'])
def test_stepping_aside_only_for_continuously_unreadable_beast_maps(reason):
    captain = SquadCaptain(110 if reason == 'other_level' else 140, (2, 3))
    f = crowded_map(1 if reason == 'first' else 2)
    for t in range(11):
        if t == 6 and reason == 'loading':
            captain.transition()
        if 4 <= t <= 7 and reason == 'gap':
            continue
        view = f
        if t == 6 and reason in ('popup', 'wait'):
            view = crowded_map(2, 'confirm' if reason == 'popup' else 'squad_wait_captain')
        assert captain.step(view, t, False if reason == 'flag' else None, 2 if reason == 'squad' else None) is None


def test_two_clear_map_readings_can_recover_a_missing_seat():
    captain = SquadCaptain(110, None)
    f = pain_map()
    assert captain.step(f, 1, True, 3) is None
    assert captain.squad is None and not captain.is_captain
    assert captain.step(f, 2, True, 3) is None
    assert captain.squad == 3 and captain.is_captain
    assert captain.step(f, 3, True, 3)[0] == '人间道'


def test_squad_change_drops_old_assignment_and_waits_for_new_flag():
    captain = SquadCaptain(110, (1, 1), is_captain=True)
    f = pain_map()
    captain.support = 2
    assert captain.step(f, 1, None) is None
    assert captain.step(f, 2, True, 4) is None
    assert not captain.is_captain and captain.squad == 1
    assert captain.step(f, 3, False, 4) is None
    assert captain.squad == 4 and not captain.is_captain
    assert captain.support == captain.attempt == 0
    assert captain.step(f, 4, True, 4) is None
    assert captain.step(f, 5, True, 4) is None
    assert captain.step(f, 6, True, 4)[0] == '人间道'


def test_map_squad_change_cannot_join_unrelated_frames():
    captain = SquadCaptain(130, (1, 2))
    f = pain_map()
    assert captain.step(f, 1, True, 4) is None
    assert captain.step(f, 2, True) is None
    assert not captain.is_captain
    assert captain.step(f, 3, True, 4) is None
    captain.transition()
    assert captain.step(f, 4, True, 4) is None
    assert captain.step(f, 10, True, 4) is None
    assert captain.squad == 1 and not captain.is_captain


def test_battle_reentry_requires_fresh_map_and_does_not_keep_cooldown():
    captain = SquadCaptain(110, (1, 1), is_captain=True)
    frame = pain_map()
    for moment, f in enumerate((frame, pain_map('confirm'), frame)):
        assert captain.step(f, moment, None) is None
    assert captain.step(frame, 3, None)[0] == '人间道'
    assert captain.step(frame, 4, None) is None
    captain.battle()
    assert captain.step(frame, 5, None) is None
    assert captain.step(frame, 6, None)[0] == '人间道'
    assert captain.step(frame, 15, None) is None
    assert captain.step(frame, 16, None)[0] == '人间道'


def test_pain_first_stage_does_not_repeatedly_tap_an_unresponsive_plate():
    captain = SquadCaptain(110, (2, 1), is_captain=True)
    f = draw('squad_switch', 'squad_stats', 'squad_column', 'phase_time', 'phase_1',
             'pain_abilities', 'pain_preta')
    assert captain.step(f, 1, True) is None
    assert captain.step(f, 2, True)[0] == '饿鬼道'
    assert captain.step(f, 5, True) is None
    assert captain.step(f, 8, True) == ('换位再找饿鬼道', (594, 826, 766))
    assert captain.step(f, 12, True)[0] == '饿鬼道'
    captain.battle()
    assert captain.step(f, 14, True) is None
    assert captain.step(f, 15, True)[0] == '饿鬼道'
    assert captain.step(f, 21, False) is None


def test_reentry_delay_does_not_stack_or_count_as_a_real_battle():
    def view(*more):
        return draw('squad_switch', 'squad_stats', 'squad_column', 'phase_time', 'phase_3',
                    'kinkaku', 'ginkaku', 'war_gold', 'war_silver', *more)
    captain = SquadCaptain(130, (1, 1), is_captain=True)
    f = view()
    for now in (1, 2, 3):
        assert captain.step(f, now, True) is None
    assert captain.step(f, 4, True)[0] == '金角'
    prompt = view('war_delay', 'war_delay_15')
    for moment in (6, 7, 9):
        assert captain.step(prompt, moment, True) is None
        assert captain.next_move == 19.5 and captain.last_target is None
    for now in (11, 14, 17, 19):
        assert captain.step(f, now, True) is None
    assert captain.step(f, 20, True)
    captain.battle()
    assert captain.next_move == captain.support == 0


def statue_map(*extra):
    return draw('squad_switch', 'squad_stats', 'squad_column', 'phase_time', 'phase_3',
                'beast_statue_header', 'beast_head', 'beast_trunk', 'beast_back', *extra)


def test_locked_statue_parts_redirect_to_mask_after_cooldown_even_if_label_is_hidden():
    captain = SquadCaptain(140, (1, 1), is_captain=True)
    f = statue_map()
    assert captain.step(f, 0, True) is None
    assert captain.step(f, 1, True)[0] == '魔像头部'
    assert captain.step(statue_map('beast_parts_locked'), 3, True) is None
    assert captain.step(f, 6, True) is None
    assert captain.step(f, 7, True) == ('白面具主战', (693, 324))
    assert captain.step(f, 13, True)[0] == '魔像躯干'


def test_lock_message_does_not_redirect_if_another_squad_started_or_our_captain_changed():
    captain = SquadCaptain(140, (1, 1), is_captain=True)
    f = statue_map()
    captain.step(f, 0, True)
    captain.step(f, 1, True)
    captain.step(statue_map('beast_parts_locked'), 3, True)
    busy = statue_map()
    busy.bgr[65:83, 237:294] = (0, 185, 250)
    assert captain.step(busy, 7, True)[0] == '魔像后背'
    captain.step(statue_map('beast_parts_locked'), 9, True)
    assert captain.step(f, 10, False) is None
    assert captain.step(f, 11, True) is None
    assert captain.step(f, 12, True) is None
    assert captain.step(f, 13, True)[0] == '魔像头部'


def test_only_entered_asuma_battles_count_and_support_resets_for_a_new_room():
    captain = SquadCaptain(130, (1, 1))
    captain.phase = 3
    for n in (1, 2):
        captain.last_target = '阿斯玛'
        captain.battle()
        captain.battle()
        assert captain.support == n
    captain.last_target = '银角'
    captain.battle()
    assert not captain.support
    assert not SquadCaptain(130, (1, 1)).support


@pytest.mark.parametrize('point,expected', [
    ((1257, 346), '避开右侧菜单'), ((1276, 236), '目标'), ((128, 298), '避开左侧菜单'),
    ((1257, 500, 820), '目标'), ((620, 600), '目标'),
])
def test_target_does_not_open_overlay_buttons(point, expected):
    assert _avoid_menu(('目标', point))[0] == expected


@pytest.mark.parametrize('level,label,target', [
    (110, 'pain_health', '佩恩第二阶段'), (130, 'kinkaku_beast', '尾兽化金角'),
    (130, 'ginkaku', '金银角'), (140, 'six_hosts', '人柱力'), (140, 'four_beasts', '尾兽'),
    (140, 'masked_man', '魔像'),
])
def test_select_battle_from_visible_target_then_keep_when_covered(level, label, target):
    f = draw(label)
    if label == 'pain_health':
        f.mask = np.roll(f.mask, -17, axis=1)
    fight = SquadBattle(level)
    fight.step(draw(), 0, None)
    assert fight.target == '小战'
    fight.step(f, .4, (433, 0))
    assert fight.target == target
    selected = fight.strategy
    fight.step(draw(), 1.3, (480, 0))
    assert fight.target == target and fight.strategy is selected
    assert SquadBattle(level).target == '小战'


@pytest.mark.parametrize('level', [150, 160, 125])
def test_six_player_and_unsupported_levels_do_not_enter_squad_battle(level):
    with pytest.raises(ValueError):
        SquadBattle(level)


def test_zero_damage_recovery_needs_consecutive_reads_and_uses_current_position():
    f = draw()
    fight = SquadBattle(110)
    for t, bar in enumerate((0, 0, None, 0, 0)):
        assert fight.step(f, t, (480, bar) if bar is not None else None) is None
    f.feet = (1270, 638)
    x, y, _ = fight.step(f, 5, (433, 0))
    assert x < 328 and y < 826
    assert fight.step(f, 6, (433, 0)) is None
    assert fight.step(f, 7, (433, 0)) is None
    assert fight.step(f, 8, (433, 0)) is None
    assert fight.step(f, 9, (386, 189)) is None


def test_war_bottom_spawn_approaches_the_enemy_before_using_skills_once():
    f = draw()
    cv2.ellipse(f.hsv, (510, 662), (84, 28), 0, 0, 360, (90, 120, 245), 10)
    fight = SquadBattle(130)
    assert fight.step(f, 0, None) == 'wait'
    assert fight.step(f, .45, (480, 0)) == 'wait'
    x, y, ms = fight.step(f, .85, (480, 0))
    assert x > 490 and y < 720 and 500 < ms < 1000
    assert fight.step(f, 1.4, (480, 0)) is None
    assert SquadBattle(130).step(f, 1, (480, 40)) is None
    assert SquadBattle(130).step(f, 2, (480, 0)) is None
    assert SquadBattle(140).step(f, 1, (480, 0)) is None


@pytest.mark.parametrize('x,y,hue', [(425, 580, 90), (1040, 660, 90), (510, 660, 110)])
def test_war_opening_ignores_other_spawns_and_ally_rings(x, y, hue):
    f = draw()
    cv2.ellipse(f.hsv, (x, y), (84, 28), 0, 0, 360, (hue, 120, 245), 10)
    fight = SquadBattle(130)
    assert fight.step(f, 0, None) is None
    assert fight.step(f, 1, (480, 0)) is None


@pytest.mark.parametrize('x', [430, 1020])
def test_war_low_player_ring_hidden_by_a_flash_still_guides_the_first_correction(x):
    f = draw()
    cv2.ellipse(f.hsv, (x, 662), (84, 28), 0, 0, 360, (90, 120, 245), 10)
    fight = SquadBattle(130)
    for t in (2, 3):
        assert fight.step(f, t, (480, 0)) is None
    dx, dy, ms = fight.step(draw(), 4.1, (480, 0))
    assert (dx - 328) * (x - 720) < 0 and dy < 700 and ms < 1000
    assert not fight.step(f, 5, (480, 25))


@pytest.mark.parametrize('gap,visible', [(3, False), (1, True)])
def test_war_low_ring_cannot_override_a_new_position_or_a_long_gap(gap, visible):
    bottom = draw()
    cv2.ellipse(bottom.hsv, (1100, 662), (84, 28), 0, 0, 360, (90, 120, 245), 10)
    fight = SquadBattle(130)
    for t in (2, 3):
        fight.step(bottom, t, (480, 0))
    current = draw()
    if visible:
        cv2.ellipse(current.hsv, (410, 515), (84, 28), 0, 0, 360, (90, 120, 245), 10)
    dx, dy, _ = fight.step(current, 3 + gap, (480, 0))
    assert dx > 328 and dy >= 826


@pytest.mark.parametrize('x', [410, 1110])
def test_zero_damage_uses_large_cyan_ring_instead_of_turning_away(x):
    f = draw()
    f.feet = None
    cv2.ellipse(f.hsv, (x, 624), (84, 28), 0, 0, 360, (90, 120, 245), 10)
    fight = SquadBattle(130)
    fight.side = 1 if x < 720 else -1
    fight.retries = 2
    for t in (2, 3):
        assert fight.step(f, t, (480, 0)) is None
    dx, dy, _ = fight.step(f, 4, (480, 0))
    assert (dx - 328) * (x - 720) < 0 and dy < 826


@pytest.mark.parametrize('y,color', [(624, (105, 210, 164)), (354, (90, 120, 245))])
def test_large_ring_does_not_pick_team_mate_or_sky_effect(y, color):
    f = draw()
    f.feet = None
    cv2.ellipse(f.hsv, (1110, y), (84, 28), 0, 0, 360, color, 10)
    assert squad_feet(f) is None


@pytest.mark.parametrize('color,expected', [((106, 200, 192), 1012), ((92, 145, 244), 501)])
def test_only_override_a_dim_ring_when_a_clear_player_ring_is_visible(color, expected):
    hsv = np.zeros((810, 1440, 3), np.uint8)
    ring = markers()['ring']
    h, w = ring.shape
    hsv[652:652 + h, 437:437 + w][ring > 0] = color
    cv2.ellipse(hsv, (1012, 560), (84, 28), 0, 0, 360, (92, 145, 244), 10)
    f = Frame(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR))
    assert f.feet == (501, 679)
    assert abs(squad_feet(f)[0] - expected) <= 2
    fight = SquadBattle(130)
    for t in (6, 7):
        assert fight.step(f, t, (480, 0)) is None
    assert (fight.step(f, 8, (480, 0))[0] - 328) * (expected - 720) < 0


def test_missing_name_is_never_proof_of_stalled_damage():
    f = draw()
    fight = SquadBattle(130)
    assert fight.step(f, 0, (433, 60)) is None
    assert fight.step(f, 8, None) is None
    assert fight.step(f, 9, (480, 140)) is None
    assert fight.step(f, 17, (480, 140))[0] > 328
    assert fight.step(f, 21, (480, 140)) is None


def wall_frame(x=1106, color=(90, 120, 245)):
    f = draw('ginkaku')
    cv2.ellipse(f.hsv, (x, 396), (84, 28), 0, 0, 360, color, 10)
    return f


@pytest.mark.parametrize('x', [354, 1106])
def test_brothers_rejoin_after_tiny_share_disappears_at_upper_wall(x):
    f = wall_frame(x)
    fight = SquadBattle(130)
    assert fight.step(f, 0, (433, 4)) is None
    assert fight.step(f, 6, None) is None
    assert fight.step(f, 8, None) is None
    dx, dy, _ = fight.step(f, 9, None)
    assert (dx - 328) * (x - 720) < 0 and dy > 826
    assert fight.step(f, 10, None) is None


@pytest.mark.parametrize('case', ['no_hit', 'normal_share', 'center', 'other_side', 'flash', 'team', 'gap', 'missing'])
def test_brothers_do_not_guess_a_wall_from_missing_damage(case):
    fight = SquadBattle(130)
    f = wall_frame(720 if case == 'center' else 1106)
    if case != 'no_hit':
        fight.step(f, 0, (433, 44 if case == 'normal_share' else 4))
    assert fight.step(f, 8, None) is None
    if case == 'other_side':
        f = wall_frame(354)
    if case == 'flash':
        cv2.circle(f.hsv, (1106, 396), 20, (90, 120, 245), -1)
    if case == 'team':
        f = wall_frame(color=(105, 210, 164))
    if case == 'missing':
        assert fight.step(draw('ginkaku'), 8.5, None) is None
    assert fight.step(f, 12 if case == 'gap' else 9, None) is None


def test_opening_of_brothers_only_happens_once_per_fight():
    fight = SquadBattle(130)
    f = draw('kinkaku')
    assert fight.step(f, .3, None) == 'wait'
    assert fight.step(f, 1.3, None) == (602, 806, 860)
    assert fight.step(f, 2.5, (386, 0)) is None
    fresh = SquadBattle(130)
    assert fresh.step(f, 1, (433, 32)) is None
