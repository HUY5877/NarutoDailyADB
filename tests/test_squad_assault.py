import asyncio
import json
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import pytest

from naruto_daily.common.execution import DailyDeadlineExceeded, execution_scope
from naruto_daily.common.recognition import ImageRecognition
from naruto_daily.common.visual import TemplateConfigurationError, VisualError, find_template_in_png
from naruto_daily.multimodal.transport import MultimodalError
from naruto_daily.squad_assault import SquadAssaultSummary, handle_squad_assault
from naruto_daily.squad_assault import handler as squad_handler
from naruto_daily.squad_assault.handler import _ready_state


POINTS = {
    "ready_marker": (26, 18), "match_button": (100, 70),
    "quadruple_checked": (50, 60), "quadruple_unchecked": (50, 60),
    "dialog_marker": (70, 20), "continue_button": (80, 45), "limit_marker": (75, 60),
    "auto_battle_marker": (75, 15),
}
READY = {"ready_marker", "match_button", "quadruple_unchecked"}
CHECKED = {"ready_marker", "match_button", "quadruple_checked"}
CAP = READY | {"limit_marker"}
BATTLE_ON = {"auto_battle_marker"}
AUTO_ALLOWED = {"page": "battle", "can_enable_auto": True}


class AutoBattleModel:
    def __init__(self, results=(), *, on_call=None):
        self.results = iter(results)
        self.on_call = on_call
        self.calls = []

    def complete_json(self, png, prompt, *, timeout_seconds):
        self.calls.append((png, prompt, timeout_seconds))
        if self.on_call is not None:
            self.on_call()
        result = next(self.results, {"page": "unknown", "can_enable_auto": False})
        if isinstance(result, BaseException):
            raise result
        return result


@pytest.fixture(autouse=True)
def offline_auto_battle_model(monkeypatch):
    monkeypatch.setattr(squad_handler, "MultimodalClient",
                        lambda *args, **kwargs: AutoBattleModel(), raising=False)


@dataclass
class Scene:
    visible: set
    brightness: float = 1


class SceneClient:
    def __init__(self, scenes, template):
        self.scenes = [item if isinstance(item, Scene) else Scene(item) for item in scenes]
        self.template = template
        self.screenshot_count = 0
        self.taps = []
        self.probes = []
        self.current = None
        self.before_screenshot = lambda: None
        self.after_probe = lambda name: None

    def screenshot(self):
        self.before_screenshot()
        self.current = self.scenes[min(self.screenshot_count, len(self.scenes) - 1)]
        self.screenshot_count += 1
        image = np.zeros((96, 128, 3), dtype=np.uint8)
        if "ready_marker" in self.current.visible:
            image[10:26, 10:42] = (self.template * self.current.brightness).astype(np.uint8)
        return cv2.imencode(".png", image)[1].tobytes()

    def tap(self, x, y):
        self.taps.append((x, y))

    def matcher(self, png, path, roi, threshold):
        assert png.startswith(b"\x89PNG")
        assert roi == (0, 0, 128, 96)
        assert threshold == .9
        key = path.stem
        self.probes.append((self.screenshot_count, key))
        self.after_probe(key)
        return (POINTS[key], .99) if key in self.current.visible else (None, .2)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    template = np.random.default_rng(4).integers(90, 245, (16, 32, 3), dtype=np.uint8)
    cv2.imwrite(str(tmp_path / "ready_marker.png"), template)
    action = {"type": "handle_squad_assault", "timeout_seconds": 60, "poll_seconds": 5,
              "post_click_wait_seconds": 1}
    for key in POINTS:
        action[key] = dict(name=key, template=f"{key}.png", left=0, top=0, right=128, bottom=96, threshold=.9)
    monkeypatch.setattr(squad_handler, 'AUTO_BATTLE_MARKER', action['auto_battle_marker'], raising=False)

    def run(scenes, *, changes=None, model=None):
        client = SceneClient(scenes, template)
        waits = []
        selected = {**action, **(changes or {})}
        summary = handle_squad_assault(client, selected, template_matcher=client.matcher,
                                      asset_root=tmp_path, sleep=waits.append,
                                      model=model or AutoBattleModel())
        return client, waits, summary

    return tmp_path, template, action, run


def test_first_round_is_do_while_even_if_initial_limit_is_visible(setup):
    _, _, _, run = setup
    client, waits, summary = run([CAP, BATTLE_ON, CAP])
    assert summary == SquadAssaultSummary(matches=1, continues=0, quadruple_disabled=False)
    assert client.taps == [POINTS["match_button"]]
    assert [number for number, key in client.probes if key == "limit_marker"] == [3]
    assert waits == [1, 5]


