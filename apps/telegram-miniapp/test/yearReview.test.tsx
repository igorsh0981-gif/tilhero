/**
 * 31.12.2026 «Итоги года»: the pure rules (which pages a learner gets: a null section or a zero count — no page, no duels
 * for children, no activity — one page), and the stories screen on a scripted BFF — the pages one by one with «Дальше» /
 * «Назад» and the arrow keys, «Страница N из M», the focus on the new heading, plural labels, the words of the year with
 * their lang, «Начать урок» opens «Уроки»; a child on «ты» without duels; an error with «Повторить»; the row in «Профиле»
 * and the route year_review.
 */
import type { LearningPlan, SessionResponse, YearReview } from "@tilhero/contracts/bff";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState, type ReactNode } from "react";
import { describe, expect, it } from "vitest";
import { createBff } from "../src/api/bff";
import { ApiClient } from "../src/api/client";
import { FALLBACK_CONFIG } from "../src/config/experience";
import { learningRows, targetOf, wordLang, yearPages } from "../src/domain/year";
import { I18nProvider } from "../src/i18n";
import { YearReviewScreen } from "../src/screens/year/YearReview";
import { AppProvider, type AppCtx } from "../src/state/app";
import { routeTarget, useNav } from "../src/state/nav";
import { ROUTES } from "../src/tg/deeplink";

const ME = "6f1c2b3a-1111-4a2b-9c3d-000000000001";
const KID = "7a1c2b3a-2222-4a2b-9c3d-000000000001";
const SHA = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08";

function makeSession(kid = false): SessionResponse {
  const self = { learner_id: ME, kind: "self" as const, display_name: "Азиз", age_band: "18+" as const, is_active: !kid, onboarding_completed: true, voice_consent: false };
  const child = { learner_id: KID, kind: "child" as const, display_name: "Мадина", age_band: "6-9" as const, is_active: kid, onboarding_completed: true, voice_consent: false };
  return {
    access_token: "acc",
    expires_in: 900,
    refresh_token: "ref",
    account: { user_id: ME, display_name: "Азиз", username: null, locale: "ru", status: "ACTIVE", is_new: false, age_band: "18+", guardian_consent: "not_required" },
    learner: kid ? child : self,
    learners: [self, child],
    security: { pin_enabled: false, pin_length: null, biometric_enabled: false, pin_required: false, locked_until: null, pin_reset_effective_at: null },
    consent: { accepted: true, policy_version: "1.2", current_policy_version: "1.2", accepted_at: "2026-11-10T08:00:00Z", evidence_hash: "sha256:x", purposes: ["terms", "privacy", "learning"] },
    onboarding_completed: true,
    start_param: null,
  };
}

const PLAN: LearningPlan = {
  learner_id: ME,
  goal: "travel",
  level_self: "some",
  topics: [],
  ui_lang: "ru",
  explain_lang: "ru",
  course_pair: "ru-en",
  schedule: { preset: "three_per_week", days: [1, 3, 5], preferred_time: "19:00", duration_min: 20, reminders_enabled: true, timezone: "Asia/Tashkent" },
  onboarding_completed_at: "2026-11-10T08:00:00Z",
  updated_at: "2026-11-10T08:00:00Z",
  version: 3,
};

