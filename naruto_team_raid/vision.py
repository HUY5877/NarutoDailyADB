"""只读游戏画面。识别坐标为 1440×810，触控坐标为 1920×1080。"""
from contextlib import ExitStack, contextmanager
from functools import cached_property, lru_cache
from pathlib import Path
from time import monotonic
from typing import NamedTuple

import cv2
import numpy as np

from naruto_daily.common.adb_client import AdbClient
from naruto_daily.common.battle_result import failure_banner_visible
from naruto_daily.common.ldplayer_capture import open_frames
from . import RaidGameExited
from .capture import read_screen
from .room_names import room_closed_notice


def stocking_choice(bgr):
    """团本登录使用原始分辨率。只识别五只圣诞袜全部落定的选择页。"""
    if bgr is None or bgr.shape[:2] != (1080, 1920):
        return False
    for x, y in ((320, 425), (960, 430), (1585, 430), (604, 710), (1284, 710)):
        # 袜子会左右晃动。每只都要同时看到白色袜口、红色主体和白色脚尖。
        area = bgr[y-138:y+76, x-82:x+102]
        red = cv2.inRange(area[70:], (0, 0, 155), (95, 95, 255))
        if not 4800 <= cv2.countNonZero(red) <= 9000:
            return False
        white = cv2.inRange(area, (180, 190, 205), (255, 255, 255))
        if cv2.countNonZero(white[:70]) < 2300 or cv2.countNonZero(white[146:, 82:]) < 1100:
            return False
    return True


# markers.npz 仅包含局部界面标记的二值掩码。位置为裁剪框左上角，宽高取自掩码。
# 更新时用 INTER_AREA 缩小、灰度 > 137，保存 uint8 的 0/1。
# ring、glow、scroll_gold、scroll_paper、red_cross 使用 feet、scrolls、defeated 里的 HSV 颜色范围。
# roshi_water 仅取回复点上水字和火苗的白色部分，三个通道均不低于 210。
# war_fire_sign 使用金角追踪火球在角色头顶标出的橙色“火”字。
# squad_auto_close 为暗色结算画面的“秒后自动关闭界面”，灰度 > 53，不含变化的秒数。
# room_captain_flag 取第三队首位的红旗，其他席位按 SquadFrame.captain_at 偏移。
ORIGINS = {
    'ninja': (816, 343), 'rewards': (1345, 410), 'hall': (1346, 187),
    'hall_left': (649, 187),
    'hall_detail': (995, 67), 'hall_gear': (1351, 721), 'hall_rank': (661, 263),
    'match_success': (654, 384),
    'menu': (99, 49), 'selected': (111, 451), 'challenge': (1209, 584),
    'tickets': (636, 725), 'zero_ticket': (794, 725), 'one': (794, 725), 'two': (794, 725),
    'level_below': (480, 384), 'system_locked': (760, 384),
    'active': (1054, 372), 'story': (1030, 199), 'question': (525, 318),
    'squad_active': (1221, 395),
    'cost': (530, 362), 'confirm': (539, 484), 'cancel': (804, 483),
    'no_reward': (474, 334), 'exit_team': (604, 349), 'title': (24, 23),
    'start': (1282, 719), 'more': (963, 759), 'exit': (1282, 719),
    'full': (925, 19), 'six': (714, 93), 'prepare': (562, 148),
    'ready': (676, 652), 'ninja_confirm': (433, 319), 'proceed': (540, 485),
    'skip': (1241, 48), 'victory': (491, 32), 'clear_time': (608, 136),
    'back': (53, 737), 'mission': (439, 147), 'ten': (572, 148),
    'claim': (802, 292), 'claim_dialog': (441, 318), 'collect': (499, 483),
    'completed': (560, 356), 'first': (616, 84), 'second': (616, 84),
    'third': (616, 84), 'map': (1113, 84), 'revive': (645, 118),
    'revives_exhausted': (454, 381), 'room_entry_denied': (813, 381),
    'guide': (1316, 514), 'split': (1162, 12), 'warning': (544, 171),
    'scroll': (365, 508), 'room_id': (48, 15), 'room_captain_flag': (52, 410),
    'home_fixed': (913, 18), 'ring': (334, 592), 'glow': (327, 708),
    'disband': (604, 349), 'ninja_stable': (439, 318), 'members': (1323, 645),
    'scroll_gold': (984, 467), 'scroll_paper': (102, 679), 'red_cross': (817, 684),
    'raid_defeat': (498, 128), 'raid_expired': (561, 369),
    'raid_timeout': (497, 338), 'squad_damage': (62, 348),
    'queue_button': (929, 643), 'ad_search': (715, 330), 'ad_watch': (715, 330),
    'twelve': (706, 94), 'zero_damage': (169, 482), 'ad_title_search': (425, 16),
    'kinkaku_beast': (692, 6), 'kinkaku': (638, 7), 'ginkaku': (731, 7),
    'phase_1': (141, 13), 'phase_2': (141, 13), 'phase_3': (141, 13), 'phase_4': (141, 13),
    'phase_time': (225, 13), 'phase_done': (579, 333), 'phase_ok': (616, 477),
    'gameplay_tab': (33, 384), 'send_message': (799, 732),
    'pain_abilities': (545, 7), 'pain_health': (525, 6),
    'pain_preta': (1229, 304), 'pain_human': (877, 395),
    'pain_beat': (998, 162), 'pain_first_asura': (483, 180),
    'pain_first_animal': (618, 365),
    'pain_deva': (828, 281), 'pain_naraka': (181, 272),
    'pain_asura': (565, 334), 'pain_animal': (933, 438),
    'squad_digit_1': (993, 310), 'squad_digit_2': (262, 529),
    'squad_digit_3': (597, 389), 'squad_digit_4': (286, 413),
    'squad_settling': (564, 181), 'squad_auto_close': (642, 752),
    'squad_pause': (1380, 16), 'squad_clock': (36, 282),
    'squad_objective': (469, 12), 'squad_stats': (1325, 635),
    'squad_switch': (1325, 735), 'squad_column': (16, 54),
    'war_delay': (630, 385), 'war_delay_15': (571, 387),
    'war_delay_10': (571, 387), 'war_delay_9': (579, 387),
    'war_delay_8': (579, 387),
    'war_zetsu': (670, 4), 'war_swords': (506, 6), 'war_fuguki': (778, 132),
    'war_charge': (499, 174), 'war_gourd': (450, 173),
    'war_fireball': (287, 192), 'war_fire_sign': (438, 94),
    'war_puppet_hint': (868, 173), 'war_puppet_fire': (667, 173), 'war_puppet_wind': (667, 173),
    'war_wind_unit': (1159, 19),
    'war_scroll_edge': (690, 546),
    'war_zabuza': (1015, 150), 'war_ameyuri': (1248, 149),
    'war_mangetsu': (603, 168), 'war_asuma': (332, 176),
    'war_gold': (1091, 194), 'war_silver': (559, 192),
    'war_beast': (711, 84), 'war_busy_gold': (201, 99),
    'war_busy_silver': (201, 99),
    'room_expired': (565, 337), 'raid_new_version': (435, 337),
    'raid_system_version': (430, 372),
    'reconnect_title': (437, 336), 'reconnect_question': (437, 376),
    'server_timeout': (580, 341), 'timeout_exit': (635, 486),
    'room_load_title': (655, 190), 'room_load_failed': (531, 333), 'room_load_exit': (668, 480),
    'existing_raid': (437, 316), 'raid_return': (681, 363),
    'beast_hosts_header': (479, 13), 'beast_tails_header': (479, 13),
    'beast_statue_header': (640, 11), 'beast_utakata': (493, 129),
    'beast_fu': (723, 217), 'beast_roshi': (1204, 175),
    'beast_han': (422, 191), 'beast_yagura': (920, 260),
    'beast_yugito': (476, 297), 'beast_songoku': (271, 416),
    'beast_saiken': (632, 442), 'beast_isobu': (709, 382),
    'beast_mask': (903, 365), 'beast_chomei': (1252, 341),
    'beast_back': (393, 134), 'beast_head': (793, 71),
    'beast_trunk': (1076, 268), 'beast_mask_final': (596, 355),
    'beast_parts_locked': (390, 384),
    'beast_shura_mission': (555, 148),
    'squad_not_captain': (620, 380), 'squad_wait_captain': (570, 383),
    'four_beasts': (604, 12),
    'statue_trunk_bar': (629, 710), 'statue_exhausted': (453, 181),
    'statue_back_bar': (705, 709), 'statue_back_left': (510, 179),
    'statue_back_center': (510, 179), 'statue_back_right': (510, 179),
    'statue_leg_left': (1242, 20), 'statue_leg_right': (1242, 20),
    'white_mask_bar': (706, 708),
    'six_hosts': (605, 10), 'masked_man': (626, 6), 'battle_notice': (438, 300), 'battle_notice_ok': (610, 473),
    'mask_reset': (478, 336),
    'roshi_burn': (688, 142), 'roshi_recovery': (542, 194), 'roshi_water': (652, 488),
    'tail_ground_fire': (731, 182),
    'isobu_claw': (8, 540), 'isobu_guard': (465, 174), 'isobu_tail_tip': (216, 57),
    'limbo_one': (539, 10), 'limbo_two': (695, 21), 'limbo_three': (543, 7),
    'limbo_ghost': (994, 179), 'limbo_zetsu': (994, 179),
    'limbo_gate_left': (6, 302), 'limbo_gate_right': (850, 302),
    'limbo_gate_up': (6, 330), 'limbo_gate_down': (6, 638),
    'limbo_ghost_health': (793, 688), 'limbo_room_wait': (595, 182),
    'limbo_result': (511, 24), 'limbo_blocked': (367, 388), 'limbo_empty': (795, 127),
    'limbo_mission': (576, 148), 'limbo_question': (535, 318), 'limbo_selected': (116, 548),
    'limbo_story': (1030, 199), 'limbo_title': (19, 18),
    'pain_selected': (121, 173), 'pain_story': (1034, 199), 'pain_title': (19, 29),
    'war_selected': (121, 269), 'war_story': (1034, 199), 'war_title': (19, 29),
    'beast_selected': (121, 359), 'beast_story': (1034, 199), 'beast_title': (19, 29),
    'war_result': (665, 29), 'beast_result': (665, 29),
    'squad_normal': (320, 36), 'squad_shura': (320, 36),
    'squad_guide': (85, 298), 'squad_guide_page': (1269, 623),
    'war_seal': (426, 317), 'war_proceed': (535, 484),
    'squad_lives': (422, 607), 'squad_full_lives': (668, 610), 'squad_four_of_five': (668, 610),
    'squad_five_of_five': (668, 610), 'squad_revive': (873, 602),
}

