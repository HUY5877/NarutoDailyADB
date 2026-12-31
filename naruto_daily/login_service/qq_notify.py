"""Send login reminders and task results through the official QQ group bot API."""

from __future__ import annotations

import asyncio
import hashlib
from http.client import HTTPException
import html
from itertools import count
import json
import logging
import math
import re
from threading import Event
from time import monotonic, time
import urllib.error
import urllib.parse
import urllib.request

from naruto_team_raid import RAID_FRAME_SIZE
from naruto_team_raid.messages import EXISTING_RAID_MESSAGE, RAID_CARD_COMPLETED_MESSAGE
from .run_logs import SAFE_RUN_ERRORS
from .qq_bindings import OPENID_PATTERN
from .user_options import MainTask, TeamRaidMode, task_message


logger = logging.getLogger(__name__)
_TOKEN_URL = "https://api.bot.qq.com/app/getAppAccessToken"
_MATERIAL_URL = 'https://api.bot.qq.com/v2/media-images'
_REQUEST_TIMEOUT_SECONDS = 5
_MAX_RESPONSE_BYTES = 64 * 1024


class QQNotifyError(RuntimeError):
    """A notification failure containing no credentials or external response text."""


class _ImageRejected(QQNotifyError):
    """QQ explicitly rejected the image before delivering the group message."""


def _notification_name(user_name: str) -> str:
    printable_name = "".join(
        character if character.isprintable() else " "
        for character in (user_name or "")
    )
    return " ".join(printable_name.split())[:80] or "未提供姓名"


def _validate_member(member_openid: str) -> None:
    if not isinstance(member_openid, str) or member_openid and not OPENID_PATTERN.fullmatch(member_openid):
        raise QQNotifyError('Invalid QQ notification member')


def _markdown_text(content: str) -> str:
    # Message text stays literal; only our own generated tag may mention users.
    return re.sub(r'([\\`*_{}\[\]()#+\-.!|~])', r'\\\1', html.escape(content, quote=False))


def _request_json(url: str, payload: dict | None = None, *, token: str = "", method: str = "POST") -> dict:
    result, _ = _request_with_trace(url, payload, token=token, method=method)
    return result


def _request_with_trace(url: str, payload: dict | None, *, token: str, method: str = 'POST') -> tuple[dict, str]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"QQBot {token}"
    failed = False
    body = b""
    try:
        request = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None,
            headers=headers,
            method=method,
        )
        with urllib.request.urlopen(request, timeout=_REQUEST_TIMEOUT_SECONDS) as response:
            body = response.read(_MAX_RESPONSE_BYTES + 1)
            trace = response.headers.get('X-Tps-trace-ID', '')
    except urllib.error.HTTPError as error:
        failed = True
        with error:
            if 400 <= error.code < 500:
                try:
                    body = error.read(_MAX_RESPONSE_BYTES + 1)
                except (OSError, HTTPException):
                    pass
    except (OSError, ValueError, HTTPException):
        failed = True

    # Raise after leaving the exception handler so raw transport errors cannot
    # remain attached to the safe error as its exception context.
    if failed and not body:
        raise QQNotifyError("QQ notification request failed")
    if len(body) > _MAX_RESPONSE_BYTES:
        raise QQNotifyError("QQ notification response exceeded the size limit")

    result = None
    try:
        result = json.loads(body.decode("utf-8"))
    except (UnicodeError, ValueError, RecursionError):
        pass
    if not isinstance(result, dict):
        raise QQNotifyError("QQ notification response was invalid")
    if result.get('code') in (40034004, 40035009, 40035010):
        raise _ImageRejected("QQ could not transfer the image")
    if failed or result.get("code", 0) != 0:
        raise QQNotifyError("QQ notification was rejected by the API")
    return result, trace


