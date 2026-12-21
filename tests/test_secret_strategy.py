"""秘境公共界面识别和多张地图共用的出招规则。"""
import cv2
import numpy as np
import pytest

from naruto_daily.secret_realm.hud import (
    REALMS, boss_bars, can_close_victory, realm_title, victory_animation, waiting_for_result,
)
from naruto_daily.secret_realm.strategy import Strategy
from naruto_daily.secret_realm.vision import Scene, _player_hp, _ring, observe
from secret_frames import PATCHES, blank


@pytest.mark.parametrize('name', REALMS)
def test_independent_title_crops(name):
    top = blank()
    assert realm_title(top) is None
    top[:45, 420:540] = PATCHES[name + '秘境']
    assert realm_title(top) == name + '秘境'
    top[:45] = 0
    assert realm_title(top) is None


def test_waiting_for_result_is_not_victory():
    gray = blank()
    gray[105:149, 250:695] = cv2.cvtColor(PATCHES['pending'], cv2.COLOR_BGR2GRAY)
    assert waiting_for_result(gray) and not victory_animation(gray)


def test_victory_alone_does_not_authorize_dismissal():
    gray = blank()
    gray[78:273, 320:650] = PATCHES['win']
    assert victory_animation(gray) and not can_close_victory(gray)
    gray[478:, 340:625] = PATCHES['dismiss']
    assert can_close_victory(gray)
    gray[:400] = 0
    assert not can_close_victory(gray)


