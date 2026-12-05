import type { MyLanguages, PairFeatures, StepItemType, TargetLanguage } from "@tilhero/contracts/bff";
import type { Band, CourseLevelLabels, Localized, Voice } from "@tilhero/contracts/content";

/**
 * Sprint 10 (bff.ts «Спринт 10 · поток C / D / F», INTERNAL_API §8): the studied language of the active pair and the
 * rules of drawing Chinese.
 *
 *  - The active pair is `plan.course_pair` (ru-en by default); its studied language, the labels of the levels (HSK 1
 *    instead of A1) and what the pair has (duels, pair lessons, media, reading, pronunciation) — GET /v1/languages.
 *  - Chinese text (fields `en` / `*_en` of a zh course, К1) is drawn with `lang="zh-Hans"` (system CJK fonts, К18);
 *    pinyin — by the switch «Показывать пиньинь» (on by default, kept on the device), in the easy mode always;
 *    `null` pinyin is never shown (it is the answer of the item).
 *  - The text of the item, not the pair, decides when it has `lang` (a session of the other pair is still possible).
 *
 * Sprint 11 (bff.ts «Спринт 11 · поток F», INTERNAL_API §9): the common `Target` — en, zh and uz. Uzbek is Latin
 * (`lang="uz-Latn"`, words joined with spaces, the voice uz-UZ); the content of ru-uz is Russian only (К5): its texts
 * come with an empty `uz` and are shown in Russian through the fallback of `l()` (ui/lc.tsx marks them `lang="ru"`).
 */

export type Target = "en" | "zh" | "uz";
/** The `lang` attribute of a text in the studied language. */
export type TextLang = "en" | "zh-Hans" | "uz-Latn";
/** The studied languages the app knows; any other target of a pair goes the English way (R3). */
export const TARGETS: readonly Target[] = ["en", "zh", "uz"];
const isTarget = (x: unknown): x is Target => typeof x === "string" && (TARGETS as readonly string[]).includes(x);

/** The studied language of a pair id ("ru-zh" → zh, "ru-uz" → uz); unknown → en (the English path does not change, R3). */
export function targetOfPair(pairId: string | null | undefined): Target {
  const t = pairId?.split("-")[1];
  return isTarget(t) ? t : "en";
}

/** The target of a content language field (`lang` of a step / task, `target` of a pair): no field — English. */
export function targetOf(lang: TargetLanguage | string | null | undefined): Target {
  return isTarget(lang) ? lang : "en";
}

export const textLangOf = (t: Target): TextLang => (t === "zh" ? "zh-Hans" : t === "uz" ? "uz-Latn" : "en");
/** The voice of the content: zh-CN (female) for Chinese, uz-UZ for Uzbek, en-GB for English. */
export const voiceOf = (t: Target): Voice => (t === "zh" ? "zh-CN" : t === "uz" ? "uz-UZ" : "en-GB");
/** `lang` of the glyph of a language («中», «Oʻ»); English — none (as before). */
export const glyphLangOf = (t: string): TextLang | undefined => (t === "zh" ? "zh-Hans" : t === "uz" ? "uz-Latn" : undefined);
/** Words of a phrase glued together: without spaces in Chinese (К2), with spaces in English. */
export const joinWords = (t: Target, words: readonly string[]): string => words.join(t === "zh" ? "" : " ");

/** Everything is available for English; nothing of the English-only sections — for any other language. */
export function defaultFeatures(t: Target): PairFeatures {
  const full = t === "en";
  return { duels: full, pair_lessons: full, media: full, reading: full, pronunciation: full };
}

/** The label of a level for the learner: «HSK 1» when the course has it, otherwise the band itself (A1). */
export function levelLabel(band: Band, labels: CourseLevelLabels | null | undefined, l: (x: Localized) => string): string {
  const x = labels?.[band];
  return x ? l(x) : band;
}

const HAN_RE = /[㐀-䶿一-鿿豈-﫿]/;
const HAN_G = /[㐀-䶿一-鿿豈-﫿]/g;
export const hasHan = (s: string): boolean => HAN_RE.test(s);
/** The language of a content text without a `lang` field (summaries, results): characters — Chinese; otherwise the
 *  studied language of the context (`base`, sprint 11: Uzbek is Latin like English) — English by default. */
