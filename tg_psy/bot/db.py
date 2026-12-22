"""SQLite data access layer.

Every public function receives a database path as its first argument and
opens/closes its own connection.
"""

import sqlite3
import time
from datetime import date as date_cls
from datetime import datetime
from typing import Any

from bot import config

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    tg_id INTEGER PRIMARY KEY,
    name TEXT,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS availability (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT,
    start TEXT,
    end TEXT
);

CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tg_id INTEGER,
    date TEXT,
    time TEXT,
    status TEXT DEFAULT 'active',
    created_at TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_bookings_active_slot
    ON bookings (date, time)
    WHERE status = 'active';
"""


def _connect(path: str) -> sqlite3.Connection:
    """Open a connection. The file is shared with the website (PHP), so use WAL
    and wait for locks instead of failing."""
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 10000")
    connection.execute("PRAGMA journal_mode = WAL")
    return connection


def _now() -> str:
    """Timestamp in the site's time zone (the DB stores local wall-clock time)."""
    return config.now_local().isoformat(timespec="seconds")


def _parse_time(value: str) -> int:
    """Convert an ``HH:MM`` string to minutes since midnight."""
    try:
        hours_text, minutes_text = value.split(":")
        hours = int(hours_text)
        minutes = int(minutes_text)
    except (AttributeError, ValueError) as exc:
        raise ValueError(f"Invalid time: {value!r}") from exc

    if not 0 <= hours < 24 or not 0 <= minutes < 60:
        raise ValueError(f"Invalid time: {value!r}")

    return hours * 60 + minutes


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return dict(row)


_WEB_COLUMNS = {
    "source": "TEXT DEFAULT 'telegram'",
    "client_name": "TEXT",
    "client_surname": "TEXT",
    "phone": "TEXT",
    "social": "TEXT",
    "lang": "TEXT",
    "ref": "TEXT",
    "idem_key": "TEXT",
    "consent_version": "TEXT",
    "consent_at": "TEXT",
    "pii_purged_at": "TEXT",
    "channel": "TEXT DEFAULT 'telegram'",
    "channel_user_id": "TEXT",
    "meeting_state": "TEXT",
    "meeting_id": "TEXT",
    "meeting_url": "TEXT",
    "meeting_created_at": "TEXT",
    "meeting_claimed_at": "TEXT",
    "meeting_attempts": "INTEGER NOT NULL DEFAULT 0",
    "meeting_next_attempt_at": "INTEGER NOT NULL DEFAULT 0",
    "meeting_error": "TEXT",
    "link_sent_at": "TEXT",
    "link_error": "TEXT",
    "link_attempts": "INTEGER NOT NULL DEFAULT 0",
    "link_next_attempt_at": "INTEGER NOT NULL DEFAULT 0",
    "format": "TEXT",
    "reminder24_sent_at": "TEXT",
    "meeting_cancelled_at": "TEXT",
    "payment_state": "TEXT",
    "payment_prepay_amount": "INTEGER",
    "hold_until": "INTEGER",
    "replaced_by": "INTEGER",
    "proof_hash": "TEXT",
    "proof_file_id": "TEXT",
    "receipt_issued_at": "TEXT",
}

_USER_COLUMNS = {
    "consent_version": "TEXT",
    "consent_at": "TEXT",
}

_WEB_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
INSERT OR IGNORE INTO meta (key, value) VALUES ('rev', '1');

-- Metadata of booking notifications sent by the bot. Needed to delete or
-- neutralise them after the retention period. Never stores message text.
CREATE TABLE IF NOT EXISTS telegram_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    booking_id INTEGER,
    chat_id TEXT NOT NULL,
    message_id INTEGER NOT NULL,
    kind TEXT,
    sent_at TEXT NOT NULL,
    cleanup_due_at INTEGER,
    deleted_at TEXT,
    replaced_at TEXT,
    failed_at TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    UNIQUE (chat_id, message_id)
);
CREATE INDEX IF NOT EXISTS idx_telegram_messages_pending
    ON telegram_messages (deleted_at, replaced_at, failed_at, next_attempt_at);

CREATE UNIQUE INDEX IF NOT EXISTS idx_bookings_idem ON bookings (idem_key);
CREATE UNIQUE INDEX IF NOT EXISTS idx_bookings_ref ON bookings (ref);

CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    booking_id INTEGER NOT NULL,
    chat_id TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at INTEGER NOT NULL,
    sent_at INTEGER,
    last_error TEXT,
    UNIQUE (booking_id, chat_id)
);

CREATE TABLE IF NOT EXISTS rate_limit (
    bucket TEXT NOT NULL,
    window INTEGER NOT NULL,
    hits INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (bucket, window)
);

-- One row per client of a non-Telegram channel (VK / MAX) or any future channel.
-- Telegram users keep living in ``users`` for backwards compatibility.
CREATE TABLE IF NOT EXISTS channel_users (
    channel TEXT NOT NULL,
    user_id TEXT NOT NULL,
    name TEXT,
    consent_version TEXT,
    consent_at TEXT,
    created_at TEXT,
    PRIMARY KEY (channel, user_id)
);

-- Administrative events for the Telegram admin chat (meeting created / failed,
-- link delivered / not delivered, channel errors). Delivered by the bot loop.
CREATE TABLE IF NOT EXISTS admin_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    booking_id INTEGER,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at INTEGER NOT NULL,
    sent_at INTEGER,
    failed_at TEXT,
    last_error TEXT
);
CREATE INDEX IF NOT EXISTS idx_admin_events_pending
    ON admin_events (sent_at, next_attempt_at);
CREATE INDEX IF NOT EXISTS idx_bookings_channel
    ON bookings (channel, channel_user_id);

-- Clients waiting for a specific taken slot to free up.
CREATE TABLE IF NOT EXISTS waitlist (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel TEXT NOT NULL,
    user_id TEXT NOT NULL,
    name TEXT,
    date TEXT NOT NULL,
    time TEXT NOT NULL,
    created_at TEXT,
    notified_at TEXT,
    UNIQUE (channel, user_id, date, time)
);

-- Outbound client messages queued for transports (24h reminders,
-- waitlist notifications). Drained by each channel's own loop.
CREATE TABLE IF NOT EXISTS outbound_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel TEXT NOT NULL,
    user_id TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at TEXT,
    sent_at TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at INTEGER NOT NULL DEFAULT 0,
    last_error TEXT
);
CREATE INDEX IF NOT EXISTS idx_outbound_due
    ON outbound_messages (channel, sent_at, next_attempt_at);


