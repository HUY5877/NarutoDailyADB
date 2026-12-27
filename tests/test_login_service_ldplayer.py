from concurrent.futures import ThreadPoolExecutor
import json
import multiprocessing
from pathlib import Path
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from naruto_daily.login_service.ldplayer import (
    LDPlayerError,
    LDPlayerInstance,
    LDPlayerManager,
    LDPlayerOwnershipError,
    LDPlayerPoolFull,
)


TASK_ID = "11111111-1111-4111-8111-111111111111"
NAME = f"nd-{TASK_ID}"


def row(index, name, running=0):
    return f"{index},{name},0,0,{running},0,0,1920,1080,280"


class Clock:
    def __init__(self):
        self.now = time.time()

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Result:
    def __init__(self, stdout=b"", stderr=b"", returncode=0):
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode


def command_result(kwargs, stdout=b"", stderr=b"", returncode=0):
    """Model subprocess.run output redirected into the caller's open files."""
    kwargs["stdout"].write(stdout)
    kwargs["stdout"].flush()
    kwargs["stderr"].write(stderr)
    kwargs["stderr"].flush()
    return Result(None, None, returncode)


class FakeLDPlayer:
    def __init__(self, console, *, template="clean-template"):
        self.console = str(console)
        self.adb = str(Path(console).with_name("adb.exe"))
        self.template = template
        self.instances = {template: [7, 0]}
        self.calls = []
        self.timeouts = []
        self.copy_count = 0
        self._lock = threading.Lock()

    def __call__(self, args, **kwargs):
        assert kwargs["shell"] is False
        with self._lock:
            command = tuple(map(str, args))
            assert kwargs["timeout"] > 0
            if command[:2] != (self.console, "copy"):
                assert kwargs["timeout"] <= 20
            self.calls.append(command)
            self.timeouts.append((command, kwargs["timeout"]))
            if command[:2] == (self.console, "list2"):
                lines = [row(index, name, running) for name, (index, running) in self.instances.items()]
                return command_result(kwargs, ("\n".join(lines) + "\n").encode("utf-8"))
            if command[:2] == (self.console, "copy"):
                self.copy_count += 1
                name = command[command.index("--name") + 1]
                source = command[command.index("--from") + 1]
                assert source == self.template
                self.instances[name] = [8, 0]
                return command_result(kwargs)
            if command[:2] == (self.console, "launch"):
                name = command[command.index("--name") + 1]
                self.instances[name][1] = 1
                return command_result(kwargs)
            if command[:2] == (self.console, "quit"):
                name = command[command.index("--name") + 1]
                self.instances[name][1] = 0
                return command_result(kwargs)
            if command[:2] == (self.console, "adb"):
                return command_result(kwargs, b"emulator-5570\r\n")
            if command[0] == self.adb and command[-2:] == ("getprop", "sys.boot_completed"):
                return command_result(kwargs, b"1\r\n")
            if command[0] == self.adb and command[-2:] == ("wm", "size"):
                return command_result(kwargs, b"Physical size: 1920x1080\r\n")
            if (command[0] == self.adb and len(command) == 7
                    and command[3:6] == ("shell", "am", "force-stop")):
                return command_result(kwargs)
            if command[:2] == (self.console, "runapp"):
                return command_result(kwargs)
            if command[0] == self.adb and command[3:5] == ("shell", "pidof"):
                return command_result(kwargs, b"2178\r\n")
            raise AssertionError(f"unexpected command: {command}")


class ProcessFakeLDPlayer:
    def __init__(self, console, instances, counters, guard, copy_started=None, copy_delay=0.15):
        self.console = str(console)
        self.instances = instances
        self.counters = counters
        self.guard = guard
        self.copy_started = copy_started
        self.copy_delay = copy_delay

    def __call__(self, args, **kwargs):
        command = tuple(map(str, args))
        if command[:2] == (self.console, "list2"):
            with self.guard:
                lines = [row(index, name, running) for name, (index, running) in self.instances.items()]
            return command_result(kwargs, ("\n".join(lines) + "\n").encode())
        if command[:2] == (self.console, "copy"):
            name = command[command.index("--name") + 1]
            with self.guard:
                self.counters["active"] += 1
                self.counters["maximum"] = max(self.counters["maximum"], self.counters["active"])
                self.counters["copies"] += 1
                index = 8 + sum(candidate.startswith("nd-") for candidate in self.instances.keys())
            if self.copy_started is not None:
                self.copy_started.set()
            time.sleep(self.copy_delay)
            with self.guard:
                self.instances[name] = (index, 0)
                self.counters["active"] -= 1
            return command_result(kwargs)
        raise AssertionError(f"unexpected command: {command}")


def allocate_in_process(console, state_dir, task_id, instances, counters, guard, gate, results,
                        copy_started=None, copy_delay=0.15):
    import naruto_daily.login_service.ldplayer as ldplayer

    runner = ProcessFakeLDPlayer(
        console, instances, counters, guard, copy_started, copy_delay,
    )
    ldplayer.subprocess.run = runner
    try:
        if gate is not None:
            gate.wait()
        instance = ldplayer.LDPlayerManager(Path(console), "clean-template", Path(state_dir)).allocate(
            task_id, time.time() + 10,
        )
        results.put(("ok", instance.name))
    except Exception as error:
        import traceback
        results.put(("error", type(error).__name__, str(error), traceback.format_exc()))


def manager(tmp_path, monkeypatch, fake):
    monkeypatch.setattr("naruto_daily.login_service.ldplayer.subprocess.run", fake)
    monkeypatch.setattr("naruto_daily.login_service.ldplayer.time.sleep", lambda _: None)
    return LDPlayerManager(Path(fake.console), fake.template, tmp_path / "state")


def pool_manager(tmp_path, monkeypatch, fake, indices=(0, 2)):
    monkeypatch.setattr("naruto_daily.login_service.ldplayer.subprocess.run", fake)
    monkeypatch.setattr("naruto_daily.login_service.ldplayer.time.sleep", lambda _: None)
    return LDPlayerManager(Path(fake.console), "", tmp_path / "state", pool_indices=indices)


