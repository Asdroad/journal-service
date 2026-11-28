"""Собрать векторы для смыслового слоя подбора: python build_embeddings.py

Нужен пакет fastembed (make embeddings ставит его сам). Модель ~0,22 ГБ скачивается один раз
в data/models, дальше всё считается на этом компьютере — около 20 минут на весь перечень.
Пересобирать после нового выпуска перечня или после make openalex.
"""

import sys

from journals.openalex import load_titles
from journals.semantic import DEFAULT_PATH, build, fastembed_model
from journals.vak import VakList, VakNotLoaded


def main() -> int:
    embed = fastembed_model()
    if embed is None:
        print("Нет пакета fastembed: pip install -r requirements-semantic.txt", file=sys.stderr)
        return 1
    try:
        index = VakList().index
    except VakNotLoaded:
        print("Перечень ВАК не загружен: сначала make import PDF=…", file=sys.stderr)
        return 1
    count = build(index, load_titles(), embed,
                  progress=lambda done, total: print(f"\r{done} из {total} текстов", end="", flush=True))
    print(f"\nГотово: {count} журналов, файл {DEFAULT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
