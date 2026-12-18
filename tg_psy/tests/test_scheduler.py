"""Scheduler state machine: creation, ambiguous outcomes, retries and delivery."""

import asyncio
from datetime import timedelta

import pytest

from bot import channels, config, db, scheduler, telemost


class _Bot:
    def __init__(self) -> None:
        self.sent = []

    async def send_message(self, chat_id, text, parse_mode=None):
        self.sent.append((chat_id, text))
        return type("Msg", (), {"message_id": 1})()


FROZEN_NOW = config.now_local().replace(hour=9, minute=45, second=0, microsecond=0)


def _slot(minutes: int) -> tuple[str, str]:
    start = FROZEN_NOW + timedelta(minutes=minutes)
    return start.date().isoformat(), start.strftime("%H:%M")


@pytest.fixture()
def path(tmp_path, monkeypatch):
    p = str(tmp_path / "sched.db")
    db.init_db(p)
    monkeypatch.setattr(config, "DB_PATH", p, raising=False)
    monkeypatch.setattr(config, "ADMIN_IDS", (1,), raising=False)
    monkeypatch.setattr(config, "now_local", lambda: FROZEN_NOW)
    monkeypatch.setattr(telemost, "is_configured", lambda: True)
    return p


def _booking(path, minutes=10):
    date, time = _slot(minutes)
    booking_id = db.create_channel_booking(
        path, "telegram", "555", date, time, name="Тест", payment_state="paid", consent_version=config.CONSENT_VERSION
    )
    assert booking_id
    return booking_id


def _scan():
    return asyncio.run(scheduler._scan(_Bot(), None, None))


def test_creates_meeting_and_delivers_link(path, monkeypatch):
    calls = []

    async def fake_create(session):
        calls.append(session)
        return {"id": "m1", "join_url": "https://telemost.yandex.ru/j/m1"}

    delivered = []

    async def fake_send(channel, user_id, text, buttons=None, **kwargs):
        delivered.append((channel, user_id, text, buttons))
        return 1

    monkeypatch.setattr(telemost, "create_conference", fake_create)
    monkeypatch.setattr(channels, "send", fake_send)

    booking_id = _booking(path)
    _scan()

    booking = db.get_booking_full(path, booking_id)
    assert booking["meeting_state"] == "created"
    assert booking["meeting_url"] == "https://telemost.yandex.ru/j/m1"
    assert booking["link_sent_at"]
    assert delivered[0][0] == "telegram"
    assert delivered[0][1] == "555"
    assert "https://telemost.yandex.ru/j/m1" in delivered[0][2]


def test_cancelled_booking_meeting_is_cancelled_once(path, monkeypatch):
    calls = []

    async def fake_cancel(session, conference_id):
        calls.append(conference_id)
        return True

    async def fake_send(channel, user_id, text, buttons=None, **kwargs):
        return 1

    monkeypatch.setattr(telemost, "cancel_conference", fake_cancel)
    monkeypatch.setattr(channels, "send", fake_send)

    booking_id = _booking(path, minutes=10)
    db.save_meeting(path, booking_id, "m-cancel", "https://telemost.example/m")
    db.cancel_booking(path, booking_id)

    _scan()
    assert calls == ["m-cancel"]
    assert db.get_booking_full(path, booking_id)["meeting_cancelled_at"]

    _scan()
    assert calls == ["m-cancel"]  # marked: never duplicated


def test_ambiguous_outcome_is_never_retried(path, monkeypatch):
    calls = []

    async def fake_create(session):
        calls.append(1)
        raise telemost.TelemostAmbiguous("timed out")

    monkeypatch.setattr(telemost, "create_conference", fake_create)
    booking_id = _booking(path)

    _scan()
    _scan()

    assert len(calls) == 1
    assert db.get_booking_full(path, booking_id)["meeting_state"] == "ambiguous"


def test_transient_error_schedules_retry_then_stops(path, monkeypatch):
    calls = []

    async def fake_create(session):
        calls.append(1)
        raise telemost.TelemostError("HTTP 503", retryable=True)

    monkeypatch.setattr(telemost, "create_conference", fake_create)
    booking_id = _booking(path)

    _scan()
    booking = db.get_booking_full(path, booking_id)
    assert booking["meeting_state"] == "failed"
    assert booking["meeting_next_attempt_at"] > 0

    _scan()  # backoff not elapsed yet
    assert len(calls) == 1


def test_auth_error_is_not_retried(path, monkeypatch):
    calls = []

    async def fake_create(session):
        calls.append(1)
        raise telemost.TelemostAuthError("HTTP 401")

    monkeypatch.setattr(telemost, "create_conference", fake_create)
    booking_id = _booking(path)

    _scan()
    _scan()
    assert len(calls) == 1
    assert db.get_booking_full(path, booking_id)["meeting_state"] == "auth_error"


def test_meeting_is_not_created_after_start(path, monkeypatch):
    calls = []

    async def fake_create(session):
        calls.append(1)
        return {"id": "m", "join_url": "https://telemost.yandex.ru/j/m"}

    monkeypatch.setattr(telemost, "create_conference", fake_create)
    booking_id = _booking(path, minutes=-5)

    _scan()
    assert calls == []
    assert db.get_booking_full(path, booking_id)["meeting_state"] == "late"


