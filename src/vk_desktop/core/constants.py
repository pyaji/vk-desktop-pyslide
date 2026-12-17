"""Протокольные константы — единственный источник (PLAN.md §10.8).

Сверяется с `../vk-desktop/src/misc/constants.ts`, `src/services/Api.ts`,
`src/services/Auth.ts`, `src/services/contracts/IApi.ts`. При расхождении поведения эталон —
поведение собранного оригинала, поэтому значения переносятся дословно, «подсмотренные» из
оригинала секреты приложения остаются секретами приложения.
"""

from __future__ import annotations

# --- Идентичность клиента ---------------------------------------------------------------

#: Версия приложения в User-Agent. Специально не совпадает с `vk_desktop.__version__`:
#: оригинал шлёт `VKDesktop/1.0.0-alpha.0`, и это часть его сетевого профиля (§12 «Бан/антиспам»).
#: Менять только вместе с апстримом.
APP_VERSION = "1.0.0-alpha.0"
APP_USER_AGENT = f"VKDesktop/{APP_VERSION}"

#: `https://api.vk.com/method/<method>` — тело POST в form-urlencoded.
API_URL = "https://api.vk.com/method/"
#: Версия API VK, транслируется в каждом запросе как `v` (`IApi.VERSION`).
API_VERSION = "5.238"
#: Таймаут одного запроса, мс (`API_DEFAULT_FETCH_TIMEOUT`).
API_DEFAULT_TIMEOUT_MS = 20_000
#: Минимальная задержка ретрая, мс (`API_MIN_RETRY_DELAY`).
API_MIN_RETRY_DELAY_MS = 500
#: Степень экспоненциальной задержки ограничена сверху (`Math.min(attempts-1, 5)`).
API_MAX_BACKOFF_EXPONENT = 5
#: Размер окна лимита запросов, мс (`API_RATE_LIMIT_WINDOW`).
API_RATE_LIMIT_WINDOW_MS = 1_000
#: Пропускная способность: одновременно не более N запросов, освобождение — через `window` мс
#: после ответа (порт `misc/Semaphore.ts`).
API_RATE_LIMIT_CAPACITY = 3

# --- Приложения VK Messenger (порт `services/Auth.ts`) ---------------------------------

#: Версия longpoll-протокола (`IEngine.VERSION`); приходит в `mode`/`version` запроса к серверу.
LONGPOLL_VERSION = 21

#: Флаг `mode` запроса к longpoll-серверу (`Engine.ts ENGINE_MODE): кладжи, расширенные события,
#: pts, random_id, бизнес-уведомления и поддержка @online в marked_users.
LONGPOLL_MODE = (1 << 1) | (1 << 3) | (1 << 5) | (1 << 7) | (1 << 9) | (1 << 10)

MESSENGER_APP_ID = 51_453_752
# Публичный секрет клиента VK Messenger: есть в апстриме, тайной не является.
MESSENGER_APP_SECRET = "4UyuCUsdK8pVCNoeQuGi"
#: Максимальные доступные скоупы: friends, photos, audio, video, stories, messages, wall,
#: docs, groups, stats.
MESSENGER_APP_SCOPE = 1_454_174

#: Методы, которые оригинал всегда вызывает официальным (messenger) токеном
#: (`METHODS_TO_BE_FETCHED_WITH_OFFICIAL_TOKEN`).
METHODS_WITH_OFFICIAL_TOKEN: frozenset[str] = frozenset(
    {
        "messages.getConversations",
        "messages.getDiffContent",
        "messages.getDiff",
        "account.setSilenceMode",
        "account.ban",
        "account.unban",
        "messages.archiveConversation",
        "messages.unarchiveConversation",
        "messages.markAsUnreadConversation",
        "messages.pinConversation",
        "messages.unpinConversation",
        "messages.getMessageReadPeers",
        "messages.markAsPlayed",
        "messages.recogniseAudioMessage",
    }
)

# --- Ключи ответов API ------------------------------------------------------------------

#: Завершена сессия / истёк токен → обновить messenger-токен.
ERROR_SESSION_EXPIRED = 5
#: Слишком много запросов в секунду → подождать окно лимита и повторить.
ERROR_FLOOD = 6
#: Капча → запросить ответ у пользователя.
ERROR_CAPTCHA = 14
#: Наблюдаемые, но не обработанные в оригинале (TODO в `Api.handleErrors`).
ERROR_FLOOD_SIMILAR = 9
ERROR_INTERNAL = 10
ERROR_METHOD_RATE_LIMIT = 29
ERROR_SECTION_DISABLED = 43

# --- Пагинация и лимиты UI (порт `misc/constants.ts`) -----------------------------------

CONVOS_PER_PAGE = 20
MAX_PINNED_CONVOS = 5
MAX_MESSAGE_ATTACHES = 10
INTEGER_BOUNDARY = (2**31) - 1
#: Сколько миллисекунд «печатает» считается активным (`TYPING_DURATION` в handleEngineUpdates).
TYPING_DURATION_MS = 5_000

#: Поля профиля для списков (`PEER_FIELDS`).
PEER_FIELDS = ",".join(
    [
        "first_name_acc",
        "last_name_acc",
        "photo_50",
        "photo_100",
        "sex",
        "members_count",
        "online_info",
        "blacklisted_by_me",
        "is_messages_blocked",
    ]
)
PEER_USER_EXTRA_FIELDS = ",".join(
    [
        "first_name_acc",
        "last_name_acc",
        "photo_50",
        "photo_100",
        "photo_200",
        "crop_photo",
        "sex",
        "online_info",
        "screen_name",
        "contacts",
        "status",
        "bdate",
        "city",
        "country",
        "site",
        "career",
        "universities",
        "followers_count",
        "deactivated",
        "blacklisted_by_me",
    ]
)
PEER_GROUP_EXTRA_FIELDS = ",".join(
    [
        "photo_50",
        "photo_100",
        "photo_200",
        "crop_photo",
        "members_count",
        "screen_name",
        "phone",
        "status",
        "description",
        "activity",
        "city",
        "country",
        "site",
        "is_messages_blocked",
    ]
)