@pytest.mark.parametrize('scale,center', [
    (.175, (482, 253)), (.26, (482, 246)), (.35, (483, 237)), (.4, (483, 232)),
    (.7, (486, 209)), (1., (488, 176)), (1.07, (489, 169)), (1.10, (489, 167)),
])
def test_victory_animation_stays_on_its_enlargement_path(scale, center):
    from naruto_daily.secret_realm.hud import _templates

    word = cv2.resize(_templates()['victory'], None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    h, w = word.shape
    x, y = center[0]-w//2, center[1]-h//2
    gray = blank()
    gray[y:y+h, x:x+w] = word
    assert victory_animation(gray)


def test_small_victory_shape_at_lightning_intersection_does_not_end_combat():
    from naruto_daily.secret_realm.hud import _templates

    # 雷霆中闪电交汇点 (511, 207) 能匹配缩小到 20% 的胜利字样，却不在其放大路径上。
    gray = blank()
    gray[195:219, 490:533] = cv2.resize(_templates()['victory'], (43, 24), interpolation=cv2.INTER_AREA)
    assert not victory_animation(gray)


def test_small_flash_left_of_victory_path_does_not_end_combat():
    from naruto_daily.secret_realm.hud import _templates

    # 雷霆第 1269 局，砂像与雷针交叠，小字匹配点比放大路径偏左 8 像素。
    gray = blank()
    gray[247:268, 455:493] = cv2.resize(_templates()['victory'], (38, 21), interpolation=cv2.INTER_AREA)
    assert not victory_animation(gray)


@pytest.mark.parametrize('bars', [1, 2, 12])
def test_victory_flash_with_boss_bars(bars):
    from naruto_daily.secret_realm.hud import _templates

    gray = blank()
    gray[243:264, 463:501] = cv2.resize(_templates()['victory'], (38, 21), interpolation=cv2.INTER_AREA)
    gray[462:535, 120:218] = PATCHES['bar'+str(bars)]
    assert victory_animation(gray) == (bars == 1)


@pytest.mark.parametrize('n', [1, 2, 6, 10, 12, 13])
def test_bars_are_read_only_from_the_bottom(n):
    gray = blank()
    gray[5:78, 730:828] = PATCHES['bar13']
    assert boss_bars(gray) is None
    gray[462:535, 120:218] = PATCHES['bar'+str(n)]
    assert boss_bars(gray) == n


@pytest.mark.parametrize('background, expected', [
    ((92, 81, 151), 50), ((49, 142, 101), 50), ((90, 4, 163), None),
    ((30, 100, 164), None), ((85, 121, 231), None),
])
def test_last_boss_bar_accepts_ice_and_grass_but_not_hit_flash(background, expected):
    from naruto_daily.secret_realm.vision import _bar_percent

    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[499:502, 184:367] = background
    hsv[499:502, 367:550] = (21, 228, 255)
    assert _bar_percent(hsv, 1) == expected
    # 既不能把其他管的底色当作最后一管，也不靠地面颜色推断已经打空。
    assert _bar_percent(hsv, 2) is None
    hsv[499:502, 367:550] = background
    assert _bar_percent(hsv, 1) is None


@pytest.mark.parametrize('named', [False, True])
def test_rock_and_poison_detect_four_gold_cells_regardless_of_name(named):
    from naruto_daily.secret_realm.hud import _templates

    gray = blank()
    if named:
        gray[12:27, 63:116] = _templates()['pain_tendo']
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[38:48, 52:82] = (15, 186, 244)
    for realm in ('毒风秘境', '落岩秘境'):
        assert not observe(screen, gray, realm).ultimate_ready
    screen[38:48, 82:92] = (15, 186, 244)
    for realm in ('毒风秘境', '落岩秘境'):
        assert observe(screen, gray, realm).ultimate_ready
    for realm in ('水牢秘境', '罡体秘境'):
        assert not observe(screen, gray, realm).ultimate_ready


@pytest.mark.parametrize('button, light, dark, casting', [
    ((104, 104, 104), True, True, True),  # 已经放出，四颗奥义点仍短暂亮着
    ((104, 104, 104), True, False, False),
    ((104, 104, 104), False, True, False),
    ((255, 255, 255), True, True, False),  # 刚攒满时按钮会闪白
    ((42, 70, 196), True, True, False),
])
def test_poison_ultimate_checks_the_button_and_title_together(button, light, dark, casting):
    screen = np.full((540, 960, 3), 112, np.uint8)
    screen[38:48, 52:92] = (15, 186, 244)
    screen[302:342, 837:877] = button
    if dark:
        screen[90:320, 169:396] = 20
    if light:
        screen[98:304, 180:385:3] = 248
    gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    scene = observe(screen, gray, '毒风秘境')
    assert scene.ultimate_ready and scene.ultimate_casting is casting
    assert not observe(screen, gray, '落岩秘境').ultimate_casting


@pytest.mark.parametrize('row,height,length,active', [
    (27, 4, 540, True), (40, 4, 540, False), (24, 12, 540, False), (27, 4, 284, False),
])
def test_poison_wall_top_is_a_long_thin_line_above_the_battle(row, height, length, active):
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[row:row+height, 140:140+length] = (182, 57, 210)
    seen = observe(screen, blank(), '毒风秘境')
    assert seen.wall is None and seen.wall_top is active
    assert not observe(screen, blank(), '阴阳秘境').wall_top


@pytest.mark.parametrize('name, state, word', [
    ('雷霆', Scene(cue='needle'), '避雷针'),
    ('水牢', Scene(trapped=True), '解控'),
    ('罡体', Scene(scroll=True), '特殊秘卷'),
    ('烈炎', Scene(danger=334, player=(340, 340)), '地火'),
    ('落岩', Scene(cue='pillars'), '石柱'),
    ('落岩', Scene(cue='statues'), '石像'),
])
def test_mechanism_before_skills(name, state, word):
    assert word in Strategy(name + '秘境').decide(state, 3).reason


@pytest.mark.parametrize('width, expected', [(78, 100), (39, 50), (31, 40), (0, None)])
def test_health_tracks_the_filled_part_of_the_player_bar(width, expected):
    hsv = np.zeros((50, 150, 3), np.uint8)
    hsv[30:34, 55:55 + width] = (8, 225, 250)
    assert _player_hp(hsv) == expected


@pytest.mark.parametrize('a,b', [(55, 124), (67, 81), (61, 133)])
def test_flash_over_hp_is_unknown_not_a_reason_to_dodge(a, b):
    hsv = np.zeros((50, 150, 3), np.uint8)
    hsv[30:34, 55:133] = (8, 225, 250)
    hsv[30:34, a:b] = (0, 0, 255)
    assert _player_hp(hsv) is None


def test_chakra_flash_touching_the_health_bar_does_not_look_like_healing():
    hsv = np.zeros((60, 220, 3), np.uint8)
    hsv[30:34, 55:59] = (8, 225, 250)
    hsv[30:34, 59:133] = (175, 150, 42)
    hsv[39:45, 55:95] = (15, 220, 240)
    assert _player_hp(hsv) == 5
    hsv[30:40, 59:96] = (15, 220, 240)
    assert _player_hp(hsv) is None


@pytest.mark.parametrize('width, glow', [(74, 4), (71, 7), (33, 4), (6, 3)])
def test_dim_fire_behind_empty_health_does_not_extend_the_bar(width, glow):
    hsv = np.zeros((54, 215, 3), np.uint8)
    hsv[30:34, 55:55 + width] = (8, 225, 250)
    hsv[30:34, 55 + width:55 + width + glow] = (11, 189, 119)
    assert _player_hp(hsv) is None


def test_dim_bar_and_short_antialiased_edge_are_still_readable():
    hsv = np.zeros((54, 215, 3), np.uint8)
    hsv[30:34, 55:94] = (8, 225, 120)
    assert _player_hp(hsv) == 50
    hsv[30:34, 55:92] = (8, 225, 248)
    assert _player_hp(hsv) == 50


@pytest.mark.parametrize('scroll, key', [(True, '特殊秘卷'), (False, '替身')])
def test_fire_glare_does_not_trigger_defense_but_a_real_hit_still_does(scroll, key):
    plan = Strategy('烈炎秘境')
    hsv = np.zeros((54, 215, 3), np.uint8)
    hsv[30:34, 55:129] = (8, 225, 250)
    for i in range(7):
        # 两帧火光之前和之后都剩 95% 生命。
        hsv[30:34, 129:133] = (9, 184, 121) if i in (3, 4) else 0
        s = Scene(hp=_player_hp(hsv), scroll=scroll, substitute=True)
        cmd = plan.decide(s, 12 + i * .15)
        assert '特殊秘卷' not in cmd.keys and '替身' not in cmd.keys
    assert plan.last_hp == 95
    hsv[30:34, 123:129] = 0
    hit = Scene(hp=_player_hp(hsv), scroll=scroll, substitute=True)
    assert plan.decide(hit, 13.1).keys == (key,)


def test_black_outline_of_ultimate_is_not_31_percent_health():
    hsv = np.zeros((60, 220, 3), np.uint8)
    hsv[30:34, 55:79] = (8, 225, 250)
    hsv[15:48, 162:186] = (0, 0, 245)
    assert _player_hp(hsv) is None
    # 同一位置若能看清暗红血槽，即便右侧有白光也应读出真实的低血量。
    hsv[30:34, 79:133] = (175, 150, 42)
    assert _player_hp(hsv) == 31


def test_bottom_edge_ring_below_the_usual_playfield_is_not_lost():
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[246:, :49] = PATCHES['bottom']
    for name in ('阴阳秘境', '雷霆秘境'):
        player = observe(screen, blank(), name).player
        assert player and 55 < player[0] < 78 and 480 < player[1] < 505


def test_only_mask_shifted_red_rows_between_the_dark_borders_of_the_boss_bar():
    from naruto_daily.secret_realm.vision import _mask_boss_bar

    hsv = np.zeros((270, 480, 3), np.uint8)
    hsv[226:, :, 2] = 200
    mask = np.zeros((270, 480), np.uint8)
    mask[238:244, 80:258] = 255
    mask[256:262, 80:258] = 255
    # 下方的血条上下都有暗边。上方的技能闪光没有。
    hsv[[255, 262], :, 2] = 60
    _mask_boss_bar(mask, hsv)
    assert np.all(mask[238:244, 80:258])
    assert not mask[256:262].any()


@pytest.mark.parametrize('row', [241, 256])
def test_shaking_boss_bar_does_not_create_a_target_or_hide_real_feet(row):
    hsv = np.zeros((270, 480, 3), np.uint8)
    hsv[row:row+6, 85:266] = (14, 205, 246)
    assert _ring(hsv, False) is None
    cv2.ellipse(hsv, (184, 214), (13, 6), 0, 0, 360, (19, 110, 238), -1)
    cv2.ellipse(hsv, (184, 214), (18, 7), 0, 0, 360, (1, 198, 244), 3)
    x, y = _ring(hsv, False)
    assert abs(x-368) <= 2 and abs(y-428) <= 2


@pytest.mark.parametrize('blue', [True, False])
@pytest.mark.parametrize('y', [118, 165, 258])
def test_ring_preserves_field_coordinates_including_the_top_edge(blue, y):
    hsv = np.zeros((270, 480, 3), np.uint8)
    if blue:
        cv2.ellipse(hsv, (180, y), (22, 8), 0, 0, 360, (95, 155, 212), 3)
    else:
        cv2.ellipse(hsv, (180, y), (13, 6), 0, 0, 360, (19, 110, 238), -1)
        cv2.ellipse(hsv, (180, y), (18, 7), 0, 0, 360, (1, 198, 244), 3)
    x, row = _ring(hsv, blue)
    assert abs(x-360) <= 2 and abs(row-2*y) <= 2


@pytest.mark.parametrize('blue,count,color', [(True, 56, (95, 155, 212)), (False, 98, (1, 198, 244))])
def test_ring_skips_filter_for_insufficient_visible_pixels(monkeypatch, blue, count, color):
    hsv = np.zeros((270, 480, 3), np.uint8)
    hsv[:110] = color
    hsv[160, 100:100+count] = color
    monkeypatch.setattr(cv2, 'filter2D', lambda *a, **kw: pytest.fail('未排除场地外像素'))
    assert _ring(hsv, blue) is None


def test_partial_ring_outside_right_controls_is_specific_to_yin_yang():
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[246:, 910:959] = PATCHES['right_edge']
    player = observe(screen, blank(), '阴阳秘境').player
    assert player and player[0] > 910 and 365 < player[1] < 395
    assert observe(screen, blank(), '雷霆秘境').player is None


def test_arrow_rejects_fire_without_a_tip_and_streaks_across_the_center():
    screen = np.zeros((540, 960, 3), np.uint8)
    patch = screen[240:300, 815:865]
    patch[24:53, 9:36] = (5, 108, 216)
    assert observe(screen, blank(), '烈炎秘境').arrow is None
    patch[32:36, 36:41] = (5, 108, 216)
    assert observe(screen, blank(), '烈炎秘境').arrow is None
    patch[:] = PATCHES['arrow']
    patch[27:41:3, 15:36] = (2, 51, 100)
    assert observe(screen, blank(), '落岩秘境').arrow is None
    patch[:] = cv2.convertScaleAbs(PATCHES['arrow'], alpha=.25)
    assert observe(screen, blank(), '落岩秘境').arrow is None


@pytest.mark.parametrize('realm', ['落岩秘境', '烈炎秘境'])
def test_an_earlier_blue_thread_does_not_override_the_ring_at_the_feet(realm):
    screen = np.zeros((540, 960, 3), np.uint8)
    cv2.line(screen, (346, 302), (431, 319), (169, 146, 74), 5)
    cv2.ellipse(screen, (271, 411), (52, 16), 0, 0, 180, (239, 204, 33), 6)
    p = observe(screen, blank(), realm).player
    assert p and abs(p[0]-271) < 8 and abs(p[1]-411) < 8


@pytest.mark.parametrize('realm', ['毒风秘境', '落岩秘境', '雷霆秘境'])
def test_enemy_search_ignores_orange_clothes_and_finds_the_other_ring(realm):
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (310, 342), (46, 17), 0, 0, 360, (10, 186, 238), -1)
    cv2.ellipse(hsv, (310, 342), (27, 11), 0, 0, 360, (13, 122, 235), -1)
    assert _ring(hsv[::2, ::2], False)
    assert observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), realm).enemy is None
    cv2.ellipse(hsv, (608, 412), (46, 17), 0, 0, 360, (3, 185, 213), -1)
    cv2.ellipse(hsv, (608, 412), (27, 11), 0, 0, 360, (21, 130, 232), -1)
    x, y = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), blank(), realm).enemy
    assert abs(x-608) < 8 and abs(y-412) < 6


