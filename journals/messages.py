"""Тексты ответов бота (Telegram HTML). Отдельно от aiogram, чтобы проверять без сети."""

from html import escape

from .vak import VakHit, VakRecord
from .whitelist import Card, SearchResult

PAGE_SIZE = 10
TITLE_LIMIT = 200  # 10 журналов должны уместиться в лимит Telegram 4096 знаков

START = (
    "Проверяю научные журналы.\n\n"
    "• <b>Название или ISSN</b> — Белый список, уровень, квартиль и специальности ВАК.\n"
    "• <b>Код специальности</b> (1.2.2) — журналы из перечня ВАК. Несколько кодов "
    "(1.2.2 + 2.3.5) — журналы, подходящие сразу под все.\n"
    "• <b>/code</b> — найти код по словам: «математическое моделирование».\n"
    "• <b>/match</b> — подобрать журнал по аннотации статьи.\n"
    "• <b>/changes</b> — что изменилось в перечне за полгода (можно с кодом: /changes 1.2.2).\n"
    "• <b>/watching</b> — журналы, за которыми вы следите; об изменениях бот напишет сам.\n"
    "• <b>@бот 2307-8162</b> в любом чате — короткая справка без захода в бота.\n"
    "• <b>/eligible</b> — засчитается ли публикация: журнал, дата выхода, специальность.\n"
    "• <b>/orcid</b> — то же для всех статей автора из его профиля ORCID.\n"
    "• <b>/ask</b> — вопрос обычным языком: «куда подать статью про…, уровень не ниже 2».\n"
    "• <b>/app</b> — всё то же в виде приложения внутри Telegram.\n"
    "• <b>/check</b> — проверить список литературы: текстом или файлом .txt."
)
IN_YEAR = {"yes": "да", "part": "часть года", "no": "нет", "unknown": "нет данных"}
ASK_WORDS = "Введите слова из названия специальности, например: математическое моделирование."
ASK_REFERENCES = ("Пришлите список литературы: по одному источнику в строке, текстом или файлом .txt. "
                  "Достаточно и одних ISSN.")
ASK_ABSTRACT = "Пришлите название и аннотацию статьи. Подбор идёт на сервере бота по перечню ВАК; сам текст проходит через Telegram."
SHORT_ABSTRACT = "Слишком мало слов по теме. Пришлите аннотацию целиком, хотя бы пару предложений."
NOTHING_MATCHED = "Не удалось определить тематику: слов из аннотации нет в названиях специальностей и журналов."
NO_CODES = "Специальностей с такими словами в перечне нет."
FILE_TOO_BIG = "Файл слишком большой: нужен текст до 200 КБ."
FILE_NOT_TEXT = "Не удалось прочитать файл: нужен обычный .txt."
ASK_JOURNAL = "Введите название журнала или ISSN."
ASK_CODE = "Введите код специальности, например 1.2.2. Можно несколько: 1.2.2 + 2.3.5."
BAD_CODE = ("Не похоже на код специальности. Нужны три числа через точку, например 1.2.2. "
            "Найти код по словам: /code")
SOURCE_DOWN = "Сайт Белого списка сейчас не отвечает. Попробуйте через минуту."
VAK_NOT_LOADED = "Перечень ВАК ещё не загружен на сервер."


def _short(text: str) -> str:
    return text if len(text) <= TITLE_LIMIT else text[: TITLE_LIMIT - 1] + "…"


def card_status(card: Card) -> str:
    if card.in_list:
        return "Входит в Белый список"
    if card.excluded:
        return f"Исключён из Белого списка {card.excluded}"
    return "Не входит в Белый список"


def specialties_line(record: VakRecord) -> str:
    codes = list(dict.fromkeys(s.code for s in record.active()))
    if not codes:
        return "Специальности ВАК: сейчас ни одной действующей"
    return f"Специальности ВАК ({len(codes)}): {', '.join(codes[:60])}" + ("…" if len(codes) > 60 else "")


def vak_only_message(record: VakRecord) -> str:
    """Ответ, когда сайт Белого списка лежит, а перечень ВАК под рукой."""
    return (f"<b>{escape(_short(record.title))}</b>\nISSN: {', '.join(record.issns) or '—'}\n\n"
            f"{specialties_line(record)}\n\n⚠️ {SOURCE_DOWN} Данных Белого списка пока нет.")


def codes_message(query: str, found) -> str:
    if not found:
        return NO_CODES
    lines = [f"По запросу «{escape(_short(query))}»:", ""]
    lines += [f"<b>{i.code}</b> {escape(_short(i.name))} — журналов: {i.journals}" for i in found[:15]]
    if len(found) > 15:
        lines.append(f"…и ещё {len(found) - 15}, уточните запрос")
    return "\n".join(lines)


