"""Спринт 11 (К2–К5, К7, К11, INTERNAL_API спринта 11 §0, §2, §5.2, Уточнения 2–3; AT-132, AT-134, AT-135, AT-137):
узбекский и третья пара в memory.

- карточки урока ru-uz — ключ uz_key (тот же, что у форм словаря catalog: `maʼno`, `oʻqimoq`, любой апостроф и
  регистр — одна карточка); карточки ошибок uz — с кодами узбекской грамматики, объяснение RU;
- переключение ru-en → ru-zh → ru-uz → ru-en: словарь, наборы, обзор, «Повторение дня», журнал ошибок — свои у каждой
  пары, лимит новых — у каждой свой;
- задания uz — английского пути с вводом (`lang: "uz"`, голос uz-UZ): любой апостроф (' ‘ ’ ` ʻ ʼ) и регистр — верно,
  пропущенный апостроф — «почти» (hard, показ написания); пропуск cloze — только точное слово примера; подсказка
  «первая буква» — oʻ целиком; gap_fill проверки удержания — uz_key;
- «на слух» — только при голосе пары server (К7): без голоса в «Учить» круга «на слух» нет, с голосом — есть;
- узбекский интерфейс + ru-uz — варианты-переводы по-русски (К5);
- перевод по тапу — только словарь catalog, без английского ИИ; произношение uz — 422 LANGUAGE_NOT_SUPPORTED.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

import mem_zh
from mem_testkit import WORD_SETS, assert_no_keys, wav
from mem_uz import (
    CONTROL_ITEMS,
    KEY_WORDS,
    LESSON,
    PAIR,
    SKILL,
    WORD_SET,
    WS_WORDS,
    install,
    plan,
    ru,
    set_voice,
    uz_lesson_done,
)

from tilhero_common.uz import OKINA, TUTUK, uz_key
from tilhero_memory.domain import explanations, pairs, tasks
from tilhero_memory.domain.normalize import card_key, check_gap, compare, locate
from tilhero_memory.models import Card

UZ_WORDS = {kw["en"] for kw in KEY_WORDS}
RU_GLOSSES = {kw["gloss"]["ru"] for kw in KEY_WORDS}
APOS = OKINA + TUTUK
UZ_ERROR = [{"turn_id": "T1", "correction": "Men maktabga boraman.", "evidence": "Men maktab boraman",
             "error_code": "case_suffix", "severity": "medium"}]
Answer = Callable[[dict[str, Any], dict[str, Any]], Awaitable[dict[str, Any]]]


def ascii_upper(text: str) -> str:
    """Тот же ответ с ASCII-апострофом и прописными буквами (так набирают на любой клавиатуре)."""
    return "".join("'" if ch in APOS else ch for ch in text).upper()


def no_apostrophes(text: str) -> str:
    return "".join(ch for ch in text if ch not in APOS)


async def uz_user(env: Any, user: uuid.UUID, *, errors: list[dict[str, Any]] | None = None) -> None:
    install(env)
    await env.get(user, "overview")  # возрастная полоса из claims (18+)
    await plan(env, user)
    await uz_lesson_done(env, user, errors=UZ_ERROR if errors is None else errors)


async def play(env: Any, user: uuid.UUID, sid: str, answer: Answer) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Все задания сессии ответом answer(задание, ключ) → [(задание, результат)]."""
    out = []
    task: dict[str, Any] | None = await env.current(user, sid)
    while task is not None:
        key = await env.key_of(task["task_id"])
        res = await env.answer(user, sid, task, await answer(task, key))
        out.append((task, res))
        task = res["next"]
    return out


def typing(env: Any, transform: Callable[[str], str]) -> Answer:
    """Ввод — transform(верное написание), остальное — верно по ключу."""
    async def answer(task: dict[str, Any], key: dict[str, Any]) -> dict[str, Any]:
        if task["answer_kind"] == "text" and task["type"] != "check_item":
            return {"text": transform(str(key["display"]))}
        return dict(await env.correct_body(task))
    return answer


