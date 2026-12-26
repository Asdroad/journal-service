import json
from datetime import date
from types import SimpleNamespace

import pytest

from journals import vak
from journals.ask import Query, answer, parse, parse_rules, parse_with_claude
from journals.whitelist import Level, Quartile
from test_matching import AI, ROWS

KNOWN = {"1.2.1", "3.1.6", "5.2.4", "5.1.4", "1.6.4", "2.3.6"}


@pytest.fixture
def index(tmp_path):
    vak.save(vak.parse_rows(ROWS), date(2026, 11, 2), tmp_path / "v.sqlite")
    return vak.VakList(tmp_path / "v.sqlite").index


@pytest.mark.parametrize("text, codes, level, quartile, white", [
    ("куда подать статью про защиту сетей, уровень не ниже 2, по 2.3.6", ["2.3.6"], 2, None, True),
    ("нейросети в медицине, журналы первого или второго уровня", [], 2, None, True),
    ("онкология уровня 1", [], 1, None, True),
    ("финансы, Q1 или Q2, 5.2.4 и 5.1.4", ["5.2.4", "5.1.4"], None, 2, False),
    ("минералогия, квартиль не ниже 3, в белом списке", [], None, 3, True),
    ("просто про искусственный интеллект", [], None, None, False),
])
def test_rules(text, codes, level, quartile, white):
    q = parse_rules(text)
    assert (q.codes, q.max_level, q.max_quartile, q.white_list_only) == (codes, level, quartile, white)


def test_rules_leave_the_topic_without_filters():
    q = parse_rules("куда подать статью про защиту сетей, уровень не ниже 2, по 2.3.6")
    assert "защиту сетей" in q.topic and "2.3.6" not in q.topic and "ниже" not in q.topic


def test_topic_drops_the_question_words():
    q = parse_rules("Куда подать статью про обнаружение кибератак в промышленных сетях, уровень не ниже 2, по 2.3.6?")
    assert q.topic == "обнаружение кибератак в промышленных сетях"


class Cache:
    def __init__(self, saved, quartiles=None):
        self.saved, self.quartiles, self.asked = saved, quartiles or {}, []

    def cached_level(self, issn):
        return self.saved.get(issn, "unknown")

    def cached_quartiles(self, journal_id):
        return self.quartiles.get(journal_id)

    def levels(self, issns):
        self.asked.append(list(issns))
        return {}


def titles(result):
    return [row.match.record.title for row in result.rows]


def test_answer_filters_by_level(index):
    cache = Cache({"1111-1111": Level(1, 3, 2025, None), "2222-2222": Level(2, 1, 2025, None)})
    result = answer(Query(AI, max_level=2, white_list_only=True), index, cache)
    assert titles(result) == ["Вестник университета"] and result.rejected == 1


def test_journal_without_saved_answer_is_counted_not_hidden(index):
    cache = Cache({"2222-2222": Level(2, 1, 2025, None)})
    result = answer(Query(AI, max_level=2, white_list_only=True), index, cache)
    assert titles(result) == ["Вестник университета"] and result.unknown == 1
    assert cache.asked == [["1111-1111"]]  # неизвестный уровень спрошен у РЦНИ


def test_answer_filters_by_quartile(index):
    cache = Cache({"1111-1111": Level(1, 3, 2025, None), "2222-2222": Level(2, 1, 2025, None)},
                  {1: [Quartile("SJR", "AI", 2025, "Q1")], 2: [Quartile("SJR", "X", 2025, "Q3")]})
    result = answer(Query(AI, max_quartile=2), index, cache)
    assert titles(result) == ["Искусственный интеллект и нейронные сети"]
    assert result.rows[0].quartile == "Q1"


def test_answer_without_filters_is_plain_matching(index):
    result = answer(Query(AI), index, Cache({}))
    assert titles(result)[0] == "Искусственный интеллект и нейронные сети" and result.unknown == 0


def test_short_topic_is_reported(index):
    assert answer(Query("сети"), index, Cache({})).short


class FakeClaude:
    """Подставной клиент: ничего не отправляет, только запоминает запрос."""

    def __init__(self, payload=None, stop="end_turn", error=None):
        self.payload, self.stop, self.error, self.sent = payload, stop, error, []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.sent.append(kwargs)
        if self.error:
            raise self.error
        text = SimpleNamespace(type="text", text=json.dumps(self.payload, ensure_ascii=False))
        return SimpleNamespace(stop_reason=self.stop, content=[text])


def test_claude_parse_uses_structured_output_and_validates_codes():
    client = FakeClaude({"topic": "защита промышленных сетей", "codes": ["2.3.6", "9.9.9"],
                         "max_level": 7, "max_quartile": 2, "white_list_only": True})
    q = parse_with_claude("вопрос", client, known_codes=KNOWN)
    assert q.topic == "защита промышленных сетей" and q.codes == ["2.3.6"]
    assert q.max_level is None and q.max_quartile == 2 and q.parsed_by == "claude"
    request = client.sent[0]
    assert request["model"] == "claude-opus-5-5"
    assert request["output_config"]["format"]["type"] == "json_schema"
    assert request["fallbacks"] == "default"


def test_claude_refusal_or_error_falls_back_to_rules(monkeypatch):
    import anthropic

    monkeypatch.setenv("ASK_WITH_CLAUDE", "1")
    refused = parse("онкология уровня 1", known_codes=KNOWN, client=FakeClaude({}, stop="refusal"))
    assert refused.parsed_by == "rules" and refused.max_level == 1
    broken = FakeClaude(error=anthropic.APIConnectionError(request=None))
    assert parse("онкология уровня 1", known_codes=KNOWN, client=broken).parsed_by == "rules"


def test_claude_is_not_asked_without_opt_in(monkeypatch):
    monkeypatch.delenv("ASK_WITH_CLAUDE", raising=False)
    client = FakeClaude({"topic": "x", "codes": [], "max_level": None, "max_quartile": None,
                         "white_list_only": False})
    assert parse("онкология", known_codes=KNOWN, client=client).parsed_by == "rules"
    assert client.sent == []


def test_ask_page_and_api(tmp_path, monkeypatch):
    from test_interfaces import FakeWhitelist
    from site_client import SiteClient

    class WL(FakeWhitelist, Cache):
        def __init__(self):
            FakeWhitelist.__init__(self)
            Cache.__init__(self, {"1111-1111": Level(1, 1, 2025, None), "2222-2222": Level(2, 4, 2025, None)})

    monkeypatch.delenv("ASK_WITH_CLAUDE", raising=False)
    vak.save(vak.parse_rows(ROWS), date(2026, 11, 2), tmp_path / "w.sqlite")
    client = SiteClient(WL(), vak.VakList(tmp_path / "w.sqlite"))
    question = AI + " Уровень не ниже 2."
    page = client.post("/ask", data={"question": question}).text
    assert "уровень 1–2" in page and "Искусственный интеллект и нейронные сети" in page
    assert "Вестник университета" not in page and "никуда не отправляется" in page
    data = client.post("/api/ask", data={"question": question}, content_type="application/json").json()
    assert data["query"]["max_level"] == 2 and data["journals"][0]["white_list"]["level"] == 1
    assert client.post("/api/ask", data={}, content_type="application/json").status_code == 400
