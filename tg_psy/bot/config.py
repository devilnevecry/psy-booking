"""Application configuration loaded from environment variables."""

import os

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
OUTBOX_POLL_SECONDS: int = 3
