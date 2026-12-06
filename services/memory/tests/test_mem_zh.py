"""Спринт 10 (К7, К8, INTERNAL_API спринта 10 §4, AT-117, AT-122): китайский и пары в memory.

- карточки урока китайского — по паре ru-zh, с пиньинем слова и примера; карточек ошибок у китайского нет;
- словарь, журнал ошибок, обзор, «Повторение дня», наборы — по паре (pair_id; по умолчанию — пара проекции плана):
  английские и китайские карточки не смешиваются; дневной лимит новых — у каждой пары свой;
- задания китайского — только с выбором (meaning_choice, listen_choice, hanzi_choice, pinyin_choice), голос zh-CN,
  пиньинь в задании, ключей нет; проверка удержания — без gap_fill, сборка без пробелов;
- «Учить» набора HSK — только выбор, карточка с пиньинем; английский набор и задания не изменились;
- пара → курс и язык — из справочника catalog (кеш в БД; catalog недоступен — PAIR_COURSES);
- произношение китайского — 422 LANGUAGE_NOT_SUPPORTED; в обзоре — unavailable.
"""

from __future__ import annotations

import json
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from mem_testkit import WORD_SETS, assert_no_keys, wav
from mem_zh import KEY_WORDS, LESSON, PAIR, SKILL, WORD_SET, WS_WORDS, install, plan, zh_lesson_done

from tilhero_memory.domain import zh
from tilhero_memory.domain.normalize import locate, normalize

ZH_TYPES = {"intro", "meaning_choice", "listen_choice", "hanzi_choice", "pinyin_choice", "check_item"}
HANZI = {kw["en"] for kw in KEY_WORDS}
PINYIN = {kw["en"]: kw["pinyin"] for kw in KEY_WORDS}


async def cards_of(env: Any, user: uuid.UUID) -> list[tuple[Any, ...]]:
    return list(await env.sql("SELECT pair_id, kind, text_en, pinyin, example_pinyin FROM cards WHERE user_id = :u "
                              "AND status <> 'archived' ORDER BY created_at, text_en", u=user))


async def play_collect(env: Any, user: uuid.UUID, sid: str, **q: Any) -> list[dict[str, Any]]:
    """Все задания сессии верно; → показанные задания."""
    shown = []
    task: dict[str, Any] | None = await env.current(user, sid)
    while task is not None:
        shown.append(task)
        res = await env.answer(user, sid, task, await env.correct_body(task))
        task = res["next"]
    return shown


async def zh_user(env: Any, user: uuid.UUID) -> None:
    install(env)
    await env.get(user, "overview")  # возрастная полоса из claims (18+)
    await plan(env, user)
    await zh_lesson_done(env, user, errors=[{"turn_id": "T1", "correction": "我叫安娜。", "evidence": "我是叫安娜",
                                            "error_code": "word_order", "severity": "medium"}])


# ---------------------------------------------------------------- карточки и словарь по паре


async def test_zh_cards_with_pinyin_and_no_error_cards(env, user) -> None:
    await zh_user(env, user)
    rows = await cards_of(env, user)
    assert {r[2] for r in rows} == HANZI and all(r[0] == PAIR for r in rows)
    assert {r[2]: r[3] for r in rows} == PINYIN
    assert all(r[1] == "word" for r in rows) and all(r[4] for r in rows)  # пиньинь примера
    # у китайского карточек ошибок нет (объяснения — английская грамматика, ввода нет)
    assert not [r for r in rows if r[1] == "error"]
    page = await env.get(user, "cards")  # по умолчанию — пара проекции (ru-zh)
    assert {c["text_en"] for c in page["items"]} == HANZI
    assert all(c["pinyin"] == PINYIN[c["text_en"]] for c in page["items"])
    assert (await env.get(user, "cards?q=xièxie"))["items"][0]["text_en"] == "谢谢"  # поиск по пиньиню
    card = next(c for c in page["items"] if c["text_en"] == "你好")
    detail = await env.get(user, f"cards/{card['card_id']}")
    assert detail["example_en"] == "你好，我叫安娜。" and detail["example_pinyin"] == "Nǐ hǎo, wǒ jiào Ānnà."
    assert (await env.get(user, "cards?pair_id=ru-en"))["items"] == []
    assert (await env.get(user, "errors"))["items"] == []


