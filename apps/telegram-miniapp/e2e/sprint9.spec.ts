import { expect, test, type Page } from "@playwright/test";
import * as F from "./fixtures/data";
import { MICRO_LESSON, type LessonsScenario } from "./fixtures/lessons";
import type { MockBff, Scenario } from "./fixtures/mock-bff";
import { installSpeech } from "./fixtures/speech";
import { CYRILLIC, open, settle, SHOTS } from "./helpers";

/**
 * Sprint 9 on the mock BFF — short lessons and word sets: the short lesson from the start to the summary (the words, the
 * pairs, «Послушай и выбери», the pause between the parts, the tip with «Объясни проще», the dialogue with the replies
 * first, «Как вам урок?»), «Позже» at the end of a part, «Слишком сложно» (the easy mode, the level lower, a simpler
 * lesson), «Все уроки» with the statuses and «Мой уровень · Изменить», «Проверить уровень» (the result, the mistakes, the
 * next attempt), a word set → «Учить 5» → «Повторение» in the learn mode → the dictionary, a child profile, «Что нового»
 * s9 → the routes all_lessons / word_sets, UZ and the widths 320–430 px.
 */
const ALL_SEEN = [F.WELCOME.id, F.UPDATE_1.id, F.UPDATE_2.id];

async function start(page: Page, lessons: LessonsScenario = {}, sc: Scenario = {}): Promise<MockBff> {
  await installSpeech(page);
  return open(page, { onboarded: true, seen: ALL_SEEN, content: { diag: "completed" }, lessons, ...sc });
}

async function shotOf(page: Page, testId: string, name: string) {
  await page.getByTestId(testId).first().scrollIntoViewIfNeeded();
  await settle(page);
  await page.screenshot({ path: `${SHOTS}/${name}.png` });
}

/** A tab of the bar (the bar shows on the roots of the tabs: back from a pushed screen first). */
async function toTab(page: Page, tab: "lessons" | "review") {
  const bar = page.getByTestId(`tab-${tab}`);
  const back = page.getByTestId("bar-back").first();
  for (let i = 0; i < 5; i++) {
    await expect(bar.or(back)).toBeVisible();
    if (await bar.isVisible()) break;
    await back.click();
    await settle(page);
  }
  await bar.click();
}

/** «Уроки» → «Все уроки». */
async function toAllLessons(page: Page) {
  await toTab(page, "lessons");
  await page.getByTestId("ls-view").getByRole("button", { name: /Все уроки|Barcha darslar/ }).click();
  await expect(page.getByTestId("all-lessons")).toBeVisible();
}

/** «Все уроки» → «Числа 0–20» → «Начать урок» → the introduction of the words. */
async function startMicro(page: Page) {
  await toAllLessons(page);
  await page.getByTestId(`al-lesson-${MICRO_LESSON}`).click();
  await expect(page.getByTestId("lesson-card")).toBeVisible();
  await page.getByTestId("lc-start").click();
  await expect(page.getByTestId("pl-word-intro")).toBeVisible();
}

async function choose(page: Page, type: string, opt: number) {
  await expect(page.getByTestId(`pl-item-${type}`)).toBeVisible();
  await page.getByTestId(`pl-opt-${opt}`).click();
  await page.getByTestId("pl-answer").click();
}

/** The part «Слова» with the right answers → its pause. */
async function partWords(page: Page) {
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
  await expect(page.getByTestId("pl-feedback")).toContainText("Верно");
  await page.getByTestId("pl-next").click();
  await expect(page.getByTestId("pl-part-title")).toBeVisible();
}

const overflow = (page: Page) =>
  page.evaluate(() => {
    const els = [document.scrollingElement!, ...Array.from(document.querySelectorAll<HTMLElement>(".scroll, .sheet, .foot"))];
    return els.filter((el) => el.scrollWidth > el.clientWidth + 1).map((el) => el.className || el.tagName);
  });

