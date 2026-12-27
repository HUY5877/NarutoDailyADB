"""雷霆的雷针、落雷、放电和目标追踪。"""
import cv2
import numpy as np
import pytest

from naruto_daily.secret_realm.hud import battle_cue
from naruto_daily.secret_realm.strategy import Strategy
from naruto_daily.secret_realm.vision import Scene, _ring, observe
from secret_frames import PATCHES, blank


@pytest.mark.parametrize('cue, realm', [('wall', '毒风'), ('seal', '毒风'), ('statues', '落岩'), ('pillars', '落岩')])
def test_cue_is_specific_to_its_realm(cue, realm):
    top = blank()
    top[105:149, 250:695] = cv2.cvtColor(PATCHES[cue], cv2.COLOR_BGR2GRAY)
    assert battle_cue(top, realm + '秘境') == cue
    assert battle_cue(top, '雷霆秘境') is None


@pytest.mark.parametrize('dx, dy', [(5, -14), (-1, 5), (-10, -10)])
def test_last_bar_does_not_read_the_dark_border_as_empty_during_camera_shake(dx, dy):
    screen = np.zeros((540, 960, 3), np.uint8)
    x, y = 120 + dx, 462 + dy
    screen[y:y+73, x:x+98] = cv2.cvtColor(PATCHES['bar1'], cv2.COLOR_GRAY2BGR)
    screen[y+35:y+46, x+247:x+430] = (0, 187, 255)
    scene = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '雷霆秘境')
    assert (scene.bars, scene.bar_percent) == (1, 50)


@pytest.mark.parametrize('glow, mask, visible', [
    (True, None, True), (False, None, False), (True, 'arc', False), (True, 'core', False),
])
def test_thunder_bottom_target_needs_two_red_arcs_gold_and_electricity(glow, mask, visible):
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (548, 404), (46, 15), 0, 0, 360, (93, 207, 245), 6)
    hsv[494:506, 185:537] = (10, 233, 212)
    if glow:
        hsv[360:445, 436:465] = (117, 164, 233)
    hsv[469:481, 409:438] = (3, 201, 217)
    if mask != 'arc':
        hsv[466:476, 465:495] = (3, 201, 217)
    if mask != 'core':
        hsv[472:475, 445:459] = (21, 123, 228)
    frame = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    seen = observe(frame, blank(), '雷霆秘境')
    assert seen.player == pytest.approx((548, 404), abs=6)
    assert seen.enemy == ((452, 480) if visible else None)


@pytest.mark.parametrize('line', [True, False])
def test_thunder_finds_the_player_elsewhere_when_a_bolt_masks_the_ring(line):
    from naruto_daily.secret_realm.vision import _lightning_player

    hsv = np.zeros((540, 960, 3), np.uint8)
    if line:
        hsv[480:492, :] = (107, 193, 230)
        hsv[481:487, 84:135] = (95, 180, 232)
        candidate = (104, 476)
    else:
        cv2.ellipse(hsv, (106, 337), (42, 14), 0, 0, 360, (110, 170, 236), 8)
        candidate = (106, 337)
    assert _lightning_player(hsv, candidate) is None
    cv2.ellipse(hsv, (663, 400), (47, 15), 0, 0, 180, (93, 222, 245), 7)
    assert _lightning_player(hsv, candidate) == pytest.approx((663, 400), abs=4)


def test_thunder_bright_line_needs_feet_or_a_shocked_player_above_it():
    from naruto_daily.secret_realm.vision import _lightning_position

    hsv = np.zeros((540, 960, 3), np.uint8)
    point = (903, 266)
    hsv[263:272, 412:] = (95, 178, 205)
    assert _lightning_position(hsv, point) == (None, 266)
    # 被电中时整个人会发蓝，电线仍会从脚下经过。
    hsv[180:229, 888:916] = (104, 170, 239)
    assert _lightning_position(hsv, point) == (point, None)
    hsv[180:229] = 0
    cv2.ellipse(hsv, point, (47, 16), 0, 0, 180, (95, 222, 245), 7)
    assert _lightning_position(hsv, point) == (point, None)


@pytest.mark.parametrize('x', [222, 730])
@pytest.mark.parametrize('case', ['line', 'other_feet', 'pale_top', 'short', 'thin', 'shocked', 'no_line_here'])
def test_thunder_does_not_walk_toward_a_small_glow_on_a_long_bolt(x, case):
    from naruto_daily.secret_realm.vision import _lightning_position

    hsv = np.zeros((540, 960, 3), np.uint8)
    point = (x, 424)
    if case in ('short', 'thin'):
        hsv[432:443, x-60:x+65] = (106, 217, 210)
    else:
        hsv[432:443, 100:860] = (106, 217, 210)
    if case == 'thin':
        hsv[432, 100:860] = (106, 217, 210)
    if case == 'no_line_here':
        hsv[:, x-56:x+58] = 0
    hsv[436:442, x-8:x+10] = (94, 183, 218)
    if case == 'pale_top':
        hsv[411:415, x-10:x+10] = (93, 75, 201)
    if case == 'shocked':
        hsv[325:351, x-12:x+12] = (106, 193, 244)
    if case == 'other_feet':
        cv2.ellipse(hsv, (552, 379), (48, 15), 0, 0, 180, (93, 220, 231), 6)
    feet, row = _lightning_position(hsv, point)
    if case in ('line', 'other_feet'):
        assert 432 <= row <= 442
        if case == 'line':
            assert feet is None
        else:
            assert feet == pytest.approx((552, 379), abs=5)
    else:
        assert (feet, row) == (point, None)


def test_thunder_rejects_a_second_piece_of_the_same_line_but_uses_a_separate_ring():
    from naruto_daily.secret_realm.vision import _lightning_position

    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[398:410, 190:288] = (95, 205, 231)
    assert _lightning_position(hsv, (239, 400)) == (None, 400)
    hsv[381:393, 607:703] = (95, 205, 231)
    assert _lightning_position(hsv, (239, 400)) == (None, 400)
    cv2.ellipse(hsv, (575, 321), (47, 16), 0, 0, 180, (93, 222, 245), 7)
    feet, lane = _lightning_position(hsv, (239, 400))
    assert feet == pytest.approx((575, 321), abs=4)
    assert lane == 400


@pytest.mark.parametrize('lane, player, dy', [(415, None, -1), (286, None, 1), (415, (230, 280), 1)])
def test_thunder_uses_the_bolt_row_for_evading_only_when_feet_are_hidden(lane, player, dy):
    plan = Strategy('雷霆秘境')
    plan.explore = int(dy > 0)
    action = plan.decide(Scene(cue='lightning', player=player, bolt_y=lane), 7)
    assert action.move == (0, dy, 485)
    assert plan.last_position == player


@pytest.mark.parametrize('target, expected', [((314, 410), -1), ((850, 455), -1), ((314, 289), 1)])
def test_lightning_keeps_the_lower_row_only_if_we_have_not_changed_rows(target, expected):
    plan = Strategy('雷霆秘境')
    plan.decide(Scene(player=(870, 452), enemy=target, cue='countdown', bars=6), 76.6)
    assert plan.decide(Scene(cue='lightning'), 77.4).move == (0, expected, 485)


@pytest.mark.parametrize('delay, escape, player, lane', [
    (1.5, False, None, None), (.8, True, None, None), (.8, False, (506, 286), None), (.8, False, None, 265),
])
def test_lightning_ignores_the_lower_row_after_delay_substitution_or_new_sighting(delay, escape, player, lane):
    plan = Strategy('雷霆秘境')
    plan.decide(Scene(player=(870, 452), enemy=(314, 410), cue='countdown', bars=6), 76.6)
    if escape:
        plan.last_escape = 77
    action = plan.decide(Scene(cue='lightning', player=player, bolt_y=lane), 76.6+delay)
    assert action.move == (0, 1, 485)


def test_lightning_does_not_use_a_recent_low_bolt_in_the_open_field():
    plan = Strategy('雷霆秘境')
    plan.decide(Scene(player=(244, 470), enemy=(247, 470), cue='countdown', bars=6), 46)
    assert plan.decide(Scene(cue='lightning'), 46.2).move == (0, 1, 485)


def test_lightning_keeps_a_pale_player_ring_but_rejects_an_arc_extending_beyond_it():
    from naruto_daily.secret_realm.vision import _lightning_player

    hsv = np.zeros((540, 960, 3), np.uint8)
    point = (268, 448)
    cv2.ellipse(hsv, point, (44, 15), 0, 0, 180, (96, 120, 211), 7)
    assert _lightning_player(hsv, point) == point
    cv2.line(hsv, (306, 452), (383, 478), (104, 130, 223), 6)
    assert _lightning_player(hsv, point) is None


def test_lightning_effect_is_not_the_player_and_does_not_mask_the_real_ring():
    hsv = np.zeros((270, 480, 3), np.uint8)
    cv2.ellipse(hsv, (320, 170), (22, 8), 0, 0, 360, (113, 175, 246), 4)
    assert _ring(hsv, True) is not None
    assert _ring(hsv, True, lightning=True) is None
    cv2.ellipse(hsv, (135, 219), (22, 8), 0, 0, 360, (93, 192, 202), 3)
    x, y = _ring(hsv, True, lightning=True)
    assert abs(x-270) < 6 and abs(y-438) < 6


def _search_after_flash():
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    plan.progress_at = plan.last_enemy = 1
    plan.last_move = 7.5
    return plan


