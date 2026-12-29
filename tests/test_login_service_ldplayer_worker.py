import base64
from datetime import datetime, timezone
from io import StringIO
import json
from pathlib import Path
import sys

import pytest

from naruto_daily.login_service import ldplayer_worker
from naruto_daily.common.execution import DailyDeadlineExceeded
from naruto_team_raid import RaidLevelMissing, RaidLoginChoiceRequired


TASK_ID = "11111111-1111-4111-8111-111111111111"
PNG = b"\x89PNG\r\n\x1a\nqr-fixture"


def request(now: float = 1_800_000_000.0, **changes):
    expires_at = datetime.fromtimestamp(now + 300, timezone.utc).isoformat().replace("+00:00", "Z")
    value = {
        "type": "start",
        "id": TASK_ID,
        "expiresAt": expires_at,
        "consolePath": "C:/LDPlayer/ldconsole.exe",
        "template": "clean-template",
        "stateDir": "C:/service/state",
        "package": "com.tencent.naruto",
        "commandTimeout": 23,
    }
    value.update(changes)
    return value


def invoke(monkeypatch, message, dependencies, *, now=1_800_000_000.0):
    monkeypatch.setattr(ldplayer_worker, "_load_dependencies", lambda: dependencies)
    output = StringIO()
    code = ldplayer_worker.main(
        input_stream=StringIO(json.dumps(message) + "\n"),
        output_stream=output,
        clock=lambda: now,
        use_watchdog=False,
    )
    return code, [json.loads(line) for line in output.getvalue().splitlines()]


def test_worker_limits_opencv_threads_when_loading_drivers(monkeypatch):
    calls = []
    monkeypatch.setattr("cv2.setNumThreads", calls.append)
    ldplayer_worker._load_dependencies()
    assert calls == ([1] if sys.platform == "win32" else [])


def test_worker_runs_ldplayer_and_qr_navigation_protocol(monkeypatch):
    calls = []

    class DriverError(RuntimeError):
        pass

    class Manager:
        def __init__(self, **kwargs):
            calls.append(("manager", kwargs))
            self.adb_path = Path("C:/LDPlayer/adb.exe")

        def allocate(self, task_id, deadline):
            calls.append(("allocate", task_id, deadline))
            return "instance"

        def start(self, instance, deadline):
            calls.append(("start", instance, deadline))
            return "emulator-5570"

        def launch_game(self, instance, package, deadline):
            calls.append(("launch", instance, package, deadline))

    class Device:
        def __init__(self, adb_path, serial, deadline, command_timeout=20, *, game_package, login_type):
            calls.append(("device", adb_path, serial, deadline, command_timeout, game_package, login_type))

    def fetch(device, *, require_channel_selection):
        assert require_channel_selection is True
        calls.append(("fetch", device.__class__.__name__))
        return PNG

    now = 1_800_000_000.0
    code, events = invoke(monkeypatch, request(now), (Manager, DriverError, Device, fetch), now=now)

    deadline = now + 300
    assert code == 0
    assert events == [
        {"type": "stage", "status": "starting_emulator"},
        {"type": "stage", "status": "opening_game"},
        {"type": "stage", "status": "preparing_qr"},
        {"type": "qr", "png": base64.b64encode(PNG).decode("ascii")},
    ]
    assert calls == [
        ("manager", {
            "console_path": Path("C:/LDPlayer/ldconsole.exe"),
            "template": "clean-template",
            "state_dir": Path("C:/service/state"),
            "command_timeout": 23.0,
        }),
        ("allocate", TASK_ID, deadline),
        ("start", "instance", deadline),
        ("launch", "instance", "com.tencent.naruto", deadline),
        ("device", Path("C:/LDPlayer/adb.exe"), "emulator-5570", deadline, 23.0, "com.tencent.naruto", "android_qq"),
        ("fetch", "Device"),
    ]


