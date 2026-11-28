"""Вопрос обычным языком: «куда подать статью про защиту сетей, уровень не ниже 2, по 2.3.6».

Вопрос превращается в фильтры (тема, коды, уровень, квартиль), а ответ всегда берётся из наших
данных: подбор по перечню ВАК и сохранённые ответы РЦНИ. Разбирают вопрос правила; Claude
подключается, только если в .env явно включён ASK_WITH_CLAUDE=1 — тогда текст вопроса уходит
в Anthropic, и страница об этом пишет.
"""

import json
import os
import re
from dataclasses import dataclass, field, replace

from .matching import MIN_WORDS, JournalMatch, terms
from .vak import CODE_RE, normalize_code
from .whitelist import Card

MODEL = "claude-opus-5-5"
CANDIDATES = 80  # из скольких журналов подбора выбирать подходящие под фильтры
LIVE_LEVELS = 10  # столько неизвестных уровней можно спросить у РЦНИ за один вопрос
ORDINALS = {"перв": 1, "втор": 2, "трет": 3, "четв": 4}


@dataclass
class Query:
    topic: str
    codes: list[str] = field(default_factory=list)
    max_level: int | None = None  # «не ниже 2» → уровни 1 и 2
    max_quartile: int | None = None  # «Q2 и выше» → Q1 и Q2
    white_list_only: bool = False
    parsed_by: str = "rules"
    note: str = ""


_LEVEL = re.compile(r"(?:(?:первого|второго|третьего|четв[её]ртого)(?:\s*(?:или|и|,|-|–)\s*)?)+\s+уровн\w*"
                    r"|уров\w*[^,.;]{0,30}?[1-4](?:\s*(?:или|и|,|-|–)\s*[1-4])*", re.IGNORECASE)
_QUARTILE = re.compile(r"(?:\b[QК][1-4]\b(?:\s*(?:или|и|,|-|–)\s*[QК]?[1-4]\b)*(?:\s+и\s+выше)?)"
                       r"|квартил\w*[^,.;]{0,20}?[1-4]", re.IGNORECASE)
_WHITE = re.compile(r"(?:в\s+)?бел\w*\s+списк\w*|\bБС\b", re.IGNORECASE)
_LEFTOVER = re.compile(r"\b(?:по|и|или|журнал\w*)\s*(?=[,.;?!]|$)", re.IGNORECASE)
# Обёртка вопроса, а не тема: «куда подать статью про …», «подбери журнал для статьи о …».
_ASKING = re.compile(r"^\s*(?:(?:куда|где)\s+(?:можно\s+)?(?:подать|опубликовать|отправить)|подбери\w*|найди\w*|посоветуй\w*)"
                     r"(?:\s+(?:статью|работу|журнал\w*))?(?:\s+(?:для|под))?(?:\s+(?:статьи|работы))?"
                     r"\s+(?:про|о|об|по\s+теме)\s+", re.IGNORECASE)


def _digits(fragment: str) -> list[int]:
    found = [int(d) for d in re.findall(r"[1-4]", fragment)]
    found += [n for stem, n in ORDINALS.items() if stem in fragment.lower()]
    return found


def parse_rules(text: str) -> Query:
    rest = text
    codes = []
    for m in CODE_RE.finditer(text):
        code = normalize_code(m[0])
        if code and code not in codes:
            codes.append(code)
    rest = CODE_RE.sub(" ", rest)

    max_level = None
    if m := _LEVEL.search(rest):
        max_level = max(_digits(m[0]), default=None)
        rest = rest.replace(m[0], " ")
    max_quartile = None
    if m := _QUARTILE.search(rest):
        max_quartile = max(_digits(m[0]), default=None)
        rest = rest.replace(m[0], " ")
    white = bool(_WHITE.search(rest)) or max_level is not None
    rest = _WHITE.sub(" ", rest)

    topic = _ASKING.sub("", _LEFTOVER.sub(" ", " ".join(rest.split())))
    topic = re.sub(r"\s*[,;]\s*(?=[,;.?!]|$)", "", " ".join(topic.split())).strip(" ,;.?!")
    return Query(topic, codes, max_level, max_quartile, white)


