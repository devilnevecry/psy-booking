"""What the psychologist sees in /admin for Telegram clients vs website clients."""

from bot import db, web
from bot.handlers import admin, client_label, web_contact

DATE = "2030-03-12"


def test_schedule_shows_profile_link_for_telegram_and_contacts_for_website(tmp_path):
    path = str(tmp_path / "t.db")
    db.init_db(path)
    db.add_availability(path, DATE, "10:00", "13:00")
    db.upsert_user(path, 42, "Tg Client")
    db.create_booking(path, 42, DATE, "10:00")
    web.book_from_web(path, DATE, "11:00", {"name": "Анна <b>", "phone": "+7 900 1", "social": "@anna"},
                      "k" * 20, "v1", now=__import__("datetime").datetime(2030, 3, 11, 9, 0))
    admin.DB_PATH = path
    text = admin._schedule_text(DATE)
    assert 'tg://user?id=42' in text                      # clickable profile for the Telegram client
    assert "🌐" in text and "+7 900 1" in text and "@anna" in text   # website client: contacts shown
    assert "<b>" not in text.split("Записи:")[1].replace("<b>Записи:</b>", "")  # client input is escaped
    assert "&lt;b&gt;" in text


def test_labels(tmp_path):
    assert "tg://user?id=5" in client_label({"tg_id": 5, "name": "X"})
    assert client_label({"tg_id": None, "name": "Y", "phone": "1"}).startswith("🌐")
    assert web_contact({"name": None, "phone": None, "social": "@s"}) == "Без имени · @s"
