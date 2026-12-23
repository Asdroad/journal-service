"""Веб-сервис: python web.py → http://127.0.0.1:5050"""

from flask import Flask, Response, abort, jsonify, render_template, request

import access
from journals.accounts import Accounts
from journals import pace as pacing
from journals import passport
from journals.export import check_csv, vak_csv
from journals.matching import LEVEL_WEIGHT, MIN_WORDS, NO_LEVEL_WEIGHT, terms
from journals.messages import IN_YEAR, card_status
from journals.references import MAX_LINES, check, split_lines
from journals.vak import VakList, VakNotLoaded, parse_codes
from journals.whitelist import DEFAULT_CACHE, SourceUnavailable, WhitelistClient, normalize_issn

MAX_CODES = 6
MAX_COMPARE = 3
MAX_LEVELS = 10  # за один запрос; страница просит порциями
MAX_BADGES = 30  # ISSN на странице, которую сканирует расширение
MAX_TEXT = 100_000
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def create_app(whitelist: WhitelistClient | None = None, vak: VakList | None = None, orcid_works=None,
               accounts: Accounts | None = None, secret: str | None = None, pace: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 1_000_000
    app.config.update(SECRET_KEY=secret or access.secret_key(), SESSION_COOKIE_SAMESITE="Lax")
    app.extensions["accounts"] = accounts or Accounts()
    app.register_blueprint(access.bp)
    app.json.ensure_ascii = False
    whitelist = whitelist or WhitelistClient(cache_path=DEFAULT_CACHE)
    vak = vak or VakList()
    app.add_template_filter(card_status)
    app.jinja_env.globals["IN_YEAR"] = IN_YEAR
    app.jinja_env.globals["plural"] = pacing.plural
    # Без готовых данных читаем базу на каждый запрос: она маленькая и дособирается, пока сайт работает.
    pace_data = (lambda: pace) if pace is not None else pacing.load
    if orcid_works is None:
        from journals.orcid import fetch_works

        orcid_works = fetch_works

    @app.errorhandler(SourceUnavailable)
    def unavailable(error):
        if request.path.startswith("/api/"):
            return jsonify(error=str(error)), 503
        return render_template("index.html", tab="journal", query="", source_down=True), 503

    @app.errorhandler(404)
    def not_found(error):
        if request.path.startswith("/api/"):
            return jsonify(error="такого метода нет, список — на /docs"), 404
        return render_template("404.html"), 404

    @app.errorhandler(500)
    def crashed(error):
        if request.path.startswith("/api/"):
            return jsonify(error="внутренняя ошибка сервиса"), 500
        return render_template("500.html"), 500

    @app.errorhandler(VakNotLoaded)
    def not_loaded(error):
        if request.path.startswith("/api/"):
            return jsonify(error="перечень ВАК не загружен"), 503
        return render_template("vak.html", tab="vak", loaded=False, raw="", codes=[]), 503

    def history(found) -> dict:
        from journals.history import level_history, vak_timeline

        as_of = vak.index.as_of if vak.loaded else None
        issns = [*(found.card.issns if found.card else []), *(found.vak.issns if found.vak else [])]
        return {"levels": level_history(found.card) if found.card else [],
                "timeline": vak_timeline(found.vak, as_of) if found.vak and as_of else None,
                "pace": pacing.find(pace_data(), issns) if issns else None}

    @app.get("/")
    def index():
        query = request.args.get("q", "").strip()[:300]
        found = passport.build(whitelist, vak, query) if query else passport.Passport()
        page = render_template("index.html", tab="journal", query=query, card=found.card,
                               result=found.result, vak=found.vak, source_down=found.source_down,
                               **history(found))
        return page, 503 if found.source_down and not found.vak else 200

    @app.get("/journal/<int:journal_id>")
    def journal(journal_id):
        found = passport.for_card(whitelist, vak, journal_id) or abort(404)
        return render_template("index.html", tab="journal", query="", card=found.card, vak=found.vak,
                               **history(found))

    def selection():
        """Коды и отрасль из запроса, уже проверенные по перечню."""
        codes = parse_codes(request.args.get("code", "").strip()[:100])[:MAX_CODES]
        sciences = vak.index.sciences(codes) if codes else []
        science = request.args.get("science", "")
        return codes, sciences, science if science in sciences else None

    @app.get("/vak")
    def vak_page():
        raw = request.args.get("code", "").strip()[:100]
        if not vak.loaded:
            return render_template("vak.html", tab="vak", loaded=False, raw=raw, codes=[])
        codes, sciences, science = selection()
        catalog = vak.index
        return render_template(
            "vak.html", tab="vak", loaded=True, raw=raw, codes=codes, sciences=sciences,
            science=science, as_of=catalog.as_of, total=len(catalog.records),
            directory=catalog.directory(), names=catalog.names(codes),
            hits=catalog.by_codes(codes, science) if codes else [],
            found=catalog.find_specialties(raw) if raw and not codes else [])

    def rated_hits(codes, science):
        from journals.openalex import load_titles
        from journals.rating import rate

        return rate(vak.index.by_codes(codes, science), whitelist, load_titles())

    @app.get("/rating")
    def rating_page():
        from journals.rating import MAX_SCORE, VISIBLE_ARTICLES

        raw = request.args.get("code", "").strip()[:100]
        codes, _, science = selection()
        rated = rated_hits(codes, science) if codes else []
        return render_template("rating.html", tab="vak", codes=codes, bad_code=bool(raw and not codes),
                               names=vak.index.names(codes), rated=rated, max_score=MAX_SCORE,
                               visible=VISIBLE_ARTICLES, complete=sum(r.complete for r in rated))

    @app.get("/quartiles")
    def quartiles_page():
        from journals import quartiles

        raw = request.args.get("code", "").strip()[:100]
        wanted = request.args.get("q", "").strip().upper()[:4]
        context = {"tab": "vak", "raw": raw, "wanted": wanted, "buckets": quartiles.BUCKETS,
                   "quartile_names": quartiles.QUARTILES, "unknown": quartiles.UNKNOWN}
        if wanted:
            try:
                context["reverse"] = quartiles.for_quartile(vak.index, wanted, whitelist)
            except ValueError:
                return render_template("quartiles.html", bad_quartile=True, **context), 400
        elif raw:
            codes = parse_codes(raw)
            context.update(codes=codes, bad_code=not codes)
            if codes:
                context.update(result=quartiles.for_specialty(vak.index, codes, whitelist),
                               names=vak.index.names(codes))
        return render_template("quartiles.html", **context)

    @app.get("/pace")
    def pace_page():
        raw = request.args.get("code", "").strip()[:100]
        context = {"tab": "vak", "raw": raw}
        if raw:
            codes = parse_codes(raw)
            context.update(codes=codes, bad_code=not codes)
            if codes:
                context.update(result=pacing.for_specialty(vak.index, codes, pace_data()),
                               names=vak.index.names(codes))
        return render_template("pace.html", **context)

    @app.get("/vak.csv")
    def vak_download():
        codes, _, science = selection()
        if not codes:
            abort(400)
        name = "_".join(codes)
        return Response(vak_csv(vak.index.by_codes(codes, science)), mimetype="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="vak_{name}.csv"'})

    @app.get("/vak.docx")
    def vak_word():
        from journals.docx_export import vak_docx

        codes, _, science = selection()
        if not codes:
            abort(400)
        catalog = vak.index
        body = vak_docx(codes, [i.name for i in catalog.names(codes)], catalog.by_codes(codes, science),
                        catalog.as_of, science)
        return Response(body, mimetype=DOCX, headers={
            "Content-Disposition": f'attachment; filename="vak_{"_".join(codes)}.docx"'})

    @app.route("/check", methods=["GET", "POST"])
    def check_page():
        text = request.form.get("text", "")[:MAX_TEXT]
        raw = request.form.get("code", "").strip()[:100]
        codes = parse_codes(raw)
        rows = check(text, vak.index, codes) if text.strip() else None
        if rows and request.form.get("as") == "docx":
            from journals.docx_export import check_docx

            return Response(check_docx(rows, codes, vak.index.as_of), mimetype=DOCX,
                            headers={"Content-Disposition": 'attachment; filename="check.docx"'})
        if rows and request.form.get("as") == "csv":
            return Response(check_csv(rows), mimetype="text/csv",
                            headers={"Content-Disposition": 'attachment; filename="check.csv"'})
        return render_template("check.html", tab="check", text=text, raw=raw, codes=codes, rows=rows,
                               bad_code=bool(raw and not codes), as_of=vak.index.as_of,
                               cut=max(0, len(split_lines(text)) - MAX_LINES), limit=MAX_LINES)

    @app.route("/match", methods=["GET", "POST"])
    def match_page():
        # POST, чтобы неопубликованный текст не оседал в истории браузера и журналах сервера.
        text = request.form.get("text", "")[:MAX_TEXT]
        raw = request.form.get("code", "").strip()[:100]
        codes = parse_codes(raw)
        short = bool(text.strip()) and len(set(terms(text))) < MIN_WORDS
        result = vak.index.matcher.match(text, codes) if text.strip() and not short else None
        return render_template(
            "match.html", tab="match", text=text, raw=raw, codes=codes, short=short, result=result,
            bad_code=bool(raw and not codes), directory=vak.index.directory(),
            weights={**{str(k): v for k, v in LEVEL_WEIGHT.items()}, "none": NO_LEVEL_WEIGHT})

    def ask(question: str):
        from journals.ask import answer, parse

        catalog = vak.index
        query = parse(question, {i.code for i in catalog.directory()})
        return answer(query, catalog, whitelist)

    @app.route("/ask", methods=["GET", "POST"])
    def ask_page():
        import os

        # POST по той же причине, что подбор: тема неопубликованной статьи не должна оседать в журналах.
        question = request.form.get("question", "").strip()[:2000]
        return render_template("ask.html", tab="match", question=question,
                               result=ask(question) if question else None,
                               claude=os.getenv("ASK_WITH_CLAUDE") == "1")

    @app.post("/api/ask")
    def api_ask():
        body = request.get_json(silent=True) or {}
        question = str(body.get("question", "")).strip()[:2000]
        if not question:
            return jsonify(error="нужно поле question"), 400
        result = ask(question)
        q = result.query
        level = lambda v: None if v in ("unknown", None) else {  # noqa: E731
            "level": v.level, "year": v.year, "excluded": v.excluded}
        return jsonify(
            query={"topic": q.topic, "codes": q.codes, "max_level": q.max_level, "max_quartile": q.max_quartile,
                   "white_list_only": q.white_list_only, "parsed_by": q.parsed_by, "note": q.note},
            short=result.short, unknown=result.unknown, rejected=result.rejected,
            journals=[{"title": r.match.record.title, "issn": list(r.match.record.issns), "codes": r.match.codes,
                       "reasons": r.match.reasons, "white_list": level(r.level), "quartile": r.quartile}
                      for r in result.rows])

    @app.get("/changes")
    def changes_page():
        from datetime import timedelta

        from journals.changes import compare, since_date
        from journals.vak import list_releases

        catalog = vak.index
        codes = parse_codes(request.args.get("code", "").strip()[:100])
        releases = [VakList(p) for p in list_releases()]
        release = request.args.get("release", "")
        old = next((r for r in releases if r.index.as_of.isoformat() == release), None)
        if old is not None:
            diff = compare(old.index, old.index.as_of, catalog, catalog.as_of, codes)
        else:
            months = request.args.get("months", "6")
            months = int(months) if months in ("3", "6", "12", "24") else 6
            diff = since_date(catalog, catalog.as_of - timedelta(days=round(months * 30.44)), codes)
        return render_template("changes.html", tab="vak", diff=diff, codes=codes,
                               raw=request.args.get("code", ""), months=request.args.get("months", "6"),
                               releases=[r.index.as_of for r in releases], release=release)

    @app.get("/compare")
    def compare_page():
        queries = [q.strip()[:300] for q in request.args.getlist("q") if q.strip()][:MAX_COMPARE]
        found = [(q, passport.build(whitelist, vak, q)) for q in queries]
        columns = [(q, p) for q, p in found if p.card or p.vak]
        codes = [set(s.code for s in p.vak.active()) if p.vak else set() for _, p in columns]
        shared = set.intersection(*codes) if len(codes) > 1 else set()
        return render_template("compare.html", tab="journal", queries=queries + [""] * (MAX_COMPARE - len(queries)),
                               columns=columns, shared=sorted(shared, key=lambda c: [int(n) for n in c.split(".")]),
                               missing=[q for q, p in found if not (p.card or p.vak)],
                               down=any(p.source_down for _, p in found))

    @app.get("/eligible")
    def eligible_page():
        from journals.eligibility import check_vak, check_whitelist, parse_when

        query = request.args.get("q", "").strip()[:300]
        when_raw = request.args.get("when", "").strip()[:40]
        raw_code = request.args.get("code", "").strip()[:100]
        codes = parse_codes(raw_code)
        period = parse_when(when_raw) if when_raw else None
        context = {"tab": "eligible", "query": query, "when": when_raw, "raw_code": raw_code,
                   "codes": codes, "bad_code": bool(raw_code and not codes),
                   "bad_when": bool(when_raw and not period), "period": period,
                   "is_issn": bool(normalize_issn(query))}
        if query and period:
            found = passport.build(whitelist, vak, query)
            context.update(found=found,
                           vak_verdict=check_vak(found.vak, period, codes, vak.index.as_of),
                           wl=check_whitelist(found.card, period, found.source_down),
                           as_of=vak.index.as_of)
        return render_template("eligible.html", **context)

    @app.get("/overlap")
    def overlap_page():
        from journals.overlap import neighbors, radial, top_pairs
        from journals.vak import normalize_code

        raw = request.args.get("code", "").strip()[:20]
        catalog = vak.index
        code = normalize_code(raw) if raw else None
        found = neighbors(catalog, code) if code else None
        directory = catalog.directory()
        return render_template("overlap.html", tab="stats", raw=raw, found=found,
                               nodes=radial(found) if found else [], directory=directory,
                               pairs=[] if raw else top_pairs(catalog),
                               names={i.code: i.name for i in directory})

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
            works = orcid_works(orcid)
        except OrcidNotFound:
            return {"error": "not_found", "orcid": orcid}
        except OrcidUnavailable:
            return {"error": "down", "orcid": orcid}
        return {"orcid": orcid, "codes": codes, "as_of": vak.index.as_of,
                "result": check_works(works, vak.index, whitelist, codes)}

    @app.get("/portfolio")
    def portfolio_page():
        raw = request.args.get("orcid", "").strip()[:100]
        raw_code = request.args.get("code", "").strip()[:100]
        context = portfolio(raw, raw_code) if raw else {}
        status = 503 if context.get("error") == "down" else 200
        return render_template("portfolio.html", tab="eligible", raw=raw, raw_code=raw_code, **context), status

    @app.get("/api/orcid")
    def api_orcid():
        raw = request.args.get("id", "").strip()[:100]
        found = portfolio(raw, request.args.get("code", "").strip()[:100])
        errors = {"bad": (400, "нужен параметр id — ORCID вида 0000-0002-1825-0097"),
                  "bad_code": (400, "код специальности не распознан"),
                  "not_found": (404, "такого ORCID нет"), "down": (503, "ORCID не отвечает")}
        if "error" in found:
            code, text = errors[found["error"]]
            return jsonify(error=text), code
        result = found["result"]
        return jsonify(orcid=found["orcid"], codes=found["codes"], as_of=found["as_of"].isoformat(),
                       total=result.total, counted=result.counted, partly=result.partly, skipped=result.skipped,
                       works=[{"title": r.work.title, "journal": r.record.title if r.record else r.work.journal,
                               "issn": list(r.work.issns), "when": r.work.when, "doi": r.work.doi,
                               "vak": r.vak.status if r.vak else None, "vak_note": r.vak.note if r.vak else "",
                               "white_list": r.wl.status if r.wl else None,
                               "level": r.wl.level if r.wl else None, "note": r.note}
                              for r in result.rows])

    @app.get("/stats")
    def stats_page():
        from journals import stats

        catalog = vak.index
        codes = parse_codes(request.args.get("code", "1.2.2").strip()[:100]) or ["1.2.2"]
        level_bars, known, total = stats.levels(catalog, codes, whitelist)
        sciences = stats.by_science(catalog)
        years = stats.by_year(catalog)
        return render_template(
            "stats.html", tab="stats", catalog=catalog, sciences=sciences, years=years, codes=codes,
            level_bars=level_bars, known=known, total=total,
            active=sum(1 for r in catalog.records if r.active()), specialties=len(catalog.directory()),
            top=max((b.value for b in sciences), default=1), top_year=max((b.value for b in years), default=1),
            top_level=max((b.value for b in level_bars), default=1))

    @app.get("/openapi.json")
    def openapi_json():
        from journals.openapi import spec

        return jsonify(spec(request.script_root or "/"))

    @app.get("/app")
    def mini_app():
        return render_template("miniapp.html")

    @app.get("/favicon.ico")
    def favicon():
        # Браузеры просят иконку по этому адресу, даже если страница указала свою.
        return app.send_static_file("favicon.svg"), 200, {"Content-Type": "image/svg+xml"}

    @app.get("/docs")
    def docs_page():
        return render_template("docs.html")

    @app.get("/api/levels")
    def api_levels():
        issns = [normalize_issn(i) for i in request.args.get("issn", "").split(",")]
        issns = list(dict.fromkeys(i for i in issns if i))[:MAX_LEVELS]
        if not issns:
            return jsonify(error="нужен параметр issn"), 400
        return jsonify({
            issn: level and {"id": level.id, "level": level.level, "year": level.year,
                             "excluded": level.excluded}
            for issn, level in whitelist.levels(issns).items()})

    @app.get("/api/badges")
    def api_badges():
        """Для расширения браузера: по каждому ISSN — специальности ВАК и уровень Белого списка.
        Сохранённые ответы РЦНИ берутся без сети, в сеть уходят только неизвестные ISSN."""
        from journals.passport import vak_record

        issns = [normalize_issn(i) for i in request.args.get("issn", "").split(",")]
        issns = list(dict.fromkeys(i for i in issns if i))[:MAX_BADGES]
        if not issns:
            return jsonify(error="нужен параметр issn"), 400
        levels = {i: whitelist.cached_level(i) for i in issns}
        unknown = [i for i, level in levels.items() if level == "unknown"][:MAX_LEVELS]
        if unknown:
            levels.update(whitelist.levels(unknown))
        answer = {}
        for issn in issns:
            record = vak_record(vak, [issn]) if vak.loaded else None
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
        return jsonify(answer)

    @app.get("/api/journal")
    def api_journal():
        query = request.args.get("q", "").strip()[:300]
        if not query:
            return jsonify(error="нужен параметр q"), 400
        found = passport.build(whitelist, vak, query)
        specialties = sorted({s.code for s in found.vak.active()}) if found.vak else None
        if found.source_down:
            return jsonify(error="сайт Белого списка не отвечает", vak_specialties=specialties), 503
        card = found.card
        if card is None:
            return jsonify(found=False, total=found.result.total, vak_specialties=specialties,
                           candidates=[{"id": h.id, "title": h.title, "issn": h.issns}
                                       for h in found.result.hits])
        return jsonify(
            found=True, saved_on=card.saved_on, id=card.id, title=card.title, issn=card.issns, in_white_list=card.in_list,
            level=card.level, level_year=card.level_year, in_vak=card.in_vak,
            vak_specialties=specialties,
            included=card.included, excluded=card.excluded, notice=card.notice, url=card.url,
            quartiles=[{"source": q.source, "category": q.category, "year": q.year,
                        "value": q.value} for q in card.latest_quartiles])

    @app.get("/api/vak")
    def api_vak():
        codes, _, science = selection()
        if not codes:
            return jsonify(error="нужен параметр code вида 1.2.2"), 400
        hits = vak.index.by_codes(codes, science)
        return jsonify(code="+".join(codes), science=science, as_of=vak.index.as_of.isoformat(),
                       total=len(hits), journals=[{"title": h.title, "issn": h.issns} for h in hits])

    @app.get("/api/rating")
    def api_rating():
        codes, _, science = selection()
        if not codes:
            return jsonify(error="нужен параметр code вида 1.2.2"), 400
        return jsonify(code="+".join(codes), as_of=vak.index.as_of.isoformat(), journals=[
            {"place": r.place, "title": r.hit.title, "issn": r.hit.issns, "score": r.score,
             "complete": r.complete,
             "parts": [{"name": p.name, "text": p.text, "points": p.points} for p in r.parts]}
            for r in rated_hits(codes, science)])

    @app.get("/api/eligible")
    def api_eligible():
        from journals.eligibility import check_vak, check_whitelist, parse_when

        query = request.args.get("q", "").strip()[:300]
        period = parse_when(request.args.get("when", "").strip()[:40])
        raw_code = request.args.get("code", "").strip()[:100]
        codes = parse_codes(raw_code)
        if not query or period is None or (raw_code and not codes):
            return jsonify(error="нужны q (журнал), when (2024, 03.2024 или 15.03.2024) и, по желанию, code"), 400
        found = passport.build(whitelist, vak, query)
        verdict = check_vak(found.vak, period, codes, vak.index.as_of)
        wl = check_whitelist(found.card, period, found.source_down)
        iso = lambda d: d.isoformat() if d else None  # noqa: E731
        return jsonify(
            journal=found.vak.title if found.vak else (found.card.title if found.card else None),
            period=period.label, codes=codes, as_of=vak.index.as_of.isoformat(),
            vak={"status": verdict.status, "codes_then": verdict.codes_then, "note": verdict.note,
                 "periods": [{"code": s.code, "start": iso(s.start), "end": iso(s.end)} for s in verdict.periods]},
            white_list={"status": wl.status, "level": wl.level, "level_year": wl.level_year, "note": wl.note})

    @app.post("/api/match")
    def api_match():
        # POST: неопубликованная аннотация не должна оседать в адресной строке и журналах сервера.
        body = request.get_json(silent=True) or {}
        text = str(body.get("text", ""))[:MAX_TEXT]
        raw_code = str(body.get("code", "")).strip()[:100]
        codes = parse_codes(raw_code)
        if len(set(terms(text))) < MIN_WORDS:
            return jsonify(error="слишком мало слов по теме: пришлите аннотацию целиком"), 400
        if raw_code and not codes:
            return jsonify(error="код специальности не распознан"), 400
        result = vak.index.matcher.match(text, codes)
        return jsonify(
            specialties=[{"code": m.info.code, "name": m.info.name} for m in result.specialties],
            synonyms=result.synonyms, known=result.known, total=result.total,
            journals=[{"title": m.record.title, "issn": list(m.record.issns), "codes": m.codes,
                       "reasons": m.reasons, "theme": m.theme} for m in result.journals])

    @app.get("/api/specialties")
    def api_specialties():
        query = request.args.get("q", "").strip()[:200]
        catalog = vak.index
        found = catalog.find_specialties(query) if query else catalog.directory()
        return jsonify([{"code": i.code, "name": i.name, "journals": i.journals} for i in found])

    return app


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv()  # SECRET_KEY из .env, если задан
    # 5050, а не 5000: на macOS порт 5000 занят AirPlay.
    create_app().run(port=5050)