async def test_dictionary_errors_overview_do_not_mix_pairs(env, user) -> None:
    await zh_user(env, user)
    await env.lesson_done(user, errors=[{"turn_id": "T1", "correction": "I am a student.", "evidence": "I student",
                                         "error_code": "missing_be", "severity": "medium"}])
    en = await env.get(user, "cards?pair_id=ru-en&limit=100")
    assert en["items"] and not {c["text_en"] for c in en["items"]} & HANZI
    assert all("pinyin" not in c for c in en["items"])  # английская карточка — форма без изменений
    zh_page = await env.get(user, "cards?limit=100")
    assert {c["text_en"] for c in zh_page["items"]} == HANZI
    assert len((await env.get(user, "errors?pair_id=ru-en"))["items"]) == 1
    assert (await env.get(user, "errors"))["items"] == []
    zh_over = await env.get(user, "overview")
    en_over = await env.get(user, "overview?pair_id=ru-en")
    assert zh_over["total_cards"] == len(HANZI) and en_over["total_cards"] == len(en["items"])
    assert zh_over["new_available"] == 5 and en_over["new_available"] == 5  # лимит новых — у каждой пары свой
    assert zh_over["pronunciation"] == "unavailable"
    # lookup и перевод по тапу — по паре
    found = await env.post(user, "cards/lookup", {"texts": ["你好", "Hello!"]})
    assert [i["card_id"] is not None for i in found["items"]] == [True, False]


# ---------------------------------------------------------------- «Повторение дня»: только выбор


async def test_zh_review_choice_only_voice_and_pinyin(env, user) -> None:
    await zh_user(env, user)
    s = await env.start(user)
    assert s["pair_id"] == PAIR and s["new_cards"] == 5
    shown = await play_collect(env, user, s["session_id"])
    assert {t["type"] for t in shown} == {"intro", "meaning_choice"}
    for t in shown:
        assert t["lang"] == "zh" and t["voice"] == "zh-CN" and t["answer_kind"] in ("none", "choice")
        assert_no_keys(t)
        assert set(t["prompt"]) >= {"pinyin", "example_pinyin"}
    intro = next(t for t in shown if t["type"] == "intro")
    assert intro["prompt"]["pinyin"] == PINYIN[intro["prompt"]["text_en"]] and intro["prompt"]["example_pinyin"]
    await env.post(user, f"review-sessions/{s['session_id']}/finish")
    # английская сессия в тот же день: свои новые карточки, задания без полей китайского
    await env.lesson_done(user)
    en = dict(await env.post(user, "review-sessions?pair_id=ru-en", None, 201, key=f"k-{uuid.uuid4()}"))
    assert en["pair_id"] == "ru-en" and en["new_cards"] == 5
    task = await env.current(user, en["session_id"])
    assert "lang" not in task and "options_pinyin" not in task and task["voice"] == "en-US"
    assert set(task["prompt"]) == {"text_en", "gloss", "example_en", "example_gap", "speech_text", "explanation",
                                   "evidence", "instruction", "prompt_en"}
    card_pairs = await env.sql("SELECT DISTINCT c.pair_id FROM review_tasks t JOIN cards c ON c.card_id = t.card_id "
                               "WHERE t.session_id = :s", s=uuid.UUID(en["session_id"]))
    assert card_pairs == [("ru-en",)]


