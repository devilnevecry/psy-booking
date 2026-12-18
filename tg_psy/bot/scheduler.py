"""Consultation scheduler: creates a Yandex Telemost meeting 15 minutes before
each confirmed consultation and delivers the join link through the channel the
client booked in.

Design notes
------------
* State lives in SQLite (``bookings.meeting_*`` / ``link_*``), so a restart
  never loses a planned delivery.
* ``claim_meeting`` is a single atomic UPDATE: even if the process is started
  twice, only one worker may call Telemost for a booking.
* A request that times out is *ambiguous*: the conference may exist. Such rows
  are never retried automatically; the administrator gets a Telegram notice.
* Cancelled bookings are excluded by ``status = 'active'``; there is no
  reschedule operation in the product (clients cancel and book a new slot), so
  a moved consultation is a new row with its own meeting.
* Delivery attempts are capped (5) with exponential backoff.
"""

from __future__ import annotations

import asyncio
import html
import logging
import time
from datetime import datetime, timedelta

from aiogram import Bot

from bot import channels, config, db, redact, telemost
from bot.slots import format_date_label

logger = logging.getLogger(__name__)

STALE_CLAIM_MINUTES = 10
LINK_MAX_ATTEMPTS = 5
MEETING_RETRY_CAP_SECONDS = 900
LINK_RETRY_CAP_SECONDS = 900

TERMINAL_STATES = {"ambiguous", "auth_error", "failed_final", "late"}


# ------------------------------------------------------------------ helpers
def _start(booking: dict) -> datetime | None:
    try:
        return datetime.strptime(f"{booking['date']} {booking['time']}", "%Y-%m-%d %H:%M")
    except (KeyError, TypeError, ValueError):
        return None


def _client(booking: dict) -> str:
    name = booking.get("display_name") or booking.get("client_name") or "без имени"
    return f"{html.escape(str(name))} ({channels.label(booking.get('channel'))}, ID {booking.get('channel_user_id') or booking.get('tg_id')})"


def _slot(booking: dict) -> str:
    return f"{format_date_label(booking['date'])}, {booking['time']} ({booking['date']})"


def _meeting_text(booking: dict) -> str:
    return (
        "🎥 <b>Ваша видеовстреча</b>\n\n"
        f"📅 {format_date_label(booking['date'])}, {booking['time']}\n\n"
        "Ссылка для входа в Яндекс Телемост:\n"
        f"{booking['meeting_url']}\n\n"
        "Подключитесь за 2–3 минуты до начала. Ссылка создана для этой "
        "консультации."
    )


def _link_buttons(booking: dict) -> list[list[channels.Button]]:
    return [[{"label": "Открыть Телемост", "url": booking["meeting_url"]}]]


def _notify(
    booking: dict, kind: str, text: str
) -> None:
    db.add_admin_event(config.DB_PATH, kind, text, booking_id=int(booking["id"]))


def _warn_once(key: str, text: str, booking_id: int | None = None) -> None:
    """Add an admin event at most once per key (survives restarts via meta)."""
    meta_key = f"notified:{key}"
    if db.get_meta(config.DB_PATH, meta_key):
        return
    db.set_meta(config.DB_PATH, meta_key, int(time.time()))
    db.add_admin_event(config.DB_PATH, "meeting_notice", text, booking_id=booking_id)


AMBIGUOUS_RENOTIFY_AFTER = timedelta(minutes=60)


