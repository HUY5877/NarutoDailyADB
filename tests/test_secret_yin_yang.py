"""阴阳的换色、回圈和忍偶阻挡。"""
import cv2
import numpy as np
import pytest

from naruto_daily.secret_realm.strategy import Strategy
from naruto_daily.secret_realm.vision import Scene, observe, yin_yang
from secret_frames import PATCHES, blank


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


@pytest.mark.parametrize('cue, x', [('black', 39), ('black', 182), ('white', 916), ('white', 778)])
@pytest.mark.parametrize('y', [450, 462, 536])
def test_recheck_from_below_the_same_circle_skips_the_detour(cue, x, y):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_at, plan.color_step = cue, 90., 6
    plan.progress_at = 85.
    plan.last_escape = 92.
    assert not plan.decide(Scene(cue=cue), 107).move
    assert plan.color_step == 0
    cmd = plan.decide(Scene(cue=cue, player=(x, y)), 107.2)
    assert cmd.move == (0, -1, min(1260, (y-390)*9))
    assert plan.color_step == 4
    center = 133 if cue == 'black' else 827
    assert not plan.decide(Scene(cue=cue, player=(center, 390)), 108.7).move
    assert plan.color_step == 6


@pytest.mark.parametrize('case', ['first', 'switched', 'no_foot', 'higher', 'far', 'replacement'])
def test_recheck_keeps_a_full_route_when_the_position_is_uncertain(case):
    plan = Strategy('阴阳秘境')
    if case != 'first':
        plan.color, plan.color_at, plan.color_step = 'black', 90., 6
        plan.progress_at = 85.
        plan.decide(Scene(cue='black'), 107)
        assert plan.color_step == 0
    if case == 'replacement':
        plan.last_escape = 107.05
    cue = 'white' if case == 'switched' else 'black'
    positions = {'switched': (805, 465), 'no_foot': None, 'higher': (39, 449), 'far': (183, 470)}
    cmd = plan.decide(Scene(cue=cue, player=positions.get(case, (39, 465))), 107.2)
    assert cmd.move == (0, 1, 720)
    assert plan.color_step == 1


@pytest.mark.parametrize('cue', ['white', 'black'])
def test_escape_still_precedes_correction_under_the_circle(cue):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_at, plan.color_step = cue, 90., 6
    plan.progress_at = 85.
    for t in (99, 100, 101, 107):
        plan.decide(Scene(cue=cue, hp=60), t)
    assert plan.color_step == 0
    player = (74 if cue == 'black' else 875, 485)
    cmd = plan.decide(Scene(cue=cue, player=player, hp=46, substitute=True), 107.25)
    assert cmd.keys == ('替身',)
    assert plan.decide(Scene(cue=cue, player=player, hp=46), 107.5).move == (0, 1, 720)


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


@pytest.mark.parametrize('step, player, duration', [
    (1, (268, 479), 495), (2, (190, 506), 261), (2, (363, 435), 780),
    (1, (364, 476), 1630), (1, (268, 410), 1630), (2, None, 1630),
])
def test_yin_yang_stops_the_initial_run_at_the_black_circle(step, player, duration):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = 'black', step, 68
    scene = Scene(cue='black', player=player)
    assert plan.decide(scene, 72).move == (-1, 0, duration)
    assert plan.decide(Scene(cue='black', player=(132, 492)), 73).move[1] == -1


@pytest.mark.parametrize('x, y, crosses, duration', [(224, 462, 1, 363), (274, 528, 2, 513)])
def test_yin_yang_does_not_turn_away_when_stick_masks_feet_after_moving_up(x, y, crosses, duration):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = 'black', 4, 73
    plan.alignments, plan.crossings = 2, crosses
    step = plan.decide(Scene(cue='black', player=(x, y)), 104)
    assert step.move[:2] == (0, -1)
    assert plan.decide(Scene(cue='black'), 105.2).move == (-1, 0, duration)
    assert plan.decide(Scene(cue='black'), 105.8).move is None


