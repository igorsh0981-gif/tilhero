"""Спринт 8, ревью бэкенда 🟢9: возврат пакета тилов, который не начислялся.

billing записывает несоответствующий платёж (Stars: заказ `paid` без `billing.order.paid.v1`) и возвращает его —
`billing.order.refunded.v1` приходит без предшествующей оплаты. Раньше такой возврат повторялся около суток
(TransientError) и уходил в DLQ; теперь gamification подтверждает его сразу (`game.til_pack.reversed.v1 {outcome:
not_credited}`) и оставляет строку-«надгробие» `til_orders` со статусом `not_credited` (без тилов, операции и даты
начисления): если оплата того же заказа всё же придёт позже (доставка не по порядку), тилы по возвращённому заказу
не начисляются.

- til_orders.status + `not_credited`; `til`, `op_id`, `credited_at` — NULL ровно у `not_credited`
  (ck_til_orders_not_credited).

downgrade: строки `not_credited` удаляются, ограничения и NOT NULL — как в 0003.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-28
"""
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

STATUSES_V1 = "'credited','reversed','tils_spent'"
STATUSES_V2 = "'credited','reversed','tils_spent','not_credited'"
NOT_CREDITED = "(status = 'not_credited') = (til IS NULL AND op_id IS NULL AND credited_at IS NULL)"


def upgrade() -> None:
    op.drop_constraint("ck_til_orders_status", "til_orders", type_="check")
    op.create_check_constraint("ck_til_orders_status", "til_orders", f"status IN ({STATUSES_V2})")
    for column in ("til", "op_id", "credited_at"):
        op.alter_column("til_orders", column, nullable=True)
    op.create_check_constraint("ck_til_orders_not_credited", "til_orders", NOT_CREDITED)


def downgrade() -> None:
    op.execute("DELETE FROM til_orders WHERE status = 'not_credited'")
    op.drop_constraint("ck_til_orders_not_credited", "til_orders", type_="check")
    for column in ("til", "op_id", "credited_at"):
        op.alter_column("til_orders", column, nullable=False)
    op.drop_constraint("ck_til_orders_status", "til_orders", type_="check")
    op.create_check_constraint("ck_til_orders_status", "til_orders", f"status IN ({STATUSES_V1})")