@pytest.mark.parametrize('x, y, cue', [
    (262, 452, dict(bolt_y=463)),
    (725, 476, dict(bolt_y=452)),
    (78, 300, dict(danger=447)),
    (852, 310, dict(danger=448)),
])
def test_thunder_checks_a_single_edge_flash_before_a_long_walk(x, y, cue):
    plan = _search_after_flash()
    plan.decide(Scene(bolt_y=cue.get('bolt_y')), 10)
    spot = Scene(player=(x, y), danger=cue.get('danger'))
    assert not plan.decide(spot, 10.9).move
    assert not plan.decide(Scene(), 11.05).move
    direction = 1 if x < 480 else -1
    assert plan.decide(spot, 11.2).move == (direction, 0, 1580)


@pytest.mark.parametrize('age, y, expected', [
    (1.1, 476, None),
    (1.1, 477, (1, 0, 1580)),
    (1.3, 452, (1, 0, 1580)),
    (1.1, 391, (1, 0, 1580)),
])
def test_thunder_bolt_only_delays_a_nearby_edge_sighting(age, y, expected):
    plan = _search_after_flash()
    plan.decide(Scene(bolt_y=452), 10)
    assert plan.decide(Scene(player=(174, y)), 10+age).move == expected


@pytest.mark.parametrize('point, age', [((129, 337), .12), ((250, 300), .15), ((84, 300), .5)])
def test_thunder_does_not_confirm_a_different_or_stale_edge_flash(point, age):
    plan = _search_after_flash()
    plan.decide(Scene(player=(78, 300), danger=447), 10.7)
    assert not plan.decide(Scene(player=point, danger=448), 10.7+age).move


def test_thunder_does_not_reuse_the_flash_when_it_disappears():
    plan = _search_after_flash()
    plan.decide(Scene(player=(78, 300), danger=447), 11)
    assert not plan.decide(Scene(), 12.7).move
    assert plan.decide(Scene(), 13.1).move == (-1, 0, 760)


def test_thunder_recovers_the_real_side_after_a_false_left_arc():
    plan = _search_after_flash()
    plan.decide(Scene(player=(78, 300), danger=447), 10.75)
    assert plan.decide(Scene(player=(875, 461)), 11).move == (-1, 0, 1580)


def test_thunder_does_not_ignore_a_warning_on_the_suspect_ring():
    plan = _search_after_flash()
    plan.decide(Scene(bolt_y=460), 10)
    assert plan.decide(Scene(player=(262, 452), danger=450), 10.9).move == (0, -1, 565)


def test_thunder_can_still_escape_on_a_suspect_ring():
    plan = _search_after_flash()
    plan.last_hp = 62
    plan.decide(Scene(bolt_y=460), 10)
    assert plan.decide(Scene(player=(262, 452), hp=54, substitute=True), 10.9).keys == ('替身',)


@pytest.mark.parametrize('x, previous, move', [
    (262, 1, (-1, 0, 760)), (816, -1, (1, 0, 760)),
    (262, -1, None), (816, 1, None),
])
def test_thunder_reverses_a_recent_failed_step_only_under_attack(x, previous, move):
    plan = _search_after_flash()
    plan.last_move_horizontal = True
    plan.facing = previous
    plan.health.extend([55, 55, 55])
    plan.last_hp = 55
    assert plan.decide(Scene(hp=49, substitute=True), 9.65).keys == ('替身',)
    plan.decide(Scene(bolt_y=463, hp=49), 10)
    assert plan.decide(Scene(player=(x, 452)), 10.9).move == move


@pytest.mark.parametrize('change', ['still', 'old', 'vertical', 'safe', 'warning'])
def test_thunder_does_not_turn_from_an_old_move_or_warning(change):
    plan = _search_after_flash()
    plan.last_move_horizontal = change != 'vertical'
    plan.facing = 1
    plan.last_dodge = 9.65
    plan.under_attack_until = 10 if change == 'safe' else 12
    plan.decide(Scene(bolt_y=463), 10)
    if change == 'old':
        plan.last_move = 5
    spot = (262, 452) if change != 'still' else None
    danger = 344 if change == 'warning' else None
    assert not plan.decide(Scene(player=spot, danger=danger), 10.9).move


@pytest.mark.parametrize('x, direction', [(130, 1), (854, -1)])
def test_thunder_search_uses_recent_feet_instead_of_randomly_retreating(x, direction):
    plan = Strategy('雷霆秘境')
    plan.decide(Scene(player=(x, 494), enemy=(540, 420)), 3)
    plan.decide(Scene(cue='lightning'), 7)
    plan.decide(Scene(player=(x, 494)), 9.6)
    move = plan.decide(Scene(), 11).move
    assert move and move[0] == direction and move[2] >= 1400
    assert not plan.decide(Scene(), 12).move


@pytest.mark.parametrize('player,enemy,expected', [
    ((922, 449), (354, 524), (-1, 1, 1050)),
    ((120, 490), (805, 380), (1, -1, 1200)),
    ((922, 478), (550, 402), (-1, -1, 846)),
])
def test_thunder_diagonal_pursuit_accounts_for_horizontal_gap_after_stall(player, enemy, expected):
    plan = Strategy('雷霆秘境')
    plan.progress_at = 20.
    assert plan.decide(Scene(player=player, enemy=enemy), 31).move == expected


@pytest.mark.parametrize('progress,cue,x', [
    (0., None, 354), (25., None, 354), (20., 'countdown', 354), (20., None, 640),
])
def test_thunder_preserves_short_alignment_before_stall_during_countdown_or_nearby(progress, cue, x):
    plan = Strategy('雷霆秘境')
    plan.progress_at = progress
    assert plan.decide(Scene(player=(922, 449), enemy=(x, 524), cue=cue), 31).move == (-1, 1, 510)


@pytest.mark.parametrize('age,y,hp,move,live,now,dy', [
    (1.28, 444, 100, False, None, 4.7, -1),
    (1.42, 442, 100, False, None, 4.8, -1),
    (1.59, 420, 100, False, None, 5.8, -1),
    (1.61, 444, 100, False, None, 4.7, 1),
    (1.28, 419, 100, False, None, 4.7, 1),
    (1.28, 444, 98, False, None, 4.7, 1),
    (1.28, 444, None, False, None, 4.7, 1),
    (1.28, 444, 100, True, None, 4.7, 1),
    (1.28, 444, 100, False, (250, 310), 4.7, 1),
    (1.28, 444, 100, False, None, 6, 1),
])
def test_first_needle_uses_recent_lower_lane_only_until_moving_or_taking_damage(age, y, hp, move, live, now, dy):
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    plan.decide(Scene(player=(308, y), enemy=(388, y), hp=100), now-age)
    if move:
        plan.last_move = now-.5
    cue = Scene(cue='needle', player=live, hp=hp)
    assert plan.decide(cue, now).move == (0, dy, 485)
    assert plan.last_dodge == now
    assert plan.position_at == (now if live else now-age)
    assert '雷针' not in plan.decide(cue, now+.3).reason


@pytest.mark.parametrize('case,dy', [
    ('horizontal', -1), ('vertical', 1), ('later_move', 1), ('escaped', 1),
    ('hurt', 1), ('no_hp', 1), ('bolt', 1), ('feet', 1), ('late', 1),
])
def test_first_needle_after_chasing_from_the_lower_row(case, dy):
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    chase = Scene(player=(222, 444), enemy=(654, 416), hp=100)
    assert plan.decide(chase, 4.375).move == (1, 0, 915)
    if case == 'vertical':
        plan.last_move_horizontal = False
    elif case == 'later_move':
        plan.last_move = 4.875
    elif case == 'escaped':
        plan.last_escape = 5.
    s = Scene(cue='needle', hp={'hurt': 99, 'no_hp': None}.get(case, 100),
              bolt_y=310 if case == 'bolt' else None,
              player=(350, 310) if case == 'feet' else None)
    now = 5.99 if case == 'late' else 5.625
    assert plan.decide(s, now).move == (0, dy, 485)
    assert plan.position_at == (now if case == 'feet' else 4.375)
    assert plan.last_dodge == now


@pytest.mark.parametrize('case,dy', [
    ('vertical', -1), ('below', 1), ('countdown', -1), ('waiting', 0), ('edge', 0),
    ('hidden_feet', 0), ('old_lane', 0), ('near_edge', 0), ('weak', 0),
    ('escape', 0), ('being_hit', 0), ('combo', 0),
])
def test_thunder_checks_a_new_warning_after_crossing_rows(case, dy):
    plan = Strategy('雷霆秘境')
    for t in (30, 31, 32):
        plan.decide(Scene(hp=87), t)
    plan.last_move = 36.21 if case == 'waiting' else 35.56
    plan.last_move_horizontal = False
    plan.last_position, plan.position_at = (392, 370), 36.49
    plan.last_lightning_lane = 36.53, 400
    plan.lightning_feet = 36.67, (392, 370)
    plan.progress_at = 36 if case == 'combo' else 29
    if case == 'escape':
        plan.last_escape = 36.1
    if case == 'being_hit':
        plan.under_attack_until = 37
    pos = {'hidden_feet': None, 'near_edge': (392, 360),
           'below': (400, 419), 'edge': (400, 427)}.get(case, (392, 370))
    cue = case if case in ('countdown', 'weak') else None
    scene = Scene(player=pos, enemy=(562, 402), hp=87, cue=cue,
                  danger=None if case == 'old_lane' else 400)
    cmd = plan.decide(scene, 36.81)
    if dy:
        assert cmd.move == (0, dy, 565) and cmd.reason == '离开雷霆放电红带'
        assert plan.decide(scene, 37.69).reason != cmd.reason
        assert plan.last_dodge < 36.81
    else:
        assert cmd.reason != '离开雷霆放电红带'


