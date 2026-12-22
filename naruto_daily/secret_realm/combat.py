"""秘境独立战斗循环。先看前景、再决定一个动作，不跨页面排队发招。"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import ExitStack
from functools import partial
import logging
from pathlib import Path
import time

import cv2

from naruto_daily.battle import BattleSummary
from naruto_daily.common.execution import check_execution, retry_observation
from naruto_daily.common.recognition import ImageRecognition
from naruto_daily.common.visual import (
    NonRetryableVisualError, TemplateConfigurationError, VisualError, _decode_png, clear_frame_cache,
    find_template_in_png,
)
from naruto_daily.llm.diagnostics import model_request_context
from naruto_daily.llm.scene_choices import BATTLE_COMPLETION
from .hud import battle_controls_visible, gray_frame, has_dialog, realm_title, victory_animation, waiting_for_result
from .pre_battle import UnconfirmedRealm
from .memory import check_memory, wait_for_windows_memory
from .result_detection import failure_animation_pending, reward_under_lightning, secret_failure_visible
from .strategy import Command, Strategy
from .vision import observe


LOGGER = logging.getLogger('naruto_daily')
MAX_FRAME_AGE = 1.5
VICTORY = '秘境胜利动画'
DEFEAT = '秘境失败结算'


class Controls:
    def __init__(self, client, battle, stack, fast):
        self.client = client
        self.stack = stack
        self.fast = getattr(client, 'battle_taps', None) if fast else None
        self.channels = {}
        self.shared = None
        self.points = {button['name']: (button['x'], button['y']) for button in battle['buttons']}
        self.points.update({'特殊秘卷': (1730, 442), '替身': (1302, 965)})
        self.offset = 0

    def send(self, command: Command, fresh):
        if command.move:
            dx, dy, duration = command.move
            if fresh():
                self.client.swipe(327, 825, 327 + dx*135, 825 + dy*135, duration)
            return 0
        points = tuple(self.points[name] for name in command.keys if name in self.points)
        if not points:
            return 0
        # 一次出招结束后才会处理新画面。替身、秘卷和缩短的连招可沿用已确认的触点，
        # 不必在受击时临时启动另一个 ADB 进程。老客户端仍按原来的固定组合发送。
        if self.shared is not None and len(points) <= len(self.shared.points):
            return len(points) if self.shared.tap_at(points, can_send=fresh) else 0
        if len(points) > 1 and self.fast:
            if points not in self.channels:
                self.channels[points] = self.stack.enter_context(self.fast(points))
            batch = self.channels[points]
            if batch is not None:
                if hasattr(batch, 'tap_at'):
                    self.shared = batch
                return len(points) if batch(can_send=fresh) else 0
        if not fresh():
            return 0
        # 无多点触摸时也只在本帧下发一次输入，不串行补发旧指令。
        self.client.tap(*points[self.offset % len(points)])
        self.offset += 1
        return 1


def _finished_by_model(model, png, timeout):
    with model_request_context('秘境未知前景复查'):
        result = model.complete_json(png, BATTLE_COMPLETION, timeout_seconds=timeout)
    return (isinstance(result, dict) and result.get('finished') is True and result.get('page') == 'finished')


def run_battle(client, battle, *, template_matcher=find_template_in_png, asset_root=Path('.'),
               sleep=time.sleep, model=None, end_detector=None, before_attack=None,
               prefer_fast_taps=True, strategy=None, clock=time.monotonic) -> BattleSummary:
    # 本循环只区分命中与否，其他调用者仍能拿到未命中时的实际相似度。
    matcher = template_matcher
    if matcher is find_template_in_png:
        matcher = partial(matcher, presence_only=True)
    images = ImageRecognition(client, matcher, asset_root, sleep)
    strategy = strategy or Strategy(None)
    capture = getattr(client, 'battle_screenshot', client.screenshot)
    start = clock()
    started = None
    last_reason = None
    last_logged = -100.
    next_progress = 30.
    next_android_check = 0.
    stale_frames = 0
    taps = 0
    unknown_since = None
    model_at = -100.
    entered = False
    resume_frames = 0
    boss_wait_until = 0.
    model_title = False
    timeout = min(float(battle['timeout_seconds']), 600)
    loading = min(float(battle['start_timeout_seconds']), 60)
    targets = battle['end_targets']
    # 仅并行内置的本地模板匹配。模型、外部匹配器仍在主线程按配置顺序短路。
    parallel_targets = (template_matcher is find_template_in_png and 2 <= len(targets) <= 3
                        and all('template' in target and 'main_menu' not in target for target in targets))

    def elapsed():
        return max(images.elapsed, clock() - start)

    def remaining():
        check_execution()
        return (loading if started is None else started + timeout) - elapsed()

    def read_frame():
        nonlocal model_at, entered, model_title, resume_frames, boss_wait_until
        nonlocal next_android_check
        if entered:
            # 上一帧的结算和场景识别均已结束，取新图前释放旧位图及其解码结果。
            clear_frame_cache()
        # Windows 提交余量可能在五秒内耗尽。每次取图（含重试）都查本机，安卓仍每五秒查一次。
        if entered and elapsed() >= next_android_check:
            check_memory(client, images.sleep, fighting=True)
            next_android_check = elapsed() + 5.
        else:
            wait_for_windows_memory(images.sleep, fighting=True)
        if remaining() <= 0:
            raise NonRetryableVisualError('秘境观察超时，未下发输入')
        taken = clock()
        png = capture()
        if remaining() <= 0:
            raise NonRetryableVisualError('秘境观察超时，未下发输入')
        gray = gray_frame(png)
        if has_dialog(gray):
            if resume_frames:
                resume_frames = 3  # 弹窗打断了连续确认，关闭后重新计数。
            return 'hold', '有前景弹窗', taken
        if end_detector:
            end = end_detector(png)
            if end:
                return 'end', end, taken
        # 复用两条识别线程，所有任务只读同一帧。异常重拍前也要等它们结束。
        failure = checks.submit(secret_failure_visible, png)
        victory = checks.submit(victory_animation, gray)
        pending = {}
        target_name = None
        try:
            if entered and parallel_targets and gray is not None:
                _decode_png(png)  # 先填只读缓存，避免多个线程同时解码整幅彩色画面。
                for i, target in enumerate(targets[1:], 1):
                    pending[i] = checks.submit(images.match, png, target)
            for i, target in enumerate(targets):
                try:
                    result = pending[i].result() if i in pending else images.match(png, target)
                except TemplateConfigurationError:
                    # 低分辨率失败页可能放不下奖励模板。优先项已命中时，后续模板原本也不会匹配。
                    if target_name is None and not failure.result():
                        raise
                    if not pending:
                        break
                    continue
                if target_name is not None:
                    continue  # 取回并行任务的异常，但不覆盖优先命中的目标。
                if (result[0] is not None
                        or (target.get('template') == 'assets/secret_reward_overlay.png'
                            and reward_under_lightning(gray))):
                    target_name = target['name']
                    if not pending:
                        break
        finally:
            wait((failure, victory, *pending.values()))
        lost, won = failure.result(), victory.result()
        if lost:
            return 'end', DEFEAT, taken
        if target_name is not None:
            return 'end', target_name, taken
        if won:
            return 'end', VICTORY, taken
        if waiting_for_result(gray) or failure_animation_pending(gray):
            resume_frames = 3
            return 'hold', '等待服务器结算', taken
        pause = images.match(png, battle['battle_marker'])[0] is not None
        title = realm_title(gray)
        # 横幅消失时胜负字样可能还在放大。确实恢复战斗时，连续三帧确认同一张图才重新出招。
        if resume_frames:
            same_battle = pause and title and (not entered or title == strategy.realm)
            resume_frames = resume_frames - 1 if same_battle else 3
            if resume_frames and not (entered and same_battle and taken < boss_wait_until):
                return 'hold', '等待服务器结算', taken
        # 只有从开场就需要模型读图名的场次可用双标记替代标题。已读到的标题消失时停手。
        alternate = (model_title if entered else before_attack is not None)
        if not pause or (not title and not (alternate and battle_controls_visible(gray))):
            # 未知画面只可请求结束判断，模型认为仍在战斗也不能授权点击。
            if (model is not None and unknown_since is not None and elapsed()-unknown_since >= 3
                    and elapsed()-model_at > 8 and remaining() > 0):
                model_at = elapsed()
                if _finished_by_model(model, png, min(remaining(), 15)):
                    return 'end', '秘境模型确认结束', taken
            return 'hold', '重新确认战斗前景', taken
        if not entered:
            if before_attack:
                try:
                    summary = before_attack(png)
                except UnconfirmedRealm:
                    return 'hold', '未能确认秘境地图', taken
                if summary is not None:
                    return 'end', summary.end_target, taken
            strategy.realm = title or strategy.realm
            if not strategy.realm:
                return 'hold', '未能确认秘境地图', taken
            model_title = not title
            # 名称识别、导航可能耗时。原帧绝不用于出招。
            entered = True
            return 'enter', strategy.realm, taken
        if gray is None or (title and title != strategy.realm):
            return 'hold', '战斗画面或地图已变化', taken
        if title:
            model_title = False
        screen = _decode_png(png)
        if screen.shape[:2] != (1080, 1920):
            raise NonRetryableVisualError('秘境画面尺寸已变化，停止操作')
        scene = observe(cv2.resize(screen, (960, 540), interpolation=cv2.INTER_AREA), gray, strategy.realm)
        # 首领倒下后可能还会显示技能键。红叉只用于停手，胜负仍看结算。
        if scene.boss_cross:
            boss_wait_until = taken + 4
        elif scene.boss_cross_pending and not boss_wait_until:
            # 黄条可能还在缩短，先看一秒。雷光遮住读数时沿用空槽的四秒。
            # 从读完第一张图开始算，后续未确认的红叉不续时。
            boss_wait_until = clock() + (1 if scene.bar_percent else 4)
        # 砂尘会遮住空槽，紧接着整条面板消失。短时间内须重新看见首领有血才恢复。
        if taken < boss_wait_until and not scene.bar_percent:
            resume_frames = 3
        if resume_frames or (scene.boss_cross_pending and taken < boss_wait_until):
            return 'hold', '等待服务器结算', taken
        return 'play', scene, taken

    with ExitStack() as stack:
        stack.callback(clear_frame_cache)
        checks = stack.enter_context(ThreadPoolExecutor(max_workers=2, thread_name_prefix='secret-frame'))
        controls = Controls(client, battle, stack, prefer_fast_taps)
        while remaining() > 0:
            kind, value, taken = retry_observation(read_frame, name='秘境战斗前景')
            now = elapsed()
            if remaining() <= 0:
                break
            if kind == 'end':
                LOGGER.info('秘境停手，%s，用时 %.1f 秒，按键 %d 次', value, now, taps)
                return BattleSummary(taps, value)
            if kind == 'enter':
                started = now
                unknown_since = None
                native = getattr(client, 'battle_capture', None)
                if native and not model_title:
                    stack.enter_context(native(lambda png: realm_title(gray_frame(png)) == strategy.realm))
                continue
            if kind == 'hold':
                if unknown_since is None:
                    unknown_since = now
                if last_reason != value:
                    LOGGER.info('秘境暂不操作，%s', value)
                last_reason = value
                if now - unknown_since > (60 if value == '等待服务器结算' else 25):
                    raise NonRetryableVisualError(f'秘境长时间无法确认前景（{value}），已停手')
                delay = 1. if value == '未能确认秘境地图' else .42
                if value == '等待服务器结算' and taken < boss_wait_until:
                    delay = .12
                images.sleep(min(delay, max(0, remaining())))
                continue
            unknown_since = None
            scene = value

            def fresh():
                return remaining() > 0 and clock() - taken <= MAX_FRAME_AGE

            if not fresh():
                stale_frames += 1
                if stale_frames == 2 and capture != client.screenshot:
                    # 远程设备传输整张原始帧可能比设备端压缩更慢。换通道后必须重新取图。
                    capture = client.screenshot
                    LOGGER.warning('秘境连续两帧超过 %.1f 秒，本场改用普通截图', MAX_FRAME_AGE)
                elif stale_frames == 1 or stale_frames % 20 == 0:
                    LOGGER.info('秘境截图处理超过 %.1f 秒，已连续丢弃 %d 帧', MAX_FRAME_AGE, stale_frames,
                                extra={'backend_only': True})
                images.sleep(.1)
                continue
            stale_frames = 0
            battle_time = now - started
            command = strategy.decide(scene, battle_time)
            if command.reason != last_reason or now - last_logged > 8:
                LOGGER.info('【%s %.1f 秒】%s，生命估计 %s，首领剩余管数 %s，当前管百分比 %s，位置 %s，目标 %s',
                            strategy.realm, battle_time, command.reason, strategy.last_hp, strategy.bars,
                            strategy.bar_percent, scene.player, scene.enemy,
                            extra={'backend_only': True, 'file_only': True})
                last_reason, last_logged = command.reason, now
            if battle_time >= next_progress:
                hp = f'约 {strategy.last_hp}%' if scene.hp is not None and strategy.last_hp is not None else '未确认'
                bars = f'约 {strategy.bars} 管' if strategy.bars and scene.bars == strategy.bars else '未确认'
                LOGGER.info('【%s %.0f 秒】%s，生命%s，首领剩余%s', strategy.realm, battle_time, command.reason, hp, bars)
                next_progress = battle_time + 30
            taps += controls.send(command, fresh)
            delay = max(float(battle['tap_interval_seconds']), .06 if command.keys else .12)
            images.sleep(min(delay, max(0, remaining())))
    raise VisualError('秘境等待战斗结束超时，已停止操作，未主动退出')
