"""毒风的封印、结界、施术者和奥义。"""
import cv2
import numpy as np
import pytest

from naruto_daily.secret_realm.hud import caster_drop
from naruto_daily.secret_realm.strategy import Strategy
from naruto_daily.secret_realm.vision import Scene, observe
from secret_frames import PATCHES, blank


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


@pytest.mark.parametrize('outside', [-1, 1])
def test_poison_wall_preserves_negative_tint_on_both_sides(outside):
    # 地面两边的蓝色都比绿色暗，色差必须带符号才能分辨墙内外。
    screen = np.full((540, 960, 3), (110, 169, 130), np.uint8)
    screen[:, 480:] = (114, 150, 129)
    screen[47:232, 480:485] = (98, 65, 93)
    if outside == 1:
        screen = cv2.flip(screen, 1)
    scene = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')
    assert scene.wall == (480 if outside == -1 else 475)
    assert scene.outside == outside


@pytest.mark.parametrize('bgr', [(98, 66, 93), (97, 40, 140), (120, 45, 92), (145, 196, 115)])
def test_poison_wall_rejects_dim_and_green_lines(bgr):
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[47:482, 480:485] = bgr
    scene = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')
    assert scene.wall is None and scene.outside is None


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


@pytest.mark.parametrize('points', [0, 1, 2, 3, 4])
@pytest.mark.parametrize('realm', ['毒风秘境', '落岩秘境'])
def test_reads_full_and_partial_gauge_without_a_name(points, realm):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[38:48, 52:92] = (107, 133, 90)
    hsv[38:48, 52:52+10*points] = (24, 180, 226) if points == 4 else (96, 145, 214)
    pic = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    seen = observe(pic, blank(), realm)
    assert seen.ultimate_points == points and seen.ultimate_ready is (points == 4)
    assert observe(pic, blank(), '水牢秘境').ultimate_points is None


@pytest.mark.parametrize('blocked', [False, True])
def test_poison_ignores_an_incomplete_gauge_or_a_gap_between_bright_points(blocked):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[38:48, 52:92] = (107, 133, 90)
    if blocked:
        hsv[38:48, 82:92] = 0
    else:
        hsv[38:48, 72:82] = (96, 145, 214)
    pic = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    assert observe(pic, blank(), '毒风秘境').ultimate_points is None


@pytest.mark.parametrize('side', [-1, 1])
@pytest.mark.parametrize('lane,y', [(-1, 236), (-1, 266), (1, 430)])
def test_poison_does_not_blindly_push_past_the_same_lane(side, lane, y):
    plan = Strategy('毒风秘境')
    x = 480-side*120
    wall = dict(wall=480, outside=side, bars=13)
    if lane == 1:
        wall['drop'] = -1
    target = 292 if lane == -1 else 393
    assert plan.decide(Scene(**wall, player=(x, target)), 8).move[0] == side
    far = Scene(**wall, player=(x, y))
    assert plan.decide(far, 11).keys
    # 旋风和技能特效都可能短暂盖住脚环。看不清时先原地打，重新看清后按新位置调整。
    assert plan.decide(Scene(**wall), 11.15).keys
    assert plan.decide(far, 11.32).keys
    assert plan.decide(far, 11.48).move[:2] == (0, -lane)


@pytest.mark.parametrize('reason', ['late', 'changed', 'short', 'turned', 'escaped'])
def test_poison_keeps_a_real_lane_change_or_correct_direction(reason):
    plan = Strategy('毒风秘境')
    wall = dict(wall=575, outside=-1, bars=13)
    plan.decide(Scene(**wall, player=(694, 292)), 7)
    y = 335 if reason == 'short' else 266
    plan.decide(Scene(**wall, player=(694, y)), 11)
    if reason == 'changed':
        wall['drop'] = -1
    if reason == 'turned':
        plan.last_move = 11.05
    if reason == 'escaped':
        plan.last_escape = 11.05
    cmd = plan.decide(Scene(**wall), 11.5 if reason == 'late' else 11.15)
    assert cmd.move == (0, 1 if reason == 'changed' else -1, 470)


def _try_wall(plan, side=-1):
    wall = dict(wall=480, outside=side, bars=13, player=(480-side*126, 292), ultimate_points=2)
    plan.facing = -side
    assert plan.decide(Scene(**wall), 6.7).move[0] == side
    assert plan.decide(Scene(**wall), 8.2).keys
    assert plan.wall_trial == (8.2, 2)
    return wall