-- Revision counter: bumped by ANY writer (bot, website, manual sqlite3) whenever
-- what visitors can see changes. The website uses it to order responses.
CREATE TRIGGER IF NOT EXISTS rev_availability_i AFTER INSERT ON availability
BEGIN UPDATE meta SET value = CAST(value AS INTEGER) + 1 WHERE key = 'rev'; END;
CREATE TRIGGER IF NOT EXISTS rev_availability_d AFTER DELETE ON availability
BEGIN UPDATE meta SET value = CAST(value AS INTEGER) + 1 WHERE key = 'rev'; END;
CREATE TRIGGER IF NOT EXISTS rev_availability_u AFTER UPDATE ON availability
BEGIN UPDATE meta SET value = CAST(value AS INTEGER) + 1 WHERE key = 'rev'; END;
CREATE TRIGGER IF NOT EXISTS rev_bookings_i AFTER INSERT ON bookings
BEGIN UPDATE meta SET value = CAST(value AS INTEGER) + 1 WHERE key = 'rev'; END;
CREATE TRIGGER IF NOT EXISTS rev_bookings_u AFTER UPDATE OF status ON bookings
BEGIN UPDATE meta SET value = CAST(value AS INTEGER) + 1 WHERE key = 'rev'; END;
"""


def _migrate(connection: sqlite3.Connection) -> None:
    """Idempotent, additive migration for website bookings. Never drops data."""
    existing = {row["name"] for row in connection.execute("PRAGMA table_info(bookings)")}
    for column, ddl in _WEB_COLUMNS.items():
        if column not in existing:
            connection.execute(f"ALTER TABLE bookings ADD COLUMN {column} {ddl}")
    existing_users = {row["name"] for row in connection.execute("PRAGMA table_info(users)")}
    for column, ddl in _USER_COLUMNS.items():
        if column not in existing_users:
            connection.execute(f"ALTER TABLE users ADD COLUMN {column} {ddl}")
    connection.executescript(_WEB_SCHEMA)
    connection.execute("""CREATE INDEX IF NOT EXISTS pending_holds ON bookings(hold_until)
                          WHERE status='active' AND payment_state='awaiting_prepay'""")
    connection.execute("""CREATE INDEX IF NOT EXISTS hold_history
                          ON bookings(channel, channel_user_id, created_at)""")
    # Older databases were created before admin_events had a give-up marker.
    existing_events = {row["name"] for row in connection.execute("PRAGMA table_info(admin_events)")}
    if "failed_at" not in existing_events:
        connection.execute("ALTER TABLE admin_events ADD COLUMN failed_at TEXT")
    # Backfill channel identity for pre-existing rows. Idempotent.
    connection.execute(
        "UPDATE bookings SET channel = 'web' "
        "WHERE source = 'web' AND tg_id IS NULL AND (channel IS NULL OR channel = 'telegram')"
    )
    connection.execute(
        "UPDATE bookings SET channel_user_id = CAST(tg_id AS TEXT) "
        "WHERE tg_id IS NOT NULL AND (channel_user_id IS NULL OR channel_user_id = '')"
    )


def init_db(path: str) -> None:
    """Create tables and indexes if they do not exist (and migrate older files)."""
    connection = _connect(path)
    try:
        connection.executescript(_SCHEMA)
        _migrate(connection)
        connection.commit()
    finally:
        connection.close()


def set_meta(path: str, key: str, value: object) -> None:
    connection = _connect(path)
    try:
        with connection:
            connection.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )
    finally:
        connection.close()


def get_meta(path: str, key: str, default: str | None = None) -> str | None:
    connection = _connect(path)
    try:
        row = connection.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default
    finally:
        connection.close()


def upsert_user(path: str, tg_id: int, name: str) -> None:
    connection = _connect(path)
    try:
        with connection:
            connection.execute(
                """
                INSERT INTO users (tg_id, name, created_at)
                VALUES (?, ?, ?)
                ON CONFLICT(tg_id) DO UPDATE SET name = excluded.name
                """,
                (tg_id, name, _now()),
            )
    finally:
        connection.close()


def get_user(path: str, tg_id: int) -> dict[str, Any] | None:
    connection = _connect(path)
    try:
        row = connection.execute(
            "SELECT tg_id, name, created_at, consent_version, consent_at "
            "FROM users WHERE tg_id = ?",
            (tg_id,),
        ).fetchone()
        return _row_to_dict(row)
    finally:
        connection.close()


def set_user_consent(path: str, tg_id: int, version: str, accepted_at: str | None = None) -> None:
    """Record consent (version + timestamp) for an existing or new user."""
    stamp = accepted_at or _now()
    connection = _connect(path)
    try:
        with connection:
            connection.execute(
                """
                INSERT INTO users (tg_id, name, created_at, consent_version, consent_at)
                VALUES (?, NULL, ?, ?, ?)
                ON CONFLICT(tg_id) DO UPDATE SET
                    consent_version = excluded.consent_version,
                    consent_at = excluded.consent_at
                """,
                (tg_id, stamp, version, stamp),
            )
    finally:
        connection.close()


def has_consent(path: str, tg_id: int, version: str) -> bool:
    """True only when the user accepted the *current* consent version."""
    user = get_user(path, tg_id)
    return bool(
        user
        and user.get("consent_version") == version
        and user.get("consent_at")
    )


def add_availability(path: str, date: str, start: str, end: str) -> None:
    """Add a working window. Raises ``ValueError`` for an invalid range."""
    if _parse_time(start) >= _parse_time(end):
        raise ValueError("start must be earlier than end")

    connection = _connect(path)
    try:
        with connection:
            connection.execute(
                "INSERT INTO availability (date, start, end) VALUES (?, ?, ?)",
                (date, start, end),
            )
    finally:
        connection.close()


def clear_availability(path: str, date: str) -> None:
    connection = _connect(path)
    try:
        with connection:
            connection.execute(
                "DELETE FROM availability WHERE date = ?",
                (date,),
            )
    finally:
        connection.close()


def get_availability(path: str, date: str) -> list[tuple[str, str]]:
    connection = _connect(path)
    try:
        rows = connection.execute(
            """
            SELECT start, end
            FROM availability
            WHERE date = ?
            ORDER BY start, end
            """,
            (date,),
        ).fetchall()
        return [(row["start"], row["end"]) for row in rows]
    finally:
        connection.close()


def _can_reserve(connection, date, time, fmt, require_window):
    from bot.slots import available_times

    windows = connection.execute(
        "SELECT start, end FROM availability WHERE date = ?", (date,)
    ).fetchall()
    busy = connection.execute(
        "SELECT time, format FROM bookings WHERE date = ? AND status = 'active'", (date,)
    ).fetchall()
    if not require_window and not windows:
        # Imports and historical records need no published schedule.
        from bot.ics import FORMAT_DURATIONS
        from bot.slots import _parse_time
        start = _parse_time(time)
        end = start + FORMAT_DURATIONS.get(fmt, config.SLOT_MINUTES)
        return all(
            _parse_time(row["time"]) >= end or
            _parse_time(row["time"]) + FORMAT_DURATIONS.get(row["format"], config.SLOT_MINUTES) <= start
            for row in busy
        )
    return time in available_times(
        windows, busy, date, config.now_local(), config.SLOT_MINUTES, config.MIN_LEAD_MINUTES, fmt
    )


UNPAID = ("awaiting_prepay", "awaiting_final", "prepay_submitted", "final_submitted")


HOLD_SECONDS = 15 * 60
MAX_HOLDS_PER_HOUR = 3
LIMIT_NOTICE = "За час можно создать или перенести до трёх неоплаченных броней. Попробуйте позже."


def _timestamp():
    return int(config.now_local().timestamp())


def _limit_reached(connection, channel, user_id):
    # Keep cancelled and moved attempts in the rolling window.
    # created_at stores naive site-local time and SQLite parses that string as
    # UTC, so the cutoff must be derived the same way; using _timestamp() here
    # would shift the window by the machine's UTC offset.
    cutoff = connection.execute(
        "SELECT CAST(strftime('%s', ?) AS INTEGER) - 3600",
        (config.now_local().isoformat(timespec="seconds"),),
    ).fetchone()[0]
    return connection.execute(
        """SELECT count(*) FROM bookings WHERE channel=? AND channel_user_id=?
           AND hold_until IS NOT NULL AND CAST(strftime('%s', created_at) AS INTEGER) > ?""",
        (channel, str(user_id), cutoff),
    ).fetchone()[0] >= MAX_HOLDS_PER_HOUR


def hold_limit_reached(path, channel, user_id):
    connection = _connect(path)
    try:
        return _limit_reached(connection, channel, user_id)
    finally:
        connection.close()


def _expire_holds(connection):
    now = _timestamp()
    rows = connection.execute(
        """SELECT id, channel, channel_user_id, date, time FROM bookings
           WHERE status='active' AND payment_state='awaiting_prepay' AND hold_until <= ?""",
        (now,),
    ).fetchall()
    for row in rows:
        connection.execute("UPDATE bookings SET status='cancelled' WHERE id=?", (row["id"],))
        connection.execute(
            """INSERT INTO outbound_messages(channel, user_id, text, created_at)
               VALUES (?, ?, ?, ?)""",
            (row["channel"], row["channel_user_id"],
             f"Бронь №{row['id']} на {row['date']} в {row['time']} снята. "
             "За 15 минут предоплата не подтверждена. Если уже оплатили, "
             "свяжитесь с администратором и не платите повторно. Иначе выберите новое время.",
             _now()),
        )
    return len(rows)


def expire_holds(path):
    connection = _connect(path)
    try:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            return _expire_holds(connection)
    finally:
        connection.close()


def _start_hold(connection, booking_id):
    connection.execute(
        "UPDATE bookings SET hold_until=? WHERE id=? AND payment_state='awaiting_prepay'",
        (_timestamp() + HOLD_SECONDS, booking_id),
    )


def _has_debt(connection, channel, user_id):
    return connection.execute(
        """SELECT 1 FROM bookings WHERE status = 'active'
           AND ((channel = ? AND channel_user_id = ?) OR (? = 'telegram' AND tg_id = ?))
           AND payment_state IN (?, ?, ?, ?) LIMIT 1""",
        (channel, str(user_id), channel, user_id, *UNPAID),
    ).fetchone() is not None


def create_booking(
    path: str,
    tg_id: int,
    date: str,
    time: str,
    *,
    format: str | None = None,
    payment_state: str | None = None,
    payment_prepay_amount: int | None = None,
    require_window: bool = False,
) -> int | None:
    """Create an active booking.

    Returns the booking id, or ``None`` when the slot is already taken
    or when the user already has an active booking with unpaid payment.
    """
    connection = _connect(path)
    try:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            _expire_holds(connection)
            if _limit_reached(connection, "telegram", tg_id):
                return None
            if _has_debt(connection, "telegram", tg_id):
                return None
            if not _can_reserve(connection, date, time, format, require_window):
                return None
            cursor = connection.execute(
                """
                INSERT INTO bookings
                    (tg_id, date, time, status, created_at, source, channel, channel_user_id, format,
                     payment_state, payment_prepay_amount)
                VALUES (?, ?, ?, 'active', ?, 'telegram', 'telegram', ?, ?, ?, ?)
                """,
                (
                    tg_id,
                    date,
                    time,
                    _now(),
                    str(tg_id),
                    format,
                    payment_state or "awaiting_prepay",
                    payment_prepay_amount,
                ),
            )
            _start_hold(connection, cursor.lastrowid)
        return int(cursor.lastrowid)
    except sqlite3.IntegrityError:
        return None
    finally:
        connection.close()


def cancel_booking(path: str, booking_id: int) -> bool:
    """Cancel an active booking. Returns ``True`` when a row was changed."""
    connection = _connect(path)
    try:
        with connection:
            cursor = connection.execute(
                """
                UPDATE bookings
                SET status = 'cancelled'
                WHERE id = ? AND status = 'active'
                """,
                (booking_id,),
            )
        return cursor.rowcount > 0
    finally:
        connection.close()


def cancel_booking_with_meeting(path: str, booking_id: int) -> tuple[bool, str | None]:
    """Cancel an active booking and its Telemost meeting if exists.
    Returns (success, meeting_id or None).
    """
    connection = _connect(path)
    try:
        with connection:
            # Get meeting_id before cancelling
            row = connection.execute(
                "SELECT meeting_id FROM bookings WHERE id = ? AND status = 'active'",
                (booking_id,),
            ).fetchone()
            meeting_id = row["meeting_id"] if row else None
            
            cursor = connection.execute(
                """
                UPDATE bookings
                SET status = 'cancelled'
                WHERE id = ? AND status = 'active'
                """,
                (booking_id,),
            )
            success = cursor.rowcount > 0
        return success, meeting_id
    finally:
        connection.close()


def get_booking(path: str, booking_id: int) -> dict[str, Any] | None:
    connection = _connect(path)
    try:
        row = connection.execute(
            """
            SELECT b.id, b.tg_id, b.date, b.time, b.status, b.created_at,
                   COALESCE(u.name, b.client_name) AS name,
                   b.source, b.phone, b.social, b.ref, b.pii_purged_at, b.format, b.payment_state
            FROM bookings AS b
            LEFT JOIN users AS u ON u.tg_id = b.tg_id
            WHERE b.id = ?
            """,
            (booking_id,),
        ).fetchone()
        return _row_to_dict(row)
    finally:
        connection.close()


def get_bookings_for_date(path: str, date: str) -> list[dict[str, Any]]:
    """Return active bookings for a date, sorted by time."""
    connection = _connect(path)
    try:
        rows = connection.execute(
            """
            SELECT b.id, b.tg_id, b.date, b.time, b.status, b.created_at,
                   COALESCE(u.name, b.client_name) AS name,
                   b.source, b.phone, b.social, b.ref, b.pii_purged_at, b.format, b.payment_state
            FROM bookings AS b
            LEFT JOIN users AS u ON u.tg_id = b.tg_id
            WHERE b.date = ? AND b.status = 'active'
            ORDER BY b.time, b.id
            """,
            (date,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def get_user_bookings(path: str, tg_id: int) -> list[dict[str, Any]]:
    """Return all bookings of a user, newest first."""
    connection = _connect(path)
    try:
        rows = connection.execute(
            """
            SELECT b.id, b.tg_id, b.date, b.time, b.status, b.created_at,
                   COALESCE(u.name, b.client_name) AS name,
                   b.source, b.phone, b.social, b.ref, b.pii_purged_at, b.format, b.payment_state
            FROM bookings AS b
            LEFT JOIN users AS u ON u.tg_id = b.tg_id
            WHERE b.tg_id = ?
            ORDER BY b.created_at DESC, b.id DESC
            """,
            (tg_id,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def cancel_bookings_for_date(path: str, date: str) -> list[dict[str, Any]]:
    """Cancel every active booking for a date and return the cancelled rows."""
    connection = _connect(path)
    try:
        with connection:
            rows = connection.execute(
                """
                SELECT b.id, b.tg_id, b.date, b.time, b.status, b.created_at,
                       COALESCE(u.name, b.client_name) AS name,
                       b.source, b.phone, b.social, b.ref, b.pii_purged_at, b.format, b.payment_state
                FROM bookings AS b
                LEFT JOIN users AS u ON u.tg_id = b.tg_id
                WHERE b.date = ? AND b.status = 'active'
                ORDER BY b.time, b.id
                """,
                (date,),
            ).fetchall()
            connection.execute(
                """
                UPDATE bookings
                SET status = 'cancelled'
                WHERE date = ? AND status = 'active'
                """,
                (date,),
            )
        return [dict(row) for row in rows]
    finally:
        connection.close()


# --------------------------------------------------------------- privacy / erase
def get_booking_by_ref(path: str, ref: str) -> dict[str, Any] | None:
    connection = _connect(path)
    try:
        row = connection.execute(
            "SELECT id, tg_id, date, time, status, source, ref, pii_purged_at "
            "FROM bookings WHERE ref = ?",
            (ref,),
        ).fetchone()
        return _row_to_dict(row)
    finally:
        connection.close()


def get_booking_ids_for_user(path: str, tg_id: int) -> list[int]:
    connection = _connect(path)
    try:
        rows = connection.execute(
            "SELECT id FROM bookings WHERE tg_id = ? ORDER BY id", (tg_id,)
        ).fetchall()
        return [int(row["id"]) for row in rows]
    finally:
        connection.close()


def _neutralise_admin_events(connection: sqlite3.Connection, booking_ids: list[int]) -> None:
    """Replace admin-event texts of erased bookings with a neutral placeholder."""
    for booking_id in booking_ids:
        connection.execute(
            "UPDATE admin_events SET text = ? WHERE booking_id = ?",
            (f"Запись №{booking_id} · данные удалены", booking_id),
        )


def erase_booking_pii(path: str, booking_id: int, now: datetime | None = None) -> dict[str, Any] | None:
    """Erase personal fields of one booking and cancel it if still active.

    Keeps the slot history (date, time, status, ref) needed by the schedule.
    Returns the booking row as it was before erasure, or None when not found.
    """
    stamp = (now or datetime.now()).isoformat(timespec="seconds")
    connection = _connect(path)
    try:
        with connection:
            row = connection.execute(
                "SELECT id, tg_id, date, time, status, source, ref, pii_purged_at "
                "FROM bookings WHERE id = ?",
                (booking_id,),
            ).fetchone()
            if row is None:
                return None
            connection.execute(
                """
                UPDATE bookings
                SET tg_id = NULL, client_name = NULL, client_surname = NULL,
                    phone = NULL, social = NULL,
                    status = CASE WHEN status = 'active' THEN 'cancelled' ELSE status END,
                    proof_hash = NULL, proof_file_id = NULL, pii_purged_at = COALESCE(pii_purged_at, ?)
                WHERE id = ?
                """,
                (stamp, booking_id),
            )
            _neutralise_admin_events(connection, [booking_id])
        return dict(row)
    finally:
        connection.close()


def delete_telegram_user(path: str, tg_id: int, now: datetime | None = None) -> list[int]:
    """Erase a Telegram client's data, keeping only non-identifying slot history.

    Active bookings are cancelled first (there is nobody left to attend them),
    all personal fields and the Telegram id are removed, and the ``users`` row
    is deleted. Returns the affected booking ids.
    """
    stamp = (now or config.now_local()).isoformat(timespec="seconds")
    connection = _connect(path)
    try:
        with connection:
            rows = connection.execute(
                "SELECT id FROM bookings WHERE tg_id = ? ORDER BY id", (tg_id,)
            ).fetchall()
            booking_ids = [int(row["id"]) for row in rows]
            connection.execute(
                "UPDATE bookings SET status = 'cancelled' WHERE tg_id = ? AND status = 'active'",
                (tg_id,),
            )
            connection.execute(
                """
                UPDATE bookings
                SET tg_id = NULL, channel_user_id = NULL,
                    client_name = NULL, client_surname = NULL,
                    phone = NULL, social = NULL,
                    meeting_id = NULL, meeting_url = NULL,
                    meeting_error = NULL, link_error = NULL,
                    proof_hash = NULL, proof_file_id = NULL, pii_purged_at = COALESCE(pii_purged_at, ?)
                WHERE tg_id = ?
                """,
                (stamp, tg_id),
            )
            _neutralise_admin_events(connection, booking_ids)
            connection.execute("DELETE FROM users WHERE tg_id = ?", (tg_id,))
        return booking_ids
    finally:
        connection.close()


# ------------------------------------------------- notification metadata
def record_telegram_message(
    path: str,
    booking_id: int | None,
    chat_id: int | str,
    message_id: int,
    kind: str = "booking",
    now: datetime | None = None,
) -> None:
    """Remember a sent message so it can be removed after retention."""
    stamp = (now or datetime.now()).isoformat(timespec="seconds")
    connection = _connect(path)
    try:
        with connection:
            connection.execute(
                """
                INSERT INTO telegram_messages
                    (booking_id, chat_id, message_id, kind, sent_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(chat_id, message_id) DO NOTHING
                """,
                (booking_id, str(chat_id), int(message_id), kind, stamp),
            )
    finally:
        connection.close()


def queue_messages_for_bookings(path: str, booking_ids: list[int], due_at: int = 0) -> int:
    """Make tracked messages of these bookings due for immediate cleanup."""
    if not booking_ids:
        return 0
    connection = _connect(path)
    try:
        with connection:
            total = 0
            for booking_id in booking_ids:
                cursor = connection.execute(
                    "UPDATE telegram_messages SET cleanup_due_at = ?, next_attempt_at = 0 "
                    "WHERE booking_id = ? AND deleted_at IS NULL AND failed_at IS NULL",
                    (due_at, booking_id),
                )
                total += cursor.rowcount
        return total
    finally:
        connection.close()


def notifications_due(
    path: str,
    cutoff_date: str,
    now_ts: int,
    limit: int = 20,
) -> list[dict[str, Any]]:
    connection = _connect(path)
    try:
        rows = connection.execute(
            """
            SELECT m.id, m.booking_id, m.chat_id, m.message_id, m.attempts,
                   b.date
            FROM telegram_messages AS m
            JOIN bookings AS b ON b.id = m.booking_id
            WHERE m.deleted_at IS NULL AND m.replaced_at IS NULL
              AND m.failed_at IS NULL AND m.next_attempt_at <= ?
              AND (
                    (m.cleanup_due_at IS NOT NULL AND m.cleanup_due_at <= ?)
                    OR b.date < ?
                  )
            ORDER BY m.id LIMIT ?
            """,
            (now_ts, now_ts, cutoff_date, limit),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def _finish_notification(path: str, message_row_id: int, column: str, now: datetime) -> None:
    connection = _connect(path)
    try:
        with connection:
            connection.execute(
                f"UPDATE telegram_messages SET {column} = ?, last_error = NULL WHERE id = ?",
                (now.isoformat(timespec="seconds"), message_row_id),
            )
    finally:
        connection.close()


def notification_deleted(path: str, message_row_id: int, now: datetime | None = None) -> None:
    _finish_notification(path, message_row_id, "deleted_at", now or datetime.now())


def notification_replaced(path: str, message_row_id: int, now: datetime | None = None) -> None:
    _finish_notification(path, message_row_id, "replaced_at", now or datetime.now())


def notification_failed(
    path: str,
    message_row_id: int,
    attempts: int,
    error_kind: str,
    max_attempts: int = 3,
    now: datetime | None = None,
) -> None:
    """Record a failed cleanup attempt without ever storing message content."""
    moment = now or datetime.now()
    safe_error = (error_kind or "error")[:80]
    connection = _connect(path)
    try:
        with connection:
            if attempts + 1 >= max_attempts:
                connection.execute(
                    "UPDATE telegram_messages SET attempts = attempts + 1, "
                    "failed_at = ?, last_error = ? WHERE id = ?",
                    (moment.isoformat(timespec="seconds"), safe_error, message_row_id),
                )
            else:
                delay = 60 * (2 ** attempts)
                connection.execute(
                    "UPDATE telegram_messages SET attempts = attempts + 1, "
                    "next_attempt_at = ?, last_error = ? WHERE id = ?",
                    (int(moment.timestamp()) + delay, safe_error, message_row_id),
                )
    finally:
        connection.close()


def notification_stats(path: str) -> dict[str, int]:
    connection = _connect(path)
    try:
        row = connection.execute(
            "SELECT COUNT(*) AS pending FROM telegram_messages "
            "WHERE deleted_at IS NULL AND replaced_at IS NULL AND failed_at IS NULL"
        ).fetchone()
        failed = connection.execute(
            "SELECT COUNT(*) AS c FROM telegram_messages WHERE failed_at IS NOT NULL"
        ).fetchone()
        return {"pending": int(row["pending"]), "failed": int(failed["c"])}
    finally:
        connection.close()


# ------------------------------------------------------------ channel users
def get_channel_user(path: str, channel: str, user_id: str) -> dict[str, Any] | None:
    connection = _connect(path)
    try:
        row = connection.execute(
            "SELECT channel, user_id, name, consent_version, consent_at, created_at "
            "FROM channel_users WHERE channel = ? AND user_id = ?",
            (channel, str(user_id)),
        ).fetchone()
        return _row_to_dict(row)
    finally:
        connection.close()


def upsert_channel_user(path: str, channel: str, user_id: str, name: str | None) -> None:
    connection = _connect(path)
    try:
        with connection:
            connection.execute(
                """
                INSERT INTO channel_users (channel, user_id, name, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(channel, user_id) DO UPDATE SET
                    name = COALESCE(excluded.name, channel_users.name)
                """,
                (channel, str(user_id), name, _now()),
            )
    finally:
        connection.close()


def set_channel_consent(
    path: str,
    channel: str,
    user_id: str,
    version: str,
    accepted_at: str | None = None,
) -> None:
    stamp = accepted_at or _now()
    connection = _connect(path)
    try:
        with connection:
            connection.execute(
                """
                INSERT INTO channel_users
                    (channel, user_id, name, consent_version, consent_at, created_at)
                VALUES (?, ?, NULL, ?, ?, ?)
                ON CONFLICT(channel, user_id) DO UPDATE SET
                    consent_version = excluded.consent_version,
                    consent_at = excluded.consent_at
                """,
                (channel, str(user_id), version, stamp, stamp),
            )
    finally:
        connection.close()


def has_channel_consent(path: str, channel: str, user_id: str, version: str) -> bool:
    user = get_channel_user(path, channel, user_id)
    return bool(
        user and user.get("consent_version") == version and user.get("consent_at")
    )


# -------------------------------------------------------- bookings (channel)
def create_channel_booking(
    path: str,
    channel: str,
    user_id: str,
    date: str,
    time: str,
    *,
    name: str | None = None,
    lang: str = "ru",
    idem_key: str | None = None,
    consent_version: str | None = None,
    format: str | None = None,
    payment_state: str | None = None,
    payment_prepay_amount: int | None = None,
    require_window: bool = False,
) -> int | None:
    """Reserve an active slot for any channel. ``None`` when the slot is taken.

    The unique partial index ``idx_bookings_active_slot`` is the single
    guarantee: two channels cannot take the same time, even concurrently.
    """
    stamp = _now()
    connection = _connect(path)
    try:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            _expire_holds(connection)
            if _limit_reached(connection, channel, user_id):
                return None
            if _has_debt(connection, channel, user_id):
                return None
            if not _can_reserve(connection, date, time, format, require_window):
                return None
            cursor = connection.execute(
                """
                INSERT INTO bookings
                    (tg_id, date, time, status, created_at, source, client_name,
                     lang, ref, idem_key, consent_version, consent_at,
                     channel, channel_user_id, format, payment_state, payment_prepay_amount)
                VALUES (?, ?, ?, 'active', ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(user_id) if channel == "telegram" and str(user_id).isdigit() else None,
                    date,
                    time,
                    stamp,
                    channel,
                    name,
                    lang,
                    idem_key,
                    consent_version,
                    stamp if consent_version else None,
                    channel,
                    str(user_id),
                    format,
                    payment_state or "awaiting_prepay",
                    payment_prepay_amount,
                ),
            )
            _start_hold(connection, cursor.lastrowid)
        return int(cursor.lastrowid)
    except sqlite3.IntegrityError:
        return None
    finally:
        connection.close()


def get_channel_bookings(
    path: str, channel: str, user_id: str, active_only: bool = False
) -> list[dict[str, Any]]:
    connection = _connect(path)
    try:
        query = (
            "SELECT id, date, time, status, channel, channel_user_id, ref, format, "
            "meeting_url, payment_state "
            "FROM bookings WHERE channel = ? AND channel_user_id = ? "
        )
        if active_only:
            query += "AND status = 'active' "
        query += "ORDER BY date, time"
        rows = connection.execute(query, (channel, str(user_id))).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def get_booking_full(path: str, booking_id: int) -> dict[str, Any] | None:
    connection = _connect(path)
    try:
        row = connection.execute(
            """
            SELECT b.*, COALESCE(u.name, b.client_name, cu.name) AS display_name
            FROM bookings AS b
            LEFT JOIN users AS u ON u.tg_id = b.tg_id
            LEFT JOIN channel_users AS cu
                   ON cu.channel = b.channel AND cu.user_id = b.channel_user_id
            WHERE b.id = ?
            """,
            (booking_id,),
        ).fetchone()
        return _row_to_dict(row)
    finally:
        connection.close()


def find_booking(path: str, identifier: str) -> dict[str, Any] | None:
    """Find a booking by numeric id, by ref code, or by channel user id."""
    identifier = (identifier or "").strip()
    if not identifier:
        return None
    connection = _connect(path)
    try:
        if identifier.isdigit():
            row = connection.execute(
                "SELECT * FROM bookings WHERE id = ?", (int(identifier),)
            ).fetchone()
            if row:
                return dict(row)
            rows = connection.execute(
                "SELECT * FROM bookings WHERE channel_user_id = ? ORDER BY id DESC",
                (identifier,),
            ).fetchall()
            return dict(rows[0]) if len(rows) == 1 else None
        row = connection.execute(
            "SELECT * FROM bookings WHERE ref = ?", (identifier.upper(),)
        ).fetchone()
        return dict(row) if row else None
    finally:
        connection.close()


# -------------------------------------------------------------- meetings
def active_bookings_between(path: str, start: str, end: str) -> list[dict[str, Any]]:
    """Active bookings with ``start <= date <= end`` (inclusive ISO dates)."""
    connection = _connect(path)
    try:
        rows = connection.execute(
            """
            SELECT b.*, COALESCE(u.name, b.client_name, cu.name) AS display_name
            FROM bookings AS b
            LEFT JOIN users AS u ON u.tg_id = b.tg_id
            LEFT JOIN channel_users AS cu
                   ON cu.channel = b.channel AND cu.user_id = b.channel_user_id
            WHERE b.status = 'active' AND b.date >= ? AND b.date <= ?
            ORDER BY b.date, b.time, b.id
            """,
            (start, end),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def claim_meeting(path: str, booking_id: int, now_ts: int) -> bool:
    """Atomically take the right to create a meeting for this booking."""
    connection = _connect(path)
    try:
        with connection:
            cursor = connection.execute(
                """
                UPDATE bookings
                SET meeting_state = 'creating',
                    meeting_claimed_at = ?,
                    meeting_attempts = meeting_attempts + 1,
                    meeting_error = NULL
                WHERE id = ? AND status = 'active'
                  AND (meeting_state IS NULL
                       OR (meeting_state = 'failed' AND meeting_next_attempt_at <= ?))
                """,
                (_now(), booking_id, now_ts),
            )
        return cursor.rowcount > 0
    finally:
        connection.close()


def save_meeting(
    path: str, booking_id: int, meeting_id: str, join_url: str, now: datetime | None = None
) -> None:
    stamp = (now or config.now_local()).isoformat(timespec="seconds")
    connection = _connect(path)
    try:
        with connection:
            connection.execute(
                """
                UPDATE bookings
                SET meeting_state = 'created', meeting_id = ?, meeting_url = ?,
                    meeting_created_at = ?, meeting_error = NULL,
                    link_sent_at = NULL, link_error = NULL,
                    link_attempts = 0, link_next_attempt_at = 0
                WHERE id = ?
                """,
                (meeting_id, join_url, stamp, booking_id),
            )
    finally:
        connection.close()


def fail_meeting(
    path: str,
    booking_id: int,
    state: str,
    error: str,
    next_attempt_at: int | None = None,
) -> None:
    """``state`` is 'failed' (retry allowed) or 'ambiguous' (manual review)."""
    from bot.redact import redact_text

    connection = _connect(path)
    try:
        with connection:
            connection.execute(
                "UPDATE bookings SET meeting_state = ?, meeting_error = ?, "
                "meeting_next_attempt_at = ? WHERE id = ?",
                (state, redact_text(error or "error")[:200], int(next_attempt_at or 0), booking_id),
            )
    finally:
        connection.close()


def mark_link_sent(path: str, booking_id: int, now: datetime | None = None) -> None:
    stamp = (now or config.now_local()).isoformat(timespec="seconds")
    connection = _connect(path)
    try:
        with connection:
            connection.execute(
                "UPDATE bookings SET link_sent_at = ?, link_error = NULL, "
                "link_next_attempt_at = 0 WHERE id = ?",
                (stamp, booking_id),
            )
    finally:
        connection.close()


def mark_link_error(
    path: str,
    booking_id: int,
    error: str,
    *,
    attempts: int = 0,
    next_attempt_at: int = 0,
) -> None:
    """Record a delivery failure. ``next_attempt_at=0`` stops automatic retries."""
    from bot.redact import redact_text

    connection = _connect(path)
    try:
        with connection:
            connection.execute(
                "UPDATE bookings SET link_error = ?, link_attempts = ?, "
                "link_next_attempt_at = ? WHERE id = ?",
                (redact_text(error or "error")[:200], int(attempts), int(next_attempt_at), booking_id),
            )
    finally:
        connection.close()


def meetings_to_notify(path: str, limit: int = 20, now_ts: int | None = None) -> list[dict[str, Any]]:
    """Meetings created but whose join_url has not been delivered yet."""
    now_ts = int(now_ts if now_ts is not None else datetime.now().timestamp())
    connection = _connect(path)
    try:
        rows = connection.execute(
            """
            SELECT b.*, COALESCE(u.name, b.client_name, cu.name) AS display_name
            FROM bookings AS b
            LEFT JOIN users AS u ON u.tg_id = b.tg_id
            LEFT JOIN channel_users AS cu
                   ON cu.channel = b.channel AND cu.user_id = b.channel_user_id
            WHERE b.status = 'active'
              AND b.meeting_state = 'created'
              AND b.meeting_url IS NOT NULL
              AND b.link_sent_at IS NULL
              AND b.link_next_attempt_at <= ?
            ORDER BY b.date, b.time, b.id
            LIMIT ?
            """,
            (now_ts, limit),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def stale_meeting_claims(path: str, older_than: str) -> list[dict[str, Any]]:
    """Rows stuck in 'creating' (process died mid-request) for manual review."""
    connection = _connect(path)
    try:
        rows = connection.execute(
            "SELECT id, date, time, channel, meeting_attempts, meeting_claimed_at "
            "FROM bookings WHERE meeting_state = 'creating' "
            "AND (meeting_claimed_at IS NULL OR meeting_claimed_at < ?)",
            (older_than,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def set_meeting_state(path: str, booking_id: int, state: str, error: str | None = None) -> None:
    """Set a terminal/notice state without touching stored meeting data."""
    connection = _connect(path)
    try:
        with connection:
            connection.execute(
                "UPDATE bookings SET meeting_state = ?, meeting_error = ? WHERE id = ?",
                (state, (error or "")[:200] or None, booking_id),
            )
    finally:
        connection.close()


def reset_meeting(path: str, booking_id: int) -> None:
    """Allow the scheduler to create the meeting again (admin action)."""
    connection = _connect(path)
    try:
        with connection:
            connection.execute(
                "UPDATE bookings SET meeting_state = NULL, meeting_attempts = 0, "
                "meeting_next_attempt_at = 0, meeting_error = NULL, "
                "meeting_claimed_at = NULL WHERE id = ?",
                (booking_id,),
            )
    finally:
        connection.close()


def reset_link(path: str, booking_id: int) -> None:
    """Allow the scheduler to deliver the stored join_url again (admin action)."""
    connection = _connect(path)
    try:
        with connection:
            connection.execute(
                "UPDATE bookings SET link_sent_at = NULL, link_error = NULL, "
                "link_attempts = 0, link_next_attempt_at = 0 WHERE id = ?",
                (booking_id,),
            )
    finally:
        connection.close()


# ---------------------------------------------------------- admin events
def add_admin_event(
    path: str,
    kind: str,
    text: str,
    booking_id: int | None = None,
    now: datetime | None = None,
) -> int:
    created = int((now or datetime.now()).timestamp())
    connection = _connect(path)
    try:
        with connection:
            cursor = connection.execute(
                "INSERT INTO admin_events (booking_id, kind, text, created_at, next_attempt_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (booking_id, kind, text, created, created),
            )
        return int(cursor.lastrowid)
    finally:
        connection.close()


def admin_events_due(path: str, now_ts: int | None = None, limit: int = 20) -> list[dict[str, Any]]:
    now_ts = int(now_ts if now_ts is not None else datetime.now().timestamp())
    connection = _connect(path)
    try:
        rows = connection.execute(
            "SELECT * FROM admin_events WHERE sent_at IS NULL AND failed_at IS NULL "
            "AND next_attempt_at <= ? ORDER BY id LIMIT ?",
            (now_ts, limit),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def admin_event_sent(path: str, event_id: int) -> None:
    connection = _connect(path)
    try:
        with connection:
            connection.execute(
                "UPDATE admin_events SET sent_at = ?, last_error = NULL WHERE id = ?",
                (int(datetime.now().timestamp()), event_id),
            )
    finally:
        connection.close()


def admin_event_failed(path: str, event_id: int, attempts: int, error: str) -> None:
    from bot.redact import redact_text

    delay = min(30 * (2 ** min(attempts, 6)), 1800)
    give_up = attempts + 1 >= 20
    connection = _connect(path)
    try:
        with connection:
            connection.execute(
                "UPDATE admin_events SET attempts = attempts + 1, next_attempt_at = ?, "
                "last_error = ?, failed_at = ? WHERE id = ?",
                (
                    int(datetime.now().timestamp()) + delay,
                    redact_text(error or "error")[:160],
                    datetime.now().isoformat(timespec="seconds") if give_up else None,
                    event_id,
                ),
            )
    finally:
        connection.close()


def delete_channel_user_data(
    path: str, channel: str, user_id: str, now: datetime | None = None
) -> list[int]:
    """Erase a VK/MAX client: cancel bookings, drop personal fields, delete profile."""
    stamp = (now or datetime.now()).isoformat(timespec="seconds")
    connection = _connect(path)
    try:
        with connection:
            rows = connection.execute(
                "SELECT id FROM bookings WHERE channel = ? AND channel_user_id = ? "
                "AND status = 'active'",
                (channel, str(user_id)),
            ).fetchall()
            booking_ids = [int(row["id"]) for row in rows]
            all_rows = connection.execute(
                "SELECT id FROM bookings WHERE channel = ? AND channel_user_id = ? "
                "ORDER BY id",
                (channel, str(user_id)),
            ).fetchall()
            all_booking_ids = [int(row["id"]) for row in all_rows]
            connection.execute(
                "UPDATE bookings SET status = 'cancelled', client_name = NULL, "
                "client_surname = NULL, phone = NULL, social = NULL, "
                "proof_hash = NULL, proof_file_id = NULL, pii_purged_at = COALESCE(pii_purged_at, ?) "
                "WHERE channel = ? AND channel_user_id = ? AND status = 'active'",
                (stamp, channel, str(user_id)),
            )
            connection.execute(
                "UPDATE bookings SET client_name = NULL, client_surname = NULL, "
                "phone = NULL, social = NULL, meeting_id = NULL, meeting_url = NULL, "
                "meeting_error = NULL, link_error = NULL, "
                "proof_hash = NULL, proof_file_id = NULL, pii_purged_at = COALESCE(pii_purged_at, ?) "
                "WHERE channel = ? AND channel_user_id = ?",
                (stamp, channel, str(user_id)),
            )
            _neutralise_admin_events(connection, all_booking_ids)
            connection.execute(
                "DELETE FROM waitlist WHERE channel = ? AND user_id = ?",
                (channel, str(user_id)),
            )
            connection.execute(
                "DELETE FROM channel_users WHERE channel = ? AND user_id = ?",
                (channel, str(user_id)),
            )
        return booking_ids
    finally:
        connection.close()


def prune_meta_seen(path: str, cutoff_ts: int) -> int:
    """Delete stale MAX dedup markers (``max_seen:*`` epoch values)."""
    connection = _connect(path)
    try:
        with connection:
            cursor = connection.execute(
                "DELETE FROM meta WHERE key LIKE 'max_seen:%' "
                "AND value NOT GLOB '*[^0-9]*' AND CAST(value AS INTEGER) < ?",
                (int(cutoff_ts),),
            )
            return int(cursor.rowcount or 0)
    finally:
        connection.close()


def bump_spool_attempts(path: str, name: str) -> int:
    """Increment the failure counter for one MAX spool file; return it."""
    key = f"spool_fail:{name}"
    connection = _connect(path)
    try:
        with connection:
            row = connection.execute(
                "SELECT value FROM meta WHERE key = ?", (key,)
            ).fetchone()
            try:
                attempts = int(row["value"]) if row else 0
            except (TypeError, ValueError):
                attempts = 0
            attempts += 1
            connection.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(attempts)),
            )
            return attempts
    finally:
        connection.close()


def clear_spool_attempts(path: str, name: str) -> None:
    connection = _connect(path)
    try:
        with connection:
            connection.execute(
                "DELETE FROM meta WHERE key = ?", (f"spool_fail:{name}",)
            )
    finally:
        connection.close()


def spool_failed_count(path: str) -> int:
    """How many spool files currently carry a failure counter."""
    connection = _connect(path)
    try:
        row = connection.execute(
            "SELECT COUNT(*) AS n FROM meta WHERE key LIKE 'spool_fail:%'"
        ).fetchone()
        return int(row["n"])
    finally:
        connection.close()


# ------------------------------------------------------------- reschedule
def reschedule_booking(
    path: str,
    booking_id: int,
    channel: str,
    user_id: str,
    new_date: str,
    new_time: str,
    *,
    format: str | None = None,
    require_window: bool = False,
) -> int | None:
    """Atomically cancel ``booking_id`` and create its replacement.

    Returns the new booking id, or ``None`` when the old booking is not an
    active booking of this client or the new slot was taken (the cancel is
    rolled back in that case).
    """
    connection = _connect(path)
    try:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            _expire_holds(connection)
            row = connection.execute(
                "SELECT * FROM bookings WHERE id = ?", (booking_id,)
            ).fetchone()
            if (
                row is None
                or row["status"] != "active"
                or row["channel"] != channel
                or str(row["channel_user_id"]) != str(user_id)
            ):
                return None
            if row["payment_state"] in ("awaiting_prepay", "prepay_submitted") and _limit_reached(connection, channel, user_id):
                return None
            cancelled = connection.execute(
                "UPDATE bookings SET status = 'cancelled' WHERE id = ? AND status = 'active'",
                (booking_id,),
            )
            if cancelled.rowcount == 0:
                return None
            fmt = format if format is not None else row["format"]
            if not _can_reserve(connection, new_date, new_time, fmt, require_window):
                connection.rollback()
                return None
            cursor = connection.execute(
                """
                INSERT INTO bookings
                    (tg_id, date, time, status, created_at, source, client_name,
                     client_surname, phone, social, lang, ref, idem_key,
                     consent_version, consent_at, channel, channel_user_id, format)
                VALUES (?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, ?, NULL, NULL,
                        ?, ?, ?, ?, ?)
                """,
                (
                    row["tg_id"],
                    new_date,
                    new_time,
                    _now(),
                    row["source"],
                    row["client_name"],
                    row["client_surname"],
                    row["phone"],
                    row["social"],
                    row["lang"],
                    row["consent_version"],
                    row["consent_at"],
                    channel,
                    str(user_id),
                    format if format is not None else row["format"],
                ),
            )
            connection.execute(
                """UPDATE bookings SET payment_state=?, payment_prepay_amount=?, hold_until=?,
                   proof_hash=?, proof_file_id=?, receipt_issued_at=? WHERE id=?""",
                (row["payment_state"], row["payment_prepay_amount"], row["hold_until"], row["proof_hash"],
                 row["proof_file_id"], row["receipt_issued_at"], cursor.lastrowid),
            )
            connection.execute("UPDATE bookings SET replaced_by=?, proof_hash=NULL, proof_file_id=NULL WHERE id=?", (cursor.lastrowid, booking_id))
            return int(cursor.lastrowid)
    except sqlite3.IntegrityError:
        return None
    finally:
        connection.close()


# --------------------------------------------------------------- waitlist
def add_waitlist(
    path: str, channel: str, user_id: str, name: str | None, date: str, time: str
) -> bool:
    """Subscribe a client to a taken slot. True when newly inserted."""
    connection = _connect(path)
    try:
        with connection:
            cursor = connection.execute(
                "INSERT OR IGNORE INTO waitlist (channel, user_id, name, date, time, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (channel, str(user_id), name, date, time, _now()),
            )
            return cursor.rowcount > 0
    finally:
        connection.close()


def waitlist_due(path: str, now_iso: str) -> list[dict[str, Any]]:
    """Waiters whose slot is in the future and currently free."""

    def _norm(value: str) -> str:
        return datetime.fromisoformat(value).strftime("%Y-%m-%d %H:%M:%S")

    now_iso = _norm(now_iso)
    connection = _connect(path)
    try:
        rows = connection.execute(
            """
            SELECT w.* FROM waitlist AS w
            WHERE w.notified_at IS NULL
              AND (w.date || ' ' || w.time) > ?
              AND NOT EXISTS (
                  SELECT 1 FROM bookings AS b
                  WHERE b.date = w.date AND b.time = w.time AND b.status = 'active'
              )
            ORDER BY w.date, w.time, w.id LIMIT 20
            """,
            (now_iso,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def mark_waitlist_notified(path: str, waitlist_id: int) -> None:
    connection = _connect(path)
    try:
        with connection:
            connection.execute(
                "UPDATE waitlist SET notified_at = ? WHERE id = ? AND notified_at IS NULL",
                (_now(), waitlist_id),
            )
    finally:
        connection.close()


# ------------------------------------------- meeting cancellation / payment
def bookings_to_cancel_meetings(path: str, limit: int = 20) -> list[dict[str, Any]]:
    """Cancelled bookings whose Telemost meeting still needs cancellation."""
    connection = _connect(path)
    try:
        rows = connection.execute(
            """
            SELECT * FROM bookings
            WHERE status = 'cancelled' AND meeting_id IS NOT NULL AND meeting_id != ''
              AND meeting_cancelled_at IS NULL
            ORDER BY id LIMIT ?
            """,
            (int(limit),),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def mark_meeting_cancelled(path: str, booking_id: int) -> None:
    connection = _connect(path)
    try:
        with connection:
            connection.execute(
                "UPDATE bookings SET meeting_cancelled_at = ? "
                "WHERE id = ? AND meeting_cancelled_at IS NULL",
                (_now(), booking_id),
            )
    finally:
        connection.close()


def latest_awaiting_payment(
    path: str, channel: str, user_id: str
) -> dict[str, Any] | None:
    """Nearest active booking still waiting for a payment screenshot."""
    connection = _connect(path)
    try:
        row = connection.execute(
            """
            SELECT * FROM bookings
            WHERE channel = ? AND channel_user_id = ? AND status = 'active'
              AND payment_state IN ('awaiting_prepay', 'awaiting_final')
            ORDER BY date, time, id LIMIT 1
            """,
            (channel, str(user_id)),
        ).fetchone()
        return dict(row) if row else None
    finally:
        connection.close()


def payment_proof_exists(path: str, proof_hash: str) -> bool:
    connection = _connect(path)
    try:
        row = connection.execute(
            "SELECT 1 FROM bookings WHERE proof_hash = ? LIMIT 1", (proof_hash,)
        ).fetchone()
        return row is not None
    finally:
        connection.close()


def payment_booking(path, booking_id):
    """Review buttons may refer to an appointment moved since submission."""
    row = get_booking_full(path, booking_id)
    while row and row["replaced_by"]:
        row = get_booking_full(path, row["replaced_by"])
    return row


def _review_payment(path, booking_id, stage, accepted):
    waiting = "awaiting_" + stage
    state = ("awaiting_final" if stage == "prepay" else "paid") if accepted else waiting
    connection = _connect(path)
    try:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            _expire_holds(connection)
            updated = connection.execute(
                """UPDATE bookings SET payment_state=?,
                   proof_hash=CASE WHEN ? THEN proof_hash ELSE NULL END,
                   proof_file_id=CASE WHEN ? THEN proof_file_id ELSE NULL END
                   WHERE id=? AND status='active' AND payment_state IN (?, ?)""",
                (state, accepted, accepted, booking_id, waiting, stage + "_submitted"),
            ).rowcount == 1
            if updated and not accepted:
                _expire_holds(connection)
            return updated
    finally:
        connection.close()


def mark_payment_submitted(
    path: str, booking_id: int, stage: str, proof_hash: str | None, file_id: str | None
) -> bool:
    state = "prepay_submitted" if stage == "prepay" else "final_submitted"
    connection = _connect(path)
    try:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            _expire_holds(connection)
            return connection.execute(
                "UPDATE bookings SET payment_state = ?, proof_hash = ?, proof_file_id = ? "
                "WHERE id = ? AND status = 'active' AND payment_state = ?",
                (state, proof_hash, file_id, booking_id, "awaiting_" + stage),
            ).rowcount == 1
    finally:
        connection.close()


def mark_payment_verified(path: str, booking_id: int, stage: str) -> bool:
    return _review_payment(path, booking_id, stage, True)


def mark_payment_rejected(path: str, booking_id: int, stage: str) -> bool:
    return _review_payment(path, booking_id, stage, False)


def mark_receipt_issued(path: str, booking_id: int) -> None:
    connection = _connect(path)
    try:
        with connection:
            connection.execute(
                "UPDATE bookings SET receipt_issued_at = ? WHERE id = ?",
                (_now(), booking_id),
            )
    finally:
        connection.close()


# ------------------------------------------------------- outbound messages
def queue_channel_message(path: str, channel: str, user_id: str, text: str) -> int:
    connection = _connect(path)
    try:
        with connection:
            cursor = connection.execute(
                "INSERT INTO outbound_messages (channel, user_id, text, created_at) "
                "VALUES (?, ?, ?, ?)",
                (channel, str(user_id), text, _now()),
            )
            return int(cursor.lastrowid)
    finally:
        connection.close()


def due_channel_messages(path: str, channel: str, limit: int = 10) -> list[dict[str, Any]]:
    connection = _connect(path)
    try:
        rows = connection.execute(
            "SELECT * FROM outbound_messages WHERE channel = ? AND sent_at IS NULL "
            "AND next_attempt_at <= ? ORDER BY id LIMIT ?",
            (channel, int(time.time()), limit),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def channel_message_sent(path: str, message_id: int) -> None:
    connection = _connect(path)
    try:
        with connection:
            connection.execute(
                "UPDATE outbound_messages SET sent_at = ?, last_error = NULL WHERE id = ?",
                (_now(), message_id),
            )
    finally:
        connection.close()


def channel_message_failed(
    path: str, message_id: int, attempts: int, error: str, *, drop: bool = False
) -> None:
    from bot.redact import redact_text

    connection = _connect(path)
    try:
        with connection:
            if drop:
                connection.execute(
                    "UPDATE outbound_messages SET sent_at = ?, last_error = ? WHERE id = ?",
                    (_now(), redact_text(error)[:160], message_id),
                )
            else:
                delay = min(30 * (2 ** min(attempts, 6)), 1800)
                connection.execute(
                    "UPDATE outbound_messages SET attempts = attempts + 1, "
                    "next_attempt_at = ?, last_error = ? WHERE id = ?",
                    (int(time.time()) + delay, redact_text(error)[:160], message_id),
                )
    finally:
        connection.close()


# ------------------------------------------------------------ 24h reminder
def due_reminders(path: str, from_iso: str, to_iso: str) -> list[dict[str, Any]]:
    """Active bookings starting in the [from, to] window without a 24h reminder."""

    def _norm(value: str) -> str:
        return datetime.fromisoformat(value).strftime("%Y-%m-%d %H:%M:%S")

    from_iso, to_iso = _norm(from_iso), _norm(to_iso)
    connection = _connect(path)
    try:
        rows = connection.execute(
            """
            SELECT * FROM bookings
            WHERE status = 'active' AND reminder24_sent_at IS NULL
              AND datetime(date || ' ' || time) BETWEEN ? AND ?
            ORDER BY date, time LIMIT 50
            """,
            (from_iso, to_iso),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def mark_reminder24_sent(path: str, booking_id: int) -> bool:
    connection = _connect(path)
    try:
        with connection:
            cursor = connection.execute(
                "UPDATE bookings SET reminder24_sent_at = ? "
                "WHERE id = ? AND reminder24_sent_at IS NULL",
                (_now(), booking_id),
            )
            return cursor.rowcount > 0
    finally:
        connection.close()
