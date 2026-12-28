"""用已有的奖励页截图回放团本入口，不启动模拟器、不消耗挑战券。"""
import logging

import cv2
import pytest

from naruto_daily.common.execution import DailyDeadlineExceeded, execution_scope
from naruto_daily.common.visual import VisualError
from naruto_daily.login_service.log_events import ProtocolLogHandler
from naruto_team_raid.limbo.raid import LimboRaid
from naruto_team_raid.messages import RAID_CARD_COMPLETED_MESSAGE
from naruto_team_raid.shinobi_war.raid import WarRaid
from naruto_team_raid.tailed_beasts.raid import BeastRaid
from naruto_team_raid.ten_tails.raid import Raid
from test_squad_practice import named_home
from test_team_raid_reconnect import squad_map
from test_ten_tails import ROOT, Device, menu, picture


def rewards(name):
    return (ROOT / 'tests' / 'fixtures' / f'reward_cards_{name}.png').read_bytes()


def completed_card():
    # 保留「消耗团本挑战券」标题和相邻的前往按钮，只替换下方状态区。
    card = cv2.imread(str(ROOT / 'tests/fixtures/reward_cards_moved.png'))
    done = cv2.imread(str(ROOT / 'tests/fixtures/reward_cards_completed.png'))
    card[522:740, 956:1256] = done[522:740, 679:979]
    return cv2.imencode('.png', card)[1].tobytes()


@pytest.mark.parametrize('name,x', [('near', 615), ('moved', 1132), ('stuck', 1667)])
def test_only_taps_the_raid_card_then_waits_for_selection(name, x):
    device = Device(picture(), menu('one'))
    device.screenshot = lambda: rewards(name)
    assert device.raid().select(picture('home_fixed', 'rewards')).page == 'ten'
    assert device.taps == [(1845, 537), (x, 657)]
    assert not device.moves


@pytest.mark.parametrize('cls', [WarRaid, BeastRaid, Raid, LimboRaid])
@pytest.mark.parametrize('on_recheck', [False, True])
def test_completed_card_ends_without_entering_or_matching(cls, on_recheck, caplog):
    home = named_home()
    device = Device(home, home)
    screenshots = iter([rewards('moved')] * (1 + on_recheck) + [completed_card()])
    device.screenshot = lambda: next(screenshots)
    options = {'difficulty': '修罗'} if cls in (WarRaid, BeastRaid) else {}
    raid = cls(device, lambda: device.time, device.sleep, **options)
    raid.frame = device.frame
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        assert raid.run(360, practice=False) == 'skipped'
    assert device.taps == [(1845, 537)]
    assert not device.moves and not device.connected
    record, = [r for r in caplog.records if r.getMessage() == RAID_CARD_COMPLETED_MESSAGE]
    events = []
    ProtocolLogHandler(events.append).emit(record)
    assert events[0]['raidCardCompleted'] is True and 'raidAlreadyRunning' not in events[0]
    assert (events[0]['actionIndex'], events[0]['actionTotal']) == (0, raid.final_step)


def test_unrelated_completed_cards_do_not_skip_a_raid_or_bypass_the_reward_page():
    device = Device(picture('home_fixed', 'rewards'))
    device.screenshot = lambda: rewards('completed')
    with pytest.raises(VisualError, match='未能确认.*任务状态'):
        device.raid().run(360, practice=False)
    assert device.taps == [(1845, 537)] and device.time == 120.2
    assert device.moves and all(y == 550 for _, y, *_ in device.moves)


def test_reward_search_cannot_extend_the_shared_deadline():
    device = Device()
    device.screenshot = lambda: rewards('completed')
    with pytest.raises(DailyDeadlineExceeded, match='总时限'):
        with execution_scope(7, clock=lambda: device.time, sleep=device.sleep):
            device.raid().select(picture('home_fixed', 'rewards'))
    assert device.time == 7 and device.taps == [(1845, 537)]


def test_old_battle_after_go_now_still_stops_before_challenge():
    old = squad_map()
    device = Device(picture('home_fixed', 'rewards'), picture(), old, old)
    device.screenshot = lambda: rewards('moved')
    assert device.raid().run(360, practice=False) == 'skipped'
    assert device.taps == [(1845, 537), (1132, 657)]
    assert not device.moves and not device.connected
