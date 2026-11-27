"""Что изменилось в перечне ВАК: между двумя выпусками или с какой-то даты.

Каждая запись перечня хранит даты «с» и «по», поэтому один выпуск знает и своё прошлое:
состояние на любую дату восстанавливается из него же. С одной оговоркой: журнал, которого
больше нет в файле, в истории не виден — его покажет только сравнение двух выпусков.
"""

from dataclasses import dataclass, field
from datetime import date

from .text import normalize_title
from .vak import VakIndex, VakRecord


@dataclass
class JournalChange:
    title: str
    issns: tuple[str, ...]
    added: list[str] = field(default_factory=list)    # коды, по которым журнал появился
    removed: list[str] = field(default_factory=list)  # коды, по которым ушёл
    old_title: str | None = None


@dataclass
class Changes:
    since: date
    until: date
    new_journals: list[JournalChange]
    gone_journals: list[JournalChange]
    changed: list[JournalChange]
    renamed: list[JournalChange]
    complete: bool  # False: история одного выпуска, исчезнувшие журналы не видны

    @property
    def empty(self) -> bool:
        return not (self.new_journals or self.gone_journals or self.changed or self.renamed)


def _codes(record: VakRecord, day: date, codes: set[str]) -> set[str]:
    found = {s.code for s in record.active(day)}
    return found & codes if codes else found


def _key(record: VakRecord) -> str:
    return record.issns[0] if record.issns else normalize_title(record.title)


def _pairs(old: VakIndex, new: VakIndex):
    """Сопоставить журналы двух выпусков: по любому общему ISSN, иначе по названию."""
    by_issn = {i: r for r in old.records for i in r.issns}
    by_title = {normalize_title(r.title): r for r in old.records}
    matched, pairs = set(), []
    for record in new.records:
        twin = next((by_issn[i] for i in record.issns if i in by_issn), None)
        twin = twin or by_title.get(normalize_title(record.title))
        if twin is not None and twin.id not in matched:
            matched.add(twin.id)
        else:
            twin = None
        pairs.append((twin, record))
    pairs += [(r, None) for r in old.records if r.id not in matched]
    return pairs


def _sort(items: list[JournalChange]) -> list[JournalChange]:
    return sorted(items, key=lambda c: c.title.casefold())


def compare(old: VakIndex, since: date, new: VakIndex, until: date, codes=(), complete=True) -> Changes:
    codes = set(codes)
    result = Changes(since, until, [], [], [], [], complete)
    for before, after in _pairs(old, new):
        was = _codes(before, since, codes) if before else set()
        now = _codes(after, until, codes) if after else set()
        record = after or before
        change = JournalChange(record.title, record.issns, sorted(now - was), sorted(was - now))
        if not was and now:
            result.new_journals.append(change)
        elif was and not now:
            result.gone_journals.append(change)
        elif change.added or change.removed:
            result.changed.append(change)
        if before and after and was and now and normalize_title(before.title) != normalize_title(after.title):
            result.renamed.append(JournalChange(after.title, after.issns, old_title=before.title))
    for name in ("new_journals", "gone_journals", "changed", "renamed"):
        setattr(result, name, _sort(getattr(result, name)))
    return result


def since_date(index: VakIndex, since: date, codes=()) -> Changes:
    """Изменения с даты по истории самого выпуска."""
    return compare(index, since, index, index.as_of, codes, complete=False)
