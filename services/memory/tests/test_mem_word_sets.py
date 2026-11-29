"""Наборы слов (спринт 9, К10, INTERNAL_API §4, AT-112, AT-113): список с прогрессом, детали, «Учить 5/10» (режим
знакомства в машине «Повторения»), «Знаю это», дети, снятие с публикации, лимит карточек, кеш catalog.

Наборы — реальный сид потока A (`services/catalog/migrations/seed/word_sets.json`) через заглушку catalog.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import pytest
from mem_testkit import WORD_SETS, assert_no_keys

from tilhero_memory.domain import fsrs
from tilhero_memory.domain.normalize import normalize

pytestmark = pytest.mark.skipif(not WORD_SETS, reason="нет сида наборов слов (поток A)")

SETS = {ws["set_id"]: ws for ws in WORD_SETS}
VERBS = "ws-verbs-a0"
FEELINGS = "ws-topic-feelings-a0"  # самый короткий набор для детей и взрослых
ADULT_ONLY = "ws-topic-work-a2"


def words(set_id: str) -> list[dict[str, Any]]:
    return list(SETS[set_id]["words"])


async def learn(env, user: uuid.UUID, set_id: str, batch: int = 5, expect: int = 201, key: str | None = None,
                **hk: Any) -> dict[str, Any]:
    return dict(await env.post(user, f"word-sets/{set_id}/learn", {"batch": batch}, expect,
                               key=key or f"learn-{uuid.uuid4()}", **hk))


async def tasks_of(env, sid: str) -> list[tuple[str, uuid.UUID | None]]:
    return [(t, c) for t, c in await env.sql("SELECT type, card_id FROM review_tasks WHERE session_id = :s "
                                             "ORDER BY seq", s=uuid.UUID(sid))]


async def finish(env, user: uuid.UUID, sid: str, **hk: Any) -> dict[str, Any]:
    return dict(await env.post(user, f"review-sessions/{sid}/finish", None, 200, **hk))


async def wrong_body(env, task: dict[str, Any]) -> dict[str, Any]:
    key = await env.key_of(task["task_id"])
    if task["answer_kind"] == "choice":
        return {"choice": 1 if key["correct"] == 0 else 0}
    if task["answer_kind"] == "text":
        return {"text": "zzzz qqqq"}
    body = await env.correct_body(task)
    return {"order": list(reversed(body["order"]))}


async def card_count(env, user: uuid.UUID) -> int:
    [(n,)] = await env.sql("SELECT count(*) FROM cards WHERE user_id = :u AND status <> 'archived'", u=user)
    return int(n)


# ---------------------------------------------------------------- список и детали


async def test_list_by_category_level_audience_with_progress(env, user) -> None:
    body = await env.get(user, "word-sets")
    items = body["items"]
    adult_sets = [ws for ws in WORD_SETS if "adults" in ws["audience"]]
    assert len(items) == len(adult_sets)
    assert [i["category"] for i in items] == sorted((i["category"] for i in items), key=["pos", "topic"].index)
    verbs = next(i for i in items if i["set_id"] == VERBS)
    n = len(words(VERBS))
    assert verbs["total"] == verbs["words_count"] == n and verbs["new"] == n
    assert verbs["learning"] == verbs["due"] == verbs["known"] == 0 and verbs["version"] == 1
    assert set(verbs) == {"set_id", "version", "title", "description", "category", "part_of_speech", "topic",
                          "level", "audience", "icon", "order", "words_count", "total", "new", "learning", "known",
                          "due"}
    pos_a0 = (await env.get(user, "word-sets?category=pos&level=A0"))["items"]
    assert pos_a0 and all(i["category"] == "pos" and i["level"] == "A0" for i in pos_a0)
    # детям — только детские наборы
    kid = uuid.uuid4()
    kids = (await env.get(kid, "word-sets", age_band="6-9"))["items"]
    assert {i["set_id"] for i in kids} == {ws["set_id"] for ws in WORD_SETS if "kids" in ws["audience"]}
    assert (await env.get(kid, f"word-sets/{ADULT_ONLY}", 404, age_band="6-9"))["code"] == "WORD_SET_NOT_FOUND"
    # кеш: повторное чтение — без нового списка из catalog (версии наборов тоже из кеша)
    before = env.catalog.calls_to("/internal/v1/word-sets")
    await env.get(user, "word-sets")
    assert env.catalog.calls_to("/internal/v1/word-sets") == before


async def test_detail_words_in_order_and_word_from_lesson_is_same_card(env, user) -> None:
    lesson_words = {normalize(kw["en"]) for kw in env.catalog.data["lesson"]["l-04-family"]["key_words"]}
    overlap = next(((sid, w) for sid, ws in SETS.items() if "adults" in ws["audience"] for w in ws["words"]
                    if normalize(w["en"]) in lesson_words), None)
    detail = await env.get(user, f"word-sets/{VERBS}")
    assert [w["word_id"] for w in detail["words"]] == [w["word_id"] for w in words(VERBS)]
    first = detail["words"][0]
    assert first["status"] == "new" and first["card_id"] is None and first["example_en"] and first["gloss"]["ru"]
    assert set(first) == {"word_id", "en", "part_of_speech", "forms", "gloss", "example_en", "example_gloss",
                          "card_id", "status"}
    assert (await env.get(user, "word-sets/ws-nope", 404))["code"] == "WORD_SET_NOT_FOUND"
    if overlap is None:
        pytest.skip("в сиде нет слова набора среди ключевых слов урока l-04-family")
    set_id, word = overlap
    await env.lesson_done(user, "l-04-family")
    d = await env.get(user, f"word-sets/{set_id}")
    w = next(x for x in d["words"] if x["word_id"] == word["word_id"])
    assert w["card_id"] is not None and w["status"] == "learning"  # карточка из урока, ещё не повторялась
    assert d["new"] == d["total"] - sum(1 for x in d["words"] if x["card_id"])
    before = await card_count(env, user)
    session = await learn(env, user, set_id, 10)
    picked = {r[0] for r in await env.sql("SELECT DISTINCT card_id FROM review_tasks WHERE session_id = :s",
                                          s=uuid.UUID(session["session_id"]))}
    assert uuid.UUID(w["card_id"]) not in picked  # слово уже в словаре — не учится заново, дубля нет
    assert await card_count(env, user) == before + 10


# ---------------------------------------------------------------- «Учить 5/10»


async def test_learn_5_session_flow_fsrs_and_dictionary(env, user) -> None:
    s = await learn(env, user, VERBS, 5)
    assert s["mode"] == "learn" and s["word_set_id"] == VERBS and s["status"] == "active"
    assert (s["cards"], s["new_cards"], s["checks"], s["total_tasks"]) == (5, 5, 0, 20)
    order = await tasks_of(env, s["session_id"])
    types = [t for t, _ in order]
    assert types[:10] == ["intro", "meaning_choice"] * 5
    assert types[10:15] == ["listen_choice"] * 5 and set(types[15:]) <= {"typed", "assemble"}
    cards = [c for t, c in order if t == "intro"]
    assert [c for t, c in order if t == "listen_choice"] == cards  # каждое слово — все этапы, в том же порядке
    # карточки — слова набора по порядку, с источником набора
    rows = await env.sql("SELECT text_en, kind, status, sources FROM cards WHERE card_id = ANY(:ids)", ids=cards)
    assert sorted(r[0] for r in rows) == sorted(w["en"] for w in words(VERBS)[:5])
    assert all(r[2] == "new" and r[3][0]["kind"] == "word_set" and r[3][0]["key"] == VERBS for r in rows)
    assert {r[3][0]["word_id"] for r in rows} == {w["word_id"] for w in words(VERBS)[:5]}
    # FSRS — одна первая оценка на слово после его последнего задания
    results = await env.play(user, s["session_id"])
    graded = [r["res"] for r in results if r["task"]["type"] != "intro"]
    assert [r["next_review_in_days"] for r in graded[:10]] == [None] * 10
    assert all(r["next_review_in_days"] is not None for r in graded[-5:])
    log = await env.sql("SELECT grade, task_type FROM review_log WHERE user_id = :u", u=user)
    assert [r[0] for r in log] == ["good"] * 5 and {r[1] for r in log} <= {"typed", "assemble"}
    summary = await finish(env, user, s["session_id"])
    assert (summary["reviewed"], summary["correct"], summary["again"], summary["new_learned"]) == (5, 5, 0, 5)
    [(stab,)] = await env.sql("SELECT DISTINCT round(stability::numeric, 3) FROM cards WHERE card_id = ANY(:ids)",
                              ids=cards)
    assert float(stab) == round(fsrs.W[2], 3)  # S₀(good)
    events = await env.events("memory.review.completed.v1", user)
    assert len(events) == 1 and events[0].payload["reviewed"] == 5
    d = await env.get(user, f"word-sets/{VERBS}")
    assert (d["new"], d["learning"], d["due"], d["known"]) == (len(words(VERBS)) - 5, 5, 0, 0)
    page = await env.get(user, "cards?kind=word")
    assert len(page["items"]) == 5
    card = await env.get(user, f"cards/{d['words'][0]['card_id']}")
    assert card["sources"][0]["kind"] == "word_set" and card["sources"][0]["title"] == SETS[VERBS]["title"]
    # второй раз «Учить 10» — следующие 10 слов, без дублей
    s2 = await learn(env, user, VERBS, 10)
    assert s2["cards"] == 10 and await card_count(env, user) == 15
    texts = [r[0] for r in await env.sql("SELECT text_en FROM cards WHERE user_id = :u", u=user)]
    assert len(texts) == len(set(texts)) and sorted(texts) == sorted(w["en"] for w in words(VERBS)[:15])


async def test_mistake_repeats_word_and_first_grade_is_again(env, user) -> None:
    s = await learn(env, user, VERBS, 5)
    task = await env.current(user, s["session_id"])
    res = await env.answer(user, s["session_id"], task, {})  # intro
    task = res["next"]
    assert task["type"] == "meaning_choice"
    res = await env.answer(user, s["session_id"], task, await wrong_body(env, task))
    assert res["result"] == "incorrect" and res["requeued"] is True and res["next_review_in_days"] is None
    sess = await env.get(user, f"review-sessions/{s['session_id']}")
    assert sess["total_tasks"] == 21
    order = await tasks_of(env, s["session_id"])
    assert order[-1] == ("meaning_choice", order[0][1])  # слово ещё раз в конце
    await env.play(user, s["session_id"])
    grades = dict(await env.sql("SELECT card_id, grade FROM review_log WHERE user_id = :u", u=user))
    assert grades[order[0][1]] == "again" and sorted(grades.values()).count("good") == 4
    summary = await finish(env, user, s["session_id"])
    assert (summary["again"], summary["correct"]) == (1, 4)


async def test_irregular_forms_are_not_answers_for_the_word(env, user) -> None:
    """Замечание потока B: формы V2/V3 из словаря курса (go → went, gone) — не ответ на слово набора."""
    s = await learn(env, user, "ws-irregular-a1", 5)
    by_text = {w["en"]: w for w in words("ws-irregular-a1")}
    # формы попали в допустимые ответы карточки (как подмешивает словарь курса) — всё равно не засчитываются
    await env.sql("UPDATE cards SET answers_en = CAST(:a AS jsonb) WHERE user_id = :u AND text_en = 'go'",
                  a='["go", "went", "gone"]', u=user)
    task: dict[str, Any] | None = await env.current(user, s["session_id"])
    checked = 0
    while task is not None:
        body = await env.correct_body(task)
        if task["type"] == "typed":
            key = await env.key_of(task["task_id"])
            [(text,)] = await env.sql("SELECT text_en FROM cards WHERE card_id = :c", c=uuid.UUID(task["card_id"]))
            forms = {f for f in by_text[text]["forms"] if f != text}
            assert not forms & set(key["answers"]), (text, key["answers"])
            assert task["prompt"]["example_gap"] is None or "___" in task["prompt"]["example_gap"]
            if text == "go":
                res = await env.answer(user, s["session_id"], task, {"text": "went"})
                assert res["result"] == "incorrect" and res["correct_answer"] == "go"
                checked += 1
                task = res["next"]
                continue
        task = (await env.answer(user, s["session_id"], task, body))["next"]
    assert checked == 1


async def test_learn_idempotency_active_session_and_nothing_new(env, user) -> None:
    s = await learn(env, user, FEELINGS, 10, key="learn-key-1")
    assert (await learn(env, user, FEELINGS, 10, expect=200, key="learn-key-1"))["session_id"] == s["session_id"]
    err = await learn(env, user, VERBS, 5, expect=409)
    assert err["code"] == "REVIEW_ACTIVE" and err["details"] == {"session_id": s["session_id"]}
    # «Повторение дня» при активной сессии learn — она же
    assert (await env.start(user, expect=200))["session_id"] == s["session_id"]
    other_key = await env.post(user, f"word-sets/{VERBS}/learn", {"batch": 5}, 422, key="learn-key-1")
    assert other_key["code"] == "IDEMPOTENCY_KEY_REUSED"
    await env.play(user, s["session_id"])
    await finish(env, user, s["session_id"])
    rest = len(words(FEELINGS)) - 10
    s2 = await learn(env, user, FEELINGS, 10)
    assert s2["cards"] == rest
    await env.play(user, s2["session_id"])
    await finish(env, user, s2["session_id"])
    err = await learn(env, user, FEELINGS, 5, expect=409)
    assert err["code"] == "NOTHING_NEW" and err["details"] == {"due": 0}
    env.now += timedelta(days=30)  # всё к сроку — предложение повторить
    err = await learn(env, user, FEELINGS, 5, expect=409)
    assert err["details"] == {"due": len(words(FEELINGS))}
    d = await env.get(user, f"word-sets/{FEELINGS}")
    assert d["due"] == d["total"] and d["new"] == 0
    bad = await env.post(user, f"word-sets/{FEELINGS}/learn", {"batch": 7}, 422, key="learn-key-2")
    assert bad["code"] == "VALIDATION_ERROR"


async def test_kids_learn_without_typed(env) -> None:
    kid = uuid.uuid4()
    s = await learn(env, kid, FEELINGS, 10, age_band="10-13")
    types = [t for t, _ in await tasks_of(env, s["session_id"])]
    assert "typed" not in types and types.count("intro") == 10
    production = types[30:]
    assert len(production) == 10 and set(production) <= {"assemble", "meaning_choice"}
    task = await env.current(kid, s["session_id"], age_band="10-13")
    assert_no_keys(task)
    young = uuid.uuid4()
    assert (await learn(env, young, ADULT_ONLY, 5, expect=404, age_band="6-9"))["code"] == "WORD_SET_NOT_FOUND"
    s2 = await learn(env, young, FEELINGS, 5, age_band="6-9")
    assert "typed" not in [t for t, _ in await tasks_of(env, s2["session_id"])]


# ---------------------------------------------------------------- «Знаю это», снятие с публикации, лимит, кеш


async def test_known_word_creates_known_card(env, user) -> None:
    w = words(VERBS)[3]
    card = await env.post(user, f"word-sets/{VERBS}/words/{w['word_id']}/known")
    assert card["status"] == "known" and card["text_en"] == w["en"] and card["due_at"] is None
    again = await env.post(user, f"word-sets/{VERBS}/words/{w['word_id']}/known")
    assert again["card_id"] == card["card_id"] and await card_count(env, user) == 1
    d = await env.get(user, f"word-sets/{VERBS}")
    assert d["known"] == 1 and next(x for x in d["words"] if x["word_id"] == w["word_id"])["status"] == "known"
    s = await learn(env, user, VERBS, 5)  # known слово не учится
    picked = {r[0] for r in await env.sql("SELECT DISTINCT card_id FROM review_tasks WHERE session_id = :s",
                                          s=uuid.UUID(s["session_id"]))}
    assert uuid.UUID(card["card_id"]) not in picked
    assert (await env.post(user, f"word-sets/{VERBS}/words/nope/known", None, 404))["code"] == "WORD_NOT_FOUND"


async def test_known_on_existing_lesson_card_appends_source(env, user) -> None:
    lesson_words = {normalize(kw["en"]) for kw in env.catalog.data["lesson"]["l-04-family"]["key_words"]}
    overlap = next(((sid, w) for sid, ws in SETS.items() if "adults" in ws["audience"] for w in ws["words"]
                    if normalize(w["en"]) in lesson_words), None)
    if overlap is None:
        pytest.skip("в сиде нет слова набора среди ключевых слов урока l-04-family")
    set_id, word = overlap
    await env.lesson_done(user, "l-04-family")
    before = await card_count(env, user)
    card = await env.post(user, f"word-sets/{set_id}/words/{word['word_id']}/known")
    assert card["status"] == "known" and await card_count(env, user) == before
    [(sources,)] = await env.sql("SELECT sources FROM cards WHERE card_id = :c", c=uuid.UUID(card["card_id"]))
    assert [s["kind"] for s in sources] == ["lesson", "word_set"] and sources[1]["word_id"] == word["word_id"]


async def test_unpublished_set_is_hidden_cards_remain(env, user) -> None:
    s = await learn(env, user, VERBS, 5)
    await env.play(user, s["session_id"])
    await finish(env, user, s["session_id"])
    await env.get(user, "word-sets")
    env.catalog.archive_word_set(VERBS)
    await env.publish("catalog.version.published.v1", {
        "kind": "word_set", "key": VERBS, "version": 1, "previous_version": 1, "action": "archived",
        "course_id": "en-core", "published_by": str(uuid.uuid4()), "published_at": "2026-11-20T05:00:00Z"},
        "catalog")
    items = (await env.get(user, "word-sets"))["items"]
    assert VERBS not in {i["set_id"] for i in items}
    assert (await env.get(user, f"word-sets/{VERBS}", 404))["code"] == "WORD_SET_NOT_FOUND"
    assert (await learn(env, user, VERBS, 5, expect=404))["code"] == "WORD_SET_NOT_FOUND"
    page = await env.get(user, "cards")
    assert len(page["items"]) == 5  # выученные карточки остались
    card = await env.get(user, f"cards/{page['items'][0]['card_id']}")
    assert card["sources"][0] == {"kind": "word_set", "title": None, "at": card["sources"][0]["at"]}
    # новая версия набора — снова виден (версия из catalog)
    payload = {**SETS[VERBS], "title": {"ru": "Глаголы", "uz": "Feʼllar"}}
    env.catalog.publish_word_set(payload)
    await env.publish("catalog.version.published.v1", {
        "kind": "word_set", "key": VERBS, "version": 2, "previous_version": None, "action": "published",
        "course_id": "en-core", "published_by": str(uuid.uuid4()), "published_at": "2026-11-20T05:10:00Z"},
        "catalog")
    d = await env.get(user, f"word-sets/{VERBS}")
    assert d["version"] == 2 and d["title"]["ru"] == "Глаголы" and d["learning"] == 5


async def test_cards_limit(env, user) -> None:
    env.runtime.settings.cards_limit = 13
    s = await learn(env, user, VERBS, 10)
    await env.post(user, f"review-sessions/{s['session_id']}/cancel")
    s2 = await learn(env, user, VERBS, 10)
    assert s2["cards"] == 3 and await card_count(env, user) == 13
    await env.post(user, f"review-sessions/{s2['session_id']}/cancel")
    err = await learn(env, user, VERBS, 5, expect=422)
    assert err["code"] == "CARDS_LIMIT" and err["details"] == {"limit": 13}
    w = words(VERBS)[-1]
    assert (await env.post(user, f"word-sets/{VERBS}/words/{w['word_id']}/known", None, 422))["code"] == \
        "CARDS_LIMIT"


async def test_catalog_unavailable_uses_cache(env, user) -> None:
    env.catalog.word_sets_down = True
    assert (await env.get(user, "word-sets", 503))["code"] == "CATALOG_UNAVAILABLE"
    env.catalog.word_sets_down = False
    items = (await env.get(user, "word-sets"))["items"]
    await env.sql("UPDATE word_set_lists SET checked_at = checked_at - interval '1 day'")
    env.catalog.word_sets_down = True
    assert (await env.get(user, "word-sets"))["items"] == items  # просроченный кеш — лучше, чем ошибка
    assert (await env.get(user, f"word-sets/{VERBS}"))["set_id"] == VERBS  # версия — из кеша


async def test_review_session_mode_review(env, user) -> None:
    await env.lesson_done(user, "l-01-greetings")
    s = await env.start(user)
    assert s["mode"] == "review" and s["word_set_id"] is None
