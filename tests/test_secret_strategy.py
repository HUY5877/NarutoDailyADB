"""实战字样回放与跨帧行为，决策测试不接设备。"""
from pathlib import Path

import cv2
import numpy as np
import pytest

from naruto_daily.secret_realm.hud import (
    REALMS, battle_cue, boss_bars, can_close_victory, caster_drop, cool_scroll_visible,
    fire_scroll, realm_title, statue_targets, victory_animation, waiting_for_result,
)
from naruto_daily.secret_realm.strategy import Strategy
from naruto_daily.secret_realm.vision import Scene, _player_hp, _ring, observe, yin_yang

ROOT = Path(__file__).parents[1]
with np.load(ROOT / 'tests/fixtures/secret_hud.npz', allow_pickle=False) as data:
    PATCHES = dict(data)


def blank():
    return np.zeros((540, 960), np.uint8)


@pytest.mark.parametrize('name', REALMS)
def test_independent_title_crops(name):
    top = blank()
    assert realm_title(top) is None
    top[:45, 420:540] = PATCHES[name + '秘境']
    assert realm_title(top) == name + '秘境'
    top[:45] = 0
    assert realm_title(top) is None


@pytest.mark.parametrize('cue, realm', [('wall', '毒风'), ('seal', '毒风'), ('statues', '落岩'), ('pillars', '落岩')])
def test_cue_is_specific_to_its_realm(cue, realm):
    top = blank()
    top[105:149, 250:695] = cv2.cvtColor(PATCHES[cue], cv2.COLOR_BGR2GRAY)
    assert battle_cue(top, realm + '秘境') == cue
    assert battle_cue(top, '雷霆秘境') is None


def test_waiting_for_result_is_not_victory():
    gray = blank()
    gray[105:149, 250:695] = cv2.cvtColor(PATCHES['pending'], cv2.COLOR_BGR2GRAY)
    assert waiting_for_result(gray) and not victory_animation(gray)


def test_victory_alone_does_not_authorize_dismissal():
    gray = blank()
    gray[78:273, 320:650] = PATCHES['win']
    assert victory_animation(gray) and not can_close_victory(gray)
    gray[478:, 340:625] = PATCHES['dismiss']
    assert can_close_victory(gray)
    gray[:400] = 0
    assert not can_close_victory(gray)


@pytest.mark.parametrize('scale,center', [
    (.175, (482, 253)), (.26, (482, 246)), (.35, (483, 237)), (.4, (483, 232)),
    (.7, (486, 209)), (1., (488, 176)), (1.07, (489, 169)), (1.10, (489, 167)),
])
def test_victory_animation_stays_on_its_enlargement_path(scale, center):
    from naruto_daily.secret_realm.hud import _templates

    word = cv2.resize(_templates()['victory'], None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    h, w = word.shape
    x, y = center[0]-w//2, center[1]-h//2
    gray = blank()
    gray[y:y+h, x:x+w] = word
    assert victory_animation(gray)


def test_small_victory_shape_at_lightning_intersection_does_not_end_combat():
    from naruto_daily.secret_realm.hud import _templates

    # 雷霆中闪电交汇点 (511, 207) 能匹配缩小到 20% 的胜利字样，却不在其放大路径上。
    gray = blank()
    gray[195:219, 490:533] = cv2.resize(_templates()['victory'], (43, 24), interpolation=cv2.INTER_AREA)
    assert not victory_animation(gray)


@pytest.mark.parametrize('n', [1, 2, 6, 10, 12, 13])
def test_bars_are_read_only_from_the_bottom(n):
    gray = blank()
    gray[5:78, 730:828] = PATCHES['bar13']
    assert boss_bars(gray) is None
    gray[462:535, 120:218] = PATCHES['bar'+str(n)]
    assert boss_bars(gray) == n


@pytest.mark.parametrize('dx, dy', [(0, 0), (7, -12), (-9, 6)])
def test_last_bar_with_bright_fill_behind_the_digit(dx, dy):
    screen = np.zeros((540, 960, 3), np.uint8)
    x, y = 120 + dx, 462 + dy
    height = min(73, screen.shape[0] - y)
    screen[y:y+height, x:x+98] = cv2.cvtColor(PATCHES['bar1'][:height], cv2.COLOR_GRAY2BGR)
    # 最后一管刚出现，黄色填充紧靠 ×1，原来的暗底暂时消失。
    screen[y+34:y+47, x+52:x+433] = (0, 95, 140)
    screen[y+35:y+46, x+52:x+433] = (0, 187, 255)
    scene = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '罡体秘境')
    assert (scene.bars, scene.bar_percent) == (1, 100)


@pytest.mark.parametrize('dx, dy', [(5, -14), (-1, 5), (-10, -10)])
def test_last_bar_does_not_read_the_dark_border_as_empty_during_camera_shake(dx, dy):
    screen = np.zeros((540, 960, 3), np.uint8)
    x, y = 120 + dx, 462 + dy
    screen[y:y+73, x:x+98] = cv2.cvtColor(PATCHES['bar1'], cv2.COLOR_GRAY2BGR)
    screen[y+35:y+46, x+247:x+430] = (0, 187, 255)
    scene = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '雷霆秘境')
    assert (scene.bars, scene.bar_percent) == (1, 50)


@pytest.mark.parametrize('color', ['white', 'black'])
def test_banner_must_be_complete_to_switch_color(color):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[105:149, 250:695] = cv2.cvtColor(PATCHES[color], cv2.COLOR_BGR2HSV)
    assert yin_yang(hsv) == color
    hsv[106:145, 450:530] = 0
    assert yin_yang(hsv) is None


@pytest.mark.parametrize('color, side', [('black', -1), ('white', 1)])
def test_yin_yang_leaves_the_middle_before_the_first_charge_but_waits_for_the_side(color, side):
    start = Scene(player=(272, 324))
    plan = Strategy('阴阳秘境')
    assert not plan.decide(Scene(), .3).move
    assert plan.decide(start, .65).move == (0, 1, 1400)
    assert not plan.decide(start, 1.15).move
    assert not plan.decide(Scene(player=(270, 472)), 2.3).move
    assert plan.decide(Scene(player=(270, 473), cue=color), 3).move[:2] == (side, 0)
    switched = 'white' if color == 'black' else 'black'
    assert plan.decide(Scene(player=(270, 473), cue=switched), 65).move[:2] == (0, 1)
    interrupted = Strategy('阴阳秘境')
    interrupted.decide(start, .6)
    assert interrupted.decide(Scene(player=(274, 328), cue=color), 2.6).move[:2] == (0, 1)


def test_yin_yang_resets_immediately_on_color_switch():
    s = Strategy('阴阳秘境')
    white, black = Scene(cue='white'), Scene(cue='black')
    assert s.decide(white, 2).move[1] == 1
    assert s.decide(white, 3).move[0] == 1
    assert s.decide(black, 4).move[1] == 1
    assert s.decide(black, 6).move[0] == -1
    assert s.decide(black, 8).move[0] == -1
    assert s.decide(Scene(cue='black', player=(70, 465)), 10).move[1] == -1
    assert s.decide(Scene(cue='black', player=(70, 390)), 11).move[0] == 1
    assert '大招' not in s.decide(black, 12).keys


def test_yin_yang_escapes_a_hit_mid_crossing_without_losing_the_new_color():
    plan = Strategy('阴阳秘境')
    for t in (.4, .9, 1.4, 2):
        plan.decide(Scene(hp=100, cue='white', substitute=True), t)
    # 低战力蝎在第 3.6 秒被打到 91%。此时还没走到圈内，不能等到残血才解控。
    hit = Scene(hp=91, cue='white', substitute=True)
    assert plan.decide(hit, 3.6).keys == ('替身',)
    assert plan.decide(Scene(hp=82, cue='black', substitute=True), 4).move[1] == 1
    assert plan.decide(Scene(hp=72, cue='black'), 5).move[0] == -1


def test_yin_yang_uses_gap_before_switch_without_guessing_the_next_color():
    plan = Strategy('阴阳秘境')
    white = Scene(cue='white', player=(815, 392))
    for t in (61, 62, 64, 66.7):
        plan.decide(white, t)
    # 佩恩在 66.9 秒遇到空档，旧逻辑会跟进中路，被围攻到 98 秒才到黑圈。
    gap = Scene(player=(685, 400), enemy=(318, 392))
    assert not plan.decide(gap, 66.9).move
    assert plan.decide(gap, 67.2).move[:2] == (0, 1)
    bottom = Scene(player=(648, 480))
    assert not plan.decide(bottom, 69).move
    assert plan.color == 'white'
    assert plan.decide(Scene(cue='black', player=bottom.player), 71).move[:2] == (-1, 0)


def test_yin_yang_does_not_leave_on_one_missing_frame_or_wait_forever():
    plan = Strategy('阴阳秘境')
    white = Scene(cue='white', player=(820, 395), enemy=(900, 390))
    for t in (58, 59, 60, 62):
        plan.decide(white, t)
    assert not plan.decide(Scene(), 62.3).move
    assert plan.decide(white, 62.6).keys
    plan.decide(Scene(), 63)
    assert plan.decide(Scene(), 63.3).move[1] == 1
    assert plan.decide(Scene(player=(820, 390), enemy=(900, 390)), 69).keys


def test_yin_yang_breaks_a_small_hit_during_crossing_only():
    plan = Strategy('阴阳秘境')
    for t in (61, 62, 64, 66):
        plan.decide(Scene(cue='white', player=(830, 390), hp=53), t)
    assert '替身' not in plan.decide(Scene(cue='white', hp=50, substitute=True), 66.3).keys
    plan.decide(Scene(cue='black', player=(567, 400), hp=50), 71)
    hit = Scene(cue='black', player=(366, 388), hp=47, substitute=True)
    assert plan.decide(hit, 72.2).keys == ('替身',)
    assert plan.decide(hit, 72.6).move[0] == -1


@pytest.mark.parametrize('color, x', [('black', 101), ('white', 859)])
def test_yin_yang_stays_at_destination_instead_of_substituting_across_the_map(color, x):
    plan = Strategy('阴阳秘境')
    for t in (66, 68, 70):
        plan.decide(Scene(cue=color, player=(x, 504), hp=81), t)
    # 须佐鼬刚到黑圈下方，替身会从 x=101 回到 x=774。
    hit = Scene(cue=color, player=(x, 483), hp=74, substitute=True)
    assert plan.decide(hit, 71.4).move[:2] == (0, -1)
    assert plan.decide(Scene(cue=color, player=(480, 400), hp=67, substitute=True), 72).keys == ('替身',)


@pytest.mark.parametrize('hp, loss', [(81, 11), (40, 6)])
def test_yin_yang_still_escapes_heavy_hits_or_low_health_at_destination(hp, loss):
    plan = Strategy('阴阳秘境')
    for t in (66, 68, 70):
        plan.decide(Scene(cue='black', player=(101, 504), hp=hp), t)
    hit = Scene(cue='black', player=(101, 483), hp=hp-loss, substitute=True)
    assert plan.decide(hit, 71.4).keys == ('替身',)


@pytest.mark.parametrize('color, side', [('black', -1), ('white', 1)])
def test_yin_yang_reenters_early_only_when_knocked_away_and_damage_stalls(color, side):
    plan = Strategy('阴阳秘境')
    in_circle = Scene(cue=color, player=(480 + side*347, 390), bars=9)
    for t in (2, 3, 4):
        plan.decide(in_circle, t)
    knocked = Scene(cue=color, player=(480 + side*175, 390), bars=8)
    plan.decide(knocked, 7)
    assert '回圈' not in plan.decide(knocked, 8).reason
    assert '回圈' not in plan.decide(knocked, 12).reason
    assert plan.decide(knocked, 15).move[0] == side
    assert '回圈' not in plan.decide(in_circle, 16).reason


@pytest.mark.parametrize('color, side', [('white', 1), ('black', -1)])
def test_yin_yang_returns_from_the_opposite_circle_instead_of_chasing_the_arrow(color, side):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.progress_at = color, 6, 30.3
    plan.last_enemy = 30.3
    plan.bars, plan.bar_percent = 6, 77
    away = Scene(cue=color, player=(480-side*444, 389), bars=6, bar_percent=77, arrow=-side)
    assert plan.decide(away, 33).keys
    assert plan.decide(away, 33.5).move == (side, 0, 1450)


@pytest.mark.parametrize('percent, enemy', [(None, None), (50, None), (77, (140, 390))])
def test_yin_yang_early_return_needs_a_stalled_bar_and_no_visible_enemy(percent, enemy):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.progress_at = 'white', 6, 30.3
    plan.last_enemy = 30.3
    plan.bars, plan.bar_percent = 6, 77
    away = Scene(cue='white', player=(36, 389), bars=6, bar_percent=percent, enemy=enemy)
    assert plan.decide(away, 33.5).keys


@pytest.mark.parametrize('color, side', [('white', 1), ('black', -1)])
def test_yin_yang_uses_short_return_from_edge_only_during_opening(color, side):
    plan = Strategy('阴阳秘境')
    edge = Scene(cue=color, player=(480+side*451, 388))
    plan.color, plan.color_step = color, 4
    assert plan.decide(edge, 7.1).move == (-side, 0, 230)
    plan.color_step = 4
    assert plan.decide(edge, 78).move == (-side, 0, 370)


@pytest.mark.parametrize('color, side', [('white', 1), ('black', -1)])
def test_yin_yang_turns_in_once_when_feet_reappear_beyond_the_circle(color, side):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = color, 4, 49.2
    plan.progress_at = 45
    for t, x in [(51, -143), (52.7, 147)]:
        assert plan.decide(Scene(cue=color, player=(480+side*x, 393)), t).move[0] == side
    assert plan.decide(Scene(cue=color), 53.7).keys
    edge = Scene(cue=color, player=(480+side*433, 383), bars=5)
    assert plan.decide(edge, 54.3).move == (-side, 0, 194)
    assert plan.decide(edge, 55.1).keys


@pytest.mark.parametrize('x, y, facing, moved, progress', [
    (894, 383, 1, 52.7, 45), (913, 480, 1, 52.7, 45), (913, 383, -1, 52.7, 45),
    (913, 383, 1, 53, 45), (913, 383, 1, 52.7, 49), (913, 383, 1, 52.7, 53),
])
def test_yin_yang_does_not_interrupt_a_hit_or_another_move_to_turn(x, y, facing, moved, progress):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = 'white', 6, 49.2
    plan.last_move, plan.last_crossing = moved, (52.7, -200)
    plan.progress_at, plan.facing = progress, facing
    assert plan.decide(Scene(cue='white', player=(x, y), bars=5), 54.3).move is None


@pytest.mark.parametrize('x, at, direction', [(308, 6.4, 1), (580, 6.4, 0), (308, 8.4, 0)])
def test_yin_yang_does_not_reverse_when_buttons_hide_first_crossing_after_escape(x, at, direction):
    plan = Strategy('阴阳秘境')
    plan.decide(Scene(player=(279, 331), hp=100), .4)
    plan.decide(Scene(cue='white', player=(267, 475), hp=100), 2.2)
    attacked = Scene(cue='white', player=(342, 476), hp=91, substitute=True)
    assert plan.decide(attacked, 4.1).keys == ('替身',)
    assert plan.decide(Scene(cue='white', player=(x, 476), hp=91), 4.4).move[0] == 1
    hidden = Scene(cue='white', hp=91)
    assert plan.decide(hidden, at).move[0] == direction
    # 不能盲走第二次，脚环重现时先对准高度。
    assert plan.decide(Scene(cue='white', player=(931, 469), hp=91), at+1.3).move[:2] == (0, -1)


@pytest.mark.parametrize('color, side', [('white', 1), ('black', -1)])
def test_yin_yang_corrects_an_interrupted_crossing_using_actual_feet(color, side):
    # 实测白圈时，三次向右的滑动被打断，脚底仍在 x=276。黑圈做对称回放。
    plan = Strategy('阴阳秘境')
    def frame(x, y):
        return Scene(cue=color, player=(480 + (x-480)*side, y))

    for t, x, y in [(2, 268, 318), (3, 244, 336), (5, 230, 336), (8, 214, 336), (10, 328, 334)]:
        plan.decide(frame(x, y), t)
    assert plan.decide(frame(276, 374), 11).move[0] == side
    assert plan.decide(frame(642, 391), 13).move[0] == side
    assert plan.decide(frame(827, 390), 14).keys == ('二技能', '一技能', '普攻')
    assert plan.decide(frame(835, 390), 15).move is None


@pytest.mark.parametrize('color, side', [('white', 1), ('black', -1)])
def test_yin_yang_stays_low_after_being_knocked_back_and_does_not_reverse_blindly(color, side):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = color, 4, 68
    pinned = Scene(cue=color, player=(480-side*215, 516))
    for t in (74, 76):
        assert plan.decide(pinned, t).move == (side, 0, 1500)
    # 两次被打断后仍会限次尝试。刚才还在反方向时，脚环一消失不能假定已越过目标。
    assert plan.decide(pinned, 78).move == (0, -1, 831)
    assert plan.decide(Scene(cue=color), 79).move[1] == -1
    cmd = plan.decide(Scene(cue=color), 80)
    assert cmd.keys and cmd.move is None


@pytest.mark.parametrize('color, side', [('black', -1), ('white', 1)])
@pytest.mark.parametrize('y, dy', [(510, 0), (416, 1)])
def test_yin_yang_one_more_crossing_after_substitute_moves_the_player_away(color, side, y, dy):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = color, 4, 127.8
    plan.crossings, plan.last_escape, plan.progress_at = 2, 131.8, 117.8
    plan.last_crossing = (130.2, -224)
    landing = Scene(cue=color, player=(480-side*87, y))
    assert plan.decide(landing, 133.4).move[:2] == (side, dy)
    assert plan.decide(landing, 134.4).move[0] == 0


@pytest.mark.parametrize('color, side', [('black', -1), ('white', 1)])
def test_yin_yang_crosses_below_healers_after_the_detour_lands_far_from_the_circle(color, side):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = color, 4, 124.97
    blocked = Scene(cue=color, player=(480 - side*209, 398))
    assert plan.decide(blocked, 126.8).move == (side, 0, 1400)
    assert plan.decide(blocked, 128.6).move == (side, 1, 1550)
    # 已经绕到忍偶下面，离目标还差近半屏。此处直接上移会再次撞到忍偶。
    low = Scene(cue=color, player=(480 - side*139, 526))
    assert plan.decide(low, 130.5).move == (side, 0, 1500)
    assert plan.decide(low, 132.3).move == (0, -1, 891)


@pytest.mark.parametrize('feet, time, progress', [
    ((619, 435), 130.5, 115), ((316, 526), 130.5, 115),
    ((619, 526), 132.5, 115), ((619, 526), 130.5, 129),
])
def test_yin_yang_does_not_extend_a_stale_or_unnecessary_detour(feet, time, progress):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = 'black', 4, 125
    plan.crossings, plan.progress_at = 2, progress
    plan.last_move, plan.last_crossing = 128.6, (128.6, -556)
    assert plan.decide(Scene(cue='black', player=feet), time).move[0] == 0


@pytest.mark.parametrize('available, x, at, progress', [
    (True, 567, 133.4, 117.8), (False, 285, 133.4, 117.8),
    (False, 567, 132, 117.8), (False, 567, 135, 117.8), (False, 567, 133.4, 131),
])
def test_yin_yang_extra_crossing_needs_a_confirmed_distant_landing_and_no_hit(available, x, at, progress):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = 'black', 4, 127.8
    plan.crossings, plan.last_escape, plan.progress_at = 2, 131.8, progress
    plan.last_crossing = (130.2, -224)
    landing = Scene(cue='black', player=(x, 510), substitute=available)
    assert plan.decide(landing, at).move[0] == 0


@pytest.mark.parametrize('color, side', [('white', 1), ('black', -1)])
def test_yin_yang_uses_actual_landing_after_an_escape_before_climbing(color, side):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = color, 4, 66
    plan.last_escape = 70.7
    low = Scene(cue=color, player=(480+side*198, 524))
    assert plan.decide(low, 73.1).move == (side, 0, 537)
    plan.last_escape = 77.3
    blocked = Scene(cue=color, player=(480+side*138, 432))
    assert plan.decide(blocked, 79.1).move == (side, 1, 1037)
    assert plan.decide(blocked, 79.8).move[:2] == (0, -1)
    assert plan.crossings == 2


@pytest.mark.parametrize('time, cue', [(70.2, 'black'), (73.5, 'black'), (71.7, None)])
def test_yin_yang_no_diagonal_before_landing_after_timeout_or_with_hidden_cue(time, cue):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = 'black', 4, 66
    plan.cue_at, plan.last_escape = 70, 70
    command = plan.decide(Scene(cue=cue, player=(342, 432)), time)
    if cue is None:
        assert command.move is None and '复查' in command.reason
    else:
        assert command.move[:2] == (0, -1)


@pytest.mark.parametrize('color, side', [('white', 1), ('black', -1)])
def test_yin_yang_finishes_climbing_to_the_circle_after_buttons_hide_the_feet(color, side):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = color, 4, 11
    assert plan.decide(Scene(cue=color), 12.36).move[1] == 1
    assert plan.decide(Scene(cue=color), 13.84).move[1] == -1
    bottom = Scene(player=(480+side*456, 531), cue=color)
    below = Scene(player=(480+side*456, 463), cue=color)
    # 直走速度约每秒 107 个半分辨率像素。首次上移被打断后，仍要先处理高度。
    first = plan.decide(bottom, 14.77)
    assert first.move[:2] == (0, -1) and 1100 <= first.move[2] <= 1350
    assert plan.decide(below, 16.06).move[:2] == (0, -1)
    # 补走不能无限重复。
    assert plan.decide(below, 17.1).move[0] == -side
    assert plan.decide(Scene(cue=color), 18).keys


@pytest.mark.parametrize('color, side', [('white', 1), ('black', -1)])
def test_yin_yang_realigns_once_when_feet_reappear_below_the_circle(color, side):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = color, 6, 11.89
    plan.alignments, plan.last_move = 3, 15.97
    for t in (16.6, 17, 17.5, 18):
        plan.decide(Scene(cue=color, bars=12, bar_percent=100), t)
    x = 480 + side*298
    bottom = Scene(cue=color, player=(x, 526), bars=12, bar_percent=100)
    assert plan.decide(Scene(cue=color, player=(x, 457), bars=12), 18.5).keys
    assert plan.decide(bottom, 19.09).move == (0, -1, 1224)
    assert plan.decide(bottom, 22).keys


@pytest.mark.parametrize('color, x, y, turn', [('white', 894, 528, -1), ('black', 25, 488, 1)])
def test_yin_yang_climbs_again_only_when_pinned_beyond_the_corner(color, x, y, turn):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = color, 6, 76
    plan.bars, plan.bar_percent = 8, 96
    plan.alignments, plan.last_move = 3, 80
    bottom = Scene(cue=color, player=(x, y), bars=8, bar_percent=96)
    assert plan.decide(bottom, 82.4).move == (0, -1, (y-390)*9)
    assert plan.decide(bottom, 84.6).keys
    assert plan.decide(bottom, 85).move == (0, -1, (y-390)*9)
    feet = (x, 390) if turn == 1 else None
    landed = plan.decide(Scene(cue=color, player=feet, bars=8, bar_percent=96), 86.7)
    if feet:
        assert landed.move == (turn, 0, 370)
    else:
        assert landed.keys
    assert plan.decide(bottom, 89.8).keys


@pytest.mark.parametrize('enemy, percent', [((180, 490), 96), (None, None), (None, 64)])
def test_yin_yang_corner_does_not_interrupt_close_combat_or_recent_damage(enemy, percent):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = 'black', 6, 76
    plan.bars, plan.bar_percent = 8, 96
    plan.alignments, plan.last_move = 4, 82
    bottom = Scene(cue='black', player=(25, 488), enemy=enemy, bars=8, bar_percent=percent)
    assert plan.decide(bottom, 85).keys
    assert plan.alignments == 4


def test_yin_yang_recheck_below_circle_does_not_break_fresh_hits_or_repeat_a_move():
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = 'white', 6, 12
    plan.alignments, plan.last_move = 3, 17
    plan.bars, plan.bar_percent = 12, 100
    bottom = Scene(cue='white', player=(921, 531), bars=12, bar_percent=100)
    assert plan.decide(bottom, 18.7).keys
    hit = Scene(cue='white', player=bottom.player, bars=12, bar_percent=75)
    assert plan.decide(hit, 19.5).keys
    plan.progress_at = 19.8
    assert plan.decide(hit, 21.3).keys
    assert plan.alignments == 3


@pytest.mark.parametrize('color, side', [('white', 1), ('black', -1)])
def test_yin_yang_clears_nearby_enemies_without_interrupting_a_hit(color, side):
    plan = Strategy('阴阳秘境')
    entered = Scene(player=(480+side*347, 390), cue=color, bars=12, bar_percent=100)
    for t in (2, 3, 4, 5):
        plan.decide(entered, t)
    assert '大招' in plan.decide(entered, 6).keys
    away = Scene(player=(480-side*220, 390), cue=color, bars=12, bar_percent=9)
    assert plan.decide(away, 9).keys
    assert plan.decide(away, 10).keys
    assert plan.decide(away, 17).move[0] == side


def test_yin_yang_holds_the_circle_while_dealing_damage_and_follows_when_it_stops():
    plan = Strategy('阴阳秘境')
    s = Scene(cue='white', player=(700, 400), enemy=(402, 458), bars=8)
    plan.color, plan.color_step, plan.progress_at = 'white', 6, 38
    assert plan.decide(s, 41.4).keys
    assert plan.decide(s, 43.5).move
    plan.progress_at, plan.healing_at = 43.8, 44
    assert plan.decide(s, 45).move


def test_yin_yang_does_not_walk_forever_when_pinned_or_overshoot_at_the_circle():
    plan = Strategy('阴阳秘境')
    commands = [plan.decide(Scene(cue='white', player=(240, 390)), t) for t in range(2, 11)]
    assert any(cmd.keys for cmd in commands)
    assert all(not cmd.move or cmd.move[0] >= 0 for cmd in commands)
    assert plan.decide(Scene(cue='black', player=(130, 392)), 12).move[1] == 1
    assert plan.decide(Scene(cue='black', player=(130, 392)), 13).keys


def test_bar_noise_does_not_trigger_a_new_attack_window():
    strategy = Strategy('阴阳秘境')
    for t, n in enumerate([12, 12, 8, None, 12], 2):
        strategy.decide(Scene(cue='white', bars=n), t)
    assert strategy.bars == 12 and strategy.progress_at == 0
    for t in (15, 16):
        strategy.decide(Scene(cue='white', bars=10), t)
    assert strategy.bars == 10 and strategy.progress_at == 16
    assert '未见首领掉血' not in strategy.decide(Scene(cue='white'), 20).reason
    assert '未见首领掉血' in strategy.decide(Scene(cue='white'), 33).reason


@pytest.mark.parametrize('patch, count, percent', [('half', 12, 69), ('heal', 5, 29), ('blink', 6, None)])
def test_partial_hp_uses_the_right_color_and_ignores_hit_flash(patch, count, percent):
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[490:511, 131:550] = PATCHES['frac_' + patch]
    s = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '阴阳秘境')
    assert s.bars == count and s.bar_percent == percent


@pytest.mark.parametrize('background, expected', [
    ((92, 81, 151), 50), ((49, 142, 101), 50), ((90, 4, 163), None),
    ((30, 100, 164), None), ((85, 121, 231), None),
])
def test_last_boss_bar_accepts_ice_and_grass_but_not_hit_flash(background, expected):
    from naruto_daily.secret_realm.vision import _bar_percent

    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[499:502, 184:367] = background
    hsv[499:502, 367:550] = (21, 228, 255)
    assert _bar_percent(hsv, 1) == expected
    # 既不能把其他管的底色当作最后一管，也不靠地面颜色推断已经打空。
    assert _bar_percent(hsv, 2) is None
    hsv[499:502, 367:550] = background
    assert _bar_percent(hsv, 1) is None


def test_slow_progress_within_one_bar_and_healing_are_distinct():
    s = Strategy('罡体秘境')
    for t, percent in enumerate((100, 100, 99, 100, 97, 96, 95, 94), start=2):
        cmd = s.decide(Scene(bars=8, bar_percent=percent), t)
    assert s.progress_at == 9 and '持续掉血' in cmd.reason
    s.decide(Scene(bars=8, bar_percent=5), 10)
    assert s.progress_at == 9
    for t in (11, 12):
        s.decide(Scene(bars=8, bar_percent=100), t)
    assert s.healing_at == 12 and s.progress_at == 9


@pytest.mark.parametrize('previous,bars,percent', [(3, None, None), (31, 2, 83)])
def test_keep_attacking_during_a_bar_change_without_extending_damage_time(previous, bars, percent):
    plan = Strategy('毒风秘境')
    plan.dueling_boss = True
    plan.bars, plan.bar_percent, plan.progress_at = 3, previous, 129.2
    scene = Scene(boss_bar=True, bars=bars, bar_percent=percent)
    assert plan.decide(scene, 131.5).keys
    assert plan.progress_at == 129.2 and plan.bars == 3
    # 等待有上限，读不到后续伤害就照常寻找目标。
    assert plan.decide(Scene(boss_bar=True), 133.3).move


@pytest.mark.parametrize('bars,percent,healed,scene', [
    (3, 3, False, Scene()), (3, 15, False, Scene(boss_bar=True)),
    (1, 3, False, Scene(boss_bar=True)), (3, 3, True, Scene(boss_bar=True)),
    (3, 3, False, Scene(boss_bar=True, player=(235, 402))),
    (3, 3, False, Scene(boss_bar=True, bars=3, bar_percent=3)),
])
def test_bar_flash_does_not_block_normal_search(bars, percent, healed, scene):
    plan = Strategy('罡体秘境')
    plan.bars, plan.bar_percent, plan.progress_at = bars, percent, 19
    if healed:
        plan.healing_at = 20
    assert plan.decide(scene, 22).move


def test_poison_no_attacks_before_unsealing_and_recheck_after_movement():
    s = Strategy('毒风秘境')
    locked = Scene(cue='seal', player=(274, 414))
    assert s.decide(locked, 2).move == (0, -1, 730)
    assert s.decide(locked, 3).move == (1, 0, 1565)
    assert not s.decide(locked, 5).keys
    assert s.decide(Scene(cue='wall', boss_bar=True), 6).move[0] == -1


def test_poison_waits_for_the_pool_flash_only_after_crossing_the_spawn():
    plan = Strategy('毒风秘境')
    assert plan.decide(Scene(cue='seal', pool=(304, 421)), 1.6).move == (0, -1, 730)
    assert plan.decide(Scene(cue='seal', pool=(270, 344)), 2.7).move == (1, 0, 1565)
    flash = plan.decide(Scene(cue='seal', pool=(366, 333)), 4.6)
    assert not flash.move and not flash.keys
    assert plan.decide(Scene(cue='wall', boss_bar=True), 5.3).move[0] == -1


@pytest.mark.parametrize('wall', [265, 450, 579])
def test_poison_tracks_the_same_wall_across_camera_motion(wall):
    screen = np.full((540, 960, 3), (44, 95, 123), np.uint8)
    screen[:, wall:] = (90, 51, 76)
    screen[54:476, wall:wall+9] = (182, 57, 210)
    cv2.ellipse(screen, (wall+126, 330), (44, 15), 0, 0, 360, (255, 196, 18), 6)
    cv2.ellipse(screen, (wall-130, 290), (46, 16), 0, 0, 360, (255, 196, 18), 10)
    seen = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')
    assert abs(seen.wall-wall) <= 9 and seen.outside == -1
    assert seen.player and seen.player[0] > wall
    screen[:] = (219, 42, 220)
    assert observe(screen, blank(), '毒风秘境').wall is None


def test_wall_temporarily_obscured_does_not_change_target():
    s = Strategy('毒风秘境')
    wall = Scene(wall=470, outside=-1, boss_bar=True, player=(611, 290))
    assert s.decide(wall, 2).move[0] == -1
    assert '上排' in s.decide(wall, 4).reason
    assert not s.decide(Scene(boss_bar=True), 5).move
    assert not s.decide(Scene(boss_bar=True), 6).move
    assert '上排' in s.decide(wall, 7).reason


@pytest.mark.parametrize('outside', [-1, 1])
def test_poison_recovers_distance_to_same_wall_without_resetting_the_lane(outside):
    plan = Strategy('毒风秘境')
    wall = Scene(wall=480, outside=outside, player=(480-120*outside, 292))
    plan.decide(wall, 8)
    far = Scene(wall=480, outside=outside, player=(480-390*outside, 292))
    assert plan.decide(far, 11).move == (outside, 0, 930)
    assert '上排' in plan.decide(far, 12.5).reason
    assert plan.decide(wall, 15).keys
    assert plan.decide(wall, 32).move[1] == 1


def test_tendo_is_detected_on_three_maps_but_only_poison_reads_his_four_gold_cells():
    from naruto_daily.secret_realm.hud import _templates

    gray = blank()
    gray[12:27, 63:116] = _templates()['pain_tendo']
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[38:48, 52:82] = (15, 186, 244)
    partial = observe(screen, gray, '毒风秘境')
    assert partial.pain_tendo and not partial.ultimate_ready
    screen[38:48, 82:92] = (15, 186, 244)
    assert observe(screen, gray, '毒风秘境').ultimate_ready
    rock = observe(screen, gray, '落岩秘境')
    assert rock.pain_tendo and not rock.ultimate_ready
    water = observe(screen, gray, '水牢秘境')
    assert water.pain_tendo and not water.ultimate_ready
    assert not observe(screen, blank(), '毒风秘境').pain_tendo
    assert not observe(screen, gray, '罡体秘境').pain_tendo


@pytest.mark.parametrize('button, light, dark, casting', [
    ((104, 104, 104), True, True, True),  # 已经放出，四颗奥义点仍短暂亮着
    ((104, 104, 104), True, False, False),
    ((104, 104, 104), False, True, False),
    ((255, 255, 255), True, True, False),  # 刚攒满时按钮会闪白
    ((42, 70, 196), True, True, False),
])
def test_poison_ultimate_checks_the_button_and_title_together(button, light, dark, casting):
    screen = np.full((540, 960, 3), 112, np.uint8)
    screen[38:48, 52:92] = (15, 186, 244)
    screen[302:342, 837:877] = button
    if dark:
        screen[90:320, 169:396] = 20
    if light:
        screen[98:304, 180:385:3] = 248
    gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    scene = observe(screen, gray, '毒风秘境')
    assert scene.ultimate_ready and scene.ultimate_casting is casting
    assert not observe(screen, gray, '落岩秘境').ultimate_casting


@pytest.mark.parametrize('casting', [False, True])
def test_poison_ultimate_waits_at_the_wall_without_repeating_an_active_cast(casting):
    # 第 263 局第 43 帧已经出现地爆天星。等待动画的时间与正常放出一致，不提前换排。
    plan = Strategy('毒风秘境')
    wall = dict(wall=574, outside=-1, bars=13, pain_tendo=True)
    plan.decide(Scene(**wall), 6.5)
    plan.decide(Scene(bars=12, ultimate_ready=True), 11)
    plan.decide(Scene(**wall, player=(848, 343), ultimate_ready=True), 13)
    aim = dict(wall, player=(694, 343), ultimate_ready=True)
    assert plan.decide(Scene(**aim), 15.2).keys == ('大招',)
    scene = Scene(**aim, ultimate_casting=casting)
    result = plan.decide(scene, 16.6)
    assert result.keys == (() if casting else ('大招',))
    assert not result.move
    wait = plan.decide(Scene(wall=574, outside=-1), 19.9)
    assert not wait.keys and not wait.move
    assert plan.decide(Scene(cue='venom'), 21.2).move[0] == 1


