"""Траектория уроков (Mini App «Мой план» → telegram-bff → learning-plan), INTERNAL_API §3, bff.ts Trajectory;
спринт 4 — ещё lessons (следующий урок в итогах урока). Спринт 9 (INTERNAL_API спринта 9 §3): рабочий уровень
(`PUT /level`, `POST /level/lower`) и «Все уроки» (`GET /course`) — только telegram-bff.

Ученик — только из внутреннего токена (`sub` = активный ученик `lrn`), никогда из запроса (IDOR).
"""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from tilhero_common.app import Runtime, get_runtime
from tilhero_common.errors import unprocessable
from tilhero_learning_plan.api.common import clock_of, current_user, settings_of, trajectory_user
from tilhero_learning_plan.domain import course_tree, levels, plans, trajectory
from tilhero_learning_plan.domain.snapshot import CourseSnapshot
from tilhero_learning_plan.schemas import (
    CourseTreeOut,
    PlanLevelIn,
    PlanLevelLowerIn,
    PlanLevelLowerOut,
    TrajectoryOut,
)

router = APIRouter(prefix="/internal/v1/plan", tags=["client"])

PAIR_PATTERN = r"^[a-z]{2,8}-[a-z]{2,8}$"
Audience = Literal["kids", "teens", "adults"]
_PAIR_DOC = "языковая пара; по умолчанию — активная пара плана (спринт 10; плана нет — ru-en)"
_AUDIENCE_DOC = ("сегмент активного ученика (как `audience=` у catalog): BFF знает возраст из профиля; без параметра — "
                 "проекция профиля identity-consent; детский сегмент не понижается")
_TRAJECTORY_ERRORS: dict[int | str, dict[str, str]] = {
    409: {"description": "PAIR_NOT_AVAILABLE {pair_id} — пара не опубликована"},
    410: {"description": "USER_DELETED"},
    503: {"description": "CATALOG_UNAVAILABLE — catalog недоступен и снимка курса в кеше нет"},
}


async def _pair(rt: Runtime, request: Request, user_id: uuid.UUID, pair_id: str | None) -> str:
    """Спринт 10 (К5, INTERNAL_API §3): пара не передана — активная пара плана (`plan.course_pair`), не DEFAULT_PAIR."""
    if pair_id:
        return pair_id
    async with rt.transaction() as session:
        return await plans.active_pair(session, user_id, settings_of(request).default_pair)


@router.get(
    "/trajectory",
    response_model=TrajectoryOut,
    responses={
        409: {"description": "PAIR_NOT_AVAILABLE {pair_id} — пара не опубликована"},
        410: {"description": "USER_DELETED"},
        503: {"description": "CATALOG_UNAVAILABLE — catalog недоступен и снимка курса в кеше нет"},
    },
)
async def get_trajectory(
    request: Request,
    pair_id: str | None = Query(default=None, max_length=17, pattern=PAIR_PATTERN,
                                description=_PAIR_DOC),
    audience: Literal["kids", "teens", "adults"] | None = Query(
        default=None,
        description="сегмент активного ученика (как `audience=` у catalog): BFF знает возраст из профиля; "
                    "без параметра — проекция профиля identity-consent; детский сегмент не понижается",
    ),
    user_id: uuid.UUID = Depends(trajectory_user),
    rt: Runtime = Depends(get_runtime),
) -> TrajectoryOut:
    """→ Trajectory. Входы изменились (диагностика, освоенные навыки, цель/темы плана, сегмент, опубликованный
    курс, пройденные уроки) — новая ревизия + `learning.trajectory.updated.v1`; иначе — последняя ревизия."""
    body = await trajectory.get_trajectory(
        rt, user_id=user_id, pair_id=await _pair(rt, request, user_id, pair_id), audience_hint=audience,
        now=clock_of(request)(),
    )
    return TrajectoryOut.model_validate(body)


# ---------------------------------------------------------------- спринт 9: рабочий уровень и «Все уроки»


