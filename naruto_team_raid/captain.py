"""十二人团在选关地图上的权限和节奏。每个新房间重新确认队号、位置和阶段。"""
from .gameplay import map_phase
from .pain.navigation import select as select_pain
from .shinobi_war.battle import brothers
from .shinobi_war.navigation import BEAST_CENTER, can_select_beast, challenge_delay, select as select_war
from .squad import on_team_map
from .tailed_beasts.navigation import select as select_beasts


def _avoid_menu(action):
    label, point = action
    if len(point) == 2:
        x, y = point
        if x > 1256 and y > 286:
            return '避开右侧菜单', (594, 826, 766)
        if x < 132 and y > 274:
            return '避开左侧菜单', (68, 826, 684)
    return label, point


class SquadCaptain:
    def __init__(self, level, seat, *, is_captain=False):
        self.level = level
        self.squad, self.position = seat or (None, None)
        self.is_captain = self.squad in (1, 2, 3, 4) and is_captain
        self.phase = None
        self.attempt = 0
        self.support = 0
        self.last_target = None
        self.last_map = None
        self.last_tap = None
        self.parts_locked = False
        self.next_move = 0
        self.stable = self.flags = 0
        self.loading = None
        self.pending_squad = None
        self.pending_at = 0
        self.hidden_name = None
        self.stepped_aside = set()
        self.beast_shifted = False

    def _assign(self, status):
        if status != self.is_captain:
            self.is_captain = status
            if not status:
                self.beast_shifted = False
            self.attempt = self.stable = self.flags = 0
            self.last_target = None
            self.next_move = 0

    def transition(self, position=None):
        """加载页连续两次确认换位后，等地图上的红旗重新确认队长。"""
        self.flags = self.stable = 0
        self.pending_squad = self.hidden_name = None
        if position in (1, 2, 3) and position == self.loading and position != self.position:
            self.position = position
            self._assign(False)
        self.loading = position

    def battle(self):
        """只有真的进了小战，才计入一次阿斯玛支援。连续战斗画面不重复计数。"""
        if self.level == 130 and self.phase == 3:
            if self.last_target == '阿斯玛':
                self.support += 1
            elif self.last_target in ('金角', '银角'):
                self.support = 0
        if (self.level, self.phase) in ((110, 2), (130, 4)):
            self.attempt = 0
        self.last_target = self.last_map = None
        self.next_move = 0
        self.beast_shifted = False
        self.transition()

    def _choose(self, frame):
        if self.level == 110:
            return select_pain(frame, self.squad, self.attempt, previous=self.last_target)
        if self.level == 130:
            # 仅在为看清队号右移过、连续两次点中央未进战，且仍能看清红旗时回移。
            recenter = self.beast_shifted and self.attempt >= 2 and self.flags >= 2
            return select_war(frame, self.squad, self.attempt, support=self.support,
                              stable_frames=self.stable, recenter=recenter)
        if self.level == 140:
            return select_beasts(frame, self.squad, self.attempt, locked=self.parts_locked)

    def _step_aside(self, frame, now):
        # 战后回图、换队时多人可能叠在同一点。挪开只为复核，不推断权限。
        phase = map_phase(frame)
        if self.level == 130:
            recognized = (phase == 2 and frame.has('war_swords', .68)
                          or phase == 3 and brothers(frame) is not None
                          or phase == 4 and can_select_beast(frame))
        else:
            recognized = phase in (2, 3) or phase == 1 and frame.has('beast_hosts_header', .71)
        if phase in self.stepped_aside or not recognized:
            self.hidden_name = None
            return
        if not self.hidden_name or self.hidden_name[0] != phase or now - self.hidden_name[2] > 3:
            self.hidden_name = phase, now, now
            return
        _, start, _ = self.hidden_name
        self.hidden_name = phase, start, now
        if now - start >= (15 if phase == 1 else 8):
            self.stepped_aside.add(phase)
            if self.level == 130 and phase == 4:
                # 右上移可能让名牌进入左上队伍栏。向右下挪开，同时保留复核入口的机会。
                self.beast_shifted = True
                return '移出人群复核队号', (575, 946, 820)
            return '移出人群复核队号', (600, 794, 740)

    def step(self, frame, now, flag, squad=None):
        """只按本号的红旗选关。换队先停手，等地图连续两次显示相同的新队号。"""
        self.loading = None
        if frame.has('squad_not_captain', .83) or frame.has('squad_wait_captain', .83):
            self._assign(False)
            self.transition()
            return None
        if frame.page or not on_team_map(frame):
            self.transition()
            return None
        if self.level in (130, 140) and not self.is_captain and flag is None and squad is None:
            action = self._step_aside(frame, now)
            if action:
                return action
        else:
            self.hidden_name = None
        if squad in (1, 2, 3, 4) and squad != self.squad:
            self._assign(False)
            if squad != self.pending_squad or now - self.pending_at > 3:
                self.pending_squad = squad
                self.pending_at = now
                self.flags = int(flag is True)
                return None
            self.squad = squad
            self.attempt = self.support = self.stable = self.next_move = 0
            self.last_target = self.last_map = None
        elif self.pending_squad is not None:
            self.flags = 0
        self.pending_squad = None
        if self.squad not in (1, 2, 3, 4):
            return None
        self.flags = self.flags + 1 if flag else 0
        if flag is False:
            self._assign(False)
        elif self.flags >= 2:
            self._assign(True)
        if not self.is_captain:
            return None

        phase = map_phase(frame)
        if phase != self.phase:
            self.phase = phase
            self.stable = self.attempt = self.support = self.next_move = 0
            self.last_target = None
        if self.last_map is None or now - self.last_map > 6:
            self.stable = self.next_move = 0
            if self.level == 110 and phase == 1:
                self.last_target = None
        if not self.stable:
            self.parts_locked = False
        self.stable += 1
        self.last_map = now
        if (self.level == 140 and phase == 3 and self.last_target and self.last_target.startswith('魔像')
                and now < self.next_move and frame.has('beast_parts_locked', .85)):
            # 锁定提示会在冷却结束前消失，只影响紧接着的一次选关。
            self.parts_locked = True
        if (self.level == 130 and self.phase == 3 and self.last_target
                and self.last_tap is not None and now < self.next_move):
            delay = challenge_delay(frame)
            if delay:
                # 提示只短暂出现。以实际点击为起点，同一条提示不会累计等待。
                self.next_move = max(self.next_move, self.last_tap + delay + .5)
                self.last_target = None
        if self.stable < 2 or now < self.next_move:
            return None
        action = self._choose(frame)
        self.parts_locked = False
        if action:
            name, point = _avoid_menu(action)
            if self.beast_shifted and point != BEAST_CENTER:
                self.beast_shifted = False
            self.attempt += 1
            self.last_target = name if len(point) == 2 else None
            self.last_tap = now if self.last_target else None
            self.next_move = now + (5.7 if len(point) == 2 else 3.8)
            return name, point
