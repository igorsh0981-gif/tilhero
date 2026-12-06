"""Ключ сравнения введённого ответа на закрытое задание с пропуском (gap_fill) — один для lessons и assessment (ревью
бэкенда спринта 11, 🟢5): «Проверка урока» в итогах (lessons, сразу после finish), повторение, проверка уровня и
независимая оценка (assessment) сравнивают ввод одинаково — отметка задания не меняется, когда приходит оценка, а
запись очереди повторения из finish не расходится с её итогом. Правила — официальной оценки (assessment): она
определяет правильность и навыки, её поведение для английского и китайского не меняется. Чистые функции без
ввода-вывода.

- Английский и китайский (`gap_key(value)`): NFC → типографские апострофы (’ ‘ ʼ `) как ' → полноширинные знаки как
  обычные (，。？！：；（）) → пробелы схлопнуты → без регистра → без концевой пунктуации и пробелов (. , ! ? ; : … 。).
  Кавычки и скобки по краям не снимаются (`'am` и `am` — разные ответы, как в assessment).
- Узбекский (`gap_key(value, "uz")`): ключ `tilhero_common.uz.uz_key` (апострофы по позиции, регистр; `on` и `oʻn` —
  разные слова; без концевых `. ! ? …` и кавычек по краям) — и без концевых `, ; :` (в т. ч. полноширинных), которых
  `uz_key` не снимает. Апостроф в конце слова не снимается — это может быть тутук.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Final

from tilhero_common.uz import uz_key

_APOSTROPHES: Final = str.maketrans({"’": "'", "‘": "'", "ʼ": "'", "`": "'"})
_FULLWIDTH: Final = str.maketrans({"，": ",", "。": ".", "？": "?", "！": "!", "：": ":", "；": ";",
                                   "（": "(", "）": ")"})
_TRAILING: Final = re.compile(r"[\s.,!?;:…]+$")


def gap_key(value: str, lang: str = "en") -> str:
    """Ключ сравнения пропуска: ответ ученика и каждый вариант ключа сравниваются этим ключом (пустой — неверно)."""
    if lang == "uz":
        return uz_key(_TRAILING.sub("", unicodedata.normalize("NFC", value).translate(_FULLWIDTH)))
    v = " ".join(unicodedata.normalize("NFC", value).translate(_APOSTROPHES).translate(_FULLWIDTH).split())
    return _TRAILING.sub("", v.casefold()).strip()
