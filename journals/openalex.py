"""Хранилище названий статей из OpenAlex: data/openalex.sqlite."""

import json
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "openalex.sqlite"
TITLES_PER_JOURNAL = 30


class OpenAlexStore:
    def __init__(self, path: Path = DEFAULT_DB):
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS journal (issn TEXT PRIMARY KEY, fetched TEXT, titles TEXT)")

    def put(self, issn: str, titles: list[str]) -> None:
        with closing(sqlite3.connect(self._path)) as db, db:
            db.execute("INSERT OR REPLACE INTO journal VALUES (?, ?, ?)",
                       (issn, date.today().isoformat(), json.dumps(titles, ensure_ascii=False)))

    def done(self) -> set[str]:
        with closing(sqlite3.connect(self._path)) as db, db:
            return {row[0] for row in db.execute("SELECT issn FROM journal")}

    def titles(self) -> dict[str, list[str]]:
        with closing(sqlite3.connect(self._path)) as db, db:
            return {issn: json.loads(text) for issn, text in db.execute("SELECT issn, titles FROM journal")}


def load_titles(path: Path = DEFAULT_DB) -> dict[str, list[str]]:
    return OpenAlexStore(path).titles() if path.exists() else {}
