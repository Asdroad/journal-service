from datetime import date

import pytest

from journals import passport, references, vak, whitelist as wl
from journals.sciences import split_science
from test_whitelist import SEARCH, client, journal_routes

TODAY = date(2026, 11, 25)
ROWS = [
    ["1.", "International Journal of Open Information Technologies", "2307-8162",
     "1.2.2. Математическое моделирование, численные методы (технические науки),\n2.3.5. Программное обеспечение (технические науки)", "с 01.02.2022"],
    ["2.", "System Analysis & Mathematical Modeling", "2713-1734",
     "1.2.2. Математическое моделирование, численные методы (физико-математические науки)", "с 13.10.2022"],
    ["3.", "Экономика", "1111-1119", "08.00.05 – Экономика (экономические науки)", "с 28.12.2018\nпо 16.10.2022"],
    ["4.", "Вестник СПбГУ", "2222-2228", "5.2.3. Региональная экономика (экономические науки)", "с 01.02.2022"],
    ["5.", "Вестник СПбГУ. Экономика (до 20.12.2022 наименование в Перечне «Вестник СПбГУ. Серия 5» ISSN 3333-3333)",
     "4444-4448", "5.2.3. Региональная экономика (экономические науки)", "с 20.12.2022"],
    ["6.", "Одинаковый", "5555-5557", "1.2.2. Математическое моделирование, численные методы (технические науки)", "с 01.02.2022\nпо 10.04.2023"],
    ["7.", "Двойник", "6666-6667", "5.2.3. Р (экономические науки)", "с 01.02.2022"],
    ["8.", "Двойник", "7777-7776", "5.2.3. Р (экономические науки)", "с 01.02.2022"],
]


@pytest.fixture
def lst(tmp_path):
    vak.save(vak.parse_rows(ROWS), date(2026, 11, 2), tmp_path / "v.sqlite")
    return vak.VakList(tmp_path / "v.sqlite")


@pytest.fixture
def index(lst):
    return lst.index


# --- отрасли ---

@pytest.mark.parametrize("name, base, sciences", [
    ("Финансы (экономические науки)", "Финансы", {"экономические"}),
    ("Онкология (медицинские е науки)", "Онкология", {"медицинские"}),
    ("Политика (политические науки))", "Политика", {"политические"}),
    ("Системный анализ (технические науки", "Системный анализ", {"технические"}),
    ("Кардиология биологические науки)", "Кардиология", {"биологические"}),
    ("Геология (геолого-минералогические)", "Геология", {"геолого-минералогические"}),
    ("История (философские науки, исторические науки)", "История", {"философские", "исторические"}),
    ("Виды искусства (музыкальное искусство) (искусствоведение)", "Виды искусства (музыкальное искусство)", {"искусствоведение"}),
    ("Без отрасли", "Без отрасли", set()),
])
def test_split_science(name, base, sciences):
    assert split_science(name) == (base, sciences)


# --- коды ---

@pytest.mark.parametrize("text, codes", [
    ("1.2.2", ["1.2.2"]), ("1,2,2", ["1.2.2"]), ("1.2.2 2.3.5", ["1.2.2", "2.3.5"]),
    ("1.2.2 + 2.3.5", ["1.2.2", "2.3.5"]), ("1.2.2, 2.3.5", ["1.2.2", "2.3.5"]),
    ("1.2.2 и 2.3.5", ["1.2.2", "2.3.5"]), ("1.2.2 1.2.2", ["1.2.2"]),
    ("1.2.2 математика", []), ("моделирование", []), ("", []),
])
def test_parse_codes(text, codes):
    assert vak.parse_codes(text) == codes


def titles(hits):
    return [h.title for h in hits]


def test_codes_intersect(index):
    assert len(index.by_codes(["1.2.2"], today=TODAY)) == 2
    assert titles(index.by_codes(["1.2.2", "2.3.5"], today=TODAY)) == ["International Journal of Open Information Technologies"]
    assert index.by_codes(["1.2.2", "5.2.3"], today=TODAY) == []


def test_single_code_agrees_with_sql(lst):
    assert titles(lst.index.by_codes(["1.2.2"], today=TODAY)) == titles(lst.by_specialty("1.2.2", TODAY))


def test_science_filter(index):
    assert titles(index.by_codes(["1.2.2"], "физико-математические", TODAY)) == ["System Analysis & Mathematical Modeling"]
    assert index.sciences(["1.2.2"], TODAY) == ["технические", "физико-математические"]


@pytest.mark.parametrize("query", ["математическое моделирование", "математического моделирования", "численные МЕТОДЫ"])
def test_find_specialty_by_words(index, query):
    found, = index.find_specialties(query, TODAY)
    assert (found.code, found.name, found.journals) == ("1.2.2", "Математическое моделирование, численные методы", 2)


def test_directory_has_only_active_codes_in_numeric_order(index):
    assert [i.code for i in index.directory(TODAY)] == ["1.2.2", "2.3.5", "5.2.3"]
    assert index.find_specialties("", TODAY) == []


def test_index_is_reloaded_after_new_import(lst, tmp_path):
    assert len(lst.index.records) == 8
    vak.save(vak.parse_rows(ROWS[:1]), None, tmp_path / "v.sqlite")
    import os
    os.utime(tmp_path / "v.sqlite", (1, 1))
    assert len(lst.index.records) == 1


