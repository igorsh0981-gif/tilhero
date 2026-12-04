"""Спринт 9, поток B: вид контента word_set (INTERNAL_API спринта 9 §1.1–1.2, content.ts «Спринт 9», AT-113).

- Схема и бизнес-правила набора (чистые функции): 8..30 слов, уникальные word_id и en без учёта регистра, пример со
  словом или его формой по границе слова, категория ↔ часть речи / тема, часть речи слов набора «Части речи», формы
  (≤ 4, [V2, V3] у неправильных глаголов), длины текстов, локализации RU/UZ, EN без кириллицы, аудитория, детям — без
  тем стоп-списка, курс существует.
- Общий жизненный цикл /admin/v1/content/word_set/… (черновик → проверка → проверка вторым методистом → публикация →
  новая версия → снятие → откат), права content.*, без блока прав медиа; событие catalog.version.published.v1 kind
  word_set с курсом, аудит.
- Словарь курса: опубликованный набор — источник статей course (часть речи слова, формы V2/V3, ref word_set), первая
  публикация главнее, правка через новую версию того же набора, поиск слова в наборе (lookup по word_id).
- Внутренние маршруты для memory и telegram-bff: список без слов и набор (аудитория, детский профиль, курс, порядок,
  ETag/304, 404 WORD_SET_NOT_FOUND), версии word_set для memory; ответы — по формам content.ts.
"""

from __future__ import annotations

import copy
import uuid
from datetime import date
from pathlib import Path
from typing import Any, get_args

import pytest
import ts_contract as ts
from catalog_kit import (
    CONTENT_MANAGER,
    METHODIST,
    PUBLISHER,
    READER,
    REVIEWER,
    SEED_DIR,
    L,
    codes,
    word_set,
)
from conftest import SERVICE_DIR

from tilhero_catalog import content
from tilhero_catalog.content import KEY_FIELDS, PAYLOAD_MODELS, TopicCode, WordTopicExtra
from tilhero_catalog.domain.seed import PUBLISH_ORDER, load_seed_dir
from tilhero_catalog.domain.validation import RefContext, parse_schema, validate
from tilhero_common.testing import assert_event_conforms

TODAY = date(2026, 11, 29)
PUBLISHED = "catalog.version.published.v1"
CHANGED = "catalog.glossary.changed.v1"
LIST = "/internal/v1/word-sets"
LOOKUP = "/internal/v1/glossary/lookup"
REAL_SEED = Path(SERVICE_DIR) / "migrations" / "seed"
SUMMARY_FIELDS = set(ts.fields("content.ts", "WordSetSummary"))
DETAIL_FIELDS = set(ts.fields("content.ts", "PublishedWordSet"))


def _ctx(mode: str = "submit") -> RefContext:
    view = {(k, p[KEY_FIELDS[k]]): p for k, p in load_seed_dir(SEED_DIR)}
    base: dict[str, Any] = {"mode": mode, "today": TODAY, "existing": dict(view), "published": dict(view),
                            "pairs": {"ru-en"}}
    if mode == "publish":
        base.update(locale_checks={"ru": "checked", "uz": "checked"})
    return RefContext(**base)


def rule(payload: dict[str, Any], mode: str = "submit") -> list[tuple[str, str]]:
    return [(i.code, i.path) for i in validate("word_set", payload, _ctx(mode))]


def rule_codes(payload: dict[str, Any], mode: str = "submit") -> set[str]:
    return {c for c, _ in rule(payload, mode)}


def topic_set(set_id: str, topic: str = "food", **changes: Any) -> dict[str, Any]:
    return word_set(set_id, **{"category": "topic", "part_of_speech": None, "topic": topic, "icon": "food",
                               **changes})


def tea_word() -> dict[str, Any]:
    """Слово, форма которого уже у статьи course урока l-07-coffee (сид тестов)."""
    return {"word_id": "tea", "en": "tea", "part_of_speech": "noun", "forms": [],
            "gloss": L("чай (из набора)", "choy (toʻplamdan)"), "example_en": "Hot tea, please.",
            "example_gloss": L("Горячий чай, пожалуйста.", "Issiq choy, iltimos.")}


