/**
 * Подделки спринта 9 для тестов BFF (INTERNAL_API спринта 9 §3–§4):
 *  - FakePlan9 — learning-plan: рабочий уровень ученика (`PUT /internal/v1/plan/level`), понижение после «Слишком
 *    сложно» (`POST /internal/v1/plan/level/lower`, идемпотентно по session_id), дерево курса «Все уроки»
 *    (`GET /internal/v1/plan/course`); ученик — `sub` (как у траектории);
 *  - FakeWordSets — memory: наборы слов с прогрессом, набор со словами, «Учить 5 / 10» (сессия learn), «Знаю это».
 * В ответах — служебные поля домена с меткой WORDS_SECRET, которых в ответе BFF быть не должно.
 */
import { randomUUID } from "node:crypto";
import type * as C from "@tilhero/contracts/bff";
import type { Band } from "@tilhero/contracts/content";
import type * as K from "@tilhero/contracts/content";
import type { Req } from "./helpers.js";

export const WORDS_SECRET = "WORDS-SECRET-9";
const L = (ru: string) => ({ ru, uz: `${ru} (uz)` });
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const err = (status: number, code: string, details: Record<string, unknown> = {}) =>
  json(status, { code, message: `domain says ${code}`, trace_id: "domain-trace", details });
const BANDS: readonly Band[] = ["A0", "A1", "A2", "B1", "B2"];
const KID_BANDS = new Set(["6-9", "10-13"]);

const card = (id: string, level: Band, kind: "core" | "optional" = "core"): C.LessonCard & { control_items: unknown } => ({
  lesson_id: id,
  module_id: level === "A0" ? "m0-start" : "m-a1-01",
  title: L(`Урок ${id}`),
  goal: L("Цель"),
  level,
  kind,
  duration_min: 15,
  primary_skill_id: "en.x",
  scenario_id: null,
  stages: [{ type: "retrieval", minutes: 3 }],
  control_items: [{ answer: WORDS_SECRET }],
});

export class FakePlan9 {
  /** рабочий уровень ученика (нет — по диагностике: A1) */
  readonly levels = new Map<string, Band>();
  readonly lowered = new Map<string, C.PlanLevelLowerResult>();
  readonly calls: Array<{ path: string; body: unknown; query: Record<string, string> }> = [];

  route(r: Req): Response | null {
    const key = `${r.method} ${r.path}`;
    if (!["POST /internal/v1/plan/level/lower", "PUT /internal/v1/plan/level", "GET /internal/v1/plan/course"].includes(key)) return null;
    if (!r.subject) return err(401, "SUBJECT_REQUIRED");
    this.calls.push({ path: key, body: r.body, query: r.query });
    const me = r.subject;
    if (key === "POST /internal/v1/plan/level/lower") {
      const b = r.body as C.PlanLevelLowerRequest;
      const known = this.lowered.get(`${me}:${b.session_id}`);
      if (known) return json(200, known);
      const prev = this.levels.get(me) ?? "A1";
      const target = BANDS[Math.max(0, BANDS.indexOf(b.lesson_level) - 1)]!;
      const band = BANDS.indexOf(target) < BANDS.indexOf(prev) ? target : prev;
      const res: C.PlanLevelLowerResult = { previous_band: prev, band, changed: band !== prev };
      this.levels.set(me, band);
      this.lowered.set(`${me}:${b.session_id}`, res);
      return json(200, { ...res, internal: WORDS_SECRET });
    }
    if (key === "PUT /internal/v1/plan/level") {
      const b = r.body as { band: Band; source?: string };
      if (!["A0", "A1", "A2"].includes(b.band)) return err(422, "LEVEL_NOT_IN_COURSE", { band: b.band, level_start: "A0", level_end: "A2" });
      this.levels.set(me, b.band);
      return json(200, this.trajectory(me));
    }
    if (!["kids", "teens", "adults"].includes(r.query.audience ?? "")) return err(422, "VALIDATION_ERROR", { field: "audience" });
    const kids = r.query.audience === "kids";
    // ответ learning-plan — без подписей уровней (их добавляет BFF из снимка курса, спринт 10)
    const tree: Omit<C.CourseTree, "level_labels"> & { user_id: string } = {
      pair_id: "ru-en",
      course_id: "en-core",
      working_band: this.levels.get(me) ?? null,
      working_source: this.levels.has(me) ? "learner" : null,
      levels: [
        {
          band: "A0",
          covered: false,
          level_check: { available: true, next_attempt_at: null },
          modules: [{ module_id: "m0-start", title: L("Первые шаги"), lessons: [{ ...card("l-a0-01-letters", "A0"), status: "next" }, { ...card("l-a0-02-numbers", "A0"), status: "new" }] }],
        },
        ...(kids
          ? []
          : [
              {
                band: "A1" as const,
                covered: false,
                level_check: { available: false, next_attempt_at: "2026-11-21T09:00:00Z" },
                modules: [{ module_id: "m-a1-01", title: L("Знакомство"), lessons: [{ ...card("l-a1-01", "A1"), status: "covered" as const }] }],
              },
            ]),
      ],
      user_id: me,
    };
    return json(200, tree);
  }

