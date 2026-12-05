"""Китайский в memory (спринт 10, К2, К8, INTERNAL_API спринта 10 §4) — правила, не ИИ.

- Текст на изучаемом языке (`text_en`, `example_en`, К1) — упрощённые иероглифы; рядом пиньинь (тоновыми знаками).
- «Повторение дня» и «Учить» — только задания с выбором (у большинства учеников нет китайской клавиатуры):
  знакомство → узнавание (`meaning_choice` — перевод по иероглифам, `listen_choice` — иероглифы на слух) →
  «воспроизведение» выбором (`hanzi_choice` — иероглифы по переводу, `pinyin_choice` — пиньинь по иероглифам: верный,
  тоновые варианты, пиньинь других слов).
- Слово в примере ищется подстрокой (пробелов в китайском нет, К2) — `normalize.locate` для форм с иероглифами;
  «словом» (kind word) считается запись без знаков препинания длиной до 4 иероглифов, остальное — фраза.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Final

ZH: Final = "zh"
HAN_RE: Final = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
PUNCT: Final = frozenset("，。？！、；：…—·,.?!;:\"'«»“”（）() ")
WORD_MAX_HANZI: Final = 4

# тоновые знаки: гласная → варианты 1–4 тона (строчные и прописные)
_TONES: Final[dict[str, str]] = {
    "a": "āáǎà", "e": "ēéěè", "i": "īíǐì", "o": "ōóǒò", "u": "ūúǔù", "ü": "ǖǘǚǜ",
    "A": "ĀÁǍÀ", "E": "ĒÉĚÈ", "I": "ĪÍǏÌ", "O": "ŌÓǑÒ", "U": "ŪÚǓÙ", "Ü": "ǕǗǙǛ",
}
_MARKED: Final[dict[str, tuple[str, int]]] = {ch: (base, i) for base, row in _TONES.items()
                                              for i, ch in enumerate(row)}


def has_hanzi(text: str | None) -> bool:
    return bool(text) and HAN_RE.search(text or "") is not None


def kind_of(text: str) -> str:
    """word — без знаков препинания и не длиннее 4 иероглифов; иначе phrase."""
    s = text.strip()
    if any(ch in PUNCT for ch in s):
        return "phrase"
    return "word" if len(HAN_RE.findall(s)) <= WORD_MAX_HANZI else "phrase"


def norm_pinyin(value: str) -> str:
    """Сравнение вариантов пиньиня: NFC, без регистра и лишних пробелов."""
    return " ".join(unicodedata.normalize("NFC", value).lower().split())


def tone_variants(pinyin: str) -> list[str]:
    """Тоновые варианты: у каждого слога со знаком тона — те же буквы с другими тонами (по порядку слогов и тонов).
    Лёгкий тон (без знака) не варьируется."""
    s = unicodedata.normalize("NFC", pinyin)
    out: list[str] = []
    seen = {norm_pinyin(s)}
    for i, ch in enumerate(s):
        marked = _MARKED.get(ch)
        if marked is None:
            continue
        base, tone = marked
        for t, other in enumerate(_TONES[base]):
            if t == tone:
                continue
            variant = s[:i] + other + s[i + 1:]
            if norm_pinyin(variant) not in seen:
                seen.add(norm_pinyin(variant))
                out.append(variant)
    return out

