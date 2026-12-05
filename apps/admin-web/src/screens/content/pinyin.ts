/**
 * Pinyin of the Chinese content (sprint 10 INTERNAL_API §0, §1.3; PLAN К3) — a port of the catalog rules
 * (services/catalog domain/pinyin.py) for the live checks of the editors; the catalog stays the authority.
 *
 * Pinyin is the author's, with tone marks (not digits): Latin letters, `ü`, vowels with tone marks
 * (āáǎà ēéěè īíǐì ōóǒò ūúǔù ǖǘǚǜ), space, apostrophe, punctuation. Syllables — by spaces, apostrophes, marks and by
 * segmentation of a joined spelling into the standard syllables of pinyin (the inventory of pypinyin, without the
 * interjections m, n, ng, hm, hng); inside a joined word a syllable does not start with a/o/e (an apostrophe is needed:
 * xī'ān); one tone mark per syllable at most, on its vowel (a/e, in ou — o, else the last vowel). Erhua: a syllable may
 * end in `r` instead of a separate 儿 (一点儿 — yìdiǎnr).
 *
 * - `problem(pinyin)` — PINYIN_FORMAT: the reason (digits, chars, syllable, marks, mark_vowel, empty) or null; the text
 *   of the issue comes from the dictionary (`ci.PINYIN_FORMAT`), the catalog's message — from its answer;
 * - `countProblem(text, pinyin)` — PINYIN_MISMATCH: syllables (erhua counted) ≠ hanzi; a text with Arabic digits is not
 *   compared (3点 — sān diǎn);
 * - PINYIN_SUSPECT (tones against the dictionary) needs pypinyin — the catalog's warning only (the validate answer).
 * Plus a helper of the editor: `marksFromDigits("ni3 hao3")` → «nǐ hǎo» (the format accepts tone marks only).
 */
import { hanziCount, HANZI_RE } from "./text";

/** toned vowel → [vowel, tone 1..4] */
const TONED: Record<string, readonly [string, number]> = {};
const MARKS: Record<string, string> = { a: "āáǎà", e: "ēéěè", i: "īíǐì", o: "ōóǒò", u: "ūúǔù", ü: "ǖǘǚǜ" };
for (const [vowel, marks] of Object.entries(MARKS)) {
  [...marks].forEach((m, i) => {
    TONED[m] = [vowel, i + 1];
    TONED[m.toUpperCase()] = [vowel, i + 1];
  });
}
const TONED_CHARS = Object.keys(TONED).join("");
const LETTER_CLASS = `a-zA-ZüÜ${TONED_CHARS}`;
/** §0: space, apostrophe, , . ? ! ， 。 ？ ！ … - · ; also « / » of variants, ___ of a gap, colon and quotes of lines */
const PUNCT = " '’,.?!，。？！…-·/_:;：；\"“”«»()（）—–~";
const ALLOWED_RE = new RegExp(`[${LETTER_CLASS}${PUNCT.replace(/[\]\\^-]/g, "\\$&")}]`);
const CHUNK_RE = new RegExp(`[${LETTER_CLASS}]+`, "g");
const VOWELS = "aeiouü";

/**
 * The standard syllables of pinyin without tones (the inventory of pypinyin, as catalog domain/pinyin.py
 * `inventory()` builds it: 420 syllables; regenerate with `uv run python -c "from tilhero_catalog.domain.pinyin import
 * inventory; print(' '.join(sorted(inventory())))"` in services/catalog).
 */
