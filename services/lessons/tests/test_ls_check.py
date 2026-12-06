"""Спринт 11 · поток R: «Проверка урока» в итогах (bff.ts «Спринт 11 · поток R», LessonSummary.check) — контрольные
задания урока с отметкой сразу после finish (проверка кодом по ключу версии урока, без ожидания оценки), ваш ответ →
верный, тип ошибки по кодам ec.*, «Правило урока» — текст этапа «объяснение»; оценка assessment дополняет (правильность
из её items, уточнённый тип из key_errors), но не заменяет; «Исправить ошибки» — kind review с plan.mode fix:
только неверные задания, правильность сразу, без assessment, «Исправлено N из M»; ошибки — в очередь повторения сразу.
Короткий (micro) и классический урок, ребёнок, узбекский (uz_key, К5 — тексты ru-uz по-русски) и китайский."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import pytest
from conftest import Env
from ls_testkit import SEED_DATA, UZ_DATA, assert_no_keys, load_zh, wrong_answer
from micro_kit import body, play, shown_index

from tilhero_lessons.domain import lesson_check
from tilhero_lessons.domain.content import normalize_gap

LESSON = "l-01-greetings"
CONTROL = {c["item_id"]: c for c in SEED_DATA["lesson"][LESSON]["control_items"]}
RULE = next(s for s in SEED_DATA["lesson"][LESSON]["stages"] if s["type"] == "explanation")["instructions"]
WRONG = frozenset({"l-01-c2", "l-01-c3"})  # gap_fill (en.gram.to-be) и order_words
UZ = {"pair_id": "ru-uz"}
UZ_A1 = "uz-l-a1-01-tanishuv"
UZ_LESSON = UZ_DATA["lesson"][UZ_A1]
ZH = {"pair_id": "ru-zh"}
ZH_LESSON = "zh-l-a1-01-meet"


async def _classic(env: Env, user: uuid.UUID, *, wrong: frozenset[str] | set[str] = frozenset(),
                   dont_know: frozenset[str] | set[str] = frozenset(), **hk: Any) -> str:
    """Классический урок до шага done: на задания проверки из wrong — неверный ответ, из dont_know — «не знаю»."""
    s = await env.lesson(user, LESSON, **hk)
    sid = str(s["session_id"])
    step = await env.current(user, sid, **hk)
    while step["type"] != "done":
        body = env.body_for(step)
        if step["type"] == "item" and step["stage"] == "assessment":
            if step["item"]["item_id"] in wrong:
                body = {"answer": wrong_answer(step["item"])}
            elif step["item"]["item_id"] in dont_know:
                body = {"dont_know": True}
        env.now += timedelta(seconds=30)
        step = (await env.answer(user, sid, step, body, **hk))["next"]
    return sid


async def _summary(env: Env, user: uuid.UUID, sid: str, **hk: Any) -> dict[str, Any]:
    r = await env.c.get(f"/internal/v1/sessions/{sid}/summary", headers=env.h(user, **hk))
    assert r.status_code == 200, r.text
    assert_no_keys(r.json())
    return dict(r.json())


async def _fix(env: Env, user: uuid.UUID, sid: str, *, key: str | None = None, expect: int = 201,
               **hk: Any) -> dict[str, Any]:
    r = await env.c.post(f"/internal/v1/sessions/{sid}/fix",
                         headers={**env.h(user, **hk), "Idempotency-Key": key or f"fix-{uuid.uuid4()}"})
    assert r.status_code == expect, r.text
    assert_no_keys(r.json())
    return dict(r.json())


async def _plan(env: Env, sid: str) -> dict[str, Any]:
    [(plan,)] = await env.sql("SELECT plan FROM sessions WHERE session_id = :sid", sid=uuid.UUID(sid))
    return dict(plan)


# ---------------------------------------------------------------- без БД: тип ошибки, правило, сверка с оценкой


@pytest.mark.parametrize(("item", "expected"), [
    ({"type": "order_words", "skill_id": "en.gram.question-form"}, "word_order"),
    ({"type": "gap_fill", "skill_id": "en.gram.to-be"}, "grammar"),
    ({"type": "single_choice", "skill_id": "uz.a1.grammar.case-da"}, "grammar"),
    ({"type": "gap_fill", "skill_id": "en.func.greet"}, "gap_fill"),
    ({"type": "translate_choice", "skill_id": "en.voc.food"}, "vocabulary"),
    ({"type": "single_choice", "skill_id": "zh.a0.vocabulary.first-words"}, "vocabulary"),
    ({"type": "single_choice", "skill_id": "en.func.greet"}, "wrong_choice"),
    ({"type": "single_choice", "skill_id": ""}, "wrong_choice"),
])
def test_error_type_plain_words(item: dict[str, Any], expected: str) -> None:
    assert lesson_check.error_type(item) == expected


def test_rule_by_content_locales() -> None:
    lesson = SEED_DATA["lesson"][LESSON]
    assert lesson_check.rule_of(lesson, ("ru", "uz")) == {"ru": RULE["ru"], "uz": RULE["uz"]}
    assert lesson_check.rule_of(lesson, ("ru",)) == {"ru": RULE["ru"], "uz": ""}  # К5: ru-uz — только RU
    assert lesson_check.rule_of({"stages": []}, ("ru", "uz")) is None


def test_typographic_apostrophe_in_gap_is_right() -> None:
    """Как assessment: iOS ставит ’ — «I’m» = «I'm»; полноширинные знаки китайского — как обычные."""
    assert normalize_gap("I’m") == normalize_gap("I'm") == "i'm"
    assert normalize_gap("你好！") == normalize_gap("你好")


