"""十二人团练习的难度、组队、切换地图和结算。不连接游戏。"""
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from naruto_daily.common.visual import VisualError
from naruto_team_raid.member import RaidMember
from naruto_team_raid.pain.raid import PainPractice
from naruto_team_raid.shinobi_war.raid import WarPractice
from naruto_team_raid.squad_raid import REVIVE, SquadFight
from naruto_team_raid.tailed_beasts.raid import BeastPractice
from naruto_team_raid.vision import markers
from test_limbo import stamp
from test_ten_tails import Device, hall, home_screen, member, picture, with_reconnect_prompt, with_text_input

RAIDS = (PainPractice, WarPractice, BeastPractice)


def scene(cls, *labels, **kwargs):
    return cls.frame_type(picture(*labels, **kwargs).bgr)


def victory(cls):
    extra = () if cls == PainPractice else (cls.frame_type.selected_page + '_result',)
    return scene(cls, 'back', 'clear_time', *extra)


def test_beast_shura_missions_require_the_correct_raid_and_preserve_practice_only():
    panel = scene(BeastPractice, 'mission', 'beast_shura_mission')
    assert panel.page == 'missions'
    assert not panel.final_claim
    for labels in [('mission', 'ten'), ('mission', 'limbo_mission'), ('beast_shura_mission',)]:
        assert scene(BeastPractice, *labels).page is None
    r = setup_raid(BeastPractice, panel, mode='修罗')
    with pytest.raises(VisualError, match='当前任务未完成'):
        r.run(180)
    assert not r.client.taps


@pytest.mark.parametrize('cls,wrong', [(WarPractice, 'beast_result'), (BeastPractice, 'war_result')])
def test_practice_needs_the_right_raid_title_even_with_back_and_clear_time(cls, wrong):
    assert victory(cls).victory
    for label in (wrong, 'limbo_result', 'victory'):
        assert not scene(cls, 'back', 'clear_time', label).victory
    assert not scene(cls, 'back', 'clear_time').victory
    shura = victory(cls)
    shura.mask[65:115] = 0
    assert shura.victory
    normal = scene(cls, 'back')
    stamp(normal, 'clear_time', (608, 201))
    stamp(normal, cls.frame_type.selected_page + '_result', (665, 76))
    normal.mask[65:115] = 0
    assert normal.victory


@pytest.mark.parametrize('cls', [WarPractice, BeastPractice])
def test_practice_cancels_a_ticket_cost_even_when_the_raid_name_is_obscured(cls):
    chosen = selected(cls, '修罗')
    prompt = scene(cls, 'cost', 'confirm', 'cancel')
    r = setup_raid(cls, prompt, chosen, hall(), home_screen(), mode='修罗')
    assert r.enter(chosen, True) is None
    assert (1133, 680) in r.client.taps and (780, 680) not in r.client.taps
    assert scene(cls, 'confirm', 'cancel').page is None


def selected(cls, mode, *labels):
    page = cls.frame_type.selected_page
    f = scene(cls, 'menu', 'back', page + '_selected', page + '_story',
              'challenge', 'tickets', *labels, cross=(1345, 46))
    if mode:
        x, y = (1011 if mode == '普通' else 1206), f.mode_y
        f.bgr[y-12:y+12, x-10:x+10] = (0, 209, 248)
    return f


def lobby(cls, mode):
    labels = {'普通': ['squad_normal'], '修罗': ['squad_shura'], None: []}
    return scene(cls, cls.frame_type.selected_page + '_title', 'back', 'queue_button', *labels[mode])


def setup_raid(cls, *frames, mode='普通'):
    device = Device(*frames)
    raid = cls(device, lambda: device.time, device.sleep, difficulty=mode)
    raid.frame = device.frame
    raid.member = SimpleNamespace(seat=lambda f: (3, 2), loading_position=lambda f: None,
                                  damage_bar=lambda f: (42, 25), map_role=lambda f: (False, 3))
    return raid


def action(cls):
    f = scene(cls, 'squad_pause', 'squad_clock')
    f.attack_button = True
    return f


@pytest.mark.parametrize('cls', RAIDS)
@pytest.mark.parametrize('mode', ['普通', '修罗'])
def test_select_then_match_only_the_confirmed_difficulty(cls, mode):
    other = '修罗' if mode == '普通' else '普通'
    target = selected(cls, mode)
    free = scene(cls, 'no_reward', 'cancel', 'confirm')
    won = victory(cls)
    team = scene(cls, 'squad_stats', 'squad_switch', 'squad_column', 'phase_time', 'phase_1')
    r = setup_raid(cls, selected(cls, other), target, free, lobby(cls, None), lobby(cls, mode),
                   cls.frame_type(member('twelve').bgr), scene(cls, 'skip'), team, action(cls),
                   won, won, hall(), home_screen(), mode=mode)
    assert r.run(100, max_retries=0) == 'cleared'
    assert r.seat == (3, 2)
    assert r.client.taps == [
        (1348 if mode == '普通' else 1608, round(target.mode_y * 4 / 3)),
        (1693, 900), (780, 680), (1289, 885), (173, 1021), (1857, 51)]
    assert r.client.skills > 0 and not r.client.connected


