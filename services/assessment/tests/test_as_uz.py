"""Спринт 11 · поток C (INTERNAL_API §4.2, К2, Уточнения 2 и 10, AT-134, AT-139): оценка ответов узбекского —
`target_language: "uz"` в запросе (по умолчанию en): gap_fill и порядок слов по ключу `uz_key` (апостроф любого вида и
регистр — верно, пропущенный апостроф — неверно с показом верного написания), оценщик — с target_language (ai-gateway
выбирает independent_evaluator_uz), locale из запроса (lessons шлёт ru), цитата ошибки — по тому же ключу, коды ошибок —
UzEvaluatorErrorCode (прочие → other). Английский и китайский — без изменений."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from as_testkit import evaluator_output, lesson_request

from tilhero_assessment.domain import rules
from tilhero_common.uz import APOSTROPHE_LIKE

OKINA, TUTUK = "ʻ", "ʼ"


def key(item_type: str, answer: Any, options: tuple[str, ...] = ()) -> rules.KeyItem:
    return rules.KeyItem("i1", item_type, "s1", "p", options, answer)


@pytest.mark.parametrize("mark", sorted(APOSTROPHE_LIKE))
def test_uz_gap_any_apostrophe_and_case(mark: str) -> None:
    gap = key("gap_fill", [f"o{OKINA}zbek"])
    for typed in (f"o{mark}zbek", f"O{mark}ZBEK", f" O{mark}zbek. "):
        assert rules.grade(gap, typed, lang="uz").correct, typed
    assert rules.grade(key("gap_fill", [f"ma{TUTUK}nosi"]), f"MA{mark}NOSI", lang="uz").correct
    assert rules.grade(key("gap_fill", [f"mo{TUTUK}jiza"]), f"mo{mark}jiza", lang="uz").correct


def test_uz_gap_missing_apostrophe_is_another_word() -> None:
    """Уточнение 2: o и oʻ — разные буквы (on — oʻn): пропущенный апостроф — неверно, верное написание показывается."""
    gap = key("gap_fill", [f"o{OKINA}n"])
    wrong = rules.grade(gap, "on", lang="uz")
    assert not wrong.correct and wrong.your_answer == "on" and wrong.correct_answer == f"o{OKINA}n"
    assert rules.closed_errors([wrong])[0]["correction"] == f"o{OKINA}n"
    # английский путь — как раньше: oʻ (U+02BB) не сводится к ' (типографские ’ ‘ ʼ ` — сводятся)
    assert not rules.grade(gap, "o'n").correct and rules.grade(key("gap_fill", ["I'm"]), "I’m").correct


def test_uz_order_words_by_key() -> None:
    item = key("order_words", ["Aziz", "mening", f"do{OKINA}stim."], (f"do{OKINA}stim.", "Aziz", "mening"))
    ok = rules.grade(item, ["Aziz", "mening", f"do{OKINA}stim."], lang="uz")
    assert ok.correct and ok.your_answer == f"Aziz mening do{OKINA}stim."
    assert rules.grade(item, "Aziz mening do'stim.", lang="uz").correct  # строка — по словам, апостроф любой
    assert not rules.grade(item, ["mening", "Aziz", f"do{OKINA}stim."], lang="uz").correct
    assert not rules.grade(item, "Aziz mening do'stim.").correct  # английский путь — без канона апострофов


def test_uz_ai_errors_codes_and_quotes() -> None:
    texts = {"T3": "Men maktab boraman, men o'zbek."}
    errors = [
        {"turn_id": "T3", "evidence": "maktab boraman", "correction": "maktabga boraman", "error_code": "case_suffix",
         "severity": "high"},
        # оценщик цитирует с каноническим апострофом — ученик писал ASCII
        {"turn_id": "T3", "evidence": f"o{OKINA}zbek", "correction": f"o{OKINA}zbekman", "error_code":
            "personal_ending", "severity": "medium"},
        # английский код грамматики у узбекского — other
        {"turn_id": "T3", "evidence": "Men", "correction": "Men", "error_code": "article", "severity": "low"},
        {"turn_id": "T3", "evidence": "biz", "correction": "biz", "error_code": "pronoun", "severity": "low"},
    ]
    out = rules.verify_ai_errors(errors, texts, "uz")
    assert [(e["evidence"], e["error_code"]) for e in out] == [
        ("maktab boraman", "case_suffix"), (f"o{OKINA}zbek", "personal_ending"), ("Men", "other")]
    # английский путь — цитата дословно (канонический апостроф не найден), коды как есть
    en = rules.verify_ai_errors(errors, texts)
    assert [(e["evidence"], e["error_code"]) for e in en] == [("maktab boraman", "case_suffix"), ("Men", "article")]


# ---------------------------------------------------------------- API


UZ_LESSON: dict[str, Any] = {
    "lesson_id": "uz-l-a1-01-tanishuv", "course_id": "uz-core", "module_id": "uz-m1-tanishuv",
    "title": {"ru": "Откуда вы?", "uz": ""}, "goal": {"ru": "Рассказать о себе", "uz": ""}, "level": "A1",
    "kind": "core", "audience": ["teens", "adults"], "goals": ["daily"], "topics": ["small_talk"],
    "primary_skill_id": "uz.a1.function.introduce", "secondary_skill_ids": [], "prerequisite_skill_ids": [],
    "duration_min": 15, "stages": [], "key_words": [], "examples": [], "scenario_id": None,
    "rubric_id": "r-lesson-core", "hints": [],
    "control_items": [
        {"item_id": "uz-l-a1-01-tanishuv-c1", "type": "single_choice", "skill_id": "uz.a1.function.introduce",
         "instruction": {"ru": "Как спросить, откуда человек?", "uz": ""}, "prompt_en": "",
         "options": ["Siz qayerliksiz?", "Ismingiz nima?", "Rahmat!"], "answer": 0},
        {"item_id": "uz-l-a1-01-tanishuv-c3", "type": "order_words", "skill_id": "uz.a1.function.introduce",
         "instruction": {"ru": "Соберите фразу: «Азиз — мой друг.»", "uz": ""}, "prompt_en": "",
         "options": [f"do{OKINA}stim.", "Aziz", "mening"], "answer": ["Aziz", "mening", f"do{OKINA}stim."]},
        {"item_id": "uz-l-a1-01-tanishuv-c4", "type": "gap_fill", "skill_id": "uz.a1.writing.spelling",
         "instruction": {"ru": "Впишите слово: «Я изучаю узбекский язык.»", "uz": ""},
         "prompt_en": f"Men ___ tilini o{OKINA}rganyapman.", "options": [], "answer": [f"o{OKINA}zbek"]},
        {"item_id": "uz-l-a1-01-tanishuv-c5", "type": "gap_fill", "skill_id": "uz.a1.function.introduce",
         "instruction": {"ru": "Впишите слово: «Что значит это слово?»", "uz": ""},
         "prompt_en": f"Bu so{OKINA}zning ___ nima?", "options": [], "answer": [f"ma{TUTUK}nosi"]},
    ],
}


def _uz_request(env: Any, answers: list[dict[str, Any]], **kw: Any) -> dict[str, Any]:
    env.catalog.content["lesson"][UZ_LESSON["lesson_id"]] = UZ_LESSON
    return {"session_id": str(uuid.uuid4()), "kind": "lesson", "pair_id": "ru-uz", "audience": "adults",
            "locale": "ru",
            "content_refs": [{"kind": "lesson", "key": UZ_LESSON["lesson_id"], "version": 1},
                             {"kind": "rubric", "key": "r-lesson-core", "version": 1}],
            "answers": answers, "turns": [], "roleplay": None, "open_answer": None, **kw}


def _a(item: str, answer: Any) -> dict[str, Any]:
    return {"item_id": f"uz-l-a1-01-tanishuv-{item}", "answer": answer, "hinted": False, "dont_know": False}


async def test_uz_evaluation_gap_fill_and_practice(env, user) -> None:
    practice = [{"item_id": f"{k}-kw-1", "type": t, "part": "words", "result": "correct"}
                for k, t in (("mc", "meaning_choice"), ("ec", "en_choice"), ("lc", "listen_choice"))]
    body = _uz_request(env, [_a("c1", 0), _a("c3", "Aziz mening do'stim."), _a("c4", "O'ZBEK"),
                             _a("c5", "ma`nosi")], target_language="uz", practice=practice)
    out = await env.evaluate(user, body)
    assert {i["item_id"][-2:]: i["correct"] for i in out["items"]} == {"c1": True, "c3": True, "c4": True,
                                                                       "c5": True}
    body = _uz_request(env, [_a("c4", "ozbek"), _a("c5", "manosi")], target_language="uz")
    out = await env.evaluate(user, body)
    items = {i["item_id"][-2:]: i for i in out["items"]}
    assert items["c4"]["correct"] is False and items["c4"]["correct_answer"] == f"o{OKINA}zbek"
    assert items["c5"]["correct"] is False and items["c5"]["correct_answer"] == f"ma{TUTUK}nosi"
    assert {e["correction"] for e in out["key_errors"]} >= {f"o{OKINA}zbek"}
    # без target_language — английские правила: ASCII-апостроф не равен ʻ (старый lessons не шлёт uz)
    out = await env.evaluate(user, _uz_request(env, [_a("c4", "O'ZBEK")]))
    assert out["items"][0]["correct"] is False


async def test_uz_evaluator_context_and_error_codes(env, user) -> None:
    turns = [{"turn_id": "T1", "speaker": "character", "text": "Siz qayerliksiz?", "mode": "choice", "hinted": False},
             {"turn_id": "T2", "speaker": "learner", "text": "Men Toshkent keldim.", "mode": "text", "hinted": False}]
    env.ai.output = evaluator_output(scores={"task": 3, "vocabulary": 2, "grammar": 1}, confirmed_errors=[
        {"turn_id": "T2", "evidence": "Toshkent keldim", "correction": "Toshkentdan keldim",
         "error_code": "case_suffix", "severity": "high"},
        {"turn_id": "T2", "evidence": "Men", "correction": "Men", "error_code": "missing_be", "severity": "low"}])
    body = _uz_request(env, [_a("c1", 0)], target_language="uz", turns=turns,
                       open_answer={"text": f"Men o{OKINA}zbek tilini o{OKINA}rganyapman."})
    out = await env.evaluate(user, body)
    req = env.ai.requests[-1]
    assert req["context"]["target_language"] == "uz" and req["locale"] == "ru"
    assert [(e["evidence"], e["error_code"]) for e in out["key_errors"] if e["turn_id"] == "T2"] == [
        ("Toshkent keldim", "case_suffix"), ("Men", "other")]
    # английский урок с открытым ответом — контекст без target_language (тело прежнее), код ошибки как есть
    env.ai.output = None
    await env.evaluate(user, lesson_request("l-01-greetings", open_answer="Hello! My name is Aziz."))
    assert "target_language" not in env.ai.requests[-1]["context"]


async def test_target_language_validation(env, user) -> None:
    r = await env.c.post("/internal/v1/evaluations", json=_uz_request(env, [], target_language="kk"),
                         headers=env.lessons(user))
    assert r.status_code == 422, r.text
