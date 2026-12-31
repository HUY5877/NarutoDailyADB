"""团本账号定位只使用临时生成的图案。"""
import cv2
import numpy as np
import pytest

from naruto_team_raid.member import LowDamageWatch, RaidMember, player_defeated
from naruto_team_raid.vision import Frame, markers


def blank():
    return np.zeros((810, 1440, 3), np.uint8)


def team_bars(*widths):
    image = blank()
    for y, width in zip((386, 433, 480), widths):
        image[y+27:y+34, 32:32+width] = (18, 83, 224)
    return Frame(image)


def test_low_share_normalizes_all_rows_and_follows_ranking_changes():
    watch = LowDamageWatch()
    assert not watch.observe(team_bars(189, 188, 75), 1, (433, 188))
    assert not watch.observe(team_bars(189, 144, 73), 3, (480, 73))
    assert watch.share == pytest.approx(73 / (189 + 144 + 73))
    assert watch.observe(team_bars(189, 101, 49), 6, (480, 49))
    assert watch.observe(team_bars(189, 130, 50), 7, (480, 50))
    assert not watch.observe(team_bars(189, 135, 74), 8, (480, 74))
    assert not watch.observe(team_bars(189, 100, 50), 11, (386, 189))


@pytest.mark.parametrize('damage,widths', [
    (None, (189, 100, 38)), ((480, 0), (189, 100, 0)), ((480, 38), (120, 120, 38)),
    ((480, 38), (189, 30, 38)), ((480, 38), (189, 0, 38)), ((480, 85), (189, 100, 85)),
])
def test_missing_or_invalid_rankings_and_normal_share_reset_low_watch(damage, widths):
    watch = LowDamageWatch()
    frame = team_bars(189, 100, 38)
    assert not watch.observe(frame, 1, (480, 38))
    assert not watch.observe(team_bars(*widths), 4, damage)
    assert not watch.observe(frame, 5, (480, 38))
    assert not watch.observe(frame, 12, (480, 38))
    assert watch.observe(frame, 15, (480, 38))


def test_two_member_ranking_still_checks_sustained_low_damage_and_resets_after_recovery():
    watch = LowDamageWatch()
    for t, width in ((24.89, 42), (26.17, 36), (27.69, 35), (28.89, 33), (30.06, 77)):
        f = team_bars(189, width)
        f.attack_button = True
        assert watch.observe(f, t, (433, width)) == (t == 28.89)
        if width < 47:
            assert watch.share == pytest.approx(width / (189 + width))


@pytest.mark.parametrize('case', ['weak_first', 'normal', 'zero', 'missing_middle', 'text', 'partial',
                                  'settled', 'flash', 'missing_self'])
def test_two_member_low_share_needs_clear_first_and_second_rows_and_empty_last_slot(case):
    width = {'normal': 48, 'zero': 0}.get(case, 33)
    f = team_bars(166 if case == 'weak_first' else 189, width)
    f.attack_button = case != 'settled'
    f.impact_flash = case == 'flash'
    if case == 'text':
        f.mask[484:498, 178:209] = 1
    if case == 'partial':
        f.bgr[507:514, 77:118] = (18, 83, 224)
    if case == 'missing_middle':
        f.bgr[458:468, 32:221] = 0
    damage = None if case == 'missing_self' else (480 if case == 'missing_middle' else 433, width)
    assert LowDamageWatch._share(f, damage) is None


def short_last_bar(own, width):
    f = team_bars(189, own, width)
    f.attack_button = True
    digits = f.mask[482:501, 169:220]
    digits[:] = markers()['zero_damage']
    # 非零的小数，不能把整行读作 0.00%。
    digits[7:12, 30:33] = 1
    if width:
        digits[:, 2:13] = 0
        digits[2:17, 7:10] = 1
        digits[:, 16:26] = 0
        digits[2:17, 19:22] = 1
    return f


def test_fading_third_bar_preserves_second_place_low_watch_without_assuming_zero_damage():
    watch = LowDamageWatch()
    for t, own, last in [(0, 15, 2), (1, 11, 1), (2, 10, 1), (3, 9, 0), (4, 7, 0), (5, 48, 0)]:
        f = short_last_bar(own, last)
        assert watch.observe(f, t, (433, own)) == (t in (3, 4))
        if last < 2:
            assert RaidMember._bar_at(f, 480) is None
            if own < 48:
                assert watch.share == pytest.approx(own / (189 + own))
            else:
                assert watch.share is None