def test_worker_passes_nonempty_pool_indices_and_allows_empty_template(monkeypatch):
    observed = {}

    class DriverError(RuntimeError):
        pass

    class Manager:
        adb_path = Path("adb.exe")

        def __init__(self, **kwargs):
            observed.update(kwargs)

        def allocate(self, task_id, deadline):
            return object()

        def start(self, instance, deadline):
            return "emulator-5570"

        def launch_game(self, instance, package, deadline):
            pass

    class Device:
        def __init__(self, *args, **kwargs):
            pass

    code, _ = invoke(
        monkeypatch,
        request(template="", poolIndices=[0, 2]),
        (Manager, DriverError, Device, lambda device, **kwargs: PNG),
    )

    assert code == 0
    assert observed["pool_indices"] == (0, 2)
    assert observed["template"] == ""


@pytest.mark.parametrize(
    "changes",
    [
        {"type": "other"},
        {"id": "not-a-uuid"},
        {"id": "11111111-1111-1111-8111-111111111111"},
        {"expiresAt": "2030-01-01T00:00:00"},
        {"expiresAt": datetime.fromtimestamp(1_800_000_000, timezone.utc).isoformat()},
        {"expiresAt": datetime.fromtimestamp(1_800_000_601, timezone.utc).isoformat()},
        {"consolePath": ""},
        {"template": ""},
        {"stateDir": ""},
        {"package": ""},
        {"commandTimeout": True},
        {"commandTimeout": 0},
        {"poolIndices": "0,2"},
        {"poolIndices": [-1]},
        {"poolIndices": [True]},
        {"poolIndices": [0, 0]},
        {"template": "", "poolIndices": []},
    ],
)
def test_invalid_start_request_only_emits_configuration_error(monkeypatch, changes):
    code, events = invoke(
        monkeypatch,
        request(**changes),
        dependencies=None,
    )

    assert code == 1
    assert events == [{"type": "error", "code": "configuration_error"}]


def test_worker_maps_each_operation_failure_without_exposing_credentials(monkeypatch):
    class DriverError(RuntimeError):
        pass

    class Manager:
        adb_path = Path("adb.exe")

        def __init__(self, **kwargs):
            pass

        def allocate(self, task_id, deadline):
            raise DriverError("redis://user:secret@private-host")

    class Device:
        pass

    code, events = invoke(
        monkeypatch,
        request(),
        (Manager, DriverError, Device, lambda device, **kwargs: PNG),
    )

    assert code == 1
    assert events[-1] == {"type": "error", "code": "emulator_start_failed"}
    assert "secret" not in json.dumps(events)


def test_timeout_and_invalid_qr_have_fixed_error_codes(monkeypatch):
    class DriverError(RuntimeError):
        pass

    class TimeoutManager:
        adb_path = Path("adb.exe")

        def __init__(self, **kwargs):
            pass

        def allocate(self, task_id, deadline):
            raise TimeoutError("private timeout detail")

    code, events = invoke(
        monkeypatch, request(), (TimeoutManager, DriverError, object, lambda device, **kwargs: PNG)
    )
    assert code == 1
    assert events[-1] == {"type": "error", "code": "command_timeout"}

    class Manager:
        adb_path = Path("adb.exe")

        def __init__(self, **kwargs):
            pass

        def allocate(self, task_id, deadline):
            return object()

        def start(self, instance, deadline):
            return "emulator-5570"

        def launch_game(self, instance, package, deadline):
            pass

    class Device:
        def __init__(self, *args, **kwargs):
            pass

    code, events = invoke(
        monkeypatch, request(), (Manager, DriverError, Device, lambda device, **kwargs: b"not-png")
    )
    assert code == 1
    assert events[-1] == {"type": "error", "code": "qr_not_found"}


def test_game_launch_driver_error_has_specific_safe_code(monkeypatch):
    class DriverError(RuntimeError):
        pass

    class Manager:
        adb_path = Path("adb.exe")

        def __init__(self, **kwargs):
            pass

        def allocate(self, task_id, deadline):
            return object()

        def start(self, instance, deadline):
            return "emulator-5570"

        def launch_game(self, instance, package, deadline):
            raise DriverError("private game output")

    code, events = invoke(
        monkeypatch, request(), (Manager, DriverError, object, lambda device, **kwargs: PNG)
    )

    assert code == 1
    assert events[-1] == {"type": "error", "code": "game_launch_failed"}
    assert any(event.get("message", "").startswith("具体错误：DriverError: private game output；")
               for event in events)


