"""Языковые пары в memory (спринт 10, INTERNAL_API спринта 10 §0, §4): «пара → курс» (наборы слов) и изучаемый язык
пары — из справочника catalog `GET /internal/v1/pairs` (`LanguagePair`: target, status, course_id), а не из
PAIR_COURSES.

Кеш — как в learning-plan: строка `catalog_pairs` (общая для реплик, переживает рестарт), без перепроверки не старше
WORD_SETS_MAX_AGE_SECONDS, событие публикации курса помечает её устаревшей. catalog недоступен или ответил не по
контракту — кеш любого возраста; кеша нет — PAIR_COURSES (курс) и суффикс pair_id (`ru-zh` → `zh`, язык).

Вызывается вне транзакций с блокировками (сетевой запрос к catalog); язык сессии «Повторения» запоминается в её
статистике (`stats.lang`), язык задания — в его содержимом, поэтому ответ и подсказка catalog не трогают.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, cast

from sqlalchemy import case, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from tilhero_common.app import Runtime
from tilhero_common.http_client import UpstreamError
from tilhero_memory.models import CatalogPairsCache
from tilhero_memory.settings import Settings

log = logging.getLogger("tilhero.memory.pairs")

CATALOG: Final = "catalog"
PAIRS_PATH: Final = "/internal/v1/pairs"
ROW_ID: Final = 1
MAX_PAIRS: Final = 500
EN: Final = "en"
ZH: Final = "zh"


@dataclass(frozen=True)
class PairInfo:
    pair_id: str
    target: str
    status: str
    course_id: str | None

    @property
    def available(self) -> bool:
        return self.status == "published" and bool(self.course_id)


class PairsInvalid(ValueError):
    pass


def suffix_lang(pair_id: str) -> str:
    """Изучаемый язык по pair_id (`источник-изучаемый`, шаблон catalog) — запасной путь без справочника."""
    _, _, target = pair_id.partition("-")
    return target or EN


def parse_pairs(data: Any) -> dict[str, PairInfo]:
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list) or len(items) > MAX_PAIRS:
        raise PairsInvalid("pairs: items is not a list")
    out: dict[str, PairInfo] = {}
    for p in items:
        if not isinstance(p, dict):
            raise PairsInvalid("pairs: item is not an object")
        pair_id, status, course_id, target = p.get("pair_id"), p.get("status"), p.get("course_id"), p.get("target")
        if not (isinstance(pair_id, str) and 0 < len(pair_id) <= 64 and isinstance(status, str) and len(status) <= 32):
            raise PairsInvalid("pairs: pair_id or status")
        if course_id is not None and not (isinstance(course_id, str) and 0 < len(course_id) <= 64):
            raise PairsInvalid("pairs: course_id")
        if not (isinstance(target, str) and 0 < len(target) <= 8):
            raise PairsInvalid("pairs: target")
        out[pair_id] = PairInfo(pair_id, target, status, course_id)
    return out


def _real_now() -> datetime:
    return datetime.now(UTC)


def _keep_stale_after(started: datetime) -> Any:
    c = CatalogPairsCache.__table__.c
    return case((c.stale_since > started, c.stale_since), else_=None)


async def mark_stale(session: AsyncSession) -> int:
    """catalog.version.published.v1 (kind course): справочник перепроверяется при следующем чтении."""
    result = await session.execute(update(CatalogPairsCache).values(stale_since=_real_now()))
    return int(getattr(result, "rowcount", 0) or 0)


async def catalog_pairs(rt: Runtime) -> dict[str, PairInfo] | None:
    """Справочник пар: свежий кеш → он; иначе catalog (успех — в кеш); сбой — кеш любого возраста; нет — None."""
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
                 and (_real_now() - row.checked_at).total_seconds() < settings.word_sets_max_age_seconds)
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
    now = _real_now()
    async with rt.transaction() as session:
        stmt = insert(CatalogPairsCache).values(id=ROW_ID, payload=data, fetched_at=now, checked_at=now,
                                                stale_since=None)
        await session.execute(stmt.on_conflict_do_update(
            index_elements=["id"],
            set_={"payload": stmt.excluded.payload, "fetched_at": stmt.excluded.fetched_at,
                  "checked_at": stmt.excluded.checked_at, "stale_since": _keep_stale_after(started)}))
    return pairs


@dataclass(frozen=True)
class PairCtx:
    """Что memory нужно о паре: курс (наборы слов; None — наборов нет) и изучаемый язык (en | zh | …)."""

    pair_id: str
    course_id: str | None
    lang: str

    @property
    def zh(self) -> bool:
        return self.lang == ZH


async def resolve(rt: Runtime, pair_id: str) -> PairCtx:
    pairs = await catalog_pairs(rt)
    if pairs is None:
        return PairCtx(pair_id, cast(Settings, rt.settings).pair_courses.get(pair_id), suffix_lang(pair_id))
    info = pairs.get(pair_id)
    if info is None:
        return PairCtx(pair_id, None, suffix_lang(pair_id))
    return PairCtx(pair_id, info.course_id if info.available else None, info.target)
