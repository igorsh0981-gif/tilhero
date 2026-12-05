/**
 * Sprint 10 «Китайский язык» on the mock admin-bff (AT-126, AT-127; INTERNAL_API §9):
 * - a lesson of the course zh-core: pinyin next to every text of the target language, the split helper of examples,
 *   the catalog codes of the dry run at the fields (PINYIN_FORMAT, TOKENS_MISMATCH, ITEM_TYPE_NOT_ALLOWED) and the
 *   warning PINYIN_SUSPECT that does not block; client mirrors (HANZI_SCRIPT, PINYIN_MISMATCH); save → submit → review
 *   by another methodist → publication with step-up; the English lesson editor is unchanged;
 * - a word set of HSK 1: pinyin and split per word, PINYIN_MISSING / EXAMPLE_NO_WORD / TOKENS_MISSING at the fields, the
 *   id of a new word follows its pinyin, the preview with hanzi and pinyin; publication;
 * - a scenario of the pair ru-zh: voices zh-CN / zh-CN-m, the pinyin of lines;
 * - «Языки»: zh with the script Hans, the pair ru-zh for teens and adults (edit the audiences);
 * - «Агенты»: the agents *_zh — drafts with the label «китайский».
 */
import { expect, test, type Page } from "@playwright/test";
import { openAs, typeOtp } from "./helpers";
import { TOTP } from "./fixtures/data";

test.describe.configure({ timeout: 120_000 });

const ws = (page: Page, kind: string) => page.getByTestId(`ws-${kind}`);

async function becomes(page: Page, bff: Awaited<ReturnType<typeof openAs>>, email: string, hash: string) {
  bff.switchTo(email);
  await page.goto(`/${hash}`);
  await page.reload();
  await expect(page.getByTestId("shell")).toBeVisible();
}

async function reviewAndPublish(page: Page, bff: Awaited<ReturnType<typeof openAs>>, kind: string, key: string, tab: string) {
  await becomes(page, bff, "methodist2@tilhero.local", "#/content/review");
  await page.getByTestId(`rv-open-${key}`).click();
  await expect(page.getByTestId("rv-diff")).toBeVisible();
  // the reviewer's dry run: the warning is listed, it does not block
  await page.getByTestId("rv-validate").click();
  await expect(page.getByTestId("rv-issues")).toBeVisible();
  await page.getByTestId("rv-note").fill("Пиньинь и разбиение проверены, RU и UZ вычитаны");
  await page.getByTestId("rv-check-ru").check();
  await page.getByTestId("rv-check-uz").check();
  await page.getByTestId("rv-approve").click();
  await expect(page.getByTestId("review-queue")).toBeVisible();
  expect(bff.content.states(kind as never, key).at(-1)).toBe("approved");
  await page.evaluate((h) => (window.location.hash = h), `#/content/${tab}/${key}`);
  await expect(ws(page, kind)).toHaveAttribute("data-status", "approved");
  await page.getByTestId("ws-publish").click();
  await page.locator("#cmd-reason").fill("Китайский: HSK 1");
  await page.getByTestId("confirm-ok").click();
  await expect(page.getByTestId("stepup")).toBeVisible();
  await typeOtp(page, "stepup", TOTP);
  await expect(ws(page, kind)).toHaveAttribute("data-status", "published");
  expect(bff.content.states(kind as never, key).at(-1)).toBe("published");
}

