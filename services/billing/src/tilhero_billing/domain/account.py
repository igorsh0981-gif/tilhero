"""API ученика и lessons над аккаунтом (INTERNAL_API §1.10, §1.11, §1.17): каталог и подписка по каналу, история
минут, пробный период, автопродление подписки Stars, удержания и доступ.

Анти-стиринг: канал miniapp не видит цен в сумах, фиатных провайдеров, заказов сайта, источника и цены периодов сайта
(только статус подписки и минуты); stars_subscription и пробный — только в miniapp."""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from tilhero_billing import clients
from tilhero_billing.domain import adapters, catalog, learners, minutes, periods
from tilhero_billing.domain.catalog import Catalog
from tilhero_billing.domain.common import (
    FEATURES,
    STARS_SUB_CHANGED,
    cursor_int,
    emit_audit,
    emit_event,
    encode_cursor,
    is_deleted,
    iso,
    iso_req,
    lock_account,
    now_of,
    staff_ref,
    stars_subscription_not_found,
    stars_unavailable,
    trial_not_available,
    trial_used,
    user_deleted,
)
from tilhero_billing.domain.learners import Caller
from tilhero_billing.models import BulkRun, Learner, MinuteHold, MinuteLedger, Period, StarsSubscription
from tilhero_billing.providers.base import FIAT_PROVIDERS
from tilhero_billing.settings import Settings
from tilhero_common.app import Runtime
from tilhero_common.errors import conflict
from tilhero_common.internal_auth import Actor

log = logging.getLogger("tilhero.billing.account")


def sales_enabled(settings: Settings, channel: str) -> bool:
    if channel == "web":
        return settings.payments_enabled and any(settings.provider_enabled(p) for p in FIAT_PROVIDERS)
    return settings.provider_enabled("telegram_stars")


def _product_view(p: dict[str, Any], channel: str, price: int) -> dict[str, Any]:
    sub = p.get("kind") == "subscription"
    view = {"code": p["code"], "kind": p["kind"], "title": p.get("title") or {},
            "description": p.get("description") if isinstance(p.get("description"), dict) else None,
            "days": p.get("days") if sub else None, "minutes": p.get("minutes") if sub else None,
            "features": list(p.get("features") or []) if sub else [],
            "til": p.get("til") if not sub else None}
    if channel == "web":
        view["price"] = {"tiyin": price}
    else:
        view["price"] = {"stars": price, "mode": p.get("stars_mode") or "one_time"}
    return view


async def catalog_view(db: AsyncSession, caller: Caller, settings: Settings) -> dict[str, Any]:
    """GET /me/billing/catalog: miniapp — только товары с ценой в Stars и только Stars; web — только сумы и
    включённые Payme / Click / Uzum, в stage/prod — только товары с реквизитами чека (`catalog.web_sellable`,
    релиз 8.1). Детский профиль — products: [], payer_required: true (без цен)."""
    cat = await catalog.active_catalog(db)
    info = await learners.payer_info(db, caller)
    web = caller.channel == "web"
    providers = [p for p in FIAT_PROVIDERS if settings.provider_enabled(p)] if web else (
        ["telegram_stars"] if settings.provider_enabled("telegram_stars") else [])
    products: list[dict[str, Any]] = []
    if cat is not None and not caller.child_profile:
        own = catalog.audience_of(await learners.effective_band(db, caller), False)
        for p in cat.products():
            price = catalog.channel_price(p, caller.channel)
            if p.get("status") != "on_sale" or price is None:
                continue
            if web and not catalog.web_sellable(p, cat, settings):
                continue
            audiences = p.get("audiences") or []
            if own not in audiences and not (p.get("kind") == "til_pack" and "kids" in audiences):
                continue
            products.append(_product_view(p, caller.channel, price))
    out: dict[str, Any] = {
        "sales_enabled": sales_enabled(settings, caller.channel), "providers": providers,
        "offer": cat.offer if cat is not None else {"version": "", "url": ""}, "products": products,
        "payer_required": info.payer_required, "can_pay": info.can_pay, "consent_required": info.consent_required}
    if not web:
        out["trial"] = None if caller.child_profile or cat is None else await _trial_view(db, caller, cat)
    return out