def test_view_reconciles_with_evaluation() -> None:
    stored = {"mode": "lesson", "rule": None, "items": [
        {"item_id": "a", "prompt_en": "p", "instruction": {"ru": "x", "uz": "y"}, "your_answer": "1",
         "correct": True, "hinted": False, "correct_answer": "1", "error_type": "wrong_choice"},
        {"item_id": "b", "prompt_en": "q", "instruction": {"ru": "x", "uz": "y"}, "your_answer": "zz",
         "correct": False, "hinted": True, "correct_answer": "is", "error_type": "gap_fill"},
        {"item_id": "c", "prompt_en": "r", "instruction": {"ru": "x", "uz": "y"}, "your_answer": "b a",
         "correct": False, "hinted": False, "correct_answer": "a b", "error_type": "word_order"}]}
    alone = lesson_check.view(stored, None, completed=True)
    assert alone is not None
    assert (alone["total"], alone["correct"], alone["can_fix"]) == (3, 1, True)
    assert alone["items"][0]["correct_answer"] is None and alone["items"][0]["error_type"] is None
    assert alone["items"][1] == {**stored["items"][1]}
    # оценка: «a» неверно (апелляция), «b» верно; key_errors уточняют тип «c» (общий код — не уточняет)
    ev = {"items": [{"item_id": "a", "correct": False, "correct_answer": "2"}, {"item_id": "b", "correct": True}],
          "key_errors": [{"turn_id": "c", "error_code": "article"}, {"turn_id": "a", "error_code": "wrong_choice"}]}
    out = lesson_check.view(stored, ev, completed=True)
    assert out is not None
    a, b, c = out["items"]
    assert (a["correct"], a["correct_answer"], a["error_type"]) == (False, "1", "wrong_choice")
    assert (b["correct"], b["correct_answer"], b["error_type"], b["hinted"]) == (True, None, None, True)
    assert c["error_type"] == "article"
    assert (out["correct"], out["total"]) == (1, 3)
    assert lesson_check.view(stored, None, completed=False)["can_fix"] is False  # type: ignore[index]
    assert lesson_check.view(None, ev, completed=True) is None


# ---------------------------------------------------------------- классический урок


