"""秘境探险任务，房间刷新后重新核对券数，不对网络重试重复出战。"""
from __future__ import annotations

import itertools
import logging
import time
from contextlib import nullcontext
from pathlib import Path

from naruto_daily.battle import BattleSummary
from naruto_daily.common.recognition import ImageRecognition
from naruto_daily.common.execution import current_execution, stage_timeout
from naruto_daily.common.visual import NonRetryableVisualError, VisualError, find_template_in_png
from naruto_daily.llm.client import MultimodalClient
from .recognition import RoomState, room_button, wait_for_tickets
from .combat import DEFEAT, VICTORY, run_battle
from .strategy import Strategy
from .hud import (can_close_victory, dialog_visible, gray_frame, has_dialog, local_ticket_count,
                  room_ticket_label_visible, ticket_row, victory_animation)
from .pre_battle import BattlePreparation, prepare_secret_battle
from .deployment import wait_after_deploy
from .result_detection import reward_under_lightning, secret_failure_visible
from .result_fallback import (LOCAL_PRIORITY, SECRET_RESULT_FALLBACK_INTERVAL, observe_result_fallback,
                              result_screenshot)
from .ninja_selection import find_ninja_selection_return
from .memory import check_memory, wait_for_windows_memory


LOGGER = logging.getLogger('naruto_daily')


def _ninja_selection_end(png):
    if find_ninja_selection_return(png) is not None:
        return '秘境更换忍者页'
    return None


def _enter_room(client, images, action):
    deadline = images.elapsed + stage_timeout(action['timeout_seconds'])
    round_number = 0

    def inspect(png):
        if dialog_visible(png):
            return None, None
        if images.match(png, action['deploy_button'])[0] is not None:
            return 'room', None
        center = images.match(png, action['create_room'])[0]
        return ('lobby', center) if center else (None, None)

    def check():
        return images.check(inspect, lambda state: state[0] is not None, '秘境房间或大厅', deadline=deadline)

    while images.elapsed < deadline:
        round_number += 1
        LOGGER.info('[秘境建房 第%d轮] 先确认是否已在房间，否则查找创建房间；未确认则继续等候', round_number)
        page, _ = check()
        if page == 'room':
            return
        if page == 'lobby':
            images.sleep(action['pre_click_wait_seconds'])
            page, center = check()
            if page == 'room':
                return
            if page == 'lobby' and images.elapsed < deadline:
                client.tap(*center)
                LOGGER.info('已创建秘境房间，等待 %g 秒刷新', action['post_click_wait_seconds'])
                images.sleep(action['post_click_wait_seconds'])
                return
        images.sleep(min(action['poll_seconds'], max(0, deadline-images.elapsed)))
    raise VisualError('秘境创建房间超时')


def _result_capture(images, action, target):
    """战斗通道已经关闭。只为明确的胜负重开截图，首帧核对不记奖励、不点击。"""
    capture = getattr(images.client, 'secret_room_capture', None)
    cards, reward = action['result_marker'], action['reward_overlay']
    if not capture or target not in (VICTORY, DEFEAT, cards['name'], reward['name']):
        return nullcontext()

    def verify(png):
        gray = gray_frame(png)
        if gray is None or has_dialog(gray):
            return False
        if target == DEFEAT:
            return secret_failure_visible(png)
        # 胜利动画可能已经进入翻牌或奖励层，反向变化则重新从 ADB 取图。
        return ((target == VICTORY and victory_animation(gray))
                or (target != reward['name'] and images.match(png, cards)[0] is not None)
                or images.match(png, reward)[0] is not None or reward_under_lightning(gray))

    return capture(verify)


