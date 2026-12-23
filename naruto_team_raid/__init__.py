"""独立团队副本。各副本共用取图、匹配和队伍识别。"""


class RaidGameExited(RuntimeError):
    """两次确认游戏主进程已退出，不能继续用当前画面操作。"""
