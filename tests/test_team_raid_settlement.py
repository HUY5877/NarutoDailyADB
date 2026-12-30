"""复核团本结算帧，从真实的子进程协议测到 QQ 请求边界。"""
import asyncio
import base64
import hashlib
import json
import threading
from io import BytesIO
from urllib.error import HTTPError

import cv2
import numpy as np
import pytest

from naruto_daily.common.visual import VisualError
from naruto_daily.login_service import ldplayer_worker
from naruto_daily.login_service.queue import RedisQueueError
from naruto_team_raid.limbo.raid import LimboRaid
from naruto_team_raid.settlement import MAX_SETTLEMENT_BYTES, report_settlement, settlement_reporting
from naruto_team_raid.shinobi_war.raid import WarRaid
from naruto_team_raid.tailed_beasts.raid import BeastRaid
from naruto_team_raid.ten_tails.raid import Raid
from test_limbo_raid import raid as limbo_raid, screen as limbo_screen
from test_login_service_daily_runtime import (
    COMPLETED, LOGGED_IN, QR, emit, eventually, gate, make_runtime, record_with_ttl, start_processing,
)
from test_login_service_ldplayer_worker import daily_dependencies, invoke, request
from test_login_service_qq_notify import (
    GROUP, TOKEN, HTTPResponse, QQTransport, make_notifier, request_json, token_response,
)
from test_login_service_task_notifications import drain_notifications, enable_notifications
from test_ten_tails import Device, hall, home_screen, picture


@pytest.mark.parametrize('cls,title', [
    (Raid, 'victory'), (LimboRaid, 'limbo_result'), (WarRaid, 'war_result'), (BeastRaid, 'beast_result'),
])
def test_formal_clear_reports_only_the_verified_frame_and_stops_without_input(cls, title):
    result = cls.frame_type(picture(title, 'clear_time', 'back').bgr)
    # 复核成功后即使设备不再提供任何画面，也必须正常结束。
    device = Device(picture('clear_time', 'back'), result)
    opts = {'difficulty': '修罗'} if cls in (WarRaid, BeastRaid) else {}
    raid = cls(device, lambda: device.time, device.sleep, **opts)
    raid.frame = device.frame
    sent = []
    with settlement_reporting(sent.append):
        assert raid.finish(practice=False) == 'cleared'
    jpeg, = sent
    assert not device.taps and not device.moves
    assert jpeg == cv2.imencode('.jpg', result.bgr, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes()


def test_practice_unconfirmed_results_and_reward_only_never_send_images():
    sent = []
    with settlement_reporting(sent.append):
        device = Device(picture('victory', 'clear_time', 'back'), hall(), home_screen())
        assert device.raid().finish(practice=True) == 'cleared'
        assert device.taps == [(173, 1021), (1857, 51)]
        with pytest.raises(VisualError, match='再次确认'):
            Device(picture('back')).raid().finish(practice=False)
        device = Device(picture('completed'), hall(), home_screen())
        assert device.raid().claim_final(picture('mission', 'ten', 'claim'), False) == 'claimed'
    assert not sent


def test_image_channel_failure_still_finishes_on_the_result_screen(caplog):
    def broken(jpeg):
        raise OSError('private delivery detail')

    device = Device(picture('victory', 'clear_time', 'back'))
    with settlement_reporting(broken):
        assert device.raid().finish(practice=False) == 'cleared'
    assert not device.taps and not device.moves
    assert '未能上报团本结算图' in caplog.text and 'private delivery detail' not in caplog.text


def test_large_frame_stays_under_the_child_protocol_limit():
    sent = []
    frame = np.random.default_rng(1).integers(0, 256, (810, 1440, 3), dtype=np.uint8)
    with settlement_reporting(sent.append):
        report_settlement(frame)
    jpeg, = sent
    assert len(jpeg) <= MAX_SETTLEMENT_BYTES
    assert cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR).shape == frame.shape


