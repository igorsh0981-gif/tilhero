"""API для сервисов и BFF (INTERNAL_API §1.4 спринта 3 и §4 спринта 4, формы — bff.ts), без actor.

- пары и снимок курса — telegram-bff, learning-plan, diagnostics, lessons (снимок кешируется по ETag =
  snapshot_version);
- сценарии и медиатека — telegram-bff и lessons (аудио — только telegram-bff); `audience` обязателен (BFF знает возраст
  ученика): детям 6–13 — только kids. Спринт 10: сценарии — по паре `pair_id` (нет — ru-en), медиа — только английский.
  Защита в глубину: детский профиль по claims (`lrn` ≠ `sub` или `age_band` 6–13) — аудитория kids принудительно,
  что бы ни пришло в `?audience=` (и для аудио без параметра);
- заявки на песни и фильмы — telegram-bff, sub = аккаунт (детский профиль → 403 KIDS_NOT_ALLOWED на создание и чтение);
  заявка по id — ещё notifications (без ссылки и комментария ученика);
- упражнения к медиа без ключей — lessons (выбор упражнений сессии, версии для фиксации);
- версия контента по номеру С КЛЮЧАМИ — lessons и assessment (оценщик берёт ключи только отсюда), memory — только
  lesson, media_asset, reading, scenario (спринт 5) и word_set (спринт 9); тело версии неизменяемо:
  `Cache-Control: private, max-age=31536000, immutable`, ETag = payload_hash (If-None-Match → 304); без номера —
  текущая опубликованная (lessons фиксирует номера при старте сессии): `private, no-cache`;
- тексты для чтения (спринт 5) — telegram-bff и lessons: карточки и текст без ответов на вопросы, детям — только kids;
- словарь курса для memory (спринт 5, §2.3): поиск слова в опубликованной версии и статьи, переводы ИИ, статьи по
  формам; задания проверок удержания навыка (§2.4) — с ключами, только memory;
- наборы слов (спринт 9, §1.2) — memory и telegram-bff: список опубликованных без слов и опубликованная версия набора
  (ETag, If-None-Match → 304); аудитория необязательна, детский профиль по claims — kids принудительно;
- подсказки чтения китайского для озвучки (спринт 10, ревью фронтенда M10-2) — только tts: тексты опубликованного
  контента с авторским пиньинем (слоги по иероглифам), без ключей ответов (ETag, If-None-Match → 304).
Ответы ученику — без ключей ответов и полного графа сценария; медиа — только с действующими сегодня правами.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import JSONResponse

from tilhero_catalog.api.common import (
    MEMORY_VERSION_KINDS,
    IdempotencyKey,
    content_readers,
    course_readers,
    exercise_readers,
    is_child_profile,
    learner_auth,
    memory_auth,
    now_of,
    pairs_readers,
    policy_of,
    request_readers,
    settings_of,
    subject_id,
    tts_auth,
    version_readers,
    word_set_readers,
)
from tilhero_catalog.content import CONTENT_KINDS, ID_PATTERN, AudienceSegment, Band, GoalCode, MediaType, TopicCode
from tilhero_catalog.domain import glossary, languages, learner, readings, requests, tts_hints, word_sets
from tilhero_catalog.schemas import PAIR_PATTERN, AiEntryIn, GlossaryLookupIn, MediaRequestCreateIn
from tilhero_common.app import Runtime, get_runtime
from tilhero_common.errors import forbidden, not_found, unprocessable
from tilhero_common.internal_auth import Principal

router = APIRouter(prefix="/internal/v1", tags=["internal"])

_KEY_RE = re.compile(ID_PATTERN)
IMMUTABLE_CACHE = "private, max-age=31536000, immutable"


def effective_audience(principal: Principal, requested: str) -> str:
    """Детский профиль видит только kids, независимо от запрошенной аудитории (решение по ревью)."""
    return "kids" if is_child_profile(principal) else requested


def optional_audience(principal: Principal, requested: str | None) -> str | None:
    """Аудио: без ?audience= детский профиль всё равно ограничен kids."""
    return "kids" if is_child_profile(principal) else requested


def version_kind(principal: Principal, kind: str) -> str:
    """Вид версии: неизвестный → 404; memory читает только lesson, media_asset, reading, scenario, word_set (иначе
    403)."""
    if kind not in CONTENT_KINDS:
        raise not_found("CONTENT_KIND_UNKNOWN", "Неизвестный вид контента")
    if principal.issuer == "memory" and kind not in MEMORY_VERSION_KINDS:
        raise forbidden("CALLER_NOT_ALLOWED", "Сервис не имеет доступа к этому виду контента",
                        {"caller": "memory", "kind": kind})
    return kind


def version_audience(principal: Principal, requested: str | None) -> str | None:
    """Аудитория версии: memory — ?audience= или детский профиль по claims (kids принудительно); остальным —
    только явный ?audience= (lessons и assessment его не передают — как раньше)."""
    return optional_audience(principal, requested) if principal.issuer == "memory" else requested


def hide_from_kids(payload: dict[str, Any], audience: str | None) -> None:
    """Детям — только детский контент (CONVENTIONS §8): иначе 404, как будто версии нет."""
    if glossary.hidden_for(payload, audience):
        raise not_found("VERSION_NOT_FOUND", "Нет опубликованной версии")


def forbid_child(principal: Principal) -> None:
    if is_child_profile(principal):
        raise forbidden("KIDS_NOT_ALLOWED", "Заявки на песни и фильмы отправляет взрослый из своего профиля")


def _not_modified(if_none_match: str | None, etag: str) -> bool:
    return if_none_match is not None and etag in [t.strip() for t in if_none_match.split(",")]


@router.get("/pairs")
async def pairs(_: Principal = Depends(pairs_readers), rt: Runtime = Depends(get_runtime)) -> dict:
    """{items: PairDirectoryItem[]} — кроме archived; неопубликованные ученик видит «скоро». Спринт 10: с `audiences`
    (null — всем); читает и memory (пара → курс, изучаемый язык). Спринт 11 (§3.6): с голосом пары `voice`
    (server | device | null) и локалями контента `ui_locales` (ru-uz — ["ru"])."""
    async with rt.transaction() as session:
        return {"items": await languages.pair_directory(session)}


@router.get("/courses/{course_id}/snapshot", responses={304: {"description": "If-None-Match совпал"},
                                                         404: {"description": "COURSE_NOT_FOUND"}})
async def course_snapshot(course_id: str, _: Principal = Depends(course_readers), rt: Runtime = Depends(get_runtime),
                          if_none_match: str | None = Header(default=None, alias="If-None-Match",
                                                             max_length=200)) -> Response:
    """CourseSnapshot: опубликованные курс, модули, уроки (без ключей ответов), навыки; ETag = snapshot_version."""
    async with rt.transaction() as session:
        snapshot = await learner.course_snapshot(session, course_id[:64])
    etag = f'"{snapshot["snapshot_version"]}"'
    headers = {"ETag": etag, "Cache-Control": "private, no-cache"}
    if if_none_match is not None and etag in [t.strip() for t in if_none_match.split(",")]:
        return Response(status_code=304, headers=headers)
    return JSONResponse(snapshot, headers=headers)


@router.get("/scenarios")
async def scenarios(principal: Principal = Depends(content_readers), rt: Runtime = Depends(get_runtime),
                    audience: AudienceSegment = Query(), goal: GoalCode | None = Query(default=None),
                    level: Band | None = Query(default=None), topic: TopicCode | None = Query(default=None),
                    pair_id: str | None = Query(default=None, pattern=PAIR_PATTERN),
                    limit: int = Query(default=20, ge=1, le=100),
                    cursor: str | None = Query(default=None, max_length=200)) -> dict:
    """Page<ScenarioCard> опубликованных сценариев аудитории ученика и пары (спринт 10; нет pair_id — ru-en)."""
    async with rt.transaction() as session:
        return await learner.scenario_cards(session, audience=effective_audience(principal, audience),
                                            goal=goal, level=level, topic=topic,
                                            cursor=cursor, limit=limit, pair_id=pair_id)


@router.get("/scenarios/{scenario_id}", responses={404: {"description": "SCENARIO_NOT_FOUND"}})
async def scenario(scenario_id: str, principal: Principal = Depends(content_readers),
                   rt: Runtime = Depends(get_runtime),
                   audience: AudienceSegment = Query(),
                   pair_id: str | None = Query(default=None, pattern=PAIR_PATTERN)) -> dict:
    """ScenarioDetail: задача, персонажи, критерии, первая реплика и варианты ответа, исходы — без полного графа.
    С `pair_id` (спринт 10) — только сценарий этой пары, иначе 404."""
    async with rt.transaction() as session:
        return await learner.scenario_detail(session, scenario_id[:64],
                                             effective_audience(principal, audience), pair_id)


@router.get("/media")
async def media(principal: Principal = Depends(content_readers), rt: Runtime = Depends(get_runtime),
                audience: AudienceSegment = Query(), type: MediaType | None = Query(default=None),
                level: Band | None = Query(default=None), topic: TopicCode | None = Query(default=None),
                limit: int = Query(default=20, ge=1, le=100),
                cursor: str | None = Query(default=None, max_length=200)) -> dict:
    """Page<MediaCard>: опубликованные, права действуют сегодня, территория UZ, аудитория ученика."""
    policy = policy_of(rt)
    async with rt.transaction() as session:
        return await learner.media_cards(session, audience=effective_audience(principal, audience),
                                         media_type=type, level=level, topic=topic,
                                         cursor=cursor, limit=limit, today=policy.today,
                                         external_sources=policy.external_sources)


# ---------------------------------------------------------------- заявки (до /media/{asset_id})


@router.post("/media/requests", status_code=201,
             responses={403: {"description": "KIDS_NOT_ALLOWED"}, 410: {"description": "USER_DELETED"},
                        429: {"description": "MEDIA_REQUEST_LIMIT {retry_after}"}})
async def create_request(body: MediaRequestCreateIn, principal: Principal = Depends(learner_auth),
                         rt: Runtime = Depends(get_runtime),
                         idempotency_key: str | None = IdempotencyKey) -> JSONResponse:
    """Заявка на песню или фильм от аккаунта (sub). Ничего не скачивается и не расшифровывается."""
    user_id = subject_id(principal)
    forbid_child(principal)
    async with rt.transaction() as session:
        row, _ = await requests.create(session, user_id, kind=body.kind, title=body.title, link=body.link,
                                       comment=body.comment or None, ui_locale=body.ui_locale,
                                       idempotency_key=idempotency_key,
                                       per_day=settings_of(rt).media_requests_per_day)
        out = requests.learner_view(row)
    return JSONResponse(out, status_code=201)


@router.get("/media/requests", responses={403: {"description": "KIDS_NOT_ALLOWED"},
                                          410: {"description": "USER_DELETED"}})
async def own_requests(principal: Principal = Depends(learner_auth), rt: Runtime = Depends(get_runtime)) -> dict:
    """{items: MediaRequest[]} — свои заявки, новые первыми."""
    user_id = subject_id(principal)
    forbid_child(principal)
    async with rt.transaction() as session:
        return {"items": await requests.list_own(session, user_id)}


@router.get("/media/requests/{request_id}", responses={403: {"description": "KIDS_NOT_ALLOWED"},
                                                       404: {"description": "MEDIA_REQUEST_NOT_FOUND"}})
async def get_request(request_id: uuid.UUID, principal: Principal = Depends(request_readers),
                      rt: Runtime = Depends(get_runtime)) -> dict[str, Any]:
    """notifications — без ссылки и комментария ученика; telegram-bff — только своя (чужая → 404)."""
    if principal.issuer == "telegram-bff":
        forbid_child(principal)
    async with rt.transaction() as session:
        row = await requests.get(session, request_id)
    if principal.issuer == "telegram-bff":
        if row.user_id is None or row.user_id != subject_id(principal):
            raise requests.request_not_found()
        return requests.learner_view(row)
    return requests.service_view(row)


# ---------------------------------------------------------------- медиа по id


@router.get("/media/{asset_id}", responses={404: {"description": "MEDIA_NOT_AVAILABLE"}})
async def media_item(asset_id: str, principal: Principal = Depends(content_readers), rt: Runtime = Depends(get_runtime),
                     audience: AudienceSegment = Query()) -> dict:
    """MediaDetail: транскрипт — только при allowed_uses ∋ show_transcript; атрибуция — всегда."""
    policy = policy_of(rt)
    async with rt.transaction() as session:
        return await learner.media_detail(session, asset_id[:64], effective_audience(principal, audience),
                                          policy.today, policy.external_sources)


@router.get("/media/{asset_id}/audio", responses={304: {"description": "If-None-Match совпал"},
                                                  404: {"description": "MEDIA_NOT_AVAILABLE | AUDIO_NOT_FOUND"}})
async def media_audio(asset_id: str, request: Request, principal: Principal = Depends(learner_auth),
                      rt: Runtime = Depends(get_runtime),
                      audience: AudienceSegment | None = Query(default=None)) -> Response:
    """Байты аудио (Cache-Control: private, max-age=3600; ETag = sha256)."""
    policy = policy_of(rt)
    async with rt.transaction() as session:
        blob = await learner.media_audio(session, asset_id[:64], optional_audience(principal, audience),
                                         policy.today, policy.external_sources)
    etag = f'"{blob.sha256}"'
    headers = {"ETag": etag, "Cache-Control": "private, max-age=3600"}
    inm = request.headers.get("if-none-match")
    if inm is not None and etag in [t.strip() for t in inm.split(",")]:
        return Response(status_code=304, headers=headers)
    return Response(blob.bytes, media_type=blob.content_type, headers=headers)


@router.get("/media/{asset_id}/exercises", responses={404: {"description": "MEDIA_NOT_AVAILABLE"}})
async def media_exercises(asset_id: str, principal: Principal = Depends(exercise_readers),
                          rt: Runtime = Depends(get_runtime), audience: AudienceSegment = Query()) -> dict:
    """{asset_id, asset_version, items}: опубликованные упражнения к медиа без ключей ответов (lessons выбирает
    упражнения и фиксирует версии; ключи assessment берёт из /versions). Аудитория и права — как у карточки медиа."""
    policy = policy_of(rt)
    async with rt.transaction() as session:
        return await learner.media_exercises(session, asset_id[:64], effective_audience(principal, audience),
                                             policy.today, policy.external_sources)


# ---------------------------------------------------------------- версии контента с ключами (lessons, assessment)


@router.get("/versions/{kind}/{key}",
            responses={304: {"description": "If-None-Match совпал"},
                       404: {"description": "VERSION_NOT_FOUND | CONTENT_KIND_UNKNOWN"}})
async def current_version(kind: str, key: str, principal: Principal = Depends(version_readers),
                          rt: Runtime = Depends(get_runtime),
                          audience: AudienceSegment | None = Query(default=None),
                          if_none_match: str | None = Header(default=None, alias="If-None-Match",
                                                             max_length=200)) -> Response:
    """Текущая опубликованная версия С КЛЮЧАМИ (lessons фиксирует номера версий при старте сессии; дальше читает по
    номеру). Указатель меняется публикацией — `Cache-Control: private, no-cache`, ETag = «версия.payload_hash»."""
    version_kind(principal, kind)
    if not _KEY_RE.match(key):
        raise not_found("VERSION_NOT_FOUND", "Нет опубликованной версии")
    async with rt.transaction() as session:
        row = await learner.current_version(session, kind, key)
        hide_from_kids(row.payload, version_audience(principal, audience))
        body = learner.released_view(row)
    etag = f'"{row.version}.{row.payload_hash}"'
    headers = {"ETag": etag, "Cache-Control": "private, no-cache"}
    if if_none_match is not None and etag in [t.strip() for t in if_none_match.split(",")]:
        return Response(status_code=304, headers=headers)
    return JSONResponse(body, headers=headers)


@router.get("/versions/{kind}/{key}/{version}",
            responses={304: {"description": "If-None-Match совпал"},
                       404: {"description": "VERSION_NOT_FOUND | CONTENT_KIND_UNKNOWN"}})
async def released_version(kind: str, key: str, version: int, principal: Principal = Depends(version_readers),
                           rt: Runtime = Depends(get_runtime),
                           audience: AudienceSegment | None = Query(default=None),
                           if_none_match: str | None = Header(default=None, alias="If-None-Match",
                                                              max_length=200)) -> Response:
    """Полное тело версии С КЛЮЧАМИ (published или archived, бывшая опубликованной; остальное — 404). Тело версии
    неизменяемо — вызывающие кешируют бессрочно (`immutable`), ETag = payload_hash."""
    version_kind(principal, kind)
    if not _KEY_RE.match(key) or not 1 <= version <= 1_000_000:
        raise not_found("VERSION_NOT_FOUND", "Нет опубликованной версии")
    async with rt.transaction() as session:
        row = await learner.released_version(session, kind, key, version)
        hide_from_kids(row.payload, version_audience(principal, audience))
        body = learner.released_view(row)
    etag = f'"{row.payload_hash}"'
    headers = {"ETag": etag, "Cache-Control": IMMUTABLE_CACHE}
    if if_none_match is not None and etag in [t.strip() for t in if_none_match.split(",")]:
        return Response(status_code=304, headers=headers)
    return JSONResponse(body, headers=headers)


# ---------------------------------------------------------------- спринт 5: тексты для чтения (telegram-bff, lessons)


@router.get("/readings")
async def reading_cards(principal: Principal = Depends(content_readers), rt: Runtime = Depends(get_runtime),
                        audience: AudienceSegment = Query(),
                        pair_id: str | None = Query(default=None, pattern=PAIR_PATTERN),
                        level: Band | None = Query(default=None), limit: int = Query(default=20, ge=1, le=100),
                        cursor: str | None = Query(default=None, max_length=200)) -> dict:
    """Page<{reading_id, version, title, level, topics, est_minutes, word_count}> опубликованных текстов аудитории."""
    async with rt.transaction() as session:
        return await readings.reading_cards(session, audience=effective_audience(principal, audience),
                                            pair_id=pair_id, level=level, cursor=cursor, limit=limit)


@router.get("/readings/{reading_id}", responses={404: {"description": "READING_NOT_AVAILABLE"}})
async def reading_detail(reading_id: str, principal: Principal = Depends(content_readers),
                         rt: Runtime = Depends(get_runtime), audience: AudienceSegment = Query()) -> dict:
    """Опубликованная версия текста без ответов на вопросы (ключи — /versions/reading/{key}/{version})."""
    if not _KEY_RE.match(reading_id):
        raise readings.reading_not_available()
    async with rt.transaction() as session:
        return await readings.reading_detail(session, reading_id, effective_audience(principal, audience))


# ---------------------------------------------------------------- спринт 5: словарь курса и проверки (memory)


@router.post("/glossary/lookup", responses={404: {"description": "CONTENT_NOT_FOUND"},
                                            422: {"description": "WORD_NOT_IN_CONTENT"}})
async def glossary_lookup(body: GlossaryLookupIn, principal: Principal = Depends(memory_auth),
                          rt: Runtime = Depends(get_runtime)) -> dict:
    """{in_content, sentence_en, locator, entry: GlossaryEntry | null, rejected, note}: слово есть в этой
    опубликованной (или бывшей опубликованной) версии — по границам слов, в предложении locator или где угодно.
    audience=kids (или детский профиль в claims) — недетский контент → 404 CONTENT_NOT_FOUND."""
    async with rt.transaction() as session:
        return await glossary.lookup(session, body.pair_id, body.text, body.content_ref,
                                     optional_audience(principal, body.audience))


@router.post("/glossary/ai-entries", status_code=201,
             responses={200: {"description": "форма уже занята — существующая статья"},
                        404: {"description": "CONTENT_NOT_FOUND | PAIR_NOT_FOUND"},
                        422: {"description": "WORD_NOT_IN_CONTENT"}})
async def glossary_ai_entry(body: AiEntryIn, principal: Principal = Depends(memory_auth),
                            rt: Runtime = Depends(get_runtime)) -> JSONResponse:
    """Перевод ИИ → статья ai pending (201) или уже существующая статья с этой формой (200). audience=kids —
    только детский контент (иначе 404 CONTENT_NOT_FOUND)."""
    async with rt.transaction() as session:
        view, created = await glossary.ai_entry(session, body, now_of(rt), optional_audience(principal, body.audience))
    return JSONResponse(view, status_code=201 if created else 200)


@router.get("/glossary/forms")
async def glossary_forms(_: Principal = Depends(memory_auth), rt: Runtime = Depends(get_runtime),
                         pair_id: str = Query(pattern=PAIR_PATTERN),
                         forms: list[str] = Query()) -> dict:
    """{items: [{form, entry | null}]} — статьи по формам (для answers_en карточек). `forms` — повторяемый параметр
    (формы с запятыми: «got it, thanks»); одно значение через запятую тоже понимается — тогда в ответе и части."""
    values = [f.strip() for f in forms if f.strip()]
    if len(values) == 1 and "," in values[0]:
        values = list(dict.fromkeys([values[0], *(v.strip() for v in values[0].split(",") if v.strip())]))
    if not values or len(values) > 50 or any(len(v) > 120 for v in values):
        raise unprocessable("VALIDATION_ERROR", "forms: от 1 до 50 форм до 120 знаков",
                            {"field": "forms"})
    async with rt.transaction() as session:
        return await glossary.by_forms(session, pair_id, values)


@router.get("/word-sets", responses={304: {"description": "If-None-Match совпал"}})
async def word_set_list(principal: Principal = Depends(word_set_readers), rt: Runtime = Depends(get_runtime),
                        course_id: str | None = Query(default=None, pattern=ID_PATTERN),
                        audience: AudienceSegment | None = Query(default=None),
                        if_none_match: str | None = Header(default=None, alias="If-None-Match",
                                                           max_length=200)) -> Response:
    """{items: WordSetSummary[]} — опубликованные наборы без слов (курс и аудитория — фильтры; детский профиль —
    только kids). ETag — по версиям выданных наборов, `Cache-Control: private, no-cache`."""
    async with rt.transaction() as session:
        items, digest = await word_sets.list_published(session, course_id=course_id,
                                                       audience=optional_audience(principal, audience))
    etag = f'"{digest}"'
    headers = {"ETag": etag, "Cache-Control": "private, no-cache"}
    if _not_modified(if_none_match, etag):
        return Response(status_code=304, headers=headers)
    return JSONResponse({"items": items}, headers=headers)


@router.get("/word-sets/{set_id}", responses={304: {"description": "If-None-Match совпал"},
                                              404: {"description": "WORD_SET_NOT_FOUND"}})
async def word_set_detail(set_id: str, principal: Principal = Depends(word_set_readers),
                          rt: Runtime = Depends(get_runtime),
                          audience: AudienceSegment | None = Query(default=None),
                          if_none_match: str | None = Header(default=None, alias="If-None-Match",
                                                             max_length=200)) -> Response:
    """PublishedWordSet {set_id, version, payload} — опубликованная версия набора; снят с публикации, нет ключа или не
    для этой аудитории — 404 WORD_SET_NOT_FOUND. ETag = «версия.payload_hash» (указатель меняется публикацией)."""
    if not _KEY_RE.match(set_id):
        raise word_sets.word_set_not_found()
    async with rt.transaction() as session:
        row = await word_sets.get_published(session, set_id, optional_audience(principal, audience))
        body = word_sets.published_view(row)
    etag = f'"{row.version}.{row.payload_hash}"'
    headers = {"ETag": etag, "Cache-Control": "private, no-cache"}
    if _not_modified(if_none_match, etag):
        return Response(status_code=304, headers=headers)
    return JSONResponse(body, headers=headers)


@router.get("/tts/pinyin-hints", responses={304: {"description": "If-None-Match совпал"}})
async def tts_pinyin_hints(_: Principal = Depends(tts_auth), rt: Runtime = Depends(get_runtime),
                           if_none_match: str | None = Header(default=None, alias="If-None-Match",
                                                              max_length=200)) -> Response:
    """{version, items: [{text, syllables}], ambiguous} — тексты опубликованного китайского контента и их авторское
    чтение по иероглифам («основа + тон», 儿 эризации — `r`) для озвучки (спринт 10, M10-2). Без ключей ответов.
    ETag = version, `Cache-Control: private, no-cache`."""
    async with rt.transaction() as session:
        hints = await tts_hints.current(session)
    etag = f'"{hints.version}"'
    headers = {"ETag": etag, "Cache-Control": "private, no-cache"}
    if _not_modified(if_none_match, etag):
        return Response(status_code=304, headers=headers)
    return JSONResponse(hints.body, headers=headers)


@router.get("/skills/{skill_id}/check-items", responses={404: {"description": "SKILL_NOT_FOUND"}})
async def skill_check_items(skill_id: str, principal: Principal = Depends(memory_auth),
                            rt: Runtime = Depends(get_runtime), audience: AudienceSegment = Query(),
                            pair_id: str | None = Query(default=None, pattern=PAIR_PATTERN)) -> dict:
    """{skill_id, title, items: [{lesson_id, version, item}]} — контрольные задания опубликованных уроков навыка
    (с ключами: оценка проверки удержания — в memory), не больше 20, порядок стабильный."""
    if not _KEY_RE.match(skill_id):
        raise not_found("SKILL_NOT_FOUND", "Навык не опубликован")
    async with rt.transaction() as session:
        return await readings.check_items(session, skill_id, effective_audience(principal, audience), pair_id)
