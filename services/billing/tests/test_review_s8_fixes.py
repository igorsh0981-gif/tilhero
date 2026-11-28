"""Исправления по ревью бэкенда спринта 8 (docs/qa/sprint8-review-backend.md, раздел «Исправления»): каждый платёж Stars
— проведённая запись с возвратом сотрудником (🔴1а–1в), pre-checkout по оплаченной подписке (🟡2), отмена
автопродления при возврате (🟡3) и в саге (🟡4) с повтором tick'ом, фоновая выдача пробного (🟢11), сверка
stale_created (🟢12), settle_event без assert (🟢13), ключи сотрудников в саге (🟢16), откат каталога при черновике
(🟢18), deliver без получателя. Гонки и повторы — где уместно."""

from __future__ import annotations

import asyncio
import copy
import json
import uuid
from datetime import timedelta
from typing import Any

import pytest
from conftest import Env
from sqlalchemy import delete

from tilhero_billing.api import admin as admin_api
from tilhero_billing.domain import account, payments, ports, reconciliation, stars_tasks
from tilhero_billing.domain.common import lock_account
from tilhero_billing.domain.ports import StarsRecurrence
from tilhero_billing.models import MinuteHold, Order
from tilhero_billing.providers.base import InboundCall
from tilhero_billing.providers.telegram_stars import TelegramStarsAdapter

STARS = "telegram_stars"


async def _oid(env: Env, order_no: int) -> uuid.UUID:
    return (await env.one("SELECT order_id FROM orders WHERE order_no = :n", n=order_no))[0]  # type: ignore[no-any-return]


async def _paid(env: Env, charge: str, payload: str, amount: int, payer: uuid.UUID | None,
                recurring: StarsRecurrence | None = None) -> Any:
    view = await env.pay.paid(STARS, charge, payload, amount, payer_account_id=payer, recurring=recurring,
                              provider_time=env.now, meta={})
    await stars_tasks.drain(env.runtime)
    return view


async def _stars_sub(env: Env, a: uuid.UUID, charge: str) -> tuple[uuid.UUID, str]:
    o = await env.order(a, "plus_30d", expect=201)
    oid = await _oid(env, o["order_no"])
    await _paid(env, charge, f"o:{oid}", 250, a, StarsRecurrence(True, True, env.now + timedelta(days=30)))
    return oid, f"o:{oid}"


async def _items(env: Env, kind: str | None = None) -> list[Any]:
    rows = await env.sql("SELECT kind, status, dedup_key, details, order_id, txn_id FROM reconciliation_items "
                         "ORDER BY created_at")
    return [r for r in rows if kind is None or r[0] == kind]


async def _order_of_charge(env: Env, charge: str) -> Any:
    return await env.one(
        "SELECT o.order_id, o.purpose, o.status, o.account_id, o.ref_order_id, o.channel, o.stars_subscription_id "
        "FROM orders o JOIN provider_transactions t USING (order_id) WHERE t.provider_txn_id = :c", c=charge)


def _stars_call(env: Env, body: dict[str, Any]) -> InboundCall:
    return InboundCall(provider=STARS, operation="payment", method="POST", headers={},
                       body=json.dumps(body).encode(), content_type="application/json", client_ip=None,
                       received_at=env.now)


# ---------------------------------------------------------------- 🔴1а: детский профиль удалён при открытом заказе


async def test_child_deleted_with_open_order_payment_recorded_and_refundable(env: Env) -> None:
    parent = await env.account()
    child = uuid.uuid4()
    await env.profile(child, kind="child", age_band="6-9", guardian=parent)
    stars = await env.order(parent, "til_100", expect=201, beneficiary_id=str(child))
    oid = await _oid(env, stars["order_no"])
    web = await env.order(parent, "til_100", "payme", expect=201, beneficiary_id=str(child))
    await env.pay.create("payme", "pm-child", str(web["order_no"]), 500_000, env.now, {})
    await env.delete(child)
    # сага ребёнка закрыла открытые заказы с получателем-ребёнком и их попытки (как у аккаунта)
    rows = {r[0]: (r[1], r[2]) for r in await env.sql("SELECT order_no, status, beneficiary_id FROM orders")}
    assert rows[stars["order_no"]] == ("cancelled", None) and rows[web["order_no"]] == ("cancelled", None)
    assert tuple(await env.one("SELECT state, cancel_reason FROM provider_transactions WHERE provider_txn_id = "
                               "'pm-child'")) == ("cancelled", "order_closed")
    with pytest.raises(ports.InvalidState):  # Payme Perform → -31008
        await env.pay.perform("payme", "pm-child")
    with pytest.raises(ports.OrderClosed):  # pre-checkout — отказ
        await env.pay.check(STARS, f"o:{oid}", 15, payer_account_id=parent)
    # платёж по уже одобренному счёту — через настоящий адаптер Stars: 200 и запись (раньше — AssertionError, 500)
    adapter = TelegramStarsAdapter(env.settings, lambda: None)  # type: ignore[arg-type]
    body = {"telegram_payment_charge_id": "ch-child", "account_id": str(parent), "currency": "XTR",
            "total_amount": 15, "invoice_payload": f"o:{oid}", "is_recurring": False, "is_first_recurring": False,
            "subscription_expiration_date": None, "paid_at": env.now.isoformat()}
    for _ in range(2):  # повтор доставки — тот же ответ, одна запись
        out = await adapter.handle(_stars_call(env, body), env.pay)
        assert out.status_code == 200 and out.body == {"ok": True, "reconciliation": "paid_after_deletion"}
    svc = await _order_of_charge(env, "ch-child")
    assert tuple(svc[1:5]) == ("unmatched", "paid", parent, oid)
    assert (await env.one("SELECT beneficiary_id FROM orders WHERE order_id = :o", o=svc[0]))[0] == parent
    [item] = await _items(env, "paid_after_deletion")
    assert item[3]["reason"] == "beneficiary_deleted" and item[3]["ref_order_no"] == stars["order_no"]
    assert await env.events("billing.order.paid.v1") == []
    # возврат сотрудником — деньги уходят плательщику (родителю)
    card = await env.adm("GET", f"orders/{svc[0]}")
    assert card["can_refund"] is True and card["purpose"] == "unmatched" and card["ref_order_id"] == str(oid)
    r = await env.adm("POST", f"orders/{svc[0]}/refunds", {"reason": "получатель удалён до оплаты"}, 201,
                      key="k-child-refund")
    assert r["status"] == "completed" and r["amount_stars"] == 15
    assert env.adapters[STARS].refunds[-1] == ("ch-child", parent)
    assert (await env.one("SELECT status FROM orders WHERE order_id = :o", o=svc[0]))[0] == "refunded"