def test_thunder_correcting_after_a_vertical_step_does_not_block_substitute():
    plan = Strategy('雷霆秘境')
    for t in (30, 31, 32):
        plan.decide(Scene(hp=30), t)
    plan.progress_at = 33
    plan.last_move = 33.2
    plan.last_move_horizontal = False
    cmd = plan.decide(Scene(hp=30, player=(392, 370), danger=400), 34)
    assert cmd.move == (0, -1, 565)
    plan.decide(Scene(hp=24), 35.3)
    assert plan.decide(Scene(hp=24, substitute=True), 35.5).keys == ('替身',)


@pytest.mark.parametrize('change,step', [
    ('still_in_lane', -1), ('countdown', -1), ('old', 0), ('away', 0), ('escape', 0),
    ('one_flash', 0), ('far', 0), ('old_feet', 0), ('walk', 0), ('hidden', 0), ('weak', 0), ('high_hp_combo', 0),
])
def test_late_lightning_warning_needs_new_feet_and_no_move_since_the_band(change, step):
    plan = Strategy('雷霆秘境')
    for t in (24, 24.5, 25):
        plan.decide(Scene(hp=94), t)
    plan.last_move = 23
    plan.progress_at = 25 if change == 'high_hp_combo' else 21
    assert not plan.decide(Scene(danger=416, hp=94), 25.73).move
    if change != 'one_flash':
        x = 615 if change == 'far' else 364
        plan.decide(Scene(hp=94, player=(x, 408)), 25.86)
    if change == 'escape':
        plan.last_escape = 25.82
    if change == 'walk':
        plan.last_move, plan.last_move_horizontal = 25.82, True
    player = None if change == 'hidden' else (290, 365 if change == 'away' else 410)
    cue = change if change in ('weak', 'countdown') else None
    now = {'old': 26.5, 'old_feet': 26.28}.get(change, 25.98)
    cmd = plan.decide(Scene(player=player, enemy=(0, 419), cue=cue, hp=94), now)
    assert (cmd.move[1] if cmd.move else 0) == step


@pytest.mark.parametrize('age,row,cue,hold', [
    (.27, 416, None, True), (.27, 416, 'weak', False), (.27, 305, None, False),
    (.8, 416, None, False), (.8, 416, 'lightning', True), (.8, 416, 'needle', True),
])
def test_thunder_does_not_start_a_long_chase_during_a_second_discharge(age, row, cue, hold):
    plan = Strategy('雷霆秘境')
    plan.last_lightning_lane = 29-age, row
    plan.last_dodge = plan.last_move = 27.1
    cmd = plan.decide(Scene(player=(374, 410), enemy=(0, 419), cue=cue, hp=86), 29)
    assert (cmd.move is None) == hold


def test_thunder_sees_the_horizontal_discharge_before_the_bolt():
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[386:434, 10:830] = (7, 166, 151)
    scene = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '雷霆秘境')
    assert scene.danger == pytest.approx(410, abs=3)
    hsv[:, 245:] = 0
    assert observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '雷霆秘境').danger is None


@pytest.mark.parametrize('realm,visible', [('雷霆秘境', True), ('烈炎秘境', False), ('毒风秘境', False)])
def test_faint_discharge_is_specific_to_thunder(realm, visible):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[400:448, 10:730] = (10, 130, 140)
    # 角色和摇杆遮住部分预警。
    hsv[:, 85:185] = hsv[:, 330:480] = 0
    scene = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), realm)
    if visible:
        assert scene.danger == pytest.approx(424, abs=2)
    else:
        assert scene.danger is None


@pytest.mark.parametrize('top,height,width', [(220, 48, 460), (336, 38, 610), (330, 58, 700), (382, 48, 290)])
def test_faint_discharge_ignores_the_top_slope_and_local_red_effects(top, height, width):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[top:top+height, :width] = (10, 130, 140)
    assert observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '雷霆秘境').danger is None


def _under_health_bar(top=470, height=48, width=700):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[top:top+height, :width] = (8, 134, 150)
    hsv[490:512, 138:594] = 0
    hsv[496:508, 173:565] = (3, 230, 220)
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)


@pytest.mark.parametrize('top', [468, 470, 478, 486])
def test_thunder_sees_both_edges_of_a_discharge_across_the_boss_bar(top):
    scene = observe(_under_health_bar(top), blank(), '雷霆秘境')
    assert scene.danger == pytest.approx(top+24, abs=2)


@pytest.mark.parametrize('top,height,width', [
    (470, 0, 700), (468, 34, 700), (470, 66, 700), (494, 38, 700), (470, 48, 290),
])
def test_boss_bar_and_partial_red_effects_are_not_a_low_discharge(top, height, width):
    screen = _under_health_bar(top, height, width)
    assert observe(screen, blank(), '雷霆秘境').danger is None


@pytest.mark.parametrize('realm', ['烈炎秘境', '毒风秘境'])
def test_thunder_lower_lane_does_not_change_other_realms(realm):
    assert observe(_under_health_bar(), blank(), realm).danger is None


@pytest.mark.parametrize('feet,step', [(488, -1), (524, -1), (420, 0)])
def test_thunder_dodges_from_the_bottom_row_even_when_the_boss_is_losing_hp(feet, step):
    plan = Strategy('雷霆秘境')
    for t in (124.8, 125, 125.5):
        plan.decide(Scene(hp=17, player=(114, feet)), t)
    plan.progress_at = 125.5
    cmd = plan.decide(Scene(hp=17, danger=494), 125.61)
    assert (cmd.move[1] if cmd.move else 0) == step


@pytest.mark.parametrize('extra', ['满屏', '两条', '红色背景'])
def test_thunder_rejects_red_skill_effects(extra):
    hsv = np.zeros((540, 960, 3), np.uint8)
    color = (6, 188, 156)
    hsv[390:430, 200:700] = color
    if extra == '满屏':
        hsv[220:430] = color
    elif extra == '两条':
        hsv[242:270, 70:590] = color
    else:
        hsv[220:400, 260:466] = color
    assert observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '雷霆秘境').danger is None


@pytest.mark.parametrize('age,move,hp,progress,cue,step', [
    (.3, False, 40, 1, None, -1), (.3, False, 90, 4, None, -1),
    (.3, False, 90, 1, None, 0), (.8, False, 40, 4, None, 0),
    (.2, True, 40, 3, None, 0), (.2, False, 40, 3, 'weak', 0),
])
def test_thunder_dodges_a_lane_only_from_fresh_feet(age, move, hp, progress, cue, step):
    plan = Strategy('雷霆秘境')
    for t in (30, 31, 32):
        plan.decide(Scene(hp=hp, player=(350, 413), enemy=(395, 412)), t)
    plan.progress_at = 32+age-progress
    if move:
        plan.last_move = 32.05
    cmd = plan.decide(Scene(danger=412, hp=hp, cue=cue), 32+age)
    assert (cmd.move[1] if cmd.move else 0) == step


@pytest.mark.parametrize('hp,age,row,vertical,escaped,step', [
    (33, 1.22, 396, False, False, True),
    (50, .78, 396, False, False, True),
    (51, 1.22, 396, False, False, False),
    (33, 1.42, 396, False, False, False),
    (33, 1.22, 320, False, False, False),
    (33, 1.22, 396, True, False, False),
    (33, 1.22, 396, False, True, False),
])
def test_thunder_reuses_the_row_of_a_recent_horizontal_chase_at_half_health(
        hp, age, row, vertical, escaped, step):
    plan = Strategy('雷霆秘境')
    plan.health.extend((hp, hp))
    chase = Scene(hp=hp, player=(634, 398), enemy=(260, 318 if vertical else 398))
    assert bool(plan.decide(chase, 87.1).move[1]) == vertical
    if escaped:
        plan.last_escape = 87.3
    warning = Scene(hp=hp, danger=row)
    command = plan.decide(warning, 87.1+age)
    assert (command.move == (0, -1, 565)) == step
    if step:
        assert not plan.decide(warning, 87.1+age+.4).move


@pytest.mark.parametrize('age,row,progress,step', [
    (.56, 394, 4, True), (.68, 394, 4, False), (.53, 318, 4, False), (.53, 394, 1, False),
])
def test_healthy_thunder_player_can_dodge_after_seeing_feet_again(age, row, progress, step):
    plan = Strategy('雷霆秘境')
    chase = Scene(hp=94, player=(634, 398), enemy=(260, 398))
    assert plan.decide(chase, 34.86).move[1] == 0
    plan.decide(Scene(hp=94, player=(386, row)), 36.19-age)
    plan.progress_at = 36.19-progress
    command = plan.decide(Scene(hp=94, danger=419), 36.19)
    assert (command.move == (0, -1, 565)) == step


def test_thunder_uses_new_feet_and_prioritizes_substitution_after_a_chase():
    plan = Strategy('雷霆秘境')
    plan.health.extend((24, 24))
    plan.progress_at = 94.
    chase = Scene(hp=24, player=(114, 368), enemy=(302, 394))
    assert plan.decide(chase, 102).move == (1, 0, 294)
    assert not plan.decide(Scene(hp=24, player=(152, 290), danger=395), 102.65).move
    hit = Scene(hp=18, danger=395, substitute=True)
    assert plan.decide(hit, 102.8).keys == ('替身',)


