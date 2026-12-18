"""HTTP smoke checks for the PHP endpoints against a seeded temp database.

Run with the PHP built-in server up (see .github/workflows/ci.yml):
    APP_ENV_FILE=/tmp/psy.env php -S 127.0.0.1:8765 -t site &
    python3 tests/php_smoke.py

Asserts: health shape (and strict=503 without a running bot), bot links
exposure rules, and availability content for a seeded window with one
booked slot. No personal data is expected in any response.
"""

import json
import os
import re
import sys
import urllib.error
import urllib.request

BASE = os.environ.get("BASE_URL", "http://127.0.0.1:8765").rstrip("/")


def get(path: str) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(BASE + path, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def post(path: str, payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload or {}).encode("utf-8")
    req = urllib.request.Request(
        BASE + path, data=data, method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read().decode("utf-8")
            return resp.status, json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(body) if body else {}
        except ValueError:
            return exc.code, {}


def get_text(path: str) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(BASE + path, timeout=10) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", errors="replace")


def main() -> int:
    failures = []

    def check(label, cond, detail=""):
        print(("OK  " if cond else "FAIL") + f" {label} {detail}")
        if not cond:
            failures.append(label)

    status, health = get("/api/health.php")
    check("health 200", status == 200, f"(got {status})")
    check("health db", health.get("db") is True)
    check("health bot keys", set(health.get("bot", {})) >= {"ok", "loop_age_s", "telegram_check_age_s"})
    check("health outbox keys", set(health.get("outbox", {})) >= {"pending", "oldest_age_s"})
    check("health channels keys", set(health.get("channels", {})) >= {"vk_age_s", "max_age_s", "scheduler_age_s", "max_spool_failed"})

    status, strict = get("/api/health.php?strict=1")
    check("health strict 503 without bot", status == 503, f"(got {status})")

    status, links = get("/api/links.php")
    check("links 200", status == 200, f"(got {status})")
    check("links telegram", links.get("telegram") == "https://t.me/example_test_bot", f"(got {links.get('telegram')!r})")
    check("links vk hidden when unset", links.get("vk") == "", f"(got {links.get('vk')!r})")
    check("links max", links.get("max") == "https://max.ru/example_test_bot", f"(got {links.get('max')!r})")

    status, avail = get("/api/availability.php")
    check("availability 200", status == 200, f"(got {status})")
    check("availability tz name", avail.get("tz") == "Europe/Moscow", f"(got {avail.get('tz')!r})")
    check(
        "availability serverTime offset",
        bool(re.search(r"([+-]\d{2}:\d{2}|Z)$", avail.get("serverTime") or "")),
        f"({avail.get('serverTime')!r})",
    )
    seeded = None
    for date, slots in (avail.get("days") or {}).items():
        by_time = {s.get("t"): s.get("free") for s in slots}
        if "10:00" in by_time and "11:00" in by_time:
            seeded = (date, by_time)
            break
        if any(set(s.keys()) != {"t", "free"} for s in slots):
            check(f"availability slot shape on {date}", False, str(slots[:1]))
    check("seeded window present", seeded is not None)
    if seeded:
        date, by_time = seeded
        check("80 minutes cannot overlap 11:00", "10:00" not in avail["extended"].get(date, []))
        check("seeded 10:00 free", by_time.get("10:00") is True, f"({date})")
        check("seeded 11:00 booked", by_time.get("11:00") is False, f"({date})")

    status, _book = post("/api/book.php", {})
    check("book POST returns 410", status == 410, f"(got {status})")

    status, _hook = post("/api/max_webhook.php", {"update_type": "ping"})
    check("max_webhook POST without secret returns 403", status == 403, f"(got {status})")

    status, home = get_text("/")
    check("home 200", status == 200, f"(got {status})")
    check("home canonical present", 'rel="canonical"' in home)
    check("home og-cover image", "og-cover.jpg" in home)
    check("home FAQPage schema", "FAQPage" in home)

    if failures:
        print(f"{len(failures)} smoke check(s) failed")
        return 1
    print("php smoke OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
