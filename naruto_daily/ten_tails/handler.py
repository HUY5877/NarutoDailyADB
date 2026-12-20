"""团本在现有日常时限内执行一轮，结束后交还主界面。"""
import time

from naruto_daily.common.execution import current_execution, execution_scope


def handle_ten_tails(client, action, *, sleep=time.sleep):
    from .raid import Raid

    active = current_execution()
    clock = active.clock if active else time.monotonic
    with execution_scope(clock() + 40 * 60, clock=clock, sleep=sleep):
        return Raid(client, clock, sleep).run(action['match_wait_seconds'], practice=action.get('practice', False))