test("AT-127 a Chinese lesson: pinyin and split, catalog codes and the warning at the fields → fix → submit → review → publish", async ({ page }) => {
  // the English lesson: no pinyin, no split, no target pill (unchanged)
  const bff = await openAs(page, "methodist@tilhero.local", "#/content/lessons/l-01-greetings");
  await expect(page.getByTestId("lesson-editor")).toHaveAttribute("data-target", "en");
  await expect(page.getByTestId("ws-target")).toHaveCount(0);
  await expect(page.getByTestId("le-word-py-0")).toHaveCount(0);
  await expect(page.getByTestId("le-word-0")).toHaveAttribute("lang", "en");

  await page.evaluate(() => (window.location.hash = "#/content/lessons/zh-l-a1-01-nihao"));
  await expect(ws(page, "lesson")).toHaveAttribute("data-status", "draft");
  // the target language comes from the pair of the course (zh-core → ru-zh → zh)
  await expect(page.getByTestId("lesson-editor")).toHaveAttribute("data-target", "zh");
  await expect(page.getByTestId("ws-target")).toContainText("китайский");
  await expect(page.getByTestId("zh-note")).toBeVisible();
  await expect(page.getByTestId("le-word-0")).toHaveAttribute("lang", "zh-Hans");
  await expect(page.getByTestId("le-word-py-0")).toHaveValue("nǐ hǎo");
  await expect(page.getByTestId("le-word-py-0")).toHaveAttribute("lang", "zh-Latn-pinyin");
  await expect(page.getByTestId("le-word-py-0-count")).toHaveText("слогов 2 · иероглифов 2");
  await expect(page.getByText("Слово или фраза (изучаемый язык)").first()).toBeVisible();
  // a free-input item is not offered for Chinese (the current one stays visible)
  await expect(page.getByTestId("le-item-type-0").locator('option[value="gap_fill"]')).toBeDisabled();

  // the dry run of the saved draft: the catalog codes at the fields and the warning apart
  await page.getByTestId("ws-validate").click();
  await expect(page.getByTestId("ws-issues")).toBeVisible();
  await expect(page.getByTestId("issue-PINYIN_FORMAT")).toContainText("без цифр тонов");
  await expect(page.getByTestId("issue-TOKENS_MISMATCH")).toContainText("Разбиение на слова не совпадает с текстом");
  await expect(page.getByTestId("issue-ITEM_TYPE_NOT_ALLOWED")).toContainText("только задания с выбором и порядком слов");
  await expect(page.getByTestId("ws-warnings")).toContainText("Предупреждения не блокируют");
  await expect(page.getByTestId("warning-PINYIN_SUSPECT")).toContainText("hāo");
  await expect(page.getByTestId("warn-payload.examples[1].pinyin")).toBeVisible();

  // 1) tone digits → tone marks
  await page.getByTestId("go-payload.key_words[1].pinyin").click();
  await expect(page.getByTestId("le-word-py-1")).toBeFocused();
  await expect(page.getByTestId("err-payload.key_words[1].pinyin")).toBeVisible();
  await page.getByTestId("le-word-py-1-marks").click();
  await expect(page.getByTestId("le-word-py-1")).toHaveValue("lǎoshī");
  await expect(page.getByTestId("le-word-py-1-count")).toHaveText("слогов 2 · иероглифов 2");

  // 2) the split: first by hanzi, then the words joined by deleting the spaces
  await expect(page.getByTestId("le-ex-tok-0-state")).toHaveAttribute("data-state", "bad");
  await page.getByTestId("le-ex-tok-0-auto").click();
  await expect(page.getByTestId("le-ex-tok-0")).toHaveValue("老 师 ， 您 好 ！");
  await page.getByTestId("le-ex-tok-0").fill("老师 ， 您好 ！");
  await expect(page.getByTestId("le-ex-tok-0-state")).toHaveAttribute("data-state", "ok");
  await expect(page.getByTestId("le-ex-tok-0-state")).toContainText("老师，您好！");

  // 3) the gap becomes word order, with the pinyin of each word
  await page.getByTestId("le-item-type-2").selectOption("order_words");
  await expect(page.getByTestId("le-item-type-2").locator('option[value="gap_fill"]')).toBeDisabled();
  await page.getByTestId("le-shuffled-2").fill("您好 老师");
  await page.getByTestId("le-order-2").fill("老师 您好");
  await page.getByTestId("le-word-py-2-0").fill("nín hǎo");
  await page.getByTestId("le-word-py-2-1").fill("lǎoshī");

  // the client mirrors: a Latin «word» of the target language and its syllables
  await page.getByTestId("le-word-3").fill("zaijian");
  await page.getByTestId("ws-validate").click();
  await expect(page.getByTestId("issue-HANZI_SCRIPT")).toBeVisible();
  await expect(page.getByTestId("issue-PINYIN_MISMATCH")).toBeVisible();
  await expect(page.getByTestId("err-payload.key_words[3].en")).toContainText("иероглифами");
  await page.getByTestId("le-word-3").fill("再见");
  await page.getByTestId("ws-validate").click();
  await expect(page.getByTestId("ws-valid")).toBeVisible();

  // save: the pinyin and the split go to the catalog as they are
  await page.getByTestId("ws-save").click();
  await expect(page.getByTestId("toasts")).toContainText("Сохранено");
  const put = bff.calls("PUT", "/content/lesson/zh-l-a1-01-nihao/versions/1").at(-1)!;
  expect(put.body).toMatchObject({
    payload: {
      key_words: [{ pinyin: "nǐ hǎo" }, { en: "老师", pinyin: "lǎoshī" }, {}, { en: "再见" }],
      examples: [{ tokens: ["老师", "，", "您好", "！"] }, { pinyin: "nǐ hāo!" }],
      control_items: [{}, {}, { type: "order_words", options: ["您好", "老师"], answer: ["老师", "您好"], options_pinyin: ["nín hǎo", "lǎoshī"] }],
    },
  });
  // the dry run (publication mode): only the localisation marks of the review are left; the warning stays and does
  // not block the submission
  await page.getByTestId("ws-validate").click();
  await expect(page.getByTestId("ws-issues").locator("li")).toHaveCount(2);
  await expect(page.getByTestId("issue-LOCALE_NOT_CHECKED")).toHaveCount(2);
  await expect(page.getByTestId("warning-PINYIN_SUSPECT")).toBeVisible();
  await expect(page.getByTestId("ws-submit")).toBeEnabled();
  await page.getByTestId("ws-submit").click();
  await expect(ws(page, "lesson")).toHaveAttribute("data-status", "in_review");
  await reviewAndPublish(page, bff, "lesson", "zh-l-a1-01-nihao", "lessons");
  // the learner preview: hanzi with pinyin
  await page.getByTestId("ws-tab-preview").click();
  await expect(page.getByTestId("lesson-pv-word-1")).toContainText("老师");
  await expect(page.getByTestId("lesson-pv-word-1")).toContainText("lǎoshī");
  await expect(page.getByTestId("lesson-pv-word-1").locator('[lang="zh-Hans"]')).toHaveText("老师");
});