# --- год публикации ---

@pytest.mark.parametrize("number, year, expected", [
    (1, 2023, "yes"), (1, 2022, "part"), (1, 2021, "no"), (1, 2026, "yes"),
    (3, 2020, "yes"), (3, 2022, "part"), (3, 2023, "no"),
    (3, 2015, "unknown"), (1, 2030, "unknown"),
])
def test_in_year(index, number, year, expected):
    assert index.records[number - 1].in_year(year, index.as_of) == expected


def test_in_year_joins_adjacent_periods():
    record = vak.VakRecord(1, "x", (), "", (
        vak.Specialty("08.00.05", "", date(2018, 12, 28), date(2022, 10, 16)),
        vak.Specialty("5.2.3", "", date(2022, 2, 1), None)))
    assert record.in_year(2022, date(2026, 11, 2)) == "yes"


def test_unreadable_date_is_unknown_not_absent():
    record = vak.VakRecord(1, "x", (), "", (vak.Specialty("5.2.3", "", None, None),))
    assert record.in_year(2023, date(2026, 11, 2)) == "unknown"


# --- список литературы ---

def one(index, line, codes=()):
    row, = references.check(line, index, list(codes), TODAY)
    return row


def test_gost_reference(index):
    row = one(index, "1. Иванов И. И. Прогноз до 2030 года // International Journal of Open Information Technologies. – 2023. – Т. 11. – С. 12–20.", ["1.2.2"])
    assert row.record.id == 1 and row.sure and row.year == 2023
    assert row.in_year == "yes" and row.in_vak_now and row.fits


def test_reference_with_issn(index):
    assert one(index, "Статья, ISSN 2713–1734, 2024").record.id == 2
    assert one(index, "2713-1734").record.id == 2


def test_unknown_issn_stays_unknown_but_is_kept(index):
    row = one(index, "Статья // Экономика. ISSN 9999-9994, 2020")
    assert row.record is None and row.issn == "9999-9994"


def test_page_range_is_not_issn(index):
    assert one(index, "Петров // Неизвестный журнал. 2023. С. 1012-1020").issn is None


def test_longer_title_is_not_mistaken_for_shorter(index):
    assert one(index, "А // Экономика и управление. 2023. № 1").record is None
    assert one(index, "А // Экономика. 2020. № 1").record.id == 3


def test_series_is_not_replaced_by_parent_silently(index):
    assert one(index, "А // Вестник СПбГУ. Экономика. 2023. Т. 1").record.id == 5
    row = one(index, "А // Вестник СПбГУ. Механика. 2023. Т. 1")
    assert row.record.id == 4 and row.sure is False


def test_former_title_and_issn_lead_to_current_journal(index):
    assert one(index, "А // Вестник СПбГУ. Серия 5. 2021. № 2").record.id == 5
    assert one(index, "3333-3333").record.id == 5


def test_ambiguous_title_is_not_guessed(index):
    assert one(index, "А // Двойник. 2023").record is None


def test_code_fit_is_about_today(index):
    assert one(index, "5555-5557", ["1.2.2"]).fits is False
    assert one(index, "2713-1734", ["1.2.2", "2.3.5"]).fits is False
    assert one(index, "2713-1734").fits is None


def test_year_ignores_access_date_and_url(index):
    row = one(index, "А // Экономика. 2020. URL: https://x.ru/2024/1 (дата обращения: 01.02.2025)")
    assert row.year == 2020


def test_lines_are_split_and_limited(index):
    assert references.split_lines("1. А\n\n[2] Б\n3) В\n2.3.5 текст") == ["А", "Б", "В", "2.3.5 текст"]
    assert len(references.check("x\n" * 500, index)) == references.MAX_LINES


# --- уровни и паспорт ---

def test_level_by_issn():
    c = client(**{"/api/record-sources/2405-8440/level": "level_8032.json"})
    level = c.level("2405-8440")
    assert (level.id, level.level, level.excluded) == (8032, 1, "11.07.2024")
    assert c.level("1111-1111") is None


def test_levels_skip_failures_instead_of_calling_them_absent():
    class Flaky(wl.WhitelistClient):
        def level(self, issn):
            if issn == "bad":
                raise wl.SourceUnavailable
            return None

    assert Flaky(session=object()).levels(["ok", "bad"]) == {"ok": None}


class Down:
    def lookup(self, query):
        raise wl.SourceUnavailable


def test_passport_survives_dead_site(lst):
    p = passport.build(Down(), lst, "2307-8162")
    assert p.source_down and p.vak.id == 1 and p.card is None


def test_passport_finds_card_by_issn_when_titles_differ(lst):
    routes = journal_routes(31837, "search_one.html", issn="2307-8162")
    del routes["/api/record-sources/2307-8162/level"]

    class ByIssn(wl.WhitelistClient):
        def search(self, query):
            return super().search(query) if query == "2307-8162" else wl.SearchResult((), 0)

    from test_whitelist import FakeSession
    p = passport.build(ByIssn(FakeSession(routes)), lst, "international journal of open information technologies")
    assert p.card.id == 31837 and p.vak.id == 1


def test_passport_without_vak_list(tmp_path):
    p = passport.build(client(**{SEARCH: "search_none.html"}), vak.VakList(tmp_path / "no.sqlite"), "x")
    assert p.vak is None and p.result.total == 0
