"""决斗场周胜的入口和匹配设置。"""
from pathlib import Path

from naruto_daily.common.config_checks import (
    ConfigError, validate_click_waits, validate_multimodal_config, validate_template_target,
)


ACTION_KEYS = {
    "prepare_arena_matchmaking": {
        "type", "timeout_seconds", "poll_seconds", "pre_click_wait_seconds", "post_click_wait_seconds",
        "scroll_swipes", "settings_button", "advanced_tab", "players_only_label",
        "checked_template", "unchecked_template", "checkbox_threshold", "checkbox_x_offset",
        "checkbox_y_offset", "return_to_main",
    },
    "enter_arena": {
        "type", "timeout_seconds", "poll_seconds", "pre_click_wait_seconds", "post_click_wait_seconds",
        "max_swipes", "multimodal", "battle_entry", "ready_marker",
    },
}


def validate_action(action, width, height, context, validate_nested):
    action_type = action['type']
    if action_type == "prepare_arena_matchmaking":
        if (width, height) != (1920, 1080):
            raise ConfigError(f"{context} 的决斗场匹配设置只支持 1920×1080 安卓画面")
        for key, lower, upper in (("timeout_seconds", 1, 300), ("poll_seconds", 0.2, 5)):
            value = action[key]
            if type(value) not in (int, float) or not lower <= value <= upper:
                raise ConfigError(f"{context}.{key} 必须在 {lower} 到 {upper} 之间")
        if action["poll_seconds"] > action["timeout_seconds"]:
            raise ConfigError(f"{context}.poll_seconds 不能大于 timeout_seconds")
        if type(action["scroll_swipes"]) is not int or not 1 <= action["scroll_swipes"] <= 20:
            raise ConfigError(f"{context}.scroll_swipes 必须在 1 到 20 之间")
        validate_click_waits(action, context)
        for key in ("settings_button", "advanced_tab", "players_only_label"):
            validate_template_target(action[key], width, height, f"{context}.{key}", require_name=True)
        for key in ("checked_template", "unchecked_template"):
            template = action[key]
            if not isinstance(template, str) or not template.strip() or Path(template).is_absolute() or ".." in Path(template).parts:
                raise ConfigError(f"{context}.{key} 必须是配置目录内的相对路径")
        threshold = action["checkbox_threshold"]
        if type(threshold) not in (int, float) or not .8 <= threshold <= 1:
            raise ConfigError(f"{context}.checkbox_threshold 必须在 0.8 到 1 之间")
        for key, limit in (("checkbox_x_offset", width), ("checkbox_y_offset", height)):
            if type(action[key]) is not int or not -limit <= action[key] <= limit:
                raise ConfigError(f"{context}.{key} 必须是 {-limit} 到 {limit} 之间的整数")
        nested_return = action["return_to_main"]
        if not isinstance(nested_return, dict) or nested_return.get("type") != "return_to_main":
            raise ConfigError(f"{context}.return_to_main 必须是 return_to_main 动作")
        validate_nested(nested_return, width, height, f"{context}.return_to_main")
        return
    elif action_type == "enter_arena":
        if (width, height) != (1920, 1080):
            raise ConfigError(f"{context} 的决斗场入口只支持 1920×1080 安卓画面")
        for key, lower, upper in (("timeout_seconds", 1, 600), ("poll_seconds", 0.2, 5)):
            value = action[key]
            if type(value) not in (int, float) or not lower <= value <= upper:
                raise ConfigError(f"{context}.{key} 必须在 {lower} 到 {upper} 之间")
        if action["poll_seconds"] > action["timeout_seconds"]:
            raise ConfigError(f"{context}.poll_seconds 不能大于 timeout_seconds")
        if type(action["max_swipes"]) is not int or not 0 <= action["max_swipes"] <= 15:
            raise ConfigError(f"{context}.max_swipes 必须在 0 到 15 之间")
        validate_click_waits(action, context)
        validate_multimodal_config(action["multimodal"], f"{context}.multimodal")
        for key in ("battle_entry", "ready_marker"):
            validate_template_target(action[key], width, height, f"{context}.{key}", require_name=True)
        return
