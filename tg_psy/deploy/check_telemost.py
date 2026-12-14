#!/usr/bin/env python3
"""One-off check of the Yandex Telemost OAuth token.

Usage (from the tg_psy directory):

    .venv/bin/python deploy/check_telemost.py            # only checks that a token is set
    .venv/bin/python deploy/check_telemost.py --create   # creates one real conference

The token is never printed. ``--create`` leaves a real meeting in the Yandex
Telemost account, so use it only for diagnostics after a token change.
"""

import argparse
import asyncio
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(ROOT, ".env"))

from bot import telemost  # noqa: E402


async def main() -> int:
    parser = argparse.ArgumentParser(description="Check the Telemost token")
    parser.add_argument(
        "--create",
        action="store_true",
        help="create a real test conference (leaves it in the account)",
    )
    args = parser.parse_args()

    if not telemost.is_configured():
        print("TELEMOST_OAUTH_TOKEN is not set")
        return 2
    if not args.create:
        print("token is configured; pass --create to make a real test conference")
        return 0

    async with telemost.session() as session:
        try:
            meeting = await telemost.create_conference(session)
        except telemost.TelemostAuthError as exc:
            print("AUTH_ERROR:", exc)
            return 3
        except telemost.TelemostAmbiguous as exc:
            print("AMBIGUOUS:", exc)
            return 4
        except telemost.TelemostError as exc:
            print("ERROR:", exc, "retryable=", getattr(exc, "retryable", None))
            return 5

    print("OK id_len=", len(meeting["id"]), "url_len=", len(meeting["join_url"]))
    print("JOIN_URL=", meeting["join_url"])
    print("Откройте ссылку в браузере. Встреча останется в аккаунте Телемоста.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
