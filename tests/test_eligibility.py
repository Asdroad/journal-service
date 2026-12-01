from datetime import date

import pytest

from journals import vak
from journals.eligibility import Period, check_vak, check_whitelist, coverage, parse_when
from journals.vak import Specialty
from journals.whitelist import Card

AS_OF = date(2026, 11, 2)
ROWS = [
    ["1.", "Журнал", "1111-1111",
     "05.13.18 – Математическое моделирование (технические науки)", "с 28.12.2018\nпо 16.10.2022"],
    ["", "", "", "1.2.2. Математическое моделирование (технические науки)", "с 01.02.2022"],
    ["", "", "", "2.3.5. Программное обеспечение (технические науки)", "с 10.10.2024"],
]


@pytest.fixture
def record(tmp_path):
    vak.save(vak.parse_rows(ROWS), AS_OF, tmp_path / "v.sqlite")
    return vak.VakList(tmp_path / "v.sqlite").index.records[0]


@pytest.mark.parametrize("text, first, last", [
    ("2024", date(2024, 1, 1), date(2024, 12, 31)),
    ("2024 г.", date(2024, 1, 1), date(2024, 12, 31)),
    ("03.2024", date(2024, 3, 1), date(2024, 3, 31)),
    ("2.2024", date(2024, 2, 1), date(2024, 2, 29)),
    ("март 2024", date(2024, 3, 1), date(2024, 3, 31)),
    ("Мая 2023", date(2023, 5, 1), date(2023, 5, 31)),
    ("15.03.2024", date(2024, 3, 15), date(2024, 3, 15)),
    ("2024-03-15", date(2024, 3, 15), date(2024, 3, 15)),
    ("12.2024", date(2024, 12, 1), date(2024, 12, 31)),
])
def test_parse_when(text, first, last):
    period = parse_when(text)
    assert (period.first, period.last) == (first, last)


@pytest.mark.parametrize("text", ["", "вчера", "13.2024", "31.02.2024", "20245"])
def test_parse_when_rejects(text):
    assert parse_when(text) is None


def day(y, m, d):
    p = date(y, m, d)
    return Period(p, p, "")


def test_counts_on_the_date(record):
    assert check_vak(record, day(2023, 5, 1), ["1.2.2"], AS_OF).status == "yes"
    assert check_vak(record, parse_when("2024"), ["2.3.5"], AS_OF).status == "part"
    assert check_vak(record, parse_when("2025"), ["2.3.5"], AS_OF).status == "yes"


def test_in_list_but_for_another_specialty(record):
    verdict = check_vak(record, day(2023, 5, 1), ["2.3.5"], AS_OF)
    assert verdict.status == "other" and verdict.codes_then == ["1.2.2"]


def test_old_codes_before_the_2022_switch_are_explained(record):
    verdict = check_vak(record, day(2021, 6, 1), ["1.2.2"], AS_OF)
    assert verdict.status == "other" and verdict.old_codes == ["05.13.18"] and "05.13.18" in verdict.note


def test_without_code_any_specialty_counts(record):
    assert check_vak(record, day(2021, 6, 1), [], AS_OF).status == "yes"


def test_not_in_list_and_out_of_range(record):
    assert check_vak(None, day(2024, 1, 1), ["1.2.2"], AS_OF).status == "not_listed"
    assert check_vak(record, parse_when("2017"), ["1.2.2"], AS_OF).status == "unknown"
    future = check_vak(record, parse_when("2027"), ["1.2.2"], AS_OF)
    assert future.status == "unknown" and "02.11.2026" in future.note


def test_unreadable_date_is_unknown():
    assert coverage([Specialty("1.2.2", "", None, None)], date(2024, 1, 1), date(2024, 12, 31)) == "unknown"


CARD = Card(1, "Журнал", ["1111-1111"], included="09.09.2025", levels={2025: 4, 2026: 3})


@pytest.mark.parametrize("when, status, level", [
    ("15.10.2025", "in", 4),
    ("2026", "in", 3),
    ("2025", "part", 4),
    ("2024", "not_yet", None),
])
def test_whitelist_on_the_date(when, status, level):
    verdict = check_whitelist(CARD, parse_when(when))
    assert (verdict.status, verdict.level) == (status, level)


def test_whitelist_exclusion():
    card = Card(1, "Х", [], included="20.10.2022", excluded="11.07.2024", levels={2023: 1})
    assert check_whitelist(card, parse_when("2025")).status == "excluded"
    assert check_whitelist(card, parse_when("03.2024")).status == "in"


def test_whitelist_before_levels_existed():
    card = Card(1, "Х", [], included="20.10.2022", levels={2023: 1})
    verdict = check_whitelist(card, parse_when("11.2022"))
    assert verdict.status == "in" and verdict.level is None and "2023" in verdict.note


def test_whitelist_unknown_when_site_is_down():
    assert check_whitelist(None, parse_when("2024"), site_down=True).status == "unknown"
    assert check_whitelist(None, parse_when("2024")).status == "not_in"


def test_card_keeps_levels_by_year():
    from journals.whitelist import apply_level
    card = Card(1, "", [])
    apply_level(card, {"level_2023": 1, "level_2025": 3, "level_2026": None})
    assert card.levels == {2023: 1, 2025: 3}


def page(tmp_path, card=None, **args):
    from test_interfaces import FakeWhitelist
    from web import create_app
    vak.save(vak.parse_rows(ROWS), AS_OF, tmp_path / "w.sqlite")
    client = create_app(FakeWhitelist(card=card), vak.VakList(tmp_path / "w.sqlite")).test_client()
    return client.get("/eligible", query_string=args).text


def test_page_yes(tmp_path):
    text = page(tmp_path, CARD, q="1111-1111", when="05.2023", code="1.2.2")
    assert "Засчитается: журнал был в перечне ВАК" in text and "Ещё не был в Белом списке" in text


def test_page_old_codes(tmp_path):
    text = page(tmp_path, CARD, q="1111-1111", when="2021", code="1.2.2")
    assert "не по этой специальности" in text and "05.13.18" in text


def test_page_bad_input(tmp_path):
    assert "Не понял дату" in page(tmp_path, q="1111-1111", when="вчера")
    assert "Укажите журнал" in page(tmp_path)


def test_page_unknown_journal(tmp_path):
    by_issn = page(tmp_path, q="9999-9999", when="2024")
    assert "нет в загруженном перечне" in by_issn and "попробуйте ISSN" not in by_issn
    assert "попробуйте ISSN" in page(tmp_path, q="Неизвестный журнал", when="2024")


def test_period_dates_do_not_break_on_narrow_screens(tmp_path):
    # Общий стиль ячеек разрешает переносить слова где угодно; на телефоне дата рвалась
    # как «01.02.202 2», а «действует» — по слогам. Даты и статус должны держаться одной строкой.
    import re

    text = page(tmp_path, CARD, q="1111-1111", when="05.2023", code="1.2.2")
    cells = re.findall(r'<td class="([^"]*)">(?:\d{2}\.\d{2}\.\d{4}|действует|дата не читается)</td>', text)
    assert cells and all("whitespace-nowrap" in c for c in cells)
