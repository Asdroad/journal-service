"""Страницы сайта."""

import os

from django.conf import settings
from django.core.exceptions import BadRequest
from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.views.decorators.clickjacking import xframe_options_exempt
from django.views.decorators.http import require_http_methods, require_safe

from journals import pace as pacing
from journals import passport
from journals.export import check_csv, vak_csv
from journals.matching import LEVEL_WEIGHT, MIN_WORDS, NO_LEVEL_WEIGHT, terms
from journals.references import MAX_LINES, check, split_lines
from journals.vak import VakList, parse_codes
from journals.whitelist import normalize_issn

from .queries import ask, portfolio, rated_hits, selection
from .sources import sources

MAX_COMPARE = 3
MAX_TEXT = 100_000
CSV = "text/csv; charset=utf-8"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

form_page = require_http_methods(["GET", "HEAD", "POST"])


def show(request, template: str, status: int = 200, **context) -> HttpResponse:
    return render(request, template, context, status=status)


def download(body, content_type: str, filename: str) -> HttpResponse:
    return HttpResponse(body, content_type=content_type,
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def history(found) -> dict:
    from journals.history import level_history, vak_timeline

    as_of = sources().vak.index.as_of if sources().vak.loaded else None
    issns = [*(found.card.issns if found.card else []), *(found.vak.issns if found.vak else [])]
    return {"levels": level_history(found.card) if found.card else [],
            "timeline": vak_timeline(found.vak, as_of) if found.vak and as_of else None,
            "pace": pacing.find(sources().pace(), issns) if issns else None}


@require_safe
def index(request):
    query = request.GET.get("q", "").strip()[:300]
    found = passport.build(sources().whitelist, sources().vak, query) if query else passport.Passport()
    return show(request, "index.html", tab="journal", query=query, card=found.card,
                result=found.result, vak=found.vak, source_down=found.source_down,
                status=503 if found.source_down and not found.vak else 200, **history(found))


@require_safe
def journal(request, journal_id):
    found = passport.for_card(sources().whitelist, sources().vak, journal_id)
    if not found:
        raise Http404
    return show(request, "index.html", tab="journal", query="", card=found.card, vak=found.vak,
                **history(found))


@require_safe
def vak_page(request):
    raw = request.GET.get("code", "").strip()[:100]
    if not sources().vak.loaded:
        return show(request, "vak.html", tab="vak", loaded=False, raw=raw, codes=[])
    codes, sciences, science = selection(request)
    catalog = sources().vak.index
    return show(
        request, "vak.html", tab="vak", loaded=True, raw=raw, codes=codes, sciences=sciences,
        science=science, as_of=catalog.as_of, total=len(catalog.records),
        directory=catalog.directory(), names=catalog.names(codes),
        hits=catalog.by_codes(codes, science) if codes else [],
        found=catalog.find_specialties(raw) if raw and not codes else [])


@require_safe
def rating_page(request):
    from journals.rating import MAX_SCORE, VISIBLE_ARTICLES

    raw = request.GET.get("code", "").strip()[:100]
    codes, _, science = selection(request)
    rated = rated_hits(codes, science) if codes else []
    return show(request, "rating.html", tab="vak", codes=codes, bad_code=bool(raw and not codes),
                names=sources().vak.index.names(codes), rated=rated, max_score=MAX_SCORE,
                visible=VISIBLE_ARTICLES, complete=sum(r.complete for r in rated))


@require_safe
def quartiles_page(request):
    from journals import quartiles

    raw = request.GET.get("code", "").strip()[:100]
    wanted = request.GET.get("q", "").strip().upper()[:4]
    context = {"tab": "vak", "raw": raw, "wanted": wanted, "buckets": quartiles.BUCKETS,
               "quartile_names": quartiles.QUARTILES, "unknown": quartiles.UNKNOWN}
    if wanted:
        try:
            context["reverse"] = quartiles.for_quartile(sources().vak.index, wanted, sources().whitelist)
        except ValueError:
            return show(request, "quartiles.html", bad_quartile=True, status=400, **context)
    elif raw:
        codes = parse_codes(raw)
        context.update(codes=codes, bad_code=not codes)
        if codes:
            context.update(result=quartiles.for_specialty(sources().vak.index, codes, sources().whitelist),
                           names=sources().vak.index.names(codes))
    return show(request, "quartiles.html", **context)


@require_safe
def pace_page(request):
    raw = request.GET.get("code", "").strip()[:100]
    context = {"tab": "vak", "raw": raw}
    if raw:
        codes = parse_codes(raw)
        context.update(codes=codes, bad_code=not codes)
        if codes:
            context.update(result=pacing.for_specialty(sources().vak.index, codes, sources().pace()),
                           names=sources().vak.index.names(codes))
    return show(request, "pace.html", **context)


@require_safe
def vak_download(request):
    codes, _, science = selection(request)
    if not codes:
        raise BadRequest("нужен код специальности")
    name = "_".join(codes)
    return download(vak_csv(sources().vak.index.by_codes(codes, science)), CSV, f"vak_{name}.csv")


@require_safe
def vak_word(request):
    from journals.docx_export import vak_docx

    codes, _, science = selection(request)
    if not codes:
        raise BadRequest("нужен код специальности")
    catalog = sources().vak.index
    body = vak_docx(codes, [i.name for i in catalog.names(codes)], catalog.by_codes(codes, science),
                    catalog.as_of, science)
    return download(body, DOCX, f"vak_{'_'.join(codes)}.docx")


@form_page
def check_page(request):
    text = request.POST.get("text", "")[:MAX_TEXT]
    raw = request.POST.get("code", "").strip()[:100]
    codes = parse_codes(raw)
    rows = check(text, sources().vak.index, codes) if text.strip() else None
    if rows and request.POST.get("as") == "docx":
        from journals.docx_export import check_docx

        return download(check_docx(rows, codes, sources().vak.index.as_of), DOCX, "check.docx")
    if rows and request.POST.get("as") == "csv":
        return download(check_csv(rows), CSV, "check.csv")
    return show(request, "check.html", tab="check", text=text, raw=raw, codes=codes, rows=rows,
                bad_code=bool(raw and not codes), as_of=sources().vak.index.as_of,
                cut=max(0, len(split_lines(text)) - MAX_LINES), limit=MAX_LINES)


@form_page
def match_page(request):
    # POST, чтобы неопубликованный текст не оседал в истории браузера и журналах сервера.
    text = request.POST.get("text", "")[:MAX_TEXT]
    raw = request.POST.get("code", "").strip()[:100]
    codes = parse_codes(raw)
    short = bool(text.strip()) and len(set(terms(text))) < MIN_WORDS
    result = sources().vak.index.matcher.match(text, codes) if text.strip() and not short else None
    return show(
        request, "match.html", tab="match", text=text, raw=raw, codes=codes, short=short, result=result,
        bad_code=bool(raw and not codes), directory=sources().vak.index.directory(),
        weights={**{str(k): v for k, v in LEVEL_WEIGHT.items()}, "none": NO_LEVEL_WEIGHT})


@form_page
def ask_page(request):
    # POST по той же причине, что подбор: тема неопубликованной статьи не должна оседать в журналах.
    question = request.POST.get("question", "").strip()[:2000]
    return show(request, "ask.html", tab="match", question=question,
                result=ask(question) if question else None,
                claude=os.getenv("ASK_WITH_CLAUDE") == "1")


@require_safe
def changes_page(request):
    from datetime import timedelta

    from journals.changes import compare, since_date
    from journals.vak import list_releases

    catalog = sources().vak.index
    codes = parse_codes(request.GET.get("code", "").strip()[:100])
    releases = [VakList(p) for p in list_releases()]
    release = request.GET.get("release", "")
    old = next((r for r in releases if r.index.as_of.isoformat() == release), None)
    if old is not None:
        diff = compare(old.index, old.index.as_of, catalog, catalog.as_of, codes)
    else:
        months = request.GET.get("months", "6")
        months = int(months) if months in ("3", "6", "12", "24") else 6
        diff = since_date(catalog, catalog.as_of - timedelta(days=round(months * 30.44)), codes)
    return show(request, "changes.html", tab="vak", diff=diff, codes=codes,
                raw=request.GET.get("code", ""), months=request.GET.get("months", "6"),
                releases=[r.index.as_of for r in releases], release=release)


@require_safe
def compare_page(request):
    queries = [q.strip()[:300] for q in request.GET.getlist("q") if q.strip()][:MAX_COMPARE]
    found = [(q, passport.build(sources().whitelist, sources().vak, q)) for q in queries]
    columns = [(q, p) for q, p in found if p.card or p.vak]
    codes = [set(s.code for s in p.vak.active()) if p.vak else set() for _, p in columns]
    shared = set.intersection(*codes) if len(codes) > 1 else set()
    return show(request, "compare.html", tab="journal", queries=queries + [""] * (MAX_COMPARE - len(queries)),
                columns=columns, shared=sorted(shared, key=lambda c: [int(n) for n in c.split(".")]),
                missing=[q for q, p in found if not (p.card or p.vak)],
                down=any(p.source_down for _, p in found))


@require_safe
def eligible_page(request):
    from journals.eligibility import check_vak, check_whitelist, parse_when

    query = request.GET.get("q", "").strip()[:300]
    when_raw = request.GET.get("when", "").strip()[:40]
    raw_code = request.GET.get("code", "").strip()[:100]
    codes = parse_codes(raw_code)
    period = parse_when(when_raw) if when_raw else None
    context = {"tab": "eligible", "query": query, "when": when_raw, "raw_code": raw_code,
               "codes": codes, "bad_code": bool(raw_code and not codes),
               "bad_when": bool(when_raw and not period), "period": period,
               "is_issn": bool(normalize_issn(query))}
    if query and period:
        found = passport.build(sources().whitelist, sources().vak, query)
        context.update(found=found,
                       vak_verdict=check_vak(found.vak, period, codes, sources().vak.index.as_of),
                       wl=check_whitelist(found.card, period, found.source_down),
                       as_of=sources().vak.index.as_of)
    return show(request, "eligible.html", **context)


@require_safe
def overlap_page(request):
    from journals.overlap import neighbors, radial, top_pairs
    from journals.vak import normalize_code

    raw = request.GET.get("code", "").strip()[:20]
    catalog = sources().vak.index
    code = normalize_code(raw) if raw else None
    found = neighbors(catalog, code) if code else None
    directory = catalog.directory()
    return show(request, "overlap.html", tab="stats", raw=raw, found=found,
                nodes=radial(found) if found else [], directory=directory,
                pairs=[] if raw else top_pairs(catalog),
                names={i.code: i.name for i in directory})


@require_safe
def portfolio_page(request):
    raw = request.GET.get("orcid", "").strip()[:100]
    raw_code = request.GET.get("code", "").strip()[:100]
    context = portfolio(raw, raw_code) if raw else {}
    return show(request, "portfolio.html", tab="eligible", raw=raw, raw_code=raw_code,
                status=503 if context.get("error") == "down" else 200, **context)


@require_safe
def stats_page(request):
    from journals import stats

    catalog = sources().vak.index
    codes = parse_codes(request.GET.get("code", "1.2.2").strip()[:100]) or ["1.2.2"]
    level_bars, known, total = stats.levels(catalog, codes, sources().whitelist)
    sciences = stats.by_science(catalog)
    years = stats.by_year(catalog)
    return show(
        request, "stats.html", tab="stats", catalog=catalog, sciences=sciences, years=years, codes=codes,
        level_bars=level_bars, known=known, total=total,
        active=sum(1 for r in catalog.records if r.active()), specialties=len(catalog.directory()),
        top=max((b.value for b in sciences), default=1), top_year=max((b.value for b in years), default=1),
        top_level=max((b.value for b in level_bars), default=1))


# Telegram Web открывает Mini App во фрейме, а Django по умолчанию это запрещает.
@xframe_options_exempt
@require_safe
def mini_app(request):
    return show(request, "miniapp.html")


@require_safe
def favicon(request):
    # Браузеры просят иконку по этому адресу, даже если страница указала свою.
    return HttpResponse((settings.BASE_DIR / "static" / "favicon.svg").read_bytes(), content_type="image/svg+xml")


@require_safe
def docs_page(request):
    return show(request, "docs.html")
