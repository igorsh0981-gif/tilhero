"""Спринт 9, поток A: сид модуля A0 «Первые шаги» и наборов слов (migrations/seed/a0/*.json,
migrations/seed/word_sets.json, миграция 0006_seed_a0_words).

- Сид A0 (навыки, сценарии, уроки, модуль) и курс с `m0-start` первым — валидация catalog как опубликованный вместе с
  сидом спринта 3 (схема, локализации RU/UZ, ссылки, графы сценариев без проблем ScenarioIssueCode).
- Уроки A0 для короткого формата (INTERNAL_API спринта 9 §2.1): части «Слова», «Фразы», «Диалог и проверка»
  собираются непустыми — 6–10 ключевых слов с разными переводами, 4–6 примеров с ключевым словом, ≥ 4 контрольных
  заданий всех четырёх типов, сценарий 5–6 узлов с вариантами ответа, подсказка из первых предложений explanation.
- Наборы слов (§1.1): валидацией catalog, когда вид word_set появится (поток B); пока его нет — правилами §1.1 из
  этого файла; состав K11 (27 наборов: 24 сида спринта 9 + «Покупки», «Здоровье», «Путешествия» по ревью M9-6; части
  речи и темы, детские наборы).
- Миграция 0006 на живой БД (роли как в prod): публикация от seed, курс v2 с m0-start первым, снимок курса, словарь
  курса и события, откат и повторный подъём.
"""

from __future__ import annotations

import asyncio
import copy
import json
import re
import uuid
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any, get_args

import asyncpg
import httpx
import pytest
from alembic import command
from alembic.config import Config
from catalog_kit import migration_seed_dir
from conftest import SERVICE_DIR, make_settings
from pydantic import ValidationError
from sqlalchemy.engine import make_url

from tilhero_catalog.content import (
    BANDS,
    CONTROL_RE,
    ID_PATTERN,
    KEY_FIELDS,
    PAYLOAD_MODELS,
    Localized,
    PartOfSpeech,
    TopicCode,
)
from tilhero_catalog.domain.common import SEED_ACTOR_ID
from tilhero_catalog.domain.scenario_test import run_test
from tilhero_catalog.domain.seed import check_seed, load_seed_dir
from tilhero_catalog.domain.text import contains, forms_of, normalize_form
from tilhero_catalog.domain.validation import locale_issues
from tilhero_catalog.main import build_app
from tilhero_common.app import Runtime
from tilhero_common.messaging import Envelope, InMemoryBus
from tilhero_common.testing import assert_event_conforms, internal_headers, migrate, migrated_under_roles

REAL_SEED = Path(SERVICE_DIR) / "migrations" / "seed"
A0_SEED = REAL_SEED / "a0"
WORD_SETS = REAL_SEED / "word_sets.json"
TODAY = date(2026, 11, 29)
FIRST_MODULE = "m0-start"
WORD_SET_KIND = "word_set" in PAYLOAD_MODELS  # вид word_set (поток B) уже есть в catalog

# INTERNAL_API спринта 9 §1.1 (content.ts WordSetPayload); иконки — список потока A (Mini App рисует сама)
WORD_TOPIC_EXTRA = ("numbers", "colors", "family", "body", "clothes", "house", "city", "weather", "time", "feelings",
                    "sport", "school")
WORD_SET_ICONS = ("verb", "irregular", "adjective", "preposition", "adverb", "pronoun", "numbers", "colors", "family",
                  "body", "clothes", "food", "house", "weather", "time", "feelings", "city", "travel", "work",
                  "sport", "health", "shopping", "school")
KIDS_TOPICS = {"numbers", "colors", "family", "body", "clothes", "food", "house", "weather", "time", "feelings"}
_CYRILLIC = re.compile("[Ѐ-ӿ]")


def a0_entries() -> list[tuple[str, dict[str, Any]]]:
    return load_seed_dir(A0_SEED)


def word_sets() -> list[dict[str, Any]]:
    return json.loads(WORD_SETS.read_text(encoding="utf-8"))


def sprint3_view() -> dict[tuple[str, str], dict[str, Any]]:
    return {(k, p[KEY_FIELDS[k]]): p for k, p in load_seed_dir(REAL_SEED)}


