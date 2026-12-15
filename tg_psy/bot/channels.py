"""Outgoing messages to the three booking channels: Telegram, VK, MAX.

The rest of the code builds transport-neutral buttons::

    {"label": "10:00", "payload": "time|2026-11-01|10:00"}
    {"label": "Открыть", "url": "https://..."}

and this module converts them to the native keyboard of each platform.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import ssl
from typing import Any

import aiohttp

from bot import config, db, redact

logger = logging.getLogger(__name__)

CHANNEL_LABELS = {
    "telegram": "Telegram",
    "vk": "VK",
    "max": "MAX",
    "web": "сайт",
}

Button = dict[str, Any]

_TAG_RE = re.compile(r"</?(?:b|strong|i|em|u|code|pre|a)(?:\s[^>]*)?>", re.IGNORECASE)


class ChannelError(Exception):
    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__(message)
        self.retryable = retryable


def label(channel: str | None) -> str:
    return CHANNEL_LABELS.get((channel or "").lower(), channel or "—")


def plain(text: str) -> str:
    """VK and MAX do not render Telegram HTML: strip the few tags we use."""
    import html

    return html.unescape(_TAG_RE.sub("", text or ""))


def is_enabled(channel: str) -> bool:
    if channel == "telegram":
        return bool(config.BOT_TOKEN)
    if channel == "vk":
        return bool(config.VK_TOKEN and config.VK_GROUP_ID)
    if channel == "max":
        return bool(config.MAX_TOKEN)
    return False


async def send(
    channel: str,
    user_id: str,
    text: str,
    buttons: list[list[Button]] | None = None,
    *,
    telegram_bot: Any = None,
    session: aiohttp.ClientSession | None = None,
) -> int | None:
    """Send one message. Raises :class:`ChannelError` on failure.

    Returns the platform message id when it is available.
    """
    channel = (channel or "").lower()
    if channel == "telegram":
        return await _send_telegram(telegram_bot, user_id, text, buttons)
    if channel == "vk":
        return await _send_vk(user_id, text, buttons, session)
    if channel == "max":
        return await _send_max(user_id, text, buttons, session)
    raise ChannelError(f"unknown channel: {channel}", retryable=False)


async def send_admin_texts(bot: Any, text: str) -> tuple[bool, str]:
    """Broadcast an HTML admin notification to all ``ADMIN_IDS`` via Telegram.

    Returns ``(delivered_any, last_error_class)``. Single delivery path for
    admin notifications (scheduler admin events; the outbox loop in main
    still sends per-chat rows itself because it must record message ids).
    """
    if bot is None or not config.ADMIN_IDS:
        return False, "no admins configured"
    delivered = False
    last_error = ""
    for admin_id in config.ADMIN_IDS:
        try:
            await bot.send_message(admin_id, text, parse_mode="HTML", disable_web_page_preview=True)
            delivered = True
        except Exception as exc:  # noqa: BLE001 - one blocked admin must not stop the rest
            last_error = redact.redact_text(exc.__class__.__name__)
    return delivered, last_error


async def deliver_queued(
    path: str,
    channel: str,
    *,
    telegram_bot: Any = None,
    session: aiohttp.ClientSession | None = None,
) -> int:
    """Send due outbound_messages for one channel; return how many went out."""
    sent = 0
    for message in db.due_channel_messages(path, channel):
        try:
            await send(channel, str(message["user_id"]), message["text"],
                       telegram_bot=telegram_bot, session=session)
        except ChannelError as exc:
            if exc.retryable:
                db.channel_message_failed(path, int(message["id"]), int(message["attempts"]), str(exc))
            else:
                logger.warning("Outbound message %s dropped: %s", message["id"], str(exc)[:120])
                db.channel_message_failed(
                    path, int(message["id"]), int(message["attempts"]), str(exc), drop=True
                )
        except Exception as exc:  # noqa: BLE001 - delivery must not kill the loop
            db.channel_message_failed(
                path, int(message["id"]), int(message["attempts"]), redact.redact_text(str(exc))
            )
        else:
            db.channel_message_sent(path, int(message["id"]))
            sent += 1
    return sent


# ------------------------------------------------------------------ telegram
async def _send_telegram(bot: Any, user_id: str, text: str, buttons) -> int | None:
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    if bot is None:
        raise ChannelError("telegram bot is not available", retryable=False)

    markup = None
    if buttons:
        rows = []
        for row in buttons:
            cells = []
            for button in row:
                if button.get("url"):
                    cells.append(InlineKeyboardButton(text=button["label"], url=button["url"]))
                else:
                    cells.append(
                        InlineKeyboardButton(
                            text=button["label"], callback_data=str(button["payload"])
                        )
                    )
            rows.append(cells)
        markup = InlineKeyboardMarkup(inline_keyboard=rows)

    try:
        sent = await bot.send_message(int(user_id), text, reply_markup=markup,
                                     parse_mode="HTML", disable_web_page_preview=True)
    except Exception as exc:  # noqa: BLE001 - aiogram exception hierarchy is broad
        retryable = "blocked" not in str(exc).lower() and "chat not found" not in str(exc).lower()
        raise ChannelError(f"telegram: {exc.__class__.__name__}", retryable=retryable) from exc
    return int(getattr(sent, "message_id", 0) or 0) or None


# ------------------------------------------------------------------------ VK
def vk_keyboard(buttons: list[list[Button]]) -> str:
    rows = []
    for row in buttons:
        cells = []
        for button in row:
            if button.get("url"):
                cells.append(
                    {
                        "action": {
                            "type": "open_link",
                            "label": str(button["label"])[:40],
                            "link": button["url"],
                        }
                    }
                )
            else:
                cells.append(
                    {
                        "action": {
                            "type": "callback",
                            "label": str(button["label"])[:40],
                            "payload": json.dumps({"a": str(button["payload"])}),
                        },
                        "color": button.get("color", "secondary"),
                    }
                )
        rows.append(cells)
    return json.dumps({"inline": True, "buttons": rows}, ensure_ascii=False)


async def _send_vk(
    user_id: str,
    text: str,
    buttons: list[list[Button]] | None,
    session: aiohttp.ClientSession | None,
) -> int | None:
    if not config.VK_TOKEN:
        raise ChannelError("VK_GROUP_TOKEN is not set", retryable=False)
    data = {
        "user_id": str(user_id),
        "message": plain(text),
        "random_id": str(int.from_bytes(os.urandom(6), "big")),
        "access_token": config.VK_TOKEN,
        "v": config.VK_API_VERSION,
    }
    if buttons:
        data["keyboard"] = vk_keyboard(buttons)

    own_session = session is None
    session = session or aiohttp.ClientSession()
    try:
        async with session.post(
            f"{config.VK_API_BASE}/messages.send", data=data,
            timeout=aiohttp.ClientTimeout(total=20),
        ) as response:
            payload = await response.json(content_type=None)
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        raise ChannelError(f"vk: {exc.__class__.__name__}", retryable=True) from exc
    finally:
        if own_session:
            await session.close()

    if isinstance(payload, dict) and payload.get("error"):
        error = payload["error"]
        code = int(error.get("error_code") or 0)
        # 901/902: the user forbids messages / is not a member — retrying is useless.
        retryable = code not in (901, 902, 903, 5)
        raise ChannelError(f"vk {code}: {str(error.get('error_msg'))[:80]}", retryable=retryable)
    result = (payload or {}).get("response")
    return int(result) if isinstance(result, int) else None


# ----------------------------------------------------------------------- MAX
def max_keyboard(buttons: list[list[Button]]) -> dict[str, Any]:
    rows = []
    for row in buttons:
        cells = []
        for button in row:
            if button.get("url"):
                cells.append({"type": "link", "text": str(button["label"])[:64], "url": button["url"]})
            else:
                cells.append({"type": "callback", "text": str(button["label"])[:64],
                              "payload": str(button["payload"])})
        rows.append(cells)
    return {"type": "inline_keyboard", "payload": {"buttons": rows}}


async def _send_max(
    user_id: str,
    text: str,
    buttons: list[list[Button]] | None,
    session: aiohttp.ClientSession | None,
) -> int | None:
    if not config.MAX_TOKEN:
        raise ChannelError("MAX_BOT_TOKEN is not set", retryable=False)
    body: dict[str, Any] = {"text": plain(text), "notify": True}
    if buttons:
        body["attachments"] = [max_keyboard(buttons)]

    own_session = session is None
    kwargs: dict[str, Any] = {}
    if own_session and config.MAX_CA_BUNDLE:
        context = ssl.create_default_context(cafile=config.MAX_CA_BUNDLE)
        kwargs["connector"] = aiohttp.TCPConnector(ssl=context)
    session = session or aiohttp.ClientSession(**kwargs)
    try:
        async with session.post(
            f"{config.MAX_API_BASE}/messages",
            params={"user_id": str(user_id)},
            json=body,
            headers={"Authorization": config.MAX_TOKEN},
            timeout=aiohttp.ClientTimeout(total=20),
        ) as response:
            raw = await response.text()
            status = response.status
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        raise ChannelError(f"max: {exc.__class__.__name__}", retryable=True) from exc
    finally:
        if own_session:
            await session.close()

    if status == 401:
        raise ChannelError("max 401: token rejected", retryable=False)
    if status == 429 or status >= 500:
        raise ChannelError(f"max {status}", retryable=True)
    if status >= 400:
        raise ChannelError(f"max {status}: {raw[:80]}", retryable=False)
    try:
        payload = json.loads(raw)
    except ValueError:
        return None
    message = payload.get("message") if isinstance(payload, dict) else None
    mid = (message or {}).get("body", {}).get("mid") or (message or {}).get("mid")
    return int(mid) if str(mid or "").isdigit() else None


def max_session() -> aiohttp.ClientSession:
    """Session for MAX API calls, honouring the optional extra CA bundle."""
    kwargs: dict[str, Any] = {}
    if config.MAX_CA_BUNDLE:
        kwargs["connector"] = aiohttp.TCPConnector(
            ssl=ssl.create_default_context(cafile=config.MAX_CA_BUNDLE)
        )
    return aiohttp.ClientSession(**kwargs)
