"""Спринт 9: короткий урок (INTERNAL_API §2.1, К1–К3, К5, AT-103) — сборка трёх частей на всех уроках сида
(24 en-core + 8 A0), минимумы, учебные задания с правильностью сразу, карточка с минутами частей, сквозной урок,
practice в запросе оценки, совместимость классических сессий (R4)."""

from __future__ import annotations

import re
import uuid
from datetime import timedelta
from typing import Any

import pytest
from conftest import Env, make_settings
from ls_testkit import A0_DATA, SEED_DATA, all_lessons, assert_no_keys
from micro_kit import play, solve, spoil
from pydantic import ValidationError

from tilhero_lessons.domain import micro
from tilhero_lessons.domain.content import distance_to_end

LESSONS = all_lessons()
SCENARIOS = {**SEED_DATA["scenario"], **A0_DATA.get("scenario", {})}


def _items(lesson: dict[str, Any], plan: list[dict[str, Any]], *, easy: bool) -> list[tuple[dict[str, Any], dict]]:
    out = []
    for stage in plan:
        for n, unit in enumerate(stage["units"]):
            if unit["t"] == "practice":
                out.append(micro.make_item(lesson, unit, seed="seed-x", salt=f"{stage['type']}{n}", locale="ru",
                                           easy=easy))
    return out


def test_seed_has_32_lessons() -> None:
    assert len(SEED_DATA["lesson"]) == 24
    assert len([k for k in A0_DATA.get("lesson", {}) if k.startswith("l-a0-")]) == 8
    assert len(LESSONS) == 32


@pytest.mark.parametrize("lesson_id", sorted(LESSONS))
def test_parts_assembled_for_every_seed_lesson(lesson_id: str) -> None:
    lesson = LESSONS[lesson_id]
    words, examples = lesson["key_words"], lesson["examples"]
    plan = micro.build_plan(lesson, seed="seed-x", retrieval=[{"t": "notice"}], has_scenario=True,
                            assessment=[{"t": "item", "src": "lesson", "item_id": c["item_id"]}
                                        for c in lesson["control_items"]])
    assert [(s["type"], s["part"]) for s in plan] == [
        ("retrieval", "words"), ("words", "words"), ("phrases", "phrases"), ("roleplay", "dialogue"),
        ("assessment", "dialogue"), ("summary", "dialogue")]
    assert plan[0]["units"] == []  # «повторять нечего» — без notice
    w = plan[1]["units"]
    intros = [u for u in w if u["t"] == "word_intro"]
    assert all(3 <= len(u["words"]) <= 4 for u in intros) and sum(len(u["words"]) for u in intros) == len(words)
    word_items = [u for u in w if u["t"] == "practice" and u["kind"] in micro.WORD_KINDS]
    assert [u["word"] for u in word_items] == list(range(len(words)))
    assert {u["kind"] for u in word_items} == set(micro.WORD_KINDS)
    assert [u["t"] for u in w[-3:]] == ["practice", "requeue", "part_done"] and w[-3]["kind"] == "match_pairs"
    p = plan[2]["units"]
    assert p[0]["t"] == "tip" and [u["t"] for u in p[-2:]] == ["requeue", "part_done"]
    kinds = [u["kind"] for u in p if u["t"] == "practice"]
    assert kinds[-1] == "meaning_choice" and 1 <= len(kinds[:-1]) <= 4
    assert {"assemble", "gap_fill"} <= set(kinds) or len(examples) < 2
    # подсказка: 1–2 предложения инструкции объяснения, на обоих языках
    tip = micro.tip_payload(lesson, True)
    for lang in ("ru", "uz"):
        full = " ".join(micro.explanation_instructions(lesson)[lang].split())
        assert tip["text"][lang] and full.startswith(tip["text"][lang]), tip["text"][lang]
        assert len(micro.sentences(tip["text"][lang])) <= 2
        assert tip["text"][lang].count("(") == tip["text"][lang].count(")")
    assert 1 <= len(tip["examples"]) <= 2
    # каждое учебное задание собирается: 4 варианта (лёгкий режим — 3), верный — среди них, ключ — только в ref
    for easy in (False, True):
        for view, ref in _items(lesson, plan, easy=easy):
            assert_no_keys(view)
            assert view["practice"] is True and view["easy"] is easy and (view["auto_hint"] is not None) is easy
            kind = view["item_type"]
            if kind in ("meaning_choice", "en_choice", "listen_choice", "gap_fill"):
                assert 2 <= len(view["options"]) <= (3 if easy else 4) and 0 <= ref["correct"] < len(view["options"])
                assert len(view["options"]) == len(set(o.casefold() for o in view["options"]))
            if kind == "listen_choice":
                assert view["speech_text"] and re.search("[A-Za-z]", view["speech_text"])
            if kind == "gap_fill":
                assert "___" in view["prompt_en"] and view["options"][ref["correct"]] == ref["answer"]
            if kind == "assemble":
                assert 3 <= len(ref["tokens"]) <= 12 and sorted(view["options"]) == sorted(ref["tokens"])
                assert view["options"] != ref["tokens"]
            if kind == "match_pairs":
                n = len(view["pairs"]["left"])
                assert n == min(len(words), 4 if easy else 5) and len(view["pairs"]["right"]) == n
    # минуты частей: «Слова» ≈ 5, «Фразы» 2–5, «Диалог и проверка» ≈ 5–8
    scenario = SCENARIOS[lesson["scenario_id"]]
    parts = micro.parts_minutes(lesson, scenario)
    assert [x["part"] for x in parts] == ["words", "phrases", "dialogue"]
    m = {x["part"]: x["minutes"] for x in parts}
    assert 3 <= m["words"] <= 7 and 2 <= m["phrases"] <= 5 and 3 <= m["dialogue"] <= 9, m
    replies = distance_to_end(scenario, scenario["start_node"])
    assert m["dialogue"] == max(1, int((replies * 40 + len(lesson["control_items"]) * 30) / 60 + 0.5))