def course_v2(view: dict[tuple[str, str], dict[str, Any]]) -> dict[str, Any]:
    course = copy.deepcopy(view[("course", "en-core")])
    course["module_ids"] = [FIRST_MODULE, *(m for m in course["module_ids"] if m != FIRST_MODULE)]
    return course


def of_kind(kind: str) -> list[dict[str, Any]]:
    return [p for k, p in a0_entries() if k == kind]


# ---------------------------------------------------------------- сид A0: валидация catalog


def test_a0_seed_passes_catalog_validation_as_published() -> None:
    view = sprint3_view()
    entries = [*a0_entries(), ("course", course_v2(view))]
    checked = check_seed(entries, published=view, pairs={"ru-en"}, blobs=set(), today=TODAY, external_sources=False)
    counts = Counter(kind for kind, _ in checked)
    assert counts == {"skill": 12, "scenario": 8, "lesson": 8, "module": 1, "course": 1}
    keys = {(k, p[KEY_FIELDS[k]]) for k, p in a0_entries()}
    assert not keys & set(view), "ключи A0 не пересекаются с сидом спринта 3"
    module = of_kind("module")[0]
    assert module["module_id"] == FIRST_MODULE and module["theme"] == "small_talk"
    assert module["lesson_ids"] == [p["lesson_id"] for p in of_kind("lesson")]
    assert module["lesson_ids"] == ["l-a0-01-letters", "l-a0-02-numbers", "l-a0-03-colors", "l-a0-04-to-be",
                                    "l-a0-05-family", "l-a0-06-food-like", "l-a0-07-days-time", "l-a0-08-polite"]
    for s in of_kind("skill"):
        assert s["level"] == "A0" and s["diagnostic_tags"] == [] and s["course_id"] == "en-core"


def test_a0_scenarios_graphs_without_issues_and_with_choices() -> None:
    for sc in of_kind("scenario"):
        run = run_test(sc, "")
        assert run["ok"] and run["issues"] == [], (sc["scenario_id"], run["issues"])
        assert 5 <= len(sc["nodes"]) <= 6 and sc["level"] == "A0" and sc["audience"] == ["kids", "teens", "adults"]
        assert sc["rubric_id"] == "r-kids" and sc["difficulty"] == 1
        for node_id, node in sc["nodes"].items():
            if node["end"] is not None:
                continue
            firsts = [t["examples_en"][0] for t in node["transitions"]]
            # варианты ролевой игры = examples_en[0] переходов (К5): не меньше двух и разные
            assert len(firsts) >= 2 and len(set(firsts)) == len(firsts), (sc["scenario_id"], node_id)
            assert node["hint"] is not None


# ---------------------------------------------------------------- уроки A0: части короткого формата непустые


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]


def test_a0_lessons_build_non_empty_micro_parts() -> None:
    scenarios = {p["scenario_id"]: p for p in of_kind("scenario")}
    for les in of_kind("lesson"):
        lid = les["lesson_id"]
        assert les["level"] == "A0" and les["kind"] == "core" and les["audience"] == ["kids", "teens", "adults"]
        assert les["module_id"] == FIRST_MODULE and les["duration_min"] == 15 and les["prerequisite_skill_ids"] == []
        # часть «Слова»: группы по 3–4, выбор перевода из 4 вариантов — переводы ключевых слов различаются
        kws = les["key_words"]
        assert 6 <= len(kws) <= 10, lid
        for lang in ("ru", "uz"):
            glosses = [k["gloss"][lang] for k in kws]
            assert len(set(glosses)) == len(glosses), (lid, lang)
        assert len({k["en"].lower() for k in kws}) == len(kws), lid
        # часть «Фразы»: подсказка — первые ≤ 2 предложения explanation; примеры с ключевым словом (пропуск слова)
        explanation = next(s for s in les["stages"] if s["type"] == "explanation")["instructions"]
        for lang in ("ru", "uz"):
            tip = _sentences(explanation[lang])[:2]
            assert len(tip) == 2 and len(" ".join(tip)) <= 260, (lid, lang)
        assert 4 <= len(les["examples"]) <= 6, lid
        for ex in les["examples"]:
            assert any(contains(ex["en"], f) for k in kws for f in forms_of(k["en"])), (lid, ex["en"])
            assert len(ex["en"].split()) <= 10, (lid, ex["en"])
        # часть «Диалог и проверка»: сценарий и контрольные задания всех четырёх типов
        assert les["scenario_id"] in scenarios, lid
        items = les["control_items"]
        assert len(items) >= 4 and {i["type"] for i in items} == {"single_choice", "gap_fill", "order_words",
                                                                  "translate_choice"}, lid
        skills = {les["primary_skill_id"], *les["secondary_skill_ids"]}
        assert {i["skill_id"] for i in items} == skills, lid
        assert len(les["hints"]) >= 1


