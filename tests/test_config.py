import json
from pathlib import Path

import pytest

from naruto_daily.config import ConfigError, load_settings


def write_config(tmp_path: Path, payload: dict) -> Path:
    path = tmp_path / "config.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def valid_payload() -> dict:
    return {
        "adb_path": "E:/LDPlayer9/adb.exe",
        "serial": None,
        "screen": {"width": 1280, "height": 720},
        "tasks": {
            "login": [],
            "organization_pray": [],
            "sign_in": [{"type": "wait", "seconds": 1.5}],
            "stamina": [],
            "recruit": [],
            "abundance": [],
        },
    }


def test_load_settings_returns_validated_values(tmp_path):
    settings = load_settings(write_config(tmp_path, valid_payload()))

    assert settings.adb_path == Path("E:/LDPlayer9/adb.exe")
    assert (settings.screen_width, settings.screen_height) == (1280, 720)
    assert settings.tasks["sign_in"][0] == {"type": "wait", "seconds": 1.5}


@pytest.mark.parametrize('menu', ['equipment', 'equipment_submenu', 'activities', 'rewards'])
@pytest.mark.parametrize('legacy_model', [False, True], ids=['fixed-coordinate', 'legacy-config'])
def test_main_menu_tap_accepts_new_and_legacy_configs(tmp_path, menu, legacy_model):
    action = {'type': 'main_menu_tap', 'name': '主界面入口', 'main_menu': menu,
              'timeout_seconds': 30, 'poll_seconds': 1}
    if legacy_model:
        action['multimodal'] = {'timeout_seconds': 30, 'max_calls': 3}
    payload = valid_payload()
    payload['tasks']['sign_in'] = [action]

    assert load_settings(write_config(tmp_path, payload)).tasks['sign_in'] == [action]


def test_example_main_menu_entries_omit_model_config():
    settings = load_settings(Path(__file__).parents[1] / 'config.example.json')
    entries = [action for actions in settings.tasks.values() for action in actions
               if action['type'] == 'main_menu_tap']
    secret_reward = settings.tasks['secret_realm'][0]['reward_button']

    assert secret_reward['type'] == 'main_menu_tap'
    assert {action['main_menu'] for action in entries} == {'equipment', 'equipment_submenu', 'activities', 'rewards'}
    assert all('multimodal' not in action for action in [*entries, secret_reward])


def test_home_marker_still_requires_model_config(tmp_path):
    payload = json.loads((Path(__file__).parents[1] / 'config.example.json').read_text(encoding='utf-8'))
    marker = payload['tasks']['login'][-1]['main_page_marker']
    assert marker['main_menu'] == 'home'
    del marker['multimodal']

    with pytest.raises(ConfigError, match='main_page_marker.*缺少字段.*multimodal'):
        load_settings(write_config(tmp_path, payload))


@pytest.mark.parametrize('action', [
    {'type': 'tap', 'x': 100, 'y': 200},
    {'type': 'swipe', 'x1': 1000, 'y1': 400, 'x2': 100, 'y2': 400, 'duration_ms': 500},
    {'type': 'back'},
    {'type': 'optional_template_tap', 'template': 'button.png',
     'left': 0, 'top': 0, 'right': 100, 'bottom': 100, 'threshold': .9},
    {'type': 'authorize_account'},
    {'type': 'finish_login_authorization'},
])
def test_removed_action_types_are_rejected(tmp_path, action):
    payload = valid_payload()
    payload['tasks']['login'] = [action]
    with pytest.raises(ConfigError, match='不支持的动作'):
        load_settings(write_config(tmp_path, payload))


@pytest.mark.parametrize('prefix', [[], [{'type': 'tap', 'x': 158, 'y': 924}]])
def test_old_login_reports_config_migration_before_resolving_removed_account_variable(tmp_path, monkeypatch, prefix):
    from naruto_daily import config

    monkeypatch.delenv('LOGIN_ACCOUNT_NAME', raising=False)
    environment_reads = []

    def read_environment():
        environment_reads.append(True)
        return {}

    monkeypatch.setattr(config, 'read_environment', read_environment)
    payload = valid_payload()
    payload['tasks']['login'] = [*prefix, {
        'type': 'authorize_account', 'account_name': '${LOGIN_ACCOUNT_NAME}',
        'timeout_seconds': 40, 'poll_seconds': 1,
    }]
    with pytest.raises(ConfigError, match='不支持的动作.*config.example.json') as caught:
        load_settings(write_config(tmp_path, payload))
    assert 'LOGIN_ACCOUNT_NAME' not in str(caught.value)
    assert environment_reads == []