test.describe("короткий урок", () => {
  test("от начала до итогов: слова, пары, «послушай и выбери», пауза части, подсказка, сборка, диалог, проверка, «Как вам урок?»", async ({ page }) => {
    const bff = await start(page);
    await toAllLessons(page);
    await page.getByTestId(`al-lesson-${MICRO_LESSON}`).click();
    // the card: three parts with their minutes instead of five stages
    await expect(page.getByTestId("lc-part-words")).toContainText("Слова");
    await expect(page.getByTestId("lc-part-phrases")).toContainText("Фразы");
    await expect(page.getByTestId("lc-part-dialogue")).toContainText("Диалог и проверка");
    await page.getByTestId("lc-start").click();

    // ---- «Слова»: the introduction ----
    await expect(page.getByTestId("pl-word-intro")).toBeVisible();
    await expect(page.getByTestId("pl-stage")).toHaveText("Слова");
    await expect(page.getByTestId("pl-word-kw-1")).toContainText("один");
    await shotOf(page, "pl-word-intro", "s9_01_word_intro");
    await page.getByTestId("pl-next").click();
    // the meaning: the correctness at once
    await choose(page, "meaning_choice", 0);
    await expect(page.getByTestId("pl-feedback")).toContainText("Пока неверно");
    await expect(page.getByTestId("pl-right-answer")).toContainText("один");
    await page.getByTestId("pl-next").click();
    // «Послушай и выбери»: the word plays by itself (the server speech), once
    await expect(page.getByTestId("pl-item-listen_choice")).toBeVisible();
    await expect.poll(() => bff.calls("POST", "/v1/speech").filter((c) => (c.body as { text?: string }).text === "two").length).toBe(1);
    await choose(page, "listen_choice", 0);
    await page.getByTestId("pl-next").click();
    // two mistakes in a row — the easy mode: 3 options and the translation-hint at once
    await expect(page.getByTestId("pl-item-en_choice")).toBeVisible();
    await expect(page.getByTestId("pl-auto-hint")).toContainText("Слово начинается на «t»");
    await expect(page.locator("[data-testid^=pl-opt-]")).toHaveCount(3);
    await expect(page.getByTestId("pl-easy")).toBeVisible();
    await shotOf(page, "pl-auto-hint", "s9_02_easy_mode");
    await page.getByRole("button", { name: "three" }).click();
    await page.getByTestId("pl-answer").click();
    await expect(page.getByTestId("pl-feedback")).toContainText("Верно");
    await page.getByTestId("pl-next").click();
    // «Соедините пары»: tap-tap
    await expect(page.getByTestId("pl-pairs")).toBeVisible();
    for (const [l, r] of [[0, 1], [1, 2], [2, 0]] as const) {
      await page.getByTestId(`pl-pair-l-${l}`).click();
      await page.getByTestId(`pl-pair-r-${r}`).click();
    }
    await shotOf(page, "pl-pairs", "s9_03_pairs");
    await page.getByTestId("pl-answer").click();
    await expect(page.getByTestId("pl-feedback")).toContainText("Верно");
    expect(bff.last("POST", /\/steps\/s\d+$/)?.body).toEqual({ pairs: [[0, 1], [1, 2], [2, 0]] });
    await page.getByTestId("pl-next").click();

    // ---- the pause of the part ----
    await expect(page.getByTestId("pl-part-title")).toHaveText("Часть 1 из 3 готова");
    await expect(page.getByTestId("pl-part-score")).toHaveText("Верно 2 из 4");
    await shotOf(page, "pl-part-title", "s9_04_part_done");
    await page.getByTestId("pl-next").click();

    // ---- «Фразы»: the tip with «Объясни проще», the assembly, the gap ----
    await expect(page.getByTestId("pl-tip-text")).toContainText("Число ставим перед словом");
    await page.getByTestId("pl-simpler").click();
    await expect(page.getByTestId("pl-simpler-card")).toContainText("three books");
    await page.getByTestId("pl-next").click();
    await expect(page.getByTestId("pl-item-assemble")).toBeVisible();
    for (const i of [1, 2, 0]) await page.getByTestId(`pl-tile-${i}`).click();
    await page.getByTestId("pl-answer").click();
    await expect(page.getByTestId("pl-feedback")).toContainText("Верно");
    await page.getByTestId("pl-next").click();
    await choose(page, "gap_fill", 1);
    await page.getByTestId("pl-next").click();
    await expect(page.getByTestId("pl-part-title")).toHaveText("Часть 2 из 3 готова");
    await page.getByTestId("pl-next").click();

    // ---- «Диалог и проверка»: the replies first ----
    await expect(page.getByTestId("rp-choices")).toBeVisible();
    await expect(page.getByTestId("rp-input")).toHaveCount(0);
    await expect(page.getByTestId("rp-own-words")).toHaveText("Ответить своими словами");
    await shotOf(page, "rp-choices", "s9_05_dialogue_choices_first");
    await page.getByTestId("rp-choice-c-two").click();
    await expect(page.getByTestId("pl-outcome")).toBeVisible();
    await page.getByTestId("pl-next").click();
    await expect(page.getByTestId("pl-graded")).toBeVisible();
    await page.getByTestId("pl-opt-0").click();
    await page.getByTestId("pl-answer").click();
    await page.getByTestId("pl-finish").click();

    // ---- the summary: «Как вам урок?» ----
    await expect(page.getByTestId("summary")).toBeVisible();
    await expect(page.getByTestId("rate-lesson")).toContainText("Как вам урок?");
    await page.getByTestId("rate-ok").click();
    await expect(page.getByTestId("rate-thanks")).toHaveText("Спасибо! Учтём это.");
    expect(bff.calls("POST", /\/difficulty$/).map((c) => c.body)).toEqual([{ rating: "ok" }]);
    await shotOf(page, "rate-lesson", "s9_06_rate");
  });

  test("«Позже» между частями: пауза, тост с номером части; при возвращении — следующая часть", async ({ page }) => {
    const bff = await start(page);
    await startMicro(page);
    await partWords(page);
    await page.getByTestId("pl-later").click();
    await expect(page.getByTestId("toast")).toHaveText("Урок на паузе — продолжите с части 2");
    await expect(page.getByTestId("lesson-card")).toBeVisible();
    expect(bff.calls("POST", /\/pause$/)).toHaveLength(1);
    await page.getByTestId("lc-continue").click();
    await expect(page.getByTestId("pl-tip")).toBeVisible();
    await expect(page.getByTestId("pl-stage")).toHaveText("Фразы");
  });

  test("«Слишком сложно»: причина → лёгкий режим, уровень ниже, урок попроще; «Мой план» перестроен", async ({ page }) => {
    const bff = await start(page);
    await page.getByTestId("start-lesson").click();
    await page.getByTestId("lc-start").click();
    await expect(page.getByTestId("pl-header")).toBeVisible();
    await page.getByTestId("pl-menu").click();
    await page.getByTestId("pl-too-hard").click();
    await expect(page.getByTestId("th-sheet")).toBeVisible();
    await page.getByTestId("th-reasons").getByRole("button", { name: "Грамматика" }).click();
    await shotOf(page, "th-sheet", "s9_07_too_hard");
    await page.getByTestId("th-go").click();
    await expect(page.getByTestId("th-result-text")).toHaveText("Ваш уровень теперь A0. План перестроен — уроки попроще идут первыми.");
    await expect(page.getByTestId("th-suggested")).toContainText("Буквы и звуки");
    expect(bff.calls("POST", /\/too-hard$/).map((c) => c.body)).toEqual([{ reason: "grammar" }]);
    await shotOf(page, "th-suggested", "s9_08_too_hard_done");
    // stay: the lesson goes on in the easy mode
    await page.getByTestId("th-stay").click();
    await expect(page.getByTestId("pl-easy")).toBeVisible();
    // the plan starts with the simpler lessons
    await page.getByTestId("pl-menu").click();
    await page.getByTestId("pl-exit").click();
    await toTab(page, "lessons");
    await page.getByTestId("ls-view").getByRole("button", { name: "Мой план" }).click();
    await expect(page.getByTestId("ls-next")).toContainText("Буквы и звуки");
  });
});

