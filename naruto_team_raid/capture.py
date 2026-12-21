"""团本只按需读当前画面。回放留图由实测工具单独负责。"""
import logging
from mmap import ACCESS_READ, mmap
from pathlib import Path
from tempfile import TemporaryFile

import cv2
import numpy as np

from naruto_daily.common.execution import check_execution, stage_timeout
from naruto_daily.common.ldplayer_capture import FRAME_SIZE
from naruto_daily.common.visual import VisualError, decode_frame_once

LOGGER = logging.getLogger('naruto_daily')
LIVE_DIR = Path('E:/NarutoDailyADB/replays/team-raids-live')


def native_png(reader):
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
    # 雷电的第一行是屏幕底部。用无损图暂存，识别不受回放 JPG 压缩的影响。
    bgr = np.frombuffer(pixels, np.uint8).reshape(1080, 1920, 3)[::-1]
    ok, png = cv2.imencode('.png', bgr, [cv2.IMWRITE_PNG_COMPRESSION, 1])
    if not ok:
        raise VisualError('雷电团本画面编码失败')
    return png


def read_screen(client, reader=None):
    check_execution()
    png = native_png(reader)
    if png is None:
        png = client.screenshot()
    if len(png) == 0:
        raise VisualError('无法解析空白团本截图')
    # 没有 E 盘的设备只处理当前帧，不在别的盘上创建截图目录。
    if not LIVE_DIR.is_absolute() or not Path(LIVE_DIR.anchor).is_dir():
        return decode_frame_once(png)
    try:
        LIVE_DIR.mkdir(parents=True, exist_ok=True)
        with TemporaryFile(dir=LIVE_DIR, suffix='.png') as file:
            file.write(png)
            del png
            file.flush()
            with mmap(file.fileno(), 0, access=ACCESS_READ) as data:
                return decode_frame_once(data)
    except OSError as exc:
        raise VisualError(f'团本临时截图读写失败，请检查 {LIVE_DIR}') from exc
