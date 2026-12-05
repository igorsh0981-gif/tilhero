/**
 * Спринт 5 — память и повторения (bff.ts «Спринт 5», INTERNAL_API §1.10, §8): обзор, личный словарь, журнал ошибок,
 * «Повторение дня», перевод слова по тапу. Произношение — routes/pronunciation.ts, чтение — routes/reading.ts.
 *
 * memory вызывается от имени активного ученика (memoryApi.ts): sub = аккаунт, claims `lrn` и `age_band` ученика, query
 * `audience` и `locale`. Срок следующего повторения считает только FSRS в memory: BFF сроки не задаёт и не меняет.
 *
 * Дети 6–13: ввод текста в повторении допустим — сравнение локальное в memory, ИИ не участвует; перевод по тапу разрешён —
 * слово из опубликованного контента, memory проверяет это через catalog (свободный текст в ИИ не уходит).
 *
 * Ключи ответов: задание (ReviewTask) сверяется со схемой СТРОГО — лишнее поле на любом уровне (`answers_en`, `key`,
 * `correct` и т. п.) или поле подсказки, раскрывающее ответ для этого типа (например, `text_en` у `typed`), → 503
 * UPSTREAM_UNAVAILABLE {service: memory}, ответ ученику не собирается. Ответ Mini App собирается явно, поле за полем.
 * Проверка удержания (`check_item`): BFF помнит такие задания, выданные ученику (Redis, сутки) — подсказка → 409
 * HINTS_NOT_ALLOWED до вызова memory, верный ответ и результат до конца блока проверки не отдаются, даже если memory
 * их прислал (защита в глубину, как graded_later в уроке).
 *
 * Лимиты: `tg.memory.answer` (300 за 10 минут на ученика) — ответы на задания; `tg.memory.translate` (60 за 10 минут) —
 * перевод и «в словарь» (общий счётчик: добавление слова тоже может вызвать перевод ИИ). Таймауты: memory 10 с, перевод 12 с (MEMORY_TIMEOUT_MS, MEMORY_TRANSLATE_TIMEOUT_MS).
 *
 * Спринт 9 — наборы слов (INTERNAL_API §4, §5): список с прогрессом, набор со словами и их статусом, «Учить 5 / 10»
 * (сессия «Повторения» в режиме learn — дальше общие маршруты /v1/memory/review-sessions/{id}/…; лимит tg.memory.learn,
 * 30 в час на ученика), «Знаю это» по слову. Детям memory отдаёт только детские наборы (аудитория из токена и query).
 * Коды: 404 WORD_SET_NOT_FOUND | WORD_NOT_FOUND; 409 REVIEW_ACTIVE {session_id} | NOTHING_NEW {due} | CARD_STATE;
 * 422 CARDS_LIMIT {limit}.
 *
 * Логи: без текстов ученика (ввод в повторении, поиск по словарю, слово перевода, цитаты ошибок) — тела запросов не
 * пишутся, ключи вычищаются (logging.ts).
 * Коды memory передаются как есть: 404 CARD_NOT_FOUND | REVIEW_SESSION_NOT_FOUND | TASK_NOT_FOUND | CONTENT_NOT_FOUND;
 * 409 NOTHING_TO_REVIEW {next_due_at} | TASK_NOT_CURRENT {current_task_id} | REVIEW_SESSION_STATE {status} |
 * HINTS_NOT_ALLOWED | IDEMPOTENCY_KEY_REUSED; 422 CARDS_LIMIT {limit} | WORD_NOT_IN_CONTENT | GLOSS_UNAVAILABLE |
 * ANSWER_INVALID {field}; 410 USER_DELETED; ответ не по контракту → 503 UPSTREAM_UNAVAILABLE.
 */
import { Type } from "@fastify/type-provider-typebox";
import type * as C from "@tilhero/contracts/bff";
import type { Localized } from "@tilhero/contracts/content";
import { AppError } from "@tilhero/ts-common";
import { expectShape, matches } from "../check.js";
import type { BffContext } from "../context.js";
import { BEARER, authOf, errorResponses, idempotencyKey, type App } from "../http.js";
import { MEMORY, memoryCall, pairForContent } from "../memoryApi.js";
import {
  ActiveReviewSessionDomainSchema,
  ActiveReviewSessionSchema,
  AddCardRequestSchema,
  CardsQuerySchema,
  CursorQuerySchema,
  DictionaryCardDetailSchema,
  DictionaryCardSchema,
  DictionaryPageSchema,
  ErrorJournalItemSchema,
  ErrorJournalPageSchema,
  IdParamsSchema,
  IdempotencyHeadersSchema,
  MemoryOverviewSchema,
  ReviewAnswerSchema,
  ReviewHintRequestSchema,
  ReviewHintSchema,
  ReviewSessionDomainSchema,
  ReviewSessionSchema,
  ReviewSummarySchema,
  ReviewTaskParamsSchema,
  ReviewTaskResultSchema,
  ReviewTaskSchema,
  TranslateRequestSchema,
  WordGlossSchema,
  WordSetDetailSchema,
  WordSetLearnRequestSchema,
  WordSetListSchema,
  WordSetParamsSchema,
  WordSetProgressSchema,
  WordSetQuerySchema,
  WordSetWordParamsSchema,
} from "../schemas.js";
import { upstreamUnavailable } from "../upstream.js";
import { pageView } from "./content.js";

