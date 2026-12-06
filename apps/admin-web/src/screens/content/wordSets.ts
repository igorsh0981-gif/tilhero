/**
 * Word sets (sprint 9, content.ts WordSetPayload, INTERNAL_API §1.1, AT-113): the fixed lists of the format, the client
 * checks that mirror the catalog business rules (services/catalog domain/validation.py `_Checker.word_set`, the same
 * paths and codes — WORDS_COUNT, WORD_DUPLICATE, EXAMPLE_NO_WORD, CATEGORY_MISMATCH, POS_MISMATCH, FORMS_INVALID,
 * TEXT_TOO_LONG, LOCALE_SCRIPT, KIDS_CONTENT, VALUE_REQUIRED) for the live highlighting, and the helpers of the editor
 * (stable word ids, a new word, the list meta of a set). The catalog stays the authority: its 422 CONTENT_INVALID
 * replaces these issues on save / validate / submit / publish. The RU/UZ translations are checked by model.ts
 * localeIssues (LOCALE_MISSING / LOCALE_SCRIPT) together with every other kind.
 *
 * Sprint 10 (Chinese, INTERNAL_API §1.3): a set of a course with the target language zh — the word and the example are
 * hanzi with their pinyin (HANZI_SCRIPT, PINYIN_*), the example has its split into words (TOKENS_*), the word is found
 * in the example by substring, a Chinese word has no forms (FORMS_INVALID), the icon «irregular» is not for Chinese
 * (CATEGORY_MISMATCH); LOCALE_SCRIPT of the target language is replaced by HANZI_SCRIPT. The id of a new word follows
 * its pinyin (学习 xuéxí → «xuexi», as the seed). English sets — unchanged.
 *
 * Sprint 11 (Uzbek, INTERNAL_API §3.4, §12.3): a set of a course with the target language uz — the word, its forms and
 * the example are Uzbek Latin in the canon of apostrophes (UZ_SCRIPT, UZ_APOSTROPHE via uz.ts / `@tilhero/contracts/uz`;
 * a bad form — FORMS_INVALID), the word is found in its example with its affixes and forms (`containsWord`, К3: kitob →
 * kitobni; forms only for the stems the rules miss — short verb stems, alternations: oʻgʻil → oʻgʻli, demoq → dedi),
 * the icon «irregular» is not for Uzbek (CATEGORY_MISMATCH). The id of a new word: ASCII without apostrophes
 * (oʻgʻil → «ogil», as the seed).
 */
import type { AudienceSegment, PartOfSpeech, TopicCode, WordSetCategory, WordSetIcon, WordSetPayload, WordSetWord, WordTopicExtra } from "@tilhero/contracts/content";
import type { Issue } from "./model";
import { containsWord, MIN_STEM } from "@tilhero/contracts/uz";
import { contains, formKey, splitAlternatives, type TargetLang } from "./text";
import { UzChecks } from "./uz";
import { ZhChecks } from "./zh";

export { splitAlternatives };

/** Limits of the catalog: the schema caps (60 words, 8 forms) are soft, the business rules below are the real ones. */
export const WORD_SET = {
  wordsMin: 8,
  wordsMax: 30,
  formsMax: 4,
  enMax: 60,
  exampleMax: 160,
  titleMax: 40,
  descriptionMax: 160,
  glossMax: 80,
  exampleGlossMax: 200,
  orderMax: 999,
} as const;
export const WORD_SET_CATEGORIES: readonly WordSetCategory[] = ["pos", "topic"];
export const WORD_TOPIC_EXTRAS: readonly WordTopicExtra[] = ["numbers", "colors", "family", "body", "clothes", "house", "city", "weather", "time", "feelings", "sport", "school"];
export const WORD_SET_ICONS: readonly WordSetIcon[] = [
  "verb", "irregular", "adjective", "preposition", "adverb", "pronoun", "numbers", "colors", "family", "body", "clothes", "food", "house", "weather", "time", "feelings", "city", "work", "sport", "travel", "health", "shopping", "school",
];
/** Topics a children's set may not have (the stop list of scenarios and media). */
export const KIDS_STOP_TOPICS: readonly string[] = ["work", "interview"];
/** The set of irregular verbs: every word has exactly [V2, V3]. */
export const IRREGULAR_ICON: WordSetIcon = "irregular";

const ID_RE = /^[a-z0-9][a-z0-9._-]{1,63}$/;
const CYRILLIC = /[\u0400-\u04ff]/;
// eslint-disable-next-line no-control-regex
const CONTROL_RE = /[\u0000-\u001f\u007f-\u009f\u061c\u200b-\u200f\u2028-\u202e\u2060-\u2064\u2066-\u2069\ufeff]/;

