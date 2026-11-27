import csv
import io

from .vak import VakHit


def _safe(cell: str) -> str:
    # Excel выполняет ячейку, начинающуюся с этих знаков, как формулу.
    return "'" + cell if cell[:1] in ("=", "+", "-", "@") else cell


def vak_csv(hits: list[VakHit]) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    writer.writerow(["Название", "ISSN", "Специальность", "В перечне с"])
    for hit in hits:
        since = f"{hit.since:%d.%m.%Y}" if hit.since else ""
        writer.writerow([_safe(hit.title), ", ".join(hit.issns), _safe(hit.specialty), since])
    # BOM и «;» — чтобы русский Excel открыл файл без мастера импорта.
    return out.getvalue().encode("utf-8-sig")


def check_csv(rows) -> bytes:
    from .messages import IN_YEAR

    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    writer.writerow(["Источник", "Журнал", "ISSN", "Год", "В перечне ВАК в год публикации",
                     "В перечне сейчас", "Подходит под специальность"])
    flag = {True: "да", False: "нет", None: ""}
    for r in rows:
        title = r.record.title if r.record else ""
        writer.writerow([_safe(r.line), _safe(title) + ("" if r.sure else " (предположительно)"),
                         r.issn or "", r.year or "", IN_YEAR[r.in_year] if r.record else "",
                         flag[r.in_vak_now] if r.record else "не найден", flag[r.fits]])
    return out.getvalue().encode("utf-8-sig")
