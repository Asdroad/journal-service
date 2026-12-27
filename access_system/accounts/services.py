"""Правила учётных записей: регистрация, проверка пароля и роли «админ» и «пользователь».

Повысить до админа можно из админки или командой `python run.py admin`, но не через форму регистрации.
"""

import re
import time
from dataclasses import dataclass

from django.db import IntegrityError, transaction

from .models import ADMIN, ROLES, User

MIN_PASSWORD = 8
MAX_PASSWORD = 128  # длиннее пароль — дольше хэш: защита от запросов, которые грузят сервер
MAX_FAILURES = 5
LOCK_SECONDS = 5 * 60
LOGIN_RE = re.compile(r"[A-Za-z0-9_.-]{3,32}")


class AccountError(ValueError):
    """Ошибка, которую можно показать человеку как есть."""


class LastAdmin(AccountError):
    pass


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


def by_login(login: str) -> User | None:
    return User.objects.filter(login=login.strip()).first()


def register(login: str, password: str) -> User:
    """Новый пользователь всегда с ролью «пользователь»."""
    login = check_login(login)
    check_password(password, login)
    try:
        with transaction.atomic():
            return User.objects.create_user(login, password)
    except IntegrityError:
        raise AccountError("Такой логин уже занят") from None


def authenticate(login: str, password: str) -> Attempt:
    """Проверка пароля; после MAX_FAILURES ошибок подряд логин закрыт на LOCK_SECONDS."""
    now = time.time()
    user = by_login(login)
    if user is None:
        # Хэшируем и для несуществующего логина: так ответ занимает столько же времени,
        # и по задержке нельзя узнать, какие логины зарегистрированы.
        User().set_password(password)
        return Attempt()
    if user.locked_until > now:
        return Attempt(locked=int(user.locked_until - now) + 1)
    if not user.check_password(password):
        failures = user.failures + 1
        locked = failures >= MAX_FAILURES
        User.objects.filter(pk=user.pk).update(failures=0 if locked else failures,
                                               locked_until=now + LOCK_SECONDS if locked else 0)
        return Attempt(locked=LOCK_SECONDS if locked else 0)
    User.objects.filter(pk=user.pk).update(failures=0, locked_until=0)
    return Attempt(user=user)


def change_password(user: User, old: str, new: str) -> None:
    if not user.check_password(old):
        raise AccountError("Текущий пароль неверный")
    check_password(new, user.login)
    user.set_password(new)
    user.save(update_fields=["password"])


def _keep_one_admin(user: User) -> None:
    if user.is_admin and User.objects.filter(role=ADMIN).count() == 1:
        raise LastAdmin("Это последний админ: сначала назначьте другого")


def set_role(user_id: int, role: str) -> User:
    if role not in ROLES:
        raise AccountError("Неизвестная роль")
    # Проверка и правка в одной транзакции: два админа не разжалуют друг друга одновременно.
    with transaction.atomic():
        user = User.objects.filter(pk=user_id).first()
        if user is None:
            raise AccountError("Нет такого пользователя")
        if role != ADMIN:
            _keep_one_admin(user)
        user.role = role
        user.save(update_fields=["role"])
    return user


def delete(user_id: int) -> None:
    with transaction.atomic():
        user = User.objects.filter(pk=user_id).first()
        if user is not None:
            _keep_one_admin(user)
            user.delete()
