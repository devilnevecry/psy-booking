"""Client-facing handlers."""

import asyncio
from datetime import datetime

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from bot import config, db, keyboards, privacy
from bot.config import ADMIN_IDS, BOT_RETENTION_DAYS, CONSENT_VERSION, DAYS_AHEAD, DB_PATH
from bot.handlers import safe_send, safe_send_many, user_link
from bot.slots import format_date_label, get_free_slots, is_slot_free, upcoming_dates

router = Router(name="client")

WELCOME_TEXT = (
    "👋 Здравствуйте! Это бот записи к психологу.\n\n"
    "Здесь вы можете выбрать удобное время и записаться на консультацию.\n"
    "Нажмите «Записаться», чтобы увидеть свободные слоты."
)

CONSENT_TEXT = (
    "🔐 <b>Согласие на обработку персональных данных</b>\n\n"
    "Для записи нужно ваше согласие. Что обрабатывается: имя, фамилия "
    "(если укажете), телефон и/или ссылка на соцсеть, дата и время "
    "консультации, язык, а также ваш Telegram ID и имя профиля.\n\n"
    "Зачем: чтобы забронировать время, подтвердить запись, провести "
    "консультацию и подтвердить факт согласия по закону.\n\n"
    "Срок: до 30 дней после даты консультации, затем данные обезличиваются. "
    "Уведомления в Telegram Оператора также пытаемся удалить или обезличить "
    "после этого срока.\n\n"
    f'Документы: <a href="https://juliaturbasova.ru/docs/privacy.html">Политика</a> · '
    f'<a href="https://juliaturbasova.ru/docs/consent.html">Согласие</a>\n\n'
    "Нажимая «Согласен(на)», вы подтверждаете, что вам исполнилось 18 лет, "
    "и даёте согласие на обработку данных на указанных условиях."
)

CONSENT_DECLINED_TEXT = (
    "Без согласия на обработку персональных данных запись через бота "
    "невозможна — это техническое ограничение.\n\n"
    "Вы можете связаться напрямую удобным способом:\n"
    "• Telegram: https://t.me/psycho_julia\n"
    "• ВКонтакте: https://vk.com/write1105786199\n"
    "• E-mail: juliaturbasova@yandex.ru\n\n"
    "Документы: https://juliaturbasova.ru/docs/privacy.html и "
    "https://juliaturbasova.ru/docs/consent.html"
)

HELP_TEXT = (
    "ℹ️ Помощь\n\n"
    "«Записаться» — выбрать дату и свободное время.\n"
    "«Мои записи» — посмотреть все записи и отменить активную.\n"
    "/privacy — политика обработки данных и ваши права.\n"
    "/delete_me — удалить свои данные и профиль из бота.\n\n"
    "Если у вас есть вопросы, свяжитесь с психологом."
)

PRIVACY_TEXT = (
    "🔐 <b>Данные и ваши права</b>\n\n"
    "Бот хранит Telegram ID, имя профиля, выбранное время и версию согласия. "
    "Эти данные нужны для записи и связи. Через 30 дней после консультации "
    "они обезличиваются; профиль удаляется, если у вас нет будущих записей.\n\n"
    "Уведомления о записи, отправленные администратору в Telegram, мы пытаемся "
    "удалить или заменить нейтральным текстом после срока хранения. Telegram "
    "может не разрешить удаление старых сообщений — в этом случае сообщение "
    "может остаться в чате.\n\n"
    f'Подробности: <a href="https://juliaturbasova.ru/docs/privacy.html">Политика</a> · '
    f'<a href="https://juliaturbasova.ru/docs/consent.html">Согласие</a>\n'
    "Удалить данные: /delete_me. Вопросы: juliaturbasova@yandex.ru"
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
    parse_mode: str | None = None,
) -> None:
    if isinstance(callback.message, Message):
        await callback.message.edit_text(
            text,
            reply_markup=reply_markup,
            parse_mode=parse_mode,
        )


def _has_consent(tg_id: int) -> bool:
    return db.has_consent(DB_PATH, tg_id, CONSENT_VERSION)


