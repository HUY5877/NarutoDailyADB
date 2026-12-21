"""落岩的石像识别、真身选择和移动追击。"""
import cv2
import numpy as np
import pytest

from naruto_daily.secret_realm.hud import statue_targets
from naruto_daily.secret_realm.strategy import Strategy
from naruto_daily.secret_realm.vision import Scene, observe
from secret_frames import PATCHES, blank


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


def _side_bottle(x, with_mark=True, with_base=True):
    from naruto_daily.secret_realm.hud import _templates

    gray = blank()
    hsv = np.zeros((540, 960, 3), np.uint8)
    icon = _templates()['armor_drop']
    h, w = icon.shape
    left, right = x-w//2, x+w//2
    if with_mark:
        gray[392:392+h, max(0, left):min(960, right)] = icon[:, max(0, -left):min(w, 960-left)]
    if with_base:
        hsv[440:464, max(0, x-36):x+36] = (119, 180, 240)
    return gray, hsv


@pytest.mark.parametrize('x', [2, 958])
@pytest.mark.parametrize('case', ['bottle', 'no_label', 'no_base', 'ice', 'above', 'inside', 'other_side'])
def test_rock_checks_the_partial_bottle_before_following_a_blue_ring(x, case):
    from naruto_daily.secret_realm.hud import armor_drop, armor_edge_glow

    gray, hsv = _side_bottle(x, case != 'no_label', case != 'no_base')
    if case == 'ice':
        hsv[:, :, 0] = 96
    assert armor_drop(gray, hsv) is None
    feet = {'above': (x, 320), 'inside': (480, 420), 'other_side': (960-x, 420)}
    assert armor_edge_glow(gray, hsv, feet.get(case, (x, 420))) == (case == 'bottle')


@pytest.mark.parametrize('x', [2, 958])
@pytest.mark.parametrize('base', [False, True])
def test_rock_does_not_chase_the_near_edge_bottle(monkeypatch, x, base):
    from naruto_daily.secret_realm import vision

    gray, hsv = _side_bottle(x, with_base=base)
    # 问号只露一侧时，蓝光也可能被当成普通脚环。
    monkeypatch.setattr(vision, '_cyan_ring', lambda *args: (x, 420))
    seen = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), gray, '落岩秘境')
    assert seen.player == (None if base else (x, 420))
    assert not seen.pickup


@pytest.mark.parametrize('x', [33, 551, 927])
def test_rock_still_finds_a_complete_bottle(x):
    from naruto_daily.secret_realm.hud import armor_drop

    gray, hsv = _side_bottle(x)
    assert armor_drop(gray, hsv) == (x, 452)


def _seated_boss_scene(x, case='both', offset=0, row=339):
    from naruto_daily.secret_realm.hud import _templates

    gray = blank()
    mask = _templates()['rock_mask']
    h, w = mask.shape
    if case != 'no_mask':
        gray[250:250+h, x-w//2:x-w//2+w] = mask
    if case == 'statue':
        gray[331:379, 345:377] = _templates()['stone']

    hsv = np.zeros((540, 960, 3), np.uint8)
    x += offset
    dim = (96, 83, 118)
    cv2.ellipse(hsv, (x, row), (55, 19), 0, 0, 360, dim, 6)
    hsv[:, x-29:x+29] = 0  # 下排首领遮住了青色脚环中间
    if case == 'right':
        hsv[:, :x] = 0
    elif case in ('left', 'cut_top', 'cut_bottom', 'glare'):
        hsv[:, x:] = 0
        if case == 'cut_top':
            hsv[:334] = 0
        elif case == 'cut_bottom':
            hsv[345:] = 0
        elif case == 'glare':
            hsv[290:305, x:x+70] = dim
    elif case == 'ray':
        hsv[334:342, x-60:x+60] = dim
    elif case == 'flash':
        hsv[303:391, x-54:x+54] = dim
    return observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), gray, '落岩秘境')


