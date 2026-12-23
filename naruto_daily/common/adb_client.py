from __future__ import annotations

import logging
import re
import socket
import struct
import subprocess
import time
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence
from .execution import (
    DailyDeadlineExceeded, PhaseDeadlineExceeded, check_execution, current_execution, current_phase_execution,
    execution_phase_scope,
)
from .input_logging import log_adb_input
from .adb_server_lock import battle_server_lock


class AdbError(RuntimeError):
    """ADB 命令失败或返回内容无法使用。"""


class AdbScreenshotInterrupted(AdbError):
    """screencap 以 -1 退出，且没有给出设备错误信息。"""


class AdbServerConnectionError(AdbError):
    """战斗命令未连接到主机 ADB 服务，可以在本批输入结束后检查服务。"""


_SERVER_CONNECTION_ERRORS = (
    'cannot connect to daemon', 'cannot start server on remote host',
    'could not read ok from adb server', 'failed to start daemon', "adb server didn't ack",
)


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str


CommandRunner = Callable[[Sequence[str]], CommandResult]
BinaryRunner = Callable[[Sequence[str]], tuple[int, bytes, bytes]]


def _check_command_deadline(returncode: int) -> None:
    try:
        check_execution()
    except PhaseDeadlineExceeded:
        # Preserve a known ADB failure for the caller instead of treating it
        # as a recoverable phase timeout. The daily deadline still propagates.
        if returncode == 0:
            raise


def _run_subprocess(command: Sequence[str]) -> CommandResult:
    completed = _bounded_subprocess(command, text=True, encoding="utf-8", errors="replace")
    return CommandResult(completed.returncode, completed.stdout, completed.stderr)


def _run_subprocess_binary(command: Sequence[str]) -> tuple[int, bytes, bytes]:
    # 本地直接运行时也给普通截图设上限。显式阶段使用自己的截止时间，
    # 扫码服务注入的执行器则自行管理每条命令的超时和错误类型。
    budget = current_execution()
    if current_phase_execution() is None and (budget is None or budget.remaining() > 20):
        completed = subprocess.run(command, capture_output=True, timeout=20)
    else:
        completed = _bounded_subprocess(command)
    return completed.returncode, completed.stdout, completed.stderr


def _bounded_subprocess(command: Sequence[str], **kwargs):
    budget = current_execution()
    if budget is None:
        return subprocess.run(command, capture_output=True, **kwargs)
    try:
        result = subprocess.run(command, capture_output=True, timeout=budget.remaining(), **kwargs)
    except subprocess.TimeoutExpired as exc:
        if current_phase_execution() is None:
            raise DailyDeadlineExceeded("执行总时限已到，已终止 ADB 命令") from exc
        try:
            budget.raise_deadline_exceeded("执行时限已到，已终止 ADB 命令")
        except TimeoutError as deadline_error:
            raise deadline_error from exc
    _check_command_deadline(result.returncode)
    return result


