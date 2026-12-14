import asyncio
import json
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import pytest

from naruto_daily.common.execution import DailyDeadlineExceeded, execution_scope
from naruto_daily.common.recognition import ImageRecognition
from naruto_daily.common.visual import NonRetryableVisualError, TemplateConfigurationError, VisualError, find_template_in_png
from naruto_daily.llm.transport import MultimodalError
from naruto_daily.squad_assault import SquadAssaultSummary, handle_squad_assault
from naruto_daily.squad_assault import handler as squad_handler
from naruto_daily.squad_assault.handler import _ready_state


POINTS = {
    "ready_marker": (26, 18), "match_button": (100, 70),
    "quadruple_checked": (50, 60), "quadruple_unchecked": (50, 60),
    "dialog_marker": (70, 20), "continue_button": (80, 45),
    "reward_zero": (75, 60), "reward_one": (75, 60), "reward_two": (75, 60), "reward_suffix": (88, 60),
    "auto_battle_marker": (75, 15),
}
READY_WITHOUT_REWARD = {"ready_marker", "match_button", "quadruple_unchecked"}
READY = READY_WITHOUT_REWARD | {"reward_two", "reward_suffix"}
READY_ONE = READY_WITHOUT_REWARD | {"reward_one", "reward_suffix"}
CHECKED = {"ready_marker", "match_button", "quadruple_checked", "reward_two", "reward_suffix"}
CAP = READY_WITHOUT_REWARD | {"reward_zero", "reward_suffix"}
BATTLE_ON = {"auto_battle_marker"}
AUTO_ALLOWED = {"state": "auto_off"}


class AutoBattleModel:
    def __init__(self, results=(), *, on_call=None):
        self.results = iter(results)
        self.on_call = on_call
        self.calls = []

    def complete_json(self, png, prompt, *, timeout_seconds):
        self.calls.append((png, prompt, timeout_seconds))
        if self.on_call is not None:
            self.on_call()
        result = next(self.results, {"state": "not_in_battle"})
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
        image[0, 0, 0] = self.screenshot_count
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
    READY_WITHOUT_REWARD,
    CHECKED - {"reward_two"},
    READY | {"reward_one"},
    READY - {"reward_suffix"},
], ids=[
    "unknown", "unknown-with-fourfold-checked", "conflicting-reward-counts", "numeral-without-suffix",
])
def test_unreadable_reward_counts_end_without_input(setup, visible):
    _, _, _, run = setup
    client, waits, summary = run([visible, visible, READY])
    assert summary == SquadAssaultSummary(matches=0, continues=0, quadruple_disabled=False)
    assert client.taps == []
    assert client.screenshot_count == 2
    assert waits == [5]


def test_initial_confirmed_zero_returns_immediately_without_input_or_model(setup):
    _, _, _, run = setup
    model = AutoBattleModel()
    client, waits, summary = run([CAP, READY], model=model)
    assert summary.matches == 0 and not summary.quadruple_disabled
    assert client.screenshot_count == 1
    assert not client.taps and not waits and not model.calls


def test_reward_count_is_checked_before_match_and_fourfold_on_the_same_frame(setup):
    _, _, _, run = setup
    no_button = READY - {"match_button"}
    client, waits, summary = run([no_button, READY_ONE, CAP, CAP])
    assert summary.matches == 1
    assert client.taps == [POINTS["match_button"]]
    confirmation = [key for frame, key in client.probes
                    if frame == 2]
    assert confirmation.index("reward_one") < confirmation.index("match_button")
    assert confirmation.index("reward_one") < confirmation.index("quadruple_unchecked")


