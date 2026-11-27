"""Клиент Белого списка РЦНИ (journalrank.rcsi.science).

Поиск и карточка читаются из HTML: открытый API умеет искать только по ISSN и не отдаёт
квартили. Из API берутся уровень и отметка об исключении — там они однозначны.
"""

import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .text import normalize_title

BASE_URL = "https://journalrank.rcsi.science"
ISSN_RE = re.compile(r"\b(\d{4})[-–—]?(\d{3}[\dXxХх])\b")
CACHE_TTL = 6 * 3600
PAUSE_AFTER_FAILURE = 15  # секунд; иначе десять журналов ждали бы все повторы по очереди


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
    for tr in BeautifulSoup(html, "html.parser").select("table.list tbody tr"):
        cells = [_text(td) for td in tr.select("td")]
        if len(cells) == 4 and cells[2].isdigit():
            rows.append(Quartile(cells[0], cells[1], int(cells[2]), cells[3]))
    return rows


def apply_level(card: Card, data: dict) -> None:
    """Дополнить карточку ответом API: последний утверждённый уровень и отметки."""
    levels = {
        int(m[1]): value
        for key, value in data.items()
        if (m := re.fullmatch(r"level_(\d{4})", key)) and value is not None
    }
    if levels:
        card.level_year = max(levels)
        card.level = levels[card.level_year]
    card.notice = data.get("notice")
    if data.get("dateDiscontinued"):
        year, month, day = data["dateDiscontinued"][:10].split("-")
        card.excluded = f"{day}.{month}.{year}"


class WhitelistClient:
    def __init__(self, session: requests.Session | None = None):
        self._session = session or self._make_session()
        self._cache: dict[str, tuple[float, requests.Response]] = {}
        self._down_until = 0.0

    @staticmethod
    def _make_session() -> requests.Session:
        session = requests.Session()
        # Сайт время от времени не отвечает на первое соединение.
        retry = Retry(total=1, backoff_factor=0.5, status_forcelist=(502, 503, 504))
        session.mount("https://", HTTPAdapter(max_retries=retry))
        session.headers["User-Agent"] = "journal-service/1.0 (student project)"
        return session

    def _get(self, path: str, params: dict | None = None, missing=(404,)) -> requests.Response:
        key = f"{path}?{sorted((params or {}).items())}"
        cached = self._cache.get(key)
        if cached and time.monotonic() - cached[0] < CACHE_TTL:
            return cached[1]
        if time.monotonic() < self._down_until:
            raise SourceUnavailable("сайт Белого списка не отвечает")
        try:
            response = self._session.get(BASE_URL + path, params=params, timeout=(8, 20))
        except requests.RequestException as error:
            self._down_until = time.monotonic() + PAUSE_AFTER_FAILURE
            raise SourceUnavailable("сайт Белого списка не отвечает") from error
        if response.status_code >= 400 and response.status_code not in missing:
            raise SourceUnavailable(f"сайт Белого списка ответил {response.status_code}")
        self._cache[key] = (time.monotonic(), response)
        return response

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
        return parse_search(response.text)

    def card(self, journal_id: int) -> Card | None:
        with ThreadPoolExecutor(max_workers=2) as pool:
            details = pool.submit(self._get, f"/ru/record-sources/details/{journal_id}/")
            # Без сортировки сайт отдаёт первые 25 строк вперемешку, и последний год теряется.
            quartiles = pool.submit(
                self._get,
                f"/ru/record-sources/quartiles/{journal_id}/",
                {"sort": "Year", "order": "Desc", "pagesize": "100"},
            )
            response = details.result()
            if response.status_code == 404:
                return None
            card = parse_card(journal_id, response.text)
            card.quartiles = parse_quartiles(quartiles.result().text)
        if card.issns:
            level = self._get(f"/api/record-sources/{card.issns[0]}/level")
            # Один ISSN может вернуть другую запись, например прежнюю версию журнала.
            if level.status_code == 200 and level.json().get("id") == journal_id:
                apply_level(card, level.json())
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
