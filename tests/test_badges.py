from datetime import date

import pytest

from journals.vak import VakList, parse_rows, save
from journals.whitelist import Level
from test_interfaces import FakeWhitelist
from test_vak import ROWS
from web import create_app


class Whitelist(FakeWhitelist):
    def __init__(self, cached=None, live=None, down=False):
        super().__init__()
        self.cached, self.live, self.down, self.asked = cached or {}, live or {}, down, []

    def cached_level(self, issn):
        return self.cached.get(issn, "unknown")

    def levels(self, issns):
        self.asked.append(list(issns))
        return {} if self.down else {i: self.live.get(i) for i in issns}


@pytest.fixture
def app_with(tmp_path):
    save(parse_rows(ROWS), date(2026, 2, 11), tmp_path / "v.sqlite")
    return lambda wl: create_app(wl, VakList(tmp_path / "v.sqlite")).test_client()


def test_badges_join_vak_and_white_list(app_with):
    wl = Whitelist(cached={"2307-8162": Level(1, 4, 2025, None)}, live={"2713-1734": None})
    data = app_with(wl).get("/api/badges?issn=2307-8162,2713-1734,0000-0000").json
    assert data["2307-8162"]["vak"] == ["1.2.2", "2.3.5", "2.3.8"] and data["2307-8162"]["level"] == 4
    assert data["2307-8162"]["white_list"] == "in"
    assert data["2713-1734"]["white_list"] == "not_in" and data["2713-1734"]["vak"] == ["1.2.2"]
    # Сохранённое не спрашивается заново, а в сеть уходят только неизвестные.
    assert wl.asked == [["2713-1734", "0000-0000"]]
    assert data["0000-0000"] == {"title": None, "vak": [], "white_list": "not_in", "level": None,
                                 "level_year": None, "excluded": None}


def test_badges_dead_site_is_unknown(app_with):
    data = app_with(Whitelist(down=True)).get("/api/badges?issn=2307-8162").json
    assert data["2307-8162"]["white_list"] == "unknown" and data["2307-8162"]["vak"]


def test_badges_need_issn(app_with):
    assert app_with(Whitelist()).get("/api/badges?issn=abc").status_code == 400