def test_lightning_keeps_a_ring_with_only_a_thin_red_rim_in_the_flash():
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (310, 342), (46, 17), 0, 0, 360, (3, 185, 226), -1)
    cv2.ellipse(hsv, (310, 342), (40, 11), 0, 0, 360, (13, 122, 235), -1)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    assert observe(screen, blank(), '雷霆秘境').enemy == pytest.approx((310, 342), abs=5)
    assert observe(screen, blank(), '毒风秘境').enemy is None


def test_rock_recovers_boss_when_a_pillar_covers_the_center_of_the_red_ring():
    screen = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(screen, (78, 446), (56, 21), 0, 0, 360, (13, 34, 153), -1)
    cv2.rectangle(screen, (56, 379), (100, 450), (38, 51, 68), -1)
    cv2.rectangle(screen, (57, 451), (98, 458), (48, 145, 231), -1)
    assert observe(screen, blank(), '落岩秘境').enemy is None
    cv2.ellipse(screen, (78, 362), (37, 17), 0, 0, 360, (192, 191, 204), -1)
    assert observe(screen, blank(), '烈炎秘境').enemy is None
    boss = observe(screen, blank(), '落岩秘境').enemy
    assert boss and abs(boss[0]-78) < 5 and abs(boss[1]-446) < 5
    screen[423:469, 15:49] = 0
    assert observe(screen, blank(), '落岩秘境').enemy is None


