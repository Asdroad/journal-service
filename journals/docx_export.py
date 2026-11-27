"""Выгрузка в Word: таблица журналов по специальности и отчёт проверки списка литературы."""

import io
from datetime import date

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

from .messages import IN_YEAR


def _document(landscape: bool = False) -> Document:
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Times New Roman"
    style.font.size = Pt(12)
    # Без этого Word подставляет для кириллицы шрифт темы, а не Times New Roman.
    style.element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
    section = doc.sections[0]
    if landscape:
        section.orientation = WD_ORIENT.LANDSCAPE
        section.page_width, section.page_height = section.page_height, section.page_width
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(section, side, Cm(2))
    return doc


def _table(doc: Document, header: list[str], rows: list[list[str]], widths: list[float]):
    table = doc.add_table(rows=1, cols=len(header))
    table.style = "Table Grid"
    for cell, text in zip(table.rows[0].cells, header):
        cell.text = text
        cell.paragraphs[0].runs[0].bold = True
    # Шапка повторяется на каждой странице длинной таблицы.
    flag = OxmlElement("w:tblHeader")
    flag.set(qn("w:val"), "true")
    table.rows[0]._tr.get_or_add_trPr().append(flag)
    for values in rows:
        for cell, text in zip(table.add_row().cells, values):
            cell.text = text
    # Ширину читают по-разному: Word — из ячеек, другие программы — из сетки таблицы.
    table.autofit = False
    for column, width in zip(table.columns, widths):
        column.width = Cm(width)
    for row in table.rows:
        for cell, width in zip(row.cells, widths):
            cell.width = Cm(width)
    # Явные границы: рамки из стиля «Table Grid» видны не во всех программах.
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        line = OxmlElement(f"w:{edge}")
        for key, value in (("val", "single"), ("sz", "4"), ("space", "0"), ("color", "808080")):
            line.set(qn(f"w:{key}"), value)
        borders.append(line)
    table._tbl.tblPr.append(borders)
    return table


def _save(doc: Document) -> bytes:
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def vak_docx(codes: list[str], names: list[str], hits, as_of: date, science: str | None = None) -> bytes:
    doc = _document()
    doc.add_heading(f"Журналы перечня ВАК по специальности {' + '.join(codes)}", level=1)
    for name in names:
        doc.add_paragraph(name)
    note = f"Перечень по состоянию на {as_of:%d.%m.%Y}. Журналов: {len(hits)}."
    if science:
        note += f" Отрасль: {science}."
    doc.add_paragraph(note)
    rows = [[str(n), h.title, ", ".join(h.issns) or "—", f"{h.since:%d.%m.%Y}" if h.since else "—"]
            for n, h in enumerate(hits, 1)]
    _table(doc, ["№", "Название", "ISSN", "В перечне с"], rows, [1.2, 10.3, 2.8, 2.7])
    return _save(doc)


def check_docx(rows, codes: list[str], as_of: date) -> bytes:
    doc = _document(landscape=True)
    doc.add_heading("Проверка списка литературы по перечню ВАК", level=1)
    found = [r for r in rows if r.record]
    summary = (f"Перечень на {as_of:%d.%m.%Y}. Источников: {len(rows)}, журнал найден в перечне: {len(found)}, "
               f"входил в перечень в год публикации: {sum(r.in_year == 'yes' for r in found)}.")
    if codes:
        summary += f" Подходят под {' + '.join(codes)}: {sum(bool(r.fits) for r in found)}."
    doc.add_paragraph(summary)
    flag = {True: "да", False: "нет", None: "—"}
    table_rows = []
    for n, r in enumerate(rows, 1):
        journal = (r.record.title + ("" if r.sure else " (предположительно)")) if r.record else "не найден"
        table_rows.append([
            str(n), r.line, journal, r.issn or "—", str(r.year or "—"),
            IN_YEAR[r.in_year] if r.record and r.year else "—",
            flag[r.in_vak_now] if r.record else "—", flag[r.fits],
        ])
    _table(doc, ["№", "Источник", "Журнал", "ISSN", "Год", "В перечне в год публикации", "Сейчас", "Подходит"],
           table_rows, [1, 8.5, 5, 2.3, 1.3, 2.5, 1.7, 2.4])
    doc.add_paragraph("«В год публикации» — по любой специальности: в 2022 году сменились коды. "
                      "Годы до 2019 в перечне не отражены.")
    return _save(doc)
