"""All keyboard builders used by the bot."""

from collections.abc import Sequence
from datetime import date, datetime
from typing import Any

from aiogram.types import InlineKeyboardMarkup, ReplyKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder, ReplyKeyboardBuilder


def main_menu_keyboard() -> ReplyKeyboardMarkup:
    builder = ReplyKeyboardBuilder()
    builder.button(text="Записаться")
    builder.button(text="Мои записи")
    builder.button(text="ℹ️ Помощь")
    builder.button(text="🔐 Приватность")
    builder.button(text="🗑 Удалить данные")
    builder.adjust(2, 3)
    return builder.as_markup(resize_keyboard=True, is_persistent=True)


def dates_keyboard(
    dates: Sequence[tuple[str, str]],
    prefix: str = "date",
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for iso_date, label in dates:
        builder.button(text=label, callback_data=f"{prefix}|{iso_date}")
    builder.button(text="🏠 В меню", callback_data="menu|main")
    builder.adjust(2)
    return builder.as_markup()


def times_keyboard(date: str, times: Sequence[str]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for time in times:
        builder.button(text=time, callback_data=f"time|{date}|{time}")
    builder.button(text="⬅️ Назад", callback_data="back|dates")
    builder.adjust(3)
    return builder.as_markup()


def format_keyboard(date: str, time: str, *, extended=True) -> InlineKeyboardMarkup:
    from bot.channel_flow import FORMAT_LABELS
    from bot.payment import FORMAT_PRICES

    builder = InlineKeyboardBuilder()
    for code, label in FORMAT_LABELS.items():
        if code == "extended" and not extended:
            continue
        price = FORMAT_PRICES.get(code, FORMAT_PRICES["regular"])
        prepay = price // 2
        short_label = label.replace("сессия", "").replace("консультация", "").strip()
        builder.button(
            text=f"{short_label} — {price}₽ (предопл. {prepay}₽)",
            callback_data=f"fmt|{date}|{time}|{code}",
        )
    builder.button(text="⬅️ Назад", callback_data=f"back|times|{date}")
    builder.adjust(1)
    return builder.as_markup()


def cancel_confirm_keyboard(booking_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Да, отменить", callback_data=f"cancel_yes|{booking_id}")
    builder.button(text="⬅️ Оставить запись", callback_data="my_bookings")
    builder.adjust(1)
    return builder.as_markup()


def payment_review_keyboard(booking_id: int, stage: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Подтвердить оплату", callback_data=f"pay_ok|{booking_id}|{stage}")
    builder.button(text="❌ Отклонить скриншот", callback_data=f"pay_no|{booking_id}|{stage}")
    builder.adjust(1)
    return builder.as_markup()


def receipt_done_keyboard(booking_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="🧾 Чек выдан", callback_data=f"receipt_done|{booking_id}")
    builder.adjust(1)
    return builder.as_markup()


def admin_cancel_confirm_keyboard(booking_id: int, date: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Да, отменить", callback_data=f"admin_cancel_yes|{booking_id}")
    builder.button(text="⬅️ Назад", callback_data=f"sadate|{date}")
    builder.adjust(1)
    return builder.as_markup()


def confirm_keyboard(date: str, time: str, fmt: str | None = None) -> InlineKeyboardMarkup:
    from bot.payment import FORMAT_PRICES

    builder = InlineKeyboardBuilder()
    payload = f"confirm|{date}|{time}" + (f"|{fmt}" if fmt else "")
    if fmt:
        price = FORMAT_PRICES.get(fmt, FORMAT_PRICES["regular"])
        prepay = price // 2
        builder.button(
            text=f"✅ Подтвердить (предоплата {prepay} ₽ из {price} ₽)",
            callback_data=payload,
        )
    else:
        builder.button(
            text="✅ Подтвердить",
            callback_data=payload,
        )
    builder.button(text="⬅️ Назад", callback_data=f"back|times|{date}")
    builder.adjust(1)
    return builder.as_markup()


def reschedule_confirm_keyboard(date: str, time: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(
        text="✅ Да, перенести",
        callback_data=f"confirm_reschedule|{date}|{time}",
    )
    builder.button(text="🏠 В меню", callback_data="menu|main")
    builder.adjust(1)
    return builder.as_markup()


def client_bookings_keyboard(
    bookings: Sequence[dict[str, Any]],
    today: date | None = None,
) -> InlineKeyboardMarkup:
    from datetime import date
    if today is None:
        today = date.today()
    builder = InlineKeyboardBuilder()
    for booking in bookings:
        if booking["status"] != "active":
            continue
        booking_date = datetime.strptime(booking["date"], "%Y-%m-%d").date()
        is_past = booking_date < today
        
        if booking.get("meeting_url"):
            builder.button(
                text=f"🔗 Ссылка на встречу {booking['date']} {booking['time']}",
                callback_data=f"link|{booking['id']}",
            )
        if not is_past:
            builder.button(
                text=f"📅 Перенести {booking['date']} {booking['time']}",
                callback_data=f"reschedule|{booking['id']}",
            )
            builder.button(
                text=f"❌ Отменить {booking['date']} {booking['time']}",
                callback_data=f"cancel|{booking['id']}",
            )
    builder.button(text="🏠 В меню", callback_data="menu|main")
    builder.adjust(1)
    return builder.as_markup()


def admin_menu_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="➕ Рабочие часы", callback_data="admin|hours")
    builder.button(text="📆 Расписание", callback_data="admin|schedule")
    builder.button(text="🎥 Встречи", callback_data="admin|meetings")
    builder.button(text="🚫 Закрыть день", callback_data="admin|close")
    builder.button(text="🗑 Удаление данных", callback_data="admin|erase")
    builder.adjust(1)
    return builder.as_markup()


def admin_dates_keyboard(
    dates: Sequence[tuple[str, str]],
    prefix: str,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for iso_date, label in dates:
        builder.button(text=label, callback_data=f"{prefix}|{iso_date}")
    builder.button(text="⬅️ В меню", callback_data="admin|menu")
    builder.adjust(2)
    return builder.as_markup()


def hours_keyboard(date: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="🕘 Весь день", callback_data=f"hours_allday|{date}")
    builder.button(text="✍️ Указать часы", callback_data=f"hours_custom|{date}")
    builder.button(text="⬅️ Назад", callback_data="admin|hours")
    builder.adjust(1)
    return builder.as_markup()


def hours_added_keyboard(date: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="➕ Добавить ещё", callback_data=f"hours_more|{date}")
    builder.button(text="✅ Готово", callback_data="admin|menu")
    builder.adjust(1)
    return builder.as_markup()


def cancel_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="⬅️ Отмена", callback_data="admin|menu")
    return builder.as_markup()


def schedule_keyboard(
    date: str,
    bookings: Sequence[dict[str, Any]],
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    payment_icons = {
        "awaiting_prepay": "💳",
        "prepay_submitted": "⏳",
        "awaiting_final": "💳",
        "final_submitted": "⏳",
        "paid": "✅",
    }
    for booking in bookings:
        name = booking.get("name") or "Без имени"
        icon = payment_icons.get(str(booking.get("payment_state") or ""), "")
        builder.button(
            text=f"❌ {icon}{booking['time']} — {name}",
            callback_data=f"admin_cancel|{booking['id']}",
        )
    builder.button(text="🚫 Закрыть день", callback_data=f"close|{date}")
    builder.button(text="⬅️ В меню", callback_data="admin|menu")
    builder.adjust(1)
    return builder.as_markup()


def close_confirm_keyboard(date: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Да, закрыть", callback_data=f"close_yes|{date}")
    builder.button(text="⬅️ Отмена", callback_data="admin|menu")
    builder.adjust(1)
    return builder.as_markup()


def consent_keyboard(resume: str = "booking") -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Согласен(на)", callback_data=f"consent|yes|{resume}")
    builder.button(text="❌ Не согласен(на)", callback_data=f"consent|no|{resume}")
    builder.adjust(1)
    return builder.as_markup()


def delete_me_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="🗑 Удалить мои данные", callback_data="delete_me|confirm")
    builder.button(text="Отмена", callback_data="delete_me|cancel")
    builder.adjust(1)
    return builder.as_markup()
