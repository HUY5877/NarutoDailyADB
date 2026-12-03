from pathlib import Path
from types import SimpleNamespace

import pytest

from naruto_daily.config import load_settings

ROOT = Path(__file__).parents[1]


def test_reward_entry_completed_skips_battle_but_returns_home(monkeypatch):
    from naruto_daily import runner
    seen = []
    monkeypatch.setattr(runner, 'enter_secret_realm', lambda *a, **kw: False)
    monkeypatch.setattr(runner, 'handle_secret_realm', lambda *a, **kw: seen.append('battle'))
    monkeypatch.setattr(runner, 'return_to_main', lambda *a, **kw: seen.append('home'))
    runner.ActionRunner(object()).run([
        {'type': 'enter_secret_realm'}, {'type': 'handle_secret_realm'}, {'type': 'return_to_main'}])
    assert seen == ['home']


@pytest.mark.parametrize('completed', [True, False])
def test_reward_entry_calls_existing_navigation_and_preserves_completion(monkeypatch, completed):
    from naruto_daily.secret_realm import enter
    seen = []
    monkeypatch.setattr(enter, 'return_to_main', lambda *a, **kw: seen.append('home'))
    monkeypatch.setattr(enter, 'required_template_tap', lambda *a, **kw: seen.append('reward'))
    def navigate(*a, **kw):
        seen.append('card')
        return SimpleNamespace(completed=completed)
    monkeypatch.setattr(enter, 'navigate_to_card', navigate)
    action = load_settings(ROOT / 'config.example.json').tasks['secret_realm'][0]
    assert enter.enter_secret_realm(object(), action) is not completed
    assert seen == ['home', 'reward', 'card']


@pytest.mark.parametrize('method', ['ninja_challenge', 'unsupported', None])
def test_unsupported_secret_entry_stops_before_navigation(monkeypatch, method):
    from naruto_daily.common.visual import VisualError
    from naruto_daily.secret_realm import enter

    monkeypatch.setattr(enter, 'return_to_main', lambda *args, **kwargs: pytest.fail('unexpected navigation'))
    with pytest.raises(VisualError, match='不支持的秘境入口方式'):
        enter.enter_secret_realm(object(), {'method': method, 'return_to_main': {}})
