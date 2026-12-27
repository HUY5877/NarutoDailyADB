from copy import deepcopy
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from naruto_daily.config import ConfigError, load_settings
from naruto_daily.common.visual import VisualError, find_template_in_png
from naruto_daily.common.execution import DailyDeadlineExceeded, current_execution
from naruto_daily.login_service.daily import DailySession, _templates
from naruto_daily.tasks import TASK_ORDER


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def daily_action(index):
    return {
        'type': 'required_template_tap', 'name': f'日常动作{index}',
        'template': f'assets/daily_{index}.png',
        'left': index, 'top': 0, 'right': index + 1, 'bottom': 1, 'threshold': .9,
        'timeout_seconds': 1, 'poll_seconds': .2,
        'pre_click_wait_seconds': 0, 'post_click_wait_seconds': 0,
    }


def config_file(tmp_path, *, change=None):
    original = json.loads((PROJECT_ROOT / "config.example.json").read_text(encoding="utf-8"))
    payload = {
        "adb_path": "old-adb.exe", "serial": "old-device", "screen": original["screen"],
        "tasks": {name: [daily_action(index)]
                  for index, name in enumerate(TASK_ORDER) if name != "login"},
    }
    payload["tasks"]["login"] = deepcopy(original["tasks"]["login"])
    # 此组测试保留旧模板配置的兼容性；模型扫码交接另有集成测试。
    payload['tasks']['login'][-1]['main_page_marker'] = dict(
        name='主界面奖励文字', template='assets/main_reward_label.png',
        alternate_templates=['assets/main_reward_label_red_dot.png'],
        left=1700, top=400, right=1920, bottom=700, threshold=.9,
    )
    if change:
        change(payload)
    path = tmp_path / "daily.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    for name in _templates(payload):
        template = tmp_path / name
        template.parent.mkdir(parents=True, exist_ok=True)
        template.write_bytes((PROJECT_ROOT / 'assets/announcement_close.png').read_bytes()
                             if Path(name).name == 'announcement_close.png' else b"template fixture")
    return path


def session_for(tmp_path, *, change=None, matcher=None, subprocess_runner=None, user_options=None):
    clock = Clock()
    calls = []

    def run(command, **kwargs):
        calls.append((list(command), kwargs))
        output = "" if kwargs.get("text") else b"screenshot fixture"
        error = "" if kwargs.get("text") else b""
        return subprocess.CompletedProcess(command, 0, output, error)

    def match(png, path, roi, threshold):
        if path.name == "start_game_button.png":
            return (900, 900), 1.0
        if path.name in {"main_reward_label.png", "main_reward_label_red_dot.png"}:
            return (1800, 500), 1.0
        if path.stem.startswith('daily_'):
            return (int(path.stem.removeprefix('daily_')), 0), 1.0
        return None, 0.0

    session = DailySession(config_file(tmp_path, change=change), Path("current-adb.exe"),
                           "emulator-5580", 20, clock=clock, sleep=clock.sleep,
                           run_subprocess=subprocess_runner or run,
                           template_matcher=matcher or match,
                           user_options=user_options)
    return session, clock, calls


@pytest.mark.parametrize('options, expected', [
    ({}, False), ({'mainTask': 'daily'}, False), ({'mainTask': 'arena_weekly'}, False),
    ({'mainTask': 'team_raid'}, True),
    ({'mainTask': 'team_raid', 'teamRaidMode': 'ten_tails',
      'secretRealmMode': 'skip', 'equipmentStamina': False}, True),
])
def test_session_selects_exactly_one_main_task(tmp_path, options, expected):
    def configure(payload):
        example = json.loads((PROJECT_ROOT / 'config.example.json').read_text(encoding='utf-8'))
        for name in ('squad_assault', 'ten_tails', 'secret_realm', 'arena_weekly'):
            payload['tasks'][name] = example['tasks'][name]

    session, _, calls = session_for(tmp_path, change=configure, user_options=options)
    actions = [a['type'] for a in session._daily_actions]
    if expected:
        assert actions == ['handle_ten_tails']
    elif options.get('mainTask') == 'arena_weekly':
        assert session._daily_actions == session.settings.tasks['arena_weekly']
    else:
        assert 'handle_ten_tails' not in actions and 'enter_arena' not in actions
        assert 'handle_squad_assault' in actions and 'enter_secret_realm' in actions
    assert not calls


def test_raid_requires_its_own_config_instead_of_running_daily(tmp_path):
    with pytest.raises(ConfigError, match='tasks.ten_tails'):
        session_for(tmp_path, user_options={'mainTask': 'team_raid'})


def _stockings(count=5):
    frame = np.zeros((1080, 1920, 3), np.uint8)
    positions = [(320, 425), (960, 430), (1585, 430), (604, 710), (1284, 710)]
    for x, y in positions[:count]:
        frame[y-120:y-85, x-45:x+45] = 235
        frame[y-52:y+48, x-35:x+30] = (25, 40, 210)
        frame[y+15:y+55, x+30:x+70] = 235
    return cv2.imencode('.png', frame)[1].tobytes()