# ---------------------------------------------------------------- наборы слов: правила §1.1 (до вида word_set)


def _localized(path: str, value: Any, limit: int) -> list[str]:
    problems: list[str] = []
    try:
        loc = Localized.model_validate(value)
    except ValidationError as exc:
        return [f"{path}: {exc}"]
    problems += [f"{path}: {i.code} {i.message}" for i in locale_issues(loc)]
    for lang in ("ru", "uz"):
        text = getattr(loc, lang)
        if len(text) > limit:
            problems.append(f"{path}.{lang}: длиннее {limit}")
        if CONTROL_RE.search(text):
            problems.append(f"{path}.{lang}: управляющие символы")
    if not _CYRILLIC.search(loc.ru):
        problems.append(f"{path}.ru: не по-русски")
    return problems


def word_set_problems(p: dict[str, Any]) -> list[str]:
    """INTERNAL_API спринта 9 §1.1 (WordSetPayload): длины, 8..30 слов, уникальность word_id и en, пример содержит
    слово или его форму по границе слова, переводы RU/UZ, часть речи, уровень, аудитория, категория ↔ поле."""
    out: list[str] = []
    sid = str(p.get("set_id"))
    expected = {"set_id", "course_id", "title", "description", "category", "part_of_speech", "topic", "level",
                "audience", "icon", "order", "words"}
    if set(p) != expected:
        out.append(f"{sid}: поля {sorted(set(p) ^ expected)}")
        return out
    if not re.fullmatch(ID_PATTERN, sid) or not sid.startswith("ws-"):
        out.append(f"{sid}: set_id")
    if p["course_id"] != "en-core":
        out.append(f"{sid}: course_id")
    out += _localized(f"{sid}.title", p["title"], 40) + _localized(f"{sid}.description", p["description"], 160)
    if p["category"] == "pos":
        if p["part_of_speech"] not in get_args(PartOfSpeech) or p["topic"] is not None:
            out.append(f"{sid}: CATEGORY_MISMATCH")
    elif p["category"] == "topic":
        if p["topic"] not in (*get_args(TopicCode), *WORD_TOPIC_EXTRA) or p["part_of_speech"] is not None:
            out.append(f"{sid}: CATEGORY_MISMATCH")
    else:
        out.append(f"{sid}: category")
    if p["level"] not in BANDS:
        out.append(f"{sid}: level")
    if not p["audience"] or not set(p["audience"]) <= {"kids", "teens", "adults"} or len(set(p["audience"])) != len(
            p["audience"]):
        out.append(f"{sid}: audience")
    if p["icon"] not in WORD_SET_ICONS:
        out.append(f"{sid}: icon")
    if not isinstance(p["order"], int) or isinstance(p["order"], bool) or p["order"] < 1:
        out.append(f"{sid}: order")
    words = p["words"]
    if not 8 <= len(words) <= 30:
        out.append(f"{sid}: WORDS_COUNT {len(words)}")
    ids, ens = Counter(w.get("word_id") for w in words), Counter(str(w.get("en")).casefold() for w in words)
    out += [f"{sid}: WORD_DUPLICATE word_id {k}" for k, n in ids.items() if n > 1]
    out += [f"{sid}: WORD_DUPLICATE en {k}" for k, n in ens.items() if n > 1]
    fields = {"word_id", "en", "part_of_speech", "forms", "gloss", "example_en", "example_gloss"}
    for w in words:
        wid = f"{sid}.{w.get('word_id')}"
        if set(w) != fields:
            out.append(f"{wid}: поля {sorted(set(w) ^ fields)}")
            continue
        if not re.fullmatch(ID_PATTERN, str(w["word_id"])):
            out.append(f"{wid}: word_id")
        en, example = str(w["en"]), str(w["example_en"])
        if not en.strip() or len(en) > 60 or CONTROL_RE.search(en):
            out.append(f"{wid}: en")
        if w["part_of_speech"] not in get_args(PartOfSpeech):
            out.append(f"{wid}: part_of_speech")
        if p["category"] == "pos" and w["part_of_speech"] != p["part_of_speech"]:
            out.append(f"{wid}: часть речи слова ≠ части речи набора")
        forms = w["forms"]
        if not isinstance(forms, list) or len(forms) > 4 or any(not str(f).strip() for f in forms):
            out.append(f"{wid}: forms")
        if not example.strip() or len(example) > 160 or CONTROL_RE.search(example):
            out.append(f"{wid}: example_en")
        if not any(contains(example, x) for x in [en, *forms]):
            out.append(f"{wid}: EXAMPLE_NO_WORD «{example}»")
        out += _localized(f"{wid}.gloss", w["gloss"], 80) + _localized(f"{wid}.example_gloss", w["example_gloss"], 200)
    return out


