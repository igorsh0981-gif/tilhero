"""Отложенная отмена автопродления подписки Stars (ревью s8: 🔴1в, 🟡3, 🟡4) — таблица `stars_subscription_tasks`.

Отмена — bot-gateway `POST /internal/v1/stars/subscriptions/edit {is_canceled: true}` (editUserStarSubscription), всегда
вне транзакции БД. Задача заводится, когда отменить нужно, а с первого раза не вышло или нельзя ждать ответа:
- `unmatched` — первый платёж подписки с несоответствием (чужой плательщик, сумма, дубль): подписка записана
  (purpose unmatched) и автопродление отменяется сразу фоном после фиксации платежа; повтор — tick;
- `refund` — возврат подписки прошёл, а отмена автопродления не удалась (или после возврата пришло продление);
- `deletion` — сага удаления: отмена до удаления данных не удалась; **подтверждение удаления billing
  (`user.domain.deleted.v1`) уходит только после закрытия всех задач аккаунта** — успехом или решением сотрудника.

Повтор — `run_due` из tick: пауза растёт от STARS_CANCEL_RETRY_MINUTES вдвое до STARS_CANCEL_RETRY_MAX_MINUTES и не
прекращается до успеха или решения сотрудника. Пункт сверки `stars_subscription_desync` (dedup `stars_task:<task_id>`):
`refund` и `unmatched` — после первой неудачи; `deletion` — после STARS_CANCEL_ATTEMPTS попыток; постоянная ошибка
(`STARS_PAYER_UNKNOWN`, `TELEGRAM_ERROR`) — сразу. Решение сотрудника — разбор этого пункта (`resolve`): задача
закрывается как `resolved`, сага получает подтверждение. Успех закрывает задачу (`done`) и сам разбирает пункт.

account_id задачи — аккаунт плательщика (bot-gateway находит Telegram ID по нему; identity-consent отдаёт его и для
удаляемого аккаунта до ACK billing); при закрытии обнуляется. В логах — только коды, без Telegram ID и charge id.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timedelta
from typing import Any, Final, cast

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from tilhero_billing import clients
from tilhero_billing.domain import adapters, periods
from tilhero_billing.domain.common import (
    DOMAIN_DELETED,
    STARS_SUB_CHANGED,
    emit_event,
    is_deleted,
    iso_req,
    lock_account,
    now_of,
    recon_item,
)
from tilhero_billing.models import ReconciliationItem, StarsSubscription, StarsSubscriptionTask
from tilhero_billing.settings import Settings
from tilhero_common.app import Runtime

log = logging.getLogger("tilhero.billing.stars_tasks")

STARS: Final = "telegram_stars"
# повтор не поможет: Telegram ID аккаунта неизвестен или Telegram отказал (подписка не найдена и т. п.)
PERMANENT: Final = frozenset({"STARS_PAYER_UNKNOWN", "TELEGRAM_ERROR"})
ITEM_PREFIX: Final = "stars_task:"
_KICKS: Final = "billing_stars_kicks"


def item_key(task_id: uuid.UUID) -> str:
    return f"{ITEM_PREFIX}{task_id}"


def backoff(settings: Settings, attempts: int) -> timedelta:
    minutes = settings.stars_cancel_retry_minutes * 2 ** max(attempts - 1, 0)
    return timedelta(minutes=min(minutes, settings.stars_cancel_retry_max_minutes))


async def pending_for(db: AsyncSession, subscription_id: uuid.UUID) -> StarsSubscriptionTask | None:
    return await db.scalar(select(StarsSubscriptionTask).where(
        StarsSubscriptionTask.subscription_id == subscription_id, StarsSubscriptionTask.status == "pending")
        .with_for_update().execution_options(populate_existing=True))


async def schedule(db: AsyncSession, sub: StarsSubscription, account_id: uuid.UUID | None, reason: str,
                   now: datetime, *, deletion: tuple[uuid.UUID, uuid.UUID] | None = None,
                   failed_with: str | None = None, settings: Settings | None = None) -> StarsSubscriptionTask | None:
    """Задача отмены автопродления подписки (одна живая на подписку — повтор возвращает её же). account_id None —
    отменить нечем (Telegram ID ищется по аккаунту) → None, пункт сверки заводит вызывающий. failed_with — код уже
    неудавшейся первой попытки (сага, возврат): следующая — через паузу."""
    task = await pending_for(db, sub.subscription_id)
    if task is None:
        if account_id is None:
            return None
        await db.execute(insert(StarsSubscriptionTask).values(
            task_id=uuid.uuid4(), subscription_id=sub.subscription_id, account_id=account_id, reason=reason,
            status="pending", attempts=0, next_attempt_at=now, created_at=now, updated_at=now)
            .on_conflict_do_nothing(index_elements=["subscription_id"], index_where=text("status = 'pending'")))
        task = await pending_for(db, sub.subscription_id)
        assert task is not None
    elif task.account_id is None:
        task.account_id = account_id
    if deletion is not None:
        task.deletion_user_id, task.deletion_request_id = deletion
    if failed_with is not None and settings is not None:
        task.attempts = max(int(task.attempts), 1)
        task.last_error = failed_with[:64]
        task.next_attempt_at = now + backoff(settings, int(task.attempts))
        if task.reason != "deletion" or failed_with in PERMANENT:
            await _item(db, task, sub, failed_with, now)
    task.updated_at = now
    await db.flush()
    return task


async def attach_deletion(db: AsyncSession, account_id: uuid.UUID, request_id: uuid.UUID) -> int:
    """Сага: живые задачи отмены по подпискам аккаунта (возврат, несоответствие) — подтверждение удаления ждёт и их.
    → сколько задач ждёт."""
    res = await db.execute(update(StarsSubscriptionTask).where(
        StarsSubscriptionTask.status == "pending",
        (StarsSubscriptionTask.account_id == account_id) | (StarsSubscriptionTask.deletion_user_id == account_id))
        .values(deletion_user_id=account_id, deletion_request_id=request_id))
    return int(getattr(res, "rowcount", 0) or 0)


async def deletion_pending(db: AsyncSession, user_id: uuid.UUID) -> int:
    return int(await db.scalar(select(func.count()).select_from(StarsSubscriptionTask).where(
        StarsSubscriptionTask.deletion_user_id == user_id, StarsSubscriptionTask.status == "pending")) or 0)


async def _ack(db: AsyncSession, task: StarsSubscriptionTask, causation_id: str | None = None) -> None:
    """Подтверждение удаления billing — когда у удаляемого аккаунта не осталось живых задач отмены."""
    if task.deletion_user_id is None or task.deletion_request_id is None:
        return
    if await deletion_pending(db, task.deletion_user_id):
        return
    await emit_event(db, DOMAIN_DELETED, {"user_id": str(task.deletion_user_id),
                                          "request_id": str(task.deletion_request_id),
                                          "domain": "billing", "mode": "anonymized"}, causation_id=causation_id)
    log.info("deletion acknowledged after stars cancel", extra={"code": "DELETION_ACK_DEFERRED_DONE"})


async def close(db: AsyncSession, task: StarsSubscriptionTask, now: datetime, status: str) -> None:
    """Закрыть задачу (done — отменено; resolved — решение сотрудника): account_id обнуляется, сага — ACK."""
    task.status, task.closed_at, task.updated_at, task.account_id = status, now, now, None
    await db.flush()
    if status == "done":
        item = await db.scalar(select(ReconciliationItem).where(
            ReconciliationItem.dedup_key == item_key(task.task_id), ReconciliationItem.status == "open")
            .with_for_update())
        if item is not None:
            item.status, item.resolved_by, item.resolved_by_name = "resolved", "system", "Система"
            item.resolved_at, item.note = now, "Автопродление отменено повторной попыткой"
            await db.flush()
    await _ack(db, task)


async def close_pending(db: AsyncSession, subscription_id: uuid.UUID, now: datetime) -> None:
    """Автопродление отменено иначе (возврат отменил его сам, пользователь выключил) — живая задача закрывается."""
    task = await pending_for(db, subscription_id)
    if task is not None:
        await close(db, task, now, "done")


async def mark_canceled(db: AsyncSession, sub: StarsSubscription, now: datetime) -> None:
    """Автопродление выключено: active | failed → canceled (подписка живёт до expires_at); refunded/ended не трогаются.
    Подписке ученика (sale) — событие и тариф; служебной (unmatched) — без событий."""
    if sub.status not in ("active", "failed"):
        return
    sub.status, sub.updated_at = "canceled", now
    await db.flush()
    if sub.purpose == "sale" and sub.account_id is not None and not await is_deleted(db, sub.account_id):
        await emit_event(db, STARS_SUB_CHANGED, {
            "account_id": str(sub.account_id), "subscription_id": str(sub.subscription_id), "status": "canceled",
            "expires_at": iso_req(sub.expires_at), "changed_at": iso_req(now)})
        await periods.emit_access(db, sub.account_id, now)


async def _item(db: AsyncSession, task: StarsSubscriptionTask, sub: StarsSubscription, code: str,
                now: datetime) -> None:
    await recon_item(db, "stars_subscription_desync", item_key(task.task_id), at=now, provider=STARS,
                     order_id=sub.first_order_id,
                     details={"reason": f"cancel_failed_on_{task.reason}", "code": code[:40],
                              "attempts": int(task.attempts), "subscription_id": str(sub.subscription_id),
                              "task_id": str(task.task_id), "deletion": task.deletion_request_id is not None})


async def attempt(rt: Runtime, task_id: uuid.UUID) -> bool:
    """Одна попытка отмены (bot-gateway — вне транзакции БД). → True — отменено (задача закрыта)."""
    settings = cast(Settings, rt.settings)
    async with rt.transaction() as db:
        task = await db.get(StarsSubscriptionTask, task_id, populate_existing=True)
        if task is None or task.status != "pending" or task.account_id is None:
            return False
        sub = await db.get(StarsSubscription, task.subscription_id, populate_existing=True)
        assert sub is not None
        account, charge, sub_id = task.account_id, sub.first_charge_id, sub.subscription_id
    error: str | None = None
    try:
        await adapters.edit_star_subscription(rt, account, charge, is_canceled=True)
    except clients.StarsGatewayError as exc:
        error = exc.code
    except Exception as exc:  # сеть и прочее — временно
        log.warning("stars cancel attempt failed", extra={"error_type": type(exc).__name__})
        error = "STARS_UNAVAILABLE"
    now = now_of(rt)
    async with rt.transaction() as db:
        owner = await db.scalar(select(StarsSubscription.account_id).where(
            StarsSubscription.subscription_id == sub_id))
        if owner is not None:
            await lock_account(db, owner)
        task = await db.get(StarsSubscriptionTask, task_id, with_for_update=True, populate_existing=True)
        if task is None or task.status != "pending":
            return error is None
        sub = await db.get(StarsSubscription, sub_id, with_for_update=True, populate_existing=True)
        assert sub is not None
        if error is None:
            await mark_canceled(db, sub, now)
            await close(db, task, now, "done")
            log.info("stars autorenew canceled", extra={"code": "STARS_CANCEL_DONE", "reason": task.reason})
            return True
        task.attempts = int(task.attempts) + 1
        task.last_error, task.updated_at = error[:64], now
        task.next_attempt_at = now + backoff(settings, int(task.attempts))
        await db.flush()
        if task.reason != "deletion" or task.attempts >= settings.stars_cancel_attempts or error in PERMANENT:
            await _item(db, task, sub, error, now)
        log.warning("stars autorenew cancel postponed", extra={"code": error[:40], "reason": task.reason,
                                                                "attempt": int(task.attempts)})
        return False


async def run_due(rt: Runtime, now: datetime, batch: int) -> dict[str, int]:
    """tick: попытки по задачам, чьё время пришло (по очереди — bot-gateway не заваливаем)."""
    async with rt.transaction() as db:
        ids = list((await db.execute(select(StarsSubscriptionTask.task_id).where(
            StarsSubscriptionTask.status == "pending", StarsSubscriptionTask.next_attempt_at <= now,
            StarsSubscriptionTask.account_id.is_not(None))
            .order_by(StarsSubscriptionTask.next_attempt_at).limit(batch))).scalars().all())
    done = failed = 0
    for task_id in ids:
        try:
            ok = await attempt(rt, task_id)
        except Exception as exc:  # одна задача не роняет tick
            log.error("stars cancel task failed", extra={"error_type": type(exc).__name__})
            ok = False
        done, failed = (done + 1, failed) if ok else (done, failed + 1)
    return {"done": done, "postponed": failed}


async def on_item_resolved(db: AsyncSession, item: ReconciliationItem, now: datetime) -> bool:
    """Сотрудник разобрал пункт задачи (отменил вручную / решил иначе): задача → resolved, сага — ACK."""
    if not item.dedup_key.startswith(ITEM_PREFIX):
        return False
    try:
        task_id = uuid.UUID(item.dedup_key.removeprefix(ITEM_PREFIX))
    except ValueError:
        return False
    task = await db.get(StarsSubscriptionTask, task_id, with_for_update=True, populate_existing=True)
    if task is None or task.status != "pending":
        return False
    await close(db, task, now, "resolved")
    return True


# ---------------------------------------------------------------- немедленная попытка фоном (после фиксации)


def kick(rt: Runtime, task_ids: list[uuid.UUID]) -> None:
    """Первая попытка — фоном, чтобы не задерживать ответ bot-gateway (он ждёт billing ≤ 5 с); сбой — повтор tick."""
    if not task_ids:
        return
    running: set[asyncio.Task[Any]] | None = getattr(rt, _KICKS, None)
    if running is None:
        running = set()
        setattr(rt, _KICKS, running)
    for task_id in task_ids:
        job = asyncio.create_task(_safe_attempt(rt, task_id), name="stars-cancel")
        running.add(job)
        job.add_done_callback(running.discard)


async def _safe_attempt(rt: Runtime, task_id: uuid.UUID) -> None:
    try:
        await attempt(rt, task_id)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # повторит tick
        log.warning("stars cancel kick failed", extra={"error_type": type(exc).__name__})


async def drain(rt: Runtime) -> None:
    """Дождаться фоновых попыток (тесты, остановка сервиса)."""
    running: set[asyncio.Task[Any]] = getattr(rt, _KICKS, None) or set()
    while running:
        await asyncio.gather(*list(running), return_exceptions=True)


async def on_shutdown(rt: Runtime) -> None:
    for job in list(getattr(rt, _KICKS, None) or ()):
        job.cancel()
    await drain(rt)
