"""Reschedule, waitlist, outbound queue, 24h reminder flags and ICS."""

import asyncio
import time
from datetime import timedelta

import pytest

from bot import channels, config, db, ics


@pytest.fixture()
def path(tmp_path):
    p = str(tmp_path / "extras.db")
    db.init_db(p)
    return p


def _future(days=2):
    day = config.now_local().date() + timedelta(days=days)
    return day.isoformat()


def test_reschedule_moves_booking_and_preserves_format(path):
    date = _future()
    db.add_availability(path, date, "10:00", "13:30")
    old_id = db.create_channel_booking(
        path, "vk", "42", date, "10:00", name="Тест", format="extended",
        consent_version=config.CONSENT_VERSION,
    )
    assert old_id

    new_id = db.reschedule_booking(path, old_id, "vk", "42", date, "12:00")
    assert new_id and new_id != old_id
    assert db.get_booking_full(path, old_id)["status"] == "cancelled"
    moved = db.get_booking_full(path, new_id)
    assert moved["status"] == "active"
    assert (moved["date"], moved["time"]) == (date, "12:00")
    assert moved["format"] == "extended"
    assert moved["client_name"] == "Тест"


def test_reschedule_rejects_other_user_and_taken_slot(path):
    date = _future()
    db.add_availability(path, date, "10:00", "13:00")
    first = db.create_channel_booking(path, "vk", "42", date, "10:00", name="A")
    second = db.create_channel_booking(path, "max", "77", date, "11:00", name="B")
    assert first and second

    assert db.reschedule_booking(path, first, "vk", "999", date, "12:00") is None
    assert db.get_booking_full(path, first)["status"] == "active"

    # Target slot taken: the cancel must roll back, old booking stays active.
    assert db.reschedule_booking(path, first, "vk", "42", date, "11:00") is None
    assert db.get_booking_full(path, first)["status"] == "active"


def test_waitlist_due_only_when_slot_free(path):
    date = _future()
    db.add_availability(path, date, "10:00", "12:00")
    booking_id = db.create_channel_booking(path, "vk", "1", date, "10:00", name="Owner")
    assert db.add_waitlist(path, "max", "55", "Ждун", date, "10:00") is True
    assert db.add_waitlist(path, "max", "55", "Ждун", date, "10:00") is False  # duplicate
    assert db.waitlist_due(path, "2000-01-01T00:00:00") == []

    db.cancel_booking(path, booking_id)
    due = db.waitlist_due(path, "2000-01-01T00:00:00")
    assert [w["user_id"] for w in due] == ["55"]

    db.mark_waitlist_notified(path, int(due[0]["id"]))
    assert db.waitlist_due(path, "2000-01-01T00:00:00") == []


def test_waitlist_due_today_slot_with_t_separator(path):
    # Regression: scheduler passes now.isoformat() with a 'T' separator while
    # rows store "date time" with a space; today's freed slot must still match.
    now = config.now_local()
    slot_dt = now + timedelta(hours=2)
    date, time = slot_dt.date().isoformat(), slot_dt.strftime("%H:%M")
    owner_id = db.create_channel_booking(path, "vk", "1", date, time, name="Owner")
    assert owner_id
    assert db.add_waitlist(path, "max", "55", "Ждун", date, time)
    assert db.waitlist_due(path, now.isoformat(timespec="seconds")) == []

    db.cancel_booking(path, owner_id)
    due = db.waitlist_due(path, now.isoformat(timespec="seconds"))
    assert [w["user_id"] for w in due] == ["55"]


def test_outbound_queue_roundtrip_and_retry(path):
    mid = db.queue_channel_message(path, "telegram", "111", "Привет!")
    due = db.due_channel_messages(path, "telegram")
    assert [m["id"] for m in due] == [mid]
    db.channel_message_failed(path, mid, 0, "RuntimeError")
    assert db.due_channel_messages(path, "telegram") == []  # backed off

    # Force due again by ageing next_attempt_at via direct update through retry drop path.
    db.channel_message_failed(path, mid, 1, "fatal", drop=True)
    assert db.due_channel_messages(path, "telegram") == []


def test_deliver_queued_sends_and_marks(path, monkeypatch):
    db.queue_channel_message(path, "vk", "42", "Освободилось время")

    sent = []

    async def fake_send(channel, user_id, text, buttons=None, *, telegram_bot=None, session=None):
        sent.append((channel, user_id, text))
        return 5

    monkeypatch.setattr(channels, "send", fake_send)
    assert asyncio.run(channels.deliver_queued(path, "vk", session=object())) == 1
    assert sent == [("vk", "42", "Освободилось время")]
    assert db.due_channel_messages(path, "vk") == []


def test_deliver_queued_retryable_failure_backs_off(path, monkeypatch):
    mid = db.queue_channel_message(path, "telegram", "111", "Напоминание")

    async def failing_send(channel, user_id, text, buttons=None, *, telegram_bot=None, session=None):
        raise channels.ChannelError("temporary", retryable=True)

    monkeypatch.setattr(channels, "send", failing_send)
    assert asyncio.run(channels.deliver_queued(path, "telegram", telegram_bot=object())) == 0
    assert db.due_channel_messages(path, "telegram") == []  # backed off, not lost
    assert db.due_channel_messages(path, "telegram", limit=10) == []
    connection = db._connect(path)
    try:
        row = connection.execute(
            "SELECT attempts, sent_at FROM outbound_messages WHERE id = ?", (mid,)
        ).fetchone()
        assert row["attempts"] == 1
        assert row["sent_at"] is None
    finally:
        connection.close()


def test_reminder24_due_window_and_mark(path):
    start = config.now_local() + timedelta(hours=24)
    date, time = start.date().isoformat(), start.strftime("%H:%M")
    booking_id = db.create_channel_booking(
        path, "telegram", "4242", date, time, name="Тест",
        consent_version=config.CONSENT_VERSION,
    )
    assert booking_id
    now = config.now_local()
    fmt = lambda dt: dt.isoformat(timespec="seconds")  # noqa: E731
    due = db.due_reminders(path, fmt(now + timedelta(hours=23)), fmt(now + timedelta(hours=25)))
    assert [b["id"] for b in due] == [booking_id]
    assert db.mark_reminder24_sent(path, booking_id) is True
    assert db.mark_reminder24_sent(path, booking_id) is False
    assert db.due_reminders(path, fmt(now + timedelta(hours=23)), fmt(now + timedelta(hours=25))) == []


def test_ics_build_for_booking_extended_duration():
    payload = ics.build_for_booking(
        {"id": 7, "ref": "ABC123", "date": "2026-12-20", "time": "10:00", "format": "extended"}
    )
    text = payload.decode("utf-8")
    assert "BEGIN:VCALENDAR" in text
    assert "BEGIN:VTIMEZONE" in text
    assert "TZID:Europe/Moscow" in text
    assert "UID:ABC123@psy-booking" in text
    assert "DTSTART;TZID=Europe/Moscow:20261220T100000" in text
    assert "DTEND;TZID=Europe/Moscow:20261220T112000" in text  # 80 minutes for extended
    assert "TRIGGER:-PT24H" in text
    assert "\r\n" in text
    assert ics.ics_filename({"date": "2026-12-20", "time": "10:00"}) == "Консультация_2026-12-20_1000.ics"


def test_ics_default_duration_and_escaping():
    payload = ics.build_ics(uid="x@psy-booking", date="2026-12-20", time="11:00", summary="A, B; C")
    text = payload.decode("utf-8")
    assert "DTEND;TZID=Europe/Moscow:20261220T120000" in text
    assert "SUMMARY:A\\, B\\; C" in text
