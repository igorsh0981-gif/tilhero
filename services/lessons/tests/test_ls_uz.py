"""Спринт 11 · поток C: короткий урок узбекского (INTERNAL_API §4.1, К2–К5, К7, К8, К13, Уточнения 2, 3, 7, 9;
AT-133, AT-134, AT-135, AT-138, AT-139) — язык сессии uz, всегда micro, английский путь шагов с `lang: "uz"`, «на слух»
только при голосе пары server (К7), переводы по локали контента ru-uz — только RU (К5), пропуск — по точному слову
(граница с ʻ ʼ), ввод — по uz_key (любой апостроф и регистр — верно, пропущенный — неверно с показом написания),
свободный ответ кириллицей — 422, ИИ с target_language "uz", проверка уровня по полосам A0–B1 (на B1 не предлагается).
Английский и китайский в той же среде — без полей и правил спринта 11.

Контент — фикстура-образец `fixtures/uz_sample` (3 урока uz-core: A0, A1, B1; 2 сценария ru-uz); сборка частей на ВСЕХ
уроках сида узбекского (`services/catalog/migrations/seed/uz/**`, потоки U1–U3) — пропускается, пока сида нет."""

from __future__ import annotations

import re
import uuid
from datetime import timedelta
from typing import Any

import pytest
from conftest import Env, make_env
from ls_testkit import UZ_DATA, UZ_SEED, assert_no_keys, load_zh
from micro_kit import body, play, solve, spoil

from tilhero_common.uz import APOSTROPHE_LIKE, OKINA, TUTUK, uz_key
from tilhero_lessons.catalog import pair_info
from tilhero_lessons.domain import flow, micro
from tilhero_lessons.domain.common import content_locale
from tilhero_lessons.domain.content import control_item_view, grade_control_item, normalize_gap, voices
from tilhero_lessons.domain.sessions import _meaning_unit

UZ = {"pair_id": "ru-uz"}
UZ_UI = {"pair_id": "ru-uz", "locale": "uz"}
RU_ONLY = ("ru",)
FIXTURE_LESSONS = UZ_DATA["lesson"]
SEED_LESSONS = load_zh(UZ_SEED).get("lesson", {})
A1 = "uz-l-a1-01-tanishuv"
B1 = "uz-l-b1-01-sayohat"
CYR = re.compile("[А-Яа-яЁё]")
ZH_FIELDS = {"prompt_pinyin", "options_pinyin", "line_pinyin", "text_pinyin", "pinyin", "strokes"}


# ---------------------------------------------------------------- сборка частей (без БД)


def _check_lesson(lesson: dict[str, Any], *, listen: bool) -> None:
    """Общие проверки частей урока узбекского (фикстура и сид): английский путь с lang "uz", без шагов китайского,
    «на слух» — только с голосом, тексты контента — по-русски (К5), ключей в заданиях нет."""
    words = lesson["key_words"]
    plan = micro.build_plan(lesson, seed="seed-x", retrieval=[{"t": "notice"}], has_scenario=True,
                            assessment=[{"t": "item", "src": "lesson", "item_id": c["item_id"]}
                                        for c in lesson["control_items"]], lang="uz", listen=listen, locales=RU_ONLY)
    assert [(s["type"], s["part"]) for s in plan] == [
        ("retrieval", "words"), ("words", "words"), ("phrases", "phrases"), ("roleplay", "dialogue"),
        ("assessment", "dialogue"), ("summary", "dialogue")]
    w = plan[1]["units"]
    intros = [u for u in w if u["t"] == "word_intro"]
    assert sum(len(u["words"]) for u in intros) == len(words)
    kinds = [u["kind"] for u in w if u["t"] == "practice" and u.get("word") is not None]
    assert set(kinds) <= set(micro.WORD_KINDS) and len(kinds) == len(words)
    assert ("listen_choice" in kinds) is (listen and len(words) >= 3), kinds
    intro = micro.intro_payload(lesson, intros[0], "uz")
    assert intro["lang"] == "uz" and not ZH_FIELDS & {k for x in intro["words"] for k in x}
    for x in intro["words"]:  # озвучка — само слово (названия английских букв — только en, Уточнение 9)
        assert x["speech_text"] and not re.search(r"\b(ay|bee|cue|double you)\b", x["speech_text"])
    tip = micro.tip_payload(lesson, True, "uz", RU_ONLY)
    assert tip["lang"] == "uz" and tip["text"]["uz"] == "" and tip["text"]["ru"]
    for stage in plan:
        for n, unit in enumerate(stage["units"]):
            if unit["t"] != "practice":
                continue
            for easy in (False, True):
                for ui in ("ru", "uz"):  # UZ-интерфейс: варианты и подстановки — RU (К5, AT-135)
                    view, ref = micro.make_item(lesson, unit, seed="seed-x", salt=f"{stage['type']}{n}",
                                                locale=content_locale(ui, RU_ONLY), easy=easy, lang="uz",
                                                locales=RU_ONLY)
                    _check_item(lesson, view, ref, easy)
    parts = {x["part"]: x["minutes"] for x in micro.parts_minutes(lesson, None, "uz", listen, RU_ONLY)}
    assert set(parts) == {"words", "phrases", "dialogue"} and all(m >= 1 for m in parts.values())


