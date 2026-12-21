"""十尾人柱力入口、组队和结算。只在本次进入时允许确认一次挑战。"""
import logging

from naruto_daily.common.execution import check_execution, execution_sleep, stage_timeout
from naruto_daily.common.visual import VisualError
from .vision import Frame

LOGGER = logging.getLogger('naruto_daily')
ENTRY = ('home', 'hall', 'menu', 'ten')
# 各次重试共用一个截止时间，预留匹配以外的实战和结算时间。
MIN_BATTLE_SECONDS = 18 * 60


class Raid:
    def __init__(self, client, clock, sleep):
        self.client = client
        self.clock = clock
        self.sleep = sleep

    @staticmethod
    def progress(step, message, *args):
        """沿用扫码任务的进度字段。0 为进入，1 为组队，2 至 4 为战斗，5 为结算。"""
        LOGGER.info(message, *args, extra={'action_index': step, 'action_total': 5})

    def pause(self, seconds):
        execution_sleep(seconds, self.sleep)

    def frame(self):
        check_execution()
        return Frame.capture(self.client)

    def tap(self, x, y, delay=.75):
        check_execution()
        self.client.tap(round(x * 4 / 3), round(y * 4 / 3))
        self.pause(delay)

    def wait(self, *pages, timeout=16):
        end = self.clock() + timeout
        while self.clock() < end:
            frame = self.frame()
            if frame.page in pages:
                return frame
            self.pause(.4)
        raise VisualError(f'十尾人柱力未识别到预期界面 {pages}，停止点击')

    def select(self, frame):
        if frame.page == 'home':
            if not frame.ninja:
                self.client.swipe(1450, 695, 470, 695, 550)
                self.pause(1)
                frame = self.wait('home')
            if not frame.ninja:
                raise VisualError('主界面未找到忍者挑战')
            self.tap(*frame.ninja, delay=1.6)
            frame = self.wait('hall')
        if frame.page == 'hall':
            if not frame.hall:
                # 解散后有时出生在大厅左侧，只有秘境的牌子。向右走后重新定位团本。
                self.client.swipe(328, 826, 617, 828, 1150)
                self.pause(1.2)
                frame = self.wait('hall')
                if not frame.hall:
                    raise VisualError('忍者挑战大厅未找到团队副本入口')
            self.tap(*frame.hall)
            frame = self.wait('menu', 'ten')
        if frame.page == 'menu':
            self.tap(185, 478)
            frame = self.wait('ten')
        return frame

    def return_home(self, frame):
        # 重建队伍前回到已知入口，避免沿用上次房间里的状态。
        for _ in range(5):
            if frame.page == 'home':
                return
            if frame.page == 'covered_home':
                LOGGER.info('十尾人柱力已返回主页，有遮挡，保留弹窗')
                return
            if frame.page in ('ten', 'menu', 'teams'):
                self.tap(125, 766, delay=1.2)
            elif frame.page == 'hall':
                self.tap(1393, 38, delay=1.5)
            elif frame.page == 'completed':
                self.tap(1150, 620, delay=1.2)
            else:
                break
            frame = self.wait(*ENTRY, 'teams', 'covered_home')
        raise VisualError('十尾人柱力结束后未能确认返回主界面')

    def enter(self, frame, practice, *, retry=False):
        """仅首次正式挑战可扣券。练习每次都要确认无奖励，正式重试只能续打。"""
        active = frame.has('active')
        ticket = frame.has('tickets') and (frame.has('one', .90) or frame.has('two', .90))
        if retry and not practice and not active:
            self.return_home(frame)
            raise VisualError('未确认十尾人柱力仍在挑战中，停止重试，避免再次消耗挑战券')
        if not practice and not active and not ticket:
            self.progress(0, '十尾人柱力未确认有剩余挑战券，跳过')
            self.return_home(frame)
            return None
        self.tap(1270, 675)
        next_frame = self.wait('cost', 'free', 'missions', 'teams')
        if next_frame.page in ('cost', 'free'):
            paid = next_frame.page == 'cost'
            if (paid and (practice or retry or active or not ticket)) or (not paid and not practice):
                self.progress(0, '十尾人柱力%s，取消并返回', '不允许本次扣券' if paid else '今日已无奖励')
                self.tap(850, 510)
                self.return_home(self.wait('ten', 'menu'))
                return None
            self.progress(0, '十尾人柱力%s', '确认消耗一张挑战券' if paid else '确认无奖励练习')
            self.tap(585, 510, delay=1.2)
            return self.wait('missions', 'teams')
        if practice or not active:
            # 未见确认框，不能把别的房间列表当作本次已确认的挑战。
            if next_frame.page == 'missions':
                next_frame = self.dismiss_missions()
            self.return_home(next_frame)
            return None
        self.progress(0, '十尾人柱力继续已开启的挑战')
        return next_frame

    def dismiss_missions(self):
        # 点面板外的空白处，避开右上角「放弃」。
        self.tap(1135, 435)
        return self.wait('teams', *ENTRY)

    def collect(self, frame):
        if frame.page in ENTRY:
            frame = self.select(frame)
            if not frame.has('active'):
                raise VisualError('已通关，但未确认正在挑战的任务，不再点击挑战')
            self.tap(1270, 675)
            frame = self.wait('missions', 'cost', 'free', 'teams')
        if frame.page in ('cost', 'free'):
            self.tap(850, 510)
            self.return_home(self.wait('ten'))
            raise VisualError('通关后出现二次挑战提示，已取消，奖励待核实')
        for _ in range(3):
            if frame.page != 'missions':
                break
            claim = frame.find('claim', (782, 270, 916, 625), .88)
            if not claim:
                break
            self.tap(*claim, delay=1)
            frame = self.wait('collect', 'completed', 'missions', 'hall', 'home')
            if frame.page == 'collect':
                self.tap(585, 510, delay=1.2)
                frame = self.wait('completed', 'hall', 'home')
        if frame.page not in ('completed', 'hall', 'home'):
            raise VisualError('十尾人柱力未确认挑战任务奖励，停止操作')
        self.progress(5, '十尾人柱力挑战任务已结算')
        self.return_home(frame)

    def create(self):
        self.tap(583, 664)
        frame = self.wait('settings')
        reverse = False
        for _ in range(14):
            if frame.power_list:
                option = frame.power_value(dropdown=True)
                if option:
                    self.tap(*option)
                else:
                    # 列表到 3000 万时只剩四行，向下回滚。选中后另核对固定栏里的值。
                    if frame.mask[694:737, 685:889].mean() < .7:
                        reverse = True
                    y1, y2 = (640, 951) if reverse else (951, 640)
                    self.client.swipe(1053, y1, 1053, y2, 385)
                    self.pause(.85)
            elif not frame.power_value(dropdown=False):
                self.tap(880, 431)
            elif frame.has('public') and frame.public_team and frame.has('accept'):
                self.progress(1, '十尾人柱力创建 1700 万公开自强队')
                self.tap(715, 613, delay=1.2)
                return True
            else:
                break
            frame = self.wait('settings')
        self.tap(1140, 415)
        self.return_home(self.wait('teams'))
        LOGGER.warning('十尾人柱力未确认公开自强队和 1700 万门槛，未创建队伍')
        return False

    def leave(self, frame):
        if frame.page == 'host' and frame.orange_x(1374, 38):
            # 仅处理本任务自建且战斗未开始或已结束的房间。第一次点击可能只收起菜单。
            for _ in range(2):
                self.tap(1374, 38, delay=1)
                frame = self.wait('disband', 'host')
                if frame.page == 'disband':
                    break
            if frame.page != 'disband':
                raise VisualError('未能确认解散本次创建的团队')
        elif frame.page == 'member':
            self.tap(1326, 744)
            self.wait('leave')
        else:
            raise VisualError('未确认退出团队入口')
        self.tap(585, 510, delay=1.2)
        self.return_home(self.wait('teams', *ENTRY))

    def match(self, seconds):
        end = self.clock() + seconds
        started = False
        last_matching = None
        last_return = None
        last_seen = self.clock()
        while self.clock() - last_seen < 65:
            f = self.frame()
            if started and (f.stage or f.has('skip')):
                return True
            # 建队或等待开团时，服务器也可能直接将房间关闭。连续两帧核实已退回。
            if f.page in (*ENTRY, 'teams', 'missions'):
                if last_return == f.page and self.clock() - last_seen >= 2:
                    LOGGER.warning('十尾人柱力开团前已退回大厅，重新组队')
                    self.recover(f)
                    return False
                last_return = f.page
                self.pause(.6)
                continue
            last_return = None
            if started and f.has('prepare') and f.has('ready'):
                self.tap(710, 675)
            elif (started and f.has('proceed') and f.has('cancel')
                  and (f.has('ninja_stable') or f.has('ninja_confirm'))):
                LOGGER.info('十尾人柱力确认使用当前忍者')
                self.tap(585, 512)
            elif f.page == 'member':
                LOGGER.warning('十尾人柱力队伍身份变为队员，直接退队')
                self.leave(f)
                return False
            elif f.page == 'host':
                last_seen = self.clock()
                full = f.has('full') and f.has('six', .91)
                if self.clock() >= end and (started or not full):
                    LOGGER.warning('十尾人柱力未在 %d 秒内开团，解散本次创建的队伍', seconds)
                    self.leave(f)
                    return False
                if full:
                    # 菜单展开时，第一次点击只会收起菜单。每轮满员只通知一次。
                    if not started or last_matching is not None:
                        self.progress(1, '十尾人柱力队伍已满六人，开始准备')
                    started = True
                    last_matching = None
                    self.tap(1326, 744, delay=1)
                elif f.matching:
                    if last_matching is None:
                        self.progress(1, '十尾人柱力准备中断，继续匹配补位' if started else '十尾人柱力正在匹配成员')
                    last_matching = self.clock()
                    self.pause(.8)
                elif last_matching is not None and self.clock() - last_matching < 3.5:
                    # 公告刚弹出时会短暂遮住整行。仍优先处理满员、身份变化和超时。
                    self.pause(.8)
                elif f.has('match'):
                    self.tap(1022, 525, delay=1)
                else:
                    last_matching = None
                    self.tap(1020, 745, delay=1.25)
            else:
                self.pause(.4)
        raise VisualError('十尾人柱力开团后未能确认准备或战斗画面')

    def recover(self, frame):
        """战斗已结束或已退回大厅，离开原房。未确认的界面不点按钮。"""
        if frame.failure:
            LOGGER.warning('十尾人柱力识别到失败结算')
            if frame.timeout_confirm:
                self.tap(*frame.timeout_confirm, delay=1.5)
            elif frame.has('back'):
                self.tap(130, 766, delay=1.5)
            else:
                self.tap(1080, 400, delay=1.5)
            frame = self.wait(*ENTRY, 'teams', 'missions', 'host', 'member', timeout=30)
        if frame.page in ('host', 'member'):
            self.leave(frame)
            return
        if frame.page == 'missions':
            frame = self.dismiss_missions()
        self.return_home(frame)

    def finish(self, practice):
        self.pause(2.5)
        if not self.frame().victory:
            raise VisualError('未能再次确认十尾人柱力通关结算')
        self.tap(130, 766, delay=1.5)
        frame = self.wait(*ENTRY, 'missions', 'completed', timeout=30)
        if practice:
            self.return_home(frame)
        else:
            self.collect(frame)
        return 'cleared'

    def run(self, seconds, *, practice, max_retries=2):
        from .battle import Battle

        for attempt in range(max_retries + 1):
            if stage_timeout(40 * 60) < MIN_BATTLE_SECONDS + seconds:
                if attempt:
                    raise VisualError('团本剩余时间不足，不再开新房间')
                self.progress(0, '剩余时间不足，跳过十尾人柱力')
                return 'skipped'
            if attempt:
                self.progress(0, '十尾人柱力第 %d/%d 次重试，重新建队匹配', attempt, max_retries)
            else:
                self.progress(0, '正在进入团队副本「十尾人柱力」')
            frame = self.select(self.wait(*ENTRY))
            frame = self.enter(frame, practice, retry=attempt > 0)
            if frame is None:
                if attempt:
                    raise VisualError('十尾人柱力没有可安全继续的挑战，已停止重试')
                return 'skipped'
            if frame.page == 'missions':
                # 最后一行是通关奖励。前两阶段可能已单独领取。
                if not practice and frame.find('claim', (782, 545, 916, 625), .88):
                    self.collect(frame)
                    return 'claimed'
                frame = self.dismiss_missions()
            if frame.page != 'teams':
                raise VisualError('未进入十尾人柱力组队大厅')
            del frame
            if not self.create() or not self.match(seconds):
                reason = '组队未成功'
            else:
                result = Battle(self).run()
                if result.victory:
                    return self.finish(practice)
                reason = '战斗失败或提前退回大厅'
                self.recover(result)
                del result
            LOGGER.warning('十尾人柱力第 %d 次尝试%s', attempt + 1, reason)
        raise VisualError(f'十尾人柱力{reason}，已达到 {max_retries} 次重试上限')
