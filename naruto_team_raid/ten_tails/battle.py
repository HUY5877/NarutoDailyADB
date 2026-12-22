"""实战按画面逐步推进。切图、阵亡及结算期间停止出招。"""
import logging

from naruto_daily.common.execution import check_execution
from .navigation import JOYSTICK, cover, direction, travel
from ..pursuit import Pursuit
from ..combat import SKILLS as SKILLS
from ..six_player import SixPlayerBattle

LOGGER = logging.getLogger('naruto_daily')


class Battle(SixPlayerBattle):
    def __init__(self, raid):
        super().__init__(raid)
        self.pursuit = Pursuit()
        self.pos = self.previous = None
        self.way = None
        self.attempt = 0
        self.cover_until = 0
        self.cover_start = 0
        self.cover_moves = 0

    def move(self, command):
        check_execution()
        self.client.swipe(*JOYSTICK, *command)

    def fight(self, frame, tap):
        now = self.clock()
        if self.stage == 3:
            if frame.find('warning', (460, 140, 972, 241)):
                # 爆发动画会把连续两次截图隔开数秒，尾声的同一条提示不能再停一轮。
                if not self.cover_until or now > self.cover_until + 3:
                    LOGGER.info('十字奉火倒计时，暂停攻击寻找附近卷轴')
                    self.cover_start = now
                    self.cover_moves = 0
                # 倒计时之后还有「爆发预备」。持续可见时延后恢复，不能重新计一轮。
                self.cover_until = max(self.cover_start + 16.5, now + 1.8)
                if now - self.cover_start < 9 and self.cover_moves < 3:
                    command = cover(frame)
                    if command:
                        self.cover_moves += 1
                        self.move(command)
                self.raid.pause(.38)
                return
            if now < self.cover_until:
                self.raid.pause(.3)
                return
        if self.attempt == 0:
            if self.stage == 1 and self.pos == (0, 1):
                self.move((48, 820, 820))
            elif self.stage == 1:
                self.move((600, 787, 850))
            elif self.stage == 2 and self.pos == (1, 0):
                self.move((600, 744, 1500))
            elif self.stage == 3:
                # 从上方房间返回时出生在右门旁，向右会立刻走回原房。
                self.move((44 if self.previous == (4, 3) else 612, 797, 1270))
            self.attempt += 1
            return
        if self.stage == 3 and self.pos == (4, 4):
            command = self.pursuit.follow(frame, now)
            if command:
                LOGGER.info('十尾人柱力首领离开画面，沿箭头向%s追击', '左' if command[0] < JOYSTICK[0] else '右')
                self.move(command)
                self.raid.pause(.25)
                return
        self.attack(tap)

    def step(self, frame, stage, pos, tap):
        if (stage, pos) != (self.stage, self.pos):
            if stage != self.stage:
                self.raid.progress(stage + 1, '十尾人柱力进入第 %d 阶段', stage)
            self.previous = self.pos if self.stage == stage else None
            self.stage, self.pos = stage, pos
            self.way = None
            self.pursuit = Pursuit()
            self.cover_until = 0
            LOGGER.info('十尾人柱力第 %d 阶段，第 %d 行第 %d 列', stage, pos[1] + 1, pos[0] + 1)
            self.raid.pause(.4)
            return
        way = direction(frame, stage, pos)
        if way == 'wait':
            # 箭头闪烁时保留上次的移动次数，不能重放出生点的大步移动。
            self.raid.pause(.45)
            return
        if way != self.way:
            self.way = way
            self.attempt = 0
        if way == 'fight' and not frame.attack_button:
            self.raid.pause(.45)
        elif way == 'fight':
            self.fight(frame, tap)
        else:
            command = travel(frame, stage, pos, self.previous, way, self.attempt, self.raid.member)
            self.move(command)
            self.attempt += 1
            if self.attempt == 4:
                LOGGER.info('十尾人柱力仍在原格，根据脚下光圈和门的位置继续修正')
            self.raid.pause(1.6)
