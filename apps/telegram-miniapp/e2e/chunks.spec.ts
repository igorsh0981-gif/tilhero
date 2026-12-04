/**
 * Sprint 9 (stream T): every screen but Home is a lazy chunk. A chunk that does not arrive is a clear screen with
 * «Повторить», never a white page: offline the fetch is not started and «Повторить» opens the screen in place once the
 * network is back; a failed fetch (the browser keeps it for that URL) — «Повторить» reloads the Mini App.
 */
import { expect, test, type Page } from "@playwright/test";
import * as F from "./fixtures/data";
import { open } from "./helpers";

const ALL_SEEN = [F.WELCOME.id, F.UPDATE_1.id, F.UPDATE_2.id];
/** the module of the notification center (the dev server serves source modules; a build — /assets/Inbox-*.js) */
const INBOX_MODULE = /\/src\/screens\/inbox\/Inbox\.tsx/;

const setOnline = (page: Page, online: boolean) =>
  page.evaluate((v) => Object.defineProperty(navigator, "onLine", { configurable: true, get: () => v }), online);

test("offline: the screen did not load → «Экран не загрузился», «Назад» works; online «Повторить» opens it in place", async ({ page }) => {
  await open(page, { onboarded: true, seen: ALL_SEEN });
  await expect(page.getByTestId("home")).toBeVisible();
  let fetched = 0;
  page.on("request", (r) => {
    if (INBOX_MODULE.test(r.url())) fetched++;
  });
  await setOnline(page, false);
  await page.getByTestId("bell").click();
  const err = page.getByTestId("chunk-error");
  await expect(err).toContainText("Экран не загрузился");
  await expect(err).toContainText("Проверьте интернет и нажмите «Повторить».");
  expect(fetched).toBe(0);
  // «Назад» of the screen leads home; the bell again — the same clear screen
  await page.getByTestId("bar-back").click();
  await expect(page.getByTestId("home")).toBeVisible();
  await page.getByTestId("bell").click();
  await expect(err).toBeVisible();
  await setOnline(page, true);
  await page.getByTestId("chunk-retry").click();
  await expect(page.getByTestId("inbox")).toBeVisible();
  await expect(page.getByTestId("inbox-item")).toHaveCount(3);
  expect(fetched).toBe(1);
});

test("a failed fetch of the chunk → «Повторить» reloads the Mini App: same launch, the screen opens", async ({ page }) => {
  await open(page, { onboarded: true, seen: ALL_SEEN });
  await expect(page.getByTestId("home")).toBeVisible();
  await page.route(INBOX_MODULE, (route) => route.abort("internetdisconnected"));
  await page.getByTestId("bell").click();
  await expect(page.getByTestId("chunk-error")).toContainText("Экран не загрузился");
  await expect(page.getByTestId("tab-home")).toHaveCount(0); // a pushed screen: no tabs, «Назад» instead
  await page.unroute(INBOX_MODULE);
  const reloaded = page.waitForEvent("load");
  await page.getByTestId("chunk-retry").click();
  await reloaded;
  await expect(page.getByTestId("home")).toBeVisible();
  await page.getByTestId("bell").click();
  await expect(page.getByTestId("inbox-item")).toHaveCount(3);
});

test("a tab whose chunk did not arrive: the bar and the tabs stay, «Повторить» in the tab area", async ({ page }) => {
  await open(page, { onboarded: true, seen: ALL_SEEN });
  await expect(page.getByTestId("home")).toBeVisible();
  await setOnline(page, false);
  await page.getByTestId("tab-profile").click();
  await expect(page.getByTestId("chunk-error")).toBeVisible();
  await expect(page.getByTestId("tab-home")).toBeVisible();
  // another tab clears it
  await page.getByTestId("tab-home").click();
  await expect(page.getByTestId("home")).toBeVisible();
  await expect(page.getByTestId("chunk-error")).toHaveCount(0);
  await setOnline(page, true);
  await page.getByTestId("tab-profile").click();
  await expect(page.getByTestId("profile")).toBeVisible();
});
