"""Наборы слов (спринт 9, К10, INTERNAL_API спринта 9 §4; bff.ts WordSetProgress, WordSetDetail).

- Источник — catalog: список опубликованных наборов курса для аудитории ученика (`GET /internal/v1/word-sets`, кеш
  `word_set_lists` по ETag; событие публикации/архива набора помечает кеш устаревшим) и версии наборов
  (`GET /internal/v1/word-sets/{set_id}`, кеш `word_set_versions` — версии неизменяемы). catalog недоступен — по кешу,
  кеша нет — 503 CATALOG_UNAVAILABLE. Набора нет в списке (снят с публикации, не для аудитории) — 404
  WORD_SET_NOT_FOUND; карточки его слов остаются в словаре.
- Слово ↔ карточка — по нормализованному английскому тексту (§1.6 спринта 5) среди слов и фраз ученика (кроме
  archived): слово, уже пришедшее из урока, — та же карточка, дубль не создаётся, источник набора
  `{kind: word_set, key: set_id, version, word_id}` дописывается при «Учить» и «Знаю это».
- Статус слова: new — карточки нет; known — «Знаю это» или review со стабильностью ≥ 21 дня; due — learning/review
  к сроку до конца местного дня; learning — остальные (в т. ч. новая карточка, ещё не повторённая, и замороженная).
- «Учить 5/10»: первые batch слов набора без карточки (порядок набора; лимит карточек — сколько влезает, ни одной —
  422 CARDS_LIMIT) → карточки (new) → сессия «Повторения» в режиме learn (domain/review.py). Есть незавершённая
  сессия — 409 REVIEW_ACTIVE {session_id}; все слова уже в словаре — 409 NOTHING_NEW {due}.
- «Знаю это» по слову — карточка (создаётся, если её нет) со статусом known, как POST /cards/{id}/known.

Спринт 10 (INTERNAL_API спринта 10 §4): курс пары — из справочника пар catalog (`domain/pairs.py`), не из PAIR_COURSES;
наборы, прогресс и «Учить» — по паре (`pair_id`, по умолчанию — пара проекции плана). Слово китайского: пиньинь слова и
примера, разбиение примера (WordSetWord.pinyin, example_pinyin, example_tokens, §1.2) — в WordSetDetail и в карточке;
«Учить» китайского — только задания с выбором.

Спринт 11 (INTERNAL_API спринта 11 §5.2): слово узбекского ↔ карточка — по ключу uz_key (форма словаря catalog:
`maʼno`, `oʻqimoq` — та же карточка, что из урока); «Учить» — с вводом (К4), «на слух» — только при голосе пары.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy import case, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from tilhero_common.errors import ApiError, conflict, not_found
from tilhero_memory import clients
from tilhero_memory.domain import learners, pairs, review, zh
from tilhero_memory.domain.cards import CardsLimitReached, CardSpec, card_kind, card_state, log_row, upsert_card
from tilhero_memory.domain.common import cards_limit, end_of_local_day, idempotency_reused, iso, lock_user
from tilhero_memory.domain.context import Ctx
from tilhero_memory.domain.learners import Profile
from tilhero_memory.domain.normalize import card_key, split_alternatives
from tilhero_memory.domain.views import dictionary_card, snapshot
from tilhero_memory.models import Card, WordSetList, WordSetVersion

log = logging.getLogger("tilhero.memory.word_sets")

SOURCE_KIND: Final = "word_set"
KNOWN_STABILITY: Final = 21.0
BATCHES: Final = (5, 10)
MAX_DISTRACTORS: Final = 11


def word_set_not_found() -> ApiError:
    return not_found("WORD_SET_NOT_FOUND", "Набор слов не найден")


def word_not_found() -> ApiError:
    return not_found("WORD_NOT_FOUND", "Слова нет в наборе")


def review_active(session_id: uuid.UUID) -> ApiError:
    return conflict("REVIEW_ACTIVE", "Сначала завершите начатое повторение", {"session_id": str(session_id)})


def nothing_new(due: int) -> ApiError:
    return conflict("NOTHING_NEW", "Все слова набора уже в словаре — их можно повторить", {"due": due})


def real_now() -> datetime:
    """Часы кеша catalog — реальные (их же ставит потребитель событий), независимо от часов запроса."""
    return datetime.now(UTC)


def word_key(en: str, lang: str = pairs.EN) -> str:
    """Ключ слова набора = ключ карточки пары (спринт 11: узбекский — uz_key, как форма словаря catalog)."""
    return card_key(en, lang)[:200]


# ---------------------------------------------------------------- кеш catalog


def _keep_stale_after(started: datetime) -> Any:
    c = WordSetList.__table__.c
    return case((c.stale_since > started, c.stale_since), else_=None)


async def published(ctx: Ctx, prof: Profile) -> list[dict[str, Any]]:
    """Опубликованные наборы курса пары для аудитории ученика (WordSetSummary[], порядок catalog)."""
    course_id = (await pairs.resolve(ctx.rt, prof.pair_id)).course_id
    if course_id is None:
        return []
    async with ctx.rt.transaction() as db:
        row = await db.get(WordSetList, (course_id, prof.audience))
        cached = list(row.items) if row is not None else None
        etag = row.etag if row is not None else None
        fresh = (row is not None and row.stale_since is None
                 and (real_now() - row.checked_at).total_seconds() < ctx.settings.word_sets_max_age_seconds)
    if fresh and cached is not None:
        return cached
    started = real_now()
    try:
        fetched = await clients.word_set_list(ctx.rt, course_id, prof.audience, etag if cached is not None else None)
    except ApiError:
        if cached is None:
            raise
        log.warning("catalog unavailable, cached word sets used")
        return cached
    now = real_now()
    async with ctx.rt.transaction() as db:
        c = WordSetList.__table__.c
        if fetched.not_modified:
            await db.execute(update(WordSetList).where(c.course_id == course_id, c.audience == prof.audience)
                             .values(checked_at=now, stale_since=_keep_stale_after(started)))
            return cached or []
        items = list(fetched.items or [])
        stmt = insert(WordSetList).values(course_id=course_id, audience=prof.audience, etag=fetched.etag,
                                          items=items, fetched_at=now, checked_at=now, stale_since=None)
        await db.execute(stmt.on_conflict_do_update(
            index_elements=["course_id", "audience"],
            set_={"etag": stmt.excluded.etag, "items": stmt.excluded["items"], "fetched_at": stmt.excluded.fetched_at,
                  "checked_at": stmt.excluded.checked_at, "stale_since": _keep_stale_after(started)}))
    return items


async def mark_stale(db: AsyncSession) -> int:
    """catalog.version.published.v1 (kind word_set): списки наборов перепроверяются при следующем чтении."""
    result = await db.execute(update(WordSetList).values(stale_since=real_now()))
    return int(getattr(result, "rowcount", 0) or 0)


async def payloads(ctx: Ctx, prof: Profile, summaries: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """set_id → WordSetPayload версии из списка (кеш версий; недостающие — из catalog параллельно). Набор пропал из
    catalog между списком и версией — его нет в ответе (список помечается устаревшим)."""
    wanted = {str(s["set_id"]): int(s["version"]) for s in summaries}
    out: dict[str, dict[str, Any]] = {}
    if wanted:
        async with ctx.rt.transaction() as db:
            rows = (await db.execute(select(WordSetVersion).where(
                WordSetVersion.set_id.in_(list(wanted))))).scalars().all()
        for r in rows:
            if wanted.get(r.set_id) == r.version:
                out[r.set_id] = dict(r.payload)
    missing = [sid for sid in wanted if sid not in out]
    if not missing:
        return out
    fetched = await asyncio.gather(*(clients.word_set(ctx.rt, sid, prof.audience) for sid in missing))
    gone = False
    now = real_now()
    async with ctx.rt.transaction() as db:
        for sid, res in zip(missing, fetched, strict=True):
            if res is None:
                gone = True
                continue
            version, payload = res
            await db.execute(insert(WordSetVersion).values(set_id=sid, version=version, payload=payload,
                                                           fetched_at=now).on_conflict_do_nothing())
            out[sid] = payload
            gone = gone or version != wanted[sid]
        if gone:
            await mark_stale(db)
    return out


async def visible(ctx: Ctx, prof: Profile, set_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """(WordSetSummary, WordSetPayload) набора, видимого ученику; иначе 404 WORD_SET_NOT_FOUND."""
    summary = next((s for s in await published(ctx, prof) if s.get("set_id") == set_id), None)
    if summary is None:
        raise word_set_not_found()
    payload = (await payloads(ctx, prof, [summary])).get(set_id)
    if payload is None:
        raise word_set_not_found()
    return summary, payload


async def title_of(db: AsyncSession, set_id: str) -> dict[str, str] | None:
    """Название набора для источника карточки: из кеша списков (опубликован); снят с публикации — None."""
    rows = (await db.execute(select(WordSetList.items))).scalars().all()
    for items in rows:
        for item in items or []:
            if isinstance(item, dict) and item.get("set_id") == set_id and isinstance(item.get("title"), dict):
                return {"ru": str(item["title"].get("ru", "")), "uz": str(item["title"].get("uz", ""))}
    return None


# ---------------------------------------------------------------- прогресс


def word_status(card: Card | None, end: datetime) -> str:
    if card is None:
        return "new"
    if card.status == "known" or (card.status == "review" and (card.stability or 0) >= KNOWN_STABILITY):
        return "known"
    if card.status in ("learning", "review") and card.due_at is not None and card.due_at <= end:
        return "due"
    return "learning"


async def cards_by_key(db: AsyncSession, user_id: uuid.UUID, pair_id: str, keys: list[str]) -> dict[str, Card]:
    keys = [k for k in dict.fromkeys(keys) if k]
    if not keys:
        return {}
    rows = (await db.execute(select(Card).where(
        Card.user_id == user_id, Card.pair_id == pair_id, Card.kind.in_(("word", "phrase")), Card.key.in_(keys),
        Card.status != "archived").order_by(Card.created_at, Card.card_id))).scalars().all()
    out: dict[str, Card] = {}
    for c in rows:
        out.setdefault(c.key, c)
    return out


def _words(payload: dict[str, Any]) -> list[dict[str, Any]]:
    return [w for w in payload.get("words") or [] if isinstance(w, dict) and isinstance(w.get("en"), str)]


def _progress(summary: dict[str, Any], words: list[dict[str, Any]], cards: dict[str, Card],
              end: datetime, lang: str = pairs.EN) -> dict[str, Any]:
    counts = {"new": 0, "learning": 0, "due": 0, "known": 0}
    for w in words:
        counts[word_status(cards.get(word_key(w["en"], lang)), end)] += 1
    return {**summary, "total": len(words), **counts}


@dataclass(frozen=True)
class _View:
    prof: Profile
    end: datetime
    pair: pairs.PairCtx  # спринт 11: изучаемый язык пары (ключ слова), голос и локали — для «Учить»

    @property
    def lang(self) -> str:
        return self.pair.lang


async def _view(ctx: Ctx, pair_hint: str | None) -> _View:
    async with ctx.rt.transaction() as db:
        await learners.ensure_not_deleted(db, ctx.user_id)
        prof = await learners.profile(db, ctx.learner, ctx.settings, pair_hint)
    return _View(prof, end_of_local_day(ctx.now, prof.tz), await pairs.resolve(ctx.rt, prof.pair_id))


async def list_sets(ctx: Ctx, *, category: str | None, level: str | None, pair_hint: str | None) -> dict[str, Any]:
    """GET /internal/v1/word-sets?category=&level= → {items: WordSetProgress[]}."""
    v = await _view(ctx, pair_hint)
    summaries = [s for s in await published(ctx, v.prof)
                 if (category is None or s.get("category") == category) and (level is None or s.get("level") == level)]
    sets = await payloads(ctx, v.prof, summaries)
    keys = [word_key(w["en"], v.lang) for p in sets.values() for w in _words(p)]
    async with ctx.rt.transaction() as db:
        cards = await cards_by_key(db, ctx.user_id, v.prof.pair_id, keys)
    return {"items": [_progress(s, _words(sets[s["set_id"]]), cards, v.end, v.lang) for s in summaries
                      if s["set_id"] in sets]}


async def detail(ctx: Ctx, set_id: str, pair_hint: str | None) -> dict[str, Any]:
    """GET /internal/v1/word-sets/{set_id} → WordSetDetail (слова в порядке набора со статусом и карточкой)."""
    v = await _view(ctx, pair_hint)
    summary, payload = await visible(ctx, v.prof, set_id)
    words = _words(payload)
    async with ctx.rt.transaction() as db:
        cards = await cards_by_key(db, ctx.user_id, v.prof.pair_id, [word_key(w["en"], v.lang) for w in words])
    out_words = []
    for w in words:
        card = cards.get(word_key(w["en"], v.lang))
        item = {
            "word_id": w["word_id"], "en": w["en"], "part_of_speech": w.get("part_of_speech"),
            "forms": list(w.get("forms") or []), "gloss": w["gloss"], "example_en": w.get("example_en"),
            "example_gloss": w.get("example_gloss"),
            "card_id": str(card.card_id) if card is not None else None, "status": word_status(card, v.end)}
        # спринт 10 (§1.2): поля слова китайского — только если они есть в наборе (у английского формы не меняются)
        for name in ("pinyin", "example_pinyin", "example_tokens"):
            if w.get(name) is not None:
                item[name] = w[name]
        out_words.append(item)
    return {**_progress(summary, words, cards, v.end, v.lang), "words": out_words}


# ---------------------------------------------------------------- «Учить 5/10», «Знаю это»


def _str(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _distractor(w: dict[str, Any], lang: str) -> dict[str, Any]:
    d: dict[str, Any] = {"en": w["en"], "gloss": w["gloss"]}
    if lang == zh.ZH and _str(w.get("pinyin")):
        d["pinyin"] = _str(w.get("pinyin"))
    return d


def _spec(set_id: str, version: int, word: dict[str, Any], words: list[dict[str, Any]], at: str,
          lang: str = "en") -> CardSpec:
    en = str(word["en"]).strip()
    gloss = word["gloss"]
    example = word.get("example_en")
    zh_lang = lang == zh.ZH
    return CardSpec(
        kind=card_kind(en, lang), text_en=en[:120],
        gloss={"ru": str(gloss.get("ru", "")), "uz": str(gloss.get("uz", ""))}, gloss_source="course",
        example_en=str(example)[:200] if isinstance(example, str) and example.strip() else None,
        answers=split_alternatives(en),
        distractors=[_distractor(w, lang) for w in words
                     if w is not word and word_key(w["en"], lang) != word_key(en, lang)][:MAX_DISTRACTORS],
        source={"kind": SOURCE_KIND, "key": set_id, "version": version, "word_id": str(word["word_id"]), "at": at},
        pinyin=_str(word.get("pinyin")) if zh_lang else None,
        example_pinyin=_str(word.get("example_pinyin")) if zh_lang else None, lang=lang)


async def learn(ctx: Ctx, set_id: str, batch: int, idem_key: str, pair_hint: str | None) -> tuple[int, dict[str, Any]]:
    """POST /internal/v1/word-sets/{set_id}/learn {batch} → (201 новая | 200 повтор ключа, ReviewSession mode learn)."""
    v = await _view(ctx, pair_hint)
    summary, payload = await visible(ctx, v.prof, set_id)
    version = int(summary["version"])
    words = _words(payload)
    lang = v.lang
    error: ApiError | None = None
    async with ctx.rt.transaction() as db:
        await lock_user(db, ctx.user_id)
        await learners.ensure_not_deleted(db, ctx.user_id)
        replay, active = await review.replay_or_active(db, ctx, idem_key)
        if replay is not None:
            if replay.mode != "learn" or replay.word_set_id != set_id:
                raise idempotency_reused()
            return 200, await review.view_of(db, replay)
        if active is not None:
            error = review_active(active.session_id)
        else:
            cards = await cards_by_key(db, ctx.user_id, v.prof.pair_id, [word_key(w["en"], lang) for w in words])
            fresh = [w for w in words if word_key(w["en"], lang) not in cards]
            if not fresh:
                error = nothing_new(sum(1 for c in cards.values() if word_status(c, v.end) == "due"))
            else:
                count = int(await db.scalar(select(func.count()).select_from(Card).where(
                    Card.user_id == ctx.user_id, Card.status != "archived")) or 0)
                room = ctx.settings.cards_limit - count
                if room <= 0:
                    error = cards_limit(ctx.settings.cards_limit)
                else:
                    at = iso(ctx.now) or ""
                    created: list[Card] = []
                    for w in fresh[:min(batch, room)]:
                        try:
                            card, _ = await upsert_card(db, ctx.user_id, v.prof.pair_id,
                                                        _spec(set_id, version, w, words, at, lang), ctx.now,
                                                        ctx.settings, restore_deleted=True)
                        except CardsLimitReached:
                            break
                        created.append(card)
                    body = await review.create_learn_session(db, ctx, v.prof, created, set_id, idem_key, lang,
                                                             v.pair)
                    log.info("word set learn session started", extra={"cards": len(created)})
                    return 201, body
    assert error is not None
    raise error


async def mark_known(ctx: Ctx, set_id: str, word_id: str, pair_hint: str | None) -> dict[str, Any]:
    """POST /internal/v1/word-sets/{set_id}/words/{word_id}/known → DictionaryCard (status known)."""
    v = await _view(ctx, pair_hint)
    summary, payload = await visible(ctx, v.prof, set_id)
    words = _words(payload)
    word = next((w for w in words if w.get("word_id") == word_id), None)
    if word is None:
        raise word_not_found()
    lang = v.lang
    async with ctx.rt.transaction() as db:
        await lock_user(db, ctx.user_id)
        await learners.ensure_not_deleted(db, ctx.user_id)
        try:
            card, _ = await upsert_card(db, ctx.user_id, v.prof.pair_id,
                                        _spec(set_id, int(summary["version"]), word, words, iso(ctx.now) or "",
                                              lang),
                                        ctx.now, ctx.settings, restore_deleted=True)
        except CardsLimitReached:
            raise cards_limit(ctx.settings.cards_limit) from None
        if card.status == "frozen":
            raise card_state(card.status)
        if card.status in ("new", "learning", "review"):
            before = snapshot(card)
            card.status = "known"
            card.updated_at = ctx.now
            db.add(log_row(card, before, ctx.now, task_type="known", answer_mode="manual"))
        return dictionary_card(card, ctx.now)
