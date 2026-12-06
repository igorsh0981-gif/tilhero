"""Спринт 11: минимальный узбекский контент для тестов memory по INTERNAL_API спринта 11 §0, §12.3 (поля `en` / `*_en`
— узбекская латиница в каноне апострофов: oʻ, gʻ — U+02BB, тутук — U+02BC; все Localized — `{ru: "…", uz: ""}`, К5;
пиньиня и `tokens` нет). Контрольные задания — все четыре вида (К4), gap_fill первым (его берёт проверка удержания).
Пара ru-uz в справочнике catalog: `ui_locales ["ru"]`, аудитории подростки и взрослые, голос — `voice` (по умолчанию
null — К7: озвучки нет, шагов «на слух» нет).
"""

from __future__ import annotations

import copy
import uuid
from typing import Any

PAIR = "ru-uz"
COURSE = "uz-core"
LESSON = "uz-l-a1-01-tanishuv"
SKILL = "uz.a1.vocab.tanishuv"
WORD_SET = "uz-ws-a1-asosiy"
TEENS_ADULTS = ["teens", "adults"]


def ru(text: str) -> dict[str, str]:
    """Localized контента ru-uz — только RU (К5)."""
    return {"ru": text, "uz": ""}


# (слово, перевод, пример): пример с точным словом — пропуск в cloze; со словоформой (kitobni) — без пропуска
KEY_WORDS: list[dict[str, Any]] = [
    {"en": en, "gloss": ru(gloss), "example_en": example}
    for en, gloss, example in [
        ("salom", "здравствуйте, привет", "Salom, mening ismim Aziz."),
        ("rahmat", "спасибо", "Katta rahmat, ustoz!"),
        ("oʻqituvchi", "учитель", "Mening onam oʻqituvchi."),
        ("kitob", "книга", "Men kitobni oʻqidim."),
        ("maʼno", "смысл, значение", "Bu gapda maʼno bor."),
        ("oʻn", "десять", "Menda oʻn kitob bor."),
        ("yoʻq", "нет", "Yoʻq, rahmat."),
    ]
]

INSTRUCTION = ru("Выберите ответ.")
CONTROL_ITEMS: list[dict[str, Any]] = [
    {"item_id": "uz-a1-01-c1", "type": "gap_fill", "skill_id": SKILL, "instruction": ru("Впишите слово «десять»."),
     "prompt_en": "Menda ___ kitob bor.", "options": [], "answer": ["oʻn"]},
    {"item_id": "uz-a1-01-c2", "type": "single_choice", "skill_id": SKILL, "instruction": INSTRUCTION,
     "prompt_en": "Ismingiz nima?", "options": ["Mening ismim Aziz.", "Rahmat!", "Xayr!"], "answer": 0},
    {"item_id": "uz-a1-01-c3", "type": "translate_choice", "skill_id": SKILL, "instruction": INSTRUCTION,
     "prompt_en": "oʻqituvchi", "options": ["учитель", "ученик", "книга"], "answer": 0},
    {"item_id": "uz-a1-01-c4", "type": "order_words", "skill_id": SKILL, "instruction": ru("Соберите фразу."),
     "prompt_en": None, "options": ["Mening", "ismim", "Aziz"], "answer": ["Mening", "ismim", "Aziz"]},
]


def lesson() -> dict[str, Any]:
    return {
        "lesson_id": LESSON, "course_id": COURSE, "module_id": "uz-m1-tanishuv",
        "title": ru("Знакомство"), "goal": ru("Представиться и поздороваться"), "level": "A1",
        "kind": "core", "audience": TEENS_ADULTS, "goals": [], "topics": [], "primary_skill_id": SKILL,
        "secondary_skill_ids": [], "prerequisite_skill_ids": [], "duration_min": 15, "stages": [],
        "key_words": copy.deepcopy(KEY_WORDS), "examples": [], "scenario_id": None, "rubric_id": None,
        "control_items": copy.deepcopy(CONTROL_ITEMS), "hints": [],
    }