test("AT-127 a Chinese word set: codes at the fields, the split helper, a new word's id follows its pinyin → publish; preview", async ({ page }) => {
  const bff = await openAs(page, "methodist@tilhero.local", "#/content/wordsets/zh-ws-hsk1-verbs");
  await expect(ws(page, "word_set")).toHaveAttribute("data-status", "draft");
  await expect(page.getByTestId("wse-editor")).toHaveAttribute("data-target", "zh");
  await expect(page.getByTestId("wse-en-0")).toHaveAttribute("lang", "zh-Hans");
  await expect(page.getByTestId("wse-py-0")).toHaveValue("xuéxí");
  await expect(page.getByTestId("wse-forms-0")).toHaveCount(0);
  // the example without its word is flagged at once (by substring)
  await expect(page.getByTestId("wse-noword-4")).toBeVisible();
  await expect(page.getByTestId("wse-noword-0")).toHaveCount(0);

  await page.getByTestId("ws-validate").click();
  await expect(page.getByTestId("ws-issues")).toBeVisible();
  for (const code of ["WORDS_COUNT", "PINYIN_MISSING", "EXAMPLE_NO_WORD", "TOKENS_MISSING"]) await expect(page.getByTestId(`issue-${code}`).first()).toBeVisible();
  await page.getByTestId("go-payload.words[2].pinyin").click();
  await expect(page.getByTestId("wse-py-2")).toBeFocused();
  await page.getByTestId("wse-py-2").fill("shuìjiào");
  // the saved id of a word does not follow its pinyin
  await expect(page.getByTestId("wse-id-2")).toHaveValue("shuijiao");
  await page.getByTestId("wse-ex-4").fill("我吃米饭。");
  await page.getByTestId("wse-expy-4").fill("wǒ chī mǐfàn.");
  await page.getByTestId("wse-tok-4").fill("我 吃 米饭 。");
  await expect(page.getByTestId("wse-tok-4-state")).toHaveAttribute("data-state", "ok");
  await expect(page.getByTestId("wse-noword-4")).toHaveCount(0);
  await page.getByTestId("wse-tok-6-auto").click();
  await expect(page.getByTestId("wse-tok-6")).toHaveValue("我 买 水 果 。");
  await page.getByTestId("wse-tok-6").fill("我 买 水果 。");
  // a new word: its id follows the pinyin without tones (说 shuō → shuo)
  await page.getByTestId("wse-add-word").click();
  await page.getByTestId("wse-en-7").fill("说");
  await page.getByTestId("wse-py-7").fill("shuō");
  await expect(page.getByTestId("wse-id-7")).toHaveValue("shuo");
  await page.getByTestId("wse-gloss-7").fill("говорить");
  await page.getByTestId("wse-ex-7").fill("我说汉语。");
  await page.getByTestId("wse-expy-7").fill("wǒ shuō Hànyǔ");
  await page.getByTestId("wse-tok-7").fill("我 说 汉语");
  await expect(page.getByTestId("wse-tok-7-state")).toHaveAttribute("data-state", "bad");
  await page.getByTestId("wse-exgl-7").fill("Я говорю по-китайски.");
  await page.getByTestId("ws-lang-uz").click();
  await page.getByTestId("wse-gloss-7").fill("gapirmoq");
  await page.getByTestId("wse-exgl-7").fill("Men xitoycha gapiraman.");
  // the client check: the split misses the full stop
  await page.getByTestId("ws-validate").click();
  await expect(page.getByTestId("issue-TOKENS_MISMATCH")).toBeVisible();
  await page.getByTestId("go-payload.words[7].example_tokens").click();
  await page.getByTestId("wse-tok-7").fill("我 说 汉语 。");
  await page.getByTestId("wse-ex-7").fill("我说汉语。");
  await page.getByTestId("wse-expy-7").fill("wǒ shuō Hànyǔ.");
  await page.getByTestId("ws-validate").click();
  await expect(page.getByTestId("ws-valid")).toBeVisible();
  await page.getByTestId("ws-save").click();
  await expect(page.getByTestId("toasts")).toContainText("Сохранено");
  const put = bff.calls("PUT", "/content/word_set/zh-ws-hsk1-verbs/versions/1").at(-1)!;
  const words = (put.body as { payload: { words: Array<Record<string, unknown>> } }).payload.words;
  expect(words).toHaveLength(8);
  expect(words[2]).toMatchObject({ word_id: "shuijiao", pinyin: "shuìjiào" });
  expect(words[7]).toMatchObject({ word_id: "shuo", en: "说", pinyin: "shuō", example_pinyin: "wǒ shuō Hànyǔ.", example_tokens: ["我", "说", "汉语", "。"], forms: [] });
  await page.getByTestId("ws-validate").click();
  await expect(page.getByTestId("ws-issues").locator("li")).toHaveCount(2);
  await expect(page.getByTestId("issue-LOCALE_NOT_CHECKED")).toHaveCount(2);
  await expect(page.getByTestId("ws-warnings")).toHaveCount(0);
  await page.getByTestId("ws-submit").click();
  await expect(ws(page, "word_set")).toHaveAttribute("data-status", "in_review");
  await reviewAndPublish(page, bff, "word_set", "zh-ws-hsk1-verbs", "wordsets");
  // the word card of the Mini App: hanzi with pinyin
  await page.getByTestId("ws-tab-preview").click();
  await expect(page.getByTestId("wse-pv-en").locator('[lang="zh-Hans"]')).toHaveText("学习");
  await expect(page.getByTestId("wse-pv-en")).toContainText("xuéxí");
  await expect(page.getByTestId("wse-pv-ex")).toContainText("wǒ xuéxí Hànyǔ.");
});

