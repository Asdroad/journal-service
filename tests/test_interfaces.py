from datetime import date

import pytest

from journals import messages
from journals.export import vak_csv
from journals.vak import VakHit, VakList, parse_rows, save
from journals.whitelist import Card, Quartile, SearchHit, SearchResult, SourceUnavailable
from test_vak import ROWS
from web import create_app

CARD = Card(7, "A & <B>", ["2307-8162"], level=2, level_year=2025, included="09.09.2025",
            indexes=["Перечень ВАК"], quartiles=[Quartile("SJR", "Math", 2025, "Q2")])
GONE = Card(8, "Gone", ["2405-8440"], level=1, level_year=2023, included="20.10.2022", excluded="11.07.2024")


class FakeWhitelist:
    def __init__(self, card=None, hits=(), down=False):
        self._card, self._hits, self._down = card, tuple(hits), down

    def lookup(self, query):
        if self._down:
            raise SourceUnavailable("не отвечает")
        return self._card, SearchResult(self._hits, len(self._hits))

    def card(self, journal_id):
        return self._card


@pytest.fixture
def vak(tmp_path):
    save(parse_rows(ROWS), date(2026, 2, 11), tmp_path / "v.sqlite")
    return VakList(tmp_path / "v.sqlite")


def make(vak, **kwargs):
    return create_app(FakeWhitelist(**kwargs), vak).test_client()


def test_card_page(vak):
    page = make(vak, card=CARD).get("/?q=x").text
    assert "Входит в Белый список" in page and "Q2" in page
    assert "A &amp; &lt;B&gt;" in page and "<B>" not in page


def test_excluded_page_does_not_claim_membership(vak):
    page = make(vak, card=GONE).get("/?q=x").text
    assert "Исключён из Белого списка 11.07.2024" in page and "Прежний уровень" in page
    assert "Входит в Белый список" not in page


def test_choice_and_not_found(vak):
    hit = SearchHit(5, "Журнал", ("1111-1111",), "")
    assert "/journal/5" in make(vak, hits=[hit]).get("/?q=x").text
    assert "не найден" in make(vak).get("/?q=x").text


def test_source_down_is_not_shown_as_absence(vak):
    response = make(vak, down=True).get("/?q=x")
    assert response.status_code == 503 and "не отвечает" in response.text
    assert "не найден" not in response.text
    assert make(vak, down=True).get("/api/journal?q=x").status_code == 503


def test_unknown_journal_is_404(vak):
    assert make(vak).get("/journal/1").status_code == 404


def test_vak_page_matches_the_assignment_example(vak):
    page = make(vak).get("/vak?code=1.2.2").text
    assert "International Journal of Open Information Technologies" in page and "2307-8162" in page
    assert "System Analysis &amp; Mathematical Modeling" in page and "2713-1734" in page
    assert "Закрытый журнал" not in page


def test_vak_bad_code_and_missing_list(vak, tmp_path):
    assert "Не похоже на код" in make(vak).get("/vak?code=abc").text
    empty = make(VakList(tmp_path / "none.sqlite"))
    assert "ещё не загружен" in empty.get("/vak?code=1.2.2").text
    assert empty.get("/api/vak?code=1.2.2").status_code == 503
    assert empty.get("/vak.csv?code=1.2.2").status_code == 503


def test_api(vak):
    data = make(vak).get("/api/vak?code=1.2.2").json
    assert data["total"] == 2 and data["journals"][0]["issn"] == ["2307-8162"]
    assert make(vak).get("/api/vak?code=q").status_code == 400
    assert make(vak, card=GONE).get("/api/journal?q=x").json["in_white_list"] is False


def test_csv_opens_in_excel_and_has_no_formulas():
    body = vak_csv([VakHit("=1+1", ("2307-8162",), "Мат", date(2022, 2, 1))])
    assert body.startswith(b"\xef\xbb\xbf") and "'=1+1;2307-8162;Мат;01.02.2022" in body.decode("utf-8-sig")


def test_bot_card_is_escaped():
    text = messages.card_message(CARD)
    assert "A &amp; &lt;B&gt;" in text and "✅ Входит" in text and "<b>Q2</b> SJR 2025" in text


def test_bot_excluded_card():
    text = messages.card_message(GONE)
    assert "❌ Исключён" in text and "Уровень до исключения" in text


def test_bot_page_fits_telegram_limit():
    hits = [VakHit("&" * 900, ("2307-8162", "2307-8163"), "x", None)] * 25
    for page in (1, 3):
        # Telegram считает длину после разбора разметки, поэтому & — это один знак.
        visible = messages.vak_message("1.2.2", hits, page, None).replace("&amp;", "&")
        assert len(visible) <= 4096
    assert "25." in messages.vak_message("1.2.2", hits, 3, None)
    assert messages.page_count(25) == 3


