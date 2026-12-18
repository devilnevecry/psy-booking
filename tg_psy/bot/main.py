"""Bot entry point: ``python -m bot.main``."""

import asyncio
import logging
import os
import time

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import ErrorEvent

from bot import channels, config, db, max_bot, privacy, redact, scheduler, vk_bot, web
from bot.handlers import admin, client

logger = logging.getLogger(__name__)

TELEGRAM_CHECK_SECONDS = 45     # how often we confirm Telegram is reachable (health heartbeat)
TELEGRAM_RECHECK_SECONDS = 10   # re-check sooner after a failure so recovery shows up quickly


async def error_handler(event: ErrorEvent) -> None:
    """Log any unhandled exception without stopping the polling loop."""
    exception = event.exception
    logger.error(
        "Unhandled exception while processing update %s",
        event.update.update_id,
        exc_info=(type(exception), exception, exception.__traceback__),
    )


def acquire_single_instance_lock():
    """Refuse to run twice (two pollers on one token = Telegram 409 conflicts)."""
    try:
        import fcntl
    except ImportError:  # Windows: no flock; rely on the process supervisor
        return object()
    lock = open(os.path.join(os.path.dirname(os.path.abspath(config.DB_PATH)), "bot.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise SystemExit("Another bot instance is already running (bot.lock is held).")
    lock.write(str(os.getpid()))
    lock.flush()
    return lock  # keep the reference: the lock lives as long as the file stays open


async def release_holds():
    while True:
        await asyncio.to_thread(db.expire_holds, config.DB_PATH)
        await asyncio.sleep(2)


async def background_loop(bot: Bot) -> None:
    """Deliver website-booking notifications, refresh heartbeats, apply retention.

    Never raises: any error is logged and the loop continues.
    """
    path = config.DB_PATH
    last_purge = 0.0
    last_telegram_check = 0.0
    telegram_wait = TELEGRAM_CHECK_SECONDS
    while True:
        try:
            await channels.deliver_queued(path, "telegram", telegram_bot=bot)
            for row in await asyncio.to_thread(web.outbox_due, path):
                try:
                    message_id = await channels.send(
                        "telegram",
                        str(row["chat_id"]),
                        web.render_notification(row),
                        telegram_bot=bot,
                    )
                    await asyncio.to_thread(web.outbox_ok, path, row["outbox_id"])
                    await asyncio.to_thread(
                        db.record_telegram_message,
                        path,
                        row["id"],
                        row["chat_id"],
                        int(message_id or 0),
                        "web_booking",
                    )
                    logger.info("Website booking %s: notification delivered", row["id"])
                except Exception as exc:  # noqa: BLE001 - retry later with backoff
                    await asyncio.to_thread(
                        web.outbox_fail, path, row["outbox_id"], row["attempts"], str(exc)
                    )
                    logger.warning(
                        "Website booking %s: notification failed (attempt %s): %s",
                        row["id"], row["attempts"] + 1, exc,
                    )

            now = time.time()
            if now - last_telegram_check > telegram_wait:
                last_telegram_check = now
                try:
                    await bot.get_me()
                    await asyncio.to_thread(db.set_meta, path, "hb_telegram", int(now))
                    telegram_wait = TELEGRAM_CHECK_SECONDS
                except Exception as exc:  # noqa: BLE001 - Telegram unreachable: visible via /api/health
                    telegram_wait = TELEGRAM_RECHECK_SECONDS
                    logger.warning("Telegram API check failed: %s", exc)
            if now - last_purge > 3600:
                last_purge = now
                erased = await asyncio.to_thread(
                    web.purge_web_pii, path, config.WEB_RETENTION_DAYS
                )
                if erased:
                    logger.info("Retention: personal data erased in %d website booking(s)", erased)
                bot_erased = await asyncio.to_thread(
                    privacy.purge_telegram_pii, path, config.BOT_RETENTION_DAYS
                )
                if bot_erased["bookings"] or bot_erased["users"]:
                    logger.info(
                        "Retention: anonymised %d Telegram booking(s), deleted %d user profile(s)",
                        bot_erased["bookings"],
                        bot_erased["users"],
                    )
                seen_pruned = await asyncio.to_thread(privacy.prune_max_seen, path)
                if seen_pruned:
                    logger.info("MAX dedup markers pruned: %d", seen_pruned)
                cleaned = await privacy.cleanup_due_messages(
                    bot, path, config.BOT_RETENTION_DAYS
                )
                if any(cleaned.values()):
                    logger.info(
                        "Notification cleanup: deleted=%d replaced=%d failed=%d",
                        cleaned["deleted"],
                        cleaned["replaced"],
                        cleaned["failed"],
                    )
            await asyncio.to_thread(db.set_meta, path, "hb_work", int(now))
        except Exception:  # noqa: BLE001
            logger.exception("background loop error")
        await asyncio.sleep(config.OUTBOX_POLL_SECONDS)


async def clear_webhook(bot: Bot, attempts: int = 6) -> None:
    """Best-effort webhook removal before Long Polling starts.

    The hosting network sometimes times out on the first Telegram calls right
    after a restart. Polling works even without this call, so after a few
    retries we log a warning and continue instead of crashing the process.
    """
    for attempt in range(1, attempts + 1):
        try:
            await bot.delete_webhook(drop_pending_updates=True)
            return
        except Exception as exc:  # noqa: BLE001 - start polling anyway
            logger.warning(
                "delete_webhook failed (attempt %s/%s): %s", attempt, attempts, exc
            )
            if attempt < attempts:
                await asyncio.sleep(min(5 * attempt, 20))
    logger.warning("Continuing without delete_webhook; polling may report conflicts")


async def supervise(name: str, factory) -> None:
    """Run a background service; restart it after an unexpected crash.

    A normal return means the service is disabled (e.g. no VK/MAX token), so it
    is not restarted — that would only spam the log every 10 seconds.
    """
    while True:
        try:
            await factory()
            return
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - one channel must not stop the others
            logger.exception("%s crashed; restarting in 10 s", name)
        await asyncio.sleep(10)


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    )
    redact.install_redaction()

    if not config.BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is not set. Fill in the .env file.")
    if not config.ADMIN_IDS:
        raise RuntimeError("ADMIN_ID is not set. Fill in the .env file.")

    lock = acquire_single_instance_lock()  # noqa: F841 - must stay referenced
    db.init_db(config.DB_PATH)
    db.expire_holds(config.DB_PATH)
    # Publish the slot grid so the website uses the SAME values as the bot.
    db.set_meta(config.DB_PATH, "slot_minutes", config.SLOT_MINUTES)
    db.set_meta(config.DB_PATH, "days_ahead", config.DAYS_AHEAD)
    db.set_meta(config.DB_PATH, "min_lead_minutes", config.MIN_LEAD_MINUTES)

    bot = Bot(token=config.BOT_TOKEN)
    dispatcher = Dispatcher(storage=MemoryStorage())
    dispatcher.errors.register(error_handler)
    dispatcher.include_router(admin.router)
    dispatcher.include_router(client.router)

    await clear_webhook(bot)
    logger.info("Bot started")

    background = asyncio.create_task(background_loop(bot))
    services = [
        asyncio.create_task(supervise("holds", release_holds)),
        asyncio.create_task(supervise("scheduler", lambda: scheduler.run(bot))),
        asyncio.create_task(supervise("vk_bot", vk_bot.run)),
        asyncio.create_task(supervise("max_bot", max_bot.run)),
    ]
    try:
        await dispatcher.start_polling(bot)
    finally:
        background.cancel()
        for service in services:
            service.cancel()
        await asyncio.gather(background, *services, return_exceptions=True)
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
