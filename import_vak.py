"""Загрузить официальный PDF перечня ВАК: python import_vak.py перечень.pdf"""

import argparse
import sys
from pathlib import Path

from journals import vak


def progress(page: int, total: int) -> None:
    if page % 10 == 0 or page == total:
        print(f"\rстраница {page} из {total}", end="", flush=True)


def print_changes(previous) -> None:
    from journals.changes import compare

    old, new = vak.VakList(previous).index, vak.VakList().index
    diff = compare(old, old.as_of, new, new.as_of)
    print(f"\nПо сравнению с выпуском на {old.as_of:%d.%m.%Y}:")
    print(f"  новых журналов: {len(diff.new_journals)}, исключено: {len(diff.gone_journals)}, "
          f"сменились специальности: {len(diff.changed)}, переименовано: {len(diff.renamed)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    args = parser.parse_args()
    if not args.pdf.exists():
        print(f"Файл не найден: {args.pdf}", file=sys.stderr)
        return 1
    try:
        journals, as_of = vak.read_pdf(args.pdf, progress)
    except vak.VakFormatError as error:
        print(f"\nНе загружено: {error}", file=sys.stderr)
        return 1
    missing = vak.missing_numbers(journals)
    if missing:
        print(f"\nНе загружено: при разборе потеряны журналы №№ {missing[:20]}", file=sys.stderr)
        return 1
    previous = vak.archive_current()
    vak.save(journals, as_of)
    if previous:
        print_changes(previous)
    print(f"\nЖурналов: {len(journals)}; по состоянию на: {as_of or 'дата не найдена'}")
    # Эти числа — самопроверка разбора: при смене формата PDF они заметно вырастут.
    print("без ISSN:", sum(not j.issns for j in journals))
    print("без специальностей:", sum(not j.specialties for j in journals))
    specialties = [s for j in journals for s in j.specialties]
    print("записей о специальностях:", len(specialties))
    print("с неразборчивой датой:", sum(s.start is None for s in specialties))
    return 0


if __name__ == "__main__":
    sys.exit(main())
