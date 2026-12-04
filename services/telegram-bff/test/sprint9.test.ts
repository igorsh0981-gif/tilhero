/**
 * Спринт 9 через BFF (INTERNAL_API спринта 9 §2–§5, bff.ts «Спринт 9 · поток C / D»): короткий урок (шаги word_intro,
 * tip, part_done, учебные задания — правильность сразу, озвучка только у «послушай», пары, лёгкий режим), «варианты
 * сначала» в ролевой игре, части урока для карточек, «Слишком сложно» (lessons → learning-plan → траектория), «Как вам
 * урок?», «Проверить уровень», «Все уроки» и рабочий уровень, наборы слов; лимиты tg.lessons.too_hard,
 * tg.lessons.level_check, tg.memory.learn; служебные поля доменов наружу не уходят.
 */
import { afterAll, afterEach, beforeEach, describe, expect, it } from "vitest";
import { MICRO_LESSON, SECRET } from "./fakeLessons.js";
import { WORDS_SECRET } from "./fakeWords.js";
import { bearer, closeRedis, idem, json, login, makeHarness, switchTo, testRedis, type Harness, type LoggedIn } from "./helpers.js";

let h: Harness;
let s: LoggedIn;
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

type Obj = Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
const get = (url: string, token = s.access) => h.app.inject({ url, headers: bearer(token) });
const post = (url: string, payload?: unknown, headers: Record<string, string> = {}, token = s.access) =>
  h.app.inject({ method: "POST", url, headers: { ...bearer(token), ...headers }, ...(payload !== undefined ? { payload: payload as object } : {}) });
const put = (url: string, payload: unknown, token = s.access) => h.app.inject({ method: "PUT", url, headers: bearer(token), payload: payload as object });

async function start(lesson = MICRO_LESSON, token = s.access): Promise<string> {
  const res = await post(`/v1/lessons/${lesson}/sessions`, undefined, idem(), token);
  expect(res.statusCode, res.body).toBe(201);
  return res.json().session_id as string;
}

/** Ответить на шаги по порядку, пока не встретится нужный тип; ответ на учебное задание — первый вариант. */
async function walkTo(id: string, type: string, token = s.access): Promise<Obj> {
  let step = (await get(`/v1/sessions/${id}/current`, token)).json() as Obj;
  for (let i = 0; i < 20 && step.type !== type; i++) {
    const body = step.type === "item" ? (step.item.item_type === "match_pairs" ? { pairs: [[0, 1], [1, 2], [2, 0]] } : step.item.item_type === "assemble" ? { answer: ["Two", "coffees"] } : { answer: 0 }) : step.type === "roleplay" ? { choice_id: step.choices[0].choice_id } : {};
    const res = await post(`/v1/sessions/${id}/steps/${step.step_id}`, body, {}, token);
    expect(res.statusCode, res.body).toBe(200);
    step = res.json().next;
  }
  expect(step.type).toBe(type);
  return step;
}

async function limitTo(policy: string, limit: number): Promise<void> {
  await h.close();
  h = await makeHarness({ RATE_LIMIT_USER_PER_MIN: "1000", RATE_LIMIT_OVERRIDE_REFRESH_SECONDS: "1" });
  s = await login(h);
  h.fake.setAge(s.userId, "18+");
  h.fake.onboard(s.userId);
  await testRedis().set(
    `${h.config.rateLimiting.keyPrefix}rl:override:${policy}`,
    JSON.stringify({ v: 1, limit, window_s: 3600, burst: null, by: "staff-1", at: new Date().toISOString(), reason: "тест", expires_at: null }),
  );
  await new Promise((r) => setTimeout(r, 1100));
}

