import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from naruto_daily import runner
from naruto_daily.common.visual import TemplateConfigurationError, VisualError, _load_template
from naruto_daily.login import return_event


ROOT = Path(__file__).resolve().parents[1]
POINTS = {
    'welcome': (997, 990),
    'claim': (960, 804),
    'first_ninja': (544, 769),
    'confirm': (969, 984),
}


def return_action():
    config = json.loads((ROOT / 'config.example.json').read_text(encoding='utf-8'))
    return next(action for action in config['tasks']['login'] if action['type'] == 'handle_login_return')


def selection_frames():
    template = _load_template(ROOT / 'assets/login_return_selected.png')
    height, width = template.shape[:2]
    tick = template[:, :, 3] > 0
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    # A solid green portrait region must not be mistaken for a tick.
    frame[730:798, 510:590] = (25, 210, 25)
    unselected = cv2.imencode('.png', frame)[1].tobytes()
    frame[730:798, 510:590] = (42, 63, 147)
    frame[743:743 + height, 525:525 + width][tick] = (65, 210, 32)
    selected = cv2.imencode('.png', frame)[1].tobytes()
    return {'choose': unselected, 'selected': selected}


class Replay:
    def __init__(self, monkeypatch, *, stage='welcome', selection_works=True, confirm_works=True):
        self.stage = stage
        self.selection_works = selection_works
        self.confirm_works = confirm_works
        self.events = []
        self.taps = []
        self.frames = selection_frames()
        self.stages = {png: name for name, png in self.frames.items()}
        monkeypatch.setattr(runner, 'cleanup_popups', lambda *a, **kw: self.events.append('cleanup'))
        monkeypatch.setattr(runner, 'return_to_main', lambda *a, **kw: self.events.append('main'))

    def screenshot(self):
        self.events.append(('screen', self.stage))
        return self.frames.get(self.stage, self.stage.encode())

    def match(self, png, path, roi, threshold):
        frame = self.stages[png] if png in self.stages else png.decode()
        target = Path(path).stem.removeprefix('login_return_')
        self.events.append(('match', frame, target))
        if target == frame and target in ('welcome', 'claim'):
            return POINTS[target], .99
        if target == 'confirm' and frame in ('choose', 'selected'):
            return POINTS[target], .99
        return None, .1

    def tap(self, *point):
        self.taps.append(point)
        self.events.append(('tap', point))
        if self.stage == 'welcome' and point == POINTS['welcome']:
            self.stage = 'claim'
        elif self.stage == 'claim' and point == POINTS['claim']:
            self.stage = 'choose'
        elif self.stage == 'choose' and point == POINTS['first_ninja'] and self.selection_works:
            self.stage = 'selected'
        elif self.stage == 'selected' and point == POINTS['confirm'] and self.confirm_works:
            self.stage = 'done'

    def run(self, action=None):
        return runner.ActionRunner(self, template_matcher=self.match, asset_root=ROOT, sleep=lambda _: None).run([
            {'type': 'popup_cleanup'}, action or return_action(), {'type': 'return_to_main'},
        ])


def test_absent_welcome_keeps_normal_login_handoff(monkeypatch):
    replay = Replay(monkeypatch, stage='home')
    replay.run()

    assert replay.taps == []
    assert replay.events == ['cleanup', ('screen', 'home'), ('match', 'home', 'welcome'),
                             ('screen', 'home'), ('match', 'home', 'welcome'), 'main']


def test_login_return_confirms_first_ninja_before_handing_off_close(monkeypatch):
    replay = Replay(monkeypatch)
    replay.run()

    assert replay.taps == list(POINTS.values())
    assert replay.events.index(('match', 'selected', 'confirm')) < replay.events.index(('tap', POINTS['confirm']))
    assert replay.events[-1] == 'main'


def test_login_return_never_confirms_an_unselected_ninja(monkeypatch):
    replay = Replay(monkeypatch, selection_works=False)
    with pytest.raises(VisualError, match='选中'):
        replay.run()

    assert replay.taps == [POINTS['welcome'], POINTS['claim'], POINTS['first_ninja']]
    assert 'main' not in replay.events


def test_login_return_does_not_hand_the_selection_screen_to_generic_close(monkeypatch):
    replay = Replay(monkeypatch, confirm_works=False)
    with pytest.raises(VisualError, match='确认选择'):
        replay.run()

    assert replay.taps == list(POINTS.values())
    assert 'main' not in replay.events


def test_selected_region_smaller_than_tick_cannot_confirm(monkeypatch):
    action = return_action()
    action['selected'].update(right=540, bottom=764)
    replay = Replay(monkeypatch)
    with pytest.raises(TemplateConfigurationError, match='小于'):
        replay.run(action)

    assert replay.taps == [POINTS['welcome'], POINTS['claim']]


def test_fully_opaque_selected_template_cannot_confirm(monkeypatch):
    monkeypatch.setattr(return_event, '_load_template', lambda path: np.full((41, 46, 4), 255, dtype=np.uint8))
    replay = Replay(monkeypatch)
    with pytest.raises(TemplateConfigurationError, match='绿色勾'):
        replay.run()

    assert replay.taps == []
