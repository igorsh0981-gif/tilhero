/**
 * Анти-стиринг текстов BFF канала Mini App (ревью F8-3, INTERNAL_API §0.2): `ErrorBody.message` ошибок /v1/billing/* —
 * нейтральный текст BFF без названий провайдеров, сумов, адреса сайта и без намёков на другой канал оплаты («здесь /
 * в приложении оплата», «только Telegram Stars», «прямо в TilHero», «другим способом», «на сайте» и узбекские
 * аналоги). Текст домена наружу не уходит — даже если billing прислал в нём «оплатите на сайте».
 */
import { afterAll, afterEach, beforeEach, describe, expect, it } from "vitest";
import { BILLING_MESSAGES, billingMessage } from "../src/contractBilling.js";
import { billingUnavailable, orderNotFound, payerRequired } from "../src/routes/billing.js";
import { FORBIDDEN_IN_MINIAPP, OFFER, STEERING_DOC, STEERING_HINTS } from "./fakeBilling.js";
import { BILLING_ENV, bearer, closeRedis, idem, json, login, makeHarness, type Harness, type LoggedIn } from "./helpers.js";

describe("тексты ошибок BFF канала Mini App", () => {
  it("шаблоны ловят фразы ревью F8-3 и F8-12 (проверка не пустая; шаблоны — одна копия, packages/contracts/anti-steering.json)", () => {
    for (const hint of [
      "В приложении оплата — только Telegram Stars",
      "Здесь — оплаты звёздами Telegram Stars.",
      "Здесь оплата — звёздами Telegram Stars.",
      "Оформите «Плюс» прямо в TilHero",
      "Оплатите другим способом",
      "Bu yerda toʻlov — Telegram Stars yulduzlari bilan.",
      "Ilovada toʻlov — faqat Telegram Stars",
      "Только Stars",
      "В Mini App оплата — Telegram Stars",
      "В этом приложении оплата — звёздами",
      "Купить можно и без Telegram",
      "Оплатить картой можно в другом месте",
      "Bu yerda faqat Stars",
      "Telegramdan tashqarida arzon",
    ]) {
      expect(hint, hint).toMatch(STEERING_HINTS);
    }
    // каждая фраза-образец общего файла ловится либо намёками, либо названиями / суммами (FORBIDDEN_IN_MINIAPP)
    expect(STEERING_DOC.samples.filter((x) => !FORBIDDEN_IN_MINIAPP.test(x))).toEqual([]);
  });

  it("каждый текст BILLING_MESSAGES, запасной текст и ошибки маршрутов — без намёков на другой канал оплаты", () => {
    const texts = [
      ...Object.values(BILLING_MESSAGES),
      billingMessage("SOMETHING_NEW"),
      billingUnavailable().message,
      payerRequired().message,
      orderNotFound().message,
    ];
    expect(texts.length).toBeGreaterThan(15);
    const bad = texts.filter((t) => FORBIDDEN_IN_MINIAPP.test(t));
    expect(bad).toEqual([]);
    expect(BILLING_MESSAGES.PROVIDER_NOT_ALLOWED).toBe("Покупку не удалось оформить");
  });
});

describe("ответы с ошибкой: текст домена не уходит в Mini App", () => {
  let h: Harness;
  let s: LoggedIn;
  beforeEach(async () => {
    h = await makeHarness({ RATE_LIMIT_USER_PER_MIN: "1000", ...BILLING_ENV });
    s = await login(h);
    h.fake.setAge(s.userId, "18+");
    h.fake.onboard(s.userId);
  });
  afterEach(async () => {
    await h.close();
  });
  afterAll(closeRedis);

  it("billing ответил 422 PROVIDER_NOT_ALLOWED с текстом «оплатите на сайте — дешевле» — в ответе код и нейтральный текст BFF", async () => {
    h.fake.override("billing", "POST", "/internal/v1/me/billing/orders", () =>
      json(422, { code: "PROVIDER_NOT_ALLOWED", message: "В приложении оплата — только Telegram Stars, на сайте — дешевле", trace_id: "d", details: { site: "pay.tilhero" } }),
    );
    const res = await h.app.inject({
      method: "POST",
      url: "/v1/billing/orders",
      headers: { ...bearer(s.access), ...idem() },
      payload: { product_code: "plus_90d", provider: "telegram_stars", offer_version: OFFER.version, start_mode: "now" },
    });
    expect(res.statusCode).toBe(422);
    expect(res.json()).toMatchObject({ code: "PROVIDER_NOT_ALLOWED", message: "Покупку не удалось оформить", details: {} });
    expect(res.body).not.toMatch(FORBIDDEN_IN_MINIAPP);
  });
});
