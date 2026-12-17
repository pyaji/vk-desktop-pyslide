"""Тесты обезличивания фикстур (PLAN.md §15.2).

Фикстуры — ответы реального аккаунта, поэтому правила `tools/redact.py` важны не меньше кода
приложения: они определяют, что именно утечёт в публичный репозиторий. Проверяем три свойства:
секретов не остаётся, связи между файлами сохраняются, файлы остаются пригодными для тестов
(длины текстов, вид id, позиции в кортежах longpoll).
"""

from __future__ import annotations

import json
import re

import pytest

from tools.redact import (
    CHAT_ID_BOUNDARY,
    STUB_ORIGIN,
    Redactor,
    redact_document,
    strip_drops,
    synthetic_text,
)
from tools.snap_fixtures import SecretLeakError, conversation_score, ensure_clean, pick_peers


def test_ids_keep_kind_and_are_stable() -> None:
    redactor = Redactor()
    user = redactor.map_id(123456)
    group = redactor.map_id(-123456)
    chat = redactor.map_id(CHAT_ID_BOUNDARY + 7)

    assert user > 0 and group < 0
    assert chat >= CHAT_ID_BOUNDARY
    # Один и тот же id всегда получает одно и то же значение — иначе связи в фикстурах разъедутся.
    assert redactor.map_id(123456) == user
    assert redactor.map_id([123456, -123456, CHAT_ID_BOUNDARY + 7]) == [user, group, chat]
    assert redactor.report["ids"] == {"positive": 1, "negative": 1, "chats": 1, "total": 3}


def test_string_ids_keep_their_shape() -> None:
    redactor = Redactor()
    mapped = redactor.map_id("123456s2")

    # Вид `"<число>s<число>"` сохраняется, иначе `Engine` не разберёт `conversation_id`.
    assert re.fullmatch(r"\d+s\d+", mapped) and mapped != "123456s2"
    assert redactor.map_id("server:98765") == f"server:{redactor.map_id(98765)}"


def test_server_field_keeps_host_and_loses_real_ids() -> None:
    redacted = redact_document({"server": "lp.vk.com/213/123456789-987"})

    assert redacted["server"].startswith("lp.vk.com/")
    assert "123456789" not in redacted["server"]
    assert "-" in redacted["server"]


def test_synthetic_text_keeps_length_and_punctuation() -> None:
    source = "Привет, мир!\nВторая строка — 123 "
    result = synthetic_text(source)

    assert len(result) == len(source)
    assert result != source
    assert [char for char in result if not char.isalpha()] == [
        char for char in source if not char.isalpha()
    ]
    # Детерминизм: повторный снимок даёт побайтово тот же файл.
    assert synthetic_text(source) == result


def test_names_become_numbered_and_groups_stay_groups() -> None:
    redactor = Redactor()
    people = redactor.redact({"first_name": "Иван", "last_name": "Петров", "screen_name": "vanua"})
    communities = redactor.redact({"name": "Клуб друзей", "type": "group", "domain": "club1"})

    assert people == {"first_name": "User 1", "last_name": "User 2", "screen_name": "user3"}
    assert communities["name"] == "Group 1"
    assert communities["domain"] == "group5"
    # Тот же человек в другом файле получает то же имя.
    assert redactor.redact({"first_name": "Иван"})["first_name"] == "User 1"


def test_attachment_urls_become_stable_stubs() -> None:
    redactor = Redactor()
    first = redactor.redact({"url": "https://cdn.vk.com/x/photo_100.jpg?token=abc"})
    second = redactor.redact({"url": "https://cdn.vk.com/x/photo_100.jpg?token=abc"})
    other = redactor.redact(
        {"photo_200": "https://cdn.vk.com/y.png", "upload_url": "https://p/upload.php?k=1"}
    )

    assert first == {"url": f"{STUB_ORIGIN}/a1.jpg"} == second
    assert other["photo_200"] == f"{STUB_ORIGIN}/a2.png"
    assert other["upload_url"] == f"{STUB_ORIGIN}/a3.php"
    assert redactor.report["urls"] == 3


def test_secrets_are_removed_whole() -> None:
    redacted = redact_document(
        {
            "access_token": "s",
            "email": "a@b.c",
            "phone": "+79991234567",
            "hash": "deadbeef",
            "key": "longpoll-key",
            "user_agent": "Mozilla/5.0",
            "response": {"access_token": "s", "id": 1, "items": [{"hash": "x", "id": 2}]},
        }
    )

    assert redacted == {"response": {"id": 10_000_001, "items": [{"id": 10_000_002}]}}