# ---------------------------------------------------------------- схема и правила (§1.1), чистые функции


def test_fixture_word_set_is_valid_and_kind_is_wired() -> None:
    p = word_set("ws-ok")
    assert rule(p) == [] and rule(p, "publish") == []
    assert rule(topic_set("ws-ok-topic")) == []
    assert KEY_FIELDS["word_set"] == "set_id" and PAYLOAD_MODELS["word_set"] is content.WordSetPayload
    # порядок публикации сида знает все виды (иначе 0006 падает KeyError), а файлы сида 0003 наборы не читают
    assert set(PUBLISH_ORDER) == set(PAYLOAD_MODELS)
    assert all(kind != "word_set" for kind, _ in load_seed_dir(REAL_SEED))


def test_words_count_8_to_30() -> None:
    for n, ok in ((7, False), (8, True), (30, True), (31, False)):
        found = rule(word_set("ws-count", n=n))
        assert (("WORDS_COUNT", "payload.words") in found) is not ok, n
        assert [c for c, _ in found if c != "WORDS_COUNT"] == [], (n, found)


def test_word_id_and_en_unique_case_insensitive() -> None:
    p = word_set("ws-dup")
    p["words"][1]["word_id"] = "go"
    p["words"][2]["en"] = "Go!"
    p["words"][2]["example_en"] = "Go home!"
    found = rule(p)
    assert ("WORD_DUPLICATE", "payload.words[1].word_id") in found
    assert ("WORD_DUPLICATE", "payload.words[2].en") in found
    assert {c for c, _ in found} == {"WORD_DUPLICATE"}


def test_example_contains_word_or_form_by_word_boundary() -> None:
    def example(i: int, text: str) -> set[str]:
        p = word_set("ws-example")
        p["words"][i]["example_en"] = text
        return {c for c, path in rule(p) if path == f"payload.words[{i}].example_en"}

    assert example(0, "We went home.") == set()  # V2
    assert example(0, "GO TO SCHOOL!") == set()  # без учёта регистра
    assert example(1, "Apples are eaten.") == set()  # V3
    assert example(7, "I woke up late.") == set()  # форма-сочетание
    assert example(0, "We are going home.") == {"EXAMPLE_NO_WORD"}  # не форма набора
    assert example(3, "A seesaw in the park.") == {"EXAMPLE_NO_WORD"}  # «see» внутри слова
    assert example(7, "I wake at seven.") == {"EXAMPLE_NO_WORD"}  # сочетание не целиком
    assert example(0, "  ") == {"VALUE_REQUIRED"}  # пустой пример — без второй ошибки


def test_category_matches_part_of_speech_or_topic() -> None:
    assert ("CATEGORY_MISMATCH", "payload.part_of_speech") in rule(word_set("ws-c1", part_of_speech=None))
    assert ("CATEGORY_MISMATCH", "payload.topic") in rule(word_set("ws-c2", topic="food"))
    found = rule(word_set("ws-c3", category="topic", topic=None))
    assert ("CATEGORY_MISMATCH", "payload.topic") in found and ("CATEGORY_MISMATCH", "payload.part_of_speech") in found
    # тематический набор — любые части речи слов
    p = topic_set("ws-c4")
    p["words"][0]["part_of_speech"] = "noun"
    assert rule(p) == []


def test_word_part_of_speech_matches_pos_set() -> None:
    p = word_set("ws-pos")
    p["words"][3]["part_of_speech"] = "noun"
    assert rule(p) == [("POS_MISMATCH", "payload.words[3].part_of_speech")]