@pytest.mark.parametrize('delay, x, y, progress, escape, horizontal', [
    (2, 224, 462, 0, 0, False), (1, 165, 462, 0, 0, False), (1, 224, 430, 0, 0, False),
    (1, 224, 462, 102, 0, False), (1, 224, 462, 0, 104, False), (1, 224, 462, 0, 0, True),
])
def test_yin_yang_only_preserves_a_recent_uninterrupted_vertical_approach(delay, x, y, progress, escape, horizontal):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = 'black', 4, 73
    plan.alignments = 3
    plan.last_position, plan.position_at = (x, y), 104
    plan.last_move, plan.last_move_horizontal = 104, horizontal
    plan.progress_at, plan.last_escape = progress, escape
    assert plan.decide(Scene(cue='black'), 104+delay).move == (1, 0, 285)


def test_yin_yang_finishes_the_short_crossing_before_moving_up():
    # 两次盲走后还差 109 像素。直接向上会卡在黑圈右侧的忍偶前。
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = 'black', 4, 68
    plan.alignments = 2
    short = Scene(cue='black', player=(242, 478))
    assert plan.decide(short, 77).move == (-1, 0, 417)
    assert plan.decide(short, 78).move == (0, -1, 603)


@pytest.mark.parametrize('x,y,progress', [(223, 478, 0), (242, 459, 0), (242, 478, 74)])
def test_yin_yang_does_not_delay_alignment_when_close_or_still_hitting(x, y, progress):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = 'black', 4, 68
    plan.progress_at = progress
    assert plan.decide(Scene(cue='black', player=(x, y)), 77).move[1] == -1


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


@pytest.mark.parametrize('color,side', [('black', -1), ('white', 1)])
def test_yin_yang_returns_earlier_after_landing_across_the_field_while_boss_heals(color, side):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.progress_at = color, 6, 111.7
    plan.last_escape, plan.last_enemy = 116.31, 116.31
    plan.bars, plan.bar_percent = 4, 76
    hidden = Scene(cue=color, bars=4, bar_percent=83)
    for t in (116.43, 116.61, 116.81, 116.98):
        plan.decide(hidden, t)
    landed = Scene(cue=color, player=(480-side*180, 386), bars=4, bar_percent=83)
    assert plan.decide(landed, 117.17).move == (side, 0, 1450)


@pytest.mark.parametrize('escape,healing,x,percent', [
    (116.9, 117, 660, 83), (114, 116, 660, 83), (116, 115, 660, 83),
    (116, 117, 450, 83), (116, 117, 660, 50),
])
def test_yin_yang_early_return_requires_a_recent_landing_and_confirmed_healing(escape, healing, x, percent):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.progress_at = 'black', 6, 111.7
    plan.last_escape, plan.healing_at, plan.last_enemy = escape, healing, 116.31
    plan.bars, plan.bar_percent = 4, 83
    landed = Scene(cue='black', player=(x, 386), bars=4, bar_percent=percent)
    assert plan.decide(landed, 117.17).move is None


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
def test_yin_yang_keeps_the_circle_when_skills_hide_the_feet_after_turning_in(color, side):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step = color, 4
    edge = Scene(cue=color, player=(480+side*441, 391), hp=92)
    assert plan.decide(edge, 8.42).move == (-side, 0, 210)
    for t in (9, 9.2):
        plan.decide(Scene(cue=color, hp=92), t)
    cmd = plan.decide(Scene(cue=color, hp=86, substitute=True), 10.19)
    assert '普攻' in cmd.keys and '替身' not in cmd.keys
    # 第二次受击已经超过圈内也该脱身的幅度。
    hit = Scene(cue=color, hp=76, substitute=True)
    assert plan.decide(hit, 10.34).keys == ('替身',)


@pytest.mark.parametrize('change', [
    'hard', 'low', 'new_position', 'lost_cue', 'old', 'moved', 'wrong_row',
])
def test_yin_yang_can_still_escape_when_the_opening_return_is_unsafe(change):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step = 'white', 4
    if change == 'wrong_row':
        plan.alignments = 3
    hp = 41 if change == 'low' else 92
    edge = Scene(cue='white', player=(921, 331 if change == 'wrong_row' else 391), hp=hp)
    assert plan.decide(edge, 8.42).move == (-1, 0, 210)
    for t in (9, 9.2):
        plan.decide(Scene(cue='white', hp=hp), t)
    if change == 'new_position':
        plan.decide(Scene(cue='white', player=(533, 423), hp=hp), 9.4)
    if change == 'moved':
        plan.last_move = 9.6
    hit = Scene(cue=None if change == 'lost_cue' else 'white', hp=hp-(10 if change == 'hard' else 6),
                substitute=True)
    assert plan.decide(hit, 10.92 if change == 'old' else 10.19).keys == ('替身',)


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


