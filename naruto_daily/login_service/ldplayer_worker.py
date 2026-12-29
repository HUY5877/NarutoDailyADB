"""Isolated LDPlayer login and daily worker using the parent's line protocol."""

from __future__ import annotations

import base64
from contextlib import ExitStack, redirect_stdout
from datetime import datetime
import json
import logging
import math
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from typing import Callable, TextIO
from uuid import UUID

from naruto_daily.common.execution import DailyDeadlineExceeded
from naruto_daily.common.module_reporting import module_reporting
from naruto_team_raid import RaidGameExited, RaidLevelMissing, RaidLoginChoiceRequired
from naruto_team_raid.settlement import settlement_reporting

from .log_events import forward_task_logs
from .user_options import parse_user_options, task_timeout_seconds
from .login_types import DEFAULT_LOGIN_TYPE, LOGIN_LABELS, parse_login_type


_MAX_INPUT_BYTES = 16_384
_MAX_PNG_BYTES = 700_000
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_OUTPUT_LOCK = threading.RLock()
# A fixed namespace keeps diagnostics routed when the child runs as __main__.
_capture_logger = logging.LoggerAdapter(
    logging.getLogger('naruto_daily.login_service.ldplayer_worker'), {'backend_only': True},
)


def _load_dependencies():
    # Keep imports lazy: validation failures must not initialize ADB/UI modules.
    from naruto_daily.common.visual import configure_opencv_threads
    from .ldplayer import LDPlayerError, LDPlayerManager
    from .qr_navigation import LoginDevice, fetch_login_qr

    configure_opencv_threads()
    return LDPlayerManager, LDPlayerError, LoginDevice, fetch_login_qr


def _load_daily_session():
    from .daily import DailySession

    return DailySession


def _load_capture_session():
    from .qq_capture import QQCaptureSession
    return QQCaptureSession


def _capture_apps_ready(manager, instance, deadline: float, state_dir: Path,
                        clock: Callable[[], float]) -> bool:
    """Install only absent helpers; failed provisioning retains legacy QQ attempts."""
    if clock() >= deadline:
        raise TimeoutError
    if manager.capture_apps_installed(instance, deadline):
        return True
    raw = os.environ.get('QQ_APK_DOWNLOADS')
    if not raw:
        return False
    from .capture_apks import CAPTURE_PACKAGE, LOGIN_PACKAGE, download_apk, parse_downloads
    from .ldplayer import LDPlayerOwnershipError
    step = '检查应用'
    try:
        missing = manager.missing_capture_apps(instance, deadline)
        if not missing:
            return True
        downloads = parse_downloads(raw)
        for package, name in ((CAPTURE_PACKAGE, '抓号器'), (LOGIN_PACKAGE, '上号器')):
            if package not in missing:
                continue
            step = f'下载{name}'
            _capture_logger.info('当前雷电实例缺少%s，正在下载并安装', name)
            apk = download_apk(downloads[package], state_dir / 'apk-cache', deadline)
            if clock() >= deadline:
                raise TimeoutError
            step = f'安装{name}'
            manager.install_missing_app(instance, apk, package, deadline)
        step = '安装后检查'
        if manager.missing_capture_apps(instance, deadline):
            raise RuntimeError('Missing helpers after install')
        if clock() >= deadline:
            raise TimeoutError
        _capture_logger.info('抓号器和上号器已准备完成')
        return True
    except LDPlayerOwnershipError:
        raise
    except Exception:
        if clock() >= deadline:
            raise TimeoutError from None
        # A download can outlive an instance reassignment. Fallback is safe
        # only while the same task still owns the same live emulator.
        manager.verify_capture_instance(instance, deadline)
        _capture_logger.warning('辅助应用自动补装失败（%s），继续尝试原 QQ 扫码流程', step)
        return False


def _send(stream: TextIO, event: dict[str, object]) -> None:
    # Task logs may originate from a background thread. All protocol events use
    # the same lock so neither a JSON line nor its flush can be interleaved.
    with _OUTPUT_LOCK:
        stream.write(json.dumps(event, separators=(",", ":")) + "\n")
        stream.flush()


def _deadline(value: object, now: float) -> float:
    if not isinstance(value, str):
        raise ValueError
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError
        deadline = parsed.timestamp()
    except (OverflowError, ValueError):
        raise ValueError from None
    if not now < deadline <= now + 600:
        raise ValueError
    return deadline


