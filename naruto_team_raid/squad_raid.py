"""十二人团的修罗正式挑战与内部无奖励测试。"""
import logging

from naruto_daily.common.execution import check_execution
from naruto_daily.common.visual import VisualError
from .captain import SquadCaptain
from .combat import Combat, SKILLS
from .gameplay import map_phase, phase_finished
from .member import player_defeated
from .raid import TeamRaid
from .squad import waiting_for_result
from .squad_battle import SquadBattle
from .tailed_beasts.battle import boss_notice, can_revive, final_stage, revive_window, second_stage
from .vision import live_frames

LOGGER = logging.getLogger('naruto_daily')
REVIVE = ('使用一次小队复活', (926, 628))


class SquadFight(Combat):
    """每轮匹配新建一份。小战结束回到地图，队伍权限可以改变。"""

    def __init__(self, raid):
        super().__init__(raid)
        self.level = raid.level
        self.captain = SquadCaptain(self.level, raid.seat, is_captain=raid.squad_leader)
        self.revived = False
        self.phase = None
        self.waiting_for_captain = None
        self.zero_at_stop = False
        self._reset_battle()

    def _reset_battle(self, *, settling=False):
        if self.zero_at_stop:
            LOGGER.warning('%s·%s，小战结束，停手时本号伤害为 0.00%%', self.raid.name, self.battle.target)
        self.zero_at_stop = False
        self.settling = settling
        self.battle = None
        self.dead = self.reported_damage = False

    def _set_phase(self, phase):
        if not phase or phase == self.phase or phase + 1 >= self.raid.final_step:
            return
        if self.level == 140 and self.phase:
            # 队长可直接开下一阶段的小战。过场残留的旧地图不能让进度回退。
            if phase < self.phase:
                return
            if self.dead or (self.battle and self.battle.strategy is not None):
                self._reset_battle()
        self.phase = phase
        self.raid.progress(phase + 1, '%s进入第 %d 阶段', self.raid.name, phase)

    def map_step(self, frame):
        # 别队先击退目标时，小战可能直接回图，没有本队结算页。
        if self.battle and not self.reported_damage and not self.zero_at_stop and self.zero_since is not None:
            LOGGER.info('%s·%s返回地图，最后一次读到本号伤害为 0.00%%，未确认结算',
                        self.raid.name, self.battle.target)
        self._reset_battle()
        self._set_phase(map_phase(frame))
        flag, squad = self.raid.member.map_role(frame)
        action = self.captain.step(frame, self.clock(), flag, squad)
        if not action:
            if (flag is False and squad and squad == self.captain.squad
                    and self.waiting_for_captain != (self.phase, squad)):
                self.waiting_for_captain = self.phase, squad
                LOGGER.info('%s第 %d 队，本号是队员，等待小队长选关', self.raid.name, squad)
            self.raid.pause(.83)
            return
        label, command = action
        if self.captain.is_captain:
            self.waiting_for_captain = None
            LOGGER.info('第 %d 队小队长选择%s', self.captain.squad, label)
        else:
            LOGGER.info('%s本号名牌持续被遮挡，%s', self.raid.name, label)
        if len(command) == 2:
            self.raid.tap(*command, delay=1.6)
        else:
            check_execution()
            self.client.swipe(328, 826, *command)
            self.raid.pause(.55)

    def command(self, frame, now):
        # 过场特写能超过五秒，不按间隔重置开场动作。
        self.zero_at_stop = False
        if self.battle is None:
            self.waiting_for_captain = None
            self.battle = SquadBattle(self.level, phase=self.phase)
            self.started = now
            self.zero_since = None
            self.reported_zero = False
        damage = self.raid.member.damage_bar(frame)
        if damage is not None:
            # 包括明确的零伤害。读到本号行才证明这张主页昵称可用于本次任务的重试。
            self.raid.confirmed_member = self.raid.member
        move = self.battle.step(frame, now - self.started, damage)
        # 只在能认出本号所在行时记录。看不清伤害条不能当成零伤害。
        if not self.reported_damage:
            if damage is None:
                self.zero_since = None
            elif damage[1] > 0:
                LOGGER.info('%s·%s，本号伤害条已出现，距本场开始 %.1f 秒',
                            self.raid.name, self.battle.target, now - self.started)
                self.reported_damage = True
            elif self.zero_since is None:
                self.zero_since = now
            elif not self.reported_zero and now - self.zero_since >= 8:
                LOGGER.info('%s·%s，本号伤害连续 8 秒为零', self.raid.name, self.battle.target)
                self.reported_zero = True
        return move

    def _check_final_damage(self, frame):
        # 最后一击可能和胜利提示同时出现。只核对当前画面，不出招，也不推算首次命中时间。
        if self.battle is None or self.reported_damage:
            return
        damage = self.raid.member.damage_bar(frame)
        if damage and damage[1] > 0:
            self.zero_at_stop = False
            self.reported_damage = True
            LOGGER.info('%s·%s，停手后确认本号伤害条已出现', self.raid.name, self.battle.target)
        elif damage and (frame.defeated() or waiting_for_result(frame)
                         or not frame.attack_button and frame.has('squad_clock', .47)):
            # 只在下一次切图或结算时报告。迟到的最后一击、复活或恢复战斗都能撤销这次判断。
            self.zero_at_stop = True

    def fight(self, frame, tap):
        # 没看到选关地图时，用尾兽战场的任务栏纠正进度，阵亡提示也应属于当前阶段。
        phase = self.phase or 1
        if self.level == 140 and phase < 3:
            if second_stage(frame):
                phase = 2
            elif final_stage(frame):
                phase = 3
        self._set_phase(phase)
        self.captain.battle()
        # 左上角是自己。底部红叉也会在击败敌人时出现，不能据此锁死下一轮。
        if not self.dead and player_defeated(frame):
            self.dead = True
            LOGGER.info('%s第 %d 阶段，本号已阵亡，停止出招，等待复活或小战结算', self.raid.name, self.phase)
        if self.dead or frame.defeated():
            self._check_final_damage(frame)
            self.raid.pause(.84)
            return
        now = self.clock()
        move = self.command(frame, now)
        if move == 'wait':
            self.raid.pause(.27)
        elif move:
            check_execution()
            self.client.swipe(328, 826, *move)
            if self.battle.target in ('白绝', '人柱力') and not self.reported_damage:
                LOGGER.info('%s·%s，开场 %.1f 秒走位，摇杆终点 (%d, %d)，持续 %d 毫秒',
                            self.raid.name, self.battle.target, now - self.started, *move)
            elif self.battle.damage_watch.active:
                LOGGER.info('%s·%s，本号伤害占比估计 %.1f%%，%s，摇杆终点 (%d, %d)，持续 %d 毫秒',
                            self.raid.name, self.battle.target, self.battle.damage_watch.share * 100,
                            self.battle.mechanic_move or '复查后走位', *move)
            self.raid.pause(.22)
        else:
            self.attack(tap)

    def prompt(self, frame):
        if frame.page not in (None, 'notice') or frame.stage:
            return None
        # 普通的单按钮弹窗不能点。只有对应的正文和按钮一起出现才允许继续。
        if phase_finished(frame):
            return '确认本阶段完成', (720, 510)
        if self.level == 140 and boss_notice(frame):
            return '确认白面具提示', (716, 509)
        if frame.page == 'notice':
            return None
        if frame.guide_open:
            return '关闭关卡攻略', (751, 40)
        if self.level == 140 and not self.revived and can_revive(frame):
            return REVIVE
        if (self.level == 130 and frame.has('cancel') and frame.has('war_seal', .88)
                and frame.has('war_proceed', .85)):
            return '继续挑战金银角', (582, 509)

    def run(self):
        last_seen = self.clock()
        with live_frames(self.raid) as read, self.client.battle_taps(SKILLS) as tap:
            while self.observing_battle(last_seen, 126):
                frame = self.raid.dismiss_collection(read(), wait_for_result=True)
                if self.wait_for_network(frame):
                    continue
                if frame.victory:
                    self._reset_battle()
                    return frame
                # 离队通知下仍能看到战斗按钮，先停手复核。转场时以新出现的通关页为准。
                if frame.timeout_confirm or frame.page == 'expired_room':
                    self.raid.pause(.55)
                    fresh = self.raid.frame()
                    if self.wait_for_network(fresh):
                        continue
                    if fresh.victory or (frame.timeout_confirm and fresh.timeout_confirm) or (
                            frame.page == fresh.page == 'expired_room'):
                        return fresh
                    continue
                if frame.page == 'update_required':
                    raise VisualError('游戏要求重启更新，暂停团本')
                if frame.page == 'disband':
                    raise VisualError('检测到解散团队确认框，停止点击')
                if self.settling:
                    # 胜利字样淡出时，上一战的技能键和伤害条会短暂亮回来。
                    # 过场未出现就先等一帧，避免把它算成新战斗并继续出招。
                    if frame.stage == 'battle':
                        self.settling = False
                        self.raid.pause(.65)
                        continue
                    if not frame.has('squad_pause', .45):
                        self.settling = False
                if frame.stage and frame.page != 'notice':
                    last_seen = self.clock()
                    self.network_notice = None
                    self.raid.fought = True
                    if frame.stage == 'map':
                        self.map_step(frame)
                    else:
                        self.fight(frame, tap)
                    continue
                # 加载后被移出也可能直接回列表。过场短暂露出大厅时，保留随后出现的通关页。
                if frame.page in (*self.raid.entry, 'teams', 'missions', 'member', 'host'):
                    self.raid.pause(3.1)
                    fresh = self.raid.frame()
                    if self.wait_for_network(fresh):
                        continue
                    if fresh.victory or (fresh.page == frame.page and not fresh.stage):
                        return fresh
                    continue
                if not frame.page and frame.has('skip', .91) and not frame.has('confirm') and not frame.has('cancel'):
                    self.raid.tap(1285, 68, delay=.93)
                    continue
                prompt = self.prompt(frame)
                if prompt:
                    self.raid.pause(.45)
                    fresh = self.raid.frame()
                    if self.wait_for_network(fresh):
                        continue
                    if fresh.victory:
                        return fresh
                    if self.prompt(fresh) == prompt:
                        label, point = prompt
                        LOGGER.info(label)
                        self.raid.tap(*point, delay=1.4)
                        if prompt == REVIVE:
                            # 复活后重置走位。伤害条仍是本场累计值，不能再报一次首次命中。
                            self.dead, self.revived = False, True
                            self.zero_at_stop = False
                            self.battle = None
                    continue
                if frame.page == 'notice':
                    self.raid.pause(.5)
                    continue
                if self.level == 140 and not frame.page and revive_window(frame):
                    # 已用过复活或余量看不清时只等本场结束。队友仍在打，可能超过 126 秒。
                    last_seen = self.clock()
                    if not self.dead:
                        LOGGER.info('本号已阵亡，保留小队复活次数，等待小战结算')
                        self.dead = True
                    self.raid.pause(.84)
                    continue
                if not frame.page:
                    self._check_final_damage(frame)
                position = self.raid.member.loading_position(frame)
                self.captain.transition(position)
                # 队长立即选下一战时，地图和席位可能都来不及出现。
                if position:
                    self._reset_battle()
                elif not frame.page and waiting_for_result(frame):
                    self._reset_battle(settling=True)
                self.raid.pause(.71)
        self.check_network_timeout()
        raise VisualError(f'{self.raid.name}长时间未确认小战、地图或结算')