describe("короткий урок (AT-103, AT-104, AT-105)", () => {
  it("сессия micro: формат, часть, лёгкий режим; карточка — части с минутами", async () => {
    const card = await get(`/v1/lessons/${MICRO_LESSON}`);
    expect(card.json()).toMatchObject({ format: "micro", parts: [{ part: "words", minutes: 5 }, { part: "phrases", minutes: 4 }, { part: "dialogue", minutes: 6 }] });
    const id = await start();
    const view = (await get(`/v1/sessions/${id}`)).json();
    expect(view).toMatchObject({ kind: "lesson", format: "micro", part: { code: "words", index: 1, total: 3 }, easy_mode: false, level_band: null });
    // классический урок (начат до выкладки) — формат classic, частей нет
    await post(`/v1/sessions/${id}/cancel`);
    const classic = await start("l-a1-01");
    expect((await get(`/v1/sessions/${classic}`)).json()).toMatchObject({ format: "classic", part: null });
  });

  it("знакомство, задания с правильностью сразу: озвучка только у «послушай», пары только у пар, без ключей", async () => {
    const id = await start();
    const intro = (await get(`/v1/sessions/${id}/current`)).json();
    expect(intro).toMatchObject({ type: "word_intro", stage: "words", group: 1, groups: 1 });
    expect(intro.words[0]).toEqual({ word_id: "kw-1", en: "one", gloss: { ru: "один", uz: "один (uz)" }, example_en: "I have one cat.", example_gloss: null, speech_text: "one" });
    const mc = (await post(`/v1/sessions/${id}/steps/s1`, {})).json().next;
    // домен прислал озвучку у meaning_choice — она выдала бы ответ: BFF обнуляет; лёгкий режим и подсказка — как есть
    expect(mc.item).toEqual({
      item_id: "mc-kw-1",
      item_type: "meaning_choice",
      instruction: { ru: "Выберите перевод", uz: "Выберите перевод (uz)" },
      prompt_en: "one",
      options: ["один", "два", "три"],
      speech_text: null,
      pairs: null,
      easy: true,
      auto_hint: { ru: "Перевод начинается на «о».", uz: "Перевод начинается на «о». (uz)" },
      practice: true,
    });
    expect(mc.graded_later).toBe(false);
    const wrong = await post(`/v1/sessions/${id}/steps/${mc.step_id}`, { answer: 1 });
    expect(wrong.json()).toMatchObject({ feedback: { correct: false, correct_answer: "счёт" } });
    const lc = wrong.json().next;
    expect(lc.item).toMatchObject({ item_type: "listen_choice", speech_text: "two", pairs: null });
    const mp = (await post(`/v1/sessions/${id}/steps/${lc.step_id}`, { answer: 1 })).json().next;
    expect(mp.item).toMatchObject({ item_type: "match_pairs", options: [], pairs: { left: ["one", "two", "three"], right: ["три", "один", "два"] }, speech_text: null });
    for (const r of [intro, mc, lc, mp]) expect(JSON.stringify(r)).not.toContain(SECRET);
    // пары — все сразу, индексы left → right; ошибка — верные пары текстом
    const pairs = await post(`/v1/sessions/${id}/steps/${mp.step_id}`, { pairs: [[0, 0], [1, 1], [2, 2]] });
    expect(pairs.json()).toMatchObject({ feedback: { correct: false, correct_answer: "one — один; two — два" }, next: { type: "part_done" } });
    expect(h.fake.callsTo("lessons", "POST", `/internal/v1/sessions/${id}/steps/${mp.step_id}`)[0]!.body).toEqual({ pairs: [[0, 0], [1, 1], [2, 2]] });
    expect(pairs.json().next).toEqual({ step_id: "s5", stage: "words", position: 1, stage_total: 1, type: "part_done", part: "words", part_index: 1, parts_total: 3, next_part: "phrases", correct: 2, total: 3 });
  });

  it("часть «Фразы»: подсказка без служебных полей, сборка фразы; проверка без подсказок — без подсказки лёгкого режима", async () => {
    const id = await start();
    const tip = await walkTo(id, "tip");
    expect(tip).toEqual({ step_id: "s6", stage: "phrases", position: 1, stage_total: 1, type: "tip", text: { ru: "Число ставим перед словом.", uz: "Число ставим перед словом. (uz)" }, examples: [{ en: "two coffees", gloss: { ru: "два кофе", uz: "два кофе (uz)" } }], can_simplify: true });
    const as = (await post(`/v1/sessions/${id}/steps/${tip.step_id}`, {})).json().next;
    expect(as.item).toMatchObject({ item_type: "assemble", options: ["coffees", "Two"], practice: true });
    const ok = await post(`/v1/sessions/${id}/steps/${as.step_id}`, { answer: ["Two", "coffees"] });
    expect(ok.json().feedback).toEqual({ correct: true, correct_answer: null });
    const rp = await walkTo(id, "roleplay");
    expect(rp).toMatchObject({ choices_first: true, free_text_allowed: true });
    const graded = await walkTo(id, "item");
    // домен «ошибся»: подсказка лёгкого режима и practice на проверке без подсказок — BFF их не отдаёт
    expect(graded).toMatchObject({ graded_later: true, hint_available: false });
    expect(graded.item).toMatchObject({ easy: false, auto_hint: null, practice: false });
    expect(JSON.stringify(graded)).not.toContain(SECRET);
  });

  it("пары не по форме — 422 до вызова lessons; ребёнку ролевая игра — варианты сначала, без свободного ответа", async () => {
    const id = await start();
    const before = h.fake.callsTo("lessons").length;
    for (const bad of [{ pairs: [[0, 1, 2]] }, { pairs: [[0, 9]] }, { pairs: [] }, { pairs: [[0, -1]] }, { pairs: [[0, 1]], answer: 0 }]) {
      const res = await post(`/v1/sessions/${id}/steps/s1`, bad);
      expect(res.statusCode, JSON.stringify(bad)).toBe(422);
    }
    expect(h.fake.callsTo("lessons")).toHaveLength(before);
    await post(`/v1/sessions/${id}/cancel`);
    const child = h.fake.addChild(s.userId, "Мадина", "6-9");
    h.fake.onboard(child);
    const kid = await switchTo(h, s, child);
    const kidId = await start(MICRO_LESSON, kid.access);
    const rp = await walkTo(kidId, "roleplay", kid.access);
    expect(rp).toMatchObject({ choices_first: true, free_text_allowed: false });
  });
});