async def test_deliver_without_beneficiary_marks_paid_without_assert(env: Env) -> None:
    """deliver (Payme/Click/Uzum perform и выдача Stars): получатель удалён — заказ paid без выдачи, пункт
    paid_after_deletion; возврат по заказу доступен."""
    a = await env.account()
    async with env.runtime.transaction() as db:
        order = Order(order_id=uuid.uuid4(), account_id=a, beneficiary_id=None, channel="web", product_code="til_100",
                      product_kind="til_pack", catalog_version=1, product_snapshot={"til": 100}, provider="payme",
                      currency="UZS", amount_tiyin=500_000, amount_stars=None, stars_mode=None, status="pending",
                      offer_version="1.0", locale="ru", idempotency_key="k-deliver", expires_at=env.now,
                      created_at=env.now)
        db.add(order)
        await db.flush()
        await payments.deliver(db, order, env.now)
        oid = order.order_id
    assert tuple(await env.one("SELECT status, paid_at IS NOT NULL FROM orders WHERE order_id = :o", o=oid)) == \
        ("paid", True)
    [item] = await _items(env, "paid_after_deletion")
    assert item[3] == {"reason": "beneficiary_deleted"} and item[4] == oid
    assert await env.events("billing.order.paid.v1") == []
    # tick: пункта «оплачено, но не выдано» для такого заказа нет (свой пункт уже есть)
    env.shift(minutes=20)
    await env.tick()
    assert await _items(env, "paid_not_fulfilled") == []


# ---------------------------------------------------------------- 🔴1б: каждый платёж — запись с возвратом


async def test_every_stars_charge_is_a_refundable_record(env: Env) -> None:
    a = await env.account()
    o = await env.order(a, "til_100", expect=201)
    payload = f"o:{await _oid(env, o['order_no'])}"
    await _paid(env, "ch-ok", payload, 15, a)
    dup = await _paid(env, "ch-dup", payload, 15, a)  # второй платёж по оплаченному заказу
    lost = await _paid(env, "ch-lost", f"o:{uuid.uuid4()}", 15, a)  # заказ не найден
    s = await env.order(a, "plus_30d", expect=201)
    renew = await _paid(env, "ch-renew-nosub", f"o:{await _oid(env, s['order_no'])}", 250, a,
                        StarsRecurrence(True, False, env.now + timedelta(days=30)))  # продление без подписки
    assert [v.provider_meta["unmatched"] for v in (dup, lost, renew)] == [
        "duplicate_payment", "unmatched_settlement", "unmatched_settlement"]
    kinds = sorted((i[0], i[3]["reason"]) for i in await _items(env))
    assert kinds == [("duplicate_payment", "already_paid"), ("unmatched_settlement", "order_not_found"),
                     ("unmatched_settlement", "subscription_not_found")]
    assert (await env.one("SELECT count(*) FROM provider_transactions WHERE state = 'performed'"))[0] == 4
    for charge, view in (("ch-dup", dup), ("ch-lost", lost), ("ch-renew-nosub", renew)):
        svc = await _order_of_charge(env, charge)
        assert svc[1] == "unmatched" and svc[2] == "paid" and svc[3] == a and svc[0] == view.order_id
        r = await env.adm("POST", f"orders/{svc[0]}/refunds", {"reason": "лишний платёж Stars"}, 201,
                          key=f"k-ref-{charge}")
        assert r["status"] == "completed"
        assert env.adapters[STARS].refunds[-1] == (charge, a)
    # исходный оплаченный заказ не тронут
    assert (await env.one("SELECT status FROM orders WHERE order_no = :n", n=o["order_no"]))[0] == "paid"
    refunded = await env.events("billing.order.refunded.v1")
    assert len(refunded) == 3 and all(e.payload["account_id"] == str(a) for e in refunded)
    assert all(e.payload["beneficiary_user_id"] == str(a) for e in refunded)


async def test_telegram_refund_of_unmatched_payment_is_recorded(env: Env) -> None:
    """refunded_payment по служебной записи — 2xx и запись (раньше — 409 и бесконечный повтор)."""
    a = await env.account()
    view = await _paid(env, "ch-x", f"o:{uuid.uuid4()}", 30, a)
    t = await env.pay.refunded(STARS, "ch-x")
    assert t.state == "refunded" and t.txn_id == view.txn_id
    assert (await env.pay.refunded(STARS, "ch-x")).state == "refunded"  # повтор — без изменений
    row = await env.one("SELECT r.status, r.initiated_by, o.status FROM refunds r JOIN orders o USING (order_id)")
    assert tuple(row) == ("completed", "provider", "refunded")
    assert {i[0] for i in await _items(env)} == {"unmatched_settlement", "refund_without_request"}


async def test_refund_before_payment_recorded_then_applied(env: Env) -> None:
    """refunded_payment по неизвестному charge — пункт сверки (TxnNotFound после фиксации → bot-gateway 2xx); платёж с
    этим charge, пришедший позже, сразу оформляется возвращённым (выдача за возвращённые деньги не остаётся)."""
    for _ in range(2):
        with pytest.raises(ports.TxnNotFound):
            await env.pay.refunded(STARS, "ch-early")
    [item] = await _items(env, "refund_without_request")
    assert item[3] == {"provider_txn_id": "ch-early", "reason": "transaction_not_found"}
    a = await env.account()
    o = await env.order(a, "til_100", expect=201)
    t = await _paid(env, "ch-early", f"o:{await _oid(env, o['order_no'])}", 15, a)
    assert (await env.pay.get(STARS, "ch-early")).state == "refunded" and t.order_id
    assert (await env.one("SELECT status FROM orders WHERE order_no = :n", n=o["order_no"]))[0] == "refunded"
    assert [e.payload["initiated_by"] for e in await env.events("billing.order.refunded.v1")] == ["provider"]