def test_link_delivery_is_capped(path, monkeypatch):
    async def fake_send(channel, user_id, text, buttons=None, **kwargs):
        raise channels.ChannelError("boom", retryable=True)

    monkeypatch.setattr(channels, "send", fake_send)
    booking_id = _booking(path)
    db.save_meeting(path, booking_id, "m1", "https://telemost.yandex.ru/j/m1")
    db.mark_link_error(path, booking_id, "boom", attempts=5, next_attempt_at=0)

    _scan()
    booking = db.get_booking_full(path, booking_id)
    assert booking["link_attempts"] == 5
    assert not booking["link_sent_at"]


def test_link_retry_backoff_and_success(path, monkeypatch):
    attempts = []

    async def failing(channel, user_id, text, buttons=None, **kwargs):
        attempts.append(1)
        raise channels.ChannelError("temporary", retryable=True)

    monkeypatch.setattr(channels, "send", failing)
    booking_id = _booking(path)
    db.save_meeting(path, booking_id, "m1", "https://telemost.yandex.ru/j/m1")

    _scan()
    booking = db.get_booking_full(path, booking_id)
    assert booking["link_attempts"] == 1
    assert booking["link_next_attempt_at"] > 0

    async def ok(channel, user_id, text, buttons=None, **kwargs):
        return 1

    monkeypatch.setattr(channels, "send", ok)
    db.mark_link_error(path, booking_id, "temporary", attempts=1, next_attempt_at=0)
    _scan()
    assert db.get_booking_full(path, booking_id)["link_sent_at"]


def test_cancelled_booking_gets_no_meeting(path, monkeypatch):
    calls = []

    async def fake_create(session):
        calls.append(1)
        return {"id": "m", "join_url": "https://telemost.yandex.ru/j/m"}

    monkeypatch.setattr(telemost, "create_conference", fake_create)
    booking_id = _booking(path)
    db.cancel_booking(path, booking_id)

    _scan()
    assert calls == []


def test_stale_claim_is_reported_as_ambiguous(path, monkeypatch):
    booking_id = _booking(path)
    # A claim written long ago (process died mid-request).
    connection = db._connect(path)
    try:
        with connection:
            connection.execute(
                "UPDATE bookings SET meeting_state = 'creating', meeting_claimed_at = ? WHERE id = ?",
                ("2000-01-01T00:00:00", booking_id),
            )
    finally:
        connection.close()

    calls = []

    async def fake_create(session):
        calls.append(1)
        return {"id": "m", "join_url": "https://telemost.yandex.ru/j/m"}

    monkeypatch.setattr(telemost, "create_conference", fake_create)
    _scan()
    assert calls == []
    assert db.get_booking_full(path, booking_id)["meeting_state"] == "ambiguous"


def test_claim_is_atomic(path):
    booking_id = _booking(path)
    assert db.claim_meeting(path, booking_id, 0) is True
    assert db.claim_meeting(path, booking_id, 0) is False


def test_ambiguous_meeting_renotifies_admin_once_per_hour(path):
    booking_id = _booking(path)
    claimed = (FROZEN_NOW - timedelta(hours=2)).isoformat(timespec="seconds")
    connection = db._connect(path)
    try:
        with connection:
            connection.execute(
                "UPDATE bookings SET meeting_state = 'ambiguous', meeting_claimed_at = ? WHERE id = ?",
                (claimed, booking_id),
            )
    finally:
        connection.close()

    _scan()
    events = db.admin_events_due(path, now_ts=4102444800)
    assert len(events) == 1
    assert events[0]["kind"] == "meeting_ambiguous"
    assert "/meeting retry" in events[0]["text"]
    assert "/meeting resolve" in events[0]["text"]

    _scan()  # hourly marker suppresses the duplicate reminder
    assert len(db.admin_events_due(path, now_ts=4102444800)) == 1


def test_reminder24_queued_once_via_outbound(path):
    start = FROZEN_NOW + timedelta(hours=24)
    date, time = start.date().isoformat(), start.strftime("%H:%M")
    booking_id = db.create_channel_booking(
        path, "telegram", "4242", date, time, name="Тест",
        consent_version=config.CONSENT_VERSION,
    )
    assert booking_id

    _scan()
    queued = db.due_channel_messages(path, "telegram")
    assert len(queued) == 1
    assert "Напоминаю" in queued[0]["text"]
    assert queued[0]["user_id"] == "4242"

    _scan()  # marked sent: no duplicate queueing
    assert len(db.due_channel_messages(path, "telegram")) == 1


def test_waitlist_notification_queued_when_slot_frees(path):
    date, time = _slot(24 * 60)
    db.add_waitlist(path, "max", "55", "Ждун", date, time)

    _scan()
    queued = db.due_channel_messages(path, "max")
    assert len(queued) == 1
    assert "Освободилось время" in queued[0]["text"]
    assert db.waitlist_due(path, "2100-01-01T00:00:00") == []


def test_no_meeting_before_prepayment(path, monkeypatch):
    date, time = _slot(10)
    booking_id = db.create_channel_booking(path, "telegram", "42", date, time)
    assert booking_id
    calls = []

    async def create(session, booking):
        calls.append(booking["id"])

    monkeypatch.setattr(scheduler, "_create_meeting", create)
    _scan()
    assert not calls
    assert db.mark_payment_verified(path, booking_id, "prepay")
    _scan()
    assert calls == [booking_id]