@pytest.mark.parametrize('side', [-1, 1])
def test_poison_tendo_charges_on_boss_then_aims_at_wall_and_returns_on_venom(side):
    plan = Strategy('毒风秘境')
    wall = dict(wall=480, outside=side, bars=13, pain_tendo=True)
    assert plan.decide(Scene(**wall), 6.4).move == (-side, 0, 1390)
    assert plan.decide(Scene(bars=13, boss_bar=True), 8).keys == ('二技能', '一技能', '普攻')
    assert plan.decide(Scene(bars=12, ultimate_ready=True), 10.8).move == (side, 0, 1790)
    ready = dict(wall, ultimate_ready=True)
    assert plan.decide(Scene(**ready, player=(480-side*300, 317)), 13).move[0] == side
    x = 480-side*136
    assert plan.decide(Scene(**ready, player=(x, 415)), 14).move[:2] == (0, -1)
    aim = Scene(**ready, player=(x, 340))
    assert plan.decide(aim, 15).keys == ('大招',)
    assert not plan.decide(aim, 15.2).keys
    assert not plan.decide(Scene(), 16).move
    assert plan.decide(Scene(**wall, drop=-1), 21).move[0] == -side
    assert plan.decide(Scene(bars=12, ultimate_ready=True), 37).move[0] == side
    assert plan.decide(aim, 39).move[:2] == (0, 1)
    assert plan.decide(Scene(**ready, player=(x, 390)), 40).keys == ('大招',)
    assert plan.decide(Scene(cue='venom'), 44).move[0] == -side
    assert plan.dueling_boss
    assert plan.decide(Scene(**wall), 48).keys


@pytest.mark.parametrize('side', [-1, 1])
def test_tendo_saves_the_next_ultimate_when_the_wall_is_hidden_and_boss_heals(side):
    plan = Strategy('毒风秘境')
    plan.wall_side = side
    plan.unsealed = True
    plan.pain_rounds, plan.cast_at = 1, 15.5
    plan.decide(Scene(bars=12), 26)
    plan.decide(Scene(bars=12), 26.2)
    plan.decide(Scene(bars=13), 28.1)
    assert plan.charge_at is None
    cmd = plan.decide(Scene(bars=13), 28.3)
    assert cmd.keys == ('二技能', '一技能', '普攻')
    assert plan.charge_at == 28.3 and plan.pain_rounds == 2
    assert plan.decide(Scene(bars=12, ultimate_ready=True), 55.8).move == (side, 0, 1790)
    assert plan.decide(Scene(wall=480, outside=side, ultimate_ready=True), 58).move[0] == side
    assert plan.decide(Scene(wall=480, outside=side, ultimate_ready=True), 59).keys == ('大招',)


@pytest.mark.parametrize('age,rounds,cast,heal,bars,attacks', [
    (3, 2, 15, 19, 12, True), (3.1, 2, 15, 19, 11, False),
    (27.9, 2, 15, 19, 13, False), (28, 2, 15, 19, 12, True),
    (8, 1, 15, 19, 13, True), (8, 2, -100, 19, 13, True),
    (8, 2, 15, 10, 13, True), (8, 2, 15, 19, 10, True),
])
def test_tendo_avoids_crossing_a_healing_boss_only_during_recharge(age, rounds, cast, heal, bars, attacks):
    plan = Strategy('毒风秘境')
    plan.unsealed, plan.wall_side = True, -1
    plan.pain_rounds, plan.charge_at = rounds, 22
    plan.cast_at, plan.healing_at, plan.bars = cast, heal, bars
    cmd = plan.decide(Scene(bars=bars, enemy=(530, 360), player=(480, 360)), 22+age)
    assert cmd.keys == (('二技能', '一技能', '普攻') if attacks else ('二技能', '一技能'))


def test_tendo_can_reposition_and_cast_during_recharge():
    plan = Strategy('毒风秘境')
    plan.unsealed, plan.wall_side = True, -1
    plan.pain_rounds, plan.charge_at = 2, 22
    plan.cast_at, plan.healing_at, plan.bars = 15, 19, 12
    assert plan.decide(Scene(bars=12, player=(290, 360), enemy=(690, 360)), 29).move == (1, 0, 915)
    assert plan.decide(Scene(bars=12, ultimate_ready=True), 38).move == (-1, 0, 1790)


@pytest.mark.parametrize('time, bars, rounds, cue', [
    (20, 13, 1, None), (28, 10, 1, None), (28, 13, 3, None),
    (111, 13, 1, None), (28, 13, 1, 'venom'),
])
def test_tendo_does_not_restart_on_early_healing_low_bars_or_after_the_wall_phase(time, bars, rounds, cue):
    plan = Strategy('毒风秘境')
    plan.wall_side = -1
    plan.unsealed = True
    plan.pain_rounds, plan.cast_at = rounds, 15.5
    plan.decide(Scene(bars=bars-1), time-1)
    plan.decide(Scene(bars=bars-1), time-.8)
    plan.decide(Scene(bars=bars), time-.2)
    plan.decide(Scene(bars=bars, cue=cue), time)
    assert plan.healing_at == time
    assert plan.pain_rounds == rounds and plan.charge_at is None


@pytest.mark.parametrize('side', [-1, 1])
def test_tendo_pushed_back_to_wall_looks_inside_only_while_charging(side):
    plan = Strategy('毒风秘境')
    x = 480-side*215
    wall = dict(player=(x, 343), wall=x+side*120, outside=side, bars=13, pain_tendo=True)
    assert plan.decide(Scene(**wall), 6.5).move == (-side, 0, 1390)
    assert not plan.decide(Scene(**wall), 9).move
    assert plan.decide(Scene(**wall), 12).move == (-side, 0, 1390)
    assert not plan.decide(Scene(**wall), 14).move
    # 已找回首领时不能因为身后有墙就继续往前走。
    assert not plan.decide(Scene(**wall, enemy=(x-side*100, 343)), 18).move
    assert plan.decide(Scene(**wall, ultimate_ready=True), 23).move == (side, 0, 1790)


@pytest.mark.parametrize('second', [8, 9])
def test_poison_tendo_keeps_attacking_when_damage_outpaces_healing(second):
    plan = Strategy('毒风秘境')
    plan.decide(Scene(wall=470, outside=-1, bars=13, pain_tendo=True), 7)
    assert not plan.decide(Scene(bars=9, ultimate_ready=True), 11).move
    assert '大招' in plan.decide(Scene(bars=second, ultimate_ready=True), 11.3).keys
    assert plan.charge_at is None and plan.pursue_until > 30


def test_poison_tendo_uses_the_next_attempt_in_place_when_just_back_at_the_boss():
    plan = Strategy('毒风秘境')
    plan.unsealed, plan.wall_side = True, -1
    plan.pain_rounds, plan.charge_at = 2, 21.9
    plan.decide(Scene(bars=13, boss_bar=True, enemy=(678, 372)), 67.7)
    cmd = plan.decide(Scene(bars=13, boss_bar=True, player=(326, 336)), 71)
    assert cmd.keys == ('二技能', '一技能', '普攻')
    assert plan.pain_rounds == 3 and plan.charge_at == 71
    assert plan.decide(Scene(bars=13, ultimate_ready=True), 77).move == (-1, 0, 1790)


@pytest.mark.parametrize('rounds, at, last_seen', [(3, 71, 70), (2, 111, 110), (2, 71, 65)])
def test_poison_charge_timeout_still_limits_attempts_and_searches_for_a_lost_target(rounds, at, last_seen):
    plan = Strategy('毒风秘境')
    plan.unsealed, plan.wall_side = True, -1
    plan.pain_rounds, plan.charge_at = rounds, at-49
    plan.last_enemy = last_seen
    assert plan.decide(Scene(bars=13, boss_bar=True), at).move == (-1, 0, 1790)
    assert plan.pain_rounds == rounds and plan.charge_at is None


def test_poison_tendo_does_not_chase_an_unknown_wall_or_charge_forever():
    plan = Strategy('毒风秘境')
    normal = Strategy('毒风秘境').decide(Scene(boss_bar=True, bars=13), 7)
    assert plan.decide(Scene(boss_bar=True, bars=13, pain_tendo=True), 7) == normal
    wall = Scene(wall=470, outside=-1, bars=13, pain_tendo=True)
    assert plan.decide(wall, 8).move[0] == 1
    assert plan.decide(Scene(bars=13), 57).move[0] == -1
    assert plan.charge_at is None
    plan.decide(wall, 70)
    assert plan.decide(Scene(bars=13), 120).move[0] == -1
    plan.decide(wall, 133)
    assert plan.charge_at is None and plan.pain_rounds == 2


def test_poison_does_not_chase_a_distant_wall_when_the_side_is_unclear():
    plan = Strategy('毒风秘境')
    plan.decide(Scene(wall=540, outside=-1, player=(660, 292)), 8)
    for t, outside in ((12, None), (14, 1)):
        assert not plan.decide(Scene(wall=100, outside=outside, player=(690, 292)), t).move


@pytest.mark.parametrize('side', [-1, 1])
def test_poison_follows_casters_once_when_blown_away_from_the_wall(side):
    plan = Strategy('毒风秘境')
    plan.decide(Scene(wall=480, outside=side), 12)
    plan.decide(Scene(wall=480+side*340, outside=side), 16)
    missing = Scene(boss_bar=True)
    for t in (16.5, 17, 18):
        assert not plan.decide(missing, t).move
    assert plan.decide(missing, 18.6).move == (side, 0, 1540)
    assert not plan.decide(missing, 20.5).move


@pytest.mark.parametrize('last', [
    Scene(wall=100, outside=None), Scene(wall=100, outside=1), Scene(wall=500, outside=-1),
    Scene(wall=100, outside=-1, drop=1),
])
def test_poison_returns_to_boss_after_drop_or_uncertain_wall(last):
    plan = Strategy('毒风秘境')
    plan.decide(Scene(wall=120, outside=-1), 9)
    plan.decide(last, 10)
    for t in (11, 12):
        assert not plan.decide(Scene(), t).move
    assert plan.decide(Scene(), 13).move == (1, 0, 950)


@pytest.mark.parametrize('row,height,length,active', [
    (27, 4, 540, True), (40, 4, 540, False), (24, 12, 540, False), (27, 4, 284, False),
])
def test_poison_wall_top_is_a_long_thin_line_above_the_battle(row, height, length, active):
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[row:row+height, 140:140+length] = (182, 57, 210)
    seen = observe(screen, blank(), '毒风秘境')
    assert seen.wall is None and seen.wall_top is active
    assert not observe(screen, blank(), '阴阳秘境').wall_top


@pytest.mark.parametrize('outside', [-1, 1])
def test_poison_visible_ceiling_recovers_casters_after_camera_shift(outside):
    plan = Strategy('毒风秘境')
    plan.decide(Scene(wall=480, outside=outside), 8)
    for t in (9, 10):
        assert not plan.decide(Scene(wall_top=True), t).move
    assert plan.decide(Scene(wall_top=True), 11).move == (outside, 0, 1540)
    assert not plan.decide(Scene(wall_top=True), 13).move
    # 奥义染色使墙两侧明暗反转，不能丢掉开场已经确认的施术者方向。
    plan.decide(Scene(wall=470, outside=-outside), 14)
    for t in (15, 16):
        plan.decide(Scene(wall_top=True), t)
    assert plan.decide(Scene(wall_top=True), 17).move == (outside, 0, 1540)
    plan.decide(Scene(wall=470, outside=outside), 19)
    assert plan.decide(Scene(cue='venom', wall_top=True), 20).move == (-outside, 0, 1240)


def test_poison_top_does_not_authorize_a_direction_without_a_confirmed_side():
    plan = Strategy('毒风秘境')
    plan.decide(Scene(wall=555), 8)
    for t in (9, 10):
        plan.decide(Scene(wall_top=True), t)
    assert plan.decide(Scene(wall_top=True), 11).move == (1, 0, 950)


def test_poison_rechecks_wall_top_after_the_boss_damage_window():
    plan = Strategy('毒风秘境')
    wall = Scene(wall=575, outside=-1, player=(704, 292))
    plan.decide(wall, 8)
    assert plan.decide(wall, 55).move == (1, 0, 1410)
    assert '顶边' not in plan.decide(Scene(wall_top=True), 70).reason
    assert plan.decide(Scene(wall_top=True), 80).move == (-1, 0, 1540)
    assert '顶边' not in plan.decide(Scene(wall_top=True), 82).reason


def test_low_damage_poison_stays_for_a_second_cast_then_switches_on_drop():
    plan = Strategy('毒风秘境')
    upper = Scene(wall=575, outside=-1, boss_bar=True, player=(704, 292))
    assert plan.decide(upper, 8).move[0] == -1
    assert '大招' not in plan.decide(upper, 11).keys
    # 旧逻辑在第 21 秒换排，首轮打到两管的施术者会被留下。
    assert '大招' in plan.decide(upper, 21).keys
    assert plan.lane == -1
    lower = plan.decide(Scene(wall=575, outside=-1, player=(704, 292), drop=-1), 26)
    assert lower.move[1] == 1 and plan.lane == 1
    assert '大招' not in plan.decide(Scene(wall=575, outside=-1, player=(704, 292)), 28).keys


def test_poison_does_not_stay_at_wall_forever_and_rechecks_after_healing():
    plan = Strategy('毒风秘境')
    upper = Scene(wall=575, outside=-1, player=(704, 292), bars=13)
    plan.decide(upper, 8)
    assert plan.decide(upper, 32).move[1] == 1
    assert plan.decide(upper, 55).move[0] == 1
    for t, bars in ((58, 12), (59, 12), (75, 13), (76, 13)):
        plan.decide(Scene(bars=bars, boss_bar=True), t)
    assert plan.decide(Scene(boss_bar=True), 80).move[0] == -1
    assert not plan.decide(Scene(boss_bar=True), 82).move


def test_caster_drop_switches_lane_and_second_barrier_does_not_restart_wall_route():
    top = blank()
    top[216:280, 160:280] = PATCHES['drop']
    assert caster_drop(top) == -1
    s = Strategy('毒风秘境')
    cmd = s.decide(Scene(boss_bar=True, drop=-1, wall=570, outside=-1, player=(690, 290)), 3)
    assert cmd.move[1] == 1
    s.decide(Scene(boss_bar=True, drop=1, wall=570), 8)
    cmd = s.decide(Scene(cue='venom', wall=919, boss_bar=True), 10)
    assert s.dueling_boss and '施术者' not in cmd.reason


@pytest.mark.parametrize('offset, lane', [(216, -1), (256, -1), (318, 1), (358, 1), (294, None)])
def test_caster_drop_tracks_vertical_displacement_without_merging_the_lanes(offset, lane):
    gray = blank()
    gray[offset:offset+64, 160:280] = PATCHES['drop']
    assert caster_drop(gray) == lane


@pytest.mark.parametrize('name, state, word', [
    ('雷霆', Scene(cue='needle'), '避雷针'),
    ('水牢', Scene(trapped=True), '解控'),
    ('罡体', Scene(scroll=True), '特殊秘卷'),
    ('烈炎', Scene(danger=334, player=(340, 340)), '地火'),
    ('落岩', Scene(cue='pillars'), '石柱'),
    ('落岩', Scene(cue='statues'), '石像'),
])
def test_mechanism_before_skills(name, state, word):
    assert word in Strategy(name + '秘境').decide(state, 3).reason


@pytest.mark.parametrize('width, expected', [(78, 100), (39, 50), (31, 40), (0, None)])
def test_health_tracks_the_filled_part_of_the_player_bar(width, expected):
    hsv = np.zeros((50, 150, 3), np.uint8)
    hsv[30:34, 55:55 + width] = (8, 225, 250)
    assert _player_hp(hsv) == expected


@pytest.mark.parametrize('a,b', [(55, 124), (67, 81), (61, 133)])
def test_flash_over_hp_is_unknown_not_a_reason_to_dodge(a, b):
    hsv = np.zeros((50, 150, 3), np.uint8)
    hsv[30:34, 55:133] = (8, 225, 250)
    hsv[30:34, a:b] = (0, 0, 255)
    assert _player_hp(hsv) is None


def test_chakra_flash_touching_the_health_bar_does_not_look_like_healing():
    hsv = np.zeros((60, 220, 3), np.uint8)
    hsv[30:34, 55:59] = (8, 225, 250)
    hsv[30:34, 59:133] = (175, 150, 42)
    hsv[39:45, 55:95] = (15, 220, 240)
    assert _player_hp(hsv) == 5
    hsv[30:40, 59:96] = (15, 220, 240)
    assert _player_hp(hsv) is None


def test_black_outline_of_ultimate_is_not_31_percent_health():
    hsv = np.zeros((60, 220, 3), np.uint8)
    hsv[30:34, 55:79] = (8, 225, 250)
    hsv[15:48, 162:186] = (0, 0, 245)
    assert _player_hp(hsv) is None
    # 同一位置若能看清暗红血槽，即便右侧有白光也应读出真实的低血量。
    hsv[30:34, 79:133] = (175, 150, 42)
    assert _player_hp(hsv) == 31


def test_cool_scroll_and_critical_health():
    g = blank()
    g[182:256, 824:911] = PATCHES['cool']
    assert cool_scroll_visible(g)
    s = Strategy('罡体秘境')
    for t in (2, 3, 4):
        s.decide(Scene(hp=91), t)
    assert not s.decide(Scene(hp=22), 5).move
    assert '受伤' in s.decide(Scene(hp=21), 6).reason


def test_bottom_edge_ring_below_the_usual_playfield_is_not_lost():
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[246:, :49] = PATCHES['bottom']
    for name in ('阴阳秘境', '雷霆秘境'):
        player = observe(screen, blank(), name).player
        assert player and 55 < player[0] < 78 and 480 < player[1] < 505


@pytest.mark.parametrize('glow, mask, visible', [
    (True, None, True), (False, None, False), (True, 'arc', False), (True, 'core', False),
])
def test_thunder_bottom_target_needs_two_red_arcs_gold_and_electricity(glow, mask, visible):
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (548, 404), (46, 15), 0, 0, 360, (93, 207, 245), 6)
    hsv[494:506, 185:537] = (10, 233, 212)
    if glow:
        hsv[360:445, 436:465] = (117, 164, 233)
    hsv[469:481, 409:438] = (3, 201, 217)
    if mask != 'arc':
        hsv[466:476, 465:495] = (3, 201, 217)
    if mask != 'core':
        hsv[472:475, 445:459] = (21, 123, 228)
    frame = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    seen = observe(frame, blank(), '雷霆秘境')
    assert seen.player == pytest.approx((548, 404), abs=6)
    assert seen.enemy == ((452, 480) if visible else None)


@pytest.mark.parametrize('line', [True, False])
def test_thunder_finds_the_player_elsewhere_when_a_bolt_masks_the_ring(line):
    from naruto_daily.secret_realm.vision import _lightning_player

    hsv = np.zeros((540, 960, 3), np.uint8)
    if line:
        hsv[480:492, :] = (107, 193, 230)
        hsv[481:487, 84:135] = (95, 180, 232)
        candidate = (104, 476)
    else:
        cv2.ellipse(hsv, (106, 337), (42, 14), 0, 0, 360, (110, 170, 236), 8)
        candidate = (106, 337)
    assert _lightning_player(hsv, candidate) is None
    cv2.ellipse(hsv, (663, 400), (47, 15), 0, 0, 180, (93, 222, 245), 7)
    assert _lightning_player(hsv, candidate) == pytest.approx((663, 400), abs=4)


def test_lightning_keeps_a_pale_player_ring_but_rejects_an_arc_extending_beyond_it():
    from naruto_daily.secret_realm.vision import _lightning_player

    hsv = np.zeros((540, 960, 3), np.uint8)
    point = (268, 448)
    cv2.ellipse(hsv, point, (44, 15), 0, 0, 180, (96, 120, 211), 7)
    assert _lightning_player(hsv, point) == point
    cv2.line(hsv, (306, 452), (383, 478), (104, 130, 223), 6)
    assert _lightning_player(hsv, point) is None


def test_only_mask_shifted_red_rows_between_the_dark_borders_of_the_boss_bar():
    from naruto_daily.secret_realm.vision import _mask_boss_bar

    hsv = np.zeros((270, 480, 3), np.uint8)
    hsv[226:, :, 2] = 200
    mask = np.zeros((270, 480), np.uint8)
    mask[238:244, 80:258] = 255
    mask[256:262, 80:258] = 255
    # 下方的血条上下都有暗边。上方的技能闪光没有。
    hsv[[255, 262], :, 2] = 60
    _mask_boss_bar(mask, hsv)
    assert np.all(mask[238:244, 80:258])
    assert not mask[256:262].any()


@pytest.mark.parametrize('row', [241, 256])
def test_shaking_boss_bar_does_not_create_a_target_or_hide_real_feet(row):
    hsv = np.zeros((270, 480, 3), np.uint8)
    hsv[row:row+6, 85:266] = (14, 205, 246)
    assert _ring(hsv, False) is None
    cv2.ellipse(hsv, (184, 214), (13, 6), 0, 0, 360, (19, 110, 238), -1)
    cv2.ellipse(hsv, (184, 214), (18, 7), 0, 0, 360, (1, 198, 244), 3)
    x, y = _ring(hsv, False)
    assert abs(x-368) <= 2 and abs(y-428) <= 2


@pytest.mark.parametrize('blue', [True, False])
@pytest.mark.parametrize('y', [118, 165, 258])
def test_ring_preserves_field_coordinates_including_the_top_edge(blue, y):
    hsv = np.zeros((270, 480, 3), np.uint8)
    if blue:
        cv2.ellipse(hsv, (180, y), (22, 8), 0, 0, 360, (95, 155, 212), 3)
    else:
        cv2.ellipse(hsv, (180, y), (13, 6), 0, 0, 360, (19, 110, 238), -1)
        cv2.ellipse(hsv, (180, y), (18, 7), 0, 0, 360, (1, 198, 244), 3)
    x, row = _ring(hsv, blue)
    assert abs(x-360) <= 2 and abs(row-2*y) <= 2


@pytest.mark.parametrize('blue,count,color', [(True, 56, (95, 155, 212)), (False, 98, (1, 198, 244))])
def test_ring_skips_filter_for_insufficient_visible_pixels(monkeypatch, blue, count, color):
    hsv = np.zeros((270, 480, 3), np.uint8)
    hsv[:110] = color
    hsv[160, 100:100+count] = color
    monkeypatch.setattr(cv2, 'filter2D', lambda *a, **kw: pytest.fail('未排除场地外像素'))
    assert _ring(hsv, blue) is None


def test_lightning_effect_is_not_the_player_and_does_not_mask_the_real_ring():
    hsv = np.zeros((270, 480, 3), np.uint8)
    cv2.ellipse(hsv, (320, 170), (22, 8), 0, 0, 360, (113, 175, 246), 4)
    assert _ring(hsv, True) is not None
    assert _ring(hsv, True, lightning=True) is None
    cv2.ellipse(hsv, (135, 219), (22, 8), 0, 0, 360, (93, 192, 202), 3)
    x, y = _ring(hsv, True, lightning=True)
    assert abs(x-270) < 6 and abs(y-438) < 6


@pytest.mark.parametrize('x, direction', [(130, 1), (854, -1)])
def test_thunder_search_uses_recent_feet_instead_of_randomly_retreating(x, direction):
    plan = Strategy('雷霆秘境')
    plan.decide(Scene(player=(x, 494), enemy=(540, 420)), 3)
    plan.decide(Scene(cue='lightning'), 7)
    plan.decide(Scene(player=(x, 494)), 9.6)
    move = plan.decide(Scene(), 11).move
    assert move and move[0] == direction and move[2] >= 1400
    assert not plan.decide(Scene(), 12).move


@pytest.mark.parametrize('player,enemy,expected', [
    ((922, 449), (354, 524), (-1, 1, 1050)),
    ((120, 490), (805, 380), (1, -1, 1200)),
    ((922, 478), (550, 402), (-1, -1, 846)),
])
def test_thunder_diagonal_pursuit_accounts_for_horizontal_gap_after_stall(player, enemy, expected):
    plan = Strategy('雷霆秘境')
    plan.progress_at = 20.
    assert plan.decide(Scene(player=player, enemy=enemy), 31).move == expected


@pytest.mark.parametrize('progress,cue,x', [
    (0., None, 354), (25., None, 354), (20., 'countdown', 354), (20., None, 640),
])
def test_thunder_preserves_short_alignment_before_stall_during_countdown_or_nearby(progress, cue, x):
    plan = Strategy('雷霆秘境')
    plan.progress_at = progress
    assert plan.decide(Scene(player=(922, 449), enemy=(x, 524), cue=cue), 31).move == (-1, 1, 510)


@pytest.mark.parametrize('color,side', [('black', -1), ('white', 1)])
def test_yin_yang_blocked_return_detours_below_the_healing_puppet(color, side):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step = color, 4
    blocked = Scene(player=(480+110*side, 390), cue=color)
    assert plan.decide(blocked, 81).move == (side, 0, 801)
    assert plan.decide(blocked, 82.1).move == (side, 1, 1301)
    below = Scene(player=(480+352*side, 482), cue=color)
    assert plan.decide(below, 83.8).move[:2] == (0, -1)
    assert not plan.decide(blocked, 85).move


@pytest.mark.parametrize('x,t', [(288, 82), (370, 86)])
def test_yin_yang_can_keep_crossing_if_already_moving_or_last_step_expired(x, t):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step = 'black', 4
    assert plan.decide(Scene(player=(370, 390), cue='black'), 81).move
    assert plan.decide(Scene(player=(x, 390), cue='black'), t).move[:2] == (-1, 0)


@pytest.mark.parametrize('color,side', [('black', -1), ('white', 1)])
def test_yin_yang_detours_on_first_retry_when_a_puppet_blocks_midfield(color, side):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step = color, 6
    knocked_back = Scene(player=(480-436*side, 394), cue=color)
    assert plan.decide(knocked_back, 42.86).move == (side, 0, 1450)
    blocked = Scene(player=(480-148*side, 392), enemy=(480+48*side, 396), cue=color)
    assert plan.decide(blocked, 44.67).move == (side, 1, 1550)
    below = Scene(player=(480+35*side, 482), cue=color)
    assert plan.decide(below, 46.5).move == (side, 0, 1026)


@pytest.mark.parametrize('player,enemy,cue', [
    (332, None, 'white'), (332, (302, 392), 'white'), (332, (350, 392), 'white'),
    (332, (700, 392), 'white'), (332, (528, 456), 'white'), (432, (528, 392), 'white'),
    (332, (528, 392), None),
])
def test_yin_yang_first_retry_needs_a_clear_obstacle(player, enemy, cue):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = 'white', 4, 42.86
    scene = Scene(player=(player, 392), enemy=enemy, cue=cue)
    assert plan.decide(scene, 44.67).move[:2] == (1, 0)


@pytest.mark.parametrize('color_at,escape,progress', [(44, 0, 0), (41, 0, 0), (43, 44.5, 0), (43, 0, 42)])
def test_yin_yang_first_detour_needs_a_full_move_without_hits_or_substitution(color_at, escape, progress):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = 'white', 4, color_at
    plan.last_escape, plan.progress_at = escape, progress
    blocked = Scene(player=(332, 392), enemy=(528, 396), cue='white')
    assert plan.decide(blocked, 44.67).move == (1, 0, 1400)


def test_yin_yang_can_find_the_player_under_the_ultimate_button():
    screen = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(screen, (740, 480), (52, 16), 0, 0, 180, (231, 194, 29), 6)
    player = observe(screen, blank(), '阴阳秘境').player
    assert player and abs(player[0]-740) < 8 and abs(player[1]-480) < 8


def test_yin_yang_recovers_a_dim_ring_behind_the_joystick_only_on_black():
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (158, 394), (44, 16), 0, 0, 360, (94, 216, 125), 7)
    cv2.circle(hsv, (162, 412), 26, (30, 45, 206), -1)

    def locate(hue):
        hsv[116:129, 281:600] = hue, 166, 213
        screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
        return observe(screen, blank(), '阴阳秘境').player

    assert locate(22) is None
    x, y = locate(67)
    assert abs(x-158) < 6 and abs(y-394) < 6
    hsv[320:480, 155:270] = 0
    assert locate(67) is None


@pytest.mark.parametrize('banner, hue, arc, expected_x', [
    (67, 111, 'bright', 98),
    (67, 93, 'bright', 250),
    (67, 111, 'dim', 250),
    (67, 111, None, 250),
    (22, 111, 'bright', 250),
])
def test_yin_yang_rechecks_the_black_circle_when_a_blue_flash_mimics_displacement(
        banner, hue, arc, expected_x):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[116:129, 281:600] = banner, 166, 213
    if arc:
        cv2.ellipse(hsv, (98, 382), (44, 16), 0, 0, 360, (94, 216, 125), 7)
    if arc == 'bright':
        cv2.ellipse(hsv, (98, 382), (44, 16), 0, 120, 174, (94, 216, 214), 4)
    cv2.ellipse(hsv, (250, 362), (44, 16), 0, 0, 360, (hue, 165, 246), 8)
    scene = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '阴阳秘境')
    assert scene.player and abs(scene.player[0] - expected_x) < 6


def test_yin_yang_blue_skill_flash_above_circle_is_not_a_knockback():
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (406, 320), (44, 16), 0, 0, 360, (111, 165, 246), 8)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    assert observe(screen, blank(), '阴阳秘境').player is None
    cv2.ellipse(hsv, (132, 309), (44, 16), 0, 0, 360, (93, 206, 222), 6)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    x, y = observe(screen, blank(), '阴阳秘境').player
    assert abs(x-132) < 8 and abs(y-309) < 8


def test_partial_ring_outside_right_controls_is_specific_to_yin_yang():
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[246:, 910:959] = PATCHES['right_edge']
    player = observe(screen, blank(), '阴阳秘境').player
    assert player and player[0] > 910 and 365 < player[1] < 395
    assert observe(screen, blank(), '雷霆秘境').player is None


@pytest.mark.parametrize('scale', [1, .62])
def test_arrows_still_have_one_direction_when_the_animation_dims(scale):
    screen = np.zeros((540, 960, 3), np.uint8)

    def direction():
        return observe(screen, blank(), '罡体秘境').arrow

    arrow = cv2.convertScaleAbs(PATCHES['arrow'], alpha=scale)
    screen[240:300, 815:865] = arrow
    assert direction() == 1
    screen[240:300, 24:74] = cv2.flip(PATCHES['arrow'], 1)
    assert direction() is None
    screen[:, 815:] = 0
    assert direction() == -1


def test_arrow_rejects_fire_without_a_tip_and_streaks_across_the_center():
    screen = np.zeros((540, 960, 3), np.uint8)
    patch = screen[240:300, 815:865]
    patch[24:53, 9:36] = (5, 108, 216)
    assert observe(screen, blank(), '烈炎秘境').arrow is None
    patch[32:36, 36:41] = (5, 108, 216)
    assert observe(screen, blank(), '烈炎秘境').arrow is None
    patch[:] = PATCHES['arrow']
    patch[27:41:3, 15:36] = (2, 51, 100)
    assert observe(screen, blank(), '落岩秘境').arrow is None
    patch[:] = cv2.convertScaleAbs(PATCHES['arrow'], alpha=.25)
    assert observe(screen, blank(), '落岩秘境').arrow is None


def test_arrow_requires_agreement_on_side_and_no_recent_hit():
    s = Strategy('罡体秘境')
    s.decide(Scene(enemy=(60, 390), bars=9), 2)
    s.decide(Scene(arrow=-1, bars=9), 3)
    assert '箭头' in s.decide(Scene(arrow=-1, bars=8), 4).reason
    assert '箭头' not in s.decide(Scene(arrow=-1, bars=8), 7).reason


def test_icy_floor_does_not_hide_player_or_mirror_the_scroll_position():
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[316:401, :315] = PATCHES['ice']
    seen = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '罡体秘境')
    assert seen.player and seen.player[0] < 80
    assert seen.pickup and 235 < seen.pickup[0] < 270 and 390 < seen.pickup[1] < 416
    strategy = Strategy('罡体秘境')
    assert strategy.decide(seen, 5).move[:2] == (1, 1)
    assert '掉落' not in strategy.decide(seen, 6).reason
    strategy.progress_at = 11
    assert '掉落' not in strategy.decide(seen, 12).reason


@pytest.mark.parametrize('center', [(80, 380), (324, 400), (393, 298)])
def test_ice_detects_pale_elliptical_feet_across_the_arena(center):
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, center, (43, 16), 0, 0, 360, (96, 154, 252), 7)
    seen = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '罡体秘境')
    assert seen.player and max(abs(i-j) for i, j in zip(seen.player, center)) <= 3


@pytest.mark.parametrize('decoy', [
    '墙边', '亮光', '实心', '缺左弧', '缺右弧', '缺下弧', '底座', '没轮廓', '蓝光横扫', '半边', '暴击数字',
])
def test_ice_rejects_faded_ring_decoys(decoy):
    from naruto_daily.secret_realm.vision import _ice_faded_ring

    hsv = np.zeros((540, 960, 3), np.uint8)
    color = (96, 151, 251)
    point = (380, 395)
    cv2.ellipse(hsv, point, (43, 16), 0, 0, 360, color, 7)
    assert _ice_faded_ring(hsv, point, None) == point
    if decoy == '亮光':
        hsv[333:372, 344:417] = 244
    if decoy == '实心':
        hsv[386:405, 353:408] = color
    if decoy == '缺左弧':
        hsv[:, :365] = 0
    if decoy == '缺右弧':
        hsv[:, 395:] = 0
    if decoy == '缺下弧':
        hsv[398:, 361:400] = 0
    if decoy == '蓝光横扫':
        hsv[:395] = 0
    if decoy == '半边':
        hsv[:395, :360] = 0
    if decoy == '暴击数字':
        hsv[339:358, 344:386] = (21, 200, 244)
    if decoy == '底座':
        hsv[421:433, 353:408] = color
    candidate = None if decoy == '没轮廓' else point
    barrier = (450, 400) if decoy == '墙边' else None
    assert _ice_faded_ring(hsv, candidate, barrier) is None


def test_ice_barrier_edge_is_not_a_player_but_a_complete_foot_ring_is():
    hsv = np.zeros((270, 480, 3), np.uint8)
    arc = (102, 200, 249)
    cv2.ellipse(hsv, (185, 190), (22, 8), 0, 321, 420, arc, 4)
    assert _ring(hsv, True, icy=True) is not None
    assert _ring(hsv, True, icy=True, barrier=(460, 400)) is None
    cv2.ellipse(hsv, (185, 190), (22, 8), 0, 0, 360, arc, 4)
    x, y = _ring(hsv, True, icy=True, barrier=(460, 400))
    assert abs(x-370) < 5 and abs(y-380) < 5


@pytest.mark.parametrize('age,y,hp,move,live,now,dy', [
    (1.28, 444, 100, False, None, 4.7, -1),
    (1.42, 442, 100, False, None, 4.8, -1),
    (1.59, 420, 100, False, None, 5.8, -1),
    (1.61, 444, 100, False, None, 4.7, 1),
    (1.28, 419, 100, False, None, 4.7, 1),
    (1.28, 444, 98, False, None, 4.7, 1),
    (1.28, 444, None, False, None, 4.7, 1),
    (1.28, 444, 100, True, None, 4.7, 1),
    (1.28, 444, 100, False, (250, 310), 4.7, 1),
    (1.28, 444, 100, False, None, 6, 1),
])
def test_first_needle_uses_recent_lower_lane_only_until_moving_or_taking_damage(age, y, hp, move, live, now, dy):
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    plan.decide(Scene(player=(308, y), enemy=(388, y), hp=100), now-age)
    if move:
        plan.last_move = now-.5
    cue = Scene(cue='needle', player=live, hp=hp)
    assert plan.decide(cue, now).move == (0, dy, 485)
    assert plan.last_dodge == now
    assert plan.position_at == (now if live else now-age)
    assert '雷针' not in plan.decide(cue, now+.3).reason


