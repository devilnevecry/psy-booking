"""Channel-neutral booking conversation for the VK and MAX bots.

Telegram keeps its own aiogram handlers; VK and MAX share this engine so the
schedule rules, consent gate and reservation logic are identical everywhere.

``handle()`` is pure with respect to the transport: it returns a list of
``(text, buttons)`` messages and never talks to a platform API.
"""

from __future__ import annotations

from typing import Any

from bot import config, db, payment
from bot.channels import label as channel_label
from bot.slots import format_date_label, get_free_slots, upcoming_dates

Button = dict[str, Any]
Reply = tuple[str, list[list[Button]] | None]

MENU_BUTTONS: list[list[Button]] = [
    [{"label": "📅 Записаться", "payload": "book"}],
    [{"label": "📋 Мои записи", "payload": "my"}],
    [{"label": "🔐 Данные и права", "payload": "privacy"}],
]

HELP_TEXT = (
    "ℹ️ Помощь\n\n"
    "• «Записаться» — выбрать дату и свободное время.\n"
    "• «Мои записи» — посмотреть и отменить запись.\n"
    "• «Данные и права» — как обрабатываются ваши данные.\n\n"
    "Ссылку на видеовстречу в Яндекс Телемосте пришлём сюда за 15 минут "
    "до консультации."
)

PRIVACY_TEXT = (
    "🔐 <b>Данные и ваши права</b>\n\n"
    "Мы храним ваш ID в этом мессенджере, имя профиля, выбранное время "
    "консультации и версию согласия. Данные нужны, чтобы забронировать время, "
    "связаться с вами и отправить ссылку на встречу.\n\n"
    "Срок хранения — 30 дней после даты консультации, затем данные "
    "обезличиваются. Ссылку на Телемост отправляем за 15 минут до начала.\n\n"
    "Подробности: https://juliaturbasova.ru/docs/privacy.html и "
    "https://juliaturbasova.ru/docs/consent.html\n\n"
    "Удалить свои данные: «Удалить мои данные» ниже."
)

CONSENT_TEXT = (
    "🔐 <b>Согласие на обработку персональных данных</b>\n\n"
    "Скриншот оплаты передаётся администратору в Telegram для проверки. "
    "В VK и MAX сумма также распознаётся автоматически, а хеш помогает выявить повторы.\n\n"
    "Для записи нужно ваше согласие.\n\n"
    "<b>Что обрабатываем:</b> ID и имя профиля в этом мессенджере, выбранные "
    "дату и время консультации, версию согласия, историю записей.\n\n"
    "<b>Зачем:</b> чтобы забронировать время, подтвердить запись, провести "
    "консультацию, отправить ссылку на видеовстречу и подтвердить факт "
    "согласия по закону.\n\n"
    "<b>Срок:</b> до 30 дней после даты консультации, затем данные "
    "обезличиваются.\n\n"
    f"Документы: https://juliaturbasova.ru/docs/privacy.html · "
    f"https://juliaturbasova.ru/docs/consent.html\n\n"
    "Нажимая «Согласен(на)», вы подтверждаете, что вам исполнилось 18 лет, "
    "и даёте согласие на обработку данных на указанных условиях."
)

DECLINE_TEXT = (
    "Без согласия на обработку персональных данных запись через бота "
    "невозможна — это техническое ограничение.\n\n"
    "Вы можете связаться напрямую:\n"
    "• Telegram: https://t.me/psycho_julia\n"
    "• E-mail: juliaturbasova@yandex.ru"
)

CONSENT_BUTTONS: list[list[Button]] = [
    [{"label": "✅ Согласен(на)", "payload": "consent|yes", "color": "positive"}],
    [{"label": "❌ Не согласен(на)", "payload": "consent|no", "color": "negative"}],
]

_BOOKING_ACTIONS = {"book", "my", "confirm", "date", "time"}

FORMAT_LABELS = {
    "diag": "Диагностическая консультация (60 минут)",
    "regular": "Регулярная сессия (60 минут)",
    "extended": "Расширенная сессия (80 минут)",
}
FORMAT_CODES = frozenset(FORMAT_LABELS)


