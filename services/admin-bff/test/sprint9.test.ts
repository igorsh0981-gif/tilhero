/**
 * Спринт 9 «Уровень и слова» через admin-bff (docs/sprint9/INTERNAL_API.md §1, §2.3, §2.4, §6; AT-113, AT-114):
 * - наборы слов — общий API контента (`word_set`, права content.*): вход черновика и правки строго по WordSetPayload
 *   (лишнее поле, не тот тип, значение не из перечисления → 422 до catalog), тело версии в ответе — строгим кодеком,
 *   сводка by_kind и ссылки словаря курса с видом word_set;
 * - сложность урока (content.read | qa.read) и статистика «Проверить уровень» (qa.read) — права до домена, период с
 *   зоной, строгая проверка ответа lessons;
 * - карточка сессии урока — формат, часть, лёгкий режим, пропуски, повторы (и совместимость с lessons прошлой версии).
 */
import { afterAll, afterEach, beforeEach, describe, expect, it } from "vitest";
import type { ContentSummary, ContentVersion, LessonDifficultyStats, LevelCheckStats, SessionCard } from "@tilhero/contracts/admin";
import type { WordSetPayload } from "@tilhero/contracts/content";
import {
  AUTHOR_ID,
  GLOSSARY_ENTRY_ID,
  SESSION_ID,
  browser,
  closeRedis,
  contentRowDomain,
  contentVersion,
  domainError,
  glossaryDetailDomain,
  json,
  lessonDifficultyDomain,
  lessonFormatDomain,
  levelCheckStatsDomain,
  loginAs,
  makeHarness,
  sessionCardDomain,
  stepUp,
  type Harness,
  type Session,
} from "./helpers.js";

let h: Harness;
beforeEach(async () => {
  h = await makeHarness();
  h.fake.addStaff({ role: "methodist", staff_id: AUTHOR_ID, display_name: "Мадина Методист" });
});
afterEach(async () => {
  await h?.close();
});
afterAll(closeRedis);

const get = (s: Session, url: string) => h.app.inject({ url, headers: browser(s) });
const send = (s: Session, method: "POST" | "PUT", url: string, payload: unknown) => h.app.inject({ method, url, headers: browser(s), payload: payload as object });

function word(i: number, p: Partial<WordSetPayload["words"][number]> = {}): WordSetPayload["words"][number] {
  const en = ["go", "eat", "drink", "sleep", "read", "write", "play", "run"][i % 8]!;
  return {
    word_id: `${en}-${i}`,
    en,
    part_of_speech: "verb",
    forms: [],
    gloss: { ru: `слово ${i}`, uz: `soʻz ${i}` },
    example_en: `I ${en} every day.`,
    example_gloss: { ru: "Пример", uz: "Misol" },
    ...p,
  };
}

function wordSet(p: Partial<WordSetPayload> = {}): WordSetPayload {
  return {
    set_id: "ws-verbs-a0",
    course_id: "en-core",
    title: { ru: "Глаголы: первые слова", uz: "Feʼllar: ilk soʻzlar" },
    description: { ru: "Самые нужные действия", uz: "Eng kerakli harakatlar" },
    category: "pos",
    part_of_speech: "verb",
    topic: null,
    level: "A0",
    audience: ["kids", "teens", "adults"],
    icon: "verb",
    order: 1,
    words: Array.from({ length: 8 }, (_, i) => word(i)),
    ...p,
  };
}

const WS = "/admin/v1/content/word_set";

