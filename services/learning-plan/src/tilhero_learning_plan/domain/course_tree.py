"""«Все уроки» — дерево курса ученика со статусами (спринт 9, К12, INTERNAL_API §3.2, bff.ts CourseTree).

Дерево строится из того же снимка курса и той же траектории, что и «Мой план» (чтение траектории может создать её
новую ревизию — правила те же): уровни (по возрастанию, только с уроками аудитории ученика) → модули (порядок курса,
только с уроками этого уровня) → уроки (порядок модуля). Детям — только детские уроки.

Статус урока (первое подходящее): passed — последняя сессия с зачётом; next — следующий урок плана; repeat — пройден
без зачёта (не прячется «можно пропустить»); in_plan — в обязательных или дополнительных; covered — «можно
пропустить» (ниже рабочего уровня, уровень засчитан проверкой или основной навык освоен); new — остальные.

«Проверить уровень» по каждому уровню — lessons `GET /internal/v1/level-checks/status?band=&pair_id=&audience=`
(ученик — sub токена; аудитория — та же, что у дерева: без неё lessons считает её по своей проекции профиля, а без
проекции — kids, и взрослому показал бы «недоступно»); lessons не настроен, недоступен или ответил не по контракту —
`{available: true, next_attempt_at: null}` (попытка всё равно проверяется при старте — 409 LEVEL_CHECK_TOO_SOON).
Уровень, выше которого у аудитории ученика нет core-уроков (детям — A1, взрослым — A2), проверка не предлагается
(`{available: false, next_attempt_at: null}`, lessons не вызывается): засчитанный последний уровень не дал бы плана
«со следующего уровня» (ревью спринта 9).
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime
from typing import Any, cast

from tilhero_common.app import Runtime
from tilhero_learning_plan.domain import trajectory
from tilhero_learning_plan.domain.curriculum import MASTERED, audience_top, course_order
from tilhero_learning_plan.domain.snapshot import BANDS
from tilhero_learning_plan.settings import Settings

log = logging.getLogger("tilhero.learning_plan.course_tree")

LESSONS = "lessons"
LEVEL_CHECK_STATUS = "/internal/v1/level-checks/status"
_RANK: dict[str, int] = {b: i for i, b in enumerate(BANDS)}
UNKNOWN_CHECK: dict[str, Any] = {"available": True, "next_attempt_at": None}
# уровень без следующего для аудитории ученика: проверку не предлагать (Mini App прячет кнопку)
NO_NEXT_LEVEL: dict[str, Any] = {"available": False, "next_attempt_at": None}


def _check_of(data: Any) -> dict[str, Any]:
    """Терпимый читатель ответа lessons: available (bool) и next_attempt_at (ISO | null); иначе — как недоступен."""
    if not isinstance(data, dict) or not isinstance(data.get("available"), bool):
        return dict(UNKNOWN_CHECK)
    nxt = data.get("next_attempt_at")
    if nxt is not None and not isinstance(nxt, str):
        return dict(UNKNOWN_CHECK)
    try:
        if nxt is not None:
            datetime.fromisoformat(nxt.replace("Z", "+00:00"))
    except ValueError:
        return dict(UNKNOWN_CHECK)
    return {"available": data["available"], "next_attempt_at": nxt[:40] if nxt else None}


async def level_checks(rt: Runtime, user_id: uuid.UUID, bands: list[str], *, pair_id: str,
                       audience: str) -> dict[str, dict[str, Any]]:
    settings = cast(Settings, rt.settings)
    if not settings.lessons_url.strip() or not bands:
        return {b: dict(UNKNOWN_CHECK) for b in bands}
    client = rt.client(LESSONS)

    async def one(band: str) -> dict[str, Any]:
        try:
            async with asyncio.timeout(settings.lessons_timeout_seconds):
                data = await client.get(LEVEL_CHECK_STATUS, params={"band": band, "pair_id": pair_id,
                                                                    "audience": audience}, subject=str(user_id))
        except Exception as exc:  # сеть, таймаут, 4xx/5xx — уровень показывается без срока
            log.info("lessons level-check status unavailable",
                     extra={"error_type": type(exc).__name__, "status": getattr(exc, "status", None)})
            return dict(UNKNOWN_CHECK)
        return _check_of(data)

    results = await asyncio.gather(*(one(b) for b in bands))
    return dict(zip(bands, results, strict=True))


def _status(lesson_id: str, level: str, primary_skill: str, *, computed: trajectory.Computed, next_id: str | None,
            planned: set[str], band: str | None, covered_bands: frozenset[str]) -> str:
    lessons = computed.learner.lessons
    if lessons.get(lesson_id) is True:
        return "passed"
    if lesson_id == next_id:
        return "next"
    if lesson_id in lessons:
        return "repeat"
    if lesson_id in planned:
        return "in_plan"
    below = band is not None and level in _RANK and _RANK[level] < _RANK[band]
    if below or level in covered_bands or computed.learner.skills.get(primary_skill) in MASTERED:
        return "covered"
    return "new"


async def course_tree(rt: Runtime, *, user_id: uuid.UUID, pair_id: str, audience_hint: str | None,
                      now: datetime) -> dict[str, Any]:
    computed = await trajectory.compute(rt, user_id=user_id, pair_id=pair_id, audience_hint=audience_hint, now=now)
    snapshot, learner, body = computed.snapshot, computed.learner, computed.body
    level = computed.level
    # уровень для ученика — в диапазоне курса (как у планировщика); у диагностики — предварительный уровень
    band = (trajectory.working_band(snapshot, learner) if learner.working is not None
            else (level.band if level.band in _RANK else None))
    covered_bands = level.covered_bands
    next_id = body["next"]["lesson_id"] if body.get("next") else None
    planned = {p["lesson_id"] for p in [*body.get("mandatory", []), *body.get("optional", [])]}
    modules = {m.module_id: m for m in snapshot.modules}
    by_band: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for lesson in course_order(snapshot):
        if learner.audience not in lesson.audience:
            continue
        status = _status(lesson.lesson_id, lesson.level, lesson.primary_skill_id, computed=computed,
                         next_id=next_id, planned=planned, band=band, covered_bands=covered_bands)
        by_band.setdefault(lesson.level, {}).setdefault(lesson.module_id, []).append(
            {**lesson.card(), "status": status})
    bands = sorted(by_band, key=lambda b: _RANK.get(b, len(BANDS)))
    # проверка — только уровня, за которым у аудитории ученика есть core-уроки (иначе засчитывать некуда)
    top = audience_top(snapshot, learner.audience)
    checkable = [b for b in bands if top is not None and b in _RANK and _RANK[b] < _RANK[top]]
    checks = {b: dict(NO_NEXT_LEVEL) for b in bands}
    checks.update(await level_checks(rt, user_id, checkable, pair_id=pair_id, audience=learner.audience))
    levels_out: list[dict[str, Any]] = []
    for b in bands:
        mods = []
        for module_id, lessons in by_band[b].items():
            module = modules.get(module_id)
            title = module.title.model_dump() if module is not None else {"ru": module_id, "uz": module_id}
            mods.append({"module_id": module_id, "title": title, "lessons": lessons})
        covered = (band is not None and _RANK[b] < _RANK[band]) or b in covered_bands
        levels_out.append({"band": b, "covered": covered, "level_check": checks[b], "modules": mods})
    return {
        "pair_id": pair_id,
        "course_id": snapshot.course_id,
        "working_band": band,
        "working_source": level.source if band is not None else None,
        "levels": levels_out,
    }
