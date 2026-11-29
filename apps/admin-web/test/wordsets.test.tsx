/**
 * Sprint 9 «Уровень и слова» in admin-web: the client rules of a word set (the same paths and codes as the catalog),
 * stable word ids, the 422 VALIDATION_ERROR of admin-bff at the fields, the word table and the learner preview, the
 * «Сложность» block of the lesson card, «Проверки уровня» and the format of a lesson session in the QA card.
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { LessonDifficultyStats, LessonSessionFormat, LevelCheckStats, Permission } from "@tilhero/contracts/admin";
import type { WordSetPayload, WordSetWord } from "@tilhero/contracts/content";
import { api } from "../src/api/client";
import { I18nProvider } from "../src/i18n";
import { LEARNER, ltn } from "../src/i18n/learner";
import { SessionCtx, type Session } from "../src/state/session";
import { ToastProvider } from "../src/ui/toasts";
import { EdCtx } from "../src/screens/content/fields";
import { LessonDifficulty, periodOf, ratingShares } from "../src/screens/content/LessonDifficulty";
import { byPath, emptyPayload, validatePayload, type Issue } from "../src/screens/content/model";
import { WordSetEditor, WordSetPreview } from "../src/screens/content/WordSetEditor";
import { exampleHasWord, idFollows, metaOf, splitAlternatives, splitForms, wordIdFor, wordSetIssues } from "../src/screens/content/wordSets";
import { bodyIssues } from "../src/screens/content/Workspace";
import { LevelChecks, passRate, totalOf } from "../src/screens/ai/LevelChecks";
import { LessonFormatView } from "../src/screens/ai/SessionCard";

type Handler = (method: string, path: string, query: URLSearchParams) => { status: number; body?: unknown } | undefined;
let handler: Handler = () => undefined;
const calls: Array<{ method: string; path: string; query: URLSearchParams }> = [];

beforeEach(() => {
  calls.length = 0;
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://x");
    const path = url.pathname.replace("/admin/v1", "");
    calls.push({ method: init?.method ?? "GET", path, query: url.searchParams });
    const r = handler(init?.method ?? "GET", path, url.searchParams) ?? { status: 404, body: { code: "NOT_FOUND", message: "", trace_id: "", details: {} } };
    return new Response(r.body === undefined ? null : JSON.stringify(r.body), { status: r.status, headers: { "Content-Type": "application/json" } });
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
const ui = (node: ReactNode, perms: Permission[] = ["content.read", "content.edit", "qa.read"]) =>
  render(
    <I18nProvider initial="ru">
      <SessionCtx.Provider value={session(perms)}>
        <ToastProvider>{node}</ToastProvider>
      </SessionCtx.Provider>
    </I18nProvider>,
  );

const word = (en: string, p: Partial<WordSetWord> = {}): WordSetWord => ({
  word_id: en.replace(/\s+/g, "-"),
  en,
  part_of_speech: "verb",
  forms: [],
  gloss: { ru: `«${en}»`, uz: `«${en}» uz` },
  example_en: `I ${en} every day.`,
  example_gloss: { ru: "Пример", uz: "Misol" },
  ...p,
});
const VERBS = ["go", "eat", "drink", "sleep", "read", "write", "play", "run"];
const set = (p: Partial<WordSetPayload> = {}): WordSetPayload => ({
  set_id: "ws-verbs-a0",
  course_id: "en-core",
  title: { ru: "Глаголы", uz: "Feʼllar" },
  description: { ru: "Нужные действия", uz: "Kerakli harakatlar" },
  category: "pos",
  part_of_speech: "verb",
  topic: null,
  level: "A0",
  audience: ["kids", "teens", "adults"],
  icon: "verb",
  order: 1,
  words: VERBS.map((v) => word(v)),
  ...p,
});
const codes = (xs: Issue[]) => xs.map((x) => `${x.path} ${x.code}`);

describe("word set rules (catalog validation.py, the same paths and codes)", () => {
  it("a valid set has no issues; RU/UZ are checked with every other kind", () => {
    expect(wordSetIssues(set())).toEqual([]);
    expect(validatePayload("word_set", set())).toEqual([]);
    const s = set();
    s.words[3]!.gloss.uz = "";
    s.title.uz = "Кириллица";
    expect(codes(validatePayload("word_set", s))).toEqual(["payload.title.uz LOCALE_SCRIPT", "payload.words[3].gloss.uz LOCALE_MISSING"]);
  });

  it("8–30 words, duplicates by id and by English (case and punctuation ignored)", () => {
    expect(codes(wordSetIssues(set({ words: set().words.slice(0, 7) })))).toEqual(["payload.words WORDS_COUNT"]);
    expect(codes(wordSetIssues(set({ words: Array.from({ length: 31 }, (_, i) => word(`go${i}`, { example_en: `go${i}` })) })))).toEqual(["payload.words WORDS_COUNT"]);
    const s = set();
    s.words[1] = word("Go!", { word_id: "go", example_en: "Go home." });
    expect(codes(wordSetIssues(s))).toEqual(["payload.words[1].word_id WORD_DUPLICATE", "payload.words[1].en WORD_DUPLICATE"]);
  });

  it("the example contains the word, one of its alternatives or a form (by word boundaries)", () => {
    expect(exampleHasWord({ en: "go", forms: ["went", "gone"], example_en: "We went home." })).toBe(true);
    expect(exampleHasWord({ en: "his / her", forms: [], example_en: "This is her bag." })).toBe(true);
    expect(exampleHasWord({ en: "go", forms: [], example_en: "Good morning!" })).toBe(false);
    expect(exampleHasWord({ en: "ice cream", forms: [], example_en: "I like ICE-CREAM." })).toBe(true);
    expect(splitAlternatives("Goodbye! / Bye!")).toEqual(["Goodbye!", "Bye!"]);
    const s = set();
    s.words[0] = word("go", { example_en: "Good morning!" });
    expect(codes(wordSetIssues(s))).toEqual(["payload.words[0].example_en EXAMPLE_NO_WORD"]);
  });

  it("category ↔ part of speech / topic; the word's part of speech; kids — no work topics", () => {
    expect(codes(wordSetIssues(set({ part_of_speech: null })))).toEqual(["payload.part_of_speech CATEGORY_MISMATCH"]);
    expect(codes(wordSetIssues(set({ topic: "food" })))).toEqual(["payload.topic CATEGORY_MISMATCH"]);
    const topic = set({ category: "topic", part_of_speech: null, topic: null, icon: "food" });
    expect(codes(wordSetIssues(topic))).toEqual(["payload.topic CATEGORY_MISMATCH"]);
    expect(codes(wordSetIssues({ ...topic, topic: "work" }))).toEqual(["payload.topic KIDS_CONTENT"]);
    expect(wordSetIssues({ ...topic, topic: "work", audience: ["adults"] })).toEqual([]);
    const s = set();
    s.words[2] = word("drink", { part_of_speech: "noun" });
    expect(codes(wordSetIssues(s))).toEqual(["payload.words[2].part_of_speech POS_MISMATCH"]);
  });

  it("forms: ≤ 4, not empty, EN; irregular verbs — exactly [V2, V3]", () => {
    const s = set({ icon: "irregular", words: VERBS.map((v) => word(v, { forms: ["a1", "b1"], example_en: `I ${v}.` })) });
    expect(wordSetIssues(s)).toEqual([]);
    s.words[0]!.forms = ["went"];
    s.words[1]!.forms = ["ate", ""];
    s.words[2]!.forms = ["пил", "drunk"];
    expect(codes(wordSetIssues(s))).toEqual(["payload.words[0].forms FORMS_INVALID", "payload.words[1].forms[1] FORMS_INVALID", "payload.words[2].forms[0] LOCALE_SCRIPT"]);
    const many = set();
    many.words[0]!.forms = ["a", "b", "c", "d", "e"];
    expect(codes(wordSetIssues(many))).toEqual(["payload.words[0].forms FORMS_INVALID"]);
    expect(splitForms("went, gone")).toEqual(["went", "gone"]);
    expect(splitForms(" was / were ;been ")).toEqual(["was", "were", "been"]);
  });

  it("lengths, required texts, EN without Cyrillic, word id and order format", () => {
    const s = set({ title: { ru: "x".repeat(41), uz: "ok" }, order: 1000 });
    s.words[0] = word("", { example_en: "" });
    s.words[1] = word("есть", { word_id: "Eat!", example_en: "Я ем." });
    s.words[2]!.gloss.ru = "x".repeat(81);
    expect(codes(wordSetIssues(s))).toEqual([
      "payload.title.ru TEXT_TOO_LONG",
      "payload.order SCHEMA_INVALID",
      "payload.words[0].word_id SCHEMA_INVALID",
      "payload.words[0].en VALUE_REQUIRED",
      "payload.words[0].example_en VALUE_REQUIRED",
      "payload.words[1].word_id SCHEMA_INVALID",
      "payload.words[1].en LOCALE_SCRIPT",
      "payload.words[1].example_en LOCALE_SCRIPT",
      "payload.words[1].example_en EXAMPLE_NO_WORD",
      "payload.words[2].gloss.ru TEXT_TOO_LONG",
    ]);
  });

  it("stable word ids from the English; a new set; the list meta", () => {
    expect(wordIdFor("Ice Cream!", new Set())).toBe("ice-cream");
    expect(wordIdFor("go", new Set(["go", "go-2"]))).toBe("go-3");
    expect(wordIdFor("", new Set())).toBe("word");
    expect(wordIdFor("I", new Set())).toBe("w-i");
    expect(wordIdFor("café", new Set())).toBe("cafe");
    expect([idFollows("word-2", ""), idFollows("go-3", "go"), idFollows("go", "go"), idFollows("go-home", "go"), idFollows("", "x")]).toEqual([true, true, true, false, true]);
    const p = emptyPayload("word_set", "ws-new", { course_id: "en-core" }) as unknown as WordSetPayload;
    expect(p).toMatchObject({ set_id: "ws-new", course_id: "en-core", category: "pos", part_of_speech: "verb", topic: null, words: [] });
    expect(metaOf(set())).toEqual({ category: "pos", part_of_speech: "verb", topic: null, icon: "verb", words: 8 });
    expect(metaOf({ category: "x" as never })).toBeNull();
  });

  it("422 VALIDATION_ERROR of admin-bff on the body → issues at the catalog paths", () => {
    expect(bodyIssues({ in: "body", field: "payload.words.3.word_id", errors: [{ field: "payload.words.3.word_id" }, { field: "payload.title.uz" }] })).toEqual([
      { path: "payload.words[3].word_id", code: "SCHEMA_INVALID" },
      { path: "payload.title.uz", code: "SCHEMA_INVALID" },
    ]);
    expect(bodyIssues({ in: "body", field: "expected_hash" })).toBeNull();
    expect(bodyIssues({ in: "querystring", field: "payload.x" })).toBeNull();
  });

  it("learner texts of the preview: RU plural, UZ one form", () => {
    expect(["ru", "uz"].every((l) => Object.keys(LEARNER[l as "ru" | "uz"]).includes("wsl.words"))).toBe(true);
    expect([1, 2, 5, 11, 21, 22, 25].map((n) => ltn("ru", "wsl.words", n))).toEqual(["1 слово", "2 слова", "5 слов", "11 слов", "21 слово", "22 слова", "25 слов"]);
    expect(ltn("uz", "wsl.words", 21)).toBe("21 ta soʻz");
  });
});

/* ---------------------------------------------------------------- the editor and the preview */

