"""团本阶段、玩法频道和单局去重。所有点击均以本地回调替代。"""
import numpy as np
import pytest

from naruto_team_raid.gameplay import map_phase, phase_finished
from naruto_team_raid.vision import ORIGINS, Frame, markers
from raid_chat_checks import StageMessages, gameplay_selected, ready_to_send


def stamp(frame, name, dx=0, dy=0):
    x, y = ORIGINS[name]
    x += dx
    y += dy
    mark = markers()[name]
    h, w = mark.shape
    frame.mask[y:y+h, x:x+w] = mark


def blank():
    return Frame(np.zeros((810, 1440, 3), dtype=np.uint8))


def panel(*, selected=True, typed=True, tab_dy=0):
    frame = blank()
    stamp(frame, 'gameplay_tab', dy=tab_dy)
    stamp(frame, 'send_message')
    if selected:
        frame.hsv[424+tab_dy:482+tab_dy, 26:125] = (22, 207, 228)
    frame.hsv[733:778, 144:436, 2] = 224
    if typed:
        frame.hsv[749:761, 149:195, 2] = 29
    return frame


@pytest.mark.parametrize('phase', range(1, 5))
@pytest.mark.parametrize('dx', [0, -9])
def test_stage_number_requires_map_clock(phase, dx):
    frame = blank()
    stamp(frame, f'phase_{phase}', dx)
    assert map_phase(frame) is None
    stamp(frame, 'phase_time', dx)
    assert map_phase(frame) == phase


def test_two_possible_phases_are_ignored():
    frame = blank()
    stamp(frame, 'phase_1', -26)
    stamp(frame, 'phase_2', 11)
    stamp(frame, 'phase_time')
    assert map_phase(frame) is None


def test_continue_requires_both_completed_prompt_and_button():
    frame = blank()
    stamp(frame, 'phase_ok')
    assert not phase_finished(frame)
    stamp(frame, 'phase_done')
    assert phase_finished(frame)
    stamp(frame, 'cancel')
    assert not phase_finished(frame)


@pytest.mark.parametrize('tab_dy', [-111, 0])
def test_unselected_tab_empty_field_and_blocked_panel(tab_dy):
    assert not gameplay_selected(panel(selected=False, tab_dy=tab_dy))
    assert not ready_to_send(panel(selected=False, tab_dy=tab_dy))
    assert not ready_to_send(panel(typed=False, tab_dy=tab_dy))
    frame = panel(tab_dy=tab_dy)
    assert ready_to_send(frame)
    frame.hsv[733:778, 144:436, 2] = 0
    assert not ready_to_send(frame)
    for name in ('cancel', 'confirm'):
        frame = panel(tab_dy=tab_dy)
        stamp(frame, name)
        assert not ready_to_send(frame)
    frame = panel(tab_dy=tab_dy)
    frame.mask[729:790, 792:910] = 0
    assert not ready_to_send(frame)


@pytest.mark.parametrize('tab_dy,other_dy', [(-111, 0), (0, -111)])
def test_gameplay_requires_highlight_on_the_same_tab(tab_dy, other_dy):
    frame = panel(selected=False, tab_dy=tab_dy)
    frame.hsv[424+other_dy:482+other_dy, 26:125] = (22, 207, 228)
    assert not gameplay_selected(frame)
    assert not ready_to_send(frame)


def test_gameplay_rejects_unknown_positions_and_ambiguous_tabs():
    assert not ready_to_send(panel(tab_dy=-222))
    frame = panel()
    stamp(frame, 'gameplay_tab', dy=-111)
    assert not ready_to_send(frame)


def test_reconnect_and_stage_changes_share_one_attempt(tmp_path):
    sent = []
    match = StageMessages(tmp_path)
    for phase in (1, 2, 3, 4):
        def send():
            assert match.attempted(phase)
            sent.append(phase)

        assert not match.send_once(phase, panel(typed=False), send)
        assert match.attempted(phase) == (phase > 1)
        assert match.send_once(phase, panel(tab_dy=-111), send) == (phase == 1)
        assert not StageMessages(tmp_path).send_once(phase, panel(), send)
    assert sent == [1]
    second = tmp_path / 'second'
    second.mkdir()
    assert StageMessages(second).send_once(1, panel(), lambda: sent.append(1))
    assert sent == [1, 1]


def test_late_first_opportunity_and_legacy_record(tmp_path):
    msg = StageMessages(tmp_path)
    assert not msg.send_once(1, panel(selected=False), pytest.fail)
    assert msg.send_once(2, panel(), lambda: None)
    assert not msg.send_once(3, panel(), pytest.fail)
    old = tmp_path / 'old'
    old.mkdir()
    (old / 'play-stage-2').touch()
    assert not StageMessages(old).send_once(1, panel(), pytest.fail)


def test_do_not_retry_if_tap_result_unknown(tmp_path):
    def lost_response():
        raise TimeoutError

    with pytest.raises(TimeoutError):
        StageMessages(tmp_path).send_once(1, panel(), lost_response)
    assert not StageMessages(tmp_path).send_once(1, panel(), lost_response)
    assert not StageMessages(tmp_path).send_once(2, panel(), lost_response)


def test_invalid_stage_never_produces_a_record(tmp_path):
    match_dir = tmp_path / 'run'
    match_dir.mkdir()
    messages = StageMessages(match_dir)
    for bad in (0, 5, True, 2.0, '', '..', None):
        assert not messages.send_once(bad, panel(), pytest.fail)
        assert not messages.attempted(bad)
    assert not list(match_dir.iterdir())
