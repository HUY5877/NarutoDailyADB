"""按帧运行真实的秘境循环，不给设备下发实际输入。"""
from contextlib import contextmanager
from threading import Event, current_thread
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from naruto_daily.common.execution import DailyDeadlineExceeded, execution_scope
from naruto_daily.common.recognition import ImageRecognition
from naruto_daily.common.visual import NonRetryableVisualError, TemplateConfigurationError, VisualError
from naruto_daily.runner import ActionRunner
from naruto_daily.secret_realm.boss_detection import poison_boss_visible
from naruto_daily.secret_realm.combat import DEFEAT, VICTORY, run_battle
from naruto_daily.secret_realm.handler import _ninja_selection_end, finish_secret_result
from naruto_daily.secret_realm.hud import gray_frame
from naruto_daily.secret_realm.result_detection import failure_animation_pending, reward_under_lightning, secret_failure_visible
from naruto_daily.secret_realm.pre_battle import prepare_secret_battle
from naruto_daily.secret_realm.strategy import Strategy
from test_secret_realm import secret_action
from secret_frames import PATCHES, ROOT


def png(image):
    return cv2.imencode('.png', image)[1].tobytes()


def fixture(name):
    return (ROOT / f'tests/fixtures/secret_{name}.png').read_bytes()


def battle_frame(realm='落岩秘境', *, pending=False, victory=False, controls=False, serial=0):
    im = np.zeros((540, 960), np.uint8)
    im[0, 0] = serial
    if controls:
        im[40:70, 424:490] = PATCHES['timer']
        im[182:256, 824:911] = PATCHES['help']
    if realm:
        im[:45, 420:540] = PATCHES[realm]
    if pending:
        im[105:149, 250:695] = cv2.cvtColor(PATCHES['pending'], cv2.COLOR_BGR2GRAY)
    if victory:
        im[78:273, 320:650] = PATCHES['win']
    full = cv2.resize(im, (1920, 1080), interpolation=cv2.INTER_NEAREST)
    pause = cv2.imdecode(np.frombuffer((ROOT/'assets/secret_battle_pause.png').read_bytes(), np.uint8),
                         cv2.IMREAD_GRAYSCALE)
    h, w = pause.shape
    full[19:19+h, 1840:1840+w] = pause
    if realm == '阴阳秘境' and not victory:
        full = cv2.cvtColor(full, cv2.COLOR_GRAY2BGR)
        full[210:298, 500:1390] = cv2.resize(PATCHES['white'], (890, 88), interpolation=cv2.INTER_NEAREST)
    return png(full)


class Device:
    def __init__(self, *frames, latency=.55):
        self.frames = iter(frames)
        self.last = None
        self.latency = latency
        self.index = self.time = 0
        self.sent = []
        self.closed = 0

    def clock(self):
        return self.time

    def sleep(self, seconds):
        self.time += seconds

    def screenshot(self):
        self.last = next(self.frames, self.last)
        self.index += 1
        self.time += self.latency
        return self.last

    def tap(self, x, y):
        self.sent.append((self.index, 'tap', (x, y)))

    def swipe(self, *coords):
        self.sent.append((self.index, 'swipe', coords))
        self.time += coords[-1]/1000

    @contextmanager
    def battle_taps(self, points):
        def tap(can_send):
            if not can_send():
                return False
            self.sent.append((self.index, 'batch', points))
            return True
        try:
            yield tap
        finally:
            self.closed += 1


def play(device, **kwargs):
    return run_battle(device, secret_action()['battle'], asset_root=ROOT, sleep=device.sleep,
                      clock=device.clock, end_detector=_ninja_selection_end, **kwargs)


@pytest.mark.parametrize('interrupt', [False, True])
def test_battle_drops_decoded_frames_on_completion_and_error(interrupt):
    from naruto_daily.common.visual import _decode_frame

    device = Device(battle_frame(), battle_frame(victory=True))

    def check(png):
        assert _decode_frame.cache_info().currsize > 0
        if interrupt:
            raise NonRetryableVisualError('取消战斗')

    if interrupt:
        with pytest.raises(NonRetryableVisualError, match='取消战斗'):
            play(device, before_attack=check)
    else:
        assert play(device, before_attack=check).end_target == VICTORY
    assert _decode_frame.cache_info().currsize == 0


def test_next_capture_releases_last_battle_frame():
    from naruto_daily.common.visual import _decode_frame

    class Probe(Device):
        def screenshot(self):
            if self.index:
                assert _decode_frame.cache_info().currsize == 0
            return super().screenshot()

    device = Probe(battle_frame(), battle_frame(serial=1), battle_frame(victory=True))
    assert play(device).end_target == VICTORY
    assert device.index == 3


@pytest.mark.parametrize('ok', [True, False])
def test_windows_memory_counts_available_pages_and_commit_headroom(monkeypatch, ok):
    from naruto_daily.secret_realm import memory

    def read(pointer, size):
        info = pointer._obj
        assert info.cb == size == (104 if memory.ctypes.sizeof(memory.ctypes.c_size_t) == 8 else 56)
        info.PageSize = 4096
        info.PhysicalAvailable = 1024 * 1024
        info.CommitLimit, info.CommitTotal = 5_000_000, 4_737_856
        return ok

    psapi = SimpleNamespace(GetPerformanceInfo=read)
    monkeypatch.setattr(memory, 'sys', SimpleNamespace(platform='win32'))
    monkeypatch.setattr(memory.ctypes, 'windll', SimpleNamespace(psapi=psapi), raising=False)
    assert memory._windows_memory_mib() == ((4096, 1024) if ok else None)


