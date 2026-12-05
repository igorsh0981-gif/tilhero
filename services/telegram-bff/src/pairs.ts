/**
 * Спринт 10 (INTERNAL_API §7, К5, К6): активная языковая пара ученика = `LearningPlan.course_pair` (по умолчанию ru-en).
 *
 * BFF передаёт её (`pair_id`) во все вызовы доменов, которые работают по паре: уроки, траектория и «Все уроки», рабочий
 * уровень, сценарии практики, словарь, повторение, наборы слов, перевод, диагностика и карта навыков.
 *
 * Источник — план ученика в learning-plan. Чтобы не ходить в learning-plan на каждый запрос, пара кешируется в Redis
 * (`<prefix>pair:<learner_id>`, общий для всех экземпляров BFF): ключ записывается при чтении плана (GET /v1/plan, вход)
 * и при смене пары (PUT /v1/languages/active, PATCH /v1/plan {course_pair}) — другого пути сменить пару нет.
 * Значение — «пара|версия плана» (ревью бэкенда спринта 10 🟢7): запись не перезаписывает пару более новой версии плана
 * (Lua, сравнение версий) — GET /v1/plan, прочитавший план до смены пары и записавший ключ после неё, не возвращает
 * старую пару. Ключ без версии (BFF до исправления) читается как пара и перезаписывается.
 * Redis недоступен — пара читается из плана. learning-plan недоступен и кеша нет — ru-en с предупреждением в журнале:
 * английский путь работает, как до спринта 10 (R3: до спринта 10 уроки и словарь от learning-plan не зависели).
 */
import type { LearningPlan } from "@tilhero/contracts/bff";
import type { AudienceSegment } from "@tilhero/contracts/content";
import { AppError } from "@tilhero/ts-common";
import { loadPlan } from "./account.js";
import type { BffContext } from "./context.js";
import { clientTimezone } from "./http.js";
import { DEFAULT_PAIR, PLAN_PAIR_PATTERN } from "./schemas.js";
import type { AccessClaims } from "./tokens.js";

/** Сколько живёт ключ активной пары в Redis (меняется только через BFF — ключ обновляется сразу). */
export const ACTIVE_PAIR_TTL_SECONDS = 24 * 3600;
const PAIR_RE = new RegExp(PLAN_PAIR_PATTERN);

/** Изучаемый язык с медиатекой, чтением, дуэлями, уроками вдвоём и проверкой произношения (только английский). */
export const FULL_FEATURES_TARGET = "en";

type Headers = { headers: Record<string, string | string[] | undefined> };

const key = (ctx: BffContext, learnerId: string) => `${ctx.config.redisKeyPrefix}pair:${learnerId}`;

/** Пара плана (поле learning-plan может отсутствовать у плана до спринта 10 — ru-en). */
export function planPair(plan: Pick<LearningPlan, "course_pair"> | null | undefined): string {
  const p = plan?.course_pair;
  return typeof p === "string" && PAIR_RE.test(p) ? p : DEFAULT_PAIR;
}

/** Запись «пара|версия», если в ключе нет пары более новой версии плана (ключ без версии — перезаписывается). */
const SET_IF_NEWER = `
local cur = redis.call('GET', KEYS[1])
if cur then
  local v = tonumber(string.match(cur, '|(%d+)$'))
  if v and v > tonumber(ARGV[2]) then return 0 end
end
redis.call('SET', KEYS[1], ARGV[1] .. '|' .. ARGV[2], 'EX', tonumber(ARGV[3]))
return 1`;

/** Пара из значения ключа («пара|версия» или «пара» — запись BFF до исправления). */
const cachedPair = (v: string | null): string | null => {
  const pair = v?.split("|")[0];
  return pair && PAIR_RE.test(pair) ? pair : null;
};

/** Запомнить активную пару ученика по плану (после чтения или смены плана): более новую версию плана не перезаписывает.
 *  Сбой Redis не мешает ответу. */
export async function rememberPair(ctx: BffContext, learnerId: string, plan: Pick<LearningPlan, "course_pair" | "version">): Promise<void> {
  const version = Number.isSafeInteger(plan.version) && plan.version >= 0 ? plan.version : 0;
  try {
    await ctx.redis.eval(SET_IF_NEWER, 1, key(ctx, learnerId), planPair(plan), String(version), String(ACTIVE_PAIR_TTL_SECONDS));
  } catch (err) {
    ctx.log.warn({ err_name: (err as Error)?.name, check: "active_pair" }, "active pair cache unavailable");
  }
}

/**
 * Активная пара ученика сессии. `req` — для зоны клиента (X-Timezone): если плана ещё нет, learning-plan создаст его
 * в зоне устройства, а не в зоне по умолчанию (QA D-03).
 */
export async function activePair(ctx: BffContext, auth: AccessClaims, req?: Headers): Promise<string> {
  try {
    const v = cachedPair(await ctx.redis.get(key(ctx, auth.learnerId)));
    if (v) return v;
  } catch (err) {
    ctx.log.warn({ err_name: (err as Error)?.name, check: "active_pair" }, "active pair cache unavailable");
  }
  let plan: LearningPlan;
  try {
    plan = await loadPlan(ctx, auth.learnerId, req ? clientTimezone(req) : undefined);
  } catch (err) {
    // learning-plan недоступен: английский путь — как до спринта 10 (без кеша; следующий запрос спросит снова)
    if (err instanceof AppError && err.status >= 500) {
      ctx.log.warn({ upstream: "learning-plan", check: "active_pair", err_code: err.code }, "active pair unknown, default pair used");
      return DEFAULT_PAIR;
    }
    throw err;
  }
  await rememberPair(ctx, auth.learnerId, plan);
  return planPair(plan);
}

/** ?pair_id= маршрута (если есть) важнее активной пары. */
export async function pairOf(ctx: BffContext, auth: AccessClaims, req: Headers & { query?: unknown }): Promise<string> {
  const q = req.query && typeof req.query === "object" ? (req.query as { pair_id?: unknown }).pair_id : undefined;
  return typeof q === "string" && q ? q : activePair(ctx, auth, req);
}

export interface PairInfo {
  pair_id: string;
  /** изучаемый язык (pair.target) */
  target: string;
  course_id: string | null;
  audiences: AudienceSegment[] | null;
}

/** Изучаемый язык и курс пары — из справочника catalog (кеш); справочник не получен (catalog недоступен или ответил
 *  ошибкой) и кеша нет — изучаемый язык по коду пары (`ru-zh` → zh): решение «есть ли у пары раздел» от catalog не
 *  зависит. */
export async function pairInfo(ctx: BffContext, pairId: string): Promise<PairInfo> {
  let rows: Awaited<ReturnType<BffContext["pairs"]["get"]>> = [];
  try {
    rows = await ctx.pairs.get();
  } catch (err) {
    ctx.log.warn({ upstream: "catalog", check: "pair_info", err_code: (err as AppError)?.code }, "language pairs unavailable, pair code used");
  }
  const row = rows.find((p) => p.pair_id === pairId);
  return {
    pair_id: pairId,
    target: row?.target ?? pairId.split("-")[1] ?? "en",
    course_id: row?.course_id ?? null,
    audiences: row?.audiences ?? null,
  };
}

/** Есть ли у пары английские разделы (медиатека, чтение, дуэли, уроки вдвоём, произношение). */
export const fullFeatures = (target: string): boolean => target === FULL_FEATURES_TARGET;
