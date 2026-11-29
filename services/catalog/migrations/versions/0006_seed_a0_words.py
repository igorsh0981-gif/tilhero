"""seed: модуль A0 «Первые шаги» (навыки, сценарии, 8 уроков) первым в курсе и 24 набора слов (спринт 9, поток A)

Как 0003: данные — JSON методистов рядом с сидом спринта 3, публикация системным актёром seed через общий механизм
версий контента (`domain.seed.apply_seed`): весь набор проверяется как опубликованный вместе с уже опубликованным
контентом (схема, локализации, ссылки, графы сценариев с тестовым прогоном) и при ошибке миграция падает со списком.
- `migrations/seed/a0/*.json` — skills, scenarios, lessons, modules (форматы content.ts). Нет каталога `a0/` —
  ничего не загружается (тесты со своим маленьким сидом).
- Курс модуля `m0-start` получает новую версию: `m0-start` первым в `module_ids`, остальной порядок — как в
  опубликованной версии (прежняя → archived, событие catalog.version.published.v1).
- `migrations/seed/word_sets.json` — наборы слов, вид `word_set` (INTERNAL_API §1.1). Ограничение вида в БД
  дополняется `word_set` здесь, до публикации (отдельная миграция CHECK потоку B не нужна). Сами наборы публикуются,
  только если вид `word_set` уже есть в коде catalog (content.py и domain/seed.py, поток B); иначе — пропуск с
  предупреждением в журнал миграции.
- Словарь курса: статьи course из ключевых слов уроков A0 (и из наборов слов, если их строит glossary_build), как при
  публикации; события catalog.glossary.changed.v1 — в outbox (memory сбрасывает кеш переводов по формам).
- Повтор с тем же содержимым ничего не меняет.

Откат (владелец схемы): версии сида A0 и все наборы слов удаляются (вместе с прогонами сценариев и указателями),
курс возвращается к прежней опубликованной версии, ссылки словаря на них снимаются (статьи course только из них —
удаляются), ограничение вида — без `word_set`. Статьи ИИ, заменённые статьями уроков A0, не восстанавливаются.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-29
"""
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg
from sqlalchemy.engine import Connection

from tilhero_catalog.content import KEY_FIELDS
from tilhero_catalog.domain.common import GLOSSARY_CHANGED, PRODUCER, iso_z, local_today, utcnow
from tilhero_catalog.domain.glossary_build import Change, build_for_version
from tilhero_catalog.domain.seed import apply_seed, load_seed_dir
from tilhero_catalog.settings import Settings, get_settings
from tilhero_common.messaging import make_envelope

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

SEED_DIR = Path(__file__).resolve().parents[1] / "seed"
A0_DIR = "a0"
WORD_SETS_FILE = "word_sets.json"
FIRST_MODULE = "m0-start"
NOTE = "Сид спринта 9: модуль A0 и наборы слов (проверено: сид — нужна вычитка UZ носителем)"
REASON = "Сид спринта 9: модуль A0 «Первые шаги» и наборы слов"
OLD_KINDS = ("'course', 'skill', 'module', 'lesson', 'rubric', 'scenario', 'media_asset', 'media_exercise', "
             "'reading'")
NEW_KINDS = OLD_KINDS + ", 'word_set'"

log = logging.getLogger("alembic.runtime.migration")

Entry = tuple[str, dict[str, Any]]

_outbox = sa.table("outbox", sa.column("id", pg.UUID(as_uuid=False)), sa.column("event_type", sa.String),
                   sa.column("envelope", pg.JSONB))


def _settings() -> Settings:
    config = op.get_context().config
    settings = config.attributes.get("settings") if config is not None else None
    return settings if isinstance(settings, Settings) else get_settings()


def _kinds(kinds: str) -> None:
    for table in ("content_versions", "content_pointers"):
        op.drop_constraint(f"ck_{table}_kind", table, type_="check")
        op.create_check_constraint(f"ck_{table}_kind", table, f"kind IN ({kinds})")


