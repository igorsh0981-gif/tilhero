"""Узбекский текст (спринт 11, INTERNAL_API §0, §2): tilhero_common.uz по общим тест-векторам
packages/contracts/uz-text-cases.json — тот же файл читает test/uz.test.ts пакета contracts (@tilhero/contracts/uz),
поэтому ключ карточки memory, форма словаря catalog, проверка ответа и зеркала админки не расходятся."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tilhero_common import uz

CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"
CASES: dict[str, Any] = json.loads((CONTRACTS / "uz-text-cases.json").read_text("utf-8"))


def _ids(section: str) -> list[str]:
    return [f"{i}:{c.get('in', c.get('text', c.get('a', '')))!r}"[:60] for i, c in enumerate(CASES[section])]


def _cases(section: str) -> Any:
    return pytest.mark.parametrize("case", CASES[section], ids=_ids(section))


def test_constants_match_contract() -> None:
    k = CASES["constants"]
    assert (uz.OKINA, uz.TUTUK) == (k["OKINA"], k["TUTUK"]) == ("ʻ", "ʼ")
    assert uz.APOSTROPHE_LIKE == k["APOSTROPHE_LIKE"]
    assert uz.NON_CANONICAL == k["NON_CANONICAL"]
    assert list(uz.TUTUK_EXCEPTIONS) == k["TUTUK_EXCEPTIONS"]
    assert list(uz.SHORT_AFFIXES) == k["SHORT_AFFIXES"]
    assert uz.MIN_STEM == k["MIN_STEM"]


def test_every_function_has_vectors() -> None:
    sections = ("canon", "uz_key", "compare", "strip_apostrophes", "script_issue", "script_suspect",
                "apostrophe_issues", "stems", "contains_word")
    assert all(len(CASES[s]) >= 5 for s in sections)


@_cases("canon")
def test_canon(case: dict[str, Any]) -> None:
    assert uz.canon(case["in"]) == case["out"]
    assert uz.canon(case["out"]) == case["out"]  # идемпотентность
    assert uz.uz_key(case["out"]) == uz.uz_key(case["in"])  # канон не меняет ключ


@_cases("uz_key")
def test_uz_key(case: dict[str, Any]) -> None:
    assert uz.uz_key(case["in"]) == case["out"]
    assert uz.uz_key(case["out"]) == case["out"]  # ключ от ключа — тот же


@_cases("compare")
def test_compare(case: dict[str, Any]) -> None:
    ka, kb = uz.uz_key(case["a"]), uz.uz_key(case["b"])
    assert (ka == kb) is case["equal"]
    assert (uz.strip_apostrophes(ka) == uz.strip_apostrophes(kb)) is case["almost"]


@_cases("strip_apostrophes")
def test_strip_apostrophes(case: dict[str, Any]) -> None:
    assert uz.strip_apostrophes(case["in"]) == case["out"]


@_cases("script_issue")
def test_script_issue(case: dict[str, Any]) -> None:
    assert uz.script_issue(case["in"]) == case["out"]


@_cases("script_suspect")
def test_script_suspect(case: dict[str, Any]) -> None:
    assert uz.script_suspect(case["in"]) == case["out"]


@_cases("apostrophe_issues")
def test_apostrophe_issues(case: dict[str, Any]) -> None:
    got = uz.apostrophe_issues(case["in"])
    assert (list(got.errors), list(got.warnings)) == (case["errors"], case["warnings"])


@_cases("stems")
def test_stems(case: dict[str, Any]) -> None:
    assert uz.stems(case["in"]) == case["out"]


@_cases("contains_word")
def test_contains_word(case: dict[str, Any]) -> None:
    assert uz.contains_word(case["text"], case["word"], case["forms"]) is case["out"]


def test_canonical_content_has_no_issues() -> None:
    """Канон после canon() не даёт ошибок апострофов (предупреждение ʼ после o/g — остаётся решением автора)."""
    for case in CASES["canon"]:
        assert uz.apostrophe_issues(uz.canon(case["in"])).errors == ()
