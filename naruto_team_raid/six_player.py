"""六人团本共用的战斗结束判断，具体移动和出招由各关卡决定。"""
import cv2

from naruto_daily.common.visual import VisualError
from .combat import Combat, SKILLS
from .vision import live_frames


def active_hud(frame):
    """队标和奥义点仍亮着，排除整场黑屏或镜头切换时的全局压暗。"""
    number = cv2.inRange(frame.hsv[32:69, 13:50], (14, 106, 130), (40, 255, 255))
    chakra = cv2.inRange(frame.hsv[56:72, 108:174], (80, 30, 56), (134, 255, 255))
    return cv2.countNonZero(number) >= 132 and cv2.countNonZero(chakra) >= 590


def fallen_before_return(frame, *, faint_slot=False):
    """倒地回营前地图和箭头仍在。头像压暗且血条确实清空时，核对亮着的队标和奥义点。"""
    face = frame.hsv[28:66, 55:82, 2]
    if face.max() > 72 or face.std() < 5:
        return False
    hp = frame.bgr[41:48, 112:228]
    if faint_slot:
        # 轮墓首房的空槽偏灰。放宽红底色差前，要求头像仍有纹理、
        # 血条连同最左侧几列都处于暗部，压缩后只剩一个亮点也保留出招。
        if face.max() > 60 or face.mean() < 12 or frame.bgr[41:48, 108:228].max() > 51:
            return False
    elif hp.max() > 115:
        # 伤害飘字的白边会压住空槽末端。只忽略最右四列中逐行连到槽外的灰白亮边，
        # 血条起点的一点残血、孤立亮点或带颜色的亮点都保留出招。
        edge = frame.hsv[41:48, 224:229]
        bright = edge[:, :, 2] > 115
        if (frame.bgr[41:48, 108:224].max() > 115 or (edge[:, :, 1][bright] > 80).any()
                or (bright[:, :-1] & ~bright[:, 1:]).any()):
            return False
    # 空槽仍有暗红底色。黑屏、特效遮罩或剩余一小截亮血都不据此停手。
    blue, green, red = cv2.split(hp)
    gap = 3 if faint_slot else 5
    if ((red > blue + gap) & (red > green + gap)).mean() < .60:
        return False
    return active_hud(frame)


class SixPlayerBattle(Combat):
    stage = None

    def actionable(self, frame, stage, pos):
        return frame.attack_button or frame.has('guide', .63) or frame.has('members', .70)

    def waiting_for_room(self, frame):
        return False

    def room_entry_denied(self, frame):
        return False

    def run(self):
        last_seen = self.clock()
        stage_end = 0
        reported_wait = False
        denied = False
        last_exit = None
        dismissed_load = False
        with live_frames(self.raid) as frame, self.client.battle_taps(SKILLS) as tap:
            while self.observing_battle(last_seen, 90):
                f = self.raid.dismiss_collection(frame(), wait_for_result=True)
                if self.wait_for_network(f):
                    last_exit = None
                    continue
                if f.victory:
                    return f
                if f.page == 'update_required':
                    raise VisualError('游戏要求重启更新，暂停团本')
                if f.page == 'disband':
                    raise VisualError('检测到解散团队确认框，停止点击')
                stage = f.stage
                # 只在已开战的两次房间之间处理。弹窗延迟消失时不连点，也不延长战斗期限。
                if self.stage and not denied and not stage and not f.page and f.room_load_failed:
                    if last_exit == 'room_load_failed' and not dismissed_load:
                        self.raid.progress(self.stage + 1, '%s进战斗失败，退出本次加载后重新确认地图', self.raid.name)
                        self.raid.tap(715, 506)
                        dismissed_load = True
                    else:
                        self.raid.pause(.5)
                    last_exit = 'room_load_failed'
                    continue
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
                if not denied and self.room_entry_denied(f):
                    denied = True
                    if not self.stage or (stage and stage > self.stage):
                        stage_end = self.clock() + 10 * 60
                    self.raid.progress((stage or self.stage or 1) + 1,
                                       '%s复活次数已用完，无法进入其他房间，停止寻门等待结算', self.raid.name)
                if denied:
                    # 提示会闪退。只保留原阶段的等候期限，不再走位、出招或点跳过。
                    # 离开地图后不续期，留给上面的掉线、失败和退回大厅判断。
                    if self.clock() < stage_end and f.page is None and (stage or f.has('map', .68)):
                        last_seen = self.clock()
                        self.network_notice = None
                    self.raid.pause(.8)
                    continue
                if self.stage and stage and stage < self.stage:
                    self.raid.pause(.3)
                    continue
                if not stage:
                    room_wait = self.waiting_for_room(f)
                    if not room_wait and f.has('skip', .89) and not f.has('confirm') and not f.has('cancel'):
                        self.raid.tap(1285, 68)
                    elif ((self.stage == 3 or room_wait) and self.clock() < stage_end
                          and f.page is None and f.attack_button
                          and f.orange_x(1393, 38) and not f.has('confirm') and not f.has('cancel')):
                        # 过门提示和末阶段缺图期间只等小地图或结算，不点技能或右上角的叉。
                        if room_wait and not reported_wait:
                            self.raid.progress(self.stage + 1, '%s等待进入下个房间，暂停操作', self.raid.name)
                            reported_wait = True
                        last_seen = self.clock()
                        self.raid.pause(.8)
                    else:
                        self.raid.pause(.35)
                    continue
                pos = f.tile(stage)
                if pos is None or not self.actionable(f, stage, pos):
                    self.raid.pause(.3)
                    continue
                last_seen = self.clock()
                self.network_notice = None
                self.raid.fought = True
                dismissed_load = False
                if stage != self.stage:
                    # 从首次确认本阶段开始计时。再次过门或短暂恢复小地图都不能续期。
                    stage_end = last_seen + 10 * 60
                reported_wait = False
                self.step(f, stage, pos, tap)
        self.check_network_timeout()
        if denied:
            raise VisualError(f'{self.raid.name}复活次数已用完，等待结算超时，未确认通关')
        if reported_wait:
            raise VisualError(f'{self.raid.name}等待进入下个房间后长时间未恢复战斗，未确认通关')
        raise VisualError(f'{self.raid.name}长时间没有可操作的战斗画面，未确认通关')
