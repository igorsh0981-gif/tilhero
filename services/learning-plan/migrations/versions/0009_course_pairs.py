"""спринт 10 (К5, INTERNAL_API спринта 10 §3): активная пара плана — любая пара справочника catalog (не только ru-en):
снять CHECK `course_pair IN ('ru-en')`, длина 16, CHECK шаблона пары; пара самооценки онбординга `level_self_pair`
(«С нуля» относится к паре, выбранной в онбординге, а не к активной паре после переключения). У существующих планов с
самооценкой она относится к их паре (ru-en) — английский не меняется.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-04
"""
import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

PAIR_RE = "^[a-z]{2,3}-[a-z]{2,3}$"


def upgrade() -> None:
    op.drop_constraint("ck_plans_course_pair", "plans", type_="check")
    op.alter_column("plans", "course_pair", type_=sa.String(16), existing_type=sa.String(8), existing_nullable=False)
    op.create_check_constraint("ck_plans_course_pair", "plans", f"course_pair ~ '{PAIR_RE}'")
    op.add_column("plans", sa.Column("level_self_pair", sa.String(16)))
    op.create_check_constraint("ck_plans_level_self_pair", "plans",
                               f"level_self_pair IS NULL OR level_self_pair ~ '{PAIR_RE}'")
    op.execute("UPDATE plans SET level_self_pair = course_pair WHERE level_self IS NOT NULL")


def downgrade() -> None:
    op.drop_constraint("ck_plans_level_self_pair", "plans", type_="check")
    op.drop_column("plans", "level_self_pair")
    op.drop_constraint("ck_plans_course_pair", "plans", type_="check")
    # откат возможен, только пока все планы — на ru-en (иначе CHECK не создастся — откат остановится)
    op.alter_column("plans", "course_pair", type_=sa.String(8), existing_type=sa.String(16), existing_nullable=False)
    op.create_check_constraint("ck_plans_course_pair", "plans", "course_pair IN ('ru-en')")
