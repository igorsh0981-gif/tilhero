"""«Пара → курс» из справочника catalog (спринт 9, бэклог QA спринта 3, ревью s3 🟡7).

Раньше курс пары брался из настройки PAIR_COURSES; теперь — из `GET /internal/v1/pairs` catalog (`LanguagePair`
content.ts: `status`, `course_id`). Кеш — как у снимка курса: строка `catalog_pairs` в БД (общая для реплик,
переживает рестарт), без перепроверки не старше CATALOG_SNAPSHOT_MAX_AGE_SECONDS, событие публикации курса помечает
её устаревшей. catalog недоступен или ответил не по контракту — по кешу (любого возраста); кеша нет — PAIR_COURSES
(запасной вариант: свежий стенд при лежащем catalog). Пара доступна, только если она опубликована (`published`) и у неё
есть курс; иначе — 409 PAIR_NOT_AVAILABLE, что бы ни было в PAIR_COURSES (справочник catalog главнее).

Спринт 10 (К5): у пары — аудитории `audiences` (null — всем; `ru-zh` — подростки и взрослые). Сделать пару активной
(PATCH плана) и читать её траекторию можно, только если аудитория ученика в них входит; иначе — тот же 409.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import case, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from tilhero_common.app import Runtime
from tilhero_common.http_client import UpstreamError
from tilhero_learning_plan.models import CatalogPairsCache
from tilhero_learning_plan.settings import Settings

log = logging.getLogger("tilhero.learning_plan.pairs")

CATALOG = "catalog"
PAIRS_PATH = "/internal/v1/pairs"
ROW_ID = 1
MAX_PAIRS = 500


AUDIENCES = frozenset({"kids", "teens", "adults"})


@dataclass(frozen=True)
class PairInfo:
    pair_id: str
    status: str
    course_id: str | None
    # спринт 10 (К5, INTERNAL_API §1.1): аудитории пары; None — всем (поле необязательное у catalog)
    audiences: frozenset[str] | None = None

    @property
    def available(self) -> bool:
        return self.status == "published" and bool(self.course_id)

    def open_to(self, audience: str) -> bool:
        return self.audiences is None or audience in self.audiences


class PairsInvalid(ValueError):
    pass


def _audiences(raw: Any) -> frozenset[str] | None:
    """`audiences: AudienceSegment[] | null` (спринт 10; нет поля — null, всем). Неизвестные сегменты не дают доступа
    никому из известных; не список строк — не по контракту."""
    if raw is None:
        return None
    if not isinstance(raw, list) or len(raw) > 10 or not all(isinstance(a, str) and len(a) <= 16 for a in raw):
        raise PairsInvalid("pairs: audiences")
    return frozenset(a for a in raw if a in AUDIENCES)


def parse_pairs(data: Any) -> dict[str, PairInfo]:
    """`{items: LanguagePair[]}` → пара → (статус, курс, аудитории). Не по контракту — PairsInvalid (как недоступный
    catalog)."""
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list) or len(items) > MAX_PAIRS:
        raise PairsInvalid("pairs: items is not a list")
    out: dict[str, PairInfo] = {}
    for p in items:
        if not isinstance(p, dict):
            raise PairsInvalid("pairs: item is not an object")
        pair_id, status, course_id = p.get("pair_id"), p.get("status"), p.get("course_id")
        if not (isinstance(pair_id, str) and 0 < len(pair_id) <= 64 and isinstance(status, str) and len(status) <= 32):
            raise PairsInvalid("pairs: pair_id or status")
        if course_id is not None and not (isinstance(course_id, str) and 0 < len(course_id) <= 64):
            raise PairsInvalid("pairs: course_id")
        out[pair_id] = PairInfo(pair_id, status, course_id, _audiences(p.get("audiences")))
    return out


def _real_now() -> datetime:
    """Часы кеша — всегда реальные (как у снимка курса: их же ставит потребитель событий catalog)."""
    return datetime.now(UTC)


def _keep_stale_after(started: datetime) -> Any:
    """Пометку «устарел» снимаем, только если она поставлена до начала запроса (как у снимка курса)."""
    c = CatalogPairsCache.__table__.c
    return case((c.stale_since > started, c.stale_since), else_=None)


async def _store(session: AsyncSession, data: dict[str, Any], started: datetime) -> None:
    now = _real_now()
    stmt = insert(CatalogPairsCache).values(id=ROW_ID, payload=data, fetched_at=now, checked_at=now,
                                            stale_since=None)
    await session.execute(stmt.on_conflict_do_update(
        index_elements=["id"],
        set_={"payload": stmt.excluded.payload, "fetched_at": stmt.excluded.fetched_at,
              "checked_at": stmt.excluded.checked_at, "stale_since": _keep_stale_after(started)},
    ))


async def mark_pairs_stale(session: AsyncSession) -> int:
    """Событие публикации курса: справочник пар перепроверяется при следующем чтении."""
    result = await session.execute(update(CatalogPairsCache).values(stale_since=_real_now()))
    return int(getattr(result, "rowcount", 0) or 0)


async def catalog_pairs(rt: Runtime) -> dict[str, PairInfo] | None:
    """Справочник пар: свежий кеш → он; иначе catalog (успех — в кеш); сбой catalog — кеш любого возраста; нет —
    None (вызывающий берёт PAIR_COURSES)."""
    settings = cast(Settings, rt.settings)
    async with rt.transaction() as session:
        row = await session.get(CatalogPairsCache, ROW_ID)
        cached: dict[str, PairInfo] | None = None
        if row is not None:
            try:
                cached = parse_pairs(row.payload)
            except PairsInvalid:
                log.error("cached catalog pairs invalid, refetching")
        fresh = (cached is not None and row is not None and row.stale_since is None
                 and (_real_now() - row.checked_at).total_seconds() < settings.catalog_snapshot_max_age_seconds)
    if fresh:
        return cached
    started = _real_now()
    try:
        data = await rt.client(CATALOG).get(PAIRS_PATH)
        pairs = parse_pairs(data)
    except (UpstreamError, PairsInvalid) as exc:
        log.warning("catalog pairs unavailable, %s", "cached pairs used" if cached is not None else "PAIR_COURSES used",
                    extra={"error_type": type(exc).__name__, "status": getattr(exc, "status", None)})
        return cached
    async with rt.transaction() as session:
        await _store(session, cast(dict[str, Any], data), started)
    return pairs


async def available_pair(rt: Runtime, pair_id: str) -> PairInfo | None:
    """Опубликованная пара с курсом или None (→ 409 PAIR_NOT_AVAILABLE у вызывающего). Справочника нет (catalog
    недоступен, кеша нет) — пары PAIR_COURSES (аудитории неизвестны — всем)."""
    pairs = await catalog_pairs(rt)
    if pairs is None:
        course = cast(Settings, rt.settings).pair_courses.get(pair_id)
        return PairInfo(pair_id, "published", course) if course else None
    info = pairs.get(pair_id)
    return info if info is not None and info.available else None


async def course_for(rt: Runtime, pair_id: str) -> str | None:
    """Курс опубликованной пары или None (пара недоступна → 409 PAIR_NOT_AVAILABLE у вызывающего)."""
    info = await available_pair(rt, pair_id)
    return info.course_id if info is not None else None


async def open_for(rt: Runtime, pair_id: str, audience: str) -> bool:
    """Спринт 10 (К5): пару можно сделать активной — опубликована, есть курс, аудитория ученика в её `audiences`
    (null — всем)."""
    info = await available_pair(rt, pair_id)
    return info is not None and info.open_to(audience)
