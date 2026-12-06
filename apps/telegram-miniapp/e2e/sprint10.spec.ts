import { expect, test, type Locator, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import * as F from "./fixtures/data";
import { MICRO_LESSON, ZH_LESSON } from "./fixtures/lessons";
import type { MockBff, Scenario } from "./fixtures/mock-bff";
import { EN_VOICES, installSpeech } from "./fixtures/speech";
import { CYRILLIC, expectNoVerticalScroll, open, settle } from "./helpers";

/**
 * Sprint 10 on the mock BFF — Chinese next to English (bff.ts «Спринт 10 · поток F», INTERNAL_API §8): the step
 * «Какой язык учим?» of the onboarding, «Мои языки» and «язык ▾» of «Уроки» (an unfinished lesson of the other language —
 * «Есть начатое занятие»), a short lesson of Chinese to the summary (characters with pinyin, tones by ear, pinyin,
 * characters, pairs, assembly without spaces, the dialogue), «Как пишется» (Hanzi Writer), the word sets of HSK and the
 * learn session, the sections that are English only; English does not change. Screenshots: 360 px light / dark, UZ
 * 320 px → /tmp/s10-shots (S10_SHOTS).
 */
const ALL_SEEN = [F.WELCOME.id, F.UPDATE_1.id, F.UPDATE_2.id];
const SHOTS = process.env.S10_SHOTS ?? "/tmp/s10-shots";
mkdirSync(SHOTS, { recursive: true });
const VOICES = [...EN_VOICES, { lang: "zh-CN", name: "Fake Chinese" }];

async function start(page: Page, sc: Scenario = {}): Promise<MockBff> {
  await installSpeech(page, VOICES);
  return open(page, { onboarded: true, seen: ALL_SEEN, content: { diag: "completed" }, ...sc });
}

/** A tab of the bar (back from pushed screens first). */
async function toTab(page: Page, tab: "lessons" | "review" | "profile" | "home") {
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

async function toAllLessons(page: Page) {
  await toTab(page, "lessons");
  await page.getByTestId("ls-view").getByRole("button").nth(1).click();
  await expect(page.getByTestId("all-lessons")).toBeVisible();
}

async function startLesson(page: Page, id: string) {
  await toAllLessons(page);
  await page.getByTestId(`al-lesson-${id}`).click();
  await expect(page.getByTestId("lesson-card")).toBeVisible();
  await page.getByTestId("lc-start").click();
  await expect(page.getByTestId("pl-word-intro")).toBeVisible();
}

async function choose(page: Page, type: string, opt: number) {
  await expect(page.getByTestId(`pl-item-${type}`)).toBeVisible();
  await page.getByTestId(`pl-opt-${opt}`).click();
  await page.getByTestId("pl-answer").click();
}

/** The pinyin line is above the characters, both inside the box, nothing clipped. */
async function expectPinyinAbove(tl: Locator) {
  const py = (await tl.locator('[lang="zh-Latn-pinyin"]').first().boundingBox())!;
  const hz = (await tl.locator('[lang="zh-Hans"]').first().boundingBox())!;
  expect(py.y + py.height).toBeLessThanOrEqual(hz.y + 1);
  const clipped = await tl.evaluate((el) => [...el.querySelectorAll<HTMLElement>(".py, .hz")].filter((x) => x.scrollWidth > x.clientWidth + 1 || x.scrollHeight > x.clientHeight + 2).length);
  expect(clipped).toBe(0);
}

/** The speech of Chinese asks with characters only (tts: Latin, pinyin or Cyrillic → 422 TEXT_INVALID). */
function expectZhSpeechHanziOnly(bff: MockBff) {
  const zh = bff.calls("POST", "/v1/speech").map((c) => c.body as { text: string; variant: string }).filter((b) => b.variant.startsWith("zh"));
  expect(zh.length).toBeGreaterThan(0);
  for (const b of zh) expect(b.text, b.text).toMatch(/^[^A-Za-z\u00c0-\u024f\u0400-\u04ff]+$/);
}

/** Elements wider than the window (horizontal overflow). */
async function overflow(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const w = document.documentElement.clientWidth;
    return [...document.querySelectorAll<HTMLElement>(".app *")]
      .filter((el) => {
        const r = el.getBoundingClientRect();
        if (!(r.width > 0 && r.right > w + 1) || getComputedStyle(el).position === "fixed") return false;
        // inside a strip that scrolls or clips sideways (chips) — by design
        for (let p = el.parentElement; p && !p.classList.contains("app"); p = p.parentElement) {
          if (["auto", "scroll", "hidden"].includes(getComputedStyle(p).overflowX) && p.getBoundingClientRect().right <= w + 1) return false;
        }
        return true;
      })
      .slice(0, 5)
      .map((el) => `${el.tagName.toLowerCase()}.${el.className}`);
  });
}