const YEAR: YearReview = {
  year: 2026,
  audience: "adults",
  has_activity: true,
  days: { active_days: 42, streak_best: 11, best_day: { date: "2026-12-14", xp: 180 } },
  learning: {
    lessons: 30,
    scenarios: 6,
    media: 0,
    reviews: 4,
    readings: 3,
    duels: 2,
    sessions: 45,
    minutes: 1321,
    pairs: [
      { pair_id: "ru-en", sessions: 38, minutes: 1100 },
      { pair_id: "ru-zh", sessions: 7, minutes: 221 },
    ],
  },
  words: {
    added: 251,
    mastered: 120,
    reviews: 1404,
    top: [
      { text: "journey", pinyin: null, gloss: { ru: "путешествие", uz: "sayohat" }, pair_id: "ru-en" },
      { text: "你好", pinyin: "nǐ hǎo", gloss: { ru: "здравствуйте", uz: "salom" }, pair_id: "ru-zh" },
    ],
  },
  game: {
    xp_earned: 3150,
    til_earned: 240,
    level: 7,
    badges_earned: 5,
    hero: {
      code: "robot_0",
      name: { ru: "Робот Вольт", uz: "Robot Volt" },
      stage: 2,
      stage_name: { ru: "Запуск", uz: "Ishga tushirish" },
      image: { asset_id: "h1", url: `/v1/game/assets/h1/${SHA}`, width: 300, height: 460 },
    },
  },
  duels: { played: 3, won: 2 },
};

type Reply = [number, unknown];
const err = (status: number, code: string): Reply => [status, { code, message: code, trace_id: "t", details: {} }];

function fakeBff(routes: Record<string, Reply[]>) {
  const calls: string[] = [];
  const fetchImpl = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://x");
    const key = `${init?.method ?? "GET"} ${url.pathname}`;
    calls.push(key);
    const q = routes[key];
    const r = q ? (q.length > 1 ? q.shift()! : q[0]!) : err(404, "NOT_FOUND");
    return new Response(JSON.stringify(r[1]), { status: r[0], headers: { "Content-Type": "application/json" } });
  }) as typeof fetch;
  const client = new ApiClient({ baseUrl: "", fetchImpl, storage: null, timezone: () => "Asia/Tashkent" });
  return { calls, bff: createBff(client) };
}

function Shell({ kid, bff, children }: { kid: boolean; bff: ReturnType<typeof createBff>; children: ReactNode }) {
  const [session] = useState(() => makeSession(kid));
  const [plan, setPlan] = useState<LearningPlan>({ ...PLAN, learner_id: session.learner.learner_id });
  const nav = useNav();
  const ctx: AppCtx = {
    bff,
    session,
    applySession: async () => undefined,
    syncProfile: () => undefined,
    patchSession: () => undefined,
    plan,
    setPlan,
    reloadPlan: async () => plan,
    langs: null,
    reloadLangs: async () => null,
    config: FALLBACK_CONFIG,
    nav,
    unread: 0,
    setUnread: () => undefined,
    refreshUnread: () => undefined,
    openLink: () => undefined,
    endSession: () => undefined,
    deviceTz: "Asia/Tashkent",
    online: true,
  };
  return (
    <AppProvider value={ctx}>
      <div className="app" data-learner={session.learner.kind}>
        <p data-testid="tab">{nav.tab}</p>
        {children}
      </div>
    </AppProvider>
  );
}

function mount(routes: Record<string, Reply[]>, kid = false, lang: "ru" | "uz" = "ru") {
  const f = fakeBff(routes);
  render(
    <I18nProvider initial={lang}>
      <Shell kid={kid} bff={f.bff}>
        <YearReviewScreen />
      </Shell>
    </I18nProvider>,
  );
  return f;
}

