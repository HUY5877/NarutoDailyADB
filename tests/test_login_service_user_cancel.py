"""Run the Redis scripts against fakeredis and the pool against fake ldconsole."""

import asyncio
import json
import sys
import time

import pytest

from naruto_daily.login_service.ldplayer import LDPlayerError
from naruto_daily.login_service.queue import RedisTaskQueue
from naruto_daily.login_service.runtime import LoginRuntime
from test_login_service_pool_state import SECOND_TASK, fake_pool, read_state
from test_login_service_run_logs import (
    MemoryStorage, claim, config, drain, eventually, fake_client, keys, make_reporter,
)
from test_login_service_terminal_logs import SUCCESS_PROTOCOL


async def cancel(client, key):
    state = json.loads(await client.get(key))
    stamp = "2026-12-18T08:00:00.000Z"
    state.update(status="interrupted", errorCode="user_cancelled", cancelledAt=stamp, finishedAt=stamp)
    await client.set(key, json.dumps(state), keepttl=True)
    return state


def test_cancelled_queue_entry_is_discarded_without_another_claim():
    async def scenario():
        client, cfg = fake_client(), config()
        queue = RedisTaskQueue(cfg, client=client)
        try:
            record = await claim(client, queue)
            assert await queue.requeue(record)
            key = keys(cfg, record)[0]
            cancelled = await cancel(client, key)
            assert await queue.pop() is None
            assert await client.llen(cfg.redis_queue_key) == 0
            assert json.loads(await client.get(key)) == cancelled
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_cancel_check_only_matches_the_current_owner_and_attempt():
    async def scenario():
        client, cfg = fake_client(), config()
        queue = RedisTaskQueue(cfg, client=client)
        try:
            first = await claim(client, queue)
            assert await queue.requeue(first)
            current = await queue.pop()
            other = await claim(client, queue)
            key = keys(cfg, first)[0]
            cancelled = await cancel(client, key)
            matches = await queue.cancelled_attempts([first, other, current])
            assert len(matches) == 1 and matches[0] is current
            assert not await RedisTaskQueue(cfg, client=client).cancelled_attempts([current])
            for code in ("admin_interrupted", "worker_stopped", "instance_cleanup_failed"):
                current.daily_error_code = code
                assert not await queue.set_execution_status(current, "interrupted")
            assert not await queue.requeue(current)
            assert not await queue.set_execution_status(current, "completed")
            assert json.loads(await client.get(key)) == cancelled
        finally:
            await client.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("stage,trigger", [
    ("starting_emulator", "sweep"),
    ("starting_emulator", "phase_change"),
    ("waiting_scan", "sweep"),
    ("waiting_scan", "close_failed"),
    ("running_daily", "progress"),
    ("arena_weekly", "sweep"),
])
def test_user_cancellation_stops_only_the_bound_instance(tmp_path, monkeypatch, stage, trigger):
    async def scenario():
        pool, fake = fake_pool(tmp_path, monkeypatch, (4, 17))
        pool.reset_pool()
        client = fake_client()
        cfg = config(emulator_driver="ldplayer", ldplayer_state_dir=tmp_path / "state",
                     ldplayer_console_path=pool.console_path, ldplayer_pool_indices=(4, 17))
        queue = RedisTaskQueue(cfg, client=client)
        record = await claim(client, queue)
        reporter = make_reporter(cfg, queue)
        runtime = LoginRuntime(cfg, MemoryStorage(), redis_queue=queue, run_reporter=reporter)
        runtime._tasks[record.id] = record
        runtime._manager = pool
        for task_id in (record.id, SECOND_TASK):
            instance = pool.allocate(task_id, time.time() + 10)
            fake.instances[instance.name][1] = 1
        if trigger == "close_failed":
            def still_running(*args):
                raise LDPlayerError("Shutdown could not be confirmed")
            monkeypatch.setattr(pool, "_close_pool_instance", still_running)

        events = SUCCESS_PROTOCOL[:3]
        if stage == "starting_emulator":
            events = []
        elif stage == "waiting_scan":
            events = events[:1]
        elif stage == "arena_weekly":
            record.user_options["mainTask"] = stage
            events.append({"type": "arena_started", "executionDeadline": time.time() + 120})

        async def child(current):
            if trigger == "phase_change":
                # The cancellation races the very first stage update before
                # the progress reporter has an opportunity to run.
                await cancel(client, keys(cfg, current)[0])
                await runtime._set_status(current, "opening_game")
                pytest.fail("A cancelled login must not advance to opening_game")
            program = (
                "import json, sys, time\n"
                "for event in json.loads(sys.stdin.readline())['events']:\n"
                " print(json.dumps(event), flush=True)\n"
                "time.sleep(60)\n"
            )
            return await runtime._run_child(current, [sys.executable, "-u", "-c", program],
                                            {"events": events}, daily=True)

        monkeypatch.setattr(runtime, "_run_ldplayer", child)
        reporter.start()
        work = asyncio.create_task(runtime._process_record(record))
        try:
            if trigger == "phase_change":
                await asyncio.wait_for(work, 3)
                assert not record._failure_screenshot_attempted and record._instance_released
                assert record.daily_error_code == "user_cancelled"
                return
            await eventually(lambda: record.execution_deadline == events[-1]["executionDeadline"]
                             if stage == "arena_weekly" else record.daily_status == stage)
            await drain(reporter)
            execution = runtime._children[record.id]
            key = keys(cfg, record)[0]
            cancelled = await cancel(client, key)
            active = f"{cfg.redis_queue_key}:users:{cancelled['userId']}:active"
            await client.set(active, SECOND_TASK, ex=60)
            if trigger == "progress":
                reporter.refresh(record)
            else:
                await runtime._sweep()
            await asyncio.wait_for(work, 3)
            await drain(reporter)
            assert execution.poll() is not None
            assert record.daily_status == "interrupted"
            assert not record._failure_screenshot_attempted
            assert not record._terminal_notification_scheduled
            assert await client.llen(cfg.redis_queue_key) == 0
            assert await client.get(active) == SECOND_TASK
            final = json.loads(await client.get(key))
            assert final["errorCode"] == "user_cancelled" and final["finishedAt"] == cancelled["finishedAt"]
            assert final["status"] == "interrupted" and final["attemptId"] == record.attempt_id
            slots = read_state(tmp_path)["bindings"]
            assert slots["17"]["taskId"] == SECOND_TASK and fake.instances["手机 - 备用乙"][1] == 1
            if trigger == "close_failed":
                assert not record._instance_released and slots["4"]["taskId"] == record.id
                assert record.daily_error_code == "instance_cleanup_failed"
            else:
                assert record.daily_error_code == "user_cancelled" and record._instance_released
                assert fake.instances["日常登录甲"][1] == 0
                assert slots["4"]["state"] == "idle" and slots["4"]["taskId"] is None
            messages = [event["message"] for _, event in reporter.log_publisher.events[record.id]]
            assert any("用户已取消申请" in msg for msg in messages)
            assert not any("管理员" in msg and "中断" in msg for msg in messages)
        finally:
            if not work.done():
                work.cancel()
            await asyncio.gather(work, return_exceptions=True)
            await reporter.close(timeout=0)
            await client.aclose()

    asyncio.run(scenario())
