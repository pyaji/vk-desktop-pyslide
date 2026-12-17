"""Клиент VK API — порт `services/Api.ts` + `contracts/IApi.ts`.

Поведение, заимствованное у оригинала намеренно и до буквы (это недокументированный протокол, и
«улучшения» здесь стоят банов):

* лимит 3 запроса с окном 1000 мс (`core.ratelimit`), слот захватывается **до** отправки;
* ретраи: `retries + 1` попыток, задержка — экспонента 500·2^n со степенью ≤5 и equal jitter;
* ошибки 5 (перевыпустить messenger-токен), 6 (спать окно лимита), 14 (капча) сбрасывают счётчик
  попыток и пропускают backoff; остальные коды пробрасываются;
* пока один запрос «чинит» токен или ждёт капчу, остальные неудачные запросы ждут его исход
  (`globalErrorHandler` → `_Gate`), а не лезут в VK повторно;
* `fetch_many`/`fetch_parallel` собирают код `execute` теми же строками, что и оригинал.

Отличия от оригинала (все видны только в логах):
1. `FetchError('ServerError', …)` не переоборачивается в `NetworkError`: в JS это случается
   случайно — `Promise.reject` внутри `try` попадает в `catch` этого же метода, а `String(err)` от
   класса, не наследующего `Error`, даёт `[object Object]`.
2. Отмена запроса (`AbortSignal` в JS) появится вместе с `engine.py` (M5); пока таймаут обеспечивает
   транспорт.
3. Ожидающий шлюза запроса проваливается собственной ошибкой метода, а не причиной отказа
   `refresh` (в оригинале ожидающий получает rejection reason шлюза).

`AsyncResult` — общий для слоя примитив «одноразовый результат»: в отличие от сигналов Qt, слот
можно подключить и после завершения, что нужно хукам (`refresh_messenger_token`) и тестам.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from typing import Any, NamedTuple

from . import constants
from .errors import ExecuteError, FetchError, MethodError
from .json_serializer import json_stringify
from .ratelimit import RateLimiter, Scheduler, TimerScheduler
from .transport import Transport, TransportResponse
from .utils import backoff_delay_ms, to_url_params

#: Параметры метода: скаляры (str/int/float/bool) либо списки скаляров — `utils.scalar_to_str`.
Params = dict[str, Any]
#: Элемент батча: пара (метод, параметры) либо `None` вместо JS-`false`.
MethodCall = tuple[str, Params] | None

TokensProvider = Callable[[], "Tokens | None"]
RefreshHandler = Callable[[str], "AsyncResult"]
#: `solve_captcha(image_url, sid, answer)`; `answer(None)` — пользователь отменил.
CaptchaHandler = Callable[[str, str, Callable[[str | None], None]], None]
ContinueRetry = Callable[[bool, bool], None]


class Tokens(NamedTuple):
    """Токены текущего просмотрщика (порт `viewer` из `ViewersState`)."""

    access_token: str
    messenger_token: str
    exchange_token: str


class AsyncResult:
    """Одноразовый результат асинхронной операции: успех или ошибка."""

    __slots__ = ("_callbacks", "_error", "_state", "_value")

    def __init__(self) -> None:
        self._state = "pending"
        self._value: Any = None
        self._error: BaseException | None = None
        self._callbacks: list[
            tuple[Callable[[Any], None] | None, Callable[[BaseException], None] | None]
        ] = []

    @property
    def is_pending(self) -> bool:
        return self._state == "pending"

    def succeed(self, value: Any) -> None:
        """Завершить успешно. Повторные вызовы игнорируются — как повторный `resolve` промиса."""
        if not self.is_pending:
            return
        self._state = "ok"
        self._value = value
        self._notify()

    def fail(self, error: BaseException) -> None:
        """Завершить ошибкой. Повторные вызовы игнорируются."""
        if not self.is_pending:
            return
        self._state = "error"
        self._error = error
        self._notify()

    def on_done(
        self,
        on_ok: Callable[[Any], None] | None = None,
        on_error: Callable[[BaseException], None] | None = None,
    ) -> None:
        """Подписаться на исход; если он уже известен, колбэк вызывается сразу."""
        if self.is_pending:
            self._callbacks.append((on_ok, on_error))
            return
        self._invoke(on_ok, on_error)

    def result_sync(self) -> Any:
        """Значение или исключение — для синхронного транспорта (CLI). В GUI не вызывать."""
        if self.is_pending:
            raise RuntimeError("результат не готов: нужен синхронный транспорт и планировщик")
        if self._error is not None:
            raise self._error
        return self._value

    def _notify(self) -> None:
        callbacks, self._callbacks = self._callbacks, []
        for on_ok, on_error in callbacks:
            self._invoke(on_ok, on_error)

    def _invoke(
        self,
        on_ok: Callable[[Any], None] | None,
        on_error: Callable[[BaseException], None] | None,
    ) -> None:
        if self._state == "ok":
            if on_ok is not None:
                on_ok(self._value)
        elif on_error is not None:
            on_error(self._error or RuntimeError("провал без объекта ошибки"))


class _Gate:
    """Порт `globalErrorHandler`: исход «чинящего» запроса рассылается всем ожидающим."""

    __slots__ = ("_settled", "_waiters")

    def __init__(self) -> None:
        self._settled: bool | None = None
        self._waiters: list[Callable[[bool], None]] = []

    def wait(self, callback: Callable[[bool], None]) -> None:
        if self._settled is None:
            self._waiters.append(callback)
        else:
            callback(self._settled)

    def settle(self, ok: bool) -> None:
        if self._settled is not None:
            return
        self._settled = ok
        waiters, self._waiters = self._waiters, []
        for waiter in waiters:
            waiter(ok)


class _AttemptState:
    """Одно логическое состояние запроса: параметры (обогащаются капчей) и счётчик попыток."""

    __slots__ = ("attempts", "params", "use_messenger")

    def __init__(self, params: Params, use_messenger: bool) -> None:
        self.params = params
        self.use_messenger = use_messenger
        self.attempts = 0


class _Ok:
    """Обёртка разобранного ответа, чтобы не отличать `None`-ответ от ошибки."""

    __slots__ = ("value",)

    def __init__(self, value: Any) -> None:
        self.value = value


class ApiClient:
    """Точка входа в VK API. Зависимости внедряются конструктором, чтобы слой не знал про UI."""

    def __init__(
        self,
        transport: Transport,
        get_tokens: TokensProvider,
        *,
        set_messenger_token: Callable[[str], None] | None = None,
        on_logout: Callable[[], None] | None = None,
        refresh_messenger_token: RefreshHandler | None = None,
        solve_captcha: CaptchaHandler | None = None,
        get_lang: Callable[[], str] = lambda: "ru",
        scheduler: Scheduler | None = None,
        limiter: RateLimiter | None = None,
    ) -> None:
        self._transport = transport
        self._get_tokens = get_tokens
        self._set_messenger_token = set_messenger_token
        self._on_logout = on_logout
        self._refresh_messenger_token = refresh_messenger_token
        self._solve_captcha = solve_captcha
        self._get_lang = get_lang
        self._scheduler = scheduler or TimerScheduler()
        self._limiter = limiter or RateLimiter(scheduler=self._scheduler)
        self._global_handler: _Gate | None = None

    @property
    def limiter(self) -> RateLimiter:
        return self._limiter

    # --- публичный API ---------------------------------------------------------------------

    def fetch(
        self,
        method: str,
        params: Mapping[str, Any] | None = None,
        *,
        retries: int = 0,
        timeout_ms: int | None = None,
        messenger_token: bool | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> AsyncResult:
        """Вызвать метод; в `AsyncResult` придёт поле `response` ответа VK.

        `messenger_token=None` — «как в оригинале»: True для методов из
        `METHODS_WITH_OFFICIAL_TOKEN`, иначе False.
        """
        result = AsyncResult()
        use_messenger = (
            method in constants.METHODS_WITH_OFFICIAL_TOKEN
            if messenger_token is None
            else messenger_token
        )
        extra_headers = dict(headers or {})
        state = _AttemptState(dict(params or {}), use_messenger)

        def attempt() -> None:
            state.attempts += 1
            self._limiter.acquire(
                lambda: self._send(
                    state, method, timeout_ms, extra_headers, on_response, on_failure
                )
            )

        def on_response(response: TransportResponse) -> None:
            self._limiter.release()
            parsed = self._parse(response, method)
            if isinstance(parsed, _Ok):
                result.succeed(parsed.value)
                return
            retry(parsed)

        def on_failure(reason: str) -> None:
            self._limiter.release()
            retry(FetchError("NetworkError", reason))

        def retry(error: BaseException) -> None:
            def after_handling(reset_attempts: bool, skip_backoff: bool) -> None:
                if reset_attempts:
                    state.attempts = 0
                if state.attempts == retries + 1:
                    result.fail(error)
                    return
                if skip_backoff:
                    attempt()
                    return
                self._schedule(backoff_delay_ms(state.attempts), attempt)

            if isinstance(error, FetchError):
                # «Ошибку сети никак дополнительно не обрабатываем» — только backoff.
                after_handling(False, False)
            elif isinstance(error, MethodError | ExecuteError):
                self._handle_errors(error, state, after_handling, lambda: result.fail(error))
            else:  # нетипичная ошибка: пробрасываем, как `default: throw err`
                result.fail(error)

        attempt()
        return result

    def fetch_many(self, methods: Sequence[MethodCall], **options: Any) -> AsyncResult:
        """Последовательно выполнить батч через `execute` (порт `fetchMany`)."""
        items = list(methods)
        if not any(items):
            return _immediate([None] * len(items))
        calls = ["null" if not call else _api_call(call) for call in items]
        code = "\n".join(["return [", ",\n".join(calls), "];"])
        return self._execute(code, items, **options)

    def fetch_parallel(self, methods: Sequence[MethodCall], **options: Any) -> AsyncResult:
        """Параллельно выполнить батч через `execute` c `fork`/`wait` (порт `fetchParallel`)."""
        items = list(methods)
        if not any(items):
            return _immediate([None] * len(items))
        forks = [
            "" if not call else f"var m{index} = fork({_api_call(call)});"
            for index, call in enumerate(items)
        ]
        waits = [f"wait(m{index})" if call else "null" for index, call in enumerate(items)]
        code = "\n".join(["\n".join(forks), "return [", ",\n".join(waits), "];"])
        return self._execute(code, items, **options)

    # --- внутреннее ------------------------------------------------------------------------

    def _execute(self, code: str, items: Sequence[MethodCall], **options: Any) -> AsyncResult:
        if options.get("messenger_token") is None:
            options["messenger_token"] = any(
                call is not None and call[0] in constants.METHODS_WITH_OFFICIAL_TOKEN
                for call in items
            )
        return self.fetch("execute", {"code": code}, **options)

    def _send(
        self,
        state: _AttemptState,
        method: str,
        timeout_ms: int | None,
        headers: Mapping[str, str],
        on_response: Callable[[TransportResponse], None],
        on_failure: Callable[[str], None],
    ) -> None:
        tokens = self._get_tokens()
        token: str | None = None
        if tokens is not None:
            token = tokens.messenger_token if state.use_messenger else tokens.access_token
        body_params: Params = {
            "access_token": token,
            "v": constants.API_VERSION,
            "lang": self._get_lang(),
        }
        body_params.update(state.params)

        request_headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "X-User-Agent": constants.APP_USER_AGENT,
            **headers,
        }
        self._transport.post(
            constants.API_URL + method,
            to_url_params(body_params),
            request_headers,
            timeout_ms or constants.API_DEFAULT_TIMEOUT_MS,
            on_response,
            on_failure,
        )

    def _parse(self, response: TransportResponse, method: str) -> _Ok | BaseException:
        status, body = response
        if status != 200:
            return FetchError("ServerError", f"api responded with status {status}")
        try:
            payload = json.loads(body)
        except ValueError as error:
            return FetchError("NetworkError", f"api responded with invalid json: {error}")
        if not isinstance(payload, dict):
            return FetchError("ServerError", f"api responded with {type(payload).__name__}")
        if "error" in payload:
            error_payload = payload["error"]
            if not isinstance(error_payload, dict):
                return FetchError("ServerError", "error в ответе не объект")
            return MethodError(method, error_payload)
        if "execute_errors" in payload:
            errors = payload["execute_errors"]
            if not isinstance(errors, list) or not errors:
                return FetchError("ServerError", "api responded with empty execute_errors")
            return ExecuteError([item for item in errors if isinstance(item, dict)])
        return _Ok(payload.get("response"))

    def _handle_errors(
        self,
        error: MethodError | ExecuteError,
        state: _AttemptState,
        done: ContinueRetry,
        fail: Callable[[], None],
    ) -> None:
        """Порт `handleErrors`: `done(reset_attempts, skip_backoff)` либо `fail()`."""
        if self._global_handler is not None:
            gate = self._global_handler

            def on_gate(ok: bool) -> None:
                if ok:
                    done(True, True)
                else:
                    fail()

            gate.wait(on_gate)
            return

        payload = error.api_error if isinstance(error, MethodError) else error.first
        code = int(payload.get("error_code", 0))

        if code == constants.ERROR_SESSION_EXPIRED:  # сессия завершена/токен истёк
            self._handle_session_expired(error, state, done, fail)
        elif code == constants.ERROR_FLOOD:  # слишком много запросов в секунду
            self._schedule(constants.API_RATE_LIMIT_WINDOW_MS, lambda: done(True, True))
        elif code == constants.ERROR_CAPTCHA:
            self._handle_captcha(state, payload, done, fail)
        else:
            fail()

    def _handle_session_expired(
        self,
        error: MethodError | ExecuteError,
        state: _AttemptState,
        done: ContinueRetry,
        fail: Callable[[], None],
    ) -> None:
        tokens = self._get_tokens()
        if tokens is None or "access_token" in state.params:
            fail()
            return
        if not state.use_messenger or self._refresh_messenger_token is None:
            # Ошибка 5 на неофициальном токене: оригинал считает пользователя разлогиненным.
            if self._on_logout is not None:
                self._on_logout()
            fail()
            return

        gate = _Gate()
        self._global_handler = gate
        refresh = self._refresh_messenger_token(tokens.exchange_token)

        def on_ok(new_token: Any) -> None:
            self._global_handler = None
            if self._set_messenger_token is not None:
                self._set_messenger_token(str(new_token))
            gate.settle(True)
            done(True, True)

        def on_error(_exc: BaseException) -> None:
            self._global_handler = None
            if self._on_logout is not None:
                self._on_logout()
            gate.settle(False)
            fail()

        refresh.on_done(on_ok, on_error)

    def _handle_captcha(
        self,
        state: _AttemptState,
        payload: Mapping[str, Any],
        done: ContinueRetry,
        fail: Callable[[], None],
    ) -> None:
        image = payload.get("captcha_img")
        sid = payload.get("captcha_sid")
        gate = _Gate()
        self._global_handler = gate

        def finish(answered: bool) -> None:
            self._global_handler = None
            gate.settle(answered)
            if answered:
                done(True, True)
            else:
                fail()

        if not image or not sid or self._solve_captcha is None:
            finish(False)
            return

        def on_answer(key: str | None) -> None:
            if key:
                state.params["captcha_sid"] = str(sid)
                state.params["captcha_key"] = key
            finish(bool(key))

        self._solve_captcha(str(image), str(sid), on_answer)

    def _schedule(self, delay_ms: int, callback: Callable[[], None]) -> None:
        self._scheduler.call_later(delay_ms, callback)


def build_method(method: str, params: Params | None = None) -> MethodCall:
    """Порт `buildMethod` — для читаемости мест, где часть батча может отсутствовать."""
    return method, dict(params or {})


def _api_call(call: MethodCall) -> str:
    assert call is not None  # вызывающий код проверяет `if not call`
    method, params = call
    return f"API.{method}({json_stringify(params)})"


def _immediate(value: Any) -> AsyncResult:
    result = AsyncResult()
    result.succeed(value)
    return result