@pytest.mark.parametrize('side', [-1, 1])
@pytest.mark.parametrize('flags', [{}, {'gaara': True}, {'pain_tendo': True}])
def test_poison_tries_the_wall_first_and_changes_target_only_when_it_cannot_reach(side, flags):
    plan = Strategy('毒风秘境')
    wall = dict(_try_wall(plan, side), **flags)
    assert plan.decide(Scene(**wall), 13.6).keys
    assert plan.decide(Scene(**wall), 13.8).move == (-side, 0, 1390)
    assert plan.charge_rounds == 1 and plan.charge_at == 13.8


@pytest.mark.parametrize('points', [3, 4])
def test_poison_keeps_attacking_after_a_confirmed_gain_until_a_drop_or_timeout(points):
    plan = Strategy('毒风秘境')
    wall = _try_wall(plan)
    earned = Scene(**dict(wall, ultimate_points=points, ultimate_ready=points == 4))
    plan.decide(earned, 12.4)
    plan.decide(earned, 13.1)
    assert plan.decide(Scene(**dict(wall, ultimate_points=0)), 16).keys
    assert plan.charge_rounds == 0
    assert plan.decide(Scene(**wall), 32.3).move == (1, 0, 1390)


def test_poison_waits_out_a_flash_then_checks_the_wall_and_side_again():
    plan = Strategy('毒风秘境')
    wall = _try_wall(plan)
    plan.decide(Scene(**dict(wall, ultimate_points=3)), 12.2)
    for t, change in [(14, dict(ultimate_points=None)), (14.3, dict(outside=1)), (14.6, dict(bars=9))]:
        plan.decide(Scene(**dict(wall, **change)), t)
        assert plan.charge_at is None
    assert plan.decide(Scene(**wall), 15).move == (1, 0, 1390)


def test_poison_does_not_leave_the_wall_when_a_caster_has_already_dropped_a_scroll():
    plan = Strategy('毒风秘境')
    wall = _try_wall(plan)
    assert plan.decide(Scene(**wall, drop=-1), 14).move[1] == 1
    plan.decide(Scene(**wall), 33)
    assert not plan.charge_rounds


@pytest.mark.parametrize('casting', [False, True])
def test_poison_ultimate_waits_at_the_wall_without_repeating_an_active_cast(casting):
    # 第 263 局第 43 帧已经出现奥义动画。等待动画的时间与正常放出一致，不提前换排。
    plan = Strategy('毒风秘境')
    plan.wall_trial = (0., 2)
    wall = dict(wall=574, outside=-1, bars=13, ultimate_points=2)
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
def test_poison_charges_on_boss_then_aims_at_wall_and_returns_on_venom(side):
    plan = Strategy('毒风秘境')
    plan.wall_trial = (0., 2)
    wall = dict(wall=480, outside=side, bars=13, ultimate_points=2)
    assert plan.decide(Scene(**wall), 6.4).move == (-side, 0, 1390)
    assert plan.decide(Scene(bars=13, boss_bar=True), 8).keys == ('二技能', '一技能', '普攻')
    assert plan.decide(Scene(bars=12, ultimate_ready=True), 10.8).move == (side, 0, 1790)
    ready = dict(wall, ultimate_ready=True, ultimate_points=4)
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
def test_poison_saves_the_next_ultimate_when_the_wall_is_hidden_and_boss_heals(side):
    plan = Strategy('毒风秘境')
    plan.wall_side = side
    plan.unsealed = True
    plan.charge_rounds, plan.cast_at = 1, 15.5
    plan.decide(Scene(bars=12), 26)
    plan.decide(Scene(bars=12), 26.2)
    plan.decide(Scene(bars=13), 28.1)
    assert plan.charge_at is None
    cmd = plan.decide(Scene(bars=13), 28.3)
    assert cmd.keys == ('二技能', '一技能', '普攻')
    assert plan.charge_at == 28.3 and plan.charge_rounds == 2
    assert plan.decide(Scene(bars=12, ultimate_ready=True), 55.8).move == (side, 0, 1790)
    assert plan.decide(Scene(wall=480, outside=side, ultimate_ready=True), 58).move[0] == side
    assert plan.decide(Scene(wall=480, outside=side, ultimate_ready=True), 59).keys == ('大招',)


