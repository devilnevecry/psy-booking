"""iCalendar (.ics) generation for confirmed bookings.

Floating local time (no TZID): the database stores site-local wall-clock
times, and calendar imports interpret floating times in the client's own
time zone — the same convention the booking flow already uses.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

FORMAT_DURATIONS = {"diag": 60, "regular": 60, "extended": 80}
DEFAULT_DURATION_MINUTES = 60

_SUMMARY = "Консультация с психологом (онлайн)"
_DESCRIPTION = (
    "Ссылка на видеовстречу придёт в этот чат за 15 минут до начала. "
    "Оплата — после консультации."
)


def _escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def build_ics(
    *,
    uid: str,
    date: str,
    time: str,
    duration_minutes: int = DEFAULT_DURATION_MINUTES,
    summary: str = _SUMMARY,
    description: str = _DESCRIPTION,
) -> bytes:
    start = datetime.strptime(f"{date} {time}", "%Y-%m-%d %H:%M")
    end = start + timedelta(minutes=int(duration_minutes))
    stamp = lambda dt: dt.strftime("%Y%m%dT%H%M%S")  # noqa: E731
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//psy-booking//EN",
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTART:{stamp(start)}",
        f"DTEND:{stamp(end)}",
        f"SUMMARY:{_escape(summary)}",
        f"DESCRIPTION:{_escape(description)}",
        "LOCATION:Онлайн (видеозвонок)",
        "BEGIN:VALARM",
        "TRIGGER:-PT24H",
        "ACTION:DISPLAY",
        "DESCRIPTION:Завтра консультация с психологом",
        "END:VALARM",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


def build_for_booking(booking: dict[str, Any]) -> bytes:
    duration = FORMAT_DURATIONS.get(str(booking.get("format") or ""), DEFAULT_DURATION_MINUTES)
    uid = f"{booking.get('ref') or booking.get('id')}@psy-booking"
    return build_ics(
        uid=uid,
        date=str(booking["date"]),
        time=str(booking["time"]),
        duration_minutes=duration,
    )
