import os

# Тесты не зависят от собранных векторов: смысловой слой проверяется в test_semantic на игрушечной модели.
os.environ["JOURNALS_NO_SEMANTIC"] = "1"
# Свой ключ, чтобы тесты не читали и не создавали data/secret_key.
os.environ.setdefault("SECRET_KEY", "test-secret")