def _validate(
    message: object, now: float,
) -> tuple[str, float, Path, str, Path, str, float, tuple[int, ...]]:
    if not isinstance(message, dict) or message.get("type") != "start":
        raise ValueError
    task_id = message.get("id")
    try:
        parsed_id = UUID(task_id) if isinstance(task_id, str) else None
    except ValueError:
        raise ValueError from None
    if parsed_id is None or parsed_id.version != 4 or str(parsed_id) != task_id.lower():
        raise ValueError

    strings = [message.get(key) for key in ("consolePath", "template", "stateDir", "package")]
    if any(not isinstance(value, str) for value in strings):
        raise ValueError
    pool_value = message.get("poolIndices", [])
    if (not isinstance(pool_value, list)
            or any(type(index) is not int or index < 0 for index in pool_value)
            or len(set(pool_value)) != len(pool_value)):
        raise ValueError
    pool_indices = tuple(pool_value)
    if (not strings[0].strip() or not strings[2].strip() or not strings[3].strip()
            or not pool_indices and not strings[1].strip()):
        raise ValueError
    command_timeout = message.get("commandTimeout")
    if (not isinstance(command_timeout, (int, float)) or isinstance(command_timeout, bool)
            or not math.isfinite(command_timeout) or command_timeout <= 0):
        raise ValueError

    return (
        task_id.lower(),
        _deadline(message.get("expiresAt"), now),
        Path(strings[0]),
        strings[1],
        Path(strings[2]),
        strings[3],
        float(command_timeout),
        pool_indices,
    )


def _is_timeout(error: BaseException, deadline: float, clock: Callable[[], float], *, allow_message=False) -> bool:
    if isinstance(error, (TimeoutError, subprocess.TimeoutExpired)) or clock() >= deadline:
        return True
    # LDPlayerError deliberately wraps subprocess timeouts. Its messages are
    # fixed locally and are used only to select a safe enum, never as output.
    message = str(error).lower() if allow_message else ""
    return "timed out" in message or "timeout" in message or "deadline" in message


def _is_execution_timeout(error: BaseException, deadline: float, clock: Callable[[], float]) -> bool:
    # A socket/ADB timeout is not evidence that the whole daily budget expired.
    return isinstance(error, DailyDeadlineExceeded) or clock() >= deadline


def _daily_options(message: dict[str, object], main_task: str | None) -> tuple[Path, float] | None:
    has_path = "dailyConfigPath" in message
    has_timeout = "dailyTimeoutSeconds" in message
    if not has_path and not has_timeout:
        return None
    if not has_path or not has_timeout:
        raise ValueError
    path, timeout = message["dailyConfigPath"], message["dailyTimeoutSeconds"]
    if not isinstance(path, str) or not path.strip() or not Path(path).is_absolute():
        raise ValueError
    if (not isinstance(timeout, (int, float)) or isinstance(timeout, bool)
            or not math.isfinite(timeout) or not 1 <= timeout <= 86_400):
        raise ValueError
    return Path(path), min(float(timeout), task_timeout_seconds(main_task))


