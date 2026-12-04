"""Спринт 9: подстройка сложности (§2.2, К4, AT-105), пауза между частями (AT-104), «Слишком сложно» и «Как вам
урок?» (§2.3, К7, AT-107, AT-108), карточка сессии и счётчики админки, сага, ИИ-минуты короткого урока (AT-106)."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from conftest import Env
from micro_kit import body, play, solve, spoil

from tilhero_common.messaging import make_envelope

LESSON = "l-01-greetings"


async def _next_item(env: Env, user: uuid.UUID, sid: str, step: dict[str, Any]) -> dict[str, Any]:
    while step["type"] != "item":
        step = (await env.answer(user, sid, step, {}))["next"]
    return step


async def _answer(env: Env, user: uuid.UUID, sid: str, step: dict[str, Any], *, wrong: bool = False,
                  lesson: str = LESSON) -> dict[str, Any]:
    env.now += timedelta(seconds=20)
    res = await env.answer(user, sid, step, body(env, step, env.catalog.payload("lesson", lesson), wrong=wrong))
    if step["type"] == "item" and step["item"]["practice"]:
        assert res["feedback"]["correct"] is (not wrong)
    return res


async def test_easy_mode_on_after_two_errors_off_after_three_and_repeats(micro_env: Env, user: uuid.UUID) -> None:
    env = micro_env
    s = await env.lesson(user)
    sid = s["session_id"]
    step = await _next_item(env, user, sid, await env.current(user, sid))
    assert step["item"]["item_id"] == "mc-kw-1" and step["item"]["easy"] is False
    step = (await _answer(env, user, sid, step, wrong=True))["next"]  # ошибка 1
    assert step["item"]["item_id"] == "ec-kw-2" and step["item"]["easy"] is False
    assert len(step["item"]["options"]) == 4
    step = (await _answer(env, user, sid, step, wrong=True))["next"]  # ошибка 2 → лёгкий режим
    item = step["item"]
    assert item["item_id"] == "lc-kw-3" and item["easy"] is True and len(item["options"]) == 3
    assert item["auto_hint"]["ru"].startswith("Перевод: «") and step["hints_used"] == 0
    view = (await env.c.get(f"/internal/v1/sessions/{sid}", headers=env.h(user))).json()
    assert view["easy_mode"] is True
    step = (await _answer(env, user, sid, step))["next"]  # верно 1
    assert step["item"]["easy"] is True
    step = (await _answer(env, user, sid, step))["next"]  # верно 2 → знакомство группы 2
    step = await _next_item(env, user, sid, step)
    assert step["item"]["item_id"] == "ec-kw-5" and step["item"]["easy"] is True
    step = (await _answer(env, user, sid, step))["next"]  # верно 3 → лёгкий режим выключен
    assert step["item"]["item_id"] == "lc-kw-6" and step["item"]["easy"] is False
    assert len(step["item"]["options"]) == 4 and step["item"]["auto_hint"] is None
    step = (await _answer(env, user, sid, step))["next"]  # kw-6 — 4-е верное подряд
    assert step["item"]["item_id"] == "mc-kw-7"
    step = (await _answer(env, user, sid, step))["next"]  # 5-е верное подряд — конец группы 2
    assert step["type"] == "word_intro" and step["group"] == 3
    shown = await play(env, user, sid, LESSON, until="part_done", start=step)
    items = [x["item"]["item_id"] for x in shown if x["type"] == "item"]
    # группа 3: первое задание верно (серия 6 без подсказок) → остальные два пропущены («освоено»); пары; повтор
    # слов с ошибкой (kw-1, kw-2) — один раз каждое, другим типом задания, в конце части
    assert items == ["ec-kw-8", "mp-1", "ec-kw-1", "mc-kw-2"]
    repeats = [x for x in shown if x["type"] == "item" and x["item"]["item_id"] in ("ec-kw-1", "mc-kw-2")]
    assert all(x["position"] == repeats[0]["position"] for x in repeats)
    done = shown[-1]
    assert done["part"] == "words" and done["total"] == 8 + 1 + 2 and done["correct"] == done["total"] - 2
    # карточка админки: лёгкий режим, пропуски «освоено», повторы
    card = (await env.c.get(f"/admin/v1/lesson-sessions/{sid}", headers=env.staff("qa.read"))).json()
    fmt = card["lesson_format"]
    assert fmt["format"] == "micro" and fmt["part"] == "words" and fmt["easy_mode"] is False
    assert fmt["easy_since"] is not None and fmt["forced"] is False and fmt["repeated"] == ["kw-1", "kw-2"]
    assert len(fmt["skipped"]) == 2 and fmt["too_hard"] is None and fmt["difficulty"] is None
    by_id = {x["step_id"]: x for x in card["steps"]}
    assert all(by_id[sid_]["skip_reason"] == "mastered" and by_id[sid_]["result"] == "skipped"
               for sid_ in fmt["skipped"])
    assert sum(1 for x in card["steps"] if x["repeat"]) == 2 and any(x["easy"] for x in card["steps"])
    assert all(x["practice"] for x in card["steps"] if x["type"] == "item")


async def test_repeat_word_error_is_not_repeated_again(micro_env: Env, user: uuid.UUID) -> None:
    env = micro_env
    s = await env.lesson(user)
    sid = s["session_id"]
    step = await _next_item(env, user, sid, await env.current(user, sid))
    step = (await _answer(env, user, sid, step, wrong=True))["next"]  # kw-1 → повтор в конце части
    shown = await play(env, user, sid, LESSON, until="part_done", start=step, wrong_items={"ec-kw-1"})
    items = [x["item"]["item_id"] for x in shown if x["type"] == "item"]
    assert items.count("ec-kw-1") == 1 and items[-1] == "ec-kw-1"  # ошибка в повторе — больше не повторяется


async def test_hints_break_mastery_streak(micro_env: Env, user: uuid.UUID) -> None:
    """5 верных подряд — только без подсказок: с подсказкой задания группы не пропускаются."""
    env = micro_env
    s = await env.lesson(user)
    sid = s["session_id"]
    step = await env.current(user, sid)
    lesson = env.catalog.payload("lesson", LESSON)
    seen = []
    while step["type"] != "part_done":
        if step["type"] == "item":
            r = await env.c.post(f"/internal/v1/sessions/{sid}/steps/{step['step_id']}/hint", headers=env.h(user))
            assert r.status_code == 200
            seen.append(step["item"]["item_id"])
        step = (await env.answer(user, sid, step, body(env, step, lesson)))["next"]
    assert len(seen) == 10 + 1  # все задания на слова и пары


async def test_pause_between_parts_and_continue(micro_env: Env, user: uuid.UUID) -> None:
    env = micro_env
    s = await env.lesson(user)
    sid = s["session_id"]
    shown = await play(env, user, sid, LESSON, until="part_done")
    assert shown[-1]["part_index"] == 1
    before = (await env.c.get(f"/internal/v1/sessions/{sid}", headers=env.h(user))).json()["minutes"]
    paused = await env.post(user, sid, "pause")  # «Позже»
    assert paused["status"] == "paused" and paused["part"] == {"code": "phrases", "index": 2, "total": 3}
    env.now += timedelta(hours=5)  # время паузы не считается
    nxt = await env.current(user, sid)  # возврат — сразу часть 2
    assert nxt["type"] == "tip" and nxt["stage"] == "phrases"
    view = (await env.c.get(f"/internal/v1/sessions/{sid}", headers=env.h(user))).json()
    assert view["status"] == "in_progress" and view["minutes"] == before
    # «Дальше» на part_done без паузы — следующая часть сразу
    shown = await play(env, user, sid, LESSON, until="part_done", start=nxt)
    res = await env.answer(user, sid, shown[-1], {})
    assert res["next"]["stage"] in ("roleplay", "assessment")
    hist = await env.sql("SELECT reason FROM status_history WHERE session_id = :s ORDER BY seq", s=uuid.UUID(sid))
    assert [r[0] for r in hist] == ["started", "started", "pause", "resume"]


async def test_too_hard_lowers_and_is_idempotent(micro_env: Env, user: uuid.UUID) -> None:
    env = micro_env
    s = await env.lesson(user, "l-02-where-from")  # A1
    sid = s["session_id"]
    step = await env.current(user, sid)
    r = await env.c.post(f"/internal/v1/sessions/{sid}/too-hard", json={"reason": "words"}, headers=env.h(user))
    assert r.status_code == 200, r.text
    assert r.json() == {"lesson_level": "A1", "easy_mode": True, "suggested_band": "A0"}
    again = await env.c.post(f"/internal/v1/sessions/{sid}/too-hard", json={"reason": "grammar"}, headers=env.h(user))
    assert again.status_code == 200 and again.json() == r.json()  # без двойного понижения
    [ev] = await env.events("lesson.difficulty_reported.v1", user)
    assert ev.payload == {"user_id": str(user), "pair_id": "ru-en", "session_id": sid, "lesson_id": "l-02-where-from",
                          "lesson_level": "A1", "source": "too_hard", "rating": "hard", "at": ev.payload["at"]}
    view = (await env.c.get(f"/internal/v1/sessions/{sid}", headers=env.h(user))).json()
    assert view["easy_mode"] is True
    lesson = env.catalog.payload("lesson", "l-02-where-from")
    shown = [step]
    while shown[-1]["type"] != "roleplay":  # лёгкий режим до конца сессии — и после 3+ верных подряд
        step = shown[-1]
        if step["type"] == "item" and step["stage"] in ("words", "phrases"):
            assert step["item"]["easy"] is True and step["item"]["auto_hint"] is not None
        env.now += timedelta(seconds=20)
        shown.append((await env.answer(user, sid, step, body(env, step, lesson)))["next"])
    rp = shown[-1]
    assert rp["free_text_allowed"] is False and rp["choices_first"] is True  # ролевая игра — только варианты
    r = await env.c.post(f"/internal/v1/sessions/{sid}/steps/{rp['step_id']}", json={"text": "I'm from Tashkent."},
                         headers=env.h(user))
    assert r.status_code == 409 and r.json()["code"] == "FREE_TEXT_NOT_ALLOWED"
    await play(env, user, sid, "l-02-where-from", start=rp)
    await env.finish(user, sid)
    # «Как вам урок?» — один раз
    r = await env.c.post(f"/internal/v1/sessions/{sid}/difficulty", json={"rating": "hard"}, headers=env.h(user))
    assert r.status_code == 200 and r.json() == {"session_id": sid, "rating": "hard", "lesson_level": "A1",
                                                 "suggested_band": "A0"}
    assert (await env.c.post(f"/internal/v1/sessions/{sid}/difficulty", json={"rating": "hard"},
                             headers=env.h(user))).json() == r.json()
    r = await env.c.post(f"/internal/v1/sessions/{sid}/difficulty", json={"rating": "ok"}, headers=env.h(user))
    assert r.status_code == 409 and r.json()["code"] == "DIFFICULTY_ALREADY_SET"
    assert r.json()["details"] == {"rating": "hard"}
    events = await env.events("lesson.difficulty_reported.v1", user)
    assert [e.payload["source"] for e in events] == ["too_hard", "summary"]
    # повтор too-hard после завершения — тот же ответ (идемпотентно), без события
    r = await env.c.post(f"/internal/v1/sessions/{sid}/too-hard", json={}, headers=env.h(user))
    assert r.status_code == 200 and len(await env.events("lesson.difficulty_reported.v1", user)) == 2
    # карточка админки и счётчики урока
    card = (await env.c.get(f"/admin/v1/lesson-sessions/{sid}", headers=env.staff("qa.read"))).json()
    assert card["lesson_format"]["forced"] is True and card["lesson_format"]["too_hard"]["reason"] == "words"
    assert card["lesson_format"]["difficulty"] == "hard"
    other = uuid.uuid4()
    s2 = await env.lesson(other, "l-02-where-from")
    await play(env, other, s2["session_id"], "l-02-where-from")
    await env.finish(other, s2["session_id"])
    await env.c.post(f"/internal/v1/sessions/{s2['session_id']}/difficulty", json={"rating": "easy"},
                     headers=env.h(other))
    for perm in ("content.read", "qa.read"):
        r = await env.c.get("/admin/v1/lessons/l-02-where-from/difficulty", headers=env.staff(perm))
        assert r.status_code == 200, r.text
        assert {k: r.json()[k] for k in ("too_hard", "hard", "ok", "easy")} == {"too_hard": 1, "hard": 1, "ok": 0,
                                                                                "easy": 1}
        assert r.json()["by_reason"] == {"words": 1, "grammar": 0, "speed": 0, "other": 0, "none": 0}
    assert (await env.c.get("/admin/v1/lessons/l-02-where-from/difficulty",
                            headers=env.staff("dashboard.read"))).status_code == 403
    # сага: отзывы обезличиваются, счётчики остаются
    await env.bus.publish(make_envelope("user.deletion.requested.v1", {
        "user_id": str(user), "request_id": str(uuid.uuid4()), "requested_at": env.now.isoformat()},
        producer="identity-consent"))
    await env.flush()
    rows = await env.sql("SELECT user_id FROM difficulty_reports WHERE session_id = :s", s=uuid.UUID(sid))
    assert rows and all(r[0] is None for r in rows)
    r = await env.c.get("/admin/v1/lessons/l-02-where-from/difficulty", headers=env.staff("qa.read"))
    assert r.json()["too_hard"] == 1 and r.json()["hard"] == 1


async def test_too_hard_rules(micro_env: Env, user: uuid.UUID) -> None:
    env = micro_env
    s = await env.lesson(user, "l-a0-01-letters")  # урок A0: уровень не опускается, лёгкий режим
    r = await env.c.post(f"/internal/v1/sessions/{s['session_id']}/too-hard", headers=env.h(user))
    assert r.status_code == 200 and r.json()["suggested_band"] == "A0" and r.json()["lesson_level"] == "A0"
    await env.post(user, s["session_id"], "cancel")
    # не урок — 409; завершённый урок без «Слишком сложно» — 409; чужая сессия — 404
    sc = await env.start(user, "scenarios/sc-meet-greetings")
    r = await env.c.post(f"/internal/v1/sessions/{sc['session_id']}/too-hard", headers=env.h(user))
    assert r.status_code == 409 and r.json()["details"]["kind"] == "scenario"
    r = await env.c.post(f"/internal/v1/sessions/{sc['session_id']}/too-hard", headers=env.h(uuid.uuid4()))
    assert r.status_code == 404
    await env.post(user, sc["session_id"], "cancel")
    s = await env.lesson(user)
    r = await env.c.post(f"/internal/v1/sessions/{s['session_id']}/difficulty", json={"rating": "ok"},
                         headers=env.h(user))
    assert r.status_code == 409 and r.json()["code"] == "SESSION_STATE"  # урок не завершён
    await play(env, user, s["session_id"], LESSON)
    await env.finish(user, s["session_id"])
    r = await env.c.post(f"/internal/v1/sessions/{s['session_id']}/too-hard", headers=env.h(user))
    assert r.status_code == 409 and r.json()["code"] == "SESSION_STATE"
    r = await env.c.post(f"/internal/v1/sessions/{s['session_id']}/difficulty", json={"rating": "meh"},
                         headers=env.h(user))
    assert r.status_code == 422


async def test_too_hard_in_classic_session_choices_only(env: Env, user: uuid.UUID) -> None:
    """R4: классический урок — «Слишком сложно» тоже переводит ролевую игру на варианты."""
    s = await env.lesson(user)
    sid = s["session_id"]
    await env.current(user, sid)
    r = await env.c.post(f"/internal/v1/sessions/{sid}/too-hard", json={"reason": None}, headers=env.h(user))
    assert r.status_code == 200
    shown = await env.play(user, sid, until="roleplay")
    assert shown[-1]["free_text_allowed"] is False and shown[-1]["choices_first"] is False


async def test_ai_minutes_only_for_own_words(paid_micro: Env) -> None:
    """AT-106: удержание при старте — как в спринте 8; к списанию — только время ответов своими словами."""
    env = paid_micro
    choices, words = uuid.uuid4(), uuid.uuid4()
    for u in (choices, words):
        env.billing.subscribe(u, minutes=300)
    lesson = env.catalog.payload("lesson", "l-02-where-from")
    for u in (choices, words):
        s = await env.lesson(u, "l-02-where-from")
        assert s["ai_mode"] == "full" and s["ai_minutes_left"] is not None
        sid = s["session_id"]
        step = await env.current(u, sid)
        while step["type"] != "done":
            env.now += timedelta(seconds=30)
            if step["type"] == "roleplay" and u == words and step["free_text_allowed"]:
                b: dict[str, Any] = {"text": step["choices"][0]["text_en"]}
            elif step["type"] == "open_answer" and u == choices:
                b = {"dont_know": True}
            else:
                b = body(env, step, lesson)
            step = (await env.answer(u, sid, step, b))["next"]
        await env.finish(u, sid)
    by_user = {e.payload["user_id"]: e.payload for e in await env.events("lesson.session.completed.v1")}
    p_choice, p_words = by_user[str(choices)], by_user[str(words)]
    assert p_choice["billing_hold_id"] and p_choice["minutes"] > 5 and p_choice["billable_minutes"] == 0
    assert p_words["billing_hold_id"] and 1 <= p_words["billable_minutes"] < p_words["minutes"]
    assert env.billing.settle_session(p_choice) == 0 and env.billing.settle_session(p_words) >= 1
    assert len(env.billing.hold_calls()) == 2


async def test_admin_journal_and_stats_without_level_checks(micro_env: Env, user: uuid.UUID) -> None:
    env = micro_env
    s = await env.lesson(user)
    await env.post(user, s["session_id"], "cancel")
    chk = await env.c.post("/internal/v1/level-checks", json={"band": "A1"},
                           headers={**env.h(user), "Idempotency-Key": "lc-admin-001"})
    assert chk.status_code == 201, chk.text
    await env.current(user, chk.json()["session_id"])
    page = (await env.c.get("/admin/v1/lesson-sessions", headers=env.staff("qa.read"))).json()
    assert [x["session_id"] for x in page["items"]] == [s["session_id"]]
    r = await env.c.get(f"/admin/v1/lesson-sessions/{chk.json()['session_id']}", headers=env.staff("qa.read"))
    assert r.status_code == 404
    stats = (await env.c.get("/admin/v1/lesson-sessions/stats", params={"period": "7d"},
                             headers=env.staff("qa.read"))).json()
    assert set(stats["by_kind"]) == {"lesson", "scenario", "media", "review", "reading", "duel"}
    card = (await env.c.get(f"/admin/v1/lesson-sessions/{s['session_id']}", headers=env.staff("qa.read"))).json()
    assert card["lesson_format"]["format"] == "micro" and card["lesson_format"]["part"] == "words"


async def test_practice_steps_have_no_keys_and_solve_is_consistent(micro_env: Env, user: uuid.UUID) -> None:
    env = micro_env
    s = await env.lesson(user, "l-a0-05-family")
    shown = await play(env, user, s["session_id"], "l-a0-05-family")
    lesson = env.catalog.payload("lesson", "l-a0-05-family")
    for step in shown:
        if step["type"] == "item" and step["item"]["practice"] and step["stage"] != "retrieval":
            assert solve(env, step, lesson) != spoil(env, step, lesson)
    assert shown[-1]["type"] == "done"
