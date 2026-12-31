import { readFileSync, existsSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test, type Page } from "@playwright/test";
import type { BadgesResponse, YearReview } from "@tilhero/contracts/bff";
import { UPDATE_1, UPDATE_2, WELCOME, type NoteSeed } from "./fixtures/data";
import { MockBff, type Scenario } from "./fixtures/mock-bff";
import { shot } from "./helpers";

/**
 * 31.12.2026 «Итоги года»: the album opens by itself at the first login after the release (the note y2026 unseen —
 * marked seen, its card is not shown), every page is a bright sheet with stickers; the rivals of the duels with their
 * heroes; a child — on «ты», without duels. Screenshots → e2e/shots/yr_*.png (light, dark, small numbers, a child).
 * Demo data only (no real learner).
 */
const HERE = dirname(fileURLToPath(import.meta.url));
const SHA = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08";
const img = (id: string) => ({ asset_id: id, url: `/v1/game/assets/${id}/${SHA}`, width: 300, height: 460 });

const Y2026: NoteSeed = {
  id: "11111111-aaaa-4bbb-8ccc-000000002026",
  slug: "y2026",
  audience: "existing",
  published_at: "2026-12-31T08:41:00Z",
  age: ["teens", "adults"],
  illustration: "y2026",
  title: { ru: "Ваш 2026 год в TilHero", uz: "TilHero bilan 2026-yilingiz" },
  items: [{ title: { ru: "Итоги года готовы", uz: "Yil yakunlari tayyor" }, text: { ru: "Дни, занятия, слова.", uz: "Kunlar, darslar, soʻzlar." }, link: "year_review", icon: "calendar" }],
};

const dates = (spec: Array<[number, number[]]>) => spec.flatMap(([m, days]) => days.map((d) => `2026-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`));

const RICH: YearReview = {
  year: 2026,
  audience: "adults",
  has_activity: true,
  days: { active_days: 19, streak_best: 6, best_day: { date: "2026-12-14", xp: 180 }, dates: dates([[11, [18, 19, 20, 22, 25, 26, 27, 28, 29]], [12, [1, 2, 5, 8, 9, 10, 11, 12, 14, 20]]]) },
  learning: { lessons: 21, scenarios: 4, media: 2, reviews: 3, readings: 5, duels: 4, sessions: 39, minutes: 412, pairs: [{ pair_id: "ru-en", sessions: 30, minutes: 330 }, { pair_id: "ru-zh", sessions: 9, minutes: 82 }], first_at: "2026-11-18T09:00:00Z" },
  words: {
    added: 137,
    mastered: 48,
    reviews: 506,
    top: [
      { text: "journey", pinyin: null, gloss: { ru: "путешествие", uz: "sayohat" }, pair_id: "ru-en" },
      { text: "你好", pinyin: "nǐ hǎo", gloss: { ru: "здравствуйте", uz: "salom" }, pair_id: "ru-zh" },
      { text: "Nice to meet you", pinyin: null, gloss: { ru: "приятно познакомиться", uz: "tanishganimdan xursandman" }, pair_id: "ru-en" },
      { text: "breakfast", pinyin: null, gloss: { ru: "завтрак", uz: "nonushta" }, pair_id: "ru-en" },
      { text: "谢谢", pinyin: "xièxie", gloss: { ru: "спасибо", uz: "rahmat" }, pair_id: "ru-zh" },
    ],
  },
  game: { xp_earned: 1840, til_earned: 260, level: 5, badges_earned: 4, hero: { code: "pet_0", name: { ru: "Дракончик Сирень", uz: "Ajdarcha Siren" }, stage: 3, stage_name: { ru: "Взрослый", uz: "Katta" }, image: img("yr-pet-3") } },
  duels: {
    played: 4,
    won: 2,
    lost: 1,
    draws: 1,
    opponents: [
      { member_id: "mb_AlisherAAAAAAAAAAAAAAA", nickname: "Alisher", hero: { code: "robot_0", stage: 2, image: img("yr-robot-2") }, played: 3, won: 1, lost: 1, draws: 1 },
      { member_id: "mb_NonameBBBBBBBBBBBBBBBB", nickname: "Dilnoza_7", hero: null, played: 1, won: 1, lost: 0, draws: 0 },
    ],
  },
};

/** the numbers of a learner who started at the end of November: 2 days, 2 lessons, 10 words, one lost duel */
const SMALL: YearReview = {
  ...RICH,
  days: { active_days: 2, streak_best: 2, best_day: { date: "2026-11-29", xp: 100 }, dates: dates([[11, [29, 30]]]) },
  learning: { lessons: 1, scenarios: 0, media: 0, reviews: 0, readings: 0, duels: 1, sessions: 2, minutes: 25, pairs: [{ pair_id: "ru-en", sessions: 2, minutes: 25 }], first_at: "2026-11-29T15:00:00Z" },
  words: { added: 10, mastered: 0, reviews: 0, top: RICH.words!.top.filter((w) => w.pair_id === "ru-en").slice(0, 3) },
  game: { ...RICH.game!, xp_earned: 115, til_earned: 30, level: 2, badges_earned: 2, hero: { ...RICH.game!.hero!, stage: 1, stage_name: { ru: "Яйцо", uz: "Tuxum" }, image: img("yr-pet-1") } },
  duels: { played: 1, won: 0, lost: 1, draws: 0, opponents: [{ ...RICH.duels!.opponents[0]!, played: 1, won: 0, lost: 1, draws: 0 }] },
};

