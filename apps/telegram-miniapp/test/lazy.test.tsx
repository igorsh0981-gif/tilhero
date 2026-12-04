/**
 * Sprint 9 (stream T): screens in their own chunks (src/ui/lazy.tsx, src/screens/lazy.ts). The skeleton while a chunk
 * arrives; a chunk that does not arrive — «Экран не загрузился» with «Повторить», not a white page: offline the fetch is
 * not started and «Повторить» tries again in place; a failed fetch (the browser keeps the failure for the URL) — a reload.
 * Other render errors pass the boundary unchanged.
 */
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Component, Suspense, useState, type ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { I18nProvider } from "../src/i18n";
import * as SCREENS from "../src/screens/lazy";
import { ChunkBoundary, ChunkLoadError, lazyScreen, reloadApp, ScreenLoading } from "../src/ui/lazy";

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

const Hello = ({ who }: { who: string }) => <p>Привет, {who}</p>;

function shell(children: ReactNode, resetKey = "a", onBack?: () => void) {
  return (
    <I18nProvider initial="ru">
      <ChunkBoundary resetKey={resetKey} {...(onBack ? { onBack } : {})}>
        <Suspense fallback={<ScreenLoading {...(onBack ? { onBack } : {})} />}>{children}</Suspense>
      </ChunkBoundary>
    </I18nProvider>
  );
}

function setOnline(v: boolean) {
  Object.defineProperty(window.navigator, "onLine", { configurable: true, get: () => v });
}

afterEach(() => {
  setOnline(true);
  vi.restoreAllMocks();
});

