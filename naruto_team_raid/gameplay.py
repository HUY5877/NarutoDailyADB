"""十二人团本地图阶段和阶段结束提示。"""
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
