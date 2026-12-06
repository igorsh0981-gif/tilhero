"""Старт и статус «Проверить уровень» (спринт 9, INTERNAL_API §2.4): сессия kind level_check, подбор заданий и
попытки — domain/levels.py, шаги — общие маршруты сессий (flow), итог — sessions.finish → levels.complete.
Спринт 10: задания — из курса пары (zh-core для ru-zh), у китайского последняя полоса пары — LEVEL_CHECK_NOT_AVAILABLE
(status — reason not_available). Спринт 11: так же у любой не-английской пары (uz-core — на B1 проверки нет); сессия —
с языком и локалями контента пары (plan.lang, plan.locales)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from tilhero_lessons.catalog import catalog_unavailable
from tilhero_lessons.domain import levels, machine
from tilhero_lessons.domain.common import (
    IdempotencyReused,
    iso,
    lock_user,
    pair_not_available,
    session_active,
)
from tilhero_lessons.domain.content import ref
from tilhero_lessons.domain.sessions import (
    Ctx,
    _audience,
    _course,
    _lang,
    _new_session,
    _pair_lang,
    _replay,
    _request_hash,
    housekeep,
)
from tilhero_lessons.domain.users import ensure_not_deleted
from tilhero_lessons.models import LevelCheckAttempt, Session


async def _pool(ctx: Ctx, band: str, pair_id: str, audience: str) -> list[dict[str, Any]]:
    available_pair, course = await _course(ctx, pair_id)
    if not available_pair:
        raise pair_not_available(pair_id)
    snapshot = await ctx.catalog.snapshot(course)
    if snapshot is None:
        raise catalog_unavailable()
    if await _lang(ctx, pair_id) != "en" and not levels.checkable(snapshot, band, audience):
        return []  # последняя полоса пары: выше уровней нет — проверка не предлагается (как в спринте 9)
    return await levels.pool(ctx.catalog, snapshot, band, audience)


async def start(ctx: Ctx, band: str, pair_id: str, hint: str | None, locale: str, key: str) -> tuple[Session, bool]:
    """POST /internal/v1/level-checks → (сессия, повтор). Повтор Idempotency-Key — та же сессия; другая незавершённая
    — 409 SESSION_ACTIVE; попытка этого уровня < 24 ч назад — 409 LEVEL_CHECK_TOO_SOON; < 6 заданий — 409
    LEVEL_CHECK_NOT_AVAILABLE."""
    rhash = _request_hash("level_check", band, pair_id)
    existing = await _replay(ctx, key, rhash)
    if existing is not None:
        return existing, True
    await housekeep(ctx)
    async with ctx.rt.transaction() as db:  # дешёвая предпроверка до похода в catalog (под блокировкой — ещё раз)
        await ensure_not_deleted(db, ctx.learner.user_id)
        await _check_free(db, ctx, band, pair_id)
    audience = await _audience(ctx, hint)
    seed = ctx.seed_factory()
    chosen = levels.pick(seed, await _pool(ctx, band, pair_id, audience))
    if len(chosen) < levels.MIN_ITEMS:
        raise levels.not_available(band, len(chosen))
    refs: dict[tuple[str, int], dict[str, Any]] = {}
    for c in chosen:
        refs[(c["lesson_id"], int(c["version"]))] = ref(c["lesson_id"], int(c["version"]))
    units = [{"t": "check_item", "key": c["lesson_id"], "version": int(c["version"]), "item_id": c["item_id"]}
             for c in chosen]
    _, course = await _course(ctx, pair_id)
    pl = await _pair_lang(ctx, pair_id)
    s = _new_session(ctx, kind="level_check", pair_id=pair_id, course_id=course or None, audience=audience,
                     locale=locale, title=levels.title(band), level=band,
                     duration=ctx.settings.practice_duration_min, cv={"level_check": list(refs.values())},
                     plan=[{"type": "assessment", "units": units}, {"type": "summary", "units": [{"t": "done"}]}],
                     seed=seed, ai_mode="choices", lang=pl.lang, locales=pl.locales)
    async with ctx.rt.transaction() as db:
        await lock_user(db, ctx.learner.user_id)
        await ensure_not_deleted(db, ctx.learner.user_id)
        same = (await db.execute(select(Session).where(
            Session.user_id == ctx.learner.user_id, Session.idempotency_key == key))).scalar_one_or_none()
        if same is not None:
            if same.request_hash != rhash:
                raise IdempotencyReused
            return same, True
        await _check_free(db, ctx, band, pair_id)
        s.idempotency_key, s.request_hash = key, rhash
        db.add(s)
        await db.flush()
        await machine.record_created(db, s, ctx.now)
        levels.record_attempt(db, s, band, len(units))
    return s, False


async def _check_free(db: Any, ctx: Ctx, band: str, pair_id: str) -> None:
    active = (await db.execute(select(Session).where(
        Session.user_id == ctx.learner.user_id, Session.status.in_(machine.ACTIVE),
        Session.kind != "duel"))).scalar_one_or_none()
    if active is not None:
        raise session_active(active.session_id, active.kind, active.title)
    until = levels.blocked_until(await levels.last_attempt(db, ctx.learner.user_id, pair_id, band), ctx.now)
    if until is not None:
        raise levels.too_soon(band, until)


async def status(ctx: Ctx, band: str, pair_id: str, hint: str | None) -> dict[str, Any]:
    """LevelCheckStatus: можно ли начать сейчас, когда следующая попытка, незавершённая проверка, последний итог."""
    async with ctx.rt.transaction() as db:
        await ensure_not_deleted(db, ctx.learner.user_id)
        last = await levels.last_attempt(db, ctx.learner.user_id, pair_id, band)
        active = (await db.execute(select(Session.session_id).where(
            Session.user_id == ctx.learner.user_id, Session.kind == "level_check", Session.level == band,
            Session.pair_id == pair_id, Session.status.in_(machine.ACTIVE)))).scalar_one_or_none()
        done = (await db.execute(select(LevelCheckAttempt).where(
            LevelCheckAttempt.user_id == ctx.learner.user_id, LevelCheckAttempt.pair_id == pair_id,
            LevelCheckAttempt.band == band, LevelCheckAttempt.status == "completed")
            .order_by(LevelCheckAttempt.started_at.desc()).limit(1))).scalar_one_or_none()
    until = levels.blocked_until(last, ctx.now)
    reason: str | None = "too_soon" if until is not None else None
    if reason is None:
        audience = await _audience(ctx, hint)
        if len(levels.pick("status", await _pool(ctx, band, pair_id, audience))) < levels.MIN_ITEMS:
            reason = "not_available"
    return {"band": band, "available": reason is None, "reason": reason, "next_attempt_at": iso(until),
            "active_session_id": str(active) if active else None,
            "last": {"passed": bool(done.passed), "correct": int(done.correct or 0), "total": int(done.total),
                     "finished_at": iso(done.finished_at)} if done is not None and done.finished_at else None}