def check_message(rows, as_of) -> str:
    """Сводка и только проблемные строки: полная таблица уходит файлом."""
    found = [r for r in rows if r.record]
    lines = [f"<b>Проверено строк: {len(rows)}</b>",
             f"Найдено в перечне ВАК: {len(found)}",
             f"Входили в перечень в год публикации: {sum(r.in_year == 'yes' for r in found)}"]
    doubtful = [r for r in rows if not r.record or not r.sure or r.in_year in ("no", "part")]
    if doubtful:
        lines += ["", "Обратите внимание:"]
    for r in doubtful[:10]:
        if not r.record:
            why = "журнал в перечне не найден"
        elif not r.sure:
            why = f"возможно, {r.record.title[:80]}"
        else:
            why = f"в {r.year} году в перечне: {IN_YEAR[r.in_year]}"
        lines.append(f"• {escape(r.line[:120])}\n  — {escape(why)}")
    if len(doubtful) > 10:
        lines.append(f"…и ещё {len(doubtful) - 10}, все в файле")
    lines += ["", f"Перечень на {as_of:%d.%m.%Y}; годы до 2019 в нём не отражены."]
    return "\n".join(lines)


def match_message(result, levels: dict | None = None) -> str:
    if not result.journals:
        return NOTHING_MATCHED
    lines = ["<b>Похоже на специальности</b>"]
    lines += [f"{m.info.code} {escape(_short(m.info.name))}" for m in result.specialties[:3]]
    lines += ["", "<b>Подходящие журналы</b>"]
    for number, m in enumerate(result.journals, 1):
        lines.append(f"{number}. {escape(_short(m.record.title))}\n     ISSN: {', '.join(m.record.issns) or '—'}")
        if m.codes:
            lines[-1] += f" · {', '.join(m.codes)}"
        if m.reasons:
            lines[-1] += f"\n     ближе других: {escape(', '.join(m.reasons[:3]))}"
        elif m.theme:
            lines[-1] += f"\n     тема специальности: {escape(', '.join(m.theme[:3]))}"
        if levels is not None:
            known = next((i for i in m.record.issns if i in levels), None)
            lines[-1] += f" · {level_text(levels[known]) if known else 'БС не ответил'}"
    lines += ["", "Подбор по названиям журналов и специальностей, не по статьям: проверьте тематику на сайте журнала."]
    return "\n".join(lines)


def changes_message(diff, codes) -> str:
    head = f"<b>Перечень ВАК с {diff.since:%d.%m.%Y}</b>" + (f", специальность {' + '.join(codes)}" if codes else "")
    lines = [head, f"Добавлено: {len(diff.new_journals)} · исключено: {len(diff.gone_journals)} · "
                   f"сменились специальности: {len(diff.changed)}"]
    for title, items, mark in (("Добавлены", diff.new_journals, "+"), ("Исключены", diff.gone_journals, "−")):
        if items:
            lines += ["", f"<b>{title}</b>"] + [f"{mark} {escape(_short(c.title))}" for c in items[:15]]
            if len(items) > 15:
                lines.append(f"…и ещё {len(items) - 15}, полный список — на сайте сервиса")
    if diff.empty:
        lines += ["", "Изменений нет."]
    if not diff.complete:
        lines += ["", "По истории текущего выпуска: журналы, которых в нём нет совсем, не видны."]
    return "\n".join(lines)


WATCH_LIMIT = "Можно следить не больше чем за 30 журналами. Уберите лишние через /watching."


def watching_message(items) -> str:
    if not items:
        return "Вы ни за чем не следите. Найдите журнал и нажмите «Следить за журналом»."
    lines = ["<b>Слежу за журналами</b>", "Раз в сутки проверяю Белый список и перечень ВАК.", ""]
    lines += [f"• {escape(title)} ({issn})" for issn, title in items]
    return "\n".join(lines)


def inline_summary(record, level, known: bool) -> str:
    wl = level_text(level) if known else "Белый список не ответил"
    codes = list(dict.fromkeys(s.code for s in record.active()))
    vak = f"ВАК: {', '.join(codes[:20])}" + ("…" if len(codes) > 20 else "") if codes else "ВАК: нет действующих специальностей"
    return f"<b>{escape(_short(record.title))}</b> ({', '.join(record.issns) or 'без ISSN'})\nБС: {wl} · {vak}"


