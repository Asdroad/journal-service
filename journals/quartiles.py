"""Квартили журналов перечня ВАК: топ специальности, распределение Q1–Q4 и обратный поиск.

Прямо: специальность → её журналы от Q1 к Q4 и сколько журналов в каждом квартиле.
Обратно: квартиль → в каких специальностях больше всего таких журналов.

Считается только по сохранённым ответам РЦНИ, без запросов к сайту: квартили лежат в карточке
каждого журнала отдельно, и перебирать тысячи карточек на каждый запрос нельзя. Журнал без
сохранённой карточки — «нет данных», а не «нет квартиля».
"""

from collections import Counter
from dataclasses import dataclass

from .rating import _level
from .whitelist import Card

QUARTILES = ("Q1", "Q2", "Q3", "Q4")
NONE = "нет квартиля"
BUCKETS = (*QUARTILES, NONE)
UNKNOWN = "unknown"


@dataclass(frozen=True)
class JournalQuartile:
    value: str | None  # Q1–Q4; None — квартиля нет
    source: str = ""
    year: int | None = None
    level: int | None = None  # уровень Белого списка — второй ключ сортировки


@dataclass(frozen=True)
class Row:
    title: str
    issns: tuple[str, ...]
    quartile: JournalQuartile | str  # или UNKNOWN


@dataclass(frozen=True)
class SpecialtyResult:
    rows: list[Row]
    counts: dict[str, int]
    known: int
    total: int


@dataclass(frozen=True)
class SpecialtyCount:
    code: str
    name: str
    count: int
    known: int
    total: int

    @property
    def share(self) -> float:
        return self.count / self.known if self.known else 0.0


@dataclass(frozen=True)
class QuartileResult:
    quartile: str
    specialties: list[SpecialtyCount]
    journals: list[Row]


def journal_quartile(cache, issns) -> JournalQuartile | str:
    """Лучший квартиль за последний год (SJR или CiteScore) или UNKNOWN, если данных нет."""
    level = _level(cache, issns)
    if level == UNKNOWN:
        return UNKNOWN
    if level is None:
        # Квартили РЦНИ показывает в карточке Белого списка; журнала там нет — квартиля не знаем
        # и не придумываем, для нас это «нет квартиля», как и в сводном рейтинге.
        return JournalQuartile(None)
    found = cache.cached_quartiles(level.id)
    if found is None:
        return UNKNOWN
    best = sorted(Card(level.id, "", [], quartiles=found).best_quartiles, key=lambda q: q.value)
    if not best:
        return JournalQuartile(None, level=level.level)
    return JournalQuartile(best[0].value, best[0].source, best[0].year, level.level)


def _order(row: Row):
    q = row.quartile
    if q == UNKNOWN:
        return (2, 9, 9, row.title.casefold())
    rank = QUARTILES.index(q.value) if q.value else len(QUARTILES)
    return (0 if q.value else 1, rank, q.level or 9, row.title.casefold())


def for_specialty(index, codes: list[str], cache) -> SpecialtyResult:
    rows = sorted((Row(h.title, h.issns, journal_quartile(cache, h.issns)) for h in index.by_codes(codes)),
                  key=_order)
    counts = Counter(r.quartile.value or NONE for r in rows if r.quartile != UNKNOWN)
    known = sum(r.quartile != UNKNOWN for r in rows)
    return SpecialtyResult(rows, {b: counts[b] for b in BUCKETS}, known, len(rows))


def for_quartile(index, quartile: str, cache) -> QuartileResult:
    if quartile not in QUARTILES:
        raise ValueError(f"квартиль — один из {', '.join(QUARTILES)}")
    names = {i.code: i.name for i in index.directory()}
    count, known, total = Counter(), Counter(), Counter()
    journals = []
    # Один проход по перечню: у журнала несколько специальностей, а квартиль один.
    for record in index.records:
        codes = {s.code for s in record.active()}
        if not codes:
            continue
        q = journal_quartile(cache, record.issns)
        hit = q != UNKNOWN and q.value == quartile
        if hit:
            journals.append(Row(record.title, record.issns, q))
        for code in codes:
            total[code] += 1
            known[code] += q != UNKNOWN
            count[code] += hit
    specialties = [SpecialtyCount(c, names.get(c, ""), count[c], known[c], total[c]) for c in count if count[c]]
    # При равном числе выше та специальность, где такие журналы — большая доля известных.
    specialties.sort(key=lambda s: (-s.count, -s.share, [int(n) for n in s.code.split(".")]))
    return QuartileResult(quartile, specialties, sorted(journals, key=_order))
