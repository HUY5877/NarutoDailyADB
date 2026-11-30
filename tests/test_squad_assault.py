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
    "reward_one": (75, 60), "reward_two": (75, 60), "reward_suffix": (88, 60),
    "auto_battle_marker": (75, 15),
}
READY_WITHOUT_REWARD = {"ready_marker", "match_button", "quadruple_unchecked"}
READY = READY_WITHOUT_REWARD | {"reward_two", "reward_suffix"}
READY_ONE = READY_WITHOUT_REWARD | {"reward_one", "reward_suffix"}
CHECKED = {"ready_marker", "match_button", "quadruple_checked", "reward_two", "reward_suffix"}
CAP = READY_WITHOUT_REWARD | {"limit_marker", "reward_suffix"}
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


@pytest.mark.parametrize("visible", [
    CAP,
    READY_WITHOUT_REWARD,
    CHECKED - {"reward_two"},
    READY | {"reward_one"},
    READY - {"reward_suffix"},
], ids=[
    "zero", "unknown", "unknown-with-fourfold-checked", "conflicting-reward-counts", "numeral-without-suffix",
])
def test_initial_zero_or_unknown_reward_stops_after_two_misses_without_input(setup, visible):
    _, _, _, run = setup
    client, waits, summary = run([visible, visible, READY])
    assert summary == SquadAssaultSummary(matches=0, continues=0, quadruple_disabled=False)
    assert client.taps == []
    assert client.screenshot_count == 2
    assert waits == [5]


def test_button_and_positive_reward_are_checked_in_order_on_the_same_ready_frame(setup):
    _, _, _, run = setup
    no_button = READY - {"match_button"}
    client, waits, summary = run([no_button, READY_ONE, CAP, CAP])
    assert summary.matches == 1
    assert client.taps == [POINTS["match_button"]]
    assert waits == [5, 1, 5]
    assert not any(frame == 1 and key.startswith("reward_") for frame, key in client.probes)
    confirmation = [key for frame, key in client.probes
                    if frame == 2 and (key == "match_button" or key.startswith("reward_"))]
    assert confirmation[0] == "match_button"
    assert {"reward_suffix", "reward_one"} <= set(confirmation[1:])


@pytest.mark.parametrize("first", [READY, READY_ONE], ids=["same-count", "increased-count"])
def test_reward_that_does_not_decrease_stops_without_repeating_match(setup, first):
    _, _, _, run = setup
    client, waits, summary = run([first, READY, READY, BATTLE_ON])
    assert summary.matches == 1
    assert client.taps == [POINTS["match_button"]]
    assert client.screenshot_count == 3
    assert waits == [1, 5]


def test_decreased_reward_allows_next_action_without_observing_departure(setup):
    _, _, _, run = setup
    client, waits, summary = run([READY, READY_ONE, CAP, CAP])
    assert summary.matches == 2
    assert client.taps == [POINTS["match_button"]] * 2
    assert client.screenshot_count == 4
    assert waits == [1, 1, 5]


def test_successful_match_resets_consecutive_misses(setup):
    _, _, _, run = setup
    client, waits, summary = run([CAP, READY, CAP, READY_ONE, CAP, CAP])
    assert summary.matches == 2
    assert client.taps == [POINTS["match_button"]] * 2
    assert client.screenshot_count == 6
    assert waits == [5, 1, 5, 1, 5]


@pytest.mark.parametrize("auto_marker", [True, False], ids=["auto-marker", "model-page"])
def test_verified_battle_resets_misses_and_allows_same_reward_to_match_again(setup, auto_marker):
    _, _, _, run = setup
    battle = BATTLE_ON if auto_marker else set()
    model = AutoBattleModel([{"page": "battle", "can_enable_auto": False}])
    client, waits, summary = run([READY, READY, battle, CAP, READY, CAP, CAP], model=model)
    assert summary.matches == 2
    assert client.taps == [POINTS["match_button"]] * 2
    assert client.screenshot_count == 7
    assert waits == [1, 5, 5, 5, 1, 5]


def test_checked_is_clicked_once_and_only_explicit_unchecked_allows_matching(setup):
    _, _, _, run = setup
    client, waits, summary = run([CAP, CHECKED, CHECKED, READY, BATTLE_ON, CAP, CAP])
    assert client.taps == [POINTS["quadruple_checked"], POINTS["match_button"]]
    assert summary.quadruple_disabled is True
    assert waits == [5, 1, 5, 1, 5, 5]


def test_optional_dialog_continues_once_and_clears_a_prior_miss(setup):
    _, _, _, run = setup
    blocked_dialog = Scene(READY_ONE | {"dialog_marker"}, .45)
    dialog = Scene(READY_ONE | {"dialog_marker", "continue_button"}, .45)
    dimmed_without_dialog_marker = Scene(READY_ONE, .45)
    client, waits, summary = run([READY, blocked_dialog, dialog, dialog, dimmed_without_dialog_marker, BATTLE_ON])
    assert summary.matches == 1 and summary.continues == 1
    assert client.taps == [POINTS["match_button"], POINTS["continue_button"]]
    assert client.screenshot_count == 5
    assert waits == [1, 5, 1, 5]
    assert not any(2 <= frame <= 4 and key == "match_button" for frame, key in client.probes)
    assert not any(frame > 1 and key.startswith("reward_") for frame, key in client.probes)


def test_continue_can_be_clicked_again_only_for_a_new_match(setup):
    _, _, _, run = setup
    dialog = Scene(READY_ONE | {"dialog_marker", "continue_button"}, .45)
    client, waits, summary = run([READY, dialog, READY_ONE, dialog, dialog, dialog])
    assert summary == SquadAssaultSummary(matches=2, continues=2, quadruple_disabled=False)
    assert client.taps == [POINTS["match_button"], POINTS["continue_button"]] * 2
    assert waits == [1, 1, 1, 1, 5]


