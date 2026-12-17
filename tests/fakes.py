"""Двойники для тестов сетевого слоя: часы и транспорт с ручным управлением.

Смысл один — убрать из тестов реальное время и реальную сеть: задержки ретраев, окно лимита и
гонки вокруг `globalErrorHandler` проверяются детерминированно и за миллисекунды.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from vk_desktop.core.transport import OnFailure, OnSuccess

PostedRequest = tuple[str, str, dict[str, str], int]


@dataclass
class RecordedRequest:
    """Один запрос, который увидел транспорт."""

    url: str
    body: str
    headers: dict[str, str]
    timeout_ms: int

    @property
    def method(self) -> str:
        return self.url.rsplit("/", 1)[-1]

    @property
    def decoded(self) -> dict[str, list[str]]:
        """Тело формы с URL-decoding — для сверки кода `execute`."""
        from urllib.parse import parse_qs

        return parse_qs(self.body, keep_blank_values=True)

    @property
    def params(self) -> dict[str, str]:
        result: dict[str, str] = {}
        for chunk in self.body.split("&"):
            if not chunk:
                continue
            key, _, value = chunk.partition("=")
            result[key] = value
        return result


@dataclass
class FakeScheduler:
    """`Scheduler` с ручным заводом: `call_later` ничего не ждёт, время двигает тест."""

    pending: list[tuple[int, Callable[[], None]]] = field(default_factory=list)
    fired: list[int] = field(default_factory=list)

    def call_later(self, delay_ms: int, callback: Callable[[], None]) -> None:
        self.pending.append((delay_ms, callback))

    def fire_next(self) -> int:
        """Вызвать ближайший отложенный колбэк и вернуть его задержку."""
        assert self.pending, "нет отложенных вызовов"
        delay, callback = self.pending.pop(0)
        self.fired.append(delay)
        callback()
        return delay

    def fire_all(self) -> list[int]:
        delays = []
        while self.pending:
            delays.append(self.fire_next())
        return delays

    @property
    def last_delay(self) -> int:
        assert self.pending, "нет отложенных вызовов"
        return self.pending[0][0]


@dataclass
class ScriptTransport:
    """Транспорт по скрипту: кортеж — HTTP-ответ, строка — сетевой сбой, callable — ручной режим.

    Callable получает `(on_success, on_failure)` и сам решает, когда отвечать: нужно для тестов,
    где ответ держат «открытым», пока крутится другой запрос.
    """

    script: list[Any] = field(default_factory=list)
    requests: list[RecordedRequest] = field(default_factory=list)

    def post(
        self,
        url: str,
        body: str,
        headers: dict[str, str],
        timeout_ms: int,
        on_success: OnSuccess,
        on_failure: OnFailure,
    ) -> None:
        self.requests.append(RecordedRequest(url, body, dict(headers), timeout_ms))
        assert self.script, f"нет запланированного ответа на {url}"
        item = self.script.pop(0)
        if callable(item):
            item(on_success, on_failure)
        elif isinstance(item, str):
            on_failure(item)
        else:
            on_success(item)

    @property
    def last(self) -> RecordedRequest:
        assert self.requests, "транспорт не получал запросов"
        return self.requests[-1]

    @property
    def urls(self) -> list[str]:
        return [request.url for request in self.requests]


def api_response(payload: Any, status: int = 200) -> tuple[int, str]:
    """Ответ транспорта `(status, json)`: значение оборачивается в `{response: …}`.

    Готовый конверт (со своим `response` или `execute_errors`) отдаётся как есть — так в тестах
    задаются ответы `execute`.
    """
    body = (
        payload
        if isinstance(payload, dict) and ("response" in payload or "execute_errors" in payload)
        else {"response": payload}
    )
    return status, json.dumps(body, ensure_ascii=False)


def method_error(code: int, msg: str = "error", **extra: Any) -> tuple[int, str]:
    """Ответ VK с `error` (одна ошибка метода)."""
    return 200, json.dumps({"error": {"error_code": code, "error_msg": msg, **extra}})