def parse_start_payload(text: str | None) -> tuple[str, str, str | None] | None:
    """Parse a website deep-link payload ``book_YYYYMMDD_HHMM[_<format>]``."""
    raw = (text or "").strip()
    if not raw.startswith("/start"):
        return None
    parts = raw.split(maxsplit=1)
    if len(parts) != 2:
        return None
    payload = parts[1].strip()
    if not payload.startswith("book_"):
        return None
    stamp = payload[5:]
    if len(stamp) < 13 or stamp[8] != "_":
        return None
    date = f"{stamp[0:4]}-{stamp[4:6]}-{stamp[6:8]}"
    time = f"{stamp[9:11]}:{stamp[11:13]}"
    if not _valid_date(date):
        return None
    fmt = None
    suffix = stamp[13:]
    if suffix.startswith("_") and suffix[1:] in FORMAT_CODES:
        fmt = suffix[1:]
    return date, time, fmt


def reschedule_key(channel: str, user_id: str) -> str:
    return f"channel_pending_reschedule:{(channel or '').lower()}:{user_id}"


def pending_format(path, channel, user_id):
    pending = db.get_meta(path, reschedule_key(channel, user_id))
    if pending and pending.isdigit():
        booking = db.get_booking_full(path, int(pending))
        if booking and booking["status"] == "active":
            return booking["format"]
    return None


def _clear_pending_reschedule(path: str, channel: str, user_id: str) -> None:
    db.set_meta(path, reschedule_key(channel, user_id), "")


def _has_date_buttons(rows: list[list[Button]] | None) -> bool:
    return any(
        str(button.get("payload", "")).startswith("date|")
        for row in (rows or [])
        for button in row
    )


def _pending_key(channel: str, user_id: str) -> str:
    return f"channel_pending:{(channel or '').lower()}:{user_id}"


