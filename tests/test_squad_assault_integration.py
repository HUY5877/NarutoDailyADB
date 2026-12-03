"""用真实截图回放次数识别、四倍确认、匹配/扫荡及模型返回后的点击。"""
import json
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
import pytest

from naruto_daily.llm import prompts
from naruto_daily.squad_assault import handle_squad_assault


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
READY, ONE, CHECKED = "ready_unchecked", "one_remaining", "ready_checked"
DIALOG, ON, OFF = "quadruple_dialog", "battle_auto_on", "battle_auto_off"
LIMIT, HOME = "limit_unannotated", "main_rewards_right_hud"


@lru_cache
def frame(name):
    if name in {"sweep", ONE, "zero_with_controls", "title_hidden"}:
        image = cv2.imdecode(np.frombuffer(frame(READY), np.uint8), cv2.IMREAD_COLOR)
        if name == "sweep":
            button = cv2.imread(str(ROOT / "assets/squad_assault_sweep.png"))
            h, w = button.shape[:2]
            image[740:1080, 1550:1920] = 0
            image[755:755 + h, 1565:1565 + w] = button
        elif name == ONE:
            # 准备页实拍为 2/2。只替换第一位数，保留真实按钮和 /2。
            one = cv2.imread(str(ROOT / "assets/squad_assault_reward_one.png"), cv2.IMREAD_UNCHANGED)
            image[936:979, 1091:1119] = image[936:979, 1089:1090]
            mask = one[:, :, 3] > 0
            image[940:975, 1097:1116][mask] = one[:, :, :3][mask]
        elif name == "zero_with_controls":
            exhausted = cv2.imdecode(np.frombuffer(frame(LIMIT), np.uint8), cv2.IMREAD_COLOR)
            image[930:980, 1080:1180] = exhausted[930:980, 1080:1180]
        else:
            target = squad_action()["ready_marker"]
            image[target["top"]:target["bottom"], target["left"]:target["right"]] = 0
        return cv2.imencode(".png", image)[1].tobytes()
    filename = name if name == HOME else "squad_assault_" + name
    return (FIXTURES / (filename + ".png")).read_bytes()


def squad_action():
    config = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
    return next(a for a in config["tasks"]["squad_assault"] if a["type"] == "handle_squad_assault")


class Replay:
    """每次点击进入下一组截图；等待时沿当前组推进，末帧持续可见。"""

    def __init__(self, stages):
        self.stages = stages
        self.taps = []
        self.model_frames = []
        self.events = []
        self.elapsed = 0
        self.tap_times = []
        self.current = None
        self.index = 0

    def screenshot(self):
        stage = self.stages[len(self.taps)]
        self.current = stage[min(self.index, len(stage) - 1)]
        self.index += 1
        self.events.append(("screenshot", self.current))
        return frame(self.current)

    def tap(self, x, y):
        assert len(self.taps) + 1 < len(self.stages), ("额外点击", self.current, x, y)
        self.taps.append((self.current, x, y))
        self.events.append(("tap", x, y))
        self.tap_times.append(self.elapsed)
        self.index = 0

    def complete_json(self, png, prompt, *, timeout_seconds):
        assert png == frame(self.current)
        assert type(prompt) is str and prompt == prompts.SQUAD_BATTLE_STATE
        assert 0 < timeout_seconds <= 30
        self.model_frames.append(self.current)
        state = {ON: "auto_on", OFF: "auto_off"}.get(self.current, "not_in_battle")
        self.events.append(("model", state))
        return {"state": state}

    def sleep(self, seconds):
        self.events.append(("sleep", seconds))
        self.elapsed += seconds

    def run(self):
        return handle_squad_assault(self, squad_action(), asset_root=ROOT, sleep=self.sleep, model=self)


