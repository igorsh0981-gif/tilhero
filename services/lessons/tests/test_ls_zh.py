"""Спринт 10 · поток C: короткий урок китайского (INTERNAL_API спринта 10 §2.1–2.2, К2, К3, К8–К10, К20, AT-118, AT-119,
AT-123) — пиньинь (слоги, тоны, эризация, сандхи), сборка частей и минимумы для zh, шаги tone_choice / pinyin_choice /
hanzi_choice (варианты правдоподобны и однозначны, ключей нет), лёгкий режим, сборка без пробелов, пропуск подстрокой,
сквозной урок пары ru-zh, ролевая игра с пиньинем и голосами zh-CN, ИИ с target_language, проверка уровня по паре.
Английский — в тех же тестах без полей спринта 10.

Контент — фикстура-образец `fixtures/zh_sample` (4 урока zh-core); сборка частей на ВСЕХ уроках сида китайского
(`services/catalog/migrations/seed/zh/**`) — тест пропускается, пока сида нет (его включит интеграция)."""

from __future__ import annotations

import re
import uuid
from datetime import timedelta
from typing import Any

import pytest
from conftest import Env
from ls_testkit import ZH_DATA, ZH_SEED, assert_no_keys, load_zh
from micro_kit import body, play, solve, spoil

from tilhero_lessons.domain import micro, micro_zh
from tilhero_lessons.domain import pinyin as py
from tilhero_lessons.domain.content import control_item_view, voices

ZH = {"pair_id": "ru-zh"}
FIXTURE_LESSONS = ZH_DATA["lesson"]
SEED_LESSONS = load_zh(ZH_SEED).get("lesson", {})
HANZI_ANSWER_KINDS = {"hanzi_choice", "listen_choice", "gap_fill", "assemble"}
PINYIN_OPTION_KINDS = {"tone_choice", "pinyin_choice"}


# ---------------------------------------------------------------- пиньинь


@pytest.mark.parametrize(("text", "expected"), [
    ("nǐ hǎo", [("ni", 3), ("hao", 3)]),
    ("Zhōngguórén", [("zhong", 1), ("guo", 2), ("ren", 2)]),
    ("xièxie", [("xie", 4), ("xie", 0)]),
    ("Xī'ān", [("xi", 1), ("an", 1)]),
    ("duìbuqǐ", [("dui", 4), ("bu", 0), ("qi", 3)]),
    ("yìdiǎnr", [("yi", 4), ("dian", 3)]),
    ("Wǒ shì xuésheng.", [("wo", 3), ("shi", 4), ("xue", 2), ("sheng", 0)]),
    ("lǜsè", [("lü", 4), ("se", 4)]),
    ("shénme", [("shen", 2), ("me", 0)]),
])
def test_pinyin_syllables(text: str, expected: list[tuple[str, int]]) -> None:
    pieces = py.parse(text)
    assert pieces is not None and py.render(pieces) == text
    assert [(s.base, s.tone) for s in py.syllables(pieces)] == expected


@pytest.mark.parametrize("text", ["ni3 hao3", "hello", "", "  ", "nǐ hǎo 1", "Нихао", "xyz"])
def test_pinyin_rejects_non_pinyin(text: str) -> None:
    assert py.parse(text) is None


def test_retone_marks_and_case() -> None:
    def one(text: str, tone: int) -> str:
        pieces = py.parse(text)
        assert pieces is not None
        return py.retone(py.syllables(pieces)[0], tone).text
    assert [one("ma", t) for t in (1, 2, 3, 4, 0)] == ["mā", "má", "mǎ", "mà", "ma"]
    assert one("liù", 3) == "liǔ" and one("duì", 1) == "duī" and one("gǒu", 2) == "góu" and one("xué", 4) == "xuè"
    assert one("Nǐ", 2) == "Ní" and one("nǚ", 4) == "nǜ" and one("nǎr", 4) == "nàr"


def test_align_hanzi_with_syllables_and_erhua() -> None:
    assert py.align("一点儿", py.parse("yìdiǎnr") or []) == [0, 1, 1]
    assert py.align("我是学生。", py.parse("Wǒ shì xuésheng.") or []) == [0, 1, 2, 3, -1]
    assert py.align("这儿很近。", py.parse("Zhèr hěn jìn.") or []) == [0, 0, 1, 2, -1]
    assert py.align("你好", py.parse("nǐ") or []) is None  # слогов меньше, чем иероглифов
    assert py.align("我有2个", py.parse("wǒ yǒu gè") or []) is None  # цифра — не выравнивается
    assert py.surface([3, 3]) == [2, 3] and py.surface([3, 3, 3]) == [2, 2, 3] and py.surface([2, 3]) == [2, 3]