def test_forms_rules() -> None:
    p = word_set("ws-forms")
    p["words"][0]["forms"] = ["went", "gone", "goes", "going", "goed"]
    p["words"][1]["forms"] = ["ate", " "]
    p["words"][2]["forms"] = ["пил", "drunk"]
    found = rule(p)
    assert ("FORMS_INVALID", "payload.words[0].forms") in found
    assert ("FORMS_INVALID", "payload.words[1].forms[1]") in found
    assert ("LOCALE_SCRIPT", "payload.words[2].forms[0]") in found
    # набор неправильных глаголов: у каждого слова ровно [V2, V3]
    irregular = word_set("ws-irregular", icon="irregular")
    assert rule(irregular) == [("FORMS_INVALID", "payload.words[4].forms")]  # play — правильный
    irregular["words"][4]["forms"] = ["played", "played"]
    assert rule(irregular) == []
    # «≤ 4» — общее ограничение, повтор формы допустим (read — read — read)
    p = word_set("ws-forms-ok")
    p["words"][0]["forms"] = ["went", "gone", "goes", "going"]
    assert rule(p) == []


def test_text_limits() -> None:
    p = word_set("ws-len", title=L("н" * 40, "a" * 40), description=L("о" * 160, "b" * 160))
    p["words"][0]["gloss"] = L("п" * 80, "t" * 80)
    p["words"][0]["example_gloss"] = L("п" * 200, "t" * 200)
    assert rule(p) == []
    p = word_set("ws-len2", title=L("н" * 41, "a"), description=L("о", "b" * 161))
    p["words"][0]["gloss"] = L("п" * 81, "t")
    p["words"][0]["example_gloss"] = L("п", "t" * 201)
    assert sorted(rule(p)) == sorted([
        ("TEXT_TOO_LONG", "payload.title.ru"), ("TEXT_TOO_LONG", "payload.description.uz"),
        ("TEXT_TOO_LONG", "payload.words[0].gloss.ru"), ("TEXT_TOO_LONG", "payload.words[0].example_gloss.uz"),
    ])
    # верхний предел схемы — против злоупотреблений (точные — правила выше)
    p = word_set("ws-len3")
    p["words"][0]["en"] = "x" * 61
    assert parse_schema("word_set", p)[0] is None


def test_translations_ru_uz_and_english_script() -> None:
    p = word_set("ws-loc")
    p["words"][1]["gloss"]["uz"] = ""
    p["words"][2]["example_gloss"]["uz"] = "Я пью чай."
    p["words"][3]["gloss"]["uz"] = "ko'rmoq"
    p["words"][4]["en"] = "играть"
    found = rule(p)
    assert ("LOCALE_MISSING", "payload.words[1].gloss.uz") in found
    assert ("LOCALE_SCRIPT", "payload.words[2].example_gloss.uz") in found
    assert ("LOCALE_SCRIPT", "payload.words[3].gloss.uz") in found  # ʻ, а не апостроф
    assert ("LOCALE_SCRIPT", "payload.words[4].en") in found
    # публикация — только с проверенными локализациями (UZ может быть draft до проверки, как у всего контента)
    ctx = _ctx("publish")
    ctx.locale_checks = {"ru": "checked", "uz": "draft"}
    assert [i.code for i in validate("word_set", word_set("ws-loc2"), ctx)] == ["LOCALE_NOT_CHECKED"]


def test_audience_kids_stop_topics_and_links() -> None:
    assert ("AUDIENCE_EMPTY", "payload.audience") in rule(word_set("ws-a1", audience=[]))
    assert ("DUPLICATE_ID", "payload.audience[1]") in rule(word_set("ws-a2", audience=["teens", "teens"]))
    for topic in ("work", "interview"):
        assert ("KIDS_CONTENT", "payload.topic") in rule(topic_set("ws-kids", topic=topic)), topic
        assert rule(topic_set("ws-adults", topic=topic, audience=["teens", "adults"])) == [], topic
    for topic in (*get_args(TopicCode), *get_args(WordTopicExtra)):
        if topic not in ("work", "interview"):
            assert rule(topic_set("ws-kids-ok", topic=topic)) == [], topic
    p = word_set("ws-kids-link", description=L("Слова с сайта www.words.com", "Soʻzlar"))
    assert ("KIDS_CONTENT", "payload.description.ru") in rule(p)


def test_course_must_exist() -> None:
    assert rule(word_set("ws-course", course_id="en-missing")) == [("UNKNOWN_REF", "payload.course_id")]


