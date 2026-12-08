import re

import pytest

from journals.accounts import ADMIN, Accounts
from test_interfaces import FakeWhitelist, vak  # noqa: F401 — vak — фикстура с игрушечным перечнем
from web import create_app


@pytest.fixture
def accounts(tmp_path):
    return Accounts(tmp_path / "users.sqlite")


@pytest.fixture
def client(accounts, vak):
    return create_app(FakeWhitelist(), vak, accounts=accounts, secret="test").test_client()


def token(client, path="/login"):
    return re.search(r'name="csrf" value="([^"]+)"', client.get(path).text).group(1)


def register(client, login="anna", password="password-1"):
    return client.post("/register", data={"login": login, "password": password, "password2": password,
                                          "csrf": token(client, "/register")})


def log_in(client, login="anna", password="password-1", **extra):
    return client.post("/login", data={"login": login, "password": password, "csrf": token(client), **extra})


def make_admin(accounts, client, login="boss"):
    register(client, login)
    accounts.set_role(accounts.by_login(login).id, ADMIN)


def test_guest_sees_login_button_and_public_pages_stay_open(client):
    page = client.get("/")
    assert page.status_code == 200 and "Войти" in page.text


def test_register_logs_in_as_user(client, accounts):
    response = register(client)
    assert response.status_code == 302 and response.location.endswith("/account")
    page = client.get("/account").text
    assert "anna" in page and "Пользователь" in page and "Админка" not in page
    assert accounts.by_login("anna").role == "user"


def test_register_cannot_ask_for_admin_role(client, accounts):
    client.post("/register", data={"login": "anna", "password": "password-1", "password2": "password-1",
                                   "role": "admin", "csrf": token(client, "/register")})
    assert accounts.by_login("anna").role == "user"


def test_register_errors_are_shown(client):
    response = client.post("/register", data={"login": "anna", "password": "password-1", "password2": "other-pass",
                                              "csrf": token(client, "/register")})
    assert response.status_code == 400 and "не совпадают" in response.text
    register(client)
    client.post("/logout", data={"csrf": token(client, "/account")})
    assert "уже занят" in register(client).text


def test_login_logout(client):
    register(client)
    client.post("/logout", data={"csrf": token(client, "/account")})
    assert client.get("/account").status_code == 302
    bad = log_in(client, password="wrong-pass")
    assert bad.status_code == 401 and "Неверный логин или пароль" in bad.text
    unknown = log_in(client, login="nobody")
    assert "Неверный логин или пароль" in unknown.text  # тот же текст: не выдаём, есть ли логин
    assert log_in(client).status_code == 302
    assert client.get("/account").status_code == 200


def test_login_returns_to_requested_page_but_not_elsewhere(client):
    register(client)
    client.post("/logout", data={"csrf": token(client, "/account")})
    assert client.get("/account").location.endswith("/login?next=/account")
    assert log_in(client, next="/account").location.endswith("/account")
    client.post("/logout", data={"csrf": token(client, "/account")})
    assert log_in(client, next="https://evil.example/").location == "/"
    client.post("/logout", data={"csrf": token(client, "/account")})
    assert log_in(client, next="//evil.example/").location == "/"


def test_lock_message_after_many_failures(client):
    register(client)
    client.post("/logout", data={"csrf": token(client, "/account")})
    for _ in range(5):
        log_in(client, password="wrong-pass")
    assert "Слишком много неверных попыток" in log_in(client).text


def test_forms_without_token_are_rejected(client, accounts):
    response = client.post("/register", data={"login": "anna", "password": "password-1", "password2": "password-1"})
    assert response.status_code == 400 and accounts.by_login("anna") is None


def test_logout_needs_post(client):
    register(client)
    assert client.get("/logout").status_code == 405
    assert client.get("/account").status_code == 200


def test_guest_and_user_cannot_open_admin(client):
    assert client.get("/admin/users").location.endswith("/login?next=/admin/users")
    register(client)
    response = client.get("/admin/users")
    assert response.status_code == 403 and "Нет доступа" in response.text
    user_id = 1
    assert client.post(f"/admin/users/{user_id}/role",
                       data={"role": "admin", "csrf": token(client, "/account")}).status_code == 403


def test_admin_manages_roles(client, accounts):
    register(client, "anna")
    client.post("/logout", data={"csrf": token(client, "/account")})
    make_admin(accounts, client)
    page = client.get("/admin/users").text
    assert "Админка" in page and "anna" in page and "boss" in page
    anna = accounts.by_login("anna")
    client.post(f"/admin/users/{anna.id}/role", data={"role": "admin", "csrf": token(client, "/admin/users")})
    assert accounts.get(anna.id).is_admin


def test_demoted_admin_loses_access_at_once(client, accounts):
    make_admin(accounts, client)
    assert client.get("/admin/users").status_code == 200
    other = accounts.register("anna", "password-1")
    accounts.set_role(other.id, ADMIN)
    accounts.set_role(accounts.by_login("boss").id, "user")
    assert client.get("/admin/users").status_code == 403


def test_last_admin_is_protected_in_ui(client, accounts):
    make_admin(accounts, client)
    boss = accounts.by_login("boss")
    response = client.post(f"/admin/users/{boss.id}/role", data={"role": "user", "csrf": token(client, "/admin/users")},
                           follow_redirects=True)
    assert "последний админ" in response.text and accounts.get(boss.id).is_admin


def test_admin_deletes_user_but_not_self(client, accounts):
    other = accounts.register("anna", "password-1")
    make_admin(accounts, client)
    boss = accounts.by_login("boss")
    client.post(f"/admin/users/{other.id}/delete", data={"csrf": token(client, "/admin/users")})
    assert accounts.get(other.id) is None
    response = client.post(f"/admin/users/{boss.id}/delete", data={"csrf": token(client, "/admin/users")},
                           follow_redirects=True)
    assert "Себя удалить нельзя" in response.text and accounts.get(boss.id)


def test_deleted_user_is_logged_out(client, accounts):
    register(client)
    accounts.delete(accounts.by_login("anna").id)
    assert client.get("/account").status_code == 302


def test_change_password(client, accounts):
    register(client)
    csrf = token(client, "/account")
    wrong = client.post("/account", data={"old": "nope-nope", "new": "password-2", "new2": "password-2", "csrf": csrf})
    assert wrong.status_code == 400 and "Текущий пароль неверный" in wrong.text
    client.post("/account", data={"old": "password-1", "new": "password-2", "new2": "password-2", "csrf": csrf})
    assert accounts.authenticate("anna", "password-2").user


def test_session_cookie_has_no_password_and_is_httponly(client):
    response = register(client)
    cookie = response.headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie and "password" not in cookie


def test_login_starts_a_new_session(client):
    register(client)
    client.post("/logout", data={"csrf": token(client, "/account")})
    # Данные, подброшенные в сессию до входа, не должны пережить вход (фиксация сессии).
    with client.session_transaction() as session:
        session["planted"] = "x"
    log_in(client)
    with client.session_transaction() as session:
        assert "planted" not in session and "user_id" in session