async def test_zh_recognition_and_production_tasks(env, user) -> None:
    await zh_user(env, user)
    # узнавание (S < 3): перевод по иероглифам и иероглифы на слух (с пиньинем вариантов)
    await env.make_review(user, stability=1.0)
    s = await env.start(user)
    shown = await play_collect(env, user, s["session_id"])
    types = {t["type"] for t in shown}
    assert types <= {"meaning_choice", "listen_choice"} and types
    for t in shown:
        if t["type"] == "listen_choice":
            assert t["prompt"]["speech_text"] in HANZI and set(t["options"]) <= HANZI
            assert t["options_pinyin"] == [PINYIN[o] for o in t["options"]]
        else:
            assert t["prompt"]["text_en"] in HANZI and t["prompt"]["pinyin"] == PINYIN[t["prompt"]["text_en"]]
    await env.post(user, f"review-sessions/{s['session_id']}/finish")
    grades = await env.sql("SELECT DISTINCT grade FROM review_log WHERE user_id = :u AND task_type IN "
                           "('meaning_choice','listen_choice')", u=user)
    assert grades == [("hard",)]
    # «воспроизведение» (S ≥ 3) — выбором: иероглифы по переводу, пиньинь по иероглифам; верно — good
    env.now += timedelta(days=1)
    await env.make_review(user, stability=10.0)
    s = await env.start(user)
    shown = await play_collect(env, user, s["session_id"])
    assert {t["type"] for t in shown} <= {"hanzi_choice", "pinyin_choice"} and shown
    for t in shown:
        assert t["answer_kind"] == "choice" and t["hints"] == ["reveal"] and 2 <= len(t["options"]) <= 4
        if t["type"] == "hanzi_choice":
            assert set(t["options"]) <= HANZI and t["prompt"]["gloss"] and t["prompt"]["text_en"] is None
        else:
            word = t["prompt"]["text_en"]
            assert word in HANZI and t["prompt"]["pinyin"] is None  # пиньинь — то, что нужно выбрать
            right = PINYIN[word]
            assert right in t["options"] and len({zh.norm_pinyin(o) for o in t["options"]}) == len(t["options"])
            if any(ch in "āáǎàēéěèīíǐìōóǒòūúǔù" for ch in right):
                assert set(t["options"]) & set(zh.tone_variants(right))  # тоновые варианты
    grades = await env.sql("SELECT DISTINCT grade FROM review_log WHERE user_id = :u AND task_type IN "
                           "('hanzi_choice','pinyin_choice')", u=user)
    assert grades == [("good",)]
    # ошибка — again и повтор в конце сессии тем же правилом (только выбор)
    env.now += timedelta(days=1)
    await env.make_review(user, stability=10.0)
    s = await env.start(user)
    task = await env.current(user, s["session_id"])
    key = await env.key_of(task["task_id"])
    res = await env.answer(user, s["session_id"], task, {"choice": (key["correct"] + 1) % len(task["options"])})
    assert res["result"] == "incorrect" and res["requeued"] is True
    [(typ,)] = await env.sql("SELECT type FROM review_tasks WHERE requeued_from = :t", t=uuid.UUID(task["task_id"]))
    assert typ in {"meaning_choice", "listen_choice", "hanzi_choice", "pinyin_choice"}
    # ввода текста у китайского нет: ответ text — 422
    nxt = res["next"]
    r = await env.c.post(f"/internal/v1/review-sessions/{s['session_id']}/tasks/{nxt['task_id']}",
                         json={"text": "nǐ hǎo"}, headers=env.h(user))
    assert r.status_code == 422 and r.json()["code"] == "ANSWER_INVALID"


