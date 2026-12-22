"""启动时加载 Cloudflare KV，本地文件提供连接凭据、鱼玩渠道和机器配置。"""
from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from threading import Lock
from typing import Any, Callable, Mapping

from dotenv import dotenv_values


# 命令行、扫码服务和日常子进程都在加载图像库前进入这里。
# 日常识别只做小数组计算，避免 Windows 为每个进程的全部 CPU 核心预留计算缓冲。
if os.name == 'nt':
    os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')

PROJECT_ROOT = Path(__file__).resolve().parents[2]
YUWAN_ENV_NAMES = ('YUWAN_API_KEY', 'YUWAN_MODEL')
_IGNORED_ENV_NAMES = ('YUWAN_ENABLED',)
RETIRED_MODEL_ENV_NAMES = ('JEV_API_KEY', 'JEV_MODEL')
CHANNEL_ENV_NAMES = (
    *YUWAN_ENV_NAMES,
    'DEEPSEEK_API_KEY', 'DEEPSEEK_MODEL', 'DEEPSEEK_ENABLED',
    'OPENAI_API_KEY', 'OPENAI_MODEL', 'OPENAI_ENABLED',
)
CLOUD_ENV_NAMES = (*CHANNEL_ENV_NAMES, 'REDIS_URL', 'REDIS_QUEUE_KEY',
                   'MULTIMODAL_ROUTING_COUNTER_KEY', 'LDPLAYER_STATE_DIR',
                   'OSS_REGION', 'OSS_BUCKET', 'OSS_ACCESS_KEY_ID',
                   'OSS_ACCESS_KEY_SECRET', 'OSS_STS_TOKEN', 'OSS_KEY_PREFIX',
                   'QQ_BOT_APP_ID', 'QQ_BOT_APP_SECRET', 'QQ_BOT_GROUP_OPENID', 'DATABASE_URL', 'QQ_CAPTURE_API_BASE',
                   'QQ_APK_RELEASE_PREFIX', 'QQ_CAPTURE_APK_SHA256', 'QQ_LOGIN_APK_SHA256',
                   'SLS_ENABLED', 'SLS_ENDPOINT', 'SLS_PROJECT', 'SLS_LOGSTORE',
                   'SLS_ACCESS_KEY_ID', 'SLS_ACCESS_KEY_SECRET', 'SLS_STS_TOKEN')
INHERITED_CONFIG_MARKER = '_NARUTO_CLOUD_CONFIG_LOADED'
_initialized = False
_initialization_lock = Lock()


class EnvironmentConfigError(ValueError):
    """环境配置缺失或无法读取。"""


def resolve_app_env(settings: Mapping[str, str | None]) -> str:
    """Environment selection belongs to the launcher, never remote configuration."""
    profile = settings.get('APP_ENV', 'prod')
    if not isinstance(profile, str) or profile.strip() not in {'prod', 'test'}:
        raise EnvironmentConfigError('APP_ENV 必须为 prod 或 test')
    return profile.strip()


def _read_local_dotenv(path: Path, *, include_local_channel: bool = False) -> dict[str, str | None]:
    try:
        values = dotenv_values(path, encoding='utf-8-sig', interpolate=False)
        return {name: value for name, value in values.items()
                if name not in (*CLOUD_ENV_NAMES, *_IGNORED_ENV_NAMES, *RETIRED_MODEL_ENV_NAMES, INHERITED_CONFIG_MARKER)
                or include_local_channel and name in YUWAN_ENV_NAMES}
    except (OSError, UnicodeError):
        raise EnvironmentConfigError('无法读取本地环境配置文件') from None


def initialize_environment(env_file: Path | None = None) -> None:
    """每个进程初始化一次；任务子进程复用父进程传入的配置。"""
    global _initialized
    with _initialization_lock:
        if _initialized:
            return
        if os.environ.get(INHERITED_CONFIG_MARKER) == '1':
            resolve_app_env(os.environ)
            os.environ.pop('YUWAN_ENABLED', None)
            _initialized = True
            return
        local = _read_local_dotenv(env_file or PROJECT_ROOT / '.env', include_local_channel=True)
        profile = resolve_app_env({**local, **os.environ})
        for name, value in local.items():
            if value is not None and name not in YUWAN_ENV_NAMES:
                os.environ.setdefault(name, value)
        from .cloudflare_kv import fetch_environment

        values = fetch_environment({**os.environ, 'APP_ENV': profile})
        cloud_count = len(values)
        from naruto_daily.llm.channels import CHANNELS, channel_values

        # 鱼玩只属于本机 .env；共享 KV 和旧进程配置不能为机器启用或禁用鱼玩。
        for name in (*YUWAN_ENV_NAMES, *_IGNORED_ENV_NAMES, *RETIRED_MODEL_ENV_NAMES):
            values.pop(name, None)
        keys, model = channel_values(local, CHANNELS[0])
        local_yuwan = bool(keys)
        if local_yuwan:
            values.update(YUWAN_API_KEY=local['YUWAN_API_KEY'], YUWAN_MODEL=model)
        # Publish only after every page and value has been read successfully.
        # Missing cloud settings must never reuse stale local/process credentials.
        for name in (*CLOUD_ENV_NAMES, *_IGNORED_ENV_NAMES):
            os.environ.pop(name, None)
        os.environ.update(values)
        os.environ['APP_ENV'] = profile
        _initialized = True
        logging.getLogger(__name__).info('Cloudflare KV 配置已加载：%d 项；鱼玩本地配置：%s',
                                         cloud_count, '启用' if local_yuwan else '未启用',
                                         extra={'backend_only': True})


def model_environment_for_child() -> dict[str, str]:
    """Pass the selected model/Redis profile; omit OSS, database and CF credentials."""
    names = (*CHANNEL_ENV_NAMES, 'REDIS_URL', 'MULTIMODAL_ROUTING_COUNTER_KEY')
    values = {name: os.environ[name] for name in names if name in os.environ}
    values['APP_ENV'] = resolve_app_env(os.environ)
    values[INHERITED_CONFIG_MARKER] = '1'
    return values


def read_multimodal_environment() -> dict[str, str | None]:
    """读取启动时注入的渠道配置；日志脱敏也可调用，不触发网络请求。"""
    return {name: os.environ.get(name) for name in CHANNEL_ENV_NAMES}


def read_environment() -> dict[str, str | None]:
    initialize_environment()
    process = {name: value for name, value in os.environ.items() if name not in RETIRED_MODEL_ENV_NAMES}
    if os.environ.get(INHERITED_CONFIG_MARKER) == '1':
        return process
    return {**_read_local_dotenv(PROJECT_ROOT / '.env'), **process}


def require_environment(values: Mapping[str, str | None], name: str) -> str:
    value = values.get(name)
    if value is None or not value.strip():
        source = ('本地 .env' if name in YUWAN_ENV_NAMES else
                  'Cloudflare KV' if name in CLOUD_ENV_NAMES else 'Cloudflare KV、本地 .env 或进程环境')
        raise EnvironmentConfigError(f'请在{source}中配置非空的 {name}')
    return value.strip()


def resolve_environment(
    value: Any, values: Mapping[str, str | None] | Callable[[], Mapping[str, str | None]],
) -> Any:
    """将 JSON 中完整的 ${变量名} 引用替换为环境值，其余字段保持原样。"""
    if isinstance(value, dict):
        return {key: resolve_environment(item, values) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve_environment(item, values) for item in value]
    if isinstance(value, str):
        match = re.fullmatch(r'\$\{([A-Za-z_][A-Za-z0-9_]*)\}', value)
        if match:
            return require_environment(values() if callable(values) else values, match[1])
    return value
