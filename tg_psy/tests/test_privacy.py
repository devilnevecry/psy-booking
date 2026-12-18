"""Consent, retention, erase and notification-cleanup tests."""

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from bot import db, privacy
from bot.handlers import admin as admin_handlers


DATE = "2030-03-12"
NOW = datetime(2030, 3, 11, 9, 0)


@pytest.fixture()
def path(tmp_path: Path) -> str:
    p = str(tmp_path / "privacy.db")
    db.init_db(p)
    return p


def _raw(path: str, query: str, params: tuple = ()):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    try:
        return con.execute(query, params).fetchall()
    finally:
        con.close()


def _web_booking(path: str, date: str = DATE, name: str = "Анна") -> int:
    db.add_availability(path, date, "10:00", "12:00")
    r = __import__("bot.web", fromlist=["book_from_web"]).book_from_web(
        path,
        date,
        "10:00",
        {"name": name, "surname": "Иванова", "phone": "+7 900 111-22-33", "social": "@anna"},
        f"idem-{date}-{name}".ljust(20, "x"),
        "v1",
        now=datetime(2030, 3, 10, 9, 0),
    )
    return int(r["id"])


# ------------------------------------------------------------------ consent
def test_consent_is_stored_and_versioned(path):
    db.upsert_user(path, 7, "Анна")
    assert db.has_consent(path, 7, "consent-2026-10-26") is False

    db.set_user_consent(path, 7, "consent-2026-10-26", "2030-01-01T10:00:00")

    user = db.get_user(path, 7)
    assert user["consent_version"] == "consent-2026-10-26"
    assert user["consent_at"] == "2030-01-01T10:00:00"
    assert db.has_consent(path, 7, "consent-2026-10-26") is True
    assert db.has_consent(path, 7, "consent-2020-01-01") is False


def test_upsert_user_does_not_erase_consent(path):
    db.set_user_consent(path, 7, "consent-2026-10-26", "2030-01-01T10:00:00")
    db.upsert_user(path, 7, "Новое имя")
    user = db.get_user(path, 7)
    assert user["name"] == "Новое имя"
    assert user["consent_version"] == "consent-2026-10-26"


def test_consent_columns_are_added_to_legacy_users_table(tmp_path):
    p = str(tmp_path / "legacy.db")
    con = sqlite3.connect(p)
    con.executescript(
        "CREATE TABLE users (tg_id INTEGER PRIMARY KEY, name TEXT, created_at TEXT);"
        "INSERT INTO users VALUES (1, 'Old', '2020-01-01T00:00:00');"
    )
    con.commit(); con.close()
    db.init_db(p)
    cols = {row["name"] for row in _raw(p, "PRAGMA table_info(users)")}
    assert {"consent_version", "consent_at"} <= cols


# ---------------------------------------------------------------- retention
def test_retention_anonymises_old_telegram_but_keeps_future(path):
    db.upsert_user(path, 1, "Old Client")
    db.create_booking(path, 1, "2029-12-01", "10:00")
    db.upsert_user(path, 2, "Future Client")
    db.create_booking(path, 2, "2030-04-01", "10:00")

    result = privacy.purge_telegram_pii(path, 30, now=NOW)

    assert result == {"bookings": 1, "users": 1}
    old = _raw(path, "SELECT tg_id, pii_purged_at FROM bookings WHERE tg_id IS NULL")
    assert len(old) == 1 and old[0]["pii_purged_at"]
    assert db.get_user(path, 1) is None
    assert db.get_user(path, 2) is not None
    assert db.get_booking_ids_for_user(path, 2) == [2]


def test_retention_boundary_and_invalid_dates_are_safe(path):
    db.upsert_user(path, 1, "Boundary")
    db.create_booking(path, 1, "2030-02-09", "10:00")   # exactly 30 days before NOW
    db.upsert_user(path, 2, "Broken")
    db.create_booking(path, 2, "not-a-date", "10:00")

    result = privacy.purge_telegram_pii(path, 30, now=NOW)

    assert result["bookings"] == 0
    assert db.get_user(path, 1) is not None
    assert db.get_user(path, 2) is not None


def test_retention_deletes_old_user_without_bookings(path):
    db.set_user_consent(path, 5, "v1", "2029-01-01T10:00:00")
    result = privacy.purge_telegram_pii(path, 30, now=NOW)
    assert result["users"] == 1
    assert db.get_user(path, 5) is None


def test_retention_is_idempotent(path):
    db.upsert_user(path, 1, "Old")
    db.create_booking(path, 1, "2029-01-01", "10:00")
    first = privacy.purge_telegram_pii(path, 30, now=NOW)
    second = privacy.purge_telegram_pii(path, 30, now=NOW)
    assert first == {"bookings": 1, "users": 1}
    assert second == {"bookings": 0, "users": 0}