function Harness({ initial, editable = true, lang = "ru", saved, issues = [] }: { initial: WordSetPayload; editable?: boolean; lang?: "ru" | "uz"; saved?: WordSetPayload; issues?: Issue[] }) {
  const [p, setP] = useState(initial);
  return (
    <EdCtx.Provider value={{ lang, editable, issues: byPath(issues), tried: issues.length > 0 }}>
      <WordSetEditor
        payload={p}
        set={(fn) => setP((x) => fn(x))}
        ver={saved ? ({ payload: saved } as never) : null}
        isNew={!saved}
        dirty={false}
        focus={null}
        goTo={() => undefined}
        onVersion={() => undefined}
        onIssues={() => undefined}
      />
      <output data-testid="state">{JSON.stringify(p)}</output>
    </EdCtx.Provider>
  );
}
const state = () => JSON.parse(screen.getByTestId("state").textContent ?? "{}") as WordSetPayload;

describe("word set editor", () => {
  it("adds a word whose id follows its English until saved; reorders and removes", () => {
    ui(<Harness initial={set({ words: [] })} />);
    expect(screen.getByTestId("wse-no-words")).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("wse-add-word"));
    fireEvent.click(screen.getByTestId("wse-add-word"));
    expect(state().words.map((w) => [w.word_id, w.part_of_speech])).toEqual([["word", "verb"], ["word-2", "verb"]]);
    fireEvent.change(screen.getByTestId("wse-en-0"), { target: { value: "go" } });
    fireEvent.change(screen.getByTestId("wse-en-0"), { target: { value: "go out" } });
    fireEvent.change(screen.getByTestId("wse-en-1"), { target: { value: "go" } });
    expect(state().words.map((w) => w.word_id)).toEqual(["go-out", "go"]);
    // a manual id stays
    fireEvent.change(screen.getByTestId("wse-id-1"), { target: { value: "GO-HOME" } });
    fireEvent.change(screen.getByTestId("wse-en-1"), { target: { value: "go home" } });
    expect(state().words[1]!.word_id).toBe("go-home");
    fireEvent.change(screen.getByTestId("wse-forms-1"), { target: { value: "went, gone" } });
    expect(state().words[1]!.forms).toEqual(["went", "gone"]);
    fireEvent.click(screen.getByTestId("wse-down-0"));
    expect(state().words.map((w) => w.en)).toEqual(["go home", "go out"]);
    fireEvent.click(screen.getByTestId("wse-rm-1"));
    expect(state().words.map((w) => w.en)).toEqual(["go home"]);
  });

  it("a saved word keeps its id (the key of learners' cards); the gloss is edited in the active language", () => {
    const s = set();
    ui(<Harness initial={s} saved={s} lang="uz" />);
    expect(screen.getByTestId("wse-id-0")).toHaveAttribute("readonly");
    fireEvent.change(screen.getByTestId("wse-en-0"), { target: { value: "walk" } });
    expect(state().words[0]).toMatchObject({ en: "walk", word_id: "go" });
    fireEvent.change(screen.getByTestId("wse-gloss-0"), { target: { value: "yurmoq" } });
    expect(state().words[0]!.gloss).toEqual({ ru: "«go»", uz: "yurmoq" });
    // the example misses the word — a visible marker (text, not colour alone)
    expect(screen.getByTestId("wse-noword-0")).toHaveTextContent("В примере нет слова");
  });

  it("category: «Темы» clears the part of speech and needs a topic; kids cannot pick the stop topics", () => {
    ui(<Harness initial={set()} />);
    fireEvent.change(screen.getByTestId("wse-category"), { target: { value: "topic" } });
    expect(state()).toMatchObject({ category: "topic", part_of_speech: null, topic: null });
    expect(screen.queryByTestId("wse-pos")).toBeNull();
    const topic = screen.getByTestId("wse-topic") as HTMLSelectElement;
    expect(within(topic).getByRole("option", { name: "Работа" })).toBeDisabled();
    expect(within(topic).getByRole("option", { name: "Числа" })).not.toBeDisabled();
    fireEvent.change(topic, { target: { value: "numbers" } });
    expect(state().topic).toBe("numbers");
  });

  it("issues of the check show at the cells", () => {
    ui(<Harness initial={set()} issues={[{ path: "payload.words[1].forms", code: "FORMS_INVALID", message: "Неправильный глагол — две формы: [V2, V3]" }, { path: "payload.words", code: "WORDS_COUNT" }]} />);
    expect(screen.getByTestId("err-payload.words[1].forms")).toHaveTextContent("Неверные формы слова — Неправильный глагол — две формы: [V2, V3]");
    expect(screen.getByTestId("err-payload.words")).toHaveTextContent("Нужно 8–30 слов");
    expect(screen.getByTestId("wse-word-1")).toHaveClass("is-bad");
  });

  it("read-only for a published version: no add / move / remove", () => {
    ui(<Harness initial={set()} editable={false} />);
    expect(screen.queryByTestId("wse-add-word")).toBeNull();
    expect(screen.queryByTestId("wse-rm-0")).toBeNull();
    expect(screen.getByTestId("wse-en-0")).toBeDisabled();
  });

  it("the preview: the set card and the word card in RU / UZ, word by word", () => {
    const s = set();
    s.words[0]!.forms = ["went", "gone"];
    s.words[1]!.gloss.uz = "";
    ui(<WordSetPreview payload={s} />);
    expect(screen.getByTestId("wse-pv-set")).toHaveTextContent("уровень A0 · 8 слов");
    expect(screen.getByTestId("wse-pv-set")).toHaveTextContent("Учить 5");
    expect(screen.getByTestId("wse-pv-en")).toHaveTextContent("go");
    expect(screen.getByTestId("wse-pv-forms")).toHaveTextContent("went · gone");
    fireEvent.click(screen.getByTestId("wse-pv-next"));
    expect(screen.getByTestId("wse-pv-pos")).toHaveTextContent("Слово 2 из 8");
    fireEvent.click(within(screen.getByTestId("pv-lang")).getByRole("button", { name: "UZ" }));
    expect(screen.getByTestId("wse-pv-card")).toHaveTextContent("Yangi soʻz");
    expect(screen.getByTestId("wse-pv-card")).toHaveTextContent("boʻsh"); // the empty UZ translation is marked
  });
});