def _lesson(n_words: int, n_examples: int) -> dict[str, Any]:
    base = LESSONS["l-01-greetings"]
    return {**base, "key_words": base["key_words"][:n_words], "examples": base["examples"][:n_examples]}


def test_minimums_of_parts() -> None:
    # < 4 ключевых слов — пары по всем, что есть (3); 2 слова — без пар
    three = micro.words_units(_lesson(3, 2))
    pairs = [u for u in three if u.get("kind") == "match_pairs"]
    assert len(pairs) == 1 and pairs[0]["words"] == [0, 1, 2]
    view, _ = micro.make_item(_lesson(3, 2), pairs[0], seed="s", salt="1", locale="ru", easy=False)
    assert len(view["pairs"]["left"]) == 3
    assert not [u for u in micro.words_units(_lesson(2, 2)) if u.get("kind") == "match_pairs"]
    # 10 слов: 4 + 3 + 3; пар — 5 (лёгкий режим — 4)
    assert [len(g) for g in micro.groups(10)] == [4, 3, 3] and [len(g) for g in micro.groups(8)] == [4, 4]
    # нет примеров — «Фразы» = подсказка и значение ключевых слов
    phrases = micro.phrases_units(_lesson(10, 0), "seed")
    assert phrases[0]["t"] == "tip"
    assert [u["kind"] for u in phrases if u["t"] == "practice"] == ["meaning_choice"] * 3
    assert all(u.get("word") is not None for u in phrases if u["t"] == "practice")
    # нет сценария — часть «Диалог и проверка» без ролевой игры
    plan = micro.build_plan(_lesson(10, 4), seed="s", retrieval=[], has_scenario=False, assessment=[])
    assert plan[3] == {"type": "roleplay", "part": "dialogue", "units": []}


