import { lazy, type ComponentType } from "react";
import { loadSections, type Section } from "../i18n/sections";

/**
 * Sections of the admin as chunks of their own (sprint 9, stream T; started in sprint 3 for «Контент»): the code of a
 * page and the dictionaries of the sections it uses arrive together on its first opening. Once loaded, the page renders
 * synchronously.
 *
 * A failed load is a ChunkLoadError — the ErrorBoundary of the section shows «Раздел не открылся» with the network hint:
 * offline nothing is fetched and «Обновить раздел» tries again in place; a failed fetch is kept by the browser for the
 * URL (Chromium answers the same `import()` from its module map), so «Обновить раздел» reloads the page.
 */
export class ChunkLoadError extends Error {
  /** true — `import()` ran and failed: only a reload of the page helps */
  readonly attempted: boolean;
  constructor(attempted: boolean, cause?: unknown) {
    super(attempted ? "section chunk failed to load" : "section chunk not loaded: offline", { cause });
    this.name = "ChunkLoadError";
    this.attempted = attempted;
  }
}

const resets: Array<() => void> = [];
const offline = () => typeof navigator !== "undefined" && navigator.onLine === false;

export function lazyPage<P extends object>(load: () => Promise<ComponentType<P>>, sections: readonly Section[]): ComponentType<P> {
  let loaded: ComponentType<P> | null = null;
  let pending: Promise<ComponentType<P>> | null = null;
  const fetchOnce = (): Promise<ComponentType<P>> => {
    if (loaded) return Promise.resolve(loaded);
    if (offline()) return Promise.reject(new ChunkLoadError(false));
    pending ??= Promise.all([load(), loadSections(sections)]).then(
      ([c]) => (loaded = c),
      (e: unknown) => {
        pending = null;
        throw new ChunkLoadError(true, e);
      },
    );
    return pending;
  };
  const make = () => lazy(() => fetchOnce().then((c) => ({ default: c })));
  let Lazy = make();
  resets.push(() => {
    if (!loaded) Lazy = make();
  });
  function LazyPage(props: P) {
    const Loaded = loaded;
    if (Loaded) return <Loaded {...props} />;
    const L = Lazy as unknown as ComponentType<P>;
    return <L {...props} />;
  }
  return LazyPage;
}

/** The pages that failed get a fresh React.lazy: the next render fetches them again. */
export function resetFailedPages(): void {
  for (const r of resets) r();
}

/** Reload of the page (a failed fetch is kept by the browser); a seam for tests. */
export const reloadPage = { run: () => window.location.reload() };
