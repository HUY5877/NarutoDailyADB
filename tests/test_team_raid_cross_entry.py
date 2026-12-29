"""已开启副本和本次申请不同时，保留用户的原挑战。所有触控只记录到假设备。"""
import logging

import cv2
import numpy as np
import pytest

from naruto_team_raid.limbo.raid import LimboRaid
from naruto_team_raid.messages import EXISTING_RAID_MESSAGE
from naruto_team_raid.pain.raid import PainPractice
from naruto_team_raid.shinobi_war.raid import WarRaid
from naruto_team_raid.tailed_beasts.raid import BeastRaid
from naruto_team_raid.ten_tails.raid import Raid
from test_limbo import stamp
from test_limbo_raid import lobby as limbo_lobby, selected as limbo_menu
from test_squad_practice import lobby as squad_lobby, named_home, selected as squad_menu
from test_team_raid_formal import SHURA, active
from test_team_raid_selection import listing
from test_ten_tails import Device, home_screen, lobby, member, menu, picture


FORMAL = (*SHURA, Raid, LimboRaid)
CHALLENGE = (1693, 900)
MATCH = (1289, 885)


def task(cls, *frames):
    device = Device(*frames)
    options = {'difficulty': '修罗'} if cls in SHURA else {}
    raid = cls(device, lambda: device.time, device.sleep, **options)
    raid.frame = device.frame
    raid.member = object()
    return raid


def other_selection(target, current, mode=None, *, highest=160):
    frame = listing(target, highest, current.level)
    if mode:
        x = 1026 if mode == '普通' else 1221
        stamp(frame, 'squad_active', (x, current.frame_type.mode_y + 39))
    else:
        stamp(frame, 'active')
    # 切回高亮副本的识别器时会从原图重新生成掩码。
    frame.bgr[frame.mask != 0] = 255
    return target.frame_type(frame.bgr)


def check_stopped(raid, caplog, expected_taps, *, practice=False):
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        assert raid.run(360, practice=practice) == 'skipped'
    assert raid.client.taps == expected_taps
    assert not raid.client.moves and not raid.client.skills and not raid.client.connected
    assert [rec.getMessage() for rec in caplog.records if getattr(rec, 'raid_already_running', False)] == [
        EXISTING_RAID_MESSAGE]


@pytest.mark.parametrize('target,current,mode', [
    (target, current, mode)
    for target in FORMAL
    for current in (PainPractice, *FORMAL) if current != target
    for mode in (('普通', '修罗') if current in (PainPractice, *SHURA) else (None,))
])
def test_another_active_raid_stops_before_switching_or_spending(target, current, mode, caplog):
    first = other_selection(target, current, mode)
    second = other_selection(target, current, mode)
    assert first.page == 'menu' and first.raid_menu.selected == current.level
    raid = task(target, first, second)
    check_stopped(raid, caplog, [])
    assert .9 <= raid.client.time < 3
    assert current.name in caplog.text and target.name in caplog.text


@pytest.mark.parametrize('target', FORMAL)
def test_first_entry_from_rewards_checks_the_actual_selection(target, caplog):
    current = Raid if target is not Raid else LimboRaid
    other = other_selection(target, current)
    raid = task(target, named_home(), named_home(), other, other)
    raid.member = None
    check_stopped(raid, caplog, [(1845, 537), (1132, 657)])


def test_partial_list_does_not_confuse_a_late_active_marker_with_a_missing_target(caplog):
    idle = listing(LimboRaid, 140, BeastRaid.level)
    busy = other_selection(LimboRaid, BeastRaid, '普通', highest=140)
    raid = task(LimboRaid, idle, busy, busy)
    check_stopped(raid, caplog, [])
    assert raid.client.time >= 1.8
    assert '未在列表中显示' not in caplog.text


@pytest.mark.parametrize('cls', FORMAL)
def test_same_active_raid_reaches_match_without_spending(cls):
    if cls in SHURA:
        chosen, teams = active(cls), squad_lobby(cls, '修罗')
    elif cls is LimboRaid:
        chosen, teams = limbo_menu('active', 'one'), limbo_lobby()
    else:
        chosen, teams = menu('active', 'one'), lobby()
    raid = task(cls, chosen, teams)

    class AtMatch(Exception):
        pass

    def tap(x, y):
        raid.client.taps.append((x, y))
        if (x, y) == MATCH:
            raise AtMatch

    raid.client.tap = tap
    with pytest.raises(AtMatch):
        raid.run(360, practice=False)
    assert raid.client.taps == [CHALLENGE, MATCH]