def load_word_sets(seed_dir: Path) -> list[Entry]:
    path = seed_dir / WORD_SETS_FILE
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return [("word_set", obj) for obj in (data if isinstance(data, list) else [data])]


def course_with_first_module(conn: Connection, course_id: str) -> dict[str, Any] | None:
    """Опубликованное тело курса с `m0-start` первым в module_ids (None — курс не опубликован)."""
    row = conn.execute(sa.text(
        "SELECT v.payload FROM content_versions v JOIN content_pointers p ON p.kind = v.kind AND p.key = v.key "
        "AND p.published_version = v.version WHERE v.kind = 'course' AND v.key = :c"), {"c": course_id}).first()
    if row is None:
        return None
    payload = dict(row.payload)
    payload["module_ids"] = [FIRST_MODULE, *(m for m in payload.get("module_ids") or [] if m != FIRST_MODULE)]
    return payload


def _emit_glossary(conn: Connection, changes: list[Change], at: datetime) -> None:
    """catalog.glossary.changed.v1 в outbox (как emit_changes в рантайме): не больше 8 форм в событии."""
    for c in changes:
        forms = list(dict.fromkeys(c.forms)) or [""]
        for i in range(0, len(forms), 8):
            env = make_envelope(GLOSSARY_CHANGED, {
                "pair_id": c.pair_id, "entry_id": c.entry_id, "forms": [f for f in forms[i:i + 8] if f],
                "change": c.change, "occurred_at": iso_z(at),
            }, producer=PRODUCER)
            conn.execute(_outbox.insert().values(id=env.event_id, event_type=env.event_type,
                                                 envelope=env.model_dump(mode="json")))


def upgrade() -> None:
    _kinds(NEW_KINDS)
    settings = _settings()
    seed_dir = Path(settings.seed_dir) if settings.seed_dir else SEED_DIR
    entries = load_seed_dir(seed_dir / A0_DIR)
    words = load_word_sets(seed_dir)
    if words and "word_set" not in KEY_FIELDS:
        log.warning("0006: вид word_set ещё не поддерживается catalog — %d наборов слов не опубликованы", len(words))
        words = []
    if not entries and not words:
        return
    conn = op.get_bind()
    now = utcnow()
    course_ids = sorted({str(p["course_id"]) for kind, p in entries
                         if kind == "module" and p.get(KEY_FIELDS["module"]) == FIRST_MODULE})
    for course_id in course_ids:
        course = course_with_first_module(conn, course_id)
        if course is not None:
            entries.append(("course", course))
    changes: list[Change] = []

    def glossary(kind: str, key: str, version: int, payload: dict[str, Any]) -> None:
        changes.extend(build_for_version(conn, kind, key, version, payload, by=None, now=now, reason=REASON))

    today = local_today(settings.timezone, now)
    for batch in (entries, words):
        if batch:
            apply_seed(conn, batch, today=today, external_sources=settings.media_external_sources, now=now,
                       note=NOTE, reason=REASON, on_published=glossary)
    _emit_glossary(conn, changes, now)


# ---------------------------------------------------------------- откат


def _drop_glossary_refs(conn: Connection, refs: set[tuple[str, str]]) -> None:
    """Снимает ссылки словаря на эти ключи контента; статьи course без ссылок удаляются с формами и историей."""
    if not refs:
        return
    kinds = sorted({k for k, _ in refs})
    rows = conn.execute(sa.text(
        "SELECT entry_id, source, refs FROM glossary_entries e WHERE EXISTS (SELECT 1 FROM "
        "jsonb_array_elements(e.refs) r WHERE r->>'kind' = ANY(:kinds))"), {"kinds": kinds}).all()
    doomed: list[Any] = []
    for row in rows:
        kept = [r for r in row.refs if (r.get("kind"), r.get("key")) not in refs]
        if len(kept) == len(row.refs):
            continue
        if row.source == "course" and not kept:
            doomed.append(row.entry_id)
        else:
            conn.execute(sa.text("UPDATE glossary_entries SET refs = CAST(:refs AS jsonb) WHERE entry_id = :e"),
                         {"refs": json.dumps(kept), "e": row.entry_id})
    if doomed:
        conn.execute(sa.text("ALTER TABLE glossary_history DISABLE TRIGGER glossary_history_append_only"))
        conn.execute(sa.text("DELETE FROM glossary_history WHERE entry_id = ANY(:ids)"), {"ids": doomed})
        conn.execute(sa.text("ALTER TABLE glossary_history ENABLE TRIGGER glossary_history_append_only"))
        conn.execute(sa.text("DELETE FROM glossary_forms WHERE entry_id = ANY(:ids)"), {"ids": doomed})
        conn.execute(sa.text("DELETE FROM glossary_entries WHERE entry_id = ANY(:ids)"), {"ids": doomed})


