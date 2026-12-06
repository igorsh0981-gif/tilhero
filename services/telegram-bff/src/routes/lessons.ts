/**
 * Спринт 4 — урок 20 минут, практика сценариев и медиа, итоги, оценка и апелляции (bff.ts «Спринт 4»,
 * INTERNAL_API §2.4, §3.3, §7). Сессии ведёт lessons (машина состояний на сервере), оценки — assessment.
 *
 * Субъект внутреннего JWT: lessons — `sub` = аккаунт, claims `lrn` (активный ученик) и `age_band` (возраст аккаунта; в
 * детском профиле не передаётся) — как для catalog (claims внутреннего JWT, ts-common); детский профиль lessons распознаёт сам (`lrn ≠ sub`
 * или детский `age_band`) — защита в глубину. assessment — `sub` = активный ученик (`lrn`, как diagnostics;
 * services/assessment/README.md), те же claims.
 *
 * Дети 6–13 (сегмент kids — content.ts): свободный текст (`text` в ответе на шаг) → 403 KIDS_NOT_ALLOWED в BFF до вызова
 * lessons; в шагах ролевой ситуации `free_text_allowed` для ребёнка всегда false, режим — выбор реплик.
 *
 * Ключи ответов: ответы доменов сверяются со схемами контракта (шаг — по дискриминатору `type`), ответ Mini App
 * собирается явно, поле за полем: у задания нет ключа; верный ответ в итогах — только для заданий, где ученик ошибся;
 * на проверке без подсказок (graded_later) правильность не сообщается — даже если домен её прислал (BFF помнит такие
 * шаги, выданные ученику, в Redis 3 суток) и подсказка недоступна (409 HINTS_NOT_ALLOWED до вызова домена).
 *
 * Логи: без текстов ученика (реплики, ответы, причины апелляций) — тела запросов не пишутся, ключи вычищаются (logging.ts).
 * Коды доменов передаются как есть: 404 LESSON_NOT_AVAILABLE | SESSION_NOT_FOUND | NO_EXERCISES | EVALUATION_NOT_FOUND;
 * 409 SESSION_ACTIVE {session_id, kind, title} | SESSION_STATE {status} | STEP_NOT_CURRENT {current_step_id} |
 * HINTS_NOT_ALLOWED | FREE_TEXT_NOT_ALLOWED | SIMPLER_NOT_AVAILABLE | RETRY_NOT_AVAILABLE | NOTHING_TO_REVIEW |
 * AI_BUSY (steps, simpler: тот же ответ ещё обрабатывается — Mini App повторяет его) |
 * PAIR_NOT_AVAILABLE | APPEAL_EXISTS | APPEAL_WINDOW_CLOSED | APPEAL_NOT_ALLOWED; 422 ANSWER_INVALID {field}; 410 USER_DELETED;
 * 503 CATALOG_UNAVAILABLE (свой код); ответ не по контракту → 503 UPSTREAM_UNAVAILABLE.
 *
 * Спринт 5: сессии kind reading (старт — routes/reading.ts) идут через эти же маршруты: шаг `reading` (ReadingView) —
 * строго по схеме и явной сборкой, `in_dictionary` глоссария — из словаря ученика (memory cards/lookup, сбой — null);
 * вопросы к тексту — шаги `item` с graded_later.
 *
 * Спринт 9 (INTERNAL_API §2, §5): короткий урок — шаги word_intro, tip, part_done и учебные задания (practice: правильность
 * сразу); озвучка задания (`speech_text`) — только у listen_choice, пары — только у match_pairs, подсказка лёгкого режима
 * (`auto_hint`) — только у учебного задания (на проверке без подсказок — никогда). Ребёнку ролевая игра — всегда «варианты
 * сначала». «Слишком сложно» (лимит tg.lessons.too_hard): lessons too-hard → learning-plan level/lower → траектория
 * (`suggested` — следующий урок, если уровень изменился); завершённый урок — через «Сложно» в «Как вам урок?» (lessons
 * difficulty hard). «Как вам урок?» → 204. «Проверить уровень» (лимит tg.lessons.level_check) — сессия kind level_check
 * по общим маршрутам шагов; finish / summary такой сессии — LevelCheckResult.
 */
import { randomUUID } from "node:crypto";
import { Type, type Static } from "@fastify/type-provider-typebox";
import type * as C from "@tilhero/contracts/bff";
import type { ConfirmedError } from "@tilhero/contracts/ai";
import type { Localized } from "@tilhero/contracts/content";
import { AppError } from "@tilhero/ts-common";
import type { FastifyBaseLogger } from "fastify";
import { asAccount, asLearner } from "../account.js";
import { expectShape, matches } from "../check.js";
import type { BffContext } from "../context.js";
import { BEARER, authOf, errorResponses, idempotencyKey, localeOf, type App, type LocaleSource } from "../http.js";
import {
  ActiveSessionSchema,
  AppealListSchema,
  DEFAULT_PAIR,
  DifficultyRequestSchema,
  LessonDifficultySchema,
  LessonPartsListSchema,
  LessonPartsQuerySchema,
  LessonTooHardSchema,
  LevelCheckRequestSchema,
  LevelCheckResultSchema,
  PlanLevelLowerResultSchema,
  SessionSummarySchema,
  TooHardRequestSchema,
  TooHardResultSchema,
  TrajectorySchema,
  AppealRequestSchema,
  AppealSchema,
  ContentIdParamsSchema,
  EvaluationViewSchema,
  HintSchema,
  HistoryQuerySchema,
  IdParamsSchema,
  IdempotencyHeadersSchema,
  LessonCardDetailDomainSchema,
  LessonCardDetailSchema,
  LessonHistoryItemSchema,
  LessonHistoryPageSchema,
  LessonParamsSchema,
  LessonSessionDomainSchema,
  LessonSessionSchema,
  LocaleQuerySchema,
  LessonStepSchema,
  LessonSummaryDomainSchema,
  STEP_SCHEMAS,
  SimplerExplanationSchema,
  StepAnswerSchema,
  StepParamsSchema,
  StepResultDomainSchema,
  StepResultSchema,
} from "../schemas.js";
import type { AccessClaims } from "../tokens.js";
import { upstreamUnavailable, type RawRequest } from "../upstream.js";
import { claimsOf, pageView } from "./content.js";
import { withInDictionary } from "../memoryApi.js";
import { activePair } from "../pairs.js";

const user = { access: "user" } as const;
const LESSONS = "lessons";
const ASSESSMENT = "assessment";
const enc = encodeURIComponent;
/** Сколько BFF помнит шаги проверки без подсказок, выданные ученику (пауза живёт 72 ч). */
const GRADED_TTL_SECONDS = 3 * 24 * 3600;
/** Сколько живёт ключ недоставленного «Объясни проще» (повтор после таймаута — тот же ответ lessons, без нового ИИ). */
export const SIMPLER_KEY_TTL_SECONDS = 15 * 60;
const GET_OR_SET = "local v = redis.call('GET', KEYS[1]) if v then return v end redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[2]) return ARGV[1]";
const DEL_IF_SAME = "if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('DEL', KEYS[1]) end return 0";

export const kidsFreeText = () =>
  new AppError(403, "KIDS_NOT_ALLOWED", "В детском профиле ответ выбирается из готовых вариантов");
const hintsNotAllowed = () => new AppError(409, "HINTS_NOT_ALLOWED", "На проверке без подсказок подсказки недоступны");
const answerInvalid = (field: string) => new AppError(422, "ANSWER_INVALID", "Один ответ на шаг: вариант, реплика или текст", { field });

const loc = (x: Localized): Localized => ({ ru: x.ru, uz: x.uz });
/** Спринт 10: поле, которого нет в ответе lessons, не добавляется — английский ответ прежний, байт в байт (поля
 *  китайского приходят только у занятий пары с изучаемым zh). */
