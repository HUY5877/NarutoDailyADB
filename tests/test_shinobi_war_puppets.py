"""用合成标记核对五行、偶忍与取盾，避免使用玩家截图。"""
import cv2
import numpy as np
import pytest

from naruto_team_raid.shinobi_war.puppets import (
    PuppetGuard, _covered_scroll, _fire_puppet, _notice, _scroll, _wind_defeated, _wind_landing,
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


def thunder_scroll(case=None, x=1177):
    image = field(kind=None, notice=case != 'hint', feet=None if case == 'missing' else (x, 474),
                  ally=case == 'ally')
    # 两个位置均用金色横竖线模拟上下结构。
    for left in (674, 838):
        if case == 'single' and left == 838:
            continue
        word = image[177:207, left:left+29]
        gold = (41, 177, 251)
        for y in (0, 6, 17, 22, 26):
            a, b = (1, 27) if y == 6 else (4, 24)
            word[y:y+3, a:b] = gold
        word[2:29, 12:16] = gold
        for a in (2, 23):
            word[6:12, a:a+3] = gold
        for a in (4, 20):
            word[17:29, a:a+4] = gold
        if case == 'glare':
            word[:] = gold
        if case == 'other':
            word[17:] = 0
        if case == 'mismatch' and left == 838:
            word[0:6] = gold
        if case == 'white':
            word[word[:, :, 0] != 0] = 255
    add_scroll(image, (407, 509), omit=case)
    if case == 'duplicate':
        add_scroll(image, (801, 523))
    if case == 'occupied':
        cv2.ellipse(image, (407, 574), (84, 28), 0, 0, 360, (172, 86, 20), 10)
    if case == 'ambiguous':
        cv2.ellipse(image, (732, 490), (84, 28), 0, 0, 360, (254, 217, 22), 10)
    if case == 'fireball':
        stamp(image, 'war_fireball')
    f = Frame(image)
    if case == 'flash':
        f.impact_flash = True
    if case == 'offset':
        f.feet = (x, 420)
    if case == 'conflict':
        f.feet = (133, 463)
        f.hsv[448:453, 125:175] = (92, 167, 240)
    return f


@pytest.mark.parametrize('x,case', [(1177, None), (1177, 'offset'), (183, None)])
def test_thunder_scroll_rechecks_the_circle_and_moves_once_per_alert(x, case):
    f = thunder_scroll(case, x)
    assert _notice(f) == 'thunder'
    fight = SquadBattle(130, phase=3)
    fight.target = '金银角'
    fight.hit = fight.opened = True
    fight.last_width = 117
    dx, dy, ms = fight.step(f, 27.6, (433, 117))
    assert fight.mechanic_move == '应对五行偶忍'
    assert (dx - 328) * (407 - x) > 0 and dy > 826 and 360 <= ms <= 1050
    assert fight.puppets.attempted
    assert fight.step(f, 29.4, (433, 117)) is None
    assert fight.puppets.step(f, 35)


@pytest.mark.parametrize('case', [
    'hint', 'single', 'other', 'glare', 'mismatch', 'white', 'tube', 'paper', 'halo', 'duplicate',
    'occupied', 'ally', 'missing', 'ambiguous', 'conflict', 'fireball', 'flash',
])
def test_thunder_scroll_needs_both_words_one_free_scroll_and_clear_position(case):
    guard = PuppetGuard()
    assert guard.step(thunder_scroll(case), 25.1) is None
    assert not guard.attempted and not guard.chased


def test_thunder_does_not_reuse_a_faded_notice_or_chase_other_puppets():
    guard = PuppetGuard()
    image = thunder_scroll('paper').bgr
    add_puppet(image, 760, 326)
    assert guard.step(Frame(image), 17) is None
    assert guard.kind == 'thunder'
    assert guard.step(thunder_scroll('hint'), 18) is None
    assert not guard.attempted and not guard.chased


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
    assert fight.mechanic_move == '应对五行偶忍'
    assert (dx - 328) * (728 - x) > 0 and dy > 826 and 360 <= ms <= 1050
    assert fight.puppets.attempted
    for t in (22.5, 24, 26, 27):
        assert fight.step(f, t, (386, 189)) is None
        assert fight.mechanic_move is None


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


def bottom_scroll(case=None, x=658):
    y = 687 if case == 'clipped' else 682
    feet = {'missing': None, 'far': (412, 410), 'side': (1180, 532)}.get(case, (412, 532))
    image = field(kind='wind' if case == 'wind' else 'fire', notice=case != 'late',
                  feet=feet, ally=case == 'ally')
    add_scroll(image, (x, y), omit=case)
    if case != 'rim':
        image[y-18:y+9, x-35:x-31] = (179, 145, 43)
    if case == 'occupied':
        image[y+40:y+49, x-28:x+28] = (172, 86, 20)
    if case == 'second':
        add_scroll(image, (895, y))
    if case == 'fireball':
        stamp(image, 'war_fireball')
    image[738:782, 240:1030] = (41, 177, 251)
    return Frame(image)


@pytest.mark.parametrize('x', [310, 658])
def test_bottom_fire_scroll_uses_only_visible_halo_above_boss_bar(x):
    guard = PuppetGuard()
    f = bottom_scroll(x=x)
    assert _scroll(f) is None
    dx, dy, ms = guard.step(f, 30.6)
    assert (dx - 328) * (x - 412) > 0 and dy > 826 and 360 <= ms <= 1050
    assert guard.step(f, 31.9) is None


@pytest.mark.parametrize('case', ['tube', 'paper', 'halo', 'rim', 'clipped', 'occupied', 'second',
                                  'missing', 'ally', 'far', 'side', 'late', 'wind', 'fireball'])
def test_bottom_fire_scroll_needs_live_alert_clear_paper_and_unoccupied_ground(case):
    guard = PuppetGuard()
    if case == 'late':
        assert guard.step(Frame(field(kind='fire')), 29.5) is None
    assert guard.step(bottom_scroll(case), 30.6) is None
    assert not guard.attempted


def obstructed_player(case=None, kind='fire'):
    image = add_scroll(field(kind=kind, feet=None, notice=case != 'ended'), (695, 485))
    f = Frame(image)
    f.feet = None
    hue = 112 if case == 'ally' else 92
    cv2.ellipse(f.hsv, (466, 478), (84, 28), 0, 0, 360, (hue, 130, 172), 11)
    if case != 'dark':
        for start, end in [(5, 74), (105, 176), (185, 248), (293, 355)]:
            cv2.ellipse(f.hsv, (466, 478), (84, 28), 0, start, end, (hue, 130, 235), 7)
    if case == 'other':
        cv2.ellipse(f.hsv, (824, 463), (84, 28), 0, 0, 360, (92, 100, 174), 11)
    if case == 'filled':
        f.hsv[462:494, 431:491] = (92, 120, 238)
    if case == 'fallen':
        f.hsv[479:521, 360:571] = 0
    if case == 'flash':
        f.impact_flash = True
    return f


@pytest.mark.parametrize('kind', ['fire', 'wind'])
def test_full_scroll_can_use_matching_bright_and_dim_arcs_during_notice(kind, monkeypatch):
    monkeypatch.setattr('naruto_team_raid.shinobi_war.puppets.verified_squad_feet', lambda f: None)
    f = obstructed_player(kind=kind)
    guard = PuppetGuard()
    dx, dy, ms = guard.step(f, 32)
    assert guard.attempted and dx > 475 and dy > 938 and 430 <= ms <= 600
    assert guard.step(f, 33.2) is None


@pytest.mark.parametrize('case', ['other', 'dark', 'filled', 'fallen', 'ally', 'flash', 'ended', 'far', 'above'])
def test_scroll_fallback_rejects_ambiguous_rings_and_late_or_distant_scroll(case, monkeypatch):
    monkeypatch.setattr('naruto_team_raid.shinobi_war.puppets.verified_squad_feet', lambda f: None)
    guard = PuppetGuard()
    if case == 'ended':
        guard.kind, guard.seen = 'fire', 31
    if case in ('far', 'above'):
        pos = (976, 551) if case == 'far' else (700, 425)
        monkeypatch.setattr('naruto_team_raid.shinobi_war.puppets._scroll', lambda f: pos)
    assert guard.step(obstructed_player(case), 32) is None
    assert not guard.attempted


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


def wind_enemy(x=724, y=324, *, omit=None, **options):
    image = field(**options)
    if omit != 'coat':
        image[y+9:y+97, x-22:x+40] = (76, 53, 42)
    if omit != 'sash':
        image[y+46:y+64, x-32:x+16] = 201
    if omit != 'scarf':
        image[y-10:y+12, x-15:x+12] = (114, 190, 113)
    if omit != 'cuff':
        image[y+89:y+113, x+14:x+38] = (114, 190, 113)
    return image


@pytest.mark.parametrize('case', ['full', 'coat', 'sash', 'scarf', 'cuff', 'other', 'multi',
                                  'unknown', 'teammate', 'close', 'higher', 'gone'])
def test_chase_visible_wind_unit_only_with_matching_alert_and_own_position(case):
    feet = {'close': (722, 520), 'unknown': None}.get(case, (1118, 442))
    image = wind_enemy(y=244 if case == 'higher' else 324, omit=case, feet=feet,
                       ally=case == 'teammate', kind='fire' if case == 'other' else 'wind',
                       notice=case != 'gone')
    if case == 'multi':
        image = cv2.max(image, wind_enemy(x=481, y=378, feet=None))
    f = Frame(image)
    guard = PuppetGuard()
    move = guard.step(f, 15)
    if case in ('full', 'higher'):
        assert move and move[0] < 328 and 400 <= move[2] <= 870
        assert guard.chased and not guard.attempted
        assert guard.step(f, 17) is None
        assert guard.step(Frame(add_scroll(field())), 18)
    else:
        assert move is None


def wind_icon(problem=None):
    image = field(feet=None)
    if problem != 'no_word':
        stamp(image, 'war_wind_unit')
    if problem != 'no_gray':
        cv2.rectangle(image, (1320, 20), (1358, 65), (120, 205, 110) if problem == 'alive' else (181,)*3, -1)
    if problem != 'no_cross':
        cv2.line(image, (1320, 20), (1358, 65), (11, 28, 238), 9)
        if problem != 'partial':
            cv2.line(image, (1320, 65), (1358, 20), (11, 28, 238), 9)
    return Frame(image)


def top_scroll(case=None, x=208, y=259):
    image = wind_icon('alive' if case == 'alive' else None).bgr
    if case in ('fire', 'missing_notice'):
        image[:215] = field(kind='fire' if case == 'fire' else None,
                            notice=case != 'missing_notice', feet=None)[:215]
    if case != 'missing_feet':
        color = (168, 121, 36) if case == 'ally' else (252, 218, 50)
        cv2.ellipse(image, (1175, 474), (84, 28), 0, 0, 360, color, 10)
    add_scroll(image, (x, y), case)
    if case == 'taken':
        cv2.ellipse(image, (x, y+42), (82, 26), 0, 0, 360, (191, 127, 39), 9)
    if case == 'duplicate':
        add_scroll(image, (683, 274))
    if case == 'glare':
        image[y+42:y+91, x-69:x+70] = (48, 185, 245)
    if case == 'partial':
        image[y+42:y+91, x-69:x-17] = 0
    if case == 'fireball':
        stamp(image, 'war_fireball')
    f = Frame(image)
    if case == 'flash':
        f.impact_flash = True
    return f


@pytest.mark.parametrize('x,y', [(208, 259), (420, 258), (633, 295)])
def test_wind_scroll_near_timer_needs_two_defeat_readings_and_a_free_landing(x, y):
    guard = PuppetGuard()
    f = top_scroll(x=x, y=y)
    assert _scroll(f) is None
    assert guard.step(f, 18) is None
    assert guard.step(f, 18) is None
    dx, dy, delay = guard.step(f, 19.5)
    assert dx < 160 and dy < 826 and 600 < delay <= 1050
    assert guard.attempted and guard.step(f, 21) is None


@pytest.mark.parametrize('case', [
    'alive', 'fire', 'missing_notice', 'missing_feet', 'ally', 'paper', 'tube', 'halo', 'taken',
    'duplicate', 'glare', 'partial', 'fireball', 'flash', 'stale', 'next_warning',
])
def test_upper_wind_drop_rejects_other_elements_occupied_targets_or_unclear_paper(case):
    guard = PuppetGuard()
    assert guard.step(wind_icon(), 16) is None
    if case == 'next_warning':
        assert guard.step(Frame(field(kind='fire')), 16.8) is None
    f = top_scroll(case)
    assert guard.step(f, 19.5 if case == 'stale' else 17.5) is None
    assert not guard.attempted


def hidden_landing(pulse, *, problem=None, x=1148, y=620):
    image = field(feet=None, kind='fire' if problem == 'other' else 'wind')
    if problem != 'no_halo':
        cv2.ellipse(image, (x, y), (63, 20), 0, 0, 360, (58, 152, 252), -1)
        if pulse:
            cv2.ellipse(image, (x, y), (17, 5), 0, 0, 360, (43, 227, 250), 3)
    if problem == 'glare':
        image[440:504, 1077:1240] = (255, 226, 71)
    elif problem != 'no_player':
        color = (155, 100, 14) if problem == 'dark' else (252, 222, 56)
        cv2.ellipse(image, (1150, 478), (65, 24), 0, 141, 227, color, 5)
        if problem != 'single_arc':
            cv2.ellipse(image, (1150, 478), (65, 24), 0, -42, 51, color, 5)
    if problem == 'fireball':
        stamp(image, 'war_fireball')
    if problem == 'elsewhere':
        cv2.ellipse(image, (522, 530), (84, 28), 0, 0, 360, (254, 217, 22), 10)
    return Frame(image)


@pytest.mark.parametrize('problem', [None, 'no_word', 'no_gray', 'alive', 'no_cross', 'partial'])
def test_dead_wind_icon_is_only_a_prerequisite_never_a_position(problem):
    guard = PuppetGuard()
    f = wind_icon(problem)
    assert _wind_defeated(f) == (problem is None)
    assert guard.step(f, 10) is None
    assert guard.step(hidden_landing(False), 13) is None
    assert guard.step(hidden_landing(True), 15) == ((328, 1057, 470) if problem is None else None)


@pytest.mark.parametrize('problem', ['ok', 'other', 'no_player', 'elsewhere', 'dark', 'glare', 'single_arc',
                                     'no_halo', 'stale_icon', 'no_icon', 'same_frame', 'frozen',
                                     'moved', 'late', 'fireball', 'new_notice'])
def test_hidden_wind_drop_needs_two_sightings_and_a_pulsing_halo(problem):
    guard = PuppetGuard()
    if problem != 'no_icon':
        assert guard.step(wind_icon(), 8 if problem == 'stale_icon' else 10) is None
    first = hidden_landing(False)
    assert _wind_landing(first)
    assert guard.step(first, 13) is None
    if problem == 'new_notice':
        assert guard.step(Frame(field(kind='fire')), 13.5) is None
    second = hidden_landing(problem != 'frozen', problem=problem, y=642 if problem == 'moved' else 620)
    at = 13 if problem == 'same_frame' else 15.8 if problem == 'late' else 15
    move = guard.step(second, at)
    if problem == 'ok':
        assert move == (328, 1057, 470) and guard.attempted
        assert guard.step(first, at+.5) is None
    else:
        assert move is None
