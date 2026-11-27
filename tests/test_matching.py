from datetime import date

import pytest

from journals import vak
from journals.matching import MIN_WORDS, NO_LEVEL_WEIGHT, level_weight, stem, terms
from journals.whitelist import Level
from test_interfaces import FakeWhitelist
from test_bot import talk  # noqa: F401  (фикстура)
from web import create_app

ROWS = [
    ["1.", "Искусственный интеллект и нейронные сети", "1111-1111", "1.2.1. Искусственный интеллект и машинное обучение (технические науки)", "с 01.02.2022"],
    ["2.", "Вестник университета", "2222-2222", "1.2.1. Искусственный интеллект и машинное обучение (технические науки),\n3.1.6. Онкология, лучевая терапия (медицинские науки),\n5.2.4. Финансы (экономические науки),\n5.1.4. Уголовно-правовые науки (юридические науки)", "с 01.02.2022"],
    ["3.", "Вопросы онкологии", "3333-3333", "3.1.6. Онкология, лучевая терапия (медицинские науки)", "с 01.02.2022"],
    ["4.", "Финансы и кредит", "4444-4444", "5.2.4. Финансы (экономические науки)", "с 01.02.2022"],
    ["5.", "Нейронные сети: прежний", "5555-5555", "1.2.1. Искусственный интеллект и машинное обучение (технические науки)", "с 01.02.2022\nпо 01.01.2024"],
    ["6.", "Минералогия", "6666-6666", "1.6.4. Минералогия, кристаллография (геолого-минералогические науки)", "с 01.02.2022"],
]
AI = "Предложена архитектура нейронной сети. Глубокое машинное обучение для задач искусственного интеллекта."


@pytest.fixture
def lst(tmp_path):
    vak.save(vak.parse_rows(ROWS), date(2026, 11, 2), tmp_path / "v.sqlite")
    return vak.VakList(tmp_path / "v.sqlite")


@pytest.fixture
def matcher(lst):
    return lst.index.matcher


def names(result):
    return [m.record.title for m in result.journals]


@pytest.mark.parametrize("a, b", [
    ("нейронной", "нейронные"), ("онкологии", "онкология"), ("физика", "физический"),
    ("экономический", "экономика"), ("моделирования", "моделирование"), ("правовой", "право"),
])
def test_word_forms_share_a_stem(a, b):
    assert stem(a) == stem(b)


@pytest.mark.parametrize("a, b", [
    ("искусственного", "искусство"), ("искусственный", "искусствоведение"), ("минеральные", "минералогия"),
])
def test_lookalike_words_do_not_share_a_stem(a, b):
    assert stem(a) != stem(b)


def test_one_word_title_is_not_a_perfect_match(tmp_path):
    # «Минералогия» совпадала с любым упоминанием минералов на все сто процентов.
    other = "5.2.4. Финансы (экономические науки),\n5.1.4. Уголовное право (юридические науки),\n5.6.1. История (исторические науки)"
    rows = [["1.", "Кристаллы", "1111-1111", other, "с 01.02.2022"],
            ["2.", "Вестник", "2222-2222", "3.1.6. Онкология, лучевая терапия (медицинские науки),\n" + other, "с 01.02.2022"]]
    vak.save(vak.parse_rows(rows), date(2026, 11, 2), tmp_path / "x.sqlite")
    result = vak.VakList(tmp_path / "x.sqlite").index.matcher.match("Лучевая терапия, онкология, кристаллы")
    assert names(result)[0] == "Вестник"


def test_boilerplate_of_abstracts_is_ignored():
    assert terms("В статье рассмотрены методы исследования и получены результаты") == []


def test_topic_wins(matcher):
    result = matcher.match(AI)
    assert result.specialties[0].info.code == "1.2.1"
    assert names(result)[0] == "Искусственный интеллект и нейронные сети"


def test_focused_journal_is_above_multidisciplinary(matcher):
    order = names(matcher.match("Лучевая терапия злокачественных опухолей, онкология, выживаемость больных"))
    assert order.index("Вопросы онкологии") < order.index("Вестник университета")


def test_expired_journal_is_never_offered(matcher):
    assert "Нейронные сети: прежний" not in names(matcher.match(AI))


