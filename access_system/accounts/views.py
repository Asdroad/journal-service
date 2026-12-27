"""Доступ на сайте: регистрация, вход и выход, личный кабинет и админка.

Кто вошёл — помнит сессия Django. Роль каждый раз читается из базы, поэтому разжалованный
админ теряет доступ сразу, а не когда истечёт cookie.
"""

from functools import wraps

from django.contrib import auth, messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from . import services
from .models import ROLES, User
from .services import AccountError

form_page = require_http_methods(["GET", "HEAD", "POST"])


def admin_required(view):
    """Гостя отправляет на вход, вошедшего без роли админа — на 403."""
    @login_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_admin:
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapper


def safe_next(target: str | None) -> str:
    # Только свой путь: иначе ссылка «войти» могла бы после входа увести на чужой сайт.
    if target and target.startswith("/") and url_has_allowed_host_and_scheme(target, allowed_hosts=None):
        return target
    return reverse("index")


def start_session(request, user) -> None:
    # Чистая сессия при входе: подброшенное в неё до входа не переживёт вход.
    request.session.flush()
    auth.login(request, user)


@form_page
def register(request):
    if request.user.is_authenticated:
        return redirect("account")
    login = request.POST.get("login", "")
    error = None
    if request.method == "POST":
        password = request.POST.get("password", "")
        try:
            if password != request.POST.get("password2", ""):
                raise AccountError("Пароли не совпадают")
            user = services.register(login, password)
        except AccountError as e:
            error = str(e)
        else:
            start_session(request, user)
            messages.success(request, f"Готово: вы зарегистрированы как {user.login}")
            return redirect("account")
    return render(request, "access/register.html", {"login": login, "error": error},
                  status=400 if error else 200)


@form_page
def login(request):
    target = safe_next(request.POST.get("next") or request.GET.get("next"))
    if request.user.is_authenticated:
        return redirect(target)
    login = request.POST.get("login", "")
    error = None
    if request.method == "POST":
        attempt = services.authenticate(login, request.POST.get("password", ""))
        if attempt.user:
            start_session(request, attempt.user)
            messages.success(request, f"Вы вошли как {attempt.user.login}")
            return redirect(target)
        # Одно сообщение для «нет логина» и «не тот пароль»: не подсказываем, какие логины есть.
        error = (f"Слишком много неверных попыток. Попробуйте через {(attempt.locked + 59) // 60} мин."
                 if attempt.locked else "Неверный логин или пароль")
    return render(request, "access/login.html", {"login": login, "next": target, "error": error},
                  status=401 if error else 200)


@require_POST
def logout(request):
    # Только POST с токеном: иначе выйти «за вас» могла бы чужая страница картинкой <img src=/logout>.
    auth.logout(request)
    messages.success(request, "Вы вышли")
    return redirect("index")


@form_page
@login_required
def account(request):
    error = None
    if request.method == "POST":
        new = request.POST.get("new", "")
        try:
            if new != request.POST.get("new2", ""):
                raise AccountError("Новые пароли не совпадают")
            services.change_password(request.user, request.POST.get("old", ""), new)
        except AccountError as e:
            error = str(e)
        else:
            # Смена пароля закрывает остальные сессии, эту оставляем.
            auth.update_session_auth_hash(request, request.user)
            messages.success(request, "Пароль изменён")
            return redirect("account")
    return render(request, "access/account.html", {"error": error}, status=400 if error else 200)


@require_safe
@admin_required
def admin_users(request):
    return render(request, "access/admin_users.html", {"users": User.objects.all(), "roles": ROLES})


@require_POST
@admin_required
def admin_set_role(request, user_id):
    try:
        user = services.set_role(user_id, request.POST.get("role", ""))
        messages.success(request, f"{user.login}: роль «{'админ' if user.is_admin else 'пользователь'}»")
    except AccountError as error:
        messages.error(request, str(error))
    return redirect("admin_users")


@require_POST
@admin_required
def admin_delete(request, user_id):
    if user_id == request.user.pk:
        messages.error(request, "Себя удалить нельзя")
    else:
        try:
            services.delete(user_id)
            messages.success(request, "Пользователь удалён")
        except AccountError as error:
            messages.error(request, str(error))
    return redirect("admin_users")
