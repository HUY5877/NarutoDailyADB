"""只使用选关页字样和假设备，不存账号截图。"""
import logging

import pytest

from naruto_daily.common.visual import VisualError
from naruto_team_raid.limbo.raid import LimboRaid
from naruto_team_raid.shinobi_war.raid import WarPractice
from naruto_team_raid.tailed_beasts.raid import BeastPractice
from naruto_team_raid.ten_tails.raid import Raid
from naruto_team_raid.vision import ORIGINS, RaidMenu
from test_ten_tails import Device, dialog, hall, menu, picture


ROWS = {110: 'pain_selected', 130: 'war_selected', 140: 'beast_selected',
        150: 'selected', 160: 'limbo_selected'}
BACK = [(167, 1021), (1857, 51)]


def listing(cls, highest, selected=110):
    labels = [ROWS[selected], ROWS[selected].replace('selected', 'story')]
    frame = cls.frame_type(picture('menu', 'back', 'challenge', 'tickets', 'one', *labels, cross=(1345, 46)).bgr)
    for level, label in ROWS.items():
        y = ORIGINS[label][1]
        if level > highest:
            frame.mask[y:y+8, 149:157] = 1  # 空行里的飘光
        elif level != selected:
            frame.mask[y:y+26, 128:238:3] = 1
            frame.mask[y+38:y+54, 202:238:3] = 1
    return frame


def raid(cls, *frames):
    device = Device(*frames)
    options = {'difficulty': '修罗'} if cls in (WarPractice, BeastPractice) else {}
    task = cls(device, lambda: device.time, device.sleep, **options)
    task.member = object()
    task.frame = device.frame
    return task


@pytest.mark.parametrize('cls,highest,practice', [
    (WarPractice, 110, True), (BeastPractice, 130, True),
    (Raid, 130, False), (Raid, 140, True), (LimboRaid, 130, True), (LimboRaid, 150, False),
])
def test_missing_raid_exits_without_tapping_a_row_or_spending(cls, highest, practice, caplog):
    view = listing(cls, highest)
    assert view.raid_menu == RaidMenu(110, highest)
    task = raid(cls, view, listing(cls, highest), hall(), picture('ninja'))
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        assert task.run(180, practice=practice) == 'skipped'
    assert task.client.taps == BACK
    record, = [r for r in caplog.records if '跳过本次团本' in r.getMessage()]
    assert (record.action_index, record.action_total) == (0, task.final_step)
    assert task.name + '未在列表中显示' in record.getMessage()
    assert f'{task.level} 级' in record.getMessage()


@pytest.mark.parametrize('selected', [110, 130, 140, 160])
def test_late_row_is_selected_only_after_it_appears(selected):
    partial = listing(Raid, 130)
    full = listing(Raid, 160, selected)
    assert full.raid_menu == RaidMenu(selected, 160)
    task = raid(Raid, full, full, menu('one'))
    assert task.select(partial).page == 'ten'
    assert task.client.taps == [(247, 637)]


def test_incomplete_rows_and_popups_do_not_prove_unavailability():
    gap = listing(Raid, 160)
    gap.mask[269:329, 121:247] = 0
    faint = listing(Raid, 130)
    faint.mask[359:379, 136:146] = 1
    blank = picture('menu', 'back', 'challenge', cross=(1345, 46))
    for incomplete in (gap, faint, blank):
        assert incomplete.raid_menu is None
        task = raid(Raid, *[incomplete] * 40)
        with pytest.raises(VisualError):
            task.run(180, practice=True)
        assert not task.client.taps
    task = raid(Raid, listing(Raid, 130), picture('raid_new_version'))
    with pytest.raises(VisualError, match='更新'):
        task.run(180, practice=True)
    assert not task.client.taps


@pytest.mark.parametrize('selected,reason,point', [(110, '未能选中', (247, 637)), (150, '未能开启挑战', (1693, 900))])
def test_unchanged_menu_never_confirms_a_ticket_or_repeats_input(selected, reason, point, caplog):
    view = listing(Raid, 160, selected)
    task = raid(Raid, hall(), picture('ninja'))
    task.frame = lambda: task.client.frame() if BACK[0] in task.client.taps else view
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        assert task.run(180, practice=False) == 'skipped'
    assert reason in caplog.text and '等级不足' not in caplog.text
    assert task.client.taps == [point, *BACK]


def test_late_ticket_prompt_and_unknown_dialog_are_not_skipped_as_locked():
    selected = listing(Raid, 160, 150)
    task = raid(Raid, selected, *[selected] * 24, dialog('question', 'cost'), selected, hall(), picture('ninja'))
    assert task.run(180, practice=True) == 'skipped'
    assert task.client.taps == [(1693, 900), (1133, 680), *BACK]
    task = raid(Raid, selected, dialog(), *[selected] * 30)
    with pytest.raises(VisualError, match='未识别到预期界面'):
        task.run(180, practice=True)
    assert task.client.taps == [(1693, 900)]


def test_unavailable_during_rejoin_retry_or_collection_is_not_a_normal_skip():
    short = listing(Raid, 130)
    task = raid(Raid, short, short)
    task.rejoin_only = True
    with pytest.raises(VisualError, match='未在列表中显示'):
        task.run(180, practice=True)
    assert not task.client.taps
    task = raid(Raid, short)
    with pytest.raises(VisualError, match='未在列表中显示'):
        task.collect(short)
    assert not task.client.taps
    task = raid(Raid, menu('active'), picture('title', 'queue_button', 'back'), short, short)
    task.match = lambda seconds, frame: None
    with pytest.raises(VisualError, match='未在列表中显示'):
        task.run(180, practice=False)
    assert task.client.taps == [(1693, 900)]
