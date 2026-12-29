"""用去掉玩家信息的界面字样拼图，所有输入只记到假设备。"""
from contextlib import contextmanager
import json
import logging
from pathlib import Path

import cv2
import numpy as np
import pytest

from naruto_daily.common.execution import DailyDeadlineExceeded, execution_scope
from naruto_daily.common.visual import VisualError
from naruto_daily.config import ConfigError, load_settings
from naruto_daily.tasks import TaskError, build_all, build_task
from naruto_team_raid.member import RaidMember
from naruto_team_raid.ten_tails import navigation
from naruto_team_raid.ten_tails.battle import Battle
from naruto_team_raid.ten_tails.navigation import cover, direction, steer, travel
from naruto_team_raid.ten_tails.raid import Raid
from naruto_team_raid.room import RoomWait
from naruto_team_raid.room_names import names_image, promotes
from naruto_team_raid.vision import Frame, GRIDS, ORIGINS, markers

ROOT = Path(__file__).parents[1]


def picture(*names, cross=None):
    bgr = np.zeros((810, 1440, 3), np.uint8)
    for name in names:
        x, y = ORIGINS[name]
        mask = markers()[name]
        h, w = mask.shape
        bgr[y:y + h, x:x + w] = mask[:, :, None] * 255
        if name == 'cost':
            # 扣券行截在数字右沿，补上弹窗正文底色，便于检查后面有无第二位数字。
            bgr[y:y + h, x + w:x + w + 32] = 255
    if cross:
        x, y = cross
        bgr[y - 15:y + 15, x - 16:x + 16] = (0, 65, 238)
    return Frame(bgr)


def test_victory_title_under_last_team_notice():
    image = picture('victory', 'clear_time', 'back').bgr
    image[65:118] = 0
    assert not Frame(image).victory
    image[69:72, 421:1012] = (26, 143, 205)
    frame = Frame(image)
    assert not frame.has('victory')
    assert frame.victory and not frame.failure
    for area in (np.s_[22:65], np.s_[130:182], np.s_[730:805]):
        incomplete = image.copy()
        incomplete[area] = 0
        assert not Frame(incomplete).victory


def test_victory_during_fading_notice_still_requires_the_whole_title():
    image = picture('victory', 'clear_time', 'back').bgr
    image[68:110] //= 2
    frame = Frame(image)
    assert not frame.has('victory')
    mask = frame.mask.copy()
    assert frame.victory and not frame.failure
    assert np.array_equal(frame.mask, mask)
    for area in (np.s_[22:65], np.s_[68:110], np.s_[130:182], np.s_[730:805]):
        incomplete = image.copy()
        incomplete[area] = 0
        assert not Frame(incomplete).victory


def menu(*extra):
    return picture('menu', 'back', 'selected', 'story', 'challenge', 'tickets', *extra, cross=(1345, 46))


def home_screen():
    return picture('home_fixed', 'rewards')


def hall():
    return picture('hall', cross=(1393, 38))


def host(*extra):
    return picture('room_id', 'start', 'more', *extra, cross=(1374, 38))


def dialog(*extra):
    return picture('confirm', 'cancel', *extra)


def combat(stage, pos, *extra, dead=False, fist=True):
    image = picture(('first', 'second', 'third')[stage - 1], 'map', 'revive', *extra).bgr
    x, y, step, _, _ = GRIDS[stage]
    x += pos[0] * step
    y += pos[1] * step
    cv2.rectangle(image, (x + 2, y + 2), (x + step - 1, y + step - 1), (0, 240, 255), 4)
    if fist:
        image[632:689, 1260:1310] = (10, 180, 235)
    if dead:
        image[684:755, 817:887, 2] = markers()['red_cross'] * 238
    return Frame(image)


class Device:
    def __init__(self, *frames):
        self.frames = iter(frames)
        self.taps = []
        self.moves = []
        self.time = 0
        self.skills = 0
        self.connected = False

    def sleep(self, seconds):
        self.time += seconds

    def tap(self, *point):
        self.taps.append(point)

    def swipe(self, *args):
        self.moves.append(args)

    @contextmanager
    def battle_taps(self, points):
        def tap():
            self.skills += 1
        self.connected = True
        try:
            yield tap
        finally:
            self.connected = False

    def screenshot(self):
        # 团本画面由 frame() 回放，只有点开奖励后才读取每日任务页的原始截图。
        assert self.taps[-1] == (1845, 537)
        return (ROOT / 'tests/fixtures/reward_cards_moved.png').read_bytes()

    def frame(self):
        self.sleep(.2)
        return next(self.frames)

    def raid(self):
        raid = Raid(self, lambda: self.time, self.sleep)
        raid.frame = self.frame
        return raid


@pytest.mark.parametrize('practice, prompt', [(False, ('no_reward',)), (True, ('question', 'cost'))])
def test_quit_wrong_challenge_without_confirming(practice, prompt):
    device = Device(menu('one'), dialog(*prompt), menu('one'), hall(), home_screen())
    assert device.raid().run(180, practice=practice) == 'skipped'
    assert device.taps == [(1693, 900), (1133, 680), (167, 1021), (1857, 51)]


def test_unknown_ticket_count_and_unrecognized_cost_never_spend():
    device = Device(menu(), hall(), home_screen())
    assert device.raid().run(180, practice=False) == 'skipped'
    assert device.taps == [(167, 1021), (1857, 51)]
    assert dialog('question').page is None
    assert dialog('cost').page is None
    assert picture('question', 'cost', 'confirm').page is None
    assert picture('menu', 'challenge', 'back', cross=(1345, 46)).page == 'menu'


def test_low_daily_budget_still_matches_until_the_shared_deadline():
    device = Device(menu('active'), lobby(), *[lobby(queued=True)] * 12)
    with pytest.raises(DailyDeadlineExceeded), execution_scope(5, clock=lambda: device.time, sleep=device.sleep):
        device.raid().run(360, practice=False)
    assert device.taps == [(1693, 900), (1289, 885)]
    assert device.time == 5


def member(*extra, code=None):
    image = picture('room_id', 'exit', *extra).bgr
    if code is not None:
        image[23:42, 152 + code:249:3] = 255
    return Frame(image)


def lobby(*, queued=False):
    return picture('title', 'queue_button', 'back', cross=(837, 54) if queued else None)


def test_confirmed_countdown_polls_once_per_second_and_still_rechecks_new_room():
    device = Device(lobby(), member('twelve'), picture('prepare', 'ready'),
                    picture(), picture(), picture(), member('ad_watch', code=2),
                    dialog('exit_team'), lobby(), picture('skip'))
    raid = device.raid()
    times = []

    def read():
        times.append(device.time)
        return device.frame()

    raid.frame = read
    assert raid.match(180)
    assert device.taps == [(1289, 885), (947, 900), (1768, 992), (780, 680), (1289, 885)]
    assert all(1 <= times[i + 1] - times[i] <= 1.4 for i in (3, 4, 5))


def test_match_only_joins_and_prepares_after_team_leader_starts():
    device = Device(lobby(), lobby(queued=True), hall(), member(), member('six'),
                    picture('prepare', 'ready'), picture('ninja_stable', 'proceed', 'cancel'),
                    member('full', 'six'), picture('prepare', 'ready'),
                    picture('ninja_confirm', 'proceed', 'cancel'), picture('skip'))
    assert device.raid().match(180)
    assert device.taps == [(1289, 885)] + [(947, 900), (780, 683)] * 2


@pytest.mark.parametrize('ad', ['ad_search', 'ad_watch'])
def test_ad_leaves_on_first_frame_and_same_room_is_skipped_even_if_ad_disappears(ad):
    device = Device(lobby(), member(ad, code=1), dialog('exit_team'), lobby(),
                    member(code=1), dialog('exit_team'), lobby(),
                    member('six', code=2), picture('prepare', 'ready'), picture('skip'))
    assert device.raid().match(180)
    assert device.taps == [(1289, 885), (1768, 992), (780, 680)] * 2 + [(1289, 885), (947, 900)]


@pytest.mark.parametrize('size', ['six', 'twelve'])
def test_gold_team_promotion_leaves_before_ocr(size, monkeypatch):
    image = member(size).bgr
    marker = markers()['ad_title_search']
    h, w = marker.shape
    color = np.array([0, 195, 242], dtype=np.uint8)
    image[16:16 + h, 425:475] = marker[:, :50, None] * color
    assert not Frame(image).advertising
    image[16:16 + h, 425:425 + w] = marker[:, :, None] * color
    monkeypatch.setattr('naruto_team_raid.room.read_promotion', lambda _: pytest.fail('不应等待文字识别'))
    device = Device(lobby(), Frame(image), dialog('exit_team'), lobby(), picture('skip'))
    assert device.raid().match(180)
    assert device.taps == [(1289, 885), (1768, 992), (780, 680), (1289, 885)]


def test_broadcast_and_one_similar_word_do_not_trigger_an_exit():
    image = member('six').bgr
    ad = markers()['ad_search']
    h, w = ad.shape
    image[64:64 + h, 421:421 + w] = ad[:, :, None] * 255
    image[331:331 + h, 716:765] = ad[:, :49, None] * 255
    assert not Frame(image).advertising
    image[608:608 + h, 1100:1100 + w] = ad[:, :, None] * 255
    assert Frame(image).advertising


@pytest.mark.parametrize('ad', ['ad_search', 'ad_watch'])
@pytest.mark.parametrize('x,y', [(152, 312), (1326, 578)])
def test_twelve_player_ad_leaves_on_first_frame_even_with_short_leader_name(ad, x, y, monkeypatch):
    # 进场公告遮住人数，第一位玩家的短昵称靠右。十二人房的字比六人房小。
    image = member(code=1).bgr
    image[318:333, 253:275] = 240
    image[345:360, 172:283] = 225
    label = cv2.resize(markers()[ad] * 255, (63, 26), interpolation=cv2.INTER_AREA)
    image[y:y + 26, x:x + 63] = label[:, :, None]
    monkeypatch.setattr('naruto_team_raid.room.read_promotion', lambda _: pytest.fail('不应等待文字识别'))
    device = Device(lobby(), Frame(image), dialog('exit_team'), lobby(), picture('skip'))
    assert device.raid().match(180)
    assert device.taps == [(1289, 885), (1768, 992), (780, 680), (1289, 885)]


@pytest.mark.parametrize('twelve,x,y,rows', [(False, 1230, 621, 7), (True, 1380, 587, 13)])
def test_ocr_includes_last_character_of_bottom_right_name(twelve, x, y, rows):
    image = member().bgr
    if twelve:
        image[318:333, 253:275] = 240
        image[345:360, 172:283] = 225
    image[y:y + 9, x:x + 6] = 255
    page = names_image(Frame(image))
    assert page.shape == (rows * 49, 204)
    assert np.count_nonzero(page[-49:] < 126) >= 54


def test_small_changes_in_room_number_do_not_let_a_blocked_room_back_in():
    first = member('ad_watch', code=0)
    same = member(code=0).bgr
    same[23:32, 152] = 0
    other = member(code=3)
    device = Device(lobby(), first, dialog('exit_team'), lobby(),
                    Frame(same), dialog('exit_team'), lobby(), other, picture('skip'))
    assert device.raid().match(180)
    assert device.taps == [(1289, 885), (1768, 992), (780, 680)] * 2 + [(1289, 885)]


@pytest.mark.parametrize('direct', [False, True])
def test_leave_after_three_interrupted_preparations_only_in_same_room(direct):
    first = member('twelve', code=1)
    ready = picture('prepare', 'ready')
    before_ready = [lobby()] if direct else [lobby(), first]
    device = Device(*before_ready, ready, ready, first, ready, first, ready, first,
                    dialog('exit_team'), lobby(), member(code=2), ready, picture('skip'))
    assert device.raid().match(180)
    assert device.taps == ([(1289, 885)] + [(947, 900)] * 4
                           + [(1768, 992), (780, 680), (1289, 885), (947, 900)])


def test_room_number_follows_moving_header_and_allows_noise_across_digits():
    image = member(code=1).bgr
    image[23:27, 153:242:12] = 0
    image[:56] = np.roll(image[:56], -1, axis=0)
    shifted = Frame(image)
    assert shifted.page == 'member'
    device = Device(lobby(), member('ad_watch', code=1), dialog('exit_team'), lobby(),
                    shifted, dialog('exit_team'), lobby(), member(code=2), picture('skip'))
    assert device.raid().match(180)
    assert device.taps == [(1289, 885), (1768, 992), (780, 680)] * 2 + [(1289, 885)]


def test_sharp_room_number_still_moving_during_match_success():
    image = member('ad_watch', 'match_success', code=1).bgr
    image[:56] = np.roll(image[:56], -1, axis=0)
    image[22:34, 153] = 0
    moving = Frame(image)
    assert moving.locate('room_id')[0] >= .95 and moving.page is None
    stable = member('ad_watch', 'match_success', code=1)
    assert stable.page == 'member'
    device = Device(lobby(), moving, stable, stable, dialog('exit_team'), lobby(),
                    member(code=2), picture('skip'))
    raid = device.raid()
    assert raid.match(180)
    assert raid.avoided == {stable.room_code}
    assert device.taps == [(1289, 885), (1768, 992), (780, 680), (1289, 885)]


def test_wait_for_room_id_to_settle_before_recording_an_ad_room():
    moving = member('ad_watch', code=1)
    x, y = ORIGINS['room_id']
    h, w = markers()['room_id'].shape
    moving.mask[y:y + h, x:x + w][:, ::31] ^= 1
    moving.mask[22:44, 151:250] = np.roll(moving.mask[22:44, 151:250], 1, axis=0)
    assert .80 < moving.locate('room_id')[0] < .95
    assert moving.page is None
    stable = member('ad_watch', code=1)
    device = Device(lobby(), moving, stable, dialog('exit_team'), lobby(), member(code=2), picture('skip'))
    r = device.raid()
    assert r.match(180)
    assert r.avoided == {stable.room_code}
    assert device.taps == [(1289, 885), (1768, 992), (780, 680), (1289, 885)]


def test_new_room_does_not_inherit_previous_preparations():
    first, second = member(code=1), member(code=2)
    ready = picture('prepare', 'ready')
    device = Device(lobby(), first, ready, first, ready, first, ready, second, ready, picture('skip'))
    assert device.raid().match(180)
    assert (1768, 992) not in device.taps


@pytest.mark.parametrize('extra,seconds', [(('six',), 15), (('twelve',), 15), (('full',), 15), ((), 30)])
def test_stalled_room_is_replaced_inside_the_same_queue_budget(extra, seconds):
    waiting = member(*extra)
    device = Device(lobby(), *[waiting] * (1 + int(np.ceil(seconds / .7))),
                    dialog('exit_team'), lobby(), member(), picture('skip'))
    assert device.raid().match(180)
    assert device.taps == [(1289, 885), (1768, 992), (780, 680), (1289, 885)]
    assert seconds < device.time < seconds + 9


def occupied_squad(count, *labels):
    image = member(*labels).bgr
    cards = [(x, y) for y in (316, 582) for x in (146, 361, 576, 828, 1043, 1258)]
    for x, y in cards[:count]:
        image[y:y+20, x:x+20] = 255
    frame = Frame(image)
    assert frame.squad_occupancy == count
    return frame


def test_growing_squad_waits_for_new_members_without_resetting_on_swaps(monkeypatch):
    monkeypatch.setattr('naruto_team_raid.room.read_promotion', lambda _: False)
    room = RoomWait(set())
    for t, count in [(0, 2), (17, 6), (25, 9), (30, 9), (32, 7), (38, 9)]:
        assert room.check(occupied_squad(count), t) is None
    assert '40 秒' in room.check(occupied_squad(9), 40)
    room = RoomWait(set())
    for t, count in [(0, 5), (25, 6), (36, 7), (48, 8), (58, 10)]:
        assert room.check(occupied_squad(count), t) is None
    assert '60 秒' in room.check(occupied_squad(10), 60)


def test_growing_squad_still_leaves_ads_and_stalled_full_rooms(monkeypatch):
    monkeypatch.setattr('naruto_team_raid.room.read_promotion', lambda _: False)
    room = RoomWait(set())
    assert room.check(occupied_squad(5), 0) is None
    assert room.check(occupied_squad(9), 25) is None
    monkeypatch.setattr('naruto_team_raid.room.read_promotion', lambda _: True)
    assert '拉客' in room.check(occupied_squad(10), 30)
    monkeypatch.setattr('naruto_team_raid.room.read_promotion', lambda _: False)
    assert room.check(occupied_squad(12), 31) is None
    assert room.check(occupied_squad(9), 45) is None
    assert '15 秒' in room.check(occupied_squad(12), 46)


def test_queue_clock_does_not_count_as_room_wait_or_trigger_more_taps():
    device = Device(lobby(), *[lobby(queued=True)] * 45, lobby(), lobby(queued=True),
                    member('six'), member('full'), picture('skip'))
    assert device.raid().match(360)
    assert device.taps == [(1289, 885)]


@pytest.mark.parametrize('message', [
    '抖音搜某某', '快手 看 主页', '团本代打', '有偿带团本', '加 V 信', '进团加群', '进团加微', '上车加V', '带刷加Q123',
])
def test_solicitation_requires_a_specific_phrase(message):
    assert promotes(message)


@pytest.mark.parametrize('message', ['蚪喑嗖某某某', '蚪暗嗖小队', '抖 暗·嗖 AB', '第一行\n蚪喑嗖12'])
def test_room_ocr_variant_needs_a_search_term_on_the_same_line(message):
    assert promotes(message)


@pytest.mark.parametrize('message', [
    '蚪喑嗖', '蚪暗嗖甲', '科暗虎小队', '暗嗖小队', '蚪喑\n嗖小队', '蚪喑嗖\n小队', '小蚪喑嗖小队',
])
def test_room_similar_characters_or_separate_names_do_not_trigger_an_exit(message):
    assert not promotes(message)


@pytest.mark.parametrize('message', [
    '抖音小南', '团本', '找个车队', '来个大佬', '老板', '抖音\n搜忍者', '队伍已满', '加微笑', '进团加微笑', '进团\n加微',
])
def test_player_names_and_separate_lines_are_not_ads(message):
    assert not promotes(message)


def test_text_detection_only_scans_names_and_rescans_on_roster_change(monkeypatch):
    calls = []
    monkeypatch.setattr('naruto_team_raid.room.read_promotion',
                        lambda page: calls.append(page.shape) or len(calls) == 2)
    image = member().bgr
    image[331:350, 719:800] = 230
    room = RoomWait(set())
    assert not room.check(Frame(image), 0)
    image[72:100, 360:1060] = 230  # 大厅横幅
    assert not room.check(Frame(image), 2)
    image[610:627, 730:805] = 230
    assert room.check(Frame(image), 3) == '识别到拉客广告'
    assert calls == [(7 * 49, 204)] * 2
    image[319:332, 160:220] = 230
    assert names_image(Frame(image)).shape == (13 * 49, 204)


def test_slow_text_check_does_not_ready_in_rejected_room_even_if_team_starts(monkeypatch):
    image = member(code=0).bgr
    image[331:350, 719:800] = 230
    device = Device(lobby(), Frame(image), picture('prepare', 'ready'), picture('skip'))

    def read(page):
        device.sleep(.5)
        return True

    monkeypatch.setattr('naruto_team_raid.room.read_promotion', read)
    raid = device.raid()
    assert raid.match(180).has('skip')
    assert device.taps == [(1289, 885)]
    assert raid.last_room in raid.avoided


@pytest.mark.parametrize('destination', ['old', 'changed', 'list'])
def test_slow_ad_read_waits_for_room_identity_then_leaves_only_the_original(monkeypatch, destination):
    image = member(code=1).bgr
    image[331:350, 719:800] = 230
    old = Frame(image)
    new = member('six', code=2)
    ready = picture('prepare', 'ready')
    confirm = picture('ninja_confirm', 'proceed', 'cancel')
    returning = {'old': [member(code=1), dialog('exit_team'), lobby()],
                 'changed': [], 'list': [lobby()] * 6 + [hall(), home_screen(), home_screen(),
                                                         menu('active'), lobby()]}[destination]
    notice = picture()
    notice.bgr[751:807] = 255
    notice.bgr[769:779, 1385:1395] = 0
    assert notice.page == 'notice'
    device = Device(lobby(), old, ready, notice, ready, confirm, *returning,
                    new, ready, picture('skip'))

    def read(page):
        device.sleep(.5)
        return True

    monkeypatch.setattr('naruto_team_raid.room.read_promotion', read)
    raid = device.raid()
    result = raid.match(180)
    if destination == 'list':
        assert result is None
        chosen = raid.select(device.frame())
        result = raid.match(180, raid.enter(chosen, False, retry=True))
    assert result.has('skip')
    assert raid.avoided == {old.room_code} and raid.last_room == new.room_code
    switch = {'old': [(1768, 992), (780, 680), (1289, 885)],
              'changed': [], 'list': [(167, 1021), (1857, 51), (1845, 537), (1132, 657),
                                      (1693, 900), (1289, 885)]}[destination]
    assert device.taps == [(1289, 885), *switch, (947, 900)]


def test_similar_ink_count_in_a_different_name_prompts_a_new_read(monkeypatch):
    calls = []
    monkeypatch.setattr('naruto_team_raid.room.read_promotion',
                        lambda page: calls.append(page.shape) or len(calls) == 2)
    room = RoomWait(set())
    image = member().bgr
    image[331:350, 725:746] = 220
    assert room.check(Frame(image), 0) is None
    image[331:350, 725:746] = 0
    image[331:350, 785:806] = 220
    assert room.check(Frame(image), 1) == '识别到拉客广告'
    assert len(calls) == 2


def test_expired_game_queue_restarts_without_pressing_create():
    device = Device(lobby(), lobby(queued=True), *[lobby()] * 5, member(), picture('skip'))
    assert device.raid().match(360)
    assert device.taps == [(1289, 885)] * 2


@pytest.mark.parametrize('delayed_frames', [0, 1, 5])
def test_match_budget_cancels_an_active_queue_before_returning_home(delayed_frames):
    device = Device(lobby(), *[lobby(queued=True)] * (1 + delayed_frames),
                    lobby(), menu('one'), hall(), home_screen())
    assert not device.raid().match(1)
    assert device.taps == [(1289, 885), (1116, 72), (167, 1021), (167, 1021), (1857, 51)]


def test_pending_queue_cancel_rechecks_kick_before_reward_reentry():
    expired = timeout_dialog('room_expired')
    home = home_screen()
    device = Device(menu('active'), lobby(), lobby(queued=True), lobby(queued=True), expired, expired,
                    home, home, menu('active'), lobby(), final_reward(), final_reward(),
                    picture('completed'), hall(), home)
    assert device.raid().run(1, practice=False) == 'claimed'
    assert device.taps[:8] == [(1693, 900), (1289, 885), (1116, 72), (960, 679), (1845, 537),
                               (1132, 657), (1693, 900), (1289, 885)]
    assert (780, 680) not in device.taps


def test_stuck_queue_cancel_keeps_the_task_deadline_and_never_requeues():
    device = Device(menu('active'), lobby(), *[lobby(queued=True)] * 50)
    with pytest.raises(DailyDeadlineExceeded), execution_scope(18, clock=lambda: device.time, sleep=device.sleep):
        device.raid().run(1, practice=False)
    assert device.taps[:2] == [(1693, 900), (1289, 885)]
    assert device.taps[2:] == [(1116, 72)] * 4
    assert 18 <= device.time < 18.21


def test_promoted_member_never_starts_or_disbands_a_team():
    device = Device(lobby(), member(), host('six', 'full'))
    with pytest.raises(VisualError, match='团长'):
        device.raid().match(180)
    assert device.taps == [(1289, 885)]


def test_removed_member_recovers_only_after_hall_is_stable():
    device = Device(lobby(), member(), *[hall()] * 6, home_screen())
    assert not device.raid().match(180)
    assert device.taps == [(1289, 885), (1857, 51)]


@pytest.mark.parametrize('ad', [False, True])
def test_practice_retry_can_return_to_member_room_after_delayed_queue(ad):
    delayed = member('ad_watch', code=1) if ad else member(code=1)
    new = member(code=2)
    # 迟到的普通队员页持续超过入口的 16 秒等待期，但未超过进队后 30 秒的正常等待期。
    change = [dialog('exit_team'), lobby(), new] if ad else [delayed] * 28
    won = picture('victory', 'clear_time', 'back')
    device = Device(menu(), dialog('no_reward'), lobby(), *[hall()] * 6, home_screen(),
                    home_screen(), menu(), delayed, delayed, *change, picture('prepare', 'ready'), picture('skip'),
                    *[combat(1, (0, 1))] * 6, won, won, hall(), home_screen())
    raid = device.raid()
    assert raid.run(180, practice=True, max_retries=1) == 'cleared'
    assert raid.last_room == (new if ad else delayed).room_code
    assert device.taps.count((1289, 885)) == 1 + int(ad)
    assert device.taps.count((1768, 992)) == int(ad)
    assert device.taps.count((947, 900)) == 1
    assert device.taps.count((780, 680)) == 1 + int(ad)


@pytest.mark.parametrize('case', ['host', 'different', 'unknown', 'first-unknown', 'list'])
def test_practice_retry_rejects_unverified_delayed_room(case):
    room = member(code=1)
    second = {'host': host(), 'different': member(code=2), 'unknown': member(), 'list': lobby()}.get(case, room)
    device = Device(menu(), dialog('no_reward'), lobby(), *[hall()] * 6, home_screen(),
                    home_screen(), menu(), member() if case == 'first-unknown' else room, second, *[picture()] * 35)
    with pytest.raises(VisualError):
        device.raid().run(180, practice=True, max_retries=1)
    assert device.taps == [(1693, 900), (780, 680), (1289, 885), (1857, 51),
                           (1845, 537), (1132, 657), (1693, 900)]


@pytest.mark.parametrize('case', ['fresh', 'retry', 'paid', 'joined', 'ready'])
def test_unknown_member_room_is_never_an_invitation_to_requeue(case):
    room = member(code=1)
    prior = [lobby(), room, *([picture('prepare', 'ready')] if case == 'ready' else []),
             *[hall()] * 6, home_screen()] if case in ('joined', 'ready') else []
    device = Device(*prior, *[room] * 36)
    raid = device.raid()
    if prior:
        assert raid.match(180) is None
    if case == 'paid':
        raid.pending_queue = True
    start = len(device.taps)
    with pytest.raises(VisualError):
        raid.enter(menu('active') if case == 'paid' else menu(), case != 'paid', retry=case != 'fresh')
    assert device.taps[start:] == [(1693, 900)]


def test_match_uses_fresh_battle_frame_after_slow_loading():
    device = Device(lobby(), member(code=1), picture('prepare', 'ready'), combat(1, (0, 1)))
    raid = device.raid()

    def slow_load():
        if device.taps and device.taps[-1] == (947, 900):
            device.sleep(80)
        return device.frame()

    raid.frame = slow_load
    assert raid.match(60)
    assert device.taps == [(1289, 885), (947, 900)]


def test_kicked_during_ready_blocks_old_room_across_reward_reentry():
    old = member(code=1)
    device = Device(lobby(), old, picture('prepare', 'ready'), *[lobby()] * 7, hall(), home_screen(),
                    home_screen(), menu('active'), lobby(), old, dialog('exit_team'), lobby(),
                    member(code=2), picture('skip'))
    raid = device.raid()
    assert raid.match(180) is None
    assert raid.avoided == {old.room_code}
    chosen = raid.select(device.frame())
    assert raid.match(180, raid.enter(chosen, False, retry=True))
    assert raid.last_room == member(code=2).room_code
    assert device.taps[-6:] == [(1132, 657), (1693, 900), (1289, 885), (1768, 992), (780, 680), (1289, 885)]
    assert device.taps[:2] == [(1289, 885), (947, 900)]


def test_brief_team_list_after_ready_does_not_drop_room_or_queue_again():
    room = member(code=1)
    device = Device(lobby(), room, picture('prepare', 'ready'), lobby(), picture('skip'))
    raid = device.raid()
    assert raid.match(180)
    assert raid.last_room == room.room_code and not raid.avoided
    assert device.taps == [(1289, 885), (947, 900)]