def test_word_sets_seed_rules() -> None:
    sets = word_sets()
    if WORD_SET_KIND:
        checked = check_seed([("word_set", s) for s in sets], published=sprint3_view(), pairs={"ru-en"}, blobs=set(),
                             today=TODAY, external_sources=False)
        assert len(checked) == len(sets)
    problems = [x for s in sets for x in word_set_problems(s)]
    assert problems == [], "\n".join(problems[:40])


def test_word_sets_composition_k11() -> None:
    """K11: 27 наборов ≈ 530 слов; части речи — 4 набора глаголов по уровням (A0, A1, A1, A2), 2 — неправильных
    глаголов (A1, A2; forms = [V2, V3]), 2 — прилагательных, предлоги, наречия частоты, местоимения; темы — 16 разных,
    все темы К11 (ревью M9-6: путешествия, здоровье, покупки — 14+, A1–A2); детские (kids) — только A0, части речи или
    темы из детского списка; все A0-наборы детских тем — с kids."""
    sets = word_sets()
    assert len(sets) == 27 and len({s["set_id"] for s in sets}) == 27
    total = sum(len(s["words"]) for s in sets)
    assert 500 <= total <= 560 and all(15 <= len(s["words"]) <= 25 for s in sets), total
    pos = [s for s in sets if s["category"] == "pos"]
    verbs = sorted(s["level"] for s in pos if s["part_of_speech"] == "verb" and s["icon"] == "verb")
    irregular = [s for s in pos if s["icon"] == "irregular"]
    assert verbs == ["A0", "A1", "A1", "A2"]
    assert sorted(s["level"] for s in irregular) == ["A1", "A2"]
    assert all(len(w["forms"]) == 2 for s in irregular for w in s["words"])
    assert sorted(s["level"] for s in pos if s["part_of_speech"] == "adjective") == ["A0", "A2"]
    assert Counter(s["part_of_speech"] for s in pos) == {"verb": 6, "adjective": 2, "preposition": 1, "adverb": 1,
                                                          "pronoun": 1}
    topics = [s for s in sets if s["category"] == "topic"]
    assert len(topics) == 16 and len({s["topic"] for s in topics}) == 16
    k11 = {"numbers", "colors", "family", "body", "clothes", "food", "house", "city", "travel", "work", "weather",
           "time", "feelings", "sport", "health", "shopping"}
    assert {s["topic"] for s in topics} == k11
    for topic in ("travel", "health", "shopping"):
        s = next(x for x in topics if x["topic"] == topic)
        assert s["audience"] == ["teens", "adults"] and s["level"] in ("A1", "A2") and s["icon"] == topic, topic
    for s in sets:
        kid_topic = s["category"] == "pos" or s["topic"] in KIDS_TOPICS
        if "kids" in s["audience"]:
            assert s["level"] == "A0" and kid_topic, s["set_id"]
        elif s["level"] == "A0" and s["category"] == "topic":
            pytest.fail(f"{s['set_id']}: детская тема A0 без kids")
    for key in {(s["category"], s["level"]) for s in sets}:
        orders = sorted(s["order"] for s in sets if (s["category"], s["level"]) == key)
        assert orders == list(range(1, len(orders) + 1)), key


