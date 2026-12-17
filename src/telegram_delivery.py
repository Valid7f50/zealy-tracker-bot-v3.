"""Reliable Telegram delivery for queued Zealy notifications.

The module uses only Python's standard library. Failed messages stay in the
persistent queue and receive an exponential retry time.
"""

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class TelegramSendError(Exception):
    """Telegram rejected a send or the request could not be completed."""

    def __init__(self, message, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


def _telegram_request(token, chat_id, text, timeout=20):
    if not token or not chat_id:
        raise TelegramSendError("Telegram bot token or chat ID is missing")

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = urlencode({
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode("utf-8")
    request = Request(url, data=payload, headers={
        "Content-Type": "application/x-www-form-urlencoded",
        "User-Agent": "ZealyTrackerBotV3/1.0",
    })

    try:
        with urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8")
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        retry_after = None
        try:
            error_data = json.loads(body)
            retry_after = (error_data.get("parameters") or {}).get("retry_after")
        except (ValueError, AttributeError):
            pass
        raise TelegramSendError(
            f"Telegram HTTP {exc.code}", retry_after=retry_after
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise TelegramSendError(f"Telegram request failed: {type(exc).__name__}") from exc

    try:
        data = json.loads(body)
    except ValueError as exc:
        raise TelegramSendError("Telegram returned invalid JSON") from exc

    if not data.get("ok"):
        parameters = data.get("parameters") or {}
        raise TelegramSendError(
            f"Telegram API error: {data.get('description', 'unknown error')}",
            retry_after=parameters.get("retry_after"),
        )

    result = data.get("result") or {}
    message_id = result.get("message_id")
    if message_id is None:
        raise TelegramSendError("Telegram response did not include a message ID")
    return message_id


async def send_telegram_message(token, chat_id, text, timeout=20):
    """Send one message without blocking the asyncio event loop."""
    return await asyncio.to_thread(
        _telegram_request, token, chat_id, text, timeout
    )


def _parse_utc(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def retry_delay(attempts, retry_after=None, base_seconds=30, max_seconds=3600):
    """Return exponential backoff, honoring Telegram's retry_after when given."""
    if retry_after is not None:
        try:
            return max(1, min(int(retry_after), 86400))
        except (TypeError, ValueError):
            pass
    exponent = max(0, min(int(attempts) - 1, 10))
    return min(base_seconds * (2 ** exponent), max_seconds)


async def deliver_pending_notifications(
    pending,
    token,
    chat_id,
    now=None,
    sender=send_telegram_message,
):
    """Deliver due pending notifications and mutate their queue records.

    Returns counts only; message text and credentials are never logged.
    A record is marked sent only after Telegram returns a message ID.
    """
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)

    counts = {"sent": 0, "failed": 0, "skipped": 0}
    for item in list(pending.values()):
        if item.get("status") != "pending":
            counts["skipped"] += 1
            continue

        try:
            due_at = _parse_utc(item.get("next_attempt_at", now.isoformat()))
        except (TypeError, ValueError):
            # A malformed retry timestamp must not strand a queued message.
            due_at = now
        if due_at > now:
            counts["skipped"] += 1
            continue

        try:
            message_id = await sender(token, chat_id, item["message"])
        except Exception as exc:
            attempts = int(item.get("attempts", 0)) + 1
            item["attempts"] = attempts
            delay = retry_delay(attempts, getattr(exc, "retry_after", None))
            item["next_attempt_at"] = (now + timedelta(seconds=delay)).isoformat()
            item["last_error"] = str(exc)[:300]
            item["status"] = "pending"
            counts["failed"] += 1
        else:
            item["status"] = "sent"
            item["sent_at"] = now.isoformat()
            item["telegram_message_id"] = message_id
            item.pop("last_error", None)
            counts["sent"] += 1

    return counts
