"""Тесты сериализатора профиля.

Первые тесты — порт `src/misc/__tests__/jsonSerializer.test.ts` (7 штук), чтобы файл профиля
оставался совместимым с Electron-версией. `undefined` в оригинале превращается в явный тег, в
Python `None` — обычным `null`, поэтому часть проверок переписана на **чтение** тегов, которые
пишет оригинал: их обязан понимать наш декодер.
"""

from __future__ import annotations

import json

import pytest

from vk_desktop.core.json_serializer import deserialize_json, json_stringify, serialize_json


def round_trip(value: object) -> object:
    return deserialize_json(serialize_json(value))


def test_regular_json_values() -> None:
    value = {
        "text": "Hello",
        "count": 42,
        "enabled": True,
        "empty": None,
        "items": [1, "two", {"nested": False}],
    }
    assert round_trip(value) == value


def test_root_none_round_trips() -> None:
    assert serialize_json(None) == "null"
    assert round_trip(None) is None


def test_none_properties_and_array_elements() -> None:
    value = {
        "replyMessage": None,
        "nested": {"editing": None},
        "items": [None, None, {"value": None}],
    }
    assert round_trip(value) == value


def test_maps_and_sets() -> None:
    value = {"map": {1: "one", 2: "two"}, "set": {1, 2, 3}}
    assert round_trip(value) == value


def test_nested_maps_sets_and_none_values() -> None:
    value = {
        None: {1, None, 3},
        "nested": {"value": None, "object": {"replyMessage": None}},
    }
    assert round_trip(value) == value


def test_objects_containing_reserved_type_properties() -> None:
    value = {
        "_type": "map",
        "value": [["key", "value"]],
        "nested": {"_type": "undefined", "value": None},
        "custom": {"_type": "something-else"},
    }
    assert round_trip(value) == value


def test_escaped_objects_inside_collections() -> None:
    value = {
        "message": {
            "_type": "escaped-value",
            "value": {"_type": "set", "value": [1, None]},
        }
    }
    assert round_trip(value) == value


# --- чтение формата, который пишет Electron ------------------------------------------------


def test_decodes_undefined_tag_written_by_electron() -> None:
    assert deserialize_json('{"_type":"undefined"}') is None
    assert deserialize_json('{"_type":"undefined","value":null}') is None
    assert deserialize_json('{"a":{"_type":"undefined"}}') == {"a": None}
    assert deserialize_json('[{"_type":"undefined"},1]') == [None, 1]


def test_decodes_map_and_set_tags_with_typed_keys() -> None:
    assert deserialize_json('{"_type":"map","value":[["1","one"],[2,"two"]]}') == {
        "1": "one",
        2: "two",
    }
    assert deserialize_json('{"_type":"set","value":[1,null,"x"]}') == {1, None, "x"}


def test_unknown_type_tag_is_left_as_plain_object() -> None:
    decoded = deserialize_json('{"_type":"something-else","value":1}')
    assert decoded == {"_type": "something-else", "value": 1}


def test_set_with_composite_member_is_rejected() -> None:
    with pytest.raises(TypeError):
        deserialize_json('{"_type":"set","value":[[1,2]]}')


# --- детали формата, на которые опирается атомарная запись --------------------------------


def test_non_string_keys_get_map_tag() -> None:
    encoded = json.loads(serialize_json({2: "two"}))
    assert encoded == {"_type": "map", "value": [[2, "two"]]}


def test_set_serialization_is_byte_deterministic() -> None:
    members = {1, "a", None, "длинная строка", 3.5}
    first = serialize_json({"mixed": members})
    second = serialize_json({"mixed": set(reversed(sorted(members, key=repr)))})
    assert first == second


def test_json_stringify_is_compact_and_keeps_cyrillic() -> None:
    assert json_stringify({"code": 'return API.users.get({"user_ids":1});'}) == (
        '{"code":"return API.users.get({\\"user_ids\\":1});"}'
    )
    assert json_stringify({"name": "Пользователь"}) == '{"name":"Пользователь"}'
    assert json_stringify([1, None, True]) == "[1,null,true]"