def limbo_worker_result(monkeypatch, tmp_path, *, enabled):
    result = limbo_screen('limbo_result', 'clear_time', 'back')

    class Session:
        def __init__(self, **kwargs):
            pass

        def wait_for_authorization(self, deadline):
            pass

        def finish_login(self, deadline):
            pass

        def run_daily(self, deadline):
            raid = limbo_raid(result)
            assert raid.finish(practice=False) == 'cleared'
            assert not raid.client.taps and not raid.client.moves
            return 1

    monkeypatch.setattr(ldplayer_worker, '_load_daily_session', lambda: Session)
    message = request(dailyConfigPath=str(tmp_path / 'daily.json'), dailyTimeoutSeconds=3600,
                      userOptions={'mainTask': 'team_raid', 'teamRaidMode': 'limbo'}, notifyRaidSettlement=enabled)
    code, events = invoke(monkeypatch, message, daily_dependencies([]))
    assert code == 0 and events[-1]['type'] == 'daily_completed'
    return result, events


@pytest.mark.parametrize('enabled', [False, True])
def test_worker_keeps_the_image_out_of_logs_and_requires_notification_opt_in(monkeypatch, tmp_path, enabled):
    _, events = limbo_worker_result(monkeypatch, tmp_path, enabled=enabled)
    images = [e for e in events if e['type'] == 'raid_settlement']
    assert len(images) == int(enabled)
    assert all(len(json.dumps(e)) <= 1_000_000 for e in events)
    if enabled:
        image, = images
        assert base64.b64decode(image['jpeg'], validate=True).startswith(b'\xff\xd8\xff')
        assert image['jpeg'][:48] not in json.dumps([e for e in events if e['type'] == 'log'])


@pytest.mark.parametrize('reason', ['not_started', 'practice', 'other_task', 'skipped', 'invalid'])
def test_ineligible_tasks_and_bad_payloads_do_not_schedule_a_group_message(monkeypatch, tmp_path, reason):
    record = record_with_ttl()
    record.user_options['mainTask'] = 'daily' if reason == 'other_task' else 'team_raid'
    record.local_raid_login = reason == 'practice'
    record.raid_card_completed = reason == 'skipped'
    record.daily_status = 'finishing_login' if reason == 'not_started' else 'running_daily'
    runtime, _, queue, _ = make_runtime(tmp_path, monkeypatch, record, [])
    enable_notifications(runtime, queue)
    if reason == 'invalid':
        for payload in (None, '!invalid!', QR['png'], base64.b64encode(
                b'\xff\xd8\xff' + b'x' * MAX_SETTLEMENT_BYTES + b'\xff\xd9').decode('ascii')):
            runtime._remember_raid_settlement(record, payload)
    else:
        jpeg = cv2.imencode('.jpg', picture('victory', 'clear_time', 'back').bgr)[1]
        runtime._remember_raid_settlement(record, base64.b64encode(jpeg).decode('ascii'))
    assert record._raid_settlement_jpeg is None and not runtime._notification_tasks


MATERIAL = 'https://api.bot.qq.com/v2/media-images'
SIGNED = 'https://fixture.cos.ap-guangzhou.myqcloud.com/raid?sign=private'
REF = 'qqbot-media://image/v1/raid_test-A'
PREPARED = {'upload_id': 'up1', 'presigned_url': SIGNED}
UPLOADED = {'image_id': '123_img1', 'url': REF, 'preview_url': 'https://private.invalid'}


def put_result(data):
    response = HTTPResponse(b'')
    response.headers = {'ETag': '"' + hashlib.md5(data, usedforsecurity=False).hexdigest() + '"'}
    return response


