"""Secret redaction for logs and stored error strings.

Platform clients already sanitise most of their own errors, but aiogram
exceptions embed the bot token in request URLs, and scheduler errors are
persisted to SQLite and forwarded to the psychologist. Everything that
leaves the process (log records, DB error columns, admin notifications)
must pass through here first.
"""

from __future__ import annotations

import logging
import re

from bot import config

_URL_TOKEN = re.compile(r"https://api\.telegram\.org/bot[^/\s'\"<>]+")
_BOT_TOKEN_SHAPE = re.compile(r"\b\d{6,12}:[A-Za-z0-9_-]{20,}\b")
_QUERY_TOKEN = re.compile(
    r"(?i)\b(access_token|bot_token|oauth_token|token|secret)=([^&\s'\"<>]+)"
)
_AUTH_HEADER = re.compile(r"(?i)\b(Bearer|OAuth)\s+[A-Za-z0-9_\-\.]+")


def secret_values() -> tuple[str, ...]:
    """Configured secrets that must never appear in logs or stored errors."""
    values = (
        config.BOT_TOKEN,
        config.VK_TOKEN,
        config.MAX_TOKEN,
        config.TELEMOST_OAUTH_TOKEN,
        config.MAX_WEBHOOK_SECRET,
    )
    return tuple(v for v in values if v and len(v) >= 8)


def redact_text(value: object) -> str:
    """Return ``value`` as text with every known secret masked."""
    text = value if isinstance(value, str) else str(value)
    for secret in secret_values():
        text = text.replace(secret, "***")
    text = _URL_TOKEN.sub("https://api.telegram.org/bot***", text)
    text = _BOT_TOKEN_SHAPE.sub("***", text)
    text = _QUERY_TOKEN.sub(r"\1=***", text)
    text = _AUTH_HEADER.sub(r"\1 ***", text)
    return text


class RedactFilter(logging.Filter):
    """Logging filter that masks secrets in the message and traceback."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 - never break logging itself
            return True
        record.msg = redact_text(message)
        record.args = ()
        if record.exc_info and record.exc_info[0] is not None:
            try:
                record.exc_text = redact_text(
                    logging.Formatter().formatException(record.exc_info)
                )
            except Exception:  # noqa: BLE001
                pass
        return True


def install_redaction() -> None:
    """Attach the redaction filter to all current root handlers."""
    for handler in logging.getLogger().handlers:
        if not any(isinstance(f, RedactFilter) for f in handler.filters):
            handler.addFilter(RedactFilter())
