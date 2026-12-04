import { Component, lazy, useState, type ComponentType, type ErrorInfo, type ReactNode } from "react";
import { useI18n } from "../i18n";
import { Btn, HERO, Hero, Skeleton } from "./kit";
import { Bar } from "./shell";

/**
 * Screens in their own chunks (sprint 9, stream T): the start bundle carries the shell and Home only, every other screen
 * is fetched on its first opening (React.lazy + Suspense with the skeleton of the screen area).
 *
 * A chunk that cannot be fetched (no network, a release replaced the files of the open version) is a ChunkLoadError —
 * the screen area shows a plain «Экран не загрузился» with «Повторить» instead of a white page:
 * - the device is offline → the fetch is not even started, «Повторить» tries again in place once the network is back;
 * - the fetch itself failed → the browser keeps that failure for the URL (Chromium answers the same `import()` from its
 *   module map without a request), so «Повторить» reloads the Mini App: the same Telegram launch (initData in the URL),
 *   a fresh document and the files of the current release.
 */
export class ChunkLoadError extends Error {
  /** true — `import()` ran and failed (the browser keeps the failure): only a reload helps */
  readonly attempted: boolean;
  constructor(attempted: boolean, cause?: unknown) {
    super(attempted ? "screen chunk failed to load" : "screen chunk not loaded: offline", { cause });
    this.name = "ChunkLoadError";
    this.attempted = attempted;
  }
}

interface Entry {
  preload(): Promise<unknown>;
  reset(): void;
}

const entries: Entry[] = [];

const offline = () => typeof navigator !== "undefined" && navigator.onLine === false;

export type LazyScreen<P> = ComponentType<P> & { preload(): Promise<unknown> };

/**
 * A lazily loaded screen. `load` imports the module and picks the component (named exports stay as they are).
 * Once loaded, the screen renders synchronously (no Suspense on the next openings).
 */
export function lazyScreen<P extends object>(load: () => Promise<ComponentType<P>>): LazyScreen<P> {
  let loaded: ComponentType<P> | null = null;
  let pending: Promise<ComponentType<P>> | null = null;
  const fetchOnce = (): Promise<ComponentType<P>> => {
    if (loaded) return Promise.resolve(loaded);
    if (offline()) return Promise.reject(new ChunkLoadError(false));
    pending ??= load().then(
      (c) => {
        // a wrong export name in screens/lazy.ts is a programming error, not a network one
        if (typeof c !== "function" && (typeof c !== "object" || c === null)) throw new TypeError("lazy screen: the module has no such component");
        return (loaded = c);
      },
      (e: unknown) => {
        pending = null;
        throw e instanceof ChunkLoadError ? e : new ChunkLoadError(true, e);
      },
    );
    return pending;
  };
  const make = () => lazy(() => fetchOnce().then((c) => ({ default: c })));
  let Lazy = make();
  entries.push({
    preload: () => fetchOnce(),
    reset: () => {
      if (!loaded) Lazy = make();
    },
  });
  function LazyScreen(props: P) {
    // the element type is fixed for the life of this screen: switching from the React.lazy wrapper to the loaded
    // component on a later render would remount the screen and drop its state. A mount that suspended is discarded,
    // so the mount after the chunk arrived renders the component itself.
    const [C] = useState<ComponentType<P>>(() => loaded ?? (Lazy as unknown as ComponentType<P>));
    return <C {...props} />;
  }
  return Object.assign(LazyScreen, { preload: fetchOnce });
}

/** Load every lazy screen now (unit tests: the screens render synchronously, as before the split). */
export async function preloadScreens(): Promise<void> {
  await Promise.all(entries.map((e) => e.preload()));
}

/** The screens that failed get a fresh React.lazy: the next render fetches them again. */
export function resetFailedScreens(): void {
  for (const e of entries) e.reset();
}

/* ---------------------------------------------------------------- fallbacks */

/** The skeleton of the screen area while its chunk arrives: a pushed screen keeps «Назад» (native or in-app). */
export function ScreenLoading({ onBack }: { onBack?: () => void }) {
  return (
    <>
      {onBack ? <Bar onBack={onBack} plainTitle /> : null}
      <main className="scroll" aria-busy="true" data-testid="screen-loading">
        <div className="pad">
          <Skeleton lines={3} />
        </div>
      </main>
    </>
  );
}

export function ChunkError({ onRetry, onBack }: { onRetry: () => void; onBack?: () => void }) {
  const { t } = useI18n();
  return (
    <>
      {onBack ? <Bar onBack={onBack} plainTitle /> : null}
      <main className="state" data-testid="chunk-error">
        <Hero src={HERO.myatikEgg} alt="" />
        <h1 className="h2">{t("chunk.title")}</h1>
        <p className="sub" role="alert">
          {t("chunk.text")}
        </p>
        <Btn onClick={onRetry} data-testid="chunk-retry">
          {t("c.retry")}
        </Btn>
      </main>
    </>
  );
}

/** Reload of the Mini App (a failed fetch is kept by the browser); a seam for tests. */
export const reloadApp = { run: () => window.location.reload() };

interface BoundaryProps {
  children: ReactNode;
  /** another screen (or tab) clears a caught error */
  resetKey: string;
  onBack?: () => void;
}

/**
 * Catches ChunkLoadError of the lazy screens below it; any other error goes up unchanged (the behaviour of render errors
 * does not change with the split).
 */
export class ChunkBoundary extends Component<BoundaryProps, { error: unknown }> {
  override state: { error: unknown } = { error: null };

  constructor(props: BoundaryProps) {
    super(props);
    // a new screen area (the screen opened again after «Назад») fetches a failed chunk again
    resetFailedScreens();
  }

  static getDerivedStateFromError(error: unknown) {
    return { error };
  }

  override componentDidUpdate(prev: BoundaryProps): void {
    if (this.state.error && prev.resetKey !== this.props.resetKey) {
      // the next opening of the failed screen fetches it again
      resetFailedScreens();
      this.setState({ error: null });
    }
  }

  override componentDidCatch(_error: unknown, _info: ErrorInfo): void {
    // nothing is logged or sent: the shell has no error reporting, and a message could carry learner data
  }

  private retry = () => {
    const e = this.state.error;
    if (e instanceof ChunkLoadError && e.attempted) {
      reloadApp.run();
      return;
    }
    resetFailedScreens();
    this.setState({ error: null });
  };

  override render(): ReactNode {
    const { error } = this.state;
    if (error == null) return this.props.children;
    if (!(error instanceof ChunkLoadError)) throw error;
    return <ChunkError onRetry={this.retry} {...(this.props.onBack ? { onBack: this.props.onBack } : {})} />;
  }
}
