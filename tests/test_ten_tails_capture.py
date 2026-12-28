"""团本取图只使用单帧和假设备，测试不会接入雷电。"""
from contextlib import closing, contextmanager, nullcontext
from io import BufferedReader, BytesIO
from mmap import mmap
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from naruto_daily.common import ldplayer_capture as ld, visual
from naruto_daily.common.adb_client import AdbClient, AdbError, AdbScreenshotInterrupted
from naruto_daily.common.execution import DailyDeadlineExceeded, execution_scope, stage_timeout
from naruto_team_raid import capture, vision
from naruto_team_raid.ten_tails.raid import Raid
from naruto_team_raid.vision import Frame


@pytest.fixture
def live(tmp_path, monkeypatch):
    folder = tmp_path / '团本临时截图'
    monkeypatch.setattr(capture, 'LIVE_DIR', folder)
    return folder


def picture():
    image = np.zeros((1080, 1920, 3), np.uint8)
    image[:300] = (10, 145, 230)
    image[800:] = (212, 0, 50)
    return image


def png(image):
    return cv2.imencode('.png', image)[1].tobytes()


def test_current_frame_is_read_from_disk_without_filling_shared_cache(live, monkeypatch):
    frames = iter([png(picture()), png(255 - picture())])
    client = SimpleNamespace(screenshot=lambda: next(frames))
    reads = []

    def decode(data):
        assert isinstance(data, mmap)
        reads.append(data)
        return visual.decode_frame_once(data)

    monkeypatch.setattr(capture, 'decode_frame_once', decode)
    before = visual._decode_frame.cache_info()
    assert Frame.capture(client).bgr[0, 0].tolist() == [10, 145, 230]
    assert Frame.capture(client).bgr[0, 0].tolist() == [245, 110, 25]
    assert len(reads) == 2 and all(data.closed for data in reads)
    assert visual._decode_frame.cache_info() == before
    assert not list(live.iterdir())


@pytest.mark.parametrize('deadline,failures', [(30, 1), (30, 2), (2, 1)])
def test_stalled_adb_screenshot_retries_only_the_read_within_the_task_budget(live, monkeypatch, deadline, failures):
    now = [0.]
    timeouts = []

    def run(command, *, timeout, **kwargs):
        assert command[-3:] == ['exec-out', 'screencap', '-p']
        timeouts.append(timeout)
        if len(timeouts) <= failures:
            now[0] += timeout
            raise subprocess.TimeoutExpired(command, timeout)
        return subprocess.CompletedProcess(command, 0, png(picture()), b'')

    monkeypatch.setattr(subprocess, 'run', run)
    client = AdbClient(Path('adb'), 'unit-test')
    expected = pytest.raises(DailyDeadlineExceeded) if deadline == 2 else nullcontext()
    with expected, execution_scope(deadline, clock=lambda: now[0]):
        if failures == 2:
            with pytest.raises(visual.VisualError, match='截图超时'):
                Frame.capture(client)
        else:
            assert Frame.capture(client).bgr[0, 0].tolist() == [10, 145, 230]
        assert stage_timeout(1) == deadline - 5 * failures
    assert timeouts == ([2] if deadline == 2 else [5, 5])
    assert not live.exists() or not list(live.iterdir())


@pytest.mark.parametrize('data', [b'bad png', b'', png(np.zeros((40, 80, 3), np.uint8))])
def test_failed_frame_does_not_survive_or_replace_a_new_capture(live, data):
    images = iter([png(picture()), data])
    client = SimpleNamespace(screenshot=lambda: next(images))
    Frame.capture(client)
    with pytest.raises(visual.VisualError):
        Frame.capture(client)
    assert not list(live.iterdir())


@pytest.mark.parametrize('exit_code', [-1, 0xFFFFFFFF])
def test_interrupted_raid_settlement_rechecks_screen_without_repeating_input(live, exit_code):
    from test_ten_tails import hall, picture as screen

    def full(frame):
        return 0, png(cv2.resize(frame.bgr, (1920, 1080), interpolation=cv2.INTER_NEAREST)), b''

    responses = iter([full(screen('victory', 'clear_time', 'back')), (exit_code, b'', b''),
                      full(hall()), full(screen('home_fixed', 'rewards'))])
    events = []

    def read(command):
        assert command[-3:] == ['exec-out', 'screencap', '-p']
        events.append('read')
        return next(responses)

    client = AdbClient(Path('adb'), 'test-device', run_binary=read)
    client.tap = lambda *point: events.append(point)
    assert Raid(client, iter(range(60)).__next__, lambda _: None).finish(practice=True) == 'cleared'
    assert events == ['read', (173, 1021), 'read', 'read', (1857, 51), 'read']