def _restore_courses(conn: Connection) -> None:
    """Курс, опубликованный этой миграцией, — назад к прежней версии: версия сида удаляется, прежняя archived →
    published, указатель на неё (триггер неизменяемости снят вызывающим)."""
    rows = conn.execute(sa.text(
        "SELECT p.key, p.previous_version FROM content_pointers p JOIN content_versions v ON v.kind = p.kind "
        "AND v.key = p.key AND v.version = p.published_version WHERE p.kind = 'course' AND v.review_note = :n"),
        {"n": NOTE}).all()
    conn.execute(sa.text("DELETE FROM content_versions WHERE kind = 'course' AND review_note = :n"), {"n": NOTE})
    for row in rows:
        if row.previous_version is None:
            conn.execute(sa.text("DELETE FROM content_pointers WHERE kind = 'course' AND key = :k"), {"k": row.key})
            continue
        conn.execute(sa.text("UPDATE content_versions SET status = 'published', archived_at = NULL "
                             "WHERE kind = 'course' AND key = :k AND version = :v"),
                     {"k": row.key, "v": row.previous_version})
        conn.execute(sa.text("UPDATE content_pointers SET published_version = :v, previous_version = NULL, "
                             "updated_at = now() WHERE kind = 'course' AND key = :k"),
                     {"k": row.key, "v": row.previous_version})


def downgrade() -> None:
    conn = op.get_bind()
    seeded = {(str(r.kind), str(r.key)) for r in conn.execute(sa.text(
        "SELECT DISTINCT kind, key FROM content_versions WHERE review_note = :n AND kind <> 'course'"),
        {"n": NOTE}).all()}
    seeded |= {("word_set", str(k)) for k in conn.execute(sa.text(
        "SELECT DISTINCT key FROM content_versions WHERE kind = 'word_set'")).scalars().all()}
    _drop_glossary_refs(conn, seeded)
    conn.execute(sa.text("ALTER TABLE content_versions DISABLE TRIGGER content_versions_guard"))
    conn.execute(sa.text("ALTER TABLE scenario_test_runs DISABLE TRIGGER scenario_test_runs_append_only"))
    _restore_courses(conn)
    scenarios = sorted(key for kind, key in seeded if kind == "scenario")
    if scenarios:
        conn.execute(sa.text("DELETE FROM scenario_test_runs WHERE key = ANY(:keys)"), {"keys": scenarios})
    for kind in sorted({k for k, _ in seeded}):
        keys = sorted(key for k, key in seeded if k == kind)
        conn.execute(sa.text("DELETE FROM content_versions WHERE kind = :k AND key = ANY(:keys)"),
                     {"k": kind, "keys": keys})
        conn.execute(sa.text("DELETE FROM content_pointers WHERE kind = :k AND key = ANY(:keys)"),
                     {"k": kind, "keys": keys})
    conn.execute(sa.text("ALTER TABLE scenario_test_runs ENABLE TRIGGER scenario_test_runs_append_only"))
    conn.execute(sa.text("ALTER TABLE content_versions ENABLE TRIGGER content_versions_guard"))
    _kinds(OLD_KINDS)
