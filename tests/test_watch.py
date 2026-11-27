from datetime import date

import pytest

from journals import vak
from journals.watch import MAX_PER_CHAT, State, Watchlist, check_all, describe_change
from journals.whitelist import Level

ROWS = [["1.", "Журнал", "2307-8162", "1.2.2. Моделирование (технические науки)", "с 01.02.2022"]]


class Levels:
    def __init__(self, answer):
        self.answer = answer

    def levels(self, issns):
        return {i: self.answer for i in issns} if self.answer != "down" else {}


@pytest.fixture
def watch(tmp_path):
    return Watchlist(tmp_path / "s.sqlite")


@pytest.fixture
def index(tmp_path):
    vak.save(vak.parse_rows(ROWS), date(2026, 11, 2), tmp_path / "v.sqlite")
    return vak.VakList(tmp_path / "v.sqlite").index


@pytest.mark.parametrize("old, new, expected", [
    (State("4", ("1.2.2",)), State("исключён", ("1.2.2",)), "Исключён из Белого списка"),
    (State("4", ("1.2.2",)), State("2", ("1.2.2",)), "Уровень в Белом списке: 4 → 2"),
    (State("нет", ("1.2.2",)), State("3", ("1.2.2",)), "Появился в Белом списке, уровень 3"),
    (State("4", ("1.2.2",)), State("4", ("1.2.2", "2.3.5")), "добавлены специальности: 2.3.5"),
    (State("4", ("1.2.2",)), State("4", ()), "Больше нет действующих специальностей"),
    (State("4", ()), State("4", ("1.2.2",)), "Вошёл в перечень ВАК: 1.2.2"),
])
def test_change_texts(old, new, expected):
    assert expected in describe_change("Журнал", old, new)


def test_no_change_no_message():
    assert describe_change("Журнал", State("4", ("1.2.2",)), State("4", ("1.2.2",))) is None


def test_unknown_level_is_not_a_change():
    assert describe_change("Журнал", State("4", ()), State(None, ())) is None


def test_subscriptions(watch):
    assert watch.add(1, "2307-8162", "Журнал") and watch.add(2, "2307-8162", "Журнал")
    assert watch.watched() == {"2307-8162": ("Журнал", [1, 2])}
    watch.remove(1, "2307-8162")
    assert watch.of_chat(1) == [] and watch.of_chat(2) == [("2307-8162", "Журнал")]


def test_limit_per_chat(watch):
    for n in range(MAX_PER_CHAT):
        assert watch.add(1, f"{n:04d}-0000", "x")
    assert not watch.add(1, "9999-9999", "x")
    assert watch.add(1, "0000-0000", "x")  # переподписка на тот же журнал не считается новой


def test_first_check_only_remembers(watch, index):
    watch.add(1, "2307-8162", "Журнал")
    assert check_all(watch, index, Levels(Level(1, 4, 2025, None))) == []
    assert watch.state("2307-8162") == State("4", ("1.2.2",))


def test_exclusion_is_reported_to_every_subscriber(watch, index):
    watch.add(1, "2307-8162", "Журнал")
    watch.add(2, "2307-8162", "Журнал")
    check_all(watch, index, Levels(Level(1, 4, 2025, None)))
    sent = check_all(watch, index, Levels(Level(1, 4, 2025, "01.12.2026")))
    assert [chat for chat, _ in sent] == [1, 2] and "Исключён" in sent[0][1]
    assert check_all(watch, index, Levels(Level(1, 4, 2025, "01.12.2026"))) == []


def test_dead_site_keeps_old_level(watch, index):
    watch.add(1, "2307-8162", "Журнал")
    check_all(watch, index, Levels(Level(1, 4, 2025, None)))
    assert check_all(watch, index, Levels("down")) == []
    assert watch.state("2307-8162").whitelist == "4"
    assert check_all(watch, index, Levels(Level(1, 4, 2025, None))) == []


def test_new_vak_release_is_noticed(watch, index, tmp_path):
    watch.add(1, "2307-8162", "Журнал")
    check_all(watch, index, Levels(None))
    vak.save(vak.parse_rows([ROWS[0][:3] + ["1.2.2. М (технические науки)", "с 01.02.2022\nпо 01.11.2026"]]),
             date(2026, 11, 2), tmp_path / "v2.sqlite")
    sent = check_all(watch, vak.VakList(tmp_path / "v2.sqlite").index, Levels(None))
    assert "Больше нет действующих специальностей" in sent[0][1]