def test_example_login_contains_only_scan_handoff_and_main_screen_cleanup(tmp_path, monkeypatch):
    monkeypatch.delenv('LOGIN_ACCOUNT_NAME', raising=False)
    payload = json.loads((Path(__file__).parents[1] / 'config.example.json').read_text(encoding='utf-8'))
    settings = load_settings(write_config(tmp_path, payload))
    login = settings.tasks['login']
    assert [action['type'] for action in login] == [
        'required_template_tap', 'popup_cleanup', 'wait', 'popup_cleanup', 'handle_login_return', 'return_to_main',
    ]
    assert login[0]['template'] == 'assets/start_game_button.png'
    other_device_cleanup, load_wait = login[1:3]
    assert other_device_cleanup['rounds'] == 1
    assert other_device_cleanup['idle_rounds'] == 1
    target, = other_device_cleanup['targets']
    assert target['template'] == 'assets/login_other_device_confirm.png'
    assert target['marker']['template'] == 'assets/login_other_device_marker.png'
    assert load_wait['seconds'] == 15


def test_legacy_farm_section_is_ignored_when_loading_daily_tasks(tmp_path):
    payload = json.loads((Path(__file__).parents[1] / 'config.example.json').read_text(encoding='utf-8'))
    payload['tasks']['secret_realm_farm'] = [
        {'type': 'enter_secret_realm', 'method': 'ninja_challenge', 'timeout_seconds': '${OLD_FARM_TIMEOUT}'},
    ]
    settings = load_settings(write_config(tmp_path, payload))
    assert 'secret_realm_farm' not in settings.tasks
    assert settings.tasks['secret_realm'][0]['method'] == 'rewards'


@pytest.mark.parametrize('limit', [0, 11, 2.5, '4', True, None])
def test_secret_rejects_an_invalid_defeat_limit(tmp_path, limit):
    payload = json.loads((Path(__file__).parents[1] / 'config.example.json').read_text(encoding='utf-8'))
    action = next(a for a in payload['tasks']['secret_realm'] if a['type'] == 'handle_secret_realm')
    action['max_consecutive_defeats'] = limit
    with pytest.raises(ConfigError, match='max_consecutive_defeats'):
        load_settings(write_config(tmp_path, payload))


@pytest.mark.parametrize('limit', [None, 1, 4, 10])
def test_secret_accepts_a_bounded_limit_or_a_legacy_action(tmp_path, limit):
    payload = json.loads((Path(__file__).parents[1] / 'config.example.json').read_text(encoding='utf-8'))
    action = next(a for a in payload['tasks']['secret_realm'] if a['type'] == 'handle_secret_realm')
    if limit is None:
        del action['max_consecutive_defeats']
    else:
        action['max_consecutive_defeats'] = limit
    settings = load_settings(write_config(tmp_path, payload))
    loaded = next(a for a in settings.tasks['secret_realm'] if a['type'] == 'handle_secret_realm')
    assert loaded.get('max_consecutive_defeats') == limit


def test_daily_secret_entry_rejects_removed_map_route(tmp_path):
    payload = json.loads((Path(__file__).parents[1] / 'config.example.json').read_text(encoding='utf-8'))
    payload['tasks']['secret_realm'][0]['method'] = 'ninja_challenge'
    with pytest.raises(ConfigError, match='rewards'):
        load_settings(write_config(tmp_path, payload))


def arena_entry_action():
    return {
        'type': 'enter_arena', 'timeout_seconds': 300, 'poll_seconds': 1,
        'pre_click_wait_seconds': 1, 'post_click_wait_seconds': 3, 'max_swipes': 15,
        'multimodal': {'timeout_seconds': 30, 'max_calls': 3},
        'battle_entry': {
            'name': '忍术对战图标', 'template': 'assets/arena_ninjutsu_battle.png',
            'left': 180, 'top': 820, 'right': 650, 'bottom': 1080, 'threshold': .85,
        },
        'ready_marker': {
            'name': '好友切磋', 'template': 'assets/arena_friendly_match.png',
            'left': 1600, 'top': 280, 'right': 1920, 'bottom': 650, 'threshold': .9,
        },
    }


@pytest.mark.parametrize('max_swipes', [0, 15])
def test_arena_entry_accepts_scan_limits_and_nested_templates(tmp_path, max_swipes):
    payload = valid_payload()
    payload['screen'] = {'width': 1920, 'height': 1080}
    action = arena_entry_action()
    action['max_swipes'] = max_swipes
    payload['tasks']['arena_weekly'] = [action]
    assert load_settings(write_config(tmp_path, payload)).tasks['arena_weekly'] == [action]