const INVENTORY_TEXT =
  "a ai an ang ao ba bai ban bang bao bei ben beng bi bian biang biao bie bin bing bo bong bu ca cai can cang cao ce cei cen ceng cha chai chan chang chao che chen cheng chi chong chou chu chua chuai chuan chuang chui chun chuo ci cong cou cu cuan cui cun cuo da dai dan dang dao de dei den deng di dia dian diao die din ding diu dong dou du duan dui dun duo e ei en eng er fa fan fang fei fen feng fiao fo fou fu ga gai gan gang gao ge gei gen geng gong gou gu gua guai guan guang gui gun guo ha hai han hang hao he hei hen heng hong hou hu hua huai huan huang hui hun huo ji jia jian jiang jiao jie jin jing jiong jiu ju juan jue jun ka kai kan kang kao ke kei ken keng kong kou ku kua kuai kuan kuang kui kun kuo la lai lan lang lao le lei len leng li lia lian liang liao lie lin ling liu lo long lou lu luan lun luo lü lüe ma mai man mang mao me mei men meng mi mian miao mie min ming miu mo mou mu na nai nan nang nao ne nei nen neng ni nia nian niang niao nie nin ning niu nong nou nu nuan nun nuo nü nüe o ou pa pai pan pang pao pei pen peng pi pian piao pie pin ping po pou pu qi qia qian qiang qiao qie qin qing qiong qiu qu quan que qun ran rang rao re ren reng ri rong rou ru rua ruan rui run ruo sa sai san sang sao se sen seng sha shai shan shang shao she shei shen sheng shi shou shu shua shuai shuan shuang shui shun shuo si song sou su suan sui sun suo ta tai tan tang tao te tei teng ti tian tiao tie ting tong tou tu tuan tui tun tuo wa wai wan wang wei wen weng wo wong wu xi xia xian xiang xiao xie xin xing xiong xiu xu xuan xue xun ya yan yang yao ye yi yin ying yo yong you yu yuan yue yun za zai zan zang zao ze zei zen zeng zha zhai zhan zhang zhao zhe zhei zhen zheng zhi zhong zhou zhu zhua zhuai zhuan zhuang zhui zhun zhuo zi zong zou zu zuan zui zun zuo";
export const SYLLABLES: ReadonlySet<string> = new Set(INVENTORY_TEXT.split(" "));

export interface Syllable {
  /** as written (lower case), with the tone mark and the erhua «r» */
  text: string;
  /** without the tone and the erhua «r»: hao, lü */
  base: string;
  /** 1..4; 5 — neutral (no mark) */
  tone: number;
  /** «r» instead of a separate 儿 */
  erhua: boolean;
  /** the first syllable of a joined spelling (after a space, an apostrophe or a mark) */
  first: boolean;
}

export type PinyinReason = "digits" | "chars" | "syllable" | "marks" | "mark_vowel" | "empty";
export class PinyinError extends Error {
  constructor(readonly reason: PinyinReason, readonly detail = "") {
    super(detail ? `${reason}: ${detail}` : reason);
  }
}

/** [the syllable without tone marks in lower case, [(position, tone)] of the marks] */
function toneless(text: string): [string, Array<[number, number]>] {
  const out: string[] = [];
  const marks: Array<[number, number]> = [];
  for (const ch of text.normalize("NFC")) {
    const t = TONED[ch];
    if (t) {
      marks.push([out.length, t[1]]);
      out.push(t[0]);
    } else out.push(ch.toLowerCase());
  }
  return [out.join(""), marks];
}

/** Where the tone mark goes: a or e; in ou — o; else the last vowel. */
export function markPosition(base: string): number {
  for (const v of ["a", "e"]) if (base.includes(v)) return base.indexOf(v);
  if (base.includes("ou")) return base.indexOf("o");
  let at = -1;
  [...base].forEach((ch, i) => VOWELS.includes(ch) && (at = i));
  return at;
}

/** A joined spelling without tones → [(syllable, erhua)]: no a/o/e syllable after the first, fewer erhua, fewer
 *  syllables (the same choice as the catalog). No segmentation — null. */
function segment(chunk: string): Array<[string, boolean]> | null {
  const n = chunk.length;
  const best: Array<[number, number, Array<[string, boolean]>] | null> = Array.from({ length: n + 1 }, () => null);
  best[0] = [0, 0, []];
  for (let i = 0; i < n; i++) {
    const cur = best[i];
    if (!cur) continue;
    for (let j = i + 1; j <= Math.min(n, i + 7); j++) {
      const piece = chunk.slice(i, j);
      const options: Array<[string, boolean]> = [];
      if (SYLLABLES.has(piece)) options.push([piece, false]);
      const stem = piece.slice(0, -1);
      if (piece.length > 1 && piece.endsWith("r") && SYLLABLES.has(stem) && stem !== "er") options.push([stem, true]);
      for (const [syl, er] of options) {
        if (i > 0 && "aoe".includes(syl[0]!)) continue;
        const cand: [number, number, Array<[string, boolean]>] = [cur[0] + (er ? 1 : 0), cur[1] + 1, [...cur[2], [syl, er]]];
        const old = best[j];
        if (!old || cand[0] < old[0] || (cand[0] === old[0] && cand[1] < old[1])) best[j] = cand;
      }
    }
  }
  return best[n]?.[2] ?? null;
}

