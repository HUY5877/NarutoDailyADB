from contextlib import closing, contextmanager, nullcontext
from io import BufferedReader, BytesIO
from pathlib import Path
import subprocess
import sys
from threading import Event
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from naruto_daily.common import ldplayer_capture as ld
from naruto_daily.common.adb_client import AdbClient
from naruto_daily.common.execution import DailyDeadlineExceeded, execution_scope


LISTING = b'0,not-running,0,0,0,-1,-1,1920,1080,240\n1,game,one,100,200,1,12345,4321,1920,1080,240\n'


@pytest.mark.parametrize('serial, answer, expected', [
    ('emulator-5556', b'emulator-5556\r\r\n', (1, 12345)),
    ('emulator-5556', b'emulator-5554\n', None),
    ('emulator-5554', b'emulator-5554\n', None),
    ('emulator-5558', b'emulator-5558\n', None),
    ('127.0.0.1:5555', b'emulator-5554\n', None),
])
def test_native_requires_the_exact_running_adb_device(monkeypatch, serial, answer, expected):
    calls = []

    def command(argv, **kwargs):
        calls.append(argv[1:])
        return LISTING if argv[1] == 'list2' else answer

    monkeypatch.setattr(subprocess, 'check_output', command)
    assert ld._device(Path('ldconsole.exe'), serial) == expected
    if expected:
        assert calls == [['list2'], ['adb', '--index', '1', '--command', 'get-serialno']]


@pytest.mark.parametrize('listing', [
    b'1,bad,record', LISTING.replace(b'1920,1080', b'1280,720'),
    LISTING.replace(b'12345', b'-1'), LISTING.replace(b'12345', b'0'),
    LISTING.replace(b',1,12345', b',0,12345'),
])
def test_native_requires_a_valid_player_pid_and_dimensions(listing):
    assert ld._player(listing, 1) is None


def test_no_library_or_serial_never_starts_helper(tmp_path, monkeypatch):
    monkeypatch.setattr(subprocess, 'Popen', lambda *a, **kw: pytest.fail('不应启动子进程'))
    for serial in (None, 'emulator-5554'):
        with ld.open_frames(tmp_path / 'adb.exe', serial) as reader:
            assert reader is None


