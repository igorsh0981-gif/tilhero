/**
 * Sprint 8 «Тарифы и товары» (ADM-MONEY-03, AT-83): the active catalogue is read only; a draft from it; two prices of a
 * product (sums on the site, Telegram Stars in the Mini App); the Stars invoice title ≤ 32; the check of billing (paths
 * and codes, the fiscal warning); the activation with a fresh TOTP repeats the same command (one Idempotency-Key); the
 * history and the rollback (a new version from an archived one, with step-up); the draft conflict (If-Match).
 */
import { expect, test } from "@playwright/test";
import { openAs, typeOtp } from "./helpers";

const COMMENT = "Цена 90 дней в Stars по решению финансов от 27.11";

test("the active version is read only; a draft from it; a Stars price sells the product in the Mini App; activation with step-up keeps the key", async ({ page }) => {
  const bff = await openAs(page, "ops@tilhero.local", "#/tariffs");
  await expect(page.getByTestId("tf-active")).toContainText("v2");
  await expect(page.getByTestId("tf-readonly")).toBeVisible();
  await expect(page.getByTestId("tf-products-0-price_stars")).toHaveValue("250");
  await expect(page.getByTestId("tf-products-0-price_stars")).toHaveAttribute("readonly", "");
  // no draft — nothing to activate
  await expect(page.getByTestId("tf-activate")).toHaveCount(0);

  await page.getByTestId("tf-new-draft").click();
  await expect(page.getByTestId("tf-draft")).toContainText("v3");
  await expect(page.getByTestId("tf-readonly")).toHaveCount(0);
  // plus_90d: not sold in the Mini App until a Stars price is set
  const p90 = page.getByTestId("tf-product-1");
  await expect(p90).toContainText("в Mini App не продаётся");
  await page.getByTestId("tf-products-1-price_stars").fill("690");
  await page.getByTestId("tf-products-1-stars_title-ru").fill("TilHero Плюс — 90 дней, большой пакет минут");
  await expect(p90).toContainText("Слишком длинно");
  await expect(page.getByTestId("tf-products-1-stars_title-ru-count")).toContainText("/32");
  await page.getByTestId("tf-products-1-stars_title-ru").fill("TilHero Плюс 90");
  await page.getByTestId("tf-products-1-stars_title-uz").fill("TilHero Plus 90");
  await expect(p90).toContainText("Mini App: ⭐ 690");
  // a dirty draft is not activated: save, then check
  await expect(page.getByTestId("tf-activate")).toBeDisabled();
  await page.getByTestId("tf-comment").fill(COMMENT);
  await page.getByTestId("tf-save").click();
  await expect(page.getByText("Черновик v3 сохранён")).toBeVisible();
  const put = bff.calls("PUT", "/billing/catalog/draft").at(-1)!;
  expect((put.body as { payload: { products: Array<{ price_stars: number | null; price_tiyin: number | null }> } }).payload.products[1]).toMatchObject({ price_stars: 690, price_tiyin: 12_900_000 });
  expect(put.headers["if-match"]).toBeTruthy();

  await page.getByTestId("tf-validate").click();
  await expect(page.getByTestId("tf-check-ok")).toBeVisible();
  await expect(page.getByTestId("tf-activate")).toBeEnabled();
  await page.getByTestId("tf-activate").click();
  const dlg = page.getByTestId("tf-activate-dialog");
  await expect(dlg.getByTestId("tf-activate-changes")).toContainText("Изменённых полей");
  await dlg.locator("#cmd-reason").fill(COMMENT);
  await dlg.getByTestId("confirm-ok").click();
  await expect(page.getByTestId("stepup")).toBeVisible();
  await typeOtp(page, "stepup");
  await expect(page.getByText("Каталог v3 активирован")).toBeVisible();
  await expect(page.getByTestId("tf-active")).toContainText("v3");
  const acts = bff.calls("POST", "/billing/catalog/draft/activate");
  expect(acts).toHaveLength(2); // 403 STEP_UP_REQUIRED, then the same command with the same key
  expect(acts[1]!.headers["idempotency-key"]).toBe(acts[0]!.headers["idempotency-key"]);
  expect(bff.money.audit.at(-1)).toMatchObject({ action: "billing.catalog_activated", reason: COMMENT });
});

