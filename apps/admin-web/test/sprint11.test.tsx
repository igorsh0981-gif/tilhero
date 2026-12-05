/**
 * Sprint 11 «Узбекский язык» in admin-web (INTERNAL_API §2, §3.3, §3.4, §10; AT-140, AT-141):
 * - the client mirrors call `@tilhero/contracts/uz` only — checked on the shared test vectors
 *   (packages/contracts/uz-text-cases.json, the same file as tilhero_common.uz and the contracts' own test);
 * - the checks of a course with the target uz with the catalog's paths and codes (UZ_SCRIPT, UZ_APOSTROPHE, the warnings
 *   UZ_SCRIPT_SUSPECT / UZ_APOSTROPHE_SUSPECT, EXAMPLE_NO_WORD with affixes and forms, VOICE_MISMATCH, FORMS_INVALID,
 *   CATEGORY_MISMATCH) on the catalog's Uzbek sample (services/catalog/tests/fixtures/uz_sample: no issue) and on broken
 *   copies; the content locales of a pair (К5): ru-uz — LOCALE_NOT_ALLOWED, no LOCALE_MISSING for UZ;
 * - «Привести апострофы» (canon: moʼjiza stays), «Очистить UZ», the steps of a short Uzbek lesson (К7, Уточнение 3);
 * - the editors: the live line under a text of the target language, the RU-only learner texts of ru-uz, the forms hint
 *   of a word set, the glossary entry of ru-uz; the agents *_uz; English and Chinese — unchanged.
 */
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { useState, type ReactNode } from "react";
import { afterEach, describe, expect, it } from "vitest";
import type { Permission, UiLang } from "@tilhero/contracts/admin";
import type { LessonPayload, Localized, ScenarioPayload, WordSetPayload } from "@tilhero/contracts/content";
import { apostropheIssues, canon, uzKey } from "@tilhero/contracts/uz";
import { I18nProvider } from "../src/i18n";
import { SessionCtx, type Session } from "../src/state/session";
import { ToastProvider } from "../src/ui/toasts";
import { EdCtx, LocField, TextField } from "../src/screens/content/fields";
import { byPath, localeIssues, missingByLang, notAllowedTexts, pairLocales, pairTarget, validateLesson, validatePayload, validateScenario, type Issue } from "../src/screens/content/model";
import { contains, formKey, normalizeForm, wordCount } from "../src/screens/content/text";
import { canonCount, canonPayload, clearLocale, targetTexts, UzChecks, uzState, uzWarnings } from "../src/screens/content/uz";
import { exactKeyword, groupsOf, uzLessonSteps } from "../src/screens/content/uzFields";
import { exampleHasWord, idFollows, uzFormsHint, wordIdBase, wordSetIssues } from "../src/screens/content/wordSets";
import { checkEntry, createBody, emptyForm, glossaryLocales, glossIssues, parseForms } from "../src/screens/content/glossary";
import { swapVoice } from "../src/screens/content/ScenarioEditor";
import { WordSetEditor, WordSetPreview } from "../src/screens/content/WordSetEditor";
import { LessonPreview } from "../src/screens/content/LessonEditor";
import { AGENT_IDS, agentLang, isZhAgent } from "../src/screens/ai/model";

afterEach(cleanup);

const ROOT = resolve(__dirname, "../../..");
const json = <T,>(path: string): T => JSON.parse(readFileSync(resolve(ROOT, path), "utf8")) as T;
const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v)) as T;
const codes = (xs: Array<{ path: string; code: string }>) => xs.map((x) => `${x.path} ${x.code}`);
const RU: readonly UiLang[] = ["ru"];

/* ---------------------------------------------------------------- shared test vectors (§2) */

interface Cases {
  canon: Array<{ in: string; out: string }>;
  apostrophe_issues: Array<{ in: string; errors: string[]; warnings: string[] }>;
  script_issue: Array<{ in: string; out: string | null }>;
  script_suspect: Array<{ in: string; out: string | null }>;
  contains_word: Array<{ text: string; word: string; forms: string[]; out: boolean }>;
}
const CASES = json<Cases>("packages/contracts/uz-text-cases.json");

