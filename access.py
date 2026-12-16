"""Доступ на сайте: регистрация, вход и выход, личный кабинет и админка.

Кто вошёл — хранит подписанная cookie сессии Flask (в ней только id пользователя).
Роль каждый раз читается из базы, поэтому разжалованный админ теряет доступ сразу,
а не когда истечёт cookie.
"""

import secrets
from functools import wraps
from pathlib import Path

from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template, request, session,
                   url_for)

from journals.accounts import ROLES, AccountError, Accounts

SECRET_FILE = Path(__file__).resolve().parent / "data" / "secret_key"

bp = Blueprint("access", __name__)


def secret_key(path: Path = SECRET_FILE) -> str:
    """Ключ подписи cookie: из .env (SECRET_KEY) или созданный один раз и сохранённый в data/.

    Ключ в коде знал бы каждый, кто видел репозиторий, и мог бы подделать вход админом.
    """
    import os

    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_hex(32))
        path.chmod(0o600)
    return path.read_text().strip()


def accounts() -> Accounts:
    return current_app.extensions["accounts"]


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("access.login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)
    return wrapper


def role_required(role):
    """Гостя отправляет на вход, вошедшего без нужной роли — на 403."""
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if g.user is None:
                return redirect(url_for("access.login", next=request.full_path.rstrip("?")))
            if g.user.role != role:
                abort(403)
            return view(*args, **kwargs)
        return wrapper
    return decorator


def csrf_token() -> str:
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def safe_next(target: str | None) -> str:
    # Только свой путь: иначе ссылка «войти» могла бы после входа увести на чужой сайт.
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return url_for("index")


@bp.before_app_request
def load_user():
    user_id = session.get("user_id")
    g.user = accounts().get(user_id) if user_id else None
    if user_id and g.user is None:
        session.clear()  # пользователя удалили, пока он был на сайте
    if request.method == "POST" and request.endpoint and request.endpoint.startswith("access."):
        sent = request.form.get("csrf", "")
        if not sent or not secrets.compare_digest(sent, session.get("csrf", "")):
            abort(400, "Форма устарела: обновите страницу и отправьте ещё раз")


@bp.app_context_processor
def template_globals():
    return {"current_user": g.get("user"), "csrf_token": csrf_token}


@bp.app_errorhandler(403)
def forbidden(error):
    return render_template("access/forbidden.html", tab=None), 403


def start_session(user):
    # Новая сессия при входе: id сессии, подсмотренный до входа, ничего не даст.
    session.clear()
    session["user_id"] = user.id
    csrf_token()


@bp.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("access.account"))
    login = request.form.get("login", "")
    if request.method == "POST":
        password = request.form.get("password", "")
        try:
            if password != request.form.get("password2", ""):
                raise AccountError("Пароли не совпадают")
            user = accounts().register(login, password)
        except AccountError as error:
            return render_template("access/register.html", tab=None, login=login, error=str(error)), 400
        start_session(user)
        flash(f"Готово: вы зарегистрированы как {user.login}")
        return redirect(url_for("access.account"))
    return render_template("access/register.html", tab=None, login=login, error=None)


@bp.route("/login", methods=["GET", "POST"])
def login():
    target = safe_next(request.values.get("next"))
    if g.user:
        return redirect(target)
    login = request.form.get("login", "")
    if request.method == "POST":
        attempt = accounts().authenticate(login, request.form.get("password", ""))
        if attempt.user:
            start_session(attempt.user)
            flash(f"Вы вошли как {attempt.user.login}")
            return redirect(target)
        # Одно сообщение для «нет логина» и «не тот пароль»: не подсказываем, какие логины есть.
        error = (f"Слишком много неверных попыток. Попробуйте через {(attempt.locked + 59) // 60} мин."
                 if attempt.locked else "Неверный логин или пароль")
        return render_template("access/login.html", tab=None, login=login, next=target, error=error), 401
    return render_template("access/login.html", tab=None, login=login, next=target, error=None)


@bp.post("/logout")
def logout():
    # Только POST с токеном: иначе выйти «за вас» могла бы чужая страница картинкой <img src=/logout>.
    session.clear()
    flash("Вы вышли")
    return redirect(url_for("index"))


@bp.route("/account", methods=["GET", "POST"])
@login_required
def account():
    error = None
    if request.method == "POST":
        new = request.form.get("new", "")
        try:
            if new != request.form.get("new2", ""):
                raise AccountError("Новые пароли не совпадают")
            accounts().change_password(g.user.id, request.form.get("old", ""), new)
        except AccountError as e:
            error = str(e)
        else:
            flash("Пароль изменён")
            return redirect(url_for("access.account"))
    return render_template("access/account.html", tab=None, error=error), 400 if error else 200


@bp.get("/admin/users")
@role_required("admin")
def admin_users():
    return render_template("access/admin_users.html", tab=None, users=accounts().all(), roles=ROLES)


@bp.post("/admin/users/<int:user_id>/role")
@role_required("admin")
def admin_set_role(user_id):
    try:
        user = accounts().set_role(user_id, request.form.get("role", ""))
        flash(f"{user.login}: роль «{'админ' if user.is_admin else 'пользователь'}»")
    except AccountError as error:
        flash(str(error), "error")
    return redirect(url_for("access.admin_users"))


@bp.post("/admin/users/<int:user_id>/delete")
@role_required("admin")
def admin_delete(user_id):
    if user_id == g.user.id:
        flash("Себя удалить нельзя", "error")
    else:
        try:
            accounts().delete(user_id)
            flash("Пользователь удалён")
        except AccountError as error:
            flash(str(error), "error")
    return redirect(url_for("access.admin_users"))