describe("наборы слов: общий API контента, строгая форма WordSetPayload", () => {
  it("черновик и правка набора — в catalog как есть (201 / 200), тело ответа — строго по контракту", async () => {
    const { s } = await loginAs(h, "methodist");
    const created = await send(s, "POST", WS, { payload: wordSet() });
    expect(created.statusCode).toBe(201);
    expect(h.fake.callsTo("catalog", "POST", WS)[0]!.body).toEqual({ payload: wordSet() });
    const v = created.json() as ContentVersion<WordSetPayload>;
    expect(v).toMatchObject({ kind: "word_set", key: "ws-verbs-a0", version: 1, status: "draft" });
    expect(v.payload).toEqual(wordSet());

    // неправильный глагол — формы [V2, V3]; в черновике — пустые переводы и 0 слов допустимы (проверяет catalog)
    const irregular = wordSet({ icon: "irregular", words: [word(0, { forms: ["went", "gone"] })], title: { ru: "", uz: "" } });
    const put = await send(s, "PUT", `${WS}/ws-verbs-a0/versions/1`, { payload: irregular, expected_hash: "a".repeat(64) });
    expect(put.statusCode).toBe(200);
    expect(put.json().payload).toEqual(irregular);
    expect(h.fake.callsTo("catalog", "PUT", `${WS}/ws-verbs-a0/versions/1`)).toHaveLength(1);
  });

  it("лишнее поле, не тот тип, значение не из перечисления, нет поля → 422 VALIDATION_ERROR с путём, catalog не вызван", async () => {
    const { s } = await loginAs(h, "methodist");
    const cases: Array<[unknown, string]> = [
      [{ ...wordSet(), color: "red" }, "payload.color"],
      [wordSet({ category: "verbs" as never }), "payload.category"],
      [wordSet({ icon: "rocket" as never }), "payload.icon"],
      [wordSet({ topic: "space" as never, category: "topic", part_of_speech: null }), "payload.topic"],
      [wordSet({ level: "C1" as never }), "payload.level"],
      [wordSet({ order: 1000 }), "payload.order"],
      [wordSet({ order: 1.5 }), "payload.order"],
      [wordSet({ audience: ["kids", "teens", "adults", "kids"] }), "payload.audience"],
      [wordSet({ words: [word(0, { part_of_speech: "verbs" as never })] }), "payload.words.0.part_of_speech"],
      [wordSet({ words: [word(0, { word_id: "Go!" })] }), "payload.words.0.word_id"],
      [wordSet({ words: [word(0, { en: "x".repeat(61) })] }), "payload.words.0.en"],
      [wordSet({ words: [word(0, { forms: Array.from({ length: 9 }, () => "f") })] }), "payload.words.0.forms"],
      [wordSet({ words: [word(0, { gloss: { ru: "a" } as never })] }), "payload.words.0.gloss.uz"],
      [wordSet({ words: [{ ...word(0), note: "x" } as never] }), "payload.words.0.note"],
      [wordSet({ words: Array.from({ length: 61 }, (_, i) => word(i)) }), "payload.words"],
      [(() => {
        const { example_gloss: _e, ...w } = word(0);
        return wordSet({ words: [w as never] });
      })(), "payload.words.0.example_gloss"],
    ];
    for (const [payload, field] of cases) {
      const res = await send(s, "POST", WS, { payload });
      expect(res.statusCode, field).toBe(422);
      expect(res.json(), field).toMatchObject({ code: "VALIDATION_ERROR", details: { in: "body", field } });
      const put = await send(s, "PUT", `${WS}/ws-verbs-a0/versions/2`, { payload, expected_hash: "a".repeat(64) });
      expect(put.json(), field).toMatchObject({ code: "VALIDATION_ERROR", details: { field } });
    }
    expect(h.fake.callsTo("catalog", undefined, WS)).toHaveLength(0);
    // другие виды — тело как есть (их схему проверяет catalog)
    expect((await send(s, "POST", "/admin/v1/content/lesson", { payload: { lesson_id: "l-new", color: "red" } })).statusCode).toBe(201);
  });

  it("смысловые ошибки набора — 422 CONTENT_INVALID catalog с путями полей как есть", async () => {
    const { s } = await loginAs(h, "methodist");
    const errors = [
      { path: "payload.words", code: "WORDS_COUNT", message: "Слов в наборе: 3, нужно 8..30" },
      { path: "payload.words[1].en", code: "WORD_DUPLICATE", message: "Слово «go» повторяется в наборе" },
      { path: "payload.words[2].example_en", code: "EXAMPLE_NO_WORD", message: "В примере нет слова «eat» или его формы" },
    ];
    h.fake.on("catalog", "POST", `${WS}/ws-verbs-a0/versions/2/submit`, () => domainError(422, "CONTENT_INVALID", { errors }));
    const res = await send(s, "POST", `${WS}/ws-verbs-a0/versions/2/submit`, {});
    expect(res.statusCode).toBe(422);
    expect(res.json()).toMatchObject({ code: "CONTENT_INVALID", details: { errors } });
    h.fake.on("catalog", "POST", `${WS}/ws-verbs-a0/versions/2/validate`, () => json(200, { ok: false, errors }));
    expect((await send(s, "POST", `${WS}/ws-verbs-a0/versions/2/validate`, {})).json()).toEqual({ ok: false, errors });
  });

  it("версия набора от catalog: лишние поля отбрасываются; не тот тип, перечисление или чужой set_id → 503", async () => {
    const { s } = await loginAs(h, "methodist");
    const path = `${WS}/ws-verbs-a0/versions/2`;
    const extra = { ...wordSet(), internal_hash: "x", words: [{ ...word(0), card_hint: "y" }, ...wordSet().words.slice(1)] };
    h.fake.on("catalog", "GET", path, () => json(200, contentVersion({ kind: "word_set", key: "ws-verbs-a0", payload: extra })));
    const ok = await get(s, path);
    expect(ok.statusCode).toBe(200);
    expect(ok.json().payload).toEqual(wordSet());
    for (const bad of [
      wordSet({ category: "verbs" as never }),
      wordSet({ words: [word(0, { forms: "went" as never })] }),
      wordSet({ set_id: "ws-other" }),
      { ...wordSet(), words: undefined },
    ]) {
      h.fake.on("catalog", "GET", path, () => json(200, contentVersion({ kind: "word_set", key: "ws-verbs-a0", payload: bad })));
      const r = await get(s, path);
      expect(r.statusCode).toBe(503);
      expect(r.json()).toMatchObject({ code: "UPSTREAM_UNAVAILABLE", details: { service: "catalog" } });
    }
    // жизненный цикл: отправка → проверка → публикация (step-up) — тот же кодек версии
    h.fake.on("catalog", "POST", `${path}/submit`, () => json(200, contentVersion({ kind: "word_set", key: "ws-verbs-a0", status: "in_review", payload: wordSet() })));
    expect((await send(s, "POST", `${path}/submit`, {})).json()).toMatchObject({ kind: "word_set", status: "in_review", payload: wordSet() });
  });

  it("права как у уроков: content.edit — черновик, content.publish + step-up — публикация и снятие; чтение — content.read", async () => {
    const { s: cm } = await loginAs(h, "content_manager");
    expect((await send(cm, "POST", WS, { payload: wordSet() })).statusCode).toBe(201);
    expect((await send(cm, "POST", `${WS}/ws-verbs-a0/versions/2/publish`, { reason: "готово" })).json()).toMatchObject({ code: "PERMISSION_DENIED", details: { permission: "content.publish" } });
    const { s: an } = await loginAs(h, "analyst");
    expect((await get(an, WS)).statusCode).toBe(200);
    expect((await send(an, "POST", WS, { payload: wordSet() })).json()).toMatchObject({ code: "PERMISSION_DENIED", details: { permission: "content.edit" } });
    const { s: me } = await loginAs(h, "methodist");
    h.fake.on("catalog", "POST", `${WS}/ws-verbs-a0/versions/2/publish`, (c) =>
      json(200, contentVersion({ kind: "word_set", key: "ws-verbs-a0", status: "published", published_by: c.actor?.id, published_at: "2026-11-29T10:00:00Z", payload: wordSet() })),
    );
    const publish = () => send(me, "POST", `${WS}/ws-verbs-a0/versions/2/publish`, { reason: "набор готов" });
    expect((await publish()).json()).toMatchObject({ code: "STEP_UP_REQUIRED", details: { permission: "content.publish" } });
    const archive = () => send(me, "POST", `${WS}/ws-verbs-a0/archive`, { reason: "снять набор" });
    expect((await archive()).json().code).toBe("STEP_UP_REQUIRED");
    await stepUp(h, me);
    expect((await publish()).statusCode).toBe(200);
    expect((await archive()).statusCode).toBe(200);
    const { s: comms } = await loginAs(h, "communications");
    expect((await get(comms, WS)).json()).toMatchObject({ code: "PERMISSION_DENIED", details: { permission: "content.read" } });
  });

  it("ревью F9-11: строка списка набора — категория и число слов последней версии; null / нет поля — без word_set; не по форме — 503", async () => {
    const { s } = await loginAs(h, "methodist");
    const info = { category: "topic", part_of_speech: null, topic: "food", words_count: 21 };
    h.fake.on("catalog", "GET", WS, () =>
      json(200, {
        items: [
          contentRowDomain({ kind: "word_set", key: "ws-topic-food-a0", word_set: { ...info, secret: "x" } }),
          contentRowDomain({ kind: "word_set", key: "ws-verbs-a0", word_set: null }),
          contentRowDomain({ kind: "word_set", key: "ws-verbs-a1" }),
        ],
        next_cursor: null,
      }),
    );
    const res = await get(s, WS);
    expect(res.statusCode, res.body).toBe(200);
    const items = res.json().items as Array<Record<string, unknown>>;
    expect(items[0]!.word_set).toEqual(info);
    expect(items[1]).not.toHaveProperty("word_set");
    expect(items[2]).not.toHaveProperty("word_set");
    expect(items[0]).not.toHaveProperty("updated_by");
    h.fake.on("catalog", "GET", WS, () =>
      json(200, { items: [contentRowDomain({ kind: "word_set", key: "ws-x", word_set: { ...info, category: "verbs" } })], next_cursor: null }),
    );
    expect((await get(s, WS)).statusCode).toBe(503);
  });

  it("сводка контента: by_kind с word_set; без word_set (catalog прошлой версии) → 503; словарь курса — ссылки word_set", async () => {
    const { s } = await loginAs(h, "methodist");
    const sum = (await get(s, "/admin/v1/content/summary")).json() as ContentSummary;
    expect(sum.by_kind.word_set).toEqual({ published: 1, drafts: 2, in_review: 1 });
    h.fake.on("catalog", "GET", "/admin/v1/content/summary", () => {
      const by_kind = { course: { published: 1, drafts: 0, in_review: 0 } } as Record<string, unknown>;
      for (const k of ["skill", "module", "lesson", "rubric", "scenario", "media_asset", "media_exercise", "reading"]) by_kind[k] = { published: 0, drafts: 0, in_review: 0 };
      return json(200, { by_kind, in_review: 0, rights_expiring: [], suspended_media: 0, new_media_requests: 0 });
    });
    expect((await get(s, "/admin/v1/content/summary")).statusCode).toBe(503);

    h.fake.on("catalog", "GET", `/admin/v1/glossary/${GLOSSARY_ENTRY_ID}`, () =>
      json(200, glossaryDetailDomain({
        entry_id: GLOSSARY_ENTRY_ID,
        refs: [{ kind: "word_set", key: "ws-verbs-a0", version: 1 }],
        refs_titles: [{ kind: "word_set", key: "ws-verbs-a0", version: 1, title: { ru: "Глаголы", uz: "Feʼllar" } }],
        conflicts: [],
      })),
    );
    const g = await get(s, `/admin/v1/glossary/${GLOSSARY_ENTRY_ID}`);
    expect(g.statusCode).toBe(200);
    expect(g.json().refs).toEqual([{ kind: "word_set", key: "ws-verbs-a0", version: 1 }]);
  });
});

