"""原挑战入口丢点击、换队和迟到弹窗的离线回放。"""
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from naruto_daily.common.adb_client import AdbClient
from naruto_daily.common.execution import DailyDeadlineExceeded, execution_scope
from naruto_daily.common.visual import VisualError
from naruto_team_raid import vision
from naruto_team_raid.ten_tails.raid import Raid
from test_limbo_raid import lobby as limbo_lobby, raid as limbo_raid, selected as limbo_selected
from test_squad_practice import lobby as squad_lobby, setup_raid
from test_team_raid_formal import SHURA, active
from test_ten_tails import Device, dialog, hall, home_screen, lobby, member, menu, picture


CHALLENGE = (1693, 900)
MATCH = (1289, 885)


@pytest.mark.parametrize('retry', [False, True])
@pytest.mark.parametrize('missed', [1, 2])
def test_active_challenge_retries_only_after_three_stable_seconds(retry, missed):
    chosen = menu('active', 'one')
    device = Device()
    raid = device.raid()
    attempts = []

    def tap(x, y):
        assert (x, y) == CHALLENGE
        attempts.append(device.time)

    device.tap = tap
    raid.frame = lambda: chosen if len(attempts) <= missed else lobby()
    assert raid.enter(chosen, False, retry=retry).page == 'teams'
    assert len(attempts) == missed + 1
    assert all(3 <= b - a < 5 for a, b in zip(attempts, attempts[1:]))


def test_active_retries_are_bounded_by_the_original_entry_and_task_deadlines():
    chosen = menu('active', 'one')
    device = Device()
    raid = device.raid()
    raid.frame = lambda: chosen
    raid._checking_entry = True
    with pytest.raises(VisualError, match='原挑战入口等待超时，已补点 2 次'):
        raid.enter(chosen, False)
    assert device.taps == [CHALLENGE] * 3
    assert 65 <= device.time < 67

    device.time = 0
    device.taps.clear()
    with pytest.raises(DailyDeadlineExceeded):
        with execution_scope(3, clock=lambda: device.time, sleep=device.sleep):
            raid.enter(chosen, False)
    assert device.taps == [CHALLENGE]


def test_slow_recheck_cannot_tap_after_entry_deadline():
    chosen = menu('active')
    device = Device()
    raid = device.raid()

    def read():
        if device.time >= 3.75:
            device.sleep(16)
        return chosen

    raid.frame = read
    with pytest.raises(VisualError, match='已补点 0 次'):
        raid.enter(chosen, False)
    assert device.taps == [CHALLENGE]


@pytest.mark.parametrize('changed', [
    picture(), hall(), menu('one'), menu('active', 'cancel'), menu('active', 'confirm'),
    menu('active', 'level_below', 'system_locked'), limbo_selected('active'),
])
def test_interrupted_observations_do_not_add_up_to_a_retry(changed):
    chosen = menu('active')
    device = Device(*[chosen] * 5, changed, *[chosen] * 5, lobby())
    assert device.raid().enter(chosen, False).page == 'teams'
    assert device.taps == [CHALLENGE]


@pytest.mark.parametrize('practice', [False, True])
def test_fresh_entry_or_practice_never_enables_retries_when_active_appears_late(practice):
    device = Device(*[menu('active', 'one')] * 10, dialog('question', 'cost'), menu('one'), hall(), home_screen())
    chosen = menu('one') if practice else menu('zero_ticket')
    assert device.raid().enter(chosen, practice) is None
    assert device.taps == [CHALLENGE, (1133, 680), (167, 1021), (1857, 51)]


@pytest.mark.parametrize('late', ['teams', 'missions', 'cost', 'free'])
def test_adb_recheck_overrides_stale_active_frame_even_for_late_prompts(monkeypatch, late):
    chosen = menu('active', 'one')
    real = {'teams': lobby(), 'missions': picture('mission', 'ten'),
            'cost': dialog('question', 'cost'), 'free': dialog('no_reward')}[late]
    device = Device(chosen, hall(), home_screen())
    native = SimpleNamespace(failed=False, was_black=False)
    client = AdbClient(Path('adb.exe'))
    client.tap = device.tap
    raid = Raid(client, lambda: device.time, device.sleep)
    reads = []

    def capture(client, reader=None):
        if None in reads:
            return device.frame()
        reads.append(reader)
        return chosen if reader is native else real

    monkeypatch.setattr(vision, 'open_frames', lambda adb, serial: nullcontext(native))
    monkeypatch.setattr(vision.Frame, 'capture', staticmethod(capture))
    with vision.live_frames(raid):
        result = raid.enter(chosen, False, retry=True)
    assert len(reads) > 2 and reads[-1] is None
    if late in ('cost', 'free'):
        assert result is None
        assert device.taps == [CHALLENGE, (1133, 680), (167, 1021), (1857, 51)]
    else:
        assert result is real and device.taps == [CHALLENGE]


def test_limbo_can_reopen_without_a_second_ticket():
    chosen = limbo_selected('active', 'zero_ticket')
    raid = limbo_raid(*[chosen] * 9, limbo_lobby())
    assert raid.enter(chosen, False, retry=True).page == 'teams'
    assert raid.client.taps == [CHALLENGE] * 2


@pytest.mark.parametrize('cls', SHURA)
@pytest.mark.parametrize('same', [True, False])
def test_squad_retries_require_the_same_active_difficulty(cls, same):
    chosen = active(cls)
    later = chosen if same else active(cls, x=1026)
    raid = setup_raid(cls, *[later] * 9, squad_lobby(cls, '修罗'), mode='修罗')
    assert raid.enter(chosen, False, retry=True).page == 'teams'
    assert raid.client.taps == [CHALLENGE] * (2 if same else 1)


@pytest.mark.parametrize('destination', ['teams', 'ten', 'menu', 'hall', 'home'])
def test_kick_requeues_from_list_or_reopens_the_existing_raid_via_rewards(destination):
    old = member(code=1)
    chosen = menu('active', 'one')
    home = home_screen()
    other = picture('menu', 'back', 'challenge', cross=(1345, 46))
    dropped = {'teams': lobby(), 'ten': chosen, 'menu': other, 'hall': hall(), 'home': home}[destination]
    back = {'teams': [], 'ten': [hall(), home], 'menu': [hall(), home], 'hall': [home], 'home': []}[destination]
    reentry = [] if destination == 'teams' else [home, *[chosen] * 10, lobby()]
    device = Device(chosen, lobby(), old, *[dropped] * 7, *back, *reentry)
    raid = device.raid()

    class MatchingAgain(Exception):
        pass

    def stop_before_fight(x, y):
        device.taps.append((x, y))
        if device.taps.count(MATCH) == 2:
            raise MatchingAgain

    device.tap = stop_before_fight
    with pytest.raises(MatchingAgain):
        raid.run(360, practice=False, max_retries=1)
    assert old.room_code in raid.avoided
    assert (780, 680) not in device.taps and not device.moves
    if destination == 'teams':
        assert device.taps == [CHALLENGE, MATCH, MATCH]
    else:
        assert device.taps[-5:] == [(1845, 537), (1132, 657), CHALLENGE, CHALLENGE, MATCH]
