"""Рабочий уровень и «Все уроки» через API (спринт 9, INTERNAL_API §3, AT-102, AT-107, AT-109…AT-111).

- PUT /internal/v1/plan/level — выбор ученика → новая ревизия и событие; тот же уровень — та же ревизия; уровень
  вне курса — 422;
- POST /internal/v1/plan/level/lower — ступень ниже уровня урока, не ниже A0 и не выше текущего; идемпотентно по
  session_id; урок A0 уровень не меняет;
- lesson.level_check.completed.v1 — сдана: уровень засчитан, рабочий — следующая ступень; не сдана — ничего;
- «С нуля» (самооценка zero) без диагностики — A0 onboarding; диагностика её заменяет;
- GET /internal/v1/plan/course — статусы, аудитория, «Проверить уровень» из lessons.
"""

from __future__ import annotations

import uuid
from typing import Any

from lp_course import ADULT_CORE, KIDS_CORE, course

from tilhero_common.messaging import make_envelope
from tilhero_common.testing import assert_event_conforms

LEVEL = {lesson["lesson_id"]: lesson["level"] for lesson in course()["lessons"]}
A2_CORE = [lid for lid in ADULT_CORE if LEVEL[lid] == "A2"]


async def put_level(env, user: uuid.UUID, band: str, expect: int = 200, **params: Any) -> dict[str, Any]:
    r = await env.c.put("/internal/v1/plan/level", params={"audience": "adults", **params}, headers=env.h(user),
                        json={"band": band})
    assert r.status_code == expect, r.text
    return dict(r.json())


async def lower(env, user: uuid.UUID, session_id: uuid.UUID, lesson_level: str, expect: int = 200) -> dict[str, Any]:
    r = await env.c.post("/internal/v1/plan/level/lower", headers=env.h(user),
                         json={"session_id": str(session_id), "lesson_level": lesson_level})
    assert r.status_code == expect, r.text
    return dict(r.json())


async def tree(env, user: uuid.UUID, audience: str = "adults", expect: int = 200) -> dict[str, Any]:
    r = await env.c.get("/internal/v1/plan/course", params={"audience": audience}, headers=env.h(user))
    assert r.status_code == expect, r.text
    return dict(r.json())


async def level_check(env, user: uuid.UUID, band: str, passed: bool, *, session_id: uuid.UUID | None = None,
                      producer: str = "lessons") -> uuid.UUID:
    sid = session_id or uuid.uuid4()
    ev = make_envelope("lesson.level_check.completed.v1", {
        "user_id": str(user), "pair_id": "ru-en", "session_id": str(sid), "band": band,
        "correct": 9 if passed else 5, "total": 10, "passed": passed, "finished_at": "2026-11-16T07:30:00Z",
    }, producer=producer)
    assert_event_conforms(ev)
    await env.bus.publish(ev)
    await env.flush()
    return sid


def mandatory(body: dict[str, Any]) -> list[str]:
    return [x["lesson_id"] for x in body["mandatory"]]


def statuses(t: dict[str, Any]) -> dict[str, str]:
    return {lesson["lesson_id"]: lesson["status"] for lv in t["levels"] for m in lv["modules"]
            for lesson in m["lessons"]}


async def history(env, user: uuid.UUID) -> list[Any]:
    return await env.sql("SELECT band, previous_band, source, ref FROM working_level_history WHERE user_id = :u "
                         "ORDER BY recorded_at, set_at", u=user)


# ---------------------------------------------------------------- выбор ученика (AT-110)