class AdbClient:
    def __init__(
        self,
        adb_path: Path,
        serial: str | None = None,
        run_command: CommandRunner = _run_subprocess,
        run_binary: BinaryRunner = _run_subprocess_binary,
        *,
        game_package: str | None = None,
    ):
        self.adb_path = Path(adb_path)
        self.serial = serial
        self.game_package = game_package
        self._run_command = run_command
        self._run_binary = run_binary
        self._screen_size: tuple[int, int] | None = None
        self._raw_capture_available = True
        self._battle_reader = None
        self._restart_battle_capture = None
        self._room_capture = False

    def _command(self, *arguments: str, use_serial: bool = True,
                 server_host: str | None = None) -> CommandResult:
        check_execution()
        command = [str(self.adb_path)]
        if server_host is not None:
            command.extend(['-H', server_host, '-P', '5037'])
        if use_serial and self.serial:
            command.extend(["-s", self.serial])
        command.extend(arguments)
        with log_adb_input(self.serial, arguments):
            result = self._run_command(command)
            _check_command_deadline(result.returncode)
            if result.returncode != 0:
                detail = result.stderr.strip() or result.stdout.strip() or f"exit code {result.returncode}"
                if server_host == '127.0.0.1' and any(
                        message in detail.lower() for message in _SERVER_CONNECTION_ERRORS):
                    raise AdbServerConnectionError(f"ADB 战斗连接失败：{detail}")
                raise AdbError(f"ADB 命令执行失败：{detail}")
        return result

    def devices(self) -> list[str]:
        output = self._command("devices", use_serial=False).stdout
        devices = []
        for line in output.splitlines()[1:]:
            fields = line.split()
            if len(fields) >= 2 and fields[1] == "device":
                devices.append(fields[0])
        return devices

    def screen_size(self) -> tuple[int, int]:
        if self._screen_size is not None:
            check_execution()
            return self._screen_size
        output = self._command("shell", "wm", "size").stdout
        # 安卓设置了覆盖分辨率时，截图和 input 的坐标系使用覆盖值。
        match = re.search(r"Override size:\s*(\d+)x(\d+)", output)
        if not match:
            match = re.search(r"Physical size:\s*(\d+)x(\d+)", output)
        if not match:
            match = re.search(r"(\d+)x(\d+)", output)
        if not match or min(int(match[1]), int(match[2])) <= 0:
            raise AdbError(f"无法解析屏幕尺寸：{output.strip()!r}")
        self._screen_size = int(match.group(1)), int(match.group(2))
        return self._screen_size

    def tap(self, x: int, y: int) -> None:
        self._command("shell", "input", "tap", str(x), str(y))

    def game_running(self) -> bool | None:
        """只认绑定设备上的游戏主进程。读不到完整进程表时保持未知。"""
        if not self.serial or not self.game_package:
            return None
        try:
            with execution_phase_scope(2):
                text = self._command('shell', 'ps', '-A', '-o', 'NAME').stdout
        except (PhaseDeadlineExceeded, subprocess.TimeoutExpired, AdbError):
            check_execution()
            return None
        names = text.split()
        if not names or names[0] != 'NAME' or 'system_server' not in names:
            return None
        return self.game_package in names

    def android_memory_mib(self) -> tuple[int, int] | None:
        """安卓总内存和可用内存，包含可回收缓存。旧内核可能没有 MemAvailable。"""
        try:
            with execution_phase_scope(2):
                text = self._command('shell', 'cat', '/proc/meminfo').stdout
        except (PhaseDeadlineExceeded, subprocess.TimeoutExpired, AdbError):
            check_execution()
            return None
        values = dict(re.findall(r'^(MemTotal|MemAvailable):[ \t]+(\d+)[ \t]+kB\s*$', text, re.M))
        total = int(values.get('MemTotal', 0))
        available = int(values.get('MemAvailable', -1))
        if not 0 <= available <= total or total < 1024:
            return None
        return total // 1024, available // 1024

    def battle_tap(self, x: int, y: int) -> None:
        # A numeric -H makes adb return on connection failure instead of
        # launching a second local server. Plain tap keeps its original path.
        self._command('shell', 'input', 'tap', str(x), str(y), server_host='127.0.0.1')

    def ensure_battle_adb_server(self) -> None:
        """只检查一次服务；能连接则复用，不能连接才显式启动，不重放点击。"""
        check_execution()
        budget = current_execution()
        with battle_server_lock():
            check_execution()
            timeout = min(1.0, budget.remaining()) if budget else 1.0
            try:
                connection = socket.create_connection(('127.0.0.1', 5037), timeout=timeout)
            except OSError:
                check_execution()
                logging.getLogger(__name__).warning('丰饶战斗的 ADB 5037 无法连接，启动一次服务')
                self._command('start-server', use_serial=False, server_host='localhost')
            else:
                connection.close()
                check_execution()
                logging.getLogger(__name__).warning('ADB 5037 仍可连接，跳过本批失败点击，继续下一批')
            check_execution()

    def battle_taps(self, points):
        """按调用方的战斗坐标创建高速通道，不支持时返回普通点击回退标记。"""
        from .fast_duel_tap import fast_duel_taps

        return fast_duel_taps(self, points)

    def duel_taps(self, points):
        """保留原决斗场调用入口。"""
        return self.battle_taps(points)

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int) -> None:
        self._command("shell", "input", "swipe", str(x1), str(y1), str(x2), str(y2), str(duration_ms))

    def back(self) -> None:
        self._command("shell", "input", "keyevent", "4")

    def _capture_raw(self, command):
        """单次截图卡住不能占满日常总时限，也不能覆盖调用方更短的截止时间。"""
        seconds = 3
        parent = current_execution()
        if parent is not None and parent.remaining() <= seconds:
            return self._run_binary(command)
        try:
            with execution_phase_scope(seconds):
                return self._run_binary(command)
        except PhaseDeadlineExceeded as exc:
            check_execution()
            raise subprocess.TimeoutExpired(command, seconds) from exc

    def battle_capture(self, verify_first):
        """已确认战斗后，用首帧地图核对雷电截图。"""
        return self._native_capture(verify_first, room=False)

    def secret_room_capture(self, verify_first):
        """在秘境房间复查、加载和结算回房时让普通截图走雷电通道。"""
        return self._native_capture(verify_first, room=True)

    @contextmanager
    def _native_capture(self, verify_first, *, room):
        from .ldplayer_capture import open_frames

        with ExitStack() as source:
            def start():
                self._battle_reader = source.enter_context(open_frames(self.adb_path, self.serial))
                self._verify_first = verify_first

            def restart(adb_frame):
                source.close()
                check_execution()
                same_map = verify_first(adb_frame)
                check_execution()
                if not same_map:
                    return
                start()
                # 首张只作为去重基准，下一次观察必须取得不同画面并再次通过地图核对。
                if self._battle_reader is not None and not self._ld_data(1):
                    self._battle_reader = None

            start()
            self._room_capture = room
            self._restart_battle_capture = restart if verify_first and not room else None
            try:
                yield
            finally:
                self._battle_reader = self._verify_first = self._restart_battle_capture = None
                self._room_capture = False

    def _ld_data(self, timeout):
        from .ldplayer_capture import FRAME_SIZE

        budget = current_execution()
        data = self._battle_reader.capture(min(timeout, budget.remaining()) if budget else timeout)
        check_execution()
        return data if data and len(data) == FRAME_SIZE else None

    def _ld_frame(self) -> bytes | None:
        from .ldplayer_capture import BMP_HEADER

        data = self._ld_data(3 if self._verify_first else 1)
        if data:
            if self._room_capture:
                import cv2
                import numpy as np

                bgr = np.frombuffer(data, np.uint8).reshape(1080, 1920, 3)[::-1]
                ok, encoded = cv2.imencode('.png', bgr, [cv2.IMWRITE_PNG_COMPRESSION, 0])
                frame = encoded.tobytes() if ok else None
            else:
                frame = BMP_HEADER + data
            if frame and (self._verify_first is None or self._verify_first(frame)):
                if self._verify_first:
                    logging.getLogger(__name__).info('雷电原生截图已核对%s，本阶段启用',
                                                     '秘境页面' if self._room_capture else '地图')
                    self._verify_first = None
                check_execution()
                return frame
        self._battle_reader = None
        logging.getLogger(__name__).info('未取得可信的新画面，改用 ADB 重新截图')
        return None

    def battle_screenshot(self) -> bytes:
        """战斗内部用无损 BMP，避免每次观察都做 PNG 滤波。普通截图回退仍为 PNG。"""
        check_execution()
        if self._battle_reader is not None:
            frame = self._ld_frame()
            if frame is not None:
                return frame
            # 首帧也可能丢失或还在加载。只在 ADB 复核同一地图后重建一次，本帧始终用 ADB。
            if self._restart_battle_capture is not None:
                restart, self._restart_battle_capture = self._restart_battle_capture, None
                frame = self._adb_battle_screenshot()
                restart(frame)
                return frame
        return self._adb_battle_screenshot()

    def _adb_battle_screenshot(self) -> bytes:
        if not self._raw_capture_available:
            return self.screenshot()
        import cv2
        import numpy as np

        command = [str(self.adb_path)]
        if self.serial:
            command.extend(["-s", self.serial])
        try:
            returncode, raw, _ = self._capture_raw([*command, 'exec-out', 'screencap'])
        except subprocess.TimeoutExpired:
            check_execution()
            logging.getLogger(__name__).warning('秘境快速截图超时，丢弃旧数据，改取一张普通截图')
            return self.screenshot()
        _check_command_deadline(returncode)
        if returncode == 0 and len(raw) >= 12:
            width, height, pixel_format = struct.unpack_from('<3I', raw)
            header = len(raw) - width * height * 4
            # Android 版本不同，颜色空间字段可能缺失。只接受 RGBA/RGBX 的完整帧。
            if (width, height) == (1920, 1080) and header in (12, 16) and pixel_format in (1, 2):
                rgba = np.frombuffer(raw, np.uint8, offset=header).reshape(height, width, 4)
                bgr = cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGR)
                ok, encoded = cv2.imencode('.bmp', bgr)
                if ok:
                    check_execution()
                    return encoded.tobytes()
        self._raw_capture_available = False
        logging.getLogger(__name__).info('原始截图格式不适用，后续使用普通截图')
        return self.screenshot()

    def screenshot(self) -> bytes:
        check_execution()
        if self._room_capture and self._battle_reader is not None:
            frame = self._ld_frame()
            if frame is not None:
                return frame
        command = [str(self.adb_path)]
        if self.serial:
            command.extend(["-s", self.serial])
        command.extend(["exec-out", "screencap", "-p"])
        # Activity 切回游戏时，screencap 可能成功退出却尚无画面。
        # 只重取空帧，不重放输入，也不延长调用方的执行截止时间。
        for attempt in range(3):
            check_execution()
            returncode, stdout, stderr = self._run_binary(command)
            _check_command_deadline(returncode)
            if returncode != 0:
                detail = stderr.decode("utf-8", errors="replace").strip()
                # Windows 可能把 -1 报成无符号退出码。明确的设备错误仍原样上报。
                if returncode in (-1, 0xFFFFFFFF) and not detail:
                    raise AdbScreenshotInterrupted(f"ADB 截图失败：退出码 {returncode}")
                detail = detail or f"退出码 {returncode}"
                raise AdbError(f"ADB 截图失败：{detail}")
            if stdout:
                return stdout
            if attempt < 2:
                logging.getLogger(__name__).warning(
                    "ADB 截图暂时为空，0.5 秒后重取（第 %d 次重试）", attempt + 1,
                    extra={"backend_only": True},
                )
                budget = current_execution()
                if budget is not None:
                    budget.sleep(0.5)
                else:
                    time.sleep(0.5)
        raise AdbError("ADB 截图失败：返回内容为空（连续 3 次）")

    def ui_hierarchy(self) -> str:
        path = '/sdcard/naruto_daily_ui.xml'
        # 先去掉上一次转储，防止 dump 失败时读取旧页面的坐标。
        self._command('shell', 'rm', '-f', path)
        self._command('shell', 'uiautomator', 'dump', path)
        return self._command('shell', 'cat', path).stdout