def handle(
    path: str,
    channel: str,
    user_id: str,
    name: str | None,
    action: str,
) -> list[Reply]:
    """Run one step of the conversation and return the replies to send."""
    action = (action or "").strip()
    lower = action.lower()
    db.upsert_channel_user(path, channel, user_id, name)

    preset = parse_start_payload(action)
    if preset:
        _clear_pending_reschedule(path, channel, user_id)
        preset_date, preset_time, preset_fmt = preset
        if not db.has_channel_consent(path, channel, user_id, config.CONSENT_VERSION):
            db.set_meta(
                path,
                _pending_key(channel, user_id),
                f"{preset_date}|{preset_time}|{preset_fmt or ''}",
            )
            return [(CONSENT_TEXT, CONSENT_BUTTONS)]
        return [_confirm_reply(path, preset_date, preset_time, fmt=preset_fmt)]

    if lower in {"start", "/start", "menu", "/menu", "help", "/help"}:
        _clear_pending_reschedule(path, channel, user_id)
        if lower in {"help", "/help"}:
            return [(HELP_TEXT, MENU_BUTTONS)]
        return [(_welcome(name), MENU_BUTTONS)]

    if lower in {"privacy", "/privacy"}:
        return [(PRIVACY_TEXT, [[{"label": "🗑 Удалить мои данные", "payload": "delete_me"}],
                                [{"label": "🏠 В меню", "payload": "menu"}]])]

    if lower in {"delete_me", "/delete_me"}:
        return [(
            "Удалить ваши данные из бота?\n\n"
            "Активные записи будут отменены, профиль удалён. Это действие "
            "нельзя отменить.",
            [[{"label": "🗑 Да, удалить", "payload": "delete_yes", "color": "negative"}],
             [{"label": "Отмена", "payload": "menu"}]],
        )]

    if lower == "delete_yes":
        booking_ids = db.delete_channel_user_data(path, channel, user_id)
        note = (
            f"Отменено записей: {len(booking_ids)}. " if booking_ids else ""
        )
        return [(
            "✅ Ваши данные удалены. " + note +
            "Профиль в боте удалён. Если захотите записаться снова — начните с «Записаться».",
            MENU_BUTTONS,
        )]

    if lower.startswith("consent|"):
        verdict = lower.split("|", 1)[1]
        if verdict == "yes":
            db.set_channel_consent(path, channel, user_id, config.CONSENT_VERSION)
            pending = db.get_meta(path, _pending_key(channel, user_id))
            if pending and "|" in pending:
                db.set_meta(path, _pending_key(channel, user_id), "")
                pending_parts = pending.split("|")
                pending_fmt = pending_parts[2] if len(pending_parts) > 2 and pending_parts[2] in FORMAT_CODES else None
                return [_confirm_reply(path, pending_parts[0], pending_parts[1], fmt=pending_fmt)]
            dates = _dates_buttons(path)
            if not _has_date_buttons(dates):
                return [("✅ Спасибо, согласие сохранено.\n\n😔 Свободных слотов пока нет. Попробуйте зайти позже.", MENU_BUTTONS)]
            return [("✅ Спасибо, согласие сохранено.\n\nВыберите дату консультации:", dates)]
        return [(DECLINE_TEXT, MENU_BUTTONS)]

    # ---- everything below needs a current consent -------------------------
    if _action_kind(lower) in {"book", "my", "date", "time", "fmt", "confirm", "reschedule", "confirm_reschedule", "waitlist"}:
        if not db.has_channel_consent(path, channel, user_id, config.CONSENT_VERSION):
            return [(CONSENT_TEXT, CONSENT_BUTTONS)]

    if lower == "book":
        _clear_pending_reschedule(path, channel, user_id)
        dates = _dates_buttons(path)
        if not _has_date_buttons(dates):
            return [("😔 Свободных слотов пока нет. Попробуйте зайти позже.", MENU_BUTTONS)]
        return [("📅 Выберите дату консультации:", dates)]

    if lower.startswith("date|"):
        date = lower.split("|", 1)[1]
        return [_times_reply(path, date, pending_format(path, channel, user_id))]

    if lower.startswith("time|"):
        parts = lower.split("|")
        if len(parts) != 3:
            return [("Некорректные данные. Начните заново: /start", MENU_BUTTONS)]
        pending_id = db.get_meta(path, reschedule_key(channel, user_id))
        if pending_id and str(pending_id).isdigit():
            return [_reschedule_confirm_reply(path, channel, user_id, int(pending_id), parts[1], parts[2])]
        return [_format_reply(path, parts[1], parts[2])]

    if lower.startswith("fmt|"):
        parts = lower.split("|")
        if len(parts) != 4 or parts[3] not in FORMAT_CODES:
            return [("Некорректные данные. Начните заново: /start", MENU_BUTTONS)]
        return [_confirm_reply(path, parts[1], parts[2], fmt=parts[3])]

    if lower.startswith("confirm_reschedule|"):
        parts = lower.split("|")
        if len(parts) != 3:
            return [("Некорректные данные. Начните заново: /start", MENU_BUTTONS)]
        return [_do_reschedule(path, channel, user_id, parts[1], parts[2])]

    if lower.startswith("confirm|"):
        parts = lower.split("|")
        if len(parts) not in (3, 4):
            return [("Некорректные данные. Начните заново: /start", MENU_BUTTONS)]
        fmt = parts[3] if len(parts) == 4 and parts[3] in FORMAT_CODES else None
        return [_reserve(path, channel, user_id, name, parts[1], parts[2], fmt=fmt)]

    if lower.startswith("waitlist|"):
        parts = lower.split("|")
        if len(parts) != 3:
            return [("Некорректные данные. Начните заново: /start", MENU_BUTTONS)]
        return [_join_waitlist(path, channel, user_id, name, parts[1], parts[2])]

    if lower == "my":
        return [_my_bookings(path, channel, user_id)]

    if lower.startswith("reschedule|"):
        parts = lower.split("|")
        if len(parts) != 2 or not parts[1].isdigit():
            return [("Некорректные данные.", MENU_BUTTONS)]
        return [_start_reschedule(path, channel, user_id, int(parts[1]))]

    if lower.startswith("link|"):
        parts = lower.split("|")
        if len(parts) != 2 or not parts[1].isdigit():
            return [("Некорректные данные. Начните заново: /start", MENU_BUTTONS)]
        booking = db.get_booking_full(path, int(parts[1]))
        if (
            not booking
            or booking.get("channel") != channel
            or str(booking.get("channel_user_id")) != str(user_id)
            or booking["status"] != "active"
            or not booking.get("meeting_url")
        ):
            return [("Ссылка на встречу пока недоступна.", MENU_BUTTONS)]
        return [(f"🔗 Ссылка на встречу: {booking['meeting_url']}", MENU_BUTTONS)]

    if lower.startswith("cancel|"):
        parts = lower.split("|")
        if len(parts) != 2 or not parts[1].isdigit():
            return [("Некорректные данные.", MENU_BUTTONS)]
        return [_cancel_confirm(path, channel, user_id, int(parts[1]))]

    if lower.startswith("cancel_yes|"):
        parts = lower.split("|")
        if len(parts) != 2 or not parts[1].isdigit():
            return [("Некорректные данные.", MENU_BUTTONS)]
        return [_cancel(path, channel, user_id, int(parts[1]))]

    return [("Не поняла команду. Используйте кнопки ниже.", MENU_BUTTONS)]