async def test_check_right_after_finish_without_evaluation(env: Env, user: uuid.UUID) -> None:
    """Оценки нет (assessment недоступен) — проверка уже в итогах: ✓/✗, счёт, ваш ответ → верный, тип ошибки,
    правило урока; неверные задания — в очереди повторения сразу. Пришла оценка — проверка та же."""
    env.assessment.mode = "down"
    sid = await _classic(env, user, wrong=WRONG)
    summary = await env.finish(user, sid)
    assert summary["evaluation"] is None
    check = summary["check"]
    assert (check["mode"], check["total"], check["correct"], check["can_fix"]) == ("lesson", 5, 3, True)
    assert "lang" not in check
    assert check["rule"] == {"ru": RULE["ru"], "uz": RULE["uz"]}
    assert [i["item_id"] for i in check["items"]] == list(CONTROL)
    by_id = {i["item_id"]: i for i in check["items"]}
    gap, order = by_id["l-01-c2"], by_id["l-01-c3"]
    assert (gap["correct"], gap["your_answer"], gap["correct_answer"], gap["error_type"]) == (
        False, "zzz", CONTROL["l-01-c2"]["answer"][0], "grammar")
    assert order["error_type"] == "word_order" and order["correct"] is False
    assert order["correct_answer"] == " ".join(CONTROL["l-01-c3"]["answer"])
    assert order["your_answer"] == " ".join(reversed(CONTROL["l-01-c3"]["answer"]))
    assert gap["instruction"] == CONTROL["l-01-c2"]["instruction"]
    assert gap["prompt_en"] == CONTROL["l-01-c2"]["prompt_en"]
    for item_id in set(CONTROL) - WRONG:
        right = by_id[item_id]
        assert right["correct"] is True and right["correct_answer"] is None and right["error_type"] is None
        assert right["your_answer"] and right["hinted"] is False
    rows = await env.sql("SELECT item_id, reason FROM review_items WHERE user_id = :u ORDER BY item_id", u=user)
    assert [tuple(r) for r in rows] == [("l-01-c2", "wrong"), ("l-01-c3", "wrong")]
    # оценка пришла (tick): та же проверка, assessment согласен; запись очереди не дублируется
    env.assessment.mode = "ok"
    env.now += timedelta(minutes=15)
    assert (await env.tick())["evaluations_sent"] == 1
    later = await _summary(env, user, sid)
    assert later["evaluation"] is not None and later["check"] == check
    rows = await env.sql("SELECT count(*) FROM review_items WHERE user_id = :u", u=user)
    assert rows[0][0] == 2


async def test_check_all_right_and_dont_know(env: Env, user: uuid.UUID) -> None:
    sid = await _classic(env, user)
    check = (await env.finish(user, sid))["check"]
    assert (check["correct"], check["total"], check["can_fix"]) == (5, 5, False)
    assert all(i["correct"] and i["error_type"] is None for i in check["items"])
    assert (await _fix(env, user, sid, expect=409))["code"] == "NOTHING_TO_REVIEW"  # исправлять нечего
    other = uuid.uuid4()
    sid2 = await _classic(env, other, dont_know={"l-01-c1"})
    c1 = (await env.finish(other, sid2))["check"]["items"][0]
    assert (c1["correct"], c1["your_answer"], c1["error_type"]) == (False, None, "wrong_choice")
    assert c1["correct_answer"] == CONTROL["l-01-c1"]["options"][CONTROL["l-01-c1"]["answer"]]


async def test_evaluation_refines_check(env: Env, user: uuid.UUID) -> None:
    """Оценка дополняет проверку: правильность — из её items (переоценка), тип — из key_errors с точным кодом."""
    sid = await _classic(env, user, wrong=WRONG)
    first = await env.finish(user, sid)
    assert first["check"]["correct"] == 3 and first["evaluation"] is not None
    items = [dict(i, correct=True, correct_answer=None) if i["item_id"] == "l-01-c3" else i
             for i in first["evaluation"]["items"]]
    env.assessment.reevaluated[sid] = {
        "items": items, "key_errors": [{"turn_id": "l-01-c2", "evidence": "zzz", "correction": "is",
                                        "error_code": "missing_be", "severity": "medium"}]}
    check = (await _summary(env, user, sid))["check"]
    by_id = {i["item_id"]: i for i in check["items"]}
    assert (check["correct"], check["total"]) == (4, 5)
    assert by_id["l-01-c3"]["correct"] is True and by_id["l-01-c3"]["error_type"] is None
    assert by_id["l-01-c2"]["error_type"] == "missing_be"


