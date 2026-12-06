/**
 * Sprint 10 in the Mini App (bff.ts «Спринт 10 · поток F», INTERNAL_API §8): Chinese next to English — the active pair
 * of the plan, «Мои языки» and «язык ▾» of «Уроки» (409 SESSION_ACTIVE), the step «Какой язык учим?» of the onboarding,
 * characters with pinyin (`lang="zh-Hans"`, «Показывать пиньинь» on the device), the steps tone_choice / pinyin_choice /
 * hanzi_choice, «Как пишется» (the files of public/hanzi), the zh voices, HSK labels, the word sets of Chinese — pure
 * logic and the screens on the fake BFF built on the Playwright mocks. English must not change (the sprint 9 suite).
 */
import type { LearningPlan, LessonSession, MyLanguages as MyLanguagesData, ScenarioDetail, SessionResponse } from "@tilhero/contracts/bff";
import { act, cleanup as cleanupRender, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { execFileSync } from "node:child_process";
import { readFileSync, existsSync } from "node:fs";
import { resolve } from "node:path";
import { useCallback, useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MockContent } from "../e2e/fixtures/content";
import { MICRO_LESSON, MockLessons, ZH_LESSON } from "../e2e/fixtures/lessons";
import { MockMemory } from "../e2e/fixtures/memory";
import { createBff } from "../src/api/bff";
import { ApiClient } from "../src/api/client";
import { FALLBACK_CONFIG } from "../src/config/experience";
import { playerMarker } from "../src/domain/lessons";
import { practiceKind } from "../src/domain/micro";
import { obSteps } from "../src/domain/onboarding";
import {
  availablePairs,
  defaultFeatures,
  getShowPinyin,
  hanChars,
  hanRuns,
  hasHan,
  joinWords,
  langOfText,
  levelLabel,
  PINYIN_PREF_KEY,
  pinyinShown,
  resetShowPinyinCache,
  setShowPinyin,
  subscribeShowPinyin,
  targetOf,
  targetOfPair,
  textLangOf,
  voiceOf,
} from "../src/domain/zh";
import { byTarget, I18nProvider, translate } from "../src/i18n";
import { LessonsTab } from "../src/screens/lessons/LessonsTab";
import { LessonPlayer } from "../src/screens/lessons/Player";
import { LessonSummaryScreen } from "../src/screens/lessons/Summary";
import { Dictionary } from "../src/screens/memory/Dictionary";
import { ReviewPlayer } from "../src/screens/memory/ReviewPlayer";
import { WordSetScreen } from "../src/screens/memory/WordSets";
import { ScenarioScreen } from "../src/screens/practice/ScenarioScreen";
import { MyLanguages } from "../src/screens/profile/MyLanguages";
import { AppProvider, type AppCtx } from "../src/state/app";
import { routeTarget, useNav, type Nav, type Pushed, type Tab, type TabSection } from "../src/state/nav";
import { deviceLangOf, pickVoice } from "../src/tg/speech";
import { PopupHost, ToastHost } from "../src/ui/overlays";
import { hanziManifest, hanziUrl, resetHanziManifest, strokesAvailable } from "../src/ui/strokes";
import { PinyinSwitch, Tl, zhInline } from "../src/ui/zh";
import { courseBands } from "../src/state/study";

// the speech: what is played and with which voice (nothing is played in jsdom)
const speech = vi.hoisted(() => ({ played: [] as Array<{ text: string; variant: string }> }));
vi.mock("../src/tg/tts", async (orig) => {
  const real = await orig<typeof import("../src/tg/tts")>();
  return {
    ...real,
    playSpeech: (text: string, variant: string) => {
      speech.played.push({ text, variant });
      return Promise.resolve();
    },
    stopSpeech: () => undefined,
  };
});

const ME = "6f1c2b3a-1111-4a2b-9c3d-000000000001";
const L = (ru: string) => ({ ru, uz: `${ru} uz` });
const HANZI_DIR = resolve(__dirname, "../public/hanzi");

/* ================================================================ pure logic */

describe("the studied language of a pair (domain/zh)", () => {
  it("the target of a pair and of a content field; English by default (the English path does not change)", () => {
    expect(targetOfPair("ru-zh")).toBe("zh");
    expect(targetOfPair("ru-en")).toBe("en");
    expect(targetOfPair(null)).toBe("en");
    expect(targetOfPair("ru-kk")).toBe("en");
    expect(targetOf("zh")).toBe("zh");
    expect(targetOf("en")).toBe("en");
    expect(targetOf(undefined)).toBe("en");
    expect(textLangOf("zh")).toBe("zh-Hans");
    expect(textLangOf("en")).toBe("en");
    expect(voiceOf("zh")).toBe("zh-CN");
    expect(voiceOf("en")).toBe("en-GB");
  });
  it("words of a phrase: glued in Chinese (К2), with spaces in English", () => {
    expect(joinWords("zh", ["你", "叫", "什么", "名字"])).toBe("你叫什么名字");
    expect(joinWords("en", ["Two", "coffees,", "please."])).toBe("Two coffees, please.");
  });
  it("what a pair has: everything for English, none of the English-only sections for Chinese", () => {
    expect(defaultFeatures("en")).toEqual({ duels: true, pair_lessons: true, media: true, reading: true, pronunciation: true });
    expect(defaultFeatures("zh")).toEqual({ duels: false, pair_lessons: false, media: false, reading: false, pronunciation: false });
  });
  it("the label of a level: «HSK 1» by the labels of the course, the band without them", () => {
    const labels = { A0: L("Пиньинь и тоны"), A1: L("HSK 1") };
    const l = (x: { ru: string }) => x.ru;
    expect(levelLabel("A1", labels, l)).toBe("HSK 1");
    expect(levelLabel("A0", labels, l)).toBe("Пиньинь и тоны");
    expect(levelLabel("B2", labels, l)).toBe("B2");
    expect(levelLabel("A1", null, l)).toBe("A1");
  });
  it("characters in a text: the language of a summary line, the characters of a word without repeats", () => {
    expect(hasHan("你好")).toBe(true);
    expect(hasHan("nǐ hǎo")).toBe(false);
    expect(langOfText("谢谢你！")).toBe("zh-Hans");
    expect(langOfText("Thank you!")).toBe("en");
    expect(langOfText(null)).toBe("en");
    expect(hanChars("谢谢你！")).toEqual(["谢", "你"]);
    expect(hanChars("abc")).toEqual([]);
  });
  it("the pinyin is shown by the switch or in the easy mode; null pinyin (the answer of the item) — never", () => {
    expect(pinyinShown("nǐ hǎo", true)).toBe(true);
    expect(pinyinShown("nǐ hǎo", false)).toBe(false);
    expect(pinyinShown("nǐ hǎo", false, true)).toBe(true);
    expect(pinyinShown(null, true, true)).toBe(false);
    expect(pinyinShown("  ", true)).toBe(false);
  });
  it("tone_choice is «Послушай и выбери», pinyin_choice and hanzi_choice — a choice", () => {
    expect(practiceKind({ item_type: "tone_choice", options: [] })).toBe("listen");
    expect(practiceKind({ item_type: "pinyin_choice", options: [] })).toBe("choice");
    expect(practiceKind({ item_type: "hanzi_choice", options: [] })).toBe("choice");
  });
  it("the pairs the learner can study: published, with a course", () => {
    const m = new MockContent().languages({ zh: true });
    expect(availablePairs(m).map((p) => p.pair_id)).toEqual(["ru-en", "ru-zh"]);
    expect(availablePairs(new MockContent().languages({ zh: true, kid: true })).map((p) => p.pair_id)).toEqual(["ru-en"]);
    expect(availablePairs(null)).toEqual([]);
  });
});

describe("«Показывать пиньинь» on the device", () => {
  beforeEach(() => {
    window.localStorage.clear();
    resetShowPinyinCache();
  });
  it("on by default; the choice is kept in localStorage and read back after a restart", () => {
    expect(getShowPinyin()).toBe(true);
    const seen: boolean[] = [];
    const off = subscribeShowPinyin(() => seen.push(getShowPinyin()));
    setShowPinyin(false);
    expect(window.localStorage.getItem(PINYIN_PREF_KEY)).toBe("0");
    expect(seen).toEqual([false]);
    off();
    resetShowPinyinCache(); // a new launch
    expect(getShowPinyin()).toBe(false);
    setShowPinyin(true);
    resetShowPinyinCache();
    expect(getShowPinyin()).toBe(true);
  });
});

describe("the step «Какой язык учим?» of the onboarding", () => {
  it("only when more than one language is available; before the goal; never for a child", () => {
    const first = { firstRun: true, consentOk: false };
    expect(obSteps(first, { who: "self", age: "18+", multiPair: true })).toEqual(["lang", "who", "consent", "pair", "goal", "level", "when", "minutes"]);
    expect(obSteps(first, { who: "self", age: "18+", multiPair: false })).not.toContain("pair");
    expect(obSteps(first, { who: "child", age: "6-9", multiPair: true })).not.toContain("pair");
    expect(obSteps({ firstRun: false, consentOk: true }, { who: null, age: null, multiPair: true })).toEqual(["pair", "goal", "level", "when", "minutes"]);
  });
});

describe("texts that say «английский» follow the pair", () => {
  it("byTarget: the .zh variant for Chinese when it exists, the key itself otherwise", () => {
    expect(byTarget("ob.goal.title", "zh")).toBe("ob.goal.title.zh");
    expect(byTarget("ob.goal.title", "en")).toBe("ob.goal.title");
    expect(byTarget("c.retry", "zh")).toBe("c.retry");
    expect(translate("ru", byTarget("profile.pair", "zh"))).toMatch(/китайск/i);
    expect(translate("ru", byTarget("profile.pair", "en"))).toMatch(/английск/i);
  });
  it("the names in Uzbek (Latin, ʻ)", () => {
    expect(translate("uz", "zh.langs.sheet")).toBe("Qaysi tilni oʻrganamiz?");
    expect(translate("uz", "zh.strokes.btn")).toBe("Qanday yoziladi");
    expect(translate("uz", "lang.zh")).toBe("Xitoy tili");
  });
  it("the route «languages» of «Что нового» (s10-zh) opens «Мои языки»", () => {
    expect(routeTarget("languages", { tab: "home", stack: [{ name: "news" } as Pushed] })).toEqual({ tab: "home", stack: [{ name: "news" }, { name: "languages" }] });
  });
});

describe("the device voice of Chinese", () => {
  const v = (lang: string, localService = true) => ({ lang, localService, name: lang, voiceURI: lang, default: false });
  it("zh-CN first, then any zh / cmn; English is chosen as before", () => {
    expect(pickVoice([v("en-GB"), v("zh-TW"), v("zh-CN")], "zh-CN")?.lang).toBe("zh-CN");
    expect(pickVoice([v("en-GB"), v("cmn-Hans-CN")], "zh-CN-m")?.lang).toBe("cmn-Hans-CN");
    expect(pickVoice([v("en-GB"), v("ru-RU")], "zh-CN")).toBeNull();
    expect(pickVoice([v("zh-CN"), v("en-GB")], "en-GB")?.lang).toBe("en-GB");
    expect(deviceLangOf("zh-CN-m")).toBe("zh-CN");
    expect(deviceLangOf("en-US")).toBe("en-US");
  });
});

describe("«Как пишется»: the files of public/hanzi", () => {
  afterEach(() => resetHanziManifest());
  it("the characters of the lessons have their files; the list, the licence of the data", () => {
    const list = JSON.parse(readFileSync(resolve(HANZI_DIR, "index.json"), "utf8")) as string[];
    for (const ch of ["你", "好", "谢", "再", "见", "我", "叫"]) {
      expect(list, ch).toContain(ch);
      expect(existsSync(resolve(HANZI_DIR, `${ch}.json`)), ch).toBe(true);
    }
    const one = JSON.parse(readFileSync(resolve(HANZI_DIR, "你.json"), "utf8")) as { strokes: string[]; medians: unknown[] };
    expect(one.strokes.length).toBe(one.medians.length);
    expect(readFileSync(resolve(HANZI_DIR, "ARPHICPL.TXT"), "utf8")).toMatch(/ARPHIC PUBLIC LICENSE/i);
    expect(hanziUrl("你")).toBe(`/hanzi/${encodeURIComponent("你")}.json`);
  });
  it("public/hanzi is up to date with the Chinese seed (npm run hanzi-data --check)", () => {
    const out = execFileSync(process.execPath, [resolve(__dirname, "../scripts/hanzi-data.mjs"), "--check"], { encoding: "utf8" });
    expect(out).toMatch(/up to date: \d+ characters/);
  });
  it("the button only when every character has a file; the list is fetched once; a failure — no button, asked again", async () => {
    const fetchImpl = vi.fn(async () => new Response(JSON.stringify(["你", "好"]), { status: 200 }));
    const have = await hanziManifest(fetchImpl as unknown as typeof fetch);
    await hanziManifest(fetchImpl as unknown as typeof fetch);
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    expect(strokesAvailable(["你", "好"], have)).toBe(true);
    expect(strokesAvailable(["你", "们"], have)).toBe(false);
    expect(strokesAvailable([], have)).toBe(false);
    resetHanziManifest();
    const down = vi.fn(async () => {
      throw new TypeError("offline");
    });
    expect((await hanziManifest(down as unknown as typeof fetch)).size).toBe(0);
    await hanziManifest(down as unknown as typeof fetch);
    expect(down).toHaveBeenCalledTimes(2);
  });
});

/* ================================================================ Tl: characters and pinyin */

describe("a text in the studied language", () => {
  beforeEach(() => {
    window.localStorage.clear();
    resetShowPinyinCache();
  });
  afterEach(() => cleanupRender());
  const mountTl = (el: JSX.Element) =>
    render(
      <I18nProvider initial="ru">
        {el}
        <PinyinSwitch compact />
      </I18nProvider>,
    );
  it("English — <span lang=en> as before, no pinyin line", () => {
    mountTl(<Tl text="hello" target="en" pinyin="nǐ hǎo" testId="t" />);
    expect(screen.getByTestId("t")).toHaveAttribute("lang", "en");
    expect(screen.getByTestId("t")).toHaveTextContent("hello");
    expect(screen.queryByTestId("t-py")).toBeNull();
  });
  it("Chinese — characters zh-Hans with the pinyin above; the switch hides it; the easy mode shows it; null — never", async () => {
    const { rerender } = mountTl(<Tl text="你好" target="zh" pinyin="nǐ hǎo" testId="t" />);
    const t = screen.getByTestId("t");
    expect(t.querySelector(".hz")).toHaveAttribute("lang", "zh-Hans");
    expect(t.querySelector(".hz")).toHaveTextContent("你好");
    expect(screen.getByTestId("t-py")).toHaveAttribute("lang", "zh-Latn-pinyin");
    expect(screen.getByTestId("t-py")).toHaveTextContent("nǐ hǎo");
    // the pinyin line goes first (above the characters)
    expect(t.firstElementChild).toBe(screen.getByTestId("t-py"));
    await userEvent.click(screen.getByTestId("pinyin-switch"));
    expect(screen.getByTestId("pinyin-switch")).toHaveAttribute("aria-checked", "false");
    expect(screen.queryByTestId("t-py")).toBeNull();
    expect(window.localStorage.getItem(PINYIN_PREF_KEY)).toBe("0");
    rerender(
      <I18nProvider initial="ru">
        <Tl text="你好" target="zh" pinyin="nǐ hǎo" easy testId="t" />
      </I18nProvider>,
    );
    expect(screen.getByTestId("t-py")).toBeInTheDocument();
    rerender(
      <I18nProvider initial="ru">
        <Tl text="你好" target="zh" pinyin={null} easy testId="t" />
      </I18nProvider>,
    );
    expect(screen.queryByTestId("t-py")).toBeNull();
  });
});

/* ================================================================ screens on the fake BFF */

const PLAN: LearningPlan = {
  learner_id: ME, goal: "travel", level_self: "beginner", topics: [], ui_lang: "ru", explain_lang: "ru", course_pair: "ru-en",
  schedule: { preset: "daily", days: [1, 2, 3, 4, 5, 6, 7], preferred_time: "19:00", duration_min: 20, reminders_enabled: true, timezone: "Asia/Tashkent" },
  onboarding_completed_at: "2026-11-10T08:00:00Z", updated_at: "2026-11-10T08:00:00Z", version: 1,
};

/** The fake BFF: lessons and memory of the mocks with the active pair of the plan; GET /v1/languages, PUT …/active. */
function fakeServer(o: { kid?: boolean; pair?: string; zh?: boolean } = {}) {
  const lessons = new MockLessons({}, { self: ME });
  const memory = new MockMemory({}, lessons, { self: ME });
  const content = new MockContent();
  const state = { plan: { ...PLAN, course_pair: o.pair ?? "ru-en" } as LearningPlan, zh: o.zh ?? true };
  const calls: Array<{ key: string; body: any; search: string }> = []; // eslint-disable-line @typescript-eslint/no-explicit-any
  const fetchImpl = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://x");
    const method = init?.method ?? "GET";
    const key = `${method} ${url.pathname}`;
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    const headers: Record<string, string> = {};
    for (const [k, v] of Object.entries((init?.headers ?? {}) as Record<string, string>)) headers[k.toLowerCase()] = v;
    calls.push({ key, body, search: url.search });
    const json = (b: unknown, status = 200) => new Response(b === undefined || status === 204 ? null : JSON.stringify(b), { status, headers: { "Content-Type": "application/json" } });
    const err = (status: number, code: string, details: Record<string, unknown> = {}) => json({ code, message: code, trace_id: "t", details }, status);
    const pair = state.plan.course_pair;
    if (key === "GET /v1/languages") return json(content.languages({ zh: state.zh, kid: !!o.kid, active: pair }));
    if (key === "PUT /v1/languages/active") {
      const to = String(body?.pair_id ?? "");
      const open = state.zh && !o.kid ? ["ru-en", "ru-zh"] : ["ru-en"];
      if (!open.includes(to)) return err(409, "PAIR_NOT_AVAILABLE", { pair_id: to });
      if (to !== pair) {
        const run = lessons.openRun(ME);
        if (run && (run.lang ?? "en") !== to.split("-")[1]) return err(409, "SESSION_ACTIVE", { session_id: run.session_id, source: "lesson", kind: run.kind, title: run.title, pair_id: pair });
        state.plan = { ...state.plan, course_pair: to, version: state.plan.version + 1 };
      }
      return json({ active_pair_id: to, plan: state.plan });
    }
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
        pair,
      }) ?? lessons.handle(method, url.pathname, url.searchParams, body ?? {}, headers, { owner: ME, kids: !!o.kid, pair });
    if (res) return res.code ? err(res.status, res.code, res.details ?? {}) : json(res.body, res.status);
    return err(404, "NOT_FOUND");
  }) as typeof fetch;
  const client = new ApiClient({ baseUrl: "", fetchImpl, storage: null, timezone: () => "Asia/Tashkent" });
  return { lessons, memory, content, state, calls, bff: createBff(client), callsTo: (k: string | RegExp) => calls.filter((c) => (typeof k === "string" ? c.key === k : k.test(c.key))) };
}
type Server = ReturnType<typeof fakeServer>;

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
function Shell({ server, kid, tab, stack, section, langs: initialLangs }: { server: Server; kid?: boolean; tab?: Tab; stack?: Pushed[]; section?: TabSection; langs?: MyLanguagesData | null }) {
  const [plan, setPlan] = useState<LearningPlan>(server.state.plan);
  const [langs, setLangs] = useState<MyLanguagesData | null>(initialLangs === undefined ? null : initialLangs);
  const nav = useNav({ tab: tab ?? "lessons", stack: stack ?? [], section });
  navRef = nav;
  const reloadLangs = useCallback(async () => {
    try {
      const m = await server.bff.languages(true);
      setLangs(m);
      return m;
    } catch {
      return null;
    }
  }, [server]);
  const ctx: AppCtx = {
    bff: server.bff, session: appSession(!!kid), applySession: async () => undefined, syncProfile: () => undefined, patchSession: () => undefined,
    plan, setPlan: (p: LearningPlan) => { server.state.plan = p; setPlan(p); }, reloadPlan: async () => plan, langs, reloadLangs, config: FALLBACK_CONFIG, nav, unread: 0, setUnread: () => undefined, refreshUnread: () => undefined,
    openLink: () => undefined, endSession: () => undefined, deviceTz: "Asia/Tashkent", online: true,
  };
  const p = nav.top;
  let body = null;
  if (!p) body = nav.tab === "review" ? <Dictionary /> : nav.tab === "profile" ? <p data-testid="at-profile">profile</p> : <LessonsTab />;
  else if (p.name === "player") body = <LessonPlayer key={p.sessionId} sessionId={p.sessionId} />;
  else if (p.name === "lessonSummary") body = <LessonSummaryScreen key={p.sessionId} sessionId={p.sessionId} initial={p.summary} fresh={!!p.fresh} />;
  else if (p.name === "wordSet") body = <WordSetScreen key={p.id} id={p.id} />;
  else if (p.name === "review") body = <ReviewPlayer key={p.sessionId ?? "daily"} autostart={p.autostart} sessionId={p.sessionId} />;
  else if (p.name === "languages") body = <MyLanguages />;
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
function mount(o: { server: Server; kid?: boolean; tab?: Tab; stack?: Pushed[]; section?: TabSection; lang?: "ru" | "uz"; langs?: MyLanguagesData | null }) {
  render(
    <I18nProvider initial={o.lang ?? "ru"}>
      <Shell server={o.server} kid={o.kid} tab={o.tab} stack={o.stack} section={o.section} langs={o.langs} />
    </I18nProvider>,
  );
  return o.server;
}
function start(server: Server, lessonId: string): string {
  const s = server.lessons.handle("POST", `/v1/lessons/${lessonId}/sessions`, new URLSearchParams(), {}, { "idempotency-key": crypto.randomUUID() }, { owner: ME, kids: false, pair: server.state.plan.course_pair });
  return (s!.body as LessonSession).session_id;
}
/** The stroke list of the app (public/hanzi/index.json) — served to hanziManifest() by the global fetch. */
function serveHanzi() {
  const real = globalThis.fetch;
  vi.stubGlobal("fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    const u = String(input);
    const m = /\/hanzi\/(.+)$/.exec(u);
    if (m) {
      const file = resolve(HANZI_DIR, decodeURIComponent(m[1]!));
      return existsSync(file) ? new Response(readFileSync(file, "utf8"), { status: 200 }) : new Response("", { status: 404 });
    }
    return real(input, init);
  });
}