@pytest.mark.parametrize("change", [
    {"icon": "rocket"}, {"topic": "space", "category": "topic", "part_of_speech": None}, {"category": "grammar"},
    {"level": "C1"}, {"audience": ["children"]}, {"order": 1000}, {"order": -1}, {"order": True}, {"order": "1"},
    {"part_of_speech": "noun2"}, {"set_id": "WS-Bad"}, {"extra": 1},
])
def test_schema_rejects(change: dict[str, Any]) -> None:
    payload = {**word_set("ws-schema"), **change}
    model, issues = parse_schema("word_set", payload)
    assert model is None and issues and issues[0].code == "SCHEMA_INVALID", change


def test_schema_rejects_word_fields() -> None:
    for change in ({"word_id": "G O"}, {"forms": ["a"] * 9}, {"example_en": "x" * 161}, {"part_of_speech": None},
                   {"en": "go‮"}, {"extra": 1}):
        p = word_set("ws-schema-w")
        p["words"][0].update(change)
        assert parse_schema("word_set", p)[0] is None, change
    p = word_set("ws-schema-n")
    p["words"] = p["words"] * 8  # мягкий предел схемы — 60 слов
    assert parse_schema("word_set", p)[0] is None


# ---------------------------------------------------------------- жизненный цикл (API)


async def _changes(env) -> list[dict[str, Any]]:
    await env.flush()
    out = [e.payload for e in env.events(CHANGED)]
    for e in env.events(CHANGED):
        assert_event_conforms(e)
    env.bus.published.clear()
    return out


async def _entry(env, form: str) -> dict[str, Any] | None:
    r = await env.c.get("/internal/v1/glossary/forms", params={"pair_id": "ru-en", "forms": form},
                        headers=env.memory())
    assert r.status_code == 200, r.text
    return r.json()["items"][0]["entry"]