describe("the mirrors call @tilhero/contracts/uz: the shared test vectors (uz-text-cases.json)", () => {
  const issuesOf = (text: string) => {
    const errors: string[] = [];
    const warnings: string[] = [];
    new UzChecks((_, c) => errors.push(c), (_, c) => warnings.push(c)).text("payload.x", text);
    return { errors, warnings };
  };

  it.each(CASES.canon.map((c) => [c.in, c.out]))("canon «%s» → «%s» (the button and canonPayload)", (input, out) => {
    expect(canon(input)).toBe(out);
    const lesson = { key_words: [{ en: input, gloss: { ru: "", uz: "" }, example_en: "" }], examples: [], control_items: [] } as unknown as LessonPayload;
    expect(canonPayload("lesson", lesson).key_words[0]!.en).toBe(out);
    // the live line offers the button exactly when canon changes the text
    expect(uzState(input)?.fixable ?? false).toBe(input.trim() !== "" && out !== input);
  });

  it.each(CASES.apostrophe_issues.map((c) => [c.in, c]))("apostrophes «%s» → UZ_APOSTROPHE / UZ_APOSTROPHE_SUSPECT", (input, c) => {
    const { errors, warnings } = issuesOf(input as string);
    const want = c as Cases["apostrophe_issues"][number];
    expect(errors.includes("UZ_APOSTROPHE")).toBe(want.errors.length > 0);
    expect(warnings.includes("UZ_APOSTROPHE_SUSPECT")).toBe(want.warnings.length > 0);
  });

  it.each(CASES.script_issue.map((c) => [c.in, c.out]))("script «%s» → %s (UZ_SCRIPT)", (input, out) => {
    expect(issuesOf(input as string).errors.includes("UZ_SCRIPT")).toBe(out != null && (input as string).trim() !== "");
  });

  it.each(CASES.script_suspect.map((c) => [c.in, c.out]))("suspect «%s» → %s (UZ_SCRIPT_SUSPECT)", (input, out) => {
    expect(issuesOf(input as string).warnings.includes("UZ_SCRIPT_SUSPECT")).toBe(out != null);
  });

  it.each(CASES.contains_word.map((c) => [c.word, c.text, c]))("the word «%s» in «%s» (EXAMPLE_NO_WORD of a lesson and a set)", (word, text, c) => {
    const want = (c as Cases["contains_word"][number]).out;
    const forms = (c as Cases["contains_word"][number]).forms;
    expect(exampleHasWord({ en: word as string, forms, example_en: text as string }, "uz")).toBe(want);
    const out: string[] = [];
    new UzChecks((_, code) => out.push(code)).exampleHasWord("payload.x", word as string, text as string, forms);
    expect(out.includes("EXAMPLE_NO_WORD")).toBe(!want && (text as string).trim() !== "" && formKey(word as string, "uz") !== "");
  });
});

/* ---------------------------------------------------------------- text.ts for uz (catalog domain/text.py) */

describe("text.ts with the target uz (catalog text.py)", () => {
  it("form key, «occurs» (exact words), word count (tez-tez is one word), normalised form (apostrophes by position)", () => {
    expect(formKey("Oʻzbekiston!", "uz")).toBe("oʻzbekiston");
    expect(formKey("O'zbek tili", "uz")).toBe(formKey("oʻzbek tili", "uz"));
    expect(contains("Men kitobni oʻqidim.", "kitobni", "uz")).toBe(true);
    expect(contains("Men kitobni oʻqidim.", "kitob", "uz")).toBe(false);
    expect(contains("Men o'qidim", "oʻqidim", "uz")).toBe(true);
    expect(wordCount("U tez-tez keladi.", "uz")).toBe(3);
    expect(normalizeForm("  Yo'q!  ", "uz")).toBe("yoʻq");
    expect(parseForms("yo'q\nYOʻQ\nsanʼat", "", "uz")).toEqual(["yoʻq", "sanʼat"]);
    // English and Chinese — unchanged
    expect(formKey("Excuse me, where…")).toBe("excuse me where");
    expect(wordCount("well-known word")).toBe(2);
    expect(contains("我是学生。", "学生", "zh")).toBe(true);
  });

  it("the pair of a payload without the reference: ru-uz → uz with RU-only content locales; ru-zh, ru-en — as before", () => {
    expect(pairTarget("ru-uz")).toBe("uz");
    expect(pairTarget("en-uz")).toBe("uz");
    expect(pairTarget("ru-zh")).toBe("zh");
    expect(pairTarget("ru-en")).toBe("en");
    expect(pairTarget("ru-kk")).toBe("en");
    expect(pairLocales("ru-uz")).toEqual(["ru"]);
    expect(pairLocales("ru-zh")).toEqual(["ru", "uz"]);
    expect(pairLocales(null)).toEqual(["ru", "uz"]);
  });
});