def _check_item(lesson: dict[str, Any], view: dict[str, Any], ref: dict[str, Any], easy: bool) -> None:
    words, examples = lesson["key_words"], lesson["examples"]
    assert_no_keys(view)
    kind = view["item_type"]
    assert view["lang"] == "uz" and view["practice"] is True and view["easy"] is easy
    assert not ZH_FIELDS & set(view)
    assert (view["auto_hint"] is not None) is easy, (kind, view)
    texts = [view["instruction"]["ru"], view["instruction"]["uz"], *view["options"]]
    if view["auto_hint"]:
        texts += [view["auto_hint"]["ru"], view["auto_hint"]["uz"]]
    assert all(t.strip() for t in texts), view  # ни одной пустой строки (AT-135)
    assert "«»" not in " ".join(texts), view  # подстановка контента в узбекскую инструкцию — не пустая
    opts = view["options"]
    if kind in ("meaning_choice", "en_choice", "listen_choice", "gap_fill"):
        assert 2 <= len(opts) <= (3 if easy else 4), (kind, opts)
        assert 0 <= ref["correct"] < len(opts) and len({o.casefold() for o in opts}) == len(opts)
    if kind == "meaning_choice":  # перевод — русский, а не узбекский (ответ не раскрывается, К5)
        assert all(CYR.search(o) for o in opts), opts
    if kind == "en_choice":
        assert "по-узбекски" in view["instruction"]["ru"] and "Oʻzbekcha" in view["instruction"]["uz"]
        assert CYR.search(view["instruction"]["uz"]), view["instruction"]  # перевод в UZ-инструкции — RU
        assert opts[ref["correct"]] == words[ref["word"]]["en"]
    if kind == "listen_choice":
        assert view["speech_text"] == micro.speech_text(words[ref["word"]]["en"], "uz")
    if kind == "match_pairs":
        assert all(CYR.search(r) for r in view["pairs"]["right"])
        assert "left_pinyin" not in view["pairs"]
    if kind == "assemble":
        toks = ref["tokens"]
        assert 3 <= len(toks) <= 12 and sorted(opts) == sorted(toks)
        assert any(e["en"].startswith(" ".join(toks)) for e in examples)
        assert CYR.search(view["instruction"]["uz"])
    if kind == "gap_fill":
        ex = examples[ref["example"]]
        assert "___" in view["prompt_en"] and opts[ref["correct"]] == ref["answer"]
        assert view["prompt_en"].replace("___", ref["answer"]) == ex["en"]
        # пропуск — ключевое слово целиком (точное слово, без словоформ — Уточнение 3)
        assert any(uz_key(ref["answer"]) == uz_key(f) for f in micro.word_forms(words[ref["word"]]["en"]))


@pytest.mark.parametrize("listen", [False, True])
@pytest.mark.parametrize("lesson_id", sorted(FIXTURE_LESSONS))
def test_parts_assembled_for_uz_fixture(lesson_id: str, listen: bool) -> None:
    _check_lesson(FIXTURE_LESSONS[lesson_id], listen=listen)


@pytest.mark.skipif(not SEED_LESSONS, reason="сида узбекского (services/catalog/migrations/seed/uz, потоки U1–U3) "
                                             "ещё нет")
@pytest.mark.parametrize("lesson_id", sorted(SEED_LESSONS) or ["-"])
def test_parts_assembled_for_every_uz_seed_lesson(lesson_id: str) -> None:
    _check_lesson(SEED_LESSONS[lesson_id], listen=False)
    _check_lesson(SEED_LESSONS[lesson_id], listen=True)


