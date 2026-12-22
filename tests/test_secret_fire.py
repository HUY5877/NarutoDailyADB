"""烈炎的地火、黑祸、赤炎散和替身。"""
import cv2
import numpy as np
import pytest

from naruto_daily.secret_realm.hud import fire_scroll
from naruto_daily.secret_realm.strategy import Strategy
from naruto_daily.secret_realm.vision import Scene, observe
from secret_frames import PATCHES, blank


def middle_lane(at=12, realm='烈炎秘境'):
    plan = Strategy(realm)
    plan.opening = 2
    plan.last_position, plan.position_at = (257, 349), at-.14
    plan.last_enemy = at-.5
    return plan


def test_fire_checks_both_feet_and_scroll_after_an_unexplained_jump():
    plan = middle_lane()
    # 中排上方的蓝线被认成脚环。按这排选中的卷轴会让人横走 930 毫秒。
    glare = Scene(player=(363, 247), pickup=(677, 257), hp=64)
    cmd = plan.decide(glare, 12)
    assert cmd.move is None and '普攻' in cmd.keys
    assert (plan.last_position, plan.position_at) == ((257, 349), 12-.14)
    assert plan.last_pickup < 0
    actual = Scene(player=(263, 351), pickup=(336, 418), hp=64)
    assert plan.decide(actual, 12.15).move[:2] == (0, 1)
    assert plan.last_position == actual.player and plan.last_pickup == 12.15


def test_fire_accepts_a_confirmed_upper_lane_immediately():
    # 前一次也可能把下排的卷轴当成了自己。上排连续看到相近的脚环，就按新位置判断。
    plan = middle_lane()
    plan.last_position = (383, 405)
    assert plan.decide(Scene(player=(268, 279)), 12).move is None
    same_lane = Scene(player=(288, 274), enemy=(520, 280))
    assert plan.decide(same_lane, 12.14).move[:2] == (1, 0)
    assert plan.last_position == (288, 274)


def test_fire_interrupted_sightings_do_not_confirm_the_jump():
    plan = middle_lane()
    plan.position_at = 11.92
    scene = Scene(player=(363, 247), pickup=(677, 257))
    plan.decide(scene, 12)
    plan.decide(Scene(), 12.09)
    assert plan.decide(scene, 12.18).move is None
    assert plan.last_position == (257, 349)


@pytest.mark.parametrize('other', [(357, 259), (505, 242)])
def test_fire_rechecks_the_boss_lane_without_sticking_to_a_stale_position(other):
    plan = middle_lane()
    scene = Scene(player=(503, 272), enemy=(646, 426))
    assert plan.decide(scene, 12).move is None
    assert plan.decide(Scene(player=other, enemy=(646, 426)), 12.13).move is None
    assert plan.decide(scene, 12.26).move == (0, 1, 720)
    assert plan.last_position == scene.player


@pytest.mark.parametrize('attr, value', [
    ('last_move', 11.7), ('last_escape', 11.7), ('under_attack_until', 13),
    ('position_at', 11.5), ('last_position', None),
])
def test_fire_keeps_a_plausible_new_position(attr, value):
    plan = middle_lane()
    setattr(plan, attr, value)
    plan.decide(Scene(player=(363, 247)), 12)
    assert (plan.last_position, plan.position_at) == ((363, 247), 12)


@pytest.mark.parametrize('point, at, realm', [
    ((258, 249), 12, '烈炎秘境'), ((397, 349), 12, '烈炎秘境'),
    ((397, 286), 12, '烈炎秘境'), ((397, 247), 8, '烈炎秘境'),
    ((397, 247), 12, '水牢秘境'),
])
def test_only_recheck_a_large_diagonal_jump_after_the_fire_opening(point, at, realm):
    plan = middle_lane(at, realm)
    plan.decide(Scene(player=point), at)
    assert (plan.last_position, plan.position_at) == (point, at)


def test_fire_keeps_ground_warnings_and_uses_the_last_clear_lane_when_obscured():
    plan = middle_lane()
    assert plan.decide(Scene(player=(363, 247), danger=255), 12).move == (0, 1, 610)
    assert plan.last_position == (363, 247)

    plan = middle_lane()
    plan.decide(Scene(player=(363, 247)), 12)
    assert plan.decide(Scene(danger=389), 12.15).move == (0, -1, 610)


def test_fire_cleanses_before_chasing_a_doubtful_position():
    plan = middle_lane()
    scene = Scene(player=(363, 247), scroll=True, cursed=True)
    assert plan.decide(scene, 12).keys == ('特殊秘卷',)
    assert plan.last_position == (257, 349)


