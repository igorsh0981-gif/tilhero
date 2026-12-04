import type { FullConfig } from "@playwright/test";

/**
 * globalSetup (sprint 9, stream T): warms the Vite dev server up before the first test. Vite transforms a module on its
 * first request, and the sections are lazy chunks: the first visit of a section by any worker paid for the whole
 * section graph (hundreds of modules, seconds on a busy CI runner), so the first assertion after a navigation could miss
 * its 7 s expect timeout (AT-29 and others failed only on a cold server, 3 of 10 with --repeat-each and 3 workers).
 *
 * The crawl follows every import of the transformed modules from the entry, static and dynamic (`import("/src/…")`
 * of the lazy sections), and the pre-bundled dependencies — so the optimizer has finished and every transform is cached
 * before a browser asks. Nothing is asserted here: a module that fails to transform fails its own test.
 */
export default async function warmup(config: FullConfig): Promise<void> {
  const base = config.projects[0]?.use.baseURL;
  if (!base) return;
  const started = Date.now();
  const seen = new Set<string>();
  const queue: string[] = [];
  const add = (spec: string, from: string) => {
    // Vite rewrites imports to absolute paths; a relative one is followed only as a module file (text inside the
    // pre-bundled React, like «import MyComponent from './MyComponent'», is not an import)
    if (!spec.startsWith("/") && !/^\.\.?\/[^"']+\.(?:js|mjs|ts|tsx|css)(?:\?[^"']*)?$/.test(spec)) return;
    const url = new URL(spec, new URL(from, base));
    if (url.origin !== new URL(base).origin || /\.(woff2?|png|webp|svg|jpe?g)$/.test(url.pathname)) return;
    const key = url.pathname + url.search;
    if (seen.has(key)) return;
    seen.add(key);
    queue.push(key);
  };
  const html = await (await fetch(base)).text();
  for (const m of html.matchAll(/<script[^>]+type="module"[^>]+src="([^"]+)"/g)) add(m[1]!, "/");
  const IMPORTS = /(?:\bfrom\s*|\bimport\s*\(\s*|\bimport\s+)["']([^"']+)["']/g;
  const worker = async () => {
    for (let path = queue.shift(); path; path = queue.shift()) {
      const res = await fetch(new URL(path, base)).catch(() => null);
      if (!res?.ok || !/javascript|typescript/.test(res.headers.get("content-type") ?? "")) continue;
      const code = await res.text();
      for (const m of code.matchAll(IMPORTS)) add(m[1]!, path);
    }
  };
  // a few at a time: the queue grows while it is being read, so the workers are restarted until nothing is left
  while (queue.length) await Promise.all(Array.from({ length: 6 }, worker));
  console.log(`e2e warm-up: ${seen.size} modules in ${((Date.now() - started) / 1000).toFixed(1)} s`);
}
