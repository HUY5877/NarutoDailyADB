"""罡体的冰墙、风杀阵和追击。"""
import cv2
import numpy as np
import pytest

from naruto_daily.secret_realm.hud import cool_scroll_visible
from naruto_daily.secret_realm.strategy import Strategy
from naruto_daily.secret_realm.vision import Scene, _ring, observe
from secret_frames import PATCHES, blank


@pytest.mark.parametrize('dx, dy', [(0, 0), (7, -12), (-9, 6)])
def test_last_bar_with_bright_fill_behind_the_digit(dx, dy):
    screen = np.zeros((540, 960, 3), np.uint8)
    x, y = 120 + dx, 462 + dy
    height = min(73, screen.shape[0] - y)
    screen[y:y+height, x:x+98] = cv2.cvtColor(PATCHES['bar1'][:height], cv2.COLOR_GRAY2BGR)
    # 最后一管刚出现，黄色填充紧靠 ×1，原来的暗底暂时消失。
    screen[y+34:y+47, x+52:x+433] = (0, 95, 140)
    screen[y+35:y+46, x+52:x+433] = (0, 187, 255)
    scene = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '罡体秘境')
    assert (scene.bars, scene.bar_percent) == (1, 100)


def test_slow_progress_within_one_bar_and_healing_are_distinct():
    s = Strategy('罡体秘境')
    for t, percent in enumerate((100, 100, 99, 100, 97, 96, 95, 94), start=2):
        cmd = s.decide(Scene(bars=8, bar_percent=percent), t)
    assert s.progress_at == 9 and '持续掉血' in cmd.reason
    s.decide(Scene(bars=8, bar_percent=5), 10)
    assert s.progress_at == 9
    for t in (11, 12):
        s.decide(Scene(bars=8, bar_percent=100), t)
    assert s.healing_at == 12 and s.progress_at == 9


@pytest.mark.parametrize('bars,percent,healed,scene', [
    (3, 3, False, Scene()), (3, 15, False, Scene(boss_bar=True)),
    (1, 3, False, Scene(boss_bar=True)), (3, 3, True, Scene(boss_bar=True)),
    (3, 3, False, Scene(boss_bar=True, player=(235, 402))),
    (3, 3, False, Scene(boss_bar=True, bars=3, bar_percent=3)),
])
def test_bar_flash_does_not_block_normal_search(bars, percent, healed, scene):
    plan = Strategy('罡体秘境')
    plan.bars, plan.bar_percent, plan.progress_at = bars, percent, 19
    if healed:
        plan.healing_at = 20
    assert plan.decide(scene, 22).move


@pytest.fixture
def idle_boss():
    plan = Strategy('罡体秘境')
    for t in (6, 6.2, 6.4, 6.6):
        plan.decide(Scene(enemy=(384, 410), boss_bar=True, bars=2, bar_percent=75), t)
    return plan


@pytest.mark.parametrize('player', [None, (221, 415)])
def test_first_hit_before_a_flash_delays_search_without_confirming_damage(idle_boss, player):
    plan = idle_boss
    hit = Scene(boss_bar=True, bars=2, bar_percent=64, player=player)
    assert '复查后再走' in plan.decide(hit, 12).reason
    # 短暂白屏时读不到管数，但仍能看到首领血条。
    assert '复查后再走' in plan.decide(Scene(boss_bar=True), 12.19).reason
    assert plan.progress_at == 0 and plan.bar_percent == 75
    assert plan.decide(Scene(boss_bar=True), 12.5).move
    assert plan.progress_at == 0


@pytest.mark.parametrize('case', ['命中', '回弹', '箭头', '预警', '没血条', '读到其他管数', '刚回血', '受击'])
def test_pending_damage_cannot_take_over_tracking_or_defence(idle_boss, case):
    plan = idle_boss
    plan.decide(Scene(boss_bar=True, bars=2, bar_percent=64), 11.5)
    if case == '刚回血':
        plan.healing_at = 11
    if case == '受击':
        plan.under_attack_until = 13
    changes = {
        '命中': dict(bars=2, bar_percent=43),
        '回弹': dict(bars=2, bar_percent=75),
        '箭头': dict(arrow=-1),
        '预警': dict(danger=388),
        '读到其他管数': dict(bars=3),
    }
    cmd = plan.decide(Scene(boss_bar=case != '没血条', **changes.get(case, {})), 11.8)
    if case == '命中':
        assert '持续掉血' in cmd.reason and plan.progress_at == 11.8
    else:
        assert cmd.move and plan.progress_at == 0


def test_visible_enemy_still_takes_priority_over_tentative_damage(idle_boss):
    hit = Scene(player=(642, 390), enemy=(270, 398), boss_bar=True, bars=2, bar_percent=64)
    assert idle_boss.decide(hit, 12).move[0] == -1


def test_cool_scroll_and_critical_health():
    g = blank()
    g[182:256, 824:911] = PATCHES['cool']
    assert cool_scroll_visible(g)
    s = Strategy('罡体秘境')
    for t in (2, 3, 4):
        s.decide(Scene(hp=91), t)
    assert not s.decide(Scene(hp=22), 5).move
    assert '受伤' in s.decide(Scene(hp=21), 6).reason


@pytest.mark.parametrize('scale', [1, .62])
def test_arrows_still_have_one_direction_when_the_animation_dims(scale):
    screen = np.zeros((540, 960, 3), np.uint8)

    def direction():
        return observe(screen, blank(), '罡体秘境').arrow

    arrow = cv2.convertScaleAbs(PATCHES['arrow'], alpha=scale)
    screen[240:300, 815:865] = arrow
    assert direction() == 1
    screen[240:300, 24:74] = cv2.flip(PATCHES['arrow'], 1)
    assert direction() is None
    screen[:, 815:] = 0
    assert direction() == -1


def test_arrow_requires_agreement_on_side_and_no_recent_hit():
    s = Strategy('罡体秘境')
    s.decide(Scene(enemy=(60, 390), bars=9), 2)
    s.decide(Scene(arrow=-1, bars=9), 3)
    assert '箭头' in s.decide(Scene(arrow=-1, bars=8), 4).reason
    assert '箭头' not in s.decide(Scene(arrow=-1, bars=8), 7).reason


def _ice_boss_frame(center=(366, 446), *, missing='', player=True, bars=True):
    hsv = np.zeros((540, 960, 3), np.uint8)
    x, y = center
    rim = (176, 81, 225)
    gold = (28, 42, 252)
    if missing == '方块':
        hsv[y-22:y+23, x-56:x+57] = rim
    else:
        cv2.ellipse(hsv, center, (52, 19), 0, 0, 360, rim, -1)
    if missing != '亮心':
        cv2.ellipse(hsv, center, (34, 11), 0, 0, 360, gold, -1)
    if missing == '左弧':
        hsv[:, :x-26] = 0
    if missing == '右弧':
        hsv[:, x+26:] = 0
    if missing == '下弧':
        hsv[y+9:] = 0
    if player:
        cv2.ellipse(hsv, (90, 446), (43, 16), 0, 0, 360, (96, 154, 252), 7)
    frame = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    if bars:
        frame[462:535, 120:218] = cv2.cvtColor(PATCHES['bar1'][:73], cv2.COLOR_GRAY2BGR)
    return frame


