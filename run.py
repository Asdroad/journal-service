"""Всё одной командой: python run.py

Ставит окружение, если его нет, и запускает веб-сервис и бота (бота — если в .env есть токен).
Работает и на Windows, где нет make.
"""

import os
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def ensure_env() -> None:
    if not PYTHON.exists():
        print("Создаю окружение .venv…")
        venv.create(VENV, with_pip=True)
    # Импорт проверяется дешевле, чем каждый раз гонять pip.
    probe = subprocess.run([PYTHON, "-c", "import django, jinja2, whitenoise, aiogram, pdfplumber, docx"], capture_output=True)
    if probe.returncode:
        print("Ставлю зависимости…")
        subprocess.run([PYTHON, "-m", "pip", "install", "-q", "-r", ROOT / "requirements.txt"], check=True)


def prepare_db() -> None:
    """База учётных записей: таблицы по миграциям; пока она пуста — ещё и прежние пользователи."""
    manage = [PYTHON, ROOT / "manage.py"]
    subprocess.run([*manage, "migrate", "--verbosity", "0"], cwd=ROOT, check=True)
    if (ROOT / "data" / "users.sqlite").exists():
        subprocess.run([*manage, "import_users", "--if-empty"], cwd=ROOT, check=True)


def has_token() -> bool:
    env = ROOT / ".env"
    if os.getenv("BOT_TOKEN"):
        return True
    if not env.exists():
        return False
    return any(line.startswith("BOT_TOKEN=") and line.split("=", 1)[1].strip()
               for line in env.read_text(encoding="utf-8").splitlines())


def main() -> int:
    if sys.version_info < (3, 11):
        print("Нужен Python 3.11 или новее.")
        return 1
    ensure_env()
    prepare_db()
    if not (ROOT / "data" / "vak.sqlite").exists():
        print("Перечень ВАК не загружен: скачайте PDF с vak.gisnauka.ru и выполните\n"
              f"  {PYTHON} import_vak.py перечень.pdf\nВеб-сервис запустится, но раздел ВАК будет пуст.")
    processes = [subprocess.Popen([PYTHON, ROOT / "manage.py", "runserver", "5050", "--noreload"], cwd=ROOT)]
    print("Веб-сервис: http://127.0.0.1:5050")
    if has_token():
        processes.append(subprocess.Popen([PYTHON, ROOT / "bot.py"], cwd=ROOT))
        print("Бот запущен.")
    else:
        print("Бот не запущен: впишите BOT_TOKEN в .env (образец — .env.example).")
    try:
        for process in processes:
            process.wait()
    except KeyboardInterrupt:
        print("\nОстанавливаю…")
    finally:
        for process in processes:
            process.terminate()
    return 0


if __name__ == "__main__":
    sys.exit(main())
