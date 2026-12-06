"""Спринт 11, поток B: узбекский в catalog (INTERNAL_API спринта 11 §3).

- Модель §3.2: голоса uz-UZ / uz-UZ-m, справочник пар PairDirectoryItem (`voice`), коды проверок как в admin.ts.
- Правила текста uz (domain/text.py — через tilhero_common.uz): ключ формы, слова, поиск, лемма.
- Локали контента пары (К5, §3.3): ru-uz — только RU (LOCALE_NOT_ALLOWED, отметки локалей), остальные — RU и UZ.
- Проверки §3.4 по каждому коду на образце `tests/fixtures/uz_sample` (он сам — без ошибок и предупреждений).
- Сид 0010 на образце: публикация курса и пары ru-uz, полнота сида, язык uz и пара (0009), голос пары, словарь ru-uz и
  перевод по тапу по основе, сухая проверка с предупреждениями, отметки локалей в админке, защита ui_locales, откат.
"""

from __future__ import annotations

import asyncio
import copy
import json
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
    GLOSSARIST,
    LANG,
    READER,
    REAL_SEED_DIR,
    REVIEWER,
    UZ_SAMPLE_DIR,
    make_uz_seed_dir,
)
from conftest import SERVICE_DIR, _env, make_settings

import tilhero_catalog.content as content
from tilhero_catalog.content import KEY_FIELDS
from tilhero_catalog.domain import tts_hints
from tilhero_catalog.domain.common import SEED_ACTOR_ID
from tilhero_catalog.domain.seed import (
    LangSeed,
    check_seed,
    lang_entries,
    load_lang_seed,
    load_seed_dir,
    load_word_sets,
    load_zh_seed,
    missing_seed_parts,
)
from tilhero_catalog.domain.text import clean_lemma, contains, form_key, forms_of, normalize, normalize_form, word_count
from tilhero_catalog.domain.validation import (
    VOICE_PREFIX,
    RefContext,
    check,
    locale_state,
    parse_schema,
    uz_text_issues,
)
from tilhero_common.testing import TEST_ADMIN_URL, create_schema, drop_schema, migrate, unique_schema

TODAY = date(2026, 12, 5)
PAIRS = {"ru-en", "ru-zh", "ru-uz"}
TARGETS = {"ru-en": "en", "ru-zh": "zh", "ru-uz": "uz"}
PAIR_LOCALES = {"ru-en": ["ru", "uz"], "ru-zh": ["ru", "uz"], "ru-uz": ["ru"]}
L1, L2 = "uz-l-a0-01-salom", "uz-l-a0-02-tovushlar"
SC1, SC2 = "uz-sc-a0-01-qoshni", "uz-sc-a0-02-dokon"
FAMILY, VERBS = "uz-ws-a0-family", "uz-ws-a0-verbs"
NOTE_PREFIX = "Сид спринта 11%"


def sample() -> list[tuple[str, dict[str, Any]]]:
    return load_seed_dir(UZ_SAMPLE_DIR) + load_word_sets(UZ_SAMPLE_DIR)


def sample_of(kind: str, key: str) -> dict[str, Any]:
    return copy.deepcopy(next(p for k, p in sample() if k == kind and p[KEY_FIELDS[kind]] == key))


def view(without: tuple[tuple[str, str], ...] = ()) -> dict[tuple[str, str], dict[str, Any]]:
    out = {(k, p[KEY_FIELDS[k]]): p for k, p in load_seed_dir(REAL_SEED_DIR) + sample()}
    for ref in without:
        out.pop(ref, None)
    return out


def ctx(mode: str = "submit", *, locales: bool = True, without: tuple[tuple[str, str], ...] = (),
        **kw: Any) -> RefContext:
    v = view(without)
    return RefContext(mode=mode, today=TODAY, existing=v, published=v, pairs=PAIRS,  # type: ignore[arg-type]
                      pair_targets=TARGETS, pair_locales=dict(PAIR_LOCALES) if locales else {}, **kw)


def found(kind: str, payload: dict[str, Any], **kw: Any) -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
    errors, warnings = check(kind, payload, ctx(**kw))
    return {(i.path, i.code) for i in errors}, {(i.path, i.code) for i in warnings}


# ---------------------------------------------------------------- модель и контракты


def test_sprint11_types_match_contracts() -> None:
    aliases = ts.type_aliases("content.ts")
    assert {"uz-UZ", "uz-UZ-m"} <= set(get_args(content.Voice)) == aliases["Voice"]
    assert set(get_args(content.UzVoice)) == aliases["UzVoice"] == {"uz-UZ", "uz-UZ-m"}
    assert set(get_args(content.PairVoice)) == aliases["PairVoice"] == {"server", "device"}
    assert set(content.PairDirectoryItem.model_fields) == set(ts.fields("content.ts", "PairDirectoryItem"))
    f = content.PairDirectoryItem.model_fields["voice"]
    assert not f.is_required() and f.default is None
    assert VOICE_PREFIX["uz"] == "uz-"
    admin = ts.type_aliases("admin.ts")
    assert admin["ContentIssueCodeUz"] == {"UZ_APOSTROPHE", "UZ_SCRIPT", "LOCALE_NOT_ALLOWED"}
    assert {"UZ_SCRIPT_SUSPECT", "UZ_APOSTROPHE_SUSPECT"} <= admin["ContentWarningCode"]
    # коды, которые выдаёт проверка текста, — из контракта
    errors, warnings = uz_text_issues("O'zbek Привет taʻlim Coca-Cola boʼldi")
    assert {c for c, _ in errors} <= admin["ContentIssueCodeUz"]
    assert {c for c, _ in warnings} <= admin["ContentWarningCode"]


