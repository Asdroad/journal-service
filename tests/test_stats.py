from datetime import date
from pathlib import Path

from journals import stats, vak
from journals.whitelist import Card, Level, WhitelistClient
from test_whitelist import FakeSession

ROWS = [
    ["1.", "А", "1111-1111", "1.2.2. М (технические науки),\n5.2.4. Ф (экономические науки)", "с 01.02.2022"],
    ["2.", "Б", "2222-2222", "1.2.2. М (технические науки)", "с 01.02.2022\nпо 01.06.2024"],
    ["3.", "В", "3333-3333", "1.2.2. М (физико-математические науки)", "с 01.03.2025"],
    ["4.", "Г", "4444-4444", "1.2.2. М (технические науки)", "с 28.12.2018\nпо 16.10.2022"],
]


def index(tmp_path):
    vak.save(vak.parse_rows(ROWS), date(2026, 11, 2), tmp_path / "v.sqlite")
    return vak.VakList(tmp_path / "v.sqlite").index


def test_by_science_counts_each_journal_once_per_branch(tmp_path):
    bars = {b.label: b.value for b in stats.by_science(index(tmp_path), date(2026, 11, 25))}
    assert bars == {"технические": 1, "экономические": 1, "физико-математические": 1}


def test_by_year(tmp_path):
    bars = [(b.label, b.value) for b in stats.by_year(index(tmp_path))]
    assert bars[0] == ("2019", 1)                  # только «Г», с 28.12.2018
    assert ("2023", 2) in bars and ("2025", 1) in bars
    assert bars[-1] == ("02.11.2026", 2)


class Cached:
    def __init__(self, answers):
        self.answers = answers

    def cached_level(self, issn):
        return self.answers.get(issn, "unknown")


def test_levels_use_only_saved_answers(tmp_path):
    ix = index(tmp_path)
    bars, known, total = stats.levels(ix, ["1.2.2"], Cached({"1111-1111": Level(1, 2, 2025, None), "3333-3333": None}))
    assert [(b.label, b.value) for b in bars] == [("2", 1), ("нет в БС", 1)] and (known, total) == (2, 2)


def test_cached_level_reads_disk_without_network(tmp_path):
    class Dead(FakeSession):
        def get(self, *a, **k):
            raise AssertionError("в сеть ходить нельзя")

    client = WhitelistClient(Dead({}), cache_path=tmp_path / "c.sqlite")
    assert client.cached_level("2405-8440") == "unknown"
    from journals.whitelist import Page
    fixture = Path(__file__).parent / "fixtures" / "level_8032.json"
    client._disk.put("/api/record-sources/2405-8440/level?[]", Page(200, fixture.read_text(encoding="utf-8")))
    level = client.cached_level("2405-8440")
    assert level.excluded == "11.07.2024"


def test_page(tmp_path):
    from test_interfaces import FakeWhitelist
    from web import create_app

    class WithCache(FakeWhitelist):
        def cached_level(self, issn):
            return Level(1, 1, 2025, None)

    page = create_app(WithCache(), vak.VakList(tmp_path / "v.sqlite") if index(tmp_path) else None).test_client().get("/stats").text
    assert "Журналы по отраслям науки" in page and "технические" in page and "Известно для 2 из 2" in page