def test_thunder_sees_the_horizontal_discharge_before_the_bolt():
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[386:434, 10:830] = (7, 166, 151)
    scene = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '雷霆秘境')
    assert scene.danger == pytest.approx(410, abs=3)
    hsv[:, 245:] = 0
    assert observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '雷霆秘境').danger is None



@pytest.mark.parametrize('extra', ['满屏', '两条', '红色背景'])
def test_thunder_rejects_red_skill_effects(extra):
    hsv = np.zeros((540, 960, 3), np.uint8)
    color = (6, 188, 156)
    hsv[390:430, 200:700] = color
    if extra == '满屏':
        hsv[220:430] = color
    elif extra == '两条':
        hsv[242:270, 70:590] = color
    else:
        hsv[220:400, 260:466] = color
    assert observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '雷霆秘境').danger is None


@pytest.mark.parametrize('age,move,hp,progress,cue,step', [
    (.3, False, 40, 1, None, -1), (.3, False, 90, 4, None, -1),
    (.3, False, 90, 1, None, 0), (.8, False, 40, 4, None, 0),
    (.2, True, 40, 3, None, 0), (.2, False, 40, 3, 'weak', 0),
])
def test_thunder_dodges_a_lane_only_from_fresh_feet(age, move, hp, progress, cue, step):
    plan = Strategy('雷霆秘境')
    for t in (30, 31, 32):
        plan.decide(Scene(hp=hp, player=(350, 413), enemy=(395, 412)), t)
    plan.progress_at = 32+age-progress
    if move:
        plan.last_move = 32.05
    cmd = plan.decide(Scene(danger=412, hp=hp, cue=cue), 32+age)
    assert (cmd.move[1] if cmd.move else 0) == step


@pytest.mark.parametrize('hp,age,row,vertical,escaped,step', [
    (33, 1.22, 396, False, False, True),
    (50, .78, 396, False, False, True),
    (51, 1.22, 396, False, False, False),
    (33, 1.42, 396, False, False, False),
    (33, 1.22, 320, False, False, False),
    (33, 1.22, 396, True, False, False),
    (33, 1.22, 396, False, True, False),
])
def test_thunder_reuses_the_row_of_a_recent_horizontal_chase_at_half_health(
        hp, age, row, vertical, escaped, step):
    plan = Strategy('雷霆秘境')
    plan.health.extend((hp, hp))
    chase = Scene(hp=hp, player=(634, 398), enemy=(260, 318 if vertical else 398))
    assert bool(plan.decide(chase, 87.1).move[1]) == vertical
    if escaped:
        plan.last_escape = 87.3
    warning = Scene(hp=hp, danger=row)
    command = plan.decide(warning, 87.1+age)
    assert (command.move == (0, -1, 565)) == step
    if step:
        assert not plan.decide(warning, 87.1+age+.4).move


def test_thunder_uses_new_feet_and_prioritizes_substitution_after_a_chase():
    plan = Strategy('雷霆秘境')
    plan.health.extend((24, 24))
    plan.progress_at = 94.
    chase = Scene(hp=24, player=(114, 368), enemy=(302, 394))
    assert plan.decide(chase, 102).move == (1, 0, 294)
    assert not plan.decide(Scene(hp=24, player=(152, 290), danger=395), 102.65).move
    hit = Scene(hp=18, danger=395, substitute=True)
    assert plan.decide(hit, 102.8).keys == ('替身',)


@pytest.mark.parametrize('feet,row,dy', [(412, 412, -1), (311, 312, 1), (391, 364, 1), (304, 330, -1)])
def test_thunder_lane_step_does_not_delay_substitute(feet, row, dy):
    plan = Strategy('雷霆秘境')
    for t in (30, 31, 32):
        plan.decide(Scene(hp=30), t)
    plan.progress_at = 33.
    cmd = plan.decide(Scene(hp=30, player=(301, feet), danger=row), 34.)
    assert cmd.move == (0, dy, 565)
    plan.decide(Scene(hp=24), 35.3)
    assert plan.decide(Scene(hp=24, substitute=True), 35.5).keys == ('替身',)


@pytest.mark.parametrize('player,enemy,row', [
    ((730, 322), (584, 412), 409), ((800, 296), (630, 374), 372), ((358, 445), (810, 340), 341),
])
def test_thunder_does_not_chase_back_into_a_fading_discharge(player, enemy, row):
    plan = Strategy('雷霆秘境')
    plan.progress_at = 76.
    warning = Scene(player=player, enemy=enemy, danger=row)
    assert plan.decide(warning, 87.3).keys == ('一技能', '二技能', '普攻')
    clear = Scene(player=player, enemy=enemy)
    assert plan.decide(clear, 89.3).move is None
    assert plan.decide(clear, 89.6).move


def test_thunder_can_keep_chasing_in_a_different_lane_or_when_boss_is_weak():
    plan = Strategy('雷霆秘境')
    scene = Scene(player=(730, 322), enemy=(548, 412), danger=409, cue='weak')
    assert plan.decide(scene, 87).move
    assert plan.decide(Scene(player=(730, 322), enemy=(548, 250)), 88.6).move


@pytest.mark.parametrize('x,y,side', [
    (900, 514, 1), (78, 530, -1), (200, 510, -1), (760, 510, 1),
    (900, 509, 0), (201, 530, 0), (759, 530, 0),
])
def test_thunder_closes_on_a_confirmed_lower_corner_when_feet_are_hidden(x, y, side):
    plan = Strategy('雷霆秘境')
    plan.progress_at = 82
    scene = Scene(enemy=(x, y))
    assert plan.decide(scene, 94.4).move is None
    assert plan.decide(scene, 94.62).move == ((side, 1, 1050) if side else None)
    assert plan.decide(scene, 95.92).move is None


@pytest.mark.parametrize('state', [
    {'progress_at': 0}, {'progress_at': 89}, {'last_move': 91}, {'last_escape': 91},
    {'position_at': 94.6}, {'under_attack_until': 95.5}, {'last_lightning_lane': (93, 477)},
])
def test_thunder_does_not_rush_a_corner_after_a_hit_move_or_warning(state):
    plan = Strategy('雷霆秘境')
    plan.progress_at = 82
    scene = Scene(enemy=(900, 514))
    plan.decide(scene, 94.8)
    for key, value in state.items():
        setattr(plan, key, value)
    assert plan.decide(scene, 95).move != (1, 1, 1050)


@pytest.mark.parametrize('now,change', [
    (95.4, {}), (95, {'enemy': (809, 520)}), (95, {'enemy': (78, 530)}),
    (95, {'danger': 495}), (95, {'cue': 'countdown'}), (95, {'arrow': -1}),
])
def test_thunder_requires_two_recent_matches_and_a_clear_path(now, change):
    plan = Strategy('雷霆秘境')
    plan.progress_at = 82
    plan.decide(Scene(enemy=(900, 514)), 94.8)
    scene = Scene(**({'enemy': (900, 514)} | change))
    assert plan.decide(scene, now).move is None


def test_thunder_corner_chase_yields_to_substitute_and_imminent_strikes():
    plan = Strategy('雷霆秘境')
    plan.progress_at = 82
    enemy = (900, 514)
    for t in (94.2, 94.5, 94.8):
        plan.decide(Scene(hp=77, enemy=enemy, cue='countdown'), t)
    hit = Scene(hp=70, substitute=True, enemy=enemy)
    assert plan.decide(hit, 95).keys == ('替身',)
    plan.decide(Scene(enemy=enemy, cue='countdown'), 99.8)
    assert plan.decide(Scene(enemy=enemy, cue='lightning'), 100).move[0] == 0


@pytest.mark.parametrize('x,y,last_seen,side', [
    (58, 410, 4, -1), (898, 372, 4, 1), (90, 470, 4, -1),
    (58, 410, 3, 0), (91, 410, 4, 0), (58, 471, 4, 0), (58, 319, 4, 0),
])
def test_thunder_crosses_when_only_the_far_side_boss_is_still_visible(x, y, last_seen, side):
    plan = Strategy('雷霆秘境')
    plan.progress_at, plan.position_at = 82, 95-last_seen
    edge = Scene(enemy=(x, y))
    assert plan.decide(edge, 94.8).move is None
    assert plan.decide(edge, 95).move == ((side, 0, 1280) if side else None)


def test_lightning_escapes_the_first_heavy_hit_before_a_long_chase():
    plan = Strategy('雷霆秘境')
    for t in (28, 29, 30):
        plan.decide(Scene(hp=77, bars=10), t)
    plan.progress_at = 29.9
    hit = Scene(hp=72, substitute=True, player=(261, 479))
    assert plan.decide(hit, 37.1).keys == ('替身',)
    assert '替身' not in plan.decide(hit, 37.3).keys
    assert '替身' not in plan.decide(Scene(hp=65, substitute=True), 37.9).keys


@pytest.mark.parametrize('hp,ready,progress,cue', [
    (73, True, 10, None), (72, False, 10, None), (72, True, 0, None),
    (72, True, 16, None), (None, True, 10, None), (72, True, 10, 'lightning'),
    (72, True, 10, 'needle'),
])
def test_lightning_preserves_substitute_during_progress_or_a_warning(hp, ready, progress, cue):
    plan = Strategy('雷霆秘境')
    for t in (6, 7, 8):
        plan.decide(Scene(hp=77, bars=10), t)
    plan.progress_at = progress
    scene = Scene(hp=hp, substitute=ready, cue=cue, player=(261, 479))
    assert '替身' not in plan.decide(scene, 20).keys


@pytest.mark.parametrize('x,y', [(817, 493), (881, 499)])
def test_lightning_uses_the_pale_arc_under_attack_to_leave_the_corner(x, y):
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (x, y), (49, 16), 0, 0, 180, (92, 145, 194), 6)
    cv2.ellipse(hsv, (332, 460), (52, 18), 0, 0, 360, (5, 205, 240), -1)
    cv2.ellipse(hsv, (332, 460), (26, 9), 0, 0, 360, (20, 155, 245), -1)
    scene = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '雷霆秘境')
    assert scene.player == pytest.approx((x, y), abs=3)
    assert scene.enemy == pytest.approx((332, 460), abs=3)
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    assert plan.decide(scene, 81.86).move == (-1, 0, 915)


@pytest.mark.parametrize('shape', ['横线', '电光', '半截', '实心', '暗光', '按钮以外'])
def test_lightning_requires_a_clear_lower_arc_under_attack(shape):
    from naruto_daily.secret_realm.vision import _lightning_at_attack

    hsv = np.zeros((540, 960, 3), np.uint8)
    color = (92, 145, 194)
    if shape == '横线':
        hsv[501:507, 753:] = color
    else:
        center = (676, 493) if shape == '按钮以外' else (832, 493)
        tint = {'电光': (106, 180, 225), '暗光': (92, 99, 170)}.get(shape, color)
        cv2.ellipse(hsv, center, (49, 16), 0, 0, 104 if shape == '半截' else 180, tint, 6)
        if shape == '实心':
            hsv[490:499, 816:848] = color
    assert _lightning_at_attack(hsv) is None


def test_lightning_finds_a_ring_below_the_buttons_but_ignores_an_electric_arc():
    def player(color):
        screen = np.zeros((540, 960, 3), np.uint8)
        cv2.ellipse(screen, (873, 495), (53, 15), 0, 0, 180, color, 7)
        return observe(screen, blank(), '雷霆秘境').player
    assert player((243, 151, 25)) is None
    p = player((238, 203, 31))
    assert p and abs(p[0]-873) < 9 and abs(p[1]-495) < 9


@pytest.mark.parametrize('player_y,boss_y', [(458, 452), (495, 396), (508, 450)])
def test_lightning_follows_the_boss_behind_attack_button(player_y, boss_y):
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (584, player_y), (51, 16), 0, 0, 360, (93, 200, 243), 6)
    cv2.ellipse(hsv, (932, boss_y), (48, 19), 0, 0, 360, (4, 200, 235), -1)
    cv2.ellipse(hsv, (932, boss_y), (19, 7), 0, 0, 360, (24, 151, 254), -1)
    hsv[boss_y-145:boss_y-40, 913:936] = (119, 170, 187)
    hsv[boss_y-24:boss_y+24, 862:904] = 0

    def see():
        return observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '雷霆秘境')

    assert see().enemy is None  # 没有首领血条
    hsv[495:503, 186:535] = (7, 208, 202)
    scene = see()
    assert scene.player and scene.enemy == pytest.approx((932, boss_y), abs=3)
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    assert plan.decide(scene, 38).move[0] == 1
    hsv[boss_y-145:boss_y-40, 913:936] = 0
    assert see().enemy is None


@pytest.mark.parametrize('player, visible', [
    ((334, 432), True), ((528, 430), True), ((598, 398), True),
    ((344, 310), False), ((668, 400), False),
])
def test_thunder_can_find_a_downed_boss_below_attack_only_from_a_distance(player, visible):
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, player, (51, 16), 0, 0, 360, (93, 200, 243), 6)
    cv2.ellipse(hsv, (889, 491), (57, 20), 0, 0, 360, (4, 210, 204), -1)
    cv2.ellipse(hsv, (889, 491), (29, 10), 0, 0, 360, (20, 145, 248), -1)
    cv2.circle(hsv, (857, 443), 51, (0, 0, 5), -1)

    def see():
        return observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '雷霆秘境')

    assert see().enemy is None
    hsv[495:503, 186:535] = (7, 208, 202)
    scene = see()
    assert scene.player and bool(scene.enemy) == visible
    if visible:
        assert scene.enemy == pytest.approx((889, 491), abs=12)
        plan = Strategy('雷霆秘境')
        plan.progress_at = 88
        assert plan.decide(scene, 113).move[:2] == (1, 1)


@pytest.mark.parametrize('shape', ['no_red', 'no_core', 'thin', 'solid', 'high', 'wide'])
def test_thunder_ignores_button_glow_and_ground_warnings_below_attack(shape):
    from naruto_daily.secret_realm.vision import _lightning_boss_below_attack

    hsv = np.zeros((540, 960, 3), np.uint8)
    y = 470 if shape == 'high' else 502
    red = (5, 191, 220)
    if shape == 'solid':
        hsv[483:521, 820:927] = red
    elif shape != 'no_red':
        axes = (92 if shape == 'wide' else 54, 7 if shape == 'thin' else 18)
        cv2.ellipse(hsv, (875, y), axes, 0, 0, 360, red, -1)
    if shape != 'no_core':
        cv2.ellipse(hsv, (875, y), (19, 6), 0, 0, 360, (21, 131, 237), -1)
    assert _lightning_boss_below_attack(hsv) is None


def test_lightning_follows_a_clipped_red_ring_only_in_its_own_lane():
    from naruto_daily.secret_realm.vision import _lightning_edge_boss

    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (974, 331), (48, 20), 0, 0, 360, (5, 168, 207), -1)
    hsv[214:304, 944:954] = (119, 137, 224)
    cv2.ellipse(hsv, (251, 338), (51, 16), 0, 0, 360, (93, 200, 240), 6)

    def see():
        return observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '雷霆秘境')

    assert see().enemy is None
    hsv[495:503, 186:535] = (7, 208, 202)
    scene = see()
    assert scene.enemy == pytest.approx((959, 331), abs=2)
    assert Strategy('雷霆秘境').decide(scene, 86.27).move == (1, 0, 915)
    assert _lightning_edge_boss(hsv, (251, 422)) is None
    assert _lightning_edge_boss(hsv) is None
    assert _lightning_edge_boss(np.roll(hsv, -6, axis=1), (251, 338)) is None
    hsv[256:304, 944:954] = 0
    hsv[177:214, 944:954] = (119, 137, 224)
    assert _lightning_edge_boss(hsv, (251, 338)) is None


def test_lightning_reacquires_the_red_arc_between_substitute_and_first_skill():
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (301, 419), (51, 16), 0, 0, 360, (93, 200, 243), 6)
    cv2.ellipse(hsv, (670, 450), (45, 18), 0, 0, 360, (4, 200, 235), -1)
    cv2.ellipse(hsv, (670, 450), (20, 7), 0, 0, 360, (23, 151, 254), -1)
    cv2.circle(hsv, (650, 482), 42, (0, 0, 30), -1)
    cv2.circle(hsv, (750, 480), 42, (0, 0, 30), -1)
    hsv[301:424, 658:691] = (116, 170, 187)

    def see():
        return observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '雷霆秘境')

    assert see().enemy is None
    hsv[495:503, 186:535] = (7, 208, 202)
    scene = see()
    assert scene.player and scene.enemy == pytest.approx((670, 450), abs=5)
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    assert plan.decide(scene, 40).move[0] == 1
    hsv[368:425, 658:691] = 0
    assert see().enemy is None


@pytest.mark.parametrize('hue, height', [(3, 20), (21, 20), (3, 6), (3, 35)])
def test_lightning_rejects_skill_glow_and_clothes_at_the_right_edge(hue, height):
    from naruto_daily.secret_realm.vision import _lightning_edge_boss
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[270:378, 910:940] = (107, 132, 205)
    cv2.ellipse(hsv, (930, 408), (40, height), 0, 0, 360, (hue, 190, 226), -1)
    if height != 20:
        hsv[406:411, 925:940] = (26, 165, 232)
    assert _lightning_edge_boss(hsv) is None


def test_ice_prefers_a_real_ring_behind_the_buttons_to_barrier_glare():
    from naruto_daily.secret_realm.vision import _saturated_ring
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[316:395, 390:532] = (99, 140, 252)
    cv2.ellipse(hsv, (461, 400), (52, 17), 0, 0, 360, (92, 202, 255), 7)
    assert _saturated_ring(hsv, (460, 394), (461, 400)) is None
    assert _saturated_ring(hsv, (895, 250)) is None
    cv2.ellipse(hsv, (898, 385), (52, 17), 0, 0, 360, (93, 220, 253), 6)
    p = _saturated_ring(hsv, (460, 394), (461, 400))
    assert p and abs(p[0]-898) < 9 and abs(p[1]-385) < 9


@pytest.mark.parametrize('y,gold,dark,found', [
    (286, True, True, False),
    (286, True, False, True),
    (286, False, True, True),
    (405, True, True, True),
])
def test_ice_glow_below_large_damage_text_is_not_a_ring(y, gold, dark, found):
    hsv = np.full((540, 960, 3), (100, 40, 150), np.uint8)
    if dark:
        hsv[y-58:y-17, 425:515] = (0, 0, 15)
    if gold:
        hsv[y-50:y-28, 447:493] = (25, 225, 245)
    cv2.ellipse(hsv, (470, y), (52, 17), 0, 0, 360, (92, 210, 250), 6)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    p = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '罡体秘境').player
    assert (p is not None) == found


def test_ice_damage_text_does_not_hide_another_player_ring():
    from naruto_daily.secret_realm.vision import _saturated_ring
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[237:267, 450:500] = (21, 208, 245)
    cv2.ellipse(hsv, (475, 290), (52, 17), 0, 0, 360, (91, 202, 254), 8)
    cv2.ellipse(hsv, (620, 425), (49, 16), 0, 0, 360, (91, 202, 254), 4)
    assert _saturated_ring(hsv, None)[0] == 475
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    player = observe(screen, blank(), '罡体秘境').player
    assert player and abs(player[0]-620) < 6 and abs(player[1]-425) < 6


@pytest.mark.parametrize('text, wide, visible', [(True, False, False), (False, False, True), (True, True, True)])
def test_ice_rechecks_a_short_arc_cut_out_of_a_barrier_by_damage_numbers(text, wide, visible):
    from naruto_daily.secret_realm.vision import _saturated_ring
    hsv = np.full((540, 960, 3), (100, 40, 150), np.uint8)
    if text:
        hsv[292:318, 453:497] = (0, 0, 4)
        hsv[299:312, 459:491] = (22, 232, 230)
    if wide:
        cv2.ellipse(hsv, (470, 338), (48, 15), 0, 0, 180, (92, 223, 240), 5)
    else:
        hsv[339:351, 455:485] = (92, 223, 240)
    point = (470, 338)
    assert (_saturated_ring(hsv, point, icy=True) is not None) == visible
    assert _saturated_ring(hsv, point) is not None


def test_rock_blue_bottle_is_not_a_player_and_can_be_picked_up():
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[343:489, :155] = PATCHES['blue_bottle']
    def scene():
        return observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '落岩秘境')
    assert scene().player is None
    cv2.ellipse(screen, (236, 410), (44, 15), 0, 0, 360, (255, 196, 18), 6)
    seen = scene()
    assert seen.player and abs(seen.player[0] - 236) < 10
    assert seen.pickup and abs(seen.pickup[0] - 59) < 6 and abs(seen.pickup[1] - 450) < 6
    assert Strategy('落岩秘境').decide(seen, 8).move[0] == -1
    screen[436:490, :155] = 0
    assert scene().pickup is None


@pytest.mark.parametrize('realm', ['落岩秘境', '烈炎秘境'])
def test_an_earlier_blue_thread_does_not_override_the_ring_at_the_feet(realm):
    screen = np.zeros((540, 960, 3), np.uint8)
    cv2.line(screen, (346, 302), (431, 319), (169, 146, 74), 5)
    cv2.ellipse(screen, (271, 411), (52, 16), 0, 0, 180, (239, 204, 33), 6)
    p = observe(screen, blank(), realm).player
    assert p and abs(p[0]-271) < 8 and abs(p[1]-411) < 8


def test_rock_tracks_the_bottom_arc_and_the_sliver_outside_the_buttons():
    screen = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(screen, (850, 518), (55, 13), 0, 0, 180, (230, 196, 45), 7)
    p = observe(screen, blank(), '落岩秘境').player
    assert p and abs(p[0]-850) < 8 and abs(p[1]-518) < 8
    screen[:] = 0
    screen[246:, 910:959] = PATCHES['right_edge']
    p = observe(screen, blank(), '落岩秘境').player
    assert p and p[0] > 900


def test_rock_prefers_an_unmasked_ring_across_the_skill_buttons_to_a_blue_flash():
    screen = np.zeros((540, 960, 3), np.uint8)
    cv2.rectangle(screen, (914, 411), (937, 425), (229, 79, 39), -1)
    assert observe(screen, blank(), '落岩秘境').player is None
    cv2.ellipse(screen, (697, 432), (54, 14), 0, 0, 360, (237, 205, 33), 5)
    p = observe(screen, blank(), '落岩秘境').player
    assert p and abs(p[0]-697) < 9 and abs(p[1]-432) < 9


@pytest.mark.parametrize('with_feet', [False, True])
def test_rock_rejects_the_narrow_lower_edge_of_a_statue_hit(with_feet):
    from naruto_daily.secret_realm.hud import _templates
    gray = blank()
    gray[331:379, 345:377] = _templates()['stone']
    hsv = np.zeros((540, 960, 3), np.uint8)
    # 石像胸前的蓝光上宽下窄，比脚下露出的半圈更亮。
    hsv[330:340, 321:401] = (92, 211, 238)
    hsv[334:361, 354:369] = (92, 211, 238)
    if with_feet:
        cv2.ellipse(hsv, (262, 450), (48, 14), 0, 0, 180, (92, 215, 234), 3)
    seen = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), gray, '落岩秘境')
    assert seen.statues == ((361, 440),)
    if with_feet:
        assert seen.player == pytest.approx((262, 450), abs=5)
    else:
        assert seen.player is None


@pytest.mark.parametrize('row, hue, visible', [(272, 92, False), (316, 92, True), (356, 99, True)])
def test_rock_distinguishes_airborne_skill_glow_from_the_upper_lane(row, hue, visible):
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (513, row), (48, 14), 0, 0, 360, (hue, 215, 234), 6)
    seen = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '落岩秘境')
    if visible:
        assert seen.player == pytest.approx((513, row), abs=5)
    else:
        assert seen.player is None


@pytest.mark.parametrize('feet', [False, True])
def test_rock_rechecks_a_high_blue_flash_even_with_the_boss_visible(feet):
    from naruto_daily.secret_realm.hud import _templates

    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (170, 250), (51, 16), 0, 0, 360, (92, 215, 234), 7)
    if feet:
        cv2.ellipse(hsv, (271, 339), (54, 19), 0, 0, 360, (93, 164, 226), 4)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    mask = _templates()['rock_mask']
    h, w = mask.shape
    screen[250:250+h, 430:430+w] = mask[:, :, None]
    scene = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '落岩秘境')
    assert scene.enemy
    if feet:
        assert scene.player == pytest.approx((271, 339), abs=5)
    else:
        assert scene.player is None


def test_rock_prefers_a_clear_lower_ring_to_a_wide_skill_ray():
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.line(hsv, (14, 304), (101, 322), (92, 161, 221), 8)
    cv2.ellipse(hsv, (270, 440), (48, 14), 0, 0, 180, (92, 224, 238), 3)
    seen = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '落岩秘境')
    assert seen.player == pytest.approx((270, 440), abs=5)


def test_rock_does_not_chase_a_bottle_base_when_the_joystick_hides_the_label():
    screen = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(screen, (230, 454), (44, 15), 0, 0, 360, (233, 72, 12), 6)
    mini = cv2.cvtColor(cv2.resize(screen, (480, 270)), cv2.COLOR_BGR2HSV)
    assert _ring(mini, True)
    assert observe(screen, blank(), '落岩秘境').player is None
    cv2.ellipse(screen, (686, 436), (54, 18), 0, 0, 360, (237, 205, 33), 7)
    p = observe(screen, blank(), '落岩秘境').player
    assert p and abs(p[0]-686) < 9 and abs(p[1]-436) < 10


@pytest.mark.parametrize('realm', ['毒风秘境', '落岩秘境', '雷霆秘境'])
def test_enemy_search_ignores_orange_clothes_and_finds_the_other_ring(realm):
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (310, 342), (46, 17), 0, 0, 360, (10, 186, 238), -1)
    cv2.ellipse(hsv, (310, 342), (27, 11), 0, 0, 360, (13, 122, 235), -1)
    assert _ring(hsv[::2, ::2], False)
    assert observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), realm).enemy is None
    cv2.ellipse(hsv, (608, 412), (46, 17), 0, 0, 360, (3, 185, 213), -1)
    cv2.ellipse(hsv, (608, 412), (27, 11), 0, 0, 360, (21, 130, 232), -1)
    x, y = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), realm).enemy
    assert abs(x-608) < 8 and abs(y-412) < 6


def test_lightning_keeps_a_ring_with_only_a_thin_red_rim_in_the_flash():
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (310, 342), (46, 17), 0, 0, 360, (3, 185, 226), -1)
    cv2.ellipse(hsv, (310, 342), (40, 11), 0, 0, 360, (13, 122, 235), -1)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    assert observe(screen, blank(), '雷霆秘境').enemy == pytest.approx((310, 342), abs=5)
    assert observe(screen, blank(), '毒风秘境').enemy is None


def test_rock_recovers_boss_when_a_pillar_covers_the_center_of_the_red_ring():
    screen = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(screen, (78, 446), (56, 21), 0, 0, 360, (13, 34, 153), -1)
    cv2.rectangle(screen, (56, 379), (100, 450), (38, 51, 68), -1)
    cv2.rectangle(screen, (57, 451), (98, 458), (48, 145, 231), -1)
    assert observe(screen, blank(), '落岩秘境').enemy is None
    cv2.ellipse(screen, (78, 362), (37, 17), 0, 0, 360, (192, 191, 204), -1)
    assert observe(screen, blank(), '烈炎秘境').enemy is None
    boss = observe(screen, blank(), '落岩秘境').enemy
    assert boss and abs(boss[0]-78) < 5 and abs(boss[1]-446) < 5
    screen[423:469, 15:49] = 0
    assert observe(screen, blank(), '落岩秘境').enemy is None


@pytest.mark.parametrize('x', [105, 864])
def test_rock_uses_visible_mask_when_controls_hide_the_ring(x):
    from naruto_daily.secret_realm.hud import _templates

    hsv = np.zeros((540, 960, 3), np.uint8)
    # 角色奥义的两束蓝光不能抢走另一侧清晰可见的首领。
    for point in ((334, 222), (417, 229)):
        cv2.circle(hsv, point, 15, (100, 125, 248), -1)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    mask = _templates()['rock_mask']
    h, w = mask.shape
    left, top = x - w//2, 266 - h//2
    screen[top:top+h, left:left+w] = (mask if x < 480 else cv2.flip(mask, 1))[:, :, None]
    gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    seen = observe(screen, gray, '落岩秘境')
    assert seen.enemy == (x, 445) and seen.cue is None
    assert observe(screen, gray, '水牢秘境').enemy is None


