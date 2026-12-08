from copy import deepcopy
from contextlib import contextmanager, nullcontext
import json
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from naruto_daily.common import main_screen
from naruto_daily.common.recognition import ImageRecognition
from naruto_daily.common.visual import VisualError
from naruto_daily.config import ConfigError, load_settings
from naruto_daily.return_to_main import return_to_main
from naruto_daily.runner import ActionRunner

ROOT = Path(__file__).parents[1]
MODEL = dict(base_url='https://example.test/v1', model='vision', timeout_seconds=30, max_calls=4)


def home_target():
    return dict(name='home', main_menu='home', multimodal=deepcopy(MODEL))


def action(menu):
    return dict(name=menu, main_menu=menu, type='main_menu_tap', timeout_seconds=60,
                poll_seconds=1, pre_click_wait_seconds=1, post_click_wait_seconds=1)


def home_answer(*, found=True, page='main'):
    return dict(page=page, target='home', found=found, candidate_id=None)


def png(width=1920, height=1080, color=100):
    return cv2.imencode('.png', np.full((height, width, 3), color, dtype=np.uint8))[1].tobytes()


def fake_model(monkeypatch, complete):
    monkeypatch.setattr(main_screen, 'MultimodalClient',
                        lambda *a, **kw: SimpleNamespace(complete_json=complete))


def test_model_failure_logs_scene_budget_and_type_without_payload_and_preserves_error(monkeypatch, caplog):
    now, contexts, active = [0.0], [], []
    failure = RuntimeError('secret-api-key private-prompt screenshot-payload')
    monkeypatch.setattr(main_screen.time, 'monotonic', lambda: now[0])

    @contextmanager
    def context(scene):
        contexts.append(scene)
        active.append(scene)
        try:
            yield
        finally:
            active.pop()

    def complete(image, prompt, *, timeout_seconds):
        assert active == ['主界面识别/home']
        assert timeout_seconds == 6
        now[0] = 4
        raise failure

    monkeypatch.setattr(main_screen, 'model_request_context', context)
    fake_model(monkeypatch, complete)
    recognizer = main_screen.MainScreenRecognition(MODEL, ROOT)
    with caplog.at_level('ERROR', logger='naruto_daily'):
        with pytest.raises(RuntimeError) as caught:
            recognizer.match(png(96, 54), home_target(), timeout_seconds=6)
    assert caught.value is failure
    assert contexts == ['主界面识别/home'] and active == []
    assert '目标=home' in caplog.text and '异常类型=RuntimeError' in caplog.text
    assert '已耗时 4.00 秒' in caplog.text
    assert '本次识别总预算 6.00 秒' in caplog.text and '剩余预算 2.00 秒' in caplog.text
    assert not any(text in caplog.text for text in ('secret-api-key', 'private-prompt', 'screenshot-payload'))