def daily_dependencies(calls):
    class DriverError(RuntimeError):
        pass

    class Manager:
        adb_path = Path("C:/LDPlayer/adb.exe")

        def capture_apps_installed(self, instance, deadline):
            return False

        def __init__(self, **kwargs):
            pass

        def allocate(self, task_id, deadline):
            calls.append("allocate")
            return "bound-instance"

        def start(self, instance, deadline):
            assert instance == "bound-instance"
            calls.append("start")
            return "emulator-5570"

        def launch_game(self, instance, package, deadline):
            assert instance == "bound-instance"
            calls.append("launch")

    class Device:
        def __init__(self, adb_path, serial, deadline, command_timeout, *, game_package, login_type):
            assert serial == "emulator-5570"
            assert game_package == "com.tencent.naruto"

    def fetch(device, *, require_channel_selection):
        assert require_channel_selection is True
        calls.append("qr")
        return PNG

    return Manager, DriverError, Device, fetch


def test_daily_worker_binds_module_events_to_its_device(monkeypatch, tmp_path):
    from naruto_daily.common.module_reporting import module_scope

    class Session:
        def __init__(self, **kwargs):
            pass

        def wait_for_authorization(self, deadline):
            pass

        def finish_login(self, deadline):
            with module_scope('return_to_main'):
                pass

        def run_daily(self, deadline):
            with module_scope('handle_free_recruit'):
                pass
            return 1

    monkeypatch.setattr(ldplayer_worker, '_load_daily_session', lambda: Session)
    code, events = invoke(monkeypatch,
        request(dailyConfigPath=str(tmp_path / 'daily.json'), dailyTimeoutSeconds=3000),
        daily_dependencies([]))
    assert code == 0
    assert [event for event in events if event['type'] == 'module'] == [
        {'type': 'module', 'state': state, 'name': name, 'serial': 'emulator-5570'}
        for name in ('return_to_main', 'handle_free_recruit')
        for state in ('started', 'finished')
    ]


@pytest.mark.parametrize('completed_battles,error,expected_error', [
    (0, None, None),
    (4, None, None),
    (None, RuntimeError('private secret failure'), 'daily_failed'),
    (None, DailyDeadlineExceeded('private secret deadline'), 'daily_timeout'),
])
def test_secret_completion_stops_real_runner_and_preserves_worker_success_protocol(
    monkeypatch, tmp_path, completed_battles, error, expected_error,
):
    from naruto_daily import runner
    from naruto_daily.common.execution import execution_scope

    now = 1_800_000_000.0
    calls = []
    client = object()
    actions = [
        {'type': 'wait', 'seconds': 0},
        {'type': 'handle_secret_realm'},
        {'type': 'return_to_main'},
    ]

    def secret(device, action, **kwargs):
        assert device is client and action['type'] == 'handle_secret_realm'
        calls.append('secret')
        if error is not None:
            raise error
        # The handler returns the completed battle count after confirming zero tickets.
        return completed_battles

    def forbidden_return(*args, **kwargs):
        raise AssertionError('确认秘境券数为零后不能再执行回主界面')

    class DailySession:
        def __init__(self, **kwargs):
            pass

        def wait_for_authorization(self, deadline):
            pass

        def finish_login(self, deadline):
            pass

        def run_daily(self, deadline):
            calls.append('daily')
            with execution_scope(deadline, clock=lambda: now, sleep=lambda _: None):
                return runner.ActionRunner(client, sleep=lambda _: None).run(actions).action_count

    monkeypatch.setattr(runner, 'handle_secret_realm', secret)
    monkeypatch.setattr(runner, 'return_to_main', forbidden_return)
    monkeypatch.setattr(ldplayer_worker, '_load_daily_session', lambda: DailySession)
    code, events = invoke(
        monkeypatch,
        request(now, dailyConfigPath=str(tmp_path / 'daily.json'), dailyTimeoutSeconds=600),
        daily_dependencies(calls), now=now,
    )

    assert calls == ['allocate', 'start', 'launch', 'qr', 'daily', 'secret']
    if expected_error is None:
        assert code == 0
        assert events[-1] == {'type': 'daily_completed', 'actionCount': 2}
        assert sum(event['type'] == 'daily_completed' for event in events) == 1
        assert not any(event['type'] == 'error' for event in events)
    else:
        assert code == 1
        assert events[-1] == {'type': 'error', 'code': expected_error}
        assert not any(event['type'] == 'daily_completed' for event in events)