  trajectory(me: string): C.Trajectory & { user_id: string } {
    const band = this.levels.get(me) ?? "A1";
    const next = card(band === "A0" ? "l-a0-01-letters" : "l-a1-01", band);
    return {
      pair_id: "ru-en",
      course_id: "en-core",
      revision: 7,
      basis: { diagnostic_result_id: null, goal: null, computed_at: "2026-11-29T08:00:00Z" },
      next: { ...next, reason_codes: ["working_level_learner"], explanation: L("Начинаем с вашего уровня") },
      mandatory: [{ ...next, reason_codes: ["working_level_learner"] }],
      optional: [],
      completed: [],
      lessons_available: true,
      user_id: me,
    };
  }
}

interface WordRec {
  word_id: string;
  en: string;
  gloss: { ru: string; uz: string };
}

export class FakeWordSets {
  /** карточки ученика: `${lrn}:${set}:${word}` → статус */
  readonly cards = new Map<string, { card_id: string; status: C.WordSetWordStatus }>();
  readonly idem = new Map<string, C.ReviewSession>();
  readonly calls: Array<{ path: string; query: Record<string, string>; body: unknown }> = [];
  /** незавершённое повторение (409 REVIEW_ACTIVE) */
  reviewActive: string | null = null;
  /** набор не по контракту в списке (BFF отбрасывает элемент) */
  badItem = false;

  private readonly words: WordRec[] = [
    { word_id: "go", en: "go", gloss: L("идти") },
    { word_id: "eat", en: "eat", gloss: L("есть") },
    { word_id: "see", en: "see", gloss: L("видеть") },
  ];

  private summary(id: string, kids: boolean): K.WordSetSummary {
    return {
      set_id: id,
      version: 2,
      title: L(id === "ws-verbs-a0" ? "Глаголы A0" : "Еда"),
      description: L("Самые частые слова"),
      category: id === "ws-verbs-a0" ? "pos" : "topic",
      part_of_speech: id === "ws-verbs-a0" ? "verb" : null,
      topic: id === "ws-verbs-a0" ? null : "food",
      level: "A0",
      audience: kids ? ["kids", "teens", "adults"] : ["teens", "adults"],
      icon: id === "ws-verbs-a0" ? "verb" : "food",
      order: 1,
      words_count: this.words.length,
    };
  }

  private progress(lrn: string, id: string, kids: boolean): C.WordSetProgress {
    const st = this.words.map((w) => this.cards.get(`${lrn}:${id}:${w.word_id}`)?.status ?? "new");
    const n = (x: C.WordSetWordStatus) => st.filter((y) => y === x).length;
    return { ...this.summary(id, kids), total: st.length, new: n("new"), learning: n("learning"), known: n("known"), due: n("due") };
  }

