"""Описание JSON API в формате OpenAPI 3 для страницы /docs.

Пишется руками, а не выводится из кода: так у каждого поля есть человеческое пояснение.
Тест test_openapi следит, чтобы ни один маршрут /api/ не остался без описания.
"""

ERROR = {"type": "object", "properties": {"error": {"type": "string"}}}


def _error(text: str) -> dict:
    return {"description": text, "content": {"application/json": {"schema": ERROR}}}


def _ok(text: str, schema: dict, example=None) -> dict:
    media = {"schema": schema}
    if example is not None:
        media["example"] = example
    return {"description": text, "content": {"application/json": media}}


def _query(name: str, text: str, example: str, required: bool = True) -> dict:
    return {"name": name, "in": "query", "required": required, "description": text,
            "schema": {"type": "string"}, "example": example}


STR = {"type": "string"}
INT = {"type": "integer"}
NSTR = {"type": "string", "nullable": True}
NINT = {"type": "integer", "nullable": True}
ISSNS = {"type": "array", "items": STR}

LEVEL = {"type": "object", "nullable": True, "description": "null — журнала нет в Белом списке",
         "properties": {"id": INT, "level": NINT, "year": NINT, "excluded": NSTR}}

PATHS: dict[str, dict] = {
    "/api/eligible": {"get": {
        "tags": ["Статья"],
        "summary": "Засчитается ли публикация: журнал, дата выхода статьи, специальность",
        "parameters": [_query("q", "Журнал: название или ISSN", "2307-8162"),
                       _query("when", "Когда вышла статья: год, месяц или день", "03.2024"),
                       _query("code", "Код специальности; без него — любая запись перечня", "1.2.2", False)],
        "responses": {
            "200": _ok("Вердикты по перечню ВАК и Белому списку", {"type": "object", "properties": {
                "journal": NSTR, "period": STR, "codes": {"type": "array", "items": STR},
                "as_of": {"type": "string", "format": "date"},
                "vak": {"type": "object", "properties": {
                    "status": {"type": "string", "enum": ["yes", "part", "other", "no", "not_listed", "unknown"]},
                    "codes_then": {"type": "array", "items": STR}, "note": STR,
                    "periods": {"type": "array", "items": {"type": "object", "properties": {
                        "code": STR, "start": NSTR, "end": NSTR}}}}},
                "white_list": {"type": "object", "properties": {
                    "status": {"type": "string", "enum": ["in", "part", "not_yet", "excluded", "not_in", "unknown"]},
                    "level": NINT, "level_year": NINT, "note": STR}}}}),
            "400": _error("Нет журнала, дата или код не распознаны"),
        }}},
    "/api/match": {"post": {
        "tags": ["Статья"],
        "summary": "Подбор журнала по аннотации",
        "description": "POST, чтобы неопубликованный текст не попадал в адрес и журналы сервера. Текст никуда "
                       "дальше сервера не уходит.",
        "requestBody": {"required": True, "content": {"application/json": {
            "schema": {"type": "object", "required": ["text"], "properties": {
                "text": {"type": "string", "description": "название и аннотация статьи"},
                "code": {"type": "string", "description": "сузить кодом специальности"}}},
            "example": {"text": "Нейросетевые методы обнаружения кибератак в промышленных сетях"}}}},
        "responses": {
            "200": _ok("Специальности и журналы", {"type": "object", "properties": {
                "specialties": {"type": "array", "items": {"type": "object", "properties": {"code": STR, "name": STR}}},
                "synonyms": {"type": "array", "items": STR}, "known": INT, "total": INT,
                "journals": {"type": "array", "items": {"type": "object", "properties": {
                    "title": STR, "issn": ISSNS, "codes": {"type": "array", "items": STR},
                    "reasons": {"type": "array", "items": STR}, "theme": {"type": "array", "items": STR}}}}}}),
            "400": _error("Слишком короткий текст или неверный код"),
        }}},
    "/api/journal": {"get": {
        "tags": ["Журнал"],
        "summary": "Паспорт журнала: Белый список, уровень, квартили и специальности ВАК",
        "description": "Название или ISSN. Если запрос неоднозначен, вместо карточки приходят кандидаты. "
                       "При недоступном сайте РЦНИ — 503, но специальности ВАК всё равно в ответе.",
        "parameters": [_query("q", "Название журнала или ISSN", "2307-8162")],
        "responses": {
            "200": _ok("Карточка или список кандидатов", {"type": "object", "properties": {
                "found": {"type": "boolean"}, "id": INT, "title": STR, "issn": ISSNS,
                "in_white_list": {"type": "boolean"}, "level": NINT, "level_year": NINT,
                "in_vak": {"type": "boolean", "description": "по данным РЦНИ"},
                "vak_specialties": {"type": "array", "items": STR, "nullable": True,
                                    "description": "действующие коды по локальному перечню ВАК"},
                "included": NSTR, "excluded": NSTR, "notice": NSTR, "url": STR,
                "saved_on": {"type": "string", "nullable": True,
                             "description": "дата сохранённой копии, если сайт РЦНИ не ответил"},
                "quartiles": {"type": "array", "items": {"type": "object", "properties": {
                    "source": STR, "category": STR, "year": INT, "value": STR}}},
                "candidates": {"type": "array", "items": {"type": "object", "properties": {
                    "id": INT, "title": STR, "issn": ISSNS}}},
            }}),
            "400": _error("Нет параметра q"),
            "503": _error("Сайт Белого списка не отвечает"),
        }}},
    "/api/ask": {"post": {
        "tags": ["Статья"],
        "summary": "Вопрос обычным языком: «куда подать статью про…, уровень не ниже 2, по 2.3.6»",
        "description": "Вопрос разбирается в фильтры (тема, коды, уровень, квартиль, Белый список), ответ собирается "
                       "из подбора по перечню ВАК и сохранённых ответов РЦНИ. Без ASK_WITH_CLAUDE=1 вопрос "
                       "разбирают правила и он никуда не уходит; с ним — Claude, и текст отправляется в Anthropic.",
        "requestBody": {"required": True, "content": {"application/json": {
            "schema": {"type": "object", "required": ["question"], "properties": {"question": STR}},
            "example": {"question": "Куда подать статью про обнаружение кибератак, уровень не ниже 2, по 2.3.6?"}}}},
        "responses": {
            "200": _ok("Как понят вопрос и подходящие журналы", {"type": "object", "properties": {
                "query": {"type": "object", "properties": {
                    "topic": STR, "codes": {"type": "array", "items": STR}, "max_level": NINT, "max_quartile": NINT,
                    "white_list_only": {"type": "boolean"}, "parsed_by": {"type": "string", "enum": ["rules", "claude"]},
                    "note": STR}},
                "short": {"type": "boolean"}, "unknown": INT, "rejected": INT,
                "journals": {"type": "array", "items": {"type": "object", "properties": {
                    "title": STR, "issn": ISSNS, "codes": {"type": "array", "items": STR},
                    "reasons": {"type": "array", "items": STR},
                    "white_list": {"type": "object", "nullable": True, "properties": {
                        "level": NINT, "year": NINT, "excluded": NSTR}},
                    "quartile": NSTR}}}}}),
            "400": _error("Нет вопроса"),
        }}},
    "/api/badges": {"get": {
        "tags": ["Журнал"],
        "summary": "Значки для расширения браузера: специальности ВАК и уровень по каждому ISSN",
        "description": "До 30 ISSN через запятую. Уровень берётся из сохранённых ответов РЦНИ, "
                       "в сеть уходят только неизвестные (до 10 за запрос).",
        "parameters": [_query("issn", "ISSN через запятую", "2307-8162,2713-1734")],
        "responses": {
            "200": _ok("Словарь ISSN → сведения", {"type": "object", "additionalProperties": {
                "type": "object", "properties": {
                    "title": NSTR, "vak": {"type": "array", "items": STR},
                    "white_list": {"type": "string", "enum": ["in", "excluded", "not_in", "unknown"]},
                    "level": NINT, "level_year": NINT, "excluded": NSTR}}}),
            "400": _error("Нет ни одного ISSN"),
        }}},
    "/api/levels": {"get": {
        "tags": ["Журнал"],
        "summary": "Уровни Белого списка для нескольких ISSN",
        "description": "До 10 ISSN через запятую. Журнал, по которому сайт не ответил, в ответ не попадает: "
                       "«не узнали» — это не «нет в списке».",
        "parameters": [_query("issn", "ISSN через запятую", "2307-8162,2713-1734")],
        "responses": {
            "200": _ok("Словарь ISSN → уровень", {"type": "object", "additionalProperties": LEVEL},
                       {"2307-8162": {"id": 31837, "level": 4, "year": 2025, "excluded": None}}),
            "400": _error("Нет ни одного ISSN"),
        }}},
    "/api/orcid": {"get": {
        "tags": ["Статья"],
        "summary": "Засчитаются ли статьи автора: все работы из профиля ORCID",
        "description": "Каждая статья проверяется на дату выхода: был ли журнал в перечне ВАК по специальности "
                       "и в Белом списке. В ORCID уходит только идентификатор.",
        "parameters": [_query("id", "ORCID автора", "0000-0002-1825-0097"),
                       _query("code", "Код специальности; без него — любая запись перечня", "1.2.2", False)],
        "responses": {
            "200": _ok("Статьи и итог", {"type": "object", "properties": {
                "orcid": STR, "codes": {"type": "array", "items": STR}, "as_of": {"type": "string", "format": "date"},
                "total": INT, "counted": INT, "partly": INT, "skipped": INT,
                "works": {"type": "array", "items": {"type": "object", "properties": {
                    "title": STR, "journal": NSTR, "issn": ISSNS, "when": STR, "doi": NSTR,
                    "vak": {"type": "string", "nullable": True,
                            "enum": ["yes", "part", "other", "no", "not_listed", "unknown", None]},
                    "vak_note": STR,
                    "white_list": {"type": "string", "nullable": True,
                                   "enum": ["in", "part", "not_yet", "excluded", "not_in", "unknown", None]},
                    "level": NINT, "note": STR}}}}}),
            "400": _error("ORCID или код не распознан"),
            "404": _error("Такого ORCID нет"),
            "503": _error("ORCID не отвечает"),
        }}},
    "/api/vak": {"get": {
        "tags": ["Перечень ВАК"],
        "summary": "Журналы перечня ВАК по коду специальности",
        "description": "Несколько кодов через «+» — журналы, где действуют все сразу. Отрасль сужает выдачу.",
        "parameters": [_query("code", "Код или коды специальностей", "1.2.2"),
                       _query("science", "Отрасль науки, например «технические»", "технические", False)],
        "responses": {
            "200": _ok("Журналы", {"type": "object", "properties": {
                "code": STR, "science": NSTR, "as_of": {"type": "string", "format": "date"}, "total": INT,
                "journals": {"type": "array", "items": {"type": "object", "properties": {
                    "title": STR, "issn": ISSNS}}}}}),
            "400": _error("Код не распознан"),
            "503": _error("Перечень ВАК не загружен"),
        }}},
    "/api/rating": {"get": {
        "tags": ["Перечень ВАК"],
        "summary": "Сводный рейтинг журналов специальности",
        "description": "Баллы за уровень Белого списка (до 4), лучший квартиль (до 3) и свежие статьи в OpenAlex (1). "
                       "Только по сохранённым ответам РЦНИ: points = null значит «данных нет», а не ноль.",
        "parameters": [_query("code", "Код или коды специальностей", "1.2.2"),
                       _query("science", "Отрасль науки", "технические", False)],
        "responses": {
            "200": _ok("Журналы по убыванию баллов", {"type": "object", "properties": {
                "code": STR, "as_of": {"type": "string", "format": "date"},
                "journals": {"type": "array", "items": {"type": "object", "properties": {
                    "place": INT, "title": STR, "issn": ISSNS, "score": {"type": "number"},
                    "complete": {"type": "boolean"},
                    "parts": {"type": "array", "items": {"type": "object", "properties": {
                        "name": STR, "text": STR, "points": {"type": "number", "nullable": True}}}}}}}}}),
            "400": _error("Код не распознан"),
        }}},
    "/api/specialties": {"get": {
        "tags": ["Перечень ВАК"],
        "summary": "Справочник специальностей: поиск по словам названия",
        "parameters": [_query("q", "Слова из названия; без параметра — весь справочник", "онкология", False)],
        "responses": {
            "200": _ok("Специальности", {"type": "array", "items": {"type": "object", "properties": {
                "code": STR, "name": STR, "journals": INT}}}),
        }}},
}


def spec(server_url: str = "/") -> dict:
    return {
        "openapi": "3.0.3",
        "info": {
            "title": "Проверка научных журналов",
            "version": "1.0",
            "description": "JSON поверх тех же данных, что веб-сервис и бот: Белый список РЦНИ и перечень ВАК. "
                           "Ключ не нужен. Сайт РЦНИ чужой, поэтому запросы к нему идут по одному журналу "
                           "и сохраняются на 6 часов.",
        },
        "servers": [{"url": server_url}],
        "paths": PATHS,
    }
