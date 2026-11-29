"""Структура курса для админки одним ответом (спринт 9, поток T; admin.ts AdminCourseTree): курс → модули → уроки
→ навыки — последние версии (любой статус) с номерами опубликованной и последней версии. Раньше admin-web запрашивал
версию каждого модуля и навыка отдельно (бэклог QA спринта 3)."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from tilhero_catalog.content import BANDS, payload_title
from tilhero_catalog.models import ContentPointer
from tilhero_catalog.models import ContentVersion as CV
from tilhero_common.errors import not_found

SKILL_AREAS = frozenset({"vocabulary", "grammar", "reading", "listening", "speaking", "writing", "function"})
LESSON_KINDS = frozenset({"core", "optional"})


async def _latest(session: AsyncSession, kind: str,
                  keys: Iterable[str] | None) -> dict[str, tuple[CV, int | None]]:
    """Последняя версия каждого ключа вида (keys=None — все ключи) и номер опубликованной (указатель)."""
    latest_sq = select(CV.id).where(CV.kind == kind)
    if keys is not None:
        wanted = sorted(set(keys))
        if not wanted:
            return {}
        latest_sq = latest_sq.where(CV.key.in_(wanted))
    sq = latest_sq.ext(distinct_on(CV.key)).order_by(CV.key, CV.version.desc()).subquery("latest")
    stmt = (select(CV, ContentPointer.published_version)
            .join(sq, sq.c.id == CV.id)
            .outerjoin(ContentPointer, and_(ContentPointer.kind == CV.kind, ContentPointer.key == CV.key)))
    return {row.key: (row, published) for row, published in (await session.execute(stmt)).all()}


def _node(kind: str, row: CV, published: int | None) -> dict[str, Any]:
    return {"key": row.key, "title": payload_title(kind, row.payload), "latest_version": row.version,
            "latest_status": row.status, "published_version": published}


def _band(value: Any) -> str | None:
    return value if isinstance(value, str) and value in BANDS else None


def _ids(value: Any) -> list[str]:
    """Список ключей из тела версии: только строки, без повторов, в исходном порядке."""
    out: list[str] = []
    for v in value if isinstance(value, list) else []:
        if isinstance(v, str) and v and v not in out:
            out.append(v)
    return out


async def course_tree(session: AsyncSession, course_id: str) -> dict[str, Any]:
    courses = await _latest(session, "course", [course_id])
    if course_id not in courses:
        raise not_found("CONTENT_NOT_FOUND", "Курс не найден")
    crow, cpub = courses[course_id]
    cp = crow.payload
    module_ids = _ids(cp.get("module_ids"))
    modules = await _latest(session, "module", module_ids)
    lesson_ids: list[str] = []
    for mid in module_ids:
        if mid in modules:
            lesson_ids.extend(x for x in _ids(modules[mid][0].payload.get("lesson_ids")) if x not in lesson_ids)
    lessons = await _latest(session, "lesson", lesson_ids)
    skills = {k: v for k, v in (await _latest(session, "skill", None)).items()
              if v[0].payload.get("course_id") == course_id}
    return {
        "course": {**_node("course", crow, cpub), "level_start": _band(cp.get("level_start")),
                   "level_end": _band(cp.get("level_end")), "module_ids": module_ids},
        "modules": [
            {**_node("module", row, pub), "theme": t if isinstance(t := row.payload.get("theme"), str) else None,
             "lesson_ids": _ids(row.payload.get("lesson_ids"))}
            for mid in module_ids if mid in modules for row, pub in [modules[mid]]
        ],
        "lessons": [
            {**_node("lesson", row, pub), "level": _band(row.payload.get("level")),
             "kind": k if (k := row.payload.get("kind")) in LESSON_KINDS else None}
            for lid in lesson_ids if lid in lessons for row, pub in [lessons[lid]]
        ],
        "skills": [
            {**_node("skill", row, pub), "level": _band(row.payload.get("level")),
             "area": a if (a := row.payload.get("area")) in SKILL_AREAS else None,
             "prerequisites": _ids(row.payload.get("prerequisites"))}
            for key, (row, pub) in sorted(skills.items())
        ],
    }