def test_fire_reacts_to_a_hit_detected_on_the_same_frame_as_the_jump():
    plan = middle_lane()
    plan.health.extend((65, 55))
    plan.last_hp = 65
    plan.decide(Scene(player=(363, 247), hp=55), 12)
    assert plan.last_position == (363, 247) and plan.under_attack_until > 12


@pytest.mark.parametrize('row, move', [(370, True), (310, False)])
def test_fire_closes_the_vertical_gap_before_attacking_outside_the_circle(row, move):
    plan = Strategy(None)
    plan.realm = '烈炎秘境'
    plan.opening = 1
    plan.progress_at = 8
    cmd = plan.decide(Scene(player=(325, 310), enemy=(553, row)), 12)
    if move:
        assert cmd.move[:2] == (1, 1)
    else:
        assert '普攻' in cmd.keys


def fire_pillar_frame(x=762, y=316, player_x=282, side='both'):
    screen = np.zeros((540, 960, 3), np.uint8)
    if player_x:
        cv2.ellipse(screen, (player_x, 282), (53, 18), 0, 0, 360, (235, 219, 22), 6)
    # 火柱穿过技能键两侧。中间一段被按键挡住，只剩右上方的亮斑。
    if side in ('both', 'high'):
        screen[y-104:y-23, x-36:x+32] = (8, 167, 255)
    if side in ('both', 'low'):
        screen[y+48:y+136, x-52:x+22] = (8, 167, 255)
    cv2.ellipse(screen, (x, y), (49, 15), 0, 0, 360, (25, 55, 250), -1)
    cv2.ellipse(screen, (x, y), (19, 9), 0, 0, 360, (110, 213, 254), -1)
    return screen


@pytest.mark.parametrize('x,y', [(762, 316), (742, 322), (842, 264), (880, 264)])
def test_fire_ignores_a_distant_pillar_behind_skill_buttons(x, y):
    screen = fire_pillar_frame(x=x, y=y)
    scene = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '烈炎秘境')
    assert scene.player and not scene.enemy
    plan = Strategy('烈炎秘境')
    plan.opening = 2
    plan.last_move = 8
    action = plan.decide(scene, 11)
    assert action.move is None and '普攻' in action.keys


@pytest.mark.parametrize('x,y,player_x,side', [
    (762, 316, 282, 'high'),
    (762, 316, 282, 'low'),
    (762, 316, 282, 'none'),
    (762, 316, 490, 'both'),
    (762, 316, None, 'both'),
    (622, 316, 188, 'both'),
    (760, 440, 282, 'both'),
])
def test_fire_keeps_a_nearby_boss_or_an_isolated_ring(x, y, player_x, side):
    screen = fire_pillar_frame(x=x, y=y, player_x=player_x, side=side)
    scene = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '烈炎秘境')
    assert scene.enemy and abs(scene.enemy[0]-x) <= 10 and abs(scene.enemy[1]-y) <= 6


def fire_skill_frame(effect='rays', see_boss=True):
    screen = np.zeros((540, 960, 3), np.uint8)
    if see_boss:
        cv2.ellipse(screen, (360, 350), (50, 13), 0, 0, 360, (25, 55, 250), -1)
        cv2.ellipse(screen, (360, 350), (17, 8), 0, 0, 360, (110, 213, 254), -1)
    blue = (242, 48, 15)
    if effect in ('rays', 'above'):
        for x in (568, 639, 716, 791):
            cv2.line(screen, (651, 328), (x, 142), blue, 6)
            if effect == 'rays':
                cv2.line(screen, (651, 328), (x, 531), blue, 6)
    elif effect == 'floor':
        screen[350:490, 501:922] = blue
    screen[338:353, 706:790] = (234, 201, 26)
    return screen


@pytest.mark.parametrize('effect,see_boss,hidden', [
    ('rays', True, True), ('rays', False, False), ('floor', True, False), ('above', True, False),
])
def test_fire_ignores_blue_rays_that_shift_the_chase_to_a_wrong_lane(effect, see_boss, hidden):
    screen = fire_skill_frame(effect, see_boss)
    scene = observe(screen, blank(), '烈炎秘境')
    assert bool(scene.enemy) == see_boss
    assert scene.player == (None if hidden else (748, 339))


