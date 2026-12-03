"""模板观察小队突袭，并在等待战斗结束时按需开启自动战斗。"""
from __future__ import annotations

from dataclasses import dataclass
import logging
import math
from pathlib import Path
import time
from typing import Callable

import cv2
import numpy as np

from naruto_daily.common.execution import MODEL_REQUEST_TIMEOUT_SECONDS, check_execution, stage_timeout
from naruto_daily.common.recognition import ImageRecognition
from naruto_daily.common.visual import (
    NonRetryableVisualError, TemplateConfigurationError, VisualError, _decode_png, _load_template,
    find_template_in_png,
)
from naruto_daily.llm.client import MultimodalClient
from naruto_daily.llm.diagnostics import model_request_context
from naruto_daily.llm import prompts
from naruto_daily.llm.transport import MultimodalError, MultimodalRequestError


LOGGER = logging.getLogger("naruto_daily")
READY_BRIGHTNESS_RATIO = 0.8
TRANSITION_WAIT_SECONDS = 30
# 1920×1080 战斗页自动按钮左上侧；只能在确认战斗后使用。
AUTO_BATTLE_POINT = (45, 330)
AUTO_BATTLE_MARKER = dict(
    name="自动战斗中", template="assets/squad_assault_auto_battle.png",
    left=820, top=95, right=1120, bottom=180, threshold=.9,
)
TARGET_KEYS = (
    "ready_marker", "match_button", "quadruple_checked", "quadruple_unchecked",
    "dialog_marker", "continue_button",
)
REWARD_COUNT_TARGETS = {
    key: dict(name=f"今日可收益次数 {count}/2", template=f"assets/squad_assault_{key}.png",
              left=1087, top=932, right=1129, bottom=980, threshold=.9)
    for count, key in enumerate(("reward_zero", "reward_one", "reward_two"))
}
REWARD_COUNT_TARGETS["reward_suffix"] = dict(
    name="可收益次数后缀 /2", template="assets/squad_assault_reward_suffix.png",
    left=1103, top=932, right=1172, bottom=980, threshold=.93,
)


@dataclass(frozen=True)
class SquadAssaultSummary:
    matches: int
    continues: int
    quadruple_disabled: bool


def _auto_button_unchanged(before: bytes, after: bytes) -> bool:
    """模型等待期间可能切页，只核对固定“自动”文字区，避开战斗动画。"""
    observed, fresh = _decode_png(before), _decode_png(after)
    if observed.shape[:2] != (1080, 1920) or fresh.shape[:2] != (1080, 1920):
        return False
    patches = [cv2.cvtColor(frame[390:425, 35:105], cv2.COLOR_BGR2GRAY)
               for frame in (observed, fresh)]
    if any(float(patch.std()) < 20 for patch in patches):
        return False
    score = float(cv2.matchTemplate(patches[1], patches[0], cv2.TM_CCOEFF_NORMED)[0, 0])
    difference = float(cv2.absdiff(*patches).mean())
    # 相关系数无法排除弹窗的变暗遮罩，还要核对绝对亮度差。
    return score >= .9 and difference <= 15


def _ready_state(images, png: bytes, target: dict, templates: dict) -> str:
    """相关系数不区分变暗遮罩，另核对同位置标题高亮像素的实际亮度。"""
    dimmed = False
    screen = None
    for name in (target["template"], *target.get("alternate_templates", [])):
        candidate = dict(target, template=name, alternate_templates=[])
        center, _ = images.match(png, candidate)
        if center is None:
            continue
        path = images.asset_root / name
        if path not in templates:
            templates[path] = _load_template(path)
        template = templates[path]
        if screen is None:
            screen = _decode_png(png)
        height, width = template.shape[:2]
        left, top = center[0] - width // 2, center[1] - height // 2
        right, bottom = left + width, top + height
        if left < 0 or top < 0 or right > screen.shape[1] or bottom > screen.shape[0]:
            raise VisualError("小队突袭准备页标题裁剪不完整，未继续点击")
        gray = (template if template.ndim == 2 else
                cv2.cvtColor(template[:, :, :3], cv2.COLOR_BGR2GRAY))
        valid = template[:, :, 3] > 0 if template.ndim == 3 and template.shape[2] == 4 else np.ones(gray.shape, bool)
        if not np.any(valid):
            raise TemplateConfigurationError("小队突袭准备页模板没有可识别内容")
        bright = valid & (gray >= max(80, float(np.percentile(gray[valid], 70))))
        if not np.any(bright):
            raise TemplateConfigurationError("小队突袭准备页模板缺少可核验的高亮标题")
        patch = cv2.cvtColor(screen[top:bottom, left:right], cv2.COLOR_BGR2GRAY)
        ratio = float(np.mean(patch[bright])) / float(np.mean(gray[bright]))
        if ratio >= READY_BRIGHTNESS_RATIO:
            return "ready"
        dimmed = True
    return "dimmed" if dimmed else "absent"


