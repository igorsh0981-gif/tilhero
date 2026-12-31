/**
 * «Итоги года» (31.12.2026, bff.ts YearReview): GET /v1/year-review/{year} — личные итоги года активного ученика для
 * экрана-истории Mini App (заставка y2026 / y2026-kids, кнопка рассылки «Ваш 2026 год», строка «Профиля»).
 *
 * Три источника параллельно, от имени активного ученика (как их обычные вызовы): lessons — завершённые занятия, минуты,
 * пары; memory — слова, выученные, повторения, слова года; gamification — XP, тилы, дни, лучшая серия, значки, дуэли,
 * герой (картинка героя — из каталога героев gamification, тот же путь картинок, что у игровой сводки). Источник
 * недоступен (5xx, таймаут, 404) или ответил не по контракту — его раздел null (экран пропускает страницу), остальное
 * показывается; все три — 503 UPSTREAM_UNAVAILABLE. Прочие 4xx источника (410 USER_DELETED и т. п.) — клиенту как есть. Год позже текущего (часы Ташкента) — 404
 * YEAR_NOT_AVAILABLE без вызовов. Детскому профилю — без дуэлей (duels: null).
 *
 * Ответ — только счётчики и слова самого ученика; в логи — ни слов, ни чисел ученика (только какой раздел не собран).
 */
import type { Static } from "@fastify/type-provider-typebox";
import type * as C from "@tilhero/contracts/bff";
import { AppError } from "@tilhero/ts-common";
import { expectShape } from "../check.js";
import type { BffContext } from "../context.js";
import { BEARER, authOf, errorResponses, type App } from "../http.js";
import { MEMORY, memoryCall } from "../memoryApi.js";
import { DEFAULT_PAIR, GameDomain, GameYearDomainSchema, LessonsYearDomainSchema, MemoryYearDomainSchema, YearParamsSchema, YearReviewSchema } from "../schemas.js";
import type { AccessClaims } from "../tokens.js";
import { upstreamUnavailable } from "../upstream.js";
import { gameApi } from "./game.js";
import { lessonsCall } from "./lessons.js";

const user = { access: "user" } as const;
const LESSONS = "lessons";
const GAME = "gamification";
const TZ = "Asia/Tashkent";

/** Текущий год по часам Ташкента (пояс пилота — как у доменов). */
export function currentYear(now: Date = new Date()): number {
  return Number(new Intl.DateTimeFormat("en-CA", { timeZone: TZ, year: "numeric" }).format(now));
}

/** 4xx источника (кроме 404 — маршрута ещё нет или год недоступен домену: раздел null) — ответ клиенту как есть:
 *  410 USER_DELETED, 409, 422 и т. п. относятся к запросу ученика, а не к сбою источника. */
const clientError = (r: PromiseSettledResult<unknown>): AppError | null =>
  r.status === "rejected" && r.reason instanceof AppError && r.reason.status >= 400 && r.reason.status < 500 && r.reason.status !== 404 ? r.reason : null;

