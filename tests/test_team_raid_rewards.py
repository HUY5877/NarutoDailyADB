"""用已有的奖励页截图回放团本入口，不启动模拟器、不消耗挑战券。"""
import logging

import cv2
import pytest

from naruto_daily.common.execution import DailyDeadlineExceeded, execution_scope
from naruto_daily.login_service.log_events import ProtocolLogHandler
from naruto_team_raid.limbo.raid import LimboRaid
from naruto_team_raid.messages import RAID_CARD_COMPLETED_MESSAGE
from naruto_team_raid.settlement import settlement_reporting
from naruto_team_raid.shinobi_war.raid import WarRaid
from naruto_team_raid.tailed_beasts.raid import BeastRaid
from naruto_team_raid.ten_tails.raid import Raid
from test_squad_practice import named_home
from test_team_raid_reconnect import squad_map
from test_ten_tails import ROOT, Device, dialog, final_reward, hall, home_screen, lobby, member, menu, picture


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
    assert device.raid().select(home_screen()).page == 'ten'
    assert device.taps == [(1845, 537), (x, 657)]
    assert not device.moves


@pytest.mark.parametrize('completed', [False, True])
def test_removed_from_team_rechecks_the_reward_card_without_spending_twice(completed, caplog):
    # 组队后退回大厅，原局没有开战。重进时奖励卡位置或状态可能已变。
    home = named_home()
    device = Device(
        home, menu('two'), dialog('question', 'cost'), lobby(), lobby(), member(),
        *[hall()] * 7, home, home, menu('active', 'one'), picture('mission', 'ten'),
        lobby(), final_reward(), final_reward(), picture('completed'), hall(), home,
    )
    first = rewards('moved')
    reopened = completed_card() if completed else rewards('near')
    device.screenshot = lambda: reopened if device.taps.count((1845, 537)) == 2 else first
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        result = device.raid().run(360, practice=False)
    assert '组队未成功，从奖励卡重新进入，任务剩余' in caplog.text
    assert device.taps[:7] == [
        (1845, 537), (1132, 657), (1693, 900), (780, 680), (1289, 885), (1857, 51), (1845, 537),
    ]
    assert not device.moves and device.taps.count((780, 680)) == 1
    if completed:
        assert result == 'skipped' and len(device.taps) == 7
        assert RAID_CARD_COMPLETED_MESSAGE in caplog.text and '未发起挑战' not in caplog.text
    else:
        assert result == 'claimed' and device.taps[7] == (615, 657)
        assert device.taps.count((1289, 885)) == 2


def test_completed_card_after_victory_keeps_settlement_without_reopening_or_claiming(caplog):
    won = picture('victory', 'clear_time', 'back')
    device = Device(menu('active'), lobby(), member(), won, won, hall(), home_screen(), home_screen())
    card = completed_card()
    device.screenshot = lambda: card
    sent = []
    with settlement_reporting(sent.append), caplog.at_level(logging.INFO, logger='naruto_daily'):
        assert device.raid().run(360, practice=False) == 'skipped'
    assert len(sent) == 1 and RAID_CARD_COMPLETED_MESSAGE in caplog.text
    assert '挑战任务已结算' not in caplog.text
    assert device.taps == [(1693, 900), (1289, 885), (173, 1021), (1857, 51), (1845, 537)]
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
    device = Device(home_screen())
    device.screenshot = lambda: rewards('completed')
    with pytest.raises(DailyDeadlineExceeded, match='总时限'), execution_scope(
        132, clock=lambda: device.time, sleep=device.sleep,
    ):
        device.raid().run(360, practice=False)
    assert device.taps == [(1845, 537)] and device.time == 132
    assert device.moves and all(y == 550 for _, y, *_ in device.moves)


def test_reward_search_cannot_extend_the_shared_deadline():
    device = Device()
    device.screenshot = lambda: rewards('completed')
    with pytest.raises(DailyDeadlineExceeded, match='总时限'):
        with execution_scope(7, clock=lambda: device.time, sleep=device.sleep):
            device.raid().select(home_screen())
    assert device.time == 7 and device.taps == [(1845, 537)]


def test_old_battle_after_go_now_still_stops_before_challenge():
    old = squad_map()
    device = Device(home_screen(), picture(), old, old)
    device.screenshot = lambda: rewards('moved')
    assert device.raid().run(360, practice=False) == 'skipped'
    assert device.taps == [(1845, 537), (1132, 657)]
    assert not device.moves and not device.connected