async def _trial_view(db: AsyncSession, caller: Caller, cat: Catalog) -> dict[str, Any]:
    trial = cat.trial
    return {"available": await _trial_available(db, caller.account_id, cat),
            "days": int(trial.get("days") or 0), "minutes": int(trial.get("minutes") or 0)}


async def _trial_available(db: AsyncSession, account_id: uuid.UUID, cat: Catalog | None) -> bool:
    if cat is None or not cat.trial.get("enabled"):
        return False
    st = await periods.account_state(db, account_id)
    return not st.trial_used and not st.paid_active


async def subscription_view(db: AsyncSession, caller: Caller, settings: Settings, now: datetime) -> dict[str, Any]:
    """SubscriptionView (bff.ts) / WebSubscriptionView (web.ts). Детскому профилю — статус семьи без цен."""
    cat = await catalog.active_catalog(db)
    info = await learners.payer_info(db, caller)
    st = await periods.account_state(db, caller.account_id)
    plan = None
    if st.active is not None:
        title = await _plan_title(db, st.active, cat)
        plan = {"code": st.active.product_code, "title": title}
    nxt = st.scheduled[0] if st.scheduled else None
    stars = st.stars
    expiring = bool(st.active is not None and st.active.ends_at is not None and not st.scheduled
                    and st.active.ends_at - now <= timedelta(days=(cat.limits["expiring_days"] if cat else 3))
                    and not (stars is not None and stars.status == "active"))
    out: dict[str, Any] = {
        "status": st.status, "plan": plan, "period": periods.period_view(st.active, st.balance),
        "next_period": {"days": int(nxt.days), "minutes_granted": int(nxt.minutes_granted), "starts_at": None}
        if nxt is not None else None,
        "features": st.features, "expiring": expiring,
        "minutes_exhausted": st.active is not None and st.minutes_left <= 0,
        "payer_required": info.payer_required, "can_pay": info.can_pay,
        "sales_enabled": sales_enabled(settings, caller.channel)}
    if caller.channel != "web":
        out["trial_available"] = not caller.child_profile and info.can_pay and await _trial_available(
            db, caller.account_id, cat)
        out["stars_subscription"] = None if caller.child_profile or stars is None else {
            "status": stars.status, "auto_renew": stars.status == "active", "expires_at": iso(stars.expires_at),
            "amount_stars": int(stars.amount_stars)}
    return out


async def _plan_title(db: AsyncSession, period: Period, cat: Catalog | None) -> dict[str, str]:
    if period.source == "trial":
        return {"ru": "Пробный период", "uz": "Sinov davri"}
    if period.source == "grant":
        return {"ru": "Подписка от поддержки", "uz": "Qoʻllab-quvvatlash obunasi"}
    if period.order_id is not None:
        from tilhero_billing.models import Order

        snap = await db.scalar(select(Order.product_snapshot).where(Order.order_id == period.order_id))
        title = (snap or {}).get("title") if isinstance(snap, dict) else None
        if isinstance(title, dict):
            code = period.product_code
            return {"ru": str(title.get("ru") or code), "uz": str(title.get("uz") or code)}
    product = cat.product(period.product_code) if cat is not None else None
    title = product.get("title") if product else None
    return dict(title) if isinstance(title, dict) else {"ru": period.product_code, "uz": period.product_code}