# ------------------------------------------------------------------ helpers
def _action_kind(action: str) -> str:
    return action.split("|", 1)[0]


def _welcome(name: str | None) -> str:
    who = f", {name}" if name else ""
    return (
        f"👋 Здравствуйте{who}! Это бот записи к психологу Юлии Турбасовой.\n\n"
        "Здесь можно выбрать удобное время и записаться на онлайн-консультацию.\n"
        "Ссылку на видеовстречу в Яндекс Телемосте пришлём сюда за 15 минут до начала."
    )


def _dates_buttons(path: str, fmt=None) -> list[list[Button]]:
    rows: list[list[Button]] = []
    shown = 0
    for iso_date in upcoming_dates(config.DAYS_AHEAD):
        if not get_free_slots(path, iso_date, fmt=fmt):
            continue
        rows.append([{"label": format_date_label(iso_date), "payload": f"date|{iso_date}"}])
        shown += 1
        if shown >= 8:
            break
    rows.append([{"label": "🏠 В меню", "payload": "menu"}])
    if shown == 0:
        return [[{"label": "🏠 В меню", "payload": "menu"}]]
    return rows


def _times_reply(path: str, date: str, fmt=None) -> Reply:
    if not _valid_date(date):
        return ("Некорректная дата. Начните заново: /start", MENU_BUTTONS)
    times = get_free_slots(path, date, fmt=fmt)
    if not times:
        return (
            "На эту дату свободного времени нет. Выберите другой день.",
            _dates_buttons(path),
        )
    rows = [
        [{"label": time, "payload": f"time|{date}|{time}"}]
        for time in times
    ]
    rows.append([{"label": "⬅️ Назад к датам", "payload": "book"}])
    return (f"🕘 Свободное время на {format_date_label(date)}:", rows)


def _taken_reply(path: str, date: str, time: str) -> Reply:
    return (
        "😔 Это время только что заняли. Выберите другое — или оставьте "
        "заявку, и мы напишем, если слот освободится:",
        [[{"label": "🔔 Напомнить, если освободится", "payload": f"waitlist|{date}|{time}"}],
         *_dates_buttons(path)],
    )


def _format_reply(path: str, date: str, time: str) -> Reply:
    """Ask for the session format (tariff) after a time was picked."""
    if not _valid_date(date) or not _valid_time(time):
        return ("Некорректные данные. Начните заново: /start", MENU_BUTTONS)
    if time not in get_free_slots(path, date):
        return _taken_reply(path, date, time)
    rows = [
        [{"label": FORMAT_LABELS[code], "payload": f"fmt|{date}|{time}|{code}"}]
        for code in FORMAT_LABELS
        if code in FORMAT_CODES and (code != "extended" or time in get_free_slots(path, date, fmt=code))
    ]
    rows.append([{"label": "⬅️ Выбрать другое время", "payload": f"date|{date}"}])
    return (
        "📋 Выберите формат консультации:\n\n"
        f"📅 Дата: {format_date_label(date)}\n"
        f"🕘 Время: {time}",
        rows,
    )


