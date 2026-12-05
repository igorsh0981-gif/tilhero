/**
 * Sprint 9 in the Mini App (bff.ts «Спринт 9 · поток C / D»): the short lesson (parts, the correctness at once, the easy
 * mode with the translation, «Соедините пары» tap-tap, «Послушай и выбери» plays once, the tip with «Объясни проще»,
 * the pause between the parts, the roleplay replies first), «Слишком сложно», «Как вам урок?», «Все уроки» with the
 * statuses and the working level, «Проверить уровень», the word sets (filters, statuses, «Знаю это», «Учить 5», 409
 * NOTHING_NEW), the routes of «Что нового» — pure logic and the screens on the fake BFF built on the Playwright mocks.
 */
import type { CourseTreeLevel, LearnerSessionKind, LearningPlan, LessonPartsInfo, LessonSession, LessonSummary, LevelCheckResult, SessionResponse, WordSetProgress } from "@tilhero/contracts/bff";
import { act, cleanup as cleanupRender, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MICRO_LESSON, MockLessons, type LessonsScenario } from "../e2e/fixtures/lessons";
import { MockMemory } from "../e2e/fixtures/memory";
import { createBff } from "../src/api/bff";
import { ApiClient } from "../src/api/client";
import { FALLBACK_CONFIG } from "../src/config/experience";
import { playerMarker } from "../src/domain/lessons";
import {
  canMarkKnown,
  canRate,
  canSayTooHard,
  cardIds,
  filterSets,
  isLevelResult,
  levelCheckPct,
  levelCheckState,
  lowerBand,
  optionVerdicts,
  pairsAnswer,
  pairsCorrection,
  pairsStart,
  pairsTap,
  partHeader,
  partOfStage,
  partsMinutes,
  practiceKind,
  ratings,
  setLevels,
  setProgress,
} from "../src/domain/micro";
import { I18nProvider, translate } from "../src/i18n";
import { AllLessons } from "../src/screens/lessons/AllLessons";
import { LessonCardScreen } from "../src/screens/lessons/LessonCardScreen";
import { LessonsTab } from "../src/screens/lessons/LessonsTab";
import { LevelResultScreen } from "../src/screens/lessons/LevelResult";
import { LessonPlayer } from "../src/screens/lessons/Player";
import { LessonSummaryScreen } from "../src/screens/lessons/Summary";
import { Dictionary } from "../src/screens/memory/Dictionary";
import { ReviewPlayer } from "../src/screens/memory/ReviewPlayer";
import { WordSetScreen } from "../src/screens/memory/WordSets";
import { AppProvider, type AppCtx } from "../src/state/app";
import { routeTarget, useNav, type Nav, type Pushed, type Tab, type TabSection } from "../src/state/nav";
import { continueKey } from "../src/screens/lessons/ActiveCard";
import { isFirstLevel } from "../src/screens/lessons/TooHard";
import { PopupHost, ToastHost } from "../src/ui/overlays";

// «Послушай и выбери» plays the word by itself once: the player of the speech is watched, nothing is played in jsdom
const speech = vi.hoisted(() => ({ played: [] as string[] }));
vi.mock("../src/tg/tts", async (orig) => {
  const real = await orig<typeof import("../src/tg/tts")>();
  return {
    ...real,
    playSpeech: (text: string) => {
      speech.played.push(text);
      return Promise.resolve();
    },
    stopSpeech: () => undefined,
  };
});

const ME = "6f1c2b3a-1111-4a2b-9c3d-000000000001";
const L = (ru: string) => ({ ru, uz: `${ru} uz` });

/* ================================================================ pure logic */

describe("the parts of a short lesson", () => {
  const micro = (code: "words" | "phrases" | "dialogue" = "words") => ({ format: "micro" as const, part: { code, index: 1, total: 3 } });
  it("a stage belongs to a part: retrieval and words — «Слова», phrases — «Фразы», the rest — «Диалог и проверка»", () => {
    expect(partOfStage("retrieval")).toBe("words");
    expect(partOfStage("words")).toBe("words");
    expect(partOfStage("phrases")).toBe("phrases");
    expect(partOfStage("roleplay")).toBe("dialogue");
    expect(partOfStage("assessment")).toBe("dialogue");
    expect(partOfStage(null)).toBe("dialogue");
  });
  it("the header: none for a classic lesson; the part on screen, its number and the strip of three", () => {
    expect(partHeader({ format: "classic", part: null }, { type: "item", stage: "retrieval" })).toBeNull();
    expect(partHeader(micro(), { type: "item", stage: "words" })).toEqual({ part: "words", index: 1, total: 3, strip: ["current", "pending", "pending"] });
    expect(partHeader(micro("phrases"), { type: "tip", stage: "phrases" })!.strip).toEqual(["done", "current", "pending"]);
    // the pause after the part «Фразы»: two parts done
    expect(partHeader(micro("phrases"), { type: "part_done", stage: "phrases", part: "phrases" } as never)!.strip).toEqual(["done", "done", "pending"]);
    expect(partHeader(micro("dialogue"), { type: "done", stage: "summary" })!.strip).toEqual(["done", "done", "done"]);
    // no step yet: the part of the session
    expect(partHeader(micro("dialogue"), null)!.index).toBe(3);
  });
  it("the minutes of a card are the sum of its parts; no parts — the duration of the card", () => {
    expect(partsMinutes([{ part: "words", minutes: 3 }, { part: "phrases", minutes: 2 }, { part: "dialogue", minutes: 4 }], 20)).toBe(9);
    expect(partsMinutes([], 20)).toBe(20);
    expect(partsMinutes(null, 15)).toBe(15);
  });
  it("the ids of a list for one request of the parts: unique, ≤ 50, nulls skipped", () => {
    const many = Array.from({ length: 60 }, (_, i) => ({ lesson_id: `l-${i}` }));
    expect(cardIds([{ lesson_id: "a" }, null, { lesson_id: "a" }, { lesson_id: "b" }])).toEqual(["a", "b"]);
    expect(cardIds(many)).toHaveLength(50);
  });
});

describe("practice items and «Соедините пары»", () => {
  it("the kind of a practice item", () => {
    expect(practiceKind({ item_type: "meaning_choice", options: [] })).toBe("choice");
    expect(practiceKind({ item_type: "en_choice", options: [] })).toBe("choice");
    expect(practiceKind({ item_type: "listen_choice", options: [] })).toBe("listen");
    expect(practiceKind({ item_type: "match_pairs", options: [] })).toBe("pairs");
    expect(practiceKind({ item_type: "assemble", options: [] })).toBe("assemble");
    expect(practiceKind({ item_type: "single_choice", options: [] })).toBeNull();
  });
  it("tap-tap: a word on either side, then its match on the other; a tap on a pair undoes it (F9-8)", () => {
    let s = pairsStart();
    // the translation first: it waits for its word, a second tap unpicks it
    s = pairsTap(s, "right", 0);
    expect(s).toEqual({ pick: null, pickR: 0, pairs: [] });
    s = pairsTap(s, "right", 0);
    expect(s).toEqual(pairsStart());
    s = pairsTap(pairsTap(s, "right", 1), "left", 0);
    expect(s).toEqual({ pick: null, pickR: null, pairs: [[0, 1]] });
    s = pairsTap(s, "left", 0); // undo
    expect(s).toEqual(pairsStart());
    s = pairsTap(s, "left", 0);
    expect(s.pick).toBe(0);
    s = pairsTap(s, "left", 0); // unpick
    expect(s.pick).toBeNull();
    s = pairsTap(pairsTap(s, "left", 2), "right", 1);
    expect(s).toEqual({ pick: null, pickR: null, pairs: [[2, 1]] });
    s = pairsTap(pairsTap(s, "left", 0), "right", 2);
    expect(pairsAnswer(s, 3)).toBeNull(); // not every word has its pair yet
    s = pairsTap(pairsTap(s, "left", 1), "right", 0);
    expect(pairsAnswer(s, 3)).toEqual({ pairs: [[0, 2], [1, 0], [2, 1]] });
    // undo by the left or by the right word
    expect(pairsTap(s, "left", 2).pairs).toHaveLength(2);
    expect(pairsTap(s, "right", 2).pairs.find((p) => p[0] === 0)).toBeUndefined();
  });
  it("the marks of a checked choice (F9-1): the right option, the chosen wrong one; «Не знаю» — only the right one", () => {
    const opts = ["два", "один", "три", "десять"];
    expect(optionVerdicts(opts, 0, { correct: false, correct_answer: "один" })).toEqual(["wrong", "right", null, null]);
    expect(optionVerdicts(opts, 1, { correct: true, correct_answer: null })).toEqual([null, "right", null, null]);
    expect(optionVerdicts(opts, null, { correct: false, correct_answer: "  ОДИН " })).toEqual([null, "right", null, null]);
    // the right text not among the options (a gap with another case or form): only the chosen one is marked wrong
    expect(optionVerdicts(["go", "went"], 0, { correct: false, correct_answer: "gone" })).toEqual(["wrong", null]);
    expect(optionVerdicts(opts, 2, null)).toEqual([null, null, null, null]);
  });
  it("the right pairs of a wrong answer → the wrong words and their translation", () => {
    const m = pairsCorrection("one — один; three — три", ["one", "two", "three"]);
    expect([...m.entries()]).toEqual([[0, "один"], [2, "три"]]);
    expect(pairsCorrection(null, ["one"]).size).toBe(0);
    expect(pairsCorrection("garbage", ["one"]).size).toBe(0);
  });
});

