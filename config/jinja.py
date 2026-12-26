"""Jinja2 как шаблонизатор Django: что доступно в шаблонах кроме переданного из представления."""

from urllib.parse import urlencode

from django.templatetags.static import static
from django.urls import reverse
from jinja2 import Environment

from journals import pace
from journals.messages import IN_YEAR, card_status


def url(name: str, *args, **query) -> str:
    """Адрес страницы: позиционные аргументы — части пути, именованные — параметры после «?»."""
    query = {key: value for key, value in query.items() if value is not None}
    return reverse(name, args=args) + ("?" + urlencode(query, doseq=True) if query else "")


def environment(**options) -> Environment:
    env = Environment(**options)
    env.globals.update(url=url, static=static, IN_YEAR=IN_YEAR, plural=pace.plural)
    env.filters["card_status"] = card_status
    return env
