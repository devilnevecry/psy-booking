"""Application configuration loaded from environment variables."""

import os
from datetime import datetime
from zoneinfo import ZoneInfo

from dotenv import load_dotenv


load_dotenv()


def _get_int(name: str, default: int) -> int:
    """Read an integer environment variable with a fallback value."""
    raw_value = os.getenv(name)
    if raw_value is None or not raw_value.strip():
        return default
    try:
        return int(raw_value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc


BOT_TOKEN: str = os.getenv("BOT_TOKEN", "").strip()

CONSENT_VERSION: str = "consent-2026-12-18"


def _get_int_list(name: str, default: tuple[int, ...] = ()) -> tuple[int, ...]:
    """Read a comma-separated list of integer IDs from an environment variable."""
    raw_value = os.getenv(name)
    if raw_value is None or not raw_value.strip():
        return default
    parts = [part.strip() for part in raw_value.split(",")]
    if any(not part for part in parts):
        raise ValueError(f"{name} must be a comma-separated list of integers")
    try:
        values = tuple(dict.fromkeys(int(part) for part in parts))
    except ValueError as exc:
        raise ValueError(f"{name} must be a comma-separated list of integers") from exc
    if any(value <= 0 for value in values):
        raise ValueError(f"{name} IDs must be positive integers")
    return values


ADMIN_IDS: tuple[int, ...] = _get_int_list("ADMIN_ID", ())
# Backward-compatible alias for any external code expecting one admin ID.
ADMIN_ID: int = ADMIN_IDS[0] if ADMIN_IDS else 0

DB_PATH: str = os.getenv("DB_PATH", "bookings.db").strip() or "bookings.db"
SLOT_MINUTES: int = 60
DAYS_AHEAD: int = 14
WORK_START: str = "10:00"
WORK_END: str = "19:00"

# --- website integration -------------------------------------------------
MIN_LEAD_MINUTES: int = _get_int("MIN_LEAD_MINUTES", 0)   # no booking closer than this to the slot start
WEB_RETENTION_DAYS: int = _get_int("WEB_RETENTION_DAYS", 30)  # website clients' personal fields are erased after this
BOT_RETENTION_DAYS: int = _get_int("BOT_RETENTION_DAYS", 30)  # Telegram clients' data retention
OUTBOX_POLL_SECONDS: int = 3

# --- time zone ------------------------------------------------------------
SITE_TZ: str = os.getenv("SITE_TZ", "Europe/Moscow").strip() or "Europe/Moscow"


def now_local() -> datetime:
    """Current time in the site's time zone, without tzinfo (DB stores local time)."""
    return datetime.now(ZoneInfo(SITE_TZ)).replace(tzinfo=None)


# --- public bot links (shown on the website) -------------------------------
TELEGRAM_BOT_URL: str = (
    os.getenv("TELEGRAM_BOT_URL", "https://t.me/juliaturbasovabot").strip()
    or "https://t.me/juliaturbasovabot"
)
VK_BOT_URL: str = os.getenv("VK_BOT_URL", "").strip()
MAX_BOT_URL: str = os.getenv("MAX_BOT_URL", "").strip()

# --- VK bot ---------------------------------------------------------------
VK_TOKEN: str = os.getenv("VK_GROUP_TOKEN", "").strip()
VK_GROUP_ID: str = os.getenv("VK_GROUP_ID", "").strip()
VK_API_VERSION: str = os.getenv("VK_API_VERSION", "5.199").strip() or "5.199"
VK_API_BASE: str = "https://api.vk.com/method"

# --- MAX bot --------------------------------------------------------------
MAX_TOKEN: str = os.getenv("MAX_BOT_TOKEN", "").strip()
MAX_API_BASE: str = os.getenv("MAX_API_BASE", "https://platform-api2.max.ru").strip().rstrip("/")
MAX_CA_BUNDLE: str = os.getenv("MAX_CA_BUNDLE", "").strip()   # optional extra CA for Russian TLS roots
MAX_WEBHOOK_URL: str = os.getenv("MAX_WEBHOOK_URL", "").strip()
MAX_WEBHOOK_SECRET: str = os.getenv("MAX_WEBHOOK_SECRET", "").strip()
MAX_SPOOL_DIR: str = os.getenv("MAX_SPOOL_DIR", "").strip() or os.path.join(
    os.path.dirname(os.path.abspath(DB_PATH)), "spool", "max", "incoming"
)
MAX_SPOOL_POLL_SECONDS: int = _get_int("MAX_SPOOL_POLL_SECONDS", 1)

# --- Yandex Telemost ------------------------------------------------------
TELEMOST_OAUTH_TOKEN: str = os.getenv("TELEMOST_OAUTH_TOKEN", "").strip()
TELEMOST_API_BASE: str = (
    os.getenv("TELEMOST_API_BASE", "https://cloud-api.yandex.net/v1/telemost-api").strip().rstrip("/")
)
TELEMOST_WAITING_ROOM: str = os.getenv("TELEMOST_WAITING_ROOM", "PUBLIC").strip().upper() or "PUBLIC"
TELEMOST_TIMEOUT_SECONDS: int = _get_int("TELEMOST_TIMEOUT_SECONDS", 20)
MEETING_LEAD_MINUTES: int = _get_int("MEETING_LEAD_MINUTES", 15)
MEETING_MAX_ATTEMPTS: int = _get_int("MEETING_MAX_ATTEMPTS", 3)
SCHEDULER_POLL_SECONDS: int = _get_int("SCHEDULER_POLL_SECONDS", 30)

# --- Prepayment (50% upfront, screenshot proof, manual admin approval) ----- #
PAYMENT_DETAILS: str = os.getenv("PAYMENT_DETAILS", "").strip()
PAYMENT_RECIPIENT_NAME: str = os.getenv("PAYMENT_RECIPIENT_NAME", "").strip()