@pytest.mark.parametrize('cls', RAIDS)
@pytest.mark.parametrize('scene_name', ['battle', 'map'])
def test_start_while_leaving_keeps_original_squad_seat(cls, scene_name):
    room = cls.frame_type(member('ad_watch', code=1).bgr)
    start = (action(cls) if scene_name == 'battle'
             else scene(cls, 'squad_stats', 'squad_switch', 'squad_column', 'phase_time', 'phase_1'))
    r = setup_raid(cls, lobby(cls, '修罗'), room, start, start, mode='修罗')
    assert r.match(180) is start
    assert r.last_room == room.room_code and r.seat == (3, 2)
    assert r.client.taps == [(1289, 885), (1768, 992)]


@pytest.mark.parametrize('cls', RAIDS)
def test_unknown_or_wrong_difficulty_cannot_start_queue(cls):
    r = setup_raid(cls)
    with pytest.raises(VisualError, match='难度'):
        r.enter(selected(cls, None), True)
    with pytest.raises(VisualError, match='难度'):
        r.match(60, lobby(cls, '修罗'))
    assert not r.client.taps


@pytest.mark.parametrize('cls', RAIDS)
def test_cannot_start_paid_or_previous_challenge(cls):
    r = setup_raid(cls)
    with pytest.raises(ValueError, match='难度'):
        setup_raid(cls, mode='其他')
    with pytest.raises(VisualError, match='仅支持无奖励'):
        r.run(90, practice=False)
    with pytest.raises(VisualError, match='无奖励'):
        r.enter(selected(cls, '普通', 'active'), True)
    r.member = None
    with pytest.raises(VisualError, match='昵称'):
        r.enter(selected(cls, '普通'), True)
    assert not r.client.taps


@pytest.mark.parametrize('cls', RAIDS)
@pytest.mark.parametrize('x', [1026, 1221])
def test_small_active_badge_on_either_difficulty_stops_practice(cls, x):
    page = selected(cls, '修罗', 'one')
    assert not page.challenge_active
    stamp(page, 'squad_active', (x, page.mode_y + 39))
    assert page.challenge_active and not page.has('active')
    r = setup_raid(cls, mode='修罗')
    with pytest.raises(VisualError, match='无奖励'):
        r.enter(page, True)
    assert not r.client.taps


def test_beast_shura_collects_existing_completed_missions_without_opening_another_challenge():
    cls = BeastPractice
    active = selected(cls, '修罗', 'one', 'squad_active')
    pending = scene(cls, 'mission', 'beast_shura_mission', 'claim')
    stamp(pending, 'claim', (802, 558))
    r = setup_raid(cls, pending, scene(cls, 'claim_dialog', 'collect'), scene(cls, 'completed'),
                   hall(), home_screen(), mode='修罗')
    r.collect(active)
    assert r.client.taps == [(1693, 900), (1121, 419), (780, 680), (1533, 827), (1857, 51)]
    r = setup_raid(cls, mode='修罗')
    with pytest.raises(VisualError, match='未确认正在挑战'):
        r.collect(selected(cls, '修罗', 'one'))
    assert not r.client.taps


def test_even_after_mode_switch_a_cost_prompt_is_never_accepted():
    cls = WarPractice
    r = setup_raid(cls, selected(cls, '普通'), scene(cls, 'question', 'cost', 'confirm', 'cancel'),
                   selected(cls, '普通'), hall(), home_screen())
    assert r.enter(selected(cls, '修罗'), True) is None
    assert (780, 680) not in r.client.taps and (1133, 680) in r.client.taps


def test_recognize_guide_and_high_seal_only_with_full_text_and_button():
    fight = SquadFight(setup_raid(WarPractice))
    assert fight.prompt(scene(WarPractice, 'squad_guide', 'squad_guide_page'))[1] == (751, 40)
    assert not fight.prompt(scene(WarPractice, 'squad_guide'))
    labels = ('war_seal', 'war_proceed', 'cancel')
    prompt = scene(WarPractice, *labels)
    assert fight.prompt(prompt)[1] == (582, 509)
    for missing in labels:
        assert not fight.prompt(scene(WarPractice, *(x for x in labels if x != missing)))
    assert not SquadFight(setup_raid(BeastPractice)).prompt(prompt)


def test_prompt_which_disappears_before_second_read_is_not_clicked():
    finish = victory(WarPractice)
    r = setup_raid(WarPractice, scene(WarPractice, 'phase_done', 'phase_ok'),
                   scene(WarPractice, 'cancel'), finish)
    assert SquadFight(r).run() is finish
    assert not r.client.taps and not r.client.skills


@pytest.mark.parametrize('cls', RAIDS)
def test_confirmed_phase_notice_is_handled_before_the_next_battle(cls):
    notice = scene(cls, 'phase_done', 'phase_ok')
    assert notice.page == 'notice'
    finish = victory(cls)
    r = setup_raid(cls, notice, notice, action(cls), finish)
    assert SquadFight(r).run() is finish
    assert r.client.taps == [(960, 680)]
    assert r.client.skills


def test_white_mask_notice_is_specific_to_beast_raid():
    f = scene(BeastPractice, 'battle_notice', 'battle_notice_ok')
    mask = markers()['masked_man']
    h, w = mask.shape
    f.bgr[6:6+h, 626:626+w] = mask[..., None] * 56
    assert f.page == 'notice'
    assert SquadFight(setup_raid(BeastPractice)).prompt(f) == ('确认白面具提示', (716, 509))
    assert not SquadFight(setup_raid(WarPractice)).prompt(f)