@pytest.mark.parametrize('boss', [False, True])
def test_ice_ignores_flying_mask_above_the_boss(boss):
    frame = _ice_boss_frame((538, 390)) if boss else np.zeros((540, 960, 3), np.uint8)
    # 替身落地时，偶忍飞出的橙色面具比冰面上的脚环更显眼。
    cv2.circle(frame, (544, 264), 28, (95, 159, 242), -1)
    scene = observe(frame, cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), '罡体秘境')
    if boss:
        assert scene.enemy and abs(scene.enemy[0] - 538) <= 5 and abs(scene.enemy[1] - 390) <= 5
    else:
        assert scene.enemy is None


@pytest.mark.parametrize('rim', [(13, 155, 242), (175, 180, 214)])
def test_ice_boss_ring_can_keep_its_yellow_center_when_the_red_rim_fades(rim):
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (550, 396), (49, 20), 0, 0, 360, rim, -1)
    cv2.ellipse(hsv, (550, 396), (32, 11), 0, 0, 360, (26, 125, 252), -1)
    frame = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    scene = observe(frame, cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), '罡体秘境')
    assert scene.enemy and abs(scene.enemy[0] - 550) <= 5 and abs(scene.enemy[1] - 396) <= 5


@pytest.mark.parametrize('center', [(366, 446), (563, 290), (621, 365)])
def test_ice_reacquires_boss_with_a_pale_red_ring(center):
    frame = _ice_boss_frame(center)
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    scene = observe(frame, gray, '罡体秘境')
    assert scene.player and scene.enemy and max(abs(a-b) for a, b in zip(scene.enemy, center)) <= 5
    assert not observe(frame, gray, '水牢秘境').enemy
    assert Strategy('罡体秘境').decide(scene, 32).move[0] == 1


@pytest.mark.parametrize('change', [
    {'missing': '亮心'}, {'missing': '左弧'}, {'missing': '右弧'},
    {'missing': '下弧'}, {'missing': '方块'}, {'player': False}, {'bars': False},
])
def test_ice_rejects_partial_boss_glow_and_missing_context(change):
    frame = _ice_boss_frame(**change)
    assert not observe(frame, cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), '罡体秘境').enemy


def test_ice_pale_ring_does_not_replace_the_regular_boss_or_show_through_skill_buttons():
    frame = _ice_boss_frame(center=(858, 444))
    assert not observe(frame, cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), '罡体秘境').enemy
    frame = _ice_boss_frame()
    cv2.ellipse(frame, (568, 340), (43, 16), 0, 0, 360, (0, 32, 250), -1)
    cv2.ellipse(frame, (568, 340), (24, 10), 0, 0, 360, (20, 210, 251), -1)
    scene = observe(frame, cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), '罡体秘境')
    assert scene.enemy and abs(scene.enemy[0]-568) < 5


def test_icy_floor_does_not_hide_player_or_mirror_the_scroll_position():
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[316:401, :315] = PATCHES['ice']
    seen = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '罡体秘境')
    assert seen.player and seen.player[0] < 80
    assert seen.pickup and 235 < seen.pickup[0] < 270 and 390 < seen.pickup[1] < 416
    strategy = Strategy('罡体秘境')
    assert strategy.decide(seen, 5).move[:2] == (1, 1)
    assert '掉落' not in strategy.decide(seen, 6).reason
    strategy.progress_at = 11
    assert '掉落' not in strategy.decide(seen, 12).reason


@pytest.mark.parametrize('center', [(80, 380), (324, 400), (393, 298)])
def test_ice_detects_pale_elliptical_feet_across_the_arena(center):
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, center, (43, 16), 0, 0, 360, (96, 154, 252), 7)
    seen = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '罡体秘境')
    assert seen.player and max(abs(i-j) for i, j in zip(seen.player, center)) <= 3


@pytest.mark.parametrize('decoy', [
    '墙边', '亮光', '实心', '缺左弧', '缺右弧', '缺下弧', '底座', '没轮廓', '蓝光横扫', '半边', '暴击数字',
])
def test_ice_rejects_faded_ring_decoys(decoy):
    from naruto_daily.secret_realm.vision import _ice_faded_ring

    hsv = np.zeros((540, 960, 3), np.uint8)
    color = (96, 151, 251)
    point = (380, 395)
    cv2.ellipse(hsv, point, (43, 16), 0, 0, 360, color, 7)
    assert _ice_faded_ring(hsv, point, None) == point
    if decoy == '亮光':
        hsv[333:372, 344:417] = 244
    if decoy == '实心':
        hsv[386:405, 353:408] = color
    if decoy == '缺左弧':
        hsv[:, :365] = 0
    if decoy == '缺右弧':
        hsv[:, 395:] = 0
    if decoy == '缺下弧':
        hsv[398:, 361:400] = 0
    if decoy == '蓝光横扫':
        hsv[:395] = 0
    if decoy == '半边':
        hsv[:395, :360] = 0
    if decoy == '暴击数字':
        hsv[339:358, 344:386] = (21, 200, 244)
    if decoy == '底座':
        hsv[421:433, 353:408] = color
    candidate = None if decoy == '没轮廓' else point
    barrier = (450, 400) if decoy == '墙边' else None
    assert _ice_faded_ring(hsv, candidate, barrier) is None


def test_ice_barrier_edge_is_not_a_player_but_a_complete_foot_ring_is():
    hsv = np.zeros((270, 480, 3), np.uint8)
    arc = (102, 200, 249)
    cv2.ellipse(hsv, (185, 190), (22, 8), 0, 321, 420, arc, 4)
    assert _ring(hsv, True, icy=True) is not None
    assert _ring(hsv, True, icy=True, barrier=(460, 400)) is None
    cv2.ellipse(hsv, (185, 190), (22, 8), 0, 0, 360, arc, 4)
    x, y = _ring(hsv, True, icy=True, barrier=(460, 400))
    assert abs(x-370) < 5 and abs(y-380) < 5


def _ice_clipped_ring(x, *, hidden=''):
    hsv = np.zeros((540, 960, 3), np.uint8)
    # 上缘被角色盖住，下缘与血量条重叠，剩下两段淡青色弧线。
    cyan = (94, 125, 216)
    for start in (-50, 130):
        cv2.ellipse(hsv, (x, 484), (44, 16), 0, start, start + 100, cyan, 8)
    hsv[494:509, :558] = (2, 177, 217)
    cv2.ellipse(hsv, (485, 401), (46, 18), 0, 0, 360, (1, 209, 228), -1)
    cv2.ellipse(hsv, (485, 401), (21, 8), 0, 0, 360, (19, 189, 253), -1)
    if hidden == '冰面反光':
        hsv[465:494, x-19:x+20] = (91, 61, 205)
    if hidden == '左弧':
        hsv[440:494, :x] = 0
    if hidden == '右弧':
        hsv[440:494, x:x+65] = 0
    if hidden == '中间空隙':
        hsv[472:494, x-22:x+22] = cyan
    if hidden == '冰墙':
        hsv[400:494, x-54:x+54] = cyan
    if hidden == '间距过远':
        hsv[430:494, x+24:x+63] = 0
        hsv[471:494, x+76:x+99] = cyan
    return hsv


