"""只用发布包里的局部标记构造测试画面，不需要连上模拟器。"""
from contextlib import nullcontext
from datetime import datetime
import time

import numpy as np

from naruto_weekly.more.rules import BEIJING
from naruto_weekly.more.session import Session
from naruto_weekly.more.vision import Frame, markers


NOON = datetime(2026, 12, 29, 12, tzinfo=BEIJING)


def paste(frame, key, *, x=None, y=None):
    left, top, mask = markers()[key]
    x = left if x is None else x
    y = top if y is None else y
    h, w = mask.shape
    frame.bgr[y:y+h, x:x+w] = mask[:, :, None]


def screen(*keys):
    frame = Frame(np.zeros((1080, 1920, 3), np.uint8))
    for key in keys:
        paste(frame, key)
    return frame


def lobby(mode, *keys):
    return screen('lobby_' + mode, 'start_' + mode, *keys)


def menu():
    return screen('menu', 'menu_calendar', 'menu_task', 'card_duel', 'all_day', 'card_squad', 'noon')


def calendar():
    return screen('permanent', 'name_duel', 'current', 'name_squad', 'next', 'name_bond',
                  'closed', 'name_brawl')


def incomplete():
    frame = screen('points', 'challenge', 'full')
    frame.bgr[897:945, 409:496] = 0
    frame.bgr[910:932, 416:424] = (30, 202, 250)
    return frame


def tiers(start, *, skip=None, last=True):
    frame = screen('points', 'challenge', 'full')
    if last:
        paste(frame, 'last_stamp')
    for index in range(start, start+5):
        if index == skip:
            continue
        x = 759 + round(143.5 * (index-start))
        paste(frame, 'stamp', x=x-45)
        paste(frame, 'tier_' + str(index), x=x-16)
    return frame


def all_tiers():
    return [tiers(n).bgr for n in (1, 6, 11, 16)]


class Replay:
    def __init__(self, *frames):
        self.frames = iter(frames)
        self.inputs = []
        self.t = time.monotonic()
        self.date = NOON
        self.session = Session(self, clock=lambda: self.t, sleep=self.wait, now=lambda: self.date)

    def wait(self, seconds):
        self.t += seconds

    def screen_size(self):
        return 1920, 1080

    def battle_screenshot(self):
        self.wait(.1)
        return next(self.frames)

    def tap(self, x, y):
        self.inputs.append((x, y))

    def swipe(self, x, y, x2, y2, ms):
        self.inputs.append((x, y, x2, y2, ms))

    def battle_capture(self, verify):
        return nullcontext()

    def battle_taps(self, buttons):
        return nullcontext()
