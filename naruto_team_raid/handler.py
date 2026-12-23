"""团本入口。十二人团固定修罗练习，外部请求不能改难度或开启扣券。"""
import time

from naruto_daily.common.execution import current_execution, execution_scope
from . import TEAM_RAID_TIMEOUT_SECONDS
from .messages import PRACTICE_MODES, TeamRaidMode


def handle_team_raid(client, action, *, mode: TeamRaidMode, sleep=time.sleep):
    active = current_execution()
    clock = active.clock if active else time.monotonic
    with execution_scope(clock() + TEAM_RAID_TIMEOUT_SECONDS, clock=clock, sleep=sleep):
        if mode == 'ten_tails':
            from .ten_tails.raid import Raid
            raid = Raid(client, clock, sleep)
        elif mode == 'limbo':
            from .limbo.raid import LimboRaid
            raid = LimboRaid(client, clock, sleep)
        elif mode in PRACTICE_MODES:
            from .shinobi_war.raid import WarPractice
            from .tailed_beasts.raid import BeastPractice
            practice_type = WarPractice if mode == 'shinobi_war' else BeastPractice
            raid = practice_type(client, clock, sleep, difficulty='修罗')
        else:
            raise ValueError('未开放的团队副本')
        raid.rejoin_only = action.get('rejoin_only', False)
        return raid.run(action['match_wait_seconds'],
                        practice=mode in PRACTICE_MODES or action.get('practice', False),
                        max_retries=action.get('max_retries', 2))