def test_pool_allocates_distinct_fixed_instances_and_reports_full(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console)
    fake.instances = {"existing-zero": [0, 0], "installed-template": [2, 0]}
    service = pool_manager(tmp_path, monkeypatch, fake)
    service.reset_pool()
    second_task = "22222222-2222-4222-8222-222222222222"
    third_task = "33333333-3333-4333-8333-333333333333"

    first = service.allocate(TASK_ID, time.time() + 10)
    second = service.allocate(second_task, time.time() + 10)

    assert first == LDPlayerInstance("existing-zero", 0, None, TASK_ID)
    assert second == LDPlayerInstance("installed-template", 2, None, second_task)
    assert not service.has_capacity()
    with pytest.raises(LDPlayerPoolFull):
        service.allocate(third_task, time.time() + 10)
    assert not any(call[1] in {"copy", "rename", "remove"} for call in fake.calls if call[0] == fake.console)
    bindings = json.loads((tmp_path / "state" / "bindings.json").read_text("utf-8"))["bindings"]
    assert bindings["0"] == {
        "name": "existing-zero", "serial": None, "state": "reserved", "taskId": TASK_ID,
    }
    assert bindings["2"]["taskId"] == second_task


def test_pool_ready_binding_survives_restart_and_remains_reserved(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console)
    fake.instances = {"existing-zero": [0, 0]}
    service = pool_manager(tmp_path, monkeypatch, fake, (0,))
    service.reset_pool()
    instance = service.allocate(TASK_ID, time.time() + 10)

    service.mark_ready(TASK_ID)
    restarted = LDPlayerManager(console, "", tmp_path / "state", pool_indices=(0,))

    assert restarted.allocate(TASK_ID, time.time() + 10) == instance
    assert not restarted.has_capacity()
    state = json.loads((tmp_path / "state" / "bindings.json").read_text("utf-8"))
    assert state["bindings"]["0"]["state"] == "qr_ready"
    assert not any(call[1] == "quit" for call in fake.calls if call[0] == fake.console)


def test_pool_close_releases_only_after_quit_and_old_task_cannot_reacquire_taken_slot(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console)
    fake.instances = {"existing-zero": [0, 1]}
    service = pool_manager(tmp_path, monkeypatch, fake, (0,))
    service.reset_pool()
    service.allocate(TASK_ID, time.time() + 10)

    service.close(TASK_ID)

    assert (fake.console, "quit", "--name", "existing-zero") in fake.calls
    assert service.has_capacity()
    second_task = "22222222-2222-4222-8222-222222222222"
    assert service.allocate(second_task, time.time() + 10).index == 0
    with pytest.raises(LDPlayerPoolFull):
        service.allocate(TASK_ID, time.time() + 10)
    bindings = json.loads((tmp_path / "state" / "bindings.json").read_text("utf-8"))["bindings"]
    assert set(bindings) == {"0"}
    assert bindings["0"]["state"] == "reserved"
    assert bindings["0"]["taskId"] == second_task


@pytest.mark.parametrize("qr_ready", [False, True])
def test_pool_release_clears_owner_without_retaining_task_history(tmp_path, monkeypatch, qr_ready):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console)
    fake.instances = {"existing-zero": [0, 1]}
    service = pool_manager(tmp_path, monkeypatch, fake, (0,))
    service.reset_pool()
    service.allocate(TASK_ID, time.time() + 10)
    if qr_ready:
        service.mark_ready(TASK_ID)
    service.close(TASK_ID)

    assert service.has_capacity()
    bindings = json.loads((tmp_path / "state" / "bindings.json").read_text("utf-8"))["bindings"]
    assert bindings == {"0": {"name": "existing-zero", "serial": None, "taskId": None, "state": "idle"}}
    next_task = "22222222-2222-4222-8222-222222222222"
    assert service.allocate(next_task, time.time() + 10) == LDPlayerInstance("existing-zero", 0, None, next_task)


def test_old_pool_instance_object_cannot_control_slot_after_reassignment(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console)
    fake.instances = {"existing-zero": [0, 0]}
    service = pool_manager(tmp_path, monkeypatch, fake, (0,))
    service.reset_pool()
    second_task = "22222222-2222-4222-8222-222222222222"
    old_instance = service.allocate(TASK_ID, time.time() + 10)
    service.close(TASK_ID)
    current_instance = service.allocate(second_task, time.time() + 10)

    assert old_instance.task_id == TASK_ID
    assert current_instance.task_id == second_task
    with pytest.raises(LDPlayerError, match="owner"):
        service.start(old_instance, time.time() + 10)
    calls_before_old_launch = len(fake.calls)
    with pytest.raises(LDPlayerError, match="owner"):
        service.launch_game(old_instance, "com.tencent.naruto", time.time() + 10)
    assert fake.calls[calls_before_old_launch:] == [(fake.console, "list2")]

    assert service.start(current_instance, time.time() + 10) == "emulator-5570"
    current_instance.serial = None  # persisted binding serial is an equivalent trusted source
    launch_start = len(fake.calls)
    service.launch_game(current_instance, "com.tencent.naruto", time.time() + 10)
    assert fake.calls[launch_start:] == [
        (fake.console, "list2"),
        (fake.adb, "-s", "emulator-5570", "shell", "am", "force-stop", "com.tencent.naruto"),
        (fake.adb, "-s", "emulator-5570", "shell", "am", "force-stop", "com.tencent.mobileqq"),
        (fake.console, "runapp", "--name", "existing-zero", "--packagename", "com.tencent.naruto"),
        (fake.adb, "-s", "emulator-5570", "shell", "pidof", "com.tencent.naruto"),
        (fake.console, "list2"),
        (fake.console, "adb", "--index", "0", "--command", "get-serialno"),
    ]


def test_pool_start_allows_configured_index_zero_and_tracks_serial(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console)
    fake.instances = {"existing-zero": [0, 0]}
    service = pool_manager(tmp_path, monkeypatch, fake, (0,))
    service.reset_pool()
    instance = service.allocate(TASK_ID, time.time() + 10)

    assert service.start(instance, time.time() + 10) == "emulator-5570"
    assert instance.serial == "emulator-5570"
    assert (fake.console, "launch", "--name", "existing-zero") in fake.calls
    assert (fake.console, "adb", "--index", "0", "--command", "get-serialno") in fake.calls


@pytest.fixture
def stopped_pool(tmp_path, monkeypatch):
    fake = FakeLDPlayer(tmp_path / "ldconsole.exe")
    fake.instances = {"phone": [0, 0]}
    service = pool_manager(tmp_path, monkeypatch, fake, (0,))
    clock = Clock()
    monkeypatch.setattr(time, "time", clock.time)
    monkeypatch.setattr(time, "sleep", clock.sleep)
    service.reset_pool()
    instance = service.allocate(TASK_ID, clock.time() + 10)
    return service, instance, fake, clock