export const targetOfText = (s: string | null | undefined, base: Target = "en"): Target => (s && HAN_RE.test(s) ? "zh" : base === "uz" ? "uz" : "en");
/** `lang` of such a text. */
export const langOfText = (s: string | null | undefined, base: Target = "en"): TextLang => textLangOf(targetOfText(s, base));
/** A run of Chinese inside a Russian / Uzbek text: characters, then CJK punctuation («，。？！», full-width forms) and «…»
 *  after them («我很好，你呢？», «我叫…»); pinyin and spaces are not in the run (pinyin — the interface font, К18). */
const HAN_RUN = /[㐀-䶿一-鿿豈-﫿][㐀-䶿一-鿿豈-﫿\u3000-\u303f\uff01-\uff65…]*/g;

/** A text of the interface language split into runs: `han` — Chinese (drawn with `lang="zh-Hans"`), the rest — as is. */
export function hanRuns(s: string): Array<{ han: boolean; text: string }> {
  const out: Array<{ han: boolean; text: string }> = [];
  let last = 0;
  for (const m of s.matchAll(HAN_RUN)) {
    const at = m.index ?? 0;
    if (at > last) out.push({ han: false, text: s.slice(last, at) });
    out.push({ han: true, text: m[0] });
    last = at + m[0].length;
  }
  if (last < s.length) out.push({ han: false, text: s.slice(last) });
  return out;
}

/** The characters of a word without repeats, in order (for «Как пишется» when the step has no `strokes`). */
export function hanChars(s: string): string[] {
  return [...new Set(s.match(HAN_G) ?? [])];
}

/** Show the pinyin of a text: it exists (null — never, it is the answer) and the switch is on or the item is easy. */
export const pinyinShown = (pinyin: string | null | undefined, pref: boolean, easy = false): pinyin is string =>
  typeof pinyin === "string" && pinyin.trim() !== "" && (pref || easy);

/** The options of these items are pinyin (Latin with tone marks), not characters. */
export const PINYIN_OPTION_ITEMS: ReadonlySet<StepItemType> = new Set(["tone_choice", "pinyin_choice"]);
/** The options of these items are text in the studied language (characters for Chinese). */
export const TARGET_OPTION_ITEMS: ReadonlySet<StepItemType> = new Set(["en_choice", "hanzi_choice", "listen_choice", "gap_fill", "order_words", "translate_choice", "single_choice"]);

/* ---------------------------------------------------------------- «Показывать пиньинь» (on the device) */

export const PINYIN_PREF_KEY = "tilhero:show_pinyin";
type Listener = () => void;
const listeners = new Set<Listener>();
let cached: boolean | null = null;

function storage(): Storage | null {
  try {
    return typeof window !== "undefined" && window.localStorage ? window.localStorage : null;
  } catch {
    return null;
  }
}

/** The switch «Показывать пиньинь»: on by default; kept in localStorage of the device. */
export function getShowPinyin(): boolean {
  if (cached !== null) return cached;
  let v: string | null = null;
  try {
    v = storage()?.getItem(PINYIN_PREF_KEY) ?? null;
  } catch {
    v = null;
  }
  cached = v !== "0";
  return cached;
}

export function setShowPinyin(on: boolean): void {
  cached = on;
  try {
    storage()?.setItem(PINYIN_PREF_KEY, on ? "1" : "0");
  } catch {
    /* storage disabled: the choice lives until the app is closed */
  }
  for (const f of listeners) f();
}

export function subscribeShowPinyin(f: Listener): () => void {
  listeners.add(f);
  return () => listeners.delete(f);
}

/** Tests: forget the cached value (a new localStorage). */
export function resetShowPinyinCache(): void {
  cached = null;
}

/* ---------------------------------------------------------------- the pairs of «Мои языки» */

export type PairRow = MyLanguages["pairs"][number];

/** The pairs the learner can study now (published, with a course, for the audience — BFF filters the audience). */
export const availablePairs = (m: MyLanguages | null | undefined): PairRow[] => (m ? m.pairs.filter((p) => p.available) : []);