def test_keyword_boundary_with_okina_and_tutuk() -> None:
    """Уточнение 3: пропуск — по точному слову; граница слова узбекского — буквы, цифры, ʻ ʼ ' ’."""
    def kw(*forms: str) -> list[dict[str, Any]]:
        return [{"en": f, "gloss": {"ru": f, "uz": ""}} for f in forms]
    # «at» после тутука — часть слова sanʼat (английская граница нашла бы «at»)
    assert micro.find_keyword("Bu sanʼat.", kw("at", "uy"), "uz") is None
    assert micro.find_keyword("Bu sanʼat.", kw("at", "uy")) is not None
    assert micro.find_keyword("Bu sanʼat.", kw("at", "sanʼat"), "uz") == (1, 3, 9)
    # словоформа с аффиксом — не пропуск (yoʻlda ≠ yoʻl); слово целиком без учёта регистра — пропуск
    assert micro.find_keyword("Biz yoʻlda edik.", kw("yoʻl", "uy"), "uz") is None
    assert micro.find_keyword("Yoʻl uzoq edi.", kw("yoʻl", "uy"), "uz") == (0, 0, 4)
    # on и oʻn — разные слова
    assert micro.find_keyword("Oʻn olma.", kw("on", "olma"), "uz") == (1, 4, 8)
    # названия английских букв — только у английского
    assert micro.speech_text("A, E, I") == "ay, ee, eye"
    assert micro.speech_text("A, E, I", "uz") == "A, E, I"


APOSTROPHES = sorted(APOSTROPHE_LIKE)


@pytest.mark.parametrize("mark", APOSTROPHES)
def test_gap_answer_any_apostrophe_and_case(mark: str) -> None:
    """AT-134: ввод с любым апострофом (' ‘ ’ ` ´ ʻ ʼ) и в любом регистре — верно; без апострофа — неверно."""
    item = next(c for c in FIXTURE_LESSONS[A1]["control_items"] if c["item_id"].endswith("-c4"))  # oʻzbek
    tutuk = next(c for c in FIXTURE_LESSONS[A1]["control_items"] if c["item_id"].endswith("-c5"))  # maʼnosi
    for typed in (f"o{mark}zbek", f"O{mark}ZBEK", f"  O{mark}zbek. "):
        assert grade_control_item(item, typed, "uz"), typed
    assert grade_control_item(tutuk, f"ma{mark}nosi", "uz") and grade_control_item(tutuk, f"MA{mark}NOSI", "uz")
    moj = {**item, "answer": [f"mo{TUTUK}jiza"]}  # явный тутук после o в контенте = любой апостроф ученика
    assert grade_control_item(moj, f"mo{mark}jiza", "uz")
    assert not grade_control_item(item, "ozbek", "uz") and not grade_control_item(tutuk, "manosi", "uz")
    assert normalize_gap(f"O{mark}zbek", "uz") == f"o{OKINA}zbek"


def test_english_gap_normalization_unchanged() -> None:
    assert normalize_gap("  I'm Fine! ") == "i'm fine" and normalize_gap("Oʻzbek") == "oʻzbek"
    en = {"item_id": "x", "type": "gap_fill", "answer": ["am"]}
    assert grade_control_item(en, "AM.") and not grade_control_item(en, "is")


def test_practice_gap_typed_and_meaning_unit_locale() -> None:
    lesson = FIXTURE_LESSONS[A1]
    unit = next(u for u in micro.phrases_units(lesson, "s", "uz", RU_ONLY) if u.get("kind") == "gap_fill")
    view, ref = micro.make_item(lesson, unit, seed="s", salt="1", locale="ru", easy=False, lang="uz",
                                locales=RU_ONLY)
    typed = ref["answer"].replace(OKINA, "'").upper()
    assert micro.grade(view, ref, lesson, "ru", typed, "uz")[0] is True
    assert micro.grade(view, ref, lesson, "ru", ref["answer"].replace(OKINA, ""), "uz")[0] is (OKINA not in
                                                                                                ref["answer"])
    # К5: «что значит …» классического урока — переводы по локали контента (пустой uz не схлопывает варианты)
    meaning = _meaning_unit(lesson, "s", content_locale("uz", RU_ONLY))
    assert meaning is not None and len(meaning["options"]) == 3


