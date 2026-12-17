"""我爱罗[疾风传]只在落岩使用提前放砂的时机。"""
from dataclasses import replace

import cv2
import numpy as np
import pytest

from naruto_daily.secret_realm.hud import _templates
from naruto_daily.secret_realm.strategy import Strategy
from naruto_daily.secret_realm.vision import Scene, _rock_overlapping_player, observe


def test_gaara_needs_the_right_form_and_all_four_points_on_rock():
    gray = np.zeros((540, 960), np.uint8)
    gray[13:26, 64:137] = _templates()['gaara']
    pic = np.zeros((540, 960, 3), np.uint8)
    pic[38:48, 52:82] = (15, 186, 244)
    first = observe(pic, gray, '落岩秘境')
    assert first.gaara and not first.pain_tendo and not first.ultimate_ready
    pic[38:48, 82:92] = (15, 186, 244)
    full = observe(pic, gray, '落岩秘境')
    assert full.ultimate_ready and not full.ultimate_casting
    assert not observe(pic, gray, '水牢秘境').gaara
    gray[:, 98:] = 0  # 只看清名字，未确认形态。
    assert not observe(pic, gray, '落岩秘境').gaara


@pytest.mark.parametrize('extra,visible', [('重叠', True), ('单边', False), ('太高', False),
                                         ('亮片', False), ('太近', False)])
def test_rock_requires_two_close_aligned_fragments_of_the_same_ring(extra, visible):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[426:438, 221:239] = (93, 126, 204)
    if extra != '单边':
        top, x = (402 if extra == '太高' else 415), (255 if extra == '太近' else 293)
        hsv[top:top+12, x:x+20] = (91, 156, 244)
    if extra == '亮片':
        hsv[409:447, 283:350] = (91, 156, 244)
    player = _rock_overlapping_player(hsv, (291, 444))
    assert player == ((266, 426) if visible else None)


@pytest.mark.parametrize('missing', [None, 'robe', 'hair', 'arc', 'wide', 'gaara', 'mask', 'far'])
def test_gaara_hidden_between_buttons_requires_hair_robe_and_arc(monkeypatch, missing):
    from naruto_daily.secret_realm import vision

    mask = None if missing == 'mask' else (320 if missing == 'far' else 675, 444)
    monkeypatch.setattr(vision, 'rock_mask_target', lambda gray: mask)
    gray = np.zeros((540, 960), np.uint8)
    if missing != 'gaara':
        gray[13:26, 64:137] = _templates()['gaara']

    hsv = np.zeros((540, 960, 3), np.uint8)
    if missing != 'hair':
        hsv[320:335, 682:712] = (173, 112, 140)
    if missing != 'robe':
        hsv[422:458, 689:718] = (174, 96, 102)
    if missing != 'arc':
        hsv[493:499, 688:720] = (92, 180, 215)
    if missing == 'wide':
        hsv[493:499, 669:742] = (92, 180, 215)
    scene = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), gray, '落岩秘境')
    assert scene.player == ((704, 480) if missing is None else None)


def opening(reads=2, bars=10):
    plan = Strategy('落岩秘境')
    for index, t in enumerate((3, 4, 5)):
        plan.decide(Scene(bars=bars, hp=90, gaara=index < reads), t)
    return plan


def near(**changes):
    return replace(Scene(player=(268, 431), enemy=(292, 446), bars=10, hp=90,
                         ultimate_ready=True, substitute=True, cue='statues'), **changes)


@pytest.mark.parametrize('time,reads,ready,enemy,cast', [
    (21.22, 2, True, (292, 446), True),
    (22.30, 2, True, (292, 446), True),
    (21.17, 2, True, (292, 446), False),
    (22.31, 2, True, (292, 446), False),
    (21.22, 1, True, (292, 446), False),
    (21.22, 2, False, (292, 446), False),
    (21.22, 2, True, (293, 495), False),
    (21.22, 2, True, (602, 449), False),
    (21.22, 2, True, (173, 449), False),
    (21.22, 2, True, None, False),
])
def test_first_sand_cast_needs_early_identity_close_feet_and_a_live_target(time, reads, ready, enemy, cast):
    plan = opening(reads)
    plan.decide(near(), 19.2)
    assert (plan.decide(near(enemy=enemy, ultimate_ready=ready), time).keys == ('大招',)) == cast