def test_retention_raises_on_database_error(tmp_path):
    with pytest.raises(sqlite3.Error):
        privacy.purge_telegram_pii(str(tmp_path / "missing" / "x.db"), 30, now=NOW)


# ------------------------------------------------------------------- erase
def test_erase_web_booking_clears_all_personal_fields(path):
    booking_id = _web_booking(path)
    booking = db.get_booking(path, booking_id)
    assert booking["phone"]

    result = privacy.erase_target(path, f"id:{booking_id}", now=NOW)

    assert result["kind"] == "id" and result["web_booking"] is True
    row = _raw(
        path,
        "SELECT tg_id, client_name, client_surname, phone, social, status, pii_purged_at "
        "FROM bookings WHERE id = ?",
        (booking_id,),
    )[0]
    assert row["client_name"] is None and row["client_surname"] is None
    assert row["phone"] is None and row["social"] is None
    assert row["status"] == "cancelled" and row["pii_purged_at"]
    assert db.get_user(path, 1) == None  # no user was created for a web booking


def test_erase_by_ref_and_by_telegram_id(path):
    db.add_availability(path, DATE, "10:00", "12:00")
    web = __import__("bot.web", fromlist=["book_from_web"]).book_from_web(
        path, DATE, "10:00", {"name": "Web"}, "r" * 20, "v1", now=NOW
    )
    assert privacy.resolve_erase_target(path, web["ref"]) == f"ref:{web['ref']}"

    db.upsert_user(path, 777, "Tg Client")
    db.create_booking(path, 777, DATE, "11:00")
    assert privacy.resolve_erase_target(path, "tg:777") == "tg:777"
    result = privacy.erase_target(path, "tg:777", now=NOW)
    assert result["bookings"]
    assert db.get_user(path, 777) is None
    assert _raw(path, "SELECT COUNT(*) FROM bookings WHERE tg_id IS NOT NULL")[0][0] == 0


def test_ambiguous_identifier_changes_nothing(path):
    db.add_availability(path, DATE, "10:00", "12:00")
    # booking id 1 and telegram user id 1 both exist
    db.upsert_user(path, 1, "Tg One")
    db.create_booking(path, 1, DATE, "10:00")

    with pytest.raises(privacy.AmbiguousTarget) as exc:
        privacy.resolve_erase_target(path, "1")
    assert len(exc.value.matches) == 2
    assert _raw(path, "SELECT COUNT(*) FROM users")[0][0] == 1
    assert _raw(path, "SELECT COUNT(*) FROM bookings WHERE tg_id=1")[0][0] == 1


def test_is_admin_filter_blocks_non_admin(monkeypatch):
    import asyncio

    class FakeUser:
        def __init__(self, uid):
            self.id = uid

    class FakeMessage:
        def __init__(self, uid):
            self.from_user = FakeUser(uid)

    monkeypatch.setattr(admin_handlers, "ADMIN_IDS", (123,))
    flt = admin_handlers.IsAdmin()
    assert asyncio.run(flt(FakeMessage(123))) is True
    assert asyncio.run(flt(FakeMessage(10_123))) is False


def test_booking_is_blocked_until_consent_is_given(path, monkeypatch):
    import asyncio

    from bot.handlers import client as client_handlers

    class FakeUser:
        def __init__(self, uid):
            self.id = uid

    class FakeMessage:
        def __init__(self, uid):
            self.from_user = FakeUser(uid)
            self.answers = []

        async def answer(self, text, **kwargs):
            self.answers.append(text)

    class FakeCallback:
        def __init__(self, uid):
            self.from_user = FakeUser(uid)
            self.message = None
            self.answered = 0

        async def answer(self, *args, **kwargs):
            self.answered += 1

    monkeypatch.setattr(client_handlers, "DB_PATH", path)
    db.upsert_user(path, 501, "Без согласия")

    message = FakeMessage(501)
    assert asyncio.run(client_handlers._require_consent_message(message)) is False
    assert len(message.answers) == 1 and "Согласие" in message.answers[0]

    callback = FakeCallback(501)
    assert asyncio.run(client_handlers._require_consent_callback(callback)) is False
    assert callback.answered == 1

    # An outdated version must not count as consent.
    db.set_user_consent(path, 501, "consent-2020-01-01", "2030-01-01T10:00:00")
    assert asyncio.run(client_handlers._require_consent_message(FakeMessage(501))) is False

    db.set_user_consent(path, 501, client_handlers.CONSENT_VERSION, "2030-01-01T10:00:00")
    assert asyncio.run(client_handlers._require_consent_message(FakeMessage(501))) is True
    assert asyncio.run(client_handlers._require_consent_callback(FakeCallback(501))) is True


