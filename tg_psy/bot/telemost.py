"""Yandex Telemost conferences (official API).

Docs:
  * access:     https://yandex.ru/dev/telemost/doc/ru/access
  * create:     https://yandex.ru/dev/telemost/doc/ru/conferences/conference-create
  * read:       https://yandex.ru/dev/telemost/doc/ru/conferences/conference-read

Only the documented endpoint is used:

    POST https://cloud-api.yandex.net/v1/telemost-api/conferences
    Authorization: OAuth <token>

A successful call returns ``id`` and ``join_url``. The API does not document an
idempotency key, therefore a timeout is treated as *ambiguous*: the meeting may
have been created. Such rows are never retried automatically.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any
from urllib.parse import quote

import aiohttp

from bot import config

logger = logging.getLogger(__name__)


class TelemostError(Exception):
    """Any failed call. ``retryable`` tells the scheduler whether to retry."""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__(message)
        self.retryable = retryable


class TelemostAuthError(TelemostError):
    """Token missing / rejected / no permission: retrying will not help."""

    def __init__(self, message: str) -> None:
        super().__init__(message, retryable=False)


class TelemostAmbiguous(TelemostError):
    """The request timed out or the connection dropped: the meeting may exist."""

    def __init__(self, message: str) -> None:
        super().__init__(message, retryable=False)


def is_configured() -> bool:
    return bool(config.TELEMOST_OAUTH_TOKEN)


async def create_conference(
    session: aiohttp.ClientSession,
    *,
    token: str | None = None,
    waiting_room: str | None = None,
    timeout: float | None = None,
) -> dict[str, str]:
    """Create a real meeting and return ``{"id": ..., "join_url": ...}``."""
    token = token if token is not None else config.TELEMOST_OAUTH_TOKEN
    if not token:
        raise TelemostAuthError("TELEMOST_OAUTH_TOKEN is not set")

    level = (waiting_room or config.TELEMOST_WAITING_ROOM or "PUBLIC").upper()
    if level not in {"PUBLIC", "ADMINS", "ORGANIZATION"}:
        level = "PUBLIC"

    url = f"{config.TELEMOST_API_BASE}/conferences"
    payload = {"waiting_room_level": level}
    headers = {
        "Authorization": f"OAuth {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    timeout = timeout or config.TELEMOST_TIMEOUT_SECONDS

    try:
        async with session.post(
            url,
            data=json.dumps(payload),
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=timeout),
        ) as response:
            body = await response.text()
            if response.status in (401, 403):
                raise TelemostAuthError(f"HTTP {response.status}: {_short(body)}")
            if response.status == 429:
                raise TelemostError("HTTP 429: rate limited", retryable=True)
            if response.status >= 500:
                raise TelemostError(f"HTTP {response.status}: {_short(body)}", retryable=True)
            if response.status not in (200, 201):
                raise TelemostError(f"HTTP {response.status}: {_short(body)}", retryable=False)
            try:
                data = json.loads(body)
            except ValueError as exc:
                raise TelemostAmbiguous("invalid JSON in response") from exc
    except asyncio.TimeoutError as exc:
        raise TelemostAmbiguous("request timed out") from exc
    except aiohttp.ClientConnectorError as exc:
        raise TelemostError(f"connection failed: {exc.__class__.__name__}", retryable=True) from exc
    except aiohttp.ClientError as exc:
        raise TelemostAmbiguous(f"connection dropped: {exc.__class__.__name__}") from exc

    meeting_id = str(data.get("id") or "").strip()
    join_url = str(data.get("join_url") or "").strip()
    if not meeting_id or not join_url.startswith("https://"):
        raise TelemostAmbiguous("response has no valid id/join_url")
    return {"id": meeting_id, "join_url": join_url}


async def cancel_conference(
    session: aiohttp.ClientSession,
    conference_id: str,
    *,
    token: str | None = None,
    timeout: float | None = None,
) -> bool:
    """Delete a conference. True when it is gone (404 counts as success).

    Mirrors the request style of :func:`create_conference`. Never raises:
    failures are logged by class/status only (no token, no body dump).
    """
    token = token if token is not None else config.TELEMOST_OAUTH_TOKEN
    if not token:
        logger.warning("telemost cancel skipped: no token")
        return False
    url = f"{config.TELEMOST_API_BASE}/conferences/{quote(str(conference_id), safe='')}"
    headers = {
        "Authorization": f"OAuth {token}",
        "Accept": "application/json",
    }
    timeout = timeout or config.TELEMOST_TIMEOUT_SECONDS
    try:
        async with session.delete(
            url,
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=timeout),
        ) as response:
            if response.status in (200, 204, 404):
                return True
            logger.warning("telemost cancel failed: HTTP %s", response.status)
            return False
    except Exception as exc:  # noqa: BLE001 - cancellation is best-effort
        logger.warning("telemost cancel failed: %s", exc.__class__.__name__)
        return False


def _short(text: str, limit: int = 120) -> str:
    """Trim an API error body; it never contains personal data."""
    return " ".join((text or "").split())[:limit]


def session() -> aiohttp.ClientSession:
    """Shared session factory (aiohttp is already a project dependency)."""
    return aiohttp.ClientSession(raise_for_status=False)
