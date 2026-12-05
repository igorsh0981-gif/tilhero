/**
 * English text of the content as the catalog sees it (services/catalog domain/text.py, INTERNAL_API §1.6, §2.2,
 * §2.3): word tokens, the word count of a reading sentence (a hyphenated word is one: well-known), «the glossary word
 * occurs in the text» (token sequence by word boundaries, case and punctuation ignored, a hyphen splits: «check» and
 * «check-in» both occur in «check-in») and the normalised form of a course dictionary entry. The client uses it for the
 * live counters and the highlighting; the catalog stays the authority (422 CONTENT_INVALID / GLOSSARY_INVALID).
 *
 * Sprint 10 (Chinese, sprint 10 INTERNAL_API §1.3): the functions take the target language `lang` ("en" by default —
 * the English behaviour does not change). For `zh` there are no spaces between words (К2): the key of a form is the
 * string without spaces and punctuation, «occurs» is a substring of those keys, the word count is the number of hanzi;
 * the split of a sentence into words comes from the content (`tokens`): `splitTokens` / `autoTokens` / `joinTokens`.
 *
 * Sprint 11 (Uzbek, sprint 11 INTERNAL_API §2, §3.4): for `uz` the rules come from the shared module
 * `@tilhero/contracts/uz` (no rules of our own, as the catalog `text.py`): the key of a form is the words of `uzKey`
 * (letters with ʻ ʼ and digits, a hyphen inside a word — `tez-tez` is one word); «occurs» is the exact run of those words
 * (`kitobni` in «Men kitobni oʻqidim.» — yes, `kitob` — no: a word with its affixes — `containsWord`, model.ts / uz.ts).
 */
import type { ReadingPayload } from "@tilhero/contracts/content";
import { uzKey } from "@tilhero/contracts/uz";

