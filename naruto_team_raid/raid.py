"""团本入口、组队和结算。只在本次进入时允许确认一次挑战。"""
import logging
from subprocess import TimeoutExpired

from naruto_daily.common.adb_client import AdbError
from naruto_daily.common.execution import check_execution, execution_scope, execution_sleep, stage_timeout
from naruto_daily.common.visual import NonRetryableVisualError, VisualError
from . import TEAM_RAID_TIMEOUT_SECONDS, RaidLevelMissing
from .lobby import open_raid_card
from .member import RaidMember
from .messages import EXISTING_RAID_MESSAGE, RAID_CARD_COMPLETED_MESSAGE
from .missions import read_missions
from .room import RoomWait, same_room
from .settlement import report_settlement
from .vision import Frame, live_frames

LOGGER = logging.getLogger('naruto_daily')
ENTRY_TIMEOUT = 65
CHALLENGE_POINT = (1270, 675)
SELECTION_STABLE_SECONDS = 3
MISSING_LEVEL_CHECKS = 3
ACTIVE_ENTRY_STABLE_SECONDS = 3
ACTIVE_ENTRY_RETRIES = 2
RETURN_STABLE_SECONDS = 3
RESULT_WAIT_SECONDS = 6
RETURN_PAGES = {'home': '主页', 'hall': '大厅', 'teams': '组队列表', 'missions': '任务面板'}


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


def _active_selection(frame, level):
    """用高亮副本自己的标题和挑战标记复核，不能套用申请副本的难度位置。"""
    from .limbo.raid import LimboRaid
    from .pain.raid import PainPractice
    from .shinobi_war.raid import WarRaid
    from .tailed_beasts.raid import BeastRaid
    from .ten_tails.raid import Raid

    for raid in (PainPractice, WarRaid, BeastRaid, Raid, LimboRaid):
        if raid.level == level:
            selected = raid.frame_type(frame.bgr)
            if selected.page == selected.selected_page and selected.challenge_active:
                return raid.name
            break


class _ExistingRaid(Exception):
    """已确认存在其他挑战或重连旧战场，原地停手，不退队也不回主页。"""


class _RaidCardCompleted(Exception):
    """每日任务卡已盖章，结束本次申请。"""


class RaidUnavailable(VisualError):
    def __init__(self, frame, reason):
        super().__init__(reason)
        self.frame = frame


