"""实战截取的最小文字区域。未保存完整账号画面。"""
import json
from contextlib import contextmanager
from pathlib import Path

import cv2
import numpy as np
import pytest

from naruto_daily.common.recognition import ImageRecognition
from naruto_daily.common.visual import NonRetryableVisualError, VisualError
from naruto_daily.config import load_settings
from naruto_daily.secret_realm import handler
from naruto_daily.secret_realm.hud import dialog_visible, local_ticket_count, zero_tickets_visible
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


@pytest.mark.parametrize('solo', [True, False])
@pytest.mark.parametrize('resume', [True, False])
def test_once_replays_room_to_reward_and_back_without_a_second_deploy(monkeypatch, solo, resume):
    """只替换设备和读券服务。房间一直有券，首胜确认回房后必须停。"""
    room, battle, cards, reward = [
        (FIX / f'secret_{name}.png').read_bytes()
        for name in ('reward_room', 'flame_battle', 'result', 'reward_overlay')
    ]
    if solo:
        screen = cv2.imdecode(np.frombuffer(cards, np.uint8), cv2.IMREAD_GRAYSCALE)
        screen[813:869, 301:775] = 0
        with np.load(FIX / 'secret_settlements.npz') as parts:
            screen[659:715, 301:775] = parts['solo']
        cards = encode(screen)

    class Replay:
        page = room
        reads = 0
        taps = []
        battle_frames = iter([battle, cards])
        loading = False
        settling = False

        @contextmanager
        def secret_room_capture(self, verify):
            if self.page == cards:
                assert not self.loading and self.reads == 2
                assert verify(cards) and verify(reward)
                assert not verify(room) and not verify(battle)
                self.settling = True
                try:
                    yield
                finally:
                    self.settling = False
                return
            assert self.reads == 1 and verify(room)
            assert not verify((FIX / 'secret_leave_team_dialog.png').read_bytes())
            self.loading = True
            try:
                yield
            finally:
                self.loading = False

        def screenshot(self):
            return self.page

        def battle_screenshot(self):
            assert not self.loading
            self.page = next(self.battle_frames)
            return self.page

        def tap(self, x, y):
            assert self.loading == (self.page == room)
            assert self.settling == (self.page in (cards, reward))
            self.taps.append((x, y))
            self.page = {(1787, 921): battle, (209, 1010): reward, (960, 900): room}[x, y]

        def complete_json(self, png, *args, **kwargs):
            assert png == room and self.reads < 2
            self.reads += 1
            return {'page': 'room', 'tickets': 34}

    replay = Replay()
    monkeypatch.setattr(handler, 'MultimodalClient', lambda *a, **kw: replay)
    completed = handler.handle_secret_realm(replay, action(), asset_root=ROOT, sleep=lambda _: None,
                                            secret_realm_once=True, resume_room=resume)
    assert completed == 1 and replay.reads == 2 and replay.page == room
    assert not replay.loading and not replay.settling
    assert replay.taps == [(1787, 921), (209, 1010), (960, 900)]


@pytest.mark.parametrize('realm, signals, response', [
    ('烈炎秘境', {}, ('swipe', 192, 690, 1020)),
    ('罡体秘境', {}, ('swipe', 192, 960, 1070)),
    ('阴阳秘境', {}, ('swipe', 327, 960, 1400)),
    ('毒风秘境', {}, ('swipe', 327, 690, 730)),
    ('落岩秘境', {}, ('swipe', 327, 960, 240)),
    ('雷霆秘境', {'cue': 'needle'}, ('swipe', 327, 960, 485)),
    ('水牢秘境', {'trapped': True, 'substitute': True}, ('tap', 1302, 965)),
])
def test_solo_task_uses_confirmed_map_before_input_and_returns_after_reward(
        monkeypatch, realm, signals, response):
    """真实执行任务、读图名和结算。只给战斗提供固定站位与机制，核对设备最终收到的指令。"""
    from functools import partial

    from naruto_daily.runner import ActionRunner
    from naruto_daily.secret_realm import combat
    from naruto_daily.secret_realm.vision import Scene
    from test_secret_combat import battle_frame

    room, cards, reward = [
        (FIX / f'secret_{name}.png').read_bytes()
        for name in ('reward_room', 'result', 'reward_overlay')
    ]
    fight = battle_frame(realm)
    events = []

    class Replay:
        page = room
        elapsed = 0
        frames = 0

        def screenshot(self):
            return self.page

        def battle_screenshot(self):
            self.frames += 1
            assert self.frames < 10
            self.elapsed += .55
            return self.page

        def tap(self, x, y):
            events.append(('tap', x, y))
            if self.page == fight:
                self.page = cards
            else:
                self.page = {room: fight, cards: reward, reward: room}[self.page]

        def swipe(self, start_x, start_y, x, y, ms):
            assert self.page == fight and (start_x, start_y) == (327, 825)
            events.append(('swipe', x, y, ms))
            self.page = cards

        def complete_json(self, frame, *args, **kwargs):
            assert frame == room
            return {'page': 'room', 'tickets': 5}

    def observe(screen, gray, name):
        assert name == realm and device.frames >= 2
        return Scene(player=(270, 338), hp=100, **signals)

    device = Replay()
    monkeypatch.setattr(handler, 'MultimodalClient', lambda *a, **kw: device)
    monkeypatch.setattr(handler, 'run_battle', partial(combat.run_battle, clock=lambda: device.elapsed))
    monkeypatch.setattr(combat, 'observe', observe)
    runner = ActionRunner(device, asset_root=ROOT, sleep=lambda _: None,
                          user_options={'secretRealmMode': 'once'}, resume_secret_room=True)
    runner.run([action()])
    assert events == [('tap', 1787, 921), response, ('tap', 209, 1010), ('tap', 960, 900)]
    assert device.page == room


