"""Клиент Белого списка РЦНИ (journalrank.rcsi.science).

Поиск и карточка читаются из HTML: открытый API умеет искать только по ISSN и не отдаёт
квартили. Из API берутся уровень и отметка об исключении — там они однозначны.
"""

import json
import re
import sqlite3
import threading
import time
import weakref
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .text import normalize_title

BASE_URL = "https://journalrank.rcsi.science"
ISSN_RE = re.compile(r"\b(\d{4})[-–—]?(\d{3}[\dXxХх])\b")
CACHE_TTL = 6 * 3600
# Без сортировки сайт отдаёт первые 25 строк вперемешку, и последний год теряется.
QUARTILE_PARAMS = {"sort": "Year", "order": "Desc", "pagesize": "100"}
PAUSE_AFTER_FAILURE = 15  # секунд; иначе десять журналов ждали бы все повторы по очереди


DEFAULT_CACHE = Path(__file__).resolve().parent.parent / "data" / "whitelist_cache.sqlite"


@dataclass(frozen=True)
class Page:
    """Ответ сайта; saved_on — дата, если это сохранённая копия, а сайт не ответил."""

    status_code: int
    text: str
    saved_on: str | None = None

    def json(self):
        return json.loads(self.text)


class SourceUnavailable(Exception):
    """Сайт Белого списка не ответил. Это не то же самое, что «журнала нет в списке»."""


@dataclass(frozen=True)
class SearchHit:
    id: int
    title: str
    issns: tuple[str, ...]
    publisher: str


@dataclass(frozen=True)
class SearchResult:
    hits: tuple[SearchHit, ...]
    total: int
    saved_on: str | None = None


@dataclass(frozen=True)
class Quartile:
    source: str
    category: str
    year: int
    value: str


@dataclass(frozen=True)
class Level:
    id: int
    level: int | None
    year: int | None
    excluded: str | None


@dataclass
class Card:
    id: int
    title: str
    issns: list[str]
    level: int | None = None
    level_year: int | None = None
    included: str | None = None
    excluded: str | None = None
    notice: str | None = None
    languages: str | None = None
    countries: str | None = None
    indexes: list[str] = field(default_factory=list)
    quartiles: list[Quartile] = field(default_factory=list)
    saved_on: str | None = None  # сайт не ответил: показана копия от этой даты
    levels: dict[int, int] = field(default_factory=dict)  # уровень по годам утверждения списка
    list_years: tuple[int, ...] = ()  # все годы, за которые API отвечал, в том числе без уровня

    @property
    def url(self) -> str:
        return f"{BASE_URL}/ru/record-sources/details/{self.id}/"

    @property
    def in_list(self) -> bool:
        return self.included is not None and self.excluded is None

    @property
    def in_vak(self) -> bool:
        return "Перечень ВАК" in self.indexes

    @property
    def latest_quartiles(self) -> list[Quartile]:
        """Квартили за последний год, отдельно по каждой базе."""
        latest = {}
        for q in self.quartiles:
            latest[q.source] = max(q.year, latest.get(q.source, 0))
        return sorted(
            (q for q in self.quartiles if q.year == latest[q.source]),
            key=lambda q: (q.source, q.value, q.category),
        )

    @property
    def best_quartiles(self) -> list[Quartile]:
        """Лучший квартиль каждой базы за последний год: у журнала их столько, сколько
        предметных областей, а в отчётах обычно указывают наибольший."""
        best = {}
        for q in self.latest_quartiles:
            best.setdefault(q.source, q)
        return list(best.values())


def normalize_issn(text: str) -> str | None:
    """ISSN, если запрос — это он и есть (возможно, со словом ISSN); иначе None."""
    cleaned = re.sub(r"(?i)\be?-?issn\b:?", "", text).strip()
    match = ISSN_RE.fullmatch(cleaned)
    if not match:
        return None
    # Кириллическая Х в ISSN — частый результат копирования из русских PDF.
    return f"{match[1]}-{match[2].upper().replace('Х', 'X')}"


def swap_ampersand(text: str) -> str:
    if "&" in text:
        return " ".join(text.replace("&", " and ").split())
    return re.sub(r"(?i)\band\b", "&", text)


def _text(node) -> str:
    return " ".join(node.get_text(" ", strip=True).split())


