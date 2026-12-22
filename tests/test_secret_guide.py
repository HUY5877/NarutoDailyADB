"""忍界指引只走左栏和即刻前往。用实机文字小块组合页面，避免带入账号信息。"""
from pathlib import Path

import cv2
import numpy as np
import pytest

from naruto_daily.common.visual import NonRetryableVisualError
from naruto_daily.config import load_settings
from naruto_daily.secret_realm.enter import enter_secret_realm
from naruto_daily.secret_realm.hud import _templates

ROOT = Path(__file__).parents[1]
FIX = ROOT / 'tests' / 'fixtures'
HOME = (FIX / 'main_page_activity_evening.png').read_bytes()


class Device:
    def __init__(self, *frames):
        self.frames = iter(frames)
        self.moves = []

    def screenshot(self):
        return next(self.frames)

    def tap(self, x, y):
        self.moves.append(('tap', x, y))

    def swipe(self, *args):
        self.moves.append(('swipe', *args))


def screen(*parts, dim=False):
    gray = np.zeros((540, 960), np.uint8)
    for name, x, y in parts:
        word = _templates()[name]
        h, w = word.shape
        gray[y:y+h, x:x+w] = word
    return cv2.imencode('.png', gray // 2 if dim else gray)[1].tobytes()


def lobby():
    frame = np.zeros((1080, 1920, 3), np.uint8)
    button = cv2.imdecode(np.fromfile(ROOT / 'assets' / 'secret_create_room.png', np.uint8), cv2.IMREAD_COLOR)
    h, w = button.shape[:2]
    frame[735:735+h, 1310:1310+w] = button
    return cv2.imencode('.png', frame)[1].tobytes()


def run(device):
    action = load_settings(ROOT / 'config.example.json').tasks['secret_realm'][1]
    return enter_secret_realm(device, {'method': 'guide', 'create_room': action['create_room']},
                              asset_root=ROOT, sleep=lambda _: None)


BOARD = ('guide_board', 757, 80)
REWARDS = ('guide_rewards', 756, 318)
TAB = ('guide_tab', 76, 282)
TITLE = ('guide_title', 421, 78)
GO = ('guide_go', 649, 447)


@pytest.mark.parametrize('home', ['main_page_activity_evening', 'secret_entry_main'])
@pytest.mark.parametrize('scrolls', [0, 2, 3])
def test_guide_reads_variable_tab_location_before_using_the_footer(home, scrolls):
    top = (FIX / f'{home}.png').read_bytes()
    y = 155 + scrolls * 79
    tab = screen(BOARD, REWARDS, ('guide_tab', 76, y), GO)
    page = screen(BOARD, REWARDS, TITLE, GO)
    device = Device(top, top, *([screen(BOARD, REWARDS)] * (2*scrolls)), tab, tab, page, page, lobby())
    assert run(device)
    assert len(device.moves) == 3 + scrolls
    first, *moves, select, go = device.moves
    assert first[0] == 'tap' and 1450 < first[1] < 1600 and first[2] > 925
    assert all(row[0] == 'swipe' and row[1] == row[3] < 315 and row[2] < row[4] for row in moves)
    assert select == ('tap', 232, y*2+23)
    assert go == ('tap', 1378, 917)


def test_guide_opens_directly_when_secret_realm_is_already_selected():
    page = screen(BOARD, REWARDS, TITLE, GO)
    device = Device(HOME, HOME, page, page, lobby())
    assert run(device)
    assert len(device.moves) == 2 and device.moves[-1] == ('tap', 1378, 917)


def test_guide_waits_for_opening_animation_without_tapping_home_or_footer_twice():
    page = screen(BOARD, REWARDS, TITLE, GO)
    device = Device(HOME, HOME, HOME, page, page, page, lobby())
    assert run(device)
    assert device.moves == [('tap', 1534, 991), ('tap', 1378, 917)]


def test_a_create_room_picture_behind_the_guide_is_not_the_lobby():
    page = screen(BOARD, REWARDS, TITLE, GO)
    partial = cv2.imdecode(np.frombuffer(page, np.uint8), cv2.IMREAD_COLOR)
    mixed = cv2.imdecode(np.frombuffer(lobby(), np.uint8), cv2.IMREAD_COLOR)
    mixed[:240] = cv2.resize(partial[:120], (1920, 240), interpolation=cv2.INTER_NEAREST)
    preview = cv2.imencode('.png', mixed)[1].tobytes()
    device = Device(HOME, HOME, page, page, preview, preview)
    with pytest.raises(NonRetryableVisualError, match='未确认大厅'):
        run(device)
    assert len(device.moves) == 2


@pytest.mark.parametrize('name', ['secret_exit_dialog', 'secret_leave_team_dialog', 'secret_reward_room',
                                  'secret_flame_battle', 'main_rewards_city_hud'])
def test_only_the_unobstructed_home_page_can_start_the_guide(name):
    other = (FIX / f'{name}.png').read_bytes()
    device = Device(other, other)
    with pytest.raises(NonRetryableVisualError):
        run(device)
    assert not device.moves


def test_guide_stops_if_the_tab_moves_or_a_dialog_appears():
    for new in [screen(BOARD, REWARDS, ('guide_tab', 76, 218)), screen(BOARD, REWARDS, TAB, dim=True),
                (FIX / 'secret_exit_dialog.png').read_bytes()]:
        device = Device(HOME, HOME, screen(BOARD, REWARDS, TAB), new)
        with pytest.raises(NonRetryableVisualError):
            run(device)
        assert len(device.moves) == 1


def test_wrong_detail_shared_button_or_missing_footer_cannot_launch():
    tab = screen(BOARD, REWARDS, TAB, GO)
    for other in [tab, screen(BOARD, TITLE, GO), screen(BOARD, REWARDS, TITLE), screen(BOARD, REWARDS, GO), screen(TITLE, GO)]:
        device = Device(HOME, HOME, tab, tab, other, other)
        with pytest.raises(NonRetryableVisualError):
            run(device)
        assert len(device.moves) == 2


def test_guide_keeps_scrolling_when_left_labels_are_still_moving():
    # 一个滑动没有生效，第三次后左栏还只露出神器，第四次才看到秘境。
    lower = screen(BOARD, REWARDS, ('guide_title', 65, 165))
    middle = screen(BOARD, REWARDS, ('guide_title', 65, 314))
    upper = screen(BOARD, REWARDS, ('guide_title', 65, 410))
    tab = screen(BOARD, REWARDS, TAB)
    page = screen(BOARD, REWARDS, TITLE, GO)
    frames = [lower, lower, middle, upper, tab, page]
    device = Device(HOME, HOME, *(png for png in frames for _ in range(2)), lobby())
    assert run(device)
    assert [op[0] for op in device.moves] == ['tap'] + ['swipe'] * 4 + ['tap', 'tap']


def test_motion_outside_left_labels_does_not_extend_the_scroll_budget():
    frames = [screen(BOARD, REWARDS, ('guide_title', 420, y)) for y in (152, 251, 332, 404)]
    device = Device(HOME, HOME, *(png for png in frames for _ in range(2)))
    with pytest.raises(NonRetryableVisualError, match='未确认秘境探险详情'):
        run(device)
    assert len(device.moves) == 4


def test_even_a_changing_list_never_scrolls_indefinitely():
    frames = [screen(BOARD, REWARDS, ('guide_title', 65, y)) for y in (86, 155, 222, 289, 356, 423)]
    device = Device(HOME, HOME, *(png for png in frames for _ in range(2)))
    with pytest.raises(NonRetryableVisualError, match='未确认秘境探险详情'):
        run(device)
    assert [op[0] for op in device.moves] == ['tap'] + ['swipe'] * 5


def test_guide_bounds_scrolls_and_never_uses_the_preview_to_create_a_room():
    device = Device(HOME, HOME, *([screen(BOARD, REWARDS)]*8))
    with pytest.raises(NonRetryableVisualError):
        run(device)
    assert [m[0] for m in device.moves] == ['tap', 'swipe', 'swipe', 'swipe']
    page = screen(BOARD, REWARDS, TITLE, GO)
    device = Device(HOME, HOME, page, page, page, page)
    with pytest.raises(NonRetryableVisualError, match='未确认大厅'):
        run(device)
    assert len(device.moves) == 2
