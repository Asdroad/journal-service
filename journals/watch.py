"""Подписки бота: следить за журналом и сообщить, когда он изменится.

Состояние журнала — уровень в Белом списке и действующие коды ВАК. Проверка раз в сутки
сравнивает его с запомненным; изменение превращается в понятное сообщение.
"""

import json
import sqlite3
import threading
import weakref
from dataclasses import dataclass
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "subscriptions.sqlite"
MAX_PER_CHAT = 30


@dataclass(frozen=True)
class State:
    whitelist: str | None  # "4", "нет", "исключён"; None — не удалось узнать
    vak: tuple[str, ...]

    def to_json(self) -> str:
        return json.dumps({"whitelist": self.whitelist, "vak": list(self.vak)}, ensure_ascii=False)

    @classmethod
    def from_json(cls, text: str | None) -> "State | None":
        if not text:
            return None
        data = json.loads(text)
        return cls(data["whitelist"], tuple(data["vak"]))


def whitelist_state(level) -> str:
    if level is None:
        return "нет"
    if level.excluded:
        return "исключён"
    return str(level.level) if level.level else "без уровня"


def describe_change(title: str, old: State, new: State) -> str | None:
    """Текст уведомления или None, если для человека ничего не поменялось."""
    lines = []
    # «Не узнали» — не изменение: сайт РЦНИ мог просто не ответить.
    if new.whitelist is not None and old.whitelist is not None and new.whitelist != old.whitelist:
        if new.whitelist == "исключён":
            lines.append("❌ Исключён из Белого списка")
        elif new.whitelist == "нет":
            lines.append("❌ Больше не находится в Белом списке")
        elif old.whitelist in ("нет", "исключён"):
            lines.append(f"✅ Появился в Белом списке, уровень {new.whitelist}")
        else:
            lines.append(f"Уровень в Белом списке: {old.whitelist} → {new.whitelist}")
    added = sorted(set(new.vak) - set(old.vak))
    removed = sorted(set(old.vak) - set(new.vak))
    if old.vak and not new.vak:
        lines.append("❌ Больше нет действующих специальностей в перечне ВАК")
    elif not old.vak and new.vak:
        lines.append("✅ Вошёл в перечень ВАК: " + ", ".join(new.vak))
    else:
        if added:
            lines.append("Перечень ВАК, добавлены специальности: " + ", ".join(added))
        if removed:
            lines.append("Перечень ВАК, убраны специальности: " + ", ".join(removed))
    return "\n".join([title, *lines]) if lines else None


class Watchlist:
    def __init__(self, path: Path = DEFAULT_DB):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        # Без явного закрытия Python 3.13+ предупреждает о каждом брошенном соединении.
        weakref.finalize(self, self._db.close)
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.executescript(
                """
                CREATE TABLE IF NOT EXISTS watch (chat INTEGER, issn TEXT, title TEXT, PRIMARY KEY (chat, issn));
                CREATE TABLE IF NOT EXISTS state (issn TEXT PRIMARY KEY, json TEXT);
                """
            )

    def add(self, chat: int, issn: str, title: str) -> bool:
        """False, если у чата уже предел подписок."""
        with self._lock, self._db:
            count = self._db.execute("SELECT COUNT(*) FROM watch WHERE chat = ?", (chat,)).fetchone()[0]
            known = self._db.execute("SELECT 1 FROM watch WHERE chat = ? AND issn = ?", (chat, issn)).fetchone()
            if count >= MAX_PER_CHAT and not known:
                return False
            self._db.execute("INSERT OR REPLACE INTO watch VALUES (?, ?, ?)", (chat, issn, title))
        return True

    def remove(self, chat: int, issn: str) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM watch WHERE chat = ? AND issn = ?", (chat, issn))

    def of_chat(self, chat: int) -> list[tuple[str, str]]:
        with self._lock:
            return self._db.execute(
                "SELECT issn, title FROM watch WHERE chat = ? ORDER BY title", (chat,)).fetchall()

    def watched(self) -> dict[str, tuple[str, list[int]]]:
        """ISSN → (название, чаты): каждый журнал проверяется один раз на всех."""
        found: dict[str, tuple[str, list[int]]] = {}
        with self._lock:
            for chat, issn, title in self._db.execute("SELECT chat, issn, title FROM watch"):
                found.setdefault(issn, (title, []))[1].append(chat)
        return found

    def state(self, issn: str) -> State | None:
        with self._lock:
            row = self._db.execute("SELECT json FROM state WHERE issn = ?", (issn,)).fetchone()
        return State.from_json(row[0] if row else None)

    def remember(self, issn: str, state: State) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO state VALUES (?, ?)", (issn, state.to_json()))


def current_state(issn: str, index, levels: dict) -> State:
    record = index.by_issn.get(issn) if index else None
    vak = tuple(sorted({s.code for s in record.active()})) if record else ()
    return State(whitelist_state(levels[issn]) if issn in levels else None, vak)


def check_all(watchlist: Watchlist, index, whitelist) -> list[tuple[int, str]]:
    """Проверить все подписки; вернуть (чат, текст) для отправки."""
    watched = watchlist.watched()
    levels = whitelist.levels(list(watched)) if watched else {}
    messages = []
    for issn, (title, chats) in watched.items():
        new = current_state(issn, index, levels)
        old = watchlist.state(issn)
        if old is None:
            watchlist.remember(issn, new)
            continue
        if new.whitelist is None:
            # Сайт не ответил: прежний уровень оставляем, иначе завтра «изменение» будет ложным.
            new = State(old.whitelist, new.vak)
        text = describe_change(f"<b>{title}</b> ({issn})", old, new)
        if text:
            messages += [(chat, text) for chat in chats]
        watchlist.remember(issn, new)
    return messages
