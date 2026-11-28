import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os

# Тесты не зависят от собранных векторов: смысловой слой проверяется в test_semantic на игрушечной модели.
os.environ["JOURNALS_NO_SEMANTIC"] = "1"
