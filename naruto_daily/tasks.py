from __future__ import annotations

from typing import Literal

from .config import Settings


TaskName = Literal["login", "ichiraku_takeout", "equipment_upgrade", "organization_pray", "sign_in", "stamina", "recruit", "abundance", "survival_challenge", "squad_assault", "ten_tails", "secret_realm"]
TASK_ORDER: tuple[TaskName, ...] = ("login", "ichiraku_takeout", "equipment_upgrade", "organization_pray", "recruit", "sign_in", "stamina", "abundance", "survival_challenge", "squad_assault", "secret_realm")


class TaskError(ValueError):
    """请求的任务不存在。"""


def _daily(settings: Settings, *, login_only: bool, ten_tails: bool) -> list[dict]:
    names = [name for name in TASK_ORDER if not login_only or name not in ('sign_in', 'stamina')]
    if ten_tails:
        # 秘境结算后会结束整个执行器，团本必须排在它前面。
        names.insert(names.index('secret_realm'), 'ten_tails')
    return [dict(action) for name in names for action in _actions(settings, name)]


def _actions(settings: Settings, name: TaskName) -> list[dict]:
    if name == 'ten_tails' and not settings.tasks.get(name):
        raise TaskError('已选择十尾人柱力，请在配置中添加 tasks.ten_tails')
    return settings.tasks.get(name, [])


def build_task(settings: Settings, name: TaskName, *, ten_tails: bool = False) -> list[dict]:
    if name == 'login':
        return _daily(settings, login_only=True, ten_tails=ten_tails)
    if name not in (*TASK_ORDER, 'ten_tails'):
        raise TaskError(f"未知任务：{name!r}")
    return [dict(action) for action in _actions(settings, name)]


def build_all(settings: Settings, *, ten_tails: bool = False) -> list[dict]:
    return _daily(settings, login_only=False, ten_tails=ten_tails)
