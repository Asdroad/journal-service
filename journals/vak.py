"""Перечень ВАК: разбор официального PDF и поиск журналов по коду специальности.

Перечень публикуется одним большим PDF, поэтому он разбирается один раз
(import_vak.py) и складывается в SQLite.
"""

import os
import re
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from .sciences import split_science
from .text import normalize_title

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "vak.sqlite"

CODE_RE = re.compile(r"\d{1,2}\.\d{1,2}\.\d{1,2}")
# Код стоит в начале строки ячейки; точка, тире и пробелы после него — как придётся.
SPECIALTY_RE = re.compile(
    r"^\s*(\d{1,2}\.\d{1,2}\.\d{1,2})[\s.–—-]*(?=[^\W\d])", re.MULTILINE
)
AS_OF_RE = re.compile(r"по\s+состоянию\s+на\s+(\d{2}\.\d{2}\.\d{4})")
ISSN_RE = re.compile(r"\b(\d{4})\s?[-–—]?\s?(\d{3}[\dXxХх])\b")
# «(перевод наименования на…)», «(до 01.01.2020 наименование…)» — примечания, а не название.
NOTE_RE = re.compile(r"\(\s*(?:перевод\s+на|до\s+\d)", re.IGNORECASE)
COLUMNS = 5


class VakNotLoaded(Exception):
    """Перечень ВАК ещё не импортирован."""


class VakFormatError(Exception):
    """PDF не похож на перечень ВАК."""


@dataclass
class Specialty:
    code: str
    name: str
    start: date | None = None
    end: date | None = None


@dataclass
class VakJournal:
    title: str
    issns: list[str]
    specialties: list[Specialty] = field(default_factory=list)
    number: int = 0
    note: str = ""


@dataclass(frozen=True)
class VakHit:
    title: str
    issns: tuple[str, ...]
    specialty: str
    since: date | None


def normalize_code(text: str) -> str | None:
    """«1.2.2.», «1,2,2», «код 1.2.2» → «1.2.2»; если кода нет — None."""
    cleaned = re.sub(r"(?i)^\s*(код|специальность|шифр)\s*", "", text).strip()
    cleaned = re.sub(r"\s*[.,]\s*", ".", cleaned).strip(". ")
    return cleaned if CODE_RE.fullmatch(cleaned) else None


def _clean(cell: str) -> str:
    return " ".join(re.sub(r"(?<=\w)-\s*\n\s*(?=\w)", "-", cell).split())


def _contains(text: str, part: str) -> bool:
    return re.sub(r"\s", "", part) in re.sub(r"\s", "", text)


def _parse_date(text: str) -> date | None:
    # В файле встречаются «с 2 2 . 1 1 . 2022» и «01.022022»: восемь цифр читаются однозначно,
    # а по семи («01.02.202») пришлось бы угадывать.
    digits = re.sub(r"\D", "", text)
    if len(digits) != 8:
        return None
    try:
        return date(int(digits[4:]), int(digits[2:4]), int(digits[:2]))
    except ValueError:
        return None


def parse_interval(text: str) -> tuple[date | None, date | None]:
    start, _, end = re.sub(r"\s", "", text).lower().replace("до", "по").partition("по")
    return _parse_date(start), _parse_date(end)


def parse_issns(text: str) -> list[str]:
    found = (f"{a}-{b}".upper().replace("Х", "X") for a, b in ISSN_RE.findall(text))
    return list(dict.fromkeys(found))


def parse_specialties(spec_text: str, date_text: str) -> list[Specialty]:
    start, end = parse_interval(date_text)
    matches = list(SPECIALTY_RE.finditer(spec_text))
    specialties = []
    for i, m in enumerate(matches):
        stop = matches[i + 1].start() if i + 1 < len(matches) else len(spec_text)
        name = _clean(spec_text[m.end():stop]).strip(" ,;.")
        specialties.append(Specialty(m[1], name, start, end))
    return specialties


