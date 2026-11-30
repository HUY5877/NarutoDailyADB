"""处理登录后可选的重返木叶礼包。"""
from __future__ import annotations

import logging
import time
from pathlib import Path

import cv2
import numpy as np

from naruto_daily.common.execution import check_execution
from naruto_daily.common.recognition import ImageRecognition
from naruto_daily.common.visual import (
    TemplateConfigurationError, VisualError, _decode_png, _load_template, find_template_in_png,
)


LOGGER = logging.getLogger('naruto_daily')
FIRST_NINJA_CHECKBOX = (544, 769)
TRANSITION_ATTEMPTS = 3


def _wait_for(images, description, observe):
    for attempt in range(TRANSITION_ATTEMPTS):
        if attempt:
            images.sleep(1)
        result = images.check(observe, bool, description)
        if result:
            return result
    raise VisualError(f'回归礼包未确认{description}，已停止操作')


def _tap(images, center, name):
    check_execution()
    LOGGER.info('回归礼包点击%s (%d, %d)', name, *center)
    images.client.tap(*center)
    images.sleep(1)


def _first_ninja_is_selected(png, target, tick):
    frame = _decode_png(png)
    region = frame[target['top']:target['bottom'], target['left']:target['right']]
    if region.shape[0] < tick.shape[0] or region.shape[1] < tick.shape[1]:
        raise TemplateConfigurationError('回归礼包勾选检测区域小于模板')
    blue, green, red = cv2.split(region.astype(np.int16))
    green_shape = ((green >= 170) & (green - red >= 60) & (green >= blue)).astype(np.uint8)
    # 用绿勾形状确认选中状态，整块绿色衣服也不能当作勾选。
    scores = cv2.matchTemplate(green_shape, tick, cv2.TM_CCOEFF_NORMED)
    return float(scores.max()) >= target['threshold']


def handle_login_return(client, action, *, template_matcher=find_template_in_png,
                        asset_root=Path('.'), sleep=time.sleep):
    images = ImageRecognition(client, template_matcher, asset_root, sleep)
    welcome = action['welcome']
    center, _ = images.find(welcome)
    if center is None:
        LOGGER.info('未发现我回来了，继续确认主界面')
        return

    selected = action['selected']
    template = _load_template(images.asset_root / selected['template'])
    alpha = template[:, :, 3] if template.ndim == 3 and template.shape[2] == 4 else None
    if alpha is None or not alpha.any() or alpha.all():
        raise TemplateConfigurationError('回归礼包勾选模板需要透明背景和绿色勾形状')
    tick = (alpha > 0).astype(np.uint8)
    _tap(images, center, welcome['name'])

    claim = action['claim']
    center = _wait_for(images, claim['name'], lambda png: images.match(png, claim)[0])
    _tap(images, center, claim['name'])

    confirm = action['confirm']

    def observe_choice(png):
        confirm_center, _ = images.match(png, confirm)
        if confirm_center is None:
            return None
        return confirm_center, _first_ninja_is_selected(png, selected, tick)

    center, first_selected = _wait_for(images, '忍者选择页', observe_choice)
    if not first_selected:
        _tap(images, FIRST_NINJA_CHECKBOX, '第一个忍者勾选框')

        def observe_selected(png):
            choice = observe_choice(png)
            return choice[0] if choice and choice[1] else None

        center = _wait_for(images, '第一个忍者已选中', observe_selected)
    _tap(images, center, confirm['name'])

    # 选人页尚未退出时，通用关闭模板可能匹配到页面装饰。
    _wait_for(images, '确认选择后退出忍者选择页', lambda png: images.match(png, confirm)[0] is None)
