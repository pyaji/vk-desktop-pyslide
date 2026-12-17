"""Утилиты — порт `misc/utils.ts` в объёме, нужном сетевому слою.

Здесь только чистые функции (без Qt и без сети), чтобы ретраи/джиттер/кодирование параметров
тестировались без транспорта и без таймеров.
"""

from __future__ import annotations

import random as _random
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import quote_plus

from . import constants

#: `URLSearchParams` не экранирует `*-._` и заменяет пробел на `+`; `quote_plus` совпадает,
#: кроме `~` (URLSearchParams → `%7E`, quote_plus оставляет). Для параметров VK расхождение
#: недостижимо, но помечено, чтобы не «улучшать» молча.
_SAFE_CHARS = "*-._"


def scalar_to_str(value: Any) -> str:
    """Эквивалент JS `value.toString()` для скаляров параметров запроса."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return value
    if isinstance(value, int | float):
        return str(value)
    if isinstance(value, Sequence):
        # В JS массив в форме `toString()` склеивается через запятую; повторяем, иначе `str(list)`
        # дал бы Python-литерал «['a', 'b']».
        return ",".join(scalar_to_str(item) for item in value)
    return str(value)


def to_url_params(params: Mapping[str, Any]) -> str:
    """`toUrlParams`: порядок ключей — порядок вставки, `None` пропускается."""
    return "&".join(
        f"{quote_plus(key, safe=_SAFE_CHARS)}={quote_plus(scalar_to_str(value), safe=_SAFE_CHARS)}"
        for key, value in params.items()
        if value is not None
    )


def random_int(lower: int, upper: int) -> int:
    """`random(min, max)` из оригинала: равномерно целые включительно, `Math.floor`-семантика."""
    return _random.randint(lower, upper)


def is_non_empty(value: object) -> bool:
    """`isNonEmptyArray` — непустая последовательность (строка не считается)."""
    return isinstance(value, Sequence) and not isinstance(value, str | bytes) and len(value) > 0


def backoff_delay_ms(
    taken_attempts: int,
    min_delay: int = constants.API_MIN_RETRY_DELAY_MS,
    max_exponent: int = constants.API_MAX_BACKOFF_EXPONENT,
) -> int:
    """Задержка повтора из `Api.fetch`: экспонента с «equal jitter».

    `exponential = min_delay * 2 ** min(attempts-1, max_exponent)`,
    `delay = exponential/2 + random(0, exponential/2)`.

    `taken_attempts` может быть 0 — так происходит после сброса попыток (ошибка 5/6/14), и
    оригинал в этом случае получает `min_delay * 2 ** -1`, то есть диапазон [125; 250] мс.
    Сохраняем дословно.
    """
    exponent = min(taken_attempts - 1, max_exponent)
    # Сдвиги вместо 2 ** exponent: в Python степень с отрицательным показателем даёт float, а
    # джиттер обязан оставаться целым числом миллисекунд (в JS 2 ** -1 = 0.5 точное).
    exponential = min_delay << exponent if exponent >= 0 else min_delay >> -exponent
    half = exponential // 2
    return half + random_int(0, half)
