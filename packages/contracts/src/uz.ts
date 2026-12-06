/**
 * Узбекский текст: апострофы, ключ сравнения, письмо, основа слова (спринт 11, docs/sprint11/INTERNAL_API.md §0, §2).
 *
 * Зеркало `tilhero_common.uz` (packages/py-common/src/tilhero_common/uz.py) — правила одни для всех: admin-web
 * (проверки-зеркала и «Привести апострофы»), Mini App (быстрые клавиши oʻ gʻ ʼ, подсказка «Пишите латиницей»),
 * telegram-bff (текст озвучки uz-*). Одинаковость с Python проверяют общие тест-векторы
 * `packages/contracts/uz-text-cases.json` (test/uz.test.ts этого пакета и tests/test_uz.py py-common). Имена — как в
 * Python в camelCase: canon, uzKey (uz_key), stripApostrophes, scriptIssue, scriptSuspect, apostropheIssues, stems,
 * containsWord. Чистые функции без импортов и ввода-вывода.
 *
 * Канон апострофов (К2): `ʻ` U+02BB — в `oʻ`, `gʻ`; `ʼ` U+02BC — тутук белгиси (`sanʼat`, `maʼno`, `moʼjiza`).
 * Апострофоподобные знаки ввода: `'` U+0027, `‘` U+2018, `’` U+2019, `` ` `` U+0060, `´` U+00B4, `ʻ`, `ʼ`.
 *
 *  - canon — приведение текста к канону по позиции: знак в начале слова (перед ним не буква) — кавычка, убирается;
 *    после `o O g G` — `ʻ`; после другой буквы — `ʼ`. Регистр и остальной текст не меняются; несколько знаков подряд —
 *    один знак. Явный `ʼ` после o/g сохраняется (`moʼjiza` — тутук): canon переписывает текст и не портит исключения.
 *  - uzKey — ключ сравнения обеих сторон (контент и ввод ученика): NFC → апострофы по позиции без исключений (после
 *    o/g — всегда `ʻ`: `moʼjiza` и `mo'jiza` совпадают) → нижний регистр → схлопнутые пробелы → без концевых `. ! ? …`
 *    и кавычек по краям.
 *  - stripApostrophes — ключ без `ʻ ʼ`: только «почти верно» (ученик пропустил апостроф, Уточнение 2).
 *  - scriptIssue / scriptSuspect — письмо (коды catalog UZ_SCRIPT / UZ_SCRIPT_SUSPECT).
 *  - apostropheIssues — апострофы контента (UZ_APOSTROPHE / UZ_APOSTROPHE_SUSPECT); исключение — слово, которое
 *    начинается с основы списка TUTUK_EXCEPTIONS (`moʼjizalar`, `moʼljal`).
 *  - stems / containsWord — слово в примере с учётом аффиксов (К3, §3.4, Уточнение 3): проверка сида, админка,
 *    перевод по тапу; уроки и повторения словоформы не разбирают.
 */

/** ʻ — oʻ, gʻ */
export const OKINA = "ʻ";
/** ʼ — тутук белгиси */
export const TUTUK = "ʼ";
/** Апострофоподобные знаки ввода (§0): ' ‘ ’ ` ´ ʻ ʼ */
export const APOSTROPHE_LIKE = "'‘’`´ʻʼ";
/** Не-канонические знаки в контенте (ошибка UZ_APOSTROPHE). */
export const NON_CANONICAL = "'‘’`´";
/** Слова с тутуком после o (`ʼ` после o/g в них — не предупреждение); сравнение — по началу слова. */
export const TUTUK_EXCEPTIONS: readonly string[] = [
  "moʼjiza", "moʼtadil", "moʼmin", "moʼl", "moʼjaz", "moʼtabar",
];
/** Короткие аффиксы основы короче MIN_STEM знаков (§3.4). */
export const SHORT_AFFIXES: readonly string[] = [
  "ni", "ga", "da", "dan", "ning", "lar", "im", "ing", "i", "si", "m", "miz", "ngiz", "man", "san", "mi",
];
/** Основа не короче — словоформа подходит, если начинается с основы. */
export const MIN_STEM = 3;

/** Ошибка письма: кириллица, иероглифы, буквы вне узбекской латиницы. */
export type UzScriptIssue = "cyrillic" | "hanzi" | "foreign_letter";
/** Предупреждение письма: `c` не в `ch`, буква `w`. */
export type UzScriptSuspect = "c_not_ch" | "letter_w";
/** Ошибки апострофов: не-канонический знак, `ʻ` не после o/g. */
export type UzApostropheError = "non_canonical" | "okina_position";
/** Предупреждение апострофов: `ʼ` после o/g вне исключений. */
export type UzApostropheWarning = "tutuk_after_og";
/** Итог apostropheIssues: коды без повторов, в постоянном порядке. */
export interface UzApostropheIssues {
  errors: UzApostropheError[];
  warnings: UzApostropheWarning[];
}

