"""Спринт 9: «Проверить уровень» (INTERNAL_API §2.4, К9, AT-111) — 10 заданий уровня равномерно по урокам, без
подсказок, ИИ, assessment и минут; 80 %; одна попытка уровня в сутки; событие; статус для learning-plan; статистика
админки; сага."""

from __future__ import annotations

import re
import uuid
from collections import Counter
from datetime import timedelta
from typing import Any

from conftest import T0, Env
from micro_kit import solve, spoil

from tilhero_common.messaging import make_envelope


async def _start(env: Env, user: uuid.UUID, band: str, *, key: str | None = None, expect: int = 201,
                 **hk: Any) -> dict[str, Any]:
    r = await env.c.post("/internal/v1/level-checks", json={"band": band},
                         headers={**env.h(user, **hk), "Idempotency-Key": key or f"lc-{uuid.uuid4()}"})
    assert r.status_code == expect, r.text
    return dict(r.json())


async def _run(env: Env, user: uuid.UUID, sid: str, wrong: int) -> list[dict[str, Any]]:
    """Отвечает на все задания: первые `wrong` — неверно (последнее из них — «не знаю»)."""
    step = await env.current(user, sid)
    shown = [step]
    n = 0
    while step["type"] != "done":
        assert step["type"] == "item" and step["stage"] == "assessment"
        env.now += timedelta(seconds=40)
        if n < wrong - 1:
            b = spoil(env, step, None)
        elif n == wrong - 1:
            b = {"dont_know": True}
        else:
            b = solve(env, step, None)
        res = await env.answer(user, sid, step, b)
        assert res["feedback"] is None  # правильность — только в итогах
        n += 1
        step = res["next"]
        shown.append(step)
    return shown


async def _status(env: Env, user: uuid.UUID, band: str, issuer: str = "learning-plan") -> dict[str, Any]:
    r = await env.c.get("/internal/v1/level-checks/status", params={"band": band}, headers=env.h(user, issuer=issuer))
    assert r.status_code == 200, r.text
    return dict(r.json())


async def test_level_check_pass_rules_and_once_a_day(micro_env: Env, user: uuid.UUID) -> None:
    env = micro_env
    st = await _status(env, user, "A1")
    assert st == {"band": "A1", "available": True, "reason": None, "next_attempt_at": None,
                  "active_session_id": None, "last": None}
    s = await _start(env, user, "A1", key="lc-key-0001")
    sid = s["session_id"]
    assert s["kind"] == "level_check" and s["level_band"] == "A1" and s["format"] == "classic"
    assert s["ai_mode"] == "choices" and s["ai_degraded"] is False and s["title"]["ru"] == "Проверка уровня A1"
    replay = await env.c.post("/internal/v1/level-checks", json={"band": "A1"},
                              headers={**env.h(user), "Idempotency-Key": "lc-key-0001"})
    assert replay.status_code == 200 and replay.json()["session_id"] == sid
    # другая незавершённая сессия — 409 SESSION_ACTIVE (и для урока, и для второй проверки)
    r = await env.c.post("/internal/v1/lessons/l-01-greetings/sessions",
                         headers={**env.h(user), "Idempotency-Key": "k-lesson-001"})
    assert r.status_code == 409 and r.json()["code"] == "SESSION_ACTIVE"
    assert r.json()["details"]["kind"] == "level_check"
    assert (await _status(env, user, "A1"))["active_session_id"] == sid
    shown = await _run(env, user, sid, wrong=2)
    items = [x for x in shown if x["type"] == "item"]
    assert len(items) == 10
    assert all(x["graded_later"] and x["hint_available"] is False and x["item"]["practice"] is False for x in items)
    # равномерно по урокам A1 core (9 уроков для взрослых): у каждого 1–2 задания
    per_lesson = Counter(re.match(r"(l-\d+)-", x["item"]["item_id"]).group(1) for x in items)  # type: ignore[union-attr]
    assert len(per_lesson) == 9 and max(per_lesson.values()) == 2
    lessons = {k: env.catalog.payload("lesson", k) for k in env.catalog.data["lesson"]}
    by_id = {c["item_id"]: lid for lid, lesson in lessons.items() for c in lesson["control_items"]}
    assert all(lessons[by_id[x["item"]["item_id"]]]["level"] == "A1"
               and lessons[by_id[x["item"]["item_id"]]]["kind"] == "core" for x in items)
    r = await env.c.post(f"/internal/v1/sessions/{sid}/steps/{items[3]['step_id']}/hint", headers=env.h(user))
    assert r.status_code == 409  # не текущий / без подсказок
    env.now += timedelta(seconds=30)
    result = await env.finish(user, sid)
    assert result["band"] == "A1" and result["correct"] == 8 and result["total"] == 10 and result["passed"] is True
    assert len(result["mistakes"]) == 2 and result["mistakes"][1]["your_answer"] is None
    assert all(m["correct_answer"] and m["prompt_en"] is not None for m in result["mistakes"])
    assert result["next_attempt_at"] == "2026-11-20T07:00:00Z"  # 24 ч от старта
    assert await env.finish(user, sid) == result  # повтор — тот же итог
    summary = (await env.c.get(f"/internal/v1/sessions/{sid}/summary", headers=env.h(user))).json()
    assert summary == result
    [ev] = await env.events("lesson.level_check.completed.v1", user)
    assert ev.payload == {"user_id": str(user), "pair_id": "ru-en", "session_id": sid, "band": "A1", "correct": 8,
                          "total": 10, "passed": True, "finished_at": ev.payload["finished_at"]}
    # без ИИ, без assessment, без минут и событий занятия, не в истории
    assert env.ai.requests == [] and env.assessment.requests == []
    assert await env.events("lesson.session.started.v1", user) == []
    assert await env.events("lesson.session.completed.v1", user) == []
    view = (await env.c.get(f"/internal/v1/sessions/{sid}", headers=env.h(user))).json()
    assert view["status"] == "completed" and view["minutes"] == 0
    assert (await env.c.get("/internal/v1/sessions", headers=env.h(user))).json()["items"] == []
    # вторая попытка того же уровня в те же сутки — 409 с временем следующей; другой уровень — можно
    env.now = T0 + timedelta(hours=10)
    r = await env.c.post("/internal/v1/level-checks", json={"band": "A1"},
                         headers={**env.h(user), "Idempotency-Key": "lc-key-0002"})
    assert r.status_code == 409 and r.json()["code"] == "LEVEL_CHECK_TOO_SOON"
    assert r.json()["details"] == {"band": "A1", "next_attempt_at": "2026-11-20T07:00:00Z"}
    st = await _status(env, user, "A1")
    assert st["available"] is False and st["reason"] == "too_soon" and st["next_attempt_at"] == "2026-11-20T07:00:00Z"
    assert st["last"] == {"passed": True, "correct": 8, "total": 10, "finished_at": st["last"]["finished_at"]}
    assert (await _status(env, user, "A0", issuer="telegram-bff"))["available"] is True
    # через сутки — снова; 7 из 10 — не засчитано
    env.now = T0 + timedelta(hours=24, minutes=1)
    s2 = await _start(env, user, "A1")
    await _run(env, user, s2["session_id"], wrong=3)
    res2 = await env.finish(user, s2["session_id"])
    assert res2["correct"] == 7 and res2["passed"] is False and len(res2["mistakes"]) == 3
    events = await env.events("lesson.level_check.completed.v1", user)
    assert [e.payload["passed"] for e in events] == [True, False]
    # статистика админки
    r = await env.c.get("/admin/v1/level-checks/stats", headers=env.staff("qa.read"))
    assert r.status_code == 200, r.text
    assert r.json()["levels"] == [{"band": "A1", "attempts": 2, "finished": 2, "passed": 1, "avg_score_pct": 75.0}]
    assert (await env.c.get("/admin/v1/level-checks/stats", headers=env.staff("content.read"))).status_code == 403
    # сага: попытки обезличены, статистика осталась
    await env.bus.publish(make_envelope("user.deletion.requested.v1", {
        "user_id": str(user), "request_id": str(uuid.uuid4()), "requested_at": env.now.isoformat()},
        producer="identity-consent"))
    await env.flush()
    rows = await env.sql("SELECT user_id FROM level_check_attempts")
    assert len(rows) == 2 and all(r[0] is None for r in rows)
    assert (await env.c.get("/admin/v1/level-checks/stats", headers=env.staff("qa.read"))).json()["levels"][0][
        "attempts"] == 2