def _kw(en: str, pin: str, ru: str = "x") -> dict[str, Any]:
    return {"en": en, "pinyin": pin, "gloss": {"ru": ru, "uz": ru}, "example_en": en}


def test_tone_variants_are_real_and_unambiguous() -> None:
    # 你好 nǐ hǎo: «ní hǎo» звучит так же (сандхи третьего тона) — не вариант
    variants = micro_zh.tone_variants(_kw("你好", "nǐ hǎo"), count=10)
    assert "ní hǎo" not in variants and {"nī hǎo", "nì hǎo"} <= set(variants)
    for v in variants:  # меняется тон ровно одного слога, слог реальный
        a, b = py.syllables(py.parse(v) or []), py.syllables(py.parse("nǐ hǎo") or [])
        diff = [(x, y) for x, y in zip(a, b, strict=True) if x.tone != y.tone]
        assert len(diff) == 1 and py.real(diff[0][0].base, diff[0][0].tone) and diff[0][0].base == diff[0][1].base
    # 没有 méi yǒu: «měi yǒu» звучало бы как méi yǒu
    assert "měiyǒu" not in micro_zh.tone_variants(_kw("没有", "méiyǒu"), count=10)
    # 给 gěi — других реальных тонов у слога нет; 一 / 不 — тон как произносится (К3), не меняется
    assert micro_zh.tone_variants(_kw("给", "gěi")) == []
    assert micro_zh.tone_variants(_kw("一", "yī")) == [] and micro_zh.tone_variants(_kw("不", "bù")) == []
    assert all(v.startswith("bú ") for v in micro_zh.tone_variants(_kw("不是", "bú shì"), count=10))
    # лёгкий тон не меняется; пиньинь не по иероглифам — вариантов нет
    assert all(v.endswith("ma") for v in micro_zh.tone_variants(_kw("妈妈", "māma"), count=10))
    assert micro_zh.tone_variants(_kw("你好", "nǐ")) == []
    # воспроизводимо по seed
    w = _kw("中国人", "Zhōngguórén")
    assert micro_zh.tone_variants(w, seed="a", salt="1") == micro_zh.tone_variants(w, seed="a", salt="1")


# ---------------------------------------------------------------- сборка частей


def _check_lesson(lesson: dict[str, Any]) -> None:
    """Общие проверки сборки частей урока китайского (фикстура и сид)."""
    words = lesson["key_words"]
    plan = micro.build_plan(lesson, seed="seed-x", retrieval=[{"t": "notice"}], has_scenario=True,
                            assessment=[{"t": "item", "src": "lesson", "item_id": c["item_id"]}
                                        for c in lesson["control_items"]], lang="zh")
    assert [(s["type"], s["part"]) for s in plan] == [
        ("retrieval", "words"), ("words", "words"), ("phrases", "phrases"), ("roleplay", "dialogue"),
        ("assessment", "dialogue"), ("summary", "dialogue")]
    w = plan[1]["units"]
    intros = [u for u in w if u["t"] == "word_intro"]
    assert sum(len(u["words"]) for u in intros) == len(words)
    items = [u for u in w if u["t"] == "practice" and u["kind"] in micro_zh.WORD_KINDS]
    assert [u["word"] for u in items] == list(range(len(words)))
    assert "en_choice" not in {u["kind"] for u in w if u["t"] == "practice"}  # hanzi_choice вместо en_choice
    # тоновый шаг в каждой группе, если для слов группы он строится
    for g, intro in enumerate(intros):
        kinds = {u["kind"] for u in items if u["group"] == g}
        if any(micro_zh.feasible("tone_choice", i, words) or micro_zh.feasible("pinyin_choice", i, words)
               for i in intro["words"]):
            assert kinds & micro_zh.TONAL, (lesson["lesson_id"], g, kinds)
    if lesson["level"] == "A0":  # «Пиньинь и тоны» — в основном тон и «на слух»
        kinds = [u["kind"] for u in items]
        assert sum(k in ("tone_choice", "listen_choice") for k in kinds) * 2 >= len(kinds)
    p = plan[2]["units"]
    assert p[0]["t"] == "tip" and [u["t"] for u in p[-2:]] == ["requeue", "part_done"]
    tip = micro.tip_payload(lesson, True, "zh")
    assert tip["lang"] == "zh" and all("pinyin" in e for e in tip["examples"])
    intro = micro.intro_payload(lesson, intros[0], "zh")
    assert intro["lang"] == "zh"
    for x in intro["words"]:
        assert x["pinyin"] and x["strokes"] and all(py.HANZI.match(c) for c in x["strokes"])
        assert py.HANZI.search(x["speech_text"]) and not re.search("[A-Za-z]", x["speech_text"])
    for stage in plan:
        for n, unit in enumerate(stage["units"]):
            if unit["t"] != "practice":
                continue
            for easy in (False, True):
                view, ref = micro.make_item(lesson, unit, seed="seed-x", salt=f"{stage['type']}{n}", locale="ru",
                                            easy=easy, lang="zh")
                _check_item(lesson, view, ref, easy)
    parts = {x["part"]: x["minutes"] for x in micro.parts_minutes(lesson, None, "zh")}
    assert set(parts) == {"words", "phrases", "dialogue"} and all(m >= 1 for m in parts.values())


