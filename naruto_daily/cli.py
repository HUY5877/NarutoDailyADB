from __future__ import annotations

import argparse
from dataclasses import replace
import logging
import sys
import time
from pathlib import Path
from typing import Callable, Sequence

from naruto_daily.common.adb_client import AdbClient, AdbError
from naruto_daily.common.execution import DAILY_TIMEOUT_SECONDS, DailyDeadlineExceeded, execution_scope
from naruto_team_raid import TEAM_RAID_TIMEOUT_SECONDS, RaidLevelMissing
from .config import ConfigError, Settings, load_settings
from .runner import ActionRunner
from .login_service.ldplayer import LDPlayerError, manual_session
from .tasks import TASK_ORDER, TaskError, build_task, task_groups
from naruto_daily.common.visual import VisualError, configure_opencv_threads


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="naruto-daily", description="雷电模拟器固定坐标 ADB 自动化")
    subparsers = parser.add_subparsers(dest="command", required=True)
    check = subparsers.add_parser("check", help="检查配置和设备")
    run = subparsers.add_parser("run", help="执行一个已配置任务")
    run.add_argument("task", choices=(*TASK_ORDER, "ten_tails", "login_only", "all"),
                     help="login 包含登录后的日常，login_only 仅做登录收尾")
    for command in (check, run):
        command.add_argument("--config", type=Path, required=True)
        command.add_argument("--adb-path", type=Path, help="本次使用的 adb.exe 路径，覆盖配置的 adb_path")
        command.add_argument("--serial", help="指定要操作的 ADB 设备，覆盖配置文件的 serial")
    run.add_argument("--practice", action="store_true", help="仅限单独运行 ten_tails，只接受无奖励挑战")
    run.add_argument("--dry-run", action="store_true")
    run.add_argument("--secret-mode", choices=("all", "once", "skip"), default="all",
                     help="有券逐场挑战、只完成今日首胜或不进秘境")
    entry = run.add_mutually_exclusive_group()
    entry.add_argument("--resume-room", action="store_true",
                       help="仅用于 secret_realm，直接从已选好忍者的秘境房间继续")
    entry.add_argument("--from-guide", action="store_true",
                       help="仅用于 secret_realm，从主界面经忍界指引进入，即使每日卡片已完成也会用券")
    run.add_argument("--skip-equipment", action="store_true", help="跳过装备养成和材料扫荡")
    return parser


def _plan(settings: Settings, args) -> list[dict]:
    tasks = dict(settings.tasks)
    if args.skip_equipment:
        tasks.pop("equipment_upgrade", None)
    if args.secret_mode == "skip":
        tasks.pop("secret_realm", None)
    if args.resume_room or args.from_guide:
        handlers = [a for a in tasks.get("secret_realm", []) if a["type"] == "handle_secret_realm"]
        if len(handlers) != 1:
            raise TaskError("指定秘境入口时需要配置且只配置一个 handle_secret_realm 动作")
        if args.from_guide:
            handlers.insert(0, {"type": "enter_secret_realm", "method": "guide",
                                "create_room": handlers[0]["create_room"]})
        tasks["secret_realm"] = handlers
    groups = [name for name in task_groups(args.task) if tasks.get(name)]
    print("计划执行 " + (" → ".join(groups) or "无"))
    if args.task == "login" and len(groups) > 1:
        print("login 包含登录后的日常。仅登录请使用 login_only。")
    if "equipment_upgrade" in groups:
        print("装备材料扫荡可能消耗体力，可用 --skip-equipment 跳过。")
    if "secret_realm" in groups:
        if args.resume_room:
            print("从当前秘境房间继续，不检查每日卡片，不创建房间。请确认房间只有自己。")
        if args.from_guide:
            print("从主界面的忍界指引进入秘境，创建房间。每日卡片已完成也会使用挑战券。")
        direct = args.resume_room or args.from_guide
        first = "本次首次确认领奖" if direct else "今日首胜"
        target = first if args.secret_mode == "once" else "按剩余挑战券逐场挑战"
        hint = "" if direct else "可用 --secret-mode skip 跳过。"
        print(f"秘境目标为{target}，可能消耗挑战券。{hint}")
    return build_task(replace(settings, tasks=tasks), args.task)