/** The word (or one of its alternatives, or a form) occurs in the example by word boundaries, case ignored;
 *  zh — by substring (a Chinese word has no forms). */
export function exampleHasWord(w: Pick<WordSetWord, "en" | "forms" | "example_en">, lang: TargetLang = "en"): boolean {
  if (lang === "zh") return splitAlternatives(w.en).some((v) => !!formKey(v, "zh") && contains(w.example_en, v, "zh"));
  if (lang === "uz") return containsWord(w.example_en, w.en, w.forms);
  return [...splitAlternatives(w.en), ...w.forms].some((v) => !!formKey(v) && contains(w.example_en, v));
}

/** «went, gone» / «went / gone» → ["went", "gone"] (forms of a word in the table). */
export const splitForms = (s: string): string[] =>
  s
    .split(/[,;/]/)
    .map((x) => x.trim())
    .filter(Boolean);

/** The id an English word suggests (before de-duplication): «Ice Cream!» → «ice-cream», «» → «word», «I» → «w-i».
 *  zh (sprint 10) — from the pinyin, without tones, spaces and apostrophes, as the seed: «bú kèqi» → «bukeqi»,
 *  «nǚ'ér» → «nuer». */
export function wordIdBase(en: string, lang: TargetLang = "en"): string {
  // sprint 11: uz — apostrophes dropped (oʻgʻil → ogil, sanʼat → sanat), as the seed (INTERNAL_API §12.1)
  const src = lang === "zh" ? en.normalize("NFKD").replace(/\p{M}/gu, "").replace(/[\s'’]+/g, "") : lang === "uz" ? en.replace(/['‘’`´ʻʼ]/g, "") : en;
  const base = src
    .normalize("NFKD")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 56);
  if (!base) return "word";
  return base.length < 2 ? `w-${base}` : base;
}

/** A stable id of a new word from its English: «ice cream» → «ice-cream», taken → «ice-cream-2». Never renumbered. */
export function wordIdFor(en: string, taken: ReadonlySet<string>, lang: TargetLang = "en"): string {
  const base = wordIdBase(en, lang);
  let id = base;
  for (let n = 2; taken.has(id); n++) id = `${base}-${n}`;
  return id;
}

/** The id was made from this English (with or without a «-N» suffix) — a new word keeps following its English. */
export function idFollows(id: string, en: string, lang: TargetLang = "en"): boolean {
  const base = wordIdBase(en, lang);
  return id === "" || id === base || (id.startsWith(`${base}-`) && /^\d+$/.test(id.slice(base.length + 1)));
}

export const emptyWord = (word_id: string, part_of_speech: PartOfSpeech): WordSetWord => ({
  word_id,
  en: "",
  part_of_speech,
  forms: [],
  gloss: { ru: "", uz: "" },
  example_en: "",
  example_gloss: { ru: "", uz: "" },
});

export function emptyWordSet(key: string, course: string): WordSetPayload {
  return {
    set_id: key,
    course_id: course,
    title: { ru: "", uz: "" },
    description: { ru: "", uz: "" },
    category: "pos",
    part_of_speech: "verb",
    topic: null,
    level: "A0",
    audience: ["kids", "teens", "adults"] satisfies AudienceSegment[],
    icon: "verb",
    order: 0,
    words: [],
  };
}

/** The list meta of a set (category, part of speech or topic, icon, number of words) — the rows of «Наборы слов». */
export interface WordSetMeta {
  category: WordSetCategory;
  part_of_speech: PartOfSpeech | null;
  topic: TopicCode | WordTopicExtra | null;
  icon: WordSetIcon;
  words: number;
}
export function metaOf(p: Partial<WordSetPayload> | null | undefined): WordSetMeta | null {
  if (!p || (p.category !== "pos" && p.category !== "topic")) return null;
  return { category: p.category, part_of_speech: p.part_of_speech ?? null, topic: p.topic ?? null, icon: p.icon ?? "verb", words: Array.isArray(p.words) ? p.words.length : 0 };
}

/** Problems of the word set (catalog business rules, paths of 422 CONTENT_INVALID) — without the RU/UZ checks. */
export function wordSetIssues(p: WordSetPayload, lang: TargetLang = "en"): Issue[] {
  const out: Issue[] = [];
  const add = (path: string, code: string) => out.push({ path, code });
  const W = WORD_SET;
  if (!ID_RE.test(p.course_id)) add("payload.course_id", "VALUE_REQUIRED");
  if (!p.audience.length) add("payload.audience", "AUDIENCE_EMPTY");
  p.audience.forEach((a, i) => p.audience.indexOf(a) !== i && add(`payload.audience[${i}]`, "DUPLICATE_ID"));
  for (const l of ["ru", "uz"] as const) {
    if (p.title[l].length > W.titleMax) add(`payload.title.${l}`, "TEXT_TOO_LONG");
    if (p.description[l].length > W.descriptionMax) add(`payload.description.${l}`, "TEXT_TOO_LONG");
  }
  if (p.category === "pos") {
    if (p.part_of_speech == null) add("payload.part_of_speech", "CATEGORY_MISMATCH");
    if (p.topic != null) add("payload.topic", "CATEGORY_MISMATCH");
  } else {
    if (p.topic == null) add("payload.topic", "CATEGORY_MISMATCH");
    if (p.part_of_speech != null) add("payload.part_of_speech", "CATEGORY_MISMATCH");
  }
  if (p.audience.includes("kids") && p.topic != null && KIDS_STOP_TOPICS.includes(p.topic)) add("payload.topic", "KIDS_CONTENT");
  if (!Number.isInteger(p.order) || p.order < 0 || p.order > W.orderMax) add("payload.order", "SCHEMA_INVALID");
  if (p.words.length < W.wordsMin || p.words.length > W.wordsMax) add("payload.words", "WORDS_COUNT");
  if ((lang === "zh" || lang === "uz") && p.icon === IRREGULAR_ICON) add("payload.icon", "CATEGORY_MISMATCH");
  const ids = new Set<string>();
  const ens = new Set<string>();
  p.words.forEach((w, i) => {
    const path = `payload.words[${i}]`;
    if (!ID_RE.test(w.word_id)) add(`${path}.word_id`, "SCHEMA_INVALID");
    else if (ids.has(w.word_id)) add(`${path}.word_id`, "WORD_DUPLICATE");
    ids.add(w.word_id);
    const key = formKey(w.en, lang) || w.en.trim().toLowerCase();
    if (key && ens.has(key)) add(`${path}.en`, "WORD_DUPLICATE");
    ens.add(key);
    if (lang === "zh") zhWordIssues(p, w, path, add);
    else if (lang === "uz") uzWordIssues(p, w, path, add);
    else wordIssues(p, w, path, add);
  });
  return out;
}

function wordIssues(p: WordSetPayload, w: WordSetWord, path: string, add: (path: string, code: string) => void): void {
  const W = WORD_SET;
  const text = (field: "en" | "example_en", max: number) => {
    const v = w[field];
    if (!v.trim()) add(`${path}.${field}`, "VALUE_REQUIRED");
    else if (CONTROL_RE.test(v)) add(`${path}.${field}`, "SCHEMA_INVALID");
    else if (v.length > max) add(`${path}.${field}`, "TEXT_TOO_LONG");
    else if (CYRILLIC.test(v)) add(`${path}.${field}`, "LOCALE_SCRIPT");
  };
  text("en", W.enMax);
  text("example_en", W.exampleMax);
  if (p.category === "pos" && p.part_of_speech != null && w.part_of_speech !== p.part_of_speech) add(`${path}.part_of_speech`, "POS_MISMATCH");
  if (w.forms.length > W.formsMax) add(`${path}.forms`, "FORMS_INVALID");
  else if (p.icon === IRREGULAR_ICON && w.forms.length !== 2) add(`${path}.forms`, "FORMS_INVALID");
  w.forms.forEach((f, j) => {
    if (!formKey(f)) add(`${path}.forms[${j}]`, "FORMS_INVALID");
    else if (CYRILLIC.test(f)) add(`${path}.forms[${j}]`, "LOCALE_SCRIPT");
  });
  if (w.example_en.trim() && formKey(w.en) && !exampleHasWord(w)) add(`${path}.example_en`, "EXAMPLE_NO_WORD");
  for (const l of ["ru", "uz"] as const) {
    if (w.gloss[l].length > W.glossMax) add(`${path}.gloss.${l}`, "TEXT_TOO_LONG");
    if (w.example_gloss[l].length > W.exampleGlossMax) add(`${path}.example_gloss.${l}`, "TEXT_TOO_LONG");
  }
}

/** A word of a Chinese set (catalog `_zh_word`): hanzi and pinyin, the example with its split and the word (by
 *  substring), no forms. The schema-like checks of the texts (empty, control characters, length) stay as for English. */
function zhWordIssues(p: WordSetPayload, w: WordSetWord, path: string, add: (path: string, code: string) => void): void {
  const W = WORD_SET;
  const zh = new ZhChecks(add);
  const text = (field: "en" | "example_en", max: number): boolean => {
    const v = w[field];
    if (!v.trim()) add(`${path}.${field}`, "VALUE_REQUIRED");
    else if (CONTROL_RE.test(v)) add(`${path}.${field}`, "SCHEMA_INVALID");
    else if (v.length > max) add(`${path}.${field}`, "TEXT_TOO_LONG");
    else return true;
    return false;
  };
  text("en", W.enMax);
  text("example_en", W.exampleMax);
  zh.zhText(`${path}.en`, `${path}.pinyin`, w.en, w.pinyin);
  zh.zhText(`${path}.example_en`, `${path}.example_pinyin`, w.example_en, w.example_pinyin);
  zh.tokens(`${path}.example_tokens`, w.example_en, w.example_tokens);
  if (p.category === "pos" && p.part_of_speech != null && w.part_of_speech !== p.part_of_speech) add(`${path}.part_of_speech`, "POS_MISMATCH");
  if (w.forms.length) add(`${path}.forms`, "FORMS_INVALID");
  zh.exampleHasWord(`${path}.example_en`, w.en, w.example_en);
  for (const l of ["ru", "uz"] as const) {
    if (w.gloss[l].length > W.glossMax) add(`${path}.gloss.${l}`, "TEXT_TOO_LONG");
    if (w.example_gloss[l].length > W.exampleGlossMax) add(`${path}.example_gloss.${l}`, "TEXT_TOO_LONG");
  }
}

/** A word of an Uzbek set (catalog `_uz_word`): the word and the example — Uzbek Latin in the canon, forms only real
 *  forms with a changed stem (≤ 4, each an Uzbek word), the word in the example with its affixes and forms (К3). The
 *  schema-like checks of the texts (empty, control characters, length) stay as for English. */
function uzWordIssues(p: WordSetPayload, w: WordSetWord, path: string, add: (path: string, code: string) => void): void {
  const W = WORD_SET;
  const uz = new UzChecks(add);
  const text = (field: "en" | "example_en", max: number) => {
    const v = w[field];
    if (!v.trim()) add(`${path}.${field}`, "VALUE_REQUIRED");
    else if (CONTROL_RE.test(v)) add(`${path}.${field}`, "SCHEMA_INVALID");
    else if (v.length > max) add(`${path}.${field}`, "TEXT_TOO_LONG");
    uz.text(`${path}.${field}`, v);
  };
  text("en", W.enMax);
  text("example_en", W.exampleMax);
  if (p.category === "pos" && p.part_of_speech != null && w.part_of_speech !== p.part_of_speech) add(`${path}.part_of_speech`, "POS_MISMATCH");
  if (w.forms.length > W.formsMax) add(`${path}.forms`, "FORMS_INVALID");
  w.forms.forEach((f, j) => uz.form(`${path}.forms[${j}]`, f));
  uz.exampleHasWord(`${path}.example_en`, w.en, w.example_en, w.forms);
  for (const l of ["ru", "uz"] as const) {
    if (w.gloss[l].length > W.glossMax) add(`${path}.gloss.${l}`, "TEXT_TOO_LONG");
    if (w.example_gloss[l].length > W.exampleGlossMax) add(`${path}.example_gloss.${l}`, "TEXT_TOO_LONG");
  }
}

/** Sprint 11: why a word of an Uzbek set may need `forms` (the hint of the forms cell): a verb with a short stem
 *  (de-, ye-: the stem is shorter than 3 letters) or a word whose example does not show it even with the rules of stems
 *  (an alternation the rules miss). null — the rules find the word, forms are not needed. */
export function uzFormsHint(w: Pick<WordSetWord, "en" | "forms" | "example_en" | "part_of_speech">): "short_stem" | "not_found" | null {
  const en = w.en.trim();
  if (!en) return null;
  const stem = en.toLowerCase().endsWith("moq") ? Array.from(en).length - 3 : null;
  if (w.part_of_speech === "verb" && stem != null && stem < MIN_STEM && !w.forms.length) return "short_stem";
  if (w.example_en.trim() && !containsWord(w.example_en, en, w.forms)) return "not_found";
  return null;
}

/** A new word of a Chinese set (pinyin and split empty for the methodist to fill). */
export const emptyZhWord = (word_id: string, part_of_speech: PartOfSpeech): WordSetWord => ({ ...emptyWord(word_id, part_of_speech), pinyin: "", example_pinyin: "", example_tokens: [] });
