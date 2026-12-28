"""复核团本结算帧，从真实的子进程协议测到 QQ 请求边界。"""
import asyncio
import base64
import json

import cv2
import numpy as np
import pytest

from naruto_daily.common.visual import VisualError
from naruto_daily.login_service import ldplayer_worker
from naruto_team_raid.limbo.raid import LimboRaid
from naruto_team_raid.settlement import MAX_SETTLEMENT_BYTES, report_settlement, settlement_reporting
from naruto_team_raid.shinobi_war.raid import WarRaid
from naruto_team_raid.tailed_beasts.raid import BeastRaid
from naruto_team_raid.ten_tails.raid import Raid
from test_login_service_daily_runtime import COMPLETED, LOGGED_IN, QR, emit, make_runtime, record_with_ttl
from test_login_service_ldplayer_worker import daily_dependencies, invoke, request
from test_login_service_qq_notify import GROUP, TOKEN, QQTransport, make_notifier, request_json, token_response
from test_login_service_task_notifications import drain_notifications, enable_notifications
from test_ten_tails import Device, hall, picture


@pytest.mark.parametrize('cls,title', [
    (Raid, 'victory'), (LimboRaid, 'limbo_result'), (WarRaid, 'war_result'), (BeastRaid, 'beast_result'),
])
def test_only_the_confirmed_final_frame_is_sent_before_returning(cls, title):
    result = cls.frame_type(picture(title, 'clear_time', 'back').bgr)
    device = Device(picture('clear_time', 'back'), result, picture('completed'), hall(), picture('ninja'))
    opts = {'difficulty': '修罗'} if cls in (WarRaid, BeastRaid) else {}
    raid = cls(device, lambda: device.time, device.sleep, **opts)
    raid.frame = device.frame
    sent = []
    with settlement_reporting(lambda jpeg: sent.append((jpeg, device.taps.copy()))):
        assert raid.finish(practice=False) == 'cleared'
    (jpeg, taps), = sent
    assert not taps and device.taps[0] == (173, 1021)
    assert jpeg == cv2.imencode('.jpg', result.bgr, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes()


def test_practice_unconfirmed_results_and_reward_only_never_send_images():
    sent = []
    with settlement_reporting(sent.append):
        device = Device(picture('victory', 'clear_time', 'back'), hall(), picture('ninja'))
        assert device.raid().finish(practice=True) == 'cleared'
        with pytest.raises(VisualError, match='再次确认'):
            Device(picture('back')).raid().finish(practice=False)
        device = Device(picture('completed'), hall(), picture('ninja'))
        assert device.raid().claim_final(picture('mission', 'ten', 'claim'), False) == 'claimed'
    assert not sent


def test_image_channel_failure_does_not_interrupt_collection(caplog):
    def broken(jpeg):
        raise OSError('private delivery detail')

    device = Device(picture('victory', 'clear_time', 'back'), picture('completed'), hall(), picture('ninja'))
    with settlement_reporting(broken):
        assert device.raid().finish(practice=False) == 'cleared'
    assert device.taps[-1] == (1857, 51)
    assert '继续领奖' in caplog.text and 'private delivery detail' not in caplog.text


def test_large_frame_stays_under_the_child_protocol_limit():
    sent = []
    frame = np.random.default_rng(1).integers(0, 256, (810, 1440, 3), dtype=np.uint8)
    with settlement_reporting(sent.append):
        report_settlement(frame)
    jpeg, = sent
    assert len(jpeg) <= MAX_SETTLEMENT_BYTES
    assert cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR).shape == frame.shape


@pytest.mark.parametrize('enabled', [False, True])
def test_worker_keeps_the_image_out_of_logs_and_requires_notification_opt_in(monkeypatch, tmp_path, enabled):
    class Session:
        def __init__(self, **kwargs):
            pass

        def wait_for_authorization(self, deadline):
            pass

        def finish_login(self, deadline):
            pass

        def run_daily(self, deadline):
            device = Device(picture('victory', 'clear_time', 'back'), picture('completed'), hall(), picture('ninja'))
            assert device.raid().finish(practice=False) == 'cleared'
            return 1

    monkeypatch.setattr(ldplayer_worker, '_load_daily_session', lambda: Session)
    message = request(dailyConfigPath=str(tmp_path / 'daily.json'), dailyTimeoutSeconds=3600,
                      userOptions={'mainTask': 'team_raid'}, notifyRaidSettlement=enabled)
    code, events = invoke(monkeypatch, message, daily_dependencies([]))
    assert code == 0 and events[-1]['type'] == 'daily_completed'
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
            runtime._notify_raid_settlement(record, payload)
    else:
        jpeg = cv2.imencode('.jpg', picture('victory', 'clear_time', 'back').bgr)[1]
        runtime._notify_raid_settlement(record, base64.b64encode(jpeg).decode('ascii'))
    assert not record._raid_settlement_scheduled and not runtime._notification_tasks


@pytest.mark.parametrize('failure', [False, True])
def test_qq_sends_one_group_image_and_preserves_terminal_text(monkeypatch, tmp_path, caplog, failure):
    async def scenario():
        record = record_with_ttl()
        record.user_options.update(mainTask='team_raid', teamRaidMode='ten_tails')
        jpeg = cv2.imencode('.jpg', picture('victory', 'clear_time', 'back').bgr)[1]
        encoded = base64.b64encode(jpeg).decode('ascii')
        event = emit({'type': 'raid_settlement', 'jpeg': encoded})
        plan = [emit(QR), emit(LOGGED_IN), event, event, emit(COMPLETED)]
        runtime, storage, queue, pool = make_runtime(tmp_path, monkeypatch, record, plan)
        enable_notifications(runtime, queue)

        class Transport(QQTransport):
            def __call__(self, request, *, timeout):
                if failure and request.full_url.endswith('/files'):
                    self.requests.append((request, timeout))
                    raise OSError('private delivery detail')
                return super().__call__(request, timeout=timeout)

        transport = Transport(token_response(), *[{'id': 'sent'}] * 3)
        _, runtime._qq_notifier = make_notifier(monkeypatch, transport)
        try:
            await asyncio.wait_for(runtime._process_record(record), 5)
            await drain_notifications(runtime)
            assert record.daily_status == 'completed' and pool.closed == [record.id]
            assert storage.put_ids == [record.id]
            upload, = [r for r, _ in transport.requests if r.full_url.endswith('/files')]
            assert upload.full_url == f'https://api.bot.qq.com/v2/groups/{GROUP}/files'
            assert upload.get_header('Authorization') == f'QQBot {TOKEN}'
            assert request_json(upload) == dict(file_type=1, file_name='team-raid.jpg',
                                                file_data=encoded, srv_send_msg=True)
            texts = [request_json(r)['content'] for r, _ in transport.requests if r.full_url.endswith('/messages')]
            assert len(texts) == 2 and '十尾人柱力' in texts[-1]
            assert ('QQ raid settlement failed' in caplog.text) is failure
            assert 'private delivery detail' not in caplog.text and encoded[:48] not in caplog.text
        finally:
            await runtime.stop()
    asyncio.run(scenario())