/* ---------------------------------------------------------------- the catalog's Uzbek sample — no issue */

const SAMPLE = "services/catalog/tests/fixtures/uz_sample";
const sampleLessons = json<LessonPayload[]>(`${SAMPLE}/lessons.json`);
const sampleScenarios = json<ScenarioPayload[]>(`${SAMPLE}/scenarios.json`);
const sampleSets = json<WordSetPayload[]>(`${SAMPLE}/word_sets.json`);
const UZ_CODES = new Set(["UZ_SCRIPT", "UZ_APOSTROPHE", "EXAMPLE_NO_WORD", "VOICE_MISMATCH", "FORMS_INVALID", "CATEGORY_MISMATCH", "LOCALE_NOT_ALLOWED", "LOCALE_MISSING", "LOCALE_SCRIPT", "ITEM_TYPE_NOT_ALLOWED", "HANZI_SCRIPT"]);
const uzOnly = (xs: Issue[]) => codes(xs.filter((x) => UZ_CODES.has(x.code)));

describe("the catalog's Uzbek sample (uz_sample) passes the client mirrors of ru-uz", () => {
  it("lessons, scenarios, word sets: no Uzbek issue, no locale issue (UZ empty — as it must be)", () => {
    expect(sampleLessons.length).toBeGreaterThan(0);
    // the forms of a key word come from the sets of the course (catalog word_forms): demoq — «U dedi.» by `dedi`
    const forms = new Map<string, string[]>();
    for (const set of sampleSets) for (const w of set.words) forms.set(uzKey(w.en), [...(forms.get(uzKey(w.en)) ?? []), ...w.forms]);
    const wordForms = (w: string) => forms.get(uzKey(w)) ?? [];
    for (const l of sampleLessons) expect(uzOnly(validateLesson(l, "uz", RU, wordForms)), l.lesson_id).toEqual([]);
    // without the forms of the sets — the short stem is not found; while they load — not judged
    const tov = sampleLessons.find((l) => l.key_words.some((k) => k.en === "demoq"));
    if (tov) {
      expect(uzOnly(validateLesson(tov, "uz", RU)).some((x) => x.endsWith("EXAMPLE_NO_WORD"))).toBe(true);
      expect(uzOnly(validateLesson(tov, "uz", RU, null))).toEqual([]);
    }
    for (const s of sampleScenarios) expect(uzOnly(validateScenario(s, "uz", RU)), s.scenario_id).toEqual([]);
    for (const w of sampleSets) expect(uzOnly(validatePayload("word_set", w, { lang: "uz", locales: RU })), w.set_id).toEqual([]);
  });

  it("the same sample with the locales RU and UZ (a pair that is not ru-uz) — every empty UZ is LOCALE_MISSING", () => {
    const l = sampleLessons[0]!;
    expect(validateLesson(l, "uz").some((x) => x.code === "LOCALE_MISSING" && x.path.endsWith(".uz"))).toBe(true);
    expect(missingByLang(l, RU).uz).toEqual([]);
    expect(missingByLang(l).uz.length).toBeGreaterThan(0);
  });

  it("«Привести апострофы» does not change the sample (it is in the canon)", () => {
    for (const l of sampleLessons) expect(canonCount("lesson", l), l.lesson_id).toBe(0);
    for (const s of sampleScenarios) expect(canonCount("scenario", s), s.scenario_id).toBe(0);
    for (const w of sampleSets) expect(canonCount("word_set", w), w.set_id).toBe(0);
  });
});

/* ---------------------------------------------------------------- broken copies: the catalog's paths and codes */