@pytest.mark.parametrize('change,error', [
    (lambda a: a.update(max_swipes=16), 'max_swipes'),
    (lambda a: a.update(max_swipes=-1), 'max_swipes'),
    (lambda a: a.update(max_swipes=True), 'max_swipes'),
    (lambda a: a.update(max_swipes=1.5), 'max_swipes'),
    (lambda a: a.update(timeout_seconds=601), 'timeout_seconds'),
    (lambda a: a.update(timeout_seconds=True), 'timeout_seconds'),
    (lambda a: a.update(poll_seconds=.1), 'poll_seconds'),
    (lambda a: a.update(poll_seconds=6), 'poll_seconds'),
    (lambda a: a.update(timeout_seconds=1, poll_seconds=2), 'poll_seconds'),
    (lambda a: a.update(pre_click_wait_seconds=-1), 'pre_click_wait_seconds'),
    (lambda a: a['multimodal'].update(timeout_seconds=31), 'multimodal'),
    (lambda a: a['battle_entry'].update(template='../private.png'), 'battle_entry.*相对路径'),
    (lambda a: a['battle_entry'].update(right=1930), 'battle_entry.*right'),
    (lambda a: a['battle_entry'].pop('name'), 'battle_entry.*缺少字段'),
    (lambda a: a['ready_marker'].update(name=''), 'ready_marker.*name'),
    (lambda a: a['ready_marker'].update(threshold=0), 'ready_marker.*threshold'),
    (lambda a: a.update(ready_marker=[]), 'ready_marker.*模板目标对象'),
])
def test_arena_entry_rejects_invalid_scan_and_nested_template_settings(tmp_path, change, error):
    payload = valid_payload()
    payload['screen'] = {'width': 1920, 'height': 1080}
    action = arena_entry_action()
    change(action)
    payload['tasks']['arena_weekly'] = [action]
    with pytest.raises(ConfigError, match=error):
        load_settings(write_config(tmp_path, payload))


def test_arena_entry_rejects_unscaled_screen(tmp_path):
    payload = valid_payload()
    payload['tasks']['arena_weekly'] = [arena_entry_action()]
    with pytest.raises(ConfigError, match='1920×1080'):
        load_settings(write_config(tmp_path, payload))


def arena_matchmaking_action():
    payload = json.loads((Path(__file__).parents[1] / 'config.example.json').read_text(encoding='utf-8'))
    return payload['tasks']['arena_weekly'][0]


@pytest.mark.parametrize('scroll_swipes', [1, 10, 20])
def test_arena_matchmaking_accepts_local_targets_and_nested_return(tmp_path, scroll_swipes):
    payload = valid_payload()
    payload['screen'] = {'width': 1920, 'height': 1080}
    action = arena_matchmaking_action()
    action['scroll_swipes'] = scroll_swipes
    payload['tasks']['arena_weekly'] = [action]
    assert load_settings(write_config(tmp_path, payload)).tasks['arena_weekly'] == [action]


@pytest.mark.parametrize('change,error', [
    (lambda a: a.update(timeout_seconds=0), 'timeout_seconds'),
    (lambda a: a.update(timeout_seconds=301), 'timeout_seconds'),
    (lambda a: a.update(timeout_seconds=True), 'timeout_seconds'),
    (lambda a: a.update(poll_seconds=.1), 'poll_seconds'),
    (lambda a: a.update(poll_seconds=6), 'poll_seconds'),
    (lambda a: a.update(timeout_seconds=1, poll_seconds=2), 'poll_seconds'),
    (lambda a: a.update(scroll_swipes=0), 'scroll_swipes'),
    (lambda a: a.update(scroll_swipes=21), 'scroll_swipes'),
    (lambda a: a.update(scroll_swipes=True), 'scroll_swipes'),
    (lambda a: a.update(scroll_swipes=1.5), 'scroll_swipes'),
    (lambda a: a.update(pre_click_wait_seconds=-1), 'pre_click_wait_seconds'),
    (lambda a: a['settings_button'].update(template='../private.png'), 'settings_button.*相对路径'),
    (lambda a: a['advanced_tab'].update(right=1921), 'advanced_tab.*right'),
    (lambda a: a['players_only_label'].pop('name'), 'players_only_label.*缺少字段'),
    (lambda a: a['players_only_label'].update(threshold=0), 'players_only_label.*threshold'),
    (lambda a: a.update(checked_template='../private.png'), 'checked_template.*相对路径'),
    (lambda a: a.update(unchecked_template='C:/private.png'), 'unchecked_template.*相对路径'),
    (lambda a: a.update(checked_template=''), 'checked_template.*相对路径'),
    (lambda a: a.update(unchecked_template=[]), 'unchecked_template.*相对路径'),
    (lambda a: a.update(checkbox_threshold=.79), 'checkbox_threshold'),
    (lambda a: a.update(checkbox_threshold=1.01), 'checkbox_threshold'),
    (lambda a: a.update(checkbox_threshold=True), 'checkbox_threshold'),
    (lambda a: a.update(checkbox_x_offset=1921), 'checkbox_x_offset'),
    (lambda a: a.update(checkbox_y_offset=-1081), 'checkbox_y_offset'),
    (lambda a: a.update(checkbox_x_offset=True), 'checkbox_x_offset'),
    (lambda a: a.update(checkbox_y_offset=.5), 'checkbox_y_offset'),
    (lambda a: a.update(return_to_main=[]), 'return_to_main.*动作'),
    (lambda a: a['return_to_main'].update(type='back'), 'return_to_main.*动作'),
    (lambda a: a['return_to_main']['close_target'].update(left=1400), '右上角'),
    (lambda a: a['return_to_main']['close_target'].update(threshold=.89), '关闭按钮阈值'),
    (lambda a: a.update(swipe={}), '未知字段'),
    (lambda a: a.update(multimodal={}), '未知字段'),
])
def test_arena_matchmaking_rejects_unsafe_or_invalid_configuration(tmp_path, change, error):
    payload = valid_payload()
    payload['screen'] = {'width': 1920, 'height': 1080}
    action = arena_matchmaking_action()
    change(action)
    payload['tasks']['arena_weekly'] = [action]
    with pytest.raises(ConfigError, match=error):
        load_settings(write_config(tmp_path, payload))


