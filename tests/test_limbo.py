"""轮墓边狱的阶段与小地图。仅构造局部游戏标记，不依赖玩家数据。"""
import cv2
import numpy as np
import pytest

from naruto_team_raid.limbo.battle import BattlePlan, MadaraBattle
from naruto_team_raid.limbo.navigation import GhostRoom, direction, return_from_camp, return_from_lower_room, travel
from naruto_team_raid.limbo.vision import (
    BOSS_ROOM, CAMP, cannot_leave_camp, center, covered_return_gate, current_tile, gathered_teammates,
    player_ring, portal, respawn_feet, stage, targets, victory,
)
from naruto_team_raid.member import RaidMember
from naruto_team_raid.vision import ORIGINS, Frame, markers


def stamp(frame, name, xy=None):
    x, y = xy or ORIGINS[name]
    mark = markers()[name]
    h, w = mark.shape
    frame.mask[y:y+h, x:x+w] = mark


def scene(*names):
    frame = Frame(np.zeros((810, 1440, 3), np.uint8))
    for name in names:
        stamp(frame, name)
    return frame


@pytest.mark.parametrize('number,header', [(1, 'limbo_one'), (2, 'limbo_two'), (3, 'limbo_three')])
def test_header_needs_both_map_and_lives(number, header):
    frame = scene(header)
    assert stage(frame) is None
    stamp(frame, 'revive')
    assert stage(frame) is None
    stamp(frame, 'map')
    assert stage(frame) is None
    stamp(frame, 'map', (970, 120))
    assert stage(frame) == number


@pytest.mark.parametrize('number,header', [(1, 'limbo_one'), (2, 'limbo_two'), (3, 'limbo_three')])
@pytest.mark.parametrize('offset', [-2, 0, 2, 4])
def test_limbo_lives_below_common_origin_keeps_phase(number, header, offset):
    f = scene()
    stamp(f, 'map', (970 + offset, 120 + offset))
    x, y = ORIGINS[header]
    stamp(f, header, (x + offset, y + offset))
    assert stage(f) is None
    stamp(f, 'revive', (645 + offset, 124 + offset))
    assert stage(f) == number


@pytest.mark.parametrize('case', ['other_row', 'no_map', 'no_phase'])
def test_lower_limbo_lives_do_not_replace_map_or_phase(case):
    f = scene()
    if case != 'no_map':
        stamp(f, 'map', (970, 120))
    if case != 'no_phase':
        stamp(f, 'limbo_two')
    stamp(f, 'revive', (645, 143 if case == 'other_row' else 126))
    assert stage(f) is None


def test_inconsistent_phase_waits_for_a_clear_frame():
    frame = scene('limbo_one', 'limbo_two', 'revive')
    stamp(frame, 'map', (970, 120))
    assert stage(frame) is None


def ring(frame, x, y):
    cv2.rectangle(frame.bgr, (x - 26, y - 26), (x + 26, y + 26), (20, 220, 238), 3)


@pytest.mark.parametrize('phase,position', [(1, (0, 0)), (1, (0, 1)), (2, (0, 1)), (2, (2, 0)),
                                             (3, (1, 2)), (3, CAMP), (3, BOSS_ROOM)])
def test_find_current_tile_by_outer_ring(phase, position):
    frame = scene()
    point = (1012, 195 + 61 * position[1]) if phase == 1 else center(position)
    ring(frame, *point)
    assert current_tile(frame, phase) == position
    assert current_tile(frame, None) is None


def test_second_phase_waits_out_a_bright_teammate_ping():
    frame = scene()
    x, y = center((1, 1))
    cv2.rectangle(frame.bgr, (x-26, y-26), (x+26, y+26), (20, 220, 238), 2)
    ring(frame, *center((1, 2)))
    assert current_tile(frame, 2) is None
    frame.bgr[y+31:y+91] = 0
    assert current_tile(Frame(frame.bgr), 2) == (1, 1)


def test_boss_door_only_exists_in_third_stage():
    frame = scene()
    ring(frame, *center(BOSS_ROOM))
    assert current_tile(frame, 2) is None
    ring(frame, *center(CAMP))
    assert current_tile(Frame(frame.bgr), 3) is None


def test_scan_different_icons_for_each_stage():
    frame = scene()
    for name, pos in [('limbo_ghost', (3, 1)), ('limbo_zetsu', (1, 2))]:
        x, y = center(pos)
        stamp(frame, name, (x - 21, y - 21))
    assert targets(frame, 1) == []
    assert targets(frame, 2) == [(3, 1)]
    assert targets(frame, 3) == [(1, 2)]