def _check_item(lesson: dict[str, Any], view: dict[str, Any], ref: dict[str, Any], easy: bool) -> None:
    words, examples = lesson["key_words"], lesson["examples"]
    assert_no_keys(view)
    kind = view["item_type"]
    assert view["lang"] == "zh" and view["practice"] is True and view["easy"] is easy
    assert set(view) >= {"prompt_pinyin", "options_pinyin"}
    assert (view["auto_hint"] is not None) is easy, (kind, view)
    if easy:
        assert "начинается на" not in view["auto_hint"]["ru"] or kind == "meaning_choice"
    opts = view["options"]
    if view["options_pinyin"] is not None:
        assert len(view["options_pinyin"]) == len(opts)
    if kind in ("meaning_choice", "hanzi_choice", "listen_choice", "tone_choice", "pinyin_choice", "gap_fill"):
        assert 2 <= len(opts) <= (3 if easy else 4), (kind, opts)
        assert 0 <= ref["correct"] < len(opts)
        assert len({micro_zh._norm(o) for o in opts}) == len(opts)
    word = words[ref["word"]] if isinstance(ref.get("word"), int) and "example" not in ref else None
    if kind in PINYIN_OPTION_KINDS:
        assert word is not None and view["prompt_en"] == word["en"] and view["prompt_pinyin"] is None
        assert opts[ref["correct"]] == micro_zh.word_pinyin(word)
        assert all(py.parse(o) is not None for o in opts)
        assert len({py.key(o) for o in opts}) == len(opts)
        tonal = [o for o in opts if py.key(o) != py.key(opts[ref["correct"]])
                 and [s.base for s in py.syllables(py.parse(o) or [])]
                 == [s.base for s in py.syllables(py.parse(opts[ref["correct"]]) or [])]]
        for o in tonal:  # тоновый вариант: реальный слог, другой тон ровно одного слога, звучит иначе
            a = py.syllables(py.parse(o) or [])
            b = py.syllables(py.parse(opts[ref["correct"]]) or [])
            diff = [k for k in range(len(a)) if a[k].tone != b[k].tone]
            assert len(diff) == 1 and py.real(a[diff[0]].base, a[diff[0]].tone)
            assert py.surface([s.tone for s in a]) != py.surface([s.tone for s in b])
        if kind == "tone_choice":
            assert len(tonal) == len(opts) - 1 and view["speech_text"] == micro_zh.speech_text(word["en"])
        else:  # pinyin_choice: хотя бы один тоновый вариант, если он у слова есть (у 吗 — лёгкий тон, нет)
            assert (tonal or not micro_zh.tone_variants(word)) and view["speech_text"] is None
    if kind == "hanzi_choice":
        assert word is not None and opts[ref["correct"]] == micro_zh.head(word)
        assert view["prompt_pinyin"] == micro_zh.word_pinyin(word) and view["options_pinyin"] is None
        others = [w for w in words if micro_zh.head(w) in opts and w is not word]
        assert all(micro_zh._distinct_meaning(word, w) for w in others)  # один верный перевод
    if kind == "listen_choice":
        assert word is not None and opts[ref["correct"]] == micro_zh.head(word)
        assert view["speech_text"] and py.HANZI.search(view["speech_text"])
        sounds = [micro_zh._sound(w) for w in words if micro_zh.head(w) in opts]
        assert len(set(sounds)) == len(sounds)  # на слух различимы
    if kind == "meaning_choice":
        assert view["prompt_pinyin"] in (None, *(x.get("pinyin") for x in [*words, *examples]))
    if kind == "assemble":
        toks = ref["tokens"]
        assert 3 <= len(toks) <= 12 and not any(py.is_punct(t) for t in toks)
        assert sorted(opts) == sorted(toks) and (opts != toks or len(set(toks)) == 1)
        assert "".join(toks) == "".join(ch for ch in ref["text"] if not py.is_punct(ch) and not ch.isspace())
        assert ref["text"] in [e["en"] for e in examples] or any(e["en"].startswith(ref["text"]) for e in examples)
        assert micro._assembled(ref) == ref["text"] and " " not in micro._assembled(ref)
    if kind == "gap_fill":
        assert "___" in view["prompt_en"] and opts[ref["correct"]] == ref["answer"]
        ex = examples[ref["example"]]
        assert view["prompt_en"].replace("___", ref["answer"]) == ex["en"]
        assert ex["gloss"]["ru"] in view["instruction"]["ru"]  # перевод фразы — пропуск однозначен
        if view["prompt_pinyin"] is not None:
            assert "___" in view["prompt_pinyin"]
    if kind == "match_pairs":
        left_pinyin = view["pairs"]["left_pinyin"]
        assert left_pinyin is None or len(left_pinyin) == len(view["pairs"]["left"])


