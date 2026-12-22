"""相同场面使用相同打法。快慢看首领掉血，不依赖名字或账号战力。"""
from dataclasses import replace

import pytest

from naruto_daily.secret_realm.strategy import Strategy
from naruto_daily.secret_realm.vision import Scene


@pytest.mark.parametrize('realm', ['落岩', '毒风', '水牢', '雷霆', '烈炎', '阴阳', '罡体'])
def test_actions_do_not_depend_on_name_or_when_it_was_obscured(realm):
    spawn = Scene(player=(260, 419), enemy=(935, 444), hp=100, bars=13)
    close = replace(spawn, player=(268, 431), enemy=(292, 446), bars=11)
    wall = replace(close, wall=142, outside=-1, ultimate_points=2)
    landed = replace(close, player=(328, 408), enemy=(538, 404))
    full = replace(close, ultimate_ready=True, ultimate_points=4)
    summon = replace(full, cue='statues')
    stone = Scene(player=(264, 437), statues=((356, 443),), bars=8, hp=70)
    frames = [
        (.3, spawn), (.6, spawn), (.9, spawn), (1.6, spawn),
        (4, close), (5, close), (6.7, wall), (8, wall), (9, wall),
        (11.2, landed), (12.7, landed), (14, wall), (16, close), (18, full),
        (19.2, summon), (21.4, summon), (23, stone), (24, stone), (32, close),
        (45, replace(stone, first_skill_soon=True)), (46, stone), (61, stone),
    ]
    normal = Strategy(realm+'秘境')
    expected = [normal.decide(s, t) for t, s in frames]
    for tag in ('pain_tendo', 'gaara'):
        for stop in (4, 70):
            plan = Strategy(realm+'秘境')
            actual = [plan.decide(replace(s, **{tag: t <= stop}), t) for t, s in frames]
            assert actual == expected


def _rock_opening(first=12, middle=8, hp=100):
    plan = Strategy('落岩秘境')
    plan.opening = 2
    boss = Scene(player=(290, 430), enemy=(417, 444), hp=hp, bars=first)
    for t in (6, 6.3, 8.6):
        plan.decide(boss, t)
    plan.decide(replace(boss, bars=middle), 9.5)
    return plan, replace(boss, bars=5)


def test_rapid_damage_allows_a_short_combo_without_overwriting_stable_bars():
    plan, boss = _rock_opening()
    assert '大招' in plan.decide(boss, 10.19).keys
    assert plan.bars == 12 and plan.progress_at == plan.healing_at == 0
    flash = replace(boss, player=None, enemy=None, bars=None)
    assert '大招' in plan.decide(flash, 10.5).keys
    assert '大招' not in plan.decide(replace(flash, enemy=boss.enemy), 11.7).keys


@pytest.mark.parametrize('first,middle,last,hp,t', [
    (12, 12, 5, 100, 10), (12, 8, 9, 100, 10), (12, 11, 9, 100, 10),
    (12, 8, 5, 100, 10.61), (12, None, 5, 100, 10), (12, 8, 5, 50, 10),
])
def test_one_jump_a_rebound_slow_damage_or_low_hp_cannot_release_ultimate(first, middle, last, hp, t):
    plan, boss = _rock_opening(first, middle, hp)
    assert '大招' not in plan.decide(replace(boss, bars=last), t).keys


@pytest.mark.parametrize('change', [
    dict(arrow=1), dict(danger=295), dict(cue='statues'), dict(hp=45),
    dict(hp=None), dict(enemy=(406, 299)), dict(enemy=(720, 438)), dict(enemy=(160, 427)),
])
def test_fast_damage_does_not_cancel_realignment_mechanics_or_saving_when_hurt(change):
    plan, boss = _rock_opening()
    assert '大招' not in plan.decide(replace(boss, **change), 10).keys


def test_rapid_damage_never_overrides_a_bubble_or_a_substitute():
    plan = Strategy('水牢秘境')
    for t, bars in ((6, 12), (7.3, 12), (7.8, 8)):
        plan.decide(Scene(bars=bars, hp=100), t)
    scene = Scene(bars=5, hp=100, trapped=True, substitute=True)
    assert plan.decide(scene, 8.3).keys == ('替身',)
