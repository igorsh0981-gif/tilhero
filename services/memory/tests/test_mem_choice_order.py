"""Ревью спринта 11 (M11-1): проверки навыков «Повторения» (check_item) — варианты контрольных заданий с выбором в
порядке seed задания (в сиде uz и zh верный вариант почти всегда первый); ключ хранит показанный порядок и индекс
верного среди показанных — проверка ответа и «верный ответ» по нему."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tilhero_memory.domain import tasks

SEED = Path(__file__).resolve().parents[2] / "catalog" / "migrations" / "seed"
CHOICE = ("single_choice", "translate_choice")


def _items(lang: str) -> list[dict[str, Any]]:
    out = []
    for path in sorted((SEED / lang).rglob("lessons.json")):
        for lesson in json.loads(path.read_text(encoding="utf-8")):
            out += [c for c in lesson["control_items"] if c["type"] in CHOICE and tasks.valid_check_item(c, lang)]
    return out


@pytest.mark.parametrize("lang", ["uz", "zh"])
def test_check_item_choices_shuffled_and_graded(lang: str) -> None:
    items = _items(lang)
    if not items:
        pytest.skip(f"сида {lang} нет")
    assert sum(c["answer"] == 0 for c in items) / len(items) > 0.8  # дефект контента
    first = total = 0
    expected = 0.0
    for n in range(6):
        for i, c in enumerate(items):
            seed = tasks.task_seed(f"session-{n}", f"check-{i}", 1)
            b = tasks.build_check_task(c, check_id=f"check-{i}", skill_title=None, position=1, of=1, seed=seed,
                                       lang=lang)
            shown, key = b.payload["options"], b.key
            assert sorted(shown) == sorted(str(o) for o in c["options"]) and key["options"] == shown
            assert shown[key["answer"]] == str(c["options"][c["answer"]])
            again = tasks.build_check_task(c, check_id=f"check-{i}", skill_title=None, position=1, of=1, seed=seed,
                                           lang=lang)
            assert again.payload == b.payload and again.key == b.key  # тот же seed — тот же порядок
            if lang == "zh" and b.payload["options_pinyin"]:
                assert b.payload["options_pinyin"] == [c["options_pinyin"][c["options"].index(o)] for o in shown]
            ok = tasks.check_answer("check_item", b.payload, b.key, {"choice": key["answer"]})
            assert ok.result == "correct" and ok.shown_answer == shown[key["answer"]]
            bad = (key["answer"] + 1) % len(shown)
            assert tasks.check_answer("check_item", b.payload, b.key, {"choice": bad}).result == "incorrect"
            assert tasks.correct_check_answer(b.key) == str(c["options"][c["answer"]])
            first += key["answer"] == 0
            expected += 1 / len(shown)
            total += 1
    assert abs(first / total - expected / total) < 0.05, (first, total, expected)
