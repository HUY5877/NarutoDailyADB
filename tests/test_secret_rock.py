"""落岩的脚环、陨石和忍者出招时机。"""
import cv2
import numpy as np
import pytest

from naruto_daily.secret_realm.hud import statue_targets
from naruto_daily.secret_realm.strategy import Strategy
from naruto_daily.secret_realm.vision import Scene, _ring, observe
from secret_frames import PATCHES, blank


@pytest.mark.parametrize('side', [-1, 1])
@pytest.mark.parametrize('case', [
    'jump', 'old', 'missing', 'moved', 'substitute', 'impact', 'new_boss', 'unseen',
    'statue', 'near', 'middle', 'above', 'below',
])
def test_rock_rechecks_a_sudden_jump_to_the_edge_only_if_the_boss_is_still(side, case):
    from naruto_daily.secret_realm.tactics import rock

    plan = Strategy('落岩秘境')
    plan.last_position = None if case == 'missing' else (480-side*209, 401)
    plan.position_at = 99.5 if case == 'old' else 99.85
    plan.rock_target, plan.rock_at = (480-side*165, 447), 99.85
    if case == 'moved':
        plan.last_move = 99.85
    if case == 'substitute':
        plan.last_escape = 99.85
    if case == 'impact':
        plan.last_impact = 99.85
    enemy = (480-side*125, 446) if case == 'new_boss' else (480-side*165, 446)
    if case == 'near':
        plan.last_position = (480+side*55, 401)
    x = 480+side*(429 if case == 'middle' else 475)
    y = {'above': 364, 'below': 476}.get(case, 405)
    scene = Scene(player=(x, y), enemy=None if case == 'unseen' else enemy,
                  statues=(enemy,) if case == 'statue' else ())
    checked = rock.observe(plan, scene, 100.)
    assert checked.player == (None if case == 'jump' else scene.player)
    assert checked.enemy == scene.enemy


def test_rock_accepts_the_edge_again_when_the_last_known_position_expires():
    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.last_position, plan.position_at = (271, 401), 99.53
    plan.rock_target, plan.rock_at = (315, 447), 99.53
    scene = Scene(player=(955, 405), enemy=(315, 446), hp=9)
    plan.decide(scene, 99.67)
    assert plan.last_position == (271, 401)
    plan.decide(scene, 100.05)
    assert plan.last_position == (955, 405)


def test_rock_does_not_follow_a_high_skill_flash_twice_when_the_feet_disappear():
    plan = Strategy('落岩秘境')
    plan.opening = 2
    for t, feet in [(36.48, (270, 437)), (36.62, (388, 325)), (37.44, None), (37.59, None)]:
        scene = Scene(cue='statues', statues=((343, 411),), player=feet, hp=90, bars=7, ultimate_points=0)
        cmd = plan.decide(scene, t)
        assert cmd.move is None and '普攻' in cmd.keys
        assert plan.last_position == (270, 437)
        assert plan.position_at == 36.48


@pytest.mark.parametrize('side', [-1, 1])
@pytest.mark.parametrize('old_y, dx, dy, high, ignored', [
    (437, 180, 45, 96, True),
    (437, 181, 45, 96, False),
    (437, 180, 46, 96, False),
    (437, 180, 45, 95, False),
    (320, 75, 10, -110, False),
])
def test_rock_rechecks_a_jump_only_from_beside_a_statue(side, old_y, dx, dy, high, ignored):
    from naruto_daily.secret_realm.tactics import rock

    plan = Strategy('落岩秘境')
    plan.last_position, plan.position_at = (480, old_y), 30.
    scene = Scene(cue='statues', statues=((50, 300), (480+side*dx, old_y+dy)),
                  player=(480+side*100, old_y-high))
    checked = rock.observe(plan, scene, 30.15)
    assert checked.player == (None if ignored else scene.player)
    assert checked.statues == scene.statues