const user = { access: "user" } as const;
/** Сколько BFF помнит задания проверки удержания, выданные ученику (сессия истекает к концу местного дня). */
const CHECK_TTL_SECONDS = 26 * 3600;

const loc = (x: Localized): Localized => ({ ru: x.ru, uz: x.uz });
const hintsNotAllowed = () => new AppError(409, "HINTS_NOT_ALLOWED", "На проверке удержания подсказки недоступны");
const answerInvalid = (field: string) => new AppError(422, "ANSWER_INVALID", "Один ответ на задание: вариант, текст или порядок", { field });

/** Поля подсказки, которые для этого типа задания раскрывают ответ и обязаны быть null (английский эквивалент). */
const REVEALING: Partial<Record<C.ReviewTaskType, ReadonlyArray<keyof C.ReviewTask["prompt"]>>> = {
  // выбор перевода: перевод в подсказке выдал бы верный вариант
  meaning_choice: ["gloss"],
  // выбор английского варианта на слух: текст карточки и пример выдали бы верный вариант
  listen_choice: ["text_en", "example_en"],
  // воспроизведение: английский текст — это и есть ответ
  typed: ["text_en", "example_en", "speech_text"],
  cloze: ["text_en", "example_en", "speech_text"],
  assemble: ["text_en", "example_en", "speech_text"],
  error_fix: ["text_en", "example_en", "speech_text"],
  check_item: ["text_en", "example_en", "speech_text", "gloss"],
  // спринт 10 (китайский, К8): выбор иероглифов по переводу — иероглифы карточки и есть ответ; выбор пиньиня по
  // иероглифам — пиньинь карточки (и примера) и озвучка выдали бы ответ. Задание на слух — без пиньиня (по пиньиню
  // вариантов он указал бы верный).
  hanzi_choice: ["text_en", "example_en", "speech_text"],
  pinyin_choice: ["pinyin", "example_pinyin", "speech_text"],
};
REVEALING.listen_choice = [...REVEALING.listen_choice!, "pinyin", "example_pinyin"];

/** Задание из ответа memory: строгая схема + «ответ не раскрыт»; иначе 503 (в лог — путь и правило, без значений). */
export function checkTask(ctx: BffContext, raw: unknown, what = "review_task"): C.ReviewTask {
  const t = expectShape(ctx.log, MEMORY, what, ReviewTaskSchema, raw) as C.ReviewTask;
  for (const field of REVEALING[t.type] ?? []) {
    // поля спринта 10 у английского задания отсутствуют — это то же, что null
    if ((t.prompt[field] ?? null) !== null) {
      ctx.log.warn({ upstream: MEMORY, check: what, path: `/prompt/${field}`, rule: "answer_revealed", upstream_code: "UPSTREAM_BAD_RESPONSE" }, "domain response does not match the contract");
      throw upstreamUnavailable(MEMORY);
    }
  }
  return t;
}

/** Сессия повторения от memory: у memory до спринта 9 (окно выкладки) нет mode и word_set_id; до спринта 10 — pair_id. */
export type DomainReviewSession = Omit<C.ReviewSession, "mode" | "word_set_id"> & Partial<Pick<C.ReviewSession, "mode" | "word_set_id">>;
/** Поле, которого нет — не добавляется (английский ответ — прежний, байт в байт). */
const opt = <K extends string, V>(k: K, v: V | undefined): { [P in K]?: V } => (v === undefined ? {} : ({ [k]: v } as { [P in K]?: V }));

/** Сессия повторения для Mini App — только поля контракта; memory до спринта 9 — «Повторение дня» (review, без набора). */
export function reviewSessionView(s: DomainReviewSession): C.ReviewSession {
  return {
    session_id: s.session_id,
    status: s.status,
    total_tasks: s.total_tasks,
    done_tasks: s.done_tasks,
    cards: s.cards,
    new_cards: s.new_cards,
    checks: s.checks,
    started_at: s.started_at,
    finished_at: s.finished_at,
    minutes: s.minutes,
    mode: s.mode ?? "review",
    word_set_id: s.word_set_id ?? null,
    // спринт 10: пара сессии (memory до спринта 10 — без поля)
    ...opt("pair_id", s.pair_id),
  };
}

