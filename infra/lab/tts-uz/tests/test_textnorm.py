"""Нормализация узбекского текста стенда: апострофы К2 и числа словами."""

from __future__ import annotations

import pytest
from lab.phrases import PHRASES
from lab.textnorm import (
    OKINA,
    TUTUQ,
    apply_style,
    canonical,
    expand_numbers,
    normalize,
    number_words,
    oov_chars,
    ordinal_words,
)


def test_canonical_by_position() -> None:
    assert canonical("o'qituvchi g`isht ma'lumot San’at O‘zbek") == (
        f"o{OKINA}qituvchi g{OKINA}isht ma{TUTUQ}lumot San{TUTUQ}at O{OKINA}zbek"
    )
    assert canonical(f"o{TUTUQ}q") == f"o{OKINA}q"


@pytest.mark.parametrize(
    ("style", "expected"),
    [("canon", f"o{OKINA}q ma{TUTUQ}no"), ("ascii", "o'q ma'no"), ("rsquo", "o’q ma’no")],
)
def test_styles(style: str, expected: str) -> None:
    assert apply_style(f"o{OKINA}q ma{TUTUQ}no", style) == expected


@pytest.mark.parametrize(
    ("n", "words"),
    [
        (0, "nol"),
        (4, f"to{OKINA}rt"),
        (19, f"o{OKINA}n to{OKINA}qqiz"),
        (100, "yuz"),
        (120, "yuz yigirma"),
        (999, f"to{OKINA}qqiz yuz to{OKINA}qson to{OKINA}qqiz"),
        (1991, f"bir ming to{OKINA}qqiz yuz to{OKINA}qson bir"),
        (12000, f"o{OKINA}n ikki ming"),
        (2_500_000, "ikki million besh yuz ming"),
    ],
)
def test_number_words(n: int, words: str) -> None:
    assert number_words(n) == words


@pytest.mark.parametrize(
    ("n", "words"),
    [(1, "birinchi"), (2, "ikkinchi"), (4, f"to{OKINA}rtinchi"), (20, "yigirmanchi"), (31, f"o{OKINA}ttiz birinchi")],
)
def test_ordinals(n: int, words: str) -> None:
    assert ordinal_words(n) == words


def test_expand_numbers() -> None:
    assert expand_numbers("1991-yil 31-avgustda soat 9:30 da 12 000 so'm, 5 ta") == (
        f"bir ming to{OKINA}qqiz yuz to{OKINA}qson birinchi yil o{OKINA}ttiz birinchi avgustda "
        f"soat to{OKINA}qqiz o{OKINA}ttiz da o{OKINA}n ikki ming so'm, besh ta"
    )


def test_normalize_ascii_for_models() -> None:
    assert normalize("  Yo‘q,   4 ta  sanʼat ", "ascii") == "Yo'q, to'rt ta san'at"


def test_phrases_are_canonical() -> None:
    assert len(PHRASES) == 12
    assert len({p.id for p in PHRASES}) == 12
    for phrase in PHRASES:
        assert canonical(phrase.text) == phrase.text, phrase.id
        assert "'" not in phrase.text and "‘" not in phrase.text and "’" not in phrase.text
    joined = " ".join(p.text for p in PHRASES)
    assert OKINA in joined and TUTUQ in joined and "?" in joined
    assert any(p.kind == "number" for p in PHRASES)
    long = [p for p in PHRASES if len(p.text.split()) >= 8]
    assert len(long) >= 5 and max(len(p.text.split()) for p in PHRASES) <= 15


def test_oov_chars() -> None:
    assert oov_chars(["ab ʻ", "c ʻ d"], lambda ch: ch.isascii()) == ["ʻ"]