def _upload_raid_image(token: str, jpeg: bytes) -> tuple[str, str]:
    """Upload a private QQ Markdown material. No group message is sent here."""
    md5 = hashlib.md5(jpeg, usedforsecurity=False).hexdigest()
    prepared = _request_json(_MATERIAL_URL + '/prepare', {
        'file_name': 'team-raid.jpg', 'file_size': len(jpeg), 'content_type': 'image/jpeg',
        'md5': md5, 'sha1': hashlib.sha1(jpeg, usedforsecurity=False).hexdigest(),
    }, token=token)
    upload_id = prepared.get('upload_id')
    url = prepared.get('presigned_url')
    if (not isinstance(upload_id, str) or not upload_id or not isinstance(url, str)
            or not re.fullmatch(r'https://[a-zA-Z0-9.-]+\.myqcloud\.com/[^\s]+', url)):
        raise QQNotifyError('Invalid QQ image upload ticket')

    # COS only needs the signed URL and the exact declared MIME type, never the bot token.
    etag = ''
    try:
        request = urllib.request.Request(url, data=jpeg, method='PUT', headers={'Content-Type': 'image/jpeg'})
        with urllib.request.urlopen(request, timeout=_REQUEST_TIMEOUT_SECONDS) as response:
            etag = response.headers.get('ETag', '').strip('"').lower()
    except urllib.error.HTTPError as error:
        error.close()
    except (OSError, ValueError, HTTPException):
        pass
    if etag != md5:
        raise QQNotifyError('QQ image upload was not confirmed')
    material = _request_json(_MATERIAL_URL + '/complete', {'upload_id': upload_id, 'md5': md5}, token=token)
    image_id = material.get('image_id')
    if not isinstance(image_id, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,256}', image_id):
        raise QQNotifyError('Invalid QQ image identifier')
    url = material.get('url')
    if not isinstance(url, str) or not re.fullmatch(r'qqbot-media://image/v1/[a-zA-Z0-9._~%+=/-]+', url):
        url = ''  # Still release a valid image ID when its Markdown reference is unusable.
    return image_id, url


