"""Shared helpers for handlers."""

import asyncio
import html
import logging

from aiogram import Bot

from bot import channels, db

logger = logging.getLogger(__name__)


async def safe_send(
    bot: Bot,
    chat_id: int,
    text: str,
    parse_mode: str | None = None,
    booking_id: int | None = None,
    kind: str = "booking",
) -> None:
    """Send a message and swallow delivery errors.

    A user may have blocked the bot or deleted the chat; that must never
    break the main booking flow. When ``booking_id`` is given, the returned
    message id is stored so the notification can be cleaned up later.
    """
    try:
        sent = await bot.send_message(chat_id, text, parse_mode=parse_mode)
        if booking_id is not None and getattr(sent, "message_id", None):
            await asyncio.to_thread(
                db.record_telegram_message,
                db_path(),
                booking_id,
                chat_id,
                int(sent.message_id),
                kind,
            )
    except Exception as exc:  # noqa: BLE001 - notification must never fail the flow
        logger.warning("Failed to send message to %s: %s", chat_id, exc)


def db_path() -> str:
    """Late import keeps this helper free of handler/config import cycles."""
    from bot.config import DB_PATH

    return DB_PATH


async def safe_send_many(
    bot: Bot,
    chat_ids: tuple[int, ...],
    text: str,
    parse_mode: str | None = None,
    booking_id: int | None = None,
    kind: str = "booking",
) -> None:
    """Send a notification to every configured admin without failing the main flow."""
    for chat_id in chat_ids:
        await safe_send(
            bot,
            chat_id,
            text,
            parse_mode=parse_mode,
            booking_id=booking_id,
            kind=kind,
        )


def web_contact(booking: dict) -> str:
    """Escaped contact line of a website client (they have no Telegram account we can message)."""
    if booking.get("pii_purged_at"):
        return "данные удалены"
    parts = [booking.get("name") or "Без имени", booking.get("phone"), booking.get("social")]
    return " · ".join(html.escape(str(part)) for part in parts if part)


def booking_channel(booking: dict) -> str:
    """Resolve the channel for rows written before the ``channel`` column existed."""
    channel = (booking.get("channel") or "").strip().lower()
    if channel:
        return channel
    return "telegram" if booking.get("tg_id") is not None else "web"


def client_label(booking: dict) -> str:
    """Clickable Telegram profile, channel mention, or website contact details."""
    if booking.get("pii_purged_at"):
        return "🗑 данные удалены"
    channel = booking_channel(booking)
    if channel == "telegram" and booking.get("tg_id") is not None:
        return user_link(booking["tg_id"], booking.get("name") or booking.get("display_name"))
    if channel in ("vk", "max"):
        name = html.escape(str(booking.get("display_name") or booking.get("client_name") or "Без имени"))
        label = channels.label(channel)
        return f"{label}: {name} (ID {html.escape(str(booking.get('channel_user_id') or '—'))})"
    return "🌐 " + web_contact(booking)


async def notify_client(
    bot: Bot,
    booking: dict,
    text: str,
    *,
    kind: str = "booking",
) -> bool:
    """Send a client notification in the channel the booking came from."""
    channel = booking_channel(booking)
    if channel == "web":
        return False
    if channel == "telegram" and booking.get("tg_id") is not None:
        await safe_send(bot, int(booking["tg_id"]), text, booking_id=int(booking["id"]), kind=kind)
        return True
    user_id = str(booking.get("channel_user_id") or "")
    if not user_id:
        return False
    try:
        await channels.send(channel, user_id, text, telegram_bot=bot)
        return True
    except channels.ChannelError as exc:
        logger.warning("Client notification via %s failed: %s", channel, exc)
        db.add_admin_event(
            db_path(),
            "channel_error",
            "⚠️ <b>Не удалось написать клиенту</b>\n\n"
            f"Канал: {channels.label(channel)}\n"
            f"ID в канале: {html.escape(user_id)}\n"
            f"Причина: {html.escape(channels.plain(str(exc)))[:160]}",
            booking_id=int(booking["id"]),
        )
        return False


def user_link(tg_id: int, name: str | None) -> str:
    """Build an HTML link that opens a Telegram user's profile."""
    display_name = html.escape(name or "Без имени")
    return f'<a href="tg://user?id={tg_id}">{display_name}</a>'