describe("«Слишком сложно», «Как вам урок?», «Проверить уровень»", () => {
  it("«Слишком сложно» — a lesson that goes on; «Как вам урок?» — a finished lesson", () => {
    expect(canSayTooHard({ kind: "lesson", status: "in_progress" })).toBe(true);
    expect(canSayTooHard({ kind: "lesson", status: "paused" })).toBe(true);
    expect(canSayTooHard({ kind: "lesson", status: "completed" })).toBe(false);
    expect(canSayTooHard({ kind: "level_check", status: "in_progress" })).toBe(false);
    expect(canSayTooHard({ kind: "scenario", status: "in_progress" })).toBe(false);
    expect(canRate({ kind: "lesson", status: "completed" })).toBe(true);
    expect(canRate({ kind: "scenario", status: "completed" })).toBe(false);
    expect(lowerBand("A1")).toBe("A0");
    expect(lowerBand("A0")).toBe("A0");
  });
  it("the result of a level check is told apart from a lesson summary; 8 of 10 — 80 %", () => {
    const lv: LevelCheckResult = { session_id: "s", band: "A1", correct: 8, total: 10, passed: true, mistakes: [], next_attempt_at: "2026-11-30T10:00:00Z" };
    expect(isLevelResult(lv)).toBe(true);
    expect(isLevelResult({ kind: "lesson", band: "A1" } as unknown as LessonSummary)).toBe(false);
    expect(levelCheckPct(lv)).toBe(80);
    expect(levelCheckPct({ correct: 0, total: 0 })).toBe(0);
  });
  it("the button of a level: hidden for a counted level, the time of the next attempt after a try", () => {
    const lv = (o: Partial<CourseTreeLevel>): Pick<CourseTreeLevel, "covered" | "level_check"> => ({ covered: false, level_check: { available: true, next_attempt_at: null }, ...o });
    expect(levelCheckState(lv({ covered: true }))).toEqual({ kind: "hidden" });
    expect(levelCheckState(lv({}))).toEqual({ kind: "available" });
    expect(levelCheckState(lv({ level_check: { available: false, next_attempt_at: "2026-11-30T10:00:00Z" } }))).toEqual({ kind: "wait", at: "2026-11-30T10:00:00Z" });
    // the last level of the learner's audience (learning-plan): not offered, no «Проверить уровень» without a date
    expect(levelCheckState(lv({ level_check: { available: false, next_attempt_at: null } }))).toEqual({ kind: "hidden" });
  });
  it("«Как вам урок?» on the first level: nothing to lower (F9-4)", () => {
    const lvl = (band: "A0" | "A1"): CourseTreeLevel => ({ band, covered: false, level_check: { available: true, next_attempt_at: null }, modules: [] });
    expect(isFirstLevel({ working_band: "A0", levels: [lvl("A0"), lvl("A1")] })).toBe(true);
    expect(isFirstLevel({ working_band: "A1", levels: [lvl("A0"), lvl("A1")] })).toBe(false);
    expect(isFirstLevel({ working_band: null, levels: [lvl("A0")] })).toBe(false);
    expect(isFirstLevel({ working_band: "A0", levels: [] })).toBe(false);
  });
  it("the card «Продолжить» names every kind of session in RU and UZ; the button by the kind (F9-2)", () => {
    const kinds: Record<LearnerSessionKind, true> = { lesson: true, scenario: true, media: true, review: true, reading: true, duel: true, level_check: true };
    for (const k of Object.keys(kinds).filter((x) => x !== "duel")) {
      for (const lang of ["ru", "uz"] as const) expect(translate(lang, `ls.kind.${k}` as never)).not.toBe(`ls.kind.${k}`);
    }
    expect(translate("ru", "ls.kind.level_check")).toBe("Проверка уровня");
    expect(translate("uz", "ls.kind.level_check")).toBe("Darajani tekshirish");
    expect(translate("ru", continueKey("level_check"))).toBe("Продолжить проверку");
    expect(translate("ru", continueKey("lesson"))).toBe("Продолжить урок");
    expect(translate("ru", continueKey("review"))).toBe("Продолжить");
  });
  it("the rating given on this device is remembered per session", () => {
    ratings.set("s-1", "hard");
    expect(ratings.get("s-1")).toBe("hard");
    expect(ratings.get("s-2")).toBeNull();
  });
});

describe("word sets", () => {
  const set = (o: Partial<WordSetProgress>): WordSetProgress =>
    ({ set_id: "x", title: L("x"), description: L("x"), category: "pos", part_of_speech: "verb", topic: null, level: "A0", audience: ["adults"], icon: "verb", words_count: 10, total: 10, new: 10, learning: 0, due: 0, known: 0, ...o }) as WordSetProgress;
  const items = [set({ set_id: "v0" }), set({ set_id: "a1", level: "A1", icon: "adjective" }), set({ set_id: "food", category: "topic", topic: "food", icon: "food" })];
  it("filters «Части речи» / «Темы» and the level; the levels present in a category", () => {
    expect(filterSets(items, "pos", null).map((s) => s.set_id)).toEqual(["v0", "a1"]);
    expect(filterSets(items, "pos", "A1").map((s) => s.set_id)).toEqual(["a1"]);
    expect(filterSets(items, "topic", null).map((s) => s.set_id)).toEqual(["food"]);
    expect(setLevels(items, "pos")).toEqual(["A0", "A1"]);
    expect(setLevels(items, "topic")).toEqual(["A0"]);
  });
  it("the progress: known of the total, the words already in the dictionary; «Знаю это» — not for a known word", () => {
    expect(setProgress({ total: 18, known: 4, learning: 3, due: 1, new: 10 })).toEqual({ pct: 22, inDictionary: 8 });
    expect(setProgress({ total: 0, known: 0, learning: 0, due: 0, new: 0 }).pct).toBe(0);
    expect(canMarkKnown("new")).toBe(true);
    expect(canMarkKnown("due")).toBe(true);
    expect(canMarkKnown("known")).toBe(false);
  });
});

describe("the routes of «Что нового» (s9)", () => {
  it("all_lessons → «Уроки» in the mode «Все уроки»; word_sets → «Словарь», the section «Наборы слов»", () => {
    expect(routeTarget("all_lessons", { tab: "home", stack: [{ name: "news" } as Pushed] })).toEqual({ tab: "lessons", stack: [], section: "all_lessons" });
    expect(routeTarget("word_sets", { tab: "home", stack: [] })).toEqual({ tab: "review", stack: [], section: "word_sets" });
  });
  it("a section of a route is used once: the next pushed screen ends it (F9-5)", () => {
    const { result } = renderHook(() => useNav({ tab: "lessons", stack: [], section: "all_lessons" }));
    expect(result.current.section).toBe("all_lessons");
    act(() => result.current.push({ name: "lessonCard", id: "l-1" }));
    expect(result.current.section).toBeUndefined();
    act(() => result.current.back());
    expect(result.current).toMatchObject({ tab: "lessons", stack: [] });
    expect(result.current.section).toBeUndefined();
  });
  it("the names of the note s9 in Uzbek", () => {
    expect(translate("uz", "al.all")).toBe("Barcha darslar");
    expect(translate("uz", "ws.title")).toBe("Soʻzlar toʻplamlari");
    expect(translate("uz", "th.menu")).toBe("Juda qiyin");
    expect(translate("uz", "lv.check")).toBe("Darajani tekshirish");
    expect(translate("uz", "rv.title")).toBe("Kunlik takrorlash");
  });
});

/* ================================================================ screens on the fake BFF */

function fakeServer(o: { kid?: boolean; lessons?: LessonsScenario } = {}) {
  const lessons = new MockLessons(o.lessons ?? {}, { self: ME });
  const memory = new MockMemory({}, lessons, { self: ME });
  const calls: Array<{ key: string; body: any; search: string; headers: Record<string, string> }> = []; // eslint-disable-line @typescript-eslint/no-explicit-any
  const fetchImpl = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://x");
    const method = init?.method ?? "GET";
    const key = `${method} ${url.pathname}`;
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    const headers: Record<string, string> = {};
    for (const [k, v] of Object.entries((init?.headers ?? {}) as Record<string, string>)) headers[k.toLowerCase()] = v;
    calls.push({ key, body, search: url.search, headers });
    const json = (b: unknown, status = 200) => new Response(b === undefined || status === 204 ? null : JSON.stringify(b), { status, headers: { "Content-Type": "application/json" } });
    const res =
      memory.handle(method, url.pathname, url.searchParams, body ?? {}, headers, {
        owner: ME,
        kid: !!o.kid,
        lang: "ru",
        account: { age_band: "18+", guardian_consent: "not_required" },
        purposes: ["terms", "privacy", "learning"],
        childVoice: () => null,
        setChildVoice: () => null,
        raw: null,
      }) ?? lessons.handle(method, url.pathname, url.searchParams, body ?? {}, headers, { owner: ME, kids: !!o.kid });
    if (res) return res.code ? json({ code: res.code, message: res.code, trace_id: "t", details: res.details ?? {} }, res.status) : json(res.body, res.status);
    return json({ code: "NOT_FOUND", message: "", trace_id: "t", details: {} }, 404);
  }) as typeof fetch;
  const client = new ApiClient({ baseUrl: "", fetchImpl, storage: null, timezone: () => "Asia/Tashkent" });
  return { lessons, memory, calls, bff: createBff(client), callsTo: (k: string | RegExp) => calls.filter((c) => (typeof k === "string" ? c.key === k : k.test(c.key))) };
}
type Server = ReturnType<typeof fakeServer>;