def test_native_result_capture_verifies_the_outcome_and_does_not_authorize_unknown_pages():
    checked = []

    class Replay:
        @contextmanager
        def secret_room_capture(self, verify):
            checked.append(verify)
            yield

    images = ImageRecognition(Replay(), asset_root=ROOT)
    config = action()
    for target in (None, '秘境更换忍者页', handler.DEFEAT, handler.VICTORY, config['reward_overlay']['name']):
        with handler._result_capture(images, config, target):
            pass
    failure, victory, reward = checked
    failed = (FIX / 'secret_poison_unreleased_failure.png').read_bytes()
    cards = (FIX / 'secret_result.png').read_bytes()
    award = (FIX / 'secret_reward_overlay.png').read_bytes()
    assert failure(failed) and not failure(cards) and not failure(award)
    assert victory(cards) and victory(award) and not victory(failed)
    assert reward(award) and not reward(cards)
    for page in ('secret_leave_team_dialog.png', 'secret_flame_battle.png', 'secret_reward_room.png'):
        assert not any(verify((FIX / page).read_bytes()) for verify in checked)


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


def ticket_room(count):
    room = zero_room()
    with np.load(FIX / 'secret_settlements.npz') as parts:
        row = parts['ticket_rows'][(1, 4, 5, 9, 10, 12, 17).index(count)]
    room[942:1014, 470:832] = cv2.resize(row, (362, 72), interpolation=cv2.INTER_NEAREST)
    return room


@pytest.mark.parametrize('count', [1, 4, 5, 9, 10, 12, 17])
def test_recognized_positive_needs_no_model(count):
    room = encode(ticket_room(count))

    class Device:
        def screenshot(self):
            return room

    images = ImageRecognition(Device(), asset_root=ROOT, sleep=lambda _: None)
    state = handler.wait_for_tickets(images, None, action())
    assert state.tickets == count
    assert handler.confirm_deploy(images, None, action(), state) == state


def test_partial_digits_or_unseen_count_cannot_authorize_a_local_read():
    assert local_ticket_count((FIX / 'secret_reward_room.png').read_bytes()) is None  # 34 张
    room = ticket_room(17)
    room[956:980, 784:792] = 210
    assert local_ticket_count(encode(room)) is None
    room = ticket_room(1)
    room[942:1014, 470:740] = 0
    assert local_ticket_count(encode(room)) is None


def test_changed_positive_after_two_matches_blocks_deploy():
    frames = iter(encode(ticket_room(n)) for n in (5, 5, 4))

    class Device:
        def screenshot(self):
            return next(frames)

    images = ImageRecognition(Device(), asset_root=ROOT, sleep=lambda _: None)
    state = handler.wait_for_tickets(images, None, action())
    with pytest.raises(NonRetryableVisualError, match='数量已变化'):
        handler.confirm_deploy(images, None, action(), state)


@pytest.mark.parametrize('frame', ['leave_team_dialog', 'deploy_warning', 'flame_battle', 'no_label', 'no_button'])
def test_resume_requires_unobstructed_room_with_both_label_and_button(frame, monkeypatch):
    if frame in ('no_label', 'no_button'):
        img = zero_room()
        if frame == 'no_label':
            img[942:1014, 470:740] = 0
        else:
            img[770:, 1600:] = 0
        screen = encode(img)
    else:
        screen = (FIX / f'secret_{frame}.png').read_bytes()

    class Device:
        def screenshot(self):
            return screen

    monkeypatch.setattr(handler, 'MultimodalClient', lambda *a, **kw: pytest.fail('不应请求读券'))
    with pytest.raises(NonRetryableVisualError, match='未确认当前秘境房间'):
        handler.handle_secret_realm(Device(), action(), asset_root=ROOT, resume_room=True)


def test_resume_room_at_zero_does_not_navigate_or_deploy(monkeypatch, caplog):
    room = encode(zero_room())

    class Device:
        def screenshot(self):
            return room

    monkeypatch.setattr(handler, '_enter_room', lambda *a, **kw: pytest.fail('不应建房'))
    monkeypatch.setattr(handler, 'MultimodalClient', lambda *a, **kw: None)
    caplog.set_level('INFO', logger='naruto_daily')
    assert handler.handle_secret_realm(Device(), action(), asset_root=ROOT, resume_room=True) == 0
    assert '本次未出战' in caplog.text
    assert '回主城后重新进入核对' in caplog.text


def test_confirmed_zero_needs_no_model_and_overrules_an_old_positive(monkeypatch):
    room = encode(zero_room())
    assert zero_tickets_visible(room) is True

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
        assert zero_tickets_visible(encode(room)) is False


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
