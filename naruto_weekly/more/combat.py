"""每次只根据当前可操作画面做一次走位或短连招，观战不发送战斗输入。"""
from dataclasses import dataclass
import math

import cv2 as cv
import numpy as np

ATTACK = (1718, 880)
FIRST = (1500, 959)
SECOND = (1530, 760)
SUBSTITUTE = (1302, 962)
ULTIMATE = (1728, 650)
SCROLL = (1730, 445)
SUMMON = (1730, 260)
ASSISTS = ((1734, 426), (1730, 250))
STICK = (326, 822)
BUTTONS = (ATTACK, FIRST, SECOND, SUBSTITUTE, ULTIMATE, SCROLL, SUMMON)


@dataclass(frozen=True)
class Move:
    dx: int
    dy: int
    ms: int = 230


def fighting(frame):
    return any(frame.find(k, threshold=.61, margin=20) for k in ('fist', 'palm'))


def feet(frame):
    """缩小后找双方脚底光圈。战斗按键也有金色和红色，先遮掉。"""
    crop = cv.resize(frame.bgr[450:1050], (480, 150), interpolation=cv.INTER_AREA)
    hsv = cv.cvtColor(crop, cv.COLOR_BGR2HSV)
    for center, radius in (((426, 108), 31), ((430, 51), 24), ((381, 75), 18),
                           ((375, 128), 19), ((325, 128), 18)):
        cv.circle(hsv, center, radius, 0, -1)
    blue = cv.inRange(hsv, (85, 60, 222), (99, 213, 255))
    red = cv.inRange(hsv, (0, 133, 190), (6, 255, 255)) | cv.inRange(hsv, (175, 132, 170), (179, 255, 255))
    gold = cv.inRange(hsv, (12, 65, 248), (28, 185, 255))

    def locate(mask, enemy):
        ring = np.zeros((35, 79), np.uint8)
        cv.ellipse(ring, (39, 17), (31, 11) if enemy else (28, 10), 0, 0, 360, 255, 4)
        if enemy:
            cv.ellipse(ring, (39, 17), (19, 6), 0, 0, 360, 170, -1)
            mask = cv.add(mask, gold // 2)
        image = cv.copyMakeBorder(mask, 17, 17, 39, 39, cv.BORDER_CONSTANT)
        scores = cv.matchTemplate(image, ring, cv.TM_CCORR_NORMED)
        if enemy:
            heat = cv.boxFilter(gold, cv.CV_32F, (41, 14))
            scores *= np.minimum(1, .63 + heat / 220) * np.minimum(1, cv.boxFilter(red, cv.CV_32F, (70, 25)) / 18)
        scores[:36] = 0
        _, confidence, _, (x, y) = cv.minMaxLoc(scores)
        if confidence > (.286 if enemy else .30):
            return x * 4, 450 + y * 4

    return locate(blue, False), locate(red, True)


def minimap(frame):
    """底部 3×3，蓝色小人指示本格，红底为落雷区。"""
    b, g, r = cv.split(frame.bgr[939:1056, 838:1080].astype(np.int16))
    player = (b > 174) & (g > 126) & (r < 115) & (b - r > 84)
    warning = (r > 79) & (r > g * 1.31) & (r > b * 1.16)
    cells = [(i, j) for i in range(3) for j in range(3)]

    def ratio(mask, i, j):
        return mask[j*37+6:j*37+36, i*81+3:i*81+73].mean()

    pos = max(cells, key=lambda p: ratio(player, *p))
    danger = {p for p in cells if ratio(warning, *p) > .46}
    return (pos if ratio(player, *pos) > .025 else None), danger


def escape(pos, danger):
    if pos not in danger:
        return None
    i, j = pos
    safe = [(x, y) for x in range(3) for y in range(3) if (x, y) not in danger]
    if safe:
        x, y = min(safe, key=lambda p: abs(p[0]-i) * 1.08 + abs(p[1]-j))
        return Move(int(np.sign(x-i)) * 150, int(np.sign(y-j)) * 150, 480)


def _toward(dx, dy):
    x = int(math.copysign(145, dx)) if abs(dx) > 120 else 0
    y = int(math.copysign(130, dy)) if abs(dy) > 65 else 0
    if x or y:
        return Move(x, y)


def _safe_move(move, pos, danger):
    """自己所在格暂时安全时，也不为追箱子主动冲向相邻红格。"""
    if pos is None:
        return move
    x, y = pos
    i, j = x + int(np.sign(move.dx)), y + int(np.sign(move.dy))
    dx = 0 if (i, y) in danger else move.dx
    dy = 0 if (x, j) in danger else move.dy
    if dx and dy and (i, j) in danger:
        dy = 0
    return Move(dx, dy, move.ms) if dx or dy else (FIRST, SECOND, ATTACK)


class Combat:
    def __init__(self, mode):
        self.mode = mode
        self.step = self.calls = 0
        self.last_active = self.last_call = self.helped_at = float('-inf')
        self.last_position = None
        self.position_time = float('-inf')

    def decide(self, frame, now):
        if not fighting(frame):
            return None
        if now - self.last_active > 4:
            self.entered = now
            self.step = 0
        self.step += 1
        self.last_active = now
        age = now - self.entered
        if self.mode == 'hundred':
            return self.survival(frame, now, age)
        if self.mode == 'squad':
            # 援护持续 5 秒。TAP 后还会有短暂的切人动画。
            if now - self.helped_at < 6 or frame.find('sealed', threshold=.72):
                return FIRST, SECOND, ATTACK
            if age > 3 and self.calls < 2 and now - self.last_call >= 20.5:
                x, y = ASSISTS[self.calls]
                if frame.gray[y-45:y+45, x-45:x+45].mean() > 72:
                    self.calls += 1
                    self.last_call = now
                    return ((x, y),)
        if self.mode == 'team' and age < 2.2:
            return SUBSTITUTE, SUMMON, SCROLL, SECOND

        me, opponent = feet(frame)
        if me and opponent:
            dx, dy = opponent[0]-me[0], opponent[1]-me[1]
            if (abs(dx) > 720 or abs(dy) > 110) and self.step % 3:
                return _toward(dx, dy)
            if abs(dx) > 400:
                return SUBSTITUTE, FIRST, SECOND
        elif me and abs(me[0]-960) > 330 and self.step % 4 == 1:
            return _toward(960-me[0], 0)

        common = (SUBSTITUTE, ULTIMATE, FIRST, SECOND, ATTACK)
        if self.mode == 'squad':
            return common
        if self.mode == 'team':
            return common + (SCROLL, SUMMON)
        return common + (SCROLL,)  # 无差别对战禁用通灵

    def survival(self, frame, now, age):
        pos, danger = minimap(frame)
        if pos is not None:
            self.last_position, self.position_time = pos, now
        elif now - self.position_time < 1.5:
            pos = self.last_position  # 预警闪烁时小人会暂时变白
        if move := escape(pos, danger):
            return move
        if self.step % 3 == 1:
            me, _ = feet(frame)
            if me:
                x, y = me
                box = (max(30, x-720), 224, min(1560, x+720), 945)
                chest = frame.find('chest_lock', box, threshold=.76)
                if chest:
                    move = _toward(chest[0]-x, chest[1]+70-y)
                    if move:
                        return _safe_move(move, pos, danger)
                    return FIRST, SECOND, ATTACK
            # 箱子或对手在视野外时沿场地移动，下一帧仍先查雷区。
            directions = ((-120, -120), (-150, 0), (0, -140), (150, 0),
                          (150, 70), (0, 145), (-125, 80), (-145, 0))
            move = Move(*directions[int(age / 2.5) % len(directions)], ms=360)
            return _safe_move(move, pos, danger)
        return SUBSTITUTE, SCROLL, FIRST, SECOND, ULTIMATE, ATTACK


def send(session, channel, command, step):
    """走位后重新看画面。普通 ADB 每帧只点一次，快通道只发很短的一组。"""
    if not command or not session.fresh(1.1):
        return
    if isinstance(command, Move):
        target = STICK[0] + command.dx, STICK[1] + command.dy
        session.swipe(STICK, target, command.ms, delay=.03)
    elif channel is None:
        session.tap(command[(step-1) % len(command)], .04)
    else:
        for _ in range(1 if len(command) == 1 else 3):
            if not channel.tap_at(command, can_send=lambda: session.fresh(1.1)):
                break
            session.pause(.04)
