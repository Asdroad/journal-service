import pytest

from journals.synonyms import expand


@pytest.mark.parametrize("text, keys", [
    ("Свёрточная нейросеть для распознавания", {"нейросет"}),
    ("Нейросетевой подход", {"нейросет"}),
    ("Урожайность озимой пшеницы и удобрения", {"урожайн", "пшениц", "удобрен"}),
    ("Рак молочной железы", {"рак"}),
    ("Раком лёгкого", {"рак"}),
    ("глубокое обучение моделей", {"глубок обучен"}),
    ("молочного скота", {"молочн скот"}),
])
def test_keys_fire(text, keys):
    assert set(expand(text)[1]) == keys


@pytest.mark.parametrize("text", ["Ракета-носитель", "Сортировка массивов", "глубокая очистка воды", "Банкротство"])
def test_lookalikes_do_not_fire(text):
    # «рак|ета», «сорт|ировка»: окончание длиннее четырёх букв — уже другое слово.
    assert expand(text)[1] == []


def test_original_text_is_kept():
    text, keys = expand("нейросеть")
    assert text.startswith("нейросеть") and "искусственный интеллект" in text and keys == ["нейросет"]


@pytest.mark.parametrize("text", ["защита от кибератак", "Кибератака на банк", "кибератаками", "киберугрозы предприятию"])
def test_cyberattack_leads_to_information_security(text):
    expanded, keys = expand(text)
    assert keys and "информационная безопасность" in expanded
