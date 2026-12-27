"""Check per-user daily options across queue parsing and child dispatch."""

import asyncio
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from uuid import uuid4

import pytest

from naruto_daily.login_service.config import ServiceConfig
from naruto_daily.login_service.models import (
    HttpError, TaskRecord, TaskValidationError, parse_queue_task, parse_submission,
)
from naruto_daily.login_service.queue import RedisTaskQueue
from naruto_daily.login_service.runtime import LoginRuntime
from naruto_daily.login_service.user_options import parse_user_options


INVALID_OPTIONS = [
    None, [], "false", False, 0,
    {"equipmentStamina": None}, {"equipmentStamina": "false"},
    {"equipmentStamina": 0}, {"equipmentStamina": 1},
    {"equipmentStamina": []}, {"equipmentStamina": {}},
    {'secretRealmOnce': None}, {'secretRealmOnce': 'false'},
    {'secretRealmOnce': 0}, {'secretRealmOnce': 1},
    {'secretRealmOnce': []}, {'secretRealmOnce': {}},
    {'secretRealmMode': None}, {'secretRealmMode': True}, {'secretRealmMode': False},
    {'secretRealmMode': 0}, {'secretRealmMode': []}, {'secretRealmMode': {}},
    {'secretRealmMode': 'ONCE'}, {'secretRealmMode': ''}, {'secretRealmMode': 'other'},
    {'teamRaidMode': None}, {'teamRaidMode': True}, {'teamRaidMode': []},
    {'teamRaidMode': 'practice'}, {'teamRaidMode': 'all'},
    {'mainTask': 'team_raid', 'teamRaidMode': 'pain'},
    {'mainTask': 'team_raid', 'teamRaidMode': 'shinobi_war'},
    {'mainTask': 'team_raid', 'teamRaidMode': 'tailed_beasts'},
    *[{'mainTask': 'team_raid', 'teamRaidMode': 'shinobi_war', 'teamRaidRulesVersion': version}
      for version in (None, '2', 1, 2.0, True, 3, [], {})],
    {'mainTask': 'team_raid', 'teamRaidMode': 'limbo', 'teamRaidRulesVersion': 2},
    {'mainTask': 'team_raid', 'teamRaidRulesVersion': 2},
    {'mainTask': 'daily', 'teamRaidRulesVersion': 2},
    {'mainTask': 'team_raid', 'teamRaidMode': 'shinobi_war', 'practice': False},
    {'mainTask': 'team_raid', 'teamRaidMode': 'tailed_beasts', 'paid': True},
    {'mainTask': 'team_raid', 'teamRaidMode': 'limbo', 'teamRaidDifficulty': 'normal'},
    {'mainTask': 'team_raid', 'teamRaidDifficulty': 'normal'},
    {'mainTask': 'daily', 'teamRaidDifficulty': 'normal'},
    {'mainTask': 'arena_weekly', 'teamRaidMode': 'shinobi_war', 'teamRaidDifficulty': 'shura'},
    {'mainTask': 'team_raid', 'teamRaidMode': 'shinobi_war', 'teamRaidDifficulty': 'normal'},
    {'mainTask': 'team_raid', 'teamRaidMode': 'tailed_beasts', 'teamRaidDifficulty': 'normal'},
    {'teamRaidMode': 'ten_tails'}, {'mainTask': 'daily', 'teamRaidMode': 'ten_tails'},
    {'mainTask': 'arena_weekly', 'teamRaidMode': 'ten_tails'},
    *[{'mainTask': 'team_raid', 'teamRaidMode': mode} for mode in
      (None, True, 1, [], {}, 'skip', 'practice', 'all', 'other')],
    {'secretRealmMode': 'once', 'secretRealmOnce': False},
    {'secretRealmMode': 'all', 'secretRealmOnce': True},
    {'secretRealmMode': 'skip', 'secretRealmOnce': True},
    {'secretRealmMode': 'skip', 'secretRealmOnce': False},
    {"unknownOption": True}, {"equipmentStamina": False, "unknownOption": True},
]


def queue_body():
    now = datetime.now(timezone.utc)
    task_id = str(uuid4())
    return {
        "version": 1,
        "id": task_id,
        "createdAt": now.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "expiresAt": (now + timedelta(seconds=60)).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "objectKey": f"login/{task_id}/qr.png",
    }


def parse_http(body):
    return parse_submission(body | {"accessToken": "ab" * 32})


def parse_queue(body):
    return parse_queue_task(body, "login")