class SquadRaid(TeamRaid):
    battle_type = SquadFight
    allow_formal = False

    def __init__(self, client, clock, sleep, *, difficulty):
        super().__init__(client, clock, sleep)
        if difficulty not in ('普通', '修罗'):
            raise ValueError('十二人团难度仅支持普通或修罗')
        self.difficulty = difficulty
        self.confirmed_member = None

    def _home_profile(self, frame):
        # 资料栏滑入途中也可能截到一行看似完整的昵称，错几像素就会丢掉整场伤害和队号。
        end = self.clock() + 8
        previous = None
        while True:
            current = self.home_member(frame)
            if current is not None:
                if self.confirmed_member is not None:
                    if self.confirmed_member.matches_profile(current):
                        return frame, self.confirmed_member
                elif previous is not None and previous.matches_profile(current):
                    return frame, current
            if self.clock() >= end:
                raise VisualError('未从主页确认本号昵称，停止组队')
            previous = current
            self.pause(.45)
            frame = self.wait('home', timeout=3)

    def select(self, frame):
        # 从选关页接手新任务时，还没有用来定位本号的昵称。
        if (self.member is None and frame.page in ('menu', self.frame_type.selected_page)
                and (self._checking_entry or not frame.challenge_active)):
            self.return_home(frame)
            frame = self.wait('home')
        return super().select(frame)

    def can_reopen(self, frame):
        return (frame.page == self.frame_type.selected_page and frame.difficulty == '修罗'
                and frame.active_difficulty == '修罗')

    def _check_mode(self, practice):
        if not practice and (not self.allow_formal or self.difficulty != '修罗'):
            raise VisualError('该入口仅支持无奖励练习，不能开启正式挑战')

    def enter(self, frame, practice, *, retry=False):
        self._check_mode(practice)
        if frame.page != self.frame_type.selected_page:
            raise VisualError(f'未确认选中{self.name}，停止操作')
        if practice and frame.challenge_active:
            raise VisualError('未确认可供无奖励练习的副本，停止操作')
        active = frame.active_difficulty
        if active and active != self.difficulty:
            raise VisualError(f'{self.name}已有其他难度或难度不明的挑战，未放弃原挑战')
        if self.member is None:
            raise VisualError('未从主页确认本号昵称，停止组队')
        if frame.difficulty and frame.difficulty != self.difficulty:
            self.tap(1011 if self.difficulty == '普通' else 1206, frame.mode_y, delay=1)
            frame = self.wait(self.frame_type.selected_page)
        if frame.difficulty != self.difficulty or frame.active_difficulty != active:
            raise VisualError('未确认难度或挑战状态已变化，停止操作')
        return super().enter(frame, practice, retry=retry)

    def run(self, seconds, *, practice=True, max_retries=None):
        self._check_mode(practice)
        try:
            return super().run(seconds, practice=practice)
        finally:
            # 只在这一轮自动重试之间保留昵称，不带到下次任务。
            self.member = self.confirmed_member = None