# ---------------------------------------------------------------- текст


def test_text_rules_for_uzbek() -> None:
    assert normalize("  O‘ZBEKISTON!  ", "uz") == "oʻzbekiston" and normalize("SAN'AT", "uz") == "sanʼat"
    assert normalize_form("Mening ismim …", "uz") == "mening ismim"
    assert normalize_form("Salom, Aziz!", "uz") == "salom, aziz"
    assert form_key("Salom, Aziz!", "uz") == "salom aziz" and form_key("tez-tez", "uz") == "tez-tez"
    assert form_key("ma'no", "uz") == "maʼno" and form_key("Moʼjiza", "uz") == form_key("mo'jiza", "uz") == "moʻjiza"
    assert form_key("oʻzbek", "uz") != form_key("ozbek", "uz")  # пропущенный апостроф — другое слово
    assert forms_of("Salom! / Assalomu alaykum!", "uz") == ["salom", "assalomu alaykum"]
    assert contains("Men kitobni oʻqidim.", "kitobni", "uz") and contains("Men kitobni o'qidim.", "OʻQIDIM", "uz")
    assert not contains("Men kitobni oʻqidim.", "kitob", "uz")  # точно; с аффиксами — uz.contains_word
    assert word_count("U tez-tez keladi.", "uz") == 3 and word_count("Oʻgʻlim maktabda.", "uz") == 2
    assert clean_lemma("O'zbek tili!", "uz") == "Oʻzbek tili" and clean_lemma("ma'no", "uz") == "maʼno"
    # английский — как раньше: апострофы к ', без канона
    assert normalize("It’s OK!") == "it's ok" and form_key("ma'no") == "ma'no" and clean_lemma("It’s") == "It's"


# ---------------------------------------------------------------- образец и локали (К5)


def test_uz_sample_passes_without_errors_and_warnings() -> None:
    notes: list[str] = []
    checked = check_seed(sample(), published=view(), pairs=PAIRS, blobs=set(), today=TODAY, external_sources=False,
                         pair_targets=TARGETS, pair_locales=PAIR_LOCALES, warnings=notes)
    assert Counter(k for k, _ in checked) == {"course": 1, "skill": 3, "module": 1, "lesson": 2, "scenario": 2,
                                              "word_set": 2}
    assert notes == []
    # справочника пар нет — для изучаемого uz локали контента только RU (как lessons §4.1)
    assert check_seed(sample(), published=view(), pairs=PAIRS, blobs=set(), today=TODAY, external_sources=False)


def test_content_locales_by_pair() -> None:
    lesson = sample_of("lesson", L1)
    assert found("lesson", lesson) == (set(), set())
    lesson["title"]["uz"] = "Salom!"
    lesson["key_words"][0]["gloss"]["ru"] = ""
    errors, _ = found("lesson", lesson)
    assert errors == {("payload.title.uz", "LOCALE_NOT_ALLOWED"), ("payload.key_words[0].gloss.ru", "LOCALE_MISSING")}
    issue = next(i for i in check("lesson", lesson, ctx())[0] if i.code == "LOCALE_NOT_ALLOWED")
    assert issue.message == ("Для пары ru-uz тексты ученику — только на русском: перевод на узбекский выдаёт ответ "
                             "(К5). Очистите поле UZ")
    assert ("payload.title.uz", "LOCALE_NOT_ALLOWED") in found("lesson", lesson, locales=False)[0]
    scenario = sample_of("scenario", SC1)
    scenario["nodes"]["start"]["gloss"]["uz"] = "Salom! Qalaysiz?"
    assert found("scenario", scenario)[0] == {("payload.nodes.start.gloss.uz", "LOCALE_NOT_ALLOWED")}
    word_set = sample_of("word_set", FAMILY)
    word_set["words"][0]["example_gloss"]["uz"] = "Otam ishda."
    assert found("word_set", word_set)[0] == {("payload.words[0].example_gloss.uz", "LOCALE_NOT_ALLOWED")}
    # английский урок — как раньше: пустой UZ — LOCALE_MISSING, LOCALE_NOT_ALLOWED не бывает
    en = copy.deepcopy(view()[("lesson", "l-01-greetings")])
    en["title"]["uz"] = ""
    assert found("lesson", en)[0] == {("payload.title.uz", "LOCALE_MISSING")}


