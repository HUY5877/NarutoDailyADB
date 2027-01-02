"""忍界大战的识别与走位。用合成画面验证，不依赖本机账号、模拟器或对局目录。"""
import cv2
import numpy as np
import pytest

from naruto_team_raid.captain import SquadCaptain
from naruto_team_raid.combat import HealthWatch
from naruto_team_raid.shinobi_war.battle import (
    FugukiCharge, KinkakuBattle, brothers, brothers_recovery, transformed,
)
from naruto_team_raid.shinobi_war.navigation import challenge_delay, select
from naruto_team_raid.squad_battle import SquadBattle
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


def solo_scene(x, green=91):
    frame = Frame(screen())
    frame.bgr[749:757, 269:810] = (22, green, 243)
    frame.feet = (x, 560) if x is not None else None
    return frame


def fire_scene(x, y, *, notice=True, sign=True, feet=None, arcs=0):
    image = screen('kinkaku', *(['war_fireball'] if notice else []))
    if sign:
        glyph = markers()['war_fire_sign']
        h, w = glyph.shape
        image[y-32:y-32+h, x-29:x-29+w][glyph > 0] = (11, 119, 245)
    for dx in (-52, 48)[:arcs]:
        image[y+340:y+352, x+dx:x+dx+18] = (251, 224, 70)
    frame = Frame(image)
    frame.feet = feet
    return frame


@pytest.mark.parametrize('x,y,sign', [(467, 126, 1), (1115, 91, -1), (995, 246, -1)])
def test_tracked_fireball_overrides_attack_and_moves_inward(x, y, sign):
    f = fire_scene(x, y, feet=(x + 5, y + 345))
    fight = SquadBattle(130)
    move = fight.step(f, 16, (433, 78))
    assert fight.mechanic_move == '躲避追踪火球'
    assert (move[0] - 328) * sign > 0
    assert (move[1] > 826) == (y < 185)
    assert fight.step(f, 17, (433, 78)) is None
    assert fight.mechanic_move is None
    assert fight.step(f, 18.5, (433, 78)) == move


@pytest.mark.parametrize('options', [
    {'notice': False, 'arcs': 2}, {'sign': False, 'arcs': 2}, {'feet': (410, 470)},
    {'feet': (1115, 638)}, {'arcs': 1}, {},
])
def test_fireball_ignores_teammates_other_notices_and_missing_glow(options):
    f = fire_scene(1115, 91, **options)
    assert SquadBattle(130).step(f, 16, (433, 63)) is None


def test_both_arcs_confirm_obscured_fireball_target_only_in_war():
    f = fire_scene(1115, 91, arcs=2)
    assert SquadBattle(130).step(f, 16, (433, 63))[0] < 328
    for level in (110, 140):
        assert SquadBattle(level).step(f, 16, (433, 63)) is None


def covered_fire_sign(x=498, case=None):
    f = fire_scene(x, 219, sign=False, notice=case != 'no_notice')
    f.attack_button = case != 'no_button'
    f.impact_flash = case == 'flash'
    glyph = markers()['war_fire_sign']
    for center in ([x, 936] if case == 'two_signs' else [x]):
        area = f.hsv[187:252, center-29:center+29]
        if case != 'tail_only':
            area[21:45][glyph[21:45] > 0] = (17, 208, 53)
        if case != 'dim_only':
            area[45:][glyph[45:] > 0] = (17, 203, 226)
    pos = (x+315, 564) if case == 'other' else (x+6, 564)
    if case in ('normal', 'other', 'blocked'):
        f.feet = pos
        cv2.ellipse(f.hsv, pos, (84, 28), 0, 0, 360, (92, 126, 243), 10)
    elif case != 'no_ring':
        # 转身的白光只留下右上侧一小段亮弧。火焰在左，右侧可以撤离。
        cv2.ellipse(f.hsv, pos, (84, 28), 0, 283, 354, (101, 125, 173), 10)
        if case != 'ally':
            cv2.ellipse(f.hsv, pos, (84, 28), 0, 306, 335, (92, 130, 238), 10)
    if case == 'another':
        cv2.ellipse(f.hsv, (900, 512), (84, 28), 0, 0, 360, (92, 120, 243), 10)
    if case == 'filled':
        f.hsv[557:572, x-30:x+30] = (92, 140, 244)
    if case not in ('no_fire', 'normal'):
        f.hsv[513:596, 268:346] = (21, 204, 218)
    f.hsv[460:640, 622:936] = (20, 210, 222) if case == 'blocked' else (17, 82, 126)
    return f


@pytest.mark.parametrize('x,case', [(498, None), (508, 'normal'), (943, 'normal')])
def test_gold_dodges_when_fireball_notice_dims_the_top_of_own_sign(x, case):
    fight = SquadBattle(130, phase=3)
    f = covered_fire_sign(x, case)
    dx, dy, ms = fight.step(f, 14, (433, 139))
    assert (dx - 328) * (x - 720) < 0 and dy < 826 and 750 < ms <= 1400
    assert fight.step(f, 15, (433, 139)) is None


@pytest.mark.parametrize('case', ['no_notice', 'no_button', 'flash', 'two_signs', 'tail_only', 'dim_only',
                                  'other', 'blocked', 'no_ring', 'ally', 'another', 'filled', 'no_fire'])
def test_covered_fireball_sign_does_not_trigger_on_ambiguous_players_or_escape(case):
    f = covered_fire_sign(case=case)
    assert SquadBattle(130, phase=3).step(f, 14, (433, 139)) is None


def marked_exit(x, *, left=False, right=False, shift=0, light=True, attack=True,
                boss=True, glyph=True, notice=True, y=126):
    feet = (x + shift, y + 345)
    f = fire_scene(x, y, feet=feet, sign=glyph, notice=notice)
    if not boss:
        f.mask[:80, 624:752] = 0
    if attack:
        f.bgr[634:689, 1261:1311] = (10, 180, 235)
    if light:
        cv2.ellipse(f.bgr, feet, (77, 22), 0, 0, 360, (251, 224, 70), 5)
    u, v = feet
    if left:
        f.bgr[v-75:v+71, u-392:u-180] = (11, 119, 245)
    if right:
        f.bgr[v-75:v+71, u+180:u+392] = (11, 119, 245)
    return f


@pytest.mark.parametrize('x,left,right,goal', [
    (824, True, False, 554), (616, False, True, 102),
    (824, False, True, 102), (616, True, False, 554),
    (824, True, True, 102), (616, False, False, 554),
])
def test_own_fireball_uses_clear_lane_only_when_other_side_burns(x, left, right, goal):
    from naruto_team_raid.shinobi_war.battle import fireball_dodge

    f = marked_exit(x, left=left, right=right)
    assert fireball_dodge(f) == (goal, 977, 1350)


@pytest.mark.parametrize('options', [
    {'shift': 50}, {'light': False}, {'attack': False}, {'boss': False},
])
def test_own_fireball_keeps_original_direction_if_exit_is_unclear(options):
    from naruto_team_raid.shinobi_war.battle import fireball_dodge

    f = marked_exit(824, left=True, **options)
    assert fireball_dodge(f) == (102, 977, 1350)


@pytest.mark.parametrize('options', [{'shift': 100}, {'glyph': False}, {'notice': False}])
def test_fire_on_one_side_cannot_trigger_dodge_by_itself(options):
    from naruto_team_raid.shinobi_war.battle import fireball_dodge

    f = marked_exit(824, left=True, **options)
    assert fireball_dodge(f) is None


@pytest.mark.parametrize('case', ['dim', 'both', 'flash', 'edge', 'high', 'narrow', 'red'])
def test_own_fireball_avoids_switching_toward_an_unclear_exit(case):
    from naruto_team_raid.shinobi_war.battle import fireball_dodge

    f = marked_exit(925 if case == 'edge' else 824, left=True, y=65 if case == 'high' else 126)
    if case == 'both':
        f.hsv[413:527, 955:1110] = (21, 230, 240)
    if case == 'dim':
        f.hsv[413:527, 955:1110] = (3, 234, 144)
    if case == 'flash':
        f.impact_flash = True
    if case == 'narrow':
        f.hsv[395:553, 402:596] = 0
    if case == 'red':
        f.hsv[395:553, 402:674] = (2, 232, 188)
    assert fireball_dodge(f) == (102, 977, 1350)


@pytest.mark.parametrize('x,left,goal', [(824, True, 554), (616, False, 102)])
def test_fireball_exit_preserves_vertical_direction_and_cooldown(x, left, goal):
    f = marked_exit(x, left=left, right=not left, y=228)
    fight = SquadBattle(130, phase=3)
    assert fight.step(f, 19.938, (386, 189)) == (goal, 675, 1350)
    assert fight.mechanic_move == '躲避追踪火球'
    assert fight.step(f, 20.75, (386, 189)) is None
    assert fight.mechanic_move is None


def ring_warning(*, x=660, y=542, fire='left', case=None):
    labels = []
    if case != 'no_gold':
        labels.append('kinkaku')
    if case != 'no_warning':
        labels.append('war_fireball')
    image = screen(*labels)
    if fire in ('left', 'both'):
        image[y-72:y+72, max(x-427, 0):x-216] = (19, 125, 241) if case != 'red_only' else (21, 29, 221)
    if fire in ('right', 'both'):
        image[y-72:y+72, x+216:x+427] = (19, 125, 241)
    if case == 'closed':
        image[y-21:y+21, x+220:x+382] = (30, 36, 188)
    if case != 'no_ring':
        axes = (147, 35) if case == 'small' else (214, 62)
        cv2.ellipse(image, (x, y), axes, 0, 5 if case == 'open' else 0,
                    248 if case == 'open' else 360, (32, 68, 233), 5)
    if case == 'two':
        cv2.ellipse(image, (795, 404), (214, 62), 0, 0, 360, (32, 68, 233), 5)
    if case != 'no_glow':
        color = (170, 140, 46) if case == 'teammate' else (246, 225, 86)
        for dx in (-66, 66):
            if dx > 0 and case == 'one_arc':
                continue
            cv2.ellipse(image, (x+dx, y), (13, 8), 0, 0, 360, color, -1)
    if case == 'blue_flash':
        image[y-29:y+30, x-89:x+89] = (234, 214, 86)
    if case == 'other_player':
        cv2.ellipse(image, (1060, 430), (84, 28), 0, 0, 360, (246, 225, 86), 10)
    if case == 'other_sign':
        sign = markers()['war_fire_sign']
        h, w = sign.shape
        image[85:85+h, 993:993+w][sign > 0] = (11, 119, 245)
    if case != 'no_button':
        image[634:689, 1261:1311] = (10, 180, 235)
    return Frame(image)


@pytest.mark.parametrize('fire,expected', [('left', 588), ('right', 68)])
def test_fireball_uses_unique_ground_ring_and_open_side_when_sign_is_hidden(fire, expected):
    fight = SquadBattle(130, phase=3)
    assert fight.step(ring_warning(fire=fire, case='no_glow'), 12.5, (433, 139)) is None
    assert fight.step(ring_warning(fire=fire), 14.68, (433, 139)) == (expected, 826, 820)
    assert fight.step(ring_warning(fire=fire), 15.75, (433, 139)) is None
    assert not fight.damage_watch.active


@pytest.mark.parametrize('case', [
    'no_warning', 'no_gold', 'red_only', 'closed', 'no_ring', 'small', 'open', 'two', 'no_glow',
    'teammate', 'one_arc', 'blue_flash', 'other_player', 'other_sign', 'no_button',
])
def test_ground_ring_requires_clear_own_position_and_fireball_evidence(case):
    from naruto_team_raid.shinobi_war.battle import fireball_dodge

    assert fireball_dodge(ring_warning(case=case)) is None


@pytest.mark.parametrize('x,fire', [(660, 'both'), (660, 'none'), (425, 'left'), (1020, 'right')])
def test_fireball_ring_needs_to_see_both_escape_lanes(x, fire):
    assert SquadBattle(130, phase=3).step(ring_warning(x=x, fire=fire), 14, (433, 139)) is None


def broad_warning(x=1044, y=540, case=None):
    labels = [key for key in ('kinkaku', 'war_fireball') if key != case]
    image = screen(*labels)
    # 火圈加宽后内外半径有别，攻击键或队友会遮住一部分外沿。
    image[335:719, :] = (70, 79, 95)
    if x > 720:
        lane = image[y-80:y+81, x-525:x-225]
    else:
        lane = image[y-80:y+81, x+225:x+525]
    lane[:, ::3] = (90, 110, 151)
    if case == 'flames':
        lane[65:80, 160:185] = (9, 105, 231)
    if case == 'ground':
        lane[:40, :] = (28, 24, 211)
    if case == 'other':
        cv2.ellipse(image, (638, 484), (87, 28), 0, 0, 360, (252, 224, 90), 11)
    if case in ('dark', 'white', 'flat'):
        lane[:] = {'dark': 0, 'white': 255, 'flat': 126}[case]
    offset = 95 if case == 'off_center' else 0
    center = (x + offset, y + 8)
    cv2.ellipse(image, center, (208, 62), 0, 0, 360, (38, 67, 207), -1)
    if case != 'solid':
        cv2.ellipse(image, center, (166, 48), 0, 0, 360, (64, 68, 106), -1)
    blue = (171, 140, 45) if case == 'teammate' else (253, 222, 66)
    cv2.ellipse(image, (x, y), (85, 28), 0, 0, 360, blue, 9)
    if case == 'arc':
        image[y-41:y-12, x-92:x+93] = 0
    if case == 'flash':
        image[y-16:y+17, x-50:x+51] = blue
    if case == 'gap':
        image[y-66:y+8, x-214:x] = 0
    else:
        image[y-23:y+42, x+102:x+150] = 0
    if case != 'no_button':
        image[634:689, 1261:1311] = (10, 180, 235)
    frame = Frame(image)
    frame.feet = (x, y)
    if case == 'obscured':
        frame.impact_flash = True
    return frame


@pytest.mark.parametrize('x,y,goal', [(1044, 540, 68), (395, 540, 588), (1120, 482, 68), (351, 575, 588)])
def test_wide_fireball_ring_checks_own_feet_and_dodges_inward(x, y, goal):
    fight = SquadBattle(130, phase=3)
    frame = broad_warning(x, y)
    assert fight.step(frame, 16, (386, 189)) == (goal, 826, 820)
    assert fight.step(frame, 17, (386, 189)) is None


@pytest.mark.parametrize('case', [
    'flames', 'ground', 'dark', 'white', 'flat', 'gap', 'off_center', 'solid', 'teammate',
    'flash', 'arc', 'war_fireball', 'kinkaku', 'no_button', 'obscured', 'other',
])
def test_wide_fireball_ring_rejects_unclear_lane_or_position(case):
    from naruto_team_raid.shinobi_war.battle import fireball_dodge

    assert fireball_dodge(broad_warning(case=case)) is None


@pytest.mark.parametrize('x,y', [(720, 540), (1050, 399), (1080, 640), (1210, 517), (225, 504)])
def test_wide_fireball_ring_does_not_pick_a_side_in_center_or_on_clipped_edges(x, y):
    from naruto_team_raid.shinobi_war.battle import fireball_dodge

    assert fireball_dodge(broad_warning(x, y)) is None


def test_fireball_ring_cannot_move_when_the_battlefield_is_obscured():
    f = ring_warning()
    f.impact_flash = True
    assert SquadBattle(130, phase=3).step(f, 14, (433, 139)) is None
    for level in (110, 140):
        assert SquadBattle(level).step(ring_warning(), 14, (433, 139)) is None


def solo_warning(x=1176, **options):
    f = fire_scene(x, 126, **options)
    zero = markers()['zero_damage']
    f.mask[389:408, 169:220] = zero
    f.mask[389:408, 159:171] |= zero[:, 1:13]
    f.mask[391:405, 157:160] = 1
    return f


def lit_solo_warning(case=None):
    f = solo_warning(x=397, notice=case != 'notice', sign=case != 'sign')
    f.attack_button = case != 'button'
    f.impact_flash = case == 'flash'
    f.hsv[427:517, 32:221] = (18, 80, 180)
    f.mask[427:517, 32:221] = 1
    if case == 'shadow':
        f.hsv[432:458, 47:80] = (18, 80, 55)
    elif case == 'digits':
        f.mask[480:499, 169:220] = markers()['zero_damage']
    elif case == 'name':
        f.hsv[486:497, 37:79] = (0, 0, 245)
    elif case == 'bar':
        f.hsv[458:468, 32:73] = (11, 212, 232)
    elif case == 'white':
        f.hsv[427:517, 32:221] = (0, 0, 250)
    elif case == 'prefix':
        f.mask[388:410, 157:162] = 0
    elif case == 'boss':
        f.mask[:75, 610:754] = 0
    return f


def test_solo_fireball_can_recheck_empty_rows_on_bright_ground():
    fight = SquadBattle(130, phase=3)
    assert fight.step(solo_warning(sign=False), 14.875, (386, 189)) is None
    assert fight.step(lit_solo_warning(), 16.078, (386, 189)) == (554, 977, 1350)
    assert fight.mechanic_move == '躲避追踪火球'
    assert fight.step(lit_solo_warning(), 17.344, (386, 189)) is None


@pytest.mark.parametrize('case', [
    'shadow', 'digits', 'name', 'bar', 'white', 'prefix', 'boss', 'notice', 'button', 'flash',
    'sign', 'gap', 'unknown', 'other', 'both_lit',
])
def test_bright_ground_cannot_establish_solo_or_hide_other_players(case):
    fight = SquadBattle(130, phase=3)
    first = lit_solo_warning() if case == 'both_lit' else solo_warning(sign=False)
    assert fight.step(first, 14, None if case == 'unknown' else (386, 189)) is None
    damage = (433, 189) if case == 'other' else (386, 189)
    assert fight.step(lit_solo_warning(case), 19 if case == 'gap' else 16, damage) is None


def test_fireball_when_blast_hides_solo_ring_waits_for_clear_sign():
    fight = SquadBattle(130, phase=3)
    assert fight.step(solo_warning(sign=False), 17, (386, 189)) is None
    assert fight.step(solo_warning(sign=False), 20, (386, 189)) is None
    assert fight.step(solo_warning(), 24, (386, 189)) == (102, 977, 1350)
    assert fight.step(solo_warning(), 25, (386, 189)) is None


@pytest.mark.parametrize('saturation,expected', [(158, (102, 977, 1350)), (241, None)])
def test_solo_fireball_can_confirm_strokes_under_orange_light(saturation, expected):
    fight = SquadBattle(130)
    assert fight.step(solo_warning(notice=False, sign=False), 14, (386, 189)) is None
    f = solo_warning()
    glyph = markers()['war_fire_sign']
    light = np.random.default_rng(1).random(glyph.shape) < .15
    f.hsv[94:159, 1147:1205][light & (glyph == 0)] = (18, saturation, 217)
    assert fight.step(f, 17, (386, 189)) == expected


@pytest.mark.parametrize('x,left,right,goal', [
    (718, False, True, 102), (725, True, False, 554),
    (718, True, True, 554), (725, False, False, 102), (1140, True, False, 102),
])
def test_first_visible_solo_fireball_dodges_away_from_flames_near_center(x, left, right, goal):
    fight = SquadBattle(130)
    assert fight.step(solo_warning(notice=False, sign=False), 8, (386, 189)) is None
    f = solo_warning(x)
    if left:
        f.hsv[415:530, x-268:x-136] = (26, 232, 242)
    if right:
        f.hsv[415:530, x+116:x+260] = (26, 232, 242)
    assert fight.step(f, 11, (386, 189)) == (goal, 977, 1350)


@pytest.mark.parametrize('row', [433, 480])
@pytest.mark.parametrize('teammate', ['zero', 'bar'])
def test_solo_fireball_rejects_other_players_even_if_only_one_did_damage(row, teammate):
    fight = SquadBattle(130, phase=3)
    f = solo_warning()
    if teammate == 'zero':
        f.mask[row+3:row+22, 169:220] = markers()['zero_damage']
    else:
        f.hsv[row+25:row+35, 32:38] = (12, 210, 232)
    for t in (16, 17, 19):
        assert fight.step(f, t, (386, 189)) is None


@pytest.mark.parametrize('damage', [None, (386, 0), (386, 180), (433, 189), (480, 189)])
def test_solo_fireball_requires_two_consecutive_personal_full_bars(damage):
    fight = SquadBattle(130)
    assert fight.step(solo_warning(), 14, (386, 189)) is None
    assert fight.step(solo_warning(), 15, damage) is None
    assert fight.step(solo_warning(), 16, (386, 189)) is None
    assert fight.step(solo_warning(), 21, (386, 189)) is None


@pytest.mark.parametrize('missing', ['one', 'zero', 'suffix', 'warning', 'wrong_feet'])
def test_solo_fireball_keeps_digit_warning_and_foot_checks(missing):
    fight = SquadBattle(130)
    assert fight.step(solo_warning(sign=False), 17, (386, 189)) is None
    f = solo_warning(notice=missing != 'warning', feet=(399, 460) if missing == 'wrong_feet' else None)
    if missing == 'one':
        f.mask[389:408, 157:160] = 0
    elif missing == 'zero':
        f.mask[389:408, 160:169] = 0
    elif missing == 'suffix':
        f.mask[389:408, 169:220] = 0
    assert fight.step(f, 18, (386, 189)) is None


@pytest.mark.parametrize('y,goal', [(524, 555), (584, 1057), (None, 555)])
def test_silver_gourd_overrides_horizontal_pursuit_and_dodges_once(y, goal):
    frame = Frame(screen('ginkaku', 'war_gourd'))
    if y:
        cv2.ellipse(frame.hsv, (898, y), (84, 28), 0, 0, 360, (92, 140, 244), 10)
    fight = SquadBattle(130)
    fight.last_move = 38
    assert fight.step(frame, 39, (386, 189)) == (328, goal, 840)
    assert fight.mechanic_move == '躲避红葫芦'
    assert fight.step(frame, 40, (386, 189)) == 'wait'
    assert fight.mechanic_move is None
    for t in (41, 43, 45, 47, 49, 51):
        assert fight.step(frame, t, (433, 40)) is None
    assert fight.step(frame, 75, (433, 40)) == (328, goal, 840)


def gourd_cast(*, obscured=False, gold=False, allies=0, row=588, diamonds=4, front=True, left=False):
    f = Frame(screen('ginkaku', 'war_gourd', *(['kinkaku'] if gold else [])))
    f.attack_button = True
    f.impact_flash = False
    if obscured:
        f.hsv[245:675, 245:1180] = (176, 187, 110)
        return f
    cross = cv2.resize(markers()['red_cross'], (38, 38))
    for top in (121, 198)[allies:]:
        f.hsv[top:top+38, 38:76][cross > 0] = (7, 232, 204)
    sign = -1 if left else 1
    cx = 720 - sign * 130
    for i in range(diamonds):
        dx = cx + i * 22 - 33
        cv2.fillConvexPoly(f.hsv, np.array([(dx, 263), (dx+7, 272), (dx, 281), (dx-7, 272)]), (20, 192, 254))
    if row is not None:
        cv2.ellipse(f.hsv, (cx + sign * 460, row), (84, 28), 0, 0, 360, (92, 110, 158), 9)
    a = cx + (187 if front != left else -309)
    f.hsv[398:483, a:a+122] = (0, 12, 210)
    return f


@pytest.mark.parametrize('left', [False, True])
def test_second_gourd_after_ultimate_can_dodge_once_more_when_still_in_cone(left):
    fight = SquadBattle(130, phase=3)
    red = gourd_cast(obscured=True)
    exposed = gourd_cast(left=left)
    for start in (16, 69):
        assert fight.step(red, start, (433, 75)) == (328, 555, 840)
        assert fight.step(exposed, start + 2, (433, 75)) is None
        assert fight.step(red, start + 3, (433, 75)) is None
        move = fight.step(exposed, start + 4, (433, 75))
        if start == 16:
            assert move is None
        else:
            assert move == (328, 1057, 840)
            assert fight.mechanic_move == '红葫芦补避'
            assert fight.step(exposed, start + 4.9, (433, 75)) == 'wait'
            assert fight.step(exposed, start + 5.5, (433, 75)) is None


@pytest.mark.parametrize('missing', [
    'cast', 'ally', 'gold', 'feet', 'lane', 'diamonds', 'front', 'attack', 'flash', 'late', 'new',
])
def test_second_gourd_only_retries_on_confirmed_danger_during_same_warning(missing):
    fight = SquadBattle(130, phase=3)
    assert fight.step(gourd_cast(), 16, (433, 75)) == (328, 555, 840)
    assert fight.step(gourd_cast(obscured=missing != 'cast'), 69, (433, 75)) == (328, 555, 840)
    assert fight.step(gourd_cast(obscured=True), 71, (433, 75)) is None
    f = gourd_cast(gold=missing == 'gold', allies=int(missing == 'ally'), front=missing != 'front',
                   row={'feet': None, 'lane': 502}.get(missing, 588), diamonds=3 if missing == 'diamonds' else 4)
    f.attack_button = missing != 'attack'
    f.impact_flash = missing == 'flash'
    if missing == 'late':
        assert fight.step(gourd_cast(obscured=True), 73, (433, 75)) is None
        assert fight.step(f, 75, (433, 75)) is None
    elif missing == 'new':
        assert fight.step(f, 75, (433, 75)) == (328, 555, 840)
        assert fight.mechanic_move == '躲避红葫芦'
        assert fight.step(f, 77, (433, 75)) is None
        assert fight.step(f, 79, (433, 75)) is None
    else:
        assert fight.step(f, 73, (433, 75)) is None


def test_gourd_uses_identified_silver_fight_when_portrait_is_covered():
    prompt = Frame(screen('war_gourd'))
    fight = SquadBattle(130)
    assert fight.step(Frame(screen('ginkaku')), 10, (386, 189)) is None
    assert fight.step(prompt, 11, (386, 189)) == (328, 555, 840)
    for level in (110, 130, 140):
        assert SquadBattle(level).step(prompt, 11, (386, 189)) is None


@pytest.mark.parametrize('x,expected', [(1310, 52), (98, 604), (803, None), (None, None)])
def test_full_personal_bar_allows_reposition_only_at_edge_after_health_stalls(x, expected):
    fight = SquadBattle(130)
    frame = solo_scene(x)
    for t in (0, 2, 4, 6):
        assert fight.step(frame, t, (386, 189)) is None
    move = fight.step(frame, 8, (386, 189))
    assert (move[0] if move else None) == expected
    assert fight.step(frame, 10, (386, 189)) is None


@pytest.mark.parametrize('x,expected', [(1022, 52), (402, 604)])
def test_stalled_damage_uses_small_player_ring_before_reversing_direction(x, expected):
    # 西瓜山冲撞后的远景中，大脚圈模板找不到人。上次已向目标移动，本次不应折返。
    fight = SquadBattle(130)
    fight.retries = 1
    fight.side = -1 if x > 720 else 1
    frame = solo_scene(None)
    cv2.ellipse(frame.hsv, (x, 578), (62, 20), 0, 0, 360, (92, 140, 244), 8)
    assert fight.step(frame, 0, (433, 52)) is None
    assert fight.step(frame, 8, (433, 31))[0] == expected
    assert fight.step(frame, 9, (433, 30)) is None


@pytest.mark.parametrize('y,color', [(578, (108, 140, 225)), (390, (92, 140, 244))])
def test_recovery_ignores_small_ally_ring_and_overhead_light(y, color):
    frame = solo_scene(None)
    cv2.ellipse(frame.hsv, (1022, y), (62, 20), 0, 0, 360, color, 8)
    fight = SquadBattle(130)
    assert fight.step(frame, 0, (433, 52)) is None
    assert fight.step(frame, 8, (433, 31))[0] == 604


