"""忍界大战的识别与走位。用合成画面验证，不依赖本机账号、模拟器或对局目录。"""
import numpy as np
import pytest

from naruto_team_raid.shinobi_war.battle import KinkakuBattle, brothers, transformed
from naruto_team_raid.vision import Frame, ORIGINS, markers


def screen(*labels, offset=0):
    picture = np.zeros((810, 1440, 3), np.uint8)
    for name in labels:
        x, y = ORIGINS[name]
        x += offset
        mark = markers()[name]
        h, w = mark.shape
        picture[y:y + h, x:x + w] = mark[..., None] * 255
    return picture


@pytest.mark.parametrize('shift', [0, 17])
def test_last_stage_is_separate_from_the_brothers(shift):
    beast = Frame(screen('kinkaku_beast', offset=shift))
    assert transformed(beast)
    assert brothers(beast) is None
    assert not transformed(Frame(screen('kinkaku', 'ginkaku', offset=shift)))


@pytest.mark.parametrize('shift', [0, 17])
@pytest.mark.parametrize('labels', [('kinkaku', 'ginkaku'), ('kinkaku',), ('ginkaku',)])
@pytest.mark.parametrize('seal', [0, 10, 40, 60, 70, 80, 100])
def test_seals_follow_live_portrait_and_count_half_diamonds(shift, labels, seal):
    image = screen(*labels, offset=shift)
    for index in range(seal // 10):
        x = 564 - (index // 2) * 17 + shift
        y = 48 if index % 2 == 0 else 40
        image[y:y + 7, x - 4:x + 4] = (22, 204, 245)
    assert brothers(Frame(image)) == ('kinkaku' in labels, 'ginkaku' in labels, seal)


def test_obscured_seals_are_unknown():
    image = screen('ginkaku')
    image[37:61, 514:550] = 255
    assert brothers(Frame(image)) == (False, True, None)


def spawn(x=None, *, ready=True):
    image = screen('kinkaku_beast')
    if x:
        image[710:723, x - 32:x + 32] = (255, 210, 20)
    if ready:
        image[548:581, 1132:1167] = (0, 145, 255)
    frame = Frame(image)
    frame.feet = None
    return frame


@pytest.mark.parametrize('x,side', [(280, 1), (541, 0), (1050, -1)])
def test_opening_waits_for_skill_and_uses_spawn_before_effects_cover_it(x, side):
    battle = KinkakuBattle()
    assert battle.step(spawn(x, ready=False), .2, None) == 'wait'
    assert battle.step(spawn(ready=False), 1.3, (480, 0)) == 'wait'
    end_x, end_y, duration = battle.step(spawn(), 1.6, (480, 0))
    assert end_y < 826
    if side:
        assert (end_x - 328) * side > 100
    else:
        assert abs(end_x - 328) < 20
    assert 360 <= duration <= 1050
    assert battle.step(spawn(), 2.5, (480, 0)) is None


def test_unavailable_skill_does_not_leave_player_waiting():
    assert KinkakuBattle().step(spawn(ready=False), 2.4, None) == (318, 557, 614)


def test_unknown_damage_cannot_cause_repeated_moves():
    battle = KinkakuBattle()
    frame = spawn()
    assert battle.step(frame, 1.1, None)
    for elapsed, value in [(3, (480, 0)), (4, (480, 0)), (5, None), (6, (433, 0)), (7, (480, 0))]:
        assert battle.step(frame, elapsed, value) is None
    assert battle.step(frame, 8, (480, 0))[0] < 328
    assert battle.step(frame, 9, (480, 0)) is None
    assert battle.step(frame, 10, (480, 0)) is None
    assert battle.step(frame, 12, (480, 0))[0] > 328


def test_confirmed_hit_does_not_trigger_opening_until_reentry():
    battle = KinkakuBattle()
    frame = spawn(520)
    assert battle.step(frame, .6, (433, 36)) is None
    for moment in [1.3, 2.8, 4.6, 6.4]:
        assert battle.step(frame, moment, (480, 0)) is None
    frame.feet = (1193, 563)
    assert battle.step(frame, 7, (386, 183)) is None
    assert battle.step(frame, 14, (386, 181))[0] < 328
    assert KinkakuBattle().step(frame, 1.3, (480, 0)) == (318, 557, 614)
