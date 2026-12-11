"""Статьи автора из открытого API ORCID (pub.orcid.org) — ключ не нужен.

В ORCID уходит только сам идентификатор, который ввёл пользователь.
"""

import re
from dataclasses import dataclass

import requests

API = "https://pub.orcid.org/v3.0/{orcid}/works"
# Между группами — дефис, пробел или длинное тире: так ORCID копируется из PDF и визиток.
ORCID_RE = re.compile(r"(\d{4})[-‐–— ]?(\d{4})[-‐–— ]?(\d{4})[-‐–— ]?(\d{3}[\dXx])")


class OrcidNotFound(Exception):
    """Такого ORCID нет."""


class OrcidUnavailable(Exception):
    """ORCID не ответил: это не то же самое, что «у автора нет статей»."""


@dataclass(frozen=True)
class Work:
    title: str
    journal: str | None
    issns: tuple[str, ...]
    doi: str | None
    year: int | None
    when: str  # «2024», «03.2024» или «15.03.2024» — в виде, который понимает eligibility.parse_when
    type: str


def _checksum(digits: str) -> str:
    # ISO 7064 Mod 11-2, как в документации ORCID.
    total = 0
    for d in digits:
        total = (total + int(d)) * 2
    rest = (12 - total % 11) % 11
    return "X" if rest == 10 else str(rest)


def normalize_orcid(text: str) -> str | None:
    """Идентификатор, ссылка orcid.org/… или 16 знаков подряд → 0000-0002-1825-0097; иначе None."""
    match = ORCID_RE.search(text.strip())
    if not match:
        return None
    raw = "".join(match.groups()).upper()
    if _checksum(raw[:15]) != raw[15]:
        return None
    return "-".join(raw[i:i + 4] for i in range(0, 16, 4))


def _value(node, *path):
    for key in path:
        if not isinstance(node, dict):
            return None
        node = node.get(key)
    return node


def _when(date: dict | None) -> tuple[int | None, str]:
    year = _value(date, "year", "value")
    if not year:
        return None, ""
    month, day = _value(date, "month", "value"), _value(date, "day", "value")
    if month and day:
        return int(year), f"{int(day):02d}.{int(month):02d}.{year}"
    if month:
        return int(year), f"{int(month):02d}.{year}"
    return int(year), str(year)


def parse_works(data: dict) -> list[Work]:
    """Одна работа на группу: ORCID склеивает в группу копии одной статьи из разных источников."""
    works = []
    for group in data.get("group") or []:
        summaries = group.get("work-summary") or []
        if not summaries:
            continue
        # Берётся копия, где больше всего сведений о журнале.
        best = max(summaries, key=lambda s: (bool(_ids(s, "issn")), bool(_value(s, "journal-title", "value"))))
        year, when = _when(best.get("publication-date"))
        doi = _ids(best, "doi")
        works.append(Work(
            title=_value(best, "title", "title", "value") or "без названия",
            journal=_value(best, "journal-title", "value"),
            issns=tuple(dict.fromkeys(i.upper() for i in _ids(best, "issn", every=True))),
            doi=doi or None,
            year=year,
            when=when,
            type=best.get("type") or "",
        ))
    return works


def _ids(summary: dict, kind: str, every: bool = False):
    found = [e.get("external-id-value") for e in (_value(summary, "external-ids", "external-id") or [])
             if e.get("external-id-type") == kind and e.get("external-id-value")]
    return found if every else (found[0] if found else "")


def fetch_works(orcid: str, session: requests.Session | None = None) -> list[Work]:
    session = session or requests.Session()
    try:
        response = session.get(API.format(orcid=orcid), timeout=(8, 20), headers={
            "Accept": "application/json", "User-Agent": "journal-service/1.0 (student project)"})
    except requests.RequestException as error:
        raise OrcidUnavailable("ORCID не отвечает") from error
    if response.status_code == 404:
        raise OrcidNotFound(orcid)
    if response.status_code != 200:
        raise OrcidUnavailable(f"ORCID ответил {response.status_code}")
    return parse_works(response.json())
