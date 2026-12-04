/**
 * Sprint 9 (stream T): every section is a lazy chunk with the dictionaries it uses. A chunk that does not arrive is the
 * section's «Раздел не открылся» with the network hint — the menu and the header stay: offline nothing is fetched and
 * «Обновить раздел» opens it in place once the network is back; a failed fetch (kept by the browser for that URL) —
 * «Обновить раздел» reloads the page. The texts of a section are there when it opens (RU and EN).
 */
import { expect, test, type Page } from "@playwright/test";
import { nav, openAs } from "./helpers";

/** the module of «Аудит» (the dev server serves source modules; a build — /assets/Audit-*.js) */
const AUDIT_MODULE = /\/src\/screens\/audit\/Audit\.tsx/;

const setOnline = (page: Page, online: boolean) =>
  page.evaluate((v) => Object.defineProperty(navigator, "onLine", { configurable: true, get: () => v }), online);

test("offline: the section did not load → «Раздел не открылся», the menu works; online «Обновить раздел» opens it in place", async ({ page }) => {
  await openAs(page, "admin@tilhero.local", "#/overview");
  await expect(page.getByTestId("page-overview")).toBeVisible();
  let fetched = 0;
  page.on("request", (r) => {
    if (AUDIT_MODULE.test(r.url())) fetched++;
  });
  await setOnline(page, false);
  await page.locator('[data-nav="audit"]').click();
  const crash = page.getByTestId("section-crash");
  await expect(crash).toContainText("Раздел не открылся");
  await expect(crash).toContainText("Раздел не загрузился — проверьте подключение к сети и обновите раздел.");
  expect(fetched).toBe(0);
  await expect(page.getByTestId("sidenav")).toBeVisible();
  await setOnline(page, true);
  await page.getByTestId("crash-retry").click();
  await expect(page.getByTestId("page-audit")).toBeVisible();
  await expect(crash).toHaveCount(0);
  expect(fetched).toBe(1);
});

test("a failed fetch of the section chunk → «Обновить раздел» reloads the page; the section opens", async ({ page }) => {
  await openAs(page, "admin@tilhero.local", "#/overview");
  await expect(page.getByTestId("page-overview")).toBeVisible();
  await page.route(AUDIT_MODULE, (route) => route.abort("internetdisconnected"));
  await page.locator('[data-nav="audit"]').click();
  await expect(page.getByTestId("section-crash")).toContainText("Раздел не загрузился");
  await page.unroute(AUDIT_MODULE);
  const reloaded = page.waitForEvent("load");
  await page.getByTestId("crash-retry").click();
  await reloaded;
  await expect(page.getByTestId("shell")).toBeVisible();
  await expect(page.getByTestId("page-audit")).toBeVisible();
});

test("the texts of a section arrive with it: «Деньги» in RU, then EN without a reload", async ({ page }) => {
  await openAs(page, "admin@tilhero.local", "#/overview");
  await nav(page, "finance");
  await expect(page.getByTestId("page-title")).toHaveText("Финансовый обзор");
  const main = page.getByTestId("page-finance");
  // no bare keys (a section not loaded would show «fin.period» and the like)
  await expect(main).not.toContainText(/\b(fin|mny|money|pay|tf)\.[a-z][A-Za-z.]+/);
  await page.getByTestId("lang-en").click();
  await expect(page.getByTestId("page-title")).toHaveText("Finance overview");
  await expect(main).not.toContainText(/\b(fin|mny|money|pay|tf)\.[a-z][A-Za-z.]+/);
});