const opt = <K extends string, V>(k: K, v: V | undefined): { [P in K]?: V } => (v === undefined ? {} : ({ [k]: v } as { [P in K]?: V }));
const optList = <K extends string>(k: K, v: string[] | null | undefined): { [P in K]?: string[] | null } => opt(k, v === undefined ? undefined : v === null ? null : [...v]);

export { localeOf } from "../http.js";

// ---------------------------------------------------------------- проверка и сборка ответов

/** Поля задания спринта 9: у lessons до спринта 9 их нет (окно выкладки) — itemView подставляет null / false. */
type Item9 = "speech_text" | "pairs" | "easy" | "auto_hint" | "practice";
export type DomainStepItem = Omit<C.StepItem, Item9> & Partial<Pick<C.StepItem, Item9>>;
type ItemStep = Extract<C.LessonStep, { type: "item" }>;
type RoleplayStep = Extract<C.LessonStep, { type: "roleplay" }>;
/** Шаг от lessons: у задания поля спринта 9 и у ролевой игры `choices_first` необязательны (lessons до спринта 9). */
export type DomainLessonStep =
  | Exclude<C.LessonStep, ItemStep | RoleplayStep>
  | (Omit<ItemStep, "item"> & { item: DomainStepItem })
  | (Omit<RoleplayStep, "choices_first"> & Partial<Pick<RoleplayStep, "choices_first">>);

/** Шаг урока из ответа lessons: схема — по дискриминатору `type`; неизвестный тип или поле не по контракту → 503. */
export function checkStep(log: FastifyBaseLogger, raw: unknown, what = "lesson_step"): DomainLessonStep {
  const type = raw && typeof raw === "object" ? (raw as { type?: unknown }).type : undefined;
  if (typeof type !== "string" || !Object.hasOwn(STEP_SCHEMAS, type)) {
    log.warn({ upstream: LESSONS, check: what, path: "/type", rule: "discriminator", upstream_code: "UPSTREAM_BAD_RESPONSE" }, "domain response does not match the contract");
    throw upstreamUnavailable(LESSONS);
  }
  return expectShape(log, LESSONS, `${what}.${type}`, STEP_SCHEMAS[type as keyof typeof STEP_SCHEMAS], raw) as DomainLessonStep;
}

/**
 * Шаг для Mini App — только поля контракта, явно: ключ ответа задания (`answer`, `correct_index` и т. п. домена)
 * не может попасть к ученику ни при каком сбое. Ребёнку — без свободного текста; на проверке без подсказок — без подсказки.
 * Спринт 9: у lessons до спринта 9 нет полей короткого урока — шаг собирается с прежним поведением (не учебное задание,
 * без лёгкого режима, `choices_first` false).
 */
export function stepView(s: DomainLessonStep, kids: boolean): C.LessonStep {
  const base = { step_id: s.step_id, stage: s.stage, position: s.position, stage_total: s.stage_total };
  const examples = (xs: Array<{ en: string; gloss: Localized; pinyin?: string | null }>) => xs.map((e) => ({ en: e.en, gloss: loc(e.gloss), ...opt("pinyin", e.pinyin) }));
  switch (s.type) {
    case "notice":
      return { ...base, type: "notice", text: loc(s.text) };
    case "explanation":
      return {
        ...base,
        type: "explanation",
        instructions: loc(s.instructions),
        examples: s.examples.map((e) => ({ en: e.en, gloss: loc(e.gloss) })),
        key_words: s.key_words.map((k) => ({ en: k.en, gloss: loc(k.gloss), example_en: k.example_en })),
        can_simplify: s.can_simplify,
      };
    case "item":
      return { ...base, type: "item", item: itemView(s.item, s.graded_later), hint_available: s.graded_later ? false : s.hint_available, hints_used: s.hints_used, graded_later: s.graded_later };
    case "roleplay":
      return {
        ...base,
        type: "roleplay",
        node_id: s.node_id,
        character: { id: s.character.id, name: s.character.name, role: loc(s.character.role), voice: s.character.voice },
        line_en: s.line_en,
        gloss: loc(s.gloss),
        choices: s.choices.map((c) => ({ choice_id: c.choice_id, text_en: c.text_en, ...opt("text_pinyin", c.text_pinyin) })),
        free_text_allowed: kids ? false : s.free_text_allowed,
        hint_available: s.hint_available,
        hints_used: s.hints_used,
        history: s.history.map((h) => ({ turn_id: h.turn_id, speaker: h.speaker, text_en: h.text_en, character_id: h.character_id, ...opt("text_pinyin", h.text_pinyin) })),
        unclear_attempts: s.unclear_attempts,
        // спринт 9 (К5): ребёнку — всегда варианты (свободного ответа нет); lessons до спринта 9 — false
        choices_first: kids ? true : (s.choices_first ?? false),
        // спринт 10 (китайский): язык и пиньинь реплики
        ...opt("lang", s.lang),
        ...opt("line_pinyin", s.line_pinyin),
      };
    case "roleplay_end":
      return { ...base, type: "roleplay_end", outcome: s.outcome, summary: loc(s.summary), can_retry: s.can_retry };
    case "listen":
      return {
        ...base,
        type: "listen",
        asset_id: s.asset_id,
        title: loc(s.title),
        has_audio: s.has_audio,
        transcript: s.transcript ? s.transcript.map((t) => ({ speaker: t.speaker, text_en: t.text_en, gloss: t.gloss ? loc(t.gloss) : null })) : null,
        voices: { ...s.voices },
        can_listen: s.can_listen,
      };
    case "open_answer":
      return { ...base, type: "open_answer", prompt: loc(s.prompt), max_length: s.max_length };
    case "reading":
      return { ...base, type: "reading", reading: readingView(s.reading) };
    case "word_intro":
      return {
        ...base,
        type: "word_intro",
        group: s.group,
        groups: s.groups,
        words: s.words.map((w) => ({
          word_id: w.word_id,
          en: w.en,
          gloss: loc(w.gloss),
          example_en: w.example_en,
          example_gloss: w.example_gloss ? loc(w.example_gloss) : null,
          speech_text: w.speech_text,
          // спринт 10 (китайский): пиньинь, иероглифы для «Как пишется»
          ...opt("pinyin", w.pinyin),
          ...opt("example_pinyin", w.example_pinyin),
          ...opt("strokes", w.strokes ? [...w.strokes] : undefined),
        })),
        ...opt("lang", s.lang),
      };
    case "tip":
      return { ...base, type: "tip", text: loc(s.text), examples: examples(s.examples), can_simplify: s.can_simplify, ...opt("lang", s.lang) };
    case "part_done":
      return { ...base, type: "part_done", part: s.part, part_index: s.part_index, parts_total: s.parts_total, next_part: s.next_part, correct: s.correct, total: s.total };
    case "done":
      return { ...base, type: "done" };
  }
}

/**
 * Задание шага — только поля контракта. Спринт 9: озвучка — только у «послушай и выбери» (у остальных она подсказала бы
 * ответ), пары — только у «соедините пары», подсказка лёгкого режима — только у учебного задания; на проверке без
 * подсказок (graded_later) её нет никогда, даже если домен прислал.
 * Спринт 10: озвучка — и у «тон на слух» (tone_choice: звучит слово, варианты — пиньинь); язык и пиньинь задания —
 * как прислал lessons (у английского полей нет).
 */
/** Задания, у которых озвучка — сам стимул: «послушай и выбери» (спринт 9), «тон на слух» (спринт 10). */
const SPEECH_ITEMS: ReadonlySet<C.StepItemType> = new Set(["listen_choice", "tone_choice"]);