describe("an Uzbek lesson, scenario, set: the catalog's codes at its paths", () => {
  it("lesson: ASCII apostrophe, Cyrillic, ʻ in a wrong place, a key word missing from its example, a typed gap; UZ text — LOCALE_NOT_ALLOWED", () => {
    const l = clone(sampleLessons[0]!);
    l.key_words[0]!.en = "yo'q";
    l.key_words[1]!.example_en = "Бу китоб.";
    l.examples[0]!.en = "Saʻlom!";
    l.goal = { ru: l.goal.ru, uz: "Salomlashish" };
    l.control_items[0] = { ...l.control_items[0]!, type: "gap_fill", options: [], answer: ["o'n"] };
    const xs = validateLesson(l, "uz", RU);
    expect(codes(xs)).toEqual(
      expect.arrayContaining([
        "payload.goal.uz LOCALE_NOT_ALLOWED",
        "payload.key_words[0].en UZ_APOSTROPHE",
        "payload.key_words[1].example_en UZ_SCRIPT",
        "payload.examples[0].en UZ_APOSTROPHE",
        "payload.control_items[0].answer[0] UZ_APOSTROPHE",
      ]),
    );
    // all four item types are allowed for uz (К4)
    expect(xs.some((x) => x.code === "ITEM_TYPE_NOT_ALLOWED")).toBe(false);
    // the empty UZ of the rest is not a problem of ru-uz
    expect(xs.some((x) => x.code === "LOCALE_MISSING")).toBe(false);
    // a key word that is not in its example (even with affixes)
    const k = clone(sampleLessons[0]!);
    k.key_words[0]!.example_en = "Bugun havo yaxshi.";
    expect(codes(validateLesson(k, "uz", RU))).toContain("payload.key_words[0].example_en EXAMPLE_NO_WORD");
  });

  it("scenario: voices uz-UZ / uz-UZ-m (VOICE_MISMATCH otherwise), the name, lines and samples of the target language", () => {
    const s = clone(sampleScenarios[0]!);
    s.characters[0]!.voice = "en-GB";
    s.characters[0]!.name = "Дилноза";
    const start = s.nodes[s.start_node]!;
    start.line_en = "O'tiring!";
    if (start.transitions[0]) start.transitions[0].examples_en = ["Rahmat, o'tiraman"];
    const xs = codes(validateScenario(s, "uz", RU));
    expect(xs).toEqual(expect.arrayContaining(["payload.characters[0].voice VOICE_MISMATCH", "payload.characters[0].name UZ_SCRIPT", `payload.nodes.${s.start_node}.line_en UZ_APOSTROPHE`]));
    if (start.transitions[0]) expect(xs).toContain(`payload.nodes.${s.start_node}.transitions[0].examples_en[0] UZ_APOSTROPHE`);
  });

  it("word set: the word with affixes and forms, a bad form, the icon «irregular», the id without apostrophes", () => {
    const w = clone(sampleSets[0]!);
    w.icon = "irregular";
    w.words[0]!.forms = ["Ўғли"];
    w.words[1]!.example_en = "Ular uyda.";
    const xs = codes(wordSetIssues(w, "uz"));
    expect(xs).toEqual(expect.arrayContaining(["payload.icon CATEGORY_MISMATCH", "payload.words[0].forms[0] FORMS_INVALID", "payload.words[1].example_en EXAMPLE_NO_WORD"]));
    // the forms make the word found: oʻgʻil → oʻgʻli by the rules; demoq → dedi only with the form
    expect(exampleHasWord({ en: "oʻgʻil", forms: [], example_en: "Uning oʻgʻli bor." }, "uz")).toBe(true);
    expect(exampleHasWord({ en: "demoq", forms: [], example_en: "U salom dedi." }, "uz")).toBe(false);
    expect(exampleHasWord({ en: "demoq", forms: ["dedi"], example_en: "U salom dedi." }, "uz")).toBe(true);
    expect(uzFormsHint({ en: "demoq", forms: [], example_en: "U salom dedi.", part_of_speech: "verb" })).toBe("short_stem");
    expect(uzFormsHint({ en: "qiz", forms: [], example_en: "Ularning farzandi bor.", part_of_speech: "noun" })).toBe("not_found");
    expect(uzFormsHint({ en: "oʻgʻil", forms: [], example_en: "Uning oʻgʻli bor.", part_of_speech: "noun" })).toBeNull();
    expect(wordIdBase("oʻgʻil", "uz")).toBe("ogil");
    expect(wordIdBase("sanʼat", "uz")).toBe("sanat");
    expect(idFollows("ogil", "oʻgʻil", "uz")).toBe(true);
    // English sets: the icon «irregular» is fine, ids as before
    expect(wordIdBase("Ice Cream!")).toBe("ice-cream");
  });

  it("warnings: c not in ch, w, ʼ after o/g — never errors; moʼjiza is an exception", () => {
    const l = clone(sampleLessons[0]!);
    l.examples[0]!.en = "Bu moʼjiza!";
    l.examples[1]!.en = "Toʼgʻri, Wi-Fi bor.";
    const ws = codes(uzWarnings("lesson", l));
    expect(ws).toEqual(["payload.examples[1].en UZ_SCRIPT_SUSPECT", "payload.examples[1].en UZ_APOSTROPHE_SUSPECT"]);
    expect(validateLesson(l, "uz", RU).some((x) => x.code.endsWith("_SUSPECT"))).toBe(false);
    // canon keeps the explicit tutuk of moʼjiza and of toʼgʻri (the warning is the methodist's call)
    expect(canon("Bu moʼjiza!")).toBe("Bu moʼjiza!");
    expect(apostropheIssues("Bu moʼjiza!").warnings).toEqual([]);
  });

  it("English and Chinese payloads give the same issues as before (no uz code)", () => {
    const en = { ...clone(sampleLessons[0]!), key_words: [{ en: "hello", gloss: { ru: "привет", uz: "salom" }, example_en: "Hello, Tom!" }] };
    expect(validateLesson(en as LessonPayload).some((x) => x.code.startsWith("UZ_") || x.code === "LOCALE_NOT_ALLOWED")).toBe(false);
    expect(localeIssues({ title: { ru: "a", uz: "b" } })).toEqual([]);
    expect(codes(localeIssues({ title: { ru: "a", uz: "" } }))).toEqual(["payload.title.uz LOCALE_MISSING"]);
    expect(codes(localeIssues({ title: { ru: "a", uz: "b" } }, RU))).toEqual(["payload.title.uz LOCALE_NOT_ALLOWED"]);
  });
});

