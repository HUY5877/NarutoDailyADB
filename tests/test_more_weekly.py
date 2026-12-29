from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from more_frames import NOON, Replay, all_tiers, calendar, incomplete, lobby, menu, paste, screen, tiers
from naruto_daily.common.visual import VisualError
from naruto_weekly.more import runner, run_more, Summary
from naruto_weekly.more.__main__ import main
from naruto_weekly.more.match import play_match
from naruto_weekly.more.navigation import enter_mode, idle_lobby, open_tasks, return_to_menu
from naruto_weekly.more.rewards import TIERS, claimable, collect_weekly, stamps, weekly
from naruto_weekly.more.rules import BEIJING, Card, RULES, eligible, period
from naruto_weekly.more.vision import Frame, stable_cards


def run_replay(monkeypatch, device, mode='auto', **kwargs):
    monkeypatch.setattr(runner, 'Session', lambda client: client.session)
    return run_more(device, mode, **kwargs)


def test_time_and_calendar_are_both_required():
    status = calendar().calendar
    cards = menu().cards
    assert status == {'duel': 'permanent', 'squad': 'current', 'bond': 'next', 'brawl': 'closed'}
    assert eligible(status, cards, NOON - timedelta(microseconds=1)) == ['duel']
    assert eligible(status, cards, NOON.astimezone(timezone.utc)) == ['duel', 'squad']
    assert eligible(status, cards, NOON + timedelta(hours=12)) == ['duel']
    assert eligible(status, cards, NOON, mode='squad') == ['squad']
    assert eligible(status, cards, NOON, blocked={'duel'}) == ['squad']
    assert eligible(status, cards, NOON, mode='team') == []
    # 即使下一轮这些入口变成「本周开放」，也不借用别的玩法。
    assert eligible({'brawl': 'current'}, {'brawl': cards['duel']}, NOON) == []
    assert eligible({'duel': 'next', 'squad': 'closed'}, cards, NOON) == []
    assert eligible(status, {'duel': Card((310, 520), 'unreadable')}, NOON) == []


def test_midnight_and_monday_five_are_two_distinct_boundaries():
    monday = datetime(2026, 12, 28, tzinfo=BEIJING)
    sunday = monday - timedelta(seconds=1)
    before = monday + timedelta(hours=4, minutes=59)
    refresh = monday + timedelta(hours=5)
    assert period(sunday) != period(monday)
    assert period(monday) == period(before)
    assert period(before) != period(refresh)
    assert period(refresh) == period(refresh.astimezone(timezone.utc))


def test_moving_card_or_changed_text_requires_a_new_observation():
    cards = menu().cards
    assert stable_cards(cards, cards) == cards
    for new in [Card((370, 598), 'all_day'), Card((360, 598), 'noon')]:
        assert not stable_cards(cards, dict(cards, duel=new))
    assert not stable_cards(cards, {'duel': cards['duel']})
    changed = screen('menu', 'menu_task', 'menu_calendar')
    paste(changed, 'card_duel', x=1000)
    paste(changed, 'all_day', x=1050)
    assert changed.cards['duel'].center == (1098, 598)


def test_rotated_calendar_and_unrecognized_first_page_still_find_the_requested_card():
    moved = screen('current', 'permanent')
    paste(moved, 'name_duel', x=590)
    paste(moved, 'name_team', x=313)
    assert moved.calendar == {'duel': 'current', 'team': 'permanent'}
    unknown = screen('menu', 'menu_task', 'menu_calendar').bgr
    known = menu().bgr
    device = Replay(unknown, moved.bgr, unknown, unknown, known, known, lobby('duel').bgr)
    assert enter_mode(device.session, 'duel', period(NOON)) == 'duel'
    assert device.inputs[-2:] == [(415, 630, 1460, 630, 550), (360, 598)]


def test_unavailable_explicit_mode_does_not_match_another_game():
    m = menu().bgr
    device = Replay(m, calendar().bgr, m, m)
    device.date = NOON - timedelta(seconds=1)
    with pytest.raises(VisualError, match='没有符合'):
        enter_mode(device.session, 'squad', period(NOON))
    assert device.inputs == [(1808, 707), (1840, 55)]


def test_closed_toast_falls_back_only_in_auto():
    m = menu().bgr
    blocked = screen('closed_toast').bgr
    device = Replay(m, calendar().bgr, m, m, blocked, m, m, lobby('squad').bgr)
    assert enter_mode(device.session, 'auto', period(NOON)) == 'squad'
    assert device.inputs[-2:] == [(360, 598), (863, 598)]
    device = Replay(m, calendar().bgr, m, m, blocked)
    with pytest.raises(VisualError, match='没有符合'):
        enter_mode(device.session, 'duel', period(NOON))
    assert (863, 598) not in device.inputs


def test_wrong_room_and_midnight_do_not_start_a_match():
    m = menu().bgr
    device = Replay(m, calendar().bgr, m, m, lobby('team').bgr)
    with pytest.raises(VisualError, match='卡片不符'):
        enter_mode(device.session, 'duel', period(NOON))
    assert device.inputs[-1] == (360, 598)
    device = Replay(lobby('duel').bgr)
    device.date += timedelta(days=1)
    assert not play_match(device.session, 'duel', period(NOON))
    assert device.inputs == []


@pytest.mark.parametrize('mode', RULES)
def test_each_room_has_its_own_weekly_task_entry(mode):
    room = lobby(mode).bgr
    device = Replay(room, incomplete().bgr, room, menu().bgr)
    assert weekly(open_tasks(device.session))
    return_to_menu(device.session)
    assert device.inputs == [RULES[mode].task, (1800, 525),
                             (1850, 72) if mode == 'hundred' else (126, 1009)]


