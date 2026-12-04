/**
 * Sprint 9 «Уровень и слова» on the mock admin-bff (AT-113, AT-114, AT-115):
 * - «Контент → Наборы слов»: a new set with the table of words (add, ids from the word, reorder), the client checks at
 *   the fields (count, example without the word, empty translations), creation → submit → review by another methodist
 *   → publication with step-up; a draft with problems: the catalog codes at the fields, the strict form of admin-bff
 *   (422 VALIDATION_ERROR at the word id), forms of irregular verbs; the preview of the set and the word card; the
 *   category / level filters of the list;
 * - «Сложность» of the lesson card for a period; lessons down — only the block shows the error;
 * - «Контроль диалогов → Проверки уровня»; the format of a short lesson session in the card;
 * - «Что нового»: the s9 illustrations and the routes «Все уроки» / «Наборы слов».
 */
import { expect, test, type Page } from "@playwright/test";
import { openAs, typeOtp } from "./helpers";
import { TOTP } from "./fixtures/data";
import { SID } from "./fixtures/ai-data";

test.describe.configure({ timeout: 120_000 });

const ws = (page: Page) => page.getByTestId("ws-word_set");

async function becomes(page: Page, bff: Awaited<ReturnType<typeof openAs>>, email: string, hash: string) {
  bff.switchTo(email);
  await page.goto(`/${hash}`);
  await page.reload();
  await expect(page.getByTestId("shell")).toBeVisible();
}

const COLORS: Array<[string, string, string, string, string, string]> = [
  ["red", "красный", "qizil", "The apple is red.", "Яблоко красное.", "Olma qizil."],
  ["blue", "синий", "koʻk", "The sky is blue.", "Небо синее.", "Osmon koʻk."],
  ["green", "зелёный", "yashil", "The grass is green.", "Трава зелёная.", "Oʻt yashil."],
  ["yellow", "жёлтый", "sariq", "The sun is yellow.", "Солнце жёлтое.", "Quyosh sariq."],
  ["white", "белый", "oq", "Snow is white.", "Снег белый.", "Qor oq."],
  ["black", "чёрный", "qora", "My cat is black.", "Моя кошка чёрная.", "Mushugim qora."],
  ["pink", "розовый", "pushti", "Her bag is pink.", "Её сумка розовая.", "Uning sumkasi pushti."],
  ["orange", "оранжевый", "toʻq sariq", "I like orange juice.", "Я люблю апельсиновый сок.", "Men apelsin sharbatini yoqtiraman."],
];

