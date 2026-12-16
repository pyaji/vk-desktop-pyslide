"""Единственный стор приложения (PLAN.md §3.3).

Контракт сигналов перенесён из Vue-реактивности: виджет не читает словари «вслепую», а подписан
на конкретный сигнал. Иначе один longpoll-бачт рассыпает тысячу `dataChanged`.

Поля состояния (`convos`, `peers`, `lists`, `sessions`) добавляются в M2 вместе с доменными типами
(`domain/`); здесь только их источник истины — сигналы.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal


class AppState(QObject):
    """Мутаации — строго из `actions/`; виджетам разрешено только чтение и подписка."""

    # Списки диалогов: 'main' | 'unread' | 'archive' | 'folder:<id>' | 'unread_folder:<id>'
    list_changed = Signal(str)
    list_rows_appended = Signal(str, list)  # (list_name, [peer_id, ...])
    list_rows_removed = Signal(str, list)

    convo_changed = Signal(int)  # peer_id
    convo_created = Signal(int)

    # 'init' | 'initFailed' | 'connected' | 'syncing' — порт ConnectionStatus из store/convos.ts
    connection_changed = Signal(str)

    typing_changed = Signal(int, list)  # peer_id, [user_id, ...]

    messages_inserted = Signal(int, list)  # peer_id, [cmid, ...]
    messages_removed = Signal(int, list)
    message_changed = Signal(int, int)  # peer_id, cmid
    readstate_changed = Signal(int, int, int)  # peer_id, in_read_by, out_read_by
