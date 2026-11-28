from datetime import date

from journals.rating import rate
from journals.vak import VakHit
from journals.whitelist import Level, Quartile


def hit(title, issn):
    return VakHit(title, (issn,) if issn else (), "1.2.2", date(2022, 2, 1))


class Cache:
    """Сохранённые ответы РЦНИ: уровень по ISSN и квартили по id карточки."""

    def __init__(self, levels, quartiles):
        self.levels, self.quartiles = levels, quartiles

    def cached_level(self, issn):
        return self.levels.get(issn, "unknown")

    def cached_quartiles(self, journal_id):
        return self.quartiles.get(journal_id)


CACHE = Cache(
    levels={"1111-1111": Level(1, 1, 2025, None), "2222-2222": Level(2, 3, 2025, None),
            "3333-3333": None, "4444-4444": Level(4, 2, 2025, "01.03.2025")},
    quartiles={1: [Quartile("SJR", "Math", 2025, "Q2"), Quartile("SJR", "CS", 2025, "Q1"),
                   Quartile("SJR", "Math", 2023, "Q4")],
               2: []},
)
ARTICLES = {"1111-1111": ["a"] * 30, "2222-2222": ["b"] * 3, "3333-3333": []}


def by_title(rated):
    return {r.hit.title: r for r in rated}


def test_points_add_up_and_are_explained():
    rated = by_title(rate([hit("A", "1111-1111"), hit("B", "2222-2222")], CACHE, ARTICLES))
    a = rated["A"]
    # Уровень 1 → 4, лучший квартиль последнего года Q1 → 3, 30 статей в OpenAlex → 1.
    assert a.score == 8 and a.complete
    assert [p.points for p in a.parts] == [4, 3, 1]
    assert "Q1" in a.parts[1].text and "уровень 1" in a.parts[0].text
    b = rated["B"]
    assert b.score == 2 and [p.points for p in b.parts] == [2, 0, 0]
    assert "квартиля нет" in b.parts[1].text


def test_order_and_shared_places():
    hits = [hit("Б-журнал", "2222-2222"), hit("А-журнал", "1111-1111"), hit("В-журнал", "2222-2222")]
    rated = rate(hits, CACHE, ARTICLES)
    assert [r.hit.title for r in rated] == ["А-журнал", "Б-журнал", "В-журнал"]
    assert [r.place for r in rated] == [1, 2, 2]


def test_missing_data_is_not_zero():
    r = rate([hit("Неизвестный", "9999-9999")], CACHE, ARTICLES)[0]
    assert not r.complete and [p.points for p in r.parts] == [None, None, None]
    assert "нет сохранённого ответа" in r.parts[0].text


def test_not_in_list_and_excluded_get_zero_for_level():
    rated = by_title(rate([hit("Нет", "3333-3333"), hit("Искл", "4444-4444")], CACHE, ARTICLES))
    assert rated["Нет"].parts[0].points == 0 and "нет в Белом списке" in rated["Нет"].parts[0].text
    assert rated["Нет"].parts[1].points == 0
    assert rated["Искл"].parts[0].points == 0 and "исключён" in rated["Искл"].parts[0].text


def test_complete_journals_go_before_incomplete_with_same_score():
    rated = rate([hit("Неизвестный", "9999-9999"), hit("Нет", "3333-3333")], CACHE, ARTICLES)
    assert [r.hit.title for r in rated] == ["Нет", "Неизвестный"]


def test_journal_without_issn():
    r = rate([hit("Без ISSN", None)], CACHE, ARTICLES)[0]
    assert r.score == 0 and not r.complete


def test_client_reads_quartiles_only_from_cache(tmp_path):
    from pathlib import Path

    from journals.whitelist import Page, WhitelistClient

    class NoNetwork:
        def get(self, *args, **kwargs):
            raise AssertionError("рейтинг не должен ходить в сеть")

    client = WhitelistClient(session=NoNetwork(), cache_path=tmp_path / "c.sqlite")
    html = (Path(__file__).parent / "fixtures" / "quartiles_4456.html").read_text()
    key = "/ru/record-sources/quartiles/4456/?" + str(sorted(
        {"sort": "Year", "order": "Desc", "pagesize": "100"}.items()))
    client._disk.put(key, Page(200, html))
    assert client.cached_quartiles(4456)
    assert client.cached_quartiles(1) is None


def test_rating_page_and_api(tmp_path):
    from test_interfaces import ROWS, FakeWhitelist
    from journals.vak import VakList, parse_rows, save
    from web import create_app

    class Whitelist(FakeWhitelist, Cache):
        def __init__(self):
            FakeWhitelist.__init__(self)
            Cache.__init__(self, {"2307-8162": Level(1, 2, 2025, None)}, {1: []})

    save(parse_rows(ROWS), date(2026, 2, 11), tmp_path / "v.sqlite")
    client = create_app(Whitelist(), VakList(tmp_path / "v.sqlite")).test_client()
    page = client.get("/rating?code=1.2.2").text
    assert "Сводный рейтинг, 1.2.2" in page and "уровень 2 (2025)" in page
    data = client.get("/api/rating?code=1.2.2").json
    assert data["journals"][0]["issn"] == ["2307-8162"] and data["journals"][0]["place"] == 1
    assert client.get("/api/rating").status_code == 400
