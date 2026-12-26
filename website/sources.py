"""Источники данных, общие для страниц и API: Белый список, перечень ВАК, ORCID, сроки публикации."""

from functools import cached_property

from journals import pace as pacing
from journals.vak import VakList
from journals.whitelist import DEFAULT_CACHE, WhitelistClient


class Sources:
    """Открывает источники при первом обращении: командам вроде migrate они не нужны.
    Готовые источники в аргументах — для тестов."""

    def __init__(self, whitelist=None, vak=None, orcid_works=None, pace: dict | None = None):
        ready = {"whitelist": whitelist, "vak": vak, "orcid_works": orcid_works}
        self.__dict__.update({name: value for name, value in ready.items() if value is not None})
        self._pace = pace

    @cached_property
    def whitelist(self) -> WhitelistClient:
        return WhitelistClient(cache_path=DEFAULT_CACHE)

    @cached_property
    def vak(self) -> VakList:
        return VakList()

    @cached_property
    def orcid_works(self):
        from journals.orcid import fetch_works

        return fetch_works

    def pace(self) -> dict:
        # Без готовых данных читаем базу на каждый запрос: она маленькая и дособирается, пока сайт работает.
        return self._pace if self._pace is not None else pacing.load()


_current = Sources()


def sources() -> Sources:
    return _current


def use(new: Sources) -> Sources:
    """Подменить источники; возвращает прежние."""
    global _current
    old, _current = _current, new
    return old
