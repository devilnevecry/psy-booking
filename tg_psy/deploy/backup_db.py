#!/usr/bin/env python3
"""Daily SQLite backup + log rotation for the psy-booking hosting.

- Online backup (sqlite backup API) -> <account>/psy-backups/bookings-YYYY-MM-DD.db
- Removes backups older than 14 days; verifies integrity_check.
- Rotates tg_psy/bot.stdout (copy-truncate: the watchdog keeps the fd open)
  and tg_psy/cron.log (plain rename) over 20 MB, keeping .1/.2/.3 copies.

Run by cron, e.g.:
  30 3 * * * cd ~/www/tg_psy && .venv/bin/python deploy/backup_db.py >> ~/psy-backups/backup.log 2>&1

Prints only short summaries; exits 1 on failure.
"""

from __future__ import annotations

import shutil
import sqlite3
import sys
import time
from datetime import date
from pathlib import Path

BACKUP_RETENTION_DAYS = 14
LOG_LIMIT_BYTES = 20 * 1024 * 1024


def _layout() -> tuple[Path, Path, Path]:
    """Return (db_path, backups_dir, tg_psy_dir) for server and repo layouts."""
    parents = Path(__file__).resolve().parents  # [deploy, tg_psy, www|repo, ...]
    tg_psy = parents[1]
    if len(parents) > 2 and parents[2].name == "www":
        home = parents[2].parent
        return tg_psy / "bookings.db", home / "psy-backups", tg_psy
    return tg_psy / "bookings.db", parents[2] / "psy-backups", tg_psy


def _backup(db_path: Path, backups_dir: Path) -> Path:
    backups_dir.mkdir(parents=True, exist_ok=True)
    dst_path = backups_dir / f"bookings-{date.today().isoformat()}.db"
    src = sqlite3.connect(str(db_path), timeout=10)
    dst = sqlite3.connect(str(dst_path))
    try:
        with dst:
            src.backup(dst)
    finally:
        dst.close()
        src.close()
    return dst_path


def _rotate_backups(backups_dir: Path) -> int:
    removed = 0
    cutoff = time.time() - BACKUP_RETENTION_DAYS * 86400
    for path in backups_dir.glob("bookings-*.db"):
        try:
            if path.is_file() and path.stat().st_mtime < cutoff:
                path.unlink()
                removed += 1
        except OSError:
            pass
    return removed


def _shift_rotated(path: Path) -> None:
    third = path.with_name(path.name + ".3")
    if third.exists():
        third.unlink()
    second = path.with_name(path.name + ".2")
    if second.exists():
        second.rename(third)
    first = path.with_name(path.name + ".1")
    if first.exists():
        first.rename(second)


def _rotate_log(path: Path, *, truncate: bool) -> bool:
    if not path.is_file() or path.stat().st_size <= LOG_LIMIT_BYTES:
        return False
    _shift_rotated(path)
    first = path.with_name(path.name + ".1")
    if truncate:
        shutil.copyfile(path, first)
        with open(path, "r+b") as handle:
            handle.truncate(0)
    else:
        path.rename(first)
    return True


def main() -> int:
    try:
        db_path, backups_dir, tg_psy = _layout()
        if not db_path.is_file():
            print(f"backup_db: db not found: {db_path}")
            return 1
        dst = _backup(db_path, backups_dir)
        conn = sqlite3.connect(str(dst))
        try:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            conn.close()
        if integrity != "ok":
            print(f"backup_db: integrity_check={integrity}")
            return 1
        removed = _rotate_backups(backups_dir)
        print(f"backup ok file={dst.name} size={dst.stat().st_size} removed_old={removed}")
        for name, truncate in (("bot.stdout", True), ("cron.log", False)):
            rotated = _rotate_log(tg_psy / name, truncate=truncate)
            print(f"log {name} rotated={rotated}")
        return 0
    except Exception as exc:  # noqa: BLE001 - cron-friendly short summary
        print(f"backup_db: failed: {exc.__class__.__name__}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