# ---------------------------------------------------------------- карточки, ключи, ошибки


async def test_uz_cards_keys_and_error_cards(env, user) -> None:
    await uz_user(env, user)
    rows = await env.sql("SELECT pair_id, kind, key, text_en, pinyin, error_code, gloss FROM cards "
                         "WHERE user_id = :u AND status <> 'archived'", u=user)
    words = [r for r in rows if r[1] == "word"]
    assert {r[3] for r in words} == UZ_WORDS and all(r[0] == PAIR and r[4] is None for r in rows)
    assert all(r[2] == uz_key(r[3]) for r in words)  # ключ карточки = форма словаря catalog
    assert {r[2] for r in words} >= {"maʼno", "oʻqituvchi", "oʻn", "yoʻq"}
    # ошибка оценщика uz: свой код и объяснение только по-русски (К5)
    [err] = [r for r in rows if r[1] == "error"]
    assert err[5] == "case_suffix" and err[6] == {"ru": "Падежное окончание", "uz": ""}
    journal = (await env.get(user, "errors"))["items"]
    assert [(i["error_code"], i["explanation"]) for i in journal] == [
        ("case_suffix", {"ru": "Падежное окончание", "uz": ""})]
    # любой апостроф и регистр — та же карточка (lookup, поиск словаря)
    found = await env.post(user, "cards/lookup", {"texts": ["O'QITUVCHI", "ma'no", "moʻn", "Yo‘q", "oʼn"]})
    assert [i["card_id"] is not None for i in found["items"]] == [True, True, False, True, True]
    assert [c["text_en"] for c in (await env.get(user, "cards?q=o'qituvchi"))["items"]] == ["oʻqituvchi"]
    # ревью 🟢8: тутук после o/g в контенте (moʼjiza) — поиск с ASCII-апострофом находит по ключу карточки (uz_key)
    tutuk = "mo" + TUTUK + "jiza"
    await env.sql("UPDATE cards SET text_en = :t, key = :k WHERE user_id = :u AND key = :old",
                  t=tutuk, k=uz_key(tutuk), u=user, old=uz_key("maʼno"))
    for q in ("mo'jiza", "MO’JIZA", "moʻjiza"):
        assert [c["text_en"] for c in (await env.get(user, f"cards?q={q}"))["items"]] == [tutuk], q
    await env.sql("UPDATE cards SET text_en = 'maʼno', key = :k WHERE user_id = :u AND text_en = :t",
                  k=uz_key("maʼno"), u=user, t=tutuk)
    page = (await env.get(user, "cards?kind=word&limit=100"))["items"]
    assert {c["text_en"] for c in page} == UZ_WORDS and all("pinyin" not in c for c in page)
    assert all(c["gloss"]["ru"] and c["gloss"]["uz"] == "" for c in page)
    # повторная оценка того же урока — без дублей (ключ тот же)
    await uz_lesson_done(env, user, errors=[])
    assert await env.sql("SELECT count(*) FROM cards WHERE user_id = :u AND kind = 'word'", u=user) == [
        (len(UZ_WORDS),)]


