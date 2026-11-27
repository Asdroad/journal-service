"""«Засчитается ли публикация»: был ли журнал в перечне ВАК по специальности на дату выхода
статьи и что о нём говорил Белый список.

Ответ — по данным загруженного выпуска перечня и карточки РЦНИ, это не юридическое заключение:
окончательно решает диссертационный совет.
"""

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from .vak import FIRST_YEAR, Specialty, VakRecord

# Шифры старой номенклатуры (05.13.18 и т. п.) действовали в перечне до 16.10.2022.
OLD_CODES_END = date(2022, 10, 16)
MONTHS = {"январ": 1, "феврал": 2, "март": 3, "апрел": 4, "ма": 5, "июн": 6, "июл": 7,
          "август": 8, "сентябр": 9, "октябр": 10, "ноябр": 11, "декабр": 12}


@dataclass(frozen=True)
class Period:
    first: date
    last: date
    label: str


def parse_when(text: str) -> Period | None:
    """«2024», «03.2024», «март 2024», «15.03.2024», «2024-03-15» → период; иначе None."""
    text = " ".join(text.lower().split()).replace("г.", "").replace("года", "").replace("год", "").strip()
    try:
        if m := re.fullmatch(r"(\d{4})", text):
            year = int(m[1])
            return Period(date(year, 1, 1), date(year, 12, 31), f"{year} год")
        if m := re.fullmatch(r"(\d{1,2})[./](\d{4})", text):
            return _month(int(m[2]), int(m[1]))
        if m := re.fullmatch(r"([а-я]+)\s+(\d{4})", text):
            month = next((n for stem, n in MONTHS.items() if m[1].startswith(stem)), None)
            return _month(int(m[2]), month) if month else None
        if m := re.fullmatch(r"(\d{1,2})[./](\d{1,2})[./](\d{4})", text):
            day = date(int(m[3]), int(m[2]), int(m[1]))
            return Period(day, day, f"{day:%d.%m.%Y}")
        if m := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", text):
            day = date(int(m[1]), int(m[2]), int(m[3]))
            return Period(day, day, f"{day:%d.%m.%Y}")
    except ValueError:
        return None
    return None


def _month(year: int, month: int) -> Period | None:
    if not 1 <= month <= 12:
        return None
    first = date(year, month, 1)
    last = (date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1))
    return Period(first, last, f"{first:%m.%Y}")


def coverage(specs: list[Specialty], first: date, last: date) -> str:
    """yes — записи покрывают весь период, part — часть, no — ни дня, unknown — дат нет."""
    spans = sorted(
        (max(s.start, first), min(s.end or last, last))
        for s in specs if s.start and s.start <= last and (s.end is None or s.end >= first)
    )
    if not spans:
        return "unknown" if any(s.start is None for s in specs) else "no"
    covered = first - timedelta(days=1)
    for start, end in spans:
        if start > covered + timedelta(days=1):
            return "part"
        covered = max(covered, end)
    return "yes" if covered >= last else "part"


@dataclass
class VakVerdict:
    status: str  # yes, part, other, no, not_listed, unknown
    codes_then: list[str] = field(default_factory=list)  # какие коды действовали в этот период
    periods: list[Specialty] = field(default_factory=list)  # записи по выбранным кодам
    old_codes: list[str] = field(default_factory=list)  # шифры старой номенклатуры в этот период
    note: str = ""


@dataclass
class WhitelistVerdict:
    status: str  # in, part, not_yet, excluded, not_in, unknown
    level: int | None = None
    level_year: int | None = None
    note: str = ""


def check_vak(record: VakRecord | None, period: Period, codes: list[str], as_of: date) -> VakVerdict:
    if record is None:
        return VakVerdict("not_listed")
    first, last = period.first, period.last
    if last.year < FIRST_YEAR:
        return VakVerdict("unknown", note=f"Записи загруженного перечня начинаются с {FIRST_YEAR - 1} года.")
    if first > as_of:
        return VakVerdict("unknown", note=f"Перечень загружен по состоянию на {as_of:%d.%m.%Y}: дальше он неизвестен.")
    last = min(last, as_of)
    then = [s for s in record.specialties if coverage([s], first, last) in ("yes", "part")]
    codes_then = sorted({s.code for s in then}, key=_code_order)
    old = [c for c in codes_then if re.fullmatch(r"\d{2}\.\d{2}\.\d{2}", c)]
    if not codes:
        status = coverage(list(record.specialties), first, last)
        return VakVerdict(status, codes_then, [], old)
    chosen = [s for s in record.specialties if s.code in codes]
    per_code = [coverage([s for s in chosen if s.code == c], first, last) for c in codes]
    if all(v == "yes" for v in per_code):
        status = "yes"
    elif any(v in ("yes", "part") for v in per_code):
        status = "part"
    elif any(v == "unknown" for v in per_code):
        status = "unknown"
    else:
        status = "other" if codes_then else "no"
    note = ""
    if status in ("other", "no") and old and first <= OLD_CODES_END and all(not _is_old(c) for c in codes):
        # До октября 2022 года журнал стоял в перечне по старым шифрам: соответствие решает совет.
        note = ("В этот период в перечне действовали шифры старой номенклатуры: " + ", ".join(old) +
                ". Если ваша специальность соответствует одному из них, публикация может быть зачтена.")
    return VakVerdict(status, codes_then, sorted(chosen, key=lambda s: (s.start or date.min)), old, note)


def _is_old(code: str) -> bool:
    return bool(re.fullmatch(r"\d{2}\.\d{2}\.\d{2}", code))


def _code_order(code: str) -> list[int]:
    return [int(n) for n in code.split(".")]


def _parse_ru(text: str | None) -> date | None:
    if not text:
        return None
    day, month, year = map(int, text.split("."))
    return date(year, month, day)


def check_whitelist(card, period: Period, site_down: bool = False) -> WhitelistVerdict:
    if card is None:
        return WhitelistVerdict("unknown" if site_down else "not_in")
    accepted, excluded = _parse_ru(card.included), _parse_ru(card.excluded)
    first, last = period.first, period.last
    if accepted and last < accepted:
        status = "not_yet"
    elif excluded and first >= excluded:
        status = "excluded"
    elif (accepted and first < accepted) or (excluded and last >= excluded):
        status = "part"
    else:
        status = "in"
    # Действует последний утверждённый к тому году уровень; до 2023 года уровней не было.
    known = {y: v for y, v in (card.levels or {}).items() if y <= last.year}
    verdict = WhitelistVerdict(status)
    if known and status != "not_yet":
        verdict.level_year = max(known)
        verdict.level = known[verdict.level_year]
    elif card.levels and status != "not_yet":
        verdict.note = f"Уровни Белого списка утверждаются с {min(card.levels)} года."
    return verdict