class QQGroupNotifier:
    """Cache bot tokens and send each requested notification once, without retries."""

    def __init__(self, app_id: str, app_secret: str, group_openid: str):
        self._app_id = app_id
        self._app_secret = app_secret
        self._group_url = "https://api.bot.qq.com/v2/groups/" + urllib.parse.quote(group_openid, safe="")
        self._token = ""
        self._refresh_at = 0.0
        self._token_lock = asyncio.Lock()
        self._token_task: asyncio.Task[str] | None = None
        self._message_sequences = count(1)
        self._closed = False

    async def _access_token(self) -> str:
        if self._token_task is None or self._token_task.done():
            self._token_task = asyncio.create_task(self._fetch_access_token())
            # A cancelled caller must not cancel the still-running HTTP thread
            # or release its lock. Keep this task shared until it finishes.
            # Retrieve failures even if all its original callers have cancelled.
            self._token_task.add_done_callback(
                lambda task: task.exception() if not task.cancelled() else None
            )
        return await asyncio.shield(self._token_task)

    async def _fetch_access_token(self) -> str:
        async with self._token_lock:
            if self._closed:
                raise QQNotifyError("QQ notifier is closed")
            if self._token and monotonic() < self._refresh_at:
                return self._token

            requested_at = monotonic()
            response = await asyncio.to_thread(
                _request_json,
                _TOKEN_URL,
                {"appId": self._app_id, "clientSecret": self._app_secret},
            )
            if self._closed:
                raise QQNotifyError("QQ notifier is closed")
            token = response.get("access_token")
            expiry = response.get("expires_in")
            lifetime = 0.0
            if not isinstance(expiry, bool):
                try:
                    lifetime = float(expiry)
                except (TypeError, ValueError, OverflowError):
                    pass
            if (
                not isinstance(token, str)
                or not token
                or len(token) > 4096
                or any(character.isspace() or not character.isprintable() for character in token)
                or not math.isfinite(lifetime)
                or lifetime <= 0
            ):
                raise QQNotifyError("QQ access token response was invalid")

            self._token = token
            # Reserve ten percent of short token lifetimes, capped at a minute.
            # Count the HTTP request duration against the token lifetime.
            self._refresh_at = requested_at + lifetime - min(60.0, lifetime * 0.1)
            return token

    async def notify_qr_ready(
        self, task_id: str, user_name: str, *, refreshed: bool = False,
        expires_at_ms: float | None = None, member_openid: str = '',
    ) -> None:
        _validate_member(member_openid)
        token = await self._access_token()
        if expires_at_ms is not None and time() * 1000 >= expires_at_ms:
            raise QQNotifyError('QR code expired before notification')
        prefix = '' if member_openid else f'{_notification_name(user_name)}，'
        content = (
            f"{prefix}二维码已经刷新啦！快打开登录页面扫新的码吧～"
            if refreshed else f"{prefix}你的二维码准备好啦！快打开登录页面扫码吧～"
        )
        await asyncio.to_thread(self._send_message, content, token=token, member_openid=member_openid)

    async def notify_task_finished(
        self, task_id: str, user_name: str, *, status: str,
        error_code: str | None = None, secret_realm_completed: bool = False,
        member_openid: str = '',
        main_task: MainTask = 'daily',
        team_raid_mode: TeamRaidMode = 'ten_tails',
        raid_already_running: bool = False,
        raid_card_completed: bool = False,
        raid_settlement: bytes | None = None,
    ) -> None:
        if status not in {"completed", "failed", "expired"}:
            return

        _validate_member(member_openid)

        prefix = '' if member_openid else f'{_notification_name(user_name)}，'
        options = {'mainTask': main_task, 'teamRaidMode': team_raid_mode}
        if status == "completed" and main_task == 'team_raid' and raid_already_running:
            result = EXISTING_RAID_MESSAGE
        elif status == "completed" and main_task == 'team_raid' and raid_card_completed:
            result = RAID_CARD_COMPLETED_MESSAGE
        elif status == "completed":
            result = task_message(options, status, '决斗场周胜任务结束啦！辛苦啦～'
                                  if main_task == 'arena_weekly' else '日常任务全部搞定啦！辛苦啦～')
        elif status == "expired":
            result = "这次任务超时啦，重新申请后再试一次吧～"
        elif main_task == "daily" and error_code == "daily_timeout" and secret_realm_completed:
            result = "秘境探险已成功结算至少一次。本次日常运行时间已用完，剩余挑战券数量未确认。"
        else:
            safe_code = error_code if error_code in SAFE_RUN_ERRORS else "unexpected_error"
            result = "这次任务超时啦。" if safe_code.endswith("_timeout") else "这次任务没能完成。"
            result += task_message(options, safe_code, SAFE_RUN_ERRORS[safe_code])

        token = await self._access_token()
        content = f'{prefix}{result}'
        completed_raid = (
            main_task == 'team_raid' and status == 'completed'
            and not raid_already_running and not raid_card_completed
        )
        if completed_raid and raid_settlement:
            # Keep upload, send and cleanup in one worker. Cancelling to_thread cannot
            # interrupt a running HTTP request, so the worker must own the material.
            cancelled = Event()
            try:
                await asyncio.to_thread(self._send_raid_result, task_id, content, token, member_openid,
                                        raid_settlement, cancelled)
            except asyncio.CancelledError:
                cancelled.set()
                raise
        else:
            await asyncio.to_thread(self._send_message, content, token=token, member_openid=member_openid)
            if completed_raid:
                logger.info('Task %s: 团本结果未附结算图，仅发送结果文字', task_id, extra={'backend_only': True})

    def _send_raid_result(self, task_id: str, content: str, token: str, member_openid: str,
                          jpeg: bytes, cancelled: Event) -> None:
        try:
            image_id, url = _upload_raid_image(token, jpeg)
        except QQNotifyError:
            image_id, url = '', ''
        try:
            if not url:
                logger.warning('Task %s: QQ 结算图上传失败，仅发送结果文字', task_id, extra={'backend_only': True})
            elif not cancelled.is_set():
                try:
                    trace = self._send_message(content, token=token, member_openid=member_openid, image_url=url)
                    # 只记录平台排查用的请求编号，不写群、成员、素材地址或消息正文。
                    trace = trace if re.fullmatch(r'[a-zA-Z0-9_-]{1,64}', trace) else '-'
                    logger.info('Task %s: QQ 已受理团本图文消息，结算图 %d 字节，trace_id=%s',
                                task_id, len(jpeg), trace, extra={'backend_only': True})
                    return
                except _ImageRejected:
                    logger.warning('Task %s: QQ 拒绝转存结算图，仅发送结果文字', task_id, extra={'backend_only': True})

            # A timed-out /messages request may already be visible. Never resend it.
            if not cancelled.is_set():
                self._send_message(content, token=token, member_openid=member_openid)
        finally:
            # QQ keeps a copy in the sent message. Release only this task's temporary material.
            if image_id:
                try:
                    _request_json(f'{_MATERIAL_URL}/{image_id}/delete', token=token, method='DELETE')
                except QQNotifyError:
                    logger.warning('Task %s: QQ 结算图素材清理失败', task_id, extra={'backend_only': True})

    def _send_message(self, content: str, *, token: str, member_openid: str = '', image_url: str = '') -> str:
        payload = {'msg_seq': next(self._message_sequences)}
        if member_openid or image_url:
            mention = f'<qqbot-at-user id="{member_openid}" /> ' if member_openid else ''
            markdown = {'content': mention + _markdown_text(content)}
            if image_url:
                # 部分手机 QQ 在省略宽高时只显示图片说明「团本结算」。
                width, height = RAID_FRAME_SIZE
                markdown['content'] += f'\n![团本结算 #{width}px #{height}px]({image_url})'
                markdown['force_verify_image_resource'] = True
            payload.update({'msg_type': 2, 'markdown': markdown})
        else:
            payload.update({'msg_type': 0, 'content': content})
        response, trace = _request_with_trace(self._group_url + '/messages', payload, token=token)
        if image_url and not response.get('id'):
            raise QQNotifyError('QQ raid result delivery was not confirmed')
        return trace

    async def close(self) -> None:
        # A cancelled notification may still have a shielded HTTP request.
        # Closing must not wait for its lock or retain a late token response.
        self._closed = True
        self._token = ""
        self._refresh_at = 0.0