def test_windows_commit_pressure_stops_input_and_releases_controls(monkeypatch):
    from naruto_daily.secret_realm import memory
    device = Device(battle_frame('罡体秘境'), latency=1.)
    samples = iter([(4096, 1500), (4096, 1400), (4096, 1300), (4096, 511), (4096, 490)])
    checks = []

    def measure():
        checks.append((device.index, device.time))
        return next(samples)

    monkeypatch.setattr(memory, '_windows_memory_mib', measure)
    with pytest.raises(NonRetryableVisualError, match='Windows.*提交余量 490 MiB.*停止战斗输入'):
        play(device)
    assert device.sent and device.closed > 0
    assert checks[3][1] - checks[1][1] < 5
    assert checks[4][1] - checks[3][1] == pytest.approx(1)
    assert device.index == checks[3][0] == checks[4][0] == 3


@pytest.mark.parametrize('samples', [[None], [(255, 4096), (256, 512)]])
def test_windows_memory_unknown_or_recovered_checks_next_frame(monkeypatch, samples):
    from naruto_daily.secret_realm import memory
    device = Device(battle_frame('水牢秘境'), battle_frame('水牢秘境', victory=True))
    readings = iter([(4096, 1500), *samples])
    monkeypatch.setattr(memory, '_windows_memory_mib', lambda: next(readings))
    assert play(device).end_target == VICTORY
    assert not device.sent and device.index == 2
    assert device.time >= len(samples)-1


def test_low_commit_while_loading_prevents_even_the_first_capture(monkeypatch):
    from naruto_daily.secret_realm import memory

    device = Device(battle_frame())
    monkeypatch.setattr(memory, '_windows_memory_mib', lambda: (8192, 400))
    with pytest.raises(NonRetryableVisualError, match='Windows.*停止战斗输入'):
        play(device)
    assert device.index == 0 and not device.sent


def test_memory_recovery_after_loading_timeout_takes_no_frame(monkeypatch):
    from naruto_daily.secret_realm import memory

    device = Device(battle_frame())
    battle = dict(secret_action()['battle'], start_timeout_seconds=.5)
    samples = iter([(8192, 500), (8192, 800)])
    monkeypatch.setattr(memory, '_windows_memory_mib', lambda: next(samples))
    with pytest.raises(NonRetryableVisualError, match='秘境观察超时'):
        run_battle(device, battle, asset_root=ROOT, sleep=device.sleep, clock=device.clock)
    assert device.index == 0 and not device.sent


def test_capture_retry_checks_commit_before_allocating_another_frame(monkeypatch):
    from naruto_daily.secret_realm import memory

    class Retry(Device):
        def screenshot(self):
            frame = super().screenshot()
            if self.index == 2:
                raise VisualError('需要重新截图')
            return frame

    device = Retry(battle_frame(), battle_frame(serial=1), battle_frame(victory=True))
    samples = iter([(4096, 2000), (4096, 1900), (4096, 440), (4096, 310)])
    monkeypatch.setattr(memory, '_windows_memory_mib', lambda: next(samples))
    with pytest.raises(NonRetryableVisualError, match='提交余量 310 MiB'), \
            execution_scope(15, clock=device.clock, sleep=device.sleep):
        play(device)
    assert device.index == 2 and not device.sent


def test_recovered_commit_uses_new_result_frame_without_extra_android_poll(monkeypatch):
    from naruto_daily.secret_realm import memory

    device = Device(battle_frame('罡体秘境'), battle_frame('罡体秘境', serial=1),
                    battle_frame('罡体秘境', serial=2), battle_frame('罡体秘境', victory=True), latency=1.)
    guest_at = []

    def android():
        guest_at.append(device.index)
        return 4096, 1800

    device.android_memory_mib = android
    samples = iter([(8192, 2100), (8192, 1700), (8192, 1300), (8192, 400), (8192, 2048)])
    monkeypatch.setattr(memory, '_windows_memory_mib', lambda: next(samples))
    assert play(device).end_target == VICTORY
    assert guest_at == [1]
    assert device.index == 4 and device.sent and {i for i, *_ in device.sent} == {3}


def test_android_memory_decline_releases_controls_and_stops_before_the_next_frame():
    device = Device(battle_frame('罡体秘境'))
    samples = iter([(1999, 440), (1999, 166), (1999, 120)])
    checks = []

    def measure():
        checks.append((device.index, device.time))
        return next(samples)

    device.android_memory_mib = measure
    with pytest.raises(NonRetryableVisualError, match='复查剩余 120 MiB.*停止战斗输入'):
        play(device)
    assert device.sent and device.closed > 0
    assert checks[1][1] - checks[0][1] >= 5
    assert checks[2][1] - checks[1][1] == pytest.approx(1)
    assert device.index == checks[1][0] == checks[2][0]


def test_recovered_android_memory_requires_fresh_foreground_before_input():
    device = Device(battle_frame('水牢秘境'), battle_frame('水牢秘境', victory=True))
    samples = iter([(3945, 180), (3945, 320)])
    device.android_memory_mib = lambda: next(samples)
    assert play(device).end_target == VICTORY
    assert not device.sent and device.index == 2