@pytest.mark.parametrize('then,move,arrow,cast', [
    (21.03, False, None, True), (20.4, False, None, False),
    (21.03, True, None, False), (21.03, False, 1, False),
])
def test_gaara_reuses_a_just_observed_position_only_when_still(then, move, arrow, cast):
    plan = opening()
    plan.decide(near(), 19.2)
    plan.decide(near(), then)
    if move:
        plan.last_move = then+.1
    hidden = near(player=None, arrow=arrow)
    assert (plan.decide(hidden, 21.64).keys == ('大招',)) == cast


@pytest.mark.parametrize('direction', [-1, 1])
def test_gaara_waits_after_knockdown_if_already_in_cast_range(direction):
    plan = opening()
    plan.facing = direction
    x = 280 if direction == -1 else 680
    target = (x + direction*176, 446)
    plan.decide(near(player=(x, 428), enemy=target, cue=None), 18.17)
    plan.decide(near(player=None, enemy=None), 18.84)
    hidden = near(player=None, enemy=target)
    for at in (20.2, 20.9, 21.31):
        action = plan.decide(hidden, at)
        assert not action.move and not action.keys
    # 看到脚环落地，才允许朝前放砂。
    assert plan.decide(near(player=(x, 438), enemy=target), 21.61).keys == ('大招',)


@pytest.mark.parametrize('reason', ['other', 'cooldown', 'far', 'row', 'old', 'turn', 'escaped', 'arrow'])
def test_rock_hidden_approach_still_required_without_close_gaara(reason):
    plan = opening(1 if reason == 'other' else 2)
    plan.facing = -1
    player = (370 if reason == 'far' else 280, 356 if reason == 'row' else 428)
    plan.decide(near(player=player, enemy=(player[0]-100, player[1]), cue=None), 16.8 if reason == 'old' else 18.17)
    if reason == 'turn':
        plan.facing = 1
    if reason == 'escaped':
        plan.last_escape = 18.42
    plan.decide(near(player=None, enemy=None), 18.84)
    hidden = near(player=None, enemy=(106, 446), ultimate_ready=reason != 'cooldown',
                  arrow=-1 if reason == 'arrow' else None)
    assert plan.decide(hidden, 20.2).move == (-1, 0, 920)


@pytest.mark.parametrize('hp,ready,save', [(80, True, True), (79, True, False), (81, False, False)])
def test_rock_saves_one_point_at_first_knockback_only_if_healthy_and_ready(hp, ready, save):
    plan = opening()
    hit = near(hp=hp, ultimate_ready=ready)
    assert (plan.decide(hit, 18.8).keys != ('替身',)) == save


@pytest.mark.parametrize('count,bars', [(1, 9), (2, 5)])
def test_fast_break_without_visible_statues_still_reserves_sand_once(count, bars):
    plan = opening()
    start = 19.2
    for i in range(count):
        start = 19.2 + i*29
        plan.decide(near(), start)
        plan.decide(near(), start+.4)
    assert plan.sand_waves == count and not plan.stone_waves
    boss = near(cue=None, bars=bars)
    plan.decide(boss, start+8)
    now = start+8.2
    assert plan.decide(boss, now).keys == ('一技能', '二技能', '普攻')
    assert '大招' in plan.decide(boss, now+6).keys  # 停伤时不继续等。
    plan.progress_at = now+10
    assert '大招' in plan.decide(boss, now+11.1).keys
    plan.decide(near(bars=bars), now+12)
    assert plan.decide(near(bars=bars), now+14).keys == ('大招',)