@pytest.mark.parametrize('x', [68, 237])
def test_ice_tracks_both_arcs_cut_by_the_health_bar(x):
    screen = cv2.cvtColor(_ice_clipped_ring(x), cv2.COLOR_HSV2BGR)
    scene = observe(screen, blank(), '罡体秘境')
    assert scene.player == pytest.approx((x, 484), abs=5)
    assert scene.enemy == pytest.approx((485, 401), abs=3)
    plan = Strategy('罡体秘境')
    plan.opening = 2
    assert plan.decide(scene, 98.7).move[:2] == (1, -1)


@pytest.mark.parametrize('hidden', ['左弧', '右弧', '中间空隙', '冰墙', '冰面反光', '间距过远'])
def test_ice_rejects_glare_and_single_arcs_at_the_health_bar(hidden):
    screen = cv2.cvtColor(_ice_clipped_ring(236, hidden=hidden), cv2.COLOR_HSV2BGR)
    assert observe(screen, blank(), '罡体秘境').player is None


def test_ice_rejects_arcs_under_the_barrier():
    from naruto_daily.secret_realm.vision import _ice_ring_at_bar

    assert _ice_ring_at_bar(_ice_clipped_ring(352), (389, 400)) is None


def test_ice_prefers_a_real_ring_behind_the_buttons_to_barrier_glare():
    from naruto_daily.secret_realm.vision import _saturated_ring
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[316:395, 390:532] = (99, 140, 252)
    cv2.ellipse(hsv, (461, 400), (52, 17), 0, 0, 360, (92, 202, 255), 7)
    assert _saturated_ring(hsv, (460, 394), (461, 400)) is None
    assert _saturated_ring(hsv, (895, 250)) is None
    cv2.ellipse(hsv, (898, 385), (52, 17), 0, 0, 360, (93, 220, 253), 6)
    p = _saturated_ring(hsv, (460, 394), (461, 400))
    assert p and abs(p[0]-898) < 9 and abs(p[1]-385) < 9


@pytest.mark.parametrize('y,gold,dark,found', [
    (286, True, True, False),
    (286, True, False, True),
    (286, False, True, True),
    (405, True, True, True),
])
def test_ice_glow_below_large_damage_text_is_not_a_ring(y, gold, dark, found):
    hsv = np.full((540, 960, 3), (100, 40, 150), np.uint8)
    if dark:
        hsv[y-58:y-17, 425:515] = (0, 0, 15)
    if gold:
        hsv[y-50:y-28, 447:493] = (25, 225, 245)
    cv2.ellipse(hsv, (470, y), (52, 17), 0, 0, 360, (92, 210, 250), 6)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    p = observe(screen, cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY), '罡体秘境').player
    assert (p is not None) == found


def test_ice_damage_text_does_not_hide_another_player_ring():
    from naruto_daily.secret_realm.vision import _saturated_ring
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[237:267, 450:500] = (21, 208, 245)
    cv2.ellipse(hsv, (475, 290), (52, 17), 0, 0, 360, (91, 202, 254), 8)
    cv2.ellipse(hsv, (620, 425), (49, 16), 0, 0, 360, (91, 202, 254), 4)
    assert _saturated_ring(hsv, None)[0] == 475
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    player = observe(screen, blank(), '罡体秘境').player
    assert player and abs(player[0]-620) < 6 and abs(player[1]-425) < 6


@pytest.mark.parametrize('text, wide, visible', [(True, False, False), (False, False, True), (True, True, True)])
def test_ice_rechecks_a_short_arc_cut_out_of_a_barrier_by_damage_numbers(text, wide, visible):
    from naruto_daily.secret_realm.vision import _saturated_ring
    hsv = np.full((540, 960, 3), (100, 40, 150), np.uint8)
    if text:
        hsv[292:318, 453:497] = (0, 0, 4)
        hsv[299:312, 459:491] = (22, 232, 230)
    if wide:
        cv2.ellipse(hsv, (470, 338), (48, 15), 0, 0, 180, (92, 223, 240), 5)
    else:
        hsv[339:351, 455:485] = (92, 223, 240)
    point = (470, 338)
    assert (_saturated_ring(hsv, point, icy=True) is not None) == visible
    assert _saturated_ring(hsv, point) is not None


@pytest.mark.parametrize('change', [
    {'pickup': None}, {'player': None}, {'scroll': True}, {'arrow': 1},
    {'enemy': (700, 425)}, {'barrier': (555, 420)}, {'danger': 405},
])
def test_steep_scroll_correction_stops_if_target_changes(change):
    plan = Strategy('罡体秘境')
    plan.opening = 2
    assert plan.decide(Scene(player=(716, 344), pickup=(773, 456)), 80).move == (0, 1, 1008)
    updated = dict(player=(716, 436), pickup=(773, 456))
    assert '补走到秘卷' not in plan.decide(Scene(**(updated | change)), 81.5).reason


@pytest.mark.parametrize('feet,enemy,bar,found', [
    ((298, 345), (576, 400), False, True),
    ((298, 345), (576, 400), True, False),
    ((298, 345), (392, 400), False, False),
    ((298, 425), (576, 400), False, False),
])
def test_ice_recovers_a_faint_ring_only_in_the_opening_formation(feet, enemy, bar, found):
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, feet, (44, 15), 0, 0, 360, (96, 111, 210), 6)
    cv2.ellipse(hsv, enemy, (47, 19), 0, 0, 360, (3, 185, 252), -1)
    cv2.ellipse(hsv, enemy, (27, 11), 0, 0, 360, (25, 130, 245), -1)
    if bar:
        hsv[494:506, 185:537] = (10, 180, 210)
    scene = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), '罡体秘境')
    assert (scene.player is not None) is found
    assert bool(Strategy('罡体秘境').decide(scene, .5).move) is found


def test_ice_takes_the_near_scroll_and_turns_to_the_barrier_before_using_it():
    plan = Strategy('罡体秘境')
    spawn = Scene(player=(290, 346), enemy=(574, 400))
    assert plan.decide(spawn, .45).move == (-1, 1, 1070)
    assert not plan.decide(spawn, 1.4).move
    scroll = Scene(player=(198, 408), scroll=True)
    assert plan.decide(scroll, 1.9).move == (1, 0, 145)
    assert plan.decide(scroll, 2.4).keys == ('特殊秘卷',)
    assert not plan.decide(scroll, 2.7).move


@pytest.mark.parametrize('player', [None, (690, 345), (290, 420)])
def test_ice_does_not_guess_the_scroll_route_when_away_from_spawn(player):
    plan = Strategy('罡体秘境')
    assert not plan.decide(Scene(player=player), .5).move
    assert plan.decide(Scene(player=(290, 346), scroll=True), 2).keys == ('特殊秘卷',)


