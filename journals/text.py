import re


def normalize_title(text: str) -> str:
    text = text.upper().replace("Ё", "Е").replace("&", " AND ")
    return " ".join(re.findall(r"\w+", text))