test("a scenario of the pair ru-zh: voices zh-CN / zh-CN-m, the pinyin of lines; back to ru-en — English voices", async ({ page }) => {
  await openAs(page, "methodist@tilhero.local", "#/content/scenarios");
  await page.getByTestId("new-scenario").click();
  await expect(page.getByTestId("scenario-editor")).toHaveAttribute("data-target", "en");
  await expect(page.getByTestId("se-voice-0")).toHaveValue("en-GB");
  await expect(page.getByTestId("se-line-py")).toHaveCount(0);
  await page.getByTestId("se-pair").selectOption("ru-zh");
  await expect(page.getByTestId("scenario-editor")).toHaveAttribute("data-target", "zh");
  await expect(page.getByTestId("se-voice-0")).toHaveValue("zh-CN");
  await expect(page.getByTestId("se-voice-0").locator("option")).toHaveText(["zh-CN", "zh-CN-m"]);
  await page.getByTestId("se-line").fill("你好！我是李老师。");
  await page.getByTestId("ws-validate").click();
  await expect(page.getByTestId("issue-PINYIN_MISSING").first()).toBeVisible();
  await expect(page.getByTestId("err-payload.nodes.start.line_pinyin")).toBeVisible();
  await page.getByTestId("se-line-py").fill("nǐ hǎo! wǒ shì Lǐ lǎoshī");
  await expect(page.getByTestId("se-line-py-count")).toHaveText("слогов 7 · иероглифов 7");
  await page.getByTestId("se-pair").selectOption("");
  await expect(page.getByTestId("se-voice-0")).toHaveValue("en-GB");
  await expect(page.getByTestId("se-line-py")).toHaveCount(0);
});