  route(r: Req): Response | null {
    if (!r.path.startsWith("/internal/v1/word-sets")) return null;
    const lrn = typeof r.claims.lrn === "string" ? r.claims.lrn : null;
    if (!lrn) return err(401, "USER_CONTEXT_MISSING");
    const band = typeof r.claims.age_band === "string" ? r.claims.age_band : null;
    const kids = lrn !== r.subject || (band !== null && KID_BANDS.has(band)) || r.query.audience === "kids";
    this.calls.push({ path: `${r.method} ${r.path}`, query: r.query, body: r.body });
    const sets = kids ? ["ws-verbs-a0"] : ["ws-verbs-a0", "ws-topic-food-a0"];
    if (r.method === "GET" && r.path === "/internal/v1/word-sets") {
      const items: unknown[] = sets
        .filter((id) => !r.query.category || this.summary(id, kids).category === r.query.category)
        .map((id) => ({ ...this.progress(lrn, id, kids), etag: WORDS_SECRET }));
      if (this.badItem) items.push({ set_id: "bad", icon: "rocket" });
      return json(200, { items });
    }
    const m = /^\/internal\/v1\/word-sets\/([^/]+)(?:\/(learn|words\/([^/]+)\/known))?$/.exec(r.path);
    if (!m) return err(404, "NOT_FOUND");
    const id = decodeURIComponent(m[1]!);
    if (!sets.includes(id)) return err(404, "WORD_SET_NOT_FOUND");
    if (r.method === "GET" && !m[2]) {
      const words = this.words.map((w) => {
        const c = this.cards.get(`${lrn}:${id}:${w.word_id}`);
        return {
          word_id: w.word_id,
          en: w.en,
          part_of_speech: "verb",
          forms: [],
          gloss: w.gloss,
          example_en: `I ${w.en} every day.`,
          example_gloss: L("Каждый день"),
          card_id: c?.card_id ?? null,
          status: c?.status ?? "new",
          fsrs: { stability: WORDS_SECRET },
        };
      });
      return json(200, { ...this.progress(lrn, id, kids), words });
    }
    if (r.method === "POST" && m[2] === "learn") {
      const key = r.headers["idempotency-key"];
      if (!key) return err(422, "IDEMPOTENCY_KEY_REQUIRED");
      const prev = this.idem.get(`${lrn}:${key}`);
      if (prev) return json(200, prev);
      if (this.reviewActive) return err(409, "REVIEW_ACTIVE", { session_id: this.reviewActive });
      const fresh = this.words.filter((w) => !this.cards.has(`${lrn}:${id}:${w.word_id}`));
      if (!fresh.length) return err(409, "NOTHING_NEW", { due: 1 });
      const batch = (r.body as { batch: number }).batch;
      const taken = fresh.slice(0, batch);
      for (const w of taken) this.cards.set(`${lrn}:${id}:${w.word_id}`, { card_id: randomUUID(), status: "learning" });
      const session: C.ReviewSession & { user_id: string } = {
        session_id: randomUUID(),
        status: "active",
        total_tasks: taken.length * 4,
        done_tasks: 0,
        cards: taken.length,
        new_cards: taken.length,
        checks: 0,
        started_at: "2026-11-29T09:00:00Z",
        finished_at: null,
        minutes: 0,
        mode: "learn",
        word_set_id: id,
        user_id: lrn,
      };
      this.idem.set(`${lrn}:${key}`, session);
      return json(201, session);
    }
    if (r.method === "POST" && m[3]) {
      const w = this.words.find((x) => x.word_id === m[3]);
      if (!w) return err(404, "WORD_NOT_FOUND");
      const k = `${lrn}:${id}:${w.word_id}`;
      const c = this.cards.get(k) ?? { card_id: randomUUID(), status: "known" as const };
      c.status = "known";
      this.cards.set(k, c);
      const out: C.DictionaryCard & { fsrs: string } = {
        card_id: c.card_id,
        kind: "word",
        text_en: w.en,
        gloss: w.gloss,
        gloss_source: "course",
        status: "known",
        strength: "strong",
        due_at: null,
        last_reviewed_at: null,
        created_at: "2026-11-29T09:00:00Z",
        fsrs: WORDS_SECRET,
      };
      return json(200, out);
    }
    return err(404, "NOT_FOUND");
  }
}
