"""水牢的气泡、解控和移动。"""
import cv2
import numpy as np
import pytest

from naruto_daily.secret_realm.strategy import Strategy
from naruto_daily.secret_realm.vision import Scene, _ring, observe
from secret_frames import PATCHES, blank


@pytest.mark.parametrize('red,white,problem,expected', [
    (1, 3, '', 5), (1, 2, '', 4), (1, 7, '', 10),
    (1, 8, '', None), (1, 1, '', None), (0, 3, '', None), (2, 3, '', None),
    (1, 3, '冷却', None), (1, 3, '断开', None), (1, 4, '缺口', None), (1, 3, '反光', None),
])
def test_water_hit_needs_the_last_red_column_and_short_white_tail(red, white, problem, expected):
    hsv = np.zeros((540, 960, 3), np.uint8)
    strip = hsv[30:34, 55:133]
    strip[:] = (175, 150, 42)
    strip[:, :red] = (8, 211, 214)
    start = red + (problem == '断开')
    strip[:, start:start+white] = (4, 47, 209)
    if problem == '缺口':
        strip[:, 2] = 0
    if problem == '反光':
        strip[:, 56:59] = (123, 163, 207)
    if problem != '冷却':
        hsv[461:499, 633:668] = (23, 164, 157)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    seen = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '水牢秘境')
    assert seen.hp is None and seen.hit_from == expected


@pytest.mark.parametrize('hp,tail,ready,since,trigger', [
    (5, 5, True, 10, True), (6, 5, True, 9, True), (5, 6, True, 3.1, True),
    (4, 6, True, 9, False), (7, 5, True, 9, False), (None, 5, True, 9, False),
    (5, None, True, 9, False), (5, 5, False, 9, False), (5, 5, True, 3, False),
])
def test_water_checks_damage_against_recent_health_before_substituting(hp, tail, ready, since, trigger):
    plan = Strategy('水牢秘境')
    for t in (120.7, 120.85, 121):
        plan.decide(Scene(hp=hp), t)
    plan.last_escape = 121.25-since
    scene = Scene(substitute=ready, hit_from=tail, player=(266, 314))
    assert (plan.decide(scene, 121.25).keys == ('替身',)) is trigger
    if trigger:
        assert '替身' not in plan.decide(scene, 121.38).keys
        assert plan.last_hp == hp


def test_water_does_not_move_into_a_wave_while_trying_to_escape_the_last_hit():
    plan = Strategy('水牢秘境')
    plan.last_hp = 5
    scene = Scene(substitute=True, hit_from=5, player=(266, 446), bubbles_x=215)
    assert plan.decide(scene, 121).keys == ('替身',)
    assert plan.decide(Scene(player=scene.player, bubbles_x=215), 121.2).move[1] == -1


@pytest.mark.parametrize('old,age,now,enemy,upper', [
    ((710, 524), .14, (316, 380), (348, 474), None),
    ((412, 502), .391, (68, 340), (240, 482), None),
    ((266, 502), .25, (614, 324), None, 413),
    ((856, 524), .265, (76, 274), None, 116),
])
def test_water_rechecks_a_jump_from_the_bottom_before_going_down(old, age, now, enemy, upper):
    plan = Strategy('水牢秘境')
    plan.opening = 1
    plan.last_position, plan.position_at = old, 90 - age
    scene = Scene(player=now, enemy=enemy, upper_bubbles_x=upper)
    cmd = plan.decide(scene, 90)
    assert cmd.keys and cmd.move is None
    assert plan.last_position == old
    assert plan.position_at == 90 - age
    plan.decide(scene, 90.5)
    assert plan.last_position == now


@pytest.mark.parametrize('old,age,history,current', [
    ((710, 524), .46, {}, {}),
    ((710, 524), 0, {}, {}),
    ((710, 474), .14, {}, {}),
    ((495, 524), .14, {}, {}),
    ((710, 479), .14, {}, {}),
    ((710, 524), .14, {'last_move': 89.5}, {}),
    ((710, 524), .14, {'last_escape': 89.5}, {}),
    ((710, 524), .14, {'under_attack_until': 90.1}, {}),
    ((710, 524), .14, {}, {'bubbles_x': 331}),
    ((710, 524), .14, {}, {'cue': 'water_jet'}),
    ((710, 524), .14, {}, {'pickup': (316, 426)}),
    ((710, 524), .14, {}, {'enemy': (348, 396)}),
    ((710, 524), .14, {}, {'enemy': None}),
])
def test_water_keeps_known_movements_and_lower_wave_positions(old, age, history, current):
    plan = Strategy('水牢秘境')
    plan.last_position, plan.position_at = old, 90 - age
    for field, value in history.items():
        setattr(plan, field, value)
    scene = Scene(**({'player': (316, 380), 'enemy': (348, 474)} | current))
    plan.decide(scene, 90)
    assert plan.last_position == scene.player
    assert plan.position_at == 90