@pytest.mark.parametrize("lesson_id", sorted(FIXTURE_LESSONS))
def test_parts_assembled_for_zh_fixture(lesson_id: str) -> None:
    _check_lesson(FIXTURE_LESSONS[lesson_id])


@pytest.mark.skipif(not SEED_LESSONS, reason="сида китайского (services/catalog/migrations/seed/zh) ещё нет")
@pytest.mark.parametrize("lesson_id", sorted(SEED_LESSONS) or ["-"])
def test_parts_assembled_for_every_zh_seed_lesson(lesson_id: str) -> None:
    _check_lesson(SEED_LESSONS[lesson_id])


def test_zh_word_kinds_and_tokens_details() -> None:
    lesson = FIXTURE_LESSONS["zh-l-a1-01-meet"]
    plan = micro.words_units(lesson, "zh")
    kinds = {u["word"]: u["kind"] for u in plan if u["t"] == "practice" and u.get("word") is not None}
    # 吗 (лёгкий тон) — тоновый шаг не строится; 不 — тон как произносится; оба — не tone_choice
    assert kinds[6] != "tone_choice" and kinds[5] != "tone_choice"
    # пропуск — по границам токенов: «好» внутри «你好» не ключевое слово
    found = micro_zh.find_keyword({"en": "你好！", "tokens": ["你好", "！"]}, [_kw("好", "hǎo"), _kw("马", "mǎ")])
    assert found is None
    found = micro_zh.find_keyword({"en": "你好！", "tokens": ["你好", "！"]}, [_kw("好", "hǎo"), _kw("你好", "nǐ hǎo")])
    assert found == (1, 0, 2)
    # длинный пример — сборка по первому предложению (перевод — тоже первое предложение)
    long = lesson["examples"][2]
    src = micro_zh.assemble_source(long)
    assert src is not None and src["text"] == "我是王明，我是中国人。" and src["gloss"]["ru"] == "Я Ван Мин, я китаец."
    assert src["pinyin"] == "Wǒ shì Wáng Míng, wǒ shì Zhōngguórén."
    assert src["token_pinyin"] == ["wǒ", "shì", "Wáng Míng", "wǒ", "shì", "Zhōngguórén"]
    # пиньинь пропуска — слоги слова заменены «___», эризация 这儿 — один слог
    ex = FIXTURE_LESSONS["zh-l-a2-01-transport"]["examples"][3]
    assert micro_zh.gap_pinyin(ex, 0, 4) == ("___ zhàn lí zhèr hěn jìn.", "gōnggòng qìchē")
    assert micro_zh.gap_pinyin(ex, 6, 8)[1] == "zhèr"


def _zh_lesson(n_words: int, n_examples: int) -> dict[str, Any]:
    base = FIXTURE_LESSONS["zh-l-a1-01-meet"]
    return {**base, "key_words": base["key_words"][:n_words], "examples": base["examples"][:n_examples]}


