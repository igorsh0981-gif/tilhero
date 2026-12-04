"""Структура курса для админки (спринт 9, поток T): `GET /internal/v1/content/course/{course_id}/tree` — вызывающий
только admin-bff с actor и правом content.read (admin.ts AdminCourseTree; admin-bff проксирует его как
`/admin/v1/content/course/{course_id}/tree`). 404 CONTENT_NOT_FOUND — курса нет."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Path

from tilhero_catalog.api.common import staff_auth
from tilhero_catalog.content import ID_PATTERN
from tilhero_catalog.domain.common import CONTENT_READ
from tilhero_catalog.domain.course_tree import course_tree
from tilhero_common.app import Runtime, get_runtime
from tilhero_common.internal_auth import Principal

router = APIRouter(prefix="/internal/v1/content", tags=["staff"])


@router.get("/course/{course_id}/tree", responses={404: {"description": "CONTENT_NOT_FOUND"}})
async def get_course_tree(course_id: str = Path(min_length=2, max_length=64, pattern=ID_PATTERN),
                          principal: Principal = Depends(staff_auth),
                          rt: Runtime = Depends(get_runtime)) -> dict[str, Any]:
    """AdminCourseTree: последние версии курса, его модулей, их уроков и навыков курса одним ответом."""
    principal.require_permission(CONTENT_READ)
    async with rt.transaction() as session:
        return await course_tree(session, course_id)