def _confirm_reply(path: str, date: str, time: str, fmt: str | None = None) -> Reply:
    if not _valid_date(date) or not _valid_time(time):
        return ("Некорректные данные. Начните заново: /start", MENU_BUTTONS)
    if time not in get_free_slots(path, date, fmt=fmt):
        return _taken_reply(path, date, time)
    fmt_line = f"📋 Формат сессии: {FORMAT_LABELS[fmt]}\n" if fmt in FORMAT_LABELS else ""
    confirm_payload = f"confirm|{date}|{time}" + (f"|{fmt}" if fmt in FORMAT_LABELS else "")
    return (
        "Проверьте детали записи:\n\n"
        f"📅 Дата: {format_date_label(date)}\n"
        f"🕘 Время: {time}\n"
        f"{fmt_line}"
        "💬 Формат: онлайн, видеозвонок в Яндекс Телемосте\n\n"
        "Ссылка на встречу придёт сюда за 15 минут до начала. "
        "Предоплата — 50%, остаток после консультации.",
        [[{"label": "✅ Подтвердить запись", "payload": confirm_payload, "color": "positive"}],
         [{"label": "⬅️ Выбрать другое время", "payload": f"date|{date}"}]],
    )


def _reserve(
    path: str,
    channel: str,
    user_id: str,
    name: str | None,
    date: str,
    time: str,
    fmt: str | None = None,
) -> Reply:
    if not _valid_date(date) or not _valid_time(time):
        return ("Некорректные данные. Начните заново: /start", MENU_BUTTONS)
    if time not in get_free_slots(path, date, fmt=fmt):
        return _taken_reply(path, date, time)
    booking_id = db.create_channel_booking(
        path,
        channel,
        user_id,
        date,
        time,
        name=name,
        consent_version=config.CONSENT_VERSION,
        format=fmt if fmt in FORMAT_LABELS else None,
        require_window=True,
        payment_state="awaiting_prepay",
        payment_prepay_amount=payment.prepay_amount(fmt if fmt in FORMAT_LABELS else None),
    )
    if booking_id is None:
        if db.hold_limit_reached(path, channel, user_id):
            return (db.LIMIT_NOTICE, MENU_BUTTONS)
        if any(b.get("payment_state") in db.UNPAID for b in db.get_channel_bookings(path, channel, user_id) if b["status"] == "active"):
            return ("Завершите оплату предыдущей записи или дождитесь проверки платежа.", MENU_BUTTONS)
        return _taken_reply(path, date, time)

    db.add_admin_event(
        path,
        "new_booking",
        "🗓 <b>Новая запись</b>\n\n"
        f"Канал: {channel_label(channel)}\n"
        f"Клиент: {_safe(name) or user_id}\n"
        f"ID в канале: {user_id}\n"
        f"Дата: {format_date_label(date)} ({date})\n"
        f"Время: {time}\n"
        + (f"Формат сессии: {FORMAT_LABELS[fmt]}\n" if fmt in FORMAT_LABELS else "")
        + f"Предоплата: ожидается ({payment.prepay_amount(fmt if fmt in FORMAT_LABELS else None)} ₽)\n"
        + f"Запись №{booking_id}",
        booking_id=booking_id,
    )

    return (
        "📝 Запись создана — осталось подтвердить предоплатой.\n\n"
        f"📅 {format_date_label(date)}, {time}\n"
        + (f"📋 Формат сессии: {FORMAT_LABELS[fmt]}\n" if fmt in FORMAT_LABELS else "")
        + "После проверки оплаты пришлём подтверждение.\n\n"
        + payment.payment_instructions(fmt if fmt in FORMAT_LABELS else None)
        + "\n\nЕсли планы изменятся, перенесите или отмените запись в разделе «Мои записи».",
        [[{"label": "📋 Мои записи", "payload": "my"}],
         [{"label": "🏠 В меню", "payload": "menu"}]],
    )