def handle_squad_assault(
    client, action: dict, *, template_matcher: Callable = find_template_in_png,
    asset_root: Path = Path("."), sleep: Callable[[float], None] = time.sleep,
    model: MultimodalClient | None = None,
) -> SquadAssaultSummary:
    """有可收益次数才出战，连续两轮没有可执行的动作就返回。"""
    targets = {key: action[key] for key in TARGET_KEYS}
    for key, default in REWARD_COUNT_TARGETS.items():
        targets[key] = action.get(key, default)
    for key, target in targets.items():
        if "template" not in target or "main_menu" in target or "multimodal" in target:
            raise TemplateConfigurationError(f"小队突袭{key}必须使用 CV 模板")
    timeout = float(action.get("timeout_seconds", 1800))
    poll = float(action.get("poll_seconds", 5))
    post_wait = float(action.get("post_click_wait_seconds", 1))
    if not all(math.isfinite(value) for value in (timeout, poll, post_wait)) or timeout <= 0 or poll <= 0 or post_wait < 0:
        raise TemplateConfigurationError("小队突袭超时、轮询和点击等待配置无效")
    images = ImageRecognition(client, template_matcher, asset_root, sleep)
    timeout = stage_timeout(timeout)
    deadline = images.elapsed + timeout
    wall_deadline = time.monotonic() + timeout
    templates = {}
    matches = continues = 0

    def remaining():
        check_execution()
        value = min(deadline - images.elapsed, wall_deadline - time.monotonic())
        if value <= 0:
            raise VisualError("小队突袭等待超时，未继续匹配或点击")
        return value

    def wait(seconds):
        images.sleep(min(seconds, remaining()))
        remaining()

    def match(png, key):
        remaining()
        result = images.match(png, targets[key])
        remaining()
        return result[0]

    def screenshot():
        remaining()
        png = client.screenshot()
        remaining()
        return png

    def reward_count(png):
        if match(png, 'reward_suffix') is None:
            return None
        counts = [count for count, key in enumerate(('reward_zero', 'reward_one', 'reward_two'))
                  if match(png, key) is not None]
        return counts[0] if len(counts) == 1 else None

    def tap(center):
        remaining()
        client.tap(*center)
        remaining()

    def observe_battle(png):
        nonlocal model
        try:
            if model is None:
                model = MultimodalClient({'timeout_seconds': MODEL_REQUEST_TIMEOUT_SECONDS},
                                         asset_root=asset_root)
            with model_request_context('小队突袭战斗状态'):
                result = model.complete_json(
                    png, prompts.SQUAD_BATTLE_STATE,
                    timeout_seconds=min(remaining(), MODEL_REQUEST_TIMEOUT_SECONDS),
                )
        except MultimodalError as exc:
            # 配置或不可重试请求错误继续交给上层；网络及解析失败下一轮重截，绝不点击。
            if isinstance(exc, NonRetryableVisualError) or (
                isinstance(exc, MultimodalRequestError) and not exc.retryable
            ):
                raise
            remaining()
            LOGGER.warning('小队突袭战斗状态判断失败（%s），等待重新截图',
                           type(exc).__name__)
            return None
        remaining()
        state = result.get('state') if isinstance(result, dict) else None
        if state not in ('auto_on', 'auto_off', 'not_in_battle'):
            LOGGER.warning('小队突袭未读到有效战斗状态，等待重新截图')
            return None
        return state

    def enable_auto(png):
        fresh = screenshot()
        if (not _auto_button_unchanged(png, fresh) or match(fresh, 'reward_suffix') is not None
                or match(fresh, 'dialog_marker') is not None):
            LOGGER.info('小队突袭自动按钮或页面已变化，等待重新识别')
            return False
        auto_center, _ = images.match(fresh, AUTO_BATTLE_MARKER)
        remaining()
        if auto_center is not None:
            LOGGER.info('小队突袭自动战斗已经开启')
            return False
        LOGGER.info('小队突袭战斗中未开自动，点击左侧自动按钮一次')
        tap(AUTO_BATTLE_POINT)
        return True

    def wait_after_match(previous_count):
        """先问新图是否在战斗；离开战斗后，交回可重新核验的准备页截图。"""
        nonlocal continues
        first_observation = True
        continued = auto_tapped = battle_seen = False
        repeated_count = None
        transition_until = images.elapsed + TRANSITION_WAIT_SECONDS
        while True:
            png = screenshot()
            count = None if first_observation else reward_count(png)
            if count == 0:
                return png, count
            continue_center = match(png, 'continue_button')
            if continue_center is not None or match(png, 'dialog_marker') is not None:
                repeated_count = None
                if continue_center is not None and not continued:
                    LOGGER.info('小队突袭出现四倍奖励提示，点击继续出战')
                    tap(continue_center)
                    continues += 1
                    continued = True
                    first_observation = True
                    wait(post_wait)
                    continue
                if images.elapsed >= transition_until:
                    return png, None
            elif count is not None:
                # 扫荡若未生效，同一个次数隔一轮仍稳定才允许重试。
                if count < previous_count or count == repeated_count:
                    return png, count
                repeated_count = count
            else:
                repeated_count = None
                if not first_observation and battle_seen and images.match(png, AUTO_BATTLE_MARKER)[0] is not None:
                    # 普通模型已经确认战斗，文案仍在时直接等下一帧。
                    transition_until = images.elapsed + TRANSITION_WAIT_SECONDS
                    wait(poll)
                    continue
                state = observe_battle(png)
                recheck_now = first_observation and state == 'not_in_battle'
                first_observation = False
                battle_seen = state in ('auto_on', 'auto_off')
                if battle_seen:
                    transition_until = images.elapsed + TRANSITION_WAIT_SECONDS
                if state == 'auto_off' and not auto_tapped:
                    auto_tapped = enable_auto(png)
                if state == 'not_in_battle':
                    if recheck_now:
                        # 模型返回期间可能切页。立刻重截一张，交给次数识别。
                        continue
                    if images.elapsed >= transition_until:
                        return png, None
            wait(poll)

    # count 是本轮这张新图上读到的次数；出战和等待都不直接扣次数。
    png = screenshot()
    count = reward_count(png)
    misses = 0
    disabled = unchecked_requested = False
    while True:
        if count == 0:
            LOGGER.info('小队突袭今日可收益次数已为 0/2，结束小队突袭')
            break
        if count is not None and match(png, 'continue_button') is None and match(png, 'dialog_marker') is None:
            # 弹窗遮罩下的按钮可能仍能匹配，只操作正常亮度的控件。
            if _ready_state(images, png, targets['ready_marker'], templates) != 'dimmed':
                checked = match(png, 'quadruple_checked')
                unchecked = match(png, 'quadruple_unchecked')
                if checked is not None and unchecked is None and not unchecked_requested:
                    LOGGER.info('小队突袭四倍奖励已勾选，取消后重新检查')
                    tap(checked)
                    disabled = unchecked_requested = True
                    misses = 0
                    wait(post_wait)
                    png = screenshot()
                    count = reward_count(png)
                    continue
                if checked is None and unchecked is not None:
                    unchecked_requested = False
                    match_center = match(png, 'match_button')
                    if match_center is not None:
                        LOGGER.info('小队突袭第%d次匹配或扫荡，今日可收益次数 %d/2', matches + 1, count)
                        tap(match_center)
                        matches += 1
                        misses = 0
                        wait(post_wait)
                        png, count = wait_after_match(count)
                        continue
        misses += 1
        if misses >= 2:
            LOGGER.info('小队突袭连续两轮未确认可执行操作，交给后续动作返回主界面')
            break
        wait(poll)
        png = screenshot()
        count = reward_count(png)
    return SquadAssaultSummary(matches, continues, disabled)