def test_ice_switches_to_combat_if_the_first_scroll_is_not_collected():
    plan = Strategy('罡体秘境')
    plan.decide(Scene(player=(280, 350)), .5)
    assert plan.decide(Scene(player=(285, 396), barrier=(451, 400)), 2).keys
    assert plan.decide(Scene(scroll=True), 4).keys == ('特殊秘卷',)


@pytest.mark.parametrize('feet', [None, (254, 422)])
def test_ice_faces_the_boss_while_first_scroll_icon_is_still_flashing(feet):
    plan = Strategy('罡体秘境')
    plan.decide(Scene(player=(292, 346)), .42)
    turning = plan.decide(Scene(player=feet, enemy=(558, 394)), 1.84)
    assert turning.move == (1, 0, 145) and not turning.keys
    assert plan.decide(Scene(scroll=True), 2.27).keys == ('特殊秘卷',)


@pytest.mark.parametrize('feet,boss,turn', [
    (None, None, False), (None, (305, 415), False),
    ((280, 346), (490, 384), False), (None, (690, 402), True),
])
def test_ice_only_turns_once_and_never_casts_an_unconfirmed_scroll(feet, boss, turn):
    plan = Strategy('罡体秘境')
    plan.decide(Scene(player=(292, 346)), .42)
    scene = Scene(player=feet, enemy=boss)
    first = plan.decide(scene, 1.78)
    assert (first.reason == '转向结界再开秘卷') is turn
    assert '特殊秘卷' not in first.keys
    following = plan.decide(scene, 2.2)
    assert following.keys and '特殊秘卷' not in following.keys


@pytest.mark.parametrize('scroll,barrier,retry', [
    (True, (455, 400), True), (False, (455, 400), False), (True, None, False),
])
def test_ice_only_uses_the_shorter_scroll_retry_with_both_icons(scroll, barrier, retry):
    plan = Strategy('罡体秘境')
    held = Scene(scroll=True, barrier=(455, 400))
    assert plan.decide(held, 25).keys == ('特殊秘卷',)
    assert plan.decide(held, 26).keys != ('特殊秘卷',)
    command = plan.decide(Scene(scroll=scroll, barrier=barrier), 26.4)
    assert (command.keys == ('特殊秘卷',)) is retry


@pytest.mark.parametrize('start,drop,feet,barrier,enemy,side', [
    ((363, 405), (263, 400), (289, 405), (487, 401), None, 1),
    ((471, 405), (704, 400), (700, 400), (464, 401), None, -1),
    ((522, 405), (691, 405), (687, 405), None, (382, 392), -1),
    ((503, 404), (247, 400), (280, 404), (486, 401), (125, 411), 1),
])
def test_ice_faces_the_barrier_or_boss_after_picking_up_another_scroll(start, drop, feet, barrier, enemy, side):
    plan = Strategy('罡体秘境')
    assert plan.decide(Scene(player=start, pickup=drop), 25).move[:2] == (-side, 0)
    held = Scene(player=feet, scroll=True, barrier=barrier, enemy=enemy)
    turn = plan.decide(held, 26.3)
    assert turn.move == (side, 0, 145) and not turn.keys
    assert plan.decide(held, 26.7).keys == ('特殊秘卷',)
    assert '特殊秘卷' not in plan.decide(held, 27).keys


@pytest.mark.parametrize('wall,hit,expected', [(461, True, 520), (461, False, 145), (530, True, 145)])
def test_ice_holds_the_turn_longer_only_if_hit_on_the_way_to_a_distant_scroll(wall, hit, expected):
    plan = Strategy('罡体秘境')
    for t in (6, 7):
        plan.decide(Scene(hp=91), t)
    pickup = Scene(player=(510, 439), pickup=(700, 400), hp=91)
    assert plan.decide(pickup, 9).move[0] == 1
    plan.decide(Scene(hp=91), 10)
    held = Scene(player=(686, 439), barrier=(wall, 400), hp=90 if hit else 91, scroll=True)
    assert plan.decide(held, 10.66).move == (-1, 0, expected)
    assert plan.decide(held, 11.55).keys == ('特殊秘卷',)


def test_ice_late_pickup_turns_on_recent_arrow_but_rechecks_scroll_after_turning():
    plan = Strategy('罡体秘境')
    assert plan.decide(Scene(player=(518, 400), pickup=(263, 400)), 179.44).move[0] == -1
    # 地上的卷轴被普攻挡住时仍没捡到，箭头和秘卷图标也会交替闪烁。
    plan.decide(Scene(player=(349, 405), pickup=(264, 401), arrow=1), 180.67)
    assert plan.decide(Scene(arrow=1), 180.97).move is None
    assert plan.decide(Scene(), 181.11).move is None
    turn = plan.decide(Scene(player=(269, 405), scroll=True), 181.25)
    assert turn.move == (1, 0, 145) and not turn.keys
    assert '特殊秘卷' not in plan.decide(Scene(player=(276, 405)), 181.62).keys


@pytest.mark.parametrize('feet,barrier,arrow,delay', [
    (None, (486, 401), None, 1),
    ((280, 404), (164, 400), None, 1),
    ((280, 404), (359, 400), 1, 1),
    ((280, 404), (486, 285), 1, 1),
    ((280, 404), (486, 401), None, 2.2),
    ((280, 404), None, None, 1),
    ((280, 404), None, -1, 1),
])
def test_ice_does_not_turn_again_without_a_fresh_opposite_target(feet, barrier, arrow, delay):
    plan = Strategy('罡体秘境')
    plan.decide(Scene(arrow=1), 39.88)
    assert plan.decide(Scene(player=(503, 404), pickup=(247, 400)), 40).move[0] == -1
    held = Scene(player=feet, barrier=barrier, arrow=arrow, scroll=True)
    assert plan.decide(held, 40+delay).keys == ('特殊秘卷',)


def test_ice_does_not_turn_back_to_an_expired_offscreen_arrow():
    plan = Strategy('罡体秘境')
    plan.decide(Scene(player=(503, 404), pickup=(247, 400)), 40)
    plan.decide(Scene(arrow=1), 41)
    assert plan.decide(Scene(player=(280, 404), scroll=True), 41.71).keys == ('特殊秘卷',)


def test_ice_prefers_substitution_over_turning_after_scroll_pickup():
    plan = Strategy('罡体秘境')
    for t in (38, 39):
        plan.decide(Scene(hp=65), t)
    pickup = Scene(player=(471, 405), pickup=(704, 400), hp=65)
    assert plan.decide(pickup, 40).move[0] == 1
    hit = Scene(player=(700, 400), barrier=(464, 401), hp=60, substitute=True, scroll=True)
    assert plan.decide(hit, 41.34).keys == ('替身',)
    assert not plan.decide(hit, 41.5).move
    after = Scene(player=(694, 399), barrier=(460, 401), hp=60, scroll=True)
    assert plan.decide(after, 41.87).keys == ('特殊秘卷',)