async def test_learner_chooses_level_new_revision_and_explanation(env, user) -> None:
    first = await env.trajectory(user, audience="adults")
    assert first["next"]["lesson_id"] == "l-greet"
    body = await put_level(env, user, "A2")
    assert body["revision"] == first["revision"] + 1
    assert mandatory(body) == A2_CORE
    assert body["next"]["reason_codes"][0] == "working_level_learner"
    assert "A2" in body["next"]["explanation"]["ru"] and "A2" in body["next"]["explanation"]["uz"]
    events = await env.events("learning.trajectory.updated.v1", user)
    assert events[-1].payload["revision"] == body["revision"] and events[-1].payload["next_lesson_id"] == "l-past"
    assert events[-1].payload["reason_codes"][0] == "working_level_learner"
    # тот же уровень — та же ревизия, без события и без второй строки истории
    again = await put_level(env, user, "A2")
    assert again["revision"] == body["revision"]
    assert len(await env.events("learning.trajectory.updated.v1", user)) == len(events)
    assert [tuple(r) for r in await history(env, user)] == [("A2", None, "learner", None)]
    # A0 → план с начала курса; уровня нет в курсе — 422
    zero = await put_level(env, user, "A0")
    assert zero["next"]["lesson_id"] == "l-greet" and mandatory(zero) == ADULT_CORE
    err = await put_level(env, user, "B1", expect=422)
    assert err["code"] == "LEVEL_NOT_IN_COURSE" and err["details"] == {"band": "B1", "level_start": "A0",
                                                                         "level_end": "A2"}
    bad = await env.c.put("/internal/v1/plan/level", headers=env.h(user), json={"band": "A1", "source": "too_hard"})
    assert bad.status_code == 422
    t = await tree(env, user)
    assert t["working_band"] == "A0" and t["working_source"] == "learner"


async def test_level_routes_only_for_telegram_bff(env, user) -> None:
    for method, path, body in (("PUT", "/internal/v1/plan/level", {"band": "A1"}),
                               ("POST", "/internal/v1/plan/level/lower",
                                {"session_id": str(uuid.uuid4()), "lesson_level": "A1"}),
                               ("GET", "/internal/v1/plan/course", None)):
        r = await env.c.request(method, path, headers=env.h(user, issuer="lessons"), json=body)
        assert r.status_code == 403, (path, r.text)


# ---------------------------------------------------------------- «Слишком сложно» (AT-107)


async def test_too_hard_lowers_one_step_idempotently_and_not_below_a0(env, user) -> None:
    await env.profile(user)
    await env.diagnostic(user, level="A1", start="l-present")
    await env.flush()
    before = await env.trajectory(user)
    assert before["next"]["lesson_id"] == "l-present"
    s1 = uuid.uuid4()
    res = await lower(env, user, s1, "A1")
    assert res == {"previous_band": "A1", "band": "A0", "changed": True}
    assert await lower(env, user, s1, "A1") == res  # повтор той же сессии — тот же ответ, без второго понижения
    after = await env.trajectory(user)
    assert after["revision"] == before["revision"] + 1
    assert after["next"]["lesson_id"] == "l-greet"
    assert after["next"]["reason_codes"][0] == "working_level_lowered"
    # другая сессия урока A1: ступень ниже — A0, текущий уже A0 → без изменений
    assert await lower(env, user, uuid.uuid4(), "A1") == {"previous_band": "A0", "band": "A0", "changed": False}
    # урок A2 — ступень ниже A1, но не выше текущего A0
    assert await lower(env, user, uuid.uuid4(), "A2") == {"previous_band": "A0", "band": "A0", "changed": False}
    # урок A0 — уровень не меняется (лёгкий режим — у lessons)
    assert await lower(env, user, uuid.uuid4(), "A0") == {"previous_band": "A0", "band": "A0", "changed": False}
    assert [tuple(r) for r in await history(env, user)] == [("A0", "A1", "too_hard", str(s1))]
    assert (await env.trajectory(user))["revision"] == after["revision"]


async def test_too_hard_from_a2_lesson_lowers_to_a1(env, user) -> None:
    await put_level(env, user, "A2")
    sid = uuid.uuid4()
    assert await lower(env, user, sid, "A2") == {"previous_band": "A2", "band": "A1", "changed": True}
    body = await env.trajectory(user, audience="adults")
    assert body["next"]["lesson_id"] == "l-family" and body["next"]["reason_codes"][0] == "working_level_lowered"
    assert "A1" in body["next"]["explanation"]["ru"]


