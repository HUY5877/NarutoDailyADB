"""秘境中贴边、被遮住的脚环和蓝光。"""

import cv2
import numpy as np
import pytest

from naruto_daily.secret_realm.strategy import Strategy
from naruto_daily.secret_realm.vision import (
    Scene, _black_lower_edge, _bubble, _lightning_edge_boss, _poison_foot_at_skills,
    _saturated_ring, _water_edge_x, _yin_yang_player, observe,
)


@pytest.mark.parametrize('hidden', [None, 'ring', 'hair', 'bar', 'glow', 'off_lane', 'close'])
def test_thunder_recovers_clipped_feet_at_attack_only_with_hair_and_a_distant_boss(hidden):
    hsv = np.zeros((540, 960, 3), np.uint8)
    if hidden != 'hair':
        cv2.ellipse(hsv, (875, 269), (12, 8), 0, 0, 360, (13, 210, 196), -1)
    if hidden == 'glow':
        hsv[425:454, 908:] = (91, 180, 220)
    elif hidden != 'ring':
        cv2.ellipse(hsv, (870, 437), (50, 17), 0, -21, 52, (91, 180, 220), 5)
    x, y = 674 if hidden == 'close' else 304, 337 if hidden == 'off_lane' else 416
    cv2.ellipse(hsv, (x, y), (46, 15), 0, 0, 360, (4, 220, 235), -1)
    cv2.ellipse(hsv, (x, y), (23, 9), 0, 0, 360, (21, 135, 247), -1)
    if hidden != 'bar':
        hsv[494:506, 185:537] = (7, 199, 237)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    scene = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '雷霆秘境')
    assert scene.enemy == pytest.approx((x, y), abs=3)
    if hidden:
        assert scene.player is None
    else:
        assert scene.player == pytest.approx((870, 440), abs=4)
        assert Strategy('雷霆秘境').decide(scene, 16.55).move == (-1, 0, 915)


@pytest.mark.parametrize('effect', ['prison', 'below', 'no_swirl', 'flash', 'splash', 'other_side', 'narrow'])
def test_water_prison_touching_the_waterfall_needs_a_bright_swirl_at_the_top(effect):
    hsv = np.zeros((270, 480, 3), np.uint8)
    # 同色的背景把水牢左侧和瀑布接成宽条。水牢本身仍有清楚的白色旋涡。
    hsv[42:58, 94:348] = (94, 116, 210)
    cyan = (91, 159, 235)
    white = (0, 15, 252)
    center = (342, 85)
    cv2.ellipse(hsv, center, (44 if effect == 'narrow' else 81, 85), 0, 0, 360, cyan, -1)
    if effect != 'no_swirl':
        cv2.circle(hsv, center, 53, white, 13)
        cv2.circle(hsv, (345, 73), 24, white, 8)
    if effect == 'below':
        hsv[:40] = 0
    elif effect in ('flash', 'splash'):
        cv2.circle(hsv, center, 68 if effect == 'flash' else 46, white, -1)
    feet = (210, 312) if effect == 'other_side' else (688, 312)
    assert bool(_bubble(hsv, feet)) == (effect == 'prison')


def test_thunder_approaches_a_boss_clipped_at_the_left_edge():
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (-20, 466), (48, 20), 0, 0, 360, (5, 168, 207), -1)
    hsv[349:437, :12] = (119, 137, 224)
    hsv[495:503, 186:535] = (7, 208, 202)
    cv2.ellipse(hsv, (306, 466), (51, 16), 0, 0, 360, (93, 200, 240), 6)
    scene = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), np.zeros(hsv.shape[:2], np.uint8), '雷霆秘境')
    assert scene.enemy == pytest.approx((0, 466), abs=2)
    assert Strategy('雷霆秘境').decide(scene, 97.4).move[0] == -1
    assert _lightning_edge_boss(hsv, (306, 315), left=True) is None
    assert _lightning_edge_boss(hsv, left=True) is None
    assert _lightning_edge_boss(np.roll(hsv, 8, axis=1), scene.player, left=True) is None
    hsv[349:437, :12] = 0
    # 大半电光在画外，只剩下靠近脚环的一小截。
    hsv[405:437, :11] = (119, 137, 224)
    assert _lightning_edge_boss(hsv, scene.player, left=True) == pytest.approx((0, 466), abs=2)
    assert _lightning_edge_boss(hsv, (306, 315), left=True) is None
    hsv[405:415, :11] = 0
    assert _lightning_edge_boss(hsv, scene.player, left=True) is None


