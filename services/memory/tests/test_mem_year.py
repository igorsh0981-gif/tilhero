"""«Итоги года» (bff.ts YearReview, GET /internal/v1/year/{year}): слова и фразы года по всем парам, выученные,
повторения ученика, слова года (чаще всего повторённые). Год — по часам Ташкента; ошибки и убранные карточки не
считаются; действия сотрудников — не повторения; будущий год — 404; удалённый ученик — 410."""

from __future__ import annotations

import uuid
from typing import Any


async def test_year_words_mastered_reviews_and_top_words(env: Any, user: uuid.UUID) -> None:
    empty = await env.get(user, "year/2026")
    assert empty == {"year": 2026, "words_added": 0, "words_mastered": 0, "reviews": 0, "pairs": [], "top_words": []}
    await env.lesson_done(user)  # 10 карточек слов и фраз урока
    other = uuid.uuid4()
    await env.lesson_done(other)
    y = await env.get(user, "year/2026")
    assert y["words_added"] == 10 and y["words_mastered"] == 0 and y["reviews"] == 0
    # ни одно слово ещё не повторяли — слова года: недавно добавленные (страница показывает настоящие слова)
    assert len(y["top_words"]) == 5 and len({w["text"] for w in y["top_words"]}) == 5
    assert y["pairs"] == [{"pair_id": "ru-en", "words": 10}]
    # «знаю» одну карточку, две — с повторениями (reps), одна убрана учеником, одна — прошлого года
    rows = await env.sql("SELECT card_id, text_en FROM cards WHERE user_id = :u ORDER BY created_at, card_id", u=user)
    ids = {t: c for c, t in rows}
    await env.sql("UPDATE cards SET status = 'known' WHERE card_id = :c", c=ids["Hello!"])
    await env.sql("UPDATE cards SET reps = 5, status = 'review' WHERE card_id = :c", c=ids["Nice to meet you."])
    # остальные карточки — не «Hello!» и не «Nice to meet you.» (порядок карточек урока с одним created_at — по card_id)
    rest = [t for t in ids if t not in ("Hello!", "Nice to meet you.")]
    hello_reps, archived, old = rest[0], rest[1], rest[2]
    await env.sql("UPDATE cards SET reps = 2 WHERE card_id = :c", c=ids[hello_reps])
    await env.sql("UPDATE cards SET status = 'archived' WHERE card_id = :c", c=ids[archived])
    # 31.12.2025 23:30 в Ташкенте — ещё 2025
    await env.sql("UPDATE cards SET created_at = '2025-12-31T18:30:00Z' WHERE card_id = :c", c=ids[old])
    y = await env.get(user, "year/2026")
    assert y["words_added"] == 8
    assert y["words_mastered"] == 1
    # повторённые — первыми (больше повторений — выше), за ними — недавно добавленные; убранное и прошлогоднее — нет
    assert [w["text"] for w in y["top_words"]][:2] == ["Nice to meet you.", hello_reps]
    assert len(y["top_words"]) == 5 and not {archived, old} & {w["text"] for w in y["top_words"]}
    assert all(set(w) == {"text", "pinyin", "gloss", "pair_id"} and w["pair_id"] == "ru-en" for w in y["top_words"])
    assert y["top_words"][0]["gloss"]["ru"]


async def test_year_counts_learner_reviews_not_staff(env: Any, user: uuid.UUID) -> None:
    await env.lesson_done(user)
    card = (await env.sql("SELECT card_id FROM cards WHERE user_id = :u LIMIT 1", u=user))[0][0]
    for actor in ("learner", "learner", "staff:42"):
        await env.sql(
            "INSERT INTO review_log (log_id, card_id, user_id, task_type, answer_mode, before, after, algorithm, "
            "params_version, actor, created_at) VALUES (:l, :c, :u, 'recall', 'typed', '{}', '{}', 'fsrs-5', 'p1', "
            ":a, '2026-11-19T07:00:00Z')", l=uuid.uuid4(), c=card, u=user, a=actor)
    assert (await env.get(user, "year/2026"))["reviews"] == 2


async def test_year_bounds_and_deleted(env: Any, user: uuid.UUID) -> None:
    await env.get(user, "year/2025", expect=422)
    assert (await env.get(user, "year/2027", expect=404))["code"] == "YEAR_NOT_AVAILABLE"
    await env.sql("INSERT INTO deleted_users (user_id, request_id, deleted_at) VALUES (:u, :r, now())", u=user,
                  r=uuid.uuid4())
    assert (await env.get(user, "year/2026", expect=410))["code"] == "USER_DELETED"