describe("сложность урока и «Проверить уровень» (lessons)", () => {
  const DIF = "/admin/v1/lessons/l-a1-01-greetings/difficulty";
  const LVC = "/admin/v1/level-checks/stats";

  it("права до домена: сложность — content.read | qa.read, проверки уровня — qa.read", async () => {
    const { s: cm } = await loginAs(h, "content_manager"); // content.read без qa.read
    expect((await get(cm, DIF)).statusCode).toBe(200);
    expect((await get(cm, LVC)).json()).toMatchObject({ code: "PERMISSION_DENIED", details: { permission: "qa.read" } });
    const { s: qa } = await loginAs(h, "support", { permissions: ["dashboard.read", "qa.read"] }); // qa.read без content.read
    expect((await get(qa, DIF)).statusCode).toBe(200);
    expect((await get(qa, LVC)).statusCode).toBe(200);
    for (const role of ["support", "finance", "communications", "read_only"] as const) {
      const { s } = await loginAs(h, role);
      expect((await get(s, DIF)).json(), role).toMatchObject({ code: "PERMISSION_DENIED", details: { permission: "content.read|qa.read" } });
      expect((await get(s, LVC)).json(), role).toMatchObject({ code: "PERMISSION_DENIED", details: { permission: "qa.read" } });
    }
    // 2 разрешённых вызова content_manager / qa + 1 qa — ровно столько дошло до lessons
    expect(h.fake.callsTo("lessons", "GET", "/admin/v1/lessons/")).toHaveLength(2);
    expect(h.fake.callsTo("lessons", "GET", LVC)).toHaveLength(1);
  });

  it("счётчики урока строго по LessonDifficultyStats; период с зоной уходит в lessons", async () => {
    const { staff, s } = await loginAs(h, "methodist");
    const from = "2026-11-01T00:00:00+05:00";
    const to = "2026-11-19T23:59:59.999Z";
    const res = await get(s, `${DIF}?from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}`);
    expect(res.statusCode).toBe(200);
    expect(res.json() as LessonDifficultyStats).toEqual(lessonDifficultyDomain({ from, to }));
    const call = h.fake.callsTo("lessons", "GET", DIF)[0]!;
    expect(call.query).toEqual({ from, to });
    expect(call.actor?.id).toBe(staff.staff_id);
    // без периода — как есть (30 дней — lessons)
    expect((await get(s, DIF)).statusCode).toBe(200);
    expect(h.fake.callsTo("lessons", "GET", DIF)[1]!.query).toEqual({});
  });

  it("период: без зоны, не время, from позже to → 422 до lessons", async () => {
    const { s } = await loginAs(h, "methodist");
    for (const q of ["from=2026-11-01", "to=2026-11-01T10:00:00", "from=yesterday", "from=2026-11-20T00:00:00Z&to=2026-11-19T00:00:00Z"]) {
      const res = await get(s, `${DIF}?${q}`);
      expect(res.statusCode, q).toBe(422);
      expect(res.json().code, q).toBe("VALIDATION_ERROR");
      expect((await get(s, `${LVC}?${q}`)).statusCode, q).toBe(422);
    }
    expect((await get(s, "/admin/v1/lessons/L%20bad/difficulty")).statusCode).toBe(422);
    expect(h.fake.callsTo("lessons")).toHaveLength(0);
  });

  it("испорченный ответ lessons (отрицательный счётчик, нет причины, чужой урок) → 503 {service: lessons}", async () => {
    const { s } = await loginAs(h, "methodist");
    for (const bad of [
      lessonDifficultyDomain({ too_hard: -1 }),
      lessonDifficultyDomain({ by_reason: { words: 1, grammar: 0, speed: 0, other: 0 } }),
      lessonDifficultyDomain({ by_reason: { words: 1, grammar: 0, speed: 0, other: 0, none: 0, mood: 2 } }),
      lessonDifficultyDomain({ lesson_id: "l-a1-02-other" }),
      lessonDifficultyDomain({ from: "2026-11-01" }),
    ]) {
      h.fake.on("lessons", "GET", DIF, () => json(200, bad));
      const r = await get(s, DIF);
      // лишний ключ by_reason отбрасывается (кодек — ровно поля контракта)
      if ("mood" in (bad.by_reason as object)) {
        expect(r.statusCode).toBe(200);
        expect(r.json().by_reason).toEqual({ words: 1, grammar: 0, speed: 0, other: 0, none: 0 });
        continue;
      }
      expect(r.statusCode).toBe(503);
      expect(r.json()).toMatchObject({ code: "UPSTREAM_UNAVAILABLE", details: { service: "lessons" } });
    }
    h.fake.on("lessons", "GET", DIF, () => domainError(404, "LESSON_NOT_FOUND"));
    expect((await get(s, DIF)).json()).toMatchObject({ code: "LESSON_NOT_FOUND" });
  });

  it("статистика проверок уровня строго по LevelCheckStats: завершено ≤ начато, сдано ≤ завершено, уровни без повторов", async () => {
    const { s } = await loginAs(h, "qa_analyst");
    const ok = await get(s, LVC);
    expect(ok.statusCode).toBe(200);
    expect(ok.json() as LevelCheckStats).toEqual(levelCheckStatsDomain());
    for (const levels of [
      [{ band: "A1", attempts: 2, finished: 3, passed: 0, avg_score_pct: 50 }],
      [{ band: "A1", attempts: 3, finished: 2, passed: 3, avg_score_pct: 50 }],
      [{ band: "A1", attempts: 3, finished: 2, passed: 1, avg_score_pct: 120 }],
      [{ band: "C1", attempts: 3, finished: 2, passed: 1, avg_score_pct: 50 }],
      [{ band: "A1", attempts: 3, finished: 2, passed: 1, avg_score_pct: 50 }, { band: "A1", attempts: 1, finished: 1, passed: 1, avg_score_pct: 90 }],
    ]) {
      h.fake.on("lessons", "GET", LVC, () => json(200, levelCheckStatsDomain({ levels })));
      const r = await get(s, LVC);
      expect(r.statusCode, JSON.stringify(levels)).toBe(503);
    }
    h.fake.on("lessons", "GET", LVC, () => json(200, levelCheckStatsDomain({ levels: [] })));
    expect((await get(s, LVC)).json().levels).toEqual([]);
  });
});