/* ---------------------------------------------------------------- difficulty, level checks, lesson format */

const dif = (p: Partial<LessonDifficultyStats> = {}): LessonDifficultyStats => ({
  lesson_id: "l-01-greetings",
  from: "2026-10-30T00:00:00Z",
  to: "2026-11-29T00:00:00Z",
  too_hard: 5,
  hard: 3,
  ok: 12,
  easy: 5,
  by_reason: { words: 2, grammar: 1, speed: 0, other: 1, none: 1 },
  ...p,
});

describe("«Сложность» of the lesson card", () => {
  it("the period goes with a zone; counters, reasons and shares; a shorter period asks again", async () => {
    handler = (_m, p, q) => (p === "/lessons/l-01-greetings/difficulty" ? { status: 200, body: dif(q.get("from")?.startsWith("2026") && Date.parse(q.get("to")!) - Date.parse(q.get("from")!) < 8 * 86_400_000 ? { too_hard: 1, hard: 0, ok: 1, easy: 0, by_reason: { words: 1, grammar: 0, speed: 0, other: 0, none: 0 } } : {}) } : undefined);
    ui(<LessonDifficulty entityKey="l-01-greetings" />);
    await waitFor(() => expect(screen.getByTestId("dif-too-hard-n")).toHaveTextContent("5"));
    expect(screen.getByTestId("dif-r-grammar")).toHaveTextContent("Грамматика 1");
    expect(screen.getByTestId("dif-rating")).toHaveTextContent("20 ответов");
    expect(screen.getByTestId("dif-ok")).toHaveTextContent("Нормально 12 · 60%");
    const q = calls[0]!.query;
    expect(q.get("from")).toMatch(/Z$/);
    expect(Date.parse(q.get("to")!) - Date.parse(q.get("from")!)).toBe(30 * 86_400_000);
    fireEvent.click(within(screen.getByTestId("dif-period")).getByRole("button", { name: "7 дней" }));
    await waitFor(() => expect(screen.getByTestId("dif-too-hard-n")).toHaveTextContent("1"));
  });

  it("no feedback — a plain line; lessons down — the error of the block with «Повторить»", async () => {
    handler = () => ({ status: 200, body: dif({ too_hard: 0, hard: 0, ok: 0, easy: 0, by_reason: { words: 0, grammar: 0, speed: 0, other: 0, none: 0 } }) });
    ui(<LessonDifficulty entityKey="l-01-greetings" />);
    expect(await screen.findByTestId("dif-empty")).toHaveTextContent("За период отзывов о сложности нет");
    cleanup();
    handler = () => ({ status: 503, body: { code: "UPSTREAM_UNAVAILABLE", message: "", trace_id: "", details: { service: "lessons" } } });
    ui(<LessonDifficulty entityKey="l-01-greetings" />);
    expect(await screen.findByTestId("dif-error")).toBeInTheDocument();
  });

  it("helpers: shares in whole percent, the period of N days", () => {
    expect(ratingShares({ easy: 1, ok: 1, hard: 1 })).toEqual({ easy: 33, ok: 33, hard: 33 });
    expect(ratingShares({ easy: 0, ok: 0, hard: 0 })).toEqual({ easy: null, ok: null, hard: null });
    expect(periodOf(7, Date.parse("2026-11-29T10:00:00Z"))).toEqual({ from: "2026-11-22T10:00:00.000Z", to: "2026-11-29T10:00:00.000Z" });
  });
});