async def test_parallel_deliveries_of_one_unmatched_charge_record_once(env: Env) -> None:
    a = await env.account()
    payload = f"o:{uuid.uuid4()}"
    views = await asyncio.gather(*[env.pay.paid(STARS, "ch-race", payload, 15, payer_account_id=a, recurring=None,
                                                provider_time=env.now, meta={}) for _ in range(6)])
    assert len({v.txn_id for v in views}) == 1
    assert (await env.one("SELECT count(*) FROM orders WHERE purpose = 'unmatched'"))[0] == 1
    assert len(await _items(env)) == 1


async def test_parallel_charges_for_one_order_one_delivery_rest_refundable(env: Env) -> None:
    a = await env.account()
    o = await env.order(a, "til_100", expect=201)
    payload = f"o:{await _oid(env, o['order_no'])}"
    views = await asyncio.gather(*[env.pay.paid(STARS, f"ch-par-{i}", payload, 15, payer_account_id=a,
                                                recurring=None, provider_time=env.now, meta={}) for i in range(6)])
    assert sum(1 for v in views if "unmatched" not in v.provider_meta) == 1
    assert (await env.one("SELECT count(*) FROM orders WHERE purpose = 'unmatched' AND status = 'paid'"))[0] == 5
    assert len(await env.events("billing.order.paid.v1")) == 1
    assert {i[0] for i in await _items(env)} == {"duplicate_payment"}


# ---------------------------------------------------------------- 🔴1в: подписка с несоответствием


@pytest.mark.parametrize("case", ["payer_mismatch", "amount", "duplicate"])
async def test_first_subscription_payment_mismatch_records_and_cancels_autorenew(env: Env, case: str) -> None:
    owner = await env.account()
    payer = await env.account() if case == "payer_mismatch" else owner
    if case == "duplicate":
        await _stars_sub(env, owner, "ch-own-sub")
    if case == "duplicate":
        first_order = (await env.one("SELECT first_order_id FROM stars_subscriptions"))[0]
    else:
        first_order = await _oid(env, (await env.order(owner, "plus_30d", expect=201))["order_no"])
    payload = f"o:{first_order}"
    exp = env.now + timedelta(days=30)
    amount = 249 if case == "amount" else 250
    edits_before = len(env.botgw.edits)
    t = await _paid(env, "ch-mm", payload, amount, payer, StarsRecurrence(True, True, exp))
    kind = {"payer_mismatch": "payer_mismatch", "amount": "unmatched_settlement",
            "duplicate": "duplicate_payment"}[case]
    assert t.provider_meta["unmatched"] == kind
    # подписка записана (purpose unmatched) и автопродление сразу отменено у фактического плательщика
    sub = await env.one("SELECT purpose, account_id, status, invoice_payload, first_charge_id FROM "
                        "stars_subscriptions WHERE first_charge_id = 'ch-mm'")
    assert tuple(sub) == ("unmatched", payer, "canceled", payload, "ch-mm")
    assert env.botgw.edits[edits_before:] == [{"account_id": str(payer), "telegram_payment_charge_id": "ch-mm",
                                                "is_canceled": True}]
    assert tuple(await env.one("SELECT status, account_id FROM stars_subscription_tasks")) == ("done", None)
    # доступа подписка с несоответствием не даёт и «живой подпиской» не считается
    view = await env.get(payer, "subscription")
    if case == "duplicate":
        assert view["stars_subscription"]["status"] == "active" and view["status"] == "active"
    else:
        assert view["stars_subscription"] is None and view["status"] == "none"
    # продление такой подписки (Telegram всё же продлил) — записано, без выдачи, возвратно; отмена — ещё раз
    r = await _paid(env, "ch-mm-r1", payload, amount, payer, StarsRecurrence(True, False, exp + timedelta(days=30)))
    assert r.provider_meta["unmatched"] == "unmatched_settlement"
    ren = await _order_of_charge(env, "ch-mm-r1")
    assert (ren[1], ren[2], ren[3], ren[5]) == ("unmatched", "paid", payer, "renewal")
    assert tuple(await env.one("SELECT renewals, last_charge_id FROM stars_subscriptions WHERE first_charge_id = "
                               "'ch-mm'")) == (1, "ch-mm-r1")
    assert len(env.botgw.edits) == edits_before + 2
    paid_periods = (await env.one("SELECT count(*) FROM periods WHERE account_id = :a AND source = 'order'",
                                  a=payer))[0]
    assert paid_periods == (1 if case == "duplicate" else 0)
    resp = await env.adm("POST", f"orders/{ren[0]}/refunds", {"reason": "продление ошибочной подписки"}, 201,
                         key="k-mm-renewal-1")
    assert resp["status"] == "completed" and env.adapters[STARS].refunds[-1] == ("ch-mm-r1", payer)


async def test_owner_still_buys_after_stranger_paid_his_subscription_link(env: Env) -> None:
    owner, stranger = await env.account(), await env.account()
    o = await env.order(owner, "plus_30d", expect=201)
    oid = await _oid(env, o["order_no"])
    payload = f"o:{oid}"
    exp = env.now + timedelta(days=30)
    await _paid(env, "ch-stranger", payload, 250, stranger, StarsRecurrence(True, True, exp))
    await env.pay.check(STARS, payload, 250, payer_account_id=owner)  # заказ владельца всё ещё можно оплатить
    await _paid(env, "ch-owner", payload, 250, owner, StarsRecurrence(True, True, exp))
    subs = {r[0]: (r[1], r[2]) for r in await env.sql("SELECT first_charge_id, purpose, status FROM "
                                                      "stars_subscriptions")}
    assert subs == {"ch-stranger": ("unmatched", "canceled"), "ch-owner": ("sale", "active")}
    # продления различаются по плательщику: владелец — выдача, чужой — служебный заказ
    nxt = StarsRecurrence(True, False, exp + timedelta(days=30))
    assert "unmatched" not in (await _paid(env, "ch-owner-r1", payload, 250, owner, nxt)).provider_meta
    assert (await _paid(env, "ch-stranger-r1", payload, 250, stranger, nxt)).provider_meta["unmatched"] == \
        "unmatched_settlement"
    assert (await env.one("SELECT renewals FROM stars_subscriptions WHERE first_charge_id = 'ch-owner'"))[0] == 1
    # обновление subscription от владельца — его подписке; от чужого (active) — снова отменить автопродление
    await env.pay.stars_subscription_state(payload, owner, "canceled")
    await env.pay.stars_subscription_state(payload, stranger, "active")
    await stars_tasks.drain(env.runtime)
    subs = {r[0]: r[1] for r in await env.sql("SELECT first_charge_id, status FROM stars_subscriptions")}
    assert subs == {"ch-stranger": "canceled", "ch-owner": "canceled"}
    assert env.botgw.edits[-1]["account_id"] == str(stranger)