# ---------------------------------------------------------------- UZ: апострофы (ревью M9-4, CONVENTIONS)

_APOS = "'’ʻʼ"
_TOKEN = re.compile(r"[A-Za-zʻʼ'’]+")
# «I'm» — только с I: узбекское «taʼm» (тутук, сид китайского) — не английское сокращение (ревью спринта 10)
_EN_CONTRACTION = re.compile(r"^(?:[A-Za-z]+['’ʻʼ](?:s|t|re|ve|ll|d|clock)|I['’ʻʼ]m)$", re.I)


def uz_apostrophe_issues(text: str) -> list[str]:
    """oʻ / gʻ — U+02BB; тутук (feʼl) — U+02BC; английское слово внутри узбекского текста (o'clock, It's, don't) —
    ASCII ' или ’, иначе ученик перепишет «oʼclock» и получит «неверно» (ключи принимают o'clock / o’clock)."""
    out: list[str] = []
    for m in _TOKEN.finditer(text):
        core = m.group(0).strip(_APOS)
        if not any(c in _APOS for c in core):
            continue
        uz_letter = re.search(r"[oOgG]ʻ", core) is not None  # soʻm, Oʻt — узбекские слова
        if _EN_CONTRACTION.match(core) and not uz_letter:
            if any(c in "ʻʼ" for c in core):
                out.append(f"английское слово с узбекским апострофом: {core}")
            continue
        for i, c in enumerate(core):
            if c not in _APOS:
                continue
            prev = core[i - 1].lower() if i else ""
            if prev in ("o", "g") and c not in "ʻʼ":  # oʻ / gʻ; тутук после o — moʼjiza
                out.append(f"oʻ/gʻ не через U+02BB: {core}")
            elif prev not in ("o", "g") and c != "ʼ":
                out.append(f"тутук не через U+02BC: {core}")
    return out


def _uz_strings(value: Any, path: str, uz: bool = False) -> list[tuple[str, str]]:
    if isinstance(value, dict):
        return [x for k, v in value.items() for x in _uz_strings(v, f"{path}.{k}", uz or k == "uz")]
    if isinstance(value, list):
        return [x for i, v in enumerate(value) for x in _uz_strings(v, f"{path}[{i}]", uz)]
    return [(path, value)] if uz and isinstance(value, str) else []


def test_uz_apostrophes_in_whole_seed() -> None:
    assert uz_apostrophe_issues("It's five oʼclock") == ["английское слово с узбекским апострофом: oʼclock"]
    assert uz_apostrophe_issues("It's five o'clock. Soʻm, feʼl, Oʻt, gʻisht, moʼjiza") == []
    assert uz_apostrophe_issues("o'zbek") and uz_apostrophe_issues("feʻl")
    problems = []
    for file in sorted(REAL_SEED.rglob("*.json")):
        for path, text in _uz_strings(json.loads(file.read_text(encoding="utf-8")), file.name):
            problems += [f"{path}: {x}" for x in uz_apostrophe_issues(text)]
    assert problems == [], "\n".join(problems[:40])


# ---------------------------------------------------------------- миграция 0006 на живой БД


def _pg(url: str) -> str:
    return make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)


async def _fetch(url: str, schema: str, query: str, *args: Any) -> list[asyncpg.Record]:
    conn = await asyncpg.connect(_pg(url), server_settings={"search_path": schema})
    try:
        return await conn.fetch(query, *args)
    finally:
        await conn.close()


@pytest.fixture
async def seeded(tmp_path: Path):
    """Миграции под владельцем с полным сидом методистов (0003 + 0005 + 0006), рантайм — под ролью сервиса. Спринт 11:
    пока seed/uz неполный — копия сида без него (migration_seed_dir)."""
    seed_dir = migration_seed_dir(tmp_path)
    async with migrated_under_roles(SERVICE_DIR, lambda **kw: make_settings(seed_dir=seed_dir, **kw),
                                    "catalog_a0") as (settings, roles):
        yield settings, roles