/** The part «Слова» of the Chinese lesson with the right answers → its pause. */
async function zhWords(page: Page, shot?: (name: string) => Promise<void>) {
  await page.getByTestId("pl-next").click();
  // tone by ear: the syllable plays by itself (the zh voice), the options — pinyin with tone marks
  await expect(page.getByTestId("pl-item-tone_choice")).toBeVisible();
  await expect(page.getByTestId("pl-opt-2")).toHaveText("mǎ");
  await shot?.("03_tone_choice");
  await choose(page, "tone_choice", 0);
  await expect(page.getByTestId("pl-feedback")).toContainText(/Верно|Toʻgʻri/);
  await page.getByTestId("pl-next").click();
  // the reading of the characters
  await expect(page.getByTestId("pl-item-pinyin_choice")).toBeVisible();
  await shot?.("04_pinyin_choice");
  await choose(page, "pinyin_choice", 1);
  await page.getByTestId("pl-next").click();
  // the characters by the pinyin: a wrong one → the right characters in the verdict
  await expect(page.getByTestId("pl-item-hanzi_choice")).toBeVisible();
  await choose(page, "hanzi_choice", 0);
  await expect(page.getByTestId("pl-feedback")).toBeInViewport({ ratio: 1 });
  await expect(page.getByTestId("pl-right-answer").locator('[lang="zh-Hans"]')).toHaveText("再见");
  await shot?.("05_hanzi_choice_wrong");
  await page.getByTestId("pl-next").click();
  await expect(page.getByTestId("pl-item-meaning_choice")).toBeVisible();
  await expectPinyinAbove(page.getByTestId("pl-prompt-text"));
  await shot?.("06_meaning_choice");
  await choose(page, "meaning_choice", 1);
  await page.getByTestId("pl-next").click();
  await expect(page.getByTestId("pl-item-listen_choice")).toBeVisible();
  await shot?.("07_listen_choice");
  await choose(page, "listen_choice", 1);
  await page.getByTestId("pl-next").click();
  await expect(page.getByTestId("pl-pairs")).toBeVisible();
  await expectPinyinAbove(page.getByTestId("pl-pair-l-0"));
  await shot?.("08_pairs");
  for (const [l, r] of [[0, 1], [1, 2], [2, 0]] as const) {
    await page.getByTestId(`pl-pair-l-${l}`).click();
    await page.getByTestId(`pl-pair-r-${r}`).click();
  }
  await page.getByTestId("pl-answer").click();
  await expect(page.getByTestId("pl-feedback")).toBeVisible();
  await page.getByTestId("pl-next").click();
  await expect(page.getByTestId("pl-part-title")).toBeVisible();
}

/** «Фразы»: the tip, assembly, the gap → the pause; the dialogue → the check → the summary. */
async function zhRest(page: Page, shot?: (name: string) => Promise<void>) {
  await page.getByTestId("pl-next").click();
  await expect(page.getByTestId("pl-tip")).toBeVisible();
  // the characters inside the Russian / Uzbek tip — lang="zh-Hans" (F10-4: not the Japanese fallback of the page)
  await expect(page.getByTestId("pl-tip-text").locator('[lang="zh-Hans"]')).toHaveText(["你叫什么名字？", "我叫…"]);
  await shot?.("09_tip");
  await page.getByTestId("pl-next").click();
  await expect(page.getByTestId("pl-item-assemble")).toBeVisible();
  for (const i of [1, 3, 0, 2]) await page.getByTestId(`pl-tile-${i}`).click();
  await shot?.("10_assemble");
  await page.getByTestId("pl-answer").click();
  await expect(page.getByTestId("pl-feedback")).toBeVisible();
  await page.getByTestId("pl-next").click();
  await expect(page.getByTestId("pl-item-gap_fill")).toBeVisible();
  await shot?.("11_gap_fill");
  await choose(page, "gap_fill", 0);
  await page.getByTestId("pl-next").click();
  await expect(page.getByTestId("pl-part-title")).toBeVisible();
  await page.getByTestId("pl-next").click();
  await expect(page.getByTestId("pl-roleplay")).toBeVisible();
  await expect(page.getByTestId("rp-ch").first().locator('.en [lang="zh-Hans"]')).toHaveText("你好！你叫什么名字？");
  await expect(page.getByTestId("rp-ch").first().locator(".nm")).toHaveAttribute("lang", "zh-Hans");
  await shot?.("12_roleplay");
  await page.getByTestId("rp-choice-c-name").click();
  await expect(page.getByTestId("pl-outcome")).toBeVisible();
  await page.getByTestId("pl-next").click();
  // the right option is not the first one (review M11-1): by its text
  await expect(page.getByTestId("pl-item-single_choice")).toBeVisible();
  await page.getByTestId(/^pl-opt-\d+$/).filter({ hasText: "спасибо" }).click();
  await page.getByTestId("pl-answer").click();
  await page.getByTestId("pl-finish").click();
  await expect(page.getByTestId("summary")).toBeVisible();
  await expect(page.getByTestId("rate-lesson")).toBeVisible();
  await shot?.("13_summary");
}