@pytest.mark.parametrize('detect', [gray_frame, _ninja_selection_end, secret_failure_visible, poison_boss_visible])
def test_out_of_memory_is_not_a_missing_marker(monkeypatch, detect):
    error = cv2.error('out of memory')
    error.code = cv2.Error.StsNoMem

    def fail(*args):
        raise error

    monkeypatch.setattr(cv2, 'imdecode', fail)
    with pytest.raises(cv2.error) as caught:
        detect(b'uncached frame for memory check')
    assert caught.value is error


def test_failed_allocation_during_defeat_check_stops_combat(monkeypatch):
    from naruto_daily.secret_realm.result_detection import _failure_templates

    device = Device(battle_frame(), battle_frame(victory=True))
    match = cv2.matchTemplate
    failure = _failure_templates()[0]

    def detect(image, template, *args, **kwargs):
        if template is failure:
            error = cv2.error('out of memory')
            error.code = cv2.Error.StsNoMem
            raise error
        return match(image, template, *args, **kwargs)

    monkeypatch.setattr(cv2, 'matchTemplate', detect)
    with pytest.raises(cv2.error, match='out of memory'):
        play(device)
    assert device.index == 1 and not device.sent


def test_both_end_checks_finish_on_the_same_frame_before_any_input(monkeypatch):
    frame = battle_frame()
    device = Device(frame)
    ready = Event()
    threads = []

    def defeat(data):
        threads.append(current_thread())
        assert data is frame and ready.wait(4)
        assert device.index == 1 and not device.sent
        return True

    def victory(gray):
        threads.append(current_thread())
        ready.set()
        return True

    monkeypatch.setattr('naruto_daily.secret_realm.combat.secret_failure_visible', defeat)
    monkeypatch.setattr('naruto_daily.secret_realm.combat.victory_animation', victory)
    assert play(device).end_target == DEFEAT
    assert len(set(threads)) == 2 and all(not thread.is_alive() for thread in threads)
    assert not device.sent


def test_victory_check_memory_error_is_not_lost_when_the_reward_is_visible(monkeypatch):
    device = Device(fixture('reward_overlay'))

    def fail(gray):
        raise MemoryError('胜利识别内存不足')

    monkeypatch.setattr('naruto_daily.secret_realm.combat.victory_animation', fail)
    with pytest.raises(MemoryError, match='胜利识别内存不足'):
        play(device)
    assert device.index == 1 and not device.sent


@pytest.mark.parametrize('out_of_memory', [False, True])
def test_battle_template_matches_share_a_frame_and_preserve_priority(monkeypatch, out_of_memory):
    from naruto_daily.common.visual import _decode_frame

    end = battle_frame(serial=2)
    device = Device(battle_frame(), end)
    targets = [item['name'] for item in secret_action()['battle']['end_targets']]
    original = ImageRecognition.match
    main = current_thread()
    ready = Event()
    readers = {}

    def match(self, frame, target):
        name = target['name']
        if frame is not end or name not in targets:
            return original(self, frame, target)
        assert device.index == 2 and not device.sent
        assert _decode_frame.cache_info().currsize == 2
        readers[name] = current_thread()
        if name == targets[0]:
            assert ready.wait(3)
        elif name == targets[1]:
            ready.set()
            # 忽略低优先级模板的配置错误后，仍需取回最后一个任务的内存异常。
            raise TemplateConfigurationError('奖励模板超出范围')
        elif out_of_memory:
            raise MemoryError('并行模板内存不足')
        return (1, 1), 1.

    monkeypatch.setattr(ImageRecognition, 'match', match)
    if out_of_memory:
        with pytest.raises(MemoryError, match='并行模板内存不足'):
            play(device)
    else:
        assert play(device).end_target == targets[0]
    assert readers.pop(targets[0]) is main
    assert set(readers) == set(targets[1:])
    assert all(not thread.is_alive() for thread in readers.values())
    assert _decode_frame.cache_info().currsize == 0
    assert not device.sent


def test_external_matcher_keeps_sequential_short_circuit_when_already_fighting():
    from naruto_daily.common.visual import find_template_in_png

    end = battle_frame(serial=2)
    device = Device(battle_frame(), end)
    main = current_thread()
    seen = []

    def match(data, path, roi, threshold):
        assert current_thread() is main
        if data is end:
            seen.append(path.name)
            return (1, 1), 1.
        return find_template_in_png(data, path, roi, threshold)

    assert play(device, template_matcher=match).end_target == secret_action()['battle']['end_targets'][0]['name']
    assert seen == ['secret_reward_overlay.png'] and not device.sent


def test_out_of_memory_releases_active_inputs_and_native_capture(monkeypatch):
    frame = battle_frame('罡体秘境')
    device = Device(*([frame] * 8), battle_frame('罡体秘境', victory=True))
    closed = []

    @contextmanager
    def native(verify):
        try:
            yield
        finally:
            closed.append(device.index)

    def capture():
        if device.sent:
            raise MemoryError()
        return device.screenshot()

    device.battle_capture = native
    device.battle_screenshot = capture
    monkeypatch.setattr('naruto_daily.runner.handle_secret_realm', lambda client, *a, **kw: play(client))
    with pytest.raises(NonRetryableVisualError, match='内存不足'):
        ActionRunner(device).run([secret_action()])
    assert len(device.sent) == 1 and device.sent[0][1] == 'batch'
    assert closed == [device.index] and device.closed == 1


