"""用合成标记核对五行、偶忍与取盾，避免使用玩家截图。"""
import cv2
import numpy as np
import pytest

from naruto_team_raid.shinobi_war.puppets import (
    PuppetGuard, _covered_scroll, _fire_puppet, _notice, _scroll,
)
from naruto_team_raid.squad_battle import SquadBattle
from naruto_team_raid.vision import Frame, ORIGINS, markers


def stamp(image, key, xy=None):
    x, y = xy or ORIGINS[key]
    m = markers()[key]
    h, w = m.shape
    image[y:y+h, x:x+w] = m[..., None] * 255


def field(*, kind='wind', feet=(1177, 474), ally=False, notice=True):
    image = np.zeros((810, 1440, 3), np.uint8)
    if notice:
        stamp(image, 'war_puppet_hint')
    if kind:
        stamp(image, 'war_puppet_' + kind)
    if feet:
        color = (172, 86, 20) if ally else (254, 217, 22)
        cv2.ellipse(image, feet, (84, 28), 0, 0, 360, color, 10)
    return image


def add_scroll(image, pos=(728, 599), omit=None):
    x, y = pos
    gold = (41, 177, 251)
    if omit != 'tube':
        image[y-36:y+30, x-32:x+33] = gold
    if omit != 'paper':
        paper = cv2.resize(markers()['scroll_paper'], None, fx=1.4, fy=1.4, interpolation=cv2.INTER_NEAREST)
        image[y-24:y+25, x-27:x+28][paper > 0] = 245
    if omit != 'halo':
        cv2.ellipse(image, (x, y+65), (70, 24), 0, 0, 360, gold, -1)
    return image


def edge_scroll(x=1110, y=640, omit=None, **options):
    image = field(**options)
    if omit != 'cap':
        stamp(image, 'war_scroll_edge', (x-39, y-111))
    if omit != 'rim':
        image[y-73:y-64, x-40:x-36] = (179, 145, 43)
    if omit != 'halo':
        cv2.ellipse(image, (x, y), (75, 24), 0, 0, 360, (41, 177, 251), -1)
    return Frame(image)


def add_puppet(image, x, y, *, omit=None, green=False):
    # 红围巾与袖口、头巾、深蓝衣服。颜色布局足以测试，不绘制角色。
    accent = (70, 147, 44) if green else (33, 51, 184)
    if omit != 'coat':
        image[y+9:y+97, x-22:x+40] = (76, 53, 42)
    if omit != 'head':
        image[y-37:y-8, x-48:x-17] = 191
    if omit != 'scarf':
        image[y-10:y+12, x-15:x+12] = accent
    if omit != 'cuff':
        image[y+89:y+113, x+14:x+38] = accent
    return image


@pytest.mark.parametrize('kind', ['fire', 'wind'])
@pytest.mark.parametrize('x', [420, 1140])
def test_scroll_overrides_good_damage_and_is_approached_only_once(kind, x):
    f = Frame(add_scroll(field(kind=kind, feet=(x, 474))))
    assert _notice(f) == kind and _scroll(f) == (728, 664)
    fight = SquadBattle(130, phase=3)
    fight.target = '金银角'
    fight.hit = fight.opened = True
    fight.last_width = 189
    dx, dy, ms = fight.step(f, 21, (386, 189))
    assert (dx - 328) * (728 - x) > 0 and dy > 826 and 360 <= ms <= 1050
    assert fight.puppets.attempted
    for t in (22.5, 24, 26, 27):
        assert fight.step(f, t, (386, 189)) is None


@pytest.mark.parametrize('case', ['tube', 'paper', 'halo', 'hint', 'element', 'missing', 'ally', 'covered',
                                  'fireball', 'unknown', 'ground', 'under_skills'])
def test_no_scroll_move_on_partial_or_inapplicable_evidence(case):
    feet = {'missing': None, 'covered': (732, 666)}.get(case, (1154, 461))
    image = field(kind=None if case == 'element' else 'wind', notice=case != 'hint',
                  feet=feet, ally=case == 'ally')
    pos = {'ground': (670, 674), 'under_skills': (1100, 614)}.get(case, (728, 599))
    if case == 'fireball':
        stamp(image, 'war_fireball')
    if case == 'unknown':
        image[173:210, 667:705] = 255
    f = Frame(add_scroll(image, pos, omit=case))
    assert PuppetGuard().step(f, 18) is None


