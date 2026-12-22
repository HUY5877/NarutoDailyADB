"""落岩秘境按血量、站位、石像和奥义点留招。"""
from dataclasses import replace

import pytest

from naruto_daily.secret_realm.strategy import Strategy
from naruto_daily.secret_realm.vision import Scene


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
    (21.22, 1, True, (292, 446), True),
    (21.22, 0, True, (292, 446), True),
    (21.22, 2, False, (292, 446), False),
    (21.22, 2, True, (293, 495), False),
    (21.22, 2, True, (602, 449), False),
    (21.22, 2, True, (173, 449), False),
    (21.22, 2, True, None, False),
])
def test_first_cast_needs_close_feet_and_a_live_target_regardless_of_identity(time, reads, ready, enemy, cast):
    plan = opening(reads)
    plan.decide(near(), 19.2)
    assert (plan.decide(near(enemy=enemy, ultimate_ready=ready), time).keys == ('大招',)) == cast


@pytest.mark.parametrize('then,move,arrow,cast', [
    (21.03, False, None, True), (20.4, False, None, False),
    (21.03, True, None, False), (21.03, False, 1, False),
])
def test_rock_reuses_a_just_observed_position_only_when_still(then, move, arrow, cast):
    plan = opening()
    plan.decide(near(), 19.2)
    plan.decide(near(), then)
    if move:
        plan.last_move = then+.1
    hidden = near(player=None, arrow=arrow)
    assert (plan.decide(hidden, 21.64).keys == ('大招',)) == cast


@pytest.mark.parametrize('direction', [-1, 1])
def test_rock_waits_after_knockdown_if_already_in_cast_range(direction):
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
    # 看到脚环落地，才允许朝前用奥义。
    assert plan.decide(near(player=(x, 438), enemy=target), 21.61).keys == ('大招',)


@pytest.mark.parametrize('reason', ['cooldown', 'far', 'row', 'old', 'turn', 'escaped', 'arrow'])
def test_rock_hidden_approach_still_required_without_confirmed_range(reason):
    plan = opening()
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
    assert plan.decide(hidden, 20.2).move == (-1, 0, 175 if reason == 'turn' else 920)


@pytest.mark.parametrize('hp,ready,save', [(80, True, True), (79, True, False), (81, False, False)])
def test_rock_saves_one_point_at_first_knockback_only_if_healthy_and_ready(hp, ready, save):
    plan = opening()
    hit = near(hp=hp, ultimate_ready=ready)
    assert (plan.decide(hit, 18.8).keys != ('替身',)) == save


@pytest.mark.parametrize('count,bars', [(1, 9), (2, 5)])
def test_fast_break_without_visible_statues_still_reserves_ultimate_once(count, bars):
    plan = opening()
    start = 19.2
    for i in range(count):
        start = 19.2 + i*29
        plan.decide(near(), start)
        plan.decide(near(), start+.4)
    assert plan.summons == count and not plan.stone_waves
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
def test_late_summon_banner_still_allows_us_to_face_the_statue_before_casting(side):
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
    # 镜头已经转向，重新认到首领和自己的脚环才用奥义。
    facing = near(player=(480-55*side, 430), enemy=(480+70*side, 444), bars=11)
    assert plan.decide(facing, 21.61).keys == ('大招',)


@pytest.mark.parametrize('reads,ready,dx,move', [
    (0, True, 200, (-1, 0, 175)), (1, True, 200, (-1, 0, 175)),
    (1, True, 236, (-1, 0, 546)), (2, False, 200, None), (2, True, 72, None),
])
def test_early_turn_requires_full_points_and_room_to_move(reads, ready, dx, move):
    plan = opening(reads=reads)
    plan.facing = -1
    plan.decide(near(player=None, enemy=None), 19.55)
    landed = near(player=(270, 430), enemy=(270-dx, 444), ultimate_ready=ready)
    assert plan.decide(landed, 20.84).move == move


@pytest.mark.parametrize('side', [-1, 1])
def test_first_ultimate_retries_a_turn_interrupted_in_the_air_before_casting(side):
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
def test_first_ultimate_does_not_repeat_a_turn_without_confirming_the_landing(change):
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
def test_after_long_first_wave_can_start_saving_at_ten_bars(last_seen, now, hold):
    plan = after_first_statues(last_seen)
    boss = near(cue=None)
    plan.decide(boss, now-.2)
    cmd = plan.decide(boss, now)
    assert ('大招' not in cmd.keys) == hold
    assert '普攻' in cmd.keys and not plan.reserve_until
    assert '大招' in plan.decide(boss, now+5).keys