test("AT-113/114 a new word set: table of words, checks at the fields → create → submit → review by another methodist → publish (step-up)", async ({ page }) => {
  const bff = await openAs(page, "methodist@tilhero.local", "#/content/wordsets");
  await expect(page.getByTestId("list-word_set")).toContainText("ws-verbs-a0");
  await page.getByTestId("new-word_set").click();
  await expect(ws(page)).toHaveAttribute("data-status", "new");
  await page.getByTestId("ws-key").fill("ws-topic-colors-a0");
  await page.getByTestId("wse-title-ru").fill("Цвета");
  await page.getByTestId("wse-desc-ru").fill("Красный, синий, зелёный — цвета вокруг нас");
  // «Темы»: the part of speech is cleared, the topic is required
  await page.getByTestId("wse-category").selectOption("topic");
  await expect(page.getByTestId("wse-pos")).toHaveCount(0);
  await page.getByTestId("wse-topic").selectOption("colors");
  await page.getByTestId("wse-icon").selectOption("colors");
  // seven words — one with an example that misses its word
  for (let i = 0; i < 7; i++) {
    const [en, ru, , ex, exRu] = COLORS[i]!;
    await page.getByTestId("wse-add-word").click();
    await page.getByTestId(`wse-en-${i}`).fill(en);
    await page.getByTestId(`wse-pos-${i}`).selectOption("adjective");
    await page.getByTestId(`wse-gloss-${i}`).fill(ru);
    await page.getByTestId(`wse-ex-${i}`).fill(i === 2 ? "The grass is wet." : ex);
    await page.getByTestId(`wse-exgl-${i}`).fill(exRu);
  }
  // the id follows the English of a new word
  await expect(page.getByTestId("wse-id-1")).toHaveValue("blue");
  await expect(page.getByTestId("wse-noword-2")).toContainText("В примере нет слова");
  // the client check before saving: the count, the example, the empty UZ translations — each at its field
  await page.getByTestId("ws-validate").click();
  await expect(page.getByTestId("ws-issues")).toBeVisible();
  await expect(page.getByTestId("issue-WORDS_COUNT").first()).toContainText("Нужно 8–30 слов");
  await expect(page.getByTestId("issue-EXAMPLE_NO_WORD")).toContainText("Пример без слова");
  await page.getByTestId("go-payload.words[2].example_en").click();
  await expect(page.getByTestId("wse-ex-2")).toBeFocused();
  await expect(page.getByTestId("err-payload.words[2].example_en")).toBeVisible();
  await page.getByTestId("wse-ex-2").fill(COLORS[2]![3]);
  await expect(page.getByTestId("wse-noword-2")).toHaveCount(0);
  const [en7, ru7, , ex7, exRu7] = COLORS[7]!;
  await page.getByTestId("wse-add-word").click();
  await page.getByTestId("wse-en-7").fill(en7);
  await page.getByTestId("wse-pos-7").selectOption("adjective");
  await page.getByTestId("wse-gloss-7").fill(ru7);
  await page.getByTestId("wse-ex-7").fill(ex7);
  await page.getByTestId("wse-exgl-7").fill(exRu7);
  // UZ: the same table in the other language
  await page.getByTestId("ws-lang-uz").click();
  await page.getByTestId("wse-title-uz").fill("Ranglar");
  await page.getByTestId("wse-desc-uz").fill("Qizil, koʻk, yashil — atrofimizdagi ranglar");
  for (let i = 0; i < 8; i++) {
    await page.getByTestId(`wse-gloss-${i}`).fill(COLORS[i]![2]);
    await page.getByTestId(`wse-exgl-${i}`).fill(COLORS[i]![5]);
  }
  // reorder: «orange» up one step
  await page.getByTestId("wse-up-7").click();
  await expect(page.getByTestId("wse-en-6")).toHaveValue("orange");
  await page.getByTestId("ws-validate").click();
  await expect(page.getByTestId("ws-valid")).toBeVisible();
  await page.getByTestId("ws-save").click();
  await expect(ws(page)).toHaveAttribute("data-status", "draft");
  const created = bff.calls("POST", "/content/word_set").at(-1)!;
  expect(created.body).toMatchObject({
    payload: { set_id: "ws-topic-colors-a0", category: "topic", part_of_speech: null, topic: "colors", icon: "colors", level: "A0", course_id: "en-core" },
  });
  const words = (created.body as { payload: { words: Array<{ word_id: string; en: string }> } }).payload.words;
  expect(words.map((w) => w.word_id)).toEqual(["red", "blue", "green", "yellow", "white", "black", "orange", "pink"]);
  // the saved id of a word no longer follows its English (the key of learners' cards)
  await expect(page.getByTestId("wse-id-0")).toHaveAttribute("readonly", "");
  await page.getByTestId("ws-submit").click();
  await expect(ws(page)).toHaveAttribute("data-status", "in_review");
  // another methodist reviews (the author cannot)
  await becomes(page, bff, "methodist2@tilhero.local", "#/content/review");
  await page.getByTestId("rv-open-ws-topic-colors-a0").click();
  await expect(page.getByTestId("rv-diff")).toContainText("words[0].en");
  await page.getByTestId("rv-note").fill("Слова и примеры проверены, UZ вычитан");
  await page.getByTestId("rv-check-ru").check();
  await page.getByTestId("rv-check-uz").check();
  await page.getByTestId("rv-approve").click();
  await expect(page.getByTestId("review-queue")).toBeVisible();
  // publication with a fresh TOTP
  await page.evaluate(() => (window.location.hash = "#/content/wordsets/ws-topic-colors-a0"));
  await expect(ws(page)).toHaveAttribute("data-status", "approved");
  await page.getByTestId("ws-publish").click();
  await page.locator("#cmd-reason").fill("Набор «Цвета» для A0");
  await page.getByTestId("confirm-ok").click();
  await expect(page.getByTestId("stepup")).toBeVisible();
  await typeOtp(page, "stepup", TOTP);
  await expect(ws(page)).toHaveAttribute("data-status", "published");
  expect(bff.content.states("word_set", "ws-topic-colors-a0")).toEqual(["published"]);
  await expect(page.getByTestId("row-ws-topic-colors-a0")).toContainText("Темы · Цвета");
  await expect(page.getByTestId("row-ws-topic-colors-a0")).toContainText("8 слов");
});

