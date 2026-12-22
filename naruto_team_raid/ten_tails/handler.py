"""保留本地十尾人柱力命令入口。"""
import time

from ..handler import handle_team_raid


def handle_ten_tails(client, action, *, sleep=time.sleep):
    return handle_team_raid(client, action, mode='ten_tails', sleep=sleep)