const OG = "oOgG";
const VOWELS = "aeiou";
const DROP_VOWELS = "iua";
// пробелы — явным списком (одинаково с Python: у \s в Python и JS разные наборы)
const WS = "[ \\t\\n\\r\\f\\v\\u00a0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000\\ufeff]";
const WS_RUN = new RegExp(`${WS}+`, "gu");
const ALTERNATIVES = new RegExp(`${WS}+/${WS}+`, "u");
const TRAILING = ".!?…";
const EDGE_QUOTES = "\"«»“”„";
const CYRILLIC = /[Ѐ-ԯᲀ-᲏ⷠ-ⷿꙀ-ꚟ]/u;
const HANZI = /[〇㐀-䶿一-鿿豈-﫿\u{20000}-\u{3ffff}]/u;
const LETTER = /^\p{L}$/u; // Lu Ll Lt Lm Lo — как category L в Python; ʻ и ʼ — буквы-модификаторы (Lm)
const MARK = /^\p{M}$/u;
const NUMBER = /^\p{N}$/u;

const isLetter = (ch: string): boolean => LETTER.test(ch);
const nfc = (text: string): string => text.normalize("NFC");

/** Апострофоподобные знаки по позиции; серия знаков подряд — один знак. Работает по кодовым точкам. */
function apostrophes(text: string, keepTutuk: boolean): string {
  const chars = Array.from(text);
  const out: string[] = [];
  let i = 0;
  while (i < chars.length) {
    const ch = chars[i]!;
    if (!APOSTROPHE_LIKE.includes(ch)) {
      out.push(ch);
      i += 1;
      continue;
    }
    let j = i;
    while (j < chars.length && APOSTROPHE_LIKE.includes(chars[j]!)) j += 1;
    const prev = i > 0 ? chars[i - 1]! : "";
    if (prev && isLetter(prev)) {
      if (OG.includes(prev)) {
        const explicitTutuk = keepTutuk && chars.slice(i, j).every((c) => c === TUTUK);
        out.push(explicitTutuk ? TUTUK : OKINA);
      } else {
        out.push(TUTUK);
      }
    }
    // в начале слова (перед знаком не буква) — кавычка: убирается
    i = j;
  }
  return out.join("");
}

/** NFC и канон апострофов по позиции (регистр сохраняется; явный `ʼ` после o/g — сохраняется). */
export function canon(text: string): string {
  return apostrophes(nfc(text), true);
}

function stripEdges(text: string): string {
  let prev: string | null = null;
  while (prev !== text) {
    prev = text;
    text = text.replace(/^ +| +$/g, "");
    if (text && TRAILING.includes(text.slice(-1))) text = text.slice(0, -1);
    if (text && EDGE_QUOTES.includes(text.charAt(0))) text = text.slice(1);
    if (text && EDGE_QUOTES.includes(text.slice(-1))) text = text.slice(0, -1);
  }
  return text;
}

/** Ключ сравнения (§0): NFC → апострофы по позиции → нижний регистр → пробелы → без концевых . ! ? … и кавычек. */
export function uzKey(text: string): string {
  const key = apostrophes(nfc(text), false).toLowerCase();
  return stripEdges(key.replace(WS_RUN, " "));
}

/** Ключ без апострофов (`oʻzbek` → `ozbek`) — только для «почти верно». */
export function stripApostrophes(key: string): string {
  return Array.from(key).filter((ch) => !APOSTROPHE_LIKE.includes(ch)).join("");
}

/** Ошибка письма или null: кириллица → иероглифы → буквы вне узбекской латиницы (ş ğ ç ö ü ı, любые с диакритикой,
 *  отдельные диакритические знаки). Цифры, знаки препинания, `ʻ ʼ` и апострофы — не ошибка письма. */
export function scriptIssue(text: string): UzScriptIssue | null {
  let cyrillic = false;
  let hanzi = false;
  let foreign = false;
  for (const ch of nfc(text)) {
    if (CYRILLIC.test(ch)) cyrillic = true;
    else if (HANZI.test(ch)) hanzi = true;
    else if (ch === OKINA || ch === TUTUK || (ch >= "a" && ch <= "z") || (ch >= "A" && ch <= "Z")) continue;
    else if (isLetter(ch) || MARK.test(ch)) foreign = true;
  }
  if (cyrillic) return "cyrillic";
  if (hanzi) return "hanzi";
  return foreign ? "foreign_letter" : null;
}

/** Предупреждение письма или null: `c` не в `ch` → буква `w`. */
export function scriptSuspect(text: string): UzScriptSuspect | null {
  const chars = Array.from(nfc(text));
  const cAlone = chars.some((ch, i) => (ch === "c" || ch === "C") && chars[i + 1] !== "h" && chars[i + 1] !== "H");
  if (cAlone) return "c_not_ch";
  return chars.some((ch) => ch === "w" || ch === "W") ? "letter_w" : null;
}

function wordAt(chars: readonly string[], i: number): string {
  let start = i;
  let end = i + 1;
  while (start > 0 && isLetter(chars[start - 1]!)) start -= 1;
  while (end < chars.length && isLetter(chars[end]!)) end += 1;
  return chars.slice(start, end).join("").toLowerCase();
}