async def test_card_shows_three_parts(micro_env: Env, user: uuid.UUID) -> None:
    r = await micro_env.c.get("/internal/v1/lessons/l-a0-02-numbers/card", headers=micro_env.h(user))
    assert r.status_code == 200, r.text
    card = r.json()
    assert card["format"] == "micro" and [p["part"] for p in card["parts"]] == ["words", "phrases", "dialogue"]
    assert card["parts"] == micro.parts_minutes(LESSONS["l-a0-02-numbers"], SCENARIOS["sc-a0-numbers"])
    # пакет для карточек списков (learning-plan, telegram-bff); неопубликованный урок — не в ответе
    micro_env.catalog.unpublish("lesson", "l-02-where-from")
    for issuer in ("learning-plan", "telegram-bff"):
        r = await micro_env.c.get("/internal/v1/lessons/parts", params={"ids": "l-01-greetings,l-02-where-from"},
                                  headers=micro_env.h(user, issuer=issuer))
        assert r.status_code == 200, r.text
        assert [x["lesson_id"] for x in r.json()["items"]] == ["l-01-greetings"]
        assert r.json()["items"][0]["format"] == "micro" and len(r.json()["items"][0]["parts"]) == 3
    r = await micro_env.c.get("/internal/v1/lessons/parts", params={"ids": "l-01-greetings"},
                              headers=micro_env.h(user, issuer="memory"))
    assert r.status_code == 403


async def test_micro_lesson_end_to_end(micro_env: Env, user: uuid.UUID) -> None:
    env = micro_env
    s = await env.lesson(user)
    sid = s["session_id"]
    assert s["format"] == "micro" and s["easy_mode"] is False and s["level_band"] is None
    assert s["part"] == {"code": "words", "index": 1, "total": 3}
    assert [x["type"] for x in s["stages"]] == ["retrieval", "words", "phrases", "roleplay", "assessment", "summary"]
    shown = await play(env, user, sid, "l-01-greetings")
    types = [(x["stage"], x["type"]) for x in shown]
    # «Слова»: знакомство группами по 4/3/3 с озвучкой → задание на каждое слово → пары → «Часть 1 из 3 готова»
    intros = [x for x in shown if x["type"] == "word_intro"]
    assert [len(x["words"]) for x in intros] == [4, 3, 3] and [x["group"] for x in intros] == [1, 2, 3]
    assert all(x["groups"] == 3 and w["speech_text"] and w["word_id"].startswith("kw-")
               for x in intros for w in x["words"])
    words_items = [x for x in shown if x["stage"] == "words" and x["type"] == "item"]
    kinds = [x["item"]["item_type"] for x in words_items]
    assert kinds[:3] == ["meaning_choice", "en_choice", "listen_choice"] and kinds[-1] == "match_pairs"
    # всё верно без подсказок: группа 1 — 4 задания; на 5-м верном подряд (1-е задание группы 2) остаток группы
    # пропускается («освоено»), в группе 3 — так же; знакомство и пары не пропускаются
    assert len(words_items) == 4 + 1 + 1 + 1
    assert all(x["item"]["practice"] and not x["graded_later"] for x in words_items)
    assert all(x["hint_available"] for x in words_items)
    assert all(len(x["item"]["options"]) == 4 for x in words_items[:-1])
    assert len(words_items[-1]["item"]["pairs"]["left"]) == 5
    done = [x for x in shown if x["type"] == "part_done"]
    assert [(d["part"], d["part_index"], d["parts_total"], d["next_part"]) for d in done] == [
        ("words", 1, 3, "phrases"), ("phrases", 2, 3, "dialogue")]
    assert done[0]["correct"] == done[0]["total"] == 7
    # «Фразы»: подсказка ≤ 2 предложений → сборка и пропуск слова → значение фразы
    i = types.index(("phrases", "tip"))
    tip = shown[i]
    assert tip["can_simplify"] is True and tip["text"]["ru"].startswith("Посмотрите, как строится знакомство")
    phr = [x["item"]["item_type"] for x in shown if x["stage"] == "phrases" and x["type"] == "item"]
    assert phr[0] == "assemble" and "gap_fill" in phr and phr[-1] == "meaning_choice"
    # «Диалог и проверка»: ролевая игра на вариантах (A0 — сначала варианты), проверка без подсказок, открытое задание
    rp = [x for x in shown if x["type"] == "roleplay"]
    assert rp and all(x["choices_first"] is True and x["free_text_allowed"] is True for x in rp)
    checks = [x for x in shown if x["stage"] == "assessment" and x["type"] == "item"]
    assert len(checks) == 5 and all(x["graded_later"] and not x["item"]["practice"] for x in checks)
    assert shown[-2]["type"] == "open_answer" and shown[-1]["type"] == "done"
    view = (await env.c.get(f"/internal/v1/sessions/{sid}", headers=env.h(user))).json()
    assert view["part"] == {"code": "dialogue", "index": 3, "total": 3}
    summary = await env.finish(user, sid)
    assert summary["status"] == "completed" and summary["evaluation"]["passed"] is True
    [req] = env.assessment.requests
    assert [a["item_id"] for a in req["answers"]] == [f"l-01-c{i}" for i in range(1, 6)]
    assert len(req["practice"]) == 11 + len(phr)
    skipped = [p for p in req["practice"] if p["result"] == "skipped"]
    assert len(skipped) == 4 and all(p["skip_reason"] == "mastered" for p in skipped)
    assert all(p["result"] == "correct" for p in req["practice"] if p not in skipped)
    assert {p["part"] for p in req["practice"]} == {"words", "phrases"}
    schemas = pytest.importorskip("tilhero_assessment.schemas")
    schemas.EvaluationRequestIn.model_validate(req)  # assessment принимает practice (на зачёт не влияет)
    assert not [r for r in env.ai.requests]  # ИИ не вызывался


