"""在扫码任务绑定的设备中复用已有登录收尾和日常动作。"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import logging
import math
from pathlib import Path
import subprocess
import sys
import time
from typing import Callable, Sequence

from naruto_daily.common.adb_client import AdbClient, CommandResult
from naruto_daily.common.execution import DailyDeadlineExceeded, current_phase_execution, execution_scope
from naruto_daily.common.module_reporting import module_scope
from naruto_daily.common.recognition import ImageRecognition
from naruto_daily.common.visual import VisualError, _decode_png, find_template_in_png
from naruto_daily.config import ConfigError, load_settings
from naruto_daily.login import popups
from naruto_daily.runner import ActionRunner
from naruto_daily.tasks import build_all
from naruto_weekly.battle import run_weekly
from .user_options import UserOptions, parse_user_options


LOGGER = logging.getLogger("naruto_daily")


def _login_frame(png):
    try:
        return _decode_png(png)
    except VisualError:
        return None


def _templates(value):
    if isinstance(value, dict):
        template = value.get("template")
        if isinstance(template, str):
            yield template
        yield from value.get("alternate_templates", [])
        for child in value.values():
            yield from _templates(child)
    elif isinstance(value, list):
        for child in value:
            yield from _templates(child)


class _StartGameClient:
    """点击开始游戏前检查公告，点击后按任务检查登录遮挡。"""

    def __init__(self, client, screenshot: Callable[[], bytes], after_start: Callable[[], bytes]):
        self._client = client
        self._screenshot = screenshot
        self._after_start = after_start

    def __getattr__(self, name):
        return getattr(self._client, name)

    def screenshot(self):
        return self._screenshot()

    def tap(self, *args, **kwargs):
        result = self._client.tap(*args, **kwargs)
        self._screenshot = self._after_start
        return result


class DailySession:
    def __init__(
        self, config_path: Path, adb_path: Path, serial: str, command_timeout: float,
        *, clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        run_subprocess: Callable = subprocess.run,
        template_matcher: Callable = find_template_in_png,
        user_options: UserOptions | None = None,
        game_package: str | None = None,
    ):
        if not isinstance(serial, str) or not serial.strip():
            raise ValueError("日常任务必须指定已绑定的 ADB serial")
        if (isinstance(command_timeout, bool) or not isinstance(command_timeout, (int, float))
                or not math.isfinite(command_timeout) or command_timeout <= 0):
            raise ValueError("ADB 命令超时必须是有限正数")
        self.config_path = Path(config_path).resolve()
        self.asset_root = self.config_path.parent
        self.settings = load_settings(self.config_path)
        self.user_options = parse_user_options({} if user_options is None else user_options)
        self._login_actions = deepcopy(self.settings.tasks["login"])
        if not self._login_actions or self._login_actions[0]['type'] != 'required_template_tap':
            raise ConfigError('扫码登录必须以 required_template_tap 配置开始游戏按钮')
        self._announcement_target = next((
            target for action in self._login_actions if action['type'] == 'popup_cleanup'
            for target in action['targets']
            if Path(target['template']).name == 'announcement_close.png'
        ), None)
        main_task = self.user_options.get('mainTask', 'daily')
        if main_task == 'daily':
            tasks = self.settings.tasks.copy()
            if not self.user_options['equipmentStamina']:
                tasks['equipment_upgrade'] = []
                LOGGER.info("已按用户设置跳过装备栏体力刷取（扫荡、合成、装备和进阶）")
            if self.user_options['secretRealmMode'] == 'skip':
                tasks['secret_realm'] = []
                LOGGER.info('已按用户设置跳过整个秘境探险线路，继续其余日常')
            actions = build_all(replace(self.settings, tasks=tasks))
            self._daily_actions = actions[len(self._login_actions):]
        else:
            # 周胜、团本只共用登录收尾，各自独立执行。配置缺失时不能回退到日常。
            task, title = (('ten_tails', '团队副本') if main_task == 'team_raid'
                           else ('arena_weekly', '决斗场周胜'))
            entry = self.settings.tasks.get(task)
            if not entry:
                raise ConfigError(f'缺少{title} tasks.{task} 入口动作，请更新配置文件')
            self._daily_actions = deepcopy(entry)
        main_actions = [action for action in self._login_actions if action["type"] == "return_to_main"]
        if not main_actions:
            raise ConfigError("扫码登录收尾必须包含 return_to_main 以确认进入主界面")
        self._main_marker = main_actions[-1]["main_page_marker"]
        for template in set(_templates([*self._login_actions, *self._daily_actions])):
            if not (self.asset_root / template).is_file():
                raise ConfigError(f"日常任务模板不存在：{template}")
        self._clock = clock
        self._sleep_impl = sleep
        self._run_subprocess = run_subprocess
        self._template_matcher = template_matcher
        self._command_timeout = float(command_timeout)
        self._deadline: float | None = None
        self._authorized = False
        self.local_raid_login = False
        self._logged_in = False
        self.client = AdbClient(Path(adb_path), serial=serial, game_package=game_package,
                                run_command=self._run_text, run_binary=self._run_binary)

    def _set_deadline(self, deadline: float) -> None:
        if (isinstance(deadline, bool) or not isinstance(deadline, (int, float))
                or not math.isfinite(deadline)):
            raise ValueError("日常任务截止时间必须是有限时间戳")
        self._deadline = float(deadline)
        self._remaining()

    def _remaining(self) -> float:
        if self._deadline is None:
            raise RuntimeError("日常任务尚未设置截止时间")
        remaining = self._deadline - self._clock()
        if remaining <= 0:
            raise DailyDeadlineExceeded("任务已超过截止时间")
        return remaining

    def _run(self, command: Sequence[str], *, text: bool):
        daily_remaining = self._remaining()
        budget = current_phase_execution()
        budget_remaining = budget.remaining() if budget is not None else daily_remaining
        timeout = min(self._command_timeout, daily_remaining, budget_remaining)
        kwargs = dict(capture_output=True, timeout=timeout,
                      creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
        if text:
            kwargs.update(text=True, encoding="utf-8", errors="replace")
        try:
            result = self._run_subprocess(command, **kwargs)
        except subprocess.TimeoutExpired as exc:
            if budget is None:
                raise
            self._remaining()
            if budget is not None:
                budget.remaining()
                if budget_remaining <= timeout:
                    budget.raise_deadline_exceeded("执行时限已到，已终止 ADB 命令")
            if daily_remaining <= timeout:
                raise DailyDeadlineExceeded("任务已超过截止时间") from exc
            raise
        self._remaining()
        return result

    def _run_text(self, command: Sequence[str]) -> CommandResult:
        result = self._run(command, text=True)
        return CommandResult(result.returncode, result.stdout, result.stderr)

    def _run_binary(self, command: Sequence[str]) -> tuple[int, bytes, bytes]:
        result = self._run(command, text=False)
        return result.returncode, result.stdout, result.stderr

    def _sleep(self, seconds: float) -> None:
        remaining = self._remaining()
        self._sleep_impl(min(float(seconds), remaining))
        self._remaining()

    def _match(self, *args, **kwargs):
        self._remaining()
        result = self._template_matcher(*args, **kwargs)
        self._remaining()
        return result

    def _runner(self) -> ActionRunner:
        return ActionRunner(self.client, sleep=self._sleep, template_matcher=self._match,
                            asset_root=self.asset_root, user_options=self.user_options)

    def _dismiss_login_announcement(self, png: bytes) -> bool:
        if self._announcement_target is None:
            return False
        return popups.dismiss_announcement(
            self.client, png, target=self._announcement_target,
            template_matcher=self._match, asset_root=self.asset_root, sleep=self._sleep,
        )

    def _login_screenshot(self) -> bytes:
        self._remaining()
        png = self.client.screenshot()
        self._remaining()
        frame = _login_frame(png) if png else None
        # 微信页面仍由扫码流程处理；公告目标只适用于游戏横屏。
        if frame is None or frame.shape[0] > frame.shape[1]:
            return png
        images = ImageRecognition(self.client, self._match, self.asset_root, self._sleep)
        center, _ = images.match(png, self._login_actions[0], timeout_seconds=self._remaining())
        if center is None and self._dismiss_login_announcement(png):
            # 公告仅作为未识别开始游戏时的回退；处理后重新截图再识别按钮。
            png = self.client.screenshot()
            self._remaining()
        return png

    def wait_for_authorization(self, deadline: float, *, on_wait=None) -> None:
        """只以开始游戏按钮确认扫码授权，按钮操作留给登录收尾。"""
        with execution_scope(deadline, clock=self._clock, sleep=self._sleep_impl):
            self._authorized = False
            self._logged_in = False
            self._set_deadline(deadline)
            target = self._login_actions[0]
            images = ImageRecognition(self.client, self._match, self.asset_root, self._sleep)
            LOGGER.info("已提交本机测试授权，等待游戏显示开始游戏按钮" if self.local_raid_login else
                        "等待手机扫码确认；识别到开始游戏按钮才结束二维码等待")
            def observed():
                self._remaining()
                png = self.client.screenshot()
                frame = _login_frame(png)
                # 微信二维码、过期提示和加载页保持竖屏，不能套用游戏横屏检测区域。
                # 继续交给刷新回调和原截止时间；恢复横屏后再确认扫码授权。
                if frame is not None and frame.shape[0] > frame.shape[1]:
                    return False
                center, _ = images.match(png, target, timeout_seconds=self._remaining())
                if center is not None:
                    self._remaining()
                    self._authorized = True
                    LOGGER.info("游戏已接受本机测试授权，识别到开始游戏按钮" if self.local_raid_login else
                                "已确认扫码授权，识别到开始游戏按钮，立即结束二维码等待")
                    return True
                if frame is not None:
                    self._dismiss_login_announcement(png)
                return False

            while True:
                if observed():
                    return
                if on_wait is not None:
                    on_wait(observed)
                    if self._authorized:
                        return
                # A missing QR alone is not evidence: loading, cancellation and
                # network errors must not be mistaken for successful authorization.
                self._sleep(min(0.5, self._remaining()))

    def _raid_login_screenshot(self) -> bytes:
        from naruto_team_raid import RaidLoginChoiceRequired
        from naruto_team_raid.vision import stocking_choice

        png = self.client.screenshot()
        if stocking_choice(_login_frame(png)):
            self._sleep(1)
            png = self.client.screenshot()
            if stocking_choice(_login_frame(png)):
                raise RaidLoginChoiceRequired("登录后等待玩家选择圣诞袜，未代选")
        return png

    def finish_login(self, deadline: float) -> None:
        """授权后沿用日常总截止时间等待加载、清弹窗并确认主界面。"""
        with execution_scope(deadline, clock=self._clock, sleep=self._sleep_impl):
            if not self._authorized:
                raise RuntimeError("必须先完成扫码授权")
            self._logged_in = False
            self._set_deadline(deadline)
            actions = deepcopy(self._login_actions)
            # 开始游戏与后续清理共用扫码后的日常总截止时间。
            actions[0]['timeout_seconds'] = self._remaining()
            LOGGER.info("开始%s登录收尾，执行登录收尾动作；外围剩余时间 %.2f 秒",
                        "本机授权" if self.local_raid_login else "扫码", max(0.0, deadline - self._clock()))
            runner = self._runner()
            after_start = (self._raid_login_screenshot if self.user_options.get('mainTask') == 'team_raid'
                           else self.client.screenshot)
            runner.client = _StartGameClient(self.client, self._login_screenshot, after_start)
            runner.run(actions)
            LOGGER.info("登录收尾动作已完成，额外复核主界面；外围剩余时间 %.2f 秒", max(0.0, deadline - self._clock()))
            images = ImageRecognition(runner.client, self._match, self.asset_root, self._sleep)
            with module_scope('return_to_main'):
                images.wait_for(self._main_marker, timeout_seconds=self._remaining(), poll_seconds=1)
            self._remaining()
            self._logged_in = True

    def wait_for_login(self, deadline: float) -> None:
        """兼容原调用者，在同一预算内完成授权和登录收尾。"""
        self.wait_for_authorization(deadline)
        self.finish_login(deadline)

    def reserve_raid_retry(self, deadline: float, *, battle_retries: int | None = None) -> float | None:
        """本机练习只重登一次。没有时间开新局时，只尝试回到刚才的战场。"""
        if not self.local_raid_login or self.user_options.get('mainTask') != 'team_raid':
            return None
        from naruto_team_raid.raid import MIN_BATTLE_SECONDS
        action, = self._daily_actions
        retries = action.get('max_retries', 2)
        now = self._clock()
        cutoff = min(now + 180, deadline - MIN_BATTLE_SECONDS - action['match_wait_seconds'])
        if battle_retries is not None:
            retries = min(retries, battle_retries)
        if retries <= 0:
            return None
        retry = dict(action, max_retries=retries - 1)
        if battle_retries is not None and cutoff < now + 180 and now + 180 < deadline:
            # 已经在战场里，不需要再预留排队和整场战斗的时间。总截止时间不变。
            LOGGER.info('团本剩余 %.0f 秒，重登后只尝试续战，不匹配新队伍', deadline - now)
            retry['rejoin_only'] = True
            cutoff = now + 180
        if cutoff <= now:
            return None
        self._daily_actions = [retry]
        return cutoff

    def run_daily(self, deadline: float, *, on_arena_started=None) -> int:
        """执行所选线路的登录后动作，默认完整日常，始终使用同一设备。"""
        with execution_scope(deadline, clock=self._clock, sleep=self._sleep_impl):
            if not self._logged_in:
                raise RuntimeError("必须先完成扫码登录并确认主界面")
            self._set_deadline(deadline)
            actions = self._daily_actions
            if self.local_raid_login:
                if self.user_options.get('mainTask') != 'team_raid':
                    raise ValueError('测试练习只适用于团队副本')
                actions = [dict(action, practice=True) for action in actions]
            summary = self._runner().run(actions)
            self._remaining()
        if self.user_options.get('mainTask') == 'arena_weekly':
            def arena_started(battle_deadline):
                self._set_deadline(battle_deadline)
                if on_arena_started is not None:
                    on_arena_started(battle_deadline)

            run_weekly(self.client, on_started=arena_started, clock=self._clock,
                       sleep=self._sleep_impl, battle_sleep=self._sleep,
                       template_matcher=self._match, asset_root=self.asset_root)
        return summary.action_count