@pytest.mark.parametrize('age,rounds,cast,heal,bars,attacks', [
    (3, 2, 15, 19, 12, True), (3.1, 2, 15, 19, 11, False),
    (27.9, 2, 15, 19, 13, False), (28, 2, 15, 19, 12, True),
    (8, 1, 15, 19, 13, True), (8, 2, -100, 19, 13, True),
    (8, 2, 15, 10, 13, True), (8, 2, 15, 19, 10, True),
])
def test_poison_avoids_crossing_a_healing_boss_only_during_recharge(age, rounds, cast, heal, bars, attacks):
    plan = Strategy('毒风秘境')
    plan.unsealed, plan.wall_side = True, -1
    plan.charge_rounds, plan.charge_at = rounds, 22
    plan.cast_at, plan.healing_at, plan.bars = cast, heal, bars
    cmd = plan.decide(Scene(bars=bars, enemy=(530, 360), player=(480, 360)), 22+age)
    assert cmd.keys == (('二技能', '一技能', '普攻') if attacks else ('二技能', '一技能'))


def test_poison_can_reposition_and_cast_during_recharge():
    plan = Strategy('毒风秘境')
    plan.unsealed, plan.wall_side = True, -1
    plan.charge_rounds, plan.charge_at = 2, 22
    plan.cast_at, plan.healing_at, plan.bars = 15, 19, 12
    assert plan.decide(Scene(bars=12, player=(290, 360), enemy=(690, 360)), 29).move == (1, 0, 915)
    assert plan.decide(Scene(bars=12, ultimate_ready=True), 38).move == (-1, 0, 1790)


@pytest.mark.parametrize('time, bars, rounds, cue', [
    (20, 13, 1, None), (28, 10, 1, None), (28, 13, 3, None),
    (111, 13, 1, None), (28, 13, 1, 'venom'),
])
def test_poison_does_not_restart_on_early_healing_low_bars_or_after_the_wall_phase(time, bars, rounds, cue):
    plan = Strategy('毒风秘境')
    plan.wall_side = -1
    plan.unsealed = True
    plan.charge_rounds, plan.cast_at = rounds, 15.5
    plan.decide(Scene(bars=bars-1), time-1)
    plan.decide(Scene(bars=bars-1), time-.8)
    plan.decide(Scene(bars=bars), time-.2)
    plan.decide(Scene(bars=bars, cue=cue), time)
    assert plan.healing_at == time
    assert plan.charge_rounds == rounds and plan.charge_at is None


@pytest.mark.parametrize('side', [-1, 1])
def test_poison_pushed_back_to_wall_looks_inside_only_while_charging(side):
    plan = Strategy('毒风秘境')
    x = 480-side*215
    plan.wall_trial = (0., 2)
    wall = dict(player=(x, 343), wall=x+side*120, outside=side, bars=13, ultimate_points=2)
    assert plan.decide(Scene(**wall), 6.5).move == (-side, 0, 1390)
    assert not plan.decide(Scene(**wall), 9).move
    assert plan.decide(Scene(**wall), 12).move == (-side, 0, 1390)
    assert not plan.decide(Scene(**wall), 14).move
    # 已找回首领时不能因为身后有墙就继续往前走。
    assert not plan.decide(Scene(**wall, enemy=(x-side*100, 343)), 18).move
    assert plan.decide(Scene(**wall, ultimate_ready=True), 23).move == (side, 0, 1790)


@pytest.mark.parametrize('second', [8, 9])
def test_poison_keeps_attacking_when_damage_outpaces_healing(second):
    plan = Strategy('毒风秘境')
    plan.wall_trial = (0., 2)
    plan.decide(Scene(wall=470, outside=-1, bars=13, ultimate_points=2), 7)
    assert not plan.decide(Scene(bars=9, ultimate_ready=True), 11).move
    assert '大招' in plan.decide(Scene(bars=second, ultimate_ready=True), 11.3).keys
    assert plan.charge_at is None and plan.pursue_until > 30