@pytest.mark.parametrize("options,enabled,mode", [
    (None, True, 'all'), ({}, True, 'all'), ({"equipmentStamina": True}, True, 'all'),
    ({"equipmentStamina": False}, False, 'all'), ({'secretRealmOnce': True}, True, 'once'),
    ({'equipmentStamina': False, 'secretRealmOnce': True}, False, 'once'),
    ({'equipmentStamina': False, 'secretRealmMode': 'once'}, False, 'once'),
    ({'equipmentStamina': True, 'secretRealmMode': 'all'}, True, 'all'),
    ({'equipmentStamina': False, 'secretRealmMode': 'skip'}, False, 'skip'),
    ({'mainTask': 'team_raid', 'teamRaidMode': 'ten_tails', 'secretRealmMode': 'skip'}, True, 'skip'),
    ({'mainTask': 'team_raid'}, True, 'all'),
    ({'mainTask': 'team_raid', 'teamRaidMode': 'limbo'}, True, 'all'),
    ({'mainTask': 'team_raid', 'teamRaidMode': 'shinobi_war', 'teamRaidRulesVersion': 2}, True, 'all'),
])
def test_daily_worker_extends_deadline_at_authorization_and_shares_budget_with_login_finish(
    monkeypatch, tmp_path, options, enabled, mode,
):
    now = 1_800_000_000.0
    clock = [now]
    calls = []

    class ProtocolOutput(StringIO):
        def flush(self):
            self.flushed = self.getvalue()

    output = ProtocolOutput()
    config_path = tmp_path / "daily.json"

    class DailySession:
        def __init__(self, **kwargs):
            calls.append("configure")
            expected = {"equipmentStamina": enabled, 'secretRealmMode': mode}
            if options and options.get('mainTask') == 'team_raid':
                expected.update(mainTask='team_raid', teamRaidMode='ten_tails')
                expected.update(options)
            assert kwargs == {
                "config_path": config_path, "adb_path": Path("C:/LDPlayer/adb.exe"),
                "serial": "emulator-5570", "command_timeout": 23,
                "user_options": expected,
                **({'game_package': 'com.tencent.naruto'} if expected.get('mainTask') == 'team_raid' else {}),
            }
            self.logged_in = False

        def wait_for_authorization(self, deadline):
            calls.append("authorize")
            assert deadline == now + 300
            assert json.loads(output.flushed.splitlines()[-1])["type"] == "qr"
            clock[0] = now + 299

        def finish_login(self, deadline):
            calls.append("finish_login")
            assert deadline == now + 359
            assert json.loads(output.flushed.splitlines()[-1]) == {
                "type": "authorized", "executionDeadline": deadline,
            }
            assert not any(json.loads(line)["type"] == "logged_in"
                           for line in output.flushed.splitlines())
            # Clearing post-login popups is allowed to cross the original QR expiry.
            clock[0] = now + 330
            self.logged_in = True

        def run_daily(self, deadline):
            calls.append("daily")
            assert self.logged_in
            assert deadline == now + 359  # Finishing login consumed the same budget.
            assert json.loads(output.flushed.splitlines()[-1]) == {"type": "logged_in"}
            clock[0] = now + 340  # Original login expiry must no longer stop daily work.
            return 12

    monkeypatch.setattr(ldplayer_worker, "_load_dependencies", lambda: daily_dependencies(calls))
    monkeypatch.setattr(ldplayer_worker, "_load_daily_session", lambda: DailySession)
    message = request(now, dailyConfigPath=str(config_path), dailyTimeoutSeconds=60)
    if options is not None:
        message["userOptions"] = options
    code = ldplayer_worker.main(
        input_stream=StringIO(json.dumps(message) + "\n"), output_stream=output,
        clock=lambda: clock[0], use_watchdog=False,
    )
    events = [json.loads(line) for line in output.getvalue().splitlines()]
    assert code == 0
    assert calls == ["allocate", "start", "configure", "launch", "qr", "authorize", "finish_login", "daily"]
    assert [event["type"] for event in events if event['type'] != 'log'] == [
        "stage", "stage", "stage", "qr", "authorized", "logged_in", "daily_completed",
    ]
    assert events[-1] == {"type": "daily_completed", "actionCount": 12}


