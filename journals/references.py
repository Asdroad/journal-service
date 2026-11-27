"""Проверка списка литературы: находит в строках журналы и сверяет их с перечнем ВАК."""

import re
from dataclasses import dataclass
from datetime import date

from .text import normalize_title
from .vak import VakIndex, VakRecord, parse_issns

MAX_LINES = 100
MAX_LINE = 1000
_ISSN_MARK = re.compile(r"(?i)\be?-?issn\b[\s:]*((?:\d{4}[-–—]\d{3}[\dXxХх][\s,;]*)+)")
_ISSN_PLAIN = re.compile(r"\b\d{4}[-–—]\d{3}[\dXxХх]\b")
_YEAR = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
# Что может стоять сразу после названия журнала. Иначе «Экономика» нашлась бы внутри
# «Экономика и управление», а «Вестник СПбГУ» — вместо его серии.
_AFTER_TITLE = re.compile(
    r"^[\s.,;:–—\-«»\"(\[]*(?:$|/|\d|№|N[o°.]?\b|Т\.|Том\b|Вып|Vol|Iss|С\.|Год\b|URL|DOI|e?ISSN|Электрон)",
    re.IGNORECASE,
)


@dataclass
class Checked:
    line: str
    record: VakRecord | None = None
    issn: str | None = None
    sure: bool = True
    year: int | None = None
    in_year: str = "unknown"
    in_vak_now: bool = False
    fits: bool | None = None  # подходит ли под заданную специальность


def split_lines(text: str) -> list[str]:
    lines = (re.sub(r"^\s*(?:\[\d+\]|\d{1,3}[.)](?!\d))\s*", "", raw).strip() for raw in text.splitlines())
    return [line[:MAX_LINE] for line in lines if line]


def _year(line: str) -> int | None:
    # После «//» — выходные данные; год из названия статьи («план на 2030 год») отсекается.
    tail = line.split("//", 1)[-1]
    tail = re.sub(r"(?i)\(?дата обращения.*|URL:.*|https?://\S+|\b\d{4}[-–—]\d{3}[\dXxХх]\b", " ", tail)
    years = [int(y) for y in _YEAR.findall(tail) if int(y) <= date.today().year + 1]
    return years[0] if years else None


def _issns(line: str, index: VakIndex) -> list[str]:
    marked = [i for m in _ISSN_MARK.findall(line) for i in parse_issns(m)]
    if marked:
        return marked
    whole = re.fullmatch(r"[\s,;]*(?:\d{4}[-–—]?\d{3}[\dXxХх][\s,;]*)+", line)
    if whole:
        return parse_issns(line)
    # «С. 1012–1020» выглядит как ISSN, поэтому без слова ISSN годятся только известные.
    return [i for m in _ISSN_PLAIN.findall(line) for i in parse_issns(m) if i in index.by_issn]


def _by_title(line: str, index: VakIndex) -> tuple[VakRecord | None, bool]:
    if "//" not in line:
        return index.by_title(line), True
    tail = line.split("//", 1)[1]
    words = list(re.finditer(r"\w+|&", tail))
    for count in range(min(len(words), 30), 0, -1):
        end = words[count - 1].end()
        record = index.by_title(tail[:end])
        if record:
            sure = bool(_AFTER_TITLE.match(tail[end:]))
            # Слово сразу за названием значит, что это начало другого, более длинного.
            glued = re.match(r"[\s-]*[^\W\d]", tail[end:]) and not sure
            return (None, True) if glued else (record, sure)
    return None, True


def check(text: str, index: VakIndex, codes: list[str] = (), today: date | None = None) -> list[Checked]:
    rows = []
    for line in split_lines(text)[:MAX_LINES]:
        row = Checked(line, year=_year(line))
        issns = _issns(line, index)
        row.issn = issns[0] if issns else None
        row.record = next((index.by_issn[i] for i in issns if i in index.by_issn), None)
        if not issns:
            row.record, row.sure = _by_title(line, index)
            if row.record and row.record.issns:
                row.issn = row.record.issns[0]
        if row.record:
            active = row.record.active(today)
            row.in_vak_now = bool(active)
            if row.year:
                row.in_year = row.record.in_year(row.year, index.as_of)
            if codes:
                row.fits = {s.code for s in active} >= set(codes)
        rows.append(row)
    return rows
