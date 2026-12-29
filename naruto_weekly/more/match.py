"""已确认活动大厅才开局。匹配、等待、观战与结算不能继承上一帧的战斗动作。"""
import logging

from naruto_daily.common.visual import VisualError
from .combat import BUTTONS, Combat, fighting, send
from .draft import Selector, draft
from .navigation import idle_lobby
from .rewards import collect_achievements
from .rules import RULES, period


LOGGER = logging.getLogger('naruto_daily')


def phase(frame, mode):
    """优先检查会盖住战场的画面，无法确认时原地等待。"""
    if mode == 'team':
        for key in ('team_score', 'registered', 'roll', 'volunteer', 'spectator'):
            if frame.find(key):
                return key
    if mode == 'hundred':
        if frame.find('hundred_end') and frame.find('hundred_share'):
            return 'hundred_end'
        if frame.find('promoted'):
            return 'promoted'
        if frame.find('hundred_wait'):
            return 'hundred_wait'
    if mode == 'squad' and frame.find('assist', threshold=.78, margin=22):
        return 'assist'
    if mode in ('duel', 'squad') and frame.find(mode + '_order'):
        return 'order'
    if fighting(frame):
        return 'battle'
    if mode in ('squad', 'team') and frame.find(mode + '_ready'):
        return 'ready'
    if idle_lobby(frame) == mode:
        return 'lobby'
    if frame.menu or frame.find('arena'):
        return 'arena'
    return 'wait'


class Match:
    def __init__(self, mode):
        self.mode = mode
        self.combat = Combat(mode)
        self.selector = Selector()
        self.volunteered_at = float('-inf')
        self.ready = False
        self.entered = False
        self.promoted = False
        self.ended = False

    def advance(self, session, frame, channel):
        mode = self.mode
        state = phase(frame, mode)
        now = session.clock()
        if state in ('lobby', 'arena') and (self.entered or self.ended) and not self.promoted:
            # 转场中有时只闪过一帧决斗场。真正返回后再开任务或领取成就。
            session.pause(.45)
            if phase(session.read(), mode) != state:
                return False
            if mode == 'hundred' and state == 'lobby':
                collect_achievements(session)
            return True
        if self.ended:
            session.pause(.18)
        elif state == 'battle':
            self.entered = True
            self.promoted = False
            if not session.fresh(1.1):
                return False
            command = self.combat.decide(frame, now)
            send(session, channel, command, self.combat.step)
        elif state == 'assist' and now - self.combat.helped_at > 5:
            self.entered = True
            self.combat.helped_at = now
            session.tap(frame.find('assist', threshold=.78, margin=22), .12)
        elif state in ('spectator', 'order', 'roll', 'registered'):
            self.entered = True
            session.pause(.12)
        elif state == 'volunteer' and now - self.volunteered_at > 10:
            self.volunteered_at = now
            session.tap(frame.find('volunteer'), .18)
        elif state == 'ready' and not self.ready:
            session.tap(frame.find(mode + '_ready'), .64)
            self.ready = True
        elif state == 'team_score':
            self.ended = True
            session.tap((953, 1010), 1.6)  # 避开各行的举报按钮
        elif state == 'promoted' and not self.promoted:
            self.promoted = True
            self.selector = Selector()
            session.tap((956, 966), 1.)
        elif state == 'hundred_end':
            self.promoted = False
            self.ended = True
            session.tap(frame.find('hundred_end'), 1.2)  # 不点「炫耀一下」
        elif state == 'wait' and (stage := draft(frame, mode)):
            LOGGER.info('%s禁选阶段 %s', RULES[mode].title, stage.name)
            self.selector.choose(session, frame, mode, stage)
        else:
            # 百忍晋级后的等待场景、掷骰、取消申请、嘲讽和鼓励均无需点击。
            session.pause(.12)
        return False


def play_match(session, mode, started):
    rule = RULES[mode]
    session.wait(lambda f: idle_lobby(f) == mode, rule.title + '大厅')
    if period(session.now()) != started:
        return False
    session.tap(rule.start, .55)
    match = Match(mode)
    # 含匹配、禁选、加载、每轮战斗与可能的晋级等待。
    timeout = 3 * rule.round_seconds + 480 if mode == 'hundred' else 5 * rule.round_seconds + 420
    deadline = session.clock() + timeout
    with session.client.battle_capture(None), session.client.battle_taps(BUTTONS) as channel:
        while session.clock() < deadline:
            frame = session.read()
            if session.clock() >= deadline:
                break
            if session.fresh() and match.advance(session, frame, channel):
                LOGGER.info('%s已返回大厅', rule.title)
                return True
    raise VisualError(f'{rule.title}未在时限内确认结算，未继续匹配')
