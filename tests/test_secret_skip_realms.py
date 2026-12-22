"""所有曾经跳过的地图都进入战斗，券数变化只影响下一次出战。"""
import pytest

from test_secret_navigation import Scenario, execute


@pytest.mark.parametrize('realm', ['阴阳秘境', '毒风秘境', '落岩秘境', '溶岩秘境', '熔岩秘境', '岩秘境'])
def test_previous_skips_enter_combat_and_recheck_tickets_without_pause(monkeypatch, agent_server, realm):
    scenario = Scenario(realm=realm, reach_after=0)
    scenario.ticket_counts = iter([2, 2, 1, 1, 0])
    monkeypatch.setattr(scenario, 'agent_connection', lambda: agent_server.connection(scenario.agent_reply),
                        raising=False)
    assert execute(monkeypatch, scenario) == 2
    events = [event[0] for event in scenario.events if event[0] not in {'screenshot', 'navigation'}]
    assert events == ['tickets', 'tickets', 'deploy', 'classify', 'battle'] * 2 + ['tickets']
    assert len(scenario.nav_frames) == (2 if realm == '毒风秘境' else 0)
    assert scenario.state == 'room'
