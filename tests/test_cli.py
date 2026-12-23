import json
from pathlib import Path
import sys
import time

import pytest

from naruto_daily.cli import main


def template_action(x=10, y=20):
    return {
        "type": "required_template_tap", "name": "开始游戏按钮", "template": "start.png",
        "left": x, "top": y, "right": x + 1, "bottom": y + 1, "threshold": .9,
        "timeout_seconds": 1, "poll_seconds": .2,
        "pre_click_wait_seconds": 0, "post_click_wait_seconds": 0,
    }


@pytest.fixture
def template_click(monkeypatch):
    from naruto_daily import runner
    monkeypatch.setattr(runner, 'required_template_tap',
                        lambda client, action, **kwargs: client.tap(action['left'], action['top']))


class FakeClient:
    def __init__(self, devices, size=(1280, 720)):
        self._devices = devices
        self._size = size
        self.inputs = []

    def devices(self): return self._devices
    def screen_size(self): return self._size
    def tap(self, x, y): self.inputs.append(("tap", x, y))
    def swipe(self, *args): self.inputs.append(("swipe", *args))
    def back(self): self.inputs.append(("back",))


def test_practice_only_applies_to_standalone_command(monkeypatch):
    from naruto_daily import runner
    from naruto_daily.common.execution import current_execution
    client = FakeClient(['emulator-5554'], size=(1920, 1080))
    actions = []

    def raid(device, action, **kwargs):
        assert started + 3600 <= current_execution().deadline <= time.monotonic() + 3600
        actions.append((device, action))

    monkeypatch.setattr(runner, 'handle_ten_tails', raid)
    config = str(Path(__file__).parents[1] / 'config.example.json')
    for extra, practice in [(['--practice'], True), ([], False)]:
        started = time.monotonic()
        assert main(['run', 'ten_tails', '--config', config, *extra],
                    client_factory=lambda *a, **kw: client) == 0
        device, action = actions[-1]
        assert device is client
        assert action.get('practice', False) is practice
    assert len(actions) == 2
    assert main(['run', 'all', '--practice', '--config', config]) == 2
    assert not client.inputs


@pytest.mark.parametrize('task', ['all', 'login'])
def test_daily_cannot_include_team_raid(task, caplog):
    client = FakeClient(['emulator-5554'], size=(1920, 1080))
    config = str(Path(__file__).parents[1] / 'config.example.json')
    with caplog.at_level('INFO', logger='naruto_daily'):
        assert main(['run', task, '--config', config, '--dry-run'],
                    client_factory=lambda *a, **kw: client, sleep=lambda _: None) == 0
    assert '十尾人柱力团队副本' not in caplog.text
    with pytest.raises(SystemExit) as error:
        main(['run', task, '--config', config, '--ten-tails'])
    assert error.value.code == 2
    assert not client.inputs


def config_path(tmp_path, serial=None, actions=None):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "adb_path": "adb.exe",
        "serial": serial,
        "screen": {"width": 1280, "height": 720},
        "tasks": {
            "login": [],
            "organization_pray": [],
            "sign_in": actions or [],
            "stamina": [],
            "recruit": [],
            "abundance": [],
        },
    }), encoding="utf-8")
    return path


def factory_for(client):
    return lambda adb_path, serial=None: client


@pytest.mark.parametrize("command", [["check"], ["run", "sign_in", "--dry-run"], ["run", "sign_in"]])
def test_only_real_tasks_limit_opencv_threads(tmp_path, monkeypatch, template_click, command):
    calls = []
    monkeypatch.setattr("cv2.setNumThreads", calls.append)
    client = FakeClient(["a"])
    path = config_path(tmp_path, actions=[template_action()])
    assert main([*command, "--config", str(path)], client_factory=factory_for(client)) == 0
    expected = [1] if sys.platform == "win32" and command == ["run", "sign_in"] else []
    assert calls == expected


def test_check_rejects_zero_devices(tmp_path, capsys):
    result = main(["check", "--config", str(config_path(tmp_path))], client_factory=factory_for(FakeClient([])))

    assert result == 2
    assert "没有发现在线的 adb 设备" in capsys.readouterr().err.lower()


