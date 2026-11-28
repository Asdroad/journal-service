"""Пересечения специальностей: сколько действующих журналов перечня ВАК у них общие.

Полезно тем, кто пишет на стыке областей: журнал из пересечения засчитывается по обеим.
"""

import math
from collections import Counter
from dataclasses import dataclass
from datetime import date
from itertools import combinations

from .vak import VakIndex


@dataclass(frozen=True)
class Neighbor:
    code: str
    name: str
    shared: int
    share: float  # доля журналов выбранной специальности


@dataclass(frozen=True)
class Neighbors:
    code: str
    name: str
    total: int
    items: list[Neighbor]


def _active_codes(index: VakIndex, today: date | None) -> list[set[str]]:
    return [{s.code for s in record.active(today)} for record in index.records]


def neighbors(index: VakIndex, code: str, limit: int = 12, today: date | None = None) -> Neighbors | None:
    names = {i.code: i.name for i in index.directory(today)}
    if code not in names:
        return None
    sets = [codes for codes in _active_codes(index, today) if code in codes]
    counts = Counter(c for codes in sets for c in codes if c != code)
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], [int(n) for n in kv[0].split(".")]))[:limit]
    items = [Neighbor(c, names.get(c, ""), n, n / len(sets)) for c, n in ranked]
    return Neighbors(code, names[code], len(sets), items)


def top_pairs(index: VakIndex, limit: int = 15, today: date | None = None) -> list[tuple[str, str, int]]:
    """Пары специальностей с наибольшим числом общих журналов по всему перечню."""
    counts = Counter()
    for codes in _active_codes(index, today):
        counts.update(combinations(sorted(codes, key=lambda c: [int(n) for n in c.split(".")]), 2))
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return [(a, b, n) for (a, b), n in ranked[:limit]]


@dataclass(frozen=True)
class Node:
    neighbor: Neighbor
    x: float
    y: float
    width: float  # толщина связи


def radial(found: Neighbors, size: int = 360, radius: int = 135) -> list[Node]:
    """Раскладка «звездой»: выбранная специальность в центре, соседи по кругу по убыванию,
    начиная сверху по часовой стрелке. Без физики, чтобы картинка не прыгала между запросами."""
    if not found.items:
        return []
    top = found.items[0].shared
    nodes = []
    for i, n in enumerate(found.items):
        angle = -math.pi / 2 + 2 * math.pi * i / len(found.items)
        nodes.append(Node(n, round(size / 2 + radius * math.cos(angle), 1),
                          round(size / 2 + radius * math.sin(angle), 1),
                          round(1.5 + 6.5 * n.shared / top, 1)))
    return nodes