@pytest.mark.parametrize("after_match", [READY, BATTLE_ON, {"quadruple_unchecked"}, set()])
def test_matching_always_asks_generation_model_on_first_fresh_frame(setup, after_match):
    _, _, _, run = setup
    model = AutoBattleModel([{"state": "not_in_battle"}])
    client, _, result = run([READY, after_match, CAP, CAP], model=model)
    assert result.matches == 1
    assert client.taps == [POINTS["match_button"]]
    png, prompt, timeout = model.calls[0]
    assert cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)[0, 0, 0] == 2
    from naruto_daily.llm import prompts
    assert type(prompt) is str and prompt == prompts.SQUAD_BATTLE_STATE
    assert 0 < timeout <= 30


def test_same_count_visible_for_only_one_recheck_does_not_repeat_match(setup):
    _, _, _, run = setup
    client, _, summary = run([READY, READY, READY, CAP])
    assert summary.matches == 1
    assert client.taps == [POINTS["match_button"]]


def test_unchanged_count_waits_for_settlement_without_a_third_match(setup):
    root, template, action, _ = setup
    client = SceneClient([READY], template)
    waits = []
    with pytest.raises(NonRetryableVisualError, match='两次操作后收益次数仍为 2/2'):
        handle_squad_assault(client, action, template_matcher=client.matcher, asset_root=root, sleep=waits.append)
    assert client.taps == [POINTS["match_button"]] * 2
    assert sum(waits) >= squad_handler.TRANSITION_WAIT_SECONDS


def test_delayed_decrease_resets_attempts_for_remaining_reward(setup):
    _, _, _, run = setup
    client, _, summary = run([READY]*8 + [READY_ONE]*4 + [CAP, CAP])
    assert summary.matches == 4
    assert client.taps == [POINTS["match_button"]] * 4


def test_increased_reward_never_starts_another_match(setup):
    root, template, action, _ = setup
    client = SceneClient([READY_ONE, READY], template)
    with pytest.raises(NonRetryableVisualError, match='可收益次数增加'):
        handle_squad_assault(client, action, template_matcher=client.matcher, asset_root=root, sleep=lambda _: None)
    assert client.taps == [POINTS["match_button"]]


def test_decreased_reward_allows_next_action_without_observing_departure(setup):
    _, _, _, run = setup
    client, _, summary = run([READY, READY_ONE, READY_ONE, CAP, CAP])
    assert summary.matches == 2
    assert client.taps == [POINTS["match_button"]] * 2


def test_successful_match_resets_consecutive_misses(setup):
    _, _, _, run = setup
    client, _, summary = run([set(), READY, READY_ONE, READY_ONE, CAP, CAP])
    assert summary.matches == 2
    assert client.taps == [POINTS["match_button"]] * 2


def test_checked_is_clicked_once_and_only_explicit_unchecked_allows_matching(setup):
    _, _, _, run = setup
    client, _, summary = run([set(), CHECKED, CHECKED, READY, BATTLE_ON, CAP, CAP])
    assert client.taps == [POINTS["quadruple_checked"], POINTS["match_button"]]
    assert summary.quadruple_disabled is True


def test_optional_dialog_continues_once_and_clears_a_prior_miss(setup):
    _, _, _, run = setup
    blocked_dialog = Scene(READY_ONE | {"dialog_marker"}, .45)
    dialog = Scene(READY_ONE | {"dialog_marker", "continue_button"}, .45)
    dimmed_without_dialog_marker = Scene(READY_ONE, .45)
    client, waits, summary = run([READY, blocked_dialog, dialog, dialog, dimmed_without_dialog_marker, BATTLE_ON])
    assert summary.matches == 1 and summary.continues == 1
    assert client.taps == [POINTS["match_button"], POINTS["continue_button"]]
    assert not any(2 <= frame <= 4 and key == "match_button" for frame, key in client.probes)


def test_continue_can_be_clicked_again_only_for_a_new_match(setup):
    _, _, _, run = setup
    dialog = Scene(READY_ONE | {"dialog_marker", "continue_button"}, .45)
    client, _, summary = run([READY, dialog, READY_ONE, READY_ONE, dialog, dialog, dialog])
    assert summary == SquadAssaultSummary(matches=2, continues=2, quadruple_disabled=False)
    assert client.taps == [POINTS["match_button"], POINTS["continue_button"]] * 2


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
    assert 0 < sum(waits) < 60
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


