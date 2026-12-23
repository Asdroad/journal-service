"""Сроки и оплата публикации: срок из DOAJ, выпуски в год из OpenAlex, сортировка «быстрые сначала»."""

from datetime import date

import pytest

import collect_pace
from journals import pace, vak
from test_interfaces import FakeWhitelist
from journals.whitelist import Card
from web import create_app

DOAJ_FREE = {"total": 1, "results": [{"bibjson": {
    "apc": {"has_apc": False, "url": "http://injoit.org/about"}, "publication_time_weeks": 4}}]}
DOAJ_PAID = {"total": 1, "results": [{"bibjson": {
    "apc": {"has_apc": True, "max": [{"price": 30000, "currency": "RUB"}, {"price": 380, "currency": "USD"}],
            "url": "https://example.org/fees"}, "publication_time_weeks": 16}}]}
DOAJ_NONE = {"total": 0, "results": []}


def works(issues, extra_without_issue=0):
    items = [{"biblio": {"volume": "12", "issue": str(n)}} for n in issues]
    items += [{"biblio": {"volume": "12", "issue": None}}] * extra_without_issue
    return {"meta": {"count": len(items)}, "results": items}


def test_doaj_free_journal_gives_weeks_and_no_fee():
    found = pace.parse_doaj(DOAJ_FREE)
    assert found == {"in_doaj": True, "weeks": 4, "has_apc": False, "apc": "", "apc_url": "http://injoit.org/about"}


def test_doaj_paid_journal_shows_every_price():
    found = pace.parse_doaj(DOAJ_PAID)
    assert found["has_apc"] is True and found["weeks"] == 16
    assert found["apc"] == "30 000 RUB / 380 USD"


def test_journal_missing_from_doaj_is_unknown_not_free():
    # Нет в DOAJ — не значит «бесплатно»: оплату просто не знаем.
    assert pace.parse_doaj(DOAJ_NONE) == {"in_doaj": False, "weeks": None, "has_apc": None, "apc": "",
                                          "apc_url": ""}


def test_openalex_counts_works_and_distinct_issues():
    # Статьи одного выпуска считаются один раз; статьи без номера выпуска — только в статьях.
    assert pace.parse_works(works([1, 1, 2, 3, 4, 4], extra_without_issue=2)) == (8, 4)
    assert pace.parse_works(works([], extra_without_issue=3)) == (3, None)


def test_issue_interval_in_months():
    assert pace.Pace(issues=4).months_between_issues == 3
    assert pace.Pace(issues=12).months_between_issues == 1
    assert pace.Pace(issues=None).months_between_issues is None


def test_store_round_trip(tmp_path):
    store = pace.PaceStore(tmp_path / "p.sqlite")
    store.put("2307-8162", pace.Pace(weeks=4, has_apc=False, issues=12, works=190, year=2025, in_doaj=True))
    assert store.done() == {"2307-8162"}
    assert pace.load(tmp_path / "p.sqlite")["2307-8162"].weeks == 4
    assert pace.load(tmp_path / "missing.sqlite") == {}


ROWS = [
    ["1.", "Медленный", "1111-1111", "1.2.2. М (технические науки)", "с 01.02.2022"],
    ["2.", "Быстрый", "2222-2222", "1.2.2. М (технические науки)", "с 01.02.2022"],
    ["3.", "Частый", "3333-3333", "1.2.2. М (технические науки)", "с 01.02.2022"],
    ["4.", "Редкий", "4444-4444", "1.2.2. М (технические науки)", "с 01.02.2022"],
    ["5.", "Неизвестный", "5555-5555", "1.2.2. М (технические науки)", "с 01.02.2022"],
]
DATA = {
    "1111-1111": pace.Pace(weeks=30, has_apc=True, apc="5 000 RUB", in_doaj=True, issues=4),
    "2222-2222": pace.Pace(weeks=6, has_apc=False, in_doaj=True, issues=4),
    "3333-3333": pace.Pace(issues=12, works=200, year=2025),
    "4444-4444": pace.Pace(issues=2, works=30, year=2025),
}


@pytest.fixture
def index(tmp_path):
    vak.save(vak.parse_rows(ROWS), date(2026, 11, 2), tmp_path / "v.sqlite")
    return vak.VakList(tmp_path / "v.sqlite")


def test_fast_first(index):
    result = pace.for_specialty(index.index, ["1.2.2"], DATA)
    # Сначала известный срок по DOAJ (короче — выше), потом по частоте выпусков, неизвестные в конце.
    assert [r.title for r in result.rows] == ["Быстрый", "Медленный", "Частый", "Редкий", "Неизвестный"]
    assert (result.with_weeks, result.with_issues, result.paid, result.free, result.total) == (2, 4, 1, 1, 5)


def test_pace_page_lists_journals_and_warns_about_fees(index):
    client = create_app(FakeWhitelist(), index, pace=DATA).test_client()
    page = client.get("/pace?code=1.2.2").get_data(as_text=True)
    assert page.index("Быстрый") < page.index("Медленный") < page.index("Частый")
    assert "6 недель" in page and "5 000 RUB" in page and "раз в 1 мес." in page
    assert "уточните на сайте журнала" in page
    assert client.get("/pace?code=xx").status_code == 200


def test_card_shows_pace(index):
    card = Card(1, "Быстрый", ["2222-2222"], level=2, level_year=2025)
    client = create_app(FakeWhitelist(card=card), index, pace=DATA).test_client()
    page = client.get("/?q=2222-2222").get_data(as_text=True)
    assert "Сроки и оплата" in page and "6 недель" in page and "бесплатно" in page


def test_card_without_data_shows_plain_notice(index):
    card = Card(5, "Неизвестный", ["5555-5555"], level=2, level_year=2025)
    client = create_app(FakeWhitelist(card=card), index, pace=DATA).test_client()
    page = client.get("/?q=5555-5555").get_data(as_text=True)
    assert "Сроки и оплата" in page and "уточните на сайте журнала" in page


def fake_get(doaj, works):
    """Подмена запросов: по адресу понимаем, к какому сервису идём; works=429 — OpenAlex исчерпал лимит."""
    def get(url, **params):
        if "doaj" in url:
            return doaj
        if works == 429:
            raise collect_pace.Limited
        return works
    return get


def test_collector_keeps_doaj_when_openalex_is_out_of_budget():
    found = collect_pace.collect(fake_get(DOAJ_PAID, 429), ("1111-1111",), 2025)
    assert found.weeks == 16 and found.apc and not found.counted and found.issues is None


def test_collector_adds_issues_later_without_losing_doaj():
    first = collect_pace.collect(fake_get(DOAJ_PAID, 429), ("1111-1111",), 2025)
    later = collect_pace.collect(fake_get(None, works([1, 2, 3, 4])), ("1111-1111",), 2025, previous=first)
    assert (later.weeks, later.issues, later.counted) == (16, 4, True)


def test_collector_skips_journal_on_network_error():
    assert collect_pace.collect(fake_get(None, works([1])), ("1111-1111",), 2025) is None