def test_black_circle_recovers_a_player_clipped_by_the_bottom_edge():
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[530:, 648:658] = hsv[533:, 735:743] = (91, 143, 185)
    mini = np.zeros((270, 480, 3), np.uint8)
    feet = _yin_yang_player(hsv, mini, None, 'black')
    assert feet == (696, 531)
    assert _yin_yang_player(hsv, mini, None, 'white') is None
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step = 'black', 4
    plan.alignments = plan.crossings = 1
    step = plan.decide(Scene(cue='black', player=feet), 76.1)
    assert step.move == (-1, 0, 1500)


def test_black_circle_below_joystick_needs_one_upward_step_instead_of_another_downward_step():
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[531:, 49:63] = hsv[528:, 135:148] = (91, 143, 185)
    mini = np.zeros((270, 480, 3), np.uint8)
    feet = _yin_yang_player(hsv, mini, None, 'black')
    assert feet == (98, 529)
    assert _yin_yang_player(hsv, mini, None, 'white') is None
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = 'black', 4, 65
    plan.crossings = 1
    assert plan.decide(Scene(cue='black', player=feet), 72.4).move == (0, -1, 1251)


@pytest.mark.parametrize('start', [49, 362, 650])
@pytest.mark.parametrize('dx,y,w', [(41, 530, 13), (108, 530, 13), (81, 518, 13), (81, 530, 42), (81, 530, 0)])
def test_bottom_edge_needs_two_matching_fragments(dx, y, w, start):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[530:, start:start+12] = hsv[y:, start+dx:start+dx+w] = (92, 149, 191)
    assert _black_lower_edge(hsv) is None


def test_black_circle_clipped_ring_requires_one_side_to_touch_the_bottom():
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[529:, 82:105] = hsv[528:534, 163:174] = (92, 149, 191)
    feet = _black_lower_edge(hsv)
    assert feet == (130, 528)
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step, plan.color_at = 'black', 3, 66
    assert plan.decide(Scene(cue='black', player=feet), 68.34).move == (0, -1, 1242)
    hsv[536:] = 0
    assert _black_lower_edge(hsv) is None


def test_black_circle_clipped_ring_limits_height_difference():
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[524:, 559:573] = hsv[530:, 648:656] = (92, 149, 191)
    assert _black_lower_edge(hsv) == (609, 527)
    hsv[520:524, 559:573] = (92, 149, 191)
    assert _black_lower_edge(hsv) is None


@pytest.mark.parametrize('x', [553, 759])
def test_black_circle_behind_boss_portrait_or_skill_button(x):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[:, :, 2] = 70
    cv2.ellipse(hsv, (x, 487), (54, 19), 0, -24, 69, (92, 130, 205), 4)
    assert _yin_yang_player(hsv, hsv[::2, ::2].copy(), None, 'black') is None
    cv2.circle(hsv, (x, 470), 20, (0, 0, 24), -1)
    cv2.circle(hsv, (x+6, 470), 10, (0, 0, 217), -1)
    mini = hsv[::2, ::2].copy()
    assert _yin_yang_player(hsv, mini, None, 'black') == pytest.approx((x, 487), abs=2)
    assert _yin_yang_player(hsv, mini, None, 'white') is None


@pytest.mark.parametrize('x,y,shade,width', [
    (673, 487, 70, 4), (553, 425, 70, 4), (759, 487, 190, 4), (553, 487, 70, 16),
])
def test_partial_ring_needs_the_overlay_and_shadow_above_it(x, y, shade, width):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[:, :, 2] = shade
    cv2.ellipse(hsv, (x, y), (54, 19), 0, -55, 85, (92, 130, 205), width)
    cv2.circle(hsv, (x, 470), 20, (0, 0, 24), -1)
    cv2.circle(hsv, (x+6, 470), 10, (0, 0, 217), -1)
    assert _yin_yang_player(hsv, hsv[::2, ::2].copy(), None, 'black') is None


@pytest.mark.parametrize('side', [-1, 1])
def test_ice_does_not_follow_a_slash_across_the_upper_lane(side):
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.line(hsv, (430-68*side, 307), (430+62*side, 351), (95, 170, 255), 12)
    cv2.line(hsv, (430-37*side, 320), (430+37*side, 350), (95, 195, 255), 10)
    assert _saturated_ring(hsv, (430, 316), icy=True) is None
    cv2.ellipse(hsv, (208, 319), (47, 16), 0, 0, 360, (93, 203, 230), 6)
    feet = _saturated_ring(hsv, (430, 316), icy=True)
    assert feet == pytest.approx((208, 319), abs=4)