def test_check_rejects_multiple_devices_without_serial(tmp_path, capsys):
    result = main(["check", "--config", str(config_path(tmp_path))], client_factory=factory_for(FakeClient(["a", "b"])))

    assert result == 2
    assert "多个在线 adb 设备" in capsys.readouterr().err.lower()


def test_check_rejects_resolution_mismatch(tmp_path, capsys):
    client = FakeClient(["a"], size=(1920, 1080))

    result = main(["check", "--config", str(config_path(tmp_path))], client_factory=factory_for(client))

    assert result == 2
    assert "分辨率不一致" in capsys.readouterr().err.lower()


def test_check_accepts_one_matching_device(tmp_path, capsys):
    result = main(["check", "--config", str(config_path(tmp_path))], client_factory=factory_for(FakeClient(["a"])))

    assert result == 0
    assert "1280x720" in capsys.readouterr().out


@pytest.fixture
def fixed_pool(tmp_path, monkeypatch):
    from naruto_daily.login_service.ldplayer import LDPlayerManager

    console = tmp_path / 'ldconsole.exe'
    console.touch()
    monkeypatch.setenv('EMULATOR_DRIVER', 'ldplayer')
    monkeypatch.setenv('LDPLAYER_CONSOLE_PATH', str(console))
    monkeypatch.setenv('LDPLAYER_POOL_INDICES', '0,2')
    monkeypatch.setenv('LDPLAYER_STATE_DIR', str(tmp_path/'pool'))
    return LDPlayerManager(console, '', tmp_path/'pool', pool_indices=(0, 2))


@pytest.mark.parametrize('kind', ['check', 'preview', 'run', 'outside', 'unknown', 'phone'])
def test_manual_device_uses_only_a_confirmed_ldplayer_in_the_pool(
        tmp_path, fixed_pool, monkeypatch, kind, template_click):
    from naruto_daily.login_service.ldplayer import LDPlayerError

    serial = 'phone' if kind == 'phone' else 'emulator-5554'
    client = FakeClient([serial])
    seen = []

    def verify(console, chosen, *, for_capture):
        assert not for_capture
        seen.append((console, chosen))
        if kind == 'unknown':
            return None
        return (1 if kind == 'outside' else 0), 123

    def tap(x, y):
        with fixed_pool.manual_use(2):
            if kind == 'run':
                with pytest.raises(LDPlayerError, match='命令行任务'):
                    with fixed_pool.manual_use(0):
                        pytest.fail('任务执行期间未独占实例')
            else:
                with fixed_pool.manual_use(0):
                    pass
        client.inputs.append((x, y))

    monkeypatch.setattr('naruto_daily.common.ldplayer_capture._device', verify)
    client.tap = tap
    path = config_path(tmp_path, actions=[template_action()])
    args = ['check'] if kind == 'check' else ['run', 'sign_in']
    if kind == 'preview':
        args.append('--dry-run')
    assert main([*args, '--config', str(path)], client_factory=factory_for(client)) == 0
    assert seen == ([(fixed_pool.console_path, serial)] if kind in ('run', 'unknown', 'outside') else [])
    assert client.inputs == ([] if kind in ('preview', 'check') else [(10, 20)])
    with fixed_pool.manual_use(0):
        pass


def test_non_full_hd_ldplayer_still_reserves_its_pool_slot(tmp_path, monkeypatch, fixed_pool, template_click, capsys):
    # ADB 可使用 1280×720 的配置。原生截图只接受 1920×1080，不影响实例归属。
    serial = 'emulator-5554'
    client = FakeClient([serial])
    listing = b'0,small screen,100,200,1,12345,6789,1280,720,240\r\n'
    calls = []

    def command(args, **kwargs):
        calls.append(args[1:])
        return listing if args[1] == 'list2' else serial.encode() + b'\n'

    monkeypatch.setattr('naruto_daily.common.ldplayer_capture.subprocess.check_output', command)
    path = config_path(tmp_path, actions=[template_action()])
    with fixed_pool.manual_use(0):
        assert main(['run', 'sign_in', '--config', str(path)], client_factory=factory_for(client)) == 2
    assert not client.inputs
    assert '已有命令行任务' in capsys.readouterr().err
    assert calls == [['list2'], ['adb', '--index', '0', '--command', 'get-serialno']]


