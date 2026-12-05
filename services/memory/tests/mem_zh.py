"""Спринт 10: минимальный китайский контент для тестов memory по INTERNAL_API спринта 10 §1.2 (поля `en` / `*_en` —
иероглифы, рядом `pinyin`, `example_pinyin`, `example_tokens`; контрольные задания — только с выбором и сборкой, плюс
одно gap_fill, которое memory у китайского брать не должна). Фикстура-образец потока B
(`services/catalog/tests/fixtures/zh_sample/`) на момент написания не появилась — формат взят из контракта.
"""

from __future__ import annotations

import copy
import uuid
from typing import Any

PAIR = "ru-zh"
COURSE = "zh-core"
LESSON = "zh-l-a1-01-name"
SKILL = "zh.a1.vocab.name"
WORD_SET = "zh-ws-hsk1-people"
TEENS_ADULTS = ["teens", "adults"]


def _loc(ru: str, uz: str) -> dict[str, str]:
    return {"ru": ru, "uz": uz}


KEY_WORDS: list[dict[str, Any]] = [
    {"en": "你好", "pinyin": "nǐ hǎo", "gloss": _loc("здравствуйте", "salom"),
     "example_en": "你好，我叫安娜。", "example_pinyin": "Nǐ hǎo, wǒ jiào Ānnà.",
     "example_tokens": ["你好", "，", "我", "叫", "安娜", "。"]},
    {"en": "谢谢", "pinyin": "xièxie", "gloss": _loc("спасибо", "rahmat"),
     "example_en": "谢谢你！", "example_pinyin": "Xièxie nǐ!", "example_tokens": ["谢谢", "你", "！"]},
    {"en": "再见", "pinyin": "zàijiàn", "gloss": _loc("до свидания", "xayr"),
     "example_en": "老师，再见！", "example_pinyin": "Lǎoshī, zàijiàn!",
     "example_tokens": ["老师", "，", "再见", "！"]},
    {"en": "名字", "pinyin": "míngzi", "gloss": _loc("имя", "ism"),
     "example_en": "你叫什么名字？", "example_pinyin": "Nǐ jiào shénme míngzi?",
     "example_tokens": ["你", "叫", "什么", "名字", "？"]},
    {"en": "老师", "pinyin": "lǎoshī", "gloss": _loc("учитель", "oʻqituvchi"),
     "example_en": "她是老师。", "example_pinyin": "Tā shì lǎoshī.", "example_tokens": ["她", "是", "老师", "。"]},
    {"en": "学生", "pinyin": "xuésheng", "gloss": _loc("ученик, студент", "talaba"),
     "example_en": "我是学生。", "example_pinyin": "Wǒ shì xuésheng.", "example_tokens": ["我", "是", "学生", "。"]},
]

INSTRUCTION = _loc("Выберите ответ.", "Javobni tanlang.")
CONTROL_ITEMS: list[dict[str, Any]] = [
    {"item_id": "zh-a1-01-c1", "type": "single_choice", "skill_id": SKILL, "instruction": INSTRUCTION,
     "prompt_en": "你叫什么名字？", "prompt_pinyin": "Nǐ jiào shénme míngzi?",
     "options": ["我叫安娜。", "谢谢！", "再见！"], "options_pinyin": ["Wǒ jiào Ānnà.", "Xièxie!", "Zàijiàn!"],
     "answer": 0},
    {"item_id": "zh-a1-01-c2", "type": "translate_choice", "skill_id": SKILL, "instruction": INSTRUCTION,
     "prompt_en": "老师", "prompt_pinyin": "lǎoshī", "options": ["учитель", "ученик", "имя"], "answer": 0},
    {"item_id": "zh-a1-01-c3", "type": "order_words", "skill_id": SKILL,
     "instruction": _loc("Соберите фразу.", "Gapni tuzing."), "prompt_en": None,
     "options": ["我", "是", "学生"], "answer": ["我", "是", "学生"]},
    # gap_fill — ввод текста: у китайского в проверку не берётся (К8)
    {"item_id": "zh-a1-01-c4", "type": "gap_fill", "skill_id": SKILL, "instruction": INSTRUCTION,
     "prompt_en": "我___安娜。", "options": [], "answer": ["叫"]},
]


def lesson() -> dict[str, Any]:
    return {
        "lesson_id": LESSON, "course_id": COURSE, "module_id": "zh-m1-meet",
        "title": _loc("Как вас зовут?", "Ismingiz nima?"), "goal": _loc("Знакомство", "Tanishuv"), "level": "A1",
        "kind": "core", "audience": TEENS_ADULTS, "goals": [], "topics": [], "primary_skill_id": SKILL,
        "secondary_skill_ids": [], "prerequisite_skill_ids": [], "duration_min": 10, "stages": [],
        "key_words": copy.deepcopy(KEY_WORDS), "examples": [], "scenario_id": None, "rubric_id": None,
        "control_items": copy.deepcopy(CONTROL_ITEMS), "hints": [],
    }


