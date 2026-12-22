"""识别战斗结束时中央的紫色「失败」字样。"""
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np


@lru_cache(maxsize=1)
def _failure_templates():
    root = Path(__file__).resolve().parents[1]
    # 源码和 wheel 中的共用图片位置不同。
    path = (root if (root / 'assets').is_dir() else root.parent) / 'assets/secret_poison_failure.png'
    try:
        data = path.read_bytes()
    except OSError:
        return ()
    source = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
    if source is None:
        return ()
    return tuple(cv2.resize(source, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
                 for s in (.9, 1.0, 1.1))


def failure_banner_visible(gray: np.ndarray) -> bool:
    screen = cv2.resize(gray, (1200, 675), interpolation=cv2.INTER_AREA)
    region = screen[90:430, 150:1050]
    return any(cv2.minMaxLoc(cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED))[1] >= .84
               for template in _failure_templates())