def finish_secret_result(client, images, action, *, exited_battle=False, result_confirmed=False,
                         on_success=None, model=None, clock=time.monotonic) -> bool:
    """处理结算或误入的更换忍者页。返回是否经过大厅重新建房。"""
    deadline = images.elapsed + stage_timeout(action['timeout_seconds'])
    scoped = current_execution() is not None
    return_clicked = False
    dismiss_enabled = exited_battle or result_confirmed
    success_reported = False
    last_layer = None
    blank_taps = 0

    def report_success():
        nonlocal success_reported
        if not exited_battle and on_success is not None and not success_reported:
            on_success()
            success_reported = True

    def probe(png):
        if dialog_visible(png):
            return 'dialog', None
        center = find_ninja_selection_return(png)
        if center is not None:
            return 'ninja_selection', center
        if images.match(png, action['deploy_button'])[0] is not None:
            return 'room', None
        if images.match(png, action['create_room'])[0] is not None:
            return 'lobby', None
        gray = gray_frame(png)
        if room_ticket_label_visible(gray):
            return 'room_transition', None
        if secret_failure_visible(png):
            return 'failure', None
        if can_close_victory(gray):
            return 'victory', None
        result_visible = images.match(png, action['result_marker'])[0] is not None
        reward_visible = images.match(png, action['reward_overlay'])[0] is not None or reward_under_lightning(gray)
        if result_visible or reward_visible:
            report_success()
        # 战斗层已经确认结束后，返回键无需再依赖可能被倒计时遮挡的结算标题。
        # 房间的同款返回键必须由上面的房间判断优先拦住。
        if dismiss_enabled or result_visible:
            center, _ = images.match(png, action['result_return'])
            if center is not None:
                return 'result', center
        if reward_visible:
            return 'reward', None
        return None

    def check():
        return images.check(probe, lambda state: state is not None,
                            '秘境结算返回或房间', deadline=deadline,
                            screenshot=lambda: result_screenshot(client, images, deadline))

    round_number = 0
    while images.elapsed < deadline:
        round_number += 1
        LOGGER.info('[秘境结算 第%d轮] %s；回到房间后结束，剩余 %.2f 秒', round_number,
                    '先确认房间，返回键复查后点击一次；确认结算或奖励弹层才点击空白处' if dismiss_enabled else '先确认房间，否则识别奖励弹层或结算返回',
                    deadline-images.elapsed)
        state = check()
        recheck = round_number % SECRET_RESULT_FALLBACK_INTERVAL == 0
        if recheck and (state is None or state[0] not in LOCAL_PRIORITY):
            LOGGER.info('[秘境结算 第%d轮] 仍未确认回到房间，每 %d 轮调用一次模型重新识别当前前景',
                        round_number, SECRET_RESULT_FALLBACK_INTERVAL)
            if model is None:
                model = MultimodalClient(action['multimodal'], asset_root=images.asset_root)
            state = observe_result_fallback(client, images, model, probe=probe,
                                            deadline=deadline, clock=clock,
                                            on_reward=report_success if not exited_battle else None)
            if state[0] == 'unknown':
                LOGGER.info('[秘境结算兜底] 当前前景仍未确认，本轮不点击，继续本地检查')
                images.sleep(min(action['poll_seconds'], max(0, deadline-images.elapsed)))
                continue
        if state and state[0] == 'ninja_selection':
            # 更换忍者页不能沿用结算弹层的空白处点击；重新截图后只点该页返回。
            dismiss_enabled = False
            if not scoped and images.elapsed + action['pre_click_wait_seconds'] >= deadline:
                break
            images.sleep(action['pre_click_wait_seconds'])
            state = check()
            if state and state[0] == 'ninja_selection' and images.elapsed < deadline:
                LOGGER.info('再次确认秘境更换忍者页，点击左下角返回 (%d, %d)，回房间后重新核对挑战券', *state[1])
                client.tap(*state[1])
                last_layer = None
                images.sleep(action['post_click_wait_seconds'])
                continue
        if state and state[0] == 'result' and not return_clicked:
            if not scoped and images.elapsed + action['pre_click_wait_seconds'] >= deadline:
                break
            previous = state[1]
            images.sleep(action['pre_click_wait_seconds'])
            state = check()
            if state and state[0] == 'ninja_selection':
                dismiss_enabled = False
                continue
            if state and state[0] == 'result' and images.elapsed < deadline:
                if state[1] != previous:
                    # 房间和结算共用返回图标。转场中不能点返回，也不能落到下方的空白点击。
                    images.sleep(min(action['poll_seconds'], max(0, deadline-images.elapsed)))
                    continue
                LOGGER.info('再次确认秘境结算页，点击左下角返回 (%d, %d)', *state[1])
                client.tap(*state[1])
                last_layer = None
                return_clicked = True
                dismiss_enabled = True
                images.sleep(action['post_click_wait_seconds'])
                continue
        if state and state[0] == 'room':
            LOGGER.info('已确认返回秘境房间，继续核对剩余挑战券')
            return False
        if state and state[0] == 'lobby':
            LOGGER.info('返回到秘境大厅，重新创建房间后继续核对挑战券')
            _enter_room(client, images, action)
            return True
        if state and state[0] in ('result', 'reward', 'failure', 'victory') and images.elapsed < deadline:
            if state[0] in ('reward', 'failure'):
                dismiss_enabled = True
            if state[0] != last_layer:
                last_layer, blank_taps = state[0], 0
                if last_layer == 'failure':
                    LOGGER.info('已确认秘境失败结算，点击空白处回房间后重新核对挑战券')
            # 同一类结算连续三次未关掉，仍逐轮检查房间，只在复核前景后再试。
            if blank_taps < 3 or recheck:
                client.tap(960, 900)  # 下方空白处，避开奖励物品一排。
                blank_taps += 1
                LOGGER.info('已点击屏幕下方空白处 (960, 900)，继续检查是否回到秘境房间')
                if blank_taps == 3:
                    LOGGER.info('已连续点击三次，若同一类弹层仍在，等下次前景复核后再试')
        delay = action['poll_seconds']
        if state and state[0] == 'room_transition':
            delay = min(delay, action['pre_click_wait_seconds'] or delay)
        images.sleep(min(delay, max(0, deadline-images.elapsed)))
    raise VisualError('秘境结算返回房间超时，未继续出战')


