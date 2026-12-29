"""实战按画面逐步推进。切图、阵亡及结算期间停止出招。"""
import logging

from naruto_daily.common.execution import check_execution
from .navigation import (JOYSTICK, clear_scroll_row, closing_on_scroll, cover_correction, cover_plan,
                         direction, faint_scroll_pair, firing_away, first_alignment, front_wall, hand_hits, has_cover,
                         steer, travel)
from ..pursuit import Pursuit
from ..combat import HealthWatch, SKILLS as SKILLS
from ..six_player import SixPlayerBattle, fallen_before_return

LOGGER = logging.getLogger('naruto_daily')


class Battle(SixPlayerBattle):
    def __init__(self, raid):
        super().__init__(raid)
        self.pursuit = Pursuit(confirm_blink=True)
        self.first_health = HealthWatch()
        self.hand_edge = None
        self.last_hand_hits = None
        self.front_edge = None
        self.adjust_after = 0
        self.pos = self.previous = None
        self.pending_hand = None
        self.way = None
        self.attempt = 0
        self.cover_until = 0
        self.cover_start = 0
        self.cover_moves = 0
        self.cover_aim = None
        self.covered = False
        self.cover_seen = {}
        self.cover_pair = None
        self.reached_boss = False
        self.attacked_boss = False

    def run(self):
        result = super().run()
        if result.victory and self.stage == 3 and not self.attacked_boss:
            # 队友已打完时仍应正常结算，不能因为自己没出招就重开或再次使用门票。
            detail = '已到最终首领房，未记录到出招' if self.reached_boss else '未确认进入最终首领房'
            LOGGER.warning('十尾人柱力队伍已胜利，本号%s，最后位置为第 %d 行第 %d 列',
                           detail, self.pos[1] + 1, self.pos[0] + 1)
        return result

    def move(self, command):
        check_execution()
        self.client.swipe(*JOYSTICK, *command)

    def room_entry_denied(self, frame):
        # 次数为零时场内玩家仍可战斗。只有在非战斗房明确收到两段禁入提示才停止寻门。
        # 顶部公告会遮挡阶段，单独核对小地图、复活栏和右侧菜单。
        return (not frame.attack_button and frame.has('revives_exhausted', .84)
                and frame.has('room_entry_denied', .84) and frame.has('map', .68)
                and frame.has('revive', .67) and (frame.has('guide', .63) or frame.has('members', .70)))

    def first_move(self, frame, now):
        left_room = self.pos == (0, 1)
        stalled = self.first_health.stalled(frame, now)
        previous, self.hand_edge = self.hand_edge, None
        hits, self.last_hand_hits = self.last_hand_hits, None
        edge, self.front_edge = self.front_edge, None
        if now < self.adjust_after:
            return
        # 血条是全队共享的，队友命中时本号仍可能在外墙朝反方向打。
        front = self.pos == (1, 0)
        near_gate = not front and frame.near_blue_door(1380 if left_room else 80, 650)
        correction = first_alignment(frame, self.pos[0], near_gate)
        if correction:
            self.first_health = HealthWatch()
            # 技能突进会吃掉回身动作。仍能看到本号冲过头时，尽早纠正下一次出招方向。
            self.adjust_after = now + (4 if correction[0] == JOYSTICK[0] else 2.5)
            return correction
        if front:
            if stalled:
                command, self.front_edge = front_wall(frame, now, edge)
                if command:
                    self.first_health = HealthWatch()
                    self.adjust_after = now + 4
                    return command
            # 被特效挡住且血条一直不动时，先上移一次。没有脚圈依据不猜左右。
            if stalled and self.attempt == 1:
                self.attempt += 1
                self.first_health = HealthWatch()
                return 328, 550, 850
            return
        if stalled:
            # 手房两端都能打空。传送门在靠营地一端，往反方向短移。
            self.first_health = HealthWatch()
            return (602 if left_room != near_gate else 54), 680, 570
        if not near_gate and self.first_health.value is not None:
            # 本号可能已经冲到技能键后面。组队血条仍在下降时，复核两帧命中位置再短移回身。
            pixels = hand_hits(frame, self.pos[0])
            if pixels:
                health = self.first_health.value
                if (hits and 0 < now - hits[0] <= 2.8 and abs(pixels - hits[1]) >= 120
                        and abs(health - hits[2]) > 1.4):
                    LOGGER.info('十尾手部连续两帧命中数字集中在%s侧，向手掌短移回身', '右' if left_room else '左')
                    self.first_health = HealthWatch()
                    self.adjust_after = now + 4
                    return (602 if left_room else 54), 780, 510
                self.last_hand_hits = now, pixels, health
        if self.first_health.value is not None or self.attempt != 2:
            return
        # 第一击始终没打中时根本不显示血条。连续两帧看到同一截脚圈才往内走一次。
        y = frame.hand_edge_ring(left_room)
        if y and not near_gate:
            self.hand_edge = now, y
            if previous and 0 < now - previous[0] < 2.8 and abs(y - previous[1]) < 24:
                self.attempt += 1
                return (607 if left_room else 49), 682, 1120

    def _faint_scroll_step(self, frame, now, previous):
        if frame.impact_flash:
            return
        scrolls = frame.scrolls()
        self.cover_seen.update((p, now) for p in scrolls)
        pair = faint_scroll_pair(frame, scrolls)
        if not pair:
            return
        self.cover_pair = (now, *pair)
        if not previous or not 0 < now - previous[0] <= 2.8:
            return
        (x, y), (tx, ty) = pair
        _, (px, py), (sx, sy) = previous
        if abs(x-px) > 32 or abs(y-py) > 18 or abs(tx-sx) > 36 or abs(ty-sy) > 14:
            return
        # 只用当前帧计算第一步，不把断弧当作后续补步的依据。
        step = steer(tx-x, ty-y)
        if self.clock() + step[2] / 1000 + .15 <= self.cover_start + 9:
            return step

    def _seek_cover(self, frame, now):
        previous, self.cover_pair = self.cover_pair, None
        elapsed = now - self.cover_start
        if elapsed >= 10 or self.covered or self.cover_moves >= 4:
            return
        boss = self.pos == (4, 4)
        if boss and has_cover(frame):
            # 白罩会被爆发和队友遮住。确认本号已取盾后，本轮不再追其他卷轴或补步。
            self.covered = True
            self.cover_aim = None
            LOGGER.info('十字奉火已确认本号护罩，停止寻找卷轴')
            return
        aim = self.cover_aim
        recent = boss and aim and 0 < now - aim[0] <= 3.2
        seen = ()
        first = boss and not self.cover_moves and elapsed < 9
        if first and not frame.cover_feet():
            plan = None
            command = self._faint_scroll_step(frame, now, previous)
        else:
            if first:
                seen = [p for p, t in self.cover_seen.items() if 0 < now - t <= 2.8]
            elif boss and self.cover_moves == 2 and elapsed < 9:
                # 第二步可能被击飞。脚圈消失时只记下摇杆旁的下排卷轴，
                # 落地后还要在当前画面重新认出纸面和金边。
                if not frame.cover_feet():
                    self.cover_seen.clear()
                    if not frame.impact_flash:
                        self.cover_seen.update((p, now) for p in frame.scrolls()
                                               if 105 < p[0] <= 360 and 680 <= p[1] < 745)
                    return
                seen = [p for p, t in self.cover_seen.items() if 0 < now - t <= 1.4]
            plan = cover_plan(frame, seen)
            command = plan[0] if plan else None
        if self.cover_moves == 3:
            # 第四步不能重新找卷轴。仅在脚圈和剩余距离都明确时补一次，给输入留余量。
            if not recent or not plan or not closing_on_scroll(frame, *aim[1:], plan):
                return
            if self.clock() + command[2] / 1000 + .15 > self.cover_start + 10:
                return
        elif not plan and recent:
            command = cover_correction(frame, *aim[1:])
        if not command or (elapsed >= 9 and elapsed + command[2] / 1000 > 10):
            return
        self.cover_moves += 1
        self.cover_seen.clear()
        self.cover_pair = None
        self.cover_aim = None
        if plan and (self.cover_moves == 1
                     or self.cover_moves == 3 and boss and clear_scroll_row(frame, *plan[1:])):
            self.cover_aim = (now, *plan[1:])
        if self.cover_moves == 4:
            LOGGER.info('十字奉火已接近同排卷轴，再补一步 %d 毫秒', command[2])
        elif not plan and first:
            LOGGER.info('十字奉火连续确认亮弧和上排卷轴，靠近 %d 毫秒', command[2])
        elif not plan:
            LOGGER.info('十字奉火复核到同排卷轴，向%s横移 %d 毫秒',
                        '右' if command[0] > JOYSTICK[0] else '左', command[2])
        self.move(command)

    def fight(self, frame, tap):
        # 回营前小地图、技能键和方向箭头可能仍在。确认本号已阵亡时，
        # 不发出招和移动指令，也不能把这一帧算作首领房参战。
        if fallen_before_return(frame):
            self.pursuit = Pursuit(confirm_blink=True)
            self.first_health = HealthWatch()
            self.hand_edge = self.front_edge = self.cover_aim = None
            self.last_hand_hits = None
            self.cover_seen.clear()
            self.cover_pair = None
            self.raid.pause(.25)
            return
        now = self.clock()
        if self.stage == 3:
            if frame.find('warning', (460, 140, 972, 241)):
                # 爆发动画会把连续两次截图隔开数秒，尾声的同一条提示不能再停一轮。
                if not self.cover_until or now > self.cover_until + 3:
                    LOGGER.info('十字奉火倒计时，暂停攻击寻找附近卷轴')
                    self.cover_start = now
                    self.cover_moves = 0
                    self.cover_aim = None
                    self.covered = False
                    self.cover_seen.clear()
                    self.cover_pair = None
                # 倒计时之后还有「爆发预备」。持续可见时延后恢复，不能重新计一轮。
                self.cover_until = max(self.cover_start + 16.5, now + 1.8)
                self._seek_cover(frame, now)
                self.raid.pause(.38)
                return
            self.cover_pair = None
            if now < self.cover_until:
                self.raid.pause(.3)
                return
        hand = self.stage == 1 and self.pos in ((0, 1), (2, 1))
        if hand and self.attempt < 2:
            # 先贴上沿。下一帧仍在手房且可战斗时才横向靠近，避免过门后继续推摇杆。
            if self.attempt == 0:
                self.move((328, 550, 1050))
            else:
                self.move((48 if self.pos[0] == 0 else 600, 709, 480))
            self.attempt += 1
            return
        if self.attempt == 0:
            if self.stage == 1:
                self.move((600, 787, 850))
            elif self.stage == 2 and self.pos == (1, 0):
                self.move((600, 744, 1500))
            elif self.stage == 3:
                # 从上方房间返回时出生在右门旁，向右会立刻走回原房。
                self.move((44 if self.previous == (4, 3) else 612, 797, 1270))
            self.attempt += 1
            return
        if hand or (self.stage == 1 and self.pos == (1, 0)):
            command = self.first_move(frame, now)
            if command:
                side = '上' if command[0] == JOYSTICK[0] else '右上' if command[0] > JOYSTICK[0] else '左上'
                LOGGER.info('十尾%s向%s调整站位', '手部' if hand else '正面', side)
                self.move(command)
                return
        if self.stage == 3 and self.pos == (4, 4):
            command = self.pursuit.follow_boss(frame, now, turn=firing_away)
            if command:
                side = '上' if command[0] == JOYSTICK[0] else '左' if command[0] < JOYSTICK[0] else '右'
                LOGGER.info('十尾人柱力向%s追击首领，移动 %d 毫秒', side, command[2])
                self.move(command)
                self.raid.pause(.25)
                return
        self.attack(tap)
        if self.stage == 3 and self.pos == (4, 4):
            self.attacked_boss = True

    def step(self, frame, stage, pos, tap):
        pending, self.pending_hand = self.pending_hand, None
        if (stage == self.stage == 3 and self.pos == (4, 4) and pos != self.pos
                and frame.attack_button and frame.find('warning', (460, 140, 972, 241))):
            # 十字奉火期间小地图可能先跳到相邻房，战斗画面和倒计时还在。
            # 等位置与画面一致再过门，避免打断取盾或重新执行首领房开场。
            self.raid.pause(.38)
            return
        if (stage == self.stage == 1 and self.way == 'fight' and self.pos in ((0, 1), (2, 1))
                and pos == (2 - self.pos[0], 1) and frame.attack_button):
            self.last_hand_hits = None
            # 另一只手的格子偶尔会闪出金框。没经过营地就左右互换时，
            # 先暂停一帧，避免把原地战斗误当成再次进房并重复两步开场走位。
            now = self.clock()
            if not pending or pending[0] != pos or not 0 < now - pending[1] <= 2.8:
                self.pending_hand = pos, now
                self.raid.pause(.35)
                return
        if (stage, pos) != (self.stage, self.pos):
            if stage != self.stage:
                self.raid.progress(stage + 1, '十尾人柱力进入第 %d 阶段', stage)
            self.previous = self.pos if self.stage == stage else None
            self.stage, self.pos = stage, pos
            if stage == 3 and pos == (4, 4):
                self.reached_boss = True
            self.way = None
            self.pursuit = Pursuit(confirm_blink=True)
            self.first_health = HealthWatch()
            self.hand_edge = None
            self.last_hand_hits = None
            self.front_edge = None
            self.adjust_after = 0
            self.cover_until = 0
            self.cover_aim = None
            self.covered = False
            self.cover_seen.clear()
            self.cover_pair = None
            LOGGER.info('十尾人柱力第 %d 阶段，第 %d 行第 %d 列', stage, pos[1] + 1, pos[0] + 1)
            self.raid.pause(.4)
            return
        # 倒地回营时小地图先切换，画面还在观战。把第一步长推留给真正回营后的本号。
        if stage == 3 and pos == (3, 3) and self.previous == (4, 4) and frame.attack_button:
            self.raid.pause(.35)
            return
        way = direction(frame, stage, pos)
        if way != 'fight' or not frame.attack_button:
            self.last_hand_hits = None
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