const PLAN: LearningPlan = {
  learner_id: ME, goal: "travel", level_self: "beginner", topics: [], ui_lang: "ru", explain_lang: "ru", course_pair: "ru-en",
  schedule: { preset: "daily", days: [1, 2, 3, 4, 5, 6, 7], preferred_time: "19:00", duration_min: 20, reminders_enabled: true, timezone: "Asia/Tashkent" },
  onboarding_completed_at: "2026-11-10T08:00:00Z", updated_at: "2026-11-10T08:00:00Z", version: 1,
};
function appSession(kid: boolean): SessionResponse {
  const learner = { learner_id: ME, kind: kid ? ("child" as const) : ("self" as const), display_name: "Азиз", age_band: kid ? ("6-9" as const) : ("18+" as const), is_active: true, onboarding_completed: true, voice_consent: false };
  return {
    access_token: "acc", expires_in: 900, refresh_token: "ref",
    account: { user_id: ME, display_name: "Азиз", username: null, locale: "ru", status: "ACTIVE", is_new: false, age_band: "18+", guardian_consent: "not_required" },
    learner, learners: [learner],
    security: { pin_enabled: false, pin_length: null, biometric_enabled: false, pin_required: false, locked_until: null, pin_reset_effective_at: null },
    consent: { accepted: true, policy_version: "1.2", current_policy_version: "1.2", accepted_at: "2026-11-10T08:00:00Z", evidence_hash: "x", purposes: ["terms", "privacy", "learning"] },
    onboarding_completed: true, start_param: null,
  };
}

let navRef: Nav | null = null;
function Shell({ server, kid, tab, stack, section }: { server: Server; kid?: boolean; tab?: Tab; stack?: Pushed[]; section?: TabSection }) {
  const [plan, setPlan] = useState<LearningPlan>(PLAN);
  const nav = useNav({ tab: tab ?? "lessons", stack: stack ?? [], section });
  navRef = nav;
  const ctx: AppCtx = {
    bff: server.bff, session: appSession(!!kid), applySession: async () => undefined, syncProfile: () => undefined, patchSession: () => undefined,
    plan, setPlan, reloadPlan: async () => plan, langs: null, reloadLangs: async () => null, config: FALLBACK_CONFIG, nav, unread: 0, setUnread: () => undefined, refreshUnread: () => undefined,
    openLink: () => undefined, endSession: () => undefined, deviceTz: "Asia/Tashkent", online: true,
  };
  const p = nav.top;
  let body = null;
  if (!p) body = nav.tab === "review" ? <Dictionary /> : <LessonsTab />;
  else if (p.name === "player") body = <LessonPlayer key={p.sessionId} sessionId={p.sessionId} />;
  else if (p.name === "lessonSummary") body = <LessonSummaryScreen key={p.sessionId} sessionId={p.sessionId} initial={p.summary} fresh={!!p.fresh} />;
  else if (p.name === "lessonCard") body = <LessonCardScreen key={p.id} id={p.id} replaces={p.replaces} />;
  else if (p.name === "levelResult") body = <LevelResultScreen result={p.result} />;
  else if (p.name === "wordSet") body = <WordSetScreen key={p.id} id={p.id} />;
  else if (p.name === "review") body = <ReviewPlayer key={p.sessionId ?? "daily"} autostart={p.autostart} sessionId={p.sessionId} />;
  else body = <p data-testid={`at-${p.name}`}>{p.name}</p>;
  return (
    <AppProvider value={ctx}>
      <div className="app" data-learner={kid ? "child" : "self"}>
        {body}
        <PopupHost />
        <ToastHost />
      </div>
    </AppProvider>
  );
}
function mount(o: { kid?: boolean; lessons?: LessonsScenario; tab?: Tab; stack?: Pushed[]; lang?: "ru" | "uz"; server?: Server; section?: TabSection } = {}) {
  const server = o.server ?? fakeServer(o);
  render(
    <I18nProvider initial={o.lang ?? "ru"}>
      <Shell server={server} kid={o.kid} tab={o.tab} stack={o.stack} section={o.section} />
    </I18nProvider>,
  );
  return server;
}
function start(server: Server, lessonId: string, kid = false): string {
  const s = server.lessons.handle("POST", `/v1/lessons/${lessonId}/sessions`, new URLSearchParams(), {}, { "idempotency-key": crypto.randomUUID() }, { owner: ME, kids: kid });
  return (s!.body as LessonSession).session_id;
}
/** Answers on the engine up to «done» and finishes (the summary as the player passes it). */
function finishOnEngine(server: Server, id: string, kid = false) {
  const run = server.lessons.runs.get(id)!;
  for (let i = 0; i < 40 && server.lessons.current(run).type !== "done"; i++) {
    const st = server.lessons.current(run);
    const body =
      st.type === "item"
        ? st.item.item_type === "match_pairs"
          ? { pairs: [[0, 1], [1, 2], [2, 0]] }
          : st.item.item_type === "assemble"
            ? { answer: ["Two", "coffees,", "please."] }
            : { answer: 0 }
        : st.type === "roleplay"
          ? { choice_id: st.choices[0]!.choice_id }
          : st.type === "open_answer"
            ? { text: "ok" }
            : {};
    server.lessons.answer(run, st.step_id, body);
  }
  return server.lessons.handle("POST", `/v1/sessions/${id}/finish`, new URLSearchParams(), {}, {}, { owner: ME, kids: kid })!.body as LessonSummary;
}

beforeEach(() => {
  navRef = null;
  speech.played.length = 0;
  playerMarker.clear();
  window.sessionStorage.clear();
});
afterEach(() => {
  playerMarker.clear();
});