def confirm_deploy(images, model, action, state):
    """两次正数读数相同，且最新画面仍在房间、券数无冲突，才给出点击坐标。"""
    for attempt in range(3):
        images.sleep(action['pre_click_wait_seconds'])
        latest = wait_for_tickets(images, model, action)
        if latest.tickets == 0:
            return latest
        if latest.tickets == state.tickets:
            png = images.client.screenshot()
            center = room_button(images, png, action)
            if center is None:
                raise NonRetryableVisualError('出战前房间已变化或出现弹窗，未点击出战')
            count = local_ticket_count(png)
            if count == 0:
                return RoomState(0, center)
            if count is not None and count != latest.tickets:
                raise NonRetryableVisualError('出战前挑战券数量已变化，未点击出战')
            # 再次读券可能耗时数秒。等过内存恢复后，丢弃旧画面的出战坐标。
            if wait_for_windows_memory(images.sleep):
                if attempt == 2:
                    raise NonRetryableVisualError('等待内存恢复后已到房间复查上限，未点击出战')
                continue
            return RoomState(latest.tickets, center)
        LOGGER.warning('两次读券不一致（%d → %d），不出战，重新核对', state.tickets, latest.tickets)
        state = latest
    raise NonRetryableVisualError('挑战券连续读数不一致，未点击出战')


def _wait_for_room(images, action):
    deadline = images.elapsed + stage_timeout(action['timeout_seconds'])
    while images.elapsed < deadline:
        center = images.check(lambda png: room_button(images, png, action), bool,
                              '秘境房间出战', deadline=deadline)
        if center is not None:
            return
        images.sleep(min(action['poll_seconds'], max(0, deadline - images.elapsed)))
    raise VisualError('等待秘境房间出战按钮超时，未确认回房')


