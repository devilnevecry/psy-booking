"""Shared VK/MAX conversation: consent, slot reservation, cancellation, erasure."""

from datetime import timedelta
from pathlib import Path

import pytest

from bot import channel_flow, config, db

DATE = (config.now_local().date() + timedelta(days=3)).isoformat()


@pytest.fixture()
def path(tmp_path: Path) -> str:
    p = str(tmp_path / "flow.db")
    db.init_db(p)
    db.add_availability(p, DATE, "10:00", "13:00")
    return p


def _buttons(reply):
    return [button["payload"] for row in (reply[1] or []) for button in row]


def test_booking_is_blocked_until_consent(path):
    reply = channel_flow.handle(path, "vk", "42", "Тест", "book")[0]
    assert "Согласие" in reply[0]
    assert "consent|yes" in _buttons(reply)
    assert db.get_channel_bookings(path, "vk", "42", active_only=True) == []


def test_full_booking_flow_and_duplicate_protection(path):
    channel_flow.handle(path, "vk", "42", "Тест", "consent|yes")

    dates = channel_flow.handle(path, "vk", "42", "Тест", "book")[0]
    assert f"date|{DATE}" in _buttons(dates)

    times = channel_flow.handle(path, "vk", "42", "Тест", f"date|{DATE}")[0]
    assert f"time|{DATE}|10:00" in _buttons(times)

    fmt_choice = channel_flow.handle(path, "vk", "42", "Тест", f"time|{DATE}|10:00")[0]
    assert f"fmt|{DATE}|10:00|diag" in _buttons(fmt_choice)
    assert f"fmt|{DATE}|10:00|regular" in _buttons(fmt_choice)
    assert f"fmt|{DATE}|10:00|extended" in _buttons(fmt_choice)

    confirm = channel_flow.handle(path, "vk", "42", "Тест", f"fmt|{DATE}|10:00|regular")[0]
    assert f"confirm|{DATE}|10:00|regular" in _buttons(confirm)

    result = channel_flow.handle(path, "vk", "42", "Тест", f"confirm|{DATE}|10:00|regular")[0]
    assert "осталось подтвердить предоплатой" in result[0]
    assert "Вы записаны" not in result[0]

    bookings = db.get_channel_bookings(path, "vk", "42")
    assert len(bookings) == 1
    assert bookings[0]["channel"] == "vk"
    assert bookings[0]["channel_user_id"] == "42"

    # The same slot cannot be taken by another channel.
    db.set_channel_consent(path, "max", "77", config.CONSENT_VERSION)
    channel_flow.handle(path, "max", "77", "Другой", f"consent|yes")
    again = channel_flow.handle(path, "max", "77", "Другой", f"confirm|{DATE}|10:00")[0]
    assert "заняли" in again[0]
    assert db.get_channel_bookings(path, "max", "77") == []


def test_consent_version_change_forces_reconsent(path):
    db.set_channel_consent(path, "vk", "42", "consent-2020-01-01")
    reply = channel_flow.handle(path, "vk", "42", "Тест", "book")[0]
    assert "Согласие" in reply[0]


def test_my_bookings_and_cancel(path):
    channel_flow.handle(path, "vk", "42", "Тест", "consent|yes")
    channel_flow.handle(path, "vk", "42", "Тест", f"confirm|{DATE}|11:00")
    booking = db.get_channel_bookings(path, "vk", "42")[0]

    listing = channel_flow.handle(path, "vk", "42", "Тест", "my")[0]
    assert "11:00" in listing[0]
    assert f"cancel|{booking['id']}" in _buttons(listing)

    question = channel_flow.handle(path, "vk", "42", "Тест", f"cancel|{booking['id']}")[0]
    assert f"cancel_yes|{booking['id']}" in _buttons(question)

    done = channel_flow.handle(path, "vk", "42", "Тест", f"cancel_yes|{booking['id']}")[0]
    assert "отменена" in done[0]
    assert db.get_channel_bookings(path, "vk", "42", active_only=True) == []