def test_locale_checks_by_pair_on_publish() -> None:
    lesson = sample_of("lesson", L1)
    errors, _ = check("lesson", lesson, ctx("publish", locale_checks={"ru": "checked"}, test_run_ok=True))
    assert errors == []
    errors, _ = check("lesson", lesson, ctx("publish", locale_checks={"uz": "checked"}))
    assert [(i.path, i.code) for i in errors] == [("locale_checks.ru", "LOCALE_NOT_CHECKED")]
    en = view()[("lesson", "l-01-greetings")]
    errors, _ = check("lesson", en, ctx("publish", locale_checks={"ru": "checked"}))
    assert [(i.path, i.code) for i in errors] == [("locale_checks.uz", "LOCALE_NOT_CHECKED")]
    model, _ = parse_schema("lesson", lesson)
    assert model is not None
    assert locale_state(model, ("ru",)) == {"ru": "draft", "uz": "checked"}
    assert locale_state(model) == {"ru": "draft", "uz": "missing"}  # без пары — RU и UZ, как раньше
    lesson["title"]["ru"] = ""
    model, _ = parse_schema("lesson", lesson)
    assert model is not None and locale_state(model, ("ru",)) == {"ru": "missing", "uz": "checked"}


# ---------------------------------------------------------------- проверки §3.4


def test_uz_script_and_apostrophe_codes() -> None:
    lesson = sample_of("lesson", L1)
    lesson["examples"][0]["en"] = "O'zbekiston!"
    lesson["examples"][1]["en"] = "Taʻlim muhim."
    lesson["examples"][2]["en"] = "Привет!"
    lesson["examples"][3]["en"] = "Şehir güzel."
    lesson["examples"][4]["en"] = "你好！"
    lesson["control_items"][0]["options"][1] = "Xayr'!"
    lesson["control_items"][4]["answer"] = ["yo'q"]
    lesson["control_items"][2]["prompt_en"] = "Азиз: Yaxshimisiz?"
    errors, warnings = found("lesson", lesson)
    assert errors == {
        ("payload.examples[0].en", "UZ_APOSTROPHE"), ("payload.examples[1].en", "UZ_APOSTROPHE"),
        ("payload.examples[2].en", "UZ_SCRIPT"), ("payload.examples[3].en", "UZ_SCRIPT"),
        ("payload.examples[4].en", "UZ_SCRIPT"), ("payload.control_items[0].options[1]", "UZ_APOSTROPHE"),
        ("payload.control_items[4].answer[0]", "UZ_APOSTROPHE"), ("payload.control_items[2].prompt_en", "UZ_SCRIPT"),
    }
    assert warnings == set()
    word_set = sample_of("word_set", FAMILY)
    word_set["words"][0]["en"] = "Ота"
    errors, _ = found("word_set", word_set)
    # изучаемый язык uz — UZ_SCRIPT вместо английского LOCALE_SCRIPT «EN-текст кириллицей»
    assert ("payload.words[0].en", "UZ_SCRIPT") in errors and not {c for _, c in errors} & {"LOCALE_SCRIPT"}


def test_uz_suspect_warnings_do_not_block() -> None:
    lesson = sample_of("lesson", L1)
    lesson["examples"][0]["en"] = "Boʼldi!"
    lesson["examples"][1]["en"] = "Moʼjiza!"  # исключение — без предупреждения
    lesson["examples"][2]["en"] = "Coca-Cola ichamiz."
    lesson["examples"][3]["en"] = "Wi-Fi bor."
    errors, warnings = found("lesson", lesson)
    assert errors == set()
    assert warnings == {("payload.examples[0].en", "UZ_APOSTROPHE_SUSPECT"),
                        ("payload.examples[2].en", "UZ_SCRIPT_SUSPECT"),
                        ("payload.examples[3].en", "UZ_SCRIPT_SUSPECT")}


def test_example_has_word_with_affixes_and_forms() -> None:
    lesson = sample_of("lesson", L1)
    lesson["key_words"][1]["example_en"] = "Salom, Aziz!"  # rahmat — нет в примере
    assert found("lesson", lesson)[0] == {("payload.key_words[1].example_en", "EXAMPLE_NO_WORD")}
    # kitob → kitobni, oʻgʻil → oʻgʻlim (выпадение гласной), maʼno → maʼnosi — образец проходит
    assert found("lesson", sample_of("lesson", L2)) == (set(), set())
    # demoq (основа de — короче 3): «dedi» находится только по формам слова в наборе курса
    errors, _ = found("lesson", sample_of("lesson", L2), without=(("word_set", VERBS),))
    assert errors == {("payload.key_words[5].example_en", "EXAMPLE_NO_WORD")}
    verbs = sample_of("word_set", VERBS)
    assert found("word_set", verbs) == (set(), set())
    verbs["words"][0]["forms"] = []
    assert found("word_set", verbs)[0] == {("payload.words[0].example_en", "EXAMPLE_NO_WORD")}
    family = sample_of("word_set", FAMILY)
    family["words"][2]["forms"] = []
    family["words"][2]["example_en"] = "Mening oʻgʻlim bor."  # без форм — по выпадению гласной
    family["words"][0]["example_en"] = "Onam uyda."  # ota — нет в примере
    assert found("word_set", family)[0] == {("payload.words[0].example_en", "EXAMPLE_NO_WORD")}