def test_limbo_immediate_clear_delivers_the_same_frame_in_one_qq_result(monkeypatch, tmp_path):
    result, events = limbo_worker_result(monkeypatch, tmp_path, enabled=True)
    jpeg = cv2.imencode('.jpg', result.bgr, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes()
    # 直接重放登录后的子进程输出，结算图和完成事件之间没有领奖等待。
    plan = [emit(QR), *map(emit, events[events.index(LOGGED_IN):])]

    async def scenario():
        record = record_with_ttl()
        record.user_options.update(mainTask='team_raid', teamRaidMode='limbo')
        runtime, _, queue, pool = make_runtime(tmp_path, monkeypatch, record, plan)
        enable_notifications(runtime, queue)
        transport = QQTransport(token_response(), {'id': 'qr'}, PREPARED, put_result(jpeg), UPLOADED,
                                {'id': 'result'}, {})
        _, runtime._qq_notifier = make_notifier(monkeypatch, transport)
        try:
            await runtime._process_record(record)
            await drain_notifications(runtime)
            assert record.daily_status == 'completed' and pool.closed == [record.id]
            assert [r.data for r, _ in transport.requests if r.get_method() == 'PUT'] == [jpeg]
            qr, message = [request_json(r) for r, _ in transport.requests if r.full_url.endswith('/messages')]
            assert '二维码' in qr['content']
            assert message['markdown']['content'] == (
                f'雪花，团队副本「轮墓边狱」任务已结束，请查看任务记录。\n![团本结算]({REF})')
        finally:
            await runtime.stop()

    asyncio.run(scenario())


@pytest.mark.parametrize('bound', [True, False])
def test_one_named_raid_result_after_cleanup(monkeypatch, tmp_path, caplog, bound):
    async def scenario():
        record = record_with_ttl()
        record.user_options.update(mainTask='team_raid', teamRaidMode='ten_tails')
        jpeg = cv2.imencode('.jpg', picture('victory', 'clear_time', 'back').bgr)[1].tobytes()
        encoded = base64.b64encode(jpeg).decode('ascii')
        event = emit({'type': 'raid_settlement', 'jpeg': encoded})
        release = tmp_path / 'finish'
        plan = [emit(QR), emit(LOGGED_IN), event, event, gate(release), emit(COMPLETED)]
        runtime, storage, queue, pool = make_runtime(tmp_path, monkeypatch, record, plan)
        enable_notifications(runtime, queue)

        class Bindings:
            async def resolve(self, user_id):
                return 'member1' if bound else ''

        transport = QQTransport(token_response(), {'id': 'qr'}, PREPARED, put_result(jpeg), UPLOADED,
                                {'id': 'result'}, {})
        _, runtime._qq_notifier = make_notifier(monkeypatch, transport)
        work = start_processing(runtime, record)
        try:
            await eventually(lambda: record._raid_settlement_jpeg is not None)
            await drain_notifications(runtime)
            assert not pool.closed and len(transport.requests) == 2
            assert '二维码' in request_json(transport.requests[1][0])['content']
            assert 'settlement' not in repr(record) and encoded[:48] not in json.dumps(record.to_view())
            runtime._qq_binding_resolver = Bindings()
            release.touch()
            await asyncio.wait_for(work, 5)
            runtime._notify_task_finished(record, 'completed')
            await drain_notifications(runtime)
            assert record.daily_status == 'completed' and pool.closed == [record.id]
            assert record._raid_settlement_jpeg is None
            assert storage.put_ids == [record.id]
            prepare, put, complete, message, delete = [r for r, _ in transport.requests[2:]]
            assert prepare.full_url == MATERIAL + '/prepare'
            digest = hashlib.md5(jpeg, usedforsecurity=False).hexdigest()
            assert request_json(prepare) == {
                'file_name': 'team-raid.jpg', 'file_size': len(jpeg), 'content_type': 'image/jpeg',
                'md5': digest, 'sha1': hashlib.sha1(jpeg, usedforsecurity=False).hexdigest(),
            }
            assert put.get_method() == 'PUT' and put.full_url == SIGNED and put.data == jpeg
            assert put.get_header('Content-type') == 'image/jpeg' and not put.has_header('Authorization')
            assert complete.full_url == MATERIAL + '/complete'
            assert request_json(complete) == {'upload_id': 'up1', 'md5': digest}
            assert message.full_url == f'https://api.bot.qq.com/v2/groups/{GROUP}/messages'
            prefix = '<qqbot-at-user id="member1" /> ' if bound else '雪花，'
            assert request_json(message) == {
                'msg_seq': 2, 'msg_type': 2,
                'markdown': {'content': prefix + '团队副本「十尾人柱力」任务已结束，请查看任务记录。\n'
                                        f'![团本结算]({REF})', 'force_verify_image_resource': True},
            }
            assert delete.full_url == MATERIAL + '/123_img1/delete' and delete.get_method() == 'DELETE'
            assert all(r.get_header('Authorization') == f'QQBot {TOKEN}' for r in (prepare, complete, message, delete))
            assert all(secret not in caplog.text for secret in (SIGNED, REF, encoded[:48], TOKEN))
        finally:
            release.touch(exist_ok=True)
            await runtime.stop()
    asyncio.run(scenario())


@pytest.mark.parametrize('stage', ['prepare', 'unsafe_url', 'put', 'etag', 'complete', 'invalid_material',
                                   'image_rejected', 'http_rejected', 'timeout', 'no_receipt', 'delete'])
def test_raid_result_fallback_is_safe_and_never_replays_an_uncertain_send(monkeypatch, caplog, stage):
    jpeg = b'fixture'
    failure = TimeoutError('private upload error')
    requests = {
        'prepare': [failure],
        'unsafe_url': [dict(PREPARED, presigned_url='https://untrusted.invalid/upload')],
        'put': [PREPARED, failure],
        'etag': [PREPARED, put_result(b'wrong')],
        'complete': [PREPARED, put_result(jpeg), {'code': 40035007}],
        'invalid_material': [PREPARED, put_result(jpeg), dict(UPLOADED, url='https://private.invalid')],
    }
    responses = requests.get(stage, [PREPARED, put_result(jpeg), UPLOADED])
    if stage in ('timeout', 'no_receipt'):
        responses.extend([failure if stage == 'timeout' else {}, {}])
    elif stage == 'delete':
        responses.extend([{'id': 'result'}, failure])
    else:
        if stage == 'image_rejected':
            responses.append({'code': 40034004})
        if stage == 'http_rejected':
            responses.append(HTTPError('https://api.bot.qq.com', 400, '', {}, BytesIO(b'{"code":40035009}')))
        responses.append({'id': 'text'})
        if stage in ('invalid_material', 'image_rejected', 'http_rejected'):
            responses.append({})
    transport = QQTransport(token_response(), *responses)
    module, notifier = make_notifier(monkeypatch, transport)
    call = notifier.notify_task_finished('task', '雪花', status='completed', main_task='team_raid',
                                         raid_settlement=jpeg)
    if stage in ('timeout', 'no_receipt'):
        with pytest.raises(module.QQNotifyError):
            asyncio.run(call)
    else:
        asyncio.run(call)
    assert not transport.responses
    messages = [request_json(r) for r, _ in transport.requests if r.full_url.endswith('/messages')]
    if stage in ('timeout', 'no_receipt', 'delete'):
        assert len(messages) == 1 and REF in messages[0]['markdown']['content']
    else:
        assert len(messages) == (2 if stage in ('image_rejected', 'http_rejected') else 1)
        assert messages[-1]['content'].startswith('雪花，团队副本')
    assert all(value not in caplog.text for value in (SIGNED, REF, 'private upload error', TOKEN))


def test_simultaneous_raids_keep_each_name_and_screenshot_together(monkeypatch, tmp_path):
    async def scenario():
        first, second = record_with_ttl(), record_with_ttl()
        runtime, _, queue, _ = make_runtime(tmp_path, monkeypatch, first, [])
        enable_notifications(runtime, queue)
        transport = QQTransport(token_response(), {'id': 'second'}, {}, {'id': 'first'}, {})
        module, runtime._qq_notifier = make_notifier(monkeypatch, transport)
        release = threading.Event()
        first_upload = threading.Event()

        def upload(token, jpeg):
            label = jpeg[3:-2].decode()
            if label == 'first':
                first_upload.set()
                assert release.wait(5)
            return label, f'qqbot-media://image/v1/{label}'

        monkeypatch.setattr(module, '_upload_raid_image', upload)
        try:
            for record, label, user, mode in [(first, b'first', '雪花', 'ten_tails'),
                                               (second, b'second', '云[二](三)', 'limbo')]:
                record.username, record.daily_started_at, record.daily_status = user, 1, 'running_daily'
                record.user_options.update(mainTask='team_raid', teamRaidMode=mode)
                jpeg = b'\xff\xd8\xff' + label + b'\xff\xd9'
                runtime._remember_raid_settlement(record, base64.b64encode(jpeg).decode())
            runtime._notify_task_finished(first, 'completed')
            await eventually(first_upload.is_set)
            runtime._notify_task_finished(second, 'completed')
            await eventually(lambda: len(transport.requests) == 3)
            release.set()
            await drain_notifications(runtime)
            result = [request_json(r)['markdown']['content'] for r, _ in transport.requests
                      if r.full_url.endswith('/messages')]
            assert len(result) == 2
            assert result[0].startswith(r'云\[二\]\(三\)，团队副本「轮墓边狱」') and result[0].endswith('/second)')
            assert result[1].startswith('雪花，团队副本「十尾人柱力」') and result[1].endswith('/first)')
        finally:
            release.set()
            await runtime.stop()
    asyncio.run(scenario())


@pytest.mark.parametrize('stage', ['complete', 'messages'])
def test_cancellation_during_upload_or_delivery_still_releases_material(monkeypatch, stage):
    started, release = threading.Event(), threading.Event()
    jpeg = b'fixture'

    class Paused(QQTransport):
        def __call__(self, request, *, timeout):
            response = super().__call__(request, timeout=timeout)
            if request.full_url.endswith('/' + stage):
                started.set()
                assert release.wait(5)
            return response

    transport = Paused(token_response(), PREPARED, put_result(jpeg), UPLOADED, {'id': 'result'}, {})
    _, notifier = make_notifier(monkeypatch, transport)

    async def scenario():
        pending = asyncio.create_task(notifier.notify_task_finished(
            'task', '雪花', status='completed', main_task='team_raid', raid_settlement=jpeg))
        try:
            await eventually(started.is_set)
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending
            assert all(r.get_method() != 'DELETE' for r, _ in transport.requests)
        finally:
            release.set()

    asyncio.run(scenario())
    assert transport.requests[-1][0].get_method() == 'DELETE'
    assert sum(r.full_url.endswith('/messages') for r, _ in transport.requests) == int(stage == 'messages')


@pytest.mark.parametrize('outcome', ['exit_failure', 'commit_retry'])
def test_settlement_waits_for_a_successful_terminal_commit(monkeypatch, tmp_path, outcome):
    monkeypatch.setattr('naruto_daily.login_service.runtime.FAILED_INSTANCE_HOLD_SECONDS', 0)

    async def scenario():
        record = record_with_ttl()
        record.user_options['mainTask'] = 'team_raid'
        jpeg = b'\xff\xd8\xfftask\xff\xd9'
        event = emit({'type': 'raid_settlement', 'jpeg': base64.b64encode(jpeg).decode()})
        plan = [emit(QR), emit(LOGGED_IN), event, emit(COMPLETED)]
        if outcome == 'exit_failure':
            plan.append({'exit': 7})
        runtime, _, queue, _ = make_runtime(tmp_path, monkeypatch, record, plan)
        enable_notifications(runtime, queue)
        final = ([{'id': 'failed'}] if outcome == 'exit_failure' else
                 [PREPARED, put_result(jpeg), UPLOADED, {'id': 'result'}, {}])
        transport = QQTransport(token_response(), {'id': 'qr'}, *final)
        _, runtime._qq_notifier = make_notifier(monkeypatch, transport)
        original = queue.set_execution_status

        async def unavailable(current, status):
            if status == 'completed':
                raise RedisQueueError('temporary outage')
            return await original(current, status)

        monkeypatch.setattr(queue, 'set_execution_status', unavailable)
        try:
            await asyncio.wait_for(runtime._process_record(record), 5)
            await drain_notifications(runtime)
            if outcome == 'exit_failure':
                assert record.daily_status == 'failed' and len(transport.requests) == 3
                assert '没能完成' in request_json(transport.requests[-1][0])['content']
            else:
                assert len(transport.requests) == 2 and record._raid_settlement_jpeg == jpeg
                monkeypatch.setattr(queue, 'set_execution_status', original)
                await runtime._sweep()
                await drain_notifications(runtime)
                assert REF in request_json(transport.requests[-2][0])['markdown']['content']
            assert record._raid_settlement_jpeg is None
        finally:
            await runtime.stop()
    asyncio.run(scenario())