def _preflight(settings: Settings, client_factory: Callable[..., AdbClient]) -> tuple[AdbClient, str]:
    discovery = client_factory(settings.adb_path, serial=None)
    try:
        devices = discovery.devices()
    except FileNotFoundError as exc:
        raise AdbError(f"找不到 ADB 程序 {settings.adb_path}，请检查 adb_path 或指定 --adb-path") from exc
    if settings.serial:
        if settings.serial not in devices:
            raise AdbError(f"配置的 ADB 设备不在线：{settings.serial}")
        serial = settings.serial
    else:
        if not devices:
            raise AdbError("没有发现在线的 ADB 设备")
        if len(devices) > 1:
            raise AdbError("发现多个在线 ADB 设备，请明确配置 serial")
        serial = devices[0]
    client = client_factory(settings.adb_path, serial=serial)
    actual = client.screen_size()
    expected = (settings.screen_width, settings.screen_height)
    if actual != expected:
        raise AdbError(f"分辨率不一致：配置为 {expected[0]}x{expected[1]}，设备为 {actual[0]}x{actual[1]}")
    return client, serial


def main(
    argv: Sequence[str] | None = None,
    *,
    client_factory: Callable[..., AdbClient] = AdbClient,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    args = _parser().parse_args(argv)
    try:
        if args.command == "run" and args.practice and args.task != "ten_tails":
            raise TaskError("--practice 只能用于单独运行 ten_tails")
        if args.command == "run" and (args.resume_room or args.from_guide):
            if args.task != "secret_realm" or args.secret_mode == "skip":
                option = "--resume-room" if args.resume_room else "--from-guide"
                raise TaskError(f"{option} 只可用于 run secret_realm，不能和 --secret-mode skip 同用")
        preview = args.command == 'check' or args.dry_run
        settings = load_settings(args.config, preview=preview)
        if not preview:
            configure_opencv_threads()
        if not preview and args.task != "ten_tails":
            from naruto_daily.llm.gateway import initialize_gateway
            from naruto_daily.common.environment import EnvironmentConfigError
            try:
                initialize_gateway()
            except EnvironmentConfigError as error:
                raise ConfigError(str(error)) from None
        settings = replace(settings, adb_path=args.adb_path or settings.adb_path, serial=args.serial or settings.serial)
        client, serial = _preflight(settings, client_factory)
        if args.command == "check":
            print(f"ADB 设备已就绪，分辨率 {settings.screen_width}x{settings.screen_height}")
            return 0
        actions = _plan(settings, args)
        if args.practice:
            actions[0]["practice"] = True
        if args.task in ("all", "login") and not args.dry_run:
            print("完整流程将在 5 秒后开始，按 Ctrl+C 可取消。")
            for _ in range(5):
                sleep(1)
        if not actions:
            print("没有可执行动作，任务未配置或已按选项跳过。")
            return 0
        timeout = TEAM_RAID_TIMEOUT_SECONDS if args.task == "ten_tails" else DAILY_TIMEOUT_SECONDS
        with manual_session(None if args.dry_run else serial), execution_scope(
                time.monotonic() + timeout, sleep=sleep):
            summary = ActionRunner(
                client,
                sleep=sleep,
                dry_run=args.dry_run,
                asset_root=args.config.parent,
                resume_secret_room=args.resume_room,
                user_options={"secretRealmMode": args.secret_mode, "equipmentStamina": not args.skip_equipment},
            ).run(actions)
        mode = "模拟运行" if args.dry_run else "执行完成"
        print(f"{mode}：{summary.action_count} 个动作")
        return 0
    except KeyboardInterrupt:
        print("已停止。")
        return 130
    except (ConfigError, AdbError, TaskError, VisualError, DailyDeadlineExceeded, LDPlayerError,
            RaidLevelMissing) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
