#!/usr/bin/env python3
"""Compare shared keys between app/.env and tg_psy/.env on the server.

The website (PHP) and the bots (Python) must agree on DB_PATH, bot URLs,
the MAX webhook secret/spool and admin ids. This checker prints only the
names of mismatched keys — never values — and exits 1 on any mismatch.

Usage (defaults follow the repo layout):
    python3 deploy/check_config.py [--app-env PATH] [--bot-env PATH]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

SHARED_KEYS = (
    "DB_PATH",
    "ADMIN_ID",
    "SITE_TZ",
    "TELEGRAM_BOT_URL",
    "VK_BOT_URL",
    "MAX_BOT_URL",
    "MAX_WEBHOOK_URL",
    "MAX_WEBHOOK_SECRET",
    "MAX_SPOOL_DIR",
)


def parse_env(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        env[key.strip()] = value.strip().strip('"').strip("'")
    return env


def compare(app_env: dict[str, str], bot_env: dict[str, str]) -> list[str]:
    """Return shared keys whose values differ or are missing on one side."""
    mismatched = []
    for key in SHARED_KEYS:
        if app_env.get(key, "") != bot_env.get(key, ""):
            mismatched.append(key)
    return mismatched


def main(argv: list[str] | None = None) -> int:
    here = Path(__file__).resolve()
    repo_root = here.parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-env", type=Path, default=repo_root / "app" / ".env")
    parser.add_argument("--bot-env", type=Path, default=here.parents[1] / ".env")
    args = parser.parse_args(argv)

    problems = []
    loaded: dict[str, dict[str, str]] = {}
    for label, path in (("app", args.app_env), ("bot", args.bot_env)):
        if not path.is_file():
            problems.append(f"{label} env file not found: {path}")
        else:
            loaded[label] = parse_env(path)
    if problems:
        for problem in problems:
            print(problem)
        return 1

    mismatched = compare(loaded["app"], loaded["bot"])
    if mismatched:
        print("mismatched shared keys (values are never printed):")
        for key in mismatched:
            print(f"  {key}")
        return 1
    print(f"shared env keys agree: {', '.join(SHARED_KEYS)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