def test_white_mask_phase_reset_over_a_loading_screen_needs_the_specific_message_twice():
    f = scene(BeastPractice, 'mask_reset', 'battle_notice_ok')
    assert f.page == 'notice' and not f.existing_raid_prompt
    finish = victory(BeastPractice)
    raid = setup_raid(BeastPractice, f, f, finish)
    assert SquadFight(raid).run() is finish
    assert raid.client.taps == [(955, 679)]
    assert not SquadFight(setup_raid(WarPractice)).prompt(f)
    other = scene(BeastPractice, 'existing_raid', 'raid_return', 'battle_notice_ok')
    assert not SquadFight(raid).prompt(other)
    assert not SquadFight(raid).prompt(scene(BeastPractice, 'mask_reset', 'battle_notice_ok', 'cancel'))
    raid = setup_raid(BeastPractice, f, other, finish)
    assert SquadFight(raid).run() is finish
    assert not raid.client.taps


@pytest.mark.parametrize('underneath', [('skip',), ('squad_pause', 'squad_clock'), ('squad_guide', 'squad_guide_page')])
def test_unrelated_center_button_blocks_input_on_the_scene_below(underneath):
    f = scene(WarPractice, 'phase_ok', *underneath)
    f.attack_button = True
    assert f.page == 'notice'
    finish = victory(WarPractice)
    r = setup_raid(WarPractice, f, f, finish)
    assert SquadFight(r).run() is finish
    assert not r.client.taps and not r.client.skills and not r.client.moves


def test_text_input_covers_the_squad_scene_without_triggering_commands():
    f = with_text_input(scene(WarPractice, 'squad_pause', 'squad_clock'))
    f.attack_button = True
    assert f.stage == 'battle'
    finish = victory(WarPractice)
    r = setup_raid(WarPractice, f, f, finish)
    assert SquadFight(r).run() is finish
    assert not r.client.taps and not r.client.skills and not r.client.moves


@pytest.mark.parametrize('cls', [WarPractice, BeastPractice])
def test_reconnect_over_squad_fight_stops_skills_and_reports_network_timeout(cls, caplog):
    popup = with_reconnect_prompt(action(cls))
    popup.attack_button = True
    assert popup.stage == 'battle'
    r = setup_raid(cls, *([popup] * 130))
    with pytest.raises(VisualError, match='网络重连提示后未恢复战斗'):
        SquadFight(r).run()
    assert caplog.text.count('检测到游戏网络重连提示') == 1
    assert 126 <= r.client.time < 128 and not r.client.connected
    assert not r.client.taps and not r.client.skills and not r.client.moves


@pytest.mark.parametrize('cls', [WarPractice, BeastPractice])
def test_server_timeout_stops_squad_fight_without_accepting_exit(cls, caplog):
    popup = scene(cls, 'squad_pause', 'squad_clock', 'server_timeout', 'timeout_exit')
    popup.attack_button = True
    assert popup.stage == 'battle' and popup.page == 'notice'
    r = setup_raid(cls, *([popup] * 130))
    with pytest.raises(VisualError, match='服务器响应超时提示后未恢复战斗.*未确认通关'):
        SquadFight(r).run()
    assert caplog.text.count('检测到游戏服务器响应超时提示') == 1
    assert 126 <= r.client.time < 128 and not r.client.connected
    assert not r.client.taps and not r.client.skills and not r.client.moves


@pytest.mark.parametrize('first', ['prompt', 'room_closed', 'hall'])
def test_reconnect_blocks_a_pending_squad_confirmation(first, caplog):
    start = {'prompt': scene(WarPractice, 'phase_done', 'phase_ok'),
             'room_closed': scene(WarPractice, 'phase_ok', 'room_expired'), 'hall': hall()}[first]
    popup = with_reconnect_prompt(victory(WarPractice))
    end = victory(WarPractice)
    r = setup_raid(WarPractice, start, popup, action(WarPractice), end)
    assert SquadFight(r).run() is end
    assert caplog.text.count('检测到游戏网络重连提示') == 1
    assert r.client.skills and not r.client.taps and not r.client.moves


@pytest.mark.parametrize('cls', [WarPractice, BeastPractice])
def test_room_closed_over_fight_blocks_skills_and_requeues_only_once(cls):
    notice = scene(cls, 'phase_ok', 'room_expired', 'squad_pause', 'squad_clock')
    notice.attack_button = True
    assert notice.page == 'expired_room' and notice.stage == 'battle'
    free = scene(cls, 'no_reward', 'cancel', 'confirm')
    teams = lobby(cls, '修罗')
    start = [selected(cls, '修罗'), free, teams, scene(cls, 'skip')]
    won = victory(cls)
    home = home_screen()
    r = setup_raid(cls, *start, notice, notice, notice, teams, hall(), home,
                   named_home(), named_home(), *start, won, won, hall(), home, mode='修罗')
    assert r.run(100, max_retries=1) == 'cleared'
    assert r.client.taps.count((1845, 537)) == 1
    assert r.client.taps.count((960, 679)) == 1
    assert r.client.taps.count((1289, 885)) == 2
    assert r.client.taps.count((173, 1021)) == 1
    assert not r.client.skills and not r.client.moves