def test_client_cannot_cancel_another_users_booking(path):
    channel_flow.handle(path, "vk", "42", "Тест", "consent|yes")
    channel_flow.handle(path, "vk", "42", "Тест", f"confirm|{DATE}|11:00")
    booking = db.get_channel_bookings(path, "vk", "42")[0]

    reply = channel_flow.handle(path, "max", "99", "Чужой", f"cancel_yes|{booking['id']}")[0]
    assert "не найдена" in reply[0]
    assert db.get_channel_bookings(path, "vk", "42", active_only=True)


def test_delete_me_erases_profile_and_cancels_booking(path):
    channel_flow.handle(path, "max", "55", "Тест", "consent|yes")
    channel_flow.handle(path, "max", "55", "Тест", f"confirm|{DATE}|11:00")
    booking = db.get_channel_bookings(path, "max", "55")[0]
    db.save_meeting(path, int(booking["id"]), "m1", "https://telemost.yandex.ru/j/m1")
    db.add_admin_event(path, "new_booking", "Клиент Тест, запись", booking_id=int(booking["id"]))

    confirm = channel_flow.handle(path, "max", "55", "Тест", "delete_me")[0]
    assert "delete_yes" in _buttons(confirm)

    done = channel_flow.handle(path, "max", "55", "Тест", "delete_yes")[0]
    assert "данные удалены" in done[0]

    assert db.get_channel_user(path, "max", "55") is None
    full = db.get_booking_full(path, int(booking["id"]))
    assert full["status"] == "cancelled"
    assert full["client_name"] is None
    assert full["meeting_url"] is None
    assert full["pii_purged_at"]


def test_unknown_action_returns_menu(path):
    reply = channel_flow.handle(path, "vk", "42", "Тест", "teleport")[0]
    assert "Не поняла" in reply[0]
    assert "book" in _buttons(reply)


def _deep_payload(date: str, time: str) -> str:
    return f"/start book_{date.replace('-', '')}_{time.replace(':', '')}"


def test_deep_link_with_consent_goes_straight_to_confirm(path):
    db.set_channel_consent(path, "max", "77", config.CONSENT_VERSION)
    reply = channel_flow.handle(path, "max", "77", "Тест", _deep_payload(DATE, "10:00"))[0]
    assert f"confirm|{DATE}|10:00" in _buttons(reply)


def test_deep_link_without_consent_resumes_after_consent(path):
    reply = channel_flow.handle(path, "vk", "42", "Тест", _deep_payload(DATE, "11:00"))[0]
    assert "Согласие" in reply[0]
    assert "consent|yes" in _buttons(reply)

    after = channel_flow.handle(path, "vk", "42", "Тест", "consent|yes")[0]
    assert f"confirm|{DATE}|11:00" in _buttons(after)


def test_deep_link_invalid_payload_falls_back_to_welcome(path):
    reply = channel_flow.handle(path, "vk", "42", "Тест", "/start book_99999999_9999")[0]
    assert "confirm|" not in str(_buttons(reply))
    assert "book" in _buttons(reply)


def test_reschedule_flow_moves_booking(path):
    booking_id = db.create_channel_booking(
        path, "vk", "42", DATE, "10:00", name="Тест", consent_version=config.CONSENT_VERSION
    )
    db.set_channel_consent(path, "vk", "42", config.CONSENT_VERSION)

    mine = channel_flow.handle(path, "vk", "42", "Тест", "my")[0]
    assert f"reschedule|{booking_id}" in _buttons(mine)
    assert f"cancel|{booking_id}" in _buttons(mine)

    dates = channel_flow.handle(path, "vk", "42", "Тест", f"reschedule|{booking_id}")[0]
    assert "новую дату" in dates[0]

    confirm = channel_flow.handle(path, "vk", "42", "Тест", f"time|{DATE}|12:00")[0]
    assert f"confirm_reschedule|{DATE}|12:00" in _buttons(confirm)

    done = channel_flow.handle(path, "vk", "42", "Тест", f"confirm_reschedule|{DATE}|12:00")[0]
    assert "перенесена" in done[0].lower()
    assert db.get_booking_full(path, booking_id)["status"] == "cancelled"
    active = db.get_channel_bookings(path, "vk", "42", active_only=True)
    assert [(b["date"], b["time"]) for b in active] == [(DATE, "12:00")]


