import pytest

from journals.accounts import (ADMIN, LOCK_SECONDS, MAX_FAILURES, USER, AccountError, Accounts, LastAdmin)


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def accounts(tmp_path, clock):
    return Accounts(tmp_path / "users.sqlite", clock=clock)


def test_register_gives_user_role_and_hides_password(accounts, tmp_path):
    user = accounts.register("anna", "секретный-пароль")
    assert user.role == USER and not user.is_admin
    raw = (tmp_path / "users.sqlite").read_bytes()
    assert "секретный-пароль".encode() not in raw


def test_login_is_unique_ignoring_case(accounts):
    accounts.register("Anna", "password-1")
    with pytest.raises(AccountError, match="занят"):
        accounts.register("anna", "password-2")


@pytest.mark.parametrize("login, password", [
    ("ab", "password-1"), ("анна", "password-1"), ("a b c", "password-1"),
    ("anna", "short"), ("anna", "x" * 129), ("annabelle", "AnnaBelle"),
])
def test_bad_login_or_password(accounts, login, password):
    with pytest.raises(AccountError):
        accounts.register(login, password)


def test_authenticate(accounts):
    accounts.register("anna", "password-1")
    assert accounts.authenticate("anna", "password-1").user.login == "anna"
    assert accounts.authenticate("ANNA", "password-1").user.login == "anna"
    assert accounts.authenticate("anna", "wrong-pass").user is None
    assert accounts.authenticate("nobody", "password-1").user is None


def test_lock_after_failures_and_unlock_later(accounts, clock):
    accounts.register("anna", "password-1")
    for _ in range(MAX_FAILURES - 1):
        assert accounts.authenticate("anna", "wrong-pass").locked == 0
    assert accounts.authenticate("anna", "wrong-pass").locked == LOCK_SECONDS
    # Пока закрыт, не пускает даже с верным паролем: иначе подбор просто продолжился бы.
    assert accounts.authenticate("anna", "password-1").locked > 0
    clock.now += LOCK_SECONDS + 1
    assert accounts.authenticate("anna", "password-1").user is not None


def test_success_resets_failures(accounts):
    accounts.register("anna", "password-1")
    for _ in range(MAX_FAILURES - 1):
        accounts.authenticate("anna", "wrong-pass")
    accounts.authenticate("anna", "password-1")
    assert accounts.authenticate("anna", "wrong-pass").locked == 0


def test_change_password(accounts):
    user = accounts.register("anna", "password-1")
    with pytest.raises(AccountError, match="Текущий"):
        accounts.change_password(user.id, "wrong-pass", "password-2")
    accounts.change_password(user.id, "password-1", "password-2")
    assert accounts.authenticate("anna", "password-1").user is None
    assert accounts.authenticate("anna", "password-2").user is not None


def test_last_admin_cannot_be_demoted_or_deleted(accounts):
    first = accounts.register("anna", "password-1")
    second = accounts.register("boris", "password-2")
    accounts.set_role(first.id, ADMIN)
    with pytest.raises(LastAdmin):
        accounts.set_role(first.id, USER)
    with pytest.raises(LastAdmin):
        accounts.delete(first.id)
    accounts.set_role(second.id, ADMIN)
    accounts.set_role(first.id, USER)
    assert [u.role for u in accounts.all()] == [USER, ADMIN]


def test_unknown_role(accounts):
    user = accounts.register("anna", "password-1")
    with pytest.raises(AccountError):
        accounts.set_role(user.id, "root")


def test_delete(accounts):
    user = accounts.register("anna", "password-1")
    accounts.delete(user.id)
    assert accounts.get(user.id) is None and accounts.authenticate("anna", "password-1").user is None