/** Апострофы текста контента: ошибки — не-канонический знак (' ‘ ’ ` ´), `ʻ` не после o/g; предупреждение — `ʼ`
 *  после o/g в слове, которое не начинается с исключения (TUTUK_EXCEPTIONS). */
export function apostropheIssues(text: string): UzApostropheIssues {
  const chars = Array.from(nfc(text));
  let nonCanonical = false;
  let okinaPosition = false;
  let tutukAfterOg = false;
  for (let i = 0; i < chars.length; i += 1) {
    const ch = chars[i]!;
    const prev = i > 0 ? chars[i - 1]! : "";
    if (NON_CANONICAL.includes(ch)) nonCanonical = true;
    else if (ch === OKINA) okinaPosition ||= !(prev && OG.includes(prev));
    else if (ch === TUTUK && prev && OG.includes(prev)) {
      const word = wordAt(chars, i);
      tutukAfterOg ||= !TUTUK_EXCEPTIONS.some((ex) => word.startsWith(ex));
    }
  }
  const errors: UzApostropheError[] = [];
  if (nonCanonical) errors.push("non_canonical");
  if (okinaPosition) errors.push("okina_position");
  return { errors, warnings: tutukAfterOg ? ["tutuk_after_og"] : [] };
}

/** Начало согласной, которая кончается в позиции end (`gʻ` — одна согласная, `oʻ` — гласная), иначе null. */
function consonantEnd(chars: readonly string[], end: number): number | null {
  if (end < 0) return null;
  const ch = chars[end]!;
  if (ch === OKINA) return end >= 1 && chars[end - 1] === "g" ? end - 1 : null;
  if (ch === TUTUK) return end;
  return isLetter(ch) && !VOWELS.includes(ch) ? end : null;
}

/** Выпадение гласной последнего слога у слов …C[iua]C длиной ≥ 4: oʻgʻil → oʻgʻl, burun → burn. */
function vowelDrop(word: string): string | null {
  const chars = Array.from(word);
  if (chars.length < 4) return null;
  const last = consonantEnd(chars, chars.length - 1);
  if (last === null) return null;
  const vowel = last - 1;
  if (vowel < 1 || !DROP_VOWELS.includes(chars[vowel]!) || consonantEnd(chars, vowel - 1) === null) return null;
  return [...chars.slice(0, vowel), ...chars.slice(vowel + 1)].join("");
}

/** Варианты основы слова (по ключу uzKey, без повторов): само слово; глагол на -moq — без -moq; конечные k → g,
 *  q → gʻ; выпадение гласной последнего слога (§3.4). */
export function stems(word: string): string[] {
  const w = uzKey(word);
  const out = [w];
  if (Array.from(w).length > 3 && w.endsWith("moq")) out.push(w.slice(0, -3));
  if (w.endsWith("k")) out.push(`${w.slice(0, -1)}g`);
  if (w.endsWith("q")) out.push(`${w.slice(0, -1)}g${OKINA}`);
  const dropped = vowelDrop(w);
  if (dropped) out.push(dropped);
  const unique: string[] = [];
  for (const s of out) if (s && !unique.includes(s)) unique.push(s);
  return unique;
}

/** Слова ключа: буквы (с `ʻ ʼ`) и цифры, дефис внутри слова (`tez-tez` — одно слово). */
function words(key: string): string[] {
  const out: string[] = [];
  let cur: string[] = [];
  const flush = () => {
    const word = cur.join("").replace(/-+$/, "");
    if (word) out.push(word);
    cur = [];
  };
  for (const ch of key) {
    if (isLetter(ch) || NUMBER.test(ch)) cur.push(ch);
    else if (ch === "-" && cur.length > 0) cur.push(ch);
    else flush();
  }
  flush();
  return out;
}

function formMatches(token: string, word: string): boolean {
  return stems(word).some((stem) =>
    Array.from(stem).length >= MIN_STEM
      ? token.startsWith(stem)
      : token === stem || SHORT_AFFIXES.some((affix) => token === stem + affix));
}

/** Есть ли слово в тексте с учётом аффиксов (К3): варианты слова через « / » и формы `forms`; у многословного слова
 *  все слова, кроме последнего, совпадают точно, последнее — по основе (stems). */
export function containsWord(text: string, word: string, forms: readonly string[] = []): boolean {
  const tokens = words(uzKey(text));
  const variants = [...word.split(ALTERNATIVES).filter((p) => p.trim()), ...forms];
  for (const variant of variants) {
    const want = words(uzKey(variant));
    if (want.length === 0) continue;
    const head = want.slice(0, -1);
    const last = want[want.length - 1]!;
    for (let i = 0; i + want.length <= tokens.length; i += 1) {
      if (head.every((h, k) => tokens[i + k] === h) && formMatches(tokens[i + head.length]!, last)) return true;
    }
  }
  return false;
}
