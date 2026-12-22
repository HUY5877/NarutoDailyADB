"""User-selected task options shared by the queue and child-process protocols."""

from collections.abc import Mapping
from typing import Literal, NotRequired, TypedDict, cast

from naruto_team_raid.messages import (
    DIFFICULTIES, MESSAGES, PRACTICE_MODES, RAID_NAMES, TeamRaidDifficulty, TeamRaidMode,
)


SecretRealmMode = Literal['once', 'all', 'skip']
MainTask = Literal['daily', 'arena_weekly', 'team_raid']


def task_message(options: Mapping[str, object], code: str | None, default: str) -> str:
    if options.get('mainTask') != 'team_raid' or code not in MESSAGES:
        return default
    mode = cast(TeamRaidMode, options.get('teamRaidMode', 'ten_tails'))
    return MESSAGES[code].format(name=RAID_NAMES[mode])


class UserOptions(TypedDict):
    mainTask: NotRequired[MainTask]
    teamRaidMode: NotRequired[TeamRaidMode]
    teamRaidDifficulty: NotRequired[TeamRaidDifficulty]
    equipmentStamina: bool
    secretRealmMode: SecretRealmMode


_MISSING = object()


def parse_user_options(value: object = _MISSING) -> UserOptions:
    """Normalize legacy omissions, preserving explicit false and rejecting bad data."""
    if value is _MISSING:
        value = {}
    if not isinstance(value, dict) or set(value) - {
            "mainTask", "equipmentStamina", "secretRealmMode", "secretRealmOnce",
            "teamRaidMode", "teamRaidDifficulty"}:
        raise ValueError("Invalid user options")
    main_task = value.get('mainTask', 'daily')
    if main_task not in ('daily', 'arena_weekly', 'team_raid'):
        raise ValueError('Invalid main task')
    mode = value.get('teamRaidMode', 'ten_tails')
    if 'teamRaidMode' in value and (main_task != 'team_raid' or not isinstance(mode, str) or mode not in RAID_NAMES):
        raise ValueError('Invalid team raid mode')
    difficulty = value.get('teamRaidDifficulty', 'normal')
    if 'teamRaidDifficulty' in value and (
            mode not in PRACTICE_MODES or not isinstance(difficulty, str) or difficulty not in DIFFICULTIES):
        raise ValueError('Invalid team raid difficulty')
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
        if mode in PRACTICE_MODES:
            result['teamRaidDifficulty'] = cast(TeamRaidDifficulty, difficulty)
    if 'mainTask' in value:
        result['mainTask'] = cast(MainTask, value['mainTask'])
    return result