def test_room_closed_flash_over_fight_cannot_hide_victory():
    f = scene(WarPractice, 'phase_ok', 'room_expired', 'squad_pause', 'squad_clock')
    f.attack_button = True
    finish = victory(WarPractice)
    r = setup_raid(WarPractice, f, finish, mode='修罗')
    assert SquadFight(r).run() is finish
    assert not r.client.skills and not r.client.taps


def test_team_timeout_must_be_seen_twice_and_does_not_use_a_skill():
    timeout = scene(PainPractice, 'raid_timeout')
    stamp(timeout, 'confirm', (675, 484))
    r = setup_raid(PainPractice, timeout, timeout)
    assert SquadFight(r).run() is timeout and timeout.failure
    assert not r.client.taps and not r.client.skills


@pytest.mark.parametrize('cls', RAIDS)
@pytest.mark.parametrize('mode', ['普通', '修罗'])
def test_sent_back_to_list_after_loading_requeues_and_stops_after_one_win(cls, mode):
    free = scene(cls, 'no_reward', 'cancel', 'confirm')
    start = [selected(cls, mode), free, lobby(cls, mode), scene(cls, 'skip')]
    teams = lobby(cls, mode)
    won = victory(cls)
    home = home_screen()
    r = setup_raid(cls, *start, teams, teams, hall(), home,
                   named_home(), named_home(), *start, action(cls), won, won, hall(), home, mode=mode)
    assert r.run(100, max_retries=1) == 'cleared'
    assert r.client.taps.count((1845, 537)) == 1
    assert r.client.taps.count((1289, 885)) == 2
    assert r.client.taps.count((173, 1021)) == 1
    assert not r.client.connected


@pytest.mark.parametrize('cls', RAIDS)
def test_one_frame_of_the_lobby_cannot_hide_a_win(cls):
    won = victory(cls)
    r = setup_raid(cls, hall(), won)
    assert SquadFight(r).run() is won
    assert not r.client.taps and not r.client.skills


@pytest.mark.parametrize('labels', [('phase_done', 'phase_ok'), ('raid_timeout',)])
def test_win_replacing_a_notice_cancels_the_pending_tap(labels):
    notice = scene(PainPractice, *labels)
    if 'raid_timeout' in labels:
        stamp(notice, 'confirm', (675, 484))
    won = victory(PainPractice)
    r = setup_raid(PainPractice, notice, won)
    assert SquadFight(r).run() is won
    assert not r.client.taps


def test_manual_disband_confirmation_never_counts_as_a_closed_room():
    r = setup_raid(BeastPractice, scene(BeastPractice, 'confirm', 'cancel', 'disband'))
    with pytest.raises(VisualError, match='解散团队'):
        SquadFight(r).run()
    assert not r.client.taps and not r.client.skills


@pytest.mark.parametrize('cls', RAIDS)
def test_list_flash_during_play_does_not_count_as_leaving(cls):
    won = victory(cls)
    r = setup_raid(cls, lobby(cls, '普通'), action(cls), action(cls), won)
    assert SquadFight(r).run() is won
    assert not r.client.taps and r.client.skills


def test_war_phase_four_survives_obscured_map_before_final_settlement(caplog):
    raid = setup_raid(WarPractice)
    fight = SquadFight(raid)
    with caplog.at_level('INFO', logger='naruto_daily'):
        fight.map_step(scene(WarPractice, 'squad_stats', 'squad_switch', 'squad_column', 'phase_time', 'phase_4'))
        fight.map_step(scene(WarPractice, 'squad_stats', 'squad_switch', 'squad_column', 'phase_time'))
    assert fight.phase == 4
    assert [(r.action_index, r.action_total) for r in caplog.records if hasattr(r, 'action_index')] == [(5, 6)]


@pytest.mark.parametrize('label, phase, target', [
    ('six_hosts', 1, '人柱力'), ('four_beasts', 2, '尾兽'), ('masked_man', 3, '魔像'),
])
def test_beast_direct_entry_reads_the_battle_objective_once(label, phase, target, caplog):
    raid = setup_raid(BeastPractice)
    fight = SquadFight(raid)
    f = scene(BeastPractice, 'squad_pause', 'squad_clock', label)
    f.attack_button = True
    with caplog.at_level('INFO', logger='naruto_daily'), raid.client.battle_taps(()) as tap:
        fight.fight(f, tap)
        previous = fight.battle
        fight.fight(f, tap)
        fight.fight(action(BeastPractice), tap)
    assert fight.phase == phase and fight.battle is previous and previous.target == target
    assert [r.action_index for r in caplog.records if hasattr(r, 'action_index')] == [phase+1]


def test_beast_advances_without_a_map_and_discards_the_previous_strategy(caplog):
    raid = setup_raid(BeastPractice)
    fight = SquadFight(raid)
    with caplog.at_level('INFO', logger='naruto_daily'), raid.client.battle_taps(()) as tap:
        for label, target in [('six_hosts', '人柱力'), ('four_beasts', '尾兽'), ('masked_man', '魔像')]:
            f = scene(BeastPractice, 'squad_pause', 'squad_clock', label)
            f.attack_button = True
            raid.client.time += 10
            fight.fight(f, tap)
            assert fight.battle.target == target
        fight.map_step(scene(BeastPractice, 'squad_stats', 'squad_switch', 'squad_column', 'phase_time', 'phase_2'))
    assert fight.phase == 3
    assert [r.action_index for r in caplog.records if hasattr(r, 'action_index')] == [2, 3, 4]


