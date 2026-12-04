"""Правила траектории с рабочим уровнем (спринт 9, К7–К9, INTERNAL_API §3.1) — чистые функции curriculum.py.

Курс lp_course: m1 (A0) greet, be, numbers → m2 (A1) … → m3 (A2) …; реальный сид catalog с модулем m0-start
первым — старт «с нуля» с l-a0-01-letters.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from lp_course import ADULT_CORE, KIDS_CORE, course

from tilhero_learning_plan.domain.curriculum import (
    AreaResult,
    Diagnostic,
    Learner,
    WorkingLevel,
    audience_top,
    clamp_band,
    explain,
    plan_trajectory,
    plan_working,
)
from tilhero_learning_plan.domain.snapshot import CourseSnapshot

SNAP = CourseSnapshot.model_validate(course())
LEVEL = {lesson["lesson_id"]: lesson["level"] for lesson in course()["lessons"]}
A2_CORE = [lid for lid in ADULT_CORE if LEVEL[lid] == "A2"]


def diag_a1(start: str | None = "l-present") -> Diagnostic:
    areas = {a: AreaResult("assessed", "A1") for a in ("vocabulary", "grammar", "reading", "listening")}
    return Diagnostic(result_id="r", revision=1, provisional_level="A1", areas=areas,
                      recommended_start_lesson_id=start)


def ids(items: Any) -> list[str]:
    return [p.lesson.lesson_id for p in items]


def test_learner_level_a2_starts_with_a2_lessons_and_lower_ones_are_covered() -> None:
    plan = plan_trajectory(SNAP, Learner(audience="adults", working=WorkingLevel("A2", "learner")))
    assert ids(plan.mandatory) == A2_CORE  # уроки A0 и A1 — «можно пропустить», в план не входят
    assert plan.next is not None and plan.next.reason_codes[0] == "working_level_learner"
    text = explain(plan.next.reason_codes, goal=None, kids=False, band="A2")
    assert "A2" in text["ru"] and "A2" in text["uz"]


def test_working_level_replaces_diagnostic_bands_and_recommendation() -> None:
    # диагностика A1 рекомендует l-present; «Слишком сложно» → рабочий A0: план — с уроков A0
    learner = Learner(audience="adults", diagnostic=diag_a1(), working=WorkingLevel("A0", "too_hard"))
    plan = plan_trajectory(SNAP, learner)
    assert ids(plan.mandatory) == ADULT_CORE
    assert plan.next is not None and plan.next.lesson.lesson_id == "l-greet"
    assert plan.next.reason_codes[0] == "working_level_lowered"
    # без рабочего уровня — как раньше: рекомендация диагностики
    base = plan_trajectory(SNAP, Learner(audience="adults", diagnostic=diag_a1()))
    assert base.next is not None and base.next.lesson.lesson_id == "l-present"
    assert base.next.reason_codes[0] == "start_after_diagnostic"


def test_level_check_raises_and_credited_band_is_covered() -> None:
    plan = plan_trajectory(SNAP, Learner(audience="adults", diagnostic=diag_a1(),
                                         working=WorkingLevel("A2", "level_check", frozenset({"A1"}))))
    assert ids(plan.mandatory) == A2_CORE
    assert plan.next is not None and plan.next.reason_codes[0] == "level_checked"
    # верхняя ступень уроков аудитории засчитана: её уроки не прячутся — иначе план пуст (ревью спринта 9)
    top = plan_trajectory(SNAP, Learner(audience="adults", working=WorkingLevel("A2", "level_check",
                                                                               frozenset({"A1", "A2"}))))
    assert ids(top.mandatory) == A2_CORE


def test_working_level_not_above_audience_lessons() -> None:
    """Детям в курсе нет core-уроков A2: рабочий уровень A2 (выбор, засчитанная A1) планируется как A1, засчитанный
    A1 его уроки не прячет; A0 ниже — «можно пропустить»."""
    kids_a1 = [lid for lid in KIDS_CORE if LEVEL[lid] == "A1"]
    for covered in (frozenset(), frozenset({"A0", "A1"})):
        plan = plan_trajectory(SNAP, Learner(audience="kids", working=WorkingLevel("A2", "level_check", covered)))
        assert ids(plan.mandatory) == kids_a1, covered
    assert audience_top(SNAP, "kids") == "A1" and audience_top(SNAP, "adults") == "A2"
    w = plan_working(SNAP, WorkingLevel("A2", "learner", frozenset({"A0", "A1"})), "kids")
    assert w == WorkingLevel("A1", "learner", frozenset({"A0"}))


def test_repeat_below_working_level_is_not_hidden() -> None:
    # l-family (A1) пройден без зачёта, l-be (A0) — с зачётом; ученик выбрал A2
    learner = Learner(audience="adults", working=WorkingLevel("A2", "learner"),
                      lessons={"l-family": False, "l-be": True}, goal="travel")
    plan = plan_trajectory(SNAP, learner)
    assert ids(plan.mandatory) == A2_CORE  # план всё равно начинается с рабочего уровня
    assert plan.optional[0].lesson.lesson_id == "l-family" and plan.optional[0].repeat
    assert plan.optional[0].reason_codes[0] == "repeat"
    planned = ids(plan.mandatory) + ids(plan.optional)
    assert "l-be" not in planned and "l-greet" not in planned  # пройденный и «можно пропустить» — не в плане
    # «повторить» на уровне не ниже рабочего — на своём месте в обязательных
    same = plan_trajectory(SNAP, Learner(audience="adults", working=WorkingLevel("A1", "learner"),
                                         lessons={"l-family": False}))
    assert ids(same.mandatory)[0] == "l-family" and same.mandatory[0].repeat


def test_onboarding_zero_starts_from_the_beginning() -> None:
    plan = plan_trajectory(SNAP, Learner(audience="adults", working=WorkingLevel("A0", "onboarding")))
    assert ids(plan.mandatory) == ADULT_CORE
    assert plan.next is not None and plan.next.reason_codes[0] == "no_diagnostic"


def test_working_level_is_clamped_to_course_and_kids_get_kids_lessons() -> None:
    assert clamp_band("B2", "A0", "A2") == "A2" and clamp_band("A0", "A1", "B1") == "A1"
    plan = plan_trajectory(SNAP, Learner(audience="adults", working=WorkingLevel("B2", "learner")))
    assert ids(plan.mandatory) == A2_CORE
    kids = plan_trajectory(SNAP, Learner(audience="kids", working=WorkingLevel("A1", "learner")))
    assert ids(kids.mandatory) == [lid for lid in KIDS_CORE if LEVEL[lid] == "A1"]


def test_explanation_without_band_skips_level_sentence_and_kids_texts_are_soft() -> None:
    adult = explain(["working_level_lowered"], goal=None, kids=False, band="A0")
    assert "A0" in adult["ru"]
    kid = explain(["working_level_lowered"], goal=None, kids=True, band="A0")
    assert "снижен" not in kid["ru"]
    no_band = explain(["working_level_learner"], goal=None, kids=False, band=None)
    assert no_band["ru"] == "Следующий шаг по программе курса."


# ---------------------------------------------------------------- реальный сид catalog: m0-start первым (поток A)

CATALOG_SEED = Path(__file__).resolve().parents[2] / "catalog" / "migrations" / "seed"


def seed_snapshot() -> dict[str, Any]:
    """Снимок курса из сида catalog + модуль A0 (миграция catalog 0006: m0-start первым в module_ids)."""
    def load(name: str) -> Any:
        return json.loads((CATALOG_SEED / name).read_text(encoding="utf-8"))

    course_ = load("course.json")
    modules = {m["module_id"]: m for m in [*load("modules.json"), *load("a0/modules.json")]}
    lessons = {x["lesson_id"]: x for x in [*load("lessons.json"), *load("a0/lessons.json")]}
    skills = [*load("skills.json"), *load("a0/skills.json")]
    order = ["m0-start", *(m for m in course_["module_ids"] if m != "m0-start")]
    out_modules, out_lessons = [], []
    for mid in order:
        m = modules[mid]
        out_modules.append({"module_id": mid, "title": m["title"], "goal": m["goal"], "theme": m["theme"],
                            "lesson_ids": [lid for lid in m["lesson_ids"] if lid in lessons]})
        for lid in m["lesson_ids"]:
            p = lessons[lid]
            out_lessons.append({
                "lesson_id": lid, "module_id": p["module_id"], "title": p["title"], "goal": p["goal"],
                "level": p["level"], "kind": p["kind"], "duration_min": p["duration_min"],
                "primary_skill_id": p["primary_skill_id"], "scenario_id": p.get("scenario_id"),
                "stages": [{"type": s["type"], "minutes": s["minutes"]} for s in p["stages"]],
                "audience": p["audience"], "goals": p["goals"], "topics": p["topics"],
                "secondary_skill_ids": p["secondary_skill_ids"], "prerequisite_skill_ids": p["prerequisite_skill_ids"],
                "control_item_types": [c["type"] for c in p.get("control_items", [])],
            })
    return {
        "course_id": course_["course_id"], "pair_id": course_["pair_id"], "snapshot_version": "seed-a0",
        "title": course_["title"], "level_start": course_["level_start"], "level_end": course_["level_end"],
        "modules": out_modules, "lessons": out_lessons,
        "skills": [{"skill_id": s["skill_id"], "area": s["area"], "title": s["title"], "level": s["level"],
                    "prerequisites": s["prerequisites"], "diagnostic_tags": s.get("diagnostic_tags", [])}
                   for s in skills if s.get("course_id", course_["course_id"]) == course_["course_id"]],
    }


@pytest.fixture(scope="module")
def seed() -> CourseSnapshot:
    if not (CATALOG_SEED / "a0" / "lessons.json").exists():
        pytest.skip("нет сида модуля A0 (поток A)")
    return CourseSnapshot.model_validate(seed_snapshot())


@pytest.mark.parametrize("audience", ["kids", "teens", "adults"])
def test_zero_start_begins_with_first_steps_module(seed: CourseSnapshot, audience: str) -> None:
    plan = plan_trajectory(seed, Learner(audience=audience, working=WorkingLevel("A0", "onboarding")))
    assert plan.next is not None and plan.next.lesson.lesson_id == "l-a0-01-letters"
    first_steps = [p.lesson.lesson_id for p in plan.mandatory if p.lesson.module_id == "m0-start"]
    assert first_steps == [f"l-a0-0{i}-{s}" for i, s in enumerate(
        ["letters", "numbers", "colors", "to-be", "family", "food-like", "days-time", "polite"], 1)]
    assert plan.mandatory[0].reason_codes[0] == "no_diagnostic"


def test_too_hard_from_a1_puts_first_steps_ahead(seed: CourseSnapshot) -> None:
    diag = Diagnostic(result_id="r", revision=1, provisional_level="A1",
                      areas={a: AreaResult("assessed", "A1") for a in ("vocabulary", "grammar", "reading",
                                                                        "listening")},
                      recommended_start_lesson_id="l-02-where-from")
    plan = plan_trajectory(seed, Learner(audience="adults", diagnostic=diag, working=WorkingLevel("A0", "too_hard")))
    assert plan.next is not None and plan.next.lesson.lesson_id == "l-a0-01-letters"
    assert plan.next.reason_codes[0] == "working_level_lowered"
    level_of = {lesson.lesson_id: lesson.level for lesson in seed.lessons}
    assert [level_of[p.lesson.lesson_id] for p in plan.mandatory][:9] == ["A0"] * 9  # 8 уроков A0 + «Привет!»
