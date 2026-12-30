"""团本原挑战的阶段领奖、延迟响应与正式任务总时限。仅用本地模板回放。"""
import logging
from subprocess import TimeoutExpired

import pytest

from naruto_daily.common.adb_client import AdbError
from naruto_daily.common.execution import DailyDeadlineExceeded, execution_scope
from naruto_daily.common.visual import NonRetryableVisualError, VisualError
from naruto_team_raid import RaidGameExited
from naruto_team_raid.limbo.raid import LimboRaid
from naruto_team_raid.settlement import settlement_reporting
from naruto_team_raid.ten_tails.raid import Raid
from test_limbo import stamp
from test_limbo_raid import fight, lobby as limbo_lobby, mission, screen, selected
from test_squad_practice import lobby as squad_lobby, setup_raid
from test_team_raid_formal import SHURA, active, missions
from test_ten_tails import (Device, combat, dialog, final_reward, hall, home_screen, lobby, member, menu,
                            picture, with_reconnect_prompt)


CHALLENGE = (1693, 900)
FIRST, SECOND, LAST = (1121, 419), (1121, 596), (1121, 773)
MATCH, CLOSE, BULK = (1289, 885), (1513, 580), (780, 680)


def panel(*rows, cls=Raid):
    if cls is LimboRaid:
        return mission(*(n - 1 for n in rows))
    frame = missions(cls) if cls in SHURA else picture('mission', 'ten')
    for n in rows:
        stamp(frame, 'claim', (802, 292 + (n - 1) * 133))
    return frame


def start(cls, *frames):
    if cls in SHURA:
        return setup_raid(cls, active(cls), *frames, mode='修罗')
    chosen = selected('active') if cls is LimboRaid else menu('active', 'one')
    device = Device(chosen, *frames)
    raid = cls(device, lambda: device.time, device.sleep)
    raid.frame = device.frame
    return raid


def teams(cls):
    if cls in SHURA:
        return squad_lobby(cls, '修罗')
    return limbo_lobby() if cls is LimboRaid else lobby()


@pytest.mark.parametrize('cls', [Raid, LimboRaid, *SHURA])
@pytest.mark.parametrize('bulk', [True, False])
def test_claim_two_stages_then_match_and_only_finish_on_final_reward(cls, bulk):
    both, second, empty, final = (panel(*rows, cls=cls) for rows in ((1, 2), (2,), (), (3,)))
    assert both.claims == {1: (841, 314), 2: (841, 447)} and not both.final_claim
    button = picture('claim_dialog', 'collect')
    response = (button, button, both) if bulk else (second, second)
    r = start(cls, both, both, *response, empty, teams(cls), final, final,
              picture('completed'), hall(), home_screen())
    sent = []
    with settlement_reporting(sent.append):
        assert r.run(360, practice=False) == 'claimed'
    assert r.client.taps == [CHALLENGE, FIRST, BULK if bulk else SECOND, CLOSE, MATCH,
                             LAST, (1533, 827), (1857, 51)]
    assert not sent and not r.client.moves


@pytest.mark.parametrize('cls', [Raid, LimboRaid, *SHURA])
def test_stage_completion_popup_does_not_end_challenge_before_matching(cls, caplog):
    stage, final = panel(1, cls=cls), panel(3, cls=cls)
    done = picture('completed')
    r = start(cls, stage, picture('claim_dialog', 'collect'), done, done,
              teams(cls), final, final, done, hall(), home_screen())
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        assert r.run(360, practice=False) == 'claimed'
    assert r.client.taps == [CHALLENGE, FIRST, BULK, (1533, 827), MATCH, LAST, (1533, 827), (1857, 51)]
    steps = [record.action_index for record in caplog.records if hasattr(record, 'action_index')]
    assert steps.index(1) < steps.index(r.final_step)


def test_stage_completion_back_to_hall_resumes_original_limbo_challenge():
    home, done = home_screen(), picture('completed')
    attack, won = fight(), screen('limbo_result', 'clear_time', 'back')
    r = start(LimboRaid, panel(1, cls=LimboRaid), picture('claim_dialog', 'collect'), done,
              hall(), home, home, selected('active'), limbo_lobby(), member(), screen('skip'),
              attack, attack, won, won, panel(3, cls=LimboRaid), done, hall(), home)
    sent = []
    with settlement_reporting(sent.append):
        assert r.run(360, practice=False) == 'cleared'
    assert r.client.skills > 0 and len(sent) == 1
    assert r.client.taps == [CHALLENGE, FIRST, BULK, (1533, 827), (1857, 51), (1845, 537), (1132, 657),
                             CHALLENGE, MATCH, (173, 1021), LAST, (1533, 827), (1857, 51)]


def test_bulk_claim_with_visible_final_row_still_finishes_without_matching():
    r = start(LimboRaid, panel(1, 2, 3, cls=LimboRaid), picture('claim_dialog', 'collect'),
              picture('completed'), hall(), home_screen())
    assert r.run(360, practice=False) == 'claimed'
    assert r.client.taps == [CHALLENGE, FIRST, BULK, (1533, 827), (1857, 51)]