def test_beast_death_uses_the_current_objective_when_the_map_was_skipped(caplog):
    raid = setup_raid(BeastPractice)
    fight = SquadFight(raid)
    fight.phase = 1
    down = scene(BeastPractice, 'squad_pause', 'squad_clock', 'four_beasts')
    cross = cv2.resize(markers()['red_cross'], (56, 56))
    down.bgr[26:82, 37:93][cross > 0] = (0, 70, 237)
    with caplog.at_level('INFO', logger='naruto_daily'), raid.client.battle_taps(()) as tap:
        fight.fight(down, tap)
        fight.fight(down, tap)
    assert caplog.text.count('第 2 阶段，本号已阵亡') == 1
    assert not raid.client.skills and not raid.client.moves


def test_return_to_map_starts_a_new_battle_and_resets_the_death_flag():
    r = setup_raid(PainPractice)
    fight = SquadFight(r)
    fight.command(action(PainPractice), 0)
    previous = fight.battle
    fight.dead = True
    fight.map_step(scene(PainPractice, 'squad_stats', 'squad_switch', 'squad_column', 'phase_time', 'phase_1'))
    assert fight.battle is None and not fight.dead
    fight.command(action(PainPractice), 2)
    assert fight.battle is not previous and fight.started == 2


def test_beast_map_reports_waiting_once_after_confirming_member_role(caplog):
    raid = setup_raid(BeastPractice)
    raid.seat = (2, 3)
    fight = SquadFight(raid)
    frame = scene(BeastPractice, 'squad_stats', 'squad_switch', 'squad_column', 'phase_time', 'phase_1')
    with caplog.at_level('INFO', logger='naruto_daily'):
        for role in ((None, 2), (False, None), (False, 2), (False, 2)):
            raid.member.map_role = lambda f: role
            fight.map_step(frame)
        assert caplog.text.count('第 2 队，本号是队员，等待小队长选关') == 1
        fight.command(action(BeastPractice), 0)
        fight.map_step(frame)
    assert caplog.text.count('等待小队长选关') == 2
    assert not raid.client.taps and not raid.client.moves


@pytest.mark.parametrize('last', [0, 5, None])
def test_return_without_settlement_distinguishes_last_zero_from_final_damage(caplog, last):
    raid = setup_raid(BeastPractice)
    fight = SquadFight(raid)
    frame = scene(BeastPractice, 'squad_stats', 'squad_switch', 'squad_column', 'phase_time', 'phase_1')
    with caplog.at_level('INFO', logger='naruto_daily'):
        for t, width in enumerate([0, last]):
            raid.member.damage_bar = lambda f: (480, width) if width is not None else None
            fight.command(action(BeastPractice), t)
        fight.map_step(frame)
        fight.map_step(frame)
    assert caplog.text.count('最后一次读到本号伤害为 0.00%，未确认结算') == int(last == 0)
    assert '停手时本号伤害' not in caplog.text


@pytest.mark.parametrize('cls', RAIDS)
def test_player_down_stops_input_and_logs_once_until_next_fight(cls, caplog):
    raid = setup_raid(cls)
    fight = SquadFight(raid)
    down = action(cls)
    cross = cv2.resize(markers()['red_cross'], (56, 56))
    down.bgr[26:82, 37:93][cross > 0] = (0, 70, 237)
    with caplog.at_level('INFO', logger='naruto_daily'), raid.client.battle_taps(()) as tap:
        for frame in (down, down, action(cls)):
            fight.fight(frame, tap)
        assert caplog.text.count('本号已阵亡') == 1
        assert not raid.client.skills and not raid.client.moves
        fight.map_step(scene(cls, 'squad_stats', 'squad_switch', 'squad_column', 'phase_time', 'phase_1'))
        assert not fight.dead
        fight.fight(down, tap)
        assert caplog.text.count('本号已阵亡') == 2


@pytest.mark.parametrize('cls', [WarPractice, BeastPractice])
def test_settlement_then_immediate_new_fight_resets_damage_without_map(cls):
    settling = scene(cls, 'squad_settling', 'squad_pause', 'squad_clock')
    settling.attack_button = True
    assert not settling.stage
    done = victory(cls)
    r = setup_raid(cls, settling, scene(cls), action(cls), done, mode='修罗')
    fight = SquadFight(r)
    fight.command(action(cls), 0)
    previous = fight.battle
    fight.dead = True
    assert fight.run() is done
    assert fight.battle is not previous and not fight.dead
    assert r.client.skills and not r.client.taps


@pytest.mark.parametrize('cls', RAIDS)
def test_end_of_victory_flash_does_not_start_another_battle(cls, caplog):
    settling = scene(cls, 'squad_settling', 'squad_pause', 'squad_clock')
    settling.attack_button = True
    dimmed = scene(cls, 'squad_pause', 'squad_clock')
    done = victory(cls)
    raid = setup_raid(cls, settling, dimmed, dimmed, action(cls), scene(cls), done)
    fight = SquadFight(raid)
    fight.command(action(cls), 0)
    with caplog.at_level('INFO', logger='naruto_daily'):
        assert fight.run() is done
    assert not raid.client.skills and not raid.client.moves
    assert '本号伤害' not in caplog.text