@pytest.mark.parametrize('realm', ['烈炎秘境', '落岩秘境'])
def test_dim_skill_ray_cannot_pull_a_split_bright_foot_ring_to_the_left(realm):
    screen = np.zeros((540, 960, 3), np.uint8)
    cv2.line(screen, (38, 298), (140, 271), (199, 152, 68), 6)
    cv2.ellipse(screen, (266, 340), (46, 16), 0, 0, 360, (252, 211, 22), 7)
    screen[308:362, 248:272] = 0
    screen[308:362, 288:296] = 0
    feet = observe(screen, blank(), realm).player
    assert feet and abs(feet[0]-266) < 8 and abs(feet[1]-340) < 8


def test_bright_ring_wins_when_rays_merge_with_the_outer_edge():
    screen = np.zeros((540, 960, 3), np.uint8)
    cv2.line(screen, (374, 253), (448, 243), (199, 152, 68), 7)
    cv2.ellipse(screen, (265, 344), (45, 16), 0, 0, 360, (251, 226, 24), 8)
    cv2.line(screen, (305, 339), (405, 408), (199, 152, 68), 9)
    feet = observe(screen, blank(), '烈炎秘境').player
    assert feet and abs(feet[0]-265) < 10 and abs(feet[1]-344) < 12


def test_conflicting_blue_rays_need_visible_rim_on_both_sides():
    screen = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(screen, (266, 340), (46, 16), 0, 0, 360, (229, 110, 39), 7)
    cv2.line(screen, (38, 298), (140, 271), (199, 152, 68), 6)
    assert observe(screen, blank(), '烈炎秘境').player is None
    screen[336:342, 218:228] = (188, 153, 39)
    assert observe(screen, blank(), '烈炎秘境').player is None
    screen[336:342, 305:315] = (188, 153, 39)
    feet = observe(screen, blank(), '烈炎秘境').player
    assert feet and abs(feet[0]-266) < 8 and abs(feet[1]-340) < 8


def test_bright_solid_skill_ray_is_not_a_foot_ring():
    from naruto_daily.secret_realm.vision import _cyan_ring

    screen = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(screen, (266, 340), (46, 16), 0, 0, 360, (229, 110, 39), 7)
    cv2.line(screen, (38, 298), (140, 271), (199, 152, 68), 6)
    screen[334:356, 242:293] = (255, 230, 19)
    assert _cyan_ring(cv2.cvtColor(screen, cv2.COLOR_BGR2HSV), (266, 340)) is None


def test_fire_skill_rays_do_not_suppress_ground_fire_or_a_complete_ring():
    screen = fire_skill_frame()
    cv2.ellipse(screen, (728, 329), (183, 53), 0, 0, 360, (12, 29, 93), 22)
    scene = observe(screen, blank(), '烈炎秘境')
    assert scene.danger and scene.fire_center_x and scene.player

    screen = fire_skill_frame()
    cv2.ellipse(screen, (647, 430), (45, 16), 0, 0, 360, (245, 221, 35), 7)
    feet = observe(screen, blank(), '烈炎秘境').player
    assert feet and abs(feet[0]-647) < 10 and abs(feet[1]-430) < 10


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


def covered_circle_scene(x, y=278, *, blue=True, bar=True, stripe=False, row=0):
    screen = np.full((540, 960, 3), (30, 40, 86), np.uint8)
    cv2.ellipse(screen, (480, y), (183, 53), 0, 0, 360, (12, 29, 93), 22)
    # 暗红下弧和背景熔岩有重合，形成断续的横向预警。真正的长直边不能按圆圈处理。
    center = row or y+43
    for left in (284, 398, 512):
        screen[center-8:center+8, left:left+92] = (35, 44, 106)
    if stripe:
        screen[center-22:center+22, 62:796] = (10, 46, 149)
    if blue:
        screen[y+10:y+16, x-12:x+12] = (227, 177, 46)
    if bar:
        screen[494:506, 185:537] = (9, 30, 186)
    return observe(screen, blank(), '烈炎秘境')


@pytest.mark.parametrize('x, direction', [(280, -1), (680, 1)])
def test_fire_landing_seen_through_skill_uses_recent_side(x, direction):
    seen = covered_circle_scene(x)
    assert seen.boss_bar and seen.player is None and seen.danger
    assert seen.fire_center_x == pytest.approx(480, abs=6)
    plan = middle_lane()
    plan.last_position = x, 278
    assert plan.decide(seen, 12).move == (direction, 0, 310)
    assert plan.last_position == (x, 278)
    assert not plan.decide(seen, 12.2).move