def test_waitlist_subscribe_from_taken_reply(path):
    owner_id = db.create_channel_booking(
        path, "max", "77", DATE, "11:00", name="Владелец",
        consent_version=config.CONSENT_VERSION,
    )
    assert owner_id
    db.set_channel_consent(path, "vk", "42", config.CONSENT_VERSION)

    taken = channel_flow.handle(path, "vk", "42", "Тест", f"confirm|{DATE}|11:00")[0]
    assert f"waitlist|{DATE}|11:00" in _buttons(taken)

    reply = channel_flow.handle(path, "vk", "42", "Тест", f"waitlist|{DATE}|11:00")[0]
    assert "листе ожидания" in reply[0]
    assert db.waitlist_due(path, "2000-01-01T00:00:00") == []  # slot still taken

    db.cancel_booking(path, owner_id)
    waiters = db.waitlist_due(path, "2000-01-01T00:00:00")
    assert any(w["user_id"] == "42" and w["time"] == "11:00" for w in waiters)


def test_format_from_deep_link_reaches_booking(path):
    db.set_channel_consent(path, "max", "77", config.CONSENT_VERSION)
    payload = _deep_payload(DATE, "10:00") + "_extended"
    reply = channel_flow.handle(path, "max", "77", "Тест", payload)[0]
    assert f"confirm|{DATE}|10:00|extended" in _buttons(reply)
    assert "Расширенная" in reply[0]

    done = channel_flow.handle(path, "max", "77", "Тест", f"confirm|{DATE}|10:00|extended")[0]
    assert "Расширенная" in done[0]
    booking = db.get_channel_bookings(path, "max", "77", active_only=True)[0]
    assert booking["format"] == "extended"


def test_format_step_after_time_choice_stores_format(path):
    db.set_channel_consent(path, "vk", "42", config.CONSENT_VERSION)
    choice = channel_flow.handle(path, "vk", "42", "Тест", f"time|{DATE}|10:00")[0]
    assert "формат" in choice[0].lower()
    assert f"fmt|{DATE}|10:00|extended" in _buttons(choice)

    confirm = channel_flow.handle(path, "vk", "42", "Тест", f"fmt|{DATE}|10:00|extended")[0]
    assert f"confirm|{DATE}|10:00|extended" in _buttons(confirm)

    channel_flow.handle(path, "vk", "42", "Тест", f"confirm|{DATE}|10:00|extended")
    booking = db.get_channel_bookings(path, "vk", "42", active_only=True)[0]
    assert booking["format"] == "extended"


def test_stale_pending_reschedule_cleared_by_book(path):
    booking_id = db.create_channel_booking(
        path, "vk", "42", DATE, "10:00", name="Тест",
        consent_version=config.CONSENT_VERSION, format="extended",
    )
    db.set_channel_consent(path, "vk", "42", config.CONSENT_VERSION)
    channel_flow.handle(path, "vk", "42", "Тест", f"reschedule|{booking_id}")
    channel_flow.handle(path, "vk", "42", "Тест", "book")

    reply = channel_flow.handle(path, "vk", "42", "Тест", f"time|{DATE}|12:00")[0]
    buttons = _buttons(reply)
    assert not any(b.startswith("confirm_reschedule|") for b in buttons)
    assert f"fmt|{DATE}|12:00|regular" in buttons

    channel_flow.handle(path, "vk", "42", "Тест", f"fmt|{DATE}|12:00|regular")
    channel_flow.handle(path, "vk", "42", "Тест", f"confirm|{DATE}|12:00|regular")
    assert db.get_booking_full(path, booking_id)["status"] == "active"
    assert db.get_booking_full(path, booking_id)["time"] == "10:00"


