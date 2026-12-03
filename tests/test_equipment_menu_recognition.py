from unittest.mock import Mock

import pytest

from naruto_daily.common.equipment_menu import equipment_menu_is_expanded
from naruto_daily.llm.diagnostics import current_model_scene
from naruto_daily.llm.transport import MultimodalError, MultimodalRequestError


def test_equipment_menu_reads_each_supplied_frame_with_the_generation_model():
    calls = []

    def observe(image, prompt, *, timeout_seconds, refresh_image):
        assert type(prompt) is str
        assert '勾玉' in prompt and '饰品' in prompt
        assert current_model_scene() == '装备子菜单展开确认'
        assert refresh_image is retake
        calls.append((image, timeout_seconds))
        return {'expanded': image == b'opened'}

    model = Mock()
    retake = Mock(return_value=b'fresh')
    model.complete_json.side_effect = observe
    assert equipment_menu_is_expanded(b'opened', timeout_seconds=9, model=model, refresh_image=retake) is True
    assert equipment_menu_is_expanded(b'closed', timeout_seconds=5, model=model, refresh_image=retake) is False
    assert calls == [(b'opened', 9), (b'closed', 5)]


@pytest.mark.parametrize('reply', [None, {}, [], {'expanded': 1}, {'expanded': 'false'},
                                   {'expanded': None}, {'expanded': True, 'center': [15, 20]}])
def test_malformed_equipment_menu_reply_is_an_error(reply):
    model = Mock()
    model.complete_json.return_value = reply
    with pytest.raises(MultimodalError, match='装备子菜单'):
        equipment_menu_is_expanded(b'frame', timeout_seconds=5, model=model)


def test_equipment_menu_propagates_transport_failures():
    model = Mock()
    failure = MultimodalRequestError('连接失败')
    model.complete_json.side_effect = failure
    with pytest.raises(MultimodalRequestError) as caught:
        equipment_menu_is_expanded(b'frame', timeout_seconds=5, model=model)
    assert caught.value is failure
    assert model.complete_json.call_count == 1
