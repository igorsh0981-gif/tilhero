/**
 * Sprint 11 «Узбекский язык» on the mock admin-bff (AT-140, AT-141; INTERNAL_API §3.3, §3.4, §10, Уточнение 4):
 * - a lesson of uz-core: the script and the apostrophes of the texts of the target language as the methodist types
 *   (yo'q → «Привести апострофы» → yoʻq), a sentence in Uzbek Cyrillic blocks the submission (422 CONTENT_INVALID
 *   UZ_SCRIPT at the field), a UZ text left in ru-uz (LOCALE_NOT_ALLOWED → «Очистить UZ»), no UZ tab and no UZ mark (К5),
 *   «Привести апострофы» for the whole lesson → save → submit → review (RU mark only) → publication; the preview with the
 *   steps of the short lesson (no listening without the server voice, К7);
 * - a word set of the family: the word with its affixes, the forms hint, the id without apostrophes, the RU-only
 *   preview in the UZ interface; a scenario of ru-uz: voices uz-UZ / uz-UZ-m by index when the pair changes;
 * - «Языки»: the language uz (no voice → «сервер» after the warm-up, the warning), the pair ru-uz for teens and adults
 *   with RU-only content locales locked by its course, the voice of the pair on its card;
 * - «Агенты»: the agents *_uz — drafts with the label «узбекский» and their golden cases;
 * - English and Chinese editors — unchanged.
 * Screenshots: SHOTS_DIR (default /tmp/admin-shots) s11-*.png.
 */
import { expect, test, type Page } from "@playwright/test";
import type { LessonPayload } from "@tilhero/contracts/content";
import { openAs, shot, typeOtp } from "./helpers";
import { TOTP } from "./fixtures/data";

test.describe.configure({ timeout: 120_000 });

const ws = (page: Page, kind: string) => page.getByTestId(`ws-${kind}`);

async function becomes(page: Page, bff: Awaited<ReturnType<typeof openAs>>, email: string, hash: string) {
  bff.switchTo(email);
  await page.goto(`/${hash}`);
  await page.reload();
  await expect(page.getByTestId("shell")).toBeVisible();
}

