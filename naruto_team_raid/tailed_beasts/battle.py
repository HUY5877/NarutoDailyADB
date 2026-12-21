"""尾兽战场各阶段的开场走位、追击及白面具复活窗口。"""
import cv2

from ..pursuit import Pursuit
from ..vision import markers


def first_stage(frame):
    """第一阶段目标栏显示击败六个人柱力。第二阶段的四只尾兽使用相似布局。"""
    return frame.find('six_hosts', (580, 0, 737, 56), .79) is not None


def second_stage(frame):
    # 只取“/4个尾兽”字样，左侧击败数和右侧头像均会在战斗中改变。
    return frame.find('four_beasts', (580, 0, 728, 52), .80) is not None


def final_stage(frame):
    # 地图和战斗的目标栏相差约 17 像素。
    return frame.find('masked_man', (615, 0, 865, 49), .78) is not None


def _dark_header(frame):
    # 游戏弹窗会把下层画面亮度降到四分之一。
    gray = cv2.cvtColor(frame.bgr[:49, 615:865], cv2.COLOR_BGR2GRAY)
    if cv2.countNonZero(cv2.inRange(gray[7:39, 36:202], 98, 255)) > 50:
        return False
    mask = cv2.inRange(gray, 34, 255)
    return cv2.matchTemplate(mask, markers()['masked_man'], cv2.TM_CCOEFF_NORMED).max() > .80


def boss_notice(frame):
    """只识别第三阶段挑战白面具的说明，不点普通确认框。"""
    return (frame.has('battle_notice_ok', .92) and frame.has('battle_notice', .90)
            and not frame.has('cancel') and _dark_header(frame))


def full_revives(frame):
    """本号阵亡并明确显示 8/8。使用过次数、付费或覆盖弹窗均不符合条件。"""
    if not (frame.has('squad_revive', .92) and frame.has('squad_lives', .90)
            and frame.has('squad_full_lives', .94)):
        return False
    if frame.has('confirm') or frame.has('cancel') or not _dark_header(frame):
        return False
    red = cv2.inRange(frame.hsv[17:94, 14:111], (0, 100, 37), (15, 255, 255))
    cross = cv2.resize(markers()['red_cross'], (56, 56))
    return cv2.matchTemplate(red, cross, cv2.TM_CCOEFF_NORMED).max() > .57


class HostBattle:
    """首轮人柱力在右侧出场。长时间没有新伤害时先从屏幕边缘回到战斗区。"""

    def __init__(self):
        self.opened = False
        self.hit = False
        self.width = None
        self.last_progress = 0
        self.last_move = 0
        self.side = 1
        self.pursuit = Pursuit()

    def _opening(self, frame, elapsed):
        if elapsed < 1.15:
            return 'wait'
        return 606, 841, 1150

    def step(self, frame, elapsed, damage):
        if damage is not None:
            width = damage[1]
            if width > 0:
                self.hit = True
            if width != self.width:
                self.width = width
                self.last_progress = elapsed
        if not self.opened and not self.hit and elapsed < 3:
            move = self._opening(frame, elapsed)
            if move == 'wait':
                return move
            self.opened = True
            if move:
                self.last_move = elapsed
                self.side = -1 if move[0] > 328 else 1
            return move
        if elapsed - self.last_move < 4:
            self.pursuit.observe(frame, elapsed)
            return
        move = self.pursuit.follow(frame, elapsed)
        if self.pursuit.side:
            return
        if move:
            self.side = 1 if move[0] < 328 else -1
        elif damage is not None and elapsed - max(self.last_progress, self.last_move) > (9 if self.hit else 5):
            feet = frame.feet
            if feet and abs(feet[0] - 720) > 220:
                self.side = 1 if feet[0] < 720 else -1
            move = (328 + self.side * 276, 843, 965)
            self.side = -self.side
        if move:
            self.last_move = elapsed
        return move


def _spawn_side(frame):
    feet = frame.feet
    if feet and 625 < feet[1] < 790 and 370 < feet[0] < 1070:
        return 1 if feet[0] < 720 else -1
    # 右侧技能按钮会盖住半个蓝圈。仅在开场两块出生区域寻找剩余的亮蓝弧。
    blue = cv2.inRange(frame.hsv[660:780], (87, 49, 177), (111, 255, 255))
    left = cv2.countNonZero(blue[:, 375:710])
    right = cv2.countNonZero(blue[:, 804:946])
    if 310 < left < 2600 and right < 160:
        return 1
    if 280 < right < 2100 and left < 160:
        return -1


class TailBattle(HostBattle):
    """第二阶段可能从任一侧出生，先朝场内靠近再出招。"""

    def __init__(self):
        super().__init__()
        self.direction = None

    def _opening(self, frame, elapsed):
        if self.direction is None:
            self.direction = _spawn_side(frame)
        if elapsed < 1.1:
            return 'wait'
        if self.direction:
            return 328 + 264 * self.direction, 738, 830


def _corner(frame):
    """击退后脚下的蓝圈只剩一侧。两边同时亮或整片特效时不判断。"""
    def area(strip):
        return cv2.countNonZero(cv2.inRange(strip, (86, 40, 168), (113, 255, 255)))

    bottom = frame.hsv[738:]
    left, right = area(bottom[:, :114]), area(bottom[:, -115:])
    if 235 < left < 5000 and right < 180:
        return 'left'
    if 235 < right < 5000 and left < 180:
        return 'right'


class StatueBattle:
    """进场先向上贴近。用本号连续零伤害判断是否需要继续调整。"""

    def __init__(self):
        self.opened = False
        self.hit = False
        self.zeros = 0
        self.moves = 0
        self.side = 1
        self.next_move = 0
        self.last_width = 0
        self.last_progress = 0
        self.corner = None
        self.pursuit = Pursuit()

    def step(self, frame, elapsed, damage):
        """返回摇杆终点和持续毫秒数，'wait' 表示等待开场，None 表示正常出招。"""
        previous = self.corner
        self.corner = None
        if damage is None:
            self.zeros = 0
        elif damage[1] > 0:
            if not self.hit or damage[1] > self.last_width:
                self.last_progress = elapsed
            self.last_width = damage[1]
            self.hit = True
            self.zeros = 0
        elif not self.hit:
            self.zeros += 1
        if elapsed < self.next_move:
            self.pursuit.observe(frame, elapsed)
            return
        if not self.hit and not self.opened and elapsed < 3.6:
            if elapsed < 1.14:
                return 'wait'
            self.opened = True
            move = (336, 557, 685)
        else:
            move = self.pursuit.follow(frame, elapsed)
            if self.pursuit.side:
                return
            if not move and self.hit and damage and damage[1] and final_stage(frame):
                self.corner = _corner(frame)
                if self.corner and self.corner == previous and elapsed - self.last_progress >= 5:
                    self.last_progress = elapsed
                    move = (566, 665, 1290) if self.corner == 'left' else (114, 649, 1570)
            if not move and self.zeros >= 3 and elapsed > 3.3:
                feet = frame.feet
                if (feet and feet[1] > 680) or self.moves % 3 == 2:
                    move = (336, 557, 636)
                else:
                    if feet and abs(feet[0] - 724) > 145:
                        self.side = 1 if feet[0] < 724 else -1
                    move = (328 + self.side * 268, 771, 810 if self.moves % 2 == 0 else 1220)
                    self.side = -self.side
                self.moves += 1
        if move:
            self.zeros = 0
            self.next_move = elapsed + 3.85
        return move