test.describe("«Все уроки» и уровень", () => {
  test("уровни → модули → уроки со статусами и минутами частей; «Изменить» уровень с подтверждением", async ({ page }) => {
    const bff = await start(page, { workingBand: "A1" });
    await toAllLessons(page);
    await expect(page.getByTestId("al-level-band")).toHaveText("Мой уровень: A1");
    await expect(page.getByTestId(`al-lesson-${MICRO_LESSON}`)).toHaveAttribute("data-status", "covered");
    await expect(page.getByTestId("al-lesson-l-a1-03-cafe")).toContainText("следующий");
    await expect(page.getByTestId("al-lesson-l-a1-04-shop")).toContainText("в плане");
    await expect(page.getByTestId("al-lesson-l-a1-04-shop")).toContainText("15 мин");
    await expect(page.getByTestId("al-lesson-l-a2-01-travel")).toContainText("новый");
    await shotOf(page, "all-lessons", "s9_09_all_lessons");
    await page.getByTestId("al-change").click();
    await page.getByTestId("al-pick-A2").click();
    await expect(page.getByTestId("al-pick-confirm")).toHaveText("План начнётся с уроков A2. Сохранить?");
    await shotOf(page, "al-pick", "s9_10_level_pick");
    await page.getByTestId("al-pick-save").click();
    await expect(page.getByTestId("toast")).toContainText("Уровень A2 сохранён");
    await expect(page.getByTestId("al-level-band")).toHaveText("Мой уровень: A2");
    await expect(page.getByTestId("al-lesson-l-a2-01-travel")).toHaveAttribute("data-status", "next");
    expect(bff.calls("PUT", "/v1/plan/level").map((c) => c.body)).toEqual([{ band: "A2" }]);
    await page.getByTestId("ls-view").getByRole("button", { name: "Мой план" }).click();
    await expect(page.getByTestId("ls-next")).toContainText("В аэропорту");
  });

  test("«Проверить уровень»: без подсказок → результат с ошибками; повтор — в тот же день нельзя", async ({ page }) => {
    const bff = await start(page, { checkedToday: ["A2"] });
    await toAllLessons(page);
    await expect(page.getByTestId("al-check-wait-A2")).toContainText("Проверить снова можно");
    await page.getByTestId("al-check-A1").click();
    await expect(page.getByTestId("lv-intro")).toBeVisible();
    await page.getByTestId("lv-go").click();
    for (const pick of [0, 0, 0, 1, 1]) {
      await expect(page.getByTestId("pl-graded")).toBeVisible();
      await expect(page.getByTestId("pl-hint-btn")).toHaveCount(0);
      const before = bff.calls("POST", /\/steps\/s\d+$/).length;
      await page.getByTestId(`pl-opt-${pick}`).click();
      await page.getByTestId("pl-answer").click();
      await expect.poll(() => bff.calls("POST", /\/steps\/s\d+$/).length).toBe(before + 1);
    }
    await page.getByTestId("pl-finish").click();
    await expect(page.getByTestId("level-result")).toBeVisible();
    await expect(page.getByTestId("lv-res-title")).toHaveText("Пока не засчитан");
    await expect(page.getByTestId("lv-res-score")).toHaveText("Верно 3 из 5");
    await expect(page.getByTestId("lv-mistake-lc-A1-2")).toContainText("книга");
    await expect(page.getByTestId("lv-res-note")).toContainText("Следующая попытка");
    await shotOf(page, "level-result", "s9_11_level_result");
    await page.getByTestId("lv-res-done").click();
    await expect(page.getByTestId("all-lessons")).toBeVisible();
    await expect(page.getByTestId("al-check-wait-A1")).toContainText("Проверить снова можно");
    // the check is not a lesson of the history
    await page.getByTestId("ls-view").getByRole("button", { name: "Мой план" }).click();
    await expect(page.getByTestId("ls-next")).toBeVisible();
    await expect(page.getByTestId("lessons-tab")).not.toContainText("Проверка уровня");
  });
});