ELIGIBLE_HELP = (
    "Проверю, засчитается ли публикация. Пришлите через точку с запятой:\n"
    "<code>/eligible журнал; когда вышла статья; специальность</code>\n"
    "Например: <code>/eligible 2307-8162; 03.2024; 1.2.2</code>\n"
    "Дата — год, месяц или день; специальность можно не указывать."
)
_VAK_VERDICT = {
    "yes": "✅ Засчитается: журнал был в перечне ВАК",
    "part": "⚠️ Зависит от даты: журнал был в перечне только часть этого периода",
    "other": "❌ Журнал был в перечне, но не по этой специальности",
    "no": "❌ Не засчитается: журнала в этот период не было в перечне",
    "not_listed": "❌ Журнала нет в загруженном перечне ВАК",
    "unknown": "⚠️ Нельзя сказать по данным перечня",
}
_WL_VERDICT = {"in": "был в списке", "part": "в списке только часть периода", "not_yet": "ещё не был в списке",
               "excluded": "уже исключён", "not_in": "нет в списке", "unknown": "сайт РЦНИ не ответил"}


ASK_HELP = ("Спросите обычным языком, бот поймёт тему, коды, уровень и квартиль.\n"
            "Например: <code>/ask статья про обнаружение кибератак в промышленных сетях, уровень не ниже 2, по 2.3.6</code>")


def ask_message(result) -> str:
    q = result.query
    filters = [f"тема: {escape(q.topic) or '—'}"]
    if q.codes:
        filters.append("коды: " + ", ".join(q.codes))
    if q.max_level:
        filters.append("уровень 1" if q.max_level == 1 else f"уровень 1–{q.max_level}")
    elif q.white_list_only:
        filters.append("в Белом списке")
    if q.max_quartile:
        filters.append("Q1" if q.max_quartile == 1 else f"Q1–Q{q.max_quartile}")
    lines = ["<b>Понял так:</b> " + "; ".join(filters)]
    if q.note:
        lines.append(escape(q.note))
    if result.short:
        return "\n".join(lines + ["", SHORT_ABSTRACT])
    lines.append("")
    if not result.rows:
        lines.append("Под все условия журналов не нашлось. Попробуйте ослабить условия.")
    for n, row in enumerate(result.rows[:10], 1):
        record = row.match.record
        level = ""
        if row.level not in ("unknown", None) and row.level.level and not row.level.excluded:
            level = f", уровень {row.level.level}"
        quartile = f", {row.quartile}" if row.quartile else ""
        lines.append(f"{n}. {escape(_short(record.title))} — {', '.join(record.issns) or 'без ISSN'}{level}{quartile}")
    if result.unknown:
        lines += ["", f"Не проверено журналов без сохранённого ответа РЦНИ: {result.unknown}."]
    return "\n".join(lines)


APP_OPEN = "Приложение с вкладками: журнал, рейтинг по специальности, «Засчитается?» и подбор."
APP_NO_URL = ("Приложение внутри Telegram не настроено: впишите в .env адрес сервиса в WEBAPP_URL. "
              "Пока можно пользоваться командами бота.")
APP_NOT_HTTPS = ("Telegram открывает приложения только по https, а в WEBAPP_URL адрес без него. "
                 "Для показа подойдёт туннель вроде cloudflared или ngrok.")
ORCID_HELP = (
    "Проверю все статьи автора из открытого профиля ORCID на дату их выхода. Пришлите:\n"
    "<code>/orcid 0000-0002-1825-0097 1.2.2</code>\n"
    "Специальность можно не указывать. В ORCID уходит только идентификатор."
)
ORCID_NOT_FOUND = "Профиля с таким ORCID нет."
ORCID_DOWN = "ORCID сейчас не отвечает. Попробуйте через минуту."
_VAK_MARK = {"yes": "✅", "part": "⚠️", "unknown": "❔", "other": "❌", "no": "❌", "not_listed": "❌"}
_VAK_SHORT = {"yes": "засчитается", "part": "часть периода", "other": "не по этой специальности",
              "no": "не было в перечне", "not_listed": "нет в перечне", "unknown": "нет данных"}
MAX_PORTFOLIO_LINES = 20


def portfolio_message(orcid: str, result, codes, as_of) -> str:
    """Итог и по строке на статью; длинный профиль обрезается — Telegram не примет больше 4096 знаков."""
    by = f" по {' + '.join(codes)}" if codes else ""
    lines = [f"<b>ORCID {orcid}</b>{by}", f"Засчитываются: {result.counted} из {result.total}"
             + (f", под вопросом: {result.partly}" if result.partly else "")]
    if result.skipped:
        lines.append(f"Не статей в журналах пропущено: {result.skipped}")
    lines.append("")
    for row in result.rows[:MAX_PORTFOLIO_LINES]:
        journal = row.record.title if row.record else (row.work.journal or ", ".join(row.work.issns))
        when = row.period.label if row.period else "без даты"
        status = row.vak.status if row.vak else "unknown"
        wl = f"; БС: уровень {row.wl.level}" if row.wl and row.wl.level else ""
        lines.append(f"{_VAK_MARK[status]} {escape(_short(row.work.title))} — {escape(_short(journal or 'журнал не указан'))}, "
                     f"{when}: {_VAK_SHORT[status]}{wl}")
    if result.total > MAX_PORTFOLIO_LINES:
        lines.append(f"…и ещё {result.total - MAX_PORTFOLIO_LINES}: полный список — на сайте, вкладка «Засчитается?».")
    lines += ["", f"По перечню на {as_of:%d.%m.%Y}. Окончательно решает диссертационный совет."]
    return "\n".join(lines)