async def minutes_page(db: AsyncSession, caller: Caller, cursor: str | None, limit: int
                       ) -> tuple[list[dict[str, Any]], str | None]:
    """История минут аккаунта (новые сверху) без комментариев сотрудников: learner self | child | null."""
    stmt = select(MinuteLedger).where(MinuteLedger.account_id == caller.account_id)
    after = cursor_int(cursor)
    if after is not None:
        stmt = stmt.where(MinuteLedger.seq < after)
    rows = list((await db.execute(stmt.order_by(MinuteLedger.seq.desc()).limit(limit + 1))).scalars().all())
    items = []
    for r in rows[:limit]:
        who = None if r.learner_id is None else ("self" if r.learner_id == caller.learner_id else "child")
        items.append({"at": iso(r.created_at), "kind": r.kind, "minutes": int(r.minutes), "ref_kind": r.ref_kind,
                      "learner": who, "period_id": str(r.period_id)})
    nxt = encode_cursor(rows[limit - 1].seq) if len(rows) > limit else None
    return items, nxt


# ---------------------------------------------------------------- пробный период


async def grant_trial(db: AsyncSession, account_id: uuid.UUID, cat: Catalog, now: datetime, *,
                      reason: str = "trial") -> Period | None:
    """Пробный: один раз на аккаунт (uq_period_trial), без активного оплаченного/выданного периода."""
    await periods.ensure_current(db, account_id, now)
    st = await periods.account_state(db, account_id)
    if st.trial_used or st.paid_active:
        return None
    trial = cat.trial
    feats = [f for f in trial.get("features") or [] if f in FEATURES] or list(FEATURES)
    return await periods.add_period(db, account_id, source="trial", product_code="trial",
                                    catalog_version=cat.version, days=int(trial["days"]),
                                    minutes_granted=int(trial["minutes"]), features=feats, mode="now", now=now,
                                    reason=reason)


async def start_trial(db: AsyncSession, caller: Caller, now: datetime) -> None:
    """POST /me/billing/trial (вызывающий держит блокировку аккаунта): плательщик, канал miniapp, пробный включён,
    не был у аккаунта (409 TRIAL_USED), нет активного оплаченного или выданного (409 TRIAL_NOT_AVAILABLE)."""
    if caller.channel != "miniapp":
        raise trial_not_available()
    if await is_deleted(db, caller.account_id):
        raise user_deleted()
    learners.require_payer(await learners.payer_info(db, caller))
    cat = await catalog.active_catalog(db)
    if cat is None or not cat.trial.get("enabled"):
        raise trial_not_available()
    await periods.ensure_current(db, caller.account_id, now)
    st = await periods.account_state(db, caller.account_id)
    if st.trial_used:
        raise trial_used()
    if st.paid_active:
        raise trial_not_available()
    await grant_trial(db, caller.account_id, cat, now)


TRIALS_RUN = "trials_grant_all"


def trials_run_view(run: BulkRun) -> dict[str, Any]:
    """TrialsGrantAllResult (admin.ts: granted, skipped) + прогресс фонового прогона (status, error, времена)."""
    return {"granted": int(run.granted), "skipped": int(run.skipped), "status": run.status, "error": run.error,
            "started_at": iso(run.started_at), "updated_at": iso(run.updated_at), "finished_at": iso(run.finished_at),
            "requested_by": staff_ref(run.requested_by, run.requested_by_name), "reason": run.reason}