async def test_zh_retention_check_no_text_input(env, user) -> None:
    await zh_user(env, user)
    await env.publish("skills.state.changed.v1", {
        "user_id": str(user), "pair_id": PAIR,
        "changes": [{"skill_id": SKILL, "from": "learning", "to": "demonstrated", "source": "lesson",
                     "evidence_id": str(uuid.uuid4())}],
        "occurred_at": env.now.isoformat().replace("+00:00", "Z")}, "diagnostics")
    env.now += timedelta(days=7, minutes=5)
    s = await env.start(user)
    assert s["checks"] == 1
    checks: list[dict[str, Any]] = []
    task: dict[str, Any] | None = await env.current(user, s["session_id"])
    while task is not None and task["type"] == "check_item":
        checks.append(task)
        res = await env.answer(user, s["session_id"], task, await env.correct_body(task))
        task = res["next"]
    assert len(checks) == 3 and {c["answer_kind"] for c in checks} == {"choice", "order"}  # gap_fill не взят
    single = next(c for c in checks if c["prompt"]["prompt_en"] == "你叫什么名字？")
    assert single["lang"] == "zh" and single["prompt"]["pinyin"] == "Nǐ jiào shénme míngzi?"
    # ревью спринта 11 (M11-1): варианты в порядке seed задания, пиньинь — вместе с ними
    pinyin = {"我叫安娜。": "Wǒ jiào Ānnà.", "谢谢！": "Xièxie!", "再见！": "Zàijiàn!"}
    assert sorted(single["options"]) == sorted(pinyin)
    assert single["options_pinyin"] == [pinyin[o] for o in single["options"]]
    items = res["check_result"]["items"]
    assert res["check_result"]["passed"] is True
    assert {i["correct_answer"] for i in items} >= {"我是学生"}  # сборка — без пробелов
    order = next(i for i in items if i["correct_answer"] == "我是学生")
    assert order["your_answer"] == "我是学生"


# ---------------------------------------------------------------- наборы слов HSK


async def test_zh_word_sets_learn_choice_only(env, user) -> None:
    install(env)
    await env.get(user, "overview")
    await plan(env, user)
    sets = (await env.get(user, "word-sets"))["items"]
    assert [x["set_id"] for x in sets] == [WORD_SET] and sets[0]["total"] == len(WS_WORDS)
    assert all(not x["set_id"].startswith("ws-") for x in sets)  # английские наборы — не в китайском
    assert all(x["set_id"].startswith("ws-") for x in (await env.get(user, "word-sets?pair_id=ru-en"))["items"])
    detail = await env.get(user, f"word-sets/{WORD_SET}")
    w0 = detail["words"][0]
    assert (w0["pinyin"], w0["example_pinyin"], w0["example_tokens"]) == (
        WS_WORDS[0]["pinyin"], WS_WORDS[0]["example_pinyin"], WS_WORDS[0]["example_tokens"])
    s = dict(await env.post(user, f"word-sets/{WORD_SET}/learn", {"batch": 5}, 201, key=f"learn-{uuid.uuid4()}"))
    assert s["mode"] == "learn" and s["pair_id"] == PAIR
    types = [t for (t,) in await env.sql("SELECT type FROM review_tasks WHERE session_id = :s ORDER BY seq",
                                         s=uuid.UUID(s["session_id"]))]
    assert set(types) <= ZH_TYPES and not set(types) & {"typed", "cloze", "assemble", "error_fix"}
    assert types.count("intro") == 5 and len(types) == 20
    shown = await play_collect(env, user, s["session_id"])
    assert all(t["voice"] == "zh-CN" and t["answer_kind"] in ("none", "choice") for t in shown)
    rows = await env.sql("SELECT text_en, pinyin, example_pinyin, status FROM cards WHERE user_id = :u", u=user)
    assert {(r[0], r[1]) for r in rows} == {(w["en"], w["pinyin"]) for w in WS_WORDS[:5]}
    assert all(r[2] and r[3] in ("learning", "review") for r in rows)
    grades = await env.sql("SELECT DISTINCT grade FROM review_log WHERE user_id = :u", u=user)
    assert grades == [("good",)]  # первая оценка — по итогам слова: выбор иероглифов / пиньиня без ошибки
    await env.post(user, f"review-sessions/{s['session_id']}/finish")
    # «Знаю это» — карточка с пиньинем; слово урока и набора (老师) — одна карточка
    known = await env.post(user, f"word-sets/{WORD_SET}/words/nuer/known")
    assert known["status"] == "known" and known["pinyin"] == "nǚ'ér"
    await zh_lesson_done(env, user)
    assert await env.sql("SELECT count(*) FROM cards WHERE user_id = :u AND text_en = '老师'", u=user) == [(1,)]
    # английский набор — задания без изменений (ввод и сборка есть, полей китайского нет)
    if WORD_SETS:
        en = dict(await env.post(user, "word-sets/ws-verbs-a0/learn?pair_id=ru-en", {"batch": 5}, 201,
                                 key=f"learn-{uuid.uuid4()}"))
        assert en["pair_id"] == "ru-en"
        en_types = {t for (t,) in await env.sql("SELECT type FROM review_tasks WHERE session_id = :s",
                                                 s=uuid.UUID(en["session_id"]))}
        assert en_types == {"intro", "meaning_choice", "listen_choice", "typed"}
        task = await env.current(user, en["session_id"])
        assert "lang" not in task and task["voice"] == "en-US"


