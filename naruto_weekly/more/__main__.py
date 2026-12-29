"""运行示例：python -m naruto_weekly.more auto --config config.example.json"""
import argparse
from dataclasses import replace
import logging
from pathlib import Path
import subprocess
import sys

from naruto_daily.cli import _preflight
from naruto_daily.common.adb_client import AdbClient, AdbError
from naruto_daily.common.visual import VisualError, configure_opencv_threads
from naruto_daily.config import ConfigError, Settings, load_settings
from naruto_daily.login_service.ldplayer import LDPlayerError, manual_session
from .rules import RULES
from .runner import match_limit, run_more


def main(argv=None):
    parser = argparse.ArgumentParser(description='决斗场更多玩法。请先登录游戏，安卓画面为 1920×1080。')
    parser.add_argument('mode', choices=('auto', 'claim', *RULES),
                        help='auto 按日历选，claim 只领周宝箱。' +
                        '，'.join(f'{key} {rule.title}' for key, rule in RULES.items()))
    parser.add_argument('--max-matches', type=int, help='局数上限，自动默认 40 局，指定玩法默认 1 局')
    parser.add_argument('--config', type=Path, help='可选的项目配置文件，只使用设备配置')
    parser.add_argument('--adb-path', type=Path, help='ADB 路径，优先于配置，默认从 PATH 找 adb')
    parser.add_argument('--serial', help='ADB 设备序列号，优先于配置')
    parser.add_argument('--dry-run', action='store_true', help='只列规则和上限，不连接设备')
    args = parser.parse_args(argv)
    try:
        limit = match_limit(args.mode, args.max_matches)
    except ValueError as exc:
        parser.error(str(exc))
    print(f'先核对每周任务，最多新开 {limit} 局。21 档都领完就停止。')
    if args.dry_run:
        for key, rule in RULES.items():
            if limit and args.mode in ('auto', key):
                print(f'{rule.title}，单回合 {rule.round_seconds} 秒，挑战条件为{rule.challenge}')
        return 0

    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s', datefmt='%H:%M:%S')
    try:
        configure_opencv_threads()
        settings = (load_settings(args.config, preview=True) if args.config
                    else Settings(Path('adb'), None, 1920, 1080, {}))
        settings = replace(settings, adb_path=args.adb_path or settings.adb_path,
                           serial=args.serial or settings.serial)
        client, serial = _preflight(settings, AdbClient)
        with manual_session(serial):
            summary = run_more(client, args.mode, max_matches=limit)
        result = '已核实 21/21 档全部领取' if summary.complete else '周积分尚未满 2100'
        print(f'本次完成 {summary.matches} 局，{result}。')
        return 0
    except KeyboardInterrupt:
        print('已停止。')
        return 130
    except (ConfigError, AdbError, VisualError, LDPlayerError, TimeoutError, subprocess.TimeoutExpired) as exc:
        print(f'已停止，{exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