@pytest.mark.parametrize('delay,expected', [(1.1, True), (1.8, True), (2.4, False)])
def test_uncovered_scroll_can_outlast_hint_only_briefly(delay, expected):
    guard = PuppetGuard()
    assert not guard.step(Frame(field(feet=None)), 0)
    f = Frame(add_scroll(field(notice=False, kind=None)))
    assert bool(guard.step(f, delay)) == expected
    assert not guard.step(f, 3.3)


def test_scroll_after_banner_requires_a_new_location():
    guard = PuppetGuard()
    assert guard.step(Frame(add_scroll(field(feet=None))), 21) is None
    assert guard.step(Frame(field(notice=False)), 22) is None
    assert guard.step(Frame(add_scroll(field(kind=None))), 22.5) is None


@pytest.mark.parametrize('case', ['cap', 'rim', 'halo'])
def test_covered_scroll_needs_visible_tip_cyan_rim_and_landing_zone(case):
    f = edge_scroll(omit=case)
    assert _covered_scroll(f) is None
    guard = PuppetGuard()
    for at in (24, 25, 26):
        assert guard.step(f, at) is None


@pytest.mark.parametrize('case', ['near', 'far', 'high', 'late', 'moved', 'no_player', 'teammate', 'same_frame'])
def test_covered_scroll_requires_two_nearby_sightings_and_own_player(case):
    guard = PuppetGuard()
    first = edge_scroll(feet=None)
    assert _covered_scroll(first) == (1110, 640)
    assert guard.step(first, 20) is None
    feet = {'no_player': None, 'far': (590, 484), 'high': (1187, 639)}.get(case, (1178, 482))
    f = edge_scroll(1065 if case == 'moved' else 1109, 641, feet=feet, ally=case == 'teammate')
    at = 23 if case == 'late' else 20 if case == 'same_frame' else 22
    move = guard.step(f, at)
    if case == 'near':
        assert move and move[0] < 328 and move[1] > 826 and move[2] < 800
        assert not guard.step(f, at+1)
    else:
        assert move is None


@pytest.mark.parametrize('case', ['head', 'coat', 'scarf', 'cuff', 'green', 'multi', 'no_hint',
                                  'wind', 'next_to_target', 'no_player'])
def test_fire_puppet_requires_a_single_matching_enemy_and_own_position(case):
    feet = {'no_player': None, 'next_to_target': (740, 515)}.get(case, (1118, 442))
    image = field(feet=feet, kind='wind' if case == 'wind' else 'fire', notice=case != 'no_hint')
    add_puppet(image, 726, 330, omit=case, green=case == 'green')
    if case == 'multi':
        add_puppet(image, 513, 382)
    assert PuppetGuard().step(Frame(image), 16) is None


@pytest.mark.parametrize('case', ['same', 'late', 'weak_halo', 'changed', 'lost_tip'])
def test_faint_scroll_rim_can_only_confirm_a_recent_full_match(case):
    guard = PuppetGuard()
    assert guard.step(edge_scroll(feet=None), 20) is None
    f = edge_scroll(x=1120 if case == 'changed' else 1110, omit='rim')
    if case == 'weak_halo':
        f.hsv[641:720] = 0
    elif case == 'lost_tip':
        f.mask[515:595, 1050:1120] = 0
    assert _covered_scroll(f) is None
    assert bool(guard.step(f, 23 if case == 'late' else 22)) == (case == 'same')


def test_fire_puppet_may_be_followed_by_one_scroll_then_new_warning():
    guard = PuppetGuard()
    f = Frame(add_puppet(field(kind='fire', feet=(1118, 442)), 726, 330))
    assert _fire_puppet(f) == (752, 517)
    dx, dy, ms = guard.step(f, 12)
    assert dx < 328 and dy > 826 and 450 < ms < 850
    assert guard.chased and not guard.attempted
    assert not guard.step(f, 14)
    scroll = Frame(add_scroll(field(kind='fire')))
    assert guard.step(scroll, 16)
    assert not guard.step(scroll, 17)
    assert guard.step(scroll, 24)


@pytest.mark.parametrize('level,phase', [(110, 2), (130, 2), (140, 1)])
def test_five_elements_do_not_move_other_fights(level, phase):
    f = Frame(add_scroll(field()))
    assert SquadBattle(level, phase=phase).step(f, 18, (386, 189)) is None