describe("lazy screens", () => {
  it("the skeleton (with «Назад» of a pushed screen) while the chunk arrives, then the screen; next time — at once", async () => {
    const d = deferred<typeof Hello>();
    const load = vi.fn(() => d.promise);
    const Screen = lazyScreen(load);
    const back = vi.fn();
    const { unmount } = render(shell(<Screen who="Азиз" />, "a", back));
    expect(screen.getByTestId("screen-loading")).toHaveAttribute("aria-busy", "true");
    await userEvent.click(screen.getByTestId("bar-back"));
    expect(back).toHaveBeenCalledTimes(1);
    await act(async () => d.resolve(Hello));
    expect(await screen.findByText("Привет, Азиз")).toBeInTheDocument();
    unmount();
    // the second opening renders synchronously: no skeleton, no second import
    render(shell(<Screen who="Нилу" />));
    expect(screen.getByText("Привет, Нилу")).toBeInTheDocument();
    expect(screen.queryByTestId("screen-loading")).toBeNull();
    expect(load).toHaveBeenCalledTimes(1);
  });

  it("re-renders after the chunk arrived keep the screen mounted: its state stays, it is not created again", async () => {
    let mounts = 0;
    function Counter({ label }: { label: string }) {
      const [n, setN] = useState(() => {
        mounts++;
        return 0;
      });
      return (
        <button type="button" onClick={() => setN(n + 1)}>
          {label}: {n}
        </button>
      );
    }
    const d = deferred<typeof Counter>();
    const Screen = lazyScreen(() => d.promise);
    const { rerender } = render(shell(<Screen label="a" />));
    await act(async () => d.resolve(Counter));
    await userEvent.click(await screen.findByRole("button", { name: "a: 0" }));
    rerender(shell(<Screen label="b" />));
    expect(screen.getByRole("button", { name: "b: 1" })).toBeInTheDocument();
    rerender(shell(<Screen label="c" />));
    expect(screen.getByRole("button", { name: "c: 1" })).toBeInTheDocument();
    expect(mounts).toBe(1);
  });

  it("a failed fetch → «Экран не загрузился» + «Повторить» → reload of the Mini App (the browser keeps the failure)", async () => {
    const reload = vi.spyOn(reloadApp, "run").mockImplementation(() => undefined);
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    const load = vi.fn((): Promise<typeof Hello> => Promise.reject(new TypeError("Failed to fetch dynamically imported module: /assets/News-x.js")));
    const Screen = lazyScreen(load);
    render(shell(<Screen who="Азиз" />));
    const err = await screen.findByTestId("chunk-error");
    expect(err).toHaveTextContent("Экран не загрузился");
    expect(err).toHaveTextContent("Проверьте интернет и нажмите «Повторить».");
    expect(screen.getByRole("alert")).toHaveTextContent("Проверьте интернет");
    await userEvent.click(screen.getByTestId("chunk-retry"));
    expect(reload).toHaveBeenCalledTimes(1);
    expect(load).toHaveBeenCalledTimes(1);
  });

  it("offline: the fetch is not started; «Повторить» online fetches in place, without a reload", async () => {
    const reload = vi.spyOn(reloadApp, "run").mockImplementation(() => undefined);
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    setOnline(false);
    const load = vi.fn(() => Promise.resolve(Hello));
    const Screen = lazyScreen(load);
    render(shell(<Screen who="Азиз" />, "a", () => undefined));
    expect(await screen.findByTestId("chunk-error")).toBeInTheDocument();
    expect(screen.getByTestId("bar-back")).toBeInTheDocument(); // a pushed screen keeps «Назад»
    expect(load).not.toHaveBeenCalled();
    // still offline: still the error, still no fetch
    await userEvent.click(screen.getByTestId("chunk-retry"));
    expect(await screen.findByTestId("chunk-error")).toBeInTheDocument();
    expect(load).not.toHaveBeenCalled();
    setOnline(true);
    await userEvent.click(screen.getByTestId("chunk-retry"));
    expect(await screen.findByText("Привет, Азиз")).toBeInTheDocument();
    expect(load).toHaveBeenCalledTimes(1);
    expect(reload).not.toHaveBeenCalled();
  });

  it("another screen (resetKey) clears the error", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    setOnline(false);
    const Broken = lazyScreen(() => Promise.resolve(Hello));
    const { rerender } = render(shell(<Broken who="x" />, "news"));
    expect(await screen.findByTestId("chunk-error")).toBeInTheDocument();
    rerender(shell(<p>Главная</p>, "home"));
    expect(screen.getByText("Главная")).toBeInTheDocument();
    expect(screen.queryByTestId("chunk-error")).toBeNull();
  });

  it("a render error that is not a chunk error goes up unchanged", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    class Outer extends Component<{ children: ReactNode }, { error: unknown }> {
      override state = { error: null as unknown };
      static getDerivedStateFromError(error: unknown) {
        return { error };
      }
      override render() {
        return this.state.error ? <p data-testid="outer">{String((this.state.error as Error).message)}</p> : this.props.children;
      }
    }
    const Boom = (): never => {
      throw new Error("boom in render");
    };
    render(<Outer>{shell(<Boom />)}</Outer>);
    expect(screen.getByTestId("outer")).toHaveTextContent("boom in render");
    expect(screen.queryByTestId("chunk-error")).toBeNull();
    // and a ChunkLoadError is the boundary's own
    expect(new ChunkLoadError(true)).toBeInstanceOf(Error);
  });

  it("a wrong export name is a programming error, not «Экран не загрузился»", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    const Missing = lazyScreen(() => Promise.resolve(undefined as never));
    let caught: unknown = null;
    class Outer extends Component<{ children: ReactNode }, { error: unknown }> {
      override state = { error: null as unknown };
      static getDerivedStateFromError(error: unknown) {
        caught = error;
        return { error };
      }
      override render() {
        return this.state.error ? <p data-testid="outer" /> : this.props.children;
      }
    }
    render(<Outer>{shell(<Missing />)}</Outer>);
    await waitFor(() => expect(screen.getByTestId("outer")).toBeInTheDocument());
    expect(caught).toBeInstanceOf(TypeError);
  });

  it("screens/lazy.ts: every screen of the Mini App resolves to its component (no wrong export names)", async () => {
    const all = Object.entries(SCREENS);
    expect(all.length).toBeGreaterThanOrEqual(60);
    // Home stays in the start chunk: it is not lazy
    expect(all.map(([name]) => name)).not.toContain("Home");
    const failed: string[] = [];
    for (const [name, C] of all) await C.preload().catch(() => failed.push(name));
    expect(failed).toEqual([]);
  });
});
