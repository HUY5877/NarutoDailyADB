import subprocess
from pathlib import Path

import pytest

from naruto_daily.common.adb_client import AdbClient, AdbError, CommandResult
from naruto_daily.common.execution import (
    DailyDeadlineExceeded, PhaseDeadlineExceeded, execution_phase_scope, execution_scope,
)


class FakeRunner:
    def __init__(self, results):
        self.results = list(results)
        self.commands = []

    def __call__(self, command):
        self.commands.append(command)
        return self.results.pop(0)


@pytest.mark.parametrize('available, expected', [
    ('MemAvailable:    2176292 kB', (3945, 2125)),
    ('MemAvailable:\t0 kB', (3945, 0)),
    ('MemAvailable: 5040328 kB', None),
    ('MemAvailable: 200 bytes', None),
    ('', None),
])
def test_android_memory_reads_available_instead_of_free(available, expected):
    text = f'MemTotal:        4040328 kB\r\nMemFree:    12504 kB\r\n{available}\r\nBuffers: 50 kB\r\n'
    runner = FakeRunner([CommandResult(0, text, '')])
    client = AdbClient(Path('adb.exe'), 'emulator-5554', run_command=runner)
    assert client.android_memory_mib() == expected
    assert runner.commands == [['adb.exe', '-s', 'emulator-5554', 'shell', 'cat', '/proc/meminfo']]


def test_android_memory_probe_cannot_swallow_outer_deadline():
    now = [0]

    def expire(command):
        now[0] += 3
        raise subprocess.TimeoutExpired(command, 2)

    client = AdbClient(Path('adb.exe'), run_command=expire)
    assert client.android_memory_mib() is None
    with pytest.raises(DailyDeadlineExceeded), execution_scope(4, clock=lambda: now[0]):
        client.android_memory_mib()


@pytest.mark.parametrize('extra, fmt', [(b'', 1), (bytes(4), 2)])
def test_battle_capture_checks_layout_and_converts_rgba(extra, fmt):
    import struct
    import cv2
    import numpy as np
    frame = struct.pack('<3I', 1920, 1080, fmt) + extra + bytes([11, 22, 33, 255]) * (1920 * 1080)
    runner = FakeRunner([(0, frame, b'')])
    client = AdbClient(Path('adb.exe'), 'emulator-5554', run_binary=runner)
    png = client.battle_screenshot()
    im = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    assert im.shape == (1080, 1920, 3) and list(im[0, 0]) == [33, 22, 11]
    assert runner.commands == [['adb.exe', '-s', 'emulator-5554', 'exec-out', 'screencap']]


@pytest.mark.parametrize('raw', [b'', b'truncated', bytes(16), b'unsupported' * 32])
def test_unsupported_raw_capture_stays_on_normal_screenshot(raw):
    runner = FakeRunner([(0, raw, b''), (0, b'png1', b''), (0, b'png2', b'')])
    client = AdbClient(Path('adb.exe'), run_binary=runner)
    assert client.battle_screenshot() == b'png1'
    assert client.battle_screenshot() == b'png2'
    assert [cmd[-1] for cmd in runner.commands] == ['screencap', '-p', '-p']


def test_devices_returns_only_online_serials():
    runner = FakeRunner([CommandResult(0, "List of devices attached\nemulator-5554\tdevice\noffline-1\toffline\n", "")])
    client = AdbClient(Path("adb.exe"), run_command=runner)

    assert client.devices() == ["emulator-5554"]
    assert runner.commands == [["adb.exe", "devices"]]


def test_screen_size_uses_effective_size_and_caches_success():
    runner = FakeRunner([CommandResult(0, "Physical size: 1280x720\nOverride size: 960x540\n", "")])
    client = AdbClient(Path("adb.exe"), serial="emulator-5554", run_command=runner)

    assert client.screen_size() == (960, 540)
    assert client.screen_size() == (960, 540)
    assert runner.commands == [["adb.exe", "-s", "emulator-5554", "shell", "wm", "size"]]


def test_screen_sizes_are_cached_per_client():
    runner = FakeRunner([CommandResult(0, "Physical size: 1280x720", ""),
                         CommandResult(0, "Physical size: 1920x1080", "")])
    first = AdbClient(Path("adb.exe"), serial="device", run_command=runner)
    second = AdbClient(Path("adb.exe"), serial="device", run_command=runner)

    assert first.screen_size() == (1280, 720)
    assert second.screen_size() == (1920, 1080)
    assert first.screen_size() == (1280, 720)
    assert len(runner.commands) == 2


def test_input_commands_include_selected_serial():
    runner = FakeRunner([CommandResult(0, "", ""), CommandResult(0, "", ""), CommandResult(0, "", "")])
    client = AdbClient(Path("adb.exe"), serial="127.0.0.1:5555", run_command=runner)

    client.tap(10, 20)
    client.swipe(1, 2, 3, 4, 500)
    client.back()

    assert runner.commands == [
        ["adb.exe", "-s", "127.0.0.1:5555", "shell", "input", "tap", "10", "20"],
        ["adb.exe", "-s", "127.0.0.1:5555", "shell", "input", "swipe", "1", "2", "3", "4", "500"],
        ["adb.exe", "-s", "127.0.0.1:5555", "shell", "input", "keyevent", "4"],
    ]


def test_nonzero_exit_raises_adb_error():
    runner = FakeRunner([CommandResult(1, "", "device unavailable")])
    client = AdbClient(Path("adb.exe"), run_command=runner)

    with pytest.raises(AdbError, match="device unavailable"):
        client.devices()


