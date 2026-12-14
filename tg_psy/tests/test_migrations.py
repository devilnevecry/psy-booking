"""Additive migration of the pre-channel database and channel-wide uniqueness."""

import sqlite3

import pytest

from bot import db, slots


LEGACY = """
CREATE TABLE users (tg_id INTEGER PRIMARY KEY, name TEXT, created_at TEXT);
CREATE TABLE availability (id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, start TEXT, end TEXT);
CREATE TABLE bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tg_id INTEGER,
    date TEXT,
    time TEXT,
    status TEXT DEFAULT 'active',
    created_at TEXT,
    source TEXT,
    client_name TEXT,
    phone TEXT
);
CREATE UNIQUE INDEX idx_bookings_active_slot ON bookings (date, time) WHERE status = 'active';
"""


@pytest.fixture()
def legacy(tmp_path):
    path = str(tmp_path / "legacy.db")
    connection = sqlite3.connect(path)
    connection.executescript(LEGACY)
    connection.execute(
        "INSERT INTO availability (date, start, end) VALUES ('2030-01-01', '09:00', '13:00')"
    )
    connection.execute(
        "INSERT INTO bookings (tg_id, date, time, status, created_at) "
        "VALUES (7, '2030-01-01', '10:00', 'active', '2026-10-01T10:00:00')"
    )
    connection.execute(
        "INSERT INTO bookings (tg_id, date, time, status, created_at, source) "
        "VALUES (NULL, '2030-01-01', '11:00', 'active', '2026-10-01T10:00:00', 'web')"
    )
    connection.commit()
    connection.close()
    return path


def test_migration_backfills_channel_identity(legacy):
    db.init_db(legacy)
    connection = sqlite3.connect(legacy)
    connection.row_factory = sqlite3.Row
    rows = connection.execute("SELECT * FROM bookings ORDER BY id").fetchall()
    connection.close()

    telegram, web = rows
    assert telegram["channel"] == "telegram"
    assert telegram["channel_user_id"] == "7"
    assert web["channel"] == "web"
    assert web["channel_user_id"] is None


def test_migration_is_idempotent(legacy):
    db.init_db(legacy)
    db.init_db(legacy)
    connection = sqlite3.connect(legacy)
    columns = {row[1] for row in connection.execute("PRAGMA table_info(admin_events)")}
    indexes = {row[1] for row in connection.execute("PRAGMA index_list(bookings)")}
    connection.close()
    assert "failed_at" in columns
    assert "idx_bookings_channel" in indexes
    assert "idx_bookings_active_slot" in indexes


def test_old_bookings_keep_their_slots_after_migration(legacy):
    db.init_db(legacy)
    assert slots.is_slot_free(legacy, "2030-01-01", "10:00") is False
    assert slots.is_slot_free(legacy, "2030-01-01", "11:00") is False
    assert slots.is_slot_free(legacy, "2030-01-01", "12:00") is True


def test_unique_index_prevents_double_booking_across_channels(tmp_path):
    path = str(tmp_path / "race.db")
    db.init_db(path)
    first = db.create_channel_booking(path, "vk", "1", "2030-02-02", "10:00")
    second = db.create_channel_booking(path, "max", "2", "2030-02-02", "10:00")
    third = db.create_channel_booking(path, "telegram", "3", "2030-02-02", "10:00")
    assert first is not None
    assert second is None
    assert third is None

    db.cancel_booking(path, first)
    assert db.create_channel_booking(path, "max", "2", "2030-02-02", "10:00") is not None


def test_delete_channel_user_data_only_touches_its_channel(tmp_path):
    path = str(tmp_path / "erase.db")
    db.init_db(path)
    vk = db.create_channel_booking(path, "vk", "42", "2030-02-03", "10:00", name="VK")
    max_id = db.create_channel_booking(path, "max", "42", "2030-02-03", "11:00", name="MAX")

    removed = db.delete_channel_user_data(path, "vk", "42")
    assert removed == [vk]
    assert db.get_booking_full(path, vk)["pii_purged_at"]
    other = db.get_booking_full(path, max_id)
    assert other["status"] == "active"
    assert other["client_name"] == "MAX"
