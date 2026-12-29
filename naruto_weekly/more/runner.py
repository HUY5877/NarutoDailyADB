"""更多玩法单独运行，不占用原来的周胜时间。"""
from dataclasses import dataclass
import logging

from naruto_daily.common.execution import execution_scope
from naruto_daily.common.visual import VisualError, stop_on_memory_error
from .match import play_match
from .navigation import enter_mode, open_tasks, return_to_menu
from .rewards import collect_weekly
from .rules import RULES, period
from .session import Session


LOGGER = logging.getLogger('naruto_daily')
TIME_LIMIT = 4 * 60 * 60


@dataclass(frozen=True)
class Summary:
    matches: int
    complete: bool


def match_limit(mode, max_matches):
    if mode not in ('auto', 'claim', *RULES):
        raise ValueError('未知玩法')
    if max_matches is None:
        return {'auto': 40, 'claim': 0}.get(mode, 1)
    if not isinstance(max_matches, int) or max_matches < 0 or (mode == 'claim' and max_matches):
        raise ValueError('局数必须是非负整数，只领奖时必须为 0')
    return max_matches


def run_more(client, mode='auto', *, max_matches=None):
    """满分后只查漏补领。指定局数是上限，最后一局也必须复查。"""
    limit = match_limit(mode, max_matches)
    if client.screen_size() != (1920, 1080):
        raise VisualError('更多玩法只支持 1920×1080 安卓横屏')
    session = Session(client)
    with stop_on_memory_error(), execution_scope(session.clock() + TIME_LIMIT):
        matches = 0
        while True:
            started = period(session.now())
            frame = open_tasks(session)
            complete = period(session.now()) == started and collect_weekly(session, frame)
            if period(session.now()) != started:
                return_to_menu(session)
                continue
            if complete or matches >= limit:
                return Summary(matches, complete)
            return_to_menu(session)
            name = enter_mode(session, mode, started)
            if name and play_match(session, name, started):
                matches += 1
                LOGGER.info('本次已完成 %d 局，复查每周任务', matches)
