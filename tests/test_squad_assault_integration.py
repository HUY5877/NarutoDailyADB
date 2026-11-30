"""Replay the supplied game screenshots through the real CV handler."""
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from naruto_daily.squad_assault import handle_squad_assault


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


@pytest.mark.parametrize("initially_checked", [False, True])
@pytest.mark.parametrize("with_dialog", [False, True])
@pytest.mark.parametrize("limit_fixture", ["squad_assault_limit", "squad_assault_limit_unannotated"])
def test_real_frames_repeat_matches_until_limit_without_clicking_paid_option(
    initially_checked, with_dialog, limit_fixture,
):
    config = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
    action = next(a for a in config["tasks"]["squad_assault"]
                  if a["type"] == "handle_squad_assault")
    names = (["squad_assault_ready_checked"] * 2 if initially_checked else [])
    # The first match can leave its old ready frame visible briefly.
    names += ["squad_assault_ready_unchecked"] * 2
    if with_dialog:
        names += ["squad_assault_quadruple_dialog"] * 2
    names += ["squad_assault_battle_auto_on", "squad_assault_ready_unchecked",
              "squad_assault_battle_auto_on", limit_fixture, limit_fixture]
    frames = iter((name, (FIXTURES / (name + ".png")).read_bytes()) for name in names)
    taps, waits = [], []

    class Replay:
        current = None

        def screenshot(self):
            self.current, image = next(frames)
            return image

        def tap(self, x, y):
            taps.append((self.current, x, y))

    result = handle_squad_assault(Replay(), action, asset_root=ROOT, sleep=waits.append)
    assert result.matches == 2
    assert result.continues == int(with_dialog)
    assert result.quadruple_disabled is initially_checked
    assert sum(seconds == 5 for seconds in waits) >= 3

    for frame, x, y in taps:
        if frame == "squad_assault_ready_checked":
            assert 715 <= x <= 805 and 975 <= y <= 1050
        elif frame == "squad_assault_quadruple_dialog":
            # Only the left continue button; never the right paid-confirm button.
            assert 650 <= x <= 930 and 560 <= y <= 700
        else:
            assert frame == "squad_assault_ready_unchecked"
            assert 1640 <= x <= 1870 and 780 <= y <= 1040
    assert len(taps) == 2 + int(initially_checked) + int(with_dialog)


def test_obscured_and_unchanged_ready_pages_end_without_a_second_match():
    from naruto_daily.common.visual import find_template_in_png

    config = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
    action = next(a for a in config["tasks"]["squad_assault"]
                  if a["type"] == "handle_squad_assault")
    ready = (FIXTURES / "squad_assault_ready_unchecked.png").read_bytes()
    image = cv2.imdecode(np.frombuffer(ready, np.uint8), cv2.IMREAD_COLOR)
    target = action["ready_marker"]
    image[target["top"]:target["bottom"], target["left"]:target["right"]] = 0
    obscured = cv2.imencode(".png", image)[1].tobytes()
    for key in ("ready_marker", "match_button", "quadruple_unchecked"):
        target = action[key]
        roi = tuple(target[edge] for edge in ("left", "top", "right", "bottom"))
        center, score = find_template_in_png(obscured, ROOT / target["template"], roi, target["threshold"])
        if key == "ready_marker":
            assert center is None
        else:
            assert center is not None and score > .99

    frames = [ready, obscured, ready]
    taps = []

    class Replay:
        number = 0

        def screenshot(self):
            assert self.number < len(frames), "two unproductive rounds should end the run"
            frame = frames[self.number]
            self.number += 1
            return frame

        def tap(self, x, y):
            taps.append((self.number, x, y))

    device = Replay()
    result = handle_squad_assault(device, action, asset_root=ROOT, sleep=lambda _: None)
    assert result.matches == 1 and result.continues == 0
    assert device.number == 3
    assert len(taps) == 1 and taps[0][0] == 1


@pytest.mark.parametrize("keep_controls", [False, True], ids=["exhausted-page", "exhausted-count-with-controls"])
def test_already_exhausted_reward_count_ends_after_two_observations_without_clicking(keep_controls):
    config = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
    action = next(a for a in config["tasks"]["squad_assault"]
                  if a["type"] == "handle_squad_assault")
    frame = (FIXTURES / "squad_assault_limit_unannotated.png").read_bytes()
    if keep_controls:
        # Replay the real 0/2 digits with an otherwise actionable ready page.
        ready_data = (FIXTURES / "squad_assault_ready_unchecked.png").read_bytes()
        ready = cv2.imdecode(np.frombuffer(ready_data, np.uint8), cv2.IMREAD_COLOR)
        exhausted = cv2.imdecode(np.frombuffer(frame, np.uint8), cv2.IMREAD_COLOR)
        ready[930:980, 1080:1180] = exhausted[930:980, 1080:1180]
        frame = cv2.imencode(".png", ready)[1].tobytes()
    taps = []

    class Replay:
        screenshots = 0

        def screenshot(self):
            self.screenshots += 1
            assert self.screenshots <= 2, "the exhausted page should end the run after two observations"
            return frame

        def tap(self, x, y):
            taps.append((x, y))

    device = Replay()
    result = handle_squad_assault(device, action, asset_root=ROOT, sleep=lambda _: None)
    assert result.matches == 0 and result.continues == 0
    assert device.screenshots == 2
    assert taps == []


