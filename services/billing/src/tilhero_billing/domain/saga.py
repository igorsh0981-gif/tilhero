"""Сага удаления (INTERNAL_API §1.16, AT-101, В15): consumer user.deletion.requested.v1 (только identity-consent).

Аккаунт: ДО удаления данных — живая подписка Stars отменяется через bot-gateway (`edit … is_canceled: true`; bot-gateway
находит Telegram ID через identity-consent — тот отдаёт его и для удаляемого аккаунта, пока billing не подтвердил
удаление). Затем под блокировкой аккаунта и `SET LOCAL tilhero.deletion = 'on'`: заказы pending → cancelled, их
created-транзакции → cancelled (order_closed); активный период → revoked (deletion) без возврата; удаляются реестр
минут, удержания, остатки, периоды, заявки «четыре глаза», строки learners, ключи идемпотентности ученика и ответы
команд сотрудников, где есть его id; заказы, транзакции, возвраты, подписки Stars, фискальные чеки сохраняются
обезличенными (account_id, beneficiary_id → NULL).

Отмена подписки Stars не удалась (ревью s8 🟡4) — данные всё равно удаляются, но **подтверждение billing не
отправляется**: задача отмены (domain/stars_tasks, reason deletion, с account_id удаляемого) повторяется tick'ом;
ACK — после успешной отмены или решения сотрудника (разбор пункта stars_subscription_desync, который заводится после
STARS_CANCEL_ATTEMPTS попыток). Так же сага ждёт живые задачи отмены по подпискам аккаунта (возврат, несоответствие).

Детский профиль: заказы с получателем-ребёнком в pending → cancelled (их created-транзакции → cancelled order_closed),
created-транзакции истёкших заказов — тоже; learner_id в реестре и удержаниях → NULL (активные удержания — снять),
заказы с получателем-ребёнком → beneficiary_id NULL, строка learners — удалить. Платёж Stars по такому заказу позже —
служебный заказ на плательщика и пункт paid_after_deletion (возврат сотрудником).

→ ACK `user.domain.deleted.v1 {domain: billing, mode: anonymized}`. Платёж после удаления — пункт
`paid_after_deletion` (PaymentPort). Повтор саги — снова ACK (если задач отмены не осталось)."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime

from sqlalchemy import Text, delete, func, select, text, update
from sqlalchemy import cast as sql_cast
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from tilhero_billing import clients
from tilhero_billing.domain import adapters, minutes, periods, stars_tasks
from tilhero_billing.domain.common import DOMAIN_DELETED, emit_event, lock_account
from tilhero_billing.models import (
    Adjustment,
    DeletedUser,
    Idempotency,
    Learner,
    MinuteHold,
    MinuteLedger,
    Order,
    Period,
    PeriodBalance,
    ProviderTransaction,
    StarsSubscription,
)
from tilhero_billing.settings import Settings
from tilhero_common.app import Runtime

log = logging.getLogger("tilhero.billing.saga")


async def cancel_stars_before(rt: Runtime, user_id: uuid.UUID) -> str | None:
    """Вне транзакции, до удаления данных: отменить автопродление живой подписки Stars аккаунта. → код ошибки или
    None (нет подписки / отменена)."""
    async with rt.transaction() as db:
        row = await db.get(Learner, user_id)
        if row is not None and row.kind == "child":
            return None
        sub = await periods.live_stars(db, user_id)
        if sub is None or sub.status == "canceled":
            return None
        charge = sub.first_charge_id
    try:
        await adapters.edit_star_subscription(rt, user_id, charge, is_canceled=True)
    except clients.StarsGatewayError as exc:
        return exc.code
    return None


async def delete_user_data(db: AsyncSession, user_id: uuid.UUID, request_id: uuid.UUID, now: datetime, *,
                           stars_error: str | None = None, causation_id: str | None = None,
                           settings: Settings | None = None) -> bool:
    """→ True — подтверждение (ACK) отправлено; False — ждёт отмены автопродления Stars (задачи stars_tasks)."""
    row = await db.get(Learner, user_id)
    child = row is not None and row.kind == "child"
    account = row.account_id if child and row is not None else user_id
    await lock_account(db, account)
    await db.execute(text("SET LOCAL tilhero.deletion = 'on'"))
    if child:
        await _child(db, user_id, now)
    else:
        await _account(db, user_id, request_id, now, stars_error, settings)
    await _staff_responses(db, user_id)
    await db.execute(text("SET LOCAL tilhero.deletion = 'off'"))
    await db.execute(insert(DeletedUser).values(user_id=user_id, request_id=request_id, deleted_at=now)
                     .on_conflict_do_nothing(index_elements=["user_id"]))
    if not child and await stars_tasks.attach_deletion(db, user_id, request_id):
        log.warning("deletion ack postponed: stars autorenew cancel pending",
                    extra={"code": "DELETION_ACK_WAITS_STARS_CANCEL"})
        return False
    await emit_event(db, DOMAIN_DELETED, {"user_id": str(user_id), "request_id": str(request_id),
                                          "domain": "billing", "mode": "anonymized"}, causation_id=causation_id)
    return True


async def _account(db: AsyncSession, account: uuid.UUID, request_id: uuid.UUID, now: datetime,
                   stars_error: str | None, settings: Settings | None) -> None:
    subs = (await db.execute(select(StarsSubscription).where(StarsSubscription.account_id == account)
                             .with_for_update())).scalars().all()
    for sub in subs:
        if sub.purpose == "sale" and sub.status in ("active", "failed"):
            if stars_error is None:
                sub.status = "canceled"
            else:
                # отменить не вышло: повтор tick'ом, ACK — после успеха или решения сотрудника
                await stars_tasks.schedule(db, sub, account, "deletion", now, deletion=(account, request_id),
                                           failed_with=stars_error, settings=settings)
        sub.account_id, sub.updated_at = None, now
    pending = (await db.execute(select(Order).where(Order.account_id == account, Order.status == "pending")
                                .with_for_update())).scalars().all()
    for order in pending:
        order.status, order.closed_at = "cancelled", now
        await db.execute(update(ProviderTransaction).where(
            ProviderTransaction.order_id == order.order_id, ProviderTransaction.state == "created")
            .values(state="cancelled", cancel_reason="order_closed", cancelled_at=now))
    await db.flush()
    active = await periods.active_period(db, account)
    if active is not None:
        await periods.revoke(db, active, reason="deletion", ref="deletion", ref_kind="deletion", actor="system",
                             now=now, emit=False)
    period_ids = select(Period.period_id).where(Period.account_id == account)
    await db.execute(delete(MinuteLedger).where(MinuteLedger.account_id == account))
    await db.execute(delete(MinuteHold).where(MinuteHold.account_id == account))
    await db.execute(delete(PeriodBalance).where(PeriodBalance.period_id.in_(period_ids)))
    await db.execute(delete(Period).where(Period.account_id == account))
    await db.execute(delete(Adjustment).where(Adjustment.account_id == account))
    await db.execute(update(Order).where(Order.account_id == account).values(account_id=None))
    await db.execute(update(Order).where(Order.beneficiary_id == account).values(beneficiary_id=None))
    await db.execute(delete(Learner).where(Learner.user_id == account))
    await db.execute(delete(Idempotency).where(Idempotency.actor == str(account)))


async def _child(db: AsyncSession, child: uuid.UUID, now: datetime) -> None:
    # открытые заказы с получателем-ребёнком — отменить (как у аккаунта): провести их потом нельзя, платёж Stars по
    # ним — служебный заказ на плательщика и пункт сверки (PaymentService)
    orders = (await db.execute(select(Order).where(Order.beneficiary_id == child,
                                                   Order.status.in_(("pending", "expired")))
                               .with_for_update())).scalars().all()
    for order in orders:
        if order.status == "pending":
            order.status, order.closed_at = "cancelled", now
        await db.execute(update(ProviderTransaction).where(
            ProviderTransaction.order_id == order.order_id, ProviderTransaction.state == "created")
            .values(state="cancelled", cancel_reason="order_closed", cancelled_at=now))
    await db.flush()
    holds = (await db.execute(select(MinuteHold).where(MinuteHold.learner_id == child, MinuteHold.status == "active")
                              .with_for_update())).scalars().all()
    for h in holds:
        await minutes.release_hold(db, h, status="expired", at=now)
    await db.execute(update(MinuteHold).where(MinuteHold.learner_id == child).values(learner_id=None))
    await db.execute(update(MinuteLedger).where(MinuteLedger.learner_id == child).values(learner_id=None))
    await db.execute(update(Order).where(Order.beneficiary_id == child).values(beneficiary_id=None))
    await db.execute(delete(Learner).where(Learner.user_id == child))


async def _staff_responses(db: AsyncSession, user_id: uuid.UUID) -> None:
    """Сохранённые ответы команд сотрудников (Idempotency-Key, до 30 дней), где есть id ученика (заявки «четыре
    глаза», карточки и т. п.), — удалить вместе с его данными."""
    await db.execute(delete(Idempotency).where(
        Idempotency.actor != str(user_id),
        func.strpos(sql_cast(Idempotency.response, Text), str(user_id)) > 0))