# 阶段 -> 小地图左上角、格子间距、列数、行数
GRIDS = {1: (1011, 123, 65, 3, 2), 2: (1017, 119, 62, 3, 4), 3: (889, 118, 62, 5, 5)}


@lru_cache(maxsize=1)
def markers():
    with np.load(Path(__file__).with_name('markers.npz'), allow_pickle=False) as data:
        return dict(data)


def _has_ad_label(area, *, small=False):
    for name in ('ad_search', 'ad_watch'):
        marker = markers()[name]
        if small:
            # 十二人房的昵称约为原字号的 84%。队名和原始素材保持不变。
            marker = cv2.resize(marker, (63, 26), interpolation=cv2.INTER_AREA)
        if cv2.matchTemplate(area, marker, cv2.TM_CCOEFF_NORMED).max() >= .79:
            return True
    return False


@contextmanager
def live_frames(raid):
    """同一局复用截图通道，每次读取新画面。自定义客户端保留自己的前台校验。"""
    client = raid.client
    if type(client) is not AdbClient:
        yield raid.frame
        return
    if getattr(raid, '_read_frame', None) is not None:
        yield raid._read_frame
        return
    frame_type = getattr(raid, 'frame_type', Frame)
    with ExitStack() as stack:
        reader = stack.enter_context(open_frames(client.adb_path, client.serial))
        worked = False
        retry_at = None
        probe_at = 0

        def read(*, verify_action=False):
            nonlocal reader, worked, retry_at, probe_at
            if reader is not None and reader.failed:
                # 停帧已经用 ADB 复核过。首次取图也失败时先等 15 秒，避免每帧启动一次进程。
                stack.close()
                reader = None
                retry_at = 0 if worked else monotonic() + 15
                worked = False
            if retry_at is not None and monotonic() >= retry_at:
                reader = stack.enter_context(open_frames(client.adb_path, client.serial))
                retry_at = None
            frame = frame_type.capture(client, reader)
            # 正常取图时不查进程。原生通道中断且复核画面也认不出时，区分转场和游戏退出。
            if ((reader is None or reader.failed or reader.was_black) and client.game_package
                    and monotonic() >= probe_at and not frame.page and not frame.stage):
                probe_at = monotonic() + 10
                if client.game_running() is False:
                    raid.pause(.5)
                    if client.game_running() is False:
                        raise RaidGameExited('团本游戏进程已退出，已停止取图和输入')
                    return frame_type.capture(client)
            if reader is not None and not reader.failed:
                worked = True
                # 消耗、退队和领奖不能只依据原生通道。黑帧已经由 ADB 复核过。
                if (verify_action and not reader.was_black
                        and frame.page in ('cost', 'free', 'leave', 'expired_room', 'missions', 'collect')):
                    return frame_type.capture(client)
            return frame

        raid._read_frame = read
        try:
            yield read
        finally:
            raid._read_frame = None


