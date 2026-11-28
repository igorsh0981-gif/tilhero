/**
 * Зависимости обработчиков BFF (собираются в buildApp, в тестах подменяются Redis/fetch).
 */
import type { FastifyBaseLogger } from "fastify";
import type { Redis } from "ioredis";
import { AppError } from "@tilhero/ts-common";
import type { Config } from "./config.js";
import type { AudienceResolver, AudioCache, PairsCache, SnapshotCache } from "./content.js";
import type { ExperienceCache } from "./experience.js";
import type { RateLimiter } from "./rateLimit.js";
import type { PurchaseCache } from "./routes/billing.js";
import type { SessionStore } from "./sessions.js";
import type { AccessTokens } from "./tokens.js";
import { upstreamUnavailable, type Domains, type RawClient } from "./upstream.js";

export interface BffContext {
  config: Config;
  redis: Redis;
  sessions: SessionStore;
  limiter: RateLimiter;
  tokens: AccessTokens;
  domains: Domains;
  experience: ExperienceCache;
  /** Спринт 3: сегмент ученика для контента и кеши catalog (content.ts). */
  audience: AudienceResolver;
  pairs: PairsCache;
  snapshots: SnapshotCache;
  audio: AudioCache;
  /** Release 4.1: tts (озвучка фраз, байты MP3); null — TTS_URL не задан, POST /v1/speech → 503 SPEECH_UNAVAILABLE. */
  tts: RawClient | null;
  /** Спринт 6: gamification (игра ученика, картинки); null — GAMIFICATION_URL не задан, /v1/game/* → 503 GAME_UNAVAILABLE. */
  game: RawClient | null;
  /** Спринт 8: billing (Mini App — chn miniapp, сайт оплаты — chn web); null — BILLING_URL не задан → 503
   *  BILLING_UNAVAILABLE (учёба работает). */
  billing: RawClient | null;
  /** Спринт 8 (ревью F8-9): кеш purchase_available игровой сводки на ученика (routes/billing.ts PurchaseCache). */
  purchases: PurchaseCache;
  log: FastifyBaseLogger;
  /** Вызов хранилища сессий/лимитов: сбой Redis → 503 (fail-closed), без деталей наружу. */
  store<T>(fn: () => Promise<T>): Promise<T>;
}

export function makeStoreGuard(log: FastifyBaseLogger) {
  return async function store<T>(fn: () => Promise<T>): Promise<T> {
    try {
      return await fn();
    } catch (err) {
      if (err instanceof AppError) throw err;
      log.error({ err_name: (err as Error)?.name, err_message: (err as Error)?.message }, "session store failure");
      throw upstreamUnavailable("session-store");
    }
  };
}