describe("the rules of the pages", () => {
  it("all sections: cover, days, learning, words, game, duels, end", () => {
    expect(yearPages(YEAR, false)).toEqual(["cover", "days", "learning", "words", "game", "duels", "end"]);
  });

  it("a section the server could not collect (null) or a zero count — no page; children never get duels", () => {
    const y: YearReview = { ...YEAR, words: null, game: { ...YEAR.game!, xp_earned: 0 }, days: { ...YEAR.days!, active_days: 0 } };
    expect(yearPages(y, false)).toEqual(["cover", "learning", "duels", "end"]);
    expect(yearPages(YEAR, true)).toEqual(["cover", "days", "learning", "words", "game", "end"]);
  });

  it("no activity — one page", () => {
    expect(yearPages({ ...YEAR, has_activity: false }, false)).toEqual(["empty"]);
  });

  it("the pair helpers and the learning rows (zero kinds are left out)", () => {
    expect(targetOf("ru-zh")).toBe("zh");
    expect(targetOf("weird")).toBeNull();
    expect(wordLang("ru-zh")).toBe("zh-Hans");
    expect(wordLang("ru-uz")).toBe("uz-Latn");
    expect(wordLang("ru-en")).toBe("en");
    expect(learningRows(YEAR.learning!).map((r) => r.key)).toEqual(["lessons", "scenarios", "readings", "reviews"]);
  });

  it("the route year_review opens the screen; the deep link knows it", () => {
    expect(routeTarget("year_review", { tab: "home", stack: [] })).toEqual({ tab: "home", stack: [{ name: "yearReview" }] });
    expect(ROUTES).toContain("year_review");
  });
});

