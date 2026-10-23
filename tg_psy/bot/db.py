"""SQLite data access layer.

Every public function receives a database path as its first argument and
opens/closes its own connection.
"""

import sqlite3
from datetime import datetime
from typing import Any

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
    return datetime.now().isoformat(timespec="seconds")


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
}

_WEB_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
INSERT OR IGNORE INTO meta (key, value) VALUES ('rev', '1');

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
    connection.executescript(_WEB_SCHEMA)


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


def create_booking(path: str, tg_id: int, date: str, time: str) -> int | None:
    """Create an active booking.

    Returns the booking id, or ``None`` when the slot is already taken.
    """
    connection = _connect(path)
    try:
        with connection:
            cursor = connection.execute(
                """
                INSERT INTO bookings (tg_id, date, time, status, created_at)
                VALUES (?, ?, ?, 'active', ?)
                """,
                (tg_id, date, time, _now()),
            )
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


def get_booking(path: str, booking_id: int) -> dict[str, Any] | None:
    connection = _connect(path)
    try:
        row = connection.execute(
            """
            SELECT b.id, b.tg_id, b.date, b.time, b.status, b.created_at,
                   COALESCE(u.name, b.client_name) AS name,
                   b.source, b.phone, b.social, b.ref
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
                   b.source, b.phone, b.social, b.ref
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
                   b.source, b.phone, b.social, b.ref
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
                   b.source, b.phone, b.social, b.ref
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
