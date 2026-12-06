/**
 * Checks of the Uzbek text of the content (sprint 11 INTERNAL_API §3.3, §3.4) — the mirror of the catalog `_Checker`
 * helpers (services/catalog domain/validation.py: `uz`, `uz_has_word`, `_uz_word`, `locale_issues`) with the same paths
 * and codes, for the live highlighting of the editors. The rules of the text are NOT written here: every check calls
 * the shared module `@tilhero/contracts/uz` (the mirror of `tilhero_common.uz`, the same test vectors):
 * - UZ_SCRIPT — `scriptIssue`: Cyrillic, hanzi, letters outside the Uzbek Latin alphabet (error);
 * - UZ_APOSTROPHE — `apostropheIssues().errors`: a non-canonical apostrophe (' ‘ ’ ` ´) or ʻ not after o/g (error);
 * - UZ_SCRIPT_SUSPECT / UZ_APOSTROPHE_SUSPECT — `scriptSuspect`, ʼ after o/g outside the exceptions (warnings: they
 *   never block, as the catalog's `warnings` of the dry run);
 * - EXAMPLE_NO_WORD — `containsWord` (the word with its affixes and `forms`, К3);
 * - LOCALE_NOT_ALLOWED — a learner text in a locale outside the content locales of the pair (ru-uz: UZ is empty, К5).
 * «Привести апострофы» is `canon()` (an explicit ʼ after o/g — moʼjiza — stays, as the module does), applied to one field
 * or to every text of the target language of a payload (`canonPayload`).
 */
import type { ContentKind, LessonPayload, ScenarioPayload, WordSetPayload } from "@tilhero/contracts/content";
import type { UiLang } from "@tilhero/contracts/admin";
import { apostropheIssues, canon, containsWord, scriptIssue, scriptSuspect, type UzApostropheError, type UzScriptIssue, type UzScriptSuspect } from "@tilhero/contracts/uz";
import { formKey } from "./text";

/** The voices of a scenario character of an Uzbek pair (catalog VOICE_PREFIX["uz"] = "uz-"). */
export const UZ_VOICES = ["uz-UZ", "uz-UZ-m"] as const;
/** BCP 47 of an Uzbek text of the course (Latin script). */
export const UZ_LANG_TAG = "uz-Latn";
/** The content locales of a pair (`ui_locales`, К5): ru-uz — RU only; a pair outside the reference — by its target. */
export const LOCALES_ALL: readonly UiLang[] = ["ru", "uz"];
export const LOCALES_RU: readonly UiLang[] = ["ru"];

type Add = (path: string, code: string) => void;

/** What the live line under a field of the target language shows (null — nothing to say). */
export interface UzState {
  script: UzScriptIssue | null;
  apostrophes: UzApostropheError[];
  suspect: UzScriptSuspect | null;
  tutuk: boolean;
  /** `canon(text)` differs: «Привести апострофы» changes the text */
  fixable: boolean;
}

/** The live state of an Uzbek text (empty — null): errors, warnings and whether «Привести апострофы» would help. */
export function uzState(text: string): UzState | null {
  if (!text.trim()) return null;
  const a = apostropheIssues(text);
  const st: UzState = { script: scriptIssue(text), apostrophes: a.errors, suspect: scriptSuspect(text), tutuk: a.warnings.length > 0, fixable: canon(text) !== text };
  return st.script || st.apostrophes.length || st.suspect || st.tutuk || st.fixable ? st : null;
}

export class UzChecks {
  constructor(
    private readonly add: Add,
    private readonly warn: Add = () => undefined,
  ) {}

  /** UZ_SCRIPT / UZ_APOSTROPHE (errors), UZ_SCRIPT_SUSPECT / UZ_APOSTROPHE_SUSPECT (warnings). Empty — nothing. */
  text(path: string, text: string): void {
    if (!text.trim()) return;
    if (scriptIssue(text)) this.add(path, "UZ_SCRIPT");
    const a = apostropheIssues(text);
    if (a.errors.length) this.add(path, "UZ_APOSTROPHE");
    if (scriptSuspect(text)) this.warn(path, "UZ_SCRIPT_SUSPECT");
    if (a.warnings.length) this.warn(path, "UZ_APOSTROPHE_SUSPECT");
  }

  /** EXAMPLE_NO_WORD for uz — the word (variants through « / ») or its forms with their affixes (К3). */
  exampleHasWord(path: string, word: string, example: string, forms: readonly string[] = []): void {
    if (!example.trim() || !formKey(word, "uz")) return;
    if (!containsWord(example, word, forms)) this.add(path, "EXAMPLE_NO_WORD");
  }

  /** FORMS_INVALID — a form of a word of a set is an Uzbek word in the canon (≤ 4 forms: wordSets.ts). */
  form(path: string, form: string): void {
    if (!formKey(form, "uz") || scriptIssue(form) || apostropheIssues(form).errors.length) this.add(path, "FORMS_INVALID");
  }
}

/* ---------------------------------------------------------------- «Привести апострофы» over a payload */

const fix = (s: string): string => canon(s);
const fixAll = (xs: readonly string[]): string[] => xs.map(fix);