def _page_issns(root) -> list[str]:
    seen = {}
    for code in root.select(".standard-codes a"):
        seen.setdefault(_text(code), None)
    return list(seen)


def parse_search(html: str) -> SearchResult:
    soup = BeautifulSoup(html, "html.parser")
    hits = []
    for item in soup.select(".site-list-group .list-group-item"):
        link = item.select_one("a[href*='/details/']")
        if link is None:
            continue
        publisher = item.select_one("small.cursor-tip")
        hits.append(
            SearchHit(
                id=int(re.search(r"/details/(\d+)/", link["href"])[1]),
                title=_text(link),
                issns=tuple(_page_issns(item)),
                publisher=_text(publisher).rstrip(".") if publisher else "",
            )
        )
    info = soup.select_one(".page-info")
    total = re.search(r"из\s+(\d+)", _text(info)) if info else None
    if total is None and not hits:
        # Без этой проверки сменившаяся вёрстка выглядела бы как «журнала нет в списке».
        raise SourceUnavailable("сайт Белого списка вернул незнакомую страницу")
    return SearchResult(tuple(hits), int(total[1]) if total else len(hits))


def parse_card(journal_id: int, html: str) -> Card:
    soup = BeautifulSoup(html, "html.parser")
    heading = soup.select_one(".site-pagetitle h4")
    if heading is None:
        raise SourceUnavailable("сайт Белого списка вернул незнакомую карточку")

    fields = {}
    for label in soup.select(".details-label"):
        data = label.find_previous_sibling(class_="details-data")
        if data is not None:
            items = [_text(li) for li in data.select("li")]
            value = ", ".join(items) or _text(data)
            fields[_text(label)] = None if value in ("", "-") else value

    card = Card(
        id=journal_id,
        title=_text(heading),
        issns=_page_issns(soup.select_one(".header-tags") or soup),
        included=fields.get("Дата включения"),
        excluded=fields.get("Дата исключения"),
        languages=fields.get("Язык"),
        countries=fields.get("Страна"),
        indexes=[_text(b) for b in soup.select(".header-tags .badge")],
    )
    level = soup.select_one(".rs-level")
    if level is not None:
        value = level.select_one(".rs-level-value")
        year = re.search(r"\d{4}", level.get("title", ""))
        card.level = int(_text(value)) if value and _text(value).isdigit() else None
        card.level_year = int(year[0]) if year else None
    return card


def parse_quartiles(html: str) -> list[Quartile]:
    rows = []
    # Меню и подвал страницы втрое больше таблицы: без них разбор тысяч страниц заметно быстрее.
    html = html[max(html.find("<table"), 0):html.rfind("</table>") + len("</table>")] if "</table>" in html else html
    for tr in BeautifulSoup(html, "html.parser").select("table.list tbody tr"):
        cells = [_text(td) for td in tr.select("td")]
        if len(cells) == 4 and cells[2].isdigit():
            rows.append(Quartile(cells[0], cells[1], int(cells[2]), cells[3]))
    return rows


def apply_level(card: Card, data: dict) -> None:
    """Дополнить карточку ответом API: последний утверждённый уровень и отметки."""
    years = {int(m[1]): value for key, value in data.items() if (m := re.fullmatch(r"level_(\d{4})", key))}
    card.list_years = tuple(sorted(years))
    levels = {year: value for year, value in years.items() if value is not None}
    if levels:
        card.level_year = max(levels)
        card.level = levels[card.level_year]
        card.levels = levels
    card.notice = data.get("notice")
    if data.get("dateAccepted") and card.included is None:
        year, month, day = data["dateAccepted"][:10].split("-")
        card.included = f"{day}.{month}.{year}"
    if data.get("dateDiscontinued"):
        year, month, day = data["dateDiscontinued"][:10].split("-")
        card.excluded = f"{day}.{month}.{year}"


