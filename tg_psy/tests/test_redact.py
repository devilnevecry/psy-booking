"""Secret redaction for logs and stored error strings."""

import logging

from bot import config, redact

# Assembled at runtime so no literal token-shaped string lives in the source.
FAKE_BOT_TOKEN = "123456789:" + "AA" + "FakeTokenValueForTests1234567890"
TG_TOKEN_URL = f"https://api.telegram.org/bot{FAKE_BOT_TOKEN}/sendMessage"
FAKE_VK_TOKEN = "vksecret-token-" + "value-1234567890"


def test_redact_text_masks_configured_secrets(monkeypatch):
    monkeypatch.setattr(config, "BOT_TOKEN", FAKE_BOT_TOKEN, raising=False)
    monkeypatch.setattr(config, "VK_TOKEN", FAKE_VK_TOKEN, raising=False)
    out = redact.redact_text(f"tg={FAKE_BOT_TOKEN} vk={FAKE_VK_TOKEN}")
    assert FAKE_BOT_TOKEN not in out
    assert FAKE_VK_TOKEN not in out
    assert "***" in out


def test_redact_text_masks_url_and_query_tokens():
    fake_bearer = "abcdefghij" + "1234567890"
    fake_oauth = "ya29." + "faketokenvalue123456"
    out = redact.redact_text(
        f"POST {TG_TOKEN_URL} failed; access_token={FAKE_VK_TOKEN}&v=5.199 "
        f"Authorization: Bearer {fake_bearer} OAuth {fake_oauth}"
    )
    assert FAKE_BOT_TOKEN not in out
    assert FAKE_VK_TOKEN not in out
    assert fake_bearer not in out
    assert fake_oauth not in out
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
