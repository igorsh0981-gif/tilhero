"""Спринт 10, поток B: китайский в catalog (INTERNAL_API спринта 10 §1).

- Модель §1.2: поля спринта 10 необязательны и в тело не пишутся, когда пусты — тела английского сида и их хеши не
  меняются; Voice, Hans, CourseLevelLabels — как в content.ts.
- Правила текста zh (domain/text.py) и пиньиня (domain/pinyin.py, К3): формат, цифры тонов, слоги и эризация,
  сверка с pypinyin.
- Проверки §1.3 по каждому коду на образце `tests/fixtures/zh_sample` (он сам — без ошибок и предупреждений);
  английские проверки не меняются (английский урок без пиньиня — без ошибок).
- Сид 0008 на образце: публикация курса и пары ru-zh, частичный сид, откат; снимок с подписями уровней, сценарии по
  паре, словарь курса ru-zh с пиньинем и поиском подстрокой, сухая проверка с предупреждением, язык Hans и аудитории
  пары в админке.
"""

from __future__ import annotations

import asyncio
import copy
import json
import re
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any, get_args

import pytest
import ts_contract as ts
from alembic import command
from alembic.config import Config
from catalog_kit import (
    CONTENT_MANAGER,
    LANG,
    READER,
    REAL_SEED_DIR,
    ZH_SAMPLE_DIR,
    make_zh_seed_dir,
)
from conftest import SERVICE_DIR, _env

import tilhero_catalog.content as content
from tilhero_catalog.content import KEY_FIELDS
from tilhero_catalog.domain import pinyin as P
from tilhero_catalog.domain.common import SEED_ACTOR_ID
from tilhero_catalog.domain.seed import (
    check_seed,
    load_readings,
    load_seed_dir,
    load_word_sets,
    load_zh_seed,
    zh_entries,
)
from tilhero_catalog.domain.text import contains, form_key, forms_of, normalize_form, word_count
from tilhero_catalog.domain.validation import RefContext, check, normalized, parse_schema
from tilhero_common.testing import assert_event_conforms

TODAY = date(2026, 12, 4)
SPRINT10_FIELDS = {"pinyin", "example_pinyin", "example_tokens", "tokens", "prompt_pinyin", "options_pinyin",
                   "line_pinyin", "examples_pinyin", "pair_id", "level_labels", "audiences"}


def sample() -> list[tuple[str, dict[str, Any]]]:
    return load_seed_dir(ZH_SAMPLE_DIR) + load_word_sets(ZH_SAMPLE_DIR)


def sample_of(kind: str, key: str) -> dict[str, Any]:
    return copy.deepcopy(next(p for k, p in sample() if k == kind and p[KEY_FIELDS[kind]] == key))


def view() -> dict[tuple[str, str], dict[str, Any]]:
    return {(k, p[KEY_FIELDS[k]]): p for k, p in load_seed_dir(REAL_SEED_DIR) + sample()}


def ctx() -> RefContext:
    v = view()
    return RefContext(mode="submit", today=TODAY, existing=v, published=v, pairs={"ru-en", "ru-zh"},
                      pair_targets={"ru-en": "en", "ru-zh": "zh"})


def found(kind: str, payload: dict[str, Any]) -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
    errors, warnings = check(kind, payload, ctx())
    return {(i.path, i.code) for i in errors}, {(i.path, i.code) for i in warnings}


# ---------------------------------------------------------------- модель §1.2


def _keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in _keys(v)}
    return set()


def test_english_seed_bodies_unchanged_by_sprint10_fields() -> None:
    """R3: тело английского сида после схемы — то же самое (новых ключей нет, хеш публикации не меняется)."""
    entries = (load_seed_dir(REAL_SEED_DIR) + load_readings(REAL_SEED_DIR) + load_seed_dir(REAL_SEED_DIR / "a0")
               + load_word_sets(REAL_SEED_DIR))
    assert len(entries) > 100
    for kind, raw in entries:
        model, issues = parse_schema(kind, raw)
        assert model is not None, issues
        body = normalized(model)
        assert body == raw, (kind, raw[KEY_FIELDS[kind]])
        new_keys = _keys(body) & SPRINT10_FIELDS
        assert new_keys == ({"pair_id"} if kind == "course" else set()), (kind, new_keys)