beforeEach(() => {
  navRef = null;
  speech.played.length = 0;
  playerMarker.clear();
  window.sessionStorage.clear();
  window.localStorage.clear();
  resetShowPinyinCache();
  resetHanziManifest();
});
afterEach(() => {
  playerMarker.clear();
  vi.unstubAllGlobals();
  cleanupRender();
});

describe("a short lesson of Chinese", () => {
  it("words with pinyin and «Как пишется» → tones by ear → pinyin → characters → pairs → the tip → assembly without spaces → the dialogue → the summary", async () => {
    serveHanzi();
    const server = fakeServer({ pair: "ru-zh" });
    const id = start(server, ZH_LESSON);
    mount({ server, stack: [{ name: "lessonCard", id: ZH_LESSON }, { name: "player", sessionId: id }] });
    // 1. the introduction: characters (zh-Hans) with the pinyin above, the zh voice, «Как пишется», the pinyin chip
    expect(await screen.findByTestId("pl-word-intro")).toBeInTheDocument();
    const w1 = screen.getByTestId("pl-word-text-zh-kw-1");
    expect(w1.querySelector(".hz")).toHaveAttribute("lang", "zh-Hans");
    expect(w1.querySelector(".hz")).toHaveTextContent("你好");
    expect(screen.getByTestId("pl-word-text-zh-kw-1-py")).toHaveTextContent("nǐ hǎo");
    expect(screen.getByTestId("pl-word-zh-kw-1")).toHaveTextContent("здравствуй, привет");
    expect(await screen.findByTestId("pl-strokes-zh-kw-1")).toHaveTextContent("Как пишется");
    expect(screen.getByTestId("pl-strokes-zh-kw-3")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("pl-speak-zh-kw-2"));
    expect(speech.played.at(-1)).toEqual({ text: "谢谢", variant: "zh-CN" });
    // the pinyin chip: off — the pinyin goes (and stays off on this device)
    await userEvent.click(screen.getByTestId("pinyin-switch"));
    expect(screen.queryByTestId("pl-word-text-zh-kw-1-py")).toBeNull();
    expect(window.localStorage.getItem(PINYIN_PREF_KEY)).toBe("0");
    await userEvent.click(screen.getByTestId("pinyin-switch"));
    expect(screen.getByTestId("pl-word-text-zh-kw-1-py")).toBeInTheDocument();
    speech.played.length = 0;
    await userEvent.click(screen.getByTestId("pl-next"));
    // 2. tone_choice: the syllable plays by itself with the zh voice; the options are pinyin with tone marks
    expect(await screen.findByTestId("pl-item-tone_choice")).toBeInTheDocument();
    await waitFor(() => expect(speech.played).toEqual([{ text: "妈", variant: "zh-CN" }]));
    const opts = screen.getAllByTestId(/^pl-opt-\d$/);
    expect(opts.map((b) => b.textContent)).toEqual(["mā", "má", "mǎ", "mà"]);
    expect(opts[0]!.closest('[lang="zh-Latn-pinyin"]')).not.toBeNull();
    // the characters without their pinyin (it is the answer)
    expect(screen.getByTestId("pl-prompt-text").querySelector(".hz")).toHaveTextContent("妈");
    expect(screen.queryByTestId("pl-prompt-text-py")).toBeNull();
    await userEvent.click(opts[0]!);
    await userEvent.click(screen.getByTestId("pl-answer"));
    expect(await screen.findByTestId("pl-feedback")).toHaveTextContent("Верно");
    await userEvent.click(screen.getByTestId("pl-next"));
    // 3. pinyin_choice: the characters without their pinyin (it is the answer), the options — pinyin
    expect(await screen.findByTestId("pl-item-pinyin_choice")).toBeInTheDocument();
    const p3 = screen.getByTestId("pl-prompt-text");
    expect(p3.querySelector(".hz")).toHaveAttribute("lang", "zh-Hans");
    expect(p3).toHaveTextContent("谢谢");
    expect(screen.queryByTestId("pl-prompt-text-py")).toBeNull();
    await userEvent.click(screen.getByText("xièxie"));
    await userEvent.click(screen.getByTestId("pl-answer"));
    expect(await screen.findByTestId("pl-feedback")).toHaveTextContent("Верно");
    await userEvent.click(screen.getByTestId("pl-next"));
    // 4. hanzi_choice: the pinyin is the prompt, the options — characters (zh-Hans)
    expect(await screen.findByTestId("pl-item-hanzi_choice")).toBeInTheDocument();
    expect(screen.getByTestId("pl-prompt")).toHaveTextContent("zàijiàn");
    const hz = screen.getAllByTestId(/^pl-opt-\d$/);
    expect(hz.map((b) => b.querySelector('[lang="zh-Hans"]')?.textContent)).toEqual(["你好", "再见", "谢谢"]);
    await userEvent.click(hz[0]!);
    await userEvent.click(screen.getByTestId("pl-answer"));
    expect(await screen.findByTestId("pl-feedback")).toHaveTextContent("Пока неверно");
    expect(screen.getByTestId("pl-right-answer").querySelector('[lang="zh-Hans"]')).toHaveTextContent("再见");
    await userEvent.click(screen.getByTestId("pl-next"));
    // 5. meaning_choice: the word with its pinyin; the translations in Russian
    expect(await screen.findByTestId("pl-item-meaning_choice")).toBeInTheDocument();
    expect(screen.getByTestId("pl-prompt-text-py")).toHaveTextContent("nǐ hǎo");
    await userEvent.click(screen.getByText("привет"));
    await userEvent.click(screen.getByTestId("pl-answer"));
    expect(await screen.findByTestId("pl-feedback")).toHaveTextContent("Верно");
    speech.played.length = 0;
    await userEvent.click(screen.getByTestId("pl-next"));
    // 6. listen_choice: the word plays with the zh voice; the options — characters with their pinyin
    expect(await screen.findByTestId("pl-item-listen_choice")).toBeInTheDocument();
    await waitFor(() => expect(speech.played).toEqual([{ text: "谢谢", variant: "zh-CN" }]));
    expect(screen.getByTestId("pl-opt-1")).toHaveTextContent("xièxie");
    expect(screen.getByTestId("pl-opt-1").querySelector('[lang="zh-Hans"]')).toHaveTextContent("谢谢");
    await userEvent.click(screen.getByTestId("pl-opt-1"));
    await userEvent.click(screen.getByTestId("pl-answer"));
    expect(await screen.findByTestId("pl-feedback")).toHaveTextContent("Верно");
    await userEvent.click(screen.getByTestId("pl-next"));
    // 7. «Соедините пары»: the characters with pinyin on the left
    expect(await screen.findByTestId("pl-pairs")).toBeInTheDocument();
    expect(screen.getByTestId("pl-pair-l-0").querySelector('[lang="zh-Hans"]')).toHaveTextContent("你好");
    expect(screen.getByTestId("pl-pair-l-0")).toHaveTextContent("nǐ hǎo");
    for (const [l, r] of [[0, 1], [1, 2], [2, 0]] as const) {
      await userEvent.click(screen.getByTestId(`pl-pair-l-${l}`));
      await userEvent.click(screen.getByTestId(`pl-pair-r-${r}`));
    }
    await userEvent.click(screen.getByTestId("pl-answer"));
    expect(await screen.findByTestId("pl-feedback")).toHaveTextContent("Верно");
    await userEvent.click(screen.getByTestId("pl-next"));
    expect(await screen.findByTestId("pl-part-title")).toHaveTextContent("Часть 1 из 3 готова");
    await userEvent.click(screen.getByTestId("pl-next"));
    // 8. the tip: the example in characters with pinyin
    expect(await screen.findByTestId("pl-tip")).toBeInTheDocument();
    const ex = screen.getByTestId("pl-ex-0");
    expect(ex.querySelector('[lang="zh-Hans"]')).toHaveTextContent("我叫王方。");
    expect(ex).toHaveTextContent("wǒ jiào Wáng Fāng.");
    await userEvent.click(screen.getByTestId("pl-next"));
    // 9. assembly: tiles of characters (with their pinyin); the phrase is glued without spaces
    expect(await screen.findByTestId("pl-item-assemble")).toBeInTheDocument();
    expect(screen.getByTestId("pl-tile-1")).toHaveTextContent("nǐ");
    for (const i of [1, 3, 0, 2]) await userEvent.click(screen.getByTestId(`pl-tile-${i}`));
    await userEvent.click(screen.getByTestId("pl-answer"));
    expect(server.callsTo(/\/steps\/s\d+$/).at(-1)!.body).toEqual({ answer: ["你", "叫", "什么", "名字"] });
    expect(await screen.findByTestId("pl-feedback")).toHaveTextContent("Верно");
    await userEvent.click(screen.getByTestId("pl-next"));
    // 10. the gap by a choice: the sentence in characters
    expect(await screen.findByTestId("pl-item-gap_fill")).toBeInTheDocument();
    expect(screen.getByTestId("pl-prompt").querySelector('[lang="zh-Hans"]')).not.toBeNull();
    await userEvent.click(screen.getByTestId("pl-opt-0"));
    await userEvent.click(screen.getByTestId("pl-answer"));
    expect(await screen.findByTestId("pl-feedback")).toHaveTextContent("Верно");
    await userEvent.click(screen.getByTestId("pl-next"));
    expect(await screen.findByTestId("pl-part-title")).toHaveTextContent("Часть 2 из 3 готова");
    await userEvent.click(screen.getByTestId("pl-next"));
    // 11. the dialogue: the line of 王方 in characters with pinyin, the replies — characters
    expect(await screen.findByTestId("pl-roleplay")).toBeInTheDocument();
    const line = screen.getAllByTestId("rp-ch")[0]!;
    // the name of the character — zh-Hans too (F10-4), the line — in .en
    expect(line.querySelector('.nm')).toHaveAttribute("lang", "zh-Hans");
    expect(line.querySelector('.en [lang="zh-Hans"]')).toHaveTextContent("你好！你叫什么名字？");
    expect(line).toHaveTextContent("nǐ hǎo! nǐ jiào shénme míngzi?");
    expect(screen.getByTestId("rp-choice-c-name").querySelector('[lang="zh-Hans"]')).toHaveTextContent("你好！我叫阿齐兹。");
    await userEvent.click(screen.getByTestId("rp-choice-c-name"));
    expect(await screen.findByTestId("pl-outcome")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("pl-next"));
    // 12. the check without hints → the summary
    expect(await screen.findByTestId("pl-graded")).toBeInTheDocument();
    // the right option is not the first one (M11-1): the player shows the options as they come
    expect(screen.getAllByTestId(/^pl-opt-\d$/).map((b) => b.textContent)).toEqual(["привет", "спасибо", "пока"]);
    await userEvent.click(screen.getByTestId("pl-opt-1"));
    await userEvent.click(screen.getByTestId("pl-answer"));
    await userEvent.click(await screen.findByTestId("pl-finish"));
    await waitFor(() => expect(navRef!.top?.name).toBe("lessonSummary"));
    expect(await screen.findByTestId("rate-lesson")).toBeInTheDocument();
  }, 60_000);

  it("«Как пишется» opens the stroke order of each character of the word", async () => {
    serveHanzi();
    const server = fakeServer({ pair: "ru-zh" });
    const id = start(server, ZH_LESSON);
    mount({ server, stack: [{ name: "player", sessionId: id }] });
    await userEvent.click(await screen.findByTestId("pl-strokes-zh-kw-3"));
    const sheet = await screen.findByTestId("strokes-sheet", {}, { timeout: 5000 });
    expect(sheet).toHaveTextContent("Как пишется 再见");
    expect(within(sheet).getByTestId("strokes-cell-0")).toBeInTheDocument();
    expect(within(sheet).getByTestId("strokes-cell-1")).toBeInTheDocument();
    await userEvent.click(within(sheet).getByTestId("strokes-close"));
    await waitFor(() => expect(screen.queryByTestId("strokes-sheet")).toBeNull());
  });

  it("no file for a character — no «Как пишется»", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(["你", "好"]), { status: 200 }));
    const server = fakeServer({ pair: "ru-zh" });
    const id = start(server, ZH_LESSON);
    mount({ server, stack: [{ name: "player", sessionId: id }] });
    expect(await screen.findByTestId("pl-strokes-zh-kw-1")).toBeInTheDocument();
    expect(screen.queryByTestId("pl-strokes-zh-kw-2")).toBeNull();
    expect(screen.queryByTestId("pl-strokes-zh-kw-3")).toBeNull();
  });
});