@pytest.mark.parametrize('case', ['percent', 'large_without_bar', 'gap', 'fleck', 'overlap',
                                  'flash', 'settled', 'unidentified'])
def test_faded_teammate_requires_readable_percentage_and_a_consistent_bar(case):
    f = short_last_bar(11, 1)
    if case == 'percent':
        f.mask[482:501, 206:220] = 0
    elif case == 'large_without_bar':
        f.bgr[505:515, 32] = 0
    elif case == 'gap':
        f.bgr[507:514, 41] = (18, 83, 224)
    elif case == 'fleck':
        f.bgr[511:515, 32] = 0
    elif case == 'overlap':
        f.mask[481:503, 169:201] = 1
    elif case == 'flash':
        f.impact_flash = True
    elif case == 'settled':
        f.attack_button = False
    assert LowDamageWatch._share(f, None if case == 'unidentified' else (433, 11)) is None


def narrow_teammate(shift=4, *, bright=False):
    f = short_last_bar(27, 0)
    digits = f.mask[482:501, 169:220]
    digits[:, :20] = 0
    digits[:, shift:shift+16] = markers()['zero_damage'][:, :16]
    if bright:
        # 场景在文字上下透出亮色，百分号和小数点仍然清晰。
        f.mask[476:482, 161:229] = 1
        f.mask[501:506, 161:229] = 1
    return f


@pytest.mark.parametrize('shift,bright', [(4, False), (4, True), (0, True)])
def test_tiny_teammate_percentage_preserves_low_watch_at_fixed_percent_sign(shift, bright):
    f = narrow_teammate(shift, bright=bright)
    watch = LowDamageWatch()
    assert not watch.observe(f, 2, (433, 27))
    assert watch.observe(f, 5.2, (433, 27))
    assert watch.share == pytest.approx(27 / (189 + 27))
    assert RaidMember._bar_at(f, 480) is None


@pytest.mark.parametrize('case', ['wrong_shift', 'missing_zero', 'missing_percent', 'overlap',
                                  'fleck', 'longer', 'unknown', 'first_missing', 'flash', 'settled'])
def test_narrow_percentage_is_only_an_upper_bound_with_clear_first_two_places(case):
    f = narrow_teammate(2 if case == 'wrong_shift' else 4, bright=True)
    if case == 'missing_zero':
        f.mask[482:501, 173:189] = 0
    elif case == 'missing_percent':
        f.mask[482:501, 206:220] = 0
    elif case == 'overlap':
        f.mask[482:501, 190:206] = 1
    elif case in ('fleck', 'longer'):
        x = 32 if case == 'fleck' else 83
        f.bgr[507:512, x] = (18, 83, 224)
    elif case == 'first_missing':
        f.bgr[411:421, 32:221] = 0
    elif case == 'flash':
        f.impact_flash = True
    elif case == 'settled':
        f.attack_button = False
    assert LowDamageWatch._share(f, None if case == 'unknown' else (433, 27)) is None


def with_name_decoration(frame, row, *, shift=0):
    frame.attack_button = True
    bar = frame.bgr[row+25:row+35, 32:221]
    for left, right in [(8, 29), (38, 54)]:
        bar[:, shift+left:shift+right] = 18
        bar[2:5, shift+left+2:shift+right-2] = 215
    return frame


def test_low_share_follows_decorated_teammate_across_rank_change_without_repairing_own_bar():
    watch = LowDamageWatch()
    for t, row, second, own in [(1, 433, 60, 46), (4, 386, 126, 45)]:
        frame = with_name_decoration(team_bars(189, second, own), row)
        assert RaidMember._bar_at(frame, row) is None
        assert watch.observe(frame, t, (480, own)) == (t == 4)
        assert watch.share == pytest.approx(own / (189 + second + own))
    assert not watch.observe(frame, 5, None)
    # 同一图案出现在队友一栏时，正常占比仍不需要复查。
    frame = with_name_decoration(team_bars(189, 118, 90), 433)
    assert not watch.observe(frame, 6, (480, 90))
    assert not watch.observe(frame, 9, (480, 90))