def test_arena_matchmaking_rejects_unscaled_screen(tmp_path):
    payload = valid_payload()
    payload['tasks']['arena_weekly'] = [arena_matchmaking_action()]
    with pytest.raises(ConfigError, match='1920×1080'):
        load_settings(write_config(tmp_path, payload))


def squad_action():
    targets = ("ready_marker", "match_button", "quadruple_checked", "quadruple_unchecked",
               "continue_button", "limit_marker", "dialog_marker")
    return {
        "type": "handle_squad_assault", "timeout_seconds": 1800,
        "poll_seconds": 5, "post_click_wait_seconds": 1,
        **{key: dict(name=key, template=f"assets/{key}.png", left=0, top=0,
                     right=1920, bottom=1080, threshold=.9) for key in targets},
    }


def test_squad_assault_configuration_uses_local_templates_for_preparation(tmp_path):
    payload = valid_payload()
    payload["screen"] = {"width": 1920, "height": 1080}
    payload["tasks"]["squad_assault"] = [squad_action()]
    assert load_settings(write_config(tmp_path, payload)).tasks["squad_assault"] == [squad_action()]
    payload["tasks"].pop("squad_assault")
    assert "squad_assault" not in load_settings(write_config(tmp_path, payload)).tasks


@pytest.mark.parametrize('change,error', [
    (lambda action: action.pop('ready_marker'), '缺少字段'),
    (lambda action: action.pop('dialog_marker'), '缺少字段'),
    (lambda action: action.update(multimodal={}), '未知字段'),
    (lambda action: action.update(timeout_seconds=True), 'timeout_seconds'),
    (lambda action: action.update(timeout_seconds=3601), 'timeout_seconds'),
    (lambda action: action.update(poll_seconds=0), 'poll_seconds'),
    (lambda action: action.update(poll_seconds=6), 'poll_seconds'),
    (lambda action: action.update(timeout_seconds=1, poll_seconds=5), 'poll_seconds'),
    (lambda action: action.update(post_click_wait_seconds=-1), 'post_click_wait_seconds'),
    (lambda action: action['match_button'].update(template='../private.png'), '相对路径'),
    (lambda action: action['quadruple_unchecked'].update(left=-1), '坐标'),
    (lambda action: action['continue_button'].update(threshold=0), 'threshold'),
    (lambda action: action['limit_marker'].update(name=''), 'name'),
])
def test_invalid_squad_assault_configuration_fails_before_actions(tmp_path, change, error):
    payload = valid_payload()
    payload['screen'] = {'width': 1920, 'height': 1080}
    action = squad_action()
    change(action)
    payload['tasks']['squad_assault'] = [action]
    with pytest.raises(ConfigError, match=error):
        load_settings(write_config(tmp_path, payload))


def test_squad_assault_configuration_rejects_unscaled_screen(tmp_path):
    payload = valid_payload()
    payload['tasks']['squad_assault'] = [squad_action()]
    with pytest.raises(ConfigError, match='1920×1080'):
        load_settings(write_config(tmp_path, payload))


def test_popup_cleanup_accepts_two_safe_targets(tmp_path):
    payload = valid_payload()
    payload["screen"] = {"width": 1920, "height": 1080}
    payload["tasks"]["login"] = [{
        "type": "popup_cleanup",
        "rounds": 4,
        "idle_rounds": 1,
        "wait_seconds": 1,
        "pre_click_wait_seconds": 3,
        "post_click_wait_seconds": 3,
        "targets": [
            {
                "name": "登录奖励领取按钮",
                "template": "assets/claim_button.png",
                "left": 780, "top": 820, "right": 1140, "bottom": 1000,
                "threshold": 0.85,
            },
            {
                "name": "推广弹窗关闭按钮",
                "template": "assets/promo_close.png",
                "left": 1700, "top": 0, "right": 1920, "bottom": 180,
                "threshold": 0.85,
            },
        ],
    }]

    settings = load_settings(write_config(tmp_path, payload))

    assert settings.tasks["login"][0]["rounds"] == 4
    assert settings.tasks["login"][0]["pre_click_wait_seconds"] == 3
    assert [target["name"] for target in settings.tasks["login"][0]["targets"]] == ["登录奖励领取按钮", "推广弹窗关闭按钮"]


