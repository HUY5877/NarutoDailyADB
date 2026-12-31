import logging
from pathlib import Path

import cv2
import numpy as np
import pytest

from naruto_daily.common.execution import execution_scope
from naruto_daily.common.main_screen import MainScreenRecognition
from naruto_daily.common.visual import VisualError
from naruto_daily.config import load_settings
from naruto_daily.organization_prayer import handle_organization_prayer
from naruto_daily.return_to_main import return_to_main


class PrayerClient:
    def __init__(self):
        self.taps = []
        self.screenshot_count = 0

    def screenshot(self):
        self.screenshot_count += 1
        return f"画面{self.screenshot_count}".encode()

    def tap(self, x, y):
        self.taps.append((x, y))


@pytest.mark.parametrize("overlay, disappears, expected", [
    ("secret_reward_overlay.png", False, [(1500, 200), (1832, 51)]),
    ("secret_reward_overlay.png", True, [(1832, 51)]),
    ("secret_leave_team_dialog.png", False, [(1832, 51)]),
])
def test_return_after_prayer_rechecks_reward_before_tapping_blank(monkeypatch, overlay, disappears, expected):
    root = Path(__file__).parents[1]
    actions = load_settings(root / "config.example.json").tasks["organization_pray"]
    index = next(i for i, action in enumerate(actions) if action["type"] == "handle_organization_prayer")
    action = actions[index + 1]
    assert action["type"] == "return_to_main"
    fixtures = root / "tests/fixtures"
    popup = (fixtures / overlay).read_bytes()
    visible_close = (fixtures / "abundance_challenge.png").read_bytes()
    home = (fixtures / "daily_home.png").read_bytes()
    monkeypatch.setattr(MainScreenRecognition, "match", lambda self, png, *_:
                        ((960, 540), 1.) if png == home else (None, 0.))

    # 主界面和叉号初查、补查后才查弹层。第四帧是点击空白前的复查。
    frames = iter([popup] * (3 if disappears else 4))
    client = PrayerClient()
    client.screenshot = lambda: next(frames, home if (1832, 51) in client.taps else visible_close)
    result = return_to_main(client, action, asset_root=root, sleep=lambda _: None)

    assert client.taps == expected
    assert result.clicks == len(expected)


def prayer_action():
    return {
        "type": "handle_organization_prayer",
        "timeout_seconds": 20,
        "poll_seconds": 1,
        "wait_seconds": 1,
        "pre_click_wait_seconds": 3,
        "post_click_wait_seconds": 3,
        "max_claims": 3,
        "dismiss_x": 1500,
        "dismiss_y": 200,
        "yesterday_reward": {
            "name": "昨日奖励",
            "template": "yesterday_reward.png",
            "left": 500, "top": 150, "right": 850, "bottom": 380,
            "threshold": 0.85,
        },
        "panel_marker": {
            "name": "昨日祈福奖励面板",
            "template": "yesterday_panel.png",
            "left": 400, "top": 50, "right": 1550, "bottom": 350,
            "threshold": 0.95,
        },
        "claim_button": {
            "name": "可领取奖励",
            "template": "prayer_claim.png",
            "left": 400, "top": 100, "right": 1550, "bottom": 980,
            "threshold": 0.85,
        },
        "coin_prayer": {
            "name": "6000铜币焚香祈福",
            "template": "coin_prayer.png",
            "left": 650, "top": 750, "right": 1100, "bottom": 1020,
            "threshold": 0.85,
        },
    }


def test_without_yesterday_reward_clicks_coin_prayer_directly(caplog):
    client = PrayerClient()
    results = iter([
        ((866, 875), 0.99), (None, 0.20), (None, 0.20),
        ((866, 875), 0.99), ((867, 876), 0.98),
    ])

    with caplog.at_level(logging.INFO, logger="naruto_daily"):
        summary = handle_organization_prayer(
            client,
            prayer_action(),
            template_matcher=lambda *args: next(results),
            asset_root=Path("assets"),
            sleep=lambda _: None,
        )

    assert client.taps == [(867, 876)]
    assert summary.yesterday_opened is False
    assert summary.claims == 0
    assert "未发现昨日奖励" in caplog.text


@pytest.mark.parametrize("coin_at_confirmation", [False, True])
def test_tries_coin_before_free_on_each_frame_until_prayer_button_appears(coin_at_confirmation):
    client = PrayerClient()
    checks = {}

    def matcher(frame, template, *_):
        if template.name == "yesterday_reward.png":
            return None, 0.2
        checks.setdefault(frame, []).append(template.name)
        if len(checks) <= 2:
            return None, 0.2
        if template.name == "coin_prayer.png" and coin_at_confirmation and len(checks) >= 5:
            return (867, 876), 0.99
        if template.name == "super_free_prayer.png":
            return (1225, 858), 0.98
        return None, 0.2

    handle_organization_prayer(client, prayer_action(), template_matcher=matcher, sleep=lambda _: None)

    coin_then_free = ["coin_prayer.png", "super_free_prayer.png"]
    final_check = ["coin_prayer.png"] if coin_at_confirmation else coin_then_free
    assert list(checks.values()) == [coin_then_free] * 4 + [final_check]
    assert client.taps == ([(867, 876)] if coin_at_confirmation else [(1225, 858)])


