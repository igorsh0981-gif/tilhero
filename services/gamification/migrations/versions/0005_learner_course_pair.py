"""Спринт 10, ревью бэкенда 🟡2: пара дуэли — активная пара плана, а не пара последней диагностики.

- learners.course_pair — проекция `course_pair` из learning.plan.updated.v1 (полный снимок плана). NULL — пары ещё
  не было в событиях: по умолчанию DEFAULT_PAIR_ID (`ru-en`; до спринта 10 других пар у планов не было). Колонка
  без значения по умолчанию — без перезаписи таблицы. Лиги не меняются (пара последней диагностики).

downgrade: колонка удаляется (старый код её не читает).

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-05
"""
import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("learners", sa.Column("course_pair", sa.String(16), nullable=True))


def downgrade() -> None:
    op.drop_column("learners", "course_pair")
