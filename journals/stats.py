"""Цифры для страницы статистики: всё считается по локальному перечню и сохранённым ответам РЦНИ."""

from collections import Counter
from dataclasses import dataclass
from datetime import date

from .sciences import split_science
from .vak import FIRST_YEAR, VakIndex

LEVEL_ORDER = ["1", "2", "3", "4", "без уровня", "исключён", "нет в БС"]


@dataclass(frozen=True)
class Bar:
    label: str
    value: int


def by_science(index: VakIndex, today: date | None = None) -> list[Bar]:
    """Журналы по отраслям; журнал с несколькими отраслями считается в каждой."""
    counts = Counter()
    for record in index.records:
        branches = {b for s in record.active(today) for b in split_science(s.name)[1]}
        counts.update(branches)
    return [Bar(name, n) for name, n in counts.most_common()]


def by_year(index: VakIndex) -> list[Bar]:
    """Сколько журналов было в перечне на 1 января каждого года и на дату выпуска.

    Считается по истории выпуска, поэтому прошлые годы занижены на те журналы,
    которых в файле уже нет совсем.
    """
    points = [date(year, 1, 1) for year in range(FIRST_YEAR, index.as_of.year + 1)]
    if points[-1] != index.as_of:
        points.append(index.as_of)
    bars = []
    for day in points:
        count = sum(1 for r in index.records if r.active(day))
        label = str(day.year) if (day.month, day.day) == (1, 1) else day.strftime("%d.%m.%Y")
        bars.append(Bar(label, count))
    return bars


def levels(index: VakIndex, codes: list[str], whitelist) -> tuple[list[Bar], int, int]:
    """Уровни Белого списка у журналов специальности — только из сохранённых ответов,
    без запросов к сайту. Возвращает столбики, сколько известно и сколько всего."""
    hits = index.by_codes(codes)
    counts = Counter()
    known = 0
    for hit in hits:
        found = None
        for issn in hit.issns:
            found = whitelist.cached_level(issn)
            if found != "unknown":
                break
        if found == "unknown" or not hit.issns:
            continue
        known += 1
        if found is None:
            counts["нет в БС"] += 1
        elif found.excluded:
            counts["исключён"] += 1
        else:
            counts[str(found.level) if found.level else "без уровня"] += 1
    return [Bar(k, counts[k]) for k in LEVEL_ORDER if counts[k]], known, len(hits)