/* ---------------------------------------------------------------- bulk actions, steps, voices */

describe("«Привести апострофы» for the payload, «Очистить UZ», the voices of a scenario", () => {
  it("canonPayload: every text of the target language (words, examples, items, answers; lines, samples, names; words, forms, examples), RU untouched", () => {
    const l = clone(sampleLessons[0]!);
    l.key_words[0]!.en = "yo'q";
    l.control_items[0] = { ...l.control_items[0]!, prompt_en: "O'n ___", options: [], type: "gap_fill", answer: ["bir", "o'n bir"] };
    l.title = { ru: "Урок 'о'", uz: "" };
    expect(canonCount("lesson", l)).toBe(3);
    const fixed = canonPayload("lesson", l);
    expect(fixed.key_words[0]!.en).toBe("yoʻq");
    expect(fixed.control_items[0]!.prompt_en).toBe("Oʻn ___");
    expect(fixed.control_items[0]!.answer).toEqual(["bir", "oʻn bir"]);
    expect(fixed.title.ru).toBe("Урок 'о'");
    expect(canonCount("lesson", fixed)).toBe(0);
    expect(targetTexts("word_set", sampleSets[0]!, true).some((x) => x.path.includes(".forms["))).toBe(sampleSets[0]!.words.some((w) => w.forms.length > 0));
  });

  it("clearLocale empties every UZ (К5), notAllowedTexts lists them", () => {
    const p = { title: { ru: "А", uz: "A" }, stages: [{ instructions: { ru: "Б", uz: "" } }, { instructions: { ru: "В", uz: "V" } }] };
    expect(notAllowedTexts(p, RU)).toEqual(["payload.title.uz", "payload.stages[1].instructions.uz"]);
    expect(notAllowedTexts(p)).toEqual([]);
    expect(notAllowedTexts(clearLocale(p, "uz"), RU)).toEqual([]);
    expect(clearLocale(p, "uz").title).toEqual({ ru: "А", uz: "" });
  });

  it("the voice keeps its index when the pair changes: en-GB ↔ zh-CN ↔ uz-UZ, en-US ↔ zh-CN-m ↔ uz-UZ-m", () => {
    expect(swapVoice("en-GB", "uz")).toBe("uz-UZ");
    expect(swapVoice("en-US", "uz")).toBe("uz-UZ-m");
    expect(swapVoice("zh-CN-m", "uz")).toBe("uz-UZ-m");
    expect(swapVoice("uz-UZ-m", "en")).toBe("en-US");
    expect(swapVoice("uz-UZ", "zh")).toBe("zh-CN");
    expect(swapVoice("uz-UZ", "uz")).toBe("uz-UZ");
    expect(swapVoice("xx", "uz")).toBe("uz-UZ");
  });
});

