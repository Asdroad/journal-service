"""Команды Django: python manage.py runserver 5050 → http://127.0.0.1:5050"""

import os
import sys


def main() -> None:
    from django.core.management import execute_from_command_line
    from dotenv import load_dotenv

    # Здесь, а не в настройках: тесты берут настройки, но личный .env читать не должны.
    load_dotenv()
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