async def start_trials_grant(rt: Runtime, actor: Actor, reason: str) -> tuple[BulkRun, uuid.UUID | None]:
    """Разовая выдача пробного всем активным 14+ — фоном с отметкой прогресса (ревью s8 🟢11). → (прогон, worker_id
    нового прохода | None). Идёт — тот же прогресс, второй проход не запускается; завершён — тот же итог; прогон без
    отметки жизни дольше TRIALS_GRANT_STALE_MINUTES (перезапуск сервиса) или упавший — продолжается с курсора.
    Активного каталога нет (повторное ревью Н1) — 409 CATALOG_NOT_ACTIVE и запись аудита, прогон не создаётся: после
    активации команда выдаёт штатно."""
    settings = cast(Settings, rt.settings)
    now = now_of(rt)
    async with rt.transaction() as db:
        no_catalog = await catalog.active_catalog(db) is None
        if no_catalog:
            await emit_audit(db, actor, "billing.trials_grant_rejected", "billing_trials", "all",
                             after={"error": "CATALOG_NOT_ACTIVE"}, reason=reason, at=now)
    if no_catalog:
        raise catalog.catalog_not_active()
    async with rt.transaction() as db:
        await db.execute(insert(BulkRun).values(
            name=TRIALS_RUN, status="running", cursor=None, granted=0, skipped=0, worker_id=None,
            requested_by=actor.id[:80], requested_by_name=(actor.name or "")[:120] or None, reason=reason[:500],
            started_at=now, updated_at=now - timedelta(days=1), finished_at=None)
            .on_conflict_do_nothing(index_elements=["name"]))
        run = await db.get(BulkRun, TRIALS_RUN, with_for_update=True, populate_existing=True)
        assert run is not None
        stale = now - timedelta(minutes=settings.trials_grant_stale_minutes)
        if run.status == "completed" or (run.status == "running" and run.updated_at > stale):
            return run, None
        worker = uuid.uuid4()
        run.status, run.worker_id, run.updated_at, run.finished_at, run.error = "running", worker, now, None, None
        await db.flush()
        return run, worker


async def trials_grant_progress(rt: Runtime) -> BulkRun | None:
    async with rt.transaction() as db:
        return await db.get(BulkRun, TRIALS_RUN, populate_existing=True)


async def grant_trials_all(rt: Runtime, batch: int, worker: uuid.UUID) -> None:
    """Проход фонового прогона с курсора: аккаунты проекции 14+ без пробного и без оплаченного периода. Отметка
    прогресса — после каждой пачки (курсор, счётчики, updated_at); чужой worker_id — прогон перехвачен, выход."""
    while True:
        async with rt.transaction() as db:
            run = await db.get(BulkRun, TRIALS_RUN, populate_existing=True)
            if run is None or run.worker_id != worker or run.status != "running":
                return
            stmt = select(Learner.user_id).where(Learner.kind == "account", Learner.age_band.in_(("14-17", "18+")))
            if run.cursor is not None:
                stmt = stmt.where(Learner.user_id > run.cursor)
            ids = list((await db.execute(stmt.order_by(Learner.user_id).limit(batch))).scalars().all())
            cat = await catalog.active_catalog(db)
        granted = skipped = 0
        if cat is not None:
            for account in ids:
                async with rt.transaction() as db:
                    await lock_account(db, account)
                    if await is_deleted(db, account):
                        skipped += 1
                        continue
                    if await grant_trial(db, account, cat, now_of(rt), reason="trial_grant") is None:
                        skipped += 1
                    else:
                        granted += 1
        now = now_of(rt)
        async with rt.transaction() as db:
            run = await db.get(BulkRun, TRIALS_RUN, with_for_update=True, populate_existing=True)
            if run is None or run.worker_id != worker or run.status != "running":
                return
            run.granted, run.skipped = int(run.granted) + granted, int(run.skipped) + skipped
            run.updated_at = now
            if cat is None:  # каталог пропал посреди прогона — не «завершён»: failed, повтор продолжит с курсора
                run.status, run.finished_at, run.worker_id, run.error = "failed", now, None, "CATALOG_NOT_ACTIVE"
                await emit_audit(db, None, "billing.trials_grant_failed", "billing_trials", "all",
                                 after={"granted": int(run.granted), "skipped": int(run.skipped),
                                        "error": "CATALOG_NOT_ACTIVE"}, reason=run.reason, at=now)
                return
            run.cursor = ids[-1] if ids else run.cursor
            if not ids or len(ids) < batch:
                run.status, run.finished_at, run.worker_id, run.error = "completed", now, None, None
                await emit_audit(db, None, "billing.trials_grant_completed", "billing_trials", "all",
                                 after={"granted": int(run.granted), "skipped": int(run.skipped)},
                                 reason=run.reason, at=now)
                return