def test_recovery_ignores_blue_rim_around_a_white_skill_flash():
    frame = solo_scene(None)
    cv2.ellipse(frame.hsv, (1022, 578), (62, 20), 0, 0, 360, (92, 140, 244), 8)
    frame.hsv[566:590, 980:1065] = (0, 0, 255)
    fight = SquadBattle(130)
    fight.step(frame, 0, (433, 52))
    assert fight.step(frame, 8, (433, 31))[0] == 604


def test_health_progress_and_missing_frames_break_stall_observation():
    health = HealthWatch()
    for t in (0, 2, 4, 6):
        assert not health.stalled(solo_scene(1316), t)
    assert not health.stalled(solo_scene(1316, 158), 8)
    assert not health.stalled(Frame(screen()), 9)
    for t in (10, 12, 14, 16, 21):
        assert not health.stalled(solo_scene(1316, 158), t)


def gold_scene(feet=None, target=None, *, missing=None, fire=False):
    frame = Frame(screen('ginkaku' if missing == 'gold' else 'kinkaku'))
    frame.feet = None
    if target:
        x, y = target
        if missing != 'hair':
            frame.hsv[y-220:y-168, x-36:x+36] = (22, 110, 236)
        if missing != 'robe':
            frame.hsv[y-135:y-65, x-43:x+43] = (138, 83, 161)
        if missing != 'fan':
            fan = 1260 if missing == 'button' else x + 95
            frame.hsv[y-108:y-57, fan:fan+47] = (171, 180, 168)
            if missing != 'white':
                frame.hsv[y-108:y-57, fan-23:fan] = (0, 20, 231)
    if fire:
        frame.hsv[505:555, 364:488] = (22, 221, 247)
    if feet:
        hue = 109 if missing == 'own' else 92
        cv2.ellipse(frame.hsv, feet, (84, 28), 0, 0, 360, (hue, 140, 244), 10)
    return frame


@pytest.mark.parametrize('x,y,row', [(424, 664, 433), (462, 658, 386), (514, 664, 480)])
def test_asuma_bottom_spawn_stays_in_the_summon_lane_before_first_skill(x, y, row):
    f = Frame(screen())
    cv2.ellipse(f.hsv, (x, y), (84, 28), 0, 0, 360, (91, 120, 245), 10)
    fight = SquadBattle(130, phase=3)
    assert fight.step(f, .5, None) == 'wait'
    dx, dy, ms = fight.step(f, .86, (row, 0))
    # 阿斯玛召唤在下排，不能像忍刀开场一样沿右上方向穿到中排。
    assert dx > 560 and 780 <= dy <= 826 and 650 < ms < 1000
    assert fight.step(f, 1.36, (480, 0)) is None
    assert fight.step(f, 2.6, (480, 0)) is None
    assert SquadBattle(130, phase=3).step(f, .86, (row, 17)) is None
    assert SquadBattle(130, phase=2).step(f, .86, (row, 0))[1] < 730


def asuma_middle_spawn(x=410, y=560, *, case=None):
    f = Frame(screen())
    hue = 110 if case == 'ally' else 92
    cv2.ellipse(f.hsv, (x, y), (84, 28), 0, 0, 360, (hue, 120, 235), 10)
    if case != 'missing':
        bottom = 443 if case == 'short' else 585
        f.hsv[330:bottom, 1140:1250] = (112, 144, 245)
    if case == 'other':
        cv2.ellipse(f.hsv, (747, 626), (84, 28), 0, 0, 360, (92, 125, 237), 9)
    return f


@pytest.mark.parametrize('x,y', [(400, 562), (426, 564), (414, 560), (440, 558)])
def test_asuma_middle_spawn_moves_down_once_after_banner(x, y):
    f = asuma_middle_spawn(x, y)
    fight = SquadBattle(130, phase=3)
    assert fight.step(f, .85, (386, 0)) == 'wait'
    dx, dy, ms = fight.step(f, 1.43, (386, 0))
    assert 550 <= dx < 600 and 895 < dy < 950 and 815 <= ms <= 980
    assert fight.step(f, 1.71, (386, 0)) is None
    assert fight.step(f, 2.71, (386, 0)) is None


@pytest.mark.parametrize('case', ['ally', 'missing', 'short', 'other', 'high', 'hit', 'swords'])
def test_ambiguous_middle_spawn_preserves_normal_opening(case):
    f = asuma_middle_spawn(y=538 if case == 'high' else 560, case=case)
    fight = SquadBattle(130, phase=2 if case == 'swords' else 3)
    action = fight.step(f, 1.42, (386, 40 if case == 'hit' else 0))
    if case in ('hit', 'swords'):
        assert action is None
    else:
        assert action == (602, 806, 860)


def support_pair(x=975, y=520, rim=622, *, hue=102, bright=True):
    f = Frame(screen())
    f.feet = None
    cv2.ellipse(f.hsv, (x, y), (84, 28), 0, 0, 360, (hue, 109, 170), 10)
    if bright:
        cv2.ellipse(f.hsv, (x, y), (84, 28), 0, 53, 89, (92, 164, 230), 9)
    if rim is not None:
        cv2.ellipse(f.hsv, (rim, 636), (29, 20), 0, 0, 360, (175, 138, 171), -1)
    return f


@pytest.mark.parametrize('x,rim', [(976, 620), (430, 821), (835, 387), (534, 966)])
def test_asuma_follows_two_aligned_pairs_instead_of_reversing_last_swipe(x, rim):
    fight = SquadBattle(130, phase=3)
    fight.last_move = 4.3
    fight.retries = 2
    for t in (6, 7.5):
        assert fight.step(support_pair(x, rim=rim), t, (480, 0)) is None
    assert fight.support_pair
    dx, dy, ms = fight.step(support_pair(x + 50, rim=rim + 60), 8.7, (480, 0))
    assert (dx - 328) * (rim - x) > 0 and dy > 826 and 430 <= ms <= 1050
    assert fight.support_pair is None
    assert fight.step(support_pair(x, rim=rim), 9.5, (480, 0)) is None


@pytest.mark.parametrize('case', ['gap', 'reverse', 'target_jump', 'player_jump', 'ally', 'dark', 'center',
                                  'no_rim', 'two_rims', 'hit', 'no_bar', 'earlier_blank', 'flash', 'arrow'])
def test_asuma_partial_rings_cannot_force_a_turn(case, monkeypatch):
    fight = SquadBattle(130, phase=3)
    assert fight.step(support_pair(), 6, (480, 0)) is None
    a = Frame(screen()) if case == 'earlier_blank' else support_pair()
    assert fight.step(a, 7, (480, 0)) is None
    f = support_pair(x={'reverse': 440, 'player_jump': 1220}.get(case, 975),
                     rim={'reverse': 855, 'no_rim': None, 'target_jump': 343}.get(case, 622),
                     hue=112 if case == 'ally' else 102, bright=case != 'dark')
    if case == 'center':
        f.hsv[513:527, 945:1005] = (92, 177, 244)
    elif case == 'two_rims':
        cv2.ellipse(f.hsv, (410, 639), (30, 19), 0, 0, 360, (2, 143, 176), -1)
    elif case == 'flash':
        f.impact_flash = True
    elif case == 'arrow':
        monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda _: 'left')
    d = {'no_bar': None, 'hit': (480, 8)}.get(case, (480, 0))
    assert fight.step(f, 10 if case == 'gap' else 8.2, d) is None
    assert not fight.retries


@pytest.mark.parametrize('missing', [False, True])
def test_asuma_checks_both_foot_rings_on_low_share_after_first_hit(missing):
    fight = SquadBattle(130, phase=3)
    for t in (6, 8.5, 9.3, 10.6):
        f = support_pair(rim=None if missing and t == 10.6 else 622)
        for y, width in ((386, 189), (433, 131), (480, 22)):
            f.bgr[y+27:y+34, 32:32+width] = (18, 83, 224)
        move = fight.step(f, t, (480, 22))
        if missing or t < 10.6:
            assert move is None
        else:
            assert move[0] < 328 and move[1] > 826
    assert fight.damage_watch.active


@pytest.mark.parametrize('width', [0, 33])
def test_asuma_does_not_alternate_blind_swipes_during_long_stalls(width):
    fight = SquadBattle(130, phase=3)
    f = Frame(screen())
    assert fight.step(f, 1.3, (480, 0)) == (602, 806, 860)
    for t in range(2, 30):
        assert fight.step(f, t, (480, width)) is None
    assert fight.last_move == 1.3 and fight.retries == 0


@pytest.mark.parametrize('x,target', [(114, 1064), (1368, 97)])
@pytest.mark.parametrize('missing', [None, 'core', 'rim', 'upper', 'lower', 'duplicate'])
def test_asuma_overexposed_edge_requires_two_arcs_and_one_complete_enemy(x, target, missing):
    fight = SquadBattle(130, phase=3)
    f = Frame(screen())
    f.feet = x, 550
    for label, cy in [('upper', 497), ('lower', 558)]:
        if label != missing:
            f.hsv[cy-4:cy+4, x-59:x+59] = (92, 180, 231)
    for cx in ([target, 684] if missing == 'duplicate' else [target]):
        if missing != 'rim':
            cv2.ellipse(f.hsv, (cx, 568), (93, 38), 0, 0, 360, (4, 180, 181), -1)
        if missing != 'core':
            cv2.ellipse(f.hsv, (cx, 568), (54, 21), 0, 0, 360, (17, 145, 253), -1)
    f.hsv[540:557, x-40:x+40] = (0, 0, 254)
    assert fight.step(f, 4, (480, 0)) is None
    assert fight.step(f, 5, (480, 0)) is None
    move = fight.step(f, 6, (480, 0))
    if missing:
        assert not move
    else:
        assert (move[0] - 328) * (target - x) > 0 and move[1] > 826 and move[2] <= 1050


def attack_button_arc(lower=False, *, case=None, raised=False):
    f = Frame(screen())
    f.feet = None
    f.bgr[749:757, 269:810] = (21, 111, 242)
    for row, width in ((386, 189), (433, 16), (480, 6)):
        f.bgr[row+27:row+34, 32:32+width] = (18, 83, 224)
    hue = 109 if case == 'ally' else 92
    angles = (8, 60) if lower else (-55, 6)
    center = (1310, 642 if case == 'shift' else 622 - 10 * raised)
    if raised and lower:
        # 脚挡住了右弧中段，上面仍露出一小段亮边。
        for start, end in [(-47, -38), (0, 55)]:
            cv2.ellipse(f.hsv, center, (84, 28), 0, start, end, (hue, 125, 242), 8)
    else:
        cv2.ellipse(f.hsv, center, (84, 28), 0, *angles, (hue, 125, 242), 9)
    if case == 'filled':
        f.hsv[602:638, 1340:1388] = (92, 110, 229)
    if case == 'second':
        cv2.ellipse(f.hsv, (654, 602), (84, 28), 0, 0, 360, (92, 125, 242), 12)
    if case == 'near':
        f.hsv[575:622, 1120:1190] = (3, 185, 219)
    if case == 'flash':
        f.impact_flash = True
    return f


@pytest.mark.parametrize('case', [None, 'gap', 'upper_only', 'lower_only', 'shift', 'second', 'filled',
                                  'near', 'flash', 'ally', 'progress', 'unknown'])
@pytest.mark.parametrize('raised', [False, True])
def test_asuma_rechecks_the_other_half_of_the_arc_behind_attack_button(case, raised):
    battle = SquadBattle(130, phase=3)
    upper = attack_button_arc(case == 'lower_only', raised=raised)
    for t in (4, 5.3, 6.9, 7.2):
        assert battle.step(upper, t, (433, 16)) is None
    lower = attack_button_arc(case != 'upper_only', case=case, raised=raised)
    damage = {'progress': (433, 51), 'unknown': None}.get(case, (433, 16))
    move = battle.step(lower, 10.5 if case == 'gap' else 8.4, damage)
    if case is None:
        assert battle.damage_watch.active and move
        assert move[0] < 328 and move[1] < 826 and move[2] <= 1050
        assert battle.step(lower, 9.5, damage) is None
    else:
        assert move is None


@pytest.mark.parametrize('case', ['teammate', 'upper', 'bright', 'no_dark_ring', 'other_side', 'other_row'])
def test_asuma_ignores_the_dim_lower_glint_on_a_left_teammate(case):
    from naruto_team_raid.shinobi_war.battle import asuma_recovery, asuma_short_return, war_feet
    f = Frame(screen())
    x, y = f.feet = (1300 if case == 'other_side' else 94, 505 if case == 'other_row' else 589)
    if case != 'no_dark_ring':
        cv2.ellipse(f.hsv, (x, y), (84, 28), 0, 0, 360, (103, 160, 165), 6)
    f.hsv[y+24:y+30, x-21:x+21] = (93, 142, 231 if case == 'bright' else 209)
    if case == 'upper':
        f.hsv[y-30:y-24, x-21:x+21] = (92, 156, 211)
    assert war_feet(f) == f.feet
    for move in [asuma_recovery(f, None, low=True)[1], asuma_short_return(f)]:
        if case == 'teammate':
            assert move is None
        else:
            assert move and (move[0] - 328) * (724 - x) > 0


def dim_asuma_wall(case=None):
    f = Frame(screen())
    f.feet = None
    f.bgr[749:757, 269:810] = (21, 111, 242)
    for row, width in ((386, 189), (433, 66), (480, 18)):
        f.bgr[row+27:row+34, 32:32+width] = (18, 83, 224)
    for x in ([420, 785] if case == 'two_targets' else [720 if case == 'near' else 420]):
        if case != 'rim':
            cv2.ellipse(f.hsv, (x, 618), (94, 38), 0, 0, 360, (4, 169, 190), -1)
        if case != 'core':
            hue = (20, 129, 209 if case == 'dark' else 220)
            cv2.ellipse(f.hsv, (x, 618), (63, 25), 0, 0, 360, hue, -1)
    if case == 'side':
        f.hsv[565:670, 455:545] = 0
    hue = (109 if case == 'teammate' else 92, 125, 208 if case == 'faint' else 241)
    start, end = (0 if case == 'lower' else -56), (0 if case == 'upper' else 56)
    cv2.ellipse(f.hsv, (1306, 620), (84, 28), 0, start, end, hue, 8)
    if case == 'second':
        cv2.ellipse(f.hsv, (665, 520), (84, 28), 0, 0, 360, (92, 125, 235), 10)
    if case == 'flash':
        f.impact_flash = True
    return f


@pytest.mark.parametrize('case', [None, 'two_targets', 'near', 'rim', 'core', 'dark', 'side', 'teammate',
                                  'faint', 'upper', 'lower', 'second', 'flash', 'leading'])
def test_asuma_dim_target_needs_a_complete_rim_and_two_bright_arc_ends(case):
    from naruto_team_raid.shinobi_war.battle import asuma_wall_return
    f = dim_asuma_wall(case)
    move = asuma_wall_return(f, low=case != 'leading')
    if case:
        assert move is None
    else:
        assert move and move[0] < 328 and abs(move[1] - 826) < 20
        battle = SquadBattle(130, phase=3)
        for t in (4, 5.3, 6.9):
            assert battle.step(f, t, (480, 18)) is None
        assert battle.step(f, 7.2, (480, 18)) == move
        assert battle.step(f, 8.4, (480, 18)) is None


def support_at_wall(x=1310, y=612, *, joystick=False, green=111, missing=None):
    f = Frame(screen())
    f.feet = None
    if missing != 'health':
        f.bgr[749:757, 269:810] = (21, green, 242)
    for row, width in ((386, 189), (433, 29), (480, 12)):
        f.bgr[row+27:row+34, 32:32+width] = (18, 83, 224)
    hue = 109 if missing == 'teammate' else 92
    start, end = (8, 80) if missing == 'fallen' else (-83, 14)
    cv2.ellipse(f.hsv, (x, y), (84, 28), 0, start, end, (hue, 125, 242), 8)
    if missing == 'filled':
        f.hsv[y-16:y+14, x-20:x+56] = (91, 109, 224)
    if missing == 'second':
        cv2.ellipse(f.hsv, (678, 569), (84, 28), 0, 0, 360, (91, 155, 232), 12)
    if missing == 'flash':
        f.impact_flash = True
    target = (307, 661) if joystick else (112, 631)
    if missing == 'row':
        target = target[0], 512
    if missing == 'near':
        target = 731, 630
    if missing != 'rim':
        cv2.ellipse(f.hsv, target, (94, 39), 0, 0, 360, (4, 178, 191), 11 if joystick else -1)
    if missing != 'core':
        cv2.ellipse(f.hsv, target, (23 if joystick else 54, 21), 0, 0, 360, (17, 145, 253), -1)
    return f


@pytest.mark.parametrize('x,y', [(1288, 598), (1300, 616), (1310, 612), (1322, 620)])
@pytest.mark.parametrize('joystick', [False, True])
def test_asuma_recovers_from_skill_buttons_when_low_share_and_far_target_agree(x, y, joystick):
    b = SquadBattle(130, phase=3)
    f = support_at_wall(x, y, joystick=joystick)
    for t in (4, 5.3, 6.9):
        assert b.step(f, t, (433, 29)) is None
    dx, dy, ms = b.step(f, 7.2, (433, 29))
    assert b.damage_watch.active and dx < 328 and dy >= 826 and ms <= 1050
    assert b.step(f, 8.4, (433, 29)) is None


@pytest.mark.parametrize('case', ['fallen', 'filled', 'teammate', 'flash', 'second', 'rim', 'core', 'row', 'near'])
@pytest.mark.parametrize('joystick', [False, True])
def test_asuma_requires_own_arc_and_an_independent_enemy_ring(case, joystick):
    from naruto_team_raid.shinobi_war.battle import asuma_wall_return
    f = support_at_wall(joystick=joystick, missing=case)
    assert asuma_wall_return(f, low=True) is None


@pytest.mark.parametrize('case', [None, 'gap', 'health', 'progress', 'second', 'fallen', 'rim', 'joystick',
                                  'other_rank', 'teammate', 'core', 'unknown', 'arrow', 'partial'])
def test_asuma_first_place_needs_a_stalled_health_bar_and_an_uncovered_target(case, monkeypatch):
    b = SquadBattle(130, phase=3)
    if case == 'arrow':
        monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda _: 'right')
    for t in (4, 6, 8, 10, 11.5, 12):
        if case == 'gap' and t == 10:
            continue
        f = support_at_wall(joystick=case == 'joystick', green=68 if case == 'progress' and t > 9 else 111,
                            missing=case)
        damage = {'unknown': None, 'other_rank': (433, 189), 'partial': (386, 170)}.get(case, (386, 189))
        action = b.step(f, t, damage)
        if case == 'arrow':
            assert not action or action[0] > 328
        elif t == 12 and case is None:
            assert action and action[0] < 328 and not b.damage_watch.active
        else:
            assert action is None


def portrait_lane(x=1036, y=522, case=None):
    f = Frame(screen())
    f.feet = None
    if case != 'missing':
        hue = 111 if case == 'ally' else 92
        cv2.ellipse(f.hsv, (x, y), (81, 26), 0, 0, 360, (hue, 145, 238), 11)
    for cx in ([775, 458] if case == 'two' else [775]):
        if case != 'upper':
            f.hsv[627:642, cx-38:cx+38] = (3, 165, 193)
        if case != 'lower':
            f.hsv[686:695, cx-24:cx+24] = (3, 165, 193)
        if case != 'core':
            f.hsv[642:686, cx-38:cx+38] = (17, 148, 239)
    if case == 'fire':
        f.hsv[626:697, 680:819] = (4, 168, 203)
    if case == 'flash':
        f.impact_flash = True
    return f


@pytest.mark.parametrize('width', [0, 12, 189])
def test_asuma_portrait_lane_is_checked_after_stalling_but_not_while_leading(width):
    fight = SquadBattle(130, phase=3)
    f = portrait_lane()
    row = 386 if width == 189 else 480
    for t in (5, 6.2):
        assert fight.step(f, t, (row, width)) is None
    step = fight.step(f, 13.5, (row, width))
    if width == 189:
        assert step is None
    else:
        assert step and step[0] < 328 and step[1] > 990


@pytest.mark.parametrize('x', [1036, 976, 568])
def test_asuma_corrects_lane_on_first_clear_frame_after_zero_damage_return(x):
    fight = SquadBattle(130, phase=3)
    for t in (36, 37.2):
        assert fight.step(Frame(screen()), t, (480, 0)) is None
    step = fight.step(portrait_lane(1310, 526, 'core'), 39.65, (480, 0))
    assert step and step[0] < 120 and abs(step[1] - 826) < 15
    dx, dy, ms = fight.step(portrait_lane(x), 41.32, (480, 0))
    assert (dx - 328) * (775 - x) > 0 and dy > 990 and 480 <= ms <= 765
    assert fight.step(portrait_lane(x), 43.2, (480, 0)) is None


@pytest.mark.parametrize('case', ['core', 'upper', 'lower', 'fire', 'two', 'missing', 'ally', 'flash',
                                  'same_lane', 'hit', 'unknown', 'too_soon', 'arrow', 'gap'])
def test_asuma_early_lane_correction_needs_visible_rings_and_unbroken_zero(case, monkeypatch):
    fight = SquadBattle(130, phase=3)
    for t in (36, 37.2, 39.65):
        fight.step(portrait_lane(1310, 526, 'core'), t, (480, 0))
    assert fight.last_move == 39.65
    if case == 'gap':
        assert fight.step(Frame(screen()), 40.7, None) is None
    if case == 'arrow':
        monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda f: 'right')
    frame = portrait_lane(y=635 if case == 'same_lane' else 522, case=case)
    damage = {'hit': (480, 7), 'unknown': None}.get(case, (480, 0))
    assert fight.step(frame, 40.6 if case == 'too_soon' else 41.32, damage) is None


def support_buttons(x=1312, y=526, target=(1214, 642), case=None):
    f = Frame(screen())
    f.feet = None
    for row, width in ((386, 189), (433, 29), (480, 12)):
        f.bgr[row+27:row+34, 32:32+width] = (18, 83, 224)
    hue = 110 if case == 'ally' else 92
    cv2.ellipse(f.hsv, (x, y), (81, 26), 0, 0, 360, (hue, 140, 238), 12)
    cv2.circle(f.hsv, (1293, 487), 64, (0, 0, 0), -1)
    f.hsv[y+6:y+40, x-64:x+64] = 0
    if case == 'other':
        cv2.ellipse(f.hsv, (609, 530), (81, 26), 0, 0, 360, (92, 125, 235), 13)
    if case == 'left':
        f.hsv[455:576, :x-42] = 0
    if case == 'right':
        f.hsv[455:576, x+42:] = 0
    if case == 'flash':
        f.impact_flash = True
    if case == 'filled':
        f.hsv[y-21:y+19, x-33:x+54] = (92, 125, 235)
    if case != 'red':
        cv2.ellipse(f.hsv, target, (93, 33), 0, 0, 360, (3, 192, 182), -1)
    if case != 'core':
        cv2.ellipse(f.hsv, target, (51, 21), 0, 0, 360, (16, 143, 245), -1)
    f.hsv[566:, 1200:] = 0
    if case == 'flame':
        f.hsv[605:675, 1050:1200] = (4, 141, 230)
    return f


@pytest.mark.parametrize('x,y,target', [(1312, 526, (1214, 642)), (1314, 535, (1212, 644)),
                                        (1300, 529, (1211, 636)), (1306, 508, (1216, 639)),
                                        (1320, 538, (1210, 651))])
def test_asuma_short_diagonal_reaches_the_nearby_lower_lane(x, y, target):
    b = SquadBattle(130, phase=3)
    f = support_buttons(x, y, target)
    for t in (4, 5.3, 6.9):
        assert b.step(f, t, (433, 29)) is None
    dx, dy, ms = b.step(f, 7.2, (433, 29))
    assert b.damage_watch.active and 185 <= dx < 328 and dy > 1000 and 360 <= ms <= 620
    assert b.step(f, 8.4, (433, 29)) is None


@pytest.mark.parametrize('case', ['left', 'right', 'ally', 'filled', 'flash', 'red', 'core', 'flame',
                                  'other', 'elsewhere', 'aligned', 'far'])
def test_asuma_near_button_adjustment_requires_two_separate_rings(case):
    from naruto_team_raid.shinobi_war.battle import _support_below_buttons
    target = {'aligned': (1214, 584), 'far': (1060, 646)}.get(case, (1214, 642))
    feet = (250, 520) if case == 'elsewhere' else None
    assert _support_below_buttons(support_buttons(target=target, case=case), feet) is None


def hidden_wall(x=1312, case=None):
    f = support_buttons(x=x, case=case)
    f.hsv[566:, 1040:] = 0
    if case == 'near':
        f.hsv[622:657, 1100:1160] = (4, 145, 163)
    return f


def test_asuma_rechecks_a_stationary_wall_ring_under_the_ultimate_when_low():
    fight = SquadBattle(130, phase=3)
    for t in (23, 24.4, 25.6, 26.5):
        assert fight.step(hidden_wall(), t, (480, 12)) is None
    dx, dy, ms = fight.step(hidden_wall(1310), 27.7, (480, 12))
    assert fight.damage_watch.active and dx < 100 and 785 < dy < 865 and 695 <= ms <= 975
    assert fight.step(hidden_wall(), 29, (480, 12)) is None


@pytest.mark.parametrize('case', ['left', 'right', 'ally', 'filled', 'flash', 'near', 'other',
                                  'missing', 'progress', 'late', 'zero', 'arrow', 'shifted', 'once'])
def test_asuma_cannot_use_a_stale_or_ambiguous_ring_under_the_ultimate(case, monkeypatch):
    fight = SquadBattle(130, phase=3)
    damage = (480, 0 if case == 'zero' else 12)
    for t in (23, 24.4, 25.6):
        assert fight.step(hidden_wall(), t, damage) is None
    first = Frame(screen()) if case == 'once' else hidden_wall()
    assert fight.step(first, 26.5, damage) is None
    if case == 'arrow':
        monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda f: 'right')
    last = hidden_wall(1278 if case == 'shifted' else 1312, case)
    assert fight.step(last, 30 if case == 'late' else 27.7,
                      {'missing': None, 'progress': (480, 23)}.get(case, damage)) is None


def asuma_dust_frame(case=None):
    f = Frame(screen())
    cv2.ellipse(f.hsv, (304, 568), (84, 28), 0, 0, 360, (92, 128, 234), 12)
    for x in ([528, 784] if case == 'two' else [528]):
        if case != 'dust':
            f.hsv[625:650, x-105:x+105] = (17, 23, 226)
        if case != 'left':
            f.hsv[650:679, x-103:x-72] = (4, 148, 196)
        if case != 'right':
            f.hsv[650:679, x+72:x+103] = (4, 148, 196)
        if case != 'core':
            f.hsv[650:670, x-72:x+72] = (19, 118, 235)
    if case == 'fire':
        f.hsv[626:685, 411:651] = (16, 188, 242)
    if case == 'flash':
        f.impact_flash = True
    return f


def test_asuma_after_knockback_aims_below_dust_instead_of_up_towards_center():
    fight = SquadBattle(130, phase=3)
    fight.last_move = 1.4
    for t in (2.5, 4):
        assert fight.step(Frame(screen()), t, (386, 0)) is None
    dx, dy, ms = fight.step(asuma_dust_frame(), 5.6, (386, 0))
    assert 480 <= dx <= 550 and dy >= 958 and 415 < ms < 636
    assert fight.step(asuma_dust_frame(), 6.8, (386, 0)) is None


