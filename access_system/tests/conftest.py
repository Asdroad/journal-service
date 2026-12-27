import os

# Свой ключ, чтобы тесты не читали и не создавали data/secret_key.
os.environ.setdefault("SECRET_KEY", "test-secret")
