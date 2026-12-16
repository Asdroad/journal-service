import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os

# Тесты не зависят от собранных векторов: смысловой слой проверяется в test_semantic на игрушечной модели.
os.environ["JOURNALS_NO_SEMANTIC"] = "1"

import pytest

# Ключ подписи и база пользователей — свои у каждого теста: тесты не пишут в data/ рабочие файлы.
os.environ.setdefault("SECRET_KEY", "test-secret")


@pytest.fixture(autouse=True)
def users_db(tmp_path, monkeypatch):
    from journals import accounts

    monkeypatch.setattr(accounts, "DEFAULT_DB", tmp_path / "users.sqlite")
