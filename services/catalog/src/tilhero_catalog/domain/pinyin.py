"""Пиньинь китайского контента (INTERNAL_API спринта 10 §0, §1.3; PLAN К3). Чистые функции.

Пиньинь — авторский, тоновыми знаками (не цифрами): латинские буквы, `ü`, гласные со знаками тона
(āáǎà ēéěè īíǐì ōóǒò ūúǔù ǖǘǚǜ), пробел, апостроф, знаки препинания. Слоги — по пробелам, апострофам, знакам и по
разбору слитного написания на стандартные слоги пиньиня (инвентарь — из словаря pypinyin, без междометий m, n, ng,
hm, hng); внутри слитного слова слог не начинается с a/o/e (иначе нужен апостроф: xī'ān), знак тона — не больше
одного на слог и на своей гласной (a/e, в ou — o, иначе последняя гласная). Эризация: слог может кончаться на `r`
вместо отдельного 儿 (一点儿 — yìdiǎnr).

- `problem(pinyin)` — PINYIN_FORMAT: недопустимые символы, цифры тонов, нет слогов, слог не из пиньиня, знак тона.
- `count_problem(text, pinyin)` — PINYIN_MISMATCH: слогов (с учётом эризации) ≠ иероглифов. Текст с арабскими цифрами
  не сверяется (3点 — sān diǎn: число слогов цифр не выводится).
- `suspects(text, pinyin)` — PINYIN_SUSPECT (предупреждение): слог или тон, которых нет среди чтений иероглифа в
  pypinyin (фраза и все чтения знака). Лёгкий тон (без знака) допустим внутри слитного слова (xièxie, péngyou) и там,
  где словарь его знает (ma, le, de); 一 и 不 — тоны «как произносятся» (yí gè, bú shì) есть среди чтений; сандхи
  третьего тона не отмечается — словарный тон совпадает.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import cache
from typing import Final

from tilhero_catalog.domain.text import HANZI_RE

# гласная со знаком тона → (гласная, тон)
_TONED: Final[dict[str, tuple[str, int]]] = {}
for _base, _marks in (("a", "āáǎà"), ("e", "ēéěè"), ("i", "īíǐì"), ("o", "ōóǒò"), ("u", "ūúǔù"), ("ü", "ǖǘǚǜ")):
    for _i, _m in enumerate(_marks):
        _TONED[_m] = (_base, _i + 1)
        _TONED[_m.upper()] = (_base, _i + 1)
_LETTERS: Final = "a-zA-ZüÜ" + "".join(_TONED)
_LETTER_RE: Final = re.compile(f"[{_LETTERS}]")
# §0: пробел, апостроф, знаки , . ? ! ， 。 ？ ！ … - · ; ещё « / » вариантов, ___ пропуска, двоеточие и кавычки реплик
_PUNCT: Final = " '’,.?!，。？！…-·/_:;：；\"“”«»()（）—–~"
_ALLOWED_RE: Final = re.compile(f"[{_LETTERS}{re.escape(_PUNCT)}]")
_CHUNK_RE: Final = re.compile(f"[{_LETTERS}]+")
_VOWELS: Final = "aeiouü"


class PinyinError(ValueError):
    """Пиньинь не по формату (сообщение — для методиста, RU)."""


@dataclass(frozen=True)
class Syllable:
    text: str  # как написан (нижний регистр), со знаком тона и «r» эризации
    base: str  # без тона и без «r» эризации: hao, lü
    tone: int  # 1..4; 5 — лёгкий (без знака)
    erhua: bool  # «r» вместо отдельного 儿
    first: bool  # первый слог слитного написания (после пробела, апострофа или знака)


@cache
def inventory() -> frozenset[str]:
    """Стандартные слоги пиньиня без тона (из словаря pypinyin), без междометий без гласных (m, n, ng, hm, hng)."""
    from pypinyin.pinyin_dict import pinyin_dict

    out: set[str] = set()
    for value in pinyin_dict.values():
        for reading in str(value).split(","):
            base = _toneless(reading)[0]
            if any(v in base for v in _VOWELS):
                out.add(base)
    return frozenset(out)


def _toneless(text: str) -> tuple[str, list[tuple[int, int]]]:
    """(слог без знаков тона в нижнем регистре, [(позиция, тон)] знаков)."""
    out: list[str] = []
    marks: list[tuple[int, int]] = []
    for ch in unicodedata.normalize("NFC", text):
        if ch in _TONED:
            base, tone = _TONED[ch]
            marks.append((len(out), tone))
            out.append(base)
        else:
            out.append(ch.lower())
    return "".join(out), marks


def _mark_position(base: str) -> int:
    """Где стоит знак тона: a или e; в ou — o; иначе последняя гласная."""
    for v in ("a", "e"):
        if v in base:
            return base.index(v)
    if "ou" in base:
        return base.index("o")
    return max(i for i, ch in enumerate(base) if ch in _VOWELS)


def _segment(chunk: str) -> list[tuple[str, bool]] | None:
    """Слитное написание без тонов → [(слог, эризация)]: без слогов на a/o/e после первого, меньше эризаций, меньше
    слогов. Нет разбора — None."""
    syllables = inventory()
    n = len(chunk)
    best: list[tuple[int, int, list[tuple[str, bool]]] | None] = [None] * (n + 1)
    best[0] = (0, 0, [])
    for i in range(n):
        cur = best[i]
        if cur is None:
            continue
        for j in range(i + 1, min(n, i + 7) + 1):
            piece = chunk[i:j]
            options: list[tuple[str, bool]] = []
            if piece in syllables:
                options.append((piece, False))
            if len(piece) > 1 and piece.endswith("r") and piece[:-1] in syllables and piece[:-1] != "er":
                options.append((piece[:-1], True))
            for syl, er in options:
                if i > 0 and syl[0] in "aoe":
                    continue
                cand = (cur[0] + int(er), cur[1] + 1, [*cur[2], (syl, er)])
                old = best[j]
                if old is None or cand[:2] < old[:2]:
                    best[j] = cand
    end = best[n]
    return end[2] if end is not None else None


def parse(pinyin: str) -> list[Syllable]:
    """Слоги пиньиня; не по формату — PinyinError."""
    text = unicodedata.normalize("NFC", pinyin)
    digits = sorted({ch for ch in text if ch.isdigit()})
    if digits:
        raise PinyinError("Тоны — знаками над гласными (nǐ hǎo), а не цифрами (ni3 hao3)")
    bad = sorted({ch for ch in text if not _ALLOWED_RE.fullmatch(ch)})
    if bad:
        raise PinyinError("Недопустимые символы в пиньине: " + " ".join(bad[:10]))
    out: list[Syllable] = []
    for chunk in _CHUNK_RE.findall(text):
        base, marks = _toneless(chunk)
        parts = _segment(base)
        if parts is None:
            raise PinyinError(f"«{chunk}» не разбирается на слоги пиньиня")
        pos = 0
        for k, (syl, er) in enumerate(parts):
            width = len(syl) + int(er)
            own = [(p - pos, t) for p, t in marks if pos <= p < pos + width]
            if len(own) > 1:
                raise PinyinError(f"В слоге «{chunk[pos:pos + width]}» больше одного знака тона")
            tone = 5
            if own:
                at, tone = own[0]
                if at != _mark_position(syl):
                    raise PinyinError(f"Знак тона в слоге «{chunk[pos:pos + width]}» — не на той гласной")
            out.append(Syllable(chunk[pos:pos + width].lower(), syl, tone, er, k == 0))
            pos += width
    if not out:
        raise PinyinError("В пиньине нет слогов")
    return out


def problem(pinyin: str) -> str | None:
    """PINYIN_FORMAT: сообщение или None."""
    try:
        parse(pinyin)
    except PinyinError as exc:
        return str(exc)
    return None


def _has_digits(text: str) -> bool:
    return any(ch.isdigit() for ch in text)


def count_problem(text: str, pinyin: str) -> str | None:
    """PINYIN_MISMATCH: число слогов (эризация «r» — за 儿) ≠ числу иероглифов. Пиньинь не по формату — None (это
    PINYIN_FORMAT)."""
    try:
        syllables = parse(pinyin)
    except PinyinError:
        return None
    if _has_digits(text):
        return None
    hanzi = HANZI_RE.findall(text)
    erhua = sum(1 for s in syllables if s.erhua)
    if len(syllables) + erhua == len(hanzi) and erhua <= hanzi.count("儿"):
        return None
    return f"Слогов пиньиня {len(syllables)}" + (f" (+{erhua} «r» за 儿)" if erhua else "") + \
        f", иероглифов {len(hanzi)} — должно совпадать"


@cache
def _readings(ch: str) -> frozenset[tuple[str, int]]:
    """Чтения иероглифа в pypinyin: (слог без тона, тон)."""
    from pypinyin import Style, pinyin

    out: set[tuple[str, int]] = set()
    for reading in pinyin(ch, style=Style.TONE, heteronym=True)[0]:
        base, marks = _toneless(reading)
        out.add((base, marks[0][1] if marks else 5))
    return frozenset(out)


def _phrase_readings(hanzi: str) -> list[tuple[str, int] | None]:
    from pypinyin import Style, pinyin

    items = pinyin(hanzi, style=Style.TONE)
    if len(items) != len(hanzi):
        return [None] * len(hanzi)
    out: list[tuple[str, int] | None] = []
    for item in items:
        base, marks = _toneless(item[0])
        out.append((base, marks[0][1] if marks else 5))
    return out


# Частицы и служебные слоги, которые в учебниках пишутся лёгким тоном отдельным словом (过 guo, 着 zhe, 了 le …), —
# в словаре pypinyin их лёгкого чтения нет или оно не выбрано: без исключения — ложные PINYIN_SUSPECT
# (интеграция, спринт 10).
_NEUTRAL_OK: Final[frozenset[str]] = frozenset("过着了的地得么们子头吧呢吗啊个")


def suspects(text: str, pinyin: str) -> list[str]:
    """PINYIN_SUSPECT: «好 — hāo (словарь: hǎo, hào)» по каждому сомнительному слогу. Пиньинь не по формату, число
    слогов не совпадает или в тексте цифры — пусто (это ошибки других кодов)."""
    try:
        syllables = parse(pinyin)
    except PinyinError:
        return []
    if _has_digits(text) or count_problem(text, pinyin) is not None:
        return []
    chars = HANZI_RE.findall(text)
    phrase = _phrase_readings("".join(chars))
    out: list[str] = []
    i = 0
    for s in syllables:
        if i >= len(chars):
            break
        ch = chars[i]
        cands = set(_readings(ch))
        in_phrase = phrase[i]
        if in_phrase is not None:
            cands.add(in_phrase)
        i += 1
        if s.erhua:
            if i >= len(chars) or chars[i] != "儿":
                return out  # «r» не перед 儿 — сверка дальше не выравнивается
            i += 1
        bases = {b for b, _ in cands}
        tones = {t for b, t in cands if b == s.base}
        known = ", ".join(sorted({_show(b, t) for b, t in cands}))
        if s.base not in bases:
            out.append(f"{ch} — {s.text} (словарь: {known})")
        elif s.tone == 5:
            if 5 not in tones and s.first and ch not in _NEUTRAL_OK:
                out.append(f"{ch} — {s.text} без знака тона (словарь: {known})")
        elif s.tone not in tones:
            out.append(f"{ch} — {s.text} (словарь: {known})")
    return out


def _show(base: str, tone: int) -> str:
    """Слог со знаком тона для сообщения: (hao, 3) → hǎo."""
    if tone == 5:
        return base
    at = _mark_position(base)
    vowel = base[at]
    marks = {"a": "āáǎà", "e": "ēéěè", "i": "īíǐì", "o": "ōóǒò", "u": "ūúǔù", "ü": "ǖǘǚǜ"}[vowel]
    return base[:at] + marks[tone - 1] + base[at + 1:]
