import sqlite3
from contextlib import closing

import pytest
from django.core.management import CommandError, call_command

from accounts import services as accounts
from accounts.models import User

pytestmark = pytest.mark.django_db

# Хэш пароля «password-1» в том виде, в каком его сохранял сайт до перехода на Django.
OLD_HASH = "scrypt:32768:8:1$oDtwzgk1GYk1Jrnb$652f96e7e1001efd4f816e47ba01a73be2a5fab775f738544f1830b1d1ec0a18e1a0137e1b5b4781c3ee75fe3fc3aea78159bad39c476a438ba55bc2a6553047"


def test_users_command(capsys):
    accounts.register("anna", "password-1")
    call_command("users", "admin", "anna")
    assert accounts.by_login("anna").is_admin
    call_command("users", "list")
    assert "anna" in capsys.readouterr().out
    with pytest.raises(CommandError, match="Нет пользователя"):
        call_command("users", "admin", "nobody")
    with pytest.raises(CommandError, match="последний админ"):
        call_command("users", "user", "anna")
    with pytest.raises(CommandError):
        call_command("users", "root", "anna")


def test_old_accounts_keep_password_and_role(tmp_path):
    path = tmp_path / "users.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, login TEXT, password_hash TEXT, role TEXT, created TEXT)")
        db.execute("INSERT INTO users VALUES (1, 'boss', ?, 'admin', '2026-12-01')", (OLD_HASH,))
    call_command("import_users", path, "--if-empty")
    call_command("import_users", path)  # повторный запуск ничего не дублирует
    boss = User.objects.get()
    assert boss.is_admin and boss.created.isoformat() == "2026-12-01"
    assert accounts.authenticate("boss", "password-1").user == boss
    assert accounts.authenticate("boss", "password-2").user is None


def test_startup_import_does_not_bring_back_deleted_users(tmp_path):
    # run.py зовёт перенос при каждом запуске: удалённые в админке не должны возвращаться.
    accounts.register("anna", "password-1")
    call_command("import_users", tmp_path / "users.sqlite", "--if-empty")
    assert User.objects.count() == 1