test("AT-141 an Uzbek lesson: apostrophes as typed, Cyrillic blocks, RU only (К5) → fix → submit → review → publish; preview steps", async ({ page }) => {
  const bff = await openAs(page, "methodist@tilhero.local", "#/content/lessons/uz-l-a0-01-salom");
  await expect(ws(page, "lesson")).toHaveAttribute("data-status", "draft");
  // the target language comes from the pair of the course (uz-core → ru-uz → uz)
  await expect(page.getByTestId("lesson-editor")).toHaveAttribute("data-target", "uz");
  await expect(page.getByTestId("ws-target")).toContainText("узбекский");
  await expect(page.getByTestId("uz-note")).toBeVisible();
  // К5: no UZ tab, no UZ mark
  await expect(page.getByTestId("ws-lang-only")).toContainText("только на русском");
  await expect(page.getByTestId("ws-lang-uz")).toHaveCount(0);
  await expect(page.getByTestId("ws-locale-uz")).toHaveCount(0);
  await expect(page.getByTestId("ws-locale-ru")).toBeVisible();
  // the fields of the target language: Uzbek Latin, no spell check; the live line under the problems
  await expect(page.getByTestId("le-word-3")).toHaveAttribute("lang", "uz-Latn");
  await expect(page.getByTestId("le-word-3")).toHaveAttribute("spellcheck", "false");
  await expect(page.getByTestId("le-word-3-uz")).toContainText("Апостроф не по канону");
  await expect(page.getByTestId("le-word-0-uz")).toHaveCount(0);
  // a UZ text left over: under the RU field, with «Очистить UZ»
  await expect(page.getByTestId("le-goal-uz-banned")).toContainText("только на русском");
  // all four item types (К4): the typed gap is there
  await expect(page.getByTestId("le-item-type-3")).toHaveValue("gap_fill");
  await expect(page.getByTestId("le-item-type-3").locator('option[value="gap_fill"]')).toBeEnabled();
  await shot(page, "s11-lesson-editor-uz");
  await page.getByTestId("le-word-3").scrollIntoViewIfNeeded();
  await page.evaluate(() => window.scrollBy(0, 120));
  await shot(page, "s11-lesson-words-uz");

  // the dry run of the saved draft: the catalog's codes at the fields
  await page.getByTestId("ws-validate").click();
  await expect(page.getByTestId("ws-issues")).toBeVisible();
  await expect(page.getByTestId("issue-UZ_APOSTROPHE").first()).toContainText("Апостроф не по канону");
  await expect(page.getByTestId("issue-UZ_SCRIPT")).toContainText("только латиница");
  await expect(page.getByTestId("issue-LOCALE_NOT_ALLOWED")).toContainText("только на русском");
  await expect(page.getByTestId("err-payload.key_words[3].en")).toBeVisible();
  await expect(page.getByTestId("err-payload.examples[1].en")).toBeVisible();

  // the submission is blocked by the catalog (Cyrillic, apostrophes, UZ text): 422 at the fields
  await page.getByTestId("ws-submit").click();
  await expect(page.getByText(/Не прошло проверку \(отправка на проверку\)|Не прошло проверку/).first()).toBeVisible();
  await expect(page.getByTestId("err-payload.examples[1].en")).toContainText("только латиница");
  expect(bff.calls("POST", /uz-l-a0-01-salom\/versions\/1\/submit$/)).toHaveLength(1);
  expect(bff.content.states("lesson", "uz-l-a0-01-salom").at(-1)).toBe("draft");

  // 1) one field: «Привести апострофы» as typed
  await page.getByTestId("le-word-3").fill("yo`q");
  await expect(page.getByTestId("le-word-3-uz")).toContainText("Апостроф не по канону");
  await page.getByTestId("le-word-3-uz-canon").click();
  await expect(page.getByTestId("le-word-3")).toHaveValue("yoʻq");
  await expect(page.getByTestId("le-word-3-uz")).toHaveCount(0);
  // 2) Cyrillic: the live line, no button — the methodist rewrites the sentence in Latin
  await expect(page.getByTestId("le-ex-1-uz")).toContainText("Кириллица");
  await expect(page.getByTestId("le-ex-1-uz-canon")).toHaveCount(0);
  await page.getByTestId("le-ex-1").fill("Ismingiz nima?");
  await expect(page.getByTestId("le-ex-1-uz")).toHaveCount(0);
  // 3) the rest of the lesson at once: the example of yo'q and the typed answer
  await expect(page.getByTestId("ws-canon-all")).toContainText("Привести апострофы (2)");
  await page.getByTestId("ws-canon-all").click();
  await expect(page.getByTestId("ws-canon-all")).toHaveCount(0);
  await expect(page.getByTestId("le-word-ex-3")).toHaveValue("Yoʻq, rahmat.");
  await expect(page.getByTestId("le-gap-3")).toHaveValue("yoʻq");
  // the explicit tutuk of moʼjiza stays
  await expect(page.getByTestId("le-ex-2")).toHaveValue("Rahmat, yaxshi. Bu moʼjiza!");
  // 4) К5: the UZ goal
  await page.getByTestId("le-goal-uz-clear").click();
  await expect(page.getByTestId("le-goal-uz-banned")).toHaveCount(0);
  await expect(page.getByTestId("ws-clear-uz")).toHaveCount(0);
  await page.getByTestId("ws-validate").click();
  await expect(page.getByTestId("ws-valid")).toBeVisible();

  await page.getByTestId("ws-save").click();
  await expect(page.getByTestId("toasts")).toContainText("Сохранено");
  const put = bff.calls("PUT", "/content/lesson/uz-l-a0-01-salom/versions/1").at(-1)!;
  const saved = (put.body as { payload: LessonPayload }).payload;
  expect(saved.goal).toEqual({ ru: "Поздороваться, поблагодарить, ответить «да» и «нет»", uz: "" });
  expect(saved.key_words[3]).toMatchObject({ en: "yoʻq", example_en: "Yoʻq, rahmat.", gloss: { ru: "нет", uz: "" } });
  expect(saved.examples.map((x) => x.en)).toEqual(["Assalomu alaykum! Mening ismim Aziz.", "Ismingiz nima?", "Rahmat, yaxshi. Bu moʼjiza!"]);
  expect(saved.control_items[3]).toMatchObject({ type: "gap_fill", answer: ["yoʻq"] });
  // the dry run (publication mode): only the RU mark of the review is left (no UZ mark for ru-uz)
  await page.getByTestId("ws-validate").click();
  await expect(page.getByTestId("issue-LOCALE_NOT_CHECKED")).toHaveCount(1);
  await page.getByTestId("ws-submit").click();
  await expect(ws(page, "lesson")).toHaveAttribute("data-status", "in_review");

  // the review: the RU mark only
  await becomes(page, bff, "methodist2@tilhero.local", "#/content/review");
  await page.getByTestId("rv-open-uz-l-a0-01-salom").click();
  await expect(page.getByTestId("rv-diff")).toBeVisible();
  await expect(page.getByTestId("rv-check-uz")).toHaveCount(0);
  await page.getByTestId("rv-note").fill("Апострофы и латиница проверены, RU вычитан");
  await page.getByTestId("rv-check-ru").check();
  await page.getByTestId("rv-approve").click();
  await expect(page.getByTestId("review-queue")).toBeVisible();
  expect(bff.calls("POST", /uz-l-a0-01-salom\/versions\/1\/review$/).at(-1)!.body).toMatchObject({ decision: "approve", locale_checks: { ru: "checked", uz: "checked" } });
  await page.evaluate(() => (window.location.hash = "#/content/lessons/uz-l-a0-01-salom"));
  await expect(ws(page, "lesson")).toHaveAttribute("data-status", "approved");
  await page.getByTestId("ws-publish").click();
  await page.locator("#cmd-reason").fill("Узбекский: A0, первый урок");
  await page.getByTestId("confirm-ok").click();
  await typeOtp(page, "stepup", TOTP);
  await expect(ws(page, "lesson")).toHaveAttribute("data-status", "published");

  // the preview: RU texts in the UZ interface, the steps of the short lesson without listening (no server voice)
  await page.getByTestId("ws-tab-preview").click();
  await expect(page.getByTestId("lesson-pv-word-3").locator('[lang="uz-Latn"]')).toHaveText("yoʻq");
  await expect(page.getByTestId("uz-steps")).toHaveAttribute("data-voice", "none");
  await expect(page.getByTestId("uz-steps-voice-note")).toContainText("шагов «на слух» не будет");
  await expect(page.getByTestId("uz-step-listen_choice")).toHaveCount(0);
  // no example holds a key word as it is → no gap in part 2 (Уточнение 3); the typed gap is the control item
  await expect(page.getByTestId("uz-step-assemble").first()).toContainText("Assalomu alaykum!");
  await expect(page.getByTestId("uz-step-gap_fill")).toHaveCount(0);
  await expect(page.getByTestId("uz-step-control").last()).toContainText("ввод с клавиатуры");
  await page.getByTestId("lesson-preview").getByTestId("pv-lang").getByRole("button", { name: "UZ" }).click();
  await expect(page.getByTestId("lesson-pv-card").locator('[lang="ru"]').first()).toBeVisible();
  await shot(page, "s11-lesson-preview-uz", true);
});