describe("the short lesson in the player", () => {
  it("words → pairs → the pause of a part → the tip with «Объясни проще» → assembly → the dialogue with the replies first → the check → the summary", async () => {
    const server = fakeServer();
    const id = start(server, MICRO_LESSON);
    mount({ server, stack: [{ name: "lessonCard", id: MICRO_LESSON }, { name: "player", sessionId: id }] });
    // the header: the part, not the five stages
    expect(await screen.findByTestId("pl-word-intro")).toBeInTheDocument();
    expect(screen.getByTestId("pl-stage")).toHaveTextContent("Слова");
    expect(screen.getByTestId("pl-parts")).toBeInTheDocument();
    expect(screen.queryByTestId("pl-strip")).toBeNull();
    // 1. the introduction: three words with «Послушать», the translation and an example
    expect(screen.getByTestId("pl-word-kw-1")).toHaveTextContent("one");
    expect(screen.getByTestId("pl-word-kw-1")).toHaveTextContent("один");
    expect(screen.getByTestId("pl-word-kw-1")).toHaveTextContent("I have one cat.");
    expect(screen.getByTestId("pl-speak-kw-2")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("pl-next"));
    // 2. the meaning: a wrong choice — told at once, with the right answer
    expect(await screen.findByTestId("pl-item-meaning_choice")).toBeInTheDocument();
    expect(screen.getByTestId("pl-prompt")).toHaveTextContent("one");
    await userEvent.click(screen.getByTestId("pl-opt-0"));
    await userEvent.click(screen.getByTestId("pl-answer"));
    expect(await screen.findByTestId("pl-feedback")).toHaveTextContent("Пока неверно");
    expect(screen.getByTestId("pl-right-answer")).toHaveTextContent("один");
    // F9-1: the marks on the options — the chosen wrong one ✗ «неверно» (no tick of the choice), the right one «верно»
    const mine = screen.getByTestId("pl-opt-0");
    expect(mine).toHaveAttribute("data-verdict", "wrong");
    expect(mine).toHaveTextContent("неверно");
    expect(mine).not.toHaveClass("on");
    const right = screen.getAllByTestId(/^pl-opt-\d$/).find((b) => b.getAttribute("data-verdict") === "right")!;
    expect(right).toHaveTextContent("один");
    expect(right).toHaveTextContent("верно");
    expect(screen.getAllByTestId(/^pl-opt-\d$/).filter((b) => b.hasAttribute("data-verdict"))).toHaveLength(2);
    // the verdict is pinned in the foot, next to «Дальше» (seen without scrolling)
    expect(screen.getByTestId("pl-feedback").closest(".foot")).not.toBeNull();
    await userEvent.click(screen.getByTestId("pl-next"));
    // 3. «Послушай и выбери»: the word plays once by itself, the button plays it again; the second mistake in a row
    expect(await screen.findByTestId("pl-item-listen_choice")).toBeInTheDocument();
    await waitFor(() => expect(speech.played).toEqual(["two"]));
    expect(screen.getByTestId("pl-listen")).toHaveTextContent("Послушать ещё раз");
    await userEvent.click(screen.getByTestId("pl-opt-0"));
    await userEvent.click(screen.getByTestId("pl-answer"));
    expect(await screen.findByTestId("pl-feedback")).toHaveTextContent("Пока неверно");
    expect(speech.played).toEqual(["two"]); // not again on a re-render
    await userEvent.click(screen.getByTestId("pl-next"));
    // 4. the easy mode after two mistakes: 3 options and the hint at once — one block (F9-9), not a plaque, a pill and a card
    expect(await screen.findByTestId("pl-item-en_choice")).toBeInTheDocument();
    expect(screen.getAllByTestId("pl-easy")).toHaveLength(1);
    expect(screen.getByTestId("pl-easy")).toHaveTextContent("Лёгкий режим: меньше вариантов и подсказка");
    expect(within(screen.getByTestId("pl-easy")).getByTestId("pl-auto-hint")).toHaveTextContent("Слово начинается на «t»");
    expect(screen.queryByText("лёгкий режим")).toBeNull();
    expect(screen.queryByText(/с переводом/)).toBeNull();
    expect(screen.getAllByTestId(/^pl-opt-\d$/)).toHaveLength(3);
    await userEvent.click(screen.getByText("three"));
    await userEvent.click(screen.getByTestId("pl-answer"));
    expect(await screen.findByTestId("pl-feedback")).toHaveTextContent("Верно");
    await userEvent.click(screen.getByTestId("pl-next"));
    // 5. «Соедините пары»: tap-tap; «Ответить» only when every word has its pair; the wrong pairs are shown right
    expect(await screen.findByTestId("pl-pairs")).toBeInTheDocument();
    // F9-8: the translations are not locked (a pick on the right waits for its word); a second tap unpicks it
    expect(screen.getByTestId("pl-pair-r-0")).toBeEnabled();
    await userEvent.click(screen.getByTestId("pl-pair-r-0"));
    expect(screen.getByTestId("pl-pair-r-0")).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(screen.getByTestId("pl-pair-r-0"));
    expect(screen.getByTestId("pl-pair-r-0")).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(screen.getByTestId("pl-pair-l-0"));
    expect(screen.getByText("Выбрано: one")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("pl-pair-r-0")); // one — три (wrong)
    await userEvent.click(screen.getByTestId("pl-pair-l-1"));
    await userEvent.click(screen.getByTestId("pl-pair-r-2")); // two — два
    expect(screen.getByTestId("pl-answer")).toBeDisabled();
    await userEvent.click(screen.getByTestId("pl-pair-l-2"));
    await userEvent.click(screen.getByTestId("pl-pair-r-1")); // three — один (wrong)
    await userEvent.click(screen.getByTestId("pl-answer"));
    expect(server.callsTo(/\/steps\/s\d+$/).at(-1)!.body).toEqual({ pairs: [[0, 0], [1, 2], [2, 1]] });
    expect(await screen.findByTestId("pl-pairs-right")).toHaveTextContent("one — один");
    expect(screen.getByTestId("pl-pairs-right")).toHaveTextContent("three — три");
    expect(screen.getByTestId("pl-pairs-right")).not.toHaveTextContent("two");
    expect(screen.queryByTestId("pl-right-answer")).toBeNull();
    await userEvent.click(screen.getByTestId("pl-next"));
    // 6. the pause between the parts: «Часть 1 из 3 готова», the score, «Дальше» / «Позже»
    expect(await screen.findByTestId("pl-part-title")).toHaveTextContent("Часть 1 из 3 готова");
    expect(screen.getByTestId("pl-part-score")).toHaveTextContent("Верно 1 из 4");
    expect(screen.getByTestId("pl-part-strip")).toHaveAccessibleName("Готово частей: 1 из 3. Сейчас: Слова");
    expect(screen.getByTestId("pl-later")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("pl-next"));
    // 7. the tip of «Фразы» with «Объясни проще»: the step stays
    expect(await screen.findByTestId("pl-tip-text")).toHaveTextContent("Число ставим перед словом");
    expect(screen.getByTestId("pl-stage")).toHaveTextContent("Фразы");
    await userEvent.click(screen.getByTestId("pl-simpler"));
    expect(await screen.findByTestId("pl-simpler-card")).toHaveTextContent("three books");
    expect(screen.getByTestId("pl-tip")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("pl-next"));
    // 8. the assembly of a phrase by tiles
    expect(await screen.findByTestId("pl-item-assemble")).toBeInTheDocument();
    for (const i of [1, 2, 0]) await userEvent.click(screen.getByTestId(`pl-tile-${i}`));
    await userEvent.click(screen.getByTestId("pl-answer"));
    expect(server.callsTo(/\/steps\/s\d+$/).at(-1)!.body).toEqual({ answer: ["Two", "coffees,", "please."] });
    expect(await screen.findByTestId("pl-feedback")).toHaveTextContent("Верно");
    await userEvent.click(screen.getByTestId("pl-next"));
    // 9. the gap by a choice
    expect(await screen.findByTestId("pl-item-gap_fill")).toBeInTheDocument();
    await userEvent.click(screen.getByText("one"));
    await userEvent.click(screen.getByTestId("pl-answer"));
    expect(await screen.findByTestId("pl-feedback")).toHaveTextContent("Верно");
    await userEvent.click(screen.getByTestId("pl-next"));
    expect(await screen.findByTestId("pl-part-title")).toHaveTextContent("Часть 2 из 3 готова");
    await userEvent.click(screen.getByTestId("pl-next"));
    // 10. the dialogue: the replies first, the own answer behind «Ответить своими словами»
    expect(await screen.findByTestId("pl-roleplay")).toBeInTheDocument();
    expect(screen.getByTestId("rp-choices")).toBeInTheDocument();
    expect(screen.queryByTestId("rp-input")).toBeNull();
    await userEvent.click(screen.getByTestId("rp-own-words"));
    expect(screen.getByTestId("rp-input")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("rp-choices-back"));
    await userEvent.click(screen.getByTestId("rp-choice-c-two"));
    expect(await screen.findByTestId("pl-outcome")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("pl-next"));
    // 11. the check without hints (no correctness until the summary)
    expect(await screen.findByTestId("pl-graded")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("pl-opt-0"));
    await userEvent.click(screen.getByTestId("pl-answer"));
    await userEvent.click(await screen.findByTestId("pl-finish"));
    await waitFor(() => expect(navRef!.top?.name).toBe("lessonSummary"));
    // the summary asks «Как вам урок?»
    expect(await screen.findByTestId("rate-lesson")).toHaveTextContent("Как вам урок?");
  }, 40_000);

  it("«Позже» at the end of a part: the lesson pauses, the toast names the next part; back — the next part starts", async () => {
    const server = fakeServer();
    const id = start(server, MICRO_LESSON);
    const run = server.lessons.runs.get(id)!;
    for (let i = 0; i < 10 && server.lessons.current(run).type !== "part_done"; i++) {
      const st = server.lessons.current(run);
      server.lessons.answer(run, st.step_id, st.type === "item" ? (st.item.item_type === "match_pairs" ? { pairs: [[0, 1], [1, 2], [2, 0]] } : { answer: 0 }) : {});
    }
    mount({ server, stack: [{ name: "lessonCard", id: MICRO_LESSON }, { name: "player", sessionId: id }] });
    await userEvent.click(await screen.findByTestId("pl-later"));
    await waitFor(() => expect(navRef!.top?.name).toBe("lessonCard"));
    expect(server.callsTo(`POST /v1/sessions/${id}/pause`)).toHaveLength(1);
    expect(await screen.findByTestId("toast")).toHaveTextContent("Урок на паузе — продолжите с части 2");
    expect(server.lessons.runs.get(id)!.view.status).toBe("paused");
    cleanupRender();
    mount({ server, stack: [{ name: "player", sessionId: id }] });
    // the pause of the player → «Продолжить»; the part «Фразы» starts with its tip
    const resume = await screen.findByTestId("pl-resume").catch(() => null);
    if (resume) await userEvent.click(resume);
    expect(await screen.findByTestId("pl-tip")).toBeInTheDocument();
    expect(screen.getByTestId("pl-stage")).toHaveTextContent("Фразы");
  });

  it("a child: the replies only, no own answer; the title of the pause praises", async () => {
    const server = fakeServer({ kid: true });
    const id = start(server, MICRO_LESSON, true);
    const run = server.lessons.runs.get(id)!;
    for (let i = 0; i < 10 && server.lessons.current(run).type !== "part_done"; i++) {
      const st = server.lessons.current(run);
      server.lessons.answer(run, st.step_id, st.type === "item" ? (st.item.item_type === "match_pairs" ? { pairs: [[0, 1], [1, 2], [2, 0]] } : { answer: 0 }) : {});
    }
    mount({ server, kid: true, stack: [{ name: "player", sessionId: id }] });
    expect(await screen.findByTestId("pl-part-title")).toHaveTextContent("Часть 1 из 3 готова — молодец!");
    for (let i = 0; i < 10 && server.lessons.current(run).type !== "roleplay"; i++) {
      const st = server.lessons.current(run);
      server.lessons.answer(run, st.step_id, st.type === "item" ? (st.item.item_type === "assemble" ? { answer: ["Two", "coffees,", "please."] } : { answer: 0 }) : {});
    }
    cleanupRender();
    mount({ server, kid: true, stack: [{ name: "player", sessionId: id }] });
    expect(await screen.findByTestId("rp-choices")).toBeInTheDocument();
    expect(screen.queryByTestId("rp-own-words")).toBeNull();
    expect(screen.queryByTestId("rp-input")).toBeNull();
  });

  it("a lesson started before the release plays with the old player (the five stages)", async () => {
    const server = fakeServer();
    const id = start(server, "l-a1-03-cafe");
    mount({ server, stack: [{ name: "player", sessionId: id }] });
    expect(await screen.findByTestId("pl-item-single_choice")).toBeInTheDocument();
    expect(screen.getByTestId("pl-stage-of")).toHaveTextContent("этап 1 из 5");
    expect(screen.queryByTestId("pl-parts")).toBeNull();
  });
});