describe("the active pair: «Уроки», «Мои языки»", () => {
  it("«Уроки» of Chinese: «язык ▾» in the head, the lesson of the plan, the domain calls carry nothing of the pair (BFF adds it)", async () => {
    const server = fakeServer({ pair: "ru-zh" });
    const langs = server.content.languages({ zh: true, active: "ru-zh" });
    mount({ server, langs });
    expect(await screen.findByTestId("lang-head")).toHaveTextContent("Китайский");
    await waitFor(() => expect(screen.getByText("Тоны и первые слова")).toBeInTheDocument());
  });

  it("English only — no «язык ▾»: «Уроки» as before", async () => {
    const server = fakeServer({ zh: false });
    mount({ server, langs: server.content.languages({ zh: false }) });
    await waitFor(() => expect(server.callsTo("GET /v1/plan/trajectory").length).toBeGreaterThan(0));
    expect(screen.queryByTestId("lang-head")).toBeNull();
  });

  it("«Все уроки» of Chinese: the levels by the labels of the course (HSK), not A1", async () => {
    const server = fakeServer({ pair: "ru-zh" });
    mount({ server, section: "all_lessons", langs: server.content.languages({ zh: true, active: "ru-zh" }) });
    await waitFor(() => expect(server.callsTo("GET /v1/plan/course").length).toBeGreaterThan(0));
    expect(await screen.findAllByText(/HSK 1/)).not.toHaveLength(0);
    expect(screen.getAllByText(/Пиньинь и тоны/).length).toBeGreaterThan(0);
  });

  it("«язык ▾» → «Какой язык учим?» → «Учить» Chinese: PUT /v1/languages/active, the plan of the pair, the toast", async () => {
    const server = fakeServer();
    mount({ server, langs: server.content.languages({ zh: true }) });
    await userEvent.click(await screen.findByTestId("lang-head"));
    const sheet = await screen.findByTestId("lang-sheet");
    expect(within(sheet).getByTestId("pair-ru-en")).toHaveAttribute("data-active", "1");
    expect(within(sheet).getByTestId("pair-ru-zh-only")).toBeInTheDocument();
    await userEvent.click(within(sheet).getByTestId("pair-ru-zh-learn"));
    await waitFor(() => expect(server.callsTo("PUT /v1/languages/active")).toHaveLength(1));
    expect(server.callsTo("PUT /v1/languages/active")[0]!.body).toEqual({ pair_id: "ru-zh" });
    expect(await screen.findByText("Теперь учим: Китайский")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByTestId("lang-sheet")).toBeNull());
    expect(screen.getByTestId("lang-head")).toHaveTextContent("Китайский");
    // the trajectory of the new pair is asked again
    await waitFor(() => expect(screen.getByText("Тоны и первые слова")).toBeInTheDocument());
  });

  it("«Мои языки»: the pairs, «Показывать пиньинь» for Chinese; an unfinished English lesson — «Есть начатое занятие» → cancel and switch", async () => {
    const server = fakeServer();
    const id = start(server, MICRO_LESSON);
    mount({ server, stack: [{ name: "languages" }], tab: "profile" });
    expect(await screen.findByTestId("pair-ru-en")).toHaveAttribute("data-active", "1");
    expect(screen.getByTestId("pair-ru-zh")).toHaveAttribute("data-active", "0");
    expect(screen.getByTestId("pair-ru-uz")).toHaveTextContent("скоро");
    expect(screen.getByTestId("pinyin-switch")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("pair-ru-zh-learn"));
    const busy = await screen.findByTestId("lang-busy");
    expect(busy).toHaveTextContent("Есть начатое занятие");
    expect(server.state.plan.course_pair).toBe("ru-en");
    await userEvent.click(within(busy).getByTestId("lang-busy-cancel"));
    await waitFor(() => expect(server.callsTo(`POST /v1/sessions/${id}/cancel`)).toHaveLength(1));
    await waitFor(() => expect(server.state.plan.course_pair).toBe("ru-zh"));
    expect(server.callsTo("PUT /v1/languages/active")).toHaveLength(2);
    await waitFor(() => expect(screen.getByTestId("pair-ru-zh")).toHaveAttribute("data-active", "1"));
    expect(screen.queryByTestId("lang-busy")).toBeNull();
  });

  it("«Продолжить занятие» opens the unfinished lesson; the language stays", async () => {
    const server = fakeServer();
    const id = start(server, MICRO_LESSON);
    mount({ server, stack: [{ name: "languages" }], tab: "profile" });
    await userEvent.click(await screen.findByTestId("pair-ru-zh-learn"));
    await userEvent.click(await screen.findByTestId("lang-busy-open"));
    await waitFor(() => expect(navRef!.top).toEqual({ name: "player", sessionId: id }));
    expect(server.state.plan.course_pair).toBe("ru-en");
  });

  it("a child: Chinese is not in the list, no pinyin switch", async () => {
    const server = fakeServer({ kid: true });
    mount({ server, kid: true, stack: [{ name: "languages" }], tab: "profile" });
    expect(await screen.findByTestId("pair-ru-en")).toBeInTheDocument();
    expect(screen.queryByTestId("pair-ru-zh")).toBeNull();
    expect(screen.queryByTestId("pinyin-switch")).toBeNull();
  });

  it("PAIR_NOT_AVAILABLE (unpublished meanwhile) — a line under the list, the plan stays", async () => {
    const server = fakeServer();
    mount({ server, stack: [{ name: "languages" }], tab: "profile" });
    await screen.findByTestId("pair-ru-zh-learn");
    server.state.zh = false;
    await userEvent.click(screen.getByTestId("pair-ru-zh-learn"));
    expect(await screen.findByText("Этот язык сейчас недоступен")).toBeInTheDocument();
    expect(server.state.plan.course_pair).toBe("ru-en");
  });

  it("UZ: «Mening tillarim» names Chinese in Latin", async () => {
    const server = fakeServer();
    mount({ server, lang: "uz", stack: [{ name: "languages" }], tab: "profile" });
    expect(await screen.findByTestId("pair-ru-zh")).toHaveTextContent("Xitoy tili");
    expect(screen.getByTestId("pair-ru-zh-learn")).toHaveTextContent(translate("uz", "zh.langs.learn"));
  });
});

