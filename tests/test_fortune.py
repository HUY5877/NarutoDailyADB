import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from naruto_daily.common.visual import VisualError
from naruto_daily.fortune import handle_coin_fortune


class FortuneClient:
    def __init__(self):
        self.taps = []
        self.screenshot_count = 0

    def screenshot(self):
        self.screenshot_count += 1
        return f"招财画面{self.screenshot_count}".encode()

    def tap(self, x, y):
        self.taps.append((x, y))


def fortune_action():
    return {
        "type": "handle_coin_fortune",
        "clicks": 2,
        "timeout_seconds": 20,
        "poll_seconds": 1,
        "pre_click_wait_seconds": 3,
        "post_click_wait_seconds": 3,
        "free_button": {
            "name": "免费一次",
            "template": "free_once.png",
            "left": 1000,
            "top": 700,
            "right": 1450,
            "bottom": 1050,
            "threshold": 0.85,
        },
    }


def test_coin_fortune_clicks_confirmed_free_button_twice(caplog):
    client = FortuneClient()
    results = iter([
        (None, 0.31),
        ((1260, 850), 0.92), ((1262, 851), 0.95),
        ((1261, 850), 0.93), ((1263, 852), 0.96),
    ])
    waits = []

    def matcher(png, template_path, roi, threshold):
        assert template_path == Path("assets") / "free_once.png"
        assert roi == (1000, 700, 1450, 1050)
        assert threshold == 0.85
        return next(results)

    with caplog.at_level(logging.INFO, logger="naruto_daily"):
        summary = handle_coin_fortune(
            client,
            fortune_action(),
            template_matcher=matcher,
            asset_root=Path("assets"),
            sleep=waits.append,
        )

    assert client.taps == [(1262, 851), (1263, 852)]
    assert waits == [1.0, 3.0, 3.0, 3.0, 3.0]
    assert summary.clicks == 2
    assert "完成第 2/2 次免费招财" in caplog.text


def test_coin_fortune_does_not_click_disappeared_button():
    client = FortuneClient()
    results = iter([
        ((1260, 850), 0.92), (None, 0.25), (None, 0.25),
        ((1261, 850), 0.93), ((1263, 852), 0.96),
        ((1261, 850), 0.93), ((1264, 853), 0.97),
    ])

    summary = handle_coin_fortune(
        client,
        fortune_action(),
        template_matcher=lambda *args: next(results),
        sleep=lambda _: None,
    )

    assert client.taps == [(1263, 852), (1264, 853)]
    assert summary.clicks == 2


def test_coin_fortune_returns_after_three_consecutive_missing_checks(caplog):
    client = FortuneClient()
    waits = []

    with caplog.at_level(logging.INFO, logger="naruto_daily"):
        summary = handle_coin_fortune(
            client,
            fortune_action(),
            template_matcher=lambda *args: (None, 0.54),
            sleep=waits.append,
        )

    assert client.screenshot_count == 6
    assert client.taps == []
    assert waits == [1.0] * 5
    assert summary.clicks == 0
    assert "连续 3 次未发现免费一次" in caplog.text
    assert "结束招财并交给后续动作返回主界面" in caplog.text


@pytest.mark.parametrize("first_claimed", [False, True])
def test_coin_fortune_stops_after_three_failed_confirmations(first_claimed):
    client = FortuneClient()
    free, missing = ((1260, 850), .92), (None, .21)
    # 每轮都先看到免费。等待后两张截图都没有，不再取下一轮的坐标。
    results = iter(([free, free] if first_claimed else []) + [free, missing, missing] * 3)
    summary = handle_coin_fortune(client, fortune_action(), template_matcher=lambda *_: next(results),
                                  sleep=lambda _: None)
    assert client.taps == [(1260, 850)] * int(first_claimed)
    assert summary.clicks == int(first_claimed)


def test_coin_fortune_stops_when_the_next_button_is_paid():
    client = FortuneClient()
    summary = handle_coin_fortune(
        client, fortune_action(), sleep=lambda _: None,
        template_matcher=lambda *_: ((1261, 850), .92) if client.screenshot_count <= 2 else (None, .12),
    )
    assert summary.clicks == 1
    assert client.taps == [(1261, 850)]


@pytest.mark.parametrize("timeout,delay,screens", [(1, 0, 1), (4, 2, 2)])
def test_coin_fortune_does_not_tap_after_timeout(monkeypatch, timeout, delay, screens):
    client = FortuneClient()
    action = dict(fortune_action(), timeout_seconds=timeout)
    clock = [0.]
    monkeypatch.setattr("naruto_daily.common.recognition.time", SimpleNamespace(monotonic=lambda: clock[0]))

    def match(*_):
        if client.screenshot_count == 2:
            clock[0] += delay
        return (1261, 850), .92

    def wait(seconds):
        clock[0] += seconds

    with pytest.raises(VisualError, match="超时"):
        handle_coin_fortune(client, action, template_matcher=match, sleep=wait)
    assert client.screenshot_count == screens
    assert not client.taps
