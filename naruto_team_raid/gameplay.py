"""团本「玩法」频道。每局最多尝试一次，发言内容只由当前执行者提供。"""
from pathlib import Path

import cv2

from .vision import markers


def map_phase(frame):
    """十二人团本地图左上角的阶段数字。单次小战、选队和加载页都不是新阶段。"""
    # 人数从两位减到一位时，剩余时间和阶段数字一起向左移。
    if not frame.find('phase_time', (200, 6, 343, 49), .73):
        return None
    scores = []
    band = frame.mask[8:49, 112:183]
    for phase in range(1, 5):
        marker = markers()[f'phase_{phase}']
        score = cv2.matchTemplate(band, marker, cv2.TM_CCOEFF_NORMED).max()
        scores.append((float(score), phase))
    (best, phase), (next_best, _) = sorted(scores, reverse=True)[:2]
    if best > .80 and best - next_best > .18:
        return phase


def phase_finished(frame):
    """第一、二、三阶段打完时会弹窗。只确认阶段已完成，不处理退团或付费弹窗。"""
    return (not frame.has('cancel')
            and frame.has('phase_done', .92)
            and frame.has('phase_ok', .91))


def gameplay_selected(frame):
    """玩法标签必须高亮。默认打开的组织频道、世界频道和聊天记录里的字都不能代替选中状态。"""
    if not frame.has('gameplay_tab', .85):
        return False
    yellow = cv2.inRange(frame.hsv[424:482, 26:125], (13, 125, 132), (34, 255, 255))
    return cv2.countNonZero(yellow) > 670


def ready_to_send(frame):
    if not gameplay_selected(frame) or not frame.has('send_message', .87):
        return False
    if frame.has('confirm') or frame.has('cancel'):
        return False
    # 空白框和灰色占位文字都没有输入后的深色字迹。
    ink = cv2.inRange(frame.hsv[733:778, 144:436, 2], 0, 100)
    return 80 < cv2.countNonZero(ink) < ink.size // 2


class StageMessages:
    """进本后首次可用时才发。换阶段、重连和结果不明都不能重发。"""

    def __init__(self, match_dir):
        self.match_dir = Path(match_dir)

    def attempted(self, phase):
        if type(phase) is not int or not 1 <= phase <= 4:
            return False
        # 旧版本分阶段存记录。更新后接着同一局时，任一阶段已发送都算发过。
        return (self.match_dir / 'play-sent').exists() or any(
            (self.match_dir / f'play-stage-{i}').exists() for i in range(1, 5))

    def send_once(self, phase, frame, send):
        if type(phase) is not int or not 1 <= phase <= 4:
            return False
        if self.attempted(phase) or not ready_to_send(frame):
            return False
        try:
            (self.match_dir / 'play-sent').touch(exist_ok=False)
        except FileExistsError:
            return False
        send()
        return True