test("AT-141 an Uzbek word set: the word with affixes, the forms hint, the id without apostrophes, К5 → save; preview", async ({ page }) => {
  const bff = await openAs(page, "methodist@tilhero.local", "#/content/wordsets/uz-ws-a1-oila");
  await expect(page.getByTestId("wse-editor")).toHaveAttribute("data-target", "uz");
  await expect(page.getByTestId("uz-note")).toBeVisible();
  await expect(page.getByTestId("wse-en-5")).toHaveAttribute("lang", "uz-Latn");
  // oʻgʻil → oʻgʻli, singil → singlim: found by the rules; qiz: not in its example — the hint asks for a form
  await expect(page.getByTestId("wse-noword-5")).toHaveCount(0);
  await expect(page.getByTestId("wse-noword-4")).toHaveCount(0);
  await expect(page.getByTestId("wse-noword-6")).toBeVisible();
  await expect(page.getByTestId("wse-forms-6-hint")).toContainText("Пример не находит слово");
  await expect(page.getByTestId("wse-forms-7-hint")).toHaveCount(0);
  await expect(page.getByTestId("wse-ex-7-uz")).toContainText("Апостроф не по канону");
  // «irregular» is not for Uzbek
  await expect(page.getByTestId("wse-icon").locator('option[value="irregular"]')).toBeDisabled();
  await shot(page, "s11-wordset-editor-uz");
  await page.getByTestId("wse-word-6").scrollIntoViewIfNeeded();
  await page.evaluate(() => window.scrollBy(0, 160));
  await shot(page, "s11-wordset-words-uz");

  await page.getByTestId("ws-validate").click();
  for (const code of ["EXAMPLE_NO_WORD", "UZ_APOSTROPHE", "LOCALE_NOT_ALLOWED"]) await expect(page.getByTestId(`issue-${code}`).first()).toBeVisible();
  await page.getByTestId("wse-ex-6").fill("Ularning qizi bor.");
  await expect(page.getByTestId("wse-noword-6")).toHaveCount(0);
  await page.getByTestId("wse-ex-7-uz-canon").click();
  await expect(page.getByTestId("wse-ex-7")).toHaveValue("Bobom oʻqituvchi edi.");
  await page.getByTestId("ws-clear-uz").click();
  // a new word: the id follows the word without apostrophes
  await page.getByTestId("wse-add-word").click();
  await page.getByTestId("wse-en-8").fill("o'g'il-qiz");
  await page.getByTestId("wse-en-8-uz-canon").click();
  await expect(page.getByTestId("wse-en-8")).toHaveValue("oʻgʻil-qiz");
  await expect(page.getByTestId("wse-id-8")).toHaveValue("ogil-qiz");
  await page.getByTestId("wse-gloss-8").fill("дети");
  await page.getByTestId("wse-ex-8").fill("Ularning oʻgʻil-qizi bor.");
  await page.getByTestId("wse-exgl-8").fill("У них есть дети.");
  await page.getByTestId("ws-validate").click();
  await expect(page.getByTestId("ws-valid")).toBeVisible();
  await page.getByTestId("ws-save").click();
  await expect(page.getByTestId("toasts")).toContainText("Сохранено");
  const words = (bff.calls("PUT", "/content/word_set/uz-ws-a1-oila/versions/1").at(-1)!.body as { payload: { words: Array<Record<string, unknown>> } }).payload.words;
  expect(words[3]).toMatchObject({ en: "opa", gloss: { ru: "старшая сестра", uz: "" } });
  expect(words[8]).toMatchObject({ word_id: "ogil-qiz", en: "oʻgʻil-qiz", forms: [], gloss: { ru: "дети", uz: "" } });
  // the preview of ru-uz: the RU translation in the UZ interface too
  await page.getByTestId("ws-tab-preview").click();
  await expect(page.getByTestId("wse-pv-en")).toHaveAttribute("lang", "uz-Latn");
  await page.getByTestId("wse-preview").getByTestId("pv-lang").getByRole("button", { name: "UZ" }).click();
  await expect(page.getByTestId("wse-pv-card").getByText("отец", { exact: true })).toHaveAttribute("lang", "ru");
});

