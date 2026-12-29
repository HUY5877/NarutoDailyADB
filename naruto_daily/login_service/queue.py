"""FIFO queues and the shared Redis task ownership protocol."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable
from datetime import datetime, timezone
import json
import logging
import secrets
from typing import TYPE_CHECKING, Generic, TypeVar

from . import models
from .models import HttpError, ISO_PATTERN, STATUSES, TaskRecord, UUID_PATTERN, parse_queue_task
from .user_options import task_message

if TYPE_CHECKING:
    from .config import ServiceConfig


T = TypeVar("T")
logger = logging.getLogger(__name__)
MAX_QUEUE_PAYLOAD_BYTES = 8192
QUEUE_POLL_SECONDS = 1.0
TERMINAL_STATUSES = frozenset({"qr_ready", "failed", "expired"})
SAFE_TASK_ERROR = "Could not prepare the simulated login QR code. Please create a new login request."
UNSUPPORTED_DRIVER_ERROR = "LDPlayer adapter is not implemented. Set EMULATOR_DRIVER=mock."
SAFE_DRIVER_ERRORS = {
    "configuration_error": "The LDPlayer login service is not configured correctly.",
    "emulator_start_failed": "Could not start the login emulator. Please create a new login request.",
    "game_launch_failed": "Could not open the game for login. Please create a new login request.",
    "qr_not_found": "Could not find the login QR code. Please create a new login request.",
    "command_timeout": "Login QR code preparation timed out. Please create a new login request.",
    "unexpected_error": "Could not prepare the login QR code. Please create a new login request.",
    "login_timeout": "Timed out waiting for QR login confirmation.",
    "login_failed": "Could not confirm the game login.",
    "login_finish_timeout": "登录收尾期间已达到日常总时限（最多50分钟），任务已停止。",
    "login_finish_failed": "扫码授权已完成，但进入游戏失败，请重新申请。",
    "raid_login_choice": "游戏要求选择圣诞袜，脚本已停止，未代选。请先在游戏内完成选择，再重新申请团本。",
    "raid_level_missing": "多次核对团本列表后仍未找到申请等级的挑战选项，任务已停止。",
    "daily_timeout": "已达到日常总时限（最多50分钟），任务已停止。",
    "daily_failed": "Could not complete the daily tasks.",
    "worker_stopped": "执行服务器已停止，任务执行中断，请重新申请。",
    "admin_interrupted": "管理员已中断任务，请重新申请。",
    "user_cancelled": "用户已取消申请。",
}
SAFE_REJECTION_ERRORS = {
    "worker_clock_skew": "执行服务器时间与任务服务器不同步，请同步执行服务器系统时间后重新申请。",
    "invalid_task_payload": "登录任务数据无效，无法开始执行，请重新申请。",
    "invalid_task_timestamps": "登录任务时间信息无效，请重新申请。",
}


class RedisQueueError(RuntimeError):
    """A transport error that cannot expose credentials or Redis payloads."""


# Every write validates the retained task and execution attempt. Missing runs
# are never recreated, and website identity/QR fields are never replaced.
_RUN_GUARD = """
local kind = redis.call('TYPE', KEYS[1]).ok
if kind ~= 'string' then return 0 end
local raw = redis.call('GET', KEYS[1])
if not raw or #raw > 8192 then return 0 end
local ok, session = pcall(cjson.decode, raw)
if not ok or type(session) ~= 'table' then return 0 end
local legacy = session.id == nil and session.taskId == ARGV[1] and session.workerId == ARGV[5]
if not legacy then
    if session.id ~= ARGV[1] or session.createdAt ~= ARGV[2]
        or session.expiresAt ~= ARGV[3] or session.simulation ~= true then return 0 end
    if type(session.tokenHash) ~= 'string' or #session.tokenHash ~= 64
        or not string.match(session.tokenHash, '^[0-9a-fA-F]+$') then return 0 end
end
local ttl = redis.call('PTTL', KEYS[1])
local clock = redis.call('TIME')
local now = tonumber(clock[1]) * 1000 + tonumber(clock[2]) / 1000
local expires = tonumber(ARGV[4])
if ttl <= 0 then return 0 end
local retention = math.max(redis.call('TTL', KEYS[1]), 604800)
local function retainActive()
    local prefix = string.match(KEYS[1], '^(.*):runs:[^:]+$')
    if prefix and type(session.userId) == 'string' then
        local activeKey = prefix .. ':users:' .. session.userId .. ':active'
        if redis.call('TYPE', activeKey).ok == 'string' and redis.call('GET', activeKey) == ARGV[1] then
            redis.call('EXPIRE', activeKey, retention)
        end
    end