def eligible_message(title: str, period, codes, vak, wl, as_of) -> str:
    head = f"<b>{escape(_short(title))}</b> · {period.label}" + (f" · {' + '.join(codes)}" if codes else "")
    lines = [head, "", _VAK_VERDICT[vak.status]]
    if vak.note:
        lines.append(escape(vak.note))
    if vak.codes_then:
        lines.append("Специальности журнала тогда: " + ", ".join(vak.codes_then[:25]))
    for s in vak.periods:
        start = f"{s.start:%d.%m.%Y}" if s.start else "?"
        lines.append(f"• {s.code}: с {start}" + (f" по {s.end:%d.%m.%Y}" if s.end else ""))
    level = f", уровень {wl.level} ({wl.level_year})" if wl.level else ""
    lines += ["", f"Белый список: {_WL_VERDICT[wl.status]}{level}"]
    if wl.note:
        lines.append(escape(wl.note))
    lines += ["", f"По перечню на {as_of:%d.%m.%Y}. Окончательно решает диссертационный совет."]
    return "\n".join(lines)


def level_text(level) -> str:
    if level is None:
        return "нет в БС"
    if level.excluded:
        return "исключён"
    return f"уровень {level.level}" if level.level else "в БС, без уровня"


def card_message(card: Card, vak: VakRecord | None = None) -> str:
    lines = [f"🕘 Сайт РЦНИ не отвечает, показаны данные на {card.saved_on}", ""] if card.saved_on else []
    lines += [
        f"<b>{escape(card.title)}</b>",
        f"ISSN: {', '.join(card.issns) or '—'}",
        "",
        f"{'✅' if card.in_list else '❌'} {card_status(card)}",
    ]
    if card.level:
        # У исключённого журнала API продолжает отдавать прежний уровень.
        label = "Уровень" if card.in_list else "Уровень до исключения"
        lines.append(f"{label}: <b>{card.level}</b> (список {card.level_year})")
    best = card.best_quartiles
    if best:
        lines.append("Квартиль: " + ", ".join(
            f"<b>{escape(q.value)}</b> {escape(q.source)} {q.year}" for q in best))
    else:
        lines.append("Квартиль: не присвоен")
    lines.append(f"Перечень ВАК: {'да' if card.in_vak else 'нет отметки'}")
    if card.included:
        lines.append(f"Дата включения: {card.included}")
    if card.countries:
        lines.append(f"Страна: {escape(card.countries)}")
    if card.languages:
        lines.append(f"Язык: {escape(card.languages)}")
    if card.indexes:
        lines.append(f"Базы: {escape(', '.join(card.indexes))}")
    if card.notice:
        lines += ["", f"⚠️ {escape(card.notice)}"]
    if vak:
        lines += ["", specialties_line(vak)]
    lines += ["", f'<a href="{card.url}">Карточка на сайте РЦНИ</a>']
    return "\n".join(lines)


def search_message(query: str, result: SearchResult, shown: int) -> str:
    if not result.hits:
        return (
            f"❌ «{escape(_short(query))}» в Белом списке не найден.\n"
            "Проверьте написание или пришлите ISSN: он надёжнее названия."
        )
    if result.total > shown:
        return f"Найдено журналов: {result.total}, показаны первые {shown}. Выберите нужный:"
    return "Точного совпадения нет. Выберите журнал:"


def page_hits(hits: list[VakHit], page: int) -> list[VakHit]:
    return hits[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]


def page_count(total: int) -> int:
    return max(1, -(-total // PAGE_SIZE))


def vak_message(code: str, hits: list[VakHit], page: int, as_of, levels: dict | None = None) -> str:
    if not hits:
        return f"В перечне ВАК нет журналов по специальности {code}. Проверьте код."
    page = min(max(page, 1), page_count(len(hits)))
    first = (page - 1) * PAGE_SIZE
    lines = [f"<b>Перечень ВАК, специальность {code}</b>", f"Журналов: {len(hits)}"]
    if as_of:
        lines.append(f"По состоянию на {as_of:%d.%m.%Y}")
    lines.append("")
    for number, hit in enumerate(hits[first : first + PAGE_SIZE], first + 1):
        lines.append(f"{number}. {escape(_short(hit.title))}\n     ISSN: {', '.join(hit.issns) or '—'}")
        if levels is not None:
            known = next((i for i in hit.issns if i in levels), None)
            lines[-1] += f" · {level_text(levels[known]) if known else 'БС не ответил'}"
    return "\n".join(lines)