test("AT-141 a scenario of ru-uz: voices uz-UZ / uz-UZ-m (by index when the pair changes), the lines as typed", async ({ page }) => {
  await openAs(page, "methodist@tilhero.local", "#/content/scenarios/uz-sc-a0-01-salom");
  await expect(page.getByTestId("scenario-editor")).toHaveAttribute("data-target", "uz");
  await expect(page.getByTestId("uz-note")).toBeVisible();
  await expect(page.getByTestId("se-voice-0")).toHaveValue("uz-UZ");
  await expect(page.getByTestId("se-voice-1")).toHaveValue("en-US");
  await page.getByTestId("ws-validate").click();
  await expect(page.getByTestId("issue-VOICE_MISMATCH")).toBeVisible();
  await expect(page.getByTestId("issue-UZ_APOSTROPHE")).toBeVisible();
  // the pair → ru-zh and back: a voice keeps its index (en-US → zh-CN-m → uz-UZ-m)
  await page.getByTestId("se-pair").selectOption("ru-zh");
  await expect(page.getByTestId("se-voice-0")).toHaveValue("zh-CN");
  await expect(page.getByTestId("se-voice-1")).toHaveValue("zh-CN-m");
  await page.getByTestId("se-pair").selectOption("ru-uz");
  await expect(page.getByTestId("se-voice-0")).toHaveValue("uz-UZ");
  await expect(page.getByTestId("se-voice-1")).toHaveValue("uz-UZ-m");
  await expect(page.getByTestId("se-voice-1").locator("option")).toHaveText(["uz-UZ", "uz-UZ-m"]);
  await expect(page.getByTestId("se-line")).toHaveAttribute("lang", "uz-Latn");
  await page.getByTestId("se-line").fill("Assalomu alaykum! Ismingiz nima? O'tiring.");
  await expect(page.getByTestId("se-line-uz")).toContainText("Апостроф не по канону");
  await page.getByTestId("se-line-uz-canon").click();
  await expect(page.getByTestId("se-line")).toHaveValue("Assalomu alaykum! Ismingiz nima? Oʻtiring.");
  await shot(page, "s11-scenario-editor-uz");
});