def test_sprint10_types_match_content_ts() -> None:
    aliases = ts.type_aliases("content.ts")
    # спринт 11 (контракт content.ts «Спринт 11»): + голоса узбекского uz-UZ, uz-UZ-m
    assert set(get_args(content.Voice)) == aliases["Voice"] == {"en-GB", "en-US", "zh-CN", "zh-CN-m", "uz-UZ",
                                                                "uz-UZ-m"}
    assert ts.literals(ts.fields("content.ts", "Language")["script"]) == {"Latn", "Cyrl", "Hans"}
    # чтение — только английский (без изменений)
    assert ts.literals(ts.fields("content.ts", "ReadingPayload")["voice"]) == {"en-GB", "en-US"}
    for iface, names in {"KeyWord": {"pinyin", "example_pinyin", "example_tokens"}, "Example": {"pinyin", "tokens"},
                         "ControlItem": {"prompt_pinyin", "options_pinyin"}, "ScenarioNode": {"line_pinyin"},
                         "ScenarioTransition": {"examples_pinyin"}, "ScenarioPayload": {"pair_id"},
                         "WordSetWord": {"pinyin", "example_pinyin", "example_tokens"}, "GlossaryEntry": {"pinyin"},
                         "CoursePayload": {"level_labels"}, "LanguagePair": {"audiences"}}.items():
        model = getattr(content, iface)
        for name in names:
            f = model.model_fields[name]
            assert not f.is_required() and f.default is None, (iface, name)
    labels = content.CourseLevelLabels.model_validate({"A1": {"ru": "HSK 1", "uz": "HSK 1"}})
    assert labels.model_dump(mode="json") == {"A1": {"ru": "HSK 1", "uz": "HSK 1"}}


# ---------------------------------------------------------------- текст и пиньинь


def test_text_rules_for_chinese() -> None:
    assert form_key("我叫……", "zh") == "我叫" and form_key("你好，王明！", "zh") == "你好王明"
    assert normalize_form("你好！", "zh") == "你好" and normalize_form("再 见。", "zh") == "再见"
    assert forms_of("再见！ / 拜拜！", "zh") == ["再见", "拜拜"]
    assert contains("我是学生。", "学生", "zh") and contains("我是学生。", "是学", "zh")
    assert not contains("我是学生。", "老师", "zh") and not contains("我是学生。", "……", "zh")
    assert word_count("你好，王明！", "zh") == 4
    # английский — как раньше: по границам слов
    assert contains("Nice to meet you, Tom.", "meet you") and not contains("Nice to meet you.", "eet")
    assert form_key("Excuse me, where…") == "excuse me where" and word_count("A well-known cafe.") == 3


@pytest.mark.parametrize(("text", "value", "problem"), [
    ("你好", "ni3 hao3", "цифрами"),
    ("你好", "nǐ hǎo #", "Недопустимые символы"),
    ("好", "haǒ", "не на той гласной"),
    ("西安", "xīān", "больше одного знака"),
    ("你好", "nǐ hxyz", "не разбирается"),
    ("……", "…", "нет слогов"),
])
def test_pinyin_format(text: str, value: str, problem: str) -> None:
    msg = P.problem(value)
    assert msg is not None and problem in msg


def test_pinyin_syllables_erhua_and_suspects() -> None:
    for text, value in [("你好！", "nǐ hǎo!"), ("一点儿", "yìdiǎnr"), ("哪儿", "nǎr"), ("谢谢你！", "xièxie nǐ!"),
                        ("对不起", "duìbuqǐ"), ("一个", "yí gè"), ("不是", "bú shì"), ("西安", "Xī'ān"),
                        ("中国人", "Zhōngguórén"), ("我___学生。", "wǒ ___ xuésheng."), ("我叫……", "wǒ jiào …"),
                        ("女", "nǚ"), ("绿", "lǜ"), ("3点", "sān diǎn")]:
        assert P.problem(value) is None and P.count_problem(text, value) is None, (text, value)
        assert P.suspects(text, value) == [], (text, value)
    assert [(s.base, s.tone, s.erhua) for s in P.parse("yìdiǎnr")] == [("yi", 4, False), ("dian", 3, True)]
    assert "иероглифов 2" in (P.count_problem("你好", "nǐ") or "")
    assert P.count_problem("一点", "yìdiǎnr") is not None  # «r» без 儿
    assert P.suspects("你好", "nǐ hāo") == ["好 — hāo (словарь: hào, hǎo)"]
    assert P.suspects("你好", "ni hǎo") and "без знака тона" in P.suspects("你好", "ni hǎo")[0]
    assert P.suspects("你好", "nǐ hǎu") == [] and P.problem("nǐ hǎu") is not None  # hau — не слог


# ---------------------------------------------------------------- образец и проверки §1.3


