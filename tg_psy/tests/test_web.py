"""Website <-> bot shared-state tests (real SQLite, real processes)."""

import multiprocessing as mp
import sqlite3
from datetime import datetime, timedelta

import pytest

from bot import db, slots, web

DATE = "2030-03-12"
NOW = datetime(2030, 3, 11, 9, 0)
F = {"name": "Анна", "phone": "+7 900 000-00-00", "lang": "ru"}


@pytest.fixture
def path(tmp_path):
    p = str(tmp_path / "t.db")
    db.init_db(p)
    return p


def _day(path, start="10:00", end="13:00", date=DATE):
    db.add_availability(path, date, start, end)


def _race(args):
    path, n = args
    try:
        web.book_from_web(path, DATE, "11:00", F, f"idem-{n:020d}", "v1", (1,), now=NOW)
        return "web-ok"
    except web.SlotTaken:
        return "taken"


def _tg_race(args):
    path, n = args
    db.upsert_user(path, 1000 + n, f"u{n}")
    return "tg-ok" if db.create_booking(path, 1000 + n, DATE, "11:00") else "taken"


def test_availability_is_generated_from_windows(path):
    _day(path)
    days = web.public_availability(path, NOW)["days"]
    assert days[DATE] == [{"t": "10:00", "free": True}, {"t": "11:00", "free": True}, {"t": "12:00", "free": True}]


def test_web_booking_is_visible_to_telegram_side(path):
    _day(path)
    web.book_from_web(path, DATE, "11:00", F, "k" * 20, "v1", now=NOW)
    assert slots.get_free_slots(path, DATE, now=NOW) == ["10:00", "12:00"]
    assert not slots.is_slot_free(path, DATE, "11:00")


def test_telegram_booking_is_visible_to_website(path):
    _day(path)
    db.upsert_user(path, 5, "Tg")
    db.create_booking(path, 5, DATE, "11:00")
    day = {s["t"]: s["free"] for s in web.public_availability(path, NOW)["days"][DATE]}
    assert day == {"10:00": True, "11:00": False, "12:00": True}


def test_web_cannot_take_a_slot_already_taken_in_telegram_and_leaves_nothing_behind(path):
    _day(path)
    db.upsert_user(path, 5, "Tg")
    db.create_booking(path, 5, DATE, "11:00")
    with pytest.raises(web.SlotTaken):
        web.book_from_web(path, DATE, "11:00", F, "k" * 20, "v1", (1,), now=NOW)
    con = sqlite3.connect(path)
    assert con.execute("SELECT COUNT(*) FROM bookings").fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 0


def test_telegram_cannot_take_a_slot_already_taken_on_website(path):
    _day(path)
    web.book_from_web(path, DATE, "11:00", F, "k" * 20, "v1", now=NOW)
    db.upsert_user(path, 5, "Tg")
    assert db.create_booking(path, 5, DATE, "11:00") is None


def test_slot_outside_windows_or_past_is_rejected(path):
    _day(path)
    with pytest.raises(web.SlotGone):
        web.book_from_web(path, DATE, "15:00", F, "a" * 20, "v1", now=NOW)
    with pytest.raises(web.SlotGone):
        web.book_from_web(path, "2030-03-20", "10:00", F, "b" * 20, "v1", now=NOW)
    today = NOW.date().isoformat()
    _day(path, "08:00", "12:00", today)               # 08:00 already started at 09:00
    with pytest.raises(web.SlotGone):
        web.book_from_web(path, today, "08:00", F, "c" * 20, "v1", now=NOW)
    assert slots.get_free_slots(path, today, now=NOW) == ["10:00", "11:00"]   # past hours hidden in the bot too


def test_retry_with_same_idempotency_key_is_not_a_second_booking(path):
    _day(path)
    a = web.book_from_web(path, DATE, "10:00", F, "same" * 5, "v1", (1,), now=NOW)
    b = web.book_from_web(path, DATE, "10:00", F, "same" * 5, "v1", (1,), now=NOW)
    assert a["ref"] == b["ref"] and b["duplicate"] is True
    assert sqlite3.connect(path).execute("SELECT COUNT(*) FROM bookings").fetchone()[0] == 1


def test_revision_bumps_for_every_kind_of_change_from_any_writer(path):
    def rev():
        return sqlite3.connect(path).execute("SELECT value FROM meta WHERE key='rev'").fetchone()[0]
    seen = [int(rev())]
    db.add_availability(path, DATE, "10:00", "12:00"); seen.append(int(rev()))
    db.upsert_user(path, 5, "Tg")
    bid = db.create_booking(path, 5, DATE, "10:00"); seen.append(int(rev()))
    db.cancel_booking(path, bid); seen.append(int(rev()))
    web.book_from_web(path, DATE, "11:00", F, "z" * 20, "v1", now=NOW); seen.append(int(rev()))
    db.clear_availability(path, DATE); seen.append(int(rev()))
    assert seen == sorted(set(seen)), seen            # strictly increasing after each change


def test_cancel_in_bot_reopens_slot_for_website(path):
    _day(path)
    r = web.book_from_web(path, DATE, "11:00", F, "k" * 20, "v1", now=NOW)
    db.cancel_booking(path, r["id"])
    assert {s["t"]: s["free"] for s in web.public_availability(path, NOW)["days"][DATE]}["11:00"] is True