@pytest.mark.parametrize('side', [-1, 1])
def test_late_summon_banner_still_allows_gaara_to_face_the_statue_before_casting(side):
    plan = opening(bars=11)
    plan.facing = side
    plan.last_move = plan.last_dodge = 18.7
    x = 480 + 210*side
    enemy = (x + 204*side, 444)
    plan.decide(near(player=None, enemy=enemy, bars=11), 19.55)
    landed = near(player=(x, 430), enemy=enemy, bars=11)
    assert not plan.decide(landed, 20.62).move
    assert plan.decide(landed, 20.84).move == (side, 0, 175)
    assert not plan.decide(landed, 21.25).keys
    # 镜头已经转向，重新认到首领和自己的脚环才放砂。
    facing = near(player=(480-55*side, 430), enemy=(480+70*side, 444), bars=11)
    assert plan.decide(facing, 21.61).keys == ('大招',)


@pytest.mark.parametrize('reads,ready,dx', [(1, True, 200), (2, False, 200), (2, True, 72)])
def test_early_sand_turn_requires_gaara_full_points_and_room_to_move(reads, ready, dx):
    plan = opening(reads=reads)
    plan.facing = -1
    plan.decide(near(player=None, enemy=None), 19.55)
    landed = near(player=(270, 430), enemy=(270-dx, 444), ultimate_ready=ready)
    assert not plan.decide(landed, 20.84).move


@pytest.mark.parametrize('side', [-1, 1])
def test_first_sand_retries_a_turn_interrupted_in_the_air_before_casting(side):
    plan = opening(bars=11)
    plan.facing = -side
    x = 480 + 210*side
    falling = near(player=(x, 408), enemy=(x+160*side, 444), bars=11)
    assert plan.decide(falling, 19.62).move == (side, 0, 175)
    # 落地后镜头还没转过去，离奥义起手还剩不到半秒。
    landed = replace(falling, player=(x, 434))
    assert not plan.decide(landed, 20.81).move
    assert plan.decide(landed, 20.88).move == (side, 0, 175)
    assert not plan.decide(landed, 21.12).move
    turned = near(player=(480-62*side, 432), enemy=(480+54*side, 444), bars=11)
    assert not plan.decide(turned, 21.31).keys
    assert plan.decide(turned, 21.66).keys == ('大招',)


@pytest.mark.parametrize('change', [
    dict(player=None), dict(enemy=None), dict(enemy=(119, 330)), dict(enemy=(33, 444)),
    dict(enemy=(208, 444)), dict(ultimate_ready=False), dict(player=(540, 434), enemy=(401, 444)),
])
def test_first_sand_does_not_repeat_a_turn_without_confirming_the_landing(change):
    plan = opening()
    plan.facing = 1
    falling = near(player=(276, 408), enemy=(116, 444))
    assert plan.decide(falling, 19.62).move == (-1, 0, 175)
    landed = replace(falling, player=(276, 434))
    assert not plan.decide(replace(landed, **change), 20.88).move


def after_first_statues(last_seen=33):
    plan = opening(bars=11)
    plan.decide(near(bars=11), 19)
    for t in (22, 29, last_seen):
        plan.decide(near(bars=11, statues=((292, 446),), enemy=None), t)
    return plan


@pytest.mark.parametrize('last_seen,now,hold', [
    (33, 46.2, True), (31, 54.9, True), (30.9, 46.2, False), (33, 55, False),
])
def test_after_long_first_wave_gaara_can_start_saving_at_ten_bars(last_seen, now, hold):
    plan = after_first_statues(last_seen)
    boss = near(cue=None)
    plan.decide(boss, now-.2)
    cmd = plan.decide(boss, now)
    assert ('大招' not in cmd.keys) == hold
    assert '普攻' in cmd.keys and not plan.sand_until
    assert '大招' in plan.decide(boss, now+5).keys


@pytest.mark.parametrize('percent,hold', [(62, True), (75, True), (76, False), (None, False)])
def test_long_first_wave_keeps_sand_until_the_second_summon_if_close(percent, hold):
    plan = after_first_statues()
    for t in (46, 46.2, 51.4, 51.6):
        plan.decide(near(bars=10 if t < 50 else 9, cue=None), t)
    assert plan.sand_until == 62.6  # 提前留招不占用九管时的等候时间。
    boss = near(bars=8, bar_percent=percent, cue=None)
    for step in range(5):
        cmd = plan.decide(boss, 62 + step*.2)
    assert ('大招' not in cmd.keys) == hold
    plan.decide(near(bars=8), 63)
    assert plan.decide(near(bars=8), 65.1).keys == ('大招',)