@pytest.mark.parametrize('x', [105, 864])
def test_rock_uses_visible_mask_when_controls_hide_the_ring(x):
    from naruto_daily.secret_realm.hud import _templates

    hsv = np.zeros((540, 960, 3), np.uint8)
    # 角色奥义的两束蓝光不能抢走另一侧清晰可见的首领。
    for point in ((334, 222), (417, 229)):
        cv2.circle(hsv, point, 15, (100, 125, 248), -1)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    mask = _templates()['rock_mask']
    h, w = mask.shape
    left, top = x - w//2, 266 - h//2
    screen[top:top+h, left:left+w] = (mask if x < 480 else cv2.flip(mask, 1))[:, :, None]
    gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    seen = observe(screen, gray, '落岩秘境')
    assert seen.enemy == (x, 445) and seen.cue is None
    assert observe(screen, gray, '水牢秘境').enemy is None


@pytest.mark.parametrize('x,w,h,hue,second,found', [
    (17, 7, 18, 24, False, True), (17, 7, 18, 24, True, False),
    (11, 7, 18, 24, False, False), (17, 7, 18, 105, False, False),
    (17, 14, 18, 24, False, False), (17, 6, 8, 24, False, False),
])
def test_rock_checks_the_yellow_one_only_on_a_statue_frame(x, w, h, hue, second, found):
    from naruto_daily.secret_realm.hud import _templates

    hsv = np.zeros((540, 960, 3), np.uint8)
    key = hsv[462:494, 730:770]
    key[7:7+h, x:x+w] = (hue, 160, 235)
    if second:
        key[7:25, 28:33] = (hue, 160, 235)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    gray = blank()
    assert not observe(screen, gray, '落岩秘境').first_skill_soon
    gray[331:379, 393:425] = _templates()['stone']
    assert observe(screen, gray, '落岩秘境').first_skill_soon is found
    assert not observe(screen, gray, '水牢秘境').first_skill_soon


