"""实战截取的最小文字区域。未保存完整账号画面。"""
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from naruto_daily.common.recognition import ImageRecognition
from naruto_daily.common.visual import NonRetryableVisualError, VisualError
from naruto_daily.config import load_settings
from naruto_daily.secret_realm import handler
from naruto_daily.secret_realm.hud import dialog_visible, zero_tickets_visible
from naruto_daily.secret_realm.recognition import RoomState, room_button
from naruto_daily.secret_realm.result_fallback import _same_foreground

ROOT = Path(__file__).parents[1]
FIX = ROOT / 'tests/fixtures'


def action(path=ROOT / 'config.example.json'):
    return next(a for a in load_settings(path).tasks['secret_realm'] if a['type'] == 'handle_secret_realm')


def encode(img):
    return cv2.imencode('.png', img)[1].tobytes()


@pytest.mark.parametrize('name, y', [('solo', 659), ('pair', 813)])
@pytest.mark.parametrize('legacy', [True, False])
def test_card_marker_in_both_layouts(tmp_path, name, y, legacy):
    path = ROOT / 'config.example.json'
    if legacy:
        payload = json.loads(path.read_text(encoding='utf8'))
        cfg = next(a for a in payload['tasks']['secret_realm'] if a['type'] == 'handle_secret_realm')
        marker = cfg['result_marker']
        cfg['battle']['end_targets'][cfg['battle']['end_targets'].index(marker)]['top'] = 790
        marker['top'] = 790
        path = tmp_path / 'config.json'
        path.write_text(json.dumps(payload), encoding='utf8')
    cfg = action(path)
    screen = np.zeros((1080, 1920), np.uint8)
    with np.load(FIX / 'secret_settlements.npz') as parts:
        screen[y:y+56, 301:775] = parts[name]
    marker = cfg['result_marker']
    assert marker in cfg['battle']['end_targets']
    assert ImageRecognition(None, asset_root=ROOT).match(encode(screen), marker)[0] is not None


@pytest.mark.parametrize('name', ['deploy_warning', 'leave_team_dialog', 'exit_dialog', 'pause_menu'])
def test_dialog_blocks_background_elements(name):
    png = (FIX / f'secret_{name}.png').read_bytes()
    assert dialog_visible(png)
    images = ImageRecognition(None, lambda *_: pytest.fail('不能使用遮挡后的按钮'))
    assert room_button(images, png, action()) is None


@pytest.mark.parametrize('name', ['reward_room', 'ninja_room', 'result', 'flame_battle', 'reward_overlay'])
def test_other_pages_do_not_match_dialog(name):
    assert not dialog_visible((FIX / f'secret_{name}.png').read_bytes())


def zero_room():
    sample = (FIX / 'secret_reward_room.png').read_bytes()
    room = cv2.imdecode(np.frombuffer(sample, np.uint8), cv2.IMREAD_GRAYSCALE)
    with np.load(FIX / 'secret_settlements.npz') as parts:
        room[942:1014, 470:832] = cv2.resize(parts['zero_tickets'], (362, 72), interpolation=cv2.INTER_NEAREST)
    return room


def test_confirmed_zero_needs_no_model_and_overrules_an_old_positive(monkeypatch):
    room = encode(zero_room())
    assert zero_tickets_visible(room)

    class Device:
        def screenshot(self):
            return room

    images = ImageRecognition(Device(), asset_root=ROOT, sleep=lambda _: None)
    state = handler.wait_for_tickets(images, None, action())
    assert state.tickets == 0
    old = RoomState(1, state.deploy_center)
    monkeypatch.setattr(handler, 'wait_for_tickets', lambda *args: old)
    assert handler.confirm_deploy(images, None, action(), old).tickets == 0


def test_expiry_count_and_other_room_numbers_cannot_authorize_zero():
    for name in ('ninja_room', 'reward_room', 'deploy_warning'):
        assert not zero_tickets_visible((FIX / f'secret_{name}.png').read_bytes())
    for y, x in ((485, 379), (481, 391)):
        room = zero_room()
        room[y*2:y*2+5, x*2:x*2+5] = 180
        assert not zero_tickets_visible(encode(room))


def test_model_response_during_dialog_does_not_authorize_deploy(monkeypatch):
    class Device:
        def screenshot(self):
            return (FIX / 'secret_leave_team_dialog.png').read_bytes()

    state = RoomState(8, (1700, 930))
    monkeypatch.setattr(handler, 'wait_for_tickets', lambda *args: state)
    images = ImageRecognition(Device(), asset_root=ROOT, sleep=lambda _: None)
    assert images.match(Device().screenshot(), action()['deploy_button'])[0] is not None
    with pytest.raises(NonRetryableVisualError, match='弹窗'):
        handler.confirm_deploy(images, None, action(), state)


def test_deploy_uses_two_consistent_reads_and_latest_coordinates(monkeypatch):
    class Device:
        def screenshot(self):
            return b'fresh'

    counts = iter([7, 9, 9])
    monkeypatch.setattr(handler, 'wait_for_tickets', lambda *args: RoomState(next(counts), (1701, 940)))
    images = ImageRecognition(Device(), lambda png, *_: ((1770, 932), 1), sleep=lambda _: None)
    assert handler.confirm_deploy(images, None, action(), RoomState(8, (1750, 941))) == RoomState(9, (1770, 932))


def test_continually_changing_ticket_count_never_authorizes_deploy(monkeypatch):
    counts = iter([7, 9, 8])
    monkeypatch.setattr(handler, 'wait_for_tickets', lambda *args: RoomState(next(counts), (1701, 940)))
    with pytest.raises(NonRetryableVisualError, match='不一致'):
        handler.confirm_deploy(ImageRecognition(None, sleep=lambda _: None), None, action(), RoomState(8, (1, 1)))


def test_dialog_preempts_both_room_and_result_and_never_clicks():
    class Device:
        def screenshot(self):
            return (FIX / 'secret_leave_team_dialog.png').read_bytes()

    config = dict(action(), timeout_seconds=2)
    device = Device()
    images = ImageRecognition(device, asset_root=ROOT, sleep=lambda _: None)
    with pytest.raises(VisualError, match='结算返回房间超时'):
        handler.finish_secret_result(device, images, config, result_confirmed=True)
    with pytest.raises(VisualError, match='创建房间超时'):
        handler._enter_room(device, images, config)


def test_same_foreground_tolerates_countdown_but_not_replaced_overlay():
    png = (FIX / 'secret_result.png').read_bytes()
    other = (FIX / 'secret_leave_team_dialog.png').read_bytes()
    screen = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE)
    screen[170:200, 480:514] = 0
    assert _same_foreground(png, encode(screen))
    assert not _same_foreground(png, other)
    assert not _same_foreground(png, b'invalid')
    screen[840:978, 875:1055] = 255
    assert not _same_foreground(png, encode(screen))
