"""Admin (psychologist) handlers."""

import re
from datetime import datetime

from aiogram import Bot, F, Router
from aiogram.filters import BaseFilter, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from bot import db, keyboards
from bot.config import ADMIN_IDS, DAYS_AHEAD, DB_PATH, WORK_END, WORK_START
from bot.handlers import client_label, safe_send, safe_send_many, web_contact
from bot.slots import format_date_label, upcoming_dates

router = Router(name="admin")

_HOURS_PATTERN = re.compile(r"^(\d{1,2}):(\d{2})-(\d{1,2}):(\d{2})$")


class IsAdmin(BaseFilter):
    async def __call__(self, event: Message | CallbackQuery) -> bool:
        return event.from_user is not None and event.from_user.id in ADMIN_IDS


router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())


class AdminStates(StatesGroup):
    waiting_hours = State()


def _dates() -> list[tuple[str, str]]:
    return [
        (iso_date, format_date_label(iso_date))
        for iso_date in upcoming_dates(DAYS_AHEAD)
    ]


def _is_valid_date(value: str) -> bool:
    try:
        datetime.strptime(value, "%Y-%m-%d")
        return True
    except ValueError:
        return False


async def _edit_message(
    callback: CallbackQuery,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
    parse_mode: str | None = None,
) -> None:
    if isinstance(callback.message, Message):
        await callback.message.edit_text(
            text,
            reply_markup=reply_markup,
            parse_mode=parse_mode,
        )


def _windows_text(date: str) -> str:
    windows = db.get_availability(DB_PATH, date)
    if not windows:
        return "Рабочих окон пока нет."
    lines = ["Рабочие окна:"]
    lines.extend(f"• {start}–{end}" for start, end in windows)
    return "\n".join(lines)


def _schedule_text(date: str) -> str:
    bookings = db.get_bookings_for_date(DB_PATH, date)
    lines = [
        f"📆 <b>{format_date_label(date)}</b> ({date})",
        "",
        _windows_text(date),
        "",
        "<b>Записи:</b>",
    ]
    if bookings:
        for booking in bookings:
            suffix = (
                f" (ID {booking['tg_id']})" if booking["tg_id"] is not None else " — сайт"
            )
            lines.append(
                f"• {booking['time']} — {client_label(booking)}{suffix}"
            )
        lines.extend(
            [
                "",
                "💬 Нажмите на имя клиента, чтобы открыть профиль и написать ему "
                "лично. Клиентам с сайта (🌐) пишите по указанным контактам.",
            ]
        )
    else:
        lines.append("• нет")

    return "\n".join(lines)


async def _show_hours_prompt(callback: CallbackQuery, date: str) -> None:
    await _edit_message(
        callback,
        f"📅 {format_date_label(date)}\n\nВыберите, как добавить рабочие часы:",
        keyboards.hours_keyboard(date),
    )


async def _show_schedule(callback: CallbackQuery, date: str) -> None:
    bookings = db.get_bookings_for_date(DB_PATH, date)
    await _edit_message(
        callback,
        _schedule_text(date),
        keyboards.schedule_keyboard(date, bookings),
        parse_mode="HTML",
    )


@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        "⚙️ Админ-меню:",
        reply_markup=keyboards.admin_menu_keyboard(),
    )


