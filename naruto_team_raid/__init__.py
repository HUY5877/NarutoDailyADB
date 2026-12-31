"""独立团队副本。各副本共用取图、匹配和队伍识别。"""

TEAM_RAID_TIMEOUT_SECONDS = 60 * 60
RAID_FRAME_SIZE = (1440, 810)


class RaidLoginChoiceRequired(RuntimeError):
    """团本登录时遇到需要玩家自行选择的活动。"""


class RaidGameExited(RuntimeError):
    """两次确认游戏主进程已退出，不能继续用当前画面操作。"""


class RaidLevelMissing(RuntimeError):
    """首次进本多轮核对后，选关列表仍未显示申请的等级。"""