def test_poison_uses_the_next_attempt_in_place_when_just_back_at_the_boss():
    plan = Strategy('毒风秘境')
    plan.unsealed, plan.wall_side = True, -1
    plan.charge_rounds, plan.charge_at = 2, 21.9
    plan.decide(Scene(bars=13, boss_bar=True, enemy=(678, 372)), 67.7)
    cmd = plan.decide(Scene(bars=13, boss_bar=True, player=(326, 336)), 71)
    assert cmd.keys == ('二技能', '一技能', '普攻')
    assert plan.charge_rounds == 3 and plan.charge_at == 71
    assert plan.decide(Scene(bars=13, ultimate_ready=True), 77).move == (-1, 0, 1790)


@pytest.mark.parametrize('rounds, at, last_seen', [(3, 71, 70), (2, 111, 110), (2, 71, 65)])
def test_poison_charge_timeout_still_limits_attempts_and_searches_for_a_lost_target(rounds, at, last_seen):
    plan = Strategy('毒风秘境')
    plan.unsealed, plan.wall_side = True, -1
    plan.charge_rounds, plan.charge_at = rounds, at-49
    plan.last_enemy = last_seen
    assert plan.decide(Scene(bars=13, boss_bar=True), at).move == (-1, 0, 1790)
    assert plan.charge_rounds == rounds and plan.charge_at is None


def test_poison_does_not_chase_an_unknown_wall_or_charge_forever():
    plan = Strategy('毒风秘境')
    normal = Strategy('毒风秘境').decide(Scene(boss_bar=True, bars=13), 7)
    assert plan.decide(Scene(boss_bar=True, bars=13, ultimate_points=2), 7) == normal
    plan.wall_trial = (0., 2)
    wall = Scene(wall=470, outside=-1, bars=13, ultimate_points=2)
    assert plan.decide(wall, 8).move[0] == 1
    assert plan.decide(Scene(bars=13), 57).move[0] == -1
    assert plan.charge_at is None
    plan.decide(wall, 70)
    assert plan.decide(Scene(bars=13), 120).move[0] == -1
    plan.decide(wall, 133)
    assert plan.charge_at is None and plan.charge_rounds == 2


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


@pytest.mark.parametrize('player, enemy, band', [
    ((258, 402), (478, 336), 304),
    ((266, 314), (58, 386), 399),
])
def test_poison_does_not_chase_a_target_into_the_tornado_warning(player, enemy, band):
    plan = Strategy('毒风秘境')
    state = dict(cue='venom', player=player, enemy=enemy)
    assert plan.decide(Scene(**state, danger=band), 114).keys
    assert plan.decide(Scene(**state), 115).move[1] == (1 if enemy[1] > player[1] else -1)


@pytest.mark.parametrize('edge, bars', [(None, None), (4, 2), (919, 6)])
@pytest.mark.parametrize('feet', [None, (770, 365), (181, 324)])
def test_poison_scroll_glow_does_not_hide_feet_by_the_controls(feet, edge, bars):
    from naruto_daily.secret_realm.hud import _templates

    hsv = np.zeros((540, 960, 3), np.uint8)
    # 两名施术者在同一列。下面的卷轴仍然可见，上面只剩一圈淡蓝色光效。
    cv2.ellipse(hsv, (196, 284), (44, 15), 0, 0, 360, (100, 94, 211), 6)
    if feet:
        cv2.ellipse(hsv, feet, (48, 14), 0, 0, 180, (93, 215, 234), 7)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    icon = _templates()['caster_drop']
    h, w = icon.shape
    if edge is not None:
        screen[80:456, edge:edge+7] = (214, 70, 190)
        screen[462:535, 120:218] = PATCHES[f'bar{bars}'][:, :, None]
    x, y = 169-w//2, 385-h//2
    screen[y:y+h, x:x+w] = icon[:, :, None]
    seen = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')
    assert (seen.wall, seen.outside, seen.bars) == (edge, None, bars)
    assert seen.pickup == (169, 430)
    if feet:
        assert seen.player == pytest.approx(feet, abs=6)
    else:
        assert seen.player is None


