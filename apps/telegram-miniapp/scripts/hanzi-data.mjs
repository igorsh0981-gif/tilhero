#!/usr/bin/env node
/**
 * Sprint 10 (К11, AT-120): stroke-order data of «Как пишется» — public/hanzi/<иероглиф>.json.
 *
 * Collects the characters of the WORDS of the Chinese content (key words of the lessons, words of the word sets) from
 * services/catalog/migrations/seed/zh/** and copies their files from hanzi-writer-data (a devDependency; Arphic Public
 * License — its text goes next to the data: public/hanzi/ARPHICPL.TXT). public/hanzi/index.json — the sorted list of
 * the characters that have a file (the Mini App shows the button only for words whose every character is in it).
 * Files of characters no longer in the content are removed. The result is committed (the Docker build of the Mini App
 * sees only apps/telegram-miniapp); run again when the seed changes: `npm run hanzi-data`.
 *
 *   node scripts/hanzi-data.mjs           — write public/hanzi/
 *   node scripts/hanzi-data.mjs --check   — exit 1 if public/hanzi/ is not up to date (CI, test/sprint10.test.tsx)
 */
import { createRequire } from "node:module";
import { copyFileSync, existsSync, mkdirSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const APP = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const SEED = resolve(APP, "../../services/catalog/migrations/seed/zh");
const OUT = join(APP, "public/hanzi");
const HAN = /[㐀-䶿一-鿿豈-﫿]/gu;
const KEEP = new Set(["index.json", "ARPHICPL.TXT"]);

function jsonFiles(dir) {
  const out = [];
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) out.push(...jsonFiles(p));
    else if (name.endsWith(".json")) out.push(p);
  }
  return out.sort();
}

/** The characters of the words of the content: lessons[].key_words[].en, word_sets[].words[].en. */
export function collectChars(seedDir = SEED) {
  const chars = new Set();
  const add = (text) => {
    if (typeof text === "string") for (const c of text.match(HAN) ?? []) chars.add(c);
  };
  for (const f of jsonFiles(seedDir)) {
    const data = JSON.parse(readFileSync(f, "utf8"));
    for (const item of Array.isArray(data) ? data : []) {
      for (const k of item?.key_words ?? []) add(k?.en);
      for (const w of item?.words ?? []) add(w?.en);
    }
  }
  return [...chars].sort();
}

function dataDir() {
  const require = createRequire(import.meta.url);
  return dirname(require.resolve("hanzi-writer-data/package.json"));
}

function main() {
  const check = process.argv.includes("--check");
  if (!existsSync(SEED)) {
    console.error(`no Chinese seed: ${SEED}`);
    process.exit(1);
  }
  const src = dataDir();
  const wanted = collectChars();
  const have = wanted.filter((c) => existsSync(join(src, `${c}.json`)));
  const missing = wanted.filter((c) => !have.includes(c));
  const index = `${JSON.stringify(have)}\n`;
  const license = readFileSync(join(src, "ARPHICPL.TXT"));

  if (check) {
    const problems = [];
    if (!existsSync(join(OUT, "index.json")) || readFileSync(join(OUT, "index.json"), "utf8") !== index) problems.push("index.json");
    if (!existsSync(join(OUT, "ARPHICPL.TXT"))) problems.push("ARPHICPL.TXT");
    for (const c of have) {
      const p = join(OUT, `${c}.json`);
      if (!existsSync(p) || !readFileSync(p).equals(readFileSync(join(src, `${c}.json`)))) problems.push(`${c}.json`);
    }
    const extra = existsSync(OUT) ? readdirSync(OUT).filter((n) => !KEEP.has(n) && !have.includes(n.replace(/\.json$/, ""))) : [];
    problems.push(...extra.map((n) => `extra ${n}`));
    if (problems.length) {
      console.error(`public/hanzi is not up to date (${problems.length}): ${problems.slice(0, 10).join(", ")} — run npm run hanzi-data`);
      process.exit(1);
    }
    console.log(`public/hanzi is up to date: ${have.length} characters`);
    return;
  }

  mkdirSync(OUT, { recursive: true });
  for (const n of readdirSync(OUT)) if (!KEEP.has(n) && !have.includes(n.replace(/\.json$/, ""))) rmSync(join(OUT, n));
  for (const c of have) copyFileSync(join(src, `${c}.json`), join(OUT, `${c}.json`));
  writeFileSync(join(OUT, "index.json"), index);
  writeFileSync(join(OUT, "ARPHICPL.TXT"), license);
  console.log(`public/hanzi: ${have.length} characters${missing.length ? `; no data for ${missing.length}: ${missing.join(" ")}` : ""}`);
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) main();