@pytest.mark.parametrize("step", ["模拟器进入运行状态", "ADB 连接", "安卓启动完成", "屏幕分辨率达到 1920×1080"])
def test_slow_boot_reports_progress_without_relaunching(stopped_pool, monkeypatch, caplog, step):
    service, instance, fake, clock = stopped_pool
    started = clock.time()

    def slow_start(args, **kwargs):
        command = tuple(map(str, args))
        if clock.time() - started < 65:
            if step == "模拟器进入运行状态" and command[1] == "list2":
                return command_result(kwargs, row(0, "phone", 0).encode())
            if step == "ADB 连接" and command[1] == "adb":
                return command_result(kwargs, b"unknown")
            if step == "安卓启动完成" and command[-1] == "sys.boot_completed":
                return command_result(kwargs, b"0")
            if step.startswith("屏幕") and command[-1] == "size":
                return command_result(kwargs, b"Physical size: 1280x720")
        return fake(args, **kwargs)

    monkeypatch.setattr("naruto_daily.login_service.ldplayer.subprocess.run", slow_start)
    caplog.set_level("INFO", logger="naruto_daily.login_service.ldplayer")
    assert service.start(instance, started + 90) == "emulator-5570"
    assert fake.calls.count((fake.console, "launch", "--name", "phone")) == 1
    waiting = [m for m in caplog.messages if "启动已等" in m]
    assert len(waiting) == 2 and all(step in m for m in waiting)
    assert "已等 30 秒" in waiting[0] and "还可等 30 秒" in waiting[1]
    assert "雷电 0 号已就绪" in caplog.messages[-1]
    service.close(TASK_ID)
    assert "已正常关闭雷电 0 号并释放实例" in caplog.messages[-1]


@pytest.mark.parametrize("scenario", [
    "shrink", "unconfigured", "bad_size", "wrong_pid", "other_window",
    "minimized", "maximized", "smaller", "same", "closed",
])
def test_start_resizes_only_the_configured_new_player(stopped_pool, monkeypatch, scenario):
    service, instance, fake, clock = stopped_pool
    monkeypatch.setattr(sys.modules[__name__], "row", lambda index, name, running:
                        f"{index},{name},101,102,1,88,89,1920,1080,280" if running
                        else f"{index},{name},0,0,0,-1,-1,1920,1080,280")
    path = service.state_dir / ("window-1.json" if scenario == "unconfigured" else "window-0.json")
    path.write_text(json.dumps({"width": -1 if scenario == "bad_size" else 461, "height": 293}))
    rect = {"smaller": (10, 5, 390, 250), "same": (10, 5, 471, 298)}.get(scenario, (10, 5, 990, 600))
    show = {"minimized": 2, "maximized": 3}.get(scenario, 1)
    gui = SimpleNamespace(
        GetClassName=lambda h: "Other" if scenario == "other_window" else "LDPlayerMainFrame",
        GetWindowPlacement=lambda h: (0, show),
        GetWindowRect=lambda h: rect,
        SetWindowPos=Mock(side_effect=OSError if scenario == "closed" else None),
    )
    monkeypatch.setitem(sys.modules, "win32gui", gui)
    monkeypatch.setitem(sys.modules, "win32process", SimpleNamespace(
        GetWindowThreadProcessId=lambda h: (9, 88 if scenario != "wrong_pid" else 77)))
    monkeypatch.setitem(sys.modules, "win32con", SimpleNamespace(
        SW_SHOWNORMAL=1, SWP_NOMOVE=2, SWP_NOZORDER=4, SWP_NOACTIVATE=16,
        SWP_NOOWNERZORDER=512, SWP_ASYNCWINDOWPOS=16384))

    assert service.start(instance, clock.time() + 10) == "emulator-5570"
    if scenario in {"shrink", "closed"}:
        gui.SetWindowPos.assert_called_once_with(101, 0, 0, 0, 461, 293, 2 | 4 | 16 | 512 | 16384)
    else:
        gui.SetWindowPos.assert_not_called()
    assert [c[4:] for c in fake.calls if c[3:5] == ("shell", "wm")] == [("wm", "size")]


def pool_list_responses(monkeypatch, *outputs):
    responses = iter(outputs)
    calls = []

    def run(args, **kwargs):
        assert args[1:] == ["list2"]
        calls.append(kwargs["timeout"])
        return command_result(kwargs, next(responses).encode("utf-8"))

    monkeypatch.setattr(subprocess, "run", run)
    return calls


@pytest.mark.parametrize("first", ["", row(3, "outside", 1)])
def test_pool_rereads_missing_slot_without_changing_owner(stopped_pool, monkeypatch, first):
    service, _, _, clock = stopped_pool
    calls = pool_list_responses(monkeypatch, first, row(0, "phone", 1))
    before = service._state_path.read_bytes()
    started = clock.time()
    slot, = service.pool_status()
    assert slot["index"] == 0 and slot["taskId"] == TASK_ID
    assert service._state_path.read_bytes() == before
    assert clock.time() - started == pytest.approx(.2)
    assert calls == pytest.approx([20, 19.8])


def test_pool_reset_uses_only_the_second_complete_listing(tmp_path, monkeypatch):
    service = pool_manager(tmp_path, monkeypatch, FakeLDPlayer(tmp_path / "ldconsole.exe"))
    fresh = "\n".join([row(3, "outside"), row(2, "second"), row(0, "current")])
    calls = pool_list_responses(monkeypatch, row(0, "old"), fresh)
    service.reset_pool()
    slots = json.loads(service._state_path.read_bytes())["bindings"]
    assert {k: v["name"] for k, v in slots.items()} == {"0": "current", "2": "second"}
    assert len(calls) == 2


def test_pool_cannot_combine_two_partial_listings(tmp_path, monkeypatch):
    service = pool_manager(tmp_path, monkeypatch, FakeLDPlayer(tmp_path / "ldconsole.exe"))
    calls = pool_list_responses(monkeypatch, row(0, "first"), row(2, "second"))
    with pytest.raises(LDPlayerError, match="pool instance is unavailable"):
        service.reset_pool()
    assert len(calls) == 2 and not service._state_path.exists()


def test_pool_incomplete_listing_respects_deadline(stopped_pool, monkeypatch):
    service, _, _, clock = stopped_pool
    calls = pool_list_responses(monkeypatch, "")
    service.command_timeout = .08
    start = clock.time()
    with pytest.raises(LDPlayerError, match="deadline"):
        service.pool_status()
    assert clock.time() == pytest.approx(start + .08, rel=0, abs=.0001)
    assert len(calls) == 1


@pytest.mark.parametrize("responses, error", [
    (["", ""], "pool instance is unavailable"),
    (["", row(0, "another", 1)], "renamed"),
    ([row(0, "phone", 1) + "\n" + row(0, "phone", 0)], "duplicate pool index"),
    ([row(0, "phone", 3)], "invalid instance information"),
])
def test_pool_close_preserves_binding_on_unusable_listing(stopped_pool, monkeypatch, responses, error):
    service, _, _, _ = stopped_pool
    before = service._state_path.read_bytes()
    calls = pool_list_responses(monkeypatch, *responses)
    with pytest.raises(LDPlayerError, match=error):
        service.close(TASK_ID)
    assert len(calls) == len(responses)
    assert service._state_path.read_bytes() == before