def test_voice_forms_category_and_refs() -> None:
    scenario = sample_of("scenario", SC1)
    scenario["characters"][0]["voice"] = "en-GB"
    scenario["characters"][1]["voice"] = "zh-CN"
    scenario["characters"][1]["name"] = "Малика"
    scenario["nodes"]["start"]["line_en"] = "Salom, do'stim!"
    scenario["nodes"]["name"]["transitions"][0]["examples_en"][0] = "Mening ismim Жасур."
    errors, _ = found("scenario", scenario)
    assert errors == {("payload.characters[0].voice", "VOICE_MISMATCH"),
                      ("payload.characters[1].voice", "VOICE_MISMATCH"),
                      ("payload.characters[1].name", "UZ_SCRIPT"), ("payload.nodes.start.line_en", "UZ_APOSTROPHE"),
                      ("payload.nodes.name.transitions[0].examples_en[0]", "UZ_SCRIPT")}
    en = copy.deepcopy(view()[("scenario", "sc-cafe-coffee")])
    en["characters"][0]["voice"] = "uz-UZ"
    assert ("payload.characters[0].voice", "VOICE_MISMATCH") in found("scenario", en)[0]
    family = sample_of("word_set", FAMILY)
    family["icon"] = "irregular"
    family["words"][2]["forms"] = ["o'g'li"]
    family["words"][3]["forms"] = ["Қизи"]
    family["words"][4]["forms"] = ["akam", "akasi", "akamiz", "akangiz", "akalar"]
    errors, _ = found("word_set", family)
    assert errors == {("payload.icon", "CATEGORY_MISMATCH"), ("payload.words[2].forms[0]", "FORMS_INVALID"),
                      ("payload.words[3].forms[0]", "FORMS_INVALID"), ("payload.words[4].forms", "FORMS_INVALID")}
    lesson = sample_of("lesson", L1)
    lesson["scenario_id"] = "sc-cafe-coffee"
    errors, _ = found("lesson", lesson)
    assert ("payload.scenario_id", "REF_MISMATCH") in errors
    # все четыре типа заданий (К4): gap_fill образца — без ITEM_TYPE_NOT_ALLOWED
    assert {i["type"] for i in sample_of("lesson", L1)["control_items"]} == {
        "single_choice", "translate_choice", "order_words", "gap_fill"}


def test_tts_pinyin_hints_ignore_uzbek_content() -> None:
    """Подсказки чтения — только для китайского: у узбекского контента пиньиня нет — пар нет, версия пустая."""
    pairs = [pair for kind, payload in sample() for pair in tts_hints.text_pairs(kind, payload)]
    assert pairs and all(p is None for _, p in pairs)
    assert tts_hints.build(iter(pairs))["items"] == []


# ---------------------------------------------------------------- сид языка: загрузчик и полнота


def test_lang_seed_loader_and_completeness(tmp_path: Path) -> None:
    assert load_lang_seed(tmp_path, "uz") == LangSeed(lang="uz")
    assert not load_lang_seed(tmp_path, "uz").present and lang_entries(load_lang_seed(tmp_path, "uz")) == []
    full = make_uz_seed_dir(tmp_path / "full")
    seed = load_lang_seed(full, "uz")
    assert seed.present and seed.streams == ["a0_a1"] and missing_seed_parts(full, seed, ("a0_a1", "a2", "b1")) == []
    assert Counter(k for k, _ in lang_entries(seed))["lesson"] == 2
    partial = make_uz_seed_dir(tmp_path / "partial", streams=("a0_a1",))
    problems = missing_seed_parts(partial, load_lang_seed(partial, "uz"), ("a0_a1", "a2", "b1"))
    assert problems == [f"нет файла uz/{s}/{n}.json" for s in ("a2", "b1")
                        for n in ("modules", "skills", "lessons", "scenarios", "word_sets")]
    course = json.loads((partial / "uz" / "course.json").read_text(encoding="utf-8"))
    (partial / "uz" / "course.json").write_text(json.dumps({**course, "module_ids": [*course["module_ids"],
                                                                                     "uz-m1-tanishuv"]}),
                                                encoding="utf-8")
    problems = missing_seed_parts(partial, load_lang_seed(partial, "uz"), ("a0_a1",))
    assert problems == ["модулей course.json нет в сиде: uz-m1-tanishuv"]
    (partial / "uz" / "course.json").unlink()
    assert missing_seed_parts(partial, load_lang_seed(partial, "uz"), ("a0_a1",)) == ["нет файла uz/course.json"]
    # имена спринта 10 — прежние (их импортирует 0008)
    assert load_zh_seed(tmp_path).lang == "zh"


