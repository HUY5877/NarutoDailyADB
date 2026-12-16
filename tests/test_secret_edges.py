"""秘境中贴边、被遮住的脚环和蓝光。"""

import cv2
import numpy as np
import pytest

from naruto_daily.secret_realm.strategy import Strategy
from naruto_daily.secret_realm.vision import (
    Scene, _black_lower_edge, _lightning_edge_boss, _saturated_ring, _yin_yang_player, observe,
)


def test_thunder_approaches_a_boss_clipped_at_the_left_edge():
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.ellipse(hsv, (-20, 466), (48, 20), 0, 0, 360, (5, 168, 207), -1)
    hsv[349:437, :12] = (119, 137, 224)
    hsv[495:503, 186:535] = (7, 208, 202)
    cv2.ellipse(hsv, (306, 466), (51, 16), 0, 0, 360, (93, 200, 240), 6)
    scene = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), np.zeros(hsv.shape[:2], np.uint8), '雷霆秘境')
    assert scene.enemy == pytest.approx((0, 466), abs=2)
    assert Strategy('雷霆秘境').decide(scene, 97.4).move[0] == -1
    assert _lightning_edge_boss(hsv, (306, 315), left=True) is None
    assert _lightning_edge_boss(hsv, left=True) is None
    assert _lightning_edge_boss(np.roll(hsv, 8, axis=1), scene.player, left=True) is None
    hsv[349:437, :12] = 0
    assert _lightning_edge_boss(hsv, scene.player, left=True) is None


def test_black_circle_recovers_a_player_clipped_by_the_bottom_edge():
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[530:, 648:658] = hsv[533:, 735:743] = (91, 143, 185)
    mini = np.zeros((270, 480, 3), np.uint8)
    feet = _yin_yang_player(hsv, mini, None, 'black')
    assert feet == (696, 531)
    assert _yin_yang_player(hsv, mini, None, 'white') is None
    plan = Strategy('阴阳秘境')
    plan.color, plan.color_step = 'black', 4
    plan.alignments = plan.crossings = 1
    step = plan.decide(Scene(cue='black', player=feet), 76.1)
    assert step.move == (-1, 0, 1500)


@pytest.mark.parametrize('dx,y,w', [(41, 530, 13), (108, 530, 13), (81, 518, 13), (81, 530, 42), (81, 530, 0)])
def test_bottom_edge_needs_two_matching_fragments(dx, y, w):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[530:, 650:662] = hsv[y:, 650+dx:650+dx+w] = (92, 149, 191)
    assert _black_lower_edge(hsv) is None


@pytest.mark.parametrize('side', [-1, 1])
def test_ice_does_not_follow_a_slash_across_the_upper_lane(side):
    hsv = np.zeros((540, 960, 3), np.uint8)
    cv2.line(hsv, (430-68*side, 307), (430+62*side, 351), (95, 170, 255), 12)
    cv2.line(hsv, (430-37*side, 320), (430+37*side, 350), (95, 195, 255), 10)
    assert _saturated_ring(hsv, (430, 316), icy=True) is None
    cv2.ellipse(hsv, (208, 319), (47, 16), 0, 0, 360, (93, 203, 230), 6)
    feet = _saturated_ring(hsv, (430, 316), icy=True)
    assert feet == pytest.approx((208, 319), abs=4)


@pytest.mark.parametrize('side', [-1, 1])
@pytest.mark.parametrize('previous', [1, 0, -1])
def test_short_search_respects_a_repeated_offscreen_arrow(side, previous):
    plan = Strategy('阴阳秘境')
    plan.color = 'white' if side == 1 else 'black'
    plan.color_step, plan.color_at, plan.progress_at = 6, 6, 40.78
    state = dict(cue=plan.color, player=(480 + side*170, 410), hp=62, bars=8, bar_percent=28)
    assert plan.decide(Scene(**state, arrow=previous*side or None), 42.85).keys
    expected = side if previous == 1 else -side
    assert plan.decide(Scene(**state, arrow=side), 43).move == (expected, 0, 760)


@pytest.mark.parametrize('level, height, expected', [(14, 280, True), (14, 190, False), (7, 280, False)])
def test_faint_fire_zone_requires_the_top_and_side_edges(level, height, expected):
    # 镜头平移时只认得到浅色椭圆，下弧不够亮，不能拿它去追首领。
    image = np.full((540, 960, 3), 56, np.uint8)
    image[9:height, 310:900, 2] += level
    image[202:236, 848:882] = (82, 224, 59)
    ring = cv2.cvtColor(np.uint8([[[93, 95, 224]]]), cv2.COLOR_HSV2BGR)[0, 0]
    cv2.ellipse(image, (375, 270), (49, 16), 0, 0, 360, tuple(map(int, ring)), 7)
    state = observe(image, cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), '烈炎秘境')
    assert state.player is None and state.scroll
    assert state.fire_exit_left is expected
    cmd = Strategy('烈炎秘境').decide(state, 2.03)
    assert (cmd.move == (-1, 1, 560)) is expected


@pytest.mark.parametrize('danger', [None, 284, 315])
def test_fire_pickup_can_retreat_once_when_the_camera_is_moving(danger):
    plan = Strategy('烈炎秘境')
    assert plan.decide(Scene(hp=97, danger=382), .6).move == (-1, -1, 1020)
    state = Scene(hp=97, scroll=True, fire_exit_left=True, danger=danger)
    assert plan.decide(state, 2.03).move == (-1, 1, 560)
    if danger:
        assert plan.last_fire == (2.03, danger)
        assert plan.last_dodge == 2.03
    assert plan.decide(state, 3.1).move != (-1, 1, 560)