async def test_too_hard_without_any_level(env, user) -> None:
    assert await lower(env, user, uuid.uuid4(), "A1") == {"previous_band": None, "band": "A0", "changed": True}
    assert await lower(env, user, uuid.uuid4(), "A0") == {"previous_band": "A0", "band": "A0", "changed": False}
    other = uuid.uuid4()
    assert await lower(env, other, uuid.uuid4(), "A0") == {"previous_band": None, "band": None, "changed": False}
    r = await env.c.post("/internal/v1/plan/level/lower", headers=env.h(user),
                         json={"session_id": "not-a-uuid", "lesson_level": "A1"})
    assert r.status_code == 422


# ---------------------------------------------------------------- «Проверить уровень» (AT-111)


async def test_level_check_passed_raises_level_and_marks_band_covered(env, user) -> None:
    await env.profile(user)
    await env.diagnostic(user, level="A1", start="l-present")
    await env.flush()
    await env.trajectory(user)
    await level_check(env, user, "A1", passed=False)
    assert await history(env, user) == []  # не сдана — ничего
    sid = await level_check(env, user, "A1", passed=True)
    body = await env.trajectory(user)
    assert mandatory(body) == A2_CORE
    assert body["next"]["reason_codes"][0] == "level_checked" and "A2" in body["next"]["explanation"]["ru"]
    t = await tree(env, user)
    assert t["working_band"] == "A2" and t["working_source"] == "level_check"
    covered = {lv["band"]: lv["covered"] for lv in t["levels"]}
    assert covered == {"A0": True, "A1": True, "A2": False}
    st = statuses(t)
    assert st["l-family"] == "covered" and st["l-greet"] == "covered" and st["l-past"] == "next"
    # повторная публикация (новый event_id, та же сессия) — без второй смены
    await level_check(env, user, "A1", passed=True, session_id=sid)
    assert len(await history(env, user)) == 1
    # чужой издатель — без действия
    await level_check(env, user, "A2", passed=True, producer="gamification")
    assert len(await history(env, user)) == 1


async def test_level_check_top_band_and_never_lowers(env, user) -> None:
    await put_level(env, user, "A2")
    await level_check(env, user, "A0", passed=True)  # ниже текущего: уровень не падает, A0 засчитан
    t = await tree(env, user)
    assert t["working_band"] == "A2" and t["working_source"] == "level_check"
    await level_check(env, user, "A2", passed=True)  # верхняя ступень курса: выше не поднимается
    # ревью спринта 9: засчитанный последний уровень не опустошает план — его уроки остаются (дальше учить нечего)
    body = await env.trajectory(user, audience="adults")
    assert mandatory(body) == A2_CORE
    assert body["next"]["reason_codes"][0] == "level_checked"
    t = await tree(env, user)
    assert t["working_band"] == "A2" and all(lv["covered"] for lv in t["levels"])
    # выбор ученика снимает засчитанные уровни не ниже выбранного
    chosen = await put_level(env, user, "A2")
    assert mandatory(chosen) == A2_CORE


# ---------------------------------------------------------------- «С нуля» (AT-102) и диагностика


async def test_onboarding_zero_without_diagnostic(env, user) -> None:
    r = await env.c.patch("/internal/v1/me/plan", headers=env.h(user), json={"level_self": "zero"})
    assert r.status_code == 200, r.text
    body = await env.trajectory(user, audience="adults")
    assert body["next"]["lesson_id"] == "l-greet" and body["next"]["reason_codes"][0] == "no_diagnostic"
    t = await tree(env, user)
    assert t["working_band"] == "A0" and t["working_source"] == "onboarding"
    [(basis,)] = await env.sql("SELECT basis FROM trajectories WHERE user_id = :u ORDER BY revision DESC LIMIT 1",
                               u=user)
    assert basis["working"] == {"band": "A0", "source": "onboarding", "covered": []}
    assert await env.sql("SELECT * FROM working_levels WHERE user_id = :u", u=user) == []  # не хранится
    # «Слишком сложно» на A0 — без изменений; самооценка сменилась — уровня «С нуля» больше нет
    assert (await lower(env, user, uuid.uuid4(), "A0"))["changed"] is False
    await env.c.patch("/internal/v1/me/plan", headers=env.h(user), json={"level_self": "some"})
    assert (await tree(env, user))["working_source"] is None
    # диагностика — основа: после неё уровень по диагностике
    await env.c.patch("/internal/v1/me/plan", headers=env.h(user), json={"level_self": "zero"})
    await env.profile(user)
    await env.diagnostic(user, level="A1", start="l-present")
    await env.flush()
    t = await tree(env, user)
    assert t["working_band"] == "A1" and t["working_source"] == "diagnostic"
    assert (await env.trajectory(user))["next"]["reason_codes"][0] == "start_after_diagnostic"


