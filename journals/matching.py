"""Подбор журналов по аннотации статьи — локально, без отправки текста наружу.

Содержания статей у нас нет, только названия журналов и специальностей. Поэтому сначала
определяется специальность: её словарь — собственное название и названия журналов, которые
по ней принимают. Затем журналы ранжируются по близости специальностей и названия.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass, field

from .sciences import split_science
from .synonyms import expand
from .vak import SpecialtyInfo, VakIndex, VakRecord

MIN_WORDS = 4
TOP = 20
STEM = 6
# Вес уровня Белого списка: сдвигает порядок, но не перебивает тему.
LEVEL_WEIGHT = {1: 1.3, 2: 1.2, 3: 1.1, 4: 1.0}
NO_LEVEL_WEIGHT = 0.85

# Слова, которые есть в любой аннотации и в названии любого «Вестника».
_STOP = set(
    """это как для что или при над под без его она они был была были быть есть также более менее
    может могут которые который которая которого которых между после перед через если чтобы только
    уже еще всех весь всего этот эта эти этой этого так где когда чем том них
    данный данная данной данные данных
    статья статье статьи работа работе работы автор авторы авторами цель цели задача задачи
    результат результаты результатов вывод выводы рассмотрен рассмотрены рассматривается
    рассматриваются предложен предложена предложены предлагается показано показана проведен
    проведена проведено описан описана описаны получены получен основе основа
    метод методы методов методика подход подхода подходы анализ анализа исследование исследования
    исследований использование использования использован использованием применение применения
    актуальность новизна новый новая новые современный современные современных различных различные
    проблема проблемы вопрос вопросы особенности развитие развития система системы систем
    наука науки наук вестник журнал известия труды университет университета государственный
    государственного государственной научный научного российский российского российской
    the and for with from that this are was were has have which paper article study results method
    methods approach based using used new journal research proposed analysis""".split()
)
_ENDINGS = re.compile(
    r"(?:ического|ическому|ическими|ической|ическую|ический|ическая|ическое|ические|ических|"
    r"овского|ового|овому|овыми|овой|овая|овое|овые|овых|овую|"
    r"ного|ному|ными|ной|ная|ное|ные|ных|ную|ный|ным|ном|"
    r"иями|ями|ами|иям|иях|ием|ией|ого|ему|ому|ыми|ими|икой|ика|ики|ике|ику|"
    r"ия|ие|ии|ию|ий|ый|ой|ая|яя|ое|ее|ые|ых|их|ую|юю|ам|ям|ах|ях|ов|ев|ей|ом|ем|"
    r"а|я|о|е|ы|и|у|ю|ь|й|s|es|ing)$"
)


# Слова с общим началом, но про разное: без этого статьи об искусственном интеллекте уходили
# в «Искусствоведение», а о минеральных удобрениях — в «Минералогию».
_APART = ("искусственн", "минеральн")


def stem(word: str) -> str:
    """Грубая основа: склонения и родственные слова должны сойтись, точность тут не нужна."""
    for prefix in _APART:
        if word.startswith(prefix):
            return prefix
    if len(word) > 4:
        cut = _ENDINGS.sub("", word)
        word = cut if len(cut) >= 3 else word
    return word[:STEM]


_STOP_STEMS = {stem(w) for w in _STOP}


def terms(text: str) -> list[str]:
    words = re.findall(r"[a-zа-я]{3,}", text.lower().replace("ё", "е"))
    stems = (stem(w) for w in words if w not in _STOP)
    return [s for s in stems if s not in _STOP_STEMS]


@dataclass
class SpecialtyMatch:
    info: SpecialtyInfo
    score: float


@dataclass
class JournalMatch:
    record: VakRecord
    score: float
    codes: list[str] = field(default_factory=list)  # подошедшие специальности
    words: list[str] = field(default_factory=list)  # общие основы с названием журнала
    reasons: list[str] = field(default_factory=list)  # слова текста, которые сработали сильнее всего


@dataclass
class MatchResult:
    specialties: list[SpecialtyMatch]
    journals: list[JournalMatch]
    known: int  # сколько слов аннотации вообще есть в словаре
    total: int
    synonyms: list[str] = field(default_factory=list)  # сработавшие ключи словаря синонимов


def level_weight(record: VakRecord, levels: dict) -> float:
    """Множитель по Белому списку; если он не ответил, порядок по теме не меняется."""
    known = next((i for i in record.issns if i in levels), None)
    if known is None:
        return 1.0
    level = levels[known]
    if level is None or level.excluded:
        return NO_LEVEL_WEIGHT
    return LEVEL_WEIGHT.get(level.level, 1.0)


class Matcher:
    NAME_WEIGHT = 3.0
    # Вес одной статьи из OpenAlex против названия журнала. Подобран на 200 журналах и проверен
    # на 300 других: по названию настоящей статьи верная специальность в пятёрке у 65% вместо 40%.
    ARTICLE_WEIGHT = 0.15

    def __init__(self, index: VakIndex, exclude: int | None = None,
                 articles: dict[str, list[str]] | None = None):
        self._index = index
        self._infos = {i.code: i for i in index.directory()}
        self._active, self._titles = {}, {}
        docs = {
            code: Counter({t: self.NAME_WEIGHT for t in set(terms(info.name))})
            for code, info in self._infos.items()
        }
        for record in index.records:
            codes = list(dict.fromkeys(s.code for s in record.active()))
            if not codes:
                continue
            self._active[record.id] = codes
            self._titles[record.id] = set(terms(record.title))
            if record.id == exclude:
                continue
            # Многопрофильный «Вестник» мало говорит о каждой своей специальности.
            share = 1 / math.sqrt(len(codes))
            texts = [Counter(terms(t)) for i in record.issns for t in (articles or {}).get(i, [])]
            for code in codes:
                for term in self._titles[record.id]:
                    docs[code][term] += share
                for text in texts:
                    for term in text:
                        docs[code][term] += self.ARTICLE_WEIGHT * share
        self._specialty_idf = self._idf(docs.values())
        self._title_idf = self._idf(self._titles.values())
        self._mean_idf = sum(self._title_idf.values()) / max(1, len(self._title_idf))
        self._vectors = {c: self._vector(doc, self._specialty_idf) for c, doc in docs.items()}

    @staticmethod
    def _idf(docs) -> dict[str, float]:
        docs = list(docs)
        frequency = Counter(t for doc in docs for t in set(doc))
        return {t: math.log((1 + len(docs)) / (1 + n)) for t, n in frequency.items()}

    @staticmethod
    def _vector(counts, idf) -> dict[str, float]:
        raw = {t: math.log(1 + n) * idf[t] for t, n in counts.items()}
        # Корень из длины, а не длина: полная нормировка топит специальности с богатым словарём.
        norm = math.sqrt(math.sqrt(sum(v * v for v in raw.values()))) or 1
        return {t: v / norm for t, v in raw.items()}

    def specialties(self, text: str) -> list[SpecialtyMatch]:
        # Редкость слова уже учтена в словаре специальности; учтённая дважды, она отдавала
        # «минеральные удобрения» минералогии. Параметры подобраны на 300 журналах и проверены
        # на других 400: верная специальность в первой пятёрке у 72%.
        query = {t: 1 + math.log(n) for t, n in Counter(terms(expand(text)[0])).items()}
        scored = (
            SpecialtyMatch(self._infos[code], sum(w * vector.get(t, 0) for t, w in query.items()))
            for code, vector in self._vectors.items()
        )
        return sorted((m for m in scored if m.score > 0), key=lambda m: (-m.score, m.info.code))

    def match(self, text: str, codes: list[str] = (), science: str | None = None,
              limit: int = TOP) -> MatchResult:
        expanded, synonyms = expand(text)
        query = Counter(terms(expanded))
        ranked = self.specialties(text)
        # Для объяснения нужны слова, как их написал автор, а не урезанные основы.
        spelled = {}
        for word in re.findall(r"[a-zа-яё]{3,}", text.lower()):
            spelled.setdefault(stem(word.replace("ё", "е")), word)
        # Квадрат: восьмая по счёту специальность не должна весить почти как первая.
        top = {m.info.code: m.score ** 2 for m in ranked[:8]}
        best = max(top.values(), default=1)

        journals = []
        for record in self._index.records:
            own = self._active.get(record.id)
            if not own or not set(codes) <= set(own):
                continue
            if science and not any(
                science in split_science(s.name)[1]
                for s in record.active() if not codes or s.code in codes
            ):
                continue
            near = sorted((c for c in own if c in top), key=lambda c: -top[c])
            topic = sum(top[c] / best for c in near[:3]) / 3
            # Журнал, где тема — одна из двух, ближе журнала, где она одна из шестидесяти.
            focus = min(1, 2 * sum(top[c] / best for c in near) / len(own))
            title = self._titles[record.id]
            shared = title & set(query)
            # Добавка в знаменателе: однословное название не должно совпадать «на 100%».
            weight = sum(self._title_idf[t] for t in title) + self._mean_idf
            overlap = sum(self._title_idf[t] for t in shared) / weight
            score = 0.45 * topic + 0.2 * focus + 0.35 * overlap * (1 if near else 0.5)
            if score > 0:
                journals.append(JournalMatch(record, score, near[:3], sorted(shared)))
        journals.sort(key=lambda m: (-m.score, m.record.title.casefold()))
        journals = journals[:limit]
        for m in journals:
            m.reasons = self._reasons(query, m, spelled)
        known = sum(t in self._specialty_idf for t in query)
        return MatchResult(ranked[:5], journals, known, len(query), synonyms)

    def _reasons(self, query: Counter, m: JournalMatch, spelled: dict, limit: int = 5) -> list[str]:
        weight = {}
        for t in query:
            if t not in spelled:
                continue  # слово пришло из словаря синонимов, автор его не писал
            score = max((self._vectors[c].get(t, 0) for c in m.codes), default=0)
            if t in m.words:
                score += self._title_idf.get(t, 0) / 3
            if score > 0:
                weight[spelled[t]] = max(score, weight.get(spelled[t], 0))
        return sorted(weight, key=lambda w: -weight[w])[:limit]
