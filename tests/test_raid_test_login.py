"""本机的团本测试授权只服务于本人、当前 Windows 会话和测试环境。"""
import asyncio
import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest

from naruto_daily.login_service import raid_test_login as login

USER = str(uuid4())
OPTIONS = {'mainTask': 'team_raid', 'teamRaidMode': 'ten_tails'}
NOW = 1_800_000_000
CALLBACK = f'auth://tauth.qq.com/?#access_token=dummy&openid=owner&ret=0&auth_time={NOW * 1000}&expires_in=300'


@pytest.fixture
def credential(monkeypatch):
    monkeypatch.setenv('APP_ENV', 'test')
    saved = {'UserName': USER, 'CredentialBlob': CALLBACK.encode('utf-16-le')}

    def read(target, kind):
        if target != login._target(USER):
            raise OSError
        return saved

    monkeypatch.setitem(sys.modules, 'win32cred', SimpleNamespace(CredRead=read, CRED_TYPE_GENERIC=1))
    monkeypatch.setitem(sys.modules, 'pywintypes', SimpleNamespace(error=OSError))
    return saved


def test_windows_credential_is_scoped_and_keeps_the_original_expiry(monkeypatch, credential):
    def read(user=USER, channel='android_qq', options=OPTIONS, now=NOW):
        return login.read_authorization(user, channel, options, now)
    auth = read()
    assert auth.callback_url == CALLBACK and auth.captured_at_epoch_ms == NOW * 1000
    assert 'dummy' not in repr(auth)
    assert read(now=NOW + 299) is not None and read(now=NOW + 300) is None
    assert read(now=NOW - 1) is None and read(user=str(uuid4())) is None
    assert read(channel='ios_qq') is None and read(channel='android_wechat') is None
    assert read(options={'mainTask': 'daily'}) is None and read(options={'mainTask': 'arena_weekly'}) is None
    credential['UserName'] = str(uuid4())
    assert read() is None
    credential['UserName'] = USER
    monkeypatch.setenv('APP_ENV', 'prod')
    assert read() is None


@pytest.mark.parametrize('callback', [
    CALLBACK + '&access_token=two', CALLBACK.replace('ret=0', 'ret=1'),
    CALLBACK.replace('tauth.qq.com', 'example.com'), CALLBACK.replace('openid=owner', 'openid='),
    CALLBACK.replace('300', 'bad'), CALLBACK.replace('auth_time', 'issued'), '',
])
def test_invalid_local_authorization_falls_back_to_scan(credential, callback):
    credential['CredentialBlob'] = callback.encode('utf-16-le')
    assert login.read_authorization(USER, 'android_qq', OPTIONS, NOW) is None


@pytest.mark.parametrize('exits,expire,expected_code,launches', [
    (0, False, 0, 1), (1, False, 0, 2), (2, False, 1, 2), (1, True, 1, 1),
])
def test_worker_still_confirms_game_authorization_and_home(
        monkeypatch, tmp_path, credential, exits, expire, expected_code, launches):
    from naruto_team_raid import RaidGameExited
    from naruto_daily.login_service import ldplayer_worker
    from test_login_service_ldplayer_worker import daily_dependencies, invoke, request
    calls = []
    dependencies = list(daily_dependencies(calls))

    class Manager(dependencies[0]):
        def capture_apps_installed(self, instance, deadline):
            return True

    class Capture:
        def __init__(self, device, **kwargs):
            assert kwargs['user_id'] == USER

        def prepare_login(self):
            calls.append('reset_login')

        def inject(self, authorization, *, local_raid):
            assert local_raid and authorization.callback_url == CALLBACK
            calls.append('inject')

    class Daily:
        def __init__(self, **kwargs):
            pass

        def wait_for_authorization(self, deadline):
            calls.append('game_authorization')

        def finish_login(self, deadline):
            calls.append('home')

        def run_daily(self, deadline):
            assert self.local_raid_login
            assert deadline == NOW + 3600
            calls.append('raid')
            if calls.count('raid') <= exits:
                if expire:
                    credential['CredentialBlob'] = b''
                raise RaidGameExited('游戏进程已退出')
            return 1

        def reserve_raid_retry(self, deadline, *, battle_retries):
            assert battle_retries is None
            assert deadline == NOW + 3600
            return NOW + 180

    dependencies[0] = Manager
    monkeypatch.setattr(ldplayer_worker, '_load_capture_session', lambda: Capture)
    monkeypatch.setattr(ldplayer_worker, '_load_daily_session', lambda: Daily)
    code, events = invoke(monkeypatch, request(
        loginType='android_qq', userOptions=OPTIONS, captureUserId=USER, localRaidLogin=True,
        captureAttemptId='a' * 32, dailyConfigPath=str(tmp_path / 'daily.json'), dailyTimeoutSeconds=3600,
    ), tuple(dependencies))
    assert code == expected_code
    cycle = ['reset_login', 'launch', 'inject', 'game_authorization', 'home', 'raid']
    assert calls == ['allocate', 'start'] + cycle * launches
    assert [event['type'] for event in events if event['type'] != 'log'] == [
        'stage', 'stage', 'authorized', 'logged_in', 'error' if expected_code else 'daily_completed']
    assert 'dummy' not in json.dumps(events)


