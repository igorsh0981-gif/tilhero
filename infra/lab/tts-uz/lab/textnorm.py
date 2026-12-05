"""Нормализация узбекского текста (латиница) перед синтезом.

Канон контента (К2 спринта 11): oʻ / gʻ — U+02BB «ʻ», тутук белгиси — U+02BC «ʼ». Модели обучены на разных
апострофах: Chatterbox-uz — только ASCII «'» (карточка UAzimov), Navoiy — свой нормализатор uztts (в примере карточки
ASCII «'»), SpeechT5 — словарь символов SentencePiece без «ʻ ʼ». Поэтому: любой апостроф → канон по позиции
(после o/g — ʻ, иначе — ʼ), затем числа цифрами → слова, затем стиль апострофа модели.

Модуль без внешних зависимостей: его же можно перенести в services/tts при интеграции.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable

OKINA = "ʻ"  # ʻ — oʻ, gʻ
TUTUQ = "ʼ"  # ʼ — тутук белгиси
# ' ‘ ’ ` ´ ʻ ʼ — всё, что ученики и авторы ставят вместо ʻ и ʼ
APOSTROPHES = "'‘’`´" + OKINA + TUTUQ

STYLES = ("canon", "ascii", "rsquo")

_UNITS = ("nol", "bir", "ikki", "uch", f"to{OKINA}rt", "besh", "olti", "yetti", "sakkiz", f"to{OKINA}qqiz")
_TENS = (
    "",
    f"o{OKINA}n",
    "yigirma",
    f"o{OKINA}ttiz",
    "qirq",
    "ellik",
    "oltmish",
    "yetmish",
    "sakson",
    f"to{OKINA}qson",
)
_SCALES = ((10**9, "milliard"), (10**6, "million"), (1000, "ming"))
_VOWELS = set("aeiou" + "AEIOU")


def canonical(text: str) -> str:
    """Любой апостроф → канон: после o/g (без учёта регистра) — ʻ, иначе — ʼ."""
    out: list[str] = []
    for i, ch in enumerate(text):
        if ch in APOSTROPHES:
            prev = text[i - 1] if i > 0 else ""
            out.append(OKINA if prev in "oOgG" else TUTUQ)
        else:
            out.append(ch)
    return "".join(out)


def apply_style(text: str, style: str) -> str:
    """Стиль апострофа модели: canon — ʻ/ʼ как в контенте; ascii — оба «'»; rsquo — оба «’»."""
    if style == "canon":
        return text
    if style == "ascii":
        return text.replace(OKINA, "'").replace(TUTUQ, "'")
    if style == "rsquo":
        return text.replace(OKINA, "’").replace(TUTUQ, "’")
    raise ValueError(f"unknown apostrophe style: {style}")


def _below_thousand(n: int) -> list[str]:
    words: list[str] = []
    hundreds, rest = divmod(n, 100)
    if hundreds:
        words += ["yuz"] if hundreds == 1 else [_UNITS[hundreds], "yuz"]
    tens, units = divmod(rest, 10)
    if tens:
        words.append(_TENS[tens])
    if units:
        words.append(_UNITS[units])
    return words


def number_words(n: int) -> str:
    """Количественное числительное: 12000 → «oʻn ikki ming», 1991 → «bir ming toʻqqiz yuz toʻqson bir»."""
    if n < 0:
        return "minus " + number_words(-n)
    if n == 0:
        return _UNITS[0]
    words: list[str] = []
    for value, name in _SCALES:
        chunk, n = divmod(n, value)
        if chunk:
            words += [*_below_thousand(chunk), name]
    words += _below_thousand(n)
    return " ".join(words)


def ordinal_words(n: int) -> str:
    """Порядковое: 1 → birinchi, 2 → ikkinchi, 20 → yigirmanchi, 1991 → … toʻqson birinchi."""
    base = number_words(n)
    return base + ("nchi" if base[-1] in _VOWELS else "inchi")


_THOUSANDS_SPACED = re.compile(r"(?<!\d)(\d{1,3})(?:[   ](\d{3}))+(?!\d)")
_TIME = re.compile(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)")
_ORDINAL = re.compile(r"(?<!\d)(\d+)-(?=[^\W\d_])")
_DIGITS = re.compile(r"\d+")


def expand_numbers(text: str) -> str:
    """Цифры → слова: «12 000» → oʻn ikki ming, «9:30» → toʻqqiz oʻttiz, «1991-yil» → … birinchi yil, «5» → besh."""
    text = _THOUSANDS_SPACED.sub(lambda m: re.sub(r"[   ]", "", m.group(0)), text)

    def _time(m: re.Match[str]) -> str:
        hours, minutes = int(m.group(1)), int(m.group(2))
        return number_words(hours) + ("" if minutes == 0 else " " + number_words(minutes))

    text = _TIME.sub(_time, text)
    text = _ORDINAL.sub(lambda m: ordinal_words(int(m.group(1))) + " ", text)
    return _DIGITS.sub(lambda m: number_words(int(m.group(0))), text)


def collapse_spaces(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def normalize(text: str, style: str = "canon") -> str:
    """Канон апострофов → числа словами → стиль апострофа модели → пробелы."""
    return collapse_spaces(apply_style(expand_numbers(canonical(text)), style))


def oov_chars(texts: Iterable[str], known: Callable[[str], bool]) -> list[str]:
    """Символы текстов, которых нет в словаре модели (known(ch) == False), без пробелов; порядок первого появления."""
    seen: dict[str, None] = {}
    for text in texts:
        for ch in text:
            if not ch.isspace() and ch not in seen and not known(ch):
                seen[ch] = None
    return list(seen)


def describe_chars(chars: Iterable[str]) -> list[str]:
    """«ʻ U+02BB» — для лога и страницы."""
    return [f"{ch} U+{ord(ch):04X}" for ch in chars]
