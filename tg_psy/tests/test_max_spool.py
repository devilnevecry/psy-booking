"""MAX spool failure budget and dedup-marker pruning."""

import time

import pytest

from bot import db, max_bot, privacy


@pytest.fixture()
def path(tmp_path):
    p = str(tmp_path / "spool.db")
    db.init_db(p)
    return p


def test_spool_failure_moves_file_after_three_attempts(path, tmp_path):
    incoming = tmp_path / "incoming"
    failed = tmp_path / "failed"
    incoming.mkdir()
    failed.mkdir()
    name = "1730000000-deadbeef.json"
    (incoming / name).write_text('{"update_type": "message_created"}', encoding="utf-8")

    exc = RuntimeError("boom")
    assert max_bot._spool_failure(path, str(incoming), str(failed), name, exc) is False
    assert (incoming / name).exists()
    assert db.spool_failed_count(path) == 1

    assert max_bot._spool_failure(path, str(incoming), str(failed), name, exc) is False
    assert (incoming / name).exists()

    assert max_bot._spool_failure(path, str(incoming), str(failed), name, exc) is True
    assert not (incoming / name).exists()
    assert (failed / name).exists()
    assert db.spool_failed_count(path) == 0

    events = db.admin_events_due(path, now_ts=int(time.time()) + 10)
    assert len(events) == 1
    assert events[0]["kind"] == "channel_error"
    assert "failed-spool" in events[0]["text"]


def test_bump_and_clear_spool_attempts(path):
    assert db.bump_spool_attempts(path, "a.json") == 1
    assert db.bump_spool_attempts(path, "a.json") == 2
    assert db.bump_spool_attempts(path, "b.json") == 1
    assert db.spool_failed_count(path) == 2
    db.clear_spool_attempts(path, "a.json")
    assert db.spool_failed_count(path) == 1
    assert db.bump_spool_attempts(path, "a.json") == 1


def test_prune_max_seen_removes_only_old_markers(path):
    now = 1_800_000_000
    db.set_meta(path, "max_seen:old", now - 30 * 86400)
    db.set_meta(path, "max_seen:fresh", now - 3600)
    db.set_meta(path, "max_seen:junk", "not-a-number")
    db.set_meta(path, "unrelated", now - 30 * 86400)

    assert privacy.prune_max_seen(path, now_ts=now) == 1
    assert db.get_meta(path, "max_seen:old") is None
    assert db.get_meta(path, "max_seen:fresh") == str(now - 3600)
    assert db.get_meta(path, "max_seen:junk") == "not-a-number"
    assert db.get_meta(path, "unrelated") == str(now - 30 * 86400)


def test_find_image_url_in_nested_update():
    update = {
        "update_type": "message_created",
        "message": {
            "body": {"text": ""},
            "attachments": [{"type": "image", "payload": {"url": "https://cdn.example/x.png"}}],
        },
    }
    assert max_bot._find_image_url(update) == "https://cdn.example/x.png"
    assert max_bot._find_image_url({"photo_url": "https://cdn.example/y.jpg"}) == \
        "https://cdn.example/y.jpg"
    assert max_bot._find_image_url({"body": {"text": "привет"}}) is None
    assert max_bot._find_image_url({"url": "https://example.com/page"}) is None


def test_book_payload_regex_captures_format_suffix():
    import json

    update = {"start_payload": "book_20261220_1000_extended"}
    match = max_bot.BOOK_PAYLOAD_RE.search(json.dumps(update))
    assert match is not None
    assert match.group(0) == "book_20261220_1000_extended"

    update = {"start_payload": "book_20261220_1000"}
    match = max_bot.BOOK_PAYLOAD_RE.search(json.dumps(update))
    assert match is not None
    assert match.group(0) == "book_20261220_1000"

    update = {"start_payload": "book_20261220_1000_other"}
    match = max_bot.BOOK_PAYLOAD_RE.search(json.dumps(update))
    assert match is not None
    assert match.group(0) == "book_20261220_1000"
