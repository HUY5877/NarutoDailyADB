"""雷电自带的截图接口。厂商库只在短期子进程内加载。"""
from __future__ import annotations

import ctypes
import logging
import re
import struct
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from queue import Empty, Queue
from threading import Thread

LOGGER = logging.getLogger('naruto_daily')
FRAME_SIZE = 1920 * 1080 * 3
# 雷电返回从下往上的 24 位 BGR，行宽 5760 字节已按四字节对齐。
# 直接加 14 字节文件头和 40 字节位图信息头，像素顺序与无压缩 BMP 一致。
BMP_HEADER = struct.pack('<2sI4xIIiiHH24x', b'BM', 54 + FRAME_SIZE, 54, 40, 1920, 1080, 1, 24)
CAPTURE_OFFSETS = (0., .05, .20)


def _player(listing: bytes, index: int, *, for_capture: bool = True) -> int | None:
    # list2 输出名称可能包含逗号。取末尾固定字段，PID 用播放器而非虚拟机进程。
    for line in listing.splitlines():
        if line.partition(b',')[0] != str(index).encode():
            continue
        fields = line.rsplit(b',', 8)
        if len(fields) != 9 or fields[3] != b'1':
            return None
        if for_capture and fields[6:8] != [b'1920', b'1080']:
            return None
        if fields[4].isdigit() and int(fields[4]) > 0:
            return int(fields[4])
    return None


def _device(console: Path, serial: str, *, for_capture: bool = True) -> tuple[int, int] | None:
    match = re.fullmatch(r'emulator-(\d{4,5})', serial)
    if not match:
        return None
    # 端口仅用于挑选候选实例，真正选定前还要由雷电核实序列号。
    index = (int(match[1])-5554)//2
    if index < 0:
        return None

    def run(*args):
        return subprocess.check_output([str(console), *args], timeout=1.5, stderr=subprocess.DEVNULL)

    pid = _player(run('list2'), index, for_capture=for_capture)
    if pid and run('adb', '--index', str(index), '--command', 'get-serialno').strip() == serial.encode():
        return index, pid
    return None


class _ScreenAPI(ctypes.Structure):
    # LDPlayer 9 的 IScreenShotClass 接口。仅使用 cap 和 release。
    _fields_ = [('destructor', ctypes.c_void_p),
                ('cap', ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p)),
                ('release', ctypes.CFUNCTYPE(None, ctypes.c_void_p))]


def _serve(folder: Path, serial: str):
    device = _device(folder / 'ldconsole.exe', serial)
    if not device:
        return
    library = ctypes.WinDLL(str(folder / 'ldopengl64.dll'))
    create = library.CreateScreenShotInstance
    create.argtypes = ctypes.c_uint, ctypes.c_uint
    create.restype = ctypes.POINTER(ctypes.POINTER(_ScreenAPI))
    screen = create(*device)
    if not screen:
        return
    api = screen[0].contents
    try:
        while sys.stdin.buffer.read(1) == b'C':
            pixels = api.cap(screen)
            if not pixels:
                break
            sys.stdout.buffer.write((ctypes.c_ubyte * FRAME_SIZE).from_address(pixels))
            sys.stdout.buffer.flush()
    finally:
        api.release(screen)


class FrameReader:
    """每次请求一张完整画面。没有预取队列，超时后整个通道作废。"""

    def __init__(self, process):
        self.process = process
        self.frames = Queue()
        self.previous = None
        self.was_black = False
        self.failed = False
        self.reader = Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        # 由读取线程关管道，避免主线程在退出超时后又卡在缓冲区的读取锁上。
        try:
            with self.process.stdout as pipe:
                # 先等子进程开始写。直接 read(FRAME_SIZE) 会在空闲时也预留一整帧。
                while pipe.peek(1):
                    data = pipe.read(FRAME_SIZE)
                    if self.failed or len(data) != FRAME_SIZE:
                        break
                    self.frames.put(data)
                    del data
        except (OSError, ValueError):
            pass
        finally:
            self.frames.put(None)

    def _capture_offsets(self):
        yield from CAPTURE_OFFSETS
        # 给黑屏转场多一次刷新机会，绝不把重复帧交给点击逻辑。
        if self.was_black:
            yield .75

    def capture(self, timeout):
        if self.failed:
            return None
        started = time.monotonic()
        deadline = started + timeout
        # 只为完整的重复帧等待刷新。短暂停帧先等 50 毫秒，仍相同再等到 200 毫秒。
        # 空帧、超时或通道中断都不重试，所有读取共用原时限。
        for offset in self._capture_offsets():
            if offset >= timeout:
                break
            delay = started + offset - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            if time.monotonic() >= deadline:
                break
            try:
                self.process.stdin.write(b'C')
                self.process.stdin.flush()
                data = self.frames.get(timeout=max(0, deadline - time.monotonic()))
            except (Empty, OSError, ValueError):
                break
            if not data or time.monotonic() >= deadline:
                break
            # 判重只保留一个整数。即使碰撞也只会多复查，不会复用旧图。
            key = hash(data)
            if key != self.previous:
                if offset >= CAPTURE_OFFSETS[-1]:
                    LOGGER.info('雷电截图短暂停帧后已刷新，继续使用新画面')
                self.previous = key
                self.was_black = data[0] == 0 and data.count(0) == len(data)
                return data
            del data
        else:
            LOGGER.info('雷电连续返回同一帧，关闭当前截图通道')
        self.failed = True
        self.previous = None
        return None

    def close(self):
        self.failed = True
        self.previous = None
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            self.process.wait(timeout=.5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            try:
                self.process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                LOGGER.warning('雷电截图子进程结束较慢，已停用该通道')
                return
        self.reader.join(timeout=1)


@contextmanager
def open_frames(adb_path: Path, serial: str | None):
    folder = adb_path.parent
    if (sys.platform != 'win32' or ctypes.sizeof(ctypes.c_void_p) != 8 or not serial
            or not adb_path.is_absolute() or adb_path.name.lower() != 'adb.exe'
            or not (folder / 'ldopengl64.dll').is_file() or not (folder / 'ldconsole.exe').is_file()):
        yield None
        return
    try:
        process = subprocess.Popen(
            [sys.executable, '-I', '-B', str(Path(__file__).resolve()), str(folder), serial],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)
    except OSError:
        LOGGER.info('雷电截图进程未启动，本场沿用 ADB')
        yield None
        return
    reader = FrameReader(process)
    try:
        yield reader
    finally:
        reader.close()


if __name__ == '__main__':
    _serve(Path(sys.argv[1]), sys.argv[2])
