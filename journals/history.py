"""История журнала для паспорта: уровень Белого списка по годам и записи перечня ВАК во времени."""

from dataclasses import dataclass
from datetime import date, timedelta

from .vak import FIRST_YEAR, VakRecord
from .whitelist import Card


@dataclass(frozen=True)
class LevelPoint:
    year: int
    level: int | None
    state: str  # level, not_yet (ещё не включён), none (уровень не указан) или excluded

    @property
    def text(self) -> str:
        return {"level": f"уровень {self.level}", "not_yet": "ещё не был в списке",
                "excluded": "исключён из списка", "none": "уровень не указан"}[self.state]


def level_history(card: Card) -> list[LevelPoint]:
    """Точка на каждый год, за который API отвечал. Год без уровня остаётся в ряду с причиной,
    если она известна: null в API значит и «ещё не включён», и «уровень за год пока не присвоен»."""
    excluded_year = int(card.excluded[-4:]) if card.excluded else None
    included_year = int(card.included[-4:]) if card.included and card.included[-4:].isdigit() else None
    points = []
    for year in card.list_years:
        if included_year and year < included_year:
            points.append(LevelPoint(year, None, "not_yet"))
        elif excluded_year and year > excluded_year:
            points.append(LevelPoint(year, None, "excluded"))
        elif year in card.levels:
            points.append(LevelPoint(year, card.levels[year], "level"))
        else:
            points.append(LevelPoint(year, None, "none"))
    return points


@dataclass(frozen=True)
class Span:
    start: date
    end: date
    left: float  # проценты ширины шкалы
    width: float
    ongoing: bool
    unknown_start: bool


@dataclass(frozen=True)
class Track:
    code: str
    name: str
    spans: tuple[Span, ...]
    active: bool


@dataclass(frozen=True)
class Timeline:
    first: date
    last: date
    years: list[tuple[int, float]]
    tracks: list[Track]

    @property
    def has_old(self) -> bool:
        return any(t.code.startswith("0") for t in self.tracks)


def _code_key(code: str) -> list[int]:
    return [int(n) for n in code.split(".")]


def vak_timeline(record: VakRecord, as_of: date) -> Timeline | None:
    if not record.specialties:
        return None
    first, last = date(FIRST_YEAR, 1, 1), as_of
    total = (last - first).days or 1

    def pct(day: date) -> float:
        return round(100 * (day - first).days / total, 2)

    by_code: dict[str, list] = {}
    for s in record.specialties:
        by_code.setdefault(s.code, []).append(s)

    tracks = []
    for code, specs in by_code.items():
        # Дата начала с опечаткой в PDF: полоса идёт от начала шкалы с пометкой, а не с выдуманной даты.
        raw = sorted(((s.start or first, s.end or last, s.start is None, s.end is None) for s in specs),
                     key=lambda r: r[0])
        merged = []
        for start, end, unknown, ongoing in raw:
            start, end = max(start, first), min(end, last)
            if end < start:
                continue
            if merged and start <= merged[-1][1] + timedelta(days=1):
                prev = merged[-1]
                merged[-1] = (prev[0], max(prev[1], end), prev[2], prev[3] or ongoing)
            else:
                merged.append((start, end, unknown, ongoing))
        if not merged:
            continue
        spans = tuple(Span(s, e, pct(s), max(round(pct(e) - pct(s), 2), 0.6), ongoing, unknown)
                      for s, e, unknown, ongoing in merged)
        active = any(sp.ongoing or sp.end >= as_of for sp in spans)
        tracks.append(Track(code, specs[-1].name, spans, active))

    tracks.sort(key=lambda t: (not t.active, t.code.startswith("0"), _code_key(t.code)))
    years = [(y, pct(date(y, 1, 1))) for y in range(FIRST_YEAR, last.year + 1)]
    return Timeline(first, last, years, tracks)
