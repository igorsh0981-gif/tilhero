"""спринт 9 (К7–К9, INTERNAL_API спринта 9 §3.1): рабочий уровень ученика — working_levels (текущий, поверх
диагностики), working_level_history (история смен, неизменяема), level_lower_requests (идемпотентность «Слишком
сложно» по сессии урока: повтор — тот же ответ, в т. ч. «не изменилось»)

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-29
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)
BANDS = "('A0','A1','A2','B1','B2')"
SOURCES = "('learner','too_hard','level_check','onboarding')"


def upgrade() -> None:
    op.create_table(
        "working_levels",
        sa.Column("user_id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("pair_id", sa.String(64), primary_key=True),
        sa.Column("band", sa.String(2), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("set_at", TS, nullable=False),
        sa.Column("ref", sa.String(64)),
        sa.Column("covered_bands", pg.ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'::text[]")),
        sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(f"band IN {BANDS}", name="ck_working_levels_band"),
        sa.CheckConstraint(f"source IN {SOURCES}", name="ck_working_levels_source"),
        sa.CheckConstraint("covered_bands <@ ARRAY['A0','A1','A2','B1','B2']::text[]",
                           name="ck_working_levels_covered"),
    )
    op.create_table(
        "working_level_history",
        sa.Column("history_id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("pair_id", sa.String(64), nullable=False),
        sa.Column("band", sa.String(2), nullable=False),
        sa.Column("previous_band", sa.String(2)),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("ref", sa.String(64)),
        sa.Column("covered_bands", pg.ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'::text[]")),
        sa.Column("set_at", TS, nullable=False),
        sa.Column("recorded_at", TS, nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(f"band IN {BANDS}", name="ck_working_level_history_band"),
        sa.CheckConstraint(f"previous_band IS NULL OR previous_band IN {BANDS}",
                           name="ck_working_level_history_previous"),
        sa.CheckConstraint(f"source IN {SOURCES}", name="ck_working_level_history_source"),
    )
    op.create_index("ix_working_level_history_user", "working_level_history", ["user_id", "pair_id", "set_at"])
    # повтор события «Проверки уровня» с новым event_id (та же сессия) — без второй смены уровня
    op.create_index("uq_working_level_history_ref", "working_level_history", ["user_id", "source", "ref"],
                    unique=True, postgresql_where=sa.text("ref IS NOT NULL"))
    # история неизменяема (как ревизии траектории): UPDATE запрещён и роли сервиса; DELETE — только сага удаления
    op.execute(
        """
        CREATE OR REPLACE FUNCTION working_level_history_immutable() RETURNS trigger AS $$
        BEGIN
          RAISE EXCEPTION 'working_level_history is immutable (% is not allowed)', TG_OP
            USING ERRCODE = 'insufficient_privilege';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        "CREATE TRIGGER working_level_history_no_update BEFORE UPDATE ON working_level_history "
        "FOR EACH ROW EXECUTE FUNCTION working_level_history_immutable()"
    )
    op.create_table(
        "level_lower_requests",
        sa.Column("user_id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("session_id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("pair_id", sa.String(64), nullable=False),
        sa.Column("lesson_level", sa.String(2), nullable=False),
        sa.Column("previous_band", sa.String(2)),
        sa.Column("band", sa.String(2)),
        sa.Column("changed", sa.Boolean(), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.CheckConstraint(f"lesson_level IN {BANDS}", name="ck_level_lower_requests_lesson_level"),
    )


def downgrade() -> None:
    op.drop_table("level_lower_requests")
    op.execute("DROP TRIGGER IF EXISTS working_level_history_no_update ON working_level_history")
    op.drop_index("uq_working_level_history_ref", table_name="working_level_history")
    op.drop_index("ix_working_level_history_user", table_name="working_level_history")
    op.drop_table("working_level_history")
    op.execute("DROP FUNCTION IF EXISTS working_level_history_immutable()")
    op.drop_table("working_levels")