def test_water_recheck_still_allows_escape_and_a_confirmed_change_of_row():
    plan = Strategy('水牢秘境')
    plan.last_position, plan.position_at = (710, 524), 89.84
    trapped = Scene(player=(316, 380), enemy=(348, 474), trapped=True, substitute=True)
    assert plan.decide(trapped, 90).keys == ('替身',)
    assert plan.last_position == trapped.player
    assert plan.decide(Scene(player=(316, 380), enemy=(348, 474)), 91.6).move == (0, 1, 624)


def test_water_rechecks_only_the_suspect_position_and_does_not_delay_a_scroll():
    plan = Strategy('水牢秘境')
    plan.last_position, plan.position_at = (710, 524), 89.84
    scene = Scene(player=(316, 380), enemy=(348, 474), scroll=True)
    assert plan.decide(scene, 90).keys == ('特殊秘卷',)
    assert plan.last_position == (710, 524)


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


@pytest.mark.parametrize('missing', [None, 'portrait', 'hair', 'band', 'coat', 'low_bubble'])
def test_water_uses_tendo_above_the_buttons_only_for_low_bubbles(monkeypatch, missing):
    from naruto_daily.secret_realm import vision

    # 第 1071 局。天道在右下角，脚环被特效挡住。上一次的脚环落在左侧首领附近。
    hsv = np.full((540, 960, 3), (46, 110, 165), np.uint8)
    if missing != 'hair':
        hsv[296:310, 570:592] = (13, 211, 233)
    if missing != 'band':
        hsv[310:317, 570:592] = (112, 74, 65)
    if missing != 'coat':
        hsv[325:357, 556:606] = (112, 74, 65)
    bottom = 330 if missing == 'low_bubble' else 423
    for point in [(765, 290), (792, 319), (838, 345), (888, 292), (940, bottom)]:
        cv2.circle(hsv, point, 9, (44, 130, 235), 2)
    monkeypatch.setattr(vision, 'pain_tendo_visible', lambda _: missing != 'portrait')
    frame = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    scene = observe(frame, cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), '水牢秘境')
    assert scene.player is None and scene.bubbles_x == 838
    assert scene.water_edge_x is None
    assert scene.water_lower_x == (None if missing else 581)
    plan = Strategy('水牢秘境')
    plan.last_position, plan.position_at = (358, 522), 123.4
    move = plan.decide(scene, 124).move
    assert (move == (0, -1, 1400)) == (missing is None)
    assert plan.last_position == (358, 522)


@pytest.mark.parametrize('prior,age,moved', [
    ((408, 292), .2, False), ((600, 522), 6.34, False), ((600, 522), .25, True), (None, 0., False),
])
def test_water_cannot_infer_a_row_from_hair_alone(prior, age, moved):
    plan = Strategy('水牢秘境')
    plan.last_position, plan.position_at = prior, 42.7 - age
    if moved:
        plan.last_move = 42.6
    # 第 482 局。技能中的人物已经在上排，不能只凭橙发向上走进另一排气泡。
    scene = Scene(bubbles_x=912, water_lower_x=600)
    assert plan.decide(scene, 42.7).move != (0, -1, 1400)
    assert plan.last_position == prior


def test_water_latest_bottom_edge_takes_priority_over_stale_ring():
    plan = Strategy('水牢秘境')
    plan.last_position, plan.position_at = (50, 310), 83.1
    # 第 937 局。首领血条下方露出脚环，不能沿用上一帧上排的位置。
    scene = Scene(bubbles_x=445, water_edge_x=698)
    assert plan.decide(scene, 83.36).move == (0, -1, 1400)
    assert plan.last_position == (50, 310)
    assert plan.decide(scene, 83.52).move != (0, -1, 1400)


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


