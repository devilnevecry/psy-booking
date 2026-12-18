"""Privacy operations: consent retention, erasure and notification cleanup.

All functions are safe to call repeatedly. Personal data is never written to
logs or error messages.
"""

import logging
import re
import sqlite3
import time
from datetime import date as date_cls
from datetime import datetime, timedelta
from typing import Any

from bot import db

logger = logging.getLogger(__name__)

MAX_SEEN_RETENTION_DAYS = 7


def prune_max_seen(path: str, now_ts: int | None = None) -> int:
    """Drop MAX dedup markers older than a week (spool replay window)."""
    cutoff = int(now_ts or time.time()) - MAX_SEEN_RETENTION_DAYS * 86400
    return db.prune_meta_seen(path, cutoff)


REF_PATTERN = re.compile(r"^[A-Z2-9]{6}$")
NUMERIC_PATTERN = re.compile(r"^\d+$")


class AmbiguousTarget(Exception):
    """The identifier matches more than one booking/user."""

    def __init__(self, matches: list[str]):
        self.matches = matches
        super().__init__("ambiguous erase target")


def _parse_iso_date(value: Any) -> date_cls | None:
    try:
        return date_cls.fromisoformat(str(value).strip())
    except (TypeError, ValueError):
        return None


def _parse_timestamp(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).strip())
    except (TypeError, ValueError):
        return None


def purge_telegram_pii(
    path: str,
    retention_days: int,
    now: datetime | None = None,
) -> dict[str, int]:
    """Anonymise old bookings of every channel and delete stale profiles.

    - only bookings whose consultation date is older than ``retention_days``
      are anonymised (the slot history itself is kept);
    - missing/invalid dates are skipped, never guessed;
    - a profile (Telegram user or VK/MAX ``channel_users`` row) is deleted only
      when it has no bookings on/after the cutoff;
    - future and recent bookings keep the identifier and the name.

    Returns ``{"bookings": n, "users": n}``.
    """
    if retention_days < 0:
        raise ValueError("retention_days must not be negative")

    moment = now or datetime.now()
    cutoff = (moment - timedelta(days=retention_days)).date()
    stamp = moment.isoformat(timespec="seconds")

    connection = db._connect(path)
    try:
        rows = connection.execute(
            "SELECT id, tg_id, date, source, channel, channel_user_id, pii_purged_at "
            "FROM bookings"
        ).fetchall()

        purge_ids: list[int] = []
        purge_user_ids: set[int] = set()
        keep_user_ids: set[int] = set()
        has_invalid_date: set[int] = set()
        purge_channels: set[tuple[str, str]] = set()
        keep_channels: set[tuple[str, str]] = set()

        for row in rows:
            booking_date = _parse_iso_date(row["date"])
            tg_id = row["tg_id"]
            channel = (row["channel"] or "").lower()
            channel_user_id = str(row["channel_user_id"] or "")
            channel_key = (channel, channel_user_id) if channel and channel_user_id else None
            if booking_date is None:
                if tg_id is not None:
                    has_invalid_date.add(int(tg_id))
                if channel_key:
                    keep_channels.add(channel_key)
                continue
            if booking_date >= cutoff:
                if tg_id is not None:
                    keep_user_ids.add(int(tg_id))
                if channel_key:
                    keep_channels.add(channel_key)
            elif row["pii_purged_at"] is None and (
                tg_id is not None or channel_key is not None
            ):
                purge_ids.append(int(row["id"]))
                if tg_id is not None:
                    purge_user_ids.add(int(tg_id))
                if channel_key and channel_key not in keep_channels:
                    purge_channels.add(channel_key)

        users = connection.execute(
            "SELECT tg_id, created_at FROM users"
        ).fetchall()

        delete_user_ids: list[int] = []
        for user in users:
            tg_id = int(user["tg_id"])
            if tg_id in keep_user_ids or tg_id in has_invalid_date:
                continue
            if tg_id in purge_user_ids:
                delete_user_ids.append(tg_id)
                continue
            created = _parse_timestamp(user["created_at"])
            # No bookings at all: remove only when the profile itself is old.
            if created is not None and created.date() < cutoff:
                delete_user_ids.append(tg_id)

        channel_users = connection.execute(
            "SELECT channel, user_id, created_at FROM channel_users"
        ).fetchall()
        delete_channel_users: list[tuple[str, str]] = []
        for user in channel_users:
            key = (str(user["channel"]), str(user["user_id"]))
            if key in keep_channels:
                continue
            if key in purge_channels:
                delete_channel_users.append(key)
                continue
            created = _parse_timestamp(user["created_at"])
            if created is not None and created.date() < cutoff:
                delete_channel_users.append(key)

        with connection:
            for booking_id in purge_ids:
                connection.execute(
                    """
                    UPDATE bookings
                    SET tg_id = NULL,
                        channel_user_id = NULL,
                        client_name = NULL,
                        client_surname = NULL,
                        phone = NULL,
                        social = NULL,
                        meeting_id = NULL,
                        meeting_url = NULL,
                        meeting_error = NULL,
                        link_error = NULL,
                        proof_hash = NULL, proof_file_id = NULL, pii_purged_at = ?
                    WHERE id = ? AND pii_purged_at IS NULL
                    """,
                    (stamp, booking_id),
                )
            for booking_id in purge_ids:
                connection.execute(
                    "UPDATE admin_events SET text = ? WHERE booking_id = ?",
                    (f"Запись №{booking_id} · данные удалены", booking_id),
                )
            for tg_id in delete_user_ids:
                connection.execute("DELETE FROM users WHERE tg_id = ?", (tg_id,))
            for channel, user_id in delete_channel_users:
                connection.execute(
                    "DELETE FROM channel_users WHERE channel = ? AND user_id = ?",
                    (channel, user_id),
                )

        return {
            "bookings": len(purge_ids),
            "users": len(delete_user_ids) + len(delete_channel_users),
        }
    finally:
        connection.close()