@pytest.mark.parametrize("options", [
    None, [], False, "false", 0, {"equipmentStamina": None}, {"equipmentStamina": 0},
    {"equipmentStamina": "false"}, {"equipmentStamina": False, "unknown": True},
    {'secretRealmOnce': None}, {'secretRealmOnce': 'false'}, {'secretRealmOnce': 0},
    {'secretRealmOnce': 1}, {'secretRealmOnce': []}, {'secretRealmOnce': {}},
    {'secretRealmMode': None}, {'secretRealmMode': True}, {'secretRealmMode': []},
    {'secretRealmMode': 'unknown'}, {'secretRealmMode': 'once', 'secretRealmOnce': False},
    {'teamRaidMode': 'practice'},
    {'mainTask': 'team_raid', 'teamRaidMode': 'other'},
    {'mainTask': 'daily', 'teamRaidMode': 'ten_tails'},
])
def test_invalid_user_options_fail_before_driver_initialization(monkeypatch, options):
    loaded = []
    monkeypatch.setattr(ldplayer_worker, "_load_dependencies", lambda: loaded.append(True))
    output = StringIO()
    code = ldplayer_worker.main(
        input_stream=StringIO(json.dumps(request(userOptions=options)) + "\n"),
        output_stream=output, clock=lambda: 1_800_000_000.0, use_watchdog=False,
    )
    assert code == 1
    assert loaded == []
    assert [json.loads(line) for line in output.getvalue().splitlines()] == [
        {"type": "error", "code": "configuration_error"},
    ]


@pytest.mark.parametrize("phase,error,expected", [
    ("configure", RuntimeError("private config detail"), "configuration_error"),
    ("configure", TimeoutError("private config detail"), "configuration_error"),
    ("login", RuntimeError("private login detail"), "login_failed"),
    ("login", TimeoutError("private login detail"), "login_timeout"),
    ("login_finish", RuntimeError("private finish detail"), "login_finish_failed"),
    ("login_finish", TimeoutError("private finish detail"), "login_finish_failed"),
    ("login_finish", DailyDeadlineExceeded("private finish detail"), "login_finish_timeout"),
    ("login_finish", RaidLoginChoiceRequired("等待选择圣诞袜"), "raid_login_choice"),
    ("daily", RaidLoginChoiceRequired("重登后等待选择圣诞袜"), "raid_login_choice"),
    ("daily", RaidLevelMissing("未找到 150 级挑战选项"), "raid_level_missing"),
    ("daily", RuntimeError("private daily detail"), "daily_failed"),
    ("daily", TimeoutError("private daily detail"), "daily_failed"),
    ("daily", DailyDeadlineExceeded("private daily detail"), "daily_timeout"),
    ("daily", RuntimeError("HTTP 401 request_timeout=15.00s"), "daily_failed"),
    ("login", RuntimeError("HTTP 401 request_timeout=15.00s"), "login_failed"),
    ("login_finish", RuntimeError("HTTP 401 request_timeout=15.00s"), "login_finish_failed"),
])
def test_daily_worker_maps_failures_and_publishes_sanitized_error_details(monkeypatch, tmp_path, capsys, phase, error, expected):
    calls = []

    class DailySession:
        def __init__(self, **kwargs):
            if phase == "configure":
                raise error

        def wait_for_authorization(self, deadline):
            if phase == "login":
                raise error

        def finish_login(self, deadline):
            if phase == "login_finish":
                raise error

        def run_daily(self, deadline):
            calls.append("daily")
            raise error

    monkeypatch.setattr(ldplayer_worker, "_load_daily_session", lambda: DailySession)
    code, events = invoke(
        monkeypatch,
        request(dailyConfigPath=str(tmp_path / "daily.json"), dailyTimeoutSeconds=600),
        daily_dependencies(calls),
    )
    assert code == 1
    assert events[-1] == {"type": "error", "code": expected}
    assert any(
        event["type"] == "log" and event.get("level") == "ERROR"
        and event["message"].startswith(f"具体错误：{type(error).__name__}: {error}；")
        for event in events
    )
    assert "Traceback" not in json.dumps(events)
    terminal = capsys.readouterr().err
    assert "Traceback (most recent call last)" in terminal
    assert f"{type(error).__name__}: {error}" in terminal
    assert not any(event["type"] == "daily_completed" for event in events)
    if phase == "configure":
        assert calls == ["allocate", "start"]
    elif phase in {"login", "login_finish"}:
        assert not any(event["type"] == "logged_in" for event in events)
        assert "daily" not in calls
        assert any(event["type"] == "authorized" for event in events) == (phase == "login_finish")