def test_match_loading_before_first_hall_frame_does_not_count_as_time_in_hall():
    device = Device(lobby(), hall(), hall(), member(), picture('prepare', 'ready'), picture('skip'))
    raid = device.raid()

    def delayed_frame():
        if device.taps == [(1289, 885)]:
            device.sleep(1)
        return device.frame()

    raid.frame = delayed_frame
    assert raid.match(180)
    assert device.taps == [(1289, 885), (947, 900)]


def test_match_success_banner_never_counts_as_a_return_to_the_hall():
    joining = picture('hall', 'match_success', cross=(1393, 38))
    device = Device(lobby(), *[joining] * 9, member('six'), picture('prepare', 'ready'), picture('skip'))
    assert device.raid().match(180)
    assert device.taps == [(1289, 885), (947, 900)]


def test_leaving_after_timeout_handles_leader_reopening_ready():
    room = member('twelve', code=1)
    ready = picture('prepare', 'ready')
    device = Device(room, *[ready] * 28, room, dialog('exit_team'), lobby())
    assert device.raid().leave(room).page == 'teams'
    assert device.taps == [(1768, 992), (1768, 992), (780, 680)]


@pytest.mark.parametrize('confirmed', [False, True])
def test_battle_starts_while_leaving_after_three_preparations(confirmed, caplog):
    room = member(code=1)
    ready = picture('prepare', 'ready')
    before = [room, ready, picture('ninja_confirm', 'proceed', 'cancel')] * 3
    prompt = [dialog('exit_team')] * 2 if confirmed else []
    hand = combat(1, (0, 1))
    won = picture('victory', 'clear_time', 'back')
    device = Device(menu(), dialog('no_reward'), lobby(), *before, room, *prompt, ready,
                    picture('skip'), *([hand] * 6), won, won, hall(), home_screen())
    raid = device.raid()
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        assert raid.run(180, practice=True, max_retries=0) == 'cleared'
    assert raid.last_room == room.room_code
    assert caplog.text.count('退队时已开战') == 1
    assert device.taps == ([(1693, 900), (780, 680), (1289, 885)] + [(947, 900), (780, 683)] * 3
                           + [(1768, 992)] + [(780, 680)] * int(confirmed) + [(173, 1021), (1857, 51)])
    assert device.moves and device.skills and not device.connected


@pytest.mark.parametrize('gap', ['stage', 'tile', 'skip', 'confirm', 'cancel', 'notice', 'leave', 'failed'])
def test_exit_needs_two_consecutive_unobstructed_battle_frames(gap):
    room = member(code=1)
    hand = combat(1, (0, 1))
    if gap == 'stage':
        middle = combat(2, (1, 0))
    elif gap == 'tile':
        middle = picture('first', 'revive', 'map')
    elif gap == 'skip':
        middle = picture('skip')
    elif gap == 'notice':
        middle = with_text_input(combat(1, (0, 1)))
    elif gap == 'leave':
        middle = combat(1, (0, 1), 'exit_team', 'confirm', 'cancel')
    elif gap == 'failed':
        middle = combat(1, (0, 1), 'raid_defeat', 'raid_expired')
    else:
        middle = combat(1, (0, 1), gap)
    device = Device(hand, middle, hand, lobby())
    assert device.raid().leave(room).page == 'teams'
    assert device.taps == [(1768, 992)] and not device.moves and not device.skills


@pytest.mark.parametrize('confirmed', [False, True])
def test_leaving_accepts_victory_without_opening_another_room(confirmed):
    won = picture('victory', 'clear_time', 'back')
    prompt = [dialog('exit_team')] if confirmed else []
    device = Device(menu(), dialog('no_reward'), lobby(), member('ad_watch', code=1),
                    *prompt, won, won, hall(), home_screen())
    assert device.raid().run(180, practice=True, max_retries=0) == 'cleared'
    assert device.taps == ([(1693, 900), (780, 680), (1289, 885), (1768, 992)]
                           + [(780, 680)] * int(confirmed) + [(173, 1021), (1857, 51)])
    assert not device.moves and not device.skills


@pytest.mark.parametrize('followup', ['battle', 'prompt', 'different_stage'])
def test_slow_battle_frame_can_only_get_one_extra_read_during_exit(followup):
    first = combat(1, (0, 1))
    second = {'battle': combat(1, (0, 1)), 'prompt': dialog('exit_team'),
              'different_stage': combat(2, (1, 0))}[followup]
    device = Device(first, second)
    raid = device.raid()

    def slow():
        frame = device.frame()
        if frame is first:
            device.sleep(45)
        return frame

    raid.frame = slow
    if followup == 'battle':
        assert raid.leave(member(code=1)) is second
    else:
        with pytest.raises(VisualError, match='未确认离开'):
            raid.leave(member(code=1))
    assert device.taps == [(1768, 992)]


def test_battle_flash_after_failure_does_not_reenter_a_closed_battle():
    hand = combat(1, (0, 1))
    device = Device(hand, hand, hall(), home_screen())
    assert device.raid().recover(member(code=1)) is None
    assert device.taps == [(1768, 992), (1857, 51)] and not device.skills


def test_delayed_exit_after_scene_change_retries_only_on_same_room():
    room = member('six', code=1)
    device = Device(*[room] * 6, dialog('exit_team'), hall())
    assert device.raid().leave(room).page == 'hall'
    assert device.taps == [(1768, 992), (1768, 992), (780, 680)]


@pytest.mark.parametrize('changed', [member(code=2), host('full'), dialog('disband')])
def test_never_leave_another_room_or_confirm_disband(changed):
    ready = picture('prepare', 'ready')
    device = Device(*[ready] * 5, changed)
    with pytest.raises(VisualError, match='停止点击'):
        device.raid().leave(member(code=1))
    assert device.taps == [(1768, 992)]


@pytest.mark.parametrize('identified, attempts', [(False, 1), (True, 3)])
def test_unresponsive_exit_is_bounded(identified, attempts):
    room = member(code=1 if identified else None)
    device = Device(*[room] * 100)
    with pytest.raises(VisualError, match='停止点击'):
        device.raid().leave(room)
    assert device.taps == [(1768, 992)] * attempts
    assert device.time < 44


def test_abandoned_room_never_confirms_a_new_ready_prompt():
    old = member('ad_watch', code=1)
    ready = picture('prepare', 'ready')
    device = Device(lobby(), old, *[ready] * 24, member(code=1), dialog('exit_team'), lobby(),
                    member('six', code=2), ready, picture('skip'))
    assert device.raid().match(180)
    assert device.taps == [(1289, 885), (1768, 992), (1768, 992), (780, 680), (1289, 885), (947, 900)]


def test_leaving_requires_a_verified_exit_dialog():
    device = Device(lobby(), member('ad_watch'), *[dialog('disband')] * 30)
    with pytest.raises(VisualError, match='停止点击'):
        device.raid().match(360)
    assert device.taps == [(1289, 885), (1768, 992)]


def test_guide_or_member_panel_blocks_a_glowing_door_mistaken_for_attack():
    for marker in ('guide', 'members'):
        assert not combat(3, (1, 3), marker).attack_button
    assert combat(3, (4, 4)).attack_button


def test_title_obscuring_lower_half_of_hall_sign():
    image = hall().bgr
    image[244:308, 1320:] = 0
    assert Frame(image).hall == (1366, 216)
    image[:68, 1350:] = 0
    assert not Frame(image).hall


@pytest.mark.parametrize('shift', [0, -750])
def test_covered_hall_entry_needs_two_visible_fragments_next_to_the_board(shift):
    image = picture('hall', 'hall_detail', 'hall_gear', cross=(1393, 38)).bgr
    image[206:235, 1338:1396] = 0
    image[258:308, 1338:1396] = 0
    image[64:320] = np.roll(image[64:320], shift, axis=1)
    assert Frame(image).hall == (1366 + shift, 244)
    for start, end in [(64, 130), (187, 206), (235, 258), (720, 799)]:
        obscured = image.copy()
        obscured[start:end] = 0
        assert Frame(obscured).hall is None


def test_moved_hall_still_recognized_during_camera_motion():
    def shifted(offset):
        image = picture('hall', 'hall_detail', 'hall_gear', cross=(1393, 38)).bgr
        image[244:308, 1320:] = 0
        image[64:320] = np.roll(image[64:320], offset, axis=1)
        return Frame(image)

    for offset in (-874, -886, -887):
        assert shifted(offset).page == 'hall'


def test_hall_with_both_name_and_player_in_front_of_sign():
    image = picture('hall', 'hall_detail', 'hall_gear', cross=(1393, 38)).bgr
    image[198:223, 1338:1396] = 0
    image[244:292, 1338:1396] = 0
    image[64:320] = np.roll(image[64:320], -750, axis=1)
    assert Frame(image).hall == (616, 233)
    image[223:244] = 0
    assert not Frame(image).hall


def last_hall_character(shift=-501, missing=None):
    image = picture('hall', 'hall_detail', 'hall_gear', cross=(1393, 38)).bgr
    x, y = ORIGINS['hall']
    image[y:y+84, x:x+41] = 0
    gold = (18, 111, 176)
    if missing != 'left':
        image[y+84:y+119, x-3:x] = gold
    if missing != 'right':
        image[y+84:y+119, x+41:x+43] = gold
    if missing != 'bottom':
        image[y+116:y+119, x-3:x+43] = gold
    if missing == 'character':
        image[y+87:y+103, x:x+41] = 0
    if missing == 'board':
        image[52:138] = 0
    if missing == 'gear':
        image[713:] = 0
    if missing == 'cross':
        image[:63, 1360:] = 0
    image[64:320] = np.roll(image[64:320], shift, axis=1)
    return Frame(image)


def test_last_hall_character_allows_returning_to_rewards_without_using_the_sign():
    start = last_hall_character(-461)
    end = last_hall_character()
    assert start.hall == (905, 286) and end.hall == (865, 286)
    device = Device(home_screen(), home_screen(), menu('one'))
    assert device.raid().select(start).page == 'ten'
    assert device.taps == [(1857, 51), (1845, 537), (1132, 657)] and not device.moves


@pytest.mark.parametrize('missing', ['character', 'left', 'right', 'bottom', 'board', 'gear', 'cross'])
def test_last_hall_character_is_not_enough_without_anchors_and_trim(missing):
    frame = last_hall_character(missing=missing)
    assert frame.hall is None


def test_hall_with_clipped_board_can_still_be_closed():
    image = picture('hall', 'hall_detail', 'hall_gear', cross=(1393, 38)).bgr
    image[213:310, 1320:] = 0
    image[64:320] = np.roll(image[64:320], -1025, axis=1)
    assert Frame(image).hall == (341, 201)
    image[187:213] = 0
    blocked = Frame(image)
    assert blocked.page == 'hall' and not blocked.hall
    device = Device(home_screen())
    device.raid().return_home(blocked)
    assert device.taps == [(1857, 51)] and not device.moves


def test_obscured_hall_requires_both_board_and_settings_and_is_not_an_entry():
    cross = (1393, 38)
    assert picture('hall_gear', cross=cross).page is None
    assert picture('hall_detail', cross=cross).page is None
    assert picture('hall_detail', 'hall_gear').page is None
    image = picture('hall_detail', 'hall_gear', cross=cross).bgr
    image[65:115] = np.roll(image[65:115], -750, axis=1)
    current = Frame(image)
    assert current.page == 'hall'
    assert current.hall is None
    device = Device(home_screen())
    device.raid().return_home(current)
    assert device.taps == [(1857, 51)]


def test_announcement_and_player_title_leave_only_the_rank_and_part_of_the_first_character():
    image = picture('hall', 'hall_rank', 'hall_gear', cross=(1393, 38)).bgr
    image[187:195, 1377:1387] = 0
    image[213:308, 1320:] = 0
    image[64:320] = np.roll(image[64:320], -638, axis=1)
    f = Frame(image)
    assert f.hall == (728, 201)
    assert f.page == 'hall'
    for rect in (np.s_[721:777, 1351:1405], np.s_[263:313, 23:79],
                 np.s_[187:205, 708:749], np.s_[205:213, 708:749]):
        changed = image.copy()
        changed[rect] = 0
        assert Frame(changed).hall is None


def test_paid_entry_claims_once_and_returns_control_only_at_home():
    victory = picture('victory', 'clear_time', 'back')
    fight = combat(3, (4, 4))
    device = Device(
        home_screen(), menu('two'), dialog('question', 'cost'),
        picture('mission', 'ten'), lobby(), member('full', 'six'), picture('prepare', 'ready'),
        picture('ninja_stable', 'proceed', 'cancel'), picture('skip'),
        fight, fight, fight, victory, victory, hall(), home_screen(), home_screen(), menu('active', 'one'),
        picture('mission', 'ten', 'claim'), picture('claim_dialog', 'collect'),
        picture('completed'), hall(), home_screen(),
    )
    assert device.raid().run(180, practice=False) == 'cleared'
    assert device.taps[:2] == [(1845, 537), (1132, 657)]
    assert device.taps.count((1845, 537)) == device.taps.count((1132, 657)) == 2
    after_hall = device.taps.index((1857, 51)) + 1
    assert device.taps[after_hall:after_hall+2] == [(1845, 537), (1132, 657)]
    assert device.skills > 0 and not device.connected
    assert device.taps.count((1289, 885)) == 1
    assert device.taps.count((780, 680)) == 2  # 开启一次，领取一次
    assert device.taps[-1] == (1857, 51)


def test_post_battle_never_confirms_another_ticket():
    device = Device(dialog('question', 'cost'), menu('one'), hall(), home_screen())
    with pytest.raises(VisualError, match='二次挑战'):
        device.raid().collect(menu('active', 'one'))
    assert (780, 680) not in device.taps
    assert device.taps[1] == (1133, 680)


def final_reward():
    pending = picture('mission', 'ten').bgr
    mask = markers()['claim']
    pending[555:555 + len(mask), 802:802 + mask.shape[1]] = mask[:, :, None] * 255
    return Frame(pending)


def test_resume_already_completed_mission_without_opening_a_room():
    device = Device(menu('active'), final_reward(), picture('completed'), hall(), home_screen())
    assert device.raid().run(180, practice=False) == 'claimed'
    assert (777, 885) not in device.taps and (780, 680) not in device.taps
    assert device.taps[1] == (1121, 769)


@pytest.mark.parametrize('after_start', [True, False])
def test_final_reward_during_match_or_after_fight_ends_without_requeue(after_start):
    start = (member(code=1), picture('skip'), combat(3, (4, 4)), *[picture()] * 4) if after_start else ()
    device = Device(menu('active'), lobby(), *start, final_reward(), final_reward(),
                    picture('completed'), hall(), home_screen())
    assert device.raid().run(180, practice=False, max_retries=0) == 'claimed'
    assert device.taps.count((1289, 885)) == device.taps.count((1121, 769)) == 1
    assert (780, 680) not in device.taps and not device.connected


def test_victory_between_matching_and_first_battle_read_stops_the_run():
    final = picture('victory', 'clear_time', 'back')
    device = Device(menu(), dialog('no_reward'), lobby(), member(), final, final, hall(), home_screen())
    assert device.raid().run(180, practice=True) == 'cleared'
    assert device.taps.count((1289, 885)) == device.taps.count((173, 1021)) == 1


def test_rejoin_only_resumes_a_late_battle_within_its_original_deadline(monkeypatch):
    from naruto_team_raid.handler import handle_team_raid
    battle = combat(3, (4, 4))
    finish = picture('victory', 'clear_time', 'back')
    device = Device(home_screen(), menu(), battle, battle, battle, battle, battle, finish, finish, hall(), home_screen())
    monkeypatch.setattr(Raid, 'frame', lambda self: self.client.frame())
    with execution_scope(980, clock=lambda: device.time, sleep=device.sleep):
        result = handle_team_raid(device, dict(match_wait_seconds=360, practice=True, rejoin_only=True),
                                  mode='ten_tails', sleep=device.sleep)
    assert result == 'cleared' and device.skills > 0
    assert device.taps == [(1845, 537), (1132, 657), (1693, 900), (173, 1021), (1857, 51)]


@pytest.mark.parametrize('prompt', [('no_reward',), ('question', 'cost')])
def test_rejoin_only_never_starts_a_new_run_even_if_one_frame_looks_like_combat(prompt):
    device = Device(menu('one'), combat(3, (4, 4)), dialog(*prompt), menu(), hall(), home_screen())
    raid = device.raid()
    raid.rejoin_only = True
    with pytest.raises(VisualError, match='未回到原战场'):
        raid.run(360, practice=True)
    assert device.taps == [(1693, 900), (1133, 680), (167, 1021), (1857, 51)]
    assert not device.skills


def test_rejoin_only_cannot_match_from_lobby_or_start_paid_challenge():
    device = Device(menu(), lobby(), menu(), hall(), home_screen())
    raid = device.raid()
    raid.rejoin_only = True
    with pytest.raises(VisualError, match='仅无奖励练习'):
        raid.run(360, practice=False)
    assert not device.taps
    with pytest.raises(VisualError, match='未回到原战场'):
        raid.run(360, practice=True)
    assert (777, 885) not in device.taps


def test_practice_does_not_join_a_directly_opened_lobby():
    device = Device(menu('active'), lobby(), menu('one'), hall(), home_screen())
    assert device.raid().run(180, practice=True) == 'skipped'
    assert (777, 885) not in device.taps


def test_only_known_pages_receive_input_and_unknown_battle_times_out():
    device = Device()
    raid = device.raid()
    unknown = picture()
    raid.frame = lambda: unknown
    with pytest.raises(DailyDeadlineExceeded, match='总时限'), execution_scope(
        39, clock=raid.clock, sleep=raid.sleep,
    ):
        raid.run(180, practice=False)
    assert device.time == 39
    with pytest.raises(VisualError, match='未确认通关'):
        Battle(raid).run()
    assert not device.connected and not device.moves and not device.taps and not device.skills


@pytest.mark.parametrize('stage, pos, dead, way', [
    (1, (0, 1), False, 'fight'), (1, (2, 1), True, 'left'), (1, (0, 1), True, 'right'),
    (1, (1, 0), False, 'fight'), (2, (1, 1), False, 'up'), (2, (1, 0), False, 'fight'),
    (3, (0, 0), False, 'down'), (3, (0, 4), False, 'right'), (3, (3, 3), False, 'down'),
    (3, (4, 3), False, 'down'), (3, (3, 4), False, 'right'), (3, (4, 4), False, 'fight'),
    (3, (4, 4), True, 'wait'),
])
def test_yellow_tile_and_next_action(stage, pos, dead, way):
    f = combat(stage, pos, dead=dead)
    assert f.stage == stage
    assert f.tile(stage) == pos
    assert direction(f, stage, pos) == way


@pytest.mark.parametrize('way,arrow,feet', [('right', 1264, 1352), ('left', 176, 88)])
def test_first_camp_side_portal_is_higher_than_standard_door(way, arrow, feet):
    pos = (1, 1)
    frame = combat(1, pos, 'guide', fist=False)
    frame.bgr[505:529, arrow - 10:arrow + 10] = (30, 240, 30)
    frame = Frame(frame.bgr)
    frame.feet = (feet, 761)
    assert frame.doors(1)[way][1] == 596
    assert not frame.doors(2)
    _, y, duration = travel(frame, 1, pos, None, way, 1)
    assert y < 650 and 450 < duration < 800


def test_first_camp_ignores_green_chat_and_titles_when_finding_the_red_gate():
    pos = (1, 1)
    image = combat(1, pos, 'guide', fist=False).bgr
    # 玩法昵称、头顶称号都处于上门箭头的高度，称号比实际箭头宽。
    image[348:363, 126:142] = (30, 240, 30)
    image[353:386, 581:615] = (30, 240, 30)
    assert 'up' not in Frame(image).doors(1)
    image[368:382, 1331:1343] = (30, 240, 30)
    assert 'up' not in Frame(image).doors(1)
    image[430:555, 1290:1380] = (12, 15, 187)
    frame = Frame(image)
    assert direction(frame, 1, pos) == 'up'
    assert abs(frame.doors(1)['up'][0] - 1337) <= 2
    assert 'up' not in frame.doors(2)


@pytest.mark.parametrize('case', ['covered', 'teammate', 'active-hand', 'combat', 'two', 'short', 'dark', 'dots'])
def test_first_camp_red_door_when_title_covers_arrow(case):
    pos = (1, 1)
    image = combat(1, pos, fist=case == 'combat').bgr
    image[353:386, 430:480] = (30, 240, 30)
    image[403:628, 435:503] = (8, 12, 70 if case == 'dark' else 198)
    if case == 'active-hand':
        image[206:242, 1016:1067] = (100, 110, 120)
    if case == 'two':
        image[403:628, 850:935] = (8, 12, 198)
    if case == 'short':
        image[485:628, 435:503] = 0
    if case == 'teammate':
        image[496:528, 435:503] = 0
        image[403:628, 460:478] = 0
    if case == 'dots':
        image[403:628, 435:503] = 0
        image[403:628:15, 435:503:12] = (8, 12, 198)
    frame = Frame(image)
    assert 'up' not in frame.doors(1)
    if case in ('covered', 'teammate'):
        frame.feet = (414, 688)
        assert direction(frame, 1, pos) == 'up'
        assert travel(frame, 1, pos, (2, 1), 'up', 0) == steer(55, -102)
    else:
        assert frame.first_camp_gate is None
        assert direction(frame, 1, pos) == ('left' if case == 'active-hand' else 'wait')


@pytest.mark.parametrize('attempt', [0, 2])
def test_first_camp_uses_own_name_to_find_upper_door_on_the_left(attempt):
    member = RaidMember(np.random.default_rng(17).integers(0, 255, (29, 143), dtype=np.uint8))
    pos = (1, 1)
    image = combat(1, pos, 'guide', fist=False).bgr
    image[350:372, 440:462] = (30, 240, 30)
    image[309:341, 549:706] = member.map_name[:, :, None]
    frame = Frame(image)
    assert not frame.feet and direction(frame, 1, pos) == 'up'
    gate_x, gate_y = frame.doors(1)['up']
    assert travel(frame, 1, pos, (2, 1), 'up', attempt, member) == steer(gate_x - 594, gate_y - 653)
    frame.attack_button = True
    assert travel(frame, 1, pos, None, 'up', attempt, member) == travel(frame, 1, pos, None, 'up', attempt)
    frame.attack_button = False
    frame.feet = (382, 618)
    assert travel(frame, 1, pos, None, 'up', attempt, member) == steer(gate_x - 382, gate_y - 618)


@pytest.mark.parametrize('pos,way,x', [((0, 1), 'right', 1380), ((2, 1), 'left', 80)])
def test_defeated_hand_walks_directly_to_lit_exit_once_before_fine_adjustment(pos, way, x):
    frame = combat(1, pos, dead=True)
    assert travel(frame, 1, pos, None, way, 1)[2] < 1000
    frame.bgr[500:600, x - 25:x + 25] = (255, 185, 25)
    lit = Frame(frame.bgr)
    dx, dy, duration = travel(lit, 1, pos, None, way, 1)
    assert (dx > 328) == (way == 'right')
    assert abs(dy - 826) < 20 and duration > 1800
    assert travel(lit, 1, pos, None, way, 2)[2] < 1000


def left_hand_exit(*, dead=True):
    image = combat(1, (2, 1), dead=dead).bgr
    cv2.ellipse(image, (35, 630), (45, 85), 0, 0, 360, (239, 170, 61), -1)
    image[615:634, 108:126] = (32, 240, 32)
    return image


@pytest.mark.parametrize('y', [565, 587])
def test_left_hand_exit_angles_down_if_the_player_is_above_the_gate(y):
    image = left_hand_exit()
    cv2.ellipse(image, (723, y), (45, 14), 0, 0, 360, (246, 223, 85), 7)
    # 队友挡住门中心，并且在本号附近留下暗圈。
    image[585:675, :88] = 0
    cv2.ellipse(image, (532, 600), (45, 14), 0, 0, 360, (158, 87, 33), 7)
    f = Frame(image)
    assert direction(f, 1, (2, 1)) == 'left'
    x, dy, ms = travel(f, 1, (2, 1), None, 'left', 0)
    assert x < 160 and 875 < dy < 965 and ms == 2450


@pytest.mark.parametrize('case', ['low', 'alive', 'no-arrow', 'missing-edge', 'second', 'flash', 'other', 'dark'])
def test_left_hand_exit_keeps_the_straight_crossing_without_a_clear_high_ring(case):
    image = left_hand_exit(dead=case != 'alive')
    color = (158, 87, 33) if case == 'dark' else (246, 223, 85)
    cv2.ellipse(image, (723, 703 if case == 'low' else 587), (45, 14), 0, 0, 360, color, 7)
    if case == 'no-arrow':
        image[600:655, 83:155] = 0
    if case == 'missing-edge':
        image[677:, :92] = 0
    if case == 'second':
        cv2.ellipse(image, (450, 601), (45, 14), 0, 0, 360, color, 7)
    if case == 'flash':
        image[578:597, 695:751] = 255
    f = Frame(image)
    if case == 'other':
        f.feet = (302, 639)
    assert travel(f, 1, (2, 1), None, 'left', 0) == (30, 824, 2450)


def test_left_hand_exit_only_nudges_at_the_lit_door_after_the_first_crossing():
    image = left_hand_exit()
    pos = (2, 1)
    assert travel(Frame(image), 1, pos, None, 'left', 1) == (30, 817, 2200)
    image[517:547, 6:36] = (147, 115, 88)
    edge = Frame(image)
    assert travel(edge, 1, pos, None, 'left', 0) == (30, 824, 2450)
    assert travel(edge, 1, pos, None, 'left', 1) == (171, 995, 640)
    assert travel(edge, 1, pos, None, 'left', 2) != (171, 995, 640)
    edge.feet = (370, 577)
    assert travel(edge, 1, pos, None, 'left', 1) == (30, 817, 2200)


@pytest.mark.parametrize('case', ['clear', 'ally', 'glare', 'low', 'no-rim', 'one-side', 'other',
                                  'flash', 'first', 'no-arrow', 'alive'])
def test_left_hand_exit_can_see_both_sides_of_the_player_ring_behind_the_stick(case):
    image = left_hand_exit(dead=case != 'alive')
    center = (251, 626 if case == 'low' else 587)
    if case != 'no-rim':
        cv2.ellipse(image, center, (69, 23), 0, 0, 360, (122, 80, 38), -1)
    color = (153, 82, 41) if case == 'ally' else (188, 184, 95)
    cv2.ellipse(image, center, (45, 14), 0, 0, 360, color, 7)
    if case != 'glare':
        cv2.circle(image, (245, 621), 40, (185, 212, 219), -1)
    if case == 'one-side':
        image[545:610, 277:309] = 0
    if case == 'no-arrow':
        image[600:655, 83:155] = 0
    f = Frame(image)
    if case == 'other':
        f.feet = (812, 580)
    if case == 'flash':
        f.impact_flash = True
    cmd = travel(f, 1, (2, 1), None, 'left', 0 if case == 'first' else 1)
    if case == 'clear':
        assert cmd[0] < 160 and cmd[1] > 875 and 550 <= cmd[2] <= 980
    else:
        assert cmd == ((30, 824, 2450) if case == 'first' else (30, 817, 2200))


@pytest.mark.parametrize('case', ['clear', 'no-rim', 'missing-arc', 'no-stick', 'other', 'two', 'level',
                                  'no-arrow', 'flash', 'first', 'later', 'alive'])
def test_left_hand_return_checks_a_ring_partly_dimmed_by_the_joystick_edge(case):
    image = left_hand_exit(dead=case != 'alive')
    x, y = 364, 620 if case == 'level' else 587
    if case != 'no-rim':
        cv2.ellipse(image, (x, y), (69, 23), 0, 0, 360, (122, 80, 38), -1)
    bright = (246, 223, 85)
    cv2.ellipse(image, (x, y), (45, 14), 0, 0, 360, bright, 7)
    # 手房横穿一次后，摇杆右缘压暗左弧，完整的右弧仍在摇杆外面。
    left = image[y-22:y+22, :335]
    left[np.all(left == bright, axis=2)] = 0 if case == 'missing-arc' else (181, 162, 65)
    if case != 'no-stick':
        cv2.circle(image, (245, 621), 40, (185, 212, 219), -1)
    if case == 'two':
        image[y-24:y+24, 588:710] = image[y-24:y+24, x-61:x+61]
    if case == 'no-arrow':
        image[600:655, 83:155] = 0
    f = Frame(image)
    if case == 'other':
        f.feet = (853, 610)
    if case == 'flash':
        f.impact_flash = True
    attempt = {'first': 0, 'later': 2}.get(case, 1)
    cmd = travel(f, 1, (2, 1), None, 'left', attempt)
    if case == 'clear':
        assert cmd[0] < 160 and 860 < cmd[1] < 915 and 900 <= cmd[2] <= 1200
    else:
        assert cmd == {0: (30, 824, 2450), 1: (30, 817, 2200), 2: (106, 894, 710)}[attempt]


