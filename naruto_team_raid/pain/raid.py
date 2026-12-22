"""佩恩入侵。仅供内部无奖励练习。"""
from ..squad import SquadFrame
from ..squad_raid import SquadPractice


class PainFrame(SquadFrame):
    selected_page = 'pain'


class PainPractice(SquadPractice):
    level = 110
    name = '佩恩入侵'
    selection_point = (178, 201)
    frame_type = PainFrame
