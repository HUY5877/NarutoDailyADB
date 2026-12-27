"""结算卡住时用模型识别前景，由结算流程执行点击。"""
from __future__ import annotations

import logging
import time

import cv2

from naruto_daily.common.execution import current_execution, retry_observation, stage_timeout
from naruto_daily.common.visual import VisualError
from naruto_daily.llm.diagnostics import model_request_context
from naruto_daily.llm.scene_choices import SECRET_RESULT_FALLBACK
from .hud import gray_frame
from .memory import wait_for_windows_memory


LOGGER = logging.getLogger('naruto_daily')
SECRET_RESULT_FALLBACK_INTERVAL = 10
LOCAL_PRIORITY = {'room', 'room_transition', 'lobby', 'ninja_selection', 'dialog'}


def _same_foreground(before, after):
    if before == after:
        return True
    first, last = gray_frame(before), gray_frame(after)
    if first is None or last is None:
        return False
    # 允许倒计时和小范围粒子动画。中央提示与实际落点都必须基本不变。
    for area in (cv2.absdiff(first[100:380, 200:760], last[100:380, 200:760]),
                 cv2.absdiff(first[400:500, 400:560], last[400:500, 400:560])):
        if (area > 28).mean() > .05:
            return False
    return True


def result_screenshot(client, images, deadline):
    # 复查、补查和模型重试都要取新图。等内存恢复的时间也计入结算时限。
    if wait_for_windows_memory(images.sleep, fighting=True) and images.elapsed >= deadline:
        raise VisualError('秘境结算等待内存恢复后已超时，未继续点击')
    return client.screenshot()


def observe_result_fallback(client, images, model, *, probe, deadline, clock=time.monotonic,
                            on_reward=None):
    """每次网络重试整组重拍；一次正常的 unknown 结果交回外层轮询。"""
    def remaining():
        budget = stage_timeout(deadline - images.elapsed)
        if budget <= 0:
            raise VisualError('秘境结算兜底识别超时，未继续点击')
        return budget

    def capture():
        return result_screenshot(client, images, deadline)

    def observe():
        remaining()
        png = capture()
        state = probe(png)
        remaining()
        if state is not None and state[0] in LOCAL_PRIORITY:
            LOGGER.info('[秘境结算兜底] 新截图已由本地识别为 %s，跳过模型', state[0])
            return state

        started, elapsed = clock(), images.elapsed
        try:
            with model_request_context('秘境结算兜底'):
                # worker 由场景层重做截图与本地检查；独立执行也不能重发旧截图。
                kwargs = {} if current_execution() is not None else {'refresh_image': capture}
                result = model.complete_json(png, SECRET_RESULT_FALLBACK,
                                             timeout_seconds=remaining(), **kwargs)
        finally:
            if current_execution() is None:
                # 刷新图片时可能已通过 images.sleep 计入等待。
                images.elapsed = max(images.elapsed, elapsed + (clock() - started))
        remaining()
        page = result.get('page') if isinstance(result, dict) else None
        if not isinstance(page, str) or page not in {'room', 'reward', 'failure', 'unknown'}:
            raise VisualError('秘境结算兜底返回了无效页面，未点击')
        LOGGER.info('[秘境结算兜底] page=%s，耗时 %.2f 秒', page, max(0, clock() - started))
        if page == 'reward' and on_reward is not None:
            # 请求帧已确认成功，即使随后自动回房，也要保留这次结算证据。
            on_reward()

        # 请求可能耗时数秒；响应后重新检查，防止已回房或进入忍者页仍点旧奖励。
        latest_png = capture()
        latest = probe(latest_png)
        remaining()
        if latest is not None:
            LOGGER.info('[秘境结算兜底] 响应后本地复查为 %s，按最新页面处理', latest[0])
            return latest
        # 页面有变化且本地无法确认时，旧截图给出的判断不能给下一帧授权。
        return (page, None) if _same_foreground(png, latest_png) else ('unknown', None)

    return retry_observation(observe, name='秘境结算兜底')
