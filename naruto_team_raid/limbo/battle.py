"""六人团轮墓边狱。根据当前房间和战斗画面决定一步操作，不在这里发送按键。"""
from ..pursuit import Pursuit
from ..six_player import fallen_before_return
from .navigation import GhostRoom, direction, return_from_camp, return_from_lower_room, travel
from .vision import (
    BOSS_ROOM, CAMP, CELLS, cannot_leave_camp, covered_return_gate, crossing_lower_exit,
    edge_hits, gathered_teammates, madara_marker, player_ring, portal, respawn_feet, watching_offline,
)

WAIT = ('waiting', None)


class MadaraBattle:
    """斑瞬移到屏内另一侧时没有箭头。脚圈持续贴墙才向场中走。"""

    def __init__(self):
        # 斑瞬移时箭头会间歇消失。血条不变且同侧清晰箭头在原处重现才追击。
        self.chase = Pursuit(confirm_dim=True, confirm_blink=True)
        self.edge = None
        self.since = self.last = self.next_move = 0

    def move(self, frame, now, *, avoid_lower_exit=False):
        step = self.chase.follow_boss(frame, now, marker=madara_marker if avoid_lower_exit else None)
        if step or self.chase.side or now < self.next_move:
            self.edge = None
            if step:
                self.next_move = now + 4
                if avoid_lower_exit and step[1] >= 826 and crossing_lower_exit(frame, moving_right=step[0] > 328):
                    # 沿下沿横追容易进入下方房间。保留箭头的左右方向和时长，稍往上走。
                    return step[0], 738, step[2]
            return step
        feet = player_ring(frame)
        if not feet or 115 <= feet[0] <= 1330 or edge_hits(frame, feet):
            self.edge = None
            return None
        side = 'left' if feet[0] < 115 else 'right'
        if self.edge != side or now - self.last > 2.7:
            self.edge, self.since = side, now
        self.last = now
        if now - self.since < 1.9:
            return None
        self.edge = None
        self.next_move = now + 4
        # 被击退到下角时同时往上靠，避免沿场地下沿横着追。
        return (610 if side == 'left' else 46), 738 if feet[1] > 680 else 818, 970


class BattlePlan:
    """每场新建一份。地图变化后先确认下一帧，战斗和传送各自计数。"""

    def __init__(self, member=None):
        self.member = member
        self.phase = self.pos = None
        self.visited = set()
        self.cleared = set()
        self.hold = False
        self.searching_first = True
        self.gathering = None

    def _first_room(self, frame, phase, pos, targets, now):
        """首只轮墓没有图标。相邻房确认两次，隔两步的房间确认三次才跟随队友。"""
        previous, self.gathering = self.gathering, None
        if phase != 2 or not self.searching_first:
            return None
        if targets or self.cleared or (pos in CELLS and frame.attack_button):
            self.searching_first = False
            return None
        if pos not in CELLS:
            return None
        x, y = pos
        rooms = [(cell, abs(cell[0] - x) + abs(cell[1] - y)) for cell in CELLS
                 if cell != pos and cell not in self.visited and gathered_teammates(frame, cell)]
        if len(rooms) != 1 or rooms[0][1] > 2:
            return None
        room, distance = rooms[0]
        same = previous and previous[:2] == (pos, room) and 0 < now - previous[2] <= 6
        count = previous[3] + 1 if same else 1
        self.gathering = pos, room, now, count
        if count > distance:
            return room

    def _enter(self, phase, pos, now):
        if self.phase != phase:
            self.visited.clear()
        self.phase, self.pos = phase, pos
        self.visited.add(pos)
        self.arrived = now
        self.way = None
        self.attempt = 0
        self.zetsu_gone = None
        self.ghost = GhostRoom()
        self.boss = MadaraBattle()

    def _finished(self, frame, targets, now):
        if self.phase == 2:
            if self.pos in self.cleared:
                return True
            if frame.attack_button and self.ghost.finished(frame, self.pos, targets, now):
                self.cleared.add(self.pos)
                return True
        elif self.phase == 3 and self.pos not in (CAMP, BOSS_ROOM) and frame.attack_button:
            if self.pos in targets:
                self.zetsu_gone = None
            elif self.zetsu_gone is None:
                self.zetsu_gone = now
            else:
                return now - self.zetsu_gone > 5
        return False

    def _fight(self, frame, now):
        move = None
        if self.phase == 1 or (self.phase == 3 and self.pos == BOSS_ROOM):
            move = self.boss.move(frame, now, avoid_lower_exit=self.phase == 1 and self.pos == (0, 0))
        elif self.way != 'fight':
            feet = player_ring(frame)
            if feet and (feet[0] < 392 or feet[0] > 997):
                move = (629 if feet[0] < 392 else 26), 833, 893
        elif self.phase == 2 and self.pos in CELLS:
            move = self.ghost.recenter(frame, now)
        self.way = 'fight'
        return ('adjust', move) if move else ('fight', None)

    def _return(self, frame, elapsed):
        if (self.pos != (0, 1) or elapsed < 1.38
                or not frame.has('guide', .69) or not frame.has('members', .68)):
            return WAIT
        named = respawn_feet(frame, self.member)
        feet = named or frame.feet or player_ring(frame)
        score, x, y = portal(frame, 'up')
        arrow = x if score > .75 and 450 < y < 544 else covered_return_gate(frame, named)
        step = return_from_lower_room(1, self.pos, feet, arrow)
        return ('return', step) if step else WAIT

    def step(self, frame, phase, pos, targets, now):
        first_room = self._first_room(frame, phase, pos, targets, now)
        if self.phase == 2 and (phase != 2 or pos is None or not frame.attack_button):
            self.ghost.reset_recovery()
        if phase not in (1, 2, 3) or pos is None or (self.phase and phase < self.phase):
            return WAIT
        if frame.defeated():
            if phase == 2:
                self.cleared.add(pos)
            return 'downed', None
        if (phase, pos) != (self.phase, self.pos):
            self._enter(phase, pos, now)
            return WAIT
        if phase == 3 and pos == CAMP:
            self.hold = self.hold or (not frame.attack_button and cannot_leave_camp(frame))
            if self.hold:
                return 'camp', None
        elif (phase, pos) in ((1, (0, 0)), (3, BOSS_ROOM)):
            self.hold = False
            if frame.attack_button and (fallen_before_return(frame, faint_slot=phase == 1)
                                        or phase == 3 and watching_offline(frame)):
                # 只暂停当前帧，队友视角的箭头和角落位置不能带到复活后。
                self.boss = MadaraBattle()
                return WAIT
        clear = self._finished(frame, targets, now)
        if frame.attack_button and not clear:
            return self._fight(frame, now)
        elapsed = now - self.arrived
        if phase == 1:
            return self._return(frame, elapsed)
        if clear or (phase, pos) in ((2, (0, 1)), (3, CAMP)):
            if elapsed < 2:
                return WAIT
        elif elapsed < 1.22 or not (frame.has('guide', .65) or frame.has('members', .65)):
            return WAIT
        way = direction(phase, pos, [first_room] if first_room else targets, visited=self.visited, cleared=self.cleared,
                        head_to_boss=phase == 3)
        if not way:
            return WAIT
        if self.way != way:
            self.way, self.attempt = way, 0
        if phase == 3 and pos == CAMP:
            step = return_from_camp(frame, self.member, attempt=self.attempt)
            if step:
                self.attempt += 1
                return 'return', step
        step = travel(frame, way, self.attempt, spawn=(phase, pos) == (2, (0, 1)),
                      camp=(phase, pos) == (3, CAMP))
        self.attempt += 1
        return way, step