def test_pair_directory_fields() -> None:
    base = {"pair_id": "ru-uz", "status": "published", "course_id": "uz-core", "target": "uz"}
    info = pair_info({**base, "ui_locales": ["ru"], "voice": None})
    assert (info.target, info.ui_locales, info.voice) == ("uz", ("ru",), None)
    assert pair_info({**base, "voice": "server"}).voice == "server"
    assert pair_info(base).ui_locales == ("ru",)  # справочник до спринта 11 — у uz только RU (К5), голоса нет
    assert pair_info(base).voice is None
    en = pair_info({"pair_id": "ru-en", "status": "published", "course_id": "en-core", "target": "en",
                    "ui_locales": ["ru", "uz"]})
    assert (en.ui_locales, en.voice) == (("ru", "uz"), "server")


def test_voices_and_control_item_view() -> None:
    assert voices([{"speaker": "a"}, {"speaker": "b"}], "uz") == {"a": "uz-UZ", "b": "uz-UZ-m"}
    item = FIXTURE_LESSONS[A1]["control_items"][2]
    view = control_item_view(item, "s", "uz")
    assert view["lang"] == "uz" and not ZH_FIELDS & set(view)
    assert "lang" not in control_item_view(item, "s")


# ---------------------------------------------------------------- урок по API


async def _plan(env: Env, sid: str) -> dict[str, Any]:
    [(plan,)] = await env.sql("SELECT plan FROM sessions WHERE session_id = :sid", sid=uuid.UUID(sid))
    return dict(plan)


def _voice(env: Env, voice: str | None) -> None:
    """Голос пары в справочнике catalog (рычаг «Языки», Уточнение 4) — действует на новые сессии."""
    env.catalog.pair("ru-uz")["voice"] = voice
    env.app.state.catalog._pairs = None


async def test_uz_lesson_end_to_end(uz_env: Env, user: uuid.UUID) -> None:
    """AT-133: короткий урок на узбекском от начала до итогов — знакомство, смысл, пары, сборка фразы, пропуск,
    ролевая игра, проверка; без голоса пары — без «на слух» (К7)."""
    env = uz_env
    r = await env.c.get(f"/internal/v1/lessons/{A1}/card", params=UZ, headers=env.h(user))
    assert r.status_code == 200, r.text
    card = r.json()
    assert card["format"] == "micro" and [p["part"] for p in card["parts"]] == ["words", "phrases", "dialogue"]
    r = await env.c.get("/internal/v1/lessons/parts", params={**UZ, "ids": A1}, headers=env.h(user))
    assert r.status_code == 200 and r.json()["items"][0]["parts"], r.text
    await env.lesson(user, A1, expect=404)  # урок узбекского — только по паре ru-uz
    s = await env.lesson(user, A1, params=UZ)
    assert s["format"] == "micro" and s["lang"] == "uz"  # К13: micro при LESSON_FORMAT=classic
    sid = s["session_id"]
    plan = await _plan(env, sid)
    assert plan["lang"] == "uz" and plan["locales"] == ["ru"]
    shown = await play(env, user, sid, A1, wrong_items={"mc-kw-1"})
    intro = next(x for x in shown if x["type"] == "word_intro")
    assert intro["lang"] == "uz" and intro["words"][0]["en"] == "oʻzbek"
    items = [x["item"] for x in shown if x["type"] == "item" and x["item"]["practice"]]
    kinds = {i["item_type"] for i in items}
    assert {"meaning_choice", "en_choice", "match_pairs", "assemble", "gap_fill"} <= kinds, kinds
    assert "listen_choice" not in kinds  # голоса пары нет (К7)
    assert all(i["lang"] == "uz" and not ZH_FIELDS & set(i) for i in items)
    tip = next(x for x in shown if x["type"] == "tip")
    assert tip["lang"] == "uz" and tip["text"]["uz"] == "" and "pinyin" not in tip["examples"][0]
    rp = next(x for x in shown if x["type"] == "roleplay")
    assert rp["lang"] == "uz" and "line_pinyin" not in rp and rp["character"]["voice"] == "uz-UZ"
    assert not any("text_pinyin" in c for c in rp["choices"])
    rp2 = next(x for x in shown if x["type"] == "roleplay" and x["node_id"] == "country")
    assert rp2["character"]["voice"] == "uz-UZ-m" and not any("text_pinyin" in h for h in rp2["history"])
    checks = [x for x in shown if x["type"] == "item" and x["stage"] == "assessment"]
    assert len(checks) == 6 and all(x["item"]["lang"] == "uz" for x in checks)
    env.now += timedelta(seconds=30)
    summary = await env.finish(user, sid)
    req = env.assessment.requests[-1]
    assert req["target_language"] == "uz" and req["pair_id"] == "ru-uz" and req["locale"] == "ru"
    assert {p["type"] for p in req["practice"]} >= {"meaning_choice", "en_choice", "gap_fill"}
    assert summary["key_words"][0] == {"en": "oʻzbek", "gloss": {"ru": "узбек; узбекский", "uz": ""}}
    # английский и китайский уроки в той же среде — без полей спринта 11
    other = uuid.uuid4()
    en = await env.lesson(other, "l-01-greetings")
    assert en["format"] == "classic" and "lang" not in en
    assert set(await _plan(env, en["session_id"])) == {"stages"}
    await env.post(other, en["session_id"], "cancel")
    zh = await env.lesson(other, "zh-l-a1-01-meet", params={"pair_id": "ru-zh"})
    zh_plan = await _plan(env, zh["session_id"])
    assert zh["lang"] == "zh" and "locales" not in zh_plan and zh_plan["lang"] == "zh"


