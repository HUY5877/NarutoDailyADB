"""一乐外卖。先判断前景，复查到免费外卖盒后才领取一份。"""
import logging
import time
from pathlib import Path

import cv2

from .common.model_workflow import ModelWorkflow
from .common.visual import NonRetryableVisualError, VisualError, _decode_png, find_template_in_png
from .llm.scene_choices import TAKEOUT_PROMPT

LOGGER = logging.getLogger('naruto_daily')
# 每份外卖在有、无「体力追回」两种布局中的位置共用一个领取记录。
SLOT_CENTERS = ((450, 550), (880, 1100), (1310, 1650))
TAB = dict(name='一乐外卖', template='assets/ichiraku_tab.png',
           left=0, top=140, right=300, bottom=300, threshold=.90)


def _takeout(data):
    if not isinstance(data, dict) or data.get('page') not in ('takeout', 'reward'):
        raise VisualError('未确认一乐外卖页面')
    if data['page'] == 'reward':
        return None
    can_claim = data.get('can_claim')
    if type(can_claim) is not bool:
        raise VisualError('外卖领取状态不明确')
    return can_claim


def _free_box(images, png, claimed):
    if images.match(png, TAB)[0] is None:
        return None
    screen = _decode_png(png)
    if screen.shape[:2] != (1080, 1920):
        raise NonRetryableVisualError('一乐外卖画面尺寸已变化，未领取')
    for slot, positions in enumerate(SLOT_CENTERS, 1):
        if slot in claimed:
            continue
        for position in positions:
            target = dict(name='免费外卖盒', template='assets/ichiraku_free_box.png',
                          left=position-145, top=345, right=position+145, bottom=695, threshold=.88)
            center = images.match(png, target)[0]
            if center is None:
                continue
            # 半透明奖励层后也可能命中盒子。必须同时见到盒子上方明亮的橙色感叹号。
            x, _ = center
            tip = cv2.cvtColor(screen[177:318, x-70:x+70], cv2.COLOR_BGR2HSV)
            if cv2.countNonZero(cv2.inRange(tip, (4, 165, 190), (21, 255, 255))) >= 600:
                return slot, center
    return None


def handle_ichiraku_takeout(client, action, *, model=None, template_matcher=find_template_in_png,
                            asset_root=Path('.'), sleep=time.sleep):
    flow = ModelWorkflow(client, action, model=model, template_matcher=template_matcher,
                         asset_root=asset_root, sleep=sleep)
    claimed = set()
    misses = 0
    while True:
        can_claim = flow.read('一乐外卖领取结果', TAKEOUT_PROMPT, _takeout)
        if can_claim is None:
            LOGGER.info('已确认一乐外卖奖励弹层，关闭后重新截图检查')
            flow.tap((1550, 740))
            continue
        if not can_claim:
            LOGGER.info('一乐外卖已无可领取盒子，结束领取')
            return
        # 识别期间可能换页。只在新截图里找仍可领取、尚未按过的盒子。
        box = _free_box(flow.images, client.screenshot(), claimed)
        if box is None:
            misses += 1
            if misses >= 3:
                if len(claimed) == len(SLOT_CENTERS):
                    flow.remaining()
                    LOGGER.warning('一乐外卖三份均已尝试，复核三次仍未确认领取结果，不再重复点击')
                    return
                raise NonRetryableVisualError('一乐外卖未能复核新的免费盒子，已停止领取')
            flow.images.sleep(min(1, flow.remaining()))
            continue
        slot, center = box
        misses = 0
        LOGGER.info('已复核第 %d 份免费外卖，领取后重新判断前景', slot)
        flow.tap(center)
        claimed.add(slot)
