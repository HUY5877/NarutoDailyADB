"""实战按画面逐步推进。切图、阵亡及结算期间停止出招。"""
import logging

from naruto_daily.common.execution import check_execution
from naruto_daily.common.visual import VisualError
from .navigation import JOYSTICK, cover, direction, travel
from ..pursuit import Pursuit
from ..vision import live_frames

LOGGER = logging.getLogger('naruto_daily')
SKILLS = ((1500, 960), (1535, 750), (1725, 650), (1715, 885))


class Battle:
    def __init__(self, raid):
        self.raid = raid
        self.client = raid.client
        self.clock = raid.clock
        self.pursuit = Pursuit()
        self.stage = None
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
        # 小段攻击后重新截图，避免跨过换房或结算。通道不可用时走普通 ADB。
        if tap is None:
            for point in SKILLS:
                check_execution()
                self.client.tap(*point)
        else:
            end = now + .86
            while self.clock() < end:
                check_execution()
                tap()
                self.raid.pause(.035)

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

    def run(self):
        last_seen = self.clock()
        last_exit = None
        with live_frames(self.raid) as frame, self.client.battle_taps(SKILLS) as tap:
            while self.clock() - last_seen < 90:
                f = frame()
                if f.victory:
                    self.raid.progress(5, '已确认通关十尾人柱力')
                    return f
                stage = f.stage
                # 失败结算可能盖在战斗界面上。也有直接回到大厅的情况，连续两帧核实。
                exit_page = None
                if f.failure:
                    exit_page = 'failure'
                elif not stage and self.clock() - last_seen >= 2:
                    if f.page in ('home', 'hall', 'menu', 'ten', 'teams', 'missions'):
                        exit_page = f.page
                    elif self.stage and f.page in ('host', 'member', 'expired_room'):
                        exit_page = f.page
                if exit_page and exit_page == last_exit:
                    return f
                last_exit = exit_page
                if exit_page:
                    self.raid.pause(.6)
                    continue
                if self.stage and stage and stage < self.stage:
                    self.raid.pause(.3)
                    continue
                if not stage:
                    if f.has('skip', .89):
                        self.raid.tap(1285, 68)
                    else:
                        self.raid.pause(.35)
                    continue
                pos = f.tile(stage)
                if pos is None or not (f.attack_button or f.has('guide', .63) or f.has('members', .70)):
                    self.raid.pause(.3)
                    continue
                last_seen = self.clock()
                self.step(f, stage, pos, tap)
        raise VisualError('十尾人柱力长时间没有可操作的战斗画面，未确认通关')