@pytest.mark.parametrize('change, state', [
    ({'cue': None}, {}),
    ({'statues': ()}, {}),
    ({'danger': 325}, {}),
    ({'hit_from': 90}, {}),
    ({}, {'last_move': 30.}),
    ({}, {'last_escape': 30.}),
    ({}, {'last_impact': 30.}),
    ({}, {'under_attack_until': 31.}),
    ({}, {'last_position': None}),
    ({}, {'position_at': 29.7}),
])
def test_rock_allows_a_new_row_after_moving_or_being_hit(change, state):
    from naruto_daily.secret_realm.tactics import rock

    plan = Strategy('落岩秘境')
    plan.last_position, plan.position_at = (270, 437), 30.
    for field, value in state.items():
        setattr(plan, field, value)
    scene = Scene(player=(388, 325), **{'cue': 'statues', 'statues': ((343, 411),), **change})
    assert rock.observe(plan, scene, 30.15).player == scene.player


def test_rock_rechecks_the_new_row_only_until_the_last_good_position_expires():
    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.last_position, plan.position_at = (270, 437), 30.
    scene = Scene(player=(388, 325), cue='statues', statues=((343, 411),), hp=90)
    plan.decide(scene, 30.15)
    assert plan.last_position == (270, 437)
    plan.decide(scene, 30.43)
    assert plan.last_position == (388, 325)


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


@pytest.mark.parametrize('center', [(265, 482), (332, 491), (420, 485), (465, 486)])
def test_rock_uses_upper_arcs_when_the_boss_bar_covers_the_lower_ring(center):
    from naruto_daily.secret_realm.hud import _templates

    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, center, (54, 19), 0, 0, 360, (92, 213, 240), 6)
    hsv[494:] = 0
    hsv[:, center[0]-22:center[0]+22] = 0
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    gray = blank()
    assert observe(screen, gray, '落岩秘境').player is None
    gray[331:379, 183:215] = _templates()['stone']
    seen = observe(screen, gray, '落岩秘境')
    assert seen.statues == ((199, 440),)
    assert seen.player == pytest.approx(center, abs=2)
    # 其他位置的完整脚环仍然优先。
    cv2.ellipse(screen, (760, 341), (54, 19), 0, 0, 360, (230, 207, 36), 6)
    assert observe(screen, gray, '落岩秘境').player == pytest.approx((760, 341), abs=12)


@pytest.mark.parametrize('case', ['single', 'filled', 'faint', 'ray'])
def test_rock_does_not_infer_feet_from_a_glow_on_the_boss_bar(case):
    from naruto_daily.secret_realm.vision import _rock_feet_at_bar

    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (420, 485), (54, 19), 0, 0, 360, (92, 213, 240), 6)
    hsv[494:] = 0
    hsv[:, 398:442] = 0
    if case == 'single':
        hsv[:, 441:] = 0
    elif case == 'filled':
        hsv[464:494, 399:443] = (91, 230, 230)
    elif case == 'faint':
        hsv[:, :, 1] = 73
    else:
        hsv[:] = 0
        cv2.line(hsv, (140, 471), (556, 477), (92, 177, 219), 5)
    assert _rock_feet_at_bar(hsv) is None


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


@pytest.mark.parametrize('row', [336, 376])
@pytest.mark.parametrize('feet', [None, (320, 437), (320, 335)])
def test_rock_rechecks_feet_when_skill_rays_cross_the_statues(row, feet):
    from naruto_daily.secret_realm.hud import _templates

    hsv = np.zeros((540, 960, 3), np.uint8)
    for end in (310, 520, 700):
        cv2.line(hsv, (475, 315), (end, 125), (112, 241, 221), 16)
        cv2.line(hsv, (475, 315), (end, 490), (112, 241, 221), 16)
    cv2.line(hsv, (495, row), (589, row+14), (92, 220, 225), 9)
    if feet:
        cv2.ellipse(hsv, feet, (54, 19), 0, 0, 360, (92, 135, 225), 5)
    gray = blank()
    gray[331:379, 183:215] = _templates()['stone']
    seen = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), gray, '落岩秘境')
    assert seen.statues == ((199, 440),)
    if feet:
        assert seen.player == pytest.approx(feet, abs=5)
    else:
        assert seen.player is None