async def test_migration_0010_refuses_partial_seed(tmp_path: Path) -> None:
    """Каталог seed/uz есть, но сид неполный — 0010 падает с перечнем недостающего (пара не публикуется частично)."""
    schema = unique_schema("catalog")
    await create_schema(schema)
    try:
        settings = make_settings(database_url=TEST_ADMIN_URL, db_schema=schema,
                                 seed_dir=str(make_uz_seed_dir(tmp_path / "seed", streams=("a0_a1", "a2"))))
        with pytest.raises(Exception) as err:
            await migrate(SERVICE_DIR, settings)
        text = str(err.value)
        assert "0010: сид узбекского" in text and "нет файла uz/b1/lessons.json" in text and "uz/a2" not in text
    finally:
        await drop_schema(schema)


# ---------------------------------------------------------------- на живой БД: миграции 0009, 0010 на образце


@pytest.fixture
async def uz_env(tmp_path: Path):
    async for e in _env(seed_dir=str(make_uz_seed_dir(tmp_path / "seed"))):
        yield e


async def test_migration_publishes_uz_course_and_pair(uz_env) -> None:
    env = uz_env
    rows = await env.sql("SELECT kind, version, status, author_id, locale_checks FROM content_versions "
                         "WHERE review_note LIKE $1", NOTE_PREFIX)
    assert Counter(r["kind"] for r in rows) == {"course": 1, "skill": 3, "module": 1, "lesson": 2, "scenario": 2,
                                                "word_set": 2}
    assert all(r["status"] == "published" and r["author_id"] == SEED_ACTOR_ID and r["version"] == 1 for r in rows)
    assert all(json.loads(r["locale_checks"]) == {"ru": "checked", "uz": "checked"} for r in rows)
    runs = await env.sql("SELECT ok FROM scenario_test_runs WHERE key IN ($1, $2)", SC1, SC2)
    assert [r["ok"] for r in runs] == [True, True]
    pairs = (await env.c.get("/internal/v1/pairs", headers=env.svc("lessons"))).json()["items"]
    assert all(set(p) == set(ts.fields("content.ts", "PairDirectoryItem")) for p in pairs)
    uz = next(p for p in pairs if p["pair_id"] == "ru-uz")
    assert (uz["status"], uz["course_id"], uz["audiences"], uz["ui_locales"], uz["explanation_locales"],
            uz["voice"]) == ("published", "uz-core", ["teens", "adults"], ["ru"], ["ru"], None)
    assert {p["pair_id"]: p["voice"] for p in pairs}["ru-en"] == "server"
    langs = {i["code"]: i for i in (await env.c.get("/admin/v1/languages", headers=env.h(READER))).json()["items"]}
    assert langs["uz"] == {"code": "uz", "name": {"ru": "Узбекский", "uz": "Oʻzbek tili", "en": "Uzbek"},
                           "script": "Latn", "variants": ["uz-UZ"], "asr": None, "tts": None,
                           "limitations": "Озвучка — после выбора модели; проверки произношения нет",
                           "status": "active"}
    assert langs["en"]["tts"] == {"provider": "server", "voices": ["en-GB", "en-US"]}
    snap = (await env.c.get("/internal/v1/courses/uz-core/snapshot", headers=env.svc("lessons"))).json()
    assert snap["pair_id"] == "ru-uz" and "level_labels" not in snap  # подписей уровней нет (К9)
    assert [m["module_id"] for m in snap["modules"]] == ["uz-m0-alifbo"] and len(snap["lessons"]) == 2
    cards = {c["pair_id"]: c for c in (await env.c.get("/admin/v1/language-pairs", headers=env.h(READER))).json()[
        "items"]}
    assert cards["ru-uz"]["readiness"]["locales_checked_pct"] == 100.0
    assert cards["ru-uz"]["readiness"]["lessons_published"] == 2
    sets = (await env.c.get("/internal/v1/word-sets", params={"course_id": "uz-core"},
                            headers=env.memory())).json()["items"]
    assert {s["set_id"] for s in sets} == {FAMILY, VERBS}
    r = await env.c.get("/internal/v1/scenarios", params={"audience": "adults", "pair_id": "ru-uz"},
                        headers=env.svc("telegram-bff"))
    assert {i["scenario_id"] for i in r.json()["items"]} == {SC1, SC2}
    r = await env.c.get("/internal/v1/scenarios", params={"audience": "kids", "pair_id": "ru-uz"},
                        headers=env.svc("telegram-bff"))
    assert r.json()["items"] == []  # детям узбекский не показывается