def parse_rows(rows) -> list[VakJournal]:
    """Собрать журналы из строк таблицы [№, название, ISSN, специальности, даты].

    Журнал занимает несколько строк и переходит через страницы: у продолжения пустой номер.
    Новая группа специальностей всегда со своей датой. Строка без даты — остаток предыдущей
    ячейки, даже если начинается с кода: так выглядит разрыв страницы.
    """
    raw = []
    for row in rows:
        if len(row) != COLUMNS:
            continue
        number, title, issn, spec, dates = ((c or "").strip() for c in row)
        if re.fullmatch(r"\d+\.?", number):
            raw.append((int(number.rstrip(".")), [title], [issn], [[spec, dates]]))
        elif not number and raw:
            _, titles, issns, segments = raw[-1]
            if not _contains("".join(titles), title):
                titles.append(title)
            issns.append(issn)
            if dates and SPECIALTY_RE.match(spec):
                segments.append([spec, dates])
            else:
                segments[-1][0] += "\n" + spec
                segments[-1][1] += "\n" + dates

    journals = []
    for number, titles, issns, segments in raw:
        full = _clean("\n".join(titles))
        note = NOTE_RE.search(full)
        title = full[: note.start()].strip() if note else full
        journals.append(
            VakJournal(
                title=title or full,
                issns=parse_issns("\n".join(issns)),
                specialties=[s for seg in segments for s in parse_specialties(*seg)],
                number=number,
                note=full[note.start():] if note and title else "",
            )
        )
    return journals


def missing_numbers(journals: list[VakJournal]) -> list[int]:
    """Пропуски в сквозной нумерации перечня: каждый — потерянный при разборе журнал."""
    seen = {j.number for j in journals}
    return sorted(set(range(1, max(seen, default=0) + 1)) - seen)


def find_as_of(text: str) -> date | None:
    match = AS_OF_RE.search(text)
    return _parse_date(match[1]) if match else None


def to_columns(cells, grid) -> list[str]:
    """Разложить ячейки (x0, x1, текст) по колонкам сетки: лишние линии внутри ячеек на части
    страниц дробят таблицу на 6–10 колонок."""
    row = [""] * COLUMNS
    for x0, x1, text in cells:
        center = (x0 + x1) / 2
        column = sum(center > edge for edge in grid[1:-1])
        # Рамка внутри ячейки повторяет часть её текста.
        if not _contains(row[column], text):
            row[column] = f"{row[column]}\n{text}".strip()
    return row


def read_pdf(path: Path, on_page=None) -> tuple[list[VakJournal], date | None]:
    import pdfplumber  # тяжёлый импорт, нужен только при загрузке перечня

    cell_rows, grids, as_of = [], Counter(), None
    with pdfplumber.open(path) as pdf:
        for index, page in enumerate(pdf.pages):
            if index == 0:
                as_of = find_as_of(page.extract_text() or "")
            for table in page.find_tables():
                # Рамка внутри ячейки; её текст уже есть в основной таблице. По числу границ
                # её не узнать: у подложки под строками разной ширины их сколько угодно.
                if len(table.rows[0].cells) < COLUMNS:
                    continue
                edges = {round(x) for cell in table.cells for x in (cell[0], cell[2])}
                if len(edges) == COLUMNS + 1:
                    grids[tuple(sorted(edges))] += 1
                for row, texts in zip(table.rows, table.extract()):
                    cell_rows.append(
                        [(c[0], c[2], t or "") for c, t in zip(row.cells, texts) if c]
                    )
            page.close()  # иначе на тысяче страниц кончается память
            if on_page:
                on_page(index + 1, len(pdf.pages))
    if not grids:
        raise VakFormatError("в файле не нашлось таблицы журналов со специальностями")
    grid = grids.most_common(1)[0][0]
    journals = parse_rows(to_columns(cells, grid) for cells in cell_rows)
    if not any(j.specialties for j in journals):
        raise VakFormatError("в файле не нашлось таблицы журналов со специальностями")
    return journals, as_of