def test_ice_does_not_turn_for_a_blocked_retry_or_an_earlier_pickup():
    plan = Strategy('罡体秘境')
    plan.decide(Scene(player=(471, 405), pickup=(704, 400)), 40)
    assert plan.decide(Scene(player=(700, 400), scroll=True), 40.6).keys == ('特殊秘卷',)
    barrier = Scene(player=(700, 400), barrier=(464, 401), scroll=True)
    assert plan.decide(barrier, 41.9).keys == ('特殊秘卷',)


def test_ice_uses_ultimate_at_barrier_and_substitutes_on_a_series_of_small_hits():
    plan = Strategy('罡体秘境')
    def at_barrier(hp):
        return Scene(player=(335, 390), barrier=(461, 400), hp=hp, substitute=True)
    for t in (106, 107, 108):
        assert '大招' in plan.decide(at_barrier(36), t).keys
    assert plan.decide(at_barrier(34), 109).keys == ('替身',)
    assert plan.decide(at_barrier(32), 110).keys != ('替身',)
    assert plan.decide(Scene(hp=30, substitute=True), 114).keys != ('替身',)


@pytest.mark.parametrize('before,after,gap,ready,escape', [
    (5, 4, 3, True, True),   # 下一段伤害可能直接清空血条。
    (6, 5, 3, True, True),
    (7, 6, 3, True, False),  # 常规血量仍要求两点伤害。
    (5, 4, 2, True, False),  # 首领仍在掉血，继续连招。
    (5, 5, 3, True, False),
    (5, 4, 3, False, False),
])
def test_ice_tries_substitution_on_a_last_small_hit_when_damage_stalls(before, after, gap, ready, escape):
    plan = Strategy('罡体秘境')
    for t in (72, 72.4, 72.6, 72.8):
        plan.decide(Scene(hp=before), t)
    plan.progress_at = 73 - gap
    cmd = plan.decide(Scene(hp=after, substitute=ready), 73)
    assert (cmd.keys == ('替身',)) is escape
    if escape:
        assert plan.decide(Scene(hp=after-1, substitute=True), 73.9).keys != ('替身',)


def test_ice_ignores_a_small_drop_after_the_health_bar_was_hidden():
    plan = Strategy('罡体秘境')
    for t in (70, 70.2, 70.4, 70.6):
        plan.decide(Scene(hp=5), t)
    plan.decide(Scene(), 71.6)
    assert plan.decide(Scene(hp=4, substitute=True), 72).keys != ('替身',)


@pytest.mark.parametrize('hp,loss,escape', [(70, 3, True), (19, 2, True), (61, 2, False), (16, 1, False)])
def test_ice_can_escape_a_combo_after_the_barrier_disappears(hp, loss, escape):
    plan = Strategy('罡体秘境')
    for t in (70, 71, 72):
        plan.decide(Scene(hp=hp, substitute=True), t)
    cmd = plan.decide(Scene(hp=hp-loss, substitute=True), 73)
    assert (cmd.keys == ('替身',)) is escape
    assert plan.decide(Scene(hp=hp-loss-4), 74).keys != ('替身',)


def test_ice_accumulates_small_hits_and_dodges_instead_of_running_into_attackers():
    plan = Strategy('罡体秘境')
    for t, hp in [(0, 45), (.3, 45), (.6, 45), (1.1, 44), (2.1, 42), (2.4, 41)]:
        plan.decide(Scene(hp=hp), t)
    target = dict(player=(249, 318), enemy=(646, 320))
    cmd = plan.decide(Scene(hp=40, **target), 2.7)
    assert cmd.move and cmd.move[:2] == (0, 1)
    assert '连击' in cmd.reason
    assert not plan.decide(Scene(hp=39, **target), 3).move


def test_ice_prefers_an_available_substitute_when_many_small_hits_add_up():
    plan = Strategy('罡体秘境')
    for i, hp in enumerate((81, 81, 81, 79, 78, 77)):
        plan.decide(Scene(hp=hp, substitute=True), 32 + i*.3)
    assert plan.decide(Scene(hp=76, substitute=True), 33.8).keys == ('替身',)
    assert plan.decide(Scene(hp=74, substitute=True), 34.1).keys != ('替身',)


def test_ice_waits_for_substitution_before_chasing_from_the_new_position():
    plan = Strategy('罡体秘境')
    for t in (84, 84.3, 84.6):
        plan.decide(Scene(hp=51), t)
    assert plan.decide(Scene(hp=47, substitute=True), 85.6).keys == ('替身',)
    before = Scene(hp=47, substitute=True, player=(133, 354), enemy=(428, 362))
    assert not plan.decide(before, 85.77).move
    after = Scene(hp=47, player=(566, 360), enemy=(230, 362))
    assert plan.decide(after, 85.98).move[0] == -1


@pytest.mark.parametrize('available,hp,expected', [(True, 46, True), (False, 46, False), (True, 51, False)])
def test_ice_only_retries_a_blocked_substitute_on_fresh_damage(available, hp, expected):
    plan = Strategy('罡体秘境')
    for t in (80, 80.3, 80.6):
        plan.decide(Scene(hp=56), t)
    assert plan.decide(Scene(hp=53, substitute=True), 81.8).keys == ('替身',)
    assert plan.decide(Scene(hp=51, substitute=True), 82.8).keys != ('替身',)
    plan.decide(Scene(hp=51, substitute=True), 83)
    command = plan.decide(Scene(hp=hp, substitute=available), 83.8)
    assert (command.keys == ('替身',)) is expected


@pytest.mark.parametrize('x,y,feet,near', [
    (104, 176, 289, True),   # 左侧冰墙被伤害统计遮了一角，人物就在它身边
    (104, 176, 470, False),  # 还没到攻击距离
    (104, 176, None, False),
    (104, 201, 289, False),  # 不在同一排
    (150, 176, 289, False),  # 两个上缘距离不符
])
def test_ice_favors_a_confirmed_nearby_barrier(x, y, feet, near):
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[y:y+68, x+32:x+170] = PATCHES['barrier'][:, 32:]
    screen[176:244, 600:770] = PATCHES['barrier']
    if feet:
        cv2.ellipse(screen, (feet, 403), (52, 17), 0, 0, 360, (245, 221, 35), 7)
    scene = observe(screen, blank(), '罡体秘境')
    if near:
        assert abs(scene.barrier[0]-190) < 10
        assert Strategy('罡体秘境').decide(scene, 8).move == (-1, 0, 150)
    else:
        assert scene.barrier == (686, 400)


def test_ice_keeps_both_walls_when_the_player_is_hidden():
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[176:244, 136:274] = PATCHES['barrier'][:, 32:]
    screen[176:244, 600:770] = PATCHES['barrier']
    scene = observe(screen, blank(), '罡体秘境')
    assert scene.player is None and scene.barrier == (686, 400)
    assert scene.other_barrier == pytest.approx((190, 400), abs=10)
    screen[:, :300] = 0
    assert observe(screen, blank(), '罡体秘境').other_barrier is None


