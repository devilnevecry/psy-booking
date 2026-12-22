from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest

from bot import config, db, slots


@pytest.fixture
def schedule(tmp_path):
    path = str(tmp_path / "schedule.db")
    db.init_db(path)
    day = (config.now_local().date() + timedelta(days=2)).isoformat()
    db.add_availability(path, day, "10:00", "13:00")
    return path, day


def test_overlap_both_orders_and_window_boundary(schedule):
    path, day = schedule
    first = db.create_booking(path, 1, day, "10:00", format="extended")
    assert first and slots.get_free_slots(path, day) == ["12:00"]
    assert not db.create_channel_booking(path, "vk", "2", day, "11:00")
    assert not db.reschedule_booking(path, first, "telegram", "1", day, "12:00")
    assert db.get_booking_full(path, first)["status"] == "active"
    assert db.cancel_booking(path, first)
    assert db.create_channel_booking(path, "max", "2", day, "11:00")
    assert not db.create_booking(path, 1, day, "10:00", format="extended")
    assert db.create_booking(path, 1, day, "10:00", format="regular")


@pytest.mark.parametrize("state", ["paid", "awaiting_final", "prepay_submitted"])
def test_move_preserves_payment_and_review_target(schedule, state):
    path, day = schedule
    old = db.create_booking(path, 1, day, "10:00", payment_state=state, payment_prepay_amount=750)
    new = db.reschedule_booking(path, old, "telegram", "1", day, "11:00")
    row = db.payment_booking(path, old)
    assert new and row["id"] == new and row["payment_prepay_amount"] == 750
    assert row["payment_state"] == state == db.get_user_bookings(path, 1)[0]["payment_state"]
    assert not db.mark_payment_verified(path, old, "prepay")


@pytest.mark.parametrize("channel", ["telegram", "vk", "max"])
def test_parallel_unpaid_requests(schedule, channel):
    path, day = schedule
    ready = Barrier(2)

    def reserve(time):
        ready.wait()
        return db.create_channel_booking(path, channel, "7", day, time)

    with ThreadPoolExecutor(2) as pool:
        assert sum(bool(i) for i in pool.map(reserve, ["10:00", "12:00"])) == 1


def test_past_and_removed_windows(schedule):
    path, day = schedule
    db.add_availability(path, "2020-01-01", "10:00", "12:00")
    assert not slots.get_free_slots(path, "2020-01-01")
    db.clear_availability(path, day)
    assert not db.create_booking(path, 1, day, "10:00", require_window=True)


@pytest.mark.parametrize("delivered", [True, False])
def test_payment_review_delivery(schedule, monkeypatch, delivered):
    import asyncio
    from contextlib import asynccontextmanager
    import aiogram
    from bot import payment

    path, day = schedule
    monkeypatch.setattr(config, "DB_PATH", path)
    monkeypatch.setattr(config, "ADMIN_IDS", (123,))
    monkeypatch.setattr(config, "BOT_TOKEN", "test")
    monkeypatch.setattr(payment, "ocr_extract", lambda image: "")
    booking = db.create_channel_booking(path, "vk", "7", day, "10:00")
    result = payment.submit_payment_proof(path, "vk", "7", b"photo")
    calls = []

    class FakeBot:
        @asynccontextmanager
        async def context(self):
            yield self

        async def send_photo(self, admin, photo, **kwargs):
            calls.append((admin, photo.data, kwargs["reply_markup"].inline_keyboard[0][0].callback_data))
            if not delivered:
                raise OSError("offline")

    monkeypatch.setattr(aiogram, "Bot", lambda token: FakeBot())
    asyncio.run(payment.forward_proof("vk", result, b"photo"))
    assert calls == [(123, b"photo", f"pay_ok|{booking}|prepay")]
    row = db.get_booking_full(path, booking)
    assert row["payment_state"] == ("prepay_submitted" if delivered else "awaiting_prepay")
    assert bool(row["proof_hash"]) == delivered


def test_public_tariffs_match_bot_and_calendar():
    import json
    import re
    from pathlib import Path
    from bot import ics, payment

    site = Path(__file__).resolve().parents[2] / "site"
    html = (site / "index.html").read_text(encoding="utf-8")
    english = (site / "js/i18n.js").read_text(encoding="utf-8")
    offers = re.findall(r'\{"@type": "Offer",[^{}]+\}', html)
    assert len(offers) == 3
    for n, code in enumerate(("diag", "regular", "extended"), 1):
        price, minutes = payment.FORMAT_PRICES[code], ics.FORMAT_DURATIONS[code]
        offer = json.loads(offers[n - 1])
        assert offer["price"] == price and f"{minutes} минут" in offer["description"]
        assert f'price{n}_duration">{minutes} минут' in html
        assert f'price{n}_price">{price} ₽' in html
        assert f"price{n}_duration: '{minutes} minutes'" in english
        assert f"price{n}_price: '{price} RUB'" in english