async def test_switch_en_zh_uz_en_nothing_mixes(env, user) -> None:
    """AT-132: у каждой пары свои словарь, наборы, обзор, повторения и журнал ошибок; лимит новых — у каждой свой."""
    mem_zh.install(env)
    install(env)
    await env.get(user, "overview")
    await env.plan(user)  # ru-en
    await env.lesson_done(user, errors=[{"turn_id": "T1", "correction": "I am a student.", "evidence": "I student",
                                         "error_code": "missing_be", "severity": "medium"}])
    await mem_zh.plan(env, user)  # ru-zh
    await mem_zh.zh_lesson_done(env, user)
    await plan(env, user)  # ru-uz
    await uz_lesson_done(env, user, errors=UZ_ERROR)
    texts = {p:{c["text_en"] for c in (await env.get(user, f"cards?pair_id={p}&kind=word&limit=100"))["items"]}
             for p in ("ru-en", "ru-zh", PAIR)}
    assert texts[PAIR] == UZ_WORDS and texts["ru-zh"] == {kw["en"] for kw in mem_zh.KEY_WORDS}
    assert texts["ru-en"] and not texts["ru-en"] & (UZ_WORDS | texts["ru-zh"])
    assert {c["text_en"] for c in (await env.get(user, "cards?kind=word&limit=100"))["items"]} == UZ_WORDS
    assert [i["error_code"] for i in (await env.get(user, "errors"))["items"]] == ["case_suffix"]
    assert [i["error_code"] for i in (await env.get(user, "errors?pair_id=ru-en"))["items"]] == ["missing_be"]
    assert (await env.get(user, "errors?pair_id=ru-zh"))["items"] == []
    # наборы — по курсу пары
    assert [x["set_id"] for x in (await env.get(user, "word-sets"))["items"]] == [WORD_SET]
    assert [x["set_id"] for x in (await env.get(user, "word-sets?pair_id=ru-zh"))["items"]] == [mem_zh.WORD_SET]
    if WORD_SETS:
        assert all(x["set_id"].startswith("ws-") for x in (await env.get(user, "word-sets?pair_id=ru-en"))["items"])
    # «Повторение дня»: активная пара плана; у каждой пары свой дневной лимит новых
    for p in (PAIR, "ru-zh", "ru-en"):
        await plan(env, user, p)
        s = await env.start(user)
        assert s["pair_id"] == p and s["new_cards"] == 5, p
        card_pairs = await env.sql("SELECT DISTINCT c.pair_id FROM review_tasks t JOIN cards c "
                                   "ON c.card_id = t.card_id WHERE t.session_id = :s", s=uuid.UUID(s["session_id"]))
        assert card_pairs == [(p,)]
        task = await env.current(user, s["session_id"])
        assert task.get("lang") == {"ru-en": None, "ru-zh": "zh", PAIR: "uz"}[p]
        assert task["voice"] == {"ru-en": "en-US", "ru-zh": "zh-CN", PAIR: "uz-UZ"}[p]
        await env.post(user, f"review-sessions/{s['session_id']}/cancel")
    overview = {p: await env.get(user, f"overview?pair_id={p}") for p in ("ru-en", "ru-zh", PAIR)}
    assert overview[PAIR]["total_cards"] == len(UZ_WORDS) + 1  # + карточка ошибки
    assert overview["ru-zh"]["total_cards"] == len(mem_zh.KEY_WORDS)
    assert overview[PAIR]["pronunciation"] == "unavailable"


# ---------------------------------------------------------------- «Повторение дня»: ввод с апострофами


async def test_uz_review_typed_any_apostrophe_correct_missing_almost(env, user) -> None:
    await uz_user(env, user)
    await env.make_review(user, stability=10.0)
    s = await env.start(user)
    assert s["pair_id"] == PAIR
    hinted = False
    results: list[tuple[str, str, str | None]] = []
    task: dict[str, Any] | None = await env.current(user, s["session_id"])
    while task is not None:
        assert task["lang"] == "uz" and task["voice"] == "uz-UZ" and "options_pinyin" not in task
        assert set(task["prompt"]) == {"text_en", "gloss", "example_en", "example_gap", "speech_text", "explanation",
                                       "evidence", "instruction", "prompt_en"}
        assert task["answer_kind"] == "text" and task["type"] in ("typed", "cloze", "error_fix")
        assert_no_keys(task)
        key = await env.key_of(task["task_id"])
        display = str(key["display"])
        if display == "kitob":  # пример «Men kitobni oʻqidim.» — словоформа: пропуска нет (Уточнение 3)
            assert task["type"] == "typed" and task["prompt"]["example_gap"] is None
        if display == "oʻn":
            assert task["prompt"]["example_gap"] == "Menda ___ kitob bor."
        if not hinted and display.startswith("oʻ"):
            r = await env.post(user, f"review-sessions/{s['session_id']}/tasks/{task['task_id']}/hint",
                               {"kind": "first_letter"})
            assert r["text"] == "oʻ…"
            hinted = True
        given = no_apostrophes(display) if any(ch in APOS for ch in display) else display.upper()
        res = await env.answer(user, s["session_id"], task, {"text": given})
        results.append((display, res["result"], res["correct_answer"]))
        task = res["next"]
    assert hinted
    for display, result, shown in results:
        assert result == ("almost" if any(ch in APOS for ch in display) else "correct"), display
        assert shown == display  # верное написание показывается
    grades = dict(await env.sql("SELECT c.text_en, l.grade FROM review_log l JOIN cards c ON c.card_id = l.card_id "
                                "WHERE l.user_id = :u", u=user))
    assert grades["maʼno"] == "hard" and grades["kitob"] == "good" and grades["oʻn"] == "hard"
    await env.post(user, f"review-sessions/{s['session_id']}/finish")
    # на следующий день: тот же ответ с ASCII-апострофом и прописными буквами — верно
    env.now += timedelta(days=1)
    await env.make_review(user, stability=10.0)
    s = await env.start(user)
    played = await play(env, user, s["session_id"], typing(env, ascii_upper))
    assert played and all(res["result"] == "correct" for _, res in played)


