"""用真实截图回放回主界面的橙色叉识别和连续点击。"""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from naruto_daily.common.visual import TemplateConfigurationError, find_template_in_png
from naruto_daily.login_service.daily import DailySession
from naruto_daily.return_to_main import return_to_main


ROOT = Path(__file__).parents[1]
FRAMES = ROOT / "tests" / "fixtures"
CLOSE = ROOT / "assets" / "promo_close.png"


def replay(fixture, *, repeats=1, left=1650, service=False):
    tasks = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))["tasks"]
    action = next(a for a in tasks["abundance"] if a["type"] == "return_to_main")
    action["close_target"]["left"] = left
    action["main_page_marker"] = dict(
        name="主界面奖励入口", template="assets/reward_entry.png",
        left=1700, top=400, right=1920, bottom=700, threshold=.9,
    )
    frame = (FRAMES / fixture).read_bytes()
    home = (FRAMES / "main_page_activity_icon.png").read_bytes()
    # 每轮查找和点击前复查各用一帧。没有叉时，第二帧用于补查。
    capture = Mock(side_effect=[frame, frame] * repeats + [home])
    taps = []
    device = SimpleNamespace(screenshot=capture, tap=lambda x, y: taps.append((x, y)))
    if service:
        session = DailySession(ROOT / "config.example.json", Path("adb"), "replay", 10,
                               clock=lambda: 0, sleep=lambda _: None)
        session._set_deadline(60)
        session.client = device
        session._runner().run([action])
    else:
        result = return_to_main(device, action, asset_root=ROOT, sleep=lambda _: None)
        assert result.clicks == len(taps)
    assert capture.call_count == repeats * 2 + 1
    return taps


@pytest.mark.parametrize("left", [1520, 1650])
@pytest.mark.parametrize("service", [False, True])
def test_street_keeps_tapping_small_cross_instead_of_beam(left, service):
    taps = replay("secret_entry_challenge.png", repeats=3, left=left, service=service)
    assert len(taps) == 3
    for tap in taps:
        assert tap == pytest.approx((1862, 57), abs=2)


@pytest.mark.parametrize("fixture, center", [
    ("advanced_recruit_page.png", (1862, 53)),
    ("abundance_challenge.png", (1832, 51)),
])
def test_recruit_and_regular_close_buttons(fixture, center):
    tap, = replay(fixture)
    assert tap == pytest.approx(center, abs=2)


@pytest.mark.parametrize("fixture", ["secret_leave_team_dialog.png", "secret_flame_battle.png"])
def test_skip_dimmed_cross_and_unrelated_background(fixture):
    assert replay(fixture) == []


@pytest.mark.parametrize("bgr", [(50, 76, 133), (10, 80, 220)])
def test_solid_wood_or_orange_without_cross_is_rejected(bgr):
    frame = np.full((300, 400, 3), bgr, np.uint8)
    png = cv2.imencode(".png", frame)[1].tobytes()
    center, score = find_template_in_png(png, CLOSE, (0, 0, 400, 300), .9)
    assert center is None and score < .9


def test_small_cross_can_outscore_a_passing_regular_cross_in_the_same_frame():
    # 左边放一个缺少几行像素、仍能过线的大叉，右边保留街景的小叉。
    street = cv2.imdecode(np.frombuffer((FRAMES / "secret_entry_challenge.png").read_bytes(), np.uint8), 1)
    normal = cv2.imdecode(np.frombuffer((FRAMES / "abundance_challenge.png").read_bytes(), np.uint8), 1)
    corner = street[:300, 1520:].copy()
    corner[:100, :120] = normal[:100, 1772:1892]
    corner[34:38, :120] = 0
    png = cv2.imencode(".png", corner)[1].tobytes()
    assert find_template_in_png(png, CLOSE, (0, 0, 125, 110), .9)[0] == (60, 51)
    center, _ = find_template_in_png(png, CLOSE, (0, 0, 400, 300), .9)
    assert center == pytest.approx((342, 57), abs=2)


def test_small_cross_respects_search_area_and_configured_threshold():
    png = (FRAMES / "secret_entry_challenge.png").read_bytes()
    roi = (1815, 15, 1910, 100)
    center, score = find_template_in_png(png, CLOSE, roi, .9)
    assert center == pytest.approx((1862, 57), abs=2)
    assert find_template_in_png(png, CLOSE, roi, 1.0) == (None, score)
    with pytest.raises(TemplateConfigurationError, match="模板尺寸大于检测区域"):
        find_template_in_png(png, CLOSE, (1820, 0, 1870, 50), .9)