@pytest.mark.parametrize('percent,hold', [(62, True), (75, True), (76, False), (None, False)])
def test_long_first_wave_keeps_reserve_until_the_second_summon_if_close(percent, hold):
    plan = after_first_statues()
    for t in (46, 46.2, 51.4, 51.6):
        plan.decide(near(bars=10 if t < 50 else 9, cue=None), t)
    assert plan.reserve_until == 62.6  # 提前留招不占用九管时的等候时间。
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
    assert plan.reserve_until == 41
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
def test_rock_recharges_after_the_usual_second_summon_wait(bars, percent, hold):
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
def test_rock_avoids_queueing_an_ultimate_while_refilling_at_bar_eight(bars, elapsed, last_hit, hold):
    plan = approaching_second_summon(ready=False)
    boss = near(cue=None, bars=bars, bar_percent=90, ultimate_ready=False)
    for t in (38.2, 38.4, 38.6, 38.8):
        plan.decide(boss, t)
    plan.progress_at = 41 + elapsed - last_hit
    cmd = plan.decide(boss, 41 + elapsed)
    assert ('大招' not in cmd.keys) == hold
    assert set(cmd.keys) >= {'一技能', '二技能', '普攻'}


@pytest.mark.parametrize('bars,percent,elapsed,last_hit,hold', [
    (9, 25, 5.8, .2, True), (9, 26, 5.8, .2, False), (9, None, 5.8, .2, False),
    (8, None, 2.5, .2, True), (8, 89, 6.9, 1.9, True), (8, 89, 7, .2, False),
    (8, 87, 3, 2, False), (7, 89, 2.6, .2, False),
])
def test_rock_three_points_before_second_summon(bars, percent, elapsed, last_hit, hold):
    plan = approaching_second_summon(ready=False)
    boss = near(cue=None, bars=bars, bar_percent=percent, ultimate_ready=False, ultimate_points=3)
    for t in (38.2, 38.4, 38.6, 38.8):
        plan.decide(boss, t)
    plan.progress_at = 41 + elapsed - last_hit
    cmd = plan.decide(boss, 41 + elapsed)
    assert ('大招' not in cmd.keys) == hold
    assert set(cmd.keys) >= {'一技能', '二技能', '普攻'}


@pytest.mark.parametrize('points,gap,hold', [(None, .18, True), (None, .5, False), (2, .18, False)])
def test_rock_distinguishes_a_flash_at_bar_change_from_spending_a_point(points, gap, hold):
    plan = approaching_second_summon(ready=False)
    boss = near(cue=None, bars=9, bar_percent=12, ultimate_ready=False, ultimate_points=3)
    for t in (43.8, 44, 44.2):
        plan.decide(replace(boss, bar_percent=42), t)
    for t in (44.4, 44.6, 44.8):
        plan.decide(boss, t)
    changing = replace(boss, bars=8, bar_percent=None)
    assert '大招' not in plan.decide(changing, 45).keys
    cmd = plan.decide(replace(changing, ultimate_points=points), 45 + gap)
    assert ('大招' not in cmd.keys) == hold
    if hold:
        full = replace(changing, ultimate_points=4, ultimate_ready=True)
        assert '大招' not in plan.decide(full, 45.4).keys
        plan.decide(near(bars=8), 50)
        assert plan.decide(near(bars=8), 52.2).keys == ('大招',)


def test_rock_keeps_attacking_while_the_last_point_lights_up():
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


def test_rock_waits_only_for_the_next_health_read_when_stalled():
    plan = approaching_second_summon(ready=False)
    boss = near(cue=None, bars=9, bar_percent=20, ultimate_ready=False)
    for t in (38, 38.2, 38.4, 38.6):
        plan.decide(boss, t)
    full = replace(boss, ultimate_ready=True)
    assert '大招' not in plan.decide(full, 48).keys
    assert '大招' in plan.decide(full, 48.8).keys


def test_rock_full_points_do_not_extend_the_wait_again():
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
def test_rock_uses_saved_ultimate_on_summon_or_if_damage_stops(summon):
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
def test_rock_saves_a_fast_fourth_point_before_the_third_statue_wave(percent, hold):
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


@pytest.mark.parametrize('side', [-1, 1])
def test_first_knockdown_turns_in_place_when_already_near_the_summoner(side):
    plan = opening(reads=0)
    plan.facing = -side
    x = 480 + 212*side
    boss = (x+133*side, 444)
    plan.decide(near(player=(x, 424), enemy=(x+43*side, 445), cue=None), 16.78)
    plan.decide(near(player=None, enemy=None), 18.88)
    unseen = near(player=None, enemy=boss)
    assert plan.decide(unseen, 20.33).move == (side, 0, 175)
    assert not plan.decide(unseen, 20.89).keys
    # 等待脚环，不能对着转身前的落点直接放招。
    landed = near(player=(480-140*side, 431), enemy=(480-35*side, 444))
    assert plan.decide(landed, 21.6).keys == ('大招',)