class DiskCache:
    """Ответы РЦНИ на диске: переживают перезапуск и выручают, когда сайт лежит."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        # Без явного закрытия Python 3.13+ предупреждает о каждом брошенном соединении.
        weakref.finalize(self, self._db.close)
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS page (key TEXT PRIMARY KEY, saved REAL, status INTEGER, text TEXT)")

    def get(self, key: str) -> tuple[float, Page] | None:
        with self._lock:
            row = self._db.execute("SELECT saved, status, text FROM page WHERE key = ?", (key,)).fetchone()
        return (row[0], Page(row[1], row[2])) if row else None

    def put(self, key: str, page: Page) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO page VALUES (?, ?, ?, ?)",
                             (key, time.time(), page.status_code, page.text))


class WhitelistClient:
    def __init__(self, session: requests.Session | None = None, cache_path: Path | None = None):
        self._session = session or self._make_session()
        self._cache: dict[str, tuple[float, Page]] = {}
        self._disk = DiskCache(cache_path) if cache_path else None
        self._down_until = 0.0
        self._parsed: dict[int, tuple[int, list[Quartile] | None]] = {}

    @staticmethod
    def _make_session() -> requests.Session:
        session = requests.Session()
        # Сайт время от времени не отвечает на первое соединение.
        retry = Retry(total=1, backoff_factor=0.5, status_forcelist=(502, 503, 504))
        session.mount("https://", HTTPAdapter(max_retries=retry))
        session.headers["User-Agent"] = "journal-service/1.0 (student project)"
        return session

    def _get(self, path: str, params: dict | None = None, missing=(404,)) -> Page:
        key = f"{path}?{sorted((params or {}).items())}"
        cached = self._cache.get(key)
        if cached and time.monotonic() - cached[0] < CACHE_TTL:
            return cached[1]
        saved = self._disk.get(key) if self._disk else None
        if saved and time.time() - saved[0] < CACHE_TTL:
            self._cache[key] = (time.monotonic() - (time.time() - saved[0]), saved[1])
            return saved[1]
        try:
            if time.monotonic() < self._down_until:
                raise SourceUnavailable("сайт Белого списка не отвечает")
            page = self._fetch(path, params, missing)
        except SourceUnavailable:
            if saved:
                return replace(saved[1], saved_on=datetime.fromtimestamp(saved[0]).strftime("%d.%m.%Y"))
            raise
        self._cache[key] = (time.monotonic(), page)
        if self._disk:
            self._disk.put(key, page)
        return page

    def _fetch(self, path: str, params: dict | None, missing) -> Page:
        try:
            response = self._session.get(BASE_URL + path, params=params, timeout=(8, 20))
        except requests.RequestException as error:
            self._down_until = time.monotonic() + PAUSE_AFTER_FAILURE
            raise SourceUnavailable("сайт Белого списка не отвечает") from error
        if response.status_code >= 400 and response.status_code not in missing:
            raise SourceUnavailable(f"сайт Белого списка ответил {response.status_code}")
        return Page(response.status_code, response.text)

    def search(self, query: str) -> SearchResult:
        query = normalize_issn(query) or " ".join(query.split())
        result = self._search_once(query)
        if not result.hits:
            # Поиск сайта буквальный, а «&» и «and» в названиях ВАК и РЦНИ пишут вперемешку.
            variant = swap_ampersand(query)
            if variant != query:
                result = self._search_once(variant)
        return result

    def _search_once(self, query: str) -> SearchResult:
        # disc=true: исключённый журнал надо назвать исключённым, а не «не найден».
        response = self._get(
            "/ru/record-sources/", {"s": query, "disc": "true", "pagesize": "25"}
        )
        return replace(parse_search(response.text), saved_on=response.saved_on)

    def card(self, journal_id: int) -> Card | None:
        with ThreadPoolExecutor(max_workers=2) as pool:
            details = pool.submit(self._get, f"/ru/record-sources/details/{journal_id}/")
            quartiles = pool.submit(self._get, f"/ru/record-sources/quartiles/{journal_id}/", QUARTILE_PARAMS)
            response = details.result()
            if response.status_code == 404:
                return None
            card = parse_card(journal_id, response.text)
            pages = [response, quartiles.result()]
            card.quartiles = parse_quartiles(pages[1].text)
        if card.issns:
            level = self._get(f"/api/record-sources/{card.issns[0]}/level")
            pages.append(level)
            # Один ISSN может вернуть другую запись, например прежнюю версию журнала.
            if level.status_code == 200 and level.json().get("id") == journal_id:
                apply_level(card, level.json())
        # Если хоть часть карточки — копия, честно показывается самая старая дата.
        dates = [p.saved_on for p in pages if p.saved_on]
        card.saved_on = min(dates, key=lambda d: d[6:] + d[3:5] + d[:2]) if dates else None
        return card

    def level(self, issn: str) -> Level | None:
        """Уровень по ISSN одним запросом к API; None — журнала в Белом списке нет."""
        response = self._get(f"/api/record-sources/{issn}/level", missing=(400, 404))
        if response.status_code != 200:
            return None
        try:
            data = response.json()
        except ValueError as error:
            raise SourceUnavailable("API Белого списка вернул не JSON") from error
        card = Card(data["id"], "", [])
        apply_level(card, data)
        return Level(card.id, card.level, card.level_year, card.excluded)

    def _cached(self, path: str, params: dict | None = None) -> Page | None:
        """Сохранённый ответ любой давности, без сети."""
        key = f"{path}?{sorted((params or {}).items())}"
        page = (self._cache.get(key) or (None, None))[1]
        if page is None and self._disk:
            saved = self._disk.get(key)
            page = saved[1] if saved else None
        return page

    def level_card(self, issns: list[str]) -> Card | None:
        """Карточка только из API уровней: даты, уровни по годам, исключение — без квартилей.
        Хватает, чтобы ответить «был ли в списке тогда», и стоит один запрос вместо четырёх."""
        for issn in issns:
            response = self._get(f"/api/record-sources/{issn}/level", missing=(400, 404))
            if response.status_code != 200:
                continue
            data = response.json()
            title = data.get("title") or [""]
            card = Card(data["id"], title[0] if isinstance(title, list) else title, list(data.get("issn") or [issn]))
            apply_level(card, data)
            return card
        return None

    def cached_quartiles(self, journal_id: int) -> list[Quartile] | None:
        """Квартили из сохранённой карточки; None — карточку ещё не открывали."""
        page = self._cached(f"/ru/record-sources/quartiles/{journal_id}/", QUARTILE_PARAMS)
        if not page or page.status_code != 200:
            return None
        # Обратный поиск спрашивает квартили всего перечня разом: разбираем страницу один раз,
        # а по хэшу замечаем, что ответ с тех пор обновился.
        mark = hash(page.text)
        parsed = self._parsed.get(journal_id)
        if parsed is None or parsed[0] != mark:
            parsed = self._parsed[journal_id] = (mark, parse_quartiles(page.text))
        return parsed[1]

    def quartiles(self, journal_id: int) -> list[Quartile] | None:
        """Квартили журнала одной страницей, без остальной карточки: для сбора по всему перечню.
        None — такой карточки на сайте нет."""
        page = self._get(f"/ru/record-sources/quartiles/{journal_id}/", QUARTILE_PARAMS)
        return parse_quartiles(page.text) if page.status_code == 200 else None

    def cached_level(self, issn: str):
        """Уровень из сохранённого ответа, без сети: Level, None (нет в списке) или "unknown"."""
        page = self._cached(f"/api/record-sources/{issn}/level")
        if page is None:
            return "unknown"
        if page.status_code != 200:
            return None
        card = Card(0, "", [])
        apply_level(card, page.json())
        return Level(page.json().get("id", 0), card.level, card.level_year, card.excluded)

    def levels(self, issns: list[str]) -> dict[str, Level | None]:
        """Уровни нескольких журналов. Не ответившие в словарь не попадают: «не узнали» —
        это не «нет в списке»."""
        def one(issn):
            try:
                return issn, self.level(issn), True
            except SourceUnavailable:
                return issn, None, False

        with ThreadPoolExecutor(max_workers=4) as pool:
            return {issn: level for issn, level, ok in pool.map(one, issns) if ok}

    def lookup(self, query: str) -> tuple[Card | None, SearchResult]:
        """Карточка, если запрос однозначен, и выдача поиска — если выбирать человеку."""
        result = self.search(query)
        hit = self._pick(query, result)
        return (self.card(hit.id) if hit else None), result

    @staticmethod
    def _pick(query: str, result: SearchResult) -> SearchHit | None:
        # Единственный результат ещё не ответ: по «вестник гум» найдётся один журнал,
        # но пользователь мог искать другой. Поэтому требуется точное совпадение.
        issn = normalize_issn(query)
        if issn:
            exact = [h for h in result.hits if issn in h.issns]
        else:
            exact = [h for h in result.hits if normalize_title(h.title) == normalize_title(query)]
        return exact[0] if len(exact) == 1 else None
