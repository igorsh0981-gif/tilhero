/**
 * Узбекский текст (спринт 11, INTERNAL_API §0, §2): @tilhero/contracts/uz по общим тест-векторам
 * packages/contracts/uz-text-cases.json — тот же файл читает packages/py-common/tests/test_uz.py (tilhero_common.uz),
 * поэтому зеркала админки и Mini App считают так же, как catalog, memory, lessons и assessment.
 */
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  APOSTROPHE_LIKE,
  MIN_STEM,
  NON_CANONICAL,
  OKINA,
  SHORT_AFFIXES,
  TUTUK,
  TUTUK_EXCEPTIONS,
  apostropheIssues,
  canon,
  containsWord,
  scriptIssue,
  scriptSuspect,
  stems,
  stripApostrophes,
  uzKey,
} from "../src/uz.js";

interface IoCase<O> { in: string; out: O; note?: string }
interface Cases {
  constants: {
    OKINA: string; TUTUK: string; APOSTROPHE_LIKE: string; NON_CANONICAL: string; TUTUK_EXCEPTIONS: string[];
    SHORT_AFFIXES: string[]; MIN_STEM: number;
  };
  canon: IoCase<string>[];
  uz_key: IoCase<string>[];
  compare: Array<{ a: string; b: string; equal: boolean; almost: boolean }>;
  strip_apostrophes: IoCase<string>[];
  script_issue: IoCase<string | null>[];
  script_suspect: IoCase<string | null>[];
  apostrophe_issues: Array<{ in: string; errors: string[]; warnings: string[] }>;
  stems: IoCase<string[]>[];
  contains_word: Array<{ text: string; word: string; forms: string[]; out: boolean }>;
}

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const CASES = JSON.parse(readFileSync(join(root, "uz-text-cases.json"), "utf8")) as Cases;
const name = (i: number, s: string) => `${i}: ${JSON.stringify(s).slice(0, 50)}`;

describe("uz-text-cases.json — общие векторы с tilhero_common.uz", () => {
  it("константы совпадают с контрактом", () => {
    const k = CASES.constants;
    expect([OKINA, TUTUK]).toEqual([k.OKINA, k.TUTUK]);
    expect([OKINA, TUTUK]).toEqual(["ʻ", "ʼ"]);
    expect(APOSTROPHE_LIKE).toBe(k.APOSTROPHE_LIKE);
    expect(NON_CANONICAL).toBe(k.NON_CANONICAL);
    expect([...TUTUK_EXCEPTIONS]).toEqual(k.TUTUK_EXCEPTIONS);
    expect([...SHORT_AFFIXES]).toEqual(k.SHORT_AFFIXES);
    expect(MIN_STEM).toBe(k.MIN_STEM);
  });

  describe("canon", () => {
    CASES.canon.forEach((c, i) => it(name(i, c.in), () => {
      expect(canon(c.in)).toBe(c.out);
      expect(canon(c.out)).toBe(c.out); // идемпотентность
      expect(uzKey(c.out)).toBe(uzKey(c.in)); // канон не меняет ключ
      expect(apostropheIssues(c.out).errors).toEqual([]); // после канона ошибок апострофов нет
    }));
  });

  describe("uzKey", () => {
    CASES.uz_key.forEach((c, i) => it(name(i, c.in), () => {
      expect(uzKey(c.in)).toBe(c.out);
      expect(uzKey(c.out)).toBe(c.out);
    }));
  });

  describe("сравнение: верно и «почти»", () => {
    CASES.compare.forEach((c, i) => it(name(i, `${c.a} | ${c.b}`), () => {
      const [ka, kb] = [uzKey(c.a), uzKey(c.b)];
      expect(ka === kb).toBe(c.equal);
      expect(stripApostrophes(ka) === stripApostrophes(kb)).toBe(c.almost);
    }));
  });

  describe("stripApostrophes", () => {
    CASES.strip_apostrophes.forEach((c, i) => it(name(i, c.in), () => expect(stripApostrophes(c.in)).toBe(c.out)));
  });

  describe("scriptIssue", () => {
    CASES.script_issue.forEach((c, i) => it(name(i, c.in), () => expect(scriptIssue(c.in)).toBe(c.out)));
  });

  describe("scriptSuspect", () => {
    CASES.script_suspect.forEach((c, i) => it(name(i, c.in), () => expect(scriptSuspect(c.in)).toBe(c.out)));
  });

  describe("apostropheIssues", () => {
    CASES.apostrophe_issues.forEach((c, i) => it(name(i, c.in), () => {
      expect(apostropheIssues(c.in)).toEqual({ errors: c.errors, warnings: c.warnings });
    }));
  });

  describe("stems", () => {
    CASES.stems.forEach((c, i) => it(name(i, c.in), () => expect(stems(c.in)).toEqual(c.out)));
  });

  describe("containsWord", () => {
    CASES.contains_word.forEach((c, i) => it(name(i, `${c.word} ⊂ ${c.text}`), () => {
      expect(containsWord(c.text, c.word, c.forms)).toBe(c.out);
    }));
  });
});
