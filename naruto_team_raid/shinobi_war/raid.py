"""忍界大战，正式挑战固定修罗。"""
from ..squad import SquadFrame
from ..squad_raid import SquadRaid


class WarFrame(SquadFrame):
    selected_page = 'war'
    result_label = 'war_result'


class WarRaid(SquadRaid):
    allow_formal = True
    level = 130
    final_step = 6  # 忍界大战有四个战斗阶段。
    name = '忍界大战'
    selection_point = (178, 297)
    frame_type = WarFrame


class WarPractice(WarRaid):
    """旧的本机实测入口始终禁止用券。"""
    allow_formal = False