end
"""

_LOGIN_GUARD = _RUN_GUARD + """
if legacy or not expires or expires <= now then return 0 end
"""

# The Python timestamp check is read-only. Compare the exact FIFO head again
# inside Lua, then claim and remove it in the same atomic operation.
_CLAIM_SCRIPT = """
if redis.call('LINDEX', KEYS[2], -1) ~= ARGV[6] then return 0 end
local created = tonumber(ARGV[7])
local expiry = tonumber(ARGV[4])
local function validTime(now)
    return now and created and expiry and created <= now + 5000
        and created >= now - 600000 and expiry > now and expiry > created
        and expiry - created <= 600000 and expiry - now <= 600000
end
if not validTime(tonumber(ARGV[8])) then return -1 end
local function claim()
""" + _LOGIN_GUARD + """
if not validTime(now) then return -1 end
if session.status ~= 'queued' then return 0 end
if session.workerId ~= nil and session.workerId ~= cjson.null then return 0 end
session.taskId = session.id
session.sequence = 0
session.status = 'starting_emulator'
session.workerId = ARGV[5]
session.attemptId = ARGV[13]
session.error = nil
if ARGV[9] ~= '' then
    local leaseExpiry = tonumber(ARGV[10])
    if not leaseExpiry or leaseExpiry <= now or leaseExpiry > now + 605000 then return -1 end
    local activeKey = KEYS[2] .. ':users:' .. tostring(session.userId) .. ':active'
    if redis.call('GET', activeKey) ~= session.id then return 0 end
    session.loginStartedAt = ARGV[11]
    session.loginExpiresAt = ARGV[9]
    session.refreshSupported = true
    redis.call('EXPIRE', activeKey, retention)
end
redis.call('SET', KEYS[1], cjson.encode(session), 'EX', retention)
retainActive()
return 1
end
local result = claim()
-- Stale session entries can be removed; time-ineligible jobs stay queued.
if result >= 0 then redis.call('RPOP', KEYS[2]) end
if result == 1 and ARGV[12] == '1' then
    local cursor = ''
    if redis.call('TYPE', KEYS[3]).ok == 'string' then
        local ok, run = pcall(cjson.decode, redis.call('GET', KEYS[3]))
        if ok and type(run) == 'table' and run.taskId == ARGV[1]
            and type(run.logCursor) == 'string' then cursor = run.logCursor end
    end
    return {1, cursor}
end
return result
"""

_DISCARD_SCRIPT = """
if redis.call('LINDEX', KEYS[1], -1) ~= ARGV[1] then return 0 end
if ARGV[2] ~= '' then
    local clock = redis.call('TIME')
    local now = tonumber(clock[1]) * 1000 + tonumber(clock[2]) / 1000
    -- Clock skew on this worker never authorizes expiry cleanup.
    if tonumber(ARGV[2]) > now and redis.call('EXISTS', KEYS[2]) == 1 then return 0 end
    if tonumber(ARGV[2]) <= now and redis.call('TYPE', KEYS[2]).ok == 'string' then
        local valid, task = pcall(cjson.decode, redis.call('GET', KEYS[2]))
        if valid and type(task) == 'table' and task.id == ARGV[3] and task.createdAt == ARGV[4]
            and task.expiresAt == ARGV[5] and task.status == 'queued' then
            task.status = 'expired'
            task.finishedAt = ARGV[6]
            task.updatedAt = ARGV[6]
            redis.call('SET', KEYS[2], cjson.encode(task), 'EX', math.max(redis.call('TTL', KEYS[2]), 604800))
            local activeKey = KEYS[1] .. ':users:' .. tostring(task.userId) .. ':active'
            if redis.call('TYPE', activeKey).ok == 'string' and redis.call('GET', activeKey) == task.id then
                redis.call('DEL', activeKey)
            end
        end
    end