@pytest.mark.parametrize('realm, x, straight, avoid', [
    ('烈炎', 732, False, False),  # 不在熔岩纹理上
    ('烈炎', 292, False, True),   # 脚边仍有大片红色
    ('烈炎', 732, True, True),    # 火带只露出一段直边
    ('毒风', 732, False, True),   # 其他地图的红带不受影响
])
def test_only_fire_filters_distant_lava_cracks(realm, x, straight, avoid):
    hsv = np.zeros((270, 480, 3), np.uint8)
    for col in range(32, 209):
        y = 163 if straight else 163+col%8
        hsv[y:y+16, col] = (4, 205, 137)
    frame = cv2.resize(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), (960, 540), interpolation=cv2.INTER_NEAREST)
    cv2.ellipse(frame, (x, 336), (52, 16), 0, 0, 360, (235, 196, 33), 6)
    scene = observe(frame, blank(), realm+'秘境')
    assert scene.player and (scene.danger is not None) == avoid


def test_spawn_fire_can_hide_the_player_until_after_the_first_damage_ticks():
    plan = Strategy('烈炎秘境')
    assert plan.decide(Scene(danger=393), .3).move is None
    assert plan.decide(Scene(hp=97), .5).move is None
    burning = Scene(danger=382, hp=94)
    assert plan.decide(burning, .9).move == (-1, -1, 1020)
    assert plan.decide(burning, 1.4).move is None
    assert Strategy('烈炎秘境').decide(Scene(danger=390, hp=97, scroll=True), .6).move is None
    assert Strategy('毒风秘境').decide(burning, .6).move is None


