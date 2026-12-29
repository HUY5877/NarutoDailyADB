import numpy as np
import pytest

from more_frames import NOON, Replay, lobby, paste, screen
from naruto_daily.common.visual import VisualError
from naruto_weekly.more import combat
from naruto_weekly.more.combat import (
    ASSISTS, ATTACK, FIRST, SCROLL, SECOND, SUMMON, Combat, Move, minimap, send,
)
from naruto_weekly.more.draft import Selector, candidates, draft
from naruto_weekly.more.match import Match, phase, play_match
from naruto_weekly.more.rewards import collect_achievements
from naruto_weekly.more.rules import RULES, period


def ready_tile(frame, x, y):
    frame.bgr[y-42:y+42, x-42:x+42] = (40, 155, 215)


@pytest.mark.parametrize('title, button, count', [
    ('duel_ban', 'duel_ban_button', 12), ('duel_pick', 'duel_confirm', 12),
    ('duel_ban_scroll', 'duel_ban_button', 9), ('duel_scroll', 'duel_confirm', 9),
    ('squad_ban', 'squad_confirm_ban', 20), ('squad_pick', 'squad_confirm_pick', 20),
])
def test_draft_requires_stage_and_corresponding_button(title, button, count):
    mode = title.split('_')[0]
    assert draft(screen(title), mode) is None
    assert draft(screen(button), mode) is None
    frame = screen(title, button)
    stage = draft(frame, mode)
    assert stage.name == title
    assert len(stage.cells) == count


def test_duel_avoids_used_tiles_and_does_not_submit_after_turn_changes():
    frame = screen('duel_pick', 'duel_confirm')
    ready_tile(frame, 960, 471)
    frame.bgr[429:513, 775:859] = 220  # 灰色的已选项
    stage = draft(frame, 'duel')
    assert candidates(frame, stage) == [(960, 471)]
    waiting = screen('duel_wait', 'duel_confirm')
    assert draft(waiting, 'duel') is None
    device = Replay(frame.bgr, waiting.bgr)
    Selector().choose(device.session, device.session.read(), 'duel', stage)
    assert device.inputs == [(960, 471)]


def test_duel_scroll_skip_ban_and_both_player_marks():
    frame = screen('duel_scroll', 'duel_confirm', 'scroll_used_1', 'scroll_used_2',
                   'scroll_ban_red', 'scroll_ban_blue')
    options = candidates(frame, draft(frame, 'duel'))
    assert len(options) == 5
    assert not {(824, 499), (824, 647), (1094, 647), (1094, 794)}.intersection(options)


def test_repeated_draft_tries_a_new_cell_if_the_first_did_not_work():
    frame = screen('squad_pick', 'squad_confirm_pick')
    for x in (679, 819):
        ready_tile(frame, x, 348)
    device = Replay(*[frame.bgr] * 4)
    selector = Selector()
    stage = draft(frame, 'squad')
    for _ in range(2):
        selector.choose(device.session, device.session.read(), 'squad', stage)
    assert device.inputs == [(679, 348), stage.confirm, (819, 348), stage.confirm]


def team_page(title, tab, submit):
    frame = screen(title, 'tab_' + tab, submit)
    # 保留页签的实际亮度纹理，同时模拟黄色高亮。
    x = {'ninja': 187, 'scroll': 324, 'summon': 475}[tab]
    patch = frame.bgr[988:1034, x-47:x+47]
    patch[:, :, 0] = np.minimum(patch[:, :, 0], 120)
    patch[patch[:, :, 1] > 145, 2] = 240
    patch[patch[:, :, 1] > 145, 1] = 210
    return frame


@pytest.mark.parametrize('tab', ['ninja', 'scroll', 'summon'])
def test_team_stage_depends_on_highlight_and_skips_locked_items(tab):
    frame = team_page('team_pick', tab, 'team_next')
    assert draft(screen('team_pick', 'team_next', 'tab_' + tab), 'team') is None
    if tab == 'ninja':
        ready_tile(frame, 1076, 752)
        paste(frame, 'unowned')
    else:
        ready_tile(frame, 1039, 750)
        paste(frame, 'blue_flag')
    stage = draft(frame, 'team')
    assert stage.name == 'team_' + tab
    assert candidates(frame, stage) == []


def test_team_ban_is_submitted_once_only():
    initial = team_page('team_ban', 'ninja', 'team_select')
    ready_tile(initial, 194, 752)
    selected = team_page('team_ban', 'ninja', 'team_submit')
    device = Replay(initial.bgr, selected.bgr, initial.bgr)
    selector = Selector()
    stage = draft(initial, 'team')
    for _ in range(2):
        selector.choose(device.session, device.session.read(), 'team', stage)
    assert device.inputs == [(194, 752), stage.confirm]


def test_respond_to_assist_then_use_two_skills_and_attack_only():
    device = Replay(screen('assist').bgr, screen('fist').bgr, screen('palm', 'sealed').bgr)
    match = Match('squad')
    assert not match.advance(device.session, device.session.read(), None)
    assert device.inputs == [(1659, 797)]
    assert match.combat.decide(device.session.read(), device.t) == (FIRST, SECOND, ATTACK)
    device.wait(10)
    assert match.combat.decide(device.session.read(), device.t) == (FIRST, SECOND, ATTACK)


