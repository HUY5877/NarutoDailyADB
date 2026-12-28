"""团本只按需读当前画面。回放留图由实测工具单独负责。"""
import logging
from mmap import ACCESS_READ, mmap
from pathlib import Path
from subprocess import TimeoutExpired
from tempfile import TemporaryFile

import cv2
import numpy as np

from naruto_daily.common.adb_client import AdbError, AdbScreenshotInterrupted
from naruto_daily.common.execution import (PhaseDeadlineExceeded, check_execution, execution_phase_scope,
                                           retry_observation, stage_timeout)
from naruto_daily.common.ldplayer_capture import FRAME_SIZE
from naruto_daily.common.visual import VisualError, decode_frame_once

LOGGER = logging.getLogger('naruto_daily')
LIVE_DIR = Path('E:/NarutoDailyADB/replays/team-raids-live')


def retry_raid_capture(capture):
    """正式任务只重试读图，保留调用处的战场、领奖行和原截止时间。"""
    def observe():
        try:
            return capture()
        except (AdbError, TimeoutExpired) as exc:
            raise VisualError(f'ADB 取图暂时失败（{type(exc).__name__}）') from exc

    return retry_observation(observe, name='团本截图')


def native_png(reader, *, size=None):
    """仅请求当前一帧。通道不可用时由调用方决定是否重取。"""
    if reader is None or reader.failed:
        return None
    pixels = reader.capture(min(3 if reader.previous is None else 1, stage_timeout(3)))
    check_execution()
    if not pixels or len(pixels) != FRAME_SIZE:
        reader.failed = True
        LOGGER.warning('雷电团本取图中断，已停用该通道')
        return None
    if reader.was_black:
        return None
    # 雷电的第一行是屏幕底部。先在连续的原始数据上缩放，释放原图再原地翻转。
    bgr = np.frombuffer(pixels, np.uint8).reshape(1080, 1920, 3)
    if size is not None:
        bgr = cv2.resize(bgr, size, interpolation=cv2.INTER_AREA)
        del pixels
        cv2.flip(bgr, 0, dst=bgr)
    else:
        bgr = bgr[::-1]
    ok, png = cv2.imencode('.png', bgr, [cv2.IMWRITE_PNG_COMPRESSION, 1])
    if not ok:
        raise VisualError('雷电团本画面编码失败')
    return png


def _adb_png(client):
    # 单次 screencap 可能卡在已通关的画面。只重取一次新图，不重复前一步输入。
    for attempt in range(2):
        try:
            with execution_phase_scope(5):
                return client.screenshot()
        except AdbScreenshotInterrupted:
            check_execution()
            if attempt:
                raise
            LOGGER.warning('团本 ADB 截图中断，重新获取当前画面')
        except PhaseDeadlineExceeded as exc:
            check_execution()
            if attempt:
                raise VisualError('团本连续两次 ADB 截图超时，停止操作') from exc
            LOGGER.warning('团本 ADB 截图超时，重新获取当前画面')


def read_screen(client, reader=None, *, size=None):
    check_execution()
    png = native_png(reader, size=size)
    adb = png is None
    if adb:
        png = _adb_png(client)
    if len(png) == 0:
        raise VisualError('无法解析空白团本截图')
    # 没有 E 盘的设备只处理当前帧，不在别的盘上创建截图目录。
    if not LIVE_DIR.is_absolute() or not Path(LIVE_DIR.anchor).is_dir():
        image = decode_frame_once(png)
    else:
        try:
            LIVE_DIR.mkdir(parents=True, exist_ok=True)
            with TemporaryFile(dir=LIVE_DIR, suffix='.png') as file:
                file.write(png)
                del png
                file.flush()
                with mmap(file.fileno(), 0, access=ACCESS_READ) as data:
                    image = decode_frame_once(data)
        except OSError as exc:
            raise VisualError(f'团本临时截图读写失败，请检查 {LIVE_DIR}') from exc
    if adb and size is not None:
        # ADB 返回的是独立原图，必须先验分辨率，不能把错误画面缩成可点击尺寸。
        if image.shape[:2] != (1080, 1920):
            raise VisualError('团队副本仅支持 1920×1080 横屏，已停止操作')
        return cv2.resize(image, size, interpolation=cv2.INTER_AREA)
    return image