async def test_uz_listen_steps_follow_pair_voice(uz_env: Env, user: uuid.UUID) -> None:
    """К7 / Уточнение 4: голос пары server — шаги «на слух» есть (озвучка — слово), null — нет; включение голоса
    действует на новые сессии (план фиксируется при старте)."""
    env = uz_env
    silent = await env.lesson(user, A1, params=UZ)
    _voice(env, "server")
    r = await env.c.get(f"/internal/v1/lessons/{A1}/card", params=UZ, headers=env.h(user))
    assert r.status_code == 200
    plan = await _plan(env, silent["session_id"])
    assert "listen_choice" not in {u.get("kind") for st in plan["stages"] for u in st["units"]}
    await env.post(user, silent["session_id"], "cancel")
    s = await env.lesson(user, A1, params=UZ)
    shown = await play(env, user, s["session_id"], A1, until="tip")
    listen = [x["item"] for x in shown if x["type"] == "item" and x["item"]["item_type"] == "listen_choice"]
    lesson = env.catalog.payload("lesson", A1)
    assert listen and all(i["speech_text"] in [w["en"] for w in lesson["key_words"]] for i in listen)
    assert all(i["options"] and all(o in [w["en"] for w in lesson["key_words"]] for o in i["options"])
               for i in listen)
    _voice(env, "device")  # голос устройства — не серверная озвучка: «на слух» не выдаётся
    await env.post(user, s["session_id"], "cancel")
    again = await env.lesson(user, A1, params=UZ)
    plan = await _plan(env, again["session_id"])
    assert "listen_choice" not in {u.get("kind") for st in plan["stages"] for u in st["units"]}


async def test_uz_interface_shows_russian_content(uz_env: Env, user: uuid.UUID) -> None:
    """AT-135 (К5): узбекский интерфейс + ru-uz — варианты и переводы по-русски, ни одной пустой строки; интерфейсные
    тексты шагов — по-узбекски с русским контентом внутри; ответ не раскрывается переводом."""
    env = uz_env
    r = await env.c.post(f"/internal/v1/lessons/{A1}/sessions", params=UZ_UI,
                         headers={**env.h(user), "Idempotency-Key": "uz-ui-key-1"})
    assert r.status_code == 201, r.text
    sid = r.json()["session_id"]
    lesson = env.catalog.payload("lesson", A1)
    glosses_ru = {w["gloss"]["ru"] for w in lesson["key_words"]} | {e["gloss"]["ru"] for e in lesson["examples"]}
    step = await env.current(user, sid)
    seen: set[str] = set()
    while step["stage"] in ("retrieval", "words", "phrases"):
        env.now += timedelta(seconds=20)
        if step["type"] == "item":
            item = step["item"]
            seen.add(item["item_type"])
            assert all(o.strip() for o in item["options"])
            if step["stage"] == "retrieval":  # задание контента: инструкция ru-uz — только RU (uz "" → запасной RU)
                assert item["instruction"]["ru"].strip() and item["instruction"]["uz"] == ""
            else:  # интерфейсная инструкция шага — RU и UZ
                assert item["instruction"]["uz"].strip()
            if item["item_type"] == "meaning_choice":
                assert set(item["options"]) <= glosses_ru, item["options"]
            if item["item_type"] == "match_pairs":
                assert set(item["pairs"]["right"]) <= glosses_ru
            if item["item_type"] in ("en_choice", "assemble"):
                assert CYR.search(item["instruction"]["uz"]) and "«»" not in item["instruction"]["uz"]
            r = await env.c.post(f"/internal/v1/sessions/{sid}/steps/{step['step_id']}/hint", headers=env.h(user))
            assert r.status_code == 200 and r.json()["hint"]["uz"].strip(), r.text
            res = await env.answer(user, sid, step, solve(env, step, lesson))
        else:
            res = await env.answer(user, sid, step, {})
        step = res["next"]
    assert {"meaning_choice", "en_choice", "match_pairs"} <= seen


