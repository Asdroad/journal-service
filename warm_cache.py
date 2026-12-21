"""Сохранить ответы РЦНИ заранее, чтобы показ работал и без сети.

    python warm_cache.py                  журналы по 1.2.2 и примеры из задания
    python warm_cache.py 2.3.5 5.2.4      журналы по этим специальностям
    python warm_cache.py --issn 2307-8162 отдельные журналы
    python warm_cache.py --quartiles      уровни и квартили всех журналов перечня (около получаса)

Запросы идут по одному с паузой: сайт чужой, а торопиться тут некуда.
"""

import argparse
import shutil
import sys
import time

from journals.vak import VakList, VakNotLoaded, parse_codes
from journals.whitelist import DEFAULT_CACHE, SourceUnavailable, WhitelistClient

EXAMPLES = ["2307-8162", "2713-1734", "International Journal of Open Information Technologies",
            "System Analysis & Mathematical Modeling"]
PAUSE = 0.5
# Кэш растёт примерно на 30 МБ за весь перечень; запас — чтобы не забить диск под ноль.
MIN_FREE = 300 * 1024 * 1024
FAILURES_IN_ROW = 10


def warm_quartiles(index, client, pause=PAUSE, log=print,
                   free_bytes=lambda: shutil.disk_usage(DEFAULT_CACHE.parent).free) -> dict:
    """Уровень Белого списка каждого журнала перечня, а у вошедших — страница квартилей.
    Карточку целиком не берём: для квартилей она не нужна, а места занимает втрое больше."""
    records = [r for r in index.records if r.active() and r.issns]
    counts = {"в Белом списке": 0, "нет в Белом списке": 0, "не ответил сайт": 0}
    failed_in_row = 0
    for number, record in enumerate(records, 1):
        if free_bytes() < MIN_FREE:
            counts["остановлено"] = "мало места на диске"
            break
        started = time.monotonic()
        try:
            # Сначала сохранённое, любой давности: прерванный сбор должен продолжаться, а не
            # начинаться заново, когда ответы старше шести часов.
            level = client.cached_level(record.issns[0])
            if level == "unknown":
                level = client.level(record.issns[0])
            if level and client.cached_quartiles(level.id) is None:
                client.quartiles(level.id)
            counts["в Белом списке" if level else "нет в Белом списке"] += 1
            failed_in_row = 0
        except SourceUnavailable:
            counts["не ответил сайт"] += 1
            failed_in_row += 1
            if failed_in_row >= FAILURES_IN_ROW:
                counts["остановлено"] = "сайт РЦНИ не отвечает"
                break
        log(f"\r{number} из {len(records)}", end="", flush=True)
        # Сохранённый ответ приходит мгновенно: паузу держим только после настоящего запроса.
        if time.monotonic() - started > 0.05:
            time.sleep(pause)
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("codes", nargs="*", help="коды специальностей")
    parser.add_argument("--issn", nargs="*", default=[], help="отдельные ISSN")
    parser.add_argument("--quartiles", action="store_true", help="уровни и квартили всего перечня")
    args = parser.parse_args()

    if args.quartiles:
        counts = warm_quartiles(VakList().index, WhitelistClient(cache_path=DEFAULT_CACHE))
        print("\n" + "; ".join(f"{k}: {v}" for k, v in counts.items()) + ".")
        return 1 if "остановлено" in counts else 0

    codes = parse_codes(" ".join(args.codes)) if args.codes else ["1.2.2"]
    if args.codes and not codes:
        print("Не понял коды специальностей. Пример: python warm_cache.py 1.2.2 2.3.5", file=sys.stderr)
        return 1
    queries = list(dict.fromkeys(EXAMPLES + args.issn))
    try:
        index = VakList().index
        for code in codes:
            queries += [h.issns[0] for h in index.by_codes([code]) if h.issns]
    except VakNotLoaded:
        print("Перечень ВАК не загружен: беру только примеры и --issn.")
    queries = list(dict.fromkeys(queries))

    client = WhitelistClient(cache_path=DEFAULT_CACHE)
    saved = missing = failed = 0
    for number, query in enumerate(queries, 1):
        try:
            card, _ = client.lookup(query)
            saved += card is not None
            missing += card is None
        except SourceUnavailable:
            failed += 1
            if failed >= 3 and saved == 0:
                print("\nСайт РЦНИ не отвечает. Попробуйте позже.", file=sys.stderr)
                return 1
        print(f"\r{number} из {len(queries)}", end="", flush=True)
        time.sleep(PAUSE)
    print(f"\nСохранено карточек: {saved}; нет в Белом списке: {missing}; не ответил сайт: {failed}.")
    print(f"Файл: {DEFAULT_CACHE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