def save(journals: list[VakJournal], as_of: date | None, db_path: Path = DEFAULT_DB) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = db_path.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    with closing(sqlite3.connect(tmp)) as db, db:
        db.executescript(
            """
            CREATE TABLE meta (as_of TEXT, journals INTEGER);
            CREATE TABLE journal (id INTEGER PRIMARY KEY, title TEXT, issns TEXT, note TEXT);
            CREATE TABLE specialty (
                journal_id INTEGER REFERENCES journal, code TEXT, name TEXT,
                since TEXT, until TEXT
            );
            CREATE INDEX specialty_code ON specialty (code);
            """
        )
        db.execute("INSERT INTO meta VALUES (?, ?)", (as_of and as_of.isoformat(), len(journals)))
        for journal in journals:
            journal_id = db.execute(
                "INSERT INTO journal (title, issns, note) VALUES (?, ?, ?)",
                (journal.title, " ".join(journal.issns), journal.note),
            ).lastrowid
            db.executemany(
                "INSERT INTO specialty VALUES (?, ?, ?, ?, ?)",
                [
                    (journal_id, s.code, s.name, s.start and s.start.isoformat(),
                     s.end and s.end.isoformat())
                    for s in journal.specialties
                ],
            )
    # Замена одним действием: неудачный импорт не портит уже загруженный перечень.
    os.replace(tmp, db_path)


RELEASES = DEFAULT_DB.parent / "releases"


def archive_current(db_path: Path = DEFAULT_DB, releases: Path = RELEASES) -> Path | None:
    """Сохранить текущий выпуск перед заменой: без него не с чем будет сравнить новый."""
    if not db_path.exists():
        return None
    with closing(sqlite3.connect(db_path)) as db:
        as_of = db.execute("SELECT as_of FROM meta").fetchone()[0] or "без-даты"
    releases.mkdir(parents=True, exist_ok=True)
    target = releases / f"vak_{as_of}.sqlite"
    target.write_bytes(db_path.read_bytes())
    return target


def list_releases(releases: Path = RELEASES) -> list[Path]:
    return sorted(releases.glob("vak_*.sqlite"))


class VakList:
    def __init__(self, db_path: Path = DEFAULT_DB):
        self._path = Path(db_path)
        self._index: tuple[float, VakIndex] | None = None

    def _connect(self):
        if not self._path.exists():
            raise VakNotLoaded
        return closing(sqlite3.connect(self._path))

    @property
    def loaded(self) -> bool:
        return self._path.exists()

    @property
    def index(self) -> "VakIndex":
        with self._connect() as db:
            # Новый импорт подхватывается без перезапуска сервиса.
            stamp = self._path.stat().st_mtime
            if self._index is None or self._index[0] != stamp:
                self._index = (stamp, VakIndex(db))
        return self._index[1]

    def as_of(self) -> date | None:
        with self._connect() as db:
            value = db.execute("SELECT as_of FROM meta").fetchone()[0]
        return date.fromisoformat(value) if value else None

    def by_specialty(self, code: str, today: date | None = None) -> list[VakHit]:
        today = (today or date.today()).isoformat()
        with self._connect() as db:
            found = db.execute(
                """
                SELECT j.title, j.issns, GROUP_CONCAT(s.name, '; '), MIN(s.since)
                FROM specialty s JOIN journal j ON j.id = s.journal_id
                WHERE s.code = :code
                  AND (s.since IS NULL OR s.since <= :today)
                  AND (s.until IS NULL OR s.until >= :today)
                GROUP BY j.id
                """,
                {"code": code, "today": today},
            ).fetchall()
        hits = [
            VakHit(t, tuple(i.split()), n, date.fromisoformat(d) if d else None)
            for t, i, n, d in found
        ]
        # Сортировка здесь, а не в SQL: SQLite не умеет сравнивать кириллицу без регистра.
        return sorted(hits, key=lambda h: h.title.casefold())

    def count(self) -> int:
        with self._connect() as db:
            return db.execute("SELECT journals FROM meta").fetchone()[0]


