"""仅在当前 Windows 登录会话中，为指定的测试用户复用安卓 QQ 团本授权。"""
from __future__ import annotations

import argparse
from getpass import getpass
import json
import os
import time
from urllib.parse import parse_qs, urlsplit
from uuid import UUID


def _target(user_id: str) -> str:
    return f'NarutoDailyADB/test/team_raid/android_qq/{UUID(user_id)}'


def _authorization(callback: str, now: float):
    from .qq_capture import CapturedAuthorization

    try:
        address = urlsplit(callback)
        if (address.scheme != 'auth' or address.netloc != 'tauth.qq.com' or address.path not in ('', '/')
                or address.query or any(c.isspace() for c in callback)):
            return None
        fields = parse_qs(address.fragment, keep_blank_values=True, max_num_fields=64)
        if fields.get('ret') != ['0']:
            return None
        for name in ('access_token', 'openid', 'auth_time', 'expires_in'):
            if len(fields.get(name, ())) != 1 or not fields[name][0]:
                return None
        issued = int(fields['auth_time'][0])
        lifetime = int(fields['expires_in'][0])
        if not 0 < issued <= now * 1000 < issued + lifetime * 1000:
            return None
        return CapturedAuthorization(callback, issued)
    except (ValueError, TypeError, KeyError):
        return None


def read_authorization(user_id, login_type, options, now):
    if (os.environ.get('APP_ENV') != 'test' or login_type != 'android_qq'
            or options.get('mainTask') != 'team_raid' or not isinstance(user_id, str)):
        return None
    try:
        import pywintypes
        import win32cred
    except ImportError:
        return None
    try:
        target = _target(user_id)
        credential = win32cred.CredRead(target, win32cred.CRED_TYPE_GENERIC)
        if credential['UserName'] != user_id:
            return None
        return _authorization(credential['CredentialBlob'].decode('utf-16-le'), now)
    except (pywintypes.error, ValueError):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('save', 'clear'))
    parser.add_argument('task_id', type=UUID, help='本人已登录的测试服安卓 QQ 团本任务编号')
    args = parser.parse_args()
    from .config import load_config
    config = load_config()
    if config.app_env != 'test':
        raise SystemExit('只允许在 APP_ENV=test 中配置团本测试授权')
    import redis
    import win32cred

    with redis.Redis.from_url(config.redis_url, socket_connect_timeout=5, socket_timeout=5) as client:
        record = json.loads(client.get(f'{config.redis_queue_key}:runs:{args.task_id}') or '{}')
    if (record.get('id') != str(args.task_id) or record.get('loginAuthorized') is not True
            or record.get('loginType') != 'android_qq' or record.get('userOptions', {}).get('mainTask') != 'team_raid'):
        raise SystemExit('没有找到已授权的安卓 QQ 团本测试任务')
    user_id = record['userId']
    target = _target(user_id)
    if args.command == 'clear':
        win32cred.CredDelete(target, win32cred.CRED_TYPE_GENERIC)
        print('已清除本机的团本测试授权')
        return
    callback = getpass('输入本人 QQ 授权回调（不回显）: ').strip()
    if not _authorization(callback, time.time()):
        raise SystemExit('本机测试授权格式无效或已过期')
    win32cred.CredWrite({
        'Type': win32cred.CRED_TYPE_GENERIC, 'TargetName': target, 'UserName': user_id,
        'CredentialBlob': callback, 'Persist': win32cred.CRED_PERSIST_SESSION,
    })
    print('本次 Windows 会话已启用安卓 QQ 团本测试授权')


if __name__ == '__main__':
    main()