@pytest.mark.parametrize('case', ['left', 'right', 'core', 'dust', 'fire', 'two', 'flash', 'far', 'same_row'])
def test_asuma_dust_requires_unique_half_ring_below_own_feet(case):
    from naruto_team_raid.shinobi_war.battle import _asuma_dust_step
    feet = {'far': (912, 565), 'same_row': (299, 644)}.get(case, (304, 568))
    assert _asuma_dust_step(asuma_dust_frame(case), feet) is None


def dim_button_frame(x=1312, *, bright=False, case=None):
    f = Frame(screen())
    f.feet = None
    hue = 112 if case == 'ally' else 92
    cv2.ellipse(f.hsv, (x, 562), (84, 28), 0, 0, 360, (hue, 128, 173), 11)
    f.hsv[525:590, x-43:x+39] = 0
    if bright:
        f.hsv[571:604, x-95:x-48, 2] = 231
    if case == 'near':
        f.hsv[543:576, 1108:1169] = (4, 141, 230)
    if case == 'other':
        cv2.ellipse(f.hsv, (608, 514), (84, 28), 0, 0, 360, (92, 128, 173), 11)
    if case == 'filled':
        f.hsv[538:587, x+19:x+65] = (92, 128, 173)
    if case == 'flash':
        f.impact_flash = True
    return f


@pytest.mark.parametrize('case', [None, 'flat', 'rebound', 'missing', 'first', 'ally', 'near', 'other',
                                  'filled', 'flash', 'late', 'dark', 'shifted', 'once', 'arrow'])
def test_asuma_uses_falling_second_row_only_with_two_stable_arcs(case, monkeypatch):
    fight = SquadBattle(130, phase=3)
    assert fight.step(Frame(screen()), 6, (433, 145)) is None
    first = Frame(screen()) if case == 'once' else dim_button_frame()
    assert fight.step(first, 14, (433, 106)) is None
    last = dim_button_frame(1282 if case == 'shifted' else 1310, bright=case != 'dark', case=case)
    damage = {'flat': (433, 106), 'rebound': (433, 120), 'missing': None,
              'first': (386, 101)}.get(case, (433, 101))
    if case == 'arrow':
        monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda f: 'right')
    move = fight.step(last, 17.5 if case == 'late' else 15.2, damage)
    assert not fight.damage_watch.active
    if case is None:
        dx, dy, ms = move
        assert dx < 100 and 765 <= dy <= 805 and 800 < ms < 1000
        assert fight.step(last, 16.3, (433, 93)) is None
    else:
        assert move is None


def test_asuma_near_skill_buttons_does_not_chase_from_occlusion_without_low_damage():
    from naruto_team_raid.shinobi_war.battle import asuma_recovery
    f = support_buttons()
    assert asuma_recovery(f, None, low=False) == (None, None)


def fading_last_row(width=1, *, first=189, second=129):
    f = Frame(screen())
    f.attack_button = True
    for y, size in ((386, first), (433, second), (480, width)):
        f.bgr[y+25:y+34, 32:32+size] = (18, 83, 224)
    return f


def asuma_arrow(side=None, *, width=16, offset=0):
    f = fading_last_row(width)
    if side:
        points = np.array([(1230, 376), (1288, 412), (1230, 449), (1243, 412)])
        if side == 'left':
            points[:, 0] = 1331 - points[:, 0]
        cv2.fillPoly(f.bgr, [points + (0, offset)], (18, 111, 247))
    return f


@pytest.mark.parametrize('side,x', [('left', 52), ('right', 603)])
def test_asuma_low_share_rechecks_blinking_arrows_while_teammates_deal_damage(side, x):
    fight = SquadBattle(130, phase=3)
    assert fight.step(asuma_arrow(width=22), 25, (480, 22)) is None
    assert fight.step(asuma_arrow(width=19), 27.4, (480, 19)) is None
    assert fight.step(asuma_arrow(), 29.4, (480, 16)) is None
    first = asuma_arrow(side)
    first.bgr[749:757, 269:810] = (21, 82, 241)
    assert fight.step(first, 30.4, (480, 16)) is None
    gap = asuma_arrow(width=15)
    gap.bgr[749:757, 269:810] = (21, 93, 241)
    assert fight.step(gap, 31.4, (480, 15)) is None
    assert fight.step(asuma_arrow(side), 32.4, (480, 16)) == (x, 849, 920)
    assert fight.step(asuma_arrow(side), 33.5, (480, 16)) is None
    assert fight.step(asuma_arrow(side), 34.5, (480, 16)) is None


@pytest.mark.parametrize('case', [
    'missing', 'gain', 'high', 'zero', 'flash', 'opposite', 'both', 'dark', 'shift', 'late',
    'cooldown', 'other_phase', 'short', 'near', 'second', 'extra_gap', 'inactive', 'charge',
])
def test_asuma_blink_needs_continuous_low_personal_damage_and_one_clear_gap(case):
    fight = SquadBattle(130, phase=2 if case == 'other_phase' else 3)
    width = 44 if case == 'high' else 16
    damage = (480, width)
    start = 29 if case == 'short' else 25
    if case == 'cooldown':
        fight.last_move = 27.6
    assert fight.step(asuma_arrow(width=width), start, damage) is None
    assert fight.step(asuma_arrow(width=width), 29.4, damage) is None
    assert fight.step(asuma_arrow('right', width=width), 30.4, damage) is None
    gap = asuma_arrow(width=width)
    if case == 'flash':
        gap.impact_flash = True
    if case == 'inactive':
        gap.attack_button = False
    if case in ('both', 'dark'):
        other = asuma_arrow('left')
        if case == 'dark':
            other.bgr[355:466, 15:129] = other.bgr[355:466, 15:129] * .4
        else:
            gap = asuma_arrow('right')
        gap.bgr[355:466, 15:129] = other.bgr[355:466, 15:129]
    middle = {'missing': None, 'gain': (480, 18), 'second': (433, 16), 'zero': (480, 0)}.get(case, damage)
    assert fight.step(gap, 31.4, middle) is None
    if case == 'extra_gap':
        assert fight.step(asuma_arrow(), 31.9, damage) is None
    if case == 'charge':
        warning = Frame(asuma_arrow().bgr | screen('war_charge'))
        warning.attack_button = True
        assert fight.step(warning, 31.9, damage) == 'wait'
    last = asuma_arrow('left' if case == 'opposite' else 'right', width=width,
                       offset=9 if case == 'shift' else 0)
    if case == 'near':
        cv2.ellipse(last.bgr, (1120, 534), (84, 28), 0, 0, 360, (255, 237, 81), 10)
    assert fight.step(last, 33.5 if case == 'late' else 32.4, damage) is None


@pytest.mark.parametrize('edge', [(1312, 532), (105, 615)])
@pytest.mark.parametrize('missing', [0, 1, 2])
def test_asuma_short_bar_gap_checks_current_wall_once(monkeypatch, edge, missing):
    from naruto_team_raid.shinobi_war import battle

    b = SquadBattle(130, phase=3)
    for t, w in ((6, 4), (7.1, 2)):
        assert b.step(fading_last_row(w), t, (480, w)) is None
    assert b.step(fading_last_row(), 8.2, None) is None
    monkeypatch.setattr(battle, 'war_feet', lambda _: edge)
    dx, _, ms = b.step(fading_last_row(missing), 10.8, None)
    assert (dx - 328) * (edge[0] - 720) < 0 and 360 <= ms <= 1050
    assert b.hit and b.zeroes == 0 and b.last_width == 2
    assert not b.damage_watch.active and b.damage_watch.share is None
    assert b.step(fading_last_row(), 11.2, None) is None
    assert b.step(fading_last_row(), 15.5, None) is None
    assert b.last_move == 10.8


@pytest.mark.parametrize('case', ['single', 'brief', 'late', 'first', 'second', 'normal', 'broken', 'rank',
                                  'other', 'no_attack', 'flash', 'near', 'off', 'middle', 'blur', 'arrow',
                                  'clock', 'recovered', 'zero', 'up', 'down'])
def test_asuma_does_not_treat_missing_damage_as_a_hit_or_a_turn(monkeypatch, case):
    from naruto_team_raid.shinobi_war import battle

    b = SquadBattle(130, phase=2 if case == 'other' else 3)
    first = (480, 25 if case == 'normal' else 4)
    assert b.step(fading_last_row(first[1]), 6, first) is None
    if case != 'single':
        rank = 433 if case == 'rank' else 480
        width = 25 if case == 'normal' else 2
        assert b.step(fading_last_row(width), 7.1, (rank, width)) is None
    if case in ('recovered', 'zero'):
        width = 10 if case == 'recovered' else 0
        assert b.step(fading_last_row(width), 8.3, (480, width)) is None
    f = fading_last_row(12 if case == 'blur' else 1, first=165 if case == 'first' else 189,
                        second=0 if case == 'second' else 129)
    if case == 'broken':
        f.bgr[506:514, 104:117] = (18, 83, 224)
    if case == 'flash':
        f.impact_flash = True
    if case == 'no_attack':
        f.attack_button = False
    if case == 'arrow':
        monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda _: 'right')
    if case == 'near':
        monkeypatch.setattr(battle, '_support_target', lambda _: (1150, 565))
    feet = {'off': None, 'middle': (880, 510), 'up': (1310, 405), 'down': (1310, 695)}.get(case, (1310, 532))
    monkeypatch.setattr(battle, 'war_feet', lambda _: feet)
    t = {'late': 11.7, 'brief': 8.9, 'clock': 6.9}.get(case, 10.7)
    assert b.step(f, t, None) is None
    assert b.zeroes == 0 and b.last_move is None and b.damage_watch.share is None


def smoke_wall(x=1120, *, false_ring=True, teammate=False):
    f = gold_scene()
    if false_ring:
        # 排行遮住闪光的中央，最亮的部分反而绕着一条暗缝。
        f.feet = 189, 502
        f.hsv[465:540, 100:278] = (0, 12, 249)
        f.hsv[490:514, 143:235] = (90, 50, 108)
        f.hsv[519:532, 160:231] = (92, 130, 241)
    if x is not None:
        ring = np.zeros((810, 1440), np.uint8)
        cv2.ellipse(ring, (x, 490), (84, 28), 0, 0, 360, 1, 10)
        f.hsv[ring > 0] = (103, 100, 169)
        for dx, dy in ((-75, 0), (75, 0), (0, -28), (0, 28)):
            half = 16 if dx else 5
            area = np.s_[490+dy-11:490+dy+12, x+dx-half:x+dx+half+1]
            f.hsv[area][ring[area] > 0] = (110 if teammate else 92, 125, 244)
    return f


@pytest.mark.parametrize('x', [286, 313, 1118, 1166])
@pytest.mark.parametrize('width', [0, 24])
def test_brothers_recheck_both_sides_of_the_ring_after_smoke(x, width):
    fight = SquadBattle(130, phase=3)
    f = smoke_wall(x, false_ring=x > 720)
    for now in (4, 5, 12):
        assert fight.step(f, now, (433, width)) is None
    assert fight.wall_ring and abs(fight.wall_ring[1][0] - x) <= 3
    move = fight.step(smoke_wall(x + 5, false_ring=False), 13.5, (433, width))
    assert (move[0] - 328) * (x - 720) < 0 and move[1] > 826 and 500 < move[2] < 800
    assert fight.step(f, 15, (433, width)) is None


@pytest.mark.parametrize('reason', ['flash_only', 'teammate', 'middle', 'missing_side', 'solid', 'new_side',
                                    'progress', 'gap', 'unknown', 'strong', 'fireball', 'arrow'])
def test_brothers_smoke_needs_two_current_unambiguous_observations(reason, monkeypatch):
    fight = SquadBattle(130, phase=3)
    for t in (4, 5, 12):
        assert fight.step(smoke_wall(), t, (433, 24)) is None
    assert fight.wall_ring
    x = {'middle': 840, 'new_side': 301, 'flash_only': None}.get(reason, 1120)
    current = smoke_wall(x, false_ring=reason != 'new_side', teammate=reason == 'teammate')
    if reason == 'missing_side':
        current.hsv[450:530, 1160:1240] = 0
    elif reason == 'solid':
        current.hsv[482:499, 1090:1150] = (93, 132, 243)
    elif reason == 'strong':
        current = gold_scene((690, 540))
    elif reason == 'fireball':
        monkeypatch.setattr(current, 'has', lambda name, *_: name == 'war_fireball')
    elif reason == 'arrow':
        monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda _: 'right')
    damage = {'progress': (433, 28), 'unknown': None}.get(reason, (433, 24))
    assert fight.step(current, 16 if reason == 'gap' else 13.6, damage) is None


def test_brothers_white_effect_does_not_supply_the_origin_for_a_visible_boss():
    frame = smoke_wall(None)
    visible = gold_scene(target=(890, 535))
    frame.hsv[:, 600:] = visible.hsv[:, 600:]
    assert brothers_recovery(frame) is None
    assert brothers_recovery(gold_scene((211, 490), (890, 535)))[0] > 328


def test_brothers_banner_delays_opening_without_repeating_the_move():
    frame = gold_scene()
    frame.hsv[325:380, 290:1110] = (15, 200, 233)
    frame.hsv[380:409, 290:1110] = (0, 10, 245)
    fight = SquadBattle(130, phase=3)
    assert fight.step(frame, 1.53, None) == 'wait'
    assert fight.step(frame, 1.9, (480, 0)) == 'wait'
    assert fight.step(gold_scene(), 2.3, (480, 0)) == (602, 806, 860)
    assert fight.step(gold_scene(), 3.6, (480, 0)) is None
    assert SquadBattle(130, phase=3).step(frame, 1.53, (433, 46)) is None


def test_brothers_knockdown_holds_blind_swipes_and_rechecks_after_getting_up():
    fight = SquadBattle(130, phase=3)
    assert fight.step(gold_scene(), 1.53, None) == (602, 806, 860)
    hidden = gold_scene(fire=True)
    assert fight.step(hidden, 7.88, (480, 0)) == 'wait'
    for t in (9, 11.53):
        assert fight.step(hidden, t, (480, 0)) is None
    assert fight.last_move == 1.53 and fight.retries == 0
    clear = gold_scene((422, 532), (1130, 455))
    x, y, ms = fight.step(clear, 13.73, (480, 0))
    assert x > 328 and y < 800 and 800 < ms <= 1050
    assert fight.step(clear, 15.5, (480, 0)) is None
    assert fight.step(clear, 16.2, (480, 31)) is None


@pytest.mark.parametrize('case', ['fresh', 'hidden', 'unknown', 'hit', 'too_soon', 'stale'])
def test_brothers_only_shortens_cooldown_after_fire_with_current_evidence(case):
    fight = SquadBattle(130, phase=3)
    fight.last_move = 8
    assert fight.step(gold_scene(fire=True), 8.8, (480, 0)) == 'wait'
    frame = gold_scene(None if case == 'hidden' else (995, 449), (395, 583))
    damage = {'unknown': None, 'hit': (480, 30)}.get(case, (480, 0))
    if case == 'stale':
        fight.last_move = 13
    when = {'stale': 15, 'too_soon': 9.3}.get(case, 10.25)
    move = fight.step(frame, when, damage)
    if case == 'fresh':
        assert move[0] < 328 and move[1] > 826
    else:
        assert move is None


@pytest.mark.parametrize('missing', ['hair', 'robe', 'fan', 'white', 'button', 'gold', 'own'])
def test_gold_recovery_requires_own_feet_and_unambiguous_boss(missing):
    target = (1150, 570) if missing == 'button' else (975, 454)
    assert brothers_recovery(gold_scene((410, 527), target, missing=missing)) is None


def test_brothers_recovery_respects_arrow_and_melee_range(monkeypatch):
    assert brothers_recovery(gold_scene((471, 543), (560, 545))) == 'attack'
    monkeypatch.setattr('naruto_team_raid.shinobi_war.battle.enemy_side', lambda _: 'left')
    assert brothers_recovery(gold_scene((411, 525), (1080, 470))) is None


def test_ground_flames_require_safe_lane_and_do_not_use_screen_flash():
    # 脚圈中央已经被火光填满时不能据此选路。火在脚边且脚圈清晰时才尝试避让。
    assert brothers_recovery(gold_scene((415, 532), fire=True)) == 'blocked'
    frame = gold_scene((415, 532))
    frame.hsv[505:560, 456:554] = (22, 221, 247)
    move = brothers_recovery(frame)
    assert move[0] == 328 and move[1] < 826
    frame.hsv[381:435, 371:465] = (22, 230, 246)
    assert brothers_recovery(frame)[1] > 826
    frame.hsv[640:690, 371:465] = (22, 230, 246)
    assert brothers_recovery(frame) == 'blocked'
    frame.hsv[300:730] = (22, 230, 246)
    assert brothers_recovery(frame) is None


def test_brothers_low_share_rechecks_gold_even_after_early_hit():
    fight = SquadBattle(130, phase=3)
    frame = gold_scene((519, 565), (1060, 453))
    for row, width in ((386, 189), (433, 130), (480, 40)):
        frame.bgr[row+27:row+34, 32:32+width] = (18, 83, 224)
    assert fight.step(frame, 6, (480, 40)) is None
    assert fight.step(frame, 8.9, (480, 40)) is None
    move = fight.step(frame, 9.5, (480, 40))
    assert fight.damage_watch.active and move[0] > 328 and move[1] < 826
    assert fight.step(frame, 11, (480, 40)) is None


def gold_by_skill_button(case=None, *, short_upper=False):
    f = gold_scene(target=(1060, 536) if case == 'near' else None,
                   missing='gold' if case == 'silver' else None, fire=case == 'fire')
    f.attack_button = case != 'no_button'
    f.impact_flash = case == 'flash'
    x = 1118 if case != 'middle' else 814
    ring = np.zeros(f.hsv.shape[:2], np.uint8)
    cv2.ellipse(ring, (x, 538), (84, 28), 0, 0, 360, 1, 10)
    ring[546:, x-49:x+50] = 0
    f.hsv[ring > 0] = (102, 110, 172)
    if case != 'ally':
        # 上弧被脚挡住时，左侧转角仍可见上下两段。
        parts = ((np.s_[497:521, x-9:x+9], np.s_[509:568, x-98:x-57]) if short_upper else
                 (np.s_[497:521, x-18:x+18], np.s_[528:552, x-98:x-57]))
        for part in parts:
            f.hsv[part][ring[part] > 0] = (92, 136, 242)
    if case == 'weak_left':
        f.hsv[539:570, x-98:x-57] = (102, 110, 172)
    if case == 'no_top':
        f.hsv[497:521, x-17:x+18] = (102, 110, 172)
    if case == 'filled':
        f.hsv[531:545, x-37:x+38] = (92, 136, 242)
    if case == 'another':
        cv2.ellipse(f.hsv, (619, 571), (84, 28), 0, 0, 360, (91, 143, 246), 10)
    if case == 'other_feet':
        f.feet = (457, 554)
    for start in ([264, 1015] if case == 'both' else [264]):
        if case != 'no_hits':
            cv2.putText(f.hsv, '32' if case == 'few' else '31695', (start, 192),
                        cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 0, 242), 3)
    for row, width in ((386, 189), (433, 130), (480, 38)):
        f.bgr[row+27:row+34, 32:32+width] = (18, 83, 224)
    return f


@pytest.mark.parametrize('short_upper', [False, True])
def test_gold_returns_from_button_when_damage_stalls_and_hits_are_across_field(short_upper):
    fight = SquadBattle(130, phase=3)
    f = gold_by_skill_button(short_upper=short_upper)
    for now in (5, 7, 8.2):
        assert fight.step(f, now, (480, 38)) is None
    dx, dy, ms = fight.step(f, 10.5, (480, 38))
    assert dx < 110 and 795 <= dy <= 856 and 500 < ms < 820
    assert fight.step(f, 11.8, (480, 38)) is None


@pytest.mark.parametrize('case', ['near', 'silver', 'fire', 'no_button', 'flash', 'middle', 'ally',
                                  'filled', 'another', 'other_feet', 'both', 'no_hits', 'few', 'arrow',
                                  'puppets', 'not_low', 'after_fire'])
@pytest.mark.parametrize('short_upper', [False, True])
def test_gold_button_does_not_override_uncertain_or_conflicting_evidence(case, monkeypatch, short_upper):
    f = gold_by_skill_button(case, short_upper=short_upper)
    if case == 'arrow':
        monkeypatch.setattr('naruto_team_raid.shinobi_war.battle.enemy_side', lambda _: 'right')
    elif case == 'puppets':
        monkeypatch.setattr(f, 'has', lambda name, *_: name == 'war_puppet_hint')
    move = brothers_recovery(f, low_share=case != 'not_low', after_fire=case == 'after_fire')
    assert move in (None, 'blocked', 'attack')


@pytest.mark.parametrize('case', ['weak_left', 'no_top'])
def test_gold_short_upper_arc_needs_the_full_left_bend(case):
    assert brothers_recovery(gold_by_skill_button(case, short_upper=True), low_share=True) is None


@pytest.mark.parametrize('gold,hit', [(True, False), (True, True), (False, False), (False, True)])
def test_brothers_cannot_guess_a_direction_after_losing_the_player(gold, hit):
    fight = SquadBattle(130, phase=3)
    f = gold_scene(missing=None if gold else 'gold')
    damage = (433, 49 if hit else 0)
    fight.step(f, 4, damage)
    if gold:
        assert fight.step(gold_scene(fire=True), 6, damage) == ('wait' if not hit else None)
    for t in (10, 12, 13, 18, 25):
        assert fight.step(f, t, damage) is None
    assert fight.last_move is None and fight.retries == 0
    ally = gold_scene((1180, 534), missing='own')
    assert fight.step(ally, 26, damage) is None
    center = gold_scene((540, 530))
    assert fight.step(center, 27, damage) is None
    edge = gold_scene((1180, 534))
    assert fight.step(edge, 28, damage)[0] < 328


def upper_gold_scene(px=1073, x=766, *, missing=None, hint=False, green=96):
    labels = ['ginkaku' if missing == 'gold' else 'kinkaku']
    if hint:
        labels.append('war_puppet_hint')
    f = Frame(screen(*labels))
    f.feet = None
    for row, width in ((386, 189), (433, 20), (480, 12)):
        f.bgr[row+27:row+34, 32:32+width] = (18, 83, 224)
    if missing != 'bar':
        f.bgr[749:757, 269:810] = (22, green, 243)
    if missing != 'hidden':
        hue = 110 if missing == 'teammate' else 92
        cv2.ellipse(f.hsv, (px, 524), (84, 28), 0, 0, 360, (hue, 140, 244), 10)
    for cx in ([x, 361] if missing == 'two' else [x]):
        if missing != 'hair':
            f.hsv[88:125, cx-27:cx+26] = (23, 102, 228)
        if missing != 'vest':
            f.hsv[133:179, cx-34:cx+32] = (8, 21, 238)
        if missing != 'belt':
            f.hsv[187:235, cx-76:cx+76] = (136, 83, 138)
        if missing != 'left':
            f.hsv[230:313, cx-103:cx-66] = (116, 98, 122)
        if missing != 'right':
            f.hsv[230:313, cx+66:cx+103] = (116, 98, 122)
        if missing == 'joined':
            f.hsv[287:305, cx-88:cx+88] = (116, 98, 122)
    return f


@pytest.mark.parametrize('px,x', [(1075, 832), (1040, 595), (350, 637), (365, 790)])
def test_upper_gold_needs_low_share_and_visible_flat_boss_bar(px, x):
    fight = SquadBattle(130, phase=3)
    f = upper_gold_scene(px, x)
    for t in (4, 6, 7, 9, 11, 13, 14.5):
        assert fight.step(f, t, (433, 20)) is None
    assert fight.damage_watch.active
    dx, dy, ms = fight.step(f, 15, (433, 20))
    assert (dx - 328) * (x - px) > 0 and dy < 826 and 400 <= ms <= 1050
    assert fight.step(f, 16, (433, 20)) is None


@pytest.mark.parametrize('case', ['hair', 'vest', 'belt', 'left', 'right', 'joined', 'gold', 'hidden',
                                  'teammate', 'two', 'middle', 'near', 'outside', 'arrow', 'flash',
                                  'fire', 'normal_share', 'no_stall'])
def test_upper_gold_rejects_incomplete_or_conflicting_positions(case, monkeypatch):
    px = 841 if case == 'middle' else 1073
    x = {'near': 990, 'outside': 1248}.get(case, 791)
    f = upper_gold_scene(px, x, missing=case)
    if case == 'arrow':
        monkeypatch.setattr('naruto_team_raid.shinobi_war.battle.enemy_side', lambda _: 'right')
    if case == 'flash':
        f.impact_flash = True
    assert brothers_recovery(f, after_fire=case == 'fire', low_share=case != 'normal_share',
                             stalled_boss=case != 'no_stall') is None


@pytest.mark.parametrize('case', ['bar', 'changing', 'hint', 'hint_cleared', 'personal', 'gap', 'rank'])
def test_upper_gold_does_not_pull_away_from_an_elemental_target_or_after_progress(case):
    fight = SquadBattle(130, phase=3)
    for t in (4, 6, 7, 9, 11, 13, 15, 16):
        if case == 'gap' and t == 13:
            continue
        hint = case == 'hint' or case == 'hint_cleared' and t == 13
        green = 124 if case == 'changing' and t >= 13 else 96
        f = upper_gold_scene(missing=case, hint=hint, green=green)
        damage = (386, 189) if case == 'rank' else (433, 23 if case == 'personal' and t >= 13 else 20)
        assert fight.step(f, t, damage) is None
    assert fight.last_move is None


def silver_combo(x=222, player=(1030, 486), *, missing=None):
    f = gold_scene(player, missing=None if missing == 'silver' else 'gold')
    for cx in ([x, 494] if missing == 'two' else [x]):
        if missing != 'hair':
            f.hsv[222:249, cx-22:cx+45] = (111, 22, 198)
        if missing != 'shoulder':
            f.hsv[270:292, cx-46:cx-26] = (9, 51, 223)
        if missing != 'vest':
            f.hsv[270:292, cx+2:cx+23] = (125, 76, 119)
            if missing != 'split':
                f.hsv[304:326, cx-24:cx+24] = (125, 76, 119)
        if missing != 'belt':
            f.hsv[329:355, cx-37:cx+38] = (100, 16, 211)
        if missing != 'numbers':
            for y in (174, 212):
                cv2.putText(f.hsv, '93714', (cx, y), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 242), 4)
    return f


@pytest.mark.parametrize('x,px', [(232, 1012), (335, 938), (919, 391), (1085, 423)])
def test_only_silver_combo_and_stalled_low_share_allow_a_short_horizontal_return(x, px):
    fight = SquadBattle(130, phase=3)
    f = silver_combo(x, (px, 487))
    for row, width in ((386, 189), (433, 22), (480, 11)):
        f.bgr[row+27:row+34, 32:32+width] = (18, 83, 224)
    # 本号先有伤害，连续低占比但未停滞满五秒时不能离开原地。
    for t in (6, 8.3, 9.2, 10.8):
        assert fight.step(f, t, (433, 22)) is None
    assert fight.damage_watch.active
    dx, dy, ms = fight.step(f, 11.4, (433, 22))
    assert (dx - 328) * (x - px) > 0 and dy == 826 and 680 <= ms <= 854
    assert fight.step(f, 12.6, (433, 22)) is None


