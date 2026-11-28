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