@pytest.mark.parametrize('x,top,flipped,occlusion,found', [
    (118, 253, False, 105, True), (30, 255, True, 105, True),
    (118, 253, False, 50, True), (118, 253, True, 50, True),
    (118, 253, False, 220, False), (209, 253, False, 50, False),
    (270, 253, False, 105, False), (118, 231, False, 105, False),
    (118, 253, True, 0, False),
])
def test_rock_checks_the_lower_mask_only_at_the_damage_bar(x, top, flipped, occlusion, found):
    from naruto_daily.secret_realm.hud import _templates, rock_mask_target

    mask = _templates()['rock_mask']
    h, w = mask.shape
    gray = blank()
    region = gray[top:top+h, x-w//2:x-w//2+w]
    region[:] = cv2.flip(mask, 1) if flipped else mask
    region[:10] = occlusion
    assert rock_mask_target(gray) == ((x, top+h//2+179) if found else None)


@pytest.mark.parametrize('covered_rows,found', [(3, True), (4, False)])
def test_rock_partly_covered_mask_needs_an_intact_lower_half(covered_rows, found):
    from naruto_daily.secret_realm.hud import _templates, rock_mask_target

    mask = _templates()['rock_mask']
    h, w = mask.shape
    gray = blank()
    region = gray[253:253+h, 107:107+w]
    region[:] = mask
    region[:10] = 100
    region[12:12+covered_rows, 3:19] = 40
    assert (rock_mask_target(gray) is not None) == found


@pytest.mark.parametrize('x,w,h,hue,second,found', [
    (17, 7, 18, 24, False, True), (17, 7, 18, 24, True, False),
    (11, 7, 18, 24, False, False), (17, 7, 18, 105, False, False),
    (17, 14, 18, 24, False, False), (17, 6, 8, 24, False, False),
])
def test_rock_checks_the_yellow_one_only_on_a_statue_frame(x, w, h, hue, second, found):
    from naruto_daily.secret_realm.hud import _templates

    hsv = np.zeros((540, 960, 3), np.uint8)
    key = hsv[462:494, 730:770]
    key[7:7+h, x:x+w] = (hue, 160, 235)
    if second:
        key[7:25, 28:33] = (hue, 160, 235)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    gray = blank()
    assert not observe(screen, gray, '落岩秘境').first_skill_soon
    gray[331:379, 393:425] = _templates()['stone']
    assert observe(screen, gray, '落岩秘境').first_skill_soon is found
    assert not observe(screen, gray, '水牢秘境').first_skill_soon


@pytest.mark.parametrize('flipped', [False, True])
def test_rock_uses_hands_only_below_the_damage_panel_when_it_covers_the_head(flipped):
    from naruto_daily.secret_realm.hud import _templates

    gray = blank()
    gray[245:265, 20:152] = 155
    hands = _templates()['stone_hands']
    gray[268:328, 128:192] = cv2.flip(hands, 1) if flipped else hands
    assert statue_targets(gray) == ((160, 352),)
    assert not statue_targets(np.roll(gray, 300, axis=1))


@pytest.mark.parametrize('flipped', [False, True])
def test_rock_finds_a_partly_covered_face_only_with_matching_hands_in_the_spawn_row(flipped):
    from naruto_daily.secret_realm.hud import _templates

    gray = blank()
    stone = _templates()['stone']
    face = stone[8:40, 7:25]
    hands = _templates()['stone_hands'][9:42]
    if flipped:
        face, hands = cv2.flip(face, 1), cv2.flip(hands, 1)
    gray[339:371, 255:273] = face
    assert not statue_targets(gray)
    gray.fill(0)
    gray[365:398, 232:296] = hands
    assert not statue_targets(gray)
    gray[339:371, 255:273] = face
    assert statue_targets(gray) == ((264, 440),)
    assert not statue_targets(np.roll(gray, -80, axis=0))
    # 右边完整的石像仍然优先，不能漏掉左边被柱子挡住的那座，也不能重复计数。
    gray[365:398, 502:566] = _templates()['stone_hands'][9:42]
    gray[331:379, 518:550] = stone
    assert statue_targets(gray) == ((534, 440), (264, 440))


def test_rock_finds_a_flashing_statue_between_two_decoys_only_in_the_spawn_row():
    from naruto_daily.secret_realm.hud import _templates

    gray = blank()
    # 只保留头和肩的白色轮廓，没有石纹。
    cv2.ellipse(gray, (261, 347), (9, 14), 0, 0, 360, 244, -1)
    shoulders = np.int32([(254, 356), (268, 356), (270, 362), (282, 365), (299, 384),
                          (299, 392), (278, 392), (278, 407), (245, 407), (245, 392),
                          (222, 392), (222, 384), (240, 365), (252, 362)])
    cv2.fillPoly(gray, [shoulders], 255)
    gray = np.roll(gray, 194, axis=1)
    assert not statue_targets(np.roll(gray, -80, axis=0))
    stone = _templates()['stone']
    for x in (185, 725):
        gray[331:379, x-16:x+16] = stone
    assert set(statue_targets(gray)) == {(185, 440), (455, 440), (725, 440)}


def test_rock_does_not_chase_a_solid_flash_or_floating_damage_text():
    gray = blank()
    cv2.circle(gray, (386, 383), 95, 255, -1)
    cv2.putText(gray, '3565032', (605, 380), cv2.FONT_HERSHEY_SIMPLEX, 2, 253, 6)
    assert not statue_targets(gray)


def test_rock_skill_glow_is_not_the_boss_while_stone_health_is_visible():
    from naruto_daily.secret_realm.hud import _templates

    hsv = np.zeros((540, 960, 3), np.uint8)
    for point in ((334, 222), (417, 229)):
        cv2.circle(hsv, point, 15, (100, 125, 248), -1)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    assert observe(screen, gray, '落岩秘境').enemy
    gray[8:28, 794:831] = _templates()['stone_label']
    seen = observe(screen, gray, '落岩秘境')
    assert seen.enemy is None and seen.cue is None
    # 真身已经现身的帧里，石像血条可能尚未消失。
    mask = _templates()['rock_mask']
    h, w = mask.shape
    gray[250:250+h, 100:100+w] = mask
    assert observe(screen, gray, '落岩秘境').enemy == (100+w//2, 250+h//2+179)


@pytest.mark.parametrize('side', [-1, 1])
def test_rock_does_not_backtrack_for_armor_when_pursuing_the_boss(side):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.arrow = side
    player = (480 - side*151, 416)
    behind = (player[0]-side*277, 450)
    gone = Scene(player=player, pickup=behind)
    assert '秘卷' not in plan.decide(gone, 38).reason
    back = Scene(player=player, enemy=(player[0]+side*300, 428), pickup=behind)
    assert plan.decide(back, 41).move[0] == side
    ahead = Scene(player=player, pickup=(player[0]+side*202, 450))
    assert '秘卷' in plan.decide(ahead, 44).reason


def test_rock_saves_armor_until_after_the_statue_and_escape():
    plan = Strategy('落岩秘境')
    statue = Scene(scroll=True, hp=82, statues=((289, 477),))
    for t in (71, 72, 73):
        assert '大招' in plan.decide(statue, t).keys
    # 石像短暂闪白，不能因此用掉霸体。受到重击时替身优先。
    assert '特殊秘卷' not in plan.decide(Scene(scroll=True, hp=82), 73.7).keys
    hit = Scene(scroll=True, hp=71, substitute=True)
    assert plan.decide(hit, 74).keys == ('替身',)
    assert plan.decide(Scene(scroll=True, enemy=(390, 401)), 78).keys == ('特殊秘卷',)


@pytest.mark.parametrize('age,seen,prompt,ready,banner,wait', [
    (18.58, 10.89, 22.84, True, True, True),   # 石像离开镜头十秒，横幅还在
    (18.56, 1.34, 23.39, True, False, True),   # 第二轮只看见变身提示
    (16.45, 1.34, 21.2, True, False, False),
    (20.5, 1.34, 23.8, True, False, False),
    (18.56, .3, 23.39, True, False, False),
    (18.56, 1.34, 20.9, True, False, False),
    (18.56, 1.34, 24, True, False, False),
    (18.56, 1.34, 23.39, False, False, False),
])
def test_rock_keeps_checking_for_the_first_hit_before_chasing_unseen_stones(
        age, seen, prompt, ready, banner, wait):
    plan = Strategy('落岩秘境')
    plan.stone_started, plan.stone_seen = 90-age, 90-seen
    plan.stone_prompt_at = 90-prompt
    if banner:
        plan.last_cue, plan.cue_at = 'statues', 89.8
    plan.rock_at, plan.rock_target = plan.stone_seen, (786, 438)
    plan.last_hp = 90
    gone = Scene(player=(316, 440), cue='statues' if banner else None, substitute=ready, hp=90)
    cmd = plan.decide(gone, 90)
    if wait:
        assert not cmd.move and cmd.keys == ('二技能', '一技能', '普攻')
        assert plan.decide(Scene(hit_from=90, substitute=True), 90.2).keys == ('替身',)
    else:
        assert cmd.move == (1, 0, 650)


@pytest.mark.parametrize('age,missing,idle,substitute,cue,enemy,hold', [
    (14.84, 3.66, 18, True, None, None, True),  # 第三波，石像离屏后恢复普通连招
    (20.4, 9.9, 18, True, None, None, True),
    (13.9, 3.66, 18, True, None, None, False),
    (20.5, 3.66, 18, True, None, None, False),
    (14.84, 10, 18, True, None, None, False),
    (14.84, 7, 6, True, None, None, False),
    (14.84, 3.66, 18, False, None, None, False),
    (14.84, 3.66, 18, True, 'weak', None, False),
    (14.84, 3.66, 18, True, None, (450, 407), False),
])
def test_rock_avoids_blind_ultimates_right_before_meteors(age, missing, idle, substitute, cue, enemy, hold):
    plan = Strategy('落岩秘境')
    plan.opening, plan.stone_waves = 2, 3
    plan.stone_started, plan.stone_seen = 120-age, 120-missing
    plan.progress_at, plan.last_move = 120-idle, 119
    scene = Scene(hp=41, enemy=enemy, substitute=substitute, cue=cue)
    keys = plan.decide(scene, 120).keys
    assert keys[:2] == ('一技能', '二技能') and keys[-1] == '普攻'
    assert ('大招' not in keys) == hold


def test_rock_saving_a_point_does_not_delay_arrow_chase_or_substitution():
    plan = Strategy('落岩秘境')
    plan.opening, plan.stone_waves = 2, 3
    plan.stone_started, plan.stone_seen, plan.last_move = 104, 115, 117
    plan.last_hp = 41
    scene = Scene(hp=41, arrow=1, substitute=True)
    assert '大招' not in plan.decide(scene, 120).keys
    assert plan.decide(scene, 120.2).move == (1, 0, 1150)
    assert plan.decide(Scene(hit_from=41, substitute=True), 121.8).keys == ('替身',)


@pytest.mark.parametrize('age,ready,idle,enemy,ms', [
    (16.49, True, 9, None, 921),
    (16.5, True, 9, None, 160),
    (20.49, True, 9, None, 160),
    (20.5, True, 9, None, 921),
    (18, False, 9, None, 921),
    (18, True, 5, None, 921),
    (18, True, 9, (580, 465), 921),
])
def test_rock_keeps_chasing_a_visible_stone_even_when_meteors_are_near(age, ready, idle, enemy, ms):
    plan = Strategy('落岩秘境')
    plan.stone_started, plan.stone_seen, plan.stone_prompt_at = 90-age, 89, 86-age
    plan.progress_at = 90-idle
    visible = Scene(player=(302, 445), statues=((709, 445),), substitute=ready, enemy=enemy)
    assert plan.decide(visible, 90).move == (1, 0, ms)


def test_rock_short_detour_leaves_time_to_escape_the_first_meteor():
    plan = Strategy('落岩秘境')
    plan.stone_started, plan.stone_seen, plan.stone_prompt_at = 72, 89, 68
    plan.last_move, plan.last_attack = 88, 89
    plan.stone_chase = (88, -390)
    plan.health.extend((62, 62))
    visible = Scene(player=(708, 445), statues=((316, 343),), hp=62, scroll=True, substitute=True)
    assert plan.decide(visible, 90).move == (-1, -1, 160)
    assert plan.decide(Scene(hp=52, substitute=True), 90.5).keys == ('替身',)


def test_rock_does_not_cut_a_turn_short_during_meteors():
    plan = Strategy('落岩秘境')
    plan.stone_started, plan.stone_seen, plan.stone_prompt_at = 72, 89, 68
    plan.facing = 1
    visible = Scene(player=(508, 445), statues=((385, 445),), substitute=True)
    assert plan.decide(visible, 90).move == (-1, 0, 175)


def test_rock_statue_reappearing_during_meteors_keeps_its_wave_and_escape():
    plan = Strategy('落岩秘境')
    plan.decide(Scene(cue='statues', hp=83), 66.39)
    statue = Scene(statues=((702, 514),), hp=83)
    for t in (69.75, 76.16, 86.84):
        plan.decide(statue, t)
    assert plan.stone_waves == 1 and plan.stone_started == 69.75
    assert plan.stone_seen == 86.84
    hit = Scene(player=(315, 417), statues=statue.statues, hit_from=85, substitute=True)
    assert plan.decide(hit, 87.38).keys == ('替身',)


@pytest.mark.parametrize('cue,progress,age', [(True, False, 13), (False, True, 13), (False, False, 24)])
def test_rock_recognizes_a_new_wave_after_a_hint_boss_damage_or_timeout(cue, progress, age):
    plan = Strategy('落岩秘境')
    statue = Scene(statues=((628, 401),))
    plan.decide(Scene(cue='statues'), 19)
    plan.decide(statue, 23)
    if cue:
        plan.decide(Scene(cue='statues'), 32)
    if progress:
        plan.progress_at = 30
    plan.decide(statue, 23+age)
    assert plan.stone_waves == 2 and plan.stone_started == 23+age


@pytest.mark.parametrize('age,ready,enemy,progress,hold', [
    (14, True, None, 12, True), (17.25, True, None, 18, True),
    (13.9, True, None, 13, False), (24, True, None, 25, False),
    (18, False, None, 18, False), (18, True, (504, 447), 15, False),
    (18, True, None, 5, False),
])
def test_rock_delays_armor_for_a_ready_meteor_escape(age, ready, enemy, progress, hold):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.decide(Scene(statues=((672, 444),)), 48)
    now = 48+age
    plan.progress_at = now-progress
    held = Scene(player=(500, 443), pickup=(300, 451), scroll=True, substitute=ready, enemy=enemy)
    cmd = plan.decide(held, now)
    assert (cmd.keys != ('特殊秘卷',)) == hold
    if hold:
        assert '拾取' not in cmd.reason and plan.last_pickup < 0
        assert plan.decide(Scene(scroll=True, substitute=False), now+.3).keys == ('特殊秘卷',)


def test_rock_does_not_trigger_armor_while_blocked_just_before_meteors():
    plan = Strategy('落岩秘境')
    plan.stone_started = 87
    plan.stone_seen = plan.rock_at = 101
    plan.rock_target = (623, 461)
    blocked = Scene(player=(267, 470), scroll=True, substitute=True)
    assert plan.decide(blocked, 101.6).move == (1, 0, 650)
    plan.decide(blocked, 102.6)
    assert plan.decide(blocked, 102.8).move == (1, -1, 960)


def test_rock_try_substitution_on_first_meteor_instead_of_attacking_a_statue():
    plan = Strategy('落岩秘境')
    for t in (67, 68, 69):
        plan.decide(Scene(hp=81, substitute=True, statues=((289, 477),)), t)
    first = Scene(hp=71, substitute=True, statues=((289, 477),))
    assert plan.decide(first, 70).keys == ('替身',)
    assert plan.decide(Scene(hp=53, substitute=True), 71).keys != ('替身',)


@pytest.mark.parametrize('realm,width,gap,feature,expected', [
    ('落岩', 8, 0, '', 38),
    ('落岩', 6, 2, '', 38),
    ('落岩', 11, 0, '', 42),
    ('落岩', 5, 0, '', None),
    ('落岩', 12, 0, '', None),
    ('落岩', 8, 3, '', None),
    ('落岩', 8, 0, '断红', None),
    ('落岩', 8, 0, '断白', None),
    ('落岩', 8, 0, '亮尾', None),
    ('落岩', 8, 0, '冷却', None),
    ('罡体', 8, 0, '', None),
])
def test_only_a_short_white_meteor_trail_estimates_pre_hit_hp(realm, width, gap, feature, expected):
    hsv = np.zeros((540, 960, 3), np.uint8)
    strip = hsv[30:34, 55:133]
    strip[:] = (175, 150, 42)
    strip[:, :22] = (8, 225, 250)
    strip[:, 22+gap:22+gap+width] = (4, 30, 232)
    if feature == '断红':
        strip[:, 10] = 0
    if feature == '断白':
        strip[:, 26] = 0
    if feature == '亮尾':
        strip[:, 50:53] = (110, 162, 248)
    if feature != '冷却':
        hsv[461:499, 633:668] = (23, 164, 157)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    seen = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), realm+'秘境')
    assert seen.hp is None
    assert seen.hit_from == expected


@pytest.mark.parametrize('age,idle,hp,enemy,available,escape', [
    (19.36, 22.8, 38, None, True, True),
    (14, 6, 34, None, True, True),
    (13.9, 6, 38, None, True, False),
    (24, 6, 38, None, True, False),
    (19, 5, 38, None, True, False),
    (19, 6, 33, None, True, False),
    (19, 6, 38, (502, 441), True, False),
    (19, 6, 38, None, False, False),
    (19, 6, None, None, True, False),
])
def test_rock_only_preempts_a_walk_for_a_matching_hit_during_meteors(age, idle, hp, enemy, available, escape):
    plan = Strategy('落岩秘境')
    plan.stone_started = 95.4-age
    plan.stone_seen, plan.rock_target = 94, (804, 430)
    plan.progress_at = 95.4-idle
    plan.last_hp = hp
    scene = Scene(player=(468, 430), enemy=enemy, hit_from=38, substitute=available)
    cmd = plan.decide(scene, 95.4)
    assert (cmd.keys == ('替身',)) == escape
    assert plan.last_hp == hp


@pytest.mark.parametrize('ready', [True, False])
def test_rock_hit_trail_waits_for_new_evidence_but_allows_normal_escape(ready):
    plan = Strategy('落岩秘境')
    for t in (76, 84, 92):
        plan.decide(Scene(hp=38, statues=((662, 440),)), t)
    hit = Scene(substitute=True, hit_from=38)
    assert plan.decide(hit, 95.4).keys == ('替身',)
    for t in (95.55, 95.7):
        cmd = plan.decide(hit, t)
        assert not cmd.move and not cmd.keys
    assert plan.last_hp == 38
    assert (plan.decide(Scene(hp=27, substitute=ready), 95.74).keys == ('替身',)) == ready


def test_rock_checks_escape_even_if_the_last_statue_and_banner_linger():
    plan = Strategy('落岩秘境')

    def scene(hp):
        return Scene(hp=hp, substitute=True, player=(680, 409), cue='statues', statues=((146, 346),))

    for t in (38, 39, 40):
        plan.decide(scene(90), t)
    assert plan.decide(scene(78), 41.05).keys == ('替身',)
    check = plan.decide(scene(78), 41.19)
    assert not check.move and not check.keys
    assert plan.decide(Scene(hp=68, substitute=True), 41.91).keys == ('替身',)


@pytest.mark.parametrize('hit, escape', [
    (Scene(hp=90, substitute=True, arrow=1), True),
    (Scene(hp=91, substitute=True, arrow=1), True),
    (Scene(hp=92, substitute=True, arrow=1), False),
    (Scene(hp=90, substitute=True, arrow=-1), False),
    (Scene(hp=90, substitute=False, arrow=1), False),
    (Scene(hp=90, substitute=True, arrow=1, enemy=(670, 400)), False),
    (Scene(hp=90, substitute=True, arrow=1, statues=((260, 400),)), False),
])
def test_rock_substitutes_on_a_smaller_hit_only_when_boss_stays_offscreen(hit, escape):
    plan = Strategy('落岩秘境')
    for t in (30, 31, 31.7):
        plan.decide(Scene(hp=95, arrow=1), t)
    assert (plan.decide(hit, 33.2).keys == ('替身',)) is escape


@pytest.mark.parametrize('at,hp,available,retry', [
    (71.4, 60, True, True), (71.4, 71, True, False),
    (71.4, 60, False, False), (76.0, 60, True, False),
])
def test_rock_retries_failed_substitution_only_during_meteor_hits(at, hp, available, retry):
    plan = Strategy('落岩秘境')
    for t in (66, 67, 68):
        plan.decide(Scene(hp=81, statues=((289, 477),)), t)
    first = at-1.4
    assert plan.decide(Scene(hp=71, substitute=True), first).keys == ('替身',)
    plan.decide(Scene(hp=71, substitute=True), first+.3)
    cmd = plan.decide(Scene(hp=hp, substitute=available), at)
    assert (cmd.keys == ('替身',)) is retry


@pytest.mark.parametrize('at,saw_statue,boss,progress,retry', [
    (22, True, None, False, True), (24, True, None, False, True),
    (19, True, None, False, False), (26, True, None, False, False),
    (22, False, None, False, False), (22, True, (650, 444), False, False),
    (22, True, None, True, False),
])
def test_rock_rechecks_meteor_hits_after_statues_move_off_screen(at, saw_statue, boss, progress, retry):
    plan = Strategy('落岩秘境')
    plan.decide(Scene(cue='statues', hp=83), 31)
    if saw_statue:
        plan.decide(Scene(statues=((448, 439),), hp=83), 35)
    for t in (41, 42, 43):
        plan.decide(Scene(hp=83), t)
    if progress:
        plan.progress_at = 31+at-2
    hit = Scene(hp=73, substitute=True, enemy=boss)
    assert plan.decide(hit, 31+at).keys == ('替身',)
    plan.decide(hit, 31+at+.2)
    again = plan.decide(Scene(hp=63, substitute=True, enemy=boss), 31+at+.6)
    assert (again.keys == ('替身',)) is retry


@pytest.mark.parametrize('elapsed, lit, hold', [
    (.57, True, True), (.93, True, True), (1.05, True, False), (.57, False, False),
])
def test_rock_waits_for_hp_covered_by_a_second_meteor_without_blocking_recovery(elapsed, lit, hold):
    plan = Strategy('落岩秘境')
    for t in (38, 39, 40):
        plan.decide(Scene(hp=90, statues=((110, 440),)), t)
    hit = Scene(hp=78, player=(500, 390), substitute=True)
    assert plan.decide(hit, 41).keys == ('替身',)
    plan.decide(hit, 41.2)
    cmd = plan.decide(Scene(player=hit.player, substitute=lit), 41+elapsed)
    if hold:
        assert not cmd.keys and not cmd.move
        hurt = Scene(hp=68, player=hit.player, substitute=True)
        assert plan.decide(hurt, 41+elapsed+.15).keys == ('替身',)
    else:
        assert cmd.move[0] == -1


@pytest.mark.parametrize('hp, available, retry', [(36, True, False), (24, True, True), (24, False, False)])
def test_rock_waits_for_substitution_before_swiping_toward_a_vanished_statue(hp, available, retry):
    plan = Strategy('落岩秘境')
    for t in (131, 132, 133):
        plan.decide(Scene(hp=68, statues=((110, 440),)), t)
    hit = Scene(hp=36, substitute=True, player=(500, 376))
    assert plan.decide(hit, 135.6).keys == ('替身',)
    check = plan.decide(hit, 135.8)
    assert not check.move and not check.keys
    again = Scene(hp=hp, substitute=available, player=(500, 376))
    cmd = plan.decide(again, 136.2)
    assert (cmd.keys == ('替身',)) is retry
    if not retry:
        assert cmd.move[0] == -1


@pytest.mark.parametrize('changed', [
    Scene(hp=50, substitute=False), Scene(hp=50, substitute=True, enemy=(310, 440)),
    Scene(hp=50, substitute=True, statues=((262, 440),)),
])
def test_rock_quick_retry_stops_when_the_icon_darkens_or_a_target_returns(changed):
    plan = Strategy('落岩秘境')
    for t in (70, 71, 72):
        plan.decide(Scene(hp=68, statues=((262, 440),)), t)
    hit = Scene(hp=50, substitute=True)
    assert plan.decide(hit, 73).keys == ('替身',)
    plan.decide(hit, 73.2)
    plan.decide(changed, 73.55)
    assert plan.decide(Scene(hp=40, substitute=True), 73.8).keys != ('替身',)


@pytest.mark.parametrize('player, vertical', [(None, 0), ((934, 473), -1), ((693, 385), -1), ((692, 339), 0)])
def test_rock_pursues_a_distant_visible_boss_after_a_stall(player, vertical):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    far = Scene(player=player, enemy=(116, 446))
    for t in (80, 81, 82):
        plan.decide(Scene(player=player), t)
    cmd = plan.decide(far, 86)
    assert cmd.move[0] == -1 and cmd.move[2] > 1200
    assert cmd.move[1] == vertical
    assert '远端' not in plan.decide(far, 88).reason
    plan.progress_at = 89
    assert not plan.decide(far, 90).move
    assert '远端' not in plan.decide(Scene(player=(160, 446), enemy=(116, 446)), 98).reason


def test_rock_short_steps_blocked_by_a_pillar_do_not_delay_detour_forever():
    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.progress_at = 62.5
    blocked = Scene(player=(266, 386), enemy=(859, 445))
    for t in (65, 66.3, 67.6):
        assert plan.decide(blocked, t).move[:2] == (1, 1)
    assert plan.decide(blocked, 69).move == (1, -1, 1520)
    assert '远端' not in plan.decide(blocked, 71).reason
    assert plan.decide(blocked, 72.5).move == (1, -1, 1520)


@pytest.mark.parametrize('side', (-1, 1))
def test_rock_changes_lanes_once_after_detouring_to_the_wrong_side_of_a_pillar(side):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    enemy = (480+side*348, 444)
    assert plan.decide(Scene(player=(480-side*167, 389), enemy=enemy), 80.3).move == (side, -1, 1520)
    above = Scene(player=(480-side*230, 352), enemy=enemy)
    assert plan.decide(above, 82.2).move == (0, 1, 828)
    assert plan.decide(above, 83.3).move[:2] == (side, 1)


@pytest.mark.parametrize('realm, x, straight, avoid', [
    ('烈炎', 732, False, False),  # 不在熔岩纹理上
    ('烈炎', 292, False, True),   # 脚边仍有大片红色
    ('烈炎', 732, True, True),    # 火带只露出一段直边
    ('毒风', 732, False, True),   # 其他地图的红带不受影响
])
def test_only_fire_filters_distant_lava_cracks(realm, x, straight, avoid):
    hsv = np.zeros((270, 480, 3), np.uint8)
    for col in range(32, 209):
        y = 163 if straight else 163+col%8
        hsv[y:y+16, col] = (4, 205, 137)
    frame = cv2.resize(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), (960, 540), interpolation=cv2.INTER_NEAREST)
    cv2.ellipse(frame, (x, 336), (52, 16), 0, 0, 360, (235, 196, 33), 6)
    scene = observe(frame, blank(), realm+'秘境')
    assert scene.player and (scene.danger is not None) == avoid


def test_fire_dodges_a_dark_landing_circle_only_when_inside_it():
    screen = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(screen, (400, 412), (183, 53), 0, 0, 360, (12, 29, 93), 22)
    def seen(x):
        frame = screen.copy()
        cv2.ellipse(frame, (x, 420), (52, 16), 0, 0, 360, (235, 196, 33), 6)
        return observe(frame, blank(), '烈炎秘境')
    assert seen(624).danger is None
    inside = seen(320)
    assert inside.danger and abs(inside.danger-412) < 7
    assert inside.fire_center_x == pytest.approx(400, abs=7)
    assert Strategy('烈炎秘境').decide(inside, 20).move[:2] == (0, -1)
    assert Strategy('烈炎秘境').decide(seen(262), 20).move[:2] == (-1, 0)


@pytest.mark.parametrize('x, y, center, row, direction', [
    (676, 286, 538, 302, (1, 0)),
    (284, 426, 422, 412, (-1, 0)),
    (676, 286, None, 302, (0, -1)),  # 长火带
    (867, 286, 729, 302, (0, -1)),   # 贴着右边界
    (676, 369, 538, 350, (0, 1)),    # 仍有纵移空间
])
def test_fire_prefers_nearest_side_only_if_vertical_space_is_tight(x, y, center, row, direction):
    seen = Scene(player=(x, y), danger=row, fire_center_x=center)
    plan = Strategy('烈炎秘境')
    plan.opening = 2
    assert plan.decide(seen, 82.1).move[:2] == direction
    assert not plan.decide(seen, 82.6).move


def test_fire_targets_the_feet_and_ignores_flame_columns_and_hotkeys():
    screen = np.zeros((540, 960, 3), np.uint8)
    for pos in [(420, 305), (854, 442)]:
        cv2.ellipse(screen, pos, (50, 18), 0, 0, 360, (32, 66, 248), -1)
        cv2.ellipse(screen, pos, (21, 8), 0, 0, 360, (117, 222, 253), -1)
    screen[325:350, 365:475] = (51, 133, 239)
    assert observe(screen, blank(), '烈炎秘境').enemy is None
    screen[325:350] = 0
    boss = observe(screen, blank(), '烈炎秘境').enemy
    assert boss and abs(boss[0]-420) < 8 and abs(boss[1]-305) < 8


def test_fire_moves_across_one_lane_for_a_distant_scroll_only_after_stalling():
    def act(progress=53, **changes):
        plan = Strategy('烈炎秘境')
        plan.opening = 1
        plan.progress_at = progress
        state = dict(hp=53, player=(270, 289), pickup=(734, 263))
        return plan.decide(Scene(**(state | changes)), 59)
    assert act().move == (1, 0, 1392)
    assert act(player=(265, 351), pickup=(729, 262)).move == (1, 0, 1392)
    for command in (act(hp=95), act(danger=420), act(progress=58), act(pickup=(730, 427)), act(scroll=True)):
        assert '对侧赤炎散' not in command.reason


def test_fire_low_health_prefers_an_adjacent_scroll_while_still_dealing_damage():
    def act(**changes):
        plan = Strategy('烈炎秘境')
        plan.progress_at = 72
        state = dict(player=(530, 361), pickup=(386, 263), hp=21)
        return plan.decide(Scene(**(state | changes)), 72.4)

    assert act().move[:2] == (-1, -1)
    for action in (act(hp=62), act(danger=275), act(scroll=True), act(pickup=(290, 263))):
        assert '掉落秘卷' not in action.reason


def test_fire_prefers_a_nearby_green_scroll_and_rejects_similar_gray_shapes():
    screen = np.zeros((540, 960, 3), np.uint8)
    for x in (200, 620):
        screen[265:321, x-28:x+28] = PATCHES['green_scroll']
    gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(screen, cv2.COLOR_BGR2HSV)
    for x in (200, 620):
        assert fire_scroll(gray, hsv, (x + 45, 345)) == (x, 338)
    assert fire_scroll(gray, np.zeros_like(hsv), (240, 345)) is None


def test_fire_does_not_walk_into_danger_to_pick_up_a_scroll():
    strategy = Strategy('烈炎秘境')
    scene = dict(player=(370, 294), pickup=(455, 410))
    assert '掉落' not in strategy.decide(Scene(**scene, danger=388), 5).reason
    assert '掉落' in strategy.decide(Scene(**scene), 7).reason


@pytest.mark.parametrize('player,enemy,fire', [
    ((655, 289), (424, 390), 418),
    ((270, 421), (490, 308), 306),
    ((396, 450), (240, 260), 338),
])
def test_fire_does_not_chase_a_boss_back_through_ground_fire(player, enemy, fire):
    plan = Strategy('烈炎秘境')
    state = dict(player=player, enemy=enemy)
    assert plan.decide(Scene(**state, danger=fire), 59).keys
    assert plan.decide(Scene(**state), 60).move[1] == (1 if enemy[1] > player[1] else -1)


def test_fire_still_tracks_boss_when_both_are_on_the_safe_side():
    state = Scene(player=(650, 269), enemy=(424, 325), danger=418)
    assert Strategy('烈炎秘境').decide(state, 59).move[1] == 1


@pytest.mark.parametrize('player, enemy, band', [
    ((258, 402), (478, 336), 304),
    ((266, 314), (58, 386), 399),
])
def test_poison_does_not_chase_a_target_into_the_tornado_warning(player, enemy, band):
    plan = Strategy('毒风秘境')
    state = dict(cue='venom', player=player, enemy=enemy)
    assert plan.decide(Scene(**state, danger=band), 114).keys
    assert plan.decide(Scene(**state), 115).move[1] == (1 if enemy[1] > player[1] else -1)


def test_fire_opens_away_from_the_spawn_flames_and_does_not_cross_the_red_band():
    plan = Strategy('烈炎秘境')
    player = (274, 310)
    assert plan.decide(Scene(player=player), .8).move[:2] == (-1, -1)
    assert plan.decide(Scene(player=player), 1.3).move is None
    assert plan.decide(Scene(player=player, danger=333), 2).move[1] == -1
    assert plan.decide(Scene(player=(274, 375), danger=355), 4).move[1] == 1


@pytest.mark.parametrize('left,right,red,player,exit_left', [
    (320, 900, 34, (378, 262), True),    # 右侧红区，人物在靠左的边缘
    (320, 900, 26, (360, 278), True),
    (0, 900, 34, (378, 262), False),       # 整屏红光
    (0, 320, 34, (378, 262), False),       # 红区在左边
    (550, 940, 34, (378, 262), False),     # 红区离得太远
    (330, 500, 34, (378, 262), False),     # 只有一小块特效
    (320, 900, 92, (378, 262), False),
    (320, 900, 34, (296, 262), False),
    (320, 900, 34, (491, 262), False),
    (320, 900, 34, (378, 318), False),
])
def test_fire_first_pickup_checks_for_a_clear_exit_on_the_left(left, right, red, player, exit_left):
    from naruto_daily.secret_realm.vision import _fire_left_exit

    screen = np.full((540, 960, 3), 60, np.uint8)
    screen[12:, left:right, 2] += red
    assert _fire_left_exit(screen, player) is exit_left


def test_fire_first_pickup_can_cross_the_edge_once_and_keeps_cleanse_first():
    def opener():
        plan = Strategy('烈炎秘境')
        assert plan.decide(Scene(hp=100, player=(268, 312)), .92).move[:2] == (-1, -1)
        return plan

    ready = dict(hp=96, scroll=True, player=(376, 262), fire_exit_left=True)
    plan = opener()
    last_dodge = plan.last_dodge
    assert plan.decide(Scene(**ready), 2.45).move == (-1, 1, 560)
    assert plan.last_dodge == last_dodge  # 只是改拿卷后的落脚位置，不能推迟下一次受击躲避。
    assert plan.decide(Scene(**ready), 3.5).move is None
    assert opener().decide(Scene(**ready, cursed=True), 2.45).keys == ('特殊秘卷',)
    assert '地火' in opener().decide(Scene(**ready, danger=275), 2.45).reason
    assert opener().decide(Scene(**ready, enemy=(500, 267)), 2.45).move[:2] == (1, 0)
    assert opener().decide(Scene(**ready), 5).move != (-1, 1, 560)


def test_fire_saves_the_first_scroll_and_skills_until_the_boss_catches_up():
    def opener():
        plan = Strategy('烈炎秘境')
        plan.decide(Scene(hp=100), .4)
        plan.decide(Scene(hp=100, player=(268, 312)), .92)
        return plan
    ready = dict(hp=96, scroll=True, player=(380, 278))
    plan = opener()
    assert plan.decide(Scene(**ready), 2.76).move == (0, 1, 560)
    assert not plan.decide(Scene(**ready), 3.8).move
    assert plan.decide(Scene(hp=88, scroll=True), 5.1).keys == ('特殊秘卷',)
    assert opener().decide(Scene(**ready, cursed=True), 2.8).keys == ('特殊秘卷',)
    assert opener().decide(Scene(**ready, enemy=(490, 301)), 2.8).move[:2] == (1, 0)
    assert '地火' in opener().decide(Scene(**ready, danger=308), 2.8).reason


def test_fire_waits_for_the_first_scroll_to_appear_instead_of_casting_into_empty_space():
    plan = Strategy('烈炎秘境')
    plan.decide(Scene(player=(346, 306), hp=100), .54)
    empty = plan.decide(Scene(player=(439, 278), hp=100), 2.09)
    assert not empty.keys and not empty.move
    near = Scene(player=(486, 278), pickup=(481, 292), enemy=(898, 374), hp=100)
    assert plan.decide(near, 2.64).move == (0, 1, 300)
    assert plan.decide(near, 3).move != (0, 1, 300)


@pytest.mark.parametrize('change', [dict(enemy=(480, 287)), dict(hp=80), dict(danger=300)])
def test_fire_does_not_wait_for_the_scroll_under_attack(change):
    plan = Strategy('烈炎秘境')
    plan.decide(Scene(player=(300, 310)), .5)
    scene = Scene(**({'player': (439, 278), 'hp': 100} | change))
    action = plan.decide(scene, 2.1)
    assert action.keys or action.move


def test_spawn_fire_can_hide_the_player_until_after_the_first_damage_ticks():
    plan = Strategy('烈炎秘境')
    assert plan.decide(Scene(danger=393), .3).move is None
    assert plan.decide(Scene(hp=97), .5).move is None
    burning = Scene(danger=382, hp=94)
    assert plan.decide(burning, .9).move == (-1, -1, 1020)
    assert plan.decide(burning, 1.4).move is None
    assert Strategy('烈炎秘境').decide(Scene(danger=390, hp=97, scroll=True), .6).move is None
    assert Strategy('毒风秘境').decide(burning, .6).move is None


def test_fire_can_find_the_cyan_arc_behind_the_skill_buttons():
    screen = np.zeros((540, 960, 3), np.uint8)
    # 同样的下弧出现在大块强光下方时，冰面还要排除结界反光。
    screen[354:421, 794:914] = 255
    cv2.ellipse(screen, (852, 438), (52, 16), 0, 0, 180, (232, 190, 31), 6)
    player = observe(screen, blank(), '烈炎秘境').player
    assert player and abs(player[0]-852) < 8 and abs(player[1]-438) < 8
    assert observe(screen, blank(), '罡体秘境').player is None


def test_fire_uses_last_feet_only_until_a_move_or_the_position_expires():
    plan = Strategy('烈炎秘境')
    plan.opening = 1
    plan.decide(Scene(player=(394, 272), enemy=(478, 272)), 8.17)
    assert plan.decide(Scene(danger=257), 8.66).move[:2] == (0, 1)
    plan.decide(Scene(player=(300, 330), enemy=(500, 430)), 12)
    assert '地火' not in plan.decide(Scene(danger=330), 12.5).reason
    plan.decide(Scene(player=(394, 272), enemy=(478, 272)), 14)
    assert '地火' not in plan.decide(Scene(danger=257), 15.7).reason


def test_fire_can_see_a_scroll_using_one_curse_bar_without_inventing_a_foot_ring():
    screen = np.zeros((540, 960, 3), np.uint8)
    purple = cv2.cvtColor(np.uint8([[[141, 166, 104]]]), cv2.COLOR_HSV2BGR)[0, 0]
    screen[295:300, 675:726] = purple
    screen[186:242, 424:480] = PATCHES['green_scroll']

    def read():
        return observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '烈炎秘境')

    scene = read()
    assert scene.cursed and scene.player is None and scene.curse_estimate == (694, 465)
    assert scene.pickup == (452, 259)
    screen[245:250, 275:324] = purple
    assert read().cursed and read().curse_estimate is None


@pytest.mark.parametrize('change, expected', [
    ({}, (-1, -1, 1100)), ({'hp': 90}, None), ({'danger': 335}, None),
    ({'scroll': True}, None), ({'pickup': (452, 406)}, None), ({'pickup': None}, None),
    ({'pickup': (170, 260)}, None),
])
def test_fire_only_uses_a_curse_to_change_rows_once_on_a_clear_path(change, expected):
    plan = Strategy('烈炎秘境')
    scene = Scene(**(dict(hp=41, curse_estimate=(694, 465), cursed=True, pickup=(452, 259)) | change))
    for t in (44, 45, 46):
        plan.decide(Scene(hp=scene.hp), t)
    action = plan.decide(scene, 47)
    assert (action.move if '黑祸遮住脚环' in action.reason else None) == expected
    assert '黑祸遮住脚环' not in plan.decide(scene, 49).reason


def test_fire_waits_for_curse_then_attempts_to_cleanse_even_when_flames_cover_feet():
    from naruto_daily.secret_realm.vision import _fire_curse
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[160:165, 511:572] = (141, 166, 104)
    assert _fire_curse(hsv, (540, 300)) and _fire_curse(hsv, None)
    assert not _fire_curse(hsv, (540, 421))
    hsv[165:235, 511:572] = (141, 166, 104)
    assert not _fire_curse(hsv, (540, 300))
    plan = Strategy('烈炎秘境')
    ready = Scene(scroll=True)
    assert '特殊秘卷' not in plan.decide(ready, 3).keys
    plan.decide(Scene(cursed=True), 5)
    assert plan.decide(ready, 6).keys == ('特殊秘卷',)
    assert '特殊秘卷' not in plan.decide(ready, 6.5).keys
    assert '特殊秘卷' not in plan.decide(ready, 9).keys
    assert plan.decide(Scene(scroll=True, cue='fire'), 10).keys == ('特殊秘卷',)


def test_fire_tutorial_does_not_consume_two_scrolls_or_leave_a_stale_curse():
    plan = Strategy('烈炎秘境')
    for t in (5.3, 6.5, 7.9, 8.35):
        assert '特殊秘卷' not in plan.decide(Scene(hp=97, scroll=True, cue='fire'), t).keys
    assert '特殊秘卷' not in plan.decide(Scene(hp=97, scroll=True), 9.1).keys


@pytest.mark.parametrize('hp, purple', [(91, False), (97, True)])
def test_fire_still_cleanses_real_damage_or_purple_bar_during_tutorial(hp, purple):
    plan = Strategy('烈炎秘境')
    for t in (4., 4.3, 4.6):
        plan.decide(Scene(hp=97, scroll=True), t)
    hit = Scene(hp=hp, scroll=True, cue='fire', cursed=purple, substitute=True)
    assert plan.decide(hit, 5.3).keys == ('特殊秘卷',)


