import pytest

from journals.accounts import Accounts
from manage_users import main


@pytest.fixture
def accounts(tmp_path):
    return Accounts(tmp_path / "users.sqlite")


def test_manage_users_command(accounts, capsys):
    accounts.register("anna", "password-1")
    assert main(["admin", "anna"], accounts) == 0
    assert accounts.by_login("anna").is_admin
    assert main(["admin", "nobody"], accounts) == 1
    assert main(["root", "anna"], accounts) == 2
    assert main(["list"], accounts) == 0
    assert "anna" in capsys.readouterr().out
