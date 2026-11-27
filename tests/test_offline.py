"""Запасной режим: ответы РЦНИ сохраняются на диск и выручают, когда сайт лежит."""

import pytest
import requests

from journals import whitelist as wl
from test_whitelist import FakeSession, SEARCH, journal_routes

TODAY = "27.11.2026"


class Switch(FakeSession):
    """Сайт, который можно «положить»."""

    down = False

    def get(self, url, params=None, timeout=None):
        if self.down:
            raise requests.ConnectionError
        return super().get(url, params, timeout)


def fresh(session, tmp_path):
    return wl.WhitelistClient(session, cache_path=tmp_path / "cache.sqlite")


def test_saved_answer_is_served_when_site_is_down(tmp_path, monkeypatch):
    site = Switch(journal_routes(31837, "search_one.html", issn="2307-8162"))
    fresh(site, tmp_path).lookup("2307-8162")
    site.down = True
    monkeypatch.setattr(wl, "CACHE_TTL", -1)  # копия устарела, сайт лежит
    # Новый клиент — как после перезапуска сервиса: память пуста, остался только диск.
    card, result = fresh(site, tmp_path).lookup("2307-8162")
    assert card.id == 31837 and card.level == 4
    assert card.saved_on and result.saved_on


def test_fresh_answer_is_not_marked_as_saved(tmp_path):
    site = Switch(journal_routes(31837, "search_one.html", issn="2307-8162"))
    card, result = fresh(site, tmp_path).lookup("2307-8162")
    assert card.saved_on is None and result.saved_on is None


def test_unknown_journal_still_fails_honestly(tmp_path):
    site = Switch({SEARCH: "search_none.html"})
    site.down = True
    with pytest.raises(wl.SourceUnavailable):
        fresh(site, tmp_path).search("1111-1111")


def test_restart_reuses_disk_without_network(tmp_path):
    site = Switch({SEARCH: "search_none.html"})
    fresh(site, tmp_path).search("x")
    calls = len(site.calls)
    assert fresh(site, tmp_path).search("x").saved_on is None  # свежий ответ с диска
    assert len(site.calls) == calls


def test_old_disk_answer_is_refreshed_when_site_is_up(tmp_path, monkeypatch):
    site = Switch({SEARCH: "search_none.html"})
    fresh(site, tmp_path).search("x")
    monkeypatch.setattr(wl, "CACHE_TTL", -1)
    fresh(site, tmp_path).search("x")
    assert sum(path == SEARCH for path, _ in site.calls) == 2


def test_server_error_falls_back_too(tmp_path, monkeypatch):
    class Broken(Switch):
        def get(self, url, params=None, timeout=None):
            response = super().get(url, params, timeout)
            if self.down:
                response.status_code = 503
            return response

    site = Broken({SEARCH: "search_none.html"})
    fresh(site, tmp_path).search("x")
    site.down = True
    monkeypatch.setattr(wl, "CACHE_TTL", -1)
    site.get = lambda *a, **k: type("R", (), {"status_code": 503, "text": ""})()
    assert fresh(site, tmp_path).search("x").saved_on


def test_without_cache_path_nothing_is_written(tmp_path):
    wl.WhitelistClient(Switch({SEARCH: "search_none.html"})).search("x")
    assert list(tmp_path.iterdir()) == []


def test_web_and_bot_show_the_saved_date(tmp_path):
    from journals import messages
    from journals.whitelist import Card
    card = Card(1, "Журнал", ["2307-8162"], included="09.09.2025", saved_on=TODAY)
    assert f"данные на {TODAY}" in messages.card_message(card)
    from test_interfaces import FakeWhitelist
    from web import create_app
    from journals.vak import VakList
    page = create_app(FakeWhitelist(card=card), VakList(tmp_path / "no.sqlite")).test_client().get("/?q=x").text
    assert f"данные на {TODAY}" in page
