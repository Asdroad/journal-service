import io
from datetime import date

from docx import Document

from journals import vak
from journals.docx_export import check_docx, vak_docx
from journals.references import check
from test_extra import ROWS


def text_of(body: bytes) -> str:
    doc = Document(io.BytesIO(body))
    cells = [c.text for t in doc.tables for row in t.rows for c in row.cells]
    return "\n".join([p.text for p in doc.paragraphs] + cells)


def index(tmp_path):
    vak.save(vak.parse_rows(ROWS), date(2026, 11, 2), tmp_path / "v.sqlite")
    return vak.VakList(tmp_path / "v.sqlite").index


def test_vak_table(tmp_path):
    ix = index(tmp_path)
    body = vak_docx(["1.2.2"], ["Математическое моделирование"], ix.by_codes(["1.2.2"]), ix.as_of)
    text = text_of(body)
    assert "специальности 1.2.2" in text and "02.11.2026" in text and "Журналов: 2" in text
    assert "International Journal of Open Information Technologies" in text and "2713-1734" in text
    doc = Document(io.BytesIO(body))
    assert len(doc.tables[0].rows) == 3  # шапка и два журнала


def test_check_report(tmp_path):
    ix = index(tmp_path)
    rows = check("А // Экономика. 2020. № 1\nБ // Чего нет. 2021", ix, ["1.2.2"])
    text = text_of(check_docx(rows, ["1.2.2"], ix.as_of))
    assert "Источников: 2, журнал найден в перечне: 1" in text and "не найден" in text and "Экономика" in text


def test_web_downloads(tmp_path):
    from test_interfaces import FakeWhitelist
    from site_client import SiteClient
    ix_path = tmp_path / "v.sqlite"
    index(tmp_path)
    client = SiteClient(FakeWhitelist(), vak.VakList(ix_path))
    response = client.get("/vak.docx?code=1.2.2")
    assert response.status_code == 200 and response.content[:2] == b"PK"
    assert "International Journal" in text_of(response.content)
    assert client.get("/vak.docx?code=абв").status_code == 400
    report = client.post("/check", data={"text": "2713-1734", "as": "docx"})
    assert report.content[:2] == b"PK" and "System Analysis" in text_of(report.content)
