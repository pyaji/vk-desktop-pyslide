"""JSON: формат хранения профиля и генерация кода `execute`.

Две разные задачи, один модуль, чтобы не плодить «свои» варианты:

* `json_stringify` — эквивалент `JSON.stringify` из JS (без `\\uXXXX` для кириллицы, без пробелов).
  Используется генератором кода `execute` в `core.api`: VK парсит тело как скрипт на своём
  диалекте, и расхождение в экранировании меняет смысл запроса.
* `serialize_json` / `deserialize_json` — порт `misc/jsonSerializer.ts`: теги `{_type: map|set|…}`
  нужны потому, что в JSON нет ни словарей с нестроковыми ключами, ни множеств.

Отличие от оригинала (осознанное): в JS `undefined` в JSON теряется, поэтому оригинал кодирует его
тегом `{_type: 'undefined'}`. В Python `None` ↔ `null` работает штатно, поэтому при записи тег не
используется, а при чтении понимается (файлы, записанные Electron-оригиналом, читаются).
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

JSON_DUMPS_KWARGS: dict[str, Any] = {"ensure_ascii": False, "separators": (",", ":")}


def json_stringify(value: object) -> str:
    """`JSON.stringify(value)` — компактно и без экранирования нелатиницы."""
    return json.dumps(value, **JSON_DUMPS_KWARGS)


def _set_members(value: Iterable[object]) -> list[object]:
    """Порядок элементов множества в JSON семантически не определён, но обязан быть
    детерминированным: иначе файл профиля меняется при каждой записи, ведь итерация по
    множеству в Python зависит от хеша.
    """
    return sorted(value, key=lambda item: (type(item).__name__, repr(item)))


def _encode(value: Any) -> Any:
    if isinstance(value, dict):
        entries = [(key, _encode(item)) for key, item in value.items()]
        if "_type" in value:
            return {"_type": "escaped-value", "value": [list(entry) for entry in entries]}
        if all(isinstance(key, str) for key in value):
            return dict(entries)
        return {"_type": "map", "value": [list(entry) for entry in entries]}
    if isinstance(value, (set, frozenset)):
        return {"_type": "set", "value": [_encode(item) for item in _set_members(value)]}
    if isinstance(value, (list, tuple)):
        return [_encode(item) for item in value]
    return value


def serialize_json(value: object) -> str:
    """Сериализовать состояние в строку формата `jsonSerializer` оригинала."""
    return json.dumps(_encode(value), **JSON_DUMPS_KWARGS)


def _entries_to_dict(entries: list[Any]) -> dict[Any, Any]:
    result: dict[Any, Any] = {}
    for entry in entries:
        if not isinstance(entry, list) or len(entry) != 2:
            raise ValueError(f"ожидалась пара [key, value], получено {entry!r}")
        key, item = entry
        if isinstance(key, (list, dict)):
            raise ValueError(f"нельзя сделать ключом значение {key!r}")
        result[key] = item
    return result


def _pairs_hook(pairs: list[tuple[str, Any]]) -> Any:
    """Вызывается для каждого JSON-объекта снизу вверх, поэтому вложенные теги уже разобраны.

    Как и `reviver` оригинала, смотрим только на наличие ключа `_type`: `{_type: 'undefined'}`
    встречается и без `value`, а неизвестный `_type` оставляет объект обычным словарём.
    """
    payload = dict(pairs)
    tag = payload.get("_type")
    if not isinstance(tag, str):
        return payload
    raw = payload.get("value")
    if tag == "undefined":
        return None
    if tag in ("map", "escaped-value") and isinstance(raw, list):
        return _entries_to_dict(raw)
    if tag == "set" and isinstance(raw, list):
        for item in raw:
            if isinstance(item, (list, dict, set, frozenset)):
                raise TypeError("множество с составными элементами сериализатор не поддерживает")
        return set(raw)
    # Неизвестный `_type`: как в оригинале, объект остаётся обычным объектом.
    return payload


def deserialize_json(text: str) -> Any:
    """Разобрать строку формата `jsonSerializer`. Бросает `json.JSONDecodeError` битый JSON."""
    return json.loads(text, object_pairs_hook=_pairs_hook)