def test_list2_retries_mixed_errors_within_the_same_budget(stopped_pool, monkeypatch, caplog):
    service, _, fake, clock = stopped_pool
    codes = iter([3221225477, -1073741819, 1, 0])

    def run(args, **kwargs):
        assert args[1:] == ["list2"]
        code = next(codes)
        return command_result(kwargs, b"PRIVATE", b"TOKEN", code) if code else fake(args, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)
    start = clock.time()
    assert service._list(start + 10)[0].name == "phone"
    assert clock.time() - start == pytest.approx(4.5)
    assert len(caplog.records) == 3
    assert all(record.backend_only for record in caplog.records)
    assert "PRIVATE" not in caplog.text and "TOKEN" not in caplog.text


@pytest.mark.parametrize("fail_first", [True, False])
def test_pool_rereads_only_the_listing_when_crash_and_missing_slot_coincide(stopped_pool, monkeypatch, fail_first):
    service, _, _, clock = stopped_pool
    before = service._state_path.read_bytes()
    responses = [(b"", 1), (b"", 0)]
    if not fail_first:
        responses.reverse()
    responses.append((row(0, "phone", 1).encode(), 0))
    timeouts = []

    def run(args, **kwargs):
        assert args[1:] == ["list2"]
        timeouts.append(kwargs["timeout"])
        data, code = responses.pop(0)
        return command_result(kwargs, data, returncode=code)

    monkeypatch.setattr(subprocess, "run", run)
    slot, = service.pool_status()
    assert slot["taskId"] == TASK_ID
    assert timeouts == pytest.approx([20, 18.5 if fail_first else 19.8, 18.3])
    assert service._state_path.read_bytes() == before


@pytest.mark.parametrize("outcome, launches", [
    ("stopped", 2), ("starting", 1), ("running", 1), ("process", 1), ("delayed", 1),
    ("renamed", 1), ("permanent", 2), ("nonzero", 1), ("deadline", 1),
])
def test_launch_crash_rechecks_instance_before_retry(stopped_pool, monkeypatch, outcome, launches):
    service, instance, fake, clock = stopped_pool
    commands = []

    def run(args, **kwargs):
        commands.append(args[1])
        if args[1] == "launch" and (commands.count("launch") == 1 or outcome == "permanent"):
            if outcome == "renamed":
                fake.instances["other"] = fake.instances.pop("phone")
            elif outcome in ("starting", "running"):
                fake.instances["phone"][1] = 2 if outcome == "starting" else 1
            return command_result(kwargs, returncode=1 if outcome == "nonzero" else 3221225477)
        if outcome == "process" and commands[-2:] == ["launch", "list2"]:
            # The player PID can appear before Android enters its starting state.
            fake.instances["phone"][1] = 1
            return command_result(kwargs, b"0,phone,0,0,0,1234,-1,1920,1080,280\n")
        if outcome == "delayed" and commands[-3:] == ["launch", "list2", "list2"]:
            fake.instances["phone"][1] = 2
        return fake(args, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)
    deadline = clock.time() + (.2 if outcome == "deadline" else 10)
    errors = {"renamed": "renamed", "permanent": "3221225477", "nonzero": "exit code 1", "deadline": "deadline"}
    if outcome in errors:
        with pytest.raises(LDPlayerError, match=errors[outcome]):
            service.start(instance, deadline)
        assert "adb" not in commands
    else:
        assert service.start(instance, deadline) == "emulator-5570"
    assert commands.count("launch") == launches
    if launches == 2:
        first = commands.index("launch")
        assert commands[first:first + 4] == ["launch", "list2", "list2", "launch"]
    assert clock.time() <= deadline


def test_launch_game_requires_serial_before_any_force_stop_or_runapp(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console)
    fake.instances = {"existing-zero": [0, 1]}
    service = pool_manager(tmp_path, monkeypatch, fake, (0,))
    service.reset_pool()
    instance = service.allocate(TASK_ID, time.time() + 10)
    calls_before = len(fake.calls)

    with pytest.raises(LDPlayerError, match="Start.*before launching"):
        service.launch_game(instance, "com.tencent.naruto", time.time() + 10)

    assert fake.calls[calls_before:] == [(fake.console, "list2")]


@pytest.fixture
def game_launch(tmp_path, monkeypatch):
    fake = FakeLDPlayer(tmp_path / "ldconsole.exe")
    fake.instances = {"existing-zero": [0, 0]}
    service = pool_manager(tmp_path, monkeypatch, fake, (0,))
    clock = Clock()
    monkeypatch.setattr("naruto_daily.login_service.ldplayer.time", clock)
    service.reset_pool()
    instance = service.allocate(TASK_ID, clock.time() + 10)
    service.start(instance, clock.time() + 10)
    fake.calls.clear()
    return service, instance, fake, clock


@pytest.mark.parametrize("code,pids,expected", [
    (0, b"5823 5824\r\n", True), (1, b"5823", False), (7, b"5823", False), (0, b"0", False),
])
def test_game_pid_probe_requires_both_success_and_valid_process_ids(
        game_launch, monkeypatch, code, pids, expected):
    service, instance, fake, clock = game_launch

    def probe(args, **kwargs):
        assert tuple(map(str, args)) == (fake.adb, "-s", instance.serial, "shell", "pidof", "com.tencent.KiHan")
        return command_result(kwargs, pids, returncode=code)

    monkeypatch.setattr("naruto_daily.login_service.ldplayer.subprocess.run", probe)
    assert service._game_running(instance.serial, "com.tencent.KiHan", clock.time() + 5) is expected


