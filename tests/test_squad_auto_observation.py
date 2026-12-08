"""小队战斗识别沿用普通生成通道的三态回答。"""
from naruto_daily.llm import prompts


def test_squad_battle_state_uses_a_generation_prompt_with_three_states():
    prompt = prompts.SQUAD_BATTLE_STATE
    assert type(prompt) is str
    for state in ('auto_on', 'auto_off', 'not_in_battle'):
        assert state in prompt
