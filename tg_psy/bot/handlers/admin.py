"""Admin (psychologist) handlers."""

import asyncio
import logging
import re
from datetime import datetime, timedelta
from urllib.parse import urlparse

from aiogram import Bot, F, Router
from aiogram.filters import BaseFilter, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from bot import channels, db, ics, keyboards, payment, privacy, telemost
from bot.config import ADMIN_IDS, BOT_RETENTION_DAYS, DAYS_AHEAD, DB_PATH, WORK_END, WORK_START
from bot.handlers import (
    booking_channel,
    client_label,
    notify_client,
    safe_send,
    safe_send_many,
    web_contact,
)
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
            channel = booking_channel(booking)
            if booking.get("pii_purged_at"):
                suffix = " — данные удалены"
            elif channel == "web":
                suffix = " — сайт"
            elif channel == "telegram" and booking.get("tg_id") is not None:
                suffix = f" (Telegram ID {booking['tg_id']})"
            else:
                suffix = (
                    f" ({channels.label(channel)} ID "
                    f"{booking.get('channel_user_id') or '—'})"
                )
            lines.append(
                f"• {booking['time']} — {client_label(booking)}{suffix}"
            )
        lines.extend(
            [
                "",
                "💬 Нажмите на имя клиента, чтобы открыть профиль и написать ему "
                "лично. Клиентам VK/MAX напишет бот при отмене; клиентам с "
                "сайта (🌐) пишите по указанным контактам.",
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


ERASE_USAGE = (
    "🗑 <b>Удаление данных</b>\n\n"
    "Команда: <code>/erase &lt;код заявки | id заявки | tg_id&gt;</code>\n\n"
    "Примеры:\n"
    "• <code>/erase A7K9Q2</code> — заявка по коду;\n"
    "• <code>/erase id:42</code> — заявка по id;\n"
    "• <code>/erase tg:123456789</code> — все данные Telegram-клиента.\n\n"
    "Если без префикса значение подходит и к заявке, и к клиенту, бот ничего "
    "не удалит и попросит уточнить. Действие необратимо: персональные поля "
    "стираются, активные записи отменяются, уведомления обрабатываются."
)


@router.message(Command("erase"))
async def cmd_erase(message: Message, bot: Bot) -> None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) != 2 or not parts[1].strip():
        await message.answer(ERASE_USAGE, parse_mode="HTML")
        return

    raw_target = parts[1].strip()
    try:
        target = await asyncio.to_thread(
            privacy.resolve_erase_target, DB_PATH, raw_target
        )
    except privacy.AmbiguousTarget as exc:
        if exc.matches:
            options = ", ".join(f"<code>/erase {m}</code>" for m in exc.matches)
            await message.answer(
                "⚠️ Идентификатор неоднозначен. Ничего не удалено. "
                f"Уточните: {options}",
                parse_mode="HTML",
            )
        else:
            await message.answer(
                "ℹ️ Ничего не найдено: проверьте код заявки, id заявки или tg_id."
            )
        return
    except Exception:  # noqa: BLE001 - DB errors must not crash the bot
        await message.answer("❌ Ошибка базы данных. Ничего не удалено. Попробуйте позже.")
        return

    try:
        result = await asyncio.to_thread(
            privacy.erase_target, DB_PATH, target
        )
        db.queue_messages_for_bookings(DB_PATH, result["bookings"], due_at=0)
        await privacy.cleanup_due_messages(
            bot, DB_PATH, BOT_RETENTION_DAYS, max_attempts=3
        )
    except Exception:  # noqa: BLE001
        await message.answer("❌ Ошибка базы данных при удалении. Проверьте логи.")
        return

    kind_label = {
        "ref": "заявка по коду",
        "id": "заявка по id",
        "tg": "Telegram-клиент",
    }.get(result["kind"], "запись")
    await message.answer(
        f"✅ Удалено: {kind_label}. Обработано записей: {len(result['bookings'])}. "
        "Персональные поля стёрты; история слотов сохранена без данных клиента."
    )


@router.callback_query(F.data == "admin|erase")
async def show_erase_help(callback: CallbackQuery) -> None:
    await _edit_message(
        callback,
        ERASE_USAGE,
        keyboards.admin_menu_keyboard(),
        parse_mode="HTML",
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
async def admin_cancel_booking(callback: CallbackQuery) -> None:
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

    await _edit_message(
        callback,
        "Отменить запись?\n\n"
        f"📅 Дата: {format_date_label(booking['date'])} ({booking['date']})\n"
        f"🕘 Время: {booking['time']}\n"
        f"Клиент: {client_label(booking)}",
        keyboards.admin_cancel_confirm_keyboard(booking_id, booking["date"]),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin_cancel_yes|"))
async def confirm_admin_cancel_booking(callback: CallbackQuery, bot: Bot) -> None:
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

    date = booking["date"]
    label = format_date_label(date)
    await _show_schedule(callback, date)
    await callback.answer("Запись отменена")

    if booking_channel(booking) == "web":
        # Website client: the bot cannot message them, so show the admin who to tell.
        await safe_send_many(
            bot,
            ADMIN_IDS,
            f"⚠️ Отменена запись с сайта ({label}, {booking['time']}). "
            "Бот не может написать этому клиенту — сообщите ему об отмене сами:\n"
            f"{web_contact(booking)}",
            parse_mode="HTML",
            booking_id=booking_id,
            kind="admin_cancelled",
        )
        return

    delivered = await notify_client(
        bot,
        booking,
        "❌ Ваша запись отменена администратором.\n\n"
        f"📅 Дата: {label}\n"
        f"🕘 Время: {booking['time']} (по Москве)\n\n"
        "Вы можете выбрать другое время в разделе «Записаться».",
        kind="admin_cancelled",
    )
    if not delivered:
        await safe_send_many(
            bot,
            ADMIN_IDS,
            f"⚠️ Запись №{booking_id} отменена, но уведомить клиента в "
            f"{channels.label(booking_channel(booking))} не удалось. "
            "Свяжитесь с клиентом вручную.",
            booking_id=booking_id,
            kind="admin_cancelled",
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
    web_clients = []
    unreachable = []
    for booking in cancelled:
        if booking_channel(booking) == "web":
            web_clients.append(booking)
            continue
        delivered = await notify_client(
            bot,
            booking,
            "❌ Ваша запись отменена: администратор закрыл этот день.\n\n"
            f"📅 Дата: {label}\n"
            f"🕘 Время: {booking['time']}\n\n"
            "Приносим извинения за неудобства. Вы можете записаться на другое время.",
            kind="day_closed",
        )
        if not delivered:
            unreachable.append(booking)

    text = f"✅ День {label} ({date}) закрыт.\nОтменено записей: {len(cancelled)}."
    if web_clients:
        text += (
            "\n\n⚠️ Клиентам с сайта бот написать не может — сообщите им сами:\n"
            + "\n".join(f"• {b['time']} — {web_contact(b)}" for b in web_clients)
        )
    if unreachable:
        text += (
            "\n\n⚠️ Не удалось уведомить клиентов VK/MAX — напишите им вручную:\n"
            + "\n".join(
                f"• {b['time']} — {client_label(b)}" for b in unreachable
            )
        )
    await _edit_message(
        callback,
        text,
        keyboards.admin_menu_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer("День закрыт")


# ------------------------------------------------------------------ meetings
MEETING_STATE_LABELS = {
    None: "⏳ ещё не создана",
    "": "⏳ ещё не создана",
    "creating": "⏳ создаётся",
    "created": "✅ создана",
    "failed": "⚠️ ошибка, будет повтор",
    "failed_final": "❌ ошибка, попытки исчерпаны",
    "ambiguous": "⚠️ неоднозначно, нужна проверка",
    "auth_error": "❌ ошибка авторизации",
    "late": "⌛ пропущено (началось)",
}

MEETING_USAGE = (
    "🎥 <b>Встречи в Яндекс Телемосте</b>\n\n"
    "Ссылка создаётся автоматически за 15 минут до консультации и уходит "
    "клиенту в его канал.\n\n"
    "<code>/meeting</code> — состояние встреч на сегодня и завтра\n"
    "<code>/meeting retry ID</code> — повторить создание\n"
    "<code>/meeting resolve ID https://…</code> — сохранить ссылку, созданную вручную\n"
    "<code>/meeting resend ID</code> — отправить сохранённую ссылку ещё раз\n\n"
    f"Телемост: {'токен задан' if telemost.is_configured() else '❌ TELEMOST_OAUTH_TOKEN не задан'}\n"
    f"VK: {'включён' if channels.is_enabled('vk') else 'выключен'}\n"
    f"MAX: {'включён' if channels.is_enabled('max') else 'выключен'}"
)


def _meeting_lines(booking: dict) -> str:
    state = booking.get("meeting_state")
    label = MEETING_STATE_LABELS.get(state, str(state))
    link = "ссылка отправлена" if booking.get("link_sent_at") else "ссылка не отправлена"
    if booking.get("link_error"):
        link += f" (ошибка: {booking['link_error'][:60]})"
    attempts = int(booking.get("meeting_attempts") or 0)
    text = (
        f"\n<b>№{booking['id']}</b> · {format_date_label(booking['date'])} "
        f"{booking['time']} · {channels.label(booking_channel(booking))}\n"
        f"{client_label(booking)}\n"
        f"{label}, попыток: {attempts}; {link}"
    )
    if booking.get("meeting_url"):
        text += f"\n{booking['meeting_url']}"
    if booking.get("meeting_error"):
        text += f"\nОшибка: {booking['meeting_error'][:100]}"
    return text


def _meetings_report() -> tuple[str, InlineKeyboardMarkup]:
    days = upcoming_dates(2)
    bookings = db.active_bookings_between(DB_PATH, days[0], days[-1])
    lines = ["🎥 <b>Встречи: сегодня и завтра</b>", ""]
    builder_rows: list[list[tuple[str, str]]] = []
    for booking in bookings:
        lines.append(_meeting_lines(booking))
        state = booking.get("meeting_state") or ""
        if booking.get("meeting_url") and not booking.get("link_sent_at"):
            builder_rows.append([(f"📤 Отправить №{booking['id']}", f"mlink|{booking['id']}")])
        elif booking.get("meeting_url"):
            builder_rows.append([(f"🔁 Ещё раз №{booking['id']}", f"mlink|{booking['id']}")])
        elif state in {"failed", "failed_final", "auth_error", ""}:
            builder_rows.append([(f"🔁 Повторить №{booking['id']}", f"mretry|{booking['id']}")])
    if not bookings:
        lines.append("Активных записей нет.")
    lines.append("")
    lines.append(
        "Для неоднозначных встреч автоповтор отключён: проверьте конференции "
        "в Телемосте и при необходимости используйте <code>/meeting resolve</code>."
    )

    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup as Markup

    rows = [[InlineKeyboardButton(text=text, callback_data=data)] for text, data in builder_rows]
    rows.append([InlineKeyboardButton(text="⬅️ В меню", callback_data="admin|menu")])
    return "\n".join(lines), Markup(inline_keyboard=rows)


@router.message(Command("meeting"))
async def cmd_meeting(message: Message) -> None:
    parts = (message.text or "").split(maxsplit=4)
    if len(parts) == 1:
        text, markup = await asyncio.to_thread(_meetings_report)
        await message.answer(text, parse_mode="HTML", reply_markup=markup)
        return

    action = parts[1].lower()
    if action not in {"retry", "resolve", "resend"}:
        await message.answer(MEETING_USAGE, parse_mode="HTML")
        return

    if len(parts) < 3 or not parts[2].isdigit():
        await message.answer(MEETING_USAGE, parse_mode="HTML")
        return

    booking_id = int(parts[2])
    booking = await asyncio.to_thread(db.get_booking_full, DB_PATH, booking_id)
    if not booking:
        await message.answer("Запись не найдена.")
        return
    if booking.get("status") != "active":
        await message.answer("Запись не активна — встреча не нужна.")
        return

    if action == "retry":
        ok, text = await asyncio.to_thread(_retry_meeting_sync, booking)
        await message.answer(text, parse_mode="HTML")
        return

    if action == "resolve":
        if len(parts) < 4:
            await message.answer(
                "Укажите ссылку: <code>/meeting resolve ID https://…</code>",
                parse_mode="HTML",
            )
            return
        url = parts[3].strip()
        if not _is_telemost_url(url):
            await message.answer(
                "Ссылка должна быть https://…telemost.yandex.ru/… "
                "Ссылки других сервисов не принимаются."
            )
            return
        await asyncio.to_thread(
            db.save_meeting, DB_PATH, booking_id, "manual", url
        )
        db.add_admin_event(
            DB_PATH,
            "meeting_manual",
            f"ℹ️ Для записи №{booking_id} сохранена ссылка, созданная вручную. "
            "Клиент получит её автоматически в ближайшем цикле планировщика.",
            booking_id=booking_id,
        )
        await message.answer(
            "✅ Ссылка сохранена. Планировщик отправит её клиенту автоматически.",
        )
        return

    if action == "resend":
        if not booking.get("meeting_url"):
            await message.answer(
                "У записи нет сохранённой ссылки. Используйте /meeting retry или "
                "/meeting resolve."
            )
            return
        await asyncio.to_thread(db.reset_link, DB_PATH, booking_id)
        await message.answer(
            "✅ Отправка ссылки запланирована. Планировщик повторит её в "
            "ближайшем цикле."
        )


def _retry_meeting_sync(booking: dict) -> tuple[bool, str]:
    if booking.get("meeting_url"):
        return False, (
            "У записи уже есть ссылка. Чтобы отправить её снова, используйте "
            "/meeting resend."
        )
    if (booking.get("meeting_state") or "") == "ambiguous":
        return False, (
            "⚠️ Результат прошлого запроса неоднозначен: встреча могла быть "
            "создана. Автоповтор заблокирован. Проверьте конференции в "
            "Телемосте: если встречи нет — /meeting retry после проверки, "
            "если есть — /meeting resolve ID <ссылка>."
        )
    db.reset_meeting(DB_PATH, int(booking["id"]))
    return True, "✅ Создание встречи запланировано. Планировщик выполнит его в ближайшем цикле."


def _is_telemost_url(url: str) -> bool:
    parsed = urlparse(url)
    return (
        parsed.scheme == "https"
        and bool(parsed.netloc)
        and (parsed.netloc == "telemost.yandex.ru" or parsed.netloc.endswith(".telemost.yandex.ru"))
    )


async def _notify_payment_client(bot: Bot, booking: dict, text: str) -> None:
    channel = booking.get("channel") or "telegram"
    if channel == "telegram" and booking.get("tg_id"):
        try:
            await bot.send_message(int(booking["tg_id"]), text)
        except Exception as exc:  # noqa: BLE001
            logging.getLogger(__name__).warning(
                "payment client notify failed: %s", exc.__class__.__name__
            )
    elif channel in ("vk", "max") and booking.get("channel_user_id"):
        db.queue_channel_message(
            DB_PATH, channel, str(booking["channel_user_id"]), text
        )


def _payment_stage_parts(callback: CallbackQuery) -> tuple[int, str] | None:
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 3 or not parts[1].isdigit() or parts[2] not in ("prepay", "final"):
        return None
    return int(parts[1]), parts[2]


@router.callback_query(F.data.startswith("pay_ok|"))
async def confirm_payment(callback: CallbackQuery, bot: Bot) -> None:
    parsed = _payment_stage_parts(callback)
    if parsed is None:
        await callback.answer("Некорректные данные", show_alert=True)
        return
    booking_id, stage = parsed
    booking = db.payment_booking(DB_PATH, booking_id)
    if booking:
        booking_id = booking["id"]
    
    # Allow confirming from both awaiting_prepay (manual admin confirm) and prepay_submitted (after screenshot)
    if stage == "prepay":
        valid_states = ["awaiting_prepay", "prepay_submitted"]
    else:
        valid_states = ["awaiting_final", "final_submitted"]
    
    if booking is None or booking.get("payment_state") not in valid_states:
        await callback.answer("Статус оплаты уже изменился — обновите сообщение", show_alert=True)
        return

    if not db.mark_payment_verified(DB_PATH, booking_id, stage):
        await callback.answer("Статус записи изменился. Обновите сообщение.", show_alert=True)
        return
    await callback.answer("✅ Оплата подтверждена, уведомление отправлено клиенту")
    if callback.message is not None:
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:  # noqa: BLE001
            pass

    if stage == "prepay":
        fmt = booking.get("format")
        fmt_labels = {
            "diag": "Диагностическая консультация (60 минут)",
            "regular": "Регулярная сессия (60 минут)",
            "extended": "Расширенная сессия (80 минут)",
        }
        total = payment.FORMAT_PRICES.get(fmt or "", payment.FORMAT_PRICES["regular"])
        remaining = total - total // 2
        caption = (
            "✅ <b>Оплата подтверждена — вы записаны!</b>\n\n"
            f"📅 {format_date_label(booking['date'])}, {booking['time']} (время по Москве)\n"
            f"📋 Формат: {fmt_labels.get(fmt or '', 'Регулярная сессия (60 минут)')}\n\n"
            f"💳 Остаток {remaining} ₽ оплатите после сессии по тем же реквизитам, что и предоплату.\n"
            "📎 Файл добавит встречу в календарь, чтобы вы её не пропустили."
        )
        # Send ICS for Telegram channel
        sent = False
        if booking.get("channel") == "telegram" and booking.get("tg_id"):
            sent = await ics.send_booking_ics(
                bot, int(booking["tg_id"]), booking, caption=caption
            )
        # For other channels, send text notification
        if not sent:
            await _notify_payment_client(
                bot,
                booking,
                "✅ Оплата подтверждена — вы записаны!\n\n"
                f"📅 {format_date_label(booking['date'])}, {booking['time']} (время по Москве)\n"
                f"📋 Формат: {fmt_labels.get(fmt or '', 'Регулярная сессия (60 минут)')}\n\n"
                f"💳 Остаток {remaining} ₽ оплатите после сессии по тем же реквизитам, что и предоплату:\n"
                f"{payment._details_text()}\n"
                "Пришлите скриншот оплаты сюда же.",
            )
        return

    await _notify_payment_client(bot, booking, "✅ Оплата подтверждена полностью. Спасибо!")
    fmt = booking.get("format")
    fmt_labels = {
        "diag": "Диагностическая консультация (60 минут)",
        "regular": "Регулярная сессия (60 минут)",
        "extended": "Расширенная сессия (80 минут)",
    }
    total = payment.FORMAT_PRICES.get(fmt or "", payment.FORMAT_PRICES["regular"])
    package = (
        "🧾 <b>Оплата завершена — сформируйте чек в «Мой налог»</b>\n\n"
        f"Клиент: {client_label(booking)}\n"
        f"Запись №{booking_id}, {format_date_label(booking['date'])} {booking['time']} (время по Москве)\n"
        f"Формат: {fmt_labels.get(fmt or '', 'Регулярная сессия (60 минут)')}\n"
        f"Сумма итого: {total} ₽"
    )
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(
                admin_id,
                package,
                parse_mode="HTML",
                reply_markup=keyboards.receipt_done_keyboard(booking_id),
            )
        except Exception as exc:  # noqa: BLE001
            logging.getLogger(__name__).warning(
                "payment package to admin failed: %s", exc.__class__.__name__
            )


@router.callback_query(F.data.startswith("pay_no|"))
async def reject_payment(callback: CallbackQuery, bot: Bot) -> None:
    parsed = _payment_stage_parts(callback)
    if parsed is None:
        await callback.answer("Некорректные данные", show_alert=True)
        return
    booking_id, stage = parsed
    booking = db.payment_booking(DB_PATH, booking_id)
    if booking:
        booking_id = booking["id"]
    
    # Allow rejection from awaiting_* states (Telegram) and submitted states (VK/MAX)
    if stage == "prepay":
        valid_states = ["awaiting_prepay", "prepay_submitted"]
    else:
        valid_states = ["awaiting_final", "final_submitted"]
    
    if booking is None or booking.get("payment_state") not in valid_states:
        await callback.answer("Скриншот ещё не был отправлен — отклонять нечего", show_alert=True)
        return

    if not db.mark_payment_rejected(DB_PATH, booking_id, stage):
        await callback.answer("Статус записи изменился. Обновите сообщение.", show_alert=True)
        return
    await callback.answer("Скриншот отклонён")
    if callback.message is not None:
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:  # noqa: BLE001
            pass
    current = db.payment_booking(DB_PATH, booking_id)
    if not current or current["status"] != "active":
        return  # Expiry already queued a notification.
    stage_label = "предоплаты" if stage == "prepay" else "оплаты остатка"
    await _notify_payment_client(
        bot,
        booking,
        f"❌ Скриншот {stage_label} не принят.\n\n"
        "Не удалось распознать сумму или реквизиты на изображении.\n"
        "Пожалуйста, пришлите чёткий скриншот оплаты ещё раз.\n\n"
        "Убедитесь, что на скриншоте видно:\n"
        "• Сумма перевода\n"
        "• Реквизиты получателя\n"
        "• Дата и время операции\n"
        "• Статус «Успешно»",
    )


@router.callback_query(F.data.startswith("receipt_done|"))
async def receipt_issued(callback: CallbackQuery, bot: Bot) -> None:
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 2 or not parts[1].isdigit():
        await callback.answer("Некорректные данные", show_alert=True)
        return
    booking_id = int(parts[1])
    booking = db.payment_booking(DB_PATH, booking_id)
    if booking:
        booking_id = booking["id"]
    if booking is None or booking.get("receipt_issued_at"):
        await callback.answer("Чек уже отмечен", show_alert=True)
        return

    db.mark_receipt_issued(DB_PATH, booking_id)
    await callback.answer("Чек отмечен как выданный")
    if callback.message is not None:
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:  # noqa: BLE001
            pass
    await _notify_payment_client(
        bot, booking, "Спасибо! Чек сформирован — отправим его вам в ближайшее время."
    )


@router.callback_query(F.data == "admin|meetings")
async def show_meetings(callback: CallbackQuery) -> None:
    text, markup = await asyncio.to_thread(_meetings_report)
    await _edit_message(callback, text, markup, parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data.startswith("mretry|"))
async def retry_meeting_callback(callback: CallbackQuery) -> None:
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 2 or not parts[1].isdigit():
        await callback.answer("Некорректные данные", show_alert=True)
        return
    booking = await asyncio.to_thread(db.get_booking_full, DB_PATH, int(parts[1]))
    if not booking:
        await callback.answer("Запись не найдена", show_alert=True)
        return
    _ok, text = await asyncio.to_thread(_retry_meeting_sync, booking)
    await callback.answer()
    if isinstance(callback.message, Message):
        await callback.message.answer(text, parse_mode="HTML")


@router.callback_query(F.data.startswith("mlink|"))
async def resend_link_callback(callback: CallbackQuery) -> None:
    parts = callback.data.split("|") if callback.data else []
    if len(parts) != 2 or not parts[1].isdigit():
        await callback.answer("Некорректные данные", show_alert=True)
        return
    booking = await asyncio.to_thread(db.get_booking_full, DB_PATH, int(parts[1]))
    if not booking or not booking.get("meeting_url"):
        await callback.answer("Ссылки нет", show_alert=True)
        return
    await asyncio.to_thread(db.reset_link, DB_PATH, int(parts[1]))
    await callback.answer("Отправка запланирована")
    if isinstance(callback.message, Message):
        await callback.message.answer(
            "✅ Планировщик отправит ссылку клиенту в ближайшем цикле."
        )