async def test_uz_recognition_without_voice_meaning_only(env, user) -> None:
    await uz_user(env, user, errors=[])
    await env.make_review(user, stability=1.0)
    s = await env.start(user)
    played = await play(env, user, s["session_id"], typing(env, ascii_upper))
    assert {t["type"] for t, _ in played} == {"meaning_choice"}  # без голоса пары — без «на слух» (К7)
    [(stats,)] = await env.sql("SELECT stats FROM review_sessions WHERE session_id = :s",
                               s=uuid.UUID(s["session_id"]))
    assert stats["lang"] == "uz" and stats["listen"] is False


async def test_uz_retention_check_gap_fill_uz_key(env, user) -> None:
    await uz_user(env, user, errors=[])
    await env.publish("skills.state.changed.v1", {
        "user_id": str(user), "pair_id": PAIR,
        "changes": [{"skill_id": SKILL, "from": "learning", "to": "demonstrated", "source": "lesson",
                     "evidence_id": str(uuid.uuid4())}],
        "occurred_at": env.now.isoformat().replace("+00:00", "Z")}, "diagnostics")
    env.now += timedelta(days=7, minutes=5)
    s = await env.start(user)
    assert s["checks"] == 1
    checks: list[dict[str, Any]] = []
    res: dict[str, Any] = {}
    task: dict[str, Any] | None = await env.current(user, s["session_id"])
    while task is not None and task["type"] == "check_item":
        checks.append(task)
        body = {"text": "O'N"} if task["answer_kind"] == "text" else await env.correct_body(task)
        res = await env.answer(user, s["session_id"], task, body)
        task = res["next"]
    assert len(checks) == 3 and {c["answer_kind"] for c in checks} == {"text", "choice"}  # ввод у uz есть (К4)
    assert all(c["lang"] == "uz" and c["voice"] == "uz-UZ" for c in checks)
    gap = next(i for i in res["check_result"]["items"] if i["prompt_en"] == "Menda ___ kitob bor.")
    assert gap == {"prompt_en": "Menda ___ kitob bor.", "your_answer": "O'N", "correct_answer": "oʻn",
                   "correct": True}
    assert res["check_result"]["passed"] is True


# ---------------------------------------------------------------- «Учить» набора и голос пары


