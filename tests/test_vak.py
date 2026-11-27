from datetime import date
from pathlib import Path

import pytest

from journals import vak

HEADER = ["№ п/п", "Наименование издания", "ISSN", "Научные специальности", "Дата включения"]
ROWS = [
    HEADER,
    ["1.", "International Journal of Open\nInformation Technologies", "2307-8162",
     "1.2.2. Математическое моделирование (технические науки),\n2.3.5. Программное обеспечение",
     "с 01.02.2022"],
    ["", "", "", "2.3.8. Информатика (технические науки)", "с 10.10.2024"],
    HEADER,  # шапка повторяется на каждой странице
    ["2.", "System Analysis & Mathematical Modeling", "2713-\n1734",
     "1.2.2. Математическое моделирование, численные методы", "с 21.02.2023"],
    ["", "", "", "и комплексы программ (физико-математические науки)", ""],
    ["3.", "Закрытый журнал", "1111-111Х", "1.2.2. Математическое моделирование",
     "с 01.02.2022\nпо 01.03.2023"],
]


@pytest.mark.parametrize(
    "text, expected",
    [
        ("1.2.2", "1.2.2"), (" 1.2.2. ", "1.2.2"), ("1,2,2", "1.2.2"),
        ("Код 5.12.4", "5.12.4"), ("05.13.18", "05.13.18"),
        ("1.2", None), ("математика", None), ("1.2.2; DROP", None), ("", None),
    ],
)
def test_normalize_code(text, expected):
    assert vak.normalize_code(text) == expected


def test_rows_become_journals():
    first, second, _ = vak.parse_rows(ROWS)
    assert first.title == "International Journal of Open Information Technologies"
    assert [s.code for s in first.specialties] == ["1.2.2", "2.3.5", "2.3.8"]
    assert first.specialties[0].start == date(2022, 2, 1)
    assert first.specialties[2].start == date(2024, 10, 10)
    assert second.issns == ["2713-1734"]


def test_specialty_split_by_page_break_is_glued():
    second = vak.parse_rows(ROWS)[1]
    assert len(second.specialties) == 1
    assert second.specialties[0].name.endswith("программ (физико-математические науки)")
    assert second.specialties[0].start == date(2023, 2, 21)


def test_dates_are_not_mistaken_for_codes():
    specs = vak.parse_specialties("1.2.2. Моделирование с 01.02.2022,\n2.3.1. Системный анализ", "")
    assert [s.code for s in specs] == ["1.2.2", "2.3.1"]


# Дальше — случаи из настоящего перечня на 02.11.2026.

def test_expired_record_continued_on_next_page_stays_expired():
    # 866 таких строк: продолжение начинается с кода, а дата осталась на прошлой странице.
    journal, = vak.parse_rows([
        ["5.", "Acta", "2306-5737", "10.01.01 – Русская литература\n(филологические науки),",
         "с 28.12.2018\nпо 16.10.2022"],
        ["", "", "", "10.02.01 – Русский язык\n(филологические науки)", ""],
        [None, None, None, "5.9.5. Русский язык", "с 08.02.2023"],
    ])
    assert [(s.code, s.end) for s in journal.specialties] == [
        ("10.01.01", date(2022, 10, 16)), ("10.02.01", date(2022, 10, 16)), ("5.9.5", None)]


@pytest.mark.parametrize("cell, code", [
    ("1.1.8.Механика деформируемого", "1.1.8"),
    ("5.9.8 . Теоретическая лингвистика", "5.9.8"),
    ("4.1.6 .Лесоведение", "4.1.6"),
    ("5.2.3 Региональная экономика", "5.2.3"),
    ("06.01.05– Селекция", "06.01.05"),
    ("06.01.06 –-Луговодство", "06.01.06"),
    ("20.00.00-военные науки", "20.00.00"),
])
def test_sloppy_code_spelling(cell, code):
    spec, = vak.parse_specialties(cell, "")
    assert spec.code == code and spec.name[0].isalpha()


