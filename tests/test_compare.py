from datetime import date

from journals import vak
from journals.whitelist import Card, Quartile
from test_extra import ROWS
from test_interfaces import FakeWhitelist
from web import create_app


class TwoJournals(FakeWhitelist):
    CARDS = {
        "2307-8162": Card(1, "IJOIT", ["2307-8162"], level=4, level_year=2025, included="09.09.2025"),
        "2713-1734": Card(2, "SAMM", ["2713-1734"], level=3, level_year=2025, included="09.09.2025",
                          quartiles=[Quartile("SJR", "Math", 2025, "Q2")]),
    }

    def lookup(self, query):
        from journals.whitelist import SearchResult
        return self.CARDS.get(query), SearchResult((), 0)


def client(tmp_path, whitelist=None):
    vak.save(vak.parse_rows(ROWS), date(2026, 11, 2), tmp_path / "v.sqlite")
    return create_app(whitelist or TwoJournals(), vak.VakList(tmp_path / "v.sqlite")).test_client()


def test_side_by_side_with_shared_specialties(tmp_path):
    page = client(tmp_path).get("/compare?q=2307-8162&q=2713-1734").text
    assert "IJOIT" in page and "SAMM" in page and "Q2" in page
    assert "Общие специальности ВАК: 1" in page and "/vak?code=1.2.2" in page


def test_unknown_journal_is_named(tmp_path):
    page = client(tmp_path).get("/compare?q=2307-8162&q=абракадабра").text
    assert "«абракадабра» не найден" in page and "IJOIT" in page


def test_at_most_three_and_empty_form(tmp_path):
    c = client(tmp_path)
    assert c.get("/compare?" + "&".join(["q=2307-8162"] * 5)).text.count('name="q"') == 3
    assert "Введите от двух до трёх" in c.get("/compare").text


def test_dead_site_still_compares_vak_part(tmp_path):
    page = client(tmp_path, FakeWhitelist(down=True)).get("/compare?q=2307-8162&q=2713-1734").text
    assert "не ответил" in page and "Общие специальности ВАК: 1" in page