def test_required_template_tap_accepts_timeout_and_poll_interval(tmp_path):
    payload = valid_payload()
    payload["screen"] = {"width": 1920, "height": 1080}
    payload["tasks"]["login"] = [{
        "type": "required_template_tap",
        "name": "开始游戏按钮",
        "template": "assets/start_game_button.png",
        "left": 650, "top": 780, "right": 1270, "bottom": 1020,
        "threshold": 0.85,
        "timeout_seconds": 20,
        "poll_seconds": 1,
        "pre_click_wait_seconds": 3,
        "post_click_wait_seconds": 3,
    }]

    settings = load_settings(write_config(tmp_path, payload))

    assert settings.tasks["login"][0]["timeout_seconds"] == 20
    assert settings.tasks["login"][0]["poll_seconds"] == 1
    assert settings.tasks["login"][0]["pre_click_wait_seconds"] == 3
    assert settings.tasks["login"][0]["post_click_wait_seconds"] == 3


def test_start_game_defaults_to_longer_click_waits(tmp_path):
    project_root = Path(__file__).parents[1]
    payload = json.loads((project_root / "config.example.json").read_text(encoding="utf-8"))
    for actions in payload["tasks"].values():
        for action in actions:
            if action["type"] == "required_template_tap":
                action.pop("pre_click_wait_seconds")
                action.pop("post_click_wait_seconds")

    settings = load_settings(write_config(tmp_path, payload))

    assert settings.tasks["login"][0]["pre_click_wait_seconds"] == 3
    assert settings.tasks["login"][0]["post_click_wait_seconds"] == 3


def test_return_to_main_accepts_ten_round_close_settings(tmp_path):
    payload = valid_payload()
    payload["screen"] = {"width": 1920, "height": 1080}
    payload["tasks"]["login"] = [{
        "type": "return_to_main",
        "max_rounds": 10,
        "idle_rounds": 2,
        "poll_seconds": 1,
        "pre_click_wait_seconds": 3,
        "post_click_wait_seconds": 3,
        "main_page_marker": {
            "name": "主界面奖励入口",
            "template": "assets/reward_entry.png",
            "left": 1700, "top": 400, "right": 1920, "bottom": 700,
            "threshold": 0.90,
        },
        "close_target": {
            "name": "通用关闭按钮",
            "template": "assets/promo_close.png",
            "left": 1700, "top": 0, "right": 1920, "bottom": 180,
            "threshold": 0.90,
        },
    }]

    settings = load_settings(write_config(tmp_path, payload))

    assert settings.tasks["login"][0]["max_rounds"] == 10
    assert settings.tasks["login"][0]["main_page_marker"]["threshold"] == 0.90
    assert settings.tasks["login"][0]["close_target"]["threshold"] == 0.90


def test_return_to_main_rejects_close_threshold_below_safe_margin(tmp_path):
    payload = valid_payload()
    payload["screen"] = {"width": 1920, "height": 1080}
    payload["tasks"]["login"] = [{
        "type": "return_to_main",
        "max_rounds": 10,
        "idle_rounds": 2,
        "poll_seconds": 1,
        "main_page_marker": {
            "name": "主界面奖励入口",
            "template": "assets/reward_entry.png",
            "left": 1700, "top": 400, "right": 1920, "bottom": 700,
            "threshold": 0.90,
        },
        "close_target": {
            "name": "通用关闭按钮",
            "template": "assets/promo_close.png",
            "left": 1700, "top": 0, "right": 1920, "bottom": 180,
            "threshold": 0.89,
        },
    }]

    with pytest.raises(ConfigError, match="关闭按钮阈值不能低于 0.90"):
        load_settings(write_config(tmp_path, payload))


def test_return_to_main_rejects_main_page_marker_threshold_below_safe_margin(tmp_path):
    payload = valid_payload()
    payload["screen"] = {"width": 1920, "height": 1080}
    payload["tasks"]["login"] = [{
        "type": "return_to_main",
        "max_rounds": 10,
        "idle_rounds": 2,
        "poll_seconds": 1,
        "main_page_marker": {
            "name": "主界面奖励入口",
            "template": "assets/reward_entry.png",
            "left": 1700, "top": 400, "right": 1920, "bottom": 700,
            "threshold": 0.89,
        },
        "close_target": {
            "name": "通用关闭按钮",
            "template": "assets/promo_close.png",
            "left": 1700, "top": 0, "right": 1920, "bottom": 180,
            "threshold": 0.95,
        },
    }]

    with pytest.raises(ConfigError, match="主界面标记阈值不能低于 0.90"):
        load_settings(write_config(tmp_path, payload))


def test_return_to_main_rejects_main_page_marker_outside_reward_area(tmp_path):
    payload = valid_payload()
    payload["screen"] = {"width": 1920, "height": 1080}
    payload["tasks"]["login"] = [{
        "type": "return_to_main",
        "max_rounds": 10,
        "idle_rounds": 2,
        "poll_seconds": 1,
        "main_page_marker": {
            "name": "主界面奖励入口",
            "template": "assets/reward_entry.png",
            "left": 1400, "top": 100, "right": 1920, "bottom": 900,
            "threshold": 0.90,
        },
        "close_target": {
            "name": "通用关闭按钮",
            "template": "assets/promo_close.png",
            "left": 1700, "top": 0, "right": 1920, "bottom": 180,
            "threshold": 0.95,
        },
    }]

    with pytest.raises(ConfigError, match="主界面标记搜索区域必须限制在右侧奖励区域"):
        load_settings(write_config(tmp_path, payload))