@pytest.mark.parametrize('feet,row,dy', [(412, 412, -1), (311, 312, 1), (391, 364, 1), (304, 330, -1)])
def test_thunder_lane_step_does_not_delay_substitute(feet, row, dy):
    plan = Strategy('雷霆秘境')
    for t in (30, 31, 32):
        plan.decide(Scene(hp=30), t)
    plan.progress_at = 33.
    cmd = plan.decide(Scene(hp=30, player=(301, feet), danger=row), 34.)
    assert cmd.move == (0, dy, 565)
    plan.decide(Scene(hp=24), 35.3)
    assert plan.decide(Scene(hp=24, substitute=True), 35.5).keys == ('替身',)


@pytest.mark.parametrize('player,enemy,row', [
    ((730, 322), (584, 412), 409), ((800, 296), (630, 374), 372), ((358, 445), (810, 340), 341),
])
def test_thunder_does_not_chase_back_into_a_fading_discharge(player, enemy, row):
    plan = Strategy('雷霆秘境')
    plan.progress_at = 76.
    warning = Scene(player=player, enemy=enemy, danger=row)
    assert plan.decide(warning, 87.3).keys == ('一技能', '二技能', '普攻')
    clear = Scene(player=player, enemy=enemy)
    assert plan.decide(clear, 89.3).move is None
    assert plan.decide(clear, 89.6).move


@pytest.mark.parametrize('hp,age,feet,boss,cue,hold', [
    (47, 2.62, 310, 426, 'countdown', True), (50, 4.4, 368, 426, None, True),
    (51, 2.62, 310, 426, 'countdown', False), (47, 4.6, 310, 426, None, False),
    (47, 2.62, 310, 426, 'weak', False), (47, 2.62, 310, 363, None, False),
    (47, 2.62, 310, 240, None, False),
])
def test_thunder_at_half_health_stays_outside_the_next_pulse_only_on_the_same_row(
        hp, age, feet, boss, cue, hold):
    plan = Strategy('雷霆秘境')
    for t in (71.2, 71.8, 72.22):
        plan.decide(Scene(hp=hp, danger=423), t)
    plan.progress_at = 66.
    scene = Scene(hp=hp, player=(418, feet), enemy=(322, boss), cue=cue)
    command = plan.decide(scene, 72.22+age)
    if hold:
        assert command.keys == ('一技能', '二技能', '普攻')
    else:
        assert command.move


def test_thunder_can_keep_chasing_in_a_different_lane_or_when_boss_is_weak():
    plan = Strategy('雷霆秘境')
    scene = Scene(player=(730, 322), enemy=(548, 412), danger=409, cue='weak')
    assert plan.decide(scene, 87).move
    assert plan.decide(Scene(player=(730, 322), enemy=(548, 250)), 88.6).move


@pytest.mark.parametrize('x,y,side', [
    (900, 514, 1), (78, 530, -1), (200, 510, -1), (760, 510, 1),
    (900, 509, 0), (201, 530, 0), (759, 530, 0),
])
def test_thunder_closes_on_a_confirmed_lower_corner_when_feet_are_hidden(x, y, side):
    plan = Strategy('雷霆秘境')
    plan.progress_at = 82
    scene = Scene(enemy=(x, y))
    assert plan.decide(scene, 94.4).move is None
    assert plan.decide(scene, 94.62).move == ((side, 1, 1050) if side else None)
    assert plan.decide(scene, 95.92).move is None


@pytest.mark.parametrize('state', [
    {'progress_at': 0}, {'progress_at': 89}, {'last_move': 91}, {'last_escape': 91},
    {'position_at': 94.6}, {'under_attack_until': 95.5}, {'last_lightning_lane': (93, 477)},
])
def test_thunder_does_not_rush_a_corner_after_a_hit_move_or_warning(state):
    plan = Strategy('雷霆秘境')
    plan.progress_at = 82
    scene = Scene(enemy=(900, 514))
    plan.decide(scene, 94.8)
    for key, value in state.items():
        setattr(plan, key, value)
    assert plan.decide(scene, 95).move != (1, 1, 1050)


@pytest.mark.parametrize('now,change', [
    (95.4, {}), (95, {'enemy': (809, 520)}), (95, {'enemy': (78, 530)}),
    (95, {'danger': 495}), (95, {'cue': 'countdown'}), (95, {'arrow': -1}),
])
def test_thunder_requires_two_recent_matches_and_a_clear_path(now, change):
    plan = Strategy('雷霆秘境')
    plan.progress_at = 82
    plan.decide(Scene(enemy=(900, 514)), 94.8)
    scene = Scene(**({'enemy': (900, 514)} | change))
    assert plan.decide(scene, now).move is None


def test_thunder_corner_chase_yields_to_substitute_and_imminent_strikes():
    plan = Strategy('雷霆秘境')
    plan.progress_at = 82
    enemy = (900, 514)
    for t in (94.2, 94.5, 94.8):
        plan.decide(Scene(hp=77, enemy=enemy, cue='countdown'), t)
    hit = Scene(hp=70, substitute=True, enemy=enemy)
    assert plan.decide(hit, 95).keys == ('替身',)
    plan.decide(Scene(enemy=enemy, cue='countdown'), 99.8)
    assert plan.decide(Scene(enemy=enemy, cue='lightning'), 100).move[0] == 0


@pytest.mark.parametrize('x,y,last_seen,side', [
    (58, 410, 4, -1), (898, 372, 4, 1), (90, 470, 4, -1),
    (58, 410, 3, 0), (91, 410, 4, 0), (58, 471, 4, 0), (58, 319, 4, 0),
])
def test_thunder_crosses_when_only_the_far_side_boss_is_still_visible(x, y, last_seen, side):
    plan = Strategy('雷霆秘境')
    plan.progress_at, plan.position_at = 82, 95-last_seen
    edge = Scene(enemy=(x, y))
    assert plan.decide(edge, 94.8).move is None
    assert plan.decide(edge, 95).move == ((side, 0, 1280) if side else None)


@pytest.mark.parametrize('hp,damage,age,cue,ready,escape', [
    (13, 4, 1.17, None, True, True), (6, 3, 1.17, 'countdown', True, True),
    (20, 3, .8, None, True, True), (21, 4, .8, None, True, False),
    (13, 2, .8, None, True, False), (13, 4, 1.8, None, True, False),
    (13, 4, 1.1, 'weak', True, False), (13, 4, 1.1, 'needle', True, False),
    (13, 4, 1.1, 'lightning', True, False), (13, 4, 1.1, None, False, False),
])
def test_low_hp_lightning_discharge_can_trigger_escape_despite_boss_damage(hp, damage, age, cue, ready, escape):
    plan = Strategy('雷霆秘境')
    for t in (100, 100.2, 100.4):
        plan.decide(Scene(hp=hp+damage, bars=4, danger=432), t)
    plan.progress_at = 100.4
    hit = Scene(hp=hp, substitute=ready, bars=4, cue=cue)
    cmd = plan.decide(hit, 100.4+age)
    assert (cmd.keys == ('替身',)) == escape
    if escape:
        assert '替身' not in plan.decide(Scene(hp=hp-3, substitute=True), 100.6+age).keys
        assert '落雷' in plan.decide(Scene(cue='lightning'), 100.8+age).reason


def test_lightning_escapes_the_first_heavy_hit_before_a_long_chase():
    plan = Strategy('雷霆秘境')
    for t in (28, 29, 30):
        plan.decide(Scene(hp=77, bars=10), t)
    plan.progress_at = 29.9
    hit = Scene(hp=72, substitute=True, player=(261, 479))
    assert plan.decide(hit, 37.1).keys == ('替身',)
    assert '替身' not in plan.decide(hit, 37.3).keys
    assert '替身' not in plan.decide(Scene(hp=65, substitute=True), 37.9).keys


@pytest.mark.parametrize('hp,ready,progress,cue', [
    (73, True, 10, None), (72, False, 10, None), (72, True, 0, None),
    (72, True, 16, None), (None, True, 10, None), (72, True, 10, 'lightning'),
    (72, True, 10, 'needle'),
])
def test_lightning_preserves_substitute_during_progress_or_a_warning(hp, ready, progress, cue):
    plan = Strategy('雷霆秘境')
    for t in (6, 7, 8):
        plan.decide(Scene(hp=77, bars=10), t)
    plan.progress_at = progress
    scene = Scene(hp=hp, substitute=ready, cue=cue, player=(261, 479))
    assert '替身' not in plan.decide(scene, 20).keys


@pytest.mark.parametrize('x,y', [(817, 493), (881, 499)])
def test_lightning_uses_the_pale_arc_under_attack_to_leave_the_corner(x, y):
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (x, y), (49, 16), 0, 0, 180, (92, 145, 194), 6)
    cv2.ellipse(hsv, (332, 460), (52, 18), 0, 0, 360, (5, 205, 240), -1)
    cv2.ellipse(hsv, (332, 460), (26, 9), 0, 0, 360, (20, 155, 245), -1)
    scene = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '雷霆秘境')
    assert scene.player == pytest.approx((x, y), abs=3)
    assert scene.enemy == pytest.approx((332, 460), abs=3)
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    assert plan.decide(scene, 81.86).move == (-1, 0, 915)