async def run_trials_grant(rt: Runtime, batch: int, worker: uuid.UUID) -> None:
    """Обёртка фонового прохода: сбой — прогон failed (повтор команды продолжит с курсора)."""
    try:
        await grant_trials_all(rt, batch, worker)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        log.error("trials grant run failed", extra={"error_type": type(exc).__name__})
        async with rt.transaction() as db:
            run = await db.get(BulkRun, TRIALS_RUN, with_for_update=True, populate_existing=True)
            if run is not None and run.worker_id == worker and run.status == "running":
                run.status, run.finished_at, run.worker_id = "failed", now_of(rt), None
                run.error = type(exc).__name__[:64]
                await emit_audit(db, None, "billing.trials_grant_failed", "billing_trials", "all",
                                 after={"granted": int(run.granted), "skipped": int(run.skipped),
                                        "error": run.error}, reason=run.reason, at=now_of(rt))


# ---------------------------------------------------------------- автопродление подписки Stars


async def set_auto_renew(rt: Runtime, caller: Caller, auto_renew: bool) -> None:
    """Mini App: «Отключить/включить автопродление» → bot-gateway editUserStarSubscription → canceled | active."""
    if caller.channel != "miniapp":
        raise stars_subscription_not_found()
    async with rt.transaction() as db:
        if await is_deleted(db, caller.account_id):
            raise user_deleted()
        learners.require_payer(await learners.payer_info(db, caller))
        sub = await periods.live_stars(db, caller.account_id)
        if sub is None:
            raise stars_subscription_not_found()
        sub_id, charge = sub.subscription_id, sub.first_charge_id
    try:
        await adapters.edit_star_subscription(rt, caller.account_id, charge, is_canceled=not auto_renew)
    except clients.StarsGatewayError as exc:
        if exc.code == "STARS_PAYER_UNKNOWN":
            raise conflict("STARS_PAYER_UNKNOWN", "Плательщик неизвестен") from None
        raise stars_unavailable() from None
    now = now_of(rt)
    async with rt.transaction() as db:
        await lock_account(db, caller.account_id)
        sub_row = await db.get(StarsSubscription, sub_id, with_for_update=True, populate_existing=True)
        target = "active" if auto_renew else "canceled"
        if sub_row is None or sub_row.status not in periods.LIVE_STARS or sub_row.status == target:
            return
        sub_row.status, sub_row.updated_at = target, now
        await db.flush()
        await emit_event(db, STARS_SUB_CHANGED, {
            "account_id": str(caller.account_id), "subscription_id": str(sub_id), "status": target,
            "expires_at": iso_req(sub_row.expires_at), "changed_at": iso_req(now)})
        await periods.emit_access(db, caller.account_id, now)


# ---------------------------------------------------------------- удержания и доступ (lessons)


def _denied(reason: str) -> dict[str, Any]:
    return {"allowed": False, "reason": reason}


async def _resolve(db: AsyncSession, user_id: uuid.UUID) -> tuple[uuid.UUID, Learner | None]:
    account, row = await learners.account_of(db, user_id)
    return account, row