@pytest.mark.parametrize('x,y,color,part,expected', [
    (690, 386, 'black', 'full', True),
    (374, 393, 'black', 'full', True),
    (690, 386, 'white', 'full', False),
    (690, 386, 'black', 'top', False),
    (690, 386, 'black', 'bottom', False),
    (690, 386, 'black', 'behind', False),
    (374, 329, 'black', 'full', False),
    (374, 450, 'black', 'full', False),
    (690, 450, 'black', 'full', False),
    (203, 399, 'black', 'full', False),
])
def test_yin_guard_requires_a_green_healer_ahead_in_the_same_row(x, y, color, part, expected):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[105:149, 250:695] = cv2.cvtColor(PATCHES[color], cv2.COLOR_BGR2HSV)
    left = x+29 if part == 'behind' else x-68
    top = 325 if part == 'bottom' else 286
    base = 325 if part == 'top' else 366
    hsv[top:base, left:left+39] = 54, 177, 233
    cv2.ellipse(hsv, (x, y), (44, 16), 0, 0, 360, (94, 190, 225), 8)
    scene = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '阴阳秘境')
    assert scene.cue == color and scene.player
    assert scene.yin_guard is expected


@pytest.mark.parametrize('step', [2, 3, 4, 5, 6])
def test_yin_yang_steps_around_visible_healer_before_hitting_it_twice(step):
    # 第 1081 局。替身落地后，连续两次横走后脚环只相差两像素，随后遭到围攻。
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = 'black', step, 65.
    plan.last_escape, plan.progress_at = 69., 56.8
    seen = Scene(cue='black', player=(690, 386), yin_guard=True, hp=35)
    assert plan.decide(seen, 71.05).move == (-1, 1, 1550)
    low = Scene(cue='black', player=(484, 482))
    assert plan.decide(low, 72.95).move[:2] == (-1, 0)


@pytest.mark.parametrize('position,guard,escape,progress', [
    ((690, 386), False, 69., 56.8),
    ((690, 386), True, 70.85, 56.8),
    ((690, 386), True, 69., 68.),
    ((280, 386), True, 69., 56.8),
])
def test_yin_yang_preserves_the_crossing_if_blockage_is_uncertain(position, guard, escape, progress):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = 'black', 3, 65.
    plan.last_escape, plan.progress_at = escape, progress
    seen = Scene(cue='black', player=position, yin_guard=guard)
    assert plan.decide(seen, 71.05).move[:2] == (-1, 0)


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


def test_black_circle_rechecks_hidden_feet_soon_after_crossing_the_bottom():
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.crossings = 'black', 4, 1
    plan.progress_at = 106.23
    bottom = Scene(cue='black', player=(342, 528), hp=12)
    assert plan.decide(bottom, 116.25).move == (-1, 0, 717)
    hidden = Scene(cue='black', hp=12)
    assert plan.decide(hidden, 117.282).move == (0, 1, 270)
    assert plan.decide(hidden, 117.88).move == (0, -1, 495)


@pytest.mark.parametrize('color,y,age,horizontal,escape', [
    ('white', 528, 1, True, 0), ('black', 499, 1, True, 0),
    ('black', 528, 2, True, 0), ('black', 528, 1, False, 0),
    ('black', 528, 1, True, 119.6),
])
def test_hidden_feet_require_a_recent_horizontal_move_from_the_bottom(color, y, age, horizontal, escape):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step = color, 4
    plan.last_position, plan.position_at = (342, y), 120-age
    plan.last_move, plan.last_move_horizontal = plan.position_at, horizontal
    plan.last_escape = escape
    assert plan.decide(Scene(cue=color), 120).move == (0, 1, 1080)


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


def _ring_under_stick(*, x=168, y=386, hue=67, cover=''):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[116:129, 281:600] = hue, 166, 213
    cv2.ellipse(hsv, (x, y), (46, 16), 0, 0, 360, (94, 108, 113), 7)
    cv2.circle(hsv, (164, 412), 26, (30, 45, 206), -1)
    if cover == '左':
        hsv[325:470, :x] = 0
    if cover == '右':
        hsv[325:470, x:280] = 0
    if cover == '中':
        hsv[y-8:y+8, x-18:x+18] = (94, 108, 113)
    return observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '阴阳秘境')