@router.callback_query(F.data == "admin|menu")
async def admin_menu(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await _edit_message(
        callback,
        "⚙️ Админ-меню:",
        keyboards.admin_menu_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data == "admin|hours")
async def show_hours_dates(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await _edit_message(
        callback,
        "📅 Выберите дату, чтобы добавить рабочие часы:",
        keyboards.admin_dates_keyboard(_dates(), "adate"),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("adate|"))
async def choose_hours_date(callback: CallbackQuery) -> None:
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 2 or not _is_valid_date(parts[1]):
        await callback.answer("Некорректная дата", show_alert=True)
        return

    await _show_hours_prompt(callback, parts[1])
    await callback.answer()


@router.callback_query(F.data.startswith("hours_more|"))
async def add_more_hours(callback: CallbackQuery) -> None:
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 2 or not _is_valid_date(parts[1]):
        await callback.answer("Некорректная дата", show_alert=True)
        return

    await _show_hours_prompt(callback, parts[1])
    await callback.answer()


@router.callback_query(F.data.startswith("hours_allday|"))
async def add_full_day(callback: CallbackQuery, state: FSMContext) -> None:
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 2 or not _is_valid_date(parts[1]):
        await callback.answer("Некорректная дата", show_alert=True)
        return

    await state.clear()
    date = parts[1]
    try:
        db.add_availability(DB_PATH, date, WORK_START, WORK_END)
    except ValueError:
        await callback.answer("Не удалось добавить часы", show_alert=True)
        return

    await _edit_message(
        callback,
        f"✅ Добавлено: {WORK_START}–{WORK_END}\n\n{_windows_text(date)}",
        keyboards.hours_added_keyboard(date),
    )
    await callback.answer("Рабочие часы добавлены")


@router.callback_query(F.data.startswith("hours_custom|"))
async def ask_custom_hours(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 2 or not _is_valid_date(parts[1]):
        await callback.answer("Некорректная дата", show_alert=True)
        return

    date = parts[1]
    await state.set_state(AdminStates.waiting_hours)
    await state.update_data(date=date)
    await _edit_message(
        callback,
        f"📅 {format_date_label(date)}\n\n"
        "Введите рабочие часы в формате HH:MM-HH:MM\n"
        "Например: 10:00-14:00",
        keyboards.cancel_keyboard(),
    )
    await callback.answer()


@router.message(AdminStates.waiting_hours, ~F.text.startswith("/"))
async def process_custom_hours(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    date = data.get("date")
    if not date:
        await state.clear()
        await message.answer("Не удалось определить дату. Начните заново: /admin")
        return

    raw_value = (message.text or "").strip()
    normalized = (
        raw_value.replace(" ", "")
        .replace("–", "-")
        .replace("—", "-")
    )
    match = _HOURS_PATTERN.fullmatch(normalized)
    if match is None:
        await message.answer(
            "❌ Неверный формат. Введите часы как HH:MM-HH:MM, например 10:00-14:00."
        )
        return

    start_hour, start_minute, end_hour, end_minute = map(int, match.groups())
    if not (
        0 <= start_hour < 24
        and 0 <= end_hour < 24
        and 0 <= start_minute < 60
        and 0 <= end_minute < 60
    ):
        await message.answer("❌ Некорректное время. Используйте часы 00–23 и минуты 00–59.")
        return

    start = f"{start_hour:02d}:{start_minute:02d}"
    end = f"{end_hour:02d}:{end_minute:02d}"

    try:
        db.add_availability(DB_PATH, date, start, end)
    except ValueError:
        await message.answer("❌ Начало должно быть раньше окончания. Попробуйте ещё раз.")
        return

    await state.clear()
    await message.answer(
        f"✅ Добавлено: {start}–{end}\n\n{_windows_text(date)}",
        reply_markup=keyboards.hours_added_keyboard(date),
    )


@router.callback_query(F.data == "admin|schedule")
async def show_schedule_dates(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await state.clear()
    await _edit_message(
        callback,
        "📆 Выберите дату расписания:",
        keyboards.admin_dates_keyboard(_dates(), "sadate"),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("sadate|"))
async def show_schedule_for_date(callback: CallbackQuery) -> None:
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 2 or not _is_valid_date(parts[1]):
        await callback.answer("Некорректная дата", show_alert=True)
        return

    await _show_schedule(callback, parts[1])
    await callback.answer()


@router.callback_query(F.data.startswith("admin_cancel|"))
async def admin_cancel_booking(callback: CallbackQuery, bot: Bot) -> None:
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 2 or not parts[1].isdigit():
        await callback.answer("Некорректные данные", show_alert=True)
        return

    booking_id = int(parts[1])
    booking = db.get_booking(DB_PATH, booking_id)
    if booking is None:
        await callback.answer("Запись не найдена", show_alert=True)
        return
    if booking["status"] != "active":
        await callback.answer("Запись уже отменена", show_alert=True)
        return

    if not db.cancel_booking(DB_PATH, booking_id):
        await callback.answer("Не удалось отменить запись", show_alert=True)
        return

    date = booking["date"]
    label = format_date_label(date)
    await _show_schedule(callback, date)
    await callback.answer("Запись отменена")

    if booking["tg_id"] is None:
        # Website client: the bot cannot message them, so show the admin who to tell.
        await safe_send_many(
            bot,
            ADMIN_IDS,
            f"⚠️ Отменена запись с сайта ({label}, {booking['time']}). "
            "Бот не может написать этому клиенту — сообщите ему об отмене сами:\n"
            f"{web_contact(booking)}",
            parse_mode="HTML",
        )
        return

    await safe_send(
        bot,
        booking["tg_id"],
        "❌ Ваша запись отменена администратором.\n\n"
        f"📅 Дата: {label}\n"
        f"🕘 Время: {booking['time']}\n\n"
        "Вы можете выбрать другое время в разделе «Записаться».",
    )


@router.callback_query(F.data == "admin|close")
async def show_close_dates(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await _edit_message(
        callback,
        "🚫 Выберите дату, которую нужно закрыть:",
        keyboards.admin_dates_keyboard(_dates(), "cddate"),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("close|"))
async def confirm_close_day(callback: CallbackQuery) -> None:
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 2 or not _is_valid_date(parts[1]):
        await callback.answer("Некорректная дата", show_alert=True)
        return

    date = parts[1]
    bookings = db.get_bookings_for_date(DB_PATH, date)
    await _edit_message(
        callback,
        f"🚫 Закрыть день {format_date_label(date)} ({date})?\n\n"
        "Будут удалены все рабочие окна и отменены все активные записи.\n"
        f"Активных записей: {len(bookings)}",
        keyboards.close_confirm_keyboard(date),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("cddate|"))
async def confirm_close_from_list(callback: CallbackQuery) -> None:
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 2 or not _is_valid_date(parts[1]):
        await callback.answer("Некорректная дата", show_alert=True)
        return

    date = parts[1]
    bookings = db.get_bookings_for_date(DB_PATH, date)
    await _edit_message(
        callback,
        f"🚫 Закрыть день {format_date_label(date)} ({date})?\n\n"
        "Будут удалены все рабочие окна и отменены все активные записи.\n"
        f"Активных записей: {len(bookings)}",
        keyboards.close_confirm_keyboard(date),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("close_yes|"))
async def close_day(callback: CallbackQuery, bot: Bot) -> None:
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 2 or not _is_valid_date(parts[1]):
        await callback.answer("Некорректная дата", show_alert=True)
        return

    date = parts[1]
    cancelled = db.cancel_bookings_for_date(DB_PATH, date)
    db.clear_availability(DB_PATH, date)

    label = format_date_label(date)
    web_clients = [b for b in cancelled if b["tg_id"] is None]
    for booking in cancelled:
        if booking["tg_id"] is None:
            continue
        await safe_send(
            bot,
            booking["tg_id"],
            "❌ Ваша запись отменена: администратор закрыл этот день.\n\n"
            f"📅 Дата: {label}\n"
            f"🕘 Время: {booking['time']}\n\n"
            "Приносим извинения за неудобства. Вы можете записаться на другое время.",
        )

    text = f"✅ День {label} ({date}) закрыт.\nОтменено записей: {len(cancelled)}."
    if web_clients:
        text += (
            "\n\n⚠️ Клиентам с сайта бот написать не может — сообщите им сами:\n"
            + "\n".join(f"• {b['time']} — {web_contact(b)}" for b in web_clients)
        )
    await _edit_message(
        callback,
        text,
        keyboards.admin_menu_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer("День закрыт")