describe("the stories screen", () => {
  it("an adult: the pages one by one, the counts, the focus and the end opens «Уроки»", async () => {
    const f = mount({ "GET /v1/year-review/2026": [[200, YEAR]] });
    const cover = await screen.findByTestId("yr-page-cover");
    expect(cover).toHaveTextContent("Ваш 2026 год в TilHero");
    expect(cover).toHaveTextContent("Азиз, вот что вы успели");
    expect(within(cover).getByTestId("yr-hero")).toHaveAttribute("src", `/v1/game/assets/h1/${SHA}`);
    expect(screen.getByTestId("yr-page-of")).toHaveTextContent("Страница 1 из 7");
    expect(screen.queryByTestId("yr-prev")).toBeNull();
    expect(f.calls).toContain("GET /v1/year-review/2026");

    await userEvent.click(screen.getByTestId("yr-next"));
    const days = screen.getByTestId("yr-page-days");
    expect(days).toHaveTextContent("42");
    expect(days).toHaveTextContent("дня с занятиями");
    expect(days).toHaveTextContent("Лучшая серия — 11 дней подряд");
    expect(days).toHaveTextContent("Самый сильный день — 14 декабря: 180 XP");
    expect(document.activeElement).toBe(within(days).getByRole("heading"));
    expect(screen.getByTestId("yr-page-of")).toHaveTextContent("Страница 2 из 7");

    await userEvent.click(screen.getByTestId("yr-next"));
    const learning = screen.getByTestId("yr-page-learning");
    expect(learning).toHaveTextContent("45");
    expect(learning).toHaveTextContent("занятий завершено");
    expect(learning).toHaveTextContent(/1\s321 минута практики/);
    expect(learning).not.toHaveTextContent("Видео и аудио");
    expect(within(learning).getByTestId("yr-langs")).toHaveTextContent("Английский 38 занятий");
    expect(within(learning).getByTestId("yr-langs")).toHaveTextContent("Китайский 7 занятий");

    // the arrow keys: forward and back
    fireEvent.keyDown(window, { key: "ArrowRight" });
    const words = screen.getByTestId("yr-page-words");
    expect(words).toHaveTextContent("251");
    expect(words).toHaveTextContent("новое слово или фраза");
    expect(words).toHaveTextContent("120 из них вы уже знаете твёрдо");
    const zh = within(within(words).getByTestId("yr-top-words")).getByText("你好");
    expect(zh).toHaveAttribute("lang", "zh-Hans");
    expect(words).toHaveTextContent("nǐ hǎo");
    fireEvent.keyDown(window, { key: "ArrowLeft" });
    expect(screen.getByTestId("yr-page-learning")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "ArrowRight" });

    await userEvent.click(screen.getByTestId("yr-next"));
    const game = screen.getByTestId("yr-page-game");
    expect(game).toHaveTextContent("3 150");
    expect(game).toHaveTextContent("Уровень 7");
    expect(game).toHaveTextContent("Значков за год: 5");
    expect(game).toHaveTextContent("Ваш герой — Робот Вольт, ступень «Запуск»");

    await userEvent.click(screen.getByTestId("yr-next"));
    const duels = screen.getByTestId("yr-page-duels");
    expect(duels).toHaveTextContent("дуэли с друзьями");
    expect(duels).toHaveTextContent("Побед: 2");

    await userEvent.click(screen.getByTestId("yr-next"));
    expect(screen.getByTestId("yr-page-end")).toHaveTextContent("Каким будет ваш 2027?");
    expect(screen.queryByTestId("yr-next")).toBeNull();
    expect(screen.getByTestId("yr-done")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "ArrowRight" });
    expect(screen.getByTestId("yr-page-end")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("yr-start"));
    expect(screen.getByTestId("tab")).toHaveTextContent("lessons");
  });

  it("a swipe to the left turns the page; a vertical move does not", async () => {
    mount({ "GET /v1/year-review/2026": [[200, YEAR]] });
    const story = await screen.findByTestId("yr-story");
    const swipe = (x0: number, y0: number, x1: number, y1: number) => {
      fireEvent.touchStart(story, { touches: [{ clientX: x0, clientY: y0 }] });
      fireEvent.touchEnd(story, { changedTouches: [{ clientX: x1, clientY: y1 }] });
    };
    swipe(300, 200, 290, 400);
    expect(story).toHaveAttribute("data-page", "cover");
    swipe(300, 200, 150, 210);
    expect(story).toHaveAttribute("data-page", "days");
    swipe(100, 200, 260, 205);
    expect(story).toHaveAttribute("data-page", "cover");
  });

  it("a child: on «ты», no duels", async () => {
    const kidYear = { ...YEAR, audience: "kids" as const, duels: null };
    mount({ "GET /v1/year-review/2026": [[200, kidYear]] }, true);
    const cover = await screen.findByTestId("yr-page-cover");
    expect(cover).toHaveTextContent("Твой 2026 год в TilHero");
    expect(cover).toHaveTextContent("Мадина, смотри, что у тебя получилось");
    expect(screen.getByTestId("yr-page-of")).toHaveTextContent("Страница 1 из 6");
    for (let i = 0; i < 5; i += 1) fireEvent.keyDown(window, { key: "ArrowRight" });
    expect(screen.getByTestId("yr-page-end")).toHaveTextContent("Спасибо, что учился(ась) с нами в 2026 году!");
    expect(screen.queryByTestId("yr-page-duels")).toBeNull();
  });

  it("no activity: one page with «Начать урок»", async () => {
    mount({ "GET /v1/year-review/2026": [[200, { ...YEAR, has_activity: false }]] });
    const empty = await screen.findByTestId("yr-page-empty");
    expect(empty).toHaveTextContent("2026 — только начало");
    expect(screen.getByTestId("yr-page-of")).toHaveTextContent("Страница 1 из 1");
    expect(screen.getByTestId("yr-done")).toBeInTheDocument();
  });

  it("Uzbek: the same pages in Uzbek", async () => {
    mount({ "GET /v1/year-review/2026": [[200, YEAR]] }, false, "uz");
    await screen.findByTestId("yr-page-cover");
    await userEvent.click(screen.getByTestId("yr-next"));
    expect(screen.getByTestId("yr-page-days")).toHaveTextContent("mashgʻulotli kun");
  });

  it("an error: the message and «Повторить» loads again", async () => {
    const f = mount({ "GET /v1/year-review/2026": [err(503, "UPSTREAM_UNAVAILABLE"), [200, YEAR]] });
    expect(await screen.findByRole("alert")).toHaveTextContent("Не получилось собрать итоги");
    await userEvent.click(screen.getByTestId("yr-retry"));
    expect(await screen.findByTestId("yr-page-cover")).toBeInTheDocument();
    await act(async () => undefined);
    await waitFor(() => expect(f.calls.filter((c) => c === "GET /v1/year-review/2026")).toHaveLength(2));
  });
});