class _ShortRaidMenu(RaidUnavailable):
    """本轮选关列表经复核仍短于目标等级，尚不能据此结束正式任务。"""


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
        self.formal = False
        self._resume_only = False
        self._outcome = None
        self._collected = False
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
        try:
            self.client.tap(round(x * 4 / 3), round(y * 4 / 3))
        except (AdbError, TimeoutExpired) as exc:
            if not self.formal:
                raise
            # 命令可能已经送达。保留扣券、领奖等操作的状态，由下一张图决定后续动作。
            LOGGER.warning('%s点击结果未确认（%s），不重发，等待新画面', self.name, type(exc).__name__)
        self.pause(delay)

    def dismiss_collection(self, frame, *, wait_for_result=False):
        """珍品已自动入库。复核后只关提示，把下一张画面交回原流程判断。"""
        retry_at = 0
        while frame.page == 'collection_reward':
            self.pause(.4)
            frame = self.frame()
            if frame.page == 'collection_reward' and self.clock() >= retry_at:
                LOGGER.info('%s检测到珍品阁自动收藏，点击确定', self.name)
                self.tap(*frame.locate('collection_confirm')[1])
                # 退场动画期间不连点。若点击丢失，等待弹窗持续可见再补点。
                retry_at = self.clock() + 5
                frame = self.frame()
            if wait_for_result:
                # 提示背后就是大厅。短暂露出大厅或黑屏时先等翻牌，不能直接退回主页。
                end = self.clock() + RESULT_WAIT_SECONDS
                while (frame.page in (None, 'hall', 'home') and self.clock() < end
                       and not (frame.victory or frame.failure or frame.stage)):
                    self.pause(.4)
                    frame = self.frame()
        return frame

    def wait(self, *pages, timeout=16, allow_rejoin=False, unchanged_menu=None, retry_active=False,
             watch_return=False, selection_menu=None, force_adb=False):
        end = self.clock() + timeout
        # 练习也可能在点「挑战」后才收到跨团提示。只检查入口，不干扰已开战的续战判定。
        check_existing = self._checking_entry or (not self.formal and 'free' in pages)
        previous = None
        unchanged = 0
        retry_at = None
        retries = 0
        returned = None
        returned_at = None
        while self.clock() < end:
            # 补点和确认选项缺失前绕过高速通道。复核帧也要检查迟到的弹窗或转场。
            recheck = retry_at is not None and self.clock() >= retry_at
            if (recheck or force_adb) and self._read_frame is not None:
                check_execution()
                frame = self.frame_type.capture(self.client)
            else:
                frame = self.frame()
            frame = self.dismiss_collection(frame)
            if frame.page == 'update_required':
                raise VisualError('游戏要求重启更新，暂停团本')
            if check_existing and frame.page == 'notice' and frame.existing_raid_prompt:
                # 「是否返回」会回到原团，「不可挑战」只作告知。两种情况都保留弹窗。
                raise _ExistingRaid
            if frame.page in pages:
                return frame
            if (retry_active or watch_return) and frame.page in ('home', 'hall'):
                # 点立刻前往、续入原局和刚扣券时都可能被送回大厅。忽略转场中短暂露出的背景。
                if returned != frame.page:
                    returned, returned_at = frame.page, self.clock()
                elif self.clock() - returned_at >= RETURN_STABLE_SECONDS:
                    return frame
            else:
                returned = None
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
            if selection_menu is not None:
                # 选关只返回经复核的列表。是否能补点仍由 choose_raid 按最新高亮和原挑战判断。
                menu = self._other_raid_menu(frame)
                if not menu or menu.highest < self.level:
                    retry_at = None
                elif retry_at is None or menu != selection_menu:
                    selection_menu = menu
                    retry_at = self.clock() + SELECTION_STABLE_SECONDS
                elif recheck:
                    return frame
            elif retry_active and retries < ACTIVE_ENTRY_RETRIES:
                # 只补点同一副本、同一难度的「正在挑战中」。任何遮挡或转场都要重新计时。
                if not self._unobstructed_challenge(frame):
                    retry_at = None
                elif retry_at is None:
                    retry_at = self.clock() + ACTIVE_ENTRY_STABLE_SECONDS
                elif recheck and self.clock() < end:
                    retries += 1
                    retry_at = None
                    LOGGER.info('%s仍停在「正在挑战中」选关页，已复核，补点挑战（%d/%d）',
                                self.name, retries, ACTIVE_ENTRY_RETRIES)
                    self.tap(*CHALLENGE_POINT)
                    continue
            self.pause(.4)
        if unchanged_menu is not None and unchanged >= 3:
            reason = '未能选中' if frame.page == 'menu' else '未能开启挑战'
            raise RaidUnavailable(frame, reason)
        if retry_active:
            message = f'{self.name}原挑战入口等待超时，已补点 {retries} 次，未确认进入任务面板或组队列表'
            if self._unobstructed_challenge(frame):
                # 单页补点受限，仍能看清原挑战时回主页重新进入，不结束整个任务。
                raise RaidUnavailable(frame, message)
            raise VisualError(message)
        raise VisualError(f'{self.name}未识别到预期界面 {pages}，停止点击')

    def home_member(self, frame):
        return RaidMember.from_home(frame)

    def _home_profile(self, frame):
        member = self.home_member(frame)
        if self.member and not member:
            # 退队后奖励按钮可能先于资料栏出现。等主页滑入后重新取本号昵称。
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
        if frame.page == 'hall':
            # 被移出队伍、战斗结束等都可能退到大厅。大厅只用于退出，不从这里进本。
            self.return_home(frame)
            frame = self.wait('home')
        last_highest = None
        checks = 0
        while True:
            if frame.page == 'home':
                _, self.member = self._home_profile(frame)
                if not open_raid_card(self):
                    raise _RaidCardCompleted
                # 直接重连可能先播放加载动画。期间只等新画面，不重复点团本入口。
                frame = self.wait('menu', self.frame_type.selected_page, watch_return=self._checking_entry,
                                  timeout=ENTRY_TIMEOUT if self._checking_entry else 16)
            if frame.page != 'menu':
                return frame
            try:
                return self.choose_raid(frame)
            except _ShortRaidMenu as error:
                highest = error.frame.raid_menu.highest
                checks = checks + 1 if highest == last_highest else 1
                last_highest = highest
                check_execution()
                if checks >= MISSING_LEVEL_CHECKS:
                    raise RaidLevelMissing(
                        f'连续 {checks} 轮确认团本列表只显示至 {highest} 级，'
                        f'没有 {self.level} 级「{self.name}」挑战选项，任务已停止。'
                    ) from None
                self.progress(0, '团本列表仅显示至 %d 级，未找到 %d 级「%s」，从奖励卡重进复查（%d/%d）',
                              highest, self.level, self.name, checks, MISSING_LEVEL_CHECKS - 1)
                self.return_home(error.frame)
            frame = self.wait('home')

    def _other_raid_menu(self, frame):
        """只在无遮挡、明确高亮了其他副本时允许选关。"""
        if frame.page == 'menu' and not frame.has('confirm') and not frame.has('cancel'):
            menu = frame.raid_menu
            if menu and menu.selected != self.level:
                return menu

    def choose_raid(self, frame):
        """只点列表里已显示的目标。转场时左栏可能会分批出现。"""
        end = self.clock() + 16
        previous = None
        selecting = False
        while frame.page == 'menu':
            menu = self._other_raid_menu(frame)
            active = None
            verify_short = False
            if menu:
                # 切换后原副本的「正在挑战中」会消失。连续两帧确认后保留原选择。
                if self._checking_entry:
                    active = _active_selection(frame, menu.selected)
                if not active and menu.highest >= self.level:
                    if selecting and self.clock() >= end:
                        # 把已复核的选关页交给入口流程重开，保留本轮原有的用券资格。
                        return frame
                    if selecting:
                        LOGGER.info('%s仍未选中，已复核高亮为 %d 级，补点副本行', self.name, menu.selected)
                    else:
                        LOGGER.info('当前高亮 %d 级，列表显示至 %d 级，点击%s', menu.selected, menu.highest, self.name)
                    self.tap(*self.selection_point)
                    if not self.formal:
                        return self.wait(self.frame_type.selected_page, unchanged_menu=menu)
                    selecting = True
                    previous = None
                    frame = self.wait(self.frame_type.selected_page, selection_menu=menu, watch_return=True)
                    continue
                # 只有正式首开才会因缺少等级退出。续战和补领奖励不能改判为未解锁。
                verify_short = not active and self.formal and not self._resume_only and not self._outcome
                if verify_short and not frame.has('tickets'):
                    # 列表可能仍在加载。两张图均须有挑战券栏，复核图走独立截图。
                    menu = None
                    verify_short = False
                elif (menu, active) == previous:
                    if verify_short:
                        raise _ShortRaidMenu(frame, '未在列表中显示')
                    if not active:
                        raise RaidUnavailable(frame, '未在列表中显示')
                    LOGGER.info('已确认%s正在挑战中，停止切换到%s', active, self.name)
                    raise _ExistingRaid
            if self.clock() >= end:
                raise VisualError(f'{self.name}未能确认团本列表，停止点击')
            previous = menu, active
            self.pause(SELECTION_STABLE_SECONDS if verify_short else .9)
            frame = self.wait('menu', self.frame_type.selected_page, timeout=end - self.clock(),
                              force_adb=verify_short)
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
            raise RaidUnavailable(frame, f'未确认{self.name}仍在挑战中，不再消耗挑战券')
        if not practice and not active and ticket is None:
            self.progress(0, f'{self.name}未确认有剩余挑战券，跳过')
            self.return_home(frame)
            return None
        # 断线重登仍能看到正常选关页。即便明确剩 0 券，也要点「挑战」才知道是否直接续入旧局。
        # 券数不明仍在上面停手。0 券只观察入口，下面两种开局弹窗都取消，不能匹配或扣券。
        if active and not practice:
            self._resume_only = True
            LOGGER.info('%s已确认「正在挑战中」，点击挑战进入原局', self.name)
        self.tap(*CHALLENGE_POINT)
        # 从已开启的挑战续入时，队伍可能已经解散，尚未到列表就被送回大厅或主页。
        returns = ('expired_room',) if active and not practice else ()
        if pending and practice and retry and not self.rejoin_only:
            returns += ('member',)
        next_frame = self.wait('cost', 'free', 'missions', 'teams', *returns, allow_rejoin=practice and not active,
                               timeout=ENTRY_TIMEOUT if self._checking_entry else 16,
                               unchanged_menu=None if active else frame.raid_menu,
                               retry_active=active and not practice)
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
            return self.wait('missions', 'teams', 'expired_room', watch_return=True)
        if not practice and not active and next_frame.page == 'missions' and next_frame.claim:
            # 选关页的「正在挑战中」偶尔晚到，已核实副本标题的可领奖面板仍属于原挑战。
            return next_frame
        if practice or not active:
            # 未见确认框，不能把别的房间列表当作本次已确认的挑战。
            if next_frame.page == 'missions':
                next_frame = read_missions(self, next_frame)
                if next_frame.page == 'missions' and next_frame.final_claim:
                    # 旧挑战已经通关。交给统一结算检查，练习保留奖励并明确提示原因。
                    return next_frame
            self.return_home(next_frame)
            return None
        if next_frame.page in ('teams', 'missions'):
            self.progress(0, f'{self.name}继续已开启的挑战')
        return next_frame

    def confirm_paid_entry(self, tickets):
        # 等级提示约两秒就消失。先读提示，消失后再核实仍是原副本且券数没变。
        start = self.clock()
        # 先锁住用券资格。即使点击后丢帧或未收到确认，也不能重新提交用券。
        self._resume_only = True
        self.tap(585, 510, delay=.35)
        blocked = False
        while self.clock() - start < 16:
            frame = self.wait('missions', 'teams', 'expired_room', self.frame_type.selected_page,
                              timeout=16 - (self.clock() - start), watch_return=True)
            if frame.page in ('missions', 'home', 'hall', 'expired_room'):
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

    def can_reopen(self, frame):
        return frame.page == self.frame_type.selected_page and frame.challenge_active

    def _unobstructed_challenge(self, frame):
        return (self.can_reopen(frame) and not frame.level_blocked
                and not frame.has('confirm') and not frame.has('cancel'))

    def collect(self, frame):
        if frame.page in self.entry:
            frame = self.select(frame)
            if frame.page == 'menu':
                self.return_home(frame)
                raise VisualError(f'{self.name}补领奖励时仍未选中，已返回主页等待重进')
            if not self.can_reopen(frame):
                raise VisualError('已通关，但未确认正在挑战的任务，不再点击挑战')
            self.tap(*CHALLENGE_POINT)
            frame = self.wait('missions', 'cost', 'free', 'completed')
        if frame.page in ('cost', 'free'):
            self.tap(850, 510)
            self.return_home(self.wait(self.frame_type.selected_page))
            raise VisualError('通关后出现二次挑战提示，已取消，奖励待核实')
        frame = read_missions(self, frame, settling=True)
        self._collected = True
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
                # 主动退出时也可能恰好被踢。交给 recover 复核通知并走奖励入口。
                return frame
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
        cancel_after = None
        last_seen = self.clock()
        returned = None
        returned_at = None
        while True:
            check_execution()
            frame = self.dismiss_collection(frame, wait_for_result=requested)
            now = self.clock()
            page = frame.page
            if page == 'update_required':
                raise VisualError('匹配时游戏要求重启更新，暂停团本')
            if page in ('host', 'disband'):
                raise VisualError('匹配后成为团长，已停止，未开团或解散团队')
            if page == 'expired_room':
                room.block()
                LOGGER.info('%s匹配期间收到离队通知，复核后从奖励卡重进', self.name)
                return self.recover(frame)
            # 加载或取图本身可能跨过超时点，先处理手里这张新画面。
            if requested and page != 'notice' and (frame.victory or frame.stage or (
                    frame.has('skip', .91) and not frame.has('confirm') and not frame.has('cancel'))):
                self.last_room = room.code
                return frame
            if now - last_seen >= 65 and page not in ('teams', 'member', 'missions', *self.entry):
                if not self.formal:
                    raise VisualError(f'{self.name}未能确认匹配结果或战斗画面')
                LOGGER.info('%s仍未确认匹配结果，保留本次排队，继续观察', self.name)
                last_seen = now
            if page == 'missions' and requested and room.joined is None and not room.preparations:
                # 阶段面板和通关面板都可能晚于大厅，每次出现都重新读图。
                frame = self.frame()
                if frame.page != 'missions':
                    continue
                frame = read_missions(self, frame, matching=True)
                if frame.page in ('missions', 'completed'):
                    return frame
                last_queue = None
                continue
            # 准备后可能直接被踢回列表，也可能只是转场。等画面稳定再丢弃原房间。
            back_in_list = page == 'teams' and requested and (room.joined is not None or room.preparations > 0)
            if back_in_list or page in (*self.entry, 'missions'):
                if returned != page:
                    returned, returned_at = page, now
                if now - returned_at < RETURN_STABLE_SECONDS:
                    self.pause(.4)
                    frame = read()
                    continue
                room.block()
                if not back_in_list:
                    # 仅记录已排队却从未见到队员房或准备页的请求。被踢出或主动退房不能接管下一间房。
                    self.pending_queue = (requested and last_queue is not None and room.joined is None
                                          and not room.preparations and page in self.entry)
                LOGGER.info('%s匹配期间退回%s，从主页奖励卡重进', self.name, RETURN_PAGES.get(page, '选关页'))
                return self.recover(frame)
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
                    if cancel_after is None:
                        LOGGER.info('%s本轮匹配已满 %d 秒，返回主页后从奖励卡重进', self.name, seconds)
                    if frame.queued:
                        # 取消有延迟，也可能恰好进房或被踢。每帧先重新判断，排队标记消失后不再点。
                        if cancel_after is None or now >= cancel_after:
                            self.tap(837, 54)
                            cancel_after = self.clock() + 3
                        else:
                            self.pause(.4)
                        frame = read()
                        continue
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
            end = self.clock() + stage_timeout(TEAM_RAID_TIMEOUT_SECONDS)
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
            if frame.page == 'expired_room':
                frame = self.wait_room_closed(frame)
        if frame.page == 'missions':
            frame = read_missions(self, frame)
            if frame.page in ('missions', 'completed'):
                return frame
            if frame.page == 'expired_room':
                frame = self.wait_room_closed(frame)
        self.return_home(frame)

    def finish(self, practice):
        self.pause(2.5)
        # 通告淡出时金线已消失，下面的标题还被挡住。只在结算页等新画面。
        end = self.clock() + RESULT_WAIT_SECONDS
        zero_seen = False
        while True:
            frame = self.dismiss_collection(self.frame(), wait_for_result=True)
            if frame.victory:
                # 服务器超时也会留下带有完整通关标题、返回键和 00:00:00 的空白页。
                # 一旦看见全零，必须等到明确的非零时间，不能趁数字被遮住时领赏。
                timer = frame.zero_clear_time
                if timer is False or (timer is None and not zero_seen):
                    break
                zero_seen = True
            if ((not self.formal and self.clock() >= end)
                    or not frame.has('clear_time') or not frame.has('back')):
                if zero_seen:
                    raise VisualError(f'{self.name}通关时间为零，未能确认通关，不领奖或重新匹配')
                raise VisualError(f'未能再次确认{self.name}通关结算')
            self.pause(.5)
        self.progress(self.final_step, f'已确认通关{self.name}')
        if not practice:
            self._outcome = 'cleared'
            report_settlement(frame.bgr)
        self.tap(130, 766, delay=1.5)
        pages = (*self.entry, 'missions', 'completed')
        if practice:
            # 无奖励练习通关后可能直接退回组队列表。正式挑战仍须等到能核对奖励的页面。
            pages += ('teams',)
        frame = self.wait(*pages, timeout=30)
        if practice:
            self.return_home(frame)
        else:
            self.collect(frame)
        return 'cleared'

    def run(self, seconds, *, practice, max_retries=None):
        # 兼容旧调用的 max_retries。直接调用也有总时限，嵌套时沿用登录阶段的原截止时间。
        deadline = self.clock() + TEAM_RAID_TIMEOUT_SECONDS
        with execution_scope(deadline, clock=self.clock, sleep=self.sleep), live_frames(self):
            self.formal = not practice
            try:
                return self._run(seconds, practice)
            except _RaidCardCompleted:
                LOGGER.info(RAID_CARD_COMPLETED_MESSAGE, extra={
                    'action_index': 0, 'action_total': self.final_step, 'raid_card_completed': True,
                })
                return 'skipped'
            except _ExistingRaid:
                LOGGER.info(EXISTING_RAID_MESSAGE, extra={
                    'action_index': 0, 'action_total': self.final_step, 'raid_already_running': True,
                })
                return 'skipped'
            finally:
                self._checking_entry = False
                self.formal = False

    def _run(self, seconds, practice):
        if self.rejoin_only and not practice:
            raise VisualError('仅无奖励练习可指定只续战')
        self._resume_only = self._collected = False
        self._outcome = None
        self.progress(0, f'正在进入团队副本「{self.name}」')
        while True:
            check_execution()
            try:
                if self._outcome:
                    # 通关或出现最终奖励后，只能补领奖和返回，不能重新组队、重复发图。
                    self._checking_entry = True
                    frame = self.wait(*self.entry, 'missions', 'teams', 'completed')
                    if self._collected:
                        self.return_home(frame)
                    else:
                        if frame.page == 'teams':
                            self.return_home(frame)
                            frame = self.wait('home')
                        self.collect(frame)
                    return self._outcome
                return self._play(seconds, practice)
            except NonRetryableVisualError:
                raise
            except (VisualError, AdbError, TimeoutExpired) as error:
                if not self.formal:
                    raise
                # 局部识别失败只结束这一轮。重新读当前页面，不重放上一条输入，也不重置任务计时。
                # 用户中断、游戏退出和总时限异常由外层处理，不能在这里吞掉。
                LOGGER.warning('%s暂未确认当前界面，3 秒后重新检查，任务剩余 %.0f 秒。%s',
                               self.name, stage_timeout(TEAM_RAID_TIMEOUT_SECONDS),
                               error if isinstance(error, VisualError) else type(error).__name__)
                self.pause(3)

    def _fight(self):
        battle = self.battle_type(self)
        while True:
            check_execution()
            try:
                return battle.run()
            except (AdbError, TimeoutExpired) as exc:
                if not self.formal:
                    raise
                # 原通道已退出。保留本场和房号，重新打开输入通道后先读图，不从选关页接管旧战场。
                LOGGER.warning('%s战斗输入中断（%s），3 秒后重新核对当前战场', self.name, type(exc).__name__)
                self.pause(3)

    def _play(self, seconds, practice):
        self.pending_queue = False
        retry = self._resume_only
        while True:
            check_execution()
            self.fought = False
            self.last_room = None
            # 只在正式任务尚未匹配时拦截，保留本次正常开战和本机显式续战的流程。
            self._checking_entry = not practice
            returns = ('teams', 'expired_room') if retry and self.formal else ()
            frame = self.wait(*self.entry, 'missions', *returns)
            if frame.page in returns:
                pending = self.recover(frame)
                if pending is not None:
                    return self.claim_final(pending, practice)
                continue
            if frame.page == 'missions':
                if practice:
                    raise VisualError('当前任务未完成，无法从任务面板判断房间状态')
            else:
                try:
                    if retry and frame.page in ('menu', self.frame_type.selected_page):
                        self.return_home(frame)
                        frame = self.wait('home')
                    frame = self.select(frame)
                    if frame.page in ('home', 'hall', 'menu'):
                        # 尚未按下「挑战」，保留原来的用券资格，不为重进延长总时限。
                        reason = '仍未选中' if frame.page == 'menu' else '进入选关前退回'
                        self.progress(0, '%s%s，重新从奖励卡进入', self.name, reason)
                        self.return_home(frame)
                        self.pause(3)
                        continue
                    frame = self.enter(frame, practice, retry=retry)
                except RaidUnavailable as error:
                    if self.rejoin_only:
                        raise
                    if retry or self.can_reopen(error.frame):
                        retry = True
                        self._resume_only = True
                        self.progress(0, '%s，返回主页后从奖励卡重新核对原挑战', error)
                        self.return_home(error.frame)
                        self.pause(3)
                        continue
                    if self.formal and not self._resume_only and error.frame.page == self.frame_type.selected_page:
                        # 已选中却没弹出确认框，不能当作选项缺失。重新进入后再核实是否已开启。
                        self.progress(0, '%s已选中，未确认开启挑战，返回主页从奖励卡重进', self.name)
                        self.return_home(error.frame)
                        self.pause(3)
                        continue
                    self.progress(0, f'{self.name}{error}，跳过本次团本。请确认角色已达 {self.level} 级并已解锁该副本')
                    self.return_home(error.frame)
                    return 'skipped'
            if self.rejoin_only and (frame is None or frame.page or not frame.stage):
                raise VisualError(f'{self.name}未回到原战场，不再匹配新队伍')
            if frame is None:
                if retry or (self.formal and self._resume_only):
                    retry = True
                    self.progress(0, f'{self.name}未能续入原挑战，稍后从奖励卡重新核对')
                    self.pause(3)
                    continue
                return 'skipped'
            self._resume_only = True
            if frame.page == 'missions':
                frame = read_missions(self, frame)
                if frame.page in ('missions', 'completed'):
                    return self.claim_final(frame, practice)
            self._checking_entry = False
            if frame.page == 'teams' and self.difficulty and self.member is None:
                # 直接从任务面板接手十二人本时还没读过本号昵称，先回主页确认身份。
                result = self.recover(frame)
            elif frame.page == 'teams' or (practice and retry and frame.page == 'member'):
                result = self.match(seconds, frame)
            elif frame.page in (*self.entry, 'expired_room'):
                result = self.recover(frame)
            elif practice and not frame.page and frame.stage:
                result = frame
            else:
                raise VisualError(f'未进入{self.name}组队大厅')
            del frame
            if result is None:
                reason = '组队未成功'
            else:
                if result.page not in ('missions', 'completed') and not result.victory:
                    result = self._fight()
                if result.victory:
                    return self.finish(practice)
                ready = result.page == 'completed' or (result.page == 'missions' and result.final_claim)
                pending = result if ready else self.recover(result)
                if pending is not None:
                    return self.claim_final(pending, practice)
                reason = '战斗失败或提前退回大厅'
                if self.last_room is not None:
                    self.avoided.add(self.last_room)
                del result
            if self.rejoin_only:
                raise VisualError(f'{self.name}续战后{reason}，不再匹配新队伍')
            # 首次进本之后始终只续原挑战。换房、掉回大厅、战斗失败都不重置用券资格。
            retry = True
            self.progress(0, f'{self.name}%s，从奖励卡重新进入，任务剩余 %.0f 秒',
                          reason, stage_timeout(TEAM_RAID_TIMEOUT_SECONDS))

    def claim_final(self, frame, practice):
        if practice:
            raise VisualError('练习中出现正式通关奖励，停止匹配，未领奖')
        self._outcome = 'claimed'
        self.collect(frame)
        return 'claimed'