describe("«Слишком сложно»", () => {
  it("the menu of a lesson → a reason → the easy mode, the level one step lower and a simpler lesson; «Открыть» replaces the player", async () => {
    const server = fakeServer();
    const id = start(server, "l-a1-03-cafe");
    mount({ server, stack: [{ name: "lessonCard", id: "l-a1-03-cafe" }, { name: "player", sessionId: id }] });
    await screen.findByTestId("pl-item-single_choice");
    await userEvent.click(screen.getByTestId("pl-menu"));
    await userEvent.click(await screen.findByTestId("pl-too-hard"));
    const sheet = await screen.findByTestId("th-sheet");
    expect(sheet).toHaveTextContent("Сделаем урок проще");
    await userEvent.click(within(screen.getByTestId("th-reasons")).getByText("Слова"));
    await userEvent.click(screen.getByTestId("th-go"));
    expect(await screen.findByTestId("th-result-text")).toHaveTextContent("Ваш уровень теперь A0");
    expect(server.callsTo(`POST /v1/sessions/${id}/too-hard`)[0]!.body).toEqual({ reason: "words" });
    expect(server.lessons.tooHardCalls).toEqual([{ session_id: id, reason: "words" }]);
    expect(screen.getByTestId("th-suggested")).toHaveTextContent("Буквы и звуки");
    // the session is re-read: the easy mode is on
    await waitFor(() => expect(server.callsTo(`GET /v1/sessions/${id}`).length).toBeGreaterThan(0));
    await userEvent.click(screen.getByTestId("th-open"));
    await waitFor(() => expect(navRef!.top).toEqual({ name: "lessonCard", id: "l-a0-01-letters", replaces: id }));
    expect(server.lessons.runs.get(id)!.view.status).toBe("paused");
    expect(server.lessons.runs.get(id)!.view.easy_mode).toBe(true);
    // F9-3: «Начать урок» closes the hard lesson and starts the simpler one — no «Есть незавершённое занятие»
    expect(await screen.findByTestId("lc-replaces")).toHaveTextContent("Прошлый урок закроем");
    await userEvent.click(screen.getByTestId("lc-start"));
    await waitFor(() => expect(navRef!.top?.name).toBe("player"));
    expect(screen.queryByTestId("active-session-sheet")).toBeNull();
    expect(server.callsTo(`POST /v1/sessions/${id}/cancel`)).toHaveLength(1);
    expect(server.lessons.runs.get(id)!.view.status).toBe("cancelled");
    const next = (navRef!.top as { sessionId: string }).sessionId;
    expect(next).not.toBe(id);
    expect(server.lessons.runs.get(next)!.view.lesson_id).toBe("l-a0-01-letters");
  });

  it("the card of the simpler lesson asks as before when another session is in the way", async () => {
    const server = fakeServer();
    const other = start(server, "l-a1-04-shop");
    mount({ server, stack: [{ name: "lessonCard", id: "l-a0-01-letters", replaces: "00000000-0000-4000-8000-00000000dead" }] });
    await userEvent.click(await screen.findByTestId("lc-start"));
    expect(await screen.findByTestId("active-session-sheet")).toBeInTheDocument();
    expect(server.callsTo(/\/cancel$/)).toHaveLength(0);
    expect(server.lessons.runs.get(other)!.view.status).not.toBe("cancelled");
  });

  it("on A0 only the easy mode: no simpler lesson; «Продолжить» goes on with the lesson in the easy mode", async () => {
    const server = fakeServer({ lessons: { workingBand: "A0" } });
    const id = start(server, MICRO_LESSON);
    mount({ server, stack: [{ name: "player", sessionId: id }] });
    await screen.findByTestId("pl-word-intro");
    await userEvent.click(screen.getByTestId("pl-menu"));
    await userEvent.click(await screen.findByTestId("pl-too-hard"));
    await userEvent.click(await screen.findByTestId("th-go"));
    expect(server.callsTo(`POST /v1/sessions/${id}/too-hard`)[0]!.body).toEqual({ reason: null });
    expect(await screen.findByTestId("th-result-text")).toHaveTextContent("Это уже самый первый уровень");
    expect(screen.queryByTestId("th-suggested")).toBeNull();
    await userEvent.click(screen.getByTestId("th-stay"));
    await waitFor(() => expect(screen.queryByTestId("th-sheet-done")).toBeNull());
    await userEvent.click(screen.getByTestId("pl-next"));
    expect(await screen.findByTestId("pl-auto-hint")).toBeInTheDocument();
    expect(screen.getByTestId("pl-easy")).toBeInTheDocument();
  });

  it("not in a level check", async () => {
    const server = fakeServer();
    const r = server.lessons.handle("POST", "/v1/level-checks", new URLSearchParams(), { band: "A1" }, { "idempotency-key": "k1" }, { owner: ME, kids: false })!;
    const id = (r.body as LessonSession).session_id;
    mount({ server, stack: [{ name: "player", sessionId: id }] });
    await screen.findByTestId("pl-graded");
    await userEvent.click(screen.getByTestId("pl-menu"));
    await screen.findByTestId("pl-menu-sheet");
    expect(screen.queryByTestId("pl-too-hard")).toBeNull();
    expect(screen.queryByTestId("pl-hint-btn")).toBeNull();
  });
});

