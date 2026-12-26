import re

import pytest

from accounts import services as accounts
from accounts.models import ADMIN, User
from site_client import SiteClient
from test_interfaces import FakeWhitelist, vak  # noqa: F401 — vak — фикстура с игрушечным перечнем

pytestmark = pytest.mark.django_db


@pytest.fixture
def client(vak):  # noqa: F811
    # Обычный тестовый клиент Django проверку CSRF пропускает, а здесь она и проверяется.
    return SiteClient(FakeWhitelist(), vak, enforce_csrf_checks=True)


def token(client, path="/login"):
    return re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', client.get(path).text).group(1)


def register(client, login="anna", password="password-1"):
    return client.post("/register", data={"login": login, "password": password, "password2": password,
                                          "csrfmiddlewaretoken": token(client, "/register")})


def log_in(client, login="anna", password="password-1", **extra):
    return client.post("/login", data={"login": login, "password": password, "csrfmiddlewaretoken": token(client), **extra})


def make_admin(client, login="boss"):
    register(client, login)
    accounts.set_role(accounts.by_login(login).id, ADMIN)


def test_guest_sees_login_button_and_public_pages_stay_open(client):
    page = client.get("/")
    assert page.status_code == 200 and "Войти" in page.text


def test_register_logs_in_as_user(client):
    response = register(client)
    assert response.status_code == 302 and response["Location"].endswith("/account")
    page = client.get("/account").text
    assert "anna" in page and "Пользователь" in page and "Админка" not in page
    assert accounts.by_login("anna").role == "user"


def test_register_cannot_ask_for_admin_role(client):
    client.post("/register", data={"login": "anna", "password": "password-1", "password2": "password-1",
                                   "role": "admin", "csrfmiddlewaretoken": token(client, "/register")})
    assert accounts.by_login("anna").role == "user"


def test_register_errors_are_shown(client):
    response = client.post("/register", data={"login": "anna", "password": "password-1", "password2": "other-pass",
                                              "csrfmiddlewaretoken": token(client, "/register")})
    assert response.status_code == 400 and "не совпадают" in response.text
    register(client)
    client.post("/logout", data={"csrfmiddlewaretoken": token(client, "/account")})
    assert "уже занят" in register(client).text


def test_login_logout(client):
    register(client)
    client.post("/logout", data={"csrfmiddlewaretoken": token(client, "/account")})
    assert client.get("/account").status_code == 302
    bad = log_in(client, password="wrong-pass")
    assert bad.status_code == 401 and "Неверный логин или пароль" in bad.text
    unknown = log_in(client, login="nobody")
    assert "Неверный логин или пароль" in unknown.text  # тот же текст: не выдаём, есть ли логин
    assert log_in(client).status_code == 302
    assert client.get("/account").status_code == 200


def test_login_returns_to_requested_page_but_not_elsewhere(client):
    register(client)
    client.post("/logout", data={"csrfmiddlewaretoken": token(client, "/account")})
    assert client.get("/account")["Location"].endswith("/login?next=/account")
    assert log_in(client, next="/account")["Location"].endswith("/account")
    client.post("/logout", data={"csrfmiddlewaretoken": token(client, "/account")})
    assert log_in(client, next="https://evil.example/")["Location"] == "/"
    client.post("/logout", data={"csrfmiddlewaretoken": token(client, "/account")})
    assert log_in(client, next="//evil.example/")["Location"] == "/"


def test_lock_message_after_many_failures(client):
    register(client)
    client.post("/logout", data={"csrfmiddlewaretoken": token(client, "/account")})
    for _ in range(5):
        log_in(client, password="wrong-pass")
    assert "Слишком много неверных попыток" in log_in(client).text


def test_forms_without_token_are_rejected(client):
    response = client.post("/register", data={"login": "anna", "password": "password-1", "password2": "password-1"})
    assert response.status_code == 403 and "Форма устарела" in response.text
    assert accounts.by_login("anna") is None


def test_logout_needs_post(client):
    register(client)
    assert client.get("/logout").status_code == 405
    assert client.get("/account").status_code == 200


def test_guest_and_user_cannot_open_admin(client):
    assert client.get("/admin/users")["Location"].endswith("/login?next=/admin/users")
    register(client)
    response = client.get("/admin/users")
    assert response.status_code == 403 and "Нет доступа" in response.text
    user_id = accounts.by_login("anna").pk
    assert client.post(f"/admin/users/{user_id}/role",
                       data={"role": "admin", "csrfmiddlewaretoken": token(client, "/account")}).status_code == 403


