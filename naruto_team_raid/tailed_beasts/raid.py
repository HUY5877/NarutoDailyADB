"""尾兽战场，正式挑战固定修罗。"""
from ..squad import SquadFrame
from ..squad_raid import SquadRaid
from .battle import mask_tail_bar


class BeastFrame(SquadFrame):
    selected_page = 'beast'
    mission_label = 'beast_shura_mission'
    mode_y = 356
    result_label = 'beast_result'

    def foot_ring_mask(self, top, bottom):
        blue = super().foot_ring_mask(top, bottom)
        mask_tail_bar(self, blue, top)
        return blue


class BeastRaid(SquadRaid):
    allow_formal = True
    level = 140
    name = '尾兽战场'
    selection_point = (178, 387)
    frame_type = BeastFrame


class BeastPractice(BeastRaid):
    """旧的本机实测入口始终禁止用券。"""
    allow_formal = False