def _renotify_ambiguous(booking: dict, now: datetime) -> None:
    """Remind the admin (hourly) about an ambiguous meeting that is still open."""
    start = _start(booking)
    if start is None or now >= start:
        return
    claimed = None
    for field in ("meeting_claimed_at", "meeting_created_at", "created_at"):
        raw = booking.get(field)
        if raw:
            try:
                claimed = datetime.fromisoformat(str(raw))
                break
            except ValueError:
                continue
    if claimed is None or now - claimed < AMBIGUOUS_RENOTIFY_AFTER:
        return
    booking_id = int(booking["id"])
    key = f"meeting_renotify:{booking_id}"
    now_ts = int(time.time())
    last = db.get_meta(config.DB_PATH, key)
    if last:
        try:
            if now_ts - int(last) < 3600:
                return
        except ValueError:
            pass
    db.set_meta(config.DB_PATH, key, now_ts)
    _notify(
        booking,
        "meeting_ambiguous",
        "⏰ <b>Телемост: встреча всё ещё в неоднозначном состоянии</b>\n\n"
        f"Запись №{booking_id}, {_slot(booking)}\n"
        f"Клиент: {_client(booking)}\n\n"
        "Проверьте Телемост: если встречи нет — "
        f"<code>/meeting retry {booking_id}</code>, "
        f"если есть — <code>/meeting resolve {booking_id} https://…</code>.",
    )


# ------------------------------------------------------------- meeting step
async def _create_meeting(session, booking: dict) -> None:
    booking_id = int(booking["id"])
    now = datetime.now()
    now_ts = int(now.timestamp())
    if not db.claim_meeting(config.DB_PATH, booking_id, now_ts):
        return  # another worker / wrong state

    attempts = int(booking.get("meeting_attempts") or 0) + 1
    try:
        meeting = await telemost.create_conference(session)
    except telemost.TelemostAuthError as exc:
        db.fail_meeting(config.DB_PATH, booking_id, "auth_error", str(exc))
        _notify(
            booking,
            "meeting_failed",
            "❌ <b>Телемост: ошибка авторизации</b>\n\n"
            f"Запись №{booking_id}, {_slot(booking)}\n"
            f"Клиент: {_client(booking)}\n"
            f"Ошибка: {html.escape(redact.redact_text(str(exc)))[:160]}\n\n"
            "Автоповторы отключены. Проверьте TELEMOST_OAUTH_TOKEN и права "
            "приложения (telemost-api:conferences.create).",
        )
        return
    except telemost.TelemostAmbiguous as exc:
        db.fail_meeting(config.DB_PATH, booking_id, "ambiguous", str(exc))
        _notify(
            booking,
            "meeting_ambiguous",
            "⚠️ <b>Телемост: неоднозначный результат</b>\n\n"
            f"Запись №{booking_id}, {_slot(booking)}\n"
            f"Клиент: {_client(booking)}\n"
            f"Ошибка: {html.escape(redact.redact_text(str(exc)))[:160]}\n\n"
            "Встреча могла быть создана. Автоповтор отключён, чтобы не "
            "создавать дубликаты. Проверьте конференции в Яндекс Телемосте "
            "и при необходимости создайте ссылку вручную.",
        )
        return
    except telemost.TelemostError as exc:
        retryable = bool(getattr(exc, "retryable", True))
        if retryable and attempts < config.MEETING_MAX_ATTEMPTS:
            delay = min(60 * (2 ** max(attempts - 1, 0)), MEETING_RETRY_CAP_SECONDS)
            db.fail_meeting(
                config.DB_PATH, booking_id, "failed", str(exc), now_ts + delay
            )
            _notify(
                booking,
                "meeting_retry",
                "⚠️ <b>Телемост: временная ошибка</b>\n\n"
                f"Запись №{booking_id}, {_slot(booking)}\n"
                f"Клиент: {_client(booking)}\n"
                f"Попытка {attempts} из {config.MEETING_MAX_ATTEMPTS}, "
                f"повтор через {delay} с.\n"
                f"Ошибка: {html.escape(redact.redact_text(str(exc)))[:160]}",
            )
        else:
            db.fail_meeting(config.DB_PATH, booking_id, "failed_final", str(exc))
            _notify(
                booking,
                "meeting_failed",
                "❌ <b>Телемост: встреча не создана</b>\n\n"
                f"Запись №{booking_id}, {_slot(booking)}\n"
                f"Клиент: {_client(booking)}\n"
                f"Попыток: {attempts}.\n"
                f"Ошибка: {html.escape(redact.redact_text(str(exc)))[:160]}\n\n"
                "Создайте встречу и отправьте ссылку клиенту вручную.",
            )
        return
    except Exception as exc:  # noqa: BLE001 - never kill the scheduler
        db.fail_meeting(config.DB_PATH, booking_id, "ambiguous", exc.__class__.__name__)
        logger.exception("Unexpected Telemost error for booking %s", booking_id)
        _notify(
            booking,
            "meeting_ambiguous",
            "⚠️ <b>Телемост: неизвестная ошибка</b>\n\n"
            f"Запись №{booking_id}, {_slot(booking)}\n"
            f"Ошибка: {html.escape(exc.__class__.__name__)}\n\n"
            "Автоповтор отключён. Проверьте вручную.",
        )
        return

    db.save_meeting(config.DB_PATH, booking_id, meeting["id"], meeting["join_url"])
    _notify(
        booking,
        "meeting_created",
        "✅ <b>Встреча в Телемосте создана</b>\n\n"
        f"Запись №{booking_id}, {_slot(booking)}\n"
        f"Клиент: {_client(booking)}\n"
        f"ID встречи: {html.escape(meeting['id'])}\n"
        f"Ссылка: {html.escape(meeting['join_url'])}",
    )
    logger.info("Meeting created for booking %s", booking_id)


