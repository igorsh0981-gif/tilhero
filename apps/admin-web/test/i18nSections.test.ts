/**
 * Sprint 9 (stream T): the dictionaries of the sections of sprints 3–8 are lazy chunks (src/i18n/sections.ts); the shell
 * loads the sections of a page together with its code (`lazyPage(() => import(…), [sections] | ALL_SECTIONS)` in
 * src/shell/Shell.tsx).
 * A key of a section that is not loaded would read as the bare key — so this test walks the static import graph of the
 * app and checks:
 * - the start bundle (main.tsx and everything it imports statically) uses only the core dictionary (ru.ts / en.ts);
 * - every page loads every section whose keys any module of its graph uses (literal keys and `prefix.${…}` families);
 * - no module of the app imports a section dictionary statically (that would put it back into the start bundle).
 * The error family `err.${code}` is not followed: a code comes from the API of the screen that made the request, and its
 * section is loaded with that screen; the shared ui (errors.ts, LoadError.tsx) checks `DICTS` and falls back to the text
 * by HTTP status, as for an unknown code. Literal error keys (`t("err.HERO_NOT_FOUND")`) are checked as any key.
 * Dictionaries themselves (src/i18n/*, e.g. the learner texts of learner.ts with their own `rd.*` keys) are not usages.
 */
import { existsSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { SECTION_DICTS } from "../src/i18n/all";
import { ru as core } from "../src/i18n/ru";
import { SECTIONS, type Section } from "../src/i18n/sections";

const SRC = resolve(__dirname, "..", "src");
const rel = (f: string) => relative(SRC, f).split("\\").join("/");

const stripComments = (code: string) => code.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:"'`\\])\/\/.*$/gm, "$1");

function resolveImport(from: string, spec: string): string | null {
  if (!spec.startsWith(".")) return null;
  const base = resolve(dirname(from), spec);
  for (const p of [base, `${base}.ts`, `${base}.tsx`, join(base, "index.ts"), join(base, "index.tsx")]) {
    if (existsSync(p) && statSync(p).isFile() && /\.(ts|tsx)$/.test(p)) return p;
  }
  return null;
}

/** Static value imports and re-exports (type-only ones are erased by TypeScript and do not count). */
function staticDeps(file: string): string[] {
  const code = stripComments(readFileSync(file, "utf8"));
  const out: string[] = [];
  const re = /(?:^|[;\n])\s*(import|export)\s+(type\s+)?([^;]*?)\s*from\s*["']([^"']+)["']|(?:^|[;\n])\s*import\s*["']([^"']+)["']/g;
  for (const m of code.matchAll(re)) {
    const spec = m[4] ?? m[5]!;
    if (m[2]) continue; // import type … / export type …
    const clause = (m[3] ?? "").trim();
    // `import { type A, type B } from` — nothing of the module at run time
    const named = /^\{([\s\S]*)\}$/.exec(clause);
    if (named && named[1]!.split(",").map((s) => s.trim()).filter(Boolean).every((s) => s.startsWith("type "))) continue;
    const p = resolveImport(file, spec);
    if (p) out.push(p);
  }
  return out;
}

function closure(entry: string): Set<string> {
  const seen = new Set<string>();
  const queue = [entry];
  while (queue.length) {
    const f = queue.pop()!;
    if (seen.has(f)) continue;
    seen.add(f);
    queue.push(...staticDeps(f));
  }
  return seen;
}

const coreKeys = new Set(Object.keys(core));
const sectionKeys = Object.fromEntries(SECTIONS.map((s) => [s, Object.keys(SECTION_DICTS[s].ru)])) as Record<Section, string[]>;
const SECTION_FILES = new Set(SECTIONS.flatMap((s) => [join(SRC, "i18n", `ru.${s}.ts`), join(SRC, "i18n", `en.${s}.ts`)]));

/** Sections a module needs: its literal keys that are not in the core, and its `prefix.${…}` families. */
function sectionsUsed(file: string): Map<Section, string[]> {
  const need = new Map<Section, string[]>();
  if (rel(file).startsWith("i18n/")) return need;
  const code = stripComments(readFileSync(file, "utf8"));
  const add = (s: Section, why: string) => need.set(s, [...(need.get(s) ?? []), why]);
  for (const m of code.matchAll(/["'`]([a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z0-9_]+)+)["'`]/g)) {
    const k = m[1]!;
    if (coreKeys.has(k)) continue;
    for (const s of SECTIONS) if (sectionKeys[s].includes(k)) add(s, k);
  }
  // a key built at run time: `gm.cur.${c}`, `mact.${a}.t` — every key of that shape (a value may hold dots: `perm.${p}`)
  for (const m of code.matchAll(/`([a-zA-Z][a-zA-Z0-9_]*\.(?:[a-zA-Z0-9_.]|\$\{[^{}`]*\})*)`/g)) {
    const tpl = m[1]!;
    if (!tpl.includes("${")) continue;
    if (tpl.startsWith("err.")) continue; // the error family (see the header)
    const shape = new RegExp(`^${tpl.split(/\$\{[^{}`]*\}/).map((part) => part.replace(/[.]/g, "\\.")).join("[a-zA-Z0-9_.]+")}$`);
    for (const s of SECTIONS) if (sectionKeys[s].some((k) => shape.test(k))) add(s, tpl);
  }
  return need;
}

/** `lazyPage(() => import("../screens/…").then(…), ["content", …])` of the shell. */
function declaredPages(): Array<{ module: string; sections: Section[] }> {
  const shell = join(SRC, "shell", "Shell.tsx");
  const code = stripComments(readFileSync(shell, "utf8"));
  const out: Array<{ module: string; sections: Section[] }> = [];
  for (const m of code.matchAll(/lazyPage\(\s*\(\)\s*=>\s*import\("([^"]+)"\)[^,]*,\s*(\[[^\]]*\]|ALL_SECTIONS)\s*,?\s*\)/g)) {
    const module = resolveImport(shell, m[1]!);
    expect(module, m[1]).not.toBeNull();
    const sections = m[2] === "ALL_SECTIONS" ? [...SECTIONS] : [...m[2]!.matchAll(/"([a-z]+)"/g)].map((x) => x[1] as Section);
    out.push({ module: module!, sections });
  }
  return out;
}

describe("i18n sections (sprint 9): the app loads every text it shows", () => {
  it("the start bundle (main.tsx) uses only the core dictionary and imports no section", () => {
    const start = closure(join(SRC, "main.tsx"));
    expect(start.size).toBeGreaterThan(20);
    expect([...start].filter((f) => SECTION_FILES.has(f)).map(rel)).toEqual([]);
    expect([...start].map(rel)).not.toContain("i18n/all.ts");
    const bad = [...start].flatMap((f) => [...sectionsUsed(f)].map(([s, why]) => `${rel(f)} → ${s}: ${why.slice(0, 5).join(", ")}`));
    expect(bad).toEqual([]);
  });

  it("every lazy page loads the sections its modules use; no page imports a section dictionary statically", () => {
    const pages = declaredPages();
    expect(pages.length).toBeGreaterThan(25);
    const problems: string[] = [];
    for (const p of pages) {
      const graph = closure(p.module);
      for (const f of graph) if (SECTION_FILES.has(f) || rel(f) === "i18n/all.ts") problems.push(`${rel(p.module)}: imports ${rel(f)}`);
      const need = new Map<Section, string[]>();
      for (const f of graph) for (const [s, why] of sectionsUsed(f)) need.set(s, [...(need.get(s) ?? []), `${rel(f)}: ${why[0]}`]);
      for (const [s, why] of need) if (!p.sections.includes(s)) problems.push(`${rel(p.module)} needs "${s}" (${why.slice(0, 3).join("; ")})`);
      // and nothing extra: a section nobody on the page uses is a download for nothing
      for (const s of p.sections) if (!need.has(s)) problems.push(`${rel(p.module)} loads "${s}", no module of the page uses it`);
    }
    expect(problems).toEqual([]);
  });

  it("the sections are disjoint from the core (the old merge order: the core won — nothing to win now)", () => {
    for (const s of SECTIONS) {
      expect(sectionKeys[s].filter((k) => coreKeys.has(k)), s).toEqual([]);
      expect(Object.keys(SECTION_DICTS[s].en).sort(), `${s}: EN = RU keys`).toEqual([...sectionKeys[s]].sort());
    }
  });
});