describe("карточка сессии урока: формат, часть, лёгкий режим, пропуски, повторы", () => {
  const CARD = `/admin/v1/qa/sessions/${SESSION_ID}`;

  it("lesson_format и поля шагов — строго по admin.ts", async () => {
    const { s } = await loginAs(h, "qa_analyst");
    const steps = [
      { step_id: "s3", stage: "words", type: "meaning_choice", result: "incorrect", hinted: false, answered_at: "2026-11-19T09:03:00Z", practice: true, easy: false, repeat: false, skip_reason: null },
      { step_id: "s6", stage: "words", type: "en_choice", result: "skipped", hinted: false, answered_at: null, practice: true, easy: true, repeat: false, skip_reason: "mastered" },
      { step_id: "s9", stage: "words", type: "meaning_choice", result: "correct", hinted: false, answered_at: "2026-11-19T09:06:00Z", practice: true, easy: true, repeat: true, skip_reason: null, ref: { word: 2 } },
    ];
    h.fake.on("lessons", "GET", `/admin/v1/lesson-sessions/${SESSION_ID}`, () => json(200, sessionCardDomain({ steps })));
    const card = (await get(s, CARD)).json() as SessionCard;
    expect(card.errors).toEqual({});
    expect(card.session!.lesson_format).toEqual(lessonFormatDomain());
    expect(card.session!.steps).toEqual(steps.map(({ ref: _r, ...x }) => x));
  });

  it("lessons прошлой версии (без lesson_format и новых полей шагов) — classic без подстройки; испорченный формат — блок недоступен", async () => {
    const { s } = await loginAs(h, "qa_analyst");
    const old = sessionCardDomain({
      steps: [{ step_id: "s1", stage: "retrieval", type: "single_choice", result: "correct", hinted: false, answered_at: "2026-11-19T09:01:00Z" }],
    }) as Record<string, unknown>;
    delete old.lesson_format;
    h.fake.on("lessons", "GET", `/admin/v1/lesson-sessions/${SESSION_ID}`, () => json(200, old));
    const card = (await get(s, CARD)).json() as SessionCard;
    expect(card.session!.lesson_format).toEqual({ format: "classic", part: null, easy_mode: false, easy_since: null, forced: false, skipped: [], repeated: [], too_hard: null, difficulty: null });
    expect(card.session!.steps[0]).toMatchObject({ practice: false, easy: false, repeat: false, skip_reason: null });

    for (const lf of [
      lessonFormatDomain({ part: "grammar" }),
      lessonFormatDomain({ format: "nano" }),
      lessonFormatDomain({ too_hard: { reason: "boring", at: "2026-11-19T09:10:00Z" } }),
      lessonFormatDomain({ difficulty: "very_hard" }),
      lessonFormatDomain({ skipped: "s6" }),
      lessonFormatDomain({ easy_mode: "yes" }),
    ]) {
      h.fake.on("lessons", "GET", `/admin/v1/lesson-sessions/${SESSION_ID}`, () => json(200, sessionCardDomain({ lesson_format: lf })));
      const c = (await get(s, CARD)).json() as SessionCard;
      expect(c.session, JSON.stringify(lf)).toBeNull();
      expect(c.errors.lessons).toBe("UPSTREAM_BAD_RESPONSE");
    }
  });
});
