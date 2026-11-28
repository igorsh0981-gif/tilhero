"""Спринт 8 (INTERNAL_API спринта 8 §5, §6, §10): lessons добавил необязательные поля — `billable_minutes`,
`billing_hold_id` в lesson.session.completed.v1 и `billing {payer_user_id, hold_id, billable_minutes} | null` в
lesson.pair.completed.v1. gamification — терпимый читатель: XP, тилы, задания, значки и награды парного урока
начисляются так же, как без этих полей (тилы и XP не зависят от ИИ-минут и подписки); событие не уходит в DLQ, повтор —
без второго начисления (поток I, AGENT_BRIEF «терпимые читатели lesson.*»)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from conftest import Env

from tilhero_gamification.domain.social_rewards import pair_session_id


def lesson_payload(env: Env, user: uuid.UUID, kind: str, **extra: Any) -> dict[str, Any]:
    return {"session_id": str(uuid.uuid4()), "user_id": str(user), "kind": kind, "pair_id": "ru-en",
            "lesson_id": "l-01" if kind == "lesson" else None,
            "scenario_id": "sc-cafe" if kind == "scenario" else None, "asset_id": None, "status": "completed",
            "outcome": None, "minutes": 12, "local_date": env.today.isoformat(), "evaluation_id": None,
            "passed": True if kind == "lesson" else None, "practice_only": False, "finished_at": env.ts(), **extra}


def shape(ops: list[Any]) -> list[tuple[Any, ...]]:
    """Начисления занятия без заданий дня: набор заданий у каждого ученика свой (случайный выбор дня)."""
    return [(op.currency, op.amount, op.reason, op.status) for op in ops if op.reason != "quest"]


async def counters(env: Env, user: uuid.UUID) -> list[tuple[Any, ...]]:
    return [tuple(r) for r in await env.sql(
        "SELECT lessons_completed, readings_completed, together_count FROM learners WHERE user_id = :u", u=user)]


@pytest.mark.parametrize("kind", ["lesson", "scenario"])
@pytest.mark.parametrize("extra", [
    {"billable_minutes": 7, "billing_hold_id": str(uuid.uuid4())},
    {"billable_minutes": 0, "billing_hold_id": None},
    {"billable_minutes": None},
])
async def test_session_billing_fields_are_ignored(env: Env, kind: str, extra: dict[str, Any]) -> None:
    plain, billed = uuid.uuid4(), uuid.uuid4()
    await env.publish("lesson.session.completed.v1", lesson_payload(env, plain, kind), "lessons")
    ev = await env.publish("lesson.session.completed.v1", lesson_payload(env, billed, kind, **extra), "lessons")
    assert shape(await env.ops(billed)) == shape(await env.ops(plain)) != []
    assert await counters(env, billed) == await counters(env, plain)
    await env.bus.publish(ev)  # повтор доставки — без второго начисления
    await env.flush()
    assert shape(await env.ops(billed)) == shape(await env.ops(plain))
    assert env.bus.dlq == [] and env.bus.errors == []


async def pair_event(env: Env, room: uuid.UUID, a: uuid.UUID, b: uuid.UUID, billing: Any) -> Any:
    body: dict[str, Any] = {
        "room_id": str(room), "scenario_id": "sc-cafe", "pair_id": "ru-en", "status": "finished",
        "end_reason": "completed", "team_goal_reached": True,
        "participants": [{"user_id": str(u), "role": "AB"[i], "contributed": True, "turns": 6,
                          "speaking_seconds": 180, "minutes": 12} for i, u in enumerate((a, b))],
        "ended_at": env.ts()}
    if billing != "absent":
        body["billing"] = billing
    return await env.publish("lesson.pair.completed.v1", body, "lessons")


@pytest.mark.parametrize("billing", ["with_payer", None])
async def test_pair_billing_field_is_ignored(env: Env, billing: Any) -> None:
    a1, b1, a2, b2 = (uuid.uuid4() for _ in range(4))
    room1, room2 = uuid.uuid4(), uuid.uuid4()
    await pair_event(env, room1, a1, b1, "absent")
    value = {"payer_user_id": str(a2), "hold_id": str(uuid.uuid4()), "billable_minutes": 9} if billing else None
    ev = await pair_event(env, room2, a2, b2, value)
    for p, q in ((a1, a2), (b1, b2)):
        assert shape(await env.ops(q)) == shape(await env.ops(p)) != []
        for user, room in ((p, room1), (q, room2)):
            rewards = await env.get(user, "rewards", params={"source_session_id": str(pair_session_id(room, user))})
            assert [x["code"] for x in rewards["badges"]] == ["together_1"]
    # плательщик урока вдвоём (billing.payer_user_id) не получает ничего сверх партнёра
    assert shape(await env.ops(a2)) == shape(await env.ops(b2))
    await env.bus.publish(ev)  # повтор комнаты
    await env.flush()
    assert len([op for op in await env.ops(a2) if op.reason == "pair_lesson"]) == 1
    assert env.bus.dlq == [] and env.bus.errors == []
