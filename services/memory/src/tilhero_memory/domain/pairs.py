"""Языковые пары в memory (спринт 10, INTERNAL_API спринта 10 §0, §4): «пара → курс» (наборы слов) и изучаемый язык
пары — из справочника catalog `GET /internal/v1/pairs` (`LanguagePair`: target, status, course_id), а не из
PAIR_COURSES.

Кеш — как в learning-plan: строка `catalog_pairs` (общая для реплик, переживает рестарт), без перепроверки не старше
WORD_SETS_MAX_AGE_SECONDS, событие публикации курса помечает её устаревшей. catalog недоступен или ответил не по
контракту — кеш любого возраста; кеша нет — PAIR_COURSES (курс) и суффикс pair_id (`ru-zh` → `zh`, язык).

Вызывается вне транзакций с блокировками (сетевой запрос к catalog); язык сессии «Повторения» запоминается в её
статистике (`stats.lang`), язык задания — в его содержимом, поэтому ответ и подсказка catalog не трогают.

Спринт 11 (INTERNAL_API спринта 11 §0, §3.6, §5.2): у пары ещё голос `voice` (server | device | null — рычаг «есть ли
озвучка», К7) и локали контента `ui_locales` (К5: ru-uz — только ru). Поля необязательные: нет `voice` — английская
пара server, остальные null; нет `ui_locales` (или справочник недоступен) — узбекский ["ru"], остальные ["ru", "uz"].
Локаль контента сессии — локаль интерфейса, если она среди локалей пары, иначе первая локаль пары.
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
UZ: Final = "uz"
VOICES: Final = frozenset({"server", "device"})
LOCALES: Final = ("ru", "uz")
SERVER: Final = "server"


def default_voice(lang: str) -> str | None:
    """Голос пары без поля `voice` (catalog до спринта 11, справочник недоступен): английский — server, иначе null."""
    return SERVER if lang == EN else None


def default_locales(lang: str) -> tuple[str, ...]:
    """Локали контента без поля `ui_locales`: узбекский — только ru (К5), остальные — ru и uz."""
    return ("ru",) if lang == UZ else LOCALES


@dataclass(frozen=True)
class PairInfo:
    pair_id: str
    target: str
    status: str
    course_id: str | None
    # спринт 11 (§3.6): голос пары и локали контента
    voice: str | None = None
    ui_locales: tuple[str, ...] = LOCALES

    @property
    def available(self) -> bool:
        return self.status == "published" and bool(self.course_id)


class PairsInvalid(ValueError):
    pass


def suffix_lang(pair_id: str) -> str:
    """Изучаемый язык по pair_id (`источник-изучаемый`, шаблон catalog) — запасной путь без справочника."""
    _, _, target = pair_id.partition("-")
    return target or EN


def _voice(p: dict[str, Any], target: str) -> str | None:
    """Терпимо к новым значениям: неизвестный голос — как null (без шагов «на слух», К7); справочник не теряется."""
    if "voice" not in p:
        return default_voice(target)
    raw = p.get("voice")
    return raw if isinstance(raw, str) and raw in VOICES else None


def _ui_locales(p: dict[str, Any], target: str) -> tuple[str, ...]:
    raw = p.get("ui_locales")
    if not isinstance(raw, list):
        return default_locales(target)
    known = tuple(dict.fromkeys(x for x in raw[:10] if isinstance(x, str) and x in LOCALES))
    return known or default_locales(target)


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
        out[pair_id] = PairInfo(pair_id, target, status, course_id, _voice(p, target), _ui_locales(p, target))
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
    """Что memory нужно о паре: курс (наборы слов; None — наборов нет), изучаемый язык (en | zh | uz | …), голос пары
    (спринт 11, К7) и локали контента (К5)."""

    pair_id: str
    course_id: str | None
    lang: str
    voice: str | None = None
    ui_locales: tuple[str, ...] = LOCALES

    @classmethod
    def fallback(cls, pair_id: str, course_id: str | None) -> PairCtx:
        lang = suffix_lang(pair_id)
        return cls(pair_id, course_id, lang, default_voice(lang), default_locales(lang))

    @property
    def listen(self) -> bool:
        """Задания «на слух» (listen_choice) в «Повторении» и «Учить»: английский — всегда; китайский — свой путь
        спринта 10 (голос zh-CN); остальные языки (uz) — только при голосе пары server (К7, рычаг «Языки»)."""
        return self.lang in (EN, ZH) or self.voice == SERVER

    def content_locale(self, locale: str) -> str:
        """Локаль текстов контента пары для ученика (§0): локаль интерфейса, если она среди локалей пары, иначе первая
        локаль пары (ru-uz — всегда ru)."""
        return locale if locale in self.ui_locales else (self.ui_locales[0] if self.ui_locales else "ru")


async def resolve(rt: Runtime, pair_id: str) -> PairCtx:
    pairs = await catalog_pairs(rt)
    if pairs is None:
        return PairCtx.fallback(pair_id, cast(Settings, rt.settings).pair_courses.get(pair_id))
    info = pairs.get(pair_id)
    if info is None:
        return PairCtx.fallback(pair_id, None)
    return PairCtx(pair_id, info.course_id if info.available else None, info.target, info.voice, info.ui_locales)


async def course_lang(rt: Runtime, course_id: str) -> str | None:
    """Изучаемый язык курса (спринт 11: язык эталона произношения предложения урока): пара справочника с этим курсом;
    справочника нет — PAIR_COURSES; не найден — None."""
    pairs = await catalog_pairs(rt)
    if pairs is not None:
        return next((p.target for p in pairs.values() if p.course_id == course_id), None)
    courses = cast(Settings, rt.settings).pair_courses
    return next((suffix_lang(pid) for pid, cid in courses.items() if cid == course_id), None)