@pytest.mark.parametrize('edge,bars', [(4, 2), (919, 6), (950, 1)])
def test_poison_does_not_cancel_lane_dodge_when_scroll_overlaps_warning(edge, bars):
    from naruto_daily.secret_realm.hud import _templates

    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[365:425, 240:710] = (4, 222, 197)
    cv2.ellipse(hsv, (126, 332), (44, 15), 0, 0, 360, (100, 94, 211), 6)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    screen[80:456, edge:edge+7] = (214, 70, 190)
    screen[462:535, 120:218] = PATCHES[f'bar{bars}'][:, :, None]
    icon = _templates()['caster_drop']
    h, w = icon.shape
    x, y = 173-w//2, 251-h//2
    screen[y:y+h, x:x+w] = icon[:, :, None]
    seen = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')
    assert (seen.wall, seen.outside, seen.bars) == (edge, None, bars)
    assert seen.danger == pytest.approx(394, abs=3)
    assert seen.pickup == (173, 296)
    plan = Strategy('毒风秘境')
    plan.dueling_boss = True
    assert plan.decide(seen, 138).move == (0, -1, 610)


@pytest.mark.parametrize('wall_bars', [None, 6, 13])
@pytest.mark.parametrize('feet, original', [
    (None, (122, 338)), ((700, 400), (122, 338)), ((260, 472), (260, 472)),
])
def test_poison_does_not_follow_glow_when_only_the_scroll_center_is_visible(feet, original, wall_bars):
    from naruto_daily.secret_realm.hud import _templates

    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (122, 338), (44, 15), 0, 0, 360, (100, 94, 211), 6)
    hsv[494:506, 185:537] = (10, 233, 212)
    if feet:
        cv2.ellipse(hsv, feet, (48, 14), 0, 0, 180, (93, 215, 234), 7)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    if wall_bars:
        screen[80:456, 914:921] = (214, 70, 190)
        screen[462:535, 120:218] = PATCHES[f'bar{wall_bars}'][:, :, None]
    # 单凭淡蓝色不能排除脚环，确认卷心后才改找另一处。
    before = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')
    if wall_bars:
        assert (before.wall, before.outside, before.bars) == (914, None, wall_bars)
    assert before.player == pytest.approx(original, abs=4)
    screen[307:330, 149:172] = _templates()['caster_drop'][5:28, 6:29, None]
    seen = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')
    assert seen.pickup is None and seen.drop is None
    if wall_bars == 13:
        # 第一阶段有真脚环贴着卷心，不能因为墙只露了一条边就排除人物。
        assert seen.player == before.player
    elif feet:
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


@pytest.mark.parametrize('x,cyan,found', [(2, True, True), (2, False, False), (25, True, False)])
def test_poison_matches_a_clipped_scroll_only_at_the_edge(x, cyan, found):
    from naruto_daily.secret_realm.hud import _templates, poison_scroll_glow

    gray = blank()
    gray[232:255, x:x+17] = _templates()['caster_drop'][5:28, 12:29]
    hsv = np.zeros((540, 960, 3), np.uint8)
    if cyan:
        hsv[232:255, x:x+17] = (92, 123, 211)
    assert poison_scroll_glow(gray, hsv, (58, 284)) is found


@pytest.mark.parametrize('side', [-1, 1])
@pytest.mark.parametrize('effect', ['edge', 'stack', 'feet', 'warning', 'early', 'lower', 'no_icon'])
def test_poison_checks_the_other_half_of_the_ring_beside_a_scroll(side, effect):
    from naruto_daily.secret_realm.hud import _templates

    # 末段卷轴的青光只有半圈，原判定会按这个位置向右下或左下走 336 毫秒。
    x, y = 348, {'stack': 262, 'lower': 360}.get(effect, 320)
    hsv = np.zeros((540, 960, 3), np.uint8)
    start, stop = (0, 88) if side > 0 else (90, 180)
    if effect == 'feet':
        start, stop = 0, 180
    cv2.ellipse(hsv, (x, y), (44, 15), 0, start, stop, (100, 94, 211), 7)
    hsv[494:506, 185:537] = (10, 233, 212)
    if effect == 'warning':
        hsv[268:327, 425:912] = (4, 222, 197)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    bars = 13 if effect == 'early' else 2
    screen[462:535, 120:218] = PATCHES[f'bar{bars}'][:, :, None]
    if effect != 'no_icon':
        icon = _templates()['caster_drop']
        cx, cy = x+side*68, y+3
        if effect == 'stack':
            icon = icon[5:28, 6:29]
            cx, cy = x+side*36, y+56
        h, w = icon.shape
        left, top = cx-w//2, cy-h//2
        screen[top:top+h, left:left+w] = icon[:, :, None]

    seen = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')
    assert seen.bars == bars
    plan = Strategy('毒风秘境')
    plan.dueling_boss = True
    plan.bars, plan.last_move, plan.opening = bars, 203, 1
    action = plan.decide(seen, 206)
    if effect in ('edge', 'stack'):
        assert seen.player is None
        assert action.move is None and action.keys
    else:
        assert seen.player == pytest.approx((x, y), abs=3)
        if effect == 'warning':
            assert action.move == (0, 1, 610)
        elif effect == 'feet':
            assert action.move == (side, 1, 336)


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
    ('', 1, True), ('empty', 1, False), ('flash', 1, False), ('wrap', 1, False),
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
    if bars == 1:
        if missing != 'empty':
            hsv[494:506, 476:550] = (21, 235, 255)
        if missing == 'flash':
            hsv[494:506, 351:425] = (0, 0, 255)
    else:
        hsv[494:506, 218:537] = (10, 233, 212)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    screen[462:535, 120:218] = PATCHES['bar'+str(bars)][:, :, None]
    scene = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')
    if bars == 1:
        assert not scene.boss_bar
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