async def test_newer_diagnostic_supersedes_working_level(env, user) -> None:
    await env.profile(user)
    await env.diagnostic(user, level="A1", start="l-present", completed_at="2026-11-16T07:00:00Z")
    await env.flush()
    await lower(env, user, uuid.uuid4(), "A1")  # 08:00 — позже диагностики
    assert (await tree(env, user))["working_source"] == "too_hard"
    await env.diagnostic(user, level="A2", start="l-past", completed_at="2026-11-16T09:00:00Z", revision=2,
                         vocabulary="A2", grammar="A2", reading="A2", listening="A2")
    await env.flush()
    t = await tree(env, user)
    assert t["working_band"] == "A2" and t["working_source"] == "diagnostic"
    assert (await env.trajectory(user))["next"]["lesson_id"] == "l-past"


# ---------------------------------------------------------------- «Все уроки» (AT-109)


async def test_course_tree_statuses_audience_and_level_checks(env, user) -> None:
    await env.profile(user)
    await env.diagnostic(user, level="A1", start="l-present")
    await env.skills(user, {"s.be": "demonstrated"})
    sid_pass, sid_fail = uuid.uuid4(), uuid.uuid4()
    for sid, lesson, passed in ((sid_pass, "l-family", True), (sid_fail, "l-listen", False)):
        await env.publish("lesson.session.completed.v1", {
            "session_id": str(sid), "user_id": str(user), "kind": "lesson", "pair_id": "ru-en", "lesson_id": lesson,
            "scenario_id": None, "asset_id": None, "status": "completed", "outcome": "success", "minutes": 15,
            "local_date": "2026-11-16", "evaluation_id": str(uuid.uuid4()), "passed": passed,
            "practice_only": False, "finished_at": "2026-11-16T05:30:00Z"}, producer="lessons")
    await env.flush()
    env.lessons.status["A1"] = {"available": False, "next_attempt_at": "2026-11-17T08:00:00Z"}
    t = await tree(env, user)
    assert t["pair_id"] == "ru-en" and t["course_id"] == "en-core"
    assert t["working_band"] == "A1" and t["working_source"] == "diagnostic"
    assert [lv["band"] for lv in t["levels"]] == ["A0", "A1", "A2"]
    assert [m["module_id"] for m in t["levels"][1]["modules"]] == ["m2"]
    st = statuses(t)
    assert st["l-family"] == "passed" and st["l-listen"] == "repeat" and st["l-present"] == "next"
    assert st["l-routine"] == "in_plan" and st["l-past"] == "in_plan"
    assert st["l-be"] == "covered"  # навык освоен
    assert st["l-greet"] == "covered"  # ниже уровня, не в плане
    assert st["l-interview"] == "new"  # дополнительный без совпадения цели
    assert "l-animals" not in st and "l-song" not in st  # детские уроки взрослому не показываются
    lesson = t["levels"][1]["modules"][0]["lessons"][0]
    assert set(lesson) == {"lesson_id", "module_id", "title", "goal", "level", "kind", "duration_min",
                           "primary_skill_id", "scenario_id", "stages", "status"}
    checks = {lv["band"]: lv["level_check"] for lv in t["levels"]}
    assert checks["A1"] == {"available": False, "next_attempt_at": "2026-11-17T08:00:00Z"}
    assert checks["A0"] == {"available": True, "next_attempt_at": None}
    # A2 — последний уровень уроков взрослого: проверка не предлагается, lessons не спрашивается
    assert checks["A2"] == {"available": False, "next_attempt_at": None}
    assert {c["band"] for c in env.lessons.calls} == {"A0", "A1"}
    calls = [c for c in env.lessons.calls if c["band"] == "A1"]
    assert calls and calls[0]["iss"] == "learning-plan" and calls[0]["aud"] == "lessons"
    assert calls[0]["sub"] == str(user)
    # ревью спринта 9 (🟢 2): аудитория и пара — от дерева (без них lessons без проекции возраста считал бы kids)
    assert calls[0]["query"] == {"band": "A1", "pair_id": "ru-en", "audience": "adults"}
    # дерево не создаёт лишних ревизий: та же траектория
    revs = len(await env.revisions(user))
    await tree(env, user)
    assert len(await env.revisions(user)) == revs


