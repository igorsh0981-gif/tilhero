"""Ревью спринта 11 (M11-1): верный вариант заданий с выбором в сиде uz и zh почти всегда первый — lessons показывает
варианты перемешанными по seed сессии и id задания, ответ (индекс показанного варианта) переводится в индекс контента
для проверки по ключу и запроса оценки (`steps.ref.options_order`). Перезагрузка шага — тот же порядок."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import pytest
from conftest import Env
from ls_testkit import UZ_SEED, ZH_SEED, load_zh
from micro_kit import body, play

from tilhero_lessons.domain.content import (
    ORDER_REF,
    SHUFFLED_CHOICE_TYPES,
    choice_ref,
    content_answer,
    control_item_view,
    grade_control_item,
)

CHOICE = ("single_choice", "translate_choice")
SEEDS = [f"seed-{n:04d}" for n in range(6)]


def _choice_items(root: Any) -> list[dict[str, Any]]:
    return [c for lesson in load_zh(root).get("lesson", {}).values() for c in lesson["control_items"]
            if c["type"] in CHOICE and isinstance(c["answer"], int)]


@pytest.mark.parametrize(("root", "lang"), [(UZ_SEED, "uz"), (ZH_SEED, "zh")])
def test_correct_first_about_one_in_n_after_shuffle(root: Any, lang: str) -> None:
    items = _choice_items(root)
    if not items:
        pytest.skip(f"сида {lang} нет")
    # дефект контента, который закрывает перемешивание: верный — первым почти всегда
    assert sum(c["answer"] == 0 for c in items) / len(items) > 0.8
    first = expected = total = 0
    for seed in SEEDS:
        for c in items:
            view = control_item_view(c, seed, lang)
            ref = choice_ref(seed, c["item_id"], c["type"], c["options"])
            order = ref[ORDER_REF]
            assert sorted(order) == list(range(len(c["options"])))
            assert view["options"] == [c["options"][i] for i in order]
            assert control_item_view(c, seed, lang) == view  # тот же seed — тот же порядок (перезагрузка)
            if lang == "zh" and c.get("options_pinyin"):
                assert view["options_pinyin"] == [c["options_pinyin"][i] for i in order]
            shown = order.index(c["answer"])
            # проверка по ключу после перемешивания: показанный верный — верно, любой другой — неверно
            assert grade_control_item(c, content_answer(ref, shown), lang) is True
            assert all(grade_control_item(c, content_answer(ref, i), lang) is False
                       for i in range(len(order)) if i != shown)
            first += shown == 0
            expected += 1 / len(order)
            total += 1
    # доля «верный первым» ≈ 1/n (n — число вариантов): допуск ±5 п. п. на ~1000+ показов
    assert abs(first / total - expected / total) < 0.05, (first, total, expected)


def test_order_ref_only_for_choice_types() -> None:
    assert SHUFFLED_CHOICE_TYPES >= set(CHOICE)
    assert choice_ref("s", "x", "gap_fill", []) == {} and choice_ref("s", "x", "order_words", ["a", "b"]) == {}
    # шаг без порядка (показан до выкладки) и не индекс — ответ как есть
    assert content_answer({}, 2) == 2 and content_answer({ORDER_REF: [2, 0, 1]}, "text") == "text"
    assert content_answer({ORDER_REF: [2, 0, 1]}, 0) == 2 and content_answer({ORDER_REF: [2, 0, 1]}, 5) == 5
    assert content_answer({ORDER_REF: [2, 0, 1]}, True) is True


async def test_lesson_choice_shuffled_graded_by_content_index(uz_env: Env, user: uuid.UUID) -> None:
    """Урок uz: варианты контрольных заданий — в порядке seed, повторный GET current — тот же порядок; ответ по тексту
    верного варианта — «верно» в «Проверке урока», в запросе оценки — индекс в порядке контента."""
    env = uz_env
    lesson_id = "uz-l-a1-01-tanishuv"
    lesson = env.catalog.payload("lesson", lesson_id)
    items = {c["item_id"]: c for c in lesson["control_items"]}
    s = await env.lesson(user, lesson_id, params={"pair_id": "ru-uz"})
    sid = s["session_id"]
    shown = await play(env, user, sid, lesson_id)
    graded = [x for x in shown if x["type"] == "item" and x["stage"] == "assessment"]
    choices = [x for x in graded if x["item"]["item_id"] in items and items[x["item"]["item_id"]]["type"] in CHOICE]
    assert choices, "в уроке нет заданий с выбором"
    for step in choices:
        assert sorted(step["item"]["options"]) == sorted(items[step["item"]["item_id"]]["options"])
    env.now += timedelta(seconds=30)
    summary = await env.finish(user, sid)
    assert summary["check"]["correct"] == summary["check"]["total"]
    answers = {a["item_id"]: a["answer"] for a in env.assessment.requests[-1]["answers"]}
    for step in choices:
        assert answers[step["item"]["item_id"]] == items[step["item"]["item_id"]]["answer"]


async def test_reload_keeps_choice_order(uz_env: Env, user: uuid.UUID) -> None:
    """Перезагрузка экрана: шаг задания с выбором отдаётся с тем же порядком вариантов."""
    env = uz_env
    lesson_id = "uz-l-a1-01-tanishuv"
    lesson = env.catalog.payload("lesson", lesson_id)
    s = await env.lesson(user, lesson_id, params={"pair_id": "ru-uz"})
    sid = s["session_id"]
    step = await env.current(user, sid)
    while not (step["type"] == "item" and step["stage"] == "assessment" and step["item"]["item_type"] in CHOICE):
        assert step["type"] != "done", "в уроке нет задания с выбором"
        env.now += timedelta(seconds=env.step_seconds)
        step = (await env.answer(user, sid, step, body(env, step, lesson)))["next"]
    for _ in range(2):
        again = await env.current(user, sid)
        assert again["step_id"] == step["step_id"] and again["item"]["options"] == step["item"]["options"]