SCHEMA = {
    "type": "object",
    "properties": {
        "topic": {"type": "string", "description": "тема статьи своими словами, без фильтров"},
        "codes": {"type": "array", "items": {"type": "string"},
                  "description": "коды специальностей ВАК вида 2.3.6, если названы"},
        "max_level": {"anyOf": [{"type": "integer"}, {"type": "null"}],
                      "description": "худший допустимый уровень Белого списка (1 — высший), иначе null"},
        "max_quartile": {"anyOf": [{"type": "integer"}, {"type": "null"}],
                         "description": "худший допустимый квартиль: 2 значит Q1 или Q2, иначе null"},
        "white_list_only": {"type": "boolean", "description": "нужны только журналы Белого списка"},
    },
    "required": ["topic", "codes", "max_level", "max_quartile", "white_list_only"],
    "additionalProperties": False,
}
SYSTEM = (
    "Ты разбираешь вопрос аспиранта о выборе научного журнала в фильтры для поиска по перечню ВАК "
    "и Белому списку РЦНИ. В topic оставь только тему статьи. Уровни Белого списка — 1, 2, 3, 4, "
    "где 1 — высший: «не ниже 2» значит max_level = 2. Квартили Q1–Q4, Q1 — лучший. "
    "Если фильтр в вопросе не назван, ставь null или пустой список. Ничего не придумывай."
)


def parse_with_claude(text: str, client, known_codes: set[str], model: str | None = None) -> Query:
    """Разбор через Claude со структурированным ответом; итог всё равно проверяется здесь."""
    response = client.beta.messages.create(
        model=model or os.getenv("ASK_MODEL") or MODEL,
        max_tokens=1024,
        system=SYSTEM,
        messages=[{"role": "user", "content": text}],
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
        # При отказе классификатора запрос сам перейдёт на запасную модель.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if response.stop_reason != "end_turn":
        raise ValueError(f"Claude не ответил: {response.stop_reason}")
    data = json.loads(next(b.text for b in response.content if b.type == "text"))
    codes = [c for c in (normalize_code(str(x)) for x in data["codes"]) if c in known_codes]

    def bounded(value):
        return value if isinstance(value, int) and 1 <= value <= 4 else None

    return Query(str(data["topic"]).strip(), list(dict.fromkeys(codes)), bounded(data["max_level"]),
                 bounded(data["max_quartile"]), bool(data["white_list_only"]), "claude")


def parse(text: str, known_codes: set[str], client=None) -> Query:
    rules = parse_rules(text)
    if os.getenv("ASK_WITH_CLAUDE") != "1":
        return rules
    try:
        import anthropic

        client = client or anthropic.Anthropic()
        return parse_with_claude(text, client, known_codes)
    except ImportError:
        return replace(rules, note="Пакет anthropic не установлен: вопрос разобран правилами.")
    except Exception as error:  # noqa: BLE001 — любая беда с API не должна ронять ответ
        name = type(error).__name__
        return replace(rules, note=f"Claude недоступен ({name}): вопрос разобран правилами.")


@dataclass
class Row:
    match: JournalMatch
    level: object  # Level, None (нет в БС) или "unknown"
    quartile: str | None = None


@dataclass
class Answer:
    query: Query
    rows: list[Row] = field(default_factory=list)
    unknown: int = 0  # не проверены: нет сохранённого ответа РЦНИ
    rejected: int = 0  # не прошли фильтры
    short: bool = False


def _level(cache, issns):
    for issn in issns:
        found = cache.cached_level(issn)
        if found != "unknown":
            return found
    return "unknown"


def _best_quartile(cache, level) -> str | None:
    if level in ("unknown", None):
        return None
    quartiles = cache.cached_quartiles(level.id) or []
    best = sorted(Card(level.id, "", [], quartiles=quartiles).best_quartiles, key=lambda q: q.value)
    return best[0].value if best else None


def answer(query: Query, index, whitelist, limit: int = 20) -> Answer:
    result = Answer(query)
    if len(set(terms(query.topic))) < MIN_WORDS:
        result.short = True
        return result
    matches = index.matcher.match(query.topic, query.codes, limit=CANDIDATES).journals
    filtered = query.max_level or query.max_quartile or query.white_list_only
    levels = {m.record.id: _level(whitelist, m.record.issns) if filtered else "unknown" for m in matches}
    if filtered:
        # Немного живых запросов к РЦНИ для лучших по теме журналов без сохранённого ответа.
        ask = [m.record.issns[0] for m in matches if levels[m.record.id] == "unknown" and m.record.issns][:LIVE_LEVELS]
        live = whitelist.levels(ask) if ask else {}
        for m in matches:
            if m.record.issns and m.record.issns[0] in live:
                levels[m.record.id] = live[m.record.issns[0]]
    for m in matches:
        level = levels[m.record.id]
        if not filtered:
            result.rows.append(Row(m, level))
            continue
        if level == "unknown":
            result.unknown += 1
            continue
        in_list = level is not None and not level.excluded
        quartile = _best_quartile(whitelist, level)
        ok = (not query.white_list_only or in_list) \
            and (not query.max_level or (in_list and level.level and level.level <= query.max_level)) \
            and (not query.max_quartile or (quartile and int(quartile[1]) <= query.max_quartile))
        if ok:
            result.rows.append(Row(m, level, quartile))
        else:
            result.rejected += 1
    result.rows = result.rows[:limit]
    return result
