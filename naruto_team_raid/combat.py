"""团本战斗中分段发送技能，切图后重新判断。"""
import logging

import cv2

from naruto_daily.common.execution import check_execution
from naruto_daily.common.visual import VisualError

LOGGER = logging.getLogger('naruto_daily')
SKILLS = ((1500, 960), (1535, 750), (1725, 650), (1715, 885))


def boss_health_bar(frame):
    bar = frame.bgr[749:757, 269:810]
    colored = cv2.inRange(bar, (0, 18, 170), (110, 227, 255))
    if cv2.countNonZero(colored) >= colored.size * .88:
        return bar


class HealthWatch:
    """按首领血条颜色判断是否连续打空，只保存均值。"""

    def __init__(self):
        self.value = None
        self.since = self.seen = 0

    def stalled(self, frame, elapsed):
        bar = boss_health_bar(frame)
        if bar is None:
            self.value = None
            return False
        # 血条在红、橙、黄之间逐层变化，绿色通道可以区分这三种颜色。
        value = cv2.mean(bar)[1]
        if self.value is None or elapsed - self.seen > 3 or abs(value - self.value) > 1.4:
            self.value, self.since = value, elapsed
        self.seen = elapsed
        return elapsed - self.since > 7.5


class Combat:
    def __init__(self, raid):
        self.raid = raid
        self.client = raid.client
        self.clock = raid.clock
        self.network_notice = None

    def observing_battle(self, last_seen, local_timeout):
        # 正式任务保留战斗上下文等转场和网络恢复，不能因局部静默时间到期而退出旧战场。
        check_execution()
        return self.raid.formal or self.clock() - last_seen < local_timeout

    def wait_for_network(self, frame):
        if frame.page != 'notice':
            return False
        if frame.reconnect_prompt:
            notice = '网络重连提示'
        elif frame.server_timeout:
            notice = '服务器响应超时提示'
        else:
            return False
        if self.network_notice != notice:
            LOGGER.warning('%s检测到游戏%s，暂停操作，等待恢复', self.raid.name, notice)
            self.network_notice = notice
        # 弹窗背后可能仍有小地图、技能或结算按钮，等待它自行消失。
        self.raid.pause(.8)
        return True

    def check_network_timeout(self):
        if self.network_notice:
            raise VisualError(f'{self.raid.name}出现{self.network_notice}后未恢复战斗，未确认通关')

    def attack(self, tap):
        # 小段攻击后重新截图，避免跨过换房或结算。通道不可用时走普通 ADB。
        if tap is None:
            for point in SKILLS:
                check_execution()
                self.client.tap(*point)
        else:
            end = self.clock() + .86
            while self.clock() < end:
                check_execution()
                tap()
                self.raid.pause(.035)