@pytest.mark.parametrize('case', ['no_white', 'no_outline', 'skill', 'short_end', 'short_start',
                                   'stray', 'settled', 'wrong_rank'])
def test_teammate_name_decoration_cannot_fill_other_damaged_bars(case):
    second = 58 if case == 'short_end' else 150
    frame = with_name_decoration(team_bars(189, second, 41), 433, shift=70 if case == 'skill' else 0)
    bar = frame.bgr[458:468, 32:221]
    if case in ('no_white', 'no_outline'):
        for left, right in [(8, 29), (38, 54)]:
            bar[:, left:right] = 0 if case == 'no_white' else 255
    elif case == 'short_start':
        bar[:, :6] = 0
    elif case == 'stray':
        bar[:, 168:175] = (18, 83, 224)
    elif case == 'settled':
        frame.attack_button = False
    elif case == 'wrong_rank':
        bar[:, 60:] = 0
    damage = (480, 61 if case == 'wrong_rank' else 41)
    assert LowDamageWatch._share(frame, damage) is None


def stamp(image, template, x, y):
    height, width = template.shape
    image[y:y + height, x:x + width] = template[..., None]


def profile():
    image = blank()
    # 模拟不等宽的昵称笔画，避免在仓库中引入真实昵称和截图。
    rng = np.random.default_rng(193)
    strokes = rng.integers(0, 2, size=(19, 104), dtype=np.uint8) * 245
    stamp(image, strokes, 226, 16)
    frame = Frame(image)
    frame.__dict__['page'] = 'home'
    return frame


def test_incomplete_home_does_not_give_a_name():
    image = profile()
    image.__dict__['page'] = 'hall'
    assert RaidMember.from_home(image) is None
    image.__dict__['page'] = 'home'
    image.bgr[:] = 0
    assert RaidMember.from_home(image) is None
    image.bgr[12:34, 226:240] = 255
    assert RaidMember.from_home(image) is None


def test_name_cut_off_while_profile_slides_in_is_not_a_match():
    image = profile()
    image.bgr[11:40] = 0
    image.bgr[11:16, 223:263:2] = 255
    image.bgr[34:40, 304:320:2] = 255
    assert RaidMember.from_home(image) is None


@pytest.fixture
def member():
    frame = profile()
    player = RaidMember.from_home(frame)
    assert player.name.base is None
    assert player.name.nbytes < 6000
    return player


def room(image):
    frame = Frame(image)
    frame.has = lambda name: name == 'room_id'
    frame.__dict__['twelve_seats'] = True
    return frame


@pytest.mark.parametrize('team', [1, 2, 3, 4])
@pytest.mark.parametrize('position', [1, 2, 3])
def test_all_seats(member, team, position):
    image = blank()
    col = (team - 1) % 2 * 3 + position - 1
    x = (161, 376, 591, 843, 1058, 1273)[col]
    stamp(image, member.room, x, 314 if team <= 2 else 580)
    assert member.seat(room(image)) == (team, position)
    assert member.seat(Frame(image)) is None


def test_matching_twice_or_wrong_room_is_inconclusive(member):
    image = blank()
    stamp(image, member.room, 161, 314)
    frame = room(image)
    frame.__dict__['twelve_seats'] = False
    assert member.seat(frame) is None
    stamp(image, member.room, 843, 580)
    assert member.seat(room(image)) is None


@pytest.mark.parametrize('slots', [(224, 731, 1237), (477, 984)])
def test_loading_order_can_change_between_fights(member, slots):
    for position, x in enumerate(slots, 1):
        image = blank()
        for sx in slots:
            cv2.putText(image, 'Lv.163', (sx - 81, 652), cv2.FONT_HERSHEY_SIMPLEX, .55, (255, 255, 255), 2)
        stamp(image, member.name, x, 631)
        assert member.loading_position(Frame(image)) == position


def test_partial_loading_is_inconclusive(member):
    image = blank()
    stamp(image, member.name, 731, 631)
    assert member.loading_position(Frame(image)) is None