def test_erase_raises_on_database_error(tmp_path):
    with pytest.raises(sqlite3.Error):
        privacy.erase_target(str(tmp_path / "missing" / "x.db"), "id:1", now=NOW)


def test_delete_channel_user_data_removes_waitlist_and_neutralises_events(path):
    active_id = db.create_channel_booking(
        path, "max", "55", DATE, "10:00", name="Секретное Имя",
        consent_version="v1", payment_state="paid",
    )
    old_id = db.create_channel_booking(
        path, "max", "55", DATE, "11:00", name="Секретное Имя",
        consent_version="v1",
    )
    assert active_id and old_id
    db.cancel_booking(path, int(old_id))
    db.add_waitlist(path, "max", "55", "Секретное Имя", DATE, "12:00")
    db.add_admin_event(path, "new_booking", "Клиент Секретное Имя", booking_id=int(active_id))
    db.add_admin_event(path, "new_booking", "Клиент Секретное Имя", booking_id=int(old_id))

    cancelled = db.delete_channel_user_data(path, "max", "55", now=NOW)

    assert cancelled == [int(active_id)]
    assert _raw(path, "SELECT COUNT(*) FROM waitlist WHERE channel='max' AND user_id='55'")[0][0] == 0
    texts = [row[0] for row in _raw(path, "SELECT text FROM admin_events ORDER BY id")]
    assert texts and all("данные удалены" in text for text in texts)
    assert all("Секретное" not in text for text in texts)
    assert db.get_channel_user(path, "max", "55") is None


def test_delete_telegram_user_neutralises_admin_events(path):
    db.upsert_user(path, 42, "Секретное Имя")
    booking_id = db.create_booking(path, 42, DATE, "10:00")
    assert booking_id
    db.add_admin_event(path, "new_booking", "Клиент Секретное Имя", booking_id=int(booking_id))

    db.delete_telegram_user(path, 42, now=NOW)

    texts = [row[0] for row in _raw(path, "SELECT text FROM admin_events ORDER BY id")]
    assert texts == [f"Запись №{booking_id} · данные удалены"]


def test_purge_neutralises_admin_events(path):
    db.upsert_user(path, 1, "Секретное Имя")
    booking_id = db.create_booking(path, 1, "2029-01-01", "10:00")
    assert booking_id
    db.add_admin_event(path, "new_booking", "Клиент Секретное Имя", booking_id=int(booking_id))

    result = privacy.purge_telegram_pii(path, 30, now=NOW)

    assert result["bookings"] == 1
    texts = [row[0] for row in _raw(path, "SELECT text FROM admin_events ORDER BY id")]
    assert texts == [f"Запись №{booking_id} · данные удалены"]


def test_delete_telegram_user_cancels_active_and_keeps_slot_history(path):
    db.upsert_user(path, 42, "Client")
    db.create_booking(path, 42, DATE, "10:00")
    db.record_telegram_message(path, 1, 111, 77, now=NOW)

    booking_ids = db.delete_telegram_user(path, 42, now=NOW)

    assert booking_ids == [1]
    row = _raw(
        path,
        "SELECT tg_id, status, date, time, pii_purged_at FROM bookings WHERE id = 1",
    )[0]
    assert row["tg_id"] is None and row["status"] == "cancelled"
    assert row["date"] == DATE and row["time"] == "10:00" and row["pii_purged_at"]
    assert db.get_user(path, 42) is None


# ------------------------------------------------------- notifications
class FakeBot:
    def __init__(self, delete=True, edit=True):
        self.delete = delete
        self.edit = edit
        self.deleted = []
        self.edited = []

    async def delete_message(self, chat_id, message_id):
        if not self.delete:
            raise RuntimeError("delete_not_allowed")
        self.deleted.append((chat_id, message_id))

    async def edit_message_text(self, chat_id, message_id, text):
        if not self.edit:
            raise RuntimeError("edit_not_allowed")
        self.edited.append((chat_id, message_id, text))


def _old_booking_with_message(path: str, message_id: int = 55) -> None:
    db.upsert_user(path, 1, "Old")
    booking_id = db.create_booking(path, 1, "2029-01-01", "10:00")
    assert booking_id
    db.record_telegram_message(path, booking_id, 111, message_id, now=datetime(2029, 1, 1))


def test_notification_is_deleted_after_retention(path):
    import asyncio

    _old_booking_with_message(path)
    bot = FakeBot()
    stats = asyncio.run(privacy.cleanup_due_messages(bot, path, 30, now=NOW))
    assert stats == {"deleted": 1, "replaced": 0, "failed": 0}
    assert bot.deleted == [(111, 55)]
    assert db.notification_stats(path)["pending"] == 0