def test_code_is_a_hard_filter(matcher):
    assert names(matcher.match(AI, ["5.2.4"])) == ["Вестник университета"]
    assert matcher.match(AI, ["9.9.9"]).journals == []


def test_science_filter(matcher):
    assert "Вопросы онкологии" not in names(matcher.match("онкология финансы лучевая терапия", science="экономические"))


def test_unknown_words_give_nothing_instead_of_noise(matcher):
    result = matcher.match("абракадабра фыва йцукен бармаглот")
    assert result.journals == [] and result.known == 0 and result.total == 4


def test_reason_is_given(matcher):
    best = matcher.match(AI).journals[0]
    assert best.codes == ["1.2.1"] and stem("нейронной") in best.words


def test_matcher_is_built_once(lst):
    assert lst.index.matcher is lst.index.matcher


def test_level_shifts_but_unknown_does_not(lst):
    record = lst.index.records[0]
    assert level_weight(record, {}) == 1.0
    assert level_weight(record, {"1111-1111": None}) == NO_LEVEL_WEIGHT
    assert level_weight(record, {"1111-1111": Level(1, 1, 2023, "11.07.2024")}) == NO_LEVEL_WEIGHT
    assert level_weight(record, {"1111-1111": Level(1, 1, 2025, None)}) > 1


def page(lst, **form):
    return create_app(FakeWhitelist(), lst).test_client().post("/match", data=form).text


def test_web_page(lst):
    text = page(lst, text=AI)
    assert "Искусственный интеллект и нейронные сети" in text and "data-weights" in text
    assert "мало слов" in page(lst, text="короткий текст")
    assert "Не удалось определить" in page(lst, text="абракадабра фыва йцукен бармаглот")
    assert "не распознан" in page(lst, text=AI, code="абв")
    assert "<script>x" not in page(lst, text=AI + "<script>x</script>")


def test_web_text_is_not_accepted_in_url(lst):
    client = create_app(FakeWhitelist(), lst).test_client()
    assert "Подходящие журналы" not in client.get("/match", query_string={"text": AI}).text


def test_web_without_list(tmp_path):
    client = create_app(FakeWhitelist(), vak.VakList(tmp_path / "no.sqlite")).test_client()
    assert client.get("/match").status_code == 503


def test_bot_dialog(talk):  # noqa: F811
    ask, short, answer, *edited = talk("/match", "два слова", "Математическое моделирование, численные методы решения уравнений, программное обеспечение")
    assert "аннотацию" in ask.text and "мало слов" in short.text
    assert "1.2.2" in answer.text and "International Journal" in answer.text
    # Подставной сайт знает один журнал: ответ дополняется уровнем.
    assert edited and "уровень 4" in edited[-1].text


def test_synonym_finds_the_specialty_the_text_never_names(matcher):
    result = matcher.match("Нейросеть распознаёт лица на фотографиях с высокой точностью, трансформер")
    assert result.specialties[0].info.code == "1.2.1" and "нейросет" in result.synonyms


def test_reasons_are_the_authors_own_words(matcher):
    best = matcher.match(AI).journals[0]
    assert best.reasons and all(w in AI.lower() for w in best.reasons)


def test_reasons_are_shown(lst):
    html = page(lst, text=AI)
    assert "Ближе других по словам:" in html or "Совпала тема специальности:" in html
    from journals import messages
    text = messages.match_message(lst.index.matcher.match(AI, limit=3))
    assert ("ближе других:" in text or "тема специальности:" in text) and len(text) < 4096


def test_articles_teach_the_vocabulary(lst):
    from journals.matching import Matcher
    # Ни название журнала, ни название специальности не говорят о «гликемии»; статьи — говорят.
    text = "Гликемический контроль, инсулинорезистентность и гликированный гемоглобин у пациентов"
    plain = Matcher(lst.index).match(text)
    taught = Matcher(lst.index, articles={"3333-3333": ["Гликемический контроль при химиотерапии",
                                                         "Инсулинорезистентность и гликированный гемоглобин"]}).match(text)
    assert not plain.journals or plain.journals[0].record.title != "Вопросы онкологии"
    assert taught.specialties[0].info.code == "3.1.6" and taught.journals[0].record.title == "Вопросы онкологии"