def test_stale_pending_reschedule_cleared_by_menu(path):
    booking_id = db.create_channel_booking(
        path, "vk", "42", DATE, "10:00", name="Тест",
        consent_version=config.CONSENT_VERSION,
    )
    db.set_channel_consent(path, "vk", "42", config.CONSENT_VERSION)
    channel_flow.handle(path, "vk", "42", "Тест", f"reschedule|{booking_id}")
    channel_flow.handle(path, "vk", "42", "Тест", "menu")

    reply = channel_flow.handle(path, "vk", "42", "Тест", f"time|{DATE}|11:00")[0]
    buttons = _buttons(reply)
    assert not any(b.startswith("confirm_reschedule|") for b in buttons)
    assert f"fmt|{DATE}|11:00|diag" in buttons
    assert db.get_booking_full(path, booking_id)["status"] == "active"


def test_reschedule_keeps_format_without_asking(path):
    db.add_availability(path, DATE, "12:00", "13:30")
    booking_id = db.create_channel_booking(
        path, "vk", "42", DATE, "10:00", name="Тест",
        consent_version=config.CONSENT_VERSION, format="extended",
    )
    db.set_channel_consent(path, "vk", "42", config.CONSENT_VERSION)
    channel_flow.handle(path, "vk", "42", "Тест", f"reschedule|{booking_id}")

    reply = channel_flow.handle(path, "vk", "42", "Тест", f"time|{DATE}|12:00")[0]
    buttons = _buttons(reply)
    assert f"confirm_reschedule|{DATE}|12:00" in buttons
    assert not any(b.startswith("fmt|") for b in buttons)

    channel_flow.handle(path, "vk", "42", "Тест", f"confirm_reschedule|{DATE}|12:00")
    moved = db.get_channel_bookings(path, "vk", "42", active_only=True)[0]
    assert moved["format"] == "extended"


def test_reserve_sets_payment_state_and_instructions(path, monkeypatch):
    from bot import config as bot_config

    monkeypatch.setattr(bot_config, "PAYMENT_DETAILS", "", raising=False)
    channel_flow.handle(path, "vk", "42", "Тест", "consent|yes")
    channel_flow.handle(path, "vk", "42", "Тест", f"time|{DATE}|10:00")
    channel_flow.handle(path, "vk", "42", "Тест", f"fmt|{DATE}|10:00|regular")
    done = channel_flow.handle(path, "vk", "42", "Тест", f"confirm|{DATE}|10:00|regular")[0]
    assert "Предоплата 50%: 750 ₽" in done[0]
    booking = db.get_channel_bookings(path, "vk", "42", active_only=True)[0]
    assert booking["payment_state"] == "awaiting_prepay"


def test_meeting_link_button_and_reply(path):
    booking_id = db.create_channel_booking(
        path, "vk", "42", DATE, "10:00", name="Тест",
        consent_version=config.CONSENT_VERSION,
    )
    db.set_channel_consent(path, "vk", "42", config.CONSENT_VERSION)
    db.save_meeting(
        path, int(booking_id), "m-link", "https://telemost.example/fake-uuid-1"
    )

    mine = channel_flow.handle(path, "vk", "42", "Тест", "my")[0]
    assert f"link|{booking_id}" in _buttons(mine)

    reply = channel_flow.handle(path, "vk", "42", "Тест", f"link|{booking_id}")[0]
    assert "https://telemost.example/fake-uuid-1" in reply[0]

    other = channel_flow.handle(path, "vk", "99", "Чужой", f"link|{booking_id}")[0]
    assert "недоступна" in other[0]
    assert "fake-uuid-1" not in other[0]


def test_book_with_empty_schedule_reports_no_slots(tmp_path):
    p = str(tmp_path / "empty.db")
    db.init_db(p)
    db.set_channel_consent(p, "vk", "42", config.CONSENT_VERSION)

    reply = channel_flow.handle(p, "vk", "42", "Тест", "book")[0]
    assert "Свободных слотов пока нет" in reply[0]
    assert "book" in _buttons(reply)
