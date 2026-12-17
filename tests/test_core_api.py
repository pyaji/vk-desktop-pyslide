"""Тесты `core.api` на подставном транспорте.

Всё, что в бою делает сеть и время, подменено: `ScriptTransport` отвечает по скрипту,
`FakeScheduler` двигает часы по команде теста. Поэтому проверяются именно протокольные решения
из `Api.ts` — порядок параметров, диапазоны backoff, сброс попыток, общий `globalErrorHandler`,
строчки кода `execute`, — а не тайминги.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

import pytest

from tests.fakes import FakeScheduler, ScriptTransport, api_response, method_error
from vk_desktop.core import constants
from vk_desktop.core.api import ApiClient, AsyncResult, Tokens, build_method
from vk_desktop.core.errors import ExecuteError, FetchError, MethodError
from vk_desktop.core.ratelimit import RateLimiter

TOKENS = Tokens("access-token", "messenger-token", "exchange-token")
NEW_MESSENGER_TOKEN = "new-messenger-token"


@dataclass
class Harness:
    """Журнал побочных эффектов клиента: всё, что в боё делает UI или сторы."""

    transport: ScriptTransport
    scheduler: FakeScheduler
    logouts: int = 0
    set_tokens: list[str] = field(default_factory=list)
    refreshes: list[tuple[str, AsyncResult]] = field(default_factory=list)
    captchas: list[tuple[str, str, Callable[[str | None], None]]] = field(default_factory=list)

    def answer_all_captchas(self, key: str | None) -> None:
        for _image, _sid, answer in self.captchas:
            answer(key)

    def answer_captcha(self, index: int, key: str | None) -> None:
        self.captchas[index][2](key)

    def complete_refreshes(self, value: str | BaseException) -> None:
        for _exchange, result in self.refreshes:
            if isinstance(value, BaseException):
                result.fail(value)
            else:
                result.succeed(value)


def make_client(
    script: Iterable[Any] = (),
    *,
    tokens: Tokens | None = TOKENS,
    refresh_response: str | BaseException | None = NEW_MESSENGER_TOKEN,
    with_captcha_handler: bool = True,
    with_refresh_handler: bool = True,
) -> tuple[ApiClient, Harness]:
    transport = ScriptTransport(list(script))
    scheduler = FakeScheduler()
    # Ограничитель — с собственными часами и запасом слотов: тесты смотрят на `scheduler`
    # (backoff, ошибка 6), а не считают очереди лимита.
    limiter = RateLimiter(capacity=32, scheduler=FakeScheduler())
    harness = Harness(transport, scheduler)
    state: dict[str, Tokens | None] = {"tokens": tokens}

    def get_tokens() -> Tokens | None:
        return state["tokens"]

    def set_messenger_token(value: str) -> None:
        current = state["tokens"]
        assert current is not None
        state["tokens"] = current._replace(messenger_token=value)
        harness.set_tokens.append(value)

    def on_logout() -> None:
        harness.logouts += 1

    def refresh_messenger_token(exchange_token: str) -> AsyncResult:
        result = AsyncResult()
        harness.refreshes.append((exchange_token, result))
        if isinstance(refresh_response, BaseException):
            result.fail(refresh_response)
        elif refresh_response is not None:
            result.succeed(refresh_response)
        return result

    def solve_captcha(image: str, sid: str, answer: Callable[[str | None], None]) -> None:
        harness.captchas.append((image, sid, answer))

    client = ApiClient(
        transport,
        get_tokens,
        set_messenger_token=set_messenger_token,
        on_logout=on_logout,
        refresh_messenger_token=refresh_messenger_token if with_refresh_handler else None,
        solve_captcha=solve_captcha if with_captcha_handler else None,
        scheduler=scheduler,
        limiter=limiter,
    )
    return client, harness


def _execute_errors(code: int) -> dict[str, Any]:
    return {"response": None, "execute_errors": [{"error_code": code, "error_msg": "rate"}]}


def collect(result: AsyncResult) -> dict[str, Any]:
    """Записать исход в словарь: `value` либо `error`; пусто, пока запрос не завершён."""
    box: dict[str, Any] = {}
    result.on_done(lambda value: box.update(value=value), lambda error: box.update(error=error))
    return box


# --- форма запроса ---------------------------------------------------------------------------


def test_request_shape() -> None:
    client, harness = make_client([api_response({"count": 1, "items": []})])

    result = collect(client.fetch("users.get", {"user_ids": 1}))

    assert result["value"] == {"count": 1, "items": []}
    request = harness.transport.last
    assert request.url == constants.API_URL + "users.get"
    assert request.params == {
        "access_token": "access-token",
        "v": constants.API_VERSION,
        "lang": "ru",
        "user_ids": "1",
    }
    assert request.headers["Content-Type"] == "application/x-www-form-urlencoded"
    assert request.headers["X-User-Agent"] == constants.APP_USER_AGENT
    assert request.timeout_ms == constants.API_DEFAULT_TIMEOUT_MS


def test_timeout_option_overrides_default() -> None:
    client, harness = make_client([api_response(None)])
    client.fetch("users.get", timeout_ms=1234)
    assert harness.transport.last.timeout_ms == 1234


def test_custom_headers_are_added_and_can_override() -> None:
    client, harness = make_client([api_response(None), api_response(None)])

    client.fetch("users.get", headers={"X-Test": "1"})
    client.fetch("users.get", headers={"X-User-Agent": "custom"})

    assert harness.transport.requests[0].headers["X-Test"] == "1"
    assert harness.transport.requests[0].headers["X-User-Agent"] == constants.APP_USER_AGENT
    assert harness.transport.requests[1].headers["X-User-Agent"] == "custom"


@pytest.mark.parametrize(
    ("method", "messenger_token", "expected"),
    [
        ("users.get", None, "access-token"),
        ("messages.getConversations", None, "messenger-token"),
        ("messages.getHistory", None, "access-token"),
        ("users.get", True, "messenger-token"),
        ("messages.getConversations", False, "access-token"),
    ],
)
def test_messenger_token_default_by_method(
    method: str, messenger_token: bool | None, expected: str
) -> None:
    client, harness = make_client([api_response(None)])
    client.fetch(method, messenger_token=messenger_token)
    assert harness.transport.last.params["access_token"] == expected


def test_missing_tokens_sends_no_access_token() -> None:
    client, harness = make_client([api_response(None)], tokens=None)
    client.fetch("users.get")
    assert "access_token" not in harness.transport.last.params


def test_params_are_kept_between_attempts() -> None:
    client, harness = make_client([method_error(6), api_response({"ok": 1})])

    result = collect(client.fetch("messages.get", {"peer_id": 12}, retries=1))
    harness.scheduler.fire_next()

    assert result["value"] == {"ok": 1}
    assert harness.transport.requests[1].params["peer_id"] == "12"


# --- ретраи ----------------------------------------------------------------------------------


def test_backoff_sequence_and_request_count() -> None:
    # Три провала → три задержки, каждая следующая удваивается (экспонента + equal jitter)
    client, harness = make_client(
        [
            api_response(None, 500),
            api_response(None, 503),
            api_response(None, 502),
            api_response({"ok": 1}),
        ]
    )

    result = collect(client.fetch("users.get", retries=3))

    assert len(harness.transport.requests) == 1
    assert 250 <= harness.scheduler.last_delay <= 500
    harness.scheduler.fire_next()
    assert len(harness.transport.requests) == 2
    assert 500 <= harness.scheduler.last_delay <= 1000
    harness.scheduler.fire_next()
    assert len(harness.transport.requests) == 3
    assert 1000 <= harness.scheduler.last_delay <= 2000
    harness.scheduler.fire_next()

    assert result["value"] == {"ok": 1}
    assert len(harness.transport.requests) == 4
    assert harness.scheduler.pending == []


def test_backoff_exponent_is_capped() -> None:
    script: list[Any] = [api_response(None, 500)] * 7 + [api_response({"ok": 1})]
    client, harness = make_client(script)

    result = collect(client.fetch("users.get", retries=7))
    delays = harness.scheduler.fire_all()

    assert result["value"] == {"ok": 1}
    assert len(delays) == 7
    # 500·2^min(n-1,5): после шестой попытки рост останавливается
    assert delays[5] <= 16000
    assert 8000 <= delays[6] <= 16000


def test_retries_are_exhausted_with_last_error() -> None:
    client, harness = make_client([api_response(None, 500), api_response(None, 502)])

    result = collect(client.fetch("users.get", retries=1))
    harness.scheduler.fire_all()

    assert len(harness.transport.requests) == 2
    error = result["error"]
    assert isinstance(error, FetchError)
    assert error.kind == "ServerError"
    assert "502" in error.reason


def test_network_failure_becomes_network_error() -> None:
    client, harness = make_client(["Transfer timed out", api_response({"ok": 1})])

    result = collect(client.fetch("users.get", retries=1))
    harness.scheduler.fire_next()

    assert result["value"] == {"ok": 1}
    assert harness.transport.requests[1].params["access_token"] == "access-token"


def test_invalid_json_is_network_error() -> None:
    client, harness = make_client([(200, "<html>не json</html>")])
    result = collect(client.fetch("users.get"))

    assert isinstance(result["error"], FetchError)
    assert result["error"].kind == "NetworkError"  # type: ignore[attr-defined]
    assert len(harness.transport.requests) == 1


# --- коды ошибок -----------------------------------------------------------------------------


def test_flood_error_waits_window_and_resets_attempts() -> None:
    # retries=0 — и всё равно повторяем: сброс попыток до нуля в оригинале намеренный.
    client, harness = make_client([method_error(6), api_response({"ok": 1})])

    result = collect(client.fetch("users.get"))
    assert harness.scheduler.last_delay == constants.API_RATE_LIMIT_WINDOW_MS
    harness.scheduler.fire_next()

    assert result["value"] == {"ok": 1}
    assert len(harness.transport.requests) == 2
    assert harness.logouts == 0


def test_unhandled_error_code_fails_without_retry() -> None:
    client, harness = make_client([method_error(constants.ERROR_METHOD_RATE_LIMIT)])

    result = collect(client.fetch("users.get", retries=3))

    error = result["error"]
    assert isinstance(error, MethodError)
    assert error.code == constants.ERROR_METHOD_RATE_LIMIT
    assert len(harness.transport.requests) == 1
    assert harness.scheduler.pending == []


def test_execute_errors_surface_as_execute_error() -> None:
    client, harness = make_client([api_response(_execute_errors(29))])

    result = collect(client.fetch("execute", {"code": "return [1];"}))

    error = result["error"]
    assert isinstance(error, ExecuteError)
    assert error.first["error_code"] == 29
    assert len(harness.transport.requests) == 1


def test_empty_execute_errors_is_server_error() -> None:
    client, _harness = make_client([api_response({"response": None, "execute_errors": []})])

    result = collect(client.fetch("execute", {"code": "return [1];"}))

    error = result["error"]
    assert isinstance(error, FetchError)
    assert "empty execute_errors" in error.reason


# --- капча -----------------------------------------------------------------------------------


def test_captcha_answer_is_injected_into_params() -> None:
    client, harness = make_client(
        [
            method_error(14, captcha_img="https://captcha/1.jpg", captcha_sid="42"),
            api_response({"ok": 1}),
        ]
    )

    result = collect(client.fetch("messages.send", {"peer_id": 7, "message": "привет"}))

    assert len(harness.captchas) == 1
    image, sid, _answer = harness.captchas[0]
    assert image == "https://captcha/1.jpg"
    assert sid == "42"
    assert result == {}, "до ответа на капчу запрос не завершён"

    harness.answer_all_captchas("qwerty")

    retried = harness.transport.requests[1].params
    assert retried["captcha_sid"] == "42"
    assert retried["captcha_key"] == "qwerty"
    assert retried["peer_id"] == "7"
    assert result["value"] == {"ok": 1}


def test_captcha_declined_fails_with_api_error() -> None:
    client, harness = make_client(
        [method_error(14, captcha_img="https://c/1.jpg", captcha_sid="42")]
    )

    result = collect(client.fetch("messages.send", {"peer_id": 7}))
    harness.answer_all_captchas(None)

    assert isinstance(result["error"], MethodError)
    assert len(harness.transport.requests) == 1


def test_captcha_without_handler_fails_immediately() -> None:
    client, harness = make_client(
        [method_error(14, captcha_img="https://c/1.jpg", captcha_sid="42")],
        with_captcha_handler=False,
    )

    result = collect(client.fetch("messages.send", {"peer_id": 7}))

    assert isinstance(result["error"], MethodError)
    assert harness.captchas == []


def test_captcha_without_image_fails_immediately() -> None:
    client, harness = make_client([method_error(14)])

    result = collect(client.fetch("messages.send", {"peer_id": 7}))

    assert isinstance(result["error"], MethodError)
    assert harness.captchas == []


# --- истёкшая сессия и общий обработчик ошибок -----------------------------------------------


def test_session_expired_refreshes_messenger_token() -> None:
    client, harness = make_client([method_error(5), api_response({"ok": 1})])

    result = collect(client.fetch("messages.getConversations"))

    assert [exchange for exchange, _ in harness.refreshes] == ["exchange-token"]
    assert harness.set_tokens == [NEW_MESSENGER_TOKEN]
    assert result["value"] == {"ok": 1}
    assert harness.transport.requests[1].params["access_token"] == NEW_MESSENGER_TOKEN
    assert harness.logouts == 0


def test_session_expired_without_refresh_handler_logs_out() -> None:
    client, harness = make_client([method_error(5)], with_refresh_handler=False)

    result = collect(client.fetch("messages.getConversations"))

    assert isinstance(result["error"], MethodError)
    assert harness.logouts == 1
    assert harness.refreshes == []


def test_session_expired_on_access_token_logs_out_without_refresh() -> None:
    client, harness = make_client([method_error(5)])

    result = collect(client.fetch("users.get"))

    assert isinstance(result["error"], MethodError)
    assert harness.logouts == 1
    assert harness.refreshes == []


def test_explicit_access_token_param_is_not_retried() -> None:
    client, harness = make_client([method_error(5)])

    result = collect(client.fetch("users.get", {"access_token": "explicit"}))

    assert isinstance(result["error"], MethodError)
    assert harness.refreshes == []
    assert harness.logouts == 0


def test_global_error_handler_is_shared_between_requests() -> None:
    client, harness = make_client(
        [method_error(5), method_error(5), api_response({"ok": 1}), api_response({"ok": 2})],
        refresh_response=None,  # «чинящий» запрос висит, пока тест не ответит
    )

    first = collect(client.fetch("messages.getConversations"))
    second = collect(client.fetch("account.setSilenceMode", {"device_id": 1}))

    assert len(harness.refreshes) == 1, "перевыпуск токена должен быть один на все запросы"
    assert len(harness.transport.requests) == 2
    assert first == {} and second == {}

    harness.complete_refreshes(NEW_MESSENGER_TOKEN)

    assert first["value"] in ({"ok": 1}, {"ok": 2})
    assert second["value"] in ({"ok": 1}, {"ok": 2})
    assert first["value"] != second["value"]
    assert len(harness.transport.requests) == 4
    failed = harness.transport.requests[:2]
    retried = harness.transport.requests[2:]
    assert all(request.params["access_token"] == TOKENS.messenger_token for request in failed)
    assert all(request.params["access_token"] == NEW_MESSENGER_TOKEN for request in retried), (
        "повторы обязаны использовать перевыпущенный messenger-токен"
    )


def test_failed_refresh_logs_out_and_fails_every_waiter() -> None:
    client, harness = make_client([method_error(5), method_error(5)], refresh_response=None)

    first = collect(client.fetch("messages.getConversations"))
    second = collect(client.fetch("messages.getHistory", {"peer_id": 1}))
    harness.complete_refreshes(RuntimeError("oauth отказал"))

    assert isinstance(first["error"], MethodError)
    assert isinstance(second["error"], MethodError)
    # `logout()` в оригинале один раз — в catch «чинящего» запроса (Api.ts:232-234),
    # ожидающие лишь пробрасывают ошибку.
    assert harness.logouts == 1
    assert len(harness.transport.requests) == 2


def test_captcha_gate_is_shared_between_requests() -> None:
    """Второй запрос ждёт первую капчу, но повторяет без `captcha_*`: ключи попадают только в
    параметры «чинящего» запроса — так же, как в `Api.ts:259-262`. Значит вторая капча неизбежна."""
    client, harness = make_client(
        [
            method_error(14, captcha_img="https://c/1.jpg", captcha_sid="42"),
            method_error(14, captcha_img="https://c/2.jpg", captcha_sid="43"),
            method_error(14, captcha_img="https://c/2.jpg", captcha_sid="43"),
            api_response({"ok": 1}),
            api_response({"ok": 2}),
        ]
    )

    first = collect(client.fetch("messages.send", {"peer_id": 1}))
    second = collect(client.fetch("messages.send", {"peer_id": 2}))

    assert len(harness.captchas) == 1, "второй запрос обязан ждать первую капчу"
    harness.answer_captcha(0, "key")

    assert first["value"] == {"ok": 1}
    assert len(harness.captchas) == 2, "повтор ожидающего запроса снова уткнулся в капчу"
    blind_retry = harness.transport.requests[2].params
    assert blind_retry["peer_id"] == "2"
    assert "captcha_sid" not in blind_retry

    harness.answer_captcha(1, "second-key")
    assert second["value"] == {"ok": 2}
    retried = harness.transport.requests[4].params
    assert retried["captcha_sid"] == "43"
    assert retried["captcha_key"] == "second-key"


def test_gate_is_released_for_next_request_after_success() -> None:
    client, harness = make_client(
        [method_error(5), api_response({"ok": 1}), method_error(5), api_response({"ok": 2})],
        refresh_response=None,
    )

    first = collect(client.fetch("messages.getConversations"))
    harness.complete_refreshes(NEW_MESSENGER_TOKEN)
    assert first["value"] == {"ok": 1}

    second = collect(client.fetch("messages.getConversations"))
    assert len(harness.refreshes) == 2, "после успешного перевыпуска шлюз обязан открыться"
    harness.complete_refreshes("second-token")
    assert second["value"] == {"ok": 2}


# --- батчи через execute ---------------------------------------------------------------------


def test_fetch_many_builds_original_execute_code() -> None:
    client, harness = make_client([api_response([{"count": 1}, None])])

    result = collect(
        client.fetch_many(
            [
                build_method("users.get", {"user_ids": 1}),
                None,
                build_method("messages.getById", {"message_ids": [1, 2]}),
            ]
        )
    )

    assert harness.transport.last.method == "execute"
    assert harness.transport.last.decoded["code"] == [
        "return [\n"
        'API.users.get({"user_ids":1}),\n'
        "null,\n"
        'API.messages.getById({"message_ids":[1,2]})\n'
        "];"
    ]
    assert result["value"] == [{"count": 1}, None]


def test_fetch_parallel_builds_original_execute_code() -> None:
    client, harness = make_client([api_response([{"count": 1}, None])])

    client.fetch_parallel([build_method("users.get", {"user_ids": 1}), None])

    assert harness.transport.last.decoded["code"] == [
        'var m0 = fork(API.users.get({"user_ids":1}));\n\nreturn [\nwait(m0),\nnull\n];'
    ]


def test_batch_uses_messenger_token_when_any_method_needs_it() -> None:
    client, harness = make_client([api_response([None, None]), api_response([None, None])])

    client.fetch_many([build_method("users.get"), build_method("account.setSilenceMode")])
    assert harness.transport.last.params["access_token"] == "messenger-token"

    client.fetch_parallel([build_method("users.get"), build_method("wall.get")])
    assert harness.transport.last.params["access_token"] == "access-token"


def test_batch_forwards_options() -> None:
    client, harness = make_client([method_error(6), api_response([None])])

    result = collect(client.fetch_many([build_method("users.get")], retries=2))
    assert harness.scheduler.last_delay == constants.API_RATE_LIMIT_WINDOW_MS
    harness.scheduler.fire_next()

    assert result["value"] == [None]


def test_batch_of_only_missing_calls_makes_no_request() -> None:
    client, _harness = make_client()

    result = collect(client.fetch_many([None, None]))
    assert result["value"] == [None, None]

    empty = collect(client.fetch_parallel([]))
    assert empty["value"] == []


# --- ограничитель в связке с клиентом ---------------------------------------------------------


def test_more_than_capacity_requests_wait_for_window() -> None:
    held: list[Any] = []

    def hold(on_success: Any, _on_failure: Any) -> None:
        held.append(on_success)

    scheduler = FakeScheduler()
    transport = ScriptTransport([hold] * 4)
    limiter = RateLimiter(capacity=constants.API_RATE_LIMIT_CAPACITY, scheduler=scheduler)
    client = ApiClient(transport, lambda: TOKENS, scheduler=scheduler, limiter=limiter)

    results = [collect(client.fetch("users.get")) for _ in range(4)]
    assert len(transport.requests) == 3, "четвёртый запрос обязан дождаться слота"
    assert limiter.waiting == 1
    assert results[3] == {}

    held[0](api_response({"ok": 1}))
    assert results[0]["value"] == {"ok": 1}
    assert len(transport.requests) == 3, "слот освобождается только через окно"

    scheduler.fire_next()
    assert len(transport.requests) == 4


def test_async_result_can_be_subscribed_after_settlement() -> None:
    result = AsyncResult()
    result.succeed(42)

    seen: list[Any] = []
    result.on_done(seen.append, lambda error: pytest.fail(f"неожиданная ошибка: {error}"))
    assert seen == [42]

    result.fail(RuntimeError("повторный провал игнорируется"))
    assert seen == [42]
    assert result.result_sync() == 42


def test_async_result_reports_error() -> None:
    result = AsyncResult()
    result.fail(ValueError("bad"))

    with pytest.raises(ValueError):
        result.result_sync()

    errors: list[BaseException] = []
    result.on_done(None, errors.append)
    assert [type(error) for error in errors] == [ValueError]
