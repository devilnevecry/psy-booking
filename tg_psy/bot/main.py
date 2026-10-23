"""Bot entry point: ``python -m bot.main``."""

import asyncio
import logging
import os
import time

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import ErrorEvent

from bot import config, db, web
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
            for row in await asyncio.to_thread(web.outbox_due, path):
                try:
                    await bot.send_message(
                        row["chat_id"], web.render_notification(row), parse_mode="HTML"
                    )
                    await asyncio.to_thread(web.outbox_ok, path, row["outbox_id"])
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
            await asyncio.to_thread(db.set_meta, path, "hb_work", int(now))
        except Exception:  # noqa: BLE001
            logger.exception("background loop error")
        await asyncio.sleep(config.OUTBOX_POLL_SECONDS)


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    )

    if not config.BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is not set. Fill in the .env file.")
    if not config.ADMIN_IDS:
        raise RuntimeError("ADMIN_ID is not set. Fill in the .env file.")

    lock = acquire_single_instance_lock()  # noqa: F841 - must stay referenced
    db.init_db(config.DB_PATH)
    # Publish the slot grid so the website uses the SAME values as the bot.
    db.set_meta(config.DB_PATH, "slot_minutes", config.SLOT_MINUTES)
    db.set_meta(config.DB_PATH, "days_ahead", config.DAYS_AHEAD)
    db.set_meta(config.DB_PATH, "min_lead_minutes", config.MIN_LEAD_MINUTES)

    bot = Bot(token=config.BOT_TOKEN)
    dispatcher = Dispatcher(storage=MemoryStorage())
    dispatcher.errors.register(error_handler)
    dispatcher.include_router(admin.router)
    dispatcher.include_router(client.router)

    await bot.delete_webhook(drop_pending_updates=True)
    logger.info("Bot started")

    background = asyncio.create_task(background_loop(bot))
    try:
        await dispatcher.start_polling(bot)
    finally:
        background.cancel()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