describe("части урока для карточек", () => {
  it("ids через запятую (повторы убраны) → lessons; элемент не по контракту и служебные поля отброшены", async () => {
    const res = await get("/v1/lessons/parts?ids=l-a1-01,l-a0-02-numbers,l-a1-01");
    expect(res.statusCode).toBe(200);
    expect(res.json()).toEqual({
      items: [
        { lesson_id: "l-a1-01", version: 3, format: "micro", parts: [{ part: "words", minutes: 5 }, { part: "phrases", minutes: 4 }, { part: "dialogue", minutes: 6 }] },
        { lesson_id: "l-a0-02-numbers", version: 3, format: "micro", parts: [{ part: "words", minutes: 5 }, { part: "phrases", minutes: 4 }, { part: "dialogue", minutes: 6 }] },
      ],
    });
    expect(h.fake.lessons.partsCalls).toEqual(["l-a1-01,l-a0-02-numbers"]);
    expect(h.fake.callsTo("lessons", "GET", "/internal/v1/lessons/parts")[0]!.query).toMatchObject({ ids: "l-a1-01,l-a0-02-numbers", pair_id: "ru-en" });
    const before = h.fake.callsTo("lessons").length;
    for (const q of ["", "?ids=", "?ids=Bad!", `?ids=${Array.from({ length: 51 }, (_, i) => `l-${i}`).join(",")}`]) expect((await get(`/v1/lessons/parts${q}`)).statusCode, q).toBe(422);
    expect(h.fake.callsTo("lessons")).toHaveLength(before);
  });
});

