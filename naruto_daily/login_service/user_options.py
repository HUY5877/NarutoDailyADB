"""User-selected task options shared by the queue and child-process protocols."""

from collections.abc import Mapping
from typing import Literal, NotRequired, TypedDict, cast

from naruto_daily.common.execution import DAILY_TIMEOUT_SECONDS
from naruto_team_raid import TEAM_RAID_TIMEOUT_SECONDS
from naruto_team_raid.messages import MESSAGES, RAID_NAMES, SHURA_MODES, TeamRaidMode


SecretRealmMode = Literal['once', 'all', 'skip']
MainTask = Literal['daily', 'arena_weekly', 'team_raid']


def task_timeout_seconds(main_task: str | None, daily_seconds: int = DAILY_TIMEOUT_SECONDS) -> int:
    """游戏授权后开始计时。团本独立计时，周胜开战前沿用日常时限。"""
    if main_task == 'team_raid':
        return TEAM_RAID_TIMEOUT_SECONDS
    return min(daily_seconds, DAILY_TIMEOUT_SECONDS)


def task_message(options: Mapping[str, object], code: str | None, default: str) -> str:
    if options.get('mainTask') != 'team_raid' or code not in MESSAGES:
        return default
    mode = cast(TeamRaidMode, options.get('teamRaidMode', 'ten_tails'))
    return MESSAGES[code].format(name=RAID_NAMES[mode])


class UserOptions(TypedDict):
    mainTask: NotRequired[MainTask]
    teamRaidMode: NotRequired[TeamRaidMode]
    teamRaidRulesVersion: NotRequired[Literal[2]]
    equipmentStamina: bool
    secretRealmMode: SecretRealmMode


_MISSING = object()


def parse_user_options(value: object = _MISSING) -> UserOptions:
    """Normalize legacy omissions, preserving explicit false and rejecting bad data."""
    if value is _MISSING:
        value = {}
    if not isinstance(value, dict) or set(value) - {
            "mainTask", "equipmentStamina", "secretRealmMode", "secretRealmOnce", "teamRaidMode",
            "teamRaidRulesVersion"}:
        raise ValueError("Invalid user options")
    main_task = value.get('mainTask', 'daily')
    if main_task not in ('daily', 'arena_weekly', 'team_raid'):
        raise ValueError('Invalid main task')
    mode = value.get('teamRaidMode', 'ten_tails')
    if 'teamRaidMode' in value and (main_task != 'team_raid' or not isinstance(mode, str) or mode not in RAID_NAMES):
        raise ValueError('Invalid team raid mode')
    # 旧页面曾承诺十二人团不耗券。排队中的旧单不能由新版执行端改成正式挑战。
    if mode in SHURA_MODES:
        version = value.get('teamRaidRulesVersion')
        if type(version) is not int or version != 2:
            raise ValueError('请按新的修罗挑战规则重新申请团队副本')
    elif 'teamRaidRulesVersion' in value:
        raise ValueError('Invalid team raid rules version')
    equipment_stamina = value.get("equipmentStamina", True)
    if type(equipment_stamina) is not bool:
        raise ValueError("Invalid equipment stamina option")
    secret_realm_once = value.get('secretRealmOnce', False)
    if type(secret_realm_once) is not bool:
        raise ValueError('Invalid secret realm once option')
    legacy_mode = 'once' if secret_realm_once else 'all'
    secret_realm_mode = value.get('secretRealmMode', legacy_mode)
    if not isinstance(secret_realm_mode, str) or secret_realm_mode not in ('once', 'all', 'skip'):
        raise ValueError('Invalid secret realm mode')
    if 'secretRealmMode' in value and 'secretRealmOnce' in value and secret_realm_mode != legacy_mode:
        raise ValueError('Conflicting secret realm options')
    result: UserOptions = {"equipmentStamina": equipment_stamina, 'secretRealmMode': cast(SecretRealmMode, secret_realm_mode)}
    if main_task == 'team_raid':
        result['teamRaidMode'] = cast(TeamRaidMode, mode)
        if mode in SHURA_MODES:
            result['teamRaidRulesVersion'] = 2
    if 'mainTask' in value:
        result['mainTask'] = cast(MainTask, value['mainTask'])
    return result