def test_sample_fixture_is_valid_and_complete() -> None:
    """Образец — эталон формата: проходит проверку как опубликованный вместе с сидом методистов, без предупреждений;
    состав — курс, модуль, 3 урока, сценарий, набор слов."""
    warnings: list[str] = []
    entries = sample()
    checked = check_seed(entries, published={(k, p[KEY_FIELDS[k]]): p for k, p in load_seed_dir(REAL_SEED_DIR)},
                         pairs={"ru-en", "ru-zh"}, blobs=set(), today=TODAY, external_sources=False,
                         warnings=warnings)
    assert Counter(k for k, _ in checked) == {"course": 1, "skill": 4, "module": 1, "lesson": 3, "scenario": 1,
                                              "word_set": 1}
    assert warnings == []
    course = sample_of("course", "zh-core")
    assert course["pair_id"] == "ru-zh" and course["level_labels"]["A1"] == {"ru": "HSK 1", "uz": "HSK 1"}
    for les in (p for k, p in entries if k == "lesson"):
        assert les["scenario_id"] == "zh-sc-a1-01-club" and les["audience"] == ["teens", "adults"]
        assert {i["type"] for i in les["control_items"]} <= {"single_choice", "translate_choice", "order_words"}
        assert all(kw["pinyin"] and kw["example_tokens"] for kw in les["key_words"])
    sc = sample_of("scenario", "zh-sc-a1-01-club")
    assert sc["pair_id"] == "ru-zh" and {c["voice"] for c in sc["characters"]} == {"zh-CN", "zh-CN-m"}


LESSON = "zh-l-a1-01-nihao"


def _lesson(change: Any) -> dict[str, Any]:
    p = sample_of("lesson", LESSON)
    change(p)
    return p


def _set(*path: Any, value: Any) -> Any:
    def apply(p: dict[str, Any]) -> None:
        target = p
        for part in path[:-1]:
            target = target[part]
        if value is _DEL:
            del target[path[-1]]
        else:
            target[path[-1]] = value
    return apply


_DEL = object()


@pytest.mark.parametrize(("change", "path", "code"), [
    (_set("key_words", 0, "en", value="ni"), "payload.key_words[0].en", "HANZI_SCRIPT"),
    (_set("examples", 0, "en", value="你好 Anna！"), "payload.examples[0].en", "HANZI_SCRIPT"),
    (_set("control_items", 0, "options", 1, value="Привет"), "payload.control_items[0].options[1]", "HANZI_SCRIPT"),
    (_set("key_words", 0, "pinyin", value=_DEL), "payload.key_words[0].pinyin", "PINYIN_MISSING"),
    (_set("key_words", 1, "example_pinyin", value=" "), "payload.key_words[1].example_pinyin", "PINYIN_MISSING"),
    (_set("examples", 1, "pinyin", value=_DEL), "payload.examples[1].pinyin", "PINYIN_MISSING"),
    (_set("control_items", 0, "prompt_pinyin", value=_DEL), "payload.control_items[0].prompt_pinyin",
     "PINYIN_MISSING"),
    (_set("control_items", 1, "options_pinyin", value=["xièxie"]), "payload.control_items[1].options_pinyin",
     "PINYIN_MISSING"),
    (_set("key_words", 0, "pinyin", value="ni3"), "payload.key_words[0].pinyin", "PINYIN_FORMAT"),
    (_set("examples", 0, "pinyin", value="nǐ hǎo! 你"), "payload.examples[0].pinyin", "PINYIN_FORMAT"),
    (_set("key_words", 2, "pinyin", value="nǐ"), "payload.key_words[2].pinyin", "PINYIN_MISMATCH"),
    (_set("control_items", 0, "options_pinyin", 0, value="lǎoshī"), "payload.control_items[0].options_pinyin[0]",
     "PINYIN_MISMATCH"),
    (_set("examples", 0, "tokens", value=_DEL), "payload.examples[0].tokens", "TOKENS_MISSING"),
    (_set("key_words", 0, "example_tokens", value=[]), "payload.key_words[0].example_tokens", "TOKENS_MISSING"),
    (_set("examples", 1, "tokens", value=["老师", "您好", "！"]), "payload.examples[1].tokens", "TOKENS_MISMATCH"),
    (_set("examples", 1, "tokens", value=["老师", "，", "您 好", "！"]), "payload.examples[1].tokens",
     "TOKENS_MISMATCH"),
    (_set("key_words", 4, "example_en", value="您好！"), "payload.key_words[4].example_en", "EXAMPLE_NO_WORD"),
    (_set("control_items", 0, "type", value="gap_fill"), "payload.control_items[0].type", "ITEM_TYPE_NOT_ALLOWED"),
    (_set("scenario_id", value="sc-meet-greetings"), "payload.scenario_id", "REF_MISMATCH"),
])
def test_lesson_zh_issue_codes(change: Any, path: str, code: str) -> None:
    errors, _ = found("lesson", _lesson(change))
    assert (path, code) in errors, errors