@pytest.mark.parametrize('side', [-1, 1])
def test_ice_keeps_the_near_wall_if_it_is_still_visible_as_the_feet_disappear(side):
    plan = Strategy('罡体秘境')
    near, far = (480+side*245, 400), (480-side*251, 400)
    plan.facing = side
    assert not plan.decide(Scene(player=(480+side*184, 401), barrier=near), 12).move
    cmd = plan.decide(Scene(barrier=far, other_barrier=near), 12.2)
    assert not cmd.move and '普攻' in cmd.keys


@pytest.mark.parametrize('side', [-1, 1])
@pytest.mark.parametrize('feet,step', [
    (578, 386),  # 画面移动，刚才的目标稍远了，仍然是近墙
    (520, 502),
    (519, 504),  # 同距时选画面中更清楚的一座
    (492, 450),
])
def test_ice_uses_closer_confirmed_wall_during_camera_pan(side, feet, step):
    def point(x):
        return (480 + (x-480)*side, 400)

    plan = Strategy('罡体秘境')
    plan.last_position, plan.position_at = point(feet), 12
    plan.ice_at_feet = point(728)
    cmd = plan.decide(Scene(barrier=point(267), other_barrier=point(771)), 12.3)
    assert cmd.move == (side if feet > 519 else -side, 0, step)


@pytest.mark.parametrize('prior,second,age,escape', [
    (None, 775, .2, False), (775, None, .2, False), (660, 775, .2, False),
    (775, 775, 1.5, False), (775, 775, .2, True),
])
def test_ice_cannot_reuse_a_wall_after_losing_the_position_or_the_target(prior, second, age, escape):
    plan = Strategy('罡体秘境')
    plan.last_position, plan.position_at = (690, 400), 12
    plan.ice_at_feet = (prior, 400) if prior else None
    if escape:
        plan.last_escape = 12.1
    cmd = plan.decide(Scene(barrier=(279, 400), other_barrier=(second, 400) if second else None), 12+age)
    assert cmd.move and cmd.move[0] == -1


@pytest.mark.parametrize('feet', [(692, 422), (688, 402)])
def test_ice_keeps_a_complete_pale_ring_in_front_of_the_right_wall(feet):
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, feet, (43, 16), 0, 0, 360, (96, 154, 252), 7)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    screen[176:244, 192:362] = PATCHES['barrier']
    screen[176:217, 688:754] = PATCHES['barrier'][:41, :66]
    scene = observe(screen, blank(), '罡体秘境')
    assert scene.player == pytest.approx(feet, abs=4)
    assert scene.barrier == (774, 400)


@pytest.mark.parametrize('feet', [(218, 430), (206, 430), (153, 428)])
def test_ice_keeps_feet_when_the_second_wall_is_on_the_left(feet):
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[176:244, 136:274] = PATCHES['barrier'][:, 32:]
    screen[176:244, 600:770] = PATCHES['barrier']
    cv2.ellipse(screen, feet, (52, 17), 0, 0, 360, (245, 221, 35), 7)
    scene = observe(screen, blank(), '罡体秘境')
    assert scene.player == pytest.approx(feet, abs=6)
    assert scene.barrier == pytest.approx((190, 400), abs=10)


@pytest.mark.parametrize('player', [True, False])
def test_ice_rejects_dim_background_after_the_left_wall_breaks(player):
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[176:244, 136:274] = PATCHES['barrier'][:, 32:] // 2
    screen[176:244, 600:770] = PATCHES['barrier']
    if player:
        cv2.ellipse(screen, (218, 430), (52, 17), 0, 0, 360, (245, 221, 35), 7)
    scene = observe(screen, blank(), '罡体秘境')
    assert scene.barrier == (686, 400) and scene.other_barrier is None
    assert bool(scene.player) is player


@pytest.mark.parametrize('x,y', [(796, 408), (782, 415), (810, 402)])
def test_ice_ignores_the_second_base_when_finding_feet(x, y):
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[176:244, 214:384] = PATCHES['barrier']
    screen[176:217, 710:776] = PATCHES['barrier'][:41, :66]
    cv2.ellipse(screen, (x, y), (52, 17), 0, 0, 360, (245, 221, 35), 7)
    scene = observe(screen, blank(), '罡体秘境')
    assert scene.player is None and scene.other_barrier == (796, 400)
    cv2.ellipse(screen, (525, 390), (49, 15), 0, 0, 360, (245, 221, 35), 6)
    scene = observe(screen, blank(), '罡体秘境')
    assert scene.player == pytest.approx((525, 390), abs=6)


@pytest.mark.parametrize('feet,wall,top,width,expected', [
    (694, 796, 176, 66, 796),  # 右边问号挡住半个上缘
    (719, 796, 176, 66, 796),
    (690, 853, 176, 66, 357),  # 右墙仍在攻击距离外
    (732, 853, 176, 66, 853),
    (696, 796, 178, 66, 796),
    (696, 796, 173, 66, 300),
    (696, 796, 181, 66, 300),  # 两座不在同一排
    (696, 796, 176, 32, 300),  # 只露细边
    (611, 708, 176, 66, 212),  # 不在问号键下方
])
def test_ice_confirms_the_near_wall_behind_help(feet, wall, top, width, expected):
    screen = np.zeros((540, 960, 3), np.uint8)
    left = wall - 496 - 86
    screen[176:244, left:left+170] = PATCHES['barrier']
    screen[top:top+41, wall-86:wall-86+width] = PATCHES['barrier'][:41, :width]
    cv2.ellipse(screen, (feet, 418), (52, 17), 0, 0, 360, (245, 221, 35), 7)
    scene = observe(screen, blank(), '罡体秘境')
    assert scene.player and scene.barrier == (expected, 400)


def _partial_right_wall(center=825, shift=0, body=True, feet=(696, 400)):
    screen = np.zeros((540, 960, 3), np.uint8)
    # 只剩左上角和一截墙身，问号、伤害数字挡住其余部分。
    screen[176+shift:217+shift, center-86:center-20] = PATCHES['barrier'][:41, :66]
    if body:
        screen[219+shift:268+shift, center-48:center+2] = (245, 208, 133)
    if feet:
        cv2.ellipse(screen, feet, (52, 17), 0, 0, 360, (245, 221, 35), 7)
    return screen


@pytest.mark.parametrize('wall, shift, feet, body, near', [
    (825, 0, (696, 400), True, True),
    (796, -2, (695, 418), True, True),
    (853, 2, (731, 410), True, True),
    (825, 0, (696, 400), False, False),   # 只露一个角
    (825, 0, None, True, False),
    (825, 0, (645, 410), True, False),   # 超出原地攻击距离
    (825, 0, (794, 406), True, False),   # 贴着底座，容易把墙当作脚环
    (825, 0, (690, 333), True, False),
    (825, 8, (690, 410), True, False),
    (735, 0, (650, 418), True, False),
])
def test_ice_near_wall_needs_both_body_and_corner_in_reach(wall, shift, feet, body, near):
    screen = _partial_right_wall(wall, shift, body, feet)
    seen = observe(screen, blank(), '罡体秘境')
    assert seen.near_right_wall is near
    assert seen.barrier is None and not seen.other_barrier