@pytest.mark.parametrize('size', [(1920, 1080), (1169, 660), (960, 540)])
def test_home_model_uses_full_screenshot_without_template_matching(monkeypatch, size):
    raw = png(*size)

    def complete(image, prompt, *, timeout_seconds):
        assert image == raw
        assert all(result['candidate_id'] is None for result in prompt.choices.values())
        return home_answer()

    fake_model(monkeypatch, complete)
    images = ImageRecognition(None, matcher=lambda *args: pytest.fail('主界面不应回退到模板'))
    assert images.match(raw, home_target()) == ((size[0] // 2, size[1] // 2), 1.0)


@pytest.mark.parametrize('result', [
    home_answer(found=False), home_answer(page='other'),
    home_answer(page='unknown'), home_answer(page='equipment_menu'),
])
def test_home_rejects_unconfirmed_or_obscured_pages(monkeypatch, result):
    fake_model(monkeypatch, lambda *args, **kwargs: result)
    assert ImageRecognition(None).match(png(96, 54), home_target()) == (None, 0.0)


@pytest.mark.parametrize('result', [
    {}, dict(home_answer(), target='equipment'), dict(home_answer(), found='true'),
])
def test_malformed_model_output_does_not_confirm_home(monkeypatch, result):
    fake_model(monkeypatch, lambda *args, **kwargs: result)
    with pytest.raises(VisualError):
        ImageRecognition(None).match(png(96, 54), home_target())


@pytest.mark.parametrize('menu,point', [
    ('equipment_submenu', (132, 835)),
    ('activities', (1845, 85)),
])
def test_direct_entry_leaves_page_recognition_to_the_next_action(menu, point):
    taps = []
    client = SimpleNamespace(tap=lambda *xy: taps.append(xy),
                             screenshot=lambda: pytest.fail('只点入口时不应另行截图'))
    ActionRunner(client, asset_root=ROOT, sleep=lambda _: None).run([action(menu)])
    assert taps == [point]


@pytest.mark.parametrize('confirmed_at', [1, 2, None], ids=['first_click', 'retry_click', 'still_missing'])
def test_only_clicks_the_equipment_submenu_after_it_opens(monkeypatch, confirmed_at):
    taps, observations = [], []
    fixtures = ROOT / 'tests/fixtures'
    home = (fixtures / 'daily_home.png').read_bytes()
    submenu = (fixtures / 'equipment_submenu.png').read_bytes()
    primary, secondary = (420, 995), (132, 835)

    def screenshot():
        assert taps and taps[-1] == primary, '只应在点击一级装备后截图'
        return submenu if len(taps) == confirmed_at else home

    def check_submenu(frame, *, timeout_seconds, refresh_image, asset_root):
        assert frame in (home, submenu)
        assert refresh_image is screenshot
        expanded = frame == submenu
        observations.append(expanded)
        return expanded

    def no_template(*args):
        pytest.fail('这两个入口不应使用图标或目标页模板')

    monkeypatch.setattr('naruto_daily.common.navigation.equipment_menu_is_expanded', check_submenu)
    fake_model(monkeypatch, lambda *args, **kwargs: pytest.fail('装备入口应使用固定坐标'))

    client = SimpleNamespace(screenshot=screenshot, tap=lambda *xy: taps.append(xy))
    runner = ActionRunner(client, asset_root=ROOT, template_matcher=no_template, sleep=lambda _: None)
    with pytest.raises(VisualError) if confirmed_at is None else nullcontext():
        runner.run([action('equipment'), action('equipment_submenu')])

    expected_attempts = confirmed_at or 2
    assert taps == [primary] * expected_attempts + ([secondary] if confirmed_at else [])
    assert observations == [False] * (expected_attempts - 1) + [confirmed_at is not None]


def test_fixed_page_targets_still_only_use_templates(monkeypatch):
    fake_model(monkeypatch, lambda *a, **kw: pytest.fail('固定页面不应调用模型'))
    calls = []
    def matcher(*args):
        calls.append(args)
        return (100, 200), .99
    fixed = dict(name='开始扫荡', template='sweep.png', left=0, top=0, right=200, bottom=300, threshold=.9)
    assert ImageRecognition(None, matcher).match(b'fixed screenshot', fixed) == ((100, 200), .99)
    assert len(calls) == 1


def test_home_detection_cancels_close_on_the_recheck(monkeypatch):
    responses = iter([home_answer(found=False, page='other'), home_answer()])
    fake_model(monkeypatch, lambda *a, **kw: next(responses))
    close = dict(name='关闭', template='close.png', left=1600, top=0, right=1920, bottom=200, threshold=.95)
    config = dict(main_page_marker=home_target(), close_target=close, max_rounds=3, idle_rounds=2,
                  poll_seconds=1, pre_click_wait_seconds=1, post_click_wait_seconds=1)
    taps = []
    client = SimpleNamespace(screenshot=lambda: png(), tap=lambda *xy: taps.append(xy))
    summary = return_to_main(client, config, template_matcher=lambda *a: ((1800, 80), 1), sleep=lambda _: None)
    assert summary.clicks == 0 and taps == []


def test_default_configuration_migrates_every_main_entry_and_keeps_fixed_targets():
    settings = load_settings(ROOT / 'config.example.json')
    targets, markers = [], []
    def walk(value):
        if isinstance(value, dict):
            if value.get('type') == 'main_menu_tap': targets.append(value['main_menu'])
            if value.get('type') == 'return_to_main': markers.append(value['main_page_marker'])
            for child in value.values(): walk(child)
        elif isinstance(value, list):
            for child in value: walk(child)
    walk(settings.tasks)
    assert sorted(targets) == ['activities', 'equipment', 'equipment_submenu'] + ['rewards'] * 7
    assert len(markers) == 16
    assert all(m['main_menu'] == 'home' and 'template' not in m for m in markers)
    assert settings.tasks['abundance'][2]['template'] == 'assets/abundance_label.png'
    assert any(action.get('type') == 'required_template_tap'
               and action.get('template') == 'assets/ichiraku_tab.png'
               for action in settings.tasks['ichiraku_takeout'])


@pytest.mark.parametrize('change', [
    lambda a: a.update(main_menu='home'), lambda a: a.update(main_menu='unknown'),
    lambda a: a.update(multimodal={'timeout_seconds': 90, 'max_calls': 2}),
    lambda a: a.update(template='unused.png'),
])
def test_invalid_main_entry_configuration_is_rejected(tmp_path, change):
    data = json.loads((ROOT / 'config.example.json').read_text(encoding='utf8'))
    change(data['tasks']['equipment_upgrade'][3])
    path = tmp_path / 'config.json'
    path.write_text(json.dumps(data), encoding='utf8')
    with pytest.raises(ConfigError): load_settings(path)


@pytest.mark.parametrize('found', [True, False])
def test_scan_handoff_does_not_use_home_model_as_authorization(monkeypatch, tmp_path, found):
    from test_login_service_daily import session_for
    observations = []
    class MainModel:
        def __init__(self, *a): pass
        def match(self, image, target, timeout):
            assert target['main_menu'] == 'home' and 0 < timeout <= 1
            observations.append(image)
            return ((960, 540), 1) if found else (None, 0)
    monkeypatch.setattr(main_screen, 'MainScreenRecognition', MainModel)
    session, clock, calls = session_for(tmp_path, matcher=lambda *a: (None, 0),
        change=lambda data: data['tasks']['login'][-1].update(main_page_marker=home_target()))
    with pytest.raises(TimeoutError):
        session.wait_for_authorization(clock() + 1)
    assert not session._authorized
    assert observations == []
    assert not any('tap' in command for command, _ in calls)