@pytest.mark.parametrize('case', ['hair', 'shoulder', 'vest', 'split', 'belt', 'numbers', 'silver', 'two',
                                  'near', 'row', 'hidden', 'arrow', 'fire', 'flash', 'normal_share'])
def test_silver_ignores_partial_body_or_unreliable_turns(case, monkeypatch):
    feet = {'near': (533, 495), 'row': (1064, 630), 'hidden': None}.get(case, (995, 507))
    f = silver_combo(player=feet, missing=case)
    if case == 'arrow':
        monkeypatch.setattr('naruto_team_raid.shinobi_war.battle.enemy_side', lambda _: 'right')
    elif case == 'flash':
        f.impact_flash = True
    assert brothers_recovery(f, after_fire=case == 'fire', low_share=case != 'normal_share') is None


def silver_wall(x=1168, *, missing='gold'):
    frame = gold_scene((x, 404), missing=missing)
    for row, width in ((386, 189), (433, 44), (480, 12)):
        frame.bgr[row+27:row+34, 32:32+width] = (18, 83, 224)
    return frame


@pytest.mark.parametrize('x', [1168, 272])
def test_silver_rejoins_inward_after_gourd_and_two_stable_rings(x):
    fight = SquadBattle(130, phase=3)
    f = gold_scene(missing='gold')
    assert fight.step(f, 10, (433, 83)) is None
    notice = Frame(screen('ginkaku', 'war_gourd'))
    assert fight.step(notice, 16.5, (433, 83))[0] == 328
    for t in (19, 21, 23, 25.2):
        assert fight.step(notice, t, (433, 55)) is None
    assert fight.step(f, 26.2, (433, 49)) is None  # 倒地，不能按上次方向右推
    first = silver_wall(x)
    first.hsv[300:460] = 0
    assert fight.step(first, 28, (433, 44)) is None
    assert fight.step(silver_wall(x + 6), 30, (433, 44)) is None
    assert not fight.damage_watch.active
    dx, dy, ms = fight.step(silver_wall(x), 31.1, (433, 44))
    assert fight.damage_watch.active and (dx - 328) * (x - 720) < 0
    assert dy > 826 and 360 <= ms <= 1050 and fight.retries == 0
    assert fight.step(silver_wall(x), 32, (433, 44)) is None


@pytest.mark.parametrize('reason', ['missing', 'flash', 'other_side', 'center', 'gap', 'progress',
                                    'teammate', 'arrow', 'fireball', 'gourd', 'normal_feet'])
def test_silver_wall_review_must_still_be_valid_on_the_second_frame(reason, monkeypatch):
    fight = SquadBattle(130, phase=3)
    assert fight.step(silver_wall(), 5, (433, 44)) is None
    assert fight.step(silver_wall(), 9, (433, 44)) is None
    f = silver_wall({'center': 790, 'other_side': 272}.get(reason, 1168))
    if reason == 'missing':
        f.hsv[300:460] = 0
    elif reason == 'flash':
        cv2.circle(f.hsv, (1168, 404), 18, (90, 100, 230), -1)
    elif reason == 'teammate':
        f.hsv[300:460, :, 0] = 109
    elif reason == 'arrow':
        monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda _: 'right')
    elif reason in ('fireball', 'gourd'):
        monkeypatch.setattr(f, 'has', lambda name, *_: name == 'war_' + reason)
    elif reason == 'normal_feet':
        cv2.ellipse(f.hsv, (610, 524), (84, 28), 0, 0, 360, (92, 140, 244), 10)
    move = fight.step(f, 12.2 if reason == 'gap' else 10, (433, 48 if reason == 'progress' else 44))
    if reason == 'gourd':
        assert move[0] == 328
    else:
        assert move is None


def test_brothers_recovery_keeps_confirmed_arrow_when_unable_to_locate_feet(monkeypatch):
    fight = SquadBattle(130, phase=3)
    monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda _: 'left')
    f = gold_scene(missing='gold')
    assert fight.step(f, 8, (433, 49)) is None
    assert fight.step(f, 9, (433, 49)) == (52, 849, 920)


def washed_gold(*, x=436, case=None, feet=(520, 536)):
    frame = gold_scene(feet, missing='gold' if case == 'silver' else None)
    hsv = frame.hsv
    if case != 'shadow':
        hsv[168:252, x-119:x-48] = (0, 8, 252)
    hsv[202:238, x-24:x+24] = (22, 49, 253)
    if case != 'pale':
        hsv[204:220, x-16:x-6] = (22, 102, 230)
    if case != 'robe':
        width = 150 if case == 'wave' else 70
        hsv[300:358, x-width:x+width] = (137, 73, 179)
    fan = x-108
    y = 316
    hsv[y:y+68, fan:fan+42] = (173, 80, 194)
    if case != 'faint':
        hsv[y+2:y+20, fan+5:fan+16] = (173, 132, 200)
    if case != 'white':
        hsv[y:y+68, fan-22:fan] = (0, 6, 247)
    if case == 'digits':
        hsv[y:y+68:8, fan:fan+42] = 0
    if case == 'button':
        # 扇缘和白边一同移到技能键上，躯干仍在其上方，避免单凭距离排除。
        hsv[295:540, 1190:1410] = hsv[150:395, 300:520]
        hsv[150:395, 300:520] = 0
    return frame


@pytest.mark.parametrize('case', ['shadow', 'pale', 'robe', 'wave', 'button', 'faint', 'white',
                                  'digits', 'silver'])
def test_gold_after_fire_rejects_unrelated_light_and_fragmented_fan(case):
    f = washed_gold(case=case)
    assert brothers_recovery(f, after_fire=True) is None


@pytest.mark.parametrize('boss_x', [436, 604])
def test_gold_after_fire_turns_during_lane_change_only_if_boss_is_clear(boss_x):
    frame = washed_gold(x=boss_x)
    assert brothers_recovery(frame) is None
    assert brothers_recovery(washed_gold(x=boss_x, feet=None), after_fire=True) is None
    fight = SquadBattle(130, phase=3)
    assert fight.step(gold_scene(), 1.2, (433, 0)) == (602, 806, 860)
    assert fight.step(gold_scene(fire=True), 6.3, (480, 0)) == 'wait'
    x, y, ms = fight.step(frame, 10.27, (480, 0))
    assert (x - 328) * (boss_x - 520) > 0 and y < 826 and 360 <= ms < 650
    assert fight.step(gold_scene(), 11.35, (480, 0)) is None
    assert fight.last_move == 10.27 and fight.retries == 0


def test_gold_after_fire_rejects_two_candidates_or_a_stale_flash():
    f = washed_gold()
    other = washed_gold(x=925)
    f.hsv[:, 700:] = other.hsv[:, 700:]
    assert brothers_recovery(f, after_fire=True) is None
    fight = SquadBattle(130, phase=3)
    assert fight.step(gold_scene(fire=True), 5.9, (480, 0)) == 'wait'
    assert fight.step(washed_gold(), 10.6, (480, 0)) is None
    assert fight.step(gold_scene(), 11.35, (480, 0)) is None
    assert fight.last_move is None and fight.retries == 0


def zetsu_scene(feet=None, *, title=True, hue=92, offset=0):
    frame = Frame(screen(*(['war_zetsu'] if title else []), offset=offset))
    if feet:
        cv2.ellipse(frame.hsv, feet, (84, 28), 0, 0, 360, (hue, 140, 244), 10)
    return frame


@pytest.mark.parametrize('y', [464, 564, 668])
def test_zetsu_approaches_once_from_left_spawn_before_skills(y):
    fight = SquadBattle(130, phase=1)
    frame = zetsu_scene((495, y), offset=9)
    assert fight.step(frame, 0, None) == 'wait'
    assert fight.target == '白绝'
    # 首领情报上方的字可能被特效盖住，已确认的关卡仍然有效。
    covered = zetsu_scene((495, y), title=False)
    x, end_y, ms = fight.step(covered, 1.2, (480, 0))
    assert x > 328 and (end_y < 826) == (y > 538) and 360 <= ms < 1000
    assert fight.step(frame, 1.6, (480, 0)) is None
    assert fight.step(frame, 2.4, (480, 18)) is None


def zetsu_lower_arc(case=None):
    frame = zetsu_scene()
    frame.attack_button = case != 'no_attack'
    frame.feet = None
    for y in (386, 433, 480):
        if y != 433 or case != 'missing':
            frame.mask[y+2:y+21, 169:220] = markers()['zero_damage']
    center = {'upper': (410, 468), 'far': (592, 636)}.get(case, (410, 636))
    cv2.ellipse(frame.hsv, center, (84, 28), 0, -45, 114, (100, 178, 215), 9)
    if case == 'unrelated':
        frame.hsv[602:620, 320:340] = (96, 178, 215)
    elif case != 'ally':
        cv2.ellipse(frame.hsv, center, (84, 28), 0, -25, 25, (96, 178, 215), 9)
    if case == 'teammate':
        frame.bgr[507:514, 32:48] = (17, 91, 223)
    elif case == 'bright':
        frame.hsv[624:649, 366:455] = (0, 0, 250)
    elif case == 'filled':
        frame.hsv[630:642, 398:422] = (100, 178, 215)
    elif case == 'banner':
        frame.hsv[290:398, 290:1110] = (15, 188, 229)
        frame.hsv[398:464, 290:1110] = (0, 0, 235)
    elif case == 'flash':
        frame.impact_flash = True
    return frame


def test_zetsu_uses_the_lower_cyan_arc_once_before_the_banner(monkeypatch):
    monkeypatch.setattr('naruto_team_raid.shinobi_war.battle.enemy_side', lambda _: 'right')
    fight = SquadBattle(130, phase=1)
    frame = zetsu_lower_arc()
    x, y, ms = fight.step(frame, 1.2, (386, 0))
    assert x > 328 and y < 826 and 360 <= ms < 1000
    assert fight.step(frame, 1.6, (386, 0)) is None


@pytest.mark.parametrize('case', [
    'left', 'no_arrow', 'missing', 'teammate', 'ally', 'bright', 'filled', 'banner', 'flash',
    'no_attack', 'upper', 'far', 'early', 'late', 'hit', 'other', 'unrelated',
])
def test_zetsu_lower_arc_requires_a_clear_spawn_and_three_empty_bars(case, monkeypatch):
    side = {'left': 'left', 'no_arrow': None}.get(case, 'right')
    monkeypatch.setattr('naruto_team_raid.shinobi_war.battle.enemy_side', lambda _: side)
    fight = SquadBattle(130, phase=2 if case == 'other' else 1)
    elapsed = {'early': .5, 'late': 2.1}.get(case, 1.2)
    action = fight.step(zetsu_lower_arc(case), elapsed, (386, 5 if case == 'hit' else 0))
    assert action in (None, 'wait')


def zetsu_keys(frame, *, lit, case=None):
    for i, (x, y) in enumerate(((1145, 560), (1125, 720))):
        key = frame.hsv[y-25:y+25, x-25:x+25]
        if case == 'blank':
            key[:] = 0
            continue
        color = 88 if lit and (i == 0 or case != 'single') else 0
        key[:17] = (140, color, 51)
        key[17:] = (140, color, 181)
        if case == 'glare':
            key[:] = (140, color, 255)
    return frame


@pytest.mark.parametrize('case', [
    'ready', 'same', 'single', 'glare', 'missing', 'no_attack', 'flash', 'moved', 'left',
    'no_arrow', 'hit', 'unknown', 'teammate', 'ally', 'early', 'stale', 'banner', 'interrupt',
])
def test_zetsu_lower_spawn_with_disabled_keys_needs_both_lit_and_a_fresh_right_arrow(case, monkeypatch):
    fight = SquadBattle(130, phase=1)
    side = None
    monkeypatch.setattr('naruto_team_raid.shinobi_war.battle.enemy_side', lambda _: side)
    start = zetsu_keys(zetsu_lower_wave('no_wave'), lit=False)
    assert fight.step(start, 1.16, (433, 0)) == 'wait'
    assert fight.last_move is None
    if case == 'interrupt':
        assert fight.step(zetsu_lower_arc('flash'), 2.1, (433, 0)) is None
    side = {'left': 'left', 'no_arrow': None}.get(case, 'right')
    current = zetsu_keys(zetsu_lower_arc(case), lit=case != 'same', case=case)
    if case == 'moved':
        current.hsv[590:680] = np.roll(current.hsv[590:680], 28, axis=1)
    damage = {'unknown': None, 'hit': (433, 16)}.get(case, (433, 0))
    time = {'early': 2.0, 'stale': 3.3}.get(case, 2.89)
    move = fight.step(current, time, damage)
    if case == 'ready':
        assert move and move[0] > 500 and move[1] < 785 and 700 < move[2] < 1000
        assert fight.step(current, 3.9, damage) is None
    else:
        assert move in ('wait', None) and fight.last_move is None


@pytest.mark.parametrize('case', ['active', 'blank', 'glare', 'single', 'arrow', 'upper', 'middle'])
def test_zetsu_regular_opening_does_not_wait_on_other_rows_or_uncertain_keys(case, monkeypatch):
    side = 'right' if case == 'arrow' else None
    monkeypatch.setattr('naruto_team_raid.shinobi_war.battle.enemy_side', lambda _: side)
    f = zetsu_lower_wave('no_wave')
    if case in ('upper', 'middle'):
        f.hsv[475:689] = np.roll(f.hsv[475:689], -100 if case == 'upper' else -50, axis=0)
    zetsu_keys(f, lit=case in ('active', 'single'), case=case)
    fight = SquadBattle(130, phase=1)
    move = fight.step(f, 1.16, (433, 0))
    assert move and move[0] > 500 and fight.zetsu.wave is None


def zetsu_partial_ring(case):
    f = zetsu_keys(zetsu_lower_arc(case), lit=case != 'disabled')
    f.hsv[580:690, 250:545] = 0
    center = (439 if case == 'moved' else 402, 634)
    if case != 'no_dim':
        cv2.ellipse(f.hsv, center, (84, 28), 0, 0, 360, (92, 150, 174), 12)
    if case == 'conflict':
        cv2.ellipse(f.hsv, (754, 535), (84, 28), 0, 0, 360, (92, 150, 192), 14)
        f.hsv[602:610, 385:422] = 0
    for part, start, end, width in (('right', -33, 33, 14), ('bottom', 99, 140, 3),
                                    ('left', 164, 188, 5), ('top', 270, 288, 4)):
        if part != case:
            cv2.ellipse(f.hsv, center, (84, 28), 0, start, end, (92, 155, 242), width)
    if case == 'filled':
        f.hsv[627:638, 378:419] = (92, 155, 235)
    return f


@pytest.mark.parametrize('case', [
    'ready', 'left', 'right', 'bottom', 'top', 'disabled', 'no_dim', 'conflict', 'moved', 'filled',
    'no_arrow', 'missing', 'teammate', 'flash', 'no_attack', 'stale', 'hit', 'unknown', 'no_start',
])
def test_zetsu_thin_lower_arc_needs_previous_spawn_and_matching_outer_ring(monkeypatch, case):
    fight = SquadBattle(130, phase=1)
    side = None
    monkeypatch.setattr('naruto_team_raid.shinobi_war.battle.enemy_side', lambda _: side)
    if case != 'no_start':
        assert fight.step(zetsu_lower_wave(), 1.15, (433, 0)) == 'wait'
        side = 'right'
        assert fight.step(zetsu_top_row(banner=True), 2.53, (433, 0)) == 'wait'
    side = None if case == 'no_arrow' else 'right'
    frame = zetsu_partial_ring(case)
    damage = {'unknown': None, 'hit': (433, 15)}.get(case, (433, 0))
    elapsed = {'stale': 4.61, 'no_start': 1.2}.get(case, 3.98)
    if case == 'no_start':
        # 直接开场不能把细弧当作已复核的出生位。
        monkeypatch.setattr('naruto_team_raid.shinobi_war.battle.verified_squad_feet', lambda _: None)
    move = fight.step(frame, elapsed, damage)
    if case == 'ready':
        assert move and move[0] > 500 and move[1] < 785 and 700 < move[2] < 1000
        assert not fight.step(frame, 4.55, damage)
    else:
        assert move is None


def zetsu_wave(*, hue=92, x=596, banner=True):
    frame = zetsu_scene()
    if banner:
        for left in (535, 645, 755, 865):
            frame.hsv[303:354, left:left+45] = (4, 210, 191)
    cv2.ellipse(frame.hsv, (x, 590), (84, 28), 0, 0, 360, (hue, 140, 175), 10)
    return frame


def zetsu_top_row(case=None, *, wave=False, banner=False):
    f = zetsu_scene()
    f.feet = None
    f.attack_button = case != 'no_attack'
    for y in (386, 433, 480):
        if y != 433 or case != 'missing':
            f.mask[y+2:y+21, 169:220] = markers()['zero_damage']
    if case == 'teammate':
        f.bgr[506:515, 32:160] = (18, 83, 224)
    if wave:
        for left in (535, 645, 755, 865):
            f.hsv[303:354, left:left+45] = (4, 210, 191)
        # 暗色队友的完整脚圈会比本号的残弧更容易匹配。
        cv2.ellipse(f.hsv, (592, 590), (84, 28), 0, 0, 360, (92, 140, 175), 10)
    if banner:
        f.hsv[290:398, 290:1110] = (15, 188, 229)
        f.hsv[398:464, 290:1110] = (0, 0, 235)
    if banner and case != 'no_arrow' or case == 'left':
        arrow = np.array([(1228, 375), (1286, 412), (1228, 449), (1241, 412)])
        if case == 'left':
            arrow[:, 0] = 1331 - arrow[:, 0]
        cv2.fillPoly(f.hsv, [arrow], (11, 210, 245))
    if case == 'flash':
        f.impact_flash = True
    if not banner and case != 'gone':
        x = {'moved': 427, 'shift': 405}.get(case, 397)
        y = 635 if case == 'lower' else 530
        tint = (92, 160, 193 if case == 'dim' else 240)
        for part, start, end in [('right_only', 196, 217), ('left_only', 321, 352), ('no_base', 81, 94)]:
            if case != part:
                cv2.ellipse(f.hsv, (x, y), (83, 28), 0, start, end, tint, 7)
        if case == 'filled':
            f.hsv[y-9:y+9, x-28:x+28] = tint
        if case == 'rival':
            cv2.ellipse(f.hsv, (405, 643), (84, 28), 0, 0, 360, tint, 10)
    return f


@pytest.mark.parametrize('case', [
    'clear', 'shift', 'twice', 'between', 'no_banner', 'no_arrow', 'left', 'hit', 'teammate',
    'missing', 'unknown', 'stale', 'long', 'rewind', 'interrupted', 'flash', 'gone', 'moved',
    'lower', 'dim', 'no_attack', 'right_only', 'left_only', 'no_base', 'filled', 'rival',
])
def test_zetsu_upper_spawn_is_rechecked_after_real_start_banner(case):
    fight = SquadBattle(130, phase=1)
    first = zetsu_top_row(wave=True)
    assert fight.step(first, 1.125, (386, 0)) == 'wait'
    assert fight.last_move is None
    if case == 'between':
        assert fight.step(zetsu_top_row(), 1.8, (386, 0)) == 'wait'
    if case != 'no_banner':
        middle = zetsu_top_row('no_arrow' if case == 'no_arrow' else None, banner=True)
        assert fight.step(middle, 2.55, (386, 0)) == 'wait'
        if case == 'twice':
            assert fight.step(middle, 3.06, (386, 0)) == 'wait'
    if case == 'interrupted':
        assert fight.step(zetsu_top_row('flash'), 3.02, (386, 0)) is None
    last = zetsu_top_row(case)
    damage = {'hit': (386, 20), 'unknown': None}.get(case, (386, 0))
    t = {'stale': 4.45, 'long': 5.3, 'rewind': 2.45}.get(case, 3.75)
    move = fight.step(last, t, damage)
    if case in ('clear', 'shift', 'twice', 'between'):
        assert move and move[0] > 570 and 815 <= move[1] <= 849 and 715 < move[2] < 910
        assert fight.step(last, t+.6, (386, 0)) is None
    else:
        assert move is None


def zetsu_lower_wave(case=None):
    f = zetsu_scene((402, 634))
    f.attack_button = True
    for y in (386, 433, 480):
        f.mask[y+2:y+21, 169:220] = markers()['zero_damage']
    if case != 'no_wave':
        for left in (535, 645, 755, 865):
            f.hsv[303:354, left:left+45] = (4, 210, 191)
    if case == 'other_ring':
        cv2.ellipse(f.hsv, (402, 634), (84, 28), 0, 0, 360, (92, 140, 245), 4)
        f.hsv[634:689, 250:520] = 0
        cv2.ellipse(f.hsv, (602, 590), (84, 28), 0, 0, 360, (92, 140, 173), 10)
        f.feet = (402, 634)
    return f


@pytest.mark.parametrize('case', [
    'ready', 'missing', 'flash', 'teammate', 'no_attack', 'no_banner', 'stale', 'no_arrow',
    'hit', 'left', 'moved', 'unknown', 'ally', 'filled', 'bright', 'late',
])
def test_zetsu_lower_wave_rechecks_same_row_after_banner(monkeypatch, case):
    fight = SquadBattle(130, phase=1)
    side = None
    monkeypatch.setattr('naruto_team_raid.shinobi_war.battle.enemy_side', lambda _: side)
    assert fight.step(zetsu_lower_wave(), .75, (433, 0)) == 'wait'
    assert fight.last_move is None
    side = 'right'
    if case != 'no_banner':
        assert fight.step(zetsu_top_row(banner=True), 2.594, (433, 0)) == 'wait'
    if case in ('left', 'no_arrow'):
        side = 'left' if case == 'left' else None
    last = zetsu_lower_arc(case)
    if case == 'moved':
        last.hsv[590:688] = np.roll(last.hsv[590:688], 30, axis=1)
    damage = {'unknown': None, 'hit': (433, 22)}.get(case, (433, 0))
    t = {'late': 4.96, 'stale': 4.65}.get(case, 3.906)
    move = fight.step(last, t, damage)
    if case == 'ready':
        assert move and move[0] > 500 and move[1] < 785
        assert fight.step(last, t+.55, damage) is None
    else:
        assert move is None


@pytest.mark.parametrize('case', ['no_wave', 'other_ring'])
def test_zetsu_lower_wave_wait_needs_matching_dim_and_bright_rings(case):
    fight = SquadBattle(130, phase=1)
    move = fight.step(zetsu_lower_wave(case), .75, (433, 0))
    assert fight.zetsu.wave is None
    assert move and move[0] > 500 and move[1] < 785


def test_zetsu_first_wave_waits_for_dimmed_cyan_ring_then_approaches_before_attack():
    frame = zetsu_wave()
    fight = SquadBattle(130, phase=1)
    # 普通模板命中旁边的暗蓝色队友，青圈在其右下方。
    frame.feet = (505, 553)
    assert fight.step(frame, 0, (386, 0)) == 'wait'
    x, y, ms = fight.step(frame, .86, (386, 0))
    assert x > 328 and y < 826 and 500 < ms < 650
    assert fight.step(frame, 1.5, (480, 0)) is None
    bright = zetsu_scene((596, 590))
    assert SquadBattle(130).step(bright, 1, (386, 0))[0] > 328


@pytest.mark.parametrize('case', ['ally', 'right', 'no_banner', 'red_flash', 'white', 'hit', 'late', 'other'])
def test_dim_spawn_requires_first_wave_text_and_own_ring_before_any_hit(case):
    frame = zetsu_wave(hue=109 if case == 'ally' else 92, x=1000 if case == 'right' else 596,
                       banner=case != 'no_banner')
    if case == 'red_flash':
        frame.hsv[272:400, 520:960] = (1, 200, 229)
    if case == 'white':
        frame.hsv[575:606, 545:655] = (0, 0, 255)
    fight = SquadBattle(130, phase=2 if case == 'other' else 1)
    assert fight.step(frame, 2 if case == 'late' else 1, (480, 9 if case == 'hit' else 0)) is None


@pytest.mark.parametrize('case', ['hidden', 'left', 'stale', 'realign', 'hit', 'new_arrow'])
def test_zetsu_turns_once_after_unproductive_arrow_chase_unless_new_evidence(monkeypatch, case):
    fight = SquadBattle(130, phase=1)
    frame = zetsu_scene()
    direction = 'left' if case == 'left' else 'right'
    monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda f: direction)
    assert fight.step(frame, 1.9, (480, 0)) is None
    push = fight.step(frame, 2.38, (480, 0))
    assert (push[0] > 328) == (direction == 'right')
    direction = 'right' if case == 'new_arrow' else None
    delay = 5 if case == 'stale' else 0
    frame = zetsu_scene((452, 575)) if case == 'realign' else zetsu_scene()
    for t in (6.39, 7.48):
        move = fight.step(frame, t + delay, (480, 0))
        if move:
            assert case == 'new_arrow' and move == push
    move = fight.step(frame, 8.69 + delay, (480, 10 if case == 'hit' else 0))
    if case in ('hit', 'new_arrow'):
        assert move is None
    elif case == 'realign':
        assert move[0] > 328 and move[1] < 826 and move[2] > 300
    else:
        assert move == (68 if case == 'hidden' else 588, 826, 300)
        for t in (10.84, 12.05, 13.16):
            again = fight.step(frame, t + delay, (480, 0))
        assert again[0] != move[0] and again[2] == 300


@pytest.mark.parametrize('direction', ['left', 'right'])
@pytest.mark.parametrize('case', ['gone', 'returns', 'feet', 'old', 'high', 'other', 'gain', 'same_way', 'unknown'])
def test_zetsu_does_not_blindly_reverse_just_after_losing_the_arrow_at_low_share(monkeypatch, direction, case):
    fight = SquadBattle(130, phase=1)
    frame = zetsu_scene(title=case != 'other')
    frame.attack_button = True
    frame.bgr[411:420, 32:221] = (18, 83, 224)
    frame.bgr[458:467, 32:209] = (18, 83, 224)
    side = 1 if direction == 'right' else -1
    fight.retries = 1
    fight.side = -side if case == 'same_way' else side
    damage = (480, 95) if case == 'high' else (480, 56)
    assert fight.step(frame, 60.39, damage) is None
    # 排行被技能挡住一帧，接着只看清一帧箭头。模拟已出伤、长期无进展的一次试探。
    assert fight.step(frame, 67.83, None) is None
    arrow = direction
    monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda _: arrow)
    assert fight.step(frame, 68.88, damage) is None
    arrow = None
    now = 71.1 if case == 'old' else 69.99
    if case == 'feet':
        monkeypatch.setattr('naruto_team_raid.squad_battle.squad_feet', lambda _: (724 + side * 350, 550))
    if case == 'unknown':
        frame.bgr[458:467, 32:209] = 0
    result = fight.step(frame, now, (480, 60) if case == 'gain' else damage)
    if case in ('gone', 'returns', 'gain'):
        assert result is None and fight.retries == 1 and fight.side == side
        assert fight.last_move is None
        if case == 'returns':
            arrow = direction
            assert fight.step(frame, 71.1, damage) is None
            assert fight.step(frame, 72.2, damage)[0] == (603 if side > 0 else 52)
        if case == 'gone':
            assert fight.step(frame, 71.1, damage) == (328 - side * 276, 834, 1370)
    else:
        expected = side if case == 'same_way' else -side
        assert result == (328 + expected * 276, 834, 1370)