describe("«Как вам урок?»", () => {
  it("«Сложно» → «Снизить уровень?» → the level is lower, a simpler lesson; the rating is sent once", async () => {
    const server = fakeServer();
    const id = start(server, "l-a1-03-cafe");
    const summary = finishOnEngine(server, id);
    mount({ server, stack: [{ name: "lessonSummary", sessionId: id, summary, fresh: true }] });
    await userEvent.click(await screen.findByTestId("rate-hard"));
    expect(await screen.findByTestId("rate-thanks")).toHaveTextContent("Спасибо");
    expect(server.callsTo(`POST /v1/sessions/${id}/difficulty`)[0]!.body).toEqual({ rating: "hard" });
    expect(screen.getByTestId("rate-offer")).toHaveTextContent("Снизить уровень?");
    await userEvent.click(screen.getByTestId("rate-lower"));
    expect(await screen.findByTestId("rate-lowered")).toHaveTextContent("Ваш уровень теперь A0");
    expect(screen.getByTestId("th-suggested")).toHaveTextContent("Буквы и звуки");
    expect(server.lessons.band(ME, false)).toBe("A0");
    // a re-render remembers the rating (no buttons again)
    cleanupRender();
    mount({ server, stack: [{ name: "lessonSummary", sessionId: id, summary }] });
    expect(await screen.findByTestId("rate-thanks")).toBeInTheDocument();
    expect(screen.queryByTestId("rate-hard")).toBeNull();
  });

  it("«Легко» — thanks, no offer; a child is asked «Как тебе урок?»; on the first level — no «Снизить уровень»", async () => {
    const server = fakeServer();
    const id = start(server, MICRO_LESSON);
    const summary = finishOnEngine(server, id);
    mount({ server, stack: [{ name: "lessonSummary", sessionId: id, summary }] });
    await userEvent.click(await screen.findByTestId("rate-easy"));
    expect(await screen.findByTestId("rate-thanks")).toBeInTheDocument();
    expect(screen.queryByTestId("rate-offer")).toBeNull();
    cleanupRender();
    const kidServer = fakeServer({ kid: true, lessons: { workingBand: "A0" } });
    const kidId = start(kidServer, MICRO_LESSON, true);
    const kidSummary = finishOnEngine(kidServer, kidId, true);
    window.sessionStorage.clear(); // the same session id in the other fake server
    mount({ server: kidServer, kid: true, stack: [{ name: "lessonSummary", sessionId: kidId, summary: kidSummary }] });
    expect(await screen.findByTestId("rate-lesson")).toHaveTextContent("Как тебе урок?");
    // F9-4: a child on A0 — nothing to lower: no «Снизить уровень», a repeat or «Наборы слов» instead
    await userEvent.click(screen.getByTestId("rate-hard"));
    expect(await screen.findByTestId("rate-first")).toHaveTextContent("Это самый первый уровень. Пройди урок ещё раз или поучи слова в «Наборах слов».");
    expect(screen.queryByTestId("rate-offer")).toBeNull();
    expect(screen.getByTestId("rate-lesson")).not.toHaveTextContent("Продолжим урок");
    await userEvent.click(screen.getByTestId("rate-to-sets"));
    await waitFor(() => expect(navRef!.tab).toBe("review"));
    expect(navRef!.section).toBe("word_sets");
    expect(kidServer.callsTo(/\/too-hard$/)).toHaveLength(0);
  });

  it("«Нет, спасибо» hides the offer; a rating saved before (409 DIFFICULTY_ALREADY_SET) — «Спасибо», not an error", async () => {
    const server = fakeServer();
    const id = start(server, "l-a1-03-cafe");
    const summary = finishOnEngine(server, id);
    mount({ server, stack: [{ name: "lessonSummary", sessionId: id, summary }] });
    await userEvent.click(await screen.findByTestId("rate-hard"));
    await userEvent.click(await screen.findByTestId("rate-no"));
    expect(screen.queryByTestId("rate-offer")).toBeNull();
    expect(server.callsTo(/\/too-hard$/)).toHaveLength(0);
    // another device rated «Нормально»; this one forgot it (the app was reopened)
    cleanupRender();
    const other = fakeServer();
    const id2 = start(other, "l-a1-03-cafe");
    const summary2 = finishOnEngine(other, id2);
    other.lessons.handle("POST", `/v1/sessions/${id2}/difficulty`, new URLSearchParams(), { rating: "ok" }, {}, { owner: ME, kids: false });
    window.sessionStorage.clear();
    mount({ server: other, stack: [{ name: "lessonSummary", sessionId: id2, summary: summary2 }] });
    await userEvent.click(await screen.findByTestId("rate-hard"));
    expect(await screen.findByTestId("rate-thanks")).toHaveTextContent("Спасибо");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByTestId("rate-offer")).toBeNull();
  });
});

describe("«Все уроки», the working level and «Проверить уровень»", () => {
  it("«Мой план» / «Все уроки»: levels → modules → lessons with the statuses and the minutes of the parts", async () => {
    const server = mount();
    await userEvent.click(within(await screen.findByTestId("ls-view")).getByText("Все уроки"));
    expect(await screen.findByTestId("all-lessons")).toBeInTheDocument();
    expect(screen.getByTestId("al-level-band")).toHaveTextContent("Мой уровень: не выбран");
    // A0 below the level of the plan — «можно пропустить»; A1 — the first «следующий», the rest «в плане»; A2 — «новый»
    await waitFor(() => expect(screen.getByTestId(`al-lesson-${MICRO_LESSON}`)).toHaveAttribute("data-status", "covered"));
    expect(screen.getByTestId("al-lesson-l-a1-03-cafe")).toHaveAttribute("data-status", "next");
    expect(screen.getByTestId("al-lesson-l-a1-03-cafe")).toHaveTextContent("следующий");
    expect(screen.getByTestId("al-lesson-l-a1-04-shop")).toHaveTextContent("в плане");
    expect(screen.getByTestId("al-lesson-l-a2-01-travel")).toHaveTextContent("новый");
    // the parts of the cards: 5 + 4 + 6 minutes (PARTS3) instead of 20
    await waitFor(() => expect(screen.getByTestId("al-lesson-l-a1-04-shop")).toHaveTextContent("15 мин"));
    expect(server.callsTo("GET /v1/lessons/parts")[0]!.search).toContain("ids=");
    // a lesson opens its card
    await userEvent.click(screen.getByTestId("al-lesson-l-a2-01-travel"));
    expect(navRef!.top).toEqual({ name: "lessonCard", id: "l-a2-01-travel" });
  });

  it("«Изменить» the level: a confirmation, then the plan starts there", async () => {
    const server = fakeServer();
    render(
      <I18nProvider initial="ru">
        <Shell server={server} stack={[]} />
      </I18nProvider>,
    );
    await userEvent.click(within(await screen.findByTestId("ls-view")).getByText("Все уроки"));
    await userEvent.click(await screen.findByTestId("al-change"));
    expect(screen.getByTestId("al-pick-save")).toBeDisabled();
    await userEvent.click(screen.getByTestId("al-pick-A2"));
    expect(screen.getByTestId("al-pick-confirm")).toHaveTextContent("План начнётся с уроков A2. Сохранить?");
    await userEvent.click(screen.getByTestId("al-pick-save"));
    expect(server.callsTo("PUT /v1/plan/level")[0]!.body).toEqual({ band: "A2" });
    expect(await screen.findByTestId("toast")).toHaveTextContent("Уровень A2 сохранён");
    await waitFor(() => expect(screen.getByTestId("al-level-band")).toHaveTextContent("Мой уровень: A2"));
    await waitFor(() => expect(screen.getByTestId("al-lesson-l-a2-01-travel")).toHaveAttribute("data-status", "next"));
    expect(screen.getByTestId("al-lesson-l-a1-03-cafe")).toHaveAttribute("data-status", "covered");
    // «Мой план» now starts at A2
    await userEvent.click(within(screen.getByTestId("ls-view")).getByText("Мой план"));
    expect(await screen.findByTestId("ls-next")).toHaveTextContent("В аэропорту");
  });

  it("«Проверить уровень»: the session without hints → the result with the mistakes; the level is counted at 80 %", async () => {
    const server = fakeServer();
    mount({ server, stack: [] });
    await userEvent.click(within(await screen.findByTestId("ls-view")).getByText("Все уроки"));
    await userEvent.click(await screen.findByTestId("al-check-A1"));
    expect(await screen.findByTestId("lv-intro")).toHaveTextContent("Верно 8 из 10 — уровень засчитан");
    await userEvent.click(screen.getByTestId("lv-go"));
    await waitFor(() => expect(navRef!.top?.name).toBe("player"));
    expect(server.callsTo("POST /v1/level-checks")[0]!.body).toEqual({ band: "A1" });
    expect(server.callsTo("POST /v1/level-checks")[0]!.headers["idempotency-key"]).toBeTruthy();
    // 5 items: one wrong (the 2nd: «a book» → «стол»)
    for (const pick of [0, 0, 0, 1, 0]) {
      expect(await screen.findByTestId("pl-graded")).toBeInTheDocument();
      await userEvent.click(await screen.findByTestId(`pl-opt-${pick}`));
      await userEvent.click(screen.getByTestId("pl-answer"));
      await waitFor(() => expect(screen.queryByTestId("pl-busy")).toBeNull());
    }
    await userEvent.click(await screen.findByTestId("pl-finish"));
    await waitFor(() => expect(navRef!.top?.name).toBe("levelResult"));
    expect(await screen.findByTestId("lv-res-title")).toHaveTextContent("Уровень A1 засчитан!");
    expect(screen.getByTestId("lv-res-score")).toHaveTextContent("Верно 4 из 5");
    expect(screen.getByTestId("lv-mistake-lc-A1-2")).toHaveTextContent("a book");
    expect(screen.getByTestId("lv-mistake-lc-A1-2")).toHaveTextContent("стол");
    expect(screen.getByTestId("lv-mistake-lc-A1-2")).toHaveTextContent("книга");
    // the check is not in the history of the sessions
    expect((server.lessons.handle("GET", "/v1/sessions", new URLSearchParams(), {}, {}, { owner: ME, kids: false })!.body as { items: unknown[] }).items).toHaveLength(0);
    // «К урокам» → «Все уроки»: A1 counted (no button), the plan goes up
    await userEvent.click(screen.getByTestId("lv-res-done"));
    expect(navRef!.section).toBe("all_lessons");
    expect(server.lessons.band(ME, false)).toBe("A2");
  }, 20_000);

  it("a second attempt the same day: the time of the next one (on the level and after 409 LEVEL_CHECK_TOO_SOON)", async () => {
    const server = fakeServer({ lessons: { checkedToday: ["A2"] } });
    mount({ server, stack: [] });
    await userEvent.click(within(await screen.findByTestId("ls-view")).getByText("Все уроки"));
    expect(await screen.findByTestId("al-check-wait-A2")).toHaveTextContent("Проверить снова можно");
    expect(screen.queryByTestId("al-check-A2")).toBeNull();
    // A1 was checked on another device after the list was loaded
    server.lessons.checkedAt.set(`${ME}:A1`, Date.now() - 60_000);
    await userEvent.click(screen.getByTestId("al-check-A1"));
    await userEvent.click(await screen.findByTestId("lv-go"));
    expect(await screen.findByTestId("lv-too-soon")).toHaveTextContent("Эту проверку уже проходили сегодня");
    await userEvent.click(screen.getByTestId("lv-close"));
    await waitFor(() => expect(screen.getByTestId("al-check-wait-A1")).toBeInTheDocument());
  });

  it("a child sees the children's lessons of A0 only", async () => {
    const server = fakeServer({ kid: true });
    render(
      <I18nProvider initial="ru">
        <Shell server={server} kid stack={[]} />
      </I18nProvider>,
    );
    await userEvent.click(within(await screen.findByTestId("ls-view")).getByText("Все уроки"));
    expect(await screen.findByTestId("al-level-A0")).toBeInTheDocument();
    expect(screen.queryByTestId("al-level-A1")).toBeNull();
    expect(screen.getByTestId(`al-lesson-${MICRO_LESSON}`)).toBeInTheDocument();
  });

  it("the route «Все уроки» opens the tab in that mode", async () => {
    const server = fakeServer();
    function Routed() {
      return <AllLessonsRoute server={server} />;
    }
    render(
      <I18nProvider initial="uz">
        <Routed />
      </I18nProvider>,
    );
    expect(await screen.findByTestId("all-lessons")).toBeInTheDocument();
    expect(within(screen.getByTestId("ls-view")).getByText("Barcha darslar").closest("button")).toHaveAttribute("aria-pressed", "true");
  });
});