export function itemView(i: DomainStepItem, graded: boolean): C.StepItem {
  // lessons до спринта 9 (окно выкладки): полей нет — не учебное задание, без озвучки, пар и лёгкого режима
  const practice = !graded && (i.practice ?? false);
  return {
    item_id: i.item_id,
    item_type: i.item_type,
    instruction: loc(i.instruction),
    prompt_en: i.prompt_en,
    options: [...i.options],
    speech_text: SPEECH_ITEMS.has(i.item_type) ? (i.speech_text ?? null) : null,
    pairs: i.item_type === "match_pairs" && i.pairs ? { left: [...i.pairs.left], right: [...i.pairs.right], ...optList("left_pinyin", i.pairs.left_pinyin) } : null,
    easy: practice && (i.easy ?? false),
    auto_hint: practice && i.auto_hint ? loc(i.auto_hint) : null,
    practice,
    ...opt("lang", i.lang),
    ...opt("prompt_pinyin", i.prompt_pinyin),
    ...optList("options_pinyin", i.options_pinyin),
  };
}

/** Текст для чтения (спринт 5) — только поля контракта: вопросов и ответов в нём нет по построению. */
export function readingView(r: C.ReadingView): C.ReadingView {
  return {
    reading_id: r.reading_id,
    version: r.version,
    title: loc(r.title),
    level: r.level,
    voice: r.voice,
    paragraphs: r.paragraphs.map((p) => ({ p_id: p.p_id, sentences: p.sentences.map((x) => ({ s_id: x.s_id, text_en: x.text_en, gloss: loc(x.gloss) })) })),
    glossary: r.glossary.map((g) => ({ en: g.en, gloss: loc(g.gloss), note: g.note ? loc(g.note) : null, in_dictionary: g.in_dictionary ?? null })),
    questions_count: r.questions_count,
    question_types: [...r.question_types],
    est_minutes: r.est_minutes,
  };
}

/** Вызов lessons от имени ученика: sub = аккаунт, claims lrn и age_band; kids — детская аудитория (сегмент BFF).
 *  Query для lessons (services/lessons/README.md): `audience` — подсказка BFF (детский профиль lessons не понижает),
 *  `locale` — язык ученика (варианты проверки понимания, объяснение ИИ). Спринт 10: `pair` — пара вызова (`pair_id`:
 *  карточка и старт урока, сценария, медиа и чтения, «Проверить уровень»); у вызовов по id сессии пары нет. */
export async function lessonsCall(ctx: BffContext, auth: AccessClaims, req?: LocaleSource, pair?: string): Promise<{ kids: boolean; ro: RawRequest }> {
  const seg = await ctx.audience.segment(ctx, auth);
  return {
    kids: seg.audience === "kids",
    ro: {
      subject: asAccount(auth),
      claims: claimsOf(auth, seg.accountAgeBand),
      ...(req ? { query: { audience: seg.audience, locale: localeOf(req), ...(pair ? { pair_id: pair } : {}) } } : {}),
    },
  };
}

/** Сессия домена lessons: поля пэйвола спринта 8 (ai_locked, ai_minutes_left) приходят от lessons после потока C —
 *  до этого их нет, ответ Mini App — null. Спринт 9 (окно выкладки): format, part, easy_mode, level_band у lessons до
 *  спринта 9 нет — ответ Mini App: classic, null, false, null. */
type Session89 = "ai_locked" | "ai_minutes_left" | "format" | "part" | "easy_mode" | "level_band";
export type DomainLessonSession = Omit<C.LessonSession, Session89> & Partial<Pick<C.LessonSession, Session89>>;

export function sessionView(s: DomainLessonSession, kids: boolean): C.LessonSession {
  return {
    session_id: s.session_id,
    kind: s.kind,
    title: loc(s.title),
    lesson_id: s.lesson_id,
    scenario_id: s.scenario_id,
    asset_id: s.asset_id,
    status: s.status,
    stage: s.stage,
    stages: s.stages.map((x) => ({ type: x.type, status: x.status })),
    // дети — всегда выбор реплик (решение владельца)
    ai_mode: kids ? "choices" : s.ai_mode,
    ai_degraded: s.ai_degraded,
    started_at: s.started_at,
    paused_at: s.paused_at,
    finished_at: s.finished_at,
    expires_at: s.expires_at,
    minutes: s.minutes,
    ai_locked: s.ai_locked ? { reason: s.ai_locked.reason } : null,
    ai_minutes_left: s.ai_minutes_left ?? null,
    // спринт 9 (lessons до спринта 9 — прежний урок: classic, без частей и лёгкого режима)
    format: s.format ?? "classic",
    part: s.part ? { code: s.part.code, index: s.part.index, total: s.part.total } : null,
    easy_mode: s.easy_mode ?? false,
    level_band: s.level_band ?? null,
    // спринт 10: изучаемый язык занятия (у английского поля нет)
    ...opt("lang", s.lang),
  };
}

/** «Проверка уровня» — итог: ошибки с верным ответом (только после завершения — их и отдаёт lessons). */
export function levelCheckView(r: C.LevelCheckResult): C.LevelCheckResult {
  return {
    session_id: r.session_id,
    band: r.band,
    correct: r.correct,
    total: r.total,
    passed: r.passed,
    mistakes: r.mistakes.map((m) => ({ item_id: m.item_id, prompt_en: m.prompt_en, your_answer: m.your_answer, correct_answer: m.correct_answer, ...opt("prompt_pinyin", m.prompt_pinyin) })),
    next_attempt_at: r.next_attempt_at,
  };
}

/** Карточка урока (LessonCard) — только её поля (из next траектории: без причин и объяснения). */
export function lessonCardView(c: C.LessonCard): C.LessonCard {
  return {
    lesson_id: c.lesson_id,
    module_id: c.module_id,
    title: loc(c.title),
    goal: loc(c.goal),
    level: c.level,
    kind: c.kind,
    duration_min: c.duration_min,
    primary_skill_id: c.primary_skill_id,
    scenario_id: c.scenario_id,
    stages: c.stages.map((x) => ({ type: x.type, minutes: x.minutes })),
  };
}

export function appealView(a: C.Appeal): C.Appeal {
  return {
    appeal_id: a.appeal_id,
    evaluation_id: a.evaluation_id,
    status: a.status,
    reason: a.reason,
    decision_note: a.decision_note,
    new_evaluation_id: a.new_evaluation_id,
    created_at: a.created_at,
    decided_at: a.decided_at,
  };
}

const SEVERITY_RANK: Record<ConfirmedError["severity"], number> = { high: 0, medium: 1, low: 2 };

/**
 * Оценка для ученика: верный ответ — только для заданий, где ученик ошибся (у верных он не нужен и не показывается);
 * ключевые ошибки — 1–3 с наибольшей severity (порядок домена при равной).
 */
export function evaluationView(e: C.EvaluationView): C.EvaluationView {
  const errors = e.key_errors
    .map((x, i) => ({ x, i }))
    .sort((a, b) => SEVERITY_RANK[a.x.severity] - SEVERITY_RANK[b.x.severity] || a.i - b.i)
    .slice(0, 3)
    .map(({ x }) => ({ turn_id: x.turn_id, evidence: x.evidence, correction: x.correction, error_code: x.error_code, severity: x.severity }));
  return {
    evaluation_id: e.evaluation_id,
    status: e.status,
    passed: e.passed,
    task_completed: e.task_completed,
    scores: e.scores.map((s) => ({ code: s.code, title: loc(s.title), score: s.score })),
    key_errors: errors,
    items: e.items.map((i) => ({
      item_id: i.item_id,
      prompt_en: i.prompt_en,
      your_answer: i.your_answer,
      correct: i.correct,
      hinted: i.hinted,
      correct_answer: i.correct ? null : i.correct_answer,
    })),
    practice_only: e.practice_only,
    rubric_version: e.rubric_version,
    evaluator: e.evaluator ? { model_id: e.evaluator.model_id, prompt_version: e.evaluator.prompt_version } : null,
    superseded_by: e.superseded_by,
    appeal: e.appeal ? appealView(e.appeal) : null,
    created_at: e.created_at,
  };
}