describe("«Проверки уровня»", () => {
  const stats: LevelCheckStats = {
    from: "2026-10-30T19:00:00Z",
    to: "2026-11-29T18:59:59Z",
    levels: [
      { band: "A1", attempts: 10, finished: 8, passed: 4, avg_score_pct: 70 },
      { band: "A2", attempts: 4, finished: 2, passed: 2, avg_score_pct: 85 },
      { band: "B1", attempts: 1, finished: 0, passed: 0, avg_score_pct: null },
    ],
  };
  it("per level, the pass rate of the finished, the total with the weighted mean score", async () => {
    expect(passRate({ finished: 8, passed: 4 })).toBe(50);
    expect(passRate({ finished: 0, passed: 0 })).toBeNull();
    expect(totalOf(stats.levels)).toEqual({ attempts: 15, finished: 10, passed: 6, avg_score_pct: 73 });
    expect(totalOf([])).toEqual({ attempts: 0, finished: 0, passed: 0, avg_score_pct: null });
    handler = (_m, p) => (p === "/level-checks/stats" ? { status: 200, body: stats } : undefined);
    ui(<LevelChecks />, ["qa.read"]);
    await waitFor(() => expect(screen.getByTestId("lvc-A1")).toHaveTextContent("50 %"));
    expect(screen.getByTestId("lvc-B1")).toHaveTextContent("—");
    expect(screen.getByTestId("lvc-total")).toHaveTextContent("73 %");
    expect(calls[0]!.query.get("from")).toMatch(/T19:00:00\.000Z$/);
    cleanup();
    handler = () => ({ status: 200, body: { ...stats, levels: [] } });
    ui(<LevelChecks />, ["qa.read"]);
    expect(await screen.findByTestId("lvc-empty")).toHaveTextContent("За период проверок уровня не было");
  });
});