def _my_bookings(path: str, channel: str, user_id: str) -> Reply:
    bookings = [
        booking
        for booking in db.get_channel_bookings(path, channel, user_id, active_only=True)
        if booking["date"] >= config.now_local().date().isoformat()
    ]
    if not bookings:
        return ("📋 У вас пока нет активных записей.", MENU_BUTTONS)
    lines = ["📋 Ваши записи:", ""]
    rows: list[list[Button]] = []
    for booking in bookings:
        lines.append(f"• {format_date_label(booking['date'])}, {booking['time']} (по Москве)")
        if booking.get("meeting_url"):
            rows.append([
                {
                    "label": "🔗 Ссылка на встречу",
                    "payload": f"link|{booking['id']}",
                }
            ])
        rows.append([
            {
                "label": f"📅 Перенести {format_date_label(booking['date'])} {booking['time']} (по Москве)",
                "payload": f"reschedule|{booking['id']}",
            },
            {
                "label": f"❌ Отменить {format_date_label(booking['date'])} {booking['time']} (по Москве)",
                "payload": f"cancel|{booking['id']}",
                "color": "negative",
            },
        ])
    rows.append([{"label": "🏠 В меню", "payload": "menu"}])
    return ("\n".join(lines), rows)


def _cancel_confirm(path: str, channel: str, user_id: str, booking_id: int) -> Reply:
    booking = db.get_booking_full(path, booking_id)
    if not booking or booking["channel"] != channel or str(booking["channel_user_id"]) != str(user_id):
        return ("Запись не найдена.", MENU_BUTTONS)
    if booking["status"] != "active":
        return ("Эта запись уже отменена.", MENU_BUTTONS)
    return (
        "Отменить запись?\n\n"
        f"📅 {format_date_label(booking['date'])}, {booking['time']} (по Москве)",
        [[{"label": "✅ Да, отменить", "payload": f"cancel_yes|{booking_id}", "color": "negative"}],
         [{"label": "⬅️ Оставить", "payload": "my"}]],
    )


def _cancel(path: str, channel: str, user_id: str, booking_id: int) -> Reply:
    booking = db.get_booking_full(path, booking_id)
    if not booking or booking["channel"] != channel or str(booking["channel_user_id"]) != str(user_id):
        return ("Запись не найдена.", MENU_BUTTONS)
    if booking["status"] != "active":
        return ("Эта запись уже отменена.", MENU_BUTTONS)
    if not db.cancel_booking(path, booking_id):
        return ("Не удалось отменить запись. Попробуйте позже.", MENU_BUTTONS)

    db.add_admin_event(
        path,
        "client_cancelled",
        "❌ <b>Клиент отменил запись</b>\n\n"
        f"Канал: {channel_label(channel)}\n"
        f"Клиент: {_safe(booking.get('display_name')) or user_id}\n"
        f"ID в канале: {user_id}\n"
        f"Дата: {format_date_label(booking['date'])} ({booking['date']})\n"
        f"Время: {booking['time']} (по Москве)\n"
        f"Запись №{booking_id}",
        booking_id=booking_id,
    )
    return ("✅ Запись отменена.", MENU_BUTTONS)


def _start_reschedule(path: str, channel: str, user_id: str, booking_id: int) -> Reply:
    booking = db.get_booking_full(path, booking_id)
    if not booking or booking["channel"] != channel or str(booking["channel_user_id"]) != str(user_id):
        return ("Запись не найдена.", MENU_BUTTONS)
    if booking["status"] != "active":
        return ("Эта запись уже отменена.", MENU_BUTTONS)
    db.set_meta(path, reschedule_key(channel, user_id), str(booking_id))
    return (
        "📅 Выберите новую дату для записи "
        f"{format_date_label(booking['date'])}, {booking['time']} (по Москве):",
        _dates_buttons(path, booking["format"]),
    )