async def _require_consent_message(
    message: Message,
    resume: str = "booking",
) -> bool:
    if message.from_user is not None and _has_consent(message.from_user.id):
        return True
    await message.answer(
        CONSENT_TEXT,
        reply_markup=keyboards.consent_keyboard(resume),
        parse_mode="HTML",
        disable_web_page_preview=True,
    )
    return False


async def _require_consent_callback(
    callback: CallbackQuery,
    resume: str = "booking",
) -> bool:
    if callback.from_user is not None and _has_consent(callback.from_user.id):
        return True
    await _edit_message(
        callback,
        CONSENT_TEXT,
        keyboards.consent_keyboard(resume),
        parse_mode="HTML",
    )
    await callback.answer()
    return False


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


def _parse_start_payload(text: str | None) -> tuple[str, str] | None:
    """Parse the website deep link payload ``book_YYYYMMDD_HHMM``."""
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
    if len(stamp) != 13 or stamp[8] != "_":
        return None
    date = f"{stamp[0:4]}-{stamp[4:6]}-{stamp[6:8]}"
    time = f"{stamp[9:11]}:{stamp[11:13]}"
    if not _is_valid_date(date):
        return None
    return date, time


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    if message.from_user is not None:
        db.upsert_user(DB_PATH, message.from_user.id, message.from_user.full_name)

    preset = _parse_start_payload(message.text)
    if preset and message.from_user is not None:
        date, time = preset
        if not _has_consent(message.from_user.id):
            await message.answer(WELCOME_TEXT, reply_markup=keyboards.main_menu_keyboard())
            await _require_consent_message(message, resume=f"deep|{date}|{time}")
            return
        if is_slot_free(DB_PATH, date, time):
            await message.answer(
                "Подтвердите запись:\n\n"
                f"📅 Дата: {format_date_label(date)}\n"
                f"🕘 Время: {time}",
                reply_markup=keyboards.confirm_keyboard(date, time),
            )
            return
        await message.answer(
            f"😔 Время {format_date_label(date)}, {time} уже занято. "
            "Выберите другое время.",
            reply_markup=keyboards.main_menu_keyboard(),
        )
        return

    await message.answer(WELCOME_TEXT, reply_markup=keyboards.main_menu_keyboard())
    await _require_consent_message(message)


