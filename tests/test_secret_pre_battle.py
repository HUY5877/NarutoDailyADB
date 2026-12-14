"""开场先判断前景，只有确实看不清图名才请求模型。"""
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from naruto_daily.common.recognition import ImageRecognition
from naruto_daily.common.visual import VisualError
from naruto_daily.secret_realm.pre_battle import BattlePreparation, prepare_secret_battle
from naruto_daily.secret_realm.strategy import Strategy
from test_secret_realm import secret_action as action

ROOT = Path(__file__).parents[1]


def screen(name, *, obscure=False):
    png = (ROOT / 'tests/fixtures' / f'secret_{name}.png').read_bytes()
    if obscure:
        im = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
        im[:im.shape[0]//9, im.shape[1]*2//5:im.shape[1]*3//5] = 0
        png = cv2.imencode('.png', im)[1].tobytes()
    return png


def images(png, waits=None):
    device = SimpleNamespace(screenshot=lambda: png,
                             tap=lambda *point: pytest.fail(f'开场判断不得点击 {point}'))
    return ImageRecognition(device, asset_root=ROOT, sleep=waits.append if waits is not None else lambda _: None)


def no_model(*args, **kwargs):
    pytest.fail('本地已确认前景，不应再调用识别模型')


@pytest.mark.parametrize('name', ['result', 'reward_overlay', 'yinyang_battle', 'poison_unreleased_failure'])
def test_ending_covers_title_and_never_enters_or_exits(name):
    assert prepare_secret_battle(images(screen(name)), SimpleNamespace(complete_json=no_model),
                                 action()) is BattlePreparation.FINISHED


@pytest.mark.parametrize('name', ['pause_menu', 'exit_dialog', 'leave_team_dialog', 'deploy_warning'])
def test_dialog_never_approves_attack_exit_or_confirm(name):
    cfg = dict(action(), timeout_seconds=2)
    with pytest.raises(VisualError, match='超时'):
        prepare_secret_battle(images(screen(name)), SimpleNamespace(complete_json=no_model), cfg)


def test_trusted_title_uses_local_strategy_before_external_recognition():
    plan = Strategy(None)
    result = prepare_secret_battle(images(screen('flame_battle')), SimpleNamespace(complete_json=no_model),
                                   action(), strategy=plan)
    assert result is BattlePreparation.READY and plan.realm == '烈炎秘境'


@pytest.mark.parametrize('reply', [
    {}, {'page': 'unknown', 'realm_name': '阴阳秘境'},
    {'page': 'battle', 'realm_name': None}, {'page': 'battle', 'realm_name': True},
    {'page': 'battle', 'realm_name': '阴阳四象偶忍'},
])
def test_unknown_realm_retries_then_stops_without_clicking(reply):
    model = SimpleNamespace(complete_json=lambda *a, **kw: reply)
    with pytest.raises(VisualError, match='调用上限|超时'):
        prepare_secret_battle(images(screen('flame_battle', obscure=True)), model, action())


def test_late_model_result_does_not_trigger_exit():
    ticks = iter([0, 100])
    model = SimpleNamespace(complete_json=lambda *a, **kw: {'page': 'battle', 'realm_name': '阴阳秘境'})
    with pytest.raises(VisualError, match='超时'):
        prepare_secret_battle(images(screen('flame_battle', obscure=True)), model, action(), clock=lambda: next(ticks))


def test_obscured_name_retries_fresh_frame_before_battle():
    replies = iter([{'page': 'unknown', 'realm_name': None}, {'page': 'battle', 'realm_name': '阴阳秘境'}])
    waits = []
    model = SimpleNamespace(complete_json=lambda *a, **kw: next(replies))
    result = prepare_secret_battle(images(screen('flame_battle', obscure=True), waits), model, action())
    assert waits[0] == 1 and result is BattlePreparation.READY