def _reschedule_confirm_reply(
    path: str, channel: str, user_id: str, booking_id: int, date: str, time: str
) -> Reply:
    booking = db.get_booking_full(path, booking_id)
    if not booking or booking["channel"] != channel or str(booking["channel_user_id"]) != str(user_id):
        return ("Запись не найдена. Начните заново: /start", MENU_BUTTONS)
    if not _valid_date(date) or not _valid_time(time):
        return ("Некорректные данные. Начните заново: /start", MENU_BUTTONS)
    if time not in get_free_slots(path, date, fmt=booking.get("format")):
        return _taken_reply(path, date, time)
    return (
        "Перенести запись?\n\n"
        f"Было: {format_date_label(booking['date'])}, {booking['time']} (по Москве)\n"
        f"Станет: {format_date_label(date)}, {time} (по Москве)",
        [[{"label": "✅ Да, перенести", "payload": f"confirm_reschedule|{date}|{time}", "color": "positive"}],
         [{"label": "⬅️ К моим записям", "payload": "my"}]],
    )


def _do_reschedule(path: str, channel: str, user_id: str, date: str, time: str) -> Reply:
    pending = db.get_meta(path, reschedule_key(channel, user_id))
    if not pending or not str(pending).isdigit():
        return ("Сеанс выбора времени истёк. Откройте «Мои записи» и начните заново.", MENU_BUTTONS)
    booking_id = int(pending)
    old = db.get_booking_full(path, booking_id)
    new_id = db.reschedule_booking(path, booking_id, channel, user_id, date, time, require_window=True)
    db.set_meta(path, reschedule_key(channel, user_id), "")
    if new_id is None or old is None:
        if db.hold_limit_reached(path, channel, user_id):
            return (db.LIMIT_NOTICE, MENU_BUTTONS)
        return _taken_reply(path, date, time)
    db.add_admin_event(
        path,
        "reschedule",
        "📅 <b>Клиент перенёс запись</b>\n\n"
        f"Канал: {channel_label(channel)}\n"
        f"Клиент: {_safe(old.get('display_name')) or user_id}\n"
        f"ID в канале: {user_id}\n"
        f"Было: {format_date_label(old['date'])} ({old['date']}), {old['time']}\n"
        f"Станет: {format_date_label(date)} ({date}), {time}\n"
        f"Новая запись №{new_id} (старая №{booking_id} отменена)",
        booking_id=new_id,
    )
    fmt_line = f"📋 Формат сессии: {FORMAT_LABELS[old['format']]}\n" if old.get("format") in FORMAT_LABELS else ""
    return (
        "✅ Запись перенесена!\n\n"
        f"📅 {format_date_label(date)}, {time}\n"
        f"{fmt_line}"
        "Ссылку на видеовстречу пришлём сюда за 15 минут до начала.",
        [[{"label": "📋 Мои записи", "payload": "my"}],
         [{"label": "🏠 В меню", "payload": "menu"}]],
    )


def _join_waitlist(path: str, channel: str, user_id: str, name: str | None, date: str, time: str) -> Reply:
    if not _valid_date(date) or not _valid_time(time):
        return ("Некорректные данные. Начните заново: /start", MENU_BUTTONS)
    added = db.add_waitlist(path, channel, user_id, name, date, time)
    if added:
        text = (
            "🔔 Вы в листе ожидания на "
            f"{format_date_label(date)}, {time}. "
            "Напишем сюда, если это время освободится."
        )
    else:
        text = "Вы уже в листе ожидания на это время — мы напишем, если оно освободится."
    return (text, MENU_BUTTONS)


def _safe(value: Any) -> str:
    """Escape user-controlled text for Telegram HTML messages."""
    import html

    return html.escape(str(value)) if value else ""


def _valid_date(value: str) -> bool:
    from datetime import datetime as _dt

    try:
        _dt.strptime(value, "%Y-%m-%d")
    except (TypeError, ValueError):
        return False
    return True


def _valid_time(value: str) -> bool:
    from datetime import datetime as _dt

    try:
        _dt.strptime(value, "%H:%M")
    except (TypeError, ValueError):
        return False
    return True
