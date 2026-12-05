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
  /** язык объяснений (pair.source; ru-uz → ru) */
  source: string;
  /** изучаемый язык (pair.target) */
  target: string;
  course_id: string | null;
  audiences: AudienceSegment[] | null;
  /** спринт 11 (INTERNAL_API §0, §3.6): локали текстов контента пары (ru-uz — ["ru"], К5) */
  ui_locales: string[];
  /** спринт 11: голос пары (§0) — server | device | null (К7) */
  voice: PairVoice;
}

/** Голос пары (content.ts PairVoice). */
export type PairVoice = "server" | "device" | null;

/** Спринт 11 (§3.6): справочник без поля `voice` (catalog до спринта 11) — английская пара `server`, остальные `null`. */
export function pairVoice(row: { target: string; voice?: PairVoice | undefined }): PairVoice {
  return row.voice !== undefined ? row.voice : row.target === FULL_FEATURES_TARGET ? "server" : null;
}

/** Спринт 11 (§4.1): локали контента без справочника — у узбекского только ru (К5), у прочих — ru и uz. */
export function pairLocales(row: { target: string; ui_locales?: string[] | undefined }): string[] {
  if (row.ui_locales?.length) return [...row.ui_locales];
  return row.target === "uz" ? ["ru"] : ["ru", "uz"];
}

/** Части кода пары (`ru-uz` → ru, uz); неверный код — английская пара. */
const codeParts = (pairId: string): [string, string] => {
  const [source, target] = pairId.split("-");
  return [source || "ru", target || "en"];
};

/** Изучаемый язык и курс пары — из справочника catalog (кеш); справочник не получен (catalog недоступен или ответил
 *  ошибкой) и кеша нет — изучаемый язык по коду пары (`ru-zh` → zh): решение «есть ли у пары раздел» от catalog не
 *  зависит. */
export async function pairInfo(ctx: BffContext, pairId: string): Promise<PairInfo> {
  const rows = await pairRows(ctx, "pair_info");
  const row = rows.find((p) => p.pair_id === pairId);
  const [source, target] = codeParts(pairId);
  const base = { target: row?.target ?? target, ui_locales: row?.ui_locales, voice: row?.voice };
  return {
    pair_id: pairId,
    source: row?.source ?? source,
    target: base.target,
    course_id: row?.course_id ?? null,
    audiences: row?.audiences ?? null,
    ui_locales: pairLocales(base),
    voice: pairVoice(base),
  };
}

/** Справочник пар; сбой catalog — пустой список с предупреждением (решения по коду пары). */
async function pairRows(ctx: BffContext, check: string): Promise<Awaited<ReturnType<BffContext["pairs"]["get"]>>> {
  try {
    return await ctx.pairs.get();
  } catch (err) {
    ctx.log.warn({ upstream: "catalog", check, err_code: (err as AppError)?.code }, "language pairs unavailable, pair code used");
    return [];
  }
}

/**
 * Спринт 11 (§8, SESSION_ACTIVE): пара занятия по его языку — опубликованная пара с изучаемым `target` и тем же
 * `source`, что у текущей пары ученика (`ru-uz`, а не первая попавшаяся с этим языком: `en-uz` — planned). Нет такой
 * опубликованной — любая с тем же source, затем любая опубликованная с этим языком; справочника нет — `<source>-<target>`.
 */
export async function pairOfLanguage(ctx: BffContext, target: string, source: string): Promise<string> {
  const rows = (await pairRows(ctx, "session_pair")).filter((p) => p.target === target);
  const published = (p: (typeof rows)[number]) => p.status === "published" && !!p.course_id;
  const pick =
    rows.find((p) => p.source === source && published(p)) ??
    rows.find((p) => p.source === source) ??
    rows.find(published);
  return pick?.pair_id ?? `${source}-${target}`;
}

/** Есть ли у пары английские разделы (медиатека, чтение, дуэли, уроки вдвоём, произношение). */
export const fullFeatures = (target: string): boolean => target === FULL_FEATURES_TARGET;