@pytest.mark.parametrize('use_bmp', [False, True])
@pytest.mark.parametrize('frame, reason', [
    ('result', '秘境结算翻牌说明'), ('ninja_selected', '秘境更换忍者页'),
    ('reward_overlay', '秘境恭喜你获得奖励弹层'), ('reward_room', '秘境房间出战'),
    ('yinyang_battle', DEFEAT), ('poison_unreleased_failure', DEFEAT),
])
def test_first_frame_ended_never_prepares_or_sends_inputs(frame, reason, use_bmp):
    image = fixture(frame)
    if use_bmp:
        image = cv2.imencode('.bmp', cv2.imdecode(np.frombuffer(image, np.uint8), cv2.IMREAD_COLOR))[1].tobytes()
    device = Device(image)
    device.battle_capture = lambda verify: pytest.fail('非战斗页不应启动雷电战斗截图')
    end = play(device, before_attack=lambda _: pytest.fail('不应开始战斗'))
    assert not device.sent and end.taps == 0 and end.end_target == reason


def test_native_capture_only_after_entry_verifies_title_and_closes_on_end():
    frame = battle_frame('罡体秘境')
    device = Device(frame, frame, battle_frame('罡体秘境', victory=True))
    calls = []

    @contextmanager
    def native(verify):
        calls.append(('open', device.index))
        assert verify(frame)
        assert not verify(battle_frame('烈炎秘境'))
        assert not verify(fixture('reward_room'))
        yield
        calls.append(('close', device.index))

    device.battle_capture = native
    assert play(device).end_target == VICTORY
    assert calls == [('open', 1), ('close', 3)]


@pytest.mark.parametrize('cue', ['bolt_warning', 'bolt_strike'])
def test_lightning_over_reward_stops_combat_and_dismisses_locally(cue):
    # 实测倒计时盖住标题中段，两端仍可见。仅出现倒计时或仅剩一个字时不能领奖。
    gray = gray_frame(fixture('reward_overlay'))
    gray[105:149, 405:553] = PATCHES[cue][:, 25:173]
    for left, right in ((360, 405), (553, 600), (360, 600)):
        partial = gray.copy()
        partial[100:160, left:right] = 0
        assert not reward_under_lightning(partial)
    screen = png(cv2.resize(gray, (1920, 1080), interpolation=cv2.INTER_NEAREST))
    device = Device(screen, screen, fixture('reward_room'))
    end = play(device, before_attack=lambda _: pytest.fail('已在领奖页'))
    assert end.end_target == '秘境恭喜你获得奖励弹层' and not device.sent
    success = []
    images = ImageRecognition(device, asset_root=ROOT, sleep=device.sleep)
    finish_secret_result(device, images, secret_action(), on_success=lambda: success.append(device.index))
    assert success == [2] and device.sent == [(2, 'tap', (960, 900))]


