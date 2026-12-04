from copy import deepcopy

import cv2
import numpy as np
import pytest

from naruto_daily.llm.comparison.images import prepare_image
from naruto_daily.llm.prompt_jev import ChoicePrompt
from naruto_daily.llm.transport import MultimodalError


def test_choice_prompt_is_string_and_copies_local_candidates():
    candidates = {'完成': {'finished': True, 'buttons': [{'x': 10, 'y': 20}]}}
    text = ChoicePrompt('判断是否完成', candidates)
    candidates['完成']['buttons'][0]['x'] = 999
    assert isinstance(text, str) and text == '判断是否完成'
    assert text.choices['完成']['buttons'][0]['x'] == 10
    assert deepcopy(text) == text


@pytest.mark.parametrize('choices', [{}, [], {'': {}}, {'选项': []}, {123: {}}])
def test_replay_prompt_rejects_invalid_candidates(choices):
    with pytest.raises(ValueError):
        ChoicePrompt('选择', choices)


@pytest.mark.parametrize('width,height,expected', [
    (1920, 1080, (1568, 882)),
    (1080, 1920, (882, 1568)),
    (2048, 2048, (1568, 1568)),
    (1568, 882, (1568, 882)),
    (640, 360, (640, 360)),
])
def test_replay_keeps_input_below_limit_and_scales_larger_frames(width, height, expected):
    original = cv2.imencode('.png', np.zeros((height, width, 3), np.uint8))[1].tobytes()
    encoded = prepare_image(original)
    frame = cv2.imdecode(np.frombuffer(encoded, np.uint8), cv2.IMREAD_UNCHANGED)
    assert (frame.shape[1], frame.shape[0]) == expected
    if max(width, height) <= 1568:
        assert encoded == original


@pytest.mark.parametrize('image', [b'', b'invalid-png'])
def test_replay_rejects_invalid_images(image):
    with pytest.raises(MultimodalError, match='图片无法解析'):
        prepare_image(image)
