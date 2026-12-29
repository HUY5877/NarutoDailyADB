"""共享任务时限，所有点击都由刚识别的游戏画面触发。"""
from datetime import datetime
import time

from naruto_daily.common.execution import check_execution, execution_sleep
from naruto_daily.common.visual import VisualError
from .rules import BEIJING
from .vision import Frame


class Session:
    def __init__(self, client, *, clock=time.monotonic, sleep=time.sleep,
                 now=lambda: datetime.now(BEIJING)):
        self.client = client
        self.clock = clock
        self.sleep = sleep
        self.now = now
        self.captured = float('-inf')

    def pause(self, seconds):
        execution_sleep(seconds, self.sleep)

    def read(self):
        check_execution()
        self.captured = self.clock()
        frame = Frame(self.client.battle_screenshot())
        check_execution()
        return frame

    def fresh(self, seconds=2.5):
        check_execution()
        return self.clock() - self.captured <= seconds

    def wait(self, predicate, description, timeout=10):
        end = self.clock() + timeout
        while self.clock() < end:
            frame = self.read()
            if predicate(frame) and self.fresh():
                return frame
            self.pause(.22)
        raise VisualError(f'未确认{description}，停止操作')

    def tap(self, point, delay=.38):
        if not self.fresh():
            raise VisualError('决斗场画面已过期，未点击')
        self.client.tap(*point)
        self.pause(delay)

    def swipe(self, start, end, duration, delay=.62):
        if not self.fresh():
            raise VisualError('决斗场画面已过期，未滑动')
        self.client.swipe(*start, *end, duration)
        self.pause(delay)
