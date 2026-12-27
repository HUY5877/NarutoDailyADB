from __future__ import annotations

import time
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

from naruto_daily.common.adb_client import AdbClient
from naruto_daily.common.execution import action_with_execution_budget, check_execution, execution_sleep
from naruto_daily.common.module_reporting import module_scope
from naruto_daily.common.reward_button_cache import reward_button_cache_scope
from naruto_daily.common.visual import find_template_in_png, stop_on_memory_error
from naruto_daily.login import cleanup_popups
from naruto_daily.login.return_event import handle_login_return
from naruto_daily.return_to_main import return_to_main
from naruto_daily.common.navigation import navigate_to_card, required_template_tap
from naruto_daily.login_service.user_options import UserOptions, parse_user_options
from naruto_daily.secret_realm.enter import enter_secret_realm
from naruto_daily.organization_prayer import handle_organization_prayer
from .fortune import handle_coin_fortune
from .recruit import handle_free_recruit
from .abundance import handle_abundance
from .secret_realm import handle_secret_realm
from .survival_challenge import handle_survival_challenge
from .squad_assault import handle_squad_assault
from .ichiraku import handle_ichiraku_takeout
from .equipment import handle_equipment_upgrade
from naruto_team_raid.handler import handle_team_raid
from naruto_team_raid.messages import RAID_NAMES
from naruto_team_raid.ten_tails import handle_ten_tails
from naruto_weekly.entry import enter_arena
from naruto_weekly.settings import prepare_arena_matchmaking


LOGGER = logging.getLogger("naruto_daily")
ACTION_NAMES = {
    "prepare_arena_matchmaking": "进入高级设置并取消决斗场只匹配玩家",
    "enter_arena": "滑动主场景查找决斗场并确认好友切磋入口",
    "main_menu_tap": "点击主界面固定入口",
    "handle_ichiraku_takeout": "判断并领取一乐外卖",
    "handle_equipment_upgrade": "优先最低装备扫荡材料、合成和进阶",
    "enter_secret_realm": "进入秘境探险",
    "handle_secret_realm": "确认秘境房间并按挑战券出战",
    "handle_abundance": "挑战丰饶之间并执行通用战斗",
    "handle_survival_challenge": "执行生存挑战扫荡并按重置次数循环",
    "handle_squad_assault": "取消四倍奖励并循环匹配小队突袭",
    "handle_ten_tails": "十尾人柱力团队副本",
    "wait": "等待",
    "popup_cleanup": "循环清理弹窗",
    "handle_login_return": "检查并领取回归礼包",
    "return_to_main": "逐层关闭界面并返回主界面",
    "required_template_tap": "等待识别后点击",
    "find_card_and_click": "横向查找任务卡片",
    "handle_organization_prayer": "领取昨日奖励并执行组织祈福",
    "handle_coin_fortune": "执行两次免费招财",
    "handle_free_recruit": "检查并执行高级和普通免费招募",
}


@dataclass(frozen=True)
class RunSummary:
    action_count: int