async def hold(rt: Runtime, user_id: uuid.UUID, feature: str, ref_kind: str, ref_id: uuid.UUID,
               minutes_planned: int) -> dict[str, Any]:
    """POST /internal/v1/holds: под блокировкой аккаунта — ensure_current → активный период с функцией → доступно ≥
    min_start_minutes (ai_lessons) / pair_min_minutes (pair_lessons) → удержание min(доступно, план). Повтор по
    (ref_kind, ref_id) — тот же ответ. Не зависит от флагов продаж."""
    now = now_of(rt)
    async with rt.transaction() as db:
        account, row = await _resolve(db, user_id)
        if learners.is_kids(row):
            return _denied("kids")
        await lock_account(db, account)
        if await is_deleted(db, account) or await is_deleted(db, user_id):
            return _denied("no_subscription")
        existing = await minutes.hold_by_ref(db, ref_kind, ref_id)
        if existing is not None:
            bal = await db.get(periods.PeriodBalance, existing.period_id, populate_existing=True)
            period = await db.get(Period, existing.period_id)
            return minutes.hold_view(existing, minutes.available(bal), period.ends_at if period else None)
        cat = await catalog.active_catalog(db)
        active = await periods.ensure_current(db, account, now)
        if active is None:
            return _denied("no_subscription")
        if feature not in active.features:
            return _denied("feature_not_in_plan")
        bal = await minutes.balance(db, active.period_id)
        free = minutes.available(bal)
        limits = cat.limits if cat is not None else {"min_start_minutes": 1, "pair_min_minutes": 10,
                                                      "hold_ttl_hours": 80}
        need = limits["pair_min_minutes"] if feature == "pair_lessons" else limits["min_start_minutes"]
        if bal is None or free < need or free <= 0:
            return _denied("minutes_exhausted")
        h = await minutes.create_hold(db, active, bal, learner_id=user_id, feature=feature, ref_kind=ref_kind,
                                      ref_id=ref_id, minutes=min(free, minutes_planned),
                                      expires_at=now + timedelta(hours=limits["hold_ttl_hours"]), at=now)
        return minutes.hold_view(h, minutes.available(bal), active.ends_at)


async def access(rt: Runtime, user_id: uuid.UUID, feature: str) -> dict[str, Any]:
    """GET /internal/v1/access/{user_id}?feature= → {allowed, reason, minutes_left} (приглашение в урок вдвоём)."""
    now = now_of(rt)
    async with rt.transaction() as db:
        account, row = await _resolve(db, user_id)
        if learners.is_kids(row):
            return {"allowed": False, "reason": "kids", "minutes_left": 0}
        await lock_account(db, account)
        if await is_deleted(db, account):
            return {"allowed": False, "reason": "no_subscription", "minutes_left": 0}
        active = await periods.ensure_current(db, account, now)
        if active is None:
            return {"allowed": False, "reason": "no_subscription", "minutes_left": 0}
        bal = await db.get(periods.PeriodBalance, active.period_id, populate_existing=True)
        left = minutes.available(bal)
        if feature not in active.features:
            return {"allowed": False, "reason": "feature_not_in_plan", "minutes_left": left}
        cat = await catalog.active_catalog(db)
        need = (cat.limits["pair_min_minutes"] if feature == "pair_lessons" else cat.limits["min_start_minutes"]) \
            if cat is not None else 1
        if left < need or left <= 0:
            return {"allowed": False, "reason": "minutes_exhausted", "minutes_left": left}
        return {"allowed": True, "reason": None, "minutes_left": left}


async def settle_event(db: AsyncSession, hold_id: uuid.UUID, billable: int, now: datetime, *,
                       causation_id: str | None) -> None:
    """Списание по событию завершения занятия (consumer): под блокировкой аккаунта удержания."""
    row = await db.get(MinuteHold, hold_id)
    if row is None:
        log.info("hold not found for settlement", extra={"code": "HOLD_NOT_FOUND"})
        return
    await lock_account(db, row.account_id)
    row = await db.get(MinuteHold, hold_id, with_for_update=True, populate_existing=True)
    if row is None:  # удержание удалено, пока ждали блокировку (сага удаления аккаунта) — списывать нечего
        log.info("hold gone before settlement", extra={"code": "HOLD_NOT_FOUND"})
        return
    cat = await catalog.active_catalog(db)
    await minutes.settle(db, row, billable, low_percent=cat.limits["low_minutes_percent"] if cat else 10, at=now,
                         causation_id=causation_id)