def handle_secret_realm(client, action, *, template_matcher=find_template_in_png,
                        asset_root=Path('.'), sleep=time.sleep, secret_realm_once=False, resume_room=False):
    """循环挑战；券为0或按用户设置完成首次成功并回房时正常返回。"""
    started = time.monotonic()
    images = ImageRecognition(client, template_matcher, asset_root, sleep)
    if resume_room:
        png = client.screenshot()
        if room_button(images, png, action) is None or ticket_row(png) is None:
            raise NonRetryableVisualError('未确认当前秘境房间，未点击。请在房间内选好忍者，关掉弹窗后再试')
        del png
    else:
        _enter_room(client, images, action)
    model = MultimodalClient(action['multimodal'], asset_root=asset_root)
    completed = rewards = 0
    last_return = None
    last_tickets = None
    unchanged = 0
    defeat_limit = action.get('max_consecutive_defeats', 2)
    defeats = []
    first_success_reported = False
    capture = getattr(client, 'secret_room_capture', None)

    def verify_room(png):
        return room_button(images, png, action) is not None

    def finish_at_zero():
        if completed:
            LOGGER.info('秘境挑战券已用完，共结束 %d 场战斗，直接结束本次任务', completed)
        else:
            LOGGER.info('秘境房间显示 0 张挑战券，本次未出战。若凌晨 5 点刷新时一直停在秘境，可回主城后重新进入核对')
        return completed

    def report_first_success():
        nonlocal first_success_reported
        if not first_success_reported:
            first_success_reported = True
            LOGGER.info('已确认首次秘境探险成功结算，日常任务已初步完成，%s',
                        '结算收尾后结束本次任务' if secret_realm_once else '继续消耗剩余秘境挑战券',
                        extra={'secret_realm_completed': True})

    while True:
        round_started = time.monotonic()
        LOGGER.info('[秘境探险 第%d轮] 读取剩余挑战券；大于0则复查后出战，等战斗结束回房间；为0则直接结束本次任务', completed+1)
        state = wait_for_tickets(images, model, action)
        if state.tickets == 0:
            return finish_at_zero()
        check_memory(client, images.sleep)
        # 第一次读券保留 ADB 核验。房间复查和加载用独立的截图通道，进战斗后重新核对地图。
        with capture(verify_room) if capture else nullcontext():
            confirmed = confirm_deploy(images, model, action, state)
            if confirmed.tickets == 0:
                return finish_at_zero()
            if last_tickets is not None:
                delta = last_tickets - confirmed.tickets
                unchanged = unchanged + 1 if delta <= 0 else 0
                LOGGER.info('秘境回房核对挑战券 %d → %d，连续未减少 %d 场', last_tickets, confirmed.tickets, unchanged)
                # 只对每场都明确判负、没有奖励且券数完全不变的情况放宽重试。
                if delta != 0:
                    defeats.clear()
                if unchanged >= 2 and len(defeats) != unchanged:
                    raise NonRetryableVisualError('连续两场秘境挑战券未减少，停止重复出战，请检查战斗结果和券数')
                if len(defeats) >= defeat_limit:
                    count = '两' if len(defeats) == 2 else str(len(defeats))
                    raise NonRetryableVisualError(
                        f'连续{count}场秘境挑战失败（{"、".join(defeats)}），挑战券未减少，剩余 {confirmed.tickets} 张。'
                        '已停止出战，可在秘境房间更换忍者后重试。')
            last_tickets = confirmed.tickets
            LOGGER.info('复查剩余挑战券 %d 张，点击出战 (%d, %d)', confirmed.tickets, *confirmed.deploy_center)
            deployed = time.monotonic()
            client.tap(*confirmed.deploy_center)
            LOGGER.info('已点击出战，等待 %g 秒加载并检查继续挑战提示；加载完成前不再点击出战', action['load_wait_seconds'])
            wait_after_deploy(images, action, confirmed_tickets=confirmed.tickets)
        strategy = Strategy(None)
        # 同一场可能换多张截图确认图名，不能每换一帧就从第 1 次重新计数。
        name_checks = itertools.count(1)

        def check_realm(png):
            preparation = prepare_secret_battle(images, model, action, png=png, strategy=strategy,
                                                name_checks=name_checks)
            if preparation is BattlePreparation.FINISHED:
                return BattleSummary(0, '秘境已确认结束')
            return None

        # 战斗模块在首轮确认名称，重新截图后才输入。
        battle_started = time.monotonic()
        battle_summary = run_battle(client, action['battle'], template_matcher=template_matcher,
                                    asset_root=asset_root, sleep=sleep, model=model, strategy=strategy,
                                    end_detector=_ninja_selection_end, before_attack=check_realm,
                                    prefer_fast_taps=True)
        battle_ended = time.monotonic()
        # 保留战斗层的结束证据；更换忍者页仍只允许识别并点击该页返回。
        target = battle_summary.end_target if battle_summary is not None else None
        result_confirmed = target is not None and target not in {'秘境更换忍者页', action['deploy_button']['name']}
        reward_seen = False

        def record_reward():
            nonlocal reward_seen
            reward_seen = True
            report_first_success()

        if target in {action['result_marker']['name'], action['reward_overlay']['name']}:
            record_reward()
        with _result_capture(images, action, target):
            recreated = finish_secret_result(client, images, action, result_confirmed=result_confirmed,
                                             on_success=record_reward, model=model)
        stop_after_reward = secret_realm_once and first_success_reported
        # 从大厅点击建房后可能还在转场。确认回房后再计时，首胜模式仍在退出前复查。
        if recreated or stop_after_reward:
            _wait_for_room(images, action)
        if target == DEFEAT and not reward_seen:
            defeats.append(strategy.realm or '地图未确认')
        else:
            defeats.clear()
        completed += 1
        rewards += int(reward_seen)
        returned = time.monotonic()
        gap = f'，上次回房到出战 {deployed-last_return:.1f} 秒' if last_return is not None else ''
        last_return = returned
        elapsed = returned-started
        average = f'，含重试每次领奖平均 {elapsed/rewards:.1f} 秒' if rewards else ''
        LOGGER.info('秘境第%d场回房，地图 %s，停止原因 %s，%s。本场 %.1f 秒（准备 %.1f，战斗 %.1f，结算 %.1f），'
                    '累计 %.1f 秒，已确认 %d 场奖励%s。出战到回房 %.1f 秒%s', completed, strategy.realm or '未确认',
                    target or '未确认', '已确认奖励' if reward_seen else '未确认奖励',
                    returned-round_started, battle_started-round_started, battle_ended-battle_started,
                    returned-battle_ended, elapsed, rewards, average, returned-deployed, gap)
        if stop_after_reward:
            LOGGER.info('已按用户设置完成首次秘境探险并确认回房，结束本次日常任务')
            return completed
        images.sleep(action['post_click_wait_seconds'])