def approaching_second_summon(ready=True):
    plan = opening()
    plan.decide(near(), 19)
    for t in (29.8, 30):
        plan.decide(near(cue=None, bars=9, ultimate_ready=ready), t)
    assert plan.sand_until == 41
    return plan


@pytest.mark.parametrize('bars,percent,elapsed,hold', [
    (8, 33, 11, True),
    (8, 50, 17.8, True),
    (8, 50, 18, False),
    (8, 51, 12, False),
    (8, None, 12, False),
    (9, 33, 12, False),
    (7, 33, 12, False),
])
def test_second_summon_has_a_short_extension_at_the_end_of_bar_eight(bars, percent, elapsed, hold):
    plan = approaching_second_summon()
    boss = near(cue=None, bars=bars, bar_percent=percent)
    for step in range(4):
        plan.decide(boss, 29 + elapsed + .2*step)
    plan.progress_at = 30 + elapsed - .5
    cmd = plan.decide(boss, 30 + elapsed)
    assert ('大招' not in cmd.keys) == hold
    assert '普攻' in cmd.keys


@pytest.mark.parametrize('bars,percent,hold', [
    (9, 26, False), (9, 25, True), (9, None, False), (8, 95, True), (7, 95, True), (6, 92, False),
])
def test_gaara_recharges_after_the_usual_second_summon_wait(bars, percent, hold):
    plan = approaching_second_summon(ready=False)
    boss = near(cue=None, bars=bars, bar_percent=percent, ultimate_ready=False)
    for t in (47, 47.2, 47.4, 47.6):
        plan.decide(boss, t)
    full = replace(boss, ultimate_ready=True)
    cmd = plan.decide(full, 49)
    assert '普攻' in cmd.keys and ('大招' not in cmd.keys) == hold
    if hold:
        plan.decide(near(bars=7), 50)
        assert plan.decide(near(bars=7), 52.2).keys == ('大招',)


@pytest.mark.parametrize('bars,elapsed,last_hit,hold', [
    (8, 0, .14, True),
    (8, 1.75, 1.9, True),
    (8, 2, .2, False),
    (8, 1.25, 2, False),
    (9, 1, .2, False),
    (7, 1, .2, False),
])
def test_gaara_avoids_queueing_an_ultimate_while_refilling_at_bar_eight(bars, elapsed, last_hit, hold):
    plan = approaching_second_summon(ready=False)
    boss = near(cue=None, bars=bars, bar_percent=90, ultimate_ready=False)
    for t in (38.2, 38.4, 38.6, 38.8):
        plan.decide(boss, t)
    plan.progress_at = 41 + elapsed - last_hit
    cmd = plan.decide(boss, 41 + elapsed)
    assert ('大招' not in cmd.keys) == hold
    assert set(cmd.keys) >= {'一技能', '二技能', '普攻'}


def test_gaara_keeps_attacking_while_the_last_point_lights_up():
    plan = approaching_second_summon(ready=False)
    boss = near(cue=None, bars=8, bar_percent=94, ultimate_ready=False)
    for t in (40.2, 40.4, 40.6, 40.8):
        plan.decide(boss, t)
    assert '大招' not in plan.decide(boss, 41.3).keys
    full = replace(boss, bar_percent=78, ultimate_ready=True)
    for t in (42.4, 42.6, 43.4):
        assert '大招' not in plan.decide(full, t).keys
    plan.decide(near(bars=8), 44)
    assert plan.decide(near(bars=8), 46.1).keys == ('大招',)


def test_gaara_waits_only_for_the_next_health_read_when_stalled():
    plan = approaching_second_summon(ready=False)
    boss = near(cue=None, bars=9, bar_percent=20, ultimate_ready=False)
    for t in (38, 38.2, 38.4, 38.6):
        plan.decide(boss, t)
    full = replace(boss, ultimate_ready=True)
    assert '大招' not in plan.decide(full, 48).keys
    assert '大招' in plan.decide(full, 48.8).keys


