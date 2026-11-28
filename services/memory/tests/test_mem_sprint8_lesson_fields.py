"""Спринт 8 (INTERNAL_API спринта 8 §5, §10): lessons добавил в lesson.session.completed.v1 необязательные поля
`billable_minutes` и `billing_hold_id`. memory — терпимый читатель: день активности (правило «нет активности 14 дней»
для проверок удержания) отмечается так же, как без них; событие не уходит в DLQ (поток I, AGENT_BRIEF «терпимые
читатели lesson.*»)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from tilhero_common.testing import assert_event_conforms

COMPLETED = "lesson.session.completed.v1"


def payload(user: uuid.UUID, **extra: Any) -> dict[str, Any]:
    return {"session_id": str(uuid.uuid4()), "user_id": str(user), "kind": "lesson", "pair_id": "ru-en",
            "lesson_id": "l-01-greetings", "status": "completed", "minutes": 20, "practice_only": False,
            "local_date": "2026-11-26", "finished_at": "2026-11-26T10:00:00Z", **extra}


async def days(env, user: uuid.UUID) -> list[tuple[Any, ...]]:
    return [tuple(r) for r in await env.sql(
        "SELECT local_date::text, source FROM activity_days WHERE user_id = :u ORDER BY local_date", u=user)]


@pytest.mark.parametrize("extra", [
    {"billable_minutes": 3, "billing_hold_id": str(uuid.uuid4())},
    {"billable_minutes": 0, "billing_hold_id": None},
    {"billing_hold_id": None},
])
async def test_billing_fields_are_ignored(env, extra: dict[str, Any]) -> None:
    plain, billed = uuid.uuid4(), uuid.uuid4()
    await env.publish(COMPLETED, payload(plain), "lessons")
    ev = await env.publish(COMPLETED, payload(billed, **extra), "lessons")
    assert_event_conforms(ev)  # поля — по схеме контракта
    assert await days(env, billed) == await days(env, plain) == [("2026-11-26", "lesson")]
    await env.bus.publish(ev)  # повтор доставки
    await env.flush()
    assert await days(env, billed) == [("2026-11-26", "lesson")]
    assert env.bus.dlq == []


async def test_billing_fields_on_not_completed_and_foreign_producer(env, user) -> None:
    await env.publish(COMPLETED, payload(user, status="cancelled", billable_minutes=1,
                                         billing_hold_id=str(uuid.uuid4())), "lessons")
    await env.publish(COMPLETED, payload(user, billable_minutes=2, billing_hold_id=str(uuid.uuid4())), "billing")
    assert await days(env, user) == []
    assert env.bus.dlq == []