def test_fire_can_find_the_cyan_arc_behind_the_skill_buttons():
    screen = np.zeros((540, 960, 3), np.uint8)
    # 同样的下弧出现在大块强光下方时，冰面还要排除结界反光。
    screen[354:421, 794:914] = 255
    cv2.ellipse(screen, (852, 438), (52, 16), 0, 0, 180, (232, 190, 31), 6)
    player = observe(screen, blank(), '烈炎秘境').player
    assert player and abs(player[0]-852) < 8 and abs(player[1]-438) < 8
    assert observe(screen, blank(), '罡体秘境').player is None


@pytest.mark.parametrize('realm,dx,dy,first', [
    ('落岩秘境', 57, 112, (0, 1, 1008)),
    ('落岩秘境', 112, 116, (1, 1, 336)),
    ('罡体秘境', -71, 105, (0, 1, 945)),
    ('罡体秘境', -102, 68, (-1, 1, 306)),
])
def test_steep_scroll_approach_rechecks_position_before_a_single_correction(realm, dx, dy, first):
    plan = Strategy(realm)
    plan.opening = 2
    command = plan.decide(Scene(player=(460, 336), pickup=(460+dx, 336+dy)), 80)
    assert command.move == first
    # 使用烈炎实测的摇杆速度推算第一步，第二次必须看新的道具和脚环坐标。
    x, y, ms = command.move
    dx -= round(x * ms * .328)
    dy -= round(y * ms * (.085 if x else .105))
    near = Scene(player=(510, 400), pickup=(510+dx, 400+dy))
    step = plan.decide(near, 81.6)
    assert step.move
    x, y, ms = step.move
    assert abs(dx - round(x * ms * (.328 if y else .290))) <= 21
    assert abs(dy - round(y * ms * (.085 if x else .105))) <= 18
    assert plan.decide(near, 82.4).move is None
    assert plan.decide(Scene(scroll=True), 82.7).keys == ('特殊秘卷',)


def test_fire_takes_a_longer_vertical_step_only_for_a_clear_nearby_column():
    def act(**changes):
        plan = Strategy('烈炎秘境')
        frame = dict(player=(468, 281), pickup=(521, 420), hp=41)
        return plan.decide(Scene(**(frame | changes)), 51)

    assert act().move == (0, 1, 1251)
    for blocked in (act(danger=380), act(pickup=(650, 420)), act(pickup=(521, 488)), act(scroll=True)):
        assert '靠近掉落' not in blocked.reason
    stone = Scene(player=(468, 281), pickup=(521, 420))
    assert '靠近掉落' not in Strategy('罡体秘境').decide(stone, 51).reason


