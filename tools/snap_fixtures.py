"""Съёмка обезличенных фикстур VK API для тестов (PLAN.md §15.2).

Скрипт запускает человек один раз на своём аккаунте:

    .venv/bin/python -m tools.snap_fixtures --token … --peer 12345 --longpoll-wait 30 \\
        --query "привет"

Токен принимается только из аргумента или переменной `VK_FIXTURES_TOKEN` и на диск не пишется:
каждый файл перед записью проверяется на его вхождение (`ensure_clean`). Записывается только
обезличенное — `tools.redact.Redactor` один на весь запуск, иначе ссылки «беседа ↔ сообщение ↔
автор» между файлами разъедутся.

Вызываются только читающие методы: снимок не должен менять данные аккаунта. Писающие методы
(`messages.send`, `pin`, `edit`, …) исходят из ответов читающих — их фикстуры проверяются на
подставном транспорте в `tests/test_core_api.py`.

`messages.getLongPollHistory` приложение через API не вызывает (longpoll — прямой POST на сервер
из `Engine.ts`), поэтому события снимаются тем же POST'ом при `--longpoll-wait`. Ответы обычно
пустые: заставить VK прислать восемь разных типов событий по требованию нельзя, их фикстуры
пишутся руками по `contracts/IEngine.ts` в M5.

После запуска обязателен ручной `git diff` по `tests/fixtures/` (PLAN.md §15.2): обезличивание
намеренно не трогает незнакомые ключи, а всё, что оно не смогло разобрать, перечислено в
`manifest.json`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vk_desktop.core import constants
from vk_desktop.core.api import ApiClient, AsyncResult, Tokens
from vk_desktop.core.errors import ApiError, FetchError, MethodError
from vk_desktop.core.ratelimit import RateLimiter, SleepScheduler
from vk_desktop.core.transport import UrllibTransport
from vk_desktop.core.utils import to_url_params

from .redact import Redactor, strip_drops

TOKEN_ENV = "VK_FIXTURES_TOKEN"
DEFAULT_OUT = Path("tests/fixtures/vk")
HISTORY_PAGE_SIZE = 50
CONVERSATION_PAGE_SIZE = constants.CONVOS_PER_PAGE
#: Сколько бесед снимать целиком (история + сообщения по cmid).
DEFAULT_PEER_LIMIT = 3


class SecretLeakError(RuntimeError):
    """В обезличенный файл попал исходный токен — записывать такой файл нельзя."""


def ensure_clean(text: str, token: str) -> None:
    """Проверить, что секрет не просочился в текст (защита от новых полей в ответах VK)."""
    if token and token in text:
        raise SecretLeakError("в ответе API есть access_token — файл не записан")


def conversation_score(conversation: Mapping[str, Any]) -> tuple[int, int]:
    """Приоритет беседы для съёмки: чем интереснее последнее сообщение, тем выше.

    Тестам нужны вложения, пересылки, ответы, закрепление и статусы прочтения — снимаем в первую
    очередь беседы, где они уже есть, иначе снимок покажет только пустые диалоги.
    """
    message = conversation.get("in_last_message") or conversation.get("last_message") or {}
    attachments = message.get("attachments") or {}
    score = 0
    if attachments.get("fwd"):
        score += 8
    if attachments.get("reply"):
        score += 4
    if attachments.get("attachments"):
        score += 4
    if attachments.get("geo"):
        score += 2
    if attachments.get("keyboard"):
        score += 1
    if conversation.get("pinned_message"):
        score += 2
    if conversation.get("unread_count"):
        score += 1
    if message.get("is_marked") or message.get("read_state"):
        score += 1
    return (score, int(conversation.get("id") or 0))


def pick_peers(conversations: Iterable[Mapping[str, Any]], limit: int) -> list[int]:
    """Id бесед для съёмки истории, отсортированные по полезности для тестов."""
    ordered = sorted(conversations, key=conversation_score, reverse=True)
    return [int(item["id"]) for item in ordered[:limit] if item.get("id") is not None]


@dataclass
class Snapshot:
    """Один запуск съёмки: клиент, общее обезличивание, журнал вызовов."""

    client: ApiClient
    transport: UrllibTransport
    redactor: Redactor
    out: Path
    token: str
    lang: str
    dry_run: bool = False
    calls: list[dict[str, Any]] = field(default_factory=list)
    responses: dict[str, Any] = field(default_factory=dict)

    def call(
        self,
        name: str,
        method: str,
        params: Mapping[str, Any] | None = None,
        *,
        retries: int = 3,
    ) -> Any:
        """Вызвать метод и записать обезличенный ответ; ошибка — в `errors/<name>.json`."""
        if self.dry_run:
            print(f"[план] {method} {dict(params or {})}")
            return None
        try:
            value = self.client.fetch(method, params, retries=retries).result_sync()
        except MethodError as error:
            self._write(f"errors/{name}", {"error": error.api_error}, method, params)
            self.calls.append(
                {
                    "name": name,
                    "method": method,
                    "params": self._safe(params),
                    "error_code": error.code,
                }
            )
            print(f"[ошибка {error.code}] {method}: {error.message}")
            return None
        except ApiError as error:
            self.calls.append(
                {"name": name, "method": method, "params": self._safe(params), "error": str(error)}
            )
            print(f"[сбой] {method}: {error}")
            return None
        self.responses[name] = value
        self._write(name, value, method, params)
        return value

    def longpoll(self, credentials: Mapping[str, Any], wait_seconds: int) -> Any:
        """Один цикл longpoll тем же запросом, что и `Engine.ts`."""
        if self.dry_run:
            print(f"[план] longpoll act=a_check wait={wait_seconds}")
            return None
        body = to_url_params(
            {
                "key": credentials.get("key"),
                "ts": credentials.get("ts"),
                "pts": credentials.get("pts"),
                "mode": constants.LONGPOLL_MODE,
                "version": constants.LONGPOLL_VERSION,
                "wait": wait_seconds,
            }
        )
        result: AsyncResult = AsyncResult()

        def on_failure(reason: str) -> None:
            # Тот же вид ошибки, что поднимает `ApiClient` для сетевых сбоев.
            result.fail(FetchError("NetworkError", reason))

        self.transport.post(
            f"https://{credentials.get('server')}?act=a_check",
            body,
            {},
            (wait_seconds + 15) * 1000,
            lambda response: result.succeed(response),
            on_failure,
        )
        status, text = result.result_sync()
        payload: Any = json.loads(text)
        self._write("messages_get_long_poll_history", payload, "longpoll/act=a_check", {})
        self.calls.append(
            {
                "name": "messages_get_long_poll_history",
                "method": "longpoll/act=a_check",
                "status": status,
            }
        )
        return payload

    def manifest(self) -> dict[str, Any]:
        return {
            "comment": "Обезличенный снимок ответов VK; см. PLAN.md §15.2 и tools/snap_fixtures.py",
            "api_version": constants.API_VERSION,
            "app_version": constants.APP_VERSION,
            "lang": self.lang,
            "calls": self.calls,
            "redaction": self.redactor.report,
        }

    def write_manifest(self) -> None:
        if self.dry_run:
            return
        text = self._dump(self.manifest())
        ensure_clean(text, self.token)
        path = self.out / "manifest.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    # --- внутреннее ---------------------------------------------------------------------

    def _write(self, name: str, value: Any, method: str, params: Mapping[str, Any] | None) -> None:
        payload = strip_drops(self.redactor.redact(value))
        text = self._dump(payload)
        ensure_clean(text, self.token)
        path = self.out / f"{name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        self.calls.append(
            {"name": name, "method": method, "params": self._safe(params), "file": str(path.name)}
        )
        print(f"[ok] {method} → {path}")

    def _dump(self, value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=False) + "\n"

    def _safe(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        return dict(strip_drops(self.redactor.redact(dict(params or {}))))


def build_client(token: str, lang: str, *, read_captcha: bool) -> tuple[ApiClient, UrllibTransport]:
    """Клиент без Qt-цикла: блокирующий транспорт и планировщик, `result_sync()` работает."""
    transport = UrllibTransport()
    tokens = Tokens(access_token=token, messenger_token=token, exchange_token=token)
    scheduler = SleepScheduler()

    def solve_captcha(image: str, sid: str, answer: Any) -> None:
        if not read_captcha:
            answer(None)
            return
        print(f"Капча ({sid}): {image}", file=sys.stderr)
        answer(input("ключ капчи: ").strip() or None)

    client = ApiClient(
        transport,
        lambda: tokens,
        get_lang=lambda: lang,
        solve_captcha=solve_captcha if read_captcha else None,
        scheduler=scheduler,
        limiter=RateLimiter(scheduler=scheduler),
    )
    return client, transport


def capture(args: argparse.Namespace, token: str) -> int:
    """Полная последовательность съёмки; порядок вызовов важен (id берутся из предыдущих)."""
    if args.dry_run:
        print(
            "[план] шаги, которым нужны ответы предыдущих вызовов (вторая страница бесед, "
            "детали сообщений, getDiff, longpoll), появятся только в боевом запуске"
        )
    client, transport = build_client(token, args.lang, read_captcha=not args.no_captcha)
    snapshot = Snapshot(
        client=client,
        transport=transport,
        redactor=Redactor(),
        out=Path(args.out),
        token=token,
        lang=args.lang,
        dry_run=args.dry_run,
    )
    fields = constants.PEER_FIELDS

    # `users.get` без `user_ids` — текущий пользователь (так делает Auth.tsx:176 после логина).
    viewer = snapshot.call("users_get", "users.get", {"fields": fields})
    viewer_id = _viewer_id(viewer)

    conversations: list[dict[str, Any]] = []
    first = snapshot.call(
        "messages_get_conversations",
        "messages.getConversations",
        {"count": CONVERSATION_PAGE_SIZE, "extended": 1, "fields": fields},
    )
    conversations += _items(first)
    boundary = _minor_sort_id(conversations[-1] if conversations else None)
    if boundary is not None:
        second = snapshot.call(
            "messages_get_conversations_page2",
            "messages.getConversations",
            {
                "count": CONVERSATION_PAGE_SIZE,
                "extended": 1,
                "fields": fields,
                "start_from_minor_sort_id": boundary,
            },
        )
        conversations += _items(second)

    # Профили и сообщества списков бесед — то, чем `insertPeers` наполняет реестр peers.
    user_ids = _profile_ids(conversations, positive=True)
    if user_ids:
        snapshot.call(
            "users_get_by_ids",
            "users.get",
            {"user_ids": ",".join(str(item) for item in user_ids), "fields": fields},
        )
    group_ids = _profile_ids(conversations, positive=False)
    snapshot.call(
        "groups_get_by_id",
        "groups.getById",
        {"group_ids": ",".join(str(item) for item in group_ids) or "vk", "fields": fields},
    )

    peers = list(dict.fromkeys([*args.peer, *pick_peers(conversations, args.peer_limit)]))
    if peers:
        snapshot.call(
            "messages_get_conversations_by_id",
            "messages.getConversationsById",
            {
                "peer_ids": ",".join(str(peer) for peer in peers),
                "with_last_messages": 1,
                "extended": 1,
                "fields": fields,
            },
        )

    for index, peer in enumerate(peers):
        history = snapshot.call(
            f"messages_get_history_{index}",
            "messages.getHistory",
            {
                "peer_id": peer,
                "count": HISTORY_PAGE_SIZE,
                "offset": -1,
                "extended": 1,
                "fwd_extended": 1,
                "fields": fields,
            },
        )
        _capture_message_details(snapshot, peer, _items(history), index)

    longpoll = snapshot.call(
        "messages_get_long_poll_server",
        "messages.getLongPollServer",
        {"lp_version": constants.LONGPOLL_VERSION, "need_pts": 1},
    )
    if args.longpoll_wait and isinstance(longpoll, Mapping):
        snapshot.longpoll(longpoll, args.longpoll_wait)
    if isinstance(longpoll, Mapping) and longpoll.get("pts"):
        snapshot.call(
            "messages_get_diff",
            "messages.getDiff",
            {
                "lp_version": constants.LONGPOLL_VERSION,
                "from_version": int(longpoll["pts"]),
                "fields": fields,
                "extended_filters": "conversations,messages",
                "supported_types": "personal,managed_groups,unread,channels,business,archives",
                "conversations_limit": CONVERSATION_PAGE_SIZE,
            },
        )

    if args.query:
        snapshot.call(
            "messages_search",
            "messages.search",
            {"q": args.query, "count": 20, "extended": 1, "fields": fields},
        )
        snapshot.call(
            "messages_search_conversations",
            "messages.searchConversations",
            {"q": args.query, "count": 20, "extended": 1, "fields": fields},
        )
    if peers:
        snapshot.call(
            "photos_get_messages_upload_server",
            "photos.getMessagesUploadServer",
            {"peer_id": peers[0]},
        )
    if viewer_id is not None and not args.dry_run:
        print(f"[ok] снимок снят для viewer {viewer_id} (в фикстурах id отображён)")

    if args.error_samples:
        _capture_error_samples(snapshot, peers)

    snapshot.write_manifest()
    print(f"\nПроверьте `git diff -- {args.out}` и добавьте файлы в коммит (PLAN.md §15.2).")
    return 0


def _capture_message_details(
    snapshot: Snapshot, peer: int, messages: list[Any], index: int
) -> None:
    """Выгрузки по отдельным сообщениям: cmid, id для статусов прочтения, diff-content."""
    interesting = _pick_messages(messages)
    if not interesting:
        return
    cmids = ",".join(str(item["conversation_message_id"]) for item in interesting)
    snapshot.call(
        f"messages_get_by_conversation_message_id_{index}",
        "messages.getByConversationMessageId",
        {
            "peer_id": peer,
            "conversation_message_ids": cmids,
            "extended": 1,
            "fields": constants.PEER_FIELDS,
        },
    )
    first = interesting[0]
    snapshot.call(
        f"messages_get_message_read_peers_{index}",
        "messages.getMessageReadPeers",
        {
            "peer_id": peer,
            "cmid": int(first["conversation_message_id"]),
            "extended": 1,
            "fields": constants.PEER_FIELDS,
        },
    )
    payload = json.dumps(
        [
            {"peer_id": peer, "conversation_message_id": int(item["conversation_message_id"])}
            for item in interesting
        ],
        ensure_ascii=False,
    )
    snapshot.call(
        f"messages_get_diff_content_{index}",
        "messages.getDiffContent",
        {"conversation_messages": payload, "extended": 1, "fields": constants.PEER_FIELDS},
    )


def _capture_error_samples(snapshot: Snapshot, peers: list[int]) -> None:
    """Конверты ошибок: их формат — часть протокола, и он нигде не документирован.

    Возврат `failed`/`error` получают заведомо неверными аргументами; побочные эффектов нет,
    потому что вызовы читающие.
    """
    peer = peers[0] if peers else 1
    snapshot.call(
        "error_not_found",
        "messages.getByConversationMessageId",
        {
            "peer_id": peer,
            "conversation_message_ids": 2_000_000_000,
            "extended": 1,
            "fields": constants.PEER_FIELDS,
        },
    )
    snapshot.call(
        "error_param",
        "messages.getHistory",
        {
            "peer_id": -999_999_999_999,
            "count": 1,
            "extended": 1,
            "fwd_extended": 1,
            "fields": constants.PEER_FIELDS,
        },
    )
    snapshot.call(
        "error_pts",
        "messages.getDiff",
        {
            "lp_version": constants.LONGPOLL_VERSION,
            "from_version": -1,
            "fields": constants.PEER_FIELDS,
            "extended_filters": "all",
        },
    )


def _pick_messages(messages: list[Any]) -> list[dict[str, Any]]:
    """До трёх сообщений с интересными полями: вложения, пересылка, ответ, закреплённое."""
    scored = [
        item for item in messages if isinstance(item, dict) and item.get("conversation_message_id")
    ]
    scored.sort(
        key=lambda item: conversation_score({"in_last_message": item, "id": item.get("peer_id")}),
        reverse=True,
    )
    return scored[:3]


def _profile_ids(conversations: list[Any], *, positive: bool) -> list[int]:
    """До пяти id профилей (positive=True) или сообществ из ответов с extended=1."""
    found: list[int] = []
    for convo in conversations:
        if not isinstance(convo, Mapping):
            continue
        author = convo.get("in_last_message") or {}
        author_id = author.get("user_id") if isinstance(author, Mapping) else None
        candidates = [convo.get("id"), author_id]
        for value in candidates:
            if value is None:
                continue
            number = int(value)
            if (number > 0) is not positive or abs(number) in found or number == 0:
                continue
            found.append(abs(number))
    return found[:5]


def _items(value: Any) -> list[Any]:
    if isinstance(value, Mapping):
        items = value.get("items")
        if isinstance(items, list):
            return items
    return []


def _minor_sort_id(conversation: Any) -> int | None:
    if not isinstance(conversation, Mapping):
        return None
    message = conversation.get("in_last_message") or conversation.get("last_message") or {}
    value = message.get("minor_sort_id") if isinstance(message, Mapping) else None
    return int(value) if value is not None else None


def _viewer_id(viewer: Any) -> int | None:
    for item in _items(viewer):
        if isinstance(item, Mapping) and item.get("id"):
            return int(item["id"])
    return None


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0] if __doc__ else None)
    parser.add_argument(
        "--token", default=os.environ.get(TOKEN_ENV), help=f"access_token (или {TOKEN_ENV})"
    )
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="куда писать обезличенные фикстуры")
    parser.add_argument("--lang", default="ru", help="параметр lang для API")
    parser.add_argument(
        "--peer",
        type=int,
        action="append",
        default=[],
        help="дополнительный peer_id для съёмки истории (повторяемо)",
    )
    parser.add_argument(
        "--peer-limit", type=int, default=DEFAULT_PEER_LIMIT, help="сколько бесед снимать"
    )
    parser.add_argument("--query", default=None, help="строка для messages.search*")
    parser.add_argument(
        "--longpoll-wait",
        type=int,
        default=0,
        help="секунд ожидания одного цикла longpoll (0 — не снимать)",
    )
    parser.add_argument(
        "--error-samples",
        action="store_true",
        help="снять ещё и конверты ошибок заведомо неверными аргументами",
    )
    parser.add_argument(
        "--no-captcha", action="store_true", help="не спрашивать ключ капчи в терминале"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="только напечатать последовательность вызовов"
    )
    args = parser.parse_args(argv)
    if not args.token and not args.dry_run:
        parser.error(f"нужен токен: --token или переменная {TOKEN_ENV}")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        return capture(args, args.token or "")
    except SecretLeakError as error:
        print(f"[стоп] {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