def test_pinyin_suspect_is_warning_only() -> None:
    errors, warnings = found("lesson", _lesson(_set("key_words", 1, "pinyin", value="hāo")))
    assert errors == set() and warnings == {("payload.key_words[1].pinyin", "PINYIN_SUSPECT")}


def test_english_lesson_rules_unchanged() -> None:
    """Английский урок без пиньиня и разбиения — без ошибок; zh-проверки к нему не применяются."""
    v = view()
    en = copy.deepcopy(v[("lesson", "l-01-greetings")])
    errors, warnings = check("lesson", en, ctx())
    assert errors == [] and warnings == []
    en["control_items"][0]["type"] = "gap_fill"
    en["control_items"][0]["answer"] = ["Hi"]
    en["control_items"][0]["options"] = []
    assert check("lesson", en, ctx())[0] == []
    # английский урок со сценарием китайского — сценарий другой пары
    en["scenario_id"] = "zh-sc-a1-01-club"
    assert ("payload.scenario_id", "REF_MISMATCH") in {(i.path, i.code) for i in check("lesson", en, ctx())[0]}


WORD_SET = "zh-ws-hsk1-pronouns"


@pytest.mark.parametrize(("change", "path", "code"), [
    (lambda p: p["words"][0].update(en="wo"), "payload.words[0].en", "HANZI_SCRIPT"),
    (lambda p: p["words"][0].pop("pinyin"), "payload.words[0].pinyin", "PINYIN_MISSING"),
    (lambda p: p["words"][0].update(example_pinyin="wo3 jiao4"), "payload.words[0].example_pinyin", "PINYIN_FORMAT"),
    (lambda p: p["words"][5].update(pinyin="wǒ"), "payload.words[5].pinyin", "PINYIN_MISMATCH"),
    (lambda p: p["words"][0].pop("example_tokens"), "payload.words[0].example_tokens", "TOKENS_MISSING"),
    (lambda p: p["words"][0].update(example_tokens=["我叫", "王明"]), "payload.words[0].example_tokens",
     "TOKENS_MISMATCH"),
    (lambda p: p["words"][3].update(example_en="她是老师。", example_tokens=["她", "是", "老师", "。"]),
     "payload.words[3].example_en", "EXAMPLE_NO_WORD"),
    (lambda p: p["words"][0].update(forms=["我们"]), "payload.words[0].forms", "FORMS_INVALID"),
    (lambda p: p.update(icon="irregular"), "payload.icon", "CATEGORY_MISMATCH"),
    (lambda p: p["words"][1].update(en="我", word_id="wo-2"), "payload.words[1].en", "WORD_DUPLICATE"),
])
def test_word_set_zh_issue_codes(change: Any, path: str, code: str) -> None:
    p = sample_of("word_set", WORD_SET)
    change(p)
    errors, _ = found("word_set", p)
    assert (path, code) in errors, errors


SCENARIO = "zh-sc-a1-01-club"


@pytest.mark.parametrize(("change", "path", "code"), [
    (lambda p: p["nodes"]["start"].update(line_en="Hello!"), "payload.nodes.start.line_en", "HANZI_SCRIPT"),
    (lambda p: p["nodes"]["start"].pop("line_pinyin"), "payload.nodes.start.line_pinyin", "PINYIN_MISSING"),
    (lambda p: p["nodes"]["country"]["transitions"][0].update(examples_pinyin=["wǒ shì Éluósīrén."]),
     "payload.nodes.country.transitions[0].examples_pinyin", "PINYIN_MISSING"),
    (lambda p: p["nodes"]["country"]["transitions"][1].update(examples_pinyin=["wǒ bú shì."]),
     "payload.nodes.country.transitions[1].examples_pinyin[0]", "PINYIN_MISMATCH"),
    (lambda p: p["nodes"]["country"]["transitions"][1].update(examples_en=["I am not Chinese."]),
     "payload.nodes.country.transitions[1].examples_en[0]", "HANZI_SCRIPT"),
    (lambda p: p["characters"][0].update(voice="en-GB"), "payload.characters[0].voice", "VOICE_MISMATCH"),
    (lambda p: p.update(pair_id="ru-xx"), "payload.pair_id", "UNKNOWN_REF"),
])
def test_scenario_zh_issue_codes(change: Any, path: str, code: str) -> None:
    p = sample_of("scenario", SCENARIO)
    change(p)
    errors, _ = found("scenario", p)
    assert (path, code) in errors, errors


