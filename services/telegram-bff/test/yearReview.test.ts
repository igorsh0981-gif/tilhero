/**
 * «Итоги года» (31.12.2026, bff.ts YearReview): GET /v1/year-review/{year} собирает lessons, memory и gamification
 * от имени активного ученика; раздел недоступного источника — null, все три — 503; 410 — как есть; будущий год — 404
 * без вызовов; детскому профилю — без дуэлей; картинка героя — из каталога героев, url собирает BFF.
 */
import { afterAll, afterEach, beforeEach, describe, expect, it } from "vitest";
import { bearer, closeRedis, domainError, json, login, makeHarness, switchTo, type Harness, type LoggedIn } from "./helpers.js";
import { currentYear } from "../src/routes/yearReview.js";

let h: Harness;
let s: LoggedIn;

const LESSONS_YEAR = {
  year: 2026, lessons: 14, scenarios: 2, media: 0, reviews: 3, readings: 1, duels: 2, sessions: 22, minutes: 236,
  pairs: [{ pair_id: "ru-en", sessions: 18, minutes: 200 }, { pair_id: "ru-zh", sessions: 4, minutes: 36 }],
  first_at: "2026-11-18T10:00:00+00:00", last_at: "2026-12-30T16:00:00+00:00",
};
const MEMORY_YEAR = {
  year: 2026, words_added: 120, words_mastered: 41, reviews: 380, pairs: [{ pair_id: "ru-en", words: 100 }, { pair_id: "ru-zh", words: 20 }],
  top_words: [{ text: "你好", pinyin: "nǐ hǎo", gloss: { ru: "привет", uz: "salom" }, pair_id: "ru-zh" }, { text: "Thank you", pinyin: null, gloss: { ru: "спасибо", uz: "rahmat" }, pair_id: "ru-en" }],
};
const GAME_YEAR = {
  year: 2026, xp_earned: 3150, til_earned: 420, active_days: 31, best_day: { date: "2026-12-12", xp: 260 }, streak_best: 12,
  level: 7, xp_total: 3150, badges_earned: 5, hero: { code: "robot_0", stage: 2 },
  active_dates: ["2026-11-18", "2026-11-19", "2026-12-12"],
  duels: { played: 4, won: 2, lost: 1, draws: 1, opponents: [] as unknown[] },
};

/** соперник года (публичная карточка, как в списке дуэлей) — герой с картинкой из каталога игры */
function withOpponents(): typeof GAME_YEAR {
  const image = h.fake.game.image("a-robot_0-2");
  return {
    ...GAME_YEAR,
    duels: {
      ...GAME_YEAR.duels,
      opponents: [
        { member_id: "mb_AlisherAAAAAAAAAAAAAAA", nickname: "Alisher", hero: { code: "robot_0", stage: 2, image }, played: 3, won: 1, lost: 1, draws: 1 },
        { member_id: "mb_NonameBBBBBBBBBBBBBBBB", nickname: null, hero: null, played: 1, won: 1, lost: 0, draws: 0 },
      ],
    },
  };
}

function stub(over: { lessons?: unknown; memory?: unknown; game?: unknown } = {}): void {
  h.fake.override("lessons", "GET", "/internal/v1/year/2026", () => (over.lessons instanceof Response ? over.lessons : json(200, over.lessons ?? LESSONS_YEAR)));
  h.fake.override("memory", "GET", "/internal/v1/year/2026", () => (over.memory instanceof Response ? over.memory : json(200, over.memory ?? MEMORY_YEAR)));
  h.fake.override("gamification", "GET", "/internal/v1/game/year/2026", () => (over.game instanceof Response ? over.game : json(200, over.game ?? GAME_YEAR)));
}
const get = (url = "/v1/year-review/2026", token = s.access) => h.app.inject({ url, headers: bearer(token) });

beforeEach(async () => {
  h = await makeHarness({ RATE_LIMIT_USER_PER_MIN: "1000" });
  s = await login(h);
  h.fake.setAge(s.userId, "18+");
  h.fake.onboard(s.userId);
});
afterEach(async () => {
  await h.close();
});
afterAll(closeRedis);