describe("«Слишком сложно» (AT-107)", () => {
  it("урок A1: лёгкий режим, уровень A0 через learning-plan, предложен первый урок плана; повтор — без второго понижения", async () => {
    const id = await start("l-a1-01");
    const res = await post(`/v1/sessions/${id}/too-hard`, { reason: "words" });
    expect(res.statusCode, res.body).toBe(200);
    expect(res.json()).toEqual({
      easy_mode: true,
      lesson_level: "A1",
      band: "A0",
      previous_band: "A1",
      changed: true,
      suggested: {
        lesson_id: "l-a0-01-letters",
        module_id: "m0-start",
        title: { ru: "Урок l-a0-01-letters", uz: "Урок l-a0-01-letters (uz)" },
        goal: { ru: "Цель", uz: "Цель (uz)" },
        level: "A0",
        kind: "core",
        duration_min: 15,
        primary_skill_id: "en.x",
        scenario_id: null,
        stages: [{ type: "retrieval", minutes: 3 }],
      },
    });
    expect(h.fake.lessons.tooHardCalls).toEqual([{ session_id: id, body: { reason: "words" } }]);
    const lower = h.fake.callsTo("learningPlan", "POST", "/internal/v1/plan/level/lower");
    expect(lower).toHaveLength(1);
    expect(lower[0]!.subject).toBe(s.userId);
    expect(lower[0]!.body).toEqual({ session_id: id, lesson_level: "A1" });
    const again = await post(`/v1/sessions/${id}/too-hard`, {});
    expect(again.json()).toEqual(res.json());
    expect(h.fake.plan9.levels.get(s.userId)).toBe("A0");
    expect(h.fake.lessons.tooHardCalls[1]!.body).toEqual({ reason: null });
  });

  it("урок A0 при уровне A0: уровень не меняется, предложения нет; без причины — reason null", async () => {
    h.fake.plan9.levels.set(s.userId, "A0");
    const id = await start();
    const res = await post(`/v1/sessions/${id}/too-hard`, {});
    expect(res.json()).toEqual({ easy_mode: true, lesson_level: "A0", band: "A0", previous_band: "A0", changed: false, suggested: null });
    expect(h.fake.callsTo("learningPlan", "GET", "/internal/v1/plan/trajectory")).toHaveLength(0);
  });

  it("завершённый урок: «Сложно» из «Как вам урок?» → оценка hard и понижение (easy_mode false); другая оценка — 409", async () => {
    const id = await start("l-a1-01");
    h.fake.lessons.complete(id);
    const res = await post(`/v1/sessions/${id}/too-hard`, {});
    expect(res.json()).toMatchObject({ easy_mode: false, lesson_level: "A1", band: "A0", changed: true });
    expect(h.fake.lessons.difficultyCalls).toEqual([{ session_id: id, rating: "hard" }]);
    // «Нормально» уже сохранено — понижать нечего
    await post(`/v1/sessions/${id}/cancel`);
    const other = await start("l-a1-02");
    h.fake.lessons.complete(other);
    expect((await post(`/v1/sessions/${other}/difficulty`, { rating: "ok" })).statusCode).toBe(204);
    const conflict = await post(`/v1/sessions/${other}/too-hard`, {});
    expect([conflict.statusCode, conflict.json().code, conflict.json().details]).toEqual([409, "DIFFICULTY_ALREADY_SET", { rating: "ok" }]);
    expect(h.fake.callsTo("learningPlan", "POST", "/internal/v1/plan/level/lower")).toHaveLength(1);
  });

  it("не урок — 409 SESSION_STATE как есть, learning-plan не вызывается; сбой траектории — понижение без предложения", async () => {
    const sc = await post("/v1/scenarios/sc-cafe-order/sessions", undefined, idem());
    const r1 = await post(`/v1/sessions/${sc.json().session_id}/too-hard`, {});
    expect([r1.statusCode, r1.json().code]).toEqual([409, "SESSION_STATE"]);
    expect(h.fake.callsTo("learningPlan", "POST", "/internal/v1/plan/level/lower")).toHaveLength(0);
    await post(`/v1/sessions/${sc.json().session_id}/cancel`);
    h.fake.content.trajectoryOverride = () => json(500, { code: "BOOM", message: "x", trace_id: "t", details: {} });
    const id = await start("l-a1-01");
    const r2 = await post(`/v1/sessions/${id}/too-hard`, {});
    expect(r2.statusCode).toBe(200);
    expect(r2.json()).toMatchObject({ changed: true, band: "A0", suggested: null });
  });

  it("неверная причина — 422; лимит tg.lessons.too_hard — 429 {policy}, lessons не вызывается", async () => {
    const id = await start("l-a1-01");
    expect((await post(`/v1/sessions/${id}/too-hard`, { reason: "boring" })).statusCode).toBe(422);
    expect((await post(`/v1/sessions/${id}/too-hard`, { reason: "words", extra: 1 })).statusCode).toBe(422);
    await limitTo("tg.lessons.too_hard", 1);
    const id2 = await start("l-a1-01");
    expect((await post(`/v1/sessions/${id2}/too-hard`, {})).statusCode).toBe(200);
    const res = await post(`/v1/sessions/${id2}/too-hard`, {});
    expect([res.statusCode, res.json().code, res.json().details.policy]).toEqual([429, "RATE_LIMITED", "tg.lessons.too_hard"]);
    expect(h.fake.lessons.tooHardCalls).toHaveLength(1);
  });
});