describe("the steps of a short Uzbek lesson (lessons micro.py, plan.lang uz)", () => {
  const lesson = (examples: string[]): LessonPayload =>
    ({
      key_words: ["salom", "rahmat", "ha", "yoʻq", "kechirasiz"].map((en) => ({ en, gloss: { ru: en, uz: "" }, example_en: "" })),
      examples: examples.map((en) => ({ en, gloss: { ru: "-", uz: "" } })),
      control_items: [{ item_id: "c1", type: "gap_fill", prompt_en: "___", options: [], answer: ["ha"] }],
      scenario_id: "uz-sc-1",
    }) as unknown as LessonPayload;

  it("groups of 3–4 words; «на слух» only with the server voice (К7)", () => {
    expect(groupsOf(10)).toEqual([[0, 1, 2, 3], [4, 5, 6], [7, 8, 9]]);
    expect(groupsOf(5)).toEqual([[0, 1, 2], [3, 4]]);
    const silent = uzLessonSteps(lesson([]), false);
    expect(silent.filter((s) => s.kind === "listen_choice")).toEqual([]);
    expect(silent.filter((s) => s.part === "words").map((s) => s.kind)).toEqual(["word_intro", "meaning_choice", "en_choice", "meaning_choice", "word_intro", "en_choice", "meaning_choice", "match_pairs"]);
    expect(uzLessonSteps(lesson([]), true).some((s) => s.kind === "listen_choice")).toBe(true);
  });

  it("a gap only by the exact word of the example (Уточнение 3): kitobni goes to the assembly; the last phrase — its meaning", () => {
    expect(exactKeyword("Ha, men Azizman.", [{ en: "salom" }, { en: "ha" }])).toBe(1);
    expect(exactKeyword("Yo'q, rahmat.", [{ en: "yo'q" }])).toBe(0);
    // oʻn is not on (the boundary takes ʻ)
    expect(exactKeyword("Oʻn bir.", [{ en: "on" }])).toBeNull();
    const steps = uzLessonSteps(lesson(["Salom, Dilnoza! Qalaysiz?", "Ha, men Azizman.", "Men kitobni oʻqidim bugun ertalab.", "Kechirasiz."]), false);
    const phrases = steps.filter((s) => s.part === "phrases").map((s) => `${s.kind}:${s.text}`);
    expect(phrases).toEqual(["tip:", "assemble:Salom, Dilnoza! Qalaysiz?", "gap_fill:ha", "assemble:Men kitobni oʻqidim bugun ertalab.", "gap_fill:kechirasiz", "meaning_choice:Kechirasiz."]);
    expect(steps.filter((s) => s.part === "dialogue").map((s) => s.kind)).toEqual(["roleplay", "control", "summary"]);
  });
});

/* ---------------------------------------------------------------- glossary of ru-uz (К5) */

describe("a glossary entry of ru-uz: RU only; an English pair — an empty UZ is required", () => {
  it("glossIssues / checkEntry by the content locales; the body sends an empty UZ", () => {
    expect(glossaryLocales("uz")).toEqual(["ru"]);
    expect(glossIssues("книга", "", ["ru"])).toEqual([]);
    expect(glossIssues("книга", "kitob", ["ru"])).toEqual([{ field: "uz", code: "not_allowed" }]);
    expect(glossIssues("книга", "")).toEqual([{ field: "uz", code: "required" }]);
    const f = { ...emptyForm(), lemma: "kitob", forms: "kitob\nkitobni", ru: "книга" };
    expect(checkEntry(f, "uz")).toEqual([]);
    expect(createBody("ru-uz", f, "uz").gloss).toEqual({ ru: "книга", uz: "" });
    expect(checkEntry({ ...f, lemma: "yo'q" }, "uz")).toEqual([{ field: "lemma", code: "uz_text" }]);
    expect(checkEntry({ ...f, example_en: "Бу китоб" }, "uz")).toEqual([{ field: "example_en", code: "uz_text" }]);
    expect(checkEntry({ ...f, lemma: "book", forms: "book" }, "en")).toEqual([{ field: "uz", code: "required" }]);
  });
});

/* ---------------------------------------------------------------- editors */

