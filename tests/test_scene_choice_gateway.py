"""正式任务的选择题、坐标题均通过普通多模态网关。"""
import io
import json

import pytest

from naruto_daily.llm import prompts
from naruto_daily.llm import scene_choices as scenes
from naruto_daily.llm.client import MultimodalClient, MultimodalError


def completion(result):
    return io.BytesIO(json.dumps({'choices': [{
        'finish_reason': 'stop', 'message': {'content': json.dumps(result, ensure_ascii=False)},
    }]}).encode())


@pytest.mark.parametrize('prompt', [
    scenes.main_screen_prompt('home'), scenes.TAKEOUT_PROMPT, scenes.EQUIPMENT_MATERIAL_ENTRY,
    scenes.EQUIPMENT_MATERIAL, scenes.EQUIPMENT_PAGE, scenes.EQUIPMENT_ADVANCE,
    scenes.BATTLE_COMPLETION, scenes.SECRET_RESULT_FALLBACK, scenes.ABUNDANCE_AFTER_BATTLE,
])
def test_scene_choices_use_generation_gateway(prompt, configured_environment):
    selected = next(iter(prompt.choices))

    def open_request(request, timeout):
        assert request.full_url.endswith('/chat/completions')
        assert request.get_header('Authorization') == 'Bearer test-secret'
        payload = json.loads(request.data)
        text, image = payload['messages'][0]['content']
        assert payload['response_format'] == {'type': 'json_object'}
        assert str(prompt) in text['text']
        assert prompt.guidance in text['text']
        assert all(label in text['text'] for label in prompt.choices)
        assert image['image_url']['url'] == 'data:image/png;base64,cG5n'
        return completion({'choice': selected})

    model = MultimodalClient({'timeout_seconds': 10}, open_request=open_request)
    result = model.complete_json(b'png', prompt)
    assert result == prompt.choices[selected] and result is not prompt.choices[selected]
    assert configured_environment.value == 1


@pytest.mark.parametrize('invalid', [
    {}, {'choice': ['仍可领取']}, {'choice': '随意猜测'}, {'page': 'takeout', 'can_claim': True},
])
def test_invalid_choice_never_authorizes_action(invalid, configured_environment):
    model = MultimodalClient({'timeout_seconds': 10}, open_request=lambda *a, **kw: completion(invalid))
    with pytest.raises(MultimodalError, match='候选'):
        model.complete_json(b'png', scenes.TAKEOUT_PROMPT)


def test_malformed_gateway_choice_uses_recognition_error(configured_environment):
    model = MultimodalClient({'timeout_seconds': 10},
                             open_request=lambda *a, **kw: io.BytesIO(b'{"choices":[null]}'))
    with pytest.raises(MultimodalError):
        model.complete_json(b'png', scenes.BATTLE_COMPLETION)


def test_takeout_llm_choices_drive_repeated_six_click_rounds(configured_environment):
    from naruto_daily.ichiraku import handle_ichiraku_takeout

    answers = iter(('仍可领取', '奖励弹层', '仍可领取', '已无可领取'))
    observations = []

    class Device:
        def __init__(self):
            self.taps = []

        def screenshot(self):
            observations.append(tuple(self.taps))
            return b'png'

        def tap(self, x, y):
            self.taps.append((x, y))

    def open_request(request, timeout):
        assert request.full_url.endswith('/chat/completions')
        return completion({'choice': next(answers)})

    device = Device()
    model = MultimodalClient({'timeout_seconds': 10}, open_request=open_request)
    handle_ichiraku_takeout(
        device, {'timeout_seconds': 30, 'post_click_wait_seconds': 0, 'multimodal': {'max_calls': 2}},
        model=model, sleep=lambda _: None,
    )
    points = [(450, 520), (550, 520), (880, 520), (1100, 520), (1310, 520), (1650, 520)]
    close = [(1550, 740)]
    assert device.taps == points * 2 + close + points
    assert observations == [tuple(points), tuple(points * 2),
                            tuple(points * 2 + close), tuple(points * 2 + close + points)]
    assert configured_environment.value == 4


@pytest.mark.parametrize(('prompt', 'expected'), [
    ('识别实际按钮中心坐标', {'center': [100, 200]}),
    (prompts.SQUAD_BATTLE_STATE, {'state': 'auto_off'}),
])
def test_freeform_generation_uses_original_prompt(prompt, expected, configured_environment):
    def open_request(request, timeout):
        assert request.full_url.endswith('/chat/completions')
        text, image = json.loads(request.data)['messages'][0]['content']
        assert text['text'] == prompt and image['type'] == 'image_url'
        return completion(expected)

    model = MultimodalClient({'timeout_seconds': 10}, open_request=open_request)
    assert model.complete_json(b'png', prompt) == expected
    assert configured_environment.value == 1


def test_legacy_jev_key_is_redacted_from_task_and_diagnostic_logs(monkeypatch):
    from naruto_daily.login_service.log_events import model_log_secrets, sanitize_log_message
    monkeypatch.setenv('JEV_API_KEY', 'jev-private-without-key-prefix')
    message = sanitize_log_message('失败 jev-private-without-key-prefix', secrets=model_log_secrets())
    assert 'jev-private' not in message and '[REDACTED]' in message