async def test_glossary_uz_forms_and_tap_lookup(uz_env) -> None:
    env = uz_env
    rows = await env.sql("SELECT lemma, forms, gloss, part_of_speech FROM glossary_entries WHERE pair_id = 'ru-uz'")
    forms_of_lemma: dict[str, list[str]] = {}
    for r in rows:  # слово урока и формы того же слова в наборе — статьи с одной леммой (как V2/V3 английского)
        forms_of_lemma.setdefault(r["lemma"], []).extend(json.loads(r["forms"]))
    assert sorted(forms_of_lemma["oʻgʻil"]) == ["oʻgʻil", "oʻgʻli"]
    assert forms_of_lemma["maʼno"] == ["maʼno"] and forms_of_lemma["yoʻq"] == ["yoʻq"]
    assert sorted(forms_of_lemma["demoq"]) == ["dedi", "demoq", "deydi"]
    kitob = next(r for r in rows if r["lemma"] == "kitob")
    assert json.loads(kitob["gloss"]) == {"ru": "книга", "uz": ""}
    forms = {r["form_key"] for r in await env.sql("SELECT form_key FROM glossary_forms WHERE pair_id = 'ru-uz'")}
    assert {"oʻqimoq", "oʻgʻli", "maʼno"} <= forms and not any("'" in f for f in forms)
    ref = {"kind": "lesson", "key": L2, "version": 1}

    async def tap(text: str, locator: str | None = None) -> dict[str, Any]:
        r = await env.c.post("/internal/v1/glossary/lookup", headers=env.memory(),
                             json={"pair_id": "ru-uz", "text": text, "content_ref": {**ref, "locator": locator}})
        assert r.status_code == 200, r.text
        return dict(r.json())

    body = await tap("kitobni")
    assert body["sentence_en"] == "Men kitobni oʻqidim." and body["entry"]["lemma"] == "kitob"
    assert (await tap("o'g'lim", "ex:2"))["entry"]["lemma"] == "oʻgʻil"  # любой апостроф; форма набора oʻgʻli
    assert (await tap("MAʼNOSI"))["entry"]["lemma"] == "maʼno"
    assert (await tap("Kitob"))["entry"]["lemma"] == "kitob"  # точное совпадение
    assert (await tap("baland"))["entry"] is None  # слово в тексте есть, статьи нет
    assert (await tap("Menda"))["entry"] is None  # ни одна форма словаря не начинает словоформу: перевода нет
    r = await env.c.post("/internal/v1/glossary/lookup", headers=env.memory(),
                         json={"pair_id": "ru-uz", "text": "kitoblar", "content_ref": ref})
    assert r.status_code == 422 and r.json()["code"] == "WORD_NOT_IN_CONTENT"
    r = await env.c.get("/internal/v1/glossary/forms", headers=env.memory(),
                        params=[("pair_id", "ru-uz"), ("forms", "Oʻgʻil"), ("forms", "o'g'li"), ("forms", "MA'NO"),
                                ("forms", "kitobni")])
    assert [i["entry"]["lemma"] if i["entry"] else None for i in r.json()["items"]] == [
        "oʻgʻil", "oʻgʻil", "maʼno", None]  # формы — точно (ключи карточек memory)


async def test_admin_uz_lesson_locales_and_warnings(uz_env) -> None:
    env = uz_env
    v = await env.get_version("lesson", L1, 1)
    r = await env.new_version("lesson", L1, 1)
    assert r.status_code == 201, r.text
    draft = r.json()
    assert draft["locale_checks"] == {"ru": "draft", "uz": "checked"}  # UZ вне пары — отметка системы
    payload = copy.deepcopy(v["payload"])
    payload["title"]["uz"] = "Salom!"
    payload["examples"][0]["en"] = "Boʼldi!"
    payload["examples"][1]["en"] = "Coca-Cola ichamiz."
    r = await env.put("lesson", L1, draft["version"], payload, draft["payload_hash"])
    assert r.status_code == 200, r.text
    body = (await env.act("lesson", L1, draft["version"], "validate", READER)).json()
    assert {(e["path"], e["code"]) for e in body["errors"]} == {("payload.title.uz", "LOCALE_NOT_ALLOWED"),
                                                               ("locale_checks.ru", "LOCALE_NOT_CHECKED")}
    assert {(w["path"], w["code"]) for w in body["warnings"]} == {
        ("payload.examples[0].en", "UZ_APOSTROPHE_SUSPECT"), ("payload.examples[1].en", "UZ_SCRIPT_SUSPECT")}
    r = await env.submit("lesson", L1, draft["version"])
    assert r.status_code == 422 and r.json()["details"]["errors"][0]["code"] == "LOCALE_NOT_ALLOWED"
    payload["title"]["uz"] = ""
    current = await env.get_version("lesson", L1, draft["version"])
    r = await env.put("lesson", L1, draft["version"], payload, current["payload_hash"])
    assert r.status_code == 200, r.text
    assert (await env.submit("lesson", L1, draft["version"])).status_code == 200  # предупреждения не блокируют
    r = await env.act("lesson", L1, draft["version"], "review", REVIEWER,
                      {"decision": "approve", "note": "Проверено методистом",
                       "locale_checks": {"ru": "checked", "uz": "missing"}})
    assert r.status_code == 200, r.text
    assert r.json()["locale_checks"] == {"ru": "checked", "uz": "checked"}
    assert (await env.publish("lesson", L1, draft["version"])).status_code == 200
    # английский — как раньше: без отметки UZ не одобряется
    r = await env.new_version("lesson", "l-01-greetings", 1)
    en = r.json()
    assert en["locale_checks"] == {"ru": "draft", "uz": "draft"}
    assert (await env.submit("lesson", "l-01-greetings", en["version"])).status_code == 200
    r = await env.act("lesson", "l-01-greetings", en["version"], "review", REVIEWER,
                      {"decision": "approve", "note": "Проверено методистом",
                       "locale_checks": {"ru": "checked", "uz": "missing"}})
    assert r.status_code == 422 and r.json()["details"]["errors"][0]["path"] == "locale_checks.uz"
    # новый урок курса uz из админки: отметка UZ — системная
    r = await env.create("lesson", {**copy.deepcopy(v["payload"]), "lesson_id": "uz-l-a0-99-draft"}, CONTENT_MANAGER)
    assert r.status_code == 201 and r.json()["locale_checks"] == {"ru": "draft", "uz": "checked"}