@pytest.mark.parametrize("appears_at,expected_attempts", [
    (0, 1), (5, 1), (10, 1), (11, 2), (21, 3), (51, 6), (60, 6), (None, 6),
])
def test_game_launch_checks_real_pid_and_retries_each_method_twice(
        game_launch, monkeypatch, appears_at, expected_attempts):
    service, instance, fake, clock = game_launch
    start = clock.time()
    launches = []
    package = "com.tencent.KiHan"
    adb = (fake.adb, "-s", "emulator-5570", "shell")
    runapp = (fake.console, "runapp", "--name", instance.name, "--packagename", package)
    fallback = (*adb, "am", "start", "-a", "android.intent.action.MAIN",
                "-c", "android.intent.category.LAUNCHER", "-p", package)

    def run(args, **kwargs):
        command = tuple(map(str, args))
        elapsed = clock.time() - start
        if command in (runapp, fallback):
            launches.append((command, elapsed))
            return command_result(kwargs)  # Both can report success without starting Android.
        if command == (*adb, "pidof", package):
            if appears_at is not None and elapsed >= appears_at:
                return command_result(kwargs, b"5823 5824\r\n")
            return command_result(kwargs, returncode=1)
        return fake(args, **kwargs)

    monkeypatch.setattr("naruto_daily.login_service.ldplayer.subprocess.run", run)
    if appears_at is None:
        with pytest.raises(LDPlayerError, match="游戏启动失败"):
            service.launch_game(instance, package, start + 600)
        assert clock.time() - start == 60
    else:
        service.launch_game(instance, package, start + 600)
        assert clock.time() - start == appears_at
    assert launches == [(command, i * 10) for i, command in
                        enumerate(([runapp, fallback] * 3)[:expected_attempts])]
    assert [cmd[-1] for cmd in fake.calls if "force-stop" in cmd] == [package, "com.tencent.mobileqq"]


@pytest.mark.parametrize("failure", ["exit", "timeout", "invalid_pid", "probe_timeout"])
def test_game_launch_recovers_from_command_and_probe_errors(game_launch, monkeypatch, caplog, failure):
    service, instance, fake, clock = game_launch
    start = clock.time()
    launches = []

    def run(args, **kwargs):
        if args[1] == "runapp":
            launches.append("runapp")
            if failure == "exit":
                return command_result(kwargs, b"PRIVATE", b"PRIVATE", 3221225477)
            if failure == "timeout":
                clock.sleep(kwargs["timeout"])
                raise subprocess.TimeoutExpired(args, kwargs["timeout"], stderr=b"PRIVATE")
        if "pidof" in args and "ADB" not in launches:
            if failure == "probe_timeout":
                clock.sleep(kwargs["timeout"])
                raise subprocess.TimeoutExpired(args, kwargs["timeout"], stderr=b"PRIVATE")
            if failure == "invalid_pid":
                return command_result(kwargs, b"PRIVATE error 123")
            return command_result(kwargs, returncode=1)
        if "am" in args and "start" in args:
            launches.append("ADB")
            return command_result(kwargs)
        return fake(args, **kwargs)

    monkeypatch.setattr("naruto_daily.login_service.ldplayer.subprocess.run", run)
    service.launch_game(instance, "com.tencent.KiHan", start + 600)
    assert launches == ["runapp", "ADB"]
    # A hanging pidof may consume the final pre-launch check under the lock.
    assert clock.time() - start == (11 if failure == "probe_timeout" else 10)
    assert "PRIVATE" not in caplog.text


def test_game_launch_exhausts_both_commands_without_leaking_output(game_launch, monkeypatch, caplog):
    service, instance, fake, clock = game_launch
    attempts = []

    def run(args, **kwargs):
        if args[1] == "runapp" or "start" in args:
            attempts.append("runapp" if args[1] == "runapp" else "ADB")
            return command_result(kwargs, b"PRIVATE", b"PRIVATE", 1)
        if "pidof" in args:
            return command_result(kwargs, b"0\r\n")
        return fake(args, **kwargs)

    monkeypatch.setattr("naruto_daily.login_service.ldplayer.subprocess.run", run)
    with pytest.raises(LDPlayerError, match="游戏启动失败") as caught:
        service.launch_game(instance, "com.tencent.KiHan", clock.time() + 600)
    assert attempts == ["runapp", "ADB"] * 3
    assert "PRIVATE" not in str(caught.value) + caplog.text


def test_game_launch_respects_short_login_deadline(game_launch, monkeypatch):
    service, instance, fake, clock = game_launch
    deadline = clock.time() + 2.5

    def run(args, **kwargs):
        assert 0 < kwargs["timeout"] <= deadline - clock.time()
        if "pidof" in args:
            return command_result(kwargs, returncode=1)
        return fake(args, **kwargs)

    monkeypatch.setattr("naruto_daily.login_service.ldplayer.subprocess.run", run)
    with pytest.raises(LDPlayerError, match="deadline"):
        service.launch_game(instance, "com.tencent.KiHan", deadline)
    assert clock.time() == deadline
    assert sum(cmd[1] == "runapp" for cmd in fake.calls) == 1


@pytest.mark.parametrize("changed", ["owner", "serial", "stopped"])
def test_game_launch_never_retries_on_a_changed_device(game_launch, monkeypatch, changed):
    service, instance, fake, clock = game_launch
    start = clock.time()

    def run(args, **kwargs):
        if "pidof" in args:
            if clock.time() == start:
                if changed == "owner":
                    # A different task can acquire the slot while we wait for the PID.
                    service.close(TASK_ID)
                    service.allocate("22222222-2222-4222-8222-222222222222", start + 60)
                elif changed == "stopped":
                    fake.instances[instance.name][1] = 0
            return command_result(kwargs, returncode=1)
        if changed == "serial" and "get-serialno" in args:
            return command_result(kwargs, b"emulator-5588")
        return fake(args, **kwargs)

    monkeypatch.setattr("naruto_daily.login_service.ldplayer.subprocess.run", run)
    with pytest.raises(LDPlayerOwnershipError):
        service.launch_game(instance, "com.tencent.KiHan", start + 600)
    assert sum(cmd[1] == "runapp" for cmd in fake.calls) == 1


@pytest.mark.parametrize("failures", [1, 3])
def test_start_retries_crashed_list2_without_relaunching(tmp_path, monkeypatch, failures):
    fake = FakeLDPlayer(tmp_path / "ldconsole.exe")
    service = manager(tmp_path, monkeypatch, fake)
    instance = service.allocate(TASK_ID, time.time() + 10)
    clock = Clock()
    monkeypatch.setattr("naruto_daily.login_service.ldplayer.time", clock)
    polls = []

    def crash_after_launch(args, **kwargs):
        result = fake(args, **kwargs)
        if args[1] == "list2" and fake.instances[NAME][1]:
            polls.append(clock.time())
            if len(polls) <= failures:
                result.returncode = 3221225477
        return result

    monkeypatch.setattr("naruto_daily.login_service.ldplayer.subprocess.run", crash_after_launch)
    assert service.start(instance, clock.time() + 10) == "emulator-5570"
    assert fake.calls.count((fake.console, "launch", "--name", NAME)) == 1
    assert len(polls) == failures + 1
    assert all(1 <= later - earlier <= 2 for earlier, later in zip(polls, polls[1:]))


