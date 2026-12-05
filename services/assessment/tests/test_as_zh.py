"""Спринт 10 · поток C (INTERNAL_API §2.3): нормализация полноширинной пунктуации, порядок слов китайского — склейкой
без пробелов (`target_language: zh` в запросе оценки, по умолчанию en), учебные задания китайского в `practice`,
оценщик — с target_language (ai-gateway выбирает independent_evaluator_zh). Английский — без изменений."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from as_testkit import lesson_request

from tilhero_assessment.domain import rules


def key(item_type: str, answer: Any, options: tuple[str, ...] = ()) -> rules.KeyItem:
    return rules.KeyItem("i1", item_type, "s1", "p", options, answer)


@pytest.mark.parametrize(("value", "expected"), [
    ("你好！", "你好"), ("谢谢。", "谢谢"), ("对不起，", "对不起"), ("是吗？", "是吗"), ("I’m，fine。", "i'm,fine"),
    ("（好）：", "(好)"), ("好；", "好"), ("  Am. ", "am")])
def test_fullwidth_punctuation_normalized(value: str, expected: str) -> None:
    assert rules.normalize_gap(value) == expected


def test_gap_fill_fullwidth_equals_ascii() -> None:
    gap = key("gap_fill", ["对不起!"])
    assert rules.grade(gap, "对不起！").correct and rules.grade(gap, "对不起").correct
    assert not rules.grade(gap, "谢谢！").correct


def test_order_words_zh_glued_without_spaces() -> None:
    item = key("order_words", ["我", "是", "学生"], ("学生", "我", "是"))
    ok = rules.grade(item, ["我", "是", "学生"], lang="zh")
    assert ok.correct and ok.your_answer == "我是学生" and ok.correct_answer == "我是学生"
    # строка ответа (склейка) — тоже верно; пробелы и полноширинная пунктуация не мешают
    assert rules.grade(item, "我是学生", lang="zh").correct and rules.grade(item, "我 是 学生", lang="zh").correct
    bad = rules.grade(item, ["学生", "是", "我"], lang="zh")
    assert not bad.correct and bad.your_answer == "学生是我" and bad.correct_answer == "我是学生"
    assert rules.closed_errors([bad])[0]["correction"] == "我是学生"
    assert rules.grade(item, None, lang="zh").correct_answer == "我是学生"
    # английский — как раньше: слова через пробел, строка — по словам
    en = key("order_words", ["What", "is", "your", "name?"], ("is", "your", "name?", "What"))
    assert rules.grade(en, "What is your name?").correct
    assert rules.grade(en, ["What", "is", "your", "name?"]).your_answer == "What is your name?"
    assert rules.correct_answer_text(en) == "What is your name?"
    assert not rules.grade(en, "Whatisyourname?").correct


# ---------------------------------------------------------------- API


ZH_LESSON: dict[str, Any] = {
    "lesson_id": "zh-l-a1-01-meet", "course_id": "zh-core", "module_id": "zh-m1-meet",
    "title": {"ru": "Кто вы?", "uz": "Siz kimsiz?"},
    "goal": {"ru": "Сказать, кто вы", "uz": "Kim ekaningizni aytish"}, "level": "A1", "kind": "core",
    "audience": ["teens", "adults"], "goals": ["daily"], "topics": ["small_talk"],
    "primary_skill_id": "zh.a1.func.introduce", "secondary_skill_ids": [], "prerequisite_skill_ids": [],
    "duration_min": 15, "stages": [], "key_words": [], "examples": [], "scenario_id": None,
    "rubric_id": "r-lesson-core", "hints": [],
    "control_items": [
        {"item_id": "zh-l-a1-01-c1", "type": "single_choice", "skill_id": "zh.a1.func.introduce",
         "instruction": {"ru": "Выберите ответ.", "uz": "Javobni tanlang."}, "prompt_en": "你是学生吗？",
         "prompt_pinyin": "Nǐ shì xuésheng ma?", "options": ["是，我是学生。", "我是中国人。"],
         "options_pinyin": ["Shì, wǒ shì xuésheng.", "Wǒ shì Zhōngguórén."], "answer": 0},
        {"item_id": "zh-l-a1-01-c3", "type": "order_words", "skill_id": "zh.a1.func.introduce",
         "instruction": {"ru": "Соберите вопрос.", "uz": "Savol tuzing."}, "prompt_en": "我是中国人。",
         "prompt_pinyin": "Wǒ shì Zhōngguórén.", "options": ["吗", "你", "中国人", "是"],
         "options_pinyin": ["ma", "nǐ", "Zhōngguórén", "shì"], "answer": ["你", "是", "中国人", "吗"]},
    ],
}


def _zh_request(env: Any, answers: list[dict[str, Any]], **kw: Any) -> dict[str, Any]:
    env.catalog.content["lesson"][ZH_LESSON["lesson_id"]] = ZH_LESSON
    return {"session_id": str(uuid.uuid4()), "kind": "lesson", "pair_id": "ru-zh", "audience": "adults",
            "content_refs": [{"kind": "lesson", "key": ZH_LESSON["lesson_id"], "version": 1},
                             {"kind": "rubric", "key": "r-lesson-core", "version": 1}],
            "answers": answers, "turns": [], "roleplay": None, "open_answer": None, **kw}


async def test_zh_evaluation_order_words_and_practice(env, user) -> None:
    practice = [{"item_id": f"{k}-kw-1", "type": t, "part": "words", "result": "correct"}
                for k, t in (("tc", "tone_choice"), ("pc", "pinyin_choice"), ("hc", "hanzi_choice"))]
    body = _zh_request(env, [{"item_id": "zh-l-a1-01-c1", "answer": 0},
                             {"item_id": "zh-l-a1-01-c3", "answer": ["中国人", "你", "是", "吗"]}],
                       target_language="zh", practice=practice)
    out = await env.evaluate(user, body)
    items = {i["item_id"]: i for i in out["items"]}
    assert items["zh-l-a1-01-c1"]["correct"] is True
    wrong = items["zh-l-a1-01-c3"]
    assert wrong["correct"] is False and wrong["your_answer"] == "中国人你是吗"
    assert wrong["correct_answer"] == "你是中国人吗"
    assert any(e["correction"] == "你是中国人吗" for e in out["key_errors"])
    # ответ склейкой строкой — верно
    body = _zh_request(env, [{"item_id": "zh-l-a1-01-c3", "answer": "你是中国人吗？"}], target_language="zh")
    out = await env.evaluate(user, body)
    assert {i["item_id"]: i["correct"] for i in out["items"]}["zh-l-a1-01-c3"] is True


async def test_target_language_default_and_validation(env, user) -> None:
    # без target_language — английские правила (строка порядка слов делится по пробелам — у китайского неверно)
    body = _zh_request(env, [{"item_id": "zh-l-a1-01-c3", "answer": "你是中国人吗"}])
    out = await env.evaluate(user, body)
    item = {i["item_id"]: i for i in out["items"]}["zh-l-a1-01-c3"]
    assert item["correct"] is False and item["correct_answer"] == "你 是 中国人 吗"
    r = await env.c.post("/internal/v1/evaluations", json=_zh_request(env, [], target_language="fr"),
                         headers=env.lessons(user))
    assert r.status_code == 422, r.text
    bad = _zh_request(env, [], practice=[{"item_id": "xx-kw-1", "type": "kanji_choice", "part": "words",
                                          "result": "correct"}])
    r = await env.c.post("/internal/v1/evaluations", json=bad, headers=env.lessons(user))
    assert r.status_code == 422, r.text


async def test_evaluator_context_target_language(env, user) -> None:
    body = _zh_request(env, [{"item_id": "zh-l-a1-01-c1", "answer": 0}], target_language="zh",
                       open_answer={"text": "我是学生，我是中国人。"})
    await env.evaluate(user, body)
    assert env.ai.requests[-1]["context"]["target_language"] == "zh"
    # английский урок с открытым ответом — контекст без target_language (тело прежнее)
    await env.evaluate(user, lesson_request("l-01-greetings", open_answer="Hello! My name is Aziz."))
    assert "target_language" not in env.ai.requests[-1]["context"]
