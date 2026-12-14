"""Transport-neutral channel helpers (no network calls)."""

import json

import pytest

from bot import channels, config


def test_plain_strips_telegram_html_and_unescapes():
    text = "<b>Жирный</b> &amp; <i>курсив</i> <a href='https://x'>ссылка</a>"
    assert channels.plain(text) == "Жирный & курсив ссылка"


def test_label_known_and_unknown():
    assert channels.label("vk") == "VK"
    assert channels.label(None) == "—"
    assert channels.label("web") == "сайт"


def test_vk_keyboard_supports_callback_and_link():
    keyboard = json.loads(
        channels.vk_keyboard(
            [
                [{"label": "10:00", "payload": "time|2030-01-01|10:00"}],
                [{"label": "Открыть", "url": "https://telemost.yandex.ru/j/1"}],
            ]
        )
    )
    assert keyboard["inline"] is True
    first = keyboard["buttons"][0][0]["action"]
    assert first["type"] == "callback"
    assert json.loads(first["payload"]) == {"a": "time|2030-01-01|10:00"}
    link = keyboard["buttons"][1][0]["action"]
    assert link["type"] == "open_link"
    assert link["link"] == "https://telemost.yandex.ru/j/1"


def test_max_keyboard_shape():
    keyboard = channels.max_keyboard(
        [
            [{"label": "✅ Подтвердить", "payload": "confirm|2030-01-01|10:00"}],
            [{"label": "Ссылка", "url": "https://telemost.yandex.ru/j/1"}],
        ]
    )
    assert keyboard["type"] == "inline_keyboard"
    rows = keyboard["payload"]["buttons"]
    assert rows[0][0] == {
        "type": "callback",
        "text": "✅ Подтвердить",
        "payload": "confirm|2030-01-01|10:00",
    }
    assert rows[1][0]["type"] == "link"


def test_is_enabled_requires_credentials(monkeypatch):
    monkeypatch.setattr(config, "BOT_TOKEN", "", raising=False)
    monkeypatch.setattr(config, "VK_TOKEN", "", raising=False)
    monkeypatch.setattr(config, "VK_GROUP_ID", "", raising=False)
    monkeypatch.setattr(config, "MAX_TOKEN", "", raising=False)
    assert channels.is_enabled("telegram") is False
    assert channels.is_enabled("vk") is False
    assert channels.is_enabled("max") is False
    assert channels.is_enabled("web") is False

    monkeypatch.setattr(config, "VK_TOKEN", "token", raising=False)
    monkeypatch.setattr(config, "VK_GROUP_ID", "1", raising=False)
    assert channels.is_enabled("vk") is True


@pytest.mark.parametrize("channel", ["vk", "max"])
def test_send_without_token_is_not_retryable(channel, monkeypatch):
    import asyncio

    monkeypatch.setattr(config, "VK_TOKEN", "", raising=False)
    monkeypatch.setattr(config, "MAX_TOKEN", "", raising=False)
    with pytest.raises(channels.ChannelError) as excinfo:
        asyncio.run(channels.send(channel, "1", "hi"))
    assert excinfo.value.retryable is False


def test_send_unknown_channel():
    import asyncio

    with pytest.raises(channels.ChannelError):
        asyncio.run(channels.send("fax", "1", "hi"))


class _AdminBot:
    def __init__(self, failing=()):
        self.failing = set(failing)
        self.sent = []

    async def send_message(self, chat_id, text, parse_mode=None, disable_web_page_preview=None):
        if chat_id in self.failing:
            raise RuntimeError("blocked by user")
        self.sent.append(chat_id)
        return type("Msg", (), {"message_id": 7})()


def test_send_admin_texts_partial_and_total_failure(monkeypatch):
    import asyncio

    monkeypatch.setattr(config, "ADMIN_IDS", (111, 222), raising=False)
    bot = _AdminBot(failing={111})
    delivered, error = asyncio.run(channels.send_admin_texts(bot, "<b>hi</b>"))
    assert delivered is True
    assert bot.sent == [222]

    bot2 = _AdminBot(failing={111, 222})
    delivered, error = asyncio.run(channels.send_admin_texts(bot2, "hi"))
    assert delivered is False
    assert error == "RuntimeError"


def test_send_admin_texts_without_admins(monkeypatch):
    import asyncio

    monkeypatch.setattr(config, "ADMIN_IDS", (), raising=False)
    delivered, error = asyncio.run(channels.send_admin_texts(_AdminBot(), "hi"))
    assert delivered is False
    assert error == "no admins configured"
