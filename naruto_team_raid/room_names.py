"""团本房间的本机文字识别。只读队名、昵称或系统提示正文，不保留文字。"""
from base64 import b64encode
import logging
from pathlib import Path
import re
import subprocess
import sys

import cv2
import numpy as np

LOGGER = logging.getLogger('naruto_daily')
PROMOTION = re.compile(
    r'(?:抖[音暗]|快手|斗鱼|虎牙|小红书)(?:搜|看|找|直播)|搜.{1,4}(?:团本|车队|直播间)'
    # 昵称里的谐音引流，识别时“暗”也会读成“喑”。只认同行开头的完整短语和后续搜索词。
    r'|^[抖蚪][暗喑]嗖[\u4e00-\u9fffA-Za-z0-9]{2,}$'
    r'|有偿带|付费带|代打接单|接单代打|团本代[打刷]|代[打刷]团本|带老板|老板上车|包过加'
    r'|(?:进团|上车|团本|带过|带刷|代打|代肝)加[微薇vq](?:$|\d)'
    r'|(?:团本|包过|带过|带刷|代打|代肝|加)(?:微[信亻]|v信|vx|qq|q群|群|v\d)',
    re.IGNORECASE,
)


def promotes(text):
    # 同名或使用平台名本身不够。不能把两名玩家的名字连成一句广告。
    return any(PROMOTION.search(re.sub(r'[\s.·_-]', '', line)) for line in text.splitlines())


def names_image(frame):
    """一行一个名字。首个角色卡在十二人布局中靠近左边缘。"""
    if frame.twelve_seats:
        boxes = [(x, y, 145, 28) for y in (312, 578) for x in (140, 355, 570, 822, 1037, 1252)]
    else:
        boxes = [(x, y, 176, 33) for y in (329, 608) for x in (372, 709, 1065)]
    boxes.insert(0, (416, 16, 158, 34))
    page = np.full((len(boxes) * 49, 204), 255, np.uint8)
    for index, (x, y, w, h) in enumerate(boxes):
        gray = cv2.cvtColor(frame.bgr[y:y + h, x:x + w], cv2.COLOR_BGR2GRAY)
        if index and frame.twelve_seats:
            # 先放大较小的昵称再增强对比度，保留细笔画。首行队名保持原尺寸。
            w, h = 166, 32
            gray = cv2.resize(gray, (w, h), interpolation=cv2.INTER_CUBIC)
        top = index * 49 + 7
        page[top:top + h, 14:14 + w] = 255 - np.uint8(np.clip((gray.astype('int16') - 70) * 1.7, 0, 255))
    return page


def read_text(page):
    # Windows 自带中文 OCR。图片只走标准输入，不拼入命令、日志或网络请求。
    if sys.platform != 'win32':
        return ''
    image = cv2.resize(page, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    try:
        script = Path(__file__).with_name('room_names.ps1').read_text(encoding='utf-8')
        result = subprocess.run(
            ['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script],
            input=b64encode(cv2.imencode('.png', image)[1]), stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=2, check=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        LOGGER.debug('本机文字识别不可用，跳过文字判断')
        return ''
    return result.stdout.decode('utf-8', errors='replace')


def read_promotion(page):
    return promotes(read_text(page))


def room_closed_notice(frame):
    """只接受蓝色标题栏下的离队通知，不接受询问、招募消息或带可变昵称的文字。"""
    header = cv2.inRange(frame.hsv[202:240, 446:586], (94, 80, 45), (120, 255, 180))
    if cv2.countNonZero(header) < header.size * .8:
        return False
    body = cv2.cvtColor(frame.bgr[291:420, 423:1017], cv2.COLOR_BGR2GRAY)
    text = read_text(cv2.threshold(body, 212, 255, cv2.THRESH_BINARY_INV)[1])
    return bool(re.fullmatch(
        r'(?:(?:团长|队长)已?解散了?(?:团队|队伍)|(?:团队|队伍)已(?:被团长|被队长)?解散'
        r'|[您你]已?被(?:团长|队长)?(?:移出|踢出|请离)了?(?:团队|队伍))[。！!]?',
        re.sub(r'\s+', '', text),
    ))
