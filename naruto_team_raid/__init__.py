"""独立团队副本。各副本共用取图、匹配和队伍识别。"""

TEAM_RAID_TIMEOUT_SECONDS = 60 * 60


class RaidLoginChoiceRequired(RuntimeError):
    """团本登录时遇到需要玩家自行选择的活动。"""


class RaidGameExited(RuntimeError):
    """两次确认游戏主进程已退出，不能继续用当前画面操作。"""

    # 只有开战后退出才可能接回原局。0 表示该场已经用完战斗重试次数。
    battle_retries: int | None = None