# ---------------------------------------------------------------- справочник пар, произношение, напоминания


async def test_pairs_directory_cache_and_fallback(env, user) -> None:
    install(env)
    await env.get(user, "overview")
    await plan(env, user)
    assert [x["set_id"] for x in (await env.get(user, "word-sets"))["items"]] == [WORD_SET]
    [(payload,)] = await env.sql("SELECT payload FROM catalog_pairs")
    assert [p["pair_id"] for p in payload["items"]] == ["ru-en", "ru-zh"]
    calls = env.catalog.calls_to("/internal/v1/pairs")
    await env.get(user, "word-sets")
    assert env.catalog.calls_to("/internal/v1/pairs") == calls  # свежий кеш — без запроса
    # публикация курса — перепроверка; пара снята с публикации — наборов нет
    env.catalog.pairs[1] = {**env.catalog.pairs[1], "status": "planned", "course_id": None}
    await env.publish("catalog.version.published.v1", {
        "kind": "course", "key": "zh-core", "version": 2, "previous_version": 1, "action": "published",
        "course_id": "zh-core", "published_by": str(uuid.uuid4()), "published_at": "2026-11-20T05:00:00Z"}, "catalog")
    assert (await env.get(user, "word-sets"))["items"] == []
    assert env.catalog.calls_to("/internal/v1/pairs") == calls + 1
    # catalog недоступен, кеша нет — PAIR_COURSES (ru-zh → zh-core), язык — по pair_id
    await env.sql("DELETE FROM catalog_pairs")
    env.catalog.pairs_down = True
    assert [x["set_id"] for x in (await env.get(user, "word-sets"))["items"]] == [WORD_SET]


async def test_zh_translate_without_english_ai(env, user) -> None:
    """Ревью бэкенда спринта 10 🟢8 (К13): перевод по тапу китайского слова — только статья словаря catalog; статьи
    нет — «перевода нет» (reason not_available) без вызова английского teaching_coach (gloss_word)."""
    await zh_user(env, user)
    before = len(env.ai.requests)
    version = env.catalog.published[("lesson", LESSON)]
    ref = {"kind": "lesson", "key": LESSON, "version": version, "locator": "kwx:0"}
    res = await env.post(user, f"translate?pair_id={PAIR}", {"text": "你好", "content": ref})
    assert res["gloss"] is None and res["source"] is None and res["reason"] == "not_available"
    assert env.ai.requests[before:] == []
    assert env.catalog.calls_to("/internal/v1/glossary/ai-entries") == 0


async def test_zh_pronunciation_not_supported(env, user) -> None:
    await zh_user(env, user)
    env.identity.set(user, voice=True)
    [(card_id,)] = await env.sql("SELECT card_id FROM cards WHERE user_id = :u AND text_en = '你好'", u=user)
    r = await env.c.post(f"/internal/v1/pronunciation?target=card:{card_id}", content=wav(1.5),
                         headers={**env.h(user), "content-type": "audio/wav"})
    assert r.status_code == 422 and r.json()["code"] == "LANGUAGE_NOT_SUPPORTED", r.text
    assert env.ai.speech == []