def test_tally_tracks_rank_and_skips_missing_or_ambiguous_names(member):
    for y in (386, 480, 433):
        image = blank()
        stamp(image, member.tally, 31, y + 1)
        assert member.damage_row(Frame(image)) == y
    stamp(image, member.tally, 31, 387)
    assert member.damage_row(Frame(image)) is None
    assert member.damage_row(Frame(blank())) is None


def test_player_down_ignores_enemy_teammate_and_skill_effect():
    image = blank()
    cross = cv2.resize(markers()['red_cross'], (56, 56))
    red = (0, 70, 237)
    for x, y in [(822, 690), (35, 127)]:
        image[y:y + 56, x:x + 56][cross > 0] = red
    image[23:68, 16:80] = red
    assert not player_defeated(Frame(image))
    image[:110] = 0
    image[26:82, 37:93][cross > 0] = red
    assert player_defeated(Frame(image))


def map_view(member, x=570, y=418, *, badge=True, flag=True):
    image = blank()
    stamp(image, member.map_name, x, y)
    if badge:
        points = np.array([(x - 80, y - 4), (x - 60, y + 17),
                           (x - 80, y + 38), (x - 100, y + 17)])
        cv2.polylines(image, [points], True, (28, 181, 241), 2)
    if flag:
        red = (21, 18, 172)
        cv2.line(image, (x - 116, y + 10), (x - 116, y + 25), red, 2)
        points = np.array([(x - 117, y + 9), (x - 107, y + 14), (x - 117, y + 19)])
        cv2.fillConvexPoly(image, points, red)
    return Frame(image)


@pytest.mark.parametrize('number', [1, 2, 3, 4])
@pytest.mark.parametrize('flag', [True, False])
def test_map_role_reads_digit_only_in_own_badge(member, number, flag):
    f = map_view(member, flag=flag)
    digit = markers()[f'squad_digit_{number}']
    stamp(f.bgr, digit * 255, 570 - 88, 418 + 4)
    stamp(f.bgr, markers()['squad_digit_1'] * 255, 286, 418 + 4)
    assert member.map_role(Frame(f.bgr)) == (flag, number)
    assert member.map_role(map_view(member, flag=flag)) == (flag, None)
    assert member.map_role(map_view(member, badge=False)) == (None, None)


def test_captain_can_change_during_the_raid(member):
    assert member.map_captain(map_view(member)) is True
    frame = map_view(member, flag=False)
    # 队友在同一张地图上带旗，不能用队友的旗子判断自己。
    frame.bgr[:, :370] = map_view(member, 273).bgr[:, :370]
    frame.bgr[418:450, 273:370] = 0
    assert member.map_captain(frame) is False
    assert member.map_captain(map_view(member, 819, 263)) is True


def test_teammate_rank_over_first_character_cannot_grant_leadership(member):
    f = map_view(member)
    stamp(f.bgr, markers()['squad_digit_3'] * 255, 482, 422)
    # 自己的等级在昵称左侧。第二个等级遮住昵称开头时，红旗可能属于重叠的队友。
    gold = (26, 165, 235)
    cv2.circle(f.bgr, (530, 434), 12, gold, -1)
    assert member.map_role(Frame(f.bgr)) == (True, 3)
    cv2.circle(f.bgr, (574, 434), 12, gold, -1)
    assert member.map_role(Frame(f.bgr)) == (None, None)


def test_overlapping_name_hides_the_flag_but_not_the_squad_number(member):
    f = map_view(member)
    stamp(f.bgr, markers()['squad_digit_4'] * 255, 482, 422)
    # 其他人的昵称压在本号菱形左侧，仍然可以认出队号。
    f.bgr[423:449, 448:468] = 19
    f.bgr[430:444, 451:465] = 227
    assert member.map_role(Frame(f.bgr)) == (None, 4)
    f.bgr[423:449, 448:468] = 227
    assert member.map_role(Frame(f.bgr)) == (False, 4)


def test_partial_name_over_flag_leaves_the_pole_visible(member):
    f = map_view(member)
    stamp(f.bgr, markers()['squad_digit_3'] * 255, 482, 422)
    # 白字只覆盖旗面，下面还露着红色旗杆。单凭旗杆也不能把普通队员认成队长。
    f.bgr[423:435, 448:468] = 18
    f.bgr[423:433, 454:460] = 223
    assert member.map_role(Frame(f.bgr)) == (None, 3)
    f.bgr[435:449, 448:468] = 18
    assert member.map_role(Frame(f.bgr)) == (False, 3)