class RaidMenu(NamedTuple):
    selected: int
    highest: int


class Frame:
    # 扣券提示、任务标题、组队大厅和选择页都按同一个副本识别。
    selected_page = 'ten'
    question_label = 'question'
    mission_label = 'ten'
    lobby_label = 'title'
    selected_label = 'selected'
    story_label = 'story'

    def __init__(self, bgr):
        self.bgr = bgr
        self.mask = np.uint8(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) > 137)

    @classmethod
    def capture(cls, client, reader=None):
        return cls(read_screen(client, reader, size=(1440, 810)))

    @cached_property
    def hsv(self):
        return cv2.cvtColor(self.bgr, cv2.COLOR_BGR2HSV)

    def locate(self, name, region=None):
        marker = markers()[name]
        h, w = marker.shape
        if region is None:
            x, y = ORIGINS[name]
            region = x - 6, y - 6, x + w + 6, y + h + 6
        x, y, x2, y2 = region
        scores = cv2.matchTemplate(self.mask[y:y2, x:x2], marker, cv2.TM_CCOEFF_NORMED)
        _, score, _, (dx, dy) = cv2.minMaxLoc(scores)
        return score, (x + dx + w // 2, y + dy + h // 2)

    def has(self, name, minimum=.80):
        return self.locate(name)[0] >= minimum

    @property
    def challenge_active(self):
        return self.has('active')

    @property
    def ticket_count(self):
        if self.has('tickets'):
            if self.has('one', .90):
                return 1
            if self.has('two', .90):
                return 2
            if self.has('zero_ticket', .90):
                return 0

    @property
    def level_blocked(self):
        # 提示中间是关卡等级。只比对两边的「等级未达到」和「系统暂未开启」。
        return self.page == self.selected_page and self.has('level_below', .88) and self.has('system_locked', .88)

    @cached_property
    def raid_menu(self):
        """读取高亮行和连续列表的末行。末行只表示可见范围，不能据此推算角色等级。"""
        if self.page not in ('menu', self.selected_page) or not self.has('challenge'):
            return None
        selected = highest = None
        ended = False
        for level, label in ((110, 'pain_selected'), (130, 'war_selected'), (140, 'beast_selected'),
                             (150, 'selected'), (160, 'limbo_selected')):
            y = ORIGINS[label][1]
            # 未选中行的文字约有 1000 个亮点。空行偶尔飘过金色光点。
            count = cv2.countNonZero(self.mask[y:y + 60, 121:247])
            if count < 120:
                ended = True
                continue
            if ended or count < 600:
                return None
            highest = level
            if self.has(label):
                if selected is not None:
                    return None
                selected = level
        return RaidMenu(selected, highest) if selected is not None else None

    def find(self, name, region, minimum=.80):
        score, point = self.locate(name, region)
        return point if score >= minimum else None

    def orange_x(self, x, y):
        area = self.hsv[y - 23:y + 22, x - 31:x + 31]
        return cv2.countNonZero(cv2.inRange(area, (0, 175, 166), (18, 255, 255))) > 370

    def _home_icon(self, name, *, dim=False):
        x, y = ORIGINS[name]
        icon = markers()[name]
        h, w = icon.shape
        region = self.mask[y-6:y+h+6, x-6:x+w+6]
        if dim:
            area = self.bgr[y-6:y+h+6, x-6:x+w+6]
            region = np.uint8(cv2.cvtColor(area, cv2.COLOR_BGR2GRAY) > 35)
        # 夜景和烟花会改变货币图标周边的亮度。保留图标中央的斜纹，仍需右侧奖励标识。
        if name == 'home_fixed':
            return cv2.matchTemplate(region[6:-6, 6:-6], icon[9:48, 8:43], cv2.TM_CCOEFF_NORMED).max() > .90
        return cv2.matchTemplate(region, icon, cv2.TM_CCOEFF_NORMED).max() >= .70

    @cached_property
    def home_bar(self):
        return self.has('rewards', .7) and (self.has('home_fixed') or self._home_icon('home_fixed'))

    @cached_property
    def small_ninja(self):
        """不同主场景的竖牌大小不同，最终章的入口还靠近底栏。只在已确认的主页查找。"""
        if not self.home_bar:
            return 0, None
        return self._small_ninja_in(self.mask[160:685, 30:1390])

    @staticmethod
    def _small_ninja_in(area):
        best = 0, None
        for w, h in ((34, 119), (32, 114), (31, 108)):
            label = cv2.resize(markers()['ninja'], (w, h), interpolation=cv2.INTER_AREA)
            scores = cv2.matchTemplate(area, label, cv2.TM_CCOEFF_NORMED)
            _, score, _, (x, y) = cv2.minMaxLoc(scores)
            if score > best[0]:
                best = score, (30 + x + w // 2, 160 + y + h // 2)
                if score >= .76:
                    break
        return best

    @cached_property
    def ninja(self):
        score, point = self.locate('ninja', (30, 160, 1390, 600))
        if score >= .76:
            return point
        # 待机动画可能遮住「挑战」两个字。仅在已核实的主页复查同一位置的「忍者」。
        if score >= .48 and self.home_bar:
            x, y = point
            label = markers()['ninja']
            top = label[:len(label) // 2]
            x0, y0 = x - label.shape[1] // 2, y - len(top)
            region = self.mask[y0:y, x0:x0 + label.shape[1]]
            if cv2.matchTemplate(region, top, cv2.TM_CCOEFF_NORMED)[0, 0] >= .85:
                return x, y - len(top) // 2
        score, point = self.small_ninja
        if score >= .76:
            return point

    @cached_property
    def hall(self):
        if self.orange_x(1393, 38):
            sign = self.find('hall', (0, 130, 1440, 490), .74)
            if sign:
                return sign
            # 被移出团队后，别人的称号会盖住右侧牌子下半截。复查固定位置的「团队」。
            top = markers()['hall'][:57]
            if cv2.matchTemplate(self.mask[180:252, 1338:1396], top, cv2.TM_CCOEFF_NORMED).max() > .78:
                return 1366, 216
            if self.hall_board:
                return self._covered_sign() or self.hall_lower

    @cached_property
    def hall_lower(self):
        """其他玩家的称号盖住前三字时，按榜单位置核实末字和牌匾的三条金边。"""
        if not self.hall_board or not self.orange_x(1393, 38):
            return
        bx, by = self.hall_board
        x, y = bx + 308, by + 120
        if abs(by - 67) > 4 or x < 4 or x + 44 > self.mask.shape[1]:
            return
        last = markers()['hall'][84:]
        view = self.mask[y+84:y+114, x:x+41]
        if cv2.matchTemplate(view, last, cv2.TM_CCOEFF_NORMED)[0, 0] < .88:
            return
        trim = cv2.inRange(self.hsv[y+84:y+120, x-4:x+44], (10, 60, 60), (37, 255, 255))
        if (cv2.countNonZero(trim[:30, :4]) >= 52 and cv2.countNonZero(trim[:30, -5:]) >= 36
                and cv2.countNonZero(trim[32:35]) >= 100):
            return x + 20, y + 99

    @cached_property
    def hall_board(self):
        # 走到右侧时排行榜左半边已经出屏，只剩“详情”。和设置按钮一起确认位置。
        if self.has('hall_gear', .76):
            # 先看完整的“详情”图标。其右半边可能与横幅重叠。
            detail = self.find('hall_detail', (0, 52, 1440, 138), .81)
            if detail:
                return detail[0] - 1, detail[1] - 22
            label = markers()['hall_detail'][:, -46:]
            _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(
                self.mask[60:121, :100], label, cv2.TM_CCOEFF_NORMED))
            if score > .84:
                return x, y + 60
            # 顶部公告可能完全挡住「详情」。用榜单下沿的第一名图标还原同一个锚点，
            # 后面仍需按相对位置确认「团队副本」的字形，不能直接点推算的坐标。
            rank = self.find('hall_rank', (0, 229, 751, 341), .90)
            if rank:
                return rank[0] + 349, rank[1] - 221

    def _covered_sign(self):
        # “详情”到牌子左上角的相对距离不随镜头左右移动。仍须能看清“团”或两段笔画。
        x, y = self.hall_board
        x, y = x + 308, y + 120
        label = markers()['hall']
        view = self.mask[y:y + len(label), x:x + label.shape[1]]
        if view.shape != label.shape:
            return

        def score(start, end):
            return cv2.matchTemplate(view[start:end], label[start:end], cv2.TM_CCOEFF_NORMED)[0, 0]

        if score(0, 57) > .78:
            return x + 20, y + 29
        # 称号从下方盖住「团」的左下笔画时，额外确认上半字形，仍须保留下缘笔画。
        if score(18, 26) > .60 and (score(0, 26) > .78 or (score(0, 26) > .72 and score(0, 19) > .76)):
            return x + 20, y + 14
        if score(0, 19) > .63 and score(48, 71) > .80:
            return x + 20, y + 57
        if score(36, 57) > .82 and score(0, len(label)) > .34:
            return x + 20, y + 46

    @property
    def queued(self):
        # 大厅排队计时器右上的红叉。进场公告能盖住字样，但盖不住叉的上半截。
        cross = cv2.inRange(self.bgr[24:66, 808:872], (0, 32, 155), (121, 171, 255))
        return cv2.countNonZero(cross) > 125

    @cached_property
    def room_code(self):
        # 转场时整行会平移。按「团队ID」的实际中心定位右侧八位数字。
        _, (x, y) = self.locate('room_id')
        digits = self.mask[y - 8:y + 14, x + 58:x + 157]
        if np.count_nonzero(digits) > 140:
            return tuple(int.from_bytes(np.packbits(part).tobytes(), 'big')
                         for part in np.array_split(digits, 8, axis=1))

    def confirms_disband(self, host):
        """弹窗会压暗背景。逐位核对原房号和团长的开始按钮，不用亮度阈值。"""
        if self.page != 'disband' or self.stage or host.page != 'host':
            return False
        _, (x, y) = host.locate('room_id')
        digits = np.s_[y - 8:y + 14, x + 58:x + 157]
        start = np.s_[719:758, 1282:1375]
        return (cv2.matchTemplate(self.bgr[start], host.bgr[start], cv2.TM_CCOEFF_NORMED)[0, 0] > .94
                and all(cv2.matchTemplate(current, previous, cv2.TM_CCOEFF_NORMED)[0, 0] > .94
                        for current, previous in zip(np.array_split(self.bgr[digits], 8, axis=1),
                                                     np.array_split(host.bgr[digits], 8, axis=1))))

    @cached_property
    def twelve_seats(self):
        # 人数常被进场公告挡住。检查最左列两张卡的完整昵称和战力，兼容短昵称和空位。
        return any(np.count_nonzero(self.mask[y:y + 54, 133:283]) > 140 for y in (313, 579))

    @cached_property
    def squad_occupancy(self):
        # 十二人房顶部的人数可能被公告挡住。空座没有卡片下方的昵称和战力。
        if not self.twelve_seats:
            return 0
        return sum(cv2.countNonZero(self.mask[y:y + 51, x:x + 130]) > 145
                   for y in (316, 582) for x in (146, 361, 576, 828, 1043, 1258))

    @property
    def advertising(self):
        # 只查队名和两排昵称，不扫进场公告和世界消息。
        # 队名为金色，二值化后笔画比白色昵称细。只对完整的“抖音搜”提前退队。
        title = self.mask[10:55, 409:577]
        if _has_ad_label(title) or cv2.matchTemplate(
                title, markers()['ad_title_search'], cv2.TM_CCOEFF_NORMED).max() >= .84:
            return True
        if self.twelve_seats:
            return any(_has_ad_label(self.mask[y:y + 40, 132:1400], small=True) for y in (305, 571))
        return any(_has_ad_label(self.mask[y:y + 47, 370:1245]) for y in (321, 600))

    def ticket_prompt(self):
        return self.has(self.question_label, .89) and self.has('cost', .92)

    def single_ticket(self):
        """长句相似不足以证明末尾为 ×1。按本帧整行的实际位置单独复核乘数和空白。"""
        template = markers()['cost']
        h, w = template.shape
        score, (cx, cy) = self.locate('cost')
        if score < .92:
            return False
        x, y = cx - w // 2, cy - h // 2
        row = self.mask[y:y+h, x:x+w]
        for left, threshold in ((354, .85), (370, .82)):
            if cv2.matchTemplate(row[:, left:], template[:, left:], cv2.TM_CCOEFF_NORMED)[0, 0] < threshold:
                return False
        # 防止只看到两位数的首位。保留字形外沿的两像素描边。
        return bool(self.mask[y+4:y+h-5, x+w+2:x+w+24].mean() >= .98)

    def verified_cost(self):
        return self.single_ticket() and self.has(self.question_label, .89)

    def mission_title(self):
        return self.has(self.mission_label)

    def text_input_open(self):
        # 输入时地图和技能键都还在。检查底部白色输入条和右下角的深色「确定」，排除全屏白光。
        button = self.bgr[767:787, 1381:1422, 1]
        if not 45 < np.count_nonzero(button < 110) < 230:
            return False
        bar = self.bgr[751:807:3, ::5]
        return np.mean(np.all(bar > 240, axis=2)) > .84

    @cached_property
    def existing_raid_prompt(self):
        """跨档重连的单按钮提示「还有一个其他副本正在进行中，是否返回？」。"""
        return (self.has('existing_raid', .90) and self.has('raid_return', .88)
                and not self.has('cancel') and not self.has('confirm')
                and self.find('confirm', (655, 466, 790, 553), .86) is not None)

    @cached_property
    def reconnect_prompt(self):
        """安卓系统白底「重连提示」。只报告弹窗，不代选重登或继续。"""
        if cv2.countNonZero(self.mask[412:438, 440:1000]) < 14000:
            return False
        # 同时核对「重登」和「继续」所在位置的青色字，排除白光和单按钮弹窗。
        hsv = cv2.cvtColor(self.bgr[448:477, 879:1007], cv2.COLOR_BGR2HSV)
        ink = cv2.inRange(hsv, (74, 42, 79), (99, 255, 255))
        if min(cv2.countNonZero(ink[:, :52]), cv2.countNonZero(ink[:, 71:])) < 120:
            return False
        # 正文笔画很细，缩放后容易断开。用灰度对照平滑后的标题和完整问句。
        for name in ('reconnect_title', 'reconnect_question'):
            x, y = ORIGINS[name]
            template = cv2.GaussianBlur(markers()[name] * 255, (5, 5), .94)
            h, w = template.shape
            area = self.bgr[y-6:y+h+6, x-6:x+w+6]
            gray = cv2.GaussianBlur(cv2.cvtColor(area, cv2.COLOR_BGR2GRAY), (3, 3), .68)
            if cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED).max() < .87:
                return False
        return True

    @cached_property
    def server_timeout(self):
        """战斗中的「服务器响应超时！」仅提供退出战斗，不能透过弹窗操作。"""
        return self.has('server_timeout', .89) and self.has('timeout_exit', .88)

    @cached_property
    def room_load_failed(self):
        """过门时的「进战斗失败，请稍后再试」。这里的退出只关闭本次失败的加载。"""
        return (self.has('room_load_failed', .90) and self.has('room_load_exit', .89)
                and self.has('room_load_title', .88) and not self.has('cancel') and not self.has('confirm')
                and not self.has('map', .65) and not self.attack_button)

    @cached_property
    def page(self):
        """弹窗优先。只认同时出现的正文和选项，不能仅凭「确定」行动。"""
        if self.reconnect_prompt or self.text_input_open() or self.server_timeout:
            return 'notice'
        if self.has('confirm') and self.has('cancel'):
            if self.ticket_prompt():
                return 'cost'
            if self.has('no_reward', .89):
                return 'free'
            if self.has('exit_team', .89):
                return 'leave'
            if self.has('disband', .89):
                return 'disband'
            return None
        if self.has('raid_new_version', .90) or self.has('raid_system_version', .90):
            return 'update_required'
        if self.find('confirm', (655, 466, 790, 553), .86):
            if self.has('cancel') or self.has('confirm') or self.existing_raid_prompt or self.has('mask_reset', .92):
                return 'notice'
            if self.has('room_expired', .89) or (not self.timeout_confirm and room_closed_notice(self)):
                return 'expired_room'
            # 单按钮弹窗还在时不能透过它操作下方的大厅、队伍列表或房间。
            return 'notice'
        if self.has('claim_dialog', .89) and self.has('collect'):
            return 'collect'
        if self.has('mission') and self.mission_title():
            return 'missions'
        if self.has('completed'):
            return 'completed'
        if self.has('menu') and self.has('back') and self.orange_x(1345, 46):
            if self.has(self.selected_label) and self.has(self.story_label) and self.has('challenge'):
                return self.selected_page
            return 'menu'
        if self.has(self.lobby_label) and self.has('queue_button') and self.has('back'):
            return 'teams'
        room_score, (_, room_y) = self.locate('room_id')
        if room_score >= .80:
            if self.has('start') and self.has('more'):
                return 'host'
            if self.has('exit'):
                # 「匹配成功」淡出时字样已经清晰，数字却还在下移。等中心落在第 30 行再记房号。
                if room_score < .95 or (room_y != 30 and self.has('match_success', .88)):
                    return None
                return 'member'
        # 「匹配成功」横幅还在时，大厅只是进房转场，不能退出或重进。
        if self.has('match_success', .88):
            return None
        if self.hall:
            return 'hall'
        if self.orange_x(1393, 38):
            # 退队后两块入口牌可能同时被挡。排行榜详情和设置只能确认在大厅，不能当入口点。
            if self.find('hall_left', (0, 145, 950, 367), .78):
                return 'hall'
            # 入场公告会遮住「详情」，这时还可以核对排行榜底部的第一名图标。
            if self.hall_board or (self.has('hall_gear', .76) and (
                    self.find('hall_detail', (0, 52, 1440, 138), .72)
                    or self.find('hall_rank', (0, 248, 1440, 329), .89))):
                return 'hall'
        if self.ninja or self.home_bar:
            return 'home'
        # 节日弹窗下的小竖牌可能被完全挡住，暗下来的货币和奖励同时出现也只表示已返回。
        if cv2.countNonZero(self.mask) < self.mask.size * .03:
            if self._home_icon('rewards', dim=True) and self._home_icon('home_fixed', dim=True):
                return 'covered_home'
            # 退回主页时节日弹窗可能先于货币栏出现。暗色小竖牌只能确认已返回，不能用于点击。
            gray = cv2.cvtColor(self.bgr[160:685, 30:1390], cv2.COLOR_BGR2GRAY)
            dim = np.uint8(gray > 35)
            score = cv2.matchTemplate(dim, markers()['ninja'], cv2.TM_CCOEFF_NORMED).max()
            if score >= .83 or (score >= .25 and self._small_ninja_in(dim)[0] >= .76):
                return 'covered_home'

    @cached_property
    def claim(self):
        return self.find('claim', (782, 270, 916, 625), .88)

    @cached_property
    def final_claim(self):
        return self.find('claim', (782, 545, 916, 625), .88)

    @cached_property
    def zero_clear_time(self):
        """超时后仍可能出现通关标题。六位数字不全时返回 None，不能用于解除零时长状态。"""
        label = self.find('clear_time', (520, 85, 960, 270), .86)
        if not label:
            return None
        x, y = label
        ink = cv2.inRange(self.hsv[y-20:y+20, x+67:x+225], (14, 90, 165), (39, 255, 255))
        digits = [(a, b, w, h) for a, b, w, h, n in cv2.connectedComponentsWithStats(ink)[2][1:]
                  if 6 <= w <= 20 and 19 <= h <= 27 and 65 <= n <= 340]
        if len(digits) != 6:
            return None
        for a, b, w, h in digits:
            # 零的中孔贯穿字高中段。六、八、九都有闭环，但孔只占一半。
            holes = cv2.connectedComponentsWithStats(cv2.bitwise_not(ink[b:b+h, a:a+w]))[2][1:]
            if not any(0 < u and u + width < w and 0 < v and v + height < h
                       and height >= .58 * h and width >= 5 for u, v, width, height, _ in holes):
                return False
        return True

    @property
    def victory(self):
        if not self.has('clear_time') or not self.has('back'):
            return False
        if self.has('victory'):
            return True
        # 「队伍 X 击败了带土三阶段」可能留在结算页，挡住标题下半部。
        title = markers()['victory']
        scores = cv2.matchTemplate(self.mask[26:70, 485:977], title[:32], cv2.TM_CCOEFF_NORMED)
        _, score, _, (dx, dy) = cv2.minMaxLoc(scores)
        if score < .90:
            return False
        gold = cv2.inRange(self.hsv[66:75, 422:1008], (12, 82, 95), (33, 255, 255))
        if np.count_nonzero(gold, axis=1).max() >= 540:
            return True
        # 通告淡出时金线先消失。仅提亮被压暗的下半部，再比对完整标题。
        x, y = 485 + dx, 26 + dy
        h, w = title.shape
        region = self.mask[y:y+h, x:x+w].copy()
        gray = cv2.cvtColor(self.bgr[y+36:y+h, x:x+w], cv2.COLOR_BGR2GRAY)
        region[36:] = gray > 104
        return cv2.matchTemplate(region, title, cv2.TM_CCOEFF_NORMED)[0, 0] >= .80

    @cached_property
    def timeout_confirm(self):
        # 「团队副本时间结束，挑战失败」为单按钮弹窗，其他阶段交接也可能有居中的确定键。
        if self.has('raid_timeout', .86):
            return self.find('confirm', (660, 475, 782, 544), .86)

    @cached_property
    def expired(self):
        """六人团失败动画可能只出现一帧，同时核对「失败」和「副本时间已结束」。"""
        def matches(name):
            x, y = ORIGINS[name]
            ref = markers()[name]
            h, w = ref.shape
            # 字幕还在淡入，按本帧的明暗分开文字和背景。
            gray = cv2.cvtColor(self.bgr[y:y+h, x:x+w], cv2.COLOR_BGR2GRAY)
            _, mask = cv2.threshold(gray, 0, 1, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
            return cv2.matchTemplate(mask, ref, cv2.TM_CCOEFF_NORMED)[0, 0] >= .81

        return matches('raid_expired') and matches('raid_defeat') and not self.has('squad_damage', .75)

    @property
    def failure(self):
        # 个人阵亡不代表全团失败。排除挑战确认弹窗和正在展开的通关动画。
        if self.has('confirm') or self.has('victory', .65) or self.has('clear_time', .65):
            return False
        if self.timeout_confirm or self.expired:
            return True
        # 三人小队倒计时归零也会显示「失败」，左侧还有小队伤害占比，全团仍可继续。
        if self.has('squad_damage', .75):
            return False
        return failure_banner_visible(cv2.cvtColor(self.bgr, cv2.COLOR_BGR2GRAY))

    @property
    def stage(self):
        if not self.has('map', .68) or not self.has('revive', .67):
            return None
        # 「第几阶段」只相差一两横，战斗特效遮字时等下一帧。
        scores = sorted((self.locate(name)[0], stage)
                        for stage, name in enumerate(('first', 'second', 'third'), 1))
        best, stage = scores[-1]
        return stage if best >= .78 and best - scores[-2][0] > .05 else None

    def tile(self, stage):
        x, y, step, cols, rows = GRIDS[stage]
        roi = self.hsv[y:y + rows * step + 3, x:x + cols * step + 3]
        gold = cv2.inRange(roi, (21, 65, 166), (39, 255, 255))
        scores = []
        for row in range(rows):
            for col in range(cols):
                left, top = col * step, row * step
                cell = gold[top:top + step + 3, left:left + step + 3]
                border = cv2.countNonZero(cell) - cv2.countNonZero(cell[8:-8, 8:-8])
                scores.append((border, (col, row)))
        scores.sort(reverse=True)
        best, position = scores[0]
        # 阶段一、二首领房的橙框会盖住一部分黄色边缘。
        minimum = 125 if stage < 3 and position == (1, 0) else 250
        return position if best > minimum and best > 1.2 * scores[1][0] else None

    @cached_property
    def attack_button(self):
        # 空房中发光的下行箭头也可能落在拳头位置。右侧仍有攻略和成员时不能出招。
        if self.has('guide', .70) or self.has('members', .75):
            return False
        area = self.bgr[603:740, 1214:1359]
        return cv2.countNonZero(cv2.inRange(area, (0, 121, 176), (142, 234, 255))) > 1420

    def defeated(self, *, split=False):
        area = self.hsv[19:80, 1284:1345] if split else self.hsv[684:755, 817:887]
        red = cv2.inRange(area, (0, 140, 140), (9, 255, 255))
        if split:
            return 300 < cv2.countNonZero(red) < 2700
        # 底部血条旁的红色技能特效不能当作头像上的击败标记。
        score = cv2.matchTemplate(red, markers()['red_cross'], cv2.TM_CCOEFF_NORMED)
        return score[0, 0] > .58

    def foot_ring_mask(self, top, bottom):
        return cv2.inRange(self.hsv[top:bottom], (87, 49, 177), (111, 255, 255))

    @cached_property
    def impact_flash(self):
        """黑白冲击特效夹着长条青光，局部既能匹配脚圈，中心也未必发白。"""
        field = self.hsv[298:758:4, ::4]
        size = field.shape[0] * field.shape[1]
        white = cv2.countNonZero(cv2.inRange(field, (0, 0, 235), (179, 32, 255)))
        if white < size * .08:
            return False
        # 黑底和白底的冲击帧交替出现。单独的白光、暗场、蓝色水面或头顶大字都不算。
        black = cv2.countNonZero(cv2.inRange(field, (0, 0, 0), (179, 255, 32)))
        return (black >= size * .08 and white + black >= size * .32
                and cv2.countNonZero(cv2.inRange(field, (85, 37, 203), (99, 255, 255))) >= size * .02)

    @cached_property
    def feet(self):
        # 自己的脚下是亮蓝圈，队友为暗蓝色。两种缩放分别匹配，避开小地图。
        blue = self.foot_ring_mask(430, 805)
        candidates = []
        for name in ('ring', 'glow'):
            shape = markers()[name]
            h, w = shape.shape
            result = cv2.matchTemplate(blue, shape, cv2.TM_CCOEFF_NORMED)
            _, score, _, (x, y) = cv2.minMaxLoc(result)
            candidates.append((score, (x + w // 2, 430 + y + h // 2)))
        score, point = max(candidates)
        return point if score > .41 else None

    def clipped_ring_on_right(self):
        # 分裂体房最右侧只剩半个光圈。避开右门和技能按钮，检查画面最后一小条。
        blue = cv2.inRange(self.hsv[450:630, 1398:], (87, 49, 177), (111, 255, 255))
        return 300 < cv2.countNonZero(blue) < 1000

    def hand_edge_ring(self, left):
        """手房外墙处只能看到半个脚圈。只取本号亮青色弧线，排除竖长的蓝门和大块特效。"""
        edge = self.hsv[450:790, :60] if left else self.hsv[450:790, -60:]
        glow = cv2.inRange(edge, (85, 37, 203), (99, 255, 255))
        x, y, w, h = cv2.boundingRect(glow)
        if (x < 22 if left else x + w > 38) and 18 <= w <= 60 and 15 <= h <= 44:
            if 120 < cv2.countNonZero(glow) < 840:
                return 450 + y + h // 2

    def left_ring_bottom(self):
        # 左门的蓝光止于 y=700 左右。角色贴边时只剩半圈，用下沿判断离门多远。
        blue = cv2.inRange(self.hsv[700:, :112], (87, 49, 177), (111, 255, 255))
        rows = np.flatnonzero(np.count_nonzero(blue, axis=1) >= 10)
        if len(rows) >= 10:
            return 700 + int(rows[-1])

    @staticmethod
    def _gate_red(gate):
        red = cv2.inRange(gate, (0, 127, 116), (10, 255, 255))
        red |= cv2.inRange(gate, (168, 127, 116), (179, 255, 255))
        return red

    @cached_property
    def first_camp_gate(self):
        """十尾一阶段营地的称号可能遮住绿箭头。双手都已清完时，再找竖直红门。"""
        gate = self.doors(1).get('up')
        if gate or self.attack_button or self.hand_present(0) or self.hand_present(2):
            return gate
        red = self._gate_red(self.hsv[375:655, 250:1250])
        # 队友站在门里会将红圈挡成几段。只连附近的断口，并要求原图仍有足够多的红色。
        joined = cv2.morphologyEx(red, cv2.MORPH_CLOSE, np.ones((41, 23), np.uint8),
                                  borderType=cv2.BORDER_CONSTANT, borderValue=0)
        gates = [(250 + int(x + w // 2), 586)
                 for x, y, w, h, area in cv2.connectedComponentsWithStats(joined)[2][1:]
                 if 54 <= w <= 150 and h >= 182 and y < 58 and area >= 6200
                 and cv2.countNonZero(red[y:y+h, x:x+w]) >= 3800]
        if len(gates) == 1:
            return gates[0]

    def split_boss_gate(self):
        # 分裂体房上方红门的箭头有时被小地图遮住，只接受一扇完整的竖门。
        red = self._gate_red(self.hsv[370:575, 100:1360])
        gates = [(100 + int(x + w // 2), 568)
                 for x, y, w, h, area in cv2.connectedComponentsWithStats(red)[2][1:]
                 if 95 <= w <= 132 and h >= 182 and area >= 9500]
        if len(gates) == 1:
            return gates[0]

    def doors(self, stage):
        # 箭头的朝向是地图方向，门本身可能在人物左边。返回脚底应到达的位置。
        green = cv2.inRange(self.hsv[245:625], (35, 70, 143), (84, 255, 255))
        green = cv2.morphologyEx(green, cv2.MORPH_CLOSE, np.ones((4, 4), np.uint8))
        doors = {}
        for x, y, w, h, area in cv2.connectedComponentsWithStats(green)[2][1:]:
            if area < 70:
                continue
            px, py = int(x + w // 2), int(y + h // 2) + 245
            normal = 14 <= w < 44 and 15 <= h <= 45 and area >= 120
            if stage == 1 and 342 < py < 386:
                # 排除左侧聊天的绿色昵称和过宽的称号。小箭头还要核对下方红门。
                if px >= 320 and 10 <= w <= 28 and 13 <= h <= 34:
                    gate = self.hsv[py + 50:py + 185, px - 56:px + 56]
                    if normal or cv2.countNonZero(self._gate_red(gate)) >= 4000:
                        doors['up'] = px, 586
                continue
            if not normal:
                continue
            if stage == 3 and 516 < py < 561:
                doors['down'] = px, 784
            elif stage == 1 and 500 <= py <= 535 and (px > 910 or px < 490):
                # 营地去另一只手的侧门比普通房间高，站在屏幕边缘时也要往上走。
                side = 'right' if px > 910 else 'left'
                doors[side] = (px + 119 if side == 'right' else px - 119), 596
            elif 560 <= py <= 590 and px > 910:
                doors['right'] = px + 119, 649
            elif 560 <= py <= 590 and px < 490:
                doors['left'] = px - 119, 649
            elif stage == 2 and not 1008 < px < 1210:
                # 空房上门箭头会上下浮动，最高处只在大约第 268 行。
                if 275 < py < 352:
                    doors['up'] = px, 568 if self.attack_button else 518
                elif (352 <= py <= 356 and self.attack_button and 16 <= w <= 28 and 23 <= h <= 33
                      and 200 <= area <= 380 and self.near_blue_door(px, 568)):
                    # 分裂体房上门箭头下浮到原范围外。核对紧邻的蓝门，避开绿色伤害数字。
                    doors['up'] = px, 568
                elif 264 <= py <= 275 and 27 <= h <= 34 and not self.attack_button:
                    doors['up'] = px, 518
        return doors

    def hand_present(self, col):
        # 被击败的手在营地小地图上变成暗色空格。
        left = 1016 + col * 65
        cell = self.hsv[206:242, left:left + 51, 2]
        return np.count_nonzero(cell > 96) > 400

    def both_hands_cleared(self):
        # 刚进另一只手的房间时，队友可能已打完。本号没有红叉，技能仍可按。
        # 只看格内下半部，避开黄色边框和右上角的队员编号，另核对中间的营地。
        row = self.hsv[219:235]
        camp = cv2.inRange(row[:, 1093:1115], (4, 74, 87), (24, 255, 240))
        # 队友刚退回营地时，编号会遮住帐篷的左半边。
        if cv2.countNonZero(camp) < 70:
            return False
        return all(cv2.countNonZero(cv2.inRange(row[:, x:x + 22], (40, 15, 18), (107, 168, 72))) > 260
                   for x in (1028, 1158))

    def cover_feet(self):
        # 十字奉火时队友也有深蓝色圆环，只有本号的脚圈还会留下明亮的青色弧线。
        if self.feet:
            x, y = self.feet
            area = self.hsv[y - 32:y + 33, max(0, x - 72):x + 73]
            if cv2.countNonZero(cv2.inRange(area, (85, 39, 224), (99, 255, 255))) >= 100:
                return self.feet

    def _scroll_paper(self, x, y):
        # 火焰、伤害数字和方向箭头都有可能命中金色轮廓，再核对卷轴中间的白色纸面。
        paper = cv2.inRange(self.hsv[y - 72:y - 4, x - 34:x + 34], (0, 0, 152), (179, 84, 255))
        shape = markers()['scroll_paper']
        return any(cv2.matchTemplate(paper, template, cv2.TM_CCOEFF_NORMED).max() >= .45
                   for template in (shape, cv2.flip(shape, 1)))

    def scrolls(self):
        marker = markers()['scroll']
        scene = self.mask[378:760, 48:1390]
        scores = np.maximum(*[cv2.matchTemplate(scene, template, cv2.TM_CCOEFF_NORMED)
                              for template in (marker, cv2.flip(marker, 1))])
        # 爆发特效会冲淡轮廓，另外检查黄色卷轴和下方的橙色光晕。
        gold = cv2.inRange(self.hsv[375:763, 47:1391], (10, 110, 165), (34, 255, 255))
        colored = markers()['scroll_gold']
        colors = np.maximum(*[cv2.matchTemplate(gold, template, cv2.TM_CCOEFF_NORMED)
                              for template in (colored, cv2.flip(colored, 1))])
        scores = np.maximum(scores, colors)
        points = []
        for _ in range(6):
            _, score, _, (x, y) = cv2.minMaxLoc(scores)
            if score < .50:
                break
            if cv2.countNonZero(gold[y + 17:y + 77, x:x + 49]) > 610 and self._scroll_paper(x + 71, y + 443):
                points.append((x + 71, y + 443))
                dy, dx = 49, 45
            else:
                # 技能键金边可能比上方卷轴得分还高。未通过纸面或颜色检查时只排除局部峰值。
                dy, dx = marker.shape[0] // 2, marker.shape[1] // 2
            scores[max(0, y - dy):y + dy, max(0, x - dx):x + dx] = 0
        return points

    def near_blue_door(self, x, y):
        area = self.hsv[max(0, y - 164):y + 15, max(0, x - 95):x + 95]
        return cv2.countNonZero(cv2.inRange(area, (90, 50, 170), (115, 255, 255))) > 2000
