"""Secret redaction for logs and stored error strings."""

import logging

from bot import config, redact

TG_TOKEN_URL = "https://api.telegram.org/bot123456789:AAFakeTokenValueForTests1234567890/sendMessage"
FAKE_BOT_TOKEN = "123456789:AAFakeTokenValueForTests1234567890"
FAKE_VK_TOKEN = "vksecret-token-value-1234567890"


def test_redact_text_masks_configured_secrets(monkeypatch):
    monkeypatch.setattr(config, "BOT_TOKEN", FAKE_BOT_TOKEN, raising=False)
    monkeypatch.setattr(config, "VK_TOKEN", FAKE_VK_TOKEN, raising=False)
    out = redact.redact_text(f"tg={FAKE_BOT_TOKEN} vk={FAKE_VK_TOKEN}")
    assert FAKE_BOT_TOKEN not in out
    assert FAKE_VK_TOKEN not in out
    assert "***" in out


def test_redact_text_masks_url_and_query_tokens():
    out = redact.redact_text(
        f"POST {TG_TOKEN_URL} failed; access_token={FAKE_VK_TOKEN}&v=5.199 "
        "Authorization: Bearer abcdefghij1234567890 OAuth ya29.faketokenvalue123456"
    )
    assert "123456789:AAFake" not in out
    assert FAKE_VK_TOKEN not in out
    assert "abcdefghij1234567890" not in out
    assert "ya29.faketokenvalue123456" not in out
    assert "api.telegram.org/bot***" in out


def test_redact_filter_masks_message_and_traceback(monkeypatch):
    monkeypatch.setattr(config, "BOT_TOKEN", FAKE_BOT_TOKEN, raising=False)
    monkeypatch.setattr(config, "VK_TOKEN", FAKE_VK_TOKEN, raising=False)
    stream_records = []

    class _Handler(logging.Handler):
        def emit(self, record):
            stream_records.append(self.format(record))

    handler = _Handler(level=logging.DEBUG)
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    handler.addFilter(redact.RedactFilter())
    logger = logging.getLogger("test_redact")
    logger.handlers = [handler]
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    try:
        try:
            raise RuntimeError(f"call failed: {TG_TOKEN_URL} token={FAKE_BOT_TOKEN}")
        except RuntimeError:
            logger.exception("delivery failed for %s", FAKE_VK_TOKEN)
    finally:
        logger.handlers = []
    rendered = "\n".join(stream_records)
    assert FAKE_BOT_TOKEN not in rendered
    assert FAKE_VK_TOKEN not in rendered
    assert "delivery failed" in rendered
    assert "***" in rendered


def test_redact_text_leaves_plain_text_unchanged():
    text = "Запись №12 отменена, слот снова свободен"
    assert redact.redact_text(text) == text
