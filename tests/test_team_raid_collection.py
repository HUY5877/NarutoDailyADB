"""珍品阁自动收藏会盖住团本结算或大厅。只用界面字样回放，不连接设备。"""
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import cv2
import pytest

from naruto_daily.common.adb_client import AdbClient
from naruto_daily.common.execution import DailyDeadlineExceeded, execution_scope
from naruto_team_raid import vision
from naruto_team_raid.limbo.raid import LimboRaid
from naruto_team_raid.settlement import settlement_reporting
from naruto_team_raid.shinobi_war.raid import WarRaid
from naruto_team_raid.tailed_beasts.raid import BeastRaid
from naruto_team_raid.ten_tails.raid import Raid
from test_limbo import stamp
from test_limbo_raid import fight, raid, screen, selected
from test_team_raid_missions import CHALLENGE, LAST, MATCH, panel, start, teams
from test_ten_tails import Device, hall, home_screen, member, picture


LABELS = ('collection_title', 'collection_text', 'collection_confirm')
OK = (980, 880)


@pytest.mark.parametrize('cls,title', [
    (LimboRaid, 'limbo_result'), (Raid, 'victory'), (WarRaid, 'war_result'), (BeastRaid, 'beast_result'),
])
def test_collection_during_battle_only_sends_the_later_verified_result(cls, title):
    popup = cls.frame_type(picture(*LABELS).bgr)
    won = cls.frame_type(picture(title, 'clear_time', 'back').bgr)
    r = start(cls, teams(cls), cls.frame_type(member().bgr), picture('skip'), popup, popup, popup,
              *[hall()] * 6, picture(), won, won)
    sent = []
    with settlement_reporting(sent.append):
        assert r.run(360, practice=False) == 'cleared'
    assert r.client.taps == [CHALLENGE, MATCH, OK]
    assert not r.client.moves and not r.client.skills
    assert sent == [cv2.imencode('.jpg', won.bgr, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes()]


def test_limbo_collection_over_hall_rechecks_original_challenge_without_paying_or_rematching():
    popup = screen(*LABELS, 'hall', cross=(1393, 38))
    home = home_screen()
    r = start(LimboRaid, teams(LimboRaid), member(), screen('skip'), fight(), *[popup] * 4,
              *[hall()] * 13, home, home, selected('active'), panel(3, cls=LimboRaid),
              screen('completed'), hall(), home)
    sent = []
    with settlement_reporting(sent.append):
        assert r.run(360, practice=False) == 'claimed'
    assert not sent
    assert r.client.taps == [CHALLENGE, MATCH, OK, (1857, 51), (1845, 537), (1132, 657),
                             CHALLENGE, LAST, (1533, 827), (1857, 51)]


def test_collection_during_clear_check_waits_for_victory_then_stops():
    r = Device(picture(*LABELS), picture(*LABELS), hall(), picture(), picture('victory', 'clear_time', 'back')).raid()
    assert r.finish(practice=False) == 'cleared'
    assert r.client.taps == [OK]


@pytest.mark.parametrize('index', [0, 1])
def test_collection_during_pending_reward_preserves_progress(index):
    frames = [panel(3), picture('completed')]
    frames[index:index] = [picture(*LABELS)] * 2
    r = Device(*frames, hall(), home_screen()).raid()
    assert r.run(360, practice=False) == 'claimed'
    expected = [LAST, (1533, 827), (1857, 51)]
    expected.insert(index, OK)
    assert r.client.taps == expected


@pytest.mark.parametrize('missing', LABELS)
def test_partial_collection_never_taps(missing):
    partial = screen(*(name for name in LABELS if name != missing))
    assert partial.page != 'collection_reward'
    r = raid(partial, partial, hall())
    assert r.wait('hall').page == 'hall' and not r.client.taps


def test_collection_follows_the_rechecked_button_and_preserves_other_dialogs():
    shifted = screen('collection_title', 'collection_text')
    stamp(shifted, 'collection_confirm', (679, 634))
    r = raid(screen(*LABELS), shifted, screen('disband', 'confirm', 'cancel'))
    assert r.wait('disband').page == 'disband'
    assert r.client.taps == [(987, 885)]


def test_native_popup_disappears_before_adb_confirmation(monkeypatch):
    native = SimpleNamespace(failed=False, was_black=False)
    monkeypatch.setattr(vision, 'open_frames', lambda adb, serial: nullcontext(native))
    client = AdbClient(Path('adb.exe'))
    reads, taps = [], []
    client.tap = lambda *point: taps.append(point)
    popup = picture(*LABELS)
    cost = picture('question', 'cost', 'confirm', 'cancel')

    def capture(client, reader=None):
        reads.append(reader)
        return popup if reader is native else cost

    monkeypatch.setattr(vision.Frame, 'capture', staticmethod(capture))
    elapsed = []
    r = Raid(client, lambda: sum(elapsed), elapsed.append)
    with execution_scope(5, clock=r.clock, sleep=r.sleep), vision.live_frames(r) as read:
        assert r.dismiss_collection(read()) is cost
    assert reads == [native, native, None] and not taps


def test_collection_rechecks_without_rapid_taps_or_extending_the_deadline():
    popup = screen(*LABELS)
    r = raid()
    r.frame = lambda: popup
    with pytest.raises(DailyDeadlineExceeded), execution_scope(4, clock=r.clock, sleep=r.sleep):
        r.wait('hall')
    assert r.client.taps == [OK] and r.clock() == 4