export function summaryView(s: C.LessonSummary): C.LessonSummary {
  return {
    session_id: s.session_id,
    kind: s.kind,
    title: loc(s.title),
    status: s.status,
    outcome: s.outcome,
    minutes: s.minutes,
    evaluation: s.evaluation ? evaluationView(s.evaluation) : null,
    skills: s.skills.map((x) => ({ skill_id: x.skill_id, title: loc(x.title), from: x.from, to: x.to })),
    key_words: s.key_words.map((k) => ({ en: k.en, gloss: loc(k.gloss), ...opt("pinyin", k.pinyin) })),
    next_lesson: s.next_lesson ? lessonCardView(s.next_lesson) : null,
    can_review: s.can_review,
    check: s.check ? checkView(s.check) : null,
  };
}

/** Итоги от lessons: check — спринт 11 · поток R (lessons до выкладки поля не присылает — null). */
const summaryOfLesson = (d: Static<typeof LessonSummaryDomainSchema>): C.LessonSummary => summaryView({ ...d, check: d.check ?? null });

/** Спринт 11 · поток R: «Проверка урока» — только поля контракта; у верного задания нет верного ответа и типа ошибки. */
export function checkView(c: C.LessonCheck): C.LessonCheck {
  const items = c.items.map((i) => ({
    item_id: i.item_id,
    prompt_en: i.prompt_en,
    instruction: loc(i.instruction),
    your_answer: i.your_answer,
    correct: i.correct,
    hinted: i.hinted,
    correct_answer: i.correct ? null : i.correct_answer,
    error_type: i.correct ? null : i.error_type,
  }));
  const correct = items.filter((i) => i.correct).length;
  return {
    mode: c.mode,
    total: items.length,
    correct,
    rule: c.rule ? loc(c.rule) : null,
    items,
    can_fix: c.can_fix && correct < items.length,
    ...opt("lang", c.lang),
  };
}

// ---------------------------------------------------------------- маршруты

