"""Client-facing handlers."""

from datetime import datetime

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from bot import db, keyboards
from bot.config import ADMIN_IDS, DAYS_AHEAD, DB_PATH
from bot.handlers import safe_send, safe_send_many, user_link
from bot.slots import format_date_label, get_free_slots, is_slot_free, upcoming_dates

router = Router(name="client")

WELCOME_TEXT = (
    "👋 Здравствуйте! Это бот записи к психологу.\n\n"
    "Здесь вы можете выбрать удобное время и записаться на консультацию.\n"
    "Нажмите «Записаться», чтобы увидеть свободные слоты."
)

HELP_TEXT = (
    "ℹ️ Помощь\n\n"
    "«Записаться» — выбрать дату и свободное время.\n"
    "«Мои записи» — посмотреть все записи и отменить активную.\n\n"
    "Если у вас есть вопросы, свяжитесь с психологом."
)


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
) -> None:
    if isinstance(callback.message, Message):
        await callback.message.edit_text(text, reply_markup=reply_markup)


def _dates_with_free_slots() -> list[tuple[str, str]]:
    dates: list[tuple[str, str]] = []
    for iso_date in upcoming_dates(DAYS_AHEAD):
        if get_free_slots(DB_PATH, iso_date):
            dates.append((iso_date, format_date_label(iso_date)))
    return dates


def _bookings_view(tg_id: int) -> tuple[str, InlineKeyboardMarkup]:
    bookings = db.get_user_bookings(DB_PATH, tg_id)
    if not bookings:
        return (
            "📋 У вас пока нет записей.",
            keyboards.client_bookings_keyboard([]),
        )

    lines = ["📋 Ваши записи:", ""]
    for booking in bookings:
        status = "✅ активна" if booking["status"] == "active" else "❌ отменена"
        label = format_date_label(booking["date"])
        lines.append(f"• {label}, {booking['time']} — {status}")

    return "\n".join(lines), keyboards.client_bookings_keyboard(bookings)


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    if message.from_user is not None:
        db.upsert_user(DB_PATH, message.from_user.id, message.from_user.full_name)
    await message.answer(WELCOME_TEXT, reply_markup=keyboards.main_menu_keyboard())


