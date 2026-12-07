"""Текст для SpeechT5-uz (перенос `infra/lab/tts-uz/lab/textnorm.py` стенда, ветка `lab/tts-uz`).

Запрос tts приходит уже в каноне апострофов (`oʻ gʻ` — U+02BB, тутук — U+02BC; README tts, «Контракт удалённого
движка»). Правила письма и канон — только из общего модуля `tilhero_common.uz` (своих копий нет): сервис ещё раз
приводит текст к канону (`canon` идемпотентен), так что «O'zbek» и «Oʻzbek» звучат одинаково и при прямом вызове.

Модель обучена на другом написании, поэтому перед синтезом (как на стенде):
1. цифры → слова: «12 000» → `oʻn ikki ming`, «9:30» → `toʻqqiz oʻttiz`, «1991-yil» → `… toʻqson birinchi yil`;
2. типографика: кавычки убираются, тире — пауза (запятая), «…» — три точки;
3. апострофы канона → ASCII «'» (словарь символов SentencePiece модели без «ʻ ʼ»; если и «'» нет в словаре — апостроф
   убирается, как решала обёртка стенда);
4. символ вне словаря модели: буква с диакритикой — её основа (`ş` → `s`), знак — пробел, прочее — убирается (иначе
   токенизатор дал бы `<unk>` и неразборчивый звук).
Длинный текст (больше `TTS_UZ_SEGMENT_CHARS`) делится по предложениям, затем по запятым и словам; части склеиваются
с паузой (`synth.py`). Текст в лог не пишется.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from typing import Final, Literal

from tilhero_common.uz import OKINA, TUTUK, canon, script_issue

ApostropheStyle = Literal["ascii", "drop"]

_UNITS: Final = ("nol", "bir", "ikki", "uch", f"to{OKINA}rt", "besh", "olti", "yetti", "sakkiz", f"to{OKINA}qqiz")
_TENS: Final = ("", f"o{OKINA}n", "yigirma", f"o{OKINA}ttiz", "qirq", "ellik", "oltmish", "yetmish", "sakson",
                f"to{OKINA}qson")
_SCALES: Final = ((10**9, "milliard"), (10**6, "million"), (1000, "ming"))
_VOWELS: Final = frozenset("aeiouAEIOU")

_SPACES: Final = re.compile(r"\s+")
_LATIN: Final = re.compile(r"[A-Za-z]")
_THOUSANDS_SPACED: Final = re.compile(r"(?<!\d)(\d{1,3})(?:[   ](\d{3}))+(?!\d)")
_TIME: Final = re.compile(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)")
_ORDINAL: Final = re.compile(r"(?<!\d)(\d+)-(?=[^\W\d_])")
_DIGITS: Final = re.compile(r"\d+")
_SPACE_BEFORE_MARK: Final = re.compile(r"\s+([,.!?;:])")
_SENTENCE: Final = re.compile(r"(?<=[.!?…])\s+")
_CLAUSE: Final = re.compile(r"(?<=[,;:])\s+")
# типографика: кавычки — без звука, тире — пауза, многоточие — точки
_TYPO: Final = str.maketrans({"«": None, "»": None, "“": None, "”": None, "„": None, "‟": None, "\"": None,
                              "‹": None, "›": None, "—": ",", "–": ",", "…": "..."})


# ---------------------------------------------------------------- запрос


def request_text(text: str, max_chars: int) -> str | None:
    """Текст запроса в каноне апострофов со схлопнутыми пробелами или None: пусто, длиннее лимита, нет латинской буквы,
    кириллица или иероглифы (как проверка `uz-*` у tts — 422 TEXT_INVALID)."""
    norm = _SPACES.sub(" ", canon(text)).strip()
    if not norm or len(norm) > max_chars or not _LATIN.search(norm):
        return None
    if script_issue(norm) in ("cyrillic", "hanzi"):
        return None
    return norm


# ---------------------------------------------------------------- числа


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


def expand_numbers(text: str) -> str:
    """Цифры → слова: «12 000» → oʻn ikki ming, «9:30» → toʻqqiz oʻttiz, «1991-yil» → … birinchi yil, «5» → besh.
    Длинные числа (больше 12 цифр — не числа курса) читаются по цифрам."""
    text = _THOUSANDS_SPACED.sub(lambda m: re.sub(r"[   ]", "", m.group(0)), text)

    def _time(m: re.Match[str]) -> str:
        hours, minutes = int(m.group(1)), int(m.group(2))
        return number_words(hours) + ("" if minutes == 0 else " " + number_words(minutes))

    def _number(m: re.Match[str]) -> str:
        digits = m.group(0)
        if len(digits) > 12:
            return " ".join(_UNITS[int(d)] for d in digits)
        return number_words(int(digits))

    text = _TIME.sub(_time, text)
    text = _ORDINAL.sub(lambda m: (ordinal_words(int(m.group(1))) if len(m.group(1)) <= 12 else m.group(1)) + " ",
                        text)
    return _DIGITS.sub(_number, text)


# ---------------------------------------------------------------- написание модели


def model_text(text: str, style: ApostropheStyle, known: Callable[[str], bool]) -> tuple[str, int]:
    """Текст в каноне → написание модели: числа словами, типографика, апостроф модели, символы вне словаря. →
    (текст, число убранных символов вне словаря)."""
    out = expand_numbers(text).translate(_TYPO)
    apostrophe = "'" if style == "ascii" else ""
    out = out.replace(OKINA, apostrophe).replace(TUTUK, apostrophe)
    chars: list[str] = []
    dropped = 0
    for ch in out:
        if ch.isspace() or known(ch):
            chars.append(" " if ch.isspace() else ch)
            continue
        base = "".join(c for c in unicodedata.normalize("NFKD", ch) if not unicodedata.combining(c))
        if base and base != ch and all(known(c) for c in base):
            chars.append(base)
        elif unicodedata.category(ch)[0] in ("P", "S"):
            chars.append(" ")
            dropped += 1
        else:
            dropped += 1
    text = _SPACE_BEFORE_MARK.sub(r"\1", _SPACES.sub(" ", "".join(chars))).strip()
    return text, dropped


# ---------------------------------------------------------------- длинный текст


def _by_words(text: str, limit: int) -> list[str]:
    parts: list[str] = []
    current = ""
    for word in text.split(" "):
        while len(word) > limit:  # слово длиннее части — режется (в тексте курса таких нет)
            if current:
                parts.append(current)
                current = ""
            parts.append(word[:limit])
            word = word[limit:]
        if current and len(current) + 1 + len(word) > limit:
            parts.append(current)
            current = word
        else:
            current = f"{current} {word}" if current else word
    if current:
        parts.append(current)
    return parts


def split_segments(text: str, limit: int) -> list[str]:
    """Части для синтеза: текст не длиннее limit — одной частью (как на стенде); иначе по предложениям, длинное
    предложение — по запятым, затем по словам; соседние короткие части собираются обратно до limit."""
    text = _SPACES.sub(" ", text).strip()
    if len(text) <= limit:
        return [text] if text else []
    pieces: list[str] = []
    for sentence in _SENTENCE.split(text):
        if len(sentence) <= limit:
            pieces.append(sentence)
            continue
        for clause in _CLAUSE.split(sentence):
            pieces.extend([clause] if len(clause) <= limit else _by_words(clause, limit))
    segments: list[str] = []
    current = ""
    for piece in (p for p in pieces if p):
        if current and len(current) + 1 + len(piece) <= limit:
            current = f"{current} {piece}"
        else:
            if current:
                segments.append(current)
            current = piece
    if current:
        segments.append(current)
    return segments