def test_busy_manual_device_stops_before_any_tap(tmp_path, monkeypatch, fixed_pool, template_click, capsys):
    client = FakeClient(['emulator-5554'])
    monkeypatch.setattr('naruto_daily.common.ldplayer_capture._device', lambda *_, **kw: (0, 123))
    path = config_path(tmp_path, actions=[template_action()])
    with fixed_pool.manual_use(0):
        assert main(['run', 'sign_in', '--config', str(path)], client_factory=factory_for(client)) == 2
    assert not client.inputs
    assert '已有命令行任务' in capsys.readouterr().err


def test_dry_run_never_sends_input_or_sleeps(tmp_path):
    client = FakeClient(["a"])
    sleeps = []
    path = config_path(tmp_path, actions=[template_action(), {"type": "wait", "seconds": 2}])

    result = main(["run", "sign_in", "--config", str(path), "--dry-run"], client_factory=factory_for(client), sleep=sleeps.append)

    assert result == 0
    assert client.inputs == []
    assert sleeps == []


@pytest.mark.parametrize('command', [['check'], ['run', 'all', '--dry-run']])
def test_static_preview_does_not_require_cloud_credentials(tmp_path, monkeypatch, command):
    def unexpected():
        pytest.fail('静态配置预览不应访问云端')

    monkeypatch.setattr('naruto_daily.config.read_environment', unexpected)
    client = FakeClient(['a'])
    path = config_path(tmp_path, actions=[template_action()])
    assert main([*command, '--config', str(path)], client_factory=factory_for(client)) == 0
    assert client.inputs == []


def test_preview_loads_referenced_values_once_per_command(tmp_path, monkeypatch):
    reads = []

    def configured():
        reads.append(True)
        return {'SERIAL': 'a', 'ADB_PATH': '模拟器/adb.exe'}

    monkeypatch.setattr('naruto_daily.config.read_environment', configured)
    path = config_path(tmp_path, serial='${SERIAL}')
    path.write_text(path.read_text(encoding='utf-8').replace('adb.exe', '${ADB_PATH}'), encoding='utf-8')
    for command in (['check'], ['run', 'all', '--dry-run']):
        assert main([*command, '--config', str(path)], client_factory=factory_for(FakeClient(['a', 'b']))) == 0
    assert len(reads) == 2


@pytest.mark.parametrize('serial,command', [('a', ['run', 'all']), ('${SERIAL}', ['check'])])
def test_real_runs_and_previews_with_variables_preserve_environment_errors(tmp_path, monkeypatch, capsys,
                                                                         serial, command):
    from naruto_daily.common.environment import EnvironmentConfigError

    def missing():
        raise EnvironmentConfigError('云配置不可用')

    def client(*args, **kwargs):
        pytest.fail('配置错误时不应连接设备')

    monkeypatch.setattr('naruto_daily.config.read_environment', missing)
    path = config_path(tmp_path, serial=serial)
    assert main([*command, '--config', str(path)], client_factory=client) == 2
    assert '云配置不可用' in capsys.readouterr().err


def test_squad_assault_is_an_independently_runnable_command(tmp_path, template_click):
    client = FakeClient(['a'])
    path = config_path(tmp_path)
    payload = json.loads(path.read_text(encoding='utf-8'))
    payload['tasks']['squad_assault'] = [template_action()]
    path.write_text(json.dumps(payload), encoding='utf-8')
    assert main(['run', 'squad_assault', '--config', str(path)],
                client_factory=factory_for(client), sleep=lambda _: None) == 0
    assert client.inputs == [('tap', 10, 20)]