async def _queue_gap(env: Env, user: uuid.UUID) -> None:
    """A1 с ошибкой в пропуске «oʻzbek» (c4) → задание в очереди повторения (оценка assessment) → срок наступил."""
    s = await env.lesson(user, A1, params=UZ)
    sid = s["session_id"]
    lesson = env.catalog.payload("lesson", A1)
    step = await env.current(user, sid)
    while step["type"] != "done":
        env.now += timedelta(seconds=20)
        if step["type"] == "item" and step["item"]["item_id"] == f"{A1}-c4":
            res = await env.answer(user, sid, step, {"answer": "zzz"})
        elif step["type"] == "item" and step["item"]["item_id"] == f"{A1}-c5":
            res = await env.answer(user, sid, step, {"answer": "MA'NOSI"})  # оценка по uz_key — верно
        else:
            res = await env.answer(user, sid, step, body(env, step, lesson))
        step = res["next"]
    summary = await env.finish(user, sid)
    items = {i["item_id"]: i["correct"] for i in summary["evaluation"]["items"]}
    assert items[f"{A1}-c4"] is False and items[f"{A1}-c5"] is True
    env.now += timedelta(days=env.settings.review_delay_days, minutes=1)


@pytest.mark.parametrize(("typed", "correct"), [("O'ZBEK", True), ("o‘zbek", True), ("ozbek", False)])
async def test_uz_typed_gap_in_retrieval(uz_env: Env, user: uuid.UUID, typed: str, correct: bool) -> None:
    """AT-134 на сквозном пути: повторение (сроки наступили) в уроке B1 — пропуск «oʻzbek» вводом; другой апостроф и
    регистр — верно, пропущенный апостроф — неверно с показом верного написания (Уточнение 2)."""
    env = uz_env
    await _queue_gap(env, user)
    s = await env.lesson(user, B1, params=UZ)
    step = await env.current(user, s["session_id"])
    assert step["stage"] == "retrieval" and step["item"]["item_id"] == f"{A1}-c4"
    assert step["item"]["lang"] == "uz" and step["item"]["practice"] is True
    res = await env.answer(user, s["session_id"], step, {"answer": typed})
    assert res["feedback"] == {"correct": correct, "correct_answer": None if correct else "oʻzbek"}