class ActionRunner:
    def __init__(
        self,
        client: AdbClient,
        sleep: Callable[[float], None] = time.sleep,
        dry_run: bool = False,
        template_matcher: Callable = find_template_in_png,
        asset_root: Path = Path("."),
        user_options: UserOptions | None = None,
        resume_secret_room: bool = False,
    ):
        self.client = client
        self.sleep = lambda seconds: execution_sleep(seconds, sleep)
        self.dry_run = dry_run
        self.template_matcher = template_matcher
        self.asset_root = Path(asset_root)
        self.resume_secret_room = resume_secret_room
        self.user_options = parse_user_options({} if user_options is None else user_options)

    def run(self, actions: Sequence[dict]) -> RunSummary:
        with stop_on_memory_error(), reward_button_cache_scope(self.client):
            return self._run(actions)

    def _run(self, actions: Sequence[dict]) -> RunSummary:
        # 团本只有一个入口动作，公开进度由组队、三阶段和结算分别上报。
        raid = len(actions) == 1 and actions[0].get('type') == 'handle_ten_tails'
        mode = self.user_options.get('teamRaidMode', 'ten_tails')
        LOGGER.info(
            "开始执行，共 %d 个动作", len(actions),
            extra=None if raid else {"action_index": 0, "action_total": len(actions)},
        )
        action_count = len(actions)
        skip_action_type: str | None = None
        completed_card_name = ""
        for index, action in enumerate(actions, start=1):
            check_execution()
            action = action_with_execution_budget(action)
            action_type = action["type"]
            if action_type not in ACTION_NAMES:
                raise ValueError(f"不支持的动作类型：{action_type!r}")
            LOGGER.info(
                "动作 %d/%d：%s", index, len(actions),
                f'{RAID_NAMES[mode]}团队副本' if raid else ACTION_NAMES[action_type],
                extra=None if raid else {"action_index": index, "action_total": len(actions)},
            )
            if self.dry_run:
                LOGGER.info("模拟运行，不发送输入")
                continue
            if self.user_options['secretRealmMode'] == 'skip' and action_type in {
                    'enter_secret_realm', 'handle_secret_realm'}:
                LOGGER.info('已按用户设置跳过秘境探险动作，继续其余日常')
                continue
            if skip_action_type is not None:
                if action_type == skip_action_type:
                    LOGGER.info("%s今日已完成，跳过对应页面处理", completed_card_name)
                    skip_action_type = None
                    completed_card_name = ""
                    continue
                LOGGER.info("已完成任务后未紧跟对应处理动作，不继续保留跳过标记")
                skip_action_type = None
                completed_card_name = ""
            with module_scope(action_type):
                if action_type == "wait":
                    LOGGER.info("等待 %.2f 秒", float(action["seconds"]))
                    self.sleep(float(action["seconds"]))
                elif action_type == "popup_cleanup":
                    cleanup_popups(
                        self.client,
                        action,
                        template_matcher=self.template_matcher,
                        asset_root=self.asset_root,
                        sleep=self.sleep,
                    )
                elif action_type == "handle_login_return":
                    handle_login_return(
                        self.client, action, template_matcher=self.template_matcher,
                        asset_root=self.asset_root, sleep=self.sleep,
                    )
                elif action_type == "return_to_main":
                    return_to_main(
                        self.client,
                        action,
                        template_matcher=self.template_matcher,
                        asset_root=self.asset_root,
                        sleep=self.sleep,
                    )
                elif action_type in {"required_template_tap", "main_menu_tap"}:
                    required_template_tap(self.client, action, template_matcher=self.template_matcher,
                                          asset_root=self.asset_root, sleep=self.sleep)
                elif action_type == "find_card_and_click":
                    navigation = navigate_to_card(
                        self.client,
                        action,
                        template_matcher=self.template_matcher,
                        asset_root=self.asset_root,
                        sleep=self.sleep,
                    )
                    if navigation.completed:
                        skip_action_type = action.get("completed_skip_type", "handle_organization_prayer")
                        completed_card_name = action["name"]
                elif action_type == "handle_organization_prayer":
                    handle_organization_prayer(
                        self.client,
                        action,
                        template_matcher=self.template_matcher,
                        asset_root=self.asset_root,
                        sleep=self.sleep,
                    )
                elif action_type == "handle_coin_fortune":
                    handle_coin_fortune(
                        self.client,
                        action,
                        template_matcher=self.template_matcher,
                        asset_root=self.asset_root,
                        sleep=self.sleep,
                    )
                elif action_type == "prepare_arena_matchmaking":
                    prepare_arena_matchmaking(
                        self.client, action, template_matcher=self.template_matcher,
                        asset_root=self.asset_root, sleep=self.sleep,
                    )
                elif action_type == "enter_arena":
                    enter_arena(
                        self.client, action, template_matcher=self.template_matcher,
                        asset_root=self.asset_root, sleep=self.sleep,
                    )
                elif action_type == "handle_ten_tails":
                    # 复用已有配置中的匹配时限和重试次数，旧命令默认十尾人柱力。
                    if mode == 'ten_tails':
                        handle_ten_tails(self.client, action, sleep=self.sleep)
                    else:
                        handle_team_raid(self.client, action, sleep=self.sleep, mode=mode)
                elif action_type == "enter_secret_realm":
                    entered = enter_secret_realm(self.client, action, template_matcher=self.template_matcher,
                                                 asset_root=self.asset_root, sleep=self.sleep)
                    if not entered:
                        skip_action_type = "handle_secret_realm"
                        completed_card_name = "秘境探险"
                elif action_type == "handle_secret_realm":
                    handle_secret_realm(self.client, action, template_matcher=self.template_matcher,
                                        asset_root=self.asset_root, sleep=self.sleep,
                                        resume_room=self.resume_secret_room,
                                        secret_realm_once=self.user_options['secretRealmMode'] == 'once')
                    # 秘境处理器正常返回代表已用完券，或已按用户设置完成首次成功及结算收尾。
                    action_count = index
                    LOGGER.info('秘境处理已完成，结束本次任务，跳过后续 %d 个动作', len(actions) - index)
                    break
                elif action_type == "handle_abundance":
                    handle_abundance(
                        self.client, action, template_matcher=self.template_matcher,
                        asset_root=self.asset_root, sleep=self.sleep,
                    )
                elif action_type == "handle_survival_challenge":
                    handle_survival_challenge(
                        self.client,
                        action,
                        template_matcher=self.template_matcher,
                        asset_root=self.asset_root,
                        sleep=self.sleep,
                    )
                elif action_type == "handle_squad_assault":
                    handle_squad_assault(
                        self.client, action, template_matcher=self.template_matcher,
                        asset_root=self.asset_root, sleep=self.sleep,
                    )
                elif action_type in ("handle_ichiraku_takeout", "handle_equipment_upgrade"):
                    handler = handle_ichiraku_takeout if action_type == "handle_ichiraku_takeout" else handle_equipment_upgrade
                    handler(self.client, action, template_matcher=self.template_matcher,
                            asset_root=self.asset_root, sleep=self.sleep)
                elif action_type == "handle_free_recruit":
                    handle_free_recruit(
                        self.client,
                        action,
                        template_matcher=self.template_matcher,
                        asset_root=self.asset_root,
                        sleep=self.sleep,
                    )
                else:
                    raise ValueError(f"不支持的动作类型：{action_type!r}")
        check_execution()
        LOGGER.info(
            "执行结束：%d 个动作", action_count,
            extra=None if raid else {"action_index": action_count, "action_total": action_count},
        )
        return RunSummary(action_count)
