"""Сторонние библиотеки китайского G2P без стабов типов (jieba, pypinyin без py.typed, pypinyin_dict): модули — Any.
Импорт тяжёлый (словари jieba и pypinyin_dict) — модуль импортируется только движком Kokoro при загрузке."""

from __future__ import annotations

import importlib
from typing import Any

jieba: Any = importlib.import_module("jieba")
psg: Any = importlib.import_module("jieba.posseg")
_pypinyin: Any = importlib.import_module("pypinyin")
lazy_pinyin: Any = _pypinyin.lazy_pinyin
load_phrases_dict: Any = _pypinyin.load_phrases_dict
load_single_dict: Any = _pypinyin.load_single_dict
Style: Any = _pypinyin.Style
# спринт 10 (M10-2): слог авторского пиньиня → инициаль и финаль тем же pypinyin, что и lazy_pinyin (strict)
_tone_convert: Any = importlib.import_module("pypinyin.contrib.tone_convert")
to_initials: Any = _tone_convert.to_initials
to_finals_tone3: Any = _tone_convert.to_finals_tone3
cn2an: Any = importlib.import_module("cn2an")
jieba.setLogLevel(30)  # без «Building prefix dict…» в журнале сервиса (WARNING)


def load_large_pinyin() -> None:
    """Словарь фраз pypinyin_dict (как в misaki): модуль — ~200 МБ данных, импортируется только когда нужен."""
    importlib.import_module("pypinyin_dict.phrase_pinyin_data.large_pinyin").load()