export function yearReviewRoutes(app: App, ctx: BffContext): void {
  const log = ctx.log;
  const { call, shape, img } = gameApi(ctx);

  async function lessonsYear(auth: AccessClaims, year: number): Promise<C.YearReview["learning"]> {
    const { ro } = await lessonsCall(ctx, auth);
    const y = expectShape(log, LESSONS, "year", LessonsYearDomainSchema, await ctx.domains.lessons.json("GET", `/internal/v1/year/${year}`, ro));
    const { last_at: _l, year: _y, ...rest } = y;
    return rest;
  }

  async function memoryYear(auth: AccessClaims, year: number): Promise<C.YearReview["words"]> {
    // все пары ученика: pair_id вызова (обязательный для memory) не сужает итоги года
    const { ro } = await memoryCall(ctx, auth, undefined, DEFAULT_PAIR);
    const y = expectShape(log, MEMORY, "year", MemoryYearDomainSchema, await ctx.domains.memory.json("GET", `/internal/v1/year/${year}`, ro));
    return { added: y.words_added, mastered: y.words_mastered, reviews: y.reviews, top: y.top_words };
  }

  async function heroOf(auth: AccessClaims, hero: { code: string; stage: C.HeroStage } | null): Promise<C.YearHero | null> {
    if (!hero) return null;
    try {
      const list = shape("heroes", GameDomain.Heroes, await call(auth, null, "GET", "/internal/v1/game/heroes"));
      const h = list.items.find((x) => x.code === hero.code);
      const st = h?.stages.find((x) => x.stage === hero.stage);
      if (!h || !st) return null;
      return { code: h.code, name: h.name, stage: st.stage, stage_name: st.name, image: img("year.hero.image", st.image) };
    } catch (err) {
      // герой — украшение страницы: без картинки страница показывается без героя
      log.warn({ upstream: GAME, check: "year_hero", upstream_code: err instanceof AppError ? err.code : "error" }, "year review: hero unavailable");
      return null;
    }
  }

  /** соперники — публичная карточка (ник, герой с картинкой BFF), как в списке дуэлей */
  function duelsOf(d: Static<typeof GameYearDomainSchema>["duels"]): C.YearReview["duels"] {
    return {
      played: d.played,
      won: d.won,
      lost: d.lost,
      draws: d.draws,
      opponents: d.opponents.map((o, i) => ({
        ...o,
        hero: o.hero ? { code: o.hero.code, stage: o.hero.stage, image: img(`year.duels.opponents[${i}].hero.image`, o.hero.image) } : null,
      })),
    };
  }

  async function gameYear(auth: AccessClaims, year: number): Promise<{ y: Static<typeof GameYearDomainSchema>; hero: C.YearHero | null }> {
    const y = shape("year", GameYearDomainSchema, await call(auth, null, "GET", `/internal/v1/game/year/${year}`));
    return { y, hero: await heroOf(auth, y.hero) };
  }

  app.get(
    "/v1/year-review/:year",
    {
      config: user,
      schema: {
        tags: ["year-review"],
        summary: "Итоги года активного ученика («Итоги года» Mini App): дни, занятия, минуты, языки, слова, XP, значки, дуэли, герой",
        description:
          "Разделы собираются из lessons, memory и gamification параллельно; раздел null — источник недоступен (экран пропускает " +
          "страницу); все три недоступны — 503 UPSTREAM_UNAVAILABLE. Год 2026…текущий (часы Ташкента), позже — 404 " +
          "YEAR_NOT_AVAILABLE. Детскому профилю duels: null. Счётчики и слова самого ученика; соперники — ник и герой.",
        security: BEARER,
        params: YearParamsSchema,
        response: { 200: YearReviewSchema, ...errorResponses(401, 404, 410, 422, 423) },
      },
    },
    async (req, reply): Promise<C.YearReview> => {
      const auth = authOf(req);
      const { year } = req.params as { year: number };
      if (year > currentYear()) throw new AppError(404, "YEAR_NOT_AVAILABLE", "Итоги этого года ещё не готовы");
      const seg = await ctx.audience.segment(ctx, auth);
      const kids = seg.audience === "kids";
      const [learning, words, game] = await Promise.allSettled([lessonsYear(auth, year), memoryYear(auth, year), gameYear(auth, year)]);
      for (const r of [learning, words, game]) {
        const err = clientError(r);
        if (err) throw err;
      }
      const sections = [
        ["learning", learning],
        ["words", words],
        ["game", game],
      ] as const;
      for (const [name, r] of sections) {
        if (r.status === "rejected") log.warn({ check: "year_review", section: name, upstream_code: r.reason instanceof AppError ? r.reason.code : "error" }, "year review: section unavailable");
      }
      if (learning.status === "rejected" && words.status === "rejected" && game.status === "rejected") throw upstreamUnavailable("year-review");
      const l = learning.status === "fulfilled" ? learning.value : null;
      const w = words.status === "fulfilled" ? words.value : null;
      const g = game.status === "fulfilled" ? game.value : null;
      void reply.header("cache-control", "private, no-store");
      return {
        year,
        audience: seg.audience,
        has_activity: (l?.sessions ?? 0) > 0 || (g?.y.xp_earned ?? 0) > 0 || (w?.added ?? 0) > 0,
        days: g ? { active_days: g.y.active_days, streak_best: g.y.streak_best, best_day: g.y.best_day, dates: g.y.active_dates } : null,
        learning: l,
        words: w,
        game: g ? { xp_earned: g.y.xp_earned, til_earned: g.y.til_earned, level: g.y.level, badges_earned: g.y.badges_earned, hero: g.hero } : null,
        duels: g && !kids ? duelsOf(g.y.duels) : null,
      };
    },
  );
}