def test_gaara_full_points_do_not_extend_the_wait_again():
    plan = approaching_second_summon(ready=False)
    boss = near(cue=None, bars=8, bar_percent=100, ultimate_ready=False)
    for t in (47, 47.2, 47.4, 47.6):
        plan.decide(boss, t)
    full = replace(boss, ultimate_ready=True)
    assert '大招' not in plan.decide(full, 49).keys
    for t in (52, 52.2, 52.4):
        plan.decide(replace(full, bar_percent=72), t)
    assert '大招' not in plan.decide(full, 54.9).keys
    assert '大招' in plan.decide(full, 55).keys


@pytest.mark.parametrize('summon', [True, False])
def test_gaara_uses_saved_sand_on_summon_or_if_damage_stops(summon):
    plan = approaching_second_summon()
    boss = near(cue=None, bars=8, bar_percent=33)
    for t in (40, 40.2, 40.4, 40.6):
        plan.decide(boss, t)
    assert '大招' not in plan.decide(boss, 41.1).keys
    if summon:
        plan.decide(near(bars=8), 42.3)
        assert plan.decide(near(bars=8), 44.4).keys == ('大招',)
    else:
        assert '大招' in plan.decide(boss, 46.2).keys


@pytest.mark.parametrize('percent,hold', [(None, False), (78, False), (56, False), (55, True), (47, True)])
def test_gaara_saves_a_fast_fourth_point_before_the_third_statue_wave(percent, hold):
    plan = opening()
    plan.decide(near(), 19)
    plan.decide(near(bars=8), 41)
    boss = near(cue=None, bars=6, bar_percent=percent)
    for step in range(6):
        cmd = plan.decide(boss, 57+step*.2)
    assert ('大招' not in cmd.keys) == hold
    if hold:
        plan.progress_at = 69
        assert '大招' not in plan.decide(boss, 70).keys
        assert '大招' in plan.decide(boss, 72.5).keys
    plan.decide(near(bars=4), 75)
    assert plan.decide(near(bars=4), 77).keys == ('大招',)


@pytest.mark.parametrize('value,gaara,columns,height,banner,detect', [
    (255, True, 9, 112, False, False), (172, True, 9, 112, False, False),
    (255, True, 9, 112, True, True), (255, False, 9, 112, False, True),
    (255, True, 180, 112, False, True), (255, True, 9, 31, False, True),
])
def test_gaara_skill_rays_dont_start_a_statue_wave(monkeypatch, value, gaara, columns, height, banner, detect):
    from naruto_daily.secret_realm import vision

    monkeypatch.setattr(vision, 'locate_boss_bar', lambda gray: (4, (0, 0)))
    if banner:
        monkeypatch.setattr(vision, 'battle_cue', lambda gray, realm: 'statues')
    gray = np.zeros((540, 960), np.uint8)
    if gaara:
        gray[13:26, 64:137] = _templates()['gaara']
    hsv = np.zeros((540, 960, 3), np.uint8)
    for x in (286, 393):
        cv2.circle(hsv, (x, 223), 11, (96, 128, value), -1)
    hsv[62:62+height, 295:295+columns] = (114, 179, 230)
    scene = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), gray, '落岩秘境')
    assert (scene.cue == 'statues') == detect
    if not detect:
        assert scene.enemy is None


@pytest.mark.parametrize('bars,gaara,lights,detect', [
    (4, True, 2, True), (3, True, 2, True), (6, True, 2, False),
    (4, False, 2, False), (4, True, 1, False), (4, True, 4, False),
])
def test_rock_rechecks_dim_hands_only_in_late_sandstorm(monkeypatch, bars, gaara, lights, detect):
    from naruto_daily.secret_realm import vision

    monkeypatch.setattr(vision, 'locate_boss_bar', lambda gray: (bars, (0, 0)))
    gray = np.zeros((540, 960), np.uint8)
    if gaara:
        gray[13:26, 64:137] = _templates()['gaara']
    hsv = np.zeros((540, 960, 3), np.uint8)
    for center in [(286, 216), (393, 231), (345, 220), (440, 225)][:lights]:
        cv2.circle(hsv, center, 11, (96, 128, 172), -1)
    scene = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), gray, '落岩秘境')
    assert (scene.cue == 'statues') == detect
    if detect:
        assert scene.enemy == (339, 444)