test.describe("наборы слов", () => {
  test("набор → «Учить 5» → «Повторение» в режиме учёбы → слова в словаре; «Знаю это»", async ({ page }) => {
    test.setTimeout(90_000); // 15 заданий сессии учёбы и скриншоты: под нагрузкой CI дольше 45 с
    const bff = await start(page);
    await toTab(page, "review");
    await expect(page.getByTestId("word-sets")).toContainText("Наборы слов");
    await expect(page.getByTestId("ws-ws-verbs-a0")).toContainText("знаю 0 из");
    await shotOf(page, "word-sets", "s9_12_word_sets");
    await page.getByTestId("ws-cat").getByRole("button", { name: "Темы" }).click();
    await expect(page.getByTestId("ws-ws-topic-food-a0")).toBeVisible();
    await page.getByTestId("ws-cat").getByRole("button", { name: "Части речи" }).click();
    await page.getByTestId("ws-ws-verbs-a0").click();
    await expect(page.getByTestId("word-set")).toBeVisible();
    const words = page.locator("[data-testid^=ws-word-]");
    const first = (await words.first().getAttribute("data-testid"))!.replace("ws-word-", "");
    await expect(page.getByTestId(`ws-word-${first}`)).toHaveAttribute("data-status", "new");
    await page.getByTestId(`ws-known-${first}`).click();
    await expect(page.getByTestId(`ws-word-${first}`)).toHaveAttribute("data-status", "known");
    await shotOf(page, "word-set", "s9_13_word_set");
    await page.getByTestId("ws-learn-5").click();
    await expect(page.getByTestId("rv-title")).toHaveText("Новые слова");
    expect(bff.calls("POST", "/v1/memory/word-sets/ws-verbs-a0/learn").map((c) => c.body)).toEqual([{ batch: 5 }]);
    // the task on the screen: its type and «задание N из M» read at once (one evaluate — no auto-wait inside a poll);
    // the summary — «summary»
    const taskNow = () =>
      page.evaluate(() => {
        if (document.querySelector("[data-testid=rv-summary]")) return "summary";
        const task = document.querySelector("[data-testid^=rv-task-]");
        const n = document.querySelector("[data-testid=rv-progress-text]");
        return task ? `${task.getAttribute("data-testid")}|${n?.textContent ?? ""}` : null;
      });
    for (let i = 0; i < 20; i++) {
      if (await page.getByTestId("rv-summary").isVisible()) break;
      const intro = page.getByTestId("rv-task-intro");
      const choice = page.locator("[data-testid=rv-task-meaning_choice], [data-testid=rv-task-listen_choice]");
      await expect(intro.or(choice).or(page.getByTestId("rv-summary"))).toBeVisible({ timeout: 15_000 });
      const before = await taskNow();
      if (before === "summary") break;
      if (await intro.isVisible()) await page.getByTestId("rv-got").click();
      else if (await choice.isVisible()) {
        await page.getByTestId("rv-opt-0").click();
        await page.getByTestId("rv-answer").click();
        await page.getByTestId("rv-next").click();
      }
      // T10-2: wait for the next task itself (its type and number), not the label of the progress bar, and longer than the
      // 7 s of expect under the load of CI — otherwise the next turn of the loop finds the old task with a busy button
      await expect.poll(async () => { const now = await taskNow(); return now !== null && now !== before; }, { timeout: 15_000 }).toBe(true);
    }
    await expect(page.getByTestId("rv-summary")).toBeVisible();
    // the dictionary: the learned words are cards now
    await toTab(page, "review");
    await expect(page.getByTestId("ws-progress-ws-verbs-a0")).toContainText("знаю 1 из");
    await expect(page.getByTestId("dict-list")).toContainText("eat");
    await page.getByTestId("ws-ws-verbs-a0").click();
    // «Знаю это» — known; the five learned — in the dictionary (learning / to review); the rest — new
    await expect(page.locator("[data-testid^=ws-word-][data-status=known]")).toHaveCount(1);
    await expect(page.locator("[data-testid^=ws-word-]:not([data-status=new]):not([data-status=known])")).toHaveCount(5);
  });
});