async def test_course_tree_kids_and_lessons_unavailable(env, user) -> None:
    await env.profile(user, kind="child", age_band="6-9")
    await env.flush()
    env.lessons.down = True
    t = await tree(env, user, audience="adults")  # детский сегмент «липкий»
    st = statuses(t)
    assert set(st) == set(KIDS_CORE) | {"l-song", "l-cafe"}  # дополнительные для всех и детские
    # lessons недоступен — «можно» без срока; последний детский уровень (A1) — проверки нет (засчитывать некуда)
    checks = {lv["band"]: lv["level_check"] for lv in t["levels"]}
    assert checks == {"A0": {"available": True, "next_attempt_at": None},
                      "A1": {"available": False, "next_attempt_at": None}}
    assert t["working_band"] is None and t["working_source"] is None
    assert all(not lv["covered"] for lv in t["levels"])
    assert st["l-greet"] == "next" and st["l-song"] == "new"


async def test_kid_last_kids_level_keeps_plan(env, user) -> None:
    """Гипотеза ревью фронтенда спринта 9: ребёнку нельзя попасть в пустой план. Проверка A0 — к урокам A1 (детские
    A1 есть); проверка последнего детского уровня (A1) не предлагается, а если засчитана (или выбран уровень без
    детских уроков) — рабочий уровень не выше A1 и уроки A1 остаются в плане."""
    await env.profile(user, kind="child", age_band="10-13")
    await env.flush()
    kids_a1 = [lid for lid in KIDS_CORE if LEVEL[lid] == "A1"]
    await level_check(env, user, "A0", passed=True)
    body = await env.trajectory(user, audience="kids")
    assert mandatory(body) == kids_a1 and body["next"]["reason_codes"][0] == "level_checked"
    assert "A1" in body["next"]["explanation"]["ru"]
    t = await tree(env, user, audience="kids")
    assert t["working_band"] == "A1"
    assert {lv["band"]: lv["level_check"]["available"] for lv in t["levels"]} == {"A0": True, "A1": False}
    # засчитан и последний детский уровень (старый клиент, прямой вызов): план не пуст, уровень — A1, не A2
    await level_check(env, user, "A1", passed=True)
    body = await env.trajectory(user, audience="kids")
    assert mandatory(body) == kids_a1
    assert "A2" not in body["next"]["explanation"]["ru"]
    t = await tree(env, user, audience="kids")
    assert t["working_band"] == "A1" and [lv["band"] for lv in t["levels"]] == ["A0", "A1"]
    assert statuses(t)[kids_a1[0]] == "next"
    # выбор уровня A2 (детских уроков A2 нет) — план с уроков A1, не пустой
    chosen = await put_level(env, user, "A2", audience="kids")
    assert mandatory(chosen) == kids_a1
    assert (await tree(env, user, audience="kids"))["working_band"] == "A1"


async def test_deletion_removes_working_level(env, user) -> None:
    await put_level(env, user, "A1")
    await lower(env, user, uuid.uuid4(), "A1")
    await env.publish("user.deletion.requested.v1", {
        "user_id": str(user), "request_id": str(uuid.uuid4()), "requested_at": "2026-11-18T09:00:00Z"},
        producer="identity-consent")
    await env.flush()
    for table in ("working_levels", "working_level_history", "level_lower_requests"):
        [(n,)] = await env.sql(f"SELECT count(*) FROM {table} WHERE user_id = :u", u=user)  # noqa: S608
        assert n == 0, table
    assert (await lower(env, user, uuid.uuid4(), "A1", expect=410))["code"] == "USER_DELETED"
