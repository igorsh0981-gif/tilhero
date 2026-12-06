import { expect, test, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import * as F from "./fixtures/data";
import { UZ_LESSON } from "./fixtures/lessons";
import type { MockBff, Scenario } from "./fixtures/mock-bff";
import { EN_VOICES, installSpeech, spoken, type FakeVoice } from "./fixtures/speech";
import { open, settle } from "./helpers";

/**
 * Sprint 11 on the mock BFF — Uzbek, the third language (bff.ts «Спринт 11 · поток F», INTERNAL_API §8, §9): the
 * onboarding «Какой язык учим?» with three languages, «Мои языки» and «язык ▾», children never see Uzbek, a short lesson
 * of Uzbek to the summary (Latin words `uz-Latn`, the typed gap with the keys oʻ gʻ ʼ, any apostrophe and case), the
 * Latin hint for Cyrillic in the free answer of the roleplay, the content of ru-uz in Russian with the Uzbek interface
 * (К5), the voice of the pair (К7: no voice — no «на слух» and no buttons; the device voice; 503 of tts — silently
 * the device), «Учить 5» of a word set with the typed word. Screenshots: 360 px dark UZ, 320 px UZ → /tmp/s11-shots.
 */
const ALL_SEEN = [F.WELCOME.id, F.UPDATE_1.id, F.UPDATE_2.id];
const SHOTS = process.env.S11_SHOTS ?? "/tmp/s11-shots";
mkdirSync(SHOTS, { recursive: true });
const UZ_VOICE: FakeVoice = { lang: "uz-UZ", name: "Fake Uzbek" };
const CYR = /[Ѐ-ӿ]/;

async function start(page: Page, sc: Scenario = {}, voices: FakeVoice[] = EN_VOICES): Promise<MockBff> {
  await installSpeech(page, voices);
  return open(page, { onboarded: true, seen: ALL_SEEN, content: { diag: "completed" }, ...sc });
}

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

async function startUzLesson(page: Page, onCard?: () => Promise<void>) {
  await toTab(page, "lessons");
  await page.getByTestId("ls-view").getByRole("button").nth(1).click();
  await expect(page.getByTestId("all-lessons")).toBeVisible();
  await page.getByTestId(`al-lesson-${UZ_LESSON}`).click();
  await expect(page.getByTestId("lesson-card")).toBeVisible();
  await onCard?.();
  await page.getByTestId("lc-start").click();
  await expect(page.getByTestId("pl-word-intro")).toBeVisible();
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

/** «Слова»: meaning (no «на слух» without the voice) → the word → pairs → the pause. */
async function uzWords(page: Page, o: { listen?: boolean; shot?: (n: string) => Promise<void> } = {}) {
  await page.getByTestId("pl-next").click();
  await choose(page, "meaning_choice", 1);
  await expect(page.getByTestId("pl-feedback")).toBeVisible();
  await page.getByTestId("pl-next").click();
  if (o.listen) {
    await choose(page, "listen_choice", 1);
    await page.getByTestId("pl-next").click();
  }
  await expect(page.getByTestId("pl-item-en_choice")).toBeVisible();
  await expect(page.getByTestId("pl-opt-1")).toHaveText(/yoʻq/);
  await o.shot?.("04_en_choice");
  await choose(page, "en_choice", 1);
  await page.getByTestId("pl-next").click();
  await expect(page.getByTestId("pl-pairs")).toBeVisible();
  for (const [l, r] of [[0, 1], [1, 2], [2, 0]] as const) {
    await page.getByTestId(`pl-pair-l-${l}`).click();
    await page.getByTestId(`pl-pair-r-${r}`).click();
  }
  await page.getByTestId("pl-answer").click();
  await page.getByTestId("pl-next").click();
  await expect(page.getByTestId("pl-part-title")).toBeVisible();
}

/** «Фразы»: the tip, assembly with spaces, the gap → the pause; the dialogue (the free answer) → the check. */
async function uzPhrasesAndDialogue(page: Page, shot?: (n: string) => Promise<void>) {
  await page.getByTestId("pl-next").click();
  await expect(page.getByTestId("pl-tip")).toBeVisible();
  await page.getByTestId("pl-next").click();
  await expect(page.getByTestId("pl-item-assemble")).toBeVisible();
  for (const i of [2, 0, 1]) await page.getByTestId(`pl-tile-${i}`).click();
  await page.getByTestId("pl-answer").click();
  await expect(page.getByTestId("pl-feedback")).toBeVisible();
  await page.getByTestId("pl-next").click();
  await choose(page, "gap_fill", 0);
  await page.getByTestId("pl-next").click();
  await expect(page.getByTestId("pl-part-title")).toBeVisible();
  await page.getByTestId("pl-next").click();
  await expect(page.getByTestId("pl-roleplay")).toBeVisible();
  await expect(page.getByTestId("rp-ch").first().locator(".en [lang='uz-Latn']")).toHaveText("Assalomu alaykum! Ismingiz nima?");
  await expect(page.getByTestId("rp-ch").first().locator(".nm")).toHaveAttribute("lang", "uz-Latn");
  // the own answer: Cyrillic → «Пишите латиницей», the send button off (К8); Latin — sent
  await page.getByTestId("rp-own-words").click();
  const input = page.getByTestId("rp-input");
  await expect(input).toHaveAttribute("lang", "uz-Latn");
  await expect(input).toHaveAttribute("autocapitalize", "off");
  await input.fill("Меня зовут Малика");
  await expect(page.getByTestId("rp-latin")).toBeVisible();
  await expect(page.getByTestId("rp-send")).toBeDisabled();
  await expect(input).toHaveAttribute("aria-invalid", "true");
  await shot?.("08_roleplay_latin_hint");
  await input.fill("Mening ismim Malika");
  await expect(page.getByTestId("rp-latin")).toHaveCount(0);
  await page.getByTestId("rp-send").click();
  await expect(page.getByTestId("pl-outcome")).toBeVisible();
  await page.getByTestId("pl-next").click();
}

/** The check: a choice, then the typed gap — Cyrillic → the hint; the keys oʻ gʻ ʼ insert the canon at the caret. */
async function uzCheck(page: Page, typed: (input: ReturnType<Page["getByTestId"]>) => Promise<void>, shot?: (n: string) => Promise<void>) {
  // the options as the server sent them — the right one («привет») second (M11-1)
  await expect(page.getByTestId("pl-opt-1")).toHaveText(/привет/);
  await chooseText(page, "single_choice", "привет");
  await expect(page.getByTestId("pl-item-gap_fill")).toBeVisible();
  const input = page.getByTestId("pl-gap-input");
  await expect(input).toHaveAttribute("lang", "uz-Latn");
  await expect(page.getByTestId("pl-uz-keys")).toBeVisible();
  await input.fill("йўқ");
  await expect(page.getByTestId("uz-latin")).toBeVisible();
  await expect(page.getByTestId("pl-answer")).toBeDisabled();
  await input.fill("");
  await typed(input);
  await shot?.("09_gap_typed_keys");
  await page.getByTestId("pl-answer").click();
  await page.getByTestId("pl-finish").click();
  await expect(page.getByTestId("summary")).toBeVisible();
}

const stepBodies = (bff: MockBff) => bff.calls("POST", /\/v1\/sessions\/[^/]+\/steps\/[^/]+$/).map((c) => c.body as Record<string, unknown>);

/* ================================================================ behaviour */

test.describe("спринт 11 · узбекский", () => {
  test("онбординг 14+: «Какой язык учим?» — три языка → «Узбекский»; цель — узбекский, без «Oʻzbekcha (скоро)»; «Уроки» — Alifbo", async ({ page }) => {
    const bff = await open(page, { zh: true, uz: true, seen: ALL_SEEN });
    const next = page.getByTestId("ob-next");
    await page.getByTestId("ob-step-lang").waitFor();
    await next.click();
    await page.getByTestId("who-self").click();
    await page.getByRole("button", { name: "18 лет и старше" }).click();
    await next.click();
    for (const c of ["terms", "privacy", "learning"]) await page.getByTestId(`consent-${c}`).check();
    await next.click();
    await expect(page.getByTestId("ob-step-pair")).toBeVisible();
    await expect(page.getByTestId("ob-step-pair").getByRole("radio")).toHaveCount(3);
    const uz = page.getByTestId("ob-pair-ru-uz");
    await expect(uz).toContainText("Узбекский");
    await expect(uz).toContainText("с нуля до B1");
    await expect(uz.locator(".ob-glyph")).toHaveAttribute("lang", "uz-Latn");
    await uz.click();
    await next.click();
    await expect.poll(() => bff.last("PATCH", "/v1/plan")?.body).toEqual({ course_pair: "ru-uz" });
    const goal = page.getByTestId("ob-step-goal");
    await expect(goal).toContainText("Зачем вам узбекский?");
    await expect(goal).toContainText("Курс: русский → узбекский");
    await expect(goal).not.toContainText("Oʻzbekcha");
    await page.getByRole("button", { name: "Работа" }).click();
    await next.click();
    await expect(page.getByTestId("ob-step-level")).toContainText("Как вы сейчас говорите по-узбекски?");
    await page.getByTestId("level-zero").click();
    await next.click();
    await page.getByTestId("ob-step-when").waitFor();
    await next.click();
    await page.getByTestId("ob-step-minutes").waitFor();
    await next.click();
    await page.getByTestId("ob-open-home").click();
    await toTab(page, "lessons");
    await expect(page.getByTestId("lang-head")).toContainText("Узбекский");
    await expect(page.getByTestId("lang-head").locator(".flag")).toHaveText("Oʻ");
    await page.getByTestId("ls-view").getByRole("button").nth(1).click();
    await expect(page.getByTestId(`al-lesson-${UZ_LESSON}`)).toBeVisible();
    await expect(page.getByTestId("all-lessons")).toContainText("Alifbo va tovushlar");
  });

  test("дети не видят узбекский: «Мои языки» ребёнка — только английский, нет «язык ▾»", async ({ page }) => {
    const bff = await start(page, { child: true, uz: true, zh: true });
    await toTab(page, "profile");
    const row = page.getByTestId("row-course-pair");
    await expect(row).toContainText("Английский");
    await expect(row).not.toContainText("Узбекск");
    await toTab(page, "lessons");
    await expect(page.getByTestId("ls-view")).toBeVisible();
    await expect(page.getByTestId("lang-head")).toHaveCount(0);
    await expect.poll(() => bff.calls("GET", "/v1/languages").length).toBeGreaterThan(0);
    await page.goto("/");
    expect(await page.evaluate(() => document.body.innerText)).not.toMatch(/Узбекск/);
  });

  test("«Мои языки»: три языка, у узбекского — «Объяснения и переводы курса — на русском»; «Учить» → «Уроки» узбекского и обратно", async ({ page }) => {
    const bff = await start(page, { zh: true, uz: true });
    await toTab(page, "profile");
    await page.getByTestId("row-course-pair").click();
    await expect(page.getByTestId("my-languages")).toBeVisible();
    await expect(page.getByTestId("langs-available").locator(".lang-card")).toHaveCount(3);
    await expect(page.getByTestId("my-languages")).toContainText("Учите языки по очереди");
    await expect(page.getByTestId("pair-ru-uz-ru")).toHaveText("Объяснения и переводы курса — на русском");
    await expect(page.getByTestId("pair-ru-uz-only")).toBeVisible();
    await page.getByTestId("pair-ru-uz-learn").click();
    await expect(page.getByText("Теперь учим: Узбекский")).toBeVisible();
    expect(bff.last("PUT", "/v1/languages/active")?.body).toEqual({ pair_id: "ru-uz" });
    await toTab(page, "lessons");
    await expect(page.getByTestId("lang-head")).toContainText("Узбекский");
    await page.getByTestId("lang-head").click();
    await expect(page.getByTestId("lang-sheet").locator(".lang-card")).toHaveCount(3);
    await page.getByTestId("pair-ru-zh-learn").click();
    await expect(page.getByTestId("lang-head")).toContainText("Китайский");
  });

  test("урок узбекского до итогов без голоса (К7): нет «на слух» и кнопок озвучки; ввод с быстрыми клавишами; кириллица → «Пишите латиницей»", async ({ page }) => {
    test.setTimeout(90_000);
    const bff = await start(page, { uzActive: true });
    await startUzLesson(page);
    await expect(page.getByTestId("pl-word-text-uz-kw-3")).toHaveText("yoʻq");
    await expect(page.getByTestId("pl-word-text-uz-kw-3")).toHaveAttribute("lang", "uz-Latn");
    // no server voice, no Uzbek voice on the device — no button (not «an error on a tap»)
    await expect(page.locator('[data-testid^="pl-speak-"]')).toHaveCount(0);
    await uzWords(page);
    await uzPhrasesAndDialogue(page);
    // the canon at the caret: «y» + oʻ + «q», then the caret moved inside: «Y|oʻq» → the key inserts at the caret
    await uzCheck(page, async (input) => {
      await input.pressSequentially("yq");
      await input.press("ArrowLeft");
      await page.getByTestId("pl-uz-keys-0").click();
      await expect(input).toHaveValue("yoʻq");
      await expect(input).toBeFocused();
    });
    expect(bff.calls("POST", "/v1/speech")).toHaveLength(0);
    const bodies = stepBodies(bff);
    expect(bodies).toContainEqual({ text: "Mening ismim Malika" });
    expect(bodies).toContainEqual({ answer: "yoʻq" });
    expect(bodies.some((b) => typeof b.text === "string" && CYR.test(b.text))).toBe(false);
    // no listening step was given (lessons: «на слух» only with the server voice)
    expect(bodies.length).toBeGreaterThan(0);
    await expect(page.getByTestId("summary")).toBeVisible();
  });

  test("ввод с любым апострофом и регистром (AT-134): «YO'Q» засчитан; «Учить 5» — слово быстрыми клавишами oʻ gʻ", async ({ page }) => {
    test.setTimeout(90_000);
    const bff = await start(page, { uzActive: true });
    await startUzLesson(page);
    await uzWords(page);
    await uzPhrasesAndDialogue(page);
    await uzCheck(page, async (input) => {
      await input.pressSequentially("YO'Q");
    });
    expect(stepBodies(bff)).toContainEqual({ answer: "YO'Q" });
    // the word set «Семья»: intro → meaning (Russian options) → the typed word with the keys
    await toTab(page, "review");
    await page.getByTestId("ws-cat").getByRole("button").nth(1).click();
    await page.getByTestId("ws-uz-ws-a1-oila").click();
    await expect(page.getByTestId("word-set")).toBeVisible();
    await expect(page.getByTestId("ws-words").locator('[lang="uz-Latn"]').first()).toHaveText("oʻgʻil");
    await page.getByTestId("ws-learn-5").click();
    await expect(page.getByTestId("rv-task-intro")).toBeVisible();
    await expect(page.getByTestId("rv-listen")).toHaveCount(0);
    await page.getByTestId("rv-got").click();
    await expect(page.getByTestId("rv-task-meaning_choice")).toBeVisible();
    // the right option second (M11-1: the client never assumes «the first is right»)
    await expect(page.getByTestId("rv-opt-1")).toContainText("сын");
    await page.getByTestId("rv-opt-1").click();
    await page.getByTestId("rv-answer").click();
    await page.getByTestId("rv-next").click();
    await expect(page.getByTestId("rv-task-typed")).toBeVisible();
    const input = page.getByTestId("rv-input");
    await expect(input).toHaveAttribute("lang", "uz-Latn");
    await page.getByTestId("rv-uz-keys-0").click();
    await page.getByTestId("rv-uz-keys-1").click();
    await input.pressSequentially("il");
    await expect(input).toHaveValue("oʻgʻil");
    await page.getByTestId("rv-answer").click();
    await expect(page.getByTestId("rv-feedback")).toHaveAttribute("data-result", "correct");
    const answers = bff.calls("POST", /\/v1\/memory\/review-sessions\/[^/]+\/tasks\/[^/]+$/).map((c) => c.body);
    expect(answers).toContainEqual({ text: "oʻgʻil" });
  });

  test("UZ-интерфейс + ru-uz (К5, AT-135): контент по-русски с lang=ru, кнопки по-узбекски, пустых строк нет", async ({ page }) => {
    await start(page, { uzActive: true, locale: "uz" });
    await startUzLesson(page, async () => {
      // the card of the lesson too (F11-6): the Russian title and stages — lang=ru inside the Uzbek page
      await expect(page.getByTestId("lc-title")).toHaveText("Salom! Первые слова");
      await expect(page.getByTestId("lc-title")).toHaveAttribute("lang", "ru");
      await expect(page.getByTestId("lc-facts").locator('[lang="ru"]').first()).toBeVisible();
    });
    const gloss = page.getByTestId("pl-word-uz-kw-2").locator(".wi-gloss");
    await expect(gloss).toHaveText("спасибо");
    await expect(gloss.locator('[lang="ru"]')).toHaveText("спасибо");
    await expect(page.getByTestId("pl-next")).not.toHaveText(CYR);
    await page.getByTestId("pl-next").click();
    await expect(page.getByTestId("pl-item-meaning_choice")).toBeVisible();
    await expect(page.locator(".lp-instr [lang='ru']")).toHaveText("Выберите перевод");
    // the options are translations — Russian, marked lang=ru inside the Uzbek page
    await expect(page.getByTestId("pl-item-meaning_choice").locator(".opts")).toHaveAttribute("lang", "ru");
    await expect(page.getByTestId("pl-opt-1")).toContainText("спасибо");
    await expect(page.getByTestId("pl-answer")).not.toHaveText(CYR);
    // no empty text in the step
    const empty = await page.locator(".lp-instr, .opt .t, .wi-gloss, .lp-q").evaluateAll((els) => els.filter((e) => !(e.textContent ?? "").trim()).length);
    expect(empty).toBe(0);
    expect(await page.evaluate(() => document.documentElement.lang)).toBe("uz");
  });

  test("голос пары server: «на слух» есть, озвучка uz-UZ; 503 VOICE_NOT_PREPARED → голос устройства без ошибки", async ({ page }) => {
    const bff = await start(page, { uzActive: true, uz: { voice: "server" }, speech: { mode: "notPrepared" } }, [...EN_VOICES, UZ_VOICE]);
    await startUzLesson(page);
    await page.getByTestId("pl-speak-uz-kw-2").click();
    await expect.poll(() => bff.calls("POST", "/v1/speech").map((c) => c.body)).toContainEqual(expect.objectContaining({ text: "rahmat", variant: "uz-UZ" }));
    // the server could not: the device voice of Uzbek speaks, no toast
    await expect.poll(async () => (await spoken(page)).map((s) => s.text)).toContain("rahmat");
    await expect(page.getByTestId("toast")).toHaveCount(0);
    await expect(page.getByTestId("offline")).toHaveCount(0); // a 503 of the voice is not «Нет связи»
    await page.getByTestId("pl-next").click();
    await choose(page, "meaning_choice", 1);
    await page.getByTestId("pl-next").click();
    await expect(page.getByTestId("pl-item-listen_choice")).toBeVisible();
  });

  test("голоса пары нет, на устройстве есть узбекский: кнопка есть, звучит голосом устройства, BFF не вызывается", async ({ page }) => {
    const bff = await start(page, { uzActive: true }, [...EN_VOICES, UZ_VOICE]);
    await startUzLesson(page);
    await page.getByTestId("pl-speak-uz-kw-1").click();
    await expect.poll(async () => (await spoken(page)).map((s) => `${s.text}|${s.lang}`)).toContain("salom|uz-UZ");
    expect(bff.calls("POST", "/v1/speech")).toHaveLength(0);
  });

  test("голос server, tts выключен (503 VOICE_UNAVAILABLE), голоса устройства нет — кнопки тихо исчезают, без ошибки", async ({ page }) => {
    const bff = await start(page, { uzActive: true, uz: { voice: "server" }, speech: { mode: "voiceOff" } });
    await startUzLesson(page);
    await expect(page.locator('[data-testid^="pl-speak-"]')).toHaveCount(3);
    await page.getByTestId("pl-speak-uz-kw-1").click();
    await expect.poll(() => bff.calls("POST", "/v1/speech").length).toBeGreaterThan(0);
    await expect(page.locator('[data-testid^="pl-speak-"]')).toHaveCount(0);
    await expect(page.getByTestId("toast")).toHaveCount(0);
    await expect(page.getByTestId("offline")).toHaveCount(0); // a 503 of the voice is not «Нет связи»
    await expect(page.getByTestId("pl-word-intro")).toBeVisible();
  });

  test("F11-1: tts упал посреди урока (503 VOICE_UNAVAILABLE), голоса устройства нет — шаг «на слух» показывает слово текстом с подписью, без «Послушать ещё раз»", async ({ page }) => {
    const bff = await start(page, { uzActive: true, uz: { voice: "server" }, speech: { mode: "voiceOff" } });
    await startUzLesson(page);
    await page.getByTestId("pl-next").click();
    await choose(page, "meaning_choice", 1);
    await page.getByTestId("pl-next").click();
    // the step plays the word by itself → 503 → no device voice → the word as text (not a step without sound and button)
    await expect(page.getByTestId("pl-item-listen_choice")).toBeVisible();
    const box = page.getByTestId("pl-listen-text");
    await expect(box).toBeVisible();
    await expect(box).toContainText("Озвучка сейчас недоступна");
    await expect(box.getByTestId("pl-listen-text-phrase")).toHaveText("salom");
    await expect(box.getByTestId("pl-listen-text-phrase")).toHaveAttribute("lang", "uz-Latn");
    await expect(page.getByTestId("pl-listen-again")).toHaveCount(0);
    await expect(page.getByText("Послушать ещё раз")).toHaveCount(0);
    await expect(page.getByTestId("toast")).toHaveCount(0);
    await expect(page.getByTestId("offline")).toHaveCount(0); // a 503 of the voice is not «Нет связи»
    expect(bff.calls("POST", "/v1/speech").map((c) => (c.body as { text: string }).text)).toContain("salom");
    await page.screenshot({ path: `${SHOTS}/f11_1_listen_as_text.png` });
    // the step is done as usual: the server checks the answer
    await chooseText(page, "listen_choice", "salom");
    await expect(page.getByTestId("pl-feedback")).toContainText("Верно");
  });

  test("F11-1: 503 VOICE_NOT_PREPARED одной фразы — прячется только её кнопка, остальные звучат; «на слух» другой фразы — с кнопкой", async ({ page }) => {
    const bff = await start(page, { uzActive: true, uz: { voice: "server" }, speech: { notPreparedTexts: ["rahmat"] } });
    await startUzLesson(page);
    await expect(page.locator('[data-testid^="pl-speak-"]')).toHaveCount(3);
    await page.getByTestId("pl-speak-uz-kw-2").click();
    await expect.poll(() => bff.calls("POST", "/v1/speech").map((c) => (c.body as { text: string }).text)).toContain("rahmat");
    await expect(page.getByTestId("pl-speak-uz-kw-2")).toHaveCount(0);
    await expect(page.getByTestId("pl-speak-uz-kw-1")).toBeVisible();
    await expect(page.getByTestId("pl-speak-uz-kw-3")).toBeVisible();
    await expect(page.getByTestId("toast")).toHaveCount(0);
    await expect(page.getByTestId("offline")).toHaveCount(0); // a 503 of the voice is not «Нет связи»
    await page.getByTestId("pl-next").click();
    await choose(page, "meaning_choice", 1);
    await page.getByTestId("pl-next").click();
    await expect(page.getByTestId("pl-item-listen_choice")).toBeVisible();
    await expect(page.getByTestId("pl-listen-again")).toBeVisible();
    await expect(page.getByTestId("pl-listen-text")).toHaveCount(0);
  });

  test("F11-1: «Повторение» — «на слух» после 503 VOICE_UNAVAILABLE без голоса устройства: слово текстом, без подписи «Можно слушать…» без кнопки", async ({ page }) => {
    await start(page, { uzActive: true, uz: { voice: "server" }, speech: { mode: "voiceOff" } });
    await toTab(page, "review");
    await page.getByTestId("ws-cat").getByRole("button").nth(1).click();
    await page.getByTestId("ws-uz-ws-a1-oila").click();
    await page.getByTestId("ws-learn-5").click();
    await expect(page.getByTestId("rv-task-intro")).toBeVisible();
    await page.getByTestId("rv-got").click();
    await page.getByTestId("rv-opt-1").click();
    await page.getByTestId("rv-answer").click();
    await page.getByTestId("rv-next").click();
    await expect(page.getByTestId("rv-task-listen_choice")).toBeVisible();
    // the server mode: the button is there; the tap — 503, no device voice → the word as text
    await page.getByTestId("rv-listen").click();
    const box = page.getByTestId("rv-listen-text");
    await expect(box).toBeVisible();
    await expect(box.getByTestId("rv-listen-text-phrase")).toHaveText("oʻgʻil");
    await expect(page.getByTestId("rv-listen")).toHaveCount(0);
    await expect(page.getByText("Можно слушать сколько угодно раз")).toHaveCount(0);
    await expect(page.getByTestId("toast")).toHaveCount(0);
    await expect(page.getByTestId("offline")).toHaveCount(0); // a 503 of the voice is not «Нет связи»
    await page.screenshot({ path: `${SHOTS}/f11_1_review_listen_as_text.png` });
    await page.getByTestId("rv-opt-1").click();
    await page.getByTestId("rv-answer").click();
    await expect(page.getByTestId("rv-feedback")).toHaveAttribute("data-result", "correct");
  });
});

/* ================================================================ screenshots: 360 dark UZ, 320 UZ */

const SHOT_RUNS = [
  { name: "dark360_uz", width: 360, height: 740, scheme: "dark" as const },
  { name: "uz320", width: 320, height: 640, scheme: "light" as const },
];

test.describe("скриншоты s11", () => {
  for (const r of SHOT_RUNS) {
    test(`${r.name}: онбординг, «Мои языки», урок узбекского с вводом, повторение`, async ({ page }) => {
      test.setTimeout(120_000);
      await page.setViewportSize({ width: r.width, height: r.height });
      await page.emulateMedia({ colorScheme: r.scheme });
      const shot = async (name: string) => {
        await settle(page);
        await page.screenshot({ path: `${SHOTS}/${r.name}_${name}.png` });
      };
      // the onboarding step (a new account, the Uzbek interface)
      await installSpeech(page, EN_VOICES);
      await open(page, { zh: true, uz: true, locale: "uz", seen: ALL_SEEN });
      const next = page.getByTestId("ob-next");
      await page.getByTestId("ob-step-lang").waitFor();
      await next.click();
      await page.getByTestId("who-self").click();
      await page.getByRole("button", { name: "18 yosh va undan katta" }).click();
      await next.click();
      for (const c of ["terms", "privacy", "learning"]) await page.getByTestId(`consent-${c}`).check();
      await next.click();
      await expect(page.getByTestId("ob-step-pair")).toBeVisible();
      await page.getByTestId("ob-pair-ru-uz").click();
      await shot("01_onboarding_pair");
      expect(await page.getByTestId("ob-step-pair").innerText()).not.toMatch(CYR);

      // the learner of Uzbek
      await start(page, { uzActive: true, zh: true, locale: "uz" });
      await toTab(page, "profile");
      await page.getByTestId("row-course-pair").click();
      await expect(page.getByTestId("my-languages")).toBeVisible();
      await shot("02_my_languages");
      await toTab(page, "lessons");
      await page.getByTestId("lang-head").click();
      await expect(page.getByTestId("lang-sheet")).toBeVisible();
      await shot("03_lang_sheet");
      await page.keyboard.press("Escape");
      await startUzLesson(page);
      await shot("03b_word_intro");
      await uzWords(page, { shot });
      await uzPhrasesAndDialogue(page, shot);
      await uzCheck(page, async (input) => {
        await input.pressSequentially("y");
        await page.getByTestId("pl-uz-keys-0").click();
        await input.pressSequentially("q");
      }, shot);
      await shot("10_summary");
      // «Учить 5» — the typed word with the keys
      await toTab(page, "review");
      await page.getByTestId("ws-cat").getByRole("button").nth(1).click();
      await page.getByTestId("ws-uz-ws-a1-oila").click();
      await expect(page.getByTestId("word-set")).toBeVisible();
      await shot("11_word_set");
      await page.getByTestId("ws-learn-5").click();
      await page.getByTestId("rv-got").click();
      await page.getByTestId("rv-opt-1").click();
      await page.getByTestId("rv-answer").click();
      await page.getByTestId("rv-next").click();
      await expect(page.getByTestId("rv-task-typed")).toBeVisible();
      await page.getByTestId("rv-uz-keys-0").click();
      await shot("12_rv_typed_keys");
      // the keys are not clipped: each one shows its whole label
      const clipped = await page.getByTestId("rv-uz-keys").locator("button").evaluateAll((bs) => bs.filter((b) => b.scrollWidth > b.clientWidth + 1).length);
      expect(clipped).toBe(0);
      await page.getByTestId("rv-input").fill("вода");
      await expect(page.getByTestId("rv-latin")).toBeVisible();
      await shot("13_rv_latin_hint");
    });
  }
});
