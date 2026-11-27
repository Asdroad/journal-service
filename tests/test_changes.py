from datetime import date

import pytest

from journals import vak
from journals.changes import compare, since_date

OLD = [
    ["1.", "Остался", "1111-1111", "1.2.2. Моделирование (технические науки)", "с 01.02.2022"],
    ["2.", "Ушёл", "2222-2222", "1.2.2. Моделирование (технические науки)", "с 01.02.2022"],
    ["3.", "Расширился", "3333-3333", "1.2.2. Моделирование (технические науки)", "с 01.02.2022"],
    ["4.", "Старое имя", "4444-4444", "2.3.5. ПО (технические науки)", "с 01.02.2022"],
    ["5.", "Сменил ISSN", "5555-5555", "2.3.5. ПО (технические науки)", "с 01.02.2022"],
]
NEW = [
    ["1.", "Остался", "1111-1111", "1.2.2. Моделирование (технические науки)", "с 01.02.2022"],
    ["2.", "Расширился", "3333-3333", "1.2.2. Моделирование (технические науки),\n2.3.5. ПО (технические науки)", "с 01.02.2022"],
    ["3.", "Новое имя", "4444-4444", "2.3.5. ПО (технические науки)", "с 01.02.2022"],
    ["4.", "Новичок", "6666-6666", "1.2.2. Моделирование (технические науки)", "с 01.10.2026"],
    ["5.", "Сменил ISSN", "5555-0000", "2.3.5. ПО (технические науки)", "с 01.02.2022"],
]


def index(rows, tmp_path, name, as_of):
    vak.save(vak.parse_rows(rows), as_of, tmp_path / name)
    return vak.VakList(tmp_path / name).index


@pytest.fixture
def diff(tmp_path):
    old = index(OLD, tmp_path, "old.sqlite", date(2026, 2, 11))
    new = index(NEW, tmp_path, "new.sqlite", date(2026, 11, 2))
    return compare(old, old.as_of, new, new.as_of)


def titles(items):
    return [c.title for c in items]


def test_new_and_gone(diff):
    assert titles(diff.new_journals) == ["Новичок"] and titles(diff.gone_journals) == ["Ушёл"]


def test_specialty_added(diff):
    change, = diff.changed
    assert change.title == "Расширился" and change.added == ["2.3.5"] and change.removed == []


def test_rename_is_tracked_by_issn(diff):
    renamed, = diff.renamed
    assert (renamed.old_title, renamed.title) == ("Старое имя", "Новое имя")


def test_same_title_with_new_issn_is_not_new(diff):
    assert "Сменил ISSN" not in titles(diff.new_journals + diff.gone_journals)


def test_filter_by_code(tmp_path):
    old = index(OLD, tmp_path, "old.sqlite", date(2026, 2, 11))
    new = index(NEW, tmp_path, "new.sqlite", date(2026, 11, 2))
    by_code = compare(old, old.as_of, new, new.as_of, ["2.3.5"])
    # Для 2.3.5 «Расширился» — новый журнал, а не сменивший специальности.
    assert titles(by_code.new_journals) == ["Расширился"] and by_code.gone_journals == []


def test_history_of_one_release(tmp_path):
    rows = NEW + [["6.", "Закрыт", "7777-7777", "1.2.2. Моделирование (технические науки)", "с 01.02.2022\nпо 01.06.2026"]]
    ix = index(rows, tmp_path, "one.sqlite", date(2026, 11, 2))
    changes = since_date(ix, date(2026, 1, 1))
    assert titles(changes.new_journals) == ["Новичок"] and titles(changes.gone_journals) == ["Закрыт"]
    assert changes.complete is False and changes.renamed == []


def test_nothing_changed(tmp_path):
    ix = index(OLD, tmp_path, "same.sqlite", date(2026, 2, 11))
    assert compare(ix, ix.as_of, ix, ix.as_of).empty


def test_release_is_archived_before_replacement(tmp_path):
    db = tmp_path / "vak.sqlite"
    assert vak.archive_current(db, tmp_path / "rel") is None
    vak.save(vak.parse_rows(OLD), date(2026, 2, 11), db)
    saved = vak.archive_current(db, tmp_path / "rel")
    assert saved.name == "vak_2026-02-11.sqlite" and vak.list_releases(tmp_path / "rel") == [saved]


def test_web_page(tmp_path, monkeypatch):
    from test_interfaces import FakeWhitelist
    from web import create_app
    rows = NEW + [["6.", "Закрыт", "7777-7777", "1.2.2. Моделирование (технические науки)", "с 01.02.2022\nпо 01.06.2026"]]
    vak.save(vak.parse_rows(rows), date(2026, 11, 2), tmp_path / "v.sqlite")
    monkeypatch.setattr(vak, "RELEASES", tmp_path / "rel")
    client = create_app(FakeWhitelist(), vak.VakList(tmp_path / "v.sqlite")).test_client()
    page = client.get("/changes?months=12").text
    assert "Новичок" in page and "Закрыт" in page and "внутри текущего выпуска" in page
    assert "Новичок" not in client.get("/changes?months=12&code=2.3.5").text
    assert client.get("/changes?months=999").status_code == 200


def test_web_compares_with_saved_release(tmp_path, monkeypatch):
    from test_interfaces import FakeWhitelist
    from web import create_app
    import web
    vak.save(vak.parse_rows(OLD), date(2026, 2, 11), tmp_path / "v.sqlite")
    rel = tmp_path / "rel"
    vak.archive_current(tmp_path / "v.sqlite", rel)
    vak.save(vak.parse_rows(NEW), date(2026, 11, 2), tmp_path / "v.sqlite")
    monkeypatch.setattr(web, "list_releases", lambda: vak.list_releases(rel), raising=False)
    monkeypatch.setattr(vak, "RELEASES", rel)
    import journals.vak as jv
    monkeypatch.setattr(jv, "list_releases", lambda releases=rel: sorted(rel.glob("vak_*.sqlite")))
    page = create_app(FakeWhitelist(), vak.VakList(tmp_path / "v.sqlite")).test_client().get("/changes?release=2026-02-11").text
    assert "Ушёл" in page and "Старое имя" in page and "внутри текущего выпуска" not in page


def test_bot_command():
    from journals import messages
    from journals.changes import since_date
    import tempfile, pathlib
    with tempfile.TemporaryDirectory() as d:
        ix = index(NEW, pathlib.Path(d), "b.sqlite", date(2026, 11, 2))
        text = messages.changes_message(since_date(ix, date(2026, 1, 1)), [])
    assert "+ Новичок" in text and "Добавлено: 1" in text and "По истории" in text