async def test_word_set_lifecycle_event_audit_and_glossary(env) -> None:
    tea_before = await _entry(env, "tea")
    assert tea_before is not None and {"kind": "lesson", "key": "l-07-coffee", "version": 1} in tea_before["refs"]
    good = topic_set("ws-topic-food-test")
    good["words"][4] = tea_word()
    bad = copy.deepcopy(good)
    bad["words"] = bad["words"][:7]
    r = await env.create("word_set", bad, METHODIST)
    assert r.status_code == 201, r.text
    assert (r.json()["kind"], r.json()["status"], r.json()["locale_checks"]) == ("word_set", "draft",
                                                                                  {"ru": "draft", "uz": "draft"})
    r = await env.submit("word_set", "ws-topic-food-test", 1, METHODIST)
    assert r.status_code == 422 and codes(r) == ["WORDS_COUNT"]
    r = await env.put("word_set", "ws-topic-food-test", 1, good, (await env.get_version(
        "word_set", "ws-topic-food-test", 1))["payload_hash"], METHODIST)
    assert r.status_code == 200, r.text
    assert (await env.submit("word_set", "ws-topic-food-test", 1, METHODIST)).status_code == 200
    # проверка вторым методистом: автор не проверяет свою версию; без content.review — нельзя
    r = await env.approve("word_set", "ws-topic-food-test", 1, METHODIST)
    assert r.status_code == 409 and r.json()["code"] == "SELF_REVIEW"
    r = await env.approve("word_set", "ws-topic-food-test", 1, CONTENT_MANAGER)
    assert r.status_code == 403
    r = await env.approve("word_set", "ws-topic-food-test", 1, REVIEWER)
    assert r.status_code == 200, r.text
    env.bus.published.clear()
    r = await env.publish("word_set", "ws-topic-food-test", 1)
    assert r.status_code == 200, r.text
    await env.flush()
    [event] = [e for e in env.events(PUBLISHED) if e.payload["key"] == "ws-topic-food-test"]
    assert_event_conforms(event)
    assert {k: event.payload[k] for k in ("kind", "version", "previous_version", "action", "course_id")} == {
        "kind": "word_set", "version": 1, "previous_version": None, "action": "published", "course_id": "en-core"}
    [audit] = [a for a in await env.audit("content.published") if a["object_id"] == "word_set:ws-topic-food-test@1"]
    assert audit["actor_id"] == PUBLISHER.id
    # словарь курса: статьи course из слов набора (часть речи слова, формы V2/V3), события — новые статьи
    changes = await _changes(env)
    assert {c["change"] for c in changes} == {"created"}
    created = {tuple(c["forms"]) for c in changes}
    assert ("go", "went", "gone") in created and ("wake up", "woke up", "woken up") in created
    assert ("read",) in created and not any("tea" in f for f in created)
    go = await _entry(env, "went")
    assert go is not None and go == await _entry(env, "go")
    assert (go["lemma"], go["forms"], go["part_of_speech"], go["source"], go["example_en"]) == (
        "go", ["go", "went", "gone"], "verb", "course", "We go to school.")
    assert go["gloss"] == L("идти", "bormoq")
    assert go["refs"] == [{"kind": "word_set", "key": "ws-topic-food-test", "version": 1}]
    # форма уже у статьи урока: перевод урока главнее (первая публикация), у статьи — ещё одно место в контенте
    tea = await _entry(env, "tea")
    assert tea is not None and tea["entry_id"] == tea_before["entry_id"] and tea["gloss"] == tea_before["gloss"]
    assert tea["refs"] == [*tea_before["refs"], {"kind": "word_set", "key": "ws-topic-food-test", "version": 1}]
    detail = (await env.c.get(f"/admin/v1/glossary/{tea['entry_id']}", headers=env.h(READER))).json()
    assert detail["conflicts"] == [{"ref": {"kind": "word_set", "key": "ws-topic-food-test", "version": 1},
                                    "gloss": tea_word()["gloss"]}]
    assert {"kind": "word_set", "key": "ws-topic-food-test", "version": 1,
            "title": good["title"]} in detail["refs_titles"]
    # перевод по тапу: слово и его формы ищутся в наборе (locator — word_id)
    mem = env.memory()
    ref = {"kind": "word_set", "key": "ws-topic-food-test", "version": 1}
    r = await env.c.post(LOOKUP, json={"pair_id": "ru-en", "text": "gone", "content_ref": {**ref, "locator": "go"}},
                         headers=mem)
    assert r.status_code == 200, r.text
    assert r.json()["entry"]["entry_id"] == go["entry_id"] and r.json()["locator"] == "go"
    r = await env.c.post(LOOKUP, json={"pair_id": "ru-en", "text": "school", "content_ref": ref}, headers=mem)
    assert r.status_code == 200 and r.json()["sentence_en"] == "We go to school." and r.json()["entry"] is None
    r = await env.c.post(LOOKUP, json={"pair_id": "ru-en", "text": "spaceship", "content_ref": ref}, headers=mem)
    assert r.status_code == 422 and r.json()["code"] == "WORD_NOT_IN_CONTENT"
    # опубликованное — только новой версией
    r = await env.put("word_set", "ws-topic-food-test", 1, good, "0" * 64)
    assert r.status_code == 409 and r.json()["code"] == "VERSION_NOT_DRAFT"