@pytest.mark.parametrize('when', ['before', 'late', 'return'])
def test_stage_reward_from_open_or_late_or_returned_panel_rechecks_before_matching(when):
    reward = panel(2)
    final = panel(3)
    if when == 'before':
        opening = [reward]
    elif when == 'late':
        opening = [menu('active'), lobby(), reward, reward]
    else:
        opening = [menu('active'), lobby(), member(), *[reward] * 7]
    again = [home_screen(), home_screen(), menu('active')] if when == 'return' else []
    device = Device(*opening, *again, lobby(), final, final, picture('completed'), hall(), home_screen())
    assert device.raid().run(360, practice=False) == 'claimed'
    assert device.taps.count(SECOND) == device.taps.count(LAST) == 1
    assert device.taps.count(MATCH) == (1 if when == 'before' else 2)
    assert device.taps.count((1845, 537)) == (when == 'return')
    assert BULK not in device.taps and CLOSE not in device.taps


def test_empty_panel_survives_missed_close_for_more_than_sixteen_seconds_and_claims_late_row():
    r = start(Raid, *[panel()] * 32, panel(2), lobby(), panel(3), panel(3),
              picture('completed'), hall(), home_screen())
    assert r.run(360, practice=False) == 'claimed'
    assert r.client.time > 20 and 2 < r.client.taps.count(CLOSE) < 12
    assert r.client.taps[-5:] == [SECOND, MATCH, LAST, (1533, 827), (1857, 51)]
    assert BULK not in r.client.taps


def test_lost_claim_rechecks_the_row_before_retapping_and_respects_original_deadline():
    reward = panel(1, 2)
    r = start(Raid, *[reward] * 140)
    times = []
    r.client.tap = lambda x, y: times.append(((x, y), r.clock()))
    with pytest.raises(DailyDeadlineExceeded), execution_scope(71, clock=r.clock, sleep=r.sleep):
        r.run(360, practice=False, max_retries=0)
    assert [p for p, _ in times] == [CHALLENGE, FIRST, FIRST, FIRST]
    assert times[2][1] - times[1][1] >= 16
    assert times[3][1] - times[2][1] >= 32
    assert times[-1][1] < 71 <= r.clock() < 71.21


@pytest.mark.parametrize('other', [dialog('question', 'cost'), dialog('disband'),
                                   picture('claim_dialog'), picture('collect'), picture('mission', 'limbo_mission', 'claim')])
def test_no_blind_confirmation_after_a_claim(other):
    r = start(Raid, panel(1), *[other] * 80)
    with pytest.raises(DailyDeadlineExceeded), execution_scope(30, clock=r.clock, sleep=r.sleep):
        r.run(360, practice=False)
    assert r.client.taps == [CHALLENGE, FIRST]


def test_practice_never_collects_a_partial_reward():
    device = Device(menu(), dialog('no_reward'), panel(1, 2), lobby(), *[picture()] * 20)
    with pytest.raises(DailyDeadlineExceeded), execution_scope(8, clock=lambda: device.time, sleep=device.sleep):
        device.raid().run(360, practice=True)
    assert device.taps == [CHALLENGE, BULK, CLOSE, MATCH]  # 只确认一次无奖励练习


def test_claim_button_can_appear_before_the_active_stamp():
    device = Device(menu('one'), panel(2), lobby(), panel(3), panel(3),
                    picture('completed'), hall(), home_screen())
    assert device.raid().run(360, practice=False) == 'claimed'
    assert device.taps[:4] == [CHALLENGE, SECOND, MATCH, LAST]
    assert BULK not in device.taps


def test_new_final_reward_remains_visible_on_top_of_an_unchanged_stage_row():
    old = panel(1, 3)
    r = start(Raid, panel(1), *[old] * 32, picture('claim_dialog', 'collect'),
              picture('completed'), hall(), home_screen())
    assert r.run(360, practice=False) == 'claimed'
    assert r.client.taps.count(BULK) == 1 and r.client.taps.count(FIRST) == 2
    assert r.clock() > 16 and CLOSE not in r.client.taps and MATCH not in r.client.taps


def test_active_stamp_followed_by_a_cost_prompt_can_only_reenter_from_rewards():
    home = home_screen()
    r = start(Raid, dialog('question', 'cost'), menu('one'), hall(), home, home,
              menu('active'), panel(3), picture('completed'), hall(), home)
    assert r.run(360, practice=False) == 'claimed'
    assert r.client.taps == [CHALLENGE, (1133, 680), (167, 1021), (1857, 51),
                             (1845, 537), (1132, 657), CHALLENGE, LAST, (1533, 827), (1857, 51)]


def test_long_queue_observation_keeps_its_pending_request():
    r = start(Raid, lobby(), *[picture()] * 120, member(), final_reward(), *[final_reward()] * 6,
              picture('completed'), hall(), home_screen())
    assert r.run(360, practice=False) == 'claimed'
    assert r.clock() > 65 and r.client.taps.count(MATCH) == 1
    assert r.client.taps.count(CHALLENGE) == 1 and BULK not in r.client.taps