A0_KEYS_SQL = ("SELECT kind, key, version, status, author_id, published_by, review_note FROM content_versions "
               "WHERE key LIKE 'l-a0-%' OR key LIKE 'sc-a0-%' OR key = 'm0-start' OR key = ANY($1::text[]) "
               "ORDER BY kind, key")


async def test_migration_0006_publishes_a0_first_in_course(seeded) -> None:
    settings, roles = seeded
    skill_ids = [p["skill_id"] for p in of_kind("skill")]
    rows = await _fetch(roles.runtime_url, roles.schema, A0_KEYS_SQL, skill_ids)
    assert Counter(r["kind"] for r in rows) == {"skill": 12, "scenario": 8, "lesson": 8, "module": 1}
    for r in rows:
        assert (r["version"], r["status"], r["author_id"], r["published_by"]) == (1, "published", SEED_ACTOR_ID,
                                                                                  SEED_ACTOR_ID)
        assert r["review_note"].startswith("Сид спринта 9")
    runs = await _fetch(roles.runtime_url, roles.schema, "SELECT ok FROM scenario_test_runs WHERE key LIKE 'sc-a0-%'")
    assert len(runs) == 8 and all(r["ok"] for r in runs)
    course = await _fetch(roles.runtime_url, roles.schema, "SELECT version, status, payload FROM content_versions "
                                                           "WHERE kind = 'course' AND key = 'en-core' ORDER BY version")
    assert [(r["version"], r["status"]) for r in course] == [(1, "archived"), (2, "published")]
    original = sprint3_view()[("course", "en-core")]["module_ids"]
    assert json.loads(course[1]["payload"])["module_ids"] == [FIRST_MODULE, *original]
    # ограничение вида допускает word_set; наборы — опубликованы, если вид уже есть в catalog
    checks = await _fetch(roles.runtime_url, roles.schema,
                          "SELECT pg_get_constraintdef(oid) AS d FROM pg_constraint WHERE conname = "
                          "'ck_content_versions_kind' AND connamespace = (SELECT oid FROM pg_namespace "
                          "WHERE nspname = $1)", roles.schema)
    assert "word_set" in checks[0]["d"]
    sets = await _fetch(roles.runtime_url, roles.schema,
                        "SELECT count(*) AS n FROM content_versions WHERE kind = 'word_set' AND status = 'published' "
                        "AND key NOT LIKE 'zh-%' AND key NOT LIKE 'uz-%'")  # наборы zh — 0008, uz — 0010
    assert sets[0]["n"] == (len(word_sets()) if WORD_SET_KIND else 0)
    # словарь курса: статьи из ключевых слов уроков A0, события изменений словаря — в outbox и по схеме
    refs = await _fetch(roles.runtime_url, roles.schema,
                        "SELECT count(*) AS n FROM glossary_entries, jsonb_array_elements(refs) r "
                        "WHERE r->>'kind' = 'lesson' AND r->>'key' LIKE 'l-a0-%'")
    assert refs[0]["n"] >= 40
    outbox = await _fetch(roles.runtime_url, roles.schema,
                          "SELECT envelope FROM outbox WHERE event_type = 'catalog.glossary.changed.v1'")
    a0_forms = {normalize_form(f) for les in of_kind("lesson") for kw in les["key_words"] for f in forms_of(kw["en"])}
    if WORD_SET_KIND:  # наборы слов — тоже источник статей словаря курса (слово и его формы V2/V3)
        a0_forms |= {normalize_form(f) for s in word_sets() for w in s["words"] for f in [w["en"], *w["forms"]]}
    assert outbox
    for row in outbox:
        env = Envelope.model_validate(json.loads(row["envelope"]))
        assert_event_conforms(env)
        if env.payload["pair_id"] != "ru-en":  # спринт 10: 0008 — статьи пары ru-zh (тест сида китайского)
            continue
        assert env.payload["change"] == "created" and set(env.payload["forms"]) <= a0_forms
    # ученик и сервисы: снимок курса начинается с «Первых шагов»
    app = build_app(settings, Runtime(settings, bus=InMemoryBus()))
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://catalog") as c:
        snap = await c.get("/internal/v1/courses/en-core/snapshot",
                           headers=internal_headers(settings, issuer="learning-plan"))
        assert snap.status_code == 200, snap.text
        body = snap.json()
        assert [m["module_id"] for m in body["modules"]] == [FIRST_MODULE, *original]
        assert [les["lesson_id"] for les in body["lessons"][:8]] == of_kind("module")[0]["lesson_ids"]
        assert {s["skill_id"] for s in body["skills"]} >= set(skill_ids)
        tb = internal_headers(settings, issuer="telegram-bff", subject=str(uuid.uuid4()))
        kids = (await c.get("/internal/v1/scenarios", params={"audience": "kids", "level": "A0", "limit": 100},
                            headers=tb)).json()
        assert {p["scenario_id"] for p in of_kind("scenario")} <= {i["scenario_id"] for i in kids["items"]}


