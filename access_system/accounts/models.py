from django.contrib.auth.models import AbstractBaseUser, BaseUserManager
from django.db import models
from django.utils import timezone

ADMIN, USER = "admin", "user"
ROLES = (ADMIN, USER)


class UserManager(BaseUserManager):
    def create_user(self, login: str, password: str, role: str = USER) -> "User":
        user = self.model(login=login, role=role)
        user.set_password(password)
        user.save(force_insert=True)
        return user

    def create_superuser(self, login: str, password: str) -> "User":
        return self.create_user(login, password, role=ADMIN)


class User(AbstractBaseUser):
    """Учётная запись сайта. Пароль хранится только в виде хэша (поле password из AbstractBaseUser)."""

    last_login = None  # не используем, поэтому и не собираем

    # NOCASE: «Admin» и «admin» — один логин, иначе можно выдать себя за другого.
    login = models.CharField("логин", max_length=32, unique=True, db_collation="NOCASE")
    role = models.CharField("роль", max_length=8, default=USER,
                            choices=[(ADMIN, "админ"), (USER, "пользователь")])
    created = models.DateField("зарегистрирован", default=timezone.localdate)
    failures = models.PositiveSmallIntegerField("неверных паролей подряд", default=0)
    locked_until = models.FloatField("вход закрыт до", default=0)

    objects = UserManager()
    USERNAME_FIELD = "login"

    class Meta:
        ordering = ["id"]
        verbose_name = "пользователь"
        verbose_name_plural = "пользователи"
        constraints = [models.CheckConstraint(condition=models.Q(role__in=ROLES), name="known_role")]

    @property
    def is_admin(self) -> bool:
        return self.role == ADMIN