describe("the word sets of Chinese (HSK) and the learn session — choices only", () => {
  it("a set: characters with pinyin, «Как пишется»; «Учить 5» → intro → meaning → characters → pinyin", async () => {
    serveHanzi();
    const server = fakeServer({ pair: "ru-zh" });
    mount({ server, tab: "review", stack: [{ name: "wordSet", id: "zh-ws-hsk1-greetings" }], langs: server.content.languages({ zh: true, active: "ru-zh" }) });
    const words = await screen.findByTestId("ws-words");
    const first = within(words).getAllByRole("listitem")[0]!;
    expect(first.querySelector('[lang="zh-Hans"]')).not.toBeNull();
    expect(first.querySelector('[lang="zh-Latn-pinyin"]')).not.toBeNull();
    await waitFor(() => expect(within(words).getAllByTestId(/^ws-strokes-/).length).toBeGreaterThan(0));
    await userEvent.click(screen.getByTestId("ws-learn-5"));
    await waitFor(() => expect(navRef!.top?.name).toBe("review"));
    // the introduction: characters, pinyin, the zh voice, «Как пишется»
    expect(await screen.findByTestId("rv-task-intro")).toBeInTheDocument();
    expect(screen.getByTestId("rv-word").querySelector('[lang="zh-Hans"]')).not.toBeNull();
    expect(screen.getByTestId("rv-word").querySelector('[lang="zh-Latn-pinyin"]')).not.toBeNull();
    await userEvent.click(screen.getByTestId("rv-listen"));
    expect(speech.played.at(-1)?.variant).toBe("zh-CN");
    expect(await screen.findByTestId("rv-strokes")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("rv-got"));
    // the meaning by the characters
    expect(await screen.findByTestId("rv-task-meaning_choice")).toBeInTheDocument();
    expect(screen.getByTestId("rv-word").querySelector('[lang="zh-Hans"]')).not.toBeNull();
    await userEvent.click(screen.getByTestId("rv-opt-0"));
    await userEvent.click(screen.getByTestId("rv-answer"));
    await userEvent.click(await screen.findByTestId("rv-next"));
    // the characters by the translation: the options are characters
    expect(await screen.findByTestId("rv-task-hanzi_choice")).toBeInTheDocument();
    expect(screen.getByTestId("rv-gloss")).toBeInTheDocument();
    expect(screen.getByTestId("rv-opt-0").querySelector('[lang="zh-Hans"]')).not.toBeNull();
    await userEvent.click(screen.getByTestId("rv-opt-0"));
    await userEvent.click(screen.getByTestId("rv-answer"));
    await userEvent.click(await screen.findByTestId("rv-next"));
    // the pinyin of the characters: no pinyin and no sound in the prompt (they give the answer away)
    expect(await screen.findByTestId("rv-task-pinyin_choice")).toBeInTheDocument();
    expect(screen.getByTestId("rv-word")).toHaveAttribute("lang", "zh-Hans");
    expect(screen.queryByTestId("rv-listen")).toBeNull();
    expect(screen.getByTestId("rv-opt-0").closest('[lang="zh-Latn-pinyin"]')).not.toBeNull();
    // no typing in Chinese (К8)
    expect(screen.queryByTestId("rv-input")).toBeNull();
  }, 30_000);

  it("the list of sets of Chinese — HSK by the labels of the course", async () => {
    const server = fakeServer({ pair: "ru-zh" });
    mount({ server, tab: "review", section: "word_sets", langs: server.content.languages({ zh: true, active: "ru-zh" }) });
    await userEvent.click(await screen.findByRole("button", { name: "Темы" }));
    const list = await screen.findByTestId("ws-list");
    expect(within(list).getByTestId("ws-zh-ws-hsk1-greetings")).toHaveTextContent("HSK 1");
    expect(within(list).queryByText(/^A1$/)).toBeNull();
  });
});

