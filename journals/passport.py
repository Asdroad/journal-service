"""Паспорт журнала: Белый список и перечень ВАК в одном ответе."""

from dataclasses import dataclass

from .vak import VakNotLoaded, VakRecord
from .whitelist import Card, SearchResult, SourceUnavailable, normalize_issn


@dataclass
class Passport:
    card: Card | None = None
    result: SearchResult | None = None
    vak: VakRecord | None = None
    source_down: bool = False


def vak_record(vak, issns) -> VakRecord | None:
    try:
        index = vak.index
    except VakNotLoaded:
        return None
    return next((index.by_issn[i] for i in issns if i in index.by_issn), None)


def _vak_by_query(vak, query: str) -> VakRecord | None:
    issn = normalize_issn(query)
    if issn:
        return vak_record(vak, [issn])
    try:
        return vak.index.by_title(query)
    except VakNotLoaded:
        return None


def build(whitelist, vak, query: str) -> Passport:
    passport = Passport(vak=_vak_by_query(vak, query))
    try:
        passport.card, passport.result = whitelist.lookup(query)
        if passport.card is None and passport.vak and not normalize_issn(query):
            # Названия у ВАК и РЦНИ расходятся, а ISSN у них общий.
            for issn in passport.vak.issns:
                passport.card, _ = whitelist.lookup(issn)
                if passport.card:
                    break
    except SourceUnavailable:
        # Перечень ВАК локальный: его часть ответа не зависит от чужого сайта.
        passport.source_down = True
    if passport.card:
        passport.vak = vak_record(vak, passport.card.issns) or passport.vak
    return passport


def for_card(whitelist, vak, journal_id: int) -> Passport | None:
    card = whitelist.card(journal_id)
    return Passport(card=card, vak=vak_record(vak, card.issns)) if card else None
