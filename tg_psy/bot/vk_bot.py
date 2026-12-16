"""VK community bot: Long Poll API + messages.send.

Official API used:
  * ``groups.getLongPollServer``  (https://dev.vk.com/ru/method/groups.getLongPollServer)
  * Long Poll ``a_check``          (https://dev.vk.com/ru/api/bots-long-poll/getting-started)
  * ``messages.send``              (https://dev.vk.com/ru/method/messages.send)

Requirements on the owner's side: a community access token with the
"messages" scope, "Сообщения сообщества" enabled and Long Poll API enabled.
Without a token the bot task simply does not start.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

import aiohttp

from bot import channel_flow, channels, config, db, payment

logger = logging.getLogger(__name__)

LONG_POLL_WAIT = 25


class VkError(Exception):
    pass


async def _call(session: aiohttp.ClientSession, method: str, **params: Any) -> Any:
    params.update({"access_token": config.VK_TOKEN, "v": config.VK_API_VERSION})
    try:
        async with session.post(
            f"{config.VK_API_BASE}/{method}", data=params,
            timeout=aiohttp.ClientTimeout(total=30),
        ) as response:
            payload = await response.json(content_type=None)
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        raise VkError(f"{method}: {exc.__class__.__name__}") from exc
    if not isinstance(payload, dict):
        raise VkError(f"{method}: unexpected response")
    if payload.get("error"):
        error = payload["error"]
        raise VkError(f"{method} {error.get('error_code')}: {str(error.get('error_msg'))[:80]}")
    return payload.get("response")


async def get_long_poll_server(session: aiohttp.ClientSession) -> dict[str, Any]:
    response = await _call(session, "groups.getLongPollServer", group_id=config.VK_GROUP_ID)
    if not isinstance(response, dict) or not response.get("server"):
        raise VkError("groups.getLongPollServer: no server in response")
    return response


async def poll(
    session: aiohttp.ClientSession, server: dict[str, Any]
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    params = {
        "act": "a_check",
        "key": server["key"],
        "ts": server["ts"],
        "wait": LONG_POLL_WAIT,
    }
    try:
        async with session.get(
            server["server"], params=params,
            timeout=aiohttp.ClientTimeout(total=LONG_POLL_WAIT + 15),
        ) as response:
            payload = await response.json(content_type=None)
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        raise VkError(f"long poll: {exc.__class__.__name__}") from exc

    if not isinstance(payload, dict):
        raise VkError("long poll: unexpected response")
    if payload.get("failed"):
        # 1: history lost, 2: key expired, 3: info lost → re-request the server
        raise VkError(f"long poll failed={payload.get('failed')}")

    server["ts"] = payload.get("ts", server.get("ts"))
    return list(payload.get("updates") or []), server


def _payload_of(raw: Any) -> str:
    """VK callback payload is a JSON string; accept plain strings too."""
    if isinstance(raw, dict):
        return str(raw.get("a") or raw.get("action") or "")
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except ValueError:
            return raw
        if isinstance(parsed, dict):
            return str(parsed.get("a") or parsed.get("action") or "")
        return str(parsed)
    return ""


def _photo_url(attachments: Any) -> str | None:
    if not isinstance(attachments, list):
        return None
    for attachment in attachments:
        if not isinstance(attachment, dict) or attachment.get("type") != "photo":
            continue
        sizes = (attachment.get("photo") or {}).get("sizes") or []
        if sizes and isinstance(sizes[-1], dict):
            url = str(sizes[-1].get("url") or "")
            if url.startswith("http"):
                return url
    return None


async def _handle_payment_photo(
    session: aiohttp.ClientSession, peer_id: str, user_id: str, url: str
) -> None:
    image_bytes = b""
    try:
        async with session.get(url) as response:
            if response.status == 200:
                image_bytes = await response.read()
    except Exception as exc:  # noqa: BLE001
        logger.warning("VK payment photo download failed: %s", exc.__class__.__name__)
    if not image_bytes:
        text = "Не удалось загрузить скриншот. Пришлите скриншот оплаты ещё раз."
    else:
        result = payment.submit_payment_proof(
            config.DB_PATH, "vk", user_id, image_bytes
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
                "💳 <b>Скриншот оплаты (VK)</b>\n\n"
                f"Запись №{result['booking_id']} · этап: {result['stage']} · "
                f"сумма: {result['amount']} ₽ · OCR: {result['ocr_found']}",
                booking_id=int(result["booking_id"]),
            )
    try:
        await channels.send("vk", peer_id, text, session=session)
    except channels.ChannelError as exc:
        logger.warning("VK payment reply failed: %s", exc)


async def handle_update(session: aiohttp.ClientSession, update: dict[str, Any]) -> None:
    kind = update.get("type")
    obj = update.get("object") or {}

    if kind == "message_new":
        message = obj.get("message") or {}
        peer_id = str(message.get("peer_id") or message.get("from_id") or "")
        user_id = str(message.get("from_id") or peer_id)
        text = (message.get("text") or "").strip()
        if not peer_id:
            return
        photo_url = _photo_url(message.get("attachments") or [])
        if photo_url:
            await _handle_payment_photo(session, peer_id, user_id, photo_url)
            return
        await _respond(session, "vk", peer_id, user_id, text or "start", "")

    elif kind == "message_event":
        peer_id = str(obj.get("peer_id") or "")
        user_id = str(obj.get("user_id") or peer_id)
        action = _payload_of(obj.get("payload"))
        event_id = str(obj.get("event_id") or "")
        if not peer_id:
            return
        await _respond(session, "vk", peer_id, user_id, action, event_id)


async def _respond(
    session: aiohttp.ClientSession,
    channel: str,
    peer_id: str,
    user_id: str,
    action: str,
    event_id: str,
) -> None:
    try:
        replies = await asyncio.to_thread(
            channel_flow.handle, config.DB_PATH, channel, user_id, None, action
        )
    except Exception:  # noqa: BLE001 - one bad update must not stop polling
        logger.exception("VK flow error for action %r", action[:40])
        return

    for text, buttons in replies:
        try:
            await channels.send(channel, peer_id, text, buttons, session=session)
        except channels.ChannelError as exc:
            logger.warning("VK delivery failed: %s", exc)

    if event_id:
        try:
            await _call(
                session,
                "messages.sendMessageEventAnswer",
                event_id=event_id,
                user_id=user_id,
                peer_id=peer_id,
            )
        except VkError as exc:
            logger.debug("VK event answer failed: %s", exc)


async def run() -> None:
    """Poll forever. Restarts the Long Poll key automatically."""
    if not (config.VK_TOKEN and config.VK_GROUP_ID):
        logger.info("VK bot disabled: VK_GROUP_TOKEN / VK_GROUP_ID are not set")
        return

    logger.info("VK bot started (group %s)", config.VK_GROUP_ID)
    async with aiohttp.ClientSession() as session:
        server: dict[str, Any] | None = None
        while True:
            try:
                if server is None:
                    server = await get_long_poll_server(session)
                updates, server = await poll(session, server)
                for update in updates:
                    await handle_update(session, update)
                await channels.deliver_queued(config.DB_PATH, "vk", session=session)
                try:
                    db.set_meta(config.DB_PATH, "hb_vk", int(time.time()))
                except Exception:  # noqa: BLE001 - heartbeat must not kill polling
                    pass
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - keep the bot alive
                logger.warning("VK bot error: %s", exc)
                server = None
                await asyncio.sleep(5)
