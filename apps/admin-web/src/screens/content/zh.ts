/**
 * Checks of the Chinese text of the content (sprint 10 INTERNAL_API §1.3) — the mirror of the catalog `_Checker` helpers
 * (services/catalog domain/validation.py: hanzi, pinyin, pinyin_list, zh_text, tokens, example_has_word) with the same
 * paths and codes, for the live highlighting of the editors:
 * - HANZI_SCRIPT — a text of the target language without hanzi, or with Latin / Cyrillic letters (digits are fine);
 * - PINYIN_MISSING / PINYIN_FORMAT / PINYIN_MISMATCH — at the pinyin field (lists: one pinyin per element);
 * - TOKENS_MISSING / TOKENS_MISMATCH — the split of an example: glued without spaces = the text;
 * - EXAMPLE_NO_WORD — by substring (a variant through « / » — any).
 * PINYIN_SUSPECT is the catalog's warning (pypinyin) — not checked here.
 */
import { countProblem, problem } from "./pinyin";
import { contains, formKey, hasHanzi, joinTokens, LATIN_OR_CYRILLIC, splitAlternatives, withoutSpaces } from "./text";

export const ZH_ITEM_TYPES = ["single_choice", "translate_choice", "order_words"] as const;
/** The voices of a scenario character by the target language of its pair (catalog VOICE_PREFIX); sprint 11 — uz. The
 *  order matters: a voice keeps its index when the pair of a scenario changes (ScenarioEditor `swapVoice`). */
export const VOICES_OF = { en: ["en-GB", "en-US"], zh: ["zh-CN", "zh-CN-m"], uz: ["uz-UZ", "uz-UZ-m"] } as const;

type Add = (path: string, code: string) => void;

export class ZhChecks {
  constructor(private readonly add: Add) {}

  /** HANZI_SCRIPT: hanzi, no Latin / Cyrillic (digits are fine). */
  hanzi(path: string, text: string): void {
    if (!text.trim()) return;
    if (!hasHanzi(text) || LATIN_OR_CYRILLIC.test(text)) this.add(path, "HANZI_SCRIPT");
  }

  /** PINYIN_MISSING / PINYIN_FORMAT / PINYIN_MISMATCH (variants « / »: pairwise when the counts match). */
  pinyin(path: string, text: string, value: string | null | undefined): void {
    if (!text.trim()) return;
    if (value == null || !value.trim()) return this.add(path, "PINYIN_MISSING");
    if (problem(value) != null) return this.add(path, "PINYIN_FORMAT");
    const texts = splitAlternatives(text);
    const values = splitAlternatives(value);
    const pairs: Array<[string, string]> = texts.length === values.length && texts.length > 1 ? texts.map((t, i) => [t, values[i]!]) : [[text, value]];
    if (pairs.some(([t, v]) => countProblem(t, v) != null)) this.add(path, "PINYIN_MISMATCH");
  }

  /** The pinyin of a list (options, sample replies): one per element. */
  pinyinList(path: string, texts: readonly string[], values: readonly string[] | null | undefined): void {
    if (!texts.some((t) => t.trim())) return;
    if (values == null || values.length !== texts.length) return this.add(path, "PINYIN_MISSING");
    texts.forEach((t, j) => this.pinyin(`${path}[${j}]`, t, values[j]));
  }

  zhText(path: string, pinyinPath: string, text: string, value: string | null | undefined): void {
    this.hanzi(path, text);
    this.pinyin(pinyinPath, text, value);
  }

  /** TOKENS_MISSING / TOKENS_MISMATCH: the split of an example, glued without spaces = the text (К2). */
  tokens(path: string, text: string, value: readonly string[] | null | undefined): void {
    if (!text.trim()) return;
    if (!value?.length) return this.add(path, "TOKENS_MISSING");
    if (value.some((t) => !t.trim() || withoutSpaces(t) !== t)) return this.add(path, "TOKENS_MISMATCH");
    if (joinTokens(value) !== withoutSpaces(text)) this.add(path, "TOKENS_MISMATCH");
  }

  /** EXAMPLE_NO_WORD for zh — by substring (any variant through « / »). */
  exampleHasWord(path: string, word: string, example: string): void {
    if (!example.trim() || !formKey(word, "zh")) return;
    if (!splitAlternatives(word).some((alt) => contains(example, alt, "zh"))) this.add(path, "EXAMPLE_NO_WORD");
  }
}