@router.message(Command("help"))
async def cmd_help(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(HELP_TEXT, reply_markup=keyboards.main_menu_keyboard())


@router.message(Command("privacy"))
async def cmd_privacy(message: Message) -> None:
    await message.answer(
        PRIVACY_TEXT,
        parse_mode="HTML",
        disable_web_page_preview=True,
    )


@router.message(Command("delete_me"))
async def cmd_delete_me(message: Message) -> None:
    if message.from_user is None:
        return
    user = db.get_user(DB_PATH, message.from_user.id)
    if user is None:
        await message.answer("ℹ️ В боте нет сохранённых данных, связанных с вашим профилем.")
        return
    bookings = db.get_user_bookings(DB_PATH, message.from_user.id)
    active = [b for b in bookings if b["status"] == "active"]
    warning = (
        f"\n\n⚠️ Активных записей: {len(active)}. Они будут отменены."
        if active
        else ""
    )
    await message.answer(
        "🗑 <b>Удаление данных</b>\n\n"
        "Будут удалены имя профиля, Telegram ID, контакты и связанные записи; "
        "история слотов сохранится без ваших персональных данных. "
        "Уведомления администратору будут удалены или заменены нейтральным текстом, "
        "если это позволяет Telegram."
        f"{warning}\n\nПродолжить?",
        reply_markup=keyboards.delete_me_keyboard(),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "delete_me|cancel")
async def cancel_delete_me(callback: CallbackQuery) -> None:
    await _edit_message(
        callback,
        "Удаление отменено. Ваши данные остались без изменений.",
        InlineKeyboardMarkup(inline_keyboard=[]),
    )
    await callback.answer()


@router.callback_query(F.data == "delete_me|confirm")
async def confirm_delete_me(callback: CallbackQuery, bot: Bot) -> None:
    if callback.from_user is None:
        return
    tg_id = callback.from_user.id
    try:
        booking_ids = await asyncio.to_thread(
            db.delete_telegram_user, DB_PATH, tg_id
        )
        db.queue_messages_for_bookings(DB_PATH, booking_ids, due_at=0)
        await privacy.cleanup_due_messages(
            bot, DB_PATH, BOT_RETENTION_DAYS, max_attempts=3
        )
    except Exception as exc:  # noqa: BLE001
        await callback.answer("Не удалось удалить данные. Попробуйте позже.", show_alert=True)
        return

    await _edit_message(
        callback,
        "✅ Данные удалены. Профиль и персональные данные записей стёрты. "
        "Активные записи отменены. Если захотите записаться снова, потребуется "
        "новое согласие.",
        InlineKeyboardMarkup(inline_keyboard=[]),
    )
    await callback.answer("Данные удалены")
    await safe_send_many(
        bot,
        ADMIN_IDS,
        "🗑 Пользователь удалил свои данные через /delete_me. "
        f"Обработано записей: {len(booking_ids)}.",
    )


@router.callback_query(F.data.startswith("consent|"))
async def consent_choice(callback: CallbackQuery) -> None:
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 3 or parts[1] not in {"yes", "no"}:
        await callback.answer("Некорректные данные", show_alert=True)
        return

    answer, resume = parts[1], parts[2]
    user = callback.from_user

    if answer == "no":
        await _edit_message(
            callback,
            CONSENT_DECLINED_TEXT,
            InlineKeyboardMarkup(inline_keyboard=[]),
        )
        await callback.answer("Согласие не дано")
        return

    db.upsert_user(DB_PATH, user.id, user.full_name)
    db.set_user_consent(DB_PATH, user.id, CONSENT_VERSION)
    await callback.answer("Согласие сохранено")

    if resume.startswith("deep|"):
        parts = resume.split("|")
        if len(parts) == 3 and _is_valid_date(parts[1]) and is_slot_free(DB_PATH, parts[1], parts[2]):
            await _edit_message(
                callback,
                "✅ Согласие сохранено.\n\nПодтвердите запись:\n\n"
                f"📅 Дата: {format_date_label(parts[1])}\n"
                f"🕘 Время: {parts[2]}",
                keyboards.confirm_keyboard(parts[1], parts[2]),
            )
            return
        await _edit_message(
            callback,
            "✅ Согласие сохранено. Выбранное время уже занято — выберите другое.",
            keyboards.dates_keyboard(_dates_with_free_slots()),
        )
        return

    if resume != "booking":
        await _edit_message(
            callback,
            "✅ Согласие сохранено. Теперь вы можете выбрать время в разделе «Записаться».",
            InlineKeyboardMarkup(inline_keyboard=[]),
        )
        return

    dates = _dates_with_free_slots()
    if not dates:
        await _edit_message(
            callback,
            "✅ Согласие сохранено.\n\n"
            "😔 Свободных слотов пока нет. Попробуйте зайти позже.",
            InlineKeyboardMarkup(inline_keyboard=[]),
        )
        return

    await _edit_message(
        callback,
        "✅ Согласие сохранено.\n\n📅 Выберите дату консультации:",
        keyboards.dates_keyboard(dates),
    )


@router.message(Command("admin"))
async def admin_access_denied(message: Message) -> None:
    """Reach this handler only when the user is not the configured admin."""
    await message.answer("⛔ У вас нет доступа к админ-панели.")


@router.message(F.text == "Записаться")
async def start_booking(message: Message, state: FSMContext) -> None:
    await state.clear()
    if not await _require_consent_message(message):
        return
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
    if not await _require_consent_callback(callback):
        return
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
    if not await _require_consent_callback(callback):
        return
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
    if not await _require_consent_callback(callback):
        return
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
    if not await _require_consent_callback(callback):
        return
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
    if not await _require_consent_callback(callback):
        return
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
        booking_id=booking_id,
        kind="new_booking",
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
        booking_id=booking_id,
        kind="client_cancelled",
    )


@router.callback_query(F.data == "menu|main")
async def back_to_menu(callback: CallbackQuery) -> None:
    await _edit_message(
        callback,
        "Главное меню открыто. Используйте кнопки ниже.",
        InlineKeyboardMarkup(inline_keyboard=[]),
    )
    await callback.answer()