@pytest.mark.parametrize('side', [-1, 1])
@pytest.mark.parametrize('previous', [1, 0, -1])
def test_short_search_respects_a_repeated_offscreen_arrow(side, previous):
    plan = Strategy('阴阳秘境')
    plan.color = 'white' if side == 1 else 'black'
    plan.color_step, plan.color_at, plan.progress_at = 6, 6, 40.78
    state = dict(cue=plan.color, player=(480 + side*170, 410), hp=62, bars=8, bar_percent=28)
    assert plan.decide(Scene(**state, arrow=previous*side or None), 42.85).keys
    expected = side if previous == 1 else -side
    assert plan.decide(Scene(**state, arrow=side), 43).move == (expected, 0, 760)


@pytest.mark.parametrize('level, height, expected', [(14, 280, True), (14, 190, False), (7, 280, False)])
def test_faint_fire_zone_requires_the_top_and_side_edges(level, height, expected):
    # 镜头平移时只认得到浅色椭圆，下弧不够亮，不能拿它去追首领。
    image = np.full((540, 960, 3), 56, np.uint8)
    image[9:height, 310:900, 2] += level
    image[202:236, 848:882] = (82, 224, 59)
    ring = cv2.cvtColor(np.uint8([[[93, 95, 224]]]), cv2.COLOR_HSV2BGR)[0, 0]
    cv2.ellipse(image, (375, 270), (49, 16), 0, 0, 360, tuple(map(int, ring)), 7)
    state = observe(image, cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), '烈炎秘境')
    assert state.player is None and state.scroll
    assert state.fire_exit_left is expected
    cmd = Strategy('烈炎秘境').decide(state, 2.03)
    assert (cmd.move == (-1, 1, 560)) is expected


@pytest.mark.parametrize('danger', [None, 284, 315])
def test_fire_pickup_can_retreat_once_when_the_camera_is_moving(danger):
    plan = Strategy('烈炎秘境')
    assert plan.decide(Scene(hp=97, danger=382), .6).move == (-1, -1, 1020)
    state = Scene(hp=97, scroll=True, fire_exit_left=True, danger=danger)
    assert plan.decide(state, 2.03).move == (-1, 1, 560)
    if danger:
        assert plan.last_fire == (2.03, danger)
        assert plan.last_dodge == 2.03
    assert plan.decide(state, 3.1).move != (-1, 1, 560)


@pytest.mark.parametrize('side', [-1, 1])
def test_ice_rechecks_a_long_pursuit_when_the_camera_has_panned_during_substitution(side):
    plan = Strategy('罡体秘境')
    plan.last_move = 54.1
    before = Scene(player=(480-side*244, 460), barrier=(480+side*92, 400))
    assert plan.decide(before, 55.05).keys
    plan.last_escape = 55.53
    wall = (480+side*292, 400)
    assert plan.decide(Scene(barrier=wall), 56.02).move == (side, 0, 150)
    assert plan.decide(Scene(barrier=wall, player=(wall[0]-side*74, 400)), 56.6).keys


@pytest.mark.parametrize('previous,escape,feet', [
    (572, False, None), (612, True, None), (572, True, (236, 460)),
])
def test_ice_keeps_a_long_pursuit_with_a_stable_camera_or_confirmed_position(previous, escape, feet):
    plan = Strategy('罡体秘境')
    plan.last_move = 54.1
    assert plan.decide(Scene(player=(236, 460), barrier=(previous, 400)), 55.05).keys
    if escape:
        plan.last_escape = 55.53
    assert plan.decide(Scene(barrier=(772, 400), player=feet), 56.02).move == (1, -1, 880)


@pytest.mark.parametrize('previous,age,escape,side', [
    (537, .72, False, 1), (688, .72, False, -1), (537, 1.4, False, -1), (537, .72, True, -1),
])
def test_ice_reuses_the_last_ring_only_if_the_wall_is_still_close(previous, age, escape, side):
    plan = Strategy('罡体秘境')
    plan.progress_at = 12
    assert plan.decide(Scene(player=(296, 462), barrier=(previous, 400)), 14.4-age).keys
    if escape:
        plan.last_escape = 14.1
    command = plan.decide(Scene(barrier=(514, 400)), 14.4)
    assert command.move == (side, 0, 760)


@pytest.mark.parametrize('wall,side', [(461, -1), (470, -1), (472, -1), (478, 1), (480, 1), (488, 1)])
@pytest.mark.parametrize('progress,length', [(17.8, 760), (12, 540)])
def test_ice_follows_a_stationary_wall_when_the_player_is_hidden(wall, side, progress, length):
    plan = Strategy('罡体秘境')
    plan.explore = int(side < 0)
    plan.progress_at = 17.8
    assert plan.decide(Scene(barrier=(wall+1, 400)), 18.2).keys
    assert plan.decide(Scene(barrier=(wall, 400)), 19).keys
    plan.progress_at = progress
    assert plan.decide(Scene(barrier=(wall, 400)), 20.3).move == (side, 0, length)