def test_run_all_counts_down_before_input(tmp_path, template_click):
    client = FakeClient(["a"])
    events = []
    client.tap = lambda x, y: events.append(("tap", x, y))
    path = config_path(tmp_path, actions=[template_action()])

    result = main(["run", "all", "--config", str(path)], client_factory=factory_for(client), sleep=lambda seconds: events.append(("sleep", seconds)))

    assert result == 0
    assert events[:5] == [("sleep", 1)] * 5
    assert events[5] == ("tap", 10, 20)


def test_ctrl_c_stops_without_an_empty_error(tmp_path, capsys):
    client = FakeClient(["a"])

    def interrupt(_seconds):
        raise KeyboardInterrupt

    result = main(
        ["run", "all", "--config", str(config_path(tmp_path))],
        client_factory=factory_for(client),
        sleep=interrupt,
    )

    output = capsys.readouterr()
    assert result == 130
    assert "已停止" in output.out
    assert output.err == ""
    assert client.inputs == []


def test_login_finishes_an_existing_scan_as_an_independently_runnable_command(tmp_path, template_click):
    client = FakeClient(["a"], size=(1920, 1080))
    payload = json.loads(config_path(tmp_path).read_text(encoding="utf-8"))
    payload["screen"] = {"width": 1920, "height": 1080}
    payload["tasks"]["login"] = [template_action(158, 924)]
    path = tmp_path / "login.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    result = main(["run", "login", "--config", str(path)], client_factory=factory_for(client), sleep=lambda _: None)

    assert result == 0
    assert client.inputs == [("tap", 158, 924)]