@pytest.mark.parametrize('parse', [parse_queue, parse_http])
@pytest.mark.parametrize('mode', ['shinobi_war', 'tailed_beasts'])
def test_shura_challenge_requires_current_rules_and_no_difficulty_switch(parse, mode):
    options = {'mainTask': 'team_raid', 'teamRaidMode': mode, 'teamRaidRulesVersion': 2}
    record = parse(queue_body() | {'userOptions': options})
    assert record.user_options['teamRaidMode'] == mode
    assert record.user_options['teamRaidRulesVersion'] == 2
    assert 'teamRaidDifficulty' not in record.user_options
    for field in ('practice', 'paid', 'teamRaidDifficulty'):
        with pytest.raises(HttpError):
            parse(queue_body() | {'userOptions': {**options, field: False}})


def test_user_options_defaults_are_independent():
    first = parse_user_options()
    second = parse_user_options({})
    assert first == second == {"equipmentStamina": True, 'secretRealmMode': 'all'}
    first["equipmentStamina"] = False
    assert second == parse_user_options() == {"equipmentStamina": True, 'secretRealmMode': 'all'}


@pytest.mark.parametrize("value", INVALID_OPTIONS)
def test_user_options_parser_rejects_invalid_values(value):
    with pytest.raises(ValueError):
        parse_user_options(value)


@pytest.mark.parametrize("parse", [parse_queue, parse_http])
@pytest.mark.parametrize("options", [{}, {"userOptions": {}}])
def test_legacy_tasks_default_to_equipment_stamina_enabled(parse, options):
    assert parse(queue_body() | options).user_options == {"equipmentStamina": True, 'secretRealmMode': 'all'}


@pytest.mark.parametrize("parse", [parse_queue, parse_http])
@pytest.mark.parametrize('extra', [{}, {'teamRaidMode': 'ten_tails'}])
def test_team_raid_is_a_separate_main_task(parse, extra):
    options = {'mainTask': 'team_raid', 'secretRealmMode': 'skip', **extra}
    record = parse(queue_body() | {'userOptions': options})
    assert record.user_options == {**options, 'equipmentStamina': True, 'teamRaidMode': 'ten_tails'}


@pytest.mark.parametrize("parse", [parse_queue, parse_http])
@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize('mode', ['once', 'all', 'skip'])
def test_explicit_options_are_preserved_without_sharing_input_or_records(parse, enabled, mode):
    supplied = {"equipmentStamina": enabled, 'secretRealmMode': mode}
    body = queue_body() | {"userOptions": supplied}
    first, second = parse(body), parse(body)
    assert first.user_options == second.user_options == supplied
    assert first.user_options is not supplied
    assert first.user_options is not second.user_options
    first.user_options["equipmentStamina"] = not enabled
    assert supplied == second.user_options == {"equipmentStamina": enabled, 'secretRealmMode': mode}


def test_task_record_defaults_do_not_share_mutable_options():
    body = queue_body()
    args = (body["id"], "", body["createdAt"], body["expiresAt"], 0)
    first, second = TaskRecord(*args), TaskRecord(*args)
    assert first.user_options == second.user_options == {"equipmentStamina": True, 'secretRealmMode': 'all'}
    first.user_options["equipmentStamina"] = False
    assert second.user_options == {"equipmentStamina": True, 'secretRealmMode': 'all'}


@pytest.mark.parametrize("value", INVALID_OPTIONS)
def test_queue_rejects_invalid_options_as_invalid_payload(value):
    with pytest.raises(TaskValidationError) as exc:
        parse_queue(queue_body() | {"userOptions": value})
    assert exc.value.status == 400
    assert exc.value.code == "invalid_task_payload"


@pytest.mark.parametrize("value", INVALID_OPTIONS)
def test_http_submission_rejects_invalid_options(value):
    with pytest.raises(HttpError) as exc:
        parse_http(queue_body() | {"userOptions": value})
    assert exc.value.status == 400