async def test_unmatched_subscription_cancel_retried_by_tick(env: Env) -> None:
    a = await env.account()
    _, payload = await _stars_sub(env, a, "ch-live")
    env.botgw.down = True
    await _paid(env, "ch-dup-sub", payload, 250, a, StarsRecurrence(True, True, env.now + timedelta(days=30)))
    task = await env.one("SELECT task_id, status, attempts, reason, last_error FROM stars_subscription_tasks")
    assert tuple(task[1:]) == ("pending", 1, "unmatched", "STARS_UNAVAILABLE")
    [item] = await _items(env, "stars_subscription_desync")  # несоответствие — пункт сразу
    assert item[2] == f"stars_task:{task[0]}" and item[3]["reason"] == "cancel_failed_on_unmatched"
    env.botgw.down = False
    assert (await env.tick())["stars_cancel"] == {"done": 0, "postponed": 0}  # пауза ещё не прошла
    env.shift(minutes=6)
    assert (await env.tick())["stars_cancel"] == {"done": 1, "postponed": 0}
    assert env.botgw.edits[-1] == {"account_id": str(a), "telegram_payment_charge_id": "ch-dup-sub",
                                   "is_canceled": True}
    [item] = await _items(env, "stars_subscription_desync")
    assert item[1] == "resolved"  # успех сам разобрал пункт
    assert (await env.get(a, "subscription"))["stars_subscription"]["status"] == "active"  # своя не тронута


# ---------------------------------------------------------------- 🟡2: pre-checkout по оплаченной подписке


async def test_pre_checkout_for_paid_subscription_link_is_already_paid(env: Env) -> None:
    a = await env.account()
    _, payload = await _stars_sub(env, a, "ch-s2")
    adapter = TelegramStarsAdapter(env.settings, lambda: None)  # type: ignore[arg-type]
    body = {"query_id": "pcq-s2", "account_id": str(a), "currency": "XTR", "total_amount": 250,
            "invoice_payload": payload}
    out = await adapter.handle(InboundCall(provider=STARS, operation="pre_checkout", method="POST", headers={},
                                           body=json.dumps(body).encode(), content_type="application/json",
                                           client_ip=None, received_at=env.now), env.pay)
    assert out.body == {"ok": False, "error": "already_paid"}


# ---------------------------------------------------------------- 🟡3: возврат подписки


async def test_subscription_refund_cancel_failure_is_retried_and_renewal_after_refund_not_delivered(
        env: Env) -> None:
    a = await env.account()
    oid, payload = await _stars_sub(env, a, "ch-rf-first")
    env.botgw.down = True
    r = await env.adm("POST", f"orders/{oid}/refunds", {"reason": "ученик передумал"}, 201, key="k-rf-first-1")
    assert r["status"] == "completed"  # возврат прошёл, автопродление — нет
    assert (await env.one("SELECT status FROM stars_subscriptions"))[0] == "refunded"
    task = await env.one("SELECT task_id, status, reason, attempts FROM stars_subscription_tasks")
    assert tuple(task[1:]) == ("pending", "refund", 1)
    [item] = await _items(env, "stars_subscription_desync")
    assert item[2] == f"stars_task:{task[0]}" and item[3]["reason"] == "cancel_failed_on_refund"
    # продление после возврата: записано, выдачи нет, статус не меняется, пункт сверки, возвратно
    renew = await _paid(env, "ch-rf-renew", payload, 250, a, StarsRecurrence(True, False, env.now + timedelta(days=60)))
    assert renew.provider_meta["unmatched"] == "stars_subscription_desync"
    assert (await env.one("SELECT status FROM stars_subscriptions"))[0] == "refunded"
    assert (await env.one("SELECT count(*) FROM periods WHERE account_id = :a AND status IN ('active', "
                          "'scheduled')", a=a))[0] == 0
    assert (await env.get(a, "subscription"))["status"] == "expired"
    ren = await _order_of_charge(env, "ch-rf-renew")
    assert (ren[1], ren[2], ren[5]) == ("unmatched", "paid", "renewal")
    assert any(i[3].get("reason") == "renewal_after_refund" for i in await _items(env, "stars_subscription_desync"))
    out = await env.adm("POST", f"orders/{ren[0]}/refunds", {"reason": "продление после возврата"}, 201,
                        key="k-rf-renew-2")
    assert out["status"] == "completed"
    # bot-gateway вернулся — tick отменяет автопродление, задача и пункт закрыты
    env.botgw.down = False
    env.shift(minutes=11)
    assert (await env.tick())["stars_cancel"]["done"] == 1
    assert env.botgw.edits[-1] == {"account_id": str(a), "telegram_payment_charge_id": "ch-rf-first",
                                   "is_canceled": True}
    assert (await env.one("SELECT status FROM stars_subscription_tasks"))[0] == "done"
    assert all(i[1] == "resolved" for i in await _items(env, "stars_subscription_desync")
               if i[2].startswith("stars_task:"))


# ---------------------------------------------------------------- 🟡4: сага ждёт отмены подписки Stars


async def _acks(env: Env, user: uuid.UUID) -> list[Any]:
    return await env.events("user.domain.deleted.v1", user_id=user)


