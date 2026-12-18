"""Client-facing handlers."""

import asyncio
import logging
from datetime import datetime

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot import channel_flow, config, db, keyboards, payment, privacy
from bot.config import ADMIN_IDS, BOT_RETENTION_DAYS, CONSENT_VERSION, DAYS_AHEAD, DB_PATH, TELEGRAM_BOT_URL
from bot.handlers import safe_send, safe_send_many, user_link
from bot.slots import format_date_label, get_free_slots, is_slot_free, upcoming_dates

router = Router(name="client")

WELCOME_TEXT = (
    "👋 Здравствуйте! Это бот записи к психологу.\n\n"
    "Здесь вы можете выбрать удобное время и записаться на консультацию.\n"
    "Нажмите «Записаться», чтобы увидеть свободные слоты."
)


def welcome_keyboard() -> InlineKeyboardMarkup:
    """Inline keyboard with useful links shown under the welcome message."""
    builder = InlineKeyboardBuilder()
    builder.button(text="🌐 Сайт", url="https://juliaturbasova.ru")
    builder.button(text="👤 Личный профиль", url="https://t.me/psycho_julia")
    builder.adjust(2)
    return builder.as_markup()

CONSENT_TEXT = (
    "🔐 <b>Согласие на обработку персональных данных</b>\n\n"
    "Скриншот оплаты передаётся администратору в Telegram для проверки. "
    "В VK и MAX сумма также распознаётся автоматически, а хеш помогает выявить повторы.\n\n"
    "Для записи нужно ваше согласие. Что обрабатывается: имя, фамилия "
    "(если укажете), телефон и/или ссылку на соцсеть, дата и время "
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
    "«Приватность» — политика обработки данных и ваши права.\n"
    "«Удалить данные» — удалить свои данные и профиль из бота.\n\n"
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


def _dates_with_free_slots(fmt=None) -> list[tuple[str, str]]:
    dates: list[tuple[str, str]] = []
    for iso_date in upcoming_dates(DAYS_AHEAD):
        if get_free_slots(DB_PATH, iso_date, fmt=fmt):
            dates.append((iso_date, format_date_label(iso_date)))
    return dates


def _clear_pending_reschedule(tg_id: int) -> None:
    db.set_meta(
        DB_PATH,
        channel_flow.reschedule_key("telegram", str(tg_id)),
        "",
    )


def _bookings_view(tg_id: int) -> tuple[str, InlineKeyboardMarkup]:
    bookings = db.get_user_bookings(DB_PATH, tg_id)
    if not bookings:
        return (
            "📋 У вас пока нет записей.",
            keyboards.client_bookings_keyboard([]),
        )

    from datetime import datetime, date
    today = config.now_local().date()
    lines = ["📋 Ваши записи:", ""]
    for booking in bookings:
        label = format_date_label(booking["date"])
        booking_date = datetime.strptime(booking["date"], "%Y-%m-%d").date()
        
        if booking["status"] == "active":
            if booking_date < today:
                status = "✅ запись состоялась"
            elif booking_date == today:
                status = "⏳ ожидаемая запись"
            else:
                status = "📅 предстоящая запись"
        else:
            status = "❌ отменена"
        
        lines.append(f"• {label}, {booking['time']} (по Москве) — {status}")

    return "\n".join(lines), keyboards.client_bookings_keyboard(bookings, today=today)


def _parse_start_payload(text: str | None) -> tuple[str, str, str | None] | None:
    """Parse the website deep link payload (shared with the channel flow)."""
    return channel_flow.parse_start_payload(text)


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    if message.from_user is not None:
        db.upsert_user(DB_PATH, message.from_user.id, message.from_user.full_name)
        _clear_pending_reschedule(message.from_user.id)

    preset = _parse_start_payload(message.text)
    if preset and message.from_user is not None:
        date, time, fmt = preset
        if not _has_consent(message.from_user.id):
            await message.answer(WELCOME_TEXT, reply_markup=welcome_keyboard())
            await _require_consent_message(message, resume=f"deep|{date}|{time}|{fmt or ''}")
            return
        if is_slot_free(DB_PATH, date, time, fmt):
            fmt_line = f"📋 Формат сессии: {channel_flow.FORMAT_LABELS[fmt]}\n" if fmt in channel_flow.FORMAT_LABELS else ""
            await message.answer(
                "Подтвердите запись:\n\n"
                f"📅 Дата: {format_date_label(date)}\n"
                f"🕘 Время: {time}\n"
                f"{fmt_line}",
                reply_markup=keyboards.confirm_keyboard(date, time, fmt),
            )
            return
        await message.answer(
            f"😔 Время {format_date_label(date)}, {time} уже занято. "
            "Выберите другое время.",
            reply_markup=keyboards.main_menu_keyboard(),
        )
        return

    await message.answer(WELCOME_TEXT, reply_markup=welcome_keyboard())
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
    # maxsplit=2: resume itself contains "|" (e.g. deep|2026-12-21|10:00|diag).
    parts = callback.data.split("|", 2) if callback.data else []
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
        fmt = parts[3] if len(parts) == 4 and parts[3] in channel_flow.FORMAT_LABELS else None
        if len(parts) in (3, 4) and _is_valid_date(parts[1]) and is_slot_free(DB_PATH, parts[1], parts[2], fmt):
            fmt_line = f"📋 Формат сессии: {channel_flow.FORMAT_LABELS[fmt]}\n" if fmt else ""
            await _edit_message(
                callback,
                "✅ Согласие сохранено.\n\nПодтвердите запись:\n\n"
                f"📅 Дата: {format_date_label(parts[1])}\n"
                f"🕘 Время: {parts[2]}\n"
                f"{fmt_line}",
                keyboards.confirm_keyboard(parts[1], parts[2], fmt),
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


def _unpaid_notice(booking):
    state = booking["payment_state"]
    if state.endswith("_submitted"):
        instruction = "Дождитесь проверки платежа администратором."
    elif state == "awaiting_final":
        instruction = "После консультации оплатите остаток и пришлите скриншот."
    else:
        instruction = "Внесите предоплату или отмените запись."
    return f"Запись №{booking['id']} · {format_date_label(booking['date'])}, {booking['time']}. {instruction}"


@router.message(F.text == "Записаться")
async def start_booking(message: Message, state: FSMContext) -> None:
    await state.clear()
    if message.from_user is not None:
        _clear_pending_reschedule(message.from_user.id)
    if not await _require_consent_message(message):
        return
    
    # Check if user has any unpaid/pending bookings
    if message.from_user is not None:
        existing_bookings = db.get_user_bookings(DB_PATH, message.from_user.id)
        unpaid_booking = next(
            (b for b in existing_bookings 
             if b["status"] == "active" and b.get("payment_state") in db.UNPAID),
            None
        )
        if unpaid_booking:
            await message.answer(
                _unpaid_notice(unpaid_booking),
                reply_markup=keyboards.client_bookings_keyboard(existing_bookings),
            )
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


@router.message(F.text == "ℹ️ Помощь")
async def show_help(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(HELP_TEXT, reply_markup=keyboards.main_menu_keyboard())


@router.message(F.text == "🔐 Приватность")
async def show_privacy(message: Message) -> None:
    await message.answer(
        PRIVACY_TEXT,
        parse_mode="HTML",
        disable_web_page_preview=True,
        reply_markup=keyboards.main_menu_keyboard(),
    )


@router.message(F.text == "🗑 Удалить данные")
async def show_delete_me(message: Message) -> None:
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


@router.callback_query(F.data.startswith("date|"))
async def choose_date(callback: CallbackQuery) -> None:
    if not await _require_consent_callback(callback):
        return
    
    if not db.get_meta(DB_PATH, channel_flow.reschedule_key("telegram", str(callback.from_user.id))):
        existing_bookings = db.get_user_bookings(DB_PATH, callback.from_user.id)
        unpaid_booking = next(
            (b for b in existing_bookings 
             if b["status"] == "active" and b.get("payment_state") in db.UNPAID),
            None
        )
        if unpaid_booking:
            await callback.answer(
                _unpaid_notice(unpaid_booking),
                show_alert=True
            )
            return
    
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 2 or not _is_valid_date(parts[1]):
        await callback.answer("Некорректная дата", show_alert=True)
        return

    date = parts[1]
    times = get_free_slots(DB_PATH, date, fmt=channel_flow.pending_format(DB_PATH, "telegram", str(callback.from_user.id)))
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
    times = get_free_slots(DB_PATH, date, fmt=channel_flow.pending_format(DB_PATH, "telegram", str(callback.from_user.id)))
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
    
    if not db.get_meta(DB_PATH, channel_flow.reschedule_key("telegram", str(callback.from_user.id))):
        existing_bookings = db.get_user_bookings(DB_PATH, callback.from_user.id)
        unpaid_booking = next(
            (b for b in existing_bookings 
             if b["status"] == "active" and b.get("payment_state") in db.UNPAID),
            None
        )
        if unpaid_booking:
            await callback.answer(
                _unpaid_notice(unpaid_booking),
                show_alert=True
            )
            return
    
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 3 or not _is_valid_date(parts[1]):
        await callback.answer("Некорректные данные", show_alert=True)
        return

    _, date, time = parts
    if not is_slot_free(DB_PATH, date, time):
        await callback.answer("Этот слот уже занят", show_alert=True)
        return

    pending_reschedule = db.get_meta(
        DB_PATH, channel_flow.reschedule_key("telegram", str(callback.from_user.id))
    )
    if pending_reschedule and str(pending_reschedule).isdigit():
        old = db.get_booking_full(DB_PATH, int(pending_reschedule))
        if old and not is_slot_free(DB_PATH, date, time, old["format"]):
            await callback.answer("Для этой консультации недостаточно времени", show_alert=True)
            return
        old_line = f"Было: {format_date_label(old['date'])}, {old['time']}\n" if old else ""
        await _edit_message(
            callback,
            "Перенести запись?\n\n"
            f"{old_line}"
            f"Станет: {format_date_label(date)}, {time}",
            keyboards.reschedule_confirm_keyboard(date, time),
        )
        await callback.answer()
        return

    await _edit_message(
        callback,
        "📋 Выберите формат консультации:\n\n"
        f"📅 Дата: {format_date_label(date)}\n"
        f"🕘 Время: {time}",
        keyboards.format_keyboard(date, time, extended=is_slot_free(DB_PATH, date, time, "extended")),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("fmt|"))
async def choose_format(callback: CallbackQuery) -> None:
    if not await _require_consent_callback(callback):
        return
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 4 or not _is_valid_date(parts[1]) or parts[3] not in channel_flow.FORMAT_LABELS:
        await callback.answer("Некорректные данные", show_alert=True)
        return

    _, date, time, fmt = parts
    if not is_slot_free(DB_PATH, date, time, fmt):
        await callback.answer("Этот слот уже занят", show_alert=True)
        return

    await _edit_message(
        callback,
        "Подтвердите запись:\n\n"
        f"📅 Дата: {format_date_label(date)}\n"
        f"🕘 Время: {time}\n"
        f"📋 Формат сессии: {channel_flow.FORMAT_LABELS[fmt]}",
        keyboards.confirm_keyboard(date, time, fmt),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("confirm|"))
async def confirm_booking(callback: CallbackQuery, bot: Bot) -> None:
    if not await _require_consent_callback(callback):
        return
    parts = callback.data.split("|") if callback.data else []
    if len(parts) not in (3, 4) or not _is_valid_date(parts[1]):
        await callback.answer("Некорректные данные", show_alert=True)
        return

    _, date, time = parts[:3]
    fmt = parts[3] if len(parts) == 4 and parts[3] in channel_flow.FORMAT_LABELS else None
    user = callback.from_user

    if not is_slot_free(DB_PATH, date, time, fmt):
        await callback.answer("Этот слот уже занят", show_alert=True)
        await _edit_message(
            callback,
            "😔 Этот слот только что заняли. Выберите другое время.",
            keyboards.dates_keyboard(_dates_with_free_slots()),
        )
        return

    # Check if user has any unpaid/pending bookings
    existing_bookings = db.get_user_bookings(DB_PATH, user.id)
    unpaid_booking = next(
        (b for b in existing_bookings 
         if b["status"] == "active" and b.get("payment_state") in db.UNPAID),
        None
    )
    if unpaid_booking:
        await callback.answer("У вас уже есть запись с незавершённой оплатой", show_alert=True)
        await _edit_message(
            callback,
            _unpaid_notice(unpaid_booking),
            keyboards.client_bookings_keyboard(existing_bookings),
        )
        return

    db.upsert_user(DB_PATH, user.id, user.full_name)
    booking_id = db.create_booking(
        DB_PATH,
        user.id,
        date,
        time,
        format=fmt,
        require_window=True,
        payment_state="awaiting_prepay",
        payment_prepay_amount=payment.prepay_amount(fmt),
    )
    if booking_id is None:
        if db.hold_limit_reached(DB_PATH, "telegram", user.id):
            await callback.answer(db.LIMIT_NOTICE, show_alert=True)
            return
        # Check if it's due to unpaid booking or slot taken
        existing_bookings = db.get_user_bookings(DB_PATH, user.id)
        unpaid_booking = next(
            (b for b in existing_bookings 
             if b["status"] == "active" and b.get("payment_state") in db.UNPAID),
            None
        )
        if unpaid_booking:
            await callback.answer("У вас уже есть запись с незавершённой оплатой", show_alert=True)
            await _edit_message(
                callback,
                _unpaid_notice(unpaid_booking),
                keyboards.client_bookings_keyboard(existing_bookings),
            )
        else:
            await callback.answer("Этот слот уже занят", show_alert=True)
            await _edit_message(
                callback,
                "😔 Этот слот только что заняли. Выберите другое время.",
                keyboards.dates_keyboard(_dates_with_free_slots()),
            )
        return

    label = format_date_label(date)
    fmt_line = f"📋 Формат сессии: {channel_flow.FORMAT_LABELS[fmt]}\n" if fmt else ""
    await _edit_message(
        callback,
        "📝 Запись создана — осталось подтвердить предоплатой.\n\n"
        f"📅 Дата: {label}\n"
        f"🕘 Время: {time}\n"
        f"{fmt_line}\n"
        f"{payment.payment_instructions(fmt)}\n\n"
        "После проверки оплаты пришлём подтверждение. "
        "Если планы изменятся, перенесите или отмените запись в разделе «Мои записи».",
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
        + (f"Формат сессии: {channel_flow.FORMAT_LABELS[fmt]}\n" if fmt else "")
        + f"Предоплата: ожидается ({payment.prepay_amount(fmt)} ₽)\n"
        + f"Запись №{booking_id}",
        parse_mode="HTML",
        booking_id=booking_id,
        kind="new_booking",
    )


@router.callback_query(F.data.startswith("reschedule|"))
async def start_reschedule(callback: CallbackQuery) -> None:
    if not await _require_consent_callback(callback):
        return
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 2 or not parts[1].isdigit():
        await callback.answer("Некорректные данные", show_alert=True)
        return
    booking_id = int(parts[1])
    booking = db.get_booking(DB_PATH, booking_id)
    if booking is None or booking["tg_id"] != callback.from_user.id:
        await callback.answer("Запись не найдена", show_alert=True)
        return
    if booking["status"] != "active":
        await callback.answer("Запись уже отменена", show_alert=True)
        return
    db.set_meta(
        DB_PATH,
        channel_flow.reschedule_key("telegram", str(callback.from_user.id)),
        str(booking_id),
    )
    await _edit_message(
        callback,
        f"📅 Выберите новую дату для записи {format_date_label(booking['date'])}, {booking['time']} (по Москве):",
        keyboards.dates_keyboard(_dates_with_free_slots(booking["format"])),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("confirm_reschedule|"))
async def confirm_reschedule(callback: CallbackQuery, bot: Bot) -> None:
    if not await _require_consent_callback(callback):
        return
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 3 or not _is_valid_date(parts[1]):
        await callback.answer("Некорректные данные", show_alert=True)
        return
    _, date, time = parts
    user = callback.from_user
    pending = db.get_meta(
        DB_PATH, channel_flow.reschedule_key("telegram", str(user.id))
    )
    if not pending or not str(pending).isdigit():
        await callback.answer("Сеанс выбора истёк, начните заново", show_alert=True)
        return
    old_id = int(pending)
    old = db.get_booking(DB_PATH, old_id)
    new_id = db.reschedule_booking(DB_PATH, old_id, "telegram", str(user.id), date, time, require_window=True)
    db.set_meta(DB_PATH, channel_flow.reschedule_key("telegram", str(user.id)), "")
    if new_id is None or old is None:
        if db.hold_limit_reached(DB_PATH, "telegram", user.id):
            await callback.answer(db.LIMIT_NOTICE, show_alert=True)
            return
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
        "✅ Запись перенесена!\n\n"
        f"📅 Дата: {label}\n"
        f"🕘 Время: {time}",
        InlineKeyboardMarkup(inline_keyboard=[]),
    )
    await callback.answer("Запись перенесена")

    await _send_booking_ics(bot, user.id, new_id)

    await safe_send_many(
        bot,
        ADMIN_IDS,
        "📅 <b>Клиент перенёс запись</b>\n\n"
        f"Клиент: {user_link(user.id, user.full_name)}\n"
        f"Telegram ID: {user.id}\n"
        f"Было: {format_date_label(old['date'])} ({old['date']}), {old['time']}\n"
        f"Станет: {label} ({date}), {time}\n"
        f"Новая запись №{new_id} (старая №{old_id} отменена)",
        parse_mode="HTML",
        booking_id=new_id,
        kind="reschedule",
    )


@router.callback_query(F.data.startswith("cancel|"))
async def cancel_my_booking(callback: CallbackQuery) -> None:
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

    await _edit_message(
        callback,
        "Отменить запись?\n\n"
        f"📅 Дата: {format_date_label(booking['date'])}\n"
        f"🕘 Время: {booking['time']} (по Москве)",
        keyboards.cancel_confirm_keyboard(booking_id),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("link|"))
async def booking_meeting_link(callback: CallbackQuery) -> None:
    if callback.from_user is None:
        return
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 2 or not parts[1].isdigit():
        await callback.answer("Некорректные данные", show_alert=True)
        return
    booking = db.get_booking_full(DB_PATH, int(parts[1]))
    if (
        not booking
        or booking.get("channel") != "telegram"
        or str(booking.get("tg_id")) != str(callback.from_user.id)
        or booking["status"] != "active"
        or not booking.get("meeting_url")
    ):
        await callback.answer("Ссылка пока недоступна", show_alert=True)
        return
    url = str(booking["meeting_url"])
    markup = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🔗 Открыть встречу", url=url)]]
    )
    if callback.message is not None:
        await callback.message.answer(f"🔗 Ссылка на встречу: {url}", reply_markup=markup)
    await callback.answer()


@router.callback_query(F.data == "my_bookings")
async def show_my_bookings_callback(callback: CallbackQuery) -> None:
    if callback.from_user is None:
        return
    text, reply_markup = _bookings_view(callback.from_user.id)
    await _edit_message(callback, text, reply_markup)
    await callback.answer()


@router.callback_query(F.data.startswith("cancel_yes|"))
async def confirm_cancel_my_booking(callback: CallbackQuery, bot: Bot) -> None:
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

    # Check if booking is in the past
    from datetime import datetime, date
    booking_date = datetime.strptime(booking["date"], "%Y-%m-%d").date()
    if booking_date < config.now_local().date():
        await callback.answer("Нельзя отменить прошедшую запись", show_alert=True)
        return

    success, meeting_id = db.cancel_booking_with_meeting(DB_PATH, booking_id)
    if not success:
        await callback.answer("Не удалось отменить запись", show_alert=True)
        return

    # Cancel Telemost meeting immediately if it exists
    if meeting_id:
        import aiohttp
        from bot import telemost
        async with telemost.session() as session:
            cancelled = await telemost.cancel_conference(session, str(meeting_id))
            if cancelled:
                db.mark_meeting_cancelled(DB_PATH, booking_id)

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
        f"Время: {booking['time']} (по Москве)\n"
        f"Запись №{booking_id}",
        parse_mode="HTML",
        booking_id=booking_id,
        kind="client_cancelled",
    )


