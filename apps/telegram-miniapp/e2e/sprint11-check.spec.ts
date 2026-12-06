import { expect, test, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import * as F from "./fixtures/data";
import { MICRO_LESSON, UZ_LESSON, type LessonsScenario } from "./fixtures/lessons";
import type { MockBff, Scenario } from "./fixtures/mock-bff";
import { installSpeech } from "./fixtures/speech";
import { CYRILLIC, open, settle } from "./helpers";

/**
 * Sprint 11 · stream R on the mock BFF (bff.ts «Спринт 11 · поток R»): «Проверка урока» in the summary — at once after
 * the lesson every check item ✓ / ✗ and the score; a wrong one: your answer → the right one, the type of the mistake
 * in plain words, «Правило урока» (folded); «Исправить ошибки» repeats only the wrong items in the player (the
 * correctness at once, no evaluation) → «Исправлено N из M». All right (a short lesson), 2 mistakes (the lesson of
 * five stages, the evaluation later), a child (simpler words, no types), Uzbek (the Latin answers `uz-Latn`, the
 * translations `ru`). Screenshots of the summary at 360 px: light / dark, RU / UZ → /tmp/s11-check-shots.
 */
const ALL_SEEN = [F.WELCOME.id, F.UPDATE_1.id, F.UPDATE_2.id];
const SHOTS = process.env.S11_CHECK_SHOTS ?? "/tmp/s11-check-shots";
mkdirSync(SHOTS, { recursive: true });

async function start(page: Page, lessons: LessonsScenario = {}, sc: Scenario = {}): Promise<MockBff> {
  await installSpeech(page);
  return open(page, { onboarded: true, seen: ALL_SEEN, content: { diag: "completed" }, lessons, ...sc });
}

async function choose(page: Page, type: string, opt: number) {
  await expect(page.getByTestId(`pl-item-${type}`)).toBeVisible();
  await page.getByTestId(`pl-opt-${opt}`).click();
  await page.getByTestId("pl-answer").click();
}

/** Review M11-1: the option by its text — the right one is not always the first (the server shuffles the options). */
async function chooseText(page: Page, type: string, text: string) {
  await expect(page.getByTestId(`pl-item-${type}`)).toBeVisible();
  await page.getByTestId(/^pl-opt-\d+$/).filter({ hasText: text }).click();
  await page.getByTestId("pl-answer").click();
}

async function toTab(page: Page, tab: "lessons" | "home") {
  const bar = page.getByTestId(`tab-${tab}`);
  const back = page.getByTestId("bar-back").first();
  for (let i = 0; i < 6; i++) {
    await expect(bar.or(back)).toBeVisible();
    if (await bar.isVisible()) break;
    await back.click();
    await settle(page);
  }
  await bar.click();
}

/** The lesson of five stages «В кафе» to the check: retrieval, explanation, the meaning, the roleplay by choices. */
async function cafeToCheck(page: Page) {
  await page.getByTestId("start-lesson").click();
  await page.getByTestId("lc-start").click();
  await choose(page, "single_choice", 0);
  await page.getByTestId("pl-next").click();
  for (const w of [1, 3, 4, 0, 2]) await page.getByTestId(`ow-word-${w}`).click();
  await page.getByTestId("pl-answer").click();
  await page.getByTestId("pl-next").click();
  await expect(page.getByTestId("pl-explanation")).toBeVisible();
  await page.getByTestId("pl-next").click();
  await choose(page, "meaning_check", 0);
  await page.getByTestId("pl-next").click();
  await page.getByTestId("rp-choice-c1").click();
  await page.getByTestId("rp-choice-c3").click();
  await expect(page.getByTestId("pl-outcome")).toBeVisible();
  await page.getByTestId("pl-next").click();
  await expect(page.getByTestId("pl-graded")).toBeVisible();
}

test.describe("спринт 11 · «Проверка урока»", () => {
  test("короткий урок, всё верно: «1 из 1», «Все задания — верно», без «Исправить ошибки»", async ({ page }) => {
    const bff = await start(page);
    await toTab(page, "lessons");
    await page.getByTestId("ls-view").getByRole("button", { name: /Все уроки/ }).click();
    await page.getByTestId(`al-lesson-${MICRO_LESSON}`).click();
    await page.getByTestId("lc-start").click();
    await expect(page.getByTestId("pl-word-intro")).toBeVisible();
    await page.getByTestId("pl-next").click();
    await choose(page, "meaning_choice", 1);
    await page.getByTestId("pl-next").click();
    await choose(page, "listen_choice", 1);
    await page.getByTestId("pl-next").click();
    await choose(page, "en_choice", 2);
    await page.getByTestId("pl-next").click();
    for (const [l, r] of [[0, 1], [1, 2], [2, 0]] as const) {
      await page.getByTestId(`pl-pair-l-${l}`).click();
      await page.getByTestId(`pl-pair-r-${r}`).click();
    }
    await page.getByTestId("pl-answer").click();
    await page.getByTestId("pl-next").click();
    await page.getByTestId("pl-next").click(); // the pause of the part
    await page.getByTestId("pl-next").click(); // the tip
    for (const i of [1, 2, 0]) await page.getByTestId(`pl-tile-${i}`).click();
    await page.getByTestId("pl-answer").click();
    await page.getByTestId("pl-next").click();
    await choose(page, "gap_fill", 1);
    await page.getByTestId("pl-next").click();
    await page.getByTestId("pl-next").click(); // the pause of the part
    await page.getByTestId("rp-choice-c-two").click();
    await page.getByTestId("pl-next").click();
    await choose(page, "single_choice", 0);
    await page.getByTestId("pl-finish").click();
    await expect(page.getByTestId("sm-check-score")).toHaveText("1 из 1");
    await expect(page.getByTestId("sm-check-all")).toHaveText("Все задания — верно. Отличная работа!");
    await expect(page.getByTestId("sm-check-c-num-1")).toHaveAttribute("data-correct", "true");
    await expect(page.getByTestId("sm-check-c-num-1").getByTestId("sm-check-mark")).toHaveAttribute("aria-label", "верно");
    await expect(page.getByTestId("sm-fix")).toHaveCount(0);
    await expect(page.getByTestId("sm-check-type")).toHaveCount(0);
    expect(bff.calls("POST", /\/fix$/)).toHaveLength(0);
  });

  test("2 ошибки: сразу ✓/✗ и счёт (оценка ещё не пришла), разбор и правило урока; «Исправить ошибки» → практика → «Исправлено 2 из 2»", async ({ page }) => {
    test.setTimeout(90_000);
    const bff = await start(page, { evaluationLater: true });
    await cafeToCheck(page);
    await page.getByTestId("pl-gap-input").fill("likes");
    await page.getByTestId("pl-answer").click();
    await choose(page, "translate_choice", 2);
    await page.getByTestId("pl-open-input").fill("I'd like a latte to go and the bill, please.");
    await page.getByTestId("pl-open-send").click();
    await page.getByTestId("pl-finish").click();
    // the summary: the check at once, the evaluation later
    const block = page.getByTestId("sm-check");
    await expect(block.getByRole("heading")).toHaveText("Проверка");
    await expect(page.getByTestId("sm-check-score")).toHaveText("0 из 2");
    await expect(page.getByTestId("sm-pending")).toBeVisible();
    const gap = page.getByTestId("sm-check-a-gap");
    await expect(gap.getByTestId("sm-check-mark")).toHaveAttribute("aria-label", "неверно");
    await expect(gap).toContainText("Впишите пропущенное слово");
    await expect(gap.getByTestId("sm-check-yours")).toHaveText("likes");
    await expect(gap.getByTestId("sm-check-right")).toHaveText("like");
    await expect(gap.getByTestId("sm-check-type")).toHaveText("грамматика");
    const trans = page.getByTestId("sm-check-a-trans");
    await expect(trans.getByTestId("sm-check-yours")).toHaveText("У меня есть вода.");
    await expect(trans.getByTestId("sm-check-yours")).toHaveAttribute("lang", "ru");
    await expect(trans.getByTestId("sm-check-right")).toHaveText("Можно мне воды?");
    await expect(trans.getByTestId("sm-check-type")).toHaveText("неверный вариант");
    // «Верный ответ», not «Верно» under the mark «неверно» (F11-7)
    await expect(gap.locator("dt").nth(1)).toHaveText("Верный ответ");
    // «Правило урока»: one under the list (F11-7), folded, opens with the text of the explanation; a touch target of
    // 44 px (F11-2)
    await expect(gap.getByTestId("sm-check-rule")).toHaveCount(0);
    await expect(page.getByTestId("sm-check-rule")).toHaveCount(1);
    const rule = page.getByTestId("sm-check-rule");
    expect((await rule.locator("summary").boundingBox())!.height).toBeGreaterThanOrEqual(44);
    await expect(rule).not.toHaveAttribute("open", "");
    await rule.getByText("Правило урока").click();
    await expect(rule).toHaveAttribute("open", "");
    await expect(rule).toContainText("Вежливо — I’d like (я бы хотел)");
    // no duplicates of the check: no «Задания с ошибкой», no «Повторить упражнения»
    await expect(page.getByTestId("sm-items")).toHaveCount(0);
    await expect(page.getByTestId("sm-review")).toHaveCount(0);
    // «Исправить ошибки» → only the wrong items, the correctness at once
    await expect(page.getByTestId("sm-fix")).toHaveText("Исправить ошибки");
    await page.getByTestId("sm-fix").click();
    expect(bff.last("POST", /\/fix$/)?.headers["idempotency-key"]).toMatch(/^[0-9a-f-]{36}$/);
    await expect(page.getByTestId("pl-item-gap_fill")).toBeVisible();
    await expect(page.getByTestId("pl-graded")).toHaveCount(0);
    await expect(page.getByTestId("pl-hint-btn")).toHaveCount(0);
    await page.getByTestId("pl-gap-input").fill("like");
    await page.getByTestId("pl-answer").click();
    await expect(page.getByTestId("pl-feedback")).toContainText("Верно!");
    await page.getByTestId("pl-next").click();
    await choose(page, "translate_choice", 0);
    await expect(page.getByTestId("pl-feedback")).toContainText("Верно!");
    await page.getByTestId("pl-next").click();
    await page.getByTestId("pl-finish").click();
    await expect(page.getByTestId("sm-task")).toHaveText("Исправлено 2 из 2");
    await expect(page.getByTestId("sm-check")).toHaveAttribute("data-mode", "fix");
    await expect(page.getByTestId("sm-check-all")).toHaveText("Все ошибки исправлены!");
    await expect(page.getByTestId("sm-pending")).toHaveCount(0);
    await expect(page.getByTestId("sm-fix")).toHaveCount(0);
    expect(bff.calls("POST", /\/fix$/)).toHaveLength(1);
  });

  test("ребёнок: те же данные, проще слова, без типа ошибки; «Исправить ошибки» → «Исправлено 1 из 1»", async ({ page }) => {
    await start(page, {}, { child: true });
    await page.getByTestId("start-lesson").click();
    await page.getByTestId("lc-start").click();
    await page.getByTestId("pl-next").click();
    await page.getByTestId("pl-next").click();
    await page.getByTestId("rp-choice-c1").click();
    await page.getByTestId("rp-choice-c4").click();
    await page.getByTestId("pl-next").click();
    await choose(page, "single_choice", 1);
    await page.getByTestId("pl-finish").click();
    const block = page.getByTestId("sm-check");
    await expect(block.getByRole("heading")).toHaveText("Проверим ответы");
    const row = page.getByTestId("sm-check-k-colour");
    await expect(row).toContainText("Твой ответ");
    await expect(row).toContainText("Правильно");
    await expect(row.getByTestId("sm-check-mark")).toHaveAttribute("aria-label", "пока не так");
    await expect(page.getByTestId("sm-check-type")).toHaveCount(0);
    await expect(block).not.toContainText("Тип ошибки");
    await expect(block).toContainText("Попробуй эти задания ещё раз");
    await expect(page.getByTestId("sm-check-rule")).toBeVisible();
    await page.getByTestId("sm-fix").click();
    await choose(page, "single_choice", 0);
    await expect(page.getByTestId("pl-feedback")).toBeVisible();
    await page.getByTestId("pl-next").click();
    await page.getByTestId("pl-finish").click();
    await expect(page.getByTestId("sm-task")).toHaveText("Исправлено 1 из 1");
  });

  test("узбекский урок: ответы латиницей (uz-Latn), переводы — ru; пропущенный апостроф — неверно с верным написанием", async ({ page }) => {
    test.setTimeout(90_000);
    await start(page, {}, { uzActive: true });
    await toTab(page, "lessons");
    await page.getByTestId("ls-view").getByRole("button").nth(1).click();
    await page.getByTestId(`al-lesson-${UZ_LESSON}`).click();
    await page.getByTestId("lc-start").click();
    await page.getByTestId("pl-next").click();
    await choose(page, "meaning_choice", 1);
    await page.getByTestId("pl-next").click();
    await choose(page, "en_choice", 1);
    await page.getByTestId("pl-next").click();
    for (const [l, r] of [[0, 1], [1, 2], [2, 0]] as const) {
      await page.getByTestId(`pl-pair-l-${l}`).click();
      await page.getByTestId(`pl-pair-r-${r}`).click();
    }
    await page.getByTestId("pl-answer").click();
    await page.getByTestId("pl-next").click();
    await page.getByTestId("pl-next").click(); // the pause
    await page.getByTestId("pl-next").click(); // the tip
    for (const i of [2, 0, 1]) await page.getByTestId(`pl-tile-${i}`).click();
    await page.getByTestId("pl-answer").click();
    await page.getByTestId("pl-next").click();
    await choose(page, "gap_fill", 0);
    await page.getByTestId("pl-next").click();
    await page.getByTestId("pl-next").click(); // the pause
    await page.getByTestId("rp-choice-c-name").click();
    await page.getByTestId("pl-next").click();
    // the options as sent — the right one («привет») is second (M11-1); «спасибо» — wrong
    await expect(page.getByTestId("pl-opt-0")).toHaveText(/спасибо/);
    await chooseText(page, "single_choice", "спасибо");
    await page.getByTestId("pl-gap-input").fill("yoq");
    await page.getByTestId("pl-answer").click();
    await page.getByTestId("pl-finish").click();
    await expect(page.getByTestId("sm-check-score")).toHaveText("0 из 2");
    const choice = page.getByTestId("sm-check-c-uz-1");
    await expect(choice.locator("b.check-q")).toHaveAttribute("lang", "uz-Latn");
    await expect(choice.getByTestId("sm-check-yours")).toHaveAttribute("lang", "ru");
    await expect(choice.getByTestId("sm-check-right")).toHaveText("привет");
    const typed = page.getByTestId("sm-check-c-uz-2");
    await expect(typed.getByTestId("sm-check-yours")).toHaveText("yoq");
    await expect(typed.getByTestId("sm-check-right")).toHaveText("yoʻq");
    await expect(typed.getByTestId("sm-check-right")).toHaveAttribute("lang", "uz-Latn");
    await expect(typed.getByTestId("sm-check-type")).toHaveText("слово в пропуске");
    // Uzbek in the hand of the teacher: the body face (Caveat has no ʻ — F11-3)
    expect(await typed.getByTestId("sm-check-right").evaluate((el) => getComputedStyle(el).fontFamily)).not.toMatch(/Caveat/);
    await page.getByTestId("sm-check-rule").getByText("Правило урока").click();
    await expect(page.getByTestId("sm-check-rule")).toContainText("Mening ismim");
    // «Исправить ошибки» in Uzbek: the typed gap with the keys oʻ gʻ ʼ, any apostrophe is right
    await page.getByTestId("sm-fix").click();
    await chooseText(page, "single_choice", "привет");
    await page.getByTestId("pl-next").click();
    await expect(page.getByTestId("pl-uz-keys")).toBeVisible();
    await page.getByTestId("pl-gap-input").fill("yo'q");
    await page.getByTestId("pl-answer").click();
    await expect(page.getByTestId("pl-feedback")).toContainText("Верно!");
    await page.getByTestId("pl-next").click();
    await page.getByTestId("pl-finish").click();
    await expect(page.getByTestId("sm-task")).toHaveText("Исправлено 2 из 2");
    await expect(page.getByTestId("sm-check-c-uz-2").locator("b.check-q")).toHaveAttribute("lang", "uz-Latn");
  });
});

/* ================================================================ screenshots: 360 px, light / dark, RU / UZ */

test.describe("спринт 11 · «Проверка урока» — снимки 360 px", () => {
  for (const scheme of ["light", "dark"] as const) {
    for (const lang of ["ru", "uz"] as const) {
      test(`итоги с проверкой: ${scheme}, ${lang}`, async ({ page }) => {
        await page.setViewportSize({ width: 360, height: 780 });
        await page.emulateMedia({ colorScheme: scheme });
        await start(page, { evaluatedDaysAgo: 2 }, { locale: lang });
        await page.getByTestId("tab-lessons").click();
        await page.getByTestId("ls-history").getByRole("button").first().click();
        const block = page.getByTestId("sm-check");
        await expect(block).toBeVisible();
        await expect(page.getByTestId("sm-check-score")).toHaveText(lang === "ru" ? "1 из 2" : "2 tadan 1 tasi");
        if (lang === "uz") {
          // the interface is Uzbek: no Cyrillic outside the content (the content of ru-en has its UZ texts)
          const ui = await block.evaluate((el) => Array.from(el.querySelectorAll("h2, dt, summary, .pill, button")).map((x) => x.textContent ?? "").join(" | "));
          expect(ui).not.toMatch(CYRILLIC);
        }
        const summary = page.getByTestId("sm-check-rule").locator("summary");
        // «Правило урока» — 44 px to tap (F11-2), drawn as before (32 px of text line)
        expect((await summary.boundingBox())!.height).toBeGreaterThanOrEqual(44);
        await summary.click();
        // no horizontal scroll at 360 px; the action is a touch target ≥ 44 px
        const wide = await page.evaluate(() => Array.from(document.querySelectorAll<HTMLElement>(".scroll, .check-list")).filter((el) => el.scrollWidth > el.clientWidth + 1).length);
        expect(wide).toBe(0);
        const fix = await page.getByTestId("sm-fix").boundingBox();
        expect(fix!.height).toBeGreaterThanOrEqual(44);
        await block.scrollIntoViewIfNeeded();
        await page.evaluate(() => document.querySelector('[data-testid="sm-check"]')?.scrollIntoView({ block: "start" }));
        await settle(page);
        await page.screenshot({ path: `${SHOTS}/check_${lang}_${scheme}.png` });
        // T11-1: the summary of «Исправить ошибки» after the pass — «Исправлено 1 из 1» (not a copy of the shot above)
        await page.getByTestId("sm-fix").click();
        await page.getByTestId("pl-gap-input").fill("like");
        await page.getByTestId("pl-answer").click();
        await expect(page.getByTestId("pl-feedback")).toBeVisible();
        await page.getByTestId("pl-next").click();
        await page.getByTestId("pl-finish").click();
        await expect(page.getByTestId("sm-check")).toHaveAttribute("data-mode", "fix");
        await expect(page.getByTestId("sm-task")).toHaveText(lang === "ru" ? "Исправлено 1 из 1" : "1 tadan 1 tasi tuzatildi");
        await expect(page.getByTestId("sm-check-score")).toHaveText(lang === "ru" ? "1 из 1" : "1 tadan 1 tasi");
        await settle(page);
        await page.screenshot({ path: `${SHOTS}/check_fix_${lang}_${scheme}.png` });
      });
    }
  }
});
