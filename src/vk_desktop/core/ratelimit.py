"""Ограничитель запросов — порт `misc/Semaphore.ts`.

Оригинал — не «токен-бакет», а семафор с **отложенным освобождением**: слот возвращается только
через `window` мс после ответа, поэтому 3 запроса/сек получаются и на длинных, и на быстрых
запросах. Это поведение — часть сетевого профиля клиента (PLAN.md §12 «Бан/антиспам»), поэтому
переносится дословно, включая очередь ожидания FIFO и «передачу» слота ожидающему без увеличения
счётчика.

Всё «ожидание» идёт через `Scheduler`, чтобы в тестах часы были ручными, а в приложении —
`QTimer` в GUI-потоке.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from typing import Protocol

from PySide6.QtCore import QTimer

from . import constants

Callback = Callable[[], None]


class Scheduler(Protocol):
    """Отложенный вызов `callback` через `delay_ms`. Единственная точка зависимости от часов."""

    def call_later(self, delay_ms: int, callback: Callback) -> None: ...


class TimerScheduler:
    """Боевая реализация: `QTimer.singleShot` — значит, только из GUI-потока с запущенным циклом."""

    __slots__ = ()

    def call_later(self, delay_ms: int, callback: Callback) -> None:
        QTimer.singleShot(max(0, delay_ms), callback)


class SleepScheduler:
    """Блокирующий планировщик для скриптов без событийного цикла (`tools/`).

    Вызывает колбэк прямо здесь, после `time.sleep`, поэтому весь цикл ретраев `ApiClient`
    отрабатывает синхронно и `AsyncResult.result_sync()` можно вызывать сразу. В GUI не
    использовать: он блокирует поток.
    """

    __slots__ = ()

    def call_later(self, delay_ms: int, callback: Callback) -> None:
        if delay_ms > 0:
            time.sleep(delay_ms / 1000)
        callback()


class RateLimiter:
    """`Semaphore(capacity, window)`; `acquire` мгновенен, когда есть свободный слот."""

    __slots__ = ("_capacity", "_queue", "_resources", "_scheduler", "_window_ms")

    def __init__(
        self,
        capacity: int = constants.API_RATE_LIMIT_CAPACITY,
        window_ms: int = constants.API_RATE_LIMIT_WINDOW_MS,
        scheduler: Scheduler | None = None,
    ) -> None:
        self._capacity = capacity
        self._window_ms = window_ms
        self._scheduler = scheduler or TimerScheduler()
        self._resources = capacity
        self._queue: deque[Callback] = deque()

    @property
    def resources(self) -> int:
        return self._resources

    @property
    def waiting(self) -> int:
        return len(self._queue)

    def acquire(self, callback: Callback) -> None:
        """Вызвать `callback`, когда слот занят. Уже занятые слоты не перераспределяются."""
        if self._resources > 0:
            self._resources -= 1
            callback()
            return
        self._queue.append(callback)

    def release(self) -> None:
        """Освободить слот — но только через `window_ms` (порт `Semaphore.release`)."""
        self._scheduler.call_later(self._window_ms, self._release_now)

    def _release_now(self) -> None:
        if self._queue:
            next_job = self._queue.popleft()
            next_job()
            return
        if self._resources < self._capacity:
            self._resources += 1