@pytest.mark.parametrize('x', [146, 168])
def test_black_circle_stops_when_both_sides_of_the_ring_are_dim(x):
    scene = _ring_under_stick(x=x)
    assert scene.player == pytest.approx((x, 386), abs=3)
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = 'black', 4, 95
    plan.alignments = 1
    cmd = plan.decide(scene, 98.83)
    assert cmd.move is None and '二技能' in cmd.keys


@pytest.mark.parametrize('options', [
    {'hue': 22}, {'x': 95}, {'y': 356}, {'cover': '左'}, {'cover': '右'}, {'cover': '中'},
])
def test_dim_arcs_must_flank_the_stick_inside_the_black_circle(options):
    assert _ring_under_stick(**options).player is None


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


@pytest.mark.parametrize('banner, x, right_brightness, found', [
    (67, 96, 94, True), (67, 76, 94, True),
    (22, 96, 94, False), (67, 96, 0, False), (67, 96, 61, False), (67, 152, 94, False),
])
def test_black_ring_with_only_a_dim_right_arc_at_the_joystick(banner, x, right_brightness, found):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[116:129, 281:600] = banner, 166, 213
    cv2.ellipse(hsv, (x, 392), (46, 16), 0, 109, 225, (94, 216, 128), 7)
    cv2.ellipse(hsv, (x, 392), (46, 16), 0, 29, 60, (94, 108, right_brightness), 7)
    scene = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '阴阳秘境')
    if not found:
        assert scene.player is None
        return
    assert scene.player == pytest.approx((x, 392), abs=4)
    # 从下沿上移一次后已到黑圈高度，不应再次往上走出圈。
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = 'black', 4, 68
    plan.alignments = 1
    assert plan.decide(scene, 82).move[:2] == (1, 0)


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


@pytest.mark.parametrize('case', ['visible', 'left', 'inside', 'low', 'numbers', 'no_ring', 'black', 'flash',
                                  'hidden', 'below', 'corner', 'last', 'side', 'right', 'far'])
def test_white_flame_needs_a_blue_rim_and_light_at_feet_on_the_left(case):
    from naruto_daily.secret_realm.vision import _white_at_black_circle

    hsv = np.full((540, 960, 3), (14, 100, 100), dtype=np.uint8)
    x = {'left': 25, 'inside': 130, 'corner': 52, 'last': 53, 'side': 52, 'right': 92, 'far': 93}.get(case, 68)
    y = {'low': 480, 'below': 464, 'corner': 426, 'last': 479, 'side': 425, 'right': 426, 'far': 426}.get(case, 388)
    if case != 'no_ring':
        hsv[y+12:y+18, x-15:x+20] = (92, 208, 194)
    if case == 'black':
        hsv[y-48:y-24, x-22:x+20] = (10, 90, 28)
    if case == 'flash':
        hsv[y-45:y+2, x-24:x+26] = (0, 7, 250)
    start = y-39 if case == 'numbers' else y-19
    hsv[start:start+16, x-15:x+11] = (171, 24, 244)
    player = None if case == 'hidden' else (x, y)
    expected = case in ('visible', 'left', 'below', 'last', 'side', 'right')
    assert bool(_white_at_black_circle(hsv, player)) == expected


@pytest.mark.parametrize('case', ['visible', 'white', 'hit', 'damaging', 'recover', 'one', 'late',
                                  'lost', 'moved', 'inside', 'hurt', 'missing_hp', 'low', 'no_bar'])
@pytest.mark.parametrize('height, move', [(386, (1, 0, 255)), (425, (1, 0, 255)), (426, (0, -1, 324)),
                                         (464, (0, -1, 666)), (479, (0, -1, 801))])