def test_zh_minimums() -> None:
    # < 4 слов — пары по всем (3); 2 слова — без пар; нет примеров — подсказка и значение ключевых слов
    three = micro.words_units(_zh_lesson(3, 2), "zh")
    pairs = [u for u in three if u.get("kind") == "match_pairs"]
    assert len(pairs) == 1 and pairs[0]["words"] == [0, 1, 2]
    assert not [u for u in micro.words_units(_zh_lesson(2, 2), "zh") if u.get("kind") == "match_pairs"]
    phrases = micro.phrases_units(_zh_lesson(8, 0), "seed", "zh")
    assert [u["kind"] for u in phrases if u["t"] == "practice"] == ["meaning_choice"] * 3
    # одно слово: варианты из других слов не построить — тоновый шаг (варианты — тоны самого слова)
    one = micro.words_units(_zh_lesson(1, 0), "zh")
    assert [u["kind"] for u in one if u["t"] == "practice"] == ["tone_choice"]
    # пример без разбиения на токены — не сборка и не пропуск по токенам (только пропуск подстрокой не по токенам)
    lesson = _zh_lesson(8, 1)
    lesson["examples"] = [{**lesson["examples"][0], "tokens": None}]
    assert micro_zh.assemble_source(lesson["examples"][0]) is None
    # слово без пиньиня — тоновых шагов нет, задания без пиньиня
    bare = {**_zh_lesson(4, 2)}
    bare["key_words"] = [{**w, "pinyin": None} for w in bare["key_words"]]
    units = micro.words_units(bare, "zh")
    assert not {u["kind"] for u in units if u["t"] == "practice"} & micro_zh.TONAL
    for u in units:
        if u["t"] == "practice":
            view, _ = micro.make_item(bare, u, seed="s", salt="1", locale="ru", easy=False, lang="zh")
            assert view["lang"] == "zh"


def test_english_plan_unchanged_by_lang_default() -> None:
    from ls_testkit import all_lessons
    lesson = all_lessons()["l-01-greetings"]
    assert micro.words_units(lesson) == micro.words_units(lesson, "en")
    for u in micro.words_units(lesson):
        if u["t"] == "practice":
            view, _ = micro.make_item(lesson, u, seed="s", salt="1", locale="ru", easy=True)
            assert not {"lang", "prompt_pinyin", "options_pinyin"} & set(view)
    assert "lang" not in micro.intro_payload(lesson, micro.words_units(lesson)[0])
    assert "lang" not in micro.tip_payload(lesson, True)
    assert voices([{"speaker": "a"}, {"speaker": "b"}]) == {"a": "en-GB", "b": "en-US"}
    assert voices([{"speaker": "a"}, {"speaker": "b"}], "zh") == {"a": "zh-CN", "b": "zh-CN-m"}


def test_control_item_pinyin_follows_shuffle() -> None:
    item = FIXTURE_LESSONS["zh-l-a2-01-transport"]["control_items"][2]
    by_word = dict(zip(item["options"], item["options_pinyin"], strict=True))
    for seed in ("a", "b", "c", "d"):
        view = control_item_view(item, seed, "zh")
        assert view["lang"] == "zh" and view["prompt_pinyin"] == item["prompt_pinyin"]
        assert view["options_pinyin"] == [by_word[o] for o in view["options"]]
        assert "options_pinyin" not in control_item_view(item, seed)  # английский путь — без полей спринта 10


# ---------------------------------------------------------------- сквозной урок пары ru-zh


async def _zh_lesson_session(env: Env, user: uuid.UUID, lesson_id: str = "zh-l-a1-01-meet") -> dict[str, Any]:
    return await env.lesson(user, lesson_id, params=ZH)


