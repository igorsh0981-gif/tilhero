"""спринт 10 (INTERNAL_API §6, К13): агенты китайского языка `teaching_coach_zh`, `conversation_partner_zh`,
`independent_evaluator_zh`

- `agents`: CHECK `ck_agents_id` + три agent_id; строки реестра (`llm`/`active`, свободный текст — как у английских
  собеседника и оценщика) и пустая маршрутизация версий. На новой БД миграция 0001 уже вставила их из реестра —
  вставка без конфликта (ON CONFLICT DO NOTHING).
- Версии 1 — **черновики** автора seed из накладки `<SEED_DIR>/0010` (инструкции для китайского: HSK 1–3, объяснения
  на ru/uz, ответ ученика — иероглифами или пиньинем, исправления — иероглифы + пиньинь; формат вывода — как у
  английских версий) и золотые кейсы (≥ 10 на агента). Публикует владелец после прогона на anthropic; на
  dev/e2e-стенде (fake + AI_ALLOW_FAKE_TEST_PUBLISH) — сам шлюз при старте (domain/stand.py). До публикации вызов →
  `refused: agent_not_active` (урок без ИИ — варианты). Черновик сотрудника у агента уже есть — v1 сида не создаётся.
- Английские агенты, их версии и золотые кейсы не меняются.

Откат: версии (с прогонами), золотые кейсы, маршрутизация и вызовы (`usage`) агентов китайского удаляются (прежней
схемой их agent_id не выразить), строки реестра — тоже; CHECK — список спринта 9.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-04
"""
from datetime import UTC, datetime
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

from tilhero_ai_gateway.domain.registry import AGENTS
from tilhero_ai_gateway.domain.seed import apply_seed_drafts, load_seed_dir
from tilhero_ai_gateway.settings import Settings, get_settings

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

SEED_DIR = Path(__file__).resolve().parents[1] / "seed"
SEED_ACTOR = "00000000-0000-4000-a000-000000005eed"
# снимки (миграция не зависит от будущих правок реестра)
IDS_V9 = ("learning_orchestrator", "diagnostic_assessor", "curriculum_planner", "teaching_coach",
          "conversation_partner", "independent_evaluator", "error_analyst", "spaced_repetition_coach",
          "pronunciation_coach", "evening_review_coach", "safety_quality_gate", "cooperative_lesson_coach",
          "gameplay_director", "duel_host", "referral_integrity_reviewer", "media_lesson_designer",
          "language_pathway_advisor")
ZH = ("teaching_coach_zh", "conversation_partner_zh", "independent_evaluator_zh")
IDS_V10 = (*IDS_V9, *ZH)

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
    _replace_agent_ids(IDS_V10)
    rows = [dict(a) for a in AGENTS if a["agent_id"] in ZH]
    assert [r["agent_id"] for r in rows] == list(ZH), "реестр без агентов китайского"
    bind = op.get_bind()
    bind.execute(pg.insert(_agents).values(rows).on_conflict_do_nothing(index_elements=["agent_id"]))
    op.execute(sa.text(f"INSERT INTO agent_rollout (agent_id, canary_percent, updated_by) "  # noqa: S608 — константы
                       f"SELECT a.agent_id, 0, '{SEED_ACTOR}' FROM agents a WHERE a.agent_id IN ({_ids_sql(ZH)}) "
                       f"ON CONFLICT (agent_id) DO NOTHING"))
    apply_seed_drafts(bind, load_seed_dir(_overlay_dir()), datetime.now(UTC))


def downgrade() -> None:
    zh = _ids_sql(ZH)
    op.execute(sa.text("ALTER TABLE agent_versions DISABLE TRIGGER agent_versions_guard"))
    op.execute(sa.text(f"DELETE FROM agent_rollout WHERE agent_id IN ({zh})"))  # noqa: S608 — константы
    op.execute(sa.text(f"DELETE FROM test_runs WHERE agent_id IN ({zh})"))  # noqa: S608
    op.execute(sa.text(f"DELETE FROM agent_versions WHERE agent_id IN ({zh})"))  # noqa: S608
    op.execute(sa.text("ALTER TABLE agent_versions ENABLE TRIGGER agent_versions_guard"))
    op.execute(sa.text(f"DELETE FROM golden_cases WHERE agent_id IN ({zh})"))  # noqa: S608
    op.execute(sa.text(f"DELETE FROM usage WHERE agent_id IN ({zh})"))  # noqa: S608
    op.execute(sa.text(f"DELETE FROM agents WHERE agent_id IN ({zh})"))  # noqa: S608
    _replace_agent_ids(IDS_V9)