@pytest.mark.parametrize('code,stderr,attempts', [
    (0xFFFFFFFF, b'', 2), (0xFFFFFFFF, b'device offline', 1), (1, b'', 1),
])
def test_only_unexplained_minus_one_can_retry_and_never_more_than_once(live, code, stderr, attempts):
    calls = []

    def read(command):
        calls.append(command)
        return code, b'', stderr

    with pytest.raises(AdbError) as exc:
        Frame.capture(AdbClient(Path('adb'), 'test-device', run_binary=read))
    assert len(calls) == attempts
    assert isinstance(exc.value, AdbScreenshotInterrupted) == (attempts == 2)


def test_write_failure_stops_instead_of_using_another_drive(live):
    live.write_text('occupied')
    with pytest.raises(visual.VisualError, match='读写失败'):
        Frame.capture(SimpleNamespace(screenshot=lambda: png(picture())))
    assert live.read_text() == 'occupied'


def test_no_e_drive_never_writes_to_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(capture, 'LIVE_DIR', Path('relative'))
    before = set(tmp_path.iterdir())
    image = capture.read_screen(SimpleNamespace(screenshot=lambda: png(picture())))
    assert np.array_equal(image, picture())
    assert set(tmp_path.iterdir()) == before


def test_native_capture_is_upright_and_falls_back_to_new_png_once_broken(live):
    images = iter([picture()[::-1].tobytes(), b'short'])
    reader = SimpleNamespace(capture=lambda timeout: next(images), failed=False, previous=None, was_black=False)
    client = SimpleNamespace(screenshot=lambda: png(255 - picture()))
    assert np.array_equal(capture.read_screen(client, reader), picture())
    assert np.array_equal(capture.read_screen(client, reader), 255 - picture())
    assert reader.failed
    assert np.array_equal(capture.read_screen(client, reader), 255 - picture())
    assert not list(live.iterdir())


def test_native_saves_only_recognition_size_and_matches_adb_pixels(live, monkeypatch):
    image = picture()
    image[302:722:3, 71:1556:2] = (152, 78, 9)
    raw = image[::-1].tobytes()
    reader = SimpleNamespace(capture=lambda timeout: raw, failed=False, previous=None, was_black=False)
    shapes = []

    def decode(data):
        assert isinstance(data, mmap)
        result = visual.decode_frame_once(data)
        shapes.append(result.shape[:2])
        return result

    monkeypatch.setattr(capture, 'decode_frame_once', decode)
    native = Frame.capture(None, reader)
    adb = Frame.capture(SimpleNamespace(screenshot=lambda: png(image)))
    assert shapes == [(810, 1440), (1080, 1920)]
    assert np.array_equal(native.bgr, adb.bgr)
    assert np.array_equal(native.mask, adb.mask)
    assert not list(live.iterdir())


def test_bad_native_frame_cannot_disguise_wrong_adb_resolution(live):
    reader = SimpleNamespace(capture=lambda timeout: b'short', failed=False, previous=None)
    client = SimpleNamespace(screenshot=lambda: png(picture()[:810, :1440]))
    with pytest.raises(visual.VisualError, match='1920×1080'):
        Frame.capture(client, reader)
    assert reader.failed and not list(live.iterdir())


def test_native_timeout_respects_task_deadline_before_fallback(live):
    now = [0.]

    def stall(timeout):
        assert timeout == .25
        now[0] += timeout

    reader = SimpleNamespace(capture=stall, failed=False, previous=None)
    with pytest.raises(DailyDeadlineExceeded), execution_scope(.25, clock=lambda: now[0]):
        capture.read_screen(None, reader)
    assert not live.exists()


def test_reopen_a_working_reader_after_one_adb_check_but_do_not_loop_on_startup(live, monkeypatch):
    raw = picture()[::-1].tobytes()
    sources = iter([(raw, None), (raw, None), (None,)])
    events = []

    @contextmanager
    def open_frames(adb, serial):
        images = iter(next(sources))
        events.append('open')
        try:
            yield SimpleNamespace(capture=lambda timeout: next(images), failed=False, previous=None, was_black=False)
        finally:
            events.append('close')

    monkeypatch.setattr(vision, 'open_frames', open_frames)
    client = AdbClient(Path('adb.exe'))
    fallback = png(255 - picture())
    client.screenshot = lambda: events.append('adb') or fallback
    with vision.live_frames(SimpleNamespace(client=client)) as read:
        assert [int(read().bgr[0, 0, 0]) for _ in range(7)] == [10, 245, 10, 245, 245, 245, 245]
    assert events == ['open', 'adb', 'close', 'open', 'adb', 'close', 'open', 'adb', 'close', 'adb', 'adb']
    assert not list(live.iterdir())


