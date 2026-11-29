"""Релиз 8.1 — продажи только звёздами (DEPLOYMENT §13, INTERNAL_API §1.2, §1.5, §14 S2):
- каталог v1 с ценами владельца в Stars (миграция 0002) = цены стенда; в stage/prod каталог только со Stars
  активируется без фискальных реквизитов, пока ни один фиатный провайдер не включён, но сайт без реквизитов не продаёт
  (`FISCAL_DATA_MISSING`, товара нет в каталоге сайта) — и тогда, когда провайдер включили после активации;
- §14 S2: pre-checkout по оплаченному заказу подписки Stars — продление только в окне ±3 суток от конца срока живой
  (не отменённой, не возвращённой) подписки; иначе `already_paid`; продление по `successful_payment` — ровно один раз;
- ревью F8-13: статус массовой выдачи пробного — `GET …/trials:grant-all` (billing.read, без step-up)."""

from __future__ import annotations

import copy
import importlib.util
import json
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from conftest import SERVICE_DIR, Env

from tilhero_billing.domain import catalog, stars_tasks
from tilhero_billing.domain.payments import RENEWAL_PRE_CHECKOUT_WINDOW
from tilhero_billing.domain.ports import StarsRecurrence
from tilhero_billing.domain.stand import TEST_STARS_PRICES
from tilhero_billing.providers.base import InboundCall
from tilhero_billing.providers.telegram_stars import TelegramStarsAdapter

STARS = "telegram_stars"
FISCAL = {"ikpu": "10899001001000000", "package_code": "1545643", "units": None, "vat_percent": 12}
APPROVED = {"plus_30d": 250, "plus_90d": 650, "til_100": 25, "til_550": 125, "til_1200": 250}