@pytest.mark.parametrize("budget, attempts", [(10, 4), (3, 2), (1.5, 1), (0.5, 1)])
def test_list2_stops_at_retry_limit_or_deadline(tmp_path, monkeypatch, caplog, budget, attempts):
    service = LDPlayerManager(tmp_path / "ldconsole.exe", "template", tmp_path / "state")
    clock = Clock()
    timeouts = []

    def crash(args, **kwargs):
        assert args[1] == "list2"
        timeouts.append(kwargs["timeout"])
        return command_result(kwargs, b"PRIVATE", b"TOKEN", 3221225477)

    monkeypatch.setattr("naruto_daily.login_service.ldplayer.time", clock)
    monkeypatch.setattr("naruto_daily.login_service.ldplayer.subprocess.run", crash)
    started = clock.time()
    with pytest.raises(LDPlayerError, match="exit code 3221225477"):
        service._list(started + budget)

    assert len(timeouts) == attempts
    assert timeouts[-1] == pytest.approx(started + budget - clock.time())
    assert "PRIVATE" not in caplog.text and "TOKEN" not in caplog.text


def test_list2_starting_state_two_is_busy_until_adb_reports_ready(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"

    class StartingFake(FakeLDPlayer):
        def __call__(self, args, **kwargs):
            command = tuple(map(str, args))
            if command[:2] == (self.console, "launch"):
                self.calls.append(command)
                self.instances["existing-zero"][1] = 2
                return command_result(kwargs)
            if command[:2] == (self.console, "adb"):
                self.instances["existing-zero"][1] = 1
            return super().__call__(args, **kwargs)

    fake = StartingFake(console)
    fake.instances = {"existing-zero": [0, 0]}
    service = pool_manager(tmp_path, monkeypatch, fake, (0,))
    service.reset_pool()
    instance = service.allocate(TASK_ID, time.time() + 10)

    assert service.start(instance, time.time() + 10) == "emulator-5570"
    assert fake.instances["existing-zero"][1] == 1
    assert fake.calls.count((fake.console, "launch", "--name", "existing-zero")) == 1


def test_close_quits_list2_starting_state_two_and_waits_for_zero(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console)
    fake.instances = {"existing-zero": [0, 2]}
    service = pool_manager(tmp_path, monkeypatch, fake, (0,))
    service.reset_pool()
    service.allocate(TASK_ID, time.time() + 10)

    service.close(TASK_ID)

    assert (fake.console, "quit", "--name", "existing-zero") in fake.calls
    assert fake.instances["existing-zero"][1] == 0


def test_list2_rejects_unknown_runtime_state(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console)
    fake.instances = {"existing-zero": [0, 3]}
    service = pool_manager(tmp_path, monkeypatch, fake, (0,))

    with pytest.raises(LDPlayerError, match="invalid instance information"):
        service.reset_pool()
    assert fake.calls == [(fake.console, "list2")]


def test_pool_status_reports_each_slot_and_ignores_released_history(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console)
    fake.instances = {"existing-zero": [0, 0], "installed-template": [2, 0]}
    service = pool_manager(tmp_path, monkeypatch, fake)
    service.reset_pool()
    second_task = "22222222-2222-4222-8222-222222222222"
    service.allocate(TASK_ID, time.time() + 10)
    service.allocate(second_task, time.time() + 10)
    service.mark_ready(second_task)
    service.close(TASK_ID)

    assert service.pool_status() == [
        {"name": "existing-zero", "index": 0, "taskId": None, "state": "idle"},
        {"name": "installed-template", "index": 2, "taskId": second_task, "state": "qr_ready"},
    ]


def test_allocate_copies_stopped_template_and_persists_binding_atomically(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console)
    service = manager(tmp_path, monkeypatch, fake)

    instance = service.allocate(TASK_ID, time.time() + 10)

    assert instance == LDPlayerInstance(NAME, 8, None)
    assert fake.copy_count == 1
    state = json.loads((tmp_path / "state" / "bindings.json").read_text("utf-8"))
    assert state == {"bindings": {TASK_ID: {"index": 8, "name": NAME, "serial": None}}}
    assert not list((tmp_path / "state").glob("*.tmp"))


def test_allocate_reuses_persisted_instance_without_copying(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console)
    first = manager(tmp_path, monkeypatch, fake).allocate(TASK_ID, time.time() + 10)
    second = LDPlayerManager(console, fake.template, tmp_path / "state")

    reused = second.allocate(TASK_ID, time.time() + 10)

    assert reused == first
    assert fake.copy_count == 1


def test_allocate_serializes_concurrent_requests_for_same_task(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console)
    service = manager(tmp_path, monkeypatch, fake)
    gate = threading.Barrier(3)
    results = []

    def allocate():
        gate.wait()
        results.append(service.allocate(TASK_ID, time.time() + 10))

    workers = [threading.Thread(target=allocate) for _ in range(2)]
    for worker in workers:
        worker.start()
    gate.wait()
    for worker in workers:
        worker.join(2)

    assert results == [LDPlayerInstance(NAME, 8, None)] * 2
    assert fake.copy_count == 1


def test_three_threads_allocate_distinct_pool_slots_without_losing_bindings(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console)
    fake.instances = {f"pool-{index}": [index, 0] for index in range(3)}
    monkeypatch.setattr("naruto_daily.login_service.ldplayer.subprocess.run", fake)
    services = [LDPlayerManager(console, "", tmp_path / "state", pool_indices=(0, 1, 2))
                for _ in range(3)]
    services[0].reset_pool()
    task_ids = [TASK_ID, "22222222-2222-4222-8222-222222222222",
                "33333333-3333-4333-8333-333333333333"]
    gate = threading.Barrier(3)
    save_state = LDPlayerManager._save_state

    def delayed_save(service, bindings, **options):
        # Make stale-snapshot overwrites observable if state access is not exclusive.
        time.sleep(0.02)
        save_state(service, bindings, **options)

    monkeypatch.setattr(LDPlayerManager, "_save_state", delayed_save)

    def allocate(pair):
        service, task_id = pair
        gate.wait(timeout=5)
        return service.allocate(task_id, time.time() + 5)

    with ThreadPoolExecutor(max_workers=3) as executor:
        instances = list(executor.map(allocate, zip(services, task_ids)))

    assert {instance.index for instance in instances} == {0, 1, 2}
    bindings = json.loads((tmp_path / "state" / "bindings.json").read_text("utf-8"))["bindings"]
    assert set(bindings) == {"0", "1", "2"}
    assert {binding["taskId"] for binding in bindings.values()} == set(task_ids)


def test_waiting_for_another_thread_obeys_deadline_and_releases_lock(tmp_path):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    holder = LDPlayerManager(console, "clean-template", tmp_path / "state")
    contender = LDPlayerManager(console, "clean-template", tmp_path / "state")

    with ThreadPoolExecutor(max_workers=1) as executor:
        with holder._exclusive(time.time() + 5):
            waiting = executor.submit(contender.allocate, TASK_ID, time.time() + 0.05)
            with pytest.raises(LDPlayerError, match="deadline"):
                waiting.result(timeout=2)
        # A timed-out waiter must not leave the state locked for later operations.
        with contender._exclusive(time.time() + 5):
            assert not (tmp_path / "state" / "bindings.json").exists()


def test_allocate_serializes_copy_and_preserves_bindings_across_processes(tmp_path):
    ctx = multiprocessing.get_context("spawn")
    with ctx.Manager() as shared:
        console = tmp_path / "LDPlayer9" / "ldconsole.exe"
        instances = shared.dict({"clean-template": (7, 0)})
        counters = shared.dict(active=0, maximum=0, copies=0)
        guard = shared.RLock()
        gate = ctx.Barrier(2)
        results = ctx.Queue()
        task_ids = [TASK_ID, "22222222-2222-4222-8222-222222222222"]
        workers = [ctx.Process(
            target=allocate_in_process,
            args=(str(console), str(tmp_path / "state"), task_id, instances, counters, guard, gate, results),
        ) for task_id in task_ids]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(10)
            if worker.is_alive():
                worker.terminate()
                worker.join()
                pytest.fail("allocation process did not finish")

        outcomes = [results.get(timeout=1) for _ in workers]
        assert [outcome[0] for outcome in outcomes] == ["ok", "ok"], outcomes
        assert counters["copies"] == 2
        assert counters["maximum"] == 1
        bindings = json.loads((tmp_path / "state" / "bindings.json").read_text("utf-8"))["bindings"]
        assert set(bindings) == set(task_ids)


def test_waiting_for_process_lock_obeys_deadline(tmp_path, monkeypatch):
    ctx = multiprocessing.get_context("spawn")
    with ctx.Manager() as shared:
        console = tmp_path / "LDPlayer9" / "ldconsole.exe"
        instances = shared.dict({"clean-template": (7, 0)})
        counters = shared.dict(active=0, maximum=0, copies=0)
        guard = shared.RLock()
        copy_started = ctx.Event()
        results = ctx.Queue()
        holder = ctx.Process(
            target=allocate_in_process,
            args=(str(console), str(tmp_path / "state"), TASK_ID, instances, counters, guard,
                  None, results, copy_started, 0.5),
        )
        holder.start()
        assert copy_started.wait(5)

        fake = FakeLDPlayer(console)
        service = manager(tmp_path, monkeypatch, fake)
        with pytest.raises(LDPlayerError, match="deadline"):
            service.allocate("22222222-2222-4222-8222-222222222222", time.time() + 0.05)

        holder.join(10)
        if holder.is_alive():
            holder.terminate()
            holder.join()
            pytest.fail("lock holder did not finish")
        assert results.get(timeout=1)[0] == "ok"


def test_allocate_refuses_running_template_without_stopping_it(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console)
    fake.instances[fake.template][1] = 1
    service = manager(tmp_path, monkeypatch, fake)

    with pytest.raises(LDPlayerError, match="template is running.*close it manually"):
        service.allocate(TASK_ID, time.time() + 10)

    assert not any(call[1] in {"copy", "quit"} for call in fake.calls)


def test_allocate_never_uses_index_zero_as_template(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console)
    fake.instances[fake.template][0] = 0
    service = manager(tmp_path, monkeypatch, fake)

    with pytest.raises(LDPlayerError, match="index 0"):
        service.allocate(TASK_ID, time.time() + 10)

    assert not any(call[1] == "copy" for call in fake.calls)


def test_numeric_template_uses_index_semantics_even_if_a_name_matches(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console, template="7")
    fake.instances["7"] = [9, 1]
    fake.instances["actual-template"] = [7, 0]
    service = manager(tmp_path, monkeypatch, fake)

    assert service.allocate(TASK_ID, time.time() + 10) == LDPlayerInstance(NAME, 8, None)
    assert fake.copy_count == 1


def test_start_refreshes_index_and_verifies_serial_boot_and_resolution(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console)
    service = manager(tmp_path, monkeypatch, fake)
    instance = service.allocate(TASK_ID, time.time() + 10)
    fake.instances[NAME][0] = 8
    instance.index = 99

    serial = service.start(instance, time.time() + 10)

    assert serial == "emulator-5570"
    assert instance == LDPlayerInstance(NAME, 8, "emulator-5570")
    assert (fake.console, "launch", "--name", NAME) in fake.calls
    assert (fake.console, "adb", "--index", "8", "--command", "get-serialno") in fake.calls
    assert (fake.adb, "-s", serial, "shell", "getprop", "sys.boot_completed") in fake.calls
    assert (fake.adb, "-s", serial, "shell", "wm", "size") in fake.calls


def test_start_retries_serial_lookup_until_adb_is_ready(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console)
    service = manager(tmp_path, monkeypatch, fake)
    instance = service.allocate(TASK_ID, time.time() + 10)
    original = fake.__call__
    attempts = 0

    def delayed_serial(args, **kwargs):
        nonlocal attempts
        command = tuple(map(str, args))
        if command[:2] == (fake.console, "adb"):
            attempts += 1
            if attempts == 1:
                fake.calls.append(command)
                return command_result(kwargs, b"", b"ADB not ready", 1)
        return original(args, **kwargs)

    monkeypatch.setattr("naruto_daily.login_service.ldplayer.subprocess.run", delayed_serial)

    assert service.start(instance, time.time() + 10) == "emulator-5570"
    assert attempts == 2


def test_start_rejects_wrong_resolution_and_never_accepts_index_zero(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console)
    service = manager(tmp_path, monkeypatch, fake)
    instance = service.allocate(TASK_ID, time.time() + 10)

    original = fake.__call__
    def wrong_size(args, **kwargs):
        command = tuple(map(str, args))
        if command[0] == fake.adb and command[-2:] == ("wm", "size"):
            fake.calls.append(command)
            return command_result(kwargs, b"Physical size: 1280x720\n")
        return original(args, **kwargs)
    monkeypatch.setattr("naruto_daily.login_service.ldplayer.subprocess.run", wrong_size)
    with pytest.raises(LDPlayerError, match="1920x1080"):
        service.start(instance, time.time() + 0.05)

    fake.instances[NAME] = [0, 0]
    with pytest.raises(LDPlayerError, match="index 0"):
        service.start(instance, time.time() + 10)


def test_launch_game_refreshes_instance_and_close_only_quits(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console)
    service = manager(tmp_path, monkeypatch, fake)
    instance = service.allocate(TASK_ID, time.time() + 10)
    service.start(instance, time.time() + 10)

    instance.index = 123
    service.launch_game(instance, "com.tencent.naruto", time.time() + 10)
    service.close(TASK_ID)

    assert (fake.console, "runapp", "--name", NAME, "--packagename", "com.tencent.naruto") in fake.calls
    assert (fake.console, "quit", "--name", NAME) in fake.calls
    assert not any(call[1] == "remove" for call in fake.calls if call[0] == fake.console)
    assert (tmp_path / "state" / "bindings.json").exists()
    assert json.loads((tmp_path / "state" / "bindings.json").read_text("utf-8"))["bindings"][TASK_ID]["name"] == NAME


def test_timed_out_copy_keeps_binding_so_late_instance_can_be_closed(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console)
    service = manager(tmp_path, monkeypatch, fake)
    original = fake.__call__

    def timeout_copy(args, **kwargs):
        command = tuple(map(str, args))
        if command[:2] == (fake.console, "copy"):
            fake.calls.append(command)
            raise subprocess.TimeoutExpired(command, kwargs["timeout"], output=b"SECRET-OUTPUT")
        return original(args, **kwargs)

    monkeypatch.setattr("naruto_daily.login_service.ldplayer.subprocess.run", timeout_copy)
    with pytest.raises(LDPlayerError) as exc:
        service.allocate(TASK_ID, time.time() + 10)
    assert "SECRET" not in str(exc.value)
    binding = json.loads((tmp_path / "state" / "bindings.json").read_text("utf-8"))["bindings"][TASK_ID]
    assert binding == {"index": None, "name": NAME, "serial": None}

    fake.instances[NAME] = [8, 1]
    monkeypatch.setattr("naruto_daily.login_service.ldplayer.subprocess.run", fake)
    service.close(TASK_ID)
    assert fake.instances[NAME][1] == 0
    assert not any(call[1] == "remove" for call in fake.calls if call[0] == fake.console)


def test_copy_uses_task_deadline_and_exit_one_succeeds_only_when_target_exists(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console)
    original = fake.__call__

    def exit_one_with_instance(args, **kwargs):
        command = tuple(map(str, args))
        if command[:2] == (fake.console, "copy"):
            fake.calls.append(command)
            fake.timeouts.append((command, kwargs["timeout"]))
            fake.instances[NAME] = [8, 0]
            return command_result(kwargs, b"copy reported failure", b"private detail", 1)
        return original(args, **kwargs)

    monkeypatch.setattr("naruto_daily.login_service.ldplayer.subprocess.run", exit_one_with_instance)
    service = LDPlayerManager(console, fake.template, tmp_path / "state")

    assert service.allocate(TASK_ID, time.time() + 60) == LDPlayerInstance(NAME, 8, None)
    copy_timeout = next(timeout for command, timeout in fake.timeouts if command[:2] == (fake.console, "copy"))
    assert copy_timeout > 50

    second_task = "22222222-2222-4222-8222-222222222222"
    second_name = f"nd-{second_task}"

    def exit_one_without_instance(args, **kwargs):
        command = tuple(map(str, args))
        if command[:2] == (fake.console, "copy") and command[command.index("--name") + 1] == second_name:
            fake.calls.append(command)
            return command_result(kwargs, b"PRIVATE", b"TOKEN", 1)
        return original(args, **kwargs)

    monkeypatch.setattr("naruto_daily.login_service.ldplayer.subprocess.run", exit_one_without_instance)
    with pytest.raises(LDPlayerError) as exc:
        service.allocate(second_task, time.time() + 10)
    assert "PRIVATE" not in str(exc.value)
    assert "TOKEN" not in str(exc.value)


@pytest.mark.parametrize("index, code, valid", [(3, 3, True), (8, 8, True), (8, 3, False),
                                                (None, 3, False), (0, 3, False), (3, -1, False)])
def test_copy_accepts_instance_number_only_after_matching_list2(tmp_path, monkeypatch, index, code, valid):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console)

    def copy_index(args, **kwargs):
        if args[1] != "copy":
            return fake(args, **kwargs)
        fake.copy_count += 1
        if index is not None:
            fake.instances[NAME] = [index, 0]
        return command_result(kwargs, b"private output", b"private detail", code)

    monkeypatch.setattr("naruto_daily.login_service.ldplayer.subprocess.run", copy_index)
    service = LDPlayerManager(console, fake.template, tmp_path / "state")
    if valid:
        for _ in range(2):
            assert service.allocate(TASK_ID, time.time() + 10) == LDPlayerInstance(NAME, index, None)
    else:
        with pytest.raises(LDPlayerError) as error:
            service.allocate(TASK_ID, time.time() + 10)
        assert "private" not in str(error.value)
        assert service._load_state()[TASK_ID]["index"] is None
    assert fake.copy_count == 1


