"""Website integration (reference implementation, stdlib only).

The website (PHP) reads and writes the SAME SQLite file as the bot, so there is
one source of truth for schedule and bookings:

* availability  = working windows (``availability``) cut into SLOT_MINUTES slots,
                  minus active bookings from ANY source (Telegram or website);
* booking       = one INSERT guarded by the unique index
                  ``idx_bookings_active_slot (date, time) WHERE status='active'``;
                  Telegram and website therefore cannot take the same slot;
* notification  = row in ``outbox``; the bot delivers it to the psychologist.

``public_html/api/*.php`` implement exactly the same rules; this module is the
tested reference (tests/test_web.py) and powers the local dev server.
"""

import html
import secrets
import sqlite3
import time
from datetime import datetime, timedelta
from typing import Any

from bot import config, db, slots

REF_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
TS = "%Y-%m-%dT%H:%M:%S"  # same format as db._now()


class SlotTaken(Exception):
    """The slot was taken by another booking (any source)."""


class SlotGone(Exception):
    """The slot does not exist (any more) or has already started."""


def _times_for(
    connection: sqlite3.Connection, date: str, now: datetime
) -> list[str]:
    """All slot start times for a date (booked ones included), without past ones."""
    earliest = None
    today = now.date().isoformat()
    if date < today:
        return []
    if date == today:
        earliest = now.hour * 60 + now.minute + config.MIN_LEAD_MINUTES

    times: list[str] = []
    seen: set[str] = set()
    rows = connection.execute(
        "SELECT start, end FROM availability WHERE date = ? ORDER BY start, end",
        (date,),
    ).fetchall()
    for row in rows:
        for slot in slots.generate_possible_times(row["start"], row["end"], config.SLOT_MINUTES):
            if slot in seen:
                continue
            if earliest is not None and slots._parse_time(slot) <= earliest:
                continue
            seen.add(slot)
            times.append(slot)
    return sorted(times)


def _revision(connection: sqlite3.Connection) -> int:
    row = connection.execute("SELECT value FROM meta WHERE key = 'rev'").fetchone()
    return int(row["value"]) if row else 1


def public_availability(path: str, now: datetime | None = None) -> dict[str, Any]:
    """What the website may show: times and free/taken. No personal data, ever."""
    now = now or datetime.now()
    days_ahead = int(db.get_meta(path, "days_ahead", str(config.DAYS_AHEAD)) or config.DAYS_AHEAD)
    connection = db._connect(path)
    try:
        rev = _revision(connection)
        days: dict[str, list[dict[str, Any]]] = {}
        for offset in range(days_ahead):
            date = (now.date() + timedelta(days=offset)).isoformat()
            times = _times_for(connection, date, now)
            if not times:
                continue
            booked = {
                row["time"]
                for row in connection.execute(
                    "SELECT time FROM bookings WHERE date = ? AND status = 'active'", (date,)
                )
            }
            days[date] = [{"t": t, "free": t not in booked} for t in times]
        return {"rev": rev, "serverTime": now.strftime(TS), "days": days}
    finally:
        connection.close()


def _new_ref(connection: sqlite3.Connection) -> str:
    for _ in range(10):
        ref = "".join(secrets.choice(REF_ALPHABET) for _ in range(6))
        if not connection.execute("SELECT 1 FROM bookings WHERE ref = ?", (ref,)).fetchone():
            return ref
    raise RuntimeError("could not allocate booking ref")


