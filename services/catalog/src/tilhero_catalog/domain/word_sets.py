"""Наборы слов для memory и telegram-bff (INTERNAL_API спринта 9 §1.2, content.ts WordSetSummary / PublishedWordSet).

Только опубликованное (указатели): снятый с публикации набор не виден, выученные карточки memory остаются у ученика.
- Список — карточки без слов: курс и аудитория — фильтры (детям — только наборы с kids), порядок — категория
  (pos → topic), уровень, order, set_id. ETag — хеш пар (ключ, версия) выданных наборов: memory кеширует список и
  перепроверяет его по If-None-Match; смену видно и по событию catalog.version.published.v1 (kind word_set).
- Набор — опубликованная версия {set_id, version, payload}; нет ключа, снят с публикации или не для этой аудитории —
  404 WORD_SET_NOT_FOUND (одним кодом, без раскрытия существования). ETag — «версия.payload_hash».
"""

from __future__ import annotations

import hashlib
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession

from tilhero_catalog.content import band_rank
from tilhero_catalog.domain.versions import published_rows
from tilhero_catalog.models import ContentVersion
from tilhero_common.errors import ApiError, not_found

KIND: Final = "word_set"
CATEGORY_ORDER: Final = {"pos": 0, "topic": 1}
SUMMARY_FIELDS: Final = ("title", "description", "category", "part_of_speech", "topic", "level", "audience", "icon",
                         "order")


def word_set_not_found() -> ApiError:
    return not_found("WORD_SET_NOT_FOUND", "Набор слов не найден")


def summary_view(row: ContentVersion) -> dict[str, Any]:
    """WordSetSummary: поля набора без слов, номер опубликованной версии и число слов."""
    p = row.payload
    return {"set_id": row.key, "version": row.version, **{f: p[f] for f in SUMMARY_FIELDS},
            "words_count": len(p["words"])}


def published_view(row: ContentVersion) -> dict[str, Any]:
    """PublishedWordSet: опубликованная версия целиком (в наборе нет ключей ответов — скрывать нечего)."""
    return {"set_id": row.key, "version": row.version, "payload": row.payload}


def _visible(p: dict[str, Any], audience: str | None) -> bool:
    return audience is None or audience in (p.get("audience") or [])


def _sort_key(row: ContentVersion) -> tuple[int, int, int, str]:
    p = row.payload
    return CATEGORY_ORDER.get(str(p.get("category")), len(CATEGORY_ORDER)), band_rank(p.get("level")), \
        int(p.get("order") or 0), row.key


async def list_published(session: AsyncSession, *, course_id: str | None,
                         audience: str | None) -> tuple[list[dict[str, Any]], str]:
    """({items: WordSetSummary[]}, ETag-хеш). Без course_id — наборы всех курсов, без audience — всех аудиторий."""
    rows = [r for r in await published_rows(session, KIND)
            if (course_id is None or r.payload.get("course_id") == course_id) and _visible(r.payload, audience)]
    rows.sort(key=_sort_key)
    digest = hashlib.sha256("|".join(f"{r.key}:{r.version}" for r in rows).encode()).hexdigest()[:32]
    return [summary_view(r) for r in rows], digest


async def get_published(session: AsyncSession, set_id: str, audience: str | None) -> ContentVersion:
    rows = await published_rows(session, KIND, [set_id])
    if not rows or not _visible(rows[0].payload, audience):
        raise word_set_not_found()
    return rows[0]
