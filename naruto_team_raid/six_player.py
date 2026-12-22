"""六人团本共用的技能通道和战斗结束判断。"""
from naruto_daily.common.execution import check_execution
from naruto_daily.common.visual import VisualError
from .vision import live_frames

SKILLS = ((1500, 960), (1535, 750), (1725, 650), (1715, 885))


class SixPlayerBattle:
    def __init__(self, raid):
        self.raid = raid
        self.client = raid.client
        self.clock = raid.clock
        self.stage = None

    def actionable(self, frame, stage, pos):
        return frame.attack_button or frame.has('guide', .63) or frame.has('members', .70)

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

    def run(self):
        last_seen = self.clock()
        last_exit = None
        with live_frames(self.raid) as frame, self.client.battle_taps(SKILLS) as tap:
            while self.clock() - last_seen < 90:
                f = frame()
                if f.victory:
                    self.raid.progress(5, f'已确认通关{self.raid.name}')
                    return f
                stage = f.stage
                # 失败结算可能盖在战斗界面上。也有直接回到大厅的情况，连续两帧核实。
                exit_page = None
                if f.failure:
                    exit_page = 'failure'
                elif not stage and self.clock() - last_seen >= 2:
                    if f.page in (*self.raid.entry, 'teams', 'missions'):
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
                    if f.has('skip', .89) and not f.has('confirm') and not f.has('cancel'):
                        self.raid.tap(1285, 68)
                    else:
                        self.raid.pause(.35)
                    continue
                pos = f.tile(stage)
                if pos is None or not self.actionable(f, stage, pos):
                    self.raid.pause(.3)
                    continue
                last_seen = self.clock()
                self.step(f, stage, pos, tap)
        raise VisualError(f'{self.raid.name}长时间没有可操作的战斗画面，未确认通关')