@pytest.mark.parametrize('row,foot,age', [
    (369, 412, .515), (370, 412, .547), (371, 436, .141), (370, 408, .2), (385, 434, .15),
])
def test_poison_steps_down_from_a_confirmed_lower_edge(row, foot, age):
    plan = Strategy('毒风秘境')
    plan.dueling_boss, plan.opening, plan.progress_at = True, 1, 192
    plan.decide(Scene(player=(698, foot)), 193-age)
    warning = Scene(player=(694, foot), danger=row)
    assert plan.decide(warning, 193).move == (0, 1, 610)
    assert plan.last_dodge == 193
    assert plan.decide(warning, 193.3).move is None


@pytest.mark.parametrize('first,row,age,moved', [
    (None, 370, .2, False), ((646, 288), 370, .15, False), ((510, 412), 370, .2, False),
    ((698, 412), 370, .7, False), ((698, 412), 370, .2, True), ((698, 412), 428, .2, False),
    ((698, 412), 400, .2, False), ((698, 394), 370, .2, False),
])
def test_poison_rejects_a_stale_or_single_lower_ring(first, row, age, moved):
    plan = Strategy('毒风秘境')
    plan.dueling_boss, plan.opening, plan.progress_at = True, 1, 192
    plan.decide(Scene(player=first), 193-age)
    if moved:
        plan.last_move = 192.9
    assert plan.decide(Scene(player=(694, 412), danger=row), 193).move == (0, -1, 610)


def test_poison_rechecks_after_the_warning_moves_or_feet_disappear():
    plan = Strategy('毒风秘境')
    plan.dueling_boss, plan.opening, plan.progress_at = True, 1, 192
    plan.decide(Scene(player=(698, 412)), 192.8)
    assert plan.decide(Scene(player=(694, 412), danger=370), 193).move == (0, 1, 610)
    assert plan.decide(Scene(danger=370), 194.3).move is None
    plan.decide(Scene(player=(694, 412)), 194.5)
    assert plan.decide(Scene(player=(694, 412), danger=428), 194.7).move == (0, -1, 610)


def _poison_skill_frame(effect):
    hsv = np.zeros((540, 960, 3), np.uint8)
    y = 380 if effect == 'lower' else 300
    cv2.ellipse(hsv, (510, y), (46, 15), 0, 0, 360, (104, 144, 223), 6)
    if effect != 'faint':
        hsv[y-9:y+10, 560:585] = (119, 193, 228)
    if effect == 'real':
        cv2.ellipse(hsv, (510, y), (46, 15), 0, 0, 180, (94, 218, 240), 6)
    if effect in ('boss', 'near', 'lower'):
        row = 316 if effect == 'near' else 452
        cv2.ellipse(hsv, (180, row), (46, 15), 0, 0, 360, (4, 220, 235), -1)
        cv2.ellipse(hsv, (180, row), (23, 9), 0, 0, 360, (21, 135, 247), -1)
    elif effect != 'no_target':
        hsv[321:382, 114:445] = (3, 204, 182)
        cv2.fillPoly(hsv, [np.int32([(822, 248), (861, 274), (822, 299), (831, 274)])], (13, 224, 242))
    if effect in ('arc', 'safe'):
        row = 384 if effect == 'arc' else 446
        cv2.ellipse(hsv, (288, row), (46, 15), 0, 0, 180, (94, 228, 232), 5)
    if effect != 'no_bar':
        hsv[494:506, 218:537] = (10, 233, 212)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    if effect != 'unknown':
        screen[462:535, 120:218] = PATCHES['bar12' if effect == 'early' else 'bar6'][:, :, None]
    return observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')


