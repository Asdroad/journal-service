"""Роли с сервера: python manage_users.py admin ЛОГИН | user ЛОГИН | list

Первого админа назначают здесь: форма регистрации всегда выдаёт роль «пользователь»,
иначе любой посетитель мог бы зарегистрироваться админом.
"""

import sys

from journals.accounts import ADMIN, USER, AccountError, Accounts


def main(argv: list[str], accounts: Accounts | None = None) -> int:
    accounts = accounts or Accounts()
    if argv == ["list"]:
        for user in accounts.all():
            print(f"{user.id:>4}  {user.login:<32} {user.role:<6} {user.created}")
        return 0
    if len(argv) != 2 or argv[0] not in (ADMIN, USER):
        print(__doc__.splitlines()[0])
        return 2
    role, login = argv
    user = accounts.by_login(login)
    if user is None:
        print(f"Нет пользователя {login}: сначала зарегистрируйтесь на сайте")
        return 1
    try:
        accounts.set_role(user.id, role)
    except AccountError as error:
        print(error)
        return 1
    print(f"{user.login}: роль {role}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
