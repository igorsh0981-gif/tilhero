"""спринт 9: короткие уроки, «Слишком сложно», «Проверить уровень» (docs/sprint9/INTERNAL_API.md §2, §8).

- sessions: kind `level_check` (`sessions.kind` → varchar(16), уровень проверки — `level`, CHECK цели); этапы
  `words` и `phrases`; шаги `word_intro`, `tip`, `part_done`. Формат урока (`plan.format = micro`) и подстройка
  (`state.adapt`) — в уже существующих JSON `plan` / `state`: колонки не нужны;
- difficulty_reports: отзывы о сложности урока (too_hard | summary) — один на (сессия, источник), счётчики админки;
- level_check_attempts: попытки «Проверить уровень» — раз в 24 ч на (ученик, пара, уровень), итог, статистика.

Откат удаляет сессии проверки уровня и короткие уроки (с шагами и историей — каскадом: старые CHECK их не допускают),
таблицы отзывов и попыток.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-29
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

BANDS = "IN ('A0','A1','A2','B1','B2')"
KINDS_V3 = "kind IN ('lesson','scenario','media','review','reading','duel')"
KINDS_V4 = "kind IN ('lesson','scenario','media','review','reading','duel','level_check')"
STAGES_V2 = "IN ('retrieval','explanation','roleplay','assessment','summary','listen','exercises','reading','questions')"
STAGES_V3 = ("IN ('retrieval','explanation','roleplay','assessment','summary','listen','exercises','reading','questions',"
             "'words','phrases')")
STEP_TYPES_V2 = "IN ('notice','explanation','item','roleplay','roleplay_end','listen','open_answer','reading','done')"
STEP_TYPES_V3 = ("IN ('notice','explanation','item','roleplay','roleplay_end','listen','open_answer','reading','done',"
                 "'word_intro','tip','part_done')")
TARGET_V3 = ("(kind <> 'lesson' OR lesson_id IS NOT NULL) AND (kind <> 'scenario' OR scenario_id IS NOT NULL) AND "
             "(kind <> 'media' OR asset_id IS NOT NULL) AND (kind <> 'review' OR source_session_id IS NOT NULL) AND "
             "(kind <> 'reading' OR reading_id IS NOT NULL) AND (kind <> 'duel' OR duel_id IS NOT NULL)")
TARGET_V4 = f"{TARGET_V3} AND (kind <> 'level_check' OR level IS NOT NULL)"


def _replace_checks(kinds: str, stages: str, step_types: str, target: str) -> None:
    for table, name in (("sessions", "ck_sessions_kind"), ("sessions", "ck_sessions_stage"),
                        ("sessions", "ck_sessions_target"), ("steps", "ck_steps_stage"), ("steps", "ck_steps_type")):
        op.drop_constraint(name, table, type_="check")
    op.create_check_constraint("ck_sessions_kind", "sessions", kinds)
    op.create_check_constraint("ck_sessions_stage", "sessions", f"stage IS NULL OR stage {stages}")
    op.create_check_constraint("ck_sessions_target", "sessions", target)
    op.create_check_constraint("ck_steps_stage", "steps", f"stage {stages}")
    op.create_check_constraint("ck_steps_type", "steps", f"type {step_types}")


def upgrade() -> None:
    op.alter_column("sessions", "kind", type_=sa.String(16), existing_type=sa.String(8), existing_nullable=False)
    _replace_checks(KINDS_V4, STAGES_V3, STEP_TYPES_V3, TARGET_V4)

    op.create_table(
        "difficulty_reports",
        sa.Column("session_id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("source", sa.String(10), primary_key=True),
        sa.Column("user_id", pg.UUID(as_uuid=True)),
        sa.Column("pair_id", sa.String(16), nullable=False),
        sa.Column("lesson_id", sa.String(64), nullable=False),
        sa.Column("lesson_level", sa.String(2), nullable=False),
        sa.Column("rating", sa.String(8), nullable=False),
        sa.Column("reason", sa.String(10)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("source IN ('too_hard','summary')", name="ck_difficulty_reports_source"),
        sa.CheckConstraint("rating IN ('hard','ok','easy')", name="ck_difficulty_reports_rating"),
        sa.CheckConstraint("reason IS NULL OR reason IN ('words','grammar','speed','other')",
                           name="ck_difficulty_reports_reason"),
        sa.CheckConstraint(f"lesson_level {BANDS}", name="ck_difficulty_reports_level"),
        sa.CheckConstraint("source = 'summary' OR rating = 'hard'", name="ck_difficulty_reports_too_hard"),
    )
    op.create_index("ix_difficulty_reports_lesson", "difficulty_reports", ["lesson_id", "created_at"])
    op.create_index("ix_difficulty_reports_user", "difficulty_reports", ["user_id"])

    op.create_table(
        "level_check_attempts",
        sa.Column("session_id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", pg.UUID(as_uuid=True)),
        sa.Column("pair_id", sa.String(16), nullable=False),
        sa.Column("band", sa.String(2), nullable=False),
        sa.Column("audience", sa.String(8), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("total", sa.SmallInteger(), nullable=False),
        sa.Column("correct", sa.SmallInteger()),
        sa.Column("passed", sa.Boolean()),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(f"band {BANDS}", name="ck_level_check_attempts_band"),
        sa.CheckConstraint("status IN ('active','completed','cancelled','failed')",
                           name="ck_level_check_attempts_status"),
        sa.CheckConstraint("audience IN ('kids','teens','adults')", name="ck_level_check_attempts_audience"),
        sa.CheckConstraint("total BETWEEN 1 AND 50 AND (correct IS NULL OR correct BETWEEN 0 AND total)",
                           name="ck_level_check_attempts_score"),
        sa.CheckConstraint("(status = 'completed') = (passed IS NOT NULL)", name="ck_level_check_attempts_passed"),
    )
    op.create_index("ix_level_check_attempts_user", "level_check_attempts",
                    ["user_id", "pair_id", "band", "started_at"])
    op.create_index("ix_level_check_attempts_started", "level_check_attempts", ["started_at"])


def downgrade() -> None:
    op.drop_index("ix_level_check_attempts_started", table_name="level_check_attempts")
    op.drop_index("ix_level_check_attempts_user", table_name="level_check_attempts")
    op.drop_table("level_check_attempts")
    op.drop_index("ix_difficulty_reports_user", table_name="difficulty_reports")
    op.drop_index("ix_difficulty_reports_lesson", table_name="difficulty_reports")
    op.drop_table("difficulty_reports")
    op.execute("DELETE FROM sessions WHERE kind = 'level_check' OR plan->>'format' = 'micro'")
    _replace_checks(KINDS_V3, STAGES_V2, STEP_TYPES_V2, TARGET_V3)
    op.alter_column("sessions", "kind", type_=sa.String(8), existing_type=sa.String(16), existing_nullable=False)
