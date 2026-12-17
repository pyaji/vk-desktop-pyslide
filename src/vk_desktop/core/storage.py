"""Хранилище состояния — порт `store/Storage.ts`.

`JsonStorage` = «дефолты + сохранённое» + запись на каждое изменение, как в оригинале. Формат
файла — `core.json_serializer` (Map/Set-теги), чтобы профиль читался обеими реализациями.

Два отличия от оригинала, оба намеренные:
* запись атомарная (временный файл + `os.replace`): обрыв питания на середине записи не должен
  превращать профиль в битый JSON, а в оригинале там обычный `writeFile`;
* `private=True` выставляет права 0600 — файлы с токенами (M3) не должны читаться другими
  пользователями машины.
"""

from __future__ import annotations

import contextlib
import logging
import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from .json_serializer import deserialize_json, serialize_json

logger = logging.getLogger(__name__)

State = dict[str, Any]


class StorageBackend(Protocol):
    """Чтение/запись строки. Возвращает `None`, если данных нет."""

    def read(self) -> str | None: ...

    def write(self, value: str) -> None: ...


class FilesystemStorageBackend:
    """Файл в каталоге профиля: атомарная запись, опционально режим 0600."""

    __slots__ = ("_path", "_private")

    def __init__(self, path: Path | str, *, private: bool = False) -> None:
        self._path = Path(path)
        self._private = private

    @property
    def path(self) -> Path:
        return self._path

    def read(self) -> str | None:
        try:
            return self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError as error:
            logger.warning("[Storage] не удалось прочитать %s: %s", self._path, error)
            return None

    def write(self, value: str) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            mode = 0o600 if self._private else 0o644
            fd, temporary = tempfile.mkstemp(
                dir=str(self._path.parent),
                prefix=f".{self._path.name}.",
                suffix=".tmp",
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(value)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.chmod(temporary, mode)
                os.replace(temporary, self._path)
            except BaseException:
                _silent_unlink(temporary)
                raise
        except OSError as error:
            logger.warning("[Storage] не удалось записать %s: %s", self._path, error)


def _silent_unlink(path: str) -> None:
    with contextlib.suppress(OSError):
        os.unlink(path)


class MemoryStorageBackend:
    """Для тестов и для временного состояния без диска."""

    __slots__ = ("_value",)

    def __init__(self, value: str | None = None) -> None:
        self._value = value

    @property
    def writes(self) -> int:
        return 0 if self._value is None else 1

    def read(self) -> str | None:
        return self._value

    def write(self, value: str) -> None:
        self._value = value


class JsonStorage:
    """`JsonStorage<T>`: одно состояние в одном бэкенде, сохранение на каждое изменение."""

    __slots__ = ("_backend", "_state")

    def __init__(self, backend: StorageBackend, defaults: Callable[[], State]) -> None:
        self._backend = backend
        saved: State = {}
        raw = backend.read()
        if raw is not None:
            try:
                loaded = deserialize_json(raw)
            except (ValueError, TypeError) as error:
                logger.warning(
                    "[Storage] битый JSON, используются значения по умолчанию: %s", error
                )
                loaded = None
            if isinstance(loaded, dict):
                saved = loaded
        self._state: State = {**defaults(), **saved}
        self.save()

    def get_state(self) -> State:
        return self._state

    def set_state(self, state: State) -> None:
        self._state = state
        self.save()

    def set(self, key: str, value: Any) -> None:
        self._state[key] = value
        self.save()

    def save(self) -> None:
        self._backend.write(serialize_json(self._state))