async def test_uz_roleplay_free_text_latin_only(uz_env: Env, user: uuid.UUID) -> None:
    """К8, Уточнение 7: свободный ответ — латиницей; кириллица → 422 {field: text, reason: script} без вызова ИИ;
    апострофы — канон перед ИИ; контекст — target_language "uz" без пиньиня; сбой ИИ — реплика по-узбекски."""
    env = uz_env
    s = await env.start(user, "scenarios/uz-sc-a1-01-tanishuv", params=UZ)
    assert s["lang"] == "uz"
    sid = s["session_id"]
    step = await env.current(user, sid)
    assert step["type"] == "roleplay" and step["free_text_allowed"] is True
    calls = len(env.ai.requests)
    for text in ("Меня зовут Азиз", "Mening ismim Азиз", "我是学生"):
        r = await env.c.post(f"/internal/v1/sessions/{sid}/steps/{step['step_id']}", json={"text": text},
                             headers=env.h(user))
        assert r.status_code == 422, r.text
        assert r.json()["code"] == "ANSWER_INVALID" and r.json()["details"] == {"field": "text", "reason": "script"}
    assert len(env.ai.requests) == calls
    res = await env.answer(user, sid, step, {"text": "Mening ismim Aziz, men o'zbekman."})
    req = [x for x in env.ai.requests if x["agent"] == "conversation_partner"][-1]
    ctx = req["context"]
    assert ctx["target_language"] == "uz" and ctx["learner_turn"] == "Mening ismim Aziz, men oʻzbekman."
    assert "line_pinyin" not in ctx["node"] and all("examples_pinyin" not in t for t in ctx["node"]["transitions"])
    assert res["next"]["node_id"] == "country" and "text_pinyin" not in res["reply"]
    [(text,)] = await env.sql("SELECT text FROM turns WHERE session_id = :sid AND speaker = 'learner' "
                              "AND mode = 'text'", sid=uuid.UUID(sid))
    assert text == "Mening ismim Aziz, men oʻzbekman."
    env.ai.mode["conversation_partner"] = "unavailable"  # ИИ недоступен — «Давайте выберем» по-узбекски
    res = await env.answer(user, sid, res["next"], {"text": "Men toshkentlikman."})
    assert res["reply"]["text_en"] == flow.LETS_CHOOSE_UZ and res["reply"]["gloss"] == flow.LETS_CHOOSE
    assert res["next"]["free_text_allowed"] is False
    # сценарий узбекского — только своей пары
    out = await env.start(uuid.uuid4(), "scenarios/uz-sc-a1-01-tanishuv", expect=409)
    assert out["code"] == "SCENARIO_PAIR_MISMATCH" and out["details"] == {"scenario_pair_id": "ru-uz",
                                                                         "pair_id": "ru-en"}
    out = await env.start(uuid.uuid4(), "scenarios/sc-meet-greetings", params=UZ, expect=409)
    assert out["details"] == {"scenario_pair_id": "ru-en", "pair_id": "ru-uz"}
    # английская реплика кириллицей — как раньше (без проверки письма спринта 11)
    other = uuid.uuid4()
    en = await env.start(other, "scenarios/sc-meet-greetings")
    step = await env.current(other, en["session_id"])
    await env.answer(other, en["session_id"], step, {"text": "Привет"})


async def test_uz_no_open_answer_until_agents_published(uz_env: Env, user: uuid.UUID) -> None:
    """Ревью спринта 11 (🟡1, К8): по умолчанию OPEN_ANSWER_LANGS без uz (агенты *_uz — черновики) — урок узбекского
    без открытого задания (ответ некому оценить); английский и китайский — как раньше."""
    env = uz_env
    assert env.settings.open_answer_langs == ["en", "zh"]
    s = await env.lesson(user, A1, params=UZ)
    sid = s["session_id"]
    shown = await play(env, user, sid, A1)
    assert "open_answer" not in {x["type"] for x in shown}
    env.now += timedelta(seconds=30)
    await env.finish(user, sid)
    assert env.assessment.requests[-1]["open_answer"] is None


async def test_uz_open_answer_and_ai_refused(user: uuid.UUID) -> None:
    """uz в OPEN_ANSWER_LANGS (агенты опубликованы): открытый ответ урока uz — цель урока в узбекской строке по-русски
    (К5, пустой uz — запасной RU), кириллица — 422; латиница с ASCII-апострофом — канон в запросе оценки. Агент *_uz
    отказал в сцене (refused: agent_not_active) — сцена идёт вариантами, открытое задание снимается (К8)."""
    async with make_env(lesson_format="classic", with_a0=True, with_zh=True, with_uz=True,
                        open_answer_langs=["en", "zh", "uz"]) as env:
        goal_ru = FIXTURE_LESSONS[A1]["goal"]["ru"]
        s = await env.lesson(user, A1, params=UZ_UI)
        sid = s["session_id"]
        shown = await play(env, user, sid, A1, until="open_answer")
        step = shown[-1]
        assert step["prompt"]["uz"].endswith(f"«{goal_ru}»") and "«»" not in step["prompt"]["uz"], step["prompt"]
        r = await env.c.post(f"/internal/v1/sessions/{sid}/steps/{step['step_id']}", json={"text": "Я узбек."},
                             headers=env.h(user))
        assert r.status_code == 422 and r.json()["details"]["reason"] == "script", r.text
        await env.answer(user, sid, step, {"text": "Men o'zbek tilini o`rganyapman."})
        env.now += timedelta(seconds=30)
        await env.finish(user, sid)
        req = env.assessment.requests[-1]
        assert req["open_answer"]["text"] == "Men oʻzbek tilini oʻrganyapman." and req["target_language"] == "uz"
        # агент языка не опубликован — отказ в сцене снимает и открытое задание
        other = uuid.uuid4()
        env.ai.mode["conversation_partner"] = "refused"
        s = await env.lesson(other, A1, params=UZ)
        sid = s["session_id"]
        shown = await play(env, other, sid, A1, until="roleplay")
        res = await env.answer(other, sid, shown[-1], {"text": "Mening ismim Aziz."})
        assert res["reply"]["text_en"] == flow.LETS_CHOOSE_UZ and res["next"]["free_text_allowed"] is False
        shown = await play(env, other, sid, A1, start=res["next"])
        assert "open_answer" not in {x["type"] for x in shown}


