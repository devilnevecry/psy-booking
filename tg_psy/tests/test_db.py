"""Tests for the SQLite data access layer."""

import sqlite3
from pathlib import Path

import pytest

from bot import db

DATE = "2030-01-15"
OTHER_DATE = "2030-01-16"


@pytest.fixture()
def db_path(tmp_path: Path) -> str:
    path = str(tmp_path / "test.db")
    db.init_db(path)
    return path


def _fetchall(path: str, query: str, params: tuple = ()) -> list[sqlite3.Row]:
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        return connection.execute(query, params).fetchall()
    finally:
        connection.close()


def test_init_db_is_idempotent(db_path: str) -> None:
    db.init_db(db_path)
    db.init_db(db_path)

    tables = {
        row["name"]
        for row in _fetchall(
            db_path,
            "SELECT name FROM sqlite_master WHERE type = 'table'",
        )
    }
    assert {"users", "availability", "bookings"} <= tables


def test_upsert_user_updates_existing_name(db_path: str) -> None:
    db.upsert_user(db_path, 100, "Alice")
    db.upsert_user(db_path, 100, "Alice Updated")

    rows = _fetchall(db_path, "SELECT tg_id, name FROM users")
    assert len(rows) == 1
    assert rows[0]["tg_id"] == 100
    assert rows[0]["name"] == "Alice Updated"


def test_add_and_get_availability_sorted(db_path: str) -> None:
    db.add_availability(db_path, DATE, "14:00", "16:00")
    db.add_availability(db_path, DATE, "10:00", "12:00")

    assert db.get_availability(db_path, DATE) == [
        ("10:00", "12:00"),
        ("14:00", "16:00"),
    ]
    assert db.get_availability(db_path, OTHER_DATE) == []


def test_add_availability_rejects_invalid_range(db_path: str) -> None:
    with pytest.raises(ValueError):
        db.add_availability(db_path, DATE, "15:00", "15:00")

    with pytest.raises(ValueError):
        db.add_availability(db_path, DATE, "16:00", "15:00")


def test_clear_availability(db_path: str) -> None:
    db.add_availability(db_path, DATE, "10:00", "12:00")
    db.add_availability(db_path, OTHER_DATE, "10:00", "12:00")

    db.clear_availability(db_path, DATE)

    assert db.get_availability(db_path, DATE) == []
    assert db.get_availability(db_path, OTHER_DATE) == [
        ("10:00", "12:00"),
    ]


def test_booking_prevents_double_booking(db_path: str) -> None:
    db.upsert_user(db_path, 1, "Alice")
    db.upsert_user(db_path, 2, "Bob")

    first_id = db.create_booking(db_path, 1, DATE, "10:00")
    second_id = db.create_booking(db_path, 2, DATE, "10:00")

    assert isinstance(first_id, int)
    assert second_id is None
    assert len(db.get_bookings_for_date(db_path, DATE)) == 1


def test_different_slots_and_dates_are_allowed(db_path: str) -> None:
    first_id = db.create_booking(db_path, 1, DATE, "10:00", payment_state="paid")
    second_id = db.create_booking(db_path, 1, DATE, "11:00", payment_state="paid")
    third_id = db.create_booking(db_path, 1, OTHER_DATE, "10:00", payment_state="paid")

    assert first_id is not None
    assert second_id is not None
    assert third_id is not None


def test_cancel_booking_and_rebook_same_slot(db_path: str) -> None:
    booking_id = db.create_booking(db_path, 1, DATE, "10:00")
    assert booking_id is not None

    assert db.cancel_booking(db_path, booking_id) is True
    assert db.cancel_booking(db_path, booking_id) is False
    assert db.get_bookings_for_date(db_path, DATE) == []

    new_id = db.create_booking(db_path, 2, DATE, "10:00")
    assert new_id is not None
    assert new_id != booking_id


def test_get_booking_includes_client_name(db_path: str) -> None:
    db.upsert_user(db_path, 42, "Carol")
    booking_id = db.create_booking(db_path, 42, DATE, "12:00")
    assert booking_id is not None

    booking = db.get_booking(db_path, booking_id)

    assert booking is not None
    assert booking["id"] == booking_id
    assert booking["tg_id"] == 42
    assert booking["date"] == DATE
    assert booking["time"] == "12:00"
    assert booking["status"] == "active"
    assert booking["name"] == "Carol"


def test_get_booking_returns_none_for_unknown_id(db_path: str) -> None:
    assert db.get_booking(db_path, 999) is None


def test_get_bookings_for_date_sorted_and_active_only(db_path: str) -> None:
    db.upsert_user(db_path, 1, "Alice")
    db.upsert_user(db_path, 2, "Bob")

    late_id = db.create_booking(db_path, 1, DATE, "14:00")
    early_id = db.create_booking(db_path, 2, DATE, "10:00")
    assert late_id is not None and early_id is not None
    db.cancel_booking(db_path, late_id)

    bookings = db.get_bookings_for_date(db_path, DATE)

    assert [booking["time"] for booking in bookings] == ["10:00"]
    assert bookings[0]["name"] == "Bob"


def test_get_user_bookings_returns_all_statuses_newest_first(
    db_path: str,
) -> None:
    first_id = db.create_booking(db_path, 7, DATE, "10:00", payment_state="paid")
    second_id = db.create_booking(db_path, 7, DATE, "11:00", payment_state="paid")
    third_id = db.create_booking(db_path, 7, OTHER_DATE, "12:00", payment_state="paid")
    assert first_id is not None and second_id is not None and third_id is not None

    db.cancel_booking(db_path, second_id)

    bookings = db.get_user_bookings(db_path, 7)

    assert {booking["id"] for booking in bookings} == {
        first_id,
        second_id,
        third_id,
    }
    assert [booking["id"] for booking in bookings] == [
        third_id,
        second_id,
        first_id,
    ]
    statuses = {booking["id"]: booking["status"] for booking in bookings}
    assert statuses[second_id] == "cancelled"
    assert statuses[first_id] == "active"


def test_cancel_bookings_for_date(db_path: str) -> None:
    db.upsert_user(db_path, 1, "Alice")
    db.upsert_user(db_path, 2, "Bob")
    db.upsert_user(db_path, 3, "Carol")

    db.create_booking(db_path, 1, DATE, "10:00")
    db.create_booking(db_path, 2, DATE, "11:00")
    other_id = db.create_booking(db_path, 3, OTHER_DATE, "10:00")
    assert other_id is not None

    cancelled = db.cancel_bookings_for_date(db_path, DATE)

    assert len(cancelled) == 2
    assert {booking["name"] for booking in cancelled} == {"Alice", "Bob"}
    assert all(booking["status"] == "active" for booking in cancelled)
    assert db.get_bookings_for_date(db_path, DATE) == []
    assert db.cancel_bookings_for_date(db_path, DATE) == []
    assert len(db.get_bookings_for_date(db_path, OTHER_DATE)) == 1
