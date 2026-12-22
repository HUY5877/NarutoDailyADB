"""供各秘境测试复用的界面样本和空白灰度图。"""
from pathlib import Path

import numpy as np


ROOT = Path(__file__).parents[1]
with np.load(ROOT / 'tests/fixtures/secret_hud.npz', allow_pickle=False) as data:
    PATCHES = dict(data)


def blank():
    return np.zeros((540, 960), np.uint8)