def test_blue_patch_without_a_corner_is_not_a_near_wall():
    screen = _partial_right_wall()
    screen[176:218] = 0
    assert not observe(screen, blank(), '罡体秘境').near_right_wall


def test_near_wall_is_not_used_in_another_realm():
    assert not observe(_partial_right_wall(), blank(), '水牢秘境').near_right_wall


@pytest.mark.parametrize('enemy, facing, elapsed, step', [
    ((614, 414), 1, 4.09, (1, 0, 150)),        # 原本会背向身旁的冰墙
    ((306, 342), -1, 5.61, (1, 0, 150)),
    ((614, 414), 1, 4, (-1, 0, 138)),
    ((614, 414), 1, 1.8, None),         # 首领仍在掉血
    ((570, 388), -1, 5.64, None),        # 已经朝左，保留本来要放的技能
    ((540, 328), 1, 8.69, (0, -1, 492)),  # 只对行，没有往左
    ((904, 410), -1, 6, (1, 0, 354)),   # 右侧目标仍按原距离追击
    (None, 1, 2.9, (1, 0, 150)),
    (None, -1, 3.1, (1, 0, 150)),
])
def test_ice_keeps_the_wall_on_its_right_when_left_chase_would_lose_it(enemy, facing, elapsed, step):
    plan = Strategy('罡体秘境')
    plan.facing = facing
    plan.progress_at = 60-elapsed
    scene = Scene(player=(696, 400), enemy=enemy, near_right_wall=True)
    action = plan.decide(scene, 60)
    assert action.move == step
    if not step:
        assert '普攻' in action.keys


def test_ice_new_scene_clears_the_right_wall_hint():
    plan = Strategy('罡体秘境')
    plan.progress_at = 50
    assert plan.decide(Scene(player=(696, 400), near_right_wall=True), 60).move == (1, 0, 150)
    assert plan.decide(Scene(player=(696, 400)), 65.15).move == (-1, 0, 760)


def test_ice_near_wall_does_not_shorten_scroll_cooldown_or_avoid_substitution():
    plan = Strategy('罡体秘境')
    situation = dict(player=(696, 400), near_right_wall=True, scroll=True, substitute=True)
    for i in range(3):
        action = plan.decide(Scene(**situation, hp=52), 60+i)
        assert ('特殊秘卷' in action.keys) is (i == 0)
    assert plan.decide(Scene(**situation, hp=49), 63.5).keys == ('替身',)


def test_ice_near_wall_does_not_lower_the_substitution_threshold():
    plan = Strategy('罡体秘境')
    for i in range(3):
        plan.decide(Scene(hp=40), 50+i)
    scene = Scene(player=(696, 400), hp=38, near_right_wall=True, substitute=True)
    assert '替身' not in plan.decide(scene, 53).keys


def test_ice_corner_visible_inside_a_full_wall_does_not_count_twice():
    screen = _partial_right_wall()
    screen[176:244, 739:909] = PATCHES['barrier']
    scene = observe(screen, blank(), '罡体秘境')
    assert scene.barrier == (825, 400) and not scene.near_right_wall


def test_ice_cannot_target_a_corner_without_a_clear_wall():
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[176:217, 710:776] = PATCHES['barrier'][:41, :66]
    cv2.ellipse(screen, (695, 418), (52, 17), 0, 0, 360, (245, 221, 35), 7)
    scene = observe(screen, blank(), '罡体秘境')
    assert scene.player and scene.barrier is None and scene.other_barrier is None


@pytest.mark.parametrize('x,y,facing,move', [
    (705, 400, 1, None), (797, 400, 1, (1, 0, 150)), (797, 400, -1, (1, 0, 150)), (534, 400, 1, (-1, 0, 150)),
    (533, 400, 1, (-1, 0, 760)), (796, 371, 1, (-1, 0, 760)),
])
def test_ice_can_hit_a_visible_wall_before_a_blind_step(x, y, facing, move):
    plan = Strategy('罡体秘境')
    plan.facing, plan.progress_at = facing, 93.75
    cmd = plan.decide(Scene(player=(694, 418), barrier=(x, y)), 96)
    assert cmd.move == move
    if not move:
        assert '普攻' in cmd.keys


@pytest.mark.parametrize('cue', [dict(arrow=-1), dict(enemy=(884, 410))])
def test_ice_does_not_ignore_an_arrow_or_visible_boss_for_a_corner(cue):
    plan = Strategy('罡体秘境')
    plan.progress_at = 93.75
    cmd = plan.decide(Scene(player=(694, 418), barrier=(796, 400), **cue), 96)
    assert cmd.move and cmd.move[0] == (-1 if 'arrow' in cue else 1)


@pytest.mark.parametrize('age,attack,escaped,near,wait', [
    (1.34, True, False, 792, True), (.34, True, False, 792, True),
    (.34, False, False, 792, False), (.34, True, True, 792, False),
    (.34, True, False, 719, False), (.34, True, False, 460, False), (.34, True, False, None, False),
    (1.5, True, False, 792, False),
])
def test_ice_rechecks_a_distant_wall_after_losing_both_feet_and_wall(age, attack, escaped, near, wait):
    plan = Strategy('罡体秘境')
    plan.last_position, plan.position_at = (782, 415), 12
    plan.ice_at_feet = (near, 400) if near else None
    if attack:
        plan.last_attack = 12
    if escaped:
        plan.last_escape = 12.1
    cmd = plan.decide(Scene(barrier=(290, 400)), 12+age)
    if wait:
        assert not cmd.move and '普攻' in cmd.keys
    else:
        assert cmd.move and cmd.move[0] == -1


@pytest.mark.parametrize('attack,escape,clear,close', [
    (True, False, True, True), (True, False, False, False),
    (False, False, True, False), (True, True, True, False),
])
def test_ice_rechecks_when_the_near_wall_reappears_as_the_feet_vanish(attack, escape, clear, close):
    plan = Strategy('罡体秘境')
    plan.last_position, plan.position_at = (772, 407), 12
    plan.ice_at_feet = (279, 400)
    if attack:
        plan.last_attack = 12
    if escape:
        plan.last_escape = 12.2
    scene = Scene(barrier=(280, 400), other_barrier=(775, 400) if clear else None)
    cmd = plan.decide(scene, 12.32)
    if close:
        assert not cmd.move and '普攻' in cmd.keys
    else:
        assert cmd.move and cmd.move[0] == -1


def test_ice_holds_a_near_attack_until_the_wall_comes_back_into_view():
    plan = Strategy('罡体秘境')
    assert not plan.decide(Scene(player=(782, 415), barrier=(793, 400)), 97.77).move
    assert not plan.decide(Scene(barrier=(290, 400), other_barrier=(773, 399)), 98.97).move
    assert not plan.decide(Scene(barrier=(290, 400)), 99.11).move
    assert plan.decide(Scene(player=(694, 416), barrier=(290, 401)), 99.52).move == (-1, 0, 808)