@pytest.mark.parametrize('effect,feet,step', [
    ('warning', None, None), ('boss', None, None),
    ('arc', (288, 384), (0, 1, 610)), ('safe', (288, 446), None),
])
def test_poison_rechecks_high_skill_glow_before_moving_across_rows(effect, feet, step):
    seen = _poison_skill_frame(effect)
    if feet:
        assert seen.player == pytest.approx(feet, abs=6)
    else:
        assert seen.player is None
    if effect == 'boss':
        assert seen.enemy == pytest.approx((180, 452), abs=3)
    else:
        assert seen.danger == pytest.approx(351, abs=2)
        assert seen.arrow is None

    plan = Strategy('毒风秘境')
    plan.dueling_boss, plan.opening, plan.bars = True, 1, seen.bars
    plan.last_move, plan.progress_at, plan.arrow = 203, 201, 1
    assert plan.decide(seen, 206).move == step


@pytest.mark.parametrize('effect', ['early', 'unknown', 'no_bar', 'real', 'faint', 'near', 'lower', 'no_target'])
def test_poison_keeps_a_ring_without_evidence_of_a_high_skill_flash(effect):
    seen = _poison_skill_frame(effect)
    assert seen.player == pytest.approx((510, 380 if effect == 'lower' else 300), abs=4)
    if effect in ('real', 'early', 'unknown', 'no_bar', 'faint'):
        assert seen.arrow == 1


def _poison_arrow_scene(case, y=286):
    x = 60
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (270, 388), (46, 15), 0, 0, 360, (93, 215, 234), 7)
    cv2.ellipse(hsv, (x, y), (44, 16), 0, 0, 360, (3, 215, 237), 8)
    if case == 'boss':
        cv2.ellipse(hsv, (x, y), (28, 11), 0, 0, 360, (22, 170, 250), -1)
    cv2.fillPoly(hsv, [np.int32([(66, 248), (27, 274), (66, 299), (57, 274)])], (13, 224, 242))
    if case in ('both', 'covered'):
        cv2.fillPoly(hsv, [np.int32([(822, 248), (861, 274), (822, 299), (831, 274)])], (13, 224, 242))
    if case == 'covered':
        hsv[270:279, 27:39] = (3, 215, 237)  # 左箭头尖端被红带遮住
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    return observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')


@pytest.mark.parametrize('case, direction', [('arrow', -1), ('both', None), ('covered', None)])
def test_poison_does_not_chase_the_offscreen_pointer_over_a_red_warning(case, direction):
    scene = _poison_arrow_scene(case)
    assert scene.player and scene.enemy is None
    assert scene.arrow == direction


@pytest.mark.parametrize('row', [286, 296, 390])
def test_poison_keeps_a_boss_with_a_separate_yellow_core_beside_the_pointer(row):
    scene = _poison_arrow_scene('boss', row)
    assert scene.arrow == -1
    assert scene.enemy == pytest.approx((60, row), abs=3)


@pytest.mark.parametrize('missing', [
    '', '结界', '短线', '裤脚', '脚环', '闪光', '窄光点', '不同排', '未读到管数', '前期', '目标太近',
])
def test_poison_identifies_a_lower_button_gap_only_during_venom(missing):
    hsv = np.zeros((540, 960, 3), np.uint8)
    if missing != '结界':
        hsv[39:42, 210:530 if missing == '短线' else 750] = (148, 174, 152)
    x = 630 if missing == '目标太近' else 300
    y = 396 if missing == '不同排' else 454
    if missing != '裤脚':
        hsv[y-65:y-11, x-8:x+14] = (121, 74, 57)
    cv2.ellipse(hsv, (x, y), (46, 15), 0, 0, 360, (4, 220, 235), -1)
    cv2.ellipse(hsv, (x, y), (23, 9), 0, 0, 360, (21, 135, 247), -1)
    if missing != '脚环':
        hsv[470:478, 787:798 if missing == '窄光点' else 806] = (94, 144, 195)
    if missing == '闪光':
        hsv[440:473, 793:814] = (94, 144, 195)
    hsv[494:506, 218:537] = (10, 233, 212)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    if missing != '未读到管数':
        screen[462:535, 120:218] = PATCHES['bar12' if missing == '前期' else 'bar6'][:, :, None]
    seen = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '毒风秘境')
    assert (seen.cue == 'poison_edge') is (not missing)
    if not missing:
        assert seen.player is None and seen.enemy == pytest.approx((300, 454), abs=4)