@pytest.mark.parametrize('change', [dict(stripe=True), dict(blue=False), dict(bar=False), dict(row=370)])
def test_fire_landing_requires_visible_rim_and_no_straight_lane(change):
    seen = covered_circle_scene(280, **change)
    assert seen.danger and seen.player is None
    assert seen.fire_center_x is None


@pytest.mark.parametrize('x, y, delay', [
    (270, 277, .21), (685, 282, .125), (686, 413, .22), (315, 281, .39), (245, 282, .32),
])
def test_fire_rim_only_changes_one_dodge(x, y, delay):
    at = 14
    plan = middle_lane(at)
    plan.last_position = x, y
    plan.position_at = at-delay
    seen = Scene(hp=41, danger=y+18, fire_center_x=480, boss_bar=True)
    expected = (-1 if x < 480 else 1, 0, 310)
    assert plan.decide(seen, at).move == expected
    assert plan.last_fire == (at, y+18)
    assert plan.facing == expected[0]
    assert plan.position_at == at-delay
    assert plan.decide(seen, at+1.31).move is None


@pytest.mark.parametrize('x, y, delay, escape, at', [
    (270, 277, .41, 0, 14), (270, 277, .15, 13.75, 14), (270, 277, .15, 0, 8.8),
    (316, 277, .15, 0, 14), (244, 277, .15, 0, 14), (270, 365, .15, 0, 14),
])
def test_fire_uncertain_side_keeps_vertical_dodge(x, y, delay, escape, at):
    plan = middle_lane(at)
    plan.last_position, plan.position_at = (x, y), at-delay
    plan.last_escape = escape
    seen = Scene(boss_bar=True, danger=y+24, fire_center_x=480)
    # 靠近上边界时仍向下，位于中排时向上。
    assert plan.decide(seen, at).move == (0, 1 if y < 285 else -1, 610)


def test_fire_rim_does_not_override_an_intervening_move_or_add_a_warning():
    for moved, danger in [(True, 320), (False, None), (False, 413)]:
        plan = middle_lane()
        plan.last_position = (270, 277)
        if moved:
            plan.last_move = 11.92
        assert plan.decide(Scene(danger=danger, fire_center_x=480), 12).move is None


def test_fire_rim_never_displaces_cleanse_or_substitution():
    for params, key in [(dict(scroll=True, cursed=True), '特殊秘卷'), (dict(substitute=True), '替身')]:
        plan = middle_lane()
        plan.last_position, plan.last_hp = (270, 277), 42
        scene = Scene(hp=32, danger=320, fire_center_x=480, **params)
        assert plan.decide(scene, 12).keys == (key,)


def test_fire_turns_back_toward_the_boss_after_leaving_the_circle():
    plan = middle_lane()
    plan.last_position, plan.progress_at = (685, 282), 11.5
    rim = Scene(danger=320, fire_center_x=482, boss_bar=True)
    assert plan.decide(rim, 12).move == (1, 0, 310)
    target = Scene(player=(696, 276), enemy=(446, 262), hp=60)
    turn = plan.decide(target, 14.3)
    assert turn.move == (-1, 0, 138)
    assert '普攻' in plan.decide(target, 14.5).keys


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


def _first_scroll_frame(x=374, y=264, angle=82, width=3, left=320, red=34, scroll=True):
    screen = np.full((540, 960, 3), 60, np.uint8)
    screen[12:, left:900, 2] += red
    if scroll:
        screen[202:236, 848:882] = (50, 202, 50)
    cv2.ellipse(screen, (x, y), (44, 15), 0, 90-angle//2, 90+angle//2, (228, 196, 82), width)
    return screen


@pytest.mark.parametrize('width,angle', [(3, 82), (5, 60)])
def test_fire_faint_arc_only_guides_the_first_exit(width, angle):
    screen = _first_scroll_frame(width=width, angle=angle)
    gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    s = observe(screen, gray, '烈炎秘境')
    assert s.scroll and s.fire_exit_left
    assert s.player is None and s.pickup is None and s.enemy is None and s.danger is None
    plan = Strategy('烈炎秘境')
    assert plan.decide(Scene(hp=100, player=(266, 310)), .9).move == (-1, -1, 1020)
    assert plan.decide(s, 2.5).move == (-1, 1, 560)
    assert plan.last_position == (266, 310)
    assert plan.decide(s, 3.4).move != (-1, 1, 560)


@pytest.mark.parametrize('variation', [
    dict(x=320), dict(x=420), dict(y=312), dict(angle=60, width=1),
    dict(left=0), dict(left=550), dict(red=90), dict(scroll=False),
])
def test_fire_faint_arc_alone_never_grants_an_exit(variation):
    screen = _first_scroll_frame(**variation)
    s = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '烈炎秘境')
    assert not s.fire_exit_left