@pytest.mark.parametrize("phase,expected", [
    ("login", "login_timeout"), ("login_finish", "login_finish_timeout"), ("daily", "daily_timeout"),
])
def test_daily_worker_rejects_success_returned_after_deadline(monkeypatch, tmp_path, phase, expected):
    now = 1_800_000_000.0
    clock = [now]

    class DailySession:
        def __init__(self, **kwargs):
            pass

        def wait_for_authorization(self, deadline):
            if phase == "login":
                clock[0] = deadline

        def finish_login(self, deadline):
            if phase == "login_finish":
                clock[0] = deadline

        def run_daily(self, deadline):
            clock[0] = deadline
            return 1

    monkeypatch.setattr(ldplayer_worker, "_load_dependencies", lambda: daily_dependencies([]))
    monkeypatch.setattr(ldplayer_worker, "_load_daily_session", lambda: DailySession)
    output = StringIO()
    code = ldplayer_worker.main(
        input_stream=StringIO(json.dumps(request(
            now, dailyConfigPath=str(tmp_path / "daily.json"), dailyTimeoutSeconds=60,
        )) + "\n"), output_stream=output, clock=lambda: clock[0], use_watchdog=False,
    )
    events = [json.loads(line) for line in output.getvalue().splitlines()]
    assert code == 1
    assert events[-1] == {"type": "error", "code": expected}
    if phase in {"login", "login_finish"}:
        assert not any(event["type"] in {"logged_in", "daily_completed"} for event in events)


def test_daily_legacy_prints_cannot_corrupt_stdout_protocol(monkeypatch, tmp_path, capsys):
    class DailySession:
        def __init__(self, **kwargs):
            print("construct daily session")

        def wait_for_authorization(self, deadline):
            print("wait for authorization")

        def finish_login(self, deadline):
            print("finish login")

        def run_daily(self, deadline):
            print("run daily tasks")
            return 1

    def load_daily():
        print("import legacy tasks")
        return DailySession

    monkeypatch.setattr(ldplayer_worker, "_load_dependencies", lambda: daily_dependencies([]))
    monkeypatch.setattr(ldplayer_worker, "_load_daily_session", load_daily)
    code = ldplayer_worker.main(
        input_stream=StringIO(json.dumps(request(
            dailyConfigPath=str(tmp_path / "daily.json"), dailyTimeoutSeconds=600,
        )) + "\n"), clock=lambda: 1_800_000_000.0, use_watchdog=False,
    )
    captured = capsys.readouterr()
    events = [json.loads(line) for line in captured.out.splitlines()]
    assert code == 0
    assert events[-1] == {"type": "daily_completed", "actionCount": 1}
    assert captured.err.splitlines() == [
        "INFO 多模态网关已初始化：active_channels=yuwan",
        "import legacy tasks", "construct daily session", "wait for authorization", "finish login", "run daily tasks",
    ]


@pytest.mark.parametrize("changes", [
    {"dailyConfigPath": "/absolute/daily.json"},
    {"dailyTimeoutSeconds": 600},
    {"dailyConfigPath": None, "dailyTimeoutSeconds": 600},
    {"dailyConfigPath": "", "dailyTimeoutSeconds": 600},
    {"dailyConfigPath": "  ", "dailyTimeoutSeconds": 600},
    {"dailyConfigPath": "relative/daily.json", "dailyTimeoutSeconds": 600},
    {"dailyConfigPath": [], "dailyTimeoutSeconds": 600},
])
def test_daily_options_must_be_supplied_together_with_an_absolute_path(monkeypatch, changes):
    code, events = invoke(monkeypatch, request(**changes), dependencies=None)
    assert code == 1
    assert events == [{"type": "error", "code": "configuration_error"}]