async def test_zh_lesson_is_micro_with_pinyin_steps(zh_env: Env, user: uuid.UUID) -> None:
    env = zh_env
    # карточка: короткий урок даже при LESSON_FORMAT=classic (К20)
    r = await env.c.get("/internal/v1/lessons/zh-l-a1-01-meet/card", params=ZH, headers=env.h(user))
    assert r.status_code == 200, r.text
    card = r.json()
    assert card["format"] == "micro" and [p["part"] for p in card["parts"]] == ["words", "phrases", "dialogue"]
    r = await env.c.get("/internal/v1/lessons/parts", params={**ZH, "ids": "zh-l-a1-01-meet"}, headers=env.h(user))
    assert r.status_code == 200 and r.json()["items"][0]["parts"], r.text
    # урок китайского — только по паре ru-zh
    await env.lesson(user, "zh-l-a1-01-meet", expect=404)
    s = await _zh_lesson_session(env, user)
    assert s["format"] == "micro" and s["lang"] == "zh"
    sid = s["session_id"]
    # одна ошибка — серия «освоено» (5 верных подряд) не пропускает задания первой группы
    shown = await play(env, user, sid, "zh-l-a1-01-meet", wrong_items={"mc-kw-1"})
    intro = next(x for x in shown if x["type"] == "word_intro")
    assert intro["lang"] == "zh" and all(w["pinyin"] and w["strokes"] for w in intro["words"])
    items = [x for x in shown if x["type"] == "item" and x["item"]["practice"]]
    kinds = {x["item"]["item_type"] for x in items}
    assert {"tone_choice", "pinyin_choice", "hanzi_choice", "listen_choice", "meaning_choice", "match_pairs",
            "assemble", "gap_fill"} <= kinds, kinds
    assert all(x["item"]["lang"] == "zh" for x in items)
    tone = next(x["item"] for x in items if x["item"]["item_type"] == "tone_choice")
    assert tone["speech_text"] and py.HANZI.search(tone["speech_text"]) and tone["prompt_pinyin"] is None
    tip = next(x for x in shown if x["type"] == "tip")
    assert tip["lang"] == "zh" and tip["examples"][0]["pinyin"]
    rp = next(x for x in shown if x["type"] == "roleplay")
    assert rp["lang"] == "zh" and rp["line_pinyin"] == "Nǐ hǎo! Wǒ shì Lǐ Nà. Nǐ shì xuésheng ma?"
    assert rp["character"]["voice"] == "zh-CN" and all(c["text_pinyin"] for c in rp["choices"])
    rp2 = next(x for x in shown if x["type"] == "roleplay" and x["node_id"] == "country")
    assert rp2["character"]["voice"] == "zh-CN-m"
    assert [h.get("text_pinyin") for h in rp2["history"]][:1] == ["Nǐ hǎo! Wǒ shì Lǐ Nà. Nǐ shì xuésheng ma?"]
    checks = [x for x in shown if x["type"] == "item" and x["stage"] == "assessment"]
    assert checks and all(x["item"]["lang"] == "zh" and x["item"]["prompt_pinyin"] for x in checks)
    order = next(x["item"] for x in checks if x["item"]["item_type"] == "order_words")
    assert order["options_pinyin"] and len(order["options_pinyin"]) == len(order["options"])
    env.now += timedelta(seconds=30)
    summary = await env.finish(user, sid)
    req = env.assessment.requests[-1]
    assert req["target_language"] == "zh" and req["pair_id"] == "ru-zh"
    assert {p["type"] for p in req["practice"]} >= {"tone_choice", "pinyin_choice", "hanzi_choice"}
    assert summary["key_words"][0]["pinyin"] == "wǒ"
    # английский урок в той же среде — классический (LESSON_FORMAT), без полей спринта 10
    en = await env.lesson(uuid.uuid4(), "l-01-greetings")
    assert en["format"] == "classic" and "lang" not in en


async def test_zh_answer_feedback_and_assemble_without_spaces(zh_env: Env, user: uuid.UUID) -> None:
    env = zh_env
    s = await _zh_lesson_session(env, user, "zh-l-a0-01-greetings")
    sid = s["session_id"]
    lesson = env.catalog.payload("lesson", "zh-l-a0-01-greetings")
    step = await env.current(user, sid)
    seen_wrong: dict[str, Any] = {}
    while step["type"] != "done":
        env.now += timedelta(seconds=20)
        if step["type"] == "item" and step["item"]["practice"] and step["item"]["item_type"] in (
                "assemble", "gap_fill") and step["item"]["item_type"] not in seen_wrong:
            res = await env.answer(user, sid, step, spoil(env, step, lesson))
            assert res["feedback"]["correct"] is False
            seen_wrong[step["item"]["item_type"]] = res["feedback"]["correct_answer"]
        else:
            res = await env.answer(user, sid, step, body(env, step, lesson))
        step = res["next"]
        if step["type"] == "roleplay":
            break
    assert seen_wrong["assemble"] == "你好！我是王明。"  # верная фраза — предложение контента, без пробелов
    assert seen_wrong["gap_fill"] in ("谢谢", "对不起")


async def test_zh_easy_mode_hints_with_pinyin(zh_env: Env, user: uuid.UUID) -> None:
    """AT-119: 2 ошибки подряд — лёгкий режим: 3 варианта, подсказка — пиньинь или первый слог (не «начинается на»
    для иероглифов); подсказка ученика у тонового шага не раскрывает тон."""
    env = zh_env
    s = await _zh_lesson_session(env, user)
    sid = s["session_id"]
    lesson = env.catalog.payload("lesson", "zh-l-a1-01-meet")
    step = await env.current(user, sid)
    wrong = 0
    easy_items: list[dict[str, Any]] = []
    hinted_tone = False
    while step["stage"] in ("retrieval", "words", "phrases") and step["type"] != "done":
        env.now += timedelta(seconds=20)
        if step["type"] == "item":
            item = step["item"]
            if item["item_type"] == "tone_choice" and not hinted_tone:
                r = await env.c.post(f"/internal/v1/sessions/{sid}/steps/{step['step_id']}/hint", headers=env.h(user))
                assert r.status_code == 200, r.text
                hint = r.json()["hint"]["ru"]
                assert micro_zh.word_pinyin(next(w for w in lesson["key_words"] if w["en"] == item["prompt_en"])) \
                    not in hint
                hinted_tone = True
            if item["easy"]:
                easy_items.append(item)
            if wrong < 2 and not item["easy"] and item["item_type"] != "match_pairs":
                res = await env.answer(user, sid, step, spoil(env, step, lesson))
                wrong += 1
            else:
                res = await env.answer(user, sid, step, solve(env, step, lesson))
        else:
            res = await env.answer(user, sid, step, {})
        step = res["next"]
    assert easy_items, "лёгкий режим не включился"
    for item in easy_items:
        hint = item["auto_hint"]["ru"]
        if item["item_type"] in HANZI_ANSWER_KINDS - {"listen_choice"}:
            assert "начинается на" not in hint and re.search("[a-zāáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜ]", hint), hint
        if item["item_type"] in ("meaning_choice", "hanzi_choice", "listen_choice", "pinyin_choice", "tone_choice"):
            assert len(item["options"]) <= 3


