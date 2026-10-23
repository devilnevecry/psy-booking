"""Shared helpers for handlers."""

import html
import logging

from aiogram import Bot

logger = logging.getLogger(__name__)


async def safe_send(
    bot: Bot,
    chat_id: int,
    text: str,
    parse_mode: str | None = None,
) -> None:
    """Send a message and swallow delivery errors.

    A user may have blocked the bot or deleted the chat; that must never
    break the main booking flow.
    """
    try:
        await bot.send_message(chat_id, text, parse_mode=parse_mode)
    except Exception as exc:  # noqa: BLE001 - notification must never fail the flow
        logger.warning("Failed to send message to %s: %s", chat_id, exc)


async def safe_send_many(
    bot: Bot,
    chat_ids: tuple[int, ...],
    text: str,
    parse_mode: str | None = None,
) -> None:
    """Send a notification to every configured admin without failing the main flow."""
    for chat_id in chat_ids:
        await safe_send(bot, chat_id, text, parse_mode=parse_mode)


def web_contact(booking: dict) -> str:
    """Escaped contact line of a website client (they have no Telegram account we can message)."""
    parts = [booking.get("name") or "Без имени", booking.get("phone"), booking.get("social")]
    return " · ".join(html.escape(str(part)) for part in parts if part)


def client_label(booking: dict) -> str:
    """Clickable Telegram profile for bot clients, contact details for website clients."""
    if booking.get("tg_id") is not None:
        return user_link(booking["tg_id"], booking.get("name"))
    return "🌐 " + web_contact(booking)


def user_link(tg_id: int, name: str | None) -> str:
    """Build an HTML link that opens a Telegram user's profile."""
    display_name = html.escape(name or "Без имени")
    return f'<a href="tg://user?id={tg_id}">{display_name}</a>'
