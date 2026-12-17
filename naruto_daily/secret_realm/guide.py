"""从主界面经忍界指引进入秘境。只在命令行显式选择该入口时执行。"""
from __future__ import annotations

import logging

import cv2

from naruto_daily.common.recognition import ImageRecognition
from naruto_daily.common.visual import NonRetryableVisualError
from .hud import _templates, gray_frame, has_dialog


LOGGER = logging.getLogger('naruto_daily')


def _locate(gray, key, box):
    left, top, right, bottom = box
    area = gray[top:bottom, left:right]
    template = _templates()[key]
    h, w = template.shape
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED))
    # 弹层背后被压暗的字样也可能得到很高的相关度。
    if score >= .84 and cv2.absdiff(area[y:y+h, x:x+w], template).mean() <= 32:
        return (left+x)*2+w, (top+y)*2+h
    return None


def _read(png):
    gray = gray_frame(png)
    if gray is None or has_dialog(gray):
        raise NonRetryableVisualError('忍界指引画面无效或有弹窗，已停止操作')
    return gray


def _home(png):
    gray = _read(png)
    if _locate(gray, 'home_activity', (855, 12, 960, 105)):
        label = _locate(gray, 'home_guide', (655, 442, 835, 540))
        if label:
            return label[0], label[1] - 54  # 点击字样上面的卷轴图标
    return None


def _guide(png):
    gray = _read(png)
    if not (_locate(gray, 'guide_board', (740, 68, 860, 115))
            and _locate(gray, 'guide_rewards', (735, 295, 870, 360))):
        return None
    # 中间是玩法示意图，示意图中的建房和匹配一律不点。
    if _locate(gray, 'guide_title', (390, 64, 545, 116)):
        go = _locate(gray, 'guide_go', (616, 427, 752, 492))
        return ('go', go) if go else None
    tab = _locate(gray, 'guide_tab', (46, 68, 164, 488))
    return ('tab', tab) if tab else ('scroll', None)


def enter_from_guide(client, lobby, *, template_matcher, asset_root, sleep):
    images = ImageRecognition(client, template_matcher, asset_root, sleep)

    def confirm(probe, name):
        first = images.check(probe, bool, name)
        if not first:
            raise NonRetryableVisualError(f'未确认{name}，已停止操作')
        images.sleep(.25)
        frame = client.screenshot()
        if probe(frame) != first:
            raise NonRetryableVisualError(f'{name}复查时已变化，已停止操作')
        return first, frame

    home, _ = confirm(_home, '主界面忍界指引入口')
    client.tap(*home)
    images.sleep(1.2)
    (action, center), frame = confirm(_guide, '忍界指引任务列表')
    unchanged = 0
    for _ in range(5):
        if action != 'scroll' or unchanged >= 3:
            break
        # 初始选中项和每次实际滑动距离会变。只比较左栏文字，忽略中央演示动画。
        before = gray_frame(frame)[76:477, 64:157]
        client.swipe(174, 220, 174, 828, 500)
        images.sleep(.85)
        (action, center), frame = confirm(_guide, '忍界指引任务列表')
        after = gray_frame(frame)[76:477, 64:157]
        unchanged = unchanged + 1 if cv2.absdiff(before, after).mean() < 10 else 0
    if action == 'tab':
        client.tap(*center)
        images.sleep(.55)
        (action, center), _ = confirm(_guide, '秘境探险和即刻前往按钮')
    if action != 'go':
        raise NonRetryableVisualError('未确认秘境探险详情，未点击即刻前往')
    client.tap(*center)
    LOGGER.info('已通过忍界指引前往秘境探险，等待大厅出现')
    images.sleep(.65)

    def at_lobby(png):
        gray = _read(png)
        return (not _locate(gray, 'guide_board', (740, 68, 860, 115))
                and images.match(png, lobby)[0] is not None)

    if not images.check(at_lobby, bool, '秘境大厅创建房间按钮'):
        raise NonRetryableVisualError('从忍界指引前往秘境后未确认大厅，未创建房间')
