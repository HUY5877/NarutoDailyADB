from pathlib import Path

import pytest

from naruto_daily.common.recognition import ImageRecognition
from naruto_daily.common.visual import VisualError, find_template_in_png
from naruto_daily.config import load_settings


ROOT = Path(__file__).parents[1]


def action():
    return next(a for a in load_settings(ROOT / 'config.example.json').tasks['secret_realm']
                if a['type'] == 'handle_secret_realm')


class Client:
    def __init__(self, fixture='secret_deploy_warning', stuck=False):
        self.fixture = fixture
        self.stuck = stuck
        self.taps = []
        self.frames = 0

    def screenshot(self):
        self.frames += 1
        fixture = 'secret_flame_battle' if self.taps and not self.stuck else self.fixture
        return (ROOT / 'tests/fixtures' / (fixture + '.png')).read_bytes()

    def tap(self, x, y):
        assert 800 < x < 1100 and 640 < y < 760  # 确定，不能点上方复选框。
        self.taps.append((x, y))


def test_positive_tickets_confirm_warning_once_and_wait_for_loading():
    from naruto_daily.secret_realm.deployment import wait_after_deploy
    client, waits = Client(), []
    assert wait_after_deploy(ImageRecognition(client, asset_root=ROOT, sleep=waits.append),
                             action(), confirmed_tickets=32, clock=lambda: 0)
    assert len(client.taps) == 1
    assert waits == [action()['pre_click_wait_seconds']]  # 已进入烈炎，无需等满加载时间。


@pytest.mark.parametrize('fixture', ['secret_flame_battle', 'secret_leave_team_dialog'])
def test_no_warning_or_other_confirm_dialog_is_not_clicked(fixture):
    from naruto_daily.secret_realm.deployment import wait_after_deploy
    client, waits = Client(fixture), []
    assert not wait_after_deploy(ImageRecognition(client, asset_root=ROOT, sleep=waits.append),
                                 action(), confirmed_tickets=1, clock=lambda: 0)
    assert client.taps == [] and sum(waits) == (0 if fixture == 'secret_flame_battle' else 9)


@pytest.mark.parametrize('tickets', [0, None, -1, True, '32'])
def test_unverified_or_zero_tickets_never_allow_confirm(tickets):
    from naruto_daily.secret_realm.deployment import wait_after_deploy
    client = Client()
    with pytest.raises(VisualError, match='挑战券'):
        wait_after_deploy(ImageRecognition(client, asset_root=ROOT, sleep=lambda _: None),
                          action(), confirmed_tickets=tickets, clock=lambda: 0)
    assert client.taps == [] and client.frames == 0


def test_delayed_warning_is_found_and_loading_wait_restarts_after_confirm():
    from naruto_daily.secret_realm.deployment import wait_after_deploy
    client, waits = Client(), []
    original_screenshot = client.screenshot
    def screenshot():
        if sum(waits) < 6:
            return (ROOT / 'tests/fixtures/secret_reward_room.png').read_bytes()
        return original_screenshot()
    client.screenshot = screenshot
    assert wait_after_deploy(ImageRecognition(client, asset_root=ROOT, sleep=waits.append),
                             action(), confirmed_tickets=32, clock=lambda: 0)
    assert len(client.taps) == 1
    assert sum(waits) == 6 + action()['pre_click_wait_seconds']


def test_warning_still_visible_after_confirm_times_out_without_repeat_click():
    from naruto_daily.secret_realm.deployment import wait_after_deploy
    client = Client(stuck=True)
    with pytest.raises(VisualError, match='确认.*超时'):
        wait_after_deploy(ImageRecognition(client, asset_root=ROOT, sleep=lambda _: None),
                          action(), confirmed_tickets=32, clock=lambda: 0)
    assert len(client.taps) == 1


