"""只使用选关页字样和假设备，不存账号截图。"""
import logging

import pytest

from naruto_daily.common.execution import DailyDeadlineExceeded, execution_scope
from naruto_daily.common.visual import VisualError
from naruto_team_raid import RaidLevelMissing
from naruto_team_raid.limbo.raid import LimboRaid
from naruto_team_raid.shinobi_war.raid import WarPractice, WarRaid
from naruto_team_raid.tailed_beasts.raid import BeastPractice, BeastRaid
from naruto_team_raid.ten_tails.raid import Raid
from naruto_team_raid.vision import ORIGINS, RaidMenu
from test_squad_practice import named_home
from test_ten_tails import Device, dialog, final_reward, hall, home_screen, menu, picture


ROWS = {110: 'pain_selected', 130: 'war_selected', 140: 'beast_selected',
        150: 'selected', 160: 'limbo_selected'}
BACK = [(167, 1021), (1857, 51)]
REWARDS = [(1845, 537), (1132, 657)]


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
    options = {'difficulty': '修罗'} if issubclass(cls, (WarRaid, BeastRaid)) else {}
    task = cls(device, lambda: device.time, device.sleep, **options)
    task.member = object()
    task.frame = device.frame
    return task


@pytest.mark.parametrize('cls,highest', [
    (WarPractice, 110), (BeastPractice, 130), (Raid, 140), (LimboRaid, 130),
])
def test_missing_practice_raid_exits_without_tapping_a_row_or_spending(cls, highest, caplog):
    view = listing(cls, highest)
    assert view.raid_menu == RaidMenu(110, highest)
    task = raid(cls, view, listing(cls, highest), hall(), home_screen())
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        assert task.run(180, practice=True) == 'skipped'
    assert task.client.taps == BACK
    record, = [r for r in caplog.records if '跳过本次团本' in r.getMessage()]
    assert (record.action_index, record.action_total) == (0, task.final_step)
    assert task.name + '未在列表中显示' in record.getMessage()
    assert f'{task.level} 级' in record.getMessage()


@pytest.mark.parametrize('cls,highest', [(WarRaid, 110), (BeastRaid, 130), (Raid, 130), (LimboRaid, 150)])
def test_missing_level_fails_only_after_three_separate_verified_visits(cls, highest, caplog):
    short = listing(cls, highest)
    home = named_home()
    visit = [home] * (2 if cls in (WarRaid, BeastRaid) else 1) + [short, short]
    task = raid(cls, *visit, hall(), home, *visit, hall(), home, *visit)
    task.member = None
    with caplog.at_level(logging.INFO, logger='naruto_daily'), pytest.raises(RaidLevelMissing) as error:
        task.run(180, practice=False)
    assert f'{cls.level} 级「{cls.name}」' in str(error.value)
    assert f'只显示至 {highest} 级' in str(error.value)
    assert task.client.taps == REWARDS + (BACK + REWARDS) * 2
    assert caplog.text.count('从奖励卡重进复查') == 2
    assert '跳过本次团本' not in caplog.text


@pytest.mark.parametrize('highest', [(130,), (130, 130), (130, 130, 140, 140)])
def test_target_appearing_on_a_retry_keeps_first_entry_and_different_lists_do_not_accumulate(highest):
    frames = []
    for level in highest:
        short = listing(Raid, level)
        frames.extend([short, short, hall(), home_screen(), home_screen()])
    chosen = menu('one')
    task = raid(Raid, *frames, listing(Raid, 160), chosen)
    task.member = None
    task.formal = task._checking_entry = True
    with execution_scope(80, clock=task.clock, sleep=task.sleep):
        assert task.select(task.frame()) is chosen
    assert task.client.taps == (BACK + REWARDS) * len(highest) + [(247, 637)]
    assert not task._resume_only


def test_missing_level_requires_fresh_capture_and_does_not_trust_a_stalled_native_list(monkeypatch):
    short = listing(Raid, 130)
    chosen = menu('one')
    task = raid(Raid)
    task.formal = task._checking_entry = True
    task._read_frame = object()
    task.frame = lambda: short if not task.client.taps else chosen
    reads = []

    def capture(client):
        reads.append(task.clock())
        return listing(Raid, 160)

    monkeypatch.setattr(task.frame_type, 'capture', staticmethod(capture))
    assert task.select(short) is chosen
    assert reads == [3]
    assert task.client.taps == [(247, 637)]


def test_incomplete_short_list_never_counts_or_extends_the_task_deadline():
    short = listing(Raid, 130)
    x, y = ORIGINS['tickets']
    short.mask[y:y + 45, x:x + 150] = 0
    assert not short.has('tickets') and short.raid_menu == RaidMenu(110, 130)
    task = raid(Raid)
    task.frame = lambda: short
    with pytest.raises(DailyDeadlineExceeded), execution_scope(50, clock=task.clock, sleep=task.sleep):
        task.run(180, practice=False)
    assert not task.client.taps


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


