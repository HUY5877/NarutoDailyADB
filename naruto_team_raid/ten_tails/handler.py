"""团本独立运行，重试沿用同一个执行截止时间。"""
import time

from naruto_daily.common.execution import DAILY_TIMEOUT_SECONDS, current_execution, execution_scope


def handle_ten_tails(client, action, *, sleep=time.sleep):
    from .raid import Raid

    active = current_execution()
    clock = active.clock if active else time.monotonic
    with execution_scope(clock() + DAILY_TIMEOUT_SECONDS, clock=clock, sleep=sleep):
        return Raid(client, clock, sleep).run(
            action['match_wait_seconds'], practice=action.get('practice', False),
            max_retries=action.get('max_retries', 2),
        )