@pytest.mark.parametrize('case', ['feet', 'single', 'filled', 'too_close', 'faint', 'narrow', 'no_stone'])
def test_rock_finds_only_two_separate_cyan_arcs_between_buttons(case):
    from naruto_daily.secret_realm.hud import _templates

    hsv = np.zeros((540, 960, 3), np.uint8)
    cyan = (92, 76 if case == 'faint' else 175, 222)
    width = 9 if case == 'narrow' else 27
    top = 456 if case == 'too_close' else 449
    bottom = 473 if case == 'too_close' else 482
    hsv[top:top+6, 688:688+width] = cyan
    if case != 'single':
        hsv[bottom:bottom+6, 685:685+width] = cyan
    if case == 'filled':
        hsv[450:487, 686:716] = cyan
    gray = blank()
    if case != 'no_stone':
        gray[331:379, 183:215] = _templates()['stone']
    seen = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), gray, '落岩秘境')
    if case == 'feet':
        assert seen.player == (701, 468)
    else:
        assert seen.player is None


def test_rock_does_not_chase_a_bottle_base_when_the_joystick_hides_the_label():
    screen = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(screen, (230, 454), (44, 15), 0, 0, 360, (233, 72, 12), 6)
    mini = cv2.cvtColor(cv2.resize(screen, (480, 270)), cv2.COLOR_BGR2HSV)
    assert _ring(mini, True)
    assert observe(screen, blank(), '落岩秘境').player is None
    cv2.ellipse(screen, (686, 436), (54, 18), 0, 0, 360, (237, 205, 33), 7)
    p = observe(screen, blank(), '落岩秘境').player
    assert p and abs(p[0]-686) < 9 and abs(p[1]-436) < 10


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


def test_rock_does_not_chase_a_solid_flash_or_floating_damage_text():
    gray = blank()
    cv2.circle(gray, (386, 383), 95, 255, -1)
    cv2.putText(gray, '3565032', (605, 380), cv2.FONT_HERSHEY_SIMPLEX, 2, 253, 6)
    assert not statue_targets(gray)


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


def test_rock_does_not_cut_a_turn_short_during_meteors():
    plan = Strategy('落岩秘境')
    plan.stone_started, plan.stone_seen, plan.stone_prompt_at = 72, 89, 68
    plan.facing = 1
    visible = Scene(player=(508, 445), statues=((385, 445),), substitute=True)
    assert plan.decide(visible, 90).move == (-1, 0, 175)


@pytest.mark.parametrize('glow', [False, True])
def test_rock_tells_white_clouds_from_summoning_lights_with_bright_centers(glow):
    hsv = np.zeros((540, 960, 3), np.uint8)
    for center in ((449, 234), (553, 231)):
        if glow:
            cv2.circle(hsv, center, 20, (105, 220, 198), -1)
        cv2.ellipse(hsv, center, (17, 9), 0, 0, 360, (96, 32, 226), -1)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    s = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '落岩秘境')
    assert s.cue == ('statues' if glow else None)
    assert s.enemy == ((501, 444) if glow else None)


@pytest.mark.parametrize('ring,expected,cast', [
    ((370, 444), (370, 444), False),   # 红圈在左，右侧是玩家技能
    ((690, 444), (690, 444), True),
    ((424, 320), (688, 444), True),    # 技能挡在首领前，红圈误落在半空
    ((340, 474), (688, 444), True),
])
def test_rock_matches_summoning_lights_to_the_boss_on_the_cast_row(ring, expected, cast):
    hsv = np.zeros((540, 960, 3), np.uint8)
    for point in ((644, 222), (732, 226)):
        cv2.circle(hsv, point, 15, (100, 125, 248), -1)
    cv2.ellipse(hsv, ring, (48, 14), 0, 0, 360, (2, 245, 252), 7)
    cv2.ellipse(hsv, ring, (32, 9), 0, 0, 360, (24, 180, 248), -1)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    s = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '落岩秘境')
    assert s.enemy == pytest.approx(expected, abs=5)
    assert s.cue == ('statues' if cast else None)


