"""Обезличивание ответов VK перед коммитом в `tests/fixtures/`.

Фикстуры — реальные ответы настоящего аккаунта, поэтому в репозиторий они попадают только после
обезличивания (PLAN.md §15.2). Правила подобраны так, чтобы файл остался пригодным для тестов:
структура, типы, порядок ключей, длины текстов и вид идентификаторов сохраняются, меняются
только значения.

Три группы полей (списки — константы ниже):

* идентификаторы (`peer_id`, `user_id`, `photo_id`, …) → детерминированное отображение в
  синтетические id того же рода: положительные остаются положительными, id сообществ —
  отрицательными, беседы (≥ 2·10⁹) — в диапазоне бесед. Один и тот же исходный id всегда
  получает одно и то же значение, поэтому связи «сообщение ↔ беседа ↔ автор» сохраняются;
* тексты и имена → строки той же длины с сохранением пробелов, переводов строк и пунктуации,
  иначе ломаются тесты вёрстки и обрезки;
* ссылки на вложения и загрузочные URL → стабильные заглушки `https://stub.invalid/…`.

Токены, ключи, `hash`, телефоны и почты вырезаются целиком: восстановить их из фикстур нельзя,
а для тестов они бесполезны.

Неизвестные ключи рекурсируются без изменений, поэтому перед коммитом обязателен ручной
`git diff` (PLAN.md §15.2), а сводку подмен снапшоттер кладёт в `manifest.json`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from typing import Any

#: `peer_id` беседы = 2_000_000_000 + chat_id.
CHAT_ID_BOUNDARY = 2_000_000_000

#: Заглушки вместо реальных CDN-ссылок; домен зарезервирован RFC 2606.
STUB_ORIGIN = "https://stub.invalid"

#: Идентификаторы. Курсоры порядка (`major_id`, `minor_id`, `minor_sort_id`, `sort_id`) в список
#: не входят намеренно: их значения участвуют в сортировке и пагинации, и подмена переставила бы
#: сообщения в фикстуре. Времен́евые метки (`date`, `timestamp`, `ts`, `pts`) не меняются.
ID_KEYS = frozenset(
    {
        "admin_id",
        "album_id",
        "auth_id",
        "character_id",
        "approver_id",
        "app_id",
        "audio_id",
        "audio_message_id",
        "author_id",
        "board_id",
        "chat_id",
        "chat_settings_message_id",
        "conversation_id",
        "conversation_message_id",
        "created_by",
        "donut_owner_id",
        "folder_id",
        "from_app_id",
        "doc_id",
        "event_id",
        "from_id",
        "fwd_id",
        "group_id",
        "id",
        "ids",
        "incognito_id",
        "inviter_id",
        "last_conversation_message_id",
        "last_deleted_id",
        "last_message_id",
        "last_reaction_id",
        "local_id",
        "initiator_id",
        "invited_by_id",
        "list_id",
        "member_id",
        "message_id",
        "mid",
        "owner_id",
        "peer_id",
        "photo_id",
        "pid",
        "post_id",
        "product_id",
        "random_id",
        "reaction_id",
        "reply_message_id",
        "source_chat_local_id",
        "source_mid",
        "sender_id",
        "sticker_id",
        "to_id",
        "uid",
        "user_id",
        "video_id",
        "wall_id",
    }
)

#: Значения этих ключей — строки с вложенным JSON (часть полей longpoll приходит так).
JSON_STRING_KEYS = frozenset({"additional", "attachments", "keyboard", "reply", "source_message"})

#: Поля, вырезаемые целиком: секреты и персональные данные.
DROP_KEYS = frozenset(
    {
        "access_token",
        "email",
        "hash",
        "ip",
        "key",
        "manifest",
        "mobile_phone",
        "password",
        "phone",
        "secret",
        "session",
        "session_id",
        "signature",
        "sig",
        "sms_code",
        "user_agent",
    }
)

#: Ссылки, не попадающие под `URL_KEY_PATTERN`, но тоже уходящие в заглушку: `upload_url`
#: содержит одноразовый токен загрузки.
STUB_URL_KEYS = frozenset({"upload_url"})

#: Не-числовые идентификаторы: меняем только цифровые руны, сохраняя вид значения.
ID_STRING_KEYS = frozenset({"server"})

#: Имена людей/сообществ и заголовки бесед.
NAME_KEYS = frozenset({"first_name", "full_name", "last_name", "name", "title"})

#: Слаг-адреса: должны остаться валидным slugs, а не «User 1» с пробелом.
SLUG_KEYS = frozenset({"domain", "nickname", "screen_name"})

#: Текстовые поля: сохраняем длину и структуру пробелов.
TEXT_KEYS = frozenset({"body", "description", "message", "source_text", "subject", "text"})

#: Поля-ссылки: `url`, `url_100`, `photo_200`, `preview_photo`, `bytes`, …
URL_KEY_PATTERN = re.compile(r"^(url|photo|preview_photo|original_photo|thumb|src|bytes)(_\w+)?$")

GROUP_KINDS = frozenset({"group", "page"})

_ALPHABET = "абвгдежзиклмнопрстуфхцчшщэюя"
_DIGITS = re.compile(r"\d+")

#: Позиции идентификаторов в позиционных кортежах longpoll (`contracts/IEngine.ts`).
#: Индекс 0 — код события — не меняется. Неизвестный код целиком попадает в отчёт.
LONGPOLL_ID_POSITIONS: dict[int, tuple[int, ...]] = {
    4: (1,),  # [4, peer_id, {…}] — переименование беседы
    6: (1,),  # [6, user_id, {chated}]
    7: (1,),  # [7, message_id, {…}] — новое сообщение (старый формат)
    8: (1,),  # [8, message_id, flags, {…}]
    9: (1,),  # [9, peer_id] — печатает
    61: (1,),  # [61, peer_id] — перестал печатать
    62: (1,),  # [62, peer_id | flags] — в сети
    63: (1,),  # [63, peer_id | flags] — не в сети
    10001: (1, 3, 4),
    10002: (1, 3, 4),  # [10002, cmid, flags, peer_id, message_id]
    10003: (1, 3),  # [10003, cmid, flags, peer_id?]
    10004: (1, 3, 4, 9, 10),  # [10004, cmid, flags, minor_id, peer_id, ts, text, …]
    10005: (1, 3, 9, 10),
    10013: (1,),
    10018: (1, 3, 4),
}

#: Индекс текстового поля в «полных» обновлениях сообщения.
_LONGPOLL_TEXT_INDEX = 6


class _Drop:
    """Маркер вырезанного поля; `strip_drops` удаляет такие значения."""

    def __repr__(self) -> str:  # pragma: no cover - только для отладки
        return "<drop>"


DROP = _Drop()


def synthetic_text(value: str) -> str:
    """Строка той же длины: буквы → буквы фиксированного алфавита, остальное сохраняется.

    Замена зависит от позиции символа, а не от случайности, поэтому повторный снимок даёт
    побайтово тот же файл. Длины слов сохраняются — на этом держатся тесты вёрстки.
    """
    letters = [char for char in value if char.isalpha()]
    rotation = _rotation(len(letters))
    result: list[str] = []
    index = 0
    for char in value:
        if char.isalpha():
            replacement = rotation[index % len(rotation)]
            result.append(replacement.upper() if char.isupper() else replacement)
            index += 1
        else:
            result.append(char)
    return "".join(result)


def _rotation(seed: int) -> str:
    shift = seed % len(_ALPHABET)
    return _ALPHABET[shift:] + _ALPHABET[:shift]


class Redactor:
    """Детерминированное обезличивание дерева ответа VK.

    Один экземпляр = один снимок: отображения id, имён и ссылок общие для всех файлов, иначе
    связи между фикстурами (`peer_id` в списке бесед и в истории) разъедутся.
    """

    def __init__(self) -> None:
        self._ids: dict[int, int] = {}
        self._positive = 0
        self._negative = 0
        self._chats = 0
        self._urls: dict[str, str] = {}
        self._names: dict[str, str] = {}
        self._named_users = 0
        self._named_groups = 0
        self._unparsed_json: list[str] = []
        self._unknown_longpoll_codes: list[str] = []

    # --- публичная часть ----------------------------------------------------------------

    def redact(self, value: Any, *, key: str | None = None) -> Any:
        """Обезличить значение с учётом имени ключа, которому оно принадлежит."""
        if key is not None and key in DROP_KEYS:
            return DROP
        if isinstance(value, dict):
            return self._redact_dict(value)
        if isinstance(value, list):
            return self._redact_list(value, key)
        if key in ID_KEYS or key in ID_STRING_KEYS:
            return self.map_id(value)
        if key in STUB_URL_KEYS and isinstance(value, str):
            return self._url(value)
        if key in TEXT_KEYS and isinstance(value, str):
            return synthetic_text(value)
        if key in NAME_KEYS and isinstance(value, str):
            return self._name(value)
        if key in SLUG_KEYS and isinstance(value, str):
            return self._slug(value)
        if isinstance(value, str) and key is not None and URL_KEY_PATTERN.match(key):
            return self._url(value)
        if key in JSON_STRING_KEYS and isinstance(value, str):
            return self._redact_json_string(value)
        return value

    def map_id(self, value: Any) -> Any:
        """Отобразить идентификатор (или список идентификаторов) в синтетический того же рода."""
        if isinstance(value, bool) or value is None:
            return value
        if isinstance(value, int):
            return self._map_int_id(value)
        if isinstance(value, str):
            # `conversation_id` вида "123456s2": цифры меняем, префикс и суффикс бережём.
            return _DIGITS.sub(lambda match: str(self._map_int_id(int(match.group()))), value)
        if isinstance(value, list):
            return [self.map_id(item) for item in value]
        return value

    def longpoll_updates(self, updates: Iterable[Any]) -> list[Any]:
        """Обезличить `updates`/`history` longpoll.

        Событие — позиционный кортеж, имён ключей в нём нет, поэтому позиции задаются кодом
        события. Неизвестный код остаётся как есть и попадает в отчёт: его обязан разобрать
        человек при ревью диффа.
        """
        result: list[Any] = []
        for update in updates:
            if not isinstance(update, list) or not update:
                result.append(update)
                continue
            code = update[0] if isinstance(update[0], int) else None
            positions = LONGPOLL_ID_POSITIONS.get(code) if code is not None else None
            if code is None or positions is None:
                self._unknown_longpoll_codes.append(str(update[0]))
                result.append(update)
                continue
            event = list(update)
            for index in positions:
                if index < len(event):
                    event[index] = self.map_id(event[index])
            for index in (7, 8):  # словари `additional` и `attachments`
                if index < len(event) and isinstance(event[index], dict):
                    event[index] = self._redact_dict(event[index])
            if len(event) > _LONGPOLL_TEXT_INDEX and isinstance(event[_LONGPOLL_TEXT_INDEX], str):
                event[_LONGPOLL_TEXT_INDEX] = synthetic_text(event[_LONGPOLL_TEXT_INDEX])
            result.append(event)
        return result

    @property
    def report(self) -> dict[str, Any]:
        """Сводка подмен для `manifest.json`."""
        return {
            "ids": {
                "positive": self._positive,
                "negative": self._negative,
                "chats": self._chats,
                "total": len(self._ids),
            },
            "names": len(self._names),
            "urls": len(self._urls),
            "unparsed_json_samples": sorted(set(self._unparsed_json)),
            "unknown_longpoll_codes": sorted(set(self._unknown_longpoll_codes)),
        }

    # --- внутренняя часть ---------------------------------------------------------------

    def _redact_dict(self, value: dict[str, Any]) -> dict[str, Any]:
        is_group = value.get("type") in GROUP_KINDS
        result: dict[str, Any] = {}
        for key, item in value.items():
            if key in DROP_KEYS:
                continue
            if key in NAME_KEYS and isinstance(item, str):
                result[key] = self._name(item, group=is_group)
                continue
            if key in SLUG_KEYS and isinstance(item, str):
                result[key] = self._slug(item, group=is_group)
                continue
            result[key] = self.redact(item, key=key)
        return result

    def _redact_list(self, value: list[Any], key: str | None) -> list[Any]:
        if key in {"updates", "history"}:
            return self.longpoll_updates(value)
        if key in ID_KEYS:
            return [self.map_id(item) for item in value]
        if key in TEXT_KEYS:
            return [synthetic_text(item) if isinstance(item, str) else item for item in value]
        return [self.redact(item, key=key) for item in value]

    def _redact_json_string(self, value: str) -> str:
        """VK носит часть полей longpoll JSON-строками — их тоже надо обезличить."""
        if not value:
            return value
        if value[0] not in "[{":
            return synthetic_text(value)
        try:
            parsed = json.loads(value)
        except ValueError:
            self._unparsed_json.append(value[:40])
            return synthetic_text(value)
        return json.dumps(self.redact(parsed), ensure_ascii=False, separators=(",", ":"))

    def _map_int_id(self, value: int) -> int:
        known = self._ids.get(value)
        if known is not None:
            return known
        if value < 0:
            self._negative += 1
            mapped = -(10_000_000 + self._negative)
        elif value >= CHAT_ID_BOUNDARY:
            self._chats += 1
            mapped = CHAT_ID_BOUNDARY + 10_000 + self._chats
        else:
            self._positive += 1
            mapped = 10_000_000 + self._positive
        self._ids[value] = mapped
        return mapped

    def _name(self, value: str, *, group: bool = False) -> str:
        cached = self._names.get(value)
        if cached is not None:
            return cached
        if group:
            self._named_groups += 1
            mapped = f"Group {self._named_groups}"
        else:
            self._named_users += 1
            mapped = f"User {self._named_users}"
        self._names[value] = mapped
        return mapped

    def _slug(self, value: str, *, group: bool = False) -> str:
        cached = self._names.get(value)
        if cached is not None:
            return cached
        prefix = "group" if group else "user"
        mapped = f"{prefix}{len(self._names) + 1}"
        self._names[value] = mapped
        return mapped

    def _url(self, value: str) -> str:
        cached = self._urls.get(value)
        if cached is not None:
            return cached
        match = re.search(r"\.(\w{2,4})(?:\?|$)", value)
        extension = f".{match.group(1)}" if match else ""
        mapped = f"{STUB_ORIGIN}/a{len(self._urls) + 1}{extension}"
        self._urls[value] = mapped
        return mapped


def strip_drops(value: Any) -> Any:
    """Убрать из дерева значения-маркеры вырезанных полей."""
    if isinstance(value, dict):
        return {key: strip_drops(item) for key, item in value.items() if item is not DROP}
    if isinstance(value, list):
        return [strip_drops(item) for item in value if item is not DROP]
    return value


def redact_document(value: Any) -> Any:
    """Обезличить один ответ «наивно»: своим отображением, без общего состояния снимка.

    Нужна только тестам; снапшоттер держит один `Redactor` на весь запуск.
    """
    return strip_drops(Redactor().redact(value))