def test_captain_ambiguous_or_obscured_is_inconclusive(member):
    assert member.map_captain(Frame(blank())) is None
    assert member.map_captain(map_view(member, 5, badge=False, flag=False)) is None
    assert member.map_captain(map_view(member, badge=False)) is None
    # 人多时队友的金色称号能挡住队号和红旗，不能据此判定已被换下。
    for side in (slice(469, 482), slice(498, 512)):
        covered = map_view(member, flag=False)
        covered.bgr[425:454, side] = 0
        covered.bgr[416:424, 469:511] = (28, 181, 241)
        assert member.map_captain(covered) is None
    frame = map_view(member)
    stamp(frame.bgr, member.map_name, 780, 537)
    assert member.map_captain(frame) is None
    frame = map_view(member)
    frame.bgr[418:450, 448:468] = (15, 18, 164)
    assert member.map_captain(frame) is None


@pytest.mark.parametrize('y', [386, 433, 480])
def test_damage_bar_tracks_player_and_distinguishes_zero_from_full(member, y):
    image = blank()
    stamp(image, member.tally, 31, y + 1)
    assert member.damage_bar(Frame(image)) is None
    stamp(image, markers()['zero_damage'] * 255, 169, y + 2)
    assert member.damage_bar(Frame(image)) == (y, 0)
    # 第一名的条可以占满，也可以是 100.00%，不代表其他位置没有输出。
    image[y + 27:y + 34, 32:221] = (18, 83, 224)
    assert member.damage_bar(Frame(image)) == (y, 189)
    image[y + 27:y + 34, 55:221] = 0
    assert member.damage_bar(Frame(image)) == (y, 23)


@pytest.mark.parametrize('start,width,height,zero,expected', [
    (32, 2, 8, False, 2), (32, 3, 8, False, 3), (32, 4, 7, False, 4),
    (32, 1, 8, False, None), (33, 3, 8, False, None),
    (32, 3, 4, False, None), (32, 3, 8, True, None),
])
def test_very_short_damage_requires_a_solid_start_and_nonzero_text(member, start, width, height, zero, expected):
    image = blank()
    stamp(image, member.tally, 31, 481)
    digits = markers()['zero_damage']
    stamp(image, (digits if zero else np.flipud(digits)) * 255, 169, 482)
    image[506:506+height, start:start+width] = (18, 83, 224)
    assert member.damage_bar(Frame(image)) == ((480, expected) if expected else None)


@pytest.mark.parametrize('width', [2, 3])
@pytest.mark.parametrize('shift', [0, 4])
@pytest.mark.parametrize('row', [433, 480])
def test_sub_percent_damage_at_the_left_edge_needs_visible_text(member, width, shift, row):
    image = blank()
    stamp(image, member.tally, 31, row + 1)
    digits = markers()['zero_damage'].copy()
    # 低于 1% 时只剩条头。保留“0.”和百分号，画出两个不同于 0 的小数位。
    digits[:, 16:36] = 0
    for x in (16, 26):
        cv2.line(digits, (x+1, 4), (x+8, 4), 1, 2)
        cv2.line(digits, (x+8, 4), (x+3, 15), 1, 2)
    if shift:
        digits[:, :20] = np.pad(digits[:, :16], ((0, 0), (4, 0)))
    stamp(image, digits * 255, 169, row + 2)
    image[row+26:row+35, 30:30+width] = (18, 83, 224)
    if row == 433:
        image[row+26:row+30, 29] = (18, 83, 224)
    frame = Frame(image)
    frame.attack_button = True
    assert member.damage_bar(frame) == (row, 1)


@pytest.mark.parametrize('row', [433, 480])
@pytest.mark.parametrize('case', ['four', 'seven', 'eight', 'zero', 'glint', 'narrow', 'smear',
                                  'gap', 'no_left', 'no_right', 'no_head', 'offset', 'covered', 'settled'])