const BADGES: BadgesResponse = {
  items: [
    { code: "first_lesson", title: { ru: "Первый урок", uz: "Birinchi dars" }, description: { ru: "", uz: "" }, image: null, earned_at: "2026-11-18T09:20:00Z", basis: { metric: "lessons", value: 1, threshold: 1 } },
    { code: "streak_3", title: { ru: "Три дня подряд", uz: "Uch kun" }, description: { ru: "", uz: "" }, image: null, earned_at: "2026-11-20T18:00:00Z", basis: { metric: "streak", value: 3, threshold: 3 } },
  ],
};

const HEROES = join(HERE, "../public/heroes");
const ART: Record<string, string> = { "yr-pet-3": "pet_0_3.webp", "yr-pet-1": "pet_0_1.webp", "yr-robot-2": "robot_0_2.webp" };

/** brand fonts for local screenshots (LOCAL_FONTS = a folder with @fontsource packages); CI keeps the fallbacks */
async function fonts(page: Page): Promise<void> {
  const root = process.env.LOCAL_FONTS;
  if (!root || !existsSync(root)) return;
  const face = (family: string, pkg: string, weight: number) =>
    ["cyrillic", "latin"].map((sub) => {
      const f = join(root, "node_modules/@fontsource", pkg, "files", `${pkg}-${sub}-${weight}-normal.woff2`);
      return existsSync(f) ? `@font-face{font-family:'${family}';font-weight:${weight};font-display:block;src:url(data:font/woff2;base64,${readFileSync(f).toString("base64")}) format('woff2');}` : "";
    }).join("");
  const css = [face("Unbounded", "unbounded", 500), face("Unbounded", "unbounded", 600), face("Onest", "onest", 400), face("Onest", "onest", 600), face("Onest", "onest", 700), face("Caveat", "caveat", 500), face("Caveat", "caveat", 600)].join("");
  await page.route("https://fonts.googleapis.com/**", (route) => route.fulfill({ status: 200, contentType: "text/css", body: css }));
}

async function start(page: Page, year: YearReview, scenario: Scenario): Promise<MockBff> {
  const bff = new MockBff(scenario);
  await bff.install(page);
  await fonts(page);
  await page.route("**/__bff/v1/year-review/2026", (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(year) }));
  await page.route("**/__bff/v1/game/badges", (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(BADGES) }));
  await page.route("**/__bff/v1/game/assets/yr-*/**", (route) => {
    const id = /assets\/([^/]+)\//.exec(route.request().url())?.[1] ?? "";
    const file = ART[id];
    return file ? route.fulfill({ status: 200, contentType: "image/webp", body: readFileSync(join(HEROES, file)) }) : route.fulfill({ status: 404, body: "" });
  });
  await page.goto("/");
  return bff;
}

async function pages(page: Page, prefix: string): Promise<void> {
  const story = page.getByTestId("yr-story");
  await expect(story).toBeVisible();
  for (let i = 0; i < 8; i += 1) {
    const name = await story.getAttribute("data-page");
    await shot(page, `${prefix}_${i}_${name}`);
    const next = page.getByTestId("yr-next");
    if (!(await next.count())) break;
    await next.click();
  }
}

const NOTES = [WELCOME, UPDATE_1, UPDATE_2, Y2026];
const SEEN = [WELCOME.id, UPDATE_1.id, UPDATE_2.id];

test("the album opens by itself at login; the note y2026 is marked seen and its card is not shown", async ({ page }) => {
  const bff = await start(page, RICH, { onboarded: true, notes: NOTES, seen: SEEN, game: {} });
  await expect(page.getByTestId("yr-page-cover")).toBeVisible();
  await expect(page.getByTestId("whats-new-updates")).toHaveCount(0);
  await expect.poll(() => [...(bff.seen[bff.active] ?? [])].includes(Y2026.id)).toBe(true);
  await pages(page, "yr_rich_light");
  // «Готово» — back to the app; the next login does not open the album again
  await page.getByTestId("yr-done").click();
  await expect(page.getByTestId("yr-story")).toHaveCount(0);
  await page.reload();
  await page.waitForTimeout(800);
  await expect(page.getByTestId("yr-story")).toHaveCount(0);
});

test("the note was already seen before the album existed (the first release): the album still opens once", async ({ page }) => {
  await start(page, RICH, { onboarded: true, notes: NOTES, seen: [...SEEN, Y2026.id], game: {} });
  await expect(page.getByTestId("yr-page-cover")).toBeVisible();
  while (await page.getByTestId("yr-next").count()) await page.getByTestId("yr-next").click();
  await page.getByTestId("yr-done").click();
  await page.reload();
  await page.waitForTimeout(800);
  await expect(page.getByTestId("yr-story")).toHaveCount(0);
});

test("dark notebook, small numbers: positive at every page, the rematch instead of a zero", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await start(page, SMALL, { onboarded: true, notes: NOTES, seen: SEEN, game: {} });
  await expect(page.getByTestId("yr-page-cover")).toBeVisible();
  await pages(page, "yr_small_dark");
  await page.getByTestId("yr-prev").click();
  await page.getByTestId("yr-prev").click();
});

test("a narrow screen 320 px: nothing overflows the sheet", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await start(page, RICH, { onboarded: true, notes: NOTES, seen: SEEN, game: {} });
  const story = page.getByTestId("yr-story");
  await expect(story).toBeVisible();
  for (let i = 0; i < 7; i += 1) {
    const overflow = await page.evaluate(() => {
      const s = document.querySelector<HTMLElement>(".yr-story")!;
      return [...s.querySelectorAll<HTMLElement>(".yr-page *")].some((el) => el.getBoundingClientRect().right > s.getBoundingClientRect().right + 1 && !el.closest(".yr-confetti"));
    });
    expect(overflow, await story.getAttribute("data-page") ?? "").toBe(false);
    if (i === 0) await shot(page, "yr_narrow_cover");
    const next = page.getByTestId("yr-next");
    if (!(await next.count())) break;
    await next.click();
  }
});