const DIGIT = /\p{Nd}/u;

/** The syllables of pinyin; not in the format — PinyinError (its reason and the piece at fault). */
export function parse(pinyin: string): Syllable[] {
  const text = pinyin.normalize("NFC");
  if (DIGIT.test(text)) throw new PinyinError("digits");
  const bad = [...new Set([...text].filter((ch) => !ALLOWED_RE.test(ch)))].sort();
  if (bad.length) throw new PinyinError("chars", bad.slice(0, 10).join(" "));
  const out: Syllable[] = [];
  for (const m of text.matchAll(CHUNK_RE)) {
    const chunk = m[0];
    const [base, marks] = toneless(chunk);
    const parts = segment(base);
    if (!parts) throw new PinyinError("syllable", chunk);
    let pos = 0;
    parts.forEach(([syl, er], k) => {
      const width = syl.length + (er ? 1 : 0);
      const own = marks.filter(([p]) => pos <= p && p < pos + width).map(([p, t]) => [p - pos, t] as const);
      if (own.length > 1) throw new PinyinError("marks", chunk.slice(pos, pos + width));
      let tone = 5;
      if (own.length) {
        const [at, t] = own[0]!;
        tone = t;
        if (at !== markPosition(syl)) throw new PinyinError("mark_vowel", chunk.slice(pos, pos + width));
      }
      out.push({ text: chunk.slice(pos, pos + width).toLowerCase(), base: syl, tone, erhua: er, first: k === 0 });
      pos += width;
    });
  }
  if (!out.length) throw new PinyinError("empty");
  return out;
}

/** PINYIN_FORMAT: the reason or null. */
export function problem(pinyin: string): PinyinReason | null {
  try {
    parse(pinyin);
    return null;
  } catch (e) {
    if (e instanceof PinyinError) return e.reason;
    throw e;
  }
}

/** Syllables of a pinyin in the format (null — not in the format). */
export function syllableCount(pinyin: string): { syllables: number; erhua: number } | null {
  try {
    const xs = parse(pinyin);
    return { syllables: xs.length, erhua: xs.filter((x) => x.erhua).length };
  } catch {
    return null;
  }
}

/** PINYIN_MISMATCH: syllables (erhua «r» — for 儿) ≠ hanzi → the counts; null — they match, or not in the format
 *  (that is PINYIN_FORMAT), or the text has digits. */
export function countProblem(text: string, pinyin: string): { syllables: number; erhua: number; hanzi: number } | null {
  const n = syllableCount(pinyin);
  if (!n || DIGIT.test(text)) return null;
  const hanzi = hanziCount(text);
  const er = [...text].filter((ch) => ch === "儿").length;
  if (n.syllables + n.erhua === hanzi && n.erhua <= er) return null;
  return { ...n, hanzi };
}

/** Whether a text is worth a pinyin (has hanzi) — the counters of the editor. */
export const needsPinyin = (text: string): boolean => HANZI_RE.test(text);

/**
 * The helper of the editor: tone digits → tone marks («ni3 hao3» → «nǐ hǎo», «lv4» / «lu:4» → «lǜ», «ma5» / «ma0» →
 * «ma»). Only a run of letters right before a digit 0–5 changes; anything else stays as typed.
 */
export function marksFromDigits(typed: string): string {
  return typed.normalize("NFC").replace(/([a-zA-ZüÜvV:]+)([0-5])/g, (_all, syl: string, d: string) => {
    let s = syl.replace(/u:/g, "ü").replace(/U:/g, "Ü").replace(/v/g, "ü").replace(/V/g, "Ü");
    const tone = Number(d);
    if (tone < 1 || tone > 4) return s;
    const lower = s.toLowerCase();
    const at = markPosition(lower);
    if (at < 0) return s;
    const ch = s[at]!;
    const marked = MARKS[lower[at]!]![tone - 1]!;
    s = s.slice(0, at) + (ch === ch.toUpperCase() && ch !== ch.toLowerCase() ? marked.toUpperCase() : marked) + s.slice(at + 1);
    return s;
  });
}
