"""十二人团在选关地图上的权限和节奏。每个新房间重新确认队号、位置和阶段。"""
from .gameplay import map_phase
from .pain.navigation import select as select_pain
from .shinobi_war.navigation import select as select_war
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
    def __init__(self, level, seat):
        self.level = level
        self.squad, position = seat or (None, None)
        self.is_captain = self.squad in (1, 2, 3, 4) and position == 1
        self.phase = None
        self.attempt = 0
        self.support = 0
        self.last_target = None
        self.last_map = None
        self.next_move = 0
        self.stable = self.flags = 0
        self.loading = None

    def _assign(self, status):
        if status != self.is_captain:
            self.is_captain = status
            self.attempt = self.stable = self.flags = 0
            self.last_target = None
            self.next_move = 0

    def transition(self, position=None):
        """加载页可能显示新的队内位置。两帧一致才更新权限，不能据此猜测小队编号。"""
        self.flags = self.stable = 0
        if self.squad in (1, 2, 3, 4) and position in (1, 2, 3) and position == self.loading:
            self._assign(position == 1)
        self.loading = position

    def battle(self):
        """只有真的进了小战，才计入一次阿斯玛支援。连续战斗画面不重复计数。"""
        if self.level == 130 and self.phase == 3:
            if self.last_target == '阿斯玛':
                self.support += 1
            elif self.last_target in ('金角', '银角'):
                self.support = 0
        if self.level == 110 and self.phase == 2:
            self.attempt = 0
        self.last_target = self.last_map = None
        self.next_move = 0
        self.transition()

    def _choose(self, frame):
        if self.level == 110:
            return select_pain(frame, self.squad, self.attempt)
        if self.level == 130:
            return select_war(frame, self.squad, self.attempt, support=self.support, stable_frames=self.stable)
        if self.level == 140:
            return select_beasts(frame, self.squad, self.attempt)

    def step(self, frame, now, flag):
        """flag 是本号昵称左侧的红旗。看不清时为 None，明确无旗时立即停止选关。"""
        self.loading = None
        if frame.has('squad_not_captain', .83) or frame.has('squad_wait_captain', .83):
            self._assign(False)
            self.flags = self.stable = 0
            return None
        if self.squad not in (1, 2, 3, 4) or frame.page or not on_team_map(frame):
            self.transition()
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
        self.stable += 1
        self.last_map = now
        if self.stable < 2 or now < self.next_move:
            return None
        action = self._choose(frame)
        if action:
            name, point = _avoid_menu(action)
            self.attempt += 1
            self.last_target = name if len(point) == 2 else None
            self.next_move = now + (5.7 if len(point) == 2 else 3.8)
            return name, point