@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize('mode', ['once', 'all', 'skip'])
@pytest.mark.parametrize('raid', [
    {}, {'mainTask': 'team_raid', 'teamRaidMode': 'ten_tails'},
    {'mainTask': 'team_raid', 'teamRaidMode': 'limbo'},
    {'mainTask': 'team_raid', 'teamRaidMode': 'shinobi_war', 'teamRaidRulesVersion': 2},
    {'mainTask': 'team_raid', 'teamRaidMode': 'tailed_beasts', 'teamRaidRulesVersion': 2},
])
def test_runtime_passes_complete_options_to_daily_child(monkeypatch, enabled, mode, raid):
    options = {"equipmentStamina": enabled, 'secretRealmMode': mode, **raid}
    record = parse_queue(queue_body() | {"userOptions": options})
    config = ServiceConfig(ldplayer_console_path=Path("unused-dnconsole.exe"))
    # The runtime never starts: injected storage and child transport keep this
    # dispatch contract test entirely in memory, without devices or services.
    runtime = LoginRuntime(config, storage=object())
    captured = []

    async def run_child(task, command, message, *, daily=False):
        captured.append((task, command, json.loads(json.dumps(message)), daily))
        return b"test-png"

    monkeypatch.setattr(runtime, "_run_child", run_child)
    assert asyncio.run(runtime._run_ldplayer(record)) == b"test-png"
    assert len(captured) == 1
    task, command, message, daily = captured[0]
    assert task is record
    assert command[-2:] == ["-m", "naruto_daily.login_service.ldplayer_worker"]
    assert daily is True
    assert message["id"] == record.id
    assert message["userOptions"] == options
    assert 'secretRealmOnce' not in message
    assert 'secretRealmMode' not in message
    assert 'teamRaidMode' not in message


@pytest.mark.parametrize('mode', ['once', 'all', 'skip'])
@pytest.mark.parametrize('raid', [
    {}, {'mainTask': 'team_raid', 'teamRaidMode': 'ten_tails'},
    {'mainTask': 'team_raid', 'teamRaidMode': 'limbo'},
    {'mainTask': 'team_raid', 'teamRaidMode': 'shinobi_war', 'teamRaidRulesVersion': 2},
    {'mainTask': 'team_raid', 'teamRaidMode': 'tailed_beasts', 'teamRaidRulesVersion': 2},
])
def test_redis_claim_and_requeue_keep_complete_user_options(mode, raid):
    fakeredis = pytest.importorskip("fakeredis.aioredis")
    pytest.importorskip("lupa")

    async def scenario():
        client = fakeredis.FakeRedis(decode_responses=True)
        try:
            config = ServiceConfig(redis_url="redis://unused.invalid", redis_queue_key="test:options:tasks")
            queue = RedisTaskQueue(config, client=client)
            next_worker = RedisTaskQueue(config, client=client)
            options = {"equipmentStamina": False, 'secretRealmMode': mode, **raid}
            body = queue_body() | {"userOptions": options}
            session = {
                "id": body["id"], "status": "queued", "createdAt": body["createdAt"],
                "expiresAt": body["expiresAt"], "simulation": True, "tokenHash": "ab" * 32,
            }
            payload = json.dumps(body)
            await client.set(f"{config.redis_queue_key}:runs:{body['id']}", json.dumps(session), px=60_000)
            await client.lpush(config.redis_queue_key, payload)
            record = await queue.pop()
            assert record is not None
            assert record.user_options == options
            assert await queue.requeue(record)
            assert await client.lrange(config.redis_queue_key, 0, -1) == [payload]
            reclaimed = await next_worker.pop()
            assert reclaimed is not None
            assert reclaimed.user_options == options
        finally:
            await client.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize('legacy', [{}, {'equipmentStamina': True}, {'equipmentStamina': False}])
def test_old_equipment_only_options_default_to_continuing_secret_realm(legacy):
    assert parse_user_options(legacy) == {
        'equipmentStamina': legacy.get('equipmentStamina', True), 'secretRealmMode': 'all',
    }
    assert 'secretRealmOnce' not in legacy


@pytest.mark.parametrize('parse', [parse_queue, parse_http])
@pytest.mark.parametrize('once', [True, False])
@pytest.mark.parametrize('equipment', [True, False])
def test_legacy_bool_is_normalized_to_mode_without_mutating_original_json(parse, once, equipment):
    legacy = {'equipmentStamina': equipment, 'secretRealmOnce': once}
    record = parse(queue_body() | {'userOptions': legacy})
    assert record.user_options == {
        'equipmentStamina': equipment, 'secretRealmMode': 'once' if once else 'all',
    }
    assert legacy == {'equipmentStamina': equipment, 'secretRealmOnce': once}
    assert 'secretRealmOnce' not in record.user_options


@pytest.mark.parametrize('once, mode', [(True, 'once'), (False, 'all')])
def test_matching_old_and_new_mode_fields_are_compatible(once, mode):
    assert parse_user_options({'secretRealmOnce': once, 'secretRealmMode': mode}) == {
        'equipmentStamina': True, 'secretRealmMode': mode,
    }
