"""Тесты `core.storage` — слияние с дефолтами, битый файл, атомарная запись, права 0600."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from vk_desktop.core.json_serializer import deserialize_json, serialize_json
from vk_desktop.core.storage import FilesystemStorageBackend, JsonStorage, MemoryStorageBackend


def defaults() -> dict[str, object]:
    return {"token": None, "syncStatus": {"isSyncInProgress": True}, "theme": "dark"}


def load(raw: str | None) -> object:
    assert raw is not None
    return deserialize_json(raw)


def test_defaults_are_merged_with_saved_state() -> None:
    backend = MemoryStorageBackend(serialize_json({"token": "abc"}))
    storage = JsonStorage(backend, defaults)

    state = storage.get_state()
    assert state["token"] == "abc"
    assert state["theme"] == "dark"
    assert state["syncStatus"] == {"isSyncInProgress": True}


def test_state_is_saved_on_construction() -> None:
    backend = MemoryStorageBackend()
    JsonStorage(backend, defaults)

    assert load(backend.read())["theme"] == "dark"  # type: ignore[index]


def test_set_and_set_state_persist_immediately() -> None:
    backend = MemoryStorageBackend()
    storage = JsonStorage(backend, defaults)

    storage.set("theme", "light")
    assert load(backend.read())["theme"] == "light"  # type: ignore[index]

    storage.set_state({"a": 1})
    assert load(backend.read()) == {"a": 1}
    assert storage.get_state() == {"a": 1}


def test_corrupt_file_falls_back_to_defaults(caplog: pytest.LogCaptureFixture) -> None:
    storage = JsonStorage(MemoryStorageBackend("{ не json"), defaults)

    assert storage.get_state()["theme"] == "dark"
    assert storage.get_state()["token"] is None
    assert "битый JSON" in caplog.text


def test_non_object_file_falls_back_to_defaults() -> None:
    assert JsonStorage(MemoryStorageBackend("[1,2,3]"), defaults).get_state()["theme"] == "dark"


def test_complex_state_survives_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "profile.json"
    storage = JsonStorage(FilesystemStorageBackend(path), defaults)

    storage.set("unread", {1, 2, 3})
    storage.set("peerMap", {1: "one"})

    restored = JsonStorage(FilesystemStorageBackend(path), defaults)
    assert restored.get_state()["unread"] == {1, 2, 3}
    assert restored.get_state()["peerMap"] == {1: "one"}


def test_filesystem_backend_creates_dirs_and_leaves_no_temp_files(tmp_path: Path) -> None:
    path = tmp_path / "profiles" / "app.json"
    FilesystemStorageBackend(path).write('{"a":1}')

    assert json.loads(path.read_text(encoding="utf-8")) == {"a": 1}
    assert [item.name for item in path.parent.iterdir()] == ["app.json"]


def test_private_backend_restricts_permissions(tmp_path: Path) -> None:
    path = tmp_path / "accounts.json"
    FilesystemStorageBackend(path, private=True).write('{"token":"secret"}')

    mode = stat.S_IMODE(os.stat(path).st_mode)
    assert mode == 0o600, oct(mode)


def test_unreadable_file_is_reported_as_absent(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    path = tmp_path / "app.json"
    path.mkdir()  # каталог вместо файла: read() обязан вернуть None, а не уронить профиль

    assert FilesystemStorageBackend(path).read() is None
    assert "не удалось прочитать" in caplog.text


def test_failed_write_keeps_previous_content(tmp_path: Path) -> None:
    if os.geteuid() == 0:
        pytest.skip("права на каталог не мешают записи от имени root")

    path = tmp_path / "app.json"
    backend = FilesystemStorageBackend(path)
    backend.write('{"a":1}')

    os.chmod(tmp_path, 0o500)
    try:
        backend.write('{"a":2}')  # не должно бросать: о сбое сообщает лог
    finally:
        os.chmod(tmp_path, 0o700)

    assert json.loads(path.read_text(encoding="utf-8")) == {"a": 1}
    assert [item.name for item in tmp_path.iterdir()] == ["app.json"]