def test_warning_disappears_during_preclick_wait_cancels_click():
    from naruto_daily.secret_realm.deployment import wait_after_deploy
    client, waits = Client(), []
    original_screenshot = client.screenshot
    def screenshot():
        if waits:
            return (ROOT / 'tests/fixtures/secret_flame_battle.png').read_bytes()
        return original_screenshot()
    client.screenshot = screenshot
    assert not wait_after_deploy(ImageRecognition(client, asset_root=ROOT, sleep=waits.append),
                                 action(), confirmed_tickets=1, clock=lambda: 0)
    assert client.taps == []


def test_warning_and_confirm_must_be_on_same_frame():
    from naruto_daily.secret_realm.deployment import wait_after_deploy
    client = Client()
    def matcher(png, path, roi, threshold):
        missing = 'secret_deploy_warning_text' if client.frames % 2 == 0 else 'secret_deploy_warning_confirm'
        if path.stem == missing:
            return None, .1
        return find_template_in_png(png, path, roi, threshold)
    with pytest.raises(VisualError, match='确认.*超时'):
        wait_after_deploy(ImageRecognition(client, matcher, asset_root=ROOT, sleep=lambda _: None),
                          action(), confirmed_tickets=1, clock=lambda: 0)
    assert client.taps == []


@pytest.mark.parametrize('before,readout', [
    (0, (8192, 125)),      # 已点出战，还没取第一张加载画面。
    (1, (252, 4096)),      # 刚发现继续挑战提示，不能按旧图确认。
    (2, (8192, 511)),      # 已确认过一次，不再尝试取图或重复点击。
])
def test_loading_stops_before_next_frame_if_memory_stays_low(monkeypatch, before, readout):
    from naruto_daily.common.visual import NonRetryableVisualError
    from naruto_daily.secret_realm import memory
    from naruto_daily.secret_realm.deployment import wait_after_deploy

    client, waits = Client(stuck=True), []
    monkeypatch.setattr(memory, '_windows_memory_mib',
                        lambda: (8192, 2048) if client.frames < before else readout)
    with pytest.raises(NonRetryableVisualError, match='Windows 内存不足'):
        wait_after_deploy(ImageRecognition(client, asset_root=ROOT, sleep=waits.append),
                          action(), confirmed_tickets=1, clock=lambda: 0)
    assert client.frames == before
    assert len(client.taps) == int(before == 2)
    assert waits[-1] == 1


def test_loading_rechecks_warning_after_memory_recovers(monkeypatch):
    from naruto_daily.secret_realm import memory
    from naruto_daily.secret_realm.deployment import wait_after_deploy

    client, waits = Client(), []

    def sleep(seconds):
        waits.append(seconds)
        if len(waits) == 2:
            client.fixture = 'secret_flame_battle'

    monkeypatch.setattr(memory, '_windows_memory_mib',
                        lambda: (8192, 320) if len(waits) == 1 else (8192, 2048))
    assert not wait_after_deploy(ImageRecognition(client, asset_root=ROOT, sleep=sleep),
                                 action(), confirmed_tickets=1, clock=lambda: 0)
    assert waits == [action()['pre_click_wait_seconds'], 1]
    assert client.frames == 2 and not client.taps


def test_loading_memory_wait_cannot_extend_total_deadline(monkeypatch):
    from naruto_daily.common.execution import DailyDeadlineExceeded, execution_scope
    from naruto_daily.secret_realm import memory
    from naruto_daily.secret_realm.deployment import wait_after_deploy

    client, waits = Client(), []
    monkeypatch.setattr(memory, '_windows_memory_mib', lambda: (8192, 125))
    with pytest.raises(DailyDeadlineExceeded):
        with execution_scope(.5, clock=lambda: sum(waits), sleep=waits.append):
            wait_after_deploy(ImageRecognition(client, asset_root=ROOT),
                              action(), confirmed_tickets=1, clock=lambda: sum(waits))
    assert waits == [.5] and client.frames == 0 and not client.taps