def test_no_dialog_polls_recognized_battle_every_five_seconds(setup):
    _, _, _, run = setup
    client, waits, summary = run([READY, BATTLE_ON, BATTLE_ON, READY_ONE, BATTLE_ON, CAP, CAP])
    assert summary == SquadAssaultSummary(matches=2, continues=0, quadruple_disabled=False)
    assert client.taps == [POINTS["match_button"]] * 2
    assert waits == [1, 5, 5, 1, 5, 5]


@pytest.mark.parametrize("remaining_control", ["match_button", "quadruple_checked", "quadruple_unchecked"])
def test_missing_title_with_remaining_preparation_control_does_not_count_as_departure(setup, remaining_control):
    _, _, _, run = setup
    model = AutoBattleModel([AUTO_ALLOWED])
    client, waits, summary = run([READY, {remaining_control}, READY, BATTLE_ON], model=model)
    assert summary.matches == 1
    assert client.taps == [POINTS["match_button"]]
    assert client.screenshot_count == 3
    assert waits == [1, 5]
    assert model.calls == []


def test_return_page_with_unknown_checkbox_counts_as_a_miss(setup):
    _, _, _, run = setup
    unknown = READY_ONE - {"quadruple_unchecked"}
    client, waits, summary = run([READY, BATTLE_ON, unknown, CAP])
    assert summary.matches == 1 and client.screenshot_count == 4
    assert client.taps == [POINTS["match_button"]]
    assert waits == [1, 5, 5]


@pytest.mark.parametrize("visible", [set(), READY | {"quadruple_checked"}])
def test_unknown_or_conflicting_checkbox_never_counts_as_off(setup, visible):
    _, _, _, run = setup
    client, waits, summary = run([visible | {"ready_marker", "match_button", "reward_two", "reward_suffix"}])
    assert summary.matches == 0
    assert client.taps == []
    assert client.screenshot_count == 2
    assert waits == [5]


@pytest.mark.parametrize("last", [CHECKED, READY - {"quadruple_unchecked"}])
def test_unconfirmed_checkbox_toggle_is_not_retried_and_cannot_match(setup, last):
    _, _, _, run = setup
    client, waits, summary = run([CHECKED, last, last, READY])
    assert summary.matches == 0 and summary.quadruple_disabled
    assert client.taps == [POINTS["quadruple_checked"]]
    assert client.screenshot_count == 3
    assert waits == [1, 5]


def test_dialog_without_continue_never_clicks_dimmed_match_button(setup):
    _, _, _, run = setup
    client, waits, summary = run([READY, Scene(READY_ONE | {"dialog_marker"}, .45)])
    assert summary.matches == 1 and summary.continues == 0
    assert client.taps == [POINTS["match_button"]]
    assert client.screenshot_count == 3
    assert waits == [1, 5]
    assert [number for number, key in client.probes if key == "match_button"] == [1]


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
    client = SceneClient([READY, BATTLE_ON, CAP, CAP], template)
    with execution_scope(12, clock=lambda: now[0], sleep=lambda seconds: now.__setitem__(0, now[0] + seconds)):
        summary = handle_squad_assault(client, {**action, "timeout_seconds": 1},
                                      template_matcher=client.matcher, asset_root=root)
    assert summary.matches == 1 and now == [11]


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


@pytest.mark.parametrize("key", ["ready_marker", "reward_one", "reward_two", "reward_suffix"])
def test_targets_cannot_invoke_models(setup, key):
    root, template, action, _ = setup
    action[key]["main_menu"] = {}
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
    battle = (fixtures / "squad_assault_battle_auto_on.png").read_bytes()
    exhausted = (fixtures / "squad_assault_limit_unannotated.png").read_bytes()
    frames = iter([first, battle, second, second, dialog, dialog, battle, exhausted, exhausted])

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
    assert client.screenshot_count == 3
    assert waits == [1, 5]
    assert [number for number, key in client.probes if key == 'auto_battle_marker'] == [2, 3]


def test_explicit_battle_confirmation_and_unchanged_new_frame_allow_auto_click(setup, monkeypatch):
    from naruto_daily.multimodal import prompt_jev

    _, _, _, run = setup
    checked_frames = []
    monkeypatch.setattr(squad_handler, "_auto_button_unchanged",
                        lambda before, after: checked_frames.append((before, after)) or True,
                        raising=False)
    model = AutoBattleModel([AUTO_ALLOWED])
    client, _, summary = run([READY, set(), set(), BATTLE_ON, CAP, CAP], model=model)
    assert summary.matches == 1
    assert client.taps == [POINTS["match_button"], squad_handler.AUTO_BATTLE_POINT]
    assert client.screenshot_count == 6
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
    client, _, summary = run([READY, set(), CAP, CAP], model=model)
    assert summary.matches == 1
    assert client.taps == [POINTS["match_button"]]
    assert len(model.calls) == 1


def test_model_exception_retries_on_new_screenshot_before_any_auto_click(setup, monkeypatch):
    root, template, action, _ = setup
    monkeypatch.setattr(squad_handler, "_auto_button_unchanged", lambda *_: True, raising=False)
    client = SceneClient([READY, set(), set(), set(), BATTLE_ON, CAP, CAP], template)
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
    client = SceneClient([READY, set(), set(), set(), BATTLE_ON, CAP, CAP], template)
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
    client, _, summary = run([READY, set(), changed, CAP, CAP], model=model)
    assert summary.matches == 1
    assert client.taps == [POINTS["match_button"]]
    assert len(model.calls) == 1
    assert client.screenshot_count >= 3