def book_from_web(
    path: str,
    date: str,
    time_: str,
    fields: dict[str, Any],
    idem_key: str,
    consent_version: str,
    notify_chats: tuple[int | str, ...] = (),
    now: datetime | None = None,
) -> dict[str, Any]:
    """Atomically reserve a slot for a website visitor.

    Either everything is stored (booking + outbox rows) or nothing is.
    Raises SlotGone / SlotTaken. A repeated ``idem_key`` returns the original booking.

    Reference implementation retained for tests and the local dev server:
    production website booking is disabled (410), bookings are created by
    the bots via ``db.create_booking`` / ``db.create_channel_booking``.
    """
    now = now or datetime.now()
    connection = db._connect(path)
    connection.isolation_level = None  # explicit transaction control
    try:
        connection.execute("BEGIN IMMEDIATE")  # take the write lock first
        try:
            dup = connection.execute(
                "SELECT id, ref FROM bookings WHERE idem_key = ?", (idem_key,)
            ).fetchone()
            if dup:
                connection.execute("COMMIT")
                return {"id": dup["id"], "ref": dup["ref"], "duplicate": True}

            if time_ not in _times_for(connection, date, now):
                raise SlotGone()

            ref = _new_ref(connection)
            stamp = now.strftime(TS)
            try:
                cursor = connection.execute(
                    """
                    INSERT INTO bookings
                        (tg_id, date, time, status, created_at, source, client_name,
                         client_surname, phone, social, lang, ref, idem_key,
                         consent_version, consent_at)
                    VALUES (NULL, ?, ?, 'active', ?, 'web', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        date, time_, stamp,
                        fields.get("name"), fields.get("surname"),
                        fields.get("phone"), fields.get("social"),
                        fields.get("lang", "ru"), ref, idem_key,
                        consent_version, stamp,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise SlotTaken() from exc  # unique index: slot already has an active booking

            booking_id = int(cursor.lastrowid)
            created = int(time.time())
            for chat in notify_chats:
                connection.execute(
                    "INSERT INTO outbox (booking_id, chat_id, created_at, next_attempt_at) "
                    "VALUES (?, ?, ?, ?)",
                    (booking_id, str(chat), created, created),
                )
            connection.execute("COMMIT")
            return {"id": booking_id, "ref": ref, "duplicate": False}
        except BaseException:
            connection.execute("ROLLBACK")
            raise
    finally:
        connection.close()


def hit_rate_limit(path: str, bucket: str, limit: int, window_seconds: int = 600) -> bool:
    """Count a hit; return True when the caller is over the limit."""
    window = int(time.time()) // window_seconds
    connection = db._connect(path)
    try:
        with connection:
            connection.execute(
                "INSERT OR IGNORE INTO rate_limit (bucket, window, hits) VALUES (?, ?, 0)",
                (bucket, window),
            )
            connection.execute(
                "UPDATE rate_limit SET hits = hits + 1 WHERE bucket = ? AND window = ?",
                (bucket, window),
            )
            hits = connection.execute(
                "SELECT hits FROM rate_limit WHERE bucket = ? AND window = ?", (bucket, window)
            ).fetchone()["hits"]
        return hits > limit
    finally:
        connection.close()


# --------------------------------------------------------------------- outbox
def outbox_due(path: str, limit: int = 20) -> list[dict[str, Any]]:
    connection = db._connect(path)
    try:
        rows = connection.execute(
            """
            SELECT o.id AS outbox_id, o.chat_id, o.attempts, b.id, b.ref, b.date, b.time,
                   b.client_name, b.client_surname, b.phone, b.social, b.lang,
                   b.pii_purged_at
            FROM outbox AS o JOIN bookings AS b ON b.id = o.booking_id
            WHERE o.sent_at IS NULL AND o.next_attempt_at <= ?
            ORDER BY o.id LIMIT ?
            """,
            (int(time.time()), limit),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def outbox_ok(path: str, outbox_id: int) -> None:
    connection = db._connect(path)
    try:
        with connection:
            connection.execute(
                "UPDATE outbox SET sent_at = ?, last_error = NULL WHERE id = ?",
                (int(time.time()), outbox_id),
            )
    finally:
        connection.close()


def outbox_fail(path: str, outbox_id: int, attempts: int, error: str, base: int = 10) -> None:
    from bot.redact import redact_text

    delay = min(base * (2 ** min(attempts, 7)), 900)  # exponential backoff, max 15 min
    connection = db._connect(path)
    try:
        with connection:
            connection.execute(
                "UPDATE outbox SET attempts = attempts + 1, next_attempt_at = ?, last_error = ? "
                "WHERE id = ?",
                (int(time.time()) + delay, redact_text(error)[:200], outbox_id),
            )
    finally:
        connection.close()


def outbox_stats(path: str) -> dict[str, int]:
    connection = db._connect(path)
    try:
        row = connection.execute(
            "SELECT COUNT(*) AS c, MIN(created_at) AS o FROM outbox WHERE sent_at IS NULL"
        ).fetchone()
        return {
            "pending": row["c"],
            "oldest_age_s": int(time.time()) - row["o"] if row["o"] else 0,
        }
    finally:
        connection.close()


def render_notification(row: dict[str, Any]) -> str:
    """HTML message for the psychologist. All user input is escaped."""
    e = lambda value: html.escape(str(value)) if value else "—"  # noqa: E731
    label = slots.format_date_label(row["date"])
    if row.get("pii_purged_at"):
        return f"🌐 Запись №{row['id']} ({label}, {row['time']}): личные данные уже удалены."
    return (
        "🌐 <b>Новая запись с сайта</b>\n\n"
        f"Имя: {e(row['client_name'])}\n"
        f"Фамилия: {e(row['client_surname'])}\n"
        f"Телефон: {e(row['phone'])}\n"
        f"Соцсеть: {e(row['social'])}\n"
        f"Дата: {label} ({row['date']})\n"
        f"Время: {row['time']}\n"
        f"Запись №{row['id']} · код {row['ref']}\n\n"
        "Отмена: «/admin» → «📆 Расписание» → дата."
    )


# ------------------------------------------------------------------ retention
def purge_web_pii(path: str, retention_days: int, now: datetime | None = None) -> int:
    """Erase personal fields of website bookings older than ``retention_days``."""
    now = now or datetime.now()
    cutoff = (now - timedelta(days=retention_days)).date().isoformat()
    connection = db._connect(path)
    try:
        with connection:
            cursor = connection.execute(
                """
                UPDATE bookings
                SET client_name = NULL, client_surname = NULL, phone = NULL,
                    social = NULL, pii_purged_at = ?
                WHERE source = 'web' AND date < ? AND pii_purged_at IS NULL
                """,
                (now.strftime(TS), cutoff),
            )
            connection.execute(
                "DELETE FROM rate_limit WHERE window < ?", (int(time.time()) // 600 - 144,)
            )
        return cursor.rowcount
    finally:
        connection.close()