WS_WORDS: list[dict[str, Any]] = [
    {"word_id": w_id, "en": en, "part_of_speech": pos, "forms": forms, "gloss": ru(gloss), "example_en": ex,
     "example_gloss": ru(ex_ru)}
    for w_id, en, pos, forms, gloss, ex, ex_ru in [
        ("oqituvchi", "oʻqituvchi", "noun", [], "учитель", "U oʻqituvchi.", "Он учитель."),
        ("mano", "maʼno", "noun", [], "смысл, значение", "Bu gapda maʼno bor.", "В этом предложении есть смысл."),
        ("oqimoq", "oʻqimoq", "verb", [], "читать, учиться", "Men har kuni kitob oʻqiyman.",
         "Я каждый день читаю книгу."),
        ("ogil", "oʻgʻil", "noun", ["oʻgʻli"], "сын", "Uning oʻgʻli maktabda.", "Его сын в школе."),
        ("qiz", "qiz", "noun", [], "дочь, девочка", "Bu qiz talaba.", "Эта девушка — студентка."),
        ("ota", "ota", "noun", [], "отец", "Mening otam shifokor.", "Мой отец — врач."),
        ("ona", "ona", "noun", [], "мать", "Onam uyda.", "Мама дома."),
        ("togh", "togʻ", "noun", [], "гора", "Bu togʻ juda baland.", "Эта гора очень высокая."),
    ]
]


def word_set() -> dict[str, Any]:
    return {
        "set_id": WORD_SET, "course_id": COURSE, "title": ru("A1: первые слова"),
        "description": ru("Люди, семья и учёба"), "category": "topic", "part_of_speech": None,
        "topic": "family", "level": "A1", "audience": TEENS_ADULTS, "icon": "family", "order": 1,
        "words": copy.deepcopy(WS_WORDS),
    }


def pair_item(voice: str | None = None) -> dict[str, Any]:
    """Пара ru-uz справочника catalog (PairDirectoryItem, спринт 11 §3.1, §3.6)."""
    return {"pair_id": PAIR, "source": "ru", "target": "uz", "explanation_locales": ["ru"], "ui_locales": ["ru"],
            "title": {"ru": "Узбекский", "uz": "Oʻzbek tili"}, "status": "published", "release_at": None,
            "course_id": COURSE, "audiences": TEENS_ADULTS, "voice": voice}


def install(env: Any, *, voice: str | None = None) -> None:
    """Узбекский урок, навык, набор и пара ru-uz — в заглушку catalog."""
    payload = lesson()
    env.catalog.data["lesson"][LESSON] = payload
    env.catalog.publish("lesson", LESSON, payload)
    env.catalog.data["skill"][SKILL] = {"skill_id": SKILL, "title": ru("Знакомство")}
    env.catalog.publish_word_set(word_set())
    env.catalog.pairs = [p for p in env.catalog.pairs if p["pair_id"] != PAIR] + [pair_item(voice)]


async def set_voice(env: Any, voice: str | None) -> None:
    """Рычаг «Языки» (К7, Уточнение 4): голос пары меняется в справочнике catalog — кеш memory перечитывается."""
    env.catalog.pairs = [pair_item(voice) if p["pair_id"] == PAIR else p for p in env.catalog.pairs]
    await env.sql("DELETE FROM catalog_pairs")


async def uz_lesson_done(env: Any, user: uuid.UUID, *, errors: list[dict[str, Any]] | None = None) -> str:
    """Урок узбекского оценён → assessment.completed.v1 (pair ru-uz) → карточки."""
    version = env.catalog.published[("lesson", LESSON)]
    ev = env.assessment.feed(user, lesson=LESSON, errors=errors, version=version)
    env.assessment.feeds[ev]["pair_id"] = PAIR
    await env.publish("assessment.completed.v1", {
        "evaluation_id": ev, "user_id": str(user), "pair_id": PAIR,
        "session_id": env.assessment.feeds[ev]["session_id"], "kind": "lesson", "skill_outcomes": [],
        "practice_only": False, "created_at": env.now.isoformat().replace("+00:00", "Z")}, "assessment")
    return ev


async def plan(env: Any, user: uuid.UUID, pair: str = PAIR, *, ui_lang: str = "ru") -> None:
    """learning.plan.updated.v1 с активной парой и языком интерфейса (проекция memory)."""
    await env.publish("learning.plan.updated.v1", {
        "user_id": str(user), "changed_fields": ["course_pair"], "goal": None, "ui_lang": ui_lang,
        "course_pair": pair, "timezone": "Asia/Tashkent", "days": [1, 2, 3, 4, 5, 6, 7], "preferred_time": "19:00",
        "duration_min": 20, "reminders_enabled": True, "onboarding_completed": True, "level_self": None,
        "preset": "daily"}, "learning-plan")
