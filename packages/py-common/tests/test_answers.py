"""Ревью бэкенда спринта 11 (🟢5): общий ключ сравнения пропуска gap_fill для lessons и assessment (правила
официальной оценки)."""

from __future__ import annotations

import pytest

from tilhero_common.answers import gap_key
from tilhero_common.uz import uz_key


@pytest.mark.parametrize(("given", "key"), [
    ("I’m", "I'm"), ("  AM. ", "am"), ("am!!", "am"), ("am ?!", "am"), ("am…", "am"), ("am ,", "am"),
    ("are;", "are"), ("我是学生。", "我是学生"), ("你好！", "你好"), ("is   not", "is not"), ("（好）：", "(好)"),
])
def test_gap_key_en_zh_equal(given: str, key: str) -> None:
    assert gap_key(given) == gap_key(key) and gap_key(given)


@pytest.mark.parametrize(("given", "key"), [("'am", "am"), ("a m", "am"), ("«am»", "am"), ("is", "am")])
def test_gap_key_en_different(given: str, key: str) -> None:
    assert gap_key(given) != gap_key(key)


@pytest.mark.parametrize(("given", "key"), [
    ("kitobni,", "kitobni"), ("kitobni;", "kitobni"), ("kitobni :", "kitobni"), ("O'zbek.", "Oʻzbek"),
    ("ma’nosi", "maʼnosi"), ("mo'jiza", "moʼjiza"), ("KITOBNI，", "kitobni"), ("«kitob»", "kitob"),
])
def test_gap_key_uz_equal(given: str, key: str) -> None:
    assert gap_key(given, "uz") == gap_key(key, "uz") == uz_key(key)


@pytest.mark.parametrize(("given", "key"), [("on", "oʻn"), ("ozbek", "oʻzbek"), ("kitob", "kitobni")])
def test_gap_key_uz_different_words(given: str, key: str) -> None:
    assert gap_key(given, "uz") != gap_key(key, "uz")


def test_gap_key_empty_and_word_final_apostrophe_kept() -> None:
    assert gap_key("  .,; ") == "" and gap_key(" , ", "uz") == ""
    assert gap_key("taʼ", "uz") != gap_key("ta", "uz")  # концевой тутук — часть слова, не снимается