@pytest.mark.parametrize('scale', [.92, 1.0])
def test_fire_visible_around_the_defeat_text_cannot_resume_attacks(scale):
    # 烈炎背景从字样两边透出来。保留中央笔画，把两侧换成亮色火光。
    word = cv2.imread(str(ROOT / 'assets/secret_poison_failure.png'), cv2.IMREAD_GRAYSCALE)
    word[:, :62] = 182
    word[:, 265:] = 215
    word = cv2.resize(word, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    image = np.zeros((675, 1200), np.uint8)
    h, w = word.shape
    image[184:184+h, 432:432+w] = word
    active = battle_frame('烈炎秘境')
    ended = png(cv2.resize(image, (1920, 1080)))
    device = Device(*([active]*4), battle_frame('烈炎秘境', pending=True), ended, fixture('reward_room'))
    result = play(device)
    assert result.end_target == DEFEAT and device.index == 6
    assert all(i < 5 for i, *_ in device.sent)


@pytest.mark.parametrize('size', [(1920, 1080), (1280, 720), (960, 540)])
@pytest.mark.parametrize('x,y,scale', [(386, 151, .92), (478, 210, 1.1)])
def test_defeat_animation_near_edges_of_central_region(size, x, y, scale):
    word = cv2.imread(str(ROOT / 'assets/secret_poison_failure.png'), cv2.IMREAD_GRAYSCALE)
    word = cv2.resize(word, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    h, w = word.shape
    image = np.zeros((675, 1200), np.uint8)
    image[y:y+h, x:x+w] = word
    assert secret_failure_visible(png(cv2.resize(image, size)))


@pytest.mark.parametrize('realm', ['落岩秘境', '阴阳秘境', '毒风秘境'])
def test_prior_skips_use_joystick_and_stop_immediately_on_win(realm):
    frame = battle_frame(realm)
    device = Device(frame, frame, frame, frame, battle_frame(realm, victory=True))
    plan = Strategy(None)
    def prepare(png):
        prepare_secret_battle(ImageRecognition(device, asset_root=ROOT), None, secret_action(),
                              png=png, strategy=plan)
    result = play(device, before_attack=prepare, strategy=plan)
    assert result.end_target == VICTORY and plan.realm == realm
    assert len(device.sent) == 1
    n, kind, coords = device.sent[0]
    assert n == 4 and kind == 'swipe' and coords[:2] == (327, 825)


def other_login_frame(width=1920, *, panel=True, message=True):
    from naruto_daily.secret_realm.hud import _templates

    gray = gray_frame(battle_frame('罡体秘境')).copy()
    if panel:
        gray[211:329, 276:684] = 255
    if message:
        gray[252:268, 293:439] = _templates()['other_login']
    return png(cv2.resize(gray, (width, width*9//16), interpolation=cv2.INTER_AREA))


@pytest.mark.parametrize('width', [1920, 1280, 960, 640])
def test_other_login_immediately_stops_combat_and_releases_input(width):
    battle = battle_frame('罡体秘境')
    device = Device(*([battle]*4), other_login_frame(width), fixture('result'))
    with pytest.raises(NonRetryableVisualError, match='其他设备登录'):
        play(device, model=SimpleNamespace())
    assert device.index == 5 and device.closed == 1
    assert [i for i, *_ in device.sent] == [4]


def test_other_login_prevents_resuming_the_room():
    from naruto_daily.secret_realm.handler import handle_secret_realm

    device = Device(other_login_frame())
    with pytest.raises(NonRetryableVisualError, match='其他设备登录'):
        handle_secret_realm(device, secret_action(), asset_root=ROOT, resume_room=True)
    assert not device.sent and device.index == 1


@pytest.mark.parametrize('panel,message', [(False, True), (True, False)])
def test_other_login_needs_both_message_and_background(panel, message):
    from naruto_daily.secret_realm.hud import has_dialog

    gray = gray_frame(other_login_frame(panel=panel, message=message))
    assert not has_dialog(gray)


@pytest.mark.parametrize('stop', ['pause_menu', 'leave_team_dialog', 'exit_dialog', 'deploy_warning'])
def test_dialog_blocks_covered_hud_and_active_room(stop):
    battle = battle_frame('罡体秘境')
    device = Device(battle, fixture(stop), fixture(stop), fixture(stop), fixture('result'))
    end = play(device)
    assert end.taps == 0 and end.end_target == '秘境结算翻牌说明'
    assert device.sent == []


@pytest.mark.parametrize('stop', ['pause_menu', 'exit_dialog'])
def test_seal_banner_covers_pause_dialog_title(stop):
    from naruto_daily.secret_realm.hud import has_dialog, realm_title

    # 毒风的解封横幅盖住“提示”，弹窗下方仍能读到地图名和暂停键。
    battle = battle_frame('毒风秘境')
    screen = gray_frame(fixture(stop))
    screen[:70] = gray_frame(battle)[:70] // 4
    screen[112:159, 365:595] = 0
    assert realm_title(screen) == '毒风秘境'
    assert has_dialog(screen)
    covered = png(cv2.resize(screen, (1920, 1080), interpolation=cv2.INTER_NEAREST))
    device = Device(battle, covered, covered, covered, fixture('result'))
    assert play(device).taps == 0
    assert device.sent == []


@pytest.mark.parametrize('missing', ['shade', 'side', 'footer'])
def test_covered_prompt_requires_dimming_and_both_panel_edges(missing):
    from naruto_daily.secret_realm.hud import has_dialog

    screen = gray_frame(fixture('exit_dialog'))
    screen[112:159, 365:595] = 0
    if missing == 'shade':
        screen[:70] = gray_frame(battle_frame('毒风秘境'))[:70]
    elif missing == 'side':
        screen[180:300, 655:700] = 0
    else:
        screen[310:370] = 0
    assert not has_dialog(screen)


@pytest.mark.parametrize('fast', [True, False])
def test_no_queued_actions_when_waiting_or_after_transition(fast):
    active = battle_frame('罡体秘境')
    waiting = battle_frame('罡体秘境', pending=True)
    device = Device(*([active]*4), waiting, waiting, battle_frame(None), fixture('result'))
    end = play(device, prefer_fast_taps=fast)
    assert end.taps == (4 if fast else 1)
    assert len(device.sent) == 1 and device.sent[0][:2] == (4, 'batch' if fast else 'tap')
    assert device.closed == int(fast)


@pytest.mark.parametrize('end', [DEFEAT, VICTORY])
def test_pending_result_keeps_inputs_off_even_if_the_battle_hud_reappears(end):
    battle = battle_frame('烈炎秘境')
    last = fixture('yinyang_battle') if end == DEFEAT else battle_frame('烈炎秘境', victory=True)
    device = Device(*([battle]*4), battle_frame('烈炎秘境', pending=True), battle, battle, last)
    assert play(device).end_target == end
    assert [i for i, *_ in device.sent] == [4]


def _cross_frame(*, offset=(0, 0), shape='cross', hp=0, glare=False):
    image = cv2.imdecode(np.frombuffer(battle_frame('烈炎秘境'), np.uint8), cv2.IMREAD_COLOR)
    mini = cv2.resize(image, (960, 540), interpolation=cv2.INTER_AREA)
    dx, dy = offset
    icon = mini[456+dy:496+dy, 540+dx:592+dx]
    red = (23, 43, 246)
    if shape == 'flash':
        icon[:] = red
    elif shape != 'empty':
        cv2.line(icon, (41, 12), (10, 37), red, 7)
        if shape == 'cross':
            cv2.line(icon, (10, 9), (37, 36), red, 9)
    if glare:
        mini[499+dy:502+dy, 184+dx:550+dx] = 165
    if hp:
        mini[499+dy:502+dy, 550+dx-hp:550+dx] = (0, 177, 254)
    return png(cv2.resize(mini, (1920, 1080), interpolation=cv2.INTER_NEAREST))


@pytest.mark.parametrize('bars,shape,hp,expected', [
    (1, 'cross', 0, True), (2, 'cross', 0, False), (None, 'cross', 0, False),
    (1, 'cross', 4, False), (1, 'empty', 0, False), (1, 'slash', 0, False),
    (1, 'flash', 0, False),
])
@pytest.mark.parametrize('offset', [(0, 0), (4, -7)])
def test_boss_cross_requires_empty_final_bar_and_two_strokes(monkeypatch, bars, shape, hp, expected, offset):
    from naruto_daily.secret_realm import vision

    monkeypatch.setattr(vision, 'locate_boss_bar', lambda _: (bars, offset))
    frame = _cross_frame(offset=offset, shape=shape, hp=hp)
    screen = cv2.imdecode(np.frombuffer(frame, np.uint8), cv2.IMREAD_COLOR)
    scene = vision.observe(cv2.resize(screen, (960, 540)), gray_frame(frame), '烈炎秘境')
    assert scene.boss_cross is expected


@pytest.mark.parametrize('bars,shape,hp,pending', [
    (1, 'cross', 112, True), (1, 'cross', 4, True), (1, 'cross', 0, False),
    (1, 'cross', 300, True), (2, 'cross', 112, False), (None, 'cross', 112, False),
    (1, 'flash', 112, False), (1, 'slash', 112, False), (1, 'empty', 112, False),
])
def test_red_cross_may_appear_before_health_bar_empties(monkeypatch, bars, shape, hp, pending):
    from naruto_daily.secret_realm import vision

    offset = (4, -7)
    monkeypatch.setattr(vision, 'locate_boss_bar', lambda _: (bars, offset))
    frame = _cross_frame(offset=offset, shape=shape, hp=hp)
    screen = cv2.imdecode(np.frombuffer(frame, np.uint8), cv2.IMREAD_COLOR)
    scene = vision.observe(cv2.resize(screen, (960, 540)), gray_frame(frame), '阴阳秘境')
    assert scene.boss_cross_pending is pending
    if pending:
        assert not scene.boss_cross
        assert scene.bar_percent == round(100 * hp / 366)


@pytest.mark.parametrize('end', [VICTORY, DEFEAT])
@pytest.mark.parametrize('latency', [.55, .9, 1.49])
def test_pending_cross_does_not_decide_outcome(monkeypatch, end, latency):
    from naruto_daily.secret_realm import vision

    active = _cross_frame(shape='empty', hp=112)
    last = fixture('yinyang_battle') if end == DEFEAT else battle_frame('烈炎秘境', victory=True)
    device = Device(*([active]*4), _cross_frame(hp=112), active, last, latency=latency)
    monkeypatch.setattr(vision, 'locate_boss_bar', lambda _: (None if device.index == 6 else 1, (0, 0)))
    assert play(device).end_target == end
    assert device.sent and all(i < 5 for i, *_ in device.sent)


@pytest.mark.parametrize('repeat', [True, False])
def test_pending_cross_rechecks_until_icon_clears_or_time_expires(monkeypatch, repeat):
    from naruto_daily.secret_realm import vision

    monkeypatch.setattr(vision, 'locate_boss_bar', lambda _: (1, (0, 0)))
    active = _cross_frame(shape='empty', hp=112)
    fading = _cross_frame(hp=112)
    fresh = fading if repeat else active
    device = Device(*([active]*4), fading, fresh, fresh, fresh, battle_frame('烈炎秘境', victory=True))
    assert play(device).end_target == VICTORY
    assert [i for i, *_ in device.sent] == ([4, 8] if repeat else [4, 6, 7, 8])


def test_pending_cross_followed_by_empty_bar_waits_for_confirmation(monkeypatch):
    from naruto_daily.secret_realm import vision

    monkeypatch.setattr(vision, 'locate_boss_bar', lambda _: (1, (0, 0)))
    active = _cross_frame(shape='empty', hp=112)
    device = Device(*([active]*4), _cross_frame(hp=112), _cross_frame(),
                    active, active, active, battle_frame('烈炎秘境', victory=True))
    assert play(device).end_target == VICTORY
    assert [i for i, *_ in device.sent] == [4, 9]


def test_glare_covers_last_bar_after_red_cross(monkeypatch):
    from naruto_daily.secret_realm import vision

    monkeypatch.setattr(vision, 'locate_boss_bar', lambda _: (1, (0, 0)))
    active = _cross_frame(shape='empty', hp=112)
    glare = _cross_frame(glare=True)
    device = Device(*([active]*4), *([glare]*7), active, active, active, battle_frame('烈炎秘境', victory=True))
    assert play(device).end_target == VICTORY
    assert [i for i, *_ in device.sent] == [4, 14]


@pytest.mark.parametrize('end', [VICTORY, DEFEAT])
def test_boss_cross_only_stops_input_and_waits_for_result(monkeypatch, end):
    from naruto_daily.secret_realm import vision

    monkeypatch.setattr(vision, 'locate_boss_bar', lambda _: (1, (0, 0)))
    active = battle_frame('烈炎秘境')
    last = fixture('yinyang_battle') if end == DEFEAT else battle_frame('烈炎秘境', victory=True)
    device = Device(*([active]*4), _cross_frame(), _cross_frame(), active, active, last)
    assert play(device).end_target == end
    assert [i for i, *_ in device.sent] == [4]


@pytest.mark.parametrize('stop', ['pause_menu', 'exit_dialog', 'leave_team_dialog', 'deploy_warning'])
@pytest.mark.parametrize('cross', [False, True])
@pytest.mark.parametrize('after', [1, 3])
def test_dialog_interrupts_consecutive_frames_before_resuming(monkeypatch, stop, cross, after):
    from naruto_daily.secret_realm import vision

    monkeypatch.setattr(vision, 'locate_boss_bar', lambda _: (1, (0, 0)))
    active = _cross_frame(shape='empty', hp=40)
    waiting = _cross_frame() if cross else battle_frame('烈炎秘境', pending=True)
    device = Device(*([active]*4), waiting, active, active, fixture(stop),
                    *([active]*after), battle_frame('烈炎秘境', victory=True))
    assert play(device).end_target == VICTORY
    assert [i for i, *_ in device.sent] == ([4] if after == 1 else [4, 11])


def test_boss_cross_needs_three_clear_frames_after_last_sighting(monkeypatch):
    from naruto_daily.secret_realm import vision

    monkeypatch.setattr(vision, 'locate_boss_bar', lambda _: (1, (0, 0)))
    active = _cross_frame(shape='empty', hp=40)
    device = Device(*([active]*4), _cross_frame(), active, _cross_frame(),
                    active, active, active, battle_frame('烈炎秘境', victory=True))
    assert play(device).end_target == VICTORY
    assert [i for i, *_ in device.sent] == [4, 10]


def test_missing_boss_panel_after_red_cross_cannot_restart_attacks(monkeypatch):
    from naruto_daily.secret_realm import vision

    active = battle_frame('烈炎秘境')
    states = iter([None, None, None, 1, None, None, None, None])
    monkeypatch.setattr(vision, 'locate_boss_bar', lambda _: (next(states), (0, 0)))
    device = Device(*([active]*4), _cross_frame(), *([active]*4), battle_frame('烈炎秘境', victory=True))
    assert play(device).end_target == VICTORY
    assert [i for i, *_ in device.sent] == [4]


def test_missing_boss_panel_cannot_leave_combat_suspended_forever(monkeypatch):
    from naruto_daily.secret_realm import vision

    monkeypatch.setattr(vision, 'locate_boss_bar', lambda _: (1, (0, 0)))
    active = battle_frame('烈炎秘境')
    device = Device(*([active]*4), _cross_frame(), *([active]*9), battle_frame('烈炎秘境', victory=True))
    assert play(device).end_target == VICTORY
    assert [i for i, *_ in device.sent] == [4, 13, 14]


def test_fast_frames_after_cross_catch_result_before_movement_resumes(monkeypatch):
    from naruto_daily.secret_realm import vision

    monkeypatch.setattr(vision, 'locate_boss_bar', lambda _: (1, (0, 0)))
    active = battle_frame('烈炎秘境')
    device = Device(*([active]*4), _cross_frame(), *([active]*16),
                    battle_frame('烈炎秘境', victory=True), latency=.02)
    assert play(device).end_target == VICTORY
    assert all(i < 5 for i, *_ in device.sent)


@pytest.mark.parametrize('brightness,remains,expected', [
    (116, 0, True), (129, 0, True), (130, 0, False), (210, 0, False),
    (116, 4, False), (116, 1, False), (20, 1, False),
])
def test_red_cross_needs_an_empty_slot_even_when_sand_changes_the_background(
        monkeypatch, brightness, remains, expected):
    from naruto_daily.secret_realm import vision

    offset = (4, -7)
    monkeypatch.setattr(vision, 'locate_boss_bar', lambda _: (1, offset))
    image = cv2.imdecode(np.frombuffer(_cross_frame(offset=offset), np.uint8), cv2.IMREAD_COLOR)
    mini = cv2.resize(image, (960, 540), interpolation=cv2.INTER_AREA)
    slot = mini[492:495, 188:554]
    slot[:] = brightness
    if remains:
        slot[:, -remains:] = (0, 177, 254)
    reading = vision.observe(mini, gray_frame(png(image)), '烈炎秘境')
    assert reading.boss_cross is expected
    if expected:
        assert reading.bar_percent == 0


def test_victory_or_dialog_while_recognizing_name_is_reobserved():
    device = Device(battle_frame(), fixture('pause_menu'), battle_frame(victory=True))
    def slow(_):
        device.sleep(4)
    end = play(device, before_attack=slow)
    assert end.end_target == VICTORY and not device.sent


def test_second_map_in_same_session_suspends_actions():
    device = Device(battle_frame('罡体秘境'), *([battle_frame('阴阳秘境')]*4), fixture('result'))
    assert play(device).taps == 0 and not device.sent


def test_slow_screenshots_cannot_send_delayed_skills():
    device = Device(*([battle_frame('罡体秘境')]*4), fixture('result'), latency=1.65)
    assert play(device).taps == 0 and not device.sent


def test_slow_raw_frames_switch_to_png_before_next_command():
    class Remote(Device):
        direct = 0

        def battle_screenshot(self):
            self.direct += 1
            self.sleep(1.6)
            return self.screenshot()

    device = Remote(*([battle_frame('罡体秘境')]*5), fixture('result'))
    assert play(device).taps > 0
    # 第一帧用于入场。其后两帧都过期，普通截图重新确认后才首次输入。
    assert device.direct == 3 and device.sent[0][0] == 4


def test_local_decisions_do_not_flood_client_progress(caplog):
    caplog.set_level('INFO', logger='naruto_daily')
    device = Device(*([battle_frame('罡体秘境')]*32), fixture('result'), latency=1.05)
    play(device)
    details = [r for r in caplog.records if '当前管百分比' in r.getMessage()]
    assert details and all(r.backend_only and r.file_only for r in details)
    progress = [r for r in caplog.records if '首领剩余' in r.getMessage() and not getattr(r, 'backend_only', False)]
    assert len(progress) == 1 and '未确认' in progress[0].getMessage()


def test_limits_include_time_spent_opening_tap_channel():
    class Slow(Device):
        @contextmanager
        def battle_taps(self, points):
            self.sleep(3)
            with super().battle_taps(points) as send:
                yield send
    device = Slow(*([battle_frame('罡体秘境')]*4), fixture('result'))
    assert play(device).taps == 0 and not device.sent and device.closed == 1


def test_daily_budget_expires_without_remaining_taps():
    device = Device(battle_frame('罡体秘境'))
    with pytest.raises(DailyDeadlineExceeded), execution_scope(3, clock=device.clock, sleep=device.sleep):
        play(device)
    assert device.closed == 1
    assert all(n <= 5 for n, _, _ in device.sent)


def test_unsupported_resolution_does_not_move():
    small = cv2.resize(cv2.imdecode(np.frombuffer(battle_frame(), np.uint8), cv2.IMREAD_COLOR), (1280, 720))
    device = Device(png(small))
    def fake(png, template, *args):
        return ((1260, 35), 1) if template.stem == 'secret_battle_pause' else (None, .1)
    with pytest.raises(NonRetryableVisualError, match='尺寸'):
        play(device, template_matcher=fake)
    assert not device.sent


def test_model_saying_battle_on_unknown_scene_never_authorizes_input():
    device = Device(png(np.zeros((1080, 1920), np.uint8)), latency=1)
    calls = []
    def recognize(*args, **kwargs):
        calls.append(device.index)
        return dict(page='battle', finished=False, reason='未知')
    with pytest.raises(VisualError, match='无法确认前景'):
        play(device, model=SimpleNamespace(complete_json=recognize))
    assert len(calls) >= 1 and not device.sent


def test_model_title_requires_verified_controls_on_each_frame_and_retries_uncertainty():
    from naruto_daily.secret_realm.pre_battle import UnconfirmedRealm
    no_help = battle_frame(None)
    active = battle_frame(None, controls=True)
    device = Device(no_help, *([active]*5), no_help, no_help, fixture('result'))
    strategy = Strategy(None)
    calls = []
    def prepare(_):
        calls.append(device.index)
        if len(calls) == 1:
            raise UnconfirmedRealm('地图未确认')
        strategy.realm = '新秘境'
    play(device, strategy=strategy, before_attack=prepare)
    assert calls == [2, 3]
    assert [n for n, _, _ in device.sent] == [6]


def growing_failure(percent, *, dark=True, offset=0):
    image = gray_frame(battle_frame('烈炎秘境'))
    if dark:
        image = cv2.convertScaleAbs(image, alpha=.72)
    glyph = cv2.imdecode(np.frombuffer((ROOT / 'assets/secret_poison_failure.png').read_bytes(), np.uint8), 0)
    size = .008*percent
    glyph = cv2.resize(glyph[:, 62:265], None, fx=size, fy=size, interpolation=cv2.INTER_AREA)
    h, w = glyph.shape
    x, y = 478-w//2+offset, 270-round(.64*percent)-h//2
    image[y:y+h, x:x+w] = glyph
    return png(cv2.resize(image, (1920, 1080), interpolation=cv2.INTER_NEAREST))


@pytest.mark.parametrize('percent', [9, 11, 16, 19, 24, 25, 28, 33, 34, 38, 42, 43, 49, 58, 67, 76, 85])
def test_growing_failure_stops_input_before_confirmed_settlement(percent):
    frame = growing_failure(percent)
    assert failure_animation_pending(gray_frame(frame))
    if percent <= 76:
        assert not secret_failure_visible(frame)
    active = battle_frame('烈炎秘境')
    device = Device(*([active]*4), frame, active, active, fixture('yinyang_battle'))
    assert play(device).end_target == DEFEAT
    assert [i for i, *_ in device.sent] == [4]


@pytest.mark.parametrize('percent', [11, 33, 42, 67])
def test_growing_failure_requires_dimmed_controls_and_centered_text(percent):
    assert not failure_animation_pending(None)
    assert not failure_animation_pending(np.zeros((540, 960), np.uint8))
    assert not failure_animation_pending(gray_frame(growing_failure(percent, dark=False)))
    assert not failure_animation_pending(gray_frame(growing_failure(percent, offset=50)))


@pytest.mark.parametrize('percent', [11, 38, 43, 67])
def test_false_failure_hint_allows_resuming_only_after_battle_is_reconfirmed(percent):
    active = battle_frame('烈炎秘境')
    device = Device(*([active]*4), growing_failure(percent), active, active, active, battle_frame('烈炎秘境', victory=True))
    assert play(device).end_target == VICTORY
    assert [i for i, *_ in device.sent] == [4, 8]