async def test_glossary_methodist_entry_uz(uz_env) -> None:
    env = uz_env
    url = "/admin/v1/glossary"
    body = {"pair_id": "ru-uz", "lemma": "choy", "forms": ["Choy"], "part_of_speech": "noun",
            "gloss": {"ru": "чай", "uz": ""}, "example_en": "Choy ichasizmi?", "reason": "Слово из диалога"}
    for bad, want in (({"gloss": {"ru": "чай", "uz": "choy"}}, ("gloss.uz", "LOCALE_NOT_ALLOWED")),
                      ({"lemma": "Ch'oy"}, ("lemma", "UZ_APOSTROPHE")),
                      ({"example_en": "Чой ichasizmi?"}, ("example_en", "UZ_SCRIPT")),
                      ({"forms": ["чой"]}, ("forms[0]", "UZ_SCRIPT"))):
        r = await env.c.post(url, json={**body, **bad}, headers=env.h(GLOSSARIST))
        assert r.status_code == 422 and want in {(e["path"], e["code"]) for e in r.json()["details"]["errors"]}, bad
    r = await env.c.post(url, json={**body, "forms": ["Choy", "choyni"]}, headers=env.h(GLOSSARIST))
    assert r.status_code == 201, r.text
    assert r.json()["forms"] == ["choy", "choyni"] and r.json()["gloss"] == {"ru": "чай", "uz": ""}
    # английская пара — UZ обязателен (как раньше: пустой перевод не проходит)
    r = await env.c.post(url, json={**body, "pair_id": "ru-en", "lemma": "tea", "forms": ["tea"],
                                    "example_en": "Tea, please."}, headers=env.h(GLOSSARIST))
    assert r.status_code == 422 and ("gloss.uz", "LOCALE_MISSING") in {
        (e["path"], e["code"]) for e in r.json()["details"]["errors"]}


async def test_pair_ui_locales_locked_with_course(uz_env) -> None:
    env = uz_env
    cards = {c["pair_id"]: c for c in (await env.c.get("/admin/v1/language-pairs", headers=env.h(READER))).json()[
        "items"]}
    ru_uz = {k: v for k, v in cards["ru-uz"].items() if k not in ("readiness", "learners")}
    r = await env.c.put("/admin/v1/language-pairs/ru-uz", json={**ru_uz, "ui_locales": ["ru", "uz"],
                                                                "reason": "Добавить UZ"}, headers=env.h(LANG))
    assert r.status_code == 422 and (r.json()["code"], r.json()["details"]) == ("PAIR_INVALID",
                                                                                {"field": "ui_locales"})
    r = await env.c.put("/admin/v1/language-pairs/ru-uz",
                        json={**ru_uz, "status": "planned", "reason": "Скрыть до выкладки BFF"}, headers=env.h(LANG))
    assert r.status_code == 200 and r.json()["ui_locales"] == ["ru"], r.text
    r = await env.c.put("/admin/v1/language-pairs/ru-uz", json={**ru_uz, "reason": "Снова опубликовать"},
                        headers=env.h(LANG))
    assert r.status_code == 200 and r.json()["status"] == "published"  # готовность — по локалям пары
    # пара без курса меняет локали свободно
    ru_kk = {k: v for k, v in cards["ru-kk"].items() if k not in ("readiness", "learners")}
    r = await env.c.put("/admin/v1/language-pairs/ru-kk",
                        json={**ru_kk, "ui_locales": ["ru"], "reason": "Локали по К5"}, headers=env.h(LANG))
    assert r.status_code == 200 and r.json()["ui_locales"] == ["ru"]
    # голос пары — из «Языков»: включение озвучки uz владельцем
    uz = {"code": "uz", "name": {"ru": "Узбекский", "uz": "Oʻzbek tili", "en": "Uzbek"}, "script": "Latn",
          "variants": ["uz-UZ"], "asr": None, "tts": {"provider": "server", "voices": ["uz-UZ", "uz-UZ-m"]},
          "limitations": None, "status": "active"}
    assert (await env.c.put("/admin/v1/languages/uz", json=uz, headers=env.h(LANG))).status_code == 200
    pairs = (await env.c.get("/internal/v1/pairs", headers=env.svc("memory"))).json()["items"]
    assert {p["pair_id"]: p["voice"] for p in pairs}["ru-uz"] == "server"


