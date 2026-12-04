import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AdminCourseTree, ContentRow, Permission } from "@tilhero/contracts/admin";
import { api } from "../src/api/client";
import { I18nProvider } from "../src/i18n";
import { ContentPage } from "../src/screens/content/ContentPage";
import { SessionCtx, type Session } from "../src/state/session";
import { ToastProvider } from "../src/ui/toasts";

/* Sprint 9 (tech debt, QA backlog of sprint 3): the «Курс» tab loads the course structure in one request
 * (`GET /content/course/{id}/tree`) instead of a version per module and skill. */

const L = (ru: string) => ({ ru, uz: `${ru} (uz)` });
const node = (key: string, title: string, latest_status: ContentRow["latest_status"] = "published", published_version: number | null = 1) => ({
  key,
  title: L(title),
  latest_version: published_version ?? 1,
  latest_status,
  published_version,
});
const TREE: AdminCourseTree = {
  course: { ...node("en-core", "Английский"), level_start: "A0", level_end: "A2", module_ids: ["m1-meet", "m2-cafe", "m9-gone"] },
  modules: [
    { ...node("m1-meet", "Знакомство"), theme: "small_talk", lesson_ids: ["l-01-greetings", "l-02-numbers"] },
    { ...node("m2-cafe", "В кафе", "draft", null), theme: "food", lesson_ids: ["l-03-cafe", "l-zz-none"] },
  ],
  lessons: [
    { ...node("l-01-greetings", "Привет"), level: "A0", kind: "core" },
    { ...node("l-02-numbers", "Числа", "in_review"), level: "A1", kind: "core" },
    { ...node("l-03-cafe", "Кафе", "approved"), level: "A1", kind: "optional" },
  ],
  skills: [
    { ...node("en.func.greet", "Приветствие"), level: "A0", area: "function", prerequisites: [] },
    { ...node("en.func.order", "Заказ", "draft", null), level: "A1", area: "function", prerequisites: ["en.func.greet", "en.gone"] },
  ],
};
const row = (kind: ContentRow["kind"], key: string): ContentRow => ({
  kind,
  key,
  title: L(key),
  published_version: 1,
  latest_version: 1,
  latest_status: "published",
  level: null,
  updated_at: "2026-11-20T10:00:00Z",
  updated_by_name: null,
  rights_warning: null,
});

let tree: { status: number; body: unknown } = { status: 200, body: TREE };
const calls: string[] = [];
beforeEach(() => {
  calls.length = 0;
  tree = { status: 200, body: TREE };
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), "http://x").pathname.replace("/admin/v1", "");
    calls.push(`${init?.method ?? "GET"} ${path}`);
    const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
    if (path === "/content/course/en-core/tree") return json(tree.status, tree.body);
    const m = /^\/content\/([a-z_]+)$/.exec(path);
    if (m) return json(200, { items: m[1] === "course" ? [row("course", "en-core")] : [], next_cursor: null });
    return json(404, { code: "NOT_FOUND", message: "", trace_id: "", details: {} });
  });
  api.setCsrf("csrf-test");
  api.hooks = {};
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const session = (perms: Permission[]): Session => {
  const set = new Set(perms);
  return { me: null, can: (p) => set.has(p), canAny: (ps) => ps.some((p) => set.has(p)), refreshMe: async () => null, setMe: () => undefined, signOut: async () => undefined, reloadTheme: async () => undefined, themeVersion: null, adminLayout: null };
};
const mount = () =>
  render(
    <I18nProvider initial="ru">
      <SessionCtx.Provider value={session(["content.read", "content.edit"])}>
        <ToastProvider>
          <ContentPage routeId="course" />
        </ToastProvider>
      </SessionCtx.Provider>
    </I18nProvider>,
  );

describe("«Курс»: структура курса одним запросом (спринт 9)", () => {
  it("модули, уроки и навыки — из дерева; ни одного запроса версии модуля или навыка", async () => {
    mount();
    const m1 = await screen.findByTestId("tree-m1-meet");
    expect(m1).toHaveTextContent("Знакомство");
    expect(within(m1).getByTestId("tree-lesson-l-02-numbers")).toHaveTextContent("Числа");
    const m2 = screen.getByTestId("tree-m2-cafe");
    expect(m2).toHaveTextContent("В кафе");
    // урок без версий и модуль без версий — «нет в каталоге»
    expect(within(m2).getByTestId("tree-lesson-l-zz-none")).toHaveTextContent("нет записи");
    expect(within(m2).getByTestId("tree-lesson-l-03-cafe")).not.toHaveTextContent("нет записи");
    expect(screen.getByTestId("tree-m9-gone")).toHaveTextContent("нет записи");
    // навыки курса: предпосылка без навыка в курсе отмечена, «нужен для» — по графу дерева
    expect(screen.getByTestId("skill-en.func.order")).toHaveTextContent("en.func.greet");
    expect(screen.getByTestId("skill-en.func.greet")).toHaveTextContent("en.func.order");
    expect(within(screen.getByTestId("skill-en.func.order")).getByText("en.gone")).toHaveClass("is-bad");
    expect(calls.filter((c) => c === "GET /content/course/en-core/tree")).toHaveLength(1);
    expect(calls.filter((c) => /\/versions\//.test(c))).toEqual([]);
  });

  it("фильтр уровня — по урокам и навыкам дерева", async () => {
    mount();
    await screen.findByTestId("tree-m1-meet");
    fireEvent.click(within(screen.getByTestId("ct-level")).getByRole("button", { name: "A1" }));
    await waitFor(() => expect(screen.queryByTestId("tree-lesson-l-01-greetings")).toBeNull());
    expect(screen.getByTestId("tree-lesson-l-02-numbers")).toBeInTheDocument();
    expect(screen.queryByTestId("skill-en.func.greet")).toBeNull();
    expect(screen.getByTestId("skill-en.func.order")).toBeInTheDocument();
  });

  it("курса нет (404) — «курс не создан»; сбой — ошибка с повтором, повтор строит дерево", async () => {
    tree = { status: 404, body: { code: "CONTENT_NOT_FOUND", message: "", trace_id: "t", details: {} } };
    mount();
    await waitFor(() => expect(screen.getByTestId("course-tree")).toHaveTextContent("Курса пока нет"));
    expect(screen.queryByTestId("tree-m1-meet")).toBeNull();
    cleanup();
    tree = { status: 503, body: { code: "UPSTREAM_UNAVAILABLE", message: "", trace_id: "t", details: { service: "catalog" } } };
    mount();
    const err = await screen.findByTestId("tree-error");
    tree = { status: 200, body: TREE };
    fireEvent.click(within(err).getByRole("button"));
    expect(await screen.findByTestId("tree-m1-meet")).toBeInTheDocument();
  });
});
