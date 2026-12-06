"""Модели = миграции; миграции под ролью-владельцем, сервис — под своей ролью без DDL; неизменяемость опубликованного
на уровне БД (триггер, AT-26); полный сид методистов (migrations/seed) загружается миграциями 0003, 0005 и 0006
(модуль A0 первым в курсе — новая версия курса, наборы слов) как опубликованный."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import asyncpg
import httpx
import pytest
from alembic import command
from alembic.config import Config
from catalog_kit import CONTENT_MANAGER, PUBLISHER, REVIEWER, RIGHTS, migration_seed_dir, skill
from conftest import SERVICE_DIR, make_settings
from sqlalchemy.engine import make_url

from tilhero_catalog.content import KEY_FIELDS, PAYLOAD_MODELS
from tilhero_catalog.domain.common import SEED_ACTOR_ID
from tilhero_catalog.domain.seed import (
    SeedInvalid,
    apply_seed,
    lang_entries,
    load_lang_seed,
    load_readings,
    load_seed_dir,
    load_zh_seed,
    missing_seed_parts,
    zh_entries,
)
from tilhero_catalog.domain.text import forms_of, normalize_form
from tilhero_catalog.main import build_app
from tilhero_catalog.models import Base
from tilhero_common.app import Runtime
from tilhero_common.db import make_engine
from tilhero_common.messaging import Envelope, InMemoryBus, make_envelope, messaging_metadata
from tilhero_common.testing import (
    assert_event_conforms,
    ddl_allowed_for,
    internal_headers,
    migrate,
    migrated_under_roles,
    schema_drift,
)

TABLES = ("languages", "language_pairs", "content_versions", "content_pointers", "scenario_test_runs", "media_blobs",
          "media_requests", "deleted_users", "glossary_entries", "glossary_forms", "glossary_history", "outbox",
          "inbox")
REAL_SEED = Path(SERVICE_DIR) / "migrations" / "seed"
A0_SEED = REAL_SEED / "a0"  # модуль A0 «Первые шаги» — миграция 0006 (спринт 9)
NOW = datetime(2026, 11, 19, 6, tzinfo=UTC)


def _word_sets() -> list[tuple[str, dict[str, Any]]]:
    """Наборы слов сида (0006) публикуются, когда вид word_set есть в catalog (поток B спринта 9)."""
    if "word_set" not in PAYLOAD_MODELS:
        return []
    return [("word_set", p) for p in json.loads((REAL_SEED / "word_sets.json").read_text(encoding="utf-8"))]


def _zh_seed() -> list[tuple[str, dict[str, Any]]]:
    """Спринт 10: что публикует 0008 из seed/zh (курс zh-core с модулями, которые уже есть; нет сида — пусто)."""
    return zh_entries(load_zh_seed(REAL_SEED))


UZ_STREAMS = ("a0_a1", "a2", "b1")


def _uz_state() -> tuple[bool, bool]:
    """Спринт 11: (каталог seed/uz есть, сид полный) — 0010 публикует только полный сид, на неполном падает."""
    seed = load_lang_seed(REAL_SEED, "uz")
    return seed.present, seed.present and not missing_seed_parts(REAL_SEED, seed, UZ_STREAMS)


def _uz_seed() -> list[tuple[str, dict[str, Any]]]:
    """Что публикует 0010 из seed/uz: полный сид — всё (курс uz-core), иначе ничего."""
    return lang_entries(load_lang_seed(REAL_SEED, "uz")) if _uz_state()[1] else []


def _all_seed() -> list[tuple[str, dict[str, Any]]]:
    """Сид методистов по миграциям: 0003 (спринт 3), 0005 (тексты), 0006 (модуль A0, наборы слов), 0008 (китайский,
    спринт 10), 0010 (узбекский, спринт 11 — только полный). Курс en-core публикуется дважды: v1 — 0003, v2 — 0006
    (m0-start первым)."""
    return (load_seed_dir(REAL_SEED) + load_readings(REAL_SEED) + load_seed_dir(A0_SEED) + _word_sets() + _zh_seed()
            + _uz_seed())


def _course_v2() -> dict[str, Any]:
    course = next(dict(p) for kind, p in load_seed_dir(REAL_SEED) if kind == "course")
    course["module_ids"] = ["m0-start", *course["module_ids"]]
    return course


def _pg(url: str) -> str:
    return make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)


async def _fetch(url: str, schema: str, query: str, *args: Any) -> list[asyncpg.Record]:
    conn = await asyncpg.connect(_pg(url), server_settings={"search_path": schema})
    try:
        return await conn.fetch(query, *args)
    finally:
        await conn.close()


async def _execute(url: str, schema: str, query: str, *args: Any) -> None:
    conn = await asyncpg.connect(_pg(url), server_settings={"search_path": schema})
    try:
        await conn.execute(query, *args)
    finally:
        await conn.close()


@pytest.fixture
async def roles_env(tmp_path: Path):
    """Миграции под владельцем (полный сид методистов), рантайм — под ролью сервиса."""
    seed_dir = migration_seed_dir(tmp_path)

    def make(**kw: Any):
        return make_settings(seed_dir=seed_dir, **kw)

    async with migrated_under_roles(SERVICE_DIR, make, "catalog_roles") as (settings, roles):
        yield settings, roles


async def test_models_match_migrations_and_runtime_role_has_no_ddl(roles_env) -> None:
    _, roles = roles_env
    assert await schema_drift(roles.runtime_url, roles.schema, [Base.metadata, messaging_metadata]) == []
    for table in TABLES:
        assert await ddl_allowed_for(roles.runtime_url, roles.schema, table) == [], table


async def test_real_seed_loaded_as_published(roles_env) -> None:
    """Сид методистов: все записи — опубликованные v1 автора seed (курс — v2 от 0006, v1 в архиве), локализации
    «проверено: сид», права медиа подтверждены, у сценариев зелёный прогон; аудит content.published от system и
    события — в outbox (0006 — ещё изменения словаря из ключевых слов уроков A0)."""
    _, roles = roles_env
    entries = _all_seed()
    expected = Counter(kind for kind, _ in entries)
    zh = 1 if _zh_seed() else 0  # курс zh-core (0008) — v1
    uz = 1 if _uz_seed() else 0  # курс uz-core (0010) — v1
    assert expected["course"] == 1 + zh + uz and expected["scenario"] >= 20 and expected["media_asset"] >= 1
    published = sum(expected.values()) + 1  # курс en-core: v1 (0003) и v2 (0006)
    rows = await _fetch(roles.runtime_url, roles.schema,
                        "SELECT kind, key, version, status, author_id, reviewer_id, published_by, locale_checks, "
                        "rights_approved_by FROM content_versions")
    assert Counter(r["kind"] for r in rows) == expected + Counter({"course": 1})
    for r in rows:
        course_v1 = r["kind"] == "course" and r["key"] == "en-core" and r["version"] == 1
        version = 2 if r["kind"] == "course" and r["key"] == "en-core" and not course_v1 else 1
        assert (r["version"], r["status"], r["author_id"], r["reviewer_id"], r["published_by"]) == (
            version, "archived" if course_v1 else "published", SEED_ACTOR_ID, SEED_ACTOR_ID, SEED_ACTOR_ID)
        assert json.loads(r["locale_checks"]) == {"ru": "checked", "uz": "checked"}
        assert (r["rights_approved_by"] == SEED_ACTOR_ID) == (r["kind"] == "media_asset")
    pointers = await _fetch(roles.runtime_url, roles.schema,
                            "SELECT published_version AS v, count(*) AS n FROM content_pointers GROUP BY 1")
    assert {r["v"]: r["n"] for r in pointers} == {1: sum(expected.values()) - 1, 2: 1}
    runs = await _fetch(roles.runtime_url, roles.schema, "SELECT ok FROM scenario_test_runs")
    assert len(runs) == expected["scenario"] and all(r["ok"] for r in runs)
    outbox = await _fetch(roles.runtime_url, roles.schema, "SELECT envelope FROM outbox")
    envelopes = [Envelope.model_validate(json.loads(r["envelope"])) for r in outbox]
    by_type = Counter(e.event_type for e in envelopes)
    assert by_type.pop("catalog.glossary.changed.v1", 0) > 0
    assert by_type == {"catalog.version.published.v1": published, "admin.audit.recorded.v1": published}
    for e in envelopes:
        assert_event_conforms(e)
        if e.event_type == "admin.audit.recorded.v1":
            assert e.payload["actor_type"] == "system" and e.payload["action"] == "content.published"
            assert e.payload["actor_id"] == SEED_ACTOR_ID


async def test_real_seed_serves_learners(roles_env) -> None:
    settings, _ = roles_env
    app = build_app(settings, Runtime(settings, bus=InMemoryBus()))
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://catalog") as c:
        snap = await c.get("/internal/v1/courses/en-core/snapshot",
                           headers=internal_headers(settings, issuer="learning-plan"))
        assert snap.status_code == 200
        body = snap.json()
        entries = load_seed_dir(REAL_SEED) + load_seed_dir(A0_SEED)
        counts = Counter(kind for kind, _ in entries)
        assert len(body["modules"]) == counts["module"] and len(body["lessons"]) == counts["lesson"]
        assert body["modules"][0]["module_id"] == "m0-start"
        assert len(body["skills"]) == counts["skill"]
        assert '"answer"' not in snap.text and "control_items" not in body["lessons"][0]
        tb = internal_headers(settings, issuer="telegram-bff", subject=str(uuid.uuid4()))
        kids = (await c.get("/internal/v1/scenarios", params={"audience": "kids", "limit": 100}, headers=tb)).json()
        adults = (await c.get("/internal/v1/scenarios", params={"audience": "adults", "limit": 100},
                              headers=tb)).json()
        kid_ids = {p["scenario_id"] for k, p in entries if k == "scenario" and "kids" in p["audience"]}
        assert {i["scenario_id"] for i in kids["items"]} == kid_ids
        assert len(adults["items"]) == sum(1 for k, p in entries if k == "scenario" and "adults" in p["audience"])
        media = (await c.get("/internal/v1/media", params={"audience": "adults", "limit": 100}, headers=tb)).json()
        assert len(media["items"]) == counts["media_asset"]


async def test_runtime_role_flows_and_db_immutability(roles_env) -> None:
    """Под ролью сервиса работают публикация, откат, tick и заявки; опубликованное в БД не меняется (триггер)."""
    settings, roles = roles_env
    bus = InMemoryBus()
    app = build_app(settings, Runtime(settings, bus=bus))
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://catalog") as c:
        def staff(actor):
            return internal_headers(settings, issuer="admin-bff", actor=actor)

        r = await c.post("/admin/v1/content/skill", json={"payload": skill("en.func.roles")},
                         headers=staff(CONTENT_MANAGER))
        assert r.status_code == 201, r.text
        base = "/admin/v1/content/skill/en.func.roles/versions/1"
        assert (await c.post(f"{base}/submit", headers=staff(CONTENT_MANAGER))).status_code == 200
        review = {"decision": "approve", "note": "Проверено", "locale_checks": {"ru": "checked", "uz": "checked"}}
        assert (await c.post(f"{base}/review", json=review, headers=staff(REVIEWER))).status_code == 200
        r = await c.post(f"{base}/publish", json={"reason": "Роли"}, headers=staff(PUBLISHER))
        assert r.status_code == 200, r.text
        tick = await c.post("/internal/v1/catalog:tick",
                            headers={"Authorization": f"Bearer {settings.scheduler_token.get_secret_value()}"})
        assert tick.status_code == 200
        learner = uuid.uuid4()
        req = await c.post("/internal/v1/media/requests", json={"kind": "song", "title": "Песня"},
                           headers=internal_headers(settings, issuer="telegram-bff", subject=str(learner)))
        assert req.status_code == 201, req.text
        event = make_envelope("user.deletion.requested.v1",
                              {"user_id": str(learner), "request_id": str(uuid.uuid4()),
                               "requested_at": "2026-11-19T06:00:00Z"}, producer="identity-consent")
        await bus.publish(event)
        assert not bus.dlq
        rid = req.json()["request_id"]
        assert (await _fetch(roles.runtime_url, roles.schema,
                             "SELECT user_id FROM media_requests WHERE request_id = $1", uuid.UUID(rid)))[0][0] is None
        assert RIGHTS.id

    rt, schema = roles.runtime_url, roles.schema
    forbidden = [
        "UPDATE content_versions SET payload = '{}'::jsonb WHERE status = 'published' AND key = 'en.func.roles'",
        "UPDATE content_versions SET status = 'draft' WHERE status = 'published' AND key = 'en.func.roles'",
        "UPDATE content_versions SET locale_checks = '{}'::jsonb WHERE status = 'published'",
        "UPDATE content_versions SET review_note = 'x' WHERE status = 'published'",
        "UPDATE content_versions SET key = 'x-x' WHERE status = 'published'",
        "DELETE FROM content_versions WHERE status = 'published'",
        "UPDATE scenario_test_runs SET ok = false",
        "DELETE FROM scenario_test_runs",
        "TRUNCATE content_versions",
    ]
    for stmt in forbidden:
        with pytest.raises(asyncpg.PostgresError):
            await _execute(rt, schema, stmt)
    # то же под владельцем схемы: триггер действует и для него (снять можно только DDL — в миграции)
    for stmt in forbidden[:6]:
        with pytest.raises(asyncpg.PostgresError):
            await _execute(roles.owner_url, schema, stmt)
    still = await _fetch(rt, schema, "SELECT status, payload FROM content_versions WHERE key = 'en.func.roles'")
    assert still[0]["status"] == "published" and json.loads(still[0]["payload"])["skill_id"] == "en.func.roles"
    # допустимые переходы проходят и в обход API (published → archived)
    await _execute(rt, schema, "UPDATE content_versions SET status = 'archived', archived_at = now() "
                               "WHERE key = 'en.func.roles'")


async def test_seed_migration_is_reversible_and_idempotent(roles_env, tmp_path: Path) -> None:
    _, roles = roles_env
    owner = make_settings(database_url=roles.owner_url, db_schema=roles.schema,
                          seed_dir=migration_seed_dir(tmp_path))
    cfg = Config(str(Path(SERVICE_DIR) / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(SERVICE_DIR) / "migrations"))
    cfg.attributes["settings"] = owner
    await asyncio.to_thread(command.downgrade, cfg, "0002")
    left = await _fetch(roles.owner_url, roles.schema, "SELECT count(*) AS n FROM content_versions")
    assert left[0]["n"] == 0
    await migrate(SERVICE_DIR, owner)
    again = await _fetch(roles.owner_url, roles.schema, "SELECT count(*) AS n FROM content_versions")
    assert again[0]["n"] == len(_all_seed()) + 1  # курс v2 — 0006
    # повтор загрузки того же сида (курс — в порядке 0006: m0-start первым) — без изменений
    same = [e for e in load_seed_dir(REAL_SEED) if e[0] != "course"] + load_seed_dir(A0_SEED) + [
        ("course", _course_v2())]
    engine = make_engine(roles.owner_url, roles.schema, pool_size=1)
    try:
        async with engine.begin() as conn:
            result = await conn.run_sync(lambda sync: apply_seed(
                sync, same, today=date(2026, 11, 19), external_sources=False,
                now=NOW))
        assert result == {"published": 0, "skipped": len(same)}
        # невалидный сид — миграция падает со списком ошибок, ничего не пишет
        bad = [(kind, dict(p)) for kind, p in load_seed_dir(REAL_SEED) if kind == "lesson"][:1]
        bad[0][1]["control_items"] = []
        bad[0][1][KEY_FIELDS["lesson"]] = "l-broken"
        with pytest.raises(SeedInvalid) as exc:
            async with engine.begin() as conn:
                await conn.run_sync(lambda sync: apply_seed(
                    sync, bad, today=date(2026, 11, 19), external_sources=False,
                    now=NOW))
        assert "NO_CONTROL_ITEMS" in str(exc.value)
    finally:
        await engine.dispose()


async def test_real_seed_glossary_built_and_readings_served(roles_env) -> None:
    """Миграции 0004/0005/0006 на сиде методистов: статьи course из ключевых слов уроков, фраз медиа и глоссариев
    текстов, формы уникальны в паре, у каждой статьи course есть место в контенте; 0004/0005 событий словаря не
    публикуют (кешей переводов ещё не было), 0006 — только о статьях из сида A0; тексты для чтения (если сид G уже
    есть) видны ученику по аудитории."""
    settings, roles = roles_env
    stats = await _fetch(roles.runtime_url, roles.schema,
                         "SELECT source, count(*) AS n, min(jsonb_array_length(refs)) AS min_refs "
                         "FROM glossary_entries GROUP BY source")
    assert [(r["source"], r["min_refs"] >= 1) for r in stats] == [("course", True)]
    assert stats[0]["n"] >= 200
    forms = await _fetch(roles.runtime_url, roles.schema,
                         "SELECT count(*) AS n, count(DISTINCT (pair_id, form_key)) AS d FROM glossary_forms")
    assert forms[0]["n"] == forms[0]["d"] > stats[0]["n"] - 1
    kinds = await _fetch(roles.runtime_url, roles.schema,
                         "SELECT DISTINCT r->>'kind' AS kind FROM glossary_entries, jsonb_array_elements(refs) r")
    readings = load_readings(REAL_SEED)
    expected_kinds = {"lesson", "media_asset"} | ({"reading"} if readings else set())
    assert expected_kinds <= {r["kind"] for r in kinds} <= expected_kinds | {"word_set"}
    a0_forms = {normalize_form(f) for kind, p in load_seed_dir(A0_SEED) if kind == "lesson"
                for kw in p["key_words"] for f in forms_of(kw["en"])}
    a0_forms |= {normalize_form(f) for _, p in _word_sets() for w in p["words"] for f in [w["en"], *w["forms"]]}
    # спринт 10: 0008 — статьи пары ru-zh из уроков и наборов китайского сида (формы — по правилам zh)
    zh_texts = [kw["en"] for kind, p in _zh_seed() if kind == "lesson" for kw in p["key_words"]]
    zh_texts += [w["en"] for kind, p in _zh_seed() if kind == "word_set" for w in p["words"]]
    a0_forms |= {f for text in zh_texts for f in forms_of(text, "zh")}
    outbox = await _fetch(roles.runtime_url, roles.schema,
                          "SELECT envelope FROM outbox WHERE event_type = 'catalog.glossary.changed.v1'")
    events = [json.loads(r["envelope"])["payload"] for r in outbox]
    # спринт 11: 0010 публикует полный сид узбекского — события статей пары ru-uz (их формы и статьи проверяет
    # test_catalog_seed_uz.py); здесь — только пары английского и китайского сида
    ours = [p for p in events if p["pair_id"] != "ru-uz"]
    assert ours and all(set(p["forms"]) <= a0_forms for p in ours)
    history = await _fetch(roles.runtime_url, roles.schema,
                           "SELECT count(*) AS n FROM glossary_history WHERE action = 'created' AND by IS NULL")
    assert history[0]["n"] == stats[0]["n"]
    if not readings:
        return
    app = build_app(settings, Runtime(settings, bus=InMemoryBus()))
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://catalog") as c:
        tb = internal_headers(settings, issuer="telegram-bff", subject=str(uuid.uuid4()))
        for audience in ("adults", "kids"):
            r = await c.get("/internal/v1/readings", params={"audience": audience, "limit": 100}, headers=tb)
            expected = {p["reading_id"] for _, p in readings if audience in p["audience"]}
            assert {i["reading_id"] for i in r.json()["items"]} == expected
        first = readings[0][1]
        sentence = first["paragraphs"][0]["sentences"][0]
        word = first["glossary"][0]["en"]
        mem = internal_headers(settings, issuer="memory", subject=str(uuid.uuid4()))
        r = await c.post("/internal/v1/glossary/lookup", json={
            "pair_id": "ru-en", "text": word,
            "content_ref": {"kind": "reading", "key": first["reading_id"], "version": 1}}, headers=mem)
        assert r.status_code == 200, r.text
        assert r.json()["entry"] is not None and sentence["s_id"]


async def test_readings_seed_migration_downgrade(roles_env, tmp_path: Path) -> None:
    """Откат 0005: тексты сида и статьи словаря, построенные только из них, удаляются; статьи уроков и медиа
    остаются (ссылки на тексты сняты); повторный подъём восстанавливает то же."""
    _, roles = roles_env
    if not load_readings(REAL_SEED):
        pytest.skip("migrations/seed/readings.json ещё нет")
    owner = make_settings(database_url=roles.owner_url, db_schema=roles.schema,
                          seed_dir=migration_seed_dir(tmp_path))
    cfg = Config(str(Path(SERVICE_DIR) / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(SERVICE_DIR) / "migrations"))
    cfg.attributes["settings"] = owner
    count_sql = ("SELECT (SELECT count(*) FROM glossary_entries) AS entries, "
                 "(SELECT count(*) FROM glossary_forms) AS forms, "
                 "(SELECT count(*) FROM content_versions WHERE kind = 'reading') AS readings, "
                 "(SELECT count(*) FROM glossary_entries WHERE refs @> '[{\"kind\": \"reading\"}]') AS with_reading")
    before = (await _fetch(roles.owner_url, roles.schema, count_sql))[0]
    assert before["readings"] == len(load_readings(REAL_SEED)) and before["with_reading"] > 0
    await asyncio.to_thread(command.downgrade, cfg, "0004")
    down = (await _fetch(roles.owner_url, roles.schema, count_sql))[0]
    assert down["readings"] == 0 and down["with_reading"] == 0 and down["entries"] < before["entries"]
    await migrate(SERVICE_DIR, owner)
    again = (await _fetch(roles.owner_url, roles.schema, count_sql))[0]
    assert dict(again) == dict(before)


async def test_runtime_role_glossary_flows(roles_env) -> None:
    """Под ролью сервиса: статья методиста, перевод ИИ, публикация урока со статьями course (идентификаторы seq,
    история); история словаря неизменяема и для владельца схемы."""
    from catalog_kit import GLOSSARIST, lesson

    settings, roles = roles_env
    app = build_app(settings, Runtime(settings, bus=InMemoryBus()))
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://catalog") as c:
        def staff(actor):
            return internal_headers(settings, issuer="admin-bff", actor=actor)

        gloss = {"ru": "закладка", "uz": "xatcho‘p"}
        r = await c.post("/admin/v1/glossary", json={"pair_id": "ru-en", "lemma": "bookmark", "forms": ["bookmark"],
                                                     "part_of_speech": "noun", "gloss": gloss, "example_en": None,
                                                     "reason": None}, headers=staff(GLOSSARIST))
        assert r.status_code == 422  # ‘ вместо ʻ — LOCALE_SCRIPT
        gloss["uz"] = "xatchoʻp"
        r = await c.post("/admin/v1/glossary", json={"pair_id": "ru-en", "lemma": "bookmark", "forms": ["bookmark"],
                                                     "part_of_speech": "noun", "gloss": gloss, "example_en": None,
                                                     "reason": None}, headers=staff(GLOSSARIST))
        assert r.status_code == 201, r.text
        p = lesson("l-roles-glossary")
        p["key_words"][0] = {"en": "bookmark", "gloss": gloss, "example_en": "A bookmark, please."}
        p["key_words"][1] = {"en": "notebook", "gloss": {"ru": "тетрадь", "uz": "daftar"},
                             "example_en": "My notebook is blue."}
        r = await c.post("/admin/v1/content/lesson", json={"payload": p}, headers=staff(CONTENT_MANAGER))
        assert r.status_code == 201, r.text
        base = "/admin/v1/content/lesson/l-roles-glossary/versions/1"
        assert (await c.post(f"{base}/submit", headers=staff(CONTENT_MANAGER))).status_code == 200
        review = {"decision": "approve", "note": "Проверено", "locale_checks": {"ru": "checked", "uz": "checked"}}
        assert (await c.post(f"{base}/review", json=review, headers=staff(REVIEWER))).status_code == 200
        r = await c.post(f"{base}/publish", json={"reason": "Урок"}, headers=staff(PUBLISHER))
        assert r.status_code == 200, r.text
    rows = await _fetch(roles.runtime_url, roles.schema,
                        "SELECT source, refs FROM glossary_entries WHERE forms @> '[\"notebook\"]' "
                        "OR forms @> '[\"bookmark\"]' ORDER BY source")
    assert [r["source"] for r in rows] == ["course", "methodist"]
    for stmt in ("UPDATE glossary_history SET reason = 'x'", "DELETE FROM glossary_history"):
        for url in (roles.runtime_url, roles.owner_url):
            with pytest.raises(asyncpg.PostgresError):
                await _execute(url, roles.schema, stmt)
