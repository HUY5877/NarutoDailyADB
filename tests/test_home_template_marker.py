import json
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from naruto_daily.common.recognition import ImageRecognition
from naruto_daily.config import ConfigError, load_settings
from naruto_daily.return_to_main import return_to_main


ROOT = Path(__file__).parents[1]


def template_marker():
    return dict(name='主界面标记', template='assets/home_marker.png',
                alternate_templates=['assets/home_marker_alternate.png'],
                left=1700, top=400, right=1920, bottom=700, threshold=.9)


def test_alternatives_share_one_screenshot_and_return_best_failure_score():
    calls = []
    def matcher(png, path, roi, threshold):
        calls.append((png, path.name, roi, threshold))
        return None, .85 if len(calls) == 1 else .87
    result = ImageRecognition(None, matcher).match(b'same-frame', template_marker())
    assert result == (None, .87)
    assert calls == [
        (b'same-frame', 'home_marker.png', (1700, 400, 1920, 700), .9),
        (b'same-frame', 'home_marker_alternate.png', (1700, 400, 1920, 700), .9),
    ]


def test_return_to_main_accepts_alternate_marker_without_clicking_close(tmp_path, caplog):
    config = load_template_marker(tmp_path, ['assets/home_marker_alternate.png'])

    def matcher(png, path, roi, threshold):
        assert png == b'home-frame'
        assert threshold == .9
        if path.name == 'home_marker_alternate.png':
            return (1800, 500), .99
        return None, .8

    client = SimpleNamespace(screenshot=lambda: b'home-frame',
                             tap=lambda *args: pytest.fail('已在主界面时不能点击关闭'))
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        result = return_to_main(client, config, template_matcher=matcher, sleep=lambda _: None)
    assert result.clicks == 0
    assert '阈值 0.900' in caplog.text and '模板 2 种' in caplog.text


def load_template_marker(tmp_path, alternatives):
    data = json.loads((ROOT/'config.example.json').read_text(encoding='utf-8'))
    config = next(a for a in data['tasks']['login'] if a['type'] == 'return_to_main')
    config['main_page_marker'] = dict(template_marker(), alternate_templates=alternatives)
    path = tmp_path/'config.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    return next(a for a in load_settings(path).tasks['login'] if a['type'] == 'return_to_main')


@pytest.mark.parametrize('alternatives, message', [
    ('not-a-list', 'alternate_templates'),
    (['../outside.png'], '备用模板'),
    ([42], '备用模板'),
])
def test_invalid_alternative_template_configuration_is_rejected(tmp_path, alternatives, message):
    with pytest.raises(ConfigError, match=message):
        load_template_marker(tmp_path, alternatives)
