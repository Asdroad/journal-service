"""Учётные записи сайта: регистрация, проверка пароля и роли «админ» и «пользователь».

Пароль не хранится — только его хэш (scrypt с солью из werkzeug). Роль хранится рядом
с учётной записью; повысить до админа можно из админки или командой `make admin`,
но не через форму регистрации.
"""

import re
import sqlite3
import threading
import time
import weakref
from dataclasses import dataclass
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "users.sqlite"
ADMIN, USER = "admin", "user"
ROLES = (ADMIN, USER)
MIN_PASSWORD = 8
MAX_PASSWORD = 128  # длиннее пароль — дольше хэш: защита от запросов, которые грузят сервер
MAX_FAILURES = 5
LOCK_SECONDS = 5 * 60
LOGIN_RE = re.compile(r"[A-Za-z0-9_.-]{3,32}")
# Хэш, с которым сравнивается пароль несуществующего логина: так ответ занимает столько же
# времени, и по задержке нельзя узнать, какие логины зарегистрированы.
_DUMMY_HASH = generate_password_hash("not-a-real-password")


class AccountError(ValueError):
    """Ошибка, которую можно показать человеку как есть."""


class LastAdmin(AccountError):
    pass


@dataclass(frozen=True)
class User:
    id: int
    login: str
    role: str
    created: str

    @property
    def is_admin(self) -> bool:
        return self.role == ADMIN


@dataclass(frozen=True)
class Attempt:
    """Итог входа: user — при успехе, locked — сколько секунд ещё ждать."""

    user: User | None = None
    locked: int = 0


def check_login(login: str) -> str:
    login = login.strip()
    if not LOGIN_RE.fullmatch(login):
        raise AccountError("Логин — от 3 до 32 латинских букв, цифр и знаков _ . -")
    return login


def check_password(password: str, login: str = "") -> str:
    if len(password) < MIN_PASSWORD:
        raise AccountError(f"Пароль — не короче {MIN_PASSWORD} символов")
    if len(password) > MAX_PASSWORD:
        raise AccountError(f"Пароль — не длиннее {MAX_PASSWORD} символов")
    if login and password.lower() == login.lower():
        raise AccountError("Пароль не должен совпадать с логином")
    return password


class Accounts:
    def __init__(self, path: Path | None = None, clock=time.time):
        path = path or DEFAULT_DB
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        # Без явного закрытия Python 3.13+ предупреждает о каждом брошенном соединении.
        weakref.finalize(self, self._db.close)
        self._lock = threading.Lock()
        self._clock = clock
        with self._lock, self._db:
            # COLLATE NOCASE: «Admin» и «admin» — один логин, иначе можно выдать себя за другого.
            self._db.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY,
                    login TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('admin', 'user')),
                    created TEXT NOT NULL DEFAULT (date('now')),
                    failures INTEGER NOT NULL DEFAULT 0,
                    locked_until REAL NOT NULL DEFAULT 0
                )
                """
            )

    def register(self, login: str, password: str) -> User:
        """Новый пользователь всегда с ролью «пользователь»."""
        login = check_login(login)
        check_password(password, login)
        try:
            with self._lock, self._db:
                cursor = self._db.execute(
                    "INSERT INTO users (login, password_hash) VALUES (?, ?)",
                    (login, generate_password_hash(password)))
        except sqlite3.IntegrityError:
            raise AccountError("Такой логин уже занят") from None
        return self.get(cursor.lastrowid)

    def authenticate(self, login: str, password: str) -> Attempt:
        """Проверка пароля; после MAX_FAILURES ошибок подряд логин закрыт на LOCK_SECONDS."""
        now = self._clock()
        with self._lock:
            row = self._db.execute(
                "SELECT id, password_hash, failures, locked_until FROM users WHERE login = ?",
                (login.strip(),)).fetchone()
        if row is None:
            check_password_hash(_DUMMY_HASH, password)
            return Attempt()
        user_id, password_hash, failures, locked_until = row
        if locked_until > now:
            return Attempt(locked=int(locked_until - now) + 1)
        if not check_password_hash(password_hash, password):
            failures += 1
            locked_until = now + LOCK_SECONDS if failures >= MAX_FAILURES else 0
            with self._lock, self._db:
                self._db.execute("UPDATE users SET failures = ?, locked_until = ? WHERE id = ?",
                                 (0 if locked_until else failures, locked_until, user_id))
            return Attempt(locked=LOCK_SECONDS if locked_until else 0)
        with self._lock, self._db:
            self._db.execute("UPDATE users SET failures = 0, locked_until = 0 WHERE id = ?", (user_id,))
        return Attempt(user=self.get(user_id))

    def get(self, user_id: int) -> User | None:
        with self._lock:
            row = self._db.execute("SELECT id, login, role, created FROM users WHERE id = ?", (user_id,)).fetchone()
        return User(*row) if row else None

    def by_login(self, login: str) -> User | None:
        with self._lock:
            row = self._db.execute(
                "SELECT id, login, role, created FROM users WHERE login = ?", (login.strip(),)).fetchone()
        return User(*row) if row else None

    def all(self) -> list[User]:
        with self._lock:
            rows = self._db.execute("SELECT id, login, role, created FROM users ORDER BY id").fetchall()
        return [User(*row) for row in rows]

    def change_password(self, user_id: int, old: str, new: str) -> None:
        with self._lock:
            row = self._db.execute("SELECT login, password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None or not check_password_hash(row[1], old):
            raise AccountError("Текущий пароль неверный")
        check_password(new, row[0])
        with self._lock, self._db:
            self._db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(new), user_id))

    def set_role(self, user_id: int, role: str) -> User:
        if role not in ROLES:
            raise AccountError("Неизвестная роль")
        with self._lock, self._db:
            # Проверка и правка в одной транзакции: два админа не разжалуют друг друга одновременно.
            current = self._db.execute("SELECT role FROM users WHERE id = ?", (user_id,)).fetchone()
            if current is None:
                raise AccountError("Нет такого пользователя")
            if current[0] == ADMIN and role != ADMIN and self._admins() == 1:
                raise LastAdmin("Это последний админ: сначала назначьте другого")
            self._db.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))
        return self.get(user_id)

    def delete(self, user_id: int) -> None:
        with self._lock, self._db:
            current = self._db.execute("SELECT role FROM users WHERE id = ?", (user_id,)).fetchone()
            if current is None:
                return
            if current[0] == ADMIN and self._admins() == 1:
                raise LastAdmin("Это последний админ: сначала назначьте другого")
            self._db.execute("DELETE FROM users WHERE id = ?", (user_id,))

    def _admins(self) -> int:
        return self._db.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0]