@pytest.mark.parametrize('change', [
    '持续', '单帧', '换目标', '不同排', '间隔太久', '刚移动', '刚替身', '刚打中', '被连击', '有预警', '有卷', '有箭头',
])
def test_poison_needs_two_close_observations_before_a_short_step(change):
    plan = Strategy('毒风秘境')
    plan.dueling_boss = True
    plan.progress_at = 91 if change == '刚打中' else 83
    plan.last_move = 91 if change == '刚移动' else 85
    if change == '刚替身':
        plan.last_escape = 91
    if change == '被连击':
        plan.under_attack_until = 99
    target = Scene(cue='poison_edge', enemy=(250, 452))
    assert plan.decide(target, 94).move != (-1, 0, 520)
    if change == '单帧':
        plan.decide(Scene(enemy=target.enemy), 94.1)
    second = Scene(cue=target.cue, enemy=(335 if change == '换目标' else 255, 401 if change == '不同排' else 455),
                   danger=442 if change == '有预警' else None, scroll=change == '有卷',
                   arrow=-1 if change == '有箭头' else None)
    cmd = plan.decide(second, 94.5 if change == '间隔太久' else 94.23)
    if change == '持续':
        assert cmd.move == (-1, 0, 520)
        assert not plan.decide(target, 94.92).move
        assert plan.last_position is None
    else:
        assert cmd.move != (-1, 0, 520)
        if change == '被连击':
            assert plan.last_dodge == 94
        if change == '有卷':
            assert cmd.keys == ('特殊秘卷',)


def _casting_at_right(missing=None):
    hsv = np.zeros((540, 960, 3), np.uint8)
    if missing != 'left':
        hsv[61:141, 801:835] = (149, 187, 239)
    if missing != 'right':
        hsv[61:141, 873:903] = (144, 196, 242)
    if missing != 'arms':
        hsv[168:176, 825:839] = (52, 124, 212)
    if missing != 'head':
        hsv[159:181, 886:906] = (7, 25, 220)
    if missing == 'flash':
        hsv[142:208, 878:918] = 255
    if missing != 'belt':
        hsv[237:249, 881:900] = (7, 18, 212)
    if missing != 'uniform':
        hsv[253:281, 889:907] = (115, 166, 102)
    return hsv


@pytest.mark.parametrize('missing', ['left', 'right', 'arms', 'head', 'flash', 'belt', 'uniform'])
def test_poison_clone_and_skill_flash_are_not_the_casting_boss(missing):
    from naruto_daily.secret_realm.vision import _poison_caster_at_buttons

    assert _poison_caster_at_buttons(_casting_at_right(missing)) is None


def test_poison_pursues_the_caster_hiding_behind_the_buttons_before_arrows_can_flip():
    from naruto_daily.secret_realm.vision import _poison_caster_at_buttons

    target = _poison_caster_at_buttons(_casting_at_right())
    assert target == pytest.approx((881, 310), abs=2)
    plan = Strategy('毒风秘境')
    plan.dueling_boss = True
    plan.progress_at = 67.37
    plan.opening = 1
    casting = Scene(player=(368, 324), enemy=target, cue='poison_cast', bars=5)
    assert plan.decide(casting, 69.2).move[:2] == (1, 0)
    assert not plan.decide(casting, 69.5).move


@pytest.mark.parametrize('danger,scroll,hit', [(330, False, False), (None, True, False), (None, False, True)])
def test_poison_dodges_and_uses_scroll_before_pursuing_a_cast(danger, scroll, hit):
    plan = Strategy('毒风秘境')
    plan.dueling_boss = True
    plan.opening = 1
    if hit:
        plan.under_attack_until = 70
    casting = Scene(player=(368, 324), enemy=(880, 310), cue='poison_cast', bars=5, danger=danger, scroll=scroll)
    command = plan.decide(casting, 69.2)
    if scroll:
        assert command.keys == ('特殊秘卷',)
    else:
        assert command.move[0] == 0
