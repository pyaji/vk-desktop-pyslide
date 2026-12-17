"""Ошибки API — порт `services/contracts/IApi.ts`.

Иерархия повторяет оригинал, потому что `Api.fetch` ветвится по типу ошибки:
`FetchError` не обрабатывается дополнительно, `MethodError`/`ExecuteError` уходят в
`handle_errors` (сессия/флуд/капча), всё остальное пробрасывается.
"""

from __future__ import annotations

from typing import Any, Literal

FetchErrorKind = Literal["ServerError", "NetworkError"]


class ApiError(Exception):
    """База для всех ошибок сетевого слоя."""


class FetchError(ApiError):
    """Ошибка транспорта: не-2xx ответ или сетевой сбой (`IApi.FetchError`)."""

    def __init__(self, kind: FetchErrorKind, reason: str) -> None:
        super().__init__(f"{kind}: {reason}")
        self.kind = kind
        self.reason = reason


class AbortError(ApiError):
    """Запрос отменён вызывающим кодом (`IApi.AbortError`)."""

    def __init__(self, reason: object) -> None:
        super().__init__(f"aborted: {reason}")
        self.reason = reason


class MethodError(ApiError):
    """Ответ с `error` — одна ошибка метода (`IApi.MethodError`)."""

    def __init__(self, method: str, api_error: dict[str, Any]) -> None:
        super().__init__(f"{method}: {api_error.get('error_msg', '')}")
        self.method = method
        self.api_error = api_error
        self.code = int(api_error.get("error_code", 0))
        self.message = str(api_error.get("error_msg", ""))


class ExecuteError(ApiError):
    """Ответ с непустым `execute_errors` (`IApi.ExecuteError`).

    `errors` — непустой список: пустой список интерпретируется как `FetchError('ServerError')`
    в самом `Api`, как в оригинале.
    """

    def __init__(self, errors: list[dict[str, Any]]) -> None:
        super().__init__(f"execute_errors: {len(errors)}")
        self.errors = errors

    @property
    def first(self) -> dict[str, Any]:
        return self.errors[0]
