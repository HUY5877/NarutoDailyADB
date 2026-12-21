"""十尾人柱力入口、组队和结算。只在本次进入时允许确认一次挑战。"""
import logging

from naruto_daily.common.execution import check_execution, execution_sleep, stage_timeout
from naruto_daily.common.visual import VisualError
from ..lobby import open_challenge_hall, open_team_menu
from ..member import RaidMember
from ..room import RetryBudget, RoomWait, same_room
from ..vision import Frame, live_frames

LOGGER = logging.getLogger('naruto_daily')
ENTRY = ('home', 'hall', 'menu', 'ten')
# 各次重试共用一个截止时间，预留匹配以外的实战和结算时间。
MIN_BATTLE_SECONDS = 18 * 60


class Raid:
    def __init__(self, client, clock, sleep):
        self.client = client
        self.clock = clock
        self.sleep = sleep
        self.member = None
        self.avoided = set()
        self.last_room = None
        self._read_frame = None

    @staticmethod
    def progress(step, message, *args):
        """沿用扫码任务的进度字段。0 为进入，1 为组队，2 至 4 为战斗，5 为结算。"""
        LOGGER.info(message, *args, extra={'action_index': step, 'action_total': 5})

    def pause(self, seconds):
        execution_sleep(seconds, self.sleep)

    def frame(self):
        check_execution()
        if self._read_frame is not None:
            return self._read_frame(verify_action=True)
        return Frame.capture(self.client)

    def tap(self, x, y, delay=.75):
        check_execution()
        self.client.tap(round(x * 4 / 3), round(y * 4 / 3))
        self.pause(delay)

    def wait(self, *pages, timeout=16):
        end = self.clock() + timeout
        while self.clock() < end:
            frame = self.frame()
            if frame.page == 'update_required':
                raise VisualError('游戏要求重启更新，暂停团本')
            if frame.page in pages:
                return frame
            self.pause(.4)
        raise VisualError(f'十尾人柱力未识别到预期界面 {pages}，停止点击')

    def select(self, frame):
        if frame.page == 'home':
            self.member = RaidMember.from_home(frame)
            frame = open_challenge_hall(self, frame)
        if frame.page == 'hall':
            open_team_menu(self, frame)
            frame = self.wait('menu', 'ten')
        if frame.page == 'menu':
            self.tap(185, 478)
            frame = self.wait('ten')
        return frame

    def return_home(self, frame):
        # 重新匹配前回到已知入口，避免沿用上次房间里的状态。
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

    def leave(self, frame):
        """团长可能紧接着又开准备。只在原房间的退出按钮可见时重试。"""
        if frame.page != 'member':
            raise VisualError('未确认队员退出入口，不操作团长菜单')
        room = frame.room_code
        deadline = self.clock() + 42
        self.tap(1326, 744)
        retry_at = self.clock() + 1.75
        retries = 0
        while self.clock() < deadline:
            frame = self.frame()
            if frame.page in ('teams', *ENTRY):
                return frame
            if frame.page == 'leave':
                self.tap(585, 510, delay=1.2)
                return self.wait('teams', *ENTRY)
            if frame.page in ('host', 'disband'):
                raise VisualError('退队期间已是团长，停止点击')
            if frame.page == 'member' and room is not None and frame.room_code is not None:
                if not same_room(room, frame.room_code):
                    raise VisualError('退队期间房间已变更，停止点击')
                if self.clock() >= retry_at and retries < 2:
                    LOGGER.info('回到原房，重试退出队伍')
                    self.tap(1326, 744)
                    retries += 1
                    # 回房后会有数秒过场，保留最后一次机会给准备倒计时结束后。
                    retry_at = self.clock() + 6
                    continue
            self.pause(.4)
        raise VisualError('未确认离开原房间，停止点击')

    def match(self, seconds, frame=None):
        """在同一匹配时限内换房。只走大厅匹配和队员准备，不操作团长菜单。"""
        if frame is None:
            frame = self.frame()
        with live_frames(self) as read:
            return self._match(seconds, frame, read)

    def _match(self, seconds, frame, read):
        end = self.clock() + seconds
        room = RoomWait(self.avoided)
        requested = False
        last_queue = None
        last_seen = self.clock()
        returned = None
        returned_at = None
        while self.clock() - last_seen < 65:
            now = self.clock()
            page = frame.page
            if requested and (frame.stage or frame.has('skip', .91)):
                self.last_room = room.code
                return True
            if page == 'update_required':
                raise VisualError('匹配时游戏要求重启更新，暂停团本')
            if page == 'host':
                raise VisualError('匹配后成为团长，已停止，未开团或解散团队')
            if page in (*ENTRY, 'missions'):
                # 匹配成功也会闪过忍者大厅，等转场结束后再判定被移出。
                if returned != page:
                    returned, returned_at = page, now
                elif now - returned_at >= 3:
                    room.block()
                    self.recover(frame)
                    return False
            else:
                returned = None
            if page == 'teams':
                last_seen = now
                if now >= end:
                    if frame.queued:
                        self.tap(837, 54)
                        frame = self.wait('teams', 'member', *ENTRY)
                        if frame.page == 'member':
                            continue
                        if frame.page == 'teams' and frame.queued:
                            raise VisualError('未确认取消大厅匹配，停止操作')
                    self.return_home(frame)
                    return False
                if frame.queued:
                    requested = True
                    last_queue = now
                elif last_queue is None or now - last_queue >= 3:
                    self.progress(1, '十尾人柱力正在匹配，等待加入队伍')
                    self.tap(967, 664)
                    requested = True
                    last_queue = now
                    room = RoomWait(self.avoided)
            elif page == 'member':
                last_seen = now
                requested = True
                if (room.code is not None and frame.room_code is not None
                        and not same_room(room.code, frame.room_code)):
                    room = RoomWait(self.avoided)
                reason = room.check(frame, now)
                if reason or now >= end:
                    room.block()
                    if self.clock() - now >= .25:
                        # 文字识别期间可能已切换到准备界面。只能点当前房间的退出键。
                        frame = self.frame()
                        if frame.page != 'member' or not same_room(frame.room_code, room.code):
                            room = RoomWait(self.avoided)
                            continue
                    self.progress(1, '十尾人柱力%s，退出当前队伍', reason or '匹配超时')
                    frame = self.leave(frame)
                    if frame.page != 'teams':
                        self.return_home(frame)
                        return False
                    last_queue = None
                    requested = False
                    continue
                last_queue = now
            elif requested and frame.has('prepare') and frame.has('ready'):
                room.prepare()
                self.progress(1, '十尾人柱力团长已开团，确认准备')
                self.tap(710, 675)
            elif (requested and frame.has('proceed') and frame.has('cancel')
                  and (frame.has('ninja_stable') or frame.has('ninja_confirm'))):
                LOGGER.info('十尾人柱力确认使用当前忍者')
                self.tap(585, 512, delay=1.15)
            else:
                # 点过准备后，倒计时每秒才变化一次。过密取图会把静止画面误当成停帧。
                countdown = room.preparations and room.joined is None and page is None
                self.pause(1 if countdown else .4)
            del frame
            if page in ('member', 'teams'):
                self.pause(.5)
            frame = read()
        raise VisualError('十尾人柱力未能确认匹配结果或战斗画面')

    def wait_room_closed(self, frame):
        """失败后被转成团长时，只等游戏自动解散，绝不移除队员或重新开团。"""
        if frame.page == 'host':
            origin = frame.room_code
            if self.last_room is not None and origin is not None and not same_room(origin, self.last_room):
                raise VisualError('失败后房间已变更，停止操作')
            self.progress(1, '团本失败后已成为团长，等待原队自动解散')
            end = self.clock() + min(24 * 60, stage_timeout(24 * 60))
            while self.clock() < end:
                self.pause(max(0, min(12, end - self.clock())))
                frame = self.frame()
                if frame.page != 'host':
                    break
                if origin and frame.room_code and not same_room(origin, frame.room_code):
                    raise VisualError('等待期间房间已变更，停止操作')
        if frame.page == 'expired_room':
            # 「团队超时，自动解散」是系统通知，只有一个确定键。再读一次，排除手动解散弹窗。
            frame = self.frame()
            if frame.page == 'expired_room':
                self.tap(720, 509, delay=1.2)
                return self.wait('hall', 'home', 'menu', 'teams')
        if frame.page in ('hall', 'home', 'menu', 'teams'):
            return frame
        raise VisualError('未确认原团队自动解散，未操作团长菜单')

    def recover(self, frame):
        """战斗已结束或已退回大厅，离开原房。未确认的界面不点按钮。"""
        if frame.failure:
            LOGGER.warning('十尾人柱力识别到失败结算')
            if frame.timeout_confirm:
                self.tap(*frame.timeout_confirm, delay=1.5)
            elif frame.expired:
                # 超时动画会自己消失，下面可能直接变成团长界面。
                self.pause(.5)
            elif frame.has('back'):
                self.tap(130, 766, delay=1.5)
            else:
                self.tap(1080, 400, delay=1.5)
            frame = self.wait(*ENTRY, 'teams', 'missions', 'host', 'member', 'expired_room', timeout=30)
        # 失败动画有时只出现一帧，战斗循环会直接返回复核过的房间或自动解散通知。
        if frame.page in ('host', 'expired_room'):
            frame = self.wait_room_closed(frame)
        if frame.page == 'member':
            frame = self.leave(frame)
        if frame.page == 'missions':
            frame = self.dismiss_missions()
        self.return_home(frame)

    def finish(self, practice):
        self.pause(2.5)
        # 通告淡出时金线已消失，下面的标题还被挡住。只在结算页等新画面。
        end = self.clock() + 6
        frame = self.frame()
        while not frame.victory:
            if self.clock() >= end or not frame.has('clear_time') or not frame.has('back'):
                raise VisualError('未能再次确认十尾人柱力通关结算')
            self.pause(.5)
            frame = self.frame()
        self.tap(130, 766, delay=1.5)
        frame = self.wait(*ENTRY, 'missions', 'completed', timeout=30)
        if practice:
            self.return_home(frame)
        else:
            self.collect(frame)
        return 'cleared'

    def run(self, seconds, *, practice, max_retries=2):
        # 进本、换房和结算也需要多次复核画面，和战斗共用同一个按需取图通道。
        with live_frames(self):
            return self._run(seconds, practice, max_retries)

    def _run(self, seconds, practice, max_retries):
        from .battle import Battle

        budget = RetryBudget(max_retries)
        attempt = 0
        matched = False
        while budget.available:
            if stage_timeout(40 * 60) < MIN_BATTLE_SECONDS + seconds:
                if attempt:
                    raise VisualError('团本剩余时间不足，不再开新房间')
                self.progress(0, '剩余时间不足，跳过十尾人柱力')
                return 'skipped'
            if attempt:
                kind = '战斗' if matched else '组队'
                self.progress(0, '十尾人柱力%s第 %d/%d 次重试，重新匹配进房', kind, attempt, max_retries)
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
            matched = self.match(seconds, frame)
            del frame
            if not matched:
                reason = '组队未成功'
            else:
                result = Battle(self).run()
                if result.victory:
                    return self.finish(practice)
                reason = '战斗失败或提前退回大厅'
                if self.last_room is not None:
                    self.avoided.add(self.last_room)
                self.recover(result)
                del result
            attempt = budget.record(matched)
            LOGGER.warning('十尾人柱力%s，累计组队失败 %d 次、战斗失败 %d 次', reason, budget.lobby, budget.battle)
        raise VisualError(f'十尾人柱力{reason}，已达到 {max_retries} 次重试上限')