@pytest.mark.parametrize('profile,owner,authorized,result', [
    ('test', USER, True, 'completed'),
    ('test', USER, False, 'failed'),
    ('test', str(uuid4()), True, 'failed'),
    ('prod', USER, True, 'failed'),
])
def test_parent_only_accepts_an_owned_authorized_raid_without_qr(
        monkeypatch, tmp_path, credential, profile, owner, authorized, result):
    from test_login_service_worker import worker, fake_server, MemoryStorage, task_body, enqueue
    from test_login_service_daily_runtime import CHILD_PROGRAM, RecordingPool, AUTHORIZED, LOGGED_IN, COMPLETED, emit
    monkeypatch.setattr('naruto_daily.login_service.runtime.FAILED_INSTANCE_HOLD_SECONDS', 0)
    credential['CredentialBlob'] = CALLBACK.replace(str(NOW * 1000), str(int(time.time() * 1000))).encode('utf-16-le')

    async def scenario():
        runtime = worker(fake_server(), MemoryStorage(), app_env=profile, emulator_driver='ldplayer',
                         ldplayer_console_path=tmp_path / 'console.exe', ldplayer_pool_indices=(1,),
                         ldplayer_state_dir=tmp_path / 'state', database_url='postgresql://db.invalid/test')
        client = runtime._redis_queue._client
        body = task_body() | {'loginTimeoutSeconds': 600, 'userOptions': OPTIONS, 'loginType': 'android_qq',
                              'localRaidLogin': True, 'userId': USER}
        key, _, _ = await enqueue(client, runtime, body, session_fields={'userId': owner})
        record = await runtime._redis_queue.pop()
        runtime._tasks[record.id] = record
        runtime._manager = pool = RecordingPool(record.id)
        run = runtime._run_child

        async def child(current, command, message, **kwargs):
            assert message['dailyTimeoutSeconds'] == 3600
            plan = [emit({'type': 'stage', 'status': 'preparing_qr'})]
            if authorized:
                plan.append(emit(AUTHORIZED))
            message['plan'] = plan + [emit(LOGGED_IN), emit(COMPLETED)]
            try:
                return await run(current, [sys.executable, '-u', '-c', CHILD_PROGRAM], message, **kwargs)
            finally:
                assert 'dummy' not in json.dumps(message)

        monkeypatch.setattr(runtime, '_run_child', child)
        try:
            await asyncio.wait_for(runtime._process_record(record), 8)
            final = json.loads(await client.get(key))
            assert record.daily_status == result
            assert bool(final.get('loginAuthorized')) == (result == 'completed')
            if result == 'completed':
                assert record.execution_deadline == record.authorized_at + 3600
                assert final['executionDeadline'] == record.execution_deadline
            assert record.scan_captured_at is None and not record.qr_published
            assert runtime.storage.put_ids == [] and pool.closed == [record.id]
            assert await client.llen(runtime.config.redis_queue_key) == 0
        finally:
            await runtime.stop()
    asyncio.run(scenario())