@router.message(Command("help"))
async def cmd_help(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(HELP_TEXT, reply_markup=keyboards.main_menu_keyboard())


@router.message(Command("admin"))
async def admin_access_denied(message: Message) -> None:
    """Reach this handler only when the user is not the configured admin."""
    await message.answer("⛔ У вас нет доступа к админ-панели.")


@router.message(F.text == "Записаться")
async def start_booking(message: Message, state: FSMContext) -> None:
    await state.clear()
    dates = _dates_with_free_slots()
    if not dates:
        await message.answer(
            "😔 Свободных слотов пока нет. Попробуйте зайти позже.",
            reply_markup=keyboards.main_menu_keyboard(),
        )
        return

    await message.answer(
        "📅 Выберите дату консультации:",
        reply_markup=keyboards.dates_keyboard(dates),
    )


@router.message(F.text == "Мои записи")
async def show_my_bookings(message: Message) -> None:
    if message.from_user is None:
        return
    text, reply_markup = _bookings_view(message.from_user.id)
    await message.answer(text, reply_markup=reply_markup)


@router.callback_query(F.data.startswith("date|"))
async def choose_date(callback: CallbackQuery) -> None:
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 2 or not _is_valid_date(parts[1]):
        await callback.answer("Некорректная дата", show_alert=True)
        return

    date = parts[1]
    times = get_free_slots(DB_PATH, date)
    if not times:
        await callback.answer("На эту дату свободных слотов нет", show_alert=True)
        return

    await _edit_message(
        callback,
        f"🕘 Свободное время на {format_date_label(date)}:\n"
        "Выберите удобный слот:",
        keyboards.times_keyboard(date, times),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("back|times|"))
async def back_to_times(callback: CallbackQuery) -> None:
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 3 or not _is_valid_date(parts[2]):
        await callback.answer("Некорректная дата", show_alert=True)
        return

    date = parts[2]
    times = get_free_slots(DB_PATH, date)
    if not times:
        await callback.answer("Свободных слотов нет", show_alert=True)
        return

    await _edit_message(
        callback,
        f"🕘 Свободное время на {format_date_label(date)}:\n"
        "Выберите удобный слот:",
        keyboards.times_keyboard(date, times),
    )
    await callback.answer()


@router.callback_query(F.data == "back|dates")
async def back_to_dates(callback: CallbackQuery) -> None:
    dates = _dates_with_free_slots()
    text = (
        "📅 Выберите дату консультации:"
        if dates
        else "😔 Свободных слотов пока нет. Попробуйте зайти позже."
    )
    await _edit_message(callback, text, keyboards.dates_keyboard(dates))
    await callback.answer()


@router.callback_query(F.data.startswith("time|"))
async def choose_time(callback: CallbackQuery) -> None:
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 3 or not _is_valid_date(parts[1]):
        await callback.answer("Некорректные данные", show_alert=True)
        return

    _, date, time = parts
    if not is_slot_free(DB_PATH, date, time):
        await callback.answer("Этот слот уже занят", show_alert=True)
        return

    await _edit_message(
        callback,
        "Подтвердите запись:\n\n"
        f"📅 Дата: {format_date_label(date)}\n"
        f"🕘 Время: {time}",
        keyboards.confirm_keyboard(date, time),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("confirm|"))
async def confirm_booking(callback: CallbackQuery, bot: Bot) -> None:
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 3 or not _is_valid_date(parts[1]):
        await callback.answer("Некорректные данные", show_alert=True)
        return

    _, date, time = parts
    user = callback.from_user

    if not is_slot_free(DB_PATH, date, time):
        await callback.answer("Этот слот уже занят", show_alert=True)
        await _edit_message(
            callback,
            "😔 Этот слот только что заняли. Выберите другое время.",
            keyboards.dates_keyboard(_dates_with_free_slots()),
        )
        return

    db.upsert_user(DB_PATH, user.id, user.full_name)
    booking_id = db.create_booking(DB_PATH, user.id, date, time)
    if booking_id is None:
        await callback.answer("Этот слот уже занят", show_alert=True)
        await _edit_message(
            callback,
            "😔 Этот слот только что заняли. Выберите другое время.",
            keyboards.dates_keyboard(_dates_with_free_slots()),
        )
        return

    label = format_date_label(date)
    await _edit_message(
        callback,
        "✅ Вы записаны!\n\n"
        f"📅 Дата: {label}\n"
        f"🕘 Время: {time}\n\n"
        "Если планы изменятся, отмените запись в разделе «Мои записи».",
        InlineKeyboardMarkup(inline_keyboard=[]),
    )
    await callback.answer("Запись создана")

    await safe_send_many(
        bot,
        ADMIN_IDS,
        "🗓 <b>Новая запись</b>\n\n"
        f"Клиент: {user_link(user.id, user.full_name)}\n"
        f"Username: {'@' + user.username if user.username else 'не указан'}\n"
        f"Telegram ID: {user.id}\n"
        f"Дата: {label} ({date})\n"
        f"Время: {time}\n"
        f"Запись №{booking_id}",
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("cancel|"))
async def cancel_my_booking(callback: CallbackQuery, bot: Bot) -> None:
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 2 or not parts[1].isdigit():
        await callback.answer("Некорректные данные", show_alert=True)
        return

    booking_id = int(parts[1])
    booking = db.get_booking(DB_PATH, booking_id)
    if booking is None:
        await callback.answer("Запись не найдена", show_alert=True)
        return
    if booking["tg_id"] != callback.from_user.id:
        await callback.answer("Нет доступа к этой записи", show_alert=True)
        return
    if booking["status"] != "active":
        await callback.answer("Запись уже отменена", show_alert=True)
        return

    if not db.cancel_booking(DB_PATH, booking_id):
        await callback.answer("Не удалось отменить запись", show_alert=True)
        return

    text, reply_markup = _bookings_view(callback.from_user.id)
    await _edit_message(callback, text, reply_markup)
    await callback.answer("Запись отменена")

    label = format_date_label(booking["date"])
    await safe_send_many(
        bot,
        ADMIN_IDS,
        "❌ <b>Клиент отменил запись</b>\n\n"
        f"Клиент: {user_link(callback.from_user.id, callback.from_user.full_name)}\n"
        f"Username: "
        f"{'@' + callback.from_user.username if callback.from_user.username else 'не указан'}\n"
        f"Telegram ID: {callback.from_user.id}\n"
        f"Дата: {label} ({booking['date']})\n"
        f"Время: {booking['time']}\n"
        f"Запись №{booking_id}",
        parse_mode="HTML",
    )


@router.callback_query(F.data == "menu|main")
async def back_to_menu(callback: CallbackQuery) -> None:
    await _edit_message(
        callback,
        "Главное меню открыто. Используйте кнопки ниже.",
        InlineKeyboardMarkup(inline_keyboard=[]),
    )
    await callback.answer()