def _semantic(index):
    """Смысловой слой подбора, если собран (make embeddings) и стоит fastembed; иначе None."""
    if os.getenv("JOURNALS_NO_SEMANTIC") == "1":
        return None
    try:
        from .semantic import load
    except ImportError:  # нет numpy — нет и слоя
        return None
    return load(index)


# --- поиск поверх загруженного перечня -------------------------------------------------

# Записи действуют с 28.12.2018; раньше перечень существовал, но в этом файле его нет.
FIRST_YEAR = 2019
_OLD_TITLE = re.compile(r"в\s+Пер\w*\s*[«\"“](.+?)[»\"”]*\s*(?:ISSN|\)|$)", re.IGNORECASE)


def parse_codes(text: str) -> list[str]:
    """«1.2.2 + 2.3.5», «1.2.2; 2.3.5» → список кодов; пустой, если есть хоть одно не-код."""
    single = normalize_code(text)
    if single:
        return [single]
    parts = [p for p in re.split(r"[\s;+,]+|\bи\b", text) if p]
    codes = [normalize_code(p) for p in parts]
    return list(dict.fromkeys(codes)) if parts and all(codes) else []


@dataclass(frozen=True)
class SpecialtyInfo:
    code: str
    name: str
    journals: int


@dataclass(frozen=True)
class VakRecord:
    id: int
    title: str
    issns: tuple[str, ...]
    note: str
    specialties: tuple[Specialty, ...]

    def active(self, today: date | None = None) -> list[Specialty]:
        today = today or date.today()
        found = [s for s in self.specialties
                 if (s.start is None or s.start <= today) and (s.end is None or s.end >= today)]
        return sorted(found, key=lambda s: [int(n) for n in s.code.split(".")])

    def in_year(self, year: int, as_of: date) -> str:
        """Был ли журнал в перечне в этом году: yes, part, no или unknown.

        Считается по любой специальности: в 2022 году сменились сами коды, и вопрос
        «входил ли по 1.2.2 в 2020» не имеет смысла.
        """
        if year < FIRST_YEAR or year > as_of.year:
            return "unknown"
        first, last = date(year, 1, 1), min(date(year, 12, 31), as_of)
        spans = sorted(
            (max(s.start, first), min(s.end or last, last))
            for s in self.specialties
            if s.start and s.start <= last and (s.end is None or s.end >= first)
        )
        if not spans:
            return "unknown" if any(s.start is None for s in self.specialties) else "no"
        covered = first - timedelta(days=1)
        for start, end in spans:
            if start > covered + timedelta(days=1):
                return "part"
            covered = max(covered, end)
        return "yes" if covered >= last else "part"


