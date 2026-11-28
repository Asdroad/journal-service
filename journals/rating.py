"""Сводный рейтинг журналов специальности: уровень Белого списка, квартиль и видимость в OpenAlex.

Баллы намеренно простые и видны пользователю целиком: это подсказка для выбора, а не
официальная метрика. Считается только по сохранённым ответам РЦНИ, без запросов к сайту.
«Нет данных» не превращается в ноль: такой журнал помечен как неполный.
"""

from dataclasses import dataclass

from .vak import VakHit
from .whitelist import Card

LEVEL_POINTS = {1: 4, 2: 3, 3: 2, 4: 1}
QUARTILE_POINTS = {"Q1": 3, "Q2": 2, "Q3": 1, "Q4": 0}
# Тридцать — столько свежих статей собирает enrich_openalex; от десяти журнал явно индексируется.
VISIBLE_ARTICLES = 10
MAX_SCORE = max(LEVEL_POINTS.values()) + max(QUARTILE_POINTS.values()) + 1


@dataclass(frozen=True)
class Part:
    name: str
    text: str
    points: float | None  # None — данных нет


@dataclass(frozen=True)
class Rated:
    hit: VakHit
    parts: tuple[Part, ...]
    place: int = 0

    @property
    def score(self) -> float:
        return sum(p.points or 0 for p in self.parts)

    @property
    def complete(self) -> bool:
        return all(p.points is not None for p in self.parts)


def _level(cache, issns):
    for issn in issns:
        found = cache.cached_level(issn)
        if found != "unknown":
            return found
    return "unknown"


def _level_part(level) -> Part:
    if level == "unknown":
        return Part("Белый список", "нет сохранённого ответа РЦНИ", None)
    if level is None:
        return Part("Белый список", "нет в Белом списке", 0)
    if level.excluded:
        return Part("Белый список", f"исключён {level.excluded}", 0)
    if not level.level:
        return Part("Белый список", "в списке без уровня", 0)
    return Part("Белый список", f"уровень {level.level} ({level.year})", LEVEL_POINTS.get(level.level, 0))


def _quartile_part(cache, level) -> Part:
    if level == "unknown":
        return Part("Квартиль", "нет данных", None)
    if level is None:
        return Part("Квартиль", "квартиля нет", 0)
    quartiles = cache.cached_quartiles(level.id)
    if quartiles is None:
        return Part("Квартиль", "карточка РЦНИ не сохранена", None)
    best = sorted(Card(level.id, "", [], quartiles=quartiles).best_quartiles, key=lambda q: q.value)
    if not best:
        return Part("Квартиль", "квартиля нет", 0)
    q = best[0]
    return Part("Квартиль", f"{q.value} {q.source} {q.year}", QUARTILE_POINTS.get(q.value, 0))


def _openalex_part(articles: dict[str, list[str]], issns) -> Part:
    known = [issn for issn in issns if issn in articles]
    if not known:
        return Part("OpenAlex", "статьи не собраны", None)
    count = max(len(articles[i]) for i in known)
    if count >= VISIBLE_ARTICLES:
        return Part("OpenAlex", f"{count}+ свежих статей", 1)
    return Part("OpenAlex", f"статей: {count}", 0)


def rate(hits: list[VakHit], cache, articles: dict[str, list[str]]) -> list[Rated]:
    rated = []
    for hit in hits:
        level = _level(cache, hit.issns)
        parts = (_level_part(level), _quartile_part(cache, level), _openalex_part(articles, hit.issns))
        rated.append(Rated(hit, parts))
    rated.sort(key=lambda r: (-r.score, not r.complete, r.hit.title.casefold()))
    # Одинаковый балл — одно место: 1, 2, 2, 4.
    placed, previous = [], None
    for number, r in enumerate(rated, 1):
        place = placed[-1].place if previous == r.score else number
        placed.append(Rated(r.hit, r.parts, place))
        previous = r.score
    return placed