def test_quick_win_countdown_preserves_zero_damage_when_attack_button_flashes(caplog):
    # 阿斯玛没有先显示“等待结算”。胜利倒计时结束时拳头键又亮了一帧。
    end = scene(WarPractice, 'squad_auto_close', 'squad_clock', 'squad_pause')
    end.bgr //= 4
    end.attack_button = True
    assert end.stage is None
    done = victory(WarPractice)
    raid = setup_raid(WarPractice, end, end, action(WarPractice), scene(WarPractice), done)
    raid.member.damage_bar = lambda f: (480, 0)
    fight = SquadFight(raid)
    fight.command(action(WarPractice), 0)
    with caplog.at_level('INFO', logger='naruto_daily'):
        assert fight.run() is done
    assert caplog.text.count('停手时本号伤害为 0.00%') == 1
    assert not raid.client.skills and not raid.client.moves


def test_damage_logs_do_not_count_unknown_or_repeated_frames_as_new_results(caplog):
    raid = setup_raid(WarPractice)
    fight = SquadFight(raid)
    frame = scene(WarPractice, 'kinkaku')
    with caplog.at_level('INFO', logger='naruto_daily'):
        for t, width in enumerate([0, 0, None, 0, 0, 0, 0, 0, 0, 0, 0]):
            raid.member.damage_bar = lambda f: None if width is None else (433, width)
            fight.command(frame, t)
        assert '本号伤害' not in caplog.text
        for t in (11, 12):
            fight.command(frame, t)
        raid.member.damage_bar = lambda f: (433, 32)
        for t in (13, 14):
            fight.command(frame, t)
        assert caplog.text.count('本号伤害连续 8 秒为零') == 1
        assert caplog.text.count('本号伤害条已出现') == 1
        fight.map_step(scene(WarPractice, 'squad_stats', 'squad_switch', 'squad_column', 'phase_time', 'phase_1'))
        fight.command(frame, 17)
        assert caplog.text.count('本号伤害条已出现') == 2


@pytest.mark.parametrize('buttons', [True, False])
@pytest.mark.parametrize('width', [None, 0, 181])
def test_final_hit_is_logged_once_without_acting_on_result(buttons, width, caplog):
    last = action(PainPractice) if buttons else scene(PainPractice)
    last.defeated = lambda: True
    done = victory(PainPractice)
    raid = setup_raid(PainPractice, last, last, done)
    raid.member.damage_bar = lambda f: (433, 0)
    fight = SquadFight(raid)
    fight.command(action(PainPractice), 0)
    raid.member.damage_bar = lambda f: None if width is None else (386, width)
    with caplog.at_level('INFO', logger='naruto_daily'):
        assert fight.run() is done
    assert caplog.text.count('停手后确认本号伤害条已出现') == int(bool(width))
    assert '距本场开始' not in caplog.text
    assert not raid.client.moves and not raid.client.taps and not raid.client.skills


def revive_screen(*count):
    f = scene(BeastPractice, 'squad_revive', 'squad_lives', *count)
    mask = markers()['masked_man']
    h, w = mask.shape
    f.bgr[6:6+h, 626:626+w] = mask[..., None] * 56
    cross = cv2.resize(markers()['red_cross'], (56, 56))
    f.bgr[31:87, 28:84][cross > 0] = (3, 19, 122)
    return f


@pytest.mark.parametrize('known', [True, False])
def test_revive_screen_is_not_a_lost_battle_even_when_waiting_over_two_minutes(known):
    prompt = revive_screen('squad_five_of_five') if known else revive_screen()
    waiting = revive_screen('squad_four_of_five') if known else prompt
    finish = victory(BeastPractice)
    raid = setup_raid(BeastPractice, prompt, prompt, *([waiting] * 150), finish, mode='修罗')
    fight = SquadFight(raid)
    assert fight.run() is finish
    assert raid.client.time > 126
    assert raid.client.taps == ([(1235, 837)] if known else [])
    assert not raid.client.skills and not raid.client.moves


def test_revive_requires_the_window_to_still_be_present():
    finish = victory(BeastPractice)
    raid = setup_raid(BeastPractice, revive_screen('squad_five_of_five'), scene(BeastPractice), finish)
    assert SquadFight(raid).run() is finish
    assert not raid.client.taps


def test_reviving_does_not_report_cumulative_damage_as_a_second_first_hit(caplog):
    revive = scene(BeastPractice)
    done = victory(BeastPractice)
    raid = setup_raid(BeastPractice, revive, revive, action(BeastPractice), done)
    fight = SquadFight(raid)
    fight.prompt = lambda f: REVIVE if f is revive else None
    with caplog.at_level('INFO', logger='naruto_daily'):
        fight.command(action(BeastPractice), 0)
        previous = fight.battle
        assert fight.run() is done
    assert fight.revived and fight.battle is not previous
    assert caplog.text.count('本号伤害条已出现') == 1


def test_war_low_share_gourd_dodge_is_not_logged_as_a_direction_correction(caplog, monkeypatch):
    from naruto_team_raid.member import LowDamageWatch

    raid = setup_raid(WarPractice)
    raid.member.damage_bar = lambda f: (480, 19)
    fight = SquadFight(raid)
    fight.phase = 3
    monkeypatch.setattr(LowDamageWatch, '_share', lambda self, frame, damage: .055)
    first = scene(WarPractice, 'squad_pause', 'squad_clock', 'ginkaku')
    danger = scene(WarPractice, 'squad_pause', 'squad_clock', 'ginkaku', 'war_gourd')
    first.attack_button = danger.attack_button = True
    with caplog.at_level('INFO', logger='naruto_daily'), raid.client.battle_taps(()) as tap:
        for t, frame in [(0, first), (3.2, danger), (4, danger)]:
            raid.client.time = t
            fight.fight(frame, tap)
    assert raid.client.moves == [(328, 826, 328, 555, 840)]
    assert '本号伤害占比估计 5.5%，躲避红葫芦，摇杆终点 (328, 555)，持续 840 毫秒' in caplog.text
    assert '复查后走位' not in caplog.text