def test_claims_every_available_yesterday_reward_then_dismisses_and_prays():
    client = PrayerClient()
    results = iter([
        ((866, 875), 0.99),
        ((670, 285), 0.98),
        ((671, 286), 0.99),
        ((950, 160), 0.99),
        ((1130, 360), 0.99),
        ((1131, 361), 0.98),
        ((1130, 585), 0.98),
        ((1132, 586), 0.99),
        (None, 0.30), (None, 0.30),
        ((866, 875), 0.99),
        ((867, 876), 0.98),
    ])
    waits = []

    summary = handle_organization_prayer(
        client,
        prayer_action(),
        template_matcher=lambda *args: next(results),
        sleep=waits.append,
    )

    assert client.taps == [
        (671, 286),
        (1131, 361),
        (1132, 586),
        (1500, 200),
        (867, 876),
    ]
    assert waits == [3.0, 3.0, 3.0, 3.0, 3.0, 3.0, 1.0, 1.0, 3.0, 3.0]
    assert summary.yesterday_opened is True
    assert summary.claims == 2


def test_yesterday_panel_with_no_available_reward_dismisses_without_false_click():
    client = PrayerClient()
    results = iter([
        ((866, 875), 0.99),
        ((670, 285), 0.98),
        ((671, 286), 0.99),
        ((950, 160), 0.99),
        (None, 0.30), (None, 0.30),
        ((866, 875), 0.99),
        ((867, 876), 0.98),
    ])

    summary = handle_organization_prayer(
        client,
        prayer_action(),
        template_matcher=lambda *args: next(results),
        sleep=lambda _: None,
    )

    assert client.taps == [(671, 286), (1500, 200), (867, 876)]
    assert summary.claims == 0


def test_all_three_rewards_can_be_claimed_without_hitting_safety_error():
    client = PrayerClient()
    results = iter([
        ((866, 875), 0.99),
        ((670, 285), 0.98),
        ((671, 286), 0.99),
        ((950, 160), 0.99),
        ((1130, 360), 0.99),
        ((1131, 361), 0.98),
        ((1130, 585), 0.98),
        ((1132, 586), 0.99),
        ((1130, 810), 0.97),
        ((1133, 811), 0.98),
        ((866, 875), 0.99),
        ((867, 876), 0.98),
    ])

    summary = handle_organization_prayer(
        client,
        prayer_action(),
        template_matcher=lambda *args: next(results),
        sleep=lambda _: None,
    )

    assert client.taps == [
        (671, 286),
        (1131, 361),
        (1132, 586),
        (1133, 811),
        (1500, 200),
        (867, 876),
    ]
    assert summary.claims == 3


def organization_list_frame(*, rows=5, footer=True, close=True):
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    if close:
        icon = cv2.imread("assets/promo_close.png", cv2.IMREAD_UNCHANGED)
        h, w = icon.shape[:2]
        frame[122:122+h, 1580:1580+w] = icon[:, :, :3] * (icon[:, :, 3:] > 0)
    for i in range(rows):
        y = 331 + i * 101
        frame[y:y+64, 1533:1668] = (10, 170, 240)
    if footer:
        for x in (266, 528):
            frame[848:924, x:x+230] = (10, 170, 240)
    return cv2.imencode(".png", frame)[1].tobytes()


def test_organization_list_skips_prayer_then_closes_only_the_list(monkeypatch, caplog):
    actions = load_settings(Path("config.example.json")).tasks["organization_pray"]
    prayer = next(i for i, a in enumerate(actions) if a["type"] == "handle_organization_prayer")
    client = PrayerClient()
    listing = organization_list_frame()
    home = Path("tests/fixtures/daily_home.png").read_bytes()
    client.screenshot = lambda: home if client.taps else listing
    monkeypatch.setattr(MainScreenRecognition, "match", lambda self, png, *_:
                        ((960, 540), 1.) if png == home else (None, 0.))
    clock = [0.]

    def sleep(seconds):
        clock[0] += seconds

    with execution_scope(12, clock=lambda: clock[0], sleep=sleep):
        result = handle_organization_prayer(client, actions[prayer])
        assert not result.yesterday_opened and result.claims == 0
        assert not client.taps and 1 <= clock[0] < 4
        assert "组织列表" in caplog.text
        return_to_main(client, actions[prayer + 1])
    assert client.taps == [(1636, 166)]


@pytest.mark.parametrize("missing", [dict(rows=1), dict(footer=False), dict(close=False)])
def test_partial_organization_list_does_not_skip_prayer(missing):
    client = PrayerClient()
    frame = organization_list_frame(**missing)
    client.screenshot = lambda: frame
    actions = load_settings(Path("config.example.json")).tasks["organization_pray"]
    action = next(a for a in actions if a["type"] == "handle_organization_prayer")
    with pytest.raises(VisualError, match="祈福"):
        handle_organization_prayer(client, dict(action, timeout_seconds=2), sleep=lambda _: None)
    assert not client.taps


@pytest.mark.parametrize("interrupted", [False, True])
def test_transient_organization_list_does_not_skip_real_prayer(interrupted):
    client = PrayerClient()
    listing = organization_list_frame()
    frames = iter([listing, b"loading", listing, b"prayer"] if interrupted else [listing, b"prayer"])
    client.screenshot = lambda: next(frames, b"prayer")

    def match(png, template, *_):
        if png == b"prayer" and template.name == "coin_prayer.png":
            return (850, 875), 1.
        return None, 0.

    handle_organization_prayer(client, prayer_action(), template_matcher=match, sleep=lambda _: None)
    assert client.taps == [(850, 875)]
