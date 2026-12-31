"""«Итоги года» (bff.ts YearReview, GET /internal/v1/year/{year}): завершённые занятия года по видам, минуты, пары.
Год — по часам Ташкента; незавершённые и чужие сессии не считаются; будущий год — 404; удалённый ученик — 410."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from conftest import Env
from sqlalchemy import update

from tilhero_lessons.models import DeletedUser, Session


async def _year(env: Env, user: uuid.UUID, year: int, expect: int = 200) -> dict:
    r = await env.c.get(f"/internal/v1/year/{year}", headers=env.h(user))
    assert r.status_code == expect, r.text
    return dict(r.json())


async def test_year_counts_completed_sessions_minutes_and_pairs(env: Env) -> None:
    me, other = uuid.uuid4(), uuid.uuid4()
    empty = await _year(env, me, 2026)
    assert empty == {"year": 2026, "lessons": 0, "scenarios": 0, "media": 0, "reviews": 0, "readings": 0, "duels": 0,
                     "sessions": 0, "minutes": 0, "pairs": [], "first_at": None, "last_at": None}
    s1, f1 = await env.complete_lesson(me)
    env.now += timedelta(hours=2)
    s2, _ = await env.complete_lesson(me)
    await env.complete_lesson(other)
    unfinished = await env.lesson(me)  # начат, не завершён — не считается
    assert unfinished["status"] in ("ready", "in_progress")
    y = await _year(env, me, 2026)
    assert y["lessons"] == 2 and y["sessions"] == 2
    assert y["minutes"] >= 2 and y["minutes"] == sum(p["minutes"] for p in y["pairs"])
    assert y["pairs"] == [{"pair_id": "ru-en", "sessions": 2, "minutes": y["minutes"]}]
    assert y["first_at"] is not None and y["last_at"] is not None and y["first_at"] <= y["last_at"]
    # граница года — по Ташкенту: 31.12.2025 19:30 UTC = 1 января 2026 00:30 в Ташкенте — это 2026;
    # 31.12.2026 19:30 UTC = 1 января 2027 00:30 — уже 2027 (будущий год для часов теста)
    async with env.runtime.transaction() as db:
        await db.execute(update(Session).where(Session.session_id == uuid.UUID(str(s1["session_id"])))
                         .values(finished_at=datetime(2025, 12, 31, 19, 30, tzinfo=UTC)))
        await db.execute(update(Session).where(Session.session_id == uuid.UUID(str(s2["session_id"])))
                         .values(finished_at=datetime(2025, 12, 31, 18, 30, tzinfo=UTC)))
    y = await _year(env, me, 2026)
    assert y["lessons"] == 1, "18:30 UTC 31.12.2025 = 23:30 в Ташкенте — это ещё 2025"
    assert f1  # итоги первого урока были получены


async def test_year_bounds_future_and_deleted(env: Env) -> None:
    me = uuid.uuid4()
    await _year(env, me, 2025, expect=422)  # раньше запуска продукта
    r = await _year(env, me, env.now.year + 1, expect=404)
    assert r["code"] == "YEAR_NOT_AVAILABLE"
    async with env.runtime.transaction() as db:
        db.add(DeletedUser(user_id=me, request_id=uuid.uuid4(), deleted_at=env.now))
    assert (await _year(env, me, 2026, expect=410))["code"] == "USER_DELETED"