const session = (perms: Permission[]): Session => {
  const set = new Set(perms);
  return { me: null, can: (p) => set.has(p), canAny: (ps) => ps.some((p) => set.has(p)), refreshMe: async () => null, setMe: () => undefined, signOut: async () => undefined, reloadTheme: async () => undefined, themeVersion: null, adminLayout: null };
};
const ui = (node: ReactNode) =>
  render(
    <I18nProvider initial="ru">
      <SessionCtx.Provider value={session(["content.read", "content.edit"])}>
        <ToastProvider>{node}</ToastProvider>
      </SessionCtx.Provider>
    </I18nProvider>,
  );

function Learn({ start, target = "uz" }: { start: string; target?: "uz" | "en" | "zh" }) {
  const [v, setV] = useState(start);
  return (
    <EdCtx.Provider value={{ lang: "ru", editable: true, issues: {}, tried: false, target }}>
      <TextField path="payload.key_words[0].en" label="Слово" value={v} learn lang="uz-Latn" onChange={setV} testId="w" />
    </EdCtx.Provider>
  );
}

describe("the live line of a text of the target language", () => {
  it("as typed: ASCII apostrophe → the error and «Привести апострофы» → the canon; Cyrillic → the error, no button", () => {
    ui(<Learn start="yo'q" />);
    const input = screen.getByTestId("w");
    expect(input).toHaveAttribute("lang", "uz-Latn");
    expect(input).toHaveAttribute("spellcheck", "false");
    expect(screen.getByTestId("w-uz")).toHaveAttribute("data-state", "bad");
    expect(screen.getByTestId("w-uz")).toHaveTextContent("Апостроф не по канону");
    expect(input.getAttribute("aria-describedby")).toContain(screen.getByTestId("w-uz").id);
    fireEvent.click(screen.getByTestId("w-uz-canon"));
    expect(input).toHaveValue("yoʻq");
    expect(screen.queryByTestId("w-uz")).toBeNull();
    fireEvent.change(input, { target: { value: "Салом" } });
    expect(screen.getByTestId("w-uz")).toHaveTextContent("Кириллица");
    expect(screen.queryByTestId("w-uz-canon")).toBeNull();
    fireEvent.change(input, { target: { value: "Toʼgʻri, Wi-Fi" } });
    expect(screen.getByTestId("w-uz")).toHaveAttribute("data-state", "warn");
  });

  it("English and Chinese texts have no live line", () => {
    ui(<Learn start="don't" target="en" />);
    expect(screen.queryByTestId("w-uz")).toBeNull();
    cleanup();
    ui(<Learn start="o'n" target="zh" />);
    expect(screen.queryByTestId("w-uz")).toBeNull();
  });
});

function Loc({ start, locales }: { start: Localized; locales?: readonly UiLang[] }) {
  const [v, setV] = useState(start);
  return (
    <EdCtx.Provider value={{ lang: "ru", editable: true, issues: {}, tried: true, target: "uz", locales }}>
      <LocField path="payload.title" label="Название" value={v} onChange={setV} testId="t" />
      <output data-testid="v">{JSON.stringify(v)}</output>
    </EdCtx.Provider>
  );
}

describe("a learner text of ru-uz (К5)", () => {
  it("a UZ text left over: LOCALE_NOT_ALLOWED under the RU field and «Очистить UZ»; no UZ reference", () => {
    ui(<Loc start={{ ru: "Привет", uz: "Salom" }} locales={["ru"]} />);
    expect(screen.getByTestId("t-uz-banned")).toHaveTextContent("только на русском");
    fireEvent.click(screen.getByTestId("t-uz-clear"));
    expect(screen.getByTestId("v")).toHaveTextContent('{"ru":"Привет","uz":""}');
    expect(screen.queryByTestId("t-uz-banned")).toBeNull();
  });

  it("an English pair: the UZ reference as before, no banner", () => {
    ui(<Loc start={{ ru: "Привет", uz: "Salom" }} />);
    expect(screen.queryByTestId("t-uz-banned")).toBeNull();
    expect(screen.getByText("Salom")).toBeInTheDocument();
  });
});

function SetEd({ start }: { start: WordSetPayload }) {
  const [p, setP] = useState(start);
  const issues = byPath(validatePayload("word_set", p, { lang: "uz", locales: ["ru"] }));
  return (
    <EdCtx.Provider value={{ lang: "ru", editable: true, issues, tried: true, target: "uz", locales: ["ru"] }}>
      <WordSetEditor payload={p} set={(fn) => setP(fn)} ver={null} isNew dirty focus={null} goTo={() => undefined} onVersion={() => undefined} onIssues={() => undefined} />
      <output data-testid="payload">{JSON.stringify(p)}</output>
    </EdCtx.Provider>
  );
}