/** Задание для Mini App — только поля контракта, явно; у проверки удержания подсказок нет. */
export function taskView(t: C.ReviewTask): C.ReviewTask {
  const p = t.prompt;
  const check = t.type === "check_item";
  return {
    task_id: t.task_id.toLowerCase(),
    index: t.index,
    total: t.total,
    type: t.type,
    card_id: t.card_id ? t.card_id.toLowerCase() : null,
    check: t.check ? { check_id: t.check.check_id, skill_title: loc(t.check.skill_title), position: t.check.position, of: t.check.of } : null,
    prompt: {
      text_en: p.text_en,
      gloss: p.gloss ? loc(p.gloss) : null,
      example_en: p.example_en,
      example_gap: p.example_gap,
      speech_text: p.speech_text,
      explanation: p.explanation ? loc(p.explanation) : null,
      evidence: p.evidence,
      instruction: p.instruction ? loc(p.instruction) : null,
      prompt_en: p.prompt_en,
      // спринт 10 (китайский): пиньинь — только если memory его прислал (у английского полей нет)
      ...opt("pinyin", p.pinyin),
      ...opt("example_pinyin", p.example_pinyin),
    },
    options: [...t.options],
    ...opt("options_pinyin", t.options_pinyin ? [...t.options_pinyin] : undefined),
    ...opt("lang", t.lang),
    tiles: [...t.tiles],
    answer_kind: t.answer_kind,
    hints: check ? [] : [...t.hints],
    hints_used: check ? [] : [...t.hints_used],
    voice: t.voice,
  };
}

