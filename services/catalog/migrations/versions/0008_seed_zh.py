"""seed: курс китайского zh-core (спринт 10) — опубликованные версии из migrations/seed/zh/**, публикация пары ru-zh

INTERNAL_API спринта 10 §1.4. Как 0003/0006: данные — JSON методистов (потоки контента A1/A2/A3), публикация
системным актёром seed через общий механизм (`domain.seed.apply_seed`): весь набор проверяется как опубликованный
вместе с уже опубликованным контентом (схема, локализации, ссылки, графы сценариев с тестовым прогоном и проверки
китайского §1.3 — иероглифы, пиньинь, разбиение) и при любой ошибке миграция падает со списком ошибок; предупреждения
PINYIN_SUSPECT публикацию не блокируют (их сводку даёт тест test_catalog_seed_zh.py).
- Читаются `seed/zh/course.json` и **все** каталоги `seed/zh/*/` (a0_a1, a2, b1 — modules, skills, lessons,
  scenarios, word_sets .json), какие есть на момент миграции (`domain.seed.load_zh_seed`).
- Частичный сид: курс публикуется с теми модулями course.json, что уже лежат в сиде (порядок — как в course.json);
  полноту проверяет тест. Нет course.json или ни одного его модуля в сиде — ничего не публикуется (пара остаётся
  planned), в журнал миграции — предупреждение.
- Пара ru-zh: до публикации получает course_id = курс (словарь курса строится в пару курса при публикации уроков и
  наборов), после — status published (аудитории teens, adults — из 0007).
- Словарь курса: статьи course пары ru-zh из ключевых слов уроков и слов наборов (с пиньинем), события
  catalog.glossary.changed.v1 и catalog.version.published.v1, аудит content.published от system — в outbox.
- Повтор с тем же содержимым ничего не меняет.

Откат (владелец схемы): версии сида китайского удаляются с прогонами сценариев и указателями, ссылки словаря на них
снимаются (статьи course только из них — удаляются), пара ru-zh — снова planned без курса.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-04
"""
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
from tilhero_catalog.domain.seed import apply_seed, load_zh_seed, remove_noted_seed, zh_entries
from tilhero_catalog.settings import Settings, get_settings
from tilhero_common.messaging import make_envelope

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

SEED_DIR = Path(__file__).resolve().parents[1] / "seed"
PAIR_ID = "ru-zh"
NOTE = "Сид спринта 10: курс китайского zh-core (проверено: сид — нужна вычитка UZ носителем и методиста по пиньиню)"
REASON = "Сид спринта 10: курс китайского zh-core"

log = logging.getLogger("alembic.runtime.migration")

_outbox = sa.table("outbox", sa.column("id", pg.UUID(as_uuid=False)), sa.column("event_type", sa.String),
                   sa.column("envelope", pg.JSONB))


def _settings() -> Settings:
    config = op.get_context().config
    settings = config.attributes.get("settings") if config is not None else None
    return settings if isinstance(settings, Settings) else get_settings()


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
    settings = _settings()
    seed_dir = Path(settings.seed_dir) if settings.seed_dir else SEED_DIR
    seed = load_zh_seed(seed_dir)
    entries = zh_entries(seed)
    if not entries:
        if seed.entries or seed.course is not None:
            log.warning("0008: сид китайского не публикуется — нет course.json или ни одного его модуля в сиде "
                        "(каталоги: %s)", ", ".join(seed.streams) or "—")
        return
    course = next(p for kind, p in entries if kind == "course")
    course_id = str(course[KEY_FIELDS["course"]])
    missing = [m for m in (seed.course or {}).get("module_ids") or [] if m not in course["module_ids"]]
    if missing:
        log.warning("0008: курс %s публикуется без модулей, которых ещё нет в сиде: %s", course_id, ", ".join(missing))
    conn = op.get_bind()
    now = utcnow()
    conn.execute(sa.text("UPDATE language_pairs SET course_id = :c, updated_at = :now WHERE pair_id = :p"),
                 {"c": course_id, "now": now, "p": PAIR_ID})
    changes: list[Change] = []

    def glossary(kind: str, key: str, version: int, payload: dict[str, Any]) -> None:
        changes.extend(build_for_version(conn, kind, key, version, payload, by=None, now=now, reason=REASON))

    apply_seed(conn, entries, today=local_today(settings.timezone, now),
               external_sources=settings.media_external_sources, now=now, note=NOTE, reason=REASON,
               on_published=glossary)
    conn.execute(sa.text("UPDATE language_pairs SET status = 'published', updated_at = :now WHERE pair_id = :p"),
                 {"now": now, "p": PAIR_ID})
    _emit_glossary(conn, changes, now)


def downgrade() -> None:
    conn = op.get_bind()
    remove_noted_seed(conn, NOTE)
    conn.execute(sa.text("UPDATE language_pairs SET status = 'planned', course_id = NULL, updated_at = now() "
                         "WHERE pair_id = :p"), {"p": PAIR_ID})