@pytest.mark.parametrize('hp, drop, scroll, cleanse', [
    (9, 3, True, True), (25, 2, True, True), (26, 3, True, False),
    (5, 1, True, False), (9, 3, False, False),
])
def test_fire_small_burn_only_spends_a_scroll_at_low_health(hp, drop, scroll, cleanse):
    plan = Strategy('烈炎秘境')
    for t in (41, 42, 43):
        plan.decide(Scene(hp=hp+drop, scroll=scroll), t)
    injured = Scene(hp=hp, scroll=scroll, substitute=True)
    cmd = plan.decide(injured, 43.2)
    assert (cmd.keys == ('特殊秘卷',)) is cleanse
    assert '替身' not in cmd.keys
    assert '特殊秘卷' not in plan.decide(injured, 43.4).keys


@pytest.mark.parametrize('hp, drop, delay, scroll, lit, curse, danger, escape', [
    (6, 3, .75, True, True, False, None, True),
    (25, 3, .82, True, True, False, None, True),
    (26, 3, .75, True, True, False, None, False),
    (6, 2, .75, True, True, False, None, False),
    (6, 3, .22, True, True, False, None, False),
    (6, 3, .75, False, True, False, None, False),
    (6, 3, .75, True, False, False, None, False),
    (6, 3, .75, True, True, True, None, False),
    (6, 3, .75, True, True, False, 275, False),
    (6, 3, 1.38, True, True, False, None, False),
])
def test_fire_low_hp_can_escape_a_second_hit_during_failed_cleanse(
        hp, drop, delay, scroll, lit, curse, danger, escape):
    plan = Strategy('烈炎秘境')
    plan.health.extend((hp+drop+4, hp+drop+4))
    hurt = Scene(hp=hp+drop, scroll=True, substitute=True)
    assert plan.decide(hurt, 154).keys == ('特殊秘卷',)
    plan.decide(hurt, 154.15)
    hit = Scene(hp=hp, scroll=scroll, substitute=lit, cursed=curse, danger=danger, player=(690, 318))
    cmd = plan.decide(hit, 154+delay)
    assert (cmd.keys == ('替身',)) is escape
    if danger:
        assert cmd.move[:2] == (0, 1)
    if delay > 1.2:
        assert cmd.keys == ('特殊秘卷',)
    if escape:
        assert plan.decide(hit, 155).keys != ('替身',)
        assert plan.decide(Scene(hp=hp, scroll=True, danger=270), 155.15).move[:2] == (0, 1)
        assert plan.decide(Scene(scroll=True), 156.06).keys == ('特殊秘卷',)


def test_fire_new_scroll_does_not_count_as_a_failed_cleanse():
    plan = Strategy('烈炎秘境')
    plan.health.extend((19, 19))
    assert plan.decide(Scene(hp=15, scroll=True), 84).keys == ('特殊秘卷',)
    plan.decide(Scene(hp=15), 84.37)
    hit = Scene(hp=12, scroll=True, substitute=True)
    assert plan.decide(hit, 84.75).keys != ('替身',)


def test_fire_retries_a_missed_cleanse_once_and_forgets_it_after_consumption():
    def staggered():
        plan = Strategy('烈炎秘境')
        for t in (10, 11, 12):
            plan.decide(Scene(scroll=True, hp=69), t)
        assert plan.decide(Scene(scroll=True, hp=64), 13).keys == ('特殊秘卷',)
        return plan
    held = Scene(scroll=True, hp=64)
    plan = staggered()
    assert plan.decide(held, 14).keys != ('特殊秘卷',)
    assert plan.decide(held, 15).keys == ('特殊秘卷',)
    assert plan.decide(held, 16.9).keys != ('特殊秘卷',)
    consumed = staggered()
    consumed.decide(Scene(hp=64), 13.8)
    assert consumed.decide(held, 15).keys != ('特殊秘卷',)
    assert staggered().decide(held, 17.1).keys != ('特殊秘卷',)


def test_new_scroll_does_not_cleanse_a_curse_that_just_ended():
    plan = Strategy('烈炎秘境')
    assert plan.decide(Scene(scroll=True, cursed=True), 9.02).keys == ('特殊秘卷',)
    plan.decide(Scene(cursed=True), 9.48)
    plan.decide(Scene(), 9.72)
    assert plan.decide(Scene(scroll=True), 10.42).keys != ('特殊秘卷',)
    assert plan.decide(Scene(scroll=True, cursed=True), 11).keys == ('特殊秘卷',)


@pytest.mark.parametrize('dx,dy', [
    (-124, 114), (-56, 110), (180, 109), (71, 73), (210, 28), (-165, 54),
    (-12, 129), (89, 127), (53, 139), (15, -160),
])
def test_fire_two_steps_account_for_different_horizontal_and_vertical_speeds(dx, dy):
    plan = Strategy('烈炎秘境')
    # 仅模拟无受击时的位移。镜头跟随玩家，第二帧根据新画面修正。
    for t in (8.5, 10.1):
        if abs(dx) <= 20 and abs(dy) <= 16:
            break
        cmd = plan.decide(Scene(player=(320, 312), pickup=(320+dx, 312+dy)), t)
        assert cmd.move and '卷' in cmd.reason
        x, y, ms = cmd.move
        dx -= round(x * ms * (.328 if y else .290))
        dy -= round(y * ms * (.085 if x else .105))
    assert abs(dx) <= 21 and abs(dy) <= 18


@pytest.mark.parametrize('realm,dx,dy,first', [
    ('落岩秘境', 57, 112, (0, 1, 1008)),
    ('落岩秘境', 112, 116, (1, 1, 336)),
    ('罡体秘境', -71, 105, (0, 1, 945)),
    ('罡体秘境', -102, 68, (-1, 1, 306)),
])
def test_steep_scroll_approach_rechecks_position_before_a_single_correction(realm, dx, dy, first):
    plan = Strategy(realm)
    plan.opening = 2
    command = plan.decide(Scene(player=(460, 336), pickup=(460+dx, 336+dy)), 80)
    assert command.move == first
    # 使用烈炎实测的摇杆速度推算第一步，第二次必须看新的道具和脚环坐标。
    x, y, ms = command.move
    dx -= round(x * ms * .328)
    dy -= round(y * ms * (.085 if x else .105))
    near = Scene(player=(510, 400), pickup=(510+dx, 400+dy))
    step = plan.decide(near, 81.6)
    assert step.move
    x, y, ms = step.move
    assert abs(dx - round(x * ms * (.328 if y else .290))) <= 21
    assert abs(dy - round(y * ms * (.085 if x else .105))) <= 18
    assert plan.decide(near, 82.4).move is None
    assert plan.decide(Scene(scroll=True), 82.7).keys == ('特殊秘卷',)


@pytest.mark.parametrize('change', [
    {'pickup': None}, {'player': None}, {'scroll': True}, {'arrow': 1},
    {'enemy': (700, 425)}, {'barrier': (555, 420)}, {'danger': 405},
])
def test_steep_scroll_correction_stops_if_target_changes(change):
    plan = Strategy('罡体秘境')
    plan.opening = 2
    assert plan.decide(Scene(player=(716, 344), pickup=(773, 456)), 80).move == (0, 1, 1008)
    updated = dict(player=(716, 436), pickup=(773, 456))
    assert '补走到秘卷' not in plan.decide(Scene(**(updated | change)), 81.5).reason


def test_fire_takes_a_longer_vertical_step_only_for_a_clear_nearby_column():
    def act(**changes):
        plan = Strategy('烈炎秘境')
        frame = dict(player=(468, 281), pickup=(521, 420), hp=41)
        return plan.decide(Scene(**(frame | changes)), 51)

    assert act().move == (0, 1, 1251)
    for blocked in (act(danger=380), act(pickup=(650, 420)), act(pickup=(521, 488)), act(scroll=True)):
        assert '靠近掉落' not in blocked.reason
    stone = Scene(player=(468, 281), pickup=(521, 420))
    assert '靠近掉落' not in Strategy('罡体秘境').decide(stone, 51).reason


def test_fire_stays_on_the_scroll_for_one_short_attack_and_closes_after_stalling():
    plan = Strategy('烈炎秘境')
    assert plan.decide(Scene(player=(254, 350), pickup=(281, 417)), 15.17).move
    scene = Scene(player=(266, 407), pickup=(281, 416), enemy=(508, 335))
    assert plan.decide(scene, 16.47).keys
    assert plan.decide(scene, 17.5).move
    plan.progress_at = 19
    ranged = Scene(player=(290, 325), enemy=(580, 327))
    assert plan.decide(ranged, 22).keys
    assert plan.decide(ranged, 27).move[0] == 1


@pytest.mark.parametrize('before, row, y, target, hold', [
    (274, 254, 320, 262, True),   # 刚下移，首领还站在火带上
    (362, 346, 277, 380, True),   # 刚上移，目标在火带对面
    (330, 330, 275, 385, True),
    (330, 330, 379, 440, False),  # 向同侧继续远离
    (330, 330, 366, 300, False),  # 还在预警中心附近
    (330, 276, 344, 270, False),  # 看到另一道预警
    (274, None, 320, 262, False),
])
def test_fire_does_not_chase_back_before_dodge_is_ready(before, row, y, target, hold):
    plan = Strategy('烈炎秘境')
    assert plan.decide(Scene(player=(672, before), danger=before), 20).move
    after = Scene(player=(671, y), enemy=(782, target), hp=81, danger=row)
    result = plan.decide(after, 21.09)
    if hold:
        assert result.keys and not result.move
        assert plan.decide(after, 21.3).move
    else:
        assert result.move and not result.keys


@pytest.mark.parametrize('hp, enemy_y, elapsed, wait', [
    (17, 326, 1.8, True), (35, 326, 2.8, True), (36, 326, 1.8, False),
    (17, 274, 1.8, False), (17, 326, 3.4, False),
])
def test_fire_does_not_walk_back_into_the_flames_right_after_dodging(hp, enemy_y, elapsed, wait):
    plan = Strategy('烈炎秘境')
    for t in (77, 78, 79):
        plan.decide(Scene(hp=hp), t)
    assert plan.decide(Scene(hp=hp, player=(649, 335), danger=328), 79.2).move[:2] == (0, 1)
    safe = Scene(hp=hp, player=(631, 396), enemy=(798, enemy_y))
    command = plan.decide(safe, 79.2+elapsed)
    if wait:
        assert command.keys and not command.move
    else:
        assert command.move[:2] == (0, -1)


@pytest.mark.parametrize('row, y, target, hp, elapsed, wait', [
    (302, 277, 338, 33, 1.22, True),
    (333, 376, 262, 27, 1.09, True),
    (329, 394, 262, 28, 1.25, True),
    (329, 394, 262, 36, 1.25, False),
    (329, 394, 262, 28, 1.65, False),
    (329, 351, 430, 28, 1.25, False),  # 同侧继续远离
    (329, 342, 262, 28, 1.25, False),  # 还没走出落点
])
def test_fire_checks_the_whole_return_path_while_flames_rise(row, y, target, hp, elapsed, wait):
    plan = Strategy('烈炎秘境')
    for t in (70, 71, 72):
        plan.decide(Scene(hp=hp), t)
    plan.decide(Scene(hp=hp, player=(631, row), danger=row), 73)
    result = plan.decide(Scene(hp=hp, player=(680, y), enemy=(690, target)), 73+elapsed)
    if wait:
        assert result.keys and not result.move
    else:
        assert result.move[:2] == (0, 1 if target > y else -1)


def test_fire_substitutes_on_damage_while_the_scroll_is_unavailable():
    plan = Strategy('烈炎秘境')
    for t in (29, 30, 31):
        plan.decide(Scene(hp=71, substitute=True), t)
    assert plan.decide(Scene(hp=67, substitute=True), 32).keys == ('替身',)
    assert plan.decide(Scene(hp=59, substitute=True), 33).keys != ('替身',)


@pytest.mark.parametrize('hp, drop, delay, lit, retry', [
    (13, 3, .91, True, True), (13, 2, .91, True, False),
    (58, 3, .88, True, False), (58, 17, .88, True, True),
    (58, 17, .88, False, False), (58, 17, 1.6, True, False),
    (58, 17, .32, True, False),
])
def test_fire_retries_only_after_a_second_hit_and_a_still_lit_substitute(hp, drop, delay, lit, retry):
    plan = Strategy('烈炎秘境')
    for t in (31, 32, 33):
        plan.decide(Scene(hp=hp+5), t)
    assert plan.decide(Scene(hp=hp, substitute=True), 34).keys == ('替身',)
    plan.decide(Scene(hp=hp, substitute=True), 34.15)
    plan.decide(Scene(hp=hp, substitute=lit), 34.3)
    cmd = plan.decide(Scene(hp=hp-drop, substitute=True), 34+delay)
    assert (cmd.keys == ('替身',)) is retry
    if retry:
        assert plan.decide(Scene(hp=hp-drop-5, substitute=True), 35.32).keys != ('替身',)


@pytest.mark.parametrize('curse, cue, expected', [
    (True, None, '特殊秘卷'), (False, 'fire', '特殊秘卷'), (False, None, '替身'),
])
def test_fire_gives_visible_curse_priority_over_a_substitute_retry(curse, cue, expected):
    plan = Strategy('烈炎秘境')
    for t in (71, 72, 73):
        plan.decide(Scene(hp=64), t)
    assert plan.decide(Scene(cursed=True, scroll=True), 73.20).keys == ('特殊秘卷',)
    assert plan.decide(Scene(hp=58, substitute=True, scroll=True), 73.60).keys == ('替身',)
    plan.decide(Scene(hp=58, substitute=True, scroll=True), 73.78)
    hit = Scene(hp=41, substitute=True, scroll=True, cursed=curse, cue=cue)
    assert plan.decide(hit, 74.5).keys == (expected,)
    if expected == '替身':
        held = Scene(hp=41, scroll=True)
        assert plan.decide(held, 74.65).keys == ('特殊秘卷',)
        assert plan.decide(held, 76.5).keys == ('特殊秘卷',)


def test_fire_retry_does_not_delay_the_next_dodge_if_substitute_fails():
    plan = Strategy('烈炎秘境')
    for t in (119, 120, 121):
        plan.decide(Scene(hp=17), t)
    assert plan.decide(Scene(hp=13, substitute=True), 121.55).keys == ('替身',)
    plan.decide(Scene(hp=12, substitute=True), 121.85)
    plan.decide(Scene(hp=12, substitute=True), 122.2)
    assert plan.decide(Scene(hp=9, substitute=True), 122.45).keys == ('替身',)
    on_fire = Scene(hp=9, substitute=True, player=(583, 340), danger=292)
    assert plan.decide(on_fire, 123.36).move[:2] == (0, 1)


def test_fire_corrects_a_short_diagonal_once_using_the_new_pickup_position():
    plan = Strategy('烈炎秘境')
    first = Scene(player=(272, 334), pickup=(18, 418))
    assert plan.decide(first, 24.8).move[:2] == (-1, 1)
    close = Scene(player=(500, 394), pickup=(477, 422))
    assert '补走' in plan.decide(close, 26.9).reason
    assert '补走' not in plan.decide(close, 27.5).reason


@pytest.mark.parametrize('change', [dict(scroll=True), dict(danger=420), dict(pickup=None), dict(player=None)])
def test_fire_abandons_correction_if_the_scene_changed(change):
    plan = Strategy('烈炎秘境')
    assert plan.decide(Scene(player=(272, 334), pickup=(18, 418)), 24.8).move
    current = dict(player=(500, 394), pickup=(477, 422))
    assert '补走' not in plan.decide(Scene(**(current | change)), 26.9).reason


@pytest.mark.parametrize('feet', [None, (770, 365), (181, 324)])
def test_poison_scroll_glow_does_not_hide_feet_by_the_controls(feet):
    from naruto_daily.secret_realm.hud import _templates

    hsv = np.zeros((540, 960, 3), np.uint8)
    # 两名施术者在同一列。下面的卷轴仍然可见，上面只剩一圈淡蓝色光效。
    cv2.ellipse(hsv, (196, 284), (44, 15), 0, 0, 360, (100, 94, 211), 6)
    if feet:
        cv2.ellipse(hsv, feet, (48, 14), 0, 0, 180, (93, 215, 234), 7)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    icon = _templates()['caster_drop']
    h, w = icon.shape
    x, y = 169-w//2, 385-h//2
    screen[y:y+h, x:x+w] = icon[:, :, None]
    seen = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')
    assert seen.pickup == (169, 430)
    if feet:
        assert seen.player == pytest.approx(feet, abs=6)
    else:
        assert seen.player is None


@pytest.mark.parametrize('feet, original', [
    (None, (122, 338)), ((700, 400), (122, 338)), ((260, 472), (260, 472)),
])
def test_poison_does_not_follow_glow_when_only_the_scroll_center_is_visible(feet, original):
    from naruto_daily.secret_realm.hud import _templates

    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (122, 338), (44, 15), 0, 0, 360, (100, 94, 211), 6)
    hsv[494:506, 185:537] = (10, 233, 212)
    if feet:
        cv2.ellipse(hsv, feet, (48, 14), 0, 0, 180, (93, 215, 234), 7)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    # 单凭淡蓝色不能排除脚环，确认卷心后才改找另一处。
    before = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')
    assert before.player == pytest.approx(original, abs=4)
    screen[307:330, 149:172] = _templates()['caster_drop'][5:28, 6:29, None]
    seen = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')
    assert seen.pickup is None and seen.drop is None
    if feet:
        assert seen.player == pytest.approx(feet, abs=6)
    else:
        assert seen.player is None


@pytest.mark.parametrize('upper,lower,boss,found', [
    (True, True, True, True),
    (False, True, True, False),
    (True, False, True, False),
    (True, True, False, False),
])
def test_poison_recovers_player_from_two_arcs_behind_skill_buttons(upper, lower, boss, found):
    hsv = np.zeros((540, 960, 3), np.uint8)
    if upper:
        cv2.ellipse(hsv, (794, 346), (49, 19), 0, 185, 243, (93, 215, 234), 5)
    if lower:
        cv2.ellipse(hsv, (794, 346), (49, 19), 0, 25, 93, (93, 215, 234), 6)
    if boss:
        cv2.ellipse(hsv, (468, 346), (46, 15), 0, 0, 360, (4, 220, 235), -1)
        cv2.ellipse(hsv, (468, 346), (23, 9), 0, 0, 360, (21, 135, 247), -1)
    hsv[494:506, 218:537] = (10, 233, 212)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    seen = observe(screen, blank(), '毒风秘境')
    if found:
        assert seen.player == pytest.approx((794, 346), abs=7)
        assert Strategy('毒风秘境').decide(seen, 70).move[0] == -1
    else:
        assert seen.player is None


@pytest.mark.parametrize('missing', [None, 'belt', 'shirt', 'pants', 'left', 'right', 'boss_bar', 'wall'])
def test_poison_requires_both_red_arcs_and_belt_when_skill_button_covers_boss(missing):
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (295, 344), (46, 15), 0, 0, 360, (93, 215, 234), 7)
    if missing != 'boss_bar':
        hsv[494:506, 218:537] = (10, 233, 212)
    if missing == 'wall':
        hsv[54:476, 550:559] = (148, 180, 210)
    if missing != 'belt':
        hsv[278:298, 730:768] = (139, 36, 218)
    if missing != 'shirt':
        hsv[250:278, 735:765] = (131, 133, 86)
    if missing != 'pants':
        hsv[298:330, 735:765] = (131, 133, 86)
    if missing != 'left':
        cv2.ellipse(hsv, (713, 372), (16, 11), 0, 0, 360, (4, 195, 211), -1)
    if missing != 'right':
        cv2.ellipse(hsv, (809, 372), (11, 11), 0, 0, 360, (4, 195, 211), -1)
    scene = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '毒风秘境')
    assert scene.player
    if missing is None:
        assert scene.enemy == (749, 372)
        assert Strategy('毒风秘境').decide(scene, 70).move[0] == 1
    else:
        assert scene.enemy is None


def test_poison_tornado_across_the_boss_cannot_reverse_the_player():
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (744, 314), (45, 15), 0, 0, 360, (101, 98, 212), 6)
    cv2.ellipse(hsv, (382, 344), (49, 14), 0, 0, 180, (93, 218, 234), 7)
    cv2.ellipse(hsv, (598, 332), (46, 15), 0, 0, 360, (4, 220, 235), -1)
    cv2.ellipse(hsv, (598, 332), (23, 9), 0, 0, 360, (21, 135, 247), -1)
    hsv[494:506, 218:537] = (10, 233, 212)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    screen[462:535, 120:218] = PATCHES['bar13'][:, :, None]
    seen = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')
    assert seen.enemy == pytest.approx((598, 332), abs=6)
    assert seen.player == pytest.approx((382, 344), abs=5)


@pytest.mark.parametrize('x, y, wind, legs, visible', [
    (128, 290, True, False, False),   # 左侧旋风，红带刚消失
    (450, 408, True, False, False),   # 同排远处的旋风
    (652, 293, True, False, False),   # 纵向换排也要复查
    (128, 290, True, True, True),     # 真身站在旋风前
    (128, 290, False, False, True),   # 普通脚环
    (582, 414, True, False, True),    # 连击时的近身白光
])
def test_poison_checks_distant_red_rings_for_wind_before_chasing(x, y, wind, legs, visible):
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (653, 412), (46, 15), 0, 0, 360, (93, 215, 234), 7)
    if wind:
        hsv[y-70:y-31, x-65:x+80] = (15, 18, 240)
    if legs:
        hsv[y-65:y-16, x-13:x+3] = (116, 132, 85)
    cv2.ellipse(hsv, (x, y), (46, 15), 0, 0, 360, (4, 220, 235), -1)
    cv2.ellipse(hsv, (x, y), (23, 9), 0, 0, 360, (21, 135, 247), -1)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    seen = observe(screen, gray, '毒风秘境')
    assert seen.player == pytest.approx((653, 412), abs=6)
    if visible:
        assert seen.enemy == pytest.approx((x, y), abs=6)
    else:
        assert seen.enemy is None
        assert observe(screen, gray, '阴阳秘境').enemy == pytest.approx((x, y), abs=6)


@pytest.mark.parametrize('x, y, width, visible', [
    (900, 520, 960, False), (705, 524, 790, False),
    (90, 482, 910, False), (90, 482, 90, True),
    (900, 520, 130, True), (705, 524, 0, True),
    (610, 412, 960, True),
])
def test_poison_bottom_wind_arrows_do_not_act_like_a_boss_ring(x, y, width, visible):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[516:, :width] = (6, 170, 135)
    cv2.ellipse(hsv, (x, y), (46, 15), 0, 0, 360, (4, 220, 235), -1)
    cv2.ellipse(hsv, (x, y), (23, 9), 0, 0, 360, (21, 135, 247), -1)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    assert observe(screen, gray, '阴阳秘境').enemy == pytest.approx((x, y), abs=6)
    assert bool(observe(screen, gray, '毒风秘境').enemy) is visible


@pytest.mark.parametrize('x,y,leg,visible', [
    (250, 526, False, False), (250, 526, True, True),
    (750, 526, False, True), (250, 382, False, True),
])
def test_poison_checks_the_tornado_base_under_the_health_bar(x, y, leg, visible):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[y-98:y-20, x-81:x+82] = (0, 12, 201)
    if leg:
        hsv[y-78:y-24, x-12:x+1] = (122, 71, 67)
    cv2.ellipse(hsv, (x, y), (46, 15), 0, 0, 360, (4, 220, 235), -1)
    cv2.ellipse(hsv, (x, y), (23, 9), 0, 0, 360, (21, 135, 247), -1)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    assert observe(screen, gray, '阴阳秘境').enemy == pytest.approx((x, y), abs=6)
    assert bool(observe(screen, gray, '毒风秘境').enemy) is visible


def test_poison_faded_scroll_requires_cyan_at_the_matching_core():
    from naruto_daily.secret_realm.hud import _templates, poison_scroll_glow

    gray = blank()
    gray[274:297, 788:811] = _templates()['caster_drop'][5:28, 6:29]
    gray[274:277, 788:811] = 202
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[270:292, 735:760] = (92, 123, 211)
    assert not poison_scroll_glow(gray, hsv, (760, 270))
    hsv[276:296, 790:810] = (92, 123, 211)
    assert poison_scroll_glow(gray, hsv, (760, 270))


@pytest.mark.parametrize('left', [False, True])
@pytest.mark.parametrize('bars, ring, wrap, leg, visible', [
    (6, True, True, True, True),
    (6, False, True, True, False),  # 分身
    (6, True, False, True, False),
    (6, True, True, False, False),  # 白色伤害数字
    (12, True, True, True, False),  # 仍可能是墙外施术者
])
def test_poison_tracks_only_the_real_puppet_at_the_edge(left, bars, ring, wrap, leg, visible):
    hsv = np.zeros((540, 960, 3), np.uint8)
    if leg:
        hsv[327:369, 916:929] = (122, 71, 67)
    if wrap:
        hsv[342:354, 917:927] = (0, 0, 204)
    if ring:
        cv2.ellipse(hsv, (963, 381), (33, 13), 0, 0, 360, (4, 195, 211), 7)
    if left:
        hsv = cv2.flip(hsv, 1)
    cv2.ellipse(hsv, (520, 380), (46, 15), 0, 0, 360, (93, 215, 234), 7)
    hsv[494:506, 218:537] = (10, 233, 212)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    screen[462:535, 120:218] = PATCHES['bar'+str(bars)][:, :, None]
    seen = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')
    assert seen.player and seen.bars == bars
    if visible:
        assert seen.enemy == pytest.approx((6 if left else 954, 381), abs=3)
    else:
        assert seen.enemy is None


@pytest.mark.parametrize('left', [False, True])
@pytest.mark.parametrize('height,visible', [(13, False), (21, True)])
def test_poison_checks_wrap_over_red_arc_but_ignores_a_thin_tornado_rim(left, height, visible):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[325:325+height, 934:] = (4, 195, 211)
    hsv[306:348, 914:927] = (122, 71, 67)
    hsv[322:334, 915:926] = (0, 0, 204)
    if left:
        hsv = cv2.flip(hsv, 1)
    cv2.ellipse(hsv, (520, 338), (46, 15), 0, 0, 360, (93, 215, 234), 7)
    hsv[494:506, 218:537] = (10, 233, 212)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    screen[462:535, 120:218] = PATCHES['bar6'][:, :, None]
    scene = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')
    assert scene.player and scene.bars == 6
    if visible:
        assert scene.enemy == (6 if left else 954, 335)
    else:
        assert scene.enemy is None


@pytest.mark.parametrize('left', [False, True])
@pytest.mark.parametrize('missing,bars,visible', [
    ('', 6, True), ('', 10, False), ('center', 6, False), ('wrap', 6, False),
    ('ring', 6, False), ('thin', 6, False), ('warning', 6, False),
])
def test_poison_checks_visible_boss_against_an_opposite_clone_arrow(left, missing, bars, visible):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[326:368, 12:25] = (122, 71, 67)
    if missing != 'wrap':
        hsv[344:354, 13:24] = (0, 0, 204)
    if missing != 'ring':
        height = {'thin': 8, 'warning': 35}.get(missing, 19)
        cv2.ellipse(hsv, (10, 381), (46, height), 0, 0, 360, (4, 195, 211), -1)
    if missing != 'center':
        cv2.ellipse(hsv, (10, 381), (22, 8), 0, 0, 360, (21, 135, 237), -1)
    arrow = np.zeros((60, 50, 3), np.uint8)
    cv2.fillPoly(arrow, [np.int32([(7, 8), (46, 34), (7, 59), (16, 34)])], (10, 215, 220))
    if left:
        hsv[240:300, 815:865] = arrow
    else:
        hsv = cv2.flip(hsv, 1)
        hsv[240:300, 24:74] = cv2.flip(arrow, 1)
    hsv[494:506, 218:537] = (10, 233, 212)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    screen[462:535, 120:218] = PATCHES['bar'+str(bars)][:, :, None]
    scene = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')
    assert scene.arrow == (1 if left else -1)
    assert scene.bars == bars and scene.player is None
    if visible:
        assert scene.enemy == pytest.approx((6 if left else 954, 381), abs=2)
    else:
        assert scene.enemy is None


@pytest.mark.parametrize('side', [-1, 1])
@pytest.mark.parametrize('missing', ['', 'player', 'leg', 'shoe', 'center', 'ring'])
def test_poison_running_puppet_needs_player_and_both_sides_of_diagonal_wrap(side, missing):
    hsv = np.zeros((540, 960, 3), np.uint8)
    if missing != 'player':
        cv2.ellipse(hsv, (292, 376), (46, 15), 0, 0, 360, (93, 215, 234), 7)
    if missing != 'ring':
        cv2.ellipse(hsv, (11, 443), (46, 20), 0, 0, 360, (4, 195, 211), -1)
    if missing != 'center':
        cv2.ellipse(hsv, (11, 443), (22, 8), 0, 0, 360, (21, 135, 237), -1)
    if missing != 'leg':
        hsv[405:420, 22:32] = (122, 71, 67)
    hsv[420:430, 15:25] = (0, 0, 204)
    if missing != 'shoe':
        hsv[430:438, 8:18] = (122, 71, 67)
    if side == 1:
        hsv = cv2.flip(hsv, 1)
    hsv[494:506, 218:537] = (10, 233, 212)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    screen[462:535, 120:218] = PATCHES['bar6'][:, :, None]
    scene = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')
    assert bool(scene.player) == (missing != 'player')
    if missing:
        assert scene.enemy is None
    else:
        assert scene.enemy == pytest.approx((6 if side == -1 else 954, 443), abs=3)


@pytest.mark.parametrize('effect', ['visible', 'bottom', 'glow', 'bright', 'scroll', 'no_boss', 'unknown'])
def test_poison_recovers_the_right_half_of_a_ring_only_below_dark_blue_clothing(effect):
    hsv = np.zeros((540, 960, 3), np.uint8)
    if effect != 'no_boss':
        cv2.ellipse(hsv, (348, 374), (46, 15), 0, 0, 360, (4, 220, 235), -1)
        cv2.ellipse(hsv, (348, 374), (23, 9), 0, 0, 360, (21, 135, 247), -1)
    cyan = (93, 215, 234)
    cv2.ellipse(hsv, (800, 371), (54, 19), 0, -30, 90, cyan, 7)
    if effect == 'bottom':  # 只剩下弧，无法确认半环
        hsv[330:369, 760:870] = 0
    if effect == 'glow':
        hsv[363:381, 810:851] = cyan
    if effect != 'scroll':  # 卷轴的青色底光上方没有衣摆
        hsv[288:340, 785:818] = (117, 85, 58)
    if effect == 'bright':
        hsv[282:346, 756:844] = (0, 0, 205)
    hsv[494:506, 218:537] = (10, 233, 212)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    if effect != 'unknown':
        screen[462:535, 120:218] = PATCHES['bar6'][:, :, None]
    scene = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')
    if effect == 'visible':
        assert scene.player == pytest.approx((800, 371), abs=4)
        assert scene.enemy == pytest.approx((348, 374), abs=4)
    else:
        assert scene.player is None


@pytest.mark.parametrize('row,upper,ring,found', [
    (335, True, True, True),
    (424, True, True, False),  # 两排错开
    (335, False, True, False),  # 只剩脚环下弧
    (335, True, False, False),  # 分身没有红圈
])
def test_poison_pairs_partial_player_ring_with_boss_at_right_edge(row, upper, ring, found):
    hsv = np.zeros((540, 960, 3), np.uint8)
    if upper:
        cv2.ellipse(hsv, (794, 346), (49, 19), 0, 185, 243, (93, 215, 234), 5)
    cv2.ellipse(hsv, (794, 346), (49, 19), 0, 25, 93, (93, 215, 234), 6)
    hsv[row-29:row+13, 914:927] = (122, 71, 67)
    hsv[row-13:row-1, 915:926] = (0, 0, 204)
    if ring:
        hsv[row-10:row+11, 934:] = (4, 195, 211)
    hsv[494:506, 218:537] = (10, 233, 212)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    screen[462:535, 120:218] = PATCHES['bar6'][:, :, None]
    scene = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')
    if found:
        assert scene.player == pytest.approx((794, 346), abs=7)
        assert scene.enemy == (954, row)
    else:
        assert scene.player is scene.enemy is None


@pytest.mark.parametrize('feet', [None, (700, 400), (260, 472)])
def test_poison_ignores_tornado_and_recovers_player_on_either_side_of_wall(feet):
    screen = np.full((540, 960, 3), (44, 95, 123), np.uint8)
    screen[:, 550:] = (90, 51, 76)
    screen[54:476, 550:559] = (182, 57, 210)
    hsv = cv2.cvtColor(screen, cv2.COLOR_BGR2HSV)
    # 墙外的旋风也有蓝色椭圆。墙内角色可能被技能键挡住，或用位移技能穿过墙。
    cv2.ellipse(hsv, (100, 320), (44, 15), 0, 0, 360, (105, 88, 211), 6)
    if feet:
        cv2.ellipse(hsv, feet, (48, 14), 0, 0, 180, (93, 215, 234), 7)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    seen = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')
    assert seen.wall and seen.outside == -1
    if feet:
        assert seen.player == pytest.approx(feet, abs=6)
    else:
        assert seen.player is None


@pytest.mark.parametrize('feet', [None, (458, 369), (872, 420)])
def test_poison_after_wall_finds_lower_arc_instead_of_high_tornado(feet):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[496:505, 182:552] = (5, 226, 199)
    cv2.ellipse(hsv, (304, 238), (44, 15), 0, 0, 360, (105, 88, 211), 6)
    if feet:
        cv2.ellipse(hsv, feet, (48, 14), 0, 0, 180, (94, 220, 235), 7)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    seen = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')
    assert seen.boss_bar and seen.wall is None
    if feet:
        assert seen.player == pytest.approx(feet, abs=6)
    else:
        assert seen.player is None


@pytest.mark.parametrize('row', [290, 335, 390, 434, 436])
def test_poison_caster_blue_seal_is_not_a_player_and_cannot_trigger_pickup(row):
    screen = np.full((540, 960, 3), (44, 95, 123), np.uint8)
    screen[:, 525:] = (90, 51, 76)
    screen[54:476, 525:534] = (182, 57, 210)
    cv2.ellipse(screen, (205, row), (44, 15), 0, 0, 360, (255, 196, 18), 6)
    seen = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')
    assert seen.wall and seen.player is None
    s = Strategy('毒风秘境')
    cmd = s.decide(Scene(player=(380, 300), pickup=(250, 310), wall=310, outside=-1), 10)
    assert '掉落' not in cmd.reason
    s.dueling_boss = True
    s.wall_since = None
    cmd = s.decide(Scene(player=(330, 280), danger=263, pickup=(450, 285)), 13)
    assert '红带' in cmd.reason and cmd.move[1] == 1


@pytest.mark.parametrize('side', [-1, 1])
def test_poison_chases_the_boss_instead_of_turning_back_to_a_distant_scroll(side):
    def after_seal():
        plan = Strategy('毒风秘境')
        plan.decide(Scene(cue='venom', arrow=side), 5.)
        return plan

    behind = (480-220*side, 420)
    field = dict(player=(480, 370), pickup=behind)
    assert after_seal().decide(Scene(**field, arrow=side), 5.3).move == (side, 0, 1150)
    assert not after_seal().decide(Scene(**field), 5.3).move
    # 真身重新出现时，以脚环为准。贴身和顺路的卷轴仍然可以捡。
    target = (480+300*side, 370)
    assert after_seal().decide(Scene(**field, enemy=target, arrow=-side), 5.3).move[0] == side
    for dx in (-84, 220):
        nearby = Scene(player=(480, 370), pickup=(480+dx*side, 420), arrow=side)
        assert '掉落秘卷' in after_seal().decide(nearby, 5.3).reason