def test_old_return_to_main_action_is_migrated_to_safe_settings(tmp_path):
    payload = valid_payload()
    payload["screen"] = {"width": 1920, "height": 1080}
    payload["tasks"]["login"] = [{
        "type": "return_to_main",
        "max_rounds": 10,
        "idle_rounds": 2,
        "poll_seconds": 1,
        "close_target": {
            "name": "通用关闭按钮",
            "template": "assets/promo_close.png",
            "left": 1700, "top": 0, "right": 1920, "bottom": 180,
            "threshold": 0.82,
        },
    }]

    settings = load_settings(write_config(tmp_path, payload))

    action = settings.tasks["login"][0]
    assert action["close_target"]["threshold"] == 0.90
    assert action["main_page_marker"] == {
        "name": "主界面奖励入口",
        "template": "assets/reward_entry.png",
        "left": 1700, "top": 400, "right": 1920, "bottom": 700,
        "threshold": 0.90,
    }


def test_coin_fortune_accepts_two_free_clicks_in_safe_region(tmp_path):
    payload = valid_payload()
    payload["screen"] = {"width": 1920, "height": 1080}
    payload["tasks"]["organization_pray"] = [{
        "type": "handle_coin_fortune",
        "clicks": 2,
        "timeout_seconds": 20,
        "poll_seconds": 1,
        "pre_click_wait_seconds": 3,
        "post_click_wait_seconds": 3,
        "free_button": {
            "name": "免费一次",
            "template": "assets/free_fortune_once.png",
            "left": 1000, "top": 700, "right": 1450, "bottom": 1050,
            "threshold": 0.85,
        },
    }]

    settings = load_settings(write_config(tmp_path, payload))

    action = settings.tasks["organization_pray"][0]
    assert action["clicks"] == 2
    assert action["free_button"]["right"] == 1450


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda action: action.update({"clicks": 1}), "必须固定为 2"),
        (lambda action: action["free_button"].update({"right": 1750}), "免费招财搜索区域"),
    ],
)
def test_coin_fortune_rejects_paid_button_risk(tmp_path, mutate, message):
    payload = valid_payload()
    payload["screen"] = {"width": 1920, "height": 1080}
    action = {
        "type": "handle_coin_fortune",
        "clicks": 2,
        "timeout_seconds": 20,
        "poll_seconds": 1,
        "pre_click_wait_seconds": 3,
        "post_click_wait_seconds": 3,
        "free_button": {
            "name": "免费一次",
            "template": "assets/free_fortune_once.png",
            "left": 1000, "top": 700, "right": 1450, "bottom": 1050,
            "threshold": 0.85,
        },
    }
    payload["tasks"]["organization_pray"] = [action]
    mutate(action)

    with pytest.raises(ConfigError, match=message):
        load_settings(write_config(tmp_path, payload))


@pytest.mark.parametrize('legacy_swipe_settings', [False, True])
def test_find_card_and_click_accepts_shared_navigation_and_legacy_settings(tmp_path, legacy_swipe_settings):
    payload = valid_payload()
    payload["screen"] = {"width": 1920, "height": 1080}
    payload["tasks"]["organization_pray"] = [{
        "type": "find_card_and_click",
        "name": "组织祈福",
        "template": "assets/organization_pray_label.png",
        "left": 0, "top": 0, "right": 1920, "bottom": 1080,
        "threshold": 0.85,
        "button_template": "assets/go_now_button.png",
        "button_threshold": 0.85,
        "completed_template": "assets/completed_stamp.png",
        "completed_threshold": 0.90,
        "button_left_offset": -140,
        "button_top_offset": 80,
        "button_right_offset": 140,
        "button_bottom_offset": 260,
        "max_swipes": 20,
        "swipe_x1": 1650, "swipe_y1": 550,
        "swipe_x2": 350, "swipe_y2": 550,
        "swipe_duration_ms": 500,
        "wait_seconds": 1,
        "pre_click_wait_seconds": 3,
        "post_click_wait_seconds": 3,
        "completed_skip_type": "handle_organization_prayer",
    }]

    if not legacy_swipe_settings:
        for key in ('max_swipes', 'swipe_x1', 'swipe_x2', 'swipe_y1', 'swipe_y2',
                    'swipe_duration_ms', 'wait_seconds'):
            payload['tasks']['organization_pray'][0].pop(key)
    settings = load_settings(write_config(tmp_path, payload))

    assert settings.tasks["organization_pray"][0]["button_template"] == "assets/go_now_button.png"
    assert settings.tasks["organization_pray"][0]["completed_template"] == "assets/completed_stamp.png"
    assert settings.tasks["organization_pray"][0]["completed_skip_type"] == "handle_organization_prayer"
    assert settings.tasks["organization_pray"][0]["pre_click_wait_seconds"] == 3