class VakIndex:
    """Перечень в памяти: 3 тысячи журналов и 27 тысяч записей — это доли секунды."""

    def __init__(self, db: sqlite3.Connection):
        specialties: dict[int, list[Specialty]] = {}
        parse = lambda v: date.fromisoformat(v) if v else None  # noqa: E731
        for journal_id, code, name, since, until in db.execute("SELECT * FROM specialty"):
            specialties.setdefault(journal_id, []).append(
                Specialty(code, name, parse(since), parse(until)))
        self.records = [
            VakRecord(i, title, tuple(issns.split()), note or "", tuple(specialties.get(i, ())))
            for i, title, issns, note in db.execute("SELECT id, title, issns, note FROM journal")
        ]
        self.as_of = parse(db.execute("SELECT as_of FROM meta").fetchone()[0]) or date.today()
        self.by_issn: dict[str, VakRecord] = {}
        self.titles: dict[str, list[VakRecord]] = {}
        self._directory: tuple[date, list[SpecialtyInfo]] | None = None
        self._matcher = None
        # Прежние названия и ISSN — вторым проходом: действующий журнал важнее чужого прошлого.
        for record in self.records:
            for issn in record.issns:
                self.by_issn.setdefault(issn, record)
            self._add_title(record.title, record)
        for record in self.records:
            for issn in parse_issns(record.note):
                self.by_issn.setdefault(issn, record)
            for old in _OLD_TITLE.findall(record.note):
                self._add_title(old, record)

    def _add_title(self, title: str, record: VakRecord) -> None:
        key = normalize_title(title)
        if key and record not in self.titles.setdefault(key, []):
            self.titles[key].append(record)

    def by_title(self, title: str) -> VakRecord | None:
        found = self.titles.get(normalize_title(title), [])
        return found[0] if len(found) == 1 else None

    def directory(self, today: date | None = None) -> list[SpecialtyInfo]:
        today = today or date.today()
        if self._directory is None or self._directory[0] != today:
            self._directory = (today, self._build_directory(today))
        return self._directory[1]

    def _build_directory(self, today: date) -> list[SpecialtyInfo]:
        names, journals = {}, {}
        for record in self.records:
            for s in record.active(today):
                names.setdefault(s.code, Counter())[split_science(s.name)[0]] += 1
                journals.setdefault(s.code, set()).add(record.id)
        infos = [SpecialtyInfo(c, names[c].most_common(1)[0][0], len(journals[c])) for c in names]
        return sorted(infos, key=lambda i: [int(n) for n in i.code.split(".")])

    def find_specialties(self, query: str, today: date | None = None) -> list[SpecialtyInfo]:
        """По словам названия; окончания отбрасываются: «математического моделирования»."""
        words = [w if len(w) < 6 else w[: max(5, len(w) - 3)] for w in normalize_title(query).split()]
        words = [w for w in words if len(w) > 1]
        if not words:
            return []
        return [i for i in self.directory(today)
                if all(re.search(rf"\b{re.escape(w)}", normalize_title(i.name)) for w in words)]

    @property
    def matcher(self):
        from .matching import Matcher  # matching сам опирается на этот модуль
        from .openalex import load_titles

        # Действующие записи зависят от даты, поэтому словарь живёт один день.
        if self._matcher is None or self._matcher[0] != date.today():
            self._matcher = (date.today(), Matcher(self, articles=load_titles(), semantic=_semantic(self)))
        return self._matcher[1]

    def names(self, codes: list[str]) -> list[SpecialtyInfo]:
        known = {i.code: i for i in self.directory()}
        return [known[c] for c in codes if c in known]

    def by_codes(self, codes: list[str], science: str | None = None,
                 today: date | None = None) -> list[VakHit]:
        """Журналы, где действуют все коды сразу; отрасль должна совпасть у каждого."""
        hits = []
        for record in self.records:
            matched = []
            for code in codes:
                specs = [s for s in record.active(today) if s.code == code
                         and (not science or science in split_science(s.name)[1])]
                if not specs:
                    break
                matched.append(specs)
            else:
                flat = [s for specs in matched for s in specs]
                starts = [s.start for s in flat if s.start]
                hits.append(VakHit(record.title, record.issns,
                                   "; ".join(f"{s.code} {s.name}" for s in flat),
                                   min(starts) if starts else None))
        return sorted(hits, key=lambda h: h.title.casefold())

    def sciences(self, codes: list[str], today: date | None = None) -> list[str]:
        """Отрасли, по которым у выборки есть журналы."""
        found = set()
        for record in self.records:
            active = record.active(today)
            if all(any(s.code == c for s in active) for c in codes):
                found |= {x for s in active if s.code in codes for x in split_science(s.name)[1]}
        return sorted(found)
