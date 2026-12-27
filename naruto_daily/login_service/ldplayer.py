"""Safe lifecycle management for service-owned LDPlayer instances."""

from __future__ import annotations

import csv
from contextlib import ExitStack, contextmanager, nullcontext
from dataclasses import dataclass
import io
import json
import logging
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import time
from typing import Any
from uuid import UUID, uuid4


_MANAGED_NAME = re.compile(
    r"nd-[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
)
_PACKAGE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+")
_SERIAL = re.compile(r"[A-Za-z0-9._:-]+")
_GAME_PIDS = re.compile(rb"[1-9]\d*(?:\s+[1-9]\d*)*")
_SIZE = re.compile(r"(\d+)x(\d+)")
_CAPTURE_PACKAGES = frozenset({"com.huy.authcapture", "com.tencent.tim"})
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_MAX_SCREENSHOT_BYTES = 16 * 1024 * 1024
_LIST2_MAX_RETRIES = 3
_LIST2_RETRY_INTERVAL = 1.5
_WINDOWS_ACCESS_VIOLATION = 0xC0000005
_GAME_LAUNCH_RETRIES = 2
_GAME_LAUNCH_WAIT = 10.0
_GAME_PROCESS_POLL = 1.0
_logger = logging.LoggerAdapter(logging.getLogger(__name__), {"backend_only": True})


def _binding_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate binding key")
        result[key] = value
    return result


class LDPlayerError(RuntimeError):
    """A safe, actionable LDPlayer failure suitable for task status output."""


class _ConsoleCrash(LDPlayerError):
    """The console exited without a reliable command result."""


class LDPlayerPoolFull(LDPlayerError):
    """All explicitly configured LDPlayer pool instances are reserved."""


class LDPlayerOwnershipError(LDPlayerError):
    """The task's running instance cannot be verified; never attempt fallback."""


@dataclass
class LDPlayerInstance:
    name: str
    index: int
    serial: str | None = None
    task_id: str | None = None


@dataclass(frozen=True)
class _ListedInstance:
    index: int
    name: str
    running: bool
    fully_stopped: bool
    hwnd: int = 0
    player_pid: int = 0


def _shrink_window(state_dir: Path, player: _ListedInstance) -> None:
    """只缩小本次启动的雷电外框，保持位置、焦点和 Android 分辨率。"""
    if not player.hwnd or not player.player_pid:
        return
    config = state_dir / f"window-{player.index}.json"
    try:
        size = json.loads(config.read_text(encoding="utf-8"))
        width, height = size["width"], size["height"]
        if not all(type(n) is int and n > 0 for n in (width, height)):
            raise ValueError
    except FileNotFoundError:
        return
    except (OSError, ValueError, TypeError, KeyError):
        _logger.warning("无法读取雷电 %d 号窗口尺寸，沿用原尺寸", player.index)
        return

    try:
        import win32con
        import win32gui
        import win32process

        hwnd = player.hwnd
        if (win32process.GetWindowThreadProcessId(hwnd)[1] != player.player_pid
                or win32gui.GetClassName(hwnd) != "LDPlayerMainFrame"
                or win32gui.GetWindowPlacement(hwnd)[1] != win32con.SW_SHOWNORMAL):
            return
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        if width > right - left or height > bottom - top or (width, height) == (right - left, bottom - top):
            return
        flags = (win32con.SWP_NOMOVE | win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE
                 | win32con.SWP_NOOWNERZORDER | win32con.SWP_ASYNCWINDOWPOS)
        win32gui.SetWindowPos(hwnd, 0, 0, 0, width, height, flags)
        _logger.info("已请求将雷电 %d 号桌面窗口缩至 %d×%d", player.index, width, height)
    except Exception:
        # 窗口可能在查询后被重建，桌面显示偏好不应中断登录。
        _logger.warning("雷电 %d 号窗口暂时无法调整，继续启动", player.index)


def configured_pool(values) -> LDPlayerManager | None:
    """扫码服务和命令行共用同一份实例编号及状态目录。"""
    from naruto_daily.common import environment

    indices = (values.get("LDPLAYER_POOL_INDICES") or "").strip()
    if values.get("EMULATOR_DRIVER", "mock") != "ldplayer" or not indices:
        return None
    parts = [part.strip() for part in indices.split(",")]
    if any(not re.fullmatch(r"\d+", part) for part in parts):
        raise environment.EnvironmentConfigError("Invalid LDPLAYER_POOL_INDICES")
    console_value = (values.get("LDPLAYER_CONSOLE_PATH") or "").strip()
    if not console_value:
        raise environment.EnvironmentConfigError("LDPLAYER_CONSOLE_PATH must name an existing file")
    console = Path(console_value)
    if not console.is_absolute():
        console = environment.PROJECT_ROOT / console
    if not console.is_file():
        raise environment.EnvironmentConfigError("LDPLAYER_CONSOLE_PATH must name an existing file")
    state_dir = Path(environment.require_environment(values, 'LDPLAYER_STATE_DIR'))
    if not state_dir.is_absolute():
        state_dir = environment.PROJECT_ROOT / state_dir
    return LDPlayerManager(console.resolve(), "", state_dir.resolve(),
                           pool_indices=tuple(int(part) for part in parts))


def manual_session(serial: str | None):
    """只为雷电核实过序列号的固定池实例加锁。其他设备沿用原流程。"""
    if not serial or not serial.startswith("emulator-"):
        return nullcontext()
    from naruto_daily.common.environment import EnvironmentConfigError
    from naruto_daily.common.ldplayer_capture import _device

    try:
        pool = configured_pool(os.environ)
    except EnvironmentConfigError as exc:
        raise LDPlayerError(str(exc)) from None
    if pool is None:
        return nullcontext()
    try:
        # 只核实实例和序列号。使用普通 ADB 截图的其他分辨率也要独占池中实例。
        device = _device(pool.console_path, serial, for_capture=False)
    except (OSError, subprocess.SubprocessError):
        raise LDPlayerError("无法核对雷电固定池的设备，请检查雷电控制台后重试") from None
    if not device or device[0] not in pool.pool_indices:
        return nullcontext()
    return pool.manual_use(device[0])