def test_black_circle_reentry_waits_for_two_white_flames_and_recent_healing(case, height, move):
    from dataclasses import replace

    plan = Strategy('阴阳秘境')
    plan.color, plan.color_at, plan.color_step = 'black', 40., 6
    plan.healing_at = 45. if case == 'recover' else 49.
    plan.progress_at = 48. if case == 'damaging' else 34.
    plan.bars, plan.bar_percent = 4, 60
    if case == 'moved':
        plan.last_move = 49.5
    if case == 'hurt':
        plan.under_attack_until = 51.
    scene = Scene(player=(68, height), bars=4, bar_percent=60, cue='black', hp=60, yin_white_feet=True)
    first = plan.decide(scene, 50.)
    reasons = ('脚下仍有白炎，向右补走到黑圈中心', '黑圈下方仍有白炎，先向上回圈')
    assert first.reason not in reasons
    if case == 'lost':
        plan.decide(replace(scene, player=None, yin_white_feet=False), 50.15)
    changes = {'inside': dict(player=(138, 388)), 'white': dict(cue='white'),
               'one': dict(yin_white_feet=False), 'no_bar': dict(bars=None),
               'low': dict(hp=9), 'missing_hp': dict(hp=None), 'hit': dict(bar_percent=24)}
    later = replace(scene, **changes.get(case, {}))
    cmd = plan.decide(later, 50.65 if case == 'late' else 50.36)
    assert (cmd.reason in reasons) == (case == 'visible')
    if case == 'visible':
        assert cmd.move == move
        assert plan.decide(scene, 52.1).reason not in reasons
        assert plan.decide(scene, 52.3).reason not in reasons


@pytest.mark.parametrize('color, side', [('white', 1), ('black', -1)])
@pytest.mark.parametrize('height, expected', [(459, 1080), (460, 270), (466, 270), (520, 270)])
def test_horizontal_return_from_bottom_rechecks_before_walking_into_the_wall(color, side, height, expected):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step = color, 6
    start = Scene(cue=color, player=(480+side*80, height), hp=82)
    assert plan.decide(start, 11.5).move == (side, 0, 891)
    hidden = Scene(cue=color, hp=82)
    assert plan.decide(hidden, 12.8).move == (0, 1, expected)
    clear = Scene(cue=color, player=(480+side*344, 488), hp=82)
    assert plan.decide(clear, 13.42).move == (0, -1, 882)


@pytest.mark.parametrize('change', ['later', 'escape', 'vertical', 'different_step', 'not_returning'])
def test_white_needs_a_recent_uninterrupted_return_from_the_bottom(change):
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step = 'white', 6
    assert plan.decide(Scene(cue='white', player=(560, 466), hp=82), 11.5).move == (1, 0, 891)
    if change == 'escape':
        plan.last_escape = 11.7
    elif change == 'vertical':
        plan.last_move_horizontal = False
    elif change == 'different_step':
        plan.position_at = 11.36
    elif change == 'not_returning':
        plan.color_at = 3
    action = plan.decide(Scene(cue='white', hp=82), 13.5 if change == 'later' else 12.8)
    assert action.move == (0, 1, 1080)


def _searching_black_circle():
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = 'black', 6, 80
    plan.last_move, plan.last_enemy = 99, 97
    plan.progress_at, plan.healing_at = 96.5, 102.6
    plan.last_position, plan.position_at = (37, 396), 103.68
    plan.bars, plan.bar_percent = 7, 40
    plan.explore = 1
    return plan


@pytest.mark.parametrize('feet, duration', [(None, 370), ((30, 396), 370), ((70, 390), 279)])
def test_yin_yang_blind_search_from_the_left_stops_near_the_black_circle(feet, duration):
    plan = _searching_black_circle()
    frame = Scene(cue='black', player=feet, hp=37, bars=7, bar_percent=40)
    step = plan.decide(frame, 104.125)
    assert step.move == (1, 0, duration)
    inside = Scene(cue='black', player=(133, 390), enemy=(187, 391), hp=37, bars=7, bar_percent=46)
    assert plan.decide(inside, 104.9).keys


@pytest.mark.parametrize('change', [
    'stale', 'escaped', 'above', 'at_center', 'recent_damage', 'no_heal',
    'no_percent', 'no_banner', 'arrow', 'other_way',
])
def test_yin_yang_only_shortens_blind_search_after_confirmed_healing(change):
    plan = _searching_black_circle()
    if change == 'stale':
        plan.position_at = 103.375
    elif change == 'escaped':
        plan.last_escape = 103.72
    elif change == 'above':
        plan.last_position = (34, 325)
    elif change == 'at_center':
        plan.last_position = (133, 394)
    elif change == 'recent_damage':
        plan.progress_at = 101
    elif change == 'no_heal':
        plan.healing_at = 100
    elif change == 'other_way':
        plan.explore = 0
    frame = Scene(cue=None if change == 'no_banner' else 'black', hp=37, bars=7,
                  bar_percent=None if change == 'no_percent' else 40, arrow=1 if change == 'arrow' else None)
    assert plan.decide(frame, 104.125).move == (-1 if change == 'other_way' else 1, 0, 760)
