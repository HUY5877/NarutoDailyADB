from __future__ import annotations

from typing import Literal

from .config import Settings


TaskName = Literal["login", "ichiraku_takeout", "equipment_upgrade", "organization_pray", "sign_in", "stamina", "recruit", "abundance", "survival_challenge", "squad_assault", "ten_tails", "secret_realm"]
TASK_ORDER: tuple[TaskName, ...] = ("login", "ichiraku_takeout", "equipment_upgrade", "organization_pray", "recruit", "sign_in", "stamina", "abundance", "survival_challenge", "squad_assault", "secret_realm")


class TaskError(ValueError):
    """请求的任务不存在。"""


def build_all(settings: Settings) -> list[dict]:
    return [dict(action) for name in TASK_ORDER for action in settings.tasks.get(name, [])]


def build_task(settings: Settings, name: TaskName) -> list[dict]:
    if name not in (*TASK_ORDER, 'ten_tails'):
        raise TaskError(f"未知任务：{name!r}")
    if name == 'ten_tails' and not settings.tasks.get(name):
        raise TaskError('已选择十尾人柱力，请在配置中添加 tasks.ten_tails')
    names = [task for task in TASK_ORDER if task not in ('sign_in', 'stamina')] if name == 'login' else [name]
    return [dict(action) for task in names for action in settings.tasks.get(task, [])]