@pytest.mark.parametrize('x, y, wind, legs, visible', [
    (128, 290, True, False, False),   # 左侧旋风，红带刚消失
    (450, 408, True, False, False),   # 同排远处的旋风
    (652, 293, True, False, False),   # 纵向换排也要复查
    (128, 290, True, True, True),     # 真身站在旋风前
    (128, 290, False, False, True),   # 普通脚环
    (582, 414, True, False, True),    # 连击时的近身白光
])
def test_poison_checks_distant_red_rings_for_wind_before_chasing(x, y, wind, legs, visible):
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (653, 412), (46, 15), 0, 0, 360, (93, 215, 234), 7)
    if wind:
        hsv[y-70:y-31, x-65:x+80] = (15, 18, 240)
    if legs:
        hsv[y-65:y-16, x-13:x+3] = (116, 132, 85)
    cv2.ellipse(hsv, (x, y), (46, 15), 0, 0, 360, (4, 220, 235), -1)
    cv2.ellipse(hsv, (x, y), (23, 9), 0, 0, 360, (21, 135, 247), -1)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    seen = observe(screen, gray, '毒风秘境')
    assert seen.player == pytest.approx((653, 412), abs=6)
    if visible:
        assert seen.enemy == pytest.approx((x, y), abs=6)
    else:
        assert seen.enemy is None
        assert observe(screen, gray, '阴阳秘境').enemy == pytest.approx((x, y), abs=6)


@pytest.mark.parametrize('x, y, width, visible', [
    (900, 520, 960, False), (705, 524, 790, False),
    (90, 482, 910, False), (90, 482, 90, True),
    (900, 520, 130, True), (705, 524, 0, True),
    (610, 412, 960, True),
])
def test_poison_bottom_wind_arrows_do_not_act_like_a_boss_ring(x, y, width, visible):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[516:, :width] = (6, 170, 135)
    cv2.ellipse(hsv, (x, y), (46, 15), 0, 0, 360, (4, 220, 235), -1)
    cv2.ellipse(hsv, (x, y), (23, 9), 0, 0, 360, (21, 135, 247), -1)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    assert observe(screen, gray, '阴阳秘境').enemy == pytest.approx((x, y), abs=6)
    assert bool(observe(screen, gray, '毒风秘境').enemy) is visible


@pytest.mark.parametrize('x,y,leg,visible', [
    (250, 526, False, False), (250, 526, True, True),
    (750, 526, False, True), (250, 382, False, True),
])
def test_poison_checks_the_tornado_base_under_the_health_bar(x, y, leg, visible):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[y-98:y-20, x-81:x+82] = (0, 12, 201)
    if leg:
        hsv[y-78:y-24, x-12:x+1] = (122, 71, 67)
    cv2.ellipse(hsv, (x, y), (46, 15), 0, 0, 360, (4, 220, 235), -1)
    cv2.ellipse(hsv, (x, y), (23, 9), 0, 0, 360, (21, 135, 247), -1)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    assert observe(screen, gray, '阴阳秘境').enemy == pytest.approx((x, y), abs=6)
    assert bool(observe(screen, gray, '毒风秘境').enemy) is visible


@pytest.mark.parametrize('realm,saturation,show_stone,enemy_y,cut,found', [
    ('落岩秘境', 111, True, 480, False, True),
    ('落岩秘境', 111, False, 480, False, False),
    ('落岩秘境', 193, True, 480, True, False),
    ('雷霆秘境', 193, False, 480, False, True),
    ('雷霆秘境', 193, False, 330, False, False),
    ('雷霆秘境', 111, False, 480, False, False),
    ('雷霆秘境', 193, False, 480, True, False),
])
def test_skill_buttons_cover_the_feet_during_statues_and_low_lightning_attacks(
        realm, saturation, show_stone, enemy_y, cut, found):
    from naruto_daily.secret_realm.hud import _templates

    gray = blank()
    if show_stone:
        gray[331:379, 393:425] = _templates()['stone']
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.rectangle(hsv, (608, 405), (694, 451), (95, 70, 60), -1)
    cv2.ellipse(hsv, (650, 475), (54, 19), 0, 0, 360, (93, saturation, 202), 5)
    cv2.circle(hsv, (649, 478), 29, 0, -1)
    if cut:
        hsv[476:, 555:750] = 0
    if realm == '雷霆秘境':
        cv2.ellipse(hsv, (214, enemy_y), (50, 18), 0, 0, 360, (4, 200, 235), -1)
        cv2.ellipse(hsv, (214, enemy_y), (19, 7), 0, 0, 360, (24, 151, 254), -1)
    scene = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), gray, realm)
    assert scene.player == ((650, 475) if found else None)


