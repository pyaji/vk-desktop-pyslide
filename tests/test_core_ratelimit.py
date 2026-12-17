"""Тесты ограничителя — порт ожиданий `Semaphore.ts` (окно, очередь, передача слота)."""

from __future__ import annotations

from tests.fakes import FakeScheduler
from vk_desktop.core import constants
from vk_desktop.core.ratelimit import RateLimiter, TimerScheduler


def test_free_slots_run_inline_without_timer() -> None:
    scheduler = FakeScheduler()
    limiter = RateLimiter(capacity=2, scheduler=scheduler)
    calls: list[str] = []

    limiter.acquire(lambda: calls.append("a"))
    limiter.acquire(lambda: calls.append("b"))

    assert calls == ["a", "b"]
    assert scheduler.pending == []
    assert limiter.resources == 0


def test_slot_returns_only_after_window() -> None:
    scheduler = FakeScheduler()
    limiter = RateLimiter(capacity=1, scheduler=scheduler)
    calls: list[str] = []

    limiter.acquire(lambda: calls.append("first"))
    limiter.acquire(lambda: calls.append("queued"))
    assert calls == ["first"]
    assert limiter.waiting == 1

    limiter.release()
    assert scheduler.last_delay == constants.API_RATE_LIMIT_WINDOW_MS
    assert calls == ["first"], "слот ещё не вернулся — ожидающий не запущен"

    scheduler.fire_next()
    assert calls == ["first", "queued"]
    assert limiter.waiting == 0


def test_slot_is_transferred_to_waiter_without_growing_counter() -> None:
    scheduler = FakeScheduler()
    limiter = RateLimiter(capacity=1, scheduler=scheduler)
    calls: list[str] = []

    limiter.acquire(lambda: calls.append("first"))
    limiter.acquire(lambda: calls.append("second"))
    limiter.release()
    scheduler.fire_next()

    # Слот передан «вручную»: счётчик не вырос, иначе лимит разрешал бы 2 одновременно.
    assert calls == ["first", "second"]
    assert limiter.resources == 0
    assert limiter.waiting == 0


def test_release_without_waiters_restores_resource_once() -> None:
    scheduler = FakeScheduler()
    limiter = RateLimiter(capacity=2, scheduler=scheduler)
    calls: list[str] = []
    limiter.acquire(lambda: calls.append("a"))

    limiter.release()
    limiter.release()
    scheduler.fire_all()

    assert limiter.resources == 2
    limiter.acquire(lambda: calls.append("b"))
    limiter.acquire(lambda: calls.append("c"))
    limiter.acquire(lambda: calls.append("queued"))
    assert calls == ["a", "b", "c"]
    assert limiter.waiting == 1


def test_queue_is_fifo() -> None:
    scheduler = FakeScheduler()
    limiter = RateLimiter(capacity=1, scheduler=scheduler)
    order: list[int] = []

    limiter.acquire(lambda: order.append(0))
    for index in range(1, 4):
        limiter.acquire(lambda index=index: order.append(index))

    for _ in range(3):
        limiter.release()
        scheduler.fire_next()

    assert order == [0, 1, 2, 3]


def test_release_is_delayed_even_when_slot_free() -> None:
    """Смысл порта: быстрые ответы не превращают лимит в «сколько успел — столько и послал»."""
    scheduler = FakeScheduler()
    limiter = RateLimiter(capacity=1, scheduler=scheduler)
    calls: list[str] = []

    limiter.acquire(lambda: calls.append("a"))
    limiter.release()
    limiter.acquire(lambda: calls.append("b"))

    assert calls == ["a"]
    scheduler.fire_next()
    assert calls == ["a", "b"]


def test_timer_scheduler_defers_to_event_loop(qtbot: object) -> None:
    calls: list[int] = []
    TimerScheduler().call_later(0, lambda: calls.append(1))

    assert calls == [], "QTimer.singleShot не должен вызывать колбэк синхронно"
    qtbot.waitUntil(lambda: calls == [1], timeout=2000)  # type: ignore[attr-defined]


def test_default_capacity_is_three() -> None:
    limiter = RateLimiter(scheduler=FakeScheduler())
    assert limiter.resources == constants.API_RATE_LIMIT_CAPACITY == 3
