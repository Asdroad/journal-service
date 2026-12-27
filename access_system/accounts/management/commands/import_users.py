"""Разовый перенос учётных записей из базы, которая была до перехода на Django."""

import base64
import sqlite3
from contextlib import closing
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from accounts import services
from accounts.models import User


def django_hash(old: str) -> str:
    """scrypt:N:r:p$соль$hex (werkzeug) → scrypt$N$соль$r$p$base64 (Django): хэш тот же, запись другая."""
    method, salt, digest = old.split("$")
    name, n, r, p = method.split(":")
    if name != "scrypt":
        raise ValueError(name)
    return f"scrypt${n}${salt}${r}${p}${base64.b64encode(bytes.fromhex(digest)).decode()}"


class Command(BaseCommand):
    help = "Перенести пользователей из data/users.sqlite; уже перенесённых не трогает"

    def add_arguments(self, parser):
        parser.add_argument("path", nargs="?", type=Path, default=settings.DATA_DIR / "users.sqlite")
        parser.add_argument("--if-empty", action="store_true", help="только если пользователей ещё нет")

    def handle(self, path, if_empty, **options):
        if if_empty and User.objects.exists():
            return
        if not path.exists():
            raise CommandError(f"Нет файла {path}")
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
            rows = db.execute("SELECT login, password_hash, role, created FROM users ORDER BY id").fetchall()
        added = 0
        for login, password_hash, role, created in rows:
            if services.by_login(login):
                continue
            User.objects.create(login=login, password=django_hash(password_hash), role=role, created=created)
            added += 1
        self.stdout.write(f"Перенесено: {added} из {len(rows)}")
