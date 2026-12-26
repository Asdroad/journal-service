"""Настройки Django, от которых зависит, увидит ли человек сайт."""

from django.core.management import call_command

from site_client import SiteClient


def test_static_files_are_served_without_collectstatic(db):  # закрытие ответа трогает соединение с базой
    response = SiteClient().get("/static/app.css")
    assert response.status_code == 200 and response["Content-Type"].startswith("text/css")
    response.close()


def test_mini_app_opens_in_telegram_frame_and_other_pages_do_not():
    client = SiteClient()
    assert "X-Frame-Options" not in client.get("/app")
    assert client.get("/")["X-Frame-Options"] == "DENY"


def test_no_forgotten_migrations(db):
    call_command("makemigrations", check=True, dry_run=True)