@pytest.mark.parametrize(('failure', 'message'), [
    (CommandResult(0, "unknown", ""), "屏幕尺寸"),
    (CommandResult(0, "Physical size: 1920x1080\nOverride size: 0x0", ""), "屏幕尺寸"),
    (CommandResult(1, "", "device unavailable"), "device unavailable"),
])
def test_failed_screen_size_query_can_retry(failure, message):
    runner = FakeRunner([failure, CommandResult(0, "Physical size: 1920x1080", "")])
    client = AdbClient(Path("adb.exe"), run_command=runner)

    with pytest.raises(AdbError, match=message):
        client.screen_size()
    assert client.screen_size() == (1920, 1080)
    assert client.screen_size() == (1920, 1080)
    assert len(runner.commands) == 2


def test_screenshot_uses_binary_exec_out():
    binary_commands = []

    def run_binary(command):
        binary_commands.append(command)
        return 0, b"png-bytes", b""

    client = AdbClient(Path("adb.exe"), serial="emulator-5554", run_binary=run_binary)

    assert client.screenshot() == b"png-bytes"
    assert binary_commands == [["adb.exe", "-s", "emulator-5554", "exec-out", "screencap", "-p"]]


class ScreenshotClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def test_hung_raw_capture_falls_back_without_repeating_input(monkeypatch):
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs["timeout"]))
        if command[-1] == 'screencap':
            raise subprocess.TimeoutExpired(command, kwargs["timeout"], output=b'partial')
        return subprocess.CompletedProcess(command, 0, b'fresh', b'')

    monkeypatch.setattr(subprocess, 'run', run)
    client = AdbClient(Path('adb.exe'), serial='emulator-5554')
    assert client.battle_screenshot() == b'fresh'
    base = ['adb.exe', '-s', 'emulator-5554', 'exec-out', 'screencap']
    assert [cmd for cmd, _ in calls] == [base, [*base, '-p']]
    assert 0 < calls[0][1] <= 3
    assert 0 < calls[1][1] <= 20


def test_late_raw_frame_is_discarded_and_fallback_uses_only_remaining_time(monkeypatch):
    clock = ScreenshotClock()
    timeouts = []

    def run(command, **kwargs):
        timeouts.append(kwargs["timeout"])
        if command[-1] == 'screencap':
            clock.sleep(3.1)
            return subprocess.CompletedProcess(command, 0, b'late', b'')
        return subprocess.CompletedProcess(command, 0, b'fresh', b'')

    monkeypatch.setattr(subprocess, 'run', run)
    with execution_scope(4, clock=clock, sleep=clock.sleep):
        assert AdbClient(Path('adb.exe')).battle_screenshot() == b'fresh'
    assert timeouts == pytest.approx([3, .9])


@pytest.mark.parametrize('phase', [False, True])
def test_screenshot_cannot_restart_a_shorter_deadline(monkeypatch, phase):
    clock = ScreenshotClock()
    calls = []

    def run(command, **kwargs):
        calls.append(kwargs["timeout"])
        clock.sleep(kwargs["timeout"])
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(subprocess, 'run', run)
    scope = execution_phase_scope if phase else execution_scope
    with pytest.raises(DailyDeadlineExceeded) as exc:
        with scope(1, clock=clock, sleep=clock.sleep):
            AdbClient(Path('adb.exe')).battle_screenshot()
    assert isinstance(exc.value, PhaseDeadlineExceeded) == phase
    assert calls == [1]


@pytest.mark.parametrize('empty_frames', [1, 2])
def test_screenshot_recovers_from_empty_frames_on_the_same_device(empty_frames):
    clock = ScreenshotClock()
    runner = FakeRunner([(0, b'', b'')] * empty_frames + [(0, b'fresh-frame', b'')])
    client = AdbClient(Path('adb.exe'), serial='emulator-5554', run_binary=runner)

    with execution_scope(5, clock=clock, sleep=clock.sleep):
        assert client.screenshot() == b'fresh-frame'

    assert runner.commands == [
        ['adb.exe', '-s', 'emulator-5554', 'exec-out', 'screencap', '-p']
    ] * (empty_frames + 1)
    assert 0 < clock() < 5


def test_screenshot_stops_after_three_empty_frames():
    clock = ScreenshotClock()
    runner = FakeRunner([(0, b'', b'')] * 3)
    client = AdbClient(Path('adb.exe'), run_binary=runner)

    with execution_scope(5, clock=clock, sleep=clock.sleep):
        with pytest.raises(AdbError, match='返回内容为空'):
            client.screenshot()

    assert len(runner.commands) == 3
    assert clock() < 5


def test_screenshot_does_not_retry_a_disconnected_device():
    runner = FakeRunner([(1, b'', b'error: device offline')])
    client = AdbClient(Path('adb.exe'), run_binary=runner)

    with pytest.raises(AdbError, match='device offline'):
        client.screenshot()

    assert len(runner.commands) == 1


def test_screenshot_empty_retry_does_not_outlive_execution_deadline():
    clock = ScreenshotClock()
    runner = FakeRunner([(0, b'', b'')])
    client = AdbClient(Path('adb.exe'), run_binary=runner)

    with pytest.raises(DailyDeadlineExceeded):
        with execution_scope(.1, clock=clock, sleep=clock.sleep):
            client.screenshot()

    assert clock() == pytest.approx(.1)
    assert len(runner.commands) == 1


def test_screenshot_empty_retry_also_works_without_execution_scope(monkeypatch):
    waits = []
    monkeypatch.setattr('time.sleep', waits.append)
    runner = FakeRunner([(0, b'', b''), (0, b'fresh-frame', b'')])
    client = AdbClient(Path('adb.exe'), run_binary=runner)

    assert client.screenshot() == b'fresh-frame'
    assert len(waits) == 1 and waits[0] > 0
