"""秘境开场核验。优先读本地图名，不因地图类型自动退出。"""
from __future__ import annotations

import itertools
import logging
import time
from enum import Enum

from naruto_daily.common.visual import NonRetryableVisualError, VisualError
from naruto_daily.llm.client import MultimodalError
from naruto_daily.llm.prompts import SECRET_BATTLE_REALM
from naruto_daily.llm.diagnostics import model_request_context
from naruto_daily.common.execution import current_execution, stage_timeout
from .navigation import navigate_to_poison_seal
from .hud import gray_frame, has_dialog, realm_title, victory_animation, waiting_for_result
from .result_detection import reward_under_lightning, secret_failure_visible


LOGGER = logging.getLogger('naruto_daily')


class BattlePreparation(Enum):
    READY = 'ready'
    FINISHED = 'finished'


class UnconfirmedRealm(MultimodalError):
    """当前帧无法辨认地图，下次尝试需要重新截图。"""


def identify_battle_realm(images, model, action, *, clock=time.monotonic, png=None, name_checks=None):
    """战斗模块提供当前帧；未确认名称时停止输入，由调用方重新观察。"""
    deadline = images.elapsed + stage_timeout(action['timeout_seconds'])
    if name_checks is None:
        name_checks = itertools.count(1)

    def probe(png):
        gray = gray_frame(png)
        if has_dialog(gray) or waiting_for_result(gray):
            return None
        if victory_animation(gray) or secret_failure_visible(png) or reward_under_lightning(gray):
            return '已结束'
        if any(images.match(png, target)[0] is not None for target in action['battle']['end_targets']):
            return '已结束'
        local = realm_title(gray)
        if local:
            return local
        if images.elapsed >= deadline:
            raise MultimodalError('秘境副本名称识别超时')
        calls = next(name_checks)
        if current_execution() is None and calls > action['multimodal']['max_calls']:
            raise MultimodalError('秘境副本名称识别达到模型调用上限，未攻击或退出')
        start = clock()
        try:
            with model_request_context('秘境名称识别'):
                result = model.complete_json(png, SECRET_BATTLE_REALM,
                                             timeout_seconds=stage_timeout(deadline-images.elapsed))
        finally:
            if current_execution() is None:
                images.elapsed += max(0, clock()-start)
        if images.elapsed >= deadline:
            raise MultimodalError('秘境副本名称识别超时，忽略迟到结果')
        name = result.get('realm_name') if isinstance(result, dict) and result.get('page') == 'battle' else None
        if not isinstance(name, str) or not 3 <= len(name.strip()) <= 20 or not name.strip().endswith('秘境'):
            name = None
        call_progress = (f'{calls} 次（由总时限约束）' if current_execution() is not None
                         else f"{calls}/{action['multimodal']['max_calls']} 次")
        LOGGER.info('模型识别秘境副本：%s；调用 %s', name or '未确认', call_progress)
        return name.strip() if name else None

    if png is not None:
        name = probe(png)
        if name is None:
            raise UnconfirmedRealm('秘境副本名称尚未确认，保持停止点击并重新截图')
        return name

    while images.elapsed < deadline:
        name = images.check(probe, lambda name: name is not None, '秘境副本名称', deadline=deadline)
        if name is not None:
            return name
        images.sleep(min(action['poll_seconds'], max(0, deadline-images.elapsed)))
    raise MultimodalError('秘境副本名称识别超时，未攻击或退出')


def prepare_secret_battle(images, model, action, *, clock=time.monotonic, png=None, strategy=None,
                          name_checks=None) -> BattlePreparation:
    """未见本地标题且模型确认毒风时，保留原有导航作为备用。"""
    name = identify_battle_realm(images, model, action, clock=clock, png=png, name_checks=name_checks)
    if name == '已结束':
        return BattlePreparation.FINISHED
    if name in {'溶岩秘境', '熔岩秘境'}:
        name = '落岩秘境'
    LOGGER.info('已确认%s，按当前画面处理机制', name)
    if strategy is not None:
        strategy.realm = name
    if name == '毒风秘境' and realm_title(gray_frame(png)) is None:
        LOGGER.info('确认毒风秘境，先调用导航 agent 走到封印处，再开始战斗')
        try:
            result = navigate_to_poison_seal(images, model)
        except VisualError as error:
            raise NonRetryableVisualError(str(error)) from None
        if result.status == 'finished':
            LOGGER.info('毒风导航期间已出现失败或胜利结算，停止导航并返回房间重新检查挑战券：%s', result.observation)
            return BattlePreparation.FINISHED
        if result.reached:
            if strategy is not None:
                strategy.unsealed = True
            LOGGER.info('毒风 agent 本轮证据满足解封条件：%s；共移动 %d 步，进入战斗模块', result.observation, result.steps)
            return BattlePreparation.READY
        if result.status == 'max_steps':
            raise NonRetryableVisualError(f'毒风导航 {result.steps} 步仍未确认解封，已停手并保留战斗')
        raise NonRetryableVisualError('毒风导航未确认到达，停止且不进入战斗')
    return BattlePreparation.READY