def test_bot_module_imports_and_callbacks_fit_64_bytes():
    import bot

    keyboard = bot.vak_keyboard("05.13.18", 12, 300)
    assert all(len(b.callback_data) <= 64 for row in keyboard.inline_keyboard for b in row)


# --- новые страницы и функции ---

class LevelsWhitelist(FakeWhitelist):
    def levels(self, issns):
        from journals.whitelist import Level
        known = {"2307-8162": Level(1, 4, 2025, None), "2713-1734": None}
        return {i: known[i] for i in issns if i in known}


def test_passport_page_lists_specialties(vak):
    page = make(vak, card=CARD).get("/?q=x").text
    assert "Перечень ВАК" in page and "/vak?code=2.3.5" in page and "специальностей: 3" in page


def test_dead_site_still_shows_local_vak_data(vak):
    response = make(vak, down=True).get("/?q=2307-8162")
    assert response.status_code == 200
    assert "не отвечает" in response.text and "/vak?code=1.2.2" in response.text
    assert "не найден" not in response.text
    assert make(vak, down=True).get("/api/journal?q=2307-8162").json["vak_specialties"] == ["1.2.2", "2.3.5", "2.3.8"]


def test_several_codes_and_science(vak):
    c = make(vak)
    assert c.get("/api/vak?code=1.2.2%2B2.3.5").json["total"] == 1
    assert c.get("/api/vak?code=1.2.2&science=физико-математические").json["total"] == 1
    # Несуществующая отрасль не должна молча дать пустой список.
    assert c.get("/api/vak?code=1.2.2&science=чушь").json["total"] == 2
    assert "подходящих под все коды" in c.get("/vak?code=1.2.2+2.3.5").text


def test_words_lead_to_code(vak):
    assert "/vak?code=1.2.2" in make(vak).get("/vak?code=моделирование").text
    assert make(vak).get("/api/specialties?q=моделирование").json[0]["code"] == "1.2.2"


def test_levels_api(vak):
    c = create_app(LevelsWhitelist(), vak).test_client()
    data = c.get("/api/levels?issn=2307-8162,2713-1734,1111-1111").json
    assert data["2307-8162"]["level"] == 4
    assert data["2713-1734"] is None      # точно нет в списке
    assert "1111-1111" not in data        # не ответили
    assert c.get("/api/levels?issn=abc").status_code == 400


def test_check_page_and_csv(vak):
    c = make(vak)
    form = {"text": "А // International Journal of Open Information Technologies. 2023\n<b>x</b>", "code": "1.2.2"}
    page = c.post("/check", data=form).text
    assert "подходит" in page and "В 2023 году: да" in page and "<b>x</b>" not in page
    body = c.post("/check", data=form | {"as": "csv"}).get_data().decode("utf-8-sig")
    assert "International Journal" in body and "не найден" in body
    assert "не распознан" in c.post("/check", data=form | {"code": "абв"}).text
    assert c.get("/check").status_code == 200


def test_check_without_list(tmp_path):
    assert make(VakList(tmp_path / "no.sqlite")).get("/check").status_code == 503


def test_bot_level_labels():
    from journals.whitelist import Level
    hits = [VakHit(t, (i,), "", None) for t, i in (("A", "1"), ("B", "2"), ("C", "3"), ("D", "4"))]
    text = messages.vak_message("1.2.2", hits, 1, None, {"1": Level(1, 2, 2025, None), "2": None, "3": Level(3, 1, 2023, "11.07.2024")})
    assert "уровень 2" in text and "нет в БС" in text and "исключён" in text and "БС не ответил" in text


def test_bot_check_summary_is_escaped_and_short(vak):
    from journals.references import check
    rows = check("\n".join(["<b>плохая</b> & строка " + "x" * 900] * 100), vak.index)
    text = messages.check_message(rows, vak.index.as_of)
    assert "<b>плохая" not in text and len(text) < 4096


def test_bot_callbacks_with_several_codes_fit():
    import bot
    keyboard = bot.vak_keyboard("+".join(["05.13.18"] * bot.MAX_CODES), 12, 300)
    assert all(len(b.callback_data.encode()) <= 64 for row in keyboard.inline_keyboard for b in row)


def test_site_has_an_icon(vak):
    # Браузер сам просит /favicon.ico; без иконки в журнале сервера на каждую страницу был лишний 404.
    client = make(vak)
    with client.get("/favicon.ico") as icon:
        assert icon.status_code == 200 and icon.mimetype == "image/svg+xml"
    assert 'rel="icon"' in client.get("/").text


def test_unknown_page_is_explained_in_russian(vak):
    # Вместо английской заглушки Flask — страница сервиса с вкладками и ссылкой на главную.
    response = make(vak).get("/no-such-page")
    assert response.status_code == 404
    assert "Такой страницы нет" in response.text and 'href="/"' in response.text
    assert "Not Found" not in response.text
