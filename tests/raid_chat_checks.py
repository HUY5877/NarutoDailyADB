"""仅用于实测回放，测试以回调代替点击。正式任务不导入此模块。"""
from pathlib import Path

import cv2

from naruto_team_raid.vision import ORIGINS, markers


def gameplay_selected(frame):
    """玩法标签必须高亮。默认打开的组织频道、世界频道和聊天记录里的字都不能代替选中状态。"""
    # 玩法可能在第三格或第四格。只检查这两格，且只能有一格匹配。
    x, base_y = ORIGINS['gameplay_tab']
    h, w = markers()['gameplay_tab'].shape
    matches = []
    for y in (base_y - 111, base_y):
        if frame.find('gameplay_tab', (x - 6, y - 6, x + w + 6, y + h + 6), .85):
            matches.append(y)
    if len(matches) != 1:
        return False
    top = matches[0]
    yellow = cv2.inRange(frame.hsv[top+40:top+98, 26:125], (13, 125, 132), (34, 255, 255))
    return cv2.countNonZero(yellow) > 670


def ready_to_send(frame):
    if not gameplay_selected(frame) or not frame.has('send_message', .87):
        return False
    if frame.has('confirm') or frame.has('cancel'):
        return False
    # 空白框和灰色占位文字都没有输入后的深色字迹。
    ink = cv2.inRange(frame.hsv[733:778, 144:436, 2], 0, 100)
    return 80 < cv2.countNonZero(ink) < ink.size // 2


class StageMessages:
    """进本后首次可用时才发。换阶段、重连和结果不明都不能重发。"""

    def __init__(self, match_dir):
        self.match_dir = Path(match_dir)

    def attempted(self, phase):
        if type(phase) is not int or not 1 <= phase <= 4:
            return False
        # 旧版本分阶段存记录。更新后接着同一局时，任一阶段已发送都算发过。
        return (self.match_dir / 'play-sent').exists() or any(
            (self.match_dir / f'play-stage-{i}').exists() for i in range(1, 5))

    def send_once(self, phase, frame, send):
        if type(phase) is not int or not 1 <= phase <= 4:
            return False
        if self.attempted(phase) or not ready_to_send(frame):
            return False
        try:
            (self.match_dir / 'play-sent').touch(exist_ok=False)
        except FileExistsError:
            return False
        send()
        return True