@pytest.mark.parametrize('first_seen,second_at,expected', [
    (False, 44, 2), (True, 44, 2), (False, 46, 1),
])
def test_rock_counts_a_missed_wave_only_with_a_fresh_summon(first_seen, second_at, expected):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    statue = Scene(statues=((352, 444),), hp=85, bars=8, first_skill_soon=True)
    plan.decide(Scene(cue='statues'), 19)
    if first_seen:
        plan.decide(statue, 23)
    plan.decide(Scene(cue='statues'), 40)
    action = plan.decide(statue, second_at)
    assert plan.summons == 2 and plan.stone_waves == expected
    assert (action.keys == ('一技能',)) == (expected == 2)
    plan.decide(statue, second_at+.3)
    assert plan.stone_waves == expected


def test_rock_keeps_points_for_meteors_when_the_first_statues_were_missed():
    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.decide(Scene(cue='statues'), 19)
    plan.decide(Scene(cue='statues'), 40)
    statue = Scene(player=(302, 440), statues=((352, 444),), hp=40, bars=8, substitute=True)
    early = plan.decide(statue, 44)
    assert '大招' not in early.keys and '二技能' in early.keys
    plan.decide(statue, 51)
    late = plan.decide(statue, 58)
    assert '大招' not in late.keys and '替身' in late.reason
    assert plan.decide(Scene(hit_from=40, substitute=True), 58.1).keys == ('替身',)


@pytest.mark.parametrize('third,save', [(False, True), (True, False)])
def test_rock_releases_first_skill_after_final_prompt_even_without_visible_statues(third, save):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    for t in (19, 40):
        plan.decide(Scene(cue='statues'), t)
        plan.decide(Scene(statues=((362, 444),)), t+4)
    plan.bars = 7
    boss = Scene(player=(310, 444), enemy=(363, 444), bars=5, hp=63)
    plan.decide(boss, 64)
    plan.decide(boss, 64.25)
    if third:
        plan.decide(Scene(cue='statues'), 81)
    boss = Scene(player=(310, 444), enemy=(363, 444), bars=4, hp=63)
    plan.decide(boss, 87.8)
    plan.decide(boss, 88)
    action = plan.decide(boss, 88.25)
    assert plan.stone_waves == 2 and '普攻' in action.keys
    assert ('一技能' not in action.keys) == save


def test_rock_does_not_hold_first_skill_for_the_second_wave_on_the_third_summon():
    plan = Strategy('落岩秘境')
    plan.opening = 2
    for t in (19, 40, 83):
        plan.decide(Scene(cue='statues'), t)
    scene = Scene(player=(335, 444), statues=((378, 446),), bars=4, first_skill_soon=True)
    action = plan.decide(scene, 87)
    assert plan.stone_waves == plan.summons == 3
    assert '一技能' in action.keys and '二技能' in action.keys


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


@pytest.mark.parametrize('width,gap,feature,expected', [
    (9, 0, '', 13), (6, 0, '', 9), (11, 0, '', 15),
    (5, 0, '', None), (12, 0, '', None), (9, 1, '', None),
    (9, 0, '空槽', None), (9, 0, '单点', None), (9, 0, '断红', None),
    (9, 0, '断白', None), (9, 0, '亮尾', None), (9, 0, '冷却', None),
    (9, 0, '其他地图', None), (0, 0, '', None),
])
def test_rock_last_red_column_can_anchor_a_flash_but_not_read_health(width, gap, feature, expected):
    hsv = np.zeros((540, 960, 3), np.uint8)
    strip = hsv[30:34, 55:133]
    strip[:] = (175, 150, 42)
    strip[:, 0] = (8, 225, 250)
    strip[:, 1+gap:1+gap+width] = (4, 30, 232)
    if feature == '空槽':
        strip[:, 0] = 0
    if feature == '单点':
        strip[1:, 0] = 0
    if feature == '断红':
        strip[:, 11] = (8, 225, 250)
    if feature == '断白':
        strip[:, 4] = 0
    if feature == '亮尾':
        strip[:, 40:42] = (115, 150, 255)
    if feature != '冷却':
        hsv[461:499, 633:668] = (23, 164, 157)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    realm = '烈炎秘境' if feature == '其他地图' else '落岩秘境'
    seen = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), realm)
    assert seen.hp is None
    assert seen.hit_from == expected
    if expected == 13:
        plan = Strategy(realm)
        plan.decide(Scene(hp=13, statues=((662, 440),)), 92)
        plan.decide(Scene(hp=13), 110.85)
        plan.decide(Scene(hp=13), 111)
        assert plan.decide(seen, 111.14).keys == ('替身',)
        wait = plan.decide(seen, 111.29)
        assert not wait.keys and not wait.move
        assert plan.last_hp == 13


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