test("AT-141 «Языки»: uz and the pair ru-uz for teens and adults, RU-only content locales locked by the course, the voice lever", async ({ page }) => {
  const bff = await openAs(page, "admin@tilhero.local", "#/langs");
  await expect(page.getByTestId("lg-row-uz")).toContainText("Latn");
  await expect(page.getByTestId("lg-row-uz")).toContainText("uz-UZ");
  await expect(page.getByTestId("lg-voice-uz")).toHaveText("Голос: нет");
  await expect(page.getByTestId("lg-voice-en")).toHaveText("Голос: сервер");
  await expect(page.getByTestId("pair-status-ru-uz")).toContainText("опубликована");
  await expect(page.getByTestId("pair-aud-ru-uz")).toHaveText("Для: подростки 14–17, взрослые 18+");
  await expect(page.getByTestId("pair-locales-ru-uz")).toHaveText("Тексты курса: RU");
  await expect(page.getByTestId("pair-locales-ru-zh")).toHaveText("Тексты курса: RU, UZ");
  await expect(page.getByTestId("pair-voice-ru-uz")).toHaveText("Голос: нет");
  await shot(page, "s11-langs", true);

  // the pair: the content locales are locked by the course (К5); the audiences change
  await page.getByTestId("pair-edit-ru-uz").click();
  await expect(page.getByTestId("pf-loc-ru")).toBeChecked();
  await expect(page.getByTestId("pf-loc-uz")).not.toBeChecked();
  await expect(page.getByTestId("pf-loc-uz")).toBeDisabled();
  await expect(page.getByTestId("pf-locales-locked")).toContainText("только вместе с контентом");
  await expect(page.getByTestId("pf-aud-teens")).toBeChecked();
  await expect(page.getByTestId("pf-aud-adults")).toBeChecked();
  await expect(page.getByTestId("pf-aud-kids")).not.toBeChecked();
  await shot(page, "s11-pair-drawer");
  await page.getByTestId("pf-aud-teens").uncheck();
  await page.getByTestId("pf-reason").fill("Пилот узбекского — только взрослые");
  await page.getByTestId("pair-save").click();
  await typeOtp(page, "stepup", TOTP);
  await expect(page.getByTestId("pair-drawer")).toHaveCount(0);
  expect(bff.calls("PUT", "/language-pairs/ru-uz").at(-1)!.body).toMatchObject({ pair_id: "ru-uz", target: "uz", course_id: "uz-core", ui_locales: ["ru"], audiences: ["adults"] });
  await expect(page.getByTestId("pair-aud-ru-uz")).toHaveText("Для: взрослые 18+");

  // the voice of uz: «сервер» — after the model is checked and warmed up (the warning says so)
  await page.getByTestId("lg-edit-uz").click();
  await expect(page.getByTestId("lf-voice-none")).toBeChecked();
  await page.getByTestId("lf-voice-server").check();
  await expect(page.getByTestId("lf-tts-voices")).toHaveValue("uz-UZ, uz-UZ-m");
  await expect(page.getByTestId("lf-voice-warn")).toContainText("TTS_UZ_ENABLED=true");
  await shot(page, "s11-lang-voice");
  await page.getByTestId("lang-save").click();
  await expect(page.getByTestId("lang-drawer")).toHaveCount(0);
  expect(bff.calls("PUT", "/languages/uz").at(-1)!.body).toMatchObject({ code: "uz", tts: { provider: "server", voices: ["uz-UZ", "uz-UZ-m"] } });
  await expect(page.getByTestId("lg-voice-uz")).toHaveText("Голос: сервер");
  await expect(page.getByTestId("pair-voice-ru-uz")).toHaveText("Голос: сервер");
  // and back to «нет» (К7): the field tts is null
  await page.getByTestId("lg-edit-uz").click();
  await page.getByTestId("lf-voice-none").check();
  await expect(page.getByTestId("lf-voice-off")).toBeVisible();
  await page.getByTestId("lang-save").click();
  await expect(page.getByTestId("lang-drawer")).toHaveCount(0);
  expect(bff.calls("PUT", "/languages/uz").at(-1)!.body).toMatchObject({ code: "uz", tts: null });
});

