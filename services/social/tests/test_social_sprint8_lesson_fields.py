"""Спринт 8 (INTERNAL_API спринта 8 §5, §10): lessons добавил в lesson.session.completed.v1 необязательные поля
`billable_minutes` и `billing_hold_id`. social — терпимый читатель: зачёт урока для реферала (уроки, дни, минуты),
проекция активности и квалификация идут так же, как без них; событие не уходит в DLQ (поток I, AGENT_BRIEF «терпимые
читатели lesson.*»)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

T0 = datetime.fromisoformat("2026-11-16T08:00:00+00:00")
BILLING = [{"billable_minutes": 4, "billing_hold_id": str(uuid.uuid4())},
           {"billable_minutes": 0, "billing_hold_id": None},
           {"billable_minutes": None}]


def _iso(ts: datetime) -> str:
    return ts.isoformat().replace("+00:00", "Z")


async def _referral(env) -> tuple[uuid.UUID, str]:
    inviter, invitee = env.identity.add("Пригласивший"), env.identity.add("Новичок")
    iid, token = await env.invite(inviter, "referral")
    await env.open(invitee, token)
    r = await env.accept(invitee, iid)
    assert r.status_code == 200, r.text
    [(rid,)] = await env.sql("SELECT referral_id FROM referrals WHERE invitee_user_id = :u", u=invitee)
    await env.publish("diagnostics.completed.v1", {
        "user_id": str(invitee), "pair_id": "ru-en", "result_id": str(uuid.uuid4()), "revision": 1, "test_id": "dx",
        "test_version": 1, "areas": {}, "completed_at": _iso(T0 + timedelta(hours=1))}, "diagnostics")
    return invitee, str(rid)


async def _lesson(env, user: uuid.UUID, at: datetime, lesson_id: str, extra: dict[str, Any]) -> None:
    await env.publish("lesson.session.completed.v1", {
        "session_id": str(uuid.uuid4()), "user_id": str(user), "kind": "lesson", "pair_id": "ru-en",
        "lesson_id": lesson_id, "status": "completed", "minutes": 10, "practice_only": False,
        "finished_at": _iso(at), "local_date": None, **extra}, "lessons")


async def _state(env, user: uuid.UUID, rid: str) -> tuple[Any, ...]:
    [(status, code)] = await env.sql("SELECT status, reject_code FROM referrals WHERE referral_id = :r",
                                     r=uuid.UUID(rid))
    lessons = sorted((r[0], r[1]) for r in await env.sql(
        "SELECT lesson_key, minutes FROM referral_lessons WHERE referral_id = :r", r=uuid.UUID(rid)))
    [(first,)] = await env.sql("SELECT first_lesson_at FROM learner_activity WHERE user_id = :u", u=user)
    return status, code, lessons, first


async def test_billing_fields_do_not_change_referral_progress(env) -> None:
    plain, rid_plain = await _referral(env)  # приглашение принято в T0
    billed, rid_billed = await _referral(env)
    env.now = T0 + timedelta(days=3)
    plan = [(T0 + timedelta(hours=2), "L1"), (T0 + timedelta(hours=3), "L2"), (T0 + timedelta(days=1), "L3")]
    for i, (at, lesson) in enumerate(plan):
        await _lesson(env, plain, at, lesson, {})
        await _lesson(env, billed, at, lesson, BILLING[i])  # схема события проверяется при публикации
    sp, sb = await _state(env, plain, rid_plain), await _state(env, billed, rid_billed)
    assert sp == sb
    assert sb[0] == "qualified" and [m for _, m in sb[2]] == [10, 10, 10]  # минуты — из minutes, не billable
    q = {e.payload["invitee_user_id"] for e in await env.events("social.referral.qualified.v1")}
    assert q == {str(plain), str(billed)}
    assert env.bus.dlq == []