def _rock_after_first_wave(hp=94, bars=9):
    plan = Strategy('落岩秘境')
    plan.decide(Scene(hp=hp, cue='statues'), 19)
    for t, percent in ((29, 75), (29.3, 75), (29.6, 75), (30, 75), (30.2, 63), (30.5, 63)):
        plan.decide(Scene(hp=hp, bars=bars, bar_percent=percent), t)
    assert plan.summons == 1 and plan.progress_at == 30.5
    return plan


@pytest.mark.parametrize('bars, enemy, damage', [(9, (730, 444), 8), (10, None, 7)])
def test_rock_saves_two_points_at_a_single_hit_then_escapes_the_follow_up(bars, enemy, damage):
    plan = _rock_after_first_wave(88, bars)
    first = Scene(hp=88-damage, substitute=True, ultimate_points=2, enemy=enemy)
    cmd = plan.decide(first, 31.2)
    assert not cmd.keys and not cmd.move
    assert plan.last_escape < 0
    second = Scene(hp=88-damage-7, substitute=True, ultimate_points=2, enemy=enemy)
    assert plan.decide(second, 31.4).keys == ('替身',)


@pytest.mark.parametrize('state, hit', [
    ({'last_hp': 87}, {'hp': 79}), ({}, {'hp': 85}), ({}, {'ultimate_points': None}),
    ({}, {'ultimate_points': 1}), ({}, {'ultimate_points': 3}), ({}, {'arrow': 1}),
    ({}, {'cue': 'pillars'}), ({}, {'statues': ((305, 384),)}), ({}, {'danger': 370}),
    ({'bars': 8}, {}), ({'bars': 11}, {}), ({'summons': 2}, {}), ({'stone_seen': 26}, {}),
    ({'stone_prompt_at': 17}, {}), ({'stone_prompt_at': 22}, {}),
    ({'progress_at': 29}, {}), ({'under_attack_until': 32}, {}),
])
def test_rock_keeps_normal_substitution_outside_the_single_hit_window(state, hit):
    plan = _rock_after_first_wave(state.get('last_hp', 94), state.get('bars', 9))
    for key, value in state.items():
        setattr(plan, key, value)
    scene = Scene(**dict({'hp': 86, 'substitute': True, 'ultimate_points': 2}, **hit))
    assert plan.decide(scene, 31.2).keys == ('替身',)


@pytest.mark.parametrize('flash', [False, True])
@pytest.mark.parametrize('side', [-1, 1])
def test_rock_rechecks_both_hidden_positions_after_substitution(flash, side):
    plan = Strategy('落岩秘境')
    stone = (480+side*320, 410)
    for t in (76, 84, 92, 94.8):
        plan.decide(Scene(hp=38, statues=(stone,)), t)
    hit = Scene(player=(480, 410), substitute=True, hp=None if flash else 27,
                hit_from=38 if flash else None)
    assert plan.decide(hit, 95.4).keys == ('替身',)
    # 替身已进入冷却。不能沿用换位前的距离连续走两次，或把这两次算作撞柱。
    for t in (95.6, 96.65):
        cmd = plan.decide(Scene(hp=27), t)
        assert cmd.move is None and cmd.keys == ('二技能', '一技能', '普攻')
    # 重新看见石像和落点后，按新方向接近。
    fresh = Scene(hp=27, player=(480, 410), statues=((480-side*320, 410),))
    assert plan.decide(fresh, 96.8).move[0] == -side


def test_rock_does_not_delay_chase_when_a_new_position_is_available():
    plan = Strategy('落岩秘境')
    for t in (76, 84, 92, 94.8):
        plan.decide(Scene(hp=38, statues=((160, 410),)), t)
    hit = Scene(player=(480, 410), substitute=True, hp=27)
    assert plan.decide(hit, 95.4).keys == ('替身',)
    assert plan.decide(Scene(hp=27, player=(590, 410)), 95.6).move == (-1, 0, 650)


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