def _stick_robe(*, red=True, cloth=True, arc=True, portrait=True):
    from naruto_daily.secret_realm.hud import _templates

    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[496:503, 185:536] = (4, 210, 233)
    if cloth:
        hsv[286:367, 103:156] = (113, 91, 68)
    if red:
        cv2.circle(hsv, (125, 330), 10, (178, 151, 183), -1)
    if arc:
        cv2.ellipse(hsv, (128, 398), (54, 19), 0, 102, 208, (92, 94, 138), 5)
    cv2.ellipse(hsv, (628, 430), (52, 18), 0, 0, 360, (5, 205, 240), -1)
    cv2.ellipse(hsv, (628, 430), (26, 9), 0, 0, 360, (20, 155, 245), -1)
    gray = blank()
    if portrait:
        gray[12:27, 63:116] = _templates()['pain_tendo']
    return observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), gray, '雷霆秘境')


def test_lightning_sees_the_ring_and_red_clouds_behind_the_stick():
    scene = _stick_robe()
    assert scene.player == pytest.approx((128, 398), abs=2)
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    assert plan.decide(scene, 117.6).move == (1, 0, 915)


@pytest.mark.parametrize('hidden', ['cloth', 'red', 'arc', 'portrait'])
def test_lightning_does_not_follow_sparks_by_the_stick(hidden):
    assert _stick_robe(**{hidden: False}).player is None


def _gaara_at_stick(*, missing='', enemy=(354, 392)):
    hsv = np.zeros((540, 960, 3), np.uint8)
    if missing != '血条':
        hsv[496:503, 185:536] = (4, 210, 233)
    if missing != '红袍':
        hsv[285:372, 101:138] = (174, 125, 117)
    if missing != '葫芦':
        hsv[266:346, 144:181] = (15, 64, 186)
    if missing != '青弧':
        cv2.ellipse(hsv, (128, 398), (54, 19), 0, 102, 208, (92, 94, 138), 5)
    return _gaara_scene(hsv, _gaara_hud(missing), enemy)


def test_lightning_turns_away_from_left_wall_when_the_gourd_faces_the_boss():
    s = _gaara_at_stick()
    assert s.player == pytest.approx((128, 398), abs=2)
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    assert plan.decide(s, 115).move[:2] == (1, 0)


@pytest.mark.parametrize('missing', ['名字', '血条', '红袍', '青弧', '葫芦'])
def test_lightning_needs_the_gourd_on_the_right_and_the_arc_at_the_stick(missing):
    assert _gaara_at_stick(missing=missing).player is None


@pytest.mark.parametrize('enemy', [None, (300, 392), (354, 303)])
def test_lightning_at_stick_requires_a_clear_target_on_the_same_row(enemy):
    assert _gaara_at_stick(enemy=enemy).player is None


def _dim_boss_at_stick(*, missing='', cx=155, cy=461):
    hsv = np.zeros((540, 960, 3), np.uint8)
    if missing != '长血条':
        hsv[496:503, 185:536] = (4, 210, 233)
    if missing != '红圈':
        cv2.ellipse(hsv, (cx, cy), (52, 18), 0, 0, 360, (4, 205, 185), -1)
    if missing != '黄心':
        cv2.ellipse(hsv, (cx, cy), (26, 10), 0, 0, 360, (19, 131, 182), -1)
    if missing != '电光':
        hsv[cy-154:cy-87, cx-27:cx+19] = (113, 171, 193)
    if missing != '腰带':
        hsv[cy-115:cy-101, cx-23:cx+21] = (8, 22, 220)
    if missing != '角色':
        cv2.ellipse(hsv, (388, 448), (45, 15), 0, 0, 360, (94, 240, 250), 6)
    return observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '雷霆秘境')


def test_lightning_finds_a_dim_boss_under_stick_by_checking_the_belt():
    s = _dim_boss_at_stick()
    assert s.enemy == pytest.approx((155, 461), abs=3)
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    assert plan.decide(s, 27).move[:2] == (-1, 0)


@pytest.mark.parametrize('missing', ['长血条', '角色', '红圈', '黄心', '电光', '腰带'])
def test_lightning_rejects_incomplete_or_unconfirmed_rings_at_stick(missing):
    assert _dim_boss_at_stick(missing=missing).enemy is None


@pytest.mark.parametrize('x,y', [(153, 414), (689, 460)])
def test_lightning_keeps_the_bright_core_requirement_outside_the_stick(x, y):
    assert _dim_boss_at_stick(cx=x, cy=y).enemy is None


def _gaara_hud(missing):
    from naruto_daily.secret_realm.hud import _templates

    gray = blank()
    if missing != '名字':
        gray[13:26, 64:137] = _templates()['gaara']
    if missing != '管数':
        gray[462:535, 120:218] = PATCHES['bar1']
    return gray


def _gaara_scene(hsv, gray, enemy):
    if enemy:
        cv2.ellipse(hsv, enemy, (50, 16), 0, 0, 360, (4, 205, 237), -1)
        cv2.ellipse(hsv, enemy, (25, 8), 0, 0, 360, (20, 163, 241), -1)
    return observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), gray, '雷霆秘境')


def _gaara_under_ultimate(*, missing='', enemy=(472, 304), right_y=382):
    gray = _gaara_hud(missing)
    hsv = np.zeros((540, 960, 3), np.uint8)
    if missing != '红袍':
        hsv[273:304, 827:848] = (174, 125, 117)
    for side, x, y in [('左弧', 831, 384), ('右弧', 913, right_y)]:
        if missing != side:
            cv2.ellipse(hsv, (x, y), (13, 9), 0, 0, 360, (95, 111, 180), -1)
    if missing in ('电弧', '强光'):
        hsv[379:388, 806:934] = (95, 111, 180) if missing == '电弧' else (95, 157, 200)
    return _gaara_scene(hsv, gray, enemy)


@pytest.mark.parametrize('enemy, dy', [((472, 304), -1), ((480, 450), 1)])
def test_thunder_finds_gaara_between_ultimate_and_attack_even_with_short_last_bar(enemy, dy):
    scene = _gaara_under_ultimate(enemy=enemy)
    assert scene.enemy == pytest.approx(enemy, abs=4)
    assert scene.bars == 1 and not scene.boss_bar
    assert scene.player == pytest.approx((872, 383), abs=3)
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    assert plan.decide(scene, 73.4).move[:2] == (-1, dy)


@pytest.mark.parametrize('missing', ['名字', '管数', '红袍', '左弧', '右弧', '电弧', '强光'])
def test_thunder_does_not_infer_gaara_from_sparks_near_skill_buttons(missing):
    scene = _gaara_under_ultimate(missing=missing)
    assert scene.player is None
    assert scene.bolt_y == (380 if missing == '强光' else None)


@pytest.mark.parametrize('case', [dict(enemy=None), dict(enemy=(680, 320)), dict(right_y=358)])
def test_thunder_requires_distant_boss_and_aligned_arcs_for_gaara(case):
    assert _gaara_under_ultimate(**case).player is None


def _gaara_above_ultimate(*, missing='', enemy=(724, 438), right_y=305):
    gray = _gaara_hud(missing)
    hsv = np.zeros((540, 960, 3), np.uint8)
    if missing != '红发':
        hsv[154:172, 847:871] = (174, 125, 117)
    if missing != '红袍':
        hsv[239:269, 821:843] = (174, 125, 117)
    for side, x, y, size in [('左弧', 814, 307, (9, 8)), ('右弧', 906, right_y, (3, 3))]:
        if missing != side:
            cv2.ellipse(hsv, (x, y), size, 0, 0, 360, (94, 108, 184), -1)
    if missing == '电光':
        hsv[302:309, 814:913] = (94, 108, 184)
    return _gaara_scene(hsv, gray, enemy)


@pytest.mark.parametrize('boss', [(724, 438), (896, 366)])
def test_standing_above_ultimate_walks_down_to_the_boss(boss):
    scene = _gaara_above_ultimate(enemy=boss)
    assert scene.enemy == pytest.approx(boss, abs=4)
    assert scene.player == pytest.approx((860, 306), abs=3)
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    assert plan.decide(scene, 93.2).move[:2] == (0, 1)


@pytest.mark.parametrize('missing', ['名字', '管数', '红发', '红袍', '左弧', '右弧', '电光'])
@pytest.mark.parametrize('boss', [(724, 438), (896, 366)])
def test_gaara_above_ultimate_needs_two_arcs_and_the_character(missing, boss):
    assert _gaara_above_ultimate(missing=missing, enemy=boss).player is None


@pytest.mark.parametrize('case', [dict(enemy=None), dict(enemy=(602, 315)), dict(enemy=(827, 431)),
                                  dict(enemy=(896, 418)), dict(enemy=(896, 335)), dict(right_y=291)])
def test_gaara_above_ultimate_requires_aligned_arcs_and_a_lower_boss(case):
    assert _gaara_above_ultimate(**case).player is None


def _behind_punch(*, side=-1, missing='', boss=(316, 408)):
    gray = _gaara_hud(missing)
    hsv = np.zeros((540, 960, 3), np.uint8)
    x = 836 if side == -1 else 870
    if missing != '葫芦':
        hsv[311:369, x-65:x-39] = (15, 76, 201)
    if missing != '头发':
        hsv[282:301, x-23:x+2] = (174, 125, 117)
    if missing != '红袍':
        hsv[354:386, x-33:x-8] = (174, 125, 117)
    if missing != '残弧':
        cv2.ellipse(hsv, (x+48*side, 438), (9, 11), 0, 0, 360, (95, 111, 180), -1)
    return _gaara_scene(hsv, gray, boss)


@pytest.mark.parametrize('side, x', [(-1, 836), (1, 870)])
def test_lightning_checks_the_gourd_before_chasing_from_behind_punch(side, x):
    s = _behind_punch(side=side)
    assert s.player == pytest.approx((x, 438), abs=2)
    assert Strategy('雷霆秘境').decide(s, 98.3).move[0] == -1


