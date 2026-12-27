"""十尾人柱力的选关和战斗入口。"""
from ..raid import TeamRaid
from ..vision import Frame
from .battle import Battle


class Raid(TeamRaid):
    level = 150
    name = '十尾人柱力'
    selection_point = (185, 478)
    frame_type = Frame
    battle_type = Battle