async def test_level_check_not_available_and_cancel(micro_env: Env, user: uuid.UUID) -> None:
    env = micro_env
    r = await env.c.post("/internal/v1/level-checks", json={"band": "B1"},
                         headers={**env.h(user), "Idempotency-Key": "lc-b1-0001"})
    assert r.status_code == 409 and r.json()["code"] == "LEVEL_CHECK_NOT_AVAILABLE"
    assert (await _status(env, user, "B1"))["reason"] == "not_available"
    kid = uuid.uuid4()
    env.child(kid)  # детям — только детские уроки: A2 детских нет
    r = await env.c.post("/internal/v1/level-checks", json={"band": "A2"},
                         headers={**env.h(kid), "Idempotency-Key": "lc-kid-0001"})
    assert r.status_code == 409 and r.json()["code"] == "LEVEL_CHECK_NOT_AVAILABLE"
    s = await _start(env, kid, "A0")  # A0 «Первые шаги» и l-01 — детские
    items = [x for x in await _run(env, kid, s["session_id"], wrong=0) if x["type"] == "item"]
    assert len(items) == 10
    lessons = {lid: env.catalog.payload("lesson", lid) for lid in env.catalog.data["lesson"]}
    by_id = {c["item_id"]: lesson for lesson in lessons.values() for c in lesson["control_items"]}
    assert all("kids" in by_id[x["item"]["item_id"]]["audience"] for x in items)
    assert (await env.finish(kid, s["session_id"]))["passed"] is True
    # отмена: попытка закрыта, но сутки считаются от старта
    s = await _start(env, user, "A2")
    await env.current(user, s["session_id"])
    assert (await env.post(user, s["session_id"], "cancel"))["status"] == "cancelled"
    r = await env.c.get(f"/internal/v1/sessions/{s['session_id']}/summary", headers=env.h(user))
    assert r.status_code == 409
    r = await env.c.post("/internal/v1/level-checks", json={"band": "A2"},
                         headers={**env.h(user), "Idempotency-Key": "lc-a2-0002"})
    assert r.status_code == 409 and r.json()["code"] == "LEVEL_CHECK_TOO_SOON"
    rows = await env.sql("SELECT status FROM level_check_attempts WHERE session_id = :s",
                         s=uuid.UUID(s["session_id"]))
    assert rows == [("cancelled",)]
    # finish до шага done — 409
    s3 = await _start(env, user, "A1")
    await env.finish(user, s3["session_id"], expect=409)
