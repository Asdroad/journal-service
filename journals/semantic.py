"""Смысловой слой подбора: многоязычная модель MiniLM переводит тексты в векторы, и близкие по
смыслу тексты оказываются рядом, даже если общих слов у них нет («нейросеть» и «искусственный
интеллект»).

Слой необязательный. Без пакета fastembed или без файла data/embeddings.npz подбор работает на
одном TF-IDF, как раньше. Файл строит `make embeddings` (модель ~0,22 ГБ скачивается один раз).
Всё считается на этом компьютере: тексты никуда не отправляются.
"""

from datetime import date
from pathlib import Path

import numpy as np

MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PATH = ROOT / "data" / "embeddings.npz"
MODELS_DIR = ROOT / "data" / "models"
# Подобрано на 200 журналах и проверено на 300 других (запрос — название настоящей статьи, её журнал
# убран): верная специальность в пятёрке у 70% против 65% у одного TF-IDF, первой — 40% против 39%.
# Одни векторы хуже: 22% и 54%, поэтому это добавка к TF-IDF, а не замена.
NAME_WEIGHT = 5.0  # название специальности против одного журнала в её центроиде
TFIDF_SHARE = 0.5


def journal_key(record) -> str:
    # id записи меняется от импорта к импорту, а ISSN и название — нет.
    return record.issns[0] if record.issns else "title:" + record.title.casefold()


def _unit(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=-1, keepdims=True)
    return matrix / np.where(norms == 0, 1, norms)


def fastembed_model():
    """Функция «список текстов → матрица векторов» на fastembed; None, если пакета нет."""
    try:
        from fastembed import TextEmbedding
    except ImportError:
        return None
    model = TextEmbedding(MODEL, cache_dir=str(MODELS_DIR))
    return lambda texts: np.array(list(model.embed(list(texts), batch_size=128)), dtype=np.float32)


def build(index, articles: dict[str, list[str]], embed, path: Path = DEFAULT_PATH, progress=None) -> int:
    """Векторы названий специальностей и журналов (название + среднее его статей). Возвращает,
    сколько журналов вошло. Тексты идут в модель одним потоком: по журналу — в разы медленнее."""
    infos = index.directory()
    records = [r for r in index.records if r.active()]
    texts, owner = [i.name for i in infos], [-1] * len(infos)
    for n, record in enumerate(records):
        titles = list(dict.fromkeys(t for issn in record.issns for t in articles.get(issn, [])))
        texts += [record.title] + titles
        owner += [n] * (1 + len(titles))
    rows = []
    for start in range(0, len(texts), 2048):
        rows.append(_unit(embed(texts[start:start + 2048])))
        if progress:
            progress(min(start + 2048, len(texts)), len(texts))
    rows = np.concatenate(rows)
    names = rows[:len(infos)]
    owner = np.array(owner)
    vectors = []
    for n in range(len(records)):
        own = rows[owner == n]
        vectors.append(own[0] + (_unit(own[1:].mean(axis=0)) if len(own) > 1 else 0))
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, model=MODEL, built=date.today().isoformat(),
                        codes=np.array([i.code for i in infos]), names=names.astype(np.float16),
                        keys=np.array([journal_key(r) for r in records]),
                        journals=np.array(vectors, dtype=np.float16))
    return len(records)


class Semantic:
    """Центроиды специальностей по текущему перечню и сравнение с ними вектора запроса."""

    def __init__(self, index, data, embed):
        self._embed = embed
        names = dict(zip(data["codes"].tolist(), data["names"].astype(np.float32)))
        journals = dict(zip(data["keys"].tolist(), data["journals"].astype(np.float32)))
        sums: dict[str, np.ndarray] = {}
        for info in index.directory():
            if info.code in names:
                sums[info.code] = NAME_WEIGHT * names[info.code]
        for record in index.records:
            vector = journals.get(journal_key(record))
            if vector is None:
                continue
            for code in dict.fromkeys(s.code for s in record.active()):
                if code in sums:
                    sums[code] = sums[code] + vector
        self.codes = list(sums)
        self._centroids = _unit(np.array([sums[c] for c in self.codes])) if sums else np.zeros((0, 1))

    def specialty_scores(self, text: str) -> dict[str, float]:
        if not self.codes:
            return {}
        query = _unit(self._embed([text])[0])
        return dict(zip(self.codes, (self._centroids @ query).tolist()))


def load(index, path: Path = DEFAULT_PATH, embed=None) -> Semantic | None:
    """Смысловой слой, если есть и файл, и модель; иначе None — подбор останется на TF-IDF."""
    if not path.exists():
        return None
    embed = embed or fastembed_model()
    if embed is None:
        return None
    with np.load(path) as data:
        if str(data["model"]) != MODEL:
            return None
        return Semantic(index, {k: data[k] for k in data.files}, embed)
