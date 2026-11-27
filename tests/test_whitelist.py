import json
from pathlib import Path

import pytest
import requests

from journals import whitelist as wl

FIXTURES = Path(__file__).parent / "fixtures"


def read(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeResponse:
    def __init__(self, text, status=200):
        self.text, self.status_code = text, status

    def json(self):
        return json.loads(self.text)


class FakeSession:
    """Сайт Белого списка из сохранённых страниц: путь → имя файла."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, params=None, timeout=None):
        path = url.removeprefix(wl.BASE_URL)
        self.calls.append((path, params))
        name = self.routes.get(path)
        return FakeResponse(read(name)) if name else FakeResponse("", 404)


SEARCH = "/ru/record-sources/"


def client(**routes):
    return wl.WhitelistClient(FakeSession(routes))


def journal_routes(journal_id, search, quartiles="quartiles_31837.html", issn=None):
    routes = {
        SEARCH: search,
        f"/ru/record-sources/details/{journal_id}/": f"card_{journal_id}.html",
        f"/ru/record-sources/quartiles/{journal_id}/": quartiles,
    }
    if issn:
        routes[f"/api/record-sources/{issn}/level"] = f"level_{journal_id}.json"
    return routes


@pytest.mark.parametrize(
    "text, expected",
    [
        ("2307-8162", "2307-8162"),
        ("23078162", "2307-8162"),
        ("ISSN 2307–8162", "2307-8162"),
        ("e-ISSN: 1234-567х", "1234-567X"),
        ("1234-567Х", "1234-567X"),
        ("Вестник 2307-8162", None),
        ("Вестник", None),
        ("", None),
    ],
)
def test_normalize_issn(text, expected):
    assert wl.normalize_issn(text) == expected


def test_title_ignores_case_punctuation_and_ampersand():
    assert wl.normalize_title("System Analysis & Mathematical  Modeling") == wl.normalize_title(
        "SYSTEM ANALYSIS AND MATHEMATICAL MODELING."
    )


def test_search_reads_hits():
    result = wl.parse_search(read("search_many.html"))
    assert result.hits[0] == wl.SearchHit(
        4456, "COMPUTATIONAL LINGUISTICS", ("1530-9312", "0891-2017"), "MIT PRESS"
    )
    assert result.total >= len(result.hits) > 1


def test_empty_search_is_not_an_error():
    result = wl.parse_search(read("search_none.html"))
    assert result.hits == () and result.total == 0


def test_unknown_markup_is_an_error_not_an_empty_answer():
    with pytest.raises(wl.SourceUnavailable):
        wl.parse_search("<html><body>Технические работы</body></html>")
    with pytest.raises(wl.SourceUnavailable):
        wl.parse_card(1, "<html></html>")


def test_card_without_quartile():
    card = wl.parse_card(31837, read("card_31837.html"))
    assert card.in_list and card.in_vak
    assert (card.level, card.level_year) == (4, 2025)
    assert card.issns == ["2307-8162"]
    assert (card.included, card.excluded) == ("09.09.2025", None)
    assert (card.languages, card.countries) == ("Русский", "Россия")
    assert wl.parse_quartiles(read("quartiles_31837.html")) == []


def test_quartiles_are_taken_for_latest_year_only():
    card = wl.Card(1, "x", [], quartiles=wl.parse_quartiles(read("quartiles_4456.html")))
    assert len({q.year for q in card.quartiles}) > 5
    assert {q.year for q in card.latest_quartiles} == {2025}
    assert {(q.source, q.value) for q in card.best_quartiles} == {("CiteScore", "Q1"), ("SJR", "Q1")}


def test_best_quartile_is_the_highest_one():
    card = wl.Card(
        1, "x", [],
        quartiles=[
            wl.Quartile("SJR", "A", 2024, "Q3"),
            wl.Quartile("SJR", "B", 2024, "Q2"),
            wl.Quartile("SJR", "C", 2020, "Q1"),
        ],
    )
    assert [q.value for q in card.best_quartiles] == ["Q2"]


def test_excluded_journal_is_not_in_list():
    c = client(**journal_routes(8032, "search_none.html", issn="2405-8440"))
    card = c.card(8032)
    assert card.excluded == "11.07.2024"
    assert card.in_list is False
    assert "Исключен" in card.notice


def test_latest_level_wins_and_empty_years_are_skipped():
    card = wl.Card(1, "x", [])
    wl.apply_level(card, {"level_2023": 1, "level_2025": 3, "level_2026": None})
    assert (card.level, card.level_year) == (3, 2025)


def test_lookup_exact_title_returns_card():
    c = client(**journal_routes(4456, "search_many.html", "quartiles_4456.html", "1530-9312"))
    card, _ = c.lookup("  computational   linguistics ")
    assert card.id == 4456 and card.level == 1


def test_lookup_partial_title_offers_a_choice():
    card, result = client(**journal_routes(4456, "search_many.html")).lookup("linguistics")
    assert card is None and len(result.hits) > 1


def test_single_inexact_hit_is_not_presented_as_the_answer():
    card, result = client(**journal_routes(31837, "search_one.html")).lookup("open information")
    assert card is None and len(result.hits) == 1


def test_search_asks_for_excluded_journals_too():
    c = client(**{SEARCH: "search_none.html"})
    c.search("2307-8162")
    assert c._session.calls[0][1]["disc"] == "true"


def test_repeated_request_is_cached():
    c = client(**{SEARCH: "search_none.html"})
    c.search("x")
    c.search("x")
    assert len(c._session.calls) == 1


def test_missing_card():
    assert client(**{"/ru/record-sources/quartiles/5/": "quartiles_31837.html"}).card(5) is None


def test_network_failure_is_reported_as_unavailable():
    class Broken:
        def get(self, *a, **k):
            raise requests.ConnectionError

    with pytest.raises(wl.SourceUnavailable):
        wl.WhitelistClient(Broken()).search("x")


@pytest.mark.parametrize(
    "query, stored",
    [
        ("System Analysis & Mathematical Modeling", "SYSTEM ANALYSIS AND MATHEMATICAL MODELING"),
        ("Pattern Recognition and Image Analysis", "PATTERN RECOGNITION & IMAGE ANALYSIS"),
    ],
)
def test_ampersand_and_word_and_are_interchangeable(query, stored):
    # Поиск сайта буквальный, а ВАК и РЦНИ пишут одно название по-разному.
    class Literal(FakeSession):
        def get(self, url, params=None, timeout=None):
            response = super().get(url, params, timeout)
            if params and "s" in params and params["s"].upper() == stored:
                response.text = read("search_many.html")
            return response

    c = wl.WhitelistClient(Literal({SEARCH: "search_none.html"}))
    assert c.search(query).hits


def test_after_failure_next_requests_fail_fast_for_a_while(monkeypatch):
    class Broken:
        calls = 0

        def get(self, *a, **k):
            Broken.calls += 1
            raise requests.ConnectionError

    now = [1000.0]
    monkeypatch.setattr(wl.time, "monotonic", lambda: now[0])
    c = wl.WhitelistClient(Broken())
    for query in ("a", "b", "c"):
        with pytest.raises(wl.SourceUnavailable):
            c.search(query)
    assert Broken.calls == 1
    now[0] += wl.PAUSE_AFTER_FAILURE + 1
    with pytest.raises(wl.SourceUnavailable):
        c.search("d")
    assert Broken.calls == 2


def test_cached_answer_survives_the_pause():
    c = client(**{SEARCH: "search_none.html"})
    c.search("x")
    c._down_until = float("inf")
    assert c.search("x").total == 0
