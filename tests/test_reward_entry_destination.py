import json
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from naruto_daily.common import main_screen, navigation
from naruto_daily.common.execution import DailyDeadlineExceeded, execution_scope
from naruto_daily.common.visual import VisualError
from naruto_daily.runner import ActionRunner


ROOT = Path(__file__).parents[1]
FIXTURES = ROOT / 'tests/fixtures'


def run_entry(monkeypatch, after_click, *, pending_frame=None):
    main = (FIXTURES / 'main_rewards_right_hud.png').read_bytes()
    rewards = (FIXTURES / 'reward_cards_stuck.png').read_bytes()
    monkeypatch.setattr(main_screen, 'MultimodalClient',
                        lambda *a, **kw: pytest.fail('奖励入口不应调用模型'))
    frames, taps, delays = [], [], []

    def screenshot():
        assert taps, '奖励入口点击前不应截图'
        frames.append(1)
        return rewards if after_click(len(frames)) else pending_frame or main

    client = SimpleNamespace(screenshot=screenshot, tap=lambda *xy: taps.append(xy))
    monkeypatch.setattr('naruto_daily.runner.handle_free_recruit',
                        lambda device, action, **kwargs: device.tap(100, 200))
    entry = json.loads((ROOT / 'config.example.json').read_text(encoding='utf-8'))['tasks']['recruit'][1]
    runner = ActionRunner(client, asset_root=ROOT, sleep=delays.append)
    return runner, [entry, dict(type='handle_free_recruit')], taps, frames, delays


def test_missing_cards_retry_the_daily_tab_once_and_stop_before_the_next_action(monkeypatch):
    runner, actions, taps, frames, delays = run_entry(monkeypatch, lambda _: False)
    with pytest.raises(VisualError, match='未确认奖励任务页'):
        runner.run(actions)
    assert taps == [(1845, 537), (152, 294)]
    assert len(frames) > 1
    assert sum(delays) < 20


@pytest.fixture
def reward_sidebar():
    frame = cv2.imdecode(np.fromfile(FIXTURES / 'abundance_card.png', np.uint8), cv2.IMREAD_COLOR)
    frame[:, 420:] = 0
    return cv2.imencode('.png', frame)[1].tobytes()


def test_taps_daily_tab_and_waits_if_cards_are_still_loading(monkeypatch, reward_sidebar):
    runner, actions, taps, frames, _ = run_entry(monkeypatch, lambda count: count >= 4,
                                                 pending_frame=reward_sidebar)
    runner.run(actions)
    assert len(frames) == 4
    assert taps == [(1845, 537), (152, 294), (100, 200)]


def test_ready_reward_cards_advance_without_sidebar_or_extra_input(monkeypatch):
    runner, actions, taps, frames, _ = run_entry(monkeypatch, lambda _: True)
    runner.run(actions)
    assert len(frames) == 1
    assert taps == [(1845, 537), (100, 200)]


def test_each_reward_entry_confirms_cards_after_its_own_click(monkeypatch):
    runner, actions, taps, _, _ = run_entry(monkeypatch, lambda _: True)
    cards_checked_at = []
    recognize_cards = navigation.reward_card_swipe_starts

    def record_card_check(png):
        cards_checked_at.append(len(taps))
        return recognize_cards(png)

    monkeypatch.setattr(navigation, 'reward_card_swipe_starts', record_card_check)
    entry, _ = actions
    assert runner.run([entry, entry]).action_count == 2
    assert taps == [(1845, 537), (1845, 537)]
    assert cards_checked_at == [1, 2]


def test_late_destination_screenshot_does_not_advance(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(main_screen.time, 'monotonic', lambda: now[0])

    def slow_screenshot(_):
        now[0] = 100
        return False

    runner, actions, taps, _, _ = run_entry(monkeypatch, slow_screenshot)
    with pytest.raises(VisualError, match='未确认奖励任务页'):
        runner.run(actions)
    assert taps == [(1845, 537)]


def test_sidebar_without_cards_keeps_local_cap_and_taps_daily_tab_once(monkeypatch, reward_sidebar):
    now = [0.0]
    monkeypatch.setattr(main_screen.time, 'monotonic', lambda: now[0])
    runner, actions, taps, frames, _ = run_entry(monkeypatch, lambda _: False, pending_frame=reward_sidebar)
    with execution_scope(3000, clock=lambda: now[0],
                         sleep=lambda seconds: now.__setitem__(0, now[0] + seconds)):
        with pytest.raises(VisualError, match='未确认奖励任务页'):
            runner.run(actions)
    assert taps == [(1845, 537), (152, 294)] and frames
    assert now[0] < 20


def test_daily_deadline_stops_destination_capture_and_later_actions(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(main_screen.time, 'monotonic', lambda: now[0])

    def expired_screenshot(_):
        now[0] = 6
        return True

    runner, actions, taps, _, _ = run_entry(monkeypatch, expired_screenshot)
    with pytest.raises(DailyDeadlineExceeded):
        with execution_scope(5, clock=lambda: now[0],
                             sleep=lambda seconds: now.__setitem__(0, now[0] + seconds)):
            runner.run(actions)
    assert taps == [(1845, 537)]