async def test_migration_0006_downgrade_restores_course_and_upgrade_again(seeded, tmp_path: Path) -> None:
    _, roles = seeded
    owner = make_settings(database_url=roles.owner_url, db_schema=roles.schema,
                          seed_dir=migration_seed_dir(tmp_path))
    cfg = Config(str(Path(SERVICE_DIR) / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(SERVICE_DIR) / "migrations"))
    cfg.attributes["settings"] = owner
    skill_ids = [p["skill_id"] for p in of_kind("skill")]
    # спринт 10: откат к 0005 снимает и сид китайского (0008) — счёт по английскому (ключи не zh-*, пара ru-en);
    # спринт 11: и узбекского (0010, ключи uz-*)
    count_sql = ("SELECT (SELECT count(*) FROM content_versions WHERE key NOT LIKE 'zh%' AND key NOT LIKE 'uz%') "
                 "AS versions, "
                 "(SELECT count(*) FROM content_pointers WHERE key NOT LIKE 'zh%' AND key NOT LIKE 'uz%') AS pointers, "
                 "(SELECT count(*) FROM glossary_entries WHERE pair_id = 'ru-en') AS entries, "
                 "(SELECT count(*) FROM glossary_forms WHERE pair_id = 'ru-en') AS forms, "
                 "(SELECT count(*) FROM scenario_test_runs WHERE key NOT LIKE 'zh%' AND key NOT LIKE 'uz%') AS runs, "
                 # статьи только из сида 0006: уроки A0 и наборы слов (вид word_set — поток B)
                 "(SELECT count(*) FROM glossary_entries e WHERE e.pair_id = 'ru-en' AND NOT EXISTS (SELECT 1 FROM "
                 "jsonb_array_elements(e.refs) r WHERE NOT ((r->>'kind' = 'lesson' AND r->>'key' LIKE 'l-a0-%') "
                 "OR r->>'kind' = 'word_set'))) AS only_a0")
    head = (await _fetch(roles.owner_url, roles.schema, count_sql))[0]
    assert head["only_a0"] > 0
    await asyncio.to_thread(command.downgrade, cfg, "0005")
    down = (await _fetch(roles.owner_url, roles.schema, count_sql))[0]
    assert await _fetch(roles.owner_url, roles.schema, A0_KEYS_SQL, skill_ids) == []
    assert down["entries"] == head["entries"] - head["only_a0"] and down["only_a0"] == 0
    assert down["runs"] == head["runs"] - 8
    a0_refs = await _fetch(roles.owner_url, roles.schema,
                           "SELECT count(*) AS n FROM glossary_entries, jsonb_array_elements(refs) r "
                           "WHERE r->>'key' LIKE 'l-a0-%' OR r->>'kind' = 'word_set'")  # ru-zh снят 0008
    assert a0_refs[0]["n"] == 0
    course = await _fetch(roles.owner_url, roles.schema,
                          "SELECT v.version, v.status, v.payload, p.published_version FROM content_versions v "
                          "JOIN content_pointers p ON p.kind = v.kind AND p.key = v.key WHERE v.kind = 'course' "
                          "AND v.key = 'en-core'")
    assert [(r["version"], r["status"], r["published_version"]) for r in course] == [(1, "published", 1)]
    assert json.loads(course[0]["payload"]) == sprint3_view()[("course", "en-core")]
    await migrate(SERVICE_DIR, owner)
    again = (await _fetch(roles.owner_url, roles.schema, count_sql))[0]
    assert dict(again) == dict(head)
