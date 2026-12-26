"""Первого админа назначают здесь: форма регистрации всегда выдаёт роль «пользователь»,
иначе любой посетитель мог бы зарегистрироваться админом."""

from django.core.management.base import BaseCommand, CommandError

from accounts import services
from accounts.models import ROLES, User


class Command(BaseCommand):
    help = "Роли с сервера: manage.py users list | admin ЛОГИН | user ЛОГИН"

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["list", *ROLES])
        parser.add_argument("login", nargs="?")

    def handle(self, action, login, **options):
        if action == "list":
            for user in User.objects.all():
                self.stdout.write(f"{user.id:>4}  {user.login:<32} {user.role:<6} {user.created}")
            return
        if not login:
            raise CommandError(f"Укажите логин: manage.py users {action} ЛОГИН")
        user = services.by_login(login)
        if user is None:
            raise CommandError(f"Нет пользователя {login}: сначала зарегистрируйтесь на сайте")
        try:
            services.set_role(user.pk, action)
        except services.AccountError as error:
            raise CommandError(str(error)) from None
        self.stdout.write(f"{user.login}: роль {action}")