async def test_kids_a0_lesson_choices_only(micro_env: Env, user: uuid.UUID) -> None:
    env = micro_env
    env.child(user)
    s = await env.lesson(user, "l-a0-02-numbers")
    shown = await play(env, user, s["session_id"], "l-a0-02-numbers")
    rp = [x for x in shown if x["type"] == "roleplay"]
    assert rp and all(x["choices_first"] is True and x["free_text_allowed"] is False for x in rp)
    assert not [x for x in shown if x["type"] == "open_answer"]
    assert (await env.finish(user, s["session_id"]))["status"] == "completed"


async def test_practice_feedback_hint_and_invalid_answers(micro_env: Env, user: uuid.UUID) -> None:
    env = micro_env
    lesson = env.catalog.payload("lesson", "l-01-greetings")
    s = await env.lesson(user)
    sid = s["session_id"]
    shown = await play(env, user, sid, "l-01-greetings", until="item")
    step = shown[-1]
    r = await env.c.post(f"/internal/v1/sessions/{sid}/steps/{step['step_id']}/hint", headers=env.h(user))
    assert r.status_code == 200 and r.json()["hint"]["ru"].startswith("Пример:")
    bad = await env.c.post(f"/internal/v1/sessions/{sid}/steps/{step['step_id']}", json={"pairs": [[0, 0]]},
                           headers=env.h(user))
    assert bad.status_code == 422 and bad.json()["details"]["field"] == "pairs"
    res = await env.answer(user, sid, step, spoil(env, step, lesson))
    right = solve(env, step, lesson)["answer"]
    assert res["feedback"] == {"correct": False, "correct_answer": step["item"]["options"][right]}
    assert (await env.answer(user, sid, step, spoil(env, step, lesson))) == res  # повтор — тот же результат
    # пары: не все пары / повтор слова — 422
    shown = await play(env, user, sid, "l-01-greetings", until="part_done", start=res["next"])
    pairs = next(x for x in shown if x["type"] == "item" and x["item"]["item_type"] == "match_pairs")
    assert pairs  # дошли через пары (неверный формат проверен ниже на отдельной сессии)


async def test_match_pairs_validation(micro_env: Env, user: uuid.UUID) -> None:
    env = micro_env
    s = await env.lesson(user)
    sid = s["session_id"]
    shown = await play(env, user, sid, "l-01-greetings", until="item")
    step = shown[-1]
    while step["item"]["item_type"] != "match_pairs":
        step = (await env.answer(user, sid, step, solve(env, step, env.catalog.payload("lesson", "l-01-greetings")))
                )["next"]
        while step["type"] != "item":
            step = (await env.answer(user, sid, step, {}))["next"]
    url = f"/internal/v1/sessions/{sid}/steps/{step['step_id']}"
    for wrong in ({"pairs": [[0, 0], [1, 1]]}, {"pairs": [[0, 0], [0, 1], [2, 2], [3, 3], [4, 4]]},
                  {"answer": 1}):
        r = await env.c.post(url, json=wrong, headers=env.h(user))
        assert r.status_code == 422 and r.json()["code"] == "ANSWER_INVALID", r.text
    lesson = env.catalog.payload("lesson", "l-01-greetings")
    res = await env.answer(user, sid, step, spoil(env, step, lesson))
    assert res["feedback"]["correct"] is False and " — " in res["feedback"]["correct_answer"]


