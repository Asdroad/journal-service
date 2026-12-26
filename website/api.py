"""JSON API. Описание для /docs — в journals/openapi.py.

POST-методы без CSRF-токена: их зовут программы, а не формы, и от имени пользователя они ничего не меняют.
"""

import json

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST, require_safe

from journals import passport
from journals.matching import MIN_WORDS, terms
from journals.vak import parse_codes
from journals.whitelist import normalize_issn

from .queries import ask, portfolio, rated_hits, selection
from .sources import sources

MAX_LEVELS = 10  # за один запрос; страница просит порциями
MAX_BADGES = 30  # ISSN на странице, которую сканирует расширение
MAX_TEXT = 100_000


def as_json(data, status: int = 200) -> JsonResponse:
    return JsonResponse(data, status=status, safe=False, json_dumps_params={"ensure_ascii": False})


def reply(status: int, /, **data) -> JsonResponse:
    return as_json(data, status)


def json_body(request) -> dict:
    try:
        body = json.loads(request.body)
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


@csrf_exempt
@require_POST
def api_ask(request):
    body = json_body(request)
    question = str(body.get("question", "")).strip()[:2000]
    if not question:
        return reply(400, error="нужно поле question")
    result = ask(question)
    q = result.query
    level = lambda v: None if v in ("unknown", None) else {  # noqa: E731
        "level": v.level, "year": v.year, "excluded": v.excluded}
    return reply(
        200,
        query={"topic": q.topic, "codes": q.codes, "max_level": q.max_level, "max_quartile": q.max_quartile,
               "white_list_only": q.white_list_only, "parsed_by": q.parsed_by, "note": q.note},
        short=result.short, unknown=result.unknown, rejected=result.rejected,
        journals=[{"title": r.match.record.title, "issn": list(r.match.record.issns), "codes": r.match.codes,
                   "reasons": r.match.reasons, "white_list": level(r.level), "quartile": r.quartile}
                  for r in result.rows])


@require_safe
def api_orcid(request):
    raw = request.GET.get("id", "").strip()[:100]
    found = portfolio(raw, request.GET.get("code", "").strip()[:100])
    errors = {"bad": (400, "нужен параметр id — ORCID вида 0000-0002-1825-0097"),
              "bad_code": (400, "код специальности не распознан"),
              "not_found": (404, "такого ORCID нет"), "down": (503, "ORCID не отвечает")}
    if "error" in found:
        code, text = errors[found["error"]]
        return reply(code, error=text)
    result = found["result"]
    return reply(200, orcid=found["orcid"], codes=found["codes"], as_of=found["as_of"].isoformat(),
                 total=result.total, counted=result.counted, partly=result.partly, skipped=result.skipped,
                 works=[{"title": r.work.title, "journal": r.record.title if r.record else r.work.journal,
                         "issn": list(r.work.issns), "when": r.work.when, "doi": r.work.doi,
                         "vak": r.vak.status if r.vak else None, "vak_note": r.vak.note if r.vak else "",
                         "white_list": r.wl.status if r.wl else None,
                         "level": r.wl.level if r.wl else None, "note": r.note}
                        for r in result.rows])


@require_safe
def openapi_json(request):
    from journals.openapi import spec

    return as_json(spec(request.META.get("SCRIPT_NAME") or "/"))


@require_safe
def api_levels(request):
    issns = [normalize_issn(i) for i in request.GET.get("issn", "").split(",")]
    issns = list(dict.fromkeys(i for i in issns if i))[:MAX_LEVELS]
    if not issns:
        return reply(400, error="нужен параметр issn")
    return as_json({
        issn: level and {"id": level.id, "level": level.level, "year": level.year,
                         "excluded": level.excluded}
        for issn, level in sources().whitelist.levels(issns).items()})


@require_safe
def api_badges(request):
    """Для расширения браузера: по каждому ISSN — специальности ВАК и уровень Белого списка.
    Сохранённые ответы РЦНИ берутся без сети, в сеть уходят только неизвестные ISSN."""
    from journals.passport import vak_record

    issns = [normalize_issn(i) for i in request.GET.get("issn", "").split(",")]
    issns = list(dict.fromkeys(i for i in issns if i))[:MAX_BADGES]
    if not issns:
        return reply(400, error="нужен параметр issn")
    levels = {i: sources().whitelist.cached_level(i) for i in issns}
    unknown = [i for i, level in levels.items() if level == "unknown"][:MAX_LEVELS]
    if unknown:
        levels.update(sources().whitelist.levels(unknown))
    answer = {}
    for issn in issns:
        record = vak_record(sources().vak, [issn]) if sources().vak.loaded else None
        level = levels.get(issn, "unknown")
        known = level not in ("unknown", None)
        answer[issn] = {
            "title": record.title if record else None,
            "vak": sorted({s.code for s in record.active()}, key=lambda c: [int(n) for n in c.split(".")])
            if record else [],
            "white_list": "unknown" if level == "unknown" else
            ("not_in" if level is None else ("excluded" if level.excluded else "in")),
            "level": level.level if known else None,
            "level_year": level.year if known else None,
            "excluded": level.excluded if known else None,
        }
    return as_json(answer)