const APOSTROPHES = /[’‘`ʼ]/g;
const TOKEN = /[\p{L}\p{N}]+(?:'[\p{L}\p{N}]+)*/gu;
const HYPHEN_TOKEN = /[\p{L}\p{N}]+(?:['-][\p{L}\p{N}]+)*/gu;
const EDGE_QUOTES = "\"'«»“”„";
const FORM_TRAILING = ".!?…,;:";
const ELLIPSIS = /…|\.{3,}/g;

const base = (text: string): string => text.normalize("NFC").replace(APOSTROPHES, "'").toLowerCase().replace(/\s+/g, " ").trim();

/** The target language of a course (pair.target): Chinese, Uzbek (sprint 11) or English (any other language follows
 *  the English rules). */
export type TargetLang = "en" | "zh" | "uz";

/** Words of an Uzbek text by its key `uzKey`: letters (with ʻ ʼ) and digits, a hyphen inside a word (catalog `_uz_words`). */
export const uzWords = (text: string): string[] => uzKey(text).match(HYPHEN_TOKEN) ?? [];

/** Words by boundaries: letters and digits, an inner apostrophe stays (i'm, don't, o'clock); a hyphen splits. */
export function tokens(text: string): string[] {
  return base(text).match(TOKEN) ?? [];
}

/** Words with a hyphen kept as one word (check-in) — the word count of a sentence. */
export function hyphenTokens(text: string): string[] {
  return base(text).match(HYPHEN_TOKEN) ?? [];
}

export const wordCount = (text: string, lang: TargetLang = "en"): number => (lang === "zh" ? hanziCount(text) : lang === "uz" ? uzWords(text).length : hyphenTokens(text).length);

/** Key of a form: the tokens joined by a space («Excuse me, where…» and «excuse me where» are one form); zh — letters
 *  and digits without spaces and punctuation («我叫……» → «我叫»). */
export const formKey = (text: string, lang: TargetLang = "en"): string =>
  lang === "zh" ? (base(text).match(/[\p{L}\p{N}]/gu) ?? []).join("") : lang === "uz" ? uzWords(text).join(" ") : tokens(text).join(" ");

/** The query occurs in the text as a run of whole words (case and punctuation ignored): «meet you» in «Nice to meet you».
 *  zh — a substring of the keys without spaces and punctuation (К2): «学生» in «我是学生。». */
export function contains(text: string, query: string, lang: TargetLang = "en"): boolean {
  if (lang === "zh") {
    const needle = formKey(query, "zh");
    return !!needle && formKey(text, "zh").includes(needle);
  }
  const hay = lang === "uz" ? uzWords(text) : tokens(text);
  const needle = lang === "uz" ? uzWords(query) : tokens(query);
  if (!needle.length || needle.length > hay.length) return false;
  for (let i = 0; i + needle.length <= hay.length; i++) if (needle.every((w, j) => hay[i + j] === w)) return true;
  return false;
}

/**
 * Character ranges of the original `text` where `query` occurs (for the highlighting of the glossary in the text).
 * Offsets are those of `text` itself: the apostrophes are replaced one character for one, nothing else moves.
 */
export function spans(text: string, query: string): Array<[number, number]> {
  const needle = tokens(query);
  if (!needle.length) return [];
  const src = text.replace(APOSTROPHES, "'");
  const words = [...src.matchAll(TOKEN)].map((m) => ({ w: m[0].normalize("NFC").toLowerCase(), start: m.index ?? 0, end: (m.index ?? 0) + m[0].length }));
  const out: Array<[number, number]> = [];
  for (let i = 0; i + needle.length <= words.length; i++) {
    if (needle.every((w, j) => words[i + j]!.w === w)) {
      out.push([words[i]!.start, words[i + needle.length - 1]!.end]);
      i += needle.length - 1;
    }
  }
  return out;
}

export interface Segment {
  text: string;
  /** index of the glossary item highlighted here; null — plain text */
  item: number | null;
}

/**
 * The text cut into plain and highlighted segments by the glossary items (the first item wins where two overlap;
 * a longer phrase is tried before a shorter one so «very kind» is not hidden by «kind»).
 */
export function highlight(text: string, items: readonly string[]): Segment[] {
  const order = items.map((en, i) => ({ en, i, n: tokens(en).length })).sort((a, b) => b.n - a.n || a.i - b.i);
  const taken: Array<[number, number, number]> = [];
  for (const it of order) {
    for (const [s, e] of spans(text, it.en)) if (!taken.some(([ts, te]) => s < te && ts < e)) taken.push([s, e, it.i]);
  }
  taken.sort((a, b) => a[0] - b[0]);
  const out: Segment[] = [];
  let at = 0;
  for (const [s, e, i] of taken) {
    if (s > at) out.push({ text: text.slice(at, s), item: null });
    out.push({ text: text.slice(s, e), item: i });
    at = e;
  }
  if (at < text.length) out.push({ text: text.slice(at), item: null });
  return out;
}

function stripEdges(text: string, trailing: string): string {
  let prev: string | null = null;
  let t = text;
  while (prev !== t) {
    prev = t;
    t = t.trim();
    if (t && trailing.includes(t[t.length - 1]!)) t = t.slice(0, -1);
    if (t && EDGE_QUOTES.includes(t[0]!)) t = t.slice(1);
    if (t && EDGE_QUOTES.includes(t[t.length - 1]!)) t = t.slice(0, -1);
  }
  return t;
}

/** A form of a course dictionary entry as the catalog stores it: §1.6 + no «…» placeholder and no trailing , ; :
 *  (zh — also without spaces and the Chinese marks 。！？，; «我叫……» → «我叫»). */
export function normalizeForm(text: string, lang: TargetLang = "en"): string {
  if (lang === "zh") return stripZhEdges(base(text).replace(ELLIPSIS, "").replace(/\s+/g, ""));
  // sprint 11: uz — the key uzKey (apostrophes by position, ʻ ʼ kept), then the same edges as English
  const src = lang === "uz" ? uzKey(text) : base(text);
  return stripEdges(src.replace(ELLIPSIS, " ").replace(/\s+/g, " ").trim(), FORM_TRAILING);
}

const ZH_TRAILING = ".!?…,;:。！？，；：、";
const ZH_EDGE_QUOTES = `${EDGE_QUOTES}「」『』‘’`;
function stripZhEdges(text: string): string {
  let prev: string | null = null;
  let t = text;
  while (prev !== t) {
    prev = t;
    t = t.trim();
    while (t && ZH_TRAILING.includes(t[t.length - 1]!)) t = t.slice(0, -1).trimEnd();
    if (t && ZH_EDGE_QUOTES.includes(t[0]!)) t = t.slice(1);
    if (t && ZH_EDGE_QUOTES.includes(t[t.length - 1]!)) t = t.slice(0, -1);
  }
  return t;
}

/* ---------------------------------------------------------------- Chinese (sprint 10) */

/** Hanzi as the catalog counts them: CJK unified (+ extension A), compatibility ideographs, 〇. */
export const HANZI_RE = /[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3007]/;
const HANZI_G = new RegExp(HANZI_RE.source, "g");
/** Latin or Cyrillic letters — never in a Chinese text (the pinyin has its own field). */
export const LATIN_OR_CYRILLIC = /[A-Za-z\u0400-\u04ff]/;
export const hanziCount = (text: string): number => (text.match(HANZI_G) ?? []).length;
export const hasHanzi = (text: string): boolean => HANZI_RE.test(text);
/** «Goodbye! / Bye!» → ["Goodbye!", "Bye!"] (catalog domain/text.py split_alternatives). */
export const splitAlternatives = (text: string): string[] =>
  text
    .split(/\s+\/\s+/)
    .map((x) => x.trim())
    .filter(Boolean);
/** The text without any whitespace (NFC) — what the glued `tokens` must equal (TOKENS_MISMATCH). */
export const withoutSpaces = (text: string): string => text.normalize("NFC").replace(/\s+/g, "");
/** The glued split: the words and marks in a row, without spaces (К2). */
export const joinTokens = (items: readonly string[]): string => items.map((x) => x.normalize("NFC")).join("");
/** The helper of the editor: «我 是 学生 。» (words separated by spaces) → ["我", "是", "学生", "。"]. */
export const splitTokens = (typed: string): string[] => typed.split(/\s+/).filter(Boolean);
/** The tokens shown in the helper: separated by single spaces. */
export const tokensText = (items: readonly string[] | null | undefined): string => (items ?? []).join(" ");

/**
 * A first split of a sentence for the methodist to correct: each hanzi and each punctuation mark apart, a run of other
 * letters or digits (a number, a Latin name) kept together — «我十点睡觉。» → 我 十 点 睡 觉 。; the methodist then joins
 * the characters of one word by deleting the space (睡觉).
 */
export function autoTokens(text: string): string[] {
  const out: string[] = [];
  let run = "";
  const flush = () => {
    if (run) out.push(run);
    run = "";
  };
  for (const ch of withoutSpaces(text)) {
    if (/[\p{L}\p{N}]/u.test(ch) && !HANZI_RE.test(ch)) run += ch;
    else {
      flush();
      out.push(ch);
    }
  }
  flush();
  return out;
}

/** Whether the glued split equals the text (spaces ignored): the live state of the split helper. */
export const tokensMatch = (text: string, items: readonly string[] | null | undefined): boolean => !!items?.length && joinTokens(items) === withoutSpaces(text);

/** Words of the whole reading text (the sum of its sentences, as the catalog counts READING_WORDS). */
export function readingWords(p: Pick<ReadingPayload, "paragraphs">): number {
  return p.paragraphs.reduce((a, para) => a + para.sentences.reduce((b, s) => b + wordCount(s.text_en), 0), 0);
}

/** The sentences (s_id) of the text where the glossary item occurs. */
export function occurrences(p: Pick<ReadingPayload, "paragraphs">, en: string): string[] {
  const out: string[] = [];
  for (const para of p.paragraphs) for (const s of para.sentences) if (contains(s.text_en, en)) out.push(s.s_id);
  return out;
}
