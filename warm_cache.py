"""Сохранить ответы РЦНИ заранее, чтобы показ работал и без сети.

    python warm_cache.py                  журналы по 1.2.2 и примеры из задания
    python warm_cache.py 2.3.5 5.2.4      журналы по этим специальностям
    python warm_cache.py --issn 2307-8162 отдельные журналы

Запросы идут по одному с паузой: сайт чужой, а торопиться тут некуда.
"""

import argparse
import sys
import time

from journals.vak import VakList, VakNotLoaded, parse_codes
from journals.whitelist import DEFAULT_CACHE, SourceUnavailable, WhitelistClient

EXAMPLES = ["2307-8162", "2713-1734", "International Journal of Open Information Technologies",
            "System Analysis & Mathematical Modeling"]
PAUSE = 0.5


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("codes", nargs="*", help="коды специальностей")
    parser.add_argument("--issn", nargs="*", default=[], help="отдельные ISSN")
    args = parser.parse_args()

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
