"""轮墓边狱的选关和实战操作。"""
from naruto_daily.common.execution import check_execution
from ..raid import TeamRaid
from ..six_player import SixPlayerBattle
from .battle import BattlePlan
from .vision import CAMP, LimboFrame, targets


class LimboBattle(SixPlayerBattle):
    def __init__(self, raid):
        super().__init__(raid)
        self.plan = BattlePlan(raid.member)

    def actionable(self, frame, stage, pos):
        # 二阶段出生点只有摇杆和小地图，三阶段营地也可能不显示攻略按钮。
        return (stage, pos) in ((2, (0, 1)), (3, CAMP)) or super().actionable(frame, stage, pos)

    def waiting_for_room(self, frame):
        # 二阶段还有轮墓未被击败时，过门可能只显示「等待进入下个房间」。
        return self.stage == 2 and frame.has('limbo_room_wait', .90)

    def step(self, frame, stage, pos, tap):
        if stage != self.stage:
            self.raid.progress(stage + 1, '轮墓边狱进入第 %d 阶段', stage)
            self.stage = stage
        way, move = self.plan.step(frame, stage, pos, targets(frame, stage), self.clock())
        if move:
            check_execution()
            if len(move) == 2:
                self.client.tap(*move)
                self.raid.pause(.48)
            else:
                self.client.swipe(328, 826, *move)
                self.raid.pause(1.55 if move[2] > 900 else .94)
        elif way == 'fight' and frame.attack_button and not frame.has('guide', .64) and not frame.has('members', .69):
            self.attack(tap)
        else:
            self.raid.pause(1.1 if way == 'camp' else .46)


class LimboRaid(TeamRaid):
    level = 160
    name = '轮墓边狱'
    selection_point = (179, 572)
    frame_type = LimboFrame
    battle_type = LimboBattle