async def test_deletion_ack_waits_for_stars_cancel_retries(env: Env) -> None:
    a = await env.account()
    await _stars_sub(env, a, "ch-del")
    env.botgw.down = True
    await env.delete(a)
    # данные удалены и обезличены, подтверждения нет — отмена автопродления не удалась
    assert (await env.one("SELECT count(*) FROM periods"))[0] == 0
    assert tuple(await env.one("SELECT account_id, status FROM stars_subscriptions")) == (None, "active")
    assert await _acks(env, a) == []
    task = await env.one("SELECT status, reason, account_id, deletion_user_id, attempts FROM "
                         "stars_subscription_tasks")
    assert tuple(task) == ("pending", "deletion", a, a, 1)
    assert await _items(env, "stars_subscription_desync") == []  # в саге — после N попыток
    await env.delete(a)  # повтор события — подтверждения всё ещё нет
    assert await _acks(env, a) == []
    for _ in range(env.settings.stars_cancel_attempts - 1):
        env.shift(minutes=61)
        await env.tick()
    [item] = await _items(env, "stars_subscription_desync")
    assert item[3]["reason"] == "cancel_failed_on_deletion" and item[3]["deletion"] is True
    assert await _acks(env, a) == []
    # bot-gateway вернулся (аккаунт ещё DELETION_REQUESTED — Telegram ID есть): отмена → ACK один раз
    env.botgw.down = False
    env.runtime.client("telegram-bot-gateway").breaker.success()  # прошёл cooldown circuit breaker (реальное время)
    env.shift(minutes=61)
    await env.tick()
    assert env.botgw.edits[-1] == {"account_id": str(a), "telegram_payment_charge_id": "ch-del", "is_canceled": True}
    [ack] = await _acks(env, a)
    assert ack.payload["domain"] == "billing" and ack.payload["mode"] == "anonymized"
    assert tuple(await env.one("SELECT status, account_id FROM stars_subscription_tasks")) == ("done", None)
    assert (await env.one("SELECT status FROM stars_subscriptions"))[0] == "canceled"
    await env.tick()
    assert len(await _acks(env, a)) == 1


async def test_deletion_ack_after_staff_decision_on_permanent_cancel_error(env: Env) -> None:
    a = await env.account()
    await _stars_sub(env, a, "ch-del-2")
    env.botgw.telegram_rejects = True  # Telegram отказал — повтор не поможет: пункт сразу
    await env.delete(a)
    assert await _acks(env, a) == []
    [item] = await _items(env, "stars_subscription_desync")
    assert item[3]["code"] == "TELEGRAM_ERROR" and item[1] == "open"
    item_id = (await env.one("SELECT item_id FROM reconciliation_items"))[0]
    await env.adm("POST", f"reconciliation/items/{item_id}/resolve",
                  {"status": "resolved", "note": "автопродление отменено вручную"})
    [ack] = await _acks(env, a)
    assert ack.payload["domain"] == "billing"
    assert tuple(await env.one("SELECT status, account_id FROM stars_subscription_tasks")) == ("resolved", None)
    audit = [e for e in await env.events("admin.audit.recorded.v1") if e.payload["action"] == "billing.recon_resolved"]
    assert audit[-1].payload["after"]["stars_task_closed"] is True


async def test_deletion_waits_for_pending_unmatched_cancel_too(env: Env) -> None:
    owner, payer = await env.account(), await env.account()
    o = await env.order(owner, "plus_30d", expect=201)
    env.botgw.down = True
    await _paid(env, "ch-foreign", f"o:{await _oid(env, o['order_no'])}", 250, payer,
                StarsRecurrence(True, True, env.now + timedelta(days=30)))
    await env.delete(payer)  # живой своей подписки нет, но отмена чужой (на его Telegram) ещё не дошла
    assert await _acks(env, payer) == []
    env.botgw.down = False
    env.shift(minutes=6)
    await env.tick()
    assert len(await _acks(env, payer)) == 1


# ---------------------------------------------------------------- 🟢11: массовая выдача пробного — фоном