def test_free_recruit_accepts_red_dot_and_safe_button_targets(tmp_path):
    payload = valid_payload()
    payload["screen"] = {"width": 1920, "height": 1080}
    payload["tasks"]["recruit"] = [{
        "type": "handle_free_recruit",
        "multimodal": {"timeout_seconds": 20, "max_calls": 6},
        "timeout_seconds": 40,
        "poll_seconds": 1,
        "pre_click_wait_seconds": 0.5,
        "post_click_wait_seconds": 0.5,
        "advanced_tab": {
            "name": "高级招募标签", "template": "assets/advanced_recruit_tab.png",
            "left": 0, "top": 150, "right": 300, "bottom": 350, "threshold": 0.90,
        },
        "advanced_red_dot": {
            "name": "高级招募红点", "template": "assets/recruit_red_dot.png",
            "left": 170, "top": 180, "right": 270, "bottom": 300, "threshold": 0.95,
        },
        "ordinary_tab": {
            "name": "普通招募标签", "template": "assets/ordinary_recruit_tab.png",
            "left": 0, "top": 780, "right": 300, "bottom": 1030, "threshold": 0.90,
        },
        "ordinary_red_dot": {
            "name": "普通招募红点", "template": "assets/recruit_red_dot.png",
            "left": 170, "top": 800, "right": 270, "bottom": 980, "threshold": 0.95,
        },
        "free_button": {
            "name": "免费招募按钮",
            "left": 900, "top": 800, "right": 1500, "bottom": 910,
        },
        "result_confirm": {
            "name": "招募结果确定按钮", "template": "assets/recruit_confirm.png",
            "left": 350, "top": 700, "right": 800, "bottom": 1000, "threshold": 0.90,
        },
    }]

    settings = load_settings(write_config(tmp_path, payload))

    action = settings.tasks["recruit"][0]
    assert action["timeout_seconds"] == 40
    assert action["advanced_red_dot"]["template"] == action["ordinary_red_dot"]["template"]
    assert action["free_button"]["right"] == 1500
    assert action["result_confirm"]["right"] == 800


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (
            lambda action: action["free_button"].update({"right": 1750}),
            "免费招募搜索区域",
        ),
        (
            lambda action: action["result_confirm"].update({"right": 1100}),
            "招募结果确定按钮搜索区域",
        ),
        (
            lambda action: action["advanced_tab"].update({"bottom": 601}),
            "高级招募标签搜索区域",
        ),
        (
            lambda action: action["advanced_red_dot"].update({"threshold": 0.89}),
            "招募红点阈值",
        ),
        (
            lambda action: action["ordinary_red_dot"].update({"left": 0}),
            "普通招募红点搜索区域",
        ),
        (
            lambda action: action["ordinary_red_dot"].update(
                {"template": "assets/another_red_dot.png"}
            ),
            "必须共用同一张红点模板",
        ),
        (
            lambda action: action.update({"pre_click_wait_seconds": -1}),
            "pre_click_wait_seconds 必须在 0 到 10 之间",
        ),
    ],
)
def test_free_recruit_rejects_paid_button_and_unrelated_red_dot_risk(
    tmp_path,
    mutate,
    message,
):
    payload = valid_payload()
    payload["screen"] = {"width": 1920, "height": 1080}
    action = {
        "type": "handle_free_recruit",
        "multimodal": {"timeout_seconds": 20, "max_calls": 6},
        "timeout_seconds": 40,
        "poll_seconds": 1,
        "pre_click_wait_seconds": 3,
        "post_click_wait_seconds": 3,
        "advanced_tab": {
            "name": "高级招募标签", "template": "assets/advanced_recruit_tab.png",
            "left": 0, "top": 150, "right": 300, "bottom": 350, "threshold": 0.90,
        },
        "advanced_red_dot": {
            "name": "高级招募红点", "template": "assets/recruit_red_dot.png",
            "left": 170, "top": 180, "right": 270, "bottom": 300, "threshold": 0.95,
        },
        "ordinary_tab": {
            "name": "普通招募标签", "template": "assets/ordinary_recruit_tab.png",
            "left": 0, "top": 780, "right": 300, "bottom": 1030, "threshold": 0.90,
        },
        "ordinary_red_dot": {
            "name": "普通招募红点", "template": "assets/recruit_red_dot.png",
            "left": 170, "top": 800, "right": 270, "bottom": 980, "threshold": 0.95,
        },
        "free_button": {
            "name": "免费招募按钮",
            "left": 900, "top": 800, "right": 1500, "bottom": 910,
        },
        "result_confirm": {
            "name": "招募结果确定按钮", "template": "assets/recruit_confirm.png",
            "left": 350, "top": 700, "right": 800, "bottom": 1000, "threshold": 0.90,
        },
    }
    payload["tasks"]["recruit"] = [action]
    mutate(action)

    with pytest.raises(ConfigError, match=message):
        load_settings(write_config(tmp_path, payload))


