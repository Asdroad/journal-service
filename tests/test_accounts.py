import pytest

from accounts import services as accounts
from accounts.models import ADMIN, USER, User
from accounts.services import LOCK_SECONDS, MAX_FAILURES, AccountError, LastAdmin

pytestmark = pytest.mark.django_db


@pytest.fixture
def clock(monkeypatch):
    class Clock:
        now = 1_000_000.0

        def time(self):
            return self.now

    clock = Clock()
    monkeypatch.setattr(accounts, "time", clock)
    return clock


def test_register_gives_user_role_and_hides_password():
    user = accounts.register("anna", "секретный-пароль")
    assert user.role == USER and not user.is_admin
    assert "секретный-пароль" not in str(User.objects.values().get())


def test_login_is_unique_ignoring_case():
    accounts.register("Anna", "password-1")
    with pytest.raises(AccountError, match="занят"):
        accounts.register("anna", "password-2")


@pytest.mark.parametrize("login, password", [
    ("ab", "password-1"), ("анна", "password-1"), ("a b c", "password-1"),
    ("anna", "short"), ("anna", "x" * 129), ("annabelle", "AnnaBelle"),
])
def test_bad_login_or_password(login, password):
    with pytest.raises(AccountError):
        accounts.register(login, password)


def test_authenticate():
    accounts.register("anna", "password-1")
    assert accounts.authenticate("anna", "password-1").user.login == "anna"
    assert accounts.authenticate("ANNA", "password-1").user.login == "anna"
    assert accounts.authenticate("anna", "wrong-pass").user is None
    assert accounts.authenticate("nobody", "password-1").user is None


def test_lock_after_failures_and_unlock_later(clock):
    accounts.register("anna", "password-1")
    for _ in range(MAX_FAILURES - 1):
        assert accounts.authenticate("anna", "wrong-pass").locked == 0
    assert accounts.authenticate("anna", "wrong-pass").locked == LOCK_SECONDS
    # Пока закрыт, не пускает даже с верным паролем: иначе подбор просто продолжился бы.
    assert accounts.authenticate("anna", "password-1").locked > 0
    clock.now += LOCK_SECONDS + 1
    assert accounts.authenticate("anna", "password-1").user is not None


def test_success_resets_failures():
    accounts.register("anna", "password-1")
    for _ in range(MAX_FAILURES - 1):
        accounts.authenticate("anna", "wrong-pass")
    accounts.authenticate("anna", "password-1")
    assert accounts.authenticate("anna", "wrong-pass").locked == 0


def test_change_password():
    user = accounts.register("anna", "password-1")
    with pytest.raises(AccountError, match="Текущий"):
        accounts.change_password(user, "wrong-pass", "password-2")
    accounts.change_password(user, "password-1", "password-2")
    assert accounts.authenticate("anna", "password-1").user is None
    assert accounts.authenticate("anna", "password-2").user is not None


def test_last_admin_cannot_be_demoted_or_deleted():
    first = accounts.register("anna", "password-1")
    second = accounts.register("boris", "password-2")
    accounts.set_role(first.id, ADMIN)
    with pytest.raises(LastAdmin):
        accounts.set_role(first.id, USER)
    with pytest.raises(LastAdmin):
        accounts.delete(first.id)
    accounts.set_role(second.id, ADMIN)
    accounts.set_role(first.id, USER)
    assert [u.role for u in User.objects.all()] == [USER, ADMIN]


def test_unknown_role():
    user = accounts.register("anna", "password-1")
    with pytest.raises(AccountError):
        accounts.set_role(user.id, "root")


def test_delete():
    user = accounts.register("anna", "password-1")
    accounts.delete(user.id)
    assert accounts.by_login("anna") is None and accounts.authenticate("anna", "password-1").user is None


def test_database_itself_refuses_unknown_role():
    from django.db import IntegrityError

    with pytest.raises(IntegrityError):
        User.objects.create_user("anna", "password-1", role="root")