test.describe("детский профиль", () => {
  test("ребёнок: уроки A0, детские наборы без «Учить 10», в диалоге только готовые ответы", async ({ page }) => {
    await start(page, {}, { child: true });
    await toAllLessons(page);
    await expect(page.getByTestId("al-level-A0")).toBeVisible();
    await expect(page.getByTestId("al-level-A1")).toHaveCount(0);
    await page.getByTestId(`al-lesson-${MICRO_LESSON}`).click();
    await page.getByTestId("lc-start").click();
    await expect(page.getByTestId("pl-word-intro")).toBeVisible();
    await partWords(page);
    await expect(page.getByTestId("pl-part-title")).toHaveText("Часть 1 из 3 готова — молодец!");
    await page.getByTestId("pl-menu").click();
    await page.getByTestId("pl-too-hard").click();
    await expect(page.getByTestId("th-sheet")).toContainText("Сделаем урок проще: будет подсказка и меньше вариантов.");
    await page.getByTestId("th-cancel").click();
    await page.getByTestId("pl-next").click();
    await page.getByTestId("pl-next").click(); // the tip
    for (const i of [1, 2, 0]) await page.getByTestId(`pl-tile-${i}`).click();
    await page.getByTestId("pl-answer").click();
    await page.getByTestId("pl-next").click();
    await choose(page, "gap_fill", 1);
    await page.getByTestId("pl-next").click();
    await page.getByTestId("pl-next").click();
    await expect(page.getByTestId("rp-choices")).toBeVisible();
    await expect(page.getByTestId("rp-own-words")).toHaveCount(0);
    await expect(page.getByTestId("rp-input")).toHaveCount(0);
    await page.getByTestId("pl-menu").click();
    await page.getByTestId("pl-exit").click();
    // the children's sets
    await toTab(page, "review");
    await expect(page.getByTestId("ws-ws-verbs-a0")).toBeVisible();
    await expect(page.getByTestId("ws-ws-adj-a1")).toHaveCount(0);
    await page.getByTestId("ws-ws-verbs-a0").click();
    await expect(page.getByTestId("ws-learn-5")).toBeVisible();
    await expect(page.getByTestId("ws-learn-10")).toHaveCount(0);
    await shotOf(page, "word-set", "s9_14_kid_word_set");
  });
});

test.describe("«Что нового» s9 и UZ", () => {
  const S9: F.NoteSeed = {
    id: "11111111-aaaa-4bbb-8ccc-000000000091",
    slug: "2026.12-s9",
    audience: "existing",
    age: ["teens", "adults"],
    illustration: "s9-words",
    published_at: "2026-12-08T06:00:00Z",
    title: { ru: "Короткие уроки и наборы слов", uz: "Qisqa darslar va soʻzlar toʻplamlari" },
    items: [
      { title: { ru: "Все уроки", uz: "Barcha darslar" }, text: { ru: "Откройте любой урок курса и выберите свой уровень.", uz: "Kursning istalgan darsini oching va darajangizni tanlang." }, link: "all_lessons", icon: "book" },
      { title: { ru: "Наборы слов", uz: "Soʻzlar toʻplamlari" }, text: { ru: "Учите слова по 5 или 10 — по частям речи и темам.", uz: "Soʻzlarni 5 yoki 10 tadan oʻrganing — soʻz turkumlari va mavzular boʻyicha." }, link: "word_sets", icon: "book" },
    ],
  };

  test("заметка s9: иллюстрация 16:9; «Подробнее» → «Все уроки»", async ({ page }) => {
    await start(page, {}, { notes: [F.WELCOME, F.UPDATE_1, F.UPDATE_2, S9] });
    const sheet = page.getByTestId("whats-new-updates");
    await expect(sheet).toBeVisible();
    const img = sheet.getByRole("img", { name: "Короткие уроки и наборы слов" });
    await expect(img).toHaveAttribute("src", "/whatsnew/s9-words.webp");
    await expect.poll(() => img.evaluate((el: HTMLImageElement) => el.complete && el.naturalWidth)).toBe(1200);
    await shotOf(page, "whats-new-updates", "s9_15_whatsnew");
    await sheet.getByTestId("wn-more").first().click();
    await expect(page.getByTestId("all-lessons")).toBeVisible();
  });

  test("UZ: «Barcha darslar», «Soʻzlar toʻplamlari», «Juda qiyin» — латиница", async ({ page }) => {
    await start(page, {}, { locale: "uz" });
    await toAllLessons(page);
    await expect(page.getByTestId("al-level-band")).toContainText("darajam");
    let text = (await page.locator(".app").innerText()).replaceAll("Азиз", "");
    expect(text.match(/.{0,24}[Ѐ-ӿ]+.{0,24}/g)).toBeNull();
    await toTab(page, "review");
    await expect(page.getByTestId("word-sets")).toContainText("Soʻzlar toʻplamlari");
    await page.getByTestId("ws-ws-verbs-a0").click();
    await expect(page.getByTestId("ws-learn-5")).toBeVisible();
    text = (await page.locator(".app").innerText()).replaceAll("Азиз", "");
    expect(CYRILLIC.test(text)).toBe(false);
    await toTab(page, "lessons");
    await page.getByTestId("ls-view").getByRole("button", { name: "Barcha darslar" }).click();
    await page.getByTestId(`al-lesson-${MICRO_LESSON}`).click();
    await page.getByTestId("lc-start").click();
    await page.getByTestId("pl-menu").click();
    await expect(page.getByTestId("pl-too-hard")).toContainText("Juda qiyin");
    await shotOf(page, "pl-menu-sheet", "s9_16_menu_uz");
  });
});

const WIDTHS = [
  { name: "320x640", width: 320, height: 640 },
  { name: "375x812", width: 375, height: 812 },
  { name: "430x932", width: 430, height: 932 },
] as const;