def badged_room(visible=True, offset=0, badges=(1, 2, 3, 5), color=(165, 155, 145)):
    image = np.zeros((810, 1440, 3), np.uint8)
    x, y = center((1, 0))
    if visible:
        patch = image[y-21:y+21, x-21+offset:x+21+offset]
        patch[markers()['limbo_ghost'] != 0] = color
    for number in badges:
        col = x - 17 + ((number - 1) % 3) * 17
        row = y - 8 + ((number - 1) // 3) * 17
        cv2.rectangle(image, (col - 7, row - 7), (col + 7, row + 7), (15, 28, 57), -1)
        cv2.rectangle(image, (col - 7, row - 7), (col + 7, row + 7), (0, 172, 235), 2)
        cv2.line(image, (col, row - 3), (col, row + 3), (255, 255, 255), 2)
    return Frame(image)


@pytest.mark.parametrize('badges', [(1, 2, 3, 5), (1, 2, 4, 5, 6)])
@pytest.mark.parametrize('offset', [-2, 0, 2])
def test_recognize_partly_visible_ghost_under_team_numbers(badges, offset):
    frame = badged_room(True, offset, badges)
    x, y = center((1, 0))
    assert not frame.find('limbo_ghost', (x - 25, y - 25, x + 25, y + 25), .58)
    assert targets(frame, 2) == [(1, 0)]
    assert direction(2, (2, 2), targets(frame, 2)) == 'left'
    assert targets(frame, 3) == []
    assert targets(badged_room(False, offset, badges), 2) == []


def search_frame(badges=(1, 2, 5, 6)):
    frame = badged_room(False, badges=badges)
    stamp(frame, 'guide')
    return frame


@pytest.mark.parametrize('badges', [(1, 2, 5, 6), (1, 2, 4, 5, 6), (2, 3, 4, 5)])
def test_search_prefers_an_adjacent_gathering_without_inventing_a_ghost(badges):
    frame = search_frame(badges)
    assert gathered_teammates(frame, (1, 0))
    assert not targets(frame, 2)
    plan = BattlePlan()
    assert plan.step(frame, 2, (1, 1), [], 0) == ('waiting', None)
    assert plan.step(frame, 2, (1, 1), [], 1.4)[0] == 'up'
    assert plan.step(frame, 2, (1, 1), [], 6.4)[0] == 'up'
    assert not plan.cleared
    assert plan.step(search_frame(()), 2, (1, 1), [], 7)[0] == 'right'


@pytest.mark.parametrize('case', ['few', 'no_digits', 'one_frame', 'missing_pos', 'stale', 'visited',
                                  'diagonal', 'target', 'seen_before', 'fought', 'cleared', 'third'])
def test_first_ghost_search_needs_two_current_unambiguous_observations(case):
    plan = BattlePlan()
    phase = 3 if case == 'third' else 2
    pos = (2, 1) if case == 'diagonal' else (1, 1)
    frame = search_frame((1, 2, 5)) if case == 'few' else search_frame()
    if case == 'no_digits':
        frame.bgr[frame.bgr[:, :, 0] == 255] = 0
    if case == 'visited':
        plan.step(frame, 2, (1, 0), [], -2)
    if case == 'cleared':
        plan.cleared.add((3, 2))
    first = search_frame(()) if case == 'one_frame' else frame
    if case == 'fought':
        first = ghost_combat()
    plan.step(first, phase, pos, [(3, 1)] if case == 'seen_before' else [], 0)
    if case == 'missing_pos':
        plan.step(frame, 2, None, [], 1)
    if case == 'fought':
        plan.step(frame, 2, pos, [], 1)
    known = [(3, 1)] if case == 'target' else []
    assert plan.step(frame, phase, pos, known, 7 if case == 'stale' else 2)[0] == 'right'


def test_first_ghost_gathering_two_steps_away_needs_three_views_then_a_fresh_turn():
    f = search_frame()
    p = BattlePlan()
    assert p.step(f, 2, (2, 1), [], 0) == ('waiting', None)
    assert p.step(f, 2, (2, 1), [], 2)[0] == 'right'
    assert p.step(f, 2, (2, 1), [], 4)[0] == 'left'
    assert p.step(f, 2, (1, 1), [], 5) == ('waiting', None)
    assert p.step(f, 2, (1, 1), [], 7)[0] == 'up'
    assert not p.cleared and (1, 0) not in p.visited


@pytest.mark.parametrize('case', ['uncertain', 'missing', 'stale', 'visited', 'far', 'real-target', 'phase'])
def test_distant_team_numbers_never_replace_current_map_evidence(case):
    f = search_frame()
    p = BattlePlan()
    if case == 'visited':
        p.step(f, 2, (1, 0), [], -2)
    if case == 'far':
        # 从中格走到右边，正常搜索下一步朝上，跟随左上格的人群才会折返。
        p.step(search_frame(()), 2, (2, 1), [], -2)
    pos = (3, 1) if case == 'far' else (2, 1)
    phase = 3 if case == 'phase' else 2
    p.step(f, phase, pos, [], 0)
    p.step(f, phase, None if case == 'uncertain' else pos, [], 1)
    final = search_frame(()) if case == 'missing' else f
    known = [(3, 1)] if case == 'real-target' else []
    assert p.step(final, phase, pos, known, 8 if case == 'stale' else 2)[0] != 'left'


def test_search_ignores_conflicting_badges_and_does_not_carry_them_across_rooms():
    frame = search_frame()
    x, y = center((1, 0))
    xx, yy = center((1, 2))
    frame.bgr[yy-18:yy+18, xx-26:xx+26] = frame.bgr[y-18:y+18, x-26:x+26]
    assert gathered_teammates(frame, (1, 2))
    plan = BattlePlan()
    plan.step(frame, 2, (1, 1), [], 0)
    assert plan.step(frame, 2, (1, 1), [], 2)[0] == 'right'
    plan.step(search_frame(), 2, (2, 0), [], 3)
    plan.step(search_frame(), 2, (1, 1), [], 4)
    assert plan.step(search_frame(), 2, (1, 1), [], 6)[0] == 'up'


def test_ghost_needs_matching_outline_beside_badges():
    for color in ((255, 255, 255), (169, 128, 213)):
        assert not targets(badged_room(color=color), 2)
    frame = badged_room(False)
    x, y = center((1, 0))
    # 灰色边框与队号重叠，但没有头像轮廓。
    cv2.rectangle(frame.bgr, (x - 20, y - 20), (x + 20, y + 20), (165, 155, 145), 3)
    assert not targets(Frame(frame.bgr), 2)


@pytest.mark.parametrize('phase', [2, 3, None])
def test_seek_bottom_door_after_fighting_at_the_right_wall(monkeypatch, phase):
    from naruto_team_raid.limbo import navigation
    from naruto_team_raid.limbo.vision import LimboFrame

    frame = LimboFrame(np.zeros((810, 1440, 3), np.uint8))
    if phase:
        stamp(frame, 'map', (970, 120))
        stamp(frame, 'revive')
        stamp(frame, 'limbo_two' if phase == 2 else 'limbo_three')
    assert frame.stage == phase
    frame.attack_button = True
    monkeypatch.setattr(navigation, 'portal', lambda *_: (.63, 1223, 700))
    monkeypatch.setattr(navigation, 'player_ring', lambda _: (1391, 790))
    assert travel(frame, 'down', 0)[0] == 328
    assert (travel(frame, 'down', 2)[0] < 328) == (phase == 2)
    monkeypatch.setattr(navigation, 'player_ring', lambda _: (1391, 600))
    assert travel(frame, 'down', 2)[0] == 328
    monkeypatch.setattr(navigation, 'player_ring', lambda _: None)
    for gate in ((.82, 338, 764), (.75, 338, 764), (.82, 338, 620), (.82, 1223, 764)):
        monkeypatch.setattr(navigation, 'portal', lambda *_, value=gate: value)
        assert travel(frame, 'down', 0)[0] == 328
        assert (travel(frame, 'down', 2)[0] < 328) == (phase == 2 and gate == (.82, 338, 764))


def test_ten_revives_are_not_mistaken_for_zero():
    assert cannot_leave_camp(scene('limbo_blocked'))
    assert cannot_leave_camp(scene('limbo_empty'))
    frame = scene('revive')
    stamp(frame, 'limbo_empty', (799, 127))
    assert not cannot_leave_camp(frame)
    assert not cannot_leave_camp(scene())


def test_victory_needs_the_correct_title_time_and_back():
    labels = ('back', 'clear_time', 'limbo_result')
    assert victory(scene(*labels))
    for missing in labels:
        assert not victory(scene(*(name for name in labels if name != missing)))
    assert not victory(scene('back', 'clear_time', 'victory'))


def test_lower_room_uses_current_player_label_if_ring_is_missing():
    player = RaidMember(np.random.default_rng(8).integers(0, 255, (29, 143), dtype=np.uint8))
    f = scene()
    assert respawn_feet(f, player) is None
    f.bgr[451:483, 369:526] = player.map_name[:, :, None]
    assert respawn_feet(f, player) == (414, 692)
    assert respawn_feet(f, None) is None
    f.bgr[280:312, 776:933] = player.map_name[:, :, None]
    assert respawn_feet(f, player) is None


@pytest.mark.parametrize('y,expected', [(556, (485, 612, 1340)), (310, (485, 612, 479)), (231, (625, 825, 996))])
def test_camp_return_follows_own_name_at_right_wall_when_ring_is_gone(y, expected):
    player = RaidMember(np.random.default_rng(8).integers(0, 255, (29, 143), dtype=np.uint8))
    f = scene()
    f.bgr[y:y+32, 1260:1417] = player.map_name[:, :, None]
    assert respawn_feet(f, player) == (1305, y + 241)
    assert return_from_camp(f, player) == expected
    f.attack_button = True
    assert return_from_camp(f, player) is None
    f.attack_button = False
    stamp(f, 'limbo_blocked')
    assert return_from_camp(f, player) is None


@pytest.mark.parametrize('x,y', [(1337, 644), (1287, 602), (1351, 598), (1277, 602)])
def test_camp_right_door_hidden_by_own_ring_corrects_up_from_below(monkeypatch, x, y):
    from naruto_team_raid.limbo import navigation

    f = scene()
    monkeypatch.setattr(navigation, 'portal', lambda *_: (.65, 1070, 512))
    monkeypatch.setattr(navigation, 'player_ring', lambda _: (x, y))
    for attempt in (2, 4, 5, 6):
        dx, dy, ms = travel(f, 'right', attempt, camp=True)
        assert dx > 328 and dy < 660 and 260 <= ms <= 680
    assert travel(f, 'right', 7, camp=True) == travel(f, 'right', 7)
    assert travel(f, 'right', 2)[1] > 826
    assert travel(f, 'left', 2, camp=True) == travel(f, 'left', 2)
    f.attack_button = True
    assert travel(f, 'right', 2, camp=True) == travel(f, 'right', 2)


def test_camp_aligns_to_visible_arrow_then_stops_adjusting_on_arrival(monkeypatch):
    from naruto_team_raid.limbo import navigation

    plan = BattlePlan()
    f = scene()
    monkeypatch.setattr(navigation, 'portal', lambda *_: (.88, 1332, 547))
    monkeypatch.setattr(navigation, 'player_ring', lambda _: (900, 527))
    assert plan.step(f, 3, CAMP, [], 0) == ('waiting', None)
    way, command = plan.step(f, 3, CAMP, [], 3)
    assert way == 'right' and 810 <= command[1] <= 845
    monkeypatch.setattr(navigation, 'player_ring', lambda _: (1337, 644))
    monkeypatch.setattr(navigation, 'portal', lambda *_: (.65, 1070, 512))
    assert plan.step(f, 3, CAMP, [], 6)[1][1] < 650
    monkeypatch.setattr(navigation, 'player_ring', lambda _: (1320, 533))
    assert plan.step(f, 3, CAMP, [], 8) == ('right', (626, 818, 890))
    f.attack_button = True
    assert plan.step(f, 3, BOSS_ROOM, [], 10) == ('waiting', None)
    assert plan.step(f, 3, BOSS_ROOM, [], 11) == ('fight', None)


@pytest.mark.parametrize('feet', [(1278, 497), (1268, 502), (1281, 486)])
def test_high_right_wall_in_camp_adjusts_down_before_repeating_flat_move(monkeypatch, feet):
    from naruto_team_raid.limbo import navigation

    f = scene()
    monkeypatch.setattr(navigation, 'portal', lambda *_: (.73, 1058, 465))
    monkeypatch.setattr(navigation, 'player_ring', lambda _: feet)
    x, y, ms = travel(f, 'right', 1, camp=True)
    assert x > 328 and y > 950 and 195 <= ms < 400
    assert travel(f, 'right', 1) != (x, y, ms)
    monkeypatch.setattr(navigation, 'player_ring', lambda _: (1278, 540))
    assert travel(f, 'right', 2, camp=True) == (626, 818, 890)
    f.attack_button = True
    assert travel(f, 'right', 1, camp=True) == travel(f, 'right', 1)


def respawn_scene(x, y):
    player = RaidMember(np.random.default_rng(71).integers(0, 255, (29, 143), dtype=np.uint8))
    f = scene()
    f.bgr[y-241:y-209, x-45:x+112] = player.map_name[:, :, None]
    return f, player


@pytest.mark.parametrize('x,y', [(310, 455), (337, 472), (365, 490)])
def test_camp_leftmost_spawn_uses_proven_diagonal_first_but_does_not_repeat(x, y):
    f, player = respawn_scene(x, y)
    assert return_from_camp(f, player) == (628, 858, 1730)
    dx, dy, ms = return_from_camp(f, player, attempt=1)
    assert 328 < dx < 515 and dy > 998 and 300 <= ms <= 630
    assert return_from_camp(f, player, attempt=2) is None
    assert return_from_camp(f, player, attempt=3) == (628, 858, 1730)


@pytest.mark.parametrize('x,y', [(337, 494), (425, 472), (444, 450), (696, 502)])
def test_return_from_upper_camp_leaves_the_up_door_lane_before_crossing(x, y):
    f, player = respawn_scene(x, y)
    assert respawn_feet(f, player) == (x, y)
    for attempt in (0, 1):
        dx, dy, ms = return_from_camp(f, player, attempt=attempt)
        assert 328 < dx < 515 and dy > 998 and 300 <= ms <= 630
    assert return_from_camp(f, player, attempt=2) is None


@pytest.mark.parametrize('x,y', [(337, 472), (424, 472)])
def test_camp_retry_from_left_spawn_avoids_second_push_into_upper_wall(x, y):
    f, player = respawn_scene(x, y)
    assert return_from_camp(f, player, attempt=3) == (628, 858, 1730)
    assert not return_from_camp(f, player, attempt=4)
    assert not return_from_camp(f, player, attempt=8)


@pytest.mark.parametrize('case', ['near', 'far', 'dim', 'high', 'unknown', 'wrong-side', 'ring', 'blocked',
                                  'combat', 'expired'])
def test_camp_crosses_above_lower_gate_only_at_confirmed_own_position(monkeypatch, case):
    from naruto_team_raid.limbo import navigation

    f, player = respawn_scene(690 if case == 'wrong-side' else 424, 538)
    gate = {'far': (.93, 948, 757), 'dim': (.69, 407, 757), 'high': (.95, 407, 676)}.get(case, (.90, 407, 757))
    monkeypatch.setattr(navigation, 'portal', lambda _, side: gate if side == 'down' else (0, 0, 0))
    if case == 'unknown':
        player = None
    if case == 'ring':
        monkeypatch.setattr(navigation, 'player_ring', lambda _: (337, 470))
    if case == 'blocked':
        stamp(f, 'limbo_blocked')
    f.attack_button = case == 'combat'
    move = return_from_camp(f, player, attempt=5 if case == 'expired' else 4)
    assert move == ((584, 826, 2408) if case == 'near' else None)


@pytest.mark.parametrize('case', ['far', 'above', 'below', 'unknown', 'ring', 'blocked', 'combat'])
def test_camp_retry_does_not_treat_other_positions_as_left_spawn(monkeypatch, case):
    from naruto_team_raid.limbo import navigation

    f, player = respawn_scene(896 if case == 'far' else 337, {'above': 430, 'below': 505}.get(case, 472))
    if case == 'unknown':
        player = None
    if case == 'ring':
        monkeypatch.setattr(navigation, 'player_ring', lambda _: (337, 470))
    if case == 'blocked':
        stamp(f, 'limbo_blocked')
    f.attack_button = case == 'combat'
    assert not return_from_camp(f, player, attempt=3)


@pytest.mark.parametrize('x,y', [(424, 540), (424, 564), (966, 589)])
def test_camp_name_in_door_lane_stays_out_of_upper_row(x, y):
    f, player = respawn_scene(x, y)
    dx, dy, ms = return_from_camp(f, player, attempt=3)
    assert dx > 550 and 790 <= dy <= 865 and 1300 < ms < 2700
    assert return_from_camp(f, player, attempt=4) is None


@pytest.mark.parametrize('problem', ['unknown', 'twin', 'ring', 'combat', 'blocked', 'empty', 'lower'])
def test_hidden_camp_ring_requires_unique_own_name_and_permission(problem):
    f, player = respawn_scene(337, 665 if problem == 'lower' else 472)
    if problem == 'unknown':
        player = None
    elif problem == 'twin':
        f.bgr[311:343, 778:935] = player.map_name[:, :, None]
    elif problem == 'ring':
        cv2.ellipse(f.bgr, (602, 572), (92, 28), 0, 0, 360, (245, 199, 42), 10)
        f = Frame(f.bgr)
    elif problem == 'combat':
        f.attack_button = True
    elif problem != 'lower':
        stamp(f, 'limbo_' + problem)
    assert return_from_camp(f, player) is None


@pytest.mark.parametrize('attempt,x,y,gate', [(2, 519, 540, (.99, 1253, 462)),
                                               (3, 561, 538, (.95, 1256, 461)),
                                               (4, 540, 538, (.97, 1254, 462)),
                                               (6, 1135, 556, (.97, 1248, 462)),
                                               (6, 1177, 557, (.79, 1253, 460))])
def test_camp_retry_aims_at_visible_right_gate_by_own_name(monkeypatch, attempt, x, y, gate):
    from naruto_team_raid.limbo import navigation

    f, player = respawn_scene(x, y)
    monkeypatch.setattr(navigation, 'portal', lambda _, side: gate if side == 'right' else (0, 0, 0))
    move = return_from_camp(f, player, attempt=attempt)
    assert move is not None
    dx, dy, ms = move
    assert dx > 470 and dy < 800
    assert (1100 < ms <= 1700) if x < 1000 else (360 <= ms < 900)


@pytest.mark.parametrize('gate', [(.70, 1254, 462), (.94, 1070, 452), (.93, 1250, 396),
                                  (.93, 1250, 592), (.93, 1250, 542)])
def test_camp_retry_requires_a_clear_high_gate_beyond_the_player(monkeypatch, gate):
    from naruto_team_raid.limbo import navigation

    f, player = respawn_scene(1135, 556)
    monkeypatch.setattr(navigation, 'portal', lambda *_: gate)
    assert return_from_camp(f, player, attempt=5) is None


@pytest.mark.parametrize('case', ['no_name', 'ring', 'attack', 'empty', 'upper', 'spent', 'blocked'])
def test_camp_visible_gate_keeps_existing_safeguards(monkeypatch, case):
    from naruto_team_raid.limbo import navigation

    monkeypatch.setattr(navigation, 'portal', lambda *_: (.96, 1250, 462))
    f, player = respawn_scene(1135, 460 if case == 'upper' else 556)
    if case == 'no_name':
        player = None
    elif case == 'ring':
        monkeypatch.setattr(navigation, 'player_ring', lambda _: (720, 563))
    elif case == 'attack':
        f.attack_button = True
    elif case in ('empty', 'blocked'):
        stamp(f, 'limbo_' + case)
    assert return_from_camp(f, player, attempt=7 if case == 'spent' else 5) is None


@pytest.mark.parametrize('case', ['covered', 'guide', 'gray', 'dim', 'shifted', 'fragment', 'bright', 'clear-elsewhere',
                                  'other-name', 'active', 'blocked', 'spent'])
def test_camp_retry_checks_the_visible_half_of_a_gate_behind_a_teammate(monkeypatch, case):
    from naruto_team_raid.limbo import navigation

    f, player = respawn_scene(540, 540)
    gate = cv2.resize(markers()['limbo_gate_right'] * 8, (87, 141))[:, :60]
    gate = cv2.convertScaleAbs(gate, alpha=1 if case == 'dim' else 1.3)
    y = 369 if case == 'shifted' else 392
    if case == 'bright':
        gate[:] = 255
    if case == 'fragment':
        gate[:90] = 0
    # 只露出箭尾，右侧被遮挡。灰白或偏红的字效不能替代门的金色亮边。
    f.bgr[y:y+141, 1206:1266, 2] = gate
    f.bgr[y:y+141, 1206:1266, 1] = gate if case == 'gray' else gate * .75
    if case == 'gray':
        f.bgr[y:y+141, 1206:1266, 0] = gate
    if case == 'guide':
        f.bgr[y:y+141, 1206:1266, 1] = 0
    if case == 'blocked':
        stamp(f, 'limbo_blocked')
    f.attack_button = case == 'active'
    full = (.94, 1251, 544) if case == 'clear-elsewhere' else (.72, 1063, 464)
    monkeypatch.setattr(navigation, 'portal', lambda *_: full)
    move = return_from_camp(f, None if case == 'other-name' else player, attempt=7 if case == 'spent' else 4)
    if case == 'covered':
        assert move and move[0] > 500 and move[1] < 800 and 1100 < move[2] <= 1700
    else:
        assert move is None


def test_camp_name_correction_respects_room_wait_retries_fallback_and_reentry():
    f, player = respawn_scene(337, 472)
    plan = BattlePlan(player)
    for t in (0, 1.9):
        assert plan.step(f, 3, CAMP, [], t) == ('waiting', None)
    assert plan.step(f, 3, CAMP, [], 2.2) == ('return', (628, 858, 1730))
    way, move = plan.step(f, 3, CAMP, [], 4)
    assert way == 'return' and move[1] > 998
    assert plan.step(f, 3, CAMP, [], 6) == ('right', travel(f, 'right', 2, camp=True))
    lane, _ = respawn_scene(424, 540)
    assert plan.step(lane, 3, CAMP, [], 9)[1][1] == 826
    wall, _ = respawn_scene(1305, 564)
    assert plan.step(wall, 3, CAMP, [], 13) == ('return', (485, 612, 540))
    assert plan.step(f, 3, BOSS_ROOM, [], 16) == ('waiting', None)
    assert plan.step(f, 3, CAMP, [], 18) == ('waiting', None)
    assert plan.step(f, 3, CAMP, [], 21) == ('return', (628, 858, 1730))


def test_second_stage_or_non_camp_room_does_not_use_camp_name_correction():
    f, player = respawn_scene(337, 472)
    for phase, tile in ((2, (0, 1)), (2, CAMP), (3, (2, 1)), (3, BOSS_ROOM)):
        plan = BattlePlan(player)
        assert plan.step(f, phase, tile, [], 1) == ('waiting', None)
        assert plan.step(f, phase, tile, [], 4)[0] != 'return'


def test_no_camp_correction_for_teammate_or_active_blue_ring():
    f = scene()
    player = RaidMember(np.random.default_rng(8).integers(0, 255, (29, 143), dtype=np.uint8))
    assert return_from_camp(f, player) is None
    f.bgr[310:342, 1260:1417] = player.map_name[:, :, None]
    cv2.ellipse(f.bgr, (482, 602), (97, 31), 0, 0, 360, (246, 199, 42), 8)
    assert return_from_camp(Frame(f.bgr), player) is None


def test_lower_room_return_requires_current_phase_and_location():
    assert return_from_lower_room(1, (0, 1), (414, 692), 560) == (399, 580, 920)
    assert return_from_lower_room(1, (0, 1), (672, 508)) == (68, 760, 530)
    assert return_from_lower_room(1, (0, 1), (414, 692)) is None
    assert return_from_lower_room(1, (0, 1), (504, 687)) == (255, 581, 777)
    assert return_from_lower_room(1, (0, 1), (1009, 522)) == (570, 696, 454)
    for phase, pos, feet in [(2, (0, 1), (504, 687)), (1, (0, 0), (504, 687)),
                             (1, (0, 1), None), (1, None, (1009, 522)), (1, (0, 1), (780, 581))]:
        assert return_from_lower_room(phase, pos, feet) is None


@pytest.mark.parametrize('x,y,gate', [(1018, 662, 906), (983, 667, 907), (1040, 670, 897)])
def test_lower_room_right_spawn_moves_to_visible_upper_left_gate(x, y, gate):
    dx, dy, ms = return_from_lower_room(1, (0, 1), (x, y), gate)
    assert 185 <= dx < 328 and 550 <= dy < 661 and 620 <= ms <= 965


@pytest.mark.parametrize('gate', [None, 284, 1152, 1026, 699])
def test_lower_room_right_spawn_ignores_missing_or_unrelated_arrows(gate):
    assert return_from_lower_room(1, (0, 1), (1018, 662), gate) is None
    assert return_from_lower_room(1, (0, 0), (1018, 662), 906) is None
    assert return_from_lower_room(2, (0, 1), (1018, 662), 906) is None


def lower_room_with_hidden_gate(x, y, *, gold=True):
    f, member = respawn_scene(x, y)
    tail = cv2.resize(markers()['limbo_gate_up'] * 8, (144, 93))[46:, 38:105]
    patch = f.bgr[525:572, x-151:x-84]
    patch[:, :, 2] = tail
    if gold:
        patch[:, :, 1] = tail * .75
    stamp(f, 'guide')
    stamp(f, 'members')
    return f, member


@pytest.mark.parametrize('x', [477, 492, 519])
def test_lower_room_hidden_gate_rechecks_current_name_and_tail(x):
    f, member = lower_room_with_hidden_gate(x, 504)
    assert portal(f, 'up')[0] < .75
    plan = BattlePlan(member)
    assert plan.step(f, 1, (0, 1), [], 0) == ('waiting', None)
    way, (dx, dy, ms) = plan.step(f, 1, (0, 1), [], 2)
    assert way == 'return' and dx < 200 and 660 < dy < 780 and 230 <= ms <= 340
    f.bgr[525:572] = 0
    fresh = Frame(f.bgr)
    stamp(fresh, 'guide')
    stamp(fresh, 'members')
    assert plan.step(fresh, 1, (0, 1), [], 4) == ('waiting', None)


@pytest.mark.parametrize('case', ['no-name', 'other-name', 'red', 'low', 'side', 'attacking', 'no-guide'])
def test_lower_room_hidden_gate_does_not_move_on_unrelated_signals(case):
    x = 404 if case == 'side' else 477
    y = 555 if case == 'low' else 504
    f, member = lower_room_with_hidden_gate(x, y, gold=case != 'red')
    if case == 'no-name':
        member = None
        f.feet = (x, y)
    if case == 'other-name':
        member = RaidMember(np.random.default_rng(87).integers(0, 255, (29, 143), dtype=np.uint8))
    if case == 'no-guide':
        f.mask[:] = 0
    if case == 'attacking':
        f.attack_button = True
    if case not in ('attacking', 'no-guide'):
        assert covered_return_gate(f, respawn_feet(f, member)) is None
    plan = BattlePlan(member)
    plan.step(f, 1, (0, 1), [], 0)
    assert plan.step(f, 1, (0, 1), [], 2)[0] != 'return'


@pytest.mark.parametrize('gate', [None, 281, 456, 602])
def test_left_upper_return_ignores_chat_icon_and_opposite_gate(gate):
    assert return_from_lower_room(1, (0, 1), (477, 504), gate) is None


def ghost_combat(x=None, y=614, *, label=True, color=(250, 218, 61), green=152):
    f = scene('limbo_ghost_health') if label else scene()
    f.attack_button = True
    f.bgr[749:757, 269:810] = 15, green, 233
    if x is not None:
        cv2.ellipse(f.bgr, (x, y), (64, 23), 0, 0, 360, color, 5)
    return f


def stalled_ghost():
    p = BattlePlan()
    for now in range(10):
        result = p.step(ghost_combat(), 2, (1, 1), [(1, 1)], now)
        assert result == ('fight' if now else 'waiting', None)
    return p


@pytest.mark.parametrize('x,y,expected', [(68, 611, 608), (1390, 510, 48)])
def test_ghost_returns_once_after_stall_and_two_confirmed_edge_rings(x, y, expected):
    p = stalled_ghost()

    def act(now, green=152):
        return p.step(ghost_combat(x, y, green=green), 2, (1, 1), [(1, 1)], now)

    assert act(10) == ('fight', None)
    assert act(11) == ('adjust', (expected, 825, 680))
    assert all(act(t) == ('fight', None) for t in range(12, 19))
    assert all(act(t, 106) == ('fight', None) for t in range(19, 28))
    assert act(28, 106) == ('adjust', (expected, 825, 680))


@pytest.mark.parametrize('case', ['other_edge', 'center', 'dark', 'missing', 'skill', 'flash',
                                  'new_hp', 'no_hp', 'no_label', 'gap', 'new_room', 'high', 'vertical'])
def test_ghost_edge_confirmation_excludes_uncertain_frames(case):
    p = stalled_ghost()
    assert p.step(ghost_combat(68), 2, (1, 1), [(1, 1)], 10) == ('fight', None)
    f = ghost_combat(68)
    cell, now = (1, 1), 11
    if case == 'other_edge':
        f = ghost_combat(1390)
    elif case == 'center':
        f = ghost_combat(568)
    elif case == 'dark':
        f = ghost_combat(68, color=(185, 110, 28))
    elif case == 'missing':
        f = ghost_combat()
    elif case == 'skill':
        f = ghost_combat(68, color=(185, 110, 28))
        cv2.rectangle(f.bgr, (1212, 460), (1355, 580), (250, 218, 61), -1)
    elif case == 'flash':
        f.impact_flash = True
    elif case == 'new_hp':
        f = ghost_combat(68, green=119)
    elif case == 'no_hp':
        f.bgr[749:757, 269:810] = 0
    elif case == 'no_label':
        f = ghost_combat(68, label=False)
    elif case == 'gap':
        now = 14
    elif case == 'new_room':
        cell = (2, 1)
    elif case == 'high':
        f = ghost_combat(68, 438)
    elif case == 'vertical':
        f = ghost_combat(68, 512)
    assert p.step(f, 2, cell, [cell], now)[1] is None
    if case != 'new_room':
        assert p.step(ghost_combat(68), 2, cell, [cell], now + 1)[1] is None


@pytest.mark.parametrize('case', ['map', 'button', 'fallen', 'offline', 'effect'])
def test_interrupted_ghost_fight_forgets_pending_edge(case):
    p = stalled_ghost()
    cell = (1, 1)
    assert p.step(ghost_combat(68), 2, cell, [cell], 10)[1] is None
    f = ghost_combat(68)
    if case == 'map':
        cell = None
    elif case == 'button':
        f.attack_button = False
    elif case == 'effect':
        f.bgr[540:665, :148] = (250, 218, 61)
    else:
        portrait = limbo_portrait(offline=case == 'offline', empty=case == 'fallen')
        f.bgr[:108] = portrait.bgr[:108]
    assert p.step(f, 2, cell, [(1, 1)], 11)[1] is None
    assert p.step(ghost_combat(68), 2, (1, 1), [(1, 1)], 12)[1] is None


@pytest.mark.parametrize('phase,cell', [(2, (1, 1)), (2, (0, 1)), (3, (1, 1))])
def test_ghost_keeps_attacking_with_progress_or_in_other_rooms(phase, cell):
    p = BattlePlan()
    for t in range(16):
        value = 185 - t * 4 if cell == (1, 1) and phase == 2 else 152
        frame = ghost_combat(68 if t >= 3 else None, green=value)
        assert p.step(frame, phase, cell, [cell], t)[1] is None


def active_ghost(x, y, **options):
    f = ghost_combat(x, y, **options)
    f.bgr[:96] = limbo_portrait().bgr[:96]
    return f


@pytest.mark.parametrize('x,sign', [(1391, -1), (54, 1)])
def test_ghost_recovers_once_from_bottom_corner_even_when_teammates_hit(x, sign):
    room = GhostRoom()

    def step(t):
        return room.recenter(active_ghost(x, 790, green=190 - t * 4), t)

    assert step(0) is None
    assert room.recenter(active_ghost(None, 790), 1) is None
    assert step(2) is None
    dx, dy, duration = step(4)
    assert np.sign(dx - 328) == sign and dy < 745 and 550 <= duration <= 950
    assert all(step(t) is None for t in range(5, 15))


@pytest.mark.parametrize('problem', ['short', 'gap', 'other', 'center', 'offline', 'fallen',
                                     'flash', 'dim', 'flat', 'no_hp', 'no_hud', 'map'])
def test_ghost_corner_needs_recent_matching_bright_arcs(problem):
    room = GhostRoom()
    for t in (0, 2):
        assert room.recenter(active_ghost(1391, 790), t) is None
    f = active_ghost(1391, 790)
    if problem == 'other':
        f = active_ghost(58, 790)
    if problem == 'center':
        f = active_ghost(760, 790)
    if problem == 'flash':
        f.impact_flash = True
    if problem in ('offline', 'fallen'):
        f.bgr[:96] = limbo_portrait(offline=problem == 'offline', empty=problem == 'fallen').bgr[:96]
    if problem == 'dim':
        f = active_ghost(1391, 790, color=(181, 114, 33))
    if problem == 'flat':
        f.bgr[746:, 1362:] = (250, 218, 61)
    if problem == 'no_hp':
        f = active_ghost(1391, 790, label=False)
    if problem == 'no_hud':
        f.bgr[:96] = 0
    if problem == 'map':
        room.reset_recovery()
    assert room.recenter(f, {'short': 2.1, 'gap': 7}.get(problem, 4)) is None


@pytest.mark.parametrize('case', ['clear', 'bright-wall', 'spill', 'dim', 'other-feet', 'outside',
                                  'no-hp', 'flash', 'short', 'expired', 'reset', 'corner', 'no-hud'])
def test_ghost_left_wall_requires_three_consistent_lower_arcs(case):
    room = GhostRoom()
    for t in (0, 1.1):
        assert room.recenter(active_ghost(68, 715, green=175 - int(t * 10)), t) is None
    if case == 'reset':
        room.reset_recovery()
    f = active_ghost(68, {'corner': 790, 'outside': 635}.get(case, 717), label=case != 'no-hp',
                     color=(181, 114, 33) if case == 'dim' else (250, 218, 61))
    if case == 'bright-wall':
        f.bgr[592:684, :20] = 190
    if case == 'spill':
        f.bgr[755:770, :125] = (250, 218, 61)
    if case == 'other-feet':
        f.feet = (800, 682)
    if case == 'flash':
        f.impact_flash = True
    if case == 'no-hud':
        f.bgr[:96] = 0
    move = room.recenter(f, {'short': 2.1, 'expired': 6}.get(case, 3.25))
    if case == 'clear':
        assert move and move[0] > 550 and 800 <= move[1] <= 826 and 600 <= move[2] <= 950
        assert all(room.recenter(active_ghost(68, 715, green=180 - t), t) is None for t in range(4, 13))
    else:
        assert move is None


def test_ghost_forgets_corner_after_returning_to_open_ground():
    room = GhostRoom()
    for t, x, y in [(0, 1391, 790), (1, 1391, 790), (2, 610, 608), (3, 1391, 790)]:
        assert room.recenter(active_ghost(x, y), t) is None


def test_revealed_ghost_uses_current_red_and_blue_rings():
    f = active_ghost(1064, 640)
    cv2.ellipse(f.bgr, (545, 652), (84, 29), 0, 0, 360, (20, 25, 185), -1)
    cv2.ellipse(f.bgr, (545, 652), (45, 16), 0, 0, 360, (86, 183, 251), -1)
    room = GhostRoom()
    x, y, duration = room.recenter(f, 1)
    assert x < 328 and 800 <= y <= 880 and duration < 800
    assert room.recenter(f, 2) is None


def test_ghost_room_is_empty_only_with_other_targets_and_no_health_bar():
    room = GhostRoom()
    cell, other = (1, 2), (3, 2)
    empty = scene()
    for at in (0, 2, 5, 7):
        assert not room.finished(empty, cell, [other], at)
    assert room.finished(empty, cell, [other], 9)
    # 轮墓头像随受击画面上下偏移，技能按钮仍然亮时也需要检查。
    assert not room.finished(scene('limbo_ghost_health'), cell, [other], 10)
    live = scene()
    stamp(live, 'limbo_ghost_health', (802, 697))
    assert not room.finished(live, cell, [other], 11)
    assert not room.finished(empty, cell, [other], 12)
    assert not room.finished(empty, cell, [other], 14)
    assert not room.finished(empty, (2, 1), [other], 16)


@pytest.mark.parametrize('targets', [[], [(2, 0)], [(2, 0), (3, 2)]])
def test_do_not_abandon_unrevealed_or_partly_obscured_ghost(targets):
    room = GhostRoom()
    cell = (2, 0)
    for at in (0, 2, 4, 6):
        assert not room.finished(scene(), cell, targets, at)


def test_explore_when_hidden_and_follow_new_ghost_icons():
    assert direction(2, (0, 1), []) == 'right'
    assert direction(2, (1, 1), [], visited={(1, 1)}) == 'right'
    assert direction(2, (3, 1), [], visited={(1, 1), (2, 1), (3, 1)}) == 'up'
    targets = [(1, 1), (2, 1), (2, 2)]
    assert direction(2, (2, 1), targets) == 'left'
    assert direction(2, (2, 1), targets, cleared={(1, 1)}) == 'down'


def test_clear_zetsu_then_approach_boss_through_camp():
    assert direction(3, CAMP, [(2, 1), (3, 2)]) == 'left'
    assert direction(3, CAMP, [(2, 1)], head_to_boss=True) == 'right'
    assert direction(3, (3, 0), []) == 'down'
    assert direction(3, (3, 2), []) == 'up'
    for phase, tile in [(3, BOSS_ROOM), (2, BOSS_ROOM), (1, (0, 1)), (3, (0, 1)), (3, None)]:
        assert direction(phase, tile, []) is None


@pytest.mark.parametrize('way,location,size', [
    ('left', (75, 402), (101, 100)), ('right', (1220, 428), (87, 141)),
    ('up', (697, 405), (144, 93)), ('down', (637, 681), (127, 94)),
])
@pytest.mark.parametrize('scale', [1, .8])
def test_door_detection_uses_direction_and_zoom(way, location, size, scale):
    frame = scene()
    ref = cv2.resize(markers()['limbo_gate_' + way] * 8, size)
    arrow = cv2.resize(ref, None, fx=scale, fy=scale)
    x, y = location
    h, w = arrow.shape
    frame.bgr[y:y + h, x:x + w, 2] = arrow
    score, ax, ay = portal(frame, way)
    assert score > .98
    assert (ax, ay) == (x + w // 2, y + h // 2)


@pytest.mark.parametrize('x,side', [(365, 1), (1118, -1)])
def test_new_side_room_search_moves_away_from_door_before_going_up(x, side):
    frame = scene()
    cv2.ellipse(frame.bgr, (x, 468), (98, 32), 0, 0, 360, (230, 180, 30), 8)
    frame.attack_button = False
    feet = player_ring(frame)
    assert abs(feet[0] - x) < 3 and abs(feet[1] - 468) < 3
    end_x, end_y, ms = travel(frame, 'up', 0)
    assert (end_x - 328) * side > 220
    assert end_y < 826 and 1000 <= ms <= 1700
    assert travel(frame, 'fight', 1) is None


def test_side_arrow_does_not_send_player_back_and_real_upper_door_still_works(monkeypatch):
    from naruto_team_raid.limbo import navigation

    frame = scene()
    frame.attack_button = False
    monkeypatch.setattr(navigation, 'player_ring', lambda _: (338, 470))
    monkeypatch.setattr(navigation, 'portal', lambda *_: (.76, 181, 457))
    assert travel(frame, 'up', 0)[0] > 328
    monkeypatch.setattr(navigation, 'portal', lambda *_: (.98, 302, 435))
    assert travel(frame, 'up', 0) == (328, 531, 560)
    monkeypatch.setattr(navigation, 'player_ring', lambda _: (1131, 484))
    assert travel(frame, 'up', 0)[0] < 328


@pytest.mark.parametrize('feet,gate,side_score', [
    ((1057, 439), (.78, 1157, 427), .70),
    ((1047, 434), (.84, 1168, 427), .72),
    ((1018, 425), (.77, 1168, 426), .72),
    ((1020, 445), (.98, 1244, 432), .72),
    ((420, 445), (.98, 196, 432), .72),
])
def test_empty_room_up_retry_aligns_with_upper_arrow_near_the_wall(monkeypatch, feet, gate, side_score):
    from naruto_team_raid.limbo import navigation

    frame = left_battle_exit()
    frame.attack_button = False
    ring(frame, *center((1, 1)))
    monkeypatch.setattr(navigation, 'player_ring', lambda _: feet)
    monkeypatch.setattr(navigation, 'portal', lambda _, way: gate if way == 'up' else (side_score, 0, 0))
    x, y, ms = travel(frame, 'up', 2)
    assert (x - 328) * (gate[1] - feet[0]) > 0 and y < 826 and 195 <= ms <= 520


@pytest.mark.parametrize('case', ['first', 'phase', 'room', 'attack', 'missing', 'below', 'weak',
                                  'horizontal', 'aligned', 'far', 'other_arrow', 'clipped'])
def test_upper_arrow_retry_keeps_side_door_safeguards(monkeypatch, case):
    from naruto_team_raid.limbo import navigation

    frame = left_battle_exit(3 if case == 'phase' else 2)
    frame.attack_button = case == 'attack'
    ring(frame, *center((1, 2) if case == 'room' else (1, 1)))
    feet = {'missing': None, 'below': (1020, 486), 'aligned': (1190, 435),
            'far': (964, 445)}.get(case, (1020, 445))
    gate = {'weak': (.87, 1244, 432), 'horizontal': (.98, 1244, 473),
            'clipped': (.98, 1307, 432)}.get(case, (.98, 1244, 432))
    side = .96 if case == 'other_arrow' else .72
    attempt = 0 if case == 'first' else 2
    monkeypatch.setattr(navigation, 'player_ring', lambda _: feet)
    monkeypatch.setattr(navigation, 'portal', lambda _, way: gate if way == 'up' else (side, 0, 0))
    expected = navigation._vertical('up', attempt, feet, gate, frame.attack_button)
    assert travel(frame, 'up', attempt) == expected


def test_walk_invisible_horizontal_door_and_avoid_skills_at_right_edge(monkeypatch):
    from naruto_team_raid.limbo import navigation

    frame = scene()
    frame.attack_button = True
    assert travel(frame, 'right', 0) == (628, 821, 3130)
    assert travel(frame, 'left', 0) == (28, 821, 3130)
    for y, expected in [(690, 595), (465, 989), (555, 823)]:
        monkeypatch.setattr(navigation, 'player_ring', lambda _, row=y: (1391, row))
        assert travel(frame, 'right', 1)[1] == expected


def test_bottom_door_ignores_statistics_icon_and_moves_away_from_right_edge(monkeypatch):
    from naruto_team_raid.limbo import navigation

    f = scene()
    f.attack_button = False
    icon = cv2.resize(markers()['limbo_gate_down'] * 8, (127, 94))
    f.bgr[681:775, 1278:1405, 2] = icon
    assert portal(f, 'down')[0] < .73
    monkeypatch.setattr(navigation, 'player_ring', lambda _: (966, 740))
    assert travel(f, 'down', 2)[0] < 328
    f.bgr[681:775, 392:519, 2] = icon
    assert portal(f, 'down')[1] == 455


def test_left_exit_under_chat_moves_up_only_during_a_confirmed_second_phase_retry(monkeypatch):
    from naruto_team_raid.limbo import navigation
    from naruto_team_raid.limbo.vision import LimboFrame

    f = LimboFrame(np.zeros((810, 1440, 3), np.uint8))
    stamp(f, 'map', (970, 120))
    stamp(f, 'revive')
    stamp(f, 'limbo_two')
    f.attack_button = False
    monkeypatch.setattr(navigation, 'player_ring', lambda _: (118, 562))
    monkeypatch.setattr(navigation, 'portal', lambda *_: (.50, 354, 417))
    lift = (30, 548, 573)
    assert travel(f, 'left', 2) == lift
    for attempt in (0, 4):
        assert travel(f, 'left', attempt) != lift
    f.attack_button = True
    assert travel(f, 'left', 2) != lift
    f.attack_button = False
    monkeypatch.setattr(navigation, 'player_ring', lambda _: (112, 469))
    assert travel(f, 'left', 2) != lift
    monkeypatch.setattr(navigation, 'player_ring', lambda _: (118, 562))
    monkeypatch.setattr(navigation, 'portal', lambda *_: (.96, 105, 528))
    assert travel(f, 'left', 2) != lift
    monkeypatch.setattr(navigation, 'portal', lambda *_: (.50, 354, 417))
    stamp(f, 'limbo_three')
    assert travel(f, 'left', 2) != lift


def left_battle_exit(phase=2):
    from naruto_team_raid.limbo.vision import LimboFrame

    frame = LimboFrame(np.zeros((810, 1440, 3), np.uint8))
    stamp(frame, 'map', (970, 120))
    stamp(frame, 'revive')
    stamp(frame, 'limbo_two' if phase == 2 else 'limbo_three')
    frame.attack_button = True
    return frame


@pytest.mark.parametrize('feet,gate', [
    ((449, 773), (.85, 540, 753)), ((458, 784), (.89, 531, 756)),
    ((450, 785), (.87, 533, 755)), ((434, 771), (.87, 534, 755)),
    ((451, 787), (.80, 538, 758)), ((997, 777), (.86, 895, 754)),
])
def test_empty_room_bottom_exit_steers_towards_arrow_on_second_phase_retry(monkeypatch, feet, gate):
    from naruto_team_raid.limbo import navigation

    f = left_battle_exit()
    f.attack_button = False
    monkeypatch.setattr(navigation, 'player_ring', lambda _: feet)
    monkeypatch.setattr(navigation, 'portal', lambda *_: gate)
    x, y, duration = travel(f, 'down', 2)
    assert (x - 328) * (gate[1] - feet[0]) > 0
    assert 826 < y < 1069 and 195 <= duration <= 345


@pytest.mark.parametrize('case', ['first', 'other_phase', 'no_ring', 'aligned', 'not_at_wall',
                                  'attack', 'weak', 'high', 'side', 'far'])
def test_bottom_exit_short_correction_requires_confirmed_offset(monkeypatch, case):
    from naruto_team_raid.limbo import navigation

    f = left_battle_exit(3 if case == 'other_phase' else 2)
    f.attack_button = case == 'attack'
    feet = {'no_ring': None, 'aligned': (481, 775), 'not_at_wall': (449, 715),
            'side': (109, 777), 'far': (363, 775)}.get(case, (449, 773))
    gate = {'weak': (.75, 540, 753), 'high': (.89, 540, 695),
            'side': (.89, 200, 753)}.get(case, (.89, 540, 753))
    monkeypatch.setattr(navigation, 'player_ring', lambda _: feet)
    monkeypatch.setattr(navigation, 'portal', lambda *_: gate)
    attempt = 0 if case == 'first' else 2
    assert travel(f, 'down', attempt) == navigation._vertical('down', attempt, feet, gate, f.attack_button)


@pytest.mark.parametrize('attempt,feet,duration', [
    (1, (101, 792), 1100), (2, (65, 788), 1100), (3, (59, 784), 1100),
    (4, (92, 690), 750), (5, (86, 682), 710), (6, (78, 681), 705),
    (7, (76, 634), 470), (8, (66, 722), 910), (9, (97, 612), 360),
    (12, (179, 600), 300),
])
def test_limbo_left_wall_retry_after_fight_steers_up_by_height(monkeypatch, attempt, feet, duration):
    from naruto_team_raid.limbo import navigation

    frame = left_battle_exit()
    monkeypatch.setattr(navigation, 'player_ring', lambda _: feet)
    monkeypatch.setattr(navigation, 'portal', lambda *_: (.54, 284, 497))
    assert travel(frame, 'left', attempt) == (30, 548, duration)


@pytest.mark.parametrize('case', ['other_phase', 'no_ring', 'aligned', 'not_at_wall', 'first',
                                  'clear_arrow', 'opposite', 'no_attack'])
def test_limbo_left_wall_after_fight_preserves_other_paths(monkeypatch, case):
    from naruto_team_raid.limbo import navigation

    f = left_battle_exit(3 if case == 'other_phase' else 2)
    if case == 'no_attack':
        f.attack_button = False
    feet = {'no_ring': None, 'aligned': (109, 554), 'not_at_wall': (185, 740)}.get(case, (101, 792))
    gate = (.95, 70, 523) if case == 'clear_arrow' else (.53, 284, 497)
    monkeypatch.setattr(navigation, 'player_ring', lambda _: feet)
    monkeypatch.setattr(navigation, 'portal', lambda *_: gate)
    way = 'right' if case == 'opposite' else 'left'
    attempt = 0 if case == 'first' else 7
    assert travel(f, way, attempt) == navigation._horizontal(way, attempt, feet, gate, f.attack_button)


@pytest.mark.parametrize('case', ['arc', 'two', 'filled', 'reverse', 'dim', 'no_attack', 'other_phase',
                                  'other_feet', 'first', 'complete_gate', 'above'])
def test_small_left_gate_arc_needs_a_single_clipped_bright_ring(case, monkeypatch):
    from naruto_team_raid.limbo import navigation

    f = left_battle_exit(3 if case == 'other_phase' else 2)
    f.attack_button = case != 'no_attack'
    glow = (94, 135, 121 if case == 'dim' else 240)
    for y in ((615, 707) if case == 'two' else (578 if case == 'above' else 615,)):
        cv2.ellipse(f.hsv, (98, y), (31, 22), 0, 0, 360, glow, -1)
        if case != 'filled':
            cv2.ellipse(f.hsv, (113 if case == 'reverse' else 83, y), (26, 15), 0, 0, 360, (0, 0, 0), -1)
    if case == 'other_feet':
        cv2.ellipse(f.hsv, (730, 675), (100, 31), 0, 0, 360, glow, 9)
    gate = (.94, 70, 525) if case == 'complete_gate' else (.48, 282, 485)
    monkeypatch.setattr(navigation, 'portal', lambda *_: gate)
    attempt = 0 if case == 'first' else 9
    command = travel(f, 'left', attempt)
    if case == 'arc':
        assert player_ring(f) is None
        assert command == (30, 548, 375)
    else:
        assert command == navigation._horizontal('left', attempt, player_ring(f), gate, f.attack_button)


def test_cleared_ghost_rechecks_covered_left_gate_instead_of_repeating_down():
    plan = BattlePlan()
    f = left_battle_exit()
    cell, last = (3, 0), (1, 2)
    assert plan.step(f, 2, cell, [last], 0) == ('waiting', None)
    for now in (1, 2, 3, 4):
        assert plan.step(f, 2, cell, [last], now) == ('fight', None)
    assert plan.step(f, 2, cell, [last], 5)[0] == 'left'
    assert plan.step(f, 2, cell, [last], 9)[0] == 'left'
    for now, height in [(13, 776), (16, 663)]:
        f = left_battle_exit()
        cv2.ellipse(f.hsv, (85, height), (72, 25), 0, 0, 360, (96, 182, 233), 8)
        x, y = player_ring(f)
        assert x < 180 and abs(y - height) < 5
        assert plan.step(f, 2, cell, [last], now) == ('left', (30, 548, min(1100, (y - 540) * 5)))
    assert plan.step(f, 2, (2, 0), [last], 19) == ('waiting', None)
    assert plan.attempt == 0


@pytest.mark.parametrize('attempt, tile, feet, gate, expected', [
    (2, (2, 1), (1262, 573), (.73, 1247, 463), (626, 548, 573)),
    (4, (2, 1), (1290, 549), (.71, 1057, 464), (626, 670, 640)),
    (5, (1, 1), (1312, 558), (.77, 1056, 466), (626, 670, 640)),
    (5, (1, 1), (1265, 566), (.75, 1247, 462), (440, 596, 284)),
])
def test_limbo_middle_row_leaves_the_covered_right_door_upwards(monkeypatch, attempt, tile, feet, gate, expected):
    from naruto_team_raid.limbo import navigation
    from naruto_team_raid.limbo.vision import LimboFrame

    frame = LimboFrame(np.zeros((810, 1440, 3), np.uint8))
    ring(frame, *center(tile))
    stamp(frame, 'map', (970, 120))
    stamp(frame, 'revive')
    stamp(frame, 'limbo_two')
    frame.attack_button = False
    monkeypatch.setattr(navigation, 'portal', lambda *_: gate)
    monkeypatch.setattr(navigation, 'player_ring', lambda _: feet)
    assert travel(frame, 'right', attempt) == expected


@pytest.mark.parametrize('tile, feet, gate', [
    ((1, 1), (1126, 487), (.98, 1248, 462)),
    ((2, 1), (1022, 476), (.99, 1248, 462)),
    ((1, 1), (1166, 465), (.94, 1250, 462)),
    ((2, 1), (1089, 470), (.98, 1250, 461)),
    ((2, 0), (1061, 604), (.98, 1249, 462)),
])
def test_approach_high_gate_at_its_actual_height(monkeypatch, tile, feet, gate):
    from naruto_team_raid.limbo import navigation
    from naruto_team_raid.limbo.vision import LimboFrame

    frame = LimboFrame(np.zeros((810, 1440, 3), np.uint8))
    ring(frame, *center(tile))
    stamp(frame, 'map', (970, 120))
    stamp(frame, 'revive')
    stamp(frame, 'limbo_two')
    monkeypatch.setattr(navigation, 'portal', lambda *_: gate)
    monkeypatch.setattr(navigation, 'player_ring', lambda _: feet)
    x, y, duration = travel(frame, 'right', 2)
    assert x > 520 and y <= 826 and 1100 <= duration <= 1750
    assert y < navigation._horizontal('right', 2, feet, gate, False)[1]
    if feet[1] >= 600:
        assert y < 750


@pytest.mark.parametrize('case', ['fight', 'far', 'wrong-tile', 'no-tile', 'dim', 'low', 'late', 'wrong-stage'])
def test_high_door_needs_clear_gate_and_current_position(monkeypatch, case):
    from naruto_team_raid.limbo import navigation
    from naruto_team_raid.limbo.vision import LimboFrame

    frame = LimboFrame(np.zeros((810, 1440, 3), np.uint8))
    if case != 'no-tile':
        ring(frame, *center((3, 1) if case == 'wrong-tile' else (2, 1)))
    stamp(frame, 'map', (970, 120))
    stamp(frame, 'revive')
    stamp(frame, 'limbo_three' if case == 'wrong-stage' else 'limbo_two')
    frame.attack_button = case == 'fight'
    feet = (768 if case == 'far' else 1089, 470)
    gate = (.75 if case == 'dim' else .98, 1249, 532 if case == 'low' else 461)
    monkeypatch.setattr(navigation, 'portal', lambda *_: gate)
    monkeypatch.setattr(navigation, 'player_ring', lambda _: feet)
    attempt = 5 if case == 'late' else 2
    assert travel(frame, 'right', attempt) == navigation._horizontal('right', attempt, feet, gate, frame.attack_button)


@pytest.mark.parametrize('case', ['top', 'bottom', 'spawn', 'obscured', 'phase', 'active', 'far', 'high',
                                  'low', 'clear', 'weak', 'other-height', 'other-side', 'later', 'left'])
def test_limbo_right_door_correction_requires_an_empty_middle_room(monkeypatch, case):
    from naruto_team_raid.limbo import navigation
    from naruto_team_raid.limbo.vision import LimboFrame

    f = LimboFrame(np.zeros((810, 1440, 3), np.uint8))
    if case != 'obscured':
        tile = {'top': (1, 0), 'bottom': (2, 2), 'spawn': (0, 1)}.get(case, (2, 1))
        ring(f, *center(tile))
    stamp(f, 'map', (970, 120))
    stamp(f, 'revive')
    stamp(f, 'limbo_three' if case == 'phase' else 'limbo_two')
    f.attack_button = case == 'active'
    feet = {'far': (780, 550), 'high': (1260, 490), 'low': (1260, 660)}.get(case, (1260, 550))
    gate = {'clear': (.91, 1250, 456), 'weak': (.49, 1240, 465), 'other-side': (.72, 860, 463),
            'other-height': (.72, 1050, 536)}.get(case, (.72, 1240, 463))
    monkeypatch.setattr(navigation, 'portal', lambda *_: gate)
    monkeypatch.setattr(navigation, 'player_ring', lambda _: feet)
    way, attempt = ('left' if case == 'left' else 'right'), (7 if case == 'later' else 2)
    assert travel(f, way, attempt) == navigation._horizontal(way, attempt, feet, gate, f.attack_button)


def test_second_phase_corrects_covered_spawn_exit_without_changing_other_rooms(monkeypatch):
    from naruto_team_raid.limbo import navigation

    f = scene('members')
    f.attack_button = False
    monkeypatch.setattr(navigation, 'portal', lambda *_: (.66, 1070, 513))
    monkeypatch.setattr(navigation, 'player_ring', lambda _: (1326, 601))
    x, y, ms = travel(f, 'right', 2, spawn=True)
    assert x > 328 and y < 700 and ms <= 605
    assert travel(f, 'right', 2)[1] > 826
    assert travel(f, 'right', 7, spawn=True) == travel(f, 'right', 7)
    monkeypatch.setattr(navigation, 'player_ring', lambda _: (1318, 559))
    assert travel(f, 'right', 2, spawn=True) == (626, 818, 1050)
    # 连续平推仍在出生房时只插入一次短斜推。
    assert travel(f, 'right', 3, spawn=True) == (626, 670, 640)
    assert travel(f, 'right', 4, spawn=True) == (626, 818, 1050)
    assert travel(f, 'right', 3) != (626, 670, 640)
    monkeypatch.setattr(navigation, 'portal', lambda *_: (.94, 1310, 425))
    assert travel(f, 'right', 3, spawn=True) == travel(f, 'right', 3)


def test_limbo_plan_rechecks_room_then_leaves_an_empty_ghost_room():
    p = BattlePlan()
    empty = scene()
    empty.attack_button = True
    cell, next_target = (1, 2), (3, 2)
    assert p.step(empty, 2, cell, [next_target], 0) == ('waiting', None)
    for now in (1, 3):
        assert p.step(empty, 2, cell, [next_target], now) == ('fight', None)
    assert p.step(empty, 2, cell, [next_target], 5)[0] == 'right'
    assert cell in p.cleared
    assert p.step(empty, 2, (2, 2), [next_target], 6) == ('waiting', None)
    assert p.step(empty, 2, next_target, [next_target], 8) == ('waiting', None)
    assert p.step(empty, 2, next_target, [], 10) == ('fight', None)
    assert p.step(empty, 1, (0, 0), [], 12) == ('waiting', None)


def test_limbo_plan_holds_in_camp_until_reentry_even_if_blocking_message_fades():
    p = BattlePlan()
    f = scene('limbo_blocked')
    assert p.step(f, 3, CAMP, [], 0) == ('waiting', None)
    assert p.step(f, 3, CAMP, [], 1) == ('camp', None)
    assert p.step(scene(), 3, CAMP, [], 4) == ('camp', None)
    assert p.step(scene(), 3, None, [], 5) == ('waiting', None)
    attack = scene()
    attack.attack_button = True
    assert p.step(attack, 3, BOSS_ROOM, [], 10) == ('waiting', None)
    assert p.step(attack, 3, BOSS_ROOM, [], 11) == ('fight', None)
    assert not p.hold


def limbo_portrait(*, offline=False, empty=False):
    f = scene()
    f.attack_button = True
    f.bgr[25:78, 52:86] = (20, 21, 30)
    f.bgr[42:59, 59:74] = (34, 39, 48)
    f.bgr[41:48, 112:228] = (17, 21, 40) if empty else (25, 83, 245)
    f.bgr[36:49, 16:48] = (10, 169, 231)
    f.bgr[57:71, 110:170] = (186, 121, 37)
    if offline:
        for x in (51, 70):
            f.bgr[42:60, x:x+15] = (58, 55, 235)
            f.bgr[48:55, x+3:x+12] = 0
    return f


@pytest.mark.parametrize('offline,empty', [(False, True), (True, False)])
def test_limbo_waits_only_on_the_fallen_or_offline_frame_and_forgets_old_direction(offline, empty):
    plan = BattlePlan()
    alive = limbo_portrait()
    assert plan.step(alive, 3, BOSS_ROOM, [], 1) == ('waiting', None)
    assert plan.step(alive, 3, BOSS_ROOM, [], 2) == ('fight', None)
    plan.boss.edge = 'right'
    plan.boss.chase.side = 'left'
    held = limbo_portrait(offline=offline, empty=empty)
    assert plan.step(held, 3, BOSS_ROOM, [], 3) == ('waiting', None)
    assert plan.boss.edge is None and plan.boss.chase.side is None and not plan.hold
    assert plan.step(alive, 3, BOSS_ROOM, [], 4) == ('fight', None)


@pytest.mark.parametrize('case', ['low', 'one', 'misaligned', 'block', 'bright', 'flash', 'no-dots', 'no-number'])
def test_limbo_does_not_assume_a_dark_portrait_or_a_red_effect_means_offline(case):
    f = limbo_portrait(offline=case != 'low', empty=case == 'low')
    if case == 'low':
        f.bgr[42:47, 113:116] = (26, 86, 246)
    if case == 'one':
        f.bgr[40:63, 69:88] = 0
    if case == 'misaligned':
        f.bgr[36:64, 69:88] = np.roll(f.bgr[36:64, 69:88], -5, axis=0)
    if case == 'block':
        f.bgr[41:60, 52:86] = (42, 50, 232)
    if case == 'bright':
        f.bgr[30:36, 58:80] = 185
    if case == 'flash':
        f.bgr[27:78, :240] //= 4
    if case == 'no-dots':
        f.bgr[56:72, 108:174] = 0
    if case == 'no-number':
        f.bgr[30:70, 12:50] = 0
    p = BattlePlan()
    p.step(f, 3, BOSS_ROOM, [], 2)
    assert p.step(f, 3, BOSS_ROOM, [], 3) == ('fight', None)


def faint_first_portrait():
    f = limbo_portrait(empty=True)
    # 一半暗红、一半偏灰。数格外侧更亮的边框不在血量区内。
    f.bgr[41:48, 112:170] = (23, 24, 33)
    f.bgr[41:48, 170:228] = (24, 25, 29)
    return f


def test_first_room_stops_only_the_empty_frame_and_resets_madara_direction():
    plan = BattlePlan()
    pos = (0, 0)
    live = limbo_portrait()
    assert plan.step(live, 1, pos, [], 0) == ('waiting', None)
    assert plan.step(live, 1, pos, [], 1) == ('fight', None)
    plan.boss.chase.side = 'left'
    plan.boss.edge = 'right'
    assert plan.step(faint_first_portrait(), 1, pos, [], 2) == ('waiting', None)
    assert plan.boss.chase.side is None and plan.boss.edge is None and not plan.hold
    assert plan.step(live, 1, pos, [], 3) == ('fight', None)
    assert plan.step(live, 1, (0, 1), [], 4) == ('waiting', None)


@pytest.mark.parametrize('case', [
    'last-pixel', 'shifted', 'low', 'bright', 'black', 'flat', 'no-dots', 'no-number', 'grey', 'last-room',
])
def test_faint_empty_bar_requires_dark_first_room_portrait_and_lit_hud(case):
    f = faint_first_portrait()
    if case == 'last-pixel':
        f.bgr[44, 112] = (27, 83, 200)
    elif case == 'shifted':
        f.bgr[41:48, 109] = (23, 32, 70)
    elif case == 'low':
        f.bgr[41:48, 113:118] = (25, 83, 245)
    elif case == 'bright':
        f.bgr[40:47, 62:76] = 190
    elif case == 'black':
        f.bgr[28:66, 55:82] = 0
        f.bgr[39:41, 59:80] = 33
    elif case == 'flat':
        f.bgr[28:66, 55:82] = 35
    elif case == 'no-dots':
        f.bgr[56:72, 108:174] = 0
    elif case == 'no-number':
        f.bgr[32:69, 13:50] = 0
    elif case == 'grey':
        f.bgr[41:48, 112:228] = (28, 26, 30)
    phase, pos = (3, BOSS_ROOM) if case == 'last-room' else (1, (0, 0))
    plan = BattlePlan()
    plan.step(f, phase, pos, [], 0)
    assert plan.step(f, phase, pos, [], 1) == ('fight', None)


def test_limbo_plan_rejoins_madara_when_camp_name_is_visible():
    member = RaidMember(np.random.default_rng(3).integers(0, 255, (29, 143), dtype=np.uint8))
    camp = scene()
    camp.bgr[310:342, 1260:1417] = member.map_name[:, :, None]
    p = BattlePlan(member)
    assert p.step(camp, 3, CAMP, [], 0) == ('waiting', None)
    assert p.step(camp, 3, CAMP, [], 1) == ('waiting', None)
    assert p.step(camp, 3, CAMP, [], 3) == ('return', (485, 612, 479))


@pytest.mark.parametrize('x,sign', [(36, 1), (1391, -1)])
def test_madara_recovers_from_a_persistent_edge_only(monkeypatch, x, sign):
    from naruto_team_raid.limbo import battle

    f = scene()
    monkeypatch.setattr(battle, 'player_ring', lambda _: (x, 527))
    boss = MadaraBattle()
    for now in (0, 1, 5, 6):
        assert boss.move(f, now) is None
    assert (boss.move(f, 7)[0] - 328) * sign > 0
    assert boss.move(f, 8) is None
    assert boss.move(f, 10) is None
    assert boss.move(f, 11) is None
    monkeypatch.setattr(battle, 'player_ring', lambda _: (481, 529))
    assert boss.move(f, 13) is None


@pytest.mark.parametrize('x', [42, 1391])
@pytest.mark.parametrize('case', ['near', 'far', 'fire', 'single', 'small', 'unoutlined'])
def test_madara_does_not_walk_away_from_nearby_critical_hits(monkeypatch, x, case):
    from naruto_team_raid.limbo import battle

    monkeypatch.setattr(battle, 'player_ring', lambda _: (x, 524))
    boss = MadaraBattle()
    assert boss.move(scene(), 0) is None
    assert boss.move(scene(), 1) is None
    f = scene()
    left = 15 if (x < 115) != (case == 'far') else 1205
    if case == 'fire':
        f.bgr[172:350, left:left+200] = (25, 205, 254)
    else:
        if case == 'unoutlined':
            f.bgr[156:440, left-5:left+221] = 150
        cv2.putText(f.bgr, '8' if case == 'single' else '83296', (left, 282),
                    cv2.FONT_HERSHEY_SIMPLEX, .55 if case == 'small' else 2, (25, 205, 254), 5, cv2.LINE_AA)
    move = boss.move(f, 2.1)
    if case == 'near':
        assert move is None
        assert boss.move(scene(), 3) is None
        assert boss.move(scene(), 4) is None
        assert boss.move(scene(), 5.2) is not None
    else:
        assert move and (move[0] > 328) == (x < 115)


def test_first_madara_returns_from_lower_corner_only_after_repeated_frames(monkeypatch):
    from naruto_team_raid.limbo import battle

    frame = scene()
    frame.attack_button = True
    plan = BattlePlan()
    monkeypatch.setattr(battle, 'player_ring', lambda _: (1391, 755))

    def act(now):
        return plan.step(frame, 1, (0, 0), [], now)

    assert act(0) == ('waiting', None)
    assert act(1) == act(2) == ('fight', None)
    label, (x, y, duration) = act(3)
    assert label == 'adjust' and x < 328 and y < 826 and duration <= 1200
    assert act(4) == ('fight', None)
    monkeypatch.setattr(battle, 'player_ring', lambda _: (740, 660))
    assert act(9) == act(10) == act(11) == ('fight', None)


@pytest.mark.parametrize('player, target, side', [
    ((446, 749), (882, 574), 1), ((1015, 749), (98, 573), -1), ((400, 750), (410, 529), 0),
    ((428, 750), (674, 467), 1), ((410, 750), (1140, 481), 1),
])
def test_madara_moves_up_from_health_bar_towards_visible_boss(player, target, side):
    frame = scene()
    frame.attack_button = True
    cv2.ellipse(frame.bgr, player, (78, 26), 0, 0, 360, (246, 223, 85), 8)
    cv2.ellipse(frame.bgr, target, (84, 29), 0, 0, 360, (20, 25, 185), -1)
    cv2.ellipse(frame.bgr, target, (45, 16), 0, 0, 360, (86, 183, 251), -1)
    boss = MadaraBattle()
    move = boss.move(frame, 1, avoid_lower_exit=True)
    assert move and move[1] < 826 and np.sign(move[0] - 328) == side
    assert boss.move(frame, 2, avoid_lower_exit=True) is None


@pytest.mark.parametrize('y, target', [(525, (325, 565)), (528, (407, 564))])
def test_last_madara_crosses_to_left_while_player_ring_is_cut_off(y, target):
    f = scene()
    f.attack_button = True
    cv2.ellipse(f.bgr, (1450, y), (78, 26), 0, 0, 360, (246, 223, 85), 8)
    cv2.ellipse(f.bgr, target, (84, 29), 0, 0, 360, (20, 25, 185), -1)
    cv2.ellipse(f.bgr, target, (45, 16), 0, 0, 360, (86, 183, 251), -1)
    plan = BattlePlan()
    assert plan.step(f, 3, BOSS_ROOM, [], 0) == ('waiting', None)
    way, (dx, dy, duration) = plan.step(f, 3, BOSS_ROOM, [], 1)
    assert way == 'adjust' and dx < 100 and 826 < dy < 875 and duration <= 1050
    assert plan.step(f, 3, BOSS_ROOM, [], 2) == ('fight', None)


def _madara_mark(image, x, y, case):
    if case != 'no_red':
        cv2.ellipse(image, (x, y), (20, 15), 0, 0, 360, (20, 28, 180), -1)
    cv2.circle(image, (x - 9, y), 5, (45, 184, 249), -1)
    if case != 'single':
        cv2.circle(image, (x + 9, y + (7 if case == 'tilted' else 0)), 5, (45, 184, 249), -1)


@pytest.mark.parametrize('case', ['left', 'right', 'high', 'single', 'no_red', 'two', 'tilted',
                                  'flash', 'teammate', 'arrow', 'near', 'other_room'])
def test_first_madara_rechecks_head_mark_when_skills_hide_the_red_ring(case):
    left = case == 'left'
    frame = scene()
    frame.attack_button = True
    player = (1020 if left else 410, 750)
    color = (165, 77, 43) if case == 'teammate' else (246, 223, 85)
    cv2.ellipse(frame.bgr, player, (78, 26), 0, 0, 360, color, 8)
    x = 127 if left else 591 if case == 'near' else 1080
    _madara_mark(frame.bgr, x, 156 if case == 'high' else 355, case)
    if case == 'two':
        _madara_mark(frame.bgr, 175, 263, case)
    if case == 'flash':
        frame.impact_flash = True
    if case == 'arrow':
        frame = arrow_frame('left', frame=frame)
        frame.attack_button = True
    move = MadaraBattle().move(frame, 5, avoid_lower_exit=case != 'other_room')
    if case in ('left', 'right', 'high'):
        assert move and (move[0] < 328) == left and move[1] < 826
    else:
        assert move is None


def arrow_frame(side, color=(18, 111, 247), *, obscure=False, frame=None):
    frame = frame or scene()
    points = np.array([(1230, 376), (1288, 412), (1230, 449), (1243, 412)])
    if side == 'left':
        points[:, 0] = 1331 - points[:, 0]
    cv2.fillPoly(frame.bgr, [points], color)
    if obscure:
        x = 42 if side == 'left' else 1230
        frame.bgr[400:427, x:x+62] = 0
    return frame


@pytest.mark.parametrize('side,x', [('left', 52), ('right', 603)])
@pytest.mark.parametrize('case', ['crossing', 'outward', 'far', 'higher', 'middle', 'only-bottom',
                                  'only-top', 'teammate', 'flash', 'pillar', 'unknown', 'lower', 'final'])
def test_first_madara_steers_above_lower_exit_only_on_confirmed_inward_chase(side, x, case):
    phase, pos = (3, BOSS_ROOM) if case == 'final' else (1, (0, int(case == 'lower')))
    frame = arrow_frame(side)
    frame.attack_button = True
    fx = {'outward': 1010, 'far': 109, 'middle': 710}.get(case, 420)
    if side == 'left':
        fx = 1440 - fx
    fy = 655 if case == 'higher' else 751
    frame.feet = None if case == 'unknown' else (fx, fy)
    frame.impact_flash = case == 'flash'
    color = (176, 114, 39) if case == 'teammate' else (249, 238, 66)
    if case != 'only-bottom':
        cv2.ellipse(frame.bgr, (fx, fy), (69, 23), 0, 230, 310, color, 5)
    if case != 'only-top':
        cv2.ellipse(frame.bgr, (fx, fy), (69, 26), 0, 40, 140, color, 5)
    if case == 'pillar':
        frame.bgr[fy-33:fy+34, fx-10:fx+10] = color
    plan = BattlePlan()
    assert plan.step(frame, phase, pos, [], 0) == ('waiting', None)
    assert plan.step(frame, phase, pos, [], 1) == ('fight', None)
    assert plan.step(frame, phase, pos, [], 2.1) == ('adjust', (x, 738 if case == 'crossing' else 849, 920))
    assert plan.step(frame, phase, pos, [], 3.2) == ('fight', None)
    assert plan.step(frame, phase, pos, [], 4.3) == ('fight', None)


@pytest.mark.parametrize('side,x', [('left', 52), ('right', 603)])
def test_madara_confirms_dark_arrow_only_after_a_clear_one(side, x):
    from naruto_team_raid.pursuit import enemy_side
    boss = MadaraBattle()
    clear = arrow_frame(side)
    dim = arrow_frame(side, (7, 49, 94))
    assert enemy_side(clear) == side and enemy_side(dim) is None
    assert boss.move(clear, 13) is None
    assert boss.move(arrow_frame(side, (8, 60, 115), obscure=True), 14) is None
    assert boss.move(clear, 15) is None
    assert boss.move(dim, 17.1) == (x, 849, 920)
    assert boss.move(clear, 18) is None
    assert boss.move(dim, 19) is None
    assert boss.move(dim, 21.5) is None


@pytest.mark.parametrize('case', ['stale', 'partial', 'opposite', 'both-dark', 'both-bright', 'mixed',
                                  'too-dark', 'not-orange', 'flash', 'no-first', 'dark-first', 'negative-time'])
def test_madara_ignores_ambiguous_or_expired_dark_arrows(case):
    b = MadaraBattle()
    dim = (7, 49, 94)
    first = arrow_frame('left', dim) if case == 'dark-first' else arrow_frame('left')
    if case != 'no-first':
        assert b.move(first, 12) is None
    color = {'too-dark': (3, 22, 55), 'not-orange': (15, 117, 14),
             'both-bright': (18, 111, 247)}.get(case, dim)
    f = arrow_frame('right' if case == 'opposite' else 'left', color, obscure=case == 'partial')
    if case in ('both-dark', 'both-bright', 'mixed'):
        arrow_frame('right', dim if case == 'both-dark' else (18, 111, 247), frame=f)
    if case == 'flash':
        f.impact_flash = True
    assert b.move(f, {'stale': 15.2, 'negative-time': 11}.get(case, 13.1)) is None
    assert b.move(arrow_frame('left', dim), 14) is None


def madara_arrow(side=None, green=164):
    f = arrow_frame(side) if side else scene()
    f.bgr[749:757, 269:810] = (21, green, 241)
    return f


@pytest.mark.parametrize('side,x', [('left', 52), ('right', 603)])
@pytest.mark.parametrize('gaps', [1, 2])
def test_madara_rechecks_blinking_arrow_only_on_the_next_clear_sighting(side, x, gaps):
    b = MadaraBattle()
    assert b.move(madara_arrow(side), 12) is None
    for i in range(gaps):
        assert b.move(madara_arrow(), 13.1 + 1.08 * i) is None
    assert b.move(madara_arrow(side), 13.1 + 1.08 * gaps) == (x, 849, 920)
    assert b.move(madara_arrow(side), 17) is None


@pytest.mark.parametrize('case', ['damage', 'blank', 'flash', 'opposite', 'dim', 'expired', 'double'])
def test_madara_blink_needs_same_side_and_continuous_unchanged_health(case):
    b = MadaraBattle()
    first = madara_arrow('left')
    middle = madara_arrow(green=131 if case == 'damage' else 164)
    if case == 'flash':
        middle.impact_flash = True
    if case == 'blank':
        middle.bgr[749:757] = 0
    if case == 'double':
        arrow_frame('right', frame=middle)
        arrow_frame('left', frame=middle)
    last = madara_arrow('right' if case == 'opposite' else 'left')
    if case == 'dim':
        last.bgr[355:466] = last.bgr[355:466] * .38
    assert b.move(first, 12) is None
    assert b.move(middle, 13.1) is None
    assert b.move(last, 16 if case == 'expired' else 14.2) is None


def test_dark_arrow_confirmation_does_not_apply_to_other_raids():
    from naruto_team_raid.pursuit import Pursuit
    b = Pursuit()
    assert b.follow(arrow_frame('left'), 15) is None
    assert b.follow(arrow_frame('left', (7, 49, 94)), 17.1) is None
    assert b.follow(arrow_frame('left'), 18.2) is None
    assert b.follow(arrow_frame('left'), 19.4) == (52, 849, 920)


def test_madara_follows_arrow_before_falling_back_to_the_center(monkeypatch):
    from naruto_team_raid.limbo import battle
    from naruto_team_raid import pursuit

    f = scene()
    monkeypatch.setattr(battle, 'player_ring', lambda _: (36, 536))
    boss = MadaraBattle()
    assert boss.move(f, 0) is None
    assert boss.move(f, 1) is None
    monkeypatch.setattr(pursuit, 'enemy_side', lambda _: 'left')
    assert boss.move(f, 2) is None
    assert boss.move(f, 3)[0] < 328