def test_war_zetsu_direct_entry_logs_only_moves_before_first_hit(caplog):
    raid = setup_raid(WarPractice, mode='修罗')
    fight = SquadFight(raid)
    frame = scene(WarPractice, 'squad_pause', 'squad_clock', 'war_zetsu')
    frame.attack_button = True
    cv2.ellipse(frame.hsv, (927, 607), (84, 28), 0, 0, 360, (92, 140, 244), 10)
    raid.member.damage_bar = lambda f: (480, 0)
    with caplog.at_level('INFO', logger='naruto_daily'), raid.client.battle_taps(()) as tap:
        for t in (0, 2, 4):
            raid.client.time = t
            fight.fight(frame, tap)
        assert fight.phase == 1 and len(raid.client.moves) == 1
        start_x, start_y, x, y, ms = raid.client.moves[0]
        assert x < start_x and y < start_y and ms < 650
        assert f'开场 4.0 秒走位，摇杆终点 ({x}, {y})，持续 {ms} 毫秒' in caplog.text
        raid.member.damage_bar = lambda f: (480, 40)
        for t in (5, 14):
            raid.client.time = t
            fight.fight(frame, tap)
    assert '忍界大战·白绝，本号伤害条已出现' in caplog.text
    assert len(raid.client.moves) == 2 and caplog.text.count('摇杆终点') == 1


def test_war_third_stage_moves_before_skills_even_in_support_battle():
    raid = setup_raid(WarPractice)
    raid.member.damage_bar = lambda f: (433, 0)
    fight = SquadFight(raid)
    fight.phase = 3
    frame = action(WarPractice)
    assert fight.command(frame, 0) == 'wait'
    assert fight.command(frame, 1.3) == (602, 806, 860)
    assert fight.command(frame, 2.7) is None
    raid.member.damage_bar = lambda f: (433, 15)
    assert fight.command(frame, 6) is None
    fight._reset_battle()
    assert fight.command(frame, 9) is None


@pytest.mark.parametrize('cls,phase', [(WarPractice, 1), (WarPractice, 2), (WarPractice, 4),
                                       (BeastPractice, 3), (PainPractice, 2)])
def test_extra_support_opening_does_not_leak_into_other_battles(cls, phase):
    raid = setup_raid(cls)
    raid.member.damage_bar = lambda f: (433, 0)
    fight = SquadFight(raid)
    fight.phase = phase
    assert fight.command(action(cls), 0) is None
    assert fight.command(action(cls), 1.4) is None


@pytest.mark.parametrize('last', ['zero', 'unknown', 'late-hit', 'resume'])
def test_record_zero_once_only_after_the_battle_ends(caplog, last):
    raid = setup_raid(WarPractice)
    raid.member.damage_bar = lambda f: (433, 0)
    fight = SquadFight(raid)
    fight.command(action(WarPractice), 0)
    end = scene(WarPractice, 'squad_clock', 'squad_pause')
    if last == 'unknown':
        raid.member.damage_bar = lambda f: None
    with caplog.at_level('INFO', logger='naruto_daily'):
        fight._check_final_damage(end)
        fight._check_final_damage(end)
        assert '停手时本号伤害' not in caplog.text
        if last == 'late-hit':
            raid.member.damage_bar = lambda f: (433, 10)
            fight._check_final_damage(end)
        if last == 'resume':
            fight.command(action(WarPractice), 5)
        fight._reset_battle()
        fight._reset_battle()
    assert caplog.text.count('停手时本号伤害为 0.00%') == int(last == 'zero')
    assert not raid.client.moves and not raid.client.taps and not raid.client.skills


def test_long_cutscene_does_not_repeat_the_brothers_opening():
    r = setup_raid(WarPractice)
    r.member.damage_bar = lambda f: (433, 0)
    fight = SquadFight(r)
    f = scene(WarPractice, 'kinkaku')
    assert fight.command(f, 0) == 'wait'
    assert fight.command(f, 1.4) == (602, 806, 860)
    previous = fight.battle
    assert fight.command(f, 7.8) is None
    assert fight.battle is previous and fight.started == 0


def test_flag_in_second_seat_overrides_order_even_after_two_loading_frames():
    f = WarPractice.frame_type(member('twelve').bgr)
    f.bgr[410:467, 267:324, 2] = markers()['room_captain_flag'] * 220
    r = setup_raid(WarPractice)
    for seat in ((3, 1), (3, 2), (3, 3)):
        r.seat = seat
        r.squad_leader = f.captain_at(seat)
        captain = SquadFight(r).captain
        captain.transition(seat[1])
        captain.transition(seat[1])
        assert bool(captain.is_captain) == (seat == (3, 2))


def named_home(seed=193, dy=0):
    home = home_screen()
    strokes = np.random.default_rng(seed).integers(0, 2, size=(19, 104), dtype=np.uint8) * 245
    home.bgr[16+dy:35+dy, 226:330] = strokes[..., None]
    return home


