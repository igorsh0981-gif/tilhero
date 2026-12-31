"""Итоги года ученика (Mini App «Итоги года», bff.ts YearReview): завершённые занятия года по видам, минуты, пары.

Год — по часам Ташкента (Asia/Tashkent, пояс пилота): [1 января 00:00; 1 января следующего года 00:00). Считаются только
завершённые сессии (`completed`) ученика из токена; проверка уровня не считается (минут у неё нет, это не занятие).
Минуты — `sessions.minutes` (⌈active_seconds / 60⌉ с потолком, machine.minutes_of) — те же, что в итогах занятия.
Удалённый ученик — 410 USER_DELETED. Тексты занятий не отдаются — только счётчики.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from tilhero_lessons.domain.sessions import Ctx
from tilhero_lessons.domain.users import ensure_not_deleted
from tilhero_lessons.models import Session

YEAR_TZ = ZoneInfo("Asia/Tashkent")
YEAR_MIN = 2026
COUNTED_KINDS = ("lesson", "scenario", "media", "review", "reading", "duel")


def bounds(year: int) -> tuple[datetime, datetime]:
    return datetime(year, 1, 1, tzinfo=YEAR_TZ), datetime(year + 1, 1, 1, tzinfo=YEAR_TZ)


async def summary(ctx: Ctx, year: int) -> dict[str, Any]:
    """LessonsYear: {year, lessons, scenarios, media, reviews, readings, duels, sessions, minutes,
    pairs: [{pair_id, sessions, minutes}] (больше занятий — выше), first_at, last_at}."""
    start, end = bounds(year)
    uid = ctx.learner.user_id
    async with ctx.rt.transaction() as db:
        await ensure_not_deleted(db, uid)
        rows = (await db.execute(
            select(Session.kind, Session.pair_id, func.count(), func.coalesce(func.sum(Session.minutes), 0),
                   func.min(Session.finished_at), func.max(Session.finished_at))
            .where(Session.user_id == uid, Session.status == "completed", Session.kind.in_(COUNTED_KINDS),
                   Session.finished_at >= start, Session.finished_at < end)
            .group_by(Session.kind, Session.pair_id)
        )).all()
    by_kind = dict.fromkeys(COUNTED_KINDS, 0)
    pairs: dict[str, dict[str, int]] = {}
    minutes = 0
    first: datetime | None = None
    last: datetime | None = None
    for kind, pair_id, n, mins, lo, hi in rows:
        by_kind[kind] += int(n)
        minutes += int(mins)
        p = pairs.setdefault(pair_id, {"sessions": 0, "minutes": 0})
        p["sessions"] += int(n)
        p["minutes"] += int(mins)
        first = lo if first is None or (lo is not None and lo < first) else first
        last = hi if last is None or (hi is not None and hi > last) else last
    ordered = sorted(pairs.items(), key=lambda kv: (-kv[1]["sessions"], -kv[1]["minutes"], kv[0]))
    return {
        "year": year,
        "lessons": by_kind["lesson"],
        "scenarios": by_kind["scenario"],
        "media": by_kind["media"],
        "reviews": by_kind["review"],
        "readings": by_kind["reading"],
        "duels": by_kind["duel"],
        "sessions": sum(by_kind.values()),
        "minutes": minutes,
        "pairs": [{"pair_id": k, **v} for k, v in ordered],
        "first_at": first.isoformat() if first else None,
        "last_at": last.isoformat() if last else None,
    }
