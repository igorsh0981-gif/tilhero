"""Сид контента (миграция данных 0003, PLAN «Решения»): JSON методистов → опубликованные версии.

Файлы `migrations/seed/` (формат — content.ts): `course.json`, `skills.json`, `modules.json`, `lessons.json`,
`rubrics.json`, `scenarios.json`, `media.json`, `media_exercises.json` (допустимы и множественные/единственные
имена: courses.json, skill.json, media_assets.json…). В файле — объект или массив объектов; вместо файла может быть
каталог с тем же именем и файлами `*.json` внутри.

Весь набор проверяется **как опубликованный** (режим публикации, полная валидация: схема, локализации, ссылки на
сид и уже опубликованное, циклы предпосылок, графы сценариев, права медиа) — при любой ошибке миграция падает со
списком ошибок. Автор и проверяющий — системный seed-UUID; локализации — «проверено: сид» (нужна вычитка UZ
носителем — её можно отозвать новой версией); медиа — права подтверждены сидом; сценарии — тестовый прогон
сохраняется. Каждая публикация — аудит `content.published` от system и событие catalog.version.published.v1.
Повтор с тем же содержимым ничего не меняет; изменённое тело публикуется новой версией (прежняя → archived).

Спринт 10 — сид китайского (`seed/zh/`, миграция 0008): `zh/course.json` (курс zh-core) и каталоги потоков контента
`zh/<поток>/` (a0_a1, a2, b1 — modules, skills, lessons, scenarios, word_sets .json). `load_zh_seed` читает все
каталоги, какие есть; `zh_entries` — что публиковать: всё из каталогов и курс, у которого в `module_ids` оставлены
только модули, уже лежащие в сиде (порядок — как в course.json): так 0008 проходит и на частичном сиде (потоки
контента сдают модули по очереди), а полноту — все модули course.json — проверяет тест `test_catalog_seed_zh.py`.
Нет course.json или ни одного его модуля в сиде — публиковать нечего.

Спринт 11 — сид узбекского (`seed/uz/`, миграция 0010, INTERNAL_API §3.7): общий загрузчик языка `load_lang_seed` /
`lang_entries` (обобщение `load_zh_seed` / `zh_entries` — старые имена остаются: их импортирует 0008). Полноту сида
языка (course.json, каталоги потоков с файлами modules, skills, lessons, scenarios, word_sets, все модули курса)
проверяет `missing_seed_parts`: 0010 публикует пару ru-uz только по полному сиду. Проверка сида — с локалями контента
пар (`pair_locales`, К5: ru-uz — только RU).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Final

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg
from sqlalchemy.engine import Connection

from tilhero_catalog.content import COURSE_KINDS, KEY_FIELDS
from tilhero_catalog.domain.common import (
    AUDIT_EVENT,
    PRODUCER,
    SEED_ACTOR_ID,
    VERSION_PUBLISHED,
    audit_payload,
    iso_z,
    payload_hash,
    version_object_id,
)
from tilhero_catalog.domain.scenario_test import run_test
from tilhero_catalog.domain.validation import Issue, RefContext, check, normalized, parse_schema
from tilhero_common.messaging import make_envelope

FILE_KINDS: Final[dict[str, str]] = {
    "course": "course", "courses": "course",
    "skill": "skill", "skills": "skill",
    "module": "module", "modules": "module",
    "lesson": "lesson", "lessons": "lesson",
    "rubric": "rubric", "rubrics": "rubric",
    "scenario": "scenario", "scenarios": "scenario",
    "media": "media_asset", "media_asset": "media_asset", "media_assets": "media_asset",
    "media_exercise": "media_exercise", "media_exercises": "media_exercise",
}
# Тексты для чтения (спринт 5) — отдельной миграцией 0005 (вид reading появляется в 0004): `readings.json` или
# каталог `readings/` с *.json; 0003 их не читает.
READING_FILES: Final = ("readings", "reading")
# Наборы слов (спринт 9) — миграцией 0006 из `word_sets.json` (вид word_set появляется в 0006): в FILE_KINDS их нет,
# иначе 0003 читал бы их раньше, чем ограничение вида в БД их допускает.
# порядок публикации: зависимости раньше зависящих
PUBLISH_ORDER: Final = ("rubric", "skill", "scenario", "media_asset", "media_exercise", "lesson", "module", "course",
                        "reading", "word_set")
SEED_NOTE: Final = "Сид контента спринта 3 (проверено: сид — нужна вычитка UZ носителем)"
RIGHTS_NOTE: Final = "Авторский материал TilHero (сид)"
SEED_REASON: Final = "Сид контента спринта 3"
READINGS_NOTE: Final = "Сид текстов для чтения спринта 5 (проверено: сид — нужна вычитка UZ носителем)"
READINGS_REASON: Final = "Сид текстов для чтения спринта 5"
# публикация записи сида → (вид, ключ, версия, тело): построение словаря курса (миграция 0005)
OnPublished = Callable[[str, str, int, dict[str, Any]], None]
# спринт 10: сид китайского
ZH_DIR: Final = "zh"
ZH_COURSE_FILE: Final = "course.json"
WORD_SET_FILES: Final = ("word_sets", "word_set")
# спринт 11: сид языка — course.json и каталоги потоков с файлами (INTERNAL_API §3.7)
LANG_COURSE_FILE: Final = ZH_COURSE_FILE
STREAM_FILES: Final = ("modules", "skills", "lessons", "scenarios", "word_sets")


class SeedInvalid(RuntimeError):
    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        head = "\n".join(problems[:60])
        more = f"\n… ещё {len(problems) - 60}" if len(problems) > 60 else ""
        super().__init__(f"Сид контента не прошёл проверку ({len(problems)}):\n{head}{more}")


Entry = tuple[str, dict[str, Any]]


def _read(path: Path) -> list[Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else [data]


def load_seed_dir(directory: Path) -> list[Entry]:
    entries: list[Entry] = []
    if not directory.is_dir():
        return entries
    for item in sorted(directory.iterdir()):
        kind = FILE_KINDS.get(item.stem if item.is_file() else item.name)
        if kind is None:
            continue
        if item.is_file() and item.suffix == ".json":
            files = [item]
        elif item.is_dir():
            files = sorted(p for p in item.glob("*.json") if p.is_file())
        else:
            continue
        for path in files:
            entries.extend((kind, obj) for obj in _read(path))
    return entries


def load_word_sets(directory: Path) -> list[Entry]:
    """Наборы слов каталога: `word_sets.json` (массив WordSetPayload или один объект) или каталог `word_sets/`."""
    entries: list[Entry] = []
    for name in WORD_SET_FILES:
        path, folder = directory / f"{name}.json", directory / name
        files = [path] if path.is_file() else sorted(p for p in folder.glob("*.json") if p.is_file()) \
            if folder.is_dir() else []
        for file in files:
            entries.extend(("word_set", obj) for obj in _read(file))
    return entries


@dataclass
class LangSeed:
    """Сид языка как лежит на диске (`seed/<lang>/`): course.json (или None) и записи каталогов потоков."""

    course: dict[str, Any] | None = None
    entries: list[Entry] = field(default_factory=list)
    streams: list[str] = field(default_factory=list)
    lang: str = ZH_DIR
    present: bool = False  # каталог seed/<lang>/ есть

    def of_kind(self, kind: str) -> list[dict[str, Any]]:
        return [p for k, p in self.entries if k == kind]


ZhSeed = LangSeed  # имя спринта 10


def load_lang_seed(seed_dir: Path, lang: str) -> LangSeed:
    """`seed/<lang>/course.json` и все каталоги `seed/<lang>/*/` (модули, навыки, уроки, сценарии, наборы слов)."""
    out = LangSeed(lang=lang)
    root = seed_dir / lang
    if not root.is_dir():
        return out
    out.present = True
    course_path = root / LANG_COURSE_FILE
    if course_path.is_file():
        data = json.loads(course_path.read_text(encoding="utf-8"))
        out.course = data[0] if isinstance(data, list) and len(data) == 1 else data
    for sub in sorted(p for p in root.iterdir() if p.is_dir()):
        entries = load_seed_dir(sub) + load_word_sets(sub)
        if entries:
            out.streams.append(sub.name)
            out.entries.extend(entries)
    return out


def lang_entries(seed: LangSeed) -> list[Entry]:
    """Что публикует миграция сида языка: записи каталогов и курс с модулями, которые есть в сиде (порядок
    course.json). Нет course.json или ни одного его модуля — пусто."""
    if not isinstance(seed.course, dict):
        return []
    present = {str(p.get(KEY_FIELDS["module"])) for p in seed.of_kind("module")}
    course = dict(seed.course)
    module_ids = [m for m in course.get("module_ids") or [] if m in present]
    if not module_ids:
        return []
    course["module_ids"] = module_ids
    return [*seed.entries, ("course", course)]


def missing_seed_parts(seed_dir: Path, seed: LangSeed, streams: Iterable[str]) -> list[str]:
    """Спринт 11 (§3.7): чего не хватает полному сиду языка — `<lang>/course.json`, файлы потоков
    `<lang>/<поток>/{modules,skills,lessons,scenarios,word_sets}.json` (или каталог с тем же именем), модули
    course.json, которых нет в сиде. Пусто — сид полный."""
    root = seed_dir / seed.lang
    problems: list[str] = []
    if not (root / LANG_COURSE_FILE).is_file():
        problems.append(f"нет файла {seed.lang}/{LANG_COURSE_FILE}")
    for stream in streams:
        for name in STREAM_FILES:
            if not (root / stream / f"{name}.json").is_file() and not (root / stream / name).is_dir():
                problems.append(f"нет файла {seed.lang}/{stream}/{name}.json")
    if isinstance(seed.course, dict):
        present = {str(p.get(KEY_FIELDS["module"])) for p in seed.of_kind("module")}
        absent = [str(m) for m in seed.course.get("module_ids") or [] if m not in present]
        if absent:
            problems.append("модулей course.json нет в сиде: " + ", ".join(absent))
    return problems


def load_zh_seed(seed_dir: Path) -> LangSeed:
    """Спринт 10: `seed/zh/` (миграция 0008)."""
    return load_lang_seed(seed_dir, ZH_DIR)


def zh_entries(seed: LangSeed) -> list[Entry]:
    """Что публикует миграция 0008 (= `lang_entries`)."""
    return lang_entries(seed)


def load_readings(directory: Path) -> list[Entry]:
    """Тексты для чтения сида: `readings.json` (массив ReadingPayload или один объект) или каталог `readings/`.
    Нет файла — пусто (миграция 0005 ничего не загружает)."""
    entries: list[Entry] = []
    if not directory.is_dir():
        return entries
    for name in READING_FILES:
        path, folder = directory / f"{name}.json", directory / name
        files: list[Path] = []
        if path.is_file():
            files = [path]
        elif folder.is_dir():
            files = sorted(p for p in folder.glob("*.json") if p.is_file())
        for file in files:
            entries.extend(("reading", obj) for obj in _read(file))
    return entries


# ---------------------------------------------------------------- таблицы (снимок схемы на момент 0003)

_versions = sa.table(
    "content_versions",
    sa.column("id", pg.UUID(as_uuid=True)), sa.column("kind", sa.String), sa.column("key", sa.String),
    sa.column("version", sa.Integer), sa.column("status", sa.String), sa.column("payload", pg.JSONB),
    sa.column("payload_hash", sa.String), sa.column("author_id", sa.String), sa.column("editors", pg.JSONB),
    sa.column("created_at", sa.DateTime(timezone=True)), sa.column("updated_by", sa.String),
    sa.column("updated_at", sa.DateTime(timezone=True)), sa.column("submitted_at", sa.DateTime(timezone=True)),
    sa.column("reviewer_id", sa.String), sa.column("reviewed_at", sa.DateTime(timezone=True)),
    sa.column("review_note", sa.Text), sa.column("locale_checks", pg.JSONB),
    sa.column("rights_approved_by", sa.String), sa.column("rights_approved_at", sa.DateTime(timezone=True)),
    sa.column("rights_note", sa.Text), sa.column("published_by", sa.String),
    sa.column("published_at", sa.DateTime(timezone=True)), sa.column("archived_at", sa.DateTime(timezone=True)),
)
_pointers = sa.table(
    "content_pointers",
    sa.column("kind", sa.String), sa.column("key", sa.String), sa.column("published_version", sa.Integer),
    sa.column("previous_version", sa.Integer), sa.column("updated_at", sa.DateTime(timezone=True)),
)
_runs = sa.table(
    "scenario_test_runs",
    sa.column("id", pg.UUID(as_uuid=True)), sa.column("key", sa.String), sa.column("version", sa.Integer),
    sa.column("payload_hash", sa.String), sa.column("ok", sa.Boolean), sa.column("result", pg.JSONB),
    sa.column("run_by", sa.String), sa.column("checked_at", sa.DateTime(timezone=True)),
)
_outbox_table = sa.table(
    "outbox", sa.column("id", pg.UUID(as_uuid=False)), sa.column("event_type", sa.String),
    sa.column("envelope", pg.JSONB),
)


def _published_in_db(conn: Connection) -> dict[tuple[str, str], tuple[int, str, dict[str, Any]]]:
    rows = conn.execute(sa.text(
        "SELECT v.kind, v.key, v.version, v.payload_hash, v.payload FROM content_versions v "
        "JOIN content_pointers p ON p.kind = v.kind AND p.key = v.key AND p.published_version = v.version")).all()
    return {(r.kind, r.key): (int(r.version), str(r.payload_hash), dict(r.payload)) for r in rows}


def check_seed(entries: Iterable[Entry], *, published: dict[tuple[str, str], dict[str, Any]], pairs: set[str],
               blobs: set[str], today: date, external_sources: bool, pair_targets: dict[str, str] | None = None,
               warnings: list[str] | None = None,
               pair_locales: dict[str, list[str]] | None = None) -> list[Entry]:
    """Нормализует и проверяет набор как опубликованный. Возвращает нормализованные записи или SeedInvalid.
    `pair_targets` — изучаемый язык пар (нет — по коду пары); `pair_locales` — локали контента пар (спринт 11, К5;
    нет — uz: ru, остальные: ru, uz); `warnings` — сюда дописываются предупреждения (спринт 10: PINYIN_SUSPECT,
    спринт 11: UZ_SCRIPT_SUSPECT, UZ_APOSTROPHE_SUSPECT), они публикацию не блокируют."""
    problems: list[str] = []
    normalized_entries: list[Entry] = []
    seen: set[tuple[str, str]] = set()
    for kind, raw in entries:
        model, issues = parse_schema(kind, raw)
        key = raw.get(KEY_FIELDS[kind]) if isinstance(raw, dict) else None
        if model is None:
            problems.extend(f"{kind}:{key}: {i.path} {i.code} {i.message}" for i in issues)
            continue
        payload = normalized(model)
        ref = (kind, str(payload[KEY_FIELDS[kind]]))
        if ref in seen:
            problems.append(f"{kind}:{ref[1]}: DUPLICATE_ID ключ повторяется в сиде")
            continue
        seen.add(ref)
        normalized_entries.append((kind, payload))
    view = dict(published)
    view.update({(kind, str(p[KEY_FIELDS[kind]])): p for kind, p in normalized_entries})
    for kind, payload in normalized_entries:
        ctx = RefContext(mode="publish", today=today, external_sources=external_sources, existing=view,
                         published=view, pairs=pairs, pair_targets=dict(pair_targets or {}),
                         pair_locales=dict(pair_locales or {}), blobs=blobs,
                         locale_checks={"ru": "checked", "uz": "checked"},
                         rights_approved=True, test_run_ok=bool(run_test(payload, "")["ok"]) if kind == "scenario"
                         else False)
        issues, notes = check(kind, payload, ctx)
        problems.extend(_fmt(kind, payload, i) for i in issues)
        if warnings is not None:
            warnings.extend(_fmt(kind, payload, w) for w in notes)
    if problems:
        raise SeedInvalid(problems)
    return normalized_entries


def _fmt(kind: str, payload: dict[str, Any], issue: Issue) -> str:
    return f"{kind}:{payload.get(KEY_FIELDS[kind])}: {issue.path} {issue.code} {issue.message}"


def _outbox(conn: Connection, event_type: str, payload: dict[str, Any]) -> None:
    env = make_envelope(event_type, payload, producer=PRODUCER)
    conn.execute(_outbox_table.insert().values(id=env.event_id, event_type=env.event_type,
                                         envelope=env.model_dump(mode="json")))


def apply_seed(conn: Connection, entries: list[Entry], *, today: date, external_sources: bool,
               now: datetime, note: str = SEED_NOTE, reason: str = SEED_REASON,
               on_published: OnPublished | None = None) -> dict[str, int]:
    """Проверяет и публикует сид. Возвращает число опубликованных и пропущенных (без изменений) записей."""
    in_db = _published_in_db(conn)
    pair_rows = conn.execute(sa.text("SELECT pair_id, target, ui_locales FROM language_pairs")).all()
    pairs = {str(r.pair_id) for r in pair_rows}
    blobs = {str(b) for b in conn.execute(sa.text("SELECT blob_id FROM media_blobs")).scalars().all()}
    checked = check_seed(entries, published={ref: p for ref, (_, _, p) in in_db.items()}, pairs=pairs, blobs=blobs,
                         today=today, external_sources=external_sources,
                         pair_targets={str(r.pair_id): str(r.target) for r in pair_rows},
                         pair_locales={str(r.pair_id): [str(x) for x in r.ui_locales or []] for r in pair_rows})
    order = {k: i for i, k in enumerate(PUBLISH_ORDER)}
    published, skipped = 0, 0
    for kind, payload in sorted(checked, key=lambda e: (order[e[0]], str(e[1][KEY_FIELDS[e[0]]]))):
        key = str(payload[KEY_FIELDS[kind]])
        digest = payload_hash(payload)
        current = in_db.get((kind, key))
        if current is not None and current[1] == digest:
            skipped += 1
            continue
        version = _publish_one(conn, kind, key, payload, digest, current[0] if current else None, now, note, reason)
        if on_published is not None:
            on_published(kind, key, version, payload)
        published += 1
    return {"published": published, "skipped": skipped}


def _publish_one(conn: Connection, kind: str, key: str, payload: dict[str, Any], digest: str,
                 previous: int | None, now: datetime, note: str = SEED_NOTE, reason: str = SEED_REASON) -> int:
    max_version = conn.execute(sa.text("SELECT max(version) FROM content_versions WHERE kind = :k AND key = :key"),
                               {"k": kind, "key": key}).scalar()
    version = int(max_version or 0) + 1
    if previous is not None:
        conn.execute(sa.text("UPDATE content_versions SET status = 'archived', archived_at = :now "
                             "WHERE kind = :k AND key = :key AND version = :v"),
                     {"now": now, "k": kind, "key": key, "v": previous})
    media = kind == "media_asset"
    conn.execute(_versions.insert().values(
        id=uuid.uuid4(), kind=kind, key=key, version=version, status="published", payload=payload,
        payload_hash=digest, author_id=SEED_ACTOR_ID, editors=[SEED_ACTOR_ID], created_at=now,
        updated_by=SEED_ACTOR_ID, updated_at=now, submitted_at=now, reviewer_id=SEED_ACTOR_ID, reviewed_at=now,
        review_note=note, locale_checks={"ru": "checked", "uz": "checked"},
        rights_approved_by=SEED_ACTOR_ID if media else None, rights_approved_at=now if media else None,
        rights_note=RIGHTS_NOTE if media else None, published_by=SEED_ACTOR_ID, published_at=now, archived_at=None,
    ))
    exists = conn.execute(sa.text("SELECT 1 FROM content_pointers WHERE kind = :k AND key = :key"),
                          {"k": kind, "key": key}).first()
    if exists:
        conn.execute(sa.text("UPDATE content_pointers SET published_version = :v, previous_version = :p, "
                             "updated_at = :now WHERE kind = :k AND key = :key"),
                     {"v": version, "p": previous, "now": now, "k": kind, "key": key})
    else:
        conn.execute(_pointers.insert().values(kind=kind, key=key, published_version=version,
                                               previous_version=previous, updated_at=now))
    if kind == "scenario":
        result = run_test(payload, iso_z(now) or "")
        conn.execute(_runs.insert().values(id=uuid.uuid4(), key=key, version=version, payload_hash=digest,
                                           ok=bool(result["ok"]), result=result, run_by=SEED_ACTOR_ID,
                                           checked_at=now))
    course_id = payload.get("course_id") if kind in COURSE_KINDS else None
    _outbox(conn, VERSION_PUBLISHED, {
        "kind": kind, "key": key, "version": version, "previous_version": previous, "action": "published",
        "course_id": course_id, "published_by": SEED_ACTOR_ID, "published_at": iso_z(now),
    })
    audit = audit_payload(None, "content.published", "content_version", version_object_id(kind, key, version),
                          before={"published_version": previous},
                          after={"status": "published", "payload_hash": digest, "published_version": version},
                          reason=reason, actor_type="system")
    audit["actor_id"] = SEED_ACTOR_ID
    _outbox(conn, AUDIT_EVENT, audit)
    return version


def remove_seed(conn: Connection) -> None:
    """Откат миграции (только владелец схемы: снимает триггер неизменяемости на время удаления)."""
    conn.execute(sa.text("ALTER TABLE content_versions DISABLE TRIGGER content_versions_guard"))
    conn.execute(sa.text("ALTER TABLE scenario_test_runs DISABLE TRIGGER scenario_test_runs_append_only"))
    conn.execute(sa.text("DELETE FROM scenario_test_runs WHERE run_by = :a"), {"a": SEED_ACTOR_ID})
    conn.execute(sa.text("DELETE FROM content_versions WHERE author_id = :a"), {"a": SEED_ACTOR_ID})
    conn.execute(sa.text(
        "DELETE FROM content_pointers p WHERE NOT EXISTS "
        "(SELECT 1 FROM content_versions v WHERE v.kind = p.kind AND v.key = p.key)"))
    conn.execute(sa.text(
        "UPDATE content_pointers p SET published_version = NULL WHERE published_version IS NOT NULL AND NOT EXISTS "
        "(SELECT 1 FROM content_versions v WHERE v.kind = p.kind AND v.key = p.key "
        "AND v.version = p.published_version AND v.status = 'published')"))
    conn.execute(sa.text("ALTER TABLE scenario_test_runs ENABLE TRIGGER scenario_test_runs_append_only"))
    conn.execute(sa.text("ALTER TABLE content_versions ENABLE TRIGGER content_versions_guard"))


def remove_readings_seed(conn: Connection) -> None:
    """Откат миграции 0005 (владелец схемы): тексты сида и их следы в словаре курса — ссылки на них снимаются,
    статьи course, построенные только из них, удаляются вместе с формами и историей (триггеры — на время удаления)."""
    keys = set(conn.execute(sa.text("SELECT DISTINCT key FROM content_versions WHERE kind = 'reading' "
                                    "AND author_id = :a"), {"a": SEED_ACTOR_ID}).scalars().all())
    if not keys:
        return
    rows = conn.execute(sa.text("SELECT entry_id, source, refs FROM glossary_entries WHERE refs @> "
                                "'[{\"kind\": \"reading\"}]'::jsonb")).all()
    doomed: list[Any] = []
    for row in rows:
        refs = [r for r in row.refs if not (r.get("kind") == "reading" and r.get("key") in keys)]
        if len(refs) == len(row.refs):
            continue
        if row.source == "course" and not refs:
            doomed.append(row.entry_id)
        else:
            conn.execute(sa.text("UPDATE glossary_entries SET refs = CAST(:refs AS jsonb) WHERE entry_id = :e"),
                         {"refs": json.dumps(refs), "e": row.entry_id})
    if doomed:
        conn.execute(sa.text("ALTER TABLE glossary_history DISABLE TRIGGER glossary_history_append_only"))
        conn.execute(sa.text("DELETE FROM glossary_history WHERE entry_id = ANY(:ids)"), {"ids": doomed})
        conn.execute(sa.text("ALTER TABLE glossary_history ENABLE TRIGGER glossary_history_append_only"))
        conn.execute(sa.text("DELETE FROM glossary_entries WHERE entry_id = ANY(:ids)"), {"ids": doomed})
    conn.execute(sa.text("ALTER TABLE content_versions DISABLE TRIGGER content_versions_guard"))
    conn.execute(sa.text("DELETE FROM content_versions WHERE kind = 'reading' AND author_id = :a"),
                 {"a": SEED_ACTOR_ID})
    conn.execute(sa.text("ALTER TABLE content_versions ENABLE TRIGGER content_versions_guard"))
    conn.execute(sa.text(
        "DELETE FROM content_pointers p WHERE p.kind = 'reading' AND NOT EXISTS "
        "(SELECT 1 FROM content_versions v WHERE v.kind = p.kind AND v.key = p.key)"))
    conn.execute(sa.text(
        "UPDATE content_pointers p SET published_version = NULL WHERE p.kind = 'reading' "
        "AND published_version IS NOT NULL AND NOT EXISTS (SELECT 1 FROM content_versions v WHERE v.kind = p.kind "
        "AND v.key = p.key AND v.version = p.published_version AND v.status = 'published')"))


def remove_noted_seed(conn: Connection, note: str) -> set[tuple[str, str]]:
    """Откат сида, опубликованного с пометкой `note` (review_note версий; владелец схемы — триггеры снимаются на время
    удаления): ссылки словаря на эти ключи снимаются (статьи course только из них — удаляются с формами и историей),
    версии, прогоны сценариев и указатели без версий — удаляются. Возвращает удалённые (вид, ключ)."""
    seeded = {(str(r.kind), str(r.key)) for r in conn.execute(sa.text(
        "SELECT DISTINCT kind, key FROM content_versions WHERE review_note = :n"), {"n": note}).all()}
    if not seeded:
        return seeded
    rows = conn.execute(sa.text(
        "SELECT entry_id, source, refs FROM glossary_entries e WHERE EXISTS (SELECT 1 FROM "
        "jsonb_array_elements(e.refs) r WHERE r->>'kind' = ANY(:kinds))"), {"kinds": sorted({k for k, _ in seeded})}
    ).all()
    doomed: list[Any] = []
    for row in rows:
        kept = [r for r in row.refs if (r.get("kind"), r.get("key")) not in seeded]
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
    conn.execute(sa.text("ALTER TABLE content_versions DISABLE TRIGGER content_versions_guard"))
    conn.execute(sa.text("ALTER TABLE scenario_test_runs DISABLE TRIGGER scenario_test_runs_append_only"))
    scenarios = sorted(key for kind, key in seeded if kind == "scenario")
    if scenarios:
        conn.execute(sa.text("DELETE FROM scenario_test_runs WHERE key = ANY(:keys) AND run_by = :a"),
                     {"keys": scenarios, "a": SEED_ACTOR_ID})
    conn.execute(sa.text("DELETE FROM content_versions WHERE review_note = :n"), {"n": note})
    conn.execute(sa.text("ALTER TABLE scenario_test_runs ENABLE TRIGGER scenario_test_runs_append_only"))
    conn.execute(sa.text("ALTER TABLE content_versions ENABLE TRIGGER content_versions_guard"))
    for kind in sorted({k for k, _ in seeded}):
        keys = sorted(key for k, key in seeded if k == kind)
        conn.execute(sa.text(
            "DELETE FROM content_pointers p WHERE p.kind = :k AND p.key = ANY(:keys) AND NOT EXISTS "
            "(SELECT 1 FROM content_versions v WHERE v.kind = p.kind AND v.key = p.key)"), {"k": kind, "keys": keys})
        conn.execute(sa.text(
            "UPDATE content_pointers p SET published_version = NULL WHERE p.kind = :k AND p.key = ANY(:keys) "
            "AND published_version IS NOT NULL AND NOT EXISTS (SELECT 1 FROM content_versions v WHERE "
            "v.kind = p.kind AND v.key = p.key AND v.version = p.published_version AND v.status = 'published')"),
            {"k": kind, "keys": keys})
    return seeded
