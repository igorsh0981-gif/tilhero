"""Вызов агента для доменов: `POST /internal/v1/agents/{agent_id}/invoke` (lessons, assessment, memory; INTERNAL_API
§1.2, спринт 5 §1.7); `GET /internal/v1/status` — доступны ли ИИ и оценка произношения (аварийная остановка,
готовность провайдеров, для речи — ещё месячный потолок).

Вызывающий и вид запроса (защита в глубину, спринт 5): memory — только `teaching_coach` с `request: gloss_word`
(перевод слова, которое memory проверила в опубликованном контенте через catalog); lessons и assessment — все
LLM-агенты, кроме `gloss_word` (иначе в «перевод слова» мог бы попасть произвольный текст ученика, а gloss_word
разрешён детям). Нарушение → 403 CALLER_NOT_ALLOWED {agent_id, request}.

Спринт 7 (INTERNAL_API §4): `cooperative_lesson_coach` — только lessons и только `session_kind: pair` с
`session_id = context.room_id` (парная комната; иначе 403 CALLER_NOT_ALLOWED / 422 CONTEXT_INVALID); вид `pair` — только
у коуча; вид `duel` — дуэль без ИИ: вызов агента в ней → 422 CONTEXT_INVALID.

Ответ всегда AgentInvokeResult со статусом 200 (`ok | unavailable | refused`) — вызывающий продолжает без ИИ при
unavailable/refused. 404 — агент не найден или не `llm`+`active`; 422 — контекст не по ai.ts; 401 — в токене нет
ученика (`sub`); 403 — user_id тела не совпадает с учеником токена (`sub` или `lrn`).

Аудитория (спринт 9, бэклог QA спринта 4): режим — из токена вызывающего: claim `seg` (сегмент ученика, который
кладут lessons, assessment и memory) и детский профиль по claims (`lrn` ≠ `sub`, `age_band` 6–13 → kids). Поле тела
`audience` — для совместимости: при расхождении с токеном — 400 AUDIENCE_MISMATCH; токен без сегмента (вызывающий
старой версии) — по телу (ревью R1-07: раньше детский режим держался только на теле и проверках lessons/assessment).

Спринт 10 (INTERNAL_API §6, ai.ts «Спринт 10»): выбор агента по языку — `context.target_language: "zh"` у
`conversation_partner`, `teaching_coach`, `independent_evaluator` → вызывается `<agent_id>_zh` (политика вызывающих,
контекст, учёт и результат — его); прямой вызов `*_zh` — только с "zh", английского агента — только с "en" (422
CONTEXT_INVALID). Отпечаток идемпотентности — по пути и телу запроса, как раньше. Спринт 11 (INTERNAL_API §7): так же
`target_language: "uz"` → `<agent_id>_uz` (словарь агентов по языку `contracts.LANG_AGENTS`); прямой вызов `*_uz` —
только с "uz", `explain_locale` коуча узбекского — только "ru" (422 CONTEXT_INVALID).

Дедлайн вызывающего (`deadline_ms`, ревью R1-03) отсчитывается от приёма запроса. Повтор request_id ≤ 24 ч —
сохранённый результат (Redis); дубль, пришедший во время первого вызова, ждёт его результат (опрос 200 мс, не дольше
дедлайна вызывающего и 25 с) и получает его как повтор (`idempotent-replay: true`); не дождался — 409
IDEMPOTENCY_IN_PROGRESS (ревью R1-04).
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any, Final, Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from redis.exceptions import RedisError

from tilhero_ai_gateway.api.common import (
    InvokeCache,
    audience_of,
    check_user,
    deps_of,
    invoke_auth,
    settings_of,
    speech_deps_of,
)
from tilhero_ai_gateway.contracts import (
    COACH_AGENT,
    NO_AI_SESSION_KINDS,
    PAIR_SESSION,
    AiSessionKind,
    AudienceSegment,
    request_kind,
    route_agent,
    validate_context,
)
from tilhero_ai_gateway.domain import costs, degradation
from tilhero_ai_gateway.domain.invoke import InvokeRequest, invoke
from tilhero_ai_gateway.domain.speech import speech_available
from tilhero_ai_gateway.models import AgentRow
from tilhero_common.errors import forbidden, not_found, unprocessable
from tilhero_common.internal_auth import Principal
from tilhero_common.redis_tools import fingerprint

router = APIRouter(prefix="/internal/v1", tags=["internal"])
log = logging.getLogger("tilhero.ai_gateway.internal")
PENDING_TTL = 150  # три попытки по ≤ 30 с + запас
DUPLICATE_WAIT_MAX_S: Final = 25.0  # дубль ждёт результат первого вызова не дольше (и не дольше дедлайна)
DUPLICATE_WAIT_MARGIN_S: Final = 0.25  # ответ 409 должен успеть дойти до вызывающего до его дедлайна


class InvokeIn(BaseModel):
    """AgentInvokeRequest (ai.ts)."""

    model_config = ConfigDict(extra="forbid")

    request_id: uuid.UUID
    session_id: uuid.UUID
    session_kind: AiSessionKind
    user_id: uuid.UUID
    # для совместимости (спринт 9): сегмент — claim `seg` токена; поле, если есть, обязано с ним совпадать (иначе 400)
    audience: AudienceSegment | None = None
    locale: Literal["ru", "uz"]
    context: dict[str, Any]
    # сколько вызывающий готов ждать с момента отправки, мс (ai.ts AgentInvokeRequest.deadline_ms)
    deadline_ms: int | None = Field(default=None, ge=1000, le=60_000)


# Вызывающий → (agent_id, вид запроса) допустимые; None в виде — основной контракт агента
MEMORY_REQUESTS: Final = frozenset({("teaching_coach", "gloss_word")})


# Агент → единственный допустимый вызывающий (спринт 7: коуч парного урока — только lessons)
AGENT_CALLERS: Final = {COACH_AGENT: "lessons"}


def _check_caller(caller: str, agent_id: str, context: Any) -> None:
    kind = request_kind(agent_id, context)
    allowed = (agent_id, kind) in MEMORY_REQUESTS if caller == "memory" else kind is None
    if agent_id in AGENT_CALLERS and caller != AGENT_CALLERS[agent_id]:
        allowed = False
    if not allowed:
        raise forbidden("CALLER_NOT_ALLOWED", "Вызывающему недоступен этот агент или вид запроса",
                        {"agent_id": agent_id[:64], "request": kind})


def _check_session(agent_id: str, body: InvokeIn, context: dict[str, Any]) -> None:
    """Вид сессии и агент согласованы (спринт 7): pair ⇔ коуч парного урока (session_id = room_id контекста); в
    дуэли ИИ не вызывается."""
    errors: list[dict[str, str]] = []
    if body.session_kind in NO_AI_SESSION_KINDS:
        errors.append({"path": "session_kind", "message": "в дуэли ИИ не вызывается"})
    elif (agent_id == COACH_AGENT) != (body.session_kind == PAIR_SESSION):
        errors.append({"path": "session_kind", "message": "pair — только у cooperative_lesson_coach, и наоборот"})
    elif agent_id == COACH_AGENT and str(context.get("room_id")) != str(body.session_id):
        errors.append({"path": "context.room_id", "message": "room_id контекста ≠ session_id вызова"})
    if errors:
        raise unprocessable("CONTEXT_INVALID", "Контекст агента не соответствует контракту", {"errors": errors})


@router.post("/agents/{agent_id}/invoke",
             responses={404: {"description": "AGENT_NOT_FOUND | AGENT_NOT_ACTIVE"},
                        400: {"description": "AUDIENCE_MISMATCH {token, request}"},
                        422: {"description": "CONTEXT_INVALID {errors} | IDEMPOTENCY_KEY_REUSED | AUDIENCE_REQUIRED"},
                        409: {"description": "IDEMPOTENCY_IN_PROGRESS"}})
async def invoke_agent(agent_id: str, body: InvokeIn, request: Request,
                       principal: Principal = Depends(invoke_auth)) -> JSONResponse:
    received = time.monotonic()
    deadline = received + body.deadline_ms / 1000 if body.deadline_ms is not None else None
    check_user(principal, body.user_id)
    audience = audience_of(principal, body.audience)
    deps = deps_of(request)
    rt = deps.rt
    # спринт 10 / 11: агент вызова — по языку контекста (target_language zh / uz → <agent_id>_zh / <agent_id>_uz)
    target = route_agent(agent_id[:64], body.context)
    async with rt.transaction() as s:
        agent = await s.get(AgentRow, agent_id[:64])
        if agent is not None and target != agent.agent_id:
            agent = await s.get(AgentRow, target)
    if agent is None:
        raise not_found("AGENT_NOT_FOUND", "Агент не найден")
    if agent.implementation != "llm" or agent.availability != "active":
        raise not_found("AGENT_NOT_ACTIVE", "Агент не вызывается через ai-gateway")
    _check_caller(principal.issuer, target, body.context)
    context, errors = validate_context(target, body.context)
    if context is None:
        raise unprocessable("CONTEXT_INVALID", "Контекст агента не соответствует контракту", {"errors": errors})
    _check_session(target, body, context)
    req = InvokeRequest(agent_id=target, request_id=body.request_id, session_id=body.session_id,
                        session_kind=body.session_kind, user_id=body.user_id, audience=audience, locale=body.locale,
                        context=context, deadline=deadline)
    cache: InvokeCache | None = None
    caller = principal.issuer
    request_key = str(body.request_id)
    # дедлайн — свойство доставки, а не запроса: повтор с другим deadline_ms — тот же вызов
    fp = fingerprint({"agent_id": agent_id, "body": body.model_dump(mode="json", exclude={"deadline_ms"}),
                      "audience": audience})
    if rt.redis is not None:
        conf = settings_of(rt)
        cache = InvokeCache(rt.redis, conf.cache_namespace, conf.invoke_cache_ttl_seconds, PENDING_TTL)
        wait_until = received + DUPLICATE_WAIT_MAX_S
        if deadline is not None:
            wait_until = min(wait_until, deadline - DUPLICATE_WAIT_MARGIN_S)
        try:
            replay = await cache.begin(caller, request_key, fp, wait_until=wait_until)
        except RedisError:
            log.warning("invoke cache unavailable, executing without idempotency")
            cache, replay = None, None
        if replay is not None:
            return JSONResponse(replay, headers={"idempotent-replay": "true"})
    try:
        result = await invoke(deps, req, caller=caller)
    except BaseException:
        if cache is not None:
            try:
                await cache.abort(caller, request_key)
            except RedisError:
                log.warning("invoke cache abort failed")
        raise
    if cache is not None:
        try:
            await cache.complete(caller, request_key, fp, result, str(body.user_id))
        except RedisError:
            log.warning("invoke cache complete failed")
    return JSONResponse(result)


@router.get("/status")
async def ai_status(request: Request, principal: Principal = Depends(invoke_auth)) -> dict[str, Any]:
    """AiStatus {ai_available, speech_available, level, free_available, paid_available}. ai_available: ИИ включён
    (нет аварийной остановки) и провайдер готов (ключ задан или fake) — lessons спрашивает при старте занятия:
    недоступен → режим «варианты» сразу (INTERNAL_API §2.1); лимиты бюджета не учитываются — они проверяются на каждом
    вызове. speech_available (спринт 5, memory перед оценкой произношения): нет аварийной остановки, ключ и регион Azure
    заданы (или fake), модель речи включена, месячный потолок не превышен, уровень не off (спринт 8).
    Спринт 8 (INTERNAL_API §7): level — действующий уровень деградации (смена — записывается); free_available — ИИ
    ученику без подписки (provider готов, normal | economy); paid_available — подписчику (+ paid_only): lessons при
    старте урока с удержанием billing (§5)."""
    deps = deps_of(request)
    speech = speech_deps_of(request)
    async with deps.rt.transaction() as s:
        budget = await costs.get_budget(s)
        level = await degradation.sync(s, deps.clock(), paywall=deps.settings.paywall_enabled, budget=budget)
        speech_ok = await speech_available(s, speech.provider, speech.clock())
        ai_ok = bool(budget.ai_enabled and deps.provider.ready())
    return {"ai_available": ai_ok, "speech_available": speech_ok, "level": level.level,
            "free_available": ai_ok and level.free_available(), "paid_available": ai_ok and level.paid_available()}