@pytest.mark.parametrize('wall,enemy,age,side', [
    (470, (724, 242), .73, -1),  # 替身后向场内回走，不沿用四十秒前的位置。
    (480, (227, 261), .86, 1),
    (470, (724, 242), .49, 1),
    (470, (724, 345), .73, 1),
    (470, (310, 242), .73, 1),
    (470, (545, 242), .73, 1),
    (470, (724, 242), 2.1, 1),
    (470, None, .73, 1),
    (470, None, 1.06, -1),
    (488, None, 1.58, 1),
    (475, (724, 242), .73, 1),
])
def test_ice_uses_both_camera_and_airborne_enemy_during_substitution(wall, enemy, age, side):
    plan = Strategy('罡体秘境')
    plan.last_position = (398 if wall < 480 else 575, 390)
    plan.ice_anchor = (wall, 104)
    plan.last_ice_wall = (wall, 106.8)
    plan.last_escape = 107 - age
    cmd = plan.decide(Scene(barrier=(wall, 400), enemy=enemy), 107)
    assert cmd.move == (side, 0, 540)


@pytest.mark.parametrize('previous,age,side', [
    (471, 1.42, -1),  # 人在右下角被按键遮住，向左找结界。
    (471, .99, 1),    # 替身落点还不稳定。
    (492, 1.6, 1),    # 冰墙在替身之后才停在这个位置。
    (492, 2, -1),
])
def test_ice_blind_search_checks_camera_stability_across_substitution(previous, age, side):
    plan = Strategy('罡体秘境')
    plan.explore = 1
    plan.progress_at = 17.8
    assert plan.decide(Scene(barrier=(previous, 400)), 17.9).keys
    assert plan.decide(Scene(barrier=(470, 400)), 18.85).keys
    plan.last_escape = 20.3 - age
    assert plan.decide(Scene(barrier=(470, 400)), 20.3).move == (side, 0, 760)


@pytest.mark.parametrize('previous,y,escape', [(503, 400, False), (488, 360, False), (488, 400, True)])
def test_ice_ignores_camera_motion_another_lane_or_a_recent_substitute(previous, y, escape):
    plan = Strategy('罡体秘境')
    plan.progress_at = 17.8
    plan.decide(Scene(barrier=(previous, y)), 18.2)
    plan.decide(Scene(barrier=(previous, y)), 19)
    if escape:
        plan.last_escape = 19.4
    assert plan.decide(Scene(barrier=(488, y)), 20.3).move == (-1, 0, 760)


@pytest.mark.parametrize('visible', [False, True])
def test_rock_does_not_reverse_after_the_camera_moves_without_a_new_ring(visible):
    plan = Strategy('落岩秘境')
    plan.rock_tendo_reads, plan.stone_waves = 2, 1
    plan.last_position, plan.position_at = (266, 438), 35.58
    assert plan.decide(Scene(statues=((209, 439),)), 36.22).move == (-1, 0, 175)
    assert plan.decide(Scene(statues=((373, 439),)), 36.74).keys
    scene = Scene(statues=((446, 439),), player=(266, 438) if visible else None)
    action = plan.decide(scene, 36.95)
    if visible:
        assert action.move == (1, 0, 175)
    else:
        assert action.keys == ('二技能', '一技能', '普攻')


@pytest.mark.parametrize('age,enemy', [(1.48, (727, 447)), (2.5, (727, 447)), (1.48, None)])
def test_rock_holds_position_only_when_the_boss_reappears_after_a_statue(age, enemy):
    plan = Strategy('落岩秘境')
    plan.last_position, plan.position_at = (703, 445), 27.33
    plan.stone_prompt_at, plan.stone_started, plan.stone_seen = 23, 25, 29-age
    plan.last_move = 23.42
    action = plan.decide(Scene(cue='statues', enemy=enemy), 29)
    if enemy and age < 2:
        assert action.keys == ('二技能', '一技能', '普攻')
    else:
        assert action.move == (-1, 0, 650)