async def test_classic_sessions_continue_after_rollout(micro_env: Env, user: uuid.UUID) -> None:
    """R4: сессия, начатая до выкладки (classic), доигрывается по-старому; новая — короткая."""
    env = micro_env
    env.app.state.lesson_format = "classic"
    s = await env.lesson(user)
    sid = s["session_id"]
    first = await env.current(user, sid)
    assert first["stage"] == "retrieval" and s["format"] == "classic" and s["part"] is None
    env.app.state.lesson_format = "micro"  # выкладка спринта 9
    shown = await env.play(user, sid)
    assert [x["stage"] for x in shown][:3] == ["retrieval", "explanation", "explanation"]
    assert all(x["type"] not in ("word_intro", "tip", "part_done") for x in shown)
    assert all(x["item"]["practice"] is False and x["item"]["easy"] is False for x in shown if x["type"] == "item")
    summary = await env.finish(user, sid)
    assert summary["status"] == "completed" and "practice" not in env.assessment.requests[-1]
    nxt = await env.lesson(user, "l-02-where-from")
    assert nxt["format"] == "micro"
    assert (await env.current(user, nxt["session_id"]))["stage"] in ("retrieval", "words")


@pytest.mark.parametrize("lesson_id", sorted(LESSONS))
def test_en_choice_easy_hint_tells_options_apart(lesson_id: str) -> None:
    """Ревью F9-9: подсказка лёгкого режима у en_choice — начало слова, которого нет у других вариантов задания
    (не «t» среди two / ten / three); всё слово не раскрывается."""
    lesson = LESSONS[lesson_id]
    plan = micro.build_plan(lesson, seed="seed-x", retrieval=[], has_scenario=True, assessment=[])
    checked = 0
    for view, ref in _items(lesson, plan, easy=True):
        if view["item_type"] != "en_choice":
            continue
        correct = view["options"][ref["correct"]]
        start = re.fullmatch(r"Слово начинается на «(.+)»\.", view["auto_hint"]["ru"])
        assert start is not None, view["auto_hint"]
        p = start.group(1)
        assert correct.startswith(p) and (len(p) < len(correct) or len(correct) == 1)
        assert view["auto_hint"]["uz"] == f"Soʻz «{p}» bilan boshlanadi."
        others = [o.casefold() for o in view["options"] if o.casefold() != correct.casefold()]
        # различает варианты; иначе (верное слово — начало другого варианта) — первая буква, как раньше
        assert not any(o.startswith(p.casefold()) for o in others) or len(p) == 1, (p, view["options"])
        checked += 1
    assert checked >= 1


def test_en_choice_prefix_examples() -> None:
    assert micro._prefix("three", ["ten", "two", "three", "one"]) == "th"
    assert micro._prefix("two", ["two", "twenty", "ten"]) == "t"  # «two» — начало «twenty»
    assert micro._prefix("How many?", ["How old are you?", "How many?", "number"]) == "How m"
    assert micro._prefix("one", ["one", "two"]) == "o"


def test_letters_spoken_by_their_names() -> None:
    """Ревью M9-2: «Буквы и звуки» — ключевые «слова»-буквы с озвучкой; синтез читает одиночное «A» как артикль,
    поэтому буквы по одной озвучиваются названиями («ay, ee, eye»), обычные слова и «I like» — как есть."""
    assert micro.speech_text("A, E, I, O, U") == "ay, ee, eye, oh, you"
    assert micro.speech_text("T-O-M.") == "tee, oh, em"
    assert micro.speech_text("I like tea.") == "I like tea." and micro.speech_text("A") == "A"
    letters = LESSONS["l-a0-01-letters"]
    plan = micro.build_plan(letters, seed="s", retrieval=[], has_scenario=True, assessment=[])
    first = next(u for u in plan[1]["units"] if u["t"] == "word_intro")
    spoken = [w["speech_text"] for w in micro.intro_payload(letters, first)["words"]]
    assert spoken[:2] == ["ay, bee, see", "ay, ee, eye, oh, you"]