def test_english_scenario_voice_must_be_english() -> None:
    p = copy.deepcopy(view()[("scenario", "sc-meet-greetings")])
    assert "pair_id" not in p and check("scenario", p, ctx())[0] == []
    p["characters"][0]["voice"] = "zh-CN"
    assert ("payload.characters[0].voice", "VOICE_MISMATCH") in {(i.path, i.code)
                                                               for i in check("scenario", p, ctx())[0]}


def test_course_level_labels_within_range() -> None:
    p = sample_of("course", "zh-core")
    p["level_labels"]["B2"] = {"ru": "HSK 4", "uz": "HSK 4"}
    errors, _ = found("course", p)
    assert ("payload.level_labels.B2", "LEVEL_RANGE") in errors
    p["level_labels"]["A1"] = {"ru": "", "uz": "HSK 1"}
    assert ("payload.level_labels.A1.ru", "LOCALE_MISSING") in found("course", p)[0]


# ---------------------------------------------------------------- 0008: что публикуется из частичного сида


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_zh_entries_partial_seed(tmp_path: Path) -> None:
    course = sample_of("course", "zh-core")
    assert zh_entries(load_zh_seed(tmp_path)) == []  # нет каталога zh
    _write(tmp_path / "zh" / "a2" / "modules.json", [sample_of("module", "zh-m1-meet")])
    seed = load_zh_seed(tmp_path)
    assert seed.course is None and seed.streams == ["a2"] and zh_entries(seed) == []  # нет course.json
    _write(tmp_path / "zh" / "course.json", {**course, "module_ids": ["zh-m0-pinyin", "zh-m1-meet", "zh-m2-day"]})
    entries = zh_entries(load_zh_seed(tmp_path))
    published = next(p for k, p in entries if k == "course")
    assert published["module_ids"] == ["zh-m1-meet"] and published["level_labels"] == course["level_labels"]
    _write(tmp_path / "zh" / "course.json", {**course, "module_ids": ["zh-m0-pinyin"]})
    assert zh_entries(load_zh_seed(tmp_path)) == []  # ни одного модуля курса в сиде


# ---------------------------------------------------------------- на живой БД: миграция 0008 на образце


@pytest.fixture
async def zh_env(tmp_path: Path):
    async for e in _env(seed_dir=str(make_zh_seed_dir(tmp_path / "seed"))):
        yield e


async def test_migration_publishes_course_and_pair(zh_env) -> None:
    env = zh_env
    rows = await env.sql("SELECT kind, key, version, status, author_id, review_note FROM content_versions "
                         "WHERE review_note LIKE 'Сид спринта 10%'")
    assert Counter(r["kind"] for r in rows) == {"course": 1, "skill": 4, "module": 1, "lesson": 3, "scenario": 1,
                                                "word_set": 1}
    assert all(r["status"] == "published" and r["author_id"] == SEED_ACTOR_ID and r["version"] == 1 for r in rows)
    runs = await env.sql("SELECT ok FROM scenario_test_runs WHERE key = $1", SCENARIO)
    assert [r["ok"] for r in runs] == [True]
    pairs = (await env.c.get("/internal/v1/pairs", headers=env.svc("memory"))).json()["items"]
    zh = next(p for p in pairs if p["pair_id"] == "ru-zh")
    assert (zh["status"], zh["course_id"], zh["audiences"], zh["target"]) == (
        "published", "zh-core", ["teens", "adults"], "zh")
    langs = (await env.c.get("/admin/v1/languages", headers=env.h(READER))).json()["items"]
    assert next(i for i in langs if i["code"] == "zh") == {
        "code": "zh", "name": {"ru": "Китайский", "uz": "Xitoy tili", "en": "Chinese"}, "script": "Hans",
        "variants": ["zh-CN"], "asr": None, "tts": {"provider": "server", "voices": ["zh-CN", "zh-CN-m"]},
        "limitations": "Проверка произношения — позже", "status": "active"}
    snap = (await env.c.get("/internal/v1/courses/zh-core/snapshot", headers=env.svc("lessons"))).json()
    # снимок курса с подписями уровней — все поля bff.ts CourseSnapshot, включая необязательное level_labels
    assert set(snap) == set(ts.fields("bff.ts", "CourseSnapshot")) and "level_labels" in snap
    assert snap["pair_id"] == "ru-zh" and snap["level_labels"]["B1"] == {"ru": "HSK 3", "uz": "HSK 3"}
    assert [m["module_id"] for m in snap["modules"]] == ["zh-m1-meet"] and len(snap["lessons"]) == 3
    en = (await env.c.get("/internal/v1/courses/en-core/snapshot", headers=env.svc("lessons"))).json()
    assert "level_labels" not in en  # снимок английского курса — прежний
    # версия с ключами — с пиньинем и разбиением, как в сиде
    body = (await env.c.get(f"/internal/v1/versions/lesson/{LESSON}/1", headers=env.svc("lessons"))).json()
    assert body["payload"]["key_words"][0]["pinyin"] == "nǐ" and body["payload"]["examples"][0]["tokens"]
    sets = (await env.c.get("/internal/v1/word-sets", params={"course_id": "zh-core"},
                            headers=env.memory())).json()["items"]
    assert [s["set_id"] for s in sets] == [WORD_SET]


