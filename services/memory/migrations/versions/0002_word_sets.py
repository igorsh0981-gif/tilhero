"""спринт 9 (К10, INTERNAL_API спринта 9 §4): наборы слов — режим сессии («Повторение дня» review | знакомство со
словами набора learn) и кеш наборов catalog: список опубликованных наборов по (курс, аудитория) с ETag и версии наборов
(неизменяемы)

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-29
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column("review_sessions", sa.Column("mode", sa.String(8), nullable=False, server_default="review"))
    op.add_column("review_sessions", sa.Column("word_set_id", sa.String(64)))
    op.create_check_constraint("ck_review_sessions_mode", "review_sessions", "mode IN ('review','learn')")
    op.create_check_constraint("ck_review_sessions_word_set", "review_sessions",
                               "(mode = 'learn') = (word_set_id IS NOT NULL)")
    op.create_table(
        "word_set_lists",
        sa.Column("course_id", sa.String(64), primary_key=True),
        sa.Column("audience", sa.String(8), primary_key=True),
        sa.Column("etag", sa.String(200)),
        sa.Column("items", pg.JSONB(), nullable=False),
        sa.Column("fetched_at", TS, nullable=False),
        sa.Column("checked_at", TS, nullable=False),
        sa.Column("stale_since", TS),
        sa.CheckConstraint("audience IN ('kids','teens','adults')", name="ck_word_set_lists_audience"),
    )
    op.create_table(
        "word_set_versions",
        sa.Column("set_id", sa.String(64), primary_key=True),
        sa.Column("version", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("payload", pg.JSONB(), nullable=False),
        sa.Column("fetched_at", TS, nullable=False),
        sa.CheckConstraint("version >= 1", name="ck_word_set_versions_version"),
    )


def downgrade() -> None:
    op.drop_table("word_set_versions")
    op.drop_table("word_set_lists")
    op.drop_constraint("ck_review_sessions_word_set", "review_sessions", type_="check")
    op.drop_constraint("ck_review_sessions_mode", "review_sessions", type_="check")
    op.drop_column("review_sessions", "word_set_id")
    op.drop_column("review_sessions", "mode")
