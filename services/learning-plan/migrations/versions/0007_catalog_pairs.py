"""спринт 9 (бэклог QA спринта 3, ревью s3 🟡7): кеш справочника языковых пар catalog — «пара → курс» из catalog
(GET /internal/v1/pairs), а не из PAIR_COURSES; одна строка, как кеш снимка курса (общий для реплик, переживает
рестарт)

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-29
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "catalog_pairs",
        sa.Column("id", sa.SmallInteger(), primary_key=True),
        sa.Column("payload", pg.JSONB(), nullable=False),
        sa.Column("fetched_at", TS, nullable=False),
        sa.Column("checked_at", TS, nullable=False),
        sa.Column("stale_since", TS),
        sa.CheckConstraint("id = 1", name="ck_catalog_pairs_single_row"),
    )


def downgrade() -> None:
    op.drop_table("catalog_pairs")
