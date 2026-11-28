"""Портфель публикаций: «засчитается ли» для каждой статьи автора сразу.

Журнал ищется в перечне ВАК по ISSN, а если его нет — по названию журнала. Белый список
спрашивается по одному разу на журнал и только через API уровней: один запрос вместо четырёх.
"""

from dataclasses import dataclass, field

from .eligibility import Period, VakVerdict, WhitelistVerdict, check_vak, check_whitelist, parse_when
from .orcid import Work
from .vak import VakIndex, VakRecord
from .whitelist import SourceUnavailable

JOURNAL_TYPES = {"journal-article", "review", "editorial", "letter", "article"}
MAX_JOURNALS = 40  # больше — уже долго ждать, а сайт РЦНИ чужой


@dataclass
class Row:
    work: Work
    record: VakRecord | None = None
    found_by: str = ""  # ISSN или название
    period: Period | None = None
    vak: VakVerdict | None = None
    wl: WhitelistVerdict | None = None
    note: str = ""


@dataclass
class Portfolio:
    rows: list[Row] = field(default_factory=list)
    skipped: int = 0  # книги, доклады без ISSN и прочее, что не статья в журнале
    site_down: bool = False
    over_limit: int = 0  # журналы, по которым Белый список не спрашивали из-за лимита

    @property
    def total(self) -> int:
        return len(self.rows)

    @property
    def counted(self) -> int:
        return sum(1 for r in self.rows if r.vak and r.vak.status == "yes")

    @property
    def partly(self) -> int:
        return sum(1 for r in self.rows if r.vak and r.vak.status == "part")


def _record(index: VakIndex, work: Work) -> tuple[VakRecord | None, str]:
    for issn in work.issns:
        if issn in index.by_issn:
            return index.by_issn[issn], "ISSN"
    if work.journal:
        found = index.by_title(work.journal)
        if found:
            return found, "название"
    return None, ""


def check(works: list[Work], index: VakIndex, whitelist, codes: list[str]) -> Portfolio:
    result = Portfolio()
    asked: dict[tuple[str, ...], object] = {}
    for work in works:
        if work.type not in JOURNAL_TYPES and not work.issns:
            result.skipped += 1
            continue
        row = Row(work)
        row.record, row.found_by = _record(index, work)
        has_journal = bool(work.issns or work.journal)
        if not has_journal:
            row.note = "в ORCID не указан журнал"
        row.period = parse_when(work.when) if work.when else None
        if row.period is None:
            row.note = row.note or "в ORCID нет даты публикации"
            result.rows.append(row)
            continue
        row.vak = check_vak(row.record, row.period, codes, index.as_of)
        issns = tuple(dict.fromkeys(list(work.issns) + list(row.record.issns if row.record else ())))
        if issns:
            if issns not in asked:
                if len(asked) >= MAX_JOURNALS:
                    result.over_limit += 1
                    asked[issns] = "unknown"
                else:
                    try:
                        asked[issns] = whitelist.level_card(list(issns))
                    except SourceUnavailable:
                        asked[issns] = "unknown"
                        result.site_down = True
            card = asked[issns]
            row.wl = check_whitelist(None if card == "unknown" else card, row.period, site_down=card == "unknown")
        result.rows.append(row)
    return result