@pytest.mark.parametrize('side', ['left', 'right'])
@pytest.mark.parametrize('next_side', ['returns', 'gone', 'damage'])
def test_zetsu_rechecks_before_turning_away_from_a_blinking_arrow(monkeypatch, side, next_side):
    fight = SquadBattle(130, phase=1)
    frame = zetsu_scene()
    direction = side
    monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda f: direction)
    assert fight.step(frame, 1.9, (480, 0)) is None
    chase = fight.step(frame, 2.38, (480, 0))
    assert (chase[0] > 328) == (side == 'right')
    # 追击后的冷却期内，同侧箭头亮、灭、亮。第一张可调向的画面又没了箭头。
    for t, direction in [(3.5, side), (4.5, None), (5.5, side), (6.5, None)]:
        assert fight.step(frame, t, (480, 0)) is None
    assert fight.last_move == 2.38
    if next_side == 'returns':
        direction = side
        assert fight.step(frame, 7.3, (480, 0)) is None
        assert fight.step(frame, 8.3, (480, 0)) == chase
    elif next_side == 'gone':
        assert fight.step(frame, 7.3, (480, 0)) == (68 if side == 'right' else 588, 826, 300)
    else:
        assert fight.step(frame, 7.3, (480, 8)) is None
        assert fight.hit


@pytest.mark.parametrize('case', ['once', 'opposite', 'old', 'old_pair', 'feet', 'unknown', 'flash',
                                  'same_turn', 'steady'])
def test_zetsu_blink_check_requires_recent_consistent_arrows_and_zero_damage(monkeypatch, case):
    fight = SquadBattle(130, phase=1)
    frame = zetsu_scene()
    direction = 'right'
    monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda f: direction)
    fight.step(frame, 1.9, (480, 0))
    assert fight.step(frame, 2.38, (480, 0)) == (603, 849, 920)
    direction = {'once': None, 'opposite': 'left', 'same_turn': 'left'}.get(case, 'right')
    assert fight.step(frame, 2.65 if case == 'old_pair' else 3.5, (480, 0)) is None
    direction = 'right' if case == 'steady' else None
    assert fight.step(frame, 4.3, (480, 0)) is None
    direction = 'left' if case == 'same_turn' else 'right'
    assert fight.step(frame, 5.5, (480, 0)) is None
    direction = None
    if case == 'unknown':
        assert fight.step(frame, 5.8, None) is None
        assert fight.step(frame, 6, (480, 0)) is None
        assert fight.step(frame, 6.15, (480, 0)) is None
    if case == 'flash':
        assert fight.step(zetsu_impact(), 5.9, (480, 0)) is None
    if case == 'feet':
        frame = zetsu_scene((927, 607))
    move = fight.step(frame, 7.3 if case == 'old' else 6.5, (480, 0))
    if case == 'feet':
        assert move[0] < 328 and move[1] < 826 and move[2] > 300
    else:
        assert move == (68, 826, 300)


@pytest.mark.parametrize('feet', [(927, 607), (515, 452)])
def test_zetsu_zero_damage_realigns_both_axes_instead_of_running_past_center(feet):
    fight = SquadBattle(130, phase=1)
    frame = zetsu_scene(feet)
    for t in (3, 4, 5, 6, 7):
        damage = None if t == 5 else (480, 0)
        assert fight.step(frame, t, damage) is None
    x, y, ms = fight.step(frame, 8, (480, 0))
    assert (x - 328) * (feet[0] - 724) < 0
    assert (y - 826) * (feet[1] - 538) < 0
    assert 360 <= ms < 650
    for t in (9, 10, 11):
        assert fight.step(frame, t, (480, 0)) is None
    assert fight.step(frame, 12, (480, 40)) is None
    assert fight.step(frame, 13, (480, 40)) is None


def test_zetsu_near_center_tries_short_turns_only_while_damage_is_zero():
    frame = zetsu_scene((722, 540))
    fight = SquadBattle(130, phase=1)
    moves = [fight.step(frame, t, (480, 0)) for t in range(10)]
    first, second = [m for m in moves if m]
    assert first[0] > 328 > second[0] and max(first[2], second[2]) <= 360
    for t in range(10, 16):
        assert fight.step(frame, t, None) is None


@pytest.mark.parametrize('x,delay,turn', [(927, 4, True), (931, 5, True), (1070, 4, False), (927, 9, False)])
def test_zetsu_only_turns_after_a_recent_adjustment_left_the_player_in_place(x, delay, turn):
    fight = SquadBattle(130, phase=1)
    frame = zetsu_scene((927, 607))
    for t in (2, 3, 4):
        move = fight.step(frame, t, (480, 0))
    assert move[0] < 328
    frame = zetsu_scene((x, 607))
    for t in (2, 3, 4):
        move = fight.step(frame, t + delay, (480, 0))
    assert (move[0] > 328) == turn
    if turn:
        assert move[2] <= 360
        for t in (6, 7, 8):
            move = fight.step(frame, t + delay, (480, 0))
        assert move[0] < 328


def test_zetsu_follows_confirmed_arrow_before_recentering(monkeypatch):
    fight = SquadBattle(130, phase=1)
    frame = zetsu_scene((927, 607))
    assert fight.step(frame, 2, (480, 0)) is None
    monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda f: 'right')
    assert fight.step(frame, 3, (480, 0)) is None
    assert fight.step(frame, 4, (480, 0)) == (603, 849, 920)


@pytest.mark.parametrize('level,phase', [(110, 1), (130, 2), (140, 1)])
def test_zetsu_opening_does_not_override_other_stages(level, phase):
    fight = SquadBattle(level, phase=phase)
    frame = zetsu_scene((495, 555))
    assert fight.step(frame, 0, None) is None
    assert fight.step(frame, 1.3, (480, 0)) is None
    assert fight.target != '白绝'


def test_zetsu_requires_own_ring_for_opening_and_honors_an_early_hit():
    for frame in (zetsu_scene(), zetsu_scene((495, 555), hue=109), zetsu_scene((927, 607))):
        fight = SquadBattle(130, phase=1)
        assert fight.step(frame, 1, (480, 0)) is None
    fight = SquadBattle(130, phase=1)
    frame = zetsu_scene((495, 555))
    assert fight.step(frame, 0, (480, 6)) is None
    assert fight.step(frame, 1.3, None) is None


@pytest.mark.parametrize('effect', ['ally', 'flash'])
def test_zetsu_never_aims_at_a_dim_ally_or_white_skill_flash(effect):
    frame = zetsu_scene()
    if effect == 'ally':
        ring = markers()['ring']
        h, w = ring.shape
        frame.hsv[530:530+h, 999:999+w][ring > 0] = (106, 200, 192)
    else:
        cv2.ellipse(frame.hsv, (1000, 590), (84, 28), 0, 0, 360, (92, 140, 244), 10)
        frame.hsv[570:610, 945:1055] = (0, 0, 255)
    fight = SquadBattle(130, phase=1)
    for t in (2, 3, 4):
        move = fight.step(frame, t, (480, 0))
    assert move == (588, 826, 300)


def zetsu_impact(omit=None, x=72, y=635, *, template='ring'):
    """斜向速度线局部比脚圈更像模板。用完整的假脚圈验证不能只看局部得分。"""
    from naruto_team_raid.shinobi_war.raid import WarFrame

    image = screen('war_zetsu')
    image[298:758] = (64, 95, 47)
    if omit != 'white':
        image[298:758, 595:1050] = 255
    if omit != 'black':
        image[298:758, 255:580] = 0
    if omit != 'cyan':
        cv2.line(image, (265, 410), (1044, 588), (244, 216, 45), 31)
    if template:
        ring = markers()[template]
        h, w = ring.shape
        image[y-h//2:y+h//2, x-w//2:x+w//2][ring != 0] = (244, 216, 45)
    for row, width in [(386, 189), (433, 124), (480, 41)]:
        image[row+27:row+34, 32:32+width] = (18, 83, 224)
    return WarFrame(image)


@pytest.mark.parametrize('x,template', [(72, 'ring'), (1365, 'ring'), (100, 'glow'), (1310, 'glow')])
def test_squad_impact_blocks_local_foot_matches_even_with_a_dark_center(x, template):
    from naruto_team_raid.pursuit import squad_feet, verified_squad_feet
    from naruto_team_raid.tailed_beasts.raid import BeastFrame

    f = zetsu_impact(x=x, template=template)
    assert Frame(f.bgr).feet == (x, 635)
    for scene in (f, BeastFrame(f.bgr)):
        assert scene.feet is None
        assert squad_feet(scene) is None and verified_squad_feet(scene) is None


@pytest.mark.parametrize('background,expected', [('black', True), ('white', True), ('partial', False)])
def test_impact_checks_both_light_and_dark_streaks_across_the_field(background, expected):
    f = zetsu_impact()
    if background == 'black':
        f.bgr[301:758, 790:1050] = 0
    elif background == 'white':
        f.bgr[298:758, 255:410] = 255
    else:
        f.bgr[298:758, 255:410] = (64, 95, 47)
        f.bgr[298:758, 790:1050] = (64, 95, 47)
    assert f.impact_flash is expected
    assert (f.feet is None) == expected


@pytest.mark.parametrize('size', [(84, 28), (62, 20)])
def test_squad_impact_cannot_recover_a_streak_as_a_near_or_far_ring(size):
    from naruto_team_raid.pursuit import small_player_feet, squad_feet, verified_squad_feet

    f = zetsu_impact(template=None)
    cv2.ellipse(f.hsv, (1173, 536), size, 0, 0, 360, (92, 140, 244), 9)
    f.feet = None
    assert squad_feet(f) is None and small_player_feet(f) is None and verified_squad_feet(f) is None


@pytest.mark.parametrize('omit', ['white', 'black', 'cyan'])
@pytest.mark.parametrize('x', [72, 1164])
def test_zetsu_keeps_real_turn_after_impact_without_waiting_another_cooldown(omit, x):
    fight = SquadBattle(130, phase=1)
    assert fight.step(zetsu_impact('cyan', x=1164), 1, (480, 43)) is None
    assert fight.step(zetsu_impact(), 5, (480, 41)) is None
    assert fight.damage_watch.active and fight.last_move is None
    assert fight.last_width == 41 and fight.last_progress == 1
    dx, dy, _ = fight.step(zetsu_impact(omit, x, 456), 6, (480, 41))
    assert (dx - 328) * (x - 720) < 0 and dy > 826


@pytest.mark.parametrize('case', ['zero', 'low', 'stalled', 'rising'])
def test_zetsu_never_uses_impact_for_blind_retry_or_stale_ring(case):
    fight = SquadBattle(130, phase=1)
    width = {'zero': 0, 'low': 41, 'stalled': 129, 'rising': 41}[case]
    f = zetsu_impact()
    for t in (2, 3, 6, 13):
        damage = (480, 56 if case == 'rising' and t == 13 else width)
        assert fight.step(f, t, damage) is None
    assert fight.last_move is None and fight.low_ring is None and fight.retries == 0
    if case == 'rising':
        assert fight.hit and fight.last_width == 56 and fight.last_progress == 13


@pytest.mark.parametrize('phase', [1, 2])
def test_swordsmen_opening_before_first_map_waits_then_approaches_once(phase):
    # 第一战可能从前一阶段直达，顶部战斗头像比地图左移 17 像素。
    fight = SquadBattle(130, phase=phase)
    frame = Frame(screen('war_swords', offset=-17))
    assert fight.step(frame, 0, None) == 'wait'
    assert fight.step(frame, 1.3, (480, 0)) == (575, 727, 690)
    assert fight.step(frame, 1.6, (480, 0)) is None
    assert fight.step(frame, 3, (433, 5)) is None


def test_swordsmen_opening_requires_clear_portrait_after_banner_and_respects_damage():
    image = screen('war_swords', offset=-17)
    image[20:] = 0  # 开场横条盖住头像下部，只露出上面 14 行。
    frame = Frame(image)
    fight = SquadBattle(130)
    assert fight.step(frame, 0, None) == 'wait'
    assert fight.step(frame, 1.3, None) is None
    clear = Frame(screen('war_swords', offset=-17))
    assert fight.step(clear, 1.6, (433, 5)) is None
    assert SquadBattle(130).step(clear, 5, (433, 0)) is None
    assert SquadBattle(130).step(Frame(screen('war_swords')), 1.3, None) is None


@pytest.mark.parametrize('x', [497, 929])
def test_swordsmen_opening_uses_current_feet_and_does_not_run_past_the_target(x):
    frame = Frame(screen('war_swords', offset=-17))
    cv2.ellipse(frame.hsv, (x, 588), (84, 28), 0, 0, 360, (92, 140, 244), 10)
    move = SquadBattle(130).step(frame, 1.3, (480, 0))
    if x < 760:
        assert move[0] > 328 and move[1] < 826
    else:
        assert move is None


def sword_scene(feet=None, target=None, *, teammate=False, warning=False, mark=True):
    image = screen(*(['war_swords'] if mark else []), offset=-17)
    if warning:
        image |= screen('war_charge')
    if feet:
        color = (176, 90, 20) if teammate else (255, 224, 43)
        cv2.ellipse(image, feet, (62, 20), 0, 0, 360, color, 9)
    if target:
        cv2.ellipse(image, target, (84, 26), 0, 0, 360, (8, 26, 219), -1)
        cv2.ellipse(image, target, (49, 18), 0, 0, 360, (38, 165, 253), -1)
    return Frame(image)


def swords_side_scene(case=None, dy=0):
    row = 590 + dy
    frame = sword_scene(warning=case == 'charge', mark=case != 'other')
    frame.impact_flash = case == 'flash'
    frame.attack_button = case != 'inactive'
    if case != 'missing_leader':
        frame.bgr[412:421, 32:221] = (18, 83, 224)
    # 脚圈的右侧超出屏幕。保留弧线上两处亮点，正中是地面。
    edge = frame.hsv
    points = np.array([(1398, -19), (1382, -15), (1371, -5), (1371, 4), (1380, 13), (1408, 20)])
    points[:, 1] += row
    if case == 'line':
        points[:, 0] = np.linspace(1368, 1409, len(points))
    if case == 'mirror':
        points[:, 0] = 2775 - points[:, 0]
    if case == 'inset':
        points[:, 0] += 24
    color = (107, 180, 183) if case == 'ally' else (92, 143, 180)
    if case != 'absent':
        cv2.polylines(edge, [points], False, color, 7)
    if case not in ('dim', 'ally', 'absent'):
        for point in points[[1, 4]]:
            cv2.circle(edge, tuple(point), 5, (92, 135, 238), -1)
    if case == 'flood':
        edge[row-20:row+20, 1367:1409] = color
    if case == 'extra':
        edge[row+30:row+45, 1390:1412] = color
    for cx in ([402, 800] if case == 'two' else [715 if case == 'near' else 402]):
        center = cx, row-64 if case == 'other_lane' else row-5
        if case != 'rim':
            cv2.ellipse(edge, center, (82, 25), 0, 0, 360, (5, 212, 218), -1)
        if case != 'core':
            cv2.ellipse(edge, center, (49, 16), 0, 0, 360, (18, 125, 246), -1)
        if case == 'clipped':
            edge[row-38:row+36, cx+37:cx+90] = 0
    return frame


@pytest.mark.parametrize('case', [
    None, 'line', 'mirror', 'inset', 'dim', 'ally', 'flood', 'extra', 'absent',
    'rim', 'core', 'clipped', 'other_lane', 'two', 'near', 'charge', 'flash', 'other', 'inactive',
])
@pytest.mark.parametrize('dy', [-21, 0, 32])
def test_swords_side_step_requires_a_clipped_arc_opposite_one_red_ring(case, dy):
    from naruto_team_raid.shinobi_war.battle import swords_side_step
    move = swords_side_step(swords_side_scene(case, dy))
    if case:
        assert move is None
    else:
        assert move and move[0] < 90 and 780 <= move[1] <= 850 and move[2] >= 900


def sword_corners(case=None, dx=0, dy=0):
    f = sword_scene(warning=case == 'charge', mark=case != 'other')
    f.impact_flash = case == 'flash'
    f.attack_button = case != 'inactive'
    if case != 'missing_leader':
        f.bgr[412:421, 32:221] = (18, 83, 224)
    x, y = 1400 + dx, 501 + dy
    color = (108 if case == 'ally' else 92, 120, 178)
    if case != 'inner':
        cv2.ellipse(f.hsv, (x, y), (6, 11), 0, 0, 360, color, -1)
    if case == 'flare':
        f.hsv[y-35:y+35, x-18:x+19] = color
    if case == 'extra':
        cv2.ellipse(f.hsv, (x, y+38), (5, 9), 0, 0, 360, color, -1)
    if case != 'outer':
        heights = {'flat': (14, 14), 'opposite': (9, 21), 'offset': (43, 31)}.get(case, (21, 9))
        cv2.line(f.hsv, (x+18, y+heights[0]), (x+35, y+heights[1]), (101, 89, 125), 2)
    for cx in ([220, 685] if case == 'two' else [695 if case == 'near' else 220]):
        center = cx, 594 if case == 'high' else 704
        if case != 'rim':
            cv2.ellipse(f.hsv, center, (80, 25), 0, 0, 360, (176, 129, 201), -1)
        if case != 'core':
            cv2.ellipse(f.hsv, center, (46, 13), 0, 0, 360, (19, 74, 229), -1)
        if case == 'clipped':
            f.hsv[675:732, cx+30:cx+87] = 0
    return f


@pytest.mark.parametrize('case', [
    None, 'inner', 'outer', 'flat', 'opposite', 'offset', 'ally', 'flare', 'extra', 'other', 'flash', 'inactive',
    'two', 'near', 'rim', 'core', 'high', 'clipped',
])
@pytest.mark.parametrize('dx,dy', [(0, 0), (-8, -25), (2, 26)])
def test_swords_corner_return_requires_both_arcs_and_one_lower_red_ring(case, dx, dy):
    from naruto_team_raid.shinobi_war.battle import swords_corner_step

    action = swords_corner_step(sword_corners(case, dx, dy))
    if case:
        assert action is None
    else:
        assert action and action[0] < 120 and action[1] > 900 and 900 <= action[2] <= 1050


@pytest.mark.parametrize('case', [
    None, 'charge', 'arrow', 'cooldown', 'recovered', 'chased', 'gap', 'early', 'missing_leader', 'unknown',
    'first', 'other_phase', 'hit', 'flash',
])
@pytest.mark.parametrize('scene', [sword_corners, swords_side_scene])
def test_swords_wall_only_after_confirmed_zeroes_while_teammates_are_hitting(case, scene, monkeypatch):
    fight = SquadBattle(130, phase=3 if case == 'other_phase' else 2)
    fight.last_move = 5.95
    for t in (17.82, 18.92, 20.05, 21.28):
        reading = None if case == 'gap' and t == 20.05 else (480, 0)
        assert fight.step(sword_scene(), t, reading) is None
    if case == 'arrow':
        monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda _: 'left')
    if case == 'cooldown':
        fight.last_move = 20
    if case == 'chased':
        fight.chase.next_move = 21
    if case == 'early':
        fight = SquadBattle(130, phase=2)
    if case == 'recovered':
        fight.hit = True
        fight.zeroes = 0
    f = scene(case)
    reading = {'unknown': None, 'first': (386, 0), 'hit': (480, 5)}.get(case, (480, 0))
    move = fight.step(f, 22.52, reading)
    if case == 'charge':
        assert move == 'wait'
    elif case:
        assert move is None
    else:
        assert move and move[0] < 120
        if scene is sword_corners:
            assert move[1] > 900
        else:
            assert 780 <= move[1] <= 850
        assert fight.step(f, 23.74, reading) is None


def swords_clipped(y=600, *, case=None, width=0):
    f = sword_scene(warning=case == 'charge', mark=case != 'other')
    f.attack_button = case != 'inactive'
    f.impact_flash = case == 'flash'
    if width:
        for row, size in ((386, 189), (433, 125), (480, width)):
            f.bgr[row+25:row+34, 32:32+size] = (18, 83, 224)
    points = np.array([(1386, 3), (1400, 8), (1418, 12), (1443, 14)])
    if case == 'flat':
        points[:, 1] = 8
    if case == 'mirror':
        points[:, 1] = 17 - points[:, 1]
    if case == 'inset':
        points[:, 0] -= 16
    if case == 'slash':
        points[:, 1] = [0, 9, 19, 31]
    cyan = (91, 132, 168 if case == 'dim' else 246)
    cv2.polylines(f.hsv, [points + (0, y)], False, cyan, 8)
    if case != 'no_rim':
        f.hsv[y-23:y-5, 1369:1380] = (94, 132, 154)
    if case == 'solid':
        f.hsv[y-18:y+3, 1400:] = (94, 132, 162)
    if case == 'flare':
        f.hsv[y+24:y+47, 1398:] = cyan
    return f


@pytest.mark.parametrize('case', [
    'flat', 'mirror', 'inset', 'slash', 'dim', 'no_rim', 'solid', 'flare', 'other', 'flash', 'inactive',
])
def test_swords_wall_ring_rejects_incomplete_or_unrelated_marks(case):
    from naruto_team_raid.shinobi_war.battle import swords_wall_ring

    assert swords_wall_ring(swords_clipped(case=case)) is None


@pytest.mark.parametrize('width', [0, 16])
@pytest.mark.parametrize('case', [
    'clear', 'charge', 'flash', 'other', 'gone', 'late', 'backwards', 'moved', 'arrow',
    'missing', 'progress', 'chased', 'cooldown', 'early', 'other_phase',
])
def test_swords_returns_from_clipped_edge_only_with_two_stable_sightings(case, width, monkeypatch):
    fight = SquadBattle(130, phase=3 if case == 'other_phase' else 2)
    damage = (480, width)
    for t in (8, 9, 10, 11):
        assert fight.step(swords_clipped(case='no_rim', width=width), t, damage) is None
    if case == 'chased':
        fight.chase.next_move = 11.5
    if case == 'cooldown':
        fight.last_move = 8.5
    if case == 'early':
        fight = SquadBattle(130, phase=2)
    first = swords_clipped(width=width)
    assert fight.step(first, 12.1, damage) is None
    if case == 'arrow':
        monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda _: 'left')
    last = swords_clipped(632 if case == 'moved' else 602, width=width, case='no_rim' if case == 'gone' else case)
    reading = {'missing': None, 'progress': (480, width + 6)}.get(case, damage)
    t = {'late': 14.7, 'backwards': 11.9}.get(case, 13.1)
    move = fight.step(last, t, reading)
    if case == 'clear':
        assert move and move[0] < 90 and 815 < move[1] < 850 and move[2] >= 900
        assert fight.step(last, 14.2, reading) is None
    elif case == 'charge':
        assert move == 'wait'
    else:
        assert move is None


def test_swords_wall_recheck_resets_on_unreadable_frame_and_ignores_moderate_share():
    for width in (0, 16, 55):
        fight = SquadBattle(130, phase=2)
        damage = (480, width)
        for t in (8, 9, 10, 11):
            assert fight.step(swords_clipped(case='no_rim', width=width), t, damage) is None
        wall = swords_clipped(width=width)
        assert fight.step(wall, 12, damage) is None
        if width != 55:
            assert fight.step(wall, 12.6, None) is None
        assert fight.step(wall, 13.1, damage) is None


def summons_at(x=848, bottom=642, *, feet=(440, 578), case=None):
    f = sword_scene(feet, mark=case != 'rank', warning=case == 'charge')
    f.attack_button = case != 'inactive'
    if case != 'rank':
        f.mask[386:405, 166:217] = markers()['zero_damage']
    if case == 'teammate':
        f.bgr[411:421, 32:221] = (17, 91, 223)
    if case == 'health':
        f.bgr[749:757, 269:810] = (19, 102, 234)
    if case == 'impact':
        f.impact_flash = True
    if case == 'empty':
        return f
    half = 240 if case == 'wide' else 117
    h = 115 if case == 'short' else 340
    for cx in ((640, 984) if case == 'two' else (x,)):
        f.hsv[bottom-h:bottom, cx-half:cx+half] = (108, 162, 247)
        if case != 'dark':
            f.hsv[bottom-h+16:bottom-18, cx-46:cx+46] = (114, 50, 253)
    return f


def sliding_swords_board(case=None, offset=10):
    f = summons_at(926, bottom=662, feet=(422, 578))
    f.mask[360:528, 156:233] = 0
    for index, y in enumerate((386 + offset, 433, 480)):
        if case == 'missing' + str(index):
            continue
        f.mask[y+2:y+21, 166:217] = markers()['zero_damage']
        if case == 'hit' + str(index):
            f.bgr[y+25:y+35, 32:221] = (17, 91, 223)
    if case == 'normal_hit':
        f.bgr[411:421, 32:221] = (17, 91, 223)
    return f


@pytest.mark.parametrize('offset', [9, 10, 12, 14])
def test_swords_first_step_reads_shifted_zero_only_at_summon(offset):
    from naruto_team_raid.member import RaidMember

    f = sliding_swords_board(offset=offset)
    assert RaidMember._bar_at(f, 386) is None
    assert RaidMember._bar_at(f, 396) == (396, 0)
    b = SquadBattle(130, phase=2)
    move = b.step(f, 1.36, None)
    assert move[0] > 535 and move[1] > 850 and 740 < move[2] < 900
    assert not b.hit and b.zeroes == 0 and b.damage_watch.share is None
    assert b.step(sliding_swords_board(), 2.87, None) is None


@pytest.mark.parametrize('case', ['missing0', 'missing1', 'missing2', 'hit0', 'hit1', 'hit2',
                                  'normal_hit', 'late', 'previous', 'far'])
def test_swords_shifted_first_row_does_not_assume_unknown_or_nonzero_is_zero(case):
    from naruto_team_raid.shinobi_war.battle import swords_entry

    f = sliding_swords_board(case, offset=25 if case == 'far' else 10)
    assert swords_entry(f, 1.8 if case == 'late' else 1.36, 1.16 if case == 'previous' else None) is None


@pytest.mark.parametrize('case', [
    None, 'first_missing', 'second_missing', 'last_missing', 'hit', 'other_hit', 'strong', 'late', 'repeat',
])
def test_swords_crossing_names_and_a_dim_teammate_near_the_summon(case, monkeypatch):
    from naruto_team_raid.shinobi_war import battle
    f = summons_at(1020, bottom=633, feet=(406, 620))
    f.mask[360:515, 161:229] = 0
    for name, row in zip(('first', 'second', 'last'), (400, 418, 480)):
        if case != name + '_missing':
            f.mask[row:row+19, 166:217] = markers()['zero_damage']
    if case in ('hit', 'other_hit'):
        row = 418 if case == 'hit' else 433
        f.bgr[row+25:row+35, 32:221] = (17, 91, 223)
    # 蓝色冲击波擦过队友脚圈，常规定位落在队友身上。本号小圈仍然清晰。
    f.hsv[621:631, 701:718] = (92, 170, 243)
    if case == 'strong':
        cv2.ellipse(f.hsv, (663, 639), (62, 20), 0, 0, 360, (92, 170, 243), 9)
    monkeypatch.setattr(battle, 'verified_squad_feet', lambda _: (663, 639))
    move = battle.swords_entry(f, 1.9 if case == 'late' else 1.59, 1.2 if case == 'repeat' else None)
    if case is None:
        assert move and move[0] > 570 and abs(move[1]-826) < 15 and move[2] > 900
    else:
        assert move is None