async def test_uz_learn_word_set_listen_only_with_server_voice(env, user) -> None:
    install(env)  # голоса у пары нет (К7 по умолчанию)
    await env.get(user, "overview")
    await plan(env, user)
    sets = (await env.get(user, "word-sets"))["items"]
    assert [x["set_id"] for x in sets] == [WORD_SET] and sets[0]["total"] == len(WS_WORDS)
    s = dict(await env.post(user, f"word-sets/{WORD_SET}/learn", {"batch": 5}, 201, key=f"learn-{uuid.uuid4()}"))
    assert s["mode"] == "learn" and s["pair_id"] == PAIR
    played = await play(env, user, s["session_id"], typing(env, ascii_upper))
    types = [t["type"] for t, _ in played]
    assert types.count("intro") == 5 and types.count("meaning_choice") == 5 and types.count("typed") == 5
    assert "listen_choice" not in types and len(types) == 15
    assert all(t["lang"] == "uz" and t["voice"] == "uz-UZ" for t, _ in played)
    assert all(res["result"] == "correct" for t, res in played if t["type"] == "typed")
    await env.post(user, f"review-sessions/{s['session_id']}/finish")
    rows = await env.sql("SELECT key, text_en FROM cards WHERE user_id = :u", u=user)
    assert {k for k, _ in rows} == {uz_key(w["en"]) for w in WS_WORDS[:5]}
    assert all(k == uz_key(t) == card_key(t, "uz") for k, t in rows)  # ключ = форма словаря catalog
    assert {"maʼno", "oʻqimoq"} <= {k for k, _ in rows}
    # голос включён в «Языках» (рычаг К7) — новая сессия «Учить» с кругом «на слух»
    await set_voice(env, "server")
    s2 = dict(await env.post(user, f"word-sets/{WORD_SET}/learn", {"batch": 5}, 201, key=f"learn-{uuid.uuid4()}"))
    played = await play(env, user, s2["session_id"], typing(env, ascii_upper))
    listen = [t for t, _ in played if t["type"] == "listen_choice"]
    rest = {w["en"] for w in WS_WORDS[5:]}
    assert len(listen) == len(rest) == 3 and len(played) == 12
    assert all(t["prompt"]["speech_text"] in rest and t["voice"] == "uz-UZ" for t in listen)
    [(stats,)] = await env.sql("SELECT stats FROM review_sessions WHERE session_id = :s",
                               s=uuid.UUID(s2["session_id"]))
    assert "listen" not in stats


async def test_uz_word_set_and_lesson_share_cards(env, user) -> None:
    await uz_user(env, user, errors=[])
    detail = await env.get(user, f"word-sets/{WORD_SET}")
    by_word = {w["en"]: w for w in detail["words"]}
    lesson_cards = dict(await env.sql("SELECT key, card_id FROM cards WHERE user_id = :u", u=user))
    for word in ("oʻqituvchi", "maʼno"):  # слово урока и набора — одна карточка
        assert by_word[word]["card_id"] == str(lesson_cards[uz_key(word)]) and by_word[word]["status"] != "new"
    assert by_word["togʻ"]["card_id"] is None and by_word["togʻ"]["status"] == "new"
    known = await env.post(user, f"word-sets/{WORD_SET}/words/mano/known")
    assert known["status"] == "known" and known["card_id"] == str(lesson_cards["maʼno"])
    assert await env.sql("SELECT count(*) FROM cards WHERE user_id = :u AND key = 'maʼno'", u=user) == [(1,)]
    assert by_word["oʻgʻil"]["forms"] == ["oʻgʻli"]


async def test_kids_have_no_uzbek_sets(env, user) -> None:
    install(env)
    assert (await env.get(user, f"word-sets?pair_id={PAIR}", age_band="6-9"))["items"] == []


# ---------------------------------------------------------------- локаль контента, перевод, произношение


async def test_uz_interface_content_in_russian(env, user) -> None:
    """AT-135: узбекский интерфейс + ru-uz — варианты-переводы по-русски, без пустых строк."""
    install(env)
    await env.get(user, "overview")
    await plan(env, user, ui_lang="uz")
    await uz_lesson_done(env, user, errors=[])
    s = await env.start(user)
    [(locale, stats)] = await env.sql("SELECT locale, stats FROM review_sessions WHERE session_id = :s",
                                      s=uuid.UUID(s["session_id"]))
    assert locale == "uz" and stats["content_locale"] == "ru" and stats["listen"] is False
    played = await play(env, user, s["session_id"], typing(env, ascii_upper))
    meaning = [t for t, _ in played if t["type"] == "meaning_choice"]
    assert meaning and all(t["options"] and all(o.strip() for o in t["options"]) for t in meaning)
    assert all(set(t["options"]) <= RU_GLOSSES for t in meaning)
    assert all(res["correct_answer"] in RU_GLOSSES for t, res in played if t["type"] == "meaning_choice")