@pytest.mark.parametrize('name, trapped', [('yellow', True), ('blue', True), ('damage', False), ('spray', False)])
def test_water_prison_accepts_two_shapes_with_no_visible_feet(name, trapped):
    from naruto_daily.secret_realm.vision import _bubble
    colors = np.array([(0, 0, 0), (94, 146, 240), (35, 129, 223)], np.uint8)
    assert _bubble(colors[PATCHES['bubble_' + name]]) is trapped


def test_water_siphon_recognizes_the_thin_rim_around_a_lifted_player():
    from naruto_daily.secret_realm.vision import _bubble
    screen = np.zeros((270, 480, 3), np.uint8)
    for x in range(30, 390, 60):
        cv2.circle(screen, (x, 150), 9, (42, 75, 235), 2)
    assert not _bubble(screen)
    cv2.ellipse(screen, (121, 106), (47, 46), 0, 16, 236, (42, 75, 235), 6)
    cv2.ellipse(screen, (121, 106), (47, 46), 0, 247, 359, (10, 10, 251), 6)
    assert _bubble(screen)


@pytest.mark.parametrize('color,caught', [
    ((42, 105, 241), True), ((0, 0, 255), False), ((28, 94, 236), False),
])
def test_water_prison_cut_off_at_the_top_needs_a_colored_arc(color, caught):
    from naruto_daily.secret_realm.vision import _bubble
    hsv = np.zeros((270, 480, 3), np.uint8)
    cv2.circle(hsv, (195, 12), 46, color, 6)
    assert _bubble(hsv, feet=(390, 342)) is caught


@pytest.mark.parametrize('side,hue,value,expected', [
    (-1, 91, 212, (310, 495)), (1, 91, 212, (310, 495)),
    (0, 91, 212, None),   # 只有正上方的亮点，没有侧弧
    (-1, 96, 131, None),  # 河水
    (1, 105, 220, None),  # 蓝色道具
])
def test_water_feet_split_by_the_boss_bar_need_both_arcs(side, hue, value, expected):
    from naruto_daily.secret_realm.vision import _water_feet_behind_bar
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[512:517, 286:334] = (hue, 190, value)
    x = 310+side*42
    hsv[479:491, x-6:x+6] = (hue, 190, value)
    assert _water_feet_behind_bar(hsv) == expected


@pytest.mark.parametrize('hidden, hue, width, bubbles, found', [
    ('', 93, 5, 6, True), ('left', 93, 5, 6, False), ('right', 93, 5, 6, False),
    ('', 105, 5, 6, False), ('', 93, -1, 6, False), ('', 93, 5, 0, False),
    ('body', 93, 5, 6, False), ('splash', 93, 5, 6, False),
])
def test_water_uses_both_side_arcs_above_substitute_only_when_bubbles_are_visible(
        hidden, hue, width, bubbles, found):
    hsv = np.zeros((540, 960, 3), np.uint8)
    if hidden != 'body':
        value = 195 if hidden == 'splash' else 60
        cv2.rectangle(hsv, (619, 382), (690, 425), (95, 70, value), -1)
    cv2.ellipse(hsv, (654, 451), (54, 19), 0, 0, 360, (hue, 111, 193), width)
    cv2.circle(hsv, (649, 478), 31, 0, -1)
    if hidden == 'left':
        hsv[:, :636] = 0
    if hidden == 'right':
        hsv[:, 680:] = 0
    for i in range(bubbles):
        cv2.circle(hsv, (214+34*i, 339+(i % 2)*53), 9, (50, 134, 235), 3)
    seen = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '水牢秘境')
    assert seen.player == ((654, 451) if found else None)
    if found:
        assert Strategy('水牢秘境').decide(seen, 80).move == (0, -1, 1269)


@pytest.mark.parametrize('x, cue, hidden, found', [
    (557, 'black', '', True),     # 首领头像两侧
    (650, 'black', '', True),     # 替身键两侧
    (755, 'black', '', True),     # 一技能两侧
    (557, 'black', 'left', False),
    (650, 'black', 'legs', False),
    (557, 'white', '', False),
    (650, None, '', False),
])
def test_black_circle_crossing_finds_covered_feet_on_the_right(x, cue, hidden, found):
    hsv = np.zeros((540, 960, 3), np.uint8)
    if cue:
        hsv[105:149, 250:695] = cv2.cvtColor(PATCHES[cue], cv2.COLOR_BGR2HSV)
    if hidden != 'legs':
        cv2.rectangle(hsv, (x-42, 405), (x+44, 451), (95, 70, 60), -1)
    cv2.ellipse(hsv, (x, 475), (54, 19), 0, 0, 360, (93, 100, 202), 5)
    cv2.circle(hsv, (x, 478), 29, 0, -1)
    if hidden == 'left':
        hsv[450:, :x] = 0
    scene = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '阴阳秘境')
    assert scene.player == ((x, 475) if found else None)
    if found:
        plan = Strategy('阴阳秘境')
        plan.color, plan.color_step, plan.color_at = 'black', 3, 66.9
        assert plan.decide(scene, 72.2).move == (-1, 0, min(1370, (x-133)*3+90))


@pytest.mark.parametrize('realm,saturation,show_stone,enemy_y,cut,found', [
    ('落岩秘境', 111, True, 480, False, True),
    ('落岩秘境', 111, False, 480, False, False),
    ('落岩秘境', 193, True, 480, True, False),
    ('雷霆秘境', 193, False, 480, False, True),
    ('雷霆秘境', 193, False, 330, False, False),
    ('雷霆秘境', 111, False, 480, False, False),
    ('雷霆秘境', 193, False, 480, True, False),
])
def test_skill_buttons_cover_the_feet_during_statues_and_low_lightning_attacks(
        realm, saturation, show_stone, enemy_y, cut, found):
    from naruto_daily.secret_realm.hud import _templates

    gray = blank()
    if show_stone:
        gray[331:379, 393:425] = _templates()['stone']
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.rectangle(hsv, (608, 405), (694, 451), (95, 70, 60), -1)
    cv2.ellipse(hsv, (650, 475), (54, 19), 0, 0, 360, (93, saturation, 202), 5)
    cv2.circle(hsv, (649, 478), 29, 0, -1)
    if cut:
        hsv[476:, 555:750] = 0
    if realm == '雷霆秘境':
        cv2.ellipse(hsv, (214, enemy_y), (50, 18), 0, 0, 360, (4, 200, 235), -1)
        cv2.ellipse(hsv, (214, enemy_y), (19, 7), 0, 0, 360, (24, 151, 254), -1)
    scene = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), gray, realm)
    assert scene.player == ((650, 475) if found else None)


@pytest.mark.parametrize('upper,bottom,expected', [
    (110, 320, None),   # 上排泡群的下沿
    (None, 320, 264),   # 下排下半部分被特效挡住
    (510, 320, 264),    # 另一侧还有一排
    (110, 410, 264),    # 正上方有泡，下方也有
])
def test_water_does_not_walk_up_into_the_edge_of_an_upper_cluster(upper, bottom, expected):
    from naruto_daily.secret_realm.vision import _lower_bubbles
    hsv = np.zeros((540, 960, 3), np.uint8)
    if upper is not None:
        for i in range(8):
            cv2.circle(hsv, (upper+29*i, 125+32*(i % 3)), 9, (50, 134, 235), 3)
    # 下方只露出五个黄圈。还原画面中两侧与最靠下的小泡位置。
    for p in [(264, bottom), (305, 308), (163, 283), (250, 274), (335, 273)]:
        cv2.circle(hsv, p, 9, (44, 130, 235), 2)
    assert _lower_bubbles(hsv) == expected


@pytest.mark.parametrize('count,hue,dy,gap,radius,expected', [
    (8, 97, 36, 31, 6, 523), (7, 55, 36, 31, 6, 508),
    (6, 97, 36, 31, 6, None),   # 零散水花
    (8, 9, 36, 31, 6, None),    # 奥义动画
    (8, 97, 0, 31, 6, None),    # 一排数字
    (8, 97, 36, 66, 6, None),   # 相距过远
    (8, 97, 36, 31, 13, None),  # 按钮光圈
])
def test_water_faint_bubbles_before_they_turn_yellow(count, hue, dy, gap, radius, expected):
    from naruto_daily.secret_realm.vision import _faint_bubbles, _lower_bubbles
    hsv = np.full((540, 960, 3), (hue, 95, 113), np.uint8)
    for i in range(count):
        x, y = 415+gap*i, 335+dy*(i % 3)
        cv2.circle(hsv, (x, y), radius, (62, 95, 170), 2, cv2.LINE_AA)
        cv2.circle(hsv, (x-3, y-4), 2, (62, 95, 200), cv2.FILLED, cv2.LINE_AA)
    assert _lower_bubbles(hsv) is None
    assert _faint_bubbles(hsv, upper=False) == expected


@pytest.mark.parametrize('hue,dy,count,expected', [
    (54, 36, 9, 423), (97, 36, 7, 392),
    (10, 36, 9, None), (54, 0, 9, None), (54, 36, 6, None),
])
def test_water_upper_lane_at_end_of_ultimate(hue, dy, count, expected):
    from naruto_daily.secret_realm.vision import _faint_bubbles, _upper_bubbles
    hsv = np.full((540, 960, 3), (hue, 95, 83), np.uint8)
    for i in range(count):
        x, y = 299+31*i, 144+dy*(i % 3)
        cv2.circle(hsv, (x, y), 8, (62, 95, 142), 2, cv2.LINE_AA)
        cv2.circle(hsv, (x-4, y-5), 2, (62, 95, 165), cv2.FILLED, cv2.LINE_AA)
    assert _upper_bubbles(hsv) is None
    assert _faint_bubbles(hsv, upper=True) == expected
    assert _faint_bubbles(hsv, upper=False) is None


@pytest.mark.parametrize('count,hue,expected', [(8, 50, 206), (5, 50, None), (10, 18, None)])
def test_water_upper_lane_requires_a_cluster_of_green_rings(count, hue, expected):
    from naruto_daily.secret_realm.vision import _upper_bubbles
    hsv = np.zeros((540, 960, 3), np.uint8)
    for i in range(count):
        cv2.circle(hsv, (105+29*i, 130+32*(i % 3)), 9, (hue, 134, 235), 3)
    assert _upper_bubbles(hsv) == expected


@pytest.mark.parametrize('count,color,expected', [
    (8, (50, 134, 235), 206), (7, (50, 134, 235), None),
    (8, (0, 0, 250), None), (8, (18, 134, 235), None),
])
def test_water_partial_bubbles_need_color_in_each_rim(count, color, expected):
    from naruto_daily.secret_realm.vision import _upper_bubbles
    hsv = np.zeros((540, 960, 3), np.uint8)
    for i in range(count):
        cv2.ellipse(hsv, (105+29*i, 130+32*(i % 3)), (11, 11), 0, 10, 200, color, 2)
    assert _upper_bubbles(hsv) == expected


@pytest.mark.parametrize('upper_count,expected', [(8, 206), (6, None)])
def test_water_separates_a_distant_lower_wave_from_the_upper_lane(upper_count, expected):
    from naruto_daily.secret_realm.vision import _upper_bubbles
    hsv = np.zeros((540, 960, 3), np.uint8)
    for i in range(upper_count):
        cv2.circle(hsv, (105+29*i, 130+32*(i % 3)), 9, (50, 134, 235), 3)
    for i in range(5):
        cv2.circle(hsv, (675+29*i, 240), 9, (50, 134, 235), 3)
    assert _upper_bubbles(hsv) == expected


@pytest.mark.parametrize('count, left, dy, hue, expected', [
    (5, 791, 36, 50, 855), (4, 825, 36, 50, None), (5, 628, 36, 50, None),
    (5, 791, 15, 50, None), (5, 791, 36, 25, None),
])
def test_water_can_see_half_a_wave_entering_from_the_upper_right(count, left, dy, hue, expected):
    from naruto_daily.secret_realm.vision import _upper_bubbles
    hsv = np.zeros((540, 960, 3), np.uint8)
    for i in range(count):
        cv2.circle(hsv, (left+32*i, 105+dy*(i % 3)), 9, (hue, 134, 235), 3)
    assert _upper_bubbles(hsv) is None
    assert _upper_bubbles(hsv, right_edge=True) == expected


def test_water_avoids_upper_wave_and_does_not_immediately_go_back():
    plan = Strategy('水牢秘境')
    scene = Scene(player=(421, 385), upper_bubbles_x=167, bars=6)
    assert plan.decide(scene, 68.4).move == (0, 1, 720)
    target = Scene(player=(423, 452), enemy=(538, 342))
    assert plan.decide(target, 69.6).keys
    assert plan.decide(target, 71).move == (0, -1, 720)


def test_water_avoids_crossing_between_overlapping_waves_and_prioritizes_escape():
    plan = Strategy('水牢秘境')
    waves = dict(player=(351, 374), bubbles_x=358, upper_bubbles_x=255, bars=3)
    assert plan.decide(Scene(**waves), 92.3).keys
    held = Scene(**waves, trapped=True, substitute=True)
    assert plan.decide(held, 92.5).keys == ('替身',)


@pytest.mark.parametrize('first, second, gap, lower, dodge', [
    (861, 847, .14, None, True),    # 右上刚进场，角色还在打分身
    (950, 934, .32, None, True),
    (847, 861, .14, None, False),   # 正在远离
    (861, 858, .14, None, False),   # 泡心晃动
    (861, 727, .14, None, False),   # 突然换目标
    (861, 847, .61, None, False),
    (861, 847, .14, 635, False),    # 下排同时来泡
])
def test_water_checks_motion_before_leaving_the_upper_lane(first, second, gap, lower, dodge):
    plan = Strategy('水牢秘境')
    plan.opening, plan.progress_at = 1, 102
    assert plan.decide(Scene(player=(579, 283), upper_bubbles_x=first), 103).keys
    now = Scene(player=(579, 283), upper_bubbles_x=second, bubbles_x=lower)
    command = plan.decide(now, 103+gap)
    assert command.move == ((0, 1, 1350) if dodge else None)


@pytest.mark.parametrize('player, moved, escaped', [
    ((654, 330), False, False), ((543, 330), False, False), ((579, 410), False, False),
    ((580, 330), True, False), ((580, 330), False, True),
])
def test_water_does_not_mistake_camera_or_player_motion_for_incoming_bubbles(player, moved, escaped):
    plan = Strategy('水牢秘境')
    plan.opening, plan.progress_at = 1, 102
    plan.decide(Scene(player=(579, 330), upper_bubbles_x=861), 103)
    if moved:
        plan.last_move = 103
    if escaped:
        plan.last_escape = 103
    assert plan.decide(Scene(player=player, upper_bubbles_x=847), 103.16).keys


@pytest.mark.parametrize('time,feet,center', [
    (14, (411, 340), 224), (66, (411, 430), 224), (66, (411, 345), 730), (66, (700, 345), 130),
])
def test_water_does_not_chase_upper_wave_or_leave_a_safe_lane(time, feet, center):
    plan = Strategy('水牢秘境')
    plan.opening = 1
    plan.progress_at = time-1
    assert plan.decide(Scene(player=feet, upper_bubbles_x=center, bars=3), time).keys


@pytest.mark.parametrize('count, height, near', [(6, 385, True), (3, 385, False), (6, 160, False)])
def test_water_reads_a_group_of_small_bubbles_in_the_lower_lane(count, height, near):
    hsv = np.zeros((540, 960, 3), np.uint8)
    for i in range(count):
        cv2.circle(hsv, (410 + i*31, height + 20*(i%2)), 9, (32, 126, 247), 3)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    scene = observe(screen, blank(), '水牢秘境')
    assert (scene.bubbles_x is not None) == near
    assert not scene.trapped
    assert observe(screen, blank(), '雷霆秘境').bubbles_x is None


def test_water_steps_away_from_approaching_bubbles_before_the_grab():
    plan = Strategy('水牢秘境')
    plan.opening = 1
    danger = Scene(player=(350, 409), bubbles_x=636)
    assert plan.decide(danger, 28).move == (0, -1, 891)
    assert '小气泡' not in plan.decide(danger, 29).reason
    assert '小气泡' not in plan.decide(Scene(player=(350, 310), bubbles_x=335), 34).reason
    plan.progress_at = 38.5
    assert '小气泡' not in plan.decide(Scene(player=(350, 410), bubbles_x=812), 39).reason
    assert plan.decide(Scene(bubbles_x=481), 39.7).move[:2] == (0, -1)
    assert '小气泡' not in plan.decide(Scene(bubbles_x=481), 45).reason
    held = Scene(player=(350, 424), bubbles_x=405, trapped=True, substitute=True)
    assert plan.decide(held, 46).keys == ('替身',)


@pytest.mark.parametrize('side', [-1, 1])
def test_water_leaves_the_bottom_lane_early_for_an_approaching_wave(side):
    plan = Strategy('水牢秘境')
    plan.opening = 1
    plan.progress_at = 30
    feet = (480, 453)
    assert not plan.decide(Scene(player=feet, bubbles_x=480+411*side), 30.77).move
    # 技能特效短暂盖住脚环，沿用刚看清的位置。
    assert plan.decide(Scene(bubbles_x=480+402*side), 30.91).move == (0, -1, 1287)
    assert not plan.decide(Scene(player=feet, bubbles_x=480+310*side), 31.3).move


@pytest.mark.parametrize('before, after, y, dt, upper', [
    (391, 405, 438, .16, None), (403, 401, 438, .16, None),  # 远离或仅轻微抖动
    (422, -391, 438, .18, None), (422, 393, 438, .6, None),  # 不同侧或间隔太长
    (451, 437, 438, .18, None), (419, 390, 355, .18, None),
    (419, 390, 438, .18, 190),  # 上排还有气泡
])
def test_water_does_not_expand_the_dodge_range_without_a_clear_approach(before, after, y, dt, upper):
    plan = Strategy('水牢秘境')
    plan.opening = 1
    plan.progress_at = 80
    feet = (480, y)
    plan.decide(Scene(player=feet, bubbles_x=480+before), 80)
    cmd = plan.decide(Scene(player=feet, bubbles_x=480+after, upper_bubbles_x=upper), 80+dt)
    assert not cmd.move


@pytest.mark.parametrize('step', ['last_move', 'last_escape'])
def test_water_forgets_distance_from_before_moving_or_substituting(step):
    plan = Strategy('水牢秘境')
    plan.opening = 1
    plan.progress_at = 80
    plan.decide(Scene(player=(722, 430), bubbles_x=306), 80)
    setattr(plan, step, 80.05)
    assert not plan.decide(Scene(player=(693, 431), bubbles_x=316), 80.14).move


def test_water_does_not_dodge_using_feet_from_before_a_move():
    plan = Strategy('水牢秘境')
    assert plan.decide(Scene(player=(310, 445)), 2).move
    assert '小气泡' not in plan.decide(Scene(bubbles_x=475), 3.1).reason


def test_water_does_not_align_to_reflections_above_the_walkable_lane():
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (344, 240), (44, 15), 0, 0, 360, (100, 94, 211), 6)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    assert _ring(cv2.resize(hsv, (480, 270)), True)
    assert observe(screen, blank(), '水牢秘境').player is None
    cv2.ellipse(hsv, (704, 395), (48, 14), 0, 0, 180, (93, 215, 234), 7)
    seen = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '水牢秘境')
    assert seen.player == pytest.approx((704, 395), abs=6)


def test_water_does_not_miss_the_next_bubbles_after_an_unrelated_dodge():
    plan = Strategy('水牢秘境')
    plan.last_dodge = 29.48
    approach = Scene(player=(698, 420), bubbles_x=760)
    assert plan.decide(approach, 33.95).move[:2] == (0, -1)
    assert '小气泡' not in plan.decide(approach, 35.2).reason


@pytest.mark.parametrize('left, width, height, expected', [
    (540, 45, 197, 'water_jet'), (540, 5, 197, None), (540, 120, 197, None),
    (540, 45, 80, None), (220, 45, 197, None),
])
def test_water_jet_requires_a_tall_narrow_column_near_the_feet(left, width, height, expected):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[40:40+height, left:left+width] = (95, 98, 240)
    cv2.ellipse(hsv, (644, 395), (48, 14), 0, 0, 180, (93, 215, 234), 7)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    scene = observe(screen, blank(), '水牢秘境')
    assert scene.player and scene.cue == expected
    assert observe(screen, blank(), '雷霆秘境').cue != 'water_jet'


def test_water_jet_escape_requires_damage_while_stalled_and_waits_between_attempts():
    plan = Strategy('水牢秘境')
    plan.opening = 1
    plan.progress_at = 31
    for i, hp in enumerate((79, 79, 78, 77)):
        assert '替身' not in plan.decide(Scene(hp=hp, cue='water_jet', substitute=True), 31 + i).keys
    assert '替身' not in plan.decide(Scene(hp=77, cue='water_jet', substitute=True), 36).keys
    assert '替身' not in plan.decide(Scene(hp=76, cue='water_jet'), 36.5).keys
    assert '替身' not in plan.decide(Scene(hp=75, substitute=True), 37).keys
    last_dodge = plan.last_dodge
    assert plan.decide(Scene(hp=73, cue='water_jet', substitute=True), 37.5).keys == ('替身',)
    assert plan.last_dodge == last_dodge
    assert '替身' not in plan.decide(Scene(hp=71, cue='water_jet', substitute=True), 38).keys


def test_water_jet_keeps_the_escape_route_out_of_the_bubbles():
    plan = Strategy('水牢秘境')
    plan.progress_at = 30
    plan.health.extend((79, 78))
    scene = Scene(player=(609, 423), hp=76, substitute=True, cue='water_jet', bubbles_x=760)
    assert plan.decide(scene, 37).move[:2] == (0, -1)


def test_water_retries_once_if_getting_up_interrupted_the_first_dodge():
    plan = Strategy('水牢秘境')
    plan.opening = 1
    plan.decide(Scene(player=(268, 449), enemy=(380, 444)), 27)
    assert plan.decide(Scene(bubbles_x=534, enemy=(324, 448)), 27.1).move == (0, -1, 1251)
    assert not plan.decide(Scene(bubbles_x=487, enemy=(380, 444)), 28.7).move
    retry = plan.decide(Scene(player=(275, 409), bubbles_x=482), 28.9)
    assert retry.move == (0, -1, 891) and '补走' in retry.reason
    assert '小气泡' not in plan.decide(Scene(player=(275, 415), bubbles_x=391), 30.6).reason
    assert plan.decide(Scene(player=(271, 422), bubbles_x=451), 32.8).move[:2] == (0, -1)


@pytest.mark.parametrize('scene, delay', [
    (Scene(player=(275, 409), bubbles_x=482), 1),
    (Scene(player=(275, 392), bubbles_x=482), 1.8),
    (Scene(player=(275, 409), bubbles_x=540), 1.8),
    (Scene(player=(275, 409), bubbles_x=250), 1.8),
    (Scene(player=(275, 409), bubbles_x=482, upper_bubbles_x=330), 1.8),
    (Scene(player=(275, 409), bubbles_x=482, trapped=True), 1.8),
    (Scene(bubbles_x=482), 1.8),
])
def test_water_requires_fresh_feet_and_approaching_first_wave_to_retry(scene, delay):
    plan = Strategy('水牢秘境')
    assert plan.decide(Scene(player=(268, 449), bubbles_x=534), 27).move[:2] == (0, -1)
    assert '补走' not in plan.decide(scene, 27 + delay).reason


@pytest.mark.parametrize('step', ['last_move', 'last_escape'])
def test_water_does_not_retry_across_a_move_or_substitution(step):
    plan = Strategy('水牢秘境')
    assert plan.decide(Scene(player=(268, 449), bubbles_x=534), 27).move[:2] == (0, -1)
    setattr(plan, step, 28)
    assert '补走' not in plan.decide(Scene(player=(275, 409), bubbles_x=482), 28.9).reason


def test_water_does_not_repeat_the_early_escape_when_both_rows_can_arrive():
    plan = Strategy('水牢秘境')
    assert plan.decide(Scene(player=(268, 449), bubbles_x=534), 34).move[:2] == (0, -1)
    assert '补走' not in plan.decide(Scene(player=(275, 409), bubbles_x=482), 35.5).reason


@pytest.mark.parametrize('feet, bubbles, delay', [
    ((268, 444), 596, 1.7), ((267, 449), 467, 2.8), ((414, 350), 162, 5.5),
])
def test_water_rechecks_exposed_feet_after_a_failed_escape(feet, bubbles, delay):
    plan = Strategy('水牢秘境')
    plan.opening, plan.last_dodge = 1, 25.6
    wave = Scene(player=feet, bubbles_x=bubbles)
    move = plan.decide(wave, 25.6 + delay).move
    assert move[:2] == (0, -1) and 600 <= move[2] <= 1400
    assert '小气泡' not in plan.decide(wave, 26.6 + delay).reason


def test_water_keeps_attacking_outside_the_bubble_lane():
    plan = Strategy('水牢秘境')
    plan.opening = 1
    for feet in ((414, 312), (490, 350)):
        assert '小气泡' not in plan.decide(Scene(player=feet, bubbles_x=162), 87.7).reason


def test_water_does_not_chase_back_into_bubbles_after_moving_up():
    plan = Strategy('水牢秘境')
    assert plan.decide(Scene(player=(268, 450), bubbles_x=582), 31.6).move == (0, -1, 1260)
    upper = Scene(player=(248, 330), enemy=(310, 446))
    assert plan.decide(upper, 33.2).keys
    assert plan.decide(Scene(player=upper.player, enemy=upper.enemy, bubbles_x=476), 35).keys
    assert plan.decide(upper, 35.3).move == (0, 1, 720)


@pytest.mark.parametrize('y,bubble,ms', [(430, None, 1080), (385, None, 675), (416, 482, 954)])
def test_water_finishes_the_first_dodge_instead_of_chasing_back_down(y, bubble, ms):
    plan = Strategy('水牢秘境')
    assert plan.decide(Scene(player=(262, 436), bubbles_x=426), 32.92).move == (0, -1, 1134)
    # 水柱挡住了气泡，人物仍在下排，首领在下方等着。
    scene = Scene(player=(354, y), enemy=(406, y+52), bubbles_x=bubble)
    assert plan.decide(scene, 34.44).move == (0, -1, ms)
    assert plan.decide(scene, 36.05).keys
    assert plan.decide(scene, 37.11).move == (0, 1, 372)


@pytest.mark.parametrize('scenario', ['late', 'left', 'upper', 'move', 'escape', 'safe'])
def test_water_pauses_downward_chase_without_repeating_an_unsafe_dodge(scenario):
    plan = Strategy('水牢秘境')
    start = 45 if scenario == 'late' else 30
    wave = Scene(player=(262, 436), bubbles_x=156 if scenario == 'left' else 426)
    assert plan.decide(wave, start).move == (0, -1, 1134)
    if scenario in ('move', 'escape'):
        setattr(plan, 'last_'+scenario, start+.2)
    scene = Scene(player=(354, 330 if scenario == 'safe' else 430), enemy=(406, 482),
                  upper_bubbles_x=340 if scenario == 'upper' else None)
    assert plan.decide(scene, start+1.52).keys
    assert plan.decide(scene, start+2.6).move[1] == 1


def test_water_does_not_delay_pursuit_of_a_boss_above_the_wave():
    plan = Strategy('水牢秘境')
    plan.decide(Scene(player=(262, 436), bubbles_x=426), 32.92)
    assert plan.decide(Scene(player=(354, 430), enemy=(406, 368)), 34.44).move == (0, -1, 432)


@pytest.mark.parametrize('bubbles,wait', [(631, True), (908, False), (None, False)])
def test_water_checks_bubbles_at_the_target_before_chasing_down(bubbles, wait):
    plan = Strategy('水牢秘境')
    scene = Scene(player=(272, 276), enemy=(510, 446), bubbles_x=bubbles)
    command = plan.decide(scene, 30.5)
    assert bool(command.keys) == wait
    if not wait:
        assert command.move == (1, 1, 720)


def test_water_dragon_and_own_explosion_do_not_waste_substitution():
    from naruto_daily.secret_realm.vision import _bubble
    screen = np.zeros((270, 480, 3), np.uint8)
    cv2.ellipse(screen, (140, 152), (84, 91), 0, 0, 360, (109, 163, 244), -1)
    cv2.circle(screen, (140, 117), 42, (0, 10, 249), -1)
    assert not _bubble(screen)
    screen[:] = 0
    cv2.ellipse(screen, (189, 152), (66, 83), 0, 0, 360, (30, 210, 239), -1)
    assert not _bubble(screen)
    cv2.ellipse(screen, (189, 146), (49, 71), 0, 0, 360, (0, 14, 251), -1)
    assert not _bubble(screen)


@pytest.mark.parametrize('t, x, recent, tendo, wait', [
    (11.67, 222, True, True, True),
    (12.56, 264, True, True, True),
    (10.9, 264, True, True, False),
    (13.51, 264, True, True, False),
    (12.56, 666, True, True, False),
    (12.56, 264, False, True, False),
    (12.56, 264, True, False, False),
])
def test_water_tendo_rechecks_both_missing_rings_after_the_opening_ultimate(t, x, recent, tendo, wait):
    plan = Strategy('水牢秘境')
    plan.opening = 1
    plan.last_position, plan.position_at = (x, 354), t-5
    plan.last_enemy = t-5.05
    plan.progress_at = t-2.6 if recent else t-4.1
    command = plan.decide(Scene(pain_tendo=tendo), t)
    if wait:
        assert not command.move and not command.keys
        landed = Scene(pain_tendo=True, player=(328, 408), enemy=(538, 404))
        assert plan.decide(landed, t+.2).move == (1, 1, 650)
    else:
        assert command.move == (-1, 0, 760)


def test_water_tendo_never_delays_an_escape_while_waiting_for_the_opening_rings():
    plan = Strategy('水牢秘境')
    plan.opening = 1
    plan.last_position, plan.position_at = (264, 354), 7
    plan.last_enemy, plan.progress_at = 7, 10
    scene = Scene(pain_tendo=True, trapped=True, substitute=True)
    assert plan.decide(scene, 12.56).keys == ('替身',)


def test_water_meets_the_boss_below_his_landing_point_after_tendos_opener():
    scene = Scene(pain_tendo=True, player=(328, 408), enemy=(538, 404))
    plan = Strategy('水牢秘境')
    assert plan.decide(scene, 13.03).move == (1, 1, 650)
    assert plan.decide(Scene(player=(420, 459), enemy=(434, 452)), 14.25).keys


@pytest.mark.parametrize('t, tendo, player, enemy', [
    (10, True, (328, 408), (538, 404)), (14, True, (328, 408), (538, 404)),
    (13, False, (328, 408), (538, 404)), (13, True, (328, 354), (538, 354)),
    (13, True, (328, 408), (538, 384)), (13, True, (328, 408), (613, 404)),
])
def test_water_keeps_a_horizontal_chase_outside_the_opening_landing(t, tendo, player, enemy):
    scene = Scene(pain_tendo=tendo, player=player, enemy=enemy)
    assert Strategy('水牢秘境').decide(scene, t).move[:2] == (1, 0)


def test_water_never_cuts_down_into_bubbles_to_follow_tendos_opener():
    scene = Scene(pain_tendo=True, player=(328, 408), enemy=(538, 404), bubbles_x=498)
    assert Strategy('水牢秘境').decide(scene, 13).move[:2] == (0, -1)


def test_water_prison_partly_behind_controls_needs_the_bright_whirlpool():
    from naruto_daily.secret_realm.vision import _bubble
    screen = np.zeros((270, 480, 3), np.uint8)
    cv2.ellipse(screen, (343, 187), (88, 72), 0, 0, 360, (94, 146, 240), 30)
    screen[190:, 363:] = 0
    assert not _bubble(screen)
    cv2.circle(screen, (343, 152), 32, (0, 10, 248), -1)
    assert _bubble(screen)


def test_water_blast_away_from_player_is_not_a_prison():
    from naruto_daily.secret_realm.vision import _bubble
    hsv = np.zeros((270, 480, 3), np.uint8)
    cv2.ellipse(hsv, (154, 162), (91, 95), 0, 0, 360, (94, 146, 240), -1)
    cv2.circle(hsv, (148, 141), 48, (0, 10, 253), -1)
    assert _bubble(hsv) and _bubble(hsv, (312, 421))
    assert not _bubble(hsv, (702, 522))


def test_water_prison_ignores_a_wide_ultimate_flash_but_rechecks_the_next_frame():
    from naruto_daily.secret_realm.vision import _bubble
    hsv = np.zeros((270, 480, 3), np.uint8)
    cv2.ellipse(hsv, (337, 151), (82, 87), 0, 0, 360, (94, 130, 240), -1)
    cv2.circle(hsv, (334, 141), 39, (0, 0, 255), -1)
    flash = hsv.copy()
    cv2.circle(flash, (153, 136), 99, (0, 0, 255), -1)
    assert not _bubble(flash)
    assert _bubble(hsv)


def test_water_finds_feet_under_buttons_instead_of_the_blast_and_bubbles():
    screen = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(screen, (306, 331), (172, 178), 0, 0, 360, (94, 146, 240), -1)
    cv2.circle(screen, (291, 274), 89, (0, 10, 253), -1)
    cv2.ellipse(screen, (704, 520), (48, 14), 0, 0, 180, (93, 215, 234), 7)
    seen = observe(cv2.cvtColor(screen, cv2.COLOR_HSV2BGR), blank(), '水牢秘境')
    assert seen.player and abs(seen.player[0]-704) < 8 and abs(seen.player[1]-520) < 8
    assert not seen.trapped
    # 水花消失后，附近有一圈较淡的水泡。
    screen[:, :500] = 0
    cv2.ellipse(screen, (218, 308), (44, 15), 0, 0, 360, (100, 94, 211), 6)
    assert observe(cv2.cvtColor(screen, cv2.COLOR_HSV2BGR), blank(), '水牢秘境').player == seen.player


def test_water_still_uses_faint_feet_when_no_saturated_ring_is_visible():
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (282, 358), (44, 15), 0, 0, 360, (100, 94, 211), 6)
    player = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '水牢秘境').player
    assert player and abs(player[0]-282) < 9 and abs(player[1]-358) < 8


def test_water_ignores_a_blue_skill_flash_above_the_ring():
    hsv = np.zeros((540, 960, 3), np.uint8)
    blue = (93, 210, 240)
    cv2.ellipse(hsv, (670, 397), (45, 15), 0, 0, 180, blue, 6)
    cv2.rectangle(hsv, (635, 373), (705, 391), blue, -1)
    assert observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '水牢秘境').player is None


@pytest.mark.parametrize('name, usable', [('ready', True), ('gray', False), ('cooldown', False)])
def test_substitute_only_when_trapped_and_ready(name, usable):
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[461:499, 633:668] = PATCHES['sub_' + name]
    seen = observe(screen, blank(), '水牢秘境')
    assert seen.substitute is usable
    s = Strategy('水牢秘境')
    assert '替身' not in s.decide(seen, 2).keys
    trapped = Scene(trapped=True, substitute=usable)
    assert s.decide(trapped, 3).keys == (('替身',) if usable else ())
    assert not s.decide(trapped, 3.5).keys


