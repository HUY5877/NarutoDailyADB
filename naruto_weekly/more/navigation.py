"""进场前先读周任务，再按这次读到的日历、时段和卡片位置选活动。"""
import logging

from naruto_daily.common.visual import VisualError
from .rewards import DISMISS, weekly
from .rules import RULES, eligible, period
from .vision import stable_cards


LOGGER = logging.getLogger('naruto_daily')
BACK = (126, 1009)
BACK_HUNDRED = (1850, 72)
CLOSE_CALENDAR = (1840, 55)


def idle_lobby(frame):
    name = frame.lobby
    if name == 'hundred' and any(frame.find(key) for key in (
            'hundred_wait', 'queue_hundred', 'matched_hundred')):
        return None
    if name == 'squad' and frame.find('queue_squad'):
        return None
    return name


def _home_entry(frame):
    if frame.find('home'):
        return frame.find('home_arena', (95, 180, 1730, 880))


def open_tasks(session):
    frame = session.wait(lambda f: weekly(f) or f.menu or idle_lobby(f)
                         or f.find('arena') or _home_entry(f) or f.calendar, '决斗场或更多玩法入口')
    if _home_entry(frame):
        session.pause(.3)
        frame = session.wait(_home_entry, '主场景的决斗场入口')
        session.tap(_home_entry(frame), 1.6)
        frame = session.wait(lambda f: f.find('arena'), '决斗场的更多玩法')
    if weekly(frame):
        return frame
    if frame.find('arena'):
        session.tap(frame.find('arena'), 1.4)
        frame = session.wait(lambda f: f.menu, '更多玩法')
    elif not frame.menu and not frame.lobby and frame.calendar:
        session.tap(CLOSE_CALENDAR)
        frame = session.wait(lambda f: f.menu, '日历后的玩法入口')
    point = frame.find('menu_task') if frame.menu else RULES[frame.lobby].task
    session.tap(point, .55)
    return session.wait(weekly, '更多玩法的每周任务')


def return_to_menu(session):
    session.tap(DISMISS, .48)
    frame = session.wait(lambda f: f.menu or idle_lobby(f), '周任务后的活动页')
    if not frame.menu:
        session.tap(BACK_HUNDRED if frame.lobby == 'hundred' else BACK, 1.1)
        session.wait(lambda f: f.menu, '返回更多玩法')


def _cards(session):
    first = session.wait(lambda f: f.menu and not f.find('closed_toast'), '玩法卡片')
    for _ in range(5):
        session.pause(.25)
        second = session.read()
        cards = stable_cards(first.cards, second.cards)
        if cards:
            return cards
        if (first.menu and second.menu and not first.cards and not second.cards
                and not first.find('closed_toast') and not second.find('closed_toast')):
            # 轮换后可能整页都是未知玩法。只能继续横滑，不在这一页点卡片。
            return {}
        first = second
    raise VisualError('未找到位置稳定且时段清晰的玩法卡片')


def _locate(session, calendar, mode, blocked):
    wanted = [m for m in RULES if mode in ('auto', m) and m not in blocked
              and calendar.get(m) in ('permanent', 'current')]
    if not wanted:
        return None
    # 本周实测一次横滑可到两端。只合并名称和时间，绝不沿用滑动前的点击位置。
    observed = {}
    for i, swipe in enumerate((None, (415, 1460), (1460, 415), (415, 1460))):
        if swipe:
            session.swipe((swipe[0], 630), (swipe[1], 630), 550)
        page = _cards(session)
        observed.update(page)
        choices = eligible(calendar, observed, session.now(), mode=mode, blocked=blocked)
        if choices and choices[0] in page:
            best = choices[0]
            if i >= 2 or all(name in observed for name in wanted[:wanted.index(best)]):
                return best, page[best]
        if all(name in observed for name in wanted) and not choices:
            return None
    return None


def enter_mode(session, mode, started):
    frame = session.wait(lambda f: f.menu, '更多玩法菜单')
    if period(session.now()) != started:
        return None
    session.tap(frame.find('menu_calendar'), .6)
    calendar = session.wait(lambda f: f.calendar, '活动日历').calendar
    session.tap(CLOSE_CALENDAR, .6)
    blocked = set()
    while len(blocked) < len(RULES):
        choice = _locate(session, calendar, mode, blocked)
        if period(session.now()) != started:
            return None
        if not choice:
            raise VisualError('当前没有符合日历、时段和指定条件的已验证玩法')
        name, card = choice
        LOGGER.info('本次选择%s，卡片位置 %s', RULES[name].title, card.center)
        session.tap(card.center, .25)
        room = session.wait(lambda f: f.find('closed_toast') or idle_lobby(f), '活动大厅')
        if room.find('closed_toast'):
            blocked.add(name)
            LOGGER.info('%s提示未到开放时间，本次跳过', RULES[name].title)
            continue
        if room.lobby != name:
            raise VisualError('实际进入的玩法与卡片不符，未开始匹配')
        return name