def test_stalled_rock_chase_leaves_the_lower_lane_after_confirming_the_arrow():
    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.last_move = 4
    plan.decide(Scene(player=(244, 455), arrow=1), 8)
    cmd = plan.decide(Scene(arrow=1), 8.5)
    assert cmd.move[:2] == (1, -1)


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


@pytest.mark.parametrize('flags', [{}, {'pain_tendo': True}, {'gaara': True}])
def test_rock_aligns_while_waiting_then_reaches_rock_boss_in_one_swipe(flags):
    plan = Strategy('落岩秘境')
    spawn = Scene(player=(262, 419), enemy=(937, 447), **flags)
    for t in (.35, .56, .77):
        assert not plan.decide(spawn, t).move
    assert plan.decide(spawn, .96).move == (0, 1, 240)
    aligned = Scene(player=(260, 440), enemy=(934, 447))
    assert not plan.decide(aligned, 1.47).move
    assert plan.decide(aligned, 1.67).move == (1, 0, 1690)
    close = Scene(player=(334, 440), enemy=(450, 445))
    assert '二技能' in plan.decide(close, 3.75).keys


@pytest.mark.parametrize('player,enemy', [
    (None, (934, 447)), ((260, 419), None),
    ((260, 419), (854, 447)), ((230, 419), (939, 447)),
    ((260, 398), (934, 447)), ((260, 419), (909, 441)), ((260, 419), (961, 441)),
])
def test_rock_keeps_the_normal_start_without_a_clear_path(player, enemy):
    plan = Strategy('落岩秘境')
    spawn = Scene(player=player, enemy=enemy)
    assert not plan.decide(spawn, 1.1).move
    assert plan.decide(spawn, 1.6).move == (0, 1, 240)
    assert plan.decide(spawn, 2.2).move == (1, 0, 1370)


def test_rock_rechecks_the_gap_after_the_opening_step():
    plan = Strategy('落岩秘境')
    assert plan.decide(Scene(player=(261, 419), enemy=(934, 447)), .95).move == (0, 1, 240)
    assert plan.decide(Scene(enemy=(934, 447)), 2.12).move == (1, 0, 1370)


def test_rock_saves_first_skill_after_a_long_first_wave_when_hurt():
    plan = Strategy('落岩秘境')
    for at in (3, 4):
        plan.decide(Scene(pain_tendo=True, bars=12), at)
    stone = Scene(player=(385, 441), statues=((498, 440),), bars=8, hp=90)
    for at in (23.3, 30, 36, 39.6):
        assert '一技能' in plan.decide(stone, at).keys
    boss = Scene(player=(385, 441), enemy=(498, 440), bars=8, hp=47)
    plan.decide(boss, 46.5)
    plan.decide(boss, 46.7)
    # 首轮陨石打掉近半血。刚见到首领时先用二技能，给第二座真身留一技能。
    assert plan.decide(boss, 47.7).keys == ('二技能', '大招', '普攻')
    assert '一技能' not in plan.decide(Scene(bars=5, hp=41, enemy=(498, 440)), 55.3).keys
    assert plan.decide(stone, 55.8).keys == ('二技能', '一技能', '普攻')


@pytest.mark.parametrize('reads,hp,bars,duration,elapsed,save', [
    (2, 50, 4, 12, 24, True), (1, 40, 8, 12, 24, True), (2, 51, 8, 12, 24, False),
    (2, 40, 3, 12, 24, False), (2, 40, 8, 2, 24, False), (2, 40, 8, 12, 19, False),
    (2, 40, 8, 12, 33, False), (2, None, 8, 12, 24, False),
])
def test_rock_first_wave_reservation_does_not_delay_a_quick_finish(reads, hp, bars, duration, elapsed, save):
    plan = Strategy('落岩秘境')
    for i in range(reads):
        plan.decide(Scene(pain_tendo=True), .1+i*.2)
    plan.opening = 2
    plan.stone_waves = 1
    plan.stone_started = 23
    plan.stone_seen = 23 + duration
    plan.last_hp, plan.bars = hp, bars
    cmd = plan.decide(Scene(player=(385, 441), enemy=(498, 440), hp=hp, bars=bars), 23 + elapsed)
    assert ('一技能' not in cmd.keys) == save