test("the check of billing names the field; a subscription by Telegram is 30 days only", async ({ page }) => {
  await openAs(page, "ops@tilhero.local", "#/tariffs", { money: { draft: true } });
  await expect(page.getByTestId("tf-draft")).toContainText("v3");
  // days 31 with a Telegram subscription: the form says so at once
  await page.getByTestId("tf-products-0-days").fill("31");
  await expect(page.getByTestId("tf-product-0")).toContainText("Подписка Telegram — только 30 дней");
  await page.getByTestId("tf-products-0-days").fill("30");
  await page.getByTestId("tf-products-0-minutes").fill("320");
  await page.getByTestId("tf-save").click();
  await expect(page.getByText("Черновик v3 сохранён")).toBeVisible();
  await page.getByTestId("tf-validate").click();
  await expect(page.getByTestId("tf-check-ok")).toBeVisible();
});

test("the history: the rollback makes a new version from an archived one, with step-up", async ({ page }) => {
  const bff = await openAs(page, "ops@tilhero.local", "#/tariffs");
  await page.getByTestId("tft-history").click();
  const hist = page.getByTestId("tf-history");
  await expect(hist).toContainText("v1");
  await hist.getByTestId("tf-rollback-1").click();
  const dlg = page.getByTestId("tf-rollback-dialog");
  await expect(dlg).toContainText("Будет создана версия v3 из v1");
  await dlg.locator("#cmd-reason").fill("Откат: цены в Stars ещё не согласованы");
  await dlg.getByTestId("confirm-ok").click();
  await typeOtp(page, "stepup");
  await expect(page.getByText("Активна v3 — копия v1")).toBeVisible();
  const calls = bff.calls("POST", "/billing/catalog/1/rollback");
  expect(calls).toHaveLength(2);
  expect(calls[1]!.headers["idempotency-key"]).toBe(calls[0]!.headers["idempotency-key"]);
  expect(bff.money.versions.find((v) => v.version === 2)!.status).toBe("archived");
});

test("a draft changed by another staff member: 409 DRAFT_CONFLICT, reload", async ({ page }) => {
  await openAs(page, "ops@tilhero.local", "#/tariffs", { money: { draft: true, draftConflictOnce: true } });
  await page.getByTestId("tf-products-1-price_stars").fill("700");
  await page.getByTestId("tf-products-1-stars_title-ru").fill("Плюс 90");
  await page.getByTestId("tf-products-1-stars_title-uz").fill("Plus 90");
  await page.getByTestId("tf-save").click();
  await expect(page.getByTestId("tf-conflict")).toBeVisible();
  await page.getByTestId("tf-reload").click();
  await expect(page.getByTestId("tf-conflict")).toHaveCount(0);
  await expect(page.getByTestId("tf-offer-version")).toHaveValue("1.1");
});

test("пробный всем 14+ без активного каталога: 409 CATALOG_NOT_ACTIVE — понятная причина в окне, прогона нет", async ({ page }) => {
  const bff = await openAs(page, "ops@tilhero.local", "#/tariffs", { money: { catalogNotActive: true } });
  await page.getByTestId("tf-trials").click();
  const dlg = page.getByTestId("tf-trials-dialog");
  await dlg.locator("#cmd-reason").fill("Включение пэйвола, решение владельца В4");
  await dlg.getByTestId("confirm-ok").click();
  await expect(page.getByTestId("stepup")).toBeVisible();
  await typeOtp(page, "stepup");
  await expect(dlg).toContainText("Нет активного каталога — сначала активируйте каталог, потом выдавайте пробный");
  await expect(page.getByTestId("tf-trials-run")).toHaveCount(0);
  expect(bff.money.audit.filter((a) => a.action === "billing.trials_granted")).toHaveLength(0);
});