def test_lightning_needs_both_countdown_and_one_or_two_seconds():
    g = blank()
    g[105:149, 380:577] = PATCHES['bolt_warning']
    assert battle_cue(g, '雷霆秘境') == 'countdown'
    g[105:149, 380:577] = PATCHES['bolt_strike']
    assert battle_cue(g, '雷霆秘境') == 'lightning'
    g[:, :495] = 0
    assert battle_cue(g, '雷霆秘境') is None
    s = Strategy('雷霆秘境')
    assert '避雷针' in s.decide(Scene(cue='needle'), 5).reason
    assert '避雷针' not in s.decide(Scene(cue='needle'), 10).reason
    assert '落雷' in s.decide(Scene(cue='lightning'), 18).reason
    assert '落雷' not in s.decide(Scene(cue='lightning'), 19).reason


def test_second_meteor_has_no_text_and_statues_can_face_either_way():
    g = blank()
    g[330:403, 25:68] = PATCHES['stone_a']
    g[320:382, 440:493] = PATCHES['stone_b']
    im = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
    rock = observe(im, g, '落岩秘境')
    assert not rock.cue
    assert sorted(rock.statues) == [(45, 453), (466, 437)]
    assert not observe(im, g, '罡体秘境').statues


@pytest.mark.parametrize('second, expected', [
    ((417, 229), (375, 444)), (None, None), ((372, 224), None),
    ((504, 224), None), ((418, 258), None),
])
def test_rock_cast_requires_two_raised_blue_lights_in_the_same_row(second, expected):
    hsv = np.zeros((540, 960, 3), np.uint8)
    for point in ((334, 222), second):
        if point:
            cv2.circle(hsv, point, 15, (100, 125, 248), -1)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    frame = observe(screen, gray, '落岩秘境')
    assert frame.enemy == expected
    assert frame.cue == ('statues' if expected else None)
    assert observe(screen, gray, '雷霆秘境').cue is None


@pytest.mark.parametrize('x,y,ignore', [(12, 319, True), (940, 318, True), (16, 442, False)])
def test_rock_does_not_take_the_glow_at_the_edge_for_the_players_feet(x, y, ignore):
    hsv = np.zeros((540, 960, 3), np.uint8)
    for hand in ((15, 105) if x < 480 else (855, 945)):
        cv2.circle(hsv, (hand, 220), 15, (100, 125, 248), -1)
    cv2.circle(hsv, (x, y), 10, (96, 135, 220), -1)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    scene = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '落岩秘境')
    assert scene.cue == 'statues'
    assert scene.player == (None if ignore else (x, y))


@pytest.mark.parametrize('x,y,bright,keep', [
    (297, 310, False, False), (453, 310, False, False), (375, 236, False, False),
    (297, 310, True, True), (298, 440, False, True), (165, 310, False, True),
])
def test_rock_checks_for_a_cyan_arc_above_the_casting_boss(x, y, bright, keep):
    hsv = np.zeros((540, 960, 3), np.uint8)
    for hand in (333, 417):
        cv2.circle(hsv, (hand, 224), 15, (100, 125, 248), -1)
    color = (92, 253, 248) if bright else (99, 127, 205)
    cv2.ellipse(hsv, (x, y), (48, 17), 0, 0, 360, color, 4)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    scene = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '落岩秘境')
    assert scene.cue == 'statues'
    if keep:
        assert scene.player == pytest.approx((x, y), abs=7)
    else:
        assert scene.player is None


@pytest.mark.parametrize('x,direction', [(58, -1), (899, 1)])
def test_rock_can_approach_once_when_the_feet_are_hidden_during_the_cast(x, direction):
    plan = Strategy('落岩秘境')
    cast = Scene(cue='statues', enemy=(x, 444))
    assert not plan.decide(cast, 20).move
    assert not plan.decide(cast, 21).move
    assert plan.decide(cast, 21.5).move == (direction, 0, 920)
    assert not plan.decide(cast, 23.5).move
    assert '大招' in plan.decide(Scene(statues=((x, 440),)), 24.3).keys


@pytest.mark.parametrize('enemy', [None, (480, 444), (50, 235)])
def test_rock_holds_skills_without_a_clear_distant_target(enemy):
    plan = Strategy('落岩秘境')
    plan.decide(Scene(cue='statues'), 20)
    action = plan.decide(Scene(enemy=enemy), 22)
    assert not action.move and not action.keys


def test_next_statue_wave_keeps_skills_after_the_blue_lights_fade():
    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.decide(Scene(cue='statues'), 18.3)
    plan.decide(Scene(cue='statues', statues=((390, 440),)), 23)
    plan.decide(Scene(cue='statues', statues=((387, 440),)), 27.3)
    left = Scene(cue='statues', player=(480, 430), enemy=(336, 444))
    assert plan.decide(left, 32).move == (-1, 0, 175)
    assert not plan.decide(Scene(player=(480, 430), enemy=(336, 444)), 34).keys
    assert not plan.decide(Scene(), 35.8).keys
    stone = Scene(player=(480, 430), statues=((336, 440),))
    assert plan.decide(stone, 36.3).keys[0] == '大招'
    assert '大招' in plan.decide(Scene(enemy=(336, 440)), 36.8).keys


def test_statues_align_while_waiting_but_do_not_chase_a_high_blue_flash():
    plan = Strategy('落岩秘境')
    plan.opening = 2
    assert plan.decide(Scene(cue='statues', player=(300, 238), enemy=(438, 444)), 47).move is None
    assert plan.decide(Scene(player=(300, 351), enemy=(438, 444)), 47.5).move[:2] == (0, 1)
    assert '大招' in plan.decide(Scene(player=(300, 440), enemy=(438, 444)), 54).keys


def test_follow_rock_at_last_enemy_position_then_reacquire_when_lost():
    plan = Strategy('落岩秘境')
    plan.decide(Scene(player=(320, 432), enemy=(590, 429)), 3)
    plan.decide(Scene(player=(320, 432), enemy=(590, 429)), 5)
    scene = Scene(player=(320, 430), statues=((245, 437), (590, 444)))
    assert plan.decide(scene, 7).move[0] == 1
    assert plan.rock_target == (590, 444)
    assert '转向' in plan.decide(scene, 10).reason
    assert plan.rock_target == (245, 437)
    assert plan.decide(Scene(player=(320, 420), statues=((390, 520),)), 12).move[1] == 1


def test_turning_the_camera_moves_the_true_statue_with_the_player():
    plan = Strategy('落岩秘境')
    plan.decide(Scene(cue='statues', player=(273, 444)), 22.12)
    turn = plan.decide(Scene(cue='statues', statues=((160, 439),)), 23.41)
    assert turn.move == (-1, 0, 175)
    plan.decide(Scene(player=(449, 444), statues=((627, 440), (87, 440), (357, 439))), 24.19)
    assert plan.rock_target == (357, 439)
    plan.decide(Scene(player=(628, 426), statues=((532, 439), (262, 439))), 24.94)
    assert plan.rock_target == (532, 439)


def test_rock_does_not_shift_a_reacquired_target_twice_when_feet_were_hidden():
    plan = Strategy('落岩秘境')
    turn = plan.decide(Scene(cue='statues', player=(327, 479), enemy=(120, 444)), 49.1)
    assert turn.move == (-1, 0, 175)
    plan.decide(Scene(enemy=(324, 444)), 49.6)
    plan.decide(Scene(enemy=(384, 446)), 49.8)
    # 转身时脚环被替身键挡住。重新露出时看到的 409 就是真身，不能再推到 679。
    plan.decide(Scene(player=(650, 475), statues=((409, 442),)), 50.5)
    assert plan.rock_target == (409, 442)


def test_stalled_rock_chase_leaves_the_lower_lane_after_confirming_the_arrow():
    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.last_move = 4
    plan.decide(Scene(player=(244, 455), arrow=1), 8)
    cmd = plan.decide(Scene(arrow=1), 8.5)
    assert cmd.move[:2] == (1, -1)


@pytest.mark.parametrize('side, row, vertical', [(1, 441, -1), (-1, 380, 0)])
def test_rock_follows_two_opposite_arrows_after_the_statue_breaks(side, row, vertical):
    plan = Strategy('落岩秘境')
    plan.rock_target = (480-side*360, row)
    plan.stone_seen = plan.rock_at = 32.64
    plan.facing = -side
    plan.last_move = 34.19
    scene = Scene(player=(480+side*150, row), hp=90, arrow=side)
    assert not plan.decide(scene, 35.62).move
    assert plan.decide(scene, 35.77).move[:2] == (side, vertical)


@pytest.mark.parametrize('age, cue, hp, previous', [
    (.9, None, 90, 1), (2, 'statues', 90, 1), (2, None, 87, 1),
    (2, None, None, 1), (2, None, 90, -1), (2, None, 90, None),
])
def test_rock_keeps_the_statue_during_flashes_damage_or_uncertain_arrows(age, cue, hp, previous):
    plan = Strategy('落岩秘境')
    plan.rock_target = (49, 389)
    plan.stone_seen = plan.rock_at = 32
    plan.stone_prompt_at = 28
    plan.arrow = previous
    plan.health.extend([90, 90])
    scene = Scene(player=(692, 441), hp=hp, cue=cue, arrow=1)
    assert plan.decide(scene, 32+age).move[0] == -1


@pytest.mark.parametrize('side', [1, -1])
def test_rock_corrects_a_turn_lost_during_knockback_once_before_statues(side):
    plan = Strategy('落岩秘境')
    plan.facing = -side
    x = 480+side*200
    target = (x+side*100, 444)
    plan.last_position, plan.position_at = (x, 440), 18.6
    airborne = Scene(cue='statues', enemy=target)
    assert plan.decide(airborne, 19).move == (side, 0, 175)
    landed = Scene(cue='statues', player=(x, 440), enemy=target)
    assert not plan.decide(landed, 20).move
    assert not plan.decide(airborne, 21).move
    assert plan.decide(landed, 21.5).move == (side, 0, 175)
    assert not plan.decide(landed, 22.3).move
    assert not plan.decide(landed, 23.5).move


@pytest.mark.parametrize('feet, boss, at, side', [
    ((267, 438), (127, 444), 1.657, -1),
    ((692, 443), (861, 442), 1.609, 1),
    ((689, 441), (745, 444), 2.0, 1),
    ((276, 424), (224, 442), 2.0, -1),
])
def test_rock_corrects_facing_on_the_last_visible_frame_before_the_mask_fades(feet, boss, at, side):
    plan = Strategy('落岩秘境')
    plan.facing = side  # 击飞前曾朝这边走，落地后镜头却还朝另一侧。
    plan.decide(Scene(cue='statues'), 19)
    landed = Scene(cue='statues', player=feet, enemy=boss)
    assert not plan.decide(landed, 20.5).move
    assert plan.decide(landed, 19+at).move == (side, 0, 175)
    assert not plan.decide(Scene(cue='statues', player=feet), 21).move
    assert not plan.decide(landed, 22.49).move


@pytest.mark.parametrize('x, boss', [(276, 382), (491, 609), (679, 714)])
def test_rock_does_not_turn_again_when_camera_shifted_or_boss_is_close(x, boss):
    plan = Strategy('落岩秘境')
    plan.facing = 1
    frame = Scene(cue='statues', player=(x, 440), enemy=(boss, 444))
    plan.decide(frame, 19)
    assert not plan.decide(frame, 21.6).move


def test_stone_crossing_uses_motion_until_camera_moves():
    plan = Strategy('落岩秘境')
    def frame(*xs):
        return Scene(player=(270, 435), statues=tuple((x, 440) for x in xs))
    plan.decide(frame(310, 610), 12)
    plan.decide(frame(400, 520), 12.6)
    plan.decide(frame(422, 490), 13.2)
    assert plan.rock_target == (490, 440)
    assert plan.decide(frame(563), 13.8).move
    plan.decide(frame(550, 636), 14.5)
    assert plan.rock_target == (550, 440)


def test_white_hit_flash_does_not_switch_to_a_distant_clone_or_hold_forever():
    # 实战中间石像闪白，左右两座仍可见。持续看不到原目标才重新选择。
    plan = Strategy('落岩秘境')
    plan.decide(Scene(cue='statues', player=(266, 426), enemy=(370, 444)), 21)
    plan.decide(Scene(cue='statues', statues=((370, 440),)), 23)
    sides = Scene(cue='statues', statues=((640, 440), (100, 440)))
    assert plan.decide(sides, 23.5).keys
    assert plan.rock_target == (370, 440)
    assert plan.decide(sides, 24).keys
    assert plan.rock_at == 23
    assert plan.decide(sides, 24.33).keys
    assert plan.rock_target == (370, 440)
    plan.decide(sides, 24.5)
    assert plan.rock_target in sides.statues


def test_fast_capture_does_not_chase_a_copy_during_the_first_hit_flash():
    plan = Strategy('落岩秘境')
    near = Scene(player=(632, 416), statues=((585, 439), (318, 440)))
    plan.facing = -1
    assert plan.decide(near, 59.53).keys
    side = Scene(player=(632, 416), statues=((318, 440),))
    assert plan.decide(side, 59.70).keys
    assert plan.rock_target == (585, 439)
    assert plan.rock_at == 59.53
    assert plan.decide(side, 61.1).move[0] == -1


def test_rock_does_not_follow_alternating_clones_after_camera_moves():
    plan = Strategy('落岩秘境')
    assert plan.decide(Scene(player=(395, 438), statues=((231, 440), (502, 439))), 24.53).keys
    assert plan.decide(Scene(player=(366, 434), statues=((198, 440),)), 24.69).keys
    right = Scene(player=(344, 432), statues=((715, 440),))
    assert plan.decide(right, 24.84).keys
    assert plan.rock_target == (502, 439)
    assert plan.decide(right, 25.34).move[0] == 1


def test_rock_flying_slash_does_not_replace_a_just_hit_target():
    plan = Strategy('落岩秘境')
    assert plan.decide(Scene(player=(275, 408), statues=((377, 439),)), 56.92).keys
    slash = Scene(player=(277, 408), enemy=(322, 294))
    plan.decide(slash, 57.08)
    assert plan.rock_target == (377, 439)
    assert plan.rock_at == 56.92
    plan.decide(slash, 58.2)
    assert plan.rock_target == (322, 294)


@pytest.mark.parametrize('side', [-1, 1])
def test_stone_spawn_after_pan_ignores_old_feet_only_until_reacquired(side):
    # 镜头还在平移，旧坐标让角色看起来在石像的另一侧。
    plan = Strategy('落岩秘境')
    def x(v):
        return v if side == -1 else 960-v
    turn = Scene(cue='statues', player=(x(268), 449), enemy=(x(146), 446))
    plan.facing = -side
    assert plan.decide(turn, 21.17).move == (side, 0, 175)
    plan.decide(Scene(cue='statues', player=(x(560), 436), enemy=(x(491), 432)), 21.95)
    plan.decide(Scene(cue='statues', enemy=(x(552), 446)), 22.22)
    stone = ((x(624), 440),)
    hit = plan.decide(Scene(statues=stone), 23.39)
    assert '一技能' in hit.keys and plan.facing == side
    assert plan.decide(Scene(player=(x(688), 440), statues=stone), 23.59).keys
    assert plan.decide(Scene(player=(x(528), 440), statues=stone), 23.77).move == (-side, 0, 175)


@pytest.mark.parametrize('walked,seen,turn', [
    (49.14, 49.14, False),   # 已经按过一技能，第二帧仍看不见脚环
    (49.14, 49.74, True),    # 出土前一秒内读到的脚环仍可用
    (47.14, 49.14, True),    # 镜头已停稳
])
def test_stone_after_first_strike_uses_the_age_of_the_pre_spawn_position(walked, seen, turn):
    plan = Strategy('落岩秘境')
    plan.facing = -1
    plan.stone_waves = 1
    plan.last_move = walked
    plan.last_position, plan.position_at = (327, 479), seen
    first = plan.decide(Scene(statues=((409, 442),)), 50.48)
    cmd = plan.decide(Scene(statues=((418, 440),)), 50.63)
    assert ((1, 0, 175) in (first.move, cmd.move)) == turn
    if not turn:
        assert '一技能' in cmd.keys and plan.facing == -1


@pytest.mark.parametrize('side', [-1, 1])
def test_rock_turn_keeps_hidden_stone_nearby_when_camera_pans(side):
    # 转身后先看见脚环，石像仍被烟尘和脚环遮住。不能向转身前的坐标长走。
    plan = Strategy('落岩秘境')
    plan.facing = -side
    def x(v):
        return v if side == -1 else 960-v
    start = Scene(player=(x(282), 397), statues=((x(221), 440),))
    assert plan.decide(start, 61.48).move == (side, 0, 175)
    assert plan.decide(Scene(player=(x(450), 388)), 62).keys
    assert plan.decide(Scene(player=(x(520), 388)), 62.17).keys
    assert plan.rock_target == (x(389), 440)
    assert plan.rock_at == 61.48


@pytest.mark.parametrize('player,enemy,time', [
    ((450, 388), (642, 444), 62),  # 首领已经重现
    ((450, 388), None, 63.5),      # 转身已结束
    ((450, 462), None, 62),        # 被击飞到另一排
    ((156, 388), None, 62),        # 角色确实向前走了
])
def test_rock_hidden_turn_does_not_move_an_unrelated_target(player, enemy, time):
    plan = Strategy('落岩秘境')
    plan.facing = 1
    start = Scene(player=(282, 397), statues=((221, 440),))
    assert plan.decide(start, 61.48).move == (-1, 0, 175)
    plan.decide(Scene(player=player, enemy=enemy), time)
    assert plan.rock_target == (enemy or (221, 440))


@pytest.mark.parametrize('age, other, hold', [
    (1.86, (327, 436), True), (1.86, (844, 440), True),
    (2.3, (327, 436), False), (1.86, (327, 487), False), (1.86, (123, 440), False),
])
def test_rock_keeps_hitting_a_flashing_target_between_copies_until_they_move(age, other, hold):
    plan = Strategy('落岩秘境')
    plan.facing = -1
    plan.decide(Scene(statues=((572, 440),)), 23.25)
    assert plan.decide(Scene(player=(681, 442), statues=((574, 440),)), 23.42).keys
    plan.decide(Scene(player=(681, 442)), 24.94)
    cmd = plan.decide(Scene(statues=(other,)), 23.42+age)
    if hold:
        assert cmd.keys and not cmd.move
        assert plan.rock_target == (574, 440) and plan.rock_at == 23.42
    else:
        assert plan.rock_target == other


def test_rock_can_abandon_a_predicted_target_when_only_a_side_statue_remains():
    plan = Strategy('落岩秘境')
    plan.facing = -1
    plan.decide(Scene(cue='statues', enemy=(574, 440)), 20)
    plan.decide(Scene(enemy=(574, 440)), 23.1)
    plan.decide(Scene(player=(680, 442), statues=((304, 440),)), 23.42)
    assert plan.rock_target == (574, 440)
    plan.decide(Scene(player=(681, 442)), 24.94)
    assert plan.decide(Scene(statues=((327, 436),)), 25.28).move == (-1, 0, 762)


@pytest.mark.parametrize('age, expected', [(.2, 870), (.48, 500)])
def test_followup_stone_can_use_feet_seen_just_after_landing(age, expected):
    plan = Strategy('落岩秘境')
    plan.decide(Scene(player=(452, 440), statues=((526, 440),)), 23.4)
    start = plan.decide(Scene(player=(430, 440), cue='statues', enemy=(132, 444)), 31.58)
    assert start.move == (-1, 0, 500)
    plan.decide(Scene(player=(678, 443), cue='statues', enemy=(292, 444)), 33.53-age)
    assert plan.decide(Scene(enemy=(298, 444)), 33.53).move == (-1, 0, expected)


def test_followup_stone_does_not_extend_walk_using_feet_from_before_knockback():
    plan = Strategy('落岩秘境')
    plan.decide(Scene(player=(452, 440), statues=((526, 440),)), 23.4)
    plan.opening = 2
    plan.decide(Scene(player=(518, 438), enemy=(624, 440)), 31.53)
    cmd = plan.decide(Scene(cue='statues', enemy=(130, 444)), 31.7)
    assert cmd.move == (-1, 0, 500)


@pytest.mark.parametrize('side', [-1, 1])
@pytest.mark.parametrize('case', ['flash', 'before_attack', 'later', 'estimated'])
def test_stone_turn_only_holds_a_seen_target_after_a_strike_at_spawn(side, case):
    plan = Strategy('落岩秘境')
    plan.facing = -side

    def x(v):
        return v if side == -1 else 960-v

    if case == 'estimated':
        plan.decide(Scene(cue='statues', enemy=(x(228), 440)), 64)
        plan.decide(Scene(enemy=(x(228), 440)), 66.32)
        stone = (x(498), 440)  # 真身没露头，靠旁边一座估计位置。
    else:
        plan.decide(Scene(statues=((x(228), 442),)), 66.55)
        stone = (x(228), 440)
    turn = plan.decide(Scene(player=(x(285), 418), statues=(stone,)), 66.89)
    assert turn.move == (side, 0, 175)
    if case != 'before_attack':
        assert plan.decide(Scene(), 67.42).keys
    other = (x(481), 436)
    scene = Scene(player=(x(190), 318), statues=(other,))
    cmd = plan.decide(scene, 68.2 if case == 'later' else 67.81)
    if case == 'flash':
        assert cmd.keys and not cmd.move
        assert plan.rock_target == stone and plan.rock_at == 66.89
    else:
        assert plan.rock_target == other


@pytest.mark.parametrize('side', [-1, 1])
def test_stone_turn_interrupted_by_a_hit_can_be_corrected_from_visible_feet(side):
    plan = Strategy('落岩秘境')
    plan.facing = -side
    stone = ((382, 436),)
    before = Scene(player=(382-side*66, 387), statues=stone)
    after = Scene(player=(382-side*113, 454), statues=stone)
    assert plan.decide(before, 68.8).move == (side, 0, 175)
    assert plan.decide(after, 69.3).keys
    assert plan.decide(after, 71.8).move == (side, 0, 339)
    assert plan.decide(after, 72.8).keys


@pytest.mark.parametrize('feet,x,t', [(None, 382, 71), ((346, 454), 382, 71),
                                      ((269, 454), 460, 71), ((269, 454), 382, 75)])
def test_stone_turn_correction_requires_a_current_same_target_and_growing_gap(feet, x, t):
    plan = Strategy('落岩秘境')
    plan.facing = -1
    assert plan.decide(Scene(player=(316, 387), statues=((382, 436),)), 68.8).move
    assert plan.decide(Scene(player=feet, statues=((x, 436),)), t).keys


@pytest.mark.parametrize('boss, visible, center', [(380, 567, 297), (580, 393, 663)])
def test_first_visible_stone_can_be_the_side_copy(boss, visible, center):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.decide(Scene(cue='statues', enemy=(boss, 444)), 34)
    plan.decide(Scene(enemy=(boss, 444)), 37.2)
    plan.decide(Scene(player=(center-48, 446)), 37.5)
    side = Scene(statues=((visible, 440),))
    cmd = plan.decide(side, 38.9)
    assert plan.rock_target == (center, 440)
    assert cmd.keys[0] == '大招'
    assert plan.decide(side, 39.2).move is None
    plan.decide(Scene(statues=((visible, 440), (center+5, 439))), 39.5)
    assert plan.rock_target == (center+5, 439)


@pytest.mark.parametrize('side', [1, -1])
def test_next_stone_wave_without_banner_keeps_facing_the_recent_boss(side):
    def x(p):
        return 480 + side*(p-480)

    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.rock_tendo_reads = 2
    plan.facing = side
    plan.decide(Scene(statues=((480, 440),)), 23)
    plan.decide(Scene(player=(x(354), 420), enemy=(x(452), 444)), 54.7)
    plan.decide(Scene(player=(x(332), 417)), 54.9)
    # 第一帧只看见另一侧的石像。不要转身，石像闪白时也不改追分身。
    cmd = plan.decide(Scene(statues=((x(242), 440),)), 55.4)
    assert plan.rock_target == (x(512), 440)
    assert cmd.keys == ('二技能', '一技能', '普攻')
    assert plan.decide(Scene(player=(x(301), 416), statues=((x(167), 440),)), 55.9).keys
    both = Scene(player=(x(267), 415), statues=((x(421), 440), (x(152), 440)))
    assert plan.decide(both, 56.3).keys
    assert plan.rock_target == (x(421), 440)
    # 推算点和刚露出的真身相差 91 像素，不能把这段误差当成横移速度。
    assert plan.decide(Scene(player=(x(272), 420), statues=((x(137), 440),)), 57.2).keys
    assert plan.rock_target == (x(421), 440)


@pytest.mark.parametrize('age,first,walked', [(2, (242, 440), False), (.7, (242, 365), False),
                                               (.7, (242, 440), True), (.7, (435, 440), False)])
def test_unannounced_stone_wave_needs_fresh_stationary_same_row_anchor(age, first, walked):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.decide(Scene(statues=((480, 440),)), 23)
    plan.decide(Scene(enemy=(452, 444)), 55-age)
    if walked:
        plan.last_move = 54.8
    plan.decide(Scene(statues=(first,)), 55)
    # 出现在另一排的远处石像仍沿用原来的闪白保护，不按横向间距推算位置。
    assert plan.rock_target == ((452, 444) if first[1] == 365 else first)


@pytest.mark.parametrize('when, point', [(41, (567, 440)), (38.9, (567, 353)), (38.9, (391, 445))])
def test_rock_never_projects_a_copy_after_the_opening_or_outside_the_row(when, point):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.decide(Scene(cue='statues', enemy=(380, 444)), 34)
    plan.decide(Scene(enemy=(380, 444)), 37.2)
    plan.decide(Scene(statues=(point,)), when)
    assert plan.rock_target == point


@pytest.mark.parametrize('side', [-1, 1])
def test_rock_waits_for_dust_to_clear_after_only_a_copy_remains(side):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.facing = side
    plan.decide(Scene(cue='statues'), 18.59)
    plan.decide(Scene(enemy=(480, 444)), 23.4)
    copy = Scene(statues=((480-270*side, 441),))
    assert plan.decide(copy, 23.77).keys
    assert plan.decide(copy, 24.59).keys
    assert plan.rock_at == 23.77
    assert plan.decide(Scene(), 25.28).keys
    assert plan.rock_at == 23.77 and plan.facing == side
    assert plan.decide(Scene(), 25.85).move


def test_rock_stops_waiting_for_copies_after_the_statues_start_moving():
    plan = Strategy('落岩秘境')
    plan.stone_started = 23.77
    plan.rock_at = plan.last_attack = 24
    plan.stone_seen = 26
    assert plan.decide(Scene(), 26.3).move


def test_rock_does_not_walk_away_when_both_target_and_feet_flash_white():
    plan = Strategy('落岩秘境')
    stone = Scene(statues=((358, 439),))
    assert plan.decide(stone, 38.55).keys
    # 攻击特效同时挡住石像和脚环。下一帧就走位会错过继续打真身的机会。
    assert plan.decide(Scene(), 38.81).keys
    assert plan.decide(Scene(), 39.91).keys
    assert plan.rock_at == 38.55
    assert plan.decide(Scene(), 40.20).move
    assert '石像' not in plan.decide(Scene(), 43).reason


@pytest.mark.parametrize('side', [-1, 1])
def test_stone_moving_away_behind_player_needs_a_turn_while_changing_lanes(side):
    plan = Strategy('落岩秘境')
    plan.facing = -side
    x = 267 if side < 0 else 693
    plan.rock_target = (x+125*side, 389)
    plan.rock_at = plan.stone_seen = 32.19
    stone = Scene(player=(x, 443), statues=((x+167*side, 358),))
    assert plan.decide(stone, 32.28).move == (side, -1, 510)
    assert plan.facing == side


@pytest.mark.parametrize('feet,previous,x', [((267, 443), 55, 100), (None, 142, 100), ((267, 443), 170, 156)])
def test_stone_keeps_straight_vertical_move_when_approaching_hidden_or_close(feet, previous, x):
    plan = Strategy('落岩秘境')
    plan.last_position = (267, 443)
    plan.rock_target = (previous, 358)
    plan.position_at = plan.rock_at = plan.stone_seen = 32.19
    stone = Scene(player=feet, statues=((x, 358),))
    assert plan.decide(stone, 32.28).move == (0, -1, 510)


def test_statues_outside_view_leave_an_attack_window_and_a_short_last_position():
    plan = Strategy('落岩秘境')
    left = Scene(player=(710, 420), statues=((130, 438),))
    hidden = Scene(player=(710, 420))
    assert plan.decide(left, 20).move[0] == -1
    assert plan.decide(left, 21.45).keys
    assert plan.decide(hidden, 22).move[0] == -1
    assert plan.decide(hidden, 23).keys
    assert '石像' not in plan.decide(hidden, 26).reason


@pytest.mark.parametrize('scroll', (False, True))
def test_hidden_statue_chase_uses_available_armor_only_after_repeated_blockage(scroll):
    plan = Strategy('落岩秘境')
    plan.stone_seen = plan.rock_at = 101
    plan.rock_target = (623, 461)
    blocked = Scene(player=(267, 470), scroll=scroll)
    assert plan.decide(blocked, 101.6).move == (1, 0, 650)
    assert plan.decide(blocked, 102.6).keys != ('特殊秘卷',)
    if scroll:
        assert plan.decide(blocked, 102.8).keys == ('特殊秘卷',)
    assert plan.decide(blocked, 103).move == (1, -1, 960)
    assert plan.decide(blocked, 104.3).keys != ('特殊秘卷',)


@pytest.mark.parametrize('player', [(360, 470), (680, 470), None])
def test_hidden_statue_chase_does_not_use_armor_when_closing_in_or_feet_disappear(player):
    plan = Strategy('落岩秘境')
    plan.stone_seen = plan.rock_at = 101
    plan.rock_target = (720, 461)
    blocked = Scene(player=(267, 470), scroll=True)
    plan.decide(blocked, 101.6)
    plan.decide(blocked, 102.6)
    cmd = plan.decide(Scene(player=player, scroll=True), 103)
    assert cmd.keys != ('特殊秘卷',) and '绕开' not in cmd.reason


@pytest.mark.parametrize('dx,dy', [(310, 28), (-247, -57)])
def test_statue_chase_detours_only_when_the_gap_stays_large_after_a_move(dx, dy):
    plan = Strategy('落岩秘境')
    first = Scene(player=(400, 420), statues=((400+dx, 420+dy),))
    side = 1 if dx > 0 else -1
    assert plan.decide(first, 36).move[0] == side
    shifted = Scene(player=(446, 420), statues=((446+dx, 420+dy),))
    assert plan.decide(shifted, 37.1).keys
    assert plan.decide(shifted, 37.4).move == (side, -1, 960)
    assert plan.decide(shifted, 38.8).keys
    assert '绕开' not in plan.decide(shifted, 39).reason


@pytest.mark.parametrize('next_x', [560, 40, None])
def test_statue_chase_keeps_course_after_progress_reversal_or_losing_the_feet(next_x):
    plan = Strategy('落岩秘境')
    first = Scene(player=(300, 414), statues=((680, 440),))
    plan.decide(first, 35)
    plan.decide(first, 36.2)
    again = Scene(player=(300, 414) if next_x else None, statues=((next_x or 680, 440),))
    assert '绕开' not in plan.decide(again, 36.5).reason


def test_stagnant_rock_fight_does_not_repeatedly_push_against_a_pillar():
    plan = Strategy('落岩秘境')
    s = Scene(player=(720, 405), enemy=(486, 446))
    plan.decide(s, 2)
    plan.decide(s, 4)
    assert plan.decide(s, 10).move[:2] == (-1, 1)


def test_tendo_aligns_while_waiting_then_reaches_rock_boss_in_one_swipe():
    plan = Strategy('落岩秘境')
    spawn = Scene(player=(262, 419), enemy=(937, 447), pain_tendo=True)
    for t in (.35, .56, .77):
        assert not plan.decide(spawn, t).move
    assert plan.decide(spawn, .96).move == (0, 1, 240)
    aligned = Scene(player=(260, 440), enemy=(934, 447))
    assert not plan.decide(aligned, 1.47).move
    assert plan.decide(aligned, 1.67).move == (1, 0, 1690)
    close = Scene(player=(334, 440), enemy=(450, 445))
    assert '二技能' in plan.decide(close, 3.75).keys


@pytest.mark.parametrize('reads,player,enemy', [
    (0, (260, 419), (934, 447)), (1, (260, 419), (934, 447)),
    (2, None, (934, 447)), (2, (260, 419), None),
    (2, (260, 419), (854, 447)), (2, (230, 419), (939, 447)),
    (2, (260, 398), (934, 447)),
])
def test_rock_keeps_the_normal_start_without_tendo_or_a_clear_path(reads, player, enemy):
    plan = Strategy('落岩秘境')
    plan.rock_tendo_reads = reads
    spawn = Scene(player=player, enemy=enemy)
    assert not plan.decide(spawn, 1.1).move
    assert plan.decide(spawn, 1.6).move == (0, 1, 240)
    assert plan.decide(spawn, 2.2).move == (1, 0, 1370)


def test_tendo_rechecks_the_gap_after_the_opening_step():
    plan = Strategy('落岩秘境')
    plan.rock_tendo_reads = 2
    assert plan.decide(Scene(player=(261, 419), enemy=(934, 447)), .95).move == (0, 1, 240)
    assert plan.decide(Scene(enemy=(934, 447)), 2.12).move == (1, 0, 1370)


def test_rock_tendo_spends_ultimate_early_and_saves_first_skill_until_the_statue_appears():
    plan = Strategy('落岩秘境')
    plan.opening = 2
    seen = Scene(pain_tendo=True, bars=12)
    plan.decide(seen, 3)
    plan.decide(seen, 4)
    # 奥义点满时名字可能被遮住。仍应沿用本场已确认的忍者。
    assert plan.decide(Scene(bars=12), 6).keys == ('大招', '二技能', '一技能', '普攻')
    assert plan.decide(Scene(bars=10, enemy=(480, 440)), 15.8).keys == ('二技能', '一技能', '普攻')
    assert plan.decide(Scene(bars=8, enemy=(480, 440)), 18).keys == ('二技能', '普攻')
    assert not plan.decide(Scene(cue='statues', bars=8), 19).keys
    stone = Scene(player=(365, 441), statues=((510, 440),), bars=8)
    assert '一技能' in plan.decide(stone, 23.5).keys
    assert '一技能' in plan.decide(Scene(bars=8, enemy=(480, 440)), 24).keys


def test_rock_tendo_saves_first_skill_after_a_long_first_wave_when_hurt():
    plan = Strategy('落岩秘境')
    for at in (3, 4):
        plan.decide(Scene(pain_tendo=True, bars=12), at)
    stone = Scene(player=(385, 441), statues=((498, 440),), bars=8, hp=90)
    for at in (23.3, 30, 36, 39.6):
        assert '一技能' in plan.decide(stone, at).keys
    boss = Scene(player=(385, 441), enemy=(498, 440), bars=8, hp=47)
    plan.decide(boss, 46.5)
    plan.decide(boss, 46.7)
    # 首轮陨石打掉近半血。刚见到首领时先用二技能，给第二座真身留抓取。
    assert plan.decide(boss, 47.7).keys == ('二技能', '大招', '普攻')
    assert '一技能' not in plan.decide(Scene(bars=5, hp=41, enemy=(498, 440)), 55.3).keys
    assert plan.decide(stone, 55.8).keys == ('二技能', '一技能', '普攻')


@pytest.mark.parametrize('reads,hp,bars,duration,elapsed,save', [
    (2, 50, 4, 12, 24, True), (1, 40, 8, 12, 24, False), (2, 51, 8, 12, 24, False),
    (2, 40, 3, 12, 24, False), (2, 40, 8, 2, 24, False), (2, 40, 8, 12, 19, False),
    (2, 40, 8, 12, 33, False), (2, None, 8, 12, 24, False),
])
def test_rock_first_wave_reservation_does_not_delay_a_quick_finish(reads, hp, bars, duration, elapsed, save):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.rock_tendo_reads = reads
    plan.stone_waves = 1
    plan.stone_started = 23
    plan.stone_seen = 23 + duration
    plan.last_hp, plan.bars = hp, bars
    cmd = plan.decide(Scene(player=(385, 441), enemy=(498, 440), hp=hp, bars=bars), 23 + elapsed)
    assert ('一技能' not in cmd.keys) == save