async def test_scenarios_by_pair(zh_env) -> None:
    env = zh_env
    tb = env.svc("telegram-bff")
    default = (await env.c.get("/internal/v1/scenarios", params={"audience": "adults", "limit": 100},
                               headers=tb)).json()["items"]
    en = (await env.c.get("/internal/v1/scenarios", params={"audience": "adults", "limit": 100, "pair_id": "ru-en"},
                          headers=tb)).json()["items"]
    zh = (await env.c.get("/internal/v1/scenarios", params={"audience": "adults", "limit": 100, "pair_id": "ru-zh"},
                          headers=tb)).json()["items"]
    assert default == en and SCENARIO not in {i["scenario_id"] for i in en}
    assert [i["scenario_id"] for i in zh] == [SCENARIO]
    kids = (await env.c.get("/internal/v1/scenarios", params={"audience": "kids", "pair_id": "ru-zh"},
                            headers=tb)).json()["items"]
    assert kids == []
    r = await env.c.get(f"/internal/v1/scenarios/{SCENARIO}", params={"audience": "adults", "pair_id": "ru-zh"},
                        headers=tb)
    assert r.status_code == 200 and r.json()["opening"]["line_en"] == "你好！我是李老师。你叫什么名字？"
    # превью сценария китайского — с пиньинем реплики и вариантов ответа (необязательные поля bff.ts ScenarioDetail)
    opening = r.json()["opening"]
    assert opening["line_pinyin"] == "nǐ hǎo! wǒ shì Lǐ lǎoshī. nǐ jiào shénme míngzi?"
    assert [(x["example_en"], x["example_pinyin"]) for x in opening["replies"]] == [
        ("李老师好！我叫阿齐兹。", "Lǐ lǎoshī hǎo! wǒ jiào Āqízī."), ("我叫王丽。", "wǒ jiào Wáng Lì.")]
    r = await env.c.get(f"/internal/v1/scenarios/{SCENARIO}", params={"audience": "adults", "pair_id": "ru-en"},
                        headers=tb)
    assert r.status_code == 404 and r.json()["code"] == "SCENARIO_NOT_FOUND"
    r = await env.c.get("/internal/v1/scenarios", params={"audience": "adults", "pair_id": "ru_zh"}, headers=tb)
    assert r.status_code == 422
    # тексты для чтения — только английский
    r = await env.c.get("/internal/v1/readings", params={"audience": "adults", "pair_id": "ru-zh"}, headers=tb)
    assert r.json() == {"items": [], "next_cursor": None}


async def test_glossary_zh_entries_pinyin_and_substring_lookup(zh_env) -> None:
    env = zh_env
    rows = await env.sql("SELECT lemma, forms, pinyin, refs FROM glossary_entries WHERE pair_id = 'ru-zh'")
    by_lemma = {r["lemma"]: r for r in rows}
    assert by_lemma["老师"]["pinyin"] == "lǎoshī" and json.loads(by_lemma["我叫"]["forms"]) == ["我叫"]
    assert by_lemma["你叫什么名字"]["pinyin"] == "nǐ jiào shénme míngzi?"
    assert json.loads(by_lemma["我们"]["refs"])[0]["kind"] == "word_set"
    forms = await env.sql("SELECT form_key FROM glossary_forms WHERE pair_id = 'ru-zh'")
    assert "你叫什么名字" in {r["form_key"] for r in forms}
    assert not await env.sql("SELECT 1 FROM glossary_entries WHERE pair_id = 'ru-en' AND pinyin IS NOT NULL")
    ref = {"kind": "lesson", "key": LESSON, "version": 1}
    r = await env.c.post("/internal/v1/glossary/lookup", json={"pair_id": "ru-zh", "text": "老师",
                                                               "content_ref": {**ref, "locator": "ex:1"}},
                         headers=env.memory())
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sentence_en"] == "老师，您好！" and body["entry"]["pinyin"] == "lǎoshī"
    assert body["entry"]["gloss"] == {"ru": "учитель", "uz": "oʻqituvchi"}
    r = await env.c.post("/internal/v1/glossary/lookup", json={"pair_id": "ru-zh", "text": "您好",
                                                               "content_ref": ref}, headers=env.memory())
    assert r.status_code == 200 and r.json()["entry"] is None  # подстрокой есть в тексте, статьи нет
    r = await env.c.post("/internal/v1/glossary/lookup", json={"pair_id": "ru-zh", "text": "学生",
                                                               "content_ref": ref}, headers=env.memory())
    assert r.status_code == 422 and r.json()["code"] == "WORD_NOT_IN_CONTENT"
    r = await env.c.get("/internal/v1/glossary/forms", params=[("pair_id", "ru-zh"), ("forms", "老师！"),
                                                               ("forms", "谢谢")], headers=env.memory())
    items = r.json()["items"]
    assert [i["entry"]["lemma"] for i in items] == ["老师", "谢谢"]


