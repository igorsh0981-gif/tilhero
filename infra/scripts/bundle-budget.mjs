#!/usr/bin/env node
/**
 * Бюджет размера сборки Vite (спринт 9, поток T; CI — шаг «Bundle budget» после `npm run build`).
 *
 *   node infra/scripts/bundle-budget.mjs <dist> --initial-gzip-kb <N> [--chunk-gzip-kb <M>]
 *
 * Начальная загрузка — то, что браузер берёт до первого экрана: `<script type="module" src>` и
 * `<link rel="modulepreload" href>` из dist/index.html плюс их статические импорты (`import … from "./x.js"`,
 * `import "./x.js"`) по цепочке. Ленивые чанки (`import("./x.js")`) сюда не входят. Размер — gzip -9 каждого файла.
 *
 * Падает (код 1), если JS начальной загрузки после gzip больше N кБ или любой отдельный JS-чанк больше M кБ; печатает
 * таблицу, чтобы регресс было видно в логе CI. Без зависимостей — только node:fs / node:zlib.
 */
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { join, posix, relative, resolve } from "node:path";
import { gzipSync } from "node:zlib";
import { fileURLToPath } from "node:url";

const KB = 1024;
const gz = (buf) => gzipSync(buf, { level: 9 }).length;

/** Static imports of a built ES module (Rollup output: `from"./x.js"`, `import"./x.js"`), resolved to dist paths. */
export function staticImports(code, fromPath) {
  const out = new Set();
  // `import("./x.js")` (a lazy chunk) does not match: a quote must follow `import` / `from` directly
  for (const m of code.matchAll(/(?:\bfrom\s*|\bimport\s*)["'](\.{1,2}\/[^"']+\.js)["']/g)) {
    out.add(posix.normalize(posix.join(posix.dirname(fromPath), m[1])));
  }
  return [...out];
}

/** Entry scripts and modulepreload links of index.html (paths relative to dist, without the leading "/"). */
export function htmlEntries(html) {
  const out = [];
  for (const m of html.matchAll(/<script\b[^>]*\btype="module"[^>]*\bsrc="([^"]+)"/g)) out.push(m[1]);
  for (const m of html.matchAll(/<link\b[^>]*\brel="modulepreload"[^>]*\bhref="([^"]+)"/g)) out.push(m[1]);
  return out.filter((p) => p.startsWith("/") && !p.startsWith("//")).map((p) => p.replace(/^\/+/, ""));
}

/** Sizes of the build: the initial JS (with its static imports) and every JS chunk. */
export function measure(dist) {
  const index = join(dist, "index.html");
  if (!existsSync(index)) throw new Error(`${index} не найден — сначала npm run build`);
  const initial = new Set();
  const queue = htmlEntries(readFileSync(index, "utf8"));
  while (queue.length) {
    const p = queue.shift();
    if (initial.has(p)) continue;
    const file = join(dist, p);
    if (!existsSync(file)) throw new Error(`index.html ссылается на ${p}, а файла нет`);
    initial.add(p);
    queue.push(...staticImports(readFileSync(file, "utf8"), p));
  }
  const assets = join(dist, "assets");
  const chunks = (existsSync(assets) ? readdirSync(assets) : [])
    .filter((f) => f.endsWith(".js"))
    .map((f) => {
      const p = posix.join("assets", f);
      const buf = readFileSync(join(dist, p));
      return { path: p, raw: buf.length, gzip: gz(buf), initial: initial.has(p) };
    })
    .sort((a, b) => b.gzip - a.gzip);
  for (const p of initial) {
    if (!chunks.some((c) => c.path === p)) {
      const buf = readFileSync(join(dist, p));
      chunks.push({ path: p, raw: buf.length, gzip: gz(buf), initial: true });
    }
  }
  const init = chunks.filter((c) => c.initial);
  return {
    chunks,
    initial: { files: init.map((c) => c.path), raw: init.reduce((n, c) => n + c.raw, 0), gzip: init.reduce((n, c) => n + c.gzip, 0) },
    total: { raw: chunks.reduce((n, c) => n + c.raw, 0), gzip: chunks.reduce((n, c) => n + c.gzip, 0) },
  };
}

/** Budget check: problems as text lines (empty — within the budget). */
export function check(m, { initialGzipKb, chunkGzipKb }) {
  const problems = [];
  if (m.initial.gzip > initialGzipKb * KB) {
    problems.push(`начальный JS ${(m.initial.gzip / KB).toFixed(1)} кБ gzip > бюджета ${initialGzipKb} кБ (${m.initial.files.join(", ")})`);
  }
  if (chunkGzipKb != null) {
    for (const c of m.chunks) if (c.gzip > chunkGzipKb * KB) problems.push(`чанк ${c.path} ${(c.gzip / KB).toFixed(1)} кБ gzip > ${chunkGzipKb} кБ`);
  }
  return problems;
}

function arg(argv, name) {
  const i = argv.indexOf(name);
  if (i < 0) return undefined;
  const v = Number(argv[i + 1]);
  if (!Number.isFinite(v) || v <= 0) throw new Error(`${name}: ожидается число кБ`);
  return v;
}

function main(argv) {
  const dist = argv[0];
  const initialGzipKb = arg(argv, "--initial-gzip-kb");
  if (!dist || dist.startsWith("--") || initialGzipKb == null) {
    console.error("usage: bundle-budget.mjs <dist> --initial-gzip-kb <N> [--chunk-gzip-kb <M>]");
    return 2;
  }
  const chunkGzipKb = arg(argv, "--chunk-gzip-kb");
  const m = measure(resolve(dist));
  const f = (n) => (n / KB).toFixed(1).padStart(8);
  console.log(`${relative(process.cwd(), resolve(dist)) || "."}: ${m.chunks.length} JS-чанков, всего ${f(m.total.raw)} кБ /${f(m.total.gzip)} кБ gzip`);
  console.log("      raw кБ   gzip кБ  файл");
  for (const c of m.chunks.slice(0, 12)) console.log(`${f(c.raw)}  ${f(c.gzip)}  ${c.path}${c.initial ? "  ← начальная загрузка" : ""}`);
  if (m.chunks.length > 12) console.log(`    … ещё ${m.chunks.length - 12}`);
  console.log(`начальный JS: ${f(m.initial.raw)} кБ /${f(m.initial.gzip)} кБ gzip (бюджет ${initialGzipKb} кБ gzip)`);
  const problems = check(m, { initialGzipKb, chunkGzipKb });
  for (const p of problems) console.error(`::error title=bundle budget::${p}`);
  return problems.length ? 1 : 0;
}

if (process.argv[1] && resolve(process.argv[1]) === resolve(fileURLToPath(import.meta.url))) {
  try {
    process.exitCode = main(process.argv.slice(2));
  } catch (e) {
    console.error(`::error title=bundle budget::${e instanceof Error ? e.message : String(e)}`);
    process.exitCode = 1;
  }
}