def test_json_string_fields_are_redacted_in_place() -> None:
    payload = {"additional": json.dumps({"reply": {"mid": 5, "text": "привет"}})}
    redacted = redact_document(payload)
    inner = json.loads(redacted["additional"])

    assert inner["reply"]["mid"] == 10_000_001
    assert len(inner["reply"]["text"]) == len("привет")
    assert "привет" not in redacted["additional"]


def test_broken_json_string_falls_back_to_text_and_is_reported() -> None:
    redactor = Redactor()
    value = '[{"mid":'
    result = redactor.redact(value, key="additional")

    assert result == synthetic_text(value)
    assert redactor.report["unparsed_json_samples"] == [value]


def test_longpoll_tuples_keep_positions() -> None:
    redactor = Redactor()
    updates = redactor.longpoll_updates(
        [
            [10002, 777, 3, CHAT_ID_BOUNDARY + 7, 4242],
            [10, 5],
        ]
    )

    cmid, flags, peer, message = updates[0][1], updates[0][2], updates[0][3], updates[0][4]
    assert updates[0][0] == 10002
    assert flags == 3  # флаги — не идентификатор
    assert cmid != 777 and peer != CHAT_ID_BOUNDARY + 7 and message != 4242
    assert updates[1] == [10, 5]
    # Неизвестный код не «чинится» молча, а уходит в отчёт на ручное исследование.
    assert redactor.report["unknown_longpoll_codes"] == ["10"]


def test_longpoll_message_event_loses_text_and_nested_ids() -> None:
    redactor = Redactor()
    additional = json.dumps({"mid": 5})
    event = redactor.longpoll_updates(
        [
            [
                10004,
                777,
                5,
                424242,
                CHAT_ID_BOUNDARY + 7,
                1_700_000_000,
                "текст сообщения",
                {"reply": additional, "source_mid": 999},
                {"attachments": '[("photo1_2", {})]'},
                88888888,
                4242,
                0,
            ]
        ]
    )[0]

    assert event[0] == 10004
    assert event[1] != 777
    assert event[3] != 424242
    assert event[4] >= CHAT_ID_BOUNDARY
    assert len(event[6]) == len("текст сообщения") and "текст" not in event[6]
    assert json.loads(event[7]["reply"])["mid"] == redactor.map_id(5)
    assert event[7]["source_mid"] == redactor.map_id(999)
    assert "photo1_2" not in json.dumps(event[8], ensure_ascii=False)
    assert event[9] != 88888888 and event[10] != 4242


def test_message_text_lists_keep_length() -> None:
    redacted = redact_document({"items": [{"text": ["одно сообщение", "другое"]}]})

    assert [len(item) for item in redacted["items"][0]["text"]] == [
        len("одно сообщение"),
        len("другое"),
    ]


def test_unknown_key_is_left_for_human_review() -> None:
    # Ключ не из списков: значение остаётся как есть — поэтому и нужен ручной git diff (PLAN §15.2).
    assert redact_document({"novel_field": "значение"}) == {"novel_field": "значение"}


def test_snapshotter_aborts_when_token_leaks() -> None:
    with pytest.raises(SecretLeakError):
        ensure_clean('{"user_agent": "token-abc"}', "token-abc")
    ensure_clean('{"id": 1}', "token-abc")


def test_interesting_conversations_are_snapshotted_first() -> None:
    plain = {"id": 1, "in_last_message": {"user_id": 1, "text": "ок"}}
    rich = {
        "id": 2,
        "pinned_message": {"id": 9},
        "in_last_message": {
            "user_id": 1,
            "text": "смотри что",
            "attachments": {"fwd": [{"id": 1}], "attachments": [{"photo": {}}]},
        },
    }

    assert conversation_score(rich) > conversation_score(plain)
    assert pick_peers([plain, rich], limit=1) == [2]
    assert pick_peers([plain, rich], limit=5) == [2, 1]


def test_strip_drops_removes_markers_only_in_containers() -> None:
    redactor = Redactor()
    value = redactor.redact({"items": [{"id": 1, "hash": "x"}], "hash": "y"})

    assert strip_drops(value) == {"items": [{"id": 10_000_001}]}
