"""Pure slot calculation logic."""

from datetime import date as date_cls
from datetime import datetime

from bot import config, db

_WEEKDAYS = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")


def _parse_time(value: str) -> int:
    """Convert an ``HH:MM`` string to minutes since midnight."""
    try:
        hours_text, minutes_text = value.split(":")
        hours = int(hours_text)
        minutes = int(minutes_text)
    except (AttributeError, ValueError) as exc:
        raise ValueError(f"Invalid time: {value!r}") from exc

    if not 0 <= hours < 24 or not 0 <= minutes < 60:
        raise ValueError(f"Invalid time: {value!r}")

    return hours * 60 + minutes


def _format_time(minutes: int) -> str:
    hours, remainder = divmod(minutes, 60)
    return f"{hours:02d}:{remainder:02d}"


def generate_possible_times(
    start: str,
    end: str,
    slot_minutes: int,
) -> list[str]:
    """Generate slot start times fitting completely inside the range."""
    if slot_minutes <= 0:
        raise ValueError("slot_minutes must be positive")

    start_minutes = _parse_time(start)
    end_minutes = _parse_time(end)

    times: list[str] = []
    current = start_minutes
    while current + slot_minutes <= end_minutes:
        times.append(_format_time(current))
        current += slot_minutes

    return times


def available_times(windows, bookings, date, now, step, lead, fmt=None):
    """Use a fixed start grid but reserve the entire half-open interval."""
    from bot.ics import FORMAT_DURATIONS

    days = (date_cls.fromisoformat(date) - now.date()).days
    if days < 0:
        return []
    earliest = now.hour * 60 + now.minute + lead - days * 1440
    duration = FORMAT_DURATIONS.get(fmt, step)
    busy = []
    for booking in bookings:
        start = _parse_time(booking["time"])
        busy.append((start, start + FORMAT_DURATIONS.get(booking["format"], step)))
    free = set()
    for start, end in windows:
        for slot in generate_possible_times(start, end, step):
            minute = _parse_time(slot)
            if minute <= earliest or minute + duration > _parse_time(end):
                continue
            if not any(a < minute + duration and minute < b for a, b in busy):
                free.add(slot)
    return sorted(free)


def get_free_slots(path: str, date: str, now: datetime | None = None, *, fmt=None) -> list[str]:
    return available_times(
        db.get_availability(path, date), db.get_bookings_for_date(path, date),
        date, now or config.now_local(), config.SLOT_MINUTES, config.MIN_LEAD_MINUTES, fmt,
    )


def is_slot_free(path: str, date: str, time: str, fmt=None) -> bool:
    return time in get_free_slots(path, date, fmt=fmt)


def format_date_label(iso_date: str) -> str:
    """Format an ISO date for display, e.g. ``2026-10-21`` -> ``Ср 21.10``."""
    parsed = datetime.strptime(iso_date, "%Y-%m-%d").date()
    return f"{_WEEKDAYS[parsed.weekday()]} {parsed.strftime('%d.%m')}"


def upcoming_dates(days_ahead: int) -> list[str]:
    """Return ISO dates starting from today (site time zone)."""
    today = config.now_local().date()
    return [
        date_cls.fromordinal(today.toordinal() + offset).isoformat()
        for offset in range(days_ahead)
    ]
