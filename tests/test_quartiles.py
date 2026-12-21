"""Квартили: топ журналов специальности, распределение Q1–Q4 и обратный поиск по квартилю."""

from datetime import date

import pytest

from journals import quartiles, vak
from journals.whitelist import Level, Quartile
from test_rating import Cache
from web import create_app
from test_interfaces import FakeWhitelist

ROWS = [
    ["1.", "Альфа", "1111-1111", "1.2.2. М (технические науки),\n2.3.5. П (технические науки)", "с 01.02.2022"],
    ["2.", "Бета", "2222-2222", "1.2.2. М (технические науки)", "с 01.02.2022"],
    ["3.", "Гамма", "3333-3333", "1.2.2. М (технические науки),\n2.3.5. П (технические науки)", "с 01.02.2022"],
    ["4.", "Дельта", "4444-4444", "2.3.5. П (технические науки)", "с 01.02.2022"],
    ["5.", "Неизвестный", "5555-5555", "1.2.2. М (технические науки)", "с 01.02.2022"],
    ["6.", "Вне списка", "6666-6666", "1.2.2. М (технические науки)", "с 01.02.2022"],
]

CACHE = Cache(
    levels={"1111-1111": Level(1, 2, 2025, None), "2222-2222": Level(2, 1, 2025, None),
            "3333-3333": Level(3, 1, 2025, None), "4444-4444": Level(4, 3, 2025, None),
            "6666-6666": None},
    quartiles={
        # Лучший квартиль последнего года: старый Q1 2023 не в счёт.
        1: [Quartile("SJR", "Math", 2025, "Q3"), Quartile("CiteScore", "CS", 2025, "Q1"),
            Quartile("SJR", "Math", 2023, "Q4")],
        2: [Quartile("SJR", "Math", 2025, "Q1")],
        3: [],
        4: [Quartile("SJR", "CS", 2025, "Q1")],
    },
)


@pytest.fixture
def index(tmp_path):
    vak.save(vak.parse_rows(ROWS), date(2026, 11, 2), tmp_path / "v.sqlite")
    return vak.VakList(tmp_path / "v.sqlite").index


def test_best_quartile_of_last_year():
    assert quartiles.journal_quartile(CACHE, ("1111-1111",)).value == "Q1"
    assert quartiles.journal_quartile(CACHE, ("3333-3333",)).value is None       # в БС, квартиля нет
    assert quartiles.journal_quartile(CACHE, ("6666-6666",)).value is None       # не в БС
    assert quartiles.journal_quartile(CACHE, ("5555-5555",)) is quartiles.UNKNOWN
    assert quartiles.journal_quartile(CACHE, ()) is quartiles.UNKNOWN


def test_specialty_top_and_distribution(index):
    result = quartiles.for_specialty(index, ["1.2.2"], CACHE)
    # Сначала Q1, внутри — лучший уровень Белого списка; неизвестные в конце, но не потеряны.
    assert [r.title for r in result.rows] == ["Бета", "Альфа", "Гамма", "Вне списка", "Неизвестный"]
    assert result.counts == {"Q1": 2, "Q2": 0, "Q3": 0, "Q4": 0, "нет квартиля": 2}
    assert (result.known, result.total) == (4, 5)
    assert result.rows[-1].quartile is quartiles.UNKNOWN


def test_reverse_from_quartile_to_specialties(index):
    result = quartiles.for_quartile(index, "Q1", CACHE)
    rows = {r.code: (r.count, r.known, r.total) for r in result.specialties}
    # 2.3.5: Альфа и Дельта — Q1, Гамма без квартиля → 2 из 3 известных.
    assert rows == {"2.3.5": (2, 3, 3), "1.2.2": (2, 4, 5)}
    assert [r.code for r in result.specialties] == ["2.3.5", "1.2.2"]   # при равном числе выше доля
    assert [j.title for j in result.journals] == ["Бета", "Альфа", "Дельта"]


def test_bad_quartile_is_rejected(index):
    with pytest.raises(ValueError):
        quartiles.for_quartile(index, "Q5", CACHE)