test("AT-113 a draft with problems: catalog codes at the fields, the strict form of admin-bff at the word id, forms of irregular verbs; preview", async ({ page }) => {
  const bff = await openAs(page, "methodist@tilhero.local", "#/content/wordsets/ws-irregular-a1");
  await expect(ws(page)).toHaveAttribute("data-status", "draft");
  // F9-11: the row of the list shows the words of the draft (and refreshes after «Сохранить», the same version number)
  await expect(page.getByTestId("row-ws-irregular-a1")).toContainText("7 слов");
  await page.getByTestId("ws-validate").click();
  await expect(page.getByTestId("ws-issues")).toBeVisible();
  for (const code of ["WORDS_COUNT", "FORMS_INVALID", "EXAMPLE_NO_WORD", "LOCALE_MISSING"]) await expect(page.getByTestId(`issue-${code}`).first()).toBeVisible();
  // V2, V3 of «take»
  await page.getByTestId("go-payload.words[1].forms").click();
  await expect(page.getByTestId("wse-forms-1")).toBeFocused();
  await page.getByTestId("wse-forms-1").fill("took, taken");
  await page.getByTestId("wse-ex-2").fill("She made a cake.");
  // the empty UZ translation of «make»
  await page.getByTestId("go-payload.words[2].gloss.uz").click();
  await expect(page.getByTestId("wse-gloss-2")).toBeFocused();
  await page.getByTestId("wse-gloss-2").fill("qilmoq");
  await page.getByTestId("ws-lang-ru").click();
  // an eighth word with an id that breaks the form (admin-bff answers 422 VALIDATION_ERROR before the catalog)
  await page.getByTestId("wse-add-word").click();
  await page.getByTestId("wse-en-7").fill("get");
  await expect(page.getByTestId("wse-id-7")).toHaveValue("get");
  await page.getByTestId("wse-id-7").fill("get!");
  await page.getByTestId("wse-forms-7").fill("got, got");
  await page.getByTestId("wse-gloss-7").fill("получать");
  await page.getByTestId("wse-ex-7").fill("I got a letter.");
  await page.getByTestId("wse-exgl-7").fill("Я получил письмо.");
  await page.getByTestId("ws-save").click();
  await expect(page.getByTestId("issue-SCHEMA_INVALID")).toBeVisible();
  await expect(page.getByTestId("err-payload.words[7].word_id")).toBeVisible();
  await page.getByTestId("wse-id-7").fill("get");
  await page.getByTestId("ws-lang-uz").click();
  await page.getByTestId("wse-gloss-7").fill("olmoq");
  await page.getByTestId("wse-exgl-7").fill("Men xat oldim.");
  await page.getByTestId("ws-save").click();
  await expect(page.getByTestId("toasts")).toContainText("Сохранено: v1");
  await expect(page.getByTestId("row-ws-irregular-a1")).toContainText("8 слов");
  const put = bff.calls("PUT", "/content/word_set/ws-irregular-a1/versions/1").at(-1)!;
  expect(put.body).toMatchObject({ payload: { words: [{ word_id: "see" }, { word_id: "take", forms: ["took", "taken"] }, {}, {}, {}, {}, {}, { word_id: "get", forms: ["got", "got"] }] } });
  await page.getByTestId("ws-submit").click();
  await expect(ws(page)).toHaveAttribute("data-status", "in_review");
  // the preview: the set in «Словарь» and the word card as the Mini App draws them
  await page.getByTestId("ws-tab-preview").click();
  await expect(page.getByTestId("wse-pv-set")).toContainText("Неправильные глаголы");
  await expect(page.getByTestId("wse-pv-set")).toContainText("8 слов");
  await expect(page.getByTestId("wse-pv-card")).toContainText("Новое слово");
  await expect(page.getByTestId("wse-pv-en")).toHaveText("see");
  await expect(page.getByTestId("wse-pv-forms")).toContainText("saw · seen");
  await page.getByTestId("wse-pv-next").click();
  await expect(page.getByTestId("wse-pv-en")).toHaveText("take");
  await page.getByTestId("pv-lang").getByRole("button", { name: "UZ" }).click();
  await expect(page.getByTestId("wse-pv-card")).toContainText("Yangi soʻz");
  await expect(page.getByTestId("wse-pv-card")).toContainText("olmoq");
});

