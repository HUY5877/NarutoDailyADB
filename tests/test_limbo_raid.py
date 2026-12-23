"""六人团本通用进本和领奖流程。用轮墓边狱的真实界面字样拼图，不连设备。"""
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from naruto_daily.common.adb_client import AdbClient
from naruto_daily.common.visual import VisualError
from naruto_team_raid import vision
from naruto_team_raid.limbo.raid import LimboBattle, LimboRaid
from naruto_team_raid.limbo.vision import BOSS_ROOM, CAMP, LimboFrame, center
from naruto_team_raid.vision import Frame
from test_limbo import ring, stamp
from test_ten_tails import Device, hall, member, menu, picture


def screen(*names, cross=None):
    return LimboFrame(picture(*names, cross=cross).bgr)


def selected(*names):
    return screen('menu', 'back', 'limbo_selected', 'limbo_story', 'challenge', 'tickets',
                  *names, cross=(1345, 46))


def lobby():
    return screen('limbo_title', 'queue_button', 'back')


def mission(*rows):
    frame = screen('mission', 'limbo_mission')
    for row in rows:
        stamp(frame, 'claim', (802, 292 + row * 133))
    return frame


def fight():
    f = screen('limbo_three', 'revive')
    stamp(f, 'map', (970, 120))
    ring(f, *center(BOSS_ROOM))
    f.bgr[632:689, 1260:1310] = (10, 180, 235)
    return f


def raid(*frames):
    device = Device(*frames)
    obj = LimboRaid(device, lambda: device.time, device.sleep)
    obj.frame = device.frame
    return obj


def test_ticket_dialog_and_missions_require_correct_dungeon():
    assert selected('two').page == 'limbo'
    assert Frame(selected('one').bgr).page == 'menu'
    assert LimboFrame(menu('two').bgr).page == 'menu'
    for names in [('question', 'cost', 'confirm', 'cancel'), ('mission', 'ten'),
                  ('title', 'queue_button', 'back')]:
        assert screen(*names).page is None
    for names in [('limbo_question', 'cost', 'confirm', 'cancel'),
                  ('mission', 'limbo_mission'), ('limbo_title', 'queue_button', 'back')]:
        assert picture(*names).page is None
    assert not screen('victory', 'clear_time', 'back').victory
    assert not picture('limbo_result', 'clear_time', 'back').victory
    r = raid()
    with pytest.raises(VisualError, match='未确认选中'):
        r.enter(menu('one'), practice=False)
    assert not r.client.taps


def test_practice_resumes_an_existing_battle_without_matching_or_confirming_again():
    ready = screen('limbo_one', 'revive', 'guide', 'members')
    stamp(ready, 'map', (970, 120))
    ring(ready, 1012, 256)
    victory = screen('limbo_result', 'clear_time', 'back')
    r = raid(selected(), ready, ready, fight(), fight(), victory, victory, hall(), screen('ninja'))
    assert r.run(180, practice=True) == 'cleared'
    assert r.client.skills > 0
    assert r.client.taps == [(1693, 900), (173, 1021), (1857, 51)]


def test_resume_needs_consecutive_battle_frames_and_never_bypasses_a_cost_prompt():
    r = raid(selected(), fight(), screen('limbo_question', 'cost', 'confirm', 'cancel'),
             selected(), hall(), screen('ninja'))
    assert r.run(180, practice=True) == 'skipped'
    assert (1133, 680) in r.client.taps and (780, 680) not in r.client.taps
    assert r.client.skills == 0


def test_paid_raid_handles_late_panel_and_collects_just_once():
    victory = screen('limbo_result', 'clear_time', 'back')
    attack = fight()
    pending = mission(0, 1, 2)
    r = raid(
        LimboFrame(menu().bgr), selected('one'), screen('limbo_question', 'cost', 'confirm', 'cancel'),
        lobby(), lobby(), mission(), mission(), lobby(), member(), screen('skip'), attack, attack, victory, victory,
        hall(), selected('active'), lobby(), pending, pending, screen('claim_dialog', 'collect'),
        screen('completed'), hall(), screen('ninja'),
    )
    assert r.run(180, practice=False, max_retries=0) == 'cleared'
    assert r.client.skills > 0 and not r.client.connected
    assert r.client.taps.count((780, 680)) == 2  # 一张券，一次一键领取
    assert r.client.taps.count((1513, 580)) == 1
    assert r.client.taps.count((1289, 885)) == 2
    assert r.client.taps.count((1121, 419)) == 1
    assert r.client.taps[-1] == (1857, 51)


@pytest.mark.parametrize('reopen', [False, True])
def test_pending_final_reward_skips_queue_and_ticket_even_with_zero_left(reopen):
    opening = [selected('active')] if reopen else []
    r = raid(*opening, mission(2), screen('completed'), hall(), screen('ninja'))
    assert r.run(60, practice=False) == 'claimed'
    assert (780, 680) not in r.client.taps
    assert (1289, 885) not in r.client.taps
    assert r.client.taps[1 if reopen else 0] == (1121, 773)