describe("the word table of an Uzbek set", () => {
  const set = (): WordSetPayload => ({
    set_id: "uz-ws-x",
    course_id: "uz-core",
    title: { ru: "Глаголы", uz: "" },
    description: { ru: "", uz: "" },
    category: "pos",
    part_of_speech: "verb",
    topic: null,
    level: "A1",
    audience: ["teens", "adults"],
    icon: "verb",
    order: 1,
    words: [{ word_id: "demoq", en: "demoq", part_of_speech: "verb", forms: [], gloss: { ru: "сказать", uz: "" }, example_en: "U salom dedi.", example_gloss: { ru: "Он поздоровался.", uz: "" } }],
  });

  it("the banner, the live line of the word, the forms hint and the forms that find the word; a new word's id follows it", () => {
    ui(<SetEd start={set()} />);
    expect(screen.getByTestId("uz-note")).toHaveTextContent("узбекский");
    expect(screen.getByTestId("wse-forms-0-hint")).toHaveTextContent("Короткая основа");
    expect(screen.getByTestId("wse-noword-0")).toBeInTheDocument();
    fireEvent.change(screen.getByTestId("wse-forms-0"), { target: { value: "dedi, deyman" } });
    expect(screen.queryByTestId("wse-noword-0")).toBeNull();
    expect(screen.queryByTestId("wse-forms-0-hint")).toBeNull();
    fireEvent.click(screen.getByTestId("wse-add-word"));
    fireEvent.change(screen.getByTestId("wse-en-1"), { target: { value: "o'qimoq" } });
    expect(screen.getByTestId("wse-en-1-uz")).toHaveTextContent("Апостроф не по канону");
    fireEvent.click(screen.getByTestId("wse-en-1-uz-canon"));
    expect(screen.getByTestId("wse-en-1")).toHaveValue("oʻqimoq");
    expect(screen.getByTestId("wse-id-1")).toHaveValue("oqimoq");
    // ru-uz: the translation cell is RU only, no UZ reference
    expect(within(screen.getByTestId("wse-word-0")).queryByText(/^UZ$/)).toBeNull();
  });

  it("the preview of ru-uz: the RU translation in the UZ interface too (lang=ru), the Uzbek word in uz-Latn", () => {
    ui(<WordSetPreview payload={set()} target="uz" locales={["ru"]} />);
    expect(screen.getByTestId("wse-pv-en")).toHaveAttribute("lang", "uz-Latn");
    fireEvent.click(screen.getByRole("button", { name: /UZ/ }));
    const gloss = within(screen.getByTestId("wse-pv-card")).getByText("сказать");
    expect(gloss).toHaveAttribute("lang", "ru");
  });
});

describe("the preview of an Uzbek lesson", () => {
  it("RU texts in the UZ interface, the steps of the short lesson", () => {
    const l = clone(sampleLessons[0]!);
    ui(<LessonPreview payload={l} target="uz" locales={["ru"]} />);
    expect(screen.getByTestId("uz-steps")).toBeInTheDocument();
    expect(screen.getAllByTestId("uz-step-word_intro").length).toBeGreaterThan(0);
    expect(screen.queryAllByTestId("uz-step-listen_choice")).toHaveLength(0);
    fireEvent.click(screen.getByTestId("uz-steps-voice"));
    expect(screen.getAllByTestId("uz-step-listen_choice").length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: /UZ/ }));
    expect(within(screen.getByTestId("lesson-pv-card")).getByText(l.title.ru)).toHaveAttribute("lang", "ru");
  });
});

/* ---------------------------------------------------------------- agents */

describe("the agents of the Uzbek course (sprint 11, stream E)", () => {
  it("23 agents; *_uz are marked «узбекский», *_zh stay «китайский»", () => {
    expect(AGENT_IDS.filter((id) => agentLang(id) === "uz")).toEqual(["teaching_coach_uz", "conversation_partner_uz", "independent_evaluator_uz"]);
    expect(AGENT_IDS.filter(isZhAgent)).toEqual(["teaching_coach_zh", "conversation_partner_zh", "independent_evaluator_zh"]);
    expect(agentLang("conversation_partner")).toBeNull();
  });
});