@pytest.mark.parametrize('count, height, near', [(6, 385, True), (3, 385, False), (6, 160, False)])
def test_water_reads_a_group_of_small_bubbles_in_the_lower_lane(count, height, near):
    hsv = np.zeros((540, 960, 3), np.uint8)
    for i in range(count):
        cv2.circle(hsv, (410 + i*31, height + 20*(i%2)), 9, (32, 126, 247), 3)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    scene = observe(screen, blank(), '水牢秘境')
    assert (scene.bubbles_x is not None) == near
    assert not scene.trapped
    assert observe(screen, blank(), '雷霆秘境').bubbles_x is None


@pytest.mark.parametrize('left, width, height, expected', [
    (540, 45, 197, 'water_jet'), (540, 5, 197, None), (540, 120, 197, None),
    (540, 45, 80, None), (220, 45, 197, None),
])
def test_water_jet_requires_a_tall_narrow_column_near_the_feet(left, width, height, expected):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[40:40+height, left:left+width] = (95, 98, 240)
    cv2.ellipse(hsv, (644, 395), (48, 14), 0, 0, 180, (93, 215, 234), 7)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    scene = observe(screen, blank(), '水牢秘境')
    assert scene.player and scene.cue == expected
    assert observe(screen, blank(), '雷霆秘境').cue != 'water_jet'


@pytest.mark.parametrize('second, expected', [
    ((417, 229), (375, 444)), (None, None), ((372, 224), None),
    ((504, 224), None), ((418, 258), None),
])
def test_rock_cast_requires_two_raised_blue_lights_in_the_same_row(second, expected):
    hsv = np.zeros((540, 960, 3), np.uint8)
    for point in ((334, 222), second):
        if point:
            cv2.circle(hsv, point, 15, (100, 125, 248), -1)
    screen = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    frame = observe(screen, gray, '落岩秘境')
    assert frame.enemy == expected
    assert frame.cue == ('statues' if expected else None)
    assert observe(screen, gray, '雷霆秘境').cue is None


@pytest.mark.parametrize('case', ['old', 'progress', 'barrier', 'unknown', 'other', 'single_glitch'])
def test_small_hits_dont_force_a_move_out_of_an_attack_or_use_old_health(case):
    plan = Strategy('雷霆秘境' if case == 'other' else '罡体秘境')
    for i, hp in enumerate((61, 61, 61, 59, 58, 57)):
        plan.decide(Scene(hp=hp), 25+i*.35)
    if case == 'progress':
        plan.progress_at = 26.8
    if case == 'single_glitch':
        plan.decide(Scene(hp=98), 26.9)
    current = Scene(hp={'unknown': None, 'single_glitch': 57}.get(case, 56),
                    barrier=(461, 400) if case == 'barrier' else None)
    cmd = plan.decide(current, 32 if case == 'old' else 27.1)
    assert '连击' not in cmd.reason


def test_ice_right_edge_does_not_replace_a_complete_barrier_or_apply_elsewhere():
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[176:244, 898:] = PATCHES['barrier'][:, :62]
    assert not observe(screen, blank(), '落岩秘境').right_barrier
    screen[176:244, 376:546] = PATCHES['barrier']
    scene = observe(screen, blank(), '罡体秘境')
    assert scene.barrier == (462, 400) and not scene.right_barrier


def test_barrier_target_is_prioritized_only_while_stalled():
    screen = np.zeros((540, 960, 3), np.uint8)
    screen[176:244, 600:770] = PATCHES['barrier']
    barrier = observe(screen, blank(), '罡体秘境').barrier
    assert barrier == (686, 400)
    assert not observe(screen, blank(), '水牢秘境').barrier
    s = Strategy('罡体秘境')
    scene = Scene(player=(300, 330), barrier=barrier)
    assert s.decide(scene, 8).move[:2] == (1, 1)
    assert '结界偶忍' in s.decide(scene, 9).reason
    s.progress_at = 10
    assert '结界偶忍' not in s.decide(scene, 11).reason