def test_checked_is_clicked_once_and_only_explicit_unchecked_allows_matching(setup):
    _, _, _, run = setup
    unknown = {"ready_marker", "match_button"}
    client, waits, summary = run([CHECKED, CHECKED, unknown, READY, BATTLE_ON, CAP])
    assert client.taps == [POINTS["quadruple_checked"], POINTS["match_button"]]
    assert summary.quadruple_disabled is True
    assert waits == [1, 5, 5, 1, 5]


def test_optional_dialog_only_continues_once_and_does_not_count_as_departure(setup):
    _, _, _, run = setup
    dialog = Scene(CAP | {"dialog_marker", "continue_button"}, .45)
    dimmed_without_dialog_marker = Scene(CAP, .45)
    client, _, summary = run([READY, dialog, dialog, dimmed_without_dialog_marker, CAP, BATTLE_ON, CAP])
    assert summary.matches == 1 and summary.continues == 1
    assert client.taps == [POINTS["match_button"], POINTS["continue_button"]]
    assert client.screenshot_count == 7
    assert [number for number, key in client.probes if key == "limit_marker"] == [7]


def test_no_dialog_polls_battle_every_five_seconds_and_repeats_until_limit(setup):
    _, _, _, run = setup
    client, waits, summary = run([READY, BATTLE_ON, BATTLE_ON, READY, BATTLE_ON, CAP])
    assert summary == SquadAssaultSummary(matches=2, continues=0, quadruple_disabled=False)
    assert client.taps == [POINTS["match_button"]] * 2
    assert waits == [1, 5, 5, 1, 5]


def test_still_ready_after_match_does_not_match_or_check_limit_again(setup):
    _, _, _, run = setup
    client, waits, summary = run([READY, CAP, CAP, BATTLE_ON, CAP])
    assert summary.matches == 1
    assert client.taps == [POINTS["match_button"]]
    assert waits == [1, 5, 5, 5]
    assert [number for number, key in client.probes if key == "limit_marker"] == [5]


@pytest.mark.parametrize("remaining_control", ["match_button", "quadruple_checked", "quadruple_unchecked"])
def test_missing_title_with_remaining_preparation_control_does_not_count_as_departure(setup, remaining_control):
    _, _, _, run = setup
    client, _, summary = run([READY, {remaining_control}, READY, BATTLE_ON, CAP])
    assert summary.matches == 1
    assert client.taps == [POINTS["match_button"]]
    assert [number for number, key in client.probes if key == "limit_marker"] == [5]


def test_return_page_with_unknown_checkbox_keeps_observing_limit(setup):
    _, _, _, run = setup
    unknown = {"ready_marker", "match_button"}
    client, _, summary = run([READY, BATTLE_ON, unknown, CAP])
    assert summary.matches == 1 and client.screenshot_count == 4
    assert client.taps == [POINTS["match_button"]]


@pytest.mark.parametrize("visible", [set(), READY | {"quadruple_checked"}])
def test_unknown_or_conflicting_checkbox_never_counts_as_off(setup, visible):
    root, template, action, _ = setup
    client = SceneClient([visible | {"ready_marker", "match_button", "limit_marker"}], template)
    with pytest.raises(VisualError, match="超时"):
        handle_squad_assault(client, {**action, "timeout_seconds": 10},
                             template_matcher=client.matcher, asset_root=root, sleep=lambda _: None)
    assert client.taps == []


@pytest.mark.parametrize("last", [CHECKED, {"ready_marker", "match_button"}])
def test_unconfirmed_checkbox_toggle_is_not_retried_and_cannot_match(setup, last):
    root, template, action, _ = setup
    client = SceneClient([CHECKED, last], template)
    with pytest.raises(VisualError, match="超时"):
        handle_squad_assault(client, {**action, "timeout_seconds": 10},
                             template_matcher=client.matcher, asset_root=root, sleep=lambda _: None)
    assert client.taps == [POINTS["quadruple_checked"]]


def test_dialog_without_continue_never_clicks_dimmed_match_button(setup):
    root, template, action, _ = setup
    client = SceneClient([READY, Scene(CAP | {"dialog_marker"}, .45)], template)
    with pytest.raises(VisualError, match="超时"):
        handle_squad_assault(client, {**action, "timeout_seconds": 10},
                             template_matcher=client.matcher, asset_root=root, sleep=lambda _: None)
    assert client.taps == [POINTS["match_button"]]
    assert not any(key == "limit_marker" for _, key in client.probes)