describe("«Как вам урок?» (AT-108)", () => {
  it("204; повтор той же оценки — 204; незавершённый урок — 409 как есть; оценка не из списка — 422", async () => {
    const id = await start("l-a1-01");
    const early = await post(`/v1/sessions/${id}/difficulty`, { rating: "easy" });
    expect([early.statusCode, early.json().code]).toEqual([409, "SESSION_STATE"]);
    h.fake.lessons.complete(id);
    const res = await post(`/v1/sessions/${id}/difficulty`, { rating: "hard" });
    expect([res.statusCode, res.body]).toEqual([204, ""]);
    expect((await post(`/v1/sessions/${id}/difficulty`, { rating: "hard" })).statusCode).toBe(204);
    expect((await post(`/v1/sessions/${id}/difficulty`, { rating: "great" })).statusCode).toBe(422);
    expect((await post(`/v1/sessions/${id}/difficulty`, {})).statusCode).toBe(422);
  });
});

describe("«Проверить уровень» (AT-111)", () => {
  it("Idempotency-Key обязателен; 201 kind level_check; повтор ключа — та же сессия 200; задания без подсказок; итог без ключей", async () => {
    expect((await post("/v1/level-checks", { band: "A1" })).statusCode).toBe(422);
    const key = idem();
    const res = await post("/v1/level-checks", { band: "A1" }, key);
    expect(res.statusCode, res.body).toBe(201);
    expect(res.json()).toMatchObject({ kind: "level_check", level_band: "A1", format: "classic", easy_mode: false });
    expect(res.json()).not.toHaveProperty("account_id");
    const again = await post("/v1/level-checks", { band: "A1" }, key);
    expect([again.statusCode, again.json().session_id]).toEqual([200, res.json().session_id]);
    const id = res.json().session_id as string;
    const first = (await get(`/v1/sessions/${id}/current`)).json();
    expect(first).toMatchObject({ type: "item", graded_later: true, hint_available: false });
    const before = h.fake.callsTo("lessons").length;
    expect((await post(`/v1/sessions/${id}/steps/${first.step_id}/hint`)).json().code).toBe("HINTS_NOT_ALLOWED");
    expect(h.fake.callsTo("lessons")).toHaveLength(before);
    const r1 = await post(`/v1/sessions/${id}/steps/${first.step_id}`, { answer: 0 });
    expect(r1.json().feedback).toBeNull();
    await post(`/v1/sessions/${id}/steps/${r1.json().next.step_id}`, { answer: 1 });
    const fin = await post(`/v1/sessions/${id}/finish`);
    expect(fin.statusCode, fin.body).toBe(200);
    expect(fin.json()).toEqual({
      session_id: id,
      band: "A1",
      correct: 1,
      total: 2,
      passed: false,
      mistakes: [{ item_id: "lc2", prompt_en: "a dog", your_answer: "кошка", correct_answer: "собака" }],
      next_attempt_at: "2026-11-20T09:00:00Z",
    });
    expect((await get(`/v1/sessions/${id}/summary`)).json()).toEqual(fin.json());
  });

  it("попытка раньше суток — 409 LEVEL_CHECK_TOO_SOON {band, next_attempt_at}; уровень не из списка — 422; лимит — 429", async () => {
    h.fake.lessons.levelCheckTooSoon = true;
    const res = await post("/v1/level-checks", { band: "A2" }, idem());
    expect([res.statusCode, res.json().code, res.json().details]).toEqual([409, "LEVEL_CHECK_TOO_SOON", { band: "A2", next_attempt_at: "2026-11-21T09:00:00Z" }]);
    expect((await post("/v1/level-checks", { band: "C1" }, idem())).statusCode).toBe(422);
    await limitTo("tg.lessons.level_check", 1);
    h.fake.lessons.levelCheckTooSoon = true;
    expect((await post("/v1/level-checks", { band: "A1" }, idem())).statusCode).toBe(409);
    const limited = await post("/v1/level-checks", { band: "A1" }, idem());
    expect([limited.statusCode, limited.json().details.policy]).toEqual([429, "tg.lessons.level_check"]);
  });
});

