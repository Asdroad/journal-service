"""Сроки и оплата публикации журналов перечня: DOAJ и OpenAlex → data/pace.sqlite.

    python collect_pace.py --limit 4000

В DOAJ и OpenAlex уходят только ISSN журналов из перечня. Сбор идёт частями и продолжается
с того места, где остановился. Без ключа у OpenAlex небольшой дневной бюджет на адрес: когда он
кончается, сбор продолжает брать срок и оплату из DOAJ, а выпуски дособирает следующий запуск.
"""

import argparse
import hashlib
import sys
import time
from dataclasses import replace
from datetime import date
from functools import partial

import requests

from journals.pace import Pace, PaceStore, parse_doaj, parse_works
from journals.vak import VakList

DOAJ = "https://doaj.org/api/search/journals/"
WORKS = "https://api.openalex.org/works"
# DOAJ просит не чаще двух запросов в секунду.
PAUSE = 0.55


class Limited(Exception):
    """Сервис ответил 429: бюджет запросов на сегодня исчерпан."""


def get(session: requests.Session, url: str, **params) -> dict | None:
    try:
        response = session.get(url, params=params, timeout=30)
    except requests.RequestException:
        return None
    if response.status_code == 429:
        raise Limited(url)
    return response.json() if response.status_code == 200 else None


def collect(fetch, issns: tuple[str, ...], year: int, previous: Pace | None = None,
            openalex: bool = True) -> Pace | None:
    """Данные журнала; None — сбой сети, журнал останется в очереди."""
    if previous is None:
        doaj = fetch(DOAJ + " OR ".join(f"issn:{i}" for i in issns))
        if doaj is None:
            return None
        previous = Pace(**parse_doaj(doaj), year=year)
    if not openalex:
        return previous
    try:
        works = fetch(WORKS, filter=f"primary_location.source.issn:{'|'.join(issns)},publication_year:{year}",
                      **{"per-page": 200, "select": "biblio"})
    except Limited:
        return previous
    if works is None:
        return previous
    count, issues = parse_works(works)
    return replace(previous, issues=issues, works=count or None, year=year, counted=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--limit", type=int, default=4000, help="сколько журналов за этот запуск")
    args = parser.parse_args()

    store = PaceStore()
    saved = store.all()
    journals = {r.issns[0]: r.issns for r in VakList().index.records if r.issns and r.active()}
    todo = {i for i in journals if i not in saved or not saved[i].counted}
    # Порядок по хешу ISSN: любая собранная часть — случайная выборка, а не начало алфавита.
    pending = sorted(todo, key=lambda i: hashlib.sha1(i.encode()).hexdigest())
    if not pending:
        print("Все журналы уже собраны.")
        return 0
    session = requests.Session()
    session.headers["User-Agent"] = "journal-service/1.0 (student project)"
    fetch = partial(get, session)
    year = date.today().year - 1  # последний полный год
    openalex = True
    batch = pending[: args.limit]
    for number, issn in enumerate(batch, 1):
        previous = saved.get(issn)
        if previous and not openalex:
            continue  # из DOAJ уже есть, а выпуски сегодня не дособрать
        try:
            found = collect(fetch, journals[issn], year, previous, openalex)
        except Limited:
            print("\nDOAJ просит подождать (429). Продолжите позже той же командой.")
            break
        if found and openalex and not found.counted:
            # Ответ без выпусков при живом OpenAlex — проверяем, не кончился ли бюджет.
            openalex = _openalex_alive(fetch)
        if found:
            store.put(issn, found)
        print(f"\r{number} из {len(batch)}", end="", flush=True)
        time.sleep(PAUSE)
    done = store.all()
    print(f"\nСобрано журналов: {len(done)} из {len(journals)}, с выпусками из OpenAlex: "
          f"{sum(p.counted for p in done.values())}."
          + ("" if openalex else " Бюджет OpenAlex на сегодня исчерпан — выпуски дособерёт следующий запуск."))
    return 0


def _openalex_alive(fetch) -> bool:
    try:
        fetch(WORKS, **{"per-page": 1, "select": "id"})
        return True
    except Limited:
        return False


if __name__ == "__main__":
    sys.exit(main())