def test_free_recruit_requires_fixed_1920_by_1080_screen(tmp_path):
    project_root = Path(__file__).parents[1]
    payload = json.loads((project_root / "config.example.json").read_text(encoding="utf-8"))
    payload["screen"] = {"width": 2560, "height": 1440}

    with pytest.raises(ConfigError, match="只支持 1920×1080 安卓画面"):
        load_settings(write_config(tmp_path, payload))


def test_organization_prayer_action_accepts_reward_and_coin_targets(tmp_path):
    payload = valid_payload()
    payload["screen"] = {"width": 1920, "height": 1080}
    payload["tasks"]["organization_pray"] = [{
        "type": "handle_organization_prayer",
        "timeout_seconds": 20,
        "poll_seconds": 1,
        "wait_seconds": 1,
        "pre_click_wait_seconds": 3,
        "post_click_wait_seconds": 3,
        "max_claims": 3,
        "dismiss_x": 1500,
        "dismiss_y": 200,
        "yesterday_reward": {
            "name": "昨日奖励", "template": "assets/yesterday_reward.png",
            "left": 500, "top": 150, "right": 850, "bottom": 380, "threshold": 0.85,
        },
        "panel_marker": {
            "name": "昨日祈福奖励面板", "template": "assets/yesterday_panel.png",
            "left": 400, "top": 50, "right": 1550, "bottom": 350, "threshold": 0.95,
        },
        "claim_button": {
            "name": "可领取奖励", "template": "assets/prayer_claim.png",
            "left": 400, "top": 100, "right": 1550, "bottom": 980, "threshold": 0.85,
        },
        "coin_prayer": {
            "name": "6000铜币焚香祈福", "template": "assets/coin_prayer.png",
            "left": 650, "top": 750, "right": 1100, "bottom": 1020, "threshold": 0.85,
        },
    }]

    settings = load_settings(write_config(tmp_path, payload))

    assert settings.tasks["organization_pray"][0]["max_claims"] == 3
    assert settings.tasks["organization_pray"][0]["post_click_wait_seconds"] == 3


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda action: action["coin_prayer"].update({"right": 1500}), "铜币祈福搜索区域"),
        (lambda action: action["coin_prayer"].update({"threshold": 0.40}), "铜币祈福阈值"),
        (lambda action: action.update({"dismiss_x": 900}), "奖励关闭坐标"),
    ],
)
def test_organization_prayer_rejects_unsafe_click_settings(tmp_path, mutate, message):
    project_root = Path(__file__).parents[1]
    payload = json.loads((project_root / "config.example.json").read_text(encoding="utf-8"))
    action = next(
        item for item in payload["tasks"]["organization_pray"]
        if item["type"] == "handle_organization_prayer"
    )
    mutate(action)

    with pytest.raises(ConfigError, match=message):
        load_settings(write_config(tmp_path, payload))


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p["screen"].update(width=0), "screen width"),
        (lambda p: p["tasks"]["sign_in"][0].update(seconds=-1), "等待时间"),
        (lambda p: p["tasks"]["sign_in"][0].update(seconds=True), "等待时间"),
        (lambda p: p["tasks"]["sign_in"][0].update(type="purchase"), "不支持的动作"),
        (lambda p: p["tasks"]["sign_in"][0].update(extra=True), "未知字段"),
    ],
)
def test_invalid_configuration_is_rejected(tmp_path, mutate, message):
    payload = valid_payload()
    mutate(payload)

    with pytest.raises(ConfigError, match=message):
        load_settings(write_config(tmp_path, payload))


def test_many_actions_with_large_total_wait_are_accepted(tmp_path):
    payload = valid_payload()
    payload["tasks"]["sign_in"] = [{"type": "wait", "seconds": 300}] * 101

    settings = load_settings(write_config(tmp_path, payload))
    assert settings.tasks["sign_in"] == payload["tasks"]["sign_in"]


def test_single_wait_above_supported_range_is_rejected(tmp_path):
    payload = valid_payload()
    payload["tasks"]["sign_in"] = [{"type": "wait", "seconds": 301}]

    with pytest.raises(ConfigError, match="300 秒"):
        load_settings(write_config(tmp_path, payload))


def test_login_return_close_area_also_covers_the_announcement():
    project_root = Path(__file__).parents[1]
    settings = load_settings(project_root / "config.example.json")

    login_return = next(
        action for action in settings.tasks["login"]
        if action["type"] == "return_to_main"
    )
    prayer_return = next(
        action for action in settings.tasks["organization_pray"]
        if action["type"] == "return_to_main"
    )
    recruit_return = next(
        action for action in settings.tasks["recruit"]
        if action["type"] == "return_to_main"
    )

    for action, expected_left in ((login_return, 1520), (prayer_return, 1650), (recruit_return, 1650)):
        assert (
            action["close_target"]["left"],
            action["close_target"]["top"],
            action["close_target"]["right"],
            action["close_target"]["bottom"],
        ) == (expected_left, 0, 1920, 300)