def test_queued_and_dimmed_rooms_are_not_idle():
    for mode, overlay in [('squad', 'queue_squad'), ('hundred', 'queue_hundred'),
                          ('hundred', 'hundred_wait'), ('hundred', 'matched_hundred')]:
        assert not idle_lobby(lobby(mode, overlay))
    assert not idle_lobby(Frame(lobby('duel').bgr // 2))
    with pytest.raises(VisualError, match='1920'):
        Frame(np.zeros((720, 1280, 3), np.uint8))


def test_stamps_need_both_value_and_claimed_mark():
    first = tiers(1, skip=3, last=False)
    paste(first, 'tier_3', x=1030)
    assert set(stamps(first)) == {100, 200, 400, 500}
    assert not claimable(first)
    assert not stamps(screen('last_stamp'))
    assert set().union(*(stamps(Frame(bgr)) for bgr in all_tiers())) == TIERS


def test_full_score_and_one_stamp_are_insufficient(monkeypatch):
    page = tiers(1, skip=3).bgr
    device = Replay(page, page, tiers(16).bgr, page)
    with pytest.raises(VisualError, match='尚未核实'):
        run_replay(monkeypatch, device)
    assert all(len(action) == 5 for action in device.inputs)


def test_reverse_sweep_recovers_a_missed_tier():
    pages = [tiers(i, skip=9).bgr for i in (1, 6, 11, 16)]
    device = Replay(*pages, tiers(7).bgr)
    assert collect_weekly(device.session, device.session.read())
    assert device.inputs[-1][2] > device.inputs[-1][0]


def test_week_change_mid_scroll_discards_old_claims_and_reopens_tasks(monkeypatch):
    class WeekChange(Replay):
        def swipe(self, *points):
            super().swipe(*points)
            self.date += timedelta(seconds=1)

    m = menu().bgr
    device = WeekChange(tiers(1).bgr, tiers(6).bgr, m, m, incomplete().bgr)
    device.date = datetime(2026, 12, 28, 4, 59, 59, tzinfo=BEIJING)
    assert run_replay(monkeypatch, device, 'claim') == Summary(0, False)
    assert device.inputs[1:] == [(1800, 525), (1812, 1030)]


def test_unreadable_score_and_wrong_task_never_mean_incomplete():
    device = Replay(screen('points', 'challenge').bgr)
    with pytest.raises(VisualError, match='不一致'):
        collect_weekly(device.session, device.session.read())
    assert not weekly(screen('points', 'full'))
    assert not device.inputs


def test_bulk_claim_uses_left_button_and_verifies_every_box(monkeypatch):
    frame = tiers(16, last=False)
    frame.bgr[875:933, 1566:1646] = (0, 224, 251)
    pages = all_tiers()
    device = Replay(frame.bgr, screen('multi_claim', 'claim_all').bgr, *pages)
    assert run_replay(monkeypatch, device) == Summary(0, True)
    assert device.inputs[:2] == [(1600, 920), (780, 678)]
    assert all(len(p) == 5 for p in device.inputs[2:])


def test_single_small_chest_goes_directly_back_to_tasks(monkeypatch):
    frame = incomplete()
    paste(frame, 'glow')
    frame.bgr[866:889, 732:789] = (35, 243, 255)
    plain = incomplete().bgr
    device = Replay(frame.bgr, plain, plain)
    assert run_replay(monkeypatch, device, 'claim') == Summary(0, False)
    assert device.inputs == [(761, 917)]


def test_unrecognized_bulk_claim_button_does_not_select_a_neighbor():
    frame = tiers(16, last=False)
    frame.bgr[875:933, 1566:1646] = (0, 224, 251)
    device = Replay(frame.bgr, screen('multi_claim').bgr)
    with pytest.raises(VisualError, match='未确认一键领取'):
        collect_weekly(device.session, device.session.read())
    assert device.inputs == [(1600, 920)]


def test_full_week_stops_before_calendar_or_match(monkeypatch):
    home = screen('home', 'home_arena').bgr
    device = Replay(home, home, screen('arena').bgr, menu().bgr, *all_tiers())
    assert run_replay(monkeypatch, device) == Summary(0, True)
    assert device.inputs[:3] == [(464, 599), (1555, 947), (1812, 1030)]
    assert all(len(p) == 5 for p in device.inputs[3:])


def test_recheck_after_final_match_even_if_limit_reached(monkeypatch):
    m, room = menu().bgr, lobby('duel').bgr
    device = Replay(incomplete().bgr, m, m, calendar().bgr, m, m, room, room,
                    screen('fist').bgr, room, room, room, *all_tiers())
    assert run_replay(monkeypatch, device, max_matches=1) == Summary(1, True)
    assert device.inputs.count(RULES['duel'].start) == 1
    assert device.inputs.count(RULES['duel'].task) == 1


def test_claim_only_and_run_limits(monkeypatch, capsys):
    assert runner.match_limit('auto', None) == 40
    assert runner.match_limit('team', None) == 1
    assert run_replay(monkeypatch, Replay(incomplete().bgr), max_matches=0) == Summary(0, False)
    for mode, limit in [('unknown', 1), ('auto', -1), ('claim', 1)]:
        with pytest.raises(ValueError):
            run_more(None, mode, max_matches=limit)
    assert main(['auto', '--dry-run', '--adb-path', 'does-not-exist']) == 0
    output = capsys.readouterr().out
    assert all(rule.title in output for rule in RULES.values())