/* ================================================================ behaviour */

test.describe("спринт 10 · китайский", () => {
  test("онбординг: «Какой язык учим?» после согласий → китайский; план ru-zh, «Уроки» — китайский, уровни HSK", async ({ page }) => {
    const bff = await open(page, { zh: true, seen: ALL_SEEN });
    const next = page.getByTestId("ob-next");
    await page.getByTestId("ob-step-lang").waitFor();
    // the first screen promises no English: the language is chosen later (F10-2, choice_after_age)
    await expect(page.getByTestId("ob-welcome-title")).toHaveText("Говорите на новом языке с ИИ-коучем");
    await expect(page.getByTestId("ob-welcome-note")).toHaveText("Язык курса выберете на следующих шагах. Язык интерфейса его не меняет.");
    await next.click();
    await page.getByTestId("who-self").click();
    await page.getByRole("button", { name: "18 лет и старше" }).click();
    await next.click();
    for (const c of ["terms", "privacy", "learning"]) await page.getByTestId(`consent-${c}`).check();
    await next.click();
    // the new step: both languages, English chosen; every step without scrolling (AT-04)
    await expect(page.getByTestId("ob-step-pair")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Какой язык учим?" })).toBeVisible();
    await expect(page.getByTestId("ob-pair-ru-en")).toHaveAttribute("aria-checked", "true");
    await expect(page.getByTestId("ob-pair-ru-zh")).toContainText("Китайский");
    await expect(page.getByTestId("ob-pair-ru-zh")).toContainText("HSK 3");
    await expectNoVerticalScroll(page);
    await page.getByTestId("ob-pair-ru-zh").click();
    await next.click();
    await expect.poll(() => bff.last("PATCH", "/v1/plan")?.body).toEqual({ course_pair: "ru-zh" });
    // the goal speaks of Chinese
    await expect(page.getByTestId("ob-step-goal")).toBeVisible();
    await expect(page.getByTestId("ob-step-goal")).toContainText(/китайск/i);
    await expect(page.getByTestId("ob-step-goal")).not.toContainText(/английск/i);
    await page.getByRole("button", { name: "Работа" }).click();
    await next.click();
    await page.getByTestId("level-some").click();
    await next.click();
    await page.getByTestId("ob-step-when").waitFor();
    await next.click();
    await page.getByTestId("ob-step-minutes").waitFor();
    await next.click();
    await page.getByTestId("ob-open-home").click();
    await toTab(page, "lessons");
    await expect(page.getByTestId("lang-head")).toContainText("Китайский");
    await page.getByTestId("ls-view").getByRole("button").nth(1).click();
    await expect(page.getByTestId("all-lessons")).toContainText("HSK 1");
    await expect(page.getByTestId(`al-lesson-${ZH_LESSON}`)).toBeVisible();
  });

  test("онбординг ребёнка и без китайского — шага «Какой язык учим?» нет", async ({ page }) => {
    await open(page);
    const next = page.getByTestId("ob-next");
    await page.getByTestId("ob-step-lang").waitFor();
    // one language — the first screen as before
    await expect(page.getByTestId("ob-welcome-title")).toHaveText("Говорите по-английски с ИИ-коучем");
    await expect(page.getByTestId("ob-welcome-note")).toHaveText("Курс — русский → английский. Язык интерфейса его не меняет.");
    await next.click();
    await page.getByTestId("who-self").click();
    await page.getByRole("button", { name: "18 лет и старше" }).click();
    await next.click();
    for (const c of ["terms", "privacy", "learning"]) await page.getByTestId(`consent-${c}`).check();
    await next.click();
    await expect(page.getByTestId("ob-step-goal")).toBeVisible();
    await expect(page.getByTestId("ob-step-goal")).toContainText(/английск/i);
    await expect(page.getByTestId("ob-step-pair")).toHaveCount(0);
  });

  test("онбординг: языки не загрузились — шаг «Какой язык учим?» не пропадает: «Повторить» → выбор китайского", async ({ page }) => {
    const bff = await open(page, { zh: true, seen: ALL_SEEN });
    const next = page.getByTestId("ob-next");
    await page.getByTestId("ob-step-lang").waitFor();
    await next.click();
    bff.languagesDown = true;
    await page.getByTestId("who-self").click();
    await page.getByRole("button", { name: "18 лет и старше" }).click();
    await next.click();
    for (const c of ["terms", "privacy", "learning"]) await page.getByTestId(`consent-${c}`).check();
    await next.click();
    // not the goal with English silently: the step, what happened, «Повторить» / «Продолжить с английским»
    await expect(page.getByTestId("ob-step-pair")).toBeVisible();
    await expect(page.getByTestId("ob-pair-failed")).toContainText("Не удалось загрузить список языков");
    await expect(page.getByTestId("ob-pair-skip")).toHaveText("Продолжить с английским");
    await expectNoVerticalScroll(page);
    await settle(page);
    await page.screenshot({ path: `${SHOTS}/light390_01b_onboarding_pair_failed.png` });
    bff.languagesDown = false;
    await page.getByTestId("ob-pair-retry").click();
    await expect(page.getByTestId("ob-pair-ru-zh")).toBeVisible();
    await page.getByTestId("ob-pair-ru-zh").click();
    await next.click();
    await expect.poll(() => bff.last("PATCH", "/v1/plan")?.body).toEqual({ course_pair: "ru-zh" });
    await expect(page.getByTestId("ob-step-goal")).toContainText(/китайск/i);
  });

  test("онбординг: языки не загрузились — «Продолжить с английским» → цель английского", async ({ page }) => {
    const bff = await open(page, { zh: true, seen: ALL_SEEN });
    const next = page.getByTestId("ob-next");
    await page.getByTestId("ob-step-lang").waitFor();
    await next.click();
    bff.languagesDown = true;
    await page.getByTestId("who-self").click();
    await page.getByRole("button", { name: "18 лет и старше" }).click();
    await next.click();
    for (const c of ["terms", "privacy", "learning"]) await page.getByTestId(`consent-${c}`).check();
    await next.click();
    await expect(page.getByTestId("ob-pair-failed")).toBeVisible();
    await page.getByTestId("ob-pair-skip").click();
    await expect(page.getByTestId("ob-step-goal")).toContainText(/английск/i);
    expect(bff.calls("PATCH", "/v1/plan").map((c) => c.body)).not.toContainEqual(expect.objectContaining({ course_pair: expect.anything() }));
  });

  test("«Практика → Сценарии» на китайском: уровень «HSK 1», уровни курса без B2, имена и реплики zh-Hans, пиньинь без «»", async ({ page }) => {
    await start(page, { zhActive: true });
    await page.getByTestId("home-practice").click();
    const card = page.getByTestId("sc-zh-sc-a1-01-name");
    await expect(card).toContainText("HSK 1 · сложность 1 из 5");
    await expect(card.locator('[lang="zh-Hans"]')).toHaveText("王方");
    // the level filter — the bands of the course of the pair (zh-core: no B2); English scenarios are not in the list
    await expect(page.getByTestId("flt-sc-level").getByRole("button")).toHaveText(["Все", "Пиньинь и тоны", "HSK 1", "HSK 2", "HSK 3"]);
    await expect(page.getByTestId("sc-sc-travel-hotel")).toHaveCount(0);
    await card.click();
    const sc = page.getByTestId("scenario");
    await expect(sc).toContainText("HSK 1 · сложность 1 из 5");
    await expect(sc).not.toContainText("A1");
    await expect(sc.locator('b[lang="zh-Hans"]')).toHaveText("王方");
    await expect(page.getByTestId("sc-opening").locator(".cap")).toHaveAttribute("lang", "zh-Hans");
    await expect(sc.locator('[lang="en"]')).toHaveCount(0);
    await expect(page.getByTestId("sc-line").locator('[lang="zh-Hans"]')).toHaveText("你好！我叫王方。你叫什么名字？");
    await expect(page.getByTestId("sc-line-py")).toHaveText("nǐ hǎo! wǒ jiào Wáng Fāng. nǐ jiào shénme míngzi?");
    await expectPinyinAbove(page.getByTestId("sc-line"));
    await expect(page.getByTestId("sc-reply-0-py")).toHaveText("wǒ jiào Lǐ Míng.");
    await expectPinyinAbove(page.getByTestId("sc-reply-0"));
    // no «» parting from the block «pinyin above the characters»
    expect(await page.locator(".sc-ex-zh").first().evaluate((el) => el.parentElement!.textContent)).not.toMatch(/[«»]/);
    expect(await overflow(page)).toEqual([]);
  });

  test("«Мои языки» → «Учить» китайский → «Уроки» китайского; «язык ▾» → обратно английский", async ({ page }) => {
    const bff = await start(page, { zh: true });
    await toTab(page, "profile");
    await page.getByTestId("row-course-pair").click();
    await expect(page.getByTestId("my-languages")).toBeVisible();
    await expect(page.getByTestId("pair-ru-en")).toHaveAttribute("data-active", "1");
    await expect(page.getByTestId("pair-ru-zh-only")).toBeVisible();
    await expect(page.getByTestId("pinyin-switch")).toBeVisible();
    await page.getByTestId("pair-ru-zh-learn").click();
    await expect(page.getByText("Теперь учим: Китайский")).toBeVisible();
    await expect(page.getByTestId("pair-ru-zh")).toHaveAttribute("data-active", "1");
    expect(bff.last("PUT", "/v1/languages/active")?.body).toEqual({ pair_id: "ru-zh" });
    await toTab(page, "lessons");
    await expect(page.getByTestId("lang-head")).toContainText("Китайский");
    await page.getByTestId("ls-view").getByRole("button").nth(1).click();
    await expect(page.getByTestId(`al-lesson-${ZH_LESSON}`)).toBeVisible();
    // back to English from the head of «Уроки»
    await page.getByTestId("lang-head").click();
    await expect(page.getByTestId("lang-sheet")).toBeVisible();
    await page.getByTestId("pair-ru-en-learn").click();
    await expect(page.getByTestId("lang-sheet")).toHaveCount(0);
    await expect(page.getByTestId("lang-head")).toContainText("Английский");
    await expect(page.getByTestId(`al-lesson-${MICRO_LESSON}`)).toBeVisible();
    expect(bff.calls("PUT", "/v1/languages/active")).toHaveLength(2);
  });

  test("незаконченный урок английского: «Есть начатое занятие» → «Продолжить занятие» / «Отменить и сменить язык»", async ({ page }) => {
    const bff = await start(page, { zh: true });
    await startLesson(page, MICRO_LESSON);
    await page.getByTestId("pl-menu").click();
    await page.getByTestId("pl-exit").click();
    await toTab(page, "lessons");
    await page.getByTestId("lang-head").click();
    await page.getByTestId("pair-ru-zh-learn").click();
    await expect(page.getByTestId("lang-busy")).toBeVisible();
    await expect(page.getByTestId("lang-busy-text")).toContainText("ещё не закончено");
    // «Продолжить занятие» — the lesson opens, the language stays
    await page.getByTestId("lang-busy-open").click();
    await expect(page.getByTestId("pl-word-intro")).toBeVisible();
    await page.getByTestId("pl-menu").click();
    await page.getByTestId("pl-exit").click();
    await toTab(page, "lessons");
    await expect(page.getByTestId("lang-head")).toContainText("Английский");
    // «Отменить и сменить язык»
    await page.getByTestId("lang-head").click();
    await page.getByTestId("pair-ru-zh-learn").click();
    await page.getByTestId("lang-busy-cancel").click();
    await expect(page.getByTestId("lang-busy")).toHaveCount(0);
    await expect(page.getByTestId("lang-head")).toContainText("Китайский");
    expect(bff.calls("POST", /\/v1\/sessions\/[^/]+\/cancel$/)).toHaveLength(1);
  });

  test("короткий урок китайского до итогов: иероглифы с пиньинем, тоны на слух (голос zh-CN), пары, сборка без пробелов, диалог", async ({ page }) => {
    test.setTimeout(90_000);
    const bff = await start(page, { zhActive: true });
    await startLesson(page, ZH_LESSON);
    const word = page.getByTestId("pl-word-text-zh-kw-1");
    await expect(word.locator('[lang="zh-Hans"]')).toHaveText("你好");
    await expectPinyinAbove(word);
    // «Показывать пиньинь»: off — no pinyin; kept on the device after a reload
    await page.getByTestId("pinyin-switch").click();
    await expect(page.getByTestId("pl-word-text-zh-kw-1-py")).toHaveCount(0);
    await page.reload();
    await expect(page.getByTestId("tab-home").or(page.getByTestId("pl-word-intro")).or(page.getByTestId("active-card")).first()).toBeVisible();
    expect(await page.evaluate(() => localStorage.getItem("tilhero:show_pinyin"))).toBe("0");
    await page.evaluate(() => localStorage.setItem("tilhero:show_pinyin", "1"));
    await page.reload();
    await startLessonAgain(page);
    await expect(page.getByTestId("pl-word-text-zh-kw-1-py")).toHaveText("nǐ hǎo");
    // the server speech of Chinese: characters, the zh-CN voice
    await page.getByTestId("pl-speak-zh-kw-2").click();
    await expect.poll(() => bff.calls("POST", "/v1/speech").map((c) => c.body)).toContainEqual(expect.objectContaining({ text: "谢谢", variant: "zh-CN" }));
    await zhWords(page);
    await expect.poll(() => bff.calls("POST", "/v1/speech").map((c) => (c.body as { text: string }).text)).toContain("妈");
    await zhRest(page);
    const steps = bff.calls("POST", /\/v1\/sessions\/[^/]+\/steps\/[^/]+$/).map((c) => c.body);
    expect(steps).toContainEqual({ answer: ["你", "叫", "什么", "名字"] });
    expectZhSpeechHanziOnly(bff);
  });

  test("«Как пишется»: порядок черт каждого иероглифа, «Ещё раз», «Понятно»", async ({ page }) => {
    await start(page, { zhActive: true });
    await startLesson(page, ZH_LESSON);
    // the name for a screen reader carries the word (F10-5): not «Как пишется» ×N in a list of words
    await expect(page.getByTestId("pl-strokes-zh-kw-3")).toHaveAccessibleName("Как пишется 再见");
    await page.getByTestId("pl-strokes-zh-kw-3").click();
    const sheet = page.getByTestId("strokes-sheet");
    await expect(sheet).toBeVisible();
    await expect(sheet).toContainText("Как пишется 再见");
    await expect(sheet.getByRole("heading").locator('[lang="zh-Hans"]')).toHaveText("再见");
    await expect(sheet.getByTestId("strokes-cell-0").locator("svg")).toHaveCount(1);
    await expect(sheet.getByTestId("strokes-cell-1").locator("svg")).toHaveCount(1);
    await expect(sheet.getByTestId("strokes-status")).toHaveAttribute("data-state", "done", { timeout: 20_000 });
    // the strokes are drawn (paths inside the SVG)
    expect(await sheet.getByTestId("strokes-cell-0").locator("path").count()).toBeGreaterThan(3);
    await sheet.getByTestId("strokes-replay").click();
    await expect(sheet.getByTestId("strokes-status")).toHaveAttribute("data-state", "playing");
    await sheet.getByTestId("strokes-close").click();
    await expect(sheet).toHaveCount(0);
  });

  test("наборы слов HSK: «Темы» → «Приветствия» (HSK 1) → «Учить 5» → знакомство, перевод, иероглифы, пиньинь", async ({ page }) => {
    const bff = await start(page, { zhActive: true });
    await toTab(page, "review");
    await expect(page.getByTestId("word-sets")).toBeVisible();
    await page.getByTestId("ws-cat").getByRole("button").nth(1).click();
    const card = page.getByTestId("ws-zh-ws-hsk1-greetings");
    await expect(card).toContainText("HSK 1");
    await card.click();
    await expect(page.getByTestId("word-set")).toBeVisible();
    const first = page.getByTestId("ws-words").locator("li").first();
    await expect(first.locator('[lang="zh-Hans"]').first()).toBeVisible();
    await expect(page.locator('[data-testid^="ws-strokes-"]').first()).toBeVisible();
    await page.getByTestId("ws-learn-5").click();
    await expect(page.getByTestId("rv-task-intro")).toBeVisible();
    await expect(page.getByTestId("rv-word").locator('[lang="zh-Hans"]')).toBeVisible();
    await expect(page.getByTestId("rv-strokes")).toBeVisible();
    await page.getByTestId("rv-got").click();
    await expect(page.getByTestId("rv-task-meaning_choice")).toBeVisible();
    await page.getByTestId("rv-opt-0").click();
    await page.getByTestId("rv-answer").click();
    await page.getByTestId("rv-next").click();
    await expect(page.getByTestId("rv-task-hanzi_choice")).toBeVisible();
    await expect(page.getByTestId("rv-opt-0").locator('[lang="zh-Hans"]')).toBeVisible();
    await page.getByTestId("rv-opt-0").click();
    await page.getByTestId("rv-answer").click();
    await page.getByTestId("rv-next").click();
    await expect(page.getByTestId("rv-task-pinyin_choice")).toBeVisible();
    await expect(page.getByTestId("rv-word")).toHaveAttribute("lang", "zh-Hans");
    await expect(page.getByTestId("rv-listen")).toHaveCount(0);
    await expect(page.getByTestId("rv-input")).toHaveCount(0);
    expect(bff.calls("POST", "/v1/memory/word-sets/zh-ws-hsk1-greetings/learn")).toHaveLength(1);
  });

  test("только английский: «Медиатека», «Чтение» — «Пока только для английского» при китайском", async ({ page }) => {
    await start(page, { zhActive: true });
    await page.getByTestId("home-practice").click();
    await page.getByTestId("pr-tabs").getByRole("button").nth(1).click();
    await expect(page.getByTestId("media-en-only")).toContainText("Пока только для английского");
    await page.getByTestId("pr-tabs").getByRole("button").nth(2).click();
    await expect(page.getByTestId("reading-en-only")).toBeVisible();
    // the way to English: «Мои языки»
    await page.getByTestId("reading-en-only-langs").click();
    await expect(page.getByTestId("my-languages")).toBeVisible();
    await expect(page.getByTestId("pair-ru-zh")).toHaveAttribute("data-active", "1");
  });

  test("дуэли при китайском: «Пока только для английского» вместо «Новая дуэль»", async ({ page }) => {
    await start(page, { zhActive: true, game: {}, purposes: ["terms", "privacy", "learning", "product_news", "social"], social: {} });
    await page.getByTestId("soc-duels").click();
    await expect(page.getByTestId("duel-en-only")).toContainText("Пока только для английского");
    await expect(page.getByTestId("duel-new")).toHaveCount(0);
  });

  test("английский не меняется: без китайского нет «язык ▾», урок английского — голос en-GB, без пиньиня", async ({ page }) => {
    const bff = await start(page);
    await toTab(page, "lessons");
    await expect(page.getByTestId("ls-view")).toBeVisible();
    await expect(page.getByTestId("lang-head")).toHaveCount(0);
    await startLesson(page, MICRO_LESSON);
    await expect(page.locator('[lang="zh-Hans"]')).toHaveCount(0);
    await expect(page.getByTestId("pinyin-switch")).toHaveCount(0);
    await expect(page.locator('[data-testid^="pl-strokes-"]')).toHaveCount(0);
    await page.getByTestId("pl-speak-kw-1").click();
    await expect.poll(() => bff.calls("POST", "/v1/speech").map((c) => c.body)).toContainEqual(expect.objectContaining({ text: "one", variant: "en-GB" }));
    expect(bff.calls("GET", "/v1/languages").length).toBeGreaterThan(0);
  });
});

/** After a reload in the middle of the lesson. With the marker of the open player (sessionStorage `tilhero.player`) the
 *  app reopens the lesson by itself (AT-42): the tabs first, then the skeleton of the screen with «Назад» while the chunk
 *  of the player loads, then the player — wait for the player itself: going through the tabs races with it («Назад» of
 *  the skeleton is pressed just as the player replaces it, T10-1). Without the marker — «Уроки» → «Продолжить». */
async function startLessonAgain(page: Page) {
  const intro = page.getByTestId("pl-word-intro");
  const marked = await page.evaluate(() => window.sessionStorage.getItem("tilhero.player"));
  if (marked) {
    await expect(intro).toBeVisible({ timeout: 15_000 });
    return;
  }
  await expect(intro.or(page.getByTestId("tab-lessons"))).toBeVisible();
  if (await intro.isVisible()) return;
  await toTab(page, "lessons");
  await page.getByTestId("active-continue").click();
  await expect(intro).toBeVisible();
}

/* ================================================================ screenshots: 360 light / dark, UZ 320 */

const SHOT_RUNS = [
  { name: "light360", width: 360, height: 740, scheme: "light" as const, locale: "ru" as const },
  { name: "dark360", width: 360, height: 740, scheme: "dark" as const, locale: "ru" as const },
  { name: "uz320", width: 320, height: 640, scheme: "light" as const, locale: "uz" as const },
];

test.describe("скриншоты s10", () => {
  for (const r of SHOT_RUNS) {
    test(`${r.name}: онбординг, языки, урок китайского, «Как пишется», наборы HSK, повторение`, async ({ page }) => {
      test.setTimeout(120_000);
      await page.setViewportSize({ width: r.width, height: r.height });
      await page.emulateMedia({ colorScheme: r.scheme });
      const shot = async (name: string) => {
        await settle(page);
        expect(await overflow(page), `${r.name} ${name}: horizontal overflow`).toEqual([]);
        await page.screenshot({ path: `${SHOTS}/${r.name}_${name}.png` });
      };
      const uz = r.locale === "uz";

      // the onboarding step (a new account)
      await installSpeech(page, VOICES);
      await open(page, { zh: true, locale: r.locale, seen: ALL_SEEN });
      const next = page.getByTestId("ob-next");
      await page.getByTestId("ob-step-lang").waitFor();
      await expect(page.getByTestId("ob-welcome-note")).toHaveText(uz ? "Kurs tilini keyingi qadamlarda tanlaysiz. Interfeys tili uni oʻzgartirmaydi." : "Язык курса выберете на следующих шагах. Язык интерфейса его не меняет.");
      await shot("00_welcome");
      await next.click();
      await page.getByTestId("who-self").click();
      await page.getByRole("button", { name: uz ? "18 yosh va undan katta" : "18 лет и старше" }).click();
      await next.click();
      for (const c of ["terms", "privacy", "learning"]) await page.getByTestId(`consent-${c}`).check();
      await next.click();
      await expect(page.getByTestId("ob-step-pair")).toBeVisible();
      await page.getByTestId("ob-pair-ru-zh").click();
      await shot("01_onboarding_pair");
      if (uz) expect(await page.getByTestId("ob-step-pair").innerText()).not.toMatch(CYRILLIC);

      // the learner of Chinese
      const bff = await start(page, { zhActive: true, locale: r.locale });
      await toTab(page, "lessons");
      await expect(page.getByTestId("lang-head")).toBeVisible();
      await shot("02_lessons_head");
      await page.getByTestId("lang-head").click();
      await expect(page.getByTestId("lang-sheet")).toBeVisible();
      await shot("02b_lang_sheet");
      await page.keyboard.press("Escape");
      await expect(page.getByTestId("lang-sheet")).toHaveCount(0);
      await page.getByTestId("ls-view").getByRole("button").nth(1).click();
      await expect(page.getByTestId("all-lessons")).toBeVisible();
      await shot("02c_all_lessons_hsk");
      await page.getByTestId(`al-lesson-${ZH_LESSON}`).click();
      await expect(page.getByTestId("lesson-card")).toBeVisible();
      await page.getByTestId("lc-start").click();
      await expect(page.getByTestId("pl-word-intro")).toBeVisible();
      await shot("02d_word_intro");
      await page.getByTestId("pl-strokes-zh-kw-1").click();
      await expect(page.getByTestId("strokes-status")).toHaveAttribute("data-state", "done", { timeout: 20_000 });
      await shot("02e_strokes");
      await page.getByTestId("strokes-close").click();
      await zhWords(page, shot);
      await zhRest(page, shot);
      if (uz) expect(await page.getByTestId("summary").innerText()).not.toMatch(CYRILLIC);

      // «Мои языки»
      await toTab(page, "profile");
      await page.getByTestId("row-course-pair").click();
      await expect(page.getByTestId("my-languages")).toBeVisible();
      await shot("14_my_languages");

      // the word sets of HSK and the learn session
      await toTab(page, "review");
      await page.getByTestId("ws-cat").getByRole("button").nth(1).click();
      await expect(page.getByTestId("ws-zh-ws-hsk1-greetings")).toBeVisible();
      await page.getByTestId("ws-zh-ws-hsk1-greetings").scrollIntoViewIfNeeded();
      await shot("15_word_sets");
      await page.getByTestId("ws-zh-ws-hsk1-greetings").click();
      await expect(page.getByTestId("word-set")).toBeVisible();
      await shot("16_word_set");
      await page.getByTestId("ws-learn-5").click();
      await expect(page.getByTestId("rv-task-intro")).toBeVisible();
      await shot("17_rv_intro");
      await page.getByTestId("rv-got").click();
      await page.getByTestId("rv-opt-0").click();
      await page.getByTestId("rv-answer").click();
      await page.getByTestId("rv-next").click();
      await expect(page.getByTestId("rv-task-hanzi_choice")).toBeVisible();
      await shot("18_rv_hanzi_choice");
      await page.getByTestId("rv-opt-1").click();
      await page.getByTestId("rv-answer").click();
      await expect(page.getByTestId("rv-feedback")).toBeVisible();
      await shot("18b_rv_hanzi_wrong");
      await page.getByTestId("rv-next").click();
      await expect(page.getByTestId("rv-task-pinyin_choice")).toBeVisible();
      await shot("19_rv_pinyin_choice");

      // English only
      await page.getByTestId("rv-menu").click();
      await page.getByTestId("rv-exit").click();
      await toTab(page, "home");
      await page.getByTestId("home-practice").click();
      await page.getByTestId("pr-tabs").getByRole("button").nth(1).click();
      await expect(page.getByTestId("media-en-only")).toBeVisible();
      await shot("20_media_en_only");
      // «Практика → Сценарии» of Chinese: HSK 1, pinyin of the first line and of the replies (the toast of the paused
      // review gone first — it would cover the screenshot)
      await expect(page.getByTestId("toast")).toHaveCount(0, { timeout: 10_000 });
      await page.getByTestId("pr-tabs").getByRole("button").nth(0).click();
      await expect(page.getByTestId("sc-zh-sc-a1-01-name")).toBeVisible();
      await shot("21_practice_scenarios");
      await page.getByTestId("sc-zh-sc-a1-01-name").click();
      await expect(page.getByTestId("sc-line-py")).toBeVisible();
      await shot("22_scenario_detail");
      // the replies: the scroll of the screen down to the list (the button «Разыграть» is pinned below)
      await page.getByTestId("scenario").evaluate((el) => el.scrollBy(0, el.querySelector("[data-testid=sc-reply-0]")!.getBoundingClientRect().top - el.getBoundingClientRect().top - 120));
      await shot("22b_scenario_replies");
      if (uz) expect(await page.getByTestId("scenario").innerText()).not.toMatch(CYRILLIC);
      expectZhSpeechHanziOnly(bff);
    });
  }
});