@pytest.mark.parametrize('cls', [Raid, LimboRaid, *SHURA])
def test_formal_network_wait_keeps_battle_context_until_actual_result(cls):
    notice = with_reconnect_prompt(cls.frame_type(picture().bgr))
    final = panel(3, cls=cls)
    r = start(cls, teams(cls), cls.frame_type(member().bgr), picture('skip'), *[notice] * 143, final, final,
              picture('completed'), hall(), home_screen())
    assert r.run(360, practice=False) == 'claimed'
    assert r.clock() > 130 and not r.client.skills and not r.client.moves
    assert r.client.taps == [CHALLENGE, MATCH, LAST, (1533, 827), (1857, 51)]


def test_formal_result_wait_does_not_pay_or_report_twice_after_losing_the_panel():
    won = picture('victory', 'clear_time', 'back')
    home = home_screen()
    r = start(Raid, lobby(), member(), won, won, panel(3), home, home, menu('active'),
              picture('completed'), hall(), home)
    sent = []
    with settlement_reporting(sent.append):
        assert r.run(360, practice=False) == 'cleared'
    assert len(sent) == r.client.taps.count(MATCH) == r.client.taps.count(LAST) == 1
    assert r.client.taps.count((1845, 537)) == 1 and BULK not in r.client.taps


def test_uncertain_paid_entry_cannot_resubmit_or_change_to_a_new_raid(caplog):
    home, no_stamp = home_screen(), menu('two')
    device = Device(no_stamp, dialog('question', 'cost'), *[picture()] * 28, home,
                    no_stamp, hall(), home, home, menu('active'), panel(3),
                    picture('completed'), hall(), home)
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        assert device.raid().run(360, practice=False) == 'claimed'
    assert '重新检查' in caplog.text and device.taps.count(BULK) == 1
    assert device.taps.count(CHALLENGE) == 2 and MATCH not in device.taps


@pytest.mark.parametrize('error', [RaidGameExited, DailyDeadlineExceeded, NonRetryableVisualError])
def test_external_stop_always_propagates_without_further_input(error):
    r = start(Raid)

    def stop():
        raise error('上层已停止')

    r.frame = stop
    with pytest.raises(error, match='上层已停止'):
        r.run(360, practice=False)
    assert r.clock() == 0 and not r.client.taps


def test_visual_failure_after_click_resumes_on_fresh_frame_without_another_challenge():
    r = start(Raid, panel(1), lobby(), panel(3), panel(3), picture('completed'), hall(), home_screen())
    failed = False

    def read():
        nonlocal failed
        if r.client.taps and not failed:
            failed = True
            raise VisualError('临时取图失败')
        return r.client.frame()

    r.frame = read
    assert r.run(360, practice=False) == 'claimed'
    assert r.client.taps[:4] == [CHALLENGE, FIRST, MATCH, LAST]
    assert r.client.taps.count(CHALLENGE) == 1


@pytest.mark.parametrize('error', [AdbError('连接暂时中断'), TimeoutExpired('adb', 5)])
def test_lost_tap_receipt_checks_next_frame_without_resubmitting_ticket_or_claim(error):
    device = Device(menu('two'), dialog('question', 'cost'), panel(1), picture('claim_dialog', 'collect'),
                    lobby(), panel(3), panel(3), picture('completed'), hall(), home_screen())

    def uncertain(*point):
        device.taps.append(point)
        if point in (BULK, FIRST):
            raise error

    device.tap = uncertain
    assert device.raid().run(360, practice=False) == 'claimed'
    # 扣券和一键领取坐标相同，各确认一次。
    assert device.taps == [CHALLENGE, BULK, FIRST, BULK, MATCH, LAST, (1533, 827), (1857, 51)]


def test_battle_interruption_reads_settlement_without_replaying_movement_or_matching():
    won = picture('victory', 'clear_time', 'back')
    room = combat(1, (0, 1))
    r = start(Raid, lobby(), member(), picture('skip'), room, room, won, won, panel(3),
              picture('completed'), hall(), home_screen())

    def interrupted(*command):
        r.client.moves.append(command)
        raise AdbError('移动命令回执丢失')

    r.client.swipe = interrupted
    assert r.run(360, practice=False) == 'cleared'
    assert len(r.client.moves) == 1 and not r.client.connected
    assert r.client.taps == [CHALLENGE, MATCH, (173, 1021), LAST, (1533, 827), (1857, 51)]


def test_battle_channel_reopen_cannot_extend_deadline_and_practice_propagates_failure():
    r = start(Raid, lobby(), member(), picture('skip'))
    times = []

    def disconnected(points):
        times.append(r.clock())
        raise AdbError('触摸设备暂时离线')

    r.client.battle_taps = disconnected
    with pytest.raises(DailyDeadlineExceeded), execution_scope(19, clock=r.clock, sleep=r.sleep):
        r.run(360, practice=False, max_retries=0)
    assert len(times) > 3 and max(times) < r.clock() == 19
    assert r.client.taps == [CHALLENGE, MATCH]
    with pytest.raises(AdbError):
        r._fight()
