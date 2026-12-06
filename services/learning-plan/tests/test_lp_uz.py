"""Спринт 11 (К9–К11, INTERNAL_API спринта 11 §5.1; AT-131, AT-132, AT-138): третья пара ru-uz в плане.

- онбординг 14+ «Узбекский → С нуля» — план с первого урока модуля «Alifbo va tovushlar», рабочий уровень A0;
- смена ru-en → ru-zh → ru-uz → ru-en: у каждой пары свои траектория, рабочий уровень и «Все уроки», возврат на пару —
  та же ревизия; диагностика узбекского не трогает английский;
- ребёнку ru-uz недоступна (аудитории пары — подростки и взрослые): PATCH, траектория и «Все уроки» — 409
  PAIR_NOT_AVAILABLE;
- «Все уроки» узбекского — полосы A0–B1; на последней полосе (B1) «Проверить уровень» не предлагается, lessons по ней не
  спрашивается;
- события tick несут course_pair ru-uz; новые поля справочника (`voice`, `ui_locales`) learning-plan не мешают.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from lp_course import areas
from lp_uz import UZ_CORE, UZ_COURSE, UZ_PAIR, s11_pairs, uz_course, uz_pair
from lp_zh import ZH_COURSE, zh_course

UPDATED = "learning.plan.updated.v1"


def setup(env) -> None:
    env.catalog.pairs = s11_pairs()
    env.catalog.courses = {ZH_COURSE: zh_course(), UZ_COURSE: uz_course()}


async def patch(env, user: uuid.UUID, body: dict[str, Any], expect: int = 200, **params: Any) -> dict[str, Any]:
    r = await env.c.patch("/internal/v1/me/plan", json=body, params=params, headers=env.h(user))
    assert r.status_code == expect, r.text
    return dict(r.json())


async def tree(env, user: uuid.UUID, audience: str = "adults", expect: int = 200, **params: Any) -> dict[str, Any]:
    r = await env.c.get("/internal/v1/plan/course", params={"audience": audience, **params}, headers=env.h(user))
    assert r.status_code == expect, r.text
    return dict(r.json())


async def uz_diagnostic(env, user: uuid.UUID, level: str = "A2") -> None:
    await env.publish("diagnostics.completed.v1", {
        "user_id": str(user), "pair_id": UZ_PAIR, "result_id": str(uuid.uuid4()), "revision": 1,
        "test_id": "dx-uz-adult", "test_version": 1, "provisional_level": level,
        "areas": areas(vocabulary=level, grammar=level, reading=level, listening=None),
        "recommended_start_lesson_id": None, "completed_at": "2026-11-16T07:00:00Z"}, producer="diagnostics")


# ---------------------------------------------------------------- онбординг и старт новой пары


async def test_onboarding_uzbek_from_zero_starts_with_alifbo(env, user) -> None:
    """AT-131: язык → «Узбекский» → «С нуля» → план с первого урока «Alifbo va tovushlar»."""
    setup(env)
    await env.profile(user, age_band="18+")
    body = await patch(env, user, {"course_pair": UZ_PAIR})
    assert body["course_pair"] == UZ_PAIR
    [ev] = [e for e in await env.events(UPDATED, user) if "course_pair" in e.payload["changed_fields"]]
    assert ev.payload["course_pair"] == UZ_PAIR
    await patch(env, user, {"goal": "travel", "level_self": "zero",
                            "schedule": {"preset": "daily", "preferred_time": "19:00"}})
    r = await env.c.post("/internal/v1/me/plan/onboarding/complete", headers=env.h(user))
    assert r.status_code == 200 and r.json()["course_pair"] == UZ_PAIR, r.text
    assert await env.sql("SELECT level_self_pair FROM plans WHERE user_id = :u", u=user) == [(UZ_PAIR,)]
    t = await env.trajectory(user, audience="adults")  # без pair_id — активная пара плана
    assert (t["pair_id"], t["course_id"]) == (UZ_PAIR, UZ_COURSE)
    assert t["next"]["lesson_id"] == UZ_CORE[0] and [x["lesson_id"] for x in t["mandatory"]] == UZ_CORE
    course = await tree(env, user)
    assert (course["pair_id"], course["working_band"], course["working_source"]) == (UZ_PAIR, "A0", "onboarding")
    assert [lv["band"] for lv in course["levels"]] == ["A0", "A1", "A2", "B1"]
    first = course["levels"][0]["modules"][0]
    assert first["module_id"] == "uz-m0-alifbo" and first["title"] == {"ru": "Alifbo va tovushlar", "uz": ""}
    assert first["lessons"][0]["lesson_id"] == UZ_CORE[0] and first["lessons"][0]["status"] == "next"


async def test_switch_en_zh_uz_en_independent(env, user) -> None:
    """AT-132: у каждой пары свои траектория и рабочий уровень; возврат на пару — та же ревизия."""
    setup(env)
    await env.profile(user, age_band="18+")
    await env.diagnostic(user, level="A1")  # английский: ru-en
    en1 = await env.trajectory(user, audience="adults")
    assert en1["pair_id"] == "ru-en"
    await patch(env, user, {"course_pair": "ru-zh"})
    r = await env.c.put("/internal/v1/plan/level", params={"audience": "adults"}, headers=env.h(user),
                        json={"band": "A2"})
    assert r.status_code == 200, r.text
    zh1 = r.json()
    await patch(env, user, {"course_pair": UZ_PAIR})
    uz1 = await env.trajectory(user, audience="adults")
    assert (uz1["pair_id"], uz1["revision"], uz1["next"]["lesson_id"]) == (UZ_PAIR, 1, UZ_CORE[0])
    r = await env.c.put("/internal/v1/plan/level", params={"audience": "adults"}, headers=env.h(user),
                        json={"band": "B1"})
    assert r.status_code == 200 and r.json()["next"]["lesson_id"] == "uz-l-b1-01-xonadon", r.text
    rows = await env.sql("SELECT pair_id, band, source FROM working_levels WHERE user_id = :u ORDER BY pair_id",
                         u=user)
    assert rows == [("ru-uz", "B1", "learner"), ("ru-zh", "A2", "learner")]
    # обратно на английский: та же ревизия, уровень по диагностике; китайский не тронут
    await patch(env, user, {"course_pair": "ru-en"})
    en2 = await env.trajectory(user, audience="adults")
    assert (en2["pair_id"], en2["revision"], en2["next"]) == ("ru-en", en1["revision"], en1["next"])
    assert (await tree(env, user))["working_source"] == "diagnostic"
    zh2 = await env.trajectory(user, audience="adults", pair_id="ru-zh")
    assert zh2["revision"] == zh1["revision"] and zh2["next"]["lesson_id"] == "zh-l-a2-01-day"
    uz2 = await env.trajectory(user, audience="adults", pair_id=UZ_PAIR)
    assert uz2["next"]["lesson_id"] == "uz-l-b1-01-xonadon" and UZ_CORE[0] != uz2["next"]["lesson_id"]
    # «Слишком сложно» без pair_id — по активной паре (английский): узбекский и китайский уровни не тронуты
    r = await env.c.post("/internal/v1/plan/level/lower", headers=env.h(user),
                         json={"session_id": str(uuid.uuid4()), "lesson_level": "A1"})
    assert r.status_code == 200 and r.json()["band"] == "A0", r.text
    assert await env.sql("SELECT pair_id, band FROM working_levels WHERE user_id = :u ORDER BY pair_id",
                         u=user) == [("ru-en", "A0"), ("ru-uz", "B1"), ("ru-zh", "A2")]


async def test_uzbek_diagnostic_does_not_touch_english(env, user) -> None:
    setup(env)
    await env.profile(user, age_band="18+")
    await env.onboard(user, at=env.now)
    en_tree = await tree(env, user)
    await uz_diagnostic(env, user, "A2")
    uz_tree = await tree(env, user, pair_id=UZ_PAIR)
    assert (uz_tree["pair_id"], uz_tree["working_band"], uz_tree["working_source"]) == (UZ_PAIR, "A2", "diagnostic")
    again = await tree(env, user)
    assert again["pair_id"] == "ru-en" and again["working_band"] == en_tree["working_band"]
    assert again["levels"] == en_tree["levels"]


# ---------------------------------------------------------------- дети и аудитории


async def test_kids_never_get_uzbek(env) -> None:
    """К11: ребёнку ru-uz — 409 PAIR_NOT_AVAILABLE (PATCH, траектория, «Все уроки»), детский сегмент «липкий»;
    подростку — доступна."""
    setup(env)
    kid, child, teen = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    out = await patch(env, kid, {"course_pair": UZ_PAIR}, 409, audience="kids")
    assert out["code"] == "PAIR_NOT_AVAILABLE" and out["details"] == {"pair_id": UZ_PAIR}
    await env.profile(child, kind="child", age_band="6-9")
    assert (await patch(env, child, {"course_pair": UZ_PAIR}, 409, audience="adults"))["code"] == "PAIR_NOT_AVAILABLE"
    body = await env.trajectory(child, expect=409, pair_id=UZ_PAIR, audience="kids")
    assert body["code"] == "PAIR_NOT_AVAILABLE" and body["details"] == {"pair_id": UZ_PAIR}
    assert (await tree(env, child, audience="kids", expect=409, pair_id=UZ_PAIR))["code"] == "PAIR_NOT_AVAILABLE"
    assert (await env.trajectory(child, audience="kids"))["pair_id"] == "ru-en"
    assert (await patch(env, teen, {"course_pair": UZ_PAIR}, audience="teens"))["course_pair"] == UZ_PAIR
    # пара снова в планах (откат «Языки» → planned) — 409 и взрослому
    env.catalog.pairs = [*s11_pairs()[:2], uz_pair(status="planned")]
    await env.sql("DELETE FROM catalog_pairs")
    adult = uuid.uuid4()
    await env.profile(adult, age_band="18+")
    assert (await patch(env, adult, {"course_pair": UZ_PAIR}, 409))["code"] == "PAIR_NOT_AVAILABLE"


# ---------------------------------------------------------------- «Проверить уровень» и события


async def test_level_check_not_offered_on_last_uzbek_band(env, user) -> None:
    """AT-138: «Все уроки» ru-uz — полосы A0–B1; B1 — последняя: проверка не предлагается, lessons не спрашивается."""
    setup(env)
    await env.profile(user, age_band="18+")
    await patch(env, user, {"course_pair": UZ_PAIR})
    course = await tree(env, user)
    checks = {lv["band"]: lv["level_check"] for lv in course["levels"]}
    assert list(checks) == ["A0", "A1", "A2", "B1"]
    assert checks["B1"] == {"available": False, "next_attempt_at": None}
    assert all(checks[b]["available"] for b in ("A0", "A1", "A2"))
    asked = [c for c in env.lessons.calls if c["query"].get("pair_id") == UZ_PAIR]
    assert sorted(c["band"] for c in asked) == ["A0", "A1", "A2"]
    assert all(c["query"]["audience"] == "adults" for c in asked)


async def test_tick_events_carry_uzbek_pair(env) -> None:
    setup(env)
    en_user, uz_user = uuid.uuid4(), uuid.uuid4()
    at = datetime(2026, 11, 16, 3, 0, tzinfo=UTC)
    for u in (en_user, uz_user):
        await env.profile(u, age_band="18+")
        await env.onboard(u, at=at)
    await patch(env, uz_user, {"course_pair": UZ_PAIR})
    await env.tick(datetime(2026, 11, 16, 14, 5, tzinfo=UTC), since=datetime(2026, 11, 16, 13, 55, tzinfo=UTC))
    reminders = {e.payload["user_id"]: e.payload for e in await env.events("learning.reminder.due.v1")}
    assert "course_pair" not in reminders[str(en_user)]  # английский — без изменений
    assert reminders[str(uz_user)]["course_pair"] == UZ_PAIR
    await env.tick(datetime(2026, 11, 16, 19, 5, tzinfo=UTC))
    missed = {e.payload["user_id"]: e.payload for e in await env.events("learning.session.missed.v1")}
    assert "course_pair" not in missed[str(en_user)] and missed[str(uz_user)]["course_pair"] == UZ_PAIR


def test_snapshot_accepts_empty_uz_but_requires_ru() -> None:
    """К5: Localized контента ru-uz — `{ru, uz: ""}`; снимок uz-core читается, без RU — нет (как раньше)."""
    import copy

    import pytest
    from pydantic import ValidationError

    from tilhero_learning_plan.domain.snapshot import CourseSnapshot

    snap = CourseSnapshot.model_validate(uz_course())
    assert snap.lessons[0].title.uz == "" and snap.lessons[0].title.ru == UZ_CORE[0]
    broken = copy.deepcopy(uz_course())
    broken["lessons"][0]["title"] = {"ru": "", "uz": ""}
    with pytest.raises(ValidationError):
        CourseSnapshot.model_validate(broken)


def test_parse_pairs_tolerates_voice_and_ui_locales() -> None:
    from tilhero_learning_plan.domain.pairs import parse_pairs

    parsed = parse_pairs({"items": s11_pairs()})
    assert parsed[UZ_PAIR].available and parsed[UZ_PAIR].course_id == UZ_COURSE
    assert parsed[UZ_PAIR].audiences == frozenset({"teens", "adults"}) and not parsed[UZ_PAIR].open_to("kids")
    assert parsed["ru-en"].open_to("kids") and not parsed["ru-kk"].available