end
redis.call('RPOP', KEYS[1])
return 1
"""

_OWNER_GUARD = """
if session.workerId ~= ARGV[5] then return 0 end
-- Owner IDs span claims; the final argument fences each concrete execution.
if session.attemptId and session.attemptId ~= ARGV[#ARGV] then return 0 end
"""

_ACTIVE_GUARD = """
if session.status ~= 'starting_emulator' and session.status ~= 'opening_game'
    and session.status ~= 'preparing_qr' then return 0 end
"""

# Waiting for a QR scan or an emulator can produce no progress for minutes.
# Return only matching indices, never full task records or credentials.
_CANCELLED = """
local cancelled = {}
for i, raw in ipairs(redis.call('MGET', unpack(KEYS))) do
    if raw and #raw <= 8192 then
        local ok, run = pcall(cjson.decode, raw)
        if ok and type(run) == 'table' and run.status == 'interrupted'
            and run.errorCode == 'user_cancelled' and run.workerId == ARGV[1]
            and run.attemptId == ARGV[i+1] and run.id == string.match(KEYS[i], '([^:]+)$') then
            table.insert(cancelled, i)
        end
    end
end
return cancelled
"""

_STATUS_SCRIPT = _LOGIN_GUARD + _OWNER_GUARD + """
-- A completed write whose response was lost is safe to acknowledge again.
-- Do not rewrite a terminal session or refresh its original expiry.
if session.status == ARGV[6] and (session.status == 'waiting_scan'
    or session.status == 'failed' or session.status == 'expired') then return 1 end
""" + _ACTIVE_GUARD + """
session.status = ARGV[6]
session.error = nil
if ARGV[7] ~= '' then session.error = ARGV[7] end
if session.status == 'failed' or session.status == 'expired' then
    if ARGV[8] ~= '' then session.errorCode = ARGV[8] end
    if session.finishedAt == nil or session.finishedAt == cjson.null then session.finishedAt = ARGV[9] end
    session.updatedAt = ARGV[9]
end
redis.call('SET', KEYS[1], cjson.encode(session), 'EX', retention)
retainActive()
return 1
"""

_REQUEUE_SCRIPT = _LOGIN_GUARD + _OWNER_GUARD + _ACTIVE_GUARD + """
local kind = redis.call('TYPE', KEYS[2]).ok
if kind ~= 'none' and kind ~= 'list' then return 0 end
session.status = 'queued'
session.workerId = nil
session.error = nil
local encoded = cjson.encode(session)
-- Validate and encode before either write. LPUSH comes first so a wrong-type
-- or allocation error cannot strand a queued session with no list entry.
redis.call('LPUSH', KEYS[2], ARGV[6])
redis.call('SET', KEYS[1], encoded, 'KEEPTTL')
return 1
"""

_ACK_REFRESH_SCRIPT = _LOGIN_GUARD + _OWNER_GUARD + """
if session.scanCaptured == true then return 0 end
if session.qrRevision == ARGV[6] then return 1 end
if session.status ~= 'preparing_qr' and session.status ~= 'waiting_scan' then return 0 end
if session.loginAuthorized == true or session.refreshRequestId ~= ARGV[6] then return 0 end
local rawCommand = redis.call('GET', KEYS[2])
if not rawCommand then return 0 end
local okCommand, command = pcall(cjson.decode, rawCommand)
if not okCommand or command.taskId ~= session.id or command.requestId ~= ARGV[6] then return 0 end
session.qrRevision = ARGV[6]
session.refreshRequestId = nil
session.status = 'waiting_scan'
redis.call('SET', KEYS[1], cjson.encode(session), 'EX', retention)
retainActive()
redis.call('DEL', KEYS[2])
return 1
"""

_SCAN_CAPTURED_SCRIPT = _LOGIN_GUARD + _OWNER_GUARD + """
if session.status ~= 'preparing_qr' and session.status ~= 'waiting_scan' then return 0 end
session.scanCaptured = true
if ARGV[6] ~= '' then session.scanCapturedAt = ARGV[6] end
session.status = 'waiting_scan'
session.refreshRequestId = nil
redis.call('SET', KEYS[1], cjson.encode(session), 'EX', retention)
retainActive()
redis.call('DEL', KEYS[2])
return 1
"""

_AUTHORIZE_SCRIPT = _RUN_GUARD + _OWNER_GUARD + """
if session.status ~= 'preparing_qr' and session.status ~= 'waiting_scan'
    and session.status ~= 'finishing_login' then return 0 end
if type(session.userId) ~= 'string' then return 0 end
local activeKey = KEYS[3] .. ':users:' .. session.userId .. ':active'
if redis.call('TYPE', activeKey).ok ~= 'string' or redis.call('GET', activeKey) ~= ARGV[1] then return 0 end
local authorized = tonumber(ARGV[8])
if not authorized or authorized > expires or authorized > now + 5000 then return 0 end
session.loginAuthorized = true
session.status = 'finishing_login'
if ARGV[6] ~= '' then session.authorizedAt = ARGV[6] end
if ARGV[7] ~= '' then session.executionDeadline = tonumber(ARGV[7]) end
session.refreshRequestId = nil
redis.call('SET', KEYS[1], cjson.encode(session), 'EX', retention)
retainActive()
redis.call('DEL', KEYS[2])
return 1
"""

# Execution uses the retained owner/attempt, never the old QR deadline.
_EXECUTION_SCRIPT = _RUN_GUARD + _OWNER_GUARD + """
local target = ARGV[6]
if session.status == 'queued' then return 0 end
local terminal = {completed=true, failed=true, interrupted=true, expired=true}
if terminal[session.status] and session.status ~= target then return 0 end
if session.status == 'interrupted' and (session.errorCode == 'admin_interrupted'
    or session.errorCode == 'user_cancelled') and ARGV[7] ~= session.errorCode then return 0 end
if not terminal[target] and session.loginAuthorized ~= true
    and session.status ~= 'finishing_login' and session.status ~= 'running_daily' then return 0 end
session.status = target
session.updatedAt = ARGV[9]
if ARGV[7] ~= '' then session.errorCode = ARGV[7] end
if ARGV[8] ~= '' then session.error = ARGV[8] end
if ARGV[10] ~= '' then session.startedAt = ARGV[10] end
if ARGV[11] ~= '' then session.authorizedAt = ARGV[11] end
if ARGV[12] ~= '' then session.executionDeadline = tonumber(ARGV[12]) end
-- 客户端收到完成状态就会停止轮询，跳过原因必须和终态一起写入。
if target == 'completed' and ARGV[13] ~= '' then session[ARGV[13]] = true end
if terminal[target] then
    if session.finishedAt == nil or session.finishedAt == cjson.null then session.finishedAt = ARGV[9] end
    session.refreshRequestId = nil
    redis.call('DEL', KEYS[2])
    local activeKey = KEYS[3] .. ':users:' .. tostring(session.userId) .. ':active'
    if redis.call('TYPE', activeKey).ok == 'string' and redis.call('GET', activeKey) == ARGV[1] then
        redis.call('DEL', activeKey)
    end
end
redis.call('SET', KEYS[1], cjson.encode(session), 'EX', retention)
if not terminal[target] then retainActive() end
return 1
"""


# A popped envelope has not acquired an owner. Only an exact, still queued
# session can authorize a rejection; neither a claimed session nor an expired
# bearer credential can be recreated or overwritten by malformed queue data.
_REJECT_SCRIPT = """
if redis.call('TYPE', KEYS[1]).ok ~= 'string' then return 0 end
local raw = redis.call('GET', KEYS[1])
if not raw or #raw > 8192 then return 0 end
local ok, session = pcall(cjson.decode, raw)
if not ok or type(session) ~= 'table' then return 0 end
if session.id ~= ARGV[1] or session.createdAt ~= ARGV[2]
    or session.expiresAt ~= ARGV[3] or session.simulation ~= true
    or session.status ~= 'queued' then return 0 end
if session.workerId ~= nil and session.workerId ~= cjson.null then return 0 end
if type(session.tokenHash) ~= 'string' or #session.tokenHash ~= 64
    or not string.match(session.tokenHash, '^[0-9a-fA-F]+$') then return 0 end
local ttl = redis.call('PTTL', KEYS[1])
local clock = redis.call('TIME')
local now = tonumber(clock[1]) * 1000 + tonumber(clock[2]) / 1000
if ttl <= 0 or tonumber(ARGV[4]) <= now then return 0 end
session.status = 'failed'
session.errorCode = ARGV[5]
session.error = ARGV[6]
local valid, patch = pcall(cjson.decode, ARGV[7])
if not valid then return 0 end
for key, value in pairs(patch) do session[key] = value end
local encoded = cjson.encode(session)
redis.call('SET', KEYS[1], encoded, 'EX', math.max(tonumber(ARGV[8]), 604800))
local activeKey = ARGV[9] .. ':users:' .. tostring(session.userId) .. ':active'
if redis.call('TYPE', activeKey).ok == 'string' and redis.call('GET', activeKey) == session.id then
    redis.call('DEL', activeKey)
end
return encoded
"""


_REJECT_LOG_CURSOR = """
if redis.call('TYPE', KEYS[1]).ok ~= 'string' then return 0 end
if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
redis.call('SET', KEYS[1], ARGV[2], 'KEEPTTL')
return 1
"""


class RedisTaskQueue:
    """Consume TS envelopes and update their existing retained task records."""

    def __init__(self, config: ServiceConfig, *, client=None) -> None:
        self.config = config
        self.owner = secrets.token_hex(32)
        self.log_publisher = None
        try:
            if client is None:
                from redis.asyncio import from_url
                from redis.asyncio.retry import Retry
                from redis.backoff import NoBackoff

                client = from_url(
                    config.redis_url, decode_responses=True,
                    socket_connect_timeout=5, socket_timeout=5,
                    # A claim script may succeed even if its response is lost.
                    # Let the runtime reconnect without retrying that command.
                    retry=Retry(NoBackoff(), 0),
                )
            self._client = client
            self._last_time_warning = float('-inf')
        except Exception:
            raise RedisQueueError("Could not configure Redis transport") from None

    def _run_key(self, record: TaskRecord) -> str:
        return f"{self.config.redis_queue_key}:runs:{record.id}"

    def _run_args(self, record: TaskRecord) -> tuple[str, ...]:
        return (
            record.id, record.created_at, record.queue_expires_at or record.expires_at,
            str(record.expires_at_ms), self.owner,
        )

    async def _call(self, method: str, *args, **kwargs):
        try:
            return await getattr(self._client, method)(*args, **kwargs)
        except Exception:
            # SDK exceptions may include URLs, credentials, or server data.
            raise RedisQueueError("Redis operation failed") from None

    async def initialize(self) -> None:
        await self._call("ping")

    async def _reject_invalid_task(self, body: object, code: str) -> None:
        """Publish a safely attributable rejection, without running an emulator."""
        if not isinstance(body, dict):
            logger.warning("Skipped invalid login queue message: invalid_task_payload (unattributable)")
            return
        task_id, created_at, expires_at = body.get("id"), body.get("createdAt"), body.get("expiresAt")
        if (not isinstance(task_id, str) or not UUID_PATTERN.fullmatch(task_id) or task_id != task_id.lower()
                or not isinstance(created_at, str) or not ISO_PATTERN.fullmatch(created_at)
                or not isinstance(expires_at, str) or not ISO_PATTERN.fullmatch(expires_at)):
            logger.warning("Skipped invalid login queue message: invalid_task_payload (unattributable)")
            return
        try:
            models.timestamp_ms(created_at)
            expires_ms = models.timestamp_ms(expires_at)
        except (ValueError, OverflowError, OSError):
            logger.warning("Skipped invalid login queue message: invalid_task_timestamps (unattributable)")
            return
        if code not in SAFE_REJECTION_ERRORS:
            code = "invalid_task_payload"
        try:
            seconds, micros = await self._call("time")
            redis_ms = int(seconds) * 1000 + int(micros) / 1000
            timestamp = datetime.fromtimestamp(redis_ms / 1000, timezone.utc).isoformat(
                timespec="milliseconds",
            ).replace("+00:00", "Z")
            message = SAFE_REJECTION_ERRORS[code]
            run = {
                "taskId": task_id, "status": "failed", "startedAt": None,
                "finishedAt": timestamp, "updatedAt": timestamp, "workerId": self.owner,
                "sequence": 0, "errorCode": code,
                "logSource": "sls" if self.log_publisher is not None else "disabled",
            }
            event = {"time": timestamp, "level": "ERROR", "message": message}
            prefix = self.config.redis_queue_key
            run_key = f"{prefix}:runs:{task_id}"
            encoded_run = json.dumps(run, ensure_ascii=False)
            try:
                accepted = await self._call(
                    "eval", _REJECT_SCRIPT, 1, run_key,
                    task_id, created_at, expires_at, str(expires_ms), code, message,
                    encoded_run, str(max(getattr(self.config, 'run_log_retention_seconds', 604800), 604800)), prefix,
                )
            except RedisQueueError:
                # A lost reply can follow a successful write. Only our exact
                # snapshot authorizes publication; foreign/newer state does not.
                current = await self._call('get', run_key)
                saved = json.loads(current) if current else {}
                if not all(saved.get(key) == run[key] for key in ('taskId', 'workerId', 'status', 'errorCode', 'finishedAt')):
                    raise
                accepted = current
            if accepted and self.log_publisher is not None:
                encoded_run = accepted
                run = json.loads(encoded_run)
                self.log_publisher.emit(task_id, {
                    "time": created_at, "level": "INFO",
                    "message": "登录申请已提交，等待执行服务器领取任务。",
                })
                cursor = self.log_publisher.emit(task_id, event)
                if cursor is not None:
                    await self._call(
                        "eval", _REJECT_LOG_CURSOR, 1, run_key, encoded_run,
                        json.dumps(dict(run, logCursor=cursor), ensure_ascii=False),
                    )
            logger.warning("Rejected login queue task %s: %s (failure report %s)",
                           task_id, code, "stored" if accepted else "not authorized")
        except (RedisQueueError, ValueError, TypeError, OverflowError, OSError):
            logger.warning("Rejected login queue task %s: %s; Redis failure report unavailable", task_id, code)

    async def _discard(self, payload: str | bytes, *, body: dict | None = None, expires_ms: float | None = None) -> bool:
        keys = [self.config.redis_queue_key]
        if expires_ms is not None:
            keys.append(f"{self.config.redis_queue_key}:runs:{body['id']}")
        return bool(await self._call('eval', _DISCARD_SCRIPT, len(keys), *keys, payload,
                                     '' if expires_ms is None else str(expires_ms),
                                     '' if body is None else body['id'],
                                     '' if body is None else body['createdAt'],
                                     '' if body is None else body['expiresAt'], self._iso(models.time.time())))

    async def _defer_timestamps(self, payload: str, body: dict) -> None:
        try:
            if any(not isinstance(body.get(key), str) or not ISO_PATTERN.fullmatch(body[key])
                   for key in ('createdAt', 'expiresAt')):
                raise ValueError('Invalid timestamp format')
            expires_ms = models.timestamp_ms(body['expiresAt'])
            models.timestamp_ms(body['createdAt'])
        except (ValueError, TypeError, OverflowError, OSError):
            # Unparseable dates cannot become eligible by waiting.
            if await self._discard(payload):
                await self._reject_invalid_task(body, 'invalid_task_timestamps')
            return
        if await self._discard(payload, body=body, expires_ms=expires_ms):
            logger.info('Skipped expired login queue task %s according to Redis expiry', body['id'])
            return
        clock = asyncio.get_running_loop().time()
        if clock - self._last_time_warning >= 30:
            self._last_time_warning = clock
            logger.warning('Login queue task %s timestamps are not eligible; left queued, '
                           'retrying after 1s. Check worker system time if this persists.', body['id'])
        await asyncio.sleep(QUEUE_POLL_SECONDS)

    async def pop(self) -> TaskRecord | None:
        payload = await self._call('lindex', self.config.redis_queue_key, -1)
        if payload is None:
            await asyncio.sleep(QUEUE_POLL_SECONDS)
            return None
        original_payload = payload
        body = None
        try:
            if isinstance(payload, bytes):
                if len(payload) > MAX_QUEUE_PAYLOAD_BYTES:
                    logger.warning("Skipped oversized login queue message")
                    await self._discard(original_payload)
                    return None
                payload = payload.decode("utf-8")
            if not isinstance(payload, str) or len(payload.encode("utf-8")) > MAX_QUEUE_PAYLOAD_BYTES:
                logger.warning("Skipped invalid or oversized login queue message")
                await self._discard(original_payload)
                return None
            body = json.loads(payload)
            record = parse_queue_task(body, self.config.key_prefix)
        except HttpError as error:
            code = getattr(error, 'code', 'invalid_task_payload')
            if code == 'invalid_task_timestamps':
                await self._defer_timestamps(payload, body)
            elif await self._discard(original_payload):
                await self._reject_invalid_task(body, code)
            return None
        except (ValueError, UnicodeError, RecursionError):
            logger.warning("Skipped malformed login queue message")
            await self._discard(original_payload)
            return None
        lease_start_ms = int(models.time.time() * 1000)
        lease_expiry_ms = lease_start_ms + 600_000
        attempt_id = secrets.token_hex(16)
        iso = lambda ms: datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
        claimed = await self._call('eval', _CLAIM_SCRIPT, 3, self._run_key(record), self.config.redis_queue_key,
                                   f'{self.config.redis_queue_key}:runs:{record.id}',
                                   *self._run_args(record), payload, str(models.timestamp_ms(record.created_at)),
                                   str(lease_start_ms),
                                   iso(lease_expiry_ms) if record.login_timeout_seconds else '',
                                   str(lease_expiry_ms), iso(lease_start_ms),
                                   '1' if self.log_publisher is not None else '0', attempt_id)
        if isinstance(claimed, (list, tuple)):
            claimed, cursor = claimed
            if claimed == 1 and cursor and self.log_publisher is not None:
                self.log_publisher.observe_cursor(cursor)
        if claimed == -1:
            await self._defer_timestamps(payload, body)
        if claimed != 1:
            return None
        if record.login_timeout_seconds:
            record.queue_expires_at = record.expires_at
            record.expires_at = iso(lease_expiry_ms)
            record.expires_at_ms = lease_expiry_ms
        record.status = "starting_emulator"
        record.attempt_id = attempt_id
        record._queue_payload = payload
        return record

    async def notification_user_id(self, record: TaskRecord) -> str:
        """Read identity only from this worker's retained task and current attempt."""
        script = _RUN_GUARD + _OWNER_GUARD + """
if session.status == 'interrupted' or type(session.userId) ~= 'string' then return '' end
return session.userId
"""
        value = await self._call('eval', script, 1, self._run_key(record),
                                 *self._run_args(record), record.attempt_id or '')
        return value if isinstance(value, str) and UUID_PATTERN.fullmatch(value) else ''

    async def cancelled_attempts(self, records: list[TaskRecord]) -> list[TaskRecord]:
        if not records:
            return []
        indices = await self._call(
            'eval', _CANCELLED, len(records), *(self._run_key(record) for record in records),
            self.owner, *(record.attempt_id for record in records),
        )
        return [records[index - 1] for index in indices]

    async def pending_refresh(self, record: TaskRecord, request_id: str) -> bool:
        raw = await self._call('get', f'{self.config.redis_queue_key}:refresh:{record.id}')
        try:
            command = json.loads(raw) if raw else None
            return isinstance(command, dict) and command.get('taskId') == record.id and command.get('requestId') == request_id
        except (ValueError, TypeError):
            return False

    async def complete_refresh(self, record: TaskRecord, request_id: str) -> bool:
        return bool(await self._call('eval', _ACK_REFRESH_SCRIPT, 2, self._run_key(record),
                                    f'{self.config.redis_queue_key}:refresh:{record.id}',
                                    *self._run_args(record), request_id, record.attempt_id or ''))

    async def mark_authorized(self, record: TaskRecord) -> bool:
        return bool(await self._call('eval', _AUTHORIZE_SCRIPT, 3, self._run_key(record),
                                    f'{self.config.redis_queue_key}:refresh:{record.id}', self.config.redis_queue_key,
                                    *self._run_args(record), self._iso(record.authorized_at),
                                    '' if record.execution_deadline is None else str(record.execution_deadline),
                                    str((record.authorized_at or models.time.time()) * 1000),
                                    record.attempt_id or ''))

    async def mark_scan_captured(self, record: TaskRecord) -> bool:
        """Close QR refresh after capture, without claiming that game login succeeded."""
        return bool(await self._call('eval', _SCAN_CAPTURED_SCRIPT, 2, self._run_key(record),
                                    f'{self.config.redis_queue_key}:refresh:{record.id}',
                                    *self._run_args(record), self._iso(record.scan_captured_at), record.attempt_id or ''))

    @staticmethod
    def _iso(value: float | None) -> str:
        if value is None:
            return ''
        return datetime.fromtimestamp(value, timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')

    async def set_execution_status(self, record: TaskRecord, status: str) -> bool:
        if status not in {'finishing_login', 'running_daily', 'completed', 'failed', 'interrupted', 'expired'}:
            raise ValueError('Invalid execution status')
        code = record.daily_error_code or ''
        if code not in SAFE_DRIVER_ERRORS and code not in {'protocol_error', 'instance_cleanup_failed'}:
            code = ''
        error = task_message(record.user_options, code, SAFE_DRIVER_ERRORS.get(code, ''))
        changed = await self._call(
            'eval', _EXECUTION_SCRIPT, 3, self._run_key(record),
            f'{self.config.redis_queue_key}:refresh:{record.id}', self.config.redis_queue_key,
            *self._run_args(record), status, code, error,
            self._iso(models.time.time()), self._iso(record.daily_started_at),
            self._iso(record.authorized_at),
            '' if record.execution_deadline is None else str(record.execution_deadline),
            record.raid_skip_flag, record.attempt_id or '',
        )
        return bool(changed)

    async def finish_failed(self, record: TaskRecord) -> bool:
        changed = await self.set_execution_status(record, 'interrupted' if record.interruption_code else 'failed')
        if changed:
            record.status = 'failed'
            record.error = task_message(record.user_options, record.daily_error_code,
                                        SAFE_DRIVER_ERRORS.get(record.daily_error_code, SAFE_TASK_ERROR))
            record._queue_payload = None
        return changed

    async def set_status(self, record: TaskRecord, status: str, error: str | None = None) -> bool:
        if status not in STATUSES or status == "queued":
            raise ValueError("Invalid worker status")
        safe_error = ""
        if status == "failed" and error is not None:
            allowed_errors = {SAFE_TASK_ERROR, UNSUPPORTED_DRIVER_ERROR, *SAFE_DRIVER_ERRORS.values()}
            safe_error = error if error in allowed_errors else SAFE_TASK_ERROR
        code = record.daily_error_code if record.daily_error_code in SAFE_DRIVER_ERRORS else ''
        if status == "failed" and code:
            safe_error = task_message(record.user_options, code, SAFE_DRIVER_ERRORS[code])
        changed = await self._call(
            "eval", _STATUS_SCRIPT, 1, self._run_key(record),
            *self._run_args(record), 'waiting_scan' if status == 'qr_ready' else status, safe_error,
            code, self._iso(models.time.time()), record.attempt_id or '',
        )
        if changed:
            record.status = status
            record.error = safe_error or None
            if status in TERMINAL_STATUSES:
                record._queue_payload = None
        return bool(changed)

    async def requeue(self, record: TaskRecord) -> bool:
        if record.qr_published or record._queue_payload is None:
            return False
        changed = await self._call(
            "eval", _REQUEUE_SCRIPT, 2, self._run_key(record), self.config.redis_queue_key,
            *self._run_args(record), record._queue_payload, record.attempt_id or '',
        )
        if changed:
            record.status = "queued"
            record.error = None
            record._queue_payload = None
        return bool(changed)

    async def close(self) -> None:
        await self._call("aclose")


class MockRedisQueue(Generic[T]):
    """Use from a single asyncio event loop, as Redis would be used by this service."""

    def __init__(self, capacity: int) -> None:
        self._capacity = capacity
        self._items: deque[T] = deque()
        self._waiters: deque[asyncio.Future[T | None]] = deque()
        self._closed = False

    @property
    def length(self) -> int:
        return len(self._items)

    def lpush(self, item: T) -> bool:
        if self._closed:
            return False
        while self._waiters:
            waiter = self._waiters.popleft()
            if not waiter.done():
                waiter.set_result(item)
                return True
        if len(self._items) >= self._capacity:
            return False
        self._items.appendleft(item)
        return True

    async def brpop(self) -> T | None:
        if self._closed:
            return None
        if self._items:
            return self._items.pop()
        future: asyncio.Future[T | None] = asyncio.get_running_loop().create_future()
        self._waiters.append(future)
        try:
            return await future
        finally:
            if future in self._waiters:
                self._waiters.remove(future)

    def remove(self, predicate: Callable[[T], bool]) -> None:
        self._items = deque(item for item in self._items if not predicate(item))

    def close(self) -> None:
        self._closed = True
        self._items.clear()
        while self._waiters:
            waiter = self._waiters.popleft()
            if not waiter.done():
                waiter.set_result(None)