/** The shell opened by the route all_lessons (as «Что нового» does). */
function AllLessonsRoute({ server }: { server: Server }) {
  const [plan, setPlan] = useState<LearningPlan>(PLAN);
  const nav = useNav(routeTarget("all_lessons", { tab: "home", stack: [] }));
  navRef = nav;
  const ctx: AppCtx = {
    bff: server.bff, session: appSession(false), applySession: async () => undefined, syncProfile: () => undefined, patchSession: () => undefined,
    plan, setPlan, reloadPlan: async () => plan, langs: null, reloadLangs: async () => null, config: FALLBACK_CONFIG, nav, unread: 0, setUnread: () => undefined, refreshUnread: () => undefined,
    openLink: () => undefined, endSession: () => undefined, deviceTz: "Asia/Tashkent", online: true,
  };
  return (
    <AppProvider value={ctx}>
      <div className="app">{nav.tab === "lessons" && !nav.top ? <LessonsTab /> : null}</div>
    </AppProvider>
  );
}

describe("«Наборы слов»", () => {
  it("on top of «Словарь»: «Части речи» / «Темы», the level, the cards with the icon and the progress", async () => {
    mount({ tab: "review" });
    const sec = await screen.findByTestId("word-sets");
    expect(sec).toHaveTextContent("Наборы слов");
    expect(await screen.findByTestId("ws-ws-verbs-a0")).toHaveTextContent("Глаголы A0");
    expect(screen.getByTestId("ws-progress-ws-verbs-a0")).toHaveTextContent(/знаю 0 из \d+/);
    expect(screen.getByTestId("ws-ws-adj-a1")).toBeInTheDocument();
    expect(screen.queryByTestId("ws-ws-topic-food-a0")).toBeNull();
    // the level chips
    await userEvent.click(within(screen.getByTestId("ws-levels")).getByText("A1"));
    expect(screen.queryByTestId("ws-ws-verbs-a0")).toBeNull();
    expect(screen.getByTestId("ws-ws-adj-a1")).toBeInTheDocument();
    // «Темы»
    await userEvent.click(within(screen.getByTestId("ws-cat")).getByText("Темы"));
    expect(screen.getByTestId("ws-ws-topic-food-a0")).toBeInTheDocument();
    expect(screen.queryByTestId("ws-ws-adj-a1")).toBeNull();
    await userEvent.click(screen.getByTestId("ws-ws-topic-food-a0"));
    expect(navRef!.top).toEqual({ name: "wordSet", id: "ws-topic-food-a0" });
  });

  it("a set: the words with the status, «Знаю это», «Учить 5» → a learn session of «Повторение»; the words go to the dictionary", async () => {
    const server = mount({ tab: "review", stack: [{ name: "wordSet", id: "ws-verbs-a0" }] });
    const first = (await screen.findAllByTestId(/^ws-word-/))[0]!;
    const wordId = first.getAttribute("data-testid")!.replace("ws-word-", "");
    expect(first).toHaveAttribute("data-status", "new");
    expect(first).toHaveTextContent("новое");
    expect(screen.getByTestId(`ws-speak-${wordId}`)).toBeInTheDocument();
    // «Знаю это»
    await userEvent.click(screen.getByTestId(`ws-known-${wordId}`));
    await waitFor(() => expect(screen.getByTestId(`ws-word-${wordId}`)).toHaveAttribute("data-status", "known"));
    expect(screen.queryByTestId(`ws-known-${wordId}`)).toBeNull();
    expect(screen.getByTestId("ws-counts")).toHaveTextContent("знаю 1 из");
    expect(await screen.findByTestId("toast")).toHaveTextContent("— знаю");
    // «Учить 5»: one request with a key, the review player in the learn mode
    expect(screen.getByTestId("ws-learn-10")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("ws-learn-5"));
    await waitFor(() => expect(navRef!.top?.name).toBe("review"));
    const learn = server.callsTo("POST /v1/memory/word-sets/ws-verbs-a0/learn");
    expect(learn).toHaveLength(1);
    expect(learn[0]!.body).toEqual({ batch: 5 });
    expect(learn[0]!.headers["idempotency-key"]).toBeTruthy();
    expect(await screen.findByTestId("rv-title")).toHaveTextContent("Новые слова");
    // the words are cards of the dictionary now (source word_set)
    const cards = server.memory.own(ME).filter((c) => c.sources.some((s) => s.kind === "word_set"));
    expect(cards.length).toBe(6); // 1 «Знаю это» + 5 learned
  });

  it("everything learned: 409 NOTHING_NEW → an offer to review; a child — the children's sets, no «Учить 10»", async () => {
    const server = fakeServer();
    // every word of the food set is in the dictionary already
    for (let i = 0; i < 5; i++) {
      const r = server.memory.handle("POST", "/v1/memory/word-sets/ws-topic-food-a0/learn", new URLSearchParams(), { batch: 10 }, { "idempotency-key": `k${i}` }, {
        owner: ME, kid: false, lang: "ru", account: { age_band: "18+", guardian_consent: "not_required" }, purposes: [], childVoice: () => null, setChildVoice: () => null, raw: null,
      })!;
      if (r.code) break;
      const sid = (r.body as { session_id: string }).session_id;
      server.memory.sessions.get(sid)!.view.status = "completed";
    }
    mount({ server, tab: "review", stack: [{ name: "wordSet", id: "ws-topic-food-a0" }] });
    expect(await screen.findByTestId("ws-all-in")).toHaveTextContent("Все слова набора уже в словаре");
    await userEvent.click(screen.getByTestId("ws-review"));
    expect(navRef!.top).toEqual({ name: "review" });
    cleanupRender();
    // the 409 itself (the list was loaded before)
    const s2 = fakeServer();
    mount({ server: s2, tab: "review", stack: [{ name: "wordSet", id: "ws-verbs-a0" }] });
    await screen.findByTestId("ws-learn-5");
    s2.memory.hiddenSets.clear();
    for (const w of (await s2.bff.wordSet("ws-verbs-a0")).words) await s2.bff.wordKnown("ws-verbs-a0", w.word_id);
    await userEvent.click(screen.getByTestId("ws-learn-5"));
    expect(await screen.findByTestId("ws-all-in")).toBeInTheDocument();
    cleanupRender();
    // a child
    mount({ kid: true, tab: "review" });
    await userEvent.click(within(await screen.findByTestId("ws-cat")).getByText("Части речи")); // the filter is kept per learner
    expect(await screen.findByTestId("ws-ws-verbs-a0")).toBeInTheDocument();
    expect(screen.queryByTestId("ws-ws-adj-a1")).toBeNull();
    await userEvent.click(screen.getByTestId("ws-ws-verbs-a0"));
    expect(await screen.findByTestId("ws-learn-5")).toBeInTheDocument();
    expect(screen.queryByTestId("ws-learn-10")).toBeNull();
  });

  it("the route «Наборы слов» opens «Словарь» on the section; UZ — «Soʻzlar toʻplamlari»", async () => {
    const server = fakeServer();
    const scrolled = vi.fn();
    Element.prototype.scrollIntoView = scrolled;
    function Routed() {
      const [plan, setPlan] = useState<LearningPlan>(PLAN);
      const nav = useNav(routeTarget("word_sets", { tab: "home", stack: [] }));
      const ctx: AppCtx = {
        bff: server.bff, session: appSession(false), applySession: async () => undefined, syncProfile: () => undefined, patchSession: () => undefined,
        plan, setPlan, reloadPlan: async () => plan, langs: null, reloadLangs: async () => null, config: FALLBACK_CONFIG, nav, unread: 0, setUnread: () => undefined, refreshUnread: () => undefined,
        openLink: () => undefined, endSession: () => undefined, deviceTz: "Asia/Tashkent", online: true,
      };
      return (
        <AppProvider value={ctx}>
          <div className="app">{nav.tab === "review" ? <Dictionary /> : null}</div>
        </AppProvider>
      );
    }
    render(
      <I18nProvider initial="uz">
        <Routed />
      </I18nProvider>,
    );
    expect(await screen.findByTestId("word-sets")).toHaveTextContent("Soʻzlar toʻplamlari");
    expect(scrolled).toHaveBeenCalled();
  });
});