@pytest.mark.parametrize("timeout", [None, True, "60", 0, -1, 0.9, 86_401, float("nan"), float("inf")])
def test_daily_timeout_is_a_bounded_finite_number(monkeypatch, tmp_path, timeout):
    code, events = invoke(monkeypatch, request(
        dailyConfigPath=str(tmp_path / "daily.json"), dailyTimeoutSeconds=timeout,
    ), dependencies=None)
    assert code == 1
    assert events == [{"type": "error", "code": "configuration_error"}]


@pytest.mark.parametrize("timeout,expected", [
    (1, 1), (1.5, 1.5), (1500, 1500), (2100, 2100), (2101, 2101),
    (2999, 2999), (3000, 3000), (3001, 3000), (7200, 3000), (86_400, 3000),
])
def test_daily_timeout_accepts_bounds_and_fractional_seconds(monkeypatch, tmp_path, timeout, expected):
    class DailySession:
        def __init__(self, **kwargs):
            pass

        def wait_for_authorization(self, deadline):
            pass

        def finish_login(self, deadline):
            pass

        def run_daily(self, deadline):
            assert deadline == 1_800_000_000.0 + expected
            return 0

    monkeypatch.setattr(ldplayer_worker, "_load_daily_session", lambda: DailySession)
    code, events = invoke(monkeypatch, request(
        dailyConfigPath=str(tmp_path / "daily.json"), dailyTimeoutSeconds=timeout,
    ), daily_dependencies([]))
    assert code == 0
    assert events[-1] == {"type": "daily_completed", "actionCount": 0}


@pytest.mark.parametrize("elapsed,success", [(3001, True), (3599, True), (3600, False)])
def test_raid_one_hour_includes_login_finish(monkeypatch, tmp_path, elapsed, success):
    now = 1_800_000_000
    clock = [now]

    class Session:
        def __init__(self, **kwargs):
            pass

        def wait_for_authorization(self, deadline):
            assert deadline == now + 300
            clock[0] += 90

        def finish_login(self, deadline):
            assert deadline == now + 90 + 3600
            clock[0] += 30

        def run_daily(self, deadline):
            assert deadline == now + 90 + 3600
            clock[0] = now + 90 + elapsed
            return 1

    monkeypatch.setattr(ldplayer_worker, "_load_dependencies", lambda: daily_dependencies([]))
    monkeypatch.setattr(ldplayer_worker, "_load_daily_session", lambda: Session)
    message = request(now, dailyConfigPath=str(tmp_path / "daily.json"), dailyTimeoutSeconds=7200,
                      userOptions={"mainTask": "team_raid", "teamRaidMode": "tailed_beasts", "teamRaidRulesVersion": 2})
    output = StringIO()
    code = ldplayer_worker.main(input_stream=StringIO(json.dumps(message) + "\n"), output_stream=output,
                                clock=lambda: clock[0], use_watchdog=False)
    events = [json.loads(line) for line in output.getvalue().splitlines()]
    assert {"type": "authorized", "executionDeadline": now + 90 + 3600} in events
    assert code == (0 if success else 1)
    assert events[-1] == ({"type": "daily_completed", "actionCount": 1} if success
                          else {"type": "error", "code": "daily_timeout"})


@pytest.mark.parametrize("action_count", [None, True, -1, 1.5, "1"])
def test_daily_completion_requires_a_nonnegative_integer_count(monkeypatch, tmp_path, action_count):
    class DailySession:
        def __init__(self, **kwargs):
            pass

        def wait_for_authorization(self, deadline):
            pass

        def finish_login(self, deadline):
            pass

        def run_daily(self, deadline):
            return action_count

    monkeypatch.setattr(ldplayer_worker, "_load_daily_session", lambda: DailySession)
    code, events = invoke(monkeypatch, request(
        dailyConfigPath=str(tmp_path / "daily.json"), dailyTimeoutSeconds=60,
    ), daily_dependencies([]))
    assert code == 1
    assert events[-1] == {"type": "error", "code": "daily_failed"}
