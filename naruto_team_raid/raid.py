"""团本入口、组队和结算。只在本次进入时允许确认一次挑战。"""
import logging

from naruto_daily.common.execution import check_execution, execution_sleep, stage_timeout
from naruto_daily.common.visual import VisualError
from . import RaidGameExited
from .lobby import open_challenge_hall, open_team_menu
from .member import RaidMember
from .messages import EXISTING_RAID_MESSAGE
from .room import RetryBudget, RoomWait, same_room
from .vision import Frame, live_frames

LOGGER = logging.getLogger('naruto_daily')
# 各次重试共用一个截止时间，预留匹配以外的实战和结算时间。
MIN_BATTLE_SECONDS = 18 * 60
ENTRY_TIMEOUT = 65


def _battle_stage(frame):
    """只用无遮挡的战场复核续战。六人团还要看清小地图内的本号房间。"""
    if frame.page or frame.has('confirm') or frame.has('cancel'):
        return None
    stage = frame.stage
    if not stage or (isinstance(stage, int) and frame.tile(stage) is None) or frame.failure:
        return None
    return stage


def _existing_battle(frame):
    """新申请可能直接重连到另一档团本。只看战场特征，不凭选关页的“挑战中”判断。"""
    from .limbo.vision import current_tile, stage as limbo_stage
    from .squad import in_squad_battle, on_team_map

    if frame.page or frame.has('confirm') or frame.has('cancel'):
        return None
    if in_squad_battle(frame) or on_team_map(frame):
        return 'squad' if not frame.failure else None
    stage = limbo_stage(frame)
    if stage and current_tile(frame, stage) is not None and not frame.failure:
        return 'limbo'
    # 十尾与轮墓的小地图布局不同，不能调用申请档位重写的 stage / tile。
    ten = frame if type(frame) is Frame else Frame(frame.bgr)
    if _battle_stage(ten):
        return 'ten_tails'


class _ExistingRaid(Exception):
    """已进入申请之前的战场，原地停手，不退队也不回主页。"""


class RaidUnavailable(VisualError):
    def __init__(self, frame, reason):
        super().__init__(reason)
        self.frame = frame


