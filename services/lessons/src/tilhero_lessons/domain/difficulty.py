"""«Слишком сложно» и «Как вам урок?» (спринт 9, INTERNAL_API §2.3, К7, AT-107, AT-108).

- `POST /internal/v1/sessions/{id}/too-hard {reason}` — незавершённый урок ученика (kind lesson): лёгкий режим до
  конца сессии (state.adapt.forced), ролевая игра — только варианты (state.choices_only), отзыв (too_hard, hard,
  причина) и событие `lesson.difficulty_reported.v1 {source: too_hard}`. Идемпотентно по сессии: повтор — тот же ответ
  без нового отзыва и события (в том числе после завершения урока). Понижение рабочего уровня делает telegram-bff через
  learning-plan (level/lower) — lessons отдаёт suggested_band (ступень ниже уровня урока, A0 → A0).
- `POST /internal/v1/sessions/{id}/difficulty {rating}` — завершённый урок; один раз: тот же rating — тот же ответ,
  другой — 409 DIFFICULTY_ALREADY_SET {rating}; событие с `source: summary`.
- Админка: счётчики урока за период (`difficulty_reports`).
- Спринт 10 (ревью бэкенда 🟢6): пара сессии — `pair_id` в обоих ответах, если она не пара по умолчанию (ru-en; нет
  поля — ru-en, английский ответ прежний): telegram-bff понижает рабочий уровень пары урока, а не активной пары.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from tilhero_common.errors import conflict
from tilhero_common.messaging import emit
from tilhero_lessons.domain import flow, machine
from tilhero_lessons.domain.common import PRODUCER, iso, session_state
from tilhero_lessons.domain.sessions import Ctx, housekeep, own
from tilhero_lessons.models import DifficultyReport, Session

EVENT = "lesson.difficulty_reported.v1"
BANDS = ("A0", "A1", "A2", "B1", "B2")
REASONS = ("words", "grammar", "speed", "other")


def lower(band: str) -> str:
    """Ступень ниже (не ниже A0)."""
    i = BANDS.index(band) if band in BANDS else 0
    return BANDS[max(0, i - 1)]


def _level(s: Session) -> str:
    return s.level if s.level in BANDS else "A0"


def _with_pair(ctx: Ctx, s: Session, body: dict[str, Any]) -> dict[str, Any]:
    """Спринт 10: пара сессии — только у пары не по умолчанию (английский ответ — без нового поля)."""
    return body if s.pair_id == ctx.settings.default_pair_id else {**body, "pair_id": s.pair_id}


async def _report(db: AsyncSession, s: Session, *, source: str, rating: str, reason: str | None,
                  now: datetime) -> None:
    db.add(DifficultyReport(session_id=s.session_id, source=source, user_id=s.user_id, pair_id=s.pair_id,
                            lesson_id=str(s.lesson_id), lesson_level=_level(s), rating=rating, reason=reason,
                            created_at=now))
    await emit(db, EVENT, {"user_id": str(s.user_id), "pair_id": s.pair_id, "session_id": str(s.session_id),
                           "lesson_id": str(s.lesson_id), "lesson_level": _level(s), "source": source,
                           "rating": rating, "at": iso(now)}, producer=PRODUCER)


async def too_hard(ctx: Ctx, session_id: uuid.UUID, reason: str | None) -> dict[str, Any]:
    """LessonTooHard (bff.ts): лёгкий режим до конца сессии, ролевая игра — только варианты."""
    await housekeep(ctx)
    async with ctx.rt.transaction() as db:
        s = await own(db, ctx.learner, session_id, lock=True)
        if s.kind != "lesson":
            raise session_state(s.status, kind=s.kind)
        level = _level(s)
        if await db.get(DifficultyReport, (s.session_id, "too_hard")) is None:
            if s.status in machine.TERMINAL:
                raise session_state(s.status, kind=s.kind)
            a = flow.adapt(s)
            since = a["easy_since"] if a["easy"] and a["easy_since"] else (f"s{s.step_index}" if s.step_index
                                                                           else None)
            flow.put_adapt(s, {**a, "easy": True, "forced": True, "easy_since": since})
            flow.put(s, choices_only=True)
            await _report(db, s, source="too_hard", rating="hard", reason=reason, now=ctx.now)
    return _with_pair(ctx, s, {"lesson_level": level, "easy_mode": True, "suggested_band": lower(level)})


def already_set(rating: str) -> Any:
    return conflict("DIFFICULTY_ALREADY_SET", "Оценка урока уже сохранена", {"rating": rating})


async def rate(ctx: Ctx, session_id: uuid.UUID, rating: str) -> dict[str, Any]:
    """LessonDifficulty: «Как вам урок?» — только завершённый урок, один раз."""
    async with ctx.rt.transaction() as db:
        s = await own(db, ctx.learner, session_id, lock=True)
        if s.kind != "lesson" or s.status != "completed":
            raise session_state(s.status, kind=s.kind)
        existing = await db.get(DifficultyReport, (s.session_id, "summary"))
        if existing is not None and existing.rating != rating:
            raise already_set(existing.rating)
        if existing is None:
            await _report(db, s, source="summary", rating=rating, reason=None, now=ctx.now)
        return _with_pair(ctx, s, {"session_id": str(s.session_id), "rating": rating, "lesson_level": _level(s),
                                   "suggested_band": lower(_level(s))})


async def stats(db: AsyncSession, lesson_id: str, *, since: datetime, until: datetime) -> dict[str, Any]:
    """LessonDifficultyStats (admin.ts) за [since, until] (границы включительно)."""
    rows = (await db.execute(
        select(DifficultyReport.source, DifficultyReport.rating, DifficultyReport.reason, func.count())
        .where(DifficultyReport.lesson_id == lesson_id, DifficultyReport.created_at >= since,
               DifficultyReport.created_at <= until)
        .group_by(DifficultyReport.source, DifficultyReport.rating, DifficultyReport.reason))).all()
    out: dict[str, Any] = {"lesson_id": lesson_id, "from": iso(since), "to": iso(until), "too_hard": 0, "hard": 0,
                           "ok": 0, "easy": 0, "by_reason": {**dict.fromkeys(REASONS, 0), "none": 0}}
    for source, rating, reason, n in rows:
        if source == "too_hard":
            out["too_hard"] += int(n)
            out["by_reason"][reason if reason in REASONS else "none"] += int(n)
        elif rating in ("hard", "ok", "easy"):
            out[rating] += int(n)
    return out


async def of_session(db: AsyncSession, session_id: uuid.UUID) -> dict[str, DifficultyReport]:
    rows = (await db.execute(select(DifficultyReport).where(DifficultyReport.session_id == session_id))
            ).scalars().all()
    return {r.source: r for r in rows}