async def test_check_kept_for_kids(env: Env, user: uuid.UUID) -> None:
    """Ребёнок: те же данные (формулировки упрощает Mini App)."""
    env.child(user)
    sid = await _classic(env, user, wrong={"l-01-c1"})
    summary = await env.finish(user, sid)
    check = summary["check"]
    assert (check["total"], check["correct"], check["can_fix"]) == (5, 4, True)
    assert check["items"][0]["error_type"] == "wrong_choice" and check["rule"]["ru"]
    fix = await _fix(env, user, sid)
    assert fix["kind"] == "review" and fix["ai_mode"] == "choices"


# ---------------------------------------------------------------- «Исправить ошибки»


async def test_fix_mistakes_practice(env: Env, user: uuid.UUID) -> None:
    """Сразу после finish (оценки ещё нет): только неверные задания, правильность сразу, без подсказок и без
    assessment; итог — «Исправлено N из M»; повтор ключа — та же сессия; можно ещё раз, пока есть ошибки."""
    env.assessment.mode = "down"
    sid = await _classic(env, user, wrong=WRONG)
    await env.finish(user, sid)
    key = f"fix-{uuid.uuid4()}"
    fix = await _fix(env, user, sid, key=key)
    again = await env.c.post(f"/internal/v1/sessions/{sid}/fix", headers={**env.h(user), "Idempotency-Key": key})
    assert again.status_code == 200 and again.json()["session_id"] == fix["session_id"]
    assert fix["kind"] == "review" and fix["lesson_id"] == LESSON and fix["format"] == "classic"
    fid = fix["session_id"]
    plan = await _plan(env, fid)
    assert plan["mode"] == "fix" and [u["item_id"] for u in plan["stages"][0]["units"]] == ["l-01-c2", "l-01-c3"]
    step = await env.current(user, fid)
    assert step["item"]["item_id"] == "l-01-c2" and step["graded_later"] is False and step["hint_available"] is False
    assert step["item"]["practice"] is True
    r = await env.c.post(f"/internal/v1/sessions/{fid}/steps/{step['step_id']}/hint", headers=env.h(user))
    assert r.status_code == 409 and r.json()["code"] == "HINTS_NOT_ALLOWED"
    res = await env.answer(user, fid, step, {"answer": CONTROL["l-01-c2"]["answer"][0]})
    assert res["feedback"] == {"correct": True, "correct_answer": None}
    step = res["next"]
    res = await env.answer(user, fid, step, {"answer": wrong_answer(step["item"])})
    assert res["feedback"] == {"correct": False, "correct_answer": " ".join(CONTROL["l-01-c3"]["answer"])}
    assert res["next"]["type"] == "done"
    asked = len(env.assessment.requests)
    done = await env.finish(user, fid)
    assert len(env.assessment.requests) == asked  # без новой оценки
    assert done["evaluation"] is None and done["kind"] == "review" and done["can_review"] is False
    check = done["check"]
    assert (check["mode"], check["correct"], check["total"], check["can_fix"]) == ("fix", 1, 2, True)
    assert [i["item_id"] for i in check["items"] if not i["correct"]] == ["l-01-c3"]
    assert await env.finish(user, fid) == done  # повтор finish — тот же итог
    assert (await _summary(env, user, fid)) == done
    [(status,)] = await env.sql("SELECT evaluation_status FROM sessions WHERE session_id = :s", s=uuid.UUID(fid))
    assert status == "none"  # tick оценку не досылает
    ev = [e for e in await env.events("lesson.session.completed.v1", user) if e.payload["session_id"] == fid]
    assert len(ev) == 1 and ev[0].payload["kind"] == "review" and ev[0].payload["practice_only"] is True
    assert ev[0].payload["evaluation_id"] is None
    # ещё раз — из итогов «Исправить ошибки»: осталось одно задание
    fix2 = await _fix(env, user, fid)
    plan2 = await _plan(env, fix2["session_id"])
    assert [u["item_id"] for u in plan2["stages"][0]["units"]] == ["l-01-c3"]