def test_shared_deadline_clips_wait_and_prevents_further_input(setup):
    root, template, action, _ = setup
    now = [0.0]
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        now[0] += seconds

    client = SceneClient([READY, BATTLE_ON], template)
    with pytest.raises(DailyDeadlineExceeded), execution_scope(4, clock=lambda: now[0], sleep=sleep):
        handle_squad_assault(client, action, template_matcher=client.matcher, asset_root=root)
    assert client.taps == [POINTS["match_button"]]
    assert now == [4] and waits == [1, 3]


def test_shared_budget_is_not_restarted_or_cut_short_by_legacy_stage_timeout(setup):
    root, template, action, _ = setup
    now = [0.0]
    client = SceneClient([READY, BATTLE_ON, CAP], template)
    with execution_scope(8, clock=lambda: now[0], sleep=lambda seconds: now.__setitem__(0, now[0] + seconds)):
        summary = handle_squad_assault(client, {**action, "timeout_seconds": 1},
                                      template_matcher=client.matcher, asset_root=root)
    assert summary.matches == 1 and now == [6]


def test_deadline_after_template_work_rejects_late_match_before_click(setup):
    root, template, action, _ = setup
    now = [0.0]
    client = SceneClient([READY], template)

    def after_probe(key):
        if key == "match_button":
            now[0] = 4

    client.after_probe = after_probe
    with pytest.raises(DailyDeadlineExceeded), execution_scope(4, clock=lambda: now[0]):
        handle_squad_assault(client, action, template_matcher=client.matcher, asset_root=root)
    assert client.taps == []


def test_standalone_timeout_counts_screenshot_wall_time(setup, monkeypatch):
    import naruto_daily.squad_assault.handler as handler
    root, template, action, _ = setup
    now = [0.0]
    monkeypatch.setattr(handler.time, "monotonic", lambda: now[0])
    client = SceneClient([READY], template)
    client.before_screenshot = lambda: now.__setitem__(0, 61)
    with pytest.raises(VisualError, match="超时"):
        handle_squad_assault(client, action, template_matcher=client.matcher, asset_root=root, sleep=lambda _: None)
    assert client.taps == []


def test_cancellation_propagates_without_further_input(setup):
    root, template, action, _ = setup
    client = SceneClient([READY], template)

    def before_screenshot():
        if client.screenshot_count:
            raise asyncio.CancelledError()

    client.before_screenshot = before_screenshot
    with pytest.raises(asyncio.CancelledError):
        handle_squad_assault(client, action, template_matcher=client.matcher, asset_root=root, sleep=lambda _: None)
    assert client.taps == [POINTS["match_button"]]


def test_invalid_png_or_incomplete_ready_patch_is_rejected(setup):
    root, template, action, _ = setup
    client = SceneClient([READY], template)
    client.current = Scene(READY)
    images = ImageRecognition(client, lambda *args: (POINTS["ready_marker"], .99), root)
    with pytest.raises(VisualError, match="截图"):
        _ready_state(images, b"not-png", action["ready_marker"], {})
    png = client.screenshot()
    images.matcher = lambda *args: ((0, 0), .99)
    with pytest.raises(VisualError, match="裁剪不完整"):
        _ready_state(images, png, action["ready_marker"], {})


def test_targets_cannot_invoke_models(setup):
    root, template, action, _ = setup
    action["ready_marker"]["main_menu"] = {}
    client = SceneClient([READY], template)
    with pytest.raises(TemplateConfigurationError, match="CV 模板"):
        handle_squad_assault(client, action, template_matcher=client.matcher, asset_root=root)
    assert client.screenshot_count == 0


def real_action():
    root = Path(__file__).resolve().parents[1]
    config = json.loads((root / "config.example.json").read_text(encoding="utf-8"))
    return next(action for action in config["tasks"]["squad_assault"]
                if action["type"] == "handle_squad_assault")


def test_real_dialog_background_correlates_but_brightness_rejects_ready():
    root = Path(__file__).resolve().parents[1]
    target = real_action()["ready_marker"]
    png = (root / "tests/fixtures/squad_assault_quadruple_dialog.png").read_bytes()
    roi = tuple(target[key] for key in ("left", "top", "right", "bottom"))
    center, score = find_template_in_png(png, root / target["template"], roi, .9)
    assert center is not None and score > .95
    images = ImageRecognition(None, asset_root=root)
    assert _ready_state(images, png, target, {}) == "dimmed"
    ready = (root / "tests/fixtures/squad_assault_ready_unchecked.png").read_bytes()
    assert _ready_state(images, ready, target, {}) == "ready"