def test_close_day_removes_day_from_website(path):
    _day(path)
    web.book_from_web(path, DATE, "11:00", F, "k" * 20, "v1", now=NOW)
    db.cancel_bookings_for_date(path, DATE); db.clear_availability(path, DATE)
    assert DATE not in web.public_availability(path, NOW)["days"]


def test_public_availability_contains_no_personal_data(path):
    _day(path)
    web.book_from_web(path, DATE, "11:00", {**F, "name": "СекретноеИмя", "phone": "+79991234567"}, "k" * 20, "v1", now=NOW)
    dump = repr(web.public_availability(path, NOW))
    assert "Секретное" not in dump and "9991234567" not in dump


def test_bot_sees_website_client_name_and_contacts(path):
    _day(path)
    web.book_from_web(path, DATE, "11:00", {**F, "social": "@anna"}, "k" * 20, "v1", now=NOW)
    b = db.get_bookings_for_date(path, DATE)[0]
    assert b["name"] == "Анна" and b["source"] == "web" and b["tg_id"] is None and b["social"] == "@anna"


def test_20_processes_race_for_one_slot_exactly_one_wins(path):
    _day(path)
    with mp.get_context("spawn").Pool(10) as pool:
        res = pool.map(_race, [(path, i) for i in range(20)])
    assert res.count("web-ok") == 1 and res.count("taken") == 19, res
    assert sqlite3.connect(path).execute("SELECT COUNT(*) FROM bookings WHERE status='active'").fetchone()[0] == 1


def test_mixed_telegram_and_website_race_exactly_one_wins(path):
    _day(path)
    with mp.get_context("spawn").Pool(10) as pool:
        a = pool.map_async(_race, [(path, i) for i in range(10)])
        b = pool.map_async(_tg_race, [(path, i) for i in range(10)])
        res = a.get() + b.get()
    assert sum(r.endswith("-ok") for r in res) == 1, res
    assert sqlite3.connect(path).execute("SELECT COUNT(*) FROM bookings WHERE status='active'").fetchone()[0] == 1


def test_outbox_delivery_retry_and_render_escapes_markup(path):
    _day(path)
    web.book_from_web(path, DATE, "11:00", {**F, "name": "<b>X</b>"}, "k" * 20, "v1", (111, 222), now=NOW)
    due = web.outbox_due(path)
    assert len(due) == 2
    assert "&lt;b&gt;X&lt;/b&gt;" in web.render_notification(due[0]) and "<b>X</b>" not in web.render_notification(due[0])
    web.outbox_ok(path, due[0]["outbox_id"])
    web.outbox_fail(path, due[1]["outbox_id"], 0, "network down")
    assert web.outbox_due(path) == [] and web.outbox_stats(path)["pending"] == 1


def test_retention_erases_only_old_website_personal_data(path):
    _day(path, date="2030-01-01"); _day(path)
    web.book_from_web(path, "2030-01-01", "10:00", F, "o" * 20, "v1", now=datetime(2029, 12, 30, 9, 0))
    web.book_from_web(path, DATE, "10:00", F, "n" * 20, "v1", now=NOW)
    assert web.purge_web_pii(path, 30, now=NOW) == 1
    con = sqlite3.connect(path)
    old = con.execute("SELECT client_name, phone, ref FROM bookings WHERE date='2030-01-01'").fetchone()
    new = con.execute("SELECT client_name FROM bookings WHERE date=?", (DATE,)).fetchone()
    assert old[0] is None and old[1] is None and old[2] and new[0] == "Анна"


LEGACY_SCHEMA = """
CREATE TABLE users (tg_id INTEGER PRIMARY KEY, name TEXT, created_at TEXT);
CREATE TABLE availability (id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, start TEXT, end TEXT);
CREATE TABLE bookings (id INTEGER PRIMARY KEY AUTOINCREMENT, tg_id INTEGER, date TEXT, time TEXT,
                       status TEXT DEFAULT 'active', created_at TEXT);
CREATE UNIQUE INDEX idx_bookings_active_slot ON bookings (date, time) WHERE status = 'active';
INSERT INTO users VALUES (7, 'Old Client', '2030-01-01T10:00:00');
INSERT INTO availability (date, start, end) VALUES ('2030-03-12', '10:00', '14:00');
INSERT INTO bookings (tg_id, date, time, status, created_at) VALUES
  (7, '2030-03-12', '10:00', 'active', '2030-01-01T10:00:00'),
  (7, '2030-03-12', '11:00', 'cancelled', '2030-01-01T10:00:00');
"""


def test_migration_is_idempotent_and_keeps_existing_data(tmp_path):
    """An existing bookings.db from the Telegram-only bot must survive the upgrade untouched."""
    p = str(tmp_path / "legacy.db")
    con = sqlite3.connect(p); con.executescript(LEGACY_SCHEMA); con.commit(); con.close()
    db.init_db(p); db.init_db(p)                   # twice
    con = sqlite3.connect(p)
    assert con.execute("SELECT id, tg_id, date, time, status FROM bookings ORDER BY id").fetchall() == [
        (1, 7, "2030-03-12", "10:00", "active"), (2, 7, "2030-03-12", "11:00", "cancelled")]
    assert con.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1
    assert con.execute("SELECT DISTINCT source FROM bookings").fetchall() == [("telegram",)]
    # the old Telegram booking blocks the slot for the website straight away
    day = {s["t"]: s["free"] for s in web.public_availability(p, NOW)["days"]["2030-03-12"]}
    assert day["10:00"] is False and day["11:00"] is True
