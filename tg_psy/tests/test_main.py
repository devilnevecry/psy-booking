"""Startup robustness: a flaky Telegram link must not kill the process."""

import asyncio

from bot import main


class _Bot:
    def __init__(self, failures: int) -> None:
        self.failures = failures
        self.calls = 0

    async def delete_webhook(self, drop_pending_updates=False):
        self.calls += 1
        if self.calls <= self.failures:
            raise RuntimeError("Request timeout error")
        return True


def test_clear_webhook_retries_until_success(monkeypatch):
    monkeypatch.setattr(main.asyncio, "sleep", _no_sleep)
    bot = _Bot(failures=2)
    asyncio.run(main.clear_webhook(bot, attempts=3))
    assert bot.calls == 3


def test_clear_webhook_gives_up_without_raising(monkeypatch):
    monkeypatch.setattr(main.asyncio, "sleep", _no_sleep)
    bot = _Bot(failures=10)
    asyncio.run(main.clear_webhook(bot, attempts=2))
    assert bot.calls == 2


async def _no_sleep(_seconds):
    return None