def test_practice_flag_does_not_modify_other_runs(tmp_path, monkeypatch):
    from test_login_service_daily import session_for
    from naruto_team_raid.raid import TeamRaid

    def configure(payload):
        payload['tasks']['ten_tails'] = [{'type': 'handle_ten_tails', 'match_wait_seconds': 360}]

    calls = []
    monkeypatch.setattr(TeamRaid, 'run', lambda self, seconds, *, practice, max_retries: calls.append(practice))
    session, clock, _ = session_for(tmp_path, change=configure, user_options=OPTIONS)
    session._logged_in = True
    session.local_raid_login = True
    session.run_daily(clock() + 3000)
    session.local_raid_login = False
    session.run_daily(clock() + 3000)
    assert calls == [True, False]


@pytest.mark.parametrize('local,retries,remaining,allowed', [
    (True, 2, 3000, True), (True, 1, 1580, True), (True, 0, 3000, False),
    (False, 2, 3000, False), (True, 2, 1440, False),
])
def test_raid_restart_uses_the_original_time_and_retry_budget(tmp_path, local, retries, remaining, allowed):
    from test_login_service_daily import session_for

    def configure(payload):
        payload['tasks']['ten_tails'] = [
            {'type': 'handle_ten_tails', 'match_wait_seconds': 360, 'max_retries': retries}]

    session, clock, _ = session_for(tmp_path, change=configure, user_options=OPTIONS)
    session.local_raid_login = local
    deadline = clock() + remaining
    cutoff = session.reserve_raid_retry(deadline)
    if allowed:
        assert clock() < cutoff <= min(clock() + 180, deadline - 1440)
    else:
        assert cutoff is None
    assert session._daily_actions[0]['max_retries'] == retries - int(allowed)


@pytest.mark.parametrize('remaining,battle_retries,rejoin_only', [
    (1162, 1, True), (1440, 1, True), (1500, 2, True), (1620, 2, False),
    (1162, 0, None), (180, 1, None), (1162, None, None),
])
def test_local_raid_exit_after_a_battle_distinguishes_rejoin_from_new_match(
        tmp_path, remaining, battle_retries, rejoin_only):
    from test_login_service_daily import session_for

    def configure(payload):
        payload['tasks']['ten_tails'] = [
            {'type': 'handle_ten_tails', 'match_wait_seconds': 360, 'max_retries': 2}]

    session, clock, _ = session_for(tmp_path, change=configure, user_options=OPTIONS)
    session.local_raid_login = True
    cutoff = session.reserve_raid_retry(clock() + remaining, battle_retries=battle_retries)
    action, = session._daily_actions
    if rejoin_only is None:
        assert cutoff is None and action['max_retries'] == 2
        assert 'rejoin_only' not in action
    else:
        assert cutoff == clock() + 180
        assert action.get('rejoin_only', False) is rejoin_only
        assert action['max_retries'] == battle_retries - 1


def test_no_qr_login_never_asks_the_user_to_scan_in_status_messages():
    from test_login_service_run_logs import body, config, make_reporter, parse_queue_task, published
    record = parse_queue_task(body() | {'userOptions': OPTIONS}, 'login')
    record.local_raid_login = True
    reporter = make_reporter(config(), SimpleNamespace(owner='test-worker'))
    for stage in ('preparing_qr', 'finishing_login'):
        reporter.emit(record, status=stage)
    messages = [event['message'] for _, event in published(reporter, record.id)]
    assert len(messages) == 2 and all('本机' in message and '扫码' not in message for message in messages)


def test_qq_callback_does_not_enter_host_process_arguments(monkeypatch):
    from naruto_daily.login_service.qr_navigation import LoginDevice

    def run(cmd, **kwargs):
        assert cmd[-2:] == ['shell', 'sh'] and 'private' not in str(cmd)
        assert b'--arg private' in kwargs['input']
        return SimpleNamespace(stdout=b'ok')

    monkeypatch.setattr('subprocess.run', run)
    device = LoginDevice(Path('adb.exe'), 'emulator-5556', time.time() + 5)
    assert device._run('shell', 'content', 'call', '--method', 'inject', '--arg', 'private') == b'ok'