def test_persistent_failed_match_retries_at_intervals_until_shared_deadline(setup):
    root, template, action, _ = setup
    client = SceneClient([READY], template)
    now = [0.0]
    times = []
    client.tap = lambda x, y: times.append(now[0])
    with pytest.raises(DailyDeadlineExceeded), execution_scope(
        19, clock=lambda: now[0], sleep=lambda seconds: now.__setitem__(0, now[0] + seconds),
    ):
        handle_squad_assault(client, action, template_matcher=client.matcher, asset_root=root,
                             model=AutoBattleModel())
    assert len(times) >= 2 and times[-1] < 19
    assert all(later - earlier >= action["poll_seconds"] for earlier, later in zip(times, times[1:]))


def test_shared_budget_is_not_restarted_or_cut_short_by_legacy_stage_timeout(setup):
    root, template, action, _ = setup
    now = [0.0]
    client = SceneClient([READY, BATTLE_ON, BATTLE_ON, CAP, CAP], template)
    with execution_scope(12, clock=lambda: now[0], sleep=lambda seconds: now.__setitem__(0, now[0] + seconds)):
        model = AutoBattleModel([{"state": "auto_on"}, {"state": "not_in_battle"}])
        summary = handle_squad_assault(client, {**action, "timeout_seconds": 1},
                                      template_matcher=client.matcher, asset_root=root, model=model)
    assert summary.matches == 1 and 1 < now[0] < 12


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


def test_shared_deadline_expiring_during_model_discards_positive_result(setup):
    root, template, action, _ = setup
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

def test_confirmed_auto_on_waits_without_auto_taps(setup):
    _, _, _, run = setup
    model = AutoBattleModel([{"state": "auto_on"}])
    client, waits, result = run([READY, BATTLE_ON, BATTLE_ON, CAP, CAP], model=model)
    assert result.matches == 1 and client.taps == [POINTS["match_button"]]
    assert model.calls
    assert 5 in waits


def test_loading_does_not_end_match_before_model_sees_battle(setup):
    _, _, _, run = setup
    observed = []
    def answer_on_frame(png, prompt, *, timeout_seconds):
        number = int(cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)[0, 0, 0])
        observed.append(number)
        return {"state": "auto_on" if 4 <= number <= 5 else "not_in_battle"}
    model = AutoBattleModel()
    model.complete_json = answer_on_frame
    client, _, result = run([READY, set(), set(), BATTLE_ON, BATTLE_ON, CAP, CAP], model=model)
    assert any(number in (4, 5) for number in observed)
    assert result.matches == 1 and client.taps == [POINTS["match_button"]]


@pytest.mark.parametrize("invalid", [None, {"state": "unknown"}, {"state": 1},
                                     {"page": "battle", "can_enable_auto": True},
                                     MultimodalError("temporary model failure")])
def test_unusable_model_result_does_not_click_and_observes_new_image(setup, invalid):
    _, _, _, run = setup
    model = AutoBattleModel([invalid, AUTO_ALLOWED, {"state": "auto_on"}, {"state": "not_in_battle"}])
    client, _, result = run([READY, set(), set(), set(), BATTLE_ON, CAP, CAP], model=model)
    assert result.matches == 1
    assert model.calls[0][0] != model.calls[1][0]
    assert client.taps == [POINTS["match_button"], squad_handler.AUTO_BATTLE_POINT]


def test_fourfold_is_rechecked_on_next_round_before_matching(setup):
    _, _, _, run = setup
    second_checked = (CHECKED - {"reward_two"}) | {"reward_one"}
    client, _, result = run([CHECKED, READY, second_checked, second_checked, READY_ONE, CAP, CAP])
    assert result.matches == 2 and result.quadruple_disabled
    assert client.taps == [POINTS["quadruple_checked"], POINTS["match_button"]] * 2