@pytest.mark.parametrize('missing', ['名字', '管数', '葫芦', '头发', '红袍', '残弧'])
def test_lightning_ignores_sparks_or_sand_near_the_gourd(missing):
    assert _behind_punch(missing=missing).player is None


@pytest.mark.parametrize('boss', [None, (726, 430), (383, 282)])
def test_lightning_only_uses_the_gourd_with_a_distant_visible_boss(boss):
    assert _behind_punch(boss=boss).player is None


def _both_behind_punch(missing=''):
    gray = _gaara_hud(missing)
    hsv = np.zeros((540, 960, 3), np.uint8)
    if missing != '长血条':
        hsv[494:506, 185:537] = (10, 233, 212)
    hsv[273:304, 827:848] = (174, 125, 117)
    for x in (828, 911):
        if x == 828 and missing == '青弧':
            continue
        cv2.ellipse(hsv, (x, 388), (13, 9), 0, 0, 360, (95, 111, 180), -1)
    hsv[476:514, 910:] = (4, 200, 235)
    if missing != '黄心':
        hsv[488:502, 920:949] = (23, 151, 254)
    if missing != '电光':
        hsv[409:470, 923:940] = (116, 170, 187)
    return _gaara_scene(hsv, gray, None)


def test_lightning_pairs_both_rings_hidden_by_punch():
    s = _both_behind_punch()
    assert s.player == pytest.approx((870, 388), abs=3)
    assert s.enemy == pytest.approx((935, 495), abs=3)
    assert Strategy('雷霆秘境').decide(s, 58.1).move[:2] == (0, 1)


@pytest.mark.parametrize('missing', ['名字', '管数', '长血条', '青弧', '黄心', '电光'])
def test_lightning_requires_both_rings_hidden_by_punch_to_be_confirmed(missing):
    s = _both_behind_punch(missing)
    assert s.player is None and s.enemy is None


def _cape_by_attack(*, missing='', ring_y=467, enemy=(510, 520)):
    from naruto_daily.secret_realm.hud import _templates

    hsv = np.zeros((540, 960, 3), np.uint8)
    if missing != '血条':
        hsv[496:503, 185:536] = (4, 210, 233)
    if missing != '红云':
        cv2.circle(hsv, (906, 418), 10, (176, 150, 184), -1)
    if missing != '脚环':
        cv2.ellipse(hsv, (906, ring_y), (34, 14), 0, 0, 360, (94, 85, 148), -1)
        hsv[439:504, 860:904] = 0
    if missing == '雷光':
        hsv[437:493, 904:949] = (96, 156, 200)
    cv2.ellipse(hsv, enemy, (50, 16), 0, 0, 360, (4, 205, 237), -1)
    cv2.ellipse(hsv, enemy, (25, 8), 0, 0, 360, (20, 163, 241), -1)
    gray = blank()
    if missing != '头像':
        gray[12:27, 63:116] = _templates()['pain_tendo']
    return observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), gray, '雷霆秘境')


def test_lightning_tracks_tendo_above_a_boss_at_the_bottom():
    s = _cape_by_attack()
    assert s.player == pytest.approx((888, 467), abs=3)
    assert s.enemy == pytest.approx((510, 520), abs=3)
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    assert plan.decide(s, 86.97).move[:2] == (-1, 1)


@pytest.mark.parametrize('missing', ['血条', '红云', '脚环', '头像', '雷光'])
def test_lightning_requires_tendo_and_part_of_the_ring_by_attack(missing):
    assert _cape_by_attack(missing=missing).player is None


@pytest.mark.parametrize('enemy', [(617, 520), (510, 417)])
def test_lightning_does_not_infer_the_lower_lane_from_a_nearby_ring(enemy):
    scene = _cape_by_attack(enemy=enemy)
    assert scene.enemy and scene.player is None


def test_lightning_leaves_aligned_players_to_the_normal_ring_check():
    scene = _cape_by_attack(ring_y=482)
    assert scene.enemy and scene.player is None


def _kneeling_boss(*, absent='', side=1, x=442, ring_y=412):
    from naruto_daily.secret_realm.hud import _templates

    hsv = np.zeros((540, 960, 3), np.uint8)
    gray = blank()
    if absent != '提示':
        tag = _templates()['weak']
        h, w = tag.shape
        gray[105:105+h, 250:250+w] = tag
    if absent != '血条':
        hsv[498:505, 185:536] = (4, 210, 233)
    if absent != '脚环':
        cv2.ellipse(hsv, (266, ring_y), (52, 18), 0, 0, 360, (94, 195, 250), 5)
    if absent != '头巾':
        cv2.ellipse(hsv, (x-31*side, 424), (12, 9), 0, 0, 360, (0, 0, 190), -1)
    if absent != '腰带':
        cv2.ellipse(hsv, (x+31*side, 450), (13, 9), 0, 0, 360, (0, 0, 216), -1)
    if absent != '衣服':
        hsv[411:459, x-18:x+18] = (117, 93, 61)
    if absent != '红圈':
        hsv[478:488, x-44:x-19] = (5, 185, 174)
    return observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), gray, '雷霆秘境')


@pytest.mark.parametrize('side, x', [(1, 442), (-1, 741)])
def test_weak_lightning_boss_below_nameplate(side, x):
    scene = _kneeling_boss(side=side, x=x)
    assert scene.cue == 'weak'
    assert scene.player == pytest.approx((266, 412), abs=3)
    assert scene.enemy == pytest.approx((x, 490), abs=3)
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    assert plan.decide(scene, 60.7).move[:2] == (int(x > 500), 1)


@pytest.mark.parametrize('absent', ['提示', '血条', '脚环', '头巾', '腰带', '衣服', '红圈'])
def test_weak_lightning_boss_needs_both_visible_bands_and_ring(absent):
    assert _kneeling_boss(absent=absent).enemy is None


@pytest.mark.parametrize('block', ['_fire_lane', '_enemy_arrow'])
def test_weak_lightning_boss_cannot_override_lane_or_arrow(monkeypatch, block):
    from naruto_daily.secret_realm import vision

    monkeypatch.setattr(vision, block, lambda *args, **kwargs: 413 if block == '_fire_lane' else 1)
    assert _kneeling_boss().enemy is None


def test_weak_lightning_boss_in_reach_keeps_attacking():
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    scene = _kneeling_boss(ring_y=456, x=371)
    assert scene.enemy and scene.player
    assert plan.decide(scene, 60.7).move is None


def _thunder_clipped_ring(x, *, enemy=(356, 382), bar=True):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[:, :, 2] = 70
    cv2.ellipse(hsv, (x, 487), (54, 19), 0, -24, 69, (92, 130, 205), 4)
    cv2.circle(hsv, (x, 470), 20, (0, 0, 24), -1)
    cv2.circle(hsv, (x+6, 470), 10, (0, 0, 217), -1)
    if bar:
        hsv[497:505, 180:540] = (4, 200, 220)
    if enemy:
        cv2.ellipse(hsv, enemy, (52, 18), 0, 0, 360, (5, 205, 240), -1)
        cv2.ellipse(hsv, enemy, (26, 9), 0, 0, 360, (20, 155, 245), -1)
    return observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '雷霆秘境')


@pytest.mark.parametrize('x,dx', [(553, 0), (759, -1)])
def test_lightning_moves_up_when_boss_portrait_or_skill_button_hides_feet(x, dx):
    scene = _thunder_clipped_ring(x)
    assert scene.player == pytest.approx((x, 487), abs=2)
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    assert plan.decide(scene, 28.6).move[:2] == (dx, -1)


@pytest.mark.parametrize('enemy,bar', [
    (None, True), ((356, 382), False), ((356, 454), True), ((675, 350), True),
])
def test_lightning_needs_a_visible_boss_well_above_the_pale_arc(enemy, bar):
    assert _thunder_clipped_ring(553, enemy=enemy, bar=bar).player is None


def _behind_skill_button():
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[126:144, 860:884] = (12, 225, 183)
    hsv[295:309, 916:931] = (92, 134, 193)
    return hsv


def test_lightning_pursues_a_distant_boss_from_behind_upper_skill_button():
    hsv = _behind_skill_button()
    hsv[497:505, 180:540] = (4, 200, 220)
    cv2.ellipse(hsv, (304, 270), (52, 18), 0, 0, 360, (5, 205, 240), -1)
    cv2.ellipse(hsv, (304, 270), (26, 9), 0, 0, 360, (20, 155, 245), -1)
    scene = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '雷霆秘境')
    assert scene.boss_bar and scene.player == (876, 302)
    assert scene.enemy == pytest.approx((304, 270), abs=3)
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    assert plan.decide(scene, 84.81).move == (-1, 0, 915)


@pytest.mark.parametrize('mask', ['缺少橙发', '缺少脚环', '大块蓝光', '上下错排', '首领也在右侧'])
def test_lightning_behind_upper_button_requires_hair_arc_and_boss(mask):
    from naruto_daily.secret_realm.vision import _lightning_behind_attack

    hsv = _behind_skill_button()
    enemy = (304, 270)
    if mask == '缺少橙发':
        hsv[:200] = 0
    elif mask == '缺少脚环':
        hsv[260:] = 0
    elif mask == '大块蓝光':
        hsv[285:330, 907:944] = (92, 134, 193)
    elif mask == '上下错排':
        enemy = (304, 376)
    else:
        enemy = (732, 270)
    assert _lightning_behind_attack(hsv, enemy) is None