def test_tenths_only_damage_needs_a_distinct_middle_digit_and_solid_head(member, row, case):
    image = blank()
    stamp(image, member.tally, 31, row + 1)
    digits = markers()['zero_damage'].copy()
    # 0.40%、0.70%、0.80% 的两边都和 0.00% 一样。只画十分位的不同笔画。
    middle = digits[:, 16:26]
    if case == 'four':
        middle[:] = 0
        middle[3:16, 6:9] = 1
        middle[10:13, 1:] = 1
        cv2.line(middle, (7, 3), (2, 10), 1, 2)
    elif case == 'seven':
        middle[:] = 0
        middle[2:5, 1:10] = 1
        cv2.line(middle, (8, 4), (3, 14), 1, 2)
    elif case == 'glint':
        middle[7:10, 3:7] = 1
    elif case != 'zero':
        middle[7:10, :2] = 0
        middle[7:10, 2:9] = 1
        if case == 'narrow':
            middle[8:10, 4:7] = 0
        if case == 'smear':
            middle[4:15] = 1
        if case == 'gap':
            middle[12] = 0
        if case == 'no_left':
            digits[5:12, 2:6] = 0
        if case == 'no_right':
            digits[5:12, 29:34] = 1
    stamp(image, digits * 255, 172 if case == 'offset' else 169, row + 2)
    start = 31 if case == 'no_head' else 30
    image[row+26:row+34, start:32] = (18, 83, 224)
    if case == 'covered':
        image[row+25:row+35, 29:32] = (18, 83, 224)
    f = Frame(image)
    f.attack_button = case != 'settled'
    expected = (row, 1) if case in ('four', 'seven', 'eight') else None
    assert member.damage_bar(f) == expected


@pytest.mark.parametrize('column', [9, 12])
@pytest.mark.parametrize('case', ['visible', 'no_dot', 'no_top', 'short', 'wide', 'no_head', 'flash'])
def test_one_percent_prefix_requires_dot_stem_and_solid_bar_start(member, column, case):
    image = blank()
    stamp(image, member.tally, 31, 434)
    digits = markers()['zero_damage'].copy()
    # 1.05 和 1.15 的整数位位置不同。保留末位 5，第一位小数按实际宽度排布。
    digits[:, :16] = 0
    if column == 12:
        digits[:, 16:26] = 0
        digits[3:5, 21:26] = 1
        digits[5:16, 23:26] = 1
    digits[:, 26:36] = 0
    digits[3:5, 27:36] = digits[8:10, 27:35] = digits[14:16, 27:35] = 1
    digits[5:8, 27:30] = digits[10:14, 33:36] = 1
    digits[3:16, column:column+3] = 1
    if case != 'no_dot':
        digits[14:16, column+4:column+7] = 1
    if case != 'no_top':
        digits[3:5, column-2:column+2] = 1
    if case == 'short':
        digits[8:13, column:column+3] = 0
    if case == 'wide':
        digits[6:14, column-2:column+5] = 1
    stamp(image, digits * 255, 169, 435)
    start = 32 if case == 'no_head' else 30
    image[459:467, start:33] = (18, 83, 224)
    if case == 'flash':
        image[458:469, 30:33] = (18, 83, 224)
    f = Frame(image)
    f.attack_button = True
    assert member.damage_bar(f) == ((433, 1) if case == 'visible' else None)


@pytest.mark.parametrize('case', ['zero', 'blank', 'one_column', 'gap', 'thin', 'offset', 'covered',
                                  'no_percent', 'no_decimal', 'no_prefix', 'shifted_percent'])
def test_left_edge_alone_never_proves_damage(member, case):
    image = blank()
    stamp(image, member.tally, 31, 481)
    digits = markers()['zero_damage'].copy()
    if case != 'zero':
        digits[:, 16:36] = np.fliplr(digits[:, 16:36])
        digits[6:12, 16:36] = 1
    if case == 'no_percent':
        digits[:, 37:] = 0
    if case == 'no_decimal':
        digits[:, 16:36] = 0
    if case == 'no_prefix':
        digits[:, :16] = 0
    if case == 'blank':
        digits[:] = 0
    stamp(image, digits * 255, 174 if case == 'shifted_percent' else 169, 482)
    image[506:515, 30:32] = (18, 83, 224)
    if case == 'one_column':
        image[506:515, 31] = 0
    if case == 'gap':
        image[506:515, 33] = (18, 83, 224)
    if case == 'thin':
        image[510:515, 30:32] = 0
    if case == 'offset':
        image[506:515, 30] = 0
        image[506:515, 32] = (18, 83, 224)
    if case == 'covered':
        image[500:522, 27:32] = (18, 83, 224)
    frame = Frame(image)
    frame.attack_button = True
    assert member.damage_bar(frame) is None


