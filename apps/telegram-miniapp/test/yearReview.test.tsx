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
import { calendarMonths, duelParts, duelTier, initials, learningRows, learningTotal, targetOf, tier, wordLang, yearAutoOpenActive, yearBadges, yearPages, DAY_STEPS } from "../src/domain/year";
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
  days: { active_days: 42, streak_best: 11, best_day: { date: "2026-12-14", xp: 180 }, dates: ["2026-11-29", "2026-11-30", "2026-12-14"] },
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
    first_at: "2026-11-29T09:00:00Z",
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
  duels: {
    played: 4,
    won: 2,
    lost: 1,
    draws: 1,
    opponents: [
      { member_id: "mb_AlisherAAAAAAAAAAAAAAA", nickname: "Alisher", hero: { code: "robot_0", stage: 2, image: { asset_id: "h2", url: `/v1/game/assets/h2/${SHA}`, width: 300, height: 460 } }, played: 3, won: 1, lost: 1, draws: 1 },
      { member_id: "mb_NonameBBBBBBBBBBBBBBBB", nickname: null, hero: null, played: 1, won: 1, lost: 0, draws: 0 },
    ],
  },
};
const BADGES = {
  items: [
    { code: "first_lesson", title: { ru: "Первый урок", uz: "Birinchi dars" }, description: { ru: "", uz: "" }, image: null, earned_at: "2026-11-29T09:10:00Z", basis: { metric: "lessons", value: 1, threshold: 1 } },
    { code: "streak_7", title: { ru: "Неделя подряд", uz: "Bir hafta" }, description: { ru: "", uz: "" }, image: null, earned_at: null, basis: { metric: "streak", value: 2, threshold: 7 } },
  ],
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
  const f = fakeBff({ "GET /v1/game/badges": [[200, BADGES]], ...routes });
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
    // занятия без дуэлей: только дуэли за год — страницы «Занятия» нет (у дуэлей своя)
    const onlyDuels = { ...YEAR.learning!, lessons: 0, scenarios: 0, reviews: 0, readings: 0, media: 0 };
    expect(learningTotal(onlyDuels)).toBe(0);
    expect(yearPages({ ...YEAR, learning: onlyDuels }, false)).not.toContain("learning");
  });

  it("no activity — one page", () => {
    expect(yearPages({ ...YEAR, has_activity: false }, false)).toEqual(["empty"]);
  });

  it("the pair helpers, the learning rows and the total without duels", () => {
    expect(targetOf("ru-zh")).toBe("zh");
    expect(targetOf("weird")).toBeNull();
    expect(wordLang("ru-zh")).toBe("zh-Hans");
    expect(wordLang("ru-uz")).toBe("uz-Latn");
    expect(learningRows(YEAR.learning!).map((r) => r.key)).toEqual(["lessons", "scenarios", "readings", "reviews"]);
    expect(learningTotal(YEAR.learning!)).toBe(43);
  });

  it("praise tiers are positive at every count; the duel record never shows a bare zero", () => {
    expect([1, 2, 7, 30].map((n) => tier(n, DAY_STEPS))).toEqual([0, 1, 2, 3]);
    expect(duelParts({ won: 0, draws: 0, lost: 1 })).toEqual([{ key: "lost", n: 1 }]);
    expect(duelParts({ won: 2, draws: 1, lost: 1 }).map((p) => p.key)).toEqual(["won", "draws", "lost"]);
    expect(duelTier({ played: 1, won: 0, lost: 1 })).toBe(0);
    expect(duelTier({ played: 3, won: 0, lost: 3 })).toBe(1);
    expect(duelTier({ played: 4, won: 1, lost: 3 })).toBe(2);
    expect(duelTier({ played: 4, won: 2, lost: 1 })).toBe(3);
    expect(initials("Alisher")).toBe("AL");
    expect(initials("igor_sh")).toBe("IS");
    expect(initials(null)).toBe("?");
  });

  it("the calendar: from the first to the last active month, Monday-first weeks", () => {
    const [nov, dec] = calendarMonths(YEAR.days!.dates, 2026);
    expect([nov!.month, dec!.month]).toEqual([10, 11]);
    expect(nov!.weeks[0]!.slice(0, 7)).toEqual([null, null, null, null, null, null, 1]); // 1.11.2026 — воскресенье
    expect([...nov!.active]).toEqual([29, 30]);
    expect([...dec!.active]).toEqual([14]);
    expect(calendarMonths(["2025-12-31", "bad"], 2026)).toEqual([]);
  });

  it("badges of the year and the auto-opening window", () => {
    expect(yearBadges(BADGES.items as never, 2026).map((b) => b.code)).toEqual(["first_lesson"]);
    expect(yearAutoOpenActive(new Date("2026-12-31T12:00:00Z"))).toBe(true);
    expect(yearAutoOpenActive(new Date("2027-01-31T18:00:00Z"))).toBe(true); // 23:00 в Ташкенте
    expect(yearAutoOpenActive(new Date("2027-01-31T19:30:00Z"))).toBe(false);
  });

  it("the route year_review opens the screen; the deep link knows it", () => {
    expect(routeTarget("year_review", { tab: "home", stack: [] })).toEqual({ tab: "home", stack: [{ name: "yearReview" }] });
    expect(ROUTES).toContain("year_review");
  });
});