@require_safe
def api_journal(request):
    query = request.GET.get("q", "").strip()[:300]
    if not query:
        return reply(400, error="нужен параметр q")
    found = passport.build(sources().whitelist, sources().vak, query)
    specialties = sorted({s.code for s in found.vak.active()}) if found.vak else None
    if found.source_down:
        return reply(503, error="сайт Белого списка не отвечает", vak_specialties=specialties)
    card = found.card
    if card is None:
        return reply(200, found=False, total=found.result.total, vak_specialties=specialties,
                     candidates=[{"id": h.id, "title": h.title, "issn": h.issns}
                                 for h in found.result.hits])
    return reply(
        200,
        found=True, saved_on=card.saved_on, id=card.id, title=card.title, issn=card.issns, in_white_list=card.in_list,
        level=card.level, level_year=card.level_year, in_vak=card.in_vak,
        vak_specialties=specialties,
        included=card.included, excluded=card.excluded, notice=card.notice, url=card.url,
        quartiles=[{"source": q.source, "category": q.category, "year": q.year,
                    "value": q.value} for q in card.latest_quartiles])


@require_safe
def api_vak(request):
    codes, _, science = selection(request)
    if not codes:
        return reply(400, error="нужен параметр code вида 1.2.2")
    hits = sources().vak.index.by_codes(codes, science)
    return reply(200, code="+".join(codes), science=science, as_of=sources().vak.index.as_of.isoformat(),
                 total=len(hits), journals=[{"title": h.title, "issn": h.issns} for h in hits])


@require_safe
def api_rating(request):
    codes, _, science = selection(request)
    if not codes:
        return reply(400, error="нужен параметр code вида 1.2.2")
    return reply(200, code="+".join(codes), as_of=sources().vak.index.as_of.isoformat(), journals=[
      {"place": r.place, "title": r.hit.title, "issn": r.hit.issns, "score": r.score,
       "complete": r.complete,
       "parts": [{"name": p.name, "text": p.text, "points": p.points} for p in r.parts]}
      for r in rated_hits(codes, science)])


@require_safe
def api_eligible(request):
    from journals.eligibility import check_vak, check_whitelist, parse_when

    query = request.GET.get("q", "").strip()[:300]
    period = parse_when(request.GET.get("when", "").strip()[:40])
    raw_code = request.GET.get("code", "").strip()[:100]
    codes = parse_codes(raw_code)
    if not query or period is None or (raw_code and not codes):
        return reply(400, error="нужны q (журнал), when (2024, 03.2024 или 15.03.2024) и, по желанию, code")
    found = passport.build(sources().whitelist, sources().vak, query)
    verdict = check_vak(found.vak, period, codes, sources().vak.index.as_of)
    wl = check_whitelist(found.card, period, found.source_down)
    iso = lambda d: d.isoformat() if d else None  # noqa: E731
    return reply(
        200,
        journal=found.vak.title if found.vak else (found.card.title if found.card else None),
        period=period.label, codes=codes, as_of=sources().vak.index.as_of.isoformat(),
        vak={"status": verdict.status, "codes_then": verdict.codes_then, "note": verdict.note,
             "periods": [{"code": s.code, "start": iso(s.start), "end": iso(s.end)} for s in verdict.periods]},
        white_list={"status": wl.status, "level": wl.level, "level_year": wl.level_year, "note": wl.note})


@csrf_exempt
@require_POST
def api_match(request):
    # POST: неопубликованная аннотация не должна оседать в адресной строке и журналах сервера.
    body = json_body(request)
    text = str(body.get("text", ""))[:MAX_TEXT]
    raw_code = str(body.get("code", "")).strip()[:100]
    codes = parse_codes(raw_code)
    if len(set(terms(text))) < MIN_WORDS:
        return reply(400, error="слишком мало слов по теме: пришлите аннотацию целиком")
    if raw_code and not codes:
        return reply(400, error="код специальности не распознан")
    result = sources().vak.index.matcher.match(text, codes)
    return reply(
        200,
        specialties=[{"code": m.info.code, "name": m.info.name} for m in result.specialties],
        synonyms=result.synonyms, known=result.known, total=result.total,
        journals=[{"title": m.record.title, "issn": list(m.record.issns), "codes": m.codes,
                   "reasons": m.reasons, "theme": m.theme} for m in result.journals])


@require_safe
def api_specialties(request):
    query = request.GET.get("q", "").strip()[:200]
    catalog = sources().vak.index
    found = catalog.find_specialties(query) if query else catalog.directory()
    return as_json([{"code": i.code, "name": i.name, "journals": i.journals} for i in found])