@pytest.mark.parametrize('reads,bars,reserve', [
    (1, 5, True), (2, 2, False), (2, 3, True), (2, 4, True), (2, 6, True), (2, 7, False),
])
def test_rock_late_reservation_only_in_range(reads, bars, reserve):
    plan = Strategy('落岩秘境')
    for i in range(reads):
        plan.decide(Scene(pain_tendo=True), .1+i*.2)
    plan.opening = 2
    for at in (23, 23.2, 42, 42.2):
        plan.decide(Scene(statues=((500, 440),), bars=8), at)
    boss = Scene(bars=bars, enemy=(500, 440))
    plan.decide(boss, 45)
    assert ('一技能' not in plan.decide(boss, 45.2).keys) == reserve


@pytest.mark.parametrize('reads,waves,elapsed,ready,enemy,progress,save', [
    (2, 2, 14, True, None, 9, True),
    (2, 2, 16.8, True, None, 20, True),
    (2, 3, 19, True, None, 12, True),
    (2, 1, 16, True, None, 15, False),
    (1, 2, 16, True, None, 15, True),
    (2, 2, 13.9, True, None, 15, False),
    (2, 2, 24, True, None, 15, False),
    (2, 2, 16, False, None, 15, False),
    (2, 2, 16, True, (495, 441), 15, False),
    (2, 2, 16, True, None, 5, False),
])
def test_rock_keeps_points_for_substitution_when_meteors_are_due(
        reads, waves, elapsed, ready, enemy, progress, save):
    plan = Strategy('落岩秘境')
    for i in range(reads):
        plan.decide(Scene(pain_tendo=True), .1+i*.2)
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


def test_rock_one_bad_health_read_cannot_disable_a_normal_ultimate():
    plan = Strategy('落岩秘境')
    plan.health.extend((62, 62))
    plan.stone_waves = 2
    plan.stone_started = 60
    plan.stone_seen = 74.8
    stone = Scene(hp=58, player=(317, 404), statues=((413, 385),), substitute=True)
    assert '大招' in plan.decide(stone, 75).keys


@pytest.mark.parametrize('reads,soon,expected', [(2, True, True), (1, True, True), (0, True, True), (2, False, False)])
def test_rock_short_first_skill_window_starts_once_on_the_second_wave(reads, soon, expected):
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


@pytest.mark.parametrize('dx,at,reads,visible,duration', [
    (-353, 21.3, 2, True, 956), (-236, 21.4, 2, True, 546), (450, 21, 2, True, 1120),
    (353, 19.8, 2, True, 500), (353, 22.3, 2, True, 500), (353, 21, 1, True, 956),
    (353, 21, 2, False, 500),
])
def test_rock_only_extends_approach_with_live_feet_after_landing(dx, at, reads, visible, duration):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    for i in range(reads):
        plan.decide(Scene(pain_tendo=True, bars=12), 3+i)
    player = (411, 442)
    plan.decide(Scene(cue='statues', player=player, bars=8), at-.2)
    scene = Scene(cue='statues', player=player if visible else None, enemy=(411+dx, 444), bars=8)
    assert plan.decide(scene, at).move == (1 if dx > 0 else -1, 0, duration)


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


@pytest.mark.parametrize('reads,bars,at', [(1, 12, 16.54), (2, 5, 18), (2, 11, 25), (2, None, 18)])
def test_rock_does_not_reserve_first_skill_outside_the_first_slow_wave(reads, bars, at):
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


def test_other_realms_do_not_turn_for_an_ice_scroll():
    plan = Strategy('落岩秘境')
    plan.last_pickup = plan.last_move = 40
    plan.facing = -1
    assert plan.decide(Scene(player=(260, 400), enemy=(480, 400), scroll=True), 41).keys == ('特殊秘卷',)
