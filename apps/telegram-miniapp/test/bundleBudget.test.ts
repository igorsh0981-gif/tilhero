/**
 * Sprint 9 (stream T): the size budget of the build (infra/scripts/bundle-budget.mjs, CI «Bundle budget»). The start
 * load is index.html's module script and modulepreload links with their static imports — lazy chunks are not in it.
 */
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterAll, describe, expect, it } from "vitest";
import { check, htmlEntries, measure, staticImports } from "../../../infra/scripts/bundle-budget.mjs";

const dist = mkdtempSync(join(tmpdir(), "budget-"));
afterAll(() => rmSync(dist, { recursive: true, force: true }));

function file(path: string, text: string) {
  mkdirSync(join(dist, path, ".."), { recursive: true });
  writeFileSync(join(dist, path), text);
}

describe("bundle budget", () => {
  file("index.html", '<script type="module" crossorigin src="/assets/index-a.js"></script>\n<link rel="modulepreload" crossorigin href="/assets/vendor-b.js">\n<script src="/theme-boot.js"></script>');
  file("assets/index-a.js", `import{r as e}from"./vendor-b.js";import"./shared-c.js";const L=()=>import("./Screen-d.js");${"x".repeat(5000)}`);
  file("assets/vendor-b.js", "export const r=1;" + "y".repeat(3000));
  file("assets/shared-c.js", 'import"./vendor-b.js";export const s=2;');
  file("assets/Screen-d.js", 'import{s}from"./shared-c.js";export const Screen=()=>s;' + "z".repeat(90000));

  it("follows the entry, its modulepreload links and their static imports; a lazy chunk is not the start load", () => {
    expect(htmlEntries('<script type="module" src="/assets/a.js"></script><link rel="modulepreload" href="/assets/b.js"><script src="https://telegram.org/x.js"></script>')).toEqual(["assets/a.js", "assets/b.js"]);
    expect(staticImports('import{a}from"./x.js";import"./y.js";import("./lazy.js");export{b}from"../z.js"', "assets/m.js").sort()).toEqual(["assets/x.js", "assets/y.js", "z.js"]);
    const m = measure(dist);
    expect(m.initial.files.sort()).toEqual(["assets/index-a.js", "assets/shared-c.js", "assets/vendor-b.js"]);
    expect(m.chunks.find((c) => c.path === "assets/Screen-d.js")!.initial).toBe(false);
    expect(m.initial.gzip).toBeGreaterThan(0);
    expect(m.initial.gzip).toBeLessThan(m.total.gzip);
  });

  it("fails over the budget of the start load or of a single chunk, passes within it", () => {
    const m = measure(dist);
    expect(check(m, { initialGzipKb: 50 })).toEqual([]);
    expect(check(m, { initialGzipKb: 0.01 })[0]).toMatch(/^начальный JS .* кБ gzip > бюджета 0.01 кБ/);
    expect(check(m, { initialGzipKb: 50, chunkGzipKb: 0.05 }).some((p) => p.includes("assets/Screen-d.js"))).toBe(true);
  });

  it("a build without index.html or with a missing file is an error, not a pass", () => {
    expect(() => measure(join(dist, "nope"))).toThrow(/npm run build/);
    file("broken/index.html", '<script type="module" src="/assets/gone.js"></script>');
    expect(() => measure(join(dist, "broken"))).toThrow(/assets\/gone\.js/);
  });
});