@pytest.mark.parametrize('case', [
    'overlap', 'offset', 'early', 'late', 'previous', 'flash', 'inactive', 'charge', 'hidden', 'missing',
    'upper', 'middle', 'ally', 'bright', 'hollow', 'broken', 'orange', 'normal', 'shifted', 'last', 'second',
    'wide', 'short', 'two', 'near', 'behind', 'banner',
])
def test_swords_overlapping_names_only_correct_a_clear_lower_start(case, monkeypatch):
    from naruto_team_raid.shinobi_war import battle

    x, y = (408, 620) if case == 'offset' else (414, 610)
    if case == 'upper':
        y = 520
    if case == 'middle':
        y = 578
    f = summons_at(860 if case == 'near' else 1021, bottom=618 if case == 'behind' else 666,
                   feet=None, case=case if case in ('short', 'two', 'wide', 'charge', 'inactive') else None)
    f.mask[360:526, 150:230] = 0
    for row in (418, 480):
        if not ((case == 'missing' and row == 480) or (case == 'hidden' and row == 418)):
            f.mask[row+2:row+21, 166:217] = markers()['zero_damage']
    f.bgr[410:470, 29:221] = (85, 73, 60)
    start = 442 if case == 'offset' else 434
    f.bgr[start:start+12, 29:221] = (8, 7, 13)
    if case == 'broken':
        f.bgr[start+4:start+9, 29:221] = (85, 73, 60)
    if case == 'hollow':
        f.bgr[410:470, 29:221] = 0
    for name, row in [('normal', 386), ('shifted', 396), ('orange', 407), ('second', 433), ('last', 480)]:
        if case == name:
            f.bgr[row+25:row+35, 32:221] = (17, 91, 223)
    color = (105, 202, 142) if case == 'ally' else (92, 140, 244)
    cv2.ellipse(f.hsv, (x, y), (62, 20), 0, 0, 360, color, 9)
    if case == 'bright':
        f.hsv[y-9:y+10, x-40:x+41] = color
    if case == 'banner':
        monkeypatch.setattr(battle, 'brothers_banner', lambda _: True)
    f.impact_flash = case == 'flash'
    t = {'early': 1.09, 'late': 1.8}.get(case, 1.219)
    result = battle.swords_entry(f, t, .8 if case == 'previous' else None)
    if case not in ('overlap', 'offset'):
        assert result is None
        return
    assert result == battle.approach((x, y), (1021, 650))
    fight = SquadBattle(130, phase=2)
    assert fight.step(f, t, None) == result
    assert not fight.hit and not fight.zeroes and fight.damage_watch.share is None
    assert fight.step(f, 1.69, None) is None


@pytest.mark.parametrize('case', [
    'joined', 'filled', 'bright', 'no_left', 'no_bottom', 'no_right', 'teammate_hit',
    'missing', 'centered', 'too_wide', 'charge',
])
def test_swords_summon_can_separate_a_dark_ally_ring_from_the_left_of_the_base(case):
    from naruto_team_raid.shinobi_war.battle import _swords_summon
    f = summons_at(feet=(408, 578), case='empty')
    for row in (433, 480):
        if case != 'missing' or row != 433:
            f.mask[row:row+19, 166:217] = markers()['zero_damage']
    if case == 'teammate_hit':
        f.bgr[458:468, 32:221] = (17, 91, 223)
    if case == 'charge':
        f.mask |= screen('war_charge')[:, :, 0] > 0
    # 光柱下沿与前排队友的暗蓝圈相连，三行尚未出伤。真正的目标在上端光柱下。
    img = f.hsv
    cx = 823 if case == 'centered' else 886
    right = 1125 if case == 'too_wide' else 1081
    img[597:646, 711:right] = (108, 130, 247)
    img[285:606, cx-62:cx+62] = (108, 162, 247)
    img[304:602, cx-40:cx+40] = (114, 50, 253)
    color = (92, 150, 248) if case == 'bright' else (103, 157, 216)
    cv2.ellipse(img, (642, 592), (76, 29), 0, 0, 360, color, -1 if case == 'filled' else 10)
    # 只让一段弧变亮，保持蓝光区域的宽高不变。
    if case == 'no_left':
        img[560:623, 550:592, 2] = 251
    if case == 'no_bottom':
        img[604:635, 580:696, 2] = 251
    if case == 'no_right':
        img[551:615, 680:732, 2] = 251
    assert _swords_summon(f) is None
    if case in ('joined', 'charge'):
        assert _swords_summon(f, allow_wide=True) == (886, 630)
        battle = SquadBattle(130, phase=2)
        move = battle.step(f, 1.14, (480, 0))
        if case == 'charge':
            assert move == 'wait'
        else:
            assert move[0] > 560 and move[1] > 850
    else:
        assert _swords_summon(f, allow_wide=True) is None


@pytest.mark.parametrize('case', [None, 'flat', 'split', 'side', 'too_wide', 'short', 'dull'])
def test_swords_broad_summon_base_requires_one_bright_vertical_column(case):
    from naruto_team_raid.shinobi_war.battle import _swords_summon
    f = summons_at(feet=(404, 618), case='empty')
    image = f.hsv
    x, bottom = 972, 694
    half = 254 if case == 'too_wide' else 237
    start = 399 if case == 'short' else 306
    blue, bright = (108, 162, 247), (114, 50, 253)
    image[bottom-57:bottom, x-half:x+half] = blue
    if case == 'flat':
        image[start:start+20, x-half:x+half] = blue
    left = x-196 if case == 'side' else x-25
    image[start:bottom, left:left+120] = blue
    if case != 'dull':
        image[start+18:bottom-38, left+15:left+100] = bright
    if case == 'split':
        image[start:start+100, x-167:x-133] = blue
        image[start+99:start+104, x-167:x] = blue
    if case is None:
        assert _swords_summon(f, allow_wide=True) == (1007, 650)
        fight = SquadBattle(130, phase=2)
        dx, dy, ms = fight.step(f, 1.52, (433, 0))
        assert dx > 570 and 826 < dy < 880 and ms > 875
        assert fight.step(f, 3.1, (433, 0)) is None
    else:
        assert _swords_summon(f, allow_wide=True) is None


@pytest.mark.parametrize('case', [
    'clear', 'early', 'moved', 'banner', 'impact', 'charge', 'inactive', 'missing', 'teammate',
    'last_hit', 'dim', 'left_only', 'right_only', 'solid', 'lower', 'near', 'empty',
])
@pytest.mark.parametrize('lane', [538, 578])
def test_swords_spawn_uses_both_visible_arcs_before_teammates_cover_them(case, lane):
    from naruto_team_raid.shinobi_war.battle import swords_entry

    f = summons_at(800 if case == 'near' else 1015, bottom=628, feet=None, case=case)
    for y in (433, 480):
        if y != 433 or case != 'missing':
            f.mask[y+2:y+21, 169:220] = markers()['zero_damage']
    if case == 'last_hit':
        f.bgr[507:514, 32:48] = (17, 91, 223)
    if case == 'banner':
        f.hsv[290:398, 290:1110] = (15, 188, 229)
        f.hsv[398:464, 290:1110] = (0, 0, 235)
    y = 617 if case == 'lower' else lane
    cyan = (92, 170, 135 if case == 'dim' else 244)
    cv2.ellipse(f.hsv, (402, y), (62, 20), 0, 0, 360, cyan, 8)
    # 队友的衣袍遮住了中段，只能看见本号青圈两侧。
    if case != 'solid':
        f.hsv[y-28:y+29, 369:436] = 0
    if case == 'left_only':
        f.hsv[y-28:y+29, 402:475] = 0
    if case == 'right_only':
        f.hsv[y-28:y+29, 328:402] = 0
    move = swords_entry(f, .85 if case == 'early' else .93, .8 if case == 'moved' else None)
    if case == 'clear':
        assert move and move[0] > 550 and 900 < move[2] <= 1050
        low, high = (870, 927) if lane == 538 else (846, 870)
        assert low < move[1] < high
        assert SquadBattle(130, phase=2).step(f, .93, (386, 0)) == move
        assert swords_entry(f, 1.39, None) == move
    else:
        assert move is None


@pytest.mark.parametrize('case', [
    'left', 'right', 'offset', 'top_only', 'left_only', 'right_only', 'solid', 'wrong_height',
    'no_light', 'weak', 'central', 'other_light', 'scattered', 'no_bottom', 'no_front', 'bright_bottom',
    'bright_front', 'other', 'empty', 'teammate', 'unknown', 'short', 'charge', 'inactive',
    'near', 'early', 'late', 'banner', 'moved', 'flash',
])
def test_swords_shaded_spawn_needs_both_outer_arcs_and_two_dim_teammates(case):
    from naruto_team_raid.shinobi_war.battle import swords_entry

    f = summons_at(825 if case == 'near' else 1045, bottom=618, feet=None, case=case)
    for y in (433, 480):
        if case != 'unknown' or y != 433:
            f.mask[y+2:y+21, 166:217] = markers()['zero_damage']
    x, y = (393, 528) if case == 'offset' else (412, 539)
    if case == 'wrong_height':
        y = 492
    # 大圈在衣袍两侧只剩暗弧，小圈只露出一小段亮青色。
    dim, cyan = (101, 133, 139), (92, 160, 244)
    if case == 'solid':
        f.hsv[y-38:y+39, x-104:x+105] = dim
    else:
        cv2.ellipse(f.hsv, (x, y), (98, 32), 0, 0, 360, dim, 6)
        f.hsv[y-36:y+37, x-43:x+44] = 0
    if case == 'left_only':
        f.hsv[y-38:y+39, x:x+105] = 0
    if case == 'right_only':
        f.hsv[y-38:y+39, x-104:x] = 0
    if case != 'no_light':
        light = x if case == 'central' else x+68 if case == 'right' else x-68
        cv2.circle(f.hsv, (light, y), 2 if case == 'weak' else 3, cyan, -1)
    if case == 'other_light':
        cv2.circle(f.hsv, (x, y), 6, cyan, -1)
    if case == 'scattered':
        f.hsv[y-14:y+15, x-83:x-54] = 0
        f.hsv[y-8:y+9:4, x-76:x-59:4] = cyan
    for label, point in [('front', (x+156, y+47)), ('bottom', (x, y+88))]:
        if case not in ('top_only', 'no_' + label):
            cv2.ellipse(f.hsv, point, (72, 23), 0, 0, 360, dim, 6)
            if case == 'bright_' + label:
                cv2.circle(f.hsv, point, 8, cyan, -1)
    if case == 'banner':
        f.hsv[290:398, 290:1110] = (15, 188, 229)
        f.hsv[398:464, 290:1110] = (0, 0, 235)
    if case == 'other':
        f = summons_at(1045, bottom=618, feet=None, case='rank')
    if case == 'flash':
        f.impact_flash = True
        assert SquadBattle(130, phase=2).step(f, 1.55, (386, 0)) is None
        return
    t = .85 if case == 'early' else 1.84 if case == 'late' else 1.55
    move = swords_entry(f, t, 1 if case == 'moved' else None)
    if case in ('left', 'right', 'offset'):
        assert move and move[0] > 570 and 875 < move[1] < 907 and 950 < move[2] <= 1050
        assert SquadBattle(130, phase=2).step(f, t, (386, 0)) == move
    else:
        assert move in (None, 'wait')


@pytest.mark.parametrize('case', ['arcs', 'weak_left', 'weak_right', 'center', 'bright_center', 'hit'])
def test_swords_spawn_partial_middle_requires_two_strong_arcs(case):
    from naruto_team_raid.shinobi_war.battle import swords_entry

    f = summons_at(1031, bottom=666, feet=None, case='teammate' if case == 'hit' else None)
    for row in (433, 480):
        f.mask[row+2:row+21, 169:220] = markers()['zero_damage']
    # 外沿对称可见，队友的衣摆下还露出少量亮青色。
    cyan = (92, 170, 244)
    cv2.ellipse(f.hsv, (410, 580), (62, 20), 0, 0, 360, cyan, 8 if case == 'bright_center' else 4)
    f.hsv[552:609, 377:444] = 0
    f.hsv[597:603, 407:414] = cyan
    if case == 'weak_left':
        f.hsv[552:609, 338:358] = 0
    if case == 'weak_right':
        f.hsv[552:609, 462:482] = 0
    if case == 'center':
        f.hsv[597:603, 405:415] = cyan
    if case == 'bright_center':
        f.hsv[597:604, 405:415] = cyan
    move = swords_entry(f, .95, None)
    if case == 'arcs':
        assert move and 570 < move[0] < 590 and 880 < move[1] < 910 and 940 < move[2] < 1020
        assert SquadBattle(130, phase=2).step(f, 1.47, (386, 0)) == move
    else:
        assert move is None


@pytest.mark.parametrize('case', [
    'clear', 'no_other', 'bright_other', 'alongside', 'faint', 'single', 'no_base', 'spill',
    'unknown', 'hit', 'charge', 'late', 'moved', 'banner',
])
def test_swords_entry_uses_upper_cyan_arc_when_lower_teammate_wins_ring_match(case):
    from naruto_team_raid.shinobi_war.battle import swords_entry

    f = summons_at(1006, bottom=666, feet=None, case='teammate' if case == 'hit' else case)
    for row in (433, 480):
        if row != 480 or case != 'unknown':
            f.mask[row+2:row+21, 169:220] = markers()['zero_damage']
    if case == 'banner':
        f.hsv[290:398, 290:1110] = (15, 188, 229)
        f.hsv[398:464, 290:1110] = (0, 0, 235)
    # 上排只露出左右青弧和下沿的一截。下排队友的深蓝圈完整，普通模板会优先匹配它。
    cyan = (91, 165, 175 if case == 'faint' else 242)
    cv2.ellipse(f.hsv, (406, 580), (62, 20), 0, 10, 164, cyan, 5)
    f.hsv[580:615, 370:394] = 0
    f.hsv[580:615, 417:457] = 0
    if case == 'single':
        f.hsv[555:615, 440:484] = 0
    if case == 'no_base':
        f.hsv[592:610, 380:435] = 0
    if case == 'spill':
        f.hsv[570:590, 388:425] = cyan
    f.feet = (551 if case == 'alongside' else 410, 640)
    if case != 'no_other':
        color = cyan if case == 'bright_other' else (105, 221, 202)
        cv2.ellipse(f.hsv, f.feet, (62, 20), 0, 0, 360, color, 8)
    result = swords_entry(f, 1.82 if case == 'late' else 1.13, .8 if case == 'moved' else None)
    if case == 'clear':
        assert result and result[0] > 560 and result[1] > 865 and result[2] >= 900
        assert SquadBattle(130, phase=2).step(f, 1.13, (386, 0)) == result
    elif case in ('late', 'moved'):
        assert result == 'wait'
    else:
        assert result is None


@pytest.mark.parametrize('case', ['strike', 'pink', 'mirrored', 'small', 'solid', 'high', 'dull', 'charge'])
def test_swords_attack_when_red_strike_appears_before_summon_fades(case):
    f = summons_at(724, bottom=653, feet=None, case=case)
    mark = np.array([(0, 30), (82, 0), (98, 0), (42, 30), (64, 45), (35, 45)], np.int32)
    if case == 'small':
        mark //= 2
    if case == 'mirrored':
        mark[:, 0] = 98 - mark[:, 0]
    if case == 'solid':
        mark = np.array([(0, 0), (0, 45), (98, 45), (98, 0)], np.int32)
    mark += (418, 340 if case == 'high' else 545)
    cv2.fillPoly(f.hsv, [mark], (177 if case == 'pink' else 3, 155, 85 if case == 'dull' else 224))
    fight = SquadBattle(130, phase=2)
    fight.last_move = 1.16
    action = fight.step(f, 3.1, (386, 0))
    assert action == (None if case in ('strike', 'pink') else 'wait')


def test_swords_entry_approaches_current_summon_before_casting():
    from naruto_team_raid.shinobi_war.battle import _swords_summon

    f = summons_at()
    assert _swords_summon(f) == (848, 626)
    b = SquadBattle(130, phase=2)
    assert b.step(f, 0, None) == 'wait'
    dx, dy, ms = b.step(f, 1.3, (386, 0))
    assert dx > 540 and dy > 826 and 550 < ms < 870
    assert b.step(summons_at(660, feet=None), 2.9, (480, 0)) == 'wait'
    assert b.step(f, 3.4, (480, 0)) is None
    assert b.step(f, 4.1, (480, 0)) is None


@pytest.mark.parametrize('case', ['wide', 'short', 'dark', 'two', 'empty', 'teammate', 'inactive',
                                  'health', 'hit', 'prior', 'rank', 'impact', 'late'])
def test_swords_summon_never_suppresses_normal_combat(case):
    b = SquadBattle(130, phase=2)
    b.last_move = 1.3
    if case == 'prior':
        b.hit = True
    f = summons_at(case=case)
    assert b.step(f, 3.5 if case == 'late' else 2.8, (480, 8 if case == 'hit' else 0)) is None


@pytest.mark.parametrize('feet', [(492, 504), (481, 535), (480, 602), (820, 490), None])
def test_swords_entry_fixes_only_a_clear_upper_lane_miss(feet):
    b = SquadBattle(130, phase=2)
    b.last_move = 1.3
    f = summons_at(750, bottom=638, feet=feet)
    move = b.step(f, 2.7, (480, 0))
    if feet == (492, 504):
        assert move[0] > 328 and move[1] > 960
        assert b.step(f, 3.1, (480, 0)) == 'wait'
    else:
        assert move == 'wait'
    assert b.step(f, 3.42, (480, 0)) is None


def test_swords_summon_never_overrides_charge_or_reuses_a_vanished_column():
    b = SquadBattle(130, phase=2)
    b.last_move = 1.3
    assert b.step(summons_at(case='charge'), 2.6, (480, 0)) == 'wait'
    assert b.charge.warned == 2.6
    assert b.step(summons_at(case='empty'), 2.9, (480, 0)) is None


def zero_in_swords(frame, phase=2):
    fight = SquadBattle(130, phase=phase)
    for at in (4, 5.1):
        assert fight.step(frame, at, (480, 0)) is None
    return fight, fight.step(frame, 6.2, (480, 0))


def partial_sword_ring(target=(857, 587), *, case='clear'):
    f = sword_scene((400, 578), target, teammate=case == 'teammate', mark=case != 'hidden')
    f.attack_button = case != 'buttons'
    f.feet = None
    # 远景青圈的上半和下弧中央被盖，只剩左右两段。
    f.bgr[520:590, 300:500] = 0
    f.bgr[540:610, 374:426] = 0
    if case == 'side':
        f.bgr[520:610, 440:500] = 0
    if case == 'flash':
        f.impact_flash = True
    return f


@pytest.mark.parametrize('case', ['clear', 'teammate', 'side', 'hidden', 'buttons', 'flash', 'late',
                                  'different', 'gap', 'near', 'below', 'hit', 'missing'])
def test_swordsmen_partial_ring_needs_consecutive_feet_and_clear_same_lane_enemy(case):
    from naruto_team_raid.pursuit import verified_squad_feet

    fight, step = zero_in_swords(sword_scene((520 if case == 'different' else 396, 576)))
    assert step is None
    if case == 'gap':
        assert fight.step(sword_scene(), 6.7, (480, 0)) is None
    target = {'near': (566, 578), 'below': (857, 686), 'missing': None}.get(case, (857, 587))
    frame = partial_sword_ring(target, case=case)
    assert verified_squad_feet(frame) is None
    step = fight.step(frame, 8.4 if case == 'late' else 7.45, (480, 3 if case == 'hit' else 0))
    if case == 'clear':
        assert step[0] > 520 and abs(step[1] - 826) < 30
    else:
        assert step is None


@pytest.mark.parametrize('case', ['crossed', 'ahead', 'early', 'vanished', 'hit', 'gap', 'charge', 'ally'])
def test_swordsmen_only_turn_early_for_reconfirmed_crossing_after_three_more_zeroes(case):
    fight, step = zero_in_swords(sword_scene((396, 576)))
    assert step is None
    assert fight.step(partial_sword_ring(), 7.45, (480, 0))[0] > 520
    assert fight.step(sword_scene(), 8.5, (480, 0)) is None
    assert fight.step(sword_scene(), 9.5, None if case == 'gap' else (480, 0)) is None
    target = {'ahead': (868, 586), 'vanished': None}.get(case, (425, 683))
    f = sword_scene((406 if case == 'ahead' else 859, 534), target,
                    teammate=case == 'ally', warning=case == 'charge')
    f.attack_button = True
    move = fight.step(f, 10 if case == 'early' else 11.21, (480, 7 if case == 'hit' else 0))
    if case == 'crossed':
        assert move[0] < 200 and move[1] > 900
    elif case == 'charge':
        assert fight.charge.warned == 11.21 and move == 'wait'
    else:
        assert move is None


@pytest.mark.parametrize('x,y', [(406, 538), (429, 508), (449, 550)])
def test_swordsmen_far_upper_spawn_does_not_start_by_running_higher(x, y):
    f = sword_scene((x, y))
    f.feet = None
    dx, dy, ms = SquadBattle(130, phase=2).step(f, 1.3, (480, 0))
    assert dx > 520 and dy >= 826 and 650 < ms <= 900


@pytest.mark.parametrize('phase', [1, 2, None])
@pytest.mark.parametrize('x,side', [(942, -1), (1343, -1), (626, 0), (312, 1)])
def test_swordsmen_zero_above_target_rechecks_both_axes_even_before_map(phase, x, side):
    f = sword_scene((x, 502))
    fight, (dx, dy, ms) = zero_in_swords(f, phase)
    assert np.sign(dx - 328) == side and dy > 826 and 360 <= ms <= 1050
    assert not fight.retries
    for at in (7.4, 8.6, 10.2, 12, 15, 19):
        assert fight.step(sword_scene(), at, (480, 0)) is None
    assert fight.last_move == 6.2 and fight.retries == 0


@pytest.mark.parametrize('feet,target', [((970, 504), (437, 713)), ((664, 502), (581, 675)),
                                         ((422, 637), (860, 534))])
def test_swordsmen_priority_to_visible_lower_or_upper_enemy(feet, target):
    from naruto_team_raid.shinobi_war.battle import _swords_target

    f = sword_scene(feet, target)
    x, y = _swords_target(f)
    assert abs(x - target[0]) <= 4 and abs(y - target[1]) <= 4
    _, (dx, dy, ms) = zero_in_swords(f)
    assert (dx - 328) * (target[0] - feet[0]) > 0
    assert (dy - 826) * (target[1] - feet[1]) > 0 and 360 <= ms <= 1050


@pytest.mark.parametrize('condition', ['unknown', 'ally', 'close', 'center', 'obscured', 'stale', 'missing'])
def test_swordsmen_no_alternating_when_position_is_unproven(condition):
    f = sword_scene((976, 504), (991, 537)) if condition == 'close' else sword_scene()
    if condition == 'ally':
        f = sword_scene((1330, 502), (431, 694), teammate=True)
        f.feet = (1330, 502)
    elif condition == 'center':
        f = sword_scene((637, 595))
    elif condition == 'obscured':
        f = zetsu_impact()
    fight = SquadBattle(130, phase=2)
    for at in (3, 4.2, 5.5, 10, 15, 20):
        if condition == 'stale' and at == 3:
            current = sword_scene((1343, 502))
        elif condition == 'missing':
            current = sword_scene((1343, 502), (533, 697))
        else:
            current = f
        assert fight.step(current, at, None if condition == 'missing' else (480, 0)) is None
    assert fight.retries == 0 and fight.last_move is None


@pytest.mark.parametrize('kind', ['bar', 'charge', 'skill', 'no_rim', 'no_core', 'partial', 'portrait'])
def test_swordsmen_ignore_ui_and_incomplete_or_wrong_color_rings(kind):
    from naruto_team_raid.shinobi_war.battle import _swords_target

    f = sword_scene(target=(543, 645))
    if kind in ('no_rim', 'no_core'):
        color = (12, 138, 254) if kind == 'no_rim' else (5, 15, 240)
        cv2.ellipse(f.bgr, (543, 645), (84, 26), 0, 0, 360, color, -1)
    elif kind == 'partial':
        f.bgr[610:685, 570:] = 0
    elif kind == 'charge':
        f = charge(573, 689)
    elif kind == 'bar':
        f = sword_scene(target=(777, 752))
        f.bgr[738:754, 260:810] = (5, 15, 240)
    else:
        f = sword_scene(target=(1254, 486) if kind == 'skill' else (109, 468))
    assert _swords_target(f) is None


def ranked_swords_arrow(case='covered'):
    f = sword_scene(warning=case == 'charge', mark=case != 'other')
    f.attack_button = case != 'inactive'
    f.impact_flash = case == 'flash'
    # 左箭头穿过首行名字和进度条，首个尖角在名字上方，另一翼在橙条下方。
    points = np.array([(102, 375), (44, 412), (102, 449), (89, 412)])
    if case == 'shift':
        points[:, 0] += 15
    if case == 'reverse':
        points[:, 0] = 146 - points[:, 0]
    orange = (22, 110, 238)
    if case != 'absent':
        cv2.fillPoly(f.bgr, [points], orange)
    if case not in ('clear', 'earth'):
        f.bgr[388:409, 22:120] = 0
    if case == 'earth':
        f.bgr[434:450, 18:129] = 0
        area = f.bgr[374:448, 15:129]
        area[area[:, :, 2] == 0] = (53, 100, 142)
    if case == 'upper':
        f.bgr[421:454, 15:129] = 0
    if case == 'lower':
        f.bgr[370:410, 15:129] = 0
    if case == 'flat':
        f.bgr[422:450, 56:98] = orange
    if case in ('opposite', 'dim'):
        points[:, 0] = 1331 - points[:, 0]
        cv2.fillPoly(f.bgr, [points], (7, 49, 94) if case == 'dim' else orange)
    if case != 'no_bar':
        f.bgr[411:421, 32:221] = (18, 83, 224)
    return f


@pytest.mark.parametrize('first,last', [('clear', 'covered'), ('covered', 'covered'), ('clear', 'earth')])
@pytest.mark.parametrize('row', [433, 480])
def test_swords_zero_damage_follows_two_left_arrows_behind_the_scoreboard(first, last, row):
    from naruto_team_raid.pursuit import enemy_side

    fight = SquadBattle(130, phase=2)
    fight.zeroes = 6
    assert fight.step(ranked_swords_arrow(first), 16.7, (row, 0)) is None
    end = ranked_swords_arrow(last)
    assert enemy_side(end) is None
    assert fight.step(end, 17.7, (row, 0)) == (52, 849, 920)
    assert fight.step(end, 18.7, (row, 0)) is None


@pytest.mark.parametrize('case', [
    'upper', 'lower', 'reverse', 'shift', 'flat', 'absent', 'dim', 'opposite', 'charge', 'flash',
    'other', 'no_bar', 'inactive', 'leader', 'early', 'brief', 'progress', 'missing', 'stale', 'phase',
])
def test_swords_scoreboard_cannot_invent_a_turn(case):
    fight = SquadBattle(130, phase=3 if case == 'phase' else 2)
    fight.zeroes = 1 if case == 'brief' else 6
    t = 5 if case == 'early' else 16.7
    assert fight.step(ranked_swords_arrow('clear'), t, (480, 0)) is None
    damage = {'leader': (386, 0), 'missing': None, 'progress': (480, 25)}.get(case, (480, 0))
    move = fight.step(ranked_swords_arrow(case), t + (3.1 if case == 'stale' else 1), damage)
    assert move == ('wait' if case == 'charge' else None)


