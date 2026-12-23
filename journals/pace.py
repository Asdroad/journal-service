"""Сроки и оплата публикации: как долго ждать статью и берёт ли журнал деньги.

Срока «подача → публикация» нет ни в перечне ВАК, ни в Белом списке. Источников два:
- DOAJ — каталог журналов открытого доступа. У журналов из него есть средний срок от подачи
  до публикации в неделях и отметка, берёт ли журнал плату за публикацию (APC) и сколько.
- OpenAlex — сколько статей и выпусков журнал выпустил за последний полный год. Это косвенная
  мера: при 12 выпусках в год статья обычно ждёт меньше, чем при двух.

Журнала нет в DOAJ — значит, оплату мы не знаем, а не «бесплатно». Данные собирает
collect_pace.py в data/pace.sqlite; сайт к внешним сервисам на каждый запрос не ходит.
"""

import json
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "pace.sqlite"


@dataclass(frozen=True)
class Pace:
    weeks: int | None = None        # DOAJ: от подачи до публикации
    has_apc: bool | None = None     # DOAJ: None — не знаем
    apc: str = ""                   # «30 000 RUB / 380 USD»
    apc_url: str = ""
    in_doaj: bool = False
    issues: int | None = None       # OpenAlex: разных выпусков за год
    works: int | None = None        # OpenAlex: статей за год
    year: int | None = None
    counted: bool = False           # OpenAlex уже ответил; False — выпуски дособрать позже

    @property
    def months_between_issues(self) -> int | None:
        return max(1, round(12 / self.issues)) if self.issues else None


def _price(value) -> str:
    return f"{int(value):,}".replace(",", " ") if float(value).is_integer() else str(value)


def parse_doaj(payload: dict) -> dict:
    results = payload.get("results") or []
    if not results:
        return {"in_doaj": False, "weeks": None, "has_apc": None, "apc": "", "apc_url": ""}
    bib = results[0].get("bibjson", {})
    apc = bib.get("apc") or {}
    has_apc = apc.get("has_apc")
    prices = " / ".join(f"{_price(p['price'])} {p['currency']}" for p in apc.get("max") or []
                        if p.get("price") is not None) if has_apc else ""
    weeks = bib.get("publication_time_weeks")
    return {"in_doaj": True, "weeks": int(weeks) if weeks else None,
            "has_apc": None if has_apc is None else bool(has_apc), "apc": prices, "apc_url": apc.get("url") or ""}


def parse_works(payload: dict) -> tuple[int, int | None]:
    """Статей за год и число разных выпусков; статьи без номера выпуска выпуск не добавляют."""
    items = payload.get("results") or []
    issues = {(w.get("biblio", {}).get("volume"), w["biblio"]["issue"]) for w in items
              if (w.get("biblio") or {}).get("issue")}
    return payload.get("meta", {}).get("count", len(items)), len(issues) or None


class PaceStore:
    def __init__(self, path: Path = DEFAULT_DB):
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS pace (issn TEXT PRIMARY KEY, fetched TEXT, data TEXT)")

    def put(self, issn: str, value: Pace) -> None:
        with closing(sqlite3.connect(self._path)) as db, db:
            db.execute("INSERT OR REPLACE INTO pace VALUES (?, ?, ?)",
                       (issn, date.today().isoformat(), json.dumps(asdict(value), ensure_ascii=False)))

    def done(self) -> set[str]:
        with closing(sqlite3.connect(self._path)) as db, db:
            return {row[0] for row in db.execute("SELECT issn FROM pace")}

    def uncounted(self) -> set[str]:
        return {issn for issn, value in self.all().items() if not value.counted}

    def all(self) -> dict[str, Pace]:
        with closing(sqlite3.connect(self._path)) as db, db:
            return {issn: Pace(**_known(json.loads(text))) for issn, text in db.execute("SELECT issn, data FROM pace")}


def _known(data: dict) -> dict:
    # Записи до появления поля counted собраны с ответом OpenAlex: тогда без него не сохраняли.
    data.setdefault("counted", True)
    return {k: v for k, v in data.items() if k in Pace.__dataclass_fields__}


def load(path: Path = DEFAULT_DB) -> dict[str, Pace]:
    return PaceStore(path).all() if path.exists() else {}


def find(data: dict[str, Pace], issns) -> Pace | None:
    """Данные по первому ISSN, для которого они есть: печатный и электронный — один журнал."""
    return next((data[i] for i in issns if i in data), None)


@dataclass(frozen=True)
class Row:
    title: str
    issns: tuple[str, ...]
    pace: Pace | None


@dataclass(frozen=True)
class SpecialtyResult:
    rows: list[Row]
    with_weeks: int
    with_issues: int
    paid: int
    free: int
    total: int


def _order(row: Row):
    p = row.pace
    # Срок из DOAJ — прямая мера, частота выпусков — косвенная, поэтому их не смешиваем:
    # сначала журналы с известным сроком, потом по частоте, без данных — в конце.
    if p and p.weeks:
        return (0, p.weeks, row.title.casefold())
    if p and p.issues:
        return (1, -p.issues, row.title.casefold())
    return (2, 0, row.title.casefold())


def for_specialty(index, codes: list[str], data: dict[str, Pace]) -> SpecialtyResult:
    rows = sorted((Row(h.title, h.issns, find(data, h.issns)) for h in index.by_codes(codes)), key=_order)
    paces = [r.pace for r in rows if r.pace]
    return SpecialtyResult(rows, sum(bool(p.weeks) for p in paces), sum(bool(p.issues) for p in paces),
                           sum(p.has_apc is True for p in paces), sum(p.has_apc is False for p in paces), len(rows))


def plural(n: int, one: str, few: str, many: str) -> str:
    """«1 неделя», «4 недели», «16 недель»."""
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} {one}"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return f"{n} {few}"
    return f"{n} {many}"
