from datetime import timedelta

import pytest

from bot import config, db, slots


@pytest.fixture
def clock(tmp_path, monkeypatch):
    now = config.now_local().replace(microsecond=0)
    path = str(tmp_path / "holds.db")
    day = (now.date() + timedelta(days=2)).isoformat()
    db.init_db(path)
    db.add_availability(path, day, "09:00", "15:00")

    def at(seconds):
        monkeypatch.setattr(config, "now_local", lambda: now + timedelta(seconds=seconds))

    at(0)
    return path, day, at


@pytest.mark.parametrize("channel", ["telegram", "vk", "max"])
def test_expiry_after_move_and_restart(clock, channel):
    path, day, at = clock
    old = db.create_channel_booking(path, channel, "12", day, "09:00")
    at(600)
    moved = db.reschedule_booking(path, old, channel, "12", day, "10:00")
    assert moved
    db.init_db(path)
    at(899)
    assert db.expire_holds(path) == 0
    assert "10:00" not in slots.get_free_slots(path, day)
    at(900)
    assert db.expire_holds(path) == 1
    assert db.expire_holds(path) == 0
    assert len(db.due_channel_messages(path, channel)) == 1
    assert db.create_booking(path, 13, day, "10:00")
    assert not db.mark_payment_verified(path, moved, "prepay")


@pytest.mark.parametrize("approved", [True, False])
def test_wait_for_review(clock, approved):
    path, day, at = clock
    bid = db.create_booking(path, 7, day, "09:00")
    at(899)
    assert db.mark_payment_submitted(path, bid, "prepay", "proof", None)
    at(1800)
    assert not db.expire_holds(path)
    if approved:
        assert db.mark_payment_verified(path, bid, "prepay")
        assert not db.expire_holds(path)
        assert db.get_booking(path, bid)["status"] == "active"
    else:
        assert db.mark_payment_rejected(path, bid, "prepay")
        assert db.get_booking(path, bid)["status"] == "cancelled"


def test_late_payment_cannot_revive_booking(clock):
    path, day, at = clock
    bid = db.create_booking(path, 7, day, "09:00")
    at(900)
    assert not db.mark_payment_submitted(path, bid, "prepay", "proof", None)
    assert db.create_channel_booking(path, "vk", "2", day, "09:00")


def test_rolling_limit_includes_cancellations_and_moves(clock):
    path, day, at = clock
    first = db.create_booking(path, 7, day, "09:00")
    at(10)
    second = db.reschedule_booking(path, first, "telegram", "7", day, "10:00")
    assert db.cancel_booking(path, second)
    third = db.create_booking(path, 7, day, "11:00")
    assert third
    assert not db.reschedule_booking(path, third, "telegram", "7", day, "12:00")
    assert db.cancel_booking(path, third)
    at(3599)
    assert not db.create_booking(path, 7, day, "12:00")
    assert db.create_booking(path, 8, day, "12:00")
    at(3600)
    assert db.create_booking(path, 7, day, "13:00")
