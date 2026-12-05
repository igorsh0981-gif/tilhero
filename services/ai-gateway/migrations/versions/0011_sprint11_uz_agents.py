"""спринт 11 (INTERNAL_API §7, К8): агенты узбекского языка `teaching_coach_uz`, `conversation_partner_uz`,
`independent_evaluator_uz`

- `agents`: CHECK `ck_agents_id` + три agent_id; строки реестра `registry.AGENTS_0011` (`llm`/`active`, свободный
  текст — как у английских собеседника и оценщика) и пустая маршрутизация версий. Миграция 0001 их не вставляет:
  её реестр (`registry.AGENTS`) заморожен на спринте 10 — CHECK миграции 0010 на новой БД ровно его 20 agent_id.
- Версии 1 — **черновики** автора seed из накладки `<SEED_DIR>/0011` (промпты на русском: уровни A0–B1 по CEFR,
  падежи и аффиксы, вежливое siz, латиница с каноническими апострофами; объяснения — только на русском; ответ ученика
  — латиницей с любыми апострофами; исправления — каноническая латиница; коды ошибок оценщика — с тремя кодами
  узбекской грамматики; формат вывода — как у английских версий) и золотые кейсы (≥ 10 на агента). Публикует
  владелец после прогона на anthropic; на dev/e2e-стенде (fake + AI_ALLOW_FAKE_TEST_PUBLISH) — сам шлюз при старте
  (domain/stand.py). До публикации вызов → `refused: agent_not_active` (урок без ИИ — варианты, К8). Черновик
  сотрудника у агента уже есть — v1 сида не создаётся.
- Английские и китайские агенты, их версии и золотые кейсы не меняются.

Откат: версии (с прогонами), золотые кейсы, маршрутизация и вызовы (`usage`) агентов узбекского удаляются (прежней
схемой их agent_id не выразить), строки реестра — тоже; CHECK — список спринта 10.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-05
"""
from datetime import UTC, datetime
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

from tilhero_ai_gateway.domain.registry import AGENTS_0011
from tilhero_ai_gateway.domain.seed import apply_seed_drafts, load_seed_dir
from tilhero_ai_gateway.settings import Settings, get_settings

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

SEED_DIR = Path(__file__).resolve().parents[1] / "seed"
SEED_ACTOR = "00000000-0000-4000-a000-000000005eed"
# снимки (миграция не зависит от будущих правок реестра)
IDS_V10 = ("learning_orchestrator", "diagnostic_assessor", "curriculum_planner", "teaching_coach",
           "conversation_partner", "independent_evaluator", "error_analyst", "spaced_repetition_coach",
           "pronunciation_coach", "evening_review_coach", "safety_quality_gate", "cooperative_lesson_coach",
           "gameplay_director", "duel_host", "referral_integrity_reviewer", "media_lesson_designer",
           "language_pathway_advisor", "teaching_coach_zh", "conversation_partner_zh", "independent_evaluator_zh")
UZ = ("teaching_coach_uz", "conversation_partner_uz", "independent_evaluator_uz")
IDS_V11 = (*IDS_V10, *UZ)

_agents = sa.table("agents", sa.column("agent_id", sa.String), sa.column("title", pg.JSONB),
                   sa.column("purpose", pg.JSONB), sa.column("owner_role", sa.String),
                   sa.column("implementation", sa.String), sa.column("availability", sa.String),
                   sa.column("planned_sprint", sa.Integer), sa.column("free_text", sa.Boolean),
                   sa.column("implemented_in", sa.String))


def _ids_sql(ids: tuple[str, ...]) -> str:
    return ", ".join(f"'{a}'" for a in ids)


def _overlay_dir() -> Path:
    settings = op.get_context().config.attributes.get("settings")
    settings = settings if isinstance(settings, Settings) else get_settings()
    root = Path(settings.seed_dir) if settings.seed_dir else SEED_DIR
    return root / revision


def _replace_agent_ids(ids: tuple[str, ...]) -> None:
    op.drop_constraint("ck_agents_id", "agents", type_="check")
    op.create_check_constraint("ck_agents_id", "agents", f"agent_id IN ({_ids_sql(ids)})")


def upgrade() -> None:
    _replace_agent_ids(IDS_V11)
    rows = [dict(a) for a in AGENTS_0011 if a["agent_id"] in UZ]
    assert [r["agent_id"] for r in rows] == list(UZ), "реестр без агентов узбекского"
    bind = op.get_bind()
    bind.execute(pg.insert(_agents).values(rows).on_conflict_do_nothing(index_elements=["agent_id"]))
    op.execute(sa.text(f"INSERT INTO agent_rollout (agent_id, canary_percent, updated_by) "  # noqa: S608 — константы
                       f"SELECT a.agent_id, 0, '{SEED_ACTOR}' FROM agents a WHERE a.agent_id IN ({_ids_sql(UZ)}) "
                       f"ON CONFLICT (agent_id) DO NOTHING"))
    apply_seed_drafts(bind, load_seed_dir(_overlay_dir()), datetime.now(UTC))


def downgrade() -> None:
    uz = _ids_sql(UZ)
    op.execute(sa.text("ALTER TABLE agent_versions DISABLE TRIGGER agent_versions_guard"))
    op.execute(sa.text(f"DELETE FROM agent_rollout WHERE agent_id IN ({uz})"))  # noqa: S608 — константы
    op.execute(sa.text(f"DELETE FROM test_runs WHERE agent_id IN ({uz})"))  # noqa: S608
    op.execute(sa.text(f"DELETE FROM agent_versions WHERE agent_id IN ({uz})"))  # noqa: S608
    op.execute(sa.text("ALTER TABLE agent_versions ENABLE TRIGGER agent_versions_guard"))
    op.execute(sa.text(f"DELETE FROM golden_cases WHERE agent_id IN ({uz})"))  # noqa: S608
    op.execute(sa.text(f"DELETE FROM usage WHERE agent_id IN ({uz})"))  # noqa: S608
    op.execute(sa.text(f"DELETE FROM agents WHERE agent_id IN ({uz})"))  # noqa: S608
    _replace_agent_ids(IDS_V10)