def _behind_punch_button():
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (915, 470), (8, 6), 0, 0, 360, (93, 208, 242), -1)
    cv2.ellipse(hsv, (881, 470), (42, 19), 0, 49, 85, (93, 134, 177), 4)
    return hsv


def test_lightning_pursues_same_lane_boss_when_buttons_hide_head_and_feet():
    hsv = _behind_punch_button()
    hsv[497:505, 180:540] = (4, 200, 220)
    cv2.ellipse(hsv, (468, 474), (52, 18), 0, 0, 360, (5, 205, 240), -1)
    cv2.ellipse(hsv, (468, 474), (26, 9), 0, 0, 360, (20, 155, 245), -1)
    scene = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '雷霆秘境')
    assert scene.boss_bar and scene.enemy == pytest.approx((468, 474), abs=4)
    assert scene.player == pytest.approx((881, 473), abs=4)
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    assert plan.decide(scene, 69.2).move == (-1, 0, 915)


@pytest.mark.parametrize('enemy', [None, (760, 470), (450, 365), (450, 422)])
def test_lightning_hidden_foot_needs_a_distant_boss_on_the_same_lane(enemy):
    from naruto_daily.secret_realm.vision import _lightning_behind_attack

    assert _lightning_behind_attack(_behind_punch_button(), enemy) is None


@pytest.mark.parametrize('mask', ['无亮斑', '无下弧', '大块闪电', '电光盖住下沿'])
def test_lightning_rejects_partial_or_flooded_foot_behind_punch_button(mask):
    from naruto_daily.secret_realm.vision import _lightning_behind_attack

    hsv = _behind_punch_button()
    if mask == '无亮斑':
        hsv[:481] = 0
    elif mask == '无下弧':
        hsv[481:] = 0
    elif mask == '大块闪电':
        hsv[450:481, 905:950] = (93, 225, 235)
    else:
        hsv[482:505, 866:920] = (93, 134, 177)
    assert _lightning_behind_attack(hsv, (468, 474)) is None


@pytest.mark.parametrize('shape', ['横线', '电光', '半截', '实心', '暗光', '按钮以外'])
def test_lightning_requires_a_clear_lower_arc_under_attack(shape):
    from naruto_daily.secret_realm.vision import _lightning_at_attack

    hsv = np.zeros((540, 960, 3), np.uint8)
    color = (92, 145, 194)
    if shape == '横线':
        hsv[501:507, 753:] = color
    else:
        center = (676, 493) if shape == '按钮以外' else (832, 493)
        tint = {'电光': (106, 180, 225), '暗光': (92, 99, 170)}.get(shape, color)
        cv2.ellipse(hsv, center, (49, 16), 0, 0, 104 if shape == '半截' else 180, tint, 6)
        if shape == '实心':
            hsv[490:499, 816:848] = color
    assert _lightning_at_attack(hsv) is None


def test_lightning_finds_a_ring_below_the_buttons_but_ignores_an_electric_arc():
    def player(color):
        screen = np.zeros((540, 960, 3), np.uint8)
        cv2.ellipse(screen, (873, 495), (53, 15), 0, 0, 180, color, 7)
        return observe(screen, blank(), '雷霆秘境').player
    assert player((243, 151, 25)) is None
    p = player((238, 203, 31))
    assert p and abs(p[0]-873) < 9 and abs(p[1]-495) < 9


@pytest.mark.parametrize('player_y,boss_y', [(458, 452), (495, 396), (508, 450)])
def test_lightning_follows_the_boss_behind_attack_button(player_y, boss_y):
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (584, player_y), (51, 16), 0, 0, 360, (93, 200, 243), 6)
    cv2.ellipse(hsv, (932, boss_y), (48, 19), 0, 0, 360, (4, 200, 235), -1)
    cv2.ellipse(hsv, (932, boss_y), (19, 7), 0, 0, 360, (24, 151, 254), -1)
    hsv[boss_y-145:boss_y-40, 913:936] = (119, 170, 187)
    hsv[boss_y-24:boss_y+24, 862:904] = 0

    def see():
        return observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '雷霆秘境')

    assert see().enemy is None  # 没有首领血条
    hsv[495:503, 186:535] = (7, 208, 202)
    scene = see()
    assert scene.player and scene.enemy == pytest.approx((932, boss_y), abs=3)
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    assert plan.decide(scene, 38).move[0] == 1
    hsv[boss_y-145:boss_y-40, 913:936] = 0
    assert see().enemy is None


@pytest.mark.parametrize('player, visible', [
    ((334, 432), True), ((528, 430), True), ((598, 398), True),
    ((344, 310), False), ((668, 400), False),
])
def test_thunder_can_find_a_downed_boss_below_attack_only_from_a_distance(player, visible):
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, player, (51, 16), 0, 0, 360, (93, 200, 243), 6)
    cv2.ellipse(hsv, (889, 491), (57, 20), 0, 0, 360, (4, 210, 204), -1)
    cv2.ellipse(hsv, (889, 491), (29, 10), 0, 0, 360, (20, 145, 248), -1)
    cv2.circle(hsv, (857, 443), 51, (0, 0, 5), -1)

    def see():
        return observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '雷霆秘境')

    assert see().enemy is None
    hsv[495:503, 186:535] = (7, 208, 202)
    scene = see()
    assert scene.player and bool(scene.enemy) == visible
    if visible:
        assert scene.enemy == pytest.approx((889, 491), abs=12)
        plan = Strategy('雷霆秘境')
        plan.progress_at = 88
        assert plan.decide(scene, 113).move[:2] == (1, 1)


@pytest.mark.parametrize('shape', ['no_red', 'no_core', 'thin', 'solid', 'high', 'wide'])
def test_thunder_ignores_button_glow_and_ground_warnings_below_attack(shape):
    from naruto_daily.secret_realm.vision import _lightning_boss_below_attack

    hsv = np.zeros((540, 960, 3), np.uint8)
    y = 470 if shape == 'high' else 502
    red = (5, 191, 220)
    if shape == 'solid':
        hsv[483:521, 820:927] = red
    elif shape != 'no_red':
        axes = (92 if shape == 'wide' else 54, 7 if shape == 'thin' else 18)
        cv2.ellipse(hsv, (875, y), axes, 0, 0, 360, red, -1)
    if shape != 'no_core':
        cv2.ellipse(hsv, (875, y), (19, 6), 0, 0, 360, (21, 131, 237), -1)
    assert _lightning_boss_below_attack(hsv) is None


@pytest.mark.parametrize('x, side', [(0, -1), (959, 1)])
def test_thunder_follows_a_clipped_boss_once_after_damage_stops(x, side):
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    plan.progress_at = 63.9
    feet = (480+side*180, 462)
    visible = Scene(player=feet, enemy=(x, 470), hp=55, boss_bar=True)
    gone = Scene(player=feet, hp=55, boss_bar=True)
    assert not plan.decide(visible, 65.5).move
    assert plan.decide(gone, 66.2).move == (side, 0, 760)
    assert not plan.decide(gone, 66.4).move


@pytest.mark.parametrize('case', ['偏离', '非边界', '隔太久', '刚移动', '刚替身', '新伤害', '新目标', '箭头', '放电', '受击'])
def test_thunder_checks_the_last_sighting_before_chasing_off_screen(case):
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    plan.progress_at = 63.9
    x = 35 if case == '非边界' else 0
    plan.decide(Scene(player=(301, 462), enemy=(x, 470)), 65.5)
    if case == '刚移动':
        plan.last_move = 65.7
    if case == '刚替身':
        plan.last_escape = 65.7
    if case == '新伤害':
        plan.progress_at = 65.7
    if case == '新目标':
        plan.decide(Scene(enemy=(555, 470)), 65.7)
    if case == '受击':
        plan.under_attack_until = 67
    gone = Scene(player=(290, 349 if case == '偏离' else 462), boss_bar=True,
                 arrow=1 if case == '箭头' else None, danger=344 if case == '放电' else None)
    step = plan.decide(gone, 66.8 if case == '隔太久' else 66.2).move
    assert step == ((0, -1, 485) if case == '受击' else None)


def test_thunder_matching_edge_hint_does_not_cancel_a_confirmed_sighting():
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    plan.progress_at = 63.9
    plan.decide(Scene(player=(301, 462), enemy=(0, 470)), 65.5)
    clipped = Scene(player=(290, 462), boss_bar=True, arrow=-1)
    assert plan.decide(clipped, 66.2).move == (-1, 0, 760)


def lightning_sliver():
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (-29, 313), (46, 19), 0, 0, 360, (4, 180, 222), -1)
    hsv[183:289, :9] = (119, 140, 210)
    hsv[495:503, 186:535] = (7, 208, 202)
    return hsv


@pytest.mark.parametrize('side', [-1, 1])
def test_lightning_narrow_edge_requires_two_sightings_before_moving(side):
    hsv = lightning_sliver()
    if side == 1:
        hsv = cv2.flip(hsv, 1)
        hsv[495:503, 186:535] = (7, 208, 202)
    frame = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    scene = observe(frame, blank(), '雷霆秘境')
    assert scene.boss_bar and scene.enemy is None and scene.arrow == side
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    plan.last_enemy = plan.last_move = plan.progress_at = 70
    assert plan.decide(scene, 73.3).move is None
    assert plan.decide(scene, 73.5).move == (side, 0, 1150)