test("word sets list: category, level and status filters; analyst reads but does not edit", async ({ page }) => {
  await openAs(page, "methodist@tilhero.local", "#/content/wordsets");
  const rows = page.getByTestId("list-word_set").locator('[data-testid^="row-ws-"]');
  await expect(rows).toHaveCount(3);
  await expect(page.getByTestId("wse-cat-ws-verbs-a0")).toContainText("Части речи · глагол");
  await page.getByTestId("cat-word_set").selectOption("topic");
  await expect(rows).toHaveCount(1);
  await expect(page.getByTestId("row-ws-topic-food-a0")).toContainText("9 слов");
  await page.getByTestId("cat-word_set").selectOption("pos");
  await expect(rows).toHaveCount(2);
  await page.getByTestId("lv-word_set").selectOption("A1");
  await expect(rows).toHaveCount(1);
  await expect(page.getByTestId("row-ws-irregular-a1")).toBeVisible();
  await page.getByTestId("st-word_set").selectOption("published");
  await expect(page.getByTestId("wse-empty")).toBeVisible();

  await page.goto("/#/content/wordsets/ws-verbs-a0");
  await expect(ws(page)).toHaveAttribute("data-status", "published");
  await expect(page.getByTestId("ws-readonly")).toBeVisible();
  await expect(page.getByTestId("wse-add-word")).toHaveCount(0);
});

test("AT-114 «Сложность» of the lesson card: «Слишком сложно» with reasons and «Как вам урок?» for 7 / 30 / 90 days", async ({ page }) => {
  const bff = await openAs(page, "methodist@tilhero.local", "#/content/lessons/l-01-greetings");
  const block = page.getByTestId("dif-block");
  await expect(block).toContainText("Сложность для учеников");
  await expect(page.getByTestId("dif-too-hard-n")).toHaveText("9");
  await expect(page.getByTestId("dif-r-words")).toContainText("Слова 4");
  await expect(page.getByTestId("dif-r-none")).toContainText("Без причины 2");
  await expect(page.getByTestId("dif-rating")).toContainText("25 ответов");
  await expect(page.getByTestId("dif-ok")).toContainText("Нормально 14");
  await expect(page.getByTestId("dif-ok")).toContainText("56%");
  const call = bff.ai.qualityCalls.at(-1)!;
  expect(call.path).toBe("/lessons/l-01-greetings/difficulty");
  expect(Date.parse(call.to!) - Date.parse(call.from!)).toBe(30 * 86_400_000);
  await page.getByTestId("dif-period").getByRole("button", { name: "7 дней" }).click();
  await expect(page.getByTestId("dif-too-hard-n")).toHaveText("1");
  expect(Date.parse(bff.ai.qualityCalls.at(-1)!.to!) - Date.parse(bff.ai.qualityCalls.at(-1)!.from!)).toBe(7 * 86_400_000);
  // a lesson nobody rated yet
  await page.goto("/#/content/lessons/l-02-numbers");
  await expect(page.getByTestId("dif-empty")).toContainText("За период отзывов о сложности нет");
});

test("lessons does not answer: only the «Сложность» block shows the error, the lesson editor works", async ({ page }) => {
  await openAs(page, "methodist@tilhero.local", "#/content/lessons/l-01-greetings", { ai: { lessonsStatsDown: true } });
  await expect(page.getByTestId("dif-error")).toBeVisible();
  await expect(page.getByTestId("ws-lesson")).toHaveAttribute("data-status", "draft");
  await expect(page.getByTestId("lesson-editor")).toBeVisible();
});

