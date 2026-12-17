"""Тесты чистых утилит `core.utils` (кодирование параметров и backoff)."""

from __future__ import annotations

import pytest

from vk_desktop.core import constants
from vk_desktop.core.utils import (
    backoff_delay_ms,
    is_non_empty,
    random_int,
    scalar_to_str,
    to_url_params,
)


def test_scalar_to_str_matches_js_tostring() -> None:
    assert scalar_to_str(True) == "true"
    assert scalar_to_str(False) == "false"
    assert scalar_to_str(42) == "42"
    assert scalar_to_str(1.5) == "1.5"
    assert scalar_to_str("текст") == "текст"
    assert scalar_to_str(["a", 1, True]) == "a,1,true"


def test_to_url_params_order_encoding_and_skips_none() -> None:
    encoded = to_url_params(
        {
            "access_token": "abc",
            "v": constants.API_VERSION,
            "lang": "ru",
            "skip": None,
            "bool": True,
            "ids": [1, 2],
            "tilde": "a~b",
            "space": "a b",
        }
    )
    # `~` остаётся неэкранированным: `quote_plus` считает его unreserved, а `URLSearchParams`
    # экранирует в `%7E`. Для параметров VK расхождение недостижимо (см. докстринг).
    assert encoded == ("access_token=abc&v=5.238&lang=ru&bool=true&ids=1%2C2&tilde=a~b&space=a+b")


def test_to_url_params_keeps_unsafe_keys() -> None:
    assert to_url_params({"a b": "c/d"}) == "a+b=c%2Fd"


@pytest.mark.parametrize(
    ("attempts", "low", "high"),
    [
        (0, 125, 250),  # после сброса попыток (ошибка 5/6/14)
        (1, 250, 500),
        (2, 500, 1000),
        (3, 1000, 2000),
        (6, 8000, 16000),
        (7, 8000, 16000),  # степень ограничена константой
        (99, 8000, 16000),
    ],
)
def test_backoff_delay_is_equal_jitter_within_bounds(attempts: int, low: int, high: int) -> None:
    for _ in range(50):
        delay = backoff_delay_ms(attempts)
        assert low <= delay <= high
        assert isinstance(delay, int)


def test_backoff_uses_jitter_not_constant() -> None:
    assert len({backoff_delay_ms(4) for _ in range(40)}) > 1


def test_random_int_inclusive() -> None:
    values = {random_int(5, 7) for _ in range(200)}
    assert values == {5, 6, 7}


def test_is_non_empty() -> None:
    assert is_non_empty([1])
    assert not is_non_empty([])
    assert not is_non_empty("abc")
    assert not is_non_empty(None)