def test_list2_accepts_gb18030_and_errors_never_expose_process_output(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console, template="干净模板")
    original = fake.__call__

    def encoded(args, **kwargs):
        command = tuple(map(str, args))
        if command[:2] == (fake.console, "list2"):
            fake.calls.append(command)
            lines = [row(index, name, running) for name, (index, running) in fake.instances.items()]
            return command_result(kwargs, ("\n".join(lines) + "\n").encode("gb18030"))
        if command[:2] == (fake.console, "copy"):
            return command_result(kwargs, b"PRIVATE", b"TOKEN", 1)
        return original(args, **kwargs)

    monkeypatch.setattr("naruto_daily.login_service.ldplayer.subprocess.run", encoded)
    service = LDPlayerManager(console, fake.template, tmp_path / "state")
    with pytest.raises(LDPlayerError) as exc:
        service.allocate(TASK_ID, time.time() + 10)
    assert "PRIVATE" not in str(exc.value)
    assert "TOKEN" not in str(exc.value)


def test_invalid_task_package_state_and_expired_deadline_fail_safely(tmp_path, monkeypatch):
    console = tmp_path / "LDPlayer9" / "ldconsole.exe"
    fake = FakeLDPlayer(console)
    service = manager(tmp_path, monkeypatch, fake)

    with pytest.raises(LDPlayerError, match="task id"):
        service.allocate("../../other", time.time() + 10)
    with pytest.raises(LDPlayerError, match="deadline"):
        service.allocate(TASK_ID, time.time() - 1)
    assert not fake.calls

    instance = service.allocate(TASK_ID, time.time() + 10)
    with pytest.raises(LDPlayerError, match="package"):
        service.launch_game(instance, "bad package", time.time() + 10)

    (tmp_path / "state" / "bindings.json").write_text("not-json", "utf-8")
    with pytest.raises(LDPlayerError, match="state"):
        LDPlayerManager(console, fake.template, tmp_path / "state").allocate(TASK_ID, time.time() + 10)