/**
 * Every text of the target language of a payload in the canon of apostrophes (key words and their examples, examples,
 * items — prompt, options, accepted answers and words; lines, sample replies and names of a scenario; words, forms and
 * examples of a set). Localized texts (RU) and ids are not touched. Other kinds — as they are.
 */
export function canonPayload<P>(kind: ContentKind, payload: P): P {
  if (kind === "lesson") {
    const p = payload as unknown as LessonPayload;
    return {
      ...p,
      key_words: p.key_words.map((k) => ({ ...k, en: fix(k.en), example_en: fix(k.example_en) })),
      examples: p.examples.map((x) => ({ ...x, en: fix(x.en) })),
      control_items: p.control_items.map((it) => ({ ...it, prompt_en: fix(it.prompt_en), options: fixAll(it.options), answer: Array.isArray(it.answer) ? fixAll(it.answer) : it.answer })),
    } as unknown as P;
  }
  if (kind === "scenario") {
    const p = payload as unknown as ScenarioPayload;
    return {
      ...p,
      characters: p.characters.map((c) => ({ ...c, name: fix(c.name) })),
      nodes: Object.fromEntries(Object.entries(p.nodes).map(([id, n]) => [id, { ...n, line_en: fix(n.line_en), transitions: n.transitions.map((t) => ({ ...t, examples_en: fixAll(t.examples_en) })) }])),
    } as unknown as P;
  }
  if (kind === "word_set") {
    const p = payload as unknown as WordSetPayload;
    return { ...p, words: p.words.map((w) => ({ ...w, en: fix(w.en), forms: fixAll(w.forms), example_en: fix(w.example_en) })) } as unknown as P;
  }
  return payload;
}

/**
 * The texts of the target language of a payload with their catalog paths (the fields `uz()` of the catalog checks):
 * lesson — key words and their examples, examples, prompt / options / accepted answers of items; scenario — names of
 * characters, lines, sample replies; word set — words and examples (`withForms` — and the forms of the words).
 */
export function targetTexts(kind: ContentKind, payload: unknown, withForms = false): Array<{ path: string; text: string }> {
  const out: Array<{ path: string; text: string }> = [];
  const at = (path: string, text: unknown) => typeof text === "string" && out.push({ path, text });
  if (kind === "lesson") {
    const p = payload as LessonPayload;
    p.key_words.forEach((k, i) => (at(`payload.key_words[${i}].en`, k.en), at(`payload.key_words[${i}].example_en`, k.example_en)));
    p.examples.forEach((x, i) => at(`payload.examples[${i}].en`, x.en));
    p.control_items.forEach((it, i) => {
      const path = `payload.control_items[${i}]`;
      at(`${path}.prompt_en`, it.prompt_en);
      it.options.forEach((o, j) => at(`${path}.options[${j}]`, o));
      if (Array.isArray(it.answer)) it.answer.forEach((a, j) => at(`${path}.answer[${j}]`, a));
    });
  } else if (kind === "scenario") {
    const p = payload as ScenarioPayload;
    p.characters.forEach((c, i) => at(`payload.characters[${i}].name`, c.name));
    for (const [id, n] of Object.entries(p.nodes)) {
      at(`payload.nodes.${id}.line_en`, n.line_en);
      n.transitions.forEach((t, i) => t.examples_en.forEach((x, j) => at(`payload.nodes.${id}.transitions[${i}].examples_en[${j}]`, x)));
    }
  } else if (kind === "word_set") {
    const p = payload as WordSetPayload;
    p.words.forEach((w, i) => {
      at(`payload.words[${i}].en`, w.en);
      if (withForms) w.forms.forEach((f, j) => at(`payload.words[${i}].forms[${j}]`, f));
      at(`payload.words[${i}].example_en`, w.example_en);
    });
  }
  return out;
}

/** The number of texts «Привести апострофы» would change in a payload (the button of the banner shows it). */
export function canonCount(kind: ContentKind, payload: unknown): number {
  return targetTexts(kind, payload, true).filter((x) => canon(x.text) !== x.text).length;
}

/** Warnings of the Uzbek texts of a payload (UZ_SCRIPT_SUSPECT, UZ_APOSTROPHE_SUSPECT) — never blocking. */
export function uzWarnings(kind: ContentKind, payload: unknown): Array<{ path: string; code: string }> {
  const out: Array<{ path: string; code: string }> = [];
  const checks = new UzChecks(() => undefined, (path, code) => out.push({ path, code }));
  for (const x of targetTexts(kind, payload)) checks.text(x.path, x.text);
  return out;
}

/* ---------------------------------------------------------------- К5: UZ texts of a pair with RU only */

/** Every Localized of a payload with its UZ emptied (ru-uz: «Очистить UZ»). */
export function clearLocale<P>(payload: P, locale: UiLang): P {
  const walk = (v: unknown): unknown => {
    if (Array.isArray(v)) return v.map(walk);
    if (v && typeof v === "object") {
      const keys = Object.keys(v);
      if (keys.length === 2 && typeof (v as Record<string, unknown>).ru === "string" && typeof (v as Record<string, unknown>).uz === "string") return { ...(v as object), [locale]: "" };
      return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, walk(x)]));
    }
    return v;
  };
  return walk(payload) as P;
}