@pytest.mark.parametrize('bars,percent,last_seen,age,hold', [
    (6, 2, .6, 9.1, True), (6, 67, .6, 9.1, False), (6, None, 0, 9.1, False),
    (5, 55, 0, 9.5, True), (4, 89, .5, 8.4, True), (3, 50, .5, 8.4, False),
    (4, 89, 2, 8.4, False), (4, 89, 0, 10, False), (4, 89, 3, 7, True),
])
def test_tendo_keeps_the_pull_for_two_more_seconds_only_near_the_next_statues(bars, percent, last_seen, age, hold):
    plan = Strategy('落岩秘境')
    plan.opening = plan.rock_tendo_reads = plan.stone_waves = 2
    plan.bars, plan.bar_percent = bars, percent
    plan.stone_seen, plan.progress_at, plan.last_enemy = 37, 60-age, 60-last_seen
    action = plan.decide(Scene(bars=bars, hp=77), 60)
    assert ('一技能' not in action.keys) == hold
    assert '二技能' in action.keys


def test_water_uses_a_clipped_ring_only_to_escape_lower_bubbles():
    hsv = np.full((540, 960, 3), (40, 120, 150), np.uint8)
    for x, y in ((140, 303), (183, 377), (228, 361), (283, 441), (312, 312), (343, 352), (364, 409)):
        cv2.circle(hsv, (x, y), 10, (31, 119, 241), 3)
    hsv[425:495, 602:653] = (110, 82, 61)
    hsv[536:, 618:641] = (92, 182, 220)
    image = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    seen = observe(image, cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), '水牢秘境')
    assert seen.player is None and seen.water_edge_x == 629
    assert seen.bubbles_x == 283
    plan = Strategy('水牢秘境')
    assert plan.decide(seen, 71.83).move == (0, -1, 1400)
    assert plan.last_position is None
    assert plan.decide(seen, 73.5).move != (0, -1, 1400)
    assert _water_edge_x(hsv, 800) is None
    hsv[442:465, 605:630] = (90, 145, 220)
    assert _water_edge_x(hsv, 283) is None
    hsv[425:495, 602:653] = (40, 121, 155)
    assert _water_edge_x(hsv, 283) is None


@pytest.mark.parametrize('x,y,w,h', [(625, 520, 35, 8), (604, 536, 6, 3), (575, 520, 80, 20), (21, 536, 32, 4)])
def test_water_rejects_a_short_fragment_splash_or_river_bank(x, y, w, h):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[y:y+h, x:x+w] = (91, 154, 193)
    assert _water_edge_x(hsv, 310) is None


@pytest.mark.parametrize('hp,move_age,enemy_age,age,hold', [
    (32, 1.06, 0, 10.03, True), (40, 2.5, 1.2, 11.9, True),
    (41, 1.06, 0, 10.03, False), (None, 1.06, 0, 10.03, False),
    (32, 3, 0, 10.03, False), (32, 1.06, 1.5, 10.03, False),
    (32, 1.06, 0, 12, False),
])
def test_tendo_saves_the_pull_when_low_on_health_just_after_closing_in(hp, move_age, enemy_age, age, hold):
    plan = Strategy('落岩秘境')
    plan.opening = plan.rock_tendo_reads = plan.stone_waves = 2
    plan.facing = -1
    if hp is not None:
        plan.health.extend([hp, hp])
    plan.bars, plan.bar_percent = 4, 95
    plan.stone_seen, plan.progress_at = 58, 80-age
    plan.last_move, plan.last_enemy = 80-move_age, 80-enemy_age
    action = plan.decide(Scene(bars=4, hp=hp), 80)
    assert ('一技能' not in action.keys) == hold
    assert '二技能' in action.keys
    stone = Scene(player=(688, 447), statues=((512, 439),), bars=4, hp=hp)
    assert '一技能' in plan.decide(stone, 84.72).keys


@pytest.mark.parametrize('enemy,expect', [((256, 368), True), ((256, 414), False), ((88, 357), False), (None, False)])
def test_poison_recovers_a_clipped_ring_between_the_buttons_only_in_the_boss_lane(enemy, expect):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[260:313, 780:819] = (103, 74, 71)
    # 奥义键和二技能键之间只露出下弧右侧。
    cv2.ellipse(hsv, (794, 350), (54, 20), 0, 39, 90, (92, 192, 211), 4)
    feet = _poison_foot_at_skills(hsv, enemy)
    if expect:
        assert feet == pytest.approx((794, 350), abs=3)
        plan = Strategy('毒风秘境')
        plan.dueling_boss = True
        assert plan.decide(Scene(player=feet, enemy=enemy), 70.56).move == (-1, 0, 915)
    else:
        assert feet is None
    hsv[260:313, 780:819] = 0
    assert _poison_foot_at_skills(hsv, enemy) is None


def test_poison_rejects_a_solid_blue_patch_below_the_coat():
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[260:313, 780:819] = (103, 74, 71)
    hsv[358:370, 796:838] = (92, 192, 211)
    assert _poison_foot_at_skills(hsv, (256, 368)) is None