def test_tts_hint_syllables_and_ambiguous_texts() -> None:
    """Ревью фронтенда спринта 10 M10-2: слоги по иероглифам из авторского пиньиня; эризация — `r` за 儿; цифры,
    несовпадение числа слогов и один текст с разным чтением — без подсказки."""
    from tilhero_catalog.domain import tts_hints as th

    assert th.syllables("你等了多长时间？", "nǐ děng le duō cháng shíjiān?") == [
        "ni3", "deng3", "le5", "duo1", "chang2", "shi2", "jian1"]
    assert th.syllables("一点儿", "yìdiǎnr") == ["yi4", "dian3", "r"]
    assert th.syllables("我女儿", "wǒ nǚ'ér") == ["wo3", "nü3", "er2"]
    assert th.syllables("我3点去。", "wǒ sān diǎn qù.") is None  # цифры
    assert th.syllables("你好", "nǐ") is None and th.syllables("你好", "ni3 hao3") is None
    body = th.build(iter([("只", "zhī"), ("只", "zhǐ"), (" 长 ", "cháng"), ("长", "cháng"), ("Hello", "hello"),
                          ("还你", None), ("明天还你。", "míngtiān huán nǐ.")]))
    assert body["items"] == [{"text": "明天还你。", "syllables": ["ming2", "tian1", "huan2", "ni3"]},
                             {"text": "长", "syllables": ["chang2"]}]
    assert body["ambiguous"] == 1 and len(body["version"]) == 32
    assert th.build(iter([("长", "cháng")]))["version"] != th.build(iter([("长", "zhǎng")]))["version"]