@pytest.mark.parametrize('width', [19, 119, 189])
def test_orange_skill_across_both_borders_is_not_a_damage_bar(width):
    image = blank()
    image[454:475, 28:32+width] = (18, 83, 224)
    f = Frame(image)
    f.attack_button = True
    assert RaidMember._bar_at(f, 433) is None
    assert RaidMember._bar_at(f, 433, teammate=True) is None


@pytest.mark.parametrize('width', [0, 52, 189])
def test_dimmed_result_checks_the_damage_text_and_bar_together(member, width):
    from naruto_team_raid.vision import ORIGINS
    image = blank()
    stamp(image, member.tally, 31, 481)
    stamp(image, markers()['zero_damage'] * 156, 169, 482)
    image[507:514, 32:32+width] = (8, 46, 93)
    stamp(image, markers()['squad_clock'] * 255, *ORIGINS['squad_clock'])
    frame = Frame(image)
    frame.attack_button = False
    assert member.damage_bar(frame) == (480, width)
    frame.attack_button = True
    if width:
        assert member.damage_bar(frame) != (480, width)


def test_damage_bar_skips_obscured_rows_and_disconnected_color(member):
    image = blank()
    image[413:420, 32:221] = (18, 83, 224)
    assert member.damage_bar(Frame(image)) is None
    stamp(image, member.tally, 31, 434)
    image[460:467, 113:136] = (18, 83, 224)
    assert member.damage_bar(Frame(image)) is None


def test_skill_text_across_full_bar_does_not_look_like_lost_damage(member):
    image = blank()
    stamp(image, member.tally, 31, 387)
    bar = image[413:420, 32:221]
    bar[:] = (18, 83, 224)
    bar[1:6, 93:133] = 255
    bar[:, 170:] = 0
    assert member.damage_bar(Frame(image)) is None
    bar[:] = (18, 83, 224)
    bar[:, 93:95] = 0
    assert member.damage_bar(Frame(image)) == (386, 187)


@pytest.mark.parametrize('row,width', [(386, 164), (386, 71), (433, 89), (480, 49)])
def test_ultimate_covering_tail_and_percentage_does_not_shorten_a_continuous_bar(row, width):
    image = team_bars(189, 111, 98).bgr
    x = 32 + width
    image[row-7:row+46, x:221] = 0
    image[row-7:row+46, x+18:x+59] = 255
    f = Frame(image)
    f.attack_button = True
    assert RaidMember._bar_at(f, row) is None
    assert RaidMember._bar_at(f, row, teammate=True) is None


@pytest.mark.parametrize('case', ['percentage', 'white', 'black', 'other_row', 'full', 'settled'])
def test_large_letters_need_dark_outline_and_hidden_percentage_at_the_bar_end(case):
    width = 189 if case == 'full' else 93
    image = team_bars(189, width, 12).bgr
    x, y = 32 + width, 480 if case == 'other_row' else 433
    image[y-7:y+46, x:x+64] = 255 if case == 'white' else 0
    if case != 'black':
        image[y-7:y+46, x+18:x+59] = 255
    if case == 'percentage':
        stamp(image, markers()['zero_damage'][:, 37:] * 255, 206, y + 2)
    f = Frame(image)
    f.attack_button = case != 'settled'
    assert RaidMember._bar_at(f, 433) == (433, width)


@pytest.mark.parametrize('column', (2, 16, 26))
def test_tiny_percentage_must_not_be_read_as_zero(member, column):
    image = blank()
    stamp(image, member.tally, 31, 387)
    digits = markers()['zero_damage'].copy()
    # 模拟其中一位显示 8，百分比条还不到一像素。
    digits[7:11, column:column + 10] = 1
    stamp(image, digits * 255, 169, 388)
    assert member.damage_bar(Frame(image)) is None