WS_WORDS: list[dict[str, Any]] = [
    {"word_id": w_id, "en": en, "part_of_speech": "noun", "forms": [], "gloss": _loc(ru, uz),
     "example_en": ex, "example_gloss": _loc(f"{ru} (пример)", f"{uz} (misol)"), "pinyin": py,
     "example_pinyin": ex_py, "example_tokens": tokens}
    for w_id, en, py, ru, uz, ex, ex_py, tokens in [
        ("baba", "爸爸", "bàba", "папа", "dada", "我爸爸是老师。", "Wǒ bàba shì lǎoshī.",
         ["我", "爸爸", "是", "老师", "。"]),
        ("mama", "妈妈", "māma", "мама", "ona", "妈妈好！", "Māma hǎo!", ["妈妈", "好", "！"]),
        ("pengyou", "朋友", "péngyou", "друг", "doʻst", "他是我朋友。", "Tā shì wǒ péngyou.",
         ["他", "是", "我", "朋友", "。"]),
        ("yisheng", "医生", "yīshēng", "врач", "shifokor", "她是医生。", "Tā shì yīshēng.",
         ["她", "是", "医生", "。"]),
        ("laoshi", "老师", "lǎoshī", "учитель", "oʻqituvchi", "她是老师。", "Tā shì lǎoshī.",
         ["她", "是", "老师", "。"]),
        ("xuesheng", "学生", "xuésheng", "ученик, студент", "talaba", "我是学生。", "Wǒ shì xuésheng.",
         ["我", "是", "学生", "。"]),
        ("erzi", "儿子", "érzi", "сын", "oʻgʻil", "这是我儿子。", "Zhè shì wǒ érzi.", ["这", "是", "我", "儿子", "。"]),
        ("nuer", "女儿", "nǚ'ér", "дочь", "qiz", "我女儿五岁。", "Wǒ nǚ'ér wǔ suì.", ["我", "女儿", "五", "岁", "。"]),
    ]
]


def word_set() -> dict[str, Any]:
    return {
        "set_id": WORD_SET, "course_id": COURSE, "title": _loc("HSK 1: люди", "HSK 1: odamlar"),
        "description": _loc("Семья и профессии", "Oila va kasblar"), "category": "topic", "part_of_speech": None,
        "topic": "family", "level": "A1", "audience": TEENS_ADULTS, "icon": "family", "order": 1,
        "words": copy.deepcopy(WS_WORDS),
    }


def install(env: Any) -> None:
    """Китайский урок, навык и набор — в заглушку catalog."""
    payload = lesson()
    env.catalog.data["lesson"][LESSON] = payload
    env.catalog.publish("lesson", LESSON, payload)
    env.catalog.data["skill"][SKILL] = {"skill_id": SKILL, "title": _loc("Знакомство", "Tanishuv")}
    env.catalog.publish_word_set(word_set())


async def zh_lesson_done(env: Any, user: uuid.UUID, *, errors: list[dict[str, Any]] | None = None) -> str:
    """Урок китайского оценён → assessment.completed.v1 (pair ru-zh) → карточки."""
    version = env.catalog.published[("lesson", LESSON)]
    ev = env.assessment.feed(user, lesson=LESSON, errors=errors, version=version)
    env.assessment.feeds[ev]["pair_id"] = PAIR
    await env.publish("assessment.completed.v1", {
        "evaluation_id": ev, "user_id": str(user), "pair_id": PAIR,
        "session_id": env.assessment.feeds[ev]["session_id"], "kind": "lesson", "skill_outcomes": [],
        "practice_only": False, "created_at": env.now.isoformat().replace("+00:00", "Z")}, "assessment")
    return ev


async def plan(env: Any, user: uuid.UUID, pair: str = PAIR, *, reminders: bool = True) -> None:
    """learning.plan.updated.v1 с активной парой (проекция memory)."""
    await env.publish("learning.plan.updated.v1", {
        "user_id": str(user), "changed_fields": ["course_pair"], "goal": None, "ui_lang": "ru",
        "course_pair": pair, "timezone": "Asia/Tashkent", "days": [1, 2, 3, 4, 5, 6, 7], "preferred_time": "19:00",
        "duration_min": 20, "reminders_enabled": reminders, "onboarding_completed": True, "level_self": None,
        "preset": "daily"}, "learning-plan")