describe("the AllLessons screen alone", () => {
  it("an error of the tree — a retry", async () => {
    const server = fakeServer();
    const orig = server.bff.courseTree;
    let n = 0;
    server.bff.courseTree = () => (n++ === 0 ? Promise.reject(new Error("x")) : orig());
    render(
      <I18nProvider initial="ru">
        <AppProvider
          value={{
            bff: server.bff, session: appSession(false), applySession: async () => undefined, syncProfile: () => undefined, patchSession: () => undefined,
            plan: PLAN, setPlan: () => undefined, reloadPlan: async () => PLAN, langs: null, reloadLangs: async () => null, config: FALLBACK_CONFIG, nav: { tab: "lessons", stack: [], top: null, push: () => undefined, replace: () => undefined, back: () => undefined, goTab: () => undefined, route: () => undefined, reset: () => undefined },
            unread: 0, setUnread: () => undefined, refreshUnread: () => undefined, openLink: () => undefined, endSession: () => undefined, deviceTz: "Asia/Tashkent", online: true,
          }}
        >
          <AllLessons onLevelChanged={() => undefined} />
        </AppProvider>
      </I18nProvider>,
    );
    expect(await screen.findByTestId("al-error")).toHaveTextContent("Не удалось загрузить уроки");
    await userEvent.click(within(screen.getByTestId("al-error")).getByRole("button"));
    expect(await screen.findByTestId("all-lessons")).toBeInTheDocument();
  });
});

/* ================================================================ the fixes of the review (sprint 9, F9-1…F9-10) */

describe("the fixes of the review", () => {
  it("F9-2: an unfinished «Проверить уровень» on the card «Продолжить» — its kind in words and «Продолжить проверку»", async () => {
    const server = fakeServer();
    server.lessons.handle("POST", "/v1/level-checks", new URLSearchParams(), { band: "A1" }, { "idempotency-key": "k-lv" }, { owner: ME, kids: false });
    mount({ server, stack: [] });
    const card = await screen.findByTestId("active-card");
    expect(card).toHaveTextContent("Занятие не закончено · Проверка уровня");
    expect(card).not.toHaveTextContent("ls.kind");
    expect(screen.getByTestId("active-continue")).toHaveTextContent("Продолжить проверку");
  });

  it("F9-5: «Все уроки» from «Что нового» → «Мой план» → a lesson → back — still «Мой план»", async () => {
    mount({ tab: "lessons", stack: [], section: "all_lessons", lessons: { workingBand: "A1" } });
    expect(await screen.findByTestId("all-lessons")).toBeInTheDocument();
    await userEvent.click(within(screen.getByTestId("ls-view")).getByText("Мой план"));
    await userEvent.click(await screen.findByTestId("ls-next-open"));
    await waitFor(() => expect(navRef!.top?.name).toBe("lessonCard"));
    act(() => navRef!.back());
    expect(await screen.findByTestId("ls-next")).toBeInTheDocument();
    expect(screen.queryByTestId("all-lessons")).toBeNull();
  });

  it("F9-6: the simpler lesson of «Слишком сложно» — the minutes by its parts, as in «Все уроки»", async () => {
    const server = fakeServer();
    const id = start(server, "l-a1-03-cafe");
    const parts = server.lessons.handle("GET", "/v1/lessons/parts", new URLSearchParams({ ids: "l-a0-01-letters" }), {}, {}, { owner: ME, kids: false })!.body as { items: LessonPartsInfo[] };
    const minutes = parts.items[0]!.parts.reduce((n, p) => n + p.minutes, 0);
    mount({ server, stack: [{ name: "player", sessionId: id }] });
    await screen.findByTestId("pl-header");
    await userEvent.click(screen.getByTestId("pl-menu"));
    await userEvent.click(await screen.findByTestId("pl-too-hard"));
    await userEvent.click(await screen.findByTestId("th-go"));
    await waitFor(() => expect(screen.getByTestId("th-suggested-meta")).toHaveTextContent(`A0 · ${minutes} мин`));
  });

  it("F9-7 / F9-10: a set — the names of «Послушать» / «Знаю это» with the word; no tick on «знаю 0 из N»; the list in the margins", async () => {
    mount({ tab: "review", stack: [{ name: "wordSet", id: "ws-verbs-a0" }] });
    const first = (await screen.findAllByTestId(/^ws-word-/))[0]!;
    const wordId = first.getAttribute("data-testid")!.replace("ws-word-", "");
    const en = within(first).getByText((_, el) => el?.tagName === "B").textContent!;
    expect(screen.getByTestId(`ws-speak-${wordId}`)).toHaveAccessibleName(`Послушать: ${en}`);
    expect(screen.getByTestId(`ws-known-${wordId}`)).toHaveAccessibleName(`Знаю это: ${en}`);
    const counts = screen.getByTestId("ws-counts");
    const known = within(counts).getByText(/знаю 0 из/);
    expect(known.querySelector("svg")).toBeNull();
    expect(screen.getByTestId("ws-words").parentElement).toHaveClass("pad");
    expect(screen.getByTestId("ws-words")).not.toHaveClass("pad");
    await userEvent.click(screen.getByTestId(`ws-known-${wordId}`));
    await waitFor(() => expect(within(screen.getByTestId("ws-counts")).getByText(/знаю 1 из/).querySelector("svg")).not.toBeNull());
  });

  it("F9-7: the word introduction — «Послушать: go» for each word, no «нажмите на слово»", async () => {
    const server = fakeServer();
    const id = start(server, MICRO_LESSON);
    mount({ server, stack: [{ name: "player", sessionId: id }] });
    await screen.findByTestId("pl-word-intro");
    expect(screen.getByTestId("pl-word-intro")).not.toHaveTextContent("Нажмите на слово");
    expect(screen.getByTestId("pl-speak-kw-2")).toHaveAccessibleName(/^Послушать: \S/);
  });

  it("F9-7: «Мой уровень» — a radio group (role radio, aria-checked, the arrows move the choice)", async () => {
    mount({ stack: [], lessons: { workingBand: "A1" } });
    await userEvent.click(within(await screen.findByTestId("ls-view")).getByText("Все уроки"));
    await userEvent.click(await screen.findByTestId("al-change"));
    const group = screen.getByRole("radiogroup", { name: "Мой уровень" });
    const radios = within(group).getAllByRole("radio");
    expect(radios.map((r) => r.getAttribute("aria-checked"))).toEqual(radios.map((r) => String(r.getAttribute("data-testid") === "al-pick-A1")));
    expect(radios.filter((r) => r.tabIndex === 0)).toHaveLength(1);
    screen.getByTestId("al-pick-A1").focus();
    await userEvent.keyboard("{ArrowDown}");
    expect(screen.getByTestId("al-pick-A2")).toHaveAttribute("aria-checked", "true");
    expect(screen.getByTestId("al-pick-A2")).toHaveFocus();
    expect(screen.getByTestId("al-pick-confirm")).toHaveTextContent("План начнётся с уроков A2");
  });

  it("F9-1 in «Новые слова» of a set: the marks on the options, the verdict pinned above «Дальше»", async () => {
    const server = fakeServer();
    mount({ server, tab: "review", stack: [{ name: "wordSet", id: "ws-verbs-a0" }] });
    await userEvent.click(await screen.findByTestId("ws-learn-5"));
    expect(await screen.findByTestId("rv-title")).toHaveTextContent("Новые слова");
    let checkedChoice = false;
    for (let i = 0; i < 20 && !checkedChoice; i++) {
      const intro = screen.queryByTestId("rv-got");
      if (intro) {
        await userEvent.click(intro);
        await waitFor(() => expect(screen.queryByTestId("rv-got") ?? screen.queryByTestId("rv-opt-0")).not.toBeNull());
        continue;
      }
      await userEvent.click(await screen.findByTestId("rv-opt-0"));
      await userEvent.click(screen.getByTestId("rv-answer"));
      const fb = await screen.findByTestId("rv-feedback");
      expect(fb.closest(".foot")).not.toBeNull();
      const opts = screen.getAllByTestId(/^rv-opt-\d$/);
      if (fb.getAttribute("data-result") === "correct") {
        expect(opts[0]).toHaveAttribute("data-verdict", "right");
        expect(opts.filter((o) => o.hasAttribute("data-verdict"))).toHaveLength(1);
      } else {
        expect(opts[0]).toHaveAttribute("data-verdict", "wrong");
        expect(opts[0]).toHaveTextContent("неверно");
        expect(opts.filter((o) => o.getAttribute("data-verdict") === "right")).toHaveLength(1);
      }
      checkedChoice = true;
    }
    expect(checkedChoice).toBe(true);
  });
});