@pytest.mark.parametrize('selected,reason,point', [
    (110, '未能选中', (247, 637)), (150, '未能开启挑战', (1693, 900)),
])
def test_practice_selection_and_new_challenge_never_repeat_input(selected, reason, point, caplog):
    view = listing(Raid, 160, selected)
    task = raid(Raid, hall(), home_screen())
    task.frame = lambda: task.client.frame() if BACK[0] in task.client.taps else view
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        assert task.run(180, practice=True) == 'skipped'
    assert reason in caplog.text and '等级不足' not in caplog.text
    assert task.client.taps == [point, *BACK]


def test_unresponsive_challenge_with_selected_level_reopens_without_duplicate_payment(caplog):
    chosen, home = listing(Raid, 160, 150), home_screen()
    task = raid(Raid, hall(), home, home, menu('active'), final_reward(), picture('completed'), hall(), home)
    task.member = None
    task.frame = lambda: task.client.frame() if BACK[0] in task.client.taps else chosen
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        assert task.run(180, practice=False) == 'claimed'
    assert task.client.taps[:6] == [(1693, 900), *BACK, *REWARDS, (1693, 900)]
    assert (780, 680) not in task.client.taps
    assert '未确认开启挑战' in caplog.text and '解锁' not in caplog.text


@pytest.mark.parametrize('missed', [1, 2, 3])
def test_visible_row_retries_only_after_stable_menu_and_never_repeats_ticket(missed, caplog):
    initial = listing(Raid, 160, 110)
    chosen = listing(Raid, 160, 150)
    task = raid(Raid, chosen, dialog('question', 'cost'), final_reward(), picture('completed'), hall(), home_screen())
    times = []

    def tap(x, y):
        task.client.taps.append((x, y))
        if (x, y) == (247, 637):
            times.append(task.clock())

    task.client.tap = tap
    task.frame = lambda: initial if len(times) <= missed else task.client.frame()
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        assert task.run(180, practice=False) == 'claimed'
    assert all(3 <= b - a < 5 for a, b in zip(times, times[1:]))
    assert task.client.taps[:missed + 3] == [(247, 637)] * (missed + 1) + [(1693, 900), (780, 680)]
    assert task.client.taps.count((780, 680)) == 1
    assert '跳过本次团本' not in caplog.text


def test_selection_stall_returns_via_rewards_without_losing_first_entry_or_extending_deadline(caplog):
    initial = listing(Raid, 160, 130)
    home = home_screen()
    task = raid(Raid, hall(), home, home, menu('one'), dialog('question', 'cost'), *[menu('one')] * 50)
    task.member = None
    task.frame = lambda: initial if BACK[0] not in task.client.taps else task.client.frame()
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        with pytest.raises(DailyDeadlineExceeded), execution_scope(40, clock=task.clock, sleep=task.sleep):
            task.run(180, practice=False)
    assert task.client.taps.count((247, 637)) >= 2
    assert task.client.taps[-6:] == [*BACK, (1845, 537), (1132, 657), (1693, 900), (780, 680)]
    assert '跳过本次团本' not in caplog.text


def test_repeated_selection_stalls_keep_the_shared_deadline_and_never_enter_a_different_raid():
    initial = listing(Raid, 160, 140)
    destinations = {BACK[0]: hall(), BACK[1]: home_screen()}
    task = raid(Raid)
    task.member = None
    taps = task.client.taps
    task.frame = lambda: destinations.get(taps[-1], initial) if taps else initial
    with pytest.raises(DailyDeadlineExceeded), execution_scope(160, clock=task.clock, sleep=task.sleep):
        task.run(180, practice=False, max_retries=0)
    assert 160 <= task.clock() < 161
    assert taps.count((1132, 657)) >= 4
    assert set(taps) == {*BACK, (247, 637), (1845, 537), (1132, 657)}


def test_selection_after_paid_return_cannot_open_a_second_challenge():
    home = home_screen()
    other = listing(Raid, 160, 130)
    task = raid(Raid, menu('two'), dialog('question', 'cost'), *[home] * 8,
                *[other] * 8, menu('one'), hall(), home, home, menu('active', 'one'),
                final_reward(), picture('completed'), hall(), home)
    task.member = None
    assert task.run(180, practice=False) == 'claimed'
    assert task.client.taps[:2] == [(1693, 900), (780, 680)]
    assert task.client.taps.count((247, 637)) == 2
    assert task.client.taps.count((1845, 537)) == 2
    assert task.client.taps.count((1693, 900)) == 2
    assert task.client.taps.count((780, 680)) == 1


@pytest.mark.parametrize('interruption', ['black', 'popup', 'short', 'changed'])
def test_selection_must_stay_visible_continuously_before_repeating(interruption):
    before = listing(Raid, 160, 110)
    chosen = listing(Raid, 160, 150)
    changed = {'black': picture(), 'popup': dialog('question', 'cost'),
               'short': listing(Raid, 140, 110), 'changed': listing(Raid, 160, 130)}[interruption]
    task = raid(Raid, *[before] * 5, changed, *[before] * 5, chosen)
    task.formal = task._checking_entry = True
    assert task.select(before) is chosen
    assert task.client.taps == [(247, 637)]