export function lessonsRoutes(app: App, ctx: BffContext): void {
  const { lessons, assessment } = ctx.domains;
  const log = ctx.log;
  const sess = (id: string) => `/internal/v1/sessions/${id.toLowerCase()}`;

  const asLearnerOf = (auth: AccessClaims, req?: LocaleSource) => lessonsCall(ctx, auth, req);
  /** Шаг reading (спринт 5): in_dictionary глоссария — из словаря ученика (memory cards/lookup; сбой — null). */
  const enrich = async (auth: AccessClaims, step: C.LessonStep): Promise<C.LessonStep> =>
    step.type === "reading" ? { ...step, reading: await withInDictionary(ctx, auth, step.reading) } : step;
  /** assessment: sub = активный ученик (lrn), claims те же. */
  const asLearnerOfAssessment = async (auth: AccessClaims): Promise<RawRequest> => {
    const seg = await ctx.audience.segment(ctx, auth);
    return { subject: asLearner(auth), claims: claimsOf(auth, seg.accountAgeBand) };
  };

  /** Шаги проверки без подсказок, выданные ученику: правильность и подсказки по ним не отдаются никогда. */
  const gradedKey = (sessionId: string, stepId: string) => `${ctx.config.redisKeyPrefix}lsn:graded:${sessionId.toLowerCase()}:${stepId}`;
  const remember = async (sessionId: string, step: C.LessonStep): Promise<void> => {
    if (step.type === "item" && step.graded_later) await ctx.store(() => ctx.redis.set(gradedKey(sessionId, step.step_id), "1", "EX", GRADED_TTL_SECONDS));
  };
  const isGraded = async (sessionId: string, stepId: string): Promise<boolean> =>
    (await ctx.store(() => ctx.redis.exists(gradedKey(sessionId, stepId)))) === 1;

  const sessionOf = (raw: unknown, kids: boolean, what = "lesson_session") => sessionView(expectShape(log, LESSONS, what, LessonSessionDomainSchema, raw), kids);
  /** Итоги сессии (спринт 9): у «Проверки уровня» — LevelCheckResult (в нём нет kind), у остальных — LessonSummary. */
  const summaryOf = (raw: unknown): C.LessonSummary | C.LevelCheckResult =>
    raw && typeof raw === "object" && !("kind" in raw) && "band" in raw
      ? levelCheckView(expectShape(log, LESSONS, "level_check_result", LevelCheckResultSchema, raw))
      : summaryOfLesson(expectShape(log, LESSONS, "lesson_summary", LessonSummaryDomainSchema, raw));

  /**
   * Спринт 9 (бэклог QA спринта 4): ключ идемпотентности «Объясни проще» для lessons. Нажатие получает новый ключ; если
   * ответ до ученика не дошёл (таймаут BFF, сбой, AI_BUSY), ключ живёт SIMPLER_KEY_TTL_SECONDS, и следующее нажатие
   * повторяет тот же запрос — lessons отдаёт сохранённое объяснение, а не делает новый платный вызов ИИ. Доставленный
   * ответ ключ снимает (следующее нажатие — новое объяснение). Redis недоступен — ключ разовый (как до спринта 9).
   */
  const simplerKey = async (auth: AccessClaims, sessionId: string): Promise<{ key: string; done(): Promise<void> }> => {
    const k = `${ctx.config.redisKeyPrefix}lsn:simpler:${auth.learnerId}:${sessionId.toLowerCase()}`;
    const fresh = randomUUID();
    try {
      // ждущий ключ (ответ не доставлен) или новый — атомарно
      const key = String(await ctx.redis.eval(GET_OR_SET, 1, k, fresh, SIMPLER_KEY_TTL_SECONDS));
      return {
        key,
        async done() {
          try {
            // снимаем только свой ключ: параллельное нажатие могло уже начать новый
            await ctx.redis.eval(DEL_IF_SAME, 1, k, key);
          } catch (err) {
            log.warn({ err_name: (err as Error)?.name, check: "simpler_key" }, "simpler idempotency key not released");
          }
        },
      };
    } catch (err) {
      log.warn({ err_name: (err as Error)?.name, check: "simpler_key" }, "simpler idempotency key store unavailable");
      return { key: fresh, done: async () => undefined };
    }
  };

  // ---------------------------------------------------------------- карточка урока (APP-LESS-01, AT-39)
  app.get(
    "/v1/lessons/:lesson_id",
    {
      config: user,
      schema: {
        tags: ["lessons"],
        summary: "Карточка урока: тема, цель, уровень, длительность, навык, 5 этапов с минутами, формат ролевой ситуации",
        description:
          "Опубликованная версия урока курса пары. Награды не показываются (спринт 6). Детям roleplay_mode — всегда «выбор реплик». " +
          "404 LESSON_NOT_AVAILABLE — не опубликован или не для аудитории ученика.",
        security: BEARER,
        params: LessonParamsSchema,
        response: { 200: LessonCardDetailSchema, ...errorResponses(401, 404, 409, 410, 423) },
      },
    },
    async (req) => {
      const auth = authOf(req);
      const { kids, ro } = await lessonsCall(ctx, auth, req, await activePair(ctx, auth, req));
      const res = await lessons.json("GET", `/internal/v1/lessons/${enc(req.params.lesson_id)}/card`, ro);
      const c = expectShape(log, LESSONS, "lesson_card", LessonCardDetailDomainSchema, res);
      // спринт 9: частей нет (lessons до спринта 9, LESSON_FORMAT=classic) — parts [], Mini App показывает этапы урока
      return { ...c, roleplay_mode: kids && c.roleplay_mode ? "choices" : c.roleplay_mode, format: "micro" as const, parts: c.parts ?? [] };
    },
  );

  // ---------------------------------------------------------------- старт сессий (AT-39, AT-48)
  const startDescription =
    "Idempotency-Key (UUID) обязателен: повтор с тем же ключом — та же сессия. 409 SESSION_ACTIVE {session_id, kind, title} — есть " +
    "незавершённая сессия (продолжить или отменить); 409 PAIR_NOT_AVAILABLE.";
  /** Спринт 10: пара старта — активная (урок, сценарий); медиа — только английский (ru-en). */
  const start = (url: string, summary: string, notFound: string, path: (id: string) => string, params: typeof LessonParamsSchema | typeof ContentIdParamsSchema, english = false) =>
    app.post(
      url,
      {
        config: user,
        schema: {
          tags: ["lessons"],
          summary,
          description: `${startDescription} ${notFound}`,
          security: BEARER,
          params,
          headers: IdempotencyHeadersSchema,
          response: { 201: LessonSessionSchema, ...errorResponses(401, 404, 409, 410, 423) },
        },
      },
      async (req, reply) => {
        const auth = authOf(req);
        const key = idempotencyKey(req, true)!;
        const { kids, ro } = await lessonsCall(ctx, auth, req, english ? DEFAULT_PAIR : await activePair(ctx, auth, req));
        const p = req.params as { lesson_id?: string; id?: string };
        const res = await lessons.json("POST", path(enc(p.lesson_id ?? p.id ?? "")), { ...ro, idempotencyKey: key });
        return reply.code(201).send(sessionOf(res, kids));
      },
    );
  start("/v1/lessons/:lesson_id/sessions", "Начать урок из плана (сессия kind lesson)", "404 LESSON_NOT_AVAILABLE.", (id) => `/internal/v1/lessons/${id}/sessions`, LessonParamsSchema);
  start(
    "/v1/scenarios/:id/sessions",
    "«Разыграть» сценарий из «Практики» (сессия kind scenario: ролевая ситуация → оценка по рубрике сценария)",
    "404 SCENARIO_NOT_FOUND — нет, не опубликован или не для аудитории ученика (детям — только детские, выбором реплик). " +
      "Спринт 10: 409 SCENARIO_PAIR_MISMATCH {scenario_pair_id, pair_id} — сценарий другого языка (не активной пары).",
    (id) => `/internal/v1/scenarios/${id}/sessions`,
    ContentIdParamsSchema,
  );
  start(
    "/v1/media/:id/sessions",
    "Упражнения к медиа (сессия kind media: прослушивание → упражнения → оценка закрытых заданий)",
    "404 MEDIA_NOT_AVAILABLE | NO_EXERCISES — нет опубликованных упражнений.",
    (id) => `/internal/v1/media/${id}/sessions`,
    ContentIdParamsSchema,
    true,
  );

  // ---------------------------------------------------------------- сессия
  app.get(
    "/v1/sessions/active",
    {
      config: user,
      schema: {
        tags: ["lessons"],
        summary: "Незавершённая сессия ученика (ready | in_progress | paused) или null — «Продолжить урок»",
        security: BEARER,
        response: { 200: ActiveSessionSchema, ...errorResponses(401, 410, 423) },
      },
    },
    async (req) => {
      const { kids, ro } = await asLearnerOf(authOf(req));
      const res = expectShape(log, LESSONS, "active_session", Type.Object({ session: Type.Union([Type.Object({}), Type.Null()]) }), await lessons.json("GET", "/internal/v1/sessions/active", ro));
      return { session: res.session ? sessionOf(res.session, kids, "active_session.session") : null };
    },
  );

  app.get(
    "/v1/sessions",
    {
      config: user,
      schema: {
        tags: ["lessons"],
        summary: "История сессий ученика (уроки, сценарии, медиа, повторения, чтение), новые первыми",
        description: "?kind=lesson|scenario|media|review|reading, ?cursor=, ?limit= (1–50). Элемент не по контракту отбрасывается.",
        security: BEARER,
        querystring: HistoryQuerySchema,
        response: { 200: LessonHistoryPageSchema, ...errorResponses(401, 410, 423) },
      },
    },
    async (req) => {
      const { ro } = await asLearnerOf(authOf(req));
      const q = req.query;
      const res = await lessons.json("GET", "/internal/v1/sessions", { ...ro, query: { kind: q.kind, cursor: q.cursor, limit: q.limit ?? 20 } });
      return pageView(ctx, LESSONS, "sessions", LessonHistoryItemSchema, res);
    },
  );

  app.get(
    "/v1/sessions/:id",
    {
      config: user,
      schema: {
        tags: ["lessons"],
        summary: "Сессия: статус, этапы, режим ролевой ситуации, упрощённый режим (ИИ недоступен), срок паузы",
        description: "404 SESSION_NOT_FOUND — нет или чужая (неотличимо).",
        security: BEARER,
        params: IdParamsSchema,
        response: { 200: LessonSessionSchema, ...errorResponses(401, 404, 410, 423) },
      },
    },
    async (req) => {
      const { kids, ro } = await asLearnerOf(authOf(req));
      return sessionOf(await lessons.json("GET", sess(req.params.id), ro), kids);
    },
  );

  for (const action of ["pause", "resume", "cancel"] as const) {
    app.post(
      `/v1/sessions/:id/${action}`,
      {
        config: user,
        schema: {
          tags: ["lessons"],
          summary:
            action === "pause"
              ? "Пауза урока (время паузы не идёт в длительность; > 72 ч — отмена)"
              : action === "resume"
                ? "Продолжить урок после паузы (запрос текущего шага продолжает и сам)"
                : "Отменить урок (cancelled; итогов и оценки нет)",
          description: "409 SESSION_STATE {status} — переход недопустим в этом статусе; 404 SESSION_NOT_FOUND.",
          security: BEARER,
          params: IdParamsSchema,
          response: { 200: LessonSessionSchema, ...errorResponses(401, 404, 409, 410, 423) },
        },
      },
      async (req) => {
        const { kids, ro } = await asLearnerOf(authOf(req));
        return sessionOf(await lessons.json("POST", `${sess(req.params.id)}/${action}`, ro), kids);
      },
    );
  }

  // ---------------------------------------------------------------- шаги (AT-40, AT-42, AT-43)
  app.get(
    "/v1/sessions/:id/current",
    {
      config: user,
      schema: {
        tags: ["lessons"],
        summary: "Текущий шаг урока (первый запрос начинает урок, после паузы — продолжает с того же шага)",
        description:
          "Шаг — по типу: notice, explanation, item, roleplay, roleplay_end, listen, open_answer, reading (спринт 5: текст для чтения; " +
          "in_dictionary глоссария — из словаря ученика), done. Ключей ответов нет. 409 SESSION_STATE.",
        security: BEARER,
        params: IdParamsSchema,
        response: { 200: LessonStepSchema, ...errorResponses(401, 404, 409, 410, 423) },
      },
    },
    async (req) => {
      const auth = authOf(req);
      const { kids, ro } = await asLearnerOf(auth, req);
      const step = stepView(checkStep(log, await lessons.json("GET", `${sess(req.params.id)}/current`, ro)), kids);
      await remember(req.params.id, step);
      return enrich(auth, step);
    },
  );

  app.post(
    "/v1/sessions/:id/steps/:step_id",
    {
      config: user,
      schema: {
        tags: ["lessons"],
        summary: "Ответ на шаг → результат и следующий шаг (повтор того же ответа — тот же результат)",
        description:
          "roleplay: choice_id или text (≤ 500, только при free_text_allowed; детский профиль — 403 KIDS_NOT_ALLOWED до вызова lessons); " +
          "item: answer (индекс | слова/реплики по порядку | строка пропуска) или dont_know; спринт 9: match_pairs — pairs (все пары, " +
          "[индекс left, индекс right]); остальные шаги — {} («Дальше»; word_intro, tip, part_done — тоже). " +
          "Один ответ на запрос (иначе 422 ANSWER_INVALID). На проверке без подсказок feedback = null. 409 STEP_NOT_CURRENT {current_step_id}.",
        security: BEARER,
        params: StepParamsSchema,
        body: Type.Optional(StepAnswerSchema),
        response: { 200: StepResultSchema, ...errorResponses(400, 401, 403, 404, 409, 410, 423) },
      },
    },
    async (req) => {
      const auth = authOf(req);
      const b = req.body ?? {};
      const { kids, ro } = await asLearnerOf(auth, req);
      if (b.text !== undefined && kids) throw kidsFreeText();
      const given = [b.answer !== undefined && b.answer !== null, b.choice_id !== undefined, b.text !== undefined, b.pairs !== undefined].filter(Boolean).length;
      if (given > 1) throw answerInvalid(b.pairs !== undefined ? "pairs" : "answer");
      if (b.dont_know && given > 0) throw answerInvalid("dont_know");
      const { id, step_id: stepId } = req.params;
      const body: C.StepAnswer = {
        ...(b.answer !== undefined ? { answer: b.answer } : {}),
        ...(b.dont_know !== undefined ? { dont_know: b.dont_know } : {}),
        ...(b.choice_id !== undefined ? { choice_id: b.choice_id } : {}),
        ...(b.text !== undefined ? { text: b.text.trim() } : {}),
        // спринт 9: «Соедините пары» — все пары сразу (индексы left → right)
        ...(b.pairs !== undefined ? { pairs: b.pairs.map(([l, r]): [number, number] => [l, r]) } : {}),
      };
      const res = expectShape(log, LESSONS, "step_result", StepResultDomainSchema, await lessons.json("POST", `${sess(id)}/steps/${stepId}`, { ...ro, body }));
      const next = await enrich(auth, stepView(checkStep(log, res.next, "step_result.next"), kids));
      const graded = await isGraded(id, stepId);
      if (graded && res.feedback) {
        log.warn({ upstream: LESSONS, check: "step_result.feedback", rule: "graded_later", upstream_code: "UPSTREAM_BAD_RESPONSE" }, "feedback on a graded step dropped");
      }
      await remember(id, next);
      return {
        accepted: res.accepted,
        feedback: graded || !res.feedback ? null : { correct: res.feedback.correct, correct_answer: res.feedback.correct_answer },
        reply: res.reply
          ? { character_id: res.reply.character_id, text_en: res.reply.text_en, gloss: res.reply.gloss ? loc(res.reply.gloss) : null, clarification: res.reply.clarification, ...opt("text_pinyin", res.reply.text_pinyin) }
          : null,
        next,
      };
    },
  );

  app.post(
    "/v1/sessions/:id/steps/:step_id/hint",
    {
      config: user,
      schema: {
        tags: ["lessons"],
        summary: "Подсказка к шагу (отмечается и учитывается в оценке самостоятельности)",
        description: "409 HINTS_NOT_ALLOWED — проверка без подсказок; 409 STEP_NOT_CURRENT.",
        security: BEARER,
        params: StepParamsSchema,
        response: { 200: HintSchema, ...errorResponses(401, 404, 409, 410, 423) },
      },
    },
    async (req) => {
      const { ro } = await asLearnerOf(authOf(req));
      const { id, step_id: stepId } = req.params;
      if (await isGraded(id, stepId)) throw hintsNotAllowed();
      const res = expectShape(log, LESSONS, "hint", HintSchema, await lessons.json("POST", `${sess(id)}/steps/${stepId}/hint`, ro));
      return { hint: loc(res.hint) };
    },
  );

  app.post(
    "/v1/sessions/:id/simpler",
    {
      config: user,
      schema: {
        tags: ["lessons"],
        summary: "«Объясни проще»: объяснение ИИ на языке ученика или следующий пример урока (позиция урока не меняется)",
        description:
          "?locale=ru|uz — язык объяснения (по умолчанию — Accept-Language). 409 SIMPLER_NOT_AVAILABLE — не этап объяснения. " +
          "Повтор после сбоя (таймаут, 503, AI_BUSY) отдаёт то же объяснение без нового вызова ИИ: Idempotency-Key — свой " +
          "(необязателен) или ключ BFF, который живёт, пока ответ не доставлен (спринт 9).",
        security: BEARER,
        params: IdParamsSchema,
        querystring: LocaleQuerySchema,
        headers: IdempotencyHeadersSchema,
        response: { 200: SimplerExplanationSchema, ...errorResponses(401, 404, 409, 410, 423) },
      },
    },
    async (req) => {
      const auth = authOf(req);
      const { ro } = await asLearnerOf(auth, req);
      // Idempotency-Key: свой у клиента (необязателен) или ключ BFF, который переживает сбой ответа (см. simplerKey)
      const own = idempotencyKey(req, false);
      const pending = own ? null : await simplerKey(auth, req.params.id);
      const key = own ?? pending!.key;
      let raw: unknown;
      try {
        raw = await lessons.json("POST", `${sess(req.params.id)}/simpler`, { ...ro, idempotencyKey: key });
      } catch (err) {
        // ответ не получен (таймаут, сбой) или ИИ ещё думает (AI_BUSY) — ключ остаётся: повтор получит тот же ответ;
        // отказ домена (SIMPLER_NOT_AVAILABLE и т. п.) — платного вызова не было, ключ больше не нужен
        const keep = !(err instanceof AppError) || err.status >= 500 || err.code === "AI_BUSY";
        if (pending && !keep) await pending.done();
        throw err;
      }
      await pending?.done();
      const r = expectShape(log, LESSONS, "simpler", SimplerExplanationSchema, raw);
      return { explanation: r.explanation ? loc(r.explanation) : null, example_en: r.example_en, example_gloss: loc(r.example_gloss), source: r.source, ...opt("example_pinyin", r.example_pinyin) };
    },
  );

  app.post(
    "/v1/sessions/:id/roleplay/retry",
    {
      config: user,
      schema: {
        tags: ["lessons"],
        summary: "«Попробовать ещё раз» после исхода «не вышло» — один раз, с ближайшей точки восстановления",
        description: "409 RETRY_NOT_AVAILABLE — повтор недоступен (не «не вышло» или уже был).",
        security: BEARER,
        params: IdParamsSchema,
        response: { 200: LessonStepSchema, ...errorResponses(401, 404, 409, 410, 423) },
      },
    },
    async (req) => {
      const auth = authOf(req);
      const { kids, ro } = await asLearnerOf(auth, req);
      const step = stepView(checkStep(log, await lessons.json("POST", `${sess(req.params.id)}/roleplay/retry`, ro), "roleplay_retry"), kids);
      await remember(req.params.id, step);
      return enrich(auth, step);
    },
  );

  // ---------------------------------------------------------------- итоги (AT-45)
  app.post(
    "/v1/sessions/:id/finish",
    {
      config: user,
      schema: {
        tags: ["lessons"],
        summary: "Завершить урок → итоги с независимой оценкой (повтор — тот же итог, без новых событий)",
        description:
          "Только с шага done (иначе 409 STEP_NOT_CURRENT). Оценка синхронная (lessons ждёт assessment до 32 с, таймаут BFF LESSONS_FINISH_TIMEOUT_MS); " +
          "evaluation = null — «оценка появится позже» (перезапрос GET …/summary). 409 SESSION_STATE. Спринт 9: «Проверка уровня» " +
          "(kind level_check) → LevelCheckResult (верно / всего, засчитан ли уровень, разбор ошибок, время следующей попытки).",
        security: BEARER,
        params: IdParamsSchema,
        response: { 200: SessionSummarySchema, ...errorResponses(401, 404, 409, 410, 423) },
      },
    },
    async (req) => {
      const { ro } = await asLearnerOf(authOf(req));
      return summaryOf(await lessons.json("POST", `${sess(req.params.id)}/finish`, { ...ro, timeoutMs: ctx.config.lessonsFinishTimeoutMs }));
    },
  );

  app.get(
    "/v1/sessions/:id/summary",
    {
      config: user,
      schema: {
        tags: ["lessons"],
        summary: "Итоги завершённой сессии (из истории): результат, баллы, ошибки, навыки, слова, следующий урок",
        description: "409 SESSION_STATE — сессия не завершена. Спринт 9: «Проверка уровня» — LevelCheckResult.",
        security: BEARER,
        params: IdParamsSchema,
        response: { 200: SessionSummarySchema, ...errorResponses(401, 404, 409, 410, 423) },
      },
    },
    async (req) => {
      const { ro } = await asLearnerOf(authOf(req));
      return summaryOf(await lessons.json("GET", `${sess(req.params.id)}/summary`, ro));
    },
  );

  app.post(
    "/v1/sessions/:id/review",
    {
      config: user,
      schema: {
        tags: ["lessons"],
        summary: "«Повторить упражнения» из итогов — новая сессия kind review без влияния на освоение",
        description: "Idempotency-Key (UUID) обязателен. 409 SESSION_ACTIVE; 409 NOTHING_TO_REVIEW — повторять нечего (can_review = false).",
        security: BEARER,
        params: IdParamsSchema,
        headers: IdempotencyHeadersSchema,
        response: { 201: LessonSessionSchema, ...errorResponses(401, 404, 409, 410, 423) },
      },
    },
    async (req, reply) => {
      const key = idempotencyKey(req, true)!;
      const { kids, ro } = await asLearnerOf(authOf(req));
      return reply.code(201).send(sessionOf(await lessons.json("POST", `${sess(req.params.id)}/review`, { ...ro, idempotencyKey: key }), kids));
    },
  );

  // ---------------------------------------------------------------- спринт 11 · поток R: «Исправить ошибки»
  app.post(
    "/v1/sessions/:id/fix",
    {
      config: user,
      schema: {
        tags: ["lessons"],
        summary: "«Исправить ошибки» из итогов — неверные задания «Проверки урока» ещё раз, правильность сразу, без новой оценки",
        description:
          "Idempotency-Key (UUID) обязателен. → LessonSession kind review; итог (finish) — LessonSummary.check с mode fix " +
          "(«Исправлено N из M»). 409 SESSION_ACTIVE; 409 NOTHING_TO_REVIEW — исправлять нечего (check.can_fix = false).",
        security: BEARER,
        params: IdParamsSchema,
        headers: IdempotencyHeadersSchema,
        response: { 201: LessonSessionSchema, ...errorResponses(401, 404, 409, 410, 423) },
      },
    },
    async (req, reply) => {
      const key = idempotencyKey(req, true)!;
      const { kids, ro } = await asLearnerOf(authOf(req), req);
      return reply.code(201).send(sessionOf(await lessons.json("POST", `${sess(req.params.id)}/fix`, { ...ro, idempotencyKey: key }), kids));
    },
  );

  // ---------------------------------------------------------------- спринт 9: части урока для карточек списков
  app.get(
    "/v1/lessons/parts",
    {
      config: user,
      schema: {
        tags: ["lessons"],
        summary: "Части короткого урока с минутами — для карточек «Мой план» и «Все уроки» (до 50 уроков за раз)",
        description:
          "?ids=a,b — id уроков через запятую (≤ 50). Неопубликованных уроков в ответе нет. Части — украшение карточки: при ошибке " +
          "Mini App показывает длительность урока из карточки.",
        security: BEARER,
        querystring: LessonPartsQuerySchema,
        response: { 200: LessonPartsListSchema, ...errorResponses(401, 410, 423) },
      },
    },
    async (req) => {
      const auth = authOf(req);
      const { ro } = await asLearnerOf(auth);
      const ids = [...new Set(req.query.ids.split(","))].join(",");
      const res = await lessons.json<{ items?: unknown }>("GET", "/internal/v1/lessons/parts", { ...ro, query: { ids, pair_id: await activePair(ctx, auth, req) } });
      if (!res || typeof res !== "object" || !Array.isArray(res.items)) return expectShape(log, LESSONS, "lesson_parts", LessonPartsListSchema, res);
      const items = res.items.filter((x): x is C.LessonPartsInfo => matches(LessonPartsListSchema.properties.items.items, x));
      if (items.length < res.items.length) {
        log.warn({ upstream: LESSONS, check: "lesson_parts", dropped: res.items.length - items.length, upstream_code: "UPSTREAM_BAD_RESPONSE" }, "list items dropped");
      }
      return { items: items.map((x) => ({ lesson_id: x.lesson_id, version: x.version, format: x.format, parts: x.parts.map((p) => ({ part: p.part, minutes: p.minutes })) })) };
    },
  );

  // ---------------------------------------------------------------- спринт 9: «Слишком сложно» (К7, AT-107, AT-108)
  app.post(
    "/v1/sessions/:id/too-hard",
    {
      config: user,
      schema: {
        tags: ["lessons"],
        summary: "«Слишком сложно»: лёгкий режим до конца урока, рабочий уровень — ступенью ниже, предложен урок попроще",
        description:
          "Тело {} или {reason: words | grammar | speed | other | null}. lessons too-hard → learning-plan level/lower (идемпотентно по сессии) → " +
          "траектория: suggested — её следующий урок, если уровень изменился (урок A0 уровень не меняет — остаётся лёгкий режим). " +
          "Завершённый урок — «Сложно» в «Как вам урок?» (оценка сохраняется, easy_mode false); другая оценка уже сохранена — " +
          "409 DIFFICULTY_ALREADY_SET. Не урок — 409 SESSION_STATE. 429 RATE_LIMITED (tg.lessons.too_hard, 10 в час на ученика).",
        security: BEARER,
        params: IdParamsSchema,
        body: TooHardRequestSchema,
        response: { 200: TooHardResultSchema, ...errorResponses(401, 404, 409, 410, 423) },
      },
    },
    async (req) => {
      const auth = authOf(req);
      await ctx.limiter.enforce("tg.lessons.too_hard", auth.learnerId);
      const { ro } = await asLearnerOf(auth, req);
      const id = req.params.id;
      let lessonLevel: C.LessonTooHard["lesson_level"];
      let easy: boolean;
      let sessionPair: string | undefined;
      try {
        const r = expectShape(log, LESSONS, "too_hard", LessonTooHardSchema, await lessons.json("POST", `${sess(id)}/too-hard`, { ...ro, body: { reason: req.body.reason ?? null } }));
        lessonLevel = r.lesson_level;
        easy = r.easy_mode;
        sessionPair = r.pair_id;
      } catch (err) {
        // урок уже завершён: «Сложно» из «Как вам урок?» — сохраняем эту оценку (тот же rating — тот же ответ)
        const completed = err instanceof AppError && err.code === "SESSION_STATE" && err.details.status === "completed" && (err.details.kind ?? "lesson") === "lesson";
        if (!completed) throw err;
        const d = expectShape(log, LESSONS, "difficulty", LessonDifficultySchema, await lessons.json("POST", `${sess(id)}/difficulty`, { ...ro, body: { rating: "hard" } }));
        lessonLevel = d.lesson_level;
        easy = false;
        sessionPair = d.pair_id;
      }
      const lp = ctx.domains.learningPlan;
      // спринт 10 (ревью бэкенда 🟢6): рабочий уровень — пары урока (lessons: pair_id сессии, нет поля — ru-en), а не
      // активной пары: урок мог быть начат до смены языка
      const pairId = sessionPair ?? DEFAULT_PAIR;
      const lowered = expectShape(
        log,
        "learning-plan",
        "plan_level_lower",
        PlanLevelLowerResultSchema,
        await lp.post("/internal/v1/plan/level/lower", { subject: asLearner(auth), query: { pair_id: pairId }, body: { session_id: id.toLowerCase(), lesson_level: lessonLevel } }),
      );
      let suggested: C.LessonCard | null = null;
      // предложить урок — только если пара урока активна (иначе урок чужого курса стартовал бы в активной паре)
      if (lowered.changed && pairId === (await activePair(ctx, auth, req))) {
        // предложенный урок — украшение: сбой траектории не отменяет понижения (оно уже сделано и идемпотентно)
        try {
          const audience = await ctx.audience.of(ctx, auth);
          const t = expectShape(log, "learning-plan", "trajectory", TrajectorySchema, await lp.get("/internal/v1/plan/trajectory", { subject: asLearner(auth), query: { pair_id: pairId, audience } }));
          suggested = t.next ? lessonCardView(t.next) : null;
        } catch (err) {
          log.warn({ upstream: "learning-plan", check: "too_hard.suggested", err_code: (err as AppError)?.code }, "suggested lesson unavailable");
        }
      }
      return { easy_mode: easy, lesson_level: lessonLevel, band: lowered.band, previous_band: lowered.previous_band, changed: lowered.changed, suggested };
    },
  );

  app.post(
    "/v1/sessions/:id/difficulty",
    {
      config: user,
      schema: {
        tags: ["lessons"],
        summary: "«Как вам урок?» в итогах: легко / нормально / сложно — один раз",
        description:
          "Только завершённый урок (иначе 409 SESSION_STATE). Повтор с той же оценкой — 204, с другой — 409 DIFFICULTY_ALREADY_SET {rating}. " +
          "«Сложно» — Mini App предлагает снизить уровень (POST …/too-hard).",
        security: BEARER,
        params: IdParamsSchema,
        body: DifficultyRequestSchema,
        response: { 204: Type.Null({ description: "Сохранено" }), ...errorResponses(401, 404, 409, 410, 423) },
      },
    },
    async (req, reply) => {
      const { ro } = await asLearnerOf(authOf(req));
      expectShape(log, LESSONS, "difficulty", LessonDifficultySchema, await lessons.json("POST", `${sess(req.params.id)}/difficulty`, { ...ro, body: { rating: req.body.rating } }));
      return reply.code(204).send(null);
    },
  );

  // ---------------------------------------------------------------- спринт 9: «Проверить уровень» (К9, AT-111)
  app.post(
    "/v1/level-checks",
    {
      config: user,
      schema: {
        tags: ["lessons"],
        summary: "«Проверить уровень»: 10 заданий уровня без подсказок и ИИ → сессия kind level_check",
        description:
          "Idempotency-Key (UUID) обязателен: повтор — та же сессия (200). Шаги — общие /v1/sessions/{id}/…; итог — POST …/finish " +
          "(LevelCheckResult). 409 LEVEL_CHECK_TOO_SOON {band, next_attempt_at} — попытка уровня раз в сутки; 409 LEVEL_CHECK_NOT_AVAILABLE " +
          "{band, items}; 409 SESSION_ACTIVE. 429 RATE_LIMITED (tg.lessons.level_check, 5 в час на ученика).",
        security: BEARER,
        headers: IdempotencyHeadersSchema,
        body: LevelCheckRequestSchema,
        response: { 200: LessonSessionSchema, 201: LessonSessionSchema, ...errorResponses(401, 404, 409, 410, 423) },
      },
    },
    async (req, reply) => {
      const auth = authOf(req);
      const key = idempotencyKey(req, true)!;
      await ctx.limiter.enforce("tg.lessons.level_check", auth.learnerId);
      const { kids, ro } = await lessonsCall(ctx, auth, req, await activePair(ctx, auth, req));
      const res = await lessons.jsonWithStatus("POST", "/internal/v1/level-checks", { ...ro, idempotencyKey: key, body: { band: req.body.band } });
      return reply.code(res.status === 201 ? 201 : 200).send(sessionOf(res.body, kids, "level_check_session"));
    },
  );

  // ---------------------------------------------------------------- оценка и апелляции (AT-44, AT-47)
  app.get(
    "/v1/evaluations/:id",
    {
      config: user,
      schema: {
        tags: ["assessment"],
        summary: "Оценка ученика (актуальная — после переоценки ссылка superseded_by), апелляция и её решение",
        description: "Верный ответ — только для заданий, где ученик ошибся. 404 EVALUATION_NOT_FOUND — нет или чужая.",
        security: BEARER,
        params: IdParamsSchema,
        response: { 200: EvaluationViewSchema, ...errorResponses(401, 404, 410, 423) },
      },
    },
    async (req) => {
      const ro = await asLearnerOfAssessment(authOf(req));
      const res = await assessment.json("GET", `/internal/v1/evaluations/${req.params.id.toLowerCase()}`, ro);
      return evaluationView(expectShape(log, ASSESSMENT, "evaluation", EvaluationViewSchema, res));
    },
  );

  app.post(
    "/v1/evaluations/:id/appeal",
    {
      config: user,
      schema: {
        tags: ["assessment"],
        summary: "Оспорить оценку: причина (≤ 500) → методист решает (оценка верна / исправлена), уведомление придёт в Telegram",
        description:
          "Idempotency-Key (UUID) обязателен. 409 APPEAL_EXISTS — апелляция уже подана; 409 APPEAL_WINDOW_CLOSED — прошло больше 14 дней; " +
          "409 APPEAL_NOT_ALLOWED — тренировка (practice_only); " +
          "404 EVALUATION_NOT_FOUND. Причина в логи не пишется.",
        security: BEARER,
        params: IdParamsSchema,
        headers: IdempotencyHeadersSchema,
        body: AppealRequestSchema,
        response: { 201: AppealSchema, ...errorResponses(401, 404, 409, 410, 423) },
      },
    },
    async (req, reply) => {
      const key = idempotencyKey(req, true)!;
      const ro = await asLearnerOfAssessment(authOf(req));
      const res = await assessment.json("POST", `/internal/v1/evaluations/${req.params.id.toLowerCase()}/appeal`, {
        ...ro,
        idempotencyKey: key,
        body: { reason: req.body.reason.trim() },
      });
      return reply.code(201).send(appealView(expectShape(log, ASSESSMENT, "appeal", AppealSchema, res)));
    },
  );

  app.get(
    "/v1/appeals",
    {
      config: user,
      schema: {
        tags: ["assessment"],
        summary: "Мои апелляции: статус и решение методиста (последние 50, новые первыми)",
        security: BEARER,
        response: { 200: AppealListSchema, ...errorResponses(401, 410, 423) },
      },
    },
    async (req) => {
      const ro = await asLearnerOfAssessment(authOf(req));
      const res = await assessment.json<{ items?: unknown }>("GET", "/internal/v1/appeals", { ...ro, query: { limit: 50 } });
      if (!res || typeof res !== "object" || !Array.isArray(res.items)) return expectShape(log, ASSESSMENT, "appeals", AppealListSchema, res);
      const items = res.items.filter((a): a is C.Appeal => matches(AppealSchema, a));
      if (items.length < res.items.length) {
        log.warn({ upstream: ASSESSMENT, check: "appeals", dropped: res.items.length - items.length, upstream_code: "UPSTREAM_BAD_RESPONSE" }, "list items dropped");
      }
      return { items: items.map(appealView) };
    },
  );
}
