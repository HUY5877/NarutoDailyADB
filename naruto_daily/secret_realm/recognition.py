"""秘境房间挑战券读取：未知不等于零，不混用过期券数。"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from naruto_daily.llm.client import MultimodalError
from naruto_daily.llm.prompts import SECRET_REALM_TICKETS
from naruto_daily.common.execution import current_execution, stage_timeout
from .hud import dialog_visible, local_ticket_count


LOGGER = logging.getLogger('naruto_daily')


@dataclass(frozen=True)
class RoomState:
    tickets: int
    deploy_center: tuple[int, int]


def parse_tickets(result: dict) -> int | None:
    if not isinstance(result, dict) or not {'page', 'tickets'}.issubset(result):
        raise MultimodalError('秘境挑战券识别结果缺少字段')
    if result['page'] != 'room' or result['tickets'] is None:
        return None
    count = result['tickets']
    if type(count) is not int or count < 0:
        raise MultimodalError('秘境剩余挑战券必须是非负整数或 null')
    return count


def room_button(images, png, action):
    if dialog_visible(png):
        return None
    return images.match(png, action['deploy_button'])[0]


def wait_for_tickets(images, model, action, *, clock=time.monotonic):
    deadline = images.elapsed + stage_timeout(action['timeout_seconds'])
    calls = 0

    def probe(png):
        nonlocal calls
        center = room_button(images, png, action)
        if center is None:
            return None
        if images.elapsed >= deadline:
            raise MultimodalError('秘境挑战券读取超时')
        count = local_ticket_count(png)
        if count is not None:
            LOGGER.info('本地确认剩余挑战券为 %d 张', count)
            return RoomState(count, center)
        if current_execution() is None and calls >= action['multimodal']['max_calls']:
            raise MultimodalError('秘境挑战券读取达到模型调用上限')
        start = clock()
        try:
            result = model.complete_json(png, SECRET_REALM_TICKETS,
                                         timeout_seconds=stage_timeout(deadline-images.elapsed))
            calls += 1
        finally:
            if current_execution() is None:
                images.elapsed += max(0, clock()-start)
        if images.elapsed >= deadline:
            raise MultimodalError('秘境挑战券读取超时，忽略迟到的结果')
        count = parse_tickets(result)
        call_progress = (f'{calls} 次（由总时限约束）' if current_execution() is not None
                         else f"{calls}/{action['multimodal']['max_calls']} 次")
        LOGGER.info('模型读取秘境剩余挑战券：%s；调用 %s',
                    count if count is not None else '未确认', call_progress)
        return RoomState(count, center) if count is not None else None

    round_number = 0
    while images.elapsed < deadline:
        round_number += 1
        LOGGER.info('[秘境券数 第%d轮] 等待出战房间并核对剩余总券数，未确认则补查，剩余 %.2f 秒',
                    round_number, deadline-images.elapsed)
        count = images.check(probe, lambda result: result is not None, '秘境剩余挑战券', deadline=deadline)
        if count is not None:
            return count
        delay = min(action['poll_seconds'], max(0, deadline-images.elapsed))
        if delay:
            images.sleep(delay)
    raise MultimodalError('秘境房间或挑战券读取超时，未继续出战')
