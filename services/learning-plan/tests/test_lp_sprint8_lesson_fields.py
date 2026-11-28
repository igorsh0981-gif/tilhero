"""Спринт 8 (INTERNAL_API спринта 8 §5, §10): lessons добавил в lesson.session.completed.v1 необязательные поля
`billable_minutes` и `billing_hold_id` (ИИ-минуты к списанию и удержание billing). learning-plan — терпимый читатель:
занятие дня, пройденный урок и минуты считаются по `minutes`, как в спринте 7; новые поля ни на что не влияют, событие
не уходит в DLQ, повтор доставки — одно занятие (поток I, AGENT_BRIEF «терпимые читатели lesson.*»)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest

COMPLETED = "lesson.session.completed.v1"
ACTIVITY = "learning.activity.recorded.v1"
MON_MORNING = datetime(2026, 11, 16, 3, 0, tzinfo=UTC)  # пн 08:00 Ташкент
BILLING_FIELDS: list[dict[str, Any]] = [
    {"billable_minutes": 3, "billing_hold_id": str(uuid.uuid4())},  # урок с ИИ под подпиской
    {"billable_minutes": 0, "billing_hold_id": None},  # «варианты» без подписки / BILLING_ENFORCED=false
    {"billable_minutes": None},  # только одно из полей
]


def payload(user: uuid.UUID, sid: uuid.UUID, **extra: Any) -> dict[str, Any]:
    return {"session_id": str(sid), "user_id": str(user), "kind": "lesson", "pair_id": "ru-en",
            "lesson_id": "l-greet", "scenario_id": None, "asset_id": None, "status": "completed",
            "outcome": "success", "minutes": 18, "local_date": "2026-11-16", "evaluation_id": str(uuid.uuid4()),
            "passed": True, "practice_only": False, "finished_at": "2026-11-16T10:00:00Z", **extra}


async def outcome(env, user: uuid.UUID) -> tuple[Any, ...]:
    acts = [tuple(r) for r in await env.sql(
        "SELECT kind, minutes, local_date::text FROM activities WHERE user_id = :u ORDER BY recorded_at", u=user)]
    done = [tuple(r) for r in await env.sql(
        "SELECT lesson_id, passed FROM completed_lessons WHERE user_id = :u ORDER BY lesson_id", u=user)]
    events = [{k: v for k, v in e.payload.items() if k not in ("user_id", "activity_id")}
              for e in await env.events(ACTIVITY, user)]
    return acts, done, events


@pytest.mark.parametrize("extra", BILLING_FIELDS)
async def test_billing_fields_are_ignored(env, extra: dict[str, Any]) -> None:
    plain, billed = uuid.uuid4(), uuid.uuid4()
    for u in (plain, billed):
        await env.onboard(u, at=MON_MORNING)
    await env.publish(COMPLETED, payload(plain, uuid.uuid4()), producer="lessons")
    ev = await env.publish(COMPLETED, payload(billed, uuid.uuid4(), **extra), producer="lessons")  # схема проверена
    assert await outcome(env, billed) == await outcome(env, plain)
    acts, done, _ = await outcome(env, billed)
    assert acts == [("lesson", 18, "2026-11-16")] and done == [("l-greet", True)]  # минуты — из minutes
    # повтор доставки того же события — inbox, без второго занятия
    spec = next(s for s in env.bus.specs if s.durable == "learning-plan.lessons")
    await spec.handler(ev)
    assert len((await outcome(env, billed))[0]) == 1
    env.now = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
    today = (await env.c.get("/internal/v1/me/plan/today", headers=env.h(billed))).json()
    assert today["done_today"] is True and today["minutes_today"] == 18
    assert env.bus.dlq == []


async def test_billing_fields_null_on_other_kinds(env, user) -> None:
    """Пэйвол касается только lesson | scenario; в прочих kind поля приходят null — тоже без влияния."""
    await env.onboard(user, at=MON_MORNING)
    for kind in ("scenario", "media", "duel", "pair"):
        body = payload(user, uuid.uuid4(), billable_minutes=None, billing_hold_id=None) | {
            "kind": kind, "lesson_id": None, "passed": None, "evaluation_id": None,
            "scenario_id": "sc-cafe" if kind == "scenario" else None,
            "asset_id": "m-coffee" if kind == "media" else None}
        if kind == "duel":
            body |= {"duel_id": str(uuid.uuid4()), "score": {"correct": 3, "total": 5}, "practice_only": True}
        if kind == "pair":
            body |= {"room_id": str(uuid.uuid4())}
        await env.publish(COMPLETED, body, producer="lessons")
    assert len(await env.sql("SELECT 1 FROM activities WHERE user_id = :u", u=user)) == 4
    assert await env.sql("SELECT 1 FROM completed_lessons WHERE user_id = :u", u=user) == []
    assert env.bus.dlq == []
