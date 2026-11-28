from datetime import date

import pytest

from journals import vak
from journals.overlap import neighbors, top_pairs

TODAY = date(2026, 11, 25)
M, P, S, R = ("1.2.2. Моделирование (технические науки)", "2.3.5. Программное обеспечение (технические науки)",
              "2.3.1. Системный анализ (технические науки)", "5.2.3. Региональная экономика (экономические науки)")
ROWS = [
    ["1.", "A", "1111-1111", f"{M},\n{P}", "с 01.02.2022"],
    ["2.", "B", "2222-2222", f"{M},\n{P},\n{S}", "с 01.02.2022"],
    ["3.", "C", "3333-3333", f"{M},\n{S}", "с 01.02.2022"],
    ["4.", "D", "4444-4444", P, "с 01.02.2022"],
    ["5.", "E", "5555-5555", f"{M},\n{R}", "с 01.02.2022\nпо 10.04.2023"],
]


@pytest.fixture
def index(tmp_path):
    vak.save(vak.parse_rows(ROWS), date(2026, 11, 2), tmp_path / "v.sqlite")
    return vak.VakList(tmp_path / "v.sqlite").index


def test_neighbors_count_only_active_journals(index):
    found = neighbors(index, "1.2.2", today=TODAY)
    assert found.total == 3
    assert [(n.code, n.shared) for n in found.items] == [("2.3.1", 2), ("2.3.5", 2)]
    # Истёкшая запись журнала E не связывает 1.2.2 с экономикой.
    assert "5.2.3" not in [n.code for n in found.items]


def test_share_is_relative_to_the_chosen_specialty(index):
    first = neighbors(index, "1.2.2", today=TODAY).items[0]
    assert first.share == pytest.approx(2 / 3) and first.name == "Системный анализ"
    # И наоборот: у 2.3.5 три журнала, из них два общих с 1.2.2.
    back = neighbors(index, "2.3.5", today=TODAY)
    assert back.total == 3 and back.items[0].code == "1.2.2"


def test_limit_and_unknown_code(index):
    assert len(neighbors(index, "1.2.2", limit=1, today=TODAY).items) == 1
    assert neighbors(index, "9.9.9", today=TODAY) is None


def test_top_pairs_across_the_list(index):
    pairs = top_pairs(index, today=TODAY)
    assert [(a, b, n) for a, b, n in pairs][:2] == [("1.2.2", "2.3.1", 2), ("1.2.2", "2.3.5", 2)]
    assert ("2.3.1", "2.3.5", 1) in pairs


def test_radial_layout_starts_at_the_top_and_scales_lines(index):
    from journals.overlap import radial

    nodes = radial(neighbors(index, "1.2.2", today=TODAY))
    assert (nodes[0].x, nodes[0].y) == (180, 45)
    assert nodes[0].width == 8 and all(1.5 <= n.width <= 8 for n in nodes)


def test_overlap_page(tmp_path):
    from test_interfaces import FakeWhitelist
    from web import create_app

    vak.save(vak.parse_rows(ROWS), date(2026, 11, 2), tmp_path / "w.sqlite")
    client = create_app(FakeWhitelist(), vak.VakList(tmp_path / "w.sqlite")).test_client()
    page = client.get("/overlap?code=1.2.2").text
    assert "1.2.2 Моделирование" in page and "/overlap?code=2.3.1" in page and "code=1.2.2%2B2.3.1" in page
    assert "нет" in client.get("/overlap?code=9.9.9").text
    assert "Самые тесные пары" in client.get("/overlap").text