async def test_uz_translate_catalog_only(env, user) -> None:
    """Перевод по тапу uz — только статья словаря catalog (основу словоформы находит catalog: kitobni → kitob);
    статьи нет — «перевода нет» без английского teaching_coach."""
    await uz_user(env, user, errors=[])
    version = env.catalog.published[("lesson", LESSON)]
    ref = {"kind": "lesson", "key": LESSON, "version": version, "locator": "kwx:3"}  # «Men kitobni oʻqidim.»
    before = len(env.ai.requests)
    res = await env.post(user, "translate", {"text": "oʻqidim", "content": ref})
    assert res["gloss"] is None and res["reason"] == "not_available"
    env.catalog.add_entry(lemma="kitob", forms=["kitob", "kitobni"], gloss=ru("книга"), source="course")
    res = await env.post(user, "translate", {"text": "kitobni", "content": ref})
    [(card_id,)] = await env.sql("SELECT card_id FROM cards WHERE user_id = :u AND key = 'kitob'", u=user)
    assert res["gloss"] == {"ru": "книга", "uz": ""} and res["lemma"] == "kitob"
    assert res["in_dictionary"] == str(card_id)  # карточка по лемме статьи
    assert env.ai.requests[before:] == [] and env.catalog.calls_to("/internal/v1/glossary/ai-entries") == 0


async def test_uz_pronunciation_not_supported(env, user) -> None:
    await uz_user(env, user, errors=[])
    env.identity.set(user, voice=True)
    [(card_id,)] = await env.sql("SELECT card_id FROM cards WHERE user_id = :u AND key = 'salom'", u=user)
    version = env.catalog.published[("lesson", LESSON)]
    for target in (f"card:{card_id}", f"sentence:lesson:{LESSON}:{version}:kw:0"):
        r = await env.c.post(f"/internal/v1/pronunciation?target={target}", content=wav(1.5),
                             headers={**env.h(user), "content-type": "audio/wav"})
        assert r.status_code == 422 and r.json()["code"] == "LANGUAGE_NOT_SUPPORTED", r.text
        assert r.json()["details"] == {"language": "uz"}
    assert env.ai.speech == []
    assert (await env.get(user, "overview"))["pronunciation"] == "unavailable"


# ---------------------------------------------------------------- правила (без стенда)


def test_compare_apostrophes_case_and_almost() -> None:
    uz = "uz"
    for given in ("oʻqituvchi", "o'qituvchi", "o‘qituvchi", "o’qituvchi", "o`qituvchi", "o´qituvchi", "oʼqituvchi",
                  "OʻQITUVCHI", " O'qituvchi. "):
        assert compare(given, ["oʻqituvchi"], uz) == "correct", given
    assert compare("ma'no", ["maʼno"], uz) == "correct" and compare("mo'jiza", ["moʼjiza"], uz) == "correct"
    # пропущенный апостроф — «почти» (o и oʻ — разные буквы, Уточнение 2), в том числе в коротком слове
    for given, answer in (("on", "oʻn"), ("oqituvchi", "oʻqituvchi"), ("mano", "maʼno"), ("tog", "togʻ"),
                          ("yoq, rahmat", "yoʻq, rahmat")):
        assert compare(given, [answer], uz) == "almost", given
    assert compare("kitobb", ["kitob"], uz) == "almost"  # опечатка — как у английского
    assert compare("daftar", ["kitob"], uz) == "incorrect" and compare("", ["kitob"], uz) == "incorrect"
    assert compare("Mening ismim Aziz", ["Mening ismim …"], uz) == "correct"
    # английские сокращения у узбекского не раскрываются; английский — без изменений
    assert compare("i am", ["i'm"], uz) == "incorrect" and compare("I am", ["I'm"]) == "correct"
    assert compare("on", ["oʻn"]) == "incorrect"