@pytest.mark.parametrize('x', [104, 271, 648, 855])
def test_rock_uses_both_dim_arcs_to_find_the_player_behind_a_seated_boss(x):
    scene = _seated_boss_scene(x)
    assert scene.player == pytest.approx((x, 339), abs=3)
    assert scene.enemy[1] - scene.player[1] > 90
    plan = Strategy('落岩秘境')
    plan.opening = 3
    plan.last_move = 70
    step = plan.decide(scene, 78)
    assert step.move[:2] == (0, 1)
    assert 500 <= step.move[2] <= 720
    assert not plan.decide(scene, 78.4).move


@pytest.mark.parametrize('case', ['left', 'right', 'ray', 'flash', 'statue', 'no_mask'])
def test_rock_rejects_unconfirmed_arcs_above_the_boss(case):
    assert _seated_boss_scene(271, case).player is None


@pytest.mark.parametrize('x', [104, 302, 555])
@pytest.mark.parametrize(('side', 'offset'), [('left', -40), ('right', 40)])
def test_rock_finds_the_outer_arc_beside_a_seated_boss(x, side, offset):
    scene = _seated_boss_scene(x, side, offset)
    assert scene.player == pytest.approx((x+offset, 339), abs=3)
    plan = Strategy('落岩秘境')
    plan.opening = 3
    plan.last_move = 105.61
    assert plan.decide(scene, 106.63).move[:2] == (0, 1)
    assert not plan.decide(scene, 106.77).move


@pytest.mark.parametrize(('side', 'offset'), [
    ('left', -15), ('right', 15), ('left', 40), ('right', -40),
    ('cut_top', -40), ('cut_bottom', -40), ('glare', -40),
])
def test_rock_rejects_partial_or_misplaced_outer_arcs(side, offset):
    assert _seated_boss_scene(302, side, offset).player is None


@pytest.mark.parametrize(('x', 'side', 'offset', 'row'), [
    (759, 'right', 40, 339), (855, 'left', -40, 339),
    (175, 'right', 40, 305), (759, 'right', 40, 322),
])
def test_rock_ignores_button_edges_and_high_cast_effects(x, side, offset, row):
    assert _seated_boss_scene(x, side, offset, row).player is None


@pytest.mark.parametrize('x', [99, 862])
def test_rock_does_not_search_an_incomplete_area_at_an_edge(x):
    assert _seated_boss_scene(x).player is None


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


@pytest.mark.parametrize('wave,hp,age,ms', [
    (3, 49, 16.45, 160), (2, 60, 15.6, 160), (2, 60, 15.5, 921),
    (1, 49, 16.45, 921), (3, 61, 16.45, 921), (3, None, 16.45, 921),
    (3, 49, 20.5, 921),
])
def test_rock_allows_time_to_finish_a_long_chase_before_meteors(wave, hp, age, ms):
    plan = Strategy('落岩秘境')
    plan.stone_started, plan.stone_seen = 90-age, 89
    plan.stone_prompt_at, plan.stone_waves = 86-age, wave
    plan.last_hp = hp
    visible = Scene(player=(302, 445), statues=((709, 445),), substitute=True, hp=hp)
    assert plan.decide(visible, 90).move == (1, 0, ms)


@pytest.mark.parametrize('wave,age,tail,previous,escape', [
    (3, 17.77, 44, 0, True), (2, 16.5, 35, 0, True), (2, 20.5, 39, 0, False),
    (3, 16.4, 38, 0, False), (1, 18, 39, 0, False), (2, 18, 34, 0, False),
    (3, 18, 54, 0, False), (3, 18, 39, 89, False),
])
def test_rock_accepts_one_missed_hit_only_in_a_later_meteor_wave(wave, age, tail, previous, escape):
    plan = Strategy('落岩秘境')
    plan.stone_started, plan.stone_seen, plan.stone_waves = 90-age, 89, wave
    plan.last_hp, plan.last_escape = 49, previous
    scene = Scene(statues=((284, 396),), hit_from=tail, substitute=True)
    assert (plan.decide(scene, 90).keys == ('替身',)) == escape
    if escape:
        assert plan.decide(scene, 90.2).keys == ()
        assert plan.last_hp == 49


def test_rock_short_detour_leaves_time_to_escape_the_first_meteor():
    plan = Strategy('落岩秘境')
    plan.stone_started, plan.stone_seen, plan.stone_prompt_at = 72, 89, 68
    plan.last_move, plan.last_attack = 88, 89
    plan.stone_chase = (88, -390)
    plan.health.extend((62, 62))
    visible = Scene(player=(708, 445), statues=((316, 343),), hp=62, scroll=True, substitute=True)
    assert plan.decide(visible, 90).move == (-1, -1, 160)
    assert plan.decide(Scene(hp=52, substitute=True), 90.5).keys == ('替身',)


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