test("«Агенты»: the agents of Uzbek — drafts with the label «узбекский» and their golden cases; Chinese — as before", async ({ page }) => {
  await openAs(page, "methodist@tilhero.local", "#/agents");
  await expect(page.getByTestId("ag-registry")).toBeVisible();
  for (const id of ["teaching_coach_uz", "conversation_partner_uz", "independent_evaluator_uz"]) {
    await expect(page.getByTestId(`ag-lang-${id}`)).toHaveText("узбекский");
    await expect(page.getByTestId(`ag-row-${id}`)).toContainText("нет опубликованной");
  }
  await expect(page.getByTestId("ag-lang-conversation_partner_zh")).toHaveText("китайский");
  await expect(page.getByTestId("ag-lang-conversation_partner")).toHaveCount(0);
  await page.getByTestId("ag-open-conversation_partner_uz").click();
  await expect(page.getByTestId("ag-card")).toBeVisible();
  await expect(page.getByTestId("ag-lang")).toHaveText("узбекский");
  await page.getByTestId("agc-tab-cases").click();
  await expect(page.getByTestId("gc-list")).toContainText("Апостроф ASCII в ответе ученика");
  await expect(page.getByTestId("gc-list")).toContainText("Кириллица в ответе ученика");
  await shot(page, "s11-agent-uz");
});

test("English and Chinese editors are unchanged: tabs RU/UZ, no Uzbek live line, no bulk actions", async ({ page }) => {
  await openAs(page, "methodist@tilhero.local", "#/content/lessons/l-01-greetings");
  await expect(page.getByTestId("lesson-editor")).toHaveAttribute("data-target", "en");
  await expect(page.getByTestId("ws-lang-uz")).toBeVisible();
  await expect(page.getByTestId("ws-lang-only")).toHaveCount(0);
  await expect(page.getByTestId("uz-note")).toHaveCount(0);
  await expect(page.getByTestId("ws-bulk")).toHaveCount(0);
  await expect(page.getByTestId("le-word-0")).toHaveAttribute("lang", "en");
  await page.getByTestId("le-word-0").fill("don't");
  await expect(page.getByTestId("le-word-0-uz")).toHaveCount(0);
  await page.evaluate(() => (window.location.hash = "#/content/lessons/zh-l-a1-01-nihao"));
  await expect(page.getByTestId("lesson-editor")).toHaveAttribute("data-target", "zh");
  await expect(page.getByTestId("zh-note")).toBeVisible();
  await expect(page.getByTestId("uz-note")).toHaveCount(0);
  await expect(page.getByTestId("ws-lang-uz")).toBeVisible();
  await expect(page.getByTestId("le-word-py-0")).toHaveValue("nǐ hǎo");
});