test("AT-114 «Контроль диалогов» → «Проверки уровня»: per level and in total for the period", async ({ page }) => {
  const bff = await openAs(page, "qa@tilhero.local", "#/qa");
  await page.getByTestId("qa-tab-levels").click();
  await expect(page).toHaveURL(/#\/qa\/level-checks$/);
  const table = page.getByTestId("lvc-rows");
  await expect(page.getByTestId("lvc-A1")).toContainText("15");
  await expect(page.getByTestId("lvc-A1")).toContainText("50 %");
  await expect(page.getByTestId("lvc-A1")).toContainText("71,7 %");
  await expect(page.getByTestId("lvc-total")).toContainText("24");
  await expect(table.locator("tbody tr")).toHaveCount(3);
  const call = bff.ai.qualityCalls.at(-1)!;
  expect(call.path).toBe("/level-checks/stats");
  expect(call.from).toMatch(/T19:00:00\.000Z$/); // the start of a Tashkent day
  await page.getByTestId("lvc-from").fill(await page.getByTestId("lvc-to").inputValue());
  await expect(page.getByTestId("lvc-A0")).toHaveCount(0);
});

test("AT-105 the card of a short lesson session: format, part, easy mode, skips, repeats, «Слишком сложно», «Как вам урок?»", async ({ page }) => {
  await openAs(page, "qa@tilhero.local", `#/qa/sessions/${SID.s3}`);
  const f = page.getByTestId("qa-format");
  await expect(f).toHaveAttribute("data-format", "micro");
  await expect(page.getByTestId("lfm-format")).toHaveText("Короткий, 3 части");
  await expect(page.getByTestId("lfm-part")).toContainText("Фразы · 2 из 3");
  await expect(page.getByTestId("lfm-easy")).toContainText("включён с шага s4");
  await expect(page.getByTestId("lfm-skipped")).toContainText("s9");
  await expect(page.getByTestId("lfm-repeated")).toContainText("kw-2");
  await expect(page.getByTestId("lfm-too-hard")).toContainText("Слова");
  await expect(page.getByTestId("lfm-rating")).toContainText("Сложно");
  await expect(page.getByTestId("qa-step-s9")).toContainText("освоено — пропущено");
  await expect(page.getByTestId("qa-step-s10")).toContainText("повтор");
  await expect(page.getByTestId("qa-step-s4")).toContainText("лёгкий");
  // a session started before the short format — classic
  await page.evaluate((id) => (window.location.hash = `#/qa/sessions/${id}`), SID.s1);
  await expect(page.getByTestId("lfm-format")).toHaveText("Классический");
});

test("AT-115 «Что нового»: the s9 illustrations and the routes «Все уроки» / «Наборы слов» in the editor and the preview", async ({ page }) => {
  const bff = await openAs(page, "comms@tilhero.local", "#/news/whatsnew");
  await page.getByTestId("wn-open-2026.11").click();
  await expect(page.getByTestId("wn-editor")).toBeVisible();
  const picker = page.getByTestId("wn-ill");
  for (const key of ["s9-words", "s9-words-kids"]) {
    const thumb = picker.locator("label", { has: page.getByTestId(`wn-ill-${key}`) }).locator("img");
    await expect.poll(() => thumb.evaluate((img: HTMLImageElement) => img.complete && img.naturalWidth)).toBe(1200);
  }
  await picker.getByRole("radio", { name: "s9-words-kids" }).check({ force: true });
  await expect(page.getByTestId("wn-pv-art").locator("img")).toHaveAttribute("src", /s9-words-kids/);
  await page.getByTestId("wn-link-0").selectOption("all_lessons");
  await expect(page.getByTestId("wn-preview")).toContainText("→ Все уроки");
  await page.getByTestId("wn-link-1").selectOption("word_sets");
  await page.getByTestId("wn-pv-next").click();
  await expect(page.getByTestId("wn-preview")).toContainText("→ Наборы слов");
  await page.getByTestId("wn-save").click();
  await expect(page.getByText("Черновик 2026.11 сохранён")).toBeVisible();
  expect(bff.calls("PUT", /\/release-notes\//).at(-1)!.body).toMatchObject({ illustration: "s9-words-kids", items: [{ link: "all_lessons" }, { link: "word_sets" }] });
});