@pytest.mark.parametrize('side', (-1, 1))
def test_rock_changes_row_before_retrying_a_blocked_diagonal(side):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.progress_at = 118.5
    boss = (480+side*320, 446)
    stuck = Scene(player=(480-side*226, 370), enemy=boss)
    assert plan.decide(stuck, 120.8).move[:2] == (side, 1)
    assert plan.decide(stuck, 122).move == (0, 1, 684)
    assert plan.decide(stuck, 123.2).move[:2] == (side, 1)
    assert plan.decide(stuck, 125).move == (side, -1, 1520)


@pytest.mark.parametrize('feet,now,escape', [
    ((315, 372), 122, False), ((254, 355), 122, False),
    ((254, 372), 123, False), ((254, 372), 122, True),
])
def test_rock_keeps_the_diagonal_after_progress_or_an_unreliable_step(feet, now, escape):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.progress_at = 118.5
    assert plan.decide(Scene(player=(258, 372), enemy=(675, 444)), 120.8).move[:2] == (1, 1)
    if escape:
        plan.last_escape = 121.1
    assert plan.decide(Scene(player=feet, enemy=(801, 446)), now).move[:2] == (1, 1)


def after_quick_break(direction):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.summons = 1
    plan.stone_prompt_at = 18.7
    plan.progress_at = 18.2
    plan.last_position = 480+direction*212, 438
    plan.position_at = 22.1
    plan.last_move = 23.2
    plan.facing = direction
    plan.rock_target = 480+direction*383, 446
    plan.rock_at = 26.4
    return plan


@pytest.mark.parametrize('direction', (-1, 1))
def test_rock_rechecks_before_crossing_a_hidden_nearby_summoner(direction):
    plan = after_quick_break(direction)
    hidden = Scene(enemy=(480+direction*383, 444))
    assert plan.decide(hidden, 26.6).move == (direction, 0, 650)
    assert plan.last_detour == 26.6
    arrived = Scene(player=(480+direction*325, 438), enemy=hidden.enemy)
    assert not plan.decide(arrived, 27.6).move


@pytest.mark.parametrize('change', [
    {'position_at': 21.5}, {'last_position': (620, 435)}, {'last_position': (690, 365)},
    {'last_position': (878, 438)}, {'last_escape': 24}, {'rock_at': 25},
    {'rock_target': (744, 444)}, {'summons': 2}, {'stone_waves': 1}, {'stone_prompt_at': 16.6},
])
def test_rock_keeps_the_full_detour_if_a_nearby_target_is_uncertain(change):
    plan = after_quick_break(1)
    for name, value in change.items():
        setattr(plan, name, value)
    assert plan.decide(Scene(enemy=(863, 444)), 26.6).move == (1, 0, 1520)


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


def test_second_meteor_has_no_text_and_statues_can_face_either_way():
    g = blank()
    g[330:403, 25:68] = PATCHES['stone_a']
    g[320:382, 440:493] = PATCHES['stone_b']
    im = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
    rock = observe(im, g, '落岩秘境')
    assert not rock.cue
    assert sorted(rock.statues) == [(45, 453), (466, 437)]
    assert not observe(im, g, '罡体秘境').statues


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


@pytest.mark.parametrize('side', [-1, 1])
@pytest.mark.parametrize('hidden, row', [(False, 380), (True, 449)])
def test_rock_checks_the_other_side_once_when_the_arrows_disagree_after_a_shuffle(side, hidden, row):
    plan = Strategy('落岩秘境')
    plan.stone_started = 57
    plan.stone_seen = plan.rock_at = 60.4
    plan.stone_waves = 2
    plan.last_move = 59.1
    plan.rock_target = (480-side*135, row)
    feet = (480+side*175, row)
    stone = Scene(player=feet, statues=(plan.rock_target,), hp=63, arrow=side)
    plan.decide(stone, 60.57)
    frame = Scene(player=feet, hp=63, arrow=side) if hidden else stone
    step = plan.decide(frame, 60.72)
    assert step.move[:2] == (side, -1 if row == 449 else 0)
    # 一轮只按反向箭头找一次。第二轮石像重新开始后还可以再找。
    assert plan.decide(stone, 63).move[0] == -side
    plan.stone_started = 87
    plan.stone_seen = plan.rock_at = 90.4
    plan.last_move = 89.1
    plan.decide(stone, 90.57)
    assert plan.decide(frame, 90.72).move[0] == side