def test_native_startup_recovers_after_cooldown_without_blocking_adb(live, monkeypatch):
    now = [0.]
    starts = []
    monkeypatch.setattr(vision, 'monotonic', lambda: now[0])

    @contextmanager
    def open_frames(adb, serial):
        starts.append(now[0])
        data = picture()[::-1].tobytes() if len(starts) > 1 else None
        yield SimpleNamespace(capture=lambda timeout: data, failed=False, previous=None, was_black=False)

    monkeypatch.setattr(vision, 'open_frames', open_frames)
    client = AdbClient(Path('adb.exe'))
    client.screenshot = lambda: png(255 - picture())
    with vision.live_frames(SimpleNamespace(client=client)) as read:
        assert read().bgr[0, 0, 0] == 245
        assert read().bgr[0, 0, 0] == 245
        now[0] = 14.9
        assert read().bgr[0, 0, 0] == 245
        now[0] = 15
        assert read().bgr[0, 0, 0] == 10
    assert starts == [0, 15]
    assert not list(live.iterdir())


@pytest.mark.parametrize('lists,exited', [
    (['NAME\nsystem_server\ncom.android.launcher3\n'] * 2, True),
    (['NAME\nsystem_server\ncom.tencent.KiHan:push\n'] * 2, True),
    (['NAME\nsystem_server\ncom.tencent.KiHan\n'], False),
    (['NAME\nsystem_server\n', 'NAME\nsystem_server\ncom.tencent.KiHan\n'], False),
    ([''], False),
    (['NAME\n'], False),
    ([None], False),
])
def test_game_exit_needs_two_valid_process_lists_after_capture_loss(live, monkeypatch, lists, exited):
    from naruto_team_raid import RaidGameExited
    from naruto_daily.common.adb_client import CommandResult

    commands = []
    def run(command):
        commands.append(command)
        output = lists[len(commands) - 1]
        return CommandResult(int(output is None), output or '', '')

    client = AdbClient(Path('adb.exe'), 'emulator-5556', run_command=run, game_package='com.tencent.KiHan')
    client.screenshot = lambda: png(picture())
    monkeypatch.setattr(vision, 'open_frames', lambda *_: nullcontext(None))
    raid = SimpleNamespace(client=client, pause=lambda _: None)
    expected = pytest.raises(RaidGameExited, match='游戏进程已退出') if exited else nullcontext()
    with expected, vision.live_frames(raid) as read:
        read()
        read()
    assert len(commands) == len(lists)
    assert all(cmd[1:] == ['-s', 'emulator-5556', 'shell', 'ps', '-A', '-o', 'NAME'] for cmd in commands)
    assert raid._read_frame is None and not list(live.iterdir())


def test_matching_rechecks_black_frame_and_recognizes_battle_without_clicking_twice(live, monkeypatch):
    events = []
    screen = np.zeros((810, 1440, 3), np.uint8)
    x, y = vision.ORIGINS['skip']
    skip = vision.markers()['skip']
    h, w = skip.shape
    screen[y:y + h, x:x + w] = skip[:, :, None] * 255
    fresh = png(cv2.resize(screen, (1920, 1080), interpolation=cv2.INTER_NEAREST))

    @contextmanager
    def open_frames(adb, serial):
        events.append('open')
        try:
            yield SimpleNamespace(capture=lambda timeout: bytes(ld.FRAME_SIZE), failed=False,
                                  previous=None, was_black=True)
        finally:
            events.append('close')

    monkeypatch.setattr(vision, 'open_frames', open_frames)
    client = AdbClient(Path('adb.exe'))
    client.screenshot = lambda: events.append('adb') or fresh
    client.tap = lambda *point: events.append(point)
    lobby = Frame(np.zeros_like(screen))
    lobby.page = 'teams'
    now = iter(range(100))
    assert Raid(client, lambda: next(now), lambda seconds: None).match(15, lobby)
    assert events == ['open', (1289, 885), 'adb', 'close']
    assert not list(live.iterdir())