class WithCache(FakeWhitelist):
    def cached_level(self, issn):
        return CACHE.cached_level(issn)

    def cached_quartiles(self, journal_id):
        return CACHE.cached_quartiles(journal_id)


def client(index_path):
    return create_app(WithCache(), vak.VakList(index_path)).test_client()


def test_pages(index, tmp_path):
    c = client(tmp_path / "v.sqlite")
    page = c.get("/quartiles?code=1.2.2").text
    assert "Бета" in page and "Q1" in page and "4 из 5" in page
    page = c.get("/quartiles?q=Q1").text
    assert "2.3.5" in page and "Дельта" in page
    assert "Не похоже на код" in c.get("/quartiles?code=abc").text
    assert c.get("/quartiles?q=Q9").status_code == 400
    assert c.get("/quartiles").status_code == 200


# --- Сбор квартилей для всего перечня (warm_cache.py --quartiles) ---

import warm_cache
from journals import whitelist as wl
from test_whitelist import FakeSession


def test_client_saves_quartiles_page_once():
    session = FakeSession({"/ru/record-sources/quartiles/4456/": "quartiles_4456.html"})
    client = wl.WhitelistClient(session)
    assert client.cached_quartiles(4456) is None
    found = client.quartiles(4456)
    assert found and found == client.cached_quartiles(4456)
    client.quartiles(4456)
    assert len(session.calls) == 1   # второй раз — из сохранённого


def test_warm_quartiles_asks_only_journals_from_white_list(index):
    session = FakeSession({
        "/api/record-sources/1111-1111/level": "level_31837.json",
        "/ru/record-sources/quartiles/31837/": "quartiles_31837.html",
    })
    client = wl.WhitelistClient(session)
    counts = warm_cache.warm_quartiles(index, client, pause=0, log=lambda *a, **k: None,
                                       free_bytes=lambda: 10**12)
    asked = [path for path, _ in session.calls]
    # Уровень спрошен у каждого журнала с ISSN, квартили — только у того, что нашёлся в Белом списке.
    assert sum(p.endswith("/level") for p in asked) == 6
    assert asked.count("/ru/record-sources/quartiles/31837/") == 1
    assert counts == {"в Белом списке": 1, "нет в Белом списке": 5, "не ответил сайт": 0}


def test_warm_quartiles_stops_when_disk_is_almost_full(index):
    client = wl.WhitelistClient(FakeSession({}))
    counts = warm_cache.warm_quartiles(index, client, pause=0, log=lambda *a, **k: None, free_bytes=lambda: 10)
    assert counts["остановлено"] == "мало места на диске"


def test_warm_quartiles_does_not_refetch_old_answers(index, tmp_path, monkeypatch):
    """Прерванный сбор продолжают и через день: старый ответ для сбора — всё равно готовый."""
    routes = {"/api/record-sources/1111-1111/level": "level_31837.json",
              "/ru/record-sources/quartiles/31837/": "quartiles_31837.html"}
    run = dict(pause=0, log=lambda *a, **k: None, free_bytes=lambda: 10**12)
    first = warm_cache.warm_quartiles(index, wl.WhitelistClient(FakeSession(routes), tmp_path / "c.sqlite"), **run)
    monkeypatch.setattr(wl, "CACHE_TTL", 0)   # все сохранённые ответы разом «устарели»
    session = FakeSession(routes)
    second = warm_cache.warm_quartiles(index, wl.WhitelistClient(session, tmp_path / "c.sqlite"), **run)
    assert session.calls == [] and second == first


def test_saved_quartiles_are_parsed_once(monkeypatch):
    client = wl.WhitelistClient(FakeSession({"/ru/record-sources/quartiles/4456/": "quartiles_4456.html"}))
    client.quartiles(4456)
    parsed = []
    real = wl.parse_quartiles
    monkeypatch.setattr(wl, "parse_quartiles", lambda html: parsed.append(1) or real(html))
    # Обратный поиск перебирает весь перечень: разбирать тысячи страниц на каждый запрос нельзя.
    assert client.cached_quartiles(4456) == client.cached_quartiles(4456)
    assert len(parsed) == 1