class LDPlayerManager:
    def __init__(
        self,
        console_path: Path,
        template: str,
        state_dir: Path,
        command_timeout: float = 20,
        pool_indices: tuple[int, ...] = (),
    ) -> None:
        if (not isinstance(pool_indices, tuple)
                or any(type(index) is not int or index < 0 for index in pool_indices)
                or len(set(pool_indices)) != len(pool_indices)):
            raise LDPlayerError("LDPlayer pool indices must be unique non-negative integers.")
        if (not template or not isinstance(template, str)) and not pool_indices:
            raise LDPlayerError("An LDPlayer template name or index is required.")
        if command_timeout <= 0:
            raise LDPlayerError("LDPlayer command timeout must be positive.")
        self.console_path = Path(console_path)
        self.adb_path = self.console_path.with_name("adb.exe")
        self.template = template
        self.pool_indices = pool_indices
        self.state_dir = Path(state_dir)
        self.command_timeout = float(command_timeout)
        self._state_path = (self.state_dir / "bindings.json").resolve()

    @staticmethod
    def _task(task_id: str) -> tuple[str, str]:
        try:
            canonical = str(UUID(task_id))
        except (AttributeError, TypeError, ValueError):
            raise LDPlayerError("Invalid login task id; create a new login request.") from None
        return canonical, f"nd-{canonical}"

    @staticmethod
    def _decode(output: bytes) -> str:
        for encoding in ("utf-8-sig", "gb18030"):
            try:
                return output.decode(encoding)
            except UnicodeDecodeError:
                pass
        raise LDPlayerError("LDPlayer returned unreadable instance information.")

    @staticmethod
    def _remaining(deadline: float) -> float:
        remaining = deadline - time.time()
        if remaining <= 0:
            raise LDPlayerError("The LDPlayer operation deadline expired; retry the login request.")
        return remaining

    def _run(self, arguments: list[Path | str], deadline: float, action: str) -> bytes:
        return self._run_result(arguments, deadline, action).stdout

    def _run_result(
        self,
        arguments: list[Path | str],
        deadline: float,
        action: str,
        *,
        full_deadline: bool = False,
        check: bool = True,
        max_output_bytes: int | None = None,
    ) -> subprocess.CompletedProcess[bytes]:
        remaining = self._remaining(deadline)
        timeout = remaining if full_deadline else min(self.command_timeout, remaining)
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        try:
            # LDPlayer can spawn a long-lived ADB server that inherits stdout
            # and stderr. On Windows, run() drains PIPEs without a deadline
            # after a timeout; inherited handles can keep that drain blocked.
            # Regular files let us wait only for this command, without killing
            # the shared ADB server or waiting for its output handles to close.
            with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
                result = subprocess.run(
                    arguments,
                    shell=False,
                    stdout=stdout,
                    stderr=stderr,
                    timeout=timeout,
                    creationflags=flags,
                )
                # Read a finite snapshot even if an inherited handle is still
                # receiving output after the command itself has exited.
                stdout_size = os.fstat(stdout.fileno()).st_size
                stderr_size = os.fstat(stderr.fileno()).st_size
                if max_output_bytes is not None and max(stdout_size, stderr_size) > max_output_bytes:
                    raise LDPlayerError(f"LDPlayer {action} output exceeded the allowed size.")
                stdout.seek(0)
                stderr.seek(0)
                result = subprocess.CompletedProcess(
                    arguments, result.returncode,
                    stdout.read(stdout_size), stderr.read(stderr_size),
                )
        except subprocess.TimeoutExpired:
            raise LDPlayerError(f"LDPlayer {action} timed out; retry or close the login task.") from None
        except OSError:
            raise LDPlayerError(f"Could not run LDPlayer {action}; check the configured installation.") from None
        if check and result.returncode != 0:
            message = f"LDPlayer {action} failed (exit code {result.returncode}); check the emulator and retry."
            if arguments[0] == self.console_path and result.returncode & 0xFFFFFFFF == _WINDOWS_ACCESS_VIOLATION:
                raise _ConsoleCrash(message)
            raise LDPlayerError(message)
        return result

    @contextmanager
    def _exclusive(self, deadline: float, *, manual_index: int | None = None):
        """总锁只覆盖分配过程。手动任务另持有一把独立的实例锁，进程结束时系统会释放。"""
        self._remaining(deadline)
        handle = None
        locked = False
        try:
            try:
                self.state_dir.mkdir(parents=True, exist_ok=True)
                lock_path = self.state_dir / ("bindings.lock" if manual_index is None
                                              else f"manual-{manual_index}.lock")
                try:
                    descriptor = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                except FileExistsError:
                    pass
                else:
                    try:
                        os.write(descriptor, b"\0")
                        os.fsync(descriptor)
                    finally:
                        os.close(descriptor)
                while True:
                    handle = lock_path.open("r+b")
                    handle.seek(0, os.SEEK_END)
                    if handle.tell() >= 1:
                        break
                    handle.close()
                    handle = None
                    time.sleep(min(0.05, self._remaining(deadline)))
                while True:
                    try:
                        handle.seek(0)
                        if os.name == "nt":
                            import msvcrt
                            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                        else:
                            import fcntl
                            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        locked = True
                        break
                    except OSError:
                        if manual_index is not None:
                            raise LDPlayerPoolFull(f"雷电 {manual_index} 号已有命令行任务在运行") from None
                        time.sleep(min(0.05, self._remaining(deadline)))
            except LDPlayerError:
                raise
            except OSError:
                raise LDPlayerError("Could not lock LDPlayer binding state; check the state directory.") from None
            yield
        finally:
            if handle is not None:
                if locked:
                    try:
                        handle.seek(0)
                        if os.name == "nt":
                            import msvcrt
                            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                        else:
                            import fcntl
                            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                    except OSError:
                        pass
                handle.close()

    def _list(self, deadline: float) -> list[_ListedInstance]:
        # 实例启动时控制台可能暂时不可用。这里只重试只读查询。
        for attempt in range(_LIST2_MAX_RETRIES + 1):
            try:
                output = self._run([self.console_path, "list2"], deadline, "instance listing")
                break
            except LDPlayerError as error:
                if attempt == _LIST2_MAX_RETRIES or deadline - time.time() <= _LIST2_RETRY_INTERVAL:
                    raise
                _logger.warning(
                    "雷电 list2 查询失败，%.1f 秒后重试（%d/%d）：%s",
                    _LIST2_RETRY_INTERVAL, attempt + 1, _LIST2_MAX_RETRIES, error,
                )
                time.sleep(_LIST2_RETRY_INTERVAL)

        rows: list[_ListedInstance] = []
        try:
            for fields in csv.reader(io.StringIO(self._decode(output))):
                if not fields or all(not field.strip() for field in fields):
                    continue
                if len(fields) < 7:
                    raise ValueError
                index = int(fields[0].strip())
                name = fields[1].strip()
                state = fields[4].strip()
                if not name or state not in {"0", "1", "2"}:
                    raise ValueError
                # Android can still be at state 0 while the player or VM is starting.
                stopped = state == "0" and all(pid.strip() in {"0", "-1"} for pid in fields[5:7])
                hwnd, pid = (int(s) if s.strip().isdecimal() else 0 for s in (fields[2], fields[5]))
                rows.append(_ListedInstance(index, name, state != "0", stopped, hwnd, pid))
        except (ValueError, csv.Error):
            raise LDPlayerError("LDPlayer returned invalid instance information; update or restart LDPlayer.") from None
        return rows

    @staticmethod
    def _find(rows: list[_ListedInstance], name: str) -> _ListedInstance | None:
        return next((row for row in rows if row.name == name), None)

    def _template(self, rows: list[_ListedInstance]) -> _ListedInstance | None:
        if self.template.isdecimal():
            index = int(self.template)
            return next((row for row in rows if row.index == index), None)
        return self._find(rows, self.template)

    def _load_state(self) -> dict[str, dict[str, Any]]:
        if not self._state_path.exists():
            return {}
        try:
            document = json.loads(self._state_path.read_text("utf-8"), object_pairs_hook=_binding_object)
            bindings = document["bindings"]
            if not isinstance(bindings, dict):
                raise ValueError
            for task_id, binding in bindings.items():
                expected_task, expected_name = self._task(task_id)
                if (expected_task != task_id or not isinstance(binding, dict)
                        or binding.get("index") is not None and type(binding.get("index")) is not int
                        or binding.get("serial") is not None and not isinstance(binding.get("serial"), str)):
                    raise ValueError
                mode = binding.get("mode", "clone")
                if mode == "clone":
                    if binding.get("name") != expected_name or "state" in binding:
                        raise ValueError
                elif mode == "pool":
                    if (not isinstance(binding.get("name"), str) or not binding["name"]
                            or type(binding.get("index")) is not int
                            or binding.get("state") not in {
                                "reserved", "qr_ready", "released", "retryable",
                            }
                            or binding.get("releasedFrom") not in {None, "reserved", "qr_ready"}
                            or (binding.get("state") == "retryable"
                                and binding.get("releasedFrom") != "reserved")):
                        raise ValueError
                else:
                    raise ValueError
            return bindings
        except (KeyError, OSError, TypeError, ValueError, json.JSONDecodeError, LDPlayerError):
            raise LDPlayerError("LDPlayer binding state is invalid; restore the service state backup.") from None

    def _save_state(self, bindings: dict[str, dict[str, Any]], *, pool: bool = False) -> None:
        try:
            self.state_dir.mkdir(parents=True, exist_ok=True)
            temporary = self.state_dir / f".bindings-{uuid4().hex}.tmp"
            document = {"version": 2, "bindings": bindings} if pool else {"bindings": bindings}
            payload = json.dumps(document, ensure_ascii=not pool, sort_keys=True, separators=(",", ":"))
            with temporary.open("w", encoding="utf-8", newline="\n") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self._state_path)
        except OSError:
            try:
                temporary.unlink(missing_ok=True)
            except (OSError, UnboundLocalError):
                pass
            raise LDPlayerError("Could not save LDPlayer binding state; check the state directory.") from None

    def _pool_rows(self, deadline: float) -> dict[int, _ListedInstance]:
        # list2 有时以成功状态退出，却漏报仍在运行的实例。只接受同一次返回的完整名单。
        for attempt in range(2):
            if attempt:
                time.sleep(min(.2, self._remaining(deadline)))
            rows = {}
            for row in self._list(deadline):
                if row.index not in self.pool_indices:
                    continue
                if row.index in rows:
                    raise LDPlayerError("LDPlayer returned a duplicate pool index; check this machine's instances.")
                rows[row.index] = row
            if len(rows) == len(self.pool_indices):
                return rows
        raise LDPlayerError("Configured LDPlayer pool instance is unavailable; check this machine's pool indices.")

    def reset_pool(self) -> None:
        """Rebuild idle slots for an explicitly started worker, ignoring old task state."""
        if not self.pool_indices:
            raise LDPlayerError("Only a configured LDPlayer fixed pool can be reset.")
        deadline = time.time() + self.command_timeout
        with self._exclusive(deadline):
            rows = self._pool_rows(deadline)
            bindings: dict[str, dict[str, Any]] = {}
            for index in self.pool_indices:
                row = rows[index]
                bindings[str(index)] = {
                    "name": row.name, "serial": None, "taskId": None, "state": "idle",
                }
            self._save_state(bindings, pool=True)

    def _read_pool_slots(self) -> tuple[dict[str, dict[str, Any]], int | None]:
        """Read and validate persisted owners while the caller holds bindings.lock."""
        try:
            document = (json.loads(self._state_path.read_text("utf-8"), object_pairs_hook=_binding_object)
                        if self._state_path.exists() else {"bindings": {}})
            if not isinstance(document, dict) or not isinstance(document.get("bindings"), dict):
                raise ValueError
            version = document.get("version")
            slots: dict[str, dict[str, Any]] = {}
            owners: set[str] = set()
            if version is None:
                # Legacy task history is needed only to recover current owners.
                # Retry admission and terminal task history are handled by Redis.
                legacy = self._load_state()
                for task_id, binding in legacy.items():
                    if binding.get("mode", "clone") != "pool":
                        raise ValueError
                    if binding["state"] not in {"reserved", "qr_ready"}:
                        continue
                    key = str(binding["index"])
                    if key in slots:
                        raise ValueError
                    slots[key] = {"name": binding["name"], "serial": binding.get("serial"),
                                  "taskId": task_id, "state": binding["state"]}
            elif type(version) is int and version == 2:
                slots = document["bindings"]
            else:
                raise ValueError
            for key, binding in slots.items():
                if (not isinstance(key, str) or not key.isdecimal() or str(int(key)) != key
                        or not isinstance(binding, dict)
                        or set(binding) != {"name", "serial", "taskId", "state"}
                        or not isinstance(binding["name"], str) or not binding["name"]
                        or binding["state"] not in {"idle", "reserved", "qr_ready"}
                        or binding["serial"] is not None and (
                            not isinstance(binding["serial"], str)
                            or not _SERIAL.fullmatch(binding["serial"])
                        )):
                    raise ValueError
                task_id = binding["taskId"]
                if binding["state"] == "idle":
                    if task_id is not None:
                        raise ValueError
                else:
                    if self._task(task_id)[0] != task_id or task_id in owners:
                        raise ValueError
                    owners.add(task_id)
                    if int(key) not in self.pool_indices:
                        raise LDPlayerError("An active LDPlayer slot is outside the configured pool; release it before changing pool indices.")
        except (KeyError, OSError, TypeError, ValueError, json.JSONDecodeError):
            raise LDPlayerError("LDPlayer pool binding state is invalid; restore the service state backup.") from None
        return slots, version

    def _registered_pool_slots(self) -> dict[str, dict[str, Any]]:
        """Use startup registration for admission without invoking the emulator console."""
        slots, version = self._read_pool_slots()
        if version != 2 or set(slots) != {str(index) for index in self.pool_indices}:
            raise LDPlayerError("LDPlayer pool is not initialized; restart the login worker to register its instances.")
        return slots

    def _pool_state(self, deadline: float) -> tuple[dict[str, dict[str, Any]], dict[int, _ListedInstance]]:
        """Reconcile real instances for device operations, preserving active owners."""
        slots, version = self._read_pool_slots()
        rows = self._pool_rows(deadline)
        configured: dict[str, dict[str, Any]] = {}
        for index in self.pool_indices:
            row = rows[index]
            key = str(index)
            binding = slots.get(key)
            if binding is not None and binding["state"] != "idle":
                if binding["name"] != row.name:
                    raise LDPlayerError("Bound LDPlayer pool instance was renamed; restore the task binding before continuing.")
                configured[key] = binding
            else:
                configured[key] = {
                    "name": row.name,
                    "serial": binding["serial"] if binding and binding["name"] == row.name else None,
                    "taskId": None, "state": "idle",
                }
        if version != 2 or configured != slots:
            self._save_state(configured, pool=True)
        return configured, rows

    @staticmethod
    def _pool_task(slots: dict[str, dict[str, Any]], task_id: str):
        return next(((key, slot) for key, slot in slots.items() if slot["taskId"] == task_id), (None, None))

    @staticmethod
    def _check_managed(row: _ListedInstance) -> None:
        if row.index == 0:
            raise LDPlayerError("Refusing to operate on LDPlayer index 0; check the managed instance binding.")
        if _MANAGED_NAME.fullmatch(row.name) is None:
            raise LDPlayerError("Refusing to operate on an unmanaged LDPlayer instance.")

    def allocate(self, task_id: str, deadline: float) -> LDPlayerInstance:
        task_id, expected_name = self._task(task_id)
        self._remaining(deadline)
        with self._exclusive(deadline):
            if self.pool_indices:
                return self._allocate_pool(task_id, deadline)
            bindings = self._load_state()
            binding = bindings.get(task_id)
            if binding is not None and binding.get("mode", "clone") != "clone":
                raise LDPlayerError("Login task is bound to an LDPlayer pool; use the configured pool manager.")
            if binding is not None and binding["name"] != expected_name:
                raise LDPlayerError("LDPlayer binding does not match the login task; restore service state.")
            if binding is None:
                binding = {"index": None, "name": expected_name, "serial": None}
                bindings[task_id] = binding
                # Persist intent before copy so a process timeout cannot orphan a late instance.
                self._save_state(bindings)

            rows = self._list(deadline)
            existing = self._find(rows, expected_name)
            if existing is not None:
                self._check_managed(existing)
                binding["index"] = existing.index
                self._save_state(bindings)
                return LDPlayerInstance(existing.name, existing.index, binding.get("serial"))

            template = self._template(rows)
            if template is None:
                raise LDPlayerError("Configured LDPlayer template was not found; check the template setting.")
            if template.index == 0:
                raise LDPlayerError(
                    "Refusing to use LDPlayer index 0 as a template; configure a dedicated stopped template."
                )
            if template.running:
                raise LDPlayerError("Configured LDPlayer template is running; close it manually before retrying.")

            copy_result = self._run_result(
                [self.console_path, "copy", "--name", expected_name, "--from", self.template],
                deadline,
                "instance copy",
                full_deadline=True,
                check=False,
            )
            # 雷电 9 的 copy 可能返回新建实例的编号。先按完整任务名复查 list2，
            # 只在退出码为 0 时等列表刷新。其他退出码必须立即验证，不能当成另一台设备的编号。
            code = copy_result.returncode
            created = self._find(self._list(deadline), expected_name)
            while created is None and code == 0:
                time.sleep(min(0.2, self._remaining(deadline)))
                created = self._find(self._list(deadline), expected_name)
            if created is None or code not in (0, 1, created.index):
                raise LDPlayerError(
                    "LDPlayer instance copy did not create the requested instance; retry the login request."
                )
            self._check_managed(created)
            binding["index"] = created.index
            binding["serial"] = None
            self._save_state(bindings)
            return LDPlayerInstance(created.name, created.index)

    @contextmanager
    def manual_use(self, index: int):
        """在已打开的实例里跑命令行任务，不创建扫码任务，结束时不关模拟器。"""
        if index not in self.pool_indices:
            raise LDPlayerError("实例不在当前雷电固定池中")
        deadline = time.time() + self.command_timeout
        with ExitStack() as held:
            with self._exclusive(deadline):
                slots, _ = self._read_pool_slots()
                if str(index) in slots and slots[str(index)]["state"] != "idle":
                    raise LDPlayerPoolFull(f"雷电 {index} 号正在执行扫码任务，请改用空闲实例")
                held.enter_context(self._exclusive(deadline, manual_index=index))
            yield

    def _manual_busy(self, index: int) -> bool:
        # 调用方已拿到总锁。文件可以保留，只有进程持有锁才算占用。
        if not (self.state_dir / f"manual-{index}.lock").exists():
            return False
        try:
            with self._exclusive(time.time() + self.command_timeout, manual_index=index):
                return False
        except LDPlayerPoolFull:
            return True

    def _available_index(self, bindings):
        return next((i for i in self.pool_indices
                     if bindings[str(i)]["state"] == "idle" and not self._manual_busy(i)), None)

    def _allocate_pool(
        self,
        task_id: str,
        deadline: float,
    ) -> LDPlayerInstance:
        bindings = self._registered_pool_slots()
        key, binding = self._pool_task(bindings, task_id)
        if binding is not None:
            return LDPlayerInstance(binding["name"], int(key), binding.get("serial"), task_id)

        index = self._available_index(bindings)
        if index is None:
            raise LDPlayerPoolFull("All LDPlayer login instances are busy; retry later.")
        name = bindings[str(index)]["name"]
        bindings[str(index)] = {
            "name": name,
            "serial": None,
            "taskId": task_id,
            "state": "reserved",
        }
        self._save_state(bindings, pool=True)
        return LDPlayerInstance(name, index, None, task_id)

    def has_capacity(self) -> bool:
        if not self.pool_indices:
            return True
        deadline = time.time() + self.command_timeout
        with self._exclusive(deadline):
            bindings = self._registered_pool_slots()
            return self._available_index(bindings) is not None

    def pool_status(self) -> list[dict[str, object]]:
        if not self.pool_indices:
            return []
        deadline = time.time() + self.command_timeout
        with self._exclusive(deadline):
            bindings, rows = self._pool_state(deadline)
            status: list[dict[str, object]] = []
            for index in self.pool_indices:
                row = rows[index]
                binding = bindings[str(index)]
                status.append({
                    "name": row.name,
                    "index": index,
                    "taskId": binding["taskId"],
                    "state": "manual" if self._manual_busy(index) else binding["state"],
                })
            return status

    def mark_ready(self, task_id: str) -> None:
        task_id, _ = self._task(task_id)
        deadline = time.time() + self.command_timeout
        with self._exclusive(deadline):
            bindings = self._registered_pool_slots()
            _, binding = self._pool_task(bindings, task_id)
            if binding is None:
                raise LDPlayerError("Login task has no active LDPlayer pool binding.")
            if binding["state"] not in {"reserved", "qr_ready"}:
                raise LDPlayerError("This login task does not hold an active LDPlayer pool instance.")
            binding["state"] = "qr_ready"
            self._save_state(bindings, pool=True)

    def _tracked(
        self, instance: LDPlayerInstance, deadline: float,
    ) -> tuple[str, dict[str, Any], _ListedInstance, str]:
        if not isinstance(instance, LDPlayerInstance):
            raise LDPlayerError("Refusing to operate on an unmanaged LDPlayer instance.")
        if self.pool_indices:
            bindings, rows = self._pool_state(deadline)
            key = str(instance.index)
            binding = bindings.get(key)
            if (binding is None or instance.task_id is None
                    or binding["taskId"] != instance.task_id
                    or binding["state"] not in {"reserved", "qr_ready"}
                    or binding["name"] != instance.name):
                raise LDPlayerError("LDPlayer pool instance owner no longer holds this slot.")
            return key, bindings, rows[instance.index], "pool"
        bindings = self._load_state()
        if instance.task_id is not None:
            raise LDPlayerError("LDPlayer pool instance owner no longer holds this slot.")
        if _MANAGED_NAME.fullmatch(instance.name) is None:
            raise LDPlayerError("Refusing to operate on an unmanaged LDPlayer instance.")
        task_id = instance.name.removeprefix("nd-")
        binding = bindings.get(task_id)
        if (binding is None or binding.get("mode", "clone") != "clone"
                or binding.get("name") != instance.name):
            raise LDPlayerError("Managed LDPlayer binding was not found; allocate the task again.")
        row = self._find(self._list(deadline), instance.name)
        if row is None:
            raise LDPlayerError("Managed LDPlayer instance was not found; allocate the task again.")
        self._check_managed(row)
        instance.index = row.index
        binding["index"] = row.index
        return task_id, bindings, row, "clone"

    def _launch(self, instance: LDPlayerInstance, deadline: float) -> None:
        for attempt in range(2):
            try:
                self._run([self.console_path, "launch", "--name", instance.name], deadline, "instance launch")
                return
            except _ConsoleCrash:
                # A crashed launcher may have already started the VM. Keep the
                # binding lock and verify ownership and both PIDs before replay.
                _logger.warning("雷电 launch 异常退出（0xC0000005），正在复查实例 %d 的启动状态", instance.index)
                for delay in (.5, 1.):
                    time.sleep(min(delay, self._remaining(deadline)))
                    _, _, current, _ = self._tracked(instance, deadline)
                    if not current.fully_stopped:
                        return
                if attempt:
                    raise
                _logger.warning("雷电实例 %d 仍未启动，重试一次 launch", instance.index)

    def start(self, instance: LDPlayerInstance, deadline: float) -> str:
        started = time.time()
        next_report = started + 30

        def report_wait(step: str) -> None:
            nonlocal next_report
            now = time.time()
            if now >= next_report:
                _logger.info("雷电 %d 号启动已等 %.0f 秒，正在等待%s，还可等 %.0f 秒",
                             instance.index, now - started, step, max(0, deadline - now))
                next_report = now + 30

        with self._exclusive(deadline):
            binding_key, bindings, current, mode = self._tracked(instance, deadline)
            if not current.running:
                self._launch(instance, deadline)
                while True:
                    rows = self._list(deadline)
                    current = (next((row for row in rows if row.index == instance.index), None)
                               if mode == "pool" else self._find(rows, instance.name))
                    if current is not None:
                        if mode == "pool":
                            if current.name != instance.name:
                                raise LDPlayerError("Bound LDPlayer pool instance was renamed during startup.")
                        else:
                            self._check_managed(current)
                        instance.index = current.index
                        if mode == "clone":
                            bindings[binding_key]["index"] = current.index
                        if current.running:
                            _shrink_window(self.state_dir, current)
                            break
                    report_wait("模拟器进入运行状态")
                    time.sleep(min(0.2, self._remaining(deadline)))

            while True:
                try:
                    output = self._run(
                        [self.console_path, "adb", "--index", str(instance.index),
                         "--command", "get-serialno"],
                        deadline,
                        "ADB serial lookup",
                    )
                    lines = [line.strip() for line in self._decode(output).splitlines() if line.strip()]
                    serial = lines[-1] if lines else ""
                    if serial and serial != "unknown" and _SERIAL.fullmatch(serial) is not None:
                        break
                except LDPlayerError:
                    pass
                report_wait("ADB 连接")
                try:
                    time.sleep(min(0.2, self._remaining(deadline)))
                except LDPlayerError:
                    raise LDPlayerError(
                        "LDPlayer did not provide a usable ADB serial before the deadline; restart and retry."
                    ) from None

            last_problem = "boot"
            while True:
                try:
                    booted = self._decode(self._run(
                        [self.adb_path, "-s", serial, "shell", "getprop", "sys.boot_completed"],
                        deadline,
                        "ADB readiness check",
                    )).strip()
                    if booted == "1":
                        size_output = self._decode(self._run(
                            [self.adb_path, "-s", serial, "shell", "wm", "size"],
                            deadline,
                            "display check",
                        ))
                        sizes = _SIZE.findall(size_output)
                        if sizes and tuple(map(int, sizes[-1])) == (1920, 1080):
                            break
                        last_problem = "resolution"
                except LDPlayerError:
                    # Preserve a confirmed bad display size if the final probe
                    # itself reaches the deadline on the next iteration.
                    if last_problem != "resolution":
                        last_problem = "boot"
                report_wait("屏幕分辨率达到 1920×1080" if last_problem == "resolution" else "安卓启动完成")
                try:
                    time.sleep(min(0.2, self._remaining(deadline)))
                except LDPlayerError:
                    if last_problem == "resolution":
                        raise LDPlayerError(
                            "Managed LDPlayer must use 1920x1080 resolution; update the template and retry."
                        ) from None
                    raise LDPlayerError(
                        "Managed LDPlayer did not finish booting before the deadline; retry the login request."
                    ) from None

            instance.serial = serial
            bindings[binding_key]["serial"] = serial
            self._save_state(bindings, pool=mode == "pool")
            _logger.info("雷电 %d 号已就绪，分辨率 1920×1080，用时 %.1f 秒", instance.index, time.time() - started)
            return serial

    def capture_apps_installed(self, instance: LDPlayerInstance, deadline: float) -> bool:
        """Probe only the running instance still owned by this task."""
        with self._exclusive(deadline):
            binding_key, bindings, current, _ = self._tracked(instance, deadline)
            serial = bindings[binding_key].get('serial')
            if (not current.running or not isinstance(serial, str) or _SERIAL.fullmatch(serial) is None
                    or instance.serial != serial):
                raise LDPlayerError('Start the managed LDPlayer before checking capture applications.')
            try:
                output = self._run([self.adb_path, '-s', serial, 'shell', 'pm', 'list', 'packages'],
                                   deadline, 'capture package check')
                lines = [line.strip() for line in self._decode(output).splitlines() if line.strip()]
                if not lines or any(not line.startswith('package:') for line in lines):
                    raise LDPlayerError('Capture package check returned no complete package list.')
                packages = {line.removeprefix('package:') for line in lines}
            except LDPlayerError:
                # Discovery is optional; ownership and serial checks above are not.
                # A failed probe must not give an expired task a legacy login attempt.
                self._remaining(deadline)
                logging.getLogger(__name__).warning('暂时无法检测 QQ 辅助应用，将继续原扫码登录流程',
                                                    extra={'backend_only': True})
                return False
            self._remaining(deadline)
            return {'com.huy.authcapture', 'com.tencent.tim'} <= packages

    def _capture_serial(self, instance: LDPlayerInstance, deadline: float) -> str:
        """Verify stored ownership and the current ADB target while bindings are locked."""
        try:
            index = instance.index if isinstance(instance, LDPlayerInstance) else None
            binding_key, bindings, current, _ = self._tracked(instance, deadline)
            serial = bindings[binding_key].get("serial")
            if (current.index != index or not current.running
                    or not isinstance(serial, str) or serial == "unknown"
                    or _SERIAL.fullmatch(serial) is None or instance.serial != serial):
                raise LDPlayerError("The running LDPlayer instance no longer matches the task binding.")
            output = self._run(
                [self.console_path, "adb", "--index", str(index), "--command", "get-serialno"],
                deadline, "ADB serial verification",
            )
            lines = [line.strip() for line in self._decode(output).splitlines() if line.strip()]
            if not lines or lines[-1] != serial:
                raise LDPlayerError("LDPlayer ADB serial no longer matches the task binding.")
            self._remaining(deadline)
            return serial
        except LDPlayerError as error:
            raise LDPlayerOwnershipError(str(error)) from None

    def _capture_packages(self, serial: str, deadline: float) -> set[str]:
        output = self._run(
            [self.adb_path, "-s", serial, "shell", "pm", "list", "packages"],
            deadline, "capture package check",
        )
        lines = [line.strip() for line in self._decode(output).splitlines() if line.strip()]
        if not lines or any(
            not line.startswith("package:")
            or (line != "package:android" and _PACKAGE.fullmatch(line.removeprefix("package:")) is None)
            for line in lines
        ):
            raise LDPlayerError("Capture package check returned no complete package list.")
        self._remaining(deadline)
        return {line.removeprefix("package:") for line in lines}

    def missing_capture_apps(self, instance: LDPlayerInstance, deadline: float) -> set[str]:
        """Return confirmed missing helper packages; an uncertain probe never means absent."""
        with self._exclusive(deadline):
            serial = self._capture_serial(instance, deadline)
            return set(_CAPTURE_PACKAGES) - self._capture_packages(serial, deadline)

    def verify_capture_instance(self, instance: LDPlayerInstance, deadline: float) -> None:
        """Verify the fallback target independently of helper package discovery."""
        with self._exclusive(deadline):
            self._capture_serial(instance, deadline)

    def capture_task_screenshot(self, task_id: str, *, timeout_seconds: float = 15) -> bytes:
        """Capture only this task's verified running instance, before its binding is released."""
        task_id, expected_name = self._task(task_id)
        try:
            if type(timeout_seconds) not in (int, float):
                raise ValueError
            timeout = float(timeout_seconds)
            if not math.isfinite(timeout) or timeout <= 0:
                raise ValueError
        except (OverflowError, TypeError, ValueError):
            raise LDPlayerError("LDPlayer screenshot timeout must be finite and positive.") from None

        # Failure diagnostics get a fresh budget even when the task's deadline
        # has expired. Keep ownership locked until the ADB read is complete.
        deadline = time.time() + timeout
        with self._exclusive(deadline):
            if self.pool_indices:
                bindings, _ = self._pool_state(deadline)
                key, binding = self._pool_task(bindings, task_id)
                if binding is None or binding["state"] not in {"reserved", "qr_ready"}:
                    raise LDPlayerOwnershipError("Login task has no active LDPlayer pool binding.")
                instance = LDPlayerInstance(binding["name"], int(key), binding.get("serial"), task_id)
            else:
                binding = self._load_state().get(task_id)
                if (binding is None or binding.get("mode", "clone") != "clone"
                        or binding.get("name") != expected_name
                        or type(binding.get("index")) is not int or binding["index"] <= 0):
                    raise LDPlayerOwnershipError("Login task has no allocated managed LDPlayer binding.")
                instance = LDPlayerInstance(expected_name, binding["index"], binding.get("serial"))

            serial = self._capture_serial(instance, deadline)
            screenshot = self._run_result(
                [self.adb_path, "-s", serial, "exec-out", "screencap", "-p"],
                deadline, "diagnostic screenshot", max_output_bytes=_MAX_SCREENSHOT_BYTES,
            ).stdout
            self._remaining(deadline)
            if (len(screenshot) <= len(_PNG_SIGNATURE)
                    or len(screenshot) > _MAX_SCREENSHOT_BYTES
                    or not screenshot.startswith(_PNG_SIGNATURE)):
                raise LDPlayerError("LDPlayer diagnostic screenshot did not return a valid PNG within the size limit.")
            return screenshot

    def install_missing_app(
        self, instance: LDPlayerInstance, apk: Path, package: str, deadline: float,
    ) -> None:
        """Install one verified helper APK without replacing any existing application."""
        if not isinstance(package, str) or package not in _CAPTURE_PACKAGES:
            raise LDPlayerError("Only configured QQ helper applications may be installed.")
        try:
            apk = Path(apk)
            if apk.suffix.lower() != ".apk" or not stat.S_ISREG(apk.lstat().st_mode):
                raise ValueError
        except (OSError, TypeError, ValueError):
            raise LDPlayerError("A regular local APK file is required for helper installation.") from None

        with self._exclusive(deadline):
            serial = self._capture_serial(instance, deadline)
            identity = (instance.name, instance.index, instance.serial, instance.task_id)
            if package in self._capture_packages(serial, deadline):
                return

        # A reserved task retains its instance through the worker lifecycle. Do
        # not block admission to other slots while ADB streams a large APK.
        # Recheck the owner even after a failed install before allowing fallback.
        install_error = None
        try:
            result = self._run_result(
                [self.adb_path, "-s", serial, "install", apk],
                min(deadline, time.time() + 60), "helper application installation",
                full_deadline=True,
            )
            lines = [line.strip() for line in self._decode(result.stdout).splitlines() if line.strip()]
            if not lines or lines[-1] != "Success":
                raise LDPlayerError("LDPlayer helper application installation did not report success.")
        except LDPlayerError as error:
            install_error = error

        with self._exclusive(deadline):
            current_serial = self._capture_serial(instance, deadline)
            if (instance.name, instance.index, current_serial, instance.task_id) != identity:
                raise LDPlayerOwnershipError("LDPlayer instance changed during helper application installation.")
            if install_error is not None:
                raise install_error
            if package not in self._capture_packages(current_serial, deadline):
                raise LDPlayerError("Installed helper application was not found on the managed LDPlayer.")

    def _prepare_game_launch(self, instance: LDPlayerInstance, package: str, deadline: float) -> str:
        """Reset the previous session once, under the binding lock."""
        binding_key, bindings, current, _ = self._tracked(instance, deadline)
        if not current.running:
            raise LDPlayerError("Managed LDPlayer is not running; start it before launching the game.")
        serial = bindings[binding_key].get("serial")
        if (not isinstance(serial, str) or serial == "unknown"
                or _SERIAL.fullmatch(serial) is None):
            raise LDPlayerError("Start the managed LDPlayer before launching the game.")
        if instance.serial is not None and instance.serial != serial:
            raise LDPlayerError("LDPlayer ADB serial no longer matches the task binding; start it again.")
        for app, action in ((package, "game reset"), ("com.tencent.mobileqq", "QQ reset")):
            self._run([self.adb_path, "-s", serial, "shell", "am", "force-stop", app], deadline, action)
        return serial

    def _game_running(self, serial: str, package: str, deadline: float) -> bool:
        try:
            result = self._run_result(
                [self.adb_path, "-s", serial, "shell", "pidof", package],
                min(deadline, time.time() + _GAME_PROCESS_POLL), "game process check",
                check=False, max_output_bytes=4096,
            )
        except LDPlayerError:
            self._remaining(deadline)
            return False
        self._remaining(deadline)
        return result.returncode == 0 and _GAME_PIDS.fullmatch(result.stdout.strip()) is not None

    def _wait_for_game_process(self, serial: str, package: str, until: float, deadline: float) -> bool:
        # The command and PID probes share the same window. A slow probe
        # consumes its polling interval, without another sleep on top of it.
        while True:
            next_poll = min(until, time.time() + _GAME_PROCESS_POLL)
            if self._game_running(serial, package, deadline):
                return True
            now = time.time()
            if now >= until:
                return False
            if now < next_poll:
                time.sleep(next_poll - now)

    def launch_game(self, instance: LDPlayerInstance, package: str, deadline: float) -> None:
        if not isinstance(package, str) or _PACKAGE.fullmatch(package) is None:
            raise LDPlayerError("Invalid Android package name; check the game package setting.")

        logger = logging.getLogger(__name__)
        rounds = 1 + _GAME_LAUNCH_RETRIES
        target = None
        for attempt in range(1, rounds + 1):
            for method in ("runapp", "ADB"):
                with self._exclusive(deadline):
                    if target is None:
                        serial = self._prepare_game_launch(instance, package, deadline)
                        target = LDPlayerInstance(instance.name, instance.index, serial, instance.task_id)
                    else:
                        serial = self._capture_serial(target, deadline)
                        # A delayed launch may have completed while reacquiring the lock.
                        if self._game_running(serial, package, deadline):
                            return
                    if method == "runapp":
                        command = [self.console_path, "runapp", "--name", target.name, "--packagename", package]
                    else:
                        command = [self.adb_path, "-s", serial, "shell", "am", "start",
                                   "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER",
                                   "-p", package]
                    until = min(deadline, time.time() + _GAME_LAUNCH_WAIT)
                    try:
                        self._run(command, until, "game launch")
                    except LDPlayerError as error:
                        logger.warning("游戏启动命令 %s 异常（%d/%d），继续检查进程：%s",
                                       method, attempt, rounds, error, extra={"backend_only": True})

                # runapp may exit successfully without delivering the launch. Never
                # hold the pool lock while waiting, or stop a late-starting game.
                if self._wait_for_game_process(serial, package, until, deadline):
                    with self._exclusive(deadline):
                        self._capture_serial(target, deadline)
                    logger.info("已确认游戏进程（%s，第 %d/%d 轮）",
                                method, attempt, rounds, extra={"backend_only": True})
                    return
                logger.warning("%s 启动后未确认游戏进程（第 %d/%d 轮）",
                               method, attempt, rounds, extra={"backend_only": True})

        raise LDPlayerError(f"游戏启动失败，雷电 runapp 和 ADB 各尝试 {rounds} 次后仍未确认游戏进程。")

    def _wait_pool_stopped(self, expected: _ListedInstance, deadline: float) -> None:
        reason = "Shutdown has not been confirmed."
        while True:
            try:
                self._remaining(deadline)
            except LDPlayerError:
                raise LDPlayerError(
                    f"Could not confirm shutdown before the LDPlayer cleanup deadline: {reason}"
                ) from None
            try:
                rows = self._list(deadline)
            except LDPlayerError as error:
                reason = str(error)
            else:
                current = next((row for row in rows if row.index == expected.index), None)
                if current is None:
                    reason = "Bound LDPlayer pool instance disappeared during cleanup."
                else:
                    if current.name != expected.name:
                        raise LDPlayerError("Bound LDPlayer pool instance was renamed during cleanup.")
                    if not current.running:
                        return
                    reason = "Bound LDPlayer pool instance is still running."
            time.sleep(min(0.2, max(0, deadline - time.time())))

    def _close_pool_instance(self, current: _ListedInstance, deadline: float) -> None:
        close_error = None
        confirmation_error = None
        try:
            self._run(
                [self.console_path, "quit", "--name", current.name], deadline, "instance close",
            )
        except LDPlayerError as error:
            close_error = error
            logging.getLogger(__name__).warning(
                "LDPlayer pool instance %d close command failed; checking final state: %s",
                current.index, error,
            )
        finally:
            # quit can report failure (or consume its entire deadline) while
            # shutdown continues asynchronously. Always verify with a fresh,
            # bounded budget under the same binding lock before releasing it.
            try:
                self._wait_pool_stopped(current, time.time() + self.command_timeout)
            except LDPlayerError as error:
                # Do not replace an unexpected exception or interruption from
                # quit; only reconcile the expected driver errors below.
                confirmation_error = error
        if confirmation_error is not None:
            raise confirmation_error from close_error

    def close(self, task_id: str) -> None:
        task_id, expected_name = self._task(task_id)
        deadline = time.time() + self.command_timeout
        with self._exclusive(deadline):
            if self.pool_indices:
                bindings, rows = self._pool_state(deadline)
                key, binding = self._pool_task(bindings, task_id)
                if binding is None:
                    return
                index = int(key)
                current = rows[index]
                if current.running:
                    self._close_pool_instance(current, deadline)
                binding["state"] = "idle"
                binding["taskId"] = None
                self._save_state(bindings, pool=True)
                if current.running:
                    _logger.info("任务 %s 收尾，已正常关闭雷电 %d 号并释放实例", task_id, index)
                return
            bindings = self._load_state()
            binding = bindings.get(task_id)
            if binding is None:
                return
            if binding.get("mode", "clone") != "clone":
                raise LDPlayerError("Login task is bound to a fixed pool; use its configured pool manager.")
            if binding.get("name") != expected_name:
                raise LDPlayerError("LDPlayer binding does not match the login task; restore service state.")
            current = self._find(self._list(deadline), expected_name)
            if current is None:
                return
            self._check_managed(current)
            binding["index"] = current.index
            if current.running:
                self._run(
                    [self.console_path, "quit", "--name", expected_name],
                    deadline,
                    "instance close",
                )
                while True:
                    current = self._find(self._list(deadline), expected_name)
                    if current is None or not current.running:
                        break
                    time.sleep(min(0.2, self._remaining(deadline)))
            self._save_state(bindings)
