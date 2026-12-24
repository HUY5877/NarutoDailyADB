"""尾兽战场。仅支持无奖励练习。"""
import cv2
import numpy as np

from ..squad import SquadFrame
from ..squad_raid import SquadPractice
from .battle import second_stage


class BeastFrame(SquadFrame):
    selected_page = 'beast'
    mission_label = 'beast_shura_mission'
    mode_y = 356
    result_label = 'beast_result'

    def foot_ring_mask(self, top, bottom):
        blue = super().foot_ring_mask(top, bottom)
        # 三尾的蓝色血条会随镜头上下移动。先去掉横条所在行，避免把血条端点当成脚圈。
        start, end = max(top, 710), min(bottom, 795)
        if start < end and second_stage(self):
            bar = cv2.inRange(self.hsv[start:end, 229:948], (100, 130, 205), (106, 194, 255))
            rows = np.count_nonzero(bar, axis=1) >= 45
            blue[start-top:end-top, 229:948][rows] = 0
        return blue


class BeastPractice(SquadPractice):
    level = 140
    name = '尾兽战场'
    selection_point = (178, 387)
    frame_type = BeastFrame