test("пробный всем 14+ идёт фоном: «Выдача пробного идёт» с прогрессом, повторный запуск недоступен; «Обновить статус» — «завершена»", async ({ page }) => {
  const bff = await openAs(page, "ops@tilhero.local", "#/tariffs");
  await page.getByTestId("tf-trials").click();
  const dlg = page.getByTestId("tf-trials-dialog");
  await dlg.locator("#cmd-reason").fill("Включение пэйвола, решение владельца В4");
  await dlg.getByTestId("confirm-ok").click();
  await expect(page.getByTestId("stepup")).toBeVisible();
  await typeOtp(page, "stepup");
  const run = page.getByTestId("tf-trials-run");
  await expect(run).toHaveAttribute("data-status", "running");
  await expect(run).toContainText("Выдача пробного идёт.");
  await expect(page.getByTestId("tf-trials-counts")).toHaveText("Выдано: 120, пропущено: 4.");
  // выдача идёт — второго запуска нет
  await expect(page.getByTestId("tf-trials")).toBeDisabled();
  await expect(page.getByTestId("tf-trials")).toHaveAttribute("title", "Выдача пробного уже идёт — повторный запуск не нужен");
  // «Обновить статус» — чтение (ревью F8-13): GET без step-up, команда не повторяется
  bff.money.finishTrials();
  await page.getByTestId("tf-trials-refresh").click();
  await expect(run).toHaveAttribute("data-status", "completed");
  await expect(run).toContainText("Выдача пробного завершена.");
  await expect(page.getByTestId("tf-trials-counts")).toHaveText("Выдано: 214, пропущено: 9.");
  await expect(page.getByTestId("tf-trials-refresh")).toHaveCount(0);
  await expect(page.getByTestId("tf-trials")).toBeEnabled();
  const calls = bff.calls("POST", "/billing/trials:grant-all");
  expect(calls.map((c) => c.body)).toEqual(Array(calls.length).fill({ reason: "Включение пэйвола, решение владельца В4" }));
  // команда одна: 403 step-up → повтор с тем же ключом; статус — GET (при загрузке «Тарифов» и «Обновить статус»)
  expect(new Set(calls.map((c) => c.headers["idempotency-key"])).size).toBe(1);
  expect(bff.calls("GET", "/billing/trials:grant-all").length).toBeGreaterThanOrEqual(2);
  expect(bff.money.audit.filter((a) => a.action === "billing.trials_granted")).toHaveLength(1);
});

test("пробный всем 14+ уже идёт (другое окно, перезагрузка): прогресс виден при загрузке «Тарифов», «Обновить статус» — чтение без TOTP", async ({ page }) => {
  const bff = await openAs(page, "ops@tilhero.local", "#/tariffs", { money: { trialsRunning: true } });
  const run = page.getByTestId("tf-trials-run");
  await expect(run).toHaveAttribute("data-status", "running");
  await expect(page.getByTestId("tf-trials-counts")).toHaveText("Выдано: 37, пропущено: 1.");
  await expect(run).toContainText("Игорь Ш.");
  await expect(page.getByTestId("tf-trials")).toBeDisabled();
  await page.reload();
  await expect(run).toHaveAttribute("data-status", "running");
  bff.money.finishTrials();
  await page.getByTestId("tf-trials-refresh").click();
  await expect(run).toHaveAttribute("data-status", "completed");
  await expect(page.getByTestId("tf-trials-counts")).toHaveText("Выдано: 214, пропущено: 9.");
  await expect(page.getByTestId("stepup")).toHaveCount(0);
  expect(bff.calls("POST", "/billing/trials:grant-all")).toHaveLength(0);
  expect(bff.calls("GET", "/billing/trials:grant-all").every((c) => !c.headers["idempotency-key"])).toBe(true);
});

test("пробный всем 14+ выключен в billing (TRIAL_ON_ENFORCEMENT): кнопка недоступна с подсказкой", async ({ page }) => {
  await openAs(page, "ops@tilhero.local", "#/tariffs", { money: { trialGrantOff: true } });
  await expect(page.getByTestId("tf-trials")).toBeDisabled();
  await expect(page.getByTestId("tf-trials")).toHaveAttribute("title", "Массовая выдача пробного выключена в billing (TRIAL_ON_ENFORCEMENT)");
  await expect(page.getByTestId("tf-trials-run")).toHaveCount(0);
});
