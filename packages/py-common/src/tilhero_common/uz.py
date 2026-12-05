"""Узбекский текст: апострофы, ключ сравнения, письмо, основа слова (спринт 11, docs/sprint11/INTERNAL_API.md §0, §2).

Один источник правил для всех сервисов: ключ карточки memory, форма словаря catalog, проверка ответа lessons и
assessment, ключ кеша tts и проверка вывода ai-gateway считаются этими функциями — своих копий правил в сервисах нет.
Зеркало для TypeScript — `@tilhero/contracts/uz` (packages/contracts/src/uz.ts); одинаковость проверяют общие
тест-векторы `packages/contracts/uz-text-cases.json` (tests/test_uz.py и test/uz.test.ts пакета contracts).
Чистые функции без ввода-вывода.

Канон апострофов (К2): `ʻ` U+02BB — в `oʻ`, `gʻ`; `ʼ` U+02BC — тутук белгиси (`sanʼat`, `maʼno`, `moʼjiza`).
Апострофоподобные знаки ввода: `'` U+0027, `‘` U+2018, `’` U+2019, `` ` `` U+0060, `´` U+00B4, `ʻ`, `ʼ`.

- `canon` — приведение текста к канону по позиции: знак в начале слова (перед ним не буква) — кавычка, убирается;
  после `o O g G` — `ʻ`; после другой буквы — `ʼ`. Регистр и остальной текст не меняются. Несколько знаков подряд —
  один знак. Явный `ʼ` после o/g сохраняется (`moʼjiza` — тутук, а не `oʻ`): `canon` переписывает текст (кнопка
  админки «Привести апострофы», ответ ученика перед ИИ, вывод ИИ, озвучка) и не должен портить исключения.
- `uz_key` — ключ сравнения обеих сторон (контент и ввод ученика): NFC → апострофы по позиции без исключений (после
  o/g — всегда `ʻ`, поэтому `moʼjiza` контента и `mo'jiza` ученика совпадают) → нижний регистр → схлопнутые пробелы →
  без концевых `. ! ? …` и кавычек по краям.
- `strip_apostrophes` — ключ без `ʻ ʼ`: только для «почти верно» memory (ученик пропустил апостроф, Уточнение 2).
- `script_issue` / `script_suspect` — письмо: ошибка (кириллица, иероглифы, буквы вне узбекской латиницы) и
  предупреждение (`c` не в `ch`, буква `w` — бывают только в именах и брендах). Коды catalog: `UZ_SCRIPT`,
  `UZ_SCRIPT_SUSPECT`.
- `apostrophe_issues` — апострофы контента: ошибки (не-канонический знак, `ʻ` не после o/g) — `UZ_APOSTROPHE`;
  предупреждение (`ʼ` после o/g в слове не из исключений) — `UZ_APOSTROPHE_SUSPECT`. Исключение — слово, которое
  начинается с одной из основ списка (`moʼjizalar`, `moʼljal` — тоже исключения).
- `stems` / `contains_word` — слово в примере с учётом аффиксов (К3, INTERNAL_API §3.4, Уточнение 3): только проверка
  сида, админка и перевод по тапу; уроки и повторения словоформы не разбирают.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Final, Literal

OKINA: Final = "ʻ"  # ʻ — oʻ, gʻ
TUTUK: Final = "ʼ"  # ʼ — тутук белгиси
#: апострофоподобные знаки ввода (§0): ' ‘ ’ ` ´ ʻ ʼ
APOSTROPHE_LIKE: Final = "'‘’`´" + OKINA + TUTUK
#: не-канонические знаки в контенте (ошибка UZ_APOSTROPHE)
NON_CANONICAL: Final = "'‘’`´"
#: слова с тутуком после o (`ʼ` после o/g в них — не предупреждение); сравнение — по началу слова
TUTUK_EXCEPTIONS: Final[tuple[str, ...]] = (
    "moʼjiza", "moʼtadil", "moʼmin", "moʼl", "moʼjaz", "moʼtabar",
)
#: короткие аффиксы основы короче MIN_STEM знаков (§3.4)
SHORT_AFFIXES: Final[tuple[str, ...]] = (
    "ni", "ga", "da", "dan", "ning", "lar", "im", "ing", "i", "si", "m", "miz", "ngiz", "man", "san", "mi",
)
#: основа не короче — словоформа подходит, если начинается с основы
MIN_STEM: Final = 3

ScriptIssue = Literal["cyrillic", "hanzi", "foreign_letter"]
ScriptSuspect = Literal["c_not_ch", "letter_w"]
ApostropheError = Literal["non_canonical", "okina_position"]
ApostropheWarning = Literal["tutuk_after_og"]

_OG: Final = "oOgG"
_VOWELS: Final = "aeiou"
_DROP_VOWELS: Final = "iua"
# пробелы — явным списком (одинаково с TS: у \s в Python и JS разные наборы)
_WS: Final = "[ \t\n\r\f\v   -     　﻿]"
_WS_RUN: Final = re.compile(_WS + "+")
_ALTERNATIVES: Final = re.compile(_WS + "+/" + _WS + "+")
_TRAILING: Final = ".!?…"
_EDGE_QUOTES: Final = "\"«»“”„"
_CYRILLIC: Final = re.compile("[Ѐ-ԯᲀ-᲏ⷠ-ⷿꙀ-ꚟ]")
_HANZI: Final = re.compile("[〇㐀-䶿一-鿿豈-﫿\U00020000-\U0003ffff]")


@dataclass(frozen=True, slots=True)
class ApostropheIssues:
    """Ошибки (UZ_APOSTROPHE) и предупреждения (UZ_APOSTROPHE_SUSPECT) — коды без повторов, в постоянном порядке."""

    errors: tuple[ApostropheError, ...] = ()
    warnings: tuple[ApostropheWarning, ...] = ()


def _cat(ch: str) -> str:
    return unicodedata.category(ch)[0]


def _is_letter(ch: str) -> bool:
    return _cat(ch) == "L"  # Lu Ll Lt Lm Lo — как \p{L}; ʻ и ʼ — буквы-модификаторы (Lm)


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _apostrophes(text: str, *, keep_tutuk: bool) -> str:
    """Апострофоподобные знаки по позиции; серия знаков подряд — один знак."""
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch not in APOSTROPHE_LIKE:
            out.append(ch)
            i += 1
            continue
        j = i
        while j < n and text[j] in APOSTROPHE_LIKE:
            j += 1
        prev = text[i - 1] if i > 0 else ""
        if prev and _is_letter(prev):
            if prev in _OG:
                explicit_tutuk = keep_tutuk and all(c == TUTUK for c in text[i:j])
                out.append(TUTUK if explicit_tutuk else OKINA)
            else:
                out.append(TUTUK)
        # в начале слова (перед знаком не буква) — кавычка: убирается
        i = j
    return "".join(out)


def canon(text: str) -> str:
    """NFC и канон апострофов по позиции (регистр сохраняется; явный `ʼ` после o/g — сохраняется)."""
    return _apostrophes(_nfc(text), keep_tutuk=True)


def _strip_edges(text: str) -> str:
    prev = None
    while prev != text:
        prev = text
        text = text.strip(" ")
        if text and text[-1] in _TRAILING:
            text = text[:-1]
        if text and text[0] in _EDGE_QUOTES:
            text = text[1:]
        if text and text[-1] in _EDGE_QUOTES:
            text = text[:-1]
    return text


def uz_key(text: str) -> str:
    """Ключ сравнения (§0): NFC → апострофы по позиции → нижний регистр → пробелы → без концевых . ! ? … и кавычек."""
    key = _apostrophes(_nfc(text), keep_tutuk=False).lower()
    return _strip_edges(_WS_RUN.sub(" ", key))


def strip_apostrophes(key: str) -> str:
    """Ключ без апострофов (`oʻzbek` → `ozbek`) — только для «почти верно»."""
    return "".join(ch for ch in key if ch not in APOSTROPHE_LIKE)


def script_issue(text: str) -> ScriptIssue | None:
    """Ошибка письма или None: кириллица → иероглифы → буквы вне узбекской латиницы (ş ğ ç ö ü ı, любые с
    диакритикой, отдельные диакритические знаки). Цифры, знаки препинания, `ʻ ʼ` и апострофы — не ошибка письма."""
    cyrillic = hanzi = foreign = False
    for ch in _nfc(text):
        if _CYRILLIC.match(ch):
            cyrillic = True
        elif _HANZI.match(ch):
            hanzi = True
        elif ch in (OKINA, TUTUK) or ("a" <= ch <= "z") or ("A" <= ch <= "Z"):
            continue
        elif _cat(ch) in ("L", "M"):
            foreign = True
    if cyrillic:
        return "cyrillic"
    if hanzi:
        return "hanzi"
    return "foreign_letter" if foreign else None


def script_suspect(text: str) -> ScriptSuspect | None:
    """Предупреждение письма или None: `c` не в `ch` → буква `w`."""
    s = _nfc(text)
    c_alone = any(ch in "cC" and s[i + 1:i + 2] not in ("h", "H") for i, ch in enumerate(s))
    if c_alone:
        return "c_not_ch"
    return "letter_w" if any(ch in "wW" for ch in s) else None


def _word_at(text: str, i: int) -> str:
    start, end = i, i + 1
    while start > 0 and _is_letter(text[start - 1]):
        start -= 1
    while end < len(text) and _is_letter(text[end]):
        end += 1
    return text[start:end].lower()


def apostrophe_issues(text: str) -> ApostropheIssues:
    """Апострофы текста контента: ошибки — не-канонический знак (' ‘ ’ ` ´), `ʻ` не после o/g; предупреждение —
    `ʼ` после o/g в слове, которое не начинается с исключения (TUTUK_EXCEPTIONS)."""
    s = _nfc(text)
    non_canonical = okina_position = tutuk_after_og = False
    for i, ch in enumerate(s):
        prev = s[i - 1] if i > 0 else ""
        if ch in NON_CANONICAL:
            non_canonical = True
        elif ch == OKINA:
            okina_position = okina_position or not (prev and prev in _OG)
        elif ch == TUTUK and prev and prev in _OG:
            word = _word_at(s, i)
            tutuk_after_og = tutuk_after_og or not any(word.startswith(ex) for ex in TUTUK_EXCEPTIONS)
    errors: list[ApostropheError] = []
    if non_canonical:
        errors.append("non_canonical")
    if okina_position:
        errors.append("okina_position")
    warnings: tuple[ApostropheWarning, ...] = ("tutuk_after_og",) if tutuk_after_og else ()
    return ApostropheIssues(tuple(errors), warnings)


def _is_consonant_end(chars: Sequence[str], end: int) -> int | None:
    """Начало согласной, которая кончается в позиции end (`gʻ` — одна согласная, `oʻ` — гласная), иначе None."""
    if end < 0:
        return None
    ch = chars[end]
    if ch == OKINA:
        return end - 1 if end >= 1 and chars[end - 1] == "g" else None
    if ch == TUTUK:
        return end
    return end if _is_letter(ch) and ch not in _VOWELS else None


def _vowel_drop(word: str) -> str | None:
    """Выпадение гласной последнего слога у слов …C[iua]C длиной ≥ 4: oʻgʻil → oʻgʻl, burun → burn."""
    chars = list(word)
    if len(chars) < 4:
        return None
    last = _is_consonant_end(chars, len(chars) - 1)
    if last is None:
        return None
    vowel = last - 1
    if vowel < 1 or chars[vowel] not in _DROP_VOWELS or _is_consonant_end(chars, vowel - 1) is None:
        return None
    return "".join(chars[:vowel] + chars[vowel + 1:])


def stems(word: str) -> list[str]:
    """Варианты основы слова (по ключу uz_key, без повторов): само слово; глагол на -moq — без -moq; конечные k → g,
    q → gʻ; выпадение гласной последнего слога (§3.4)."""
    w = uz_key(word)
    out = [w]
    if len(w) > 3 and w.endswith("moq"):
        out.append(w[:-3])
    if w.endswith("k"):
        out.append(w[:-1] + "g")
    if w.endswith("q"):
        out.append(w[:-1] + "g" + OKINA)
    dropped = _vowel_drop(w)
    if dropped:
        out.append(dropped)
    unique: list[str] = []
    for s in out:
        if s and s not in unique:
            unique.append(s)
    return unique


def _words(key: str) -> list[str]:
    """Слова ключа: буквы (с `ʻ ʼ`) и цифры, дефис внутри слова (`tez-tez` — одно слово)."""
    out: list[str] = []
    cur: list[str] = []

    def flush() -> None:
        word = "".join(cur).rstrip("-")
        if word:
            out.append(word)
        cur.clear()

    for ch in key:
        if _cat(ch) in ("L", "N"):
            cur.append(ch)
        elif ch == "-" and cur:
            cur.append(ch)
        else:
            flush()
    flush()
    return out


def _form_matches(token: str, word: str) -> bool:
    for stem in stems(word):
        if len(stem) >= MIN_STEM:
            if token.startswith(stem):
                return True
        elif token == stem or any(token == stem + affix for affix in SHORT_AFFIXES):
            return True
    return False


def contains_word(text: str, word: str, forms: Iterable[str] = ()) -> bool:
    """Есть ли слово в тексте с учётом аффиксов (К3): варианты слова через « / » и формы `forms`; у многословного
    слова все слова, кроме последнего, совпадают точно, последнее — по основе (`stems`)."""
    tokens = _words(uz_key(text))
    variants = [p for p in _ALTERNATIVES.split(word) if p.strip()] + list(forms)
    for variant in variants:
        want = _words(uz_key(variant))
        if not want:
            continue
        head, last = want[:-1], want[-1]
        for i in range(len(tokens) - len(want) + 1):
            if tokens[i:i + len(head)] == head and _form_matches(tokens[i + len(head)], last):
                return True
    return False


__all__ = [
    "APOSTROPHE_LIKE",
    "MIN_STEM",
    "NON_CANONICAL",
    "OKINA",
    "SHORT_AFFIXES",
    "TUTUK",
    "TUTUK_EXCEPTIONS",
    "ApostropheError",
    "ApostropheIssues",
    "ApostropheWarning",
    "ScriptIssue",
    "ScriptSuspect",
    "apostrophe_issues",
    "canon",
    "contains_word",
    "script_issue",
    "script_suspect",
    "stems",
    "strip_apostrophes",
    "uz_key",
]
