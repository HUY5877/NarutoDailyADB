from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import cv2

from naruto_daily.common.recognition import ImageRecognition
from naruto_daily.common.execution import retry_observation, stage_timeout
from naruto_daily.common.visual import VisualError, _decode_png, bundled_template, find_template_in_png


LOGGER = logging.getLogger("naruto_daily")
SUPER_FREE_PRAYER = {
    "name": "超影免费",
    "template": "assets/super_free_prayer.png",
    "left": 1040, "top": 780, "right": 1420, "bottom": 940,
    "threshold": 0.85,
}


@dataclass(frozen=True)
class PrayerSummary:
    """记录昨日奖励处理情况和成功领取数量。"""

    yesterday_opened: bool
    claims: int


def _is_organization_list(png: bytes) -> bool:
    """组织列表与祈福页互斥。只识别列表布局，绝不点击申请或加入。"""
    if not png.startswith((b"\x89PNG", b"BM")):
        return False
    frame = _decode_png(png)
    if frame.shape[:2] != (1080, 1920):
        return False

    def buttons(left, top, right, bottom, width, height):
        hsv = cv2.cvtColor(frame[top:bottom, left:right], cv2.COLOR_BGR2HSV)
        orange = cv2.inRange(hsv, (8, 100, 160), (35, 255, 255))
        contours, _ = cv2.findContours(orange, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        return [(x + left, y + top) for x, y, w, h in map(cv2.boundingRect, contours)
                if abs(w - width) <= 10 and abs(h - height) <= 6]

    # 底栏两个宽按钮、右侧至少三行独立按钮和右上角亮叉必须同帧出现。
    footer = buttons(245, 830, 780, 945, 230, 76)
    if not all(any(abs(x - target) <= 10 for x, _ in footer) for target in (266, 528)):
        return False
    rows = buttons(1510, 310, 1690, 815, 135, 64)
    if sum(any(abs(y - top) <= 10 for _, y in rows) for top in range(331, 740, 101)) < 3:
        return False
    close, _ = find_template_in_png(png, bundled_template("promo_close.png"), (1520, 80, 1720, 235), 0.93)
    return close is not None


def handle_organization_prayer(
    client,
    action: dict,
    *,
    template_matcher: Callable = find_template_in_png,
    asset_root: Path = Path("."),
    sleep: Callable[[float], None] = time.sleep,
) -> PrayerSummary:
    """领取昨日祈福奖励，并执行一次祈福。"""

    images = ImageRecognition(client, template_matcher, asset_root, sleep)
    sleep = images.sleep
    timeout_seconds = float(action["timeout_seconds"])
    poll_seconds = float(action["poll_seconds"])
    wait_seconds = float(action["wait_seconds"])
    pre_click_wait = float(action.get("pre_click_wait_seconds", 1))
    post_click_wait = float(action.get("post_click_wait_seconds", 1))
    prayer_targets = [action["coin_prayer"], SUPER_FREE_PRAYER]

    def wait_for_prayer(*, initial=False) -> str | None:
        list_frames = 0

        def probe(png):
            nonlocal list_frames
            if initial and _is_organization_list(png):
                list_frames += 1
                # 首帧交给 check 等一秒重新截图，任何其他画面都要重新计数。
                return True if list_frames >= 2 else None
            list_frames = 0
            for target in prayer_targets:
                if images.match(png, target)[0] is not None:
                    return target["name"]
            return None

        deadline = images.elapsed + stage_timeout(timeout_seconds)
        while True:
            page = images.check(probe, lambda result: result is not None, "祈福入口", deadline=deadline)
            if page is True:
                return None
            if page is not None:
                return page
            remaining = deadline - images.elapsed
            if remaining <= 0:
                raise VisualError("等待焚香祈福或超影免费按钮超时")
            delay = min(poll_seconds, remaining)
            LOGGER.info("未找到祈福按钮，%.2f 秒后重新匹配焚香祈福和超影免费", delay)
            sleep(delay)

    if wait_for_prayer(initial=True) is None:
        LOGGER.warning("连续确认组织列表，跳过本次组织祈福，继续返回主界面")
        return PrayerSummary(yesterday_opened=False, claims=0)

    yesterday_center, yesterday_score = images.find(action["yesterday_reward"])
    yesterday_opened = yesterday_center is not None
    claims = 0

    if not yesterday_opened:
        LOGGER.info("未发现昨日奖励，相似度 %.3f，跳过奖励领取", yesterday_score)
    else:
        LOGGER.info(
            "发现昨日奖励，相似度 %.3f，点击前等待 %.2f 秒",
            yesterday_score,
            pre_click_wait,
        )
        sleep(pre_click_wait)
        confirmed_yesterday, confirmed_yesterday_score = images.find(action["yesterday_reward"])
        if confirmed_yesterday is None:
            LOGGER.info(
                "等待后昨日奖励已消失，相似度 %.3f，跳过奖励领取",
                confirmed_yesterday_score,
            )
            yesterday_opened = False
        else:
            LOGGER.info(
                "再次确认昨日奖励，相似度 %.3f，点击坐标：(%d, %d)",
                confirmed_yesterday_score,
                confirmed_yesterday[0],
                confirmed_yesterday[1],
            )
            client.tap(*confirmed_yesterday)
            sleep(post_click_wait)

    if yesterday_opened:
        images.wait_for(action["panel_marker"], timeout_seconds=timeout_seconds, poll_seconds=poll_seconds)

        for claim_number in range(1, int(action["max_claims"]) + 1):
            LOGGER.info('[祈福领奖 第%d/%d轮] 查找领取按钮，等待后复查再点击；未找到则结束领奖并关闭奖励页',
                        claim_number, action['max_claims'])
            claim_center, claim_score = images.find(action["claim_button"])
            if claim_center is None:
                LOGGER.info("没有更多可领取的昨日奖励，当前相似度 %.3f", claim_score)
                break
            LOGGER.info(
                "发现第 %d 项昨日奖励，相似度 %.3f，点击前等待 %.2f 秒",
                claim_number,
                claim_score,
                pre_click_wait,
            )
            sleep(pre_click_wait)
            confirmed_claim, confirmed_claim_score = images.find(action["claim_button"])
            if confirmed_claim is None:
                LOGGER.info(
                    "等待后第 %d 项昨日奖励已消失，相似度 %.3f，不点击旧坐标",
                    claim_number,
                    confirmed_claim_score,
                )
                continue
            LOGGER.info(
                "再次确认第 %d 项昨日奖励，相似度 %.3f，点击坐标：(%d, %d)",
                claim_number,
                confirmed_claim_score,
                confirmed_claim[0],
                confirmed_claim[1],
            )
            client.tap(*confirmed_claim)
            claims += 1
            sleep(post_click_wait)

        LOGGER.info("昨日奖励领取结束，共领取 %d 项，点击空白处关闭界面", claims)
        client.tap(action["dismiss_x"], action["dismiss_y"])
        sleep(wait_seconds)

    def confirm_prayer():
        prayer_name = wait_for_prayer()
        LOGGER.info("发现%s，点击前等待 %.2f 秒", prayer_name, pre_click_wait)
        sleep(pre_click_wait)
        index, matches = images.either(prayer_targets)
        if index is None:
            raise VisualError("点击前未确认焚香祈福或超影免费按钮")
        return prayer_targets[index]["name"], *matches[index]

    prayer_name, center, score = retry_observation(confirm_prayer, name="祈福点击前确认")
    LOGGER.info(
        "再次确认%s，相似度 %.3f，点击坐标 (%d, %d)",
        prayer_name,
        score,
        *center,
    )
    client.tap(*center)
    LOGGER.info("点击%s后等待页面响应 %.2f 秒", prayer_name, post_click_wait)
    sleep(post_click_wait)
    return PrayerSummary(yesterday_opened=yesterday_opened, claims=claims)