def test_notification_falls_back_to_neutral_text(path):
    import asyncio

    _old_booking_with_message(path, 56)
    bot = FakeBot(delete=False)
    stats = asyncio.run(privacy.cleanup_due_messages(bot, path, 30, now=NOW))
    assert stats == {"deleted": 0, "replaced": 1, "failed": 0}
    assert bot.edited[0][2] == "Запись №1 · данные удалены"
    assert db.notification_stats(path)["pending"] == 0


def test_notification_gives_up_without_storing_content(path):
    import asyncio

    _old_booking_with_message(path, 57)
    bot = FakeBot(delete=False, edit=False)
    # Backoff means each retry only becomes due later, so advance the clock.
    for attempt in range(3):
        stats = asyncio.run(
            privacy.cleanup_due_messages(
                bot, path, 30, now=NOW + timedelta(minutes=5 * attempt), max_attempts=3
            )
        )
        assert stats["failed"] == 1
    row = _raw(path, "SELECT failed_at, attempts, last_error FROM telegram_messages")[0]
    assert row["failed_at"] and row["attempts"] == 3
    assert "55" not in (row["last_error"] or "")
    # A failed notification is terminal: no fourth attempt.
    stats = asyncio.run(
        privacy.cleanup_due_messages(bot, path, 30, now=NOW + timedelta(hours=1), max_attempts=3)
    )
    assert stats == {"deleted": 0, "replaced": 0, "failed": 0}


def test_future_booking_message_is_not_due(path):
    db.upsert_user(path, 1, "Future")
    booking_id = db.create_booking(path, 1, "2030-04-01", "10:00")
    db.record_telegram_message(path, booking_id, 111, 58, now=NOW)
    assert db.notifications_due(path, "2030-02-09", int(NOW.timestamp())) == []


def test_force_cleanup_after_user_request(path):
    import asyncio

    _old_booking_with_message(path, 59)
    db.queue_messages_for_bookings(path, [1], due_at=0)
    bot = FakeBot()
    stats = asyncio.run(privacy.cleanup_due_messages(bot, path, 30, now=NOW))
    assert stats["deleted"] == 1


# ------------------------------------------------- two-step cancel keyboards
def _callback_data(markup) -> list[str]:
    return [
        button.callback_data
        for row in markup.inline_keyboard
        for button in row
        if button.callback_data
    ]


def test_two_step_cancel_keyboards_payloads():
    from bot import keyboards

    client = keyboards.client_bookings_keyboard(
        [{"id": 5, "date": DATE, "time": "10:00", "status": "active"}]
    )
    assert "cancel|5" in _callback_data(client)
    assert "cancel_yes|5" in _callback_data(keyboards.cancel_confirm_keyboard(5))

    schedule = keyboards.schedule_keyboard(
        DATE, [{"id": 7, "time": "10:00", "name": "Тест"}]
    )
    assert "admin_cancel|7" in _callback_data(schedule)
    assert "admin_cancel_yes|7" in _callback_data(
        keyboards.admin_cancel_confirm_keyboard(7, DATE)
    )


def test_format_keyboard_offers_all_tariffs():
    from bot import keyboards

    data = _callback_data(keyboards.format_keyboard(DATE, "10:00"))
    assert f"fmt|{DATE}|10:00|diag" in data
    assert f"fmt|{DATE}|10:00|regular" in data
    assert f"fmt|{DATE}|10:00|extended" in data


def test_clear_pending_reschedule_helper(path, monkeypatch):
    from bot import channel_flow
    from bot.handlers import client as client_handlers

    monkeypatch.setattr(client_handlers, "DB_PATH", path)
    key = channel_flow.reschedule_key("telegram", "42")
    db.set_meta(path, key, "9")
    client_handlers._clear_pending_reschedule(42)
    assert db.get_meta(path, key) == ""


def test_meeting_link_and_payment_review_keyboards():
    from bot import keyboards

    with_link = keyboards.client_bookings_keyboard(
        [{"id": 5, "date": DATE, "time": "10:00", "status": "active",
          "meeting_url": "https://telemost.example/fake-uuid-2"}]
    )
    assert "link|5" in _callback_data(with_link)

    without_link = keyboards.client_bookings_keyboard(
        [{"id": 6, "date": DATE, "time": "10:00", "status": "active"}]
    )
    assert "link|6" not in _callback_data(without_link)

    review = keyboards.payment_review_keyboard(5, "prepay")
    assert "pay_ok|5|prepay" in _callback_data(review)
    assert "pay_no|5|prepay" in _callback_data(review)
    assert "receipt_done|5" in _callback_data(keyboards.receipt_done_keyboard(5))