@router.callback_query(F.data == "menu|main")
async def back_to_menu(callback: CallbackQuery) -> None:
    if callback.from_user is not None:
        _clear_pending_reschedule(callback.from_user.id)
    await _edit_message(
        callback,
        "Главное меню открыто. Используйте кнопки ниже.",
        InlineKeyboardMarkup(inline_keyboard=[]),
    )
    await callback.answer()


@router.message(F.photo)
async def payment_photo(message: Message, bot: Bot) -> None:
    """Payment screenshot: forward to admin for manual review."""
    if message.from_user is None or not message.photo:
        return
    user = message.from_user
    db.upsert_user(DB_PATH, user.id, user.full_name)

    if not await _require_consent_message(message):
        await message.answer("После согласия пришлите скриншот ещё раз.")
        return
    # Immediate acknowledgment
    await message.answer("Скриншот получен, отправляю администратору на проверку…")

    booking = db.latest_awaiting_payment(DB_PATH, "telegram", str(message.from_user.id))
    if not booking:
        await message.answer(
            "Сейчас нет записи, ожидающей оплаты. Скриншот можно будет отправить после записи."
        )
        return

    stage = "prepay" if booking["payment_state"] == "awaiting_prepay" else "final"
    if not db.mark_payment_submitted(DB_PATH, booking["id"], stage, None, message.photo[-1].file_id):
        await message.answer("Статус брони изменился. Если уже оплатили, свяжитесь с администратором.")
        return
    stage_label = "Предоплата" if booking.get("payment_state") == "awaiting_prepay" else "Остаток оплаты"
    caption = (
        "💳 <b>Скриншот оплаты</b>\n\n"
        f"Клиент: {message.from_user.full_name}\n"
        f"Запись #{booking['id']}, {format_date_label(booking['date'])} {booking['time']} (по Москве)\n"
        f"Этап: {stage_label}\n"
        f"Сумма: {booking.get('payment_prepay_amount') or 0} ₽\n"
    )
    delivered = False
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_photo(
                admin_id,
                message.photo[-1].file_id,
                caption=caption,
                parse_mode="HTML",
                reply_markup=keyboards.payment_review_keyboard(
                    booking["id"], "prepay" if booking.get("payment_state") == "awaiting_prepay" else "final"
                ),
            )
            delivered = True
        except Exception as exc:  # noqa: BLE001
            logging.getLogger(__name__).warning(
                "payment photo to admin failed: %s", exc.__class__.__name__
            )
    if not delivered:
        current = db.payment_booking(DB_PATH, booking["id"])
        if current and current["payment_state"] == stage + "_submitted":
            db.mark_payment_rejected(DB_PATH, current["id"], stage)
        await message.answer("Не удалось доставить скриншот. Попробуйте ещё раз или свяжитесь с администратором.")
        return
    await message.answer("Скриншот отправлен администратору на проверку. Ожидайте подтверждения.")


# Registered last: free-form text that matched nothing above gets the menu
# instead of silence. Admin-router texts are handled before this router.
@router.message(F.text)
async def catch_all_text(message: Message) -> None:
    await message.answer(
        "Не поняла команду. Используйте кнопки ниже.",
        reply_markup=keyboards.main_menu_keyboard(),
    )