def test_admin_manages_roles(client):
    register(client, "anna")
    client.post("/logout", data={"csrfmiddlewaretoken": token(client, "/account")})
    make_admin(client)
    page = client.get("/admin/users").text
    assert "Админка" in page and "anna" in page and "boss" in page
    anna = accounts.by_login("anna")
    client.post(f"/admin/users/{anna.id}/role", data={"role": "admin", "csrfmiddlewaretoken": token(client, "/admin/users")})
    assert accounts.by_login("anna").is_admin


def test_demoted_admin_loses_access_at_once(client):
    make_admin(client)
    assert client.get("/admin/users").status_code == 200
    other = accounts.register("anna", "password-1")
    accounts.set_role(other.id, ADMIN)
    accounts.set_role(accounts.by_login("boss").id, "user")
    assert client.get("/admin/users").status_code == 403


def test_last_admin_is_protected_in_ui(client):
    make_admin(client)
    boss = accounts.by_login("boss")
    response = client.post(f"/admin/users/{boss.id}/role", data={"role": "user", "csrfmiddlewaretoken": token(client, "/admin/users")},
                           follow=True)
    assert "последний админ" in response.text and accounts.by_login("boss").is_admin


def test_admin_deletes_user_but_not_self(client):
    other = accounts.register("anna", "password-1")
    make_admin(client)
    boss = accounts.by_login("boss")
    client.post(f"/admin/users/{other.id}/delete", data={"csrfmiddlewaretoken": token(client, "/admin/users")})
    assert accounts.by_login("anna") is None
    response = client.post(f"/admin/users/{boss.id}/delete", data={"csrfmiddlewaretoken": token(client, "/admin/users")},
                           follow=True)
    assert "Себя удалить нельзя" in response.text and accounts.by_login("boss")


def test_deleted_user_is_logged_out(client):
    register(client)
    accounts.delete(accounts.by_login("anna").id)
    assert client.get("/account").status_code == 302


def test_change_password(client):
    register(client)
    csrf = token(client, "/account")
    wrong = client.post("/account", data={"old": "nope-nope", "new": "password-2", "new2": "password-2", "csrfmiddlewaretoken": csrf})
    assert wrong.status_code == 400 and "Текущий пароль неверный" in wrong.text
    client.post("/account", data={"old": "password-1", "new": "password-2", "new2": "password-2", "csrfmiddlewaretoken": csrf})
    assert accounts.authenticate("anna", "password-2").user


def test_session_cookie_has_no_password_and_is_httponly(client):
    response = register(client)
    cookie = response.cookies["sessionid"].OutputString()
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie and "password" not in cookie


def test_login_starts_a_new_session(client):
    register(client)
    client.post("/logout", data={"csrfmiddlewaretoken": token(client, "/account")})
    # Данные, подброшенные в сессию до входа, не должны пережить вход (фиксация сессии).
    session = client.session
    session["planted"] = "x"
    session.save()
    planted_key = session.session_key
    log_in(client)
    assert "planted" not in client.session and client.session.session_key != planted_key
    assert client.session["_auth_user_id"] == str(accounts.by_login("anna").pk)


def test_password_change_closes_other_sessions(client, vak):  # noqa: F811
    register(client)
    other = SiteClient(FakeWhitelist(), vak, enforce_csrf_checks=True)
    log_in(other)
    client.post("/account", data={"old": "password-1", "new": "password-2", "new2": "password-2",
                                  "csrfmiddlewaretoken": token(client, "/account")})
    assert client.get("/account").status_code == 200
    assert other.get("/account").status_code == 302


@pytest.mark.parametrize("path, form, expected", [
    ("/check", {"text": "2307-8162"}, "International Journal"),
    ("/match", {"text": "два слова"}, "мало слов"),
    ("/ask", {"question": "журналы по 1.2.2"}, "1.2.2"),
])
def test_page_forms_work_with_their_own_token(client, monkeypatch, path, form, expected):
    monkeypatch.delenv("ASK_WITH_CLAUDE", raising=False)
    monkeypatch.setattr(FakeWhitelist, "cached_level", lambda self, issn: "unknown", raising=False)
    monkeypatch.setattr(FakeWhitelist, "cached_quartiles", lambda self, journal_id: None, raising=False)
    assert client.post(path, data=form).status_code == 403
    answer = client.post(path, data=form | {"csrfmiddlewaretoken": token(client, path)})
    assert answer.status_code == 200 and expected in answer.text


def test_api_post_needs_no_token(client):
    # Сюда ходят программы и Mini App: формы с токеном у них нет.
    assert client.post("/api/match", {"text": "мало"}, content_type="application/json").status_code == 400