async def test_zh_roleplay_ai_context_and_chinese_fallback(zh_env: Env, user: uuid.UUID) -> None:
    env = zh_env
    s = await env.start(user, "scenarios/zh-sc-a1-01-meet", params=ZH)
    assert s["lang"] == "zh"
    sid = s["session_id"]
    step = await env.current(user, sid)
    assert step["type"] == "roleplay" and step["free_text_allowed"] is True and step["line_pinyin"]
    res = await env.answer(user, sid, step, {"text": "是，我是学生。"})
    req = [r for r in env.ai.requests if r["agent"] == "conversation_partner"][-1]
    ctx = req["context"]
    assert ctx["target_language"] == "zh" and ctx["node"]["line_pinyin"]
    assert all(len(t["examples_pinyin"]) == len(t["examples_en"]) for t in ctx["node"]["transitions"])
    assert res["next"]["node_id"] == "country" and res["reply"]["text_pinyin"] is None  # ответ ИИ — без пиньиня
    # ИИ недоступен — «Давайте выберем ответ» по-китайски, с пиньинем
    env.ai.mode["conversation_partner"] = "unavailable"
    step = res["next"]
    res = await env.answer(user, sid, step, {"text": "不是。"})
    assert res["reply"]["text_en"] == micro_zh.LETS_CHOOSE
    assert res["reply"]["text_pinyin"] == micro_zh.LETS_CHOOSE_PINYIN
    assert res["next"]["free_text_allowed"] is False
    # английский сценарий — контекст без target_language (тело прежнее)
    other = uuid.uuid4()
    s2 = await env.start(other, "scenarios/sc-meet-greetings")
    step = await env.current(other, s2["session_id"])
    await env.answer(other, s2["session_id"], step, {"text": "Hi, Mia! I'm Aziz."})
    en_req = [r for r in env.ai.requests if r["agent"] == "conversation_partner"][-1]
    assert "target_language" not in en_req["context"] and "line_pinyin" not in en_req["context"]["node"]
    assert "lang" not in s2


async def test_scenario_of_other_pair_does_not_start(zh_env: Env, user: uuid.UUID) -> None:
    """Ревью бэкенда спринта 10 🟡3: «Разыграть» — только сценарий своей пары. Английский ученик со сценарием zh-sc-*
    (и наоборот) — 409 SCENARIO_PAIR_MISMATCH, сессии нет и ИИ не зовётся; своя пара — как раньше."""
    env = zh_env
    calls = len(env.ai.requests)
    out = await env.start(user, "scenarios/zh-sc-a1-01-meet", expect=409)  # пара по умолчанию — ru-en
    assert out["code"] == "SCENARIO_PAIR_MISMATCH"
    assert out["details"] == {"scenario_pair_id": "ru-zh", "pair_id": "ru-en"}
    out = await env.start(user, "scenarios/sc-meet-greetings", params=ZH, expect=409)  # pair_id null → ru-en
    assert out["details"] == {"scenario_pair_id": "ru-en", "pair_id": "ru-zh"}
    assert len(env.ai.requests) == calls
    r = await env.c.get("/internal/v1/sessions/active", headers=env.h(user))
    assert r.status_code == 200 and r.json() == {"session": None}, r.text
    s = await env.start(user, "scenarios/zh-sc-a1-01-meet", params=ZH)
    assert s["lang"] == "zh"
    other = uuid.uuid4()
    s2 = await env.start(other, "scenarios/sc-meet-greetings")
    assert "lang" not in s2
    # урок вдвоём (английская пара) с китайским сценарием — тоже 409, комнаты нет
    a, b = uuid.uuid4(), uuid.uuid4()
    env.friends(a, b)
    out = await env.invite(a, b, scenario="zh-sc-a1-01-meet", expect=409)
    assert out["code"] == "SCENARIO_PAIR_MISMATCH" and out["details"]["scenario_pair_id"] == "ru-zh"


