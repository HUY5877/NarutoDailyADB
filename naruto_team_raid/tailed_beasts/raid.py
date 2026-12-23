"""尾兽战场。仅支持无奖励练习。"""
from ..squad import SquadFrame
from ..squad_raid import SquadPractice


class BeastFrame(SquadFrame):
    selected_page = 'beast'
    mission_label = 'beast_shura_mission'
    mode_y = 356
    result_label = 'beast_result'


class BeastPractice(SquadPractice):
    level = 140
    name = '尾兽战场'
    selection_point = (178, 387)
    frame_type = BeastFrame