describe("GET /v1/year-review/{year}", () => {
  it("collects the three sources as the active learner; the hero image from the heroes catalogue", async () => {
    stub({ game: withOpponents() });
    const r = await get();
    expect(r.statusCode).toBe(200);
    expect(r.headers["cache-control"]).toBe("private, no-store");
    const y = r.json();
    expect(y).toMatchObject({
      year: 2026, audience: "adults", has_activity: true,
      days: { active_days: 31, streak_best: 12, best_day: { date: "2026-12-12", xp: 260 }, dates: GAME_YEAR.active_dates },
      learning: { lessons: 14, sessions: 22, minutes: 236, pairs: LESSONS_YEAR.pairs, first_at: LESSONS_YEAR.first_at },
      words: { added: 120, mastered: 41, reviews: 380, top: MEMORY_YEAR.top_words },
      game: { xp_earned: 3150, til_earned: 420, level: 7, badges_earned: 5 },
      duels: { played: 4, won: 2, lost: 1, draws: 1 },
    });
    expect(y.learning).not.toHaveProperty("last_at");
    // соперники — ник и герой (картинка — адрес BFF), счёт против каждого; без user_id
    const [a, b] = y.duels.opponents;
    expect(a).toMatchObject({ member_id: "mb_AlisherAAAAAAAAAAAAAAA", nickname: "Alisher", played: 3, won: 1, lost: 1, draws: 1, hero: { code: "robot_0", stage: 2 } });
    expect(a.hero.image.url).toMatch(/^\/v1\/game\/assets\/a-robot_0-2\/[0-9a-f]{64}$/);
    expect(b).toEqual({ member_id: "mb_NonameBBBBBBBBBBBBBBBB", nickname: null, hero: null, played: 1, won: 1, lost: 0, draws: 0 });
    expect(y.game.hero).toMatchObject({ code: "robot_0", stage: 2 });
    expect(y.game.hero.image.url).toMatch(/^\/v1\/game\/assets\/a-robot_0-2\/[0-9a-f]{64}$/);
    for (const [service, path] of [["lessons", "/internal/v1/year/2026"], ["memory", "/internal/v1/year/2026"], ["gamification", "/internal/v1/game/year/2026"]] as const) {
      const calls = h.fake.callsTo(service, "GET", path);
      expect(calls).toHaveLength(1);
      expect(calls[0]!.claims.lrn).toBe(s.userId);
    }
  });

  it("a source down → its section null, the rest shown; all three down → 503", async () => {
    stub({ memory: domainError(503, "UPSTREAM_UNAVAILABLE"), game: json(200, { ...GAME_YEAR, xp_earned: -1 }) });
    const r = await get();
    expect(r.statusCode).toBe(200);
    expect(r.json()).toMatchObject({ words: null, game: null, days: null, duels: null, learning: { lessons: 14 }, has_activity: true });
    stub({ lessons: domainError(503, "X"), memory: domainError(503, "X"), game: domainError(503, "X") });
    const all = await get();
    expect(all.statusCode).toBe(503);
    expect(all.json().code).toBe("UPSTREAM_UNAVAILABLE");
  });

  it("no activity → has_activity false; a hero without a picture — the page without the hero", async () => {
    stub({
      lessons: { ...LESSONS_YEAR, lessons: 0, scenarios: 0, reviews: 0, readings: 0, duels: 0, sessions: 0, minutes: 0, pairs: [], first_at: null, last_at: null },
      memory: { ...MEMORY_YEAR, words_added: 0, words_mastered: 0, reviews: 0, pairs: [], top_words: [] },
      game: { ...GAME_YEAR, xp_earned: 0, til_earned: 0, active_days: 0, best_day: null, badges_earned: 0, duels: { played: 0, won: 0, lost: 0, draws: 0, opponents: [] }, active_dates: [], hero: { code: "nobody", stage: 1 } },
    });
    const y = (await get()).json();
    expect(y.has_activity).toBe(false);
    expect(y.game.hero).toBeNull();
  });

  it("the future year → 404 without calls; before 2026 → 422; a deleted learner → 410 as is", async () => {
    stub();
    const next = await get(`/v1/year-review/${currentYear() + 1}`);
    expect(next.statusCode).toBe(404);
    expect(next.json().code).toBe("YEAR_NOT_AVAILABLE");
    expect(h.fake.callsTo("lessons", "GET", `/internal/v1/year/${currentYear() + 1}`)).toHaveLength(0);
    expect((await get("/v1/year-review/2025")).statusCode).toBe(422);
    stub({ lessons: domainError(410, "USER_DELETED") });
    const gone = await get();
    expect(gone.statusCode).toBe(410);
    expect(gone.json().code).toBe("USER_DELETED");
  });

  it("a child profile: no duels", async () => {
    stub();
    const child = h.fake.addChild(s.userId, "Мадина", "6-9");
    h.fake.onboard(child);
    const kid = await switchTo(h, s, child);
    const y = (await get("/v1/year-review/2026", kid.access)).json();
    expect(y.audience).toBe("kids");
    expect(y.duels).toBeNull();
    expect(y.learning.lessons).toBe(14);
  });

  it("without a token — 401", async () => {
    expect((await h.app.inject({ url: "/v1/year-review/2026" })).statusCode).toBe(401);
  });
});