@pytest.mark.parametrize('case', [
    'early', 'meteors', 'absent', 'flipped', 'stale', 'boss', 'all', 'damage', 'health', 'recent', 'detour',
])
def test_rock_does_not_leave_a_stone_on_an_unconfirmed_arrow(case):
    plan = Strategy('落岩秘境')
    plan.stone_waves = 2
    plan.stone_started = {'early': 58, 'meteors': 47}.get(case, 53)
    plan.stone_seen = plan.rock_at = 59.9
    plan.rock_target = (230, 380)
    plan.arrow = {'absent': None, 'flipped': -1}.get(case, 1)
    plan.stone_arrow = (1, 59.4 if case == 'stale' else 59.8, -100)
    plan.health.extend([68 if case == 'damage' else 65, 65])
    if case == 'recent':
        plan.progress_at = 57
    if case == 'detour':
        plan.last_detour = 56
    visible = ((230, 380), (335, 415), (30, 354)) if case == 'all' else ((230, 380),)
    frame = Scene(player=(600, 380), statues=visible, hp=None if case == 'health' else 65,
                  enemy=(300, 445) if case == 'boss' else None, arrow=1)
    assert plan.decide(frame, 60).move[0] == -1


@pytest.mark.parametrize('case, keep', [
    ('flash', True), ('late', False), ('moved', False), ('escape', False),
    ('impact', False), ('far', False), ('other_row', False),
])
def test_rock_rechecks_a_sudden_blue_flash_above_the_summoner(case, keep):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.stone_waves = 1
    plan.stone_seen = 23
    plan.last_position = (264, 365 if case == 'other_row' else 440)
    plan.position_at = 48.1 if case == 'late' else 48.55
    if case == 'moved':
        plan.last_move = 48.57
    if case == 'escape':
        plan.last_escape = 48.57
    if case == 'impact':
        plan.last_impact = 48.57
    scene = Scene(cue='statues', player=(520 if case == 'far' else 429, 325), enemy=(311, 444), hp=83)
    cmd = plan.decide(scene, 48.72)
    assert plan.last_position == ((264, 440) if keep else scene.player)
    if keep:
        assert not cmd.move
        assert plan.decide(scene, 49.15).move == (0, 1, 700)
        assert plan.last_position == scene.player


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


@pytest.mark.parametrize('side', [1, -1])
@pytest.mark.parametrize('case', [
    'hit', 'healthy', 'first', 'stale', 'flipped', 'recent', 'early', 'late', 'flash',
    'absent', 'lost', 'escape', 'impact', 'moved', 'boss', 'visible', 'progress', 'same',
])
def test_late_rock_chase_only_corrects_short_walk_when_a_stale_target_conflicts(side, case):
    from naruto_daily.secret_realm.tactics.rock import _chase_stone

    plan = Strategy('落岩秘境')
    plan.stone_started = {'early': 45.01, 'late': 36., 'healthy': 45.}.get(case, 40.)
    plan.stone_seen = 58.5 if case == 'flash' else 57.6
    plan.arrow = {'first': None, 'flipped': -side}.get(case, side)
    plan.stone_arrow = (side, 60., 59.5 if case == 'stale' else 59.84)
    plan.progress_at = 54. if case == 'progress' else 32.
    plan.under_attack_until = 59. if case == 'healthy' else 61.9
    plan.last_escape = 59. if case == 'escape' else 50.
    plan.last_impact = 59.1 if case == 'impact' else 50.
    plan.last_move = 59. if case == 'moved' else 55.
    if case == 'recent':
        plan.stone_seen = 59.7
    player = (480+side*178, 398)
    scene = Scene(player=None if case == 'lost' else player, hp=None if case == 'absent' else 59,
                  arrow=side, enemy=(412, 446) if case == 'boss' else None,
                  statues=((412, 445),) if case == 'visible' else ())
    dx = 280*side if case == 'same' else -280*side
    cmd = _chase_stone(plan, scene, player, dx, 0, 60.)
    if case in ('hit', 'healthy'):
        assert cmd.move == (side, 0, 650)
    else:
        assert cmd.move[0] == (side if case == 'same' else -side)