async def test_tts_pinyin_hints_route_with_uz_content(uz_env) -> None:
    env = uz_env
    r = await env.c.get("/internal/v1/tts/pinyin-hints", headers=env.svc("tts"))
    assert r.status_code == 200, r.text
    assert r.json()["items"] == [] and "ʻ" not in r.text  # узбекский контент в подсказки не попадает


async def test_migrations_0009_0010_downgrade_upgrade_and_staff_edits(uz_env) -> None:
    env = uz_env
    before = await env.sql("SELECT count(*) AS n FROM content_versions")
    cfg = Config(str(Path(SERVICE_DIR) / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(SERVICE_DIR) / "migrations"))
    cfg.attributes["settings"] = env.settings
    await asyncio.to_thread(command.downgrade, cfg, "0009")
    assert not await env.sql("SELECT 1 FROM content_versions WHERE review_note LIKE $1", NOTE_PREFIX)
    assert not await env.sql("SELECT 1 FROM glossary_entries WHERE pair_id = 'ru-uz'")
    pair = (await env.sql("SELECT status, course_id, ui_locales FROM language_pairs WHERE pair_id = 'ru-uz'"))[0]
    assert (pair["status"], pair["course_id"], json.loads(pair["ui_locales"])) == ("planned", None, ["ru"])
    await asyncio.to_thread(command.downgrade, cfg, "0008")
    pair = (await env.sql("SELECT ui_locales, audiences FROM language_pairs WHERE pair_id = 'ru-uz'"))[0]
    assert (json.loads(pair["ui_locales"]), pair["audiences"]) == (["ru", "uz"], None)
    langs = {r["code"]: r for r in await env.sql("SELECT code, variants, tts, limitations FROM languages")}
    assert json.loads(langs["uz"]["variants"]) == [] and langs["uz"]["limitations"] is None
    assert json.loads(langs["en"]["tts"]) == {"provider": "device", "voices": ["en-GB", "en-US"]}
    # сотрудник правил язык uz, пару ru-uz и озвучку en — миграция меняет только своё
    await env.sql("UPDATE languages SET updated_by = 'staff', limitations = 'Своё', tts = "
                  "'{\"provider\": \"server\", \"voices\": [\"uz-UZ\"]}'::jsonb WHERE code = 'uz'")
    await env.sql("UPDATE languages SET tts = '{\"provider\": \"device\", \"voices\": [\"en-GB\"]}'::jsonb "
                  "WHERE code = 'en'")
    await env.sql("UPDATE language_pairs SET updated_by = 'staff', explanation_locales = '[\"ru\", \"en\"]'::jsonb "
                  "WHERE pair_id = 'ru-uz'")
    # ревью 🟡3: ui_locales ru-en / ru-zh, изменённые старой админкой (поле до спринта 11 не читалось), и ru-uz с
    # чужим значением — 0009 приводит к верным независимо от текущего значения
    await env.sql("UPDATE language_pairs SET ui_locales = '[\"ru\"]'::jsonb, updated_by = 'staff' "
                  "WHERE pair_id = 'ru-en'")
    await env.sql("UPDATE language_pairs SET ui_locales = '[\"uz\", \"ru\", \"en\"]'::jsonb WHERE pair_id = 'ru-zh'")
    await env.sql("UPDATE language_pairs SET ui_locales = '[\"ru\", \"uz\"]'::jsonb WHERE pair_id = 'ru-uz'")
    await asyncio.to_thread(command.upgrade, cfg, "head")
    locales = {r["pair_id"]: json.loads(r["ui_locales"]) for r in await env.sql(
        "SELECT pair_id, ui_locales FROM language_pairs WHERE pair_id IN ('ru-en', 'ru-zh', 'ru-uz')")}
    assert locales == {"ru-en": ["ru", "uz"], "ru-zh": ["ru", "uz"], "ru-uz": ["ru"]}
    langs = {r["code"]: r for r in await env.sql("SELECT code, variants, tts, limitations FROM languages")}
    assert json.loads(langs["uz"]["variants"]) == ["uz-UZ"] and langs["uz"]["limitations"] == "Своё"
    assert json.loads(langs["uz"]["tts"]) == {"provider": "server", "voices": ["uz-UZ"]}
    assert json.loads(langs["en"]["tts"]) == {"provider": "device", "voices": ["en-GB"]}
    pair = (await env.sql("SELECT status, course_id, ui_locales, audiences, explanation_locales FROM language_pairs "
                          "WHERE pair_id = 'ru-uz'"))[0]
    assert (pair["status"], pair["course_id"], json.loads(pair["ui_locales"]), json.loads(pair["audiences"]),
            json.loads(pair["explanation_locales"])) == ("published", "uz-core", ["ru"], ["teens", "adults"],
                                                         ["ru", "en"])
    after = await env.sql("SELECT count(*) AS n FROM content_versions")
    assert after[0]["n"] == before[0]["n"]
    assert await env.sql("SELECT 1 FROM glossary_entries WHERE pair_id = 'ru-uz'")
