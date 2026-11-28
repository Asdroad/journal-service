"""Смысловой слой на игрушечной модели: векторы из «понятий», чтобы проверить устройство без 0,2 ГБ."""

from datetime import date

import numpy as np
import pytest

from journals import vak
from journals.semantic import build, load
from test_matching import ROWS

# Игрушечная модель знает синонимы: «нейросеть» и «интеллект» — одно понятие, слов общих нет.
CONCEPTS = {"нейросет": 0, "нейрон": 0, "интеллект": 0, "машин": 0, "онколог": 1, "опухол": 1, "рак": 1,
            "лучев": 1, "финанс": 2, "кредит": 2, "деньг": 2, "банк": 2, "минерал": 3, "кристалл": 3, "самоцвет": 3, "яшм": 3,
            "уголов": 4}


def toy_embed(texts):
    out = np.zeros((len(texts), 6), dtype=np.float32)
    for row, text in enumerate(texts):
        for word in text.lower().split():
            for stem, dim in CONCEPTS.items():
                if word.startswith(stem):
                    out[row, dim] += 1
        out[row, 5] += 0.01  # чтобы пустой текст не давал нулевой вектор
    return out


@pytest.fixture
def index(tmp_path):
    vak.save(vak.parse_rows(ROWS), date(2026, 11, 2), tmp_path / "v.sqlite")
    return vak.VakList(tmp_path / "v.sqlite").index


def test_build_and_load_roundtrip(index, tmp_path):
    path = tmp_path / "e.npz"
    assert build(index, {"3333-3333": ["Опухоли и рак"]}, toy_embed, path) == 5  # прежний журнал истёк
    semantic = load(index, path, embed=toy_embed)
    scores = semantic.specialty_scores("банк и деньги")
    assert max(scores, key=scores.get) == "5.2.4"


def test_meaning_without_shared_words(index, tmp_path):
    path = tmp_path / "e.npz"
    build(index, {}, toy_embed, path)
    scores = load(index, path, embed=toy_embed).specialty_scores("рак")  # слова «рак» нет ни в одном названии
    assert max(scores, key=scores.get) == "3.1.6"


def test_missing_file_or_model_means_no_layer(index, tmp_path):
    assert load(index, tmp_path / "none.npz", embed=toy_embed) is None
    path = tmp_path / "e.npz"
    build(index, {}, toy_embed, path)
    with np.load(path) as data:
        stored = {k: data[k] for k in data.files}
    stored["model"] = np.array("другая-модель")
    np.savez(path, **stored)
    assert load(index, path, embed=toy_embed) is None  # векторы чужой модели несравнимы


def test_matcher_mixes_meaning_into_specialties(index, tmp_path):
    from journals.matching import Matcher

    path = tmp_path / "e.npz"
    build(index, {}, toy_embed, path)
    plain = Matcher(index)
    mixed = Matcher(index, semantic=load(index, path, embed=toy_embed))
    text = "самоцветы и яшма уральских месторождений"  # этих слов нет ни в названиях, ни в синонимах
    assert not plain.specialties(text)
    assert mixed.specialties(text)[0].info.code == "1.6.4"
    # Там, где TF-IDF и так уверен, смесь его не ломает.
    assert mixed.specialties("финансы и кредит")[0].info.code == "5.2.4"
