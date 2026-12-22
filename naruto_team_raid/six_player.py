"""六人团本共用的战斗结束判断，具体移动和出招由各关卡决定。"""
from naruto_daily.common.visual import VisualError
from .combat import Combat, SKILLS
from .vision import live_frames


class SixPlayerBattle(Combat):
    stage = None

    def actionable(self, frame, stage, pos):
        return frame.attack_button or frame.has('guide', .63) or frame.has('members', .70)

    def run(self):
        last_seen = self.clock()
        last_exit = None
        with live_frames(self.raid) as frame, self.client.battle_taps(SKILLS) as tap:
            while self.clock() - last_seen < 90:
                f = frame()
                if f.victory:
                    self.raid.progress(5, f'已确认通关{self.raid.name}')
                    return f
                if f.page == 'update_required':
                    raise VisualError('游戏要求重启更新，暂停团本')
                if f.page == 'disband':
                    raise VisualError('检测到解散团队确认框，停止点击')
                stage = f.stage
                # 失败结算可能盖在战斗界面上。也有直接回到大厅的情况，连续两帧核实。
                exit_page = None
                if f.failure:
                    exit_page = 'failure'
                elif f.page == 'expired_room':
                    exit_page = f.page
                elif f.page == 'notice':
                    last_exit = None
                    self.raid.pause(.5)
                    continue
                elif not stage and self.clock() - last_seen >= 2:
                    # 匹配过场后也可能在第一帧战斗之前被移出。
                    if f.page in (*self.raid.entry, 'teams', 'missions', 'host', 'member'):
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