describe("the format of a lesson session (QA card)", () => {
  const micro: LessonSessionFormat = { format: "micro", part: "dialogue", easy_mode: true, easy_since: null, forced: true, skipped: ["s6", "s7"], repeated: ["kw-1", "kw-3"], too_hard: { reason: null, at: "2026-11-29T09:10:00Z" }, difficulty: "ok" };
  it("short lesson: part, easy mode by «Слишком сложно», skips, repeats, feedback", () => {
    ui(<LessonFormatView f={micro} />, ["qa.read"]);
    expect(screen.getByTestId("lfm-format")).toHaveTextContent("Короткий, 3 части");
    expect(screen.getByTestId("lfm-part")).toHaveTextContent("Диалог и проверка · 3 из 3");
    expect(screen.getByTestId("lfm-easy")).toHaveTextContent("включён «Слишком сложно» — до конца урока");
    expect(screen.getByTestId("lfm-skipped")).toHaveTextContent("s6s7");
    expect(screen.getByTestId("lfm-repeated")).toHaveTextContent("kw-1kw-3");
    expect(screen.getByTestId("lfm-too-hard")).toHaveTextContent("Без причины");
    expect(screen.getByTestId("lfm-rating")).toHaveTextContent("Нормально");
  });
  it("classic: no part, the easy mode is off", () => {
    ui(<LessonFormatView f={{ ...micro, format: "classic", part: null, easy_mode: false, forced: false, skipped: [], repeated: [], too_hard: null, difficulty: null }} />, ["qa.read"]);
    expect(screen.getByTestId("lfm-format")).toHaveTextContent("Классический");
    expect(screen.getByTestId("lfm-part")).toHaveTextContent("—");
    expect(screen.getByTestId("lfm-easy")).toHaveTextContent("выключен");
  });
});