async def test_tts_pinyin_hints_route(zh_env) -> None:
    """Только tts; тексты опубликованного китайского контента (слова, примеры, задания, реплики, наборы, словарь) с
    авторскими слогами; ключей ответов нет; ETag → 304; английский контент — без подсказок."""
    env = zh_env
    r = await env.c.get("/internal/v1/tts/pinyin-hints", headers=env.svc("tts"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"version", "items", "ambiguous"} and r.headers["etag"] == f'"{body["version"]}"'
    by_text = {i["text"]: i["syllables"] for i in body["items"]}
    assert all(set(i) == {"text", "syllables"} for i in body["items"])
    assert by_text["老师，您好！"] == ["lao3", "shi1", "nin2", "hao3"]
    assert by_text["你好！我是李老师。你叫什么名字？"][:2] == ["ni3", "hao3"]  # реплика сценария
    assert "你叫什么名字" in "".join(by_text) and "老师" in by_text  # словарь курса / слово урока
    assert not any(re.search("[A-Za-z]", t) for t in by_text)  # английский контент — без подсказок
    assert "answer" not in r.text
    again = await env.c.get("/internal/v1/tts/pinyin-hints", headers={**env.svc("tts"),
                                                                       "If-None-Match": r.headers["etag"]})
    assert again.status_code == 304 and again.headers["etag"] == r.headers["etag"]
    r = await env.c.get("/internal/v1/tts/pinyin-hints", headers=env.svc("telegram-bff"))
    assert r.status_code == 403


async def test_validate_reports_pinyin_suspect_warning(zh_env) -> None:
    env = zh_env
    v = await env.get_version("lesson", LESSON, 1)
    r = await env.new_version("lesson", LESSON, 1)
    assert r.status_code == 201, r.text
    draft = r.json()
    payload = copy.deepcopy(v["payload"])
    payload["key_words"][1]["pinyin"] = "hāo"
    r = await env.put("lesson", LESSON, draft["version"], payload, draft["payload_hash"])
    assert r.status_code == 200, r.text
    r = await env.act("lesson", LESSON, draft["version"], "validate", READER)
    body = r.json()
    assert [e["code"] for e in body["errors"]] == ["LOCALE_NOT_CHECKED", "LOCALE_NOT_CHECKED"]
    assert body["warnings"] == [{"path": "payload.key_words[1].pinyin", "code": "PINYIN_SUSPECT",
                                 "message": "Проверьте тоны и слоги: 好 — hāo (словарь: hào, hǎo)"}]
    r = await env.submit("lesson", LESSON, draft["version"])
    assert r.status_code == 200, r.text  # предупреждение не блокирует
    payload["examples"][0].pop("tokens")
    r = await env.create("lesson", {**payload, "lesson_id": "zh-l-a1-99-draft"}, CONTENT_MANAGER)
    assert r.status_code == 201, r.text
    r = await env.submit("lesson", "zh-l-a1-99-draft", 1)
    assert r.status_code == 422
    assert ("payload.examples[0].tokens", "TOKENS_MISSING") in {(e["path"], e["code"])
                                                               for e in r.json()["details"]["errors"]}


async def test_admin_language_hans_and_pair_audiences(zh_env) -> None:
    env = zh_env
    ja = {"code": "ja", "name": {"ru": "Японский", "uz": "Yapon tili", "en": "Japanese"}, "script": "Hans",
          "variants": [], "asr": None, "tts": None, "limitations": None, "status": "planned"}
    r = await env.c.put("/admin/v1/languages/ja", json=ja, headers=env.h(LANG))
    assert r.status_code == 200 and r.json()["script"] == "Hans"
    pair = {"pair_id": "ru-ja", "source": "ru", "target": "ja", "explanation_locales": ["ru"], "ui_locales": ["ru"],
            "title": {"ru": "Японский", "uz": "Yapon tili"}, "status": "planned", "release_at": None,
            "course_id": None, "reason": "Пара в планах"}
    r = await env.c.put("/admin/v1/language-pairs/ru-ja", json={**pair, "audiences": ["adults", "adults"]},
                        headers=env.h(LANG))
    assert r.status_code == 200 and r.json()["audiences"] == ["adults"]
    r = await env.c.put("/admin/v1/language-pairs/ru-ja", json={**pair, "audiences": []}, headers=env.h(LANG))
    assert r.status_code == 422 and r.json()["code"] == "PAIR_INVALID"
    r = await env.c.put("/admin/v1/language-pairs/ru-ja", json=pair, headers=env.h(LANG))  # нет поля — всем
    assert r.status_code == 200 and r.json()["audiences"] is None
    cards = (await env.c.get("/admin/v1/language-pairs", headers=env.h(READER))).json()["items"]
    zh = next(c for c in cards if c["pair_id"] == "ru-zh")
    assert zh["audiences"] == ["teens", "adults"] and zh["readiness"]["lessons_published"] == 3
    audit = await env.audit("lang.pair_updated")
    assert audit[-1]["after"]["audiences"] is None and audit[-1]["before"]["audiences"] == ["adults"]
    for e in env.events("admin.audit.recorded.v1"):
        assert_event_conforms(e)


async def test_migration_0008_downgrade_and_upgrade(zh_env) -> None:
    env = zh_env
    before = await env.sql("SELECT count(*) AS n FROM content_versions")
    cfg = Config(str(Path(SERVICE_DIR) / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(SERVICE_DIR) / "migrations"))
    cfg.attributes["settings"] = env.settings
    await asyncio.to_thread(command.downgrade, cfg, "0007")
    assert not await env.sql("SELECT 1 FROM content_versions WHERE review_note LIKE 'Сид спринта 10%'")
    assert not await env.sql("SELECT 1 FROM content_pointers WHERE key LIKE 'zh%'")
    assert not await env.sql("SELECT 1 FROM glossary_entries WHERE pair_id = 'ru-zh'")
    pair = await env.sql("SELECT status, course_id FROM language_pairs WHERE pair_id = 'ru-zh'")
    assert (pair[0]["status"], pair[0]["course_id"]) == ("planned", None)
    await asyncio.to_thread(command.upgrade, cfg, "head")
    after = await env.sql("SELECT count(*) AS n FROM content_versions")
    assert after[0]["n"] == before[0]["n"]
    pair = await env.sql("SELECT status, course_id FROM language_pairs WHERE pair_id = 'ru-zh'")
    assert (pair[0]["status"], pair[0]["course_id"]) == ("published", "zh-core")
    await asyncio.to_thread(command.downgrade, cfg, "0006")
    assert not await env.sql("SELECT 1 FROM languages WHERE code = 'zh'")
    await asyncio.to_thread(command.upgrade, cfg, "head")
