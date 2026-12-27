"""决斗场周胜的六键战斗和独立计时。"""
from __future__ import annotations

import logging
import subprocess
import time
from pathlib import Path
from typing import Callable

from naruto_daily.battle import BattleSummary, run_fast_battle
from naruto_daily.battle.handler import BATTLE_CHECK_INTERVAL_SECONDS
from naruto_daily.common.execution import execution_scope
from naruto_daily.common.module_reporting import module_scope
from naruto_daily.common.visual import VisualError, find_template_in_png
from naruto_daily.llm.client import MultimodalClient
from . import ARENA_WEEKLY_SECONDS


LOGGER = logging.getLogger('naruto_daily')
# 1920×1080 战斗画面的按钮内点击位置；字母仅用于对应用户指定的六个区域。
_DUEL_BUTTON_CENTERS = (
    ('秘卷', 1730, 445),   # E
    ('通灵', 1680, 260),   # R：靠左避开决斗场大厅的决斗季大奖入口
    ('二技能', 1530, 750),  # I
    ('普攻', 1715, 885),   # K
    ('替身', 1300, 965),   # SPACE
    ('大招', 1730, 650),   # L
)


def run_duel_battle(
    client, battle: dict, *, template_matcher: Callable = find_template_in_png,
    asset_root: Path = Path('.'), sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    model: MultimodalClient | None = None,
    check_interval_seconds: float = BATTLE_CHECK_INTERVAL_SECONDS,
    end_detector: Callable[[bytes], str | None] | None = None,
    before_attack: Callable[[bytes], BattleSummary | None] | None = None,
) -> BattleSummary:
    """决斗场专用：循环并发点击六个按钮内的位置，不包含一技能。"""
    if client.screen_size() != (1920, 1080):
        raise VisualError('决斗场战斗只支持 1920×1080 安卓画面，已停止点击')
    duel_battle = dict(battle, buttons=[
        dict(name=name, x=x, y=y) for name, x, y in _DUEL_BUTTON_CENTERS
    ])
    return run_fast_battle(
        client, duel_battle, template_matcher=template_matcher, asset_root=asset_root,
        sleep=sleep, clock=clock, model=model, check_interval_seconds=check_interval_seconds,
        end_detector=end_detector, before_attack=before_attack,
    )


def run_weekly(client, *, clock, sleep, on_started, template_matcher, asset_root, battle_sleep):
    """登录和入口结束后才计时，整段周胜使用同一截止时间。"""
    deadline = clock() + ARENA_WEEKLY_SECONDS
    on_started(deadline)
    LOGGER.info('开始决斗场周胜战斗，从本次模块调用起计时 40 分钟，到时结束执行进程')
    battle = dict(timeout_seconds=ARENA_WEEKLY_SECONDS, tap_interval_seconds=0, end_targets=[])
    try:
        with module_scope('arena_weekly'), execution_scope(deadline, clock=clock, sleep=sleep):
            while True:
                run_duel_battle(client, battle, template_matcher=template_matcher,
                                asset_root=asset_root, sleep=battle_sleep, clock=clock)
    except (TimeoutError, subprocess.TimeoutExpired):
        if clock() < deadline:
            raise
    LOGGER.info('决斗场周胜已执行满 40 分钟，结束本次任务')