def test_retry_waits_for_profile_to_slide_in_before_opening_rewards():
    home = home_screen()
    ready = named_home()
    r = setup_raid(WarPractice, home, ready, named_home(), selected(WarPractice, '普通'))
    assert r.select(home).page == 'war'
    assert r.member.matches_profile(RaidMember.from_home(ready))
    assert r.client.taps == [(1845, 537), (1132, 657)]


@pytest.mark.parametrize('cls', RAIDS)
@pytest.mark.parametrize('start', ['hall', 'menu', 'selected'])
def test_first_entry_outside_home_checks_profile_before_squad_practice(cls, start):
    home = named_home()
    chosen = selected(cls, '修罗')
    menu = scene(cls, 'menu', 'back', 'challenge', cross=(1345, 46))
    first = {'hall': hall(), 'menu': menu, 'selected': chosen}[start]
    exits = [] if start == 'hall' else [hall()]
    free = scene(cls, 'no_reward', 'cancel', 'confirm')
    r = setup_raid(cls, *exits, home, home, named_home(), menu, chosen, free,
                   lobby(cls, '修罗'), mode='修罗')
    r.member = None
    assert r.enter(r.select(first), True).page == 'teams'
    assert r.member.matches_profile(RaidMember.from_home(home))
    assert r.client.taps[:len(exits)+1] == [(167, 1021)] * len(exits) + [(1857, 51)]


@pytest.mark.parametrize('cls', RAIDS)
@pytest.mark.parametrize('dy', [-8, -7, -6, -4, 4])
def test_squad_retry_does_not_replace_a_confirmed_name_with_a_sliding_profile(cls, dy):
    moved = named_home(dy=dy)
    assert RaidMember.from_home(moved) is not None
    r = setup_raid(cls, moved, named_home(dy=1), selected(cls, '普通'))
    r.confirmed_member = r.member = RaidMember.from_home(named_home())
    assert r.select(moved).page == cls.frame_type.selected_page
    assert r.member is r.confirmed_member
    assert r.client.taps == [(1845, 537), (1132, 657)]


@pytest.mark.parametrize('cls', RAIDS)
def test_squad_first_profile_needs_two_consecutive_aligned_names(cls):
    home = named_home()
    ready = named_home()
    r = setup_raid(cls, home, home_screen(), home, ready)
    r.member = None
    confirmed, member = r._home_profile(named_home(dy=-4))
    assert confirmed is ready and member.matches_profile(RaidMember.from_home(home))
    assert not r.client.taps


@pytest.mark.parametrize('wrong', ['shift', 'other', 'suffix', 'truncated', 'blank'])
def test_squad_retry_stops_without_tapping_when_the_previous_name_is_not_confirmed(wrong):
    home = named_home()
    other = named_home(seed=491)
    if wrong == 'shift':
        home = named_home(dy=4)
    elif wrong == 'other':
        home = other
    elif wrong == 'suffix':
        home.bgr[16:35, 320:330] = other.bgr[16:35, 320:330]
    elif wrong == 'truncated':
        home.bgr[16:35, 299:330] = 0
    else:
        home.bgr[11:40, 222:402] = 255
    assert RaidMember.from_home(home) is not None
    r = setup_raid(WarPractice, *[home] * 16)
    r.confirmed_member = r.member = RaidMember.from_home(named_home())
    with pytest.raises(VisualError, match='昵称'):
        r.select(home)
    assert not r.client.taps and 8 <= r.client.time < 9


def test_blank_bright_transition_cannot_confirm_itself_as_a_name():
    home = named_home()
    home.bgr[11:40, 222:402] = 255
    player = RaidMember.from_home(home)
    assert player is not None and not player.matches_profile(player)


@pytest.mark.parametrize('damage', [None, (433, 0), (480, 36)])
def test_squad_retry_can_only_reuse_a_template_that_identified_a_damage_row(damage):
    r = setup_raid(WarPractice)
    r.member.damage_bar = lambda f: damage
    fight = SquadFight(r)
    fight.command(scene(WarPractice, 'kinkaku'), 0)
    assert r.confirmed_member is (None if damage is None else r.member)


def test_squad_new_run_cannot_inherit_a_previous_confirmed_profile():
    r = setup_raid(BeastPractice, scene(BeastPractice, 'mission', 'beast_shura_mission'),
                   hall(), *[home_screen()] * 18)
    r.member = r.confirmed_member = RaidMember.from_home(named_home())
    with pytest.raises(VisualError, match='当前任务未完成'):
        r.run(180)
    assert r.confirmed_member is None and r.member is None
    with pytest.raises(VisualError, match='昵称'):
        r.run(180)
    assert r.confirmed_member is None and r.member is None
    assert r.client.taps == [(1857, 51)]


def test_first_entry_does_not_leave_an_active_squad_challenge():
    r = setup_raid(WarPractice)
    r.member = None
    with pytest.raises(VisualError, match='无奖励'):
        r.enter(r.select(selected(WarPractice, '修罗', 'active')), True)
    assert not r.client.taps


def test_no_profile_returns_without_opening_any_room():
    home = home_screen()
    r = setup_raid(WarPractice, *[home] * 16)
    with pytest.raises(VisualError, match='昵称'):
        r.select(home)
    assert not r.client.taps
