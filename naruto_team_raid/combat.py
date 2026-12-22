"""团本战斗中分段发送技能，切图后重新判断。"""
from naruto_daily.common.execution import check_execution

SKILLS = ((1500, 960), (1535, 750), (1725, 650), (1715, 885))


class Combat:
    def __init__(self, raid):
        self.raid = raid
        self.client = raid.client
        self.clock = raid.clock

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
