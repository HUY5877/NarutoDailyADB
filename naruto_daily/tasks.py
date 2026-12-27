from __future__ import annotations

from typing import Literal

from .config import Settings


TaskName = Literal["login", "ichiraku_takeout", "equipment_upgrade", "organization_pray", "sign_in", "stamina", "recruit", "abundance", "survival_challenge", "squad_assault", "ten_tails", "secret_realm"]
TASK_ORDER: tuple[TaskName, ...] = ("login", "ichiraku_takeout", "equipment_upgrade", "organization_pray", "recruit", "sign_in", "stamina", "abundance", "survival_challenge", "squad_assault", "secret_realm")


class TaskError(ValueError):
    """请求的任务不存在。"""


def task_groups(name: str) -> tuple[str, ...]:
    if name == "login_only":
        return ("login",)
    if name == "all":
        return TASK_ORDER
    if name == "login":
        # 旧启动脚本的 login 包含扫码后的常规日常，保持原有范围。
        return tuple(group for group in TASK_ORDER if group not in ("sign_in", "stamina"))
    if name not in (*TASK_ORDER, "ten_tails"):
        raise TaskError(f"未知任务：{name!r}")
    return (name,)


def build_task(settings: Settings, name: str) -> list[dict]:
    if name == "ten_tails" and not settings.tasks.get(name):
        raise TaskError("已选择十尾人柱力，请在配置中添加 tasks.ten_tails")
    return [dict(action) for group in task_groups(name) for action in settings.tasks.get(group, [])]


def build_all(settings: Settings) -> list[dict]:
    return build_task(settings, "all")