def test_lesson_format_setting_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """LESSON_FORMAT: micro по умолчанию, classic — окно выкладки (DEPLOYMENT §15); другое значение — ошибка старта."""
    monkeypatch.delenv("LESSON_FORMAT", raising=False)
    assert make_settings().lesson_format == "micro"
    monkeypatch.setenv("LESSON_FORMAT", "classic")
    assert make_settings().lesson_format == "classic"
    monkeypatch.setenv("LESSON_FORMAT", "mini")
    with pytest.raises(ValidationError):
        make_settings()


async def test_lesson_format_classic_setting(env: Env, user: uuid.UUID) -> None:
    """LESSON_FORMAT=classic: новые сессии урока — classic, карточка и части для списков — без частей (Mini App
    показывает этапы урока); «Проверка уровня» не затронута."""
    assert env.settings.lesson_format == "classic"
    card = (await env.c.get("/internal/v1/lessons/l-01-greetings/card", headers=env.h(user))).json()
    assert card["format"] == "micro" and card["parts"] == [] and len(card["stages_detail"]) == 5
    r = await env.c.get("/internal/v1/lessons/parts", params={"ids": "l-01-greetings"},
                        headers=env.h(user, issuer="telegram-bff"))
    assert r.status_code == 200 and r.json()["items"][0]["parts"] == []
    s = await env.lesson(user)
    assert s["format"] == "classic" and s["part"] is None and s["easy_mode"] is False
    first = await env.current(user, s["session_id"])
    assert first["type"] not in ("word_intro", "tip", "part_done") and first["stage"] in ("retrieval", "explanation")
    await env.c.post(f"/internal/v1/sessions/{s['session_id']}/cancel", headers=env.h(user))
    lc = await env.c.post("/internal/v1/level-checks", json={"band": "A1"},
                          headers={**env.h(user), "Idempotency-Key": "lc-classic-0001"})
    assert lc.status_code == 201, lc.text
    assert lc.json()["kind"] == "level_check" and lc.json()["level_band"] == "A1"


async def test_lesson_format_micro_setting_and_switch(micro_env: Env, user: uuid.UUID) -> None:
    """LESSON_FORMAT=micro: новые сессии — короткие; переключение на classic (откат) не трогает начатую короткую
    сессию — она доигрывается частями, новые — classic."""
    env = micro_env
    assert env.settings.lesson_format == "micro"
    s = await env.lesson(user)
    assert s["format"] == "micro" and s["part"] == {"code": "words", "index": 1, "total": 3}
    env.settings.lesson_format = "classic"  # перезапуск с LESSON_FORMAT=classic
    try:
        card = (await env.c.get("/internal/v1/lessons/l-02-where-from/card", headers=env.h(user))).json()
        assert card["parts"] == []
        again = (await env.c.get(f"/internal/v1/sessions/{s['session_id']}", headers=env.h(user))).json()
        assert again["format"] == "micro"
        step = await env.current(user, s["session_id"])
        assert step["stage"] in ("retrieval", "words")
        await env.c.post(f"/internal/v1/sessions/{s['session_id']}/cancel", headers=env.h(user))
        nxt = await env.lesson(user, "l-02-where-from")
        assert nxt["format"] == "classic" and nxt["part"] is None
    finally:
        env.settings.lesson_format = "micro"


async def test_simpler_on_tip_step(micro_env: Env, user: uuid.UUID) -> None:
    env = micro_env
    s = await env.lesson(user)
    sid = s["session_id"]
    r = await env.c.post(f"/internal/v1/sessions/{sid}/simpler", headers=env.h(user))
    assert r.status_code == 409  # ещё не начато / не подсказка
    shown = await play(env, user, sid, "l-01-greetings", until="tip")
    r = await env.c.post(f"/internal/v1/sessions/{sid}/simpler", headers=env.h(user))
    assert r.status_code == 200 and r.json()["source"] == "ai", r.text
    assert (await env.current(user, sid))["step_id"] == shown[-1]["step_id"]  # позиция не меняется
    env.now += timedelta(seconds=5)
