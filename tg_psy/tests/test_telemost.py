"""Yandex Telemost client behaviour, including ambiguous outcomes."""

import asyncio
import json

import aiohttp
import pytest

from bot import telemost

URL = "https://cloud-api.yandex.net/v1/telemost-api/conferences"


class _Response:
    def __init__(self, status: int, body: str) -> None:
        self.status = status
        self._body = body

    async def text(self) -> str:
        return self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _Session:
    def __init__(self, response) -> None:
        self._response = response
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if isinstance(self._response, Exception):
            raise self._response
        return self._response


def _create(session, **kwargs):
    return asyncio.run(telemost.create_conference(session, **kwargs))


def test_create_conference_uses_documented_endpoint_and_oauth():
    session = _Session(_Response(201, json.dumps({"id": "abc", "join_url": "https://telemost.yandex.ru/j/abc"})))
    result = _create(session, token="secret", waiting_room="PUBLIC")

    assert result == {"id": "abc", "join_url": "https://telemost.yandex.ru/j/abc"}
    url, kwargs = session.calls[0]
    assert url == URL
    assert kwargs["headers"]["Authorization"] == "OAuth secret"
    assert json.loads(kwargs["data"]) == {"waiting_room_level": "PUBLIC"}


def test_missing_token_is_auth_error():
    with pytest.raises(telemost.TelemostAuthError):
        _create(_Session(_Response(200, "{}")), token="")


@pytest.mark.parametrize("status", [401, 403])
def test_rejected_token_is_auth_error(status):
    with pytest.raises(telemost.TelemostAuthError):
        _create(_Session(_Response(status, '{"error":"nope"}')), token="secret")


def test_rate_limit_is_retryable():
    with pytest.raises(telemost.TelemostError) as excinfo:
        _create(_Session(_Response(429, "")), token="secret")
    assert excinfo.value.retryable is True


def test_server_error_is_retryable():
    with pytest.raises(telemost.TelemostError) as excinfo:
        _create(_Session(_Response(503, "unavailable")), token="secret")
    assert excinfo.value.retryable is True


def test_bad_request_is_not_retryable():
    with pytest.raises(telemost.TelemostError) as excinfo:
        _create(_Session(_Response(400, '{"error":"bad"}')), token="secret")
    assert excinfo.value.retryable is False


def test_timeout_is_ambiguous_not_retried():
    with pytest.raises(telemost.TelemostAmbiguous):
        _create(_Session(asyncio.TimeoutError()), token="secret")


def test_dropped_connection_is_ambiguous():
    with pytest.raises(telemost.TelemostAmbiguous):
        _create(_Session(aiohttp.ClientError("reset")), token="secret")


def test_success_without_join_url_is_ambiguous():
    with pytest.raises(telemost.TelemostAmbiguous):
        _create(_Session(_Response(200, '{"id":"abc"}')), token="secret")


def test_invalid_json_is_ambiguous():
    with pytest.raises(telemost.TelemostAmbiguous):
        _create(_Session(_Response(200, "not json")), token="secret")


def test_waiting_room_level_is_validated():
    session = _Session(_Response(200, json.dumps({"id": "a", "join_url": "https://telemost.yandex.ru/j/a"})))
    _create(session, token="secret", waiting_room="something")
    assert json.loads(session.calls[0][1]["data"]) == {"waiting_room_level": "PUBLIC"}