@pytest.mark.parametrize("args, points, delay", [
    (["login_only"], [10], 0),
    (["login"], [10, 20, 30], 5),
    (["all", "--skip-equipment", "--secret-mode", "skip"], [10], 5),
    (["all", "--skip-equipment", "--secret-mode", "once"], [10, 30], 5),
])
def test_scope_preview_matches_selected_groups(args, points, delay, tmp_path, template_click, capsys):
    client = FakeClient(["a"])
    path = config_path(tmp_path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["tasks"].update(login=[template_action()], equipment_upgrade=[template_action(20)],
                            secret_realm=[template_action(30)])
    path.write_text(json.dumps(payload), encoding="utf-8")
    waits = []
    assert main(["run", *args, "--config", str(path)], client_factory=factory_for(client),
                sleep=waits.append) == 0
    assert client.inputs == [("tap", x, 20) for x in points]
    assert waits == [1] * delay
    output = capsys.readouterr().out
    assert ("消耗体力" in output) == (20 in points)
    assert ("消耗挑战券" in output) == (30 in points)
    assert ("今日首胜" in output) == ("once" in args)


def test_unconfigured_task_does_not_claim_completion(tmp_path, capsys):
    client = FakeClient(["a"])
    assert main(["run", "stamina", "--config", str(config_path(tmp_path))],
                client_factory=factory_for(client)) == 0
    output = capsys.readouterr().out
    assert "未配置" in output and "执行完成" not in output
    assert client.inputs == []


@pytest.mark.parametrize('command', [['check'], ['run', 'secret_realm', '--dry-run']])
def test_device_and_executable_overrides_apply_only_to_this_command(tmp_path, command):
    path = config_path(tmp_path, serial='emulator-5554')
    original = path.read_bytes()
    exe = tmp_path / '模拟器 9' / 'adb.exe'
    selected = []

    def factory(adb_path, serial=None):
        assert adb_path == exe
        selected.append(serial)
        return FakeClient(['emulator-5554', 'emulator-5556'])

    argv = [*command, '--config', str(path), '--serial', 'emulator-5556', '--adb-path', str(exe)]
    assert main(argv, client_factory=factory) == 0
    assert selected == [None, 'emulator-5556']
    assert path.read_bytes() == original


def test_unavailable_adb_reports_the_override_option(tmp_path, capsys):
    missing = tmp_path / 'missing' / 'adb.exe'
    assert main(['check', '--config', str(config_path(tmp_path)), '--adb-path', str(missing)]) == 2
    assert '--adb-path' in capsys.readouterr().err


@pytest.mark.parametrize('args', [['all'], ['login'], ['secret_realm', '--secret-mode', 'skip']])
@pytest.mark.parametrize('entry', ['--from-guide', '--resume-room'])
def test_direct_entry_rejects_another_task_or_skipping_before_connecting(args, entry, capsys):
    def no_device(*a, **kw):
        pytest.fail("不应连接设备")
    assert main(["run", *args, entry, "--config", "unused.json"], client_factory=no_device) == 2
    assert entry in capsys.readouterr().err


@pytest.mark.parametrize('entry', ['--from-guide', '--resume-room'])
def test_direct_entry_requires_one_handler(tmp_path, capsys, entry):
    client = FakeClient(["a"])
    assert main(["run", "secret_realm", entry, "--dry-run", "--config", str(config_path(tmp_path))],
                client_factory=factory_for(client)) == 2
    assert "handle_secret_realm" in capsys.readouterr().err
    assert not client.inputs


@pytest.mark.parametrize("mode", ["all", "once"])
def test_resume_room_uses_only_the_existing_handler_and_keeps_the_mode(monkeypatch, capsys, mode):
    from naruto_daily import runner
    seen = []
    client = FakeClient(["a"], size=(1920, 1080))
    config = Path(__file__).parents[1] / "config.example.json"
    monkeypatch.setattr(runner, "enter_secret_realm", lambda *a, **kw: pytest.fail("不应打开每日卡片"))
    monkeypatch.setattr(runner, "handle_secret_realm", lambda device, action, **kw:
                        seen.append((device, action["type"], kw["resume_room"], kw["secret_realm_once"])))
    args = ["run", "secret_realm", "--resume-room", "--config", str(config), "--secret-mode", mode]
    assert main(args+["--dry-run"], client_factory=factory_for(client)) == 0
    preview = capsys.readouterr().out
    assert "1 个动作" in preview and "当前秘境房间" in preview and "挑战券" in preview
    assert not seen
    assert main(args, client_factory=factory_for(client)) == 0
    assert seen == [(client, "handle_secret_realm", True, mode == "once")]
    assert not client.inputs


def test_from_guide_and_resume_room_are_mutually_exclusive(capsys):
    with pytest.raises(SystemExit) as error:
        main(["run", "secret_realm", "--from-guide", "--resume-room", "--config", "unused.json"])
    assert error.value.code == 2
    message = capsys.readouterr().err
    assert "--resume-room" in message and "--from-guide" in message


@pytest.mark.parametrize("mode", ["all", "once"])
def test_from_guide_only_changes_entry_for_this_run(monkeypatch, capsys, mode):
    from naruto_daily import runner
    calls = []
    client = FakeClient(["a"], size=(1920, 1080))
    config = Path(__file__).parents[1] / "config.example.json"
    monkeypatch.setattr(runner, "enter_secret_realm", lambda device, action, **kw:
                        calls.append(action["method"]) or True)
    monkeypatch.setattr(runner, "handle_secret_realm", lambda device, action, **kw:
                        calls.append((kw["resume_room"], kw["secret_realm_once"])))
    args = ["run", "secret_realm", "--config", str(config), "--secret-mode", mode]
    assert main(args+["--from-guide", "--dry-run"], client_factory=factory_for(client)) == 0
    preview = capsys.readouterr().out
    assert "2 个动作" in preview and "忍界指引" in preview and "挑战券" in preview
    if mode == "once":
        assert "本次首次确认领奖" in preview
    assert not calls and not client.inputs
    assert main(args+["--from-guide"], client_factory=factory_for(client)) == 0
    assert calls == ["guide", (False, mode == "once")]
    calls.clear()
    assert main(args, client_factory=factory_for(client)) == 0
    assert calls == ["rewards", (False, mode == "once")]


@pytest.mark.parametrize('args', [['secret_realm_farm'], ['secret_realm', '--qr-login']])
def test_removed_farm_arguments_are_rejected_before_loading_config(args, capsys):
    def factory(*args, **kwargs):
        pytest.fail('错误线路不应连接设备')
    with pytest.raises(SystemExit) as error:
        main(['run', *args, '--config', 'unused.json'], client_factory=factory)
    assert error.value.code == 2
    assert args[-1] in capsys.readouterr().err