async def test_trials_grant_all_runs_in_background_once(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    env.settings.trial_on_enforcement = True
    env.settings.trials_grant_wait_seconds = 0
    users = sorted([await env.account() for _ in range(4)], key=lambda u: str(u))
    calls: list[uuid.UUID] = []
    original = account.grant_trial

    async def counting(db: Any, account_id: uuid.UUID, *args: Any, **kw: Any) -> Any:
        calls.append(account_id)
        return await original(db, account_id, *args, **kw)

    monkeypatch.setattr(account, "grant_trial", counting)
    first, again = await asyncio.gather(
        env.adm("POST", "trials:grant-all", {"reason": "включаем пэйвол"}, key="k-grant-a"),
        env.adm("POST", "trials:grant-all", {"reason": "включаем пэйвол"}, key="k-grant-b"))
    assert {first["status"], again["status"]} <= {"running", "completed"}
    await asyncio.gather(*list(admin_api._BACKGROUND))
    done = await env.adm("POST", "trials:grant-all", {"reason": "повтор после завершения"}, key="k-grant-c")
    assert done["status"] == "completed" and done["granted"] == 4 and done["skipped"] == 0
    assert sorted(calls, key=str) == users  # второй проход не запускался ни параллельно, ни повтором
    assert len([e for e in await env.events("admin.audit.recorded.v1")
                if e.payload["action"] == "billing.trials_granted"]) == 1
    assert (await env.one("SELECT count(*) FROM periods WHERE source = 'trial'"))[0] == 4


async def test_trials_grant_all_stale_run_resumes_from_cursor(env: Env) -> None:
    env.settings.trial_on_enforcement = True
    users = sorted([await env.account() for _ in range(3)], key=lambda u: str(u))
    await env.sql("INSERT INTO bulk_runs (name, status, cursor, granted, skipped, worker_id, requested_by, reason, "
                  "started_at, updated_at) VALUES ('trials_grant_all', 'running', :c, 1, 0, gen_random_uuid(), 's', "
                  "'обрыв прогона', :t, :t)", c=users[0], t=env.now - timedelta(hours=1))
    out = await env.adm("POST", "trials:grant-all", {"reason": "продолжить выдачу"}, key="k-grant-r")
    assert out["status"] == "completed" and out["granted"] == 1 + 2
    rows = {r[0] for r in await env.sql("SELECT account_id FROM periods WHERE source = 'trial'")}
    assert rows == set(users[1:])  # первый — уже был до обрыва (по курсору), не повторяется


# ---------------------------------------------------------------- 🟢12: stale_created


async def test_stale_created_oldest_first_and_only_old(env: Env) -> None:
    payers = [await env.account() for _ in range(6)]
    tids = []
    for i, a in enumerate(payers[:3]):
        o = await env.order(a, "til_100", "payme", expect=201)
        await env.pay.create("payme", f"pm-old-{i}", str(o["order_no"]), 500_000, env.now, {})
        tids.append(f"pm-old-{i}")
        env.shift(minutes=1)
    env.shift(hours=13)
    for i, a in enumerate(payers[3:]):  # свежие — моложе порога: не попадают и не занимают пачку
        o = await env.order(a, "til_100", "payme", expect=201)
        await env.pay.create("payme", f"pm-new-{i}", str(o["order_no"]), 500_000, env.now, {})
    first = await reconciliation.tick_checks(env.runtime, env.settings, env.now, None, batch=2)
    second = await reconciliation.tick_checks(env.runtime, env.settings, env.now, None, batch=2)
    third = await reconciliation.tick_checks(env.runtime, env.settings, env.now, None, batch=2)
    assert (first["stale_created"], second["stale_created"], third["stale_created"]) == (2, 1, 0)
    got = [r[0] for r in await env.sql("SELECT t.provider_txn_id FROM reconciliation_items i JOIN "
                                       "provider_transactions t USING (txn_id) ORDER BY i.created_at")]
    assert got == tids


# ---------------------------------------------------------------- 🟢13: settle_event без assert


async def test_settle_event_after_hold_removed_while_waiting_for_lock(env: Env) -> None:
    a = await env.account()
    await env.trial(a)
    hold_id = uuid.UUID((await env.hold(a, minutes=5))["hold_id"])

    async def saga_like() -> None:
        async with env.runtime.transaction() as db:
            await lock_account(db, a)
            await db.execute(delete(MinuteHold).where(MinuteHold.hold_id == hold_id))
            await asyncio.sleep(0.3)

    async def settle() -> None:
        await asyncio.sleep(0.05)
        async with env.runtime.transaction() as db:
            await account.settle_event(db, hold_id, 3, env.now, causation_id=None)

    await asyncio.gather(saga_like(), settle())  # раньше — AssertionError и повтор до DLQ
    assert (await env.one("SELECT count(*) FROM minute_ledger WHERE kind = 'debit'"))[0] == 0


# ---------------------------------------------------------------- 🟢16: ответы команд сотрудников в саге


async def test_deletion_removes_staff_idempotent_responses_with_learner_id(env: Env) -> None:
    a = await env.account()
    await env.trial(a)
    author, approver = str(uuid.uuid4()), str(uuid.uuid4())
    adj = await env.adm("POST", f"accounts/{a}/adjustments", {"kind": "grant_period", "days": 7, "minutes": 60,
                                                              "reason": "компенсация сбоя"}, 202, key="k-adj-del",
                        staff_id=author)
    await env.adm("POST", f"adjustments/{adj['adjustment_id']}/approve", {}, key="k-approve-del", staff_id=approver)
    await env.adm("PUT", "fx", {"usd_in_tiyin": 1_280_000, "valid_from": "2026-11-01", "reason": "курс ЦБ на 1-е"},
                  key="k-fx-keep")
    scopes = {r[0] for r in await env.sql("SELECT scope FROM idempotency")}
    assert f"adj_approve:{adj['adjustment_id']}" in scopes and "fx" in scopes
    await env.delete(a)
    left = {r[0] for r in await env.sql("SELECT scope FROM idempotency")}
    assert left == {"fx"}
    rows = await env.sql("SELECT response::text FROM idempotency")
    assert all(str(a) not in r[0] for r in rows)


# ---------------------------------------------------------------- 🟢18: откат каталога при черновике


async def test_rollback_with_existing_draft_keeps_draft_after_active(env: Env) -> None:
    v1 = await env.adm("GET", "catalog/1")
    payload = copy.deepcopy(v1["payload"])
    payload["products"][2]["price_stars"] = 20
    await env.adm("PUT", "catalog/draft", {"payload": payload, "comment": "тилы дороже"})
    await env.adm("POST", "catalog/draft/validate")
    await env.adm("POST", "catalog/draft/activate", {"comment": "новая цена тилов"})
    payload["products"][2]["price_stars"] = 25
    draft = await env.adm("PUT", "catalog/draft", {"payload": payload, "comment": "черновик ещё дороже"})
    assert draft["version"] == 3
    rolled = await env.adm("POST", "catalog/1/rollback", {"comment": "вернуть старую цену"})
    assert rolled["version"] == 3 and rolled["status"] == "active"
    items = {v["version"]: v["status"] for v in (await env.adm("GET", "catalog"))["items"]}
    assert items == {1: "archived", 2: "archived", 3: "active", 4: "draft"}
    moved = await env.adm("GET", "catalog/4")
    assert moved["payload"] == payload and moved["comment"] == "черновик ещё дороже"
    assert moved["updated_at"] == draft["updated_at"]  # If-Match редактора черновика по-прежнему подходит
    payload["products"][2]["price_stars"] = 30
    again = await env.adm("PUT", "catalog/draft", {"payload": payload, "comment": None},
                          headers={"If-Match": draft["updated_at"]})
    assert again["version"] == 4
    assert [e.payload["version"] for e in await env.events("billing.catalog.activated.v1")] == [1, 2, 3]


# ------------------------------------------------------------- e2e scenario_money M16: отзыв запланированного периода


async def _scheduled_plus90(env: Env, a: uuid.UUID, provider: str) -> uuid.UUID:
    """Активен пробный; «Плюс 90» «после текущего» оплачен → период scheduled (без дат)."""
    await env.trial(a)
    o = await env.order(a, "plus_90d", provider, expect=201, start_mode="after_current")
    oid = await _oid(env, o["order_no"])
    if provider == STARS:
        await _paid(env, f"ch-p90-{a}", f"o:{oid}", 650, a)
    else:
        tid = f"{provider}-p90-{uuid.uuid4().hex[:8]}"
        amount = (await env.one("SELECT amount_tiyin FROM orders WHERE order_id = :o", o=oid))[0]
        await env.pay.create(provider, tid, str(o["order_no"]), amount, env.now, {})
        await env.pay.perform(provider, tid)
    row = await env.one("SELECT status, starts_at FROM periods WHERE order_id = :o", o=oid)
    assert tuple(row) == ("scheduled", None)
    return oid


async def _assert_revoked_not_activated(env: Env, a: uuid.UUID, oid: uuid.UUID) -> None:
    row = await env.one("SELECT p.status, p.close_reason, p.starts_at, p.ends_at, b.granted - b.spent - b.removed "
                        "FROM periods p JOIN period_balances b USING (period_id) WHERE p.order_id = :o", o=oid)
    assert tuple(row) == ("revoked", "refund", None, None, 0)  # минуты запланированного периода сняты (revoke)
    assert (await env.one("SELECT status FROM orders WHERE order_id = :o", o=oid))[0] == "refunded"
    sub = await env.get(a, "subscription")
    assert sub["status"] == "trial" and sub["next_period"] is None
    env.shift(days=8)  # пробный кончился — отозванный период не активируется
    await env.tick()
    assert (await env.get(a, "subscription"))["status"] == "expired"
    assert (await env.one("SELECT status FROM periods WHERE order_id = :o", o=oid))[0] == "revoked"


async def test_refund_after_current_order_payme_revokes_scheduled_period(env: Env) -> None:
    """M16: Payme «после текущего» → возврат (кабинет) → CancelTransaction reason 5 → возврат completed, период
    revoked (раньше — CHECK ck_periods_scheduled, -32400, возврат завис в awaiting_provider)."""
    a = await env.account()
    oid = await _scheduled_plus90(env, a, "payme")
    r = await env.adm("POST", f"orders/{oid}/refunds", {"reason": "возврат по заявлению"}, 201, key="k-m16-payme")
    assert r["status"] == "awaiting_provider"
    txn = (await env.one("SELECT provider_txn_id FROM provider_transactions WHERE order_id = :o", o=oid))[0]
    t = await env.pay.cancel("payme", txn, "refund", 5)
    assert t.state == "refunded"
    assert (await env.one("SELECT status, initiated_by FROM refunds"))[0] == "completed"
    await _assert_revoked_not_activated(env, a, oid)


async def test_refund_after_current_order_click_revokes_scheduled_period(env: Env) -> None:
    a = await env.account()
    oid = await _scheduled_plus90(env, a, "click")
    r = await env.adm("POST", f"orders/{oid}/refunds", {"reason": "возврат по заявлению"}, 201, key="k-m16-click")
    assert r["status"] == "completed"
    await _assert_revoked_not_activated(env, a, oid)


async def test_refund_after_current_order_stars_revokes_scheduled_period(env: Env) -> None:
    a = await env.account()
    oid = await _scheduled_plus90(env, a, STARS)
    r = await env.adm("POST", f"orders/{oid}/refunds", {"reason": "возврат по заявлению"}, 201, key="k-m16-stars")
    assert r["status"] == "completed" and r["amount_stars"] == 650
    await _assert_revoked_not_activated(env, a, oid)


async def test_staff_revokes_scheduled_period_by_adjustment(env: Env) -> None:
    a = await env.account()
    oid = await _scheduled_plus90(env, a, "payme")
    pid = (await env.one("SELECT period_id FROM periods WHERE order_id = :o", o=oid))[0]
    author, approver = str(uuid.uuid4()), str(uuid.uuid4())
    body = {"kind": "revoke_period", "period_id": str(pid), "reason": "ошибочная выдача периода"}
    adj = await env.adm("POST", f"accounts/{a}/adjustments", body, 202, key="k-m16-adj", staff_id=author)
    done = await env.adm("POST", f"adjustments/{adj['adjustment_id']}/approve", {}, staff_id=approver)
    assert done["status"] == "applied"
    row = await env.one("SELECT status, close_reason, starts_at FROM periods WHERE period_id = :p", p=pid)
    assert tuple(row) == ("revoked", "staff", None)
    assert (await env.get(a, "subscription"))["next_period"] is None


# ---------------------------------------------------------------- служебный заказ тилов: получатель в событии возврата


async def test_unmatched_til_refund_event_carries_payer_as_beneficiary(env: Env) -> None:
    """billing.order.refunded.v1 служебного заказа: beneficiary_user_id — фактический плательщик (выдачи не было;
    gamification подтверждает not_credited, а не пропускает событие как обезличенное)."""
    owner, stranger = await env.account(), await env.account()
    o = await env.order(owner, "til_100", expect=201)
    await _paid(env, "ch-til-foreign", f"o:{await _oid(env, o['order_no'])}", 15, stranger)
    svc = await _order_of_charge(env, "ch-til-foreign")
    assert (await env.one("SELECT beneficiary_id FROM orders WHERE order_id = :o", o=svc[0]))[0] == stranger
    await env.adm("POST", f"orders/{svc[0]}/refunds", {"reason": "оплачен чужой счёт"}, 201, key="k-til-foreign")
    [ev] = await env.events("billing.order.refunded.v1", order_id=svc[0])
    assert ev.payload["product_kind"] == "til_pack"
    assert ev.payload["account_id"] == str(stranger) and ev.payload["beneficiary_user_id"] == str(stranger)
    # плательщик неизвестен (Telegram-пользователь без аккаунта) — получателя нет, служебный заказ обезличен
    lost = await _paid(env, "ch-til-nobody", f"o:{await _oid(env, o['order_no'])}", 15, None)
    assert tuple(await env.one("SELECT account_id, beneficiary_id FROM orders WHERE order_id = :o",
                               o=lost.order_id)) == (None, None)


# ---------------------------------------------------------------- повторное ревью: Н1, Н3, Н5


async def test_trials_grant_all_before_catalog_activation_is_rejected_then_works(env: Env) -> None:
    """Н1: активного каталога нет — 409 CATALOG_NOT_ACTIVE и аудит, прогон не создаётся; после активации — выдача."""
    env.settings.trial_on_enforcement = True
    users = [await env.account() for _ in range(2)]
    await env.sql("UPDATE catalog_versions SET status = 'archived' WHERE status = 'active'")
    r = await env.adm("POST", "trials:grant-all", {"reason": "включаем пэйвол"}, 409, key="k-grant-nocat")
    assert r["code"] == "CATALOG_NOT_ACTIVE"
    assert await env.sql("SELECT 1 FROM bulk_runs") == []
    [audit] = [e for e in await env.events("admin.audit.recorded.v1")
               if e.payload["action"] == "billing.trials_grant_rejected"]
    assert audit.payload["after"] == {"error": "CATALOG_NOT_ACTIVE"} and audit.payload["actor_type"] == "staff"
    await env.adm("POST", "catalog/1/rollback", {"comment": "активируем каталог"})
    done = await env.adm("POST", "trials:grant-all", {"reason": "включаем пэйвол"}, key="k-grant-cat")
    assert done["status"] == "completed" and done["granted"] == 2 and done["error"] is None
    assert {r[0] for r in await env.sql("SELECT account_id FROM periods WHERE source = 'trial'")} == set(users)


async def test_trials_grant_all_catalog_gone_mid_run_fails_and_resumes(env: Env) -> None:
    """Н1: каталог пропал посреди прогона — прогон failed с причиной (не «завершён»), повтор после активации
    продолжает с курсора и выдаёт."""
    env.settings.trial_on_enforcement = True
    users = sorted([await env.account() for _ in range(2)], key=str)
    worker = uuid.uuid4()
    await env.sql("INSERT INTO bulk_runs (name, status, granted, skipped, worker_id, requested_by, reason, started_at,"
                  " updated_at) VALUES ('trials_grant_all', 'running', 0, 0, :w, 's', 'включаем пэйвол', :t, :t)",
                  w=worker, t=env.now)
    await env.sql("UPDATE catalog_versions SET status = 'archived' WHERE status = 'active'")
    await account.grant_trials_all(env.runtime, 500, worker)
    row = await env.one("SELECT status, error, granted, cursor FROM bulk_runs")
    assert tuple(row) == ("failed", "CATALOG_NOT_ACTIVE", 0, None)
    audit = await env.events("admin.audit.recorded.v1")
    assert any(e.payload["action"] == "billing.trials_grant_failed" for e in audit)
    await env.adm("POST", "catalog/1/rollback", {"comment": "активируем каталог"})
    done = await env.adm("POST", "trials:grant-all", {"reason": "повтор после активации"}, key="k-grant-resume")
    assert done["status"] == "completed" and done["granted"] == 2 and done["error"] is None
    assert sorted({r[0] for r in await env.sql("SELECT account_id FROM periods WHERE source = 'trial'")},
                  key=str) == users


async def test_unknown_payer_payment_refunded_manually_is_recorded(env: Env) -> None:
    """Н3 (runbook, шаг 4): плательщик неизвестен — возврат сотрудником 409 STARS_PAYER_UNKNOWN; возврат вручную через
    Bot API присылает refunded_payment — billing находит транзакцию по charge id без аккаунта и записывает возврат."""
    a = await env.account()
    o = await env.order(a, "til_100", expect=201)
    view = await _paid(env, "ch-nobody", f"o:{await _oid(env, o['order_no'])}", 15, None)
    svc = await _order_of_charge(env, "ch-nobody")
    assert (svc[1], svc[3]) == ("unmatched", None)
    [item] = await _items(env, "payer_mismatch")
    assert item[3]["payer_known"] is False
    r = await env.adm("POST", f"orders/{svc[0]}/refunds", {"reason": "плательщик неизвестен"}, 409, key="k-nobody-1")
    assert r["code"] == "STARS_PAYER_UNKNOWN"
    t = await env.pay.refunded(STARS, "ch-nobody")  # refunded_payment после ручного refundStarPayment
    assert t.state == "refunded" and t.txn_id == view.txn_id
    assert (await env.one("SELECT status FROM orders WHERE order_id = :o", o=svc[0]))[0] == "refunded"
    assert tuple(await env.one("SELECT status, initiated_by FROM refunds")) == ("completed", "provider")


async def test_reports_do_not_count_unmatched_stars_payments_as_sales(env: Env) -> None:
    """Н5: продажи Stars — только заказы учеников; служебные заказы — отдельная строка «платежи без заказа», их
    возвраты не уменьшают выручку продаж."""
    a = await env.account()
    o = await env.order(a, "til_100", expect=201)
    payload = f"o:{await _oid(env, o['order_no'])}"
    await _paid(env, "ch-rep-sale", payload, 15, a)
    await _paid(env, "ch-rep-dup", payload, 15, a)
    lost = await _paid(env, "ch-rep-lost", f"o:{uuid.uuid4()}", 30, a)
    await env.adm("POST", f"orders/{lost.order_id}/refunds", {"reason": "платёж без заказа"}, 201, key="k-rep-lost")
    s = await env.adm("GET", "reports/summary?period=day")
    stars = s["stars"]
    assert (stars["revenue_stars"], stars["orders_paid"], stars["refunds_stars"], stars["net_stars"]) == (15, 1, 0, 15)
    assert stars["unmatched"] == {"payments": 2, "amount_stars": 45, "refunds_stars": 30}
    assert s["by_product"] == {"til_100": {"orders": 1, "revenue_tiyin": 0, "revenue_stars": 15}}
    [day] = (await env.adm("GET", "reports/daily?from=2026-11-20&to=2026-11-20"))["items"]
    assert (day["stars_revenue_stars"], day["stars_refunds_stars"], day["orders_paid"],
            day["stars_unmatched_stars"]) == (15, 0, 1, 45)
