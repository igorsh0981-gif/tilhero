"""«Проверить уровень» (спринт 9, INTERNAL_API §2.4, К9, AT-111) — код, без ИИ и без assessment.

- Задания: контрольные задания (закрытые, проверяемые кодом: выбор, перевод, пропуск, порядок слов) опубликованных
  уроков `core` уровня `band` курса пары, аудитория ученика ∈ audience урока; равномерно по урокам (по кругу, уроки и
  задания — в порядке sha256(seed)), до 10; меньше 6 — 409 LEVEL_CHECK_NOT_AVAILABLE. Версии уроков фиксируются в
  `content_versions.level_check` (ключи — только в catalog и проверке; в шаги не попадают).
- Попытка уровня — раз в 24 ч от старта (`level_check_attempts`): 409 LEVEL_CHECK_TOO_SOON {band, next_attempt_at}.
- Итог (`LevelCheckResult`): верно ≥ 80 % → passed; разбор ошибок с верными ответами; событие
  `lesson.level_check.completed.v1`. Минут нет, удержаний billing нет, `lesson.session.*` не публикуется.
- Спринт 10: курс — по паре (zh-core для ru-zh); у китайского последняя полоса пары (выше нет core-уроков аудитории)
  не проверяется — засчитывать некуда (у английского это фильтрует learning-plan, как в спринте 9); разбор ошибок —
  порядок слов без пробелов, пиньинь задания.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from tilhero_common.errors import ApiError, conflict
from tilhero_common.messaging import emit
from tilhero_lessons.catalog import CatalogGateway, ContentGone
from tilhero_lessons.domain import machine
from tilhero_lessons.domain.common import PRODUCER, iso, loc, seeded_order
from tilhero_lessons.domain.content import Bundle, answer_text, correct_text, find_control_item
from tilhero_lessons.models import LevelCheckAttempt, Session, Step
from tilhero_lessons.settings import Settings

COMPLETED_EVENT = "lesson.level_check.completed.v1"
ITEMS = 10
MIN_ITEMS = 6
ATTEMPT_HOURS = 24
PASS_PERCENT = 80
BANDS = ("A0", "A1", "A2", "B1", "B2")
# закрытые задания, которые сервер проверяет по ключу (content.grade_control_item)
GRADABLE = frozenset({"single_choice", "translate_choice", "gap_fill", "order_words"})


def title(band: str) -> dict[str, str]:
    return loc(f"Проверка уровня {band}", f"{band} darajasini tekshirish")


def too_soon(band: str, at: datetime) -> ApiError:
    return conflict("LEVEL_CHECK_TOO_SOON", "Проверить этот уровень снова можно через сутки после прошлой попытки",
                    {"band": band, "next_attempt_at": iso(at)})


def not_available(band: str, items: int) -> ApiError:
    return conflict("LEVEL_CHECK_NOT_AVAILABLE", "Для проверки этого уровня пока мало заданий",
                    {"band": band, "items": items})


async def pool(catalog: CatalogGateway, snapshot: dict[str, Any], band: str,
               audience: str) -> list[dict[str, Any]]:
    """Задания уровня: уроки core уровня band для аудитории ученика (снимок курса и опубликованная версия)."""
    out: list[dict[str, Any]] = []
    for entry in snapshot.get("lessons") or []:
        if entry.get("level") != band or entry.get("kind") != "core" or audience not in (entry.get("audience") or []):
            continue
        hint = entry.get("version") if isinstance(entry.get("version"), int) else None
        try:
            found = await catalog.published("lesson", str(entry["lesson_id"]), hint=hint)
        except ContentGone:
            continue
        if found is None:
            continue
        version, lesson = found
        if audience not in (lesson.get("audience") or []) or lesson.get("level") != band:
            continue
        for item in lesson.get("control_items") or []:
            if item.get("type") in GRADABLE and item.get("item_id"):
                out.append({"lesson_id": str(entry["lesson_id"]), "version": version, "item_id": str(item["item_id"])})
    return out


def top_band(snapshot: dict[str, Any], audience: str) -> str | None:
    """Верхняя полоса core-уроков курса для аудитории (спринт 10: последняя полоса пары)."""
    found = [str(e.get("level")) for e in snapshot.get("lessons") or []
             if e.get("kind") == "core" and audience in (e.get("audience") or []) and e.get("level") in BANDS]
    return max(found, key=BANDS.index) if found else None


def checkable(snapshot: dict[str, Any], band: str, audience: str) -> bool:
    """Полоса ниже верхней полосы core-уроков аудитории — проверка что-то засчитывает."""
    top = top_band(snapshot, audience)
    return top is not None and band in BANDS and BANDS.index(band) < BANDS.index(top)


def pick(seed: str, items: list[dict[str, Any]], total: int = ITEMS) -> list[dict[str, Any]]:
    """Равномерно по урокам: уроки и задания урока — в порядке sha256(seed), по одному заданию от урока по кругу;
    порядок показа — тоже по seed."""
    by_lesson: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        by_lesson.setdefault(it["lesson_id"], []).append(it)
    lessons = seeded_order(seed, "check:lessons", list(by_lesson), key=str)
    queues = {lid: seeded_order(seed, f"check:{lid}", by_lesson[lid], key=lambda x: str(x["item_id"]))
              for lid in lessons}
    chosen: list[dict[str, Any]] = []
    while len(chosen) < total and any(queues.values()):
        for lid in lessons:
            if queues[lid] and len(chosen) < total:
                chosen.append(queues[lid].pop(0))
    return seeded_order(seed, "check:order", chosen, key=lambda x: f"{x['lesson_id']}:{x['item_id']}")


# ---------------------------------------------------------------- попытки


async def last_attempt(db: AsyncSession, user_id: uuid.UUID, pair_id: str, band: str) -> LevelCheckAttempt | None:
    return (await db.execute(
        select(LevelCheckAttempt).where(LevelCheckAttempt.user_id == user_id, LevelCheckAttempt.pair_id == pair_id,
                                        LevelCheckAttempt.band == band)
        .order_by(LevelCheckAttempt.started_at.desc()).limit(1))).scalar_one_or_none()


def next_attempt_at(attempt: LevelCheckAttempt) -> datetime:
    return attempt.started_at + timedelta(hours=ATTEMPT_HOURS)


def blocked_until(attempt: LevelCheckAttempt | None, now: datetime) -> datetime | None:
    if attempt is None:
        return None
    at = next_attempt_at(attempt)
    return at if at > now else None


def record_attempt(db: AsyncSession, s: Session, band: str, total: int) -> None:
    db.add(LevelCheckAttempt(session_id=s.session_id, user_id=s.user_id, pair_id=s.pair_id, band=band,
                             audience=s.audience, status="active", total=total, correct=None, passed=None,
                             started_at=s.created_at, finished_at=None))


# ---------------------------------------------------------------- итог


def passed(correct: int, total: int) -> bool:
    return total > 0 and correct * 100 >= PASS_PERCENT * total


async def result_of(db: AsyncSession, s: Session, b: Bundle) -> dict[str, Any]:
    """LevelCheckResult по шагам сессии: проверка кодом по ключам зафиксированных версий уроков."""
    steps = (await db.execute(select(Step).where(Step.session_id == s.session_id).order_by(Step.seq))
             ).scalars().all()
    checks = [st for st in steps if (st.ref or {}).get("src") == "level_check"]
    total = max(1, sum(1 for st in checks))
    correct = sum(1 for st in checks if st.result == "correct")
    mistakes = []
    for st in checks:
        if st.result == "correct":
            continue
        lesson = b.retrieval.get((str(st.ref["key"]), int(st.ref["version"])))
        item = find_control_item(lesson, str(st.ref["item_id"])) if lesson is not None else None
        answer = st.answer if isinstance(st.answer, dict) else {}
        value = None if answer.get("dont_know") else answer.get("answer")
        view = st.payload.get("item") or {}
        lang = str(view.get("lang") or "en")
        mistake = {"item_id": str(view.get("item_id") or st.ref["item_id"]),
                   "prompt_en": str(view.get("prompt_en") or ""),
                   "your_answer": answer_text(list(view.get("options") or []), value, lang),
                   "correct_answer": (correct_text(item, lang) if item is not None else None) or ""}
        if lang == "zh":  # спринт 10: пиньинь задания (у английского поля нет)
            mistake["prompt_pinyin"] = view.get("prompt_pinyin")
        mistakes.append(mistake)
    attempt = await db.get(LevelCheckAttempt, s.session_id)
    started = attempt.started_at if attempt is not None else s.created_at
    return {"session_id": str(s.session_id), "band": str(s.level), "correct": correct, "total": total,
            "passed": passed(correct, total), "mistakes": mistakes,
            "next_attempt_at": iso(started + timedelta(hours=ATTEMPT_HOURS))}


async def complete(db: AsyncSession, s: Session, b: Bundle, now: datetime, settings: Settings) -> dict[str, Any]:
    """Шаг done → completed: итог в summary, попытка закрыта, событие для learning-plan (засчитанный уровень)."""
    result = await result_of(db, s, b)
    s.summary = {"skills": [], "key_words": [], "can_review": False, "level_check": result}
    await machine.finish(db, s, now, settings)
    attempt = await db.get(LevelCheckAttempt, s.session_id)
    if attempt is not None:
        attempt.status, attempt.correct, attempt.passed = "completed", result["correct"], result["passed"]
        attempt.total = result["total"]
        attempt.finished_at = now
    await emit(db, COMPLETED_EVENT, {
        "user_id": str(s.user_id), "pair_id": s.pair_id, "session_id": str(s.session_id), "band": str(s.level),
        "correct": result["correct"], "total": result["total"], "passed": result["passed"],
        "finished_at": iso(now)}, producer=PRODUCER)
    return result


def stored_result(s: Session) -> dict[str, Any] | None:
    found = (s.summary or {}).get("level_check")
    return dict(found) if isinstance(found, dict) else None


async def close_attempt(db: AsyncSession, s: Session, status: str, now: datetime) -> None:
    """Сессия проверки отменена, истекла или не может продолжиться — попытка закрывается (24 ч считаются от старта)."""
    attempt = await db.get(LevelCheckAttempt, s.session_id)
    if attempt is not None and attempt.status == "active":
        attempt.status = status
        attempt.finished_at = now


# ---------------------------------------------------------------- админка


async def stats(db: AsyncSession, *, since: datetime, until: datetime) -> list[dict[str, Any]]:
    """LevelCheckStats.levels: по уровням — начато, завершено, засчитано, средняя доля верных завершённых."""
    rows = (await db.execute(
        select(LevelCheckAttempt.band, func.count(), func.count().filter(LevelCheckAttempt.status == "completed"),
               func.count().filter(LevelCheckAttempt.passed.is_(True)),
               func.avg(100.0 * LevelCheckAttempt.correct / LevelCheckAttempt.total)
               .filter(LevelCheckAttempt.status == "completed"))
        .where(LevelCheckAttempt.started_at >= since, LevelCheckAttempt.started_at <= until)
        .group_by(LevelCheckAttempt.band))).all()
    found = {str(band): (int(n), int(done), int(ok), avg) for band, n, done, ok, avg in rows}
    out = []
    for band in BANDS:
        if band not in found:
            continue
        n, done, ok, avg = found[band]
        out.append({"band": band, "attempts": n, "finished": done, "passed": ok,
                    "avg_score_pct": round(float(avg), 1) if avg is not None else None})
    return out
