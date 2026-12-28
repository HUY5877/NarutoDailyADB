"""独立团本任务配置。"""
from naruto_daily.common.config_checks import ConfigError


ACTION_KEYS = {
    "handle_ten_tails": {"type", "match_wait_seconds", "max_retries"},
}


def validate_action(action, width, height, context):
    if (width, height) != (1920, 1080):
        raise ConfigError(f"{context} 的十尾人柱力只支持 1920×1080")
    if type(action["match_wait_seconds"]) is not int or not 30 <= action["match_wait_seconds"] <= 600:
        raise ConfigError(f"{context}.match_wait_seconds 必须为 30 到 600 之间的整数")
    # 旧配置仍可加载，组队和战斗只按任务总时限重进。
    if 'max_retries' in action and (type(action['max_retries']) is not int or action['max_retries'] < 0):
        raise ConfigError(f"{context}.max_retries 必须为非负整数")
