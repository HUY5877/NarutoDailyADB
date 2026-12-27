"""十二人团本。分清选关难度、小队战、团队地图、切换画面和通关结算。"""
from functools import cached_property, lru_cache

import cv2
import numpy as np

from .gameplay import map_phase
from .vision import Frame, ORIGINS, markers


def _letters(mask):
    """保留描边内部的字，去掉与底色连成一片的区域。单字约 28～33 像素。"""
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    keep = (stats[:, 2] <= 35) & (stats[:, 3] <= 36) & (stats[:, 4] > 3)
    keep[0] = False
    return np.uint8(keep[labels])


@lru_cache(maxsize=4)
def _name_glyphs(label):
    # 选关时是深色字，挑战框、任务页是浅色字。下方还有等级，不能一起缩放。
    text = _letters(1 - markers()[label])[:37]
    x, y, w, h = cv2.boundingRect(text)
    return text[y:y+h, x:x+w]


def _match_text(area, template, threshold, *, characters=1):
    _, score, _, point = cv2.minMaxLoc(cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED))
    if score < threshold:
        return None
    if characters > 1:
        # 四个字里只剩三个也可能过整行阈值，必须逐字有独立证据。
        x, y = point
        height, width = template.shape
        crop = area[y:y+height, x:x+width]
        for part, expected in zip(np.array_split(crop, characters, axis=1),
                                  np.array_split(template, characters, axis=1)):
            if cv2.matchTemplate(part, expected, cv2.TM_CCOEFF_NORMED)[0, 0] < .40:
                return None
    return point


def _shura_title(area, label, *, question):
    """只在已认到扣券行或任务面板之后，核对该行副本名和修罗后缀。"""
    if label not in ('war_selected', 'beast_selected'):
        return False
    # 两个六人本的确认框共用“是否开启…的挑战”，但中间的副本名不能沿用。
    if question:
        line = markers()['limbo_question']
        left = _match_text(area, line[3:38, 10:128], .76)
        right = _match_text(area, line[4:38, 270:363], .74)
        if not left or not right or abs(left[1] - right[1]) > 4:
            return False
    glyphs = _letters(area).astype(np.float32)
    name = _name_glyphs(label).astype(np.float32)
    shura = _letters(markers()['beast_shura_mission'])[:, 115:169].astype(np.float32)
    if question:
        name = cv2.resize(name, None, fx=1.19, fy=1.16)
        shura = cv2.resize(shura, None, fx=1.19, fy=1.19)
    point = _match_text(glyphs, name, .58, characters=4)
    if not point:
        return False
    x, y = point
    width = name.shape[1]
    if question:
        if abs(x - left[0] - 128) > 7 or abs(y - left[1]) > 6:
            return False
        gap = right[0] - x - width
        # 弹窗若只写副本名，选关页已独立核对修罗。多出的文字必须能确认是修罗。
        if abs(gap) <= 9:
            return True
        # 两个字各约 33 像素，模板不含两端字距。
        if not 54 <= gap <= 84:
            return False
    suffix = _match_text(glyphs, shura, .57, characters=2)
    return bool(suffix and abs(suffix[0] - x - width) <= 8 and abs(suffix[1] - y + 5) <= 6)