async def test_reminders_follow_plan_pair(env, user) -> None:
    """Напоминание — по карточкам активной пары: английские к сроку не напоминают, пока активен китайский."""
    install(env)
    await env.get(user, "overview")
    await env.plan(user)  # ru-en
    await env.lesson_done(user)
    await env.make_review(user)
    await plan(env, user)  # переключился на китайский: китайских карточек к сроку нет
    env.now = env.now.replace(hour=14, minute=5)  # 19:05 в Ташкенте
    assert (await env.tick())["reminders_sent"] == 0
    await plan(env, user, "ru-en")
    assert (await env.tick())["reminders_sent"] == 1


# ---------------------------------------------------------------- правила


def test_tone_variants_and_substring_locate() -> None:
    assert zh.tone_variants("nǐ hǎo") == ["nī hǎo", "ní hǎo", "nì hǎo", "nǐ hāo", "nǐ háo", "nǐ hào"]
    assert zh.tone_variants("xièxie") == ["xiēxie", "xiéxie", "xiěxie"]  # лёгкий тон не варьируется
    assert zh.tone_variants("ma") == []
    assert zh.kind_of("你好") == "word" and zh.kind_of("你好！") == "phrase" and zh.kind_of("你叫什么名字") == "phrase"
    assert locate("你叫什么名字？", ["名字"]) == (4, 6)  # подстрокой — пробелов нет
    assert locate("Hello, Anna!", ["anna"]) == (7, 11)  # английский — по границам слов, как раньше
    assert locate("Hellos", ["hello"]) is None
    assert normalize("你好！") == "你好" and normalize("Hello！") == "hello！"  # полноширинные — только у иероглифов


def test_lesson_key_words_fixture_matches_contract() -> None:
    for kw in KEY_WORDS:
        assert "".join(kw["example_tokens"]) == kw["example_en"].replace(" ", "")
        assert kw["en"] in kw["example_en"]
    assert LESSON.startswith("zh-l-a1-")


def test_zh_task_builders_choice_only_without_keys() -> None:
    """Каждый тип задания китайского: варианты с выбором, верный вариант по ключу, ключей в содержимом нет."""
    import uuid as _uuid
    from datetime import UTC, datetime

    from mem_testkit import assert_no_keys as no_keys

    from tilhero_memory.domain import tasks
    from tilhero_memory.models import Card

    now = datetime(2026, 11, 20, tzinfo=UTC)
    words = [(kw["en"], kw["pinyin"], kw["gloss"]) for kw in KEY_WORDS]
    card = Card(card_id=_uuid.uuid4(), user_id=_uuid.uuid4(), pair_id=PAIR, kind="word", key="你好", text_en="你好",
                gloss=words[0][2], gloss_source="course", example_en="你好，我叫安娜。", answers_en=["你好"],
                distractors=[{"en": en, "gloss": g, "pinyin": py} for en, py, g in words[1:]], error=None,
                error_code=None, origin_lesson_id=LESSON, sources=[], status="review", fsrs_state="review",
                stability=10.0, difficulty=5.0, reps=3, lapses=0, last_review_at=now, due_at=now, archived_by=None,
                created_at=now, updated_at=now, pinyin="nǐ hǎo", example_pinyin="Nǐ hǎo, wǒ jiào Ānnà.")
    for typ, field in (("meaning_choice", "gloss"), ("listen_choice", "en"), ("hanzi_choice", "en"),
                       ("pinyin_choice", "pinyin")):
        b = tasks.build_card_task(card, typ, seed="s1", locale="ru", pool=[], lang="zh")
        assert b.type == typ and b.payload["answer_kind"] == "choice" and b.payload["lang"] == "zh"
        no_keys(b.payload)
        options = b.payload["options"]
        assert 2 <= len(options) <= 4 and len(set(options)) == len(options)
        right = {"gloss": "здравствуйте", "en": "你好", "pinyin": "nǐ hǎo"}[field]
        assert options[b.key["correct"]] == right
        if typ == "pinyin_choice":
            assert set(options) & set(zh.tone_variants("nǐ hǎo")) and b.payload["prompt"]["pinyin"] is None
        if typ == "listen_choice":
            assert b.payload["options_pinyin"] == [{en: py for en, py, _ in words}[o] for o in options]
        assert tasks.grade_for(typ, "correct", []) == ("hard" if typ in ("meaning_choice", "listen_choice")
                                                     else "good")
        assert tasks.grade_for(typ, "correct", ["reveal"]) == "again"
    # стадии: новая → intro; S < 3 → узнавание; S ≥ 3 → выбор иероглифов / пиньиня
    seen = {tasks.card_task_type(card, young=False, seed=f"s{i}", lang="zh") for i in range(40)}
    assert seen == {"hanzi_choice", "pinyin_choice"}
    card.stability = 1.0
    assert {tasks.card_task_type(card, young=False, seed=f"s{i}", lang="zh") for i in range(40)} == {
        "meaning_choice", "listen_choice"}
    card.fsrs_state = "new"
    assert tasks.card_task_type(card, young=False, seed="s", lang="zh") == "intro"


