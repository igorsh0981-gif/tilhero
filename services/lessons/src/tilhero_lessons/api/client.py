"""API ученика (Mini App → telegram-bff → lessons), INTERNAL_API §2.4, формы bff.ts «Спринт 4»; чтение — INTERNAL_API
спринта 5 §4 (bff.ts «Спринт 5», ReadingView / ReadingCard).

Ученик — `lrn` внутреннего токена, аккаунт — `sub` (никогда из пути или тела): чужая сессия — 404. Ключи ответов
наружу не уходят; правильность проверки без подсказок не показывается до итогов.
"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Path, Query
from fastapi.responses import JSONResponse

from tilhero_common.errors import not_found
from tilhero_lessons.api.common import (
    CONTENT_ID,
    audience_param,
    idempotency_key,
    learner_ctx,
    locale_param,
    pair_param,
    reader_ctx,
)
from tilhero_lessons.domain import checks, difficulty, year
from tilhero_lessons.domain import sessions as svc
from tilhero_lessons.domain.common import IdempotencyReused
from tilhero_lessons.domain.sessions import Ctx
from tilhero_lessons.schemas import DifficultyIn, LevelCheckIn, StepAnswerIn, TooHardIn

router = APIRouter(prefix="/internal/v1", tags=["client"])

def _content_id() -> Any:
    # новый объект Path на каждый параметр: FastAPI дописывает в него имя параметра (lesson_id / scenario_id / …)
    return Path(min_length=2, max_length=64, pattern=CONTENT_ID)


def _step_id() -> Any:
    return Path(min_length=2, max_length=8, pattern=r"^s[0-9]{1,6}$")

_COMMON: dict[int | str, dict[str, Any]] = {
    404: {"description": "SESSION_NOT_FOUND"},
    409: {"description": "SESSION_STATE {status}"},
    410: {"description": "USER_DELETED"},
    503: {"description": "CATALOG_UNAVAILABLE"},
}
_START: dict[int | str, dict[str, Any]] = {
    200: {"description": "повтор с тем же Idempotency-Key (Idempotent-Replayed: true)"},
    404: {"description": "LESSON_NOT_AVAILABLE | NO_EXERCISES"},
    409: {"description": "SESSION_ACTIVE {session_id, kind, title} | PAIR_NOT_AVAILABLE {pair_id} | "
                         "SCENARIO_PAIR_MISMATCH {scenario_pair_id, pair_id} (спринт 10: сценарий другой пары)"},
    410: {"description": "USER_DELETED"},
    422: {"description": "IDEMPOTENCY_KEY_REUSED | IDEMPOTENCY_KEY_INVALID | VALIDATION_ERROR"},
    503: {"description": "CATALOG_UNAVAILABLE"},
}


async def _started(ctx: Ctx, start: Any) -> JSONResponse:
    try:
        s, replayed = await start
    except IdempotencyReused:
        raise svc.idempotency_reused() from None
    body = svc.session_view(s, ctx.settings)
    if replayed:
        return JSONResponse(body, status_code=200, headers={"Idempotent-Replayed": "true"})
    return JSONResponse(body, status_code=201)


@router.get("/lessons/{lesson_id}/card", responses={404: {"description": "LESSON_NOT_AVAILABLE"},
                                                   410: {"description": "USER_DELETED"},
                                                   503: {"description": "CATALOG_UNAVAILABLE"}})
async def lesson_card(lesson_id: str = _content_id(), pair_id: str = Depends(pair_param),
                      audience: str | None = Depends(audience_param),
                      ctx: Ctx = Depends(learner_ctx)) -> dict[str, Any]:
    """LessonCardDetail."""
    return await svc.card(ctx, lesson_id, pair_id, audience)


@router.post("/lessons/{lesson_id}/sessions", status_code=201, responses=_START)
async def start_lesson(lesson_id: str = _content_id(), pair_id: str = Depends(pair_param),
                       audience: str | None = Depends(audience_param), locale: str = Depends(locale_param),
                       key: str | None = Header(default=None, alias="Idempotency-Key"),
                       ctx: Ctx = Depends(learner_ctx)) -> JSONResponse:
    """→ LessonSession (ready). Первый GET …/current переводит в in_progress."""
    return await _started(ctx, svc.start_lesson(ctx, lesson_id, pair_id, audience, locale, idempotency_key(key)))


@router.post("/scenarios/{scenario_id}/sessions", status_code=201, responses=_START)
async def start_scenario(scenario_id: str = _content_id(), pair_id: str = Depends(pair_param),
                         audience: str | None = Depends(audience_param), locale: str = Depends(locale_param),
                         key: str | None = Header(default=None, alias="Idempotency-Key"),
                         ctx: Ctx = Depends(learner_ctx)) -> JSONResponse:
    return await _started(ctx, svc.start_scenario(ctx, scenario_id, pair_id, audience, locale,
                                                  idempotency_key(key)))


@router.post("/media/{asset_id}/sessions", status_code=201, responses=_START)
async def start_media(asset_id: str = _content_id(), pair_id: str = Depends(pair_param),
                      audience: str | None = Depends(audience_param), locale: str = Depends(locale_param),
                      key: str | None = Header(default=None, alias="Idempotency-Key"),
                      ctx: Ctx = Depends(learner_ctx)) -> JSONResponse:
    return await _started(ctx, svc.start_media(ctx, asset_id, pair_id, audience, locale, idempotency_key(key)))


@router.post("/readings/{reading_id}/sessions", status_code=201,
             responses={**_START, 404: {"description": "READING_NOT_AVAILABLE — не опубликован или не для "
                                                      "аудитории ученика (ребёнку — только детские тексты)"}})
async def start_reading(reading_id: str = _content_id(), pair_id: str = Depends(pair_param),
                        audience: str | None = Depends(audience_param), locale: str = Depends(locale_param),
                        key: str | None = Header(default=None, alias="Idempotency-Key"),
                        ctx: Ctx = Depends(learner_ctx)) -> JSONResponse:
    """Практика «Чтение» (спринт 5) → LessonSession kind reading (ready): текст → вопросы → итоги (practice_only)."""
    return await _started(ctx, svc.start_reading(ctx, reading_id, pair_id, audience, locale, idempotency_key(key)))


@router.get("/reading-results", responses={410: {"description": "USER_DELETED"},
                                           422: {"description": "VALIDATION_ERROR"}})
async def reading_results(ids: str = Query(min_length=2, max_length=3300,
                                           pattern=r"^[a-z0-9][a-z0-9._-]{1,63}(,[a-z0-9][a-z0-9._-]{1,63}){0,49}$",
                                           description="id текстов через запятую, ≤ 50"),
                          ctx: Ctx = Depends(learner_ctx)) -> dict[str, Any]:
    """{items: [{reading_id, correct, total, finished_at}]} — последний результат чтения ученика по каждому тексту
    (ReadingCard.last_result); тексты без завершённой сессии с оценкой — не в ответе."""
    return await svc.reading_results(ctx, ids.split(","))


@router.post("/sessions/{session_id}/review", status_code=201,
             responses={**_START, 409: {"description": "SESSION_ACTIVE | NOTHING_TO_REVIEW"}})
async def start_review(session_id: uuid.UUID, locale: str = Depends(locale_param),
                       key: str | None = Header(default=None, alias="Idempotency-Key"),
                       ctx: Ctx = Depends(learner_ctx)) -> JSONResponse:
    """Повтор заданий с ошибками из итогов — без влияния на освоение (practice_only)."""
    return await _started(ctx, svc.start_review(ctx, session_id, locale, idempotency_key(key)))


@router.post("/sessions/{session_id}/fix", status_code=201,
             responses={**_START, 404: {"description": "SESSION_NOT_FOUND"},
                        409: {"description": "SESSION_ACTIVE | NOTHING_TO_REVIEW (check.can_fix = false)"}})
async def start_fix(session_id: uuid.UUID, locale: str = Depends(locale_param),
                    key: str | None = Header(default=None, alias="Idempotency-Key"),
                    ctx: Ctx = Depends(learner_ctx)) -> JSONResponse:
    """Спринт 11 · поток R: «Исправить ошибки» — неверные задания «Проверки урока» ещё раз, правильность сразу, без
    новой оценки → LessonSession kind review (ready); итог — LessonSummary.check с mode fix."""
    return await _started(ctx, svc.start_fix(ctx, session_id, locale, idempotency_key(key)))


@router.get("/sessions/active", responses={410: {"description": "USER_DELETED"}})
async def active_session(ctx: Ctx = Depends(learner_ctx)) -> dict[str, Any]:
    """{session: LessonSession | null} — незавершённая сессия ученика."""
    return {"session": await svc.active(ctx)}


@router.get("/sessions", responses={400: {"description": "INVALID_CURSOR"}, 410: {"description": "USER_DELETED"}})
async def history(kind: Literal["lesson", "scenario", "media", "review", "reading"] | None = Query(default=None),
                  cursor: str | None = Query(default=None, max_length=300),
                  limit: int = Query(default=20, ge=1, le=100), ctx: Ctx = Depends(learner_ctx)) -> dict[str, Any]:
    """Page<LessonHistoryItem> — свои занятия, новые первыми."""
    return await svc.history(ctx, kind, cursor, limit)


@router.get("/sessions/{session_id}", responses=_COMMON)
async def get_session(session_id: uuid.UUID, ctx: Ctx = Depends(learner_ctx)) -> dict[str, Any]:
    return await svc.view(ctx, session_id)


@router.get("/sessions/{session_id}/current", responses=_COMMON)
async def get_current(session_id: uuid.UUID, ctx: Ctx = Depends(learner_ctx)) -> dict[str, Any]:
    """LessonStep — текущий шаг (ready → in_progress; paused → авто-продолжение)."""
    return await svc.current(ctx, session_id)


@router.post("/sessions/{session_id}/steps/{step_id}",
             responses={**_COMMON, 403: {"description": "KIDS_NOT_ALLOWED"},
                        409: {"description": "STEP_NOT_CURRENT {current_step_id} | SESSION_STATE | "
                                             "FREE_TEXT_NOT_ALLOWED | AI_BUSY (та же реплика ещё обрабатывается "
                                             "ИИ — повторить через 2 с; сессия не изменена)"},
                        422: {"description": "ANSWER_INVALID {field} | VALIDATION_ERROR"}})
async def post_answer(body: StepAnswerIn, session_id: uuid.UUID, step_id: str = _step_id(),
                      ctx: Ctx = Depends(learner_ctx)) -> dict[str, Any]:
    """StepAnswer → StepResult (повтор того же ответа — тот же результат)."""
    return await svc.answer(ctx, session_id, step_id, body.model_dump())


@router.post("/sessions/{session_id}/steps/{step_id}/hint",
             responses={**_COMMON, 409: {"description": "HINTS_NOT_ALLOWED | STEP_NOT_CURRENT | SESSION_STATE"}})
async def post_hint(session_id: uuid.UUID, step_id: str = _step_id(),
                    ctx: Ctx = Depends(learner_ctx)) -> dict[str, Any]:
    """{hint: Localized} — подсказка отмечается; на проверке без подсказок — 409."""
    return await svc.hint(ctx, session_id, step_id)


@router.post("/sessions/{session_id}/simpler",
             responses={**_COMMON, 409: {"description": "SIMPLER_NOT_AVAILABLE | SESSION_STATE | AI_BUSY"},
                        422: {"description": "IDEMPOTENCY_KEY_INVALID"}})
async def post_simpler(session_id: uuid.UUID, ctx: Ctx = Depends(learner_ctx),
                      locale: str | None = Query(default=None, pattern="^(ru|uz)$",
                                                 description="язык объяснения; по умолчанию — язык сессии"),
                      key: str | None = Header(default=None, alias="Idempotency-Key",
                                               description="необязателен (спринт 9): повтор с тем же ключом — "
                                                           "тот же ответ без нового вызова ИИ")
                      ) -> dict[str, Any]:
    """SimplerExplanation — позиция урока не меняется."""
    return await svc.simpler(ctx, session_id, locale, idempotency_key(key) if key is not None else None)


@router.post("/sessions/{session_id}/roleplay/retry",
             responses={**_COMMON, 409: {"description": "RETRY_NOT_AVAILABLE | SESSION_STATE"}})
async def post_retry(session_id: uuid.UUID, ctx: Ctx = Depends(learner_ctx)) -> dict[str, Any]:
    """LessonStep — одна повторная попытка после исхода fail с ближайшей точки восстановления."""
    return await svc.retry(ctx, session_id)


@router.post("/sessions/{session_id}/pause", responses=_COMMON)
async def post_pause(session_id: uuid.UUID, ctx: Ctx = Depends(learner_ctx)) -> dict[str, Any]:
    return await svc.pause(ctx, session_id)


@router.post("/sessions/{session_id}/resume", responses=_COMMON)
async def post_resume(session_id: uuid.UUID, ctx: Ctx = Depends(learner_ctx)) -> dict[str, Any]:
    return await svc.resume(ctx, session_id)


@router.post("/sessions/{session_id}/cancel", responses=_COMMON)
async def post_cancel(session_id: uuid.UUID, ctx: Ctx = Depends(learner_ctx)) -> dict[str, Any]:
    return await svc.cancel(ctx, session_id)


@router.post("/sessions/{session_id}/finish",
             responses={**_COMMON, 409: {"description": "STEP_NOT_CURRENT — не все шаги пройдены | SESSION_STATE"}})
async def post_finish(session_id: uuid.UUID, ctx: Ctx = Depends(learner_ctx)) -> dict[str, Any]:
    """LessonSummary (повтор — тот же итог, без новых событий)."""
    return await svc.finish(ctx, session_id)


@router.get("/sessions/{session_id}/summary", responses=_COMMON)
async def get_summary(session_id: uuid.UUID, ctx: Ctx = Depends(learner_ctx)) -> dict[str, Any]:
    return await svc.summary(ctx, session_id)


# ---------------------------------------------------------------- спринт 9 (INTERNAL_API §2.1, §2.3, §2.4)


@router.get("/lessons/parts", responses={410: {"description": "USER_DELETED"},
                                         422: {"description": "VALIDATION_ERROR"},
                                         503: {"description": "CATALOG_UNAVAILABLE"}})
async def lesson_parts(ids: str = Query(min_length=2, max_length=3300,
                                        pattern=r"^[a-z0-9][a-z0-9._-]{1,63}(,[a-z0-9][a-z0-9._-]{1,63}){0,49}$",
                                        description="id уроков через запятую, ≤ 50"),
                       pair_id: str = Depends(pair_param), ctx: Ctx = Depends(reader_ctx)) -> dict[str, Any]:
    """{items: LessonPartsInfo[]} — части короткого урока с минутами (для карточек списков); неопубликованных нет."""
    return await svc.lesson_parts(ctx, ids.split(","), pair_id)


@router.post("/sessions/{session_id}/too-hard",
             responses={**_COMMON, 409: {"description": "SESSION_STATE {status, kind} — не урок или урок завершён"}})
async def post_too_hard(session_id: uuid.UUID, body: TooHardIn | None = None,
                        ctx: Ctx = Depends(learner_ctx)) -> dict[str, Any]:
    """LessonTooHard: лёгкий режим до конца сессии, ролевая игра — только варианты; повтор — тот же ответ."""
    return await difficulty.too_hard(ctx, session_id, body.reason if body is not None else None)


@router.post("/sessions/{session_id}/difficulty",
             responses={**_COMMON, 409: {"description": "SESSION_STATE (урок не завершён) | DIFFICULTY_ALREADY_SET "
                                                       "{rating}"}})
async def post_difficulty(body: DifficultyIn, session_id: uuid.UUID,
                          ctx: Ctx = Depends(learner_ctx)) -> dict[str, Any]:
    """LessonDifficulty — «Как вам урок?» один раз (повтор с тем же rating — тот же ответ)."""
    return await difficulty.rate(ctx, session_id, body.rating)


@router.post("/level-checks", status_code=201,
             responses={**_START, 409: {"description": "SESSION_ACTIVE | LEVEL_CHECK_TOO_SOON {band, next_attempt_at} "
                                                       "| LEVEL_CHECK_NOT_AVAILABLE {band, items} | "
                                                       "PAIR_NOT_AVAILABLE"}})
async def start_level_check(body: LevelCheckIn, pair_id: str = Depends(pair_param),
                            audience: str | None = Depends(audience_param), locale: str = Depends(locale_param),
                            key: str | None = Header(default=None, alias="Idempotency-Key"),
                            ctx: Ctx = Depends(learner_ctx)) -> JSONResponse:
    """→ LessonSession kind level_check (ready): 10 заданий уровня без подсказок и ИИ; итог — POST …/finish."""
    return await _started(ctx, checks.start(ctx, body.band, pair_id, audience, locale, idempotency_key(key)))


@router.get("/level-checks/status", responses={410: {"description": "USER_DELETED"},
                                               503: {"description": "CATALOG_UNAVAILABLE"}})
async def level_check_status(band: Literal["A0", "A1", "A2", "B1", "B2"] = Query(),
                             pair_id: str = Depends(pair_param), audience: str | None = Depends(audience_param),
                             ctx: Ctx = Depends(reader_ctx)) -> dict[str, Any]:
    """LevelCheckStatus: можно ли начать, время следующей попытки (24 ч от старта прошлой), последний итог."""
    return await checks.status(ctx, band, pair_id, audience)


@router.get("/year/{year_n}", responses={404: {"description": "YEAR_NOT_AVAILABLE"},
                                         410: {"description": "USER_DELETED"}})
async def year_summary(year_n: int = Path(ge=year.YEAR_MIN, le=2100), ctx: Ctx = Depends(reader_ctx)) -> dict[str, Any]:
    """LessonsYear — итоги года ученика («Итоги года» Mini App): завершённые занятия по видам, минуты, пары. Год — по
    часам Ташкента; будущий год — 404 YEAR_NOT_AVAILABLE."""
    if year_n > ctx.now.astimezone(year.YEAR_TZ).year:
        raise not_found("YEAR_NOT_AVAILABLE", "Итоги этого года ещё не готовы")
    return await year.summary(ctx, year_n)
