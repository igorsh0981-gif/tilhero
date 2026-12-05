"""Спринт 10: минимальный курс китайского `zh-core` (пара ru-zh) по INTERNAL_API спринта 10 §1.4–§1.5 — снимок курса
(CourseSnapshot) для траектории и «Все уроки», и справочник пар catalog с `audiences` (§1.1).

Уроки — только подросткам и взрослым (К15), уровни A0–B1 (подписи HSK — `level_labels` курса, снимок их не читает):
  zh-m0-pinyin (A0): tones, syllables
  zh-m1-meet (A1): name, family
  zh-m4-routine (A2): day
  zh-m7-home (B1): flat
"""

from __future__ import annotations

from typing import Any

from lp_course import COURSE, OLDER, STAGES, loc, skill

ZH_COURSE = "zh-core"
ZH_PAIR = "ru-zh"


def zh_lesson(lesson_id: str, module_id: str, primary: str, level: str) -> dict[str, Any]:
    return {
        "lesson_id": lesson_id, "module_id": module_id, "title": loc(lesson_id), "goal": loc(f"goal {lesson_id}"),
        "level": level, "kind": "core", "duration_min": 10, "primary_skill_id": primary, "scenario_id": None,
        "stages": STAGES, "audience": OLDER, "goals": [], "topics": [], "secondary_skill_ids": [],
        "prerequisite_skill_ids": [], "control_item_types": ["single_choice", "translate_choice", "order_words"],
    }


ZH_LESSONS = [
    zh_lesson("zh-l-a0-01-tones", "zh-m0-pinyin", "zh.a0.pron.tones", "A0"),
    zh_lesson("zh-l-a0-02-syllables", "zh-m0-pinyin", "zh.a0.pron.syllables", "A0"),
    zh_lesson("zh-l-a1-01-name", "zh-m1-meet", "zh.a1.vocab.name", "A1"),
    zh_lesson("zh-l-a1-02-family", "zh-m1-meet", "zh.a1.vocab.family", "A1"),
    zh_lesson("zh-l-a2-01-day", "zh-m4-routine", "zh.a2.vocab.day", "A2"),
    zh_lesson("zh-l-b1-01-flat", "zh-m7-home", "zh.b1.vocab.flat", "B1"),
]
ZH_CORE = [x["lesson_id"] for x in ZH_LESSONS]


def zh_course(version: str = "zh-snap-1") -> dict[str, Any]:
    modules = [
        {"module_id": "zh-m0-pinyin", "title": {"ru": "Пиньинь и тоны", "uz": "Pinyin va tonlar"},
         "goal": loc("goal pinyin"), "theme": "small_talk",
         "lesson_ids": ["zh-l-a0-01-tones", "zh-l-a0-02-syllables"]},
        {"module_id": "zh-m1-meet", "title": {"ru": "Знакомство", "uz": "Tanishuv"}, "goal": loc("goal meet"),
         "theme": "small_talk", "lesson_ids": ["zh-l-a1-01-name", "zh-l-a1-02-family"]},
        {"module_id": "zh-m4-routine", "title": {"ru": "Распорядок дня", "uz": "Kun tartibi"},
         "goal": loc("goal routine"), "theme": "home", "lesson_ids": ["zh-l-a2-01-day"]},
        {"module_id": "zh-m7-home", "title": {"ru": "Дом и быт", "uz": "Uy va roʻzgʻor"}, "goal": loc("goal home"),
         "theme": "home", "lesson_ids": ["zh-l-b1-01-flat"]},
    ]
    skills = [skill(x["primary_skill_id"], "vocabulary", x["level"]) for x in ZH_LESSONS]
    return {
        "course_id": ZH_COURSE, "pair_id": ZH_PAIR, "snapshot_version": version,
        "title": {"ru": "Китайский язык", "uz": "Xitoy tili"}, "level_start": "A0", "level_end": "B1",
        # спринт 10 (§1.2): подписи уровней курса — в снимке лишнее поле, learning-plan его не читает
        "level_labels": {"A0": {"ru": "Пиньинь и тоны", "uz": "Pinyin va tonlar"}, "A1": {"ru": "HSK 1", "uz": "HSK 1"},
                         "A2": {"ru": "HSK 2", "uz": "HSK 2"}, "B1": {"ru": "HSK 3", "uz": "HSK 3"}},
        "modules": modules, "skills": skills, "lessons": ZH_LESSONS,
    }


def pair(pair_id: str, course_id: str | None, *, status: str = "published",
         audiences: list[str] | str | None = "absent") -> dict[str, Any]:
    """LanguagePair (content.ts) + `audiences` спринта 10 (absent — поля нет, как у catalog до потока B)."""
    item: dict[str, Any] = {
        "pair_id": pair_id, "source": "ru", "target": pair_id.split("-")[1], "explanation_locales": ["ru"],
        "ui_locales": ["ru", "uz"], "title": loc(pair_id), "status": status, "release_at": None,
        "course_id": course_id,
    }
    if audiences != "absent":
        item["audiences"] = audiences
    return item


def s10_pairs() -> list[dict[str, Any]]:
    """Справочник пар после сида китайского (§1.1, §1.4): ru-en всем, ru-zh — подросткам и взрослым."""
    return [pair("ru-en", COURSE, audiences=None), pair("ru-zh", ZH_COURSE, audiences=["teens", "adults"]),
            pair("ru-uz", None, status="planned")]
