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
from naruto_daily.ten_tails.battle import Battle
from naruto_daily.ten_tails.navigation import direction, travel
from naruto_daily.ten_tails.raid import Raid
from naruto_daily.ten_tails.vision import Frame, GRIDS, ORIGINS, markers

ROOT = Path(__file__).parents[1]


def picture(*names, cross=None):
    bgr = np.zeros((810, 1440, 3), np.uint8)
    for name in names:
        x, y = ORIGINS[name]
        mask = markers()[name]
        h, w = mask.shape
        bgr[y:y + h, x:x + w] = mask[:, :, None] * 255
    if cross:
        x, y = cross
        bgr[y - 15:y + 15, x - 16:x + 16] = (0, 65, 238)
    return Frame(bgr)


def menu(*extra):
    return picture('menu', 'back', 'selected', 'story', 'challenge', 'tickets', *extra, cross=(1345, 46))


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

    def frame(self):
        self.sleep(.2)
        return next(self.frames)

    def raid(self):
        raid = Raid(self, lambda: self.time, self.sleep)
        raid.frame = self.frame
        return raid


@pytest.mark.parametrize('practice, prompt', [(False, ('no_reward',)), (True, ('question', 'cost'))])
def test_quit_wrong_challenge_without_confirming(practice, prompt):
    device = Device(menu('one'), dialog(*prompt), menu('one'), hall(), picture('ninja'))
    assert device.raid().run(180, practice=practice) == 'skipped'
    assert device.taps == [(1693, 900), (1133, 680), (167, 1021), (1857, 51)]


def test_unknown_ticket_count_and_unrecognized_cost_never_spend():
    device = Device(menu(), hall(), picture('ninja'))
    assert device.raid().run(180, practice=False) == 'skipped'
    assert device.taps == [(167, 1021), (1857, 51)]
    assert dialog('question').page is None
    assert dialog('cost').page is None
    assert picture('question', 'cost', 'confirm').page is None
    assert picture('menu', 'challenge', 'back', cross=(1345, 46)).page == 'menu'


def test_low_daily_budget_does_not_open_room_or_push_deadline():
    device = Device()
    with execution_scope(200, clock=lambda: device.time, sleep=device.sleep):
        assert device.raid().run(180, practice=False) == 'skipped'
        device.time = 199
        with pytest.raises(DailyDeadlineExceeded):
            device.raid().pause(2)
        device.time = 199
    assert not device.taps


def test_full_room_requires_leader_and_both_full_markers_and_recovers_drop(caplog):
    device = Device(host('matching', 'six'), host('matching', 'full'), host('full', 'six'),
                    picture('prepare', 'ready'), picture('ninja_stable', 'proceed', 'cancel'),
                    host('matching'), host('full', 'six'), picture('prepare', 'ready'),
                    picture('ninja_confirm', 'proceed', 'cancel'), picture('skip'))
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        assert device.raid().match(180)
    assert caplog.text.count('准备中断，继续匹配补位') == 1
    assert device.taps == [(1768, 992), (947, 900), (780, 683)] * 2


