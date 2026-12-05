"""seed: курс узбекского uz-core (спринт 11) — опубликованные версии из migrations/seed/uz/**, публикация пары ru-uz

INTERNAL_API спринта 11 §3.7. Как 0008: данные — JSON методистов (потоки контента U1/U2/U3), публикация системным
актёром seed через общий механизм (`domain.seed.apply_seed`): весь набор проверяется как опубликованный вместе с уже
опубликованным контентом (схема, локали контента пары — ru-uz только RU (К5, LOCALE_NOT_ALLOWED), ссылки, графы
сценариев с тестовым прогоном, проверки узбекского §3.4 — UZ_SCRIPT, UZ_APOSTROPHE, EXAMPLE_NO_WORD по основе) и при
любой ошибке миграция падает со списком ошибок; предупреждения UZ_*_SUSPECT публикацию не блокируют (их сводку даёт
тест test_catalog_seed_uz.py).
- Читаются `seed/uz/course.json` и каталоги потоков `seed/uz/{a0_a1,a2,b1}/{modules,skills,lessons,scenarios,
  word_sets}.json` (`domain.seed.load_lang_seed`).
- **Только полный сид** (в отличие от 0008): пара ru-uz публикуется, когда весь курс готов. Каталога `seed/uz/` нет
  совсем (сид тестов, образ без контента) — ничего не публикуется (пара остаётся planned), в журнал — предупреждение.
  Каталог есть, но сид неполный (нет course.json, каталога потока или его файла, модуля course.json) — миграция
  **падает** с перечнем недостающего (`domain.seed.missing_seed_parts`): публиковать курс без уровней нельзя.
- Пара ru-uz: до публикации получает course_id = uz-core (словарь курса строится в пару курса при публикации уроков и
  наборов), после — status published (локали контента RU и аудитории teens, adults — из 0009).
- Словарь курса: статьи course пары ru-uz из ключевых слов уроков и слов наборов (формы — ключ uz_key; формы слов
  наборов — тоже формы статьи), события catalog.glossary.changed.v1 и catalog.version.published.v1, аудит
  content.published от system — в outbox.
- Повтор с тем же содержимым ничего не меняет. Миграция долгая (66 уроков, 66 сценариев с тестовым прогоном, ≈40
  наборов, словарь) — DEPLOYMENT §17.

Откат (владелец схемы; DEPLOYMENT §17 — вниз не делать на проде): версии сида узбекского удаляются с прогонами
сценариев и указателями, ссылки словаря на них снимаются (статьи course только из них — удаляются), пара ru-uz — снова
planned без курса.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-05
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
from tilhero_catalog.domain.seed import apply_seed, lang_entries, load_lang_seed, missing_seed_parts, remove_noted_seed
from tilhero_catalog.settings import Settings, get_settings
from tilhero_common.messaging import make_envelope

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

SEED_DIR = Path(__file__).resolve().parents[1] / "seed"
LANG = "uz"
PAIR_ID = "ru-uz"
COURSE_ID = "uz-core"
STREAMS = ("a0_a1", "a2", "b1")
NOTE = "Сид спринта 11: курс узбекского uz-core (проверено: сид — нужна вычитка носителем)"
REASON = "Сид спринта 11: курс узбекского uz-core"

log = logging.getLogger("alembic.runtime.migration")

_outbox = sa.table("outbox", sa.column("id", pg.UUID(as_uuid=False)), sa.column("event_type", sa.String),
                   sa.column("envelope", pg.JSONB))


class UzSeedIncomplete(RuntimeError):
    """Каталог seed/uz есть, но сид неполный — пара ru-uz не публикуется частично."""

    def __init__(self, seed_dir: Path, problems: list[str]) -> None:
        self.problems = problems
        super().__init__(
            f"0010: сид узбекского {seed_dir / LANG} неполный — курс {COURSE_ID} и пара {PAIR_ID} публикуются только "
            f"целиком (потоки {', '.join(STREAMS)}). Не хватает ({len(problems)}):\n  " + "\n  ".join(problems))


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
    seed = load_lang_seed(seed_dir, LANG)
    if not seed.present:
        log.warning("0010: каталога %s нет — курс %s не публикуется, пара %s остаётся planned",
                    seed_dir / LANG, COURSE_ID, PAIR_ID)
        return
    problems = missing_seed_parts(seed_dir, seed, STREAMS)
    if problems:
        raise UzSeedIncomplete(seed_dir, problems)
    entries = lang_entries(seed)
    course = next(p for kind, p in entries if kind == "course")
    course_id = str(course[KEY_FIELDS["course"]])
    conn = op.get_bind()
    now = utcnow()
    conn.execute(sa.text("UPDATE language_pairs SET course_id = :c, updated_at = :now WHERE pair_id = :p"),
                 {"c": course_id, "now": now, "p": PAIR_ID})
    changes: list[Change] = []

    def glossary(kind: str, key: str, version: int, payload: dict[str, Any]) -> None:
        changes.extend(build_for_version(conn, kind, key, version, payload, by=None, now=now, reason=REASON))

    result = apply_seed(conn, entries, today=local_today(settings.timezone, now),
                        external_sources=settings.media_external_sources, now=now, note=NOTE, reason=REASON,
                        on_published=glossary)
    conn.execute(sa.text("UPDATE language_pairs SET status = 'published', updated_at = :now WHERE pair_id = :p"),
                 {"now": now, "p": PAIR_ID})
    _emit_glossary(conn, changes, now)
    log.info("0010: курс %s — опубликовано %s, без изменений %s; статей словаря изменено %s", course_id,
             result["published"], result["skipped"], len(changes))


def downgrade() -> None:
    conn = op.get_bind()
    remove_noted_seed(conn, NOTE)
    conn.execute(sa.text("UPDATE language_pairs SET status = 'planned', course_id = NULL, updated_at = now() "
                         "WHERE pair_id = :p"), {"p": PAIR_ID})