def test_check_gap_and_card_key() -> None:
    assert check_gap("O'N", ["oʻn"], "uz") and check_gap("oʼn", ["oʻn"], "uz") and check_gap("Oʻn.", ["oʻn"], "uz")
    assert not check_gap("on", ["oʻn"], "uz") and not check_gap("", ["oʻn"], "uz")
    assert card_key("Maʼno", "uz") == card_key("ma'no", "uz") == uz_key("maʼno") == "maʼno"
    assert card_key("O‘qimoq", "uz") == "oʻqimoq"
    assert card_key("Hello!") == "hello" and card_key("你好！", "zh") == "你好"  # английский и китайский — как раньше


def test_locate_exact_word_only() -> None:
    uz = "uz"
    s = "Men kitobni oʻqidim."
    assert locate(s, ["kitob"], uz) is None  # словоформа не разбирается (Уточнение 3)
    assert locate(s, ["kitobni"], uz) == (4, 11)
    assert locate("Menda oʻn kitob bor.", ["o'n"], uz) == (6, 9)
    assert locate("Bu togʻ juda baland.", ["togʻ"], uz) == (3, 7)  # ʻ в конце слова — часть слова
    assert locate("«Salom», dedi u.", ["salom"], uz) == (1, 6)
    assert locate("'Salom' dedi u.", ["salom"], uz) == (1, 6)  # ASCII-кавычки не входят в слово
    assert locate("Tez-tez keladi.", ["tez-tez"], uz) == (0, 7) and locate("Tez-tez keladi.", ["tez"], uz) is None
    assert locate("Yoʻq, rahmat.", ["yoʻq, rahmat"], uz) == (0, 12)


def test_first_letter_hint_uz() -> None:
    def hint(display: str, lang: str = "uz") -> str:
        return tasks.hint_text("first_letter", {"display": display, "lang": lang})
    assert hint("oʻqituvchi") == "oʻ…" and hint("Gʻisht") == "Gʻ…" and hint("shahar") == "sh…"
    assert hint("choy") == "ch…" and hint("kitob") == "k…" and hint("maʼno") == "m…"
    assert hint("oʻqituvchi", "en") == "o…"  # английский — как раньше


def test_explanations_uz_codes_russian_only() -> None:
    for code in ("case_suffix", "possessive_suffix", "personal_ending", "word_order", "vocabulary", "spelling",
                 "plural", "verb_form", "question_form", "pronoun", "other"):
        assert explanations.known_code(code, "uz") == code
        label, text = explanations.label(code, "uz"), explanations.explanation(code, "uz")
        assert label["ru"] and text["ru"] and label["uz"] == "" and text["uz"] == ""
        assert "англ" not in text["ru"].lower() and "провал" not in text["ru"].lower()
    assert explanations.known_code("article", "uz") == "other"  # артиклей в узбекском нет
    assert explanations.known_code("case_suffix") == "other"  # английский справочник — без изменений
    assert explanations.label("word_order") == explanations.label("word_order", "en")
    assert explanations.label("word_order", "uz") != explanations.label("word_order")