# -------------------------------------------------------------- delivery
async def _deliver_link(bot: Bot, session, booking: dict) -> None:
    booking_id = int(booking["id"])
    channel = (booking.get("channel") or "telegram").lower()
    user_id = str(booking.get("channel_user_id") or booking.get("tg_id") or "")
    if not user_id:
        db.mark_link_error(
            config.DB_PATH,
            booking_id,
            "no channel user id",
            attempts=LINK_MAX_ATTEMPTS,
        )
        _notify(
            booking,
            "link_failed",
            "❌ <b>Ссылка не отправлена</b>\n\n"
            f"Запись №{booking_id}, {_slot(booking)}\n"
            f"В записи нет ID клиента в канале. Отправьте ссылку вручную:\n"
            f"{html.escape(str(booking.get('meeting_url')))}",
        )
        return

    attempts = int(booking.get("link_attempts") or 0)
    if attempts >= LINK_MAX_ATTEMPTS:
        return  # retry budget exhausted; the admin was already notified
    try:
        await channels.send(
            channel,
            user_id,
            _meeting_text(booking),
            _link_buttons(booking),
            telegram_bot=bot,
            session=session,
        )
    except channels.ChannelError as exc:
        attempts += 1
        retryable = bool(getattr(exc, "retryable", True))
        final = (not retryable) or attempts >= LINK_MAX_ATTEMPTS
        delay = 0 if final else min(60 * (2 ** max(attempts - 1, 0)), LINK_RETRY_CAP_SECONDS)
        db.mark_link_error(
            config.DB_PATH,
            booking_id,
            str(exc),
            attempts=attempts,
            next_attempt_at=int(time.time()) + delay,
        )
        if attempts == 1 or final:
            _notify(
                booking,
                "link_failed" if final else "link_retry",
                ("❌ <b>Ссылка не доставлена</b>" if final else "⚠️ <b>Ссылка не доставлена, будет повтор</b>")
                + "\n\n"
                f"Запись №{booking_id}, {_slot(booking)}\n"
                f"Клиент: {_client(booking)}\n"
                f"Попытка {attempts} из {LINK_MAX_ATTEMPTS}.\n"
                f"Ошибка: {html.escape(redact.redact_text(str(exc)))[:160]}\n\n"
                "Ссылка (можно отправить вручную):\n"
                f"{html.escape(str(booking.get('meeting_url')))}",
            )
        logger.warning("Link delivery failed for booking %s: %s", booking_id, exc)
        return

    db.mark_link_sent(config.DB_PATH, booking_id)
    _notify(
        booking,
        "link_sent",
        "✅ <b>Ссылка отправлена клиенту</b>\n\n"
        f"Запись №{booking_id}, {_slot(booking)}\n"
        f"Клиент: {_client(booking)}\n"
        f"Канал: {channels.label(channel)}",
    )
    logger.info("Join link delivered for booking %s via %s", booking_id, channel)