@pytest.mark.parametrize('attempt,x,y', [(2, 984, 587), (3, 717, 613), (4, 605, 654)])
def test_left_hand_retries_cross_the_field_when_the_gate_appears_late(attempt, x, y):
    image = left_hand_exit()
    cv2.ellipse(image, (x, y), (45, 14), 0, 0, 360, (246, 223, 85), 7)
    dx, dy, ms = travel(Frame(image), 1, (2, 1), None, 'left', attempt)
    assert dx < 115 and abs(dy-826) < 45 and (dy > 826) == (y < 624)
    assert 1500 <= ms <= 2450


@pytest.mark.parametrize('case', ['close', 'low', 'high', 'flash', 'ambiguous', 'dark', 'covered', 'missing',
                                  'no-door', 'alive', 'wrong-row', 'wrong-side', 'late'])
def test_left_hand_midfield_return_requires_a_clear_ring_and_exit_in_the_same_lane(case):
    image = left_hand_exit(dead=case != 'alive')
    x = 389 if case == 'close' else 721
    y = {'low': 695, 'high': 555}.get(case, 611)
    color = (158, 87, 33) if case == 'dark' else (246, 223, 85)
    cv2.ellipse(image, (x, y), (45, 14), 0, 0, 360, color, 7)
    if case == 'ambiguous':
        cv2.ellipse(image, (502, 624), (45, 14), 0, 0, 360, color, 7)
    if case == 'covered':
        image[601:622, 694:748] = 255
    if case == 'missing':
        image[600:655, 83:155] = 0
    if case == 'no-door':
        image[530:728, :92] = 0
    f = Frame(image)
    if case == 'flash':
        f.impact_flash = True
    if case in ('wrong-row', 'wrong-side'):
        f.feet = (721, 714) if case == 'wrong-row' else (325, 611)
    move = travel(f, 1, (2, 1), None, 'left', 5 if case == 'late' else 2)
    assert move == (106, 894, 710)


def test_left_hand_exit_reduces_the_second_diagonal_when_already_close():
    image = left_hand_exit()
    cv2.ellipse(image, (507, 586), (45, 14), 0, 0, 360, (246, 223, 85), 7)
    frame = Frame(image)
    first = travel(frame, 1, (2, 1), None, 'left', 0)
    second = travel(frame, 1, (2, 1), None, 'left', 1)
    assert first[:2] == second[:2] and first[2] == 2450
    assert 1300 < second[2] < 1800


def low_left_circle(y=772, *, dead=True, glow=True, halo=True):
    image = left_hand_exit(dead=dead)
    if halo:
        cv2.ellipse(image, (31, y), (65, 23), 0, 0, 360, (158, 90, 41), -1)
    color = (246, 223, 85) if glow else (162, 78, 32)
    cv2.ellipse(image, (31, y), (45, 14), 0, 0, 360, color, 7)
    return image


@pytest.mark.parametrize('attempt', [1, 2, 3, 4, 12, 26])
@pytest.mark.parametrize('y', [740, 774, 795])
def test_left_hand_rechecks_clipped_ring_below_the_gate_even_after_many_moves(y, attempt):
    frame = Frame(low_left_circle(y))
    assert direction(frame, 1, (2, 1)) == 'left'
    x, dy, duration = travel(frame, 1, (2, 1), None, 'left', attempt)
    assert (x, dy) == (328, 599)
    assert abs(duration - steer(0, 624 - y)[2]) < 15


@pytest.mark.parametrize('case', ['alive', 'dark', 'no-halo', 'other', 'flash', 'no-arrow',
                                  'no-door', 'unbroken', 'first', 'other-room'])
def test_left_hand_does_not_follow_an_unverified_bottom_arc(case):
    image = low_left_circle(dead=case != 'alive', glow=case != 'dark', halo=case != 'no-halo')
    if case == 'no-arrow':
        image[600:655, 83:155] = 0
    if case == 'no-door':
        image[530:716, :90] = 0
    if case == 'unbroken':
        image[750:799, :87] = (246, 223, 85)
    frame = Frame(image)
    if case == 'other':
        frame.feet = (503, 572)
    if case == 'flash':
        frame.impact_flash = True
    pos, way = ((0, 1), 'right') if case == 'other-room' else ((2, 1), 'left')
    assert travel(frame, 1, pos, None, way, 0 if case == 'first' else 3)[:2] != (328, 599)


def right_hand_exit(rim, *, dead=True, portal=True):
    image = combat(1, (0, 1), dead=dead).bgr
    if portal:
        cv2.ellipse(image, (1390, 612), (42, 86), 0, 0, 360, (239, 170, 61), -1)
    if rim in ('upper', 'both'):
        image[564:590, 1430:] = (245, 222, 204)
    if rim in ('lower', 'both'):
        image[638:664, 1430:] = (245, 222, 204)
    return Frame(image)


def test_right_hand_exit_rechecks_height_instead_of_pushing_against_the_portal():
    high, low = right_hand_exit('upper'), right_hand_exit('lower')
    pos = (0, 1)
    assert high.defeated() and high.near_blue_door(1380, 650)
    assert travel(high, 1, pos, None, 'right', 0) == (636, 824, 2450)
    assert travel(high, 1, pos, None, 'right', 1) == (550, 894, 710)
    assert travel(low, 1, pos, None, 'right', 2) == (548, 675, 515)
    assert travel(high, 1, pos, None, 'right', 6) != (550, 894, 710)


@pytest.mark.parametrize('case', ['no-door', 'both', 'no-rim', 'alive', 'still-far', 'flash'])
def test_right_hand_needs_defeat_full_portal_and_one_clear_height(case):
    f = right_hand_exit(case if case in ('both', 'no-rim') else 'upper',
                        dead=case != 'alive', portal=case != 'no-door')
    if case == 'still-far':
        f.feet = (750, 567)
    if case == 'flash':
        f.bgr[520:705, 1340:1430] = (239, 170, 61)
    assert travel(f, 1, (0, 1), None, 'right', 1) != (550, 894, 710)


def test_second_stage_uses_different_layouts_and_checks_for_split_enemy():
    pos = (1, 1)
    enemy = combat(2, pos, 'split')
    assert direction(enemy, 2, pos) == 'fight'
    enemy.bgr[32:59, 1290:1325] = (0, 0, 240)
    assert direction(Frame(enemy.bgr), 2, pos) == 'up'
    empty = combat(2, pos, 'guide', fist=False)
    normal = combat(2, pos)
    assert travel(empty, 2, pos, (1, 2), 'up', 0)[0] < 328
    assert travel(normal, 2, pos, (1, 2), 'up', 0)[0] > 328


@pytest.mark.parametrize('bottom,ms', [(809, 510), (722, 275)])
def test_second_stage_clipped_ring_below_left_door_moves_straight_up(bottom, ms):
    pos = (2, 2)
    image = combat(2, pos).bgr
    image[565:585, 145:165] = (30, 240, 30)
    image[520:700, :80] = (255, 175, 65)
    image[bottom - 15:bottom + 1, :74] = (255, 175, 65)
    frame = Frame(image)
    assert frame.feet is None
    assert frame.left_ring_bottom() == bottom
    for attempt in (1, 2):
        assert travel(frame, 2, pos, (1, 2), 'left', attempt) == (328, 570, ms)


def test_left_door_alone_and_scattered_blue_pixels_do_not_trigger_upward_move():
    image = combat(2, (2, 2)).bgr
    image[565:585, 145:165] = (30, 240, 30)
    image[520:700, :80] = (255, 175, 65)
    image[700:, :8] = (255, 175, 65)
    frame = Frame(image)
    assert frame.left_ring_bottom() is None
    assert travel(frame, 2, (2, 2), (1, 2), 'left', 1)[0] < 328


@pytest.mark.parametrize('row', [1, 2])
@pytest.mark.parametrize('gate_x, player_x, attempt', [
    (812, 1017, 3), (869, 990, 5), (569, 1010, 2), (184, 436, 6),
    (580, 436, 1), (812, 436, 0), (436, 436, 2),
])
def test_empty_middle_room_uses_own_name_relative_to_upper_door(row, gate_x, player_x, attempt):
    pos = (1, row)
    member = RaidMember(np.random.default_rng(36).integers(0, 255, (29, 143), dtype=np.uint8))
    image = combat(2, pos, 'guide', fist=False).bgr
    image[286:306, gate_x-11:gate_x+9] = (30, 240, 30)
    left = player_x - 45
    image[215:247, left:left+157] = member.map_name[:, :, None]
    if player_x > 1000:
        image[215:247, left+40:left+117] = 0  # 小地图挡住昵称中部
    f = Frame(image)
    assert direction(f, 2, pos) == 'up' and f.feet is None
    assert f.doors(2)['up'] == (gate_x, 518)
    assert member.six_feet(f, 344, under_map=True) == (player_x, 559)
    assert travel(f, 2, pos, (1, row + 1), 'up', attempt, member) == steer(gate_x - player_x, -41)


@pytest.mark.parametrize('case', ['missing', 'duplicate', 'no_gate', 'ring', 'combat', 'offscreen'])
def test_empty_middle_room_only_uses_a_unique_visible_name_without_a_ring(case):
    pos = (1, 2)
    member = RaidMember(np.random.default_rng(36).integers(0, 255, (29, 143), dtype=np.uint8))
    image = combat(2, pos).bgr if case == 'combat' else combat(2, pos, 'guide', fist=False).bgr
    if case != 'no_gate':
        image[286:306, 801:821] = (30, 240, 30)
    if case != 'missing':
        top = 500 if case == 'offscreen' else 215
        image[top:top+32, 950:1107] = member.map_name[:, :, None]
    if case == 'duplicate':
        image[215:247, 384:541] = member.map_name[:, :, None]
    f = Frame(image)
    assert f.attack_button == (case == 'combat')
    if case == 'ring':
        f.feet = (455, 605)
        assert travel(f, 2, pos, None, 'up', 3) == steer(812 - 455, 518 - 605)
    assert travel(f, 2, pos, None, 'up', 3, member) == travel(f, 2, pos, None, 'up', 3)


def test_second_stage_empty_left_gate_uses_own_name_when_the_portal_hides_the_ring():
    player = RaidMember(np.random.default_rng(7).integers(0, 255, (29, 143), dtype=np.uint8))
    pos = (2, 2)
    image = combat(2, pos, 'guide', fist=False).bgr
    image[565:585, 457:477] = (30, 240, 30)
    image[223:255, 350:507] = player.map_name[:, :, None]
    frame = Frame(image)
    assert not frame.feet and frame.doors(2)['left'][1] == 649
    x, y, ms = travel(frame, 2, pos, (1, 2), 'left', 2, player)
    assert x < 328 and y > 950 and 250 < ms < 400
    frame.attack_button = True
    assert travel(frame, 2, pos, (1, 2), 'left', 2, player) == travel(frame, 2, pos, (1, 2), 'left', 2)


def right_spawn_camp(x=440, y=614, case=None):
    member = RaidMember(np.random.default_rng(28).integers(0, 255, (29, 143), dtype=np.uint8))
    image = combat(2, (1, 3)).bgr if case == 'battle' else combat(2, (1, 3), 'guide', fist=False).bgr
    if case != 'no_gate':
        cv2.ellipse(image, (810, 567), (63, 121), 0, 0, 360, (236, 161, 40), -1)
    if case != 'no_arrow':
        image[553:578, 680:711] = (30, 240, 30)
    if case == 'upper':
        image[279:311, 370:395] = (30, 240, 30)
    if case != 'no_name':
        image[y-344:y-312, x-45:x+112] = member.map_name[:, :, None]
    if case == 'duplicate':
        image[355:387, 960:1117] = member.map_name[:, :, None]
    f = Frame(image)
    if case == 'other_ring':
        f.feet = (1205, 560)
    return f, member


@pytest.mark.parametrize('x', [414, 440, 661])
def test_second_stage_can_start_by_the_camp_right_gate_without_dying(x):
    frame, member = right_spawn_camp(x)
    assert frame.feet is None and member.six_feet(frame, 344, under_map=True) == (x, 614)
    assert 'up' not in frame.doors(2) and navigation._camp_right_gate(frame)
    assert travel(frame, 2, (1, 3), None, 'up', 0, member) == (78, 743, 1220)
    assert travel(frame, 2, (1, 3), None, 'up', 1, member) != (78, 743, 1220)
    assert travel(frame, 2, (1, 3), (1, 2), 'up', 0, member) == (328, 570, 680)


@pytest.mark.parametrize('case', ['upper', 'no_gate', 'no_arrow', 'no_name', 'duplicate', 'other_ring',
                                  'battle', 'top', 'left', 'far_right'])
def test_second_stage_does_not_guess_a_first_step_from_a_lone_right_gate(case):
    x = {'left': 220, 'far_right': 955}.get(case, 440)
    frame, member = right_spawn_camp(x, 548 if case == 'top' else 614, case)
    assert frame.attack_button == (case == 'battle')
    assert travel(frame, 2, (1, 3), None, 'up', 0, member) == (328, 570, 680)


def test_second_stage_camp_uses_both_ends_of_own_name_obscured_by_map():
    member = RaidMember(np.random.default_rng(35).integers(0, 255, (29, 143), dtype=np.uint8))
    pos = (1, 3)
    image = combat(2, pos, 'guide', fist=False).bgr
    image[296:316, 358:378] = (30, 240, 30)
    name = member.map_name
    image[203:235, 973:1130] = name[:, :, None]
    image[203:235, 1013:1090] = 0
    f = Frame(image)
    assert not f.feet and not member.six_feet(f, 344)
    assert member.six_feet(f, 344, under_map=True) == (1018, 547)
    gate_x, gate_y = f.doors(2)['up']
    assert travel(f, 2, pos, None, 'up', 1, member) == steer(gate_x - 1018, gate_y - 547)
    assert travel(f, 2, pos, None, 'up', 3, member) == steer(gate_x - 1018, gate_y - 547)
    assert travel(f, 2, pos, None, 'up', 0, member) == (328, 570, 680)
    image[203:235, 1090:1130] = 0
    assert member.six_feet(Frame(image), 344, under_map=True) is None


@pytest.mark.parametrize('gate_x', [780, 1016])
@pytest.mark.parametrize('distance', [85, 112, 130])
def test_camp_respawn_leaves_the_right_gate_and_rechecks_the_upper_one(gate_x, distance):
    pos = (1, 3)
    image = combat(2, pos, 'guide', 'members', fist=False).bgr
    cv2.ellipse(image, (gate_x, 567), (63, 121), 0, 0, 360, (236, 161, 40), -1)
    arrow = gate_x - distance
    image[553:578, arrow-15:arrow+16] = (30, 240, 30)
    camp = Frame(image)
    assert 'up' not in camp.doors(2)
    for attempt in (0, 1):
        assert travel(camp, 2, pos, (1, 0), 'up', attempt) == (78, 743, 1220)
    assert travel(camp, 2, pos, (1, 0), 'up', 2) != (78, 743, 1220)
    assert travel(camp, 2, pos, None, 'up', 0) == (328, 570, 680)
    # 到了上门可见的位置立即按实际距离走，不重复向左推。
    image[279:311, 370:395] = (30, 240, 30)
    near = Frame(image)
    near.feet = (1019, 547)
    gate = near.doors(2)['up']
    assert travel(near, 2, pos, (1, 0), 'up', 1) == steer(gate[0] - 1019, gate[1] - 547)


@pytest.mark.parametrize('missing', ['gate', 'arrow', 'right', 'camp', 'size'])
def test_camp_respawn_does_not_guess_the_exit_from_one_blue_or_green_effect(missing):
    pos = (1, 3)
    image = combat(2, pos, fist=missing == 'camp').bgr
    if missing != 'gate':
        radius = (32, 60) if missing == 'size' else (63, 121)
        cv2.ellipse(image, (780, 567), radius, 0, 0, 360, (236, 161, 40), -1)
    if missing != 'arrow':
        x = 876 if missing == 'right' else 653
        image[553:578, x:x+31] = (30, 240, 30)
    assert travel(Frame(image), 2, pos, (1, 0), 'up', 0) == (328, 570, 680)


@pytest.mark.parametrize('offset', [66, 145, 170])
def test_camp_respawn_does_not_follow_clipped_or_distant_green_marks(offset):
    pos = (1, 3)
    image = combat(2, pos, 'guide', fist=False).bgr
    cv2.ellipse(image, (924, 570), (63, 121), 0, 0, 360, (236, 161, 40), -1)
    x = 924 - offset
    image[552:577, x-16:x+16] = (30, 240, 30)
    assert travel(Frame(image), 2, pos, (1, 0), 'up', 0) == (328, 570, 680)


def test_second_stage_camp_tracks_high_arrow_and_name_partly_behind_map():
    member = RaidMember(np.random.default_rng(35).integers(0, 255, (29, 143), dtype=np.uint8))
    pos = (1, 3)
    image = combat(2, pos, 'guide', fist=False).bgr
    image[257:288, 319:345] = (30, 240, 30)
    image[204:236, 942:1007] = member.map_name[:, :65, None]
    image[204:236, 1007:1099] = 128
    f = Frame(image)
    assert not f.feet and not member.six_feet(f, 344)
    assert member.six_feet(f, 344, under_map=True) == (987, 548)
    x, y = f.doors(2)['up']
    assert y == 518 and 330 <= x <= 334
    assert travel(f, 2, pos, None, 'up', 3, member) == steer(x - 987, y - 548)
    image[348:380, 427:483] = member.map_name[:, :56, None]
    assert member.six_feet(Frame(image), 344, under_map=True) is None