@pytest.mark.parametrize('side', [1, -1])
@pytest.mark.parametrize('substitute', [False, True])
def test_late_rock_disappearance_preserves_meteor_checks_before_walking(side, substitute):
    plan = Strategy('落岩秘境')
    plan.stone_started, plan.stone_prompt_at, plan.stone_seen = 40., 36., 57.6
    plan.rock_target, plan.rock_at = (480-side*85, 445), plan.stone_seen
    plan.stone_waves = plan.summons = 1
    plan.cue_at, plan.last_cue = 59.85, 'statues'
    plan.arrow, plan.stone_arrow = side, (side, 59.85, 59.7)
    plan.under_attack_until = 61.9
    scene = Scene(player=(480+side*178, 398), hp=59, arrow=side, cue='statues', substitute=substitute)
    cmd = plan.decide(scene, 60.)
    if substitute:
        assert cmd.move is None
        assert cmd.reason == '陨石将落，原地短打复查血条'
    else:
        assert cmd.move == (side, 0, 650)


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


def test_rock_stops_waiting_for_copies_after_the_statues_start_moving():
    plan = Strategy('落岩秘境')
    plan.stone_started = 23.77
    plan.rock_at = plan.last_attack = 24
    plan.stone_seen = 26
    assert plan.decide(Scene(), 26.3).move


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


def test_rock_saves_ultimate_and_keeps_a_small_skill_if_it_is_not_ready():
    plan = Strategy('落岩秘境')
    plan.opening = 2
    seen = Scene(pain_tendo=True, bars=12)
    plan.decide(seen, 3)
    plan.decide(seen, 4)
    # 只要首领掉血慢，名字被遮住或奥义已亮时都为石像留招。
    assert plan.decide(Scene(bars=12, ultimate_ready=True), 6).keys == ('二技能', '一技能', '普攻')
    assert plan.decide(Scene(bars=10, enemy=(480, 440)), 15.8).keys == ('二技能', '一技能', '普攻')
    assert plan.decide(Scene(bars=8, enemy=(480, 440)), 18).keys == ('二技能', '普攻')
    assert not plan.decide(Scene(cue='statues', bars=8), 19).keys
    stone = Scene(player=(365, 441), statues=((510, 440),), bars=8)
    assert '一技能' in plan.decide(stone, 23.5).keys
    assert '一技能' in plan.decide(Scene(bars=8, enemy=(480, 440)), 24).keys


def test_rock_saves_first_skill_after_second_break_until_third_statue():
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


@pytest.mark.parametrize('reads', [0, 1, 2])
def test_rock_uses_short_attacks_before_the_later_statues_swap(reads):
    plan = Strategy('落岩秘境')
    for i in range(reads):
        plan.decide(Scene(pain_tendo=True, bars=12), 3+i)
    stone = Scene(player=(385, 441), statues=((498, 440),), bars=7)
    assert '大招' in plan.decide(stone, 23).keys
    for start in (42, 76):
        for offset in (0, .3, 1.8):
            keys = plan.decide(stone, start+offset).keys
            assert '大招' not in keys
            assert keys[-3:] == ('二技能', '一技能', '普攻')
        # 一直看见同一个目标时，不应重复延后奥义。
        assert '大招' in plan.decide(stone, start+2).keys


@pytest.mark.parametrize('reads,hp,elapsed,ready,save', [
    (2, 40, 12, True, True),
    (2, 37, 12.03, True, True),
    (2, 37, 11.98, True, False),
    (2, 41, 13.9, True, False),
    (2, 37, 12.03, False, False),
    (1, 37, 12.03, True, True),
    (0, 32, 12.69, True, True),
])
def test_low_health_saves_points_two_seconds_earlier_at_a_visible_stone(
        reads, hp, elapsed, ready, save):
    plan = Strategy('落岩秘境')
    for i in range(reads):
        plan.decide(Scene(pain_tendo=True), .1+i*.2)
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


