"""忍界大战。仅支持无奖励练习。"""
from ..squad import SquadFrame
from ..squad_raid import SquadPractice


class WarFrame(SquadFrame):
    selected_page = 'war'
    result_label = 'war_result'


class WarPractice(SquadPractice):
    level = 130
    final_step = 6  # 忍界大战有四个战斗阶段。
    name = '忍界大战'
    selection_point = (178, 297)
    frame_type = WarFrame