def test_lightning_narrow_edge_rejects_a_nearby_player_ambiguous_side_or_missing_sparks():
    from naruto_daily.secret_realm.vision import _lightning_edge_hint

    hsv = lightning_sliver()
    assert _lightning_edge_hint(hsv, (80, 366)) is None
    assert _lightning_edge_hint(hsv, (589, 421)) == -1
    assert _lightning_edge_hint(np.maximum(hsv, cv2.flip(hsv, 1)), None) is None
    assert _lightning_edge_hint(np.roll(hsv, 8, axis=1), None) is None
    hsv[238:299] = 0
    assert _lightning_edge_hint(hsv, None) is None


def test_lightning_left_edge_ring_can_show_its_yellow_center_instead_of_a_red_arc():
    from naruto_daily.secret_realm.vision import _lightning_edge_boss

    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (0, 418), (60, 21), 0, 0, 360, (5, 168, 207), -1)
    hsv[409:427, :20] = (22, 135, 235)
    hsv[302:383, 23:36] = (119, 137, 224)
    cv2.ellipse(hsv, (482, 410), (51, 16), 0, 0, 360, (93, 200, 240), 6)

    def see():
        return observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '雷霆秘境')

    assert see().enemy is None
    hsv[495:503, 186:535] = (7, 208, 202)
    scene = see()
    assert scene.enemy == pytest.approx((0, 418), abs=2)
    assert Strategy('雷霆秘境').decide(scene, 32.5).move[:2] == (-1, 0)
    for player in (None, (145, 410), (482, 301)):
        assert _lightning_edge_boss(hsv, player, left=True) is None
    assert _lightning_edge_boss(np.roll(hsv, 6, axis=1), (482, 410), left=True) is None
    hsv[350:383, 23:36] = 0
    assert see().enemy is None
    hsv[350:383, 23:36] = (119, 137, 224)
    hsv[409:427, :20] = (5, 168, 207)
    assert see().enemy is None


def test_lightning_follows_a_clipped_red_ring_only_in_its_own_lane():
    from naruto_daily.secret_realm.vision import _lightning_edge_boss

    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (974, 331), (48, 20), 0, 0, 360, (5, 168, 207), -1)
    hsv[214:304, 944:954] = (119, 137, 224)
    cv2.ellipse(hsv, (251, 338), (51, 16), 0, 0, 360, (93, 200, 240), 6)

    def see():
        return observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '雷霆秘境')

    assert see().enemy is None
    hsv[495:503, 186:535] = (7, 208, 202)
    scene = see()
    assert scene.enemy == pytest.approx((959, 331), abs=2)
    assert Strategy('雷霆秘境').decide(scene, 86.27).move == (1, 0, 915)
    assert _lightning_edge_boss(hsv, (251, 422)) is None
    assert _lightning_edge_boss(hsv) is None
    assert _lightning_edge_boss(np.roll(hsv, -6, axis=1), (251, 338)) is None
    hsv[256:304, 944:954] = 0
    hsv[177:214, 944:954] = (119, 137, 224)
    assert _lightning_edge_boss(hsv, (251, 338)) is None


@pytest.mark.parametrize('x, player_x, direction', [(670, 301, 1), (170, 541, -1)])
def test_lightning_reacquires_the_red_arc_by_the_buttons_or_stick(x, player_x, direction):
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (player_x, 419), (51, 16), 0, 0, 360, (93, 200, 243), 6)
    cv2.ellipse(hsv, (x, 450), (45, 18), 0, 0, 360, (4, 200, 235), -1)
    cv2.ellipse(hsv, (x, 450), (20, 7), 0, 0, 360, (23, 151, 254), -1)
    cv2.circle(hsv, (x-20, 482), 42, (0, 0, 30), -1)
    cv2.circle(hsv, (x+80, 480), 42, (0, 0, 30), -1)
    hsv[301:424, x-12:x+21] = (116, 170, 187)

    def see():
        return observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '雷霆秘境')

    assert see().enemy is None
    hsv[495:503, 186:535] = (7, 208, 202)
    scene = see()
    assert scene.player and scene.enemy == pytest.approx((x, 450), abs=5)
    plan = Strategy('雷霆秘境')
    plan.opening = 1
    assert plan.decide(scene, 40).move[0] == direction
    # 只剩外圈，或者只有头顶电光，不能当成首领。
    core = hsv[:, :, 0] == 23
    hsv[core] = (4, 200, 235)
    assert see().enemy is None
    hsv[core] = (23, 151, 254)
    hsv[368:425, x-12:x+21] = 0
    assert see().enemy is None


@pytest.mark.parametrize('hue, height', [(3, 20), (21, 20), (3, 6), (3, 35)])
def test_lightning_rejects_skill_glow_and_clothes_at_the_right_edge(hue, height):
    from naruto_daily.secret_realm.vision import _lightning_edge_boss
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[270:378, 910:940] = (107, 132, 205)
    cv2.ellipse(hsv, (930, 408), (40, height), 0, 0, 360, (hue, 190, 226), -1)
    if height != 20:
        hsv[406:411, 925:940] = (26, 165, 232)
    assert _lightning_edge_boss(hsv) is None


def test_lightning_needs_both_countdown_and_one_or_two_seconds():
    g = blank()
    g[105:149, 380:577] = PATCHES['bolt_warning']
    assert battle_cue(g, '雷霆秘境') == 'countdown'
    g[105:149, 380:577] = PATCHES['bolt_strike']
    assert battle_cue(g, '雷霆秘境') == 'lightning'
    g[:, :495] = 0
    assert battle_cue(g, '雷霆秘境') is None
    s = Strategy('雷霆秘境')
    assert '避雷针' in s.decide(Scene(cue='needle'), 5).reason
    assert '避雷针' not in s.decide(Scene(cue='needle'), 10).reason
    assert '落雷' in s.decide(Scene(cue='lightning'), 18).reason
    assert '落雷' not in s.decide(Scene(cue='lightning'), 19).reason


@pytest.mark.parametrize('x', [60, 404, 590])
@pytest.mark.parametrize('case', ['bolt', 'high', 'pale', 'curve', 'body', 'short', 'other'])
def test_lightning_bright_patch_is_not_a_player_on_a_long_horizontal_discharge(x, case):
    from naruto_daily.secret_realm.vision import _lightning_position

    hsv = np.zeros((540, 960, 3), np.uint8)
    center = (x, 370)
    if case == 'short':
        hsv[377:390, x-49:x+50] = (106, 200, 214)
    else:
        hsv[377:390, :735] = (106, 200, 214)
    hsv[378:388, x-12:x+12] = (94, 202, 225)
    if case == 'high':
        hsv[368:371, x-3:x+3] = (93, 214, 229)
    if case == 'pale':
        hsv[354:359, x-9:x+9] = (94, 88, 202)
    if case == 'curve':
        hsv[373:377, x-9:x-4] = (94, 204, 215)
    if case == 'body':
        hsv[264:293, x-15:x+15] = (106, 192, 241)
    if case == 'other':
        cv2.ellipse(hsv, (460, 296), (46, 15), 0, 0, 180, (93, 221, 241), 6)
    pos, lane = _lightning_position(hsv, center)
    if case in ('bolt', 'other'):
        assert 377 <= lane <= 389
        if case == 'bolt':
            assert pos is None
        else:
            assert pos == pytest.approx((460, 296), abs=5)
    else:
        assert (pos, lane) == (center, None)


@pytest.mark.parametrize('case', ['both', 'left', 'right', 'height', 'spark', 'line', 'tall', 'narrow'])
def test_lightning_ring_split_by_skill_button_requires_both_arcs_and_no_bolt(case):
    from naruto_daily.secret_realm.vision import _lightning_split_ring

    hsv = np.zeros((540, 960, 3), np.uint8)
    cyan = (93, 144, 174)
    if case != 'right':
        x = 822 if case == 'narrow' else 802
        hsv[314:338, x:x+13] = cyan
    if case != 'left':
        y = 340 if case == 'height' else 318
        height = {'tall': 45, 'spark': 3}.get(case, 17)
        hsv[y:y+height, 900:914] = cyan
    if case == 'line':
        hsv[326:335, 10:701] = (109, 155, 240)
    assert _lightning_split_ring(hsv) == ((858, 326) if case == 'both' else None)


@pytest.mark.parametrize('x', [110, 242, 760])
@pytest.mark.parametrize('case', ['ring', 'faint', 'ball', 'line', 'side', 'base', 'near', 'second_bolt', 'rays', 'one_ray'])
def test_lightning_rechecks_another_lane_for_an_arc_away_from_the_bolt(x, case):
    from naruto_daily.secret_realm.vision import _ring_away_from_bolt

    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[425:440, :840] = (107, 194, 214)
    y = 410 if case == 'near' else 356
    color = (92, 97, 242) if case == 'faint' else (92, 168, 201)
    axes = (38, 38) if case == 'ball' else (54, 19)
    if case == 'line':
        hsv[y+13:y+20, x-55:x+53] = color
    else:
        cv2.ellipse(hsv, (x, y), axes, 0, 0, 360, color, 5)
    if case == 'second_bolt':
        hsv[y-25:y+3, x-62:x+63] = 0
    if case in ('rays', 'one_ray'):
        hsv[y-4:y+5, x-90:x-65] = color
        if case == 'rays':
            hsv[y-4:y+5, x+65:x+90] = color
    if case == 'side':
        hsv[y+6:y+25, x-33:x+34] = 0
    if case == 'base':
        hsv[y-25:y+23, x-61:x-30] = 0
        hsv[y-25:y+23, x+30:x+61] = 0
    point = _ring_away_from_bolt(hsv, 432)
    if case in ('ring', 'one_ray'):
        assert point == pytest.approx((x, y), abs=2)
    else:
        assert point is None