def test_excluded_journal_takes_its_articles_along(lst):
    from journals.matching import Matcher
    text = "Гликемический контроль, инсулинорезистентность и гликированный гемоглобин у пациентов"
    articles = {"3333-3333": ["Гликемический контроль", "Инсулинорезистентность и гликированный гемоглобин"]}
    third = next(r for r in lst.index.records if r.issns == ("3333-3333",))
    assert Matcher(lst.index, exclude=third.id, articles=articles).specialties(text) == []


def test_neighbours_get_their_own_reasons(tmp_path):
    from journals.matching import Matcher
    code = "2.3.6. Методы и системы защиты информации, информационная безопасность (технические науки)"
    rows = [["1.", "Безопасность систем", "1111-1111", code, "с 01.02.2022"],
            ["2.", "Защита сетей", "2222-2222", code, "с 01.02.2022"],
            # При одной специальности на весь словарь редкость любого слова равна нулю.
            ["3.", "Вопросы онкологии", "3333-3333", "3.1.6. Онкология (медицинские науки)", "с 01.02.2022"]]
    vak.save(vak.parse_rows(rows), date(2026, 11, 2), tmp_path / "r.sqlite")
    articles = {"1111-1111": ["Криптографические протоколы и шифрование данных", "Защита информации в сетях"],
                "2222-2222": ["Обнаружение вторжений в корпоративных сетях", "Защита информации в сетях"]}
    matcher = Matcher(vak.VakList(tmp_path / "r.sqlite").index, articles=articles)
    result = matcher.match("Шифрование данных и обнаружение вторжений: защита информации в корпоративных сетях")
    reasons = {m.record.title: m.reasons for m in result.journals}
    # Общая специальность у журналов одна, а причины должны говорить, чем каждый ближе.
    assert reasons["Безопасность систем"][0].split(" → ")[0] in ("шифрование", "данных")
    assert reasons["Защита сетей"][0].split(" → ")[0] in ("обнаружение", "вторжений", "корпоративных", "сетях")
    assert reasons["Безопасность систем"] != reasons["Защита сетей"]


def test_title_found_through_synonym_is_explained_by_authors_word(tmp_path):
    from journals.matching import Matcher
    rows = [["1.", "Земледелие", "1111-1111", "4.1.1. Общее земледелие и растениеводство (сельскохозяйственные науки)", "с 01.02.2022"],
            ["2.", "Вопросы онкологии", "3333-3333", "3.1.6. Онкология (медицинские науки)", "с 01.02.2022"]]
    vak.save(vak.parse_rows(rows), date(2026, 11, 2), tmp_path / "s.sqlite")
    best = Matcher(vak.VakList(tmp_path / "s.sqlite").index).match("Урожайность озимых в засушливый год").journals[0]
    assert best.record.title == "Земледелие" and best.reasons == ["урожайность → земледелие"]


def test_journal_without_own_words_says_so_instead_of_repeating_neighbours(tmp_path):
    from journals.matching import Matcher
    code = "2.3.6. Методы и системы защиты информации, информационная безопасность (технические науки)"
    rows = [["1.", "Вестник А", "1111-1111", code, "с 01.02.2022"], ["2.", "Вестник Б", "2222-2222", code, "с 01.02.2022"],
            ["3.", "Вопросы онкологии", "3333-3333", "3.1.6. Онкология (медицинские науки)", "с 01.02.2022"]]
    vak.save(vak.parse_rows(rows), date(2026, 11, 2), tmp_path / "t.sqlite")
    result = Matcher(vak.VakList(tmp_path / "t.sqlite").index).match("Методы защиты информации в системах")
    for m in result.journals:
        assert m.reasons == [] and m.theme == ["защиты", "информации"][: len(m.theme)] and m.theme


def test_one_synonym_is_one_reason(tmp_path):
    from journals.matching import Matcher
    rows = [["1.", "Искусственный интеллект", "1111-1111", "1.2.1. Искусственный интеллект и машинное обучение (технические науки)", "с 01.02.2022"],
            ["2.", "Вопросы онкологии", "3333-3333", "3.1.6. Онкология (медицинские науки)", "с 01.02.2022"]]
    vak.save(vak.parse_rows(rows), date(2026, 11, 2), tmp_path / "n.sqlite")
    best = Matcher(vak.VakList(tmp_path / "n.sqlite").index).match("Нейросеть распознаёт рукописный текст").journals[0]
    assert best.reasons == ["нейросеть → искусственный интеллект"]
