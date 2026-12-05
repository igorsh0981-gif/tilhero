"""Рабочий уровень ученика (спринт 9, К7–К9, INTERNAL_API §3.1) — поверх диагностики.

Какой уровень действует (`effective`):
1. запись `working_levels` (выбор ученика, «Слишком сложно», «Проверка уровня»), если после неё не было новой
   диагностики (диагностика — основа: пройденная заново, она снова задаёт уровень по своим полосам);
2. иначе диагностика: план — по её полосам (как в спринтах 3–8), уровень для ученика — предварительный уровень;
3. иначе «С нуля» (самооценка `zero` в онбординге, диагностики нет) — A0, источник `onboarding`: не хранится,
   выводится из плана при чтении (самооценку можно поменять — уровень «С нуля» уйдёт вместе с ней). Спринт 10:
   самооценка относится только к паре онбординга (`plan.level_self_pair`, до спринта 10 — ru-en);
4. спринт 10 (К5, INTERNAL_API §3): другая пара (ученик переключился на неё позже) без диагностики и рабочего
   уровня — начало курса (`level_start`, A0), источник `onboarding`: тоже выводится при чтении, не хранится;
5. иначе уровня нет.

Смены (`working_level_history`, неизменяема):
- ученик (`PUT /internal/v1/plan/level`) — любой уровень курса; засчитанные уровни не ниже выбранного снимаются
  (ученик сам хочет учить этот уровень);
- «Слишком сложно» (`POST /internal/v1/plan/level/lower`, идемпотентно по сессии урока) — ступень ниже уровня урока,
  не ниже A0 и не выше текущего; урок A0 уровень не меняет; засчитанные уровни не ниже нового снимаются;
- «Проверка уровня» (`lesson.level_check.completed.v1`, passed) — уровень засчитан (`covered_bands`), рабочий —
  следующая ступень (не выше верхней ступени курса) и не ниже текущего (проверка только повышает); не сдана — ничего.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tilhero_learning_plan.domain.curriculum import WorkingLevel
from tilhero_learning_plan.domain.plans import lock_user, user_deleted
from tilhero_learning_plan.domain.snapshot import BANDS
from tilhero_learning_plan.models import (
    CourseSnapshotCache,
    DeletedUser,
    LearnerDiagnostic,
    LevelLowerRequest,
    Plan,
    WorkingLevelHistory,
)
from tilhero_learning_plan.models import (
    WorkingLevel as WorkingLevelRow,
)

log = logging.getLogger("tilhero.learning_plan.levels")

_RANK: dict[str, int] = {b: i for i, b in enumerate(BANDS)}
TOP_BAND = BANDS[-1]


@dataclass(frozen=True)
class Effective:
    """Действующий уровень: band/source — для ученика (CourseTree.working_*); override — что берёт планировщик вместо
    полос диагностики (None — план по диагностике или от начала курса)."""

    band: str | None
    source: str | None  # diagnostic | learner | too_hard | level_check | onboarding | None
    override: WorkingLevel | None

    @property
    def covered_bands(self) -> frozenset[str]:
        return self.override.covered_bands if self.override is not None else frozenset()


NONE = Effective(None, None, None)


def rank(band: str) -> int:
    return _RANK[band]


def below(band: str) -> str:
    """Ступень ниже (A0 — сама A0)."""
    return BANDS[max(_RANK[band] - 1, 0)]


async def effective(session: AsyncSession, user_id: uuid.UUID, pair_id: str, *,
                    row: WorkingLevelRow | None = None, diag: LearnerDiagnostic | None = None,
                    plan: Plan | None = None) -> Effective:
    row = row if row is not None else await session.get(WorkingLevelRow, (user_id, pair_id))
    diag = diag if diag is not None else await session.get(LearnerDiagnostic, (user_id, pair_id))
    if row is not None and (diag is None or diag.completed_at <= row.set_at):
        return Effective(row.band, row.source, WorkingLevel(row.band, row.source, frozenset(row.covered_bands)))
    if diag is not None:
        level = diag.provisional_level if diag.provisional_level in _RANK else None
        return Effective(level, "diagnostic" if level else None, None)
    plan = plan if plan is not None else await session.get(Plan, user_id)
    if plan is None:
        return NONE
    # спринт 10: самооценка онбординга — только у пары, выбранной в онбординге (до спринта 10 — ru-en)
    if pair_id == (plan.level_self_pair or plan.course_pair):
        if plan.level_self == "zero":
            return Effective("A0", "onboarding", WorkingLevel("A0", "onboarding"))
        return NONE
    # спринт 10 (INTERNAL_API §3): новая пара без диагностики и рабочего уровня — начало курса (level_start, A0)
    start = await course_start(session, pair_id) or BANDS[0]
    return Effective(start, "onboarding", WorkingLevel(start, "onboarding"))


async def course_start(session: AsyncSession, pair_id: str) -> str | None:
    """Нижняя ступень курса пары (level_start) по кешу снимка; кеша нет — None (вызывающий берёт A0)."""
    rows = (await session.execute(select(CourseSnapshotCache.payload).where(CourseSnapshotCache.pair_id == pair_id)
                                  .order_by(CourseSnapshotCache.checked_at.desc()).limit(1))).scalars().all()
    start = rows[0].get("level_start") if rows and isinstance(rows[0], dict) else None
    return start if start in _RANK else None


async def course_top(session: AsyncSession, pair_id: str) -> str | None:
    """Верхняя ступень курса пары по кешу снимка (без запроса к catalog: потребители событий не ходят в сеть)."""
    rows = (await session.execute(select(CourseSnapshotCache.payload).where(CourseSnapshotCache.pair_id == pair_id)
                                  .order_by(CourseSnapshotCache.checked_at.desc()).limit(1))).scalars().all()
    top = rows[0].get("level_end") if rows and isinstance(rows[0], dict) else None
    return top if top in _RANK else None


def _cap(band: str | None, top: str | None) -> str | None:
    if band is None or top is None:
        return band
    return BANDS[min(_RANK[band], _RANK[top])]


async def write(session: AsyncSession, *, user_id: uuid.UUID, pair_id: str, band: str, source: str,
                ref: str | None, covered: frozenset[str], previous: str | None, at: datetime) -> None:
    """Новый рабочий уровень + строка истории (под блокировкой ученика — у вызывающего)."""
    row = await session.get(WorkingLevelRow, (user_id, pair_id), with_for_update=True)
    covered_list = sorted(covered, key=_RANK.__getitem__)
    if row is None:
        session.add(WorkingLevelRow(user_id=user_id, pair_id=pair_id, band=band, source=source, set_at=at, ref=ref,
                                    covered_bands=covered_list, updated_at=datetime.now(UTC)))
    else:
        row.band, row.source, row.set_at, row.ref = band, source, at, ref
        row.covered_bands = covered_list
        row.updated_at = datetime.now(UTC)
    session.add(WorkingLevelHistory(history_id=uuid.uuid4(), user_id=user_id, pair_id=pair_id, band=band,
                                    previous_band=previous, source=source, ref=ref, covered_bands=covered_list,
                                    set_at=at))
    await session.flush()
    log.info("working level changed", extra={"pair_id": pair_id, "source": source, "band": band,
                                             "previous_band": previous})


def _keep_below(covered: frozenset[str], band: str) -> frozenset[str]:
    return frozenset(b for b in covered if _RANK[b] < _RANK[band])


async def set_by_learner(session: AsyncSession, *, user_id: uuid.UUID, pair_id: str, band: str,
                         at: datetime) -> bool:
    """Выбор ученика в «Все уроки» (вызывающий держит блокировку ученика). Тот же уровень, уже выбранный учеником, —
    без изменений (та же ревизия траектории)."""
    eff = await effective(session, user_id, pair_id)
    if eff.source == "learner" and eff.band == band:
        return False
    await write(session, user_id=user_id, pair_id=pair_id, band=band, source="learner", ref=None,
                covered=_keep_below(eff.covered_bands, band), previous=eff.band, at=at)
    return True


async def lower(session: AsyncSession, *, user_id: uuid.UUID, pair_id: str, session_id: uuid.UUID,
                lesson_level: str, at: datetime) -> dict[str, object]:
    """«Слишком сложно» → {previous_band, band, changed}. Повтор по той же сессии — сохранённый ответ."""
    await lock_user(session, user_id)
    if await session.get(DeletedUser, user_id) is not None:
        raise user_deleted()
    prior = await session.get(LevelLowerRequest, (user_id, session_id))
    if prior is not None:
        return {"previous_band": prior.previous_band, "band": prior.band, "changed": prior.changed}
    eff = await effective(session, user_id, pair_id)
    current = _cap(eff.band, await course_top(session, pair_id))
    band, changed = current, False
    if lesson_level != "A0":
        target = below(lesson_level)
        if current is not None and _RANK[target] > _RANK[current]:
            target = current  # не выше текущего рабочего уровня
        if target != current:
            await write(session, user_id=user_id, pair_id=pair_id, band=target, source="too_hard",
                        ref=str(session_id), covered=_keep_below(eff.covered_bands, target), previous=current, at=at)
            band, changed = target, True
    session.add(LevelLowerRequest(user_id=user_id, session_id=session_id, pair_id=pair_id, lesson_level=lesson_level,
                                  previous_band=current, band=band, changed=changed, created_at=at))
    return {"previous_band": current, "band": band, "changed": changed}


async def on_level_check(session: AsyncSession, *, user_id: uuid.UUID, pair_id: str, session_id: uuid.UUID,
                         band: str, passed: bool, finished_at: datetime) -> bool:
    """lesson.level_check.completed.v1: сдана — уровень засчитан, рабочий — следующая ступень (не выше верхней
    ступени курса, не ниже текущего). Повтор события по той же сессии — без изменений. True — уровень записан."""
    if not passed:
        return False
    await lock_user(session, user_id)
    if await session.get(DeletedUser, user_id) is not None:
        return False
    seen = await session.scalar(select(WorkingLevelHistory.history_id).where(
        WorkingLevelHistory.user_id == user_id, WorkingLevelHistory.source == "level_check",
        WorkingLevelHistory.ref == str(session_id)))
    if seen is not None:
        return False
    eff = await effective(session, user_id, pair_id)
    top = await course_top(session, pair_id) or TOP_BAND
    nxt = BANDS[min(_RANK[band] + 1, max(_RANK[top], _RANK[band]))]
    new_band = nxt if eff.band is None or _RANK[nxt] >= _RANK[eff.band] else eff.band
    covered = frozenset({*eff.covered_bands, band})
    await write(session, user_id=user_id, pair_id=pair_id, band=new_band, source="level_check", ref=str(session_id),
                covered=covered, previous=eff.band, at=finished_at)
    return True