test("AT-127 «Языки»: zh with the script Hans; the pair ru-zh for teens and adults — edit the audiences; the English pair body unchanged", async ({ page }) => {
  const bff = await openAs(page, "admin@tilhero.local", "#/langs");
  await expect(page.getByTestId("lg-row-zh")).toContainText("Hans");
  await expect(page.getByTestId("lg-row-zh")).toContainText("zh-CN, zh-CN-m");
  await expect(page.getByTestId("pair-status-ru-zh")).toContainText("опубликована");
  await expect(page.getByTestId("pair-aud-ru-zh")).toHaveText("Для: подростки 14–17, взрослые 18+");
  await expect(page.getByTestId("pair-aud-ru-en")).toHaveCount(0);
  await page.getByTestId("pair-edit-ru-zh").click();
  await expect(page.getByTestId("pf-aud-teens")).toBeChecked();
  await expect(page.getByTestId("pf-aud-adults")).toBeChecked();
  await expect(page.getByTestId("pf-aud-kids")).not.toBeChecked();
  await page.getByTestId("pf-aud-teens").uncheck();
  await page.getByTestId("pf-reason").fill("Пилот китайского — только взрослые");
  await page.getByTestId("pair-save").click();
  await typeOtp(page, "stepup", TOTP);
  await expect(page.getByTestId("pair-drawer")).toHaveCount(0);
  expect(bff.calls("PUT", "/language-pairs/ru-zh").at(-1)!.body).toMatchObject({ pair_id: "ru-zh", target: "zh", course_id: "zh-core", audiences: ["adults"] });
  await expect(page.getByTestId("pair-aud-ru-zh")).toHaveText("Для: взрослые 18+");
  // the English pair: no audiences ticked — the field is not sent (as before)
  await page.getByTestId("pair-edit-ru-en").click();
  for (const a of ["kids", "teens", "adults"]) await expect(page.getByTestId(`pf-aud-${a}`)).not.toBeChecked();
  await page.getByTestId("pf-reason").fill("Проверка формы пары");
  await page.getByTestId("pair-save").click();
  await expect(page.getByTestId("pair-drawer")).toHaveCount(0);
  expect(bff.calls("PUT", "/language-pairs/ru-en").at(-1)!.body).not.toHaveProperty("audiences");
  // the language form offers the script Hans
  await page.getByTestId("lg-edit-zh").click();
  await expect(page.locator("#lf-script")).toHaveValue("Hans");
});

test("«Агенты»: the agents of Chinese — drafts with the label «китайский»; the card opens", async ({ page }) => {
  await openAs(page, "methodist@tilhero.local", "#/agents");
  await expect(page.getByTestId("ag-registry")).toBeVisible();
  for (const id of ["teaching_coach_zh", "conversation_partner_zh", "independent_evaluator_zh"]) {
    await expect(page.getByTestId(`ag-lang-${id}`)).toHaveText("китайский");
    await expect(page.getByTestId(`ag-row-${id}`)).toContainText("нет опубликованной");
  }
  await expect(page.getByTestId("ag-lang-conversation_partner")).toHaveCount(0);
  await page.getByTestId("ag-open-conversation_partner_zh").click();
  await expect(page.getByTestId("ag-card")).toBeVisible();
  await expect(page.getByTestId("ag-lang")).toHaveText("китайский");
});
