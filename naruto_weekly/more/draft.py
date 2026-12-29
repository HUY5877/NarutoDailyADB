"""禁用、选人和秘卷都先认标题与按钮。选中后另取一帧再决定能否提交。"""
from dataclasses import dataclass

import cv2 as cv

from .rules import Point


def grid(xs, ys):
    return tuple((x, y) for y in ys for x in xs)


DUEL_NINJAS = grid((817, 960, 1103), (471, 595, 718, 841))
DUEL_SCROLLS = grid((824, 960, 1094), (499, 647, 794))
SQUAD = grid((679, 819, 959, 1099, 1239), (348, 482, 616, 750))
TEAM = grid(range(194, 1720, 126), (752, 879))
SUPPORT = grid(range(194, 1730, 169), (750, 889))
HUNDRED = grid(range(243, 1740, 158), (716,)) + grid(range(323, 1640, 158), (826,))


@dataclass(frozen=True)
class Draft:
    name: str
    cells: tuple[Point, ...]
    confirm: Point


def draft(frame, mode):
    if mode == 'duel':
        if frame.find('duel_wait') or frame.find('select_warning'):
            return None
        for title, button, cells in (
            ('duel_ban', 'duel_ban_button', DUEL_NINJAS),
            ('duel_pick', 'duel_confirm', DUEL_NINJAS),
            ('duel_ban_scroll', 'duel_ban_button', DUEL_SCROLLS),
            ('duel_scroll', 'duel_confirm', DUEL_SCROLLS),
        ):
            if frame.find(title) and (point := frame.find(button)):
                return Draft(title, cells, point)
    elif mode == 'squad':
        for stage in ('ban', 'pick'):
            if frame.find('squad_' + stage) and (point := frame.find('squad_confirm_' + stage)):
                return Draft('squad_' + stage, SQUAD, point)
    elif mode == 'hundred':
        if point := frame.find('hundred_pick'):
            return Draft('hundred_pick', HUNDRED, point)
    elif mode == 'team':
        # 选人、秘卷、通灵共用右下角按钮，左下方亮起的页签才是当前步骤。
        if not any(frame.find(key) for key in ('team_select', 'team_submit', 'team_next')):
            return None
        for name, x in (('ninja', 187), ('scroll', 324), ('summon', 475)):
            tab = frame.bgr[988:1034, x-47:x+47]
            if cv.inRange(tab, (0, 155, 190), (142, 253, 255)).mean() < 32:
                continue
            if not frame.find('tab_' + name):
                continue
            if name == 'ninja' and frame.find('team_ban'):
                return Draft('team_ban', TEAM, (1656, 1011))
            if frame.find('team_pick'):
                return Draft('team_' + name, TEAM if name == 'ninja' else SUPPORT, (1656, 1011))


def usable(frame, stage, point):
    x, y = point
    tile = frame.bgr[y-42:y+42, x-42:x+42]
    if stage.cells == DUEL_NINJAS:
        # 被选过的头像为灰色。封印的红蓝字只出现在右下，排除这部分。
        face = tile[:50]
        return (face.max(axis=2) - face.min(axis=2) > 18).mean() > .18
    if stage.cells == DUEL_SCROLLS:
        box = (x-12, y-10, x+78, y+87)
        return not any(frame.find(key, box, threshold=.66) for key in
                       ('scroll_used_1', 'scroll_used_2', 'scroll_ban_red', 'scroll_ban_blue'))
    if stage.cells == SUPPORT:
        if frame.find('blue_flag', (x-60, y-62, x+65, y+65), threshold=.78):
            return False
    if stage.cells == TEAM and frame.find('unowned', (x-30, y-64, x+66, y-12), threshold=.73):
        return False
    return tile.mean() > 69 and tile.max() > 184


def candidates(frame, stage):
    """百忍按发色优先找实测过的我爱罗。通灵/秘卷优先试本次的第三列，已占用则换格。"""
    available = [p for p in stage.cells if usable(frame, stage, p)]
    if stage.cells == DUEL_NINJAS:
        def rank(point):
            x, y = point
            # 随机池顺序会变，只看左上角等级字母的颜色。
            corner = cv.cvtColor(frame.bgr[y-54:y-11, x-54:x-16], cv.COLOR_BGR2HSV)
            if cv.countNonZero(cv.inRange(corner, (134, 90, 95), (170, 255, 255))) > 110:
                return 2  # A
            if cv.countNonZero(cv.inRange(corner, (94, 90, 95), (122, 255, 255))) > 110:
                return 1  # B
            return 0
        return sorted(available, key=rank, reverse=True)
    if stage.cells == HUNDRED:
        def red_hair(point):
            x, y = point
            hair = frame.bgr[y-62:y-20, x-32:x+32]
            return cv.countNonZero(cv.inRange(hair, (24, 16, 104), (112, 94, 222)))
        return sorted(available, key=red_hair, reverse=True)
    if stage.cells == SUPPORT:
        return sorted(available, key=lambda p: p != (532, 889))
    return available


class Selector:
    """同一阶段若选用未成功，下次换格。对方回合和倒计时转场不提交。"""
    def __init__(self):
        self.last = None
        self.tried = set()
        self.ban_submitted = False

    def choose(self, session, frame, mode, stage):
        if stage.name == 'team_ban' and self.ban_submitted:
            session.pause(.18)
            return
        if stage.name != self.last:
            self.last = stage.name
            self.tried.clear()
        choices = candidates(frame, stage)
        target = next((p for p in choices if p not in self.tried), None)
        if not target:
            self.tried.clear()
            session.pause(.3)
            return
        self.tried.add(target)
        session.tap(target, .45)
        current = session.read()
        check = draft(current, mode)
        if not check or check.name != stage.name:
            return
        if mode == 'team':
            if stage.name == 'team_ban' and not current.find('team_submit'):
                return
            if stage.name == 'team_ninja' and not current.find('team_next'):
                return
        session.tap(check.confirm, .85)
        if stage.name == 'team_ban':
            self.ban_submitted = True