def test_rock_short_grab_does_not_replace_walk_to_a_distant_statue():
    plan = Strategy('落岩秘境')
    plan.decide(Scene(statues=((600, 440),)), 23)
    far = Scene(player=(215, 442), statues=((620, 440),), first_skill_soon=True)
    assert plan.decide(far, 44).move[0] == 1


@pytest.mark.parametrize('gap,visible,ms', [
    (325, True, 500), (-354, True, 792), (420, True, 915), (420, False, 500),
])
def test_rock_runs_farther_to_later_statues_only_when_both_feet_visible(gap, visible, ms):
    plan = Strategy('落岩秘境')
    plan.decide(Scene(statues=((440, 442),)), 23)
    plan.decide(Scene(cue='statues', player=(380, 395)), 32)
    follow = Scene(player=(380, 395) if visible else None, enemy=(380+gap, 444))
    assert plan.decide(follow, 33).move == (1 if gap > 0 else -1, 0, ms)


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


@pytest.mark.parametrize('x, first, second, age, hp, direction', [
    (645, 1, 1, 13, 90, 1), (235, -1, -1, 9, 90, -1),
    (645, None, 1, 13, 90, -1), (645, -1, 1, 13, 90, -1), (645, 1, None, 13, 90, -1),
    (645, 1, 1, 5.9, 90, -1), (645, 1, 1, 15, 90, -1),
    (645, 1, 1, 13, 76, -1), (645, 1, 1, 13, None, -1),
])
def test_rock_search_uses_repeated_arrow_after_statues_vanish(x, first, second, age, hp, direction):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.decide(Scene(cue='statues', hp=90), 20)
    plan.decide(Scene(cue='statues', player=(x, 432), statues=((x+20, 439),), hp=90), 24)
    t = 24 + age
    for now in range(26, int(t), 2):
        plan.decide(Scene(cue='statues', player=(x, 432), hp=90), now)
    # 距上次移动未满 3.5 秒时不搜索。下一帧再决定走哪边。
    plan.last_move = t - 3.6
    scene = Scene(cue='statues', player=(x, 432), arrow=first, hp=90)
    assert not plan.decide(scene, t-.2).move
    check = Scene(cue='statues', player=(x, 432), arrow=second, hp=hp)
    assert plan.decide(check, t).move == (direction, 0, 650)
    assert not plan.decide(check, t+1).move


@pytest.mark.parametrize('side, arrows, gap, escape, feet, expected', [
    (1, (1, 1, None), .16, 1.2, None, 1),
    (-1, (-1, None, -1), .16, 1.2, None, -1),
    (1, (None, 1, 1), .16, .33, None, 1),
    (1, (None, 1, None), .16, 1.2, None, -1),
    (1, (1, -1, 1), .16, 1.2, None, -1),
    (1, (1, 1, -1), .16, 1.2, None, -1),
    (1, (1, 1, None), .23, 1.2, None, -1),
    (1, (1, 1, None), .16, .25, None, -1),
    (1, (1, 1, None), .16, 3., None, -1),
    (1, (1, 1, None), .16, 1.2, (619, 432), -1),
])
def test_rock_blind_search_after_substitute_requires_two_fresh_arrows(
        side, arrows, gap, escape, feet, expected):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.decide(Scene(cue='statues', hp=90), 20)
    plan.decide(Scene(cue='statues', player=(470, 432), statues=((490, 439),), hp=90), 24)
    for now in range(26, 43, 2):
        plan.decide(Scene(cue='statues', hp=90), now)
    # 陨石命中，替身键已暗。原本左右交替的搜索会背离首领。
    plan.last_move = 40
    plan.last_impact = 43.6 - escape
    plan.explore = int(side < 0)
    for i, arrow in enumerate(arrows[:2]):
        scene = Scene(cue='statues', hp=79, arrow=arrow)
        assert not plan.decide(scene, 43.6 - (2-i)*gap).move
    check = Scene(cue='statues', hp=79, arrow=arrows[2], player=feet)
    assert plan.decide(check, 43.6).move == (expected, 0, 650)
    assert not plan.decide(check, 44.6).move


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