@pytest.mark.parametrize('cue', [dict(), dict(arrow=1), dict(enemy=(462, 396))])
def test_ice_chases_the_remaining_wall_when_the_left_wall_breaks(cue):
    plan = Strategy('罡体秘境')
    plan.facing = -1
    assert not plan.decide(Scene(player=(260, 408), barrier=(181, 400)), 30).move
    assert plan.decide(Scene(barrier=(676, 400), **cue), 30.15).move == (1, 0, 832)


@pytest.mark.parametrize('cue', [dict(arrow=-1), dict(enemy=(470, 395))])
def test_ice_recheck_never_blocks_new_direction_evidence(cue):
    plan = Strategy('罡体秘境')
    assert not plan.decide(Scene(player=(782, 415), barrier=(793, 400)), 30).move
    assert plan.decide(Scene(barrier=(290, 400), **cue), 30.15).move == (-1, 0, 880)


def test_ice_can_also_prefer_the_right_barrier_but_needs_one_clear_match():
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[176:244, 632:770] = PATCHES['barrier'][:, 32:]
    cv2.ellipse(screen, (571, 403), (52, 17), 0, 0, 360, (245, 221, 35), 7)
    assert observe(screen, blank(), '罡体秘境').barrier is None
    screen[176:244, 104:274] = PATCHES['barrier']
    assert abs(observe(screen, blank(), '罡体秘境').barrier[0]-686) < 10


@pytest.mark.parametrize('x,y,visible', [(880, 176, True), (898, 176, True), (905, 176, False),
                                          (898, 185, False), (898, 155, False)])
def test_ice_right_edge_alone_only_guides_a_blind_search(x, y, visible):
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[y:y+68, x:] = PATCHES['barrier'][:, :960-x]
    cv2.ellipse(screen, (626, 400), (48, 15), 0, 0, 360, (245, 221, 35), 7)
    scene = observe(screen, blank(), '罡体秘境')
    assert scene.player and scene.barrier is None
    assert scene.right_barrier == visible
    plan = Strategy('罡体秘境')
    plan.progress_at = 53
    assert not plan.decide(scene, 54).move
    assert plan.decide(scene, 55.3).move == (1 if visible else -1, 0, 760)


@pytest.mark.parametrize('foot,top,visible', [
    (262, 176, True), (None, 176, False), (699, 176, False), (262, 187, False),
])
def test_ice_corner_behind_help_button_needs_feet_on_the_left(foot, top, visible):
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[top:top+68, 767:829] = PATCHES['barrier'][:, :62]
    if foot is not None:
        cv2.ellipse(screen, (foot, 360), (48, 15), 0, 0, 360, (245, 221, 35), 7)
    scene = observe(screen, blank(), '罡体秘境')
    assert scene.barrier is None and scene.right_barrier == visible
    plan = Strategy('罡体秘境')
    plan.progress_at = 32.8
    assert plan.decide(scene, 34.84).keys
    assert plan.decide(Scene(), 35.12).move == (1 if visible else -1, 0, 760)


@pytest.mark.parametrize('width,y,body,visible', [
    (46, 176, True, True), (42, 176, True, True), (34, 176, True, False),
    (46, 176, False, False), (46, 195, True, False),
])
def test_left_edge_requires_both_ice_cap_and_body(width, y, body, visible):
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[y:y+68, :width] = PATCHES['barrier'][:, -width:]
    if body:
        screen[280:398, :22] = (245, 221, 137)
    scene = observe(screen, blank(), '罡体秘境')
    assert scene.left_barrier == visible
    assert not (scene.barrier or scene.right_barrier or scene.player)
    assert not observe(screen, blank(), '落岩秘境').left_barrier


@pytest.mark.parametrize('recent,at,direction', [
    (Scene(), 29, -1), (Scene(player=(360, 400)), 29, 1),
    (Scene(barrier=(461, 400)), 29, 1), (Scene(barrier=(461, 400)), 27, -1),
])
def test_left_edge_guides_only_blind_search_after_losing_feet_and_center_wall(recent, at, direction):
    plan = Strategy('罡体秘境')
    plan.progress_at = at - .1
    assert plan.decide(recent, at).keys
    plan.explore = 1
    plan.progress_at = 27
    assert plan.decide(Scene(left_barrier=True), 30).move == (direction, 0, 760)


@pytest.mark.parametrize('x,wall,edge,blind,expected', [
    (57, None, True, -1, (1, 0, 760)),     # 左墙边被击飞，只见过右侧冰墙边沿
    (390, 476, False, -1, (1, 0, 150)),    # 暴击数字盖住了相邻结界
    (914, 467, False, 1, (-1, 0, 760)),
    (390, 410, False, -1, (-1, 0, 760)),   # 距离不足以判断朝向
    (390, 476, False, 1, (1, 0, 760)),     # 原方向正确时保持原来的搜索
])
def test_ice_remembers_recent_feet_and_wall_when_both_are_obscured(x, wall, edge, blind, expected):
    plan = Strategy('罡体秘境')
    plan.progress_at = 32.8
    plan.explore = int(blind > 0)
    assert plan.decide(Scene(player=(x, 410)), 34.55).keys
    assert plan.decide(Scene(barrier=(wall, 400) if wall else None, right_barrier=edge), 34.92).keys
    assert plan.decide(Scene(), 35.12).move == expected


@pytest.mark.parametrize('feet,wall,escape,current', [
    (33.7, 34.9, 0, Scene()), (34.9, 33.7, 0, Scene()),
    (34.4, 34.9, 34.6, Scene()), (34.9, 34.4, 34.6, Scene()),
    (34.4, 34.9, 0, Scene(arrow=-1)), (34.4, 34.9, 0, Scene(player=(723, 399))),
])
def test_ice_drops_old_wall_direction_after_escape_timeout_or_new_evidence(feet, wall, escape, current):
    plan = Strategy('罡体秘境')
    plan.progress_at = 32.8
    for t, frame in sorted([(feet, Scene(player=(57, 410))), (wall, Scene(right_barrier=True))]):
        plan.decide(frame, t)
    plan.last_escape = escape
    assert plan.decide(current, 35.12).move == (-1, 0, 760)


@pytest.mark.parametrize('missing', [None, 'belt', 'shirt', 'collar', 'glow', 'rim'])
def test_ice_boss_by_the_skill_buttons_requires_clothing_and_both_foot_colors(missing):
    from naruto_daily.secret_realm.vision import _ice_boss_at_skills
    hsv = np.zeros((540, 960, 3), np.uint8)
    parts = {
        'belt': (hsv[287:307, 791:821], (0, 12, 217)),
        'shirt': (hsv[260:279, 792:820], (120, 78, 73)),
        'collar': (hsv[234:251, 776:805], (57, 156, 115)),
        'glow': (hsv[374:388, 794:824], (25, 130, 238)),
        'rim': (hsv[387:396, 784:811], (5, 148, 213)),
    }
    for name, (region, color) in parts.items():
        if name != missing:
            region[:] = color
    assert _ice_boss_at_skills(hsv) == (None if missing else (806, 381))
