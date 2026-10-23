"""Tests for the slot calculation logic."""

from pathlib import Path

import pytest

from bot import db, slots

DATE = "2030-02-10"
OTHER_DATE = "2030-02-11"


@pytest.fixture()
def db_path(tmp_path: Path) -> str:
    path = str(tmp_path / "test.db")
    db.init_db(path)
    return path


def test_generate_possible_times_hourly() -> None:
    assert slots.generate_possible_times("10:00", "13:00", 60) == [
        "10:00",
        "11:00",
        "12:00",
    ]


def test_generate_possible_times_respects_full_slot_boundary() -> None:
    assert slots.generate_possible_times("10:00", "10:30", 60) == []
    assert slots.generate_possible_times("10:00", "11:30", 60) == ["10:00"]


def test_generate_possible_times_thirty_minutes() -> None:
    assert slots.generate_possible_times("09:30", "11:00", 30) == [
        "09:30",
        "10:00",
        "10:30",
    ]


def test_generate_possible_times_rejects_invalid_slot() -> None:
    with pytest.raises(ValueError):
        slots.generate_possible_times("10:00", "11:00", 0)


def test_generate_possible_times_rejects_invalid_format() -> None:
    with pytest.raises(ValueError):
        slots.generate_possible_times("25:00", "26:00", 60)


def test_get_free_slots_without_availability(db_path: str) -> None:
    assert slots.get_free_slots(db_path, DATE) == []


def test_get_free_slots_uses_working_windows(db_path: str) -> None:
    db.add_availability(db_path, DATE, "10:00", "13:00")
    db.add_availability(db_path, DATE, "15:00", "17:00")

    assert slots.get_free_slots(db_path, DATE) == [
        "10:00",
        "11:00",
        "12:00",
        "15:00",
        "16:00",
    ]


def test_get_free_slots_excludes_booked_slots(db_path: str) -> None:
    db.add_availability(db_path, DATE, "10:00", "14:00")
    db.create_booking(db_path, 1, DATE, "11:00")
    db.create_booking(db_path, 2, DATE, "13:00")

    assert slots.get_free_slots(db_path, DATE) == ["10:00", "12:00"]


def test_cancelled_booking_frees_slot(db_path: str) -> None:
    db.add_availability(db_path, DATE, "10:00", "12:00")
    booking_id = db.create_booking(db_path, 1, DATE, "10:00")
    assert booking_id is not None
    assert slots.get_free_slots(db_path, DATE) == ["11:00"]

    db.cancel_booking(db_path, booking_id)

    assert slots.get_free_slots(db_path, DATE) == ["10:00", "11:00"]


def test_overlapping_windows_do_not_duplicate_slots(db_path: str) -> None:
    db.add_availability(db_path, DATE, "10:00", "13:00")
    db.add_availability(db_path, DATE, "12:00", "15:00")

    assert slots.get_free_slots(db_path, DATE) == [
        "10:00",
        "11:00",
        "12:00",
        "13:00",
        "14:00",
    ]


def test_bookings_on_other_dates_do_not_affect_slots(db_path: str) -> None:
    db.add_availability(db_path, DATE, "10:00", "12:00")
    db.add_availability(db_path, OTHER_DATE, "10:00", "12:00")
    db.create_booking(db_path, 1, OTHER_DATE, "10:00")

    assert slots.get_free_slots(db_path, DATE) == ["10:00", "11:00"]
    assert slots.get_free_slots(db_path, OTHER_DATE) == ["11:00"]


def test_is_slot_free(db_path: str) -> None:
    db.add_availability(db_path, DATE, "10:00", "12:00")
    db.create_booking(db_path, 1, DATE, "10:00")

    assert slots.is_slot_free(db_path, DATE, "11:00") is True
    assert slots.is_slot_free(db_path, DATE, "10:00") is False
    assert slots.is_slot_free(db_path, DATE, "15:00") is False