@pytest.mark.parametrize("cell, start, end", [
    ("с 28.12.2018\nпо 16.10.2022", date(2018, 12, 28), date(2022, 10, 16)),
    ("с 12.02.2019 п о 1 6 .10.2022", date(2019, 2, 12), date(2022, 10, 16)),
    ("с 28.12.2018 до 28.02.2023", date(2018, 12, 28), date(2023, 2, 28)),
    ("с 2 2 . 1 1 . 2 0 2 2", date(2022, 11, 22), None),
    ("c 01.02.2022", date(2022, 2, 1), None),  # латинская c
    ("С 11.12.2023", date(2023, 12, 11), None),
    ("01.02.2022", date(2022, 2, 1), None),
    ("с 01.022022", date(2022, 2, 1), None),
    ("с 01.02.202", None, None),  # опечатка источника: год не угадываем
])
def test_dates_as_they_are_written(cell, start, end):
    spec, = vak.parse_specialties("1.2.2. Моделирование", cell)
    assert (spec.start, spec.end) == (start, end)


def test_title_notes_are_separated():
    journal, = vak.parse_rows([["4.", "Abyss (Вопросы философии)\n(перевод наименования на\nгосударственный язык: Бездна)",
                                "2587-7534", "5.6.4. Этнология", "с 28.09.2021"]])
    assert journal.title == "Abyss (Вопросы философии)"
    assert journal.note.startswith("(перевод наименования")


@pytest.mark.parametrize("cell", ["2307 8162", "23078162", "2307–8162", "2307 - 8162"])
def test_issn_spellings(cell):
    assert vak.parse_issns(cell) == ["2307-8162"]


def test_two_issns_in_one_cell():
    assert vak.parse_issns("2307-8162\n1234-567Х (1111-2222)") == ["2307-8162", "1234-567X", "1111-2222"]


def test_same_code_in_two_sciences_keeps_both(tmp_path):
    rows = [["7.", "Adv", "2687-1653",
             "1.1.8. Механика (технические науки),\n1.1.8. Механика (физико-математические науки)", "с 01.02.2022"]]
    vak.save(vak.parse_rows(rows), None, tmp_path / "v.sqlite")
    hit, = vak.VakList(tmp_path / "v.sqlite").by_specialty("1.1.8")
    assert "технические" in hit.specialty and "физико-математические" in hit.specialty


def test_future_record_is_not_active_yet(loaded):
    assert len(loaded.by_specialty("2.3.8", today=date(2024, 10, 9))) == 0
    assert len(loaded.by_specialty("2.3.8", today=date(2024, 10, 10))) == 1


def test_columns_are_found_by_position():
    grid = (35, 71, 234, 301, 504, 584)
    # Лишние линии внутри ячеек: страница 1 — справа, страница 187 — внутри названия.
    page1 = [(35, 71, "1."), (71, 234, "Abyss"), (234, 301, "2587-7534"), (301, 504, "5.6.4. Этн"), (504, 584, "с 28.09.2021")]
    page187 = [(35, 71, "483."), (71, 77, ""), (77, 219, "Вестник"), (234, 301, "2500-1930"), (301, 504, "5.1.1. Т"), (504, 584, "с 19.12.2023")]
    assert vak.to_columns(page1, grid) == ["1.", "Abyss", "2587-7534", "5.6.4. Этн", "с 28.09.2021"]
    assert vak.to_columns(page187, grid)[1] == "Вестник"


def test_title_split_into_separate_rows():
    journal, = vak.parse_rows([["483.", "Вестник", "2500-1930", "5.1.1. Т", "с 19.12.2023"],
                               ["", "университета", "", "", ""]])
    assert journal.title == "Вестник университета" and len(journal.specialties) == 1


def test_gap_in_numbering_is_reported():
    rows = [["1.", "А", "1111-1111", "1.2.2. М", ""], ["3.", "В", "1111-1112", "1.2.2. М", ""]]
    assert vak.missing_numbers(vak.parse_rows(rows)) == [2]


@pytest.fixture
def loaded(tmp_path):
    db = tmp_path / "vak.sqlite"
    vak.save(vak.parse_rows(ROWS), date(2026, 2, 11), db)
    return vak.VakList(db)


def test_by_specialty_lists_active_journals_only(loaded):
    hits = loaded.by_specialty("1.2.2", today=date(2026, 1, 1))
    assert [(h.title, h.issns) for h in hits] == [
        ("International Journal of Open Information Technologies", ("2307-8162",)),
        ("System Analysis & Mathematical Modeling", ("2713-1734",)),
    ]


def test_expired_journal_was_active_before(loaded):
    assert len(loaded.by_specialty("1.2.2", today=date(2023, 2, 25))) == 3


def test_code_matches_exactly(loaded):
    assert loaded.by_specialty("1.2.20") == [] and loaded.by_specialty("2.2") == []


def test_meta(loaded):
    assert loaded.as_of() == date(2026, 2, 11) and loaded.count() == 3


