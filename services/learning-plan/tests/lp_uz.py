"""Спринт 11: минимальный курс узбекского `uz-core` (пара ru-uz) по INTERNAL_API спринта 11 §3.1, §12.1–§12.2 — снимок
курса (CourseSnapshot) для траектории и «Все уроки» и справочник пар catalog с третьей парой.

Уроки — только подросткам и взрослым (К11), уровни A0–B1 без подписей (К9), курс начинается с модуля
«Alifbo va tovushlar» (К10); тексты контента ru-uz — только RU (`uz: ""`, К5):
  uz-m0-alifbo (A0): unlilar, harflar
  uz-m1-tanishuv (A1): ism, oila
  uz-m4-kundalik (A2): kun
  uz-m7-uy (B1): xonadon
Справочник пар (§3.6): у ru-uz `ui_locales ["ru"]`, `voice` (null — озвучки нет, К7) — learning-plan эти поля не
читает, они не должны ему мешать.
"""

from __future__ import annotations

from typing import Any

from lp_course import COURSE, OLDER, STAGES, skill
from lp_zh import ZH_COURSE, pair

UZ_COURSE = "uz-core"
UZ_PAIR = "ru-uz"


def ru(text: str) -> dict[str, str]:
    return {"ru": text, "uz": ""}


def uz_lesson(lesson_id: str, module_id: str, primary: str, level: str) -> dict[str, Any]:
    return {
        "lesson_id": lesson_id, "module_id": module_id, "title": ru(lesson_id), "goal": ru(f"цель {lesson_id}"),
        "level": level, "kind": "core", "duration_min": 15, "primary_skill_id": primary, "scenario_id": None,
        "stages": STAGES, "audience": OLDER, "goals": [], "topics": [], "secondary_skill_ids": [],
        "prerequisite_skill_ids": [],
        "control_item_types": ["single_choice", "translate_choice", "order_words", "gap_fill"],  # К4: ввод есть
    }


UZ_LESSONS = [
    uz_lesson("uz-l-a0-01-unlilar", "uz-m0-alifbo", "uz.a0.pron.unlilar", "A0"),
    uz_lesson("uz-l-a0-02-harflar", "uz-m0-alifbo", "uz.a0.pron.harflar", "A0"),
    uz_lesson("uz-l-a1-01-ism", "uz-m1-tanishuv", "uz.a1.vocab.ism", "A1"),
    uz_lesson("uz-l-a1-02-oila", "uz-m1-tanishuv", "uz.a1.vocab.oila", "A1"),
    uz_lesson("uz-l-a2-01-kun", "uz-m4-kundalik", "uz.a2.vocab.kun", "A2"),
    uz_lesson("uz-l-b1-01-xonadon", "uz-m7-uy", "uz.b1.vocab.xonadon", "B1"),
]
UZ_CORE = [x["lesson_id"] for x in UZ_LESSONS]


def uz_course(version: str = "uz-snap-1") -> dict[str, Any]:
    modules = [
        {"module_id": "uz-m0-alifbo", "title": ru("Alifbo va tovushlar"), "goal": ru("Буквы и звуки"),
         "theme": "small_talk", "lesson_ids": ["uz-l-a0-01-unlilar", "uz-l-a0-02-harflar"]},
        {"module_id": "uz-m1-tanishuv", "title": ru("Tanishuv"), "goal": ru("Знакомство"), "theme": "small_talk",
         "lesson_ids": ["uz-l-a1-01-ism", "uz-l-a1-02-oila"]},
        {"module_id": "uz-m4-kundalik", "title": ru("Kundalik hayot"), "goal": ru("Распорядок дня"),
         "theme": "home", "lesson_ids": ["uz-l-a2-01-kun"]},
        {"module_id": "uz-m7-uy", "title": ru("Uy va turmush"), "goal": ru("Дом и быт"), "theme": "home",
         "lesson_ids": ["uz-l-b1-01-xonadon"]},
    ]
    skills = [skill(x["primary_skill_id"], "vocabulary", x["level"]) for x in UZ_LESSONS]
    return {
        "course_id": UZ_COURSE, "pair_id": UZ_PAIR, "snapshot_version": version, "title": ru("Узбекский язык"),
        "level_start": "A0", "level_end": "B1", "modules": modules, "skills": skills, "lessons": UZ_LESSONS,
    }


def uz_pair(*, status: str = "published", voice: str | None = None) -> dict[str, Any]:
    """Пара ru-uz справочника catalog (PairDirectoryItem спринта 11): аудитории, локали контента, голос."""
    item = pair(UZ_PAIR, UZ_COURSE if status == "published" else None, status=status,
                audiences=["teens", "adults"])
    item.update({"ui_locales": ["ru"], "voice": voice, "title": {"ru": "Узбекский", "uz": "Oʻzbek tili"}})
    return item


def s11_pairs() -> list[dict[str, Any]]:
    """Справочник пар после сида узбекского: ru-en всем, ru-zh и ru-uz — подросткам и взрослым, ru-kk — в планах."""
    en = pair("ru-en", COURSE, audiences=None)
    en["voice"] = "server"
    zh = pair("ru-zh", ZH_COURSE, audiences=["teens", "adults"])
    zh["voice"] = "server"
    return [en, zh, uz_pair(), pair("ru-kk", None, status="planned")]