@pytest.mark.parametrize('change', ['row', 'far', 'old', 'escape', 'arrow', 'empty', 'late'])
def test_knockdown_turn_requires_a_recent_uninterrupted_close_position(change):
    plan = opening(reads=0)
    plan.facing = 1
    x = 362 if change == 'far' else 268
    y = 370 if change == 'row' else 424
    plan.decide(near(player=(x, y), enemy=(x+90, y), cue=None), 16 if change == 'old' else 16.78)
    if change == 'escape':
        plan.last_escape = 17.5
    plan.decide(near(player=None, enemy=None), 18.88)
    unseen = near(player=None, enemy=(135, 444), ultimate_ready=change != 'empty',
                  arrow=-1 if change == 'arrow' else None)
    assert plan.decide(unseen, 21.2 if change == 'late' else 20.33).move == (-1, 0, 920)


@pytest.mark.parametrize('side', [-1, 1])
@pytest.mark.parametrize('facing', [-1, 1])
def test_wait_for_feet_before_chasing_stationary_summoner_after_knockdown(side, facing):
    plan = opening(reads=0)
    x = 480+side*214
    plan.facing = facing
    plan.decide(near(player=(x, 430), enemy=(x+side*35, 446), cue=None), 16.22)
    plan.decide(near(player=None, enemy=None), 19.27)
    hidden = near(player=None, enemy=(x+side*128, 444))
    plan.decide(hidden, 20.28)
    wait = plan.decide(hidden, 20.5)
    assert not wait.move and not wait.keys
    landed = replace(hidden, player=(x+side*5, 432))
    assert plan.decide(landed, 20.87).move == (side, 0, 175)
    front = near(player=(480-side*146, 432), enemy=(480-side*42, 444))
    assert plan.decide(front, 21.6).keys == ('大招',)


@pytest.mark.parametrize('change', ['later', 'moved', 'height', 'stale', 'escape', 'arrow', 'row',
                                    'far', 'other_side', 'unready', 'next'])
def test_wait_after_knockdown_requires_a_stable_nearby_first_summon(change):
    plan = opening(reads=0)
    plan.facing = 1
    plan.decide(near(player=(266, 365 if change == 'row' else 430), cue=None), 16.22)
    plan.decide(near(player=None, enemy=None), 19.27)
    if change == 'escape':
        plan.last_escape = 18.7
    if change == 'next':
        plan.summons = 2
    x = {'far': 25, 'other_side': 814}.get(change, 138)
    hidden = near(player=None, enemy=(x, 444), arrow=-1 if change == 'arrow' else None,
                  ultimate_ready=change != 'unready')
    earlier = {'moved': (100, 444), 'height': (138, 414)}.get(change, hidden.enemy)
    plan.decide(replace(hidden, enemy=earlier), 19.92 if change == 'stale' else 20.28)
    if change == 'later':
        assert not plan.decide(hidden, 20.45).move
        assert not plan.decide(hidden, 20.8).move
    action = plan.decide(hidden, 21 if change == 'later' else 20.5)
    assert action.move == (1 if change == 'other_side' else -1, 0, 920)


def test_opening_does_not_queue_ultimate_during_the_first_bar_flash():
    plan = Strategy('落岩秘境')
    plan.opening = 2
    early = Scene(hp=100, ultimate_points=2)
    for t, bars in [(4.97, 13), (5.14, None), (5.34, 12)]:
        reading = replace(early, bars=bars, ultimate_points=3 if bars == 12 else None)
        assert plan.decide(reading, t).keys == ('一技能', '二技能', '普攻')
        assert plan.bars is None
    charged = replace(early, bars=12, ultimate_ready=True, ultimate_points=4)
    assert '大招' not in plan.decide(charged, 5.54).keys
    assert plan.bars == 12
    plan.decide(near(bars=10), 19.5)
    assert plan.decide(near(bars=10), 21.45).keys == ('大招',)


@pytest.mark.parametrize('first, second, elapsed', [
    (13, 11, .21), (13, 7, .18), (13, None, .61), (12, None, .2), (None, 12, .2)
])
def test_no_extra_hold_when_opening_bars_drop_fast_are_old_or_never_show_full(first, second, elapsed):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    plan.decide(Scene(hp=100, bars=first), 5.05)
    action = plan.decide(Scene(hp=100, bars=second, ultimate_ready=True), 5.05+elapsed)
    assert '大招' in action.keys
