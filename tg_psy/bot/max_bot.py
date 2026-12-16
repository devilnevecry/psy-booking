"""MAX bot: webhook updates + ``POST /messages``.

Official API (https://dev.max.ru/docs-api):
  * ``POST /subscriptions`` — webhook subscription (production transport);
  * ``POST /messages``       — send a message to a user;
  * ``POST /answers``        — acknowledge an inline-keyboard callback.

MAX explicitly recommends webhooks for production and limits Long Polling.
The public endpoint is ``/api/max_webhook.php``; it validates the
``X-Max-Bot-Api-Secret`` header and drops the update into a private spool
directory. This module watches that directory inside the bot process (the
same process that owns the SQLite database), so events survive restarts and
the PHP side never needs database access.

CLI (after MAX_BOT_TOKEN / MAX_WEBHOOK_URL / MAX_WEBHOOK_SECRET are set)::

    .venv/bin/python -m bot.max_bot subscribe
    .venv/bin/python -m bot.max_bot status
    .venv/bin/python -m bot.max_bot unsubscribe
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sys
import time
from typing import Any

import aiohttp

from bot import channel_flow, channels, config, db, payment, redact

logger = logging.getLogger(__name__)

UPDATE_TYPES = ["message_created", "message_callback", "bot_started"]
BOOK_PAYLOAD_RE = re.compile(r"book_\d{8}_\d{4}(?:_(?:diag|regular|extended))?")


def _find_image_url(obj: Any, _key: str = "") -> str | None:
    """Recursively find an image URL in an update payload (payment screenshots)."""
    if isinstance(obj, dict):
        for key, value in obj.items():
            found = _find_image_url(value, str(key))
            if found:
                return found
        return None
    if isinstance(obj, (list, tuple)):
        for item in obj:
            found = _find_image_url(item, _key)
            if found:
                return found
        return None
    if isinstance(obj, str) and obj.startswith("http"):
        key = _key.lower()
        if "photo" in key or "image" in key:
            return obj
        path = obj.split("?", 1)[0].lower()
        if key == "url" and path.endswith((".jpg", ".jpeg", ".png", ".webp")):
            return obj
    return None
MAX_TEXT_LIMIT = 4000


# --------------------------------------------------------------------- api
async def api(
    session: aiohttp.ClientSession, method: str, path: str, **kwargs: Any
) -> tuple[int, Any]:
    headers = {"Authorization": config.MAX_TOKEN}
    headers.update(kwargs.pop("headers", {}) or {})
    async with session.request(
        method,
        f"{config.MAX_API_BASE}{path}",
        headers=headers,
        timeout=aiohttp.ClientTimeout(total=30),
        **kwargs,
    ) as response:
        raw = await response.text()
        status = response.status
    try:
        payload = json.loads(raw) if raw else {}
    except ValueError:
        payload = {"raw": raw[:200]}
    return status, payload


async def me(session: aiohttp.ClientSession) -> dict[str, Any] | None:
    status, payload = await api(session, "GET", "/me")
    if status != 200:
        logger.error("MAX: token check failed (HTTP %s)", status)
        return None
    return payload if isinstance(payload, dict) else None


# ------------------------------------------------------------------ spool
def _dirs() -> tuple[str, str]:
    incoming = config.MAX_SPOOL_DIR
    failed = os.path.join(os.path.dirname(incoming.rstrip(os.sep)), "failed")
    for path in (incoming, failed):
        os.makedirs(path, mode=0o700, exist_ok=True)
    return incoming, failed


def _seen(event_key: str) -> bool:
    if not event_key:
        return False
    return db.get_meta(config.DB_PATH, f"max_seen:{event_key}") is not None


def _mark_seen(event_key: str) -> None:
    if event_key:
        db.set_meta(config.DB_PATH, f"max_seen:{event_key}", int(time.time()))


SPOOL_MAX_ATTEMPTS = 3


def _spool_failure(db_path: str, incoming: str, failed_dir: str, name: str, exc: BaseException) -> bool:
    """Count one processing failure; move the file to failed/ at the limit.

    Returns True when the file was moved (the caller may continue with the
    next spool file instead of retrying the same poison update forever).
    """
    attempts = db.bump_spool_attempts(db_path, name)
    if attempts < SPOOL_MAX_ATTEMPTS:
        return False
    try:
        os.replace(os.path.join(incoming, name), os.path.join(failed_dir, name))
    except OSError:
        return False
    db.clear_spool_attempts(db_path, name)
    db.add_admin_event(
        db_path,
        "channel_error",
        "⚠️ <b>MAX: обновление перемещено в failed-spool</b>\n\n"
        f"Файл: {redact.redact_text(name)}\n"
        f"Попыток: {attempts}\n"
        f"Причина: {redact.redact_text(exc.__class__.__name__)}",
    )
    return True


async def _handle_payment_photo(
    session: aiohttp.ClientSession, user_id: str, url: str
) -> None:
    image_bytes = b""
    try:
        async with session.get(url) as response:
            if response.status == 200:
                image_bytes = await response.read()
    except Exception as exc:  # noqa: BLE001
        logger.warning("MAX payment photo download failed: %s", exc.__class__.__name__)
    if not image_bytes:
        text = "Не удалось загрузить скриншот. Пришлите скриншот оплаты ещё раз."
    else:
        result = payment.submit_payment_proof(
            config.DB_PATH, "max", user_id, image_bytes
        )
        if result["status"] == "duplicate":
            text = "Этот скриншот уже был получен. Дождитесь подтверждения оплаты администратором."
        elif result["status"] != "ok":
            text = "Сейчас нет записи, ожидающей оплаты. Скриншот можно будет отправить после записи."
        else:
            text = "Скриншот получен, проверяю оплату… Спасибо!"
            db.add_admin_event(
                config.DB_PATH,
                "payment_proof",
                "💳 <b>Скриншот оплаты (MAX)</b>\n\n"
                f"Запись №{result['booking_id']} · этап: {result['stage']} · "
                f"сумма: {result['amount']} ₽ · OCR: {result['ocr_found']}",
                booking_id=int(result["booking_id"]),
            )
    try:
        await channels.send("max", user_id, text[:MAX_TEXT_LIMIT], session=session)
    except channels.ChannelError as exc:
        logger.warning("MAX payment reply failed: %s", exc)


async def process_update(session: aiohttp.ClientSession, update: dict[str, Any]) -> None:
    kind = str(update.get("update_type") or "")
    if kind == "message_created":
        message = update.get("message") or {}
        sender = message.get("sender") or {}
        body = message.get("body") or {}
        user_id = str(sender.get("user_id") or "")
        mid = str(body.get("mid") or "")
        text = (body.get("text") or "").strip()
        if not user_id:
            return
        if _seen(f"msg:{mid}"):
            return
        name = _display_name(sender)
        image_url = _find_image_url(message)
        if image_url:
            await _handle_payment_photo(session, user_id, image_url)
            _mark_seen(f"msg:{mid}")
            return
        if not text and message.get("attachments"):
            try:
                await channels.send(
                    "max",
                    user_id,
                    "Пришлите скриншот оплаты — или выберите время кнопкой ниже.",
                    session=session,
                )
            except channels.ChannelError as exc:
                logger.warning("MAX payment prompt failed: %s", exc)
            _mark_seen(f"msg:{mid}")
            return
        await _run_flow(session, user_id, name, text or "start")
        _mark_seen(f"msg:{mid}")

    elif kind == "message_callback":
        callback = update.get("callback") or {}
        user = callback.get("user") or {}
        user_id = str(user.get("user_id") or "")
        payload = str(callback.get("payload") or "").strip()
        callback_id = str(callback.get("callback_id") or "")
        if not user_id:
            return
        if _seen(f"cb:{callback_id}"):
            return
        await _run_flow(session, user_id, _display_name(user), payload or "start")
        _mark_seen(f"cb:{callback_id}")
        if callback_id:
            try:
                await api(session, "POST", "/answers", params={"callback_id": callback_id}, json={})
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                logger.debug("MAX callback answer failed: %s", exc.__class__.__name__)

    elif kind == "bot_started":
        user = update.get("user") or {}
        user_id = str(user.get("user_id") or "")
        if not user_id:
            return
        # A website deep link may ride along as a start payload in the update.
        match = BOOK_PAYLOAD_RE.search(json.dumps(update, ensure_ascii=False)[:4000])
        action = f"/start {match.group(0)}" if match else "start"
        await _run_flow(session, user_id, _display_name(user), action)


def _display_name(user: dict[str, Any]) -> str | None:
    parts = [user.get("first_name"), user.get("last_name")]
    name = " ".join(str(part).strip() for part in parts if part)
    return name or (str(user.get("name")).strip() if user.get("name") else None)


async def _run_flow(
    session: aiohttp.ClientSession, user_id: str, name: str | None, action: str
) -> None:
    try:
        replies = await asyncio.to_thread(
            channel_flow.handle, config.DB_PATH, "max", user_id, name, action
        )
    except Exception:  # noqa: BLE001 - one bad update must not stop the bot
        logger.exception("MAX flow error for action %r", action[:40])
        return

    for text, buttons in replies:
        try:
            await channels.send(
                "max", user_id, text[:MAX_TEXT_LIMIT], buttons, session=session
            )
        except channels.ChannelError as exc:
            logger.warning("MAX delivery to %s failed: %s", user_id, exc)
            db.add_admin_event(
                config.DB_PATH,
                "channel_error",
                "⚠️ <b>MAX: не удалось отправить сообщение</b>\n\n"
                f"ID в канале: {user_id}\n"
                f"Причина: {channels.plain(redact.redact_text(str(exc)))[:120]}",
            )
            break


async def run() -> None:
    """Watch the webhook spool forever. Disabled without a token."""
    if not config.MAX_TOKEN:
        logger.info("MAX bot disabled: MAX_BOT_TOKEN is not set")
        return

    incoming, failed_dir = _dirs()
    logger.info("MAX bot started (spool %s)", incoming)
    async with channels.max_session() as session:
        if config.MAX_WEBHOOK_URL:
            info = await me(session)
            if info:
                logger.info("MAX bot authorized as %s", info.get("username") or info.get("name"))
        else:
            logger.warning(
                "MAX: MAX_WEBHOOK_URL is not set; webhook is not subscribed. "
                "Run `python -m bot.max_bot subscribe` after configuring it."
            )
        while True:
            try:
                names = sorted(
                    name for name in os.listdir(incoming) if name.endswith(".json")
                )
                for name in names[:50]:
                    path = os.path.join(incoming, name)
                    try:
                        with open(path, "r", encoding="utf-8") as handle:
                            update = json.load(handle)
                        if isinstance(update, dict):
                            await process_update(session, update)
                        os.unlink(path)
                        db.clear_spool_attempts(config.DB_PATH, name)
                    except (OSError, ValueError) as exc:
                        logger.warning("MAX spool file %s is unreadable: %s", name, exc.__class__.__name__)
                        try:
                            os.replace(path, os.path.join(failed_dir, name))
                        except OSError:
                            pass
                    except Exception as exc:  # noqa: BLE001 - keep the watcher alive
                        logger.exception("MAX update processing failed; file kept for retry")
                        if _spool_failure(config.DB_PATH, incoming, failed_dir, name, exc):
                            continue
                        break
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("MAX spool watcher error")
            try:
                await channels.deliver_queued(config.DB_PATH, "max", session=session)
            except Exception:  # noqa: BLE001 - queue drain must not kill the watcher
                logger.exception("MAX outbound queue drain failed")
            try:
                db.set_meta(config.DB_PATH, "hb_max", int(time.time()))
            except Exception:  # noqa: BLE001 - heartbeat must not kill the watcher
                pass
            await asyncio.sleep(config.MAX_SPOOL_POLL_SECONDS)


# -------------------------------------------------------------------- cli
USAGE = "usage: python -m bot.max_bot [subscribe|unsubscribe|status]"


async def cli(command: str) -> int:
    if not config.MAX_TOKEN:
        print("MAX_BOT_TOKEN is not set")
        return 2
    async with channels.max_session() as session:
        if command == "status":
            status, payload = await api(session, "GET", "/subscriptions")
            print(f"HTTP {status}")
            print(json.dumps(payload, ensure_ascii=False, indent=2)[:4000])
            info = await me(session)
            if info:
                print("bot:", info.get("username") or info.get("name"))
            return 0 if status == 200 else 1

        if not (config.MAX_WEBHOOK_URL and config.MAX_WEBHOOK_SECRET):
            print("MAX_WEBHOOK_URL and MAX_WEBHOOK_SECRET are required")
            return 2
        if not config.MAX_WEBHOOK_URL.startswith("https://"):
            print("MAX_WEBHOOK_URL must start with https://")
            return 2

        if command == "subscribe":
            status, payload = await api(
                session,
                "POST",
                "/subscriptions",
                json={
                    "url": config.MAX_WEBHOOK_URL,
                    "update_types": UPDATE_TYPES,
                    "secret": config.MAX_WEBHOOK_SECRET,
                },
            )
        elif command == "unsubscribe":
            status, payload = await api(
                session, "DELETE", "/subscriptions", params={"url": config.MAX_WEBHOOK_URL}
            )
        else:
            print(USAGE)
            return 2
        print(f"HTTP {status}")
        print(json.dumps(payload, ensure_ascii=False)[:2000])
        return 0 if status == 200 and payload.get("success", True) else 1


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-8s | %(message)s")
    redact.install_redaction()
    args = argv if argv is not None else sys.argv[1:]
    command = args[0] if args else "run"
    if command == "run":
        asyncio.run(run())
        return 0
    return asyncio.run(cli(command))


if __name__ == "__main__":
    raise SystemExit(main())