async def test_fix_guards(env: Env, user: uuid.UUID) -> None:
    sid = await _classic(env, user, wrong=WRONG)
    assert (await _fix(env, user, sid, expect=409))["code"] == "NOTHING_TO_REVIEW"  # урок не завершён
    await env.finish(user, sid)
    assert (await _fix(env, uuid.uuid4(), sid, expect=404))["code"] == "SESSION_NOT_FOUND"  # чужая
    r = await env.c.post(f"/internal/v1/sessions/{sid}/fix", headers=env.h(user))
    assert r.status_code == 400  # Idempotency-Key обязателен
    s = await env.lesson(user, "l-02-where-from")  # незавершённое занятие — 409 SESSION_ACTIVE
    r = await env.c.post(f"/internal/v1/sessions/{sid}/fix",
                         headers={**env.h(user), "Idempotency-Key": f"fix-{uuid.uuid4()}"})
    assert r.status_code == 409 and r.json()["code"] == "SESSION_ACTIVE"
    await env.post(user, s["session_id"], "cancel")
    review = await env.c.post(f"/internal/v1/sessions/{sid}/review",
                              headers={**env.h(user), "Idempotency-Key": f"rv-{uuid.uuid4()}"})
    assert review.status_code == 201  # «Повторить упражнения» (с оценкой) — как раньше, без проверки
    rid = review.json()["session_id"]
    await env.play(user, rid)
    assert (await env.finish(user, rid))["check"] is None


async def test_check_seen_marks_retake_and_redaction(env: Env, user: uuid.UUID) -> None:
    """Верный ответ показан проверкой — в новой сессии урока задание уходит в оценку с пометкой (R2-01); через
    TEXT_RETENTION_DAYS ответ ученика в проверке стирается (отметки остаются)."""
    env.assessment.mode = "down"
    sid = await _classic(env, user, wrong={"l-01-c4"})
    await env.finish(user, sid)
    env.assessment.mode = "ok"
    sid2 = await _classic(env, user)
    second = await env.finish(user, sid2)
    assert {i["item_id"] for i in second["check"]["items"] if i["hinted"]} == {"l-01-c4"}
    assert all(i["correct"] for i in second["check"]["items"])
    env.now += timedelta(days=91)
    await env.tick()
    redacted = await _summary(env, user, sid)
    assert all(i["your_answer"] is None for i in redacted["check"]["items"])
    assert redacted["check"]["correct"] == 4


# ---------------------------------------------------------------- короткий урок, узбекский, китайский


async def test_check_micro_lesson(micro_env: Env, user: uuid.UUID) -> None:
    env = micro_env
    s = await env.lesson(user, LESSON)
    assert s["format"] == "micro"
    sid = s["session_id"]
    await play(env, user, sid, LESSON, wrong_items={"l-01-c5"})
    env.now += timedelta(seconds=30)
    check = (await env.finish(user, sid))["check"]
    assert (check["mode"], check["correct"], check["total"]) == ("lesson", 4, 5)
    bad = next(i for i in check["items"] if not i["correct"])
    assert bad["item_id"] == "l-01-c5" and bad["error_type"] == "grammar"  # en.gram.pronouns-possessives
    # учебные задания частей 1–2 в проверку не входят — только контрольные
    assert {i["item_id"] for i in check["items"]} == set(CONTROL)


