"""Названия свежих статей журналов из OpenAlex — словарь для подбора журнала.

    python enrich_openalex.py --limit 900

В OpenAlex уходят только ISSN журналов из перечня, тексты пользователей — никогда.
Без ключа OpenAlex даёт около 1000 запросов в день на адрес, поэтому сбор идёт частями
и продолжается с того места, где остановился. С ключом (OPENALEX_KEY в .env) — быстрее.
"""

import argparse
import hashlib
import os
import sys
import time

import requests
from dotenv import load_dotenv

from journals.openalex import TITLES_PER_JOURNAL, OpenAlexStore
from journals.vak import VakList

API = "https://api.openalex.org/works"


def fetch(session: requests.Session, issn: str, key: str | None) -> list[str] | None:
    params = {"filter": f"primary_location.source.issn:{issn}", "per-page": TITLES_PER_JOURNAL,
              "select": "title", "sort": "publication_year:desc"}
    if key:
        params["api_key"] = key
    try:
        response = session.get(API, params=params, timeout=30)
    except requests.RequestException:
        return None
    if response.status_code == 429:
        raise SystemExit("\nOpenAlex: дневной лимит исчерпан. Продолжите завтра той же командой.")
    if response.status_code != 200:
        return None
    return [w["title"] for w in response.json().get("results", []) if w.get("title")]


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--limit", type=int, default=900, help="сколько журналов за этот запуск")
    args = parser.parse_args()

    store = OpenAlexStore()
    index = VakList().index
    # Порядок по хешу ISSN: любая часть собранного — случайная выборка, а не первые буквы алфавита.
    pending = sorted({r.issns[0] for r in index.records if r.issns and r.active()} - store.done(),
                     key=lambda i: hashlib.sha1(i.encode()).hexdigest())
    if not pending:
        print("Все журналы уже собраны.")
        return 0
    session = requests.Session()
    session.headers["User-Agent"] = "journal-service/1.0 (student project)"
    key = os.getenv("OPENALEX_KEY")
    batch = pending[: args.limit]
    found = 0
    for number, issn in enumerate(batch, 1):
        titles = fetch(session, issn, key)
        if titles is not None:
            store.put(issn, titles)
            found += bool(titles)
        print(f"\r{number} из {len(batch)}", end="", flush=True)
        time.sleep(0.1)
    print(f"\nСобрано журналов: {len(store.done())} из {len(pending) + len(store.done()) - len(batch)}"
          f"; в этом запуске со статьями: {found} из {len(batch)}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