describe("the year album", () => {
  it("an adult: praise first, the calendar, the tiles, the words, the hero, the rivals, the end opens «Уроки»", async () => {
    const f = mount({ "GET /v1/year-review/2026": [[200, YEAR]] });
    const cover = await screen.findByTestId("yr-page-cover");
    expect(screen.getByTestId("yr-story")).toHaveAttribute("data-page", "cover");
    expect(cover).toHaveTextContent("Ваш 2026 год в TilHero");
    expect(cover).toHaveTextContent("Азиз, вот что вы успели");
    expect(within(cover).getByTestId("yr-hero")).toHaveAttribute("src", `/v1/game/assets/h1/${SHA}`);
    expect(screen.getByTestId("yr-page-of")).toHaveTextContent("Страница 1 из 7");
    expect(screen.queryByTestId("yr-prev")).toBeNull();
    expect(f.calls).toContain("GET /v1/year-review/2026");

    await userEvent.click(screen.getByTestId("yr-next"));
    const days = screen.getByTestId("yr-page-days");
    expect(within(days).getByRole("heading")).toHaveTextContent("Это уже привычка!");
    expect(document.activeElement).toBe(within(days).getByRole("heading"));
    expect(days).toHaveTextContent("42");
    expect(days).toHaveTextContent("дня с занятиями");
    const cal = within(days).getByTestId("yr-calendar");
    expect(within(cal).getByText("Ноябрь")).toBeInTheDocument();
    expect(within(cal).getByText("Декабрь")).toBeInTheDocument();
    expect(cal.querySelectorAll(".yr-day.on")).toHaveLength(3);
    expect(cal).toHaveTextContent("29 ноября: занятие");
    expect(days).toHaveTextContent("Лучшая серия — 11 дней подряд");
    expect(days).toHaveTextContent("Самый сильный день — 14 декабря, 180 XP");

    await userEvent.click(screen.getByTestId("yr-next"));
    const learning = screen.getByTestId("yr-page-learning");
    expect(within(learning).getByRole("heading")).toHaveTextContent("Вы набрали темп!");
    expect(learning).toHaveTextContent("43");
    expect(learning).toHaveTextContent("занятия завершено");
    expect(learning).toHaveTextContent(/1\s321 минута практики/);
    expect(within(learning).getByTestId("yr-kinds")).toHaveTextContent("Уроки");
    expect(learning).not.toHaveTextContent("Видео и аудио");
    expect(within(learning).getByTestId("yr-langs")).toHaveTextContent("Английский · 38 занятий");
    expect(learning).toHaveTextContent("Первое занятие года — 29 ноября");

    fireEvent.keyDown(window, { key: "ArrowRight" });
    const words = screen.getByTestId("yr-page-words");
    expect(within(words).getByRole("heading")).toHaveTextContent("Словарь заметно вырос!");
    expect(words).toHaveTextContent("251");
    expect(words).toHaveTextContent("новое слово или фраза");
    expect(within(words).getByText("你好")).toHaveAttribute("lang", "zh-Hans");
    expect(within(words).getByTestId("yr-mastered")).toHaveTextContent("Знаете твёрдо: 120 из 251");
    fireEvent.keyDown(window, { key: "ArrowLeft" });
    expect(screen.getByTestId("yr-page-learning")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "ArrowRight" });

    await userEvent.click(screen.getByTestId("yr-next"));
    const game = screen.getByTestId("yr-page-game");
    expect(within(game).getByRole("heading")).toHaveTextContent("Уровень 7 — так держать!");
    expect(game).toHaveTextContent("Робот Вольт · ступень «Запуск»");
    expect(game).toHaveTextContent("3 150");
    expect(await within(game).findByTestId("yr-badges")).toHaveTextContent("Первый урок");
    expect(within(game).getByTestId("yr-badges")).not.toHaveTextContent("Неделя подряд");

    await userEvent.click(screen.getByTestId("yr-next"));
    const duels = screen.getByTestId("yr-page-duels");
    expect(within(duels).getByRole("heading")).toHaveTextContent("Вы сильный соперник!");
    expect(within(duels).getByTestId("yr-record")).toHaveTextContent("2 победы · 1 ничья · 1 поражение");
    expect(duels).not.toHaveTextContent("Реванш");
    const rivals = within(duels).getAllByTestId("yr-rival");
    expect(rivals[0]).toHaveTextContent("Alisher");
    expect(rivals[0]).toHaveTextContent("3 дуэли");
    expect(rivals[0]).toHaveTextContent("1 победа · 1 ничья · 1 поражение");
    expect(rivals[1]).toHaveTextContent("Друг без ника");
    expect(rivals[1]).toHaveTextContent("?");

    await userEvent.click(screen.getByTestId("yr-next"));
    const end = screen.getByTestId("yr-page-end");
    expect(within(end).getByRole("heading")).toHaveTextContent("Спасибо, что учились с нами в 2026 году!");
    expect(within(end).getByTestId("yr-collage")).toHaveTextContent("42 дня");
    expect(within(end).getByTestId("yr-collage")).toHaveTextContent("3 150 XP");
    expect(screen.queryByTestId("yr-next")).toBeNull();
    await userEvent.click(screen.getByTestId("yr-start"));
    expect(screen.getByTestId("tab")).toHaveTextContent("lessons");
  });

  it("only losses — no zero, a rematch instead", async () => {
    const lost = { ...YEAR, duels: { played: 1, won: 0, lost: 1, draws: 0, opponents: [{ ...YEAR.duels!.opponents[0]!, played: 1, won: 0, lost: 1, draws: 0 }] } };
    mount({ "GET /v1/year-review/2026": [[200, lost]] });
    await screen.findByTestId("yr-page-cover");
    for (let i = 0; i < 5; i += 1) fireEvent.keyDown(window, { key: "ArrowRight" });
    const duels = screen.getByTestId("yr-page-duels");
    expect(within(duels).getByRole("heading")).toHaveTextContent("Первая дуэль — позади!");
    expect(within(duels).getByTestId("yr-record")).toHaveTextContent("1 поражение");
    expect(within(duels).getByTestId("yr-record")).toHaveTextContent("Реванш — в 2027!");
    expect(duels).not.toHaveTextContent(/Побед: 0|0 побед/);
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
    fireEvent.keyDown(window, { key: "ArrowRight" });
    expect(within(screen.getByTestId("yr-page-days")).getByRole("heading")).toHaveTextContent("Это уже привычка!");
    for (let i = 0; i < 4; i += 1) fireEvent.keyDown(window, { key: "ArrowRight" });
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
    const days = screen.getByTestId("yr-page-days");
    expect(days).toHaveTextContent("mashgʻulotli kun");
    expect(within(days).getByTestId("yr-calendar")).toHaveTextContent("Noyabr");
  });

  it("the badges failing — the game page without the row", async () => {
    mount({ "GET /v1/year-review/2026": [[200, YEAR]], "GET /v1/game/badges": [err(503, "UPSTREAM_UNAVAILABLE")] });
    await screen.findByTestId("yr-page-cover");
    for (let i = 0; i < 4; i += 1) fireEvent.keyDown(window, { key: "ArrowRight" });
    expect(screen.getByTestId("yr-page-game")).toBeInTheDocument();
    expect(screen.queryByTestId("yr-badges")).toBeNull();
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
