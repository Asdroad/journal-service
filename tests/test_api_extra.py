"""JSON для Mini App: «засчитается ли» и подбор журнала."""

from datetime import date

import pytest

from journals.vak import VakList, parse_rows, save
from test_interfaces import CARD, FakeWhitelist
from test_vak import ROWS
from site_client import SiteClient


@pytest.fixture
def client(tmp_path):
    save(parse_rows(ROWS), date(2026, 2, 11), tmp_path / "v.sqlite")
    return SiteClient(FakeWhitelist(card=CARD), VakList(tmp_path / "v.sqlite"))


def test_api_eligible(client):
    data = client.get("/api/eligible?q=2307-8162&when=03.2024&code=1.2.2").json()
    assert data["journal"] == "International Journal of Open Information Technologies"
    assert data["period"] == "03.2024" and data["vak"]["status"] == "yes"
    assert data["vak"]["periods"][0] == {"code": "1.2.2", "start": "2022-02-01", "end": None}
    assert data["white_list"]["status"] == "not_yet"  # включён в Белый список только 09.09.2025


def test_api_eligible_errors(client):
    assert client.get("/api/eligible?q=2307-8162").status_code == 400
    assert client.get("/api/eligible?q=2307-8162&when=вчера").status_code == 400
    assert client.get("/api/eligible?q=2307-8162&when=2024&code=abc").status_code == 400


def test_api_match_takes_post_json(client):
    text = "Математическое моделирование и программное обеспечение для информационных технологий"
    data = client.post("/api/match", data={"text": text}, content_type="application/json").json()
    assert data["journals"] and data["journals"][0]["issn"]
    assert {"code", "name"} <= set(data["specialties"][0])
    assert client.post("/api/match", data={"text": "мало"}, content_type="application/json").status_code == 400
    assert client.get("/api/match").status_code == 405


def test_mini_app_page(client):
    page = client.get("/app").text
    for tab in ("Журнал", "ВАК", "Засчитается", "Подбор"):
        assert f">{tab}</button>" in page
    assert "telegram-web-app.js" in page and "/static/miniapp.js" in page


def test_unknown_api_path_answers_json(client):
    # Программы, которые ходят в /api/, разбирают JSON; HTML-страница на опечатку в пути их ломала.
    response = client.get("/api/no-such-method")
    assert response.status_code == 404 and response["Content-Type"] == "application/json"
    assert "/docs" in response.json()["error"]
    assert client.get("/no-such-page")["Content-Type"].startswith("text/html")


def test_crash_is_explained_without_details(client, monkeypatch):
    # Непойманная ошибка: сайту — страница по-русски, программам — JSON, текст исключения — никому.
    def broken(*args, **kwargs):
        raise RuntimeError("секретная подробность")

    monkeypatch.setattr("journals.passport.build", broken)
    client.raise_request_exception = False  # нужен ответ, который увидит человек, а не само исключение
    page = client.get("/?q=2307-8162")
    assert page.status_code == 500 and "Что-то сломалось" in page.text and 'href="/"' in page.text
    answer = client.get("/api/journal?q=2307-8162")
    assert answer.status_code == 500 and answer.json()["error"]
    assert "секретная" not in page.text + answer.text