def test_a_transient_other_challenge_does_not_prevent_normal_selection():
    first = other_selection(Raid, LimboRaid)
    idle = listing(Raid, 160, LimboRaid.level)
    chosen = menu('one')
    raid = task(Raid, idle, chosen)
    raid._checking_entry = True
    assert raid.select(first) is chosen
    assert raid.client.taps == [(247, 637)]


@pytest.mark.parametrize('target', FORMAL)
def test_missed_selection_rechecks_the_visible_target_for_every_raid(target):
    other = listing(target, 160, 110)
    chosen = listing(target, 160, target.level)
    raid = task(target)
    raid.formal = raid._checking_entry = True
    raid.frame = lambda: other if len(raid.client.taps) == 1 else chosen
    assert raid.select(other) is chosen
    assert raid.client.taps == [tuple(round(v * 4 / 3) for v in target.selection_point)] * 2


@pytest.mark.parametrize('current,mode', [(LimboRaid, None), (BeastRaid, '普通'), (WarRaid, '修罗')])
def test_challenge_that_appears_after_selection_blocks_a_second_tap(current, mode, caplog):
    idle = listing(Raid, 160, current.level)
    busy = other_selection(Raid, current, mode)
    raid = task(Raid, idle, *[busy] * 15)
    check_stopped(raid, caplog, [(247, 637)])


@pytest.mark.parametrize('cls', FORMAL)
@pytest.mark.parametrize('first_x,last_x', [(738, 655), (705, 672), (837, 605)])
def test_blocked_after_switch_with_different_name_lengths(cls, first_x, last_x, caplog):
    # 切换后旧团的标记不再可见，提示中只有固定文字可以依赖。
    notice = cls.frame_type(picture('battle_notice_ok').bgr)
    stamp(notice, 'raid_in_progress', (first_x, 318))
    stamp(notice, 'other_team_raid', (last_x, 361))
    assert notice.page == 'notice' and notice.existing_raid_prompt
    if cls in SHURA:
        chosen = squad_menu(cls, '修罗', 'one')
    else:
        chosen = limbo_menu('one') if cls is LimboRaid else menu('one')
    raid = task(cls, chosen, picture(), notice)
    check_stopped(raid, caplog, [CHALLENGE])
    assert raid.client.time < 4


@pytest.mark.parametrize('ticket', ['zero_ticket', 'active'])
def test_practice_stops_at_other_raid_notice_without_waiting_or_confirming(ticket, caplog):
    notice = picture('battle_notice_ok', 'raid_in_progress', 'other_team_raid')
    assert notice.existing_raid_prompt
    raid = task(Raid, menu(ticket), picture(), notice)
    check_stopped(raid, caplog, [CHALLENGE], practice=True)
    assert raid.client.time < 4


def test_blocked_notice_requires_both_lines_and_only_the_central_button():
    for labels in [('raid_in_progress', 'battle_notice_ok'), ('other_team_raid', 'battle_notice_ok'),
                   ('raid_in_progress', 'other_team_raid'),
                   ('raid_in_progress', 'other_team_raid', 'confirm', 'cancel'),
                   ('raid_in_progress', 'other_team_raid', 'battle_notice_ok', 'cancel')]:
        assert not picture(*labels).existing_raid_prompt


@pytest.mark.parametrize('dx,dy', [(-2, -2), (-2, 2), (2, -2), (2, 2)])
def test_blocked_notice_resists_half_pixel_text_shifts_but_requires_the_full_phrase(dx, dy):
    # 1920 截图偏移 2 像素，缩至 1440 时落在半像素上。只移动正文，按钮保持原位。
    text = picture('raid_in_progress', 'other_team_raid').bgr
    full = cv2.resize(text, (1920, 1080))
    shifted = np.roll(full, (dy, dx), axis=(0, 1))
    notice = picture('battle_notice_ok')
    notice.bgr[300:420] = cv2.resize(shifted, (1440, 810), interpolation=cv2.INTER_AREA)[300:420]
    assert Raid.frame_type(notice.bgr).existing_raid_prompt
    notice.bgr[360:410, 648:688] = 255
    assert not Raid.frame_type(notice.bgr).existing_raid_prompt


def test_kicked_then_redirected_to_another_active_raid_stops_on_return(caplog):
    home = home_screen()
    other = other_selection(Raid, BeastRaid, '修罗')
    raid = task(Raid, menu('active', 'one'), lobby(), member(code=1), *[home] * 8, other, other)
    check_stopped(raid, caplog, [CHALLENGE, MATCH, (1845, 537), (1132, 657)])
