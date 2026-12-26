"""Запросы, общие для страниц и JSON API."""

from journals.vak import parse_codes

from .sources import sources

MAX_CODES = 6


def selection(request):
    """Коды и отрасль из запроса, уже проверенные по перечню."""
    codes = parse_codes(request.GET.get("code", "").strip()[:100])[:MAX_CODES]
    sciences = sources().vak.index.sciences(codes) if codes else []
    science = request.GET.get("science", "")
    return codes, sciences, science if science in sciences else None


def rated_hits(codes, science):
    from journals.openalex import load_titles
    from journals.rating import rate

    return rate(sources().vak.index.by_codes(codes, science), sources().whitelist, load_titles())


def ask(question: str):
    from journals.ask import answer, parse

    catalog = sources().vak.index
    query = parse(question, {i.code for i in catalog.directory()})
    return answer(query, catalog, sources().whitelist)


def portfolio(raw: str, raw_code: str) -> dict:
    """Общая часть страницы и API: ошибка или результат проверки статей автора."""
    from journals.orcid import OrcidNotFound, OrcidUnavailable, normalize_orcid
    from journals.portfolio import check as check_works

    orcid = normalize_orcid(raw)
    codes = parse_codes(raw_code)
    if not orcid:
        return {"error": "bad"}
    if raw_code and not codes:
        return {"error": "bad_code", "orcid": orcid}
    try:
        works = sources().orcid_works(orcid)
    except OrcidNotFound:
        return {"error": "not_found", "orcid": orcid}
    except OrcidUnavailable:
        return {"error": "down", "orcid": orcid}
    return {"orcid": orcid, "codes": codes, "as_of": sources().vak.index.as_of,
            "result": check_works(works, sources().vak.index, sources().whitelist, codes)}