@pytest.mark.parametrize('case', [
    'clear', 'charge', 'flash', 'late', 'moved', 'chased', 'cooldown', 'gone', 'progress', 'right',
])
def test_swords_scoreboard_left_arrow_can_share_a_right_wall_sighting(case, monkeypatch):
    fight = SquadBattle(130, phase=2)
    fight.zeroes = 6
    if case == 'chased':
        fight.chase.next_move = 10.5
    if case == 'cooldown':
        fight.last_move = 10.5
    if case == 'right':
        monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda _: 'right')
    first = swords_clipped(case='no_rim' if case == 'gone' else case)
    arrow = ranked_swords_arrow()
    first.bgr[355:466, 15:224] = arrow.bgr[355:466, 15:224]
    first.hsv[355:466, 15:224] = arrow.hsv[355:466, 15:224]
    assert fight.step(first, 14, (480, 0)) == ('wait' if case == 'charge' else None)
    if case == 'clear':
        assert fight.chase.side == 'left'
    if case == 'right':
        monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda _: None)
    last = swords_clipped(632 if case == 'moved' else 602)
    move = fight.step(last, 17 if case == 'late' else 15, (480, 20 if case == 'progress' else 0))
    if case == 'clear':
        assert move and move[0] < 90 and 815 < move[1] < 850 and move[2] >= 900
    else:
        assert move is None


def test_swordsmen_stop_reversing_during_charge_and_follow_current_arrows(monkeypatch):
    fight = SquadBattle(130, phase=2)
    f = sword_scene((1029, 497), warning=True)
    for at in (12, 13, 14.5, 15.9):
        assert fight.step(f, at, (480, 0)) == 'wait'
    for at in (16.3, 17.5, 18.6):
        assert fight.step(f, at, (480, 0)) is None
    monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda _: 'right')
    assert fight.step(f, 19.7, (480, 0)) is None
    assert fight.step(f, 20.8, (480, 0)) == (603, 849, 920)
    monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda _: None)
    for at in (22, 23.3, 27.3):
        assert fight.step(sword_scene((904, 504)), at, (480, 0)) is None
    assert fight.step(sword_scene((904, 504)), 28.5, (480, 97)) is None


@pytest.mark.parametrize('moving', [True, False])
def test_swordsmen_after_first_hit_only_recheck_if_low_share_stops_rising(moving):
    f = sword_scene((667, 502), (575, 675))
    for row, width in ((386, 189), (433, 130)):
        f.bgr[row+27:row+34, 32:32+width] = (18, 83, 224)
    fight = SquadBattle(130, phase=2)
    assert fight.step(f, 5, (480, 42)) is None
    assert fight.step(f, 6.3, (480, 39)) is None
    move = fight.step(f, 8.2, (480, 55 if moving else 39))
    if moving:
        assert move is None and not fight.damage_watch.active
    else:
        assert fight.damage_watch.active and move[0] < 328 and move[1] > 826


def test_swordsmen_low_share_keeps_attack_when_in_range():
    f = sword_scene((626, 504), (710, 546))
    for row, width in ((386, 189), (433, 131)):
        f.bgr[row+27:row+34, 32:32+width] = (18, 83, 224)
    fight = SquadBattle(130, phase=2)
    for at in (5, 6.7, 8.4, 12.2, 15.8):
        assert fight.step(f, at, (480, 37)) is None
    assert fight.damage_watch.active and fight.last_move is None


@pytest.mark.parametrize('part', ['clear', 'top', 'bottom', 'left', 'right', 'middle', 'outside'])
def test_upper_swordsmen_keep_small_ring_only_if_both_arcs_remain(monkeypatch, part):
    from naruto_team_raid.shinobi_war import battle

    x, y = (942, 654 if part == 'outside' else 502)
    f = sword_scene((x, y))
    ring = f.hsv[y-30:y+31, x-70:x+71]
    if part == 'top':
        ring[:19] = 0
    elif part == 'bottom':
        ring[-19:] = 0
    elif part == 'left':
        ring[:, :38] = 0
    elif part == 'right':
        ring[:, -38:] = 0
    elif part == 'middle':
        ring[21:-21, 42:-42] = (92, 120, 247)
    monkeypatch.setattr(battle, 'small_player_feet', lambda *_: (x, y))
    assert battle._upper_swords_feet(f) == ((x, y) if part == 'clear' else None)


def test_compressed_charge_warning_only_blocks_recovery(monkeypatch):
    f = sword_scene((1034, 504))
    original = f.locate
    monkeypatch.setattr(f, 'locate',
                        lambda key, *a: (.83, (0, 0)) if key == 'war_charge' else original(key, *a))
    fight, step = zero_in_swords(f)
    assert not step and fight.charge.warned is None and fight.last_move is None
    assert fight.step(sword_scene((1034, 504)), 7.5, (480, 0))[0] < 328


def charge(*rows, warning=True, feet=None):
    image = screen('war_charge') if warning else screen()
    for y in rows:
        image[y:y + 7, 200:1270] = (60, 54, 135)
    frame = Frame(image)
    frame.feet = feet
    return frame


@pytest.mark.parametrize('start,goal', [(522, 555), (403, 1057)])
def test_charge_waits_for_two_red_edges_then_dodges_once(start, goal):
    fight = SquadBattle(130)
    assert fight.step(charge(), 12, (386, 140)) == 'wait'
    assert fight.step(charge(start), 13, (386, 140)) == 'wait'
    band = charge(start, start + 116)
    assert fight.step(band, 15, (386, 140)) == (328, goal, 840)
    assert fight.mechanic_move == '躲避西瓜山冲撞'
    assert fight.step(band, 16, (386, 140)) == 'wait'
    assert fight.mechanic_move is None
    assert fight.step(charge(warning=False), 17, (386, 140)) is None
    assert fight.step(band, 17.5, (386, 140)) is None
    assert fight.step(band, 38, (386, 140)) == (328, goal, 840)


def test_charge_does_not_cross_back_into_the_band_or_block_forever():
    charge_move = FugukiCharge()
    assert charge_move.step(charge(522, 638, warning=False), 1) is None
    assert charge_move.step(charge(522, 638, feet=(570, 413)), 2) == 'wait'
    assert charge_move.step(charge(522, 569), 3) == 'wait'
    assert charge_move.step(charge(522, 596, 706), 4) == 'wait'
    assert charge_move.step(charge(), 7) is None


@pytest.mark.parametrize('level', [110, 140])
def test_other_raids_ignore_war_charge(level):
    assert SquadBattle(level).step(charge(522, 638), 0, None) is None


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


def test_kinkaku_remembers_split_spawn_ring_behind_grey_skill_before_ally_moves():
    frame = spawn(ready=False)
    for x in (886, 1008):
        frame.bgr[720:733, x:x+37] = (255, 210, 20)
    battle = KinkakuBattle()
    assert battle.step(frame, .2, None) == 'wait'
    move = battle.step(spawn(180), 1.2, (480, 0))
    assert move[0] < 228 and move[1] < 826


@pytest.mark.parametrize('x', (886, 1008))
def test_kinkaku_single_small_flash_does_not_force_left_turn(x):
    frame = spawn(ready=False)
    frame.bgr[720:733, x:x+37] = (255, 210, 20)
    battle = KinkakuBattle()
    assert battle.step(frame, .2, None) == 'wait'
    assert battle.step(spawn(), 1.2, (480, 0)) == (318, 557, 614)


@pytest.mark.parametrize('missing', [None, 'left', 'top', 'bottom', 'flash', 'skill', 'ally'])
def test_kinkaku_far_right_spawn_requires_both_sides_of_grey_skill(missing):
    frame = spawn(ready=False)
    blue = (255, 130, 5) if missing == 'ally' else (255, 210, 20)
    if missing != 'left':
        frame.bgr[696:706, 1068:1071] = blue
    if missing != 'top':
        frame.bgr[687:692, 1179:1189] = blue
    if missing != 'bottom':
        frame.bgr[737:742, 1174:1204] = blue
    if missing == 'flash':
        frame.bgr[686:741, 1170:1218] = blue
    if missing == 'skill':
        frame.bgr[700:744, 1110:1158] = (10, 30, 220)
    battle = KinkakuBattle()
    assert battle.step(frame, 0, None) == 'wait'
    move = battle.step(spawn(), 1.3, (480, 0))
    if missing:
        assert move == (318, 557, 614)
    else:
        assert move[0] < 200 and move[1] < 735
        assert battle.step(spawn(), 2.4, (480, 0)) is None


@pytest.mark.parametrize('case', [
    'clear', 'left', 'upper', 'lower', 'ally', 'filled', 'ready', 'second', 'other', 'right',
])
def test_kinkaku_spawn_between_grey_buttons_beats_larger_teammate_reflection(case):
    frame = spawn(ready=False)
    # 左边队友的一段蓝圈面积更大，右边本号的三段亮弧被脚和技能键分隔。
    frame.bgr[707:733, 428:481] = (205, 153, 28)
    glow = (205, 153, 28) if case == 'ally' else (250, 241, 106)
    if case != 'left':
        frame.bgr[689:701, 1021:1041] = glow
    if case != 'upper':
        frame.bgr[681:692, 1065:1085] = glow
    if case != 'lower':
        frame.bgr[735:746, 1056:1079] = glow
    if case == 'filled':
        frame.bgr[701:721, 1064:1084] = glow
    if case == 'ready':
        frame.bgr[700:744, 1110:1158] = (20, 30, 220)
    if case == 'second':
        frame.bgr[701:740, 962:995] = (20, 30, 220)
    if case == 'right':
        frame.bgr[707:725, 1192:1210] = glow
    if case == 'other':
        frame.bgr[707:733, 428:481] = glow
    battle = KinkakuBattle()
    assert battle.step(frame, 0, (386, 0)) == 'wait'
    assert battle.step(spawn(ready=False), 1.1, None) == 'wait'
    move = battle.step(spawn(ready=False), 2.67, (480, 0))
    if case == 'clear':
        assert move[0] < 200 and move[1] < 735
        assert battle.step(spawn(), 3.1, (480, 0)) is None
    else:
        assert move == (318, 557, 614)


def test_unavailable_skill_does_not_leave_player_waiting():
    assert KinkakuBattle().step(spawn(ready=False), 2.4, None) == (318, 557, 614)


def at_edge(x, *, color=(255, 230, 40), y=522, lower=True):
    image = spawn().bgr
    cv2.ellipse(image, (x, y), (84, 28), 0, 0, 360, color, 10)
    if not lower:
        image[y + 7:y + 56] = 0
    return Frame(image)


def beast_start_ring(x, *, ready=False, color=(255, 230, 40), y=712):
    f = spawn(ready=ready)
    cv2.ellipse(f.bgr, (x, y), (84, 28), 0, 0, 360, color, 10)
    return f


@pytest.mark.parametrize('first, second', [(418, 352), (352, 322), (387, 315)])
def test_kinkaku_moves_diagonally_when_camera_shifts_own_ring_left(first, second):
    battle = KinkakuBattle()
    assert battle.step(spawn(498, ready=False), 0, None) == 'wait'
    assert battle.step(beast_start_ring(first), 1.09, (386, 0)) == 'wait'
    move = battle.step(beast_start_ring(second, ready=True), 1.62, (386, 0))
    assert move[0] > 430 and move[1] < 700
    assert battle.step(beast_start_ring(310, ready=True), 2.1, (386, 0)) is None


@pytest.mark.parametrize('case', ['once', 'dark', 'flash', 'another', 'backwards', 'wrong_lane',
                                  'stale', 'covered', 'unknown'])
def test_kinkaku_preserves_central_spawn_without_a_clear_leftward_pan(case):
    battle = KinkakuBattle()
    assert battle.step(spawn(498, ready=False), 0, None) == 'wait'
    first = beast_start_ring(277 if case == 'backwards' else 362)
    if case == 'once':
        first = spawn(ready=False)
    assert battle.step(first, .32 if case == 'stale' else 1.09, (386, 0)) == 'wait'
    color = (255, 130, 5) if case == 'dark' else (255, 230, 40)
    f = beast_start_ring(322, ready=True, color=color, y=650 if case == 'wrong_lane' else 712)
    if case == 'flash':
        f.impact_flash = True
    if case == 'covered':
        f.bgr[670:755, 205:450] = color
    if case == 'another':
        cv2.ellipse(f.bgr, (620, 712), (84, 28), 0, 0, 360, color, 10)
    damage = None if case == 'unknown' else (386, 0)
    assert battle.step(f, 1.62, damage) == (318, 557, 614)


@pytest.mark.parametrize('x,side', [(1252, -1), (1070, -1), (306, 1)])
@pytest.mark.parametrize('moved', [False, True])
def test_opening_rechecks_current_ring_once_when_pushed_away_at_zero_damage(x, side, moved):
    battle = KinkakuBattle()
    assert battle.step(spawn(550, ready=moved), 1.1, (386, 0)) == ((318, 557, 614) if moved else 'wait')
    move = battle.step(at_edge(x), 2.9, (433, 0))
    assert (move[0] - 328) * side > 200
    assert abs(move[1] - 826) < 50
    assert battle.step(at_edge(x), 3.8, (433, 0)) is None


@pytest.mark.parametrize('damage', [None, (480, 38)])
def test_opening_correction_requires_current_zero_damage(damage):
    battle = KinkakuBattle()
    battle.step(spawn(550), 1.1, (386, 0))
    assert battle.step(at_edge(1250), 2.9, damage) is None


@pytest.mark.parametrize('options', [
    {'color': (255, 130, 5)}, {'color': (190, 165, 20)}, {'lower': False}, {'y': 715}, {'x': 730},
])
def test_teammate_flash_or_spawn_position_does_not_interrupt_opening(options):
    battle = KinkakuBattle()
    battle.step(spawn(550), 1.1, (386, 0))
    frame = at_edge(**{'x': 1250, **options})
    assert battle.step(frame, 2.9, (433, 0)) is None


def test_dark_blue_teammate_does_not_override_player_spawn():
    frame = spawn(320)
    frame.bgr[700:732, 572:695] = (255, 130, 5)
    assert KinkakuBattle().step(frame, 1.1, (386, 0))[0] > 430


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


def behind_skills(color=(255, 230, 40)):
    image = screen('kinkaku_beast')
    arc = markers()['glow'][32:, 90:]
    image[554:594, 1314:1404][arc > 0] = color
    # 技能按钮和特效遮住左边，只露出右侧短弧。
    cv2.circle(image, (1279, 545), 34, (244, 193, 82), -1)
    image[554:594, 1314:1338] = 0
    return Frame(image)


def test_final_boss_can_recover_from_a_ring_hidden_by_the_skill_buttons():
    f = behind_skills()
    assert f.feet is None
    fight = KinkakuBattle()
    assert fight.step(f, 3, (433, 88)) is None
    assert fight.step(f, 9, (433, 91)) is None
    assert fight.step(f, 14, (433, 43)) is None
    assert fight.step(f, 16, (433, 43))[0] < 328
    assert fight.step(f, 17, (433, 43)) is None


def test_partial_ring_ignores_dark_teammate_and_flash_and_yields_to_visible_feet():
    fight = KinkakuBattle()
    assert fight.step(behind_skills(), 2, (433, 43)) is None
    assert fight.step(behind_skills((162, 124, 20)), 9, (433, 43)) is None
    flash = behind_skills()
    flash.bgr[478:686, 1274:] = (255, 230, 40)
    assert fight.step(flash, 10, (433, 43)) is None
    central = behind_skills()
    central.feet = (700, 551)
    assert fight.step(central, 11, (433, 43)) is None


def obscured_beast_ring(case=None, x=1308, y=578):
    image = screen(*([] if case == 'other_boss' else ['kinkaku_beast']))
    if case != 'no_target':
        # 橙黑轮廓出现在技能键左侧。纯白光和大片地火都不能当作目标。
        image[298:482, 365:573] = (29, 39, 98)
        if case != 'no_rim':
            for i in range(375, 551, 34):
                image[300:480, i:i+14] = (18, 76, 215)
    if case == 'fire':
        image[220:518, 300:823] = (14, 85, 220)
    if case == 'red_cloud':
        image[220:518, 623:860] = (29, 39, 98)
    color = (163, 146, 32) if case == 'teammate' else (248, 222, 57)
    cv2.ellipse(image, (x, y), (84, 28), 0, -80, 80, color, 9)
    if case == 'upper_hidden':
        image[y-44:y, x-4:x+96] = 0
    if case == 'lower_hidden':
        image[y:y+44, x-4:x+96] = 0
    if case == 'blue_light':
        image[y-14:y+14, x+6:x+66] = color
    if case == 'other_player':
        cv2.ellipse(image, (642, 508), (84, 28), 0, 0, 360, color, 10)
    if case != 'no_button':
        image[634:689, 1261:1311] = (10, 180, 235)
    frame = Frame(image)
    # 普通模板落在光效上，缺少本号亮色。
    frame.feet = (1078, 494)
    if case == 'impact':
        frame.impact_flash = True
    return frame


def split_beast_ring(case=None, x=1308, y=574):
    f = obscured_beast_ring(case)
    f.feet = None
    f.bgr[410:625, 1160:] = 0
    color = (92, 135, 165 if case == 'teammate' else 246)
    for angle, name in ((0, 'right'), (180, 'left')):
        if case != name:
            cv2.ellipse(f.hsv, (x, y), (84, 28), 0, angle-36, angle+36, color, 8)
    if case == 'light':
        f.hsv[y-6:y+7, x-37:x+38] = color
    if case == 'visible':
        f.feet = (381, 568)
    if case == 'opposite':
        cv2.ellipse(f.hsv, (346, 520), (84, 28), 0, 0, 360, color, 8)
    if case == 'reversed':
        part = f.hsv[y-36:y+37, x+43:x+105]
        part[:] = part[:, ::-1].copy()
    if case == 'bars':
        for dx in (-80, 80):
            f.hsv[y-23:y+24, x+dx-9:x+dx+9] = color
    return f


@pytest.mark.parametrize('x,y', [(1308, 574), (1296, 546), (1320, 596)])
@pytest.mark.parametrize('row', [433, 480])
def test_beast_after_stall_uses_both_side_arcs_even_with_living_teammates(row, x, y):
    f = split_beast_ring(x=x, y=y)
    fight = KinkakuBattle()
    assert fight.step(f, 21.2, (row, 48)) is None
    assert fight.step(f, 27, (row, 47)) is None
    assert fight.step(f, 40, (row, 33)) is None
    dx, dy, ms = fight.step(f, 41.26, (row, 33))
    assert dx < 105 and 720 < dy < 810 and 900 <= ms <= 1050
    assert fight.step(f, 42.5, (row, 32)) is None


@pytest.mark.parametrize('case', [
    'left', 'right', 'teammate', 'light', 'other_boss', 'no_target', 'fire', 'no_rim', 'no_button',
    'impact', 'opposite', 'visible', 'reversed', 'bars', 'off_edge', 'too_low',
])
def test_beast_split_ring_needs_a_single_matching_pair_at_the_right_wall(case):
    from naruto_team_raid.shinobi_war.battle import _beast_split_ring

    f = split_beast_ring(case, x=1160 if case == 'off_edge' else 1308, y=672 if case == 'too_low' else 574)
    assert _beast_split_ring(f) is None


@pytest.mark.parametrize('previous,current', [
    (None, (433, 33)), ((433, 33), None), ((386, 189), (386, 189)), ((433, 33), (480, 33)),
    ((433, 33), (433, 29)), ((433, 33), (433, 35)), ((433, 0), (433, 0)),
])
def test_beast_split_ring_waits_for_stable_readings(previous, current):
    fight = KinkakuBattle()
    f = split_beast_ring()
    assert fight.step(f, 21, (433, 48)) is None
    assert fight.step(f, 40, previous) is None
    assert fight.step(f, 41.2, current) is None


def last_beast_arc(case='normal', dx=0, dy=0):
    f = obscured_beast_ring(case)
    f.feet = None
    f.bgr[410:625, 1160:] = 0
    cross = cv2.resize(markers()['red_cross'], (38, 38))
    for top in (121, 198):
        if case == 'ally' and top == 198:
            continue
        f.hsv[top:top+38, 38:76][cross > 0] = (7, 232, 204)
    arc = np.array([(6, 0), (20, 2), (39, 13), (40, 36), (32, 46),
                    (0, 49), (0, 41), (17, 29), (21, 16), (6, 7)])
    if case == 'backwards':
        arc[:, 0] = 40 - arc[:, 0]
    color = (93, 120, 160 if case == 'teammate' else 245)
    cv2.fillPoly(f.hsv, [arc + (1356 + dx, 467 + dy)], color)
    if case == 'solid':
        f.hsv[475:504, 1358:1394] = color
    if case == 'extra':
        f.hsv[425:445, 1393:1413] = color
    if case == 'other_player':
        f.feet = (642, 508)
    return f


@pytest.mark.parametrize('dx,dy', [(0, 0), (-6, -15), (11, 20)])
@pytest.mark.parametrize('row', [433, 480])
def test_last_survivor_moves_left_from_arc_beside_ultimate_after_stall(dx, dy, row):
    f = last_beast_arc(dx=dx, dy=dy)
    fight = KinkakuBattle()
    assert fight.step(f, 83, (row, 96)) is None
    assert fight.step(f, 88, (row, 96), low_share=True) is None
    assert fight.step(f, 89, (row, 96)) is None
    x, y, ms = fight.step(f, 90.2, (row, 95))
    assert x < 120 and 775 <= y <= 900 and 750 <= ms <= 1050
    assert fight.step(f, 91.4, (row, 95)) is None
    assert fight.step(f, 94.8, (row, 95)) is None


@pytest.mark.parametrize('case', [
    'ally', 'other_boss', 'impact', 'no_button', 'other_player', 'teammate', 'no_target',
    'no_rim', 'fire', 'red_cloud', 'solid', 'extra', 'backwards', 'low', 'far',
])
def test_last_survivor_requires_a_curved_outer_edge_and_a_recognizable_beast(case):
    f = last_beast_arc(case, dx=32 if case == 'far' else 0, dy=56 if case == 'low' else 0)
    fight = KinkakuBattle()
    for t in (83, 89, 90.2):
        assert fight.step(f, t, (480, 96)) is None


@pytest.mark.parametrize('previous,current', [
    (None, (480, 96)), ((480, 96), None), ((433, 96), (480, 96)),
    ((386, 189), (386, 189)), ((480, 0), (480, 1)), ((480, 96), (480, 91)), ((480, 96), (480, 99)),
])
def test_last_survivor_requires_recent_stable_nonzero_rows(previous, current):
    f = last_beast_arc()
    fight = KinkakuBattle()
    assert fight.step(f, 83, (480, 96)) is None
    assert fight.step(f, 90, previous) is None
    assert fight.step(f, 91.2, current) is None


def test_low_damage_checks_both_right_arcs_and_the_beast_across_the_field():
    from naruto_team_raid.pursuit import verified_squad_feet

    f = obscured_beast_ring()
    assert verified_squad_feet(f) is None
    fight = KinkakuBattle()
    assert fight.step(f, 18, (433, 65)) is None
    assert fight.step(f, 19, (433, 20), low_share=True) is None
    assert fight.step(f, 22, (433, 16)) is None
    x, y, ms = fight.step(f, 23, (433, 15), low_share=True)
    assert x < 100 and 710 < y < 800 and 900 <= ms <= 1050
    assert fight.step(f, 24, (433, 14), low_share=True) is None


@pytest.mark.parametrize('case', [
    'other_boss', 'no_button', 'impact', 'no_target', 'no_rim', 'fire', 'red_cloud',
    'teammate', 'upper_hidden', 'lower_hidden', 'blue_light', 'other_player',
])
def test_beast_recheck_rejects_ambiguous_feet_and_effects(case):
    from naruto_team_raid.shinobi_war.battle import _beast_wall_ring

    assert _beast_wall_ring(obscured_beast_ring(case)) is None


@pytest.mark.parametrize('x,y', [(960, 580), (1090, 590), (1290, 438), (1308, 682)])
def test_beast_recheck_does_not_apply_away_from_the_right_skill_buttons(x, y):
    from naruto_team_raid.shinobi_war.battle import _beast_wall_ring

    assert _beast_wall_ring(obscured_beast_ring(x=x, y=y)) is None


def behind_joystick(color=(255, 226, 56)):
    image = screen('kinkaku_beast')
    # 金角的火焰遮住上半圈，右边是摇杆，只剩左下弧。
    arc = markers()['glow'][42:, :90]
    image[566:596, 21:111][arc > 0] = color
    image[566:596, 21:70] = 0
    return Frame(image)


def test_kinkaku_rejoins_from_left_after_earning_damage_then_getting_knocked_back():
    f = behind_joystick()
    assert f.feet is None
    fight = SquadBattle(130, phase=4)
    assert fight.step(f, 4.6, (480, 46)) is None
    assert fight.step(f, 70, (480, 79)) is None
    assert fight.step(f, 75, (480, 78)) is None
    x, y, ms = fight.step(f, 77, (480, 77))
    assert x > 520 and y < 826 and 650 < ms <= 1050
    assert fight.step(f, 78, (480, 77)) is None


def test_kinkaku_uses_low_share_to_check_left_wall_before_regular_timeout():
    fight = SquadBattle(130, phase=4)
    f = behind_joystick()
    f.bgr[413:420, 32:221] = (18, 83, 224)
    f.bgr[460:467, 32:160] = (18, 83, 224)
    assert fight.step(f, 40, (480, 58)) is None
    assert fight.step(f, 42, (480, 55)) is None
    move = fight.step(f, 44, (480, 53))
    assert fight.damage_watch.active and move[0] > 520 and move[1] < 826
    assert fight.step(f, 45, (480, 50)) is None


def test_kinkaku_joystick_arc_ignores_dark_rings_flashes_and_visible_central_player():
    fight = KinkakuBattle()
    assert fight.step(behind_joystick(), 3, (480, 63)) is None
    for t, color in [(10, (255, 125, 20)), (11, (190, 175, 70))]:
        assert fight.step(behind_joystick(color), t, (480, 62)) is None
    flash = behind_joystick()
    flash.bgr[485:692, :235] = (255, 226, 56)
    assert fight.step(flash, 12, (480, 62)) is None
    central = behind_joystick()
    central.feet = (720, 551)
    assert fight.step(central, 13, (480, 62)) is None


def test_kinkaku_joystick_arc_yields_to_a_confirmed_chase(monkeypatch):
    fight = KinkakuBattle()
    f = behind_joystick()
    assert fight.step(f, 1, (480, 42)) is None
    monkeypatch.setattr('naruto_team_raid.pursuit.enemy_side', lambda f: 'left')
    assert fight.step(f, 8, (480, 41)) is None
    assert fight.step(f, 9, (480, 41)) == (52, 849, 920)


@pytest.mark.parametrize('x', [190, 306, 1186])
@pytest.mark.parametrize('case', ['teammate', 'small_glint', 'middle_flash', 'impact'])
def test_kinkaku_normal_share_does_not_chase_from_an_unverified_ally_ring(x, case):
    fight = KinkakuBattle()
    assert fight.step(spawn(), 8, (433, 146)) is None
    f = at_edge(x, color=(205, 132, 40), y=500)
    f.feet = (x, 500)
    if case == 'small_glint':
        for y in (470, 527):
            f.bgr[y:y+4, x:x+15] = (245, 220, 50)
    elif case == 'middle_flash':
        f.bgr[469:532, x-51:x+51] = (245, 220, 50)
    elif case == 'impact':
        f = at_edge(x, y=500)
        f.feet = (x, 500)
        f.impact_flash = True
    assert fight.step(f, 15, (433, 139)) is None
    # 留给右侧本号的回场机会，不让队友圈占用走位冷却。
    actual = at_edge(1313, y=557)
    actual.feet = (1313, 557)
    assert fight.step(actual, 16, (433, 138))[0] < 100


