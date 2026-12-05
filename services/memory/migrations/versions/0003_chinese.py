"""спринт 10 (К7, К8, INTERNAL_API спринта 10 §4): китайский — пиньинь у карточки (слово и пример), задания «Повторения»
только с выбором (hanzi_choice, pinyin_choice рядом с meaning_choice и listen_choice), кеш справочника языковых пар
catalog («пара → курс» и изучаемый язык пары — как в learning-plan: одна строка, общая для реплик)

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-04
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)
OLD_TYPES = "('intro','meaning_choice','listen_choice','typed','cloze','assemble','error_fix','check_item')"
NEW_TYPES = ("('intro','meaning_choice','listen_choice','typed','cloze','assemble','error_fix','check_item',"
             "'hanzi_choice','pinyin_choice')")


def upgrade() -> None:
    op.add_column("cards", sa.Column("pinyin", sa.String(200)))
    op.add_column("cards", sa.Column("example_pinyin", sa.String(300)))
    op.drop_constraint("ck_review_tasks_type", "review_tasks", type_="check")
    op.create_check_constraint("ck_review_tasks_type", "review_tasks", f"type IN {NEW_TYPES}")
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
    # откат возможен, пока заданий китайского нет (иначе CHECK не создастся — откат остановится)
    op.drop_constraint("ck_review_tasks_type", "review_tasks", type_="check")
    op.create_check_constraint("ck_review_tasks_type", "review_tasks", f"type IN {OLD_TYPES}")
    op.drop_column("cards", "example_pinyin")
    op.drop_column("cards", "pinyin")