async def test_too_hard_reports_session_pair(zh_env: Env, user: uuid.UUID) -> None:
    """Ревью бэкенда спринта 10 🟢6: «Слишком сложно» — пара сессии в ответе (telegram-bff понижает уровень пары урока,
    а не активной пары); английский ответ — без поля (ru-en по умолчанию)."""
    env = zh_env
    s = await _zh_lesson_session(env, user)
    r = await env.c.post(f"/internal/v1/sessions/{s['session_id']}/too-hard", json={}, headers=env.h(user))
    assert r.status_code == 200 and r.json()["pair_id"] == "ru-zh", r.text
    other = uuid.uuid4()
    en = await env.lesson(other)
    r = await env.c.post(f"/internal/v1/sessions/{en['session_id']}/too-hard", json={}, headers=env.h(other))
    assert r.status_code == 200 and "pair_id" not in r.json()


async def test_zh_simpler_with_pinyin(zh_env: Env, user: uuid.UUID) -> None:
    env = zh_env
    s = await _zh_lesson_session(env, user)
    sid = s["session_id"]
    await play(env, user, sid, "zh-l-a1-01-meet", until="tip")
    r = await env.c.post(f"/internal/v1/sessions/{sid}/simpler", headers=env.h(user))
    assert r.status_code == 200, r.text
    coach = [x for x in env.ai.requests if x["agent"] == "teaching_coach"][-1]["context"]
    assert coach["target_language"] == "zh" and len(coach["lesson"]["key_words_pinyin"]) == 8
    assert r.json()["example_pinyin"] is None  # пример ИИ — иероглифы без пиньиня
    env.ai.mode["teaching_coach"] = "unavailable"
    r = await env.c.post(f"/internal/v1/sessions/{sid}/simpler", headers=env.h(user))
    lesson = env.catalog.payload("lesson", "zh-l-a1-01-meet")
    assert r.json()["source"] == "lesson" and r.json()["example_pinyin"] in [e["pinyin"] for e in lesson["examples"]]


# ---------------------------------------------------------------- проверка уровня по паре


async def _check_status(env: Env, user: uuid.UUID, band: str) -> dict[str, Any]:
    r = await env.c.get("/internal/v1/level-checks/status", params={"band": band, **ZH, "audience": "adults"},
                        headers=env.h(user, issuer="learning-plan"))
    assert r.status_code == 200, r.text
    return dict(r.json())


async def test_zh_level_check_by_pair_bands(zh_env: Env, user: uuid.UUID) -> None:
    """AT-123: задания — из курса пары (zh-core); последняя полоса пары (здесь A2 — выше уроков нет) не проверяется;
    итог: порядок слов без пробелов, пиньинь задания."""
    env = zh_env
    assert (await _check_status(env, user, "A1"))["available"] is True
    top = await _check_status(env, user, "A2")
    assert top["available"] is False and top["reason"] == "not_available"
    r = await env.c.post("/internal/v1/level-checks", json={"band": "A2"}, params=ZH,
                         headers={**env.h(user), "Idempotency-Key": "lc-zh-a2"})
    assert r.status_code == 409 and r.json()["code"] == "LEVEL_CHECK_NOT_AVAILABLE"
    r = await env.c.post("/internal/v1/level-checks", json={"band": "A1"}, params=ZH,
                         headers={**env.h(user), "Idempotency-Key": "lc-zh-a1"})
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["lang"] == "zh" and s["level_band"] == "A1"
    sid = s["session_id"]
    step = await env.current(user, sid)
    items = []
    while step["type"] != "done":
        items.append(step["item"])
        assert step["item"]["lang"] == "zh" and step["item"]["item_id"].startswith("zh-l-a1-")
        env.now += timedelta(seconds=30)
        b = spoil(env, step, None) if step["item"]["item_type"] == "order_words" else solve(env, step, None)
        step = (await env.answer(user, sid, step, b))["next"]
    assert len(items) == 10
    result = await env.finish(user, sid)
    wrong = [m for m in result["mistakes"]]
    assert wrong and all(" " not in m["correct_answer"] and " " not in (m["your_answer"] or "") for m in wrong)
    assert all(m["prompt_pinyin"] for m in wrong)
    # английская проверка в той же среде — без полей спринта 10 и с прежними правилами (A2 доступна)
    other = uuid.uuid4()
    r = await env.c.get("/internal/v1/level-checks/status", params={"band": "A2", "audience": "adults"},
                        headers=env.h(other, issuer="learning-plan"))
    assert r.json()["available"] is True