@pytest.mark.parametrize('repeat', [True, False])
def test_raid_login_rechecks_five_stockings_without_choosing_or_waiting_for_timeout(tmp_path, repeat):
    from naruto_team_raid import RaidLoginChoiceRequired

    def configure(payload):
        payload['tasks']['ten_tails'] = [{'type': 'handle_ten_tails', 'match_wait_seconds': 360}]

    session, clock, _ = session_for(tmp_path, change=configure, user_options={'mainTask': 'team_raid'})
    session._authorized = True
    taps = []
    session.client.tap = lambda x, y: taps.append((x, y))
    panel = _stockings()
    sequence = iter([panel, panel if repeat else b'home'])
    session.client.screenshot = lambda: next(sequence, b'home') if taps else b'start'
    start = clock()
    if repeat:
        with pytest.raises(RaidLoginChoiceRequired, match='圣诞袜'):
            session.finish_login(start + 3600)
        assert not session._logged_in
    else:
        session.finish_login(start + 3600)
        assert session._logged_in
    assert taps == [(900, 900)]
    assert clock() - start < 180


def test_raid_login_does_not_block_on_partial_animation_or_plain_red_icons():
    from naruto_daily.common.visual import _decode_png
    from naruto_team_raid.vision import stocking_choice

    assert not stocking_choice(_decode_png(_stockings(4)))
    image = _decode_png(_stockings()).copy()
    image[image[:, :, 1] > 200] = 0
    assert not stocking_choice(image)
    assert not stocking_choice(image.transpose(1, 0, 2))


def test_team_raid_runs_only_ten_tails_after_login(tmp_path, monkeypatch):
    from naruto_daily import runner

    def configure(payload):
        payload['tasks']['ten_tails'] = [{'type': 'handle_ten_tails', 'match_wait_seconds': 360}]

    session, clock, commands = session_for(tmp_path, change=configure, user_options={'mainTask': 'team_raid'})
    deadline = clock() + 3000
    observed = []
    def raid(client, action, **kwargs):
        assert client is session.client and current_execution().deadline == deadline
        observed.append(action)
    monkeypatch.setattr(runner, 'handle_ten_tails', raid)
    with pytest.raises(RuntimeError, match='登录'):
        session.run_daily(deadline)
    session._logged_in = True
    assert session.run_daily(deadline, on_arena_started=lambda _: pytest.fail('意外进入周胜')) == 1
    assert observed == [{'type': 'handle_ten_tails', 'match_wait_seconds': 360}]
    assert not commands


@pytest.mark.parametrize('mode,name,selected', [
    ('shinobi_war', '忍界大战', '修罗'),
    ('tailed_beasts', '尾兽战场', '修罗'),
    ('ten_tails', '十尾人柱力', None),
    ('limbo', '轮墓边狱', None),
])
def test_selected_raid_uses_the_same_single_task_and_budget(
        tmp_path, monkeypatch, mode, name, selected):
    from naruto_team_raid.raid import TeamRaid

    def configure(payload):
        payload['tasks']['ten_tails'] = [
            {'type': 'handle_ten_tails', 'match_wait_seconds': 260, 'max_retries': 1},
        ]

    options = {'mainTask': 'team_raid', 'teamRaidMode': mode}
    if selected:
        options['teamRaidRulesVersion'] = 2
    session, clock, commands = session_for(tmp_path, change=configure, user_options=options)
    deadline = clock() + 1800
    calls = []

    def run(self, seconds, *, practice, max_retries):
        assert self.client is session.client and current_execution().deadline == deadline
        calls.append((self.name, self.difficulty, seconds, practice, max_retries))
        return 'cleared'

    monkeypatch.setattr(TeamRaid, 'run', run)
    session._logged_in = True
    assert session.run_daily(deadline, on_arena_started=lambda _: pytest.fail('意外进入周胜')) == 1
    assert calls == [(name, selected, 260, False, 1)]
    assert not commands


def test_scan_settings_need_no_saved_account_environment(tmp_path, monkeypatch):
    monkeypatch.delenv("LOGIN_ACCOUNT_NAME", raising=False)
    path = config_file(tmp_path)
    settings = load_settings(path)
    assert [action["type"] for action in settings.tasks["login"]] == [
        "required_template_tap", "popup_cleanup", "wait", "popup_cleanup", "handle_login_return", "return_to_main",
    ]
    assert settings.tasks['login'][0]['template'] == 'assets/start_game_button.png'


@pytest.mark.parametrize("login", [[], [{"type": "wait", "seconds": 1}]])
def test_scan_settings_require_explicit_authorization_handoff(tmp_path, login):
    path = config_file(tmp_path, change=lambda p: p["tasks"].update(login=login))
    with pytest.raises(ConfigError, match="扫码登录"):
        DailySession(path, Path('adb.exe'), 'emulator-5580', 20)


def test_daily_session_checks_only_retained_templates(tmp_path):
    path = config_file(tmp_path)
    assert not (tmp_path / "assets/qq_account_picker_marker.png").exists()
    DailySession(path, Path("adb.exe"), "emulator-5580", 20)
    (tmp_path / "assets/start_game_button.png").unlink()
    with pytest.raises(ConfigError, match="start_game_button"):
        DailySession(path, Path("adb.exe"), "emulator-5580", 20)


def test_daily_session_requires_main_screen_check(tmp_path):
    path = config_file(tmp_path, change=lambda p: p["tasks"]["login"].pop())
    with pytest.raises(ConfigError, match="return_to_main"):
        DailySession(path, Path("adb.exe"), "emulator-5580", 20)