def test_native_released_on_error_and_custom_client_keeps_checks(live, monkeypatch):
    events = []

    @contextmanager
    def open_frames(adb, serial):
        events.append((adb, serial))
        try:
            yield SimpleNamespace(capture=lambda timeout: picture()[::-1].tobytes(),
                                  failed=False, previous=None, was_black=False)
        finally:
            events.append('closed')

    monkeypatch.setattr(vision, 'open_frames', open_frames)
    client = AdbClient(Path('adb.exe'), 'emulator-5554')
    with pytest.raises(RuntimeError, match='结束'), vision.live_frames(SimpleNamespace(client=client)) as read:
        assert read().bgr[0, 0].tolist() == [10, 145, 230]
        raise RuntimeError('结束')
    assert events == [(client.adb_path, client.serial), 'closed']

    class GuardedClient(AdbClient):
        def screenshot(self):
            events.append('guard')
            return png(picture())

    guarded = GuardedClient(client.adb_path, client.serial)
    with vision.live_frames(SimpleNamespace(client=guarded, frame=lambda: Frame.capture(guarded))) as read:
        read()
    assert events[2:] == ['guard']


@pytest.mark.parametrize('serial, dimensions, expected', [
    (b'emulator-5556', b'1920,1080', (1, 1234)),
    (b'emulator-5554', b'1920,1080', None),
    (b'emulator-5556', b'1280,720', None),
])
def test_player_must_match_serial_and_resolution(monkeypatch, serial, dimensions, expected):
    listing = b'1,instance,with comma,100,200,1,1234,5678,' + dimensions + b',240'
    monkeypatch.setattr(subprocess, 'check_output', lambda cmd, **kw: listing if cmd[-1] == 'list2' else serial)
    assert ld._device(Path('ldconsole.exe'), 'emulator-5556') == expected