async def test_check_uzbek(uz_env: Env, user: uuid.UUID) -> None:
    """Узбекский: lang uz, тексты ru-uz — по-русски (К5), ввод пропуска с любым апострофом — верно (uz_key), ответ — в
    каноне; пропущенный тутук — неверно с верным написанием; «Исправить ошибки» — тот же язык."""
    env = uz_env
    s = await env.lesson(user, UZ_A1, params=UZ)
    sid = s["session_id"]
    shown = await play(env, user, sid, UZ_A1, until="item")
    step = shown[-1]
    while step["type"] != "done":
        if step["type"] == "item" and step["stage"] == "assessment":
            item_id = step["item"]["item_id"]
            ans = ({"answer": "O'zbek"} if item_id.endswith("-c4") else {"answer": "manosi"}
                    if item_id.endswith("-c5") else None)
            if ans is None:  # M11-1: варианты выбора перемешаны — верный по тексту (как ученик)
                c = next(x for x in UZ_LESSON["control_items"] if x["item_id"] == item_id)
                ans = {"answer": shown_index(step["item"], c) if isinstance(c["answer"], int) else c["answer"]}
            res = await env.answer(user, sid, step, ans)
        else:
            res = await env.answer(user, sid, step, body(env, step, env.catalog.payload("lesson", UZ_A1)))
        step = res["next"]
    env.now += timedelta(seconds=30)
    check = (await env.finish(user, sid))["check"]
    assert check["lang"] == "uz" and (check["correct"], check["total"]) == (5, 6)
    by_id = {i["item_id"].rsplit("-", 1)[1]: i for i in check["items"]}
    assert by_id["c4"]["correct"] is True and by_id["c4"]["your_answer"] == "Oʻzbek"
    assert (by_id["c5"]["correct"], by_id["c5"]["correct_answer"], by_id["c5"]["error_type"]) == (
        False, "maʼnosi", "gap_fill")
    assert all(i["instruction"]["uz"] == "" and i["instruction"]["ru"] for i in check["items"])
    expl = next(x for x in UZ_LESSON["stages"] if x["type"] == "explanation")["instructions"]["ru"]
    assert check["rule"] == {"ru": expl, "uz": ""}
    fix = await _fix(env, user, sid)
    assert fix["lang"] == "uz" and fix["kind"] == "review"
    step = await env.current(user, fix["session_id"])
    assert step["item"]["lang"] == "uz" and step["item"]["item_id"].endswith("-c5")
    res = await env.answer(user, fix["session_id"], step, {"answer": "ma’nosi"})  # ’ — тот же тутук
    assert res["feedback"] == {"correct": True, "correct_answer": None}
    done = await env.finish(user, fix["session_id"])
    assert (done["check"]["correct"], done["check"]["total"], done["check"]["lang"]) == (1, 1, "uz")


async def test_check_chinese(uz_env: Env, user: uuid.UUID) -> None:
    env = uz_env
    s = await env.lesson(user, ZH_LESSON, params=ZH)
    sid = s["session_id"]
    zh_items = [c["item_id"] for c in load_zh()["lesson"][ZH_LESSON]["control_items"]]
    await play(env, user, sid, ZH_LESSON, wrong_items={zh_items[0]})
    env.now += timedelta(seconds=30)
    check = (await env.finish(user, sid))["check"]
    assert check["lang"] == "zh" and check["total"] == len(zh_items) and check["correct"] == len(zh_items) - 1
    assert [i["item_id"] for i in check["items"] if not i["correct"]] == [zh_items[0]]


# ---------------------------------------------------------------- ревью спринта 11 (🟢4): аварийный рычаг


async def test_lesson_check_disabled_lever(user: uuid.UUID) -> None:
    """LESSON_CHECK_ENABLED=false: итоги урока — check null (и у проверки, сохранённой до выключения), очередь
    повторения — только после оценки (как до спринта 11), «Исправить ошибки» — 404; оценка и навыки — как раньше."""
    from conftest import make_env

    async with make_env(lesson_check_enabled=False) as env:
        assert env.settings.lesson_check_enabled is False
        sid = await _classic(env, user, wrong=WRONG)
        env.assessment.mode = "down"  # без оценки: проверка урока не строится, очереди нет
        summary = await env.finish(user, sid)
        assert summary["check"] is None and summary["evaluation"] is None
        [(queued,)] = await env.sql("SELECT count(*) FROM review_items WHERE user_id = :u", u=user)
        assert queued == 0
        r = await env.c.post(f"/internal/v1/sessions/{sid}/fix",
                             headers={**env.h(user), "Idempotency-Key": "fix-lever-off"})
        assert r.status_code == 404 and r.json()["code"] == "SESSION_NOT_FOUND", r.text
        # проверка, сохранённая до выключения рычага, наружу тоже не отдаётся
        await env.sql("UPDATE sessions SET summary = summary || CAST(:c AS jsonb) WHERE session_id = :s",
                      c='{"check": {"mode": "lesson", "rule": null, "items": []}}', s=uuid.UUID(sid))
        assert (await _summary(env, user, sid))["check"] is None