class SquadFrame(Frame):
    mode_y = 395
    result_label = None

    @cached_property
    def feet(self):
        if not self.impact_flash:
            return super().feet

    def ticket_prompt(self):
        # 保留识别不完整提示的能力，便于取消。正式确认前另查副本名和数量。
        return self.has('cost', .92)

    def verified_cost(self):
        return self.single_ticket() and _shura_title(
            self.mask[310:370, 425:1015], self.selected_label, question=True)

    def mission_title(self):
        # 十二人团不能把十尾的任务面板认作本团奖励。
        return _shura_title(self.mask[138:195, 524:770], self.selected_label, question=False)

    @property
    def active_difficulty(self):
        # “挑战中”在对应难度下方，不能拿普通的标记给修罗续战。
        if self.page != self.selected_page:
            return None
        y = self.mode_y
        normal = self.find('squad_active', (990, y+24, 1178, y+85), .86)
        shura = self.find('squad_active', (1178, y+24, 1370, y+85), .86)
        if normal and shura:
            return '不明'
        if normal or shura:
            return '修罗' if shura else '普通'
        if super().challenge_active or self.find('squad_active', (990, y+24, 1370, y+85), .86):
            return '不明'
        return None

    @property
    def challenge_active(self):
        return self.active_difficulty is not None

    def captain_at(self, seat):
        """红旗在本号卡片的左上角。团长能调整队内顺序，一号位不一定有旗。"""
        squad, position = seat
        x = (52 if squad % 2 else 734) + (position - 1) * 215
        y = 144 if squad <= 2 else 410
        b, g, r = cv2.split(self.bgr[y-7:y+64, x-9:x+66].astype(np.int16))
        red = np.uint8((r > 118) & (r - g > 68) & (r - b > 68) & (g < 112))
        score = cv2.matchTemplate(red, markers()['room_captain_flag'], cv2.TM_CCOEFF_NORMED).max()
        return bool(score > .82)

    @property
    def selected_label(self):
        return self.selected_page + '_selected'

    @property
    def story_label(self):
        return self.selected_page + '_story'

    @property
    def lobby_label(self):
        return self.selected_page + '_title'

    @cached_property
    def difficulty(self):
        """选择页看金色对勾。进组队大厅后按副本标题右侧的红章再核对一次。"""
        if self.page == 'teams':
            region = (308, 22, 372, 125)
            normal, shura = (self.locate(name, region)[0] for name in ('squad_normal', 'squad_shura'))
            if max(normal, shura) > .75 and abs(normal - shura) > .12:
                return '普通' if normal > shura else '修罗'
        elif self.page == self.selected_page:
            y = self.mode_y
            gold = cv2.inRange(self.hsv[y-19:y+19], (15, 120, 120), (40, 255, 255))
            normal, shura = (cv2.countNonZero(gold[:, x-20:x+20]) for x in (1011, 1206))
            if min(normal, shura) < 100 and max(normal, shura) > 350:
                return '普通' if normal > shura else '修罗'

    @cached_property
    def stage(self):
        if in_squad_battle(self):
            return 'battle'
        if on_team_map(self):
            return 'map'

    @property
    def victory(self):
        if not cleared(self):
            return False
        if not self.result_label:
            return True
        # 横幅可能挡住标题中间。修罗标题靠上，普通标题下移约 47 像素。
        title = markers()[self.result_label]
        top = cv2.matchTemplate(self.mask[22:68, 655:949], title[:32], cv2.TM_CCOEFF_NORMED)
        bottom = cv2.matchTemplate(self.mask[115:164, 655:949], title[-33:], cv2.TM_CCOEFF_NORMED)
        return max(top.max(), bottom.max()) >= .80

    @property
    def guide_open(self):
        return (self.has('squad_guide', .86) and self.has('squad_guide_page', .76)
                and not self.has('cancel') and not self.has('confirm'))


def waiting_for_result(frame):
    """小战结束后技能键仍可能亮起。识别等待结算和直接显示胜负的两种情况。"""
    if frame.find('squad_settling', (541, 160, 827, 237), .86):
        return True
    if not frame.has('squad_clock', .47):
        return False
    # 胜负横幅会压暗整屏，底部倒计时也随之变暗，不能用常规文字的亮度阈值。
    x, y = ORIGINS['squad_auto_close']
    label = markers()['squad_auto_close']
    h, w = label.shape
    gray = cv2.cvtColor(frame.bgr[y-3:y+h+3, x-3:x+w+3], cv2.COLOR_BGR2GRAY)
    return bool(cv2.matchTemplate(np.uint8(gray > 53), label, cv2.TM_CCOEFF_NORMED).max() >= .65)


def in_squad_battle(frame):
    """暂停键及倒计时或团队目标必须同时存在，不能仅凭右下角的拳头出招。"""
    if not frame.attack_button or frame.has('confirm') or frame.has('cancel'):
        return False
    return (not waiting_for_result(frame) and frame.has('squad_pause', .45)
            and (frame.has('squad_clock', .47) or frame.has('squad_objective', .52)))


def on_team_map(frame):
    """地图右侧有统计和更换按钮，左侧能看见四支队伍。"""
    if frame.has('confirm') or frame.has('cancel'):
        return False
    # 海面的亮光容易盖住「统计」。同时要求有更换键、四个队号和阶段倒计时。
    return (frame.has('squad_switch', .58) and frame.has('squad_stats', .26)
            and frame.has('squad_column', .65) and map_phase(frame) is not None)


def cleared(frame):
    return bool(frame.has('back') and frame.find('clear_time', (520, 85, 960, 270), .86)
                and not frame.has('challenge'))


def plate_score(frame, key):
    """竖排名牌横向随视角移动，纵向只允许少量偏差。保留分数，用于区分相似的字。"""
    y = ORIGINS[key][1]
    height = markers()[key].shape[0]
    return frame.locate(key, (88, y - 24, 1392, y + height + 24))


def plate(frame, key, minimum=.62):
    score, point = plate_score(frame, key)
    return point if score >= minimum else None