for (const vp of WIDTHS) {
  test(`пары, пауза части, «Все уроки» и набор слов без горизонтальной прокрутки, кнопки в окне @ ${vp.name}`, async ({ page }) => {
    await page.setViewportSize(vp);
    await start(page);
    await startMicro(page);
    await page.getByTestId("pl-next").click();
    for (const [type, opt] of [["meaning_choice", 1], ["listen_choice", 1], ["en_choice", 2]] as const) {
      await choose(page, type, opt);
      await page.getByTestId("pl-next").click();
    }
    await expect(page.getByTestId("pl-pairs")).toBeVisible();
    expect(await overflow(page)).toEqual([]);
    for (const id of ["pl-pair-l-2", "pl-pair-r-2", "pl-answer"]) {
      const box = (await page.getByTestId(id).boundingBox())!;
      expect(box.x).toBeGreaterThanOrEqual(0);
      expect(box.x + box.width).toBeLessThanOrEqual(vp.width + 0.5);
      expect(box.height).toBeGreaterThanOrEqual(44);
    }
    if (vp.width === 320) await shotOf(page, "pl-pairs", "s9_17_pairs_320");
    for (const [l, r] of [[0, 1], [1, 2], [2, 0]] as const) {
      await page.getByTestId(`pl-pair-l-${l}`).click();
      await page.getByTestId(`pl-pair-r-${r}`).click();
    }
    await page.getByTestId("pl-answer").click();
    await page.getByTestId("pl-next").click();
    await expect(page.getByTestId("pl-part-title")).toBeVisible();
    expect(await overflow(page)).toEqual([]);
    for (const id of ["pl-later", "pl-next"]) {
      const box = (await page.getByTestId(id).boundingBox())!;
      expect(box.y + box.height).toBeLessThanOrEqual(vp.height + 0.5);
    }
    await page.getByTestId("pl-later").click();
    await toTab(page, "lessons");
    await expect(page.getByTestId("all-lessons")).toBeVisible();
    expect(await overflow(page)).toEqual([]);
    await toTab(page, "review");
    await page.getByTestId("ws-ws-verbs-a0").click();
    await expect(page.getByTestId("ws-learn-5")).toBeVisible();
    expect(await overflow(page)).toEqual([]);
    const learn = (await page.getByTestId("ws-learn-10").boundingBox())!;
    expect(learn.x + learn.width).toBeLessThanOrEqual(vp.width + 0.5);
    expect(learn.y + learn.height).toBeLessThanOrEqual(vp.height + 0.5);
  });
}

/* ================================================================ the fixes of the review (sprint 9, F9-1…F9-10) */

const FIX_SHOTS = process.env.S9_FIX_SHOTS ?? "/tmp/s9-fix-shots";
const SCHEMES = ["light", "dark"] as const;

async function fixShot(page: Page, name: string) {
  await settle(page);
  await page.screenshot({ path: `${FIX_SHOTS}/${name}.png` });
}

/** After a wrong answer: the chosen option ✗ «неверно», the right one ✓ «верно» (in view), the verdict above «Дальше». */
async function expectWrongMarked(page: Page, chosen: number, right: RegExp) {
  await expect(page.getByTestId("pl-feedback")).toContainText("Пока неверно");
  await expect(page.getByTestId("pl-feedback")).toBeInViewport({ ratio: 1 });
  await expect(page.getByTestId("pl-next")).toBeInViewport({ ratio: 1 });
  const mine = page.getByTestId(`pl-opt-${chosen}`);
  await expect(mine).toHaveAttribute("data-verdict", "wrong");
  await expect(mine).toContainText("неверно");
  await expect(mine).not.toHaveClass(/\bon\b/);
  const good = page.locator('[data-testid^=pl-opt-][data-verdict="right"]');
  await expect(good).toHaveCount(1);
  await expect(good).toContainText(right);
  await expect(good).toContainText("верно");
  await expect(good).toBeInViewport();
  // the verdict is pinned: it sits right above «Дальше», inside the window
  const fb = (await page.getByTestId("pl-feedback").boundingBox())!;
  const next = (await page.getByTestId("pl-next").boundingBox())!;
  expect(fb.y + fb.height).toBeLessThanOrEqual(next.y + 0.5);
}