def test_match_banner_preserves_matching_until_it_really_stops():
    image = host('matching').bgr
    x, y = ORIGINS['matching']
    h, w = markers()['matching'].shape
    image[y + h // 2:y + h, x:x + w] = (30, 40, 130)
    banner = Frame(image)
    assert not banner.has('matching', .68)
    device = Device(host('matching'), banner, host(), host('matching'), host('full', 'six'), picture('skip'))
    assert device.raid().match(360)
    assert device.taps == [(1768, 992)]


def test_match_restarts_when_status_stays_absent():
    device = Device(host('matching'), *[host()] * 4, host('match'), host('matching'),
                    host('full', 'six'), picture('skip'))
    assert device.raid().match(360)
    assert device.taps == [(1360, 993), (1363, 700), (1768, 992)]


def test_closing_the_open_menu_before_start_only_reports_one_full_team(caplog):
    device = Device(host('full', 'six'), host('full', 'six'), picture('skip'))
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        assert device.raid().match(180)
    assert device.taps == [(1768, 992)] * 2
    assert caplog.text.count('队伍已满六人') == 1


def test_match_timeout_only_disbands_own_unstarted_room_even_with_open_dropdown():
    device = Device(host('matching'), host(), dialog('disband'), hall(), picture('ninja'))
    assert not device.raid().match(0)
    assert device.taps == [(1832, 51), (1832, 51), (780, 680), (1857, 51)]
    assert dialog('exit_team').page == 'leave'


def test_room_member_leaves_instead_of_starting():
    device = Device(picture('room_id', 'exit', 'full', 'six'), dialog('exit_team'),
                    picture('title', 'create', 'back'), menu('one'), hall(), picture('ninja'))
    assert not device.raid().match(180)
    assert device.taps[:2] == [(1768, 992), (780, 680)]
    assert len(device.taps) == 5


def test_room_closed_by_server_returns_home_for_new_match_without_disbanding():
    lobby = picture('title', 'create', 'back')
    device = Device(host('matching'), lobby, lobby, lobby, menu('one'), hall(), picture('ninja'))
    assert not device.raid().match(360)
    assert device.taps == [(167, 1021), (167, 1021), (1857, 51)]


def test_brief_lobby_flash_does_not_cancel_match():
    device = Device(host('matching'), lobby(), host('full', 'six'), picture('skip'))
    assert device.raid().match(360)
    assert device.taps == [(1768, 992)]


def public_settings():
    settings = picture('setup', 'target', 'normal', 'public', 'power', 'accept').bgr
    settings[495:515, 549:572] = (0, 255, 0)
    return Frame(settings)


def test_paid_entry_claims_once_and_returns_control_only_at_home():
    lobby = picture('title', 'create', 'back')
    victory = picture('victory', 'clear_time', 'back')
    fight = combat(3, (4, 4))
    device = Device(
        picture('ninja'), hall(), menu('two'), dialog('question', 'cost'),
        picture('mission', 'ten'), lobby, public_settings(),
        host('match'), host('full', 'six'), picture('prepare', 'ready'),
        picture('ninja_stable', 'proceed', 'cancel'), picture('skip'),
        fight, fight, fight, victory, victory, hall(), menu('active', 'one'),
        picture('mission', 'ten', 'claim'), picture('claim_dialog', 'collect'),
        picture('completed'), hall(), picture('ninja'),
    )
    assert device.raid().run(180, practice=False) == 'cleared'
    assert device.skills > 0 and not device.connected
    assert device.taps.count((953, 817)) == 1
    assert device.taps.count((780, 680)) == 2  # 开启一次，领取一次
    assert device.taps[-1] == (1857, 51)


def test_post_battle_never_confirms_another_ticket():
    device = Device(dialog('question', 'cost'), menu('one'), hall(), picture('ninja'))
    with pytest.raises(VisualError, match='二次挑战'):
        device.raid().collect(menu('active', 'one'))
    assert (780, 680) not in device.taps
    assert device.taps[1] == (1133, 680)


def test_resume_already_completed_mission_without_opening_a_room():
    pending = picture('mission', 'ten').bgr
    mask = markers()['claim']
    pending[555:555 + len(mask), 802:802 + mask.shape[1]] = mask[:, :, None] * 255
    device = Device(menu('active'), Frame(pending), picture('completed'), hall(), picture('ninja'))
    assert device.raid().run(180, practice=False) == 'claimed'
    assert (777, 885) not in device.taps and (780, 680) not in device.taps
    assert device.taps[1] == (1121, 769)


def test_private_settings_do_not_create_or_invite():
    device = Device(picture('setup', 'target', 'normal', 'public', 'power', 'accept'),
                    picture('title', 'create', 'back'), menu('one'), hall(), picture('ninja'))
    assert device.raid().create() is False
    assert (953, 817) not in device.taps


def test_power_option_requires_leading_one_even_if_suffix_matches():
    image = np.zeros((810, 1440, 3), np.uint8)
    image[465:743, 681:888] = 255
    image[511:545, 740:846] = markers()['option'][:, :, None] * 255
    assert Frame(image).power_value(dropdown=True) == (793, 528)
    image[511:545, 740:759] = 255
    wrong = Frame(image)
    assert wrong.locate('option', (705, 455, 880, 757))[0] > .90
    assert wrong.power_value(dropdown=True) is None


def test_practice_does_not_join_a_directly_opened_lobby():
    device = Device(menu('active'), picture('title', 'create', 'back'), menu('one'), hall(), picture('ninja'))
    assert device.raid().run(180, practice=True) == 'skipped'
    assert (777, 885) not in device.taps


def test_only_known_pages_receive_input_and_unknown_battle_times_out():
    device = Device()
    raid = device.raid()
    unknown = picture()
    raid.frame = lambda: unknown
    with pytest.raises(VisualError, match='预期界面'):
        raid.run(180, practice=False)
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


def test_home_pan_and_hall_recognition_from_real_scenes():
    def frame(filename):
        raw = np.frombuffer((ROOT / 'tests' / 'fixtures' / filename).read_bytes(), np.uint8)
        return Frame(cv2.resize(cv2.imdecode(raw, cv2.IMREAD_COLOR), (1440, 810), interpolation=cv2.INTER_AREA))

    home = frame('daily_home.png')
    assert home.page == 'home' and not home.ninja
    assert frame('main_page_reward_dot.png').page is None
    moved = frame('main_page_activity_evening.png')
    assert moved.ninja
    device = Device(moved, frame('secret_entry_challenge.png'), menu('one'))
    assert device.raid().select(home).page == 'ten'
    assert len(device.moves) == 1 and len(device.taps) == 2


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


@pytest.mark.parametrize('origin,dx', [((3, 4), 612), ((4, 3), 44)])
def test_boss_entry_moves_away_from_the_door_then_attacks(origin, dx):
    boss = combat(3, (4, 4))
    device = Device(combat(3, origin), boss, boss, boss, picture('victory', 'clear_time', 'back'))
    assert Battle(device.raid()).run().victory
    assert device.moves == [(328, 826, dx, 797, 1270)]
    assert device.skills > 0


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


def test_red_skill_effect_is_not_a_defeated_hand():
    f = combat(1, (0, 1))
    f.bgr[690:720, 830:855] = (0, 0, 255)
    assert direction(Frame(f.bgr), 1, (0, 1)) == 'fight'


def test_second_stage_ignores_single_frame_going_back_to_first():
    device = Device(combat(2, (1, 0)), combat(1, (1, 0)), combat(2, (1, 0)),
                    picture('victory', 'clear_time', 'back'))
    Battle(device.raid()).run()
    assert device.moves == [(328, 826, 600, 744, 1500)]


def lobby():
    return picture('title', 'create', 'back')


def failure(*extra):
    # 共用的「失败」横幅叠在仍带小地图的战斗画面上。
    image = combat(3, (4, 4), *extra).bgr
    marker = cv2.imdecode(np.frombuffer((ROOT / 'assets/secret_poison_failure.png').read_bytes(), np.uint8), 1)
    marker = cv2.resize(marker, None, fx=1.2, fy=1.2)
    h, w = marker.shape[:2]
    image[235:235 + h, 507:507 + w] = marker
    return Frame(image)


def timeout_dialog(*extra):
    image = picture(*extra).bgr
    button = markers()['confirm']
    h, w = button.shape
    image[484:484 + h, 672:672 + w] = button[:, :, None] * 255
    return Frame(image)


def test_raid_timeout_requires_exact_message_and_center_button():
    assert not timeout_dialog().failure
    assert not timeout_dialog('completed').failure
    assert not picture('raid_timeout').failure
    assert not dialog('raid_timeout').failure
    assert not failure('squad_damage').failure


def test_raid_timeout_recovers_from_original_room_and_rematches():
    lost = timeout_dialog('raid_timeout')
    final = picture('victory', 'clear_time', 'back')
    entry = (menu('one'), dialog('no_reward'), lobby(), public_settings(), host('full', 'six'),
             picture('skip'), combat(3, (4, 4)))
    device = Device(
        *entry, lost, lost, host('matching'), dialog('disband'), hall(), picture('ninja'),
        picture('ninja'), hall(), *entry, final, final, hall(), picture('ninja'),
    )
    assert device.raid().run(360, practice=True, max_retries=1) == 'cleared'
    assert device.taps.count((961, 679)) == 1
    assert device.taps.count((1832, 51)) == 1
    assert device.taps.count((953, 817)) == 2
    assert (1440, 533) not in device.taps


@pytest.mark.parametrize('losses', [1, 2])
def test_wipe_rebuilds_and_resumes_paid_raid_without_another_ticket(losses):
    lost = failure()
    assert lost.failure
    final = picture('victory', 'clear_time', 'back')
    retry = (
        public_settings(), host('full', 'six'), picture('skip'), combat(3, (4, 4)), lost, lost,
        hall(), picture('ninja'), picture('ninja'), hall(),
        menu('active', 'one'), picture('mission', 'ten'), lobby(),
    )
    device = Device(
        menu('two'), dialog('question', 'cost'), lobby(), *(retry * losses),
        public_settings(), host('full', 'six'), picture('skip'), combat(1, (0, 1)), final, final,
        hall(), menu('active', 'one'), picture('mission', 'ten', 'claim'),
        picture('claim_dialog', 'collect'), picture('completed'), hall(), picture('ninja'),
    )
    assert device.raid().run(360, practice=False) == 'cleared'
    assert device.taps.count((953, 817)) == losses + 1
    assert device.taps.count((780, 680)) == 2  # 消耗一次，奖励确认一次
    assert device.taps.count((1440, 533)) == losses
    assert not device.connected


@pytest.mark.parametrize('retries', [0, 1, 2])
def test_match_timeout_stops_after_configured_room_count(retries):
    attempt = [menu('one'), dialog('no_reward'), lobby(), public_settings(), host('matching'),
               dialog('disband'), hall(), picture('ninja')]
    device = Device(*(attempt * (1 + retries)))
    with pytest.raises(VisualError, match='重试上限'):
        device.raid().run(0, practice=True, max_retries=retries)
    assert device.taps.count((953, 817)) == retries + 1
    assert device.taps.count((1832, 51)) == retries + 1
    assert device.taps[-1] == (1857, 51)


def test_match_timeout_then_success_in_new_room():
    final = picture('victory', 'clear_time', 'back')
    device = Device(
        menu('one'), dialog('no_reward'), lobby(), public_settings(), host('matching'),
        dialog('disband'), lobby(), menu('one'), hall(), picture('ninja'),
        picture('ninja'), hall(), menu('one'), dialog('no_reward'), lobby(), public_settings(),
        host('full', 'six'), picture('skip'), combat(1, (0, 1)), final, final, hall(), picture('ninja'),
    )
    assert device.raid().run(0, practice=True) == 'cleared'
    assert device.taps.count((953, 817)) == 2
    assert device.taps.count((1832, 51)) == 1


def test_single_raid_action_reports_retry_and_five_steps_to_web(monkeypatch, caplog):
    from naruto_daily.login_service.log_events import ProtocolLogHandler
    from naruto_daily.runner import ActionRunner

    final = picture('victory', 'clear_time', 'back')
    device = Device(
        menu('one'), dialog('no_reward'), lobby(), public_settings(),
        host('matching'), host('matching'), dialog('disband'), hall(), picture('ninja'),
        picture('ninja'), hall(), menu('one'), dialog('no_reward'), lobby(), public_settings(),
        host('full', 'six'), picture('skip'), combat(1, (0, 1)), combat(1, (1, 1)),
        combat(2, (1, 3)), combat(3, (4, 4)), final, final, hall(), picture('ninja'),
    )
    monkeypatch.setattr(Raid, 'frame', lambda self: device.frame())
    runner = ActionRunner(device, sleep=device.sleep)
    with caplog.at_level(logging.INFO, logger='naruto_daily'), execution_scope(
        3000, clock=lambda: device.time, sleep=device.sleep,
    ):
        result = runner.run([{'type': 'handle_ten_tails', 'match_wait_seconds': 1, 'practice': True}])
    assert result.action_count == 1
    events = []
    handler = ProtocolLogHandler(events.append)
    for record in caplog.records:
        handler.handle(record)
    progress = [e for e in events if 'actionIndex' in e]
    assert {e['actionTotal'] for e in progress} == {5}
    retry = next(i for i, e in enumerate(progress) if '第 1/2 次重试' in e['message'])
    assert any(e['actionIndex'] == 1 and '正在匹配' in e['message'] for e in progress[:retry])
    assert progress[retry]['actionIndex'] == 0
    assert [e['actionIndex'] for e in progress if e['actionIndex'] >= 2] == [2, 3, 4, 5]
    assert '已确认通关' in progress[-1]['message']


@pytest.mark.parametrize('active', [False, True])
def test_retry_will_not_start_another_paid_challenge(active):
    next_entry = [menu('active'), dialog('question', 'cost'), menu('one')] if active else [menu('one')]
    device = Device(menu('two'), dialog('question', 'cost'), lobby(), public_settings(),
                    host('matching'), dialog('disband'), hall(), picture('ninja'),
                    *next_entry, hall(), picture('ninja'))
    with pytest.raises(VisualError, match='重试'):
        device.raid().run(0, practice=False)
    assert device.taps.count((780, 680)) == 2  # 首次开团和解散
    assert device.taps.count((953, 817)) == 1
    assert ((1133, 680) in device.taps) is active


def test_retries_stop_before_a_new_match_would_exceed_time_budget():
    device = Device(menu('one'), dialog('no_reward'), lobby(), public_settings(),
                    host('matching'), dialog('disband'), hall(), picture('ninja'))
    with execution_scope(1085, clock=lambda: device.time, sleep=device.sleep):
        with pytest.raises(VisualError, match='剩余时间不足'):
            device.raid().run(0, practice=True)
    assert device.taps.count((953, 817)) == 1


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


def test_moving_to_raid_entrance_from_left_hall_and_returning_without_moving():
    left = picture('hall_left', cross=(1393, 38))
    assert left.page == 'hall' and left.hall is None
    device = Device(hall(), menu('one'), picture('ninja'))
    raid = device.raid()
    assert raid.select(left).page == 'ten'
    raid.return_home(left)
    assert device.moves == [(328, 826, 617, 828, 1150)]
    assert device.taps[-1] == (1857, 51)


def test_ninja_partial_label_needs_a_verified_home():
    for names, expected in [(('home_fixed', 'rewards'), True), ((), False)]:
        image = picture('ninja', *names).bgr
        image[424:476, 816:854] = 0
        assert bool(Frame(image).ninja) is expected


def test_overlay_on_home_after_victory_is_not_another_raid_failure(caplog):
    covered = Frame(picture('ninja').bgr // 4)
    assert covered.page == 'covered_home' and covered.ninja is None
    device = Device(picture('victory', 'clear_time', 'back'), hall(), covered)
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        assert device.raid().finish(practice=True) == 'cleared'
    assert '保留弹窗' in caplog.text
    assert device.taps == [(173, 1021), (1857, 51)]


def test_dim_home_is_not_an_actionable_entry_and_dark_screen_is_not_home():
    covered = Frame(picture('ninja').bgr // 4)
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