def _migration_0002() -> Any:
    path = Path(SERVICE_DIR) / "migrations" / "versions" / "0002_stars_prices.py"
    spec = importlib.util.spec_from_file_location("billing_migration_0002", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_owner_prices_are_the_stand_prices_and_fit_bot_api() -> None:
    assert _migration_0002().STARS_PRICES == APPROVED == TEST_STARS_PRICES
    assert APPROVED["plus_30d"] <= 10_000  # подписка Stars — не дороже 10 000 (Bot API)


# ---------------------------------------------------------------- каталог только со Stars и фискальные реквизиты


async def test_stand_activates_v1_with_owner_prices(env: Env) -> None:
    v1 = await env.adm("GET", "catalog/1")
    assert v1["status"] == "active"
    assert {p["code"]: p["price_stars"] for p in v1["payload"]["products"]} == APPROVED
    a = await env.account()
    cat = await env.get(a, "catalog")
    prices = {p["code"]: (p["price"]["stars"], p["price"]["mode"]) for p in cat["products"]}
    assert prices == {"plus_30d": (250, "subscription"), "plus_90d": (650, "one_time"), "til_100": (25, "one_time"),
                      "til_550": (125, "one_time"), "til_1200": (250, "one_time")}


def _set_flags(env: Env, on: bool) -> None:
    env.settings.payme_enabled = env.settings.click_enabled = env.settings.uzum_enabled = on


async def _activate(env: Env, payload: dict[str, Any], comment: str) -> dict[str, Any]:
    draft = await env.adm("PUT", "catalog/draft", {"payload": payload, "comment": comment})
    check = await env.adm("POST", "catalog/draft/validate")
    assert check["ok"], check
    active = await env.adm("POST", "catalog/draft/activate", {"comment": comment})
    assert active["version"] == draft["version"] and active["status"] == "active"
    return check  # type: ignore[no-any-return]


async def test_stars_only_catalog_without_fiscal_data_and_the_site_cannot_sell(env: Env,
                                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    """Как в prod (реквизиты обязательны — `fiscal_strict`): провайдеры сайта включены — без реквизитов каталог не
    активировать; выключены — активируется с предупреждениями; сайт не продаёт товар без реквизитов (и после
    включения провайдера); Mini App продаёт за Stars; реквизиты вписаны — сайт продаёт."""
    monkeypatch.setattr(catalog, "fiscal_strict", lambda settings: True)
    a = await env.account()
    payload = copy.deepcopy((await env.adm("GET", "catalog/1"))["payload"])
    # активный v1 (стенд, без реквизитов): сайт товары без реквизитов не показывает и не продаёт
    assert (await env.get(a, "catalog", chn="web"))["products"] == []
    r = await env.order(a, "plus_90d", "payme", 409, start_mode="now")
    assert r["code"] == "FISCAL_DATA_MISSING"
    assert (await env.order(a, "til_100", expect=201))["amount_stars"] == 25
    # провайдеры сайта включены флагом — реквизиты обязательны: проверка не проходит
    await env.adm("PUT", "catalog/draft", {"payload": payload, "comment": "каталог только со звёздами"})
    check = await env.adm("POST", "catalog/draft/validate")
    assert not check["ok"]
    assert {"path": "products[0].fiscal.ikpu", "code": "required"} in check["errors"]
    assert {"path": "merchant.tin", "code": "required"} in check["errors"]
    # провайдеры сайта выключены (релиз 8.1, PAYMENTS_ENABLED не важен) — реквизиты — предупреждения, активация
    _set_flags(env, False)
    env.settings.payments_enabled = False
    check = await env.adm("POST", "catalog/draft/validate")
    env.settings.payments_enabled = True
    assert check["ok"] and check["errors"] == []
    assert {"path": "products[0].fiscal.ikpu", "code": "required"} in check["warnings"]
    assert {"path": "merchant.tin", "code": "required"} in check["warnings"]
    assert (await env.adm("POST", "catalog/draft/activate", {"comment": "продажи только звёздами"}))["version"] == 2
    # провайдер включили после активации — сайт по-прежнему без реквизитов не продаёт
    _set_flags(env, True)
    assert (await env.get(a, "catalog", chn="web"))["products"] == []
    for provider in ("payme", "click", "uzum"):
        r = await env.order(a, "til_550", provider, 409)
        assert r["code"] == "FISCAL_DATA_MISSING", provider
    assert await env.sql("SELECT 1 FROM orders WHERE channel = 'web'") == []
    # Mini App: только Stars, цены владельца
    assert (await env.order(a, "til_550", expect=201))["amount_stars"] == 125
    # реквизиты одного товара без ИНН — всё ещё нельзя; с ИНН — сайт продаёт только товары с реквизитами (прочие
    # товары с ценой в сумах без реквизитов при включённом провайдере проверку не прошли бы — активация при выключенных)
    with_fiscal = copy.deepcopy(payload)
    for p in with_fiscal["products"]:
        if p["code"] == "plus_90d":
            p["fiscal"] = {**FISCAL, "receipt_title": "TilHero Plus 90"}
    _set_flags(env, False)
    await _activate(env, with_fiscal, "реквизиты Плюс 90 без ИНН")
    _set_flags(env, True)
    assert (await env.order(a, "plus_90d", "payme", 409, start_mode="now"))["code"] == "FISCAL_DATA_MISSING"
    with_fiscal["merchant"] = {"tin": "123456789"}
    _set_flags(env, False)
    await _activate(env, with_fiscal, "реквизиты Плюс 90 и ИНН")
    _set_flags(env, True)
    web = await env.get(a, "catalog", chn="web")
    assert [p["code"] for p in web["products"]] == ["plus_90d"]
    o = await env.order(a, "plus_90d", "payme", 201, start_mode="now")
    assert o["amount_tiyin"] == 12_900_000
    assert (await env.order(a, "til_100", "click", 409))["code"] == "FISCAL_DATA_MISSING"


async def test_dev_stand_site_sells_without_fiscal_data(env: Env) -> None:
    """dev/test (стенд, e2e): реквизиты — предупреждения, сайт продаёт и без них (как до релиза 8.1)."""
    assert catalog.fiscal_strict(env.settings) is False
    a = await env.account()
    assert {p["code"] for p in (await env.get(a, "catalog", chn="web"))["products"]} == set(APPROVED)
    assert (await env.order(a, "til_100", "click", 201))["amount_tiyin"] == 500_000


# ---------------------------------------------------------------- §14 S2: pre-checkout продления подписки Stars


async def _oid(env: Env, order_no: int) -> uuid.UUID:
    return (await env.one("SELECT order_id FROM orders WHERE order_no = :n", n=order_no))[0]  # type: ignore[no-any-return]


async def _subscribe(env: Env, a: uuid.UUID, charge: str) -> tuple[str, datetime]:
    o = await env.order(a, "plus_30d", expect=201)
    payload = f"o:{await _oid(env, o['order_no'])}"
    exp = env.now + timedelta(days=30)
    await env.pay.paid(STARS, charge, payload, 250, payer_account_id=a,
                       recurring=StarsRecurrence(True, True, exp), provider_time=env.now, meta={})
    await stars_tasks.drain(env.runtime)
    return payload, exp


def _call(env: Env, operation: str, body: dict[str, Any]) -> InboundCall:
    return InboundCall(provider=STARS, operation=operation, method="POST", headers={},
                       body=json.dumps(body).encode(), content_type="application/json", client_ip=None,
                       received_at=env.now)


async def _pre_checkout(env: Env, payload: str, account: uuid.UUID | None, amount: int = 250) -> dict[str, Any]:
    adapter = TelegramStarsAdapter(env.settings, lambda: None)  # type: ignore[arg-type]
    body = {"query_id": f"pcq-{uuid.uuid4().hex[:12]}", "account_id": str(account) if account else None,
            "currency": "XTR", "total_amount": amount, "invoice_payload": payload}
    out = await adapter.handle(_call(env, "pre_checkout", body), env.pay)
    assert out.status_code == 200, out.body
    return dict(out.body)


async def _payment(env: Env, charge: str, payload: str, a: uuid.UUID, expiration: datetime, *,
                   first: bool = False) -> dict[str, Any]:
    adapter = TelegramStarsAdapter(env.settings, lambda: None)  # type: ignore[arg-type]
    body = {"telegram_payment_charge_id": charge, "account_id": str(a), "currency": "XTR", "total_amount": 250,
            "invoice_payload": payload, "is_recurring": True, "is_first_recurring": first,
            "subscription_expiration_date": expiration.isoformat(), "paid_at": env.now.isoformat()}
    out = await adapter.handle(_call(env, "payment", body), env.pay)
    await stars_tasks.drain(env.runtime)
    assert out.status_code == 200, out.body
    return dict(out.body)


OK = {"ok": True}
PAID = {"ok": False, "error": "already_paid"}


async def test_s2_renewal_pre_checkout_in_window_then_renewed_exactly_once(env: Env) -> None:
    a = await env.account()
    payload, exp1 = await _subscribe(env, a, "ch-s2-first")
    # посреди периода — вторую подписку по той же ссылке не оформить (ревью s8 🟡2)
    env.shift(days=1)
    assert await _pre_checkout(env, payload, a) == PAID
    # окно продления: ≤ 3 суток до конца срока — продление
    env.now = exp1 - RENEWAL_PRE_CHECKOUT_WINDOW - timedelta(minutes=1)
    assert await _pre_checkout(env, payload, a) == PAID
    env.now = exp1 - timedelta(days=2)
    assert await _pre_checkout(env, payload, a) == OK
    # чужой плательщик, неизвестный плательщик, другая сумма — как раньше
    assert await _pre_checkout(env, payload, await env.account()) == PAID
    assert (await _pre_checkout(env, payload, None))["ok"] is False
    assert await _pre_checkout(env, payload, a, 251) == PAID
    # продажи звёздами выключены — живая подписка продлевается; общий выключатель — нет
    env.settings.stars_enabled = False
    assert await _pre_checkout(env, payload, a) == OK
    env.settings.payments_enabled = False
    assert await _pre_checkout(env, payload, a) == {"ok": False, "error": "payments_disabled"}
    env.settings.payments_enabled = env.settings.stars_enabled = True
    # successful_payment продления: заказ renewal, период — ровно один раз (повтор charge id — тот же результат)
    exp2 = exp1 + timedelta(days=30)
    first = await _payment(env, "ch-s2-renew", payload, a, exp2)
    again = await _payment(env, "ch-s2-renew", payload, a, exp2)
    assert first == again == {"ok": True}
    rows = await env.sql("SELECT channel, status FROM orders WHERE account_id = :a AND product_code = 'plus_30d' "
                         "ORDER BY created_at", a=a)
    assert [tuple(r) for r in rows] == [("miniapp", "fulfilled"), ("renewal", "fulfilled")]
    assert (await env.one("SELECT count(*) FROM provider_transactions WHERE provider_txn_id = 'ch-s2-renew'"))[0] == 1
    assert tuple(await env.one("SELECT status, renewals, expires_at FROM stars_subscriptions")) == ("active", 1, exp2)
    periods = await env.sql("SELECT status, ends_at FROM periods WHERE account_id = :a AND source = 'order' "
                            "ORDER BY created_at", a=a)
    assert len(periods) == 2 and periods[0][1] == exp1
    assert await env.sql("SELECT kind FROM reconciliation_items") == []
    # срок подписки сдвинулся — та же ссылка посреди нового периода снова already_paid
    assert await _pre_checkout(env, payload, a) == PAID
    env.now = exp1 + timedelta(minutes=1)
    await env.tick()
    assert [r[0] for r in await env.sql("SELECT status FROM periods WHERE account_id = :a AND source = 'order' "
                                        "ORDER BY created_at", a=a)] == ["ended", "active"]


async def test_s2_late_renewal_and_closed_subscriptions(env: Env) -> None:
    a = await env.account()
    payload, exp = await _subscribe(env, a, "ch-s2-late")
    # срок кончился ≤ 3 суток назад: подписка ещё живая, затем закончилась tick'ом — продление принимается
    env.now = exp + timedelta(days=2)
    assert await _pre_checkout(env, payload, a) == OK
    await env.tick()
    assert (await env.one("SELECT status FROM stars_subscriptions"))[0] == "ended"
    assert await _pre_checkout(env, payload, a) == OK
    env.now = exp + RENEWAL_PRE_CHECKOUT_WINDOW + timedelta(minutes=1)
    assert await _pre_checkout(env, payload, a) == PAID
    # закончилась, а у аккаунта уже другая живая подписка — опоздавшее продление старой не принимается
    env.now = exp + timedelta(days=2)
    o = await env.order(a, "plus_30d", expect=201)
    payload2 = f"o:{await _oid(env, o['order_no'])}"
    await env.pay.paid(STARS, "ch-s2-second", payload2, 250, payer_account_id=a,
                       recurring=StarsRecurrence(True, True, env.now + timedelta(days=30)), provider_time=env.now,
                       meta={})
    assert await _pre_checkout(env, payload, a) == PAID
    # отменённая (автопродление выключено) и возвращённая подписки в окне — already_paid
    b = await env.account()
    payload_b, exp_b = await _subscribe(env, b, "ch-s2-canceled")
    await env.pay.stars_subscription_state(payload_b, b, "canceled")
    env.now = exp_b - timedelta(days=1)
    assert await _pre_checkout(env, payload_b, b) == PAID
    c = await env.account()
    payload_c, exp_c = await _subscribe(env, c, "ch-s2-refunded")
    await env.adm("POST", f"orders/{payload_c[2:]}/refunds", {"reason": "ученик передумал"}, 201, key="k-s2-refund")
    assert (await env.one("SELECT status FROM stars_subscriptions WHERE account_id = :c", c=c))[0] == "refunded"
    env.now = exp_c - timedelta(days=1)
    assert await _pre_checkout(env, payload_c, c) == {"ok": False, "error": "order_closed"}  # заказ возвращён


async def test_s2_without_pre_checkout_on_renewals_a_second_subscription_is_not_delivered(env: Env) -> None:
    """Если Telegram на продления pre-checkout не присылает: ученик в окне продления повторно оплатил ссылку первого
    заказа (Telegram оформил вторую подписку — is_first_recurring) — платёж записан на служебный заказ, пункт сверки,
    автопродление второй подписки отменяется; выдачи нет, первая подписка не тронута."""
    a = await env.account()
    payload, exp = await _subscribe(env, a, "ch-s2-a1")
    env.now = exp - timedelta(days=1)
    assert await _pre_checkout(env, payload, a) == OK
    out = await _payment(env, "ch-s2-a2", payload, a, env.now + timedelta(days=30), first=True)
    assert out == {"ok": True, "reconciliation": "duplicate_payment"}
    subs = await env.sql("SELECT purpose, status, renewals, expires_at FROM stars_subscriptions ORDER BY created_at")
    assert [tuple(s[:3]) for s in subs] == [("sale", "active", 0), ("unmatched", "canceled", 0)]
    assert subs[0][3] == exp
    assert env.botgw.edits[-1] == {"account_id": str(a), "telegram_payment_charge_id": "ch-s2-a2",
                                   "is_canceled": True}
    assert (await env.one("SELECT count(*) FROM periods WHERE account_id = :a AND source = 'order'", a=a))[0] == 1


# ---------------------------------------------------------------- ревью F8-13: статус массовой выдачи пробного


async def test_trials_grant_status_is_a_read(env: Env) -> None:
    state = await env.adm("GET", "trials:grant-all", perms=("billing.read",), step_up=False)
    assert state == {"enabled": False, "run": None}
    await env.adm("GET", "trials:grant-all", expect=403, perms=("dashboard.read",), step_up=False)
    env.settings.trial_on_enforcement = True
    users = [await env.account() for _ in range(2)]
    done = await env.adm("POST", "trials:grant-all", {"reason": "включаем пэйвол"}, key="k-grant-81")
    state = await env.adm("GET", "trials:grant-all", perms=("billing.read",), step_up=False)
    assert state["enabled"] is True and state["run"] == done
    assert state["run"]["status"] == "completed" and state["run"]["granted"] == len(users)
    assert state["run"]["requested_by"]["name"] == "Финансист"
    audit = [e for e in await env.events("admin.audit.recorded.v1") if e.payload["action"].startswith("billing.trials")]
    assert [e.payload["action"] for e in audit] == ["billing.trials_granted", "billing.trials_grant_completed"]