async def test_word_set_new_version_archive_and_rollback(env) -> None:
    key = "ws-verbs-life"
    await env.published_new("word_set", word_set(key))
    go_v1 = await _entry(env, "go")
    assert go_v1 is not None
    await env.flush()
    env.bus.published.clear()
    words = copy.deepcopy(word_set(key)["words"])
    words[0]["gloss"] = L("идти, ехать", "bormoq, ketmoq")
    v2 = await env.edit_published("word_set", key, 1, {"words": words})
    assert (await env.publish("word_set", key, v2)).status_code == 200
    # статья, построенная из этого же набора, правится его новой версией
    go_v2 = await _entry(env, "go")
    assert go_v2 is not None and go_v2["entry_id"] == go_v1["entry_id"] and go_v2["gloss"] == L("идти, ехать",
                                                                                                "bormoq, ketmoq")
    assert go_v2["refs"] == [{"kind": "word_set", "key": key, "version": v2}]
    assert [(c["change"], c["forms"]) for c in await _changes(env)] == [("updated", ["go", "went", "gone"])]
    body = (await env.c.get(f"{LIST}/{key}", headers=env.memory())).json()
    assert body["version"] == v2 and body["payload"]["words"][0]["gloss"] == words[0]["gloss"]
    # снять с публикации: набор не виден, версии для memory остаются (выученные карточки), словарь не меняется
    entries_before = await env.sql("SELECT count(*) AS n FROM glossary_entries")
    r = await env.c.post(f"/admin/v1/content/word_set/{key}/archive", json={"reason": "Снять набор"},
                         headers=env.h(PUBLISHER))
    assert r.status_code == 200, r.text
    await env.flush()
    archived = [e for e in env.events(PUBLISHED) if e.payload["key"] == key and e.payload["action"] == "archived"]
    assert len(archived) == 1 and archived[0].payload["course_id"] == "en-core"
    assert_event_conforms(archived[0])
    assert key not in {i["set_id"] for i in (await env.c.get(LIST, headers=env.memory())).json()["items"]}
    r = await env.c.get(f"{LIST}/{key}", headers=env.memory())
    assert r.status_code == 404 and r.json()["code"] == "WORD_SET_NOT_FOUND"
    r = await env.c.get(f"/internal/v1/versions/word_set/{key}/{v2}", headers=env.memory())
    assert r.status_code == 200 and r.json()["payload"]["set_id"] == key
    assert (await env.sql("SELECT count(*) AS n FROM glossary_entries"))[0]["n"] == entries_before[0]["n"]
    assert await _entry(env, "went") is not None
    # откат к v1 — снова опубликован, перевод статьи — из v1
    await env.flush()
    env.bus.published.clear()
    r = await env.c.post(f"/admin/v1/content/word_set/{key}/rollback",
                         json={"to_version": 1, "reason": "Вернуть прежний набор"}, headers=env.h(PUBLISHER))
    assert r.status_code == 200, r.text
    assert (await env.c.get(f"{LIST}/{key}", headers=env.memory())).json()["version"] == 1
    back = await _entry(env, "go")
    assert back is not None and back["gloss"] == go_v1["gloss"]
    assert [c["change"] for c in await _changes(env)] == ["updated"]


async def test_word_set_permissions_and_admin_views(env) -> None:
    p = word_set("ws-perm")
    r = await env.create("word_set", p, READER)
    assert r.status_code == 403 and r.json()["code"] == "PERMISSION_DENIED"
    version = await env.to_approved("word_set", p)
    r = await env.publish("word_set", "ws-perm", version, CONTENT_MANAGER)
    assert r.status_code == 403 and r.json()["code"] == "PERMISSION_DENIED"
    # блока прав медиа и тестового прогона у набора нет
    for action, body in (("rights-approve", {"note": "Права проверены"}), ("test-run", None)):
        r = await env.act("word_set", "ws-perm", version, action, CONTENT_MANAGER, body)
        assert r.status_code == 404 and r.json()["code"] == "NOT_FOUND", action
    assert (await env.publish("word_set", "ws-perm", version)).status_code == 200
    rows = (await env.c.get("/admin/v1/content/word_set", params={"level": "A0"},
                            headers=env.h(READER))).json()["items"]
    assert [(row["key"], row["title"], row["level"], row["published_version"]) for row in rows] == [
        ("ws-perm", p["title"], "A0", 1)]
    summary = (await env.c.get("/admin/v1/content/summary", headers=env.h(READER))).json()
    assert summary["by_kind"]["word_set"] == {"published": 1, "drafts": 0, "in_review": 0}


