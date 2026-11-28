from datetime import date

import pytest

from journals.orcid import Work
from journals.portfolio import check
from journals.vak import VakList, parse_rows, save
from journals.whitelist import Card, SourceUnavailable
from test_vak import ROWS


@pytest.fixture
def index(tmp_path):
    save(parse_rows(ROWS), date(2026, 2, 11), tmp_path / "v.sqlite")
    return VakList(tmp_path / "v.sqlite").index


def work(title, journal=None, issns=(), when="2024", kind="journal-article"):
    return Work(title, journal, tuple(issns), None, int(when[-4:]) if when else None, when, kind)


class Whitelist:
    def __init__(self, cards=None, down=False):
        self.cards, self.down, self.asked = cards or {}, down, []

    def level_card(self, issns):
        self.asked.append(tuple(issns))
        if self.down:
            raise SourceUnavailable("не отвечает")
        return next((self.cards[i] for i in issns if i in self.cards), None)


CARD = Card(1, "", ["2307-8162"], included="09.09.2022", levels={2023: 3, 2025: 4})
WORKS = [
    work("Моя статья", issns=["2307-8162"], when="03.2024"),
    work("Ранняя", journal="System Analysis & Mathematical Modeling", when="2021"),
    work("Где-то ещё", journal="Неизвестный журнал", issns=["9999-9999"]),
    work("Монография", kind="book"),
]


def test_each_article_gets_both_verdicts(index):
    result = check(WORKS, index, Whitelist({"2307-8162": CARD}), ["1.2.2"])
    rows = {r.work.title: r for r in result.rows}
    mine = rows["Моя статья"]
    assert mine.found_by == "ISSN" and mine.vak.status == "yes"
    assert mine.wl.status == "in" and mine.wl.level == 3
    early = rows["Ранняя"]
    assert early.found_by == "название" and early.vak.status in ("no", "other")
    assert rows["Где-то ещё"].vak.status == "not_listed" and rows["Где-то ещё"].wl.status == "not_in"


def test_summary_counts_only_full_matches(index):
    result = check(WORKS, index, Whitelist({"2307-8162": CARD}), ["1.2.2"])
    assert result.counted == 1 and result.total == 3
    assert result.skipped == 1  # монография не статья в журнале


def test_whitelist_is_asked_once_per_journal(index):
    works = [work("Первая", issns=["2307-8162"]), work("Вторая", issns=["2307-8162"])]
    wl = Whitelist({"2307-8162": CARD})
    check(works, index, wl, ["1.2.2"])
    assert wl.asked == [("2307-8162",)]


def test_dead_site_is_unknown_not_absent(index):
    result = check(WORKS[:1], index, Whitelist(down=True), ["1.2.2"])
    assert result.rows[0].wl.status == "unknown" and result.site_down
    assert result.rows[0].vak.status == "yes"


def test_article_without_date_or_journal(index):
    result = check([work("Без даты", issns=["2307-8162"], when=""), work("Без журнала")],
                   index, Whitelist(), ["1.2.2"])
    no_date, no_journal = result.rows
    assert no_date.vak is None and no_date.note == "в ORCID нет даты публикации"
    assert no_journal.vak.status == "not_listed" and no_journal.note == "в ORCID не указан журнал"


def test_without_code_any_specialty_counts(index):
    result = check(WORKS[:1], index, Whitelist(), [])
    assert result.rows[0].vak.status == "yes" and result.counted == 1


def test_level_card_needs_one_api_request_and_keeps_inclusion_date():
    from test_whitelist import client

    wl = client(**{"/api/record-sources/2307-8162/level": "level_31837.json"})
    card = wl.level_card(["1111-1111", "2307-8162"])
    assert card.id == 31837 and card.included == "09.09.2025" and card.levels == {2025: 4}
    assert [path for path, _ in wl._session.calls] == [
        "/api/record-sources/1111-1111/level", "/api/record-sources/2307-8162/level"]
    assert wl.level_card(["1111-1111"]) is None


def make_client(tmp_path, fetch):
    from test_interfaces import FakeWhitelist
    from web import create_app

    class WL(FakeWhitelist, Whitelist):
        def __init__(self):
            FakeWhitelist.__init__(self)
            Whitelist.__init__(self, {"2307-8162": CARD})

    save(parse_rows(ROWS), date(2026, 2, 11), tmp_path / "w.sqlite")
    return create_app(WL(), VakList(tmp_path / "w.sqlite"), orcid_works=fetch).test_client()


def test_portfolio_page_and_api(tmp_path):
    asked = []

    def fetch(orcid):
        asked.append(orcid)
        return WORKS

    client = make_client(tmp_path, fetch)
    page = client.get("/portfolio?orcid=https://orcid.org/0000-0002-1825-0097&code=1.2.2").text
    assert asked == ["0000-0002-1825-0097"]
    assert "Моя статья" in page and "засчитается" in page and "Монография" not in page
    data = client.get("/api/orcid?id=0000-0002-1825-0097&code=1.2.2").json
    assert data["counted"] == 1 and data["works"][0]["vak"] == "yes" and data["works"][0]["level"] == 3


def test_portfolio_errors(tmp_path):
    from journals.orcid import OrcidNotFound, OrcidUnavailable

    def missing(orcid):
        raise OrcidNotFound(orcid)

    def down(orcid):
        raise OrcidUnavailable("нет")

    assert "не похоже на ORCID" in make_client(tmp_path, missing).get("/portfolio?orcid=123").text.replace("Это не", "не")
    assert make_client(tmp_path, missing).get("/api/orcid?id=0000-0002-1825-0097").status_code == 404
    response = make_client(tmp_path, down).get("/portfolio?orcid=0000-0002-1825-0097")
    assert response.status_code == 503 and "не отвечает" in response.text
    assert make_client(tmp_path, down).get("/api/orcid?id=x").status_code == 400