def test_pairs_voice_and_content_locales() -> None:
    parsed = pairs.parse_pairs({"items": [
        {"pair_id": "ru-en", "target": "en", "status": "published", "course_id": "en-core",
         "ui_locales": ["ru", "uz"]},
        {"pair_id": "ru-zh", "target": "zh", "status": "published", "course_id": "zh-core",
         "ui_locales": ["ru", "uz"], "voice": "server"},
        {"pair_id": "ru-uz", "target": "uz", "status": "published", "course_id": "uz-core", "ui_locales": ["ru"],
         "voice": None},
        {"pair_id": "ru-kk", "target": "kk", "status": "planned", "course_id": None, "voice": "robot"},
    ]})
    assert parsed["ru-en"].voice == "server"  # поля нет — английский server
    assert parsed["ru-zh"].voice == "server" and parsed["ru-uz"].voice is None and parsed["ru-kk"].voice is None
    assert parsed["ru-uz"].ui_locales == ("ru",) and parsed["ru-kk"].ui_locales == ("ru", "uz")
    uz = pairs.PairCtx("ru-uz", "uz-core", "uz", None, ("ru",))
    assert not uz.listen and uz.content_locale("uz") == "ru" and uz.content_locale("ru") == "ru"
    assert pairs.PairCtx("ru-uz", "uz-core", "uz", "server", ("ru",)).listen
    assert pairs.PairCtx("ru-zh", "zh-core", "zh").listen and pairs.PairCtx("ru-en", "en-core", "en").listen
    assert pairs.PairCtx("ru-en", "en-core", "en").content_locale("uz") == "uz"
    fallback = pairs.PairCtx.fallback("ru-uz", "uz-core")  # справочник недоступен: голоса нет, локаль RU
    assert (fallback.lang, fallback.voice, fallback.ui_locales, fallback.listen) == ("uz", None, ("ru",), False)


def test_task_types_listen_and_lang_tags() -> None:
    from datetime import UTC, datetime

    now = datetime(2026, 12, 5, tzinfo=UTC)
    card = Card(card_id=uuid.uuid4(), user_id=uuid.uuid4(), pair_id=PAIR, kind="word", key="oʻn", text_en="oʻn",
                gloss=ru("десять"), gloss_source="course", example_en="Menda oʻn kitob bor.", answers_en=["oʻn"],
                distractors=[{"en": kw["en"], "gloss": kw["gloss"]} for kw in KEY_WORDS[:4]], error=None,
                error_code=None, origin_lesson_id=LESSON, sources=[], status="learning", fsrs_state="learning",
                stability=1.0, difficulty=5.0, reps=1, lapses=0, last_review_at=now, due_at=now, archived_by=None,
                created_at=now, updated_at=now, pinyin=None, example_pinyin=None)
    seeds = [f"s{i}" for i in range(40)]
    assert {tasks.card_task_type(card, young=False, seed=s, lang="uz", listen=False) for s in seeds} == {
        "meaning_choice"}
    assert {tasks.card_task_type(card, young=False, seed=s, lang="uz") for s in seeds} == {
        "meaning_choice", "listen_choice"}
    card.stability, card.fsrs_state = 10.0, "review"
    assert {tasks.card_task_type(card, young=False, seed=s, lang="uz") for s in seeds} == {"typed", "cloze"}
    for typ in ("intro", "meaning_choice", "listen_choice", "typed", "cloze"):
        b = tasks.build_card_task(card, typ, seed="s1", locale="uz", pool=[], lang="uz")
        assert b.payload["lang"] == "uz" and (typ == "intro" or b.key["lang"] == "uz")
        assert "options_pinyin" not in b.payload
        en = tasks.build_card_task(card, typ, seed="s1", locale="ru", pool=[])
        assert "lang" not in en.payload and "lang" not in en.key  # английский — без изменений
    meaning = tasks.build_card_task(card, "meaning_choice", seed="s1", locale="uz", pool=[], lang="uz")
    assert all(o for o in meaning.payload["options"])  # пустой uz — запасной RU
    cloze = tasks.build_card_task(card, "cloze", seed="s1", locale="ru", pool=[], lang="uz")
    assert cloze.payload["prompt"]["example_gap"] == "Menda ___ kitob bor." and cloze.key["display"] == "oʻn"
    check = tasks.check_answer("cloze", cloze.payload, cloze.key, {"text": "O'N"})
    assert check.result == "correct"
    assert tasks.check_answer("cloze", cloze.payload, cloze.key, {"text": "on"}).result == "almost"
    item = next(ci for ci in CONTROL_ITEMS if ci["type"] == "gap_fill")
    assert tasks.valid_check_item(item, "uz")  # ввод в проверке у uz есть (К4), у zh — нет
    assert not tasks.valid_check_item(item, "zh")
