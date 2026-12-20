"""用去掉玩家信息的界面字样拼图，所有输入只记到假设备。"""
from contextlib import contextmanager
import json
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


def test_full_room_requires_leader_and_both_full_markers_and_recovers_drop():
    device = Device(host('matching', 'six'), host('matching', 'full'), host('full', 'six'),
                    picture('prepare', 'ready'), picture('ninja_stable', 'proceed', 'cancel'),
                    host('matching'), host('full', 'six'), picture('prepare', 'ready'),
                    picture('ninja_confirm', 'proceed', 'cancel'), picture('skip'))
    assert device.raid().match(180)
    assert device.taps == [(1768, 992), (947, 900), (780, 683)] * 2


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


def test_paid_entry_claims_once_and_returns_control_only_at_home():
    settings = picture('setup', 'target', 'normal', 'public', 'power', 'accept').bgr
    settings[495:515, 549:572] = (0, 255, 0)
    lobby = picture('title', 'create', 'back')
    victory = picture('victory', 'clear_time', 'back')
    fight = combat(3, (4, 4))
    device = Device(
        picture('ninja'), hall(), menu('two'), dialog('question', 'cost'),
        picture('mission', 'ten'), lobby, Frame(settings),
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
    for actions in (build_task(settings, 'login', ten_tails=True), build_all(settings, ten_tails=True)):
        types = [a['type'] for a in actions]
        i = types.index('handle_ten_tails')
        assert types.index('handle_squad_assault') < i < types.index('enter_secret_realm')
        assert 'practice' not in actions[i]
    settings.tasks.pop('ten_tails')
    with pytest.raises(TaskError, match='tasks.ten_tails'):
        build_all(settings, ten_tails=True)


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


def test_continuous_warning_does_not_start_another_long_pause():
    device = Device()
    battle = Battle(device.raid())
    battle.stage, battle.pos = 3, (4, 4)
    battle.attempt = 1
    warning = combat(3, (4, 4), 'warning')
    for second in range(19):
        device.time = second
        battle.fight(warning, None)
    assert not device.taps
    device.time = 21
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
