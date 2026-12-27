"""Всё одной командой: python run.py

Создаёт окружение .venv, если его нет, ставит Django и запускает сайт. Работает и на Windows.
"""

import os
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def main() -> int:
    if sys.version_info < (3, 10):
        print("Нужен Python 3.10 или новее.")
        return 1
    if not PYTHON.exists():
        print("Создаю окружение .venv…")
        venv.create(VENV, with_pip=True)
    if subprocess.run([PYTHON, "-c", "import django, jinja2, whitenoise, pytest_django"], capture_output=True).returncode:
        print("Ставлю зависимости…")
        subprocess.run([PYTHON, "-m", "pip", "install", "-q", "-r", ROOT / "requirements.txt"], check=True)
    args = sys.argv[1:]
    if args[:1] == ["test"]:
        return subprocess.run([PYTHON, "-m", "pytest", "-q"], cwd=ROOT).returncode
    # База учётных записей: таблицы по миграциям; пока она пуста — ещё и пользователи из прежней базы.
    subprocess.run([PYTHON, "manage.py", "migrate", "--verbosity", "0"], cwd=ROOT, check=True)
    if (ROOT / "data" / "users.sqlite").exists():
        subprocess.run([PYTHON, "manage.py", "import_users", "--if-empty"], cwd=ROOT, check=True)
    if args[:1] in (["admin"], ["user"], ["list"]):
        return subprocess.run([PYTHON, "manage.py", "users", *args], cwd=ROOT).returncode
    # 5050, а не 5000: на macOS порт 5000 занят AirPlay.
    port = os.environ.get("PORT", "5050")
    print(f"Сайт: http://127.0.0.1:{port} (остановить — Ctrl+C)", flush=True)
    try:
        return subprocess.run([PYTHON, "manage.py", "runserver", port, "--noreload"], cwd=ROOT).returncode
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