def test_scan_and_daily_reuse_one_serial_and_complete_existing_all_order(tmp_path, capsys):
    session, clock, calls = session_for(tmp_path)
    assert calls == []
    session.wait_for_login(clock() + 300)
    login_calls = len(calls)
    assert session.run_daily(clock() + 300) == len(TASK_ORDER) - 1
    assert all(command[:3] == ["current-adb.exe", "-s", "emulator-5580"]
               for command, _ in calls)
    assert all("devices" not in command for command, _ in calls)
    login_taps = [command[-2:] for command, _ in calls[:login_calls] if "tap" in command]
    assert login_taps == [["900", "900"]]
    daily_taps = [command[-2:] for command, _ in calls[login_calls:] if "tap" in command]
    assert daily_taps == [[str(index), "0"] for index in range(1, len(TASK_ORDER))]
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize('mode', ['once', 'all', 'skip'])
def test_equipment_option_changes_only_equipment_route_and_keeps_other_daily_actions(tmp_path, enabled, mode):
    # Multiple actions represent equipment menu navigation, material processing
    # and returning to the main screen. Disabling must remove the whole route.
    equipment_actions = [daily_action(100 + index) for index in range(3)]
    options = {"equipmentStamina": enabled, 'secretRealmMode': mode}
    session, clock, calls = session_for(
        tmp_path, change=lambda p: p["tasks"].update(equipment_upgrade=equipment_actions),
        user_options=options,
    )
    assert session.settings.tasks["equipment_upgrade"] == equipment_actions
    assert options == {"equipmentStamina": enabled, 'secretRealmMode': mode}
    assert session._runner().user_options == options
    session.wait_for_login(clock() + 300)
    login_calls = len(calls)
    expected_actions = [
        action for name in TASK_ORDER if name != "login" and (enabled or name != "equipment_upgrade")
        and (mode != 'skip' or name != 'secret_realm')
        for action in session.settings.tasks.get(name, [])
    ]
    assert session.run_daily(clock() + 300) == len(expected_actions)
    daily_taps = [command[-2:] for command, _ in calls[login_calls:] if "tap" in command]
    assert daily_taps == [[str(action["left"]), str(action["top"])] for action in expected_actions]
    assert session.settings.tasks["equipment_upgrade"] == equipment_actions


def test_disabled_equipment_route_does_not_require_its_templates(tmp_path):
    def change(payload):
        payload["tasks"]["equipment_upgrade"] = [{
            "type": "required_template_tap", "name": "装备入口", "template": "assets/equipment_only.png",
            "left": 0, "top": 0, "right": 100, "bottom": 100, "threshold": .9,
            "timeout_seconds": 1, "poll_seconds": .2,
        }]

    path = config_file(tmp_path, change=change)
    (tmp_path / "assets/equipment_only.png").unlink()
    DailySession(path, Path("adb.exe"), "emulator-5580", 20,
                 user_options={"equipmentStamina": False})
    with pytest.raises(ConfigError, match="equipment_only"):
        DailySession(path, Path("adb.exe"), "emulator-5580", 20)


@pytest.mark.parametrize('mode', ['once', 'all'])
def test_service_session_runs_daily_reward_secret_route_after_scan(tmp_path, monkeypatch, mode):
    original = json.loads((PROJECT_ROOT / "config.example.json").read_text(encoding="utf-8"))

    def change(payload):
        payload['tasks']['secret_realm'] = original['tasks']['secret_realm']

    monkeypatch.delenv("LOGIN_ACCOUNT_NAME", raising=False)
    session, clock, calls = session_for(tmp_path, change=change, user_options={'secretRealmMode': mode})
    session.wait_for_login(clock() + 300)
    actions_run = []
    def run(actions):
        actions_run.extend(actions)
        return SimpleNamespace(action_count=len(actions))
    monkeypatch.setattr(session, "_runner", lambda: SimpleNamespace(run=run))
    expected = [action for name in TASK_ORDER if name != 'login' for action in session.settings.tasks[name]]
    assert session.run_daily(clock() + 300) == len(expected)
    assert actions_run == expected
    secret = session.settings.tasks['secret_realm']
    assert [a['type'] for a in secret] == ['enter_secret_realm', 'handle_secret_realm', 'return_to_main']
    assert secret[0].get('method', 'rewards') == 'rewards'
    assert all(command[:3] == ['current-adb.exe', '-s', 'emulator-5580'] for command, _ in calls)


def test_daily_does_not_run_before_confirmed_login(tmp_path):
    session, clock, calls = session_for(tmp_path)
    with pytest.raises(RuntimeError, match="先完成扫码登录"):
        session.run_daily(clock() + 300)
    assert calls == []


def test_authorized_login_cleanup_can_outlive_qr_deadline(tmp_path):
    session, clock, calls = session_for(tmp_path)
    qr_deadline = clock() + 10
    session.wait_for_authorization(qr_deadline)
    assert clock() < qr_deadline
    with pytest.raises(RuntimeError, match="先完成扫码登录"):
        session.run_daily(clock() + 300)

    script_deadline = clock() + 300
    session.finish_login(script_deadline)
    assert clock() > qr_deadline
    assert session.run_daily(script_deadline) == len(TASK_ORDER) - 1
    assert all(command[:3] == ["current-adb.exe", "-s", "emulator-5580"]
               for command, _ in calls)


