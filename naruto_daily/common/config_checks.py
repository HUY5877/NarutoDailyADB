"""各类任务共用的配置字段检查。"""
from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


class ConfigError(ValueError):
    """配置缺失、含义不明确或不符合安全限制。"""


def require_exact_keys(
    value: dict[str, Any],
    expected: set[str],
    context: str,
    optional: set[str] | None = None,
) -> None:
    optional = optional or set()
    unknown = set(value) - expected
    missing = expected - set(value) - optional
    if unknown:
        raise ConfigError(f"{context} 包含未知字段：{sorted(unknown)}")
    if missing:
        raise ConfigError(f"{context} 缺少字段：{sorted(missing)}")


def coordinate(value: Any, limit: int, context: str) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value < limit:
        raise ConfigError(f"{context} 坐标必须在 0 到 {limit - 1} 之间")


def validate_template_target(target: Any, width: int, height: int, context: str, require_name: bool) -> None:
    keys = {"template", "left", "top", "right", "bottom", "threshold"}
    if require_name:
        keys.add("name")
    if not isinstance(target, dict):
        raise ConfigError(f"{context} 必须是模板目标对象")
    require_exact_keys(target, keys | {"alternate_templates"}, context, optional={"alternate_templates"})
    if require_name and (not isinstance(target["name"], str) or not target["name"].strip()):
        raise ConfigError(f"{context} 的 name 必须是非空字符串")
    template = target["template"]
    if not isinstance(template, str) or not template.strip() or Path(template).is_absolute() or ".." in Path(template).parts:
        raise ConfigError(f"{context} 的模板必须是配置目录内的相对路径")
    alternatives = target.get("alternate_templates", [])
    if not isinstance(alternatives, list):
        raise ConfigError(f"{context}.alternate_templates 必须是模板路径列表")
    for template in alternatives:
        if not isinstance(template, str) or not template.strip() or Path(template).is_absolute() or ".." in Path(template).parts:
            raise ConfigError(f"{context} 的备用模板必须是配置目录内的相对路径")
    left, top, right, bottom = (target[key] for key in ("left", "top", "right", "bottom"))
    coordinate(left, width, context)
    coordinate(top, height, context)
    if not isinstance(right, int) or not left < right <= width:
        raise ConfigError(f"{context} 的 right 必须大于 left 且不超过屏幕宽度")
    if not isinstance(bottom, int) or not top < bottom <= height:
        raise ConfigError(f"{context} 的 bottom 必须大于 top 且不超过屏幕高度")
    threshold = target["threshold"]
    if not isinstance(threshold, (int, float)) or isinstance(threshold, bool) or not 0 < threshold <= 1:
        raise ConfigError(f"{context} 的 threshold 必须大于 0 且不超过 1")


def validate_multimodal_config(model: Any, context: str) -> None:
    if not isinstance(model, dict):
        raise ConfigError(f'{context} 必须是对象')
    require_exact_keys(model, {'base_url', 'model', 'timeout_seconds', 'max_calls'}, f'{context}',
                        optional={'base_url', 'model'})
    if 'base_url' in model:
        url = urlsplit(model['base_url']) if isinstance(model['base_url'], str) else None
        if not url or url.scheme != 'https' or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ConfigError(f'{context}.base_url 必须是 HTTPS API 地址')
    if 'model' in model and (not isinstance(model['model'], str) or not model['model'].strip()):
        raise ConfigError(f'{context}.model 必须是非空模型名称')
    request_timeout = model['timeout_seconds']
    if type(request_timeout) not in (float, int) or not 1 <= request_timeout <= 30:
        raise ConfigError(f'{context}.timeout_seconds 必须在 1 到 30 之间')
    if type(model['max_calls']) is not int or not 2 <= model['max_calls'] <= 10:
        raise ConfigError(f'{context}.max_calls 必须在 2 到 10 之间')


def validate_click_waits(action: dict, context: str) -> tuple[float, float]:
    pre_wait = action.get("pre_click_wait_seconds", 1)
    post_wait = action.get("post_click_wait_seconds", 1)
    for key, value in (("pre_click_wait_seconds", pre_wait), ("post_click_wait_seconds", post_wait)):
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 <= value <= 10:
            raise ConfigError(f"{context} 的 {key} 必须在 0 到 10 之间")
    return float(pre_wait), float(post_wait)