export function memoryRoutes(app: App, ctx: BffContext): void {
  const memory = ctx.domains.memory;
  const log = ctx.log;
  const enc = (id: string) => encodeURIComponent(id.toLowerCase());
  const card = (id: string) => `/internal/v1/cards/${enc(id)}`;
  const rs = (id: string) => `/internal/v1/review-sessions/${enc(id)}`;

  /** Задания проверки удержания, выданные ученику: подсказки и правильность по ним до конца блока не отдаются. */
  const checkKey = (sessionId: string, taskId: string) => `${ctx.config.redisKeyPrefix}mem:check:${sessionId.toLowerCase()}:${taskId.toLowerCase()}`;
  const remember = async (sessionId: string, t: C.ReviewTask | null): Promise<void> => {
    if (t?.type === "check_item") await ctx.store(() => ctx.redis.set(checkKey(sessionId, t.task_id), "1", "EX", CHECK_TTL_SECONDS));
  };
  const isCheck = async (sessionId: string, taskId: string): Promise<boolean> =>
    (await ctx.store(() => ctx.redis.exists(checkKey(sessionId, taskId)))) === 1;

  // ---------------------------------------------------------------- обзор
  app.get(
    "/v1/memory/overview",
    {
      config: user,
      schema: {
        tags: ["memory"],
        summary: "Обзор памяти (главная, вкладка «Словарь»): к сроку, новые на сегодня, проверки, повторение сегодня, произношение",
        description:
          "pronunciation: available — можно записывать; consent_self / consent_guardian — нужно согласие (своё или родителя); " +
          "unavailable — оценка выключена (кнопку «Произнести» не показывать).",
        security: BEARER,
        response: { 200: MemoryOverviewSchema, ...errorResponses(401, 410, 423) },
      },
    },
    async (req) => {
      const { ro } = await memoryCall(ctx, authOf(req), req);
      return expectShape(log, MEMORY, "overview", MemoryOverviewSchema, await memory.json("GET", "/internal/v1/overview", ro));
    },
  );

  // ---------------------------------------------------------------- словарь (APP-MEM-02)
  app.get(
    "/v1/memory/cards",
    {
      config: user,
      schema: {
        tags: ["memory"],
        summary: "Мой словарь: слова, фразы и ошибки с силой запоминания и сроком (фильтры вида и статуса, поиск)",
        description: "?kind=word|phrase|error, ?status=, ?q= (≤ 60, по английскому и переводу; в лог не пишется), ?cursor=, ?limit= (1–100).",
        security: BEARER,
        querystring: CardsQuerySchema,
        response: { 200: DictionaryPageSchema, ...errorResponses(401, 410, 423) },
      },
    },
    async (req) => {
      const { ro } = await memoryCall(ctx, authOf(req), req);
      const q = req.query;
      const res = await memory.json("GET", "/internal/v1/cards", {
        ...ro,
        query: { ...ro.query, kind: q.kind, status: q.status, q: q.q?.trim() || undefined, cursor: q.cursor, limit: q.limit ?? 20 },
      });
      return pageView(ctx, MEMORY, "cards", DictionaryCardSchema, res);
    },
  );

  app.get(
    "/v1/memory/cards/:id",
    {
      config: user,
      schema: {
        tags: ["memory"],
        summary: "Карточка словаря: пример, источники, последние 10 повторений, срок, последняя попытка произношения",
        description: "Ошибка (kind error): исправление, ваш фрагмент (стирается через 90 дней — null), объяснение. 404 CARD_NOT_FOUND — нет или чужая.",
        security: BEARER,
        params: IdParamsSchema,
        response: { 200: DictionaryCardDetailSchema, ...errorResponses(401, 404, 410, 423) },
      },
    },
    async (req) => {
      const { ro } = await memoryCall(ctx, authOf(req), req);
      return expectShape(log, MEMORY, "card_detail", DictionaryCardDetailSchema, await memory.json("GET", card(req.params.id), ro));
    },
  );

  app.post(
    "/v1/memory/cards",
    {
      config: user,
      schema: {
        tags: ["memory"],
        summary: "«В словарь»: слово или фраза опубликованного контента (201 — новая карточка, 200 — уже была, источник добавлен)",
        description:
          "Idempotency-Key (UUID) обязателен. Только текст из этой опубликованной версии контента (проверяет memory через catalog); " +
          "свой текст ученика — нельзя: 422 WORD_NOT_IN_CONTENT. 422 GLOSS_UNAVAILABLE — перевода нет; 422 CARDS_LIMIT {limit: 2000}; " +
          "404 CONTENT_NOT_FOUND. 429 RATE_LIMITED — общий с переводом лимит tg.memory.translate (60 за 10 минут на ученика; " +
          "может вызвать перевод ИИ); повтор того же Idempotency-Key лимит не тратит.",
        security: BEARER,
        headers: IdempotencyHeadersSchema,
        body: AddCardRequestSchema,
        response: { 200: DictionaryCardSchema, 201: DictionaryCardSchema, ...errorResponses(401, 404, 409, 410, 423) },
      },
    },
    async (req, reply) => {
      const auth = authOf(req);
      const key = idempotencyKey(req, true)!;
      // «В словарь» может вызвать перевод ИИ (слова нет в словаре курса) — общий счётчик с переводом по тапу.
      // Повтор того же Idempotency-Key, на который memory уже ответила (или исход неизвестен), лимит не тратит.
      const seenKey = `${ctx.config.redisKeyPrefix}mem:card-seen:${auth.learnerId}:${key}`;
      const repeat = await ctx.redis.exists(seenKey).then((v) => v > 0, () => false);
      if (!repeat) await ctx.limiter.enforce("tg.memory.translate", auth.learnerId);
      const markSeen = () => ctx.redis.set(seenKey, "1", "EX", 86_400).then(() => undefined, () => undefined);
      const b = req.body;
      // спринт 10: слово из текста для чтения или медиа — английский словарь (ru-en), иначе — активная пара
      const { ro } = await memoryCall(ctx, auth, req, pairForContent(b.source.kind));
      const source: C.ContentRef = { kind: b.source.kind, key: b.source.key, version: b.source.version, ...(b.source.locator ? { locator: b.source.locator } : {}) };
      let res: { status: number; body: unknown };
      try {
        res = await memory.jsonWithStatus("POST", "/internal/v1/cards", {
          ...ro,
          idempotencyKey: key,
          body: { text_en: b.text_en.trim(), source },
          timeoutMs: ctx.config.memoryTranslateTimeoutMs,
        });
      } catch (err) {
        if (!(err instanceof AppError) || err.status >= 500) await markSeen();
        throw err;
      }
      await markSeen();
      const view = expectShape(log, MEMORY, "card", DictionaryCardSchema, res.body);
      return reply.code(res.status === 201 ? 201 : 200).send(view);
    },
  );

  for (const [method, summary] of [
    ["POST", "«Знаю это»: карточка не попадает в повторение (status known; это не оценка FSRS)"],
    ["DELETE", "Вернуть карточку в повторение (срок — сейчас)"],
  ] as const) {
    const route = method === "POST" ? app.post.bind(app) : app.delete.bind(app);
    route(
      "/v1/memory/cards/:id/known",
      {
        config: user,
        schema: {
          tags: ["memory"],
          summary,
          description: "404 CARD_NOT_FOUND; 409 CARD_STATE {status} — недопустимо в этом статусе (например, заморожена сотрудником).",
          security: BEARER,
          params: IdParamsSchema,
          response: { 200: DictionaryCardSchema, ...errorResponses(401, 404, 409, 410, 423) },
        },
      },
      async (req) => {
        const { ro } = await memoryCall(ctx, authOf(req), req);
        return expectShape(log, MEMORY, "card", DictionaryCardSchema, await memory.json(method, `${card(req.params.id)}/known`, ro));
      },
    );
  }

  app.delete(
    "/v1/memory/cards/:id",
    {
      config: user,
      schema: {
        tags: ["memory"],
        summary: "Убрать карточку из словаря (любую свою; история планирования сохраняется)",
        description: "404 CARD_NOT_FOUND — нет или чужая.",
        security: BEARER,
        params: IdParamsSchema,
        response: { 204: Type.Null({ description: "Удалено" }), ...errorResponses(401, 404, 410, 423) },
      },
    },
    async (req, reply) => {
      const { ro } = await memoryCall(ctx, authOf(req), req);
      await memory.json("DELETE", card(req.params.id), ro);
      return reply.code(204).send(null);
    },
  );

  // ---------------------------------------------------------------- журнал ошибок (APP-MEM-01)
  app.get(
    "/v1/memory/errors",
    {
      config: user,
      schema: {
        tags: ["memory"],
        summary: "Журнал ошибок: подтверждённые ошибки из оценок уроков и сценариев (только свободный текст; у детей журнала нет)",
        description: "Без ваших фрагментов (цитата — в карточке, пока не стёрта). ?cursor=, ?limit= (1–100).",
        security: BEARER,
        querystring: CursorQuerySchema,
        response: { 200: ErrorJournalPageSchema, ...errorResponses(401, 410, 423) },
      },
    },
    async (req) => {
      const { ro } = await memoryCall(ctx, authOf(req), req);
      const res = await memory.json("GET", "/internal/v1/errors", { ...ro, query: { ...ro.query, cursor: req.query.cursor, limit: req.query.limit ?? 20 } });
      return pageView(ctx, MEMORY, "errors", ErrorJournalItemSchema, res);
    },
  );

  // ---------------------------------------------------------------- «Повторение дня» (APP-MEM-03/04/05)
  app.post(
    "/v1/memory/review-sessions",
    {
      config: user,
      schema: {
        tags: ["memory"],
        summary: "Начать «Повторение дня» (201) или продолжить незавершённое (200 — оно же)",
        description:
          "Idempotency-Key (UUID) обязателен. Очередь: проверки удержания со сроком, карточки к сроку (до 20, детям до 10), новые " +
          "(до 5, детям до 3). 409 NOTHING_TO_REVIEW {next_due_at} — повторять нечего.",
        security: BEARER,
        headers: IdempotencyHeadersSchema,
        response: { 200: ReviewSessionSchema, 201: ReviewSessionSchema, ...errorResponses(401, 409, 410, 423) },
      },
    },
    async (req, reply) => {
      const key = idempotencyKey(req, true)!;
      const { ro } = await memoryCall(ctx, authOf(req), req);
      const res = await memory.jsonWithStatus("POST", "/internal/v1/review-sessions", { ...ro, idempotencyKey: key });
      return reply.code(res.status === 201 ? 201 : 200).send(reviewSessionView(expectShape(log, MEMORY, "review_session", ReviewSessionDomainSchema, res.body)));
    },
  );

  app.get(
    "/v1/memory/review-sessions/active",
    {
      config: user,
      schema: {
        tags: ["memory"],
        summary: "Незавершённое «Повторение дня» или null",
        security: BEARER,
        response: { 200: ActiveReviewSessionSchema, ...errorResponses(401, 410, 423) },
      },
    },
    async (req) => {
      const { ro } = await memoryCall(ctx, authOf(req), req);
      const res = expectShape(log, MEMORY, "active_review_session", ActiveReviewSessionDomainSchema, await memory.json("GET", "/internal/v1/review-sessions/active", ro));
      return { session: res.session ? reviewSessionView(res.session) : null };
    },
  );

  app.get(
    "/v1/memory/review-sessions/:id",
    {
      config: user,
      schema: {
        tags: ["memory"],
        summary: "Сессия повторения: статус, задания (сделано / всего), карточки, проверки, минуты",
        description: "404 REVIEW_SESSION_NOT_FOUND — нет или чужая.",
        security: BEARER,
        params: IdParamsSchema,
        response: { 200: ReviewSessionSchema, ...errorResponses(401, 404, 410, 423) },
      },
    },
    async (req) => {
      const { ro } = await memoryCall(ctx, authOf(req), req);
      return reviewSessionView(expectShape(log, MEMORY, "review_session", ReviewSessionDomainSchema, await memory.json("GET", rs(req.params.id), ro)));
    },
  );

  app.get(
    "/v1/memory/review-sessions/:id/current",
    {
      config: user,
      schema: {
        tags: ["memory"],
        summary: "Текущее задание повторения (без ключа ответа)",
        description:
          "Тип по стадии карточки: intro → узнавание (meaning_choice, listen_choice) → воспроизведение (typed, cloze, assemble), " +
          "error_fix, check_item (проверка удержания, без подсказок). 409 REVIEW_SESSION_STATE {status}; 409 TASK_NOT_CURRENT — заданий не осталось (finish).",
        security: BEARER,
        params: IdParamsSchema,
        response: { 200: ReviewTaskSchema, ...errorResponses(401, 404, 409, 410, 423) },
      },
    },
    async (req) => {
      const { ro } = await memoryCall(ctx, authOf(req), req);
      const task = taskView(checkTask(ctx, await memory.json("GET", `${rs(req.params.id)}/current`, ro)));
      await remember(req.params.id, task);
      return task;
    },
  );

  app.post(
    "/v1/memory/review-sessions/:id/tasks/:task_id",
    {
      config: user,
      schema: {
        tags: ["memory"],
        summary: "Ответ на задание → результат, когда карточка вернётся (FSRS в memory) и следующее задание",
        description:
          "choice (индекс) | text (≤ 200; детям тоже — сравнение локальное, без ИИ) | order (порядок tiles/options) | known (intro: " +
          "«Знаю это»); intro без полей — «Понятно». Один ответ на запрос (иначе 422 ANSWER_INVALID {field}). Повтор — тот же " +
          "результат. 409 TASK_NOT_CURRENT {current_task_id}. На проверке удержания результат и верный ответ — только в конце блока. " +
          "429 RATE_LIMITED (tg.memory.answer, 300 за 10 минут на ученика). Текст ответа в лог не пишется.",
        security: BEARER,
        params: ReviewTaskParamsSchema,
        body: Type.Optional(ReviewAnswerSchema),
        response: { 200: ReviewTaskResultSchema, ...errorResponses(401, 404, 409, 410, 423) },
      },
    },
    async (req) => {
      const auth = authOf(req);
      const b = req.body ?? {};
      const given = (["choice", "text", "order", "known"] as const).filter((k) => b[k] !== undefined);
      if (given.length > 1) throw answerInvalid(given[1]!);
      await ctx.limiter.enforce("tg.memory.answer", auth.learnerId);
      const { ro } = await memoryCall(ctx, auth, req);
      const { id, task_id: taskId } = req.params;
      const body: C.ReviewAnswer = {
        ...(b.choice !== undefined ? { choice: b.choice } : {}),
        ...(b.text !== undefined ? { text: b.text } : {}),
        ...(b.order !== undefined ? { order: [...b.order] } : {}),
        ...(b.known !== undefined ? { known: b.known } : {}),
      };
      const raw = await memory.json("POST", `${rs(id)}/tasks/${enc(taskId)}`, { ...ro, body });
      const res = expectShape(log, MEMORY, "review_task_result", Type.Object({ ...ReviewTaskResultSchema.properties, next: Type.Unknown() }), raw);
      const next = res.next === null ? null : taskView(checkTask(ctx, res.next, "review_task_result.next"));
      const check = await isCheck(id, taskId);
      if (check && res.correct_answer !== null) {
        log.warn({ upstream: MEMORY, check: "review_task_result.correct_answer", rule: "check_item", upstream_code: "UPSTREAM_BAD_RESPONSE" }, "correct answer on a retention check dropped");
      }
      await remember(id, next);
      const cr = res.check_result;
      return {
        // проверка удержания: результат — только в конце блока (вместе с check_result), верный ответ — только в его итогах
        result: check && !cr ? null : res.result,
        correct_answer: check ? null : res.correct_answer,
        next_review_in_days: res.next_review_in_days,
        requeued: res.requeued,
        check_result: cr
          ? {
              passed: cr.passed,
              correct: cr.correct,
              total: cr.total,
              items: cr.items.map((i) => ({ prompt_en: i.prompt_en, your_answer: i.your_answer, correct_answer: i.correct_answer, correct: i.correct })),
            }
          : null,
        next,
      };
    },
  );

  app.post(
    "/v1/memory/review-sessions/:id/tasks/:task_id/hint",
    {
      config: user,
      schema: {
        tags: ["memory"],
        summary: "Подсказка: first_letter (первая буква) или reveal («Не помню» — ответ показан, оценка again)",
        description: "409 HINTS_NOT_ALLOWED — проверка удержания (без подсказок); 409 TASK_NOT_CURRENT.",
        security: BEARER,
        params: ReviewTaskParamsSchema,
        body: ReviewHintRequestSchema,
        response: { 200: ReviewHintSchema, ...errorResponses(401, 404, 409, 410, 423) },
      },
    },
    async (req) => {
      const { id, task_id: taskId } = req.params;
      if (await isCheck(id, taskId)) throw hintsNotAllowed();
      const { ro } = await memoryCall(ctx, authOf(req), req);
      const res = expectShape(log, MEMORY, "review_hint", ReviewHintSchema, await memory.json("POST", `${rs(id)}/tasks/${enc(taskId)}/hint`, { ...ro, body: { kind: req.body.kind } }));
      return { kind: res.kind, text: res.text };
    },
  );

  app.post(
    "/v1/memory/review-sessions/:id/finish",
    {
      config: user,
      schema: {
        tags: ["memory"],
        summary: "Завершить повторение → итог: повторено, верно, новые, проверки удержания, когда следующее (повтор — тот же итог)",
        description: "Только после последнего задания (иначе 409 TASK_NOT_CURRENT). 409 REVIEW_SESSION_STATE {status}.",
        security: BEARER,
        params: IdParamsSchema,
        response: { 200: ReviewSummarySchema, ...errorResponses(401, 404, 409, 410, 423) },
      },
    },
    async (req) => {
      const { ro } = await memoryCall(ctx, authOf(req), req);
      return expectShape(log, MEMORY, "review_summary", ReviewSummarySchema, await memory.json("POST", `${rs(req.params.id)}/finish`, ro));
    },
  );

  app.post(
    "/v1/memory/review-sessions/:id/cancel",
    {
      config: user,
      schema: {
        tags: ["memory"],
        summary: "Прервать повторение (cancelled; уже данные ответы учтены)",
        description: "409 REVIEW_SESSION_STATE {status}.",
        security: BEARER,
        params: IdParamsSchema,
        response: { 200: ReviewSessionSchema, ...errorResponses(401, 404, 409, 410, 423) },
      },
    },
    async (req) => {
      const { ro } = await memoryCall(ctx, authOf(req), req);
      return reviewSessionView(expectShape(log, MEMORY, "review_session", ReviewSessionDomainSchema, await memory.json("POST", `${rs(req.params.id)}/cancel`, ro)));
    },
  );

  // ---------------------------------------------------------------- спринт 9: наборы слов (К10, AT-112)
  const ws = (id: string) => `/internal/v1/word-sets/${encodeURIComponent(id)}`;
  app.get(
    "/v1/memory/word-sets",
    {
      config: user,
      schema: {
        tags: ["memory"],
        summary: "Наборы слов: части речи и темы по уровням, прогресс набора (новые, учу, повторить, знаю)",
        description: "?category=pos|topic, ?level=A0…B2. Детям — только детские наборы. Набор не по контракту отбрасывается.",
        security: BEARER,
        querystring: WordSetQuerySchema,
        response: { 200: WordSetListSchema, ...errorResponses(401, 410, 423) },
      },
    },
    async (req) => {
      const { ro } = await memoryCall(ctx, authOf(req), req);
      const res = await memory.json<{ items?: unknown }>("GET", "/internal/v1/word-sets", { ...ro, query: { ...ro.query, category: req.query.category, level: req.query.level } });
      if (!res || typeof res !== "object" || !Array.isArray(res.items)) return expectShape(log, MEMORY, "word_sets", WordSetListSchema, res);
      const items = res.items.filter((x): x is C.WordSetProgress => matches(WordSetProgressSchema, x));
      if (items.length < res.items.length) {
        log.warn({ upstream: MEMORY, check: "word_sets", dropped: res.items.length - items.length, upstream_code: "UPSTREAM_BAD_RESPONSE" }, "list items dropped");
      }
      return { items };
    },
  );

  app.get(
    "/v1/memory/word-sets/:id",
    {
      config: user,
      schema: {
        tags: ["memory"],
        summary: "Набор слов: слова с переводом, примером и статусом (новое, учу, повторить, знаю); озвучка — /v1/speech",
        description: "404 WORD_SET_NOT_FOUND — нет, снят с публикации (выученные карточки остаются в словаре) или не для аудитории ученика.",
        security: BEARER,
        params: WordSetParamsSchema,
        response: { 200: WordSetDetailSchema, ...errorResponses(401, 404, 410, 423) },
      },
    },
    async (req) => {
      const { ro } = await memoryCall(ctx, authOf(req), req);
      return expectShape(log, MEMORY, "word_set", WordSetDetailSchema, await memory.json("GET", ws(req.params.id), ro));
    },
  );

  app.post(
    "/v1/memory/word-sets/:id/learn",
    {
      config: user,
      schema: {
        tags: ["memory"],
        summary: "«Учить 5 / 10»: новые слова набора → карточки → знакомство (сессия «Повторения» в режиме learn)",
        description:
          "Idempotency-Key (UUID) обязателен: повтор — та же сессия (200). Задания и итоги — общие маршруты /v1/memory/review-sessions/{id}/…. " +
          "409 NOTHING_NEW {due} — все слова набора уже в словаре (предложить повторение); 409 REVIEW_ACTIVE {session_id} — есть " +
          "незавершённое повторение; 422 CARDS_LIMIT {limit}. 429 RATE_LIMITED (tg.memory.learn, 30 в час на ученика).",
        security: BEARER,
        params: WordSetParamsSchema,
        headers: IdempotencyHeadersSchema,
        body: WordSetLearnRequestSchema,
        response: { 200: ReviewSessionSchema, 201: ReviewSessionSchema, ...errorResponses(401, 404, 409, 410, 423) },
      },
    },
    async (req, reply) => {
      const auth = authOf(req);
      const key = idempotencyKey(req, true)!;
      await ctx.limiter.enforce("tg.memory.learn", auth.learnerId);
      const { ro } = await memoryCall(ctx, auth, req);
      const res = await memory.jsonWithStatus("POST", `${ws(req.params.id)}/learn`, { ...ro, idempotencyKey: key, body: { batch: req.body.batch } });
      return reply.code(res.status === 201 ? 201 : 200).send(reviewSessionView(expectShape(log, MEMORY, "review_session", ReviewSessionDomainSchema, res.body)));
    },
  );

  app.post(
    "/v1/memory/word-sets/:id/words/:word_id/known",
    {
      config: user,
      schema: {
        tags: ["memory"],
        summary: "«Знаю это» по слову набора: карточка со статусом known (не было — создаётся сразу known)",
        description: "404 WORD_SET_NOT_FOUND | WORD_NOT_FOUND; 409 CARD_STATE (заморожена); 422 CARDS_LIMIT {limit}.",
        security: BEARER,
        params: WordSetWordParamsSchema,
        response: { 200: DictionaryCardSchema, ...errorResponses(401, 404, 409, 410, 423) },
      },
    },
    async (req) => {
      const { ro } = await memoryCall(ctx, authOf(req), req);
      const { id, word_id: wordId } = req.params;
      return expectShape(log, MEMORY, "card", DictionaryCardSchema, await memory.json("POST", `${ws(id)}/words/${encodeURIComponent(wordId)}/known`, ro));
    },
  );

  // ---------------------------------------------------------------- перевод по тапу
  app.post(
    "/v1/memory/translate",
    {
      config: user,
      schema: {
        tags: ["memory"],
        summary: "Перевод слова по тапу: словарь курса → перевод ИИ (помечен, проверяется методистом)",
        description:
          "Только слово/выражение из этой опубликованной версии контента (422 WORD_NOT_IN_CONTENT — свободный ввод не переводится); " +
          "404 CONTENT_NOT_FOUND. gloss = null, reason not_available — перевода нет (показать перевод предложения). " +
          "429 RATE_LIMITED (tg.memory.translate, 60 за 10 минут на ученика). Слово в лог не пишется.",
        security: BEARER,
        body: TranslateRequestSchema,
        response: { 200: WordGlossSchema, ...errorResponses(401, 404, 410, 423) },
      },
    },
    async (req) => {
      const auth = authOf(req);
      const b = req.body;
      await ctx.limiter.enforce("tg.memory.translate", auth.learnerId);
      const { ro } = await memoryCall(ctx, auth, req, pairForContent(b.content.kind));
      const contentRef: C.ContentRef = { kind: b.content.kind, key: b.content.key, version: b.content.version, ...(b.content.locator ? { locator: b.content.locator } : {}) };
      const res = await memory.json("POST", "/internal/v1/translate", {
        ...ro,
        body: { content_ref: contentRef, text: b.text.trim() },
        timeoutMs: ctx.config.memoryTranslateTimeoutMs,
      });
      return expectShape(log, MEMORY, "word_gloss", WordGlossSchema, res);
    },
  );
}