async def test_uz_simpler_coach_context(uz_env: Env, user: uuid.UUID) -> None:
    """«Объясни проще»: teaching_coach с target_language "uz", explain_locale и locale вызова — локаль контента (RU)
    даже при узбекском интерфейсе; без ИИ — пример урока."""
    env = uz_env
    r = await env.c.post(f"/internal/v1/lessons/{A1}/sessions", params=UZ_UI,
                         headers={**env.h(user), "Idempotency-Key": "uz-simpler-1"})
    sid = r.json()["session_id"]
    await play(env, user, sid, A1, until="tip")
    r = await env.c.post(f"/internal/v1/sessions/{sid}/simpler", params={"locale": "uz"}, headers=env.h(user))
    assert r.status_code == 200, r.text
    req = [x for x in env.ai.requests if x["agent"] == "teaching_coach"][-1]
    ctx = req["context"]
    assert ctx["target_language"] == "uz" and ctx["explain_locale"] == "ru" and req["locale"] == "ru"
    assert not {"key_words_pinyin", "examples_pinyin"} & set(ctx["lesson"]) and "example_pinyin" not in r.json()
    env.ai.mode["teaching_coach"] = "unavailable"
    r = await env.c.post(f"/internal/v1/sessions/{sid}/simpler", headers=env.h(user))
    lesson = env.catalog.payload("lesson", A1)
    assert r.json()["source"] == "lesson" and r.json()["example_en"] in [e["en"] for e in lesson["examples"]]


async def _check_status(env: Env, user: uuid.UUID, band: str) -> dict[str, Any]:
    r = await env.c.get("/internal/v1/level-checks/status", params={"band": band, **UZ, "audience": "adults"},
                        headers=env.h(user, issuer="learning-plan"))
    assert r.status_code == 200, r.text
    return dict(r.json())


async def test_uz_level_check_by_pair_bands(uz_env: Env, user: uuid.UUID) -> None:
    """AT-138: «Проверить уровень» — задания курса пары (uz-core) по полосам A0–B1; на последней полосе (B1) — не
    предлагается; задания — lang "uz", разбор ошибок — через пробел."""
    env = uz_env
    assert (await _check_status(env, user, "A1"))["available"] is True
    top = await _check_status(env, user, "B1")
    assert top["available"] is False and top["reason"] == "not_available"
    r = await env.c.post("/internal/v1/level-checks", json={"band": "B1"}, params=UZ,
                         headers={**env.h(user), "Idempotency-Key": "lc-uz-b1"})
    assert r.status_code == 409 and r.json()["code"] == "LEVEL_CHECK_NOT_AVAILABLE"
    r = await env.c.post("/internal/v1/level-checks", json={"band": "A1"}, params=UZ,
                         headers={**env.h(user), "Idempotency-Key": "lc-uz-a1"})
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["lang"] == "uz" and s["level_band"] == "A1"
    assert (await _plan(env, s["session_id"]))["locales"] == ["ru"]
    sid = s["session_id"]
    step = await env.current(user, sid)
    while step["type"] != "done":
        assert step["item"]["lang"] == "uz" and step["item"]["item_id"].startswith(A1)
        env.now += timedelta(seconds=30)
        t = step["item"]["item_type"]
        if t == "gap_fill":  # пропуск с другим апострофом и регистром — засчитан
            c = next(x for x in env.catalog.payload("lesson", A1)["control_items"]
                     if x["item_id"] == step["item"]["item_id"])
            b = {"answer": c["answer"][0].replace(OKINA, "`").replace(TUTUK, "'").upper()}
        else:
            b = spoil(env, step, None) if t == "order_words" else solve(env, step, None)
        step = (await env.answer(user, sid, step, b))["next"]
    result = await env.finish(user, sid)
    assert result["correct"] == result["total"] - 1
    [mistake] = result["mistakes"]
    assert mistake["correct_answer"] == "Aziz mening doʻstim." and " " in (mistake["your_answer"] or "")
    assert "prompt_pinyin" not in mistake
