"""新申请误入上次的战场时，不在旧战场匹配、走位或代打。"""
import logging

import pytest

from naruto_daily.login_service.log_events import ProtocolLogHandler
from naruto_team_raid.limbo.raid import LimboRaid
from naruto_team_raid.messages import EXISTING_RAID_MESSAGE
from naruto_team_raid.raid import _existing_battle
from naruto_team_raid.shinobi_war.raid import WarRaid
from naruto_team_raid.tailed_beasts.raid import BeastRaid
from naruto_team_raid.ten_tails.raid import Raid
from test_limbo import stamp
from test_limbo_raid import fight as limbo_battle
from test_limbo_raid import selected as limbo_menu
from test_squad_practice import named_home, selected as squad_menu
from test_ten_tails import Device, combat, dialog, hall, home_screen, menu, picture, with_reconnect_prompt


def squad_battle():
    f = picture('squad_pause', 'squad_clock')
    f.bgr[632:689, 1260:1310] = (10, 180, 235)
    return f


def squad_map():
    return picture('squad_stats', 'squad_switch', 'squad_column', 'phase_time', 'phase_1')


def old_room():
    f = limbo_battle()
    # 轮墓测试用的“地图”字样是补在二值图上的，转成其他副本读到的原始画面。
    f.bgr[100:160, 945:1070] = f.mask[100:160, 945:1070, None] * 255
    return f


@pytest.mark.parametrize('cls', [WarRaid, BeastRaid, Raid, LimboRaid])
@pytest.mark.parametrize('source', [squad_map, squad_battle, lambda: combat(2, (1, 0)), old_room])
def test_new_raid_stops_at_the_entrance_before_acting_on_any_old_battle(cls, source, caplog):
    frame = cls.frame_type(source().bgr)
    dev = Device(hall(), named_home(), named_home(), named_home(), picture(), frame, frame)
    options = {'difficulty': '修罗'} if cls in (WarRaid, BeastRaid) else {}
    r = cls(dev, lambda: dev.time, dev.sleep, **options)
    r.frame = dev.frame
    r.member = r.home_member(named_home())
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        assert r.run(360, practice=False) == 'skipped'
    assert dev.taps == [(1857, 51), (1845, 537), (1132, 657)]
    assert not dev.moves and not dev.skills and not dev.connected
    assert dev.time < 12
    record, = [e for e in caplog.records if e.getMessage() == EXISTING_RAID_MESSAGE]
    events = []
    ProtocolLogHandler(events.append).emit(record)
    assert events[0]['raidAlreadyRunning'] is True
    assert (events[0]['actionIndex'], events[0]['actionTotal']) == (0, r.final_step)


@pytest.mark.parametrize('start', ['initial', 'entered', 'loading'])
def test_old_battle_can_also_open_directly_or_after_a_slow_load(start):
    old = squad_battle()
    initial = {'initial': [], 'entered': [menu('active')], 'loading': [home_screen()] + [picture()] * 34}
    dev = Device(*initial[start], old, old)
    assert dev.raid().run(180, practice=False) == 'skipped'
    assert len(dev.taps) == {'initial': 0, 'entered': 1, 'loading': 2}[start]
    assert not dev.moves and not dev.skills


@pytest.mark.parametrize('cls', [WarRaid, BeastRaid, Raid, LimboRaid])
@pytest.mark.parametrize('ticket', ['zero_ticket', 'one'])
def test_normal_selection_then_challenge_can_reenter_an_old_raid_even_when_out_of_tickets(cls, ticket, caplog):
    # 实机重登后仍能看到选关页及 0 券。只有点「挑战」后才直接回到 140 级旧地图。
    options = {}
    if cls in (WarRaid, BeastRaid):
        chosen = squad_menu(cls, '修罗', ticket)
        options['difficulty'] = '修罗'
    else:
        chosen = limbo_menu(ticket) if cls is LimboRaid else menu(ticket)
    assert chosen.ticket_count == int(ticket == 'one')
    assert not chosen.challenge_active
    old = cls.frame_type(squad_map().bgr)
    dev = Device(chosen, *([picture()] * 34), old, old)
    raid = cls(dev, lambda: dev.time, dev.sleep, **options)
    raid.frame = dev.frame
    raid.member = object()
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        assert raid.run(360, practice=False) == 'skipped'
    assert EXISTING_RAID_MESSAGE in caplog.text
    assert dev.taps == [(1693, 900)]
    assert not dev.moves and not dev.skills and not dev.connected


@pytest.mark.parametrize('prompt', [('question', 'cost'), ('no_reward',)])
def test_zero_tickets_never_confirms_a_fresh_challenge(prompt, caplog):
    chosen = menu('zero_ticket')
    dev = Device(chosen, dialog(*prompt), chosen, hall(), home_screen())
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        assert dev.raid().run(360, practice=False) == 'skipped'
    assert dev.taps == [(1693, 900), (1133, 680), (167, 1021), (1857, 51)]
    assert EXISTING_RAID_MESSAGE not in caplog.text
    assert not dev.moves and not dev.skills and not dev.connected


def other_raid_notice(*parts):
    notice = picture(*parts)
    stamp(notice, 'battle_notice_ok')
    return notice


@pytest.mark.parametrize('count', ['zero_ticket', 'one', 'active'])
def test_cross_raid_notice_stops_before_pressing_the_return_button(count, caplog):
    f = other_raid_notice('existing_raid', 'raid_return')
    assert f.existing_raid_prompt
    dev = Device(menu(count), picture(), f)
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        assert dev.raid().run(360, practice=False) == 'skipped'
    assert dev.taps == [(1693, 900)]
    assert not dev.moves and not dev.skills
    assert [r.getMessage() for r in caplog.records if getattr(r, 'raid_already_running', False)] == [
        EXISTING_RAID_MESSAGE]


def test_other_popups_and_missing_return_text_do_not_indicate_an_old_raid():
    for f in (other_raid_notice('existing_raid'), other_raid_notice('raid_return'),
              other_raid_notice('mask_reset'), other_raid_notice('battle_notice'),
              picture('existing_raid', 'raid_return'), dialog('existing_raid', 'raid_return'),
              with_reconnect_prompt(squad_battle())):
        assert not f.existing_raid_prompt


def test_a_single_flash_a_prompt_or_a_menu_does_not_end_a_normal_request(caplog):
    old = squad_battle()
    for frame in (with_reconnect_prompt(squad_battle()), menu('active'), dialog('question', 'cost'),
                  picture('squad_pause', 'squad_clock'), picture('map', 'first', 'revive')):
        assert not _existing_battle(frame)
    dev = Device(home_screen(), old, picture(), old, menu('one'), dialog('no_reward'),
                 menu('one'), hall(), home_screen())
    with caplog.at_level(logging.INFO, logger='naruto_daily'):
        assert dev.raid().run(180, practice=False) == 'skipped'
    assert (1693, 900) in dev.taps and (1133, 680) in dev.taps
    assert EXISTING_RAID_MESSAGE not in caplog.text
