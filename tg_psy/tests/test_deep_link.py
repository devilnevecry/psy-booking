"""Website deep link ``?start=book_YYYYMMDD_HHMM`` parsing."""

import pytest

from bot.handlers.client import _parse_start_payload


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("/start book_20300105_1000", ("2030-01-05", "10:00", None)),
        ("/start book_20301231_2359", ("2030-12-31", "23:59", None)),
        ("/start  book_20300105_0900", ("2030-01-05", "09:00", None)),
        ("/start book_20300105_1000_extended", ("2030-01-05", "10:00", "extended")),
        ("/start book_20300105_1000_unknown", ("2030-01-05", "10:00", None)),
        ("/start", None),
        ("/start book_", None),
        ("/start book_20300105", None),
        ("/start book_20300105_100", None),
        ("/start book_20301305_1000", None),
        ("/start something", None),
        ("/help book_20300105_1000", None),
        (None, None),
    ],
)
def test_parse_start_payload(text, expected):
    assert _parse_start_payload(text) == expected