# ------------------------------------------------------------ admin events
async def _deliver_admin_events(bot: Bot) -> None:
    if not config.ADMIN_IDS:
        return
    for event in db.admin_events_due(config.DB_PATH):
        delivered, last_error = await channels.send_admin_texts(bot, event["text"])
        if delivered:
            db.admin_event_sent(config.DB_PATH, int(event["id"]))
        else:
            logger.warning("Admin event %s delivery failed: %s", event["id"], last_error)
            db.admin_event_failed(
                config.DB_PATH, int(event["id"]), int(event["attempts"]), last_error
            )


# -------------------------------------------------------------------- scan
async def _scan(bot: Bot, t_session, c_session) -> None:
    now = config.now_local()
    now_ts = int(time.time())
    today = now.date()
    bookings = db.active_bookings_between(
        config.DB_PATH, today.isoformat(), (today + timedelta(days=1)).isoformat()
    )

    # 1. Recover rows stuck in 'creating' after a crash.
    stale_before = (now - timedelta(minutes=STALE_CLAIM_MINUTES)).isoformat(timespec="seconds")
    for booking in db.stale_meeting_claims(config.DB_PATH, stale_before):
        db.set_meeting_state(config.DB_PATH, int(booking["id"]), "ambiguous", "stale claim")
        _notify(
            booking,
            "meeting_ambiguous",
            "⚠️ <b>Телемост: прерванное создание встречи</b>\n\n"
            f"Запись №{booking['id']}, {_slot(booking)}\n"
            f"Клиент: {_client(booking)}\n\n"
            "Процесс прервался во время запроса. Встреча могла быть создана — "
            "автоповтор отключён. Проверьте Телемост вручную.",
        )

    # 1b. Queue 24-hour reminders for bookings starting in ~24 hours.
    reminder_from = (now + timedelta(hours=23)).isoformat(timespec="seconds")
    reminder_to = (now + timedelta(hours=25)).isoformat(timespec="seconds")
    for booking in db.due_reminders(config.DB_PATH, reminder_from, reminder_to):
        user_id = booking.get("channel_user_id") or booking.get("tg_id")
        if not user_id:
            continue
        reminder_text = (
            "Напоминаю: завтра, "
            + _slot(booking)
            + ", состоится консультация.\n"
            "Ссылка на видеовстречу придёт сюда за 15 минут до начала.\n"
            "Если планы изменились, отмените или перенесите запись через «Мои записи»."
        )
        if booking.get("payment_state") == "awaiting_prepay" and booking.get(
            "payment_prepay_amount"
        ):
            reminder_text += (
                f"\n💳 Предоплата {booking['payment_prepay_amount']} ₽ ещё не "
                "подтверждена — пришлите скриншот оплаты в боте."
            )
        db.queue_channel_message(
            config.DB_PATH,
            booking.get("channel") or "telegram",
            str(user_id),
            reminder_text,
        )
        db.mark_reminder24_sent(config.DB_PATH, int(booking["id"]))

    # 1c. Notify waitlisted clients whose slot has freed up.
    for waiter in db.waitlist_due(config.DB_PATH, now.isoformat(timespec="seconds")):
        db.queue_channel_message(
            config.DB_PATH,
            waiter["channel"],
            str(waiter["user_id"]),
            "🔔 Освободилось время: "
            + _slot(waiter)
            + ".\n"
            "Чтобы занять этот слот, откройте бота и нажмите «Записаться» — "
            "время может быстро уйти.",
        )
        db.mark_waitlist_notified(config.DB_PATH, int(waiter["id"]))

    configured = telemost.is_configured()

    # 1d. Cancel Telemost meetings left behind by cancelled bookings.
    if configured:
        for booking in db.bookings_to_cancel_meetings(config.DB_PATH, limit=20):
            try:
                cancelled = await telemost.cancel_conference(
                    t_session, str(booking["meeting_id"])
                )
            except Exception:  # noqa: BLE001 - best-effort, warn once below
                cancelled = False
            if cancelled:
                db.mark_meeting_cancelled(config.DB_PATH, int(booking["id"]))
            else:
                _warn_once(
                    f"telemost_cancel_fail:{booking['id']}",
                    "⚠️ <b>Телемост: не удалось отменить встречу</b>\n\n"
                    f"Запись №{booking['id']}, {_slot(booking)}\n"
                    f"Клиент: {_client(booking)}\n\n"
                    "Встреча отменённой записи могла остаться в Телемост. "
                    "Отмените её вручную.",
                    booking_id=int(booking["id"]),
                )

    for booking in bookings:
        if booking.get("payment_state") in ("awaiting_prepay", "prepay_submitted"):
            continue
        start = _start(booking)
        if start is None:
            continue
        lead_at = start - timedelta(minutes=config.MEETING_LEAD_MINUTES)
        state = booking.get("meeting_state") or ""

        # A meeting already exists: deliver the link even if the start time has come.
        if state == "created":
            continue  # handled by meetings_to_notify

        if state == "ambiguous":
            _renotify_ambiguous(booking, now)
            continue

        if state in TERMINAL_STATES or state == "failed_final":
            continue

        if now < lead_at:
            continue

        if now >= start:
            # Missed the consultation itself: never create a link after it began.
            if state != "late":
                db.set_meeting_state(config.DB_PATH, int(booking["id"]), "late", "started")
                _notify(
                    booking,
                    "meeting_late",
                    "⚠️ <b>Пропущено время подготовки встречи</b>\n\n"
                    f"Запись №{booking['id']}, {_slot(booking)}\n"
                    f"Клиент: {_client(booking)}\n\n"
                    "Консультация уже началась, ссылка автоматически не "
                    "создавалась. Свяжитесь с клиентом.",
                )
            continue

        if not configured:
            _warn_once(
                f"no_token:{booking['id']}",
                "⚠️ <b>Телемост не настроен</b>\n\n"
                f"Запись №{booking['id']}, {_slot(booking)}\n"
                f"Клиент: {_client(booking)}\n\n"
                "Не задан TELEMOST_OAUTH_TOKEN, встреча не создана. Добавьте "
                "токен — система подхватит запись при следующей проверке.",
                booking_id=int(booking["id"]),
            )
            continue

        if state == "creating":
            continue  # fresh claim, another worker or this very cycle

        if state == "failed":
            next_at = int(booking.get("meeting_next_attempt_at") or 0)
            if next_at > now_ts:
                continue
            if int(booking.get("meeting_attempts") or 0) >= config.MEETING_MAX_ATTEMPTS:
                db.set_meeting_state(config.DB_PATH, int(booking["id"]), "failed_final", "attempts")
                _notify(
                    booking,
                    "meeting_failed",
                    "❌ <b>Телемост: исчерпаны попытки</b>\n\n"
                    f"Запись №{booking['id']}, {_slot(booking)}\n"
                    f"Клиент: {_client(booking)}\n\n"
                    "Создайте встречу и отправьте ссылку клиенту вручную.",
                )
                continue

        await _create_meeting(t_session, booking)

    # 2. Deliver links for meetings that exist.
    for booking in db.meetings_to_notify(config.DB_PATH, now_ts=now_ts):
        if booking.get("payment_state") not in ("awaiting_prepay", "prepay_submitted"):
            await _deliver_link(bot, c_session, booking)


async def run(bot: Bot) -> None:
    """Scheduler loop. Never raises; state is always recoverable from the DB."""
    if not config.ADMIN_IDS:
        logger.warning("Scheduler: ADMIN_ID is empty, admin notifications are disabled")
    if not telemost.is_configured():
        logger.warning(
            "Scheduler: TELEMOST_OAUTH_TOKEN is not set; meetings cannot be created yet"
        )

    async with telemost.session() as t_session, channels.max_session() as c_session:
        while True:
            try:
                await _scan(bot, t_session, c_session)
                db.set_meta(config.DB_PATH, "hb_scheduler", int(time.time()))
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("Scheduler cycle failed")
            try:
                await _deliver_admin_events(bot)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("Admin event delivery failed")
            await asyncio.sleep(config.SCHEDULER_POLL_SECONDS)