@pytest.mark.parametrize('fist,x,height', [(True, 320, 31), (False, 1030, 31), (False, 320, 17)])
def test_second_stage_high_arrow_excludes_combat_map_and_small_icons(fist, x, height):
    f = combat(2, (1, 3), fist=fist)
    f.bgr[270-height//2:270-height//2+height, x:x+24] = (30, 240, 30)
    assert 'up' not in Frame(f.bgr).doors(2)


def test_second_stage_camp_ignores_similar_names_outside_map_and_duplicate_matches():
    member = RaidMember(np.random.default_rng(7).integers(0, 255, (29, 143), dtype=np.uint8))
    image = combat(2, (1, 3), 'guide', fist=False).bgr
    for x in (465, 973):
        image[203:235, x:x+157] = member.map_name[:, :, None]
        image[203:235, x+40:x+117] = 0
        assert member.six_feet(Frame(image), 344, under_map=True) is None


def test_retry_reads_the_name_again_after_the_home_profile_slides_in():
    partial = home_screen()
    ready = home_screen()
    ready.bgr[17:34, 224:340:2] = 255
    device = Device(ready, menu())
    r = device.raid()
    r.member = RaidMember.from_home(ready)
    assert r.member
    assert r.select(partial).page == 'ten'
    assert r.member and len(device.taps) == 2


@pytest.mark.parametrize('case', ['clear', 'high', 'low', 'no-top', 'no-bottom', 'dark', 'partial',
                                  'glare', 'flash', 'other-room', 'other-feet', 'no-combat', 'first'])
def test_second_stage_left_gate_with_arrow_covered_by_split_enemies(case):
    pos = (2, 2) if case == 'other-room' else (2, 1)
    image = combat(2, pos).bgr
    if case != 'no-top':
        image[518:572, :59] = (198, 147, 42)
    if case != 'no-bottom':
        image[600:685, :73] = (198, 147, 42)
    y = {'high': 740, 'low': 792}.get(case, 755)
    _split_circle(image, (38, y))
    if case == 'dark':
        image[710:, :120] //= 2
    elif case == 'partial':
        image[y:, :120] = 0
    elif case == 'glare':
        image[729:791, :101] = (248, 220, 83)
    frame = Frame(image)
    frame.feet = (507, 577) if case == 'other-feet' else None
    frame.attack_button = case != 'no-combat'
    frame.impact_flash = case == 'flash'
    assert 'left' not in frame.doors(2)
    move = travel(frame, 2, pos, (1, 1), 'left', 0 if case == 'first' else 3)
    if case in ('clear', 'high', 'low'):
        assert move[0] == 328 and move[1] < 650 and 340 <= move[2] <= 560
    elif case == 'first':
        assert move == (30, 824, 2450)
    else:
        assert move == (64, 915, 620)


def test_second_stage_follows_small_ring_to_boss_door_with_hidden_arrow():
    pos = (1, 1)
    image = combat(2, pos).bgr
    cv2.ellipse(image, (412, 566), (62, 20), 0, 0, 360, (246, 223, 85), 8)
    cv2.ellipse(image, (1082, 470), (58, 103), 0, 0, 360, (10, 10, 220), -1)
    frame = Frame(image)
    assert not frame.feet and 'up' not in frame.doors(2)
    assert frame.split_boss_gate() == (1082, 568)
    assert travel(frame, 2, pos, None, 'up', 3) == steer(1082 - 412, 0)
    assert travel(frame, 2, (1, 2), None, 'up', 3) != steer(1082 - 412, 0)


def test_second_stage_small_ring_adjusts_to_blue_door_without_following_teammate():
    pos = (1, 2)
    image = combat(2, pos).bgr
    image[319:349, 867:889] = (30, 240, 30)
    cv2.ellipse(image, (402, 566), (62, 20), 0, 0, 360, (164, 78, 42), 8)
    cv2.ellipse(image, (1038, 566), (62, 20), 0, 0, 360, (246, 223, 85), 8)
    frame = Frame(image)
    assert frame.feet is None
    gate, _ = frame.doors(2)['up']
    assert travel(frame, 2, pos, None, 'up', 2) == steer(gate - 1038, 0)


def split_right_wall_scene(case='edge'):
    image = combat(2, (1, 2)).bgr
    green, blue = (30, 240, 30), (234, 158, 62)
    if case != 'no-up':
        cv2.ellipse(image, (838, 330), (10, 14), 0, 0, 360, green, -1)
    if case != 'no-right':
        cv2.ellipse(image, (1060 if case == 'offset' else 1240, 581), (13, 10), 0, 0, 360, green, -1)
    if case != 'no-upper-blue':
        cv2.ellipse(image, (838, 473), (58, 110), 0, 0, 360, blue, -1)
    if case != 'no-side-blue':
        cv2.ellipse(image, (1344, 580), (52, 100), 0, 0, 360, blue, -1)
    if case != 'empty':
        x = 1090 if case == 'first-seat' else 1104
        image[280:296, x:x+15] = (60, 160, 215)
    if case == 'teammate':
        image[260:276, 1104:1119] = (40, 65, 180)
    if case not in ('no-player', 'skill-only'):
        x, y = (1291, 365) if case in ('shoulders', 'first-seat') else (1436, 339)
        if case == 'cloak':
            x, y = 1392, 456
        cv2.ellipse(image, (x, y), (17, 18), 0, 0, 360, (145, 166, 181), -1)
        cv2.line(image, (x-16, y+10), (x+14, y-10), (20, 20, 20), 4)
    if case == 'skill-only':
        cv2.circle(image, (1295, 484), 54, (240, 221, 92), 6)
    if case == 'wide':
        image[291:348, 1220:1435] = 255
    f = Frame(image)
    if case == 'flash':
        f.impact_flash = True
    return f


@pytest.mark.parametrize('case', ['shoulders', 'edge', 'cloak', 'first-seat'])
def test_split_right_wall_breaks_all_three_blind_moves_with_one_return_toward_upper_gate(case):
    f = split_right_wall_scene(case)
    assert f.tile(2) == (1, 2) and direction(f, 2, (1, 2)) == 'up'
    assert not f.feet and not navigation._split_ring(f)
    for attempt in (1, 2, 3, 55):
        x, y, duration = travel(f, 2, (1, 2), (1, 3), 'up', attempt)
        assert x < 140 and 780 < y < 826 and 630 < duration < 935
    # 回到门口要按新画面的脚圈微调，不能再向左拉。
    f.feet = (839, 568)
    assert travel(f, 2, (1, 2), None, 'up', 56) == (328, 577, 135)


@pytest.mark.parametrize('case', ['no-up', 'no-right', 'offset', 'no-upper-blue', 'no-side-blue',
                                  'empty', 'teammate', 'no-player', 'skill-only', 'wide', 'flash',
                                  'other-room', 'first'])
def test_split_right_wall_requires_single_player_visible_outline_and_both_verified_gates(case):
    f = split_right_wall_scene(case)
    pos = (1, 1) if case == 'other-room' else (1, 2)
    attempt = 0 if case == 'first' else 5
    assert travel(f, 2, pos, None, 'up', attempt)[0] > 328


def _split_circle(image, center, *, left_hidden=False):
    x, y = center
    cv2.ellipse(image, center, (72, 27), 0, 0, 360, (150, 87, 35), -1)
    cv2.ellipse(image, center, (54, 17), 0, 0, 360, (246, 223, 85), 8)
    if left_hidden:
        image[y-31:y+32, x-77:x+8] = 0


@pytest.mark.parametrize('case', ['covered', 'far', 'no-door', 'no-arrow', 'too-small', 'two-doors',
                                  'flash', 'other-room', 'ally', 'visible', 'first', 'no-upper'])
def test_split_up_exit_uses_the_lower_gate_after_the_camera_moves(case):
    pos = (1, 1) if case == 'other-room' else (1, 2)
    image = combat(2, pos).bgr
    x = 625 if case in ('far', 'no-upper') else 505
    for center in ([415, 625] if case == 'two-doors' else [x]):
        if case != 'no-arrow':
            arrow = np.array([(center - 11, 570), (center + 11, 570), (center, 597)])
            cv2.fillConvexPoly(image, arrow, (30, 240, 30))
        if case != 'no-door':
            axes = (40, 40) if case == 'too-small' else (58, 104)
            cv2.ellipse(image, (center, 721), axes, 0, 0, 360, (234, 158, 62), -1)
    if case == 'visible':
        image[319:349, 867:889] = (30, 240, 30)
    if case == 'far':
        cv2.ellipse(image, (1260, 470), (53, 99), 0, 0, 360, (234, 158, 62), -1)
    if case != 'ally':
        _split_circle(image, (1034, 608))
    f = Frame(image)
    f.feet = None if case == 'far' else (1034, 608)
    if case == 'flash':
        f.impact_flash = True
    cmd = travel(f, 2, pos, None, 'up', 0 if case == 'first' else 5)
    if case in ('covered', 'far'):
        assert cmd[0] > 328 and cmd[1] < 826 and 150 <= cmd[2] <= 460
    else:
        assert cmd[0] < 328


@pytest.mark.parametrize('arrow_y, feet', [(331, (484, 636)), (351, (635, 580)), (351, (979, 562))])
def test_split_blue_door_prefers_the_unique_bright_ring_over_light_at_the_gate(monkeypatch, arrow_y, feet):
    image = combat(2, (1, 2)).bgr
    cv2.ellipse(image, (844, arrow_y), (8, 12), 0, 0, 360, (30, 240, 30), -1)
    cv2.ellipse(image, (844, 470), (46, 83), 0, 0, 360, (234, 158, 62), -1)
    _split_circle(image, feet)
    f = Frame(image)
    f.feet = None
    monkeypatch.setattr(navigation, 'small_player_feet', lambda _: (970, 592) if feet[0] < 844 else None)
    goal = f.doors(2)['up']
    assert abs(goal[0]-844) <= 2 and goal[1] == 568
    dx, dy, ms = travel(f, 2, (1, 2), None, 'up', 2)
    assert (dx > 328) == (feet[0] < 844) and dy <= 826 and ms > 150


@pytest.mark.parametrize('case', ['no-blue', 'other-stage', 'no-fight', 'too-low', 'wide', 'map'])
def test_split_low_arrow_requires_a_blue_gate_and_fighting_layout(case):
    image = combat(2, (1, 2)).bgr
    x = 1120 if case == 'map' else 844
    y = 371 if case == 'too-low' else 351
    cv2.ellipse(image, (x, y), (18 if case == 'wide' else 8, 12), 0, 0, 360, (30, 240, 30), -1)
    if case != 'no-blue':
        cv2.ellipse(image, (x, 470), (46, 83), 0, 0, 360, (234, 158, 62), -1)
    f = Frame(image)
    f.attack_button = case != 'no-fight'
    assert 'up' not in f.doors(3 if case == 'other-stage' else 2)


@pytest.mark.parametrize('point,obscured', [((1039, 536), False), ((1096, 620), False),
                                           ((1177, 535), True), ((614, 558), False)])
def test_split_door_rechecks_the_smaller_ring_when_normal_detectors_miss(point, obscured, monkeypatch):
    image = combat(2, (1, 1)).bgr
    cv2.ellipse(image, (856, 470), (58, 103), 0, 0, 360, (10, 10, 220), -1)
    _split_circle(image, point, left_hidden=obscured)
    frame = Frame(image)
    frame.feet = None
    monkeypatch.setattr(navigation, 'small_player_feet', lambda f: None)
    x, y = navigation._split_ring(frame)
    assert abs(x - point[0]) < 5 and abs(y - point[1]) < 4
    tx, ty = frame.split_boss_gate()
    command = travel(frame, 2, (1, 1), None, 'up', 2)
    assert command == steer(tx - x, ty - y if abs(ty - y) >= 23 else 0)


@pytest.mark.parametrize('side', [-1, 1])
@pytest.mark.parametrize('case', ['overlap', 'no-red', 'no-player', 'flash'])
def test_split_return_gate_does_not_pull_player_back_down(monkeypatch, side, case):
    image = combat(2, (1, 1)).bgr
    if case != 'no-red':
        cv2.ellipse(image, (933, 470), (58, 103), 0, 0, 360, (10, 10, 220), -1)
    if case != 'no-player':
        _split_circle(image, (410, 730))
    gate = (410 + side * 74, 723)
    cv2.ellipse(image, gate, (52, 105), 0, 0, 360, (239, 171, 71), -1)
    cv2.ellipse(image, gate, (52, 105), 0, 0, 360, (249, 242, 183), 31)
    frame = Frame(image)
    frame.feet = None
    frame.impact_flash = case == 'flash'
    monkeypatch.setattr(navigation, 'small_player_feet', lambda _: None)
    if case == 'overlap':
        assert travel(frame, 2, (1, 1), None, 'up', 3) == steer(933 - 410, 568 - 730)
    else:
        assert navigation._split_ring(frame) is None


@pytest.mark.parametrize('case', ['edge', 'no-red', 'no-blue', 'other-room', 'mismatch', 'dim', 'flash',
                                  'one-arc', 'white', 'second', 'empty'])
def test_split_right_edge_requires_own_arcs_and_both_doors(monkeypatch, case):
    pos = (1, 2) if case == 'other-room' else (1, 1)
    image = combat(2, pos).bgr
    if case != 'no-red':
        cv2.ellipse(image, (835, 470), (58, 103), 0, 0, 360, (10, 10, 220), -1)
    if case != 'no-blue':
        cv2.ellipse(image, (1354, 557), (44, 112), 0, 0, 360, (212, 149, 62), -1)
    if case in ('no-red', 'other-room', 'mismatch'):
        x = 640 if case == 'mismatch' else 835
        image[319:349, x-11:x+11] = (30, 240, 30)
    if case != 'empty':
        _split_circle(image, (1403, 673))
        image[674:701, 1328:1398] = 0
        image[644:672, 1409:] = 0
    if case == 'dim':
        image[642:710, 1328:] //= 2
    if case == 'one-arc':
        image[674:704, 1328:] = 0
    if case == 'white':
        image[662:685, 1381:1426] = 255
    if case == 'second':
        _split_circle(image, (602, 584))
    f = Frame(image)
    f.feet = None
    f.impact_flash = case == 'flash'
    monkeypatch.setattr(navigation, 'small_player_feet', lambda _: None)
    if case == 'second':
        assert navigation._split_ring(f, right_exit=True) is None
        assert travel(f, 2, pos, None, 'up', 2)[0] > 328
    elif case == 'edge':
        assert navigation._split_ring(f) is None
        x, y = navigation._split_ring(f, right_exit=True)
        assert abs(x - 1403) <= 4 and abs(y - 673) <= 3
        assert travel(f, 2, pos, None, 'up', 2) == steer(835 - x, 568 - y)
    else:
        assert travel(f, 2, pos, None, 'up', 2) == (558, 895, 425)


@pytest.mark.parametrize('right,point,active', [(1238, (1323, 706), True), (None, (1323, 706), False),
                                                (940, (1323, 706), False), (1238, (705, 675), False)])
def test_split_hidden_red_door_returns_only_from_confirmed_right_exit(right, point, active):
    image = combat(2, (1, 1)).bgr
    if right:
        image[560:590, right-10:right+10] = (30, 240, 30)
    _split_circle(image, point, left_hidden=point[0] > 1100)
    frame = Frame(image)
    frame.feet = None
    assert not frame.split_boss_gate()
    x, y, _ = travel(frame, 2, (1, 1), None, 'up', 2)
    if active:
        assert x < 328 and y < 826
    else:
        assert (x, y) == (558, 895)


@pytest.mark.parametrize('case', ['ally', 'glint', 'door', 'button', 'no-halo', 'ambiguous', 'flash', 'fragment'])
def test_split_ring_rejects_ambiguous_arcs_and_door_effects(case):
    image = combat(2, (1, 1)).bgr
    if case == 'ally':
        cv2.ellipse(image, (530, 585), (54, 17), 0, 0, 360, (159, 72, 40), 8)
    if case == 'glint':
        cv2.ellipse(image, (1184, 550), (54, 17), 0, 0, 360, (246, 223, 85), -1)
    if case == 'door':
        cv2.ellipse(image, (1348, 600), (52, 111), 0, 0, 360, (246, 223, 85), 8)
    if case == 'no-halo':
        cv2.ellipse(image, (620, 545), (54, 17), 0, 0, 360, (246, 223, 85), 8)
    if case == 'button':
        _split_circle(image, (1294, 490))
    if case in ('ambiguous', 'flash', 'fragment'):
        _split_circle(image, (572, 536), left_hidden=case == 'fragment')
    if case == 'ambiguous':
        _split_circle(image, (999, 583))
    f = Frame(image)
    f.impact_flash = case == 'flash'
    assert navigation._split_ring(f) is None


def test_second_stage_rejects_short_red_flashes_and_ambiguous_gates():
    image = combat(2, (1, 1)).bgr
    image[388:527, 810:928] = (12, 15, 215)
    assert Frame(image).split_boss_gate() is None
    for x in (632, 1082):
        cv2.ellipse(image, (x, 470), (58, 103), 0, 0, 360, (10, 10, 220), -1)
    assert Frame(image).split_boss_gate() is None


def test_second_stage_recovers_when_ring_is_cut_off_at_right_edge():
    pos = (1, 2)
    image = combat(2, pos).bgr
    image[532:544, 1403:] = (255, 175, 65)
    frame = Frame(image)
    assert frame.feet is None
    assert travel(frame, 2, pos, (1, 3), 'up', 0)[0] > 328
    x, _, duration = travel(frame, 2, pos, (1, 3), 'up', 1)
    assert x < 328 and duration > 800
    image[450:630, 1398:] = (255, 175, 65)
    assert not Frame(image).clipped_ring_on_right()


@pytest.mark.parametrize('col,feet', [(2, (625, 561)), (3, (332, 569)), (2, None)])
def test_last_row_leaves_the_upper_gate_lane_before_crossing_from_left(col, feet):
    pos = (col, 4)
    f = combat(3, pos, 'guide', fist=False)
    f.feet = feet
    for previous in ((col - 1, 4), None):
        x, y, ms = travel(f, 3, pos, previous, 'right', 0)
        assert x > 500 and y > 900 and 850 <= ms <= 1350
    assert travel(f, 3, pos, (col, 3), 'right', 0) == (635, 859, 2540)


def test_last_row_uses_own_name_instead_of_a_false_ring_on_the_left_door():
    member = RaidMember(np.random.default_rng(25).integers(0, 255, (29, 143), dtype=np.uint8))
    pos = (3, 4)
    f = combat(3, pos, 'guide', fist=False)
    f.bgr[225:257, 287:444] = member.map_name[:, :, None]
    f.feet = (172, 496)
    assert travel(f, 3, pos, (2, 4), 'right', 0, member) == steer(690, 690 - 569)
    assert travel(f, 3, pos, (2, 4), 'right', 0) == (605, 963, 1070)
    f.attack_button = True
    assert travel(f, 3, pos, (2, 4), 'right', 0, member) == travel(f, 3, pos, (2, 4), 'right', 0)


@pytest.mark.parametrize('col', [1, 2, 3])
def test_last_row_crosses_empty_lower_lane_once_after_leaving_left_door(col):
    member = RaidMember(np.random.default_rng(137).integers(0, 255, (29, 143), dtype=np.uint8))
    pos, previous = (col, 4), (col - 1, 4)
    frame = combat(3, pos, 'guide', fist=False)
    frame.bgr[324:356, 382:539] = member.map_name[:, :, None]
    frame.feet = None
    assert member.six_feet(frame, 344) == (427, 668)
    x, y, ms = travel(frame, 3, pos, previous, 'right', 1, member)
    assert x > 520 and 804 <= y <= 834 and 1900 <= ms <= 2200
    for attempt in (0, 2, 3):
        assert travel(frame, 3, pos, previous, 'right', attempt, member)[2] < 1400


@pytest.mark.parametrize('case', ['from_camp', 'unknown', 'combat', 'no_name', 'gate', 'upper', 'low',
                                  'right_half', 'ring'])
def test_last_row_keeps_short_step_without_clear_lower_lane(case):
    member = RaidMember(np.random.default_rng(138).integers(0, 255, (29, 143), dtype=np.uint8))
    pos = (3, 4)
    previous = {'from_camp': (3, 3), 'unknown': None}.get(case, (2, 4))
    frame = combat(3, pos, 'guide', fist=False)
    x = 830 if case == 'right_half' else 382
    y = {'upper': 240, 'low': 405}.get(case, 324)
    if case != 'no_name':
        frame.bgr[y:y+32, x:x+157] = member.map_name[:, :, None]
    if case == 'gate':
        frame.bgr[562:585, 1091:1113] = (30, 240, 30)
        assert 'right' in frame.doors(3)
    frame.attack_button = case == 'combat'
    frame.feet = (440, 662) if case == 'ring' else None
    assert travel(frame, 3, pos, previous, 'right', 1, member)[2] < 1400


@pytest.mark.parametrize('name_x, bright, long_step', [(382, True, True), (524, True, False), (382, False, False)])
def test_last_row_can_cross_when_name_and_real_ring_agree(name_x, bright, long_step):
    member = RaidMember(np.random.default_rng(47).integers(0, 255, (29, 143), dtype=np.uint8))
    frame = combat(3, (2, 4), 'guide', fist=False)
    frame.bgr[324:356, name_x:name_x+157] = member.map_name[:, :, None]
    if bright:
        cv2.ellipse(frame.bgr, (427, 668), (78, 26), 0, 0, 360, (246, 223, 85), 8)
    else:
        frame.feet = (427, 668)
    assert frame.feet
    step = travel(frame, 3, (2, 4), (1, 4), 'right', 1, member)
    assert (step[2] >= 1900) == long_step
    assert travel(frame, 3, (2, 4), (1, 4), 'right', 2, member)[2] < 1400


def test_last_row_long_crossing_requires_a_lower_left_combat_spawn():
    f = combat(3, (1, 4))
    f.feet = (219, 753)
    assert travel(f, 3, (1, 4), (0, 4), 'right', 0) == (640, 832, 4100)
    f.feet = (1280, 700)
    assert travel(f, 3, (1, 4), (0, 4), 'right', 0)[2] < 1500


@pytest.mark.parametrize('attempt', [0, 1, 2, 3, 5])
def test_last_row_bottom_ring_prevents_pushing_down_or_back_again(attempt):
    pos = (1, 4)
    image = combat(3, pos).bgr
    cv2.ellipse(image, (412, 786), (84, 28), 0, 0, 360, (246, 223, 85), 10)
    f = Frame(image)
    assert f.feet is None and not f.doors(3)
    assert travel(f, 3, pos, (0, 4), 'right', attempt) == steer(930, -86)
    image[573:600, 1228:1263] = (30, 240, 30)
    near = Frame(image)
    near.feet = (330, 746)
    gate = near.doors(3)['right']
    assert travel(near, 3, pos, (0, 4), 'right', attempt + 1) == steer(gate[0] - 412 - 28, gate[1] - 786)


def combat_at_right_gate(x=1198, *, arrow=True, blue=True, bright=True):
    f = combat(3, (1, 4))
    if arrow:
        f.bgr[570:600, 1228:1263] = (30, 240, 30)
    if blue:
        f.bgr[515:665, 1345:1425] = (240, 180, 60)
    color = (246, 223, 85) if bright else (150, 86, 42)
    cv2.ellipse(f.bgr, (x, 784), (84, 28), 0, 0, 360, color, 10)
    f.feet = None
    return f


@pytest.mark.parametrize('x,attempt', [(1198, 6), (1190, 7)])
def test_bottom_ring_below_attack_button_returns_to_right_gate(x, attempt):
    f = combat_at_right_gate(x)
    gate = f.doors(3)['right']
    assert gate[0] >= 1310 and f.near_blue_door(*gate)
    dx, dy, duration = travel(f, 3, (1, 4), (0, 4), 'right', attempt)
    assert dx > 328 and dy < 740 and 320 <= duration <= 700


@pytest.mark.parametrize('case', ['arrow', 'blue', 'flash', 'dark', 'first', 'ambiguous'])
def test_right_gate_ring_extension_needs_clear_door_and_both_sides(case):
    f = combat_at_right_gate(arrow=case != 'arrow', blue=case != 'blue', bright=case != 'dark')
    if case == 'ambiguous':
        cv2.ellipse(f.bgr, (740, 784), (84, 28), 0, 0, 360, (246, 223, 85), 10)
    f.impact_flash = case == 'flash'
    attempt = 0 if case == 'first' else 6
    cmd = travel(f, 3, (1, 4), (0, 4), 'right', attempt)
    assert cmd == ((605, 963, 1070) if case == 'first' else (328, 1053, 177))


@pytest.mark.parametrize('case', ['dark', 'half', 'flash', 'second', 'empty', 'effect', 'high'])
def test_last_row_ignores_uncertain_bottom_rings_and_other_rooms(case):
    pos = (1, 4)
    image = combat(3, pos, fist=case != 'empty').bgr
    color = (158, 87, 33) if case == 'dark' else (246, 223, 85)
    cv2.ellipse(image, (412, 786), (84, 28), 0, 0, 360, color, 10)
    if case in ('half', 'effect'):
        image[720:, 412:] = 0
        if case == 'effect':
            image[762:804, 450:505] = color
    if case == 'flash':
        image[768:806, 363:460] = 255
    if case == 'second':
        cv2.ellipse(image, (768, 786), (84, 28), 0, 0, 360, color, 10)
    f = Frame(image)
    f.feet = (472, 560) if case == 'high' else None
    expected = steer(690, 130) if case == 'high' else (639, 959, 510)
    assert travel(f, 3, pos, (0, 4), 'right', 1) == expected


def test_camp_entered_through_wrong_gate_returns_to_the_nearby_lower_door():
    pos = (3, 3)
    f = combat(3, pos, 'guide', fist=False)
    f.bgr[529:552, 255:277] = (30, 240, 30)
    f.feet = (418, 628)
    x, y, ms = travel(f, 3, pos, (3, 4), 'down', 0)
    assert x < 328 and y > 970 and ms < 900
    assert travel(f, 3, pos, None, 'down', 0) == (603, 945, 2402)


def test_third_stage_uses_own_name_when_the_right_door_is_ahead_and_ring_is_hidden():
    member = RaidMember(np.random.default_rng(61).integers(0, 255, (29, 143), dtype=np.uint8))
    pos = (2, 4)
    image = combat(3, pos, 'guide', fist=False).bgr
    image[562:585, 1271:1293] = (30, 240, 30)
    image[287:319, 901:1058] = member.map_name[:, :, None]
    f = Frame(image)
    assert f.feet is None and member.six_feet(f, 344) == (946, 631)
    gate_x, gate_y = f.doors(3)['right']
    assert gate_y == 649
    expected = steer(gate_x - 946 - 28, 0)
    assert travel(f, 3, pos, (1, 4), 'right', 2, member) == expected
    assert travel(f, 3, pos, (1, 4), 'right', 3, member) == expected
    f.attack_button = True
    assert travel(f, 3, pos, (1, 4), 'right', 3, member) == travel(f, 3, pos, (1, 4), 'right', 3)


def test_right_portal_after_transformation_uses_clipped_name_to_leave_bottom_edge():
    member = RaidMember(np.random.default_rng(123).integers(0, 255, (29, 143), dtype=np.uint8))
    pos = (3, 4)
    image = combat(3, pos, 'guide', fist=False).bgr
    image[562:585, 1246:1268] = (30, 240, 30)
    image[444:476, 1380:] = member.map_name[:, :60, None]
    f = Frame(image)
    assert f.feet is None and member.six_feet(f, 344) is None
    assert member.six_feet(f, 344, right_edge=True) == (1425, 788)
    for attempt in range(1, 6):
        x, y, duration = travel(f, 3, pos, (3, 3), 'right', attempt, member)
        assert x < 328 and y < 650 and 400 <= duration < 700


@pytest.mark.parametrize('case', ['duplicate', 'high', 'center', 'short'])
def test_clipped_name_fallback_requires_a_unique_match_at_lower_right(case):
    member = RaidMember(np.random.default_rng(127).integers(0, 255, (29, 143), dtype=np.uint8))
    image = combat(3, (3, 4), 'guide', fist=False).bgr
    x = 735 if case == 'center' else 1380
    y = 235 if case == 'high' else 444
    width = 22 if case == 'short' else 60
    image[y:y+32, x:x+width] = member.map_name[:, :width, None]
    if case == 'duplicate':
        image[312:344, 665:725] = member.map_name[:, :60, None]
    assert member.six_feet(Frame(image), 344, right_edge=True) is None


def test_third_stage_respawn_near_left_door_moves_right_to_find_lower_portal():
    pos = (3, 3)
    image = combat(3, pos, 'guide', fist=False).bgr
    image[562:585, 222:244] = (30, 240, 30)
    frame = Frame(image)
    assert direction(frame, 3, pos) == 'down'
    assert travel(frame, 3, pos, None, 'down', 1) == (620, 875, 1700)
    image[525:550, 490:512] = (30, 240, 30)
    frame = Frame(image)
    frame.feet = (490, 590)
    x, y, _ = travel(frame, 3, pos, None, 'down', 2)
    assert x == 328 and y > 826


@pytest.mark.parametrize('gate', (110, 327, 426))
def test_camp_lower_portal_visible_to_left_without_ring(gate):
    pos = (3, 3)
    image = combat(3, pos, 'guide', fist=False).bgr
    image[525:550, gate - 11:gate + 11] = (30, 240, 30)
    f = Frame(image)
    assert f.feet is None
    walk = (66, 840, 980)
    assert travel(f, 3, pos, None, 'down', 2) != walk
    for attempt in (3, 4, 17):
        assert travel(f, 3, pos, None, 'down', attempt) == walk
    assert travel(f, 3, (0, 3), None, 'down', 5) != walk
    f.feet = (gate, 600)
    x, y, _ = travel(f, 3, pos, None, 'down', 9)
    assert x == 328 and y > 826


def third_start_door(case='', *, x=494, gate=341):
    member = RaidMember(np.random.default_rng(83).integers(0, 255, (29, 143), dtype=np.uint8))
    image = combat(3, (0, 0)).bgr if case == 'combat' else combat(3, (0, 0), 'guide', fist=False).bgr
    y = 435 if case == 'low' else 284
    if case != 'name':
        image[y:y+32, x-45:x+112] = member.map_name[:, :, None]
    if case == 'twin':
        image[327:359, 852:1009] = member.map_name[:, :, None]
    if case != 'arrow':
        image[525:550, gate-11:gate+11] = (30, 240, 30)
    if case != 'door':
        gx = gate + 350 if case == 'displaced' else gate
        cv2.ellipse(image, (gx, 698), (55, 87), 0, 0, 360, (250, 146, 50), 16)
    f = Frame(image)
    if case == 'ring':
        f.feet = (820, 674)
    assert f.attack_button == (case == 'combat')
    return f, member


@pytest.mark.parametrize('x,gate', [(494, 341), (633, 242), (585, 470)])
def test_third_stage_start_checks_visible_lower_door_before_long_right_swipe(x, gate):
    f, member = third_start_door(x=x, gate=gate)
    assert f.feet is None
    assert member.six_feet(f, 344) == (x, 628)
    goal = f.doors(3)['down']
    assert f.near_blue_door(*goal)
    actual = travel(f, 3, (0, 0), None, 'down', 0, member)
    assert actual == steer(goal[0] - x, 784 - 628)
    assert actual[0] < 328 and actual[1] > 826 and actual[2] < 900


@pytest.mark.parametrize('case', ['name', 'twin', 'missing_member', 'arrow', 'door', 'displaced',
                                  'combat', 'ring', 'low', 'right', 'previous'])
def test_third_stage_start_keeps_default_if_lower_door_or_identity_is_unclear(case):
    f, member = third_start_door(case, gate=752 if case == 'right' else 341)
    previous = (0, 1) if case == 'previous' else None
    if case == 'missing_member':
        member = None
    assert travel(f, 3, (0, 0), previous, 'down', 0, member) == (602, 950, 1860)


def test_third_stage_start_does_not_replace_other_spawns_or_later_steps():
    f, member = third_start_door()
    assert travel(f, 3, (0, 1), None, 'down', 0, member) == (427, 1062, 765)
    assert travel(f, 3, (3, 3), None, 'down', 0, member) == (603, 945, 2402)
    f.feet = (315, 668)
    assert travel(f, 3, (0, 0), None, 'down', 1, member) == steer(0, 116)


@pytest.mark.parametrize('x,gate,side', [(370, 591, 1), (973, 391, -1)])
def test_ten_tails_lower_door_uses_current_name_when_feet_hidden(x, gate, side):
    player = RaidMember(np.random.default_rng(7).integers(0, 255, (29, 143), dtype=np.uint8))
    pos = (0, 1)
    image = combat(3, pos, 'guide', fist=False).bgr
    image[431:463, x:x+157] = player.map_name[:, :, None]
    image[525:550, gate-11:gate+11] = (30, 240, 30)
    f = Frame(image)
    assert f.feet is None
    dx, dy, duration = travel(f, 3, pos, None, 'down', 1, player)
    assert (dx - 328) * side > 180 and dy == 826 and 220 < duration < 1070
    f.feet = (gate, 595)
    dx, dy, _ = travel(f, 3, pos, None, 'down', 1, player)
    assert dx == 328 and dy > 826


def test_ten_tails_never_uses_ambiguous_names_or_combat_title_for_lower_door():
    player = RaidMember(np.random.default_rng(42).integers(0, 255, (29, 143), dtype=np.uint8))
    pos = (0, 1)
    image = combat(3, pos, fist=True).bgr
    image[525:550, 681:703] = (30, 240, 30)
    image[431:463, 370:527] = player.map_name[:, :, None]
    f = Frame(image)
    assert f.attack_button
    assert travel(f, 3, pos, None, 'down', 1, player) == travel(f, 3, pos, None, 'down', 1)
    image[245:277, 921:1078] = player.map_name[:, :, None]
    f = Frame(image)
    f.attack_button = False
    assert travel(f, 3, pos, None, 'down', 1, player) == travel(f, 3, pos, None, 'down', 1)


def with_arrow(frame, side, *, color=(11, 121, 250)):
    points = np.array([(0, 0), (58, 36), (0, 73), (13, 36)])
    if side == 'left':
        points[:, 0] = 58 - points[:, 0]
    points += (45 if side == 'left' else 1230, 376)
    cv2.fillPoly(frame.bgr, [points], color)
    return Frame(frame.bgr)


@pytest.mark.parametrize('side, dx', [('left', 52), ('right', 603)])
def test_only_repeated_arrows_in_boss_room_start_a_chase(side, dx):
    end = picture('victory', 'clear_time', 'back')
    boss = combat(3, (4, 4))
    arrow = with_arrow(combat(3, (4, 4)), side)
    device = Device(boss, boss, arrow, arrow, arrow, arrow, end)
    assert Battle(device.raid()).run().victory
    assert device.moves == [(328, 826, 612, 797, 1270), (328, 826, dx, 849, 920)]
    assert device.skills > 0


def boss_arrow(side=None, *, green=115):
    f = combat(3, (4, 4))
    if side:
        f = with_arrow(f, side)
    f.bgr[749:757, 269:810] = (10, green, 250)
    return Frame(f.bgr)


def visible_boss(player, boss, *, case=None):
    frame = boss_arrow('left' if case == 'arrow' else None)
    color = (164, 78, 42) if case == 'teammate' else (246, 223, 85)
    if player:
        cv2.ellipse(frame.bgr, player, (78, 26), 0, 0, 360, color, 8)
    for target in [boss, (728, 626)] if case == 'two' else [boss]:
        if case != 'fire':
            cv2.ellipse(frame.bgr, target, (84, 29), 0, 0, 360, (20, 25, 185), -1)
        if case != 'empty':
            cv2.ellipse(frame.bgr, target, (45, 16), 0, 0, 360, (86, 183, 251), -1)
    if case == 'flash':
        frame.impact_flash = True
    return frame


@pytest.mark.parametrize('x, tx', [(402, 1138), (928, 100)])
def test_ten_tails_turns_to_visible_boss_without_waiting_for_an_arrow(x, tx):
    device = Device()
    battle = Battle(device.raid())
    battle.stage, battle.pos, battle.way, battle.attempt = 3, (4, 4), 'fight', 1
    frame = visible_boss((x, 598), (tx, 640))
    battle.step(frame, 3, (4, 4), None)
    assert len(device.moves) == 1 and not device.taps and not battle.attacked_boss
    _, _, dx, dy, ms = device.moves[0]
    assert (dx - 328) * (tx - x) > 0 and dy > 826 and 360 <= ms <= 1050
    device.time += 1
    battle.step(frame, 3, (4, 4), None)
    assert len(device.moves) == 1 and device.taps and battle.attacked_boss


@pytest.mark.parametrize('case', ['near', 'teammate', 'two', 'empty', 'fire', 'flash', 'arrow', 'cover'])
def test_ten_tails_skips_visible_chase_on_unclear_or_conflicting_targets(case):
    device = Device()
    battle = Battle(device.raid())
    battle.stage, battle.pos, battle.way, battle.attempt = 3, (4, 4), 'fight', 1
    frame = visible_boss((402, 598), (610 if case == 'near' else 1140, 639), case=case)
    if case == 'cover':
        battle.cover_until = device.time + 5
    battle.step(frame, 3, (4, 4), None)
    assert not device.moves
    assert bool(device.taps) == (case != 'cover')


@pytest.mark.parametrize('case', ['clear', 'top-only', 'bottom-only', 'teammate', 'filled', 'column',
                                  'not-at-wall', 'high', 'near', 'two', 'flash', 'arrow', 'cover'])
def test_six_player_turns_from_clipped_right_ring_only_towards_clear_distant_boss(case):
    from naruto_team_raid.pursuit import verified_squad_feet

    y = 469 if case == 'high' else 525
    target = (1090, 565) if case == 'near' else (325, 565)
    frame = visible_boss((1450, y), target, case=case)
    if case == 'top-only':
        frame.bgr[y:, 1360:] = 0
    if case == 'bottom-only':
        frame.bgr[:y, 1360:] = 0
    if case == 'not-at-wall':
        frame.bgr[:, 1422:] = 0
    if case == 'filled':
        frame.bgr[y-9:y+9, 1395:] = (246, 223, 85)
    if case == 'column':
        frame.bgr[420:740, 1360:1375] = (246, 223, 85)
    assert not verified_squad_feet(frame)
    device = Device()
    battle = Battle(device.raid())
    battle.stage, battle.pos, battle.way, battle.attempt = 3, (4, 4), 'fight', 1
    if case == 'cover':
        battle.cover_until = device.time + 5
    battle.step(frame, 3, (4, 4), None)
    if case != 'clear':
        assert not device.moves
        return
    assert len(device.moves) == 1 and not device.taps
    _, _, x, dy, duration = device.moves[0]
    assert x < 100 and 826 < dy < 875 and 800 <= duration <= 1050
    device.time += 1
    battle.step(frame, 3, (4, 4), None)
    assert len(device.moves) == 1 and device.taps


@pytest.mark.parametrize('case', ['clear', 'ally', 'missing-rim', 'gap', 'top', 'bottom', 'cut', 'column',
                                  'glare', 'filled', 'other', 'near', 'two', 'flash', 'arrow', 'cover'])
def test_final_room_follows_boss_when_only_the_inside_of_the_right_edge_ring_is_bright(case):
    # 求道玉蓄力时，本号贴在最右侧，脚圈内侧很亮，延伸到屏幕右边缘的两端偏暗。
    y = 637
    target = (1100, 638) if case == 'near' else (113, 638)
    frame = visible_boss((336, 601) if case == 'other' else None, target, case=case)
    image = frame.bgr
    if case != 'missing-rim':
        cv2.ellipse(image, (1440, y), (70, 22), 0, 0, 360, (154, 131, 57), 7)
    if case != 'ally':
        cv2.ellipse(image, (1440, y), (70, 22), 0, 138, 222, (246, 225, 91), 12)
    if case == 'gap':
        image[y-10:y+11, 1360:1392] = 0
    if case == 'top':
        image[y:, 1360:] = 0
    if case == 'bottom':
        image[:y, 1360:] = 0
    if case == 'cut':
        image[:, 1422:] = 0
    if case == 'column':
        image[420:740, 1360:1375] = (246, 223, 85)
    if case in ('glare', 'filled'):
        image[y-8:y+9, 1395:] = 255 if case == 'glare' else (146, 130, 58)
    device = Device()
    battle = Battle(device.raid())
    battle.stage, battle.pos, battle.way, battle.attempt = 3, (4, 4), 'fight', 1
    if case == 'cover':
        battle.cover_until = device.time + 5
    battle.step(frame, 3, (4, 4), None)
    if case != 'clear':
        assert not device.moves
        return
    assert len(device.moves) == 1 and not device.taps
    _, _, x, dy, duration = device.moves[0]
    assert x < 100 and 815 <= dy <= 837 and 800 <= duration <= 1050
    device.time += 1
    battle.step(frame, 3, (4, 4), None)
    assert len(device.moves) == 1 and device.taps


@pytest.mark.parametrize('left', [True, False])
@pytest.mark.parametrize('case', ['away', 'aligned', 'other-fire', 'both-fire', 'glare', 'no-hit', 'both-hit',
                                  'close', 'different-row', 'middle', 'no-ring', 'teammate', 'two', 'arrow',
                                  'flash', 'cover'])
def test_ten_tails_turns_only_when_firing_away_from_the_wall_boss(left, case):
    # 末房实测，首领橙心横坐标为 89，正好能取到完整的红圈检查区域。
    toward = -1 if left else 1
    wall = 89 if left else 1350
    tx, ty = wall - (220 * toward if case == 'middle' else 0), 606
    x = tx - toward * (220 if case == 'close' else 349)
    y = 695 if case == 'different-row' else 634
    frame = visible_boss((x, y), (tx, ty), case='empty' if case == 'no-ring' else case)
    if case != 'no-hit':
        for start in ((15, 1205) if case == 'both-hit' else (15 if left else 1205,)):
            cv2.putText(frame.bgr, '83296', (start, 332), cv2.FONT_HERSHEY_SIMPLEX, 2,
                        (25, 205, 254), 5, cv2.LINE_AA)
    for direction in ((-1, 1) if case == 'both-fire' else (toward if case == 'aligned' else -toward,)):
        flame = np.array([(145, -123), (335, -149), (335, -78), (178, -103)])
        if case == 'other-fire':
            flame[:, 0] += 132
        if case == 'glare':
            flame = np.array([(130, -153), (335, -153), (335, -81), (130, -81)])
        cv2.fillPoly(frame.bgr, [flame * (direction, 1) + (x, y)], (10, 195, 255))
    device = Device()
    battle = Battle(device.raid())
    battle.stage, battle.pos, battle.way, battle.attempt = 3, (4, 4), 'fight', 1
    if case == 'cover':
        battle.cover_until = device.time + 5
    battle.step(frame, 3, (4, 4), None)
    if case != 'away':
        assert not device.moves
        return
    assert len(device.moves) == 1 and not device.taps
    _, _, dx, dy, duration = device.moves[0]
    assert (dx - 328) * toward > 0 and dy < 826 and 360 <= duration <= 540
    device.time += 1
    battle.step(frame, 3, (4, 4), None)
    assert len(device.moves) == 1 and device.taps


def fallen_arrow(side, case):
    image = boss_arrow(side).bgr
    image[28:66, 55:82] = (19, 24, 29)
    image[39:56, 58:80] = (38, 41, 47)
    image[41:48, 112:228] = (17, 20, 42)
    image[35:47, 15:47] = (5, 165, 215)
    image[56:72, 110:171] = (186, 121, 37)
    if case == 'low':
        image[42:47, 113:116] = (29, 89, 246)
    elif case == 'portrait':
        image[36:51, 59:79] = (131, 151, 182)
    elif case == 'black':
        image[28:66, 55:82] = 0
    elif case == 'no-hp':
        image[41:48, 112:228] = 0
    elif case == 'no-number':
        image[32:69, 13:50] = 0
    elif case == 'no-dots':
        image[56:72, 108:174] = 0
    elif case == 'dim':
        image[24:78, :238] //= 4
    return Frame(image)


def returning_frame(stage, pos, case='fallen'):
    f = combat(stage, pos)
    f.bgr[24:78, :238] = fallen_arrow(None, case).bgr[24:78, :238]
    return Frame(f.bgr)


@pytest.mark.parametrize('stage,pos,attempt', [
    (1, (1, 0), 1), (1, (2, 1), 2), (2, (1, 0), 1), (3, (4, 4), 1),
])
@pytest.mark.parametrize('case', ['fallen', 'low', 'portrait', 'black', 'no-hp', 'no-number', 'no-dots', 'dim'])
def test_ten_tails_needs_both_empty_hp_and_dim_portrait_to_stop_ordinary_attacks(stage, pos, attempt, case):
    device = Device()
    battle = Battle(device.raid())
    battle.stage, battle.pos, battle.attempt = stage, pos, attempt
    battle.way = 'fight'
    f = returning_frame(stage, pos, case)
    battle.step(f, stage, pos, None)
    assert not device.moves
    assert bool(device.taps) == (case != 'fallen')
    assert battle.attacked_boss == (stage == 3 and case != 'fallen')
    if case == 'fallen':
        battle.step(combat(stage, pos), stage, pos, None)
        assert device.taps and not device.moves


@pytest.mark.parametrize('stage,pos', [(1, (1, 0)), (1, (0, 1)), (2, (1, 0)), (3, (4, 4))])
def test_ten_tails_returning_does_not_consume_the_first_move(stage, pos):
    device = Device()
    battle = Battle(device.raid())
    f = returning_frame(stage, pos)
    battle.step(f, stage, pos, None)
    battle.step(f, stage, pos, None)
    assert not device.moves and not device.taps and not battle.attacked_boss
    assert battle.attempt == 0
    battle.step(combat(stage, pos), stage, pos, None)
    assert len(device.moves) == 1 and not device.taps


@pytest.mark.parametrize('case', [
    'edge', 'wide', 'low', 'one_pixel', 'shifted', 'too_far', 'isolated', 'broken', 'red', 'blue',
    'portrait', 'black', 'no-hp', 'no-number', 'no-dots', 'dim',
])
def test_empty_hp_only_ignores_a_pale_stroke_continuing_past_the_right_edge(case):
    pos = (1, 0)
    device = Device()
    battle = Battle(device.raid())
    battle.stage, battle.pos, battle.way, battle.attempt = 2, pos, 'fight', 1
    image = returning_frame(2, pos, case).bgr
    image[45, 227:229] = (96, 96, 123)
    image[46:48, 226:229] = (120, 120, 139)
    if case == 'wide':
        image[46:48, 224:229] = 240
    elif case == 'one_pixel':
        image[44, 112] = (21, 73, 226)
    elif case == 'shifted':
        image[44, 110] = (21, 73, 226)
    elif case == 'too_far':
        image[46, 223:229] = 210
    elif case == 'isolated':
        image[47, 224] = 210
    elif case == 'broken':
        image[46, 228] = 20
    elif case == 'red':
        image[46, 226] = (21, 73, 226)
    elif case == 'blue':
        image[47, 227] = (177, 73, 29)
    battle.step(Frame(image), 2, pos, None)
    assert not device.moves
    assert bool(device.taps) == (case not in ('edge', 'wide'))


def test_ten_tails_dead_frame_drops_prior_arrow_without_claiming_a_boss_attack():
    device = Device()
    battle = Battle(device.raid())
    battle.stage, battle.pos, battle.way, battle.attempt = 3, (4, 4), 'fight', 1
    battle.cover_aim = (10, (687, 493), (695, 488))
    battle.pursuit.follow(boss_arrow('left'), 9)
    device.time = 10
    battle.step(fallen_arrow('left', 'fallen'), 3, (4, 4), None)
    assert not device.taps and not device.moves and not battle.attacked_boss and battle.cover_aim is None
    device.time = 11
    battle.step(boss_arrow('left'), 3, (4, 4), None)
    assert not device.moves and device.taps and battle.attacked_boss


@pytest.mark.parametrize('side', ['left', 'right'])
@pytest.mark.parametrize('case', ['fallen', 'low', 'portrait', 'black', 'no-hp', 'no-number', 'no-dots', 'dim'])
def test_ten_tails_does_not_chase_an_arrow_while_returning_after_death(side, case):
    device = Device()
    battle = Battle(device.raid())
    for t, mark in enumerate((None, None, side)):
        device.time = t * 1.05
        battle.step(boss_arrow(mark), 3, (4, 4), None)
    f = fallen_arrow(side, case)
    device.time += 1.05
    before = len(device.taps)
    battle.step(f, 3, (4, 4), None)
    assert len(device.taps) == before
    if case == 'fallen':
        assert device.moves == [(328, 826, 612, 797, 1270)]
    else:
        assert device.moves[-1] == (328, 826, 52 if side == 'left' else 603, 849, 920)


@pytest.mark.parametrize('side, x', [('left', 52), ('right', 603)])
@pytest.mark.parametrize('gaps', [1, 2])
def test_ten_tails_final_checks_reappearing_arrow_without_moving_on_a_missing_frame(side, x, gaps):
    device = Device()
    battle = Battle(device.raid())
    for t, direction in enumerate([None, None, side] + [None] * gaps + [side]):
        device.time = t * 1.05
        battle.step(boss_arrow(direction), 3, (4, 4), None)
        if t < 3 + gaps:
            assert len(device.moves) <= 1
    assert device.moves == [(328, 826, 612, 797, 1270), (328, 826, x, 849, 920)]
    for _ in range(2):
        device.time += .8
        battle.step(boss_arrow(side), 3, (4, 4), None)
    assert len(device.moves) == 2


@pytest.mark.parametrize('side', ['left', 'right'])
@pytest.mark.parametrize('case', [
    'too-many', 'expired', 'repeat', 'reverse', 'both', 'opposite', 'dim-other', 'health', 'hidden',
    'flash', 'drift', 'player', 'ordinary', 'other-room', 'wrong-time',
])
def test_ten_tails_never_extends_a_conflicting_or_stale_arrow(side, case):
    from naruto_team_raid.pursuit import Pursuit

    tracker = Pursuit(confirm_blink=case != 'ordinary')
    other = 'left' if side == 'right' else 'right'
    assert tracker.follow(boss_arrow(side), 10) is None
    middle = boss_arrow(other if case in ('opposite', 'both', 'dim-other') else None,
                        green=122 if case == 'health' else 115)
    if case == 'both':
        middle = with_arrow(middle, side)
    if case == 'dim-other':
        middle.bgr[355:466] = middle.bgr[355:466] * .38
    if case == 'hidden':
        middle.bgr[749:757] = 0
    if case == 'flash':
        middle.impact_flash = True
    assert tracker.follow(middle, 11) is None
    if case == 'too-many':
        assert tracker.follow(middle, 11.5) is None
        assert tracker.follow(middle, 12) is None
    if case == 'other-room':
        # 进房时重建追击状态，在这里走实际的换房分支。
        battle = Battle(Device().raid())
        battle.pursuit = tracker
        battle.step(boss_arrow(), 3, (4, 4), None)
        tracker = battle.pursuit
    end = boss_arrow(other if case == 'reverse' else side)
    if case == 'drift':
        end.bgr[355:466] = np.roll(end.bgr[355:466], 8, axis=1)
    if case == 'player':
        cv2.ellipse(end.bgr, (350 if side == 'left' else 1090, 590), (84, 28),
                    0, 0, 360, (254, 217, 22), 10)
    now = {'expired': 13.5, 'repeat': 11, 'wrong-time': 9}.get(case, 12.2)
    assert tracker.follow(end, now) is None


@pytest.mark.parametrize('side,reverse_x', [('left', 603), ('right', 52)])
@pytest.mark.parametrize('options', [{}, {'confirm_blink': True}, {'confirm_dim': True, 'confirm_blink': True}])
@pytest.mark.parametrize('conflict_first', [False, True])
def test_bright_arrow_opposite_a_dim_one_cannot_start_or_confirm_a_chase(side, reverse_x, options,
                                                                       conflict_first):
    from naruto_team_raid.pursuit import Pursuit

    tracker = Pursuit(**options)
    other = 'right' if side == 'left' else 'left'
    both = with_arrow(boss_arrow(side), other, color=(4, 46, 95))
    clear = boss_arrow(side)
    first, second = (both, clear) if conflict_first else (clear, both)
    assert tracker.follow_boss(first, 10) is None
    assert tracker.follow_boss(second, 11) is None
    # 冲突帧不应占用四秒移动间隔，换边后连续看到两帧就能追击。
    assert tracker.follow_boss(boss_arrow(other), 12) is None
    assert tracker.follow_boss(boss_arrow(other), 13) == (reverse_x, 849, 920)


@pytest.mark.parametrize('side,other,reverse_x', [('left', 'right', 603), ('right', 'left', 52)])
def test_final_room_reverses_after_conflicting_arrows_without_losing_the_next_chase(side, other, reverse_x):
    # 只压暗箭头。整条画面压暗会遮住战斗界面，让循环直接跳过冲突帧。
    both = with_arrow(boss_arrow(side), other, color=(4, 46, 95))
    device = Device(boss_arrow(), boss_arrow(), boss_arrow(side), both, boss_arrow(other), boss_arrow(other),
                    picture('victory', 'clear_time', 'back'))
    assert Battle(device.raid()).run().victory
    assert device.moves == [(328, 826, 612, 797, 1270), (328, 826, reverse_x, 849, 920)]
    assert device.skills > 0


def test_ambiguous_arrows_and_expired_direction_do_not_trigger_chase():
    from naruto_team_raid.pursuit import Pursuit

    tracker = Pursuit()
    left = with_arrow(picture(), 'left')
    both = with_arrow(with_arrow(picture(), 'right'), 'left')
    assert tracker.follow(left, 1) is None
    assert tracker.follow(both, 2) is None
    assert tracker.follow(left, 3) is None
    assert tracker.follow(left, 7) is None
    assert tracker.follow(with_arrow(picture(), 'right'), 8) is None
    assert tracker.follow(picture(), 9) is None


@pytest.mark.parametrize('side, dx', [('left', 52), ('right', 603)])
def test_bright_arrow_on_orange_ground_is_tracked_while_waiting(side, dx):
    from naruto_team_raid.pursuit import Pursuit, enemy_side

    ground = picture()
    ground.bgr[352:477, :] = (23, 77, 136)
    assert enemy_side(Frame(ground.bgr.copy())) is None
    arrow = with_arrow(ground, side)
    chase = Pursuit()
    assert chase.observe(arrow, 1) is False
    assert chase.follow(arrow, 1) is None
    assert chase.follow(arrow, 1.5) == (dx, 849, 920)
    assert chase.follow(arrow, 4.9) is None
    assert chase.follow(arrow, 5.6) == (dx, 849, 920)
    assert chase.follow(arrow, 10) is None
    assert chase.follow(picture(), 10.7) is None


def test_visible_arrow_prevents_searching_in_the_opposite_direction():
    from naruto_team_raid.shinobi_war.battle import KinkakuBattle
    from naruto_team_raid.tailed_beasts.battle import HostBattle, StatueBattle

    arrow = with_arrow(picture(), 'right')
    arrow.feet = (1200, 626)
    for battle in (KinkakuBattle(), HostBattle(), StatueBattle()):
        for t in (4, 5):
            assert battle.step(picture(), t, (438, 0)) is None
        assert battle.step(arrow, 10.1, (438, 0)) is None
        assert battle.step(arrow, 11.2, (438, 0)) == (603, 849, 920)
        assert battle.step(arrow, 14.8, (438, 0)) is None
        assert battle.step(arrow, 15.5, (438, 0)) == (603, 849, 920)


def with_text_input(frame):
    # 系统输入条盖住底边，但小地图、摇杆和技能键仍然可见。
    image = frame.bgr.copy()
    image[744:] = 255
    image[770:782, 1386:1391] = 0
    image[770:782, 1403:1408] = 0
    return type(frame)(image)


def with_reconnect_prompt(frame, missing=None):
    image = frame.bgr.copy()
    image[317:493, 414:1026] = 255
    for name in ('reconnect_title', 'reconnect_question'):
        if name != missing:
            x, y = ORIGINS[name]
            label = markers()[name]
            h, w = label.shape
            image[y:y+h, x:x+w] = label[:, :, None] * 255
    for name, x in [('login', 891), ('continue', 963)]:
        if name != missing:
            image[455:468, x:x+26] = (135, 154, 22)
    if missing == 'panel':
        image[410:440, 435:1005] = 0
    return type(frame)(image)


@pytest.mark.parametrize('missing', ['reconnect_title', 'reconnect_question', 'login', 'continue', 'panel'])
def test_reconnect_requires_both_text_lines_and_two_buttons(missing):
    assert not with_reconnect_prompt(picture(), missing).reconnect_prompt
    assert not Frame(np.full((810, 1440, 3), 255, np.uint8)).reconnect_prompt


@pytest.mark.parametrize('underlying', ['battle', 'victory', 'skip'])
def test_network_prompt_suspends_six_player_battle_without_extending_timeout(underlying, caplog):
    under = {'battle': combat(2, (1, 0)), 'victory': picture('victory', 'clear_time', 'back'),
             'skip': picture('skip')}[underlying]
    popup = with_reconnect_prompt(under)
    assert popup.reconnect_prompt and popup.page == 'notice'
    device = Device(*([popup] * 100))
    with pytest.raises(VisualError, match='网络重连提示后未恢复战斗.*未确认通关'):
        Battle(device.raid()).run()
    assert caplog.text.count('检测到游戏网络重连提示') == 1
    assert 90 <= device.time < 92 and not device.connected
    assert not device.moves and not device.taps and not device.skills


@pytest.mark.parametrize('names', [('server_timeout',), ('timeout_exit',), ('server_timeout', 'confirm')])
def test_server_timeout_needs_both_body_and_exit_label(names):
    assert not picture(*names).server_timeout


@pytest.mark.parametrize('under', [('victory', 'clear_time', 'back'), ('skip',), ('revive', 'map', 'first')])
def test_server_timeout_blocks_six_player_actions_and_preserves_deadline(under, caplog):
    popup = picture(*under, 'server_timeout', 'timeout_exit')
    assert popup.page == 'notice' and not popup.reconnect_prompt
    device = Device(*([popup] * 100))
    with pytest.raises(VisualError, match='服务器响应超时提示后未恢复战斗.*未确认通关'):
        Battle(device.raid()).run()
    assert caplog.text.count('检测到游戏服务器响应超时提示') == 1
    assert 90 <= device.time < 92 and not device.connected
    assert not device.moves and not device.taps and not device.skills


ROOM_LOAD_POPUP = ('room_load_title', 'room_load_failed', 'room_load_exit')


@pytest.mark.parametrize('missing', ROOM_LOAD_POPUP)
def test_room_load_failure_requires_full_message_and_single_exit(missing):
    assert not picture(*(name for name in ROOM_LOAD_POPUP if name != missing)).room_load_failed
    assert not picture('server_timeout', 'timeout_exit').room_load_failed


@pytest.mark.parametrize('conflict', ['map', 'confirm', 'cancel', 'attack'])
def test_room_load_failure_ignores_combat_and_confirmation_buttons(conflict):
    f = picture(*ROOM_LOAD_POPUP, conflict) if conflict != 'attack' else picture(*ROOM_LOAD_POPUP)
    if conflict == 'attack':
        f.attack_button = True
    assert not f.room_load_failed


def test_failed_room_load_exits_once_until_map_returns():
    room = combat(3, (4, 4))
    popup = picture(*ROOM_LOAD_POPUP)
    finish = picture('victory', 'clear_time', 'back')
    device = Device(room, popup, popup, popup, picture(), popup, popup, room, popup, popup, finish)
    assert Battle(device.raid()).run() is finish
    assert device.taps == [(953, 675), (953, 675)]
    assert len(device.moves) == 1 and not device.skills


def test_failed_room_load_needs_a_live_stage_and_two_consecutive_frames():
    popup = picture(*ROOM_LOAD_POPUP)
    finish = picture('victory', 'clear_time', 'back')
    device = Device(popup, popup, combat(3, (4, 4)), popup, picture(), popup, finish)
    assert Battle(device.raid()).run() is finish
    assert not device.taps and not device.moves and not device.skills


def test_stuck_room_load_error_does_not_reset_battle_timeout():
    popup = picture(*ROOM_LOAD_POPUP)
    device = Device(combat(3, (4, 4)), *([popup] * 150))
    with pytest.raises(VisualError, match='长时间没有可操作'):
        Battle(device.raid()).run()
    assert device.taps == [(953, 675)] and not device.moves and not device.skills
    assert 90 <= device.time < 92


def test_server_timeout_replaces_network_notice_and_clears_on_recovery(caplog):
    old = with_reconnect_prompt(picture())
    popup = picture('server_timeout', 'timeout_exit')
    device = Device(old, *([popup] * 100))
    with pytest.raises(VisualError, match='服务器响应超时提示后未恢复战斗'):
        Battle(device.raid()).run()
    assert caplog.text.count('检测到游戏服务器响应超时提示') == 1
    assert caplog.text.count('检测到游戏网络重连提示') == 1
    assert not device.moves and not device.taps and not device.skills
    device = Device(popup, combat(3, (4, 4)), *([picture()] * 170))
    with pytest.raises(VisualError, match='长时间没有可操作'):
        Battle(device.raid()).run()


def test_network_prompt_can_clear_without_retrying_or_mislabeling_a_later_failure(caplog):
    battle = combat(3, (4, 4))
    popup = with_reconnect_prompt(battle)
    finish = picture('victory', 'clear_time', 'back')
    device = Device(popup, popup, battle, battle, battle, popup, finish)
    assert Battle(device.raid()).run() is finish
    assert caplog.text.count('检测到游戏网络重连提示') == 2
    assert len(device.moves) == 1 and device.skills and not device.taps
    device = Device(popup, battle, *([picture()] * 170))
    with pytest.raises(VisualError, match='长时间没有可操作'):
        Battle(device.raid()).run()
    assert not device.moves and not device.taps and not device.skills


def test_network_prompt_preserves_daily_deadline():
    device = Device(*([with_reconnect_prompt(picture())] * 10))
    with pytest.raises(DailyDeadlineExceeded), execution_scope(2.5, clock=lambda: device.time, sleep=device.sleep):
        Battle(device.raid()).run()
    assert device.time == 2.5 and not device.connected
    assert not device.taps and not device.skills and not device.moves


def test_text_input_blocks_movement_and_skills_until_a_fresh_frame():
    fight = combat(3, (4, 4))
    typing = with_text_input(fight)
    assert typing.stage == 3 and typing.attack_button
    finish = picture('victory', 'clear_time', 'back')
    device = Device(typing, typing, typing, finish)
    assert Battle(device.raid()).run() is finish
    assert not device.moves and not device.skills and not device.taps
    device = Device(typing, fight, fight, fight, finish)
    assert Battle(device.raid()).run() is finish
    assert len(device.moves) == 1 and device.skills


def test_battle_flash_and_dark_text_alone_do_not_block_input():
    image = combat(3, (4, 4)).bgr
    image[744:] = 255
    assert Frame(image).page is None
    image[744:, :1200] = 0
    image[770:782, 1386:1391] = 0
    image[770:782, 1403:1408] = 0
    assert Frame(image).page is None


def test_unknown_and_warning_frames_suspend_skill_input():
    fight = combat(3, (4, 4))
    warning = combat(3, (4, 4), 'warning')
    device = Device(fight, fight, warning, picture(), fight, picture('victory', 'clear_time', 'back'))
    Battle(device.raid()).run()
    assert not device.skills and not device.taps and not device.connected
    assert len(device.moves) == 1


def test_standalone_task_does_not_mutate_config_or_change_legacy_order():
    settings = load_settings(ROOT / 'config.example.json')
    assert not any(a['type'] == 'handle_ten_tails' for a in build_all(settings))
    standalone = build_task(settings, 'ten_tails')
    standalone[0]['practice'] = True
    assert 'practice' not in build_task(settings, 'ten_tails')[0]
    assert not any(a['type'] == 'handle_ten_tails' for a in build_task(settings, 'login'))
    settings.tasks.pop('ten_tails')
    with pytest.raises(TaskError, match='tasks.ten_tails'):
        build_task(settings, 'ten_tails')


@pytest.mark.parametrize('setting', [None, 5, True, 33.5, 601])
def test_invalid_raid_limit_cannot_enable_execution(tmp_path, setting):
    config = json.loads((ROOT / 'config.example.json').read_text(encoding='utf-8'))
    config['tasks']['ten_tails'][0]['match_wait_seconds'] = setting
    path = tmp_path / 'settings.json'
    path.write_text(json.dumps(config), encoding='utf-8')
    with pytest.raises(ConfigError, match='match_wait_seconds'):
        load_settings(path)


@pytest.mark.parametrize('filename', ['daily_home.png', 'main_page_activity_evening.png'])
def test_home_scenes_enter_rewards_without_panning(filename):
    def frame(name):
        raw = np.frombuffer((ROOT / 'tests' / 'fixtures' / name).read_bytes(), np.uint8)
        return Frame(cv2.resize(cv2.imdecode(raw, cv2.IMREAD_COLOR), (1440, 810), interpolation=cv2.INTER_AREA))

    home = frame(filename)
    assert home.page == 'home'
    assert frame('main_page_reward_dot.png').page is None
    assert frame('secret_entry_challenge.png').page == 'hall'
    device = Device(menu('one'))
    assert device.raid().select(home).page == 'ten'
    assert device.taps == [(1845, 537), (1132, 657)]
    assert not device.moves


def profile_home(seed=74):
    frame = picture('home_fixed', 'rewards')
    name = np.random.default_rng(seed).integers(0, 2, size=(19, 104), dtype=np.uint8)
    frame.bgr[16:35, 226:330] = name[..., None] * 240
    return frame


@pytest.mark.parametrize('slow', [True, False])
def test_six_player_retry_rereads_a_sliding_name_before_opening_rewards(slow):
    home = profile_home()
    early = profile_home()
    early.bgr[11:40, 222:402] = np.roll(early.bgr[11:40, 222:402], -8, axis=0)
    stable = profile_home()
    first = RaidMember.from_home(home)
    cropped = RaidMember.from_home(early)
    assert cropped and not first.matches_profile(cropped)
    missing = picture('home_fixed', 'rewards')
    device = Device(*([missing] if slow else []), stable, menu('one'))
    raid = device.raid()
    raid.member = first
    assert raid.select(early).page == 'ten'
    assert first.matches_profile(raid.member)
    assert device.taps == [(1845, 537), (1132, 657)] and not device.moves


def test_six_player_retry_never_uses_a_different_profile_for_the_next_team():
    other = profile_home(seed=61)
    device = Device(*[other] * 12)
    raid = device.raid()
    raid.member = RaidMember.from_home(profile_home())
    with pytest.raises(VisualError, match='核实本号昵称'):
        raid.select(other)
    assert not device.taps and not device.moves


@pytest.mark.parametrize('col, target_x', [(0, 30), (2, 636)])
def test_first_camp_waits_for_hand_room_controls_to_disappear(col, target_x):
    pos = (1, 1)
    device = Device()
    battle = Battle(device.raid())
    left = 1016 + col * 65
    # 小地图先切到营地，画面仍在手房。连续两帧也不能提前走向另一扇门。
    for _ in range(2):
        image = combat(1, pos).bgr
        image[206:242, left:left + 51] = (100, 110, 120)
        battle.step(Frame(image), 1, pos, None)
    assert not device.moves and not device.taps

    camp = combat(1, pos, 'members', 'guide', fist=False).bgr
    camp[206:242, left:left + 51] = (100, 110, 120)
    battle.step(Frame(camp), 1, pos, None)
    assert device.moves == [(328, 826, target_x, 824, 2450)]


def test_flickering_arrow_does_not_repeat_initial_movement():
    device = Device()
    battle = Battle(device.raid())
    camp = combat(1, (1, 1), 'guide', 'members', fist=False)
    visible = camp.bgr.copy()
    visible[350:374, 760:781] = (0, 255, 0)
    arrow = Frame(visible)
    for frame in (camp, arrow, camp, arrow):
        battle.step(frame, 1, (1, 1), None)
    assert len(device.moves) == 2
    assert device.moves[0] != device.moves[1]
    empty_hand = combat(1, (2, 1), 'members', fist=False)
    assert direction(empty_hand, 1, (2, 1)) == 'left'


@pytest.mark.parametrize('arrived', [False, True])
def test_team_win_without_local_boss_skills_keeps_settlement_and_reports_position(arrived, caplog):
    hall = combat(3, (3, 4), 'guide', fist=False)
    boss = combat(3, (4, 4))
    device = Device(hall, boss if arrived else hall, picture('victory', 'clear_time', 'back'))
    assert Battle(device.raid()).run().victory
    assert not device.skills and not device.taps and not device.connected
    assert ('已到最终首领房，未记录到出招' if arrived else '未确认进入最终首领房') in caplog.text
    assert ('第 5 行第 5 列' if arrived else '第 5 行第 4 列') in caplog.text


def test_last_row_rereads_the_right_arrow_after_stepping_away_from_upper_gate():
    pos = (2, 4)
    f = combat(3, pos, 'guide', fist=False)
    f.feet = (625, 561)
    near = combat(3, pos, 'guide', fist=False)
    near.bgr[562:585, 1255:1277] = (30, 240, 30)
    near.feet = (1115, 680)
    next_room = combat(3, (3, 4), 'guide', fist=False)
    device = Device(combat(3, (1, 4)), f, f, near, next_room, picture('victory', 'clear_time', 'back'))
    assert Battle(device.raid()).run().victory
    assert device.moves == [(328, 826, *steer(690, 129)),
                            (328, 826, *steer(near.doors(3)['right'][0] - 1115 - 28, -31))]


@pytest.mark.parametrize('origin,dx', [((3, 4), 612), ((4, 3), 44)])
def test_boss_entry_moves_away_from_the_door_then_attacks(origin, dx, caplog):
    boss = combat(3, (4, 4))
    device = Device(combat(3, origin), boss, boss, boss, picture('victory', 'clear_time', 'back'))
    assert Battle(device.raid()).run().victory
    assert device.moves == [(328, 826, dx, 797, 1270)]
    assert device.skills > 0
    assert '队伍已胜利，本号' not in caplog.text


@pytest.mark.parametrize('pos', [(4, 3), (3, 3)])
def test_fire_warning_keeps_boss_room_state_when_map_moves_first(pos):
    device = Device()
    battle = Battle(device.raid())
    boss = (4, 4)
    warning = combat(3, boss, 'warning')
    battle.step(warning, 3, boss, None)
    battle.step(warning, 3, boss, None)
    battle.attempt = 1
    deadline = battle.cover_until
    assert deadline > 0
    for _ in range(3):
        battle.step(combat(3, pos, 'warning'), 3, pos, None)
    assert battle.pos == boss and battle.attempt == 1 and battle.cover_until == deadline
    battle.step(combat(3, boss), 3, boss, None)
    assert not device.moves and not device.taps and not battle.attacked_boss
    device.time = deadline + .5
    battle.step(combat(3, boss), 3, boss, None)
    assert not device.moves and len(device.taps) == 4 and battle.attacked_boss


@pytest.mark.parametrize('label,fist', [((), True), (('warning',), False)])
def test_real_room_change_after_fire_can_resume_navigation(label, fist):
    device = Device()
    battle = Battle(device.raid())
    battle.stage, battle.pos = 3, (4, 4)
    battle.cover_until = 15
    pos = (4, 3)
    room = combat(3, pos, *label, fist=fist)
    battle.step(room, 3, pos, None)
    assert battle.pos == pos and not battle.cover_until
    battle.step(room, 3, pos, None)
    assert len(device.moves) == 1 and not device.taps


def test_continuous_warning_does_not_start_another_long_pause():
    device = Device()
    battle = Battle(device.raid())
    battle.stage, battle.pos = 3, (4, 4)
    battle.attempt = 1
    warning = combat(3, (4, 4), 'warning')
    # 实机在第 15 秒至 18 秒之间可能只有一次截图。
    for second in [*range(16), 18]:
        device.time = second
        battle.fight(warning, None)
    assert not device.taps
    device.time = 21
    battle.fight(combat(3, (4, 4)), None)
    assert len(device.taps) == 4
    device.time = 60
    battle.fight(warning, None)
    device.time = 65
    battle.fight(combat(3, (4, 4)), None)
    assert len(device.taps) == 4


def test_stage_banner_with_hidden_numeral_is_ambiguous():
    f = combat(2, (1, 0))
    f.bgr[84:112, 638:660] = 0
    assert Frame(f.bgr).stage is None


@pytest.mark.parametrize('col,door,right', [(0, False, True), (0, True, False),
                                           (2, False, False), (2, True, True)])
def test_hand_damage_stalled_moves_once_away_from_edge_or_gate(col, door, right):
    device = Device()
    battle = Battle(device.raid())
    battle.attack = lambda tap: None
    pos = col, 1
    image = combat(1, pos).bgr
    image[749:757, 269:810] = (17, 115, 255)
    if door:
        x = 1370 if col == 0 else 80
        image[534:620, x-32:x+32] = (255, 173, 40)
    for t in range(13):
        device.time = t
        battle.step(Frame(image), 1, pos, None)
    assert device.moves[2:] == [(328, 826, 602 if right else 54, 680, 570)]


def test_hand_damage_or_unknown_health_never_triggers_a_correction():
    device = Device()
    battle = Battle(device.raid())
    battle.attack = lambda tap: None
    for t in range(25):
        device.time = t
        frame = combat(1, (0, 1))
        if t < 14:
            frame.bgr[749:757, 269:810] = (17, 115 + t * 3, 255)
        battle.step(frame, 1, (0, 1), None)
    assert device.moves == [(328, 826, 328, 550, 1050), (328, 826, 48, 709, 480)]


@pytest.mark.parametrize('col', [0, 2])
def test_no_hand_bar_and_repeated_clipped_player_ring_move_inward_once(col):
    device = Device()
    battle = Battle(device.raid())
    battle.attack = lambda tap: None
    pos = col, 1
    image = combat(1, pos).bgr
    cv2.ellipse(image, (0 if col == 0 else 1439, 672), (44, 15), 0, 0, 360, (247, 228, 54), 5)
    for t in range(9):
        device.time = t
        battle.step(Frame(image), 1, pos, None)
        if t < 4:
            assert len(device.moves) <= 2
    assert device.moves[2:] == [(328, 826, 607 if col == 0 else 49, 682, 1120)]


def test_no_hand_bar_requires_two_fresh_matching_rings_and_no_gate():
    device = Device()
    battle = Battle(device.raid())
    battle.attack = lambda tap: None
    pos = 2, 1
    for t, y in enumerate([0, 0, 670, 570, 0, 670, 670, 670, 670]):
        device.time = t
        image = combat(1, pos).bgr
        cv2.ellipse(image, (1439, y), (44, 15), 0, 0, 360, (247, 228, 54), 5)
        if t in (5, 6):
            image[749:757, 269:810] = (17, 115, 255)
        if t >= 7:
            image[503:617, :88] = (217, 130, 14)
        battle.step(Frame(image), 1, pos, None)
    assert device.moves == [(328, 826, 328, 550, 1050), (328, 826, 600, 709, 480)]


@pytest.mark.parametrize('col', [0, 2])
def test_hand_rechecks_defeat_before_second_step(col):
    device = Device()
    battle = Battle(device.raid())
    pos = col, 1
    for dead in (False, False, True):
        battle.step(combat(1, pos, dead=dead), 1, pos, None)
    assert device.moves[0] == (328, 826, 328, 550, 1050)
    assert len(device.moves) == 2 and (device.moves[-1][2] > 328) == (col == 0)
    assert not device.taps


def fighting_hand(col):
    device = Device()
    battle = Battle(device.raid())
    battle.attack = lambda _: device.taps.append('attack')
    for _ in range(4):
        battle.step(combat(1, (col, 1)), 1, (col, 1), None)
    assert len(device.moves) == 2 and device.taps == ['attack']
    return device, battle


@pytest.mark.parametrize('col', [0, 2])
def test_single_opposite_hand_highlight_does_not_restart_entry_moves(col):
    device, battle = fighting_hand(col)
    start, other = (col, 1), (2 - col, 1)
    health = battle.first_health
    for cell in (other, start, other, start):
        battle.step(combat(1, cell), 1, cell, None)
        assert battle.pos == start and battle.attempt == 2
        assert battle.first_health is health
    assert len(device.moves) == 2 and device.taps == ['attack'] * 3


@pytest.mark.parametrize('col', [0, 2])
def test_opposite_hand_can_be_confirmed_on_the_next_fresh_frame(col):
    device, battle = fighting_hand(col)
    start, other = (col, 1), (2 - col, 1)
    battle.step(combat(1, other), 1, other, None)
    assert battle.pos == start and len(device.moves) == 2
    device.sleep(4)
    battle.step(combat(1, other), 1, other, None)
    assert battle.pos == start
    battle.step(combat(1, other), 1, other, None)
    assert battle.pos == other and battle.previous == start and len(device.moves) == 2
    battle.step(combat(1, other), 1, other, None)
    assert device.moves[-1] == (328, 826, 328, 550, 1050) and len(device.moves) == 3


@pytest.mark.parametrize('stage,pos', [(1, (1, 1)), (1, (1, 0)), (2, (2, 1)), (3, (4, 4))])
def test_opposite_hand_recheck_never_hides_camp_front_or_stage_change(stage, pos):
    device, battle = fighting_hand(0)
    battle.step(combat(1, (2, 1)), 1, (2, 1), None)
    battle.step(combat(stage, pos), stage, pos, None)
    assert (battle.stage, battle.pos) == (stage, pos)
    assert battle.previous == ((0, 1) if stage == 1 else None)
    assert len(device.moves) == 2


def test_opposite_hand_entry_after_camp_is_not_delayed():
    device, battle = fighting_hand(0)
    for pos in ((1, 1), (2, 1), (2, 1)):
        battle.step(combat(1, pos), 1, pos, None)
    assert battle.pos == (2, 1) and battle.previous == (1, 1)
    assert device.moves[-1] == (328, 826, 328, 550, 1050) and len(device.moves) == 3


def hand_position(col, x, *, glow=True, halo=True, door=False, y=674):
    image = combat(1, (col, 1)).bgr
    if halo:
        cv2.ellipse(image, (x, y), (64, 21), 0, 0, 360, (166, 119, 47), -1)
    if glow:
        cv2.ellipse(image, (x, y), (48, 15), 0, 10, 170, (248, 224, 73), 5)
    if door:
        dx = 1380 if col == 0 else 80
        image[520:620, dx-32:dx+32] = (255, 173, 40)
    return image


def hand_burst(col, *, health=100, digits='83296', case=None):
    aligned = 420 if col == 2 else 1020
    image = hand_position(col, aligned, y=580, glow=case == 'ring', halo=case == 'ring', door=case == 'gate')
    if health is not None:
        image[749:757, 269:810] = (17, health, 255)
    side = 15 if (col == 2) != (case == 'opposite') else 1205
    for left in ((15, 1205) if case == 'both' else (side,)):
        if case == 'fire':
            image[180:351, left:left+200] = (25, 205, 254)
        else:
            if case == 'pale':
                image[156:440, left-5:left+221] = 150
            cv2.putText(image, digits, (left, 282), cv2.FONT_HERSHEY_SIMPLEX, 2,
                        (25, 205, 254), 5, cv2.LINE_AA)
    f = Frame(image)
    if case == 'defeated':
        f.defeated = lambda: True
    if case == 'flash':
        f.impact_flash = True
    return f


@pytest.mark.parametrize('col,dx', [(0, 602), (2, 54)])
def test_hand_hidden_behind_buttons_turns_on_two_changing_bursts(col, dx):
    device = Device()
    battle = Battle(device.raid())
    battle.stage, battle.pos, battle.way, battle.attempt = 1, (col, 1), 'fight', 2
    battle.step(hand_burst(col), 1, (col, 1), None)
    assert device.taps and not device.moves
    device.time = 1.38
    battle.step(hand_burst(col, health=176, digits='8329'), 1, (col, 1), None)
    assert device.moves == [(328, 826, dx, 780, 510)]
    for now, digits in [(2, '83296'), (3.4, '8329')]:
        assert battle.first_move(hand_burst(col, health=int(now*40), digits=digits), now) is None


@pytest.mark.parametrize('case', ['same_hits', 'same_hp', 'late', 'missing_hp', 'both', 'opposite',
                                  'gate', 'ring', 'flash', 'defeated', 'fire', 'pale'])
def test_hand_rejects_stale_or_ambiguous_hit_positions(case):
    battle = Battle(Device().raid())
    battle.pos, battle.attempt = (2, 1), 2
    assert battle.first_move(hand_burst(2), 1) is None
    health = None if case == 'missing_hp' else 100 if case == 'same_hp' else 168
    f = hand_burst(2, health=health, digits='83296' if case == 'same_hits' else '8329', case=case)
    assert battle.first_move(f, 4 if case == 'late' else 2) is None
    if case == 'same_hits':
        # 第二帧数字没变不能回身，第三帧数字和血条都变化后可以重新判断。
        assert battle.first_move(hand_burst(2, health=180, digits='8329'), 3) == (54, 780, 510)
    elif case not in ('same_hp', 'late'):
        assert battle.first_move(hand_burst(2, health=180, digits='83296'), 3) is None


@pytest.mark.parametrize('gap', ['controls', 'map'])
def test_hand_forgets_digits_when_map_or_controls_interrupt_combat(gap):
    device = Device()
    battle = Battle(device.raid())
    battle.stage, battle.pos, battle.way, battle.attempt = 1, (2, 1), 'fight', 2
    battle.step(hand_burst(2), 1, (2, 1), None)
    pos = (0, 1) if gap == 'map' else (2, 1)
    battle.step(combat(1, pos, fist=gap == 'map'), 1, pos, None)
    battle.step(hand_burst(2, health=176, digits='8329'), 1, (2, 1), None)
    assert not device.moves


@pytest.mark.parametrize('col,x', [(0, 400), (2, 724), (2, 1045), (2, 1439), (0, 0)])
def test_hand_turns_back_after_dashing_past_target_despite_team_damage(col, x):
    device = Device()
    battle = Battle(device.raid())
    pos = col, 1
    for t in range(5):
        device.time = t
        image = hand_position(col, x)
        image[749:757, 269:810] = (17, 115 + t * 6, 255)
        battle.step(Frame(image), 1, pos, None)
    assert device.moves[:2] == [(328, 826, 328, 550, 1050),
                                (328, 826, 48 if col == 0 else 600, 709, 480)]
    assert len(device.moves) == 3
    _, _, dx, dy, ms = device.moves[-1]
    assert (dx > 328) == (col == 0)
    assert dy < 826 and 200 <= ms <= 1150
    assert device.taps


@pytest.mark.parametrize('col,x', [(0, 1020), (2, 410), (2, 200)])
def test_hand_lifts_after_knockback_and_stops_when_aligned(col, x):
    battle = Battle(Device().raid())
    battle.pos, battle.attempt = (col, 1), 2
    assert battle.first_move(Frame(hand_position(col, x)), 5) == (328, 550, 670)
    assert battle.first_move(Frame(hand_position(col, x)), 6) is None
    assert battle.first_move(Frame(hand_position(col, x, y=536)), 10) is None


def test_hand_retries_interrupted_turn_between_skill_buttons_on_a_fresh_frame():
    battle = Battle(Device().raid())
    battle.pos, battle.attempt = (2, 1), 2
    assert battle.first_move(Frame(hand_position(2, 936, y=580)), 1)[0] < 328
    assert battle.first_move(Frame(hand_position(2, 1170, y=580)), 2) is None
    image = hand_position(2, 1170, y=580)
    image[545:617, 1090:1190] = 0
    assert battle.first_move(Frame(image), 4)[0] < 328


@pytest.mark.parametrize('col,x', [(0, 390), (2, 970)])
def test_hand_at_camp_gate_only_moves_straight_up_when_low(col, x):
    battle = Battle(Device().raid())
    battle.pos, battle.attempt = (col, 1), 2
    assert battle.first_move(Frame(hand_position(col, x, door=True, y=580)), 3) is None
    assert battle.first_move(Frame(hand_position(col, x, door=True)), 4) == (328, 550, 670)


@pytest.mark.parametrize('case', ['teammate', 'flash', 'ice', 'beam', 'fog', 'skill', 'ambiguous'])
def test_hand_never_turns_on_unconfirmed_or_ambiguous_player(case):
    image = hand_position(2, 725, glow=case != 'teammate', halo=case != 'flash')
    if case == 'skill':
        image = hand_position(2, 1290, y=488)
    if case == 'ambiguous':
        image[630:710, 954:1100] = image[630:710, 652:798]
    if case == 'ice':
        image[616:668, 655:792] = (253, 245, 222)
    if case == 'beam':
        image[654:696, 661:789] = (166, 119, 47)
        image[668:678, 693:757] = (248, 224, 73)
    if case == 'fog':
        image[654:696, 661:789] = (166, 119, 47)
        cv2.ellipse(image, (725, 674), (48, 15), 0, 10, 170, (226, 216, 179), 5)
    battle = Battle(Device().raid())
    battle.pos, battle.attempt = (2, 1), 2
    assert battle.first_move(Frame(image), 5) is None


def front_side_ring(x, *, hsv, glint=False):
    image = hand_position(2, x, glow=False, y=573)
    color = cv2.cvtColor(np.uint8([[hsv]]), cv2.COLOR_HSV2BGR)[0, 0].tolist()
    cv2.ellipse(image, (x, 573), (48, 15), 0, 10, 170, color, 5)
    if glint:
        cv2.ellipse(image, (x, 573), (48, 15), 0, 80, 92, (248, 224, 73), 5)
    return Frame(image)


@pytest.mark.parametrize('x', [66, 146, 1290, 1374])
@pytest.mark.parametrize('hsv', [(99, 216, 209), (98, 180, 226), (95, 90, 245)])
def test_front_wall_rejects_bright_teammates_and_white_effects_even_when_arc_matches(x, hsv):
    f = front_side_ring(x, hsv=hsv, glint=True)
    # 普通的弧形、外圈及亮度条件都成立，横向回场还要再看青色占比。
    assert navigation._player_arc(f, x, 584, False)
    assert navigation.first_alignment(f, 1, False) is None


@pytest.mark.parametrize('x', [66, 146, 1290, 1374])
def test_front_rechecks_true_player_without_entering_cooldown_on_a_teammate(x):
    battle = Battle(Device().raid())
    battle.pos, battle.attempt = (1, 0), 1
    false_ring = front_side_ring(1440-x, hsv=(99, 218, 216), glint=True)
    real_ring = front_side_ring(x, hsv=(93, 151, 229))
    assert battle.first_move(false_ring, 10) is None
    dx, dy, ms = battle.first_move(real_ring, 11)
    assert (dx > 328) == (x < 720) and dy < 826 and 500 < ms < 1500
    assert battle.first_move(real_ring, 12) is None


@pytest.mark.parametrize('x', [0, 183, 1225, 1439])
def test_ten_tails_front_gets_off_wall_after_knockback_while_team_is_hitting(x):
    device = Device()
    battle = Battle(device.raid())
    pos = 1, 0
    for t in range(4):
        device.time = t
        image = combat(1, pos).bgr
        image[695:773] = hand_position(2, x, y=741)[695:773]
        image[749:757, 269:810] = (17, 115 + t * 6, 255)
        battle.step(Frame(image), 1, pos, None)
    assert len(device.moves) == 2 and device.taps
    _, _, dx, dy, ms = device.moves[-1]
    assert (dx > 328) == (x < 720)
    assert dy < 826 and ms <= 1500


@pytest.mark.parametrize('x,y,expected', [(774, 710, (328, 550, 720)), (710, 575, None),
                                          (970, 589, None)])
def test_ten_tails_front_keeps_its_direction_in_the_middle(x, y, expected):
    battle = Battle(Device().raid())
    battle.pos, battle.attempt = (1, 0), 1
    assert battle.first_move(Frame(hand_position(2, x, y=y)), 5) == expected


def test_ten_tails_front_with_hidden_player_only_lifts_once_on_stalled_hp():
    device = Device()
    battle = Battle(device.raid())
    pos = 1, 0
    for t in range(23):
        device.time = t
        frame = combat(1, pos)
        frame.bgr[749:757, 269:810] = (17, 115, 255)
        battle.step(frame, 1, pos, None)
    assert device.moves[1:] == [(328, 826, 328, 550, 850)]
    battle.step(combat(1, pos, dead=True), 1, pos, None)
    assert len(device.moves) == 2


def front_edge_view(*, left=True, bright=True, y=590, halo=9, gate=True, arrow=True, both=False,
                    warning=False, flash=False, fist=True, center=False, damage=113):
    f = combat(1, (1, 0), fist=fist)
    image = f.bgr
    image[749:757, 269:810] = (15, damage, 251)
    if gate:
        image[648:716, 687:753] = (228, 156, 57)
    if arrow:
        cv2.fillConvexPoly(image, np.array([[711, 587], [729, 587], [720, 609]]), (28, 229, 119))
    for x in (0, 1439) if both else (0 if left else 1439,):
        cv2.ellipse(image, (x, y), (58, 19), 0, 0, 360, (165, 103, 50), halo)
        if bright:
            cv2.ellipse(image, (x, y), (58, 19), 0, -40 if not x else 191,
                        -12 if not x else 220, (243, 209, 37), 5)
    if warning:
        cv2.ellipse(image, (720, 568), (49, 14), 0, 0, 360, (44, 57, 102), 4)
    if flash:
        image[535:611, 318:1110] = (254, 249, 245)
    if center:
        cv2.ellipse(image, (685, 566), (84, 28), 0, 0, 360, (254, 217, 22), 10)
    return Frame(image)


def stalled_front():
    battle = Battle(Device().raid())
    battle.pos, battle.attempt = (1, 0), 2
    for t in (20, 22, 24, 26):
        assert battle.first_move(front_edge_view(), t) is None
    return battle


@pytest.mark.parametrize('left', [True, False])
@pytest.mark.parametrize('bright_first', [True, False])
def test_front_wall_after_the_single_lift_needs_two_readings_and_returns_inward(left, bright_first):
    battle = stalled_front()
    first = front_edge_view(left=left, bright=bright_first)
    last = front_edge_view(left=left, bright=not bright_first, halo=7)
    assert battle.first_move(first, 28) is None
    x, y, duration = battle.first_move(last, 29.2)
    assert (x > 328) == left and 660 < y < 826 and 800 <= duration <= 1250
    assert battle.front_edge is None and battle.first_health.value is None
    assert battle.first_move(first, 30) is None
    assert battle.first_move(last, 31) is None


@pytest.mark.parametrize('case', [
    'gate', 'arrow', 'both', 'flat', 'shift', 'time', 'same-time', 'backwards', 'other-side',
    'dark', 'strike', 'warning', 'fresh', 'center', 'not-fighting', 'impact', 'missing', 'interrupted',
])
@pytest.mark.parametrize('left', [True, False])
def test_front_wall_ignores_teammates_red_circles_and_stale_evidence(case, left):
    battle = stalled_front()
    first = front_edge_view(left=left, bright=case != 'dark')
    assert battle.first_move(first, 28) is None
    last = front_edge_view(left=not left if case == 'other-side' else left, gate=case != 'gate',
                           arrow=case != 'arrow', bright=False, halo=7, both=case == 'both',
                           y=619 if case == 'shift' else 590, warning=case == 'warning',
                           flash=case == 'strike', damage=129 if case == 'fresh' else 113,
                           fist=case != 'not-fighting', center=case == 'center')
    if case == 'flat':
        last = first
    if case == 'impact':
        last.impact_flash = True
    if case == 'missing':
        last.bgr[749:757, 269:810] = 0
    if case == 'interrupted':
        assert battle.first_move(combat(1, (1, 0)), 28.4) is None
    now = {'time': 30.9, 'same-time': 28, 'backwards': 27.9}.get(case, 29.1)
    assert battle.first_move(last, now) is None


def test_front_wall_cannot_move_through_lightning_or_extend_a_hidden_ring():
    for delay in (2.1, 3.3):
        battle = stalled_front()
        assert battle.first_move(front_edge_view(), 28) is None
        assert battle.first_move(front_edge_view(halo=7, flash=True, bright=False), 29.2) is None
        move = battle.first_move(front_edge_view(halo=7, bright=False), 28 + delay)
        assert bool(move) == (delay < 2.8)


def test_front_wall_must_recheck_after_changing_rooms():
    battle = stalled_front()
    assert battle.first_move(front_edge_view(), 28) is None
    assert battle.front_edge
    battle.stage = 1
    battle.step(combat(1, (1, 1)), 1, (1, 1), None)
    assert battle.front_edge is None


def test_red_skill_effect_is_not_a_defeated_hand():
    f = combat(1, (0, 1))
    f.bgr[690:720, 830:855] = (0, 0, 255)
    assert direction(Frame(f.bgr), 1, (0, 1)) == 'fight'


@pytest.mark.parametrize('col,way', [(0, 'right'), (2, 'left')])
@pytest.mark.parametrize('case', ['clear', 'partial-camp', 'no-camp', 'left-alive', 'right-alive', 'black'])
def test_hand_just_killed_by_teammates_with_fist_still_visible(col, way, case):
    pos = (col, 1)
    image = combat(1, pos).bgr
    for x, alive in [(1028, 'left-alive'), (1158, 'right-alive')]:
        image[219:235, x:x + 22] = (1, 2, 2) if case == 'black' else (32, 39, 28)
        if case == alive:
            image[219:235, x:x + 22] = (114, 128, 141)
    if case != 'no-camp':
        image[219:235, 1093:1115] = (52, 85, 146)
        if case == 'partial-camp':
            image[219:235, 1093:1110] = (185, 160, 60)
    frame = Frame(image)
    assert frame.attack_button and not frame.defeated() and frame.tile(1) == pos
    assert direction(frame, 1, pos) == (way if case in ('clear', 'partial-camp') else 'fight')


def test_second_stage_ignores_single_frame_going_back_to_first():
    device = Device(combat(2, (1, 0)), combat(1, (1, 0)), combat(2, (1, 0)),
                    picture('victory', 'clear_time', 'back'))
    Battle(device.raid()).run()
    assert device.moves == [(328, 826, 600, 744, 1500)]


def failure(*extra):
    # 共用的「失败」横幅叠在仍带小地图的战斗画面上。
    image = combat(3, (4, 4), *extra).bgr
    marker = cv2.imdecode(np.frombuffer((ROOT / 'assets/secret_poison_failure.png').read_bytes(), np.uint8), 1)
    marker = cv2.resize(marker, None, fx=1.2, fy=1.2)
    h, w = marker.shape[:2]
    image[235:235 + h, 507:507 + w] = marker
    return Frame(image)


def locked_camp(*, missing=None, fist=False):
    labels = ('third', 'revive', 'map', 'guide', 'revives_exhausted', 'room_entry_denied')
    camp = combat(3, (3, 3), 'guide', 'revives_exhausted', 'room_entry_denied', fist=fist)
    image = camp.bgr
    if missing:
        assert missing in labels
        x, y = ORIGINS[missing]
        h, w = markers()[missing].shape
        image[y:y+h, x:x+w] = 0
    return Frame(image)


@pytest.mark.parametrize('missing', ['revives_exhausted', 'room_entry_denied', 'guide', 'map', 'revive'])
def test_ten_tails_requires_complete_room_denial_and_room_context(missing):
    assert not Battle(Device().raid()).room_entry_denied(locked_camp(missing=missing))


def test_ten_tails_zero_lives_alone_does_not_prevent_chasing_or_travel():
    alive = combat(3, (4, 4))
    moving = combat(3, (3, 3), 'guide', fist=False)
    for f in (alive, moving):
        cv2.putText(f.bgr, '0', (796, 137), cv2.FONT_HERSHEY_SIMPLEX, .6, (40, 235, 44), 2)
    device = Device(alive, alive, alive, moving, moving, picture('victory', 'clear_time', 'back'))
    assert Battle(device.raid()).run().victory
    assert device.skills and len(device.moves) == 2
    fight = combat(3, (4, 4), 'revives_exhausted', 'room_entry_denied')
    assert fight.attack_button and not Battle(device.raid()).room_entry_denied(fight)


@pytest.mark.parametrize('hidden', [False, True])
@pytest.mark.parametrize('result', ['won', 'failed', 'hall'])
def test_room_denial_persists_across_fading_message_skip_button_and_network_prompt(hidden, result, caplog):
    blocked = locked_camp(missing='third' if hidden else None)
    waiting = combat(3, (3, 3), 'members', fist=False)
    frames = [blocked, waiting, with_reconnect_prompt(waiting), picture('skip'), blocked] + [waiting] * 4
    end = {'won': picture('victory', 'clear_time', 'back'), 'failed': failure(), 'hall': hall()}[result]
    device = Device(*frames, *([end] * 8))
    raid = device.raid()

    def read():
        f = device.frame()
        if f is waiting:
            device.sleep(28)
        return f

    raid.frame = read
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        assert Battle(raid).run() is end
    assert device.time > 90
    assert caplog.text.count('停止寻门等待结算') == 1
    assert not device.moves and not device.skills and not device.taps and not device.connected


def test_ten_tails_room_denial_has_a_fixed_limit_and_cannot_reset_stage_timer():
    first = combat(3, (3, 3), 'guide', fist=False)
    blocked = locked_camp()
    device = Device(first, *([blocked] * 40))
    battle = Battle(device.raid())
    original = battle.raid.frame

    def read():
        f = original()
        if f is blocked:
            # 第一次禁入在阶段开始约四百秒后。让假时钟跨到原来的十分钟边界。
            device.time = max(399, device.time + (19 if device.time < 599 else 29))
        return f

    battle.raid.frame = read
    with pytest.raises(VisualError, match='复活次数已用完，等待结算超时'):
        battle.run()
    assert 687 < device.time < 693
    assert not device.moves and not device.skills and not device.taps and not device.connected


def test_ten_tails_room_denial_respects_global_deadline():
    device = Device(*([locked_camp()] * 16))
    with pytest.raises(DailyDeadlineExceeded), execution_scope(2.5, clock=lambda: device.time, sleep=device.sleep):
        Battle(device.raid()).run()
    assert not device.moves and not device.skills and not device.taps and not device.connected


def timeout_dialog(*extra):
    image = picture(*extra).bgr
    button = markers()['confirm']
    h, w = button.shape
    image[484:484 + h, 672:672 + w] = button[:, :, None] * 255
    return Frame(image)


def test_faint_expired_banner_needs_both_labels_and_no_personal_tally():
    labels = ('raid_defeat', 'raid_expired')
    for brightness in (255, 128, 70):
        lost = Frame((picture(*labels).bgr > 0).astype(np.uint8) * brightness)
        assert lost.failure and lost.expired and not lost.timeout_confirm
    for extra in ('confirm', 'clear_time', 'squad_damage'):
        assert not picture(*labels, extra).failure
    for missing in labels:
        assert not picture(missing).failure
    assert not timeout_dialog('raid_timeout').expired


def test_raid_timeout_requires_exact_message_and_center_button():
    assert not timeout_dialog().failure
    assert not timeout_dialog('completed').failure
    assert not picture('raid_timeout').failure
    assert not dialog('raid_timeout').failure
    assert not failure('squad_damage').failure


def test_exit_on_second_battle_propagates_game_exit_without_retrying_inputs(monkeypatch):
    from naruto_team_raid import RaidGameExited
    lost = timeout_dialog('raid_timeout')
    entry = (menu('one'), dialog('no_reward'), lobby(), member('full', 'six'),
             picture('skip'), combat(3, (4, 4)))
    device = Device(*entry, member(), dialog('exit_team'), hall(), home_screen(),
                    home_screen(), *entry)
    results = iter((lost, None))

    def play(self):
        result = next(results)
        if result is None:
            raise RaidGameExited('游戏进程已退出')
        return result

    monkeypatch.setattr(Battle, 'run', play)
    with pytest.raises(RaidGameExited, match='游戏进程已退出'):
        device.raid().run(360, practice=True, max_retries=2)
    assert device.taps.count((1289, 885)) == 2


def test_raid_timeout_recovers_from_original_room_and_rematches():
    lost = timeout_dialog('raid_timeout')
    final = picture('victory', 'clear_time', 'back')
    entry = (menu('one'), dialog('no_reward'), lobby(), member('full', 'six'),
             picture('skip'), combat(3, (4, 4)))
    device = Device(
        *entry, lost, lost, member(), dialog('exit_team'), hall(), home_screen(),
        home_screen(), *entry, final, final, hall(), home_screen(),
    )
    assert device.raid().run(360, practice=True, max_retries=1) == 'cleared'
    assert device.taps.count((961, 679)) == 1
    assert device.taps.count((1768, 992)) == 1
    assert device.taps.count((1289, 885)) == 2
    assert (1440, 533) not in device.taps


@pytest.mark.parametrize('losses', [1, 2, 5])
def test_wipe_rematches_and_resumes_paid_raid_without_another_ticket(losses):
    lost = failure()
    assert lost.failure
    final = picture('victory', 'clear_time', 'back')
    retry = (
        member('full', 'six'), picture('skip'), combat(3, (4, 4)), lost, lost,
        hall(), home_screen(), home_screen(),
        menu('active', 'one'), picture('mission', 'ten'), lobby(),
    )
    device = Device(
        menu('two'), dialog('question', 'cost'), lobby(), lobby(), *(retry * losses),
        member('full', 'six'), picture('skip'), combat(1, (0, 1)), final, final,
        hall(), home_screen(), home_screen(), menu('active', 'one'), picture('mission', 'ten', 'claim'),
        picture('claim_dialog', 'collect'), picture('completed'), hall(), home_screen(),
    )
    assert device.raid().run(360, practice=False) == 'cleared'
    assert device.taps.count((1845, 537)) == device.taps.count((1132, 657)) == losses + 1
    assert device.taps.count((1289, 885)) == losses + 1
    assert device.taps.count((780, 680)) == 2  # 消耗一次，奖励确认一次
    assert device.taps.count((1440, 533)) == losses
    assert not device.connected


@pytest.mark.parametrize('retries', [0, 1, 2])
def test_match_timeout_reenters_past_legacy_count_and_can_still_win(retries):
    attempt = [menu('one'), dialog('no_reward'), lobby(), member(), dialog('exit_team'), hall(), home_screen()]
    final = picture('victory', 'clear_time', 'back')
    device = Device(*attempt, *([home_screen(), *attempt] * 3), home_screen(),
                    menu(), dialog('no_reward'), lobby(), picture('skip'), combat(1, (0, 1)),
                    final, final, hall(), home_screen())
    assert device.raid().run(1, practice=True, max_retries=retries) == 'cleared'
    assert device.taps.count((1845, 537)) == device.taps.count((1132, 657)) == 4
    assert device.taps.count((1289, 885)) == 5
    assert device.taps.count((1768, 992)) == 4
    assert device.taps[-1] == (1857, 51)


def test_match_timeout_then_success_in_new_room():
    final = picture('victory', 'clear_time', 'back')
    device = Device(
        menu('one'), dialog('no_reward'), lobby(), member(), dialog('exit_team'), lobby(),
        menu('one'), hall(), home_screen(),
        home_screen(), menu('one'), dialog('no_reward'), lobby(),
        picture('skip'), combat(1, (0, 1)), final, final, hall(), home_screen(),
    )
    assert device.raid().run(1, practice=True) == 'cleared'
    assert device.taps.count((1289, 885)) == 2
    assert device.taps.count((1768, 992)) == 1


def test_single_raid_action_reports_retry_and_five_steps_to_web(monkeypatch, caplog):
    from naruto_daily.login_service.log_events import ProtocolLogHandler
    from naruto_daily.runner import ActionRunner

    final = picture('victory', 'clear_time', 'back')
    device = Device(
        menu('one'), dialog('no_reward'), lobby(),
        *[member()] * 4, dialog('exit_team'), hall(), home_screen(),
        home_screen(), menu('one'), dialog('no_reward'), lobby(),
        member('full', 'six'), picture('skip'), combat(1, (0, 1)), combat(1, (1, 1)),
        combat(2, (1, 3)), combat(3, (4, 4)), final, final, hall(), home_screen(),
    )
    monkeypatch.setattr(Raid, 'frame', lambda self: device.frame())
    runner = ActionRunner(device, sleep=device.sleep)
    with caplog.at_level(logging.INFO, logger='naruto_daily'), execution_scope(
        3000, clock=lambda: device.time, sleep=device.sleep,
    ):
        result = runner.run([{'type': 'handle_ten_tails', 'match_wait_seconds': 3, 'practice': True}])
    assert result.action_count == 1
    events = []
    handler = ProtocolLogHandler(events.append)
    for record in caplog.records:
        handler.handle(record)
    progress = [e for e in events if 'actionIndex' in e]
    assert {e['actionTotal'] for e in progress} == {5}
    retry = next(i for i, e in enumerate(progress) if '从奖励卡重新进入，任务剩余' in e['message'])
    assert any(e['actionIndex'] == 1 and '正在匹配' in e['message'] for e in progress[:retry])
    assert progress[retry]['actionIndex'] == 0
    assert [e['actionIndex'] for e in progress if e['actionIndex'] >= 2] == [2, 3, 4, 5]
    assert '已确认通关' in progress[-1]['message']


@pytest.mark.parametrize('active', [False, True])
def test_retry_will_not_start_another_paid_challenge(active):
    next_entry = [menu('active'), dialog('question', 'cost'), menu('one')] if active else [menu('one')]
    device = Device(menu('two'), dialog('question', 'cost'), lobby(), lobby(), member(),
                    dialog('exit_team'), hall(), home_screen(),
                    home_screen(), *next_entry, hall(), home_screen(),
                    home_screen(), menu('active'), final_reward(), picture('completed'), hall(), home_screen())
    assert device.raid().run(1, practice=False) == 'claimed'
    assert device.taps.count((780, 680)) == 2  # 首次开启和退队
    assert device.taps.count((1845, 537)) == 2
    assert device.taps.count((1289, 885)) == 1
    assert ((1133, 680) in device.taps) is active


def test_new_match_can_start_inside_the_old_battle_reserve():
    device = Device(menu('one'), dialog('no_reward'), lobby(), member(),
                    dialog('exit_team'), hall(), home_screen(), home_screen(),
                    menu('one'), dialog('no_reward'), lobby(), picture('raid_new_version'))
    with execution_scope(1085, clock=lambda: device.time, sleep=device.sleep):
        with pytest.raises(VisualError, match='重启更新'):
            device.raid().run(1, practice=True)
    assert device.taps.count((1289, 885)) == 2
    assert device.taps.count((1845, 537)) == 1


def test_single_failure_frame_cannot_end_battle_or_double_claim():
    final = picture('victory', 'clear_time', 'back')
    device = Device(combat(3, (4, 4)), failure(), final)
    assert Battle(device.raid()).run().victory
    assert not device.taps and not device.moves and not device.connected


def test_lobby_after_battle_is_debounced_and_skill_channel_closed():
    device = Device(combat(3, (4, 4)), *[picture()] * 4, lobby(), lobby())
    result = Battle(device.raid()).run()
    assert result.page == 'teams' and not device.connected
    assert not device.moves and not device.taps


def test_failed_load_can_return_to_lobby_before_first_battle_frame():
    device = Device(*[picture()] * 4, lobby(), lobby())
    assert Battle(device.raid()).run().page == 'teams'
    assert not device.connected and not device.moves and not device.taps


@pytest.mark.parametrize('where', ['ready', 'loading', 'leaving', 'confirming'])
def test_team_disappears_then_fresh_team_clears_once(where):
    old = member(code=1)
    release = timeout_dialog('room_expired')
    home = home_screen()
    final = picture('victory', 'clear_time', 'back')
    if where == 'loading':
        removed = (old, picture('skip'), *[picture()] * 4, release, release, release, hall(), home,
                   home, menu(), dialog('no_reward'), lobby())
    elif where == 'ready':
        removed = (old, picture('prepare', 'ready'), release, release, lobby())
    else:
        leaving = (dialog('exit_team'),) if where == 'confirming' else ()
        removed = (member('ad_watch', code=1), *leaving, release, release, lobby())
    if where != 'loading':
        removed += (hall(), home, home, menu(), dialog('no_reward'), lobby())
    device = Device(menu(), dialog('no_reward'), lobby(), *removed,
                    member(code=2), picture('skip'), combat(3, (4, 4)), final, final, hall(), home)
    raid = device.raid()
    assert raid.run(180, practice=True, max_retries=1) == 'cleared'
    assert old.room_code in raid.avoided
    assert device.taps.count((1289, 885)) == 2
    assert device.taps.count((1845, 537)) == 1
    assert device.taps.count((960, 679)) == device.taps.count((173, 1021)) == 1
    assert not device.connected


def test_disband_confirmation_during_ready_never_taps_confirm():
    device = Device(lobby(), member(), picture('prepare', 'ready'), dialog('disband'))
    with pytest.raises(VisualError, match='解散'):
        device.raid().match(180)
    assert device.taps == [(1289, 885), (947, 900)]


def test_version_prompt_during_loading_blocks_skip_and_rematch():
    device = Device(picture('raid_new_version', 'skip'))
    with pytest.raises(VisualError, match='重启更新'):
        Battle(device.raid()).run()
    assert not device.taps and not device.connected


def moving_hall(x, y):
    sign = markers()['hall']
    h, w = sign.shape
    image = picture(cross=(1393, 38)).bgr
    x0, y0 = x - w // 2, y - h // 2
    image[y0:y0 + h, x0:x0 + w] = sign[..., None] * 255
    return Frame(image)


@pytest.mark.parametrize('entrance', [
    hall(), moving_hall(1054, 282), picture('hall_left', cross=(1393, 38)),
    picture('hall_detail', 'hall_gear', cross=(1393, 38)),
])
def test_return_from_any_hall_position_to_enter_via_rewards(entrance):
    device = Device(home_screen(), home_screen(), menu('one'))
    assert device.raid().select(entrance).page == 'ten'
    assert device.taps == [(1857, 51), (1845, 537), (1132, 657)]
    assert not device.moves


def test_night_home_needs_both_currency_and_rewards():
    image = picture('home_fixed', 'rewards').bgr
    x, y = ORIGINS['home_fixed']
    h, w = markers()['home_fixed'].shape
    core = image[y+9:y+48, x+8:x+43].copy()
    image[y:y+h, x:x+w] = 0
    assert Frame(image).page is None
    image[y+9:y+48, x+8:x+43] = core
    night = Frame(image)
    assert not night.has('home_fixed')
    assert night.page == 'home'
    image[390:470, 1320:] = 0
    assert Frame(image).page is None
    assert Frame(image // 4).page is None


def timed_result(*, nonzero=None, missing=None):
    frame = picture('victory', 'clear_time', 'back')
    yellow = (0, 211, 245)
    for index, x in enumerate((759, 778, 806, 825, 853, 872)):
        if index == missing:
            continue
        cv2.ellipse(frame.bgr, (x, 152), (6, 10), 0, 0, 360, yellow, 3)
        if index == nonzero:
            cv2.line(frame.bgr, (x - 5, 152), (x + 5, 152), yellow, 3)
    for x in (791, 838):
        for y in (151, 161):
            cv2.circle(frame.bgr, (x, y), 2, yellow, -1)
    return frame


@pytest.mark.parametrize('practice', [True, False])
def test_server_timeout_with_zero_clear_time_never_confirms_or_collects(practice):
    zero = timed_result()
    device = Device(*([zero] * 15))
    with pytest.raises(VisualError, match='通关时间为零'):
        device.raid().finish(practice=practice)
    assert not device.taps and not device.moves
    assert 8 <= device.time < 10


@pytest.mark.parametrize('position', range(6))
def test_zero_result_must_refresh_before_success_even_when_the_title_is_visible(position):
    result = timed_result(nonzero=position)
    incomplete = timed_result(missing=position)
    assert incomplete.zero_clear_time is None
    assert result.zero_clear_time is False
    device = Device(timed_result(), incomplete, result, hall(), home_screen())
    assert device.raid().finish(practice=True) == 'cleared'
    assert device.taps == [(173, 1021), (1857, 51)]


def test_zero_time_cannot_be_cleared_by_hidden_digits():
    incomplete = timed_result(missing=3)
    device = Device(timed_result(), *([incomplete] * 14))
    with pytest.raises(VisualError, match='通关时间为零'):
        device.raid().finish(practice=True)
    assert not device.taps


def test_wait_for_the_fading_announcement_to_reveal_the_final_title():
    covered = picture('clear_time', 'back')
    title = picture('victory', 'clear_time', 'back')
    device = Device(covered, covered, title, hall(), home_screen())
    assert device.raid().finish(practice=True) == 'cleared'
    assert device.taps == [(173, 1021), (1857, 51)]


@pytest.mark.parametrize('stays', [True, False])
def test_incomplete_result_never_taps_back_or_reopens_a_match(stays):
    hidden = picture('clear_time', 'back')
    device = Device(*([hidden] * 13 if stays else [hidden, dialog('question')]))
    with pytest.raises(VisualError, match='再次确认'):
        device.raid().finish(practice=True)
    assert not device.taps and not device.moves
    assert device.time < (10 if stays else 4)


def test_overlay_on_home_after_victory_is_not_another_raid_failure(caplog):
    covered = Frame(home_screen().bgr // 4)
    assert covered.page == 'covered_home'
    device = Device(picture('victory', 'clear_time', 'back'), hall(), covered)
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        assert device.raid().finish(practice=True) == 'cleared'
    assert '保留弹窗' in caplog.text
    assert device.taps == [(173, 1021), (1857, 51)]


def test_seasonal_overlay_needs_both_dim_home_icons_and_keeps_the_popup():
    for icons in [('home_fixed',), ('rewards',)]:
        assert Frame(picture(*icons).bgr // 4).page is None
    covered = Frame(picture('home_fixed', 'rewards').bgr // 4)
    assert covered.page == 'covered_home' and not covered.home_bar
    device = Device(menu('two'), dialog('question', 'cost'), menu('two'), hall(), covered)
    assert device.raid().run(180, practice=True) == 'skipped'
    assert device.taps == [(1693, 900), (1133, 680), (167, 1021), (1857, 51)]
    assert not device.moves


def test_after_victory_waits_for_both_dim_home_icons_before_preserving_popup():
    partial = Frame(picture('rewards').bgr // 4)
    covered = Frame(home_screen().bgr // 4)
    device = Device(picture('victory', 'clear_time', 'back'), hall(), partial, covered)
    assert device.raid().finish(practice=True) == 'cleared'
    assert device.taps == [(173, 1021), (1857, 51)]


def test_dim_home_is_not_an_actionable_entry_and_dark_screen_is_not_home():
    covered = Frame(home_screen().bgr // 4)
    assert picture().page is None
    assert Frame(hall().bgr // 4).page is None
    device = Device(*[covered] * 30)
    with pytest.raises(VisualError, match='停止点击'):
        device.raid().run(360, practice=True)
    assert not device.taps and not device.moves


@pytest.mark.parametrize('setting', [None, True, -1, .5, '2'])
def test_invalid_retry_count_rejected(tmp_path, setting):
    payload = json.loads((ROOT / 'config.example.json').read_text(encoding='utf8'))
    payload['tasks']['ten_tails'][0]['max_retries'] = setting
    path = tmp_path / 'settings.json'
    path.write_text(json.dumps(payload), encoding='utf8')
    with pytest.raises(ConfigError, match='max_retries'):
        load_settings(path)


def promoted_host(code=1):
    image = host().bgr
    image[23:42, 152 + code:249:3] = 255
    return Frame(image)


def host_prompt(room, text='disband'):
    image = room.bgr // 4
    image[312:541, 510:925] = dialog(text).bgr[312:541, 510:925]
    return Frame(image)


def test_promoted_after_defeat_disbands_original_room_and_retries():
    entry = (menu('one'), dialog('no_reward'), lobby(), member('six', code=1), picture('skip'), combat(3, (4, 4)))
    promoted = promoted_host()
    confirm = host_prompt(promoted)
    final = picture('victory', 'clear_time', 'back')
    device = Device(*entry, picture('raid_defeat', 'raid_expired'), *[picture()] * 3,
                    promoted, promoted, promoted, confirm, confirm, hall(), home_screen(),
                    home_screen(), *entry[:3], member('six', code=2), *entry[4:],
                    final, final, hall(), home_screen())
    assert device.raid().run(240, practice=True, max_retries=1) == 'cleared'
    assert device.taps.count((1289, 885)) == 2
    assert device.taps.count((1832, 51)) == 1
    assert device.taps.count((780, 680)) == 3  # 两次无奖励和一次解散
    assert (1768, 992) not in device.taps


def failed_raid(device):
    raid = device.raid()
    raid.last_room = member(code=1).room_code
    raid.fought = True
    return raid


@pytest.mark.parametrize('changed', ['room', 'role', 'exit', 'cost', 'blank', 'stale', 'second'])
def test_disband_requires_two_matching_confirmations_over_original_host(changed):
    room = promoted_host()
    prompt = host_prompt(room)
    other = {'room': host_prompt(promoted_host(2)), 'role': host_prompt(member(code=1)),
             'exit': host_prompt(room, 'exit_team'), 'cost': dialog('question', 'cost'),
             'blank': dialog('disband'), 'stale': picture('prepare', 'ready'),
             'second': host_prompt(promoted_host(2))}[changed]
    device = Device(room, prompt if changed == 'second' else other, other)
    with pytest.raises(VisualError):
        failed_raid(device).recover(room)
    assert device.taps == [(1832, 51)]


def test_no_disband_if_leader_changed_before_opening_menu():
    device = Device(member(code=1), member(code=1), dialog('exit_team'), hall(), home_screen())
    failed_raid(device).recover(promoted_host())
    assert device.taps == [(1768, 992), (780, 680), (1857, 51)]


def test_no_disband_without_actual_battle_or_recorded_room():
    room = promoted_host()
    expired = timeout_dialog('room_expired')
    for fought, code in ((False, room.room_code), (True, None)):
        device = Device(room, expired, expired, hall(), home_screen())
        raid = device.raid()
        raid.fought, raid.last_room = fought, code
        raid.recover(room)
        assert device.taps == [(960, 679), (1857, 51)]


def test_failed_room_waits_for_automatic_release_without_opening_host_menu():
    released = timeout_dialog('room_expired')
    device = Device(host(), host(), released, released, hall(), home_screen())
    device.raid().recover(picture('raid_defeat', 'raid_expired'))
    assert device.taps == [(960, 679), (1857, 51)]
    assert device.time >= 24


def test_host_auto_release_can_take_longer_than_the_old_reserve():
    room = host()
    device = Device(*[room] * 120, home_screen())
    with execution_scope(1500, clock=lambda: device.time, sleep=device.sleep):
        assert device.raid().wait_room_closed(room).page == 'home'
    assert 1440 < device.time < 1500 and not device.taps


@pytest.mark.parametrize('saw_host', [True, False])
def test_short_failure_banner_and_auto_release_can_still_rematch(saw_host):
    entry = (menu('one'), dialog('no_reward'), lobby(), member('six'), picture('skip'), combat(3, (4, 4)))
    expired = timeout_dialog('room_expired')
    final = picture('victory', 'clear_time', 'back')
    # 失败字样只闪一帧。转场后可能看到团长页，也可能只剩自动解散通知。
    wait = [host(), host()] if saw_host else [expired]
    device = Device(*entry, picture('raid_defeat', 'raid_expired'), *[picture()] * 3,
                    *wait, expired, expired, hall(), home_screen(), home_screen(),
                    *entry, final, final, hall(), home_screen())
    assert device.raid().run(240, practice=True, max_retries=1) == 'cleared'
    assert device.taps.count((1289, 885)) == 2
    assert device.taps.count((960, 679)) == 1
    assert (1768, 992) not in device.taps
    assert not device.connected


@pytest.mark.parametrize('prepare_first', [True, False])
def test_system_handoff_after_failure_confirms_same_room_twice_before_leaving(prepare_first):
    origin = member(code=2).room_code
    promoted = host()
    promoted.room_code = origin
    ready = picture('prepare', 'ready')
    transition = [ready, ready] if prepare_first else [member(code=2), ready]
    device = Device(*transition, member(code=2), member(code=2), dialog('exit_team'), hall(), home_screen())
    raid = device.raid()
    raid.last_room = origin
    raid.recover(promoted)
    assert device.taps == [(1768, 992), (780, 680), (1857, 51)]


def test_new_host_can_start_preparation_before_member_room_is_seen():
    device = Device(picture('prepare', 'ready'), picture('prepare', 'ready'), hall(), home_screen())
    device.raid().recover(host())
    assert device.taps == [(1857, 51)]


def test_handoff_lost_on_return_to_host_never_taps_member_exit():
    promoted = host()
    promoted.room_code = member(code=1).room_code
    expired = timeout_dialog('room_expired')
    device = Device(member(code=1), promoted, member(code=1), expired, expired, hall(), home_screen())
    device.raid().recover(promoted)
    assert device.taps == [(960, 679), (1857, 51)]


@pytest.mark.parametrize('case', ['missing', 'unknown_host', 'different', 'changed', 'dialog', 'disband'])
def test_host_handoff_needs_verified_unchanged_room_and_no_dialog(case):
    promoted = host()
    promoted.room_code = None if case == 'unknown_host' else member(code=1).room_code
    first = member(code=2 if case == 'different' else 1)
    second = {'dialog': dialog('exit_team'), 'disband': dialog('disband'),
              'missing': member()}.get(case, member(code=2))
    device = Device(first, second)
    with pytest.raises(VisualError):
        device.raid().recover(promoted)
    assert not device.taps


def test_recovered_host_in_different_room_never_triggers_a_confirmation():
    device = Device()
    raid = device.raid()
    raid.last_room = member(code=1).room_code
    promoted = host()
    promoted.room_code = member(code=2).room_code
    with pytest.raises(VisualError, match='房间已变更'):
        raid.recover(promoted)
    assert not device.taps


@pytest.mark.parametrize('changed', [dialog('disband'), member(), dialog('exit_team'), timeout_dialog()])
def test_stale_auto_release_is_not_confirmation_for_another_dialog(changed):
    device = Device(changed)
    with pytest.raises(VisualError, match='自动解散'):
        device.raid().wait_room_closed(timeout_dialog('room_expired'))
    assert not device.taps


def test_timeout_notification_is_not_a_manual_disband_or_another_failure():
    expired = timeout_dialog('room_expired')
    assert expired.page == 'expired_room' and not expired.failure
    for f in (picture('room_expired'), timeout_dialog(), dialog('room_expired'), dialog('disband'),
              timeout_dialog('raid_timeout')):
        assert f.page != 'expired_room'


def room_notice(*extra):
    image = timeout_dialog(*extra).bgr
    image[202:240, 446:586] = (88, 65, 28)
    return Frame(image)


@pytest.mark.parametrize('message', ['您已被团长移出团队！', '你被队长踢出了队伍', '团长解散了团队',
                                     '团 队 已 解 散。', '队伍已被队长解散', '您已被请离团队'])
def test_kick_or_disband_notice_rechecked_before_matching(monkeypatch, message):
    reads = []

    def read(image):
        reads.append(image.shape)
        return message

    monkeypatch.setattr('naruto_team_raid.room_names.read_text', read)
    old = member(code=1)
    device = Device(lobby(), old, room_notice(), room_notice(), lobby(), hall(), home_screen())
    raid = device.raid()
    assert raid.match(180) is None
    assert raid.avoided == {old.room_code}
    assert device.taps == [(1289, 885), (960, 679), (167, 1021), (1857, 51)]
    assert reads == [(129, 594)] * 2


@pytest.mark.parametrize('message', ['', '是否解散团队？', '团长已解散团队？', '已将玩家移出团队',
                                     '您已被移出团队，重新加入？', '前往组队', '团队已解散，扣除一张券'])
def test_single_button_without_exact_room_loss_never_taps_through(monkeypatch, message):
    monkeypatch.setattr('naruto_team_raid.room_names.read_text', lambda image: message)
    unknown = room_notice('title', 'queue_button', 'back', 'skip')
    assert unknown.page == 'notice'
    device = Device(lobby(), member(), unknown, picture('prepare', 'ready'), picture('skip'))
    assert device.raid().match(180)
    assert device.taps == [(1289, 885), (947, 900)]
    device = Device(unknown, picture('victory', 'clear_time', 'back'))
    assert Battle(device.raid()).run().victory
    assert not device.taps and not device.skills


def test_room_notice_needs_title_and_no_other_buttons(monkeypatch):
    monkeypatch.setattr('naruto_team_raid.room_names.read_text', lambda _: pytest.fail('不应读取正文'))
    for f in (timeout_dialog(), room_notice('cancel'), room_notice('confirm'), room_notice('raid_timeout'),
              room_notice('raid_system_version'), dialog('disband')):
        assert f.page != 'expired_room'


def test_host_wait_honors_deadline_without_touching_team():
    device = Device(host(), host())
    with pytest.raises(DailyDeadlineExceeded), execution_scope(7, clock=lambda: device.time, sleep=device.sleep):
        device.raid().wait_room_closed(host())
    assert not device.taps and device.time == 7


@pytest.mark.parametrize('name', ['raid_new_version', 'raid_system_version'])
def test_version_prompt_never_triggers_a_retry_tap(name):
    device = Device(picture(name))
    with pytest.raises(VisualError, match='重启更新'):
        device.raid().wait('home')
    assert not device.taps
    device = Device(lobby(), picture(name))
    with pytest.raises(VisualError, match='重启更新'):
        device.raid().match(100)
    assert device.taps == [(1289, 885)]


@pytest.mark.parametrize('walk_out_first', [True, False])
def test_alternating_missing_teams_and_lost_fights_continue_until_win(walk_out_first, caplog):
    ready = (menu('one'), dialog('no_reward'), lobby())
    reset = (hall(), home_screen(), home_screen())
    missing = (*ready, member(), dialog('exit_team'), *reset)
    lost = timeout_dialog('raid_timeout')
    failed = (*ready, picture('skip'), combat(3, (4, 4)), lost, lost, *reset)
    final = picture('victory', 'clear_time', 'back')
    first, second = (missing, failed) if walk_out_first else (failed, missing)
    device = Device(*((first + second) * 3), *ready, picture('skip'), combat(1, (0, 1)),
                    final, final, hall(), home_screen())
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        assert device.raid().run(1, practice=True, max_retries=1) == 'cleared'
    kinds = ('组队', '战斗') if walk_out_first else ('战斗', '组队')
    notices = [r.getMessage() for r in caplog.records
               if getattr(r, 'action_index', None) == 0 and '从奖励卡重新进入' in r.getMessage()]
    assert len(notices) == 6
    assert all(note.startswith(f'十尾人柱力{kind}') for note, kind in zip(notices, kinds * 3))
    assert device.taps.count((1289, 885)) == 7
    assert device.taps.count((1845, 537)) == 6
    assert device.taps.count((1768, 992)) == 3
    assert device.taps.count((961, 679)) == 3


def scroll_scene(*, bright=True, paper=True, mirror=False, door=False):
    image = np.zeros((810, 1440, 3), np.uint8)
    ring = markers()['ring']
    h, w = ring.shape
    image[590:590+h, 305:305+w][ring != 0] = (247, 228, 54) if bright else (190, 131, 30)
    gold = markers()['scroll_gold']
    h, w = gold.shape
    # 模仿金色外壳和下沿的橙色光晕。仅靠这两者会把橙色技能误作卷轴。
    image[548:548+h, 751:751+w][gold != 0] = (0, 165, 255)
    image[605:620, 741:807] = (0, 152, 250)
    if paper:
        label = markers()['scroll_paper']
        h, w = label.shape
        image[564:564+h, 756:756+w][label != 0] = (235, 240, 238)
    if mirror:
        image[:, 724:824] = image[:, 724:824][:, ::-1].copy()
    if door:
        image[470:516, 734:816] = (217, 130, 14)
    return Frame(image)


@pytest.mark.parametrize('mirror', [False, True])
def test_cover_moves_only_to_a_visible_scroll_away_from_doors(mirror):
    f = scroll_scene(mirror=mirror)
    assert f.feet is not None and f.scrolls()
    x, _, ms = cover(f)
    assert x > 328 and 128 <= ms <= 1650
    assert cover(scroll_scene(mirror=mirror, door=True)) is None


def button_scroll_scene(*, mirror=False, paper=True, door=False, gap=35):
    image = np.zeros((810, 1440, 3), np.uint8)
    gold = markers()['scroll_gold']
    label = markers()['scroll_paper']
    h, w = gold.shape
    ph, pw = label.shape
    # 上排卷轴、脚边卷轴和技能键金边。金边轮廓最完整，但没有中间的白纸。
    for x, y in ((915, 561), (1102, 675), (1092, 675 + gap)):
        image[y-68:y-68+h, x-24:x-24+w] = gold[:, :, None] * np.array([0, 165, 255], np.uint8)
        image[y-8:y+6, x-29:x+29] = (0, 152, 250)
        if y == 561 or (paper and y == 675):
            image[y-52:y-52+ph, x-18:x-18+pw][label != 0] = (235, 240, 238)
    if door:
        image[530:572, 1070:1150] = (217, 130, 14)
    if mirror:
        image = cv2.flip(image, 1)
    ring = markers()['ring']
    h, w = ring.shape
    x = (425 if mirror else 1015) - w // 2
    y = 673 - h // 2
    image[y:y+h, x:x+w][ring != 0] = (247, 228, 54)
    return Frame(image)


@pytest.mark.parametrize('mirror', [False, True])
@pytest.mark.parametrize('gap', [30, 35, 41])
def test_button_highlight_does_not_hide_the_nearer_scroll(mirror, gap):
    f = button_scroll_scene(mirror=mirror, gap=gap)
    sign = -1 if mirror else 1
    assert sorted(f.scrolls()) == ([(338, 675), (525, 561)] if mirror else [(915, 561), (1102, 675)])
    assert cover(f) == steer(sign * 87, 2)


@pytest.mark.parametrize('mirror', [False, True])
@pytest.mark.parametrize('changes', [{'paper': False}, {'door': True}])
def test_button_edge_still_requires_paper_and_no_door(mirror, changes):
    f = button_scroll_scene(mirror=mirror, **changes)
    assert cover(f) == steer(100 if mirror else -100, -112)


def test_nearby_upper_scroll_only_allows_a_short_step_before_fire():
    image = scroll_scene().bgr
    image[:, 710:850] = np.roll(image[:, 710:850], -130, axis=0)
    assert Frame(image).scrolls() and cover(Frame(image)) is None
    image[:, :700] = np.roll(image[:, :700], (-32, 245), axis=(0, 1))
    warning = combat(3, (4, 4), 'warning')
    warning.bgr[370:760] = image[370:760]
    frame = Frame(warning.bgr)
    command = cover(frame)
    assert command and command[0] > 328 and command[1] < 826
    device = Device()
    battle = Battle(device.raid())
    battle.stage, battle.pos = 3, (4, 4)
    battle.fight(combat(3, (4, 4), 'warning'), None)
    for second in (9.2, 9.9, 11):
        device.time = second
        battle.fight(frame, None)
    assert device.moves == [(328, 826, *command)]
    assert not device.taps
    image[377:439, 732:819] = (217, 130, 14)
    assert cover(Frame(image)) is None


def fire_warning(feet, scrolls, *, partial=False, dark=False, second=False):
    """保留实战第一步和镜头跟随后的相对位置，用稀疏亮弧模拟被挡的脚圈。"""
    image = combat(3, (4, 4), 'warning').bgr
    mask = markers()['ring'].copy()
    h, w = mask.shape
    if partial:
        mask[::2] = mask[:, ::2] = mask[:, 2::3] = 0
    x, y = feet
    for cx in ([x, x + 138] if second else [x]):
        area = image[y-h//2:y+h//2, cx-w//2:cx+w//2]
        area[mask != 0] = (190, 131, 30) if dark else (247, 228, 54)
    frame = Frame(image)
    frame.scrolls = lambda: scrolls
    return frame


def covered_player(*, x=720, y=593, shift=0, height=0, radius=181, dark=False,
                   body=True, arc='full', color=(240, 245, 244), flash=False):
    image = fire_warning((x, y), [], dark=dark).bgr
    if body:
        image[y-176:y-83, x-29:x+29] = (242, 250, 249)
    cx, cy = x + shift, y - 93 + height
    start, end = {'full': (180, 360), 'missing-left': (248, 360), 'missing-right': (180, 293),
                  'missing-top': (300, 600)}[arc]
    cv2.ellipse(image, (cx, cy), (radius, radius), 0, start, end, color, 5)
    if flash:
        image[y-310:y-42, max(0, x-213):x+214] = 251
    f = Frame(image)
    f.scrolls = lambda: [(x + 190, y + 46)]
    return f


@pytest.mark.parametrize('x,y', [(414, 522), (552, 653), (1044, 602)])
def test_take_one_scroll_and_keep_own_shield_until_next_countdown(x, y):
    from naruto_team_raid.ten_tails.navigation import has_cover
    device = Device()
    b = Battle(device.raid())
    b.stage, b.pos = 3, (4, 4)
    first = fire_warning((x, y), [(x + 180, y - 10)])
    b.fight(first, None)
    assert b.cover_aim and len(device.moves) == 1
    shield = covered_player(x=x, y=y)
    assert has_cover(shield) and cover(shield) is None
    device.time = 1.8
    b.fight(shield, None)
    assert b.covered and b.cover_aim is None
    device.time = 3
    b.fight(first, None)
    assert len(device.moves) == 1 and not device.taps
    device.time = 25
    b.fight(first, None)
    assert not b.covered and len(device.moves) == 2


@pytest.mark.parametrize('changes', [
    {'shift': 45}, {'shift': -115}, {'height': 60}, {'height': -35}, {'radius': 159}, {'radius': 203},
    {'body': False}, {'arc': 'missing-left'}, {'arc': 'missing-right'}, {'arc': 'missing-top'},
    {'color': (17, 194, 251)}, {'color': (115, 120, 142)}, {'flash': True}, {'dark': True},
])
def test_teammate_shield_effect_or_partial_arc_cannot_cancel_cover(changes):
    from naruto_team_raid.ten_tails.navigation import has_cover
    view = covered_player(**changes)
    assert not has_cover(view)
    if not changes.get('dark') and not changes.get('flash'):
        assert cover(view) is not None


def faint_fire_glow(x=1032, y=578, tx=844, ty=488, *, mirror=False, case=''):
    image = combat(3, (4, 4), 'warning').bgr
    mask = markers()['glow'].copy()
    h, w = mask.shape
    if mirror:
        x, tx = 1440-x, 1440-tx
    # 只剩断续亮弧，队友的暗圈反而更完整。
    mask[::2] = mask[:, ::2] = mask[:, 2::3] = 0
    if case == 'bottom':
        mask[:h//2] = 0
    for cx in ([x, x-240] if case == 'double' else [x]):
        part = image[y-h//2:y+h//2, cx-w//2:cx+w//2]
        part[mask != 0] = (190, 131, 30) if case == 'dark' else (247, 228, 54)
    ring = markers()['ring']
    left = 242 if mirror else 1070
    image[606:660, left:left+128][ring != 0] = (190, 131, 30)
    if case == 'shield':
        cv2.circle(image, (x, y-93), 181, (244, 245, 242), 5)
    if case == 'flash':
        image[y-12:y+12, x-35:x+35] = (247, 228, 54)
    if case == 'door':
        image[ty-63:ty-21, tx-27:tx+27] = (217, 130, 14)
    f = Frame(image)
    scrolls = {'gone': [], 'two': [(tx, ty), (667, 550)]}
    f.scrolls = lambda: scrolls.get(case, [(tx, ty)])
    assert f.cover_feet() is None
    return f


@pytest.mark.parametrize('mirror', [False, True])
def test_fire_rechecks_faint_player_glow_and_upper_scroll_before_one_short_move(mirror):
    device = Device()
    battle = Battle(device.raid())
    battle.stage, battle.pos = 3, (4, 4)
    battle.fight(faint_fire_glow(1022, 573, 822, 495, mirror=mirror), None)
    assert not device.moves
    device.time = 1.5
    battle.fight(faint_fire_glow(mirror=mirror), None)
    device.time = 3
    battle.fight(faint_fire_glow(mirror=mirror), None)
    assert len(device.moves) == battle.cover_moves == 1 and not device.taps
    _, _, x, y, ms = device.moves[0]
    assert (x > 328) == mirror and y < 826 and ms < 530


@pytest.mark.parametrize('case', [
    'dark', 'bottom', 'double', 'two', 'shield', 'flash', 'door', 'gone', 'stale', 'changed',
    'far', 'new_scroll', 'other_room', 'late', 'interrupted', 'other_row', 'new_warning',
])
def test_fire_faint_glow_needs_consecutive_unambiguous_views(case):
    device = Device()
    battle = Battle(device.raid())
    battle.stage, battle.pos = 3, (4, 4)
    battle.fight(faint_fire_glow(1022, 573, 822, 495), None)
    if case == 'interrupted':
        device.time = .8
        battle.fight(faint_fire_glow(case='gone'), None)
    if case == 'other_room':
        battle.pos = (3, 3)
    if case == 'late':
        battle.cover_start = -7
    device.time = {'stale': 3.1, 'new_warning': 24}.get(case, 1.5)
    change = {'changed': dict(x=973), 'far': dict(tx=721),
              'new_scroll': dict(tx=907), 'other_row': dict(ty=556)}
    battle.fight(faint_fire_glow(case=case, **change.get(case, {})), None)
    assert not device.moves and not device.taps


def test_return_from_boss_keeps_camp_opener_until_spectator_view_ends():
    device = Device()
    battle = Battle(device.raid())
    battle.stage, battle.pos, battle.way, battle.attempt = 3, (4, 4), 'fight', 1
    camp = (3, 3)
    for _ in range(3):
        battle.step(combat(3, camp), 3, camp, None)
    assert not device.moves and not device.taps
    battle.step(combat(3, camp, 'members', fist=False), 3, camp, None)
    assert device.moves == [(328, 826, 603, 945, 2402)]


def test_already_covered_at_start_never_chases_another_scroll():
    device = Device()
    battle = Battle(device.raid())
    battle.stage, battle.pos = 3, (4, 4)
    battle.fight(covered_player(), None)
    assert battle.covered
    device.time = 4
    battle.fight(fire_warning((720, 593), [(900, 560)]), None)
    assert not device.moves and not device.taps
    battle.step(combat(3, (3, 3)), 3, (3, 3), None)
    assert not battle.covered


@pytest.mark.parametrize('sign', [1, -1])
def test_fire_checks_same_scroll_after_camera_shift_and_only_corrects_once(sign):
    device = Device()
    battle = Battle(device.raid())
    battle.stage, battle.pos = 3, (4, 4)
    x = 720
    battle.fight(combat(3, (4, 4), 'warning'), None)
    device.time = 5.6
    battle.fight(fire_warning((x, 578), [(x + sign*199, 547), (x + sign*163, 642)]), None)
    assert device.moves == [(328, 826, *steer(sign*199, -31))]
    device.time = 7
    battle.fight(fire_warning((x + sign*11, 552), [(x + sign*70, 642)], partial=True), None)
    assert len(device.moves) == 1
    after = fire_warning((x + sign*11, 552), [(x + sign*74, 549)], partial=True)
    assert after.feet is None and cover(after) is None
    for second in (8.3, 8.6, 9.1, 12):
        device.time = second
        battle.fight(after, None)
    assert device.moves[1:] == [(328, 826, *steer(sign*63, 0))]
    assert not device.skills and not device.taps


@pytest.mark.parametrize('case', [
    'no_step', 'expired', 'too_late', 'other_room', 'new_warning', 'no_scroll', 'other_row',
    'door', 'two_scrolls', 'two_rings', 'reversed', 'arrived', 'far', 'different_player',
    'teammate', 'one_arc', 'flash', 'high', 'long_step', 'vertical_step',
])
def test_fire_rejects_uncertain_or_late_partial_ring(case):
    device = Device()
    battle = Battle(device.raid())
    battle.stage, battle.pos = 3, (4, 4)
    battle.fight(combat(3, (4, 4), 'warning'), None)
    device.time = 7.7 if case == 'too_late' else 5.6
    if case != 'no_step':
        first = {'long_step': (800, 547), 'vertical_step': (595, 664),
                 'high': (595, 498)}.get(case, (595, 547))
        battle.fight(fire_warning((396, 578), [first]), None)
        assert len(device.moves) == 1
    if case == 'other_room':
        battle.step(combat(3, (3, 3)), 3, (3, 3), None)
        battle.step(combat(3, (4, 4)), 3, (4, 4), None)
        assert battle.cover_aim is None
    x, y = (540 if case == 'different_player' else 407), (498 if case == 'high' else 552)
    targets = {'no_scroll': [], 'other_row': [(470, 642)], 'two_scrolls': [(470, 549), (925, 548)],
               'reversed': [(344, 549)], 'arrived': [(425, 549)], 'far': [(545, 549)],
               'different_player': [(603, 549)], 'high': [(470, 498)]}.get(case, [(470, 549)])
    frame = fire_warning((x, y), targets, partial=True, dark=case == 'teammate', second=case == 'two_rings')
    if case == 'door':
        frame.bgr[410:463, 421:508] = (217, 130, 14)
    if case == 'one_arc':
        frame.bgr[y-28:y] = 0
    if case == 'flash':
        frame.bgr[y-5:y+5, x-20:x+20] = (247, 228, 54)
    device.time = {'expired': 9, 'too_late': 9.95, 'new_warning': 22}.get(case, 8.2)
    battle.fight(frame, None)
    assert len(device.moves) == int(case != 'no_step')
    assert not device.skills and not device.taps


def veiled_scroll_scene(case='', mirror=False):
    x, y = (710 if mirror else 729), 519
    feet = (873 if mirror else 567, 574) if case != 'far' else (349, 574)
    f = fire_warning(feet, [], dark=case == 'teammate')
    if case == 'shield':
        f = covered_player(x=567, y=574)
    bgr = f.bgr
    paper = markers()['scroll_paper']
    if mirror:
        paper = cv2.flip(paper, 1)
    for tx in ([729, 409] if case == 'multiple' else [x]):
        if case != 'no_gold':
            bgr[y-51:y+9, tx-24:tx+25] = (22, 155, 244)
        if case != 'no_paper':
            bgr[y-50:y-15, tx-19:tx+20][paper != 0] = 247
    if case == 'door':
        bgr[368:416, 694:773] = (217, 130, 14)
    frame = Frame(bgr)
    if case == 'flash':
        frame.impact_flash = True
    assert not frame.scrolls()
    return frame


@pytest.mark.parametrize('mirror', [False, True])
def test_fire_rechecks_the_paper_in_this_frame_before_using_a_recent_scroll(mirror):
    device = Device()
    battle = Battle(device.raid())
    battle.stage, battle.pos = 3, (4, 4)
    first = fire_warning((567, 574), [(710 if mirror else 729, 515)], partial=True)
    assert not first.cover_feet()
    battle.fight(first, None)
    device.time = 1.1
    battle.fight(fire_warning((567, 574), [(896, 499)], partial=True), None)
    device.time = 2.25
    frame = veiled_scroll_scene(mirror=mirror)
    assert cover(frame) is None
    battle.fight(frame, None)
    assert len(device.moves) == 1 and not device.taps and not battle.cover_seen
    _, _, x, y, ms = device.moves[0]
    assert (x < 328) == mirror and y < 826 and 320 <= ms <= 370


@pytest.mark.parametrize('case', [
    'no_history', 'stale', 'new_warning', 'late', 'other_room', 'no_gold', 'no_paper', 'teammate',
    'flash', 'door', 'shield', 'shifted', 'row', 'multiple', 'far', 'earlier_flash', 'after_move',
])
def test_fire_rejects_old_or_uncertain_scroll_under_a_shield(case):
    device = Device()
    battle = Battle(device.raid())
    battle.stage, battle.pos = 3, (4, 4)
    battle.fight(combat(3, (4, 4), 'warning'), None)
    device.time = 7.1 if case == 'late' else 1
    targets = {'no_history': [], 'shifted': [(754, 515)], 'row': [(729, 575)],
               'multiple': [(729, 515), (409, 515)]}.get(case, [(729, 515)])
    first = fire_warning((567, 574), targets, partial=True)
    if case == 'earlier_flash':
        first.impact_flash = True
    battle.fight(first, None)
    if case == 'other_room':
        battle.step(combat(3, (3, 3)), 3, (3, 3), None)
        battle.step(combat(3, (4, 4)), 3, (4, 4), None)
    if case == 'after_move':
        device.time = 1.8
        battle.fight(fire_warning((567, 574), [(375, 549)]), None)
    device.time = {'stale': 4.1, 'late': 9.3, 'new_warning': 22}.get(case, 3.25)
    battle.fight(veiled_scroll_scene(case), None)
    assert len(device.moves) == int(case == 'after_move')
    assert not device.taps


@pytest.mark.parametrize('case', ['same', 'gone', 'old', 'far', 'other-side', 'shift', 'other-room',
                                  'no-paper', 'no-gold', 'blue', 'ally', 'flash', 'shield', 'no-history'])
def test_fire_rechecks_a_lower_scroll_on_landing_after_two_moves(case):
    device = Device()
    battle = Battle(device.raid())
    battle.stage, battle.pos = 3, (4, 4)
    battle.fight(combat(3, (4, 4), 'warning'), None)
    for second in (1.1, 3.2):
        device.time = second
        battle.fight(fire_warning((398, 576), [(484, 611)]), None)
    assert battle.cover_moves == 2
    if case == 'other-room':
        battle.pos = (3, 4)
    device.time = 5.3
    seen = [] if case == 'no-history' else [(310 if case == 'shift' else 274, 722)]
    battle.fight(fire_warning((429, 597), seen, partial=True), None)
    feet = (815 if case == 'far' else 396, 591)
    image = fire_warning(feet, [], dark=case == 'ally').bgr
    x, y = (825 if case == 'other-side' else 266), 729
    if case not in ('gone', 'no-gold'):
        image[y-51:y+9, x-24:x+25] = (22, 155, 244)
    if case not in ('gone', 'no-paper'):
        paper = markers()['scroll_paper']
        image[y-50:y-15, x-19:x+20][paper != 0] = (183, 199, 213)
    if case == 'blue':
        image[y-148:y-98, x-34:x+34] = (217, 130, 14)
    frame = covered_player() if case == 'shield' else Frame(image)
    if case == 'flash':
        frame.impact_flash = True
    device.time = 7.5 if case == 'old' else 6.0
    battle.fight(frame, None)
    assert len(device.moves) == (3 if case == 'same' else 2)
    if case == 'same':
        _, _, dx, dy, ms = device.moves[-1]
        assert dx < 328 and dy > 940 and 480 < ms < 700


def approach_third_scroll_step(sign=1, *, last=7.81, feet=(701, 605), target=(951, 610), unclear=None):
    device = Device()
    battle = Battle(device.raid())
    battle.stage, battle.pos = 3, (4, 4)
    battle.fight(combat(3, (4, 4), 'warning'), None)
    for second, (x, y), (tx, ty) in [(2.6, (697, 576), (1001, 610)),
                                     (5.3, (646, 597), (929, 610)), (last, feet, target)]:
        device.time = second
        scrolls = [(x + sign * (tx - x), ty)]
        if second == last and unclear == 'two':
            scrolls.append((290, 609))
        frame = fire_warning((x, y), scrolls)
        if second == last and unclear == 'flash':
            frame.impact_flash = True
        battle.fight(frame, None)
    assert battle.cover_moves == len(device.moves) == 3 and not battle.covered
    return device, battle


@pytest.mark.parametrize('sign', [-1, 1])
def test_fire_finishes_on_the_same_scroll_once_after_three_visible_steps(sign):
    device, battle = approach_third_scroll_step(sign)
    frame = fire_warning((742, 604), [(742 + sign * 93, 612), (1096, 489)])
    for t in (9.395, 9.52, 10, 11):
        device.time = t
        battle.fight(frame, None)
    assert device.moves[3:] == [(328, 826, *steer(sign * 93, 8))]
    assert battle.cover_moves == 4 and not battle.cover_aim and not device.taps
    device.time = 23
    battle.fight(frame, None)
    assert battle.cover_moves == 1 and len(device.moves) == 5


@pytest.mark.parametrize('case', [
    'covered', 'old', 'different_room', 'late', 'running_out', 'missing', 'different_row', 'high',
    'reverse', 'not_closer', 'jump', 'far', 'arrived', 'near_door', 'partial', 'teammate',
    'two_scrolls', 'flash', 'vertical', 'no_aim', 'late_processing', 'prior_flash', 'prior_two',
])
def test_fire_does_not_use_the_last_step_to_seek_a_different_scroll(case):
    changes = {'old': {'last': 5.9}, 'not_closer': {'target': (811, 610)},
               'vertical': {'feet': (701, 564)}, 'high': {'feet': (701, 490), 'target': (911, 490)}}
    changes.update(prior_flash={'unclear': 'flash'}, prior_two={'unclear': 'two'})
    device, battle = approach_third_scroll_step(**changes.get(case, {}))
    device.time = {'late': 10.1, 'running_out': 9.74}.get(case, 9.395)
    feet = {'jump': (860, 604), 'high': (742, 490)}.get(case, (742, 604))
    scrolls = {'missing': [], 'two_scrolls': [(835, 612), (570, 614)], 'different_row': [(824, 644)],
               'reverse': [(649, 612)], 'jump': [(953, 612)], 'far': [(930, 612)],
               'high': [(835, 490)], 'arrived': [(771, 612)]}.get(case, [(835, 612)])
    frame = fire_warning(feet, scrolls, partial=case == 'partial', dark=case == 'teammate')
    if case == 'covered':
        frame = covered_player(x=742, y=604)
        frame.scrolls = lambda: scrolls
    elif case == 'different_room':
        battle.pos = (3, 3)
    elif case == 'near_door':
        frame.bgr[467:520, 780:886] = (217, 130, 14)
    elif case == 'no_aim':
        battle.cover_aim = None
    elif case == 'flash':
        frame.impact_flash = True
    elif case == 'late_processing':
        frame.scrolls = lambda: device.sleep(.5) or scrolls
    battle.fight(frame, None)
    assert len(device.moves) == 3 and not device.taps
    if case == 'covered':
        assert battle.covered and not battle.cover_aim
        device.time = 9.55
        battle.fight(fire_warning(feet, scrolls), None)
        assert len(device.moves) == 3


def test_cover_never_tracks_a_teammate_or_an_orange_attack():
    teammate = scroll_scene(bright=False)
    assert teammate.feet is not None and teammate.scrolls()
    assert cover(teammate) is None
    effects = scroll_scene(paper=False)
    assert effects.feet and not effects.scrolls()
    assert cover(effects) is None