@pytest.mark.parametrize("sweep_first", [False, True], ids=["match-then-sweep", "sweep-then-match"])
def test_each_round_recognizes_match_or_sweep_and_continues_once(sweep_first):
    root = Path(__file__).resolve().parents[1]
    fixtures = root / "tests/fixtures"
    match = (fixtures / "squad_assault_ready_unchecked.png").read_bytes()
    sweep_page = cv2.imdecode(np.frombuffer(match, np.uint8), cv2.IMREAD_COLOR)
    sweep_button = cv2.imdecode(np.frombuffer((root / "assets/squad_assault_sweep.png").read_bytes(),
                                              np.uint8), cv2.IMREAD_COLOR)
    height, width = sweep_button.shape[:2]
    sweep_page[740:1080, 1550:1920] = 0
    sweep_page[755:755 + height, 1565:1565 + width] = sweep_button
    sweep = cv2.imencode(".png", sweep_page)[1].tobytes()
    sweep_center = (1565 + width // 2, 755 + height // 2)
    first, second = (sweep, match) if sweep_first else (match, sweep)
    buttons = [sweep_center, (1753, 926)] if sweep_first else [(1753, 926), sweep_center]
    dialog = (fixtures / "squad_assault_quadruple_dialog.png").read_bytes()
    black = cv2.imencode(".png", np.zeros((1080, 1920, 3), np.uint8))[1].tobytes()
    frames = iter([
        first, (fixtures / "squad_assault_battle_auto_on.png").read_bytes(),
        second, second, dialog, dialog, black, (fixtures / "squad_assault_limit.png").read_bytes(),
    ])

    class Client:
        taps = []

        def screenshot(self):
            return next(frames)

        def tap(self, x, y):
            self.taps.append((x, y))

    client = Client()
    summary = handle_squad_assault(client, real_action(), asset_root=root, sleep=lambda _: None)
    assert client.taps == [*buttons, (792, 617)]
    assert summary == SquadAssaultSummary(2, 1, False)


def test_missing_auto_text_without_positive_battle_confirmation_never_clicks(setup):
    _, _, _, run = setup
    client, waits, summary = run([READY, set(), set(), BATTLE_ON, CAP])
    assert summary == SquadAssaultSummary(matches=1, continues=0, quadruple_disabled=False)
    assert client.taps == [POINTS['match_button']]
    assert client.screenshot_count == 5
    assert waits == [1, 5, 5, 5]
    assert [number for number, key in client.probes if key == 'auto_battle_marker'] == [2, 3, 4]


def test_explicit_battle_confirmation_and_unchanged_new_frame_allow_auto_click(setup, monkeypatch):
    from naruto_daily.multimodal import prompt_jev

    _, _, _, run = setup
    checked_frames = []
    monkeypatch.setattr(squad_handler, "_auto_button_unchanged",
                        lambda before, after: checked_frames.append((before, after)) or True,
                        raising=False)
    model = AutoBattleModel([AUTO_ALLOWED])
    client, _, summary = run([READY, set(), set(), BATTLE_ON, CAP], model=model)
    assert summary.matches == 1
    assert client.taps == [POINTS["match_button"], squad_handler.AUTO_BATTLE_POINT]
    assert client.screenshot_count == 5
    assert len(model.calls) == len(checked_frames) == 1
    assert model.calls[0][1] == prompt_jev.SQUAD_AUTO_BATTLE
    assert 0 < model.calls[0][2] <= 30


@pytest.mark.parametrize("result", [
    {"page": "home", "can_enable_auto": True},
    {"page": "friends", "can_enable_auto": True},
    {"page": "unknown", "can_enable_auto": False},
    {"page": "battle"},
    {"can_enable_auto": True},
    {"page": "battle", "can_enable_auto": "true"},
    {"page": "battle", "can_enable_auto": 1},
    {"page": "battle", "can_enable_auto": False},
    None,
    "battle",
])
def test_unconfirmed_page_or_non_boolean_permission_never_clicks_auto(setup, result):
    _, _, _, run = setup
    model = AutoBattleModel([result])
    client, _, summary = run([READY, set(), CAP], model=model)
    assert summary.matches == 1
    assert client.taps == [POINTS["match_button"]]
    assert client.screenshot_count == 3
    assert len(model.calls) == 1


def test_model_exception_retries_on_new_screenshot_before_any_auto_click(setup, monkeypatch):
    root, template, action, _ = setup
    monkeypatch.setattr(squad_handler, "_auto_button_unchanged", lambda *_: True, raising=False)
    client = SceneClient([READY, set(), set(), set(), BATTLE_ON, CAP], template)
    observed_frames = []
    observed_taps = []
    model = AutoBattleModel([MultimodalError("temporary model failure"), AUTO_ALLOWED],
                            on_call=lambda: (observed_frames.append(client.screenshot_count),
                                             observed_taps.append(list(client.taps))))
    summary = handle_squad_assault(client, action, template_matcher=client.matcher,
                                  asset_root=root, sleep=lambda _: None, model=model)
    assert summary.matches == 1
    assert observed_frames == [2, 3]
    assert observed_taps == [[POINTS["match_button"]]] * 2
    assert client.taps == [POINTS["match_button"], squad_handler.AUTO_BATTLE_POINT]


def test_positive_battle_permission_is_not_cached_for_later_auto_clicks(setup, monkeypatch):
    root, template, action, _ = setup
    monkeypatch.setattr(squad_handler, "_auto_button_unchanged", lambda *_: True, raising=False)
    client = SceneClient([READY, set(), set(), set(), BATTLE_ON, CAP], template)
    observed_frames = []
    model = AutoBattleModel([AUTO_ALLOWED, {"page": "home", "can_enable_auto": False}],
                            on_call=lambda: observed_frames.append(client.screenshot_count))
    summary = handle_squad_assault(client, action, template_matcher=client.matcher,
                                  asset_root=root, sleep=lambda _: None, model=model)
    assert summary.matches == 1
    assert observed_frames == [2, 4]
    assert client.taps == [POINTS["match_button"], squad_handler.AUTO_BATTLE_POINT]


def test_shared_deadline_expiring_during_model_discards_positive_result(setup, monkeypatch):
    root, template, action, _ = setup
    monkeypatch.setattr(squad_handler, "_auto_button_unchanged", lambda *_: True, raising=False)
    now = [0.0]
    client = SceneClient([READY, set()], template)
    model = AutoBattleModel([AUTO_ALLOWED], on_call=lambda: now.__setitem__(0, 4))
    with pytest.raises(DailyDeadlineExceeded), execution_scope(
        4, clock=lambda: now[0], sleep=lambda seconds: now.__setitem__(0, now[0] + seconds),
    ):
        handle_squad_assault(client, action, template_matcher=client.matcher,
                             asset_root=root, model=model)
    assert len(model.calls) == 1
    assert client.screenshot_count == 2
    assert client.taps == [POINTS["match_button"]]


def test_standalone_deadline_expiring_during_model_discards_positive_result(setup, monkeypatch):
    root, template, action, _ = setup
    monkeypatch.setattr(squad_handler, "_auto_button_unchanged", lambda *_: True, raising=False)
    now = [0.0]
    monkeypatch.setattr(squad_handler.time, "monotonic", lambda: now[0])
    client = SceneClient([READY, set()], template)
    model = AutoBattleModel([AUTO_ALLOWED], on_call=lambda: now.__setitem__(0, 61))
    with pytest.raises(VisualError, match="超时"):
        handle_squad_assault(client, action, template_matcher=client.matcher,
                             asset_root=root, sleep=lambda _: None, model=model)
    assert len(model.calls) == 1
    assert client.screenshot_count == 2
    assert client.taps == [POINTS["match_button"]]


def test_cancellation_during_model_propagates_without_auto_click(setup):
    root, template, action, _ = setup
    client = SceneClient([READY, set()], template)
    model = AutoBattleModel([asyncio.CancelledError()])
    with pytest.raises(asyncio.CancelledError):
        handle_squad_assault(client, action, template_matcher=client.matcher,
                             asset_root=root, sleep=lambda _: None, model=model)
    assert client.screenshot_count == 2
    assert client.taps == [POINTS["match_button"]]


@pytest.mark.parametrize("changed", [
    CAP,
    {"dialog_marker"},
    {"continue_button"},
    {"match_button"},
    {"quadruple_checked"},
    {"quadruple_unchecked"},
    BATTLE_ON,
    {"home"},
])
def test_new_frame_during_model_blocks_auto_on_page_or_control_change(setup, monkeypatch, changed):
    _, _, _, run = setup
    monkeypatch.setattr(squad_handler, "_auto_button_unchanged",
                        lambda *_: changed != {"home"}, raising=False)
    model = AutoBattleModel([AUTO_ALLOWED])
    client, _, summary = run([READY, set(), changed, CAP], model=model)
    assert summary.matches == 1
    assert client.taps == [POINTS["match_button"]]
    assert len(model.calls) == 1
    assert client.screenshot_count >= 3