describe("English does not change", () => {
  it("an English lesson: the words are <span lang=en>, no pinyin, no «Как пишется», the en-GB voice", async () => {
    serveHanzi();
    const server = fakeServer();
    const id = start(server, MICRO_LESSON);
    mount({ server, stack: [{ name: "player", sessionId: id }] });
    expect(await screen.findByTestId("pl-word-intro")).toBeInTheDocument();
    expect(document.querySelector(".tl-zh")).toBeNull();
    expect(document.querySelector('[lang="zh-Hans"]')).toBeNull();
    expect(screen.queryByTestId("pinyin-switch")).toBeNull();
    expect(screen.queryByTestId(/^pl-strokes-/)).toBeNull();
    await userEvent.click(screen.getByTestId("pl-speak-kw-1"));
    expect(speech.played.at(-1)).toEqual({ text: "one", variant: "en-GB" });
    await act(async () => undefined);
  });
});

describe("the preview of a scenario (catalog: opening.line_pinyin, replies[].example_pinyin)", () => {
  const base: ScenarioDetail = {
    scenario_id: "zh-sc-a1-01-club", title: L("Клуб"), task: L("Познакомьтесь"), level: "A1", difficulty: 1, goals: ["travel"], topics: ["small_talk"],
    characters: [{ name: "李老师", role: L("учитель") }], access: "free", completion: L("Назовите имя"),
    opening: {
      speaker: "李老师", line_en: "你好！你叫什么名字？", line_pinyin: "nǐ hǎo! nǐ jiào shénme míngzi?", gloss: L("Привет! Как вас зовут?"),
      replies: [{ description: L("Назовите имя"), example_en: "我叫王丽。", example_pinyin: "wǒ jiào Wáng Lì." }],
    },
    outcomes: [{ outcome: "success", summary: L("Познакомились") }],
  };
  function ScenarioShell({ detail, zh }: { detail: ScenarioDetail; zh?: boolean }) {
    const fetchImpl = (async (input: RequestInfo | URL) => {
      const path = new URL(String(input), "http://x").pathname;
      const ok = path === `/v1/scenarios/${detail.scenario_id}`;
      return new Response(JSON.stringify(ok ? detail : { code: "NOT_FOUND", message: "x", trace_id: "t", details: {} }), { status: ok ? 200 : 404, headers: { "Content-Type": "application/json" } });
    }) as typeof fetch;
    const bff = createBff(new ApiClient({ baseUrl: "", fetchImpl, storage: null, timezone: () => "Asia/Tashkent" }));
    const nav = useNav({ tab: "lessons", stack: [{ name: "scenario", id: detail.scenario_id }] });
    const ctx: AppCtx = {
      bff, session: appSession(false), applySession: async () => undefined, syncProfile: () => undefined, patchSession: () => undefined,
      // a learner of Chinese: the plan and «Мои языки» of ru-zh (the labels of the levels — HSK)
      plan: zh ? { ...PLAN, course_pair: "ru-zh" } : PLAN, setPlan: () => undefined, reloadPlan: async () => PLAN,
      langs: zh ? new MockContent().languages({ zh: true, active: "ru-zh" }) : null, reloadLangs: async () => null, config: FALLBACK_CONFIG, nav, unread: 0,
      setUnread: () => undefined, refreshUnread: () => undefined, openLink: () => undefined, endSession: () => undefined, deviceTz: "Asia/Tashkent", online: true,
    };
    return (
      <AppProvider value={ctx}>
        <ScenarioScreen id={detail.scenario_id} />
        <PinyinSwitch compact />
      </AppProvider>
    );
  }
  const mountScenario = (detail: ScenarioDetail, zh = false) =>
    render(
      <I18nProvider initial="ru">
        <ScenarioShell detail={detail} zh={zh} />
      </I18nProvider>,
    );

  it("Chinese: the level by the labels of the course (HSK 1, not A1), the names zh-Hans, the example without «»", async () => {
    mountScenario(base, true);
    const line = await screen.findByTestId("sc-line");
    expect(screen.getByTestId("scenario")).toHaveTextContent("HSK 1 · сложность 1 из 5");
    expect(screen.getByTestId("scenario")).not.toHaveTextContent("A1");
    expect(screen.getByText("李老师", { selector: "b" })).toHaveAttribute("lang", "zh-Hans");
    expect(within(screen.getByTestId("sc-opening")).getByText("李老师")).toHaveAttribute("lang", "zh-Hans");
    expect(line.closest("[data-testid=sc-opening]")).not.toBeNull();
    expect(screen.getByTestId("sc-reply-0").parentElement!.textContent).not.toMatch(/[«»]/);
    expect(document.querySelector('[data-testid=scenario] [lang="en"]')).toBeNull();
  });

  it("Chinese: the first line and the replies — characters zh-Hans with pinyin by «Показывать пиньинь»", async () => {
    mountScenario(base);
    const line = await screen.findByTestId("sc-line");
    expect(line.querySelector(".hz")).toHaveAttribute("lang", "zh-Hans");
    expect(screen.getByTestId("sc-line-py")).toHaveTextContent("nǐ hǎo! nǐ jiào shénme míngzi?");
    expect(screen.getByTestId("sc-reply-0-py")).toHaveTextContent("wǒ jiào Wáng Lì.");
    expect(screen.getByTestId("sc-reply-0").querySelector(".hz")).toHaveTextContent("我叫王丽。");
    await userEvent.click(screen.getByTestId("pinyin-switch"));
    expect(screen.queryByTestId("sc-line-py")).toBeNull();
    expect(screen.queryByTestId("sc-reply-0-py")).toBeNull();
  });

  it("English: <span lang=en> as before, no pinyin line", async () => {
    mountScenario({
      ...base, scenario_id: "sc-cafe-order", characters: [{ name: "Mia", role: L("бариста") }],
      opening: { speaker: "Mia", line_en: "Hi! What can I get you?", gloss: L("Привет! Что вам принести?"), replies: [{ description: L("Закажите"), example_en: "A coffee, please." }] },
    });
    expect(await screen.findByTestId("sc-line")).toHaveAttribute("lang", "en");
    expect(screen.getByTestId("sc-reply-0")).toHaveAttribute("lang", "en");
    expect(screen.getByTestId("sc-reply-0")).toHaveTextContent("A coffee, please.");
    expect(screen.getByTestId("sc-reply-0").parentElement).toHaveTextContent("«A coffee, please.»");
    expect(screen.getByTestId("scenario")).toHaveTextContent("A1 · сложность 1 из 5");
    expect(screen.getByText("Mia", { selector: "b" })).toHaveAttribute("lang", "en");
    expect(document.querySelector(".tl-zh")).toBeNull();
    expect(screen.queryByTestId("sc-line-py")).toBeNull();
  });
});