@pytest.mark.parametrize('x,y,sign', [(139, 510, 1), (1263, 764, -1), (1193, 563, -1)])
def test_kinkaku_normal_return_can_see_the_arc_around_a_white_center(x, y, sign):
    f = at_edge(x, y=y)
    f.bgr[y-10:y+11, x-39:x+40] = 255
    f.feet = (x, y)
    fight = KinkakuBattle()
    assert fight.step(f, 1, (386, 189)) is None
    assert fight.step(f, 7, (386, 188)) is None
    assert (fight.step(f, 7.1, (386, 188))[0] - 328) * sign > 150
    assert fight.step(f, 8.1, (386, 188)) is None


@pytest.mark.parametrize('case', [None, 'other_boss', 'no_button', 'impact', 'no_target',
                                  'upper_hidden', 'lower_hidden', 'teammate', 'blue_light'])
def test_kinkaku_normal_share_rechecks_the_hidden_ring_only_when_the_target_is_visible(case):
    from naruto_team_raid.shinobi_war.battle import _behind_skills

    f = obscured_beast_ring(case)
    # 遮掉半截下弧，确认独立的完整右下弧匹配在这批画面中不会触发。
    f.bgr[578:620, 1308:1348] = 0
    assert _behind_skills(f) is None
    f.feet = None
    fight = KinkakuBattle()
    assert fight.step(f, 4, (433, 146)) is None
    assert fight.step(f, 9, (433, 142)) is None
    after = fight.step(f, 11, (433, 141))
    if case is None:
        assert after[0] < 100 and after[1] < 826
    else:
        assert after is None


@pytest.mark.parametrize('chosen', [(190, 520), (1200, 565)])
@pytest.mark.parametrize('other', ['bright', 'dark'])
def test_kinkaku_normal_share_skips_conflicting_bright_arcs_on_opposite_walls(chosen, other):
    x, y = chosen
    f = at_edge(x, y=y)
    f.feet = chosen
    color = (249, 220, 38) if other == 'bright' else (194, 138, 35)
    cv2.ellipse(f.bgr, (1440-x, 637), (84, 28), 0, 0, 360, color, 10)
    fight = KinkakuBattle()
    assert fight.step(f, 1, (386, 189)) is None
    step = fight.step(f, 8, (386, 189))
    if other == 'bright':
        assert step is None
    else:
        assert step and (step[0] - 328) * (720 - x) > 0


def test_confirmed_hit_does_not_trigger_opening_until_reentry():
    battle = KinkakuBattle()
    frame = spawn(520)
    assert battle.step(frame, .6, (433, 36)) is None
    for moment in [1.3, 2.8, 4.6, 6.4]:
        assert battle.step(frame, moment, (480, 0)) is None
    frame = at_edge(1193, y=563)
    frame.feet = (1193, 563)
    assert battle.step(frame, 7, (386, 183)) is None
    assert battle.step(frame, 14, (386, 181))[0] < 328
    assert KinkakuBattle().step(frame, 1.3, (480, 0)) == (318, 557, 614)


def select_map(phase, *labels):
    return screen('phase_time', 'phase_' + str(phase), *labels)


def swords_map(*rows, west=True, east=True, earlier=False, west_plate=True):
    labels = ['war_swords', 'war_mangetsu']
    if west_plate:
        labels.append('war_fuguki')
    image = select_map(2, *labels)
    if earlier:
        image[5:56, 729:765] = 178
    if west:
        image[5:56, 860:896] = 172
    if east:
        image[5:56, 921:957] = 198
    f = Frame(image)
    for team, length, seed in rows:
        y, x = 57 + 44*(team-1), 152 + team % 3
        ink = np.random.default_rng(seed).random((23, 25*length)) > .50
        f.hsv[y:y+23, x:x+25*length][ink] = (20, 200, 220)
    return f


@pytest.mark.parametrize('size, target', [(6, '西瓜山'), (5, '鬼灯')])
def test_swordsmen_skip_only_a_full_target(size, target):
    f = swords_map((1, size, 7), (4, size, 7))
    assert {select(f, 3, i)[0] for i in range(6)} == {target}


def test_swordsmen_wait_for_last_full_target_and_resume_immediately():
    full = (1, 6, 7), (2, 6, 7)
    assert select(swords_map(*full, west=False), 3, 0) is None
    assert select(swords_map(*full[:1], west=False), 3, 0)[0] == '鬼灯'
    assert select(swords_map(*full, west_plate=False), 3, 0) == ('找西瓜山', (44, 826, 1150))
    assert select(swords_map((1, 5, 3), (4, 5, 3), east=False), 3, 0) is None


@pytest.mark.parametrize('other', [(2, 6, 9), (2, 5, 7), (3, 6, 7), (4, 4, 7)])
def test_swordsmen_do_not_count_different_partial_or_own_rows(other):
    f = swords_map((1, 6, 7), other, west=False)
    assert select(f, 3, 0)[0] == '鬼灯'


def test_swordsmen_long_names_are_ambiguous_while_earlier_boss_is_alive():
    f = swords_map((1, 6, 7), (2, 6, 7), earlier=True, west=False)
    assert select(f, 3, 0)[0] == '鬼灯'


def test_swordsmen_wait_when_only_zabuza_is_alive_and_both_slots_are_taken():
    full = (2, 6, 7), (4, 6, 7)
    f = swords_map(*full, earlier=True, west=False, east=False)
    # 本号在第三队。称号挡住再不斩名牌时也不来回找人。
    assert all(select(f, 3, i) is None for i in range(6))
    f.hsv[52 + 44*3:86 + 44*3, 140:322] = 0
    assert select(f, 3, 6)[0] == '找忍刀七人众'


@pytest.mark.parametrize('first, second', [
    ((2, 6, 7), (3, 6, 7)), ((2, 6, 7), (4, 6, 9)),
    ((2, 5, 7), (4, 5, 7)), ((2, 6, 7), (4, 5, 7)),
])
def test_swordsmen_keep_seeking_zabuza_without_two_matching_four_letter_names(first, second):
    f = swords_map(first, second, earlier=True, west=False, east=False)
    assert select(f, 3, 0)[0] == '找忍刀七人众'


def test_swordsmen_use_live_portrait_and_uncovered_top_of_label():
    image = select_map(2, 'war_swords', 'war_mangetsu', 'war_zabuza')
    image[5:56, 921:957] = 198
    assert select(Frame(image), 1, 0) == ('鬼灯', (625, 245))
    image[5:56, 921:957] = 71
    assert select(Frame(image), 1, 0) is None
    image[5:56, 729:765] = 178
    assert select(Frame(image), 2, 0)[0] == '再不斩'


def covered_zabuza(x=426, case=None):
    image = select_map(2, 'war_swords')
    if case != 'dead':
        image[5:56, 729:765] = 182
    if case == 'other':
        image[5:56, 860:896] = 177
    for key, dx, top in [('war_ameyuri', 233, 149), ('war_mangetsu', 467, 168), ('war_fuguki', -237, 132)]:
        if case == 'isolated' or (key == 'war_fuguki' and case != 'west'):
            continue
        if key == 'war_mangetsu' and case in ('single', 'west'):
            continue
        label = markers()[key]
        start = x + dx - label.shape[1] // 2
        if case == 'offset':
            start += 12
        image[top:top+len(label), start:start+label.shape[1]] = label[..., None] * 255
    plate = markers()['war_zabuza']
    left = x - plate.shape[1] // 2
    top = 162 if case == 'height' else 150
    area = image[top:top+len(plate), left:left+plate.shape[1]]
    area[:] = 182
    area[32:96] = plate[32:96, :, None] * 255
    if case == 'missing':
        area[64:96] = 0
    if case == 'fragment':
        area[32:64] = 0
    for side in (-26, 24):
        if (case == 'left' and side < 0) or (case == 'right' and side > 0):
            continue
        image[top+40:top+136, x+side:x+side+3] = (9, 148, 197)
    return Frame(image)


@pytest.mark.parametrize('x, case', [(331, None), (483, None), (720, 'west')])
def test_last_zabuza_uses_visible_middle_and_two_nearby_plates(x, case):
    from naruto_team_raid.squad import plate_score

    frame = covered_zabuza(x, case)
    assert plate_score(frame, 'war_zabuza')[0] < .57
    assert select(frame, 2, 5) == ('再不斩', (x, 229))


@pytest.mark.parametrize('case', ['dead', 'other', 'isolated', 'single', 'offset', 'height',
                                  'missing', 'fragment', 'left', 'right'])
def test_last_zabuza_does_not_guess_covered_plate(case):
    action = select(covered_zabuza(case=case), 2, 1)
    assert action is None or action[0] == '找忍刀七人众'


def test_covered_zabuza_waits_for_an_empty_slot():
    frame = covered_zabuza()
    group = swords_map((1, 6, 7), (3, 6, 7))
    frame.hsv[52:218, 140:322] = group.hsv[52:218, 140:322]
    assert select(frame, 2, 2) is None
    frame.hsv[140:174, 140:322] = 0
    assert select(frame, 2, 3) == ('再不斩', (426, 229))


def covered_fuguki(x=882, case=None):
    image = select_map(2, 'war_swords')
    if case != 'dead':
        image[5:56, 860:896] = 172
    if case != 'no_anchor':
        zabuza = markers()['war_zabuza']
        left = x + (252 if case == 'shifted' else 237) - zabuza.shape[1] // 2
        image[150:150+len(zabuza), left:left+zabuza.shape[1]] = zabuza[..., None] * 255
    plate = markers()['war_fuguki']
    top = 132
    left = x - plate.shape[1] // 2
    label = image[top:top+len(plate), left:left+plate.shape[1]]
    label[:] = plate[..., None] * 255
    label[45:-20] = 182
    if case == 'no_letters':
        label[:45] = 0
    if case != 'no_border':
        for dx in (-26, 24):
            image[top:top+115, x+dx:x+dx+3] = (9, 148, 197)
    return Frame(image)


@pytest.mark.parametrize('x', [267, 882, 1045])
def test_fuguki_recovers_covered_plate_using_zabuza_and_visible_top(x):
    from naruto_team_raid.squad import plate_score
    f = covered_fuguki(x)
    assert plate_score(f, 'war_fuguki')[0] < .57
    assert select(f, 2, 1) == ('西瓜山', (x, 221))


@pytest.mark.parametrize('case', ['dead', 'no_anchor', 'shifted', 'no_letters', 'no_border'])
def test_covered_fuguki_does_not_use_an_offset_alone(case):
    action = select(covered_fuguki(case=case), 2, 1)
    assert action is None or len(action[1]) == 3


def covered_asuma(x=1183, y=176, *, missing=None, strong=True):
    image = select_map(3, 'kinkaku', 'ginkaku')
    for column in range(496, 565, 17):
        image[40:55, column - 4:column + 4] = (22, 204, 245)
    m = markers()['war_asuma']
    # 顶部和底部被称号与角色遮挡，只剩中间两个字和部分金边。
    image[y:y + 60, x-19:x+20] = 230
    image[y+133:y+159, x-19:x+20] = 192
    for letter, start, end in [('first', 65, 98), ('second', 98, 130)]:
        if missing == letter:
            continue
        left = x + 125 if missing == 'split' and letter == 'first' else x - 24
        image[y+start:y+end, left:left+48] = m[start:end, :, None] * 255
        if not strong:
            image[y+start:y+end:2, left:left+48] = 0
    if missing != 'left':
        image[y:y+157, x-26:x-23] = (13, 145, 207)
    if missing != 'right':
        image[y:y+142, x+22:x+25] = (13, 145, 207)
    return Frame(image)


@pytest.mark.parametrize('x', [440, 602, 1183])
@pytest.mark.parametrize('dy', [-6, 0, 6])
def test_asuma_covered_plate_requires_two_middle_letters_at_same_place(x, dy):
    from naruto_team_raid.squad import plate_score

    f = covered_asuma(x, 176 + dy)
    assert plate_score(f, 'war_asuma')[0] < .60
    for attempt in (0, 2, 5, 13):
        assert select(f, 4, attempt, support=1) == ('阿斯玛', (x, 256 + dy))
    assert select(f, 4, 1, support=2)[0] != '阿斯玛'


@pytest.mark.parametrize('missing', ['first', 'second', 'left', 'right', 'split'])
def test_asuma_one_letter_or_one_border_does_not_click(missing):
    f = covered_asuma(missing=missing)
    for i in range(6):
        assert len(select(f, 4, i, support=1)[1]) == 3


@pytest.mark.parametrize('x,side', [(716, 1), (440, -1)])
def test_asuma_weak_match_can_only_guide_map_search(x, side):
    f = covered_asuma(x, strong=False)
    name, (dx, dy, ms) = select(f, 4, 0, support=1)
    assert name == '找阿斯玛' and (dx - 328) * side > 0 and (dy, ms) == (826, 885)


def test_asuma_blind_search_is_balanced_after_six_tries():
    f = covered_asuma(missing='right')
    moves = [select(f, 4, i, support=1)[1] for i in range(12)]
    assert [x > 328 for x, _, _ in moves] == [False] * 3 + [True] * 3 + [False] * 3 + [True] * 3


@pytest.mark.parametrize('missing', ['kinkaku', 'ginkaku', 'seal', 'cancel', 'confirm'])
def test_asuma_partial_plate_does_not_override_stage_requirements(missing):
    f = covered_asuma()
    if missing == 'seal':
        f.bgr[40:55, 491:569] = 0
    elif missing in ('kinkaku', 'ginkaku'):
        x, y = ORIGINS[missing]
        h, w = markers()[missing].shape
        f.bgr[y:y+h, x:x+w] = 0
    else:
        f.bgr[:] |= screen(missing)
    action = select(Frame(f.bgr), 4, 0, support=1, stable_frames=6)
    assert action is None or action[0] != '阿斯玛'


def test_high_seals_favor_support_but_not_after_two_successful_support_battles():
    image = select_map(3, 'kinkaku', 'ginkaku', 'war_gold', 'war_silver', 'war_asuma')
    for x in range(496, 565, 17):
        image[40:55, x - 4:x + 4] = (22, 204, 245)
    f = Frame(image)
    assert select(f, 1, 0, support=1)[0] == '阿斯玛'
    assert select(f, 1, 0, support=2)[0] == '金角'
    assert select(f, 2, 0, support=2)[0] == '银角'


@pytest.mark.parametrize('key,team,expected', [('war_busy_gold', 1, '银角'), ('war_busy_silver', 2, '金角')])
@pytest.mark.parametrize('row', [55, 143])
def test_brothers_use_occupancy_in_any_squad_row(key, team, expected, row):
    image = select_map(3, 'kinkaku', 'ginkaku', 'war_gold', 'war_silver')
    tag = markers()[key]
    h, w = tag.shape
    image[row:row + h, 201:201 + w][tag > 0] = (0, 182, 255)
    f = Frame(image)
    assert select(f, team, 0, stable_frames=3) is None
    assert select(f, team, 0, stable_frames=4)[0] == expected


def test_captain_can_support_when_both_brothers_are_being_challenged():
    image = select_map(3, 'kinkaku', 'ginkaku', 'war_gold', 'war_silver')
    for key, row in [('war_busy_gold', 55), ('war_busy_silver', 143)]:
        tag = markers()[key]
        h, w = tag.shape
        image[row:row+h, 201:201+w][tag > 0] = (0, 182, 255)
    assert select(Frame(image), 1, 8, support=1, stable_frames=8)[0] == '金角'
    image[143:143+h, 201:201+w] = 0
    assert select(Frame(image), 1, 8, support=1, stable_frames=8)[0] == '银角'


@pytest.mark.parametrize('key,expected', [('war_gold', '金角'), ('war_silver', '银角')])
def test_clipped_plate_near_right_edge_can_be_used_above_the_guide(key, expected):
    image = select_map(3, 'kinkaku', 'ginkaku')
    m = markers()[key]
    image[194:194+len(m), 1410:] = m[:, :30, None] * 255
    label, (x, y) = select(Frame(image), 2, 9, stable_frames=4)
    assert label == expected and 1410 <= x <= 1428 and y < 286
    image[244:194+len(m), 1410:] = 255
    assert select(Frame(image), 2, 9, stable_frames=4) == (label, (x, y))
    image[194:194+len(m), 1410:] = 0
    image[312:312+len(m), 1410:] = m[:, :30, None] * 255
    assert select(Frame(image), 2, 9, stable_frames=4)[0] == '找金银角'


def test_inactive_brother_and_misread_lookalike_are_not_selected():
    image = select_map(3, 'ginkaku', 'war_gold')
    result = select(Frame(image), 1, 0, stable_frames=4)
    assert result and result[0] == '找金银角'
    image = select_map(3, 'kinkaku', 'war_silver')
    assert select(Frame(image), 1, 0, stable_frames=4) == ('金角', (222, 255))


@pytest.mark.parametrize('seconds', [8, 9, 10, 15])
def test_wait_for_reentry_needs_centered_message_and_number(seconds):
    key = f'war_delay_{seconds}'
    image = screen(key)
    assert not challenge_delay(Frame(image))
    label = markers()['war_delay']
    h, w = label.shape
    x = 630 if seconds >= 10 else 624
    image[385:385+h, x:x+w] = label[..., None] * 255
    assert challenge_delay(Frame(image)) == seconds
    assert not challenge_delay(Frame(screen('war_delay')))
    assert not challenge_delay(Frame(np.roll(image, -325, axis=0)))


def test_transformed_entry_needs_its_portrait_and_confirmed_phase():
    f = Frame(select_map(4, 'kinkaku_beast', 'war_beast'))
    assert select(f, 1, 0) == ('金角尾兽化', (735, 164))
    f = Frame(select_map(4, 'kinkaku_beast'))
    assert select(f, 1, 0, stable_frames=2) is None
    assert select(f, 1, 0, stable_frames=3) == ('金角尾兽化', (735, 152))
    assert select(f, None, 0, stable_frames=4) is None
    for phase, label in [(3, 'kinkaku_beast'), (4, 'confirm'), (4, 'cancel')]:
        f = Frame(select_map(phase, 'kinkaku_beast', 'war_beast', label))
        assert select(f, 1, 0, stable_frames=5) is None
    assert select(Frame(select_map(4, 'war_beast')), 2, 0, stable_frames=4) is None


def covered_final_map(*extra, tails=True, body=True, crowd=True, middle=False):
    image = select_map(4, 'kinkaku_beast', 'squad_switch', 'squad_stats', 'squad_column', *extra)
    if tails:
        image[6:65, 380:482] = (10, 34, 180)
    if body:
        image[186:300, 293:355] = (10, 34, 180)
    if crowd:
        image[120:249:2, 375:595] = 255
    if middle:
        image[120:249:2, 620:840] = 255
    return Frame(image)


def test_covered_final_boss_rechecks_left_after_center_and_resets_after_battle():
    captain = SquadCaptain(130, (3, 2), is_captain=True)
    f = covered_final_map()
    for t in (0, 1):
        assert captain.step(f, t, True, 3) is None
    assert captain.step(f, 2, True, 3) == ('金角尾兽化', (735, 152))
    assert captain.step(f, 6, True, 3) is None
    assert captain.step(f, 8, True, 3) == ('金角尾兽化', (485, 149))
    assert captain.step(f, 14, True, 3) == ('金角尾兽化', (735, 152))
    captain.battle()
    for t in (20, 21):
        assert captain.step(f, t, True, 3) is None
    assert captain.step(f, 22, True, 3) == ('金角尾兽化', (735, 152))


@pytest.mark.parametrize('missing', [{'tails': False}, {'body': False}, {'crowd': False}, {'middle': True}])
def test_final_retry_requires_both_red_regions_and_localized_obstruction(missing):
    assert select(covered_final_map(**missing), 3, 1, stable_frames=8) == ('金角尾兽化', (735, 152))


def test_final_retry_respects_visible_plate_stability_and_dialogs():
    assert select(covered_final_map('war_beast'), 3, 1, stable_frames=8) == ('金角尾兽化', (735, 164))
    assert select(covered_final_map(), 3, 1, stable_frames=2) is None
    for prompt in ('confirm', 'cancel'):
        assert select(covered_final_map(prompt), 3, 1, stable_frames=8) is None


def shifted_beast_plate(x=462, *, tails=True, body=True, dy=0, obscure=False):
    image = covered_final_map(tails=tails, body=body, crowd=False).bgr
    marker = markers()['war_beast']
    h = 48
    image[84+dy:84+dy+h, x-24:x+24] = marker[:h, :, None] * 255
    if obscure:
        image[84+dy:114+dy, x-24:x+24] = 0
    return Frame(image)


def test_final_retry_checks_top_of_left_plate_when_only_bottom_is_obscured():
    from naruto_team_raid.squad import plate_score
    f = shifted_beast_plate()
    assert .40 < plate_score(f, 'war_beast')[0] < .52
    assert select(f, 2, 0, stable_frames=3) == ('金角尾兽化', (735, 152))
    assert select(f, 2, 1, stable_frames=8) == ('金角尾兽化', (462, 164))
    assert select(f, 2, 1, stable_frames=2) is None


@pytest.mark.parametrize('case', [{'tails': False}, {'body': False}, {'x': 258}, {'dy': 15}, {'obscure': True}])
def test_final_partial_plate_needs_visible_top_position_and_both_red_regions(case):
    assert select(shifted_beast_plate(**case), 2, 1, stable_frames=8) == ('金角尾兽化', (735, 152))


def waiting_for_war_result(dx=0, dy=0, *, missing=None):
    image = select_map(4, 'kinkaku_beast', 'war_beast')
    red = (21, 35, 210)
    for i in range(6):
        if missing == 'text' and i == 4:
            continue
        x, y = 602 + i*38 + dx, 121 + dy
        image[y:y+38, x:x+36] = red
        if missing != 'rim':
            image[y+2:y+36, x+5:x+31:3] = (207, 220, 249)
    for i in range(3):
        x, y = 839 + dx + 10*i, 143 + dy
        if missing == 'dot' and i == 2:
            continue
        image[y-5:y+5, x-5:x+5] = (204, 214, 250)
        image[y-2:y+2, x-2:x+2] = red
    return Frame(image)


@pytest.mark.parametrize('dx,dy', [(0, 0), (-2, 1), (2, -2)])
def test_final_map_waits_for_result_even_with_attempts_and_visible_plate(dx, dy):
    f = waiting_for_war_result(dx, dy)
    assert all(select(f, 2, i, stable_frames=12) is None for i in range(3))


@pytest.mark.parametrize('missing', ['text', 'rim', 'dot'])
def test_red_tails_or_other_red_text_do_not_imply_settlement(missing):
    f = waiting_for_war_result(missing=missing)
    assert select(f, 2, 1, stable_frames=8) == ('金角尾兽化', (735, 164))


def final_challenge_map(*, plate=True, dx=0, dy=0):
    labels = ('squad_switch', 'squad_stats', 'squad_column', 'kinkaku_beast')
    image = select_map(4, *labels, *(['war_beast'] if plate else []))
    counter = image[84+dy:98+dy, 811+dx:849+dx]
    for start in (0, 28):
        counter[:, start:start+10] = 255
        counter[3:11, start+3:start+7] = 0
    for row in range(14):
        x = 16 - row // 3
        counter[row, x:x+2] = 255
    counter[:, 23:26] = 255
    counter[:3, 21:24] = 255
    return Frame(image)


@pytest.mark.parametrize('plate', [True, False])
@pytest.mark.parametrize('dx,dy', [(0, 0), (-2, 2), (2, -2)])
def test_no_final_challenge_with_zero_team_attempts_even_after_stable_frames(plate, dx, dy):
    f = final_challenge_map(plate=plate, dx=dx, dy=dy)
    assert select(f, 4, 16, stable_frames=99) is None


def test_covered_final_boss_never_retries_with_empty_counter():
    image = covered_final_map().bgr
    image[79:103, 803:856] = final_challenge_map().bgr[79:103, 803:856]
    assert select(Frame(image), 3, 1, stable_frames=8) is None


@pytest.mark.parametrize('width', [720, 800, 960])
def test_final_challenge_counter_with_touching_digits_after_resizing(width):
    image = final_challenge_map().bgr
    small = cv2.resize(image, (width, width * 9 // 16), interpolation=cv2.INTER_AREA)
    image[76:104, 800:860] = cv2.resize(small, (1440, 810), interpolation=cv2.INTER_AREA)[76:104, 800:860]
    assert select(Frame(image), 4, 0, stable_frames=6) is None


@pytest.mark.parametrize('digit', [
    '6', '8', '9', '10', 'missing', 'broken', 'no_slash', 'no_one', 'no_denominator',
])
def test_final_challenge_needs_an_unambiguous_zero_to_stop(digit):
    f = final_challenge_map()
    if digit in ('6', '8', '9'):
        f.mask[90:92, 811:821] = 1
        if digit == '6':
            f.mask[87:90, 818:821] = 0
        elif digit == '9':
            f.mask[92:95, 811:814] = 0
    elif digit == '10':
        f.mask[84:98, 815:853] = f.mask[84:98, 811:849].copy()
        f.mask[84:98, 808:815] = 0
        f.mask[84:98, 808:812] = 1
    elif digit == 'missing':
        f.mask[84:98, 811:821] = 0
    elif digit == 'broken':
        f.mask[89:93, 811:814] = 0
    elif digit == 'no_slash':
        f.mask[84:98, 823:830] = 0
    elif digit == 'no_one':
        f.mask[84:98, 832:837] = 0
    else:
        f.mask[84:98, 839:849] = 0
    assert select(f, 4, 16, stable_frames=99) == ('金角尾兽化', (735, 164))


def test_final_map_return_still_prefers_visible_or_confirmed_left_entry():
    for f, expected in [(covered_final_map('war_beast'), (735, 164)),
                        (covered_final_map(), (485, 149)), (shifted_beast_plate(), (462, 164))]:
        assert select(f, 3, 2, stable_frames=8, recenter=True) == ('金角尾兽化', expected)


def test_hidden_final_team_does_not_move_when_attempts_are_exhausted_or_settling():
    from naruto_team_raid.squad import on_team_map
    settled = covered_final_map().bgr
    settled[114:173, 574:877] = waiting_for_war_result().bgr[114:173, 574:877]
    for frame in (final_challenge_map(plate=False), Frame(settled)):
        captain = SquadCaptain(130, (3, 3))
        assert on_team_map(frame)
        for t in range(15):
            assert captain.step(frame, t, None) is None
        assert not captain.is_captain


def test_final_map_return_never_overrides_the_counter_settlement_or_dialogs():
    for f in (final_challenge_map(plate=False), waiting_for_war_result(),
              covered_final_map('confirm'), covered_final_map('cancel')):
        assert select(f, 3, 2, stable_frames=8, recenter=True) is None
    assert select(covered_final_map(body=False), 3, 2, stable_frames=2, recenter=True) is None


def test_waiting_for_team_victory_does_not_revoke_captain_or_record_attempts():
    captain = SquadCaptain(130, (4, 1), is_captain=True)
    empty = final_challenge_map()
    for t in range(0, 91, 3):
        assert captain.step(empty, t, True, 4) is None
    assert captain.attempt == 0 and captain.last_tap is None and captain.is_captain
    fresh = final_challenge_map()
    fresh.mask[84:98, 811:821] = 0
    fresh.mask[84:98, 815:819] = 1
    assert captain.step(fresh, 91, True, 4) == ('金角尾兽化', (735, 164))
    assert captain.attempt == 1