@pytest.mark.parametrize('realm', ['毒风秘境', '水牢秘境', '雷霆秘境', '落岩秘境', '罡体秘境', '阴阳秘境'])
def test_fire_exit_never_changes_another_realm(realm):
    screen = _first_scroll_frame()
    s = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), realm)
    assert not s.fire_exit_left


@pytest.mark.parametrize('warning', ['红条', '管数', '已看见首领', '地火'])
def test_fire_first_exit_rejects_faint_arc_when_other_signs_are_visible(monkeypatch, warning):
    from naruto_daily.secret_realm import vision

    screen = _first_scroll_frame()
    if warning == '红条':
        screen[496:501, 190:530] = (20, 30, 220)
    elif warning == '管数':
        monkeypatch.setattr(vision, 'locate_boss_bar', lambda gray: (7, (0, 0)))
    elif warning == '已看见首领':
        monkeypatch.setattr(vision, '_fire_boss', lambda mini: (490, 300))
    else:
        monkeypatch.setattr(vision, '_fire_lane', lambda mini, pos: 300)
    s = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '烈炎秘境')
    assert s.scroll and s.player is None
    assert s.boss_bar or s.bars or s.enemy or s.danger
    assert not s.fire_exit_left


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


@pytest.mark.parametrize('hp,delay,hold', [(31, 2.11, True), (36, 2.11, False), (31, 3.4, False)])
def test_fire_keeps_the_old_landing_in_mind_when_another_warning_is_far_away(hp, delay, hold):
    plan = Strategy('烈炎秘境')
    for t in (100, 101, 102):
        plan.decide(Scene(hp=hp), t)
    circle = Scene(hp=hp, player=(310, 334), danger=342, fire_center_x=416)
    assert plan.decide(circle, 103.67).move == (0, 1, 610)
    away = Scene(hp=hp, player=(282, 402), enemy=(352, 344), danger=257)
    command = plan.decide(away, 103.67+delay)
    if hold:
        assert command.keys and not command.move
        close = Scene(hp=hp, player=(282, 402), enemy=(352, 344), danger=368)
        assert plan.decide(close, 106).move == (0, 1, 610)
    else:
        assert command.move == (0, -1, 408)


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


def _fire_after_substitute():
    plan = Strategy('烈炎秘境')
    for t in (42, 43, 44):
        plan.decide(Scene(hp=45), t)
    assert plan.decide(Scene(hp=41, substitute=True), 45).keys == ('替身',)
    return plan


@pytest.mark.parametrize('scroll', [(47, 424), (673, 260)])
def test_fire_checks_the_landing_before_walking_to_a_far_scroll(scroll):
    plan = _fire_after_substitute()
    old = Scene(hp=41, player=(248, 324), pickup=scroll, substitute=True)
    cmd = plan.decide(old, 45.15)
    assert not cmd.move and not cmd.keys
    # 落地后按新位置走，复查不占用六秒的捡卷间隔。
    new = Scene(hp=41, player=(514, 374), pickup=(690, 422))
    assert plan.decide(new, 45.3).move == (1, 1, 528)


@pytest.mark.parametrize('delay, lit, pickup, expected', [
    (.15, True, (490, 424), (0, 1, 468)),    # 近处卷轴可直接捡
    (.15, False, (285, 472), (-1, 1, 603)),  # 木桩已暗
    (.41, True, (285, 472), (-1, 1, 603)),   # 替身未成功时及时恢复
])
def test_fire_landing_check_never_blocks_a_near_scroll_or_waits_indefinitely(delay, lit, pickup, expected):
    plan = _fire_after_substitute()
    seen = Scene(hp=41, player=(486, 372), pickup=pickup, substitute=lit)
    assert plan.decide(seen, 45+delay).move == expected


def test_fire_landing_check_preserves_damage_and_cleansing():
    plan = _fire_after_substitute()
    plan.progress_at = 45
    far = Scene(hp=41, player=(248, 324), pickup=(47, 424), substitute=True)
    assert plan.decide(far, 45.14).keys
    held = Scene(hp=41, scroll=True, cursed=True, substitute=True)
    assert plan.decide(held, 45.28).keys == ('特殊秘卷',)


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