describe("review fixes: characters inside Russian / Uzbek texts, the bands of the course", () => {
  it("hanRuns: runs of characters with their CJK punctuation and «…»; pinyin and Russian — outside", () => {
    expect(hanRuns("Вопрос «как зовут?»: 你叫什么名字？ — порядок слов как в ответе 我叫…")).toEqual([
      { han: false, text: "Вопрос «как зовут?»: " },
      { han: true, text: "你叫什么名字？" },
      { han: false, text: " — порядок слов как в ответе " },
      { han: true, text: "我叫…" },
    ]);
    expect(hanRuns("Скажите вслух: 我很好，你呢？")).toEqual([{ han: false, text: "Скажите вслух: " }, { han: true, text: "我很好，你呢？" }]);
    expect(hanRuns("妈 mā — мама")).toEqual([{ han: true, text: "妈" }, { han: false, text: " mā — мама" }]);
  });

  it("zhInline: <span lang=zh-Hans> around the characters; a text without them — the string itself (English DOM as before)", () => {
    expect(zhInline("Hello — привет")).toBe("Hello — привет");
    expect(zhInline(null)).toBeNull();
    render(<p data-testid="t">{zhInline("Скажите вслух: 我很好，你呢？ — и ждите ответа")}</p>);
    const p = screen.getByTestId("t");
    expect(p).toHaveTextContent("Скажите вслух: 我很好，你呢？ — и ждите ответа");
    expect([...p.querySelectorAll('[lang="zh-Hans"]')].map((x) => x.textContent)).toEqual(["我很好，你呢？"]);
  });

  it("the stroke order button: its name carries the word (RU / UZ)", () => {
    expect(translate("ru", "zh.strokes.btnAria", { w: "学生" })).toBe("Как пишется 学生");
    expect(translate("uz", "zh.strokes.btnAria", { w: "学生" })).toBe("学生 qanday yoziladi");
  });

  it("courseBands: English (no labels) — every band; zh-core — the labelled ones (no B2)", () => {
    expect(courseBands(null)).toEqual(["A0", "A1", "A2", "B1", "B2"]);
    expect(courseBands({ A0: L("Пиньинь и тоны"), A1: L("HSK 1"), A2: L("HSK 2"), B1: L("HSK 3") })).toEqual(["A0", "A1", "A2", "B1"]);
    expect(courseBands({})).toEqual(["A0", "A1", "A2", "B1", "B2"]);
  });
});