@pytest.mark.parametrize('reply, expected', [('b"frame!"', b'frame!'), ('b"short"', None)])
def test_reader_never_reuses_a_frame_and_stops_on_truncation(monkeypatch, reply, expected):
    monkeypatch.setattr(ld, 'FRAME_SIZE', 6)
    code = (f'import sys\nfor i in range(2):\n'
            f' if sys.stdin.buffer.read(1)!=b"C": break\n'
            f' sys.stdout.buffer.write({reply});sys.stdout.buffer.flush()\n')
    process = subprocess.Popen([sys.executable, '-I', '-c', code], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    with closing(ld.FrameReader(process)) as reader:
        assert reader.capture(.5) == expected
        assert reader.capture(.5) is None
    assert not reader.reader.is_alive() and process.poll() is not None


@pytest.mark.parametrize('frames, expected', [('AAB', b'B'), ('AAAB', b'B'), ('AAAAB', None)])
def test_repeated_frame_can_recover_after_a_short_freeze_but_stops_on_a_stall(monkeypatch, frames, expected):
    monkeypatch.setattr(ld, 'FRAME_SIZE', 1)
    code = (f'import sys\nfor b in {frames!r}:\n'
            f' if sys.stdin.buffer.read(1)!=b"C": break\n'
            f' sys.stdout.buffer.write(b.encode());sys.stdout.buffer.flush()\n')
    process = subprocess.Popen([sys.executable, '-I', '-c', code], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    with closing(ld.FrameReader(process)) as reader:
        assert reader.capture(.5) == b'A'
        assert reader.capture(.5) == expected
        if expected is None:
            assert reader.failed
            assert reader.capture(.5) is None


def test_duplicate_does_not_extend_the_capture_deadline(monkeypatch):
    now = [0.0]
    budgets = []

    def read(timeout):
        budgets.append(timeout)
        now[0] += .3
        return b'A' if len(budgets) == 1 else b'B'

    monkeypatch.setattr(ld, 'time', SimpleNamespace(monotonic=lambda: now[0]))
    process = SimpleNamespace(stdin=BytesIO(), stdout=BufferedReader(BytesIO()))
    reader = ld.FrameReader(process)
    reader.reader.join(timeout=1)
    reader.frames = SimpleNamespace(get=read)
    reader.previous = hash(b'A')
    assert reader.capture(.5) is None
    assert budgets == pytest.approx([.5, .2])
    assert reader.previous is None
    assert reader.capture(.5) is None
    assert process.stdin.getvalue() == b'CC'


@pytest.mark.parametrize('timeout, refresh, expected, deadlines', [
    (.2, .05, b'B', [.2, .15]),
    (1., .18, b'B', [1., .95, .8]),
    (.15, .18, None, [.15, .1]),
    (.03, .05, None, [.03]),
])
def test_fast_duplicate_waits_for_refresh_within_the_original_budget(monkeypatch, timeout, refresh, expected, deadlines):
    now = [0.]
    budgets = []

    def advance(seconds):
        now[0] += seconds

    def read(timeout):
        budgets.append(timeout)
        advance(.01)
        return b'B' if now[0] >= refresh else b'A'

    monkeypatch.setattr(ld, 'time', SimpleNamespace(monotonic=lambda: now[0], sleep=advance))
    process = SimpleNamespace(stdin=BytesIO(), stdout=BufferedReader(BytesIO()))
    reader = ld.FrameReader(process)
    reader.reader.join(timeout=1)
    reader.frames = SimpleNamespace(get=read)
    reader.previous = hash(b'A')
    assert reader.capture(timeout) == expected
    assert budgets == pytest.approx(deadlines)
    assert process.stdin.getvalue() == b'C' * len(deadlines)
    assert now[0] <= timeout


@pytest.mark.parametrize('previous, timeout, refreshed, expected, attempts', [
    (bytes(12), 1., True, b'B'*12, [0., .05, .20, .75]),
    (bytes(12), 1., False, None, [0., .05, .20, .75]),
    (bytes(12), .6, True, None, [0., .05, .20]),
    (bytes(11)+b'A', 1., True, None, [0., .05, .20]),
])
def test_black_transition_may_refresh_once_within_the_existing_deadline(
        monkeypatch, previous, timeout, refreshed, expected, attempts):
    now = [0.]
    reads = []

    def read(timeout):
        reads.append(now[0])
        return b'B'*12 if refreshed and now[0] >= .5 else previous

    def advance(seconds):
        now[0] += seconds

    monkeypatch.setattr(ld, 'time', SimpleNamespace(monotonic=lambda: now[0], sleep=advance))
    reader = ld.FrameReader(SimpleNamespace(stdin=BytesIO(), stdout=BufferedReader(BytesIO())))
    reader.reader.join(timeout=1)
    reader.frames = SimpleNamespace(get=read)
    reader.previous = hash(previous)
    reader.was_black = not any(previous)
    assert reader.capture(timeout) == expected
    assert reads == pytest.approx(attempts)
    assert reader.previous == (hash(expected) if expected is not None else None)
    assert reader.failed == (expected is None)


def test_stalled_native_capture_is_closed_without_waiting_for_the_next_frame():
    process = subprocess.Popen([sys.executable, '-I', '-c', 'import time;time.sleep(30)'],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    with closing(ld.FrameReader(process)) as reader:
        assert reader.capture(.08) is None
    assert not reader.reader.is_alive() and process.poll() is not None


def test_late_helper_exit_does_not_block_on_stdout_or_hide_the_original_error():
    reading, release = Event(), Event()
    calls = []

    class Pipe(BytesIO):
        def peek(self, size):
            reading.set()
            release.wait(5)
            return b''

    def wait(timeout):
        calls.append(timeout)
        raise subprocess.TimeoutExpired('capture', timeout)

    proc = SimpleNamespace(stdin=BytesIO(), stdout=Pipe(), wait=wait, kill=lambda: calls.append('kill'))
    reader = ld.FrameReader(proc)
    try:
        assert reading.wait(1)
        with pytest.raises(LookupError, match='原错误'), closing(reader):
            raise LookupError('原错误')
        assert calls == [.5, 'kill', 1]
        assert proc.stdin.closed and not proc.stdout.closed
        assert reader.failed and reader.capture(.1) is None
    finally:
        release.set()
        reader.reader.join(1)
    assert proc.stdout.closed and not reader.reader.is_alive()


def test_late_helper_exit_during_recheck_preserves_adb_frame(monkeypatch):
    def wait(timeout):
        raise subprocess.TimeoutExpired('capture', timeout)

    reader = ld.FrameReader(SimpleNamespace(stdin=BytesIO(), stdout=BufferedReader(BytesIO()), wait=wait, kill=lambda: None))
    monkeypatch.setattr(ld, 'open_frames', lambda *args: closing(reader))
    client = AdbClient(Path('adb.exe'), 'emulator-5556')
    monkeypatch.setattr(client, '_adb_battle_screenshot', lambda: b'new-adb-frame')
    with client.battle_capture(lambda frame: False):
        assert client.battle_screenshot() == b'new-adb-frame'
        assert client._battle_reader is None
    assert reader.failed and reader.process.stdout.closed


class StubReader:
    def __init__(self):
        self.budgets = []

    def capture(self, timeout):
        self.budgets.append(timeout)
        data = np.zeros((1080, 1920, 3), np.uint8)
        data[-1, 0] = [10, 120, 225]
        return data.tobytes()


def test_native_flips_bgr_checks_first_frame_and_releases_on_exception(monkeypatch):
    reader = StubReader()
    monkeypatch.setattr(ld, 'open_frames', lambda *a: nullcontext(reader))
    client = AdbClient(Path('adb.exe'))
    checks = []

    def verify(data):
        checks.append(data)
        image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        assert image[0, 0].tolist() == [10, 120, 225] and not image[-1, 0].any()
        return True

    with pytest.raises(RuntimeError, match='模拟中断'), client.battle_capture(verify):
        first = client.battle_screenshot()
        assert first.startswith(b'BM')
        assert first == client.battle_screenshot()
        assert checks == [first] and reader.budgets == [3, 1]
        raise RuntimeError('模拟中断')
    assert client._battle_reader is None


def test_native_battle_wraps_bottom_up_pixels_without_reencoding(monkeypatch):
    image = np.random.default_rng(13).integers(0, 256, (1080, 1920, 3), dtype=np.uint8)
    expected = cv2.imencode('.bmp', image)[1].tobytes()
    pixels = np.ascontiguousarray(image[::-1]).tobytes()
    reader = SimpleNamespace(capture=lambda timeout: pixels)
    monkeypatch.setattr(ld, 'open_frames', lambda *a: nullcontext(reader))
    monkeypatch.setattr(cv2, 'imencode', lambda *a: pytest.fail('战斗截图不应重复编码'))
    client = AdbClient(Path('adb.exe'))
    with client.battle_capture(lambda frame: True):
        assert client.battle_screenshot() == expected


@pytest.mark.parametrize('failure', ['orientation', 'missing', 'short'])
def test_native_bad_orientation_or_lost_frame_reacquires_with_adb(monkeypatch, failure):
    reader = StubReader()
    if failure == 'short':
        reader.capture = lambda timeout: b'incomplete'
    elif failure == 'missing':
        reader.capture = lambda timeout: None
    monkeypatch.setattr(ld, 'open_frames', lambda *a: nullcontext(reader))
    calls = []

    def fallback(command):
        calls.append(command)
        return 0, b'new-adb-frame', b''

    client = AdbClient(Path('adb.exe'), 'emulator-5556', run_binary=fallback)
    with client.battle_capture(lambda png: failure != 'orientation'):
        assert client.battle_screenshot() == b'new-adb-frame'
        assert client._battle_reader is None
    assert calls == [['adb.exe', '-s', 'emulator-5556', 'exec-out', 'screencap'],
                     ['adb.exe', '-s', 'emulator-5556', 'exec-out', 'screencap', '-p']]


@pytest.mark.parametrize('active', [True, False])
def test_room_capture_only_replaces_room_snapshots_and_always_releases(monkeypatch, active):
    reader = StubReader()
    monkeypatch.setattr(ld, 'open_frames', lambda *a: nullcontext(reader))
    commands = []

    def adb(command):
        commands.append(command)
        return 0, b'adb', b''

    client = AdbClient(Path('adb.exe'), run_binary=adb)
    assert client.screenshot() == b'adb'
    with pytest.raises(RuntimeError, match='停止复查'), client.secret_room_capture(lambda png: active):
        first = client.screenshot()
        assert (first != b'adb') == active
        if active:
            assert first.startswith(b'\x89PNG')
        assert client.screenshot() == first
        raise RuntimeError('停止复查')
    assert client.screenshot() == b'adb'
    assert reader.budgets == ([3, 1] if active else [3])
    assert len(commands) == (2 if active else 4)
    assert client._battle_reader is None
    # 房间复查和战斗的首帧各自确认。战斗中显式切回普通截图时必须用 ADB。
    with client.battle_capture(lambda png: True):
        assert client.screenshot() == b'adb'
        assert client.battle_screenshot() != b'adb'
    assert reader.budgets[-1] == 3


@pytest.mark.parametrize('fault', ['none', 'changed_adb', 'changed_native', 'no_refresh', 'no_reader'])
@pytest.mark.parametrize('first', ['verified', 'missing', 'unconfirmed'])
def test_battle_recovers_once_only_after_adb_and_a_fresh_native_match(monkeypatch, fault, first):
    client = AdbClient(Path('adb.exe'))
    opened, checked, reads, closed = [], [], [], []
    # 无论开头还是中途出错，第二条通道都必须先丢弃一张，不能直接按初始画面出招。
    pixel = bytes(ld.FRAME_SIZE)
    initial = iter([None] if first == 'missing' else [pixel, None])
    resumed = iter([pixel, None if fault == 'no_refresh' else pixel, None])

    @contextmanager
    def source(*args):
        generation = len(opened)
        assert generation == len(closed) < 2
        opened.append(generation)

        def capture(timeout):
            reads.append((generation, timeout))
            return next(resumed if generation else initial)

        try:
            yield None if generation and fault == 'no_reader' else SimpleNamespace(capture=capture)
        finally:
            closed.append(generation)

    def verify(frame):
        if frame.startswith(b'BM'):
            checked.append('initial' if len(opened) == 1 else 'fresh')
            return first == 'verified' if len(opened) == 1 else fault != 'changed_native'
        checked.append('adb')
        return fault != 'changed_adb'

    monkeypatch.setattr(ld, 'open_frames', source)
    monkeypatch.setattr(client, '_adb_battle_screenshot', lambda: b'confirmed-by-adb')
    with client.battle_capture(verify):
        if first == 'verified':
            assert client.battle_screenshot().startswith(b'BM')
        assert client.battle_screenshot() == b'confirmed-by-adb'
        assert client.battle_screenshot().startswith(b'BM') == (fault == 'none')
        assert client.battle_screenshot() == b'confirmed-by-adb'
        assert client.battle_screenshot() == b'confirmed-by-adb'
    assert opened == closed == ([0] if fault == 'changed_adb' else [0, 1])
    expected = ['adb'] if first == 'missing' else ['initial', 'adb']
    assert checked == expected + (['fresh'] if fault in ('none', 'changed_native') else [])
    if fault == 'none':
        original = [(0, 3), (0, 1)] if first == 'verified' else [(0, 3)]
        assert reads == original + [(1, 1), (1, 3), (1, 1)]
    assert client._battle_reader is None and client._restart_battle_capture is None


def test_expiry_while_rechecking_adb_frame_prevents_a_new_reader(monkeypatch):
    now = [0]
    reader = StubReader()
    starts = []
    frames = iter([bytes(ld.FRAME_SIZE), None])
    reader.capture = lambda timeout: next(frames)
    client = AdbClient(Path('adb.exe'))
    monkeypatch.setattr(ld, 'open_frames', lambda *args: starts.append(1) or nullcontext(reader))
    monkeypatch.setattr(client, '_adb_battle_screenshot', lambda: b'adb')

    def verify(frame):
        if frame == b'adb':
            now[0] = 1
        return True

    with pytest.raises(DailyDeadlineExceeded):
        with execution_scope(1., clock=lambda: now[0]), client.battle_capture(verify):
            assert client.battle_screenshot().startswith(b'BM')
            client.battle_screenshot()
            pytest.fail('超过截止时间后不能返回旧画面')
    assert starts == [1]


def test_room_does_not_reopen_a_stream_that_stops_after_verification(monkeypatch):
    reader = StubReader()
    starts = []
    results = iter([bytes(ld.FRAME_SIZE), None])
    reader.capture = lambda timeout: next(results)
    monkeypatch.setattr(ld, 'open_frames', lambda *args: starts.append(1) or nullcontext(reader))
    client = AdbClient(Path('adb.exe'), run_binary=lambda args: (0, b'adb', b''))
    with client.secret_room_capture(lambda png: True):
        assert client.screenshot().startswith(b'\x89PNG')
        assert client.screenshot() == b'adb'
        assert client.screenshot() == b'adb'
    assert starts == [1]


def test_native_shares_deadline_and_cannot_retry_after_expiry(monkeypatch):
    now = [0]
    reader = StubReader()

    def time_out(timeout):
        assert timeout == .4
        now[0] += timeout

    reader.capture = time_out
    monkeypatch.setattr(ld, 'open_frames', lambda *a: nullcontext(reader))
    client = AdbClient(Path('adb.exe'), run_binary=lambda args: pytest.fail('超时后不得重试'))
    with pytest.raises(DailyDeadlineExceeded):
        with execution_scope(.4, clock=lambda: now[0]), client.battle_capture(lambda data: True):
            client.battle_screenshot()