describe("«Все уроки» и рабочий уровень (AT-109, AT-110)", () => {
  it("дерево курса: sub = ученик, audience и pair_id; служебные поля отброшены; ребёнку — audience kids", async () => {
    const res = await get("/v1/plan/course");
    expect(res.statusCode, res.body).toBe(200);
    expect(res.json()).toMatchObject({ pair_id: "ru-en", course_id: "en-core", working_band: null, working_source: null });
    expect(res.json().levels.map((l: Obj) => l.band)).toEqual(["A0", "A1"]);
    expect(res.json().levels[1]).toMatchObject({ level_check: { available: false, next_attempt_at: "2026-11-21T09:00:00Z" } });
    expect(res.json().levels[0].modules[0].lessons[0]).toMatchObject({ lesson_id: "l-a0-01-letters", status: "next" });
    expect(res.body).not.toContain(WORDS_SECRET);
    expect(res.json()).not.toHaveProperty("user_id");
    const call = h.fake.callsTo("learningPlan", "GET", "/internal/v1/plan/course")[0]!;
    expect([call.subject, call.query]).toEqual([s.userId, { pair_id: "ru-en", audience: "adults" }]);
    const child = h.fake.addChild(s.userId, "Мадина", "6-9");
    h.fake.onboard(child);
    const kid = await switchTo(h, s, child);
    const kids = await get("/v1/plan/course", kid.access);
    expect(kids.json().levels.map((l: Obj) => l.band)).toEqual(["A0"]);
    expect(h.fake.callsTo("learningPlan", "GET", "/internal/v1/plan/course").at(-1)!.query.audience).toBe("kids");
  });

  it("смена уровня → траектория (source learner); вне курса — 422 LEVEL_NOT_IN_COURSE как есть; неверный уровень — 422 без вызова", async () => {
    const res = await put("/v1/plan/level", { band: "A0" });
    expect(res.statusCode, res.body).toBe(200);
    expect(res.json().next).toMatchObject({ lesson_id: "l-a0-01-letters", reason_codes: ["working_level_learner"] });
    expect(res.body).not.toContain(WORDS_SECRET);
    expect(h.fake.callsTo("learningPlan", "PUT", "/internal/v1/plan/level")[0]!.body).toEqual({ band: "A0", source: "learner" });
    const out = await put("/v1/plan/level", { band: "B2" });
    expect([out.statusCode, out.json().code, out.json().details]).toEqual([422, "LEVEL_NOT_IN_COURSE", { band: "B2", level_start: "A0", level_end: "A2" }]);
    const before = h.fake.callsTo("learningPlan").length;
    expect((await put("/v1/plan/level", { band: "C1" })).statusCode).toBe(422);
    expect((await put("/v1/plan/level", { band: "A1", source: "too_hard" })).statusCode).toBe(422);
    expect(h.fake.callsTo("learningPlan")).toHaveLength(before);
    // траектория «Мой план» после выбора уровня — с нового уровня
    expect((await get("/v1/plan/trajectory")).json().next.reason_codes).toEqual(["working_level_learner"]);
  });

  it("лимит tg.plan.level — 429 {policy}, learning-plan не вызывается (каждая смена — история, ревизия и событие)", async () => {
    await limitTo("tg.plan.level", 2);
    expect((await put("/v1/plan/level", { band: "A0" })).statusCode).toBe(200);
    expect((await put("/v1/plan/level", { band: "A2" })).statusCode).toBe(200);
    const third = await put("/v1/plan/level", { band: "A0" });
    expect([third.statusCode, third.json().code, third.json().details.policy]).toEqual([429, "RATE_LIMITED", "tg.plan.level"]);
    expect(h.fake.callsTo("learningPlan", "PUT", "/internal/v1/plan/level")).toHaveLength(2);
  });
});