def test_missing_database(tmp_path):
    with pytest.raises(vak.VakNotLoaded):
        vak.VakList(tmp_path / "no.sqlite").by_specialty("1.2.2")


FONT = next(
    (p for p in map(Path, (
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "C:/Windows/Fonts/arial.ttf",
    )) if p.exists()),
    None,
)


def make_pdf(path, rows, heading):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Table

    pdfmetrics.registerFont(TTFont("Cyr", str(FONT)))
    style = ParagraphStyle("c", fontName="Cyr", fontSize=8)
    table = Table(
        [[Paragraph(c.replace("&", "&amp;"), style) for c in r] for r in rows],
        colWidths=[30, 140, 60, 200, 80], repeatRows=1,
        style=[("GRID", (0, 0), (-1, -1), 0.5, "black")],
    )
    SimpleDocTemplate(str(path), pagesize=A4).build([Paragraph(heading, style), table])


@pytest.mark.skipif(FONT is None, reason="нет шрифта с кириллицей")
def test_pdf_end_to_end_over_several_pages(tmp_path):
    rows = [HEADER] + [
        [f"{i}.", f"Журнал {i}", f"2000-{i:04d}", "1.2.2. Моделирование,<br/>2.3.1. Анализ", "с 01.02.2022"]
        for i in range(1, 81)
    ]
    pdf = tmp_path / "list.pdf"
    make_pdf(pdf, rows, "Перечень изданий по состоянию на 11.02.2026 года")
    journals, as_of = vak.read_pdf(pdf)
    assert as_of == date(2026, 2, 11)
    assert len(journals) == 80
    assert all(len(j.specialties) == 2 and j.issns for j in journals)


@pytest.mark.skipif(FONT is None, reason="нет шрифта с кириллицей")
def test_foreign_pdf_is_rejected(tmp_path):
    pdf = tmp_path / "other.pdf"
    make_pdf(pdf, [["а", "б", "в", "г", "д"]], "Не перечень")
    with pytest.raises(vak.VakFormatError):
        vak.read_pdf(pdf)


@pytest.mark.skipif(FONT is None, reason="нет шрифта с кириллицей")
def test_frames_inside_a_cell_do_not_leak_into_another_journal(tmp_path):
    # Страница 58 настоящего перечня: подложка под строками названия, каждая своей ширины.
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    pdfmetrics.registerFont(TTFont("Cyr", str(FONT)))
    grid = [35, 71, 234, 301, 504, 584]
    c = canvas.Canvas(str(tmp_path / "f.pdf"))
    c.setFont("Cyr", 8)
    rows = [
        ["1.", "", "2713-1734", "1.2.2. Моделирование", "с 13.10.2022"],
        ["2.", "T-Comm", "2072-8735", "2.2.13. Радиотехника", "с 01.02.2022"],
    ]
    for r, row in enumerate(rows):
        bottom = 600 - 200 * r
        for x0, x1, cell in zip(grid, grid[1:], row):
            c.rect(x0, bottom, x1 - x0, 200)
            c.drawString(x0 + 3, bottom + 185, cell)
    for i, width in enumerate((150, 60, 140, 90, 120, 75)):
        c.rect(76, 770 - 14 * i, width, 14)
        c.drawString(78, 774 - 14 * i, f"слово{i}")
    c.save()
    first, second = vak.read_pdf(tmp_path / "f.pdf")[0]
    assert second.title == "T-Comm"
    assert first.title == " ".join(f"слово{i}" for i in range(6))


def test_cell_text_repeated_by_inner_frames_is_taken_once():
    grid = (35, 71, 234, 301, 504, 584)
    # №1035: и ячейка целиком, и её же строки отдельными рамками.
    rows = [vak.to_columns(cells, grid) for cells in (
        [(35, 71, "1035."), (71, 234, "Всероссийский научно-\nпрактический журнал"),
         (77, 188, "Всероссийский научно-"), (234, 301, "2949-1134"),
         (301, 504, "5.1.1. Право"), (504, 584, "с 01.02.2022")],
        [(77, 179, "практический журнал")],
    )]
    journal, = vak.parse_rows(rows)
    assert journal.title == "Всероссийский научно-практический журнал"


def test_hyphen_at_line_end_does_not_add_a_space():
    spec, = vak.parse_specialties("5.9.8. Сравнительно-\nсопоставительная лингвистика", "")
    assert spec.name == "Сравнительно-сопоставительная лингвистика"