def test_rock_tendo_saves_first_skill_after_second_break_until_third_statue():
    plan = Strategy('落岩秘境')
    for at in (3, 4):
        plan.decide(Scene(pain_tendo=True, bars=12), at)
    stone = Scene(player=(385, 441), statues=((498, 440),), bars=7)
    boss = Scene(player=(385, 441), enemy=(498, 440), bars=6)
    for at in (23, 23.2, 27, 27.2):
        assert '一技能' in plan.decide(stone, at).keys
    plan.decide(boss, 30)
    assert '一技能' in plan.decide(boss, 30.2).keys
    for at in (42, 42.2):
        assert '一技能' in plan.decide(stone, at).keys
    assert '一技能' in plan.decide(Scene(bars=7, enemy=(498, 440)), 44).keys
    plan.decide(boss, 45)
    for at in (45.2, 48):
        assert plan.decide(boss, at).keys == ('二技能', '大招', '普攻')
    assert '一技能' in plan.decide(boss, 53.2).keys
    assert '一技能' in plan.decide(stone, 61).keys
    plan.decide(stone, 61.2)
    plan.decide(boss, 64)
    assert '一技能' in plan.decide(boss, 64.2).keys


@pytest.mark.parametrize('reads,bars,reserve', [
    (1, 5, False), (2, 2, False), (2, 3, True), (2, 4, True), (2, 6, True), (2, 7, False),
])
def test_rock_late_reservation_only_in_range_for_confirmed_tendo(reads, bars, reserve):
    plan = Strategy('落岩秘境')
    plan.rock_tendo_reads = reads
    plan.opening = 2
    for at in (23, 23.2, 42, 42.2):
        plan.decide(Scene(statues=((500, 440),), bars=8), at)
    boss = Scene(bars=bars, enemy=(500, 440))
    plan.decide(boss, 45)
    assert ('一技能' not in plan.decide(boss, 45.2).keys) == reserve


@pytest.mark.parametrize('reads', [0, 1, 2])
def test_rock_tendo_uses_short_attacks_before_the_later_statues_swap(reads):
    plan = Strategy('落岩秘境')
    for i in range(reads):
        plan.decide(Scene(pain_tendo=True, bars=12), 3+i)
    stone = Scene(player=(385, 441), statues=((498, 440),), bars=7)
    assert '大招' in plan.decide(stone, 23).keys
    for start in (42, 76):
        for offset in (0, .3, 1.8):
            keys = plan.decide(stone, start+offset).keys
            assert ('大招' in keys) == (reads < 2)
            assert keys[-3:] == ('二技能', '一技能', '普攻')
        # 一直看见同一个目标时，不应重复延后奥义。
        assert '大招' in plan.decide(stone, start+2).keys


@pytest.mark.parametrize('reads,waves,elapsed,ready,enemy,progress,save', [
    (2, 2, 14, True, None, 9, True),
    (2, 2, 16.8, True, None, 20, True),
    (2, 3, 19, True, None, 12, True),
    (2, 1, 16, True, None, 15, False),
    (1, 2, 16, True, None, 15, False),
    (2, 2, 13.9, True, None, 15, False),
    (2, 2, 24, True, None, 15, False),
    (2, 2, 16, False, None, 15, False),
    (2, 2, 16, True, (495, 441), 15, False),
    (2, 2, 16, True, None, 5, False),
])
def test_rock_tendo_keeps_points_for_substitution_when_meteors_are_due(
        reads, waves, elapsed, ready, enemy, progress, save):
    plan = Strategy('落岩秘境')
    plan.rock_tendo_reads = reads
    plan.stone_waves = waves
    plan.stone_started = 50
    now = plan.stone_started + elapsed
    plan.stone_seen = now - .2
    plan.progress_at = now - progress
    stone = Scene(player=(317, 404), statues=((413, 385),), substitute=ready, enemy=enemy)
    keys = plan.decide(stone, now).keys
    assert keys[-3:] == ('二技能', '一技能', '普攻')
    assert ('大招' not in keys) == save


@pytest.mark.parametrize('hp,waves,elapsed,lit,boss,progress,save', [
    (60, 2, 14.3, True, None, 13, True),
    (37, 3, 15.2, True, None, 10, True),
    (61, 3, 15.2, True, None, 10, False),
    (37, 1, 15.2, True, None, 10, False),
    (37, 3, 11.5, True, None, 10, False),
    (37, 3, 24, True, None, 10, False),
    (37, 3, 15.2, False, None, 10, False),
    (37, 3, 15.2, True, (450, 407), 10, False),
    (37, 3, 15.2, True, None, 4, False),
])
def test_rock_keeps_substitute_points_on_low_health_after_the_first_wave(
        hp, waves, elapsed, lit, boss, progress, save):
    plan = Strategy('落岩秘境')
    plan.stone_waves = waves
    plan.stone_started = 150
    now = plan.stone_started + elapsed
    plan.stone_seen = now - .2
    plan.progress_at = now - progress
    stone = Scene(hp=hp, player=(317, 404), statues=((413, 385),), substitute=lit, enemy=boss)
    plan.health.extend((hp, hp))
    keys = plan.decide(stone, now).keys
    assert keys[-3:] == ('二技能', '一技能', '普攻')
    assert ('大招' not in keys) == save


@pytest.mark.parametrize('reads,hp,elapsed,ready,save', [
    (2, 40, 12, True, True),
    (2, 37, 12.03, True, True),
    (2, 37, 11.98, True, False),
    (2, 41, 13.9, True, False),
    (2, 37, 12.03, False, False),
    (1, 37, 12.03, True, False),
    (0, 32, 12.69, True, False),
])
def test_only_low_health_tendo_saves_points_two_seconds_earlier_at_a_visible_stone(
        reads, hp, elapsed, ready, save):
    plan = Strategy('落岩秘境')
    plan.rock_tendo_reads = reads
    plan.stone_waves = 3
    plan.stone_started = 74.5
    now = plan.stone_started + elapsed
    plan.stone_seen = now - .2
    plan.progress_at = now - 16
    plan.health.extend((hp, hp))
    stone = Scene(hp=hp, player=(447, 410), statues=((567, 357),), substitute=ready, first_skill_soon=True)
    keys = plan.decide(stone, now).keys
    assert keys[-3:] == ('二技能', '一技能', '普攻')
    assert ('大招' not in keys) == save


def test_rock_one_bad_health_read_cannot_disable_a_normal_ultimate():
    plan = Strategy('落岩秘境')
    plan.health.extend((62, 62))
    plan.stone_waves = 2
    plan.stone_started = 60
    plan.stone_seen = 74.8
    stone = Scene(hp=58, player=(317, 404), statues=((413, 385),), substitute=True)
    assert '大招' in plan.decide(stone, 75).keys


@pytest.mark.parametrize('reads,soon,expected', [(2, True, True), (1, True, False), (2, False, False)])
def test_rock_short_grab_window_starts_once_on_the_second_wave(reads, soon, expected):
    plan = Strategy('落岩秘境')
    for i in range(reads):
        plan.decide(Scene(pain_tendo=True, bars=12), 3+i)
    stone = Scene(player=(385, 441), statues=((498, 440),), first_skill_soon=soon)
    grab = ('一技能',)
    assert plan.decide(stone, 23).keys != grab
    assert (plan.decide(stone, 49.7).keys == grab) == expected
    assert (plan.decide(stone, 50.3).keys == grab) == expected
    assert plan.decide(stone, 50.5).keys != grab
    assert plan.decide(stone, 78).keys != grab


def test_rock_short_grab_does_not_replace_walk_to_a_distant_statue():
    plan = Strategy('落岩秘境')
    plan.rock_tendo_reads = 2
    plan.decide(Scene(statues=((600, 440),)), 23)
    far = Scene(player=(215, 442), statues=((620, 440),), first_skill_soon=True)
    assert plan.decide(far, 44).move[0] == 1


@pytest.mark.parametrize('dx,at,reads,visible,duration', [
    (-353, 21.3, 2, True, 956), (-236, 21.4, 2, True, 546), (450, 21, 2, True, 1120),
    (353, 19.8, 2, True, 500), (353, 22.3, 2, True, 500), (353, 21, 1, True, 500),
    (353, 21, 2, False, 500),
])
def test_rock_tendo_only_extends_approach_with_live_feet_after_landing(dx, at, reads, visible, duration):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    for i in range(reads):
        plan.decide(Scene(pain_tendo=True, bars=12), 3+i)
    player = (411, 442)
    plan.decide(Scene(cue='statues', player=player, bars=8), at-.2)
    scene = Scene(cue='statues', player=player if visible else None, enemy=(411+dx, 444), bars=8)
    assert plan.decide(scene, at).move == (1 if dx > 0 else -1, 0, duration)


@pytest.mark.parametrize('gap,visible,ms', [
    (325, True, 500), (-354, True, 792), (420, True, 915), (420, False, 500),
])
def test_rock_runs_farther_to_later_statues_only_when_both_feet_visible(gap, visible, ms):
    plan = Strategy('落岩秘境')
    plan.decide(Scene(statues=((440, 442),)), 23)
    plan.decide(Scene(cue='statues', player=(380, 395)), 32)
    follow = Scene(player=(380, 395) if visible else None, enemy=(380+gap, 444))
    assert plan.decide(follow, 33).move == (1 if gap > 0 else -1, 0, ms)


@pytest.mark.parametrize('player,enemy,dodge,move,expected', [
    ((253, 435), (780, 432), 32.66, 32.66, (1, 0, 915)),
    ((494, 417), (149, 444), 32.66, 32.66, (-1, 0, 765)),
    ((253, 435), (578, 432), 32.66, 32.66, None),
    ((253, 375), (780, 432), 32.66, 32.66, None),
    (None, (780, 432), 32.66, 32.66, None),
    ((253, 435), None, 32.66, 32.66, None),
    ((253, 435), (780, 432), 32.5, 32.66, None),
    ((253, 435), (780, 432), 33.7, 33.7, None),
])
def test_rock_landing_after_a_dodge_can_chase_a_visible_distant_summoner_once(
        player, enemy, dodge, move, expected):
    plan = Strategy('落岩秘境')
    plan.decide(Scene(statues=((440, 442),)), 23)
    plan.decide(Scene(cue='statues'), 33.5)
    plan.last_dodge, plan.last_move = dodge, move
    frame = Scene(player=player, enemy=enemy)
    assert plan.decide(frame, 34.42).move == expected
    if expected:
        assert not plan.decide(frame, 34.65).move


@pytest.mark.parametrize('x,first,second,at,expected', [
    (88, 1, 1, 33.2, 1), (812, -1, -1, 33.2, -1), (88, -1, 1, 33.2, None),
    (88, 1, 1, 32.8, None), (88, 1, 1, 35.5, None), (88, -1, -1, 33.2, None),
    (451, 1, 1, 33.2, None), (None, 1, 1, 33.2, None),
])
def test_rock_pursues_offscreen_boss_once_before_statues_only_after_two_arrows(
        x, first, second, at, expected):
    plan = Strategy('落岩秘境')
    plan.decide(Scene(statues=((440, 442),)), 21)
    plan.decide(Scene(cue='statues'), 32)
    player = (x, 467) if x else None
    plan.decide(Scene(player=player, arrow=first), at-.4)
    scene = Scene(player=player, arrow=second)
    assert plan.decide(scene, at).move == ((expected, 0, 1250) if expected else None)
    if expected:
        assert not plan.decide(scene, at+1.5).move


@pytest.mark.parametrize('reads,bars,at', [(1, 12, 18), (2, 5, 18), (2, 11, 25), (2, None, 18)])
def test_rock_does_not_reserve_tendos_first_skill_outside_the_first_slow_wave(reads, bars, at):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.decide(Scene(pain_tendo=True, bars=bars), 3)
    plan.decide(Scene(pain_tendo=reads == 2, bars=bars), 4)
    boss = Scene(bars=bars, enemy=(480, 440))
    if reads == 1:
        assert plan.decide(boss, 7).keys == ('二技能', '一技能', '普攻')
    assert '一技能' in plan.decide(boss, at).keys


@pytest.mark.parametrize('side', [-1, 1])
def test_rock_turns_back_before_spending_an_ultimate_after_a_short_armor_walk(side):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.last_move = plan.last_pickup = 61.02
    plan.facing = -side
    scene = Scene(player=(480-153*side, 431), enemy=(480+362*side, 448))
    assert plan.decide(scene, 61.84).move == (side, 0, 915)


@pytest.mark.parametrize('enemy,pickup,progress', [
    ((118, 448), 57, 30), ((118, 448), 61, 61.2),
    ((118, 320), 61, 30), ((827, 448), 61, 30), ((346, 448), 61, 30),
])
def test_rock_only_shortens_the_turn_for_a_distant_boss_behind_the_pickup(enemy, pickup, progress):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.last_move, plan.last_pickup, plan.progress_at = 61, pickup, progress
    assert plan.decide(Scene(player=(633, 431), enemy=enemy), 61.84).keys


def test_rock_saves_ultimate_for_first_statue_only_when_early_damage_is_low():
    plan = Strategy('落岩秘境')
    plan.opening = 2
    scene = Scene(player=(266, 441), enemy=(395, 440), bars=12)
    plan.decide(scene, 6)
    assert plan.decide(scene, 7).keys == ('二技能', '一技能', '普攻')
    assert '大招' not in plan.decide(scene, 14).keys
    first = Scene(player=(266, 441), cue='statues', statues=((395, 439),), bars=10)
    assert plan.decide(first, 23).keys[0] == '大招'
    assert '大招' in plan.decide(scene, 25).keys


@pytest.mark.parametrize('bars, time', [(8, 12), (None, 12), (10, 28)])
def test_rock_does_not_hold_ultimate_on_a_fast_clear_or_when_statues_are_late(bars, time):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    scene = Scene(player=(266, 441), enemy=(395, 440), bars=bars)
    plan.decide(scene, time-1)
    assert '大招' in plan.decide(scene, time).keys


def test_rock_reaching_eight_bars_late_keeps_the_ultimate_for_the_statue():
    plan = Strategy('落岩秘境')
    plan.opening = 2
    for t, bars in [(11, 9), (12, 9), (13, 9), (14, 8), (14.3, 8), (16, 7), (17, 7)]:
        cmd = plan.decide(Scene(enemy=(500, 440), bars=bars), t)
        if t >= 12:
            assert cmd.keys and '大招' not in cmd.keys
    stone = Scene(bars=7, statues=((500, 440),), player=(388, 432))
    assert plan.decide(stone, 23.5).keys[0] == '大招'


@pytest.mark.parametrize('bars', [5, 6])
def test_rock_late_reservation_releases_for_a_low_boss_or_overdue_statue(bars):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    for t in (11, 12, 13):
        plan.decide(Scene(bars=10), t)
    plan.decide(Scene(bars=bars), 14)
    assert ('大招' in plan.decide(Scene(bars=bars), 15).keys) == (bars == 5)
    assert '大招' in plan.decide(Scene(enemy=(500, 440), bars=bars), 28).keys


def test_statue_hint_does_not_waste_skills_before_targets_appear():
    plan = Strategy('落岩秘境')
    soon = Scene(cue='statues', player=(270, 430), enemy=(370, 440))
    assert not plan.decide(soon, 19).keys
    assert not plan.decide(soon, 22).keys
    ready = Scene(cue='statues', player=(270, 430), statues=((374, 440), (644, 440)))
    assert '二技能' in plan.decide(ready, 23).keys
    # 结界特效盖住石像时不能无限等。
    hidden = Strategy('落岩秘境')
    hidden.decide(soon, 19)
    assert '等待' not in hidden.decide(soon, 26).reason


@pytest.mark.parametrize('feet,enemy,bar,found', [
    ((298, 345), (576, 400), False, True),
    ((298, 345), (576, 400), True, False),
    ((298, 345), (392, 400), False, False),
    ((298, 425), (576, 400), False, False),
])
def test_ice_recovers_a_faint_ring_only_in_the_opening_formation(feet, enemy, bar, found):
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, feet, (44, 15), 0, 0, 360, (96, 111, 210), 6)
    cv2.ellipse(hsv, enemy, (47, 19), 0, 0, 360, (3, 185, 252), -1)
    cv2.ellipse(hsv, enemy, (27, 11), 0, 0, 360, (25, 130, 245), -1)
    if bar:
        hsv[494:506, 185:537] = (10, 180, 210)
    scene = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '罡体秘境')
    assert (scene.player is not None) is found
    assert bool(Strategy('罡体秘境').decide(scene, .5).move) is found


def test_ice_takes_the_near_scroll_and_turns_to_the_barrier_before_using_it():
    plan = Strategy('罡体秘境')
    spawn = Scene(player=(290, 346), enemy=(574, 400))
    assert plan.decide(spawn, .45).move == (-1, 1, 1070)
    assert not plan.decide(spawn, 1.4).move
    scroll = Scene(player=(198, 408), scroll=True)
    assert plan.decide(scroll, 1.9).move == (1, 0, 145)
    assert plan.decide(scroll, 2.4).keys == ('特殊秘卷',)
    assert not plan.decide(scroll, 2.7).move


@pytest.mark.parametrize('player', [None, (690, 345), (290, 420)])
def test_ice_does_not_guess_the_scroll_route_when_away_from_spawn(player):
    plan = Strategy('罡体秘境')
    assert not plan.decide(Scene(player=player), .5).move
    assert plan.decide(Scene(player=(290, 346), scroll=True), 2).keys == ('特殊秘卷',)


def test_ice_switches_to_combat_if_the_first_scroll_is_not_collected():
    plan = Strategy('罡体秘境')
    plan.decide(Scene(player=(280, 350)), .5)
    assert plan.decide(Scene(player=(285, 396), barrier=(451, 400)), 2).keys
    assert plan.decide(Scene(scroll=True), 4).keys == ('特殊秘卷',)


@pytest.mark.parametrize('feet', [None, (254, 422)])
def test_ice_faces_the_boss_while_first_scroll_icon_is_still_flashing(feet):
    plan = Strategy('罡体秘境')
    plan.decide(Scene(player=(292, 346)), .42)
    turning = plan.decide(Scene(player=feet, enemy=(558, 394)), 1.84)
    assert turning.move == (1, 0, 145) and not turning.keys
    assert plan.decide(Scene(scroll=True), 2.27).keys == ('特殊秘卷',)


@pytest.mark.parametrize('feet,boss,turn', [
    (None, None, False), (None, (305, 415), False),
    ((280, 346), (490, 384), False), (None, (690, 402), True),
])
def test_ice_only_turns_once_and_never_casts_an_unconfirmed_scroll(feet, boss, turn):
    plan = Strategy('罡体秘境')
    plan.decide(Scene(player=(292, 346)), .42)
    scene = Scene(player=feet, enemy=boss)
    first = plan.decide(scene, 1.78)
    assert (first.reason == '转向结界再开秘卷') is turn
    assert '特殊秘卷' not in first.keys
    following = plan.decide(scene, 2.2)
    assert following.keys and '特殊秘卷' not in following.keys


@pytest.mark.parametrize('scroll,barrier,retry', [
    (True, (455, 400), True), (False, (455, 400), False), (True, None, False),
])
def test_ice_only_uses_the_shorter_scroll_retry_with_both_icons(scroll, barrier, retry):
    plan = Strategy('罡体秘境')
    held = Scene(scroll=True, barrier=(455, 400))
    assert plan.decide(held, 25).keys == ('特殊秘卷',)
    assert plan.decide(held, 26).keys != ('特殊秘卷',)
    command = plan.decide(Scene(scroll=scroll, barrier=barrier), 26.4)
    assert (command.keys == ('特殊秘卷',)) is retry


@pytest.mark.parametrize('start,drop,feet,barrier,enemy,side', [
    ((363, 405), (263, 400), (289, 405), (487, 401), None, 1),
    ((471, 405), (704, 400), (700, 400), (464, 401), None, -1),
    ((522, 405), (691, 405), (687, 405), None, (382, 392), -1),
    ((503, 404), (247, 400), (280, 404), (486, 401), (125, 411), 1),
])
def test_ice_faces_the_barrier_or_boss_after_picking_up_another_scroll(start, drop, feet, barrier, enemy, side):
    plan = Strategy('罡体秘境')
    assert plan.decide(Scene(player=start, pickup=drop), 25).move[:2] == (-side, 0)
    held = Scene(player=feet, scroll=True, barrier=barrier, enemy=enemy)
    turn = plan.decide(held, 26.3)
    assert turn.move == (side, 0, 145) and not turn.keys
    assert plan.decide(held, 26.7).keys == ('特殊秘卷',)
    assert '特殊秘卷' not in plan.decide(held, 27).keys


@pytest.mark.parametrize('wall,hit,expected', [(461, True, 520), (461, False, 145), (530, True, 145)])
def test_ice_holds_the_turn_longer_only_if_hit_on_the_way_to_a_distant_scroll(wall, hit, expected):
    plan = Strategy('罡体秘境')
    for t in (6, 7):
        plan.decide(Scene(hp=91), t)
    pickup = Scene(player=(510, 439), pickup=(700, 400), hp=91)
    assert plan.decide(pickup, 9).move[0] == 1
    plan.decide(Scene(hp=91), 10)
    held = Scene(player=(686, 439), barrier=(wall, 400), hp=90 if hit else 91, scroll=True)
    assert plan.decide(held, 10.66).move == (-1, 0, expected)
    assert plan.decide(held, 11.55).keys == ('特殊秘卷',)


def test_ice_late_pickup_turns_on_recent_arrow_but_rechecks_scroll_after_turning():
    plan = Strategy('罡体秘境')
    assert plan.decide(Scene(player=(518, 400), pickup=(263, 400)), 179.44).move[0] == -1
    # 地上的卷轴被普攻挡住时仍没捡到，箭头和秘卷图标也会交替闪烁。
    plan.decide(Scene(player=(349, 405), pickup=(264, 401), arrow=1), 180.67)
    assert plan.decide(Scene(arrow=1), 180.97).move is None
    assert plan.decide(Scene(), 181.11).move is None
    turn = plan.decide(Scene(player=(269, 405), scroll=True), 181.25)
    assert turn.move == (1, 0, 145) and not turn.keys
    assert '特殊秘卷' not in plan.decide(Scene(player=(276, 405)), 181.62).keys


@pytest.mark.parametrize('feet,barrier,arrow,delay', [
    (None, (486, 401), None, 1),
    ((280, 404), (164, 400), None, 1),
    ((280, 404), (359, 400), 1, 1),
    ((280, 404), (486, 285), 1, 1),
    ((280, 404), (486, 401), None, 2.2),
    ((280, 404), None, None, 1),
    ((280, 404), None, -1, 1),
])
def test_ice_does_not_turn_again_without_a_fresh_opposite_target(feet, barrier, arrow, delay):
    plan = Strategy('罡体秘境')
    plan.decide(Scene(arrow=1), 39.88)
    assert plan.decide(Scene(player=(503, 404), pickup=(247, 400)), 40).move[0] == -1
    held = Scene(player=feet, barrier=barrier, arrow=arrow, scroll=True)
    assert plan.decide(held, 40+delay).keys == ('特殊秘卷',)


def test_ice_does_not_turn_back_to_an_expired_offscreen_arrow():
    plan = Strategy('罡体秘境')
    plan.decide(Scene(player=(503, 404), pickup=(247, 400)), 40)
    plan.decide(Scene(arrow=1), 41)
    assert plan.decide(Scene(player=(280, 404), scroll=True), 41.71).keys == ('特殊秘卷',)


def test_ice_prefers_substitution_over_turning_after_scroll_pickup():
    plan = Strategy('罡体秘境')
    for t in (38, 39):
        plan.decide(Scene(hp=65), t)
    pickup = Scene(player=(471, 405), pickup=(704, 400), hp=65)
    assert plan.decide(pickup, 40).move[0] == 1
    hit = Scene(player=(700, 400), barrier=(464, 401), hp=60, substitute=True, scroll=True)
    assert plan.decide(hit, 41.34).keys == ('替身',)
    assert not plan.decide(hit, 41.5).move
    after = Scene(player=(694, 399), barrier=(460, 401), hp=60, scroll=True)
    assert plan.decide(after, 41.87).keys == ('特殊秘卷',)


def test_ice_does_not_turn_for_a_blocked_retry_or_an_earlier_pickup():
    plan = Strategy('罡体秘境')
    plan.decide(Scene(player=(471, 405), pickup=(704, 400)), 40)
    assert plan.decide(Scene(player=(700, 400), scroll=True), 40.6).keys == ('特殊秘卷',)
    barrier = Scene(player=(700, 400), barrier=(464, 401), scroll=True)
    assert plan.decide(barrier, 41.9).keys == ('特殊秘卷',)


def test_other_realms_do_not_turn_for_an_ice_scroll():
    plan = Strategy('落岩秘境')
    plan.last_pickup = plan.last_move = 40
    plan.facing = -1
    assert plan.decide(Scene(player=(260, 400), enemy=(480, 400), scroll=True), 41).keys == ('特殊秘卷',)


def test_ice_uses_ultimate_at_barrier_and_substitutes_on_a_series_of_small_hits():
    plan = Strategy('罡体秘境')
    def at_barrier(hp):
        return Scene(player=(335, 390), barrier=(461, 400), hp=hp, substitute=True)
    for t in (106, 107, 108):
        assert '大招' in plan.decide(at_barrier(36), t).keys
    assert plan.decide(at_barrier(34), 109).keys == ('替身',)
    assert plan.decide(at_barrier(32), 110).keys != ('替身',)
    assert plan.decide(Scene(hp=30, substitute=True), 114).keys != ('替身',)


@pytest.mark.parametrize('hp,loss,escape', [(70, 3, True), (19, 2, True), (61, 2, False), (16, 1, False)])
def test_ice_can_escape_a_combo_after_the_barrier_disappears(hp, loss, escape):
    plan = Strategy('罡体秘境')
    for t in (70, 71, 72):
        plan.decide(Scene(hp=hp, substitute=True), t)
    cmd = plan.decide(Scene(hp=hp-loss, substitute=True), 73)
    assert (cmd.keys == ('替身',)) is escape
    assert plan.decide(Scene(hp=hp-loss-4), 74).keys != ('替身',)


def test_ice_accumulates_small_hits_and_dodges_instead_of_running_into_attackers():
    plan = Strategy('罡体秘境')
    for t, hp in [(0, 45), (.3, 45), (.6, 45), (1.1, 44), (2.1, 42), (2.4, 41)]:
        plan.decide(Scene(hp=hp), t)
    target = dict(player=(249, 318), enemy=(646, 320))
    cmd = plan.decide(Scene(hp=40, **target), 2.7)
    assert cmd.move and cmd.move[:2] == (0, 1)
    assert '连击' in cmd.reason
    assert not plan.decide(Scene(hp=39, **target), 3).move


def test_ice_prefers_an_available_substitute_when_many_small_hits_add_up():
    plan = Strategy('罡体秘境')
    for i, hp in enumerate((81, 81, 81, 79, 78, 77)):
        plan.decide(Scene(hp=hp, substitute=True), 32 + i*.3)
    assert plan.decide(Scene(hp=76, substitute=True), 33.8).keys == ('替身',)
    assert plan.decide(Scene(hp=74, substitute=True), 34.1).keys != ('替身',)


def test_ice_waits_for_substitution_before_chasing_from_the_new_position():
    plan = Strategy('罡体秘境')
    for t in (84, 84.3, 84.6):
        plan.decide(Scene(hp=51), t)
    assert plan.decide(Scene(hp=47, substitute=True), 85.6).keys == ('替身',)
    before = Scene(hp=47, substitute=True, player=(133, 354), enemy=(428, 362))
    assert not plan.decide(before, 85.77).move
    after = Scene(hp=47, player=(566, 360), enemy=(230, 362))
    assert plan.decide(after, 85.98).move[0] == -1


@pytest.mark.parametrize('available,hp,expected', [(True, 46, True), (False, 46, False), (True, 51, False)])
def test_ice_only_retries_a_blocked_substitute_on_fresh_damage(available, hp, expected):
    plan = Strategy('罡体秘境')
    for t in (80, 80.3, 80.6):
        plan.decide(Scene(hp=56), t)
    assert plan.decide(Scene(hp=53, substitute=True), 81.8).keys == ('替身',)
    assert plan.decide(Scene(hp=51, substitute=True), 82.8).keys != ('替身',)
    plan.decide(Scene(hp=51, substitute=True), 83)
    command = plan.decide(Scene(hp=hp, substitute=available), 83.8)
    assert (command.keys == ('替身',)) is expected


@pytest.mark.parametrize('case', ['old', 'progress', 'barrier', 'unknown', 'other', 'single_glitch'])
def test_small_hits_dont_force_a_move_out_of_an_attack_or_use_old_health(case):
    plan = Strategy('雷霆秘境' if case == 'other' else '罡体秘境')
    for i, hp in enumerate((61, 61, 61, 59, 58, 57)):
        plan.decide(Scene(hp=hp), 25+i*.35)
    if case == 'progress':
        plan.progress_at = 26.8
    if case == 'single_glitch':
        plan.decide(Scene(hp=98), 26.9)
    current = Scene(hp={'unknown': None, 'single_glitch': 57}.get(case, 56),
                    barrier=(461, 400) if case == 'barrier' else None)
    cmd = plan.decide(current, 32 if case == 'old' else 27.1)
    assert '连击' not in cmd.reason


@pytest.mark.parametrize('x,y,feet,near', [
    (104, 176, 289, True),   # 左侧冰墙被伤害统计遮了一角，人物就在它身边
    (104, 176, 470, False),  # 还没到攻击距离
    (104, 176, None, False),
    (104, 201, 289, False),  # 不在同一排
    (150, 176, 289, False),  # 两个上缘距离不符
])
def test_ice_favors_a_confirmed_nearby_barrier(x, y, feet, near):
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[y:y+68, x+32:x+170] = PATCHES['barrier'][:, 32:]
    screen[176:244, 600:770] = PATCHES['barrier']
    if feet:
        cv2.ellipse(screen, (feet, 403), (52, 17), 0, 0, 360, (245, 221, 35), 7)
    scene = observe(screen, blank(), '罡体秘境')
    if near:
        assert abs(scene.barrier[0]-190) < 10
        assert Strategy('罡体秘境').decide(scene, 8).move == (-1, 0, 150)
    else:
        assert scene.barrier == (686, 400)


def test_ice_can_also_prefer_the_right_barrier_but_needs_one_clear_match():
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[176:244, 632:770] = PATCHES['barrier'][:, 32:]
    cv2.ellipse(screen, (571, 403), (52, 17), 0, 0, 360, (245, 221, 35), 7)
    assert observe(screen, blank(), '罡体秘境').barrier is None
    screen[176:244, 104:274] = PATCHES['barrier']
    assert abs(observe(screen, blank(), '罡体秘境').barrier[0]-686) < 10


@pytest.mark.parametrize('x,y,visible', [(880, 176, True), (898, 176, True), (905, 176, False),
                                          (898, 185, False), (898, 155, False)])
def test_ice_right_edge_alone_only_guides_a_blind_search(x, y, visible):
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[y:y+68, x:] = PATCHES['barrier'][:, :960-x]
    cv2.ellipse(screen, (626, 400), (48, 15), 0, 0, 360, (245, 221, 35), 7)
    scene = observe(screen, blank(), '罡体秘境')
    assert scene.player and scene.barrier is None
    assert scene.right_barrier == visible
    plan = Strategy('罡体秘境')
    plan.progress_at = 53
    assert not plan.decide(scene, 54).move
    assert plan.decide(scene, 55.3).move == (1 if visible else -1, 0, 760)


@pytest.mark.parametrize('x,wall,edge,blind,expected', [
    (57, None, True, -1, (1, 0, 760)),     # 左墙边被击飞，只见过右侧冰墙边沿
    (390, 476, False, -1, (1, 0, 150)),    # 暴击数字盖住了相邻结界
    (914, 467, False, 1, (-1, 0, 760)),
    (390, 410, False, -1, (-1, 0, 760)),   # 距离不足以判断朝向
    (390, 476, False, 1, (1, 0, 760)),     # 原方向正确时保持原来的搜索
])
def test_ice_remembers_recent_feet_and_wall_when_both_are_obscured(x, wall, edge, blind, expected):
    plan = Strategy('罡体秘境')
    plan.progress_at = 32.8
    plan.explore = int(blind > 0)
    assert plan.decide(Scene(player=(x, 410)), 34.55).keys
    assert plan.decide(Scene(barrier=(wall, 400) if wall else None, right_barrier=edge), 34.92).keys
    assert plan.decide(Scene(), 35.12).move == expected


@pytest.mark.parametrize('feet,wall,escape,current', [
    (33.7, 34.9, 0, Scene()), (34.9, 33.7, 0, Scene()),
    (34.4, 34.9, 34.6, Scene()), (34.9, 34.4, 34.6, Scene()),
    (34.4, 34.9, 0, Scene(arrow=-1)), (34.4, 34.9, 0, Scene(player=(723, 399))),
])
def test_ice_drops_old_wall_direction_after_escape_timeout_or_new_evidence(feet, wall, escape, current):
    plan = Strategy('罡体秘境')
    plan.progress_at = 32.8
    for t, frame in sorted([(feet, Scene(player=(57, 410))), (wall, Scene(right_barrier=True))]):
        plan.decide(frame, t)
    plan.last_escape = escape
    assert plan.decide(current, 35.12).move == (-1, 0, 760)


def test_ice_right_edge_does_not_replace_a_complete_barrier_or_apply_elsewhere():
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[176:244, 898:] = PATCHES['barrier'][:, :62]
    assert not observe(screen, blank(), '落岩秘境').right_barrier
    screen[176:244, 376:546] = PATCHES['barrier']
    scene = observe(screen, blank(), '罡体秘境')
    assert scene.barrier == (462, 400) and not scene.right_barrier


@pytest.mark.parametrize('missing', [None, 'belt', 'shirt', 'collar', 'glow', 'rim'])
def test_ice_boss_by_the_skill_buttons_requires_clothing_and_both_foot_colors(missing):
    from naruto_daily.secret_realm.vision import _ice_boss_at_skills
    hsv = np.zeros((540, 960, 3), np.uint8)
    parts = {
        'belt': (hsv[287:307, 791:821], (0, 12, 217)),
        'shirt': (hsv[260:279, 792:820], (120, 78, 73)),
        'collar': (hsv[234:251, 776:805], (57, 156, 115)),
        'glow': (hsv[374:388, 794:824], (25, 130, 238)),
        'rim': (hsv[387:396, 784:811], (5, 148, 213)),
    }
    for name, (region, color) in parts.items():
        if name != missing:
            region[:] = color
    assert _ice_boss_at_skills(hsv) == (None if missing else (806, 381))


def test_barrier_target_is_prioritized_only_while_stalled():
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[176:244, 600:770] = PATCHES['barrier']
    barrier = observe(screen, blank(), '罡体秘境').barrier
    assert barrier == (686, 400)
    assert not observe(screen, blank(), '水牢秘境').barrier
    s = Strategy('罡体秘境')
    scene = Scene(player=(300, 330), barrier=barrier)
    assert s.decide(scene, 8).move[:2] == (1, 1)
    assert '结界偶忍' in s.decide(scene, 9).reason
    s.progress_at = 10
    assert '结界偶忍' not in s.decide(scene, 11).reason