@pytest.mark.parametrize('case', [
    'approaching', 'from_right', 'opposite_side', 'retreating', 'jump', 'crossed', 'earlier_upper',
    'upper', 'water_jet', 'hidden_feet', 'high_feet', 'old', 'moved', 'substitute',
    'farther_than_boss', 'no_boss', 'boss_above', 'too_soon', 'trapped',
])
def test_water_rechecks_an_interrupted_late_dodge_before_chasing(case):
    plan = Strategy('水牢秘境')
    plan.opening = 1
    assert plan.decide(Scene(player=(654, 400), bubbles_x=420), 39.02).move == (0, -1, 810)
    at = 39.62 if case == 'too_soon' else 41.938
    scan = Scene(player=(554 if case == 'jump' else 654, 400),
                 upper_bubbles_x=790 if case == 'earlier_upper' else None,
                 bubbles_x={'opposite_side': 913, 'from_right': 913,
                            'retreating': 480, 'jump': 295}.get(case, 395))
    assert '补走' not in plan.decide(scan, at).reason
    if case == 'moved':
        plan.last_move = at+.1
    if case == 'substitute':
        plan.last_escape = at+.1
    boss = {'from_right': (940, 410), 'farther_than_boss': (530, 408), 'no_boss': None, 'boss_above': (350, 310)}
    live = Scene(player=None if case == 'hidden_feet' else (654, 344 if case == 'high_feet' else 398),
                 enemy=boss.get(case, (350, 408)),
                 bubbles_x=853 if case in ('crossed', 'from_right') else 455,
                 upper_bubbles_x=740 if case == 'upper' else None, trapped=case == 'trapped',
                 cue='water_jet' if case == 'water_jet' else None)
    now = at + {'too_soon': .3, 'old': .54}.get(case, .469)
    cmd = plan.decide(live, now)
    if case in ('approaching', 'from_right'):
        assert '补走' in cmd.reason and cmd.move == (0, -1, 792)
        assert plan.last_bubble_dodge == now
        assert '补走' not in plan.decide(scan, now+1.2).reason
        assert '补走' not in plan.decide(live, now+1.53).reason
    else:
        assert '补走' not in cmd.reason


def test_water_rechecks_the_lower_row_after_a_misplaced_ring():
    plan = Strategy('水牢秘境')
    plan.opening = 1
    plan.last_enemy = plan.progress_at = 70.
    plan.decide(Scene(player=(82, 336)), 71.8)
    assert plan.decide(Scene(bubbles_x=272), 72.11).move == (0, -1, 600)
    plan.decide(Scene(player=(694, 412), bubbles_x=360, enemy=(110, 494)), 73.59)
    approaching = Scene(player=(694, 412), bubbles_x=447, enemy=(150, 494))
    assert plan.decide(approaching, 73.891).move == (0, -1, 918)
    chase = Scene(player=(692, 412), enemy=(354, 456))
    assert not plan.decide(chase, 74.813).move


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
    (12.56, 264, True, False, True),
])
def test_water_rechecks_both_missing_rings_after_the_opening_ultimate(t, x, recent, tendo, wait):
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


def test_water_never_delays_an_escape_while_waiting_for_the_opening_rings():
    plan = Strategy('水牢秘境')
    plan.opening = 1
    plan.last_position, plan.position_at = (264, 354), 7
    plan.last_enemy, plan.progress_at = 7, 10
    scene = Scene(pain_tendo=True, trapped=True, substitute=True)
    assert plan.decide(scene, 12.56).keys == ('替身',)


@pytest.mark.parametrize('tendo', [True, False])
def test_water_meets_the_boss_below_his_landing_point_after_the_opener(tendo):
    scene = Scene(pain_tendo=tendo, player=(328, 408), enemy=(538, 404))
    plan = Strategy('水牢秘境')
    assert plan.decide(scene, 13.03).move == (1, 1, 650)
    assert plan.decide(Scene(player=(420, 459), enemy=(434, 452)), 14.25).keys


@pytest.mark.parametrize('t, tendo, player, enemy', [
    (10, True, (328, 408), (538, 404)), (14, True, (328, 408), (538, 404)),
    (13, False, (328, 408), (589, 404)), (13, True, (328, 354), (538, 354)),
    (13, True, (328, 408), (538, 384)), (13, True, (328, 408), (613, 404)),
])
def test_water_keeps_a_horizontal_chase_outside_the_opening_landing(t, tendo, player, enemy):
    scene = Scene(pain_tendo=tendo, player=player, enemy=enemy)
    assert Strategy('水牢秘境').decide(scene, t).move[:2] == (1, 0)


def test_water_attacks_an_enemy_within_reach_instead_of_chasing():
    scene = Scene(player=(328, 408), enemy=(512, 404))
    assert Strategy('水牢秘境').decide(scene, 13).keys


def test_water_never_cuts_down_into_bubbles_to_follow_the_opener():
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