class TeamRaid:
    difficulty = None
    final_step = 5

    @property
    def entry(self):
        return 'home', 'hall', 'menu', self.frame_type.selected_page

    def __init__(self, client, clock, sleep):
        self.client = client
        self.clock = clock
        self.sleep = sleep
        self.member = None
        self.seat = None
        self.squad_leader = False
        self.rejoin_only = False
        self._checking_entry = False
        self.avoided = set()
        self.last_room = None
        self.fought = False
        self.pending_queue = False
        self._read_frame = None

    def progress(self, step, message, *args):
        """0 为进入，1 为组队，之后每个战斗阶段占一步，最后一步是结算。"""
        LOGGER.info(message, *args, extra={'action_index': step, 'action_total': self.final_step})

    def pause(self, seconds):
        execution_sleep(seconds, self.sleep)

    def frame(self):
        check_execution()
        if self._read_frame is not None:
            return self._read_frame(verify_action=True)
        return self.frame_type.capture(self.client)

    def tap(self, x, y, delay=.75):
        check_execution()
        self.client.tap(round(x * 4 / 3), round(y * 4 / 3))
        self.pause(delay)

    def wait(self, *pages, timeout=16, allow_rejoin=False, unchanged_menu=None):
        end = self.clock() + timeout
        previous = None
        unchanged = 0
        while self.clock() < end:
            frame = self.frame()
            if frame.page == 'update_required':
                raise VisualError('游戏要求重启更新，暂停团本')
            if self._checking_entry and frame.page == 'notice' and frame.existing_raid_prompt:
                # 按「确定」会回到原团。新申请保留弹窗，既不接管也不退出旧局。
                raise _ExistingRaid
            if frame.page in pages:
                return frame
            if unchanged_menu is not None:
                # 给切换动画和迟到的确认框留足时间。弹窗、黑屏或换页不能当作未解锁。
                if frame.raid_menu != unchanged_menu:
                    unchanged_menu = None
                else:
                    unchanged += 1
            if allow_rejoin:
                # 闪退后再次点挑战可能直接进原战场，先等连续两帧，正常确认框优先。
                stage = _battle_stage(frame)
                if stage and stage == previous:
                    return frame
                previous = stage
            elif self._checking_entry:
                current = _existing_battle(frame)
                if current and current == previous:
                    raise _ExistingRaid
                previous = current
            self.pause(.4)
        if unchanged_menu is not None and unchanged >= 3:
            reason = '未能选中' if frame.page == 'menu' else '未能开启挑战'
            raise RaidUnavailable(frame, reason)
        raise VisualError(f'{self.name}未识别到预期界面 {pages}，停止点击')

    def home_member(self, frame):
        return RaidMember.from_home(frame)

    def _home_profile(self, frame):
        member = self.home_member(frame)
        if self.member and not member and not frame.home_bar:
            # 退队后挑战入口先于资料栏出现。等主页滑入后重新取本号昵称。
            self.pause(.55)
            frame = self.wait('home', timeout=3)
            member = self.home_member(frame)
        if self.member and member and not self.member.matches_profile(member):
            # 六人本重试时昵称可能只滑入半行，仍能截到接近原宽的文字。
            # 不把这张残图用于找入口和回营定位，重新读取当前主页和标牌。
            for _ in range(2):
                self.pause(.55)
                frame = self.wait('home', timeout=3)
                member = self.home_member(frame)
                if member and self.member.matches_profile(member):
                    break
            else:
                raise VisualError('团本重试时未能核实本号昵称，停止组队')
        return frame, member

    def select(self, frame):
        if frame.page == 'home':
            frame, self.member = self._home_profile(frame)
            frame = open_challenge_hall(self, frame)
        if frame.page == 'hall':
            open_team_menu(self, frame)
            # 直接重连可能先播放加载动画。期间只等新画面，不重复点团本入口。
            frame = self.wait('menu', self.frame_type.selected_page, timeout=ENTRY_TIMEOUT if self._checking_entry else 16)
        if frame.page == 'menu':
            frame = self.choose_raid(frame)
        return frame

    def choose_raid(self, frame):
        """只点列表里已显示的目标。转场时左栏可能会分批出现。"""
        end = self.clock() + 16
        previous = None
        while frame.page == 'menu':
            menu = frame.raid_menu
            if menu and menu.highest < self.level:
                if menu == previous:
                    raise RaidUnavailable(frame, '未在列表中显示')
            elif menu and menu.selected != self.level:
                self.tap(*self.selection_point)
                return self.wait(self.frame_type.selected_page, unchanged_menu=menu)
            if self.clock() >= end:
                raise VisualError(f'{self.name}未能确认团本列表，停止点击')
            previous = menu
            self.pause(.9)
            frame = self.wait('menu', self.frame_type.selected_page, timeout=end - self.clock())
        return frame

    def return_home(self, frame):
        # 重新匹配前回到已知入口，避免沿用上次房间里的状态。
        for _ in range(5):
            if frame.page == 'home':
                return
            if frame.page == 'covered_home':
                LOGGER.info(f'{self.name}已返回主页，有遮挡，保留弹窗')
                return
            if frame.page in (self.frame_type.selected_page, 'menu', 'teams'):
                self.tap(125, 766, delay=1.2)
            elif frame.page == 'hall':
                self.tap(1393, 38, delay=1.5)
            elif frame.page == 'completed':
                self.tap(1150, 620, delay=1.2)
            else:
                break
            frame = self.wait(*self.entry, 'teams', 'covered_home')
        raise VisualError(f'{self.name}结束后未能确认返回主界面')

    def enter(self, frame, practice, *, retry=False):
        """仅首次正式挑战可扣券。练习新开房须确认无奖励，重连可直接返回战场。"""
        pending, self.pending_queue = self.pending_queue, False
        if frame.page != self.frame_type.selected_page:
            raise VisualError(f'未确认选中{self.name}，停止操作')
        active = frame.challenge_active
        ticket = frame.ticket_count
        if retry and not practice and not active:
            self.return_home(frame)
            raise VisualError(f'未确认{self.name}仍在挑战中，停止重试，避免再次消耗挑战券')
        if not practice and not active and ticket is None:
            self.progress(0, f'{self.name}未确认有剩余挑战券，跳过')
            self.return_home(frame)
            return None
        # 断线重登仍能看到正常选关页。即便明确剩 0 券，也要点「挑战」才知道是否直接续入旧局。
        # 券数不明仍在上面停手。0 券只观察入口，下面两种开局弹窗都取消，不能匹配或扣券。
        self.tap(1270, 675)
        pages = ('cost', 'free', 'missions', 'teams')
        if pending and practice and retry and not self.rejoin_only:
            pages += ('member',)
        next_frame = self.wait(*pages, allow_rejoin=practice and not active,
                               timeout=ENTRY_TIMEOUT if self._checking_entry else 16,
                               unchanged_menu=None if active else frame.raid_menu)
        if next_frame.page == 'member':
            # 上次排队的结果可能迟至重进时才到。先复核队员身份与房号，再走原有的广告和退房检查。
            self.pause(.4)
            current = self.frame()
            if (current.page != 'member' or next_frame.room_code is None
                    or not same_room(next_frame.room_code, current.room_code)):
                raise VisualError(f'{self.name}重进时未确认同一队员房间，停止点击')
            self.progress(1, f'{self.name}重进时已进入队员房间，复核本次匹配')
            return current
        if not next_frame.page and next_frame.stage:
            self.progress(1, f'{self.name}已回到原战场，继续挑战')
            return next_frame
        if next_frame.page in ('cost', 'free'):
            paid = next_frame.page == 'cost'
            reason = None
            if self.rejoin_only:
                reason = '未能续战，不能开新局'
            elif paid and practice:
                reason = '检测到扣券提示，跳过本次练习'
            elif paid and (retry or active or not ticket):
                reason = '不允许本次扣券'
            elif paid and not next_frame.verified_cost():
                reason = '未能确认所选副本仅消耗 1 张挑战券'
            elif not paid and not practice:
                reason = '今日已无奖励'
            if reason:
                self.progress(0, f'{self.name}%s，取消并返回', reason)
                self.tap(850, 510)
                self.return_home(self.wait(self.frame_type.selected_page, 'menu'))
                return None
            if paid:
                self.progress(0, f'{self.name}提交开启申请，等待游戏确认')
                return self.confirm_paid_entry(ticket)
            self.progress(0, f'{self.name}确认无奖励练习')
            self.tap(585, 510, delay=1.2)
            return self.wait('missions', 'teams')
        if practice or not active:
            # 未见确认框，不能把别的房间列表当作本次已确认的挑战。
            if next_frame.page == 'missions':
                next_frame = self.dismiss_missions()
            self.return_home(next_frame)
            return None
        self.progress(0, f'{self.name}继续已开启的挑战')
        return next_frame

    def confirm_paid_entry(self, tickets):
        # 等级提示约两秒就消失。先读提示，消失后再核实仍是原副本且券数没变。
        start = self.clock()
        self.tap(585, 510, delay=.35)
        blocked = False
        while self.clock() - start < 16:
            frame = self.wait('missions', 'teams', self.frame_type.selected_page,
                              timeout=16 - (self.clock() - start))
            if frame.page == 'missions':
                return frame
            if frame.page == 'teams':
                # 列表可能先于任务面板出现，仍等到确认后约 2.5 秒再决定是否匹配。
                remaining = 2.5 - (self.clock() - start)
                if remaining > 0:
                    self.pause(remaining)
                    continue
                return frame
            if frame.level_blocked:
                blocked = True
            elif blocked:
                if frame.challenge_active or frame.ticket_count != tickets:
                    raise VisualError(f'{self.name}等级提示后挑战状态或券数不明，停止操作')
                raise RaidUnavailable(frame, '未达到开放等级')
            self.pause(.3)
        raise VisualError(f'{self.name}未能确认挑战是否开启，停止操作')

    def dismiss_missions(self):
        # 点面板外的空白处，避开右上角「放弃」。
        self.tap(1135, 435)
        return self.wait('teams', *self.entry)

    def can_reopen(self, frame):
        return frame.page == self.frame_type.selected_page and frame.challenge_active

    def collect(self, frame):
        if frame.page in self.entry:
            frame = self.select(frame)
            if not self.can_reopen(frame):
                raise VisualError('已通关，但未确认正在挑战的任务，不再点击挑战')
            self.tap(1270, 675)
            frame = self.wait('missions', 'cost', 'free', 'completed')
        if frame.page in ('cost', 'free'):
            self.tap(850, 510)
            self.return_home(self.wait(self.frame_type.selected_page))
            raise VisualError('通关后出现二次挑战提示，已取消，奖励待核实')
        # 领取后旧面板可能多停几秒，每一行只点一次。一键领取后只等完成提示。
        pressed = set()
        end = self.clock() + 16
        while frame.page != 'completed':
            if self.clock() >= end or frame.page in ('hall', 'home', 'teams', 'update_required'):
                raise VisualError(f'{self.name}未确认挑战任务奖励，停止操作')
            if frame.page == 'collect':
                self.tap(585, 510, delay=.5)
                frame = self.wait('completed')
                break
            if frame.page == 'missions' and frame.claim:
                x, y = frame.claim
                row = round((y - 314) / 133)
                if row not in pressed:
                    pressed.add(row)
                    self.tap(x, y, delay=.5)
                    frame = self.frame()
                    continue
            self.pause(.45)
            frame = self.frame()
        self.progress(self.final_step, f'{self.name}挑战任务已结算')
        self.return_home(frame)

    def leave(self, frame, *, after_failure=False):
        """只在原房间重试退出。匹配期间可能恰好开战，退出确认前后都要复核。"""
        if frame.page != 'member':
            raise VisualError('未确认队员退出入口，不操作团长菜单')
        room = frame.room_code
        deadline = self.clock() + 42
        self.tap(1326, 744)
        retry_at = self.clock() + 1.75
        retries = 0
        confirmed = False
        previous = None
        while True:
            # 最后一次取图可能跨过超时点。仅允许多读一帧复核战场，不再点退出。
            overdue = self.clock() >= deadline
            if overdue and not previous:
                break
            frame = self.frame()
            if frame.page == 'update_required':
                raise VisualError('游戏要求重启更新，暂停团本')
            if after_failure and not confirmed and frame.page == 'host' and self.fought:
                frame = self.wait_room_closed(frame)
            if frame.page in ('host', 'disband'):
                raise VisualError('退队期间已是团长，停止点击')
            if frame.page in ('teams', 'missions', *self.entry):
                return frame
            if (not after_failure and frame.page is None and frame.victory
                    and not frame.has('confirm') and not frame.has('cancel')):
                return frame
            stage = None if after_failure else _battle_stage(frame)
            if stage and stage == previous:
                self.progress(1, f'{self.name}退队时已开战，继续原战场')
                return frame
            if overdue or (not stage and self.clock() >= deadline):
                break
            previous = stage
            if frame.page == 'expired_room':
                return self.wait_room_closed(frame)
            if not confirmed and frame.page == 'leave' and not frame.stage:
                self.tap(585, 510, delay=1.2)
                confirmed = True
                deadline = self.clock() + 16
                continue
            if frame.page == 'member' and room is not None and frame.room_code is not None:
                if not same_room(room, frame.room_code):
                    raise VisualError('退队期间房间已变更，停止点击')
                if not confirmed and retry_at <= self.clock() < deadline and retries < 2:
                    LOGGER.info('回到原房，重试退出队伍')
                    self.tap(1326, 744)
                    retries += 1
                    # 回房后会有数秒过场，保留最后一次机会给准备倒计时结束后。
                    retry_at = self.clock() + 6
                    continue
            self.pause(.4)
        raise VisualError('未确认离开原房间，停止点击')

    def match(self, seconds, frame=None):
        """在同一时限内换房。返回开战或结算画面，已退出需重进时返回 None。"""
        if frame is None:
            frame = self.frame()
        with live_frames(self) as read:
            return self._match(seconds, frame, read)

    def _match(self, seconds, frame, read):
        self.pending_queue = False
        self.last_room = self.seat = None
        self.squad_leader = False
        end = self.clock() + seconds
        room = RoomWait(self.avoided)
        requested = False
        last_queue = None
        last_seen = self.clock()
        returned = None
        returned_at = None
        dismissed = False
        while True:
            now = self.clock()
            page = frame.page
            if page == 'update_required':
                raise VisualError('匹配时游戏要求重启更新，暂停团本')
            if page in ('host', 'disband'):
                raise VisualError('匹配后成为团长，已停止，未开团或解散团队')
            if page == 'expired_room':
                room.block()
                frame = self.wait_room_closed(frame)
                room = RoomWait(self.avoided)
                requested = False
                last_queue = None
                last_seen = self.clock()
                continue
            # 加载或取图本身可能跨过超时点，先处理手里这张新画面。
            if requested and page != 'notice' and (frame.victory or frame.stage or (
                    frame.has('skip', .91) and not frame.has('confirm') and not frame.has('cancel'))):
                self.last_room = room.code
                return frame
            if now - last_seen >= 65 and page not in ('teams', 'member'):
                raise VisualError(f'{self.name}未能确认匹配结果或战斗画面')
            if page == 'missions' and requested and room.joined is None and not dismissed:
                # 弹窗晚于大厅出现时，重新读图核实。关掉一次后留在本轮匹配中。
                frame = self.frame()
                if frame.page != 'missions':
                    continue
                if frame.final_claim:
                    return frame
                frame = self.dismiss_missions()
                dismissed = True
                last_queue = None
                continue
            # 准备后可能直接被踢回列表，也可能只是转场。等画面稳定再丢弃原房间。
            back_in_list = page == 'teams' and requested and (room.joined is not None or room.preparations > 0)
            if back_in_list or page in (*self.entry, 'missions'):
                if returned != page:
                    returned, returned_at = page, now
                if now - returned_at < 3:
                    self.pause(.4)
                    frame = read()
                    continue
                room.block()
                if not back_in_list:
                    # 仅记录已排队却从未见到队员房或准备页的请求。被踢出或主动退房不能接管下一间房。
                    self.pending_queue = (requested and last_queue is not None and room.joined is None
                                          and not room.preparations and page in self.entry)
                    return self.recover(frame)
                self.progress(1, f'{self.name}已离开原队，回到组队列表')
                room = RoomWait(self.avoided)
                last_queue = None
            returned = None
            if page == 'teams':
                if self.difficulty and frame.difficulty != self.difficulty:
                    if frame.difficulty or now - last_seen >= 65:
                        raise VisualError('大厅难度与选择不符，停止匹配')
                    self.pause(.45)
                    frame = read()
                    continue
                self.seat = None
                self.squad_leader = False
                last_seen = now
                if now >= end:
                    if frame.queued:
                        self.tap(837, 54)
                        frame = self.wait('teams', 'member', *self.entry)
                        if frame.page == 'member':
                            continue
                        if frame.page == 'teams' and frame.queued:
                            raise VisualError('未确认取消大厅匹配，停止操作')
                    self.return_home(frame)
                    return None
                if frame.queued:
                    requested = True
                    last_queue = now
                elif last_queue is None or now - last_queue >= 3:
                    self.progress(1, f'{self.name}正在匹配，等待加入队伍')
                    self.tap(967, 664)
                    requested = True
                    last_queue = now
                    room = RoomWait(self.avoided)
            elif page == 'member':
                last_seen = now
                requested = True
                if (room.leave_reason and (room.code is None or frame.room_code is None)) or (
                        room.code is not None and frame.room_code is not None
                        and not same_room(room.code, frame.room_code)):
                    # 准备倒计时结束后，房号变化或看不清都先重新检查，不能沿用旧房间的退出决定。
                    room = RoomWait(self.avoided)
                    self.seat = None
                    self.squad_leader = False
                if self.difficulty and self.member:
                    seat = self.member.seat(frame)
                    if seat:
                        self.seat = seat
                        self.squad_leader = frame.captain_at(seat)
                reason = room.leave_reason or room.check(frame, now)
                if reason or now >= end:
                    room.leave_reason = reason or '匹配超时'
                    room.block()
                    if self.clock() - now >= .25:
                        # 文字识别期间可能已切换到准备界面。只能点当前房间的退出键。
                        frame = self.frame()
                        if frame.page != 'member':
                            continue
                        if not same_room(frame.room_code, room.code):
                            room = RoomWait(self.avoided)
                            continue
                    self.progress(1, f'{self.name}%s，退出当前队伍', room.leave_reason)
                    frame = self.leave(frame)
                    if frame.page is None:
                        # 已确认开战或通关。保留原房号和小队席位，走正常开战判断。
                        continue
                    if frame.page != 'teams':
                        return self.recover(frame)
                    last_queue = None
                    requested = False
                    continue
                last_queue = now
            elif page == 'notice':
                self.pause(.4)
            elif room.leave_reason:
                # 识别广告时团长可能已经发起准备。等返回房间或列表，期间不确认准备或忍者。
                self.pause(.5)
            elif requested and frame.has('prepare') and frame.has('ready'):
                room.prepare()
                self.progress(1, f'{self.name}团长已开团，确认准备')
                self.tap(710, 675)
            elif (requested and frame.has('proceed') and frame.has('cancel')
                  and (frame.has('ninja_stable') or frame.has('ninja_confirm'))):
                LOGGER.info(f'{self.name}确认使用当前忍者')
                self.tap(585, 512, delay=1.15)
            else:
                # 点过准备后，倒计时每秒才变化一次。过密取图会把静止画面误当成停帧。
                countdown = room.preparations and room.joined is None and page is None
                self.pause(1 if countdown else .4)
            del frame
            if page in ('member', 'teams'):
                self.pause(.5)
            frame = read()

    def _can_disband(self, frame):
        return (self.fought and self.last_room and frame.page == 'host' and not frame.stage
                and same_room(self.last_room, frame.room_code) and frame.orange_x(1374, 38)
                and not frame.has('confirm') and not frame.has('cancel'))

    def _disband(self, host):
        self.progress(1, '团本战败后接任原队团长，核对解散提示')
        self.tap(1374, 38, delay=1)
        for _ in range(2):
            frame = self.frame()
            if frame.page in (*self.entry, 'teams', 'missions', 'expired_room'):
                return frame
            if not frame.confirms_disband(host):
                raise VisualError('未确认原房解散提示，停止点击')
        self.tap(585, 510, delay=1.2)
        return self.wait(*self.entry, 'teams', 'missions', 'expired_room')

    def wait_room_closed(self, frame):
        """战败后只解散连续两次确认的原房。身份或房号不明时等系统移交。"""
        if frame.page == 'host':
            origin = frame.room_code or self.last_room
            if self.last_room is not None and origin is not None and not same_room(origin, self.last_room):
                raise VisualError('失败后房间已变更，停止操作')
            self.progress(1, '团本失败后已成为团长，复核原房和团长身份')
            end = self.clock() + min(24 * 60, stage_timeout(24 * 60))
            delay, member = 12, False
            while self.clock() < end:
                host = self._can_disband(frame)
                self.pause(max(0, min(.5 if host else delay, end - self.clock())))
                frame = self.frame()
                # 满员倒计时到期后系统可能改选团长。新团长立即开团时只等准备结束，不点准备。
                if (frame.page is None and frame.has('prepare') and frame.has('ready')
                        and not frame.has('confirm') and not frame.has('cancel')):
                    delay, member = 1, False
                    continue
                if frame.page not in ('host', 'member'):
                    break
                if origin and frame.room_code and not same_room(origin, frame.room_code):
                    raise VisualError('等待期间房间已变更，停止操作')
                if frame.page == 'host':
                    if host and self._can_disband(frame):
                        frame = self._disband(frame)
                        break
                    delay, member = 12, False
                elif not origin or not frame.room_code:
                    raise VisualError('团长移交后无法确认原房号，停止操作')
                elif member:
                    self.progress(1, '系统已移交团长，连续确认本号为原房队员')
                    return frame
                else:
                    delay, member = .5, True
        if frame.page == 'expired_room':
            # 只有单按钮的系统通知能进这里。再读一次，排除手动解散弹窗。
            frame = self.frame()
            if frame.page == 'expired_room':
                self.tap(720, 509, delay=1.2)
                return self.wait(*self.entry, 'teams', 'missions')
        if frame.page in (*self.entry, 'teams', 'missions'):
            return frame
        raise VisualError('未确认原团队自动解散，未操作团长菜单')

    def recover(self, frame):
        """离开失效的房间。若发现本关通关奖励，保留任务页给调用方结算。"""
        if frame.failure:
            LOGGER.warning(f'{self.name}识别到失败结算')
            if frame.timeout_confirm:
                self.tap(*frame.timeout_confirm, delay=1.5)
            elif frame.expired:
                # 超时动画会自己消失，下面可能直接变成团长界面。
                self.pause(.5)
            elif frame.has('back'):
                self.tap(130, 766, delay=1.5)
            else:
                self.tap(1080, 400, delay=1.5)
            frame = self.wait(*self.entry, 'teams', 'missions', 'host', 'member', 'expired_room', timeout=30)
        # 失败动画有时只出现一帧，战斗循环会直接返回复核过的房间或自动解散通知。
        if frame.page in ('host', 'expired_room'):
            frame = self.wait_room_closed(frame)
        if frame.page == 'member':
            # 失败结算后可能闪回旧战场，不能将它当作一次新的开团。
            frame = self.leave(frame, after_failure=True)
        if frame.page == 'missions':
            if frame.final_claim:
                return frame
            frame = self.dismiss_missions()
        self.return_home(frame)

    def finish(self, practice):
        self.pause(2.5)
        # 通告淡出时金线已消失，下面的标题还被挡住。只在结算页等新画面。
        end = self.clock() + 6
        frame = self.frame()
        zero_seen = False
        while True:
            if frame.victory:
                # 服务器超时也会留下带有完整通关标题、返回键和 00:00:00 的空白页。
                # 一旦看见全零，必须等到明确的非零时间，不能趁数字被遮住时领赏。
                timer = frame.zero_clear_time
                if timer is False or (timer is None and not zero_seen):
                    break
                zero_seen = True
            if self.clock() >= end or not frame.has('clear_time') or not frame.has('back'):
                if zero_seen:
                    raise VisualError(f'{self.name}通关时间为零，未能确认通关，不领奖或重新匹配')
                raise VisualError(f'未能再次确认{self.name}通关结算')
            self.pause(.5)
            frame = self.frame()
        self.progress(self.final_step, f'已确认通关{self.name}')
        self.tap(130, 766, delay=1.5)
        frame = self.wait(*self.entry, 'missions', 'completed', timeout=30)
        if practice:
            self.return_home(frame)
        else:
            self.collect(frame)
        return 'cleared'

    def run(self, seconds, *, practice, max_retries=2):
        # 进本、换房和结算也需要多次复核画面，和战斗共用同一个按需取图通道。
        with live_frames(self):
            try:
                return self._run(seconds, practice, max_retries)
            except _ExistingRaid:
                LOGGER.info(EXISTING_RAID_MESSAGE, extra={
                    'action_index': 0, 'action_total': self.final_step, 'raid_already_running': True,
                })
                return 'skipped'
            finally:
                self._checking_entry = False

    def _run(self, seconds, practice, max_retries):
        self.pending_queue = False
        if self.rejoin_only and not practice:
            raise VisualError('仅无奖励练习可在剩余时间不足时尝试续战')
        budget = RetryBudget(0 if self.rejoin_only else max_retries)
        attempt = 0
        matched = False
        while budget.available:
            self.fought = False
            self.last_room = None
            if not self.rejoin_only and stage_timeout(40 * 60) < MIN_BATTLE_SECONDS + seconds:
                if attempt:
                    raise VisualError('团本剩余时间不足，不再开新房间')
                self.progress(0, f'剩余时间不足，跳过{self.name}')
                return 'skipped'
            if attempt:
                kind = '战斗' if matched else '组队'
                self.progress(0, f'{self.name}%s第 %d/%d 次重试，重新匹配进房', kind, attempt, max_retries)
            else:
                self.progress(0, f'正在进入团队副本「{self.name}」')
            # 只在正式任务尚未匹配时拦截，保留本次正常开战和本机显式续战的流程。
            self._checking_entry = not practice
            frame = self.wait(*self.entry, 'missions')
            if frame.page == 'missions':
                if practice or not frame.final_claim:
                    raise VisualError('当前任务未完成，无法从任务面板判断房间状态')
            else:
                try:
                    frame = self.enter(self.select(frame), practice, retry=attempt > 0)
                except RaidUnavailable as error:
                    if attempt or self.rejoin_only:
                        raise
                    self.progress(0, f'{self.name}{error}，跳过本次团本。请确认角色已达 {self.level} 级并已解锁该副本')
                    self.return_home(error.frame)
                    return 'skipped'
            if self.rejoin_only and (frame is None or frame.page or not frame.stage):
                raise VisualError(f'{self.name}未回到原战场，不再匹配新队伍')
            if frame is None:
                if attempt:
                    raise VisualError(f'{self.name}没有可安全继续的挑战，已停止重试')
                return 'skipped'
            if frame.page == 'missions':
                # 最后一行是通关奖励。前两阶段可能已单独领取。
                if frame.final_claim:
                    return self.claim_final(frame, practice)
                frame = self.dismiss_missions()
            self._checking_entry = False
            if frame.page == 'teams' or (practice and attempt and frame.page == 'member'):
                result = self.match(seconds, frame)
            elif practice and not frame.page and frame.stage:
                result = frame
            else:
                raise VisualError(f'未进入{self.name}组队大厅')
            del frame
            matched = result is not None
            if not matched:
                reason = '组队未成功'
            else:
                if result.page != 'missions' and not result.victory:
                    try:
                        result = self.battle_type(self).run()
                    except RaidGameExited as error:
                        error.battle_retries = budget.limit - budget.battle
                        raise
                if result.victory:
                    return self.finish(practice)
                pending = result if result.page == 'missions' and result.final_claim else self.recover(result)
                if pending is not None:
                    return self.claim_final(pending, practice)
                reason = '战斗失败或提前退回大厅'
                if self.last_room is not None:
                    self.avoided.add(self.last_room)
                del result
            attempt = budget.record(matched)
            LOGGER.warning(f'{self.name}%s，累计组队失败 %d 次、战斗失败 %d 次', reason, budget.lobby, budget.battle)
        if self.rejoin_only:
            raise VisualError(f'{self.name}续战后{reason}，不再匹配新队伍')
        raise VisualError(f'{self.name}{reason}，已达到 {max_retries} 次重试上限')

    def claim_final(self, frame, practice):
        if practice:
            raise VisualError('练习中出现正式通关奖励，停止匹配，未领奖')
        self.collect(frame)
        return 'claimed'
