"""只传本局复核过的结算画面。图片不落盘，也不经过任务日志。"""
from contextlib import contextmanager
from contextvars import ContextVar
import logging
from typing import Callable


# 子进程每行上限为 1 MB，给 Base64 和 JSON 留出空间。
MAX_SETTLEMENT_BYTES = 700_000
_sender: ContextVar[Callable[[bytes], None] | None] = ContextVar('raid_settlement_sender', default=None)


@contextmanager
def settlement_reporting(send: Callable[[bytes], None]):
    token = _sender.set(send)
    try:
        yield
    finally:
        _sender.reset(token)


def report_settlement(bgr):
    send = _sender.get()
    if send is None:
        return
    import cv2

    try:
        for quality in (90, 75, 55):
            ok, jpeg = cv2.imencode('.jpg', bgr, [cv2.IMWRITE_JPEG_QUALITY, quality])
            if ok and jpeg.nbytes <= MAX_SETTLEMENT_BYTES:
                send(jpeg.tobytes())
                return
    except Exception:
        # 通知失败后仍须返回游戏领取奖励，不重发可能已送达的图片。
        pass
    logging.getLogger('naruto_daily').warning('未能上报团本结算图，继续领奖')