def test_authorized_screen_skips_refresh_callback_and_refresh_can_handoff_authorization(tmp_path):
    session, clock, _ = session_for(tmp_path)
    session.wait_for_authorization(clock() + 30, on_wait=lambda _: pytest.fail('already authorized'))
    authorized = [False]
    def matcher(png, path, roi, threshold):
        return ((900, 900), 1) if authorized[0] and path.name == 'start_game_button.png' else (None, 0)
    session, clock, _ = session_for(tmp_path, matcher=matcher)
    def refresh(check):
        authorized[0] = True
        assert check()
    session.wait_for_authorization(clock() + 30, on_wait=refresh)
    assert session._authorized


def test_empty_adb_frame_waits_for_real_start_game_marker_without_replaying_login(tmp_path):
    calls = []

    def run(command, **kwargs):
        # Returning from the helper is not authorization; even the first valid
        # frame below has no start-game marker and must keep the wait active.
        assert not session._authorized
        calls.append((list(command), kwargs))
        assert list(command) == [
            'current-adb.exe', '-s', 'emulator-5580', 'exec-out', 'screencap', '-p',
        ]
        return subprocess.CompletedProcess(command, 0, next(frames), b'')

    session, clock, _ = session_for(
        tmp_path, matcher=find_template_in_png, subprocess_runner=run,
    )
    target = session._login_actions[0]
    template_path = PROJECT_ROOT / target['template']
    (tmp_path / target['template']).write_bytes(template_path.read_bytes())
    loading = np.zeros((1080, 1920, 3), np.uint8)
    ready = loading.copy()
    template = cv2.imdecode(np.frombuffer(template_path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    height, width = template.shape[:2]
    left, top = target['left'] + 12, target['top'] + 12
    ready[top:top + height, left:left + width] = template
    frames = iter([
        b'', cv2.imencode('.png', loading)[1].tobytes(), cv2.imencode('.png', ready)[1].tobytes(),
    ])
    started = clock()
    deadline = started + 5

    session.wait_for_authorization(deadline)

    assert session._authorized
    assert not session._logged_in
    assert len(calls) == 3
    assert started < clock() < deadline
    assert all(0 < kwargs['timeout'] <= 5 and not kwargs.get('text') for _, kwargs in calls)
    assert current_execution() is None


@pytest.mark.parametrize('with_refresh', [False, True])
def test_portrait_qr_waits_for_landscape_authorization_and_keeps_refresh_responsive(tmp_path, monkeypatch, with_refresh):
    matches = []

    def match(*args):
        matches.append(args[1].name)
        return find_template_in_png(*args)

    session, clock, calls = session_for(tmp_path, matcher=match)
    target = session._login_actions[0]
    template_path = PROJECT_ROOT / target['template']
    (tmp_path / target['template']).write_bytes(template_path.read_bytes())
    portrait = np.full((1920, 1080, 3), 255, np.uint8)
    instruction = cv2.imdecode(np.frombuffer(
        (PROJECT_ROOT / 'assets/login_wechat_qr_instruction.png').read_bytes(), np.uint8,
    ), cv2.IMREAD_COLOR)
    height, width = instruction.shape[:2]
    portrait[1210:1210 + height, 324:324 + width] = instruction
    landscape = np.zeros((1080, 1920, 3), np.uint8)
    template = cv2.imdecode(np.frombuffer(template_path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    height, width = template.shape[:2]
    left, top = target['left'] + 12, target['top'] + 12
    landscape[top:top + height, left:left + width] = template
    frames = iter([portrait, np.full_like(portrait, 255), landscape])
    monkeypatch.setattr(session.client, 'screenshot', lambda: cv2.imencode('.png', next(frames))[1].tobytes())
    refreshes = []

    def refresh(check):
        refreshes.append(clock())
        assert not session._authorized
        assert matches == []
        # 刷新回调再次观察竖屏时也必须继续等待，不能进入横屏模板或模型识别。
        assert not check()
        assert matches == []

    session.wait_for_authorization(clock() + 30, on_wait=refresh if with_refresh else None)
    assert session._authorized
    assert matches == ['start_game_button.png']
    assert len(refreshes) == (1 if with_refresh else 0)
    assert calls == []


@pytest.mark.parametrize('with_refresh', [False, True])
def test_portrait_loading_or_expired_qr_preserves_original_login_deadline(tmp_path, monkeypatch, with_refresh):
    session, clock, calls = session_for(tmp_path, matcher=lambda *args: pytest.fail('portrait must not match landscape targets'))
    png = cv2.imencode('.png', np.full((1920, 1080, 3), 255, np.uint8))[1].tobytes()
    monkeypatch.setattr(session.client, 'screenshot', lambda: png)
    refreshes = []

    def refresh(check):
        refreshes.append(clock())
        assert not check()

    deadline = clock() + 1
    with pytest.raises(DailyDeadlineExceeded):
        session.wait_for_authorization(deadline, on_wait=refresh if with_refresh else None)
    assert clock() == deadline
    assert not session._authorized
    assert bool(refreshes) == with_refresh
    assert calls == []


def test_login_cleanup_cannot_start_before_authorization(tmp_path):
    session, clock, calls = session_for(tmp_path)
    with pytest.raises(RuntimeError, match="先完成扫码授权"):
        session.finish_login(clock() + 300)
    assert calls == []


@pytest.mark.parametrize('failed', [False, True])
def test_login_cleanup_logs_extra_main_check_and_preserves_its_failure(tmp_path, monkeypatch, caplog, failed):
    session, clock, calls = session_for(tmp_path)
    session._authorized = True
    failure = RuntimeError('main check failed')
    observations = []
    deadline = clock() + 30

    def run(actions):
        assert current_execution().deadline == deadline
        assert '开始扫码登录收尾' in caplog.text
        assert '登录收尾动作已完成，额外复核主界面' not in caplog.text
        assert actions[0]['type'] == 'required_template_tap'
        assert actions[0]['timeout_seconds'] == 30
        clock.sleep(4)

    def match(png, path, roi, threshold):
        assert current_execution().deadline == deadline
        assert current_execution().remaining() == 26
        assert '登录收尾动作已完成，额外复核主界面' in caplog.text
        observations.append(path.name)
        if failed:
            raise failure
        return (1800, 500), 1.0

    monkeypatch.setattr(session, '_runner', lambda: SimpleNamespace(run=run))
    session._template_matcher = match
    with caplog.at_level('INFO', logger='naruto_daily'):
        if failed:
            with pytest.raises(RuntimeError) as caught:
                session.finish_login(clock() + 30)
            assert caught.value is failure
        else:
            session.finish_login(clock() + 30)
    assert observations == ['main_reward_label.png']
    assert session._logged_in is not failed
    assert '外围剩余时间 30.00 秒' in caplog.text
    assert '外围剩余时间 26.00 秒' in caplog.text
    assert len(calls) == 1 and 'screencap' in calls[0][0]
    assert current_execution() is None


def test_login_finish_and_daily_bind_the_same_deadline_without_renewal(tmp_path, monkeypatch):
    session, clock, _ = session_for(tmp_path)
    session.wait_for_authorization(clock() + 10)
    deadline = clock() + 1500
    seen = []

    def run(actions):
        budget = current_execution()
        seen.append((budget.deadline, budget.remaining()))
        clock.sleep(20)
        return SimpleNamespace(action_count=len(actions))

    monkeypatch.setattr(session, "_runner", lambda: SimpleNamespace(run=run))
    session.finish_login(deadline)
    session.run_daily(deadline)
    assert seen == [(deadline, 1500), (deadline, 1480)]
    assert current_execution() is None


def test_expired_daily_scope_never_runs_more_actions(tmp_path, monkeypatch):
    session, clock, _ = session_for(tmp_path)
    session._logged_in = True
    reached = []
    monkeypatch.setattr(session, "_runner", lambda: reached.append(True))
    with pytest.raises(DailyDeadlineExceeded):
        session.run_daily(clock())
    assert reached == []
    assert current_execution() is None


def test_authorization_returns_on_start_game_without_clicks_or_fixed_waits(tmp_path):
    def match(png, path, roi, threshold):
        return ((900, 900), 1.0) if path.name == "start_game_button.png" else (None, 0.0)

    session, clock, calls = session_for(tmp_path, matcher=match)
    before = clock()
    session.wait_for_authorization(before + 1)
    assert clock() == before
    assert len(calls) == 1  # A single observation, before any button or 3-second wait.
    assert "screencap" in calls[0][0]
    assert not any("tap" in command for command, _ in calls)
    with pytest.raises(RuntimeError, match="先完成扫码登录"):
        session.run_daily(clock() + 300)


def login_frame(value=0):
    return cv2.imencode('.png', np.full((1080, 1920, 3), value, np.uint8))[1].tobytes()


def announcement_cleanup(payload):
    return next(action for action in payload['tasks']['login'] if action['type'] == 'popup_cleanup'
                and any(Path(target['template']).name == 'announcement_close.png'
                        for target in action['targets']))


@pytest.mark.parametrize('marker_frames', [(1, 2), (), (1,)], ids=[
    'same-frame-confirmation', 'button-without-marker', 'marker-disappears-on-recheck',
])
def test_other_device_confirmation_requires_popup_text_on_fresh_frame(tmp_path, monkeypatch, marker_frames):
    start_frame, first_popup_frame, fresh_popup_frame, loaded_frame = (login_frame(i) for i in range(4))
    popup_frames = iter([first_popup_frame, fresh_popup_frame])
    marker_probes = []
    button_probes = []
    events = []

    def match(png, path, roi, threshold):
        if path.name == 'start_game_button.png' and png == start_frame:
            return (900, 900), 1.0
        if path.name in {'login_other_device_marker.png', 'login_other_device_confirm.png'}:
            assert events and events[0] == ('tap', 900, 900)
            assert ('wait', 15) not in events
            frame_number = 1 if png == first_popup_frame else 2
            assert png in (first_popup_frame, fresh_popup_frame)
            if path.name == 'login_other_device_marker.png':
                marker_probes.append(frame_number)
                return ((820, 520), 1.0) if frame_number in marker_frames else (None, 0.0)
            button_probes.append(frame_number)
            return ((960, 650) if frame_number == 1 else (980, 660)), 1.0
        if path.name == 'main_reward_label.png' and png == loaded_frame:
            return (1800, 500), 1.0
        return None, 0.0

    def screenshot():
        if not events:
            return start_frame
        if ('wait', 15) in events:
            return loaded_frame
        return next(popup_frames, fresh_popup_frame)

    def tap(x, y):
        events.append(('tap', x, y))

    def sleep(seconds):
        if seconds == 15:
            events.append(('wait', seconds))
        clock.sleep(seconds)

    session, clock, _ = session_for(tmp_path, matcher=match)
    monkeypatch.setattr(session.client, 'screenshot', screenshot)
    monkeypatch.setattr(session.client, 'tap', tap)
    monkeypatch.setattr(session, '_sleep_impl', sleep)
    session.wait_for_login(clock() + 60)

    assert session._logged_in
    assert list(dict.fromkeys(marker_probes)) == [1, 2]
    assert button_probes == list(marker_frames)
    expected_events = [('tap', 900, 900)]
    if marker_frames == (1, 2):
        expected_events.append(('tap', 980, 660))
    assert events == [*expected_events, ('wait', 15)]


def test_authorization_dismisses_only_configured_announcement_before_reading_new_frame(tmp_path, monkeypatch):
    def change(payload):
        target = next(target for target in announcement_cleanup(payload)['targets']
                      if Path(target['template']).name == 'announcement_close.png')
        target.update(template='custom/announcement_close.png',
                      left=1400, top=40, right=1710, bottom=250, threshold=.93)

    def match(png, path, roi, threshold):
        value = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)[0, 0, 0]
        if path.name == 'announcement_close.png':
            assert roi == (1400, 40, 1710, 250)
            assert threshold == .93
            return {1: ((1500, 100), 1), 2: ((1580, 130), 1)}.get(value, (None, 0))
        assert path.name == 'start_game_button.png', '扫码授权前不能执行领取或其余弹窗动作'
        return ((900, 900), 1) if value == 3 else (None, 0)

    session, clock, calls = session_for(tmp_path, change=change, matcher=match)
    frames = iter([login_frame(1), login_frame(1), login_frame(2), login_frame(3)])
    monkeypatch.setattr(session.client, 'screenshot', lambda: next(frames))

    session.wait_for_authorization(clock() + 20)

    assert session._authorized and not session._logged_in
    assert [command[-2:] for command, _ in calls if 'tap' in command] == [['1580', '130']]
    assert current_execution() is None


@pytest.mark.parametrize('method', ['wait_for_authorization', 'finish_login'])
def test_visible_start_marker_does_not_probe_announcement_even_if_present(tmp_path, monkeypatch, method):
    state = {'started': False}

    monkeypatch.setattr('naruto_daily.login.popups.dismiss_announcement',
                        lambda *args, **kwargs: pytest.fail('已有开始游戏标记时不能触发公告检测'),
                        raising=False)

    def match(png, path, roi, threshold):
        if path.name == 'start_game_button.png':
            return (900, 900), 1
        if path.name == 'announcement_close.png':
            assert state['started'], '已识别开始游戏时不能先检测或关闭公告'
        return ((1800, 500), 1) if path.name == 'main_reward_label.png' else (None, 0)

    session, clock, calls = session_for(tmp_path, matcher=match)
    session._authorized = method == 'finish_login'
    monkeypatch.setattr(session.client, 'screenshot', lambda: login_frame())
    original_tap = session.client.tap

    def tap(x, y):
        assert (x, y) == (900, 900)
        original_tap(x, y)
        state['started'] = True

    monkeypatch.setattr(session.client, 'tap', tap)
    before = clock()
    getattr(session, method)(before + 60)

    assert session._authorized
    assert [command[-2:] for command, _ in calls if 'tap' in command] == (
        [['900', '900']] if method == 'finish_login' else []
    )
    if method == 'wait_for_authorization':
        assert clock() == before


def test_dismissing_announcement_without_start_marker_never_confirms_authorization(tmp_path, monkeypatch):
    state = {'closed': False}

    def match(png, path, roi, threshold):
        if path.name == 'announcement_close.png':
            return (None, 0) if state['closed'] else ((1580, 130), 1)
        assert path.name == 'start_game_button.png', '授权观察不能提前领取登录奖励'
        return None, 0

    session, clock, calls = session_for(tmp_path, matcher=match)
    monkeypatch.setattr(session.client, 'screenshot', lambda: login_frame())
    original_tap = session.client.tap

    def tap(x, y):
        original_tap(x, y)
        state['closed'] = True

    monkeypatch.setattr(session.client, 'tap', tap)
    deadline = clock() + 4
    with pytest.raises(DailyDeadlineExceeded):
        session.wait_for_authorization(deadline)

    assert state['closed']
    assert not session._authorized
    assert clock() == deadline
    assert [command[-2:] for command, _ in calls if 'tap' in command] == [['1580', '130']]
    assert current_execution() is None


def test_unconfigured_announcement_keeps_original_authorization_wait_deadline(tmp_path, monkeypatch):
    matches = []

    def change(payload):
        cleanup = announcement_cleanup(payload)
        cleanup['targets'] = [
            target for target in cleanup['targets'] if Path(target['template']).name != 'announcement_close.png'
        ]

    def match(png, path, roi, threshold):
        assert path.name == 'start_game_button.png', '未配置公告目标时不能新增公告模板依赖'
        matches.append(path.name)
        return None, 0

    session, clock, calls = session_for(
        tmp_path,
        change=change,
        matcher=match,
    )
    monkeypatch.setattr(session.client, 'screenshot', lambda: login_frame())
    deadline = clock() + 1

    with pytest.raises(DailyDeadlineExceeded):
        session.wait_for_authorization(deadline)

    assert matches == ['start_game_button.png', 'start_game_button.png']
    assert clock() == deadline
    assert not session._authorized
    assert calls == []
    assert current_execution() is None


def test_landscape_without_announcement_keeps_single_authorization_observation(tmp_path, monkeypatch):
    session, clock, calls = session_for(tmp_path)
    screenshots = []

    def screenshot():
        screenshots.append(clock())
        return login_frame()

    monkeypatch.setattr(session.client, 'screenshot', screenshot)
    before = clock()
    session.wait_for_authorization(before + 5)

    assert session._authorized
    assert screenshots == [before]
    assert clock() == before
    assert calls == []


@pytest.mark.parametrize('appears_during_pre_click_wait', [False, True])
def test_finish_login_dismisses_announcement_before_start_click_using_fresh_center(
    tmp_path, monkeypatch, appears_during_pre_click_wait,
):
    state = {'announcement': not appears_during_pre_click_wait, 'closed': False, 'started': False}

    def change(payload):
        payload['tasks']['login'][0].update(pre_click_wait_seconds=2, post_click_wait_seconds=0)
        next(action for action in payload['tasks']['login'] if action['type'] == 'wait')['seconds'] = 0
        announcement_cleanup(payload).update(rounds=1, wait_seconds=0,
                                             pre_click_wait_seconds=0, post_click_wait_seconds=0)

    def match(png, path, roi, threshold):
        if path.name == 'announcement_close.png':
            return ((1580, 130), 1) if state['announcement'] else (None, 0)
        if path.name == 'start_game_button.png':
            if state['announcement']:
                return None, 0
            return ((1050, 930), 1) if state['closed'] else ((900, 900), 1)
        assert state['started'], '领取和主界面动作必须等开始游戏点击后执行'
        return ((1800, 500), 1) if path.name == 'main_reward_label.png' else (None, 0)

    session, clock, calls = session_for(tmp_path, change=change, matcher=match)
    session._authorized = True
    monkeypatch.setattr(session.client, 'screenshot', lambda: login_frame())
    original_tap = session.client.tap

    def tap(x, y):
        original_tap(x, y)
        if (x, y) == (1580, 130):
            state.update(announcement=False, closed=True)
        else:
            assert (x, y) == (1050, 930), '关闭公告后不能点击开始游戏的旧帧坐标'
            assert not state['announcement']
            state['started'] = True

    def sleep(seconds):
        clock.sleep(seconds)
        if appears_during_pre_click_wait and seconds == 2 and not state['closed']:
            state['announcement'] = True

    monkeypatch.setattr(session.client, 'tap', tap)
    session._sleep_impl = sleep
    deadline = clock() + 30
    session.finish_login(deadline)

    assert session._logged_in
    assert [command[-2:] for command, _ in calls if 'tap' in command] == [
        ['1580', '130'], ['1050', '930'],
    ]
    assert session._deadline == deadline
    assert current_execution() is None


def test_login_closes_friend_ranking_before_the_other_popups(tmp_path, monkeypatch):
    steps = [
        ('start_game_button.png', (960, 900)),
        ('login_friend_rank_confirm.png', (1178, 981)),
        ('announcement_close.png', (1580, 130)),
        ('claim_button.png', (955, 900)),
        ('main_reward_label.png', (1800, 500)),
    ]
    taps = []

    def match(png, path, roi, threshold):
        template, point = steps[len(taps)]
        if path.name == template:
            return point, 1.0
        if len(taps) == 1 and path.name == 'login_friend_rank_marker.png':
            return (820, 695), 1.0
        if len(taps) == 1 and path.name == 'announcement_close.png':
            return (1580, 130), 1.0
        return None, 0.0

    def tap(x, y):
        assert (x, y) == steps[len(taps)][1]
        taps.append((x, y))

    session, clock, _ = session_for(tmp_path, matcher=match)
    monkeypatch.setattr(session.client, 'screenshot', login_frame)
    monkeypatch.setattr(session.client, 'tap', tap)
    session.wait_for_login(clock() + 60)

    assert session._logged_in
    assert taps == [point for _, point in steps[:-1]]


@pytest.mark.parametrize('method', ['wait_for_authorization', 'finish_login'])
def test_announcement_cleanup_cannot_click_after_original_deadline(tmp_path, monkeypatch, method):
    def match(png, path, roi, threshold):
        return ((1580, 130), 1) if path.name == 'announcement_close.png' else (None, 0)

    session, clock, calls = session_for(tmp_path, matcher=match)
    session._authorized = method == 'finish_login'
    monkeypatch.setattr(session.client, 'screenshot', lambda: login_frame())
    deadline = clock() + .5

    with pytest.raises(DailyDeadlineExceeded):
        getattr(session, method)(deadline)

    assert clock() == deadline
    assert not any('tap' in command for command, _ in calls)
    assert not session._logged_in
    assert current_execution() is None


@pytest.mark.parametrize('method', ['wait_for_authorization', 'finish_login'])
def test_announcement_cleanup_propagates_stop_before_click(tmp_path, monkeypatch, method):
    stopped = InterruptedError('任务已停止')

    def match(png, path, roi, threshold):
        if path.name == 'announcement_close.png':
            raise stopped
        return None, 0

    session, clock, calls = session_for(tmp_path, matcher=match)
    session._authorized = method == 'finish_login'
    monkeypatch.setattr(session.client, 'screenshot', lambda: login_frame())

    with pytest.raises(InterruptedError) as caught:
        getattr(session, method)(clock() + 30)

    assert caught.value is stopped
    assert not any('tap' in command for command, _ in calls)
    assert not session._logged_in
    assert current_execution() is None


def test_disappeared_qr_or_unknown_loading_page_does_not_confirm_authorization(tmp_path):
    session, clock, calls = session_for(tmp_path, matcher=lambda *args: (None, 0.0))
    deadline = clock() + 1
    with pytest.raises(TimeoutError):
        session.wait_for_authorization(deadline)
    assert clock() == deadline
    assert len(calls) == 2  # Half-second polling while awaiting a positive marker.
    with pytest.raises(RuntimeError, match="先完成扫码授权"):
        session.finish_login(clock() + 300)
    assert not any("tap" in command for command, _ in calls)


@pytest.mark.parametrize('marker', ['qq_agree_game_info.png', 'main_reward_label.png'])
def test_other_markers_never_confirm_scan_or_stop_refresh_polling(tmp_path, marker):
    def match(png, path, roi, threshold):
        return ((900, 900), 1.0) if path.name == marker else (None, 0.0)

    session, clock, calls = session_for(tmp_path, matcher=match)
    refreshes = []
    deadline = clock() + 1
    with pytest.raises(DailyDeadlineExceeded):
        session.wait_for_authorization(deadline, on_wait=lambda _: refreshes.append(clock()))
    assert clock() == deadline
    assert len(refreshes) == 2
    assert not session._authorized
    assert not any("tap" in command for command, _ in calls)
    with pytest.raises(RuntimeError, match='先完成扫码授权'):
        session.finish_login(clock() + 300)


def test_scan_cleanup_waits_for_start_game_without_clicking_second_agree(tmp_path):
    state = {}

    def match(png, path, roi, threshold):
        if path.name == 'qq_agree_game_info.png':
            return (880, 800), .99
        if path.name == 'start_game_button.png':
            return ((900, 900), 1) if state['clock']() >= 108 else (None, 0)
        if path.name == 'main_reward_label.png':
            return (1800, 500), 1
        return None, 0

    session, clock, calls = session_for(tmp_path, matcher=match)
    state['clock'] = clock
    session._authorized = True
    session.finish_login(clock() + 60)
    assert session._logged_in
    assert [command[-2:] for command, _ in calls if 'tap' in command] == [['900', '900']]


def test_login_wait_extends_past_old_40_second_authorization_timeout(tmp_path):
    state = {}

    def match(png, path, roi, threshold):
        now = state["clock"]()
        if path.name == "start_game_button.png" and now >= 160:
            return (900, 900), 1.0
        if path.name == "main_reward_label.png" and now >= 160:
            return (1800, 500), 1.0
        if path.stem.startswith('daily_'):
            return (int(path.stem.removeprefix('daily_')), 0), 1.0
        return None, 0.0

    session, clock, calls = session_for(tmp_path, matcher=match)
    state["clock"] = clock
    session.wait_for_login(400)
    assert clock() > 160
    assert session.run_daily(500) == len(TASK_ORDER) - 1


def test_login_rejects_missing_main_screen_and_cannot_run_daily(tmp_path):
    def match(png, path, roi, threshold):
        return ((900, 900), 1.0) if path.name == "start_game_button.png" else (None, 0.0)

    session, clock, calls = session_for(tmp_path, matcher=match)
    with pytest.raises(DailyDeadlineExceeded):
        session.wait_for_login(400)
    assert clock() == 400
    with pytest.raises(RuntimeError, match="先完成扫码登录"):
        session.run_daily(500)


def test_daily_sleep_obeys_whole_task_deadline(tmp_path):
    def change(payload):
        payload["tasks"]["ichiraku_takeout"] = [{"type": "wait", "seconds": 20}]

    session, clock, calls = session_for(tmp_path, change=change)
    session.wait_for_login(400)
    previous_calls = len(calls)
    deadline = clock() + 5
    with pytest.raises(TimeoutError, match="截止时间"):
        session.run_daily(deadline)
    assert clock() == deadline
    assert len(calls) == previous_calls


def test_adb_timeout_is_capped_by_command_limit_and_remaining_deadline(tmp_path):
    session, clock, calls = session_for(tmp_path)
    session.wait_for_login(400)
    assert calls[0][1]["timeout"] == 20
    session.run_daily(clock() + 3)
    assert calls[-1][1]["timeout"] == 3
    assert all(call[1]["capture_output"] for call in calls)


def test_adb_cannot_continue_past_whole_task_deadline(tmp_path):
    session, clock, calls = session_for(tmp_path)
    session.wait_for_login(400)
    reached = []

    def slow_command(command, **kwargs):
        reached.append(command)
        clock.sleep(kwargs["timeout"])
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    session._run_subprocess = slow_command
    with pytest.raises(subprocess.TimeoutExpired):
        session.run_daily(clock() + 2)
    assert len(reached) == 1


def test_expired_deadline_sends_no_commands(tmp_path):
    session, clock, calls = session_for(tmp_path)
    with pytest.raises(TimeoutError):
        session.wait_for_login(clock())
    assert calls == []


@pytest.mark.parametrize("serial,timeout", [(None, 20), ("", 20), ("device", 0), ("device", float("inf"))])
def test_session_rejects_unbound_device_and_invalid_timeout(tmp_path, serial, timeout):
    with pytest.raises(ValueError):
        DailySession(tmp_path / "unused.json", Path("adb.exe"), serial, timeout)