@pytest.mark.parametrize("start", [READY, "sweep"])
@pytest.mark.parametrize("initially_checked,with_dialog", [(False, False), (True, True)])
def test_repeat_matches_or_sweeps_until_exhausted(start, initially_checked, with_dialog):
    stages = [[CHECKED]] if initially_checked else []
    stages.append([start])
    if with_dialog:
        stages.append([DIALOG])
    stages.extend([[ON, ONE, ONE], [ON, LIMIT, LIMIT]])
    replay = Replay(stages)
    result = replay.run()
    assert result.matches == 2 and result.continues == int(with_dialog)
    assert result.quadruple_disabled is initially_checked
    expected = ([CHECKED] if initially_checked else []) + [start] + ([DIALOG] if with_dialog else []) + [ONE]
    assert [name for name, _, _ in replay.taps] == expected
    for name, x, y in replay.taps:
        if name == CHECKED:
            assert 715 <= x <= 805 and 975 <= y <= 1050
        elif name == DIALOG:
            assert 650 <= x <= 930 and 560 <= y <= 700  # 左边的继续出战
        elif name == "sweep":
            assert (x, y) == (1675, 899)
        else:
            assert 1640 <= x <= 1870 and 780 <= y <= 1040
    assert replay.model_frames.count(ON) == 2


@pytest.mark.parametrize("page", ["limit", LIMIT, "zero_with_controls"])
def test_exhausted_ready_page_never_clicks_or_asks_model(page):
    replay = Replay([[page]])
    result = replay.run()
    assert result.matches == 0 and replay.taps == [] and replay.model_frames == []
    assert replay.index == 1


def test_visible_controls_and_positive_reward_allow_match_without_title():
    replay = Replay([["title_hidden"], [LIMIT]])
    result = replay.run()
    assert result.matches == 1 and len(replay.taps) == 1


def test_fast_sweep_asks_model_on_ready_then_rechecks_decreased_reward():
    replay = Replay([["sweep"], [ONE], [LIMIT]])
    result = replay.run()
    assert result.matches == 2
    assert [name for name, _, _ in replay.taps] == ["sweep", ONE]
    assert replay.model_frames == [ONE, LIMIT]


@pytest.mark.parametrize("battle", [OFF, ON])
def test_returned_reward_counts_after_battle_need_no_model_call(battle):
    # 第一场回到 1/2 就出战；第二场回到 0/2 就退出。只有两场的战斗首帧需要模型。
    if battle == OFF:
        replay = Replay([[READY], [OFF], [ONE], [ON, LIMIT]])
    else:
        replay = Replay([[READY], [ON, ONE], [ON, LIMIT]])
    result = replay.run()
    assert result.matches == 2
    assert replay.model_frames == [battle, ON]


@pytest.mark.parametrize("with_dialog", [False, True])
def test_zero_on_first_frame_after_match_or_continue_still_asks_model(with_dialog):
    stages = [[READY], [DIALOG], [LIMIT]] if with_dialog else [[READY], [LIMIT]]
    replay = Replay(stages)
    result = replay.run()
    assert result.matches == 1 and result.continues == int(with_dialog)
    assert replay.model_frames.count(LIMIT) == 1


def test_auto_off_taps_immediately_once_per_battle():
    replay = Replay([[READY], [OFF], [OFF, ON, ONE], [OFF], [LIMIT]])
    result = replay.run()
    assert result.matches == 2 and replay.model_frames == [OFF, OFF, OFF]
    auto_taps = [tap for tap in replay.taps if tap[1:] == (45, 330)]
    assert auto_taps == [(OFF, 45, 330)] * 2
    # 记录模型返回、截图、等待与点击。每场首个 auto_off 后直接点击，重复结果只等。
    next_events = [replay.events[i + 1] for i, event in enumerate(replay.events)
                   if event == ("model", "auto_off")]
    assert next_events[0] == next_events[2] == ("tap", 45, 330)
    assert next_events[1][0] == "sleep"


def test_post_match_home_never_receives_auto_click():
    replay = Replay([[READY], [HOME, LIMIT]])
    result = replay.run()
    assert result.matches == 1 and replay.model_frames[0] == HOME
    assert len(replay.taps) == 1


def test_stable_same_positive_reward_can_retry_after_failed_match():
    replay = Replay([[READY], [READY], [LIMIT]])
    result = replay.run()
    assert result.matches == 2
    assert [name for name, _, _ in replay.taps] == [READY, READY]
    assert replay.model_frames[0] == READY
    assert replay.tap_times[1] - replay.tap_times[0] >= squad_action()["poll_seconds"]
