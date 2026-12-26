import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"


def secret_key(path: Path = DATA_DIR / "secret_key") -> str:
    """Ключ подписи: из .env (SECRET_KEY) или созданный один раз и сохранённый в data/.

    Ключ в коде знал бы каждый, кто видел репозиторий, и мог бы подделать подписанные данные.
    """
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_hex(32))
        path.chmod(0o600)
    return path.read_text().strip()


SECRET_KEY = secret_key()
# По умолчанию выключен: с ним страница ошибки показывает посетителю код и настройки.
DEBUG = os.environ.get("DJANGO_DEBUG") == "1"

# Адрес Mini App — это сам сайт, открытый наружу через туннель: его надо пустить и по имени, и в формы.
_webapp = urlsplit(os.environ.get("WEBAPP_URL", ""))
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]",
                 *filter(None, (h.strip() for h in os.environ.get("ALLOWED_HOSTS", "").split(","))),
                 *filter(None, [_webapp.hostname])]
CSRF_TRUSTED_ORIGINS = [f"{_webapp.scheme}://{_webapp.netloc}"] if _webapp.hostname else []

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "whitenoise.runserver_nostatic",
    "django.contrib.staticfiles",
    "accounts",
    "website",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "website.errors.SourceErrorsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
APPEND_SLASH = False

TEMPLATES = [{
    "BACKEND": "django.template.backends.jinja2.Jinja2",
    "DIRS": [BASE_DIR / "templates"],
    "OPTIONS": {
        "environment": "config.jinja.environment",
        "context_processors": [
            "django.contrib.auth.context_processors.auth",
            "django.contrib.messages.context_processors.messages",
        ],
    },
}]

# Здесь только учётные записи и сессии. Перечень ВАК и кэш РЦНИ — отдельные файлы, их ведёт journals/.
DATABASES = {"default": {
    "ENGINE": "django.db.backends.sqlite3",
    "NAME": DATA_DIR / "site.sqlite3",
    # Блокировка с начала транзакции: два админа не разжалуют друг друга одновременно.
    "OPTIONS": {"transaction_mode": "IMMEDIATE"},
}}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_USER_MODEL = "accounts.User"
PASSWORD_HASHERS = ["accounts.hashers.Scrypt"]
LOGIN_URL = "login"
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
CSRF_FAILURE_VIEW = "website.errors.csrf_failure"

LANGUAGE_CODE = "ru"
TIME_ZONE = "Europe/Moscow"
USE_TZ = True

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
# Статика отдаётся прямо из static/, без отдельного шага collectstatic.
WHITENOISE_USE_FINDERS = True
WHITENOISE_MAX_AGE = 0

DATA_UPLOAD_MAX_MEMORY_SIZE = 1_000_000