def test_squad_can_call_each_teammate_once_and_respects_cooldown():
    combatant = Combat('squad')
    frame = screen('palm')
    for x, y in ASSISTS:
        ready_tile(frame, x, y)
    moves = [combatant.decide(frame, t) for t in range(51)]
    assert moves[4] == (ASSISTS[0],)
    assert moves[25] == (ASSISTS[1],)
    assert [m for m in moves if len(m) == 1] == [(ASSISTS[0],), (ASSISTS[1],)]
    assert all(SCROLL not in m and SUMMON not in m for m in moves)


def test_mode_specific_buttons_and_y_alignment(monkeypatch):
    frame = screen('fist')
    assert SUMMON not in Combat('duel').decide(frame, 0)
    assert SCROLL in Combat('duel').decide(frame, 0)
    assert SUMMON in Combat('team').decide(frame, 0)
    monkeypatch.setattr(combat, 'feet', lambda f: ((650, 930), (702, 709)))
    assert Combat('duel').decide(frame, 0) == Move(0, -130)
    assert Combat('duel').decide(screen(), 1) is None


def test_hundred_pick_is_independent_of_card_order():
    for x, y in [(1349, 716), (1429, 826)]:
        frame = screen('hundred_pick')
        ready_tile(frame, 243, 716)
        ready_tile(frame, x, y)
        frame.bgr[y-62:y-20, x-32:x+32] = (65, 44, 171)
        assert candidates(frame, draft(frame, 'hundred'))[0] == (x, y)


def test_hundred_flees_immediately_even_if_a_box_is_nearby():
    frame = screen('fist', 'chest_lock')
    frame.bgr[983:1010, 843:911] = (21, 49, 190)
    frame.bgr[994:1005, 863:880] = (225, 186, 37)
    assert minimap(frame) == ((0, 1), {(0, 1)})
    combatant = Combat('hundred')
    assert combatant.decide(frame, 1) == Move(0, -150, 480)
    frame.bgr[994:1005, 863:880] = 255  # 小人闪烁
    assert combatant.decide(frame, 1.8) == Move(0, -150, 480)


def test_team_registration_dice_and_spectator_do_not_receive_combat_taps():
    device = Replay(screen('volunteer').bgr, screen('registered').bgr, screen('roll').bgr,
                    screen('spectator', 'fist').bgr, screen('team_score', 'fist').bgr,
                    screen('fist').bgr, screen('arena').bgr, screen('arena').bgr)
    match = Match('team')
    for _ in range(6):
        assert not match.advance(device.session, device.session.read(), None)
    assert match.advance(device.session, device.session.read(), None)
    assert device.inputs == [(951, 749), (953, 1010)]


@pytest.mark.parametrize('mode', ['squad', 'team'])
def test_ready_is_only_tapped_once_even_if_the_button_stays(mode):
    frame = screen(mode + '_ready')
    device = Replay(frame.bgr, frame.bgr)
    match = Match(mode)
    for _ in range(2):
        assert not match.advance(device.session, device.session.read(), None)
    assert device.inputs == [frame.find(mode + '_ready')]


def test_fast_combat_channel_stops_during_a_batch_when_frame_expires():
    device = Replay(screen('palm').bgr)
    device.session.read()

    class Channel:
        def tap_at(self, command, *, can_send):
            if not can_send():
                return False
            device.inputs.append(command)
            device.wait(1.3)
            return True

    send(device.session, Channel(), (ATTACK, FIRST), 1)
    assert device.inputs == [(ATTACK, FIRST)]


def test_unidentified_page_times_out_without_restarting_or_blind_taps():
    device = Replay(lobby('duel').bgr, screen().bgr)
    device.session.pause = lambda seconds: device.wait(1 if seconds > .5 else 800)
    with pytest.raises(VisualError, match='未继续匹配'):
        play_match(device.session, 'duel', period(NOON))
    assert device.inputs == [RULES['duel'].start]


def test_promoted_hundred_waits_in_lobby_then_reselects_without_rematching():
    room = lobby('hundred').bgr
    game = screen('fist').bgr
    choose = screen('hundred_pick')
    ready_tile(choose, 243, 716)
    device = Replay(room, game, screen('promoted').bgr, lobby('hundred', 'hundred_wait').bgr,
                    room, choose.bgr, choose.bgr, game, screen('hundred_end', 'hundred_share').bgr,
                    room, room, screen('achievement').bgr)
    assert play_match(device.session, 'hundred', period(NOON))
    assert device.inputs.count(RULES['hundred'].start) == 1
    assert (956, 966) in device.inputs and (243, 716) in device.inputs
    assert (1120, 971) in device.inputs
    assert device.inputs[-2:] == [(1807, 746), (1560, 526)]


def test_hundred_achievement_must_show_reward_before_next_claim():
    device = Replay(lobby('hundred').bgr, screen('achievement', 'achievement_claim').bgr,
                    screen('achievement_reward').bgr, screen('achievement').bgr)
    device.session.read()
    collect_achievements(device.session)
    assert device.inputs == [(1807, 746), (1101, 270), (1575, 939), (1560, 526)]


def test_stale_frames_and_unknown_pages_are_not_clicked():
    device = Replay(screen('palm').bgr)
    device.session.read()
    device.wait(3)
    send(device.session, None, (ATTACK,), 1)
    with pytest.raises(VisualError, match='过期'):
        device.session.tap((1, 1))
    assert phase(screen(), 'duel') == 'wait'
    assert phase(screen('hundred_end'), 'hundred') == 'wait'
    assert not device.inputs