describe("наборы слов (AT-112)", () => {
  it("список: фильтры передаются в memory, набор не по контракту отброшен, служебные поля — нет; ребёнку — детские", async () => {
    h.fake.wordSets.badItem = true;
    const res = await get("/v1/memory/word-sets?category=pos&level=A0");
    expect(res.statusCode, res.body).toBe(200);
    expect(res.json().items).toHaveLength(1);
    expect(res.json().items[0]).toMatchObject({ set_id: "ws-verbs-a0", category: "pos", part_of_speech: "verb", icon: "verb", total: 3, new: 3, learning: 0, known: 0, due: 0 });
    expect(res.body).not.toContain(WORDS_SECRET);
    const call = h.fake.callsTo("memory", "GET", "/internal/v1/word-sets")[0]!;
    expect(call.subject).toBe(s.userId);
    expect(call.query).toMatchObject({ audience: "adults", category: "pos", level: "A0" });
    expect((await get("/v1/memory/word-sets?category=verbs")).statusCode).toBe(422);
    const child = h.fake.addChild(s.userId, "Мадина", "6-9");
    h.fake.onboard(child);
    const kid = await switchTo(h, s, child);
    expect((await get("/v1/memory/word-sets", kid.access)).json().items.map((x: Obj) => x.set_id)).toEqual(["ws-verbs-a0"]);
  });

  it("набор → слова со статусом; «Учить 5» → сессия learn (201, повтор ключа 200); всё выучено — 409 NOTHING_NEW {due}; «Знаю это»", async () => {
    const detail = await get("/v1/memory/word-sets/ws-verbs-a0");
    expect(detail.json().words[0]).toEqual({ word_id: "go", en: "go", part_of_speech: "verb", forms: [], gloss: { ru: "идти", uz: "идти (uz)" }, example_en: "I go every day.", example_gloss: { ru: "Каждый день", uz: "Каждый день (uz)" }, card_id: null, status: "new" });
    expect(detail.body).not.toContain(WORDS_SECRET);
    expect((await get("/v1/memory/word-sets/ws-unknown")).json().code).toBe("WORD_SET_NOT_FOUND");
    expect((await post("/v1/memory/word-sets/ws-verbs-a0/learn", { batch: 5 })).statusCode).toBe(422);
    expect((await post("/v1/memory/word-sets/ws-verbs-a0/learn", { batch: 7 }, idem())).statusCode).toBe(422);
    const key = idem();
    const learn = await post("/v1/memory/word-sets/ws-verbs-a0/learn", { batch: 5 }, key);
    expect(learn.statusCode, learn.body).toBe(201);
    expect(learn.json()).toMatchObject({ mode: "learn", word_set_id: "ws-verbs-a0", new_cards: 3, status: "active" });
    expect(learn.json()).not.toHaveProperty("user_id");
    expect((await post("/v1/memory/word-sets/ws-verbs-a0/learn", { batch: 5 }, key)).statusCode).toBe(200);
    const nothing = await post("/v1/memory/word-sets/ws-verbs-a0/learn", { batch: 10 }, idem());
    expect([nothing.statusCode, nothing.json().code, nothing.json().details]).toEqual([409, "NOTHING_NEW", { due: 1 }]);
    const known = await post("/v1/memory/word-sets/ws-topic-food-a0/words/eat/known");
    expect(known.json()).toMatchObject({ text_en: "eat", status: "known" });
    expect(known.body).not.toContain(WORDS_SECRET);
    expect((await post("/v1/memory/word-sets/ws-topic-food-a0/words/fly/known")).json().code).toBe("WORD_NOT_FOUND");
    expect((await get("/v1/memory/word-sets/ws-topic-food-a0")).json().words.find((w: Obj) => w.word_id === "eat").status).toBe("known");
  });

  it("лимит tg.memory.learn — 429 {policy}, memory не вызывается", async () => {
    await limitTo("tg.memory.learn", 1);
    h.fake.wordSets.reviewActive = "4c1d1b2a-0000-4000-8000-000000000001";
    const r1 = await post("/v1/memory/word-sets/ws-verbs-a0/learn", { batch: 5 }, idem());
    expect([r1.statusCode, r1.json().code, r1.json().details]).toEqual([409, "REVIEW_ACTIVE", { session_id: "4c1d1b2a-0000-4000-8000-000000000001" }]);
    const r2 = await post("/v1/memory/word-sets/ws-verbs-a0/learn", { batch: 5 }, idem());
    expect([r2.statusCode, r2.json().details.policy]).toEqual([429, "tg.memory.learn"]);
    expect(h.fake.wordSets.calls.filter((c) => c.path.endsWith("/learn"))).toHaveLength(1);
  });
});