@pytest.mark.parametrize('frames, expected', [('AAB', b'B'), ('AAAA', None), ('A', None)])
def test_no_full_image_retained_or_replayed_by_reader(monkeypatch, frames, expected):
    monkeypatch.setattr(ld, 'FRAME_SIZE', 1)
    script = (f'import sys\nfor b in {frames!r}:\n'
              ' if sys.stdin.buffer.read(1)!=b"C":break\n'
              ' sys.stdout.buffer.write(b.encode());sys.stdout.buffer.flush()')
    child = subprocess.Popen([sys.executable, '-I', '-c', script], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    with closing(ld.FrameReader(child)) as reader:
        assert reader.capture(2) == b'A'
        assert isinstance(reader.previous, int)
        assert reader.capture(1) == expected
        if expected is None:
            assert reader.failed and reader.capture(1) is None
    assert child.poll() is not None and not reader.reader.is_alive()


@pytest.mark.parametrize('payload, reads', [(b'', []), (b'abcd', [4]), (b'ab', [4])])
def test_reader_does_not_reserve_an_idle_frame(monkeypatch, payload, reads):
    monkeypatch.setattr(ld, 'FRAME_SIZE', 4)
    requests = []

    class Pipe(BufferedReader):
        def read(self, size=-1):
            requests.append(size)
            return super().read(size)

    pipe = Pipe(BytesIO(payload))
    reader = ld.FrameReader(SimpleNamespace(stdout=pipe))
    reader.reader.join(timeout=1)
    assert pipe.closed and not reader.reader.is_alive()
    assert requests == reads
    if len(payload) == 4:
        assert reader.frames.get_nowait() == payload
    assert reader.frames.get_nowait() is None


def test_raid_reuses_reader_for_menu_match_battle_and_settlement(monkeypatch):
    events = []
    native = SimpleNamespace(failed=False, was_black=False)

    @contextmanager
    def open_frames(adb, serial):
        events.append('open')
        try:
            yield native
        finally:
            events.append('close')

    def scene(page=None, *, victory=False, stage=None):
        return SimpleNamespace(page=page, stage=stage, victory=victory, zero_clear_time=False, has=lambda *a: False)

    lobby = scene('teams')
    lobby.queued = False
    frames = iter([scene('ten'), lobby, scene(stage=3), scene(victory=True),
                   scene(victory=True), scene('home'), scene('home')])

    def capture(client, reader=None):
        events.append('native' if reader is native else 'adb')
        return next(frames)

    monkeypatch.setattr(vision, 'open_frames', open_frames)
    monkeypatch.setattr(Frame, 'capture', staticmethod(capture))
    client = AdbClient(Path('adb.exe'))
    client.tap = lambda *point: events.append(point)
    client.battle_taps = lambda _: nullcontext(None)
    raid = Raid(client, lambda: 0, lambda _: None)
    raid.enter = lambda frame, practice, retry: raid.frame()
    assert raid.run(60, practice=True) == 'cleared'
    assert events == ['open', 'native', 'native', (1289, 885), 'native',
                      'native', 'native', (173, 1021), 'native', 'close']
    assert raid.frame().page == 'home'
    assert events[-1] == 'adb'


@pytest.mark.parametrize('page', ['cost', 'free', 'leave', 'expired_room', 'missions', 'collect'])
def test_dialog_rechecked_with_adb_uses_latest_page_and_releases_reader(monkeypatch, page):
    native = SimpleNamespace(failed=False, was_black=False)
    client = AdbClient(Path('adb.exe'))
    raid = Raid(client, lambda: 0, lambda _: None)
    reads = []

    def capture(client, reader=None):
        reads.append(reader)
        return SimpleNamespace(page=page if reader is native else 'host')

    monkeypatch.setattr(Frame, 'capture', staticmethod(capture))
    monkeypatch.setattr(vision, 'open_frames', lambda adb, serial: nullcontext(native))
    with pytest.raises(RuntimeError, match='暂停'), vision.live_frames(raid):
        assert raid.frame().page == 'host'
        raise RuntimeError('暂停')
    assert reads == [native, None]
    assert raid._read_frame is None


def test_no_native_reader_uses_only_one_adb_capture_per_confirmation(monkeypatch):
    reads = []
    client = AdbClient(Path('adb.exe'))
    raid = Raid(client, lambda: 0, lambda _: None)
    monkeypatch.setattr(vision, 'open_frames', lambda adb, serial: nullcontext(None))
    monkeypatch.setattr(Frame, 'capture', staticmethod(
        lambda client, reader=None: reads.append(reader) or SimpleNamespace(page='free')))
    with vision.live_frames(raid):
        assert raid.frame().page == 'free'
    assert reads == [None]


@pytest.mark.parametrize('error', [visual.VisualError('暂时无法读取当前帧'), AdbError('设备暂时离线'),
                                   subprocess.TimeoutExpired('screencap', 5)])
def test_formal_capture_retries_only_the_observation_and_verifies_native_mission(monkeypatch, error):
    native = SimpleNamespace(failed=False, was_black=False)
    client = AdbClient(Path('adb.exe'))
    elapsed = []
    raid = Raid(client, lambda: sum(elapsed), elapsed.append)
    raid.formal = True
    reads = []

    def capture(client, reader=None):
        reads.append(reader)
        if len(reads) == 1:
            raise error
        return SimpleNamespace(page='missions' if reader is native else 'teams')

    monkeypatch.setattr(Frame, 'capture', staticmethod(capture))
    monkeypatch.setattr(vision, 'open_frames', lambda adb, serial: nullcontext(native))
    with execution_scope(5, clock=raid.clock, sleep=raid.sleep), vision.live_frames(raid) as read:
        assert read().page == 'teams'
    assert reads == [native, native, None]
    assert elapsed == [1]


@pytest.mark.parametrize('recover', [True, False])
def test_formal_mission_screenshots_survive_multiple_adb_interruptions(live, monkeypatch, recover):
    from naruto_team_raid.missions import read_missions
    from test_team_raid_missions import BULK, FIRST, panel
    from test_ten_tails import lobby, picture as screen

    def full(frame):
        return 0, png(cv2.resize(frame.bgr, (1920, 1080), interpolation=cv2.INTER_NEAREST_EXACT)), b''

    responses = iter([full(screen('claim_dialog', 'collect')), full(lobby())])
    reads, elapsed, taps = [], [], []

    def read(command):
        reads.append(sum(elapsed))
        if not recover or len(reads) <= 6:
            return -1, b'', b''
        return next(responses)

    monkeypatch.setattr(vision, 'open_frames', lambda adb, serial: nullcontext(None))
    client = AdbClient(Path('adb'), 'test-device', run_binary=read)
    client.tap = lambda *point: taps.append(point)
    raid = Raid(client, lambda: sum(elapsed), elapsed.append)
    raid.formal = True
    expected = nullcontext() if recover else pytest.raises(DailyDeadlineExceeded)
    with expected, execution_scope(6, clock=raid.clock, sleep=raid.sleep), vision.live_frames(raid):
        assert read_missions(raid, panel(1, 2)).page == 'teams'
    assert taps == ([FIRST, BULK] if recover else [FIRST])
    assert max(reads) < 6 and raid.clock() == (4 if recover else 6)