async def test_word_set_row_shows_latest_category_and_words(env) -> None:
    """Ревью F9-11: строка списка набора — категория и число слов ПОСЛЕДНЕЙ версии; черновик правится на месте —
    строка меняется вместе с ним (админка не держит устаревшую категорию). У других видов — null."""
    await env.published_new("word_set", word_set("ws-row"))
    r = await env.new_version("word_set", "ws-row", 1)
    assert r.status_code == 201, r.text
    draft = r.json()

    async def row() -> dict[str, Any]:
        rows = (await env.c.get("/admin/v1/content/word_set", params={"q": "ws-row"},
                                headers=env.h(READER))).json()["items"]
        assert [x["key"] for x in rows] == ["ws-row"]
        return dict(rows[0])

    first = await row()
    assert set(first) == set(ts.fields("admin.ts", "ContentRow")) | {"updated_by"}
    assert first["word_set"] == {"category": "pos", "part_of_speech": "verb", "topic": None, "words_count": 8}
    changed = topic_set("ws-row", n=10)
    r = await env.put("word_set", "ws-row", draft["version"], changed, draft["payload_hash"])
    assert r.status_code == 200, r.text
    after = await row()
    assert after["latest_version"] == draft["version"] and after["published_version"] == 1
    assert after["word_set"] == {"category": "topic", "part_of_speech": None, "topic": "food", "words_count": 10}
    lessons = (await env.c.get("/admin/v1/content/lesson", params={"limit": 1}, headers=env.h(READER))).json()
    assert lessons["items"][0]["word_set"] is None


# ---------------------------------------------------------------- маршруты для memory и telegram-bff (§1.2)


async def _publish_three(env) -> None:
    await env.published_new("word_set", word_set("ws-verbs-a0", order=1))
    await env.published_new("word_set", word_set("ws-verbs-a1", level="A1", order=1, audience=["teens", "adults"]))
    await env.published_new("word_set", topic_set("ws-topic-work-a1", topic="work", level="A1", order=1,
                                                  icon="work", audience=["teens", "adults"]))
    await env.published_new("word_set", topic_set("ws-topic-food-a0", order=2))


async def test_word_set_list_shape_order_and_filters(env) -> None:
    await _publish_three(env)
    r = await env.c.get(LIST, headers=env.memory())
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    # порядок: категория pos → topic, уровень, order, set_id
    assert [i["set_id"] for i in items] == ["ws-verbs-a0", "ws-verbs-a1", "ws-topic-food-a0", "ws-topic-work-a1"]
    for item in items:
        assert set(item) == SUMMARY_FIELDS
        content.WordSetSummary.model_validate(item)
        assert item["version"] == 1 and item["words_count"] == 8
    assert items[2]["topic"] == "food" and items[2]["part_of_speech"] is None and items[0]["part_of_speech"] == "verb"
    # аудитория, курс, вызывающий telegram-bff
    kids = (await env.c.get(LIST, params={"audience": "kids"}, headers=env.memory())).json()["items"]
    assert [i["set_id"] for i in kids] == ["ws-verbs-a0", "ws-topic-food-a0"]
    tb = env.learner(uuid.uuid4())
    adults = (await env.c.get(LIST, params={"audience": "adults", "course_id": "en-core"}, headers=tb)).json()
    assert len(adults["items"]) == 4
    assert (await env.c.get(LIST, params={"course_id": "de-core"}, headers=tb)).json()["items"] == []
    # детский профиль по claims — только kids, что бы ни пришло в ?audience=
    child = uuid.uuid4()
    for headers in (env.learner(child, lrn=str(uuid.uuid4())), env.learner(child, age_band="10-13"),
                    env.memory(child, age_band="6-9")):
        got = (await env.c.get(LIST, params={"audience": "adults"}, headers=headers)).json()["items"]
        assert [i["set_id"] for i in got] == ["ws-verbs-a0", "ws-topic-food-a0"]
    for bad in ({"audience": "children"}, {"course_id": "EN CORE"}):
        assert (await env.c.get(LIST, params=bad, headers=tb)).status_code == 422, bad


async def test_word_set_list_etag_changes_on_publish(env) -> None:
    await env.published_new("word_set", word_set("ws-etag"))
    r = await env.c.get(LIST, headers=env.memory())
    etag = r.headers["etag"]
    assert r.headers["cache-control"] == "private, no-cache"
    r = await env.c.get(LIST, headers={**env.memory(), "If-None-Match": etag})
    assert r.status_code == 304 and r.headers["etag"] == etag
    # другой фильтр с тем же составом — тот же ETag; новая версия набора — новый
    assert (await env.c.get(LIST, params={"audience": "kids"}, headers=env.memory())).headers["etag"] == etag
    v2 = await env.edit_published("word_set", "ws-etag", 1, {"order": 5})
    assert (await env.publish("word_set", "ws-etag", v2)).status_code == 200
    r = await env.c.get(LIST, headers={**env.memory(), "If-None-Match": etag})
    assert r.status_code == 200 and r.headers["etag"] != etag and r.json()["items"][0]["order"] == 5