def test_unchanged_mission_never_repeats_a_claim_or_reports_success():
    pending = mission(2)
    r = raid(*([pending] * 46))
    with pytest.raises(VisualError, match='未确认挑战任务奖励'):
        r.collect(pending)
    assert r.client.taps == [(1121, 773)] and r.client.time < 20


def test_partial_rewards_do_not_replace_final_stage_or_consume_ticket():
    r = raid(mission(0, 1))
    with pytest.raises(VisualError, match='当前任务未完成'):
        r.run(60, practice=False)
    assert not r.client.taps


@pytest.mark.parametrize('prompt', [('limbo_question', 'cost'), ('no_reward',)])
def test_no_second_challenge_after_victory(prompt):
    r = raid(screen('confirm', 'cancel', *prompt), selected('one'), hall(), screen('ninja'))
    with pytest.raises(VisualError, match='二次挑战'):
        r.collect(selected('active'))
    assert r.client.taps == [(1693, 900), (1133, 680), (167, 1021), (1857, 51)]


def test_practice_refuses_ticket_and_retry_requires_active_challenge():
    r = raid(selected('one'), screen('confirm', 'cancel', 'limbo_question', 'cost'),
             selected('one'), hall(), screen('ninja'))
    assert r.run(60, practice=True) == 'skipped'
    assert (780, 680) not in r.client.taps
    r = raid(hall(), screen('ninja'))
    with pytest.raises(VisualError, match='仍在挑战中'):
        r.enter(selected('one'), practice=False, retry=True)
    assert (1693, 900) not in r.client.taps


def test_limbo_reader_preserves_dungeon_during_independent_confirmation(monkeypatch):
    native = SimpleNamespace(failed=False, was_black=False)
    client = AdbClient(Path('adb.exe'))
    r = LimboRaid(client, lambda: 0, lambda _: None)
    calls = []

    def capture(client, reader=None):
        calls.append(reader)
        return mission(0, 1, 2) if reader else selected('active')

    monkeypatch.setattr(LimboFrame, 'capture', staticmethod(capture))
    monkeypatch.setattr(vision, 'open_frames', lambda adb, serial: nullcontext(native))
    with vision.live_frames(r):
        assert r.frame().page == 'limbo'
    assert calls == [native, None] and r._read_frame is None


@pytest.mark.parametrize('header, tile', [('limbo_two', (0, 1)), ('limbo_three', CAMP)])
def test_spawn_without_guide_and_members_still_walks_right(header, tile):
    f = screen(header, 'revive')
    stamp(f, 'map', (970, 120))
    ring(f, *center(tile))
    r = raid(*([f] * 6), screen('limbo_result', 'clear_time', 'back'))
    assert LimboBattle(r).run().victory
    assert r.client.moves and r.client.moves[0][2] > 328
    assert not r.client.skills and not r.client.taps


def delayed_raid(hidden, *frames):
    r = raid(*frames)

    def read():
        frame = r.client.frame()
        if frame is hidden:
            r.client.sleep(29)
        return frame

    r.frame = read
    return r


def no_map():
    f = screen(cross=(1393, 38))
    f.bgr[632:689, 1260:1310] = (10, 180, 235)
    return f


@pytest.mark.parametrize('back_in_fight', [False, True])
def test_long_final_scene_waits_for_map_or_settlement_without_blind_attacks(back_in_fight):
    f = no_map()
    end = screen('limbo_result', 'clear_time', 'back')
    resume = [fight()] if back_in_fight else []
    r = delayed_raid(f, fight(), *([f] * 4), *resume, end)
    assert LimboBattle(r).run() is end
    assert r.client.time > 90
    assert bool(r.client.skills) == back_in_fight
    assert not r.client.taps and not r.client.moves


def test_hidden_map_cannot_delay_leaving_after_confirmed_disband():
    f = no_map()
    r = delayed_raid(f, fight(), *([f] * 4), *([hall()] * 10))
    assert LimboBattle(r).run().page == 'hall'
    assert not r.client.skills and not r.client.taps and not r.client.moves


@pytest.mark.parametrize('initial,hidden,limit', [
    ([], no_map(), 90), ([fight()], screen(), 90), ([fight()], no_map(), 690),
])
def test_waiting_for_final_map_has_fixed_bound(initial, hidden, limit):
    r = delayed_raid(hidden, *initial, *([hidden] * 28))
    with pytest.raises(VisualError, match='未确认通关'):
        LimboBattle(r).run()
    assert limit - 30 <= r.client.time < limit + 30
    assert not r.client.skills and not r.client.taps and not r.client.moves


def test_rank_confirms_obscured_hall_but_is_not_a_tap_target():
    f = screen('hall_gear', 'hall_rank', cross=(1393, 38))
    assert f.page == 'hall' and f.hall is None
    assert screen('hall_rank', cross=(1393, 38)).page is None
    assert screen('hall_gear', 'hall_rank').page is None
    assert screen('hall_rank', 'hall_gear', 'match_success', cross=(1393, 38)).page is None