@router.put("/level", response_model=TrajectoryOut, responses={
    **_TRAJECTORY_ERRORS,
    422: {"description": "LEVEL_NOT_IN_COURSE {band, level_start, level_end} | VALIDATION_ERROR"}})
async def put_level(
    request: Request,
    body: PlanLevelIn,
    pair_id: str | None = Query(default=None, max_length=17, pattern=PAIR_PATTERN, description=_PAIR_DOC),
    audience: Audience | None = Query(default=None, description=_AUDIENCE_DOC),
    user_id: uuid.UUID = Depends(current_user),
    rt: Runtime = Depends(get_runtime),
) -> TrajectoryOut:
    """Рабочий уровень выбран учеником («Все уроки» → «Мой уровень») → Trajectory: новая ревизия (план с уроков этого
    уровня, ниже — «можно пропустить», объяснение — working_level_learner) + `learning.trajectory.updated.v1`; тот же
    уровень, уже выбранный учеником, — та же ревизия."""
    now = clock_of(request)()

    async def choose(session: AsyncSession, snapshot: CourseSnapshot) -> None:
        start, end = levels.rank(snapshot.level_start), levels.rank(snapshot.level_end)
        if not start <= levels.rank(body.band) <= end:
            raise unprocessable("LEVEL_NOT_IN_COURSE", "В курсе нет такого уровня",
                                {"band": body.band, "level_start": snapshot.level_start,
                                 "level_end": snapshot.level_end})
        await levels.set_by_learner(session, user_id=user_id, pair_id=pid, band=body.band, at=now)

    pid = await _pair(rt, request, user_id, pair_id)
    result = await trajectory.get_trajectory(rt, user_id=user_id, pair_id=pid, audience_hint=audience, now=now,
                                             before=choose)
    return TrajectoryOut.model_validate(result)


@router.post("/level/lower", response_model=PlanLevelLowerOut, responses={410: {"description": "USER_DELETED"}})
async def lower_level(
    request: Request,
    body: PlanLevelLowerIn,
    pair_id: str | None = Query(default=None, max_length=17, pattern=PAIR_PATTERN, description=_PAIR_DOC),
    user_id: uuid.UUID = Depends(current_user),
    rt: Runtime = Depends(get_runtime),
) -> PlanLevelLowerOut:
    """«Слишком сложно» (telegram-bff после lessons too-hard): рабочий уровень — ступень ниже уровня урока, не ниже A0
    и не выше текущего; урок A0 уровень не меняет. Идемпотентно по session_id (повтор — тот же ответ). Траектория
    пересчитывается при следующем чтении (BFF читает её для предложенного урока)."""
    pid = await _pair(rt, request, user_id, pair_id)
    async with rt.transaction() as session:
        result = await levels.lower(session, user_id=user_id, pair_id=pid, session_id=body.session_id,
                                    lesson_level=body.lesson_level, at=clock_of(request)())
    return PlanLevelLowerOut.model_validate(result)


@router.get("/course", response_model=CourseTreeOut, responses=_TRAJECTORY_ERRORS)
async def get_course(
    request: Request,
    pair_id: str | None = Query(default=None, max_length=17, pattern=PAIR_PATTERN, description=_PAIR_DOC),
    audience: Audience | None = Query(default=None, description=_AUDIENCE_DOC),
    user_id: uuid.UUID = Depends(current_user),
    rt: Runtime = Depends(get_runtime),
) -> CourseTreeOut:
    """«Все уроки» → CourseTree: уровни → модули → уроки своей аудитории со статусами (по текущей траектории) и
    «Проверить уровень» по каждому уровню (lessons; недоступен — available true, срока нет)."""
    tree = await course_tree.course_tree(rt, user_id=user_id, pair_id=await _pair(rt, request, user_id, pair_id),
                                         audience_hint=audience, now=clock_of(request)())
    return CourseTreeOut.model_validate(tree)