async def test_word_set_detail(env) -> None:
    await _publish_three(env)
    r = await env.c.get(f"{LIST}/ws-verbs-a0", headers=env.memory())
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == DETAIL_FIELDS
    content.PublishedWordSet.model_validate(body)
    assert (body["set_id"], body["version"]) == ("ws-verbs-a0", 1) and body["payload"] == word_set(
        "ws-verbs-a0", order=1)
    etag = r.headers["etag"]
    row = await env.sql("SELECT payload_hash FROM content_versions WHERE kind = 'word_set' AND key = 'ws-verbs-a0'")
    assert etag == f'"1.{row[0]["payload_hash"]}"'
    r = await env.c.get(f"{LIST}/ws-verbs-a0", headers={**env.memory(), "If-None-Match": etag})
    assert r.status_code == 304
    # детский набор виден всем его аудиториям; взрослый детям — «нет такого»
    tb = env.learner(uuid.uuid4())
    assert (await env.c.get(f"{LIST}/ws-verbs-a0", params={"audience": "adults"}, headers=tb)).status_code == 200
    for path, headers, params in (
            ("ws-topic-work-a1", tb, {"audience": "kids"}),
            ("ws-topic-work-a1", env.learner(uuid.uuid4(), age_band="6-9"), {"audience": "adults"}),
            ("ws-missing", tb, {}), ("WS!bad", tb, {})):
        r = await env.c.get(f"{LIST}/{path}", params=params, headers=headers)
        assert r.status_code == 404 and r.json()["code"] == "WORD_SET_NOT_FOUND", path
    # черновик (не опубликован) не виден
    assert (await env.create("word_set", word_set("ws-draft-only"))).status_code == 201
    assert (await env.c.get(f"{LIST}/ws-draft-only", headers=tb)).status_code == 404


async def test_word_set_routes_callers(env) -> None:
    await env.published_new("word_set", word_set("ws-callers"))
    assert (await env.c.get(LIST)).status_code == 401
    for headers in (env.svc("lessons"), env.svc("assessment"), env.svc("learning-plan"), env.h(READER)):
        for path in (LIST, f"{LIST}/ws-callers"):
            r = await env.c.get(path, headers=headers)
            assert r.status_code == 403, (path, r.text)
    # версии набора с ключами — memory (как остальные виды; детям — только детские наборы), lessons, assessment
    for caller in ("memory", "lessons", "assessment"):
        r = await env.c.get("/internal/v1/versions/word_set/ws-callers/1", headers=env.svc(caller))
        assert r.status_code == 200 and r.json()["payload"]["set_id"] == "ws-callers", caller
    await env.published_new("word_set", word_set("ws-adults-only", audience=["adults"]))
    r = await env.c.get("/internal/v1/versions/word_set/ws-adults-only/1", params={"audience": "kids"},
                        headers=env.memory())
    assert r.status_code == 404
    r = await env.c.get("/internal/v1/versions/word_set/ws-adults-only", headers=env.memory(age_band="6-9"))
    assert r.status_code == 404


def test_real_word_sets_serve_as_summaries() -> None:
    """Сид наборов (поток A) — карточки и опубликованная версия по формам content.ts (без БД)."""
    import json

    for p in json.loads((REAL_SEED / "word_sets.json").read_text(encoding="utf-8")):
        model = content.WordSetPayload.model_validate(p)
        summary = {"set_id": p["set_id"], "version": 1, "words_count": len(p["words"]),
                   **{f: p[f] for f in SUMMARY_FIELDS - {"set_id", "version", "words_count"}}}
        content.WordSetSummary.model_validate(summary)
        content.PublishedWordSet.model_validate({"set_id": p["set_id"], "version": 1,
                                                 "payload": model.model_dump(mode="json")})