def find_erase_matches(path: str, raw_value: str) -> list[str]:
    """Resolve ``ref``/``id``/``tg_id`` to a list of unambiguous targets.

    Supported explicit prefixes: ``ref:ABC123``, ``id:42``, ``tg:42``.
    Without a prefix an all-digit value may match both a booking id and a
    Telegram id — such a request is reported as ambiguous and changes nothing.
    """
    value = (raw_value or "").strip()
    if not value:
        return []

    prefix = ""
    if ":" in value:
        prefix, value = value.split(":", 1)
        prefix = prefix.lower().strip()
        value = value.strip()
        if prefix not in {"ref", "id", "tg"}:
            return []

    matches: list[str] = []
    if prefix in {"", "ref"}:
        candidate = value.upper()
        if REF_PATTERN.fullmatch(candidate):
            booking = db.get_booking_by_ref(path, candidate)
            if booking:
                matches.append(f"ref:{candidate}")
    if prefix in {"", "id"} or prefix in {"", "tg"}:
        if NUMERIC_PATTERN.fullmatch(value):
            number = int(value)
            if prefix in {"", "id"} and db.get_booking(path, number):
                matches.append(f"id:{number}")
            if prefix in {"", "tg"} and db.get_user(path, number):
                matches.append(f"tg:{number}")
    return matches


def resolve_erase_target(path: str, raw_value: str) -> str:
    """Return one target (``ref:``/``id:``/``tg:``) or raise AmbiguousTarget."""
    matches = find_erase_matches(path, raw_value)
    if len(matches) != 1:
        raise AmbiguousTarget(matches)
    return matches[0]


def erase_target(
    path: str,
    target: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Erase one resolved target. Raises AmbiguousTarget when not unique.

    Returns ``{"kind", "bookings": [...], "web_booking": bool}``.
    """
    kind, _, value = target.partition(":")
    booking_ids: list[int] = []
    web_booking = False

    if kind == "ref":
        booking = db.get_booking_by_ref(path, value.upper())
        if not booking:
            raise AmbiguousTarget([])
        if booking["tg_id"] is not None:
            booking_ids = db.delete_telegram_user(path, int(booking["tg_id"]), now)
        else:
            booking_ids = [int(booking["id"])]
            web_booking = booking["source"] == "web"
            db.erase_booking_pii(path, int(booking["id"]), now)
    elif kind == "id":
        booking = db.get_booking(path, int(value))
        if not booking:
            raise AmbiguousTarget([])
        if booking["tg_id"] is not None:
            booking_ids = db.delete_telegram_user(path, int(booking["tg_id"]), now)
        else:
            booking_ids = [int(booking["id"])]
            web_booking = booking["source"] == "web"
            db.erase_booking_pii(path, int(booking["id"]), now)
    elif kind == "tg":
        booking_ids = db.delete_telegram_user(path, int(value), now)
    else:
        raise AmbiguousTarget([])

    return {"kind": kind, "bookings": booking_ids, "web_booking": web_booking}


async def cleanup_due_messages(
    bot: Any,
    path: str,
    retention_days: int,
    now: datetime | None = None,
    max_attempts: int = 3,
    limit: int = 20,
) -> dict[str, int]:
    """Try to delete old booking notifications, then neutralise their text.

    Telegram only allows a bot to delete/edit its own messages for a limited
    time (currently 48 hours). After ``max_attempts`` the message is marked as
    failed and is not retried. Error text never includes message content.
    """
    moment = now or datetime.now()
    cutoff = (moment - timedelta(days=retention_days)).date().isoformat()
    rows = db.notifications_due(path, cutoff, int(moment.timestamp()), limit)
    stats = {"deleted": 0, "replaced": 0, "failed": 0}

    for row in rows:
        chat_id = int(row["chat_id"])
        message_id = int(row["message_id"])
        booking_id = int(row["booking_id"])
        try:
            await bot.delete_message(chat_id=chat_id, message_id=message_id)
        except Exception as delete_error:  # noqa: BLE001 - Telegram API is best-effort
            try:
                await bot.edit_message_text(
                    chat_id=chat_id,
                    message_id=message_id,
                    text=f"Запись №{booking_id} · данные удалены",
                )
            except Exception as edit_error:  # noqa: BLE001
                kind = type(delete_error).__name__
                if kind == "TelegramBadRequest":
                    kind = "delete_not_allowed"
                db.notification_failed(
                    path,
                    int(row["id"]),
                    int(row["attempts"]),
                    kind,
                    max_attempts=max_attempts,
                    now=moment,
                )
                stats["failed"] += 1
                logger.info(
                    "Notification cleanup failed for booking %s after %s attempt(s)",
                    booking_id,
                    int(row["attempts"]) + 1,
                )
                continue
            db.notification_replaced(path, int(row["id"]), moment)
            stats["replaced"] += 1
        else:
            db.notification_deleted(path, int(row["id"]), moment)
            stats["deleted"] += 1

    return stats


def database_error_is_operational(exc: BaseException) -> bool:
    """Small helper used by handlers to distinguish expected DB errors."""
    return isinstance(exc, sqlite3.Error)
