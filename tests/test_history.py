import json
from datetime import date
from pathlib import Path

from journals.history import level_history, vak_timeline
from journals.vak import Specialty, VakRecord
from journals.whitelist import Card, apply_level

FIXTURES = Path(__file__).parent / "fixtures"


def card_from(name):
    card = Card(4456, "", [])
    apply_level(card, json.loads((FIXTURES / name).read_text()))
    return card


def test_years_without_level_are_kept_not_dropped():
    # level_2025 и level_2026 у этого журнала null: это «без уровня», а не пропуск в графике.
    points = level_history(card_from("level_4456.json"))
    assert [(p.year, p.level, p.state) for p in points] == [
        (2023, 1, "level"), (2025, None, "none"), (2026, None, "none")]


def test_years_after_exclusion_are_marked_excluded():
    card = Card(1, "", [], levels={2023: 1, 2025: 2}, list_years=(2023, 2025, 2026), excluded="11.07.2025")
    assert [p.state for p in level_history(card)] == ["level", "level", "excluded"]


def test_years_before_inclusion_are_not_called_levelless():
    card = Card(1, "", [], included="09.09.2025", levels={2025: 4}, list_years=(2023, 2025, 2026))
    assert [p.state for p in level_history(card)] == ["not_yet", "level", "none"]


def test_no_api_answer_means_no_history():
    assert level_history(Card(1, "", [])) == []


def spec(code, start, end=None, name="Математика"):
    return Specialty(code, name, start, end)


RECORD = VakRecord(1, "Журнал", ("1111-1111",), "", (
    spec("05.13.18", date(2018, 12, 28), date(2022, 10, 15)),
    spec("1.2.2", date(2022, 2, 1), date(2023, 3, 1)),
    spec("1.2.2", date(2023, 3, 2)),
    spec("2.3.5", None),
))


def test_timeline_merges_adjacent_records_of_one_code():
    line = vak_timeline(RECORD, as_of=date(2026, 11, 2))
    track = next(t for t in line.tracks if t.code == "1.2.2")
    assert len(track.spans) == 1 and track.spans[0].start == date(2022, 2, 1)
    assert track.spans[0].end == date(2026, 11, 2) and track.spans[0].ongoing


def test_timeline_clips_to_first_year_and_puts_active_codes_first():
    line = vak_timeline(RECORD, as_of=date(2026, 11, 2))
    assert [t.code for t in line.tracks] == ["1.2.2", "2.3.5", "05.13.18"]
    old = line.tracks[-1]
    assert not old.active and old.spans[0].start == date(2019, 1, 1) and old.spans[0].left == 0
    assert 0 < old.spans[0].width < 60


def test_unreadable_start_is_flagged_not_invented():
    line = vak_timeline(RECORD, as_of=date(2026, 11, 2))
    track = next(t for t in line.tracks if t.code == "2.3.5")
    assert track.spans[0].unknown_start and track.active


def test_year_ticks_cover_the_range():
    line = vak_timeline(RECORD, as_of=date(2026, 11, 2))
    assert [y for y, _ in line.years] == list(range(2019, 2027))
    assert line.years[0][1] == 0


def test_record_without_specialties_has_no_timeline():
    assert vak_timeline(VakRecord(1, "", (), "", ()), as_of=date(2026, 1, 1)) is None


def test_passport_shows_history(tmp_path):
    from test_interfaces import FakeWhitelist, ROWS
    from journals.vak import VakList, parse_rows, save
    from web import create_app

    save(parse_rows(ROWS), date(2026, 2, 11), tmp_path / "v.sqlite")
    card = Card(7, "Журнал", ["2307-8162"], level=2, level_year=2025, included="09.09.2022",
                levels={2023: 3, 2025: 2}, list_years=(2023, 2025))
    page = create_app(FakeWhitelist(card=card), VakList(tmp_path / "v.sqlite")).test_client().get("/?q=x").text
    assert "История журнала" in page and "2023: уровень 3" in page
    assert "1.2.2 Математическое моделирование" in page and "по сей день" in page


def test_table_dates_do_not_break_on_narrow_screens(tmp_path):
    # На телефоне дата в таблице под графиком рвалась как «01.02.202 2»: каждая дата — одним куском.
    import re

    from test_interfaces import FakeWhitelist, ROWS
    from journals.vak import VakList, parse_rows, save
    from web import create_app

    save(parse_rows(ROWS), date(2026, 2, 11), tmp_path / "v.sqlite")
    page = create_app(FakeWhitelist(card=Card(7, "Журнал", ["2307-8162"])),
                      VakList(tmp_path / "v.sqlite")).test_client().get("/?q=x").text
    table = page[page.index("Те же данные таблицей"):]
    dates = re.findall(r"\d{2}\.\d{2}\.\d{4}", table)
    wrapped = re.findall(r'<span class="whitespace-nowrap">\d{2}\.\d{2}\.\d{4}</span>', table)
    assert dates and len(wrapped) == len(dates)