# ---------------------------------------------------------------- фикстура-образец потока B (формат сида китайского)

SAMPLE = Path(__file__).resolve().parents[2] / "catalog" / "tests" / "fixtures" / "zh_sample"


async def test_stream_b_sample_lessons_and_word_set(env, user) -> None:
    """Уроки и набор фикстуры потока B (services/catalog/tests/fixtures/zh_sample): карточки с пиньинем, повторение и
    «Учить» — только выбор."""
    if not (SAMPLE / "lessons.json").exists():
        pytest.skip("нет фикстуры-образца потока B")
    lessons = json.loads((SAMPLE / "lessons.json").read_text(encoding="utf-8"))
    [ws] = json.loads((SAMPLE / "word_sets.json").read_text(encoding="utf-8"))
    for payload in lessons:
        env.catalog.data["lesson"][payload["lesson_id"]] = payload
        env.catalog.publish("lesson", payload["lesson_id"], payload)
    env.catalog.publish_word_set(ws)
    await env.get(user, "overview")
    await plan(env, user)
    for payload in lessons:
        ev = env.assessment.feed(user, lesson=payload["lesson_id"])
        env.assessment.feeds[ev]["pair_id"] = PAIR
        await env.publish("assessment.completed.v1", {
            "evaluation_id": ev, "user_id": str(user), "pair_id": PAIR,
            "session_id": env.assessment.feeds[ev]["session_id"], "kind": "lesson", "skill_outcomes": [],
            "practice_only": False, "created_at": env.now.isoformat().replace("+00:00", "Z")}, "assessment")
    expected = {kw["en"]: kw["pinyin"] for p in lessons for kw in p["key_words"]}
    rows = await cards_of(env, user)
    assert {r[2]: r[3] for r in rows} == expected and all(r[0] == PAIR for r in rows)
    await env.make_review(user, stability=10.0)
    s = await env.start(user)
    shown = await play_collect(env, user, s["session_id"])
    assert {t["type"] for t in shown} <= {"hanzi_choice", "pinyin_choice"} and shown
    await env.post(user, f"review-sessions/{s['session_id']}/finish")
    sets = (await env.get(user, "word-sets"))["items"]
    assert ws["set_id"] in {x["set_id"] for x in sets}
    learn = dict(await env.post(user, f"word-sets/{ws['set_id']}/learn", {"batch": 10}, 201,
                                key=f"learn-{uuid.uuid4()}"))
    types = {t for (t,) in await env.sql("SELECT type FROM review_tasks WHERE session_id = :s",
                                         s=uuid.UUID(learn["session_id"]))}
    assert types <= ZH_TYPES and not types & {"typed", "cloze", "assemble", "error_fix"}