@pytest.mark.parametrize('auto_on_before_click', [False, True])
def test_user_battle_frames_recheck_auto_state_before_click_then_return_to_limit(auto_on_before_click):
    from naruto_daily.multimodal.prompt_jev import SQUAD_AUTO_BATTLE

    config = json.loads((ROOT / 'config.example.json').read_text(encoding='utf-8'))
    action = next(a for a in config['tasks']['squad_assault'] if a['type'] == 'handle_squad_assault')
    names = ['squad_assault_ready_unchecked', 'squad_assault_battle_auto_off']
    if not auto_on_before_click:
        names.append('squad_assault_battle_auto_off')
    names += ['squad_assault_battle_auto_on', 'squad_assault_limit_unannotated',
              'squad_assault_limit_unannotated']
    frames = iter(names)
    taps = []

    class Replay:
        current = None
        screenshots = 0

        def screenshot(self):
            self.screenshots += 1
            self.current = next(frames)
            return (FIXTURES / (self.current + '.png')).read_bytes()

        def tap(self, x, y):
            taps.append((self.current, x, y))

    class Model:
        def __init__(self):
            self.calls = []

        def complete_json(self, png, prompt, *, timeout_seconds):
            self.calls.append((png, prompt, timeout_seconds))
            return {'page': 'battle', 'can_enable_auto': True}

    device = Replay()
    model = Model()
    summary = handle_squad_assault(device, action, asset_root=ROOT, sleep=lambda _: None, model=model)
    assert summary.matches == 1 and summary.continues == 0
    assert device.screenshots == len(names)
    assert len(model.calls) == 1
    assert model.calls[0][0] == (FIXTURES / 'squad_assault_battle_auto_off.png').read_bytes()
    assert model.calls[0][1] == SQUAD_AUTO_BATTLE
    assert 0 < model.calls[0][2] <= 30
    assert taps[0][0] == 'squad_assault_ready_unchecked'
    if auto_on_before_click:
        assert len(taps) == 1
    else:
        assert len(taps) == 2
        assert taps[1] == ('squad_assault_battle_auto_off', 45, 330)


@pytest.mark.parametrize('observation,answer,confirmation', [
    ('main_rewards_right_hud', {'page': 'other', 'can_enable_auto': False}, None),
    ('squad_assault_battle_auto_off', {'page': 'battle', 'can_enable_auto': True},
     'main_rewards_right_hud'),
])
def test_real_home_frame_never_receives_auto_click_before_or_after_model(
    observation, answer, confirmation,
):
    config = json.loads((ROOT / 'config.example.json').read_text(encoding='utf-8'))
    action = next(a for a in config['tasks']['squad_assault'] if a['type'] == 'handle_squad_assault')
    names = ['squad_assault_ready_unchecked', observation]
    if confirmation is not None:
        names.append(confirmation)
        names.append('squad_assault_limit_unannotated')
    names.append('squad_assault_limit_unannotated')
    frames = iter(names)
    taps = []

    class Replay:
        current = None
        screenshots = 0

        def screenshot(self):
            self.screenshots += 1
            self.current = next(frames)
            return (FIXTURES / (self.current + '.png')).read_bytes()

        def tap(self, x, y):
            taps.append((self.current, x, y))

    class Model:
        calls = 0

        def complete_json(self, png, prompt, *, timeout_seconds):
            self.calls += 1
            assert png == (FIXTURES / (observation + '.png')).read_bytes()
            return answer

    device, model = Replay(), Model()
    summary = handle_squad_assault(device, action, asset_root=ROOT, sleep=lambda _: None, model=model)
    assert summary.matches == 1 and summary.continues == 0
    assert device.screenshots == len(names)
    assert model.calls == 1
    assert len(taps) == 1
    frame, x, y = taps[0]
    assert frame == 'squad_assault_ready_unchecked'
    assert 1640 <= x <= 1870 and 780 <= y <= 1040
