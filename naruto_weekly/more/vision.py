"""只在 1920×1080 游戏画面找局部界面标记，不读取账号或联网调用模型。"""
from functools import cache, cached_property
from pathlib import Path

import cv2 as cv
import numpy as np

from naruto_daily.common.visual import VisualError, decode_frame_once
from .rules import Card, RULES


@cache
def markers():
    # 键为「名称@原图左边,上边」，值为局部控件的 32 级灰度。小箱分值取最暗色道。
    result = {}
    with np.load(Path(__file__).with_name('markers.npz'), allow_pickle=False) as data:
        for key in data.files:
            name, origin = key.split('@')
            x, y = map(int, origin.split(','))
            result[name] = x, y, data[key]
    return result


def best(area, template):
    if any(a < b for a, b in zip(area.shape, template.shape)):
        return 0., (0, 0)
    scores = cv.matchTemplate(area, template, cv.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv.minMaxLoc(scores)
    h, w = template.shape
    return score, (x + w // 2, y + h // 2)


def classify(area, names, threshold=.82):
    scores = sorted(((best(area, markers()[name][2])[0], name) for name in names), reverse=True)
    if scores[0][0] >= threshold and scores[0][0] - scores[1][0] > .03:
        return scores[0][1]


class Frame:
    def __init__(self, data):
        self.bgr = decode_frame_once(data) if isinstance(data, bytes) else data
        if self.bgr.shape != (1080, 1920, 3):
            raise VisualError('更多玩法只支持 1920×1080 安卓横屏，已停止操作')

    @cached_property
    def gray(self):
        return cv.cvtColor(self.bgr, cv.COLOR_BGR2GRAY)

    def find(self, name, box=None, *, threshold=.86, margin=10):
        x, y, mark = markers()[name]
        h, w = mark.shape
        left, top, right, bottom = box or (max(x-margin, 0), max(y-margin, 0),
                                           x+w+margin, y+h+margin)
        score, (cx, cy) = best(self.gray[top:bottom, left:right], mark)
        if score < threshold:
            return None
        x, y = left + cx, top + cy
        # 相关系数对整体变暗不敏感，排除弹窗下方被遮住的按钮。
        patch = self.gray[y-h//2:y-h//2+h, x-w//2:x-w//2+w]
        if cv.mean(patch)[0] >= .68 * cv.mean(mark)[0]:
            return x, y

    @cached_property
    def menu(self):
        return bool(self.find('menu') and self.find('menu_calendar') and self.find('menu_task'))

    @cached_property
    def lobby(self):
        for name in RULES:
            if self.find('lobby_' + name) and self.find('start_' + name):
                return name

    @cached_property
    def calendar(self):
        result = {}
        labels = [key for key in markers() if key.startswith('name_')]
        for top, bottom in ((247, 525), (605, 879)):
            for x in (409, 686, 963, 1242, 1519):
                status = classify(self.gray[top-32:top+32, x-128:x+128],
                                  ('permanent', 'current', 'next', 'closed'))
                if not status:
                    continue
                label = classify(self.gray[bottom-33:bottom+33, x-125:x+125], labels)
                if label:
                    name = label.removeprefix('name_')
                    if name in result:
                        return {}
                    result[name] = status
        return result

    @cached_property
    def cards(self):
        if not self.menu or self.find('closed_toast'):
            return {}
        result = {}
        for mode in RULES:
            name = self.find('card_' + mode, (0, 192, 1820, 729), threshold=.83)
            if not name:
                continue
            x = name[0] + 63
            hours = classify(self.gray[923:1002, max(0, x-221):min(1810, x+219)],
                             ('all_day', 'noon'))
            if hours:
                result[mode] = Card((name[0] + 55, 598), hours)
        return result


def stable_cards(before, after):
    """横滑或进场动画结束后才允许点击，永远返回后一帧的位置。"""
    if before.keys() != after.keys():
        return {}
    for mode, card in after.items():
        old = before[mode]
        if old.hours != card.hours or abs(old.center[0] - card.center[0]) > 6:
            return {}
    return after
