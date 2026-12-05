/**
 * Sprint 10 — «Как пишется» (К11, AT-120): the stroke order of the characters of a word. The data are files of the
 * app (no CDN — CSP `connect-src 'self'`): `public/hanzi/<иероглиф>.json` from hanzi-writer-data (Arphic Public License,
 * public/hanzi/ARPHICPL.TXT), collected for the characters of the Chinese content by scripts/hanzi-data.mjs, and
 * `public/hanzi/index.json` — the list of the characters that have a file. No file for a character of the word — no
 * button (the list is fetched once, on the first word introduction of a Chinese lesson).
 */

export const HANZI_BASE = `${(import.meta.env?.BASE_URL ?? "/").replace(/\/?$/, "/")}hanzi/`;
export const hanziUrl = (ch: string): string => `${HANZI_BASE}${encodeURIComponent(ch)}.json`;

let manifest: Promise<ReadonlySet<string>> | null = null;

/** The characters with stroke data (an empty set when the list cannot be fetched — then there is no button). */
export function hanziManifest(fetchImpl: typeof fetch = (...a) => fetch(...a)): Promise<ReadonlySet<string>> {
  manifest ??= fetchImpl(`${HANZI_BASE}index.json`, { credentials: "omit" })
    .then((r) => (r.ok ? r.json() : []))
    .then((x: unknown) => new Set(Array.isArray(x) ? x.filter((c): c is string => typeof c === "string") : []))
    .catch(() => {
      manifest = null; // a failure (offline) — ask again next time
      return new Set<string>();
    });
  return manifest;
}

/** Every character of the word has its file. */
export const strokesAvailable = (chars: readonly string[], have: ReadonlySet<string>): boolean => chars.length > 0 && chars.every((c) => have.has(c));

/** Tests: forget the fetched list. */
export function resetHanziManifest(): void {
  manifest = null;
}