test.describe("исправления ревью s9", () => {
  for (const scheme of SCHEMES) {
    test(`F9-1 @ 360×560 ${scheme}: неверный ответ — ✗ у выбранного, ✓ у верного, разбор над «Дальше» без прокрутки (выбор, «Послушай и выбери», лёгкий режим); F9-8 пары`, async ({ page }) => {
      await page.setViewportSize({ width: 360, height: 560 });
      await page.emulateMedia({ colorScheme: scheme });
      await start(page);
      await startMicro(page);
      await expect(page.getByTestId("pl-word-intro")).not.toContainText("Нажмите на слово");
      await expect(page.getByTestId("pl-speak-kw-1")).toHaveAccessibleName(/^Послушать: /);
      await page.getByTestId("pl-next").click();
      // the meaning: «два» instead of «один»
      await choose(page, "meaning_choice", 0);
      await expectWrongMarked(page, 0, /один/);
      await expect(page.getByTestId("pl-right-answer")).toContainText("Правильно: один");
      await fixShot(page, `${scheme}_f91_meaning_wrong_560`);
      await page.getByTestId("pl-next").click();
      // «Послушай и выбери»: the reviewer's case — the verdict was entirely below the window
      await choose(page, "listen_choice", 0);
      await expectWrongMarked(page, 0, /two/);
      await fixShot(page, `${scheme}_f91_listen_wrong_560`);
      await page.getByTestId("pl-next").click();
      // the easy mode: one block (what is easier + its hint), no pill, no «с переводом» (F9-9)
      await expect(page.getByTestId("pl-item-en_choice")).toBeVisible();
      await expect(page.getByTestId("pl-easy")).toHaveCount(1);
      await expect(page.getByTestId("pl-easy").getByTestId("pl-auto-hint")).toBeVisible();
      await expect(page.locator(".app")).not.toContainText("лёгкий режим");
      await expect(page.locator(".app")).not.toContainText("с переводом");
      await fixShot(page, `${scheme}_f99_easy_block_560`);
      await page.getByRole("button", { name: /^ten/ }).click();
      await page.getByTestId("pl-answer").click();
      await expect(page.getByTestId("pl-feedback")).toBeInViewport({ ratio: 1 });
      await expect(page.locator('[data-testid^=pl-opt-][data-verdict="right"]')).toContainText("three");
      await fixShot(page, `${scheme}_f91_easy_wrong_560`);
      await page.getByTestId("pl-next").click();
      // F9-8: the translations are not dim and answer a tap before a word is picked
      await expect(page.getByTestId("pl-pairs")).toBeVisible();
      const r0 = page.getByTestId("pl-pair-r-0");
      await expect(r0).toBeEnabled();
      expect(await r0.evaluate((el) => getComputedStyle(el).opacity)).toBe("1");
      await fixShot(page, `${scheme}_f98_pairs_initial_560`);
      await r0.click();
      await expect(r0).toHaveAttribute("aria-pressed", "true");
      await page.getByTestId("pl-pair-l-2").click();
      await expect(page.getByTestId("pl-pair-l-2").locator(".pair-n")).toHaveText("1");
    });
  }

  for (const scheme of SCHEMES) {
    test(`F9-2 ${scheme}: незаконченная «Проверка уровня» на карточке «Продолжить» — словами и «Продолжить проверку»`, async ({ page }) => {
      await page.setViewportSize({ width: 360, height: 640 });
      await page.emulateMedia({ colorScheme: scheme });
      await start(page);
      await toAllLessons(page);
      await page.getByTestId("al-check-A1").click();
      await page.getByTestId("lv-go").click();
      await expect(page.getByTestId("pl-graded")).toBeVisible();
      await page.getByTestId("pl-menu").click();
      await page.getByTestId("pl-exit").click();
      await toTab(page, "lessons");
      const card = page.getByTestId("active-card");
      await expect(card).toContainText("Занятие не закончено · Проверка уровня");
      await expect(card).not.toContainText("ls.kind");
      await expect(page.getByTestId("active-continue")).toHaveText("Продолжить проверку");
      await fixShot(page, `${scheme}_f92_active_level_check`);
      await page.getByTestId("active-continue").click();
      await expect(page.getByTestId("pl-graded")).toBeVisible();
      await expect(page.getByTestId("pl-stage")).toHaveText("Проверить уровень A1");
    });
  }

  for (const scheme of SCHEMES) {
    test(`F9-3 / F9-6 ${scheme}: «Слишком сложно» → «Открыть этот урок» → «Начать урок» — сразу урок попроще, трудный закрыт`, async ({ page }) => {
      await page.setViewportSize({ width: 360, height: 640 });
      await page.emulateMedia({ colorScheme: scheme });
      const bff = await start(page);
      await page.getByTestId("start-lesson").click();
      await page.getByTestId("lc-start").click();
      await expect(page.getByTestId("pl-header")).toBeVisible();
      await page.getByTestId("pl-menu").click();
      await page.getByTestId("pl-too-hard").click();
      await page.getByTestId("th-go").click();
      await expect(page.getByTestId("th-suggested")).toContainText("Буквы и звуки");
      // F9-6: the minutes by the parts — the same as in «Все уроки» (the mock: 15, not the card's 20)
      await expect(page.getByTestId("th-suggested-meta")).toHaveText("Урок попроще · A0 · 15 мин");
      await fixShot(page, `${scheme}_f96_too_hard_suggested`);
      await page.getByTestId("th-open").click();
      await expect(page.getByTestId("lesson-card")).toBeVisible();
      await expect(page.getByTestId("lc-replaces")).toHaveText("Прошлый урок закроем — его можно пройти позже в «Все уроки».");
      await fixShot(page, `${scheme}_f93_simpler_card`);
      await page.getByTestId("lc-start").click();
      await expect(page.getByTestId("pl-header").getByRole("heading", { level: 1 })).toHaveText("Буквы и звуки");
      await expect(page.getByTestId("active-session-sheet")).toHaveCount(0);
      expect(bff.calls("POST", /\/sessions\/[^/]+\/cancel$/)).toHaveLength(1);
      // back: the hard lesson is not waiting any more — the card «Продолжить» leads to the simpler one
      await page.getByTestId("pl-menu").click();
      await page.getByTestId("pl-exit").click();
      await toTab(page, "lessons");
      await expect(page.getByTestId("active-card")).toContainText("Буквы и звуки");
    });
  }

  test("F9-5: «Что нового» → «Все уроки» → «Мой план» → урок → назад — остаётся «Мой план»", async ({ page }) => {
    const note: F.NoteSeed = {
      id: "11111111-aaaa-4bbb-8ccc-000000000092",
      slug: "2026.12-s9-fix",
      audience: "existing",
      age: ["teens", "adults"],
      illustration: "s9-words",
      published_at: "2026-12-08T06:00:00Z",
      title: { ru: "Короткие уроки и наборы слов", uz: "Qisqa darslar va soʻzlar toʻplamlari" },
      items: [{ title: { ru: "Все уроки", uz: "Barcha darslar" }, text: { ru: "Откройте любой урок курса.", uz: "Kursning istalgan darsini oching." }, link: "all_lessons", icon: "book" }],
    };
    await start(page, { workingBand: "A1" }, { notes: [F.WELCOME, F.UPDATE_1, F.UPDATE_2, note] });
    await page.getByTestId("whats-new-updates").getByTestId("wn-more").first().click();
    await expect(page.getByTestId("all-lessons")).toBeVisible();
    await page.getByTestId("ls-view").getByRole("button", { name: "Мой план" }).click();
    await page.getByTestId("ls-next-open").click();
    await expect(page.getByTestId("lesson-card")).toBeVisible();
    await page.getByTestId("bar-back").first().click();
    await expect(page.getByTestId("ls-next")).toBeVisible();
    await expect(page.getByTestId("all-lessons")).toHaveCount(0);
  });

  for (const scheme of SCHEMES) {
    test(`F9-4 ${scheme}: итоги урока на первом уровне — «Сложно» без «Снизить уровень», вместо него «Наборы слов»`, async ({ page }) => {
      await page.setViewportSize({ width: 360, height: 640 });
      await page.emulateMedia({ colorScheme: scheme });
      const bff = await start(page, { workingBand: "A0" });
      await startMicro(page);
      await partWords(page);
      await page.getByTestId("pl-next").click();
      await page.getByTestId("pl-next").click(); // the tip
      for (const i of [1, 2, 0]) await page.getByTestId(`pl-tile-${i}`).click();
      await page.getByTestId("pl-answer").click();
      await page.getByTestId("pl-next").click();
      await choose(page, "gap_fill", 1);
      await page.getByTestId("pl-next").click();
      await page.getByTestId("pl-next").click();
      await page.getByTestId("rp-choice-c-two").click();
      await page.getByTestId("pl-next").click();
      await page.getByTestId("pl-opt-0").click();
      await page.getByTestId("pl-answer").click();
      await page.getByTestId("pl-finish").click();
      await expect(page.getByTestId("summary")).toBeVisible();
      await page.getByTestId("rate-hard").click();
      await expect(page.getByTestId("rate-first")).toContainText("Уровень уже самый первый. Пройдите урок ещё раз или поучите слова в «Наборах слов».");
      await expect(page.getByTestId("rate-offer")).toHaveCount(0);
      await expect(page.getByTestId("rate-lesson")).not.toContainText("Продолжим урок");
      await page.getByTestId("rate-lesson").scrollIntoViewIfNeeded();
      await fixShot(page, `${scheme}_f94_rate_first_level`);
      expect(bff.calls("POST", /\/too-hard$/)).toHaveLength(0);
      await page.getByTestId("rate-to-sets").click();
      await expect(page.getByTestId("word-sets")).toBeVisible();
    });
  }

  for (const scheme of SCHEMES) {
    test(`F9-7 / F9-10 ${scheme}: набор слов — список в полях, без ✓ у «знаю 0 из», подписи с названием слова`, async ({ page }) => {
      await page.setViewportSize({ width: 360, height: 640 });
      await page.emulateMedia({ colorScheme: scheme });
      await start(page);
      await toTab(page, "review");
      await page.getByTestId("ws-ws-verbs-a0").click();
      await expect(page.getByTestId("ws-learn-5")).toBeVisible();
      const list = (await page.getByTestId("ws-words").boundingBox())!;
      expect(list.x).toBeGreaterThanOrEqual(12);
      expect(list.x + list.width).toBeLessThanOrEqual(360 - 12);
      await expect(page.getByTestId("ws-counts").locator(".pill", { hasText: "знаю 0 из" }).locator("svg")).toHaveCount(0);
      const first = (await page.locator("[data-testid^=ws-word-]").first().getAttribute("data-testid"))!.replace("ws-word-", "");
      await expect(page.getByTestId(`ws-speak-${first}`)).toHaveAccessibleName(/^Послушать: \w/);
      await expect(page.getByTestId(`ws-known-${first}`)).toHaveAccessibleName(/^Знаю это: \w/);
      await fixShot(page, `${scheme}_f910_word_set`);
      // «Мой уровень» — a radio group
      await toAllLessons(page);
      await page.getByTestId("al-change").click();
      await expect(page.getByRole("radiogroup", { name: "Мой уровень" }).getByRole("radio")).not.toHaveCount(0);
    });
  }
});
