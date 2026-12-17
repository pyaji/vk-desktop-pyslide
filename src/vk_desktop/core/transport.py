"""Транспорт HTTP для `core.api` — только `QNetworkAccessManager`.

Единственная причина выделить протокол `Transport` — тесты: `Api` обязан проверять транспорт,
`QNAMTransport` — единственный его боевой вариант (PLAN.md §6 «Вся сеть через QNetworkAccessManager,
асинхронно в GUI-потоке»). Никаких `requests`/`httpx` в приложении: второй стек сети означал бы
два набора таймаутов, пулов и прокси-настроек.

`UrllibTransport` — синхронный транспорт для CLI (`tools/`), ему не нужен событийный цикл.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from functools import partial
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from PySide6.QtCore import QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

#: Ответ транспорта: HTTP-статус и тело как текст (VK отдаёт JSON в utf-8).
TransportResponse = tuple[int, str]

OnSuccess = Callable[[TransportResponse], None]
OnFailure = Callable[[str], None]

FORM_CONTENT_TYPE = "application/x-www-form-urlencoded"


class Transport(Protocol):
    """`POST` с формой. Ровно один вызов `on_success` либо `on_failure`."""

    def post(
        self,
        url: str,
        body: str,
        headers: Mapping[str, str],
        timeout_ms: int,
        on_success: OnSuccess,
        on_failure: OnFailure,
    ) -> None: ...


class QNAMTransport:
    """Боевой транспорт приложения: асинхронный, только GUI-поток, таймаут — у запроса.

    Не-2xx ответы Qt считает успешными (`QNetworkReply.error() == NoError`), поэтому статус
    читается отдельно и уже в `Api` превращается в `FetchError('ServerError', …)`.
    """

    __slots__ = ("_manager",)

    def __init__(self, manager: QNetworkAccessManager | None = None) -> None:
        self._manager = manager or QNetworkAccessManager()

    def post(
        self,
        url: str,
        body: str,
        headers: Mapping[str, str],
        timeout_ms: int,
        on_success: OnSuccess,
        on_failure: OnFailure,
    ) -> None:
        request = QNetworkRequest(QUrl(url))
        request.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, FORM_CONTENT_TYPE)
        for name, value in headers.items():
            request.setRawHeader(name.encode("utf-8"), value.encode("utf-8"))
        request.setTransferTimeout(timeout_ms)

        reply = self._manager.post(request, body.encode("utf-8"))
        reply.finished.connect(partial(self._on_finished, reply, on_success, on_failure))

    def _on_finished(
        self,
        reply: QNetworkReply,
        on_success: OnSuccess,
        on_failure: OnFailure,
    ) -> None:
        try:
            error = reply.error()
            if error != QNetworkReply.NetworkError.NoError:
                # DNS/TLS/`Transfer timed out`: то, что в оригинале даёт NetworkError.
                on_failure(f"{error.name}: {reply.errorString()}")
                return
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            if status is None:
                on_failure("ответ без HTTP-статуса")
                return
            body = bytes(reply.readAll().data()).decode("utf-8", "replace")
            on_success((int(status), body))
        finally:
            reply.deleteLater()


class UrllibTransport:
    """Синхронный транспорт для CLI-снапшоттера: блокирует вызывающий поток, цикла Qt не требует."""

    __slots__ = ()

    def post(
        self,
        url: str,
        body: str,
        headers: Mapping[str, str],
        timeout_ms: int,
        on_success: OnSuccess,
        on_failure: OnFailure,
    ) -> None:
        # URL строится только из констант модуля, поэтому urlopen здесь допустим.
        request = Request(url, data=body.encode("utf-8"), method="POST")
        for name, value in headers.items():
            request.add_header(name, value)
        try:
            with urlopen(request, timeout=timeout_ms / 1000) as response:
                on_success((int(response.status), response.read().decode("utf-8", "replace")))
        except HTTPError as error:
            # Нестандартный статус — не сетевой сбой: решение о FetchError принимает Api.
            on_success((int(error.code), ""))
        except URLError as error:
            on_failure(f"{type(error).__name__}: {error.reason}")