def main(
    *,
    input_stream=None,
    output_stream: TextIO | None = None,
    clock: Callable[[], float] = time.time,
    use_watchdog: bool = True,
) -> int:
    input_stream = sys.stdin.buffer if input_stream is None else input_stream
    output_stream = sys.stdout if output_stream is None else output_stream
    watchdog = threading.Timer(10, lambda: os._exit(1)) if use_watchdog else None
    if watchdog is not None:
        watchdog.daemon = True
        watchdog.start()

    try:
        raw = input_stream.readline(_MAX_INPUT_BYTES + 1)
        if not raw or len(raw) > _MAX_INPUT_BYTES:
            raise ValueError
        message = json.loads(raw)
        (
            task_id, deadline, console_path, template, state_dir, package,
            command_timeout, pool_indices,
        ) = _validate(message, clock())
        user_options = parse_user_options(message.get("userOptions", {}))
        daily_options = _daily_options(message, user_options.get("mainTask"))
        login_type = parse_login_type(message.get("loginType", DEFAULT_LOGIN_TYPE))
        if watchdog is not None:
            watchdog.cancel()
    except Exception:
        if watchdog is not None:
            watchdog.cancel()
        try:
            _send(output_stream, {"type": "error", "code": "configuration_error"})
        except Exception:
            pass
        return 1

    phase = "configuration"
    log_context = ExitStack()
    refresh_requests = None
    capture_session = None
    local_auth = None
    try:
        # Capture ordinary prints across imports, navigation and daily execution;
        # structured logs retain the original protocol stream captured above.
        log_context.enter_context(redirect_stdout(sys.stderr))
        log_context.enter_context(forward_task_logs(
            lambda event: _send(output_stream, event), diagnostic_stream=sys.stderr,
        ))
        Manager, DriverError, LoginDevice, fetch_login_qr = _load_dependencies()
        if daily_options is not None:
            from naruto_daily.llm.gateway import initialize_gateway
            initialize_gateway()
        manager_options = dict(
            console_path=console_path,
            template=template,
            state_dir=state_dir,
            command_timeout=command_timeout,
        )
        if pool_indices:
            manager_options["pool_indices"] = pool_indices
        manager = Manager(**manager_options)

        phase = "emulator"
        _send(output_stream, {"type": "stage", "status": "starting_emulator"})
        instance = manager.allocate(task_id, deadline)
        serial = manager.start(instance, deadline)

        if daily_options is not None:
            log_context.enter_context(module_reporting(
                lambda event: _send(output_stream, {**event, 'serial': serial}),
            ))

        daily_session = None
        if daily_options is not None:
            phase = "configuration"
            # The protocol stream is captured above; legacy task imports and
            # prints must never become JSON events on the parent's stdout pipe.
            with redirect_stdout(sys.stderr):
                DailySession = _load_daily_session()
                daily_session = DailySession(
                    config_path=daily_options[0], adb_path=manager.adb_path,
                    serial=serial, command_timeout=command_timeout,
                    user_options=user_options,
                    **({'game_package': package} if user_options.get('mainTask') == 'team_raid' else {}),
                )

        if (daily_session is not None and login_type in ('android_qq', 'ios_qq')
                and _capture_apps_ready(manager, instance, deadline, state_dir, clock)):
            phase = 'configuration'
            device = LoginDevice(manager.adb_path, serial, deadline, command_timeout,
                                 game_package=package, login_type=login_type)
            CaptureSession = _load_capture_session()
            capture_session = CaptureSession(
                device, user_id=message.get('captureUserId'), task_id=task_id,
                attempt_id=message.get('captureAttemptId'), database_url=os.environ.get('DATABASE_URL'),
                api_base=os.environ.get('QQ_CAPTURE_API_BASE'), clock=clock,
            )
            phase = 'qr'
            _send(output_stream, {'type': 'stage', 'status': 'preparing_qr'})
            if message.get('localRaidLogin') is True:
                from .raid_test_login import read_authorization
                local_auth = read_authorization(message.get('captureUserId'), login_type, user_options, clock())
            if local_auth is None:
                png = capture_session.prepare()
            else:
                logging.getLogger('naruto_daily').info('使用本机测试授权登录安卓 QQ，团本仅做无奖励练习')
        else:
            phase = "game"
            _send(output_stream, {"type": "stage", "status": "opening_game"})
            manager.launch_game(instance, package, deadline)

            phase = "qr"
            _send(output_stream, {"type": "stage", "status": "preparing_qr"})
            device = LoginDevice(manager.adb_path, serial, deadline, command_timeout, game_package=package, login_type=login_type)
            # Every new game launch must select this task's channel. A restored
            # OAuth page cannot prove which Android/iOS channel created it.
            png = fetch_login_qr(device, require_channel_selection=True)
        local_raid = local_auth is not None
        if not local_raid:
            if (not isinstance(png, bytes) or not png.startswith(_PNG_SIGNATURE)
                    or len(png) > _MAX_PNG_BYTES):
                raise ValueError
            _send(output_stream, {"type": "qr", "png": base64.b64encode(png).decode("ascii")})
        if daily_session is not None:
            phase = "login"
            on_wait = None
            if local_auth is None and message.get('refreshQueueKey') and os.environ.get('REDIS_URL'):
                from .refresh import RefreshRequests
                from .qr_navigation import refresh_login_qr
                refresh_requests = RefreshRequests(os.environ['REDIS_URL'], message['refreshQueueKey'], task_id)

                def on_wait(is_authorized):
                    request_id = refresh_requests.poll()
                    if request_id is None:
                        return
                    if is_authorized():
                        return
                    _send(output_stream, {'type': 'refreshing', 'requestId': request_id})
                    logging.getLogger(__name__).info('收到本任务的刷新指令，重新获取%s登录二维码', LOGIN_LABELS[login_type])
                    replacement = refresh_login_qr(device, is_authorized=is_authorized)
                    if replacement is not None:
                        _send(output_stream, {'type': 'qr', 'requestId': request_id,
                                              'png': base64.b64encode(replacement).decode('ascii')})

            if capture_session is not None:
                if local_auth is None:
                    authorization = capture_session.wait(
                        refresh_requests=refresh_requests, publish=lambda event: _send(output_stream, event),
                    )
                    _send(output_stream, {'type': 'scan_captured'})
                # Receiving a database row is not game authorization. The same
                # instance must return to the game through the selected channel.
                capture_session.prepare_login()
                phase = "game"
                manager.launch_game(instance, package, deadline)
                phase = "login"
                if local_auth is None:
                    capture_session.inject(authorization)
                else:
                    daily_session.local_raid_login = True
                    capture_session.inject(local_auth, local_raid=True)
                    local_auth = None
            with redirect_stdout(sys.stderr):
                if on_wait is None or capture_session is not None:
                    daily_session.wait_for_authorization(deadline)
                else:
                    daily_session.wait_for_authorization(deadline, on_wait=on_wait)
            if clock() >= deadline:
                raise TimeoutError
            phase = "login_finish"
            deadline = clock() + daily_options[1]
            _send(output_stream, {"type": "authorized", "executionDeadline": deadline})
            with redirect_stdout(sys.stderr):
                daily_session.finish_login(deadline)
            if clock() >= deadline:
                raise DailyDeadlineExceeded("任务已超过截止时间")
            _send(output_stream, {"type": "logged_in"})

            phase = "daily"
            if (user_options.get('mainTask') == 'team_raid' and not local_raid
                    and message.get('notifyRaidSettlement') is True):
                log_context.enter_context(settlement_reporting(
                    lambda jpeg: _send(output_stream, {
                        'type': 'raid_settlement', 'jpeg': base64.b64encode(jpeg).decode('ascii'),
                    }),
                ))
            with redirect_stdout(sys.stderr):
                if user_options.get('mainTask') == 'arena_weekly':
                    def arena_started(battle_deadline):
                        nonlocal deadline
                        deadline = battle_deadline
                        _send(output_stream, {'type': 'arena_started', 'executionDeadline': deadline})
                    action_count = daily_session.run_daily(deadline, on_arena_started=arena_started)
                elif local_raid:
                    try:
                        action_count = daily_session.run_daily(deadline)
                    except RaidGameExited:
                        # 仅本机无奖励练习重登一次，不换实例、不续期、不重复上报登录结果。
                        cutoff = daily_session.reserve_raid_retry(deadline)
                        if cutoff is None:
                            raise
                        local_auth = read_authorization(message.get('captureUserId'), login_type, user_options, clock())
                        if local_auth is None:
                            raise
                    # 先释放异常堆栈中的战斗画面，再重开游戏。
                    if local_auth is not None:
                        logging.getLogger('naruto_daily').warning('团本游戏进程已退出，使用本机授权重新登录一次')
                        device.deadline = cutoff
                        capture_session.prepare_login()
                        manager.launch_game(instance, package, cutoff)
                        capture_session.inject(local_auth, local_raid=True)
                        local_auth = None
                        daily_session.wait_for_authorization(cutoff)
                        daily_session.finish_login(cutoff)
                        action_count = daily_session.run_daily(deadline)
                else:
                    action_count = daily_session.run_daily(deadline)
            if clock() >= deadline and user_options.get('mainTask') != 'arena_weekly':
                raise DailyDeadlineExceeded("任务已超过截止时间")
            if type(action_count) is not int or action_count < 0:
                raise ValueError
            _send(output_stream, {"type": "daily_completed", "actionCount": action_count})
        return 0
    except Exception as error:
        # Full traceback stays in the task's local stderr stream. The browser
        # receives only sanitized exception summaries, never traceback frames.
        logging.getLogger("naruto_daily").exception("执行阶段 %s 失败", phase)
        if phase == "configuration":
            code = "configuration_error"
        elif phase == "login":
            code = "login_timeout" if _is_timeout(error, deadline, clock) else "login_failed"
        elif isinstance(error, RaidLoginChoiceRequired):
            # 练习闪退重登时已进入 daily 阶段，同一遮挡仍需给出具体原因。
            code = "raid_login_choice"
        elif isinstance(error, RaidLevelMissing):
            code = "raid_level_missing"
        elif phase == "login_finish":
            code = "login_finish_timeout" if _is_execution_timeout(error, deadline, clock) else "login_finish_failed"
        elif phase == "daily":
            code = "daily_timeout" if _is_execution_timeout(error, deadline, clock) else "daily_failed"
        elif _is_timeout(error, deadline, clock, allow_message=phase == "qr" or isinstance(error, DriverError)):
            code = "command_timeout"
        elif phase == "emulator" and isinstance(error, DriverError):
            code = "emulator_start_failed"
        elif phase == "game" and isinstance(error, DriverError):
            code = "game_launch_failed"
        elif phase == "qr":
            code = "qr_not_found"
        else:
            code = "unexpected_error"
        try:
            _send(output_stream, {"type": "error", "code": code})
        except Exception:
            pass
        return 1
    finally:
        if refresh_requests is not None:
            refresh_requests.close()
        log_context.close()
        if watchdog is not None:
            watchdog.cancel()


if __name__ == "__main__":
    raise SystemExit(main())