@pytest.mark.parametrize('late', ['selected', 'popup', 'deadline'])
def test_adb_recheck_prevents_a_repeat_on_an_obsolete_native_frame(monkeypatch, late):
    before = listing(Raid, 160, 110)
    chosen = listing(Raid, 160, 150)
    popup = dialog('question', 'cost')
    task = raid(Raid)
    task.formal = task._checking_entry = True
    task.frame = lambda: before
    reads = []

    def capture(client):
        reads.append(task.clock())
        if late == 'deadline':
            client.sleep(5)
            return before
        return chosen if late == 'selected' else popup

    monkeypatch.setattr(task.frame_type, 'capture', staticmethod(capture))
    task._read_frame = object()
    budget = execution_scope(6, clock=task.clock, sleep=task.sleep)
    if late == 'selected':
        with budget:
            assert task.select(before) is chosen
    else:
        with pytest.raises(DailyDeadlineExceeded), budget:
            task.select(before)
    assert len(reads) == 1 and reads[0] >= 3
    assert task.client.taps == [(247, 637)]


def test_late_ticket_prompt_and_unknown_dialog_are_not_skipped_as_locked():
    selected = listing(Raid, 160, 150)
    task = raid(Raid, selected, *[selected] * 24, dialog('question', 'cost'), selected, hall(), home_screen())
    assert task.run(180, practice=True) == 'skipped'
    assert task.client.taps == [(1693, 900), (1133, 680), *BACK]
    task = raid(Raid, selected, dialog(), *[selected] * 30)
    with pytest.raises(VisualError, match='未识别到预期界面'):
        task.run(180, practice=True)
    assert task.client.taps == [(1693, 900)]


@pytest.mark.parametrize('cls,count', [(Raid, 'one'), (Raid, 'two'), (LimboRaid, 'two')])
def test_short_level_notice_after_one_confirmation_skips_without_matching(cls, count, caplog):
    def selected(*labels):
        return cls.frame_type(picture('menu', 'back', 'challenge', 'tickets', count,
                                      cls.frame_type.selected_label, cls.frame_type.story_label,
                                      *labels, cross=(1345, 46)).bgr)

    prompt = 'limbo_question' if cls is LimboRaid else 'question'
    popup = cls.frame_type(dialog(prompt, 'cost').bgr)
    blocked = selected('level_below', 'system_locked')
    task = raid(cls, selected(), popup, popup, blocked, selected(), hall(), home_screen())
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        assert task.run(180, practice=False) == 'skipped'
    assert task.client.taps == [(1693, 900), (780, 680), *BACK]
    record, = [r for r in caplog.records if '跳过本次团本' in r.getMessage()]
    assert record.action_index == 0
    assert task.name + '未达到开放等级' in record.getMessage()
    assert '确认消耗' not in caplog.text


@pytest.mark.parametrize('labels', [(), ('level_below',), ('system_locked',)])
def test_no_full_level_message_does_not_prove_ticket_was_refused(labels, caplog):
    view = menu('two', *labels)
    task = raid(Raid, menu('two'), dialog('question', 'cost'), *[view] * 40)
    with pytest.raises(DailyDeadlineExceeded), execution_scope(19, clock=task.clock, sleep=task.sleep):
        task.run(180, practice=False)
    assert '未能确认挑战是否开启' in caplog.text
    assert '跳过本次团本' not in caplog.text
    assert task.client.taps == [(1693, 900), (780, 680)]


@pytest.mark.parametrize('labels', [(), ('one',), ('two', 'active')])
def test_level_notice_requires_rechecking_unchanged_tickets_and_inactive_challenge(labels, caplog):
    task = raid(Raid, menu('two'), dialog('question', 'cost'),
                menu('two', 'level_below', 'system_locked'), menu(*labels), *[picture()] * 24)
    with pytest.raises(DailyDeadlineExceeded), execution_scope(12, clock=task.clock, sleep=task.sleep):
        task.run(180, practice=False)
    assert '挑战状态或券数不明' in caplog.text
    assert task.client.taps == [(1693, 900), (780, 680)]


def test_after_paid_confirmation_reads_early_but_does_not_click_through_late_panel():
    panel = picture('mission', 'ten')
    task = raid(Raid, picture('title', 'queue_button', 'back'), panel)
    times = []

    def read():
        times.append(task.client.time)
        return task.client.frame()

    task.frame = read
    assert task.confirm_paid_entry(2) is panel
    assert times[0] < 1 and times[1] >= 2.5
    assert task.client.taps == [(780, 680)]


def test_unavailable_during_rejoin_retry_or_collection_is_not_a_normal_skip(caplog):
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
    task = raid(Raid, menu('active'), picture('title', 'queue_button', 'back'),
                home_screen(), home_screen(), short, short, hall(), home_screen(), home_screen(),
                menu('active'), *[picture('raid_new_version')] * 15)
    task.match = lambda seconds, frame: None
    with pytest.raises(DailyDeadlineExceeded), execution_scope(40, clock=task.clock, sleep=task.sleep):
        task.run(180, practice=False)
    assert '更新' in caplog.text
    assert task.client.taps.count((1845, 537)) == 2
    assert (780, 680) not in task.client.taps
