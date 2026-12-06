/**
 * Спринт 10 через BFF (INTERNAL_API спринта 10 §7, bff.ts «Спринт 10 · поток C / D / F»): активная пара плана во всех
 * вызовах доменов, «Мои языки» (пары по аудитории, подписи уровней, что есть у пары), смена языка
 * (PUT /v1/languages/active: learning-plan с ?audience=, незавершённое занятие другой пары — 409 SESSION_ACTIVE, лимит
 * tg.languages.active), озвучка zh-CN, строгие кодеки полей китайского (пиньинь, язык, шаги tone/pinyin/hanzi_choice) и
 * совместимость с ответами без полей спринта 10 (английский — байт в байт).
 */
import { randomUUID } from "node:crypto";
import { afterAll, afterEach, beforeEach, describe, expect, it } from "vitest";
import { MICRO_LESSON, SECRET } from "./fakeLessons.js";
import { FAKE_MP3, bearer, closeRedis, domainError, idem, json, login, makeHarness, switchTo, testRedis, type Harness, type LoggedIn } from "./helpers.js";

let h: Harness;
let s: LoggedIn;
beforeEach(async () => {
  h = await makeHarness({ RATE_LIMIT_USER_PER_MIN: "1000" });
  s = await login(h);
  h.fake.setAge(s.userId, "18+");
  h.fake.onboard(s.userId);
  addZhPair();
});
afterEach(async () => {
  await h.close();
});
afterAll(closeRedis);

type Obj = Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
const L = (ru: string) => ({ ru, uz: `${ru} (uz)` });
const get = (url: string, token = s.access) => h.app.inject({ url, headers: bearer(token) });
const post = (url: string, payload?: unknown, headers: Record<string, string> = {}, token = s.access) =>
  h.app.inject({ method: "POST", url, headers: { ...bearer(token), ...headers }, ...(payload !== undefined ? { payload: payload as object } : {}) });
const put = (url: string, payload: unknown, token = s.access) => h.app.inject({ method: "PUT", url, headers: bearer(token), payload: payload as object });

const ZH_LABELS = { A0: L("Пиньинь и тоны"), A1: L("HSK 1"), A2: L("HSK 2"), B1: L("HSK 3") };

/** Пара ru-zh в справочнике catalog (подростки и взрослые) и снимок курса zh-core с подписями уровней. */
function addZhPair(): void {
  h.fake.content.pairs.push({
    pair_id: "ru-zh", source: "ru", target: "zh", explanation_locales: ["ru"], ui_locales: ["ru", "uz"], title: L("Китайский (объяснения на русском)"),
    status: "published", release_at: null, course_id: "zh-core", audiences: ["teens", "adults"],
  });
  h.fake.override("catalog", "GET", "/internal/v1/courses/zh-core/snapshot", () =>
    new Response(JSON.stringify({ course_id: "zh-core", pair_id: "ru-zh", snapshot_version: "zh-v1", skills: [], level_labels: { ...ZH_LABELS, X9: L("лишнее") }, modules: [], lessons: [] }), {
      status: 200,
      headers: { "content-type": "application/json", etag: '"zh-v1"' },
    }),
  );
}

async function useZh(token = s.access): Promise<void> {
  const res = await put("/v1/languages/active", { pair_id: "ru-zh" }, token);
  expect(res.statusCode, res.body).toBe(200);
}

const lastQuery = (service: Parameters<Harness["fake"]["callsTo"]>[0], method: string, path: string) => h.fake.callsTo(service, method, path).at(-1)?.query;

describe("«Мои языки» (AT-116, AT-117)", () => {
  it("взрослому: ru-zh доступна (подписи HSK из снимка, без дуэлей и медиа), активная — из плана; лишние поля не уходят", async () => {
    const res = await get("/v1/languages");
    expect(res.statusCode, res.body).toBe(200);
    const body = res.json();
    expect(body.active_pair_id).toBe("ru-en");
    const zh = body.pairs.find((p: Obj) => p.pair_id === "ru-zh");
    expect(zh).toEqual({
      pair_id: "ru-zh", source: "ru", target: "zh", title: L("Китайский (объяснения на русском)"), status: "published", available: true,
      level_labels: ZH_LABELS, features: { duels: false, pair_lessons: false, media: false, reading: false, pronunciation: false },
      // спринт 11 (INTERNAL_API §8): голос пары; справочник без поля — null у не-английской пары
      voice: null,
    });
    expect(body.pairs[0].pair_id).toBe("ru-en");
    expect(body.pairs.find((p: Obj) => p.pair_id === "ru-en").features.duels).toBe(true);
  });

  it("возраст ещё не выбран: пары — как детям (ru-zh нет), choice_after_age: true (14+ откроется выбор); с возрастом и без китайского — поля нет", async () => {
    const fresh = await login(h, { id: 900510, first_name: "Нодира", language_code: "ru" });
    const before = (await get("/v1/languages", fresh.access)).json();
    expect(before.pairs.map((p: Obj) => p.pair_id)).not.toContain("ru-zh");
    expect(before.choice_after_age).toBe(true);
    // возраст выбран — выбор языка уже в списке пар, поля нет
    expect((await put("/v1/profile/age", { age_band: "18+" }, fresh.access)).statusCode).toBe(200);
    const after = (await get("/v1/languages", fresh.access)).json();
    expect(after.pairs.find((p: Obj) => p.pair_id === "ru-zh")?.available).toBe(true);
    expect(after).not.toHaveProperty("choice_after_age");
    expect((await get("/v1/languages")).json()).not.toHaveProperty("choice_after_age");
    // китайский не опубликован — одна пара для 14+: поля нет
    const h2 = await makeHarness({ RATE_LIMIT_USER_PER_MIN: "1000" });
    try {
      h2.fake.content.pairs.push({ ...h.fake.content.pairs.find((p) => p.pair_id === "ru-zh")!, status: "development" });
      const other = await login(h2, { id: 900511, first_name: "Шерзод", language_code: "ru" });
      expect((await h2.app.inject({ url: "/v1/languages", headers: bearer(other.access) })).json()).not.toHaveProperty("choice_after_age");
    } finally {
      await h2.close();
    }
  });

  it("детский профиль ru-zh не видит (аудитории пары); активная пара ребёнка — его план", async () => {
    const child = h.fake.addChild(s.userId, "Мадина", "6-9");
    h.fake.onboard(child);
    const kid = await switchTo(h, s, child);
    const body = (await get("/v1/languages", kid.access)).json();
    expect(body.active_pair_id).toBe("ru-en");
    expect(body.pairs.map((p: Obj) => p.pair_id)).not.toContain("ru-zh");
  });

  it("PUT /v1/languages/active: learning-plan PATCH {course_pair} с ?audience=; план новой пары; дальше пара — без нового чтения плана", async () => {
    const res = await put("/v1/languages/active", { pair_id: "ru-zh" });
    expect(res.statusCode, res.body).toBe(200);
    expect(res.json()).toMatchObject({ active_pair_id: "ru-zh", plan: { course_pair: "ru-zh", learner_id: s.userId } });
    const patch = h.fake.callsTo("learningPlan", "PATCH", "/internal/v1/me/plan").at(-1)!;
    expect(patch.query).toEqual({ audience: "adults" });
    expect(patch.body).toEqual({ course_pair: "ru-zh" });
    expect(patch.subject).toBe(s.userId);
    const reads = h.fake.callsTo("learningPlan", "GET", "/internal/v1/me/plan").length;
    expect((await get("/v1/languages")).json().active_pair_id).toBe("ru-zh");
    await get("/v1/memory/overview");
    expect(h.fake.callsTo("learningPlan", "GET", "/internal/v1/me/plan")).toHaveLength(reads);
    // та же пара — снова 200 (идемпотентно), обратно — английский
    expect((await put("/v1/languages/active", { pair_id: "ru-zh" })).statusCode).toBe(200);
    expect((await put("/v1/languages/active", { pair_id: "ru-en" })).json().active_pair_id).toBe("ru-en");
  });

  it("409 PAIR_NOT_AVAILABLE learning-plan — как есть; формат пары — 422; без токена — 401", async () => {
    h.fake.override("learningPlan", "PATCH", "/internal/v1/me/plan", () => domainError(409, "PAIR_NOT_AVAILABLE", { pair_id: "ru-zh" }));
    const res = await put("/v1/languages/active", { pair_id: "ru-zh" });
    expect([res.statusCode, res.json().code, res.json().details]).toEqual([409, "PAIR_NOT_AVAILABLE", { pair_id: "ru-zh" }]);
    expect((await put("/v1/languages/active", { pair_id: "RU_ZH" })).statusCode).toBe(422);
    expect((await put("/v1/languages/active", { pair_id: "ru-zh", extra: 1 })).statusCode).toBe(422);
    expect((await h.app.inject({ method: "PUT", url: "/v1/languages/active", payload: { pair_id: "ru-zh" } })).statusCode).toBe(401);
    // пара не сменилась
    expect((await get("/v1/languages")).json().active_pair_id).toBe("ru-en");
  });

  it("незавершённый урок английского → 409 SESSION_ACTIVE {session_id, source, kind, title, pair_id}; план не меняется", async () => {
    const started = await post(`/v1/lessons/${MICRO_LESSON}/sessions`, undefined, idem());
    expect(started.statusCode, started.body).toBe(201);
    const res = await put("/v1/languages/active", { pair_id: "ru-zh" });
    expect(res.statusCode, res.body).toBe(409);
    expect(res.json().code).toBe("SESSION_ACTIVE");
    expect(res.json().details).toMatchObject({ session_id: started.json().session_id, source: "lesson", kind: "lesson", pair_id: "ru-en" });
    expect(res.json().details.title).toHaveProperty("ru");
    expect(h.fake.callsTo("learningPlan", "PATCH", "/internal/v1/me/plan")).toHaveLength(0);
    // отменили — можно
    expect((await post(`/v1/sessions/${started.json().session_id}/cancel`)).statusCode).toBe(200);
    expect((await put("/v1/languages/active", { pair_id: "ru-zh" })).statusCode).toBe(200);
  });

  it("занятие китайского при переключении на китайский не мешает; «Повторение» другой пары → 409 SESSION_ACTIVE source review", async () => {
    const zhSession = { ...(await post(`/v1/lessons/${MICRO_LESSON}/sessions`, undefined, idem())).json(), lang: "zh" };
    h.fake.override("lessons", "GET", "/internal/v1/sessions/active", () => json(200, { session: zhSession }));
    expect((await put("/v1/languages/active", { pair_id: "ru-zh" })).statusCode).toBe(200);
    // теперь активна ru-zh; урок китайского — мешает переходу на английский
    const back = await put("/v1/languages/active", { pair_id: "ru-en" });
    expect([back.statusCode, back.json().details.pair_id, back.json().details.source]).toEqual([409, "ru-zh", "lesson"]);
    h.fake.override("lessons", "GET", "/internal/v1/sessions/active", () => json(200, { session: null }));
    h.fake.override("memory", "GET", "/internal/v1/review-sessions/active", () =>
      json(200, { session: { session_id: randomUUID(), status: "active", total_tasks: 5, done_tasks: 1, cards: 5, new_cards: 0, checks: 0, started_at: "2026-12-05T08:00:00Z", finished_at: null, minutes: 1, mode: "learn", word_set_id: "zh-ws-hsk1-verbs", pair_id: "ru-zh" } }),
    );
    const rv = await put("/v1/languages/active", { pair_id: "ru-en" });
    expect(rv.statusCode).toBe(409);
    expect(rv.json().details).toMatchObject({ source: "review", kind: "learn", title: null, pair_id: "ru-zh" });
  });

  it("lessons недоступен — проверка занятия пропускается (смена языка работает)", async () => {
    h.fake.down.add("lessons");
    expect((await put("/v1/languages/active", { pair_id: "ru-zh" })).statusCode).toBe(200);
  });

  it("лимит tg.languages.active — 20 в час: сверх — 429 RATE_LIMITED", async () => {
    await h.close();
    h = await makeHarness({ RATE_LIMIT_USER_PER_MIN: "1000", RATE_LIMIT_OVERRIDE_REFRESH_SECONDS: "1" });
    s = await login(h);
    h.fake.setAge(s.userId, "18+");
    h.fake.onboard(s.userId);
    addZhPair();
    await testRedis().set(
      `${h.config.rateLimiting.keyPrefix}rl:override:tg.languages.active`,
      JSON.stringify({ v: 1, limit: 1, window_s: 3600, burst: null, by: "staff-1", at: new Date().toISOString(), reason: "тест", expires_at: null }),
    );
    // переопределение лимита подхватывается не чаще раза в секунду (RATE_LIMIT_OVERRIDE_REFRESH_SECONDS)
    await new Promise((r) => setTimeout(r, 1100));
    expect((await put("/v1/languages/active", { pair_id: "ru-zh" })).statusCode).toBe(200);
    const res = await put("/v1/languages/active", { pair_id: "ru-en" });
    expect([res.statusCode, res.json().code, res.json().details.policy]).toEqual([429, "RATE_LIMITED", "tg.languages.active"]);
    expect(h.fake.callsTo("learningPlan", "PATCH", "/internal/v1/me/plan")).toHaveLength(1);
  });
});

describe("активная пара — во всех вызовах доменов (К6, AT-117)", () => {
  it("английский по умолчанию: pair_id ru-en (уроки, траектория, «Все уроки», словарь, сценарии, диагностика)", async () => {
    await get(`/v1/lessons/${MICRO_LESSON}`);
    expect(lastQuery("lessons", "GET", `/internal/v1/lessons/${MICRO_LESSON}/card`)?.pair_id).toBe("ru-en");
    await get("/v1/plan/trajectory");
    expect(lastQuery("learningPlan", "GET", "/internal/v1/plan/trajectory")?.pair_id).toBe("ru-en");
    await get("/v1/memory/cards");
    expect(lastQuery("memory", "GET", "/internal/v1/cards")?.pair_id).toBe("ru-en");
  });

  it("китайский: pair_id ru-zh в уроках, частях, проверке уровня, траектории, дереве курса, уровне, словаре, наборах, сценариях, диагностике, карте навыков", async () => {
    await useZh();
    await get(`/v1/lessons/${MICRO_LESSON}`);
    expect(lastQuery("lessons", "GET", `/internal/v1/lessons/${MICRO_LESSON}/card`)?.pair_id).toBe("ru-zh");
    await post(`/v1/lessons/${MICRO_LESSON}/sessions`, undefined, idem());
    expect(lastQuery("lessons", "POST", `/internal/v1/lessons/${MICRO_LESSON}/sessions`)?.pair_id).toBe("ru-zh");
    await get(`/v1/lessons/parts?ids=${MICRO_LESSON}`);
    expect(lastQuery("lessons", "GET", "/internal/v1/lessons/parts")?.pair_id).toBe("ru-zh");
    await post("/v1/level-checks", { band: "A1" }, idem());
    expect(lastQuery("lessons", "POST", "/internal/v1/level-checks")?.pair_id).toBe("ru-zh");
    for (const [method, url, path] of [
      ["GET", "/v1/plan/trajectory", "/internal/v1/plan/trajectory"],
      ["GET", "/v1/plan/course", "/internal/v1/plan/course"],
    ] as const) {
      await h.app.inject({ method, url, headers: bearer(s.access) });
      expect(lastQuery("learningPlan", method, path)?.pair_id, url).toBe("ru-zh");
    }
    await put("/v1/plan/level", { band: "A1" });
    expect(lastQuery("learningPlan", "PUT", "/internal/v1/plan/level")?.pair_id).toBe("ru-zh");
    for (const [url, path] of [
      ["/v1/memory/overview", "/internal/v1/overview"],
      ["/v1/memory/cards", "/internal/v1/cards"],
      ["/v1/memory/errors", "/internal/v1/errors"],
      ["/v1/memory/word-sets", "/internal/v1/word-sets"],
      ["/v1/memory/review-sessions/active", "/internal/v1/review-sessions/active"],
    ] as const) {
      await get(url);
      expect(lastQuery("memory", "GET", path)?.pair_id, url).toBe("ru-zh");
    }
    await post("/v1/memory/review-sessions", undefined, idem());
    expect(lastQuery("memory", "POST", "/internal/v1/review-sessions")?.pair_id).toBe("ru-zh");
    await get("/v1/scenarios");
    expect(lastQuery("catalog", "GET", "/internal/v1/scenarios")?.pair_id).toBe("ru-zh");
    await get("/v1/scenarios/sc-travel-hotel");
    expect(lastQuery("catalog", "GET", "/internal/v1/scenarios/sc-travel-hotel")?.pair_id).toBe("ru-zh");
    await get("/v1/diagnostics/state");
    expect(lastQuery("diagnostics", "GET", "/internal/v1/diagnostics/state")?.pair_id).toBe("ru-zh");
    await post("/v1/diagnostics/sessions", {}, idem());
    expect(h.fake.callsTo("diagnostics", "POST", "/internal/v1/diagnostics/sessions").at(-1)!.body).toEqual({ pair_id: "ru-zh" });
    await get("/v1/skills/map");
    expect(lastQuery("diagnostics", "GET", "/internal/v1/skills/map")?.pair_id).toBe("ru-zh");
    // ?pair_id= маршрута важнее активной пары
    await get("/v1/plan/trajectory?pair_id=ru-en");
    expect(lastQuery("learningPlan", "GET", "/internal/v1/plan/trajectory")?.pair_id).toBe("ru-en");
  });

  it("«Все уроки» китайского: подписи уровней из снимка zh-core; у английского — null", async () => {
    expect((await get("/v1/plan/course")).json().level_labels).toBeNull();
    await useZh();
    h.fake.override("learningPlan", "GET", "/internal/v1/plan/course", () =>
      json(200, { pair_id: "ru-zh", course_id: "zh-core", working_band: "A0", working_source: "onboarding", levels: [], extra: "x" }),
    );
    const tree = (await get("/v1/plan/course")).json();
    expect(tree).toEqual({ pair_id: "ru-zh", course_id: "zh-core", working_band: "A0", working_source: "onboarding", levels: [], level_labels: ZH_LABELS });
  });

  it("медиатека и чтение — только английский: у ru-zh списки пусты, catalog не вызывается; старт медиа и чтения — ru-en; словарь текста — ru-en", async () => {
    await useZh();
    expect((await get("/v1/media")).json()).toEqual({ items: [], next_cursor: null });
    expect((await get("/v1/practice/readings")).json()).toEqual({ items: [], next_cursor: null });
    expect(h.fake.callsTo("catalog", "GET", "/internal/v1/media")).toHaveLength(0);
    expect(h.fake.callsTo("catalog", "GET", "/internal/v1/readings")).toHaveLength(0);
    await post("/v1/media/m-own-coffee/sessions", undefined, idem());
    expect(lastQuery("lessons", "POST", "/internal/v1/media/m-own-coffee/sessions")?.pair_id).toBe("ru-en");
    await post("/v1/memory/translate", { text: "coffee", content: { kind: "reading", key: "r-a1-coffee", version: 1, locator: "s1" } });
    expect(lastQuery("memory", "POST", "/internal/v1/translate")?.pair_id).toBe("ru-en");
    await post("/v1/memory/translate", { text: "你好", content: { kind: "lesson", key: "zh-l-a0-01-tones", version: 1, locator: "kw:0" } });
    expect(lastQuery("memory", "POST", "/internal/v1/translate")?.pair_id).toBe("ru-zh");
  });

  it("дуэли и уроки вдвоём для ru-zh недоступны: 409 до вызова доменов", async () => {
    await useZh();
    const duel = await post("/v1/game/duels", { opponent_member_id: "mb_" + "a".repeat(22) }, idem());
    expect([duel.statusCode, duel.json().code, duel.json().details]).toEqual([409, "DUELS_NOT_AVAILABLE", { pair_id: "ru-zh" }]);
    expect(h.fake.callsTo("gamification", "POST", "/internal/v1/game/duels")).toHaveLength(0);
    const room = await post("/v1/pair-rooms", { partner_member_id: "mb_" + "b".repeat(22), pair_id: "ru-zh", scenario_id: "zh-sc-a1-01-meet", start: "now" }, idem());
    expect([room.statusCode, room.json().code, room.json().details]).toEqual([409, "PAIR_NOT_AVAILABLE", { pair_id: "ru-zh" }]);
  });

  it("learning-plan недоступен и кеша нет — английский путь работает (ru-en)", async () => {
    await testRedis().del(`${h.config.redisKeyPrefix}pair:${s.userId}`);
    h.fake.down.add("learningPlan");
    const res = await get("/v1/memory/overview");
    expect(res.statusCode, res.body).toBe(200);
    expect(lastQuery("memory", "GET", "/internal/v1/overview")?.pair_id).toBe("ru-en");
  });

  it("PATCH /v1/plan {course_pair} (онбординг «Какой язык учим?») — ?audience= и кеш пары", async () => {
    const res = await h.app.inject({ method: "PATCH", url: "/v1/plan", headers: bearer(s.access), payload: { course_pair: "ru-zh" } });
    expect(res.statusCode, res.body).toBe(200);
    expect(lastQuery("learningPlan", "PATCH", "/internal/v1/me/plan")).toEqual({ audience: "adults" });
    await get("/v1/memory/overview");
    expect(lastQuery("memory", "GET", "/internal/v1/overview")?.pair_id).toBe("ru-zh");
    // PATCH без пары — без ?audience= (как до спринта 10)
    await h.app.inject({ method: "PATCH", url: "/v1/plan", headers: bearer(s.access), payload: { goal: "travel" } });
    expect(lastQuery("learningPlan", "PATCH", "/internal/v1/me/plan")).toEqual({});
  });
});

describe("исправления по ревью бэкенда спринта 10 (🟢6, 🟢7)", () => {
  const pairKey = () => `${h.config.redisKeyPrefix}pair:${s.userId}`;

  it("PATCH /v1/plan {course_pair} — те же проверки, что PUT /v1/languages/active: начатый урок другой пары — 409 SESSION_ACTIVE", async () => {
    const started = await post(`/v1/lessons/${MICRO_LESSON}/sessions`, undefined, idem());
    expect(started.statusCode, started.body).toBe(201);
    const patches = h.fake.callsTo("learningPlan", "PATCH", "/internal/v1/me/plan").length;
    const res = await h.app.inject({ method: "PATCH", url: "/v1/plan", headers: bearer(s.access), payload: { course_pair: "ru-zh" } });
    expect([res.statusCode, res.json().code, res.json().details.source, res.json().details.pair_id]).toEqual([409, "SESSION_ACTIVE", "lesson", "ru-en"]);
    expect(h.fake.callsTo("learningPlan", "PATCH", "/internal/v1/me/plan")).toHaveLength(patches);
    // та же пара и правка без пары — без проверки занятий
    const same = await h.app.inject({ method: "PATCH", url: "/v1/plan", headers: bearer(s.access), payload: { course_pair: "ru-en", goal: "travel" } });
    expect(same.statusCode, same.body).toBe(200);
    const goal = await h.app.inject({ method: "PATCH", url: "/v1/plan", headers: bearer(s.access), payload: { goal: "work" } });
    expect(goal.statusCode, goal.body).toBe(200);
    expect((await get("/v1/languages")).json().active_pair_id).toBe("ru-en");
  });

  it("кеш пары: запись старой версии плана (GET /v1/plan, прочитавший план до смены пары) не перезаписывает новую", async () => {
    await useZh();
    const fresh = await testRedis().get(pairKey());
    expect(fresh).toMatch(/^ru-zh\|\d+$/);
    const version = Number(fresh!.split("|")[1]);
    h.fake.override("learningPlan", "GET", "/internal/v1/me/plan", () =>
      json(200, { ...h.fake.plans.get(s.userId), course_pair: "ru-en", version: version - 1 }),
    );
    expect((await get("/v1/plan")).json().course_pair).toBe("ru-en"); // ответ — как прочитан
    expect(await testRedis().get(pairKey())).toBe(fresh);
    await get("/v1/memory/overview");
    expect(lastQuery("memory", "GET", "/internal/v1/overview")?.pair_id).toBe("ru-zh");
    // ключ старого формата (BFF до исправления) — читается и перезаписывается
    await testRedis().set(pairKey(), "ru-zh");
    expect((await get("/v1/languages")).json().active_pair_id).toBe("ru-zh");
    await get("/v1/plan");
    expect(await testRedis().get(pairKey())).toBe(`ru-en|${version - 1}`);
  });

  it("«Слишком сложно»: понижается уровень пары урока, а не активной (урок английского, затем смена пары)", async () => {
    const started = await post(`/v1/lessons/${MICRO_LESSON}/sessions`, undefined, idem());
    expect(started.statusCode, started.body).toBe(201);
    await testRedis().set(pairKey(), "ru-zh|999"); // язык сменили после старта урока (гонка проверки или старый клиент)
    const res = await post(`/v1/sessions/${started.json().session_id}/too-hard`, {});
    expect(res.statusCode, res.body).toBe(200);
    expect(lastQuery("learningPlan", "POST", "/internal/v1/plan/level/lower")).toEqual({ pair_id: "ru-en" });
    expect(res.json().suggested).toBeNull(); // урок другого языка не предлагается
    // урок китайского (lessons отдаёт pair_id сессии) — понижается ru-zh
    await post(`/v1/sessions/${started.json().session_id}/cancel`);
    const zh = await post(`/v1/lessons/${MICRO_LESSON}/sessions`, undefined, idem());
    expect(zh.statusCode, zh.body).toBe(201);
    await post(`/v1/sessions/${zh.json().session_id}/too-hard`, {});
    expect(lastQuery("learningPlan", "POST", "/internal/v1/plan/level/lower")).toEqual({ pair_id: "ru-zh" });
  });
});

describe("озвучка китайского (AT-121)", () => {
  it("zh-CN / zh-CN-m — иероглифы в tts; латиница, пиньинь или кириллица с zh — 422; en-GB без латиницы — 422", async () => {
    let body: Obj | null = null;
    h.fake.override("tts", "POST", "/internal/v1/speech", (r) => {
      body = r.body;
      return new Response(new Uint8Array(FAKE_MP3), { status: 200, headers: { "content-type": "audio/mpeg" } });
    });
    const ok = await post("/v1/speech", { text: " 你好，  王方！ ", variant: "zh-CN-m" });
    expect(ok.statusCode, ok.body).toBe(200);
    expect(body).toEqual({ text: "你好， 王方！", variant: "zh-CN-m", speed: "normal" });
    for (const [text, variant] of [["nǐ hǎo", "zh-CN"], ["你好 hello", "zh-CN"], ["你好 привет", "zh-CN"], ["你好", "en-GB"], ["hello", "zh-CN"]] as const) {
      const res = await post("/v1/speech", { text, variant });
      expect([res.statusCode, res.json().code], `${variant} ${text}`).toEqual([422, "TEXT_INVALID"]);
    }
    expect((await post("/v1/speech", { text: "你好", variant: "zh-TW" })).statusCode).toBe(422);
  });
});

describe("строгие кодеки китайского (поля спринта 10)", () => {
  const SID = randomUUID();
  const base = { step_id: "s3", stage: "words", position: 1, stage_total: 6 };

  it("задание tone_choice: speech_text, язык, пиньинь; ключа ответа нет; hanzi_choice — prompt_pinyin; пары — left_pinyin", async () => {
    h.fake.override("lessons", "GET", `/internal/v1/sessions/${SID}/current`, () =>
      json(200, {
        ...base, type: "item", hint_available: false, hints_used: 0, graded_later: false,
        item: { item_id: "tc1", item_type: "tone_choice", instruction: L("Послушайте и выберите тон"), prompt_en: "妈", options: ["mā", "má", "mǎ", "mà"],
                speech_text: "妈", pairs: null, easy: false, auto_hint: null, practice: true, lang: "zh", prompt_pinyin: null, options_pinyin: null, answer: 0, secret: SECRET },
      }),
    );
    const step = (await get(`/v1/sessions/${SID}/current`)).json();
    expect(step.item).toEqual({
      item_id: "tc1", item_type: "tone_choice", instruction: L("Послушайте и выберите тон"), prompt_en: "妈", options: ["mā", "má", "mǎ", "mà"],
      speech_text: "妈", pairs: null, easy: false, auto_hint: null, practice: true, lang: "zh", prompt_pinyin: null, options_pinyin: null,
    });
    expect(JSON.stringify(step)).not.toContain(SECRET);

    h.fake.override("lessons", "GET", `/internal/v1/sessions/${SID}/current`, () =>
      json(200, {
        ...base, type: "item", hint_available: false, hints_used: 0, graded_later: false,
        item: { item_id: "mp1", item_type: "match_pairs", instruction: L("Соедините пары"), prompt_en: "", options: [], speech_text: "你好",
                pairs: { left: ["你好", "谢谢"], right: [L("спасибо").ru, L("привет").ru], left_pinyin: ["nǐ hǎo", "xièxie"], right_secret: [1, 0] },
                easy: true, auto_hint: L("подсказка"), practice: true, lang: "zh", prompt_pinyin: null, options_pinyin: null },
      }),
    );
    const pairs = (await get(`/v1/sessions/${SID}/current`)).json().item;
    expect(pairs.speech_text).toBeNull();
    expect(pairs.pairs).toEqual({ left: ["你好", "谢谢"], right: ["спасибо", "привет"], left_pinyin: ["nǐ hǎo", "xièxie"] });

    h.fake.override("lessons", "GET", `/internal/v1/sessions/${SID}/current`, () =>
      json(200, {
        ...base, type: "item", hint_available: false, hints_used: 0, graded_later: false,
        item: { item_id: "hc1", item_type: "hanzi_choice", instruction: L("Выберите: спасибо"), prompt_en: "", options: ["谢谢", "你好", "再见"], speech_text: "谢谢",
                pairs: null, easy: false, auto_hint: null, practice: true, lang: "zh", prompt_pinyin: "xièxie", options_pinyin: null },
      }),
    );
    const hc = (await get(`/v1/sessions/${SID}/current`)).json().item;
    expect([hc.speech_text, hc.prompt_pinyin, hc.options_pinyin, hc.lang]).toEqual([null, "xièxie", null, "zh"]);
  });

  it("знакомство: pinyin, example_pinyin, strokes; подсказка — pinyin примеров; ролевая игра — lang, line_pinyin, text_pinyin, голос zh-CN-m", async () => {
    h.fake.override("lessons", "GET", `/internal/v1/sessions/${SID}/current`, () =>
      json(200, {
        ...base, type: "word_intro", group: 1, groups: 2, lang: "zh",
        words: [{ word_id: "w1", en: "你好", gloss: L("привет"), example_en: "你好，王方！", example_gloss: L("Привет, Ван Фан!"), speech_text: "你好",
                  pinyin: "nǐ hǎo", example_pinyin: "nǐ hǎo, Wáng Fāng!", strokes: ["你", "好"], internal: 1 }],
      }),
    );
    expect((await get(`/v1/sessions/${SID}/current`)).json()).toEqual({
      ...base, type: "word_intro", group: 1, groups: 2, lang: "zh",
      words: [{ word_id: "w1", en: "你好", gloss: L("привет"), example_en: "你好，王方！", example_gloss: L("Привет, Ван Фан!"), speech_text: "你好",
                pinyin: "nǐ hǎo", example_pinyin: "nǐ hǎo, Wáng Fāng!", strokes: ["你", "好"] }],
    });
    h.fake.override("lessons", "GET", `/internal/v1/sessions/${SID}/current`, () =>
      json(200, { ...base, stage: "phrases", type: "tip", text: L("Вопрос с 吗"), examples: [{ en: "你好吗？", gloss: L("Как дела?"), pinyin: "nǐ hǎo ma?" }], can_simplify: true, lang: "zh" }),
    );
    expect((await get(`/v1/sessions/${SID}/current`)).json().examples).toEqual([{ en: "你好吗？", gloss: L("Как дела?"), pinyin: "nǐ hǎo ma?" }]);
    h.fake.override("lessons", "GET", `/internal/v1/sessions/${SID}/current`, () =>
      json(200, {
        ...base, stage: "roleplay", type: "roleplay", node_id: "n1", character: { id: "li", name: "Li", role: L("продавец"), voice: "zh-CN-m" },
        line_en: "你要什么？", gloss: L("Что вам?"), choices: [{ choice_id: "c1", text_en: "我要茶。", text_pinyin: "wǒ yào chá." }], free_text_allowed: true,
        hint_available: true, hints_used: 0, history: [{ turn_id: "t1", speaker: "character", text_en: "你好！", character_id: "li", text_pinyin: "nǐ hǎo!" }],
        unclear_attempts: 0, choices_first: true, lang: "zh", line_pinyin: "nǐ yào shénme?",
      }),
    );
    const rp = (await get(`/v1/sessions/${SID}/current`)).json();
    expect([rp.character.voice, rp.lang, rp.line_pinyin, rp.choices[0].text_pinyin, rp.history[0].text_pinyin]).toEqual(["zh-CN-m", "zh", "nǐ yào shénme?", "wǒ yào chá.", "nǐ hǎo!"]);
  });

  it("сессия lang, итоги key_words.pinyin, «Объясни проще» example_pinyin, «Проверка уровня» prompt_pinyin, ответ персонажа text_pinyin", async () => {
    const created = (await post(`/v1/lessons/${MICRO_LESSON}/sessions`, undefined, idem())).json();
    h.fake.override("lessons", "GET", `/internal/v1/sessions/${created.session_id}`, () => json(200, { ...created, lang: "zh" }));
    expect((await get(`/v1/sessions/${created.session_id}`)).json().lang).toBe("zh");
    expect((await get(`/v1/sessions/${created.session_id}`)).json()).toHaveProperty("lang");
    h.fake.override("lessons", "GET", `/internal/v1/sessions/${SID}/summary`, () =>
      json(200, { session_id: SID, kind: "lesson", title: L("Урок"), status: "completed", outcome: "success", minutes: 9, evaluation: null, skills: [],
                  key_words: [{ en: "你好", gloss: L("привет"), pinyin: "nǐ hǎo" }, { en: "hello", gloss: L("привет") }], next_lesson: null, can_review: false }),
    );
    expect((await get(`/v1/sessions/${SID}/summary`)).json().key_words).toEqual([{ en: "你好", gloss: L("привет"), pinyin: "nǐ hǎo" }, { en: "hello", gloss: L("привет") }]);
    h.fake.override("lessons", "GET", `/internal/v1/sessions/${randomUUID()}/summary`, () => json(200, {}));
    const LC = randomUUID();
    h.fake.override("lessons", "GET", `/internal/v1/sessions/${LC}/summary`, () =>
      json(200, { session_id: LC, band: "A1", correct: 7, total: 10, passed: false, next_attempt_at: "2026-12-06T09:00:00Z",
                  mistakes: [{ item_id: "x", prompt_en: "我___学生。", your_answer: null, correct_answer: "是", prompt_pinyin: "wǒ ___ xuésheng." }] }),
    );
    expect((await get(`/v1/sessions/${LC}/summary`)).json().mistakes[0].prompt_pinyin).toBe("wǒ ___ xuésheng.");
    h.fake.override("lessons", "POST", `/internal/v1/sessions/${SID}/simpler`, () =>
      json(200, { explanation: null, example_en: "我是学生。", example_gloss: L("Я студент."), source: "lesson", example_pinyin: "wǒ shì xuésheng." }),
    );
    expect((await post(`/v1/sessions/${SID}/simpler`)).json().example_pinyin).toBe("wǒ shì xuésheng.");
    h.fake.override("lessons", "POST", `/internal/v1/sessions/${SID}/steps/s3`, () =>
      json(200, { accepted: true, feedback: null, reply: { character_id: "li", text_en: "好的。", gloss: L("Хорошо."), clarification: false, text_pinyin: "hǎo de." }, next: { ...base, type: "done" } }),
    );
    expect((await post(`/v1/sessions/${SID}/steps/s3`, { choice_id: "c1" })).json().reply.text_pinyin).toBe("hǎo de.");
  });

  it("повторение китайского: hanzi_choice / pinyin_choice с options_pinyin и lang; пиньинь ответа у pinyin_choice → 503; пара сессии", async () => {
    const RID = randomUUID();
    const task = (over: Obj) => ({
      task_id: randomUUID(), index: 1, total: 3, card_id: randomUUID(), check: null,
      prompt: { text_en: null, gloss: null, example_en: null, example_gap: null, speech_text: null, explanation: null, evidence: null, instruction: null, prompt_en: null, pinyin: null, example_pinyin: null },
      options: ["谢谢", "你好", "再见"], options_pinyin: [], lang: "zh", tiles: [], answer_kind: "choice", hints: ["reveal"], hints_used: [], voice: "zh-CN", ...over,
    });
    h.fake.override("memory", "GET", `/internal/v1/review-sessions/${RID}/current`, () =>
      json(200, task({ type: "hanzi_choice", prompt: { ...task({}).prompt, gloss: L("спасибо"), pinyin: "xièxie" } })),
    );
    const hc = (await get(`/v1/memory/review-sessions/${RID}/current`)).json();
    expect([hc.type, hc.lang, hc.voice, hc.prompt.pinyin, hc.options_pinyin]).toEqual(["hanzi_choice", "zh", "zh-CN", "xièxie", []]);
    // иероглифы ответа в hanzi_choice — ответ раскрыт → 503
    h.fake.override("memory", "GET", `/internal/v1/review-sessions/${RID}/current`, () =>
      json(200, task({ type: "hanzi_choice", prompt: { ...task({}).prompt, gloss: L("спасибо"), text_en: "谢谢" } })),
    );
    expect((await get(`/v1/memory/review-sessions/${RID}/current`)).statusCode).toBe(503);
    h.fake.override("memory", "GET", `/internal/v1/review-sessions/${RID}/current`, () =>
      json(200, task({ type: "pinyin_choice", options: ["xièxie", "xiéxie", "nǐ hǎo"], prompt: { ...task({}).prompt, text_en: "谢谢", pinyin: "xièxie" } })),
    );
    expect((await get(`/v1/memory/review-sessions/${RID}/current`)).statusCode).toBe(503);
    h.fake.override("memory", "GET", `/internal/v1/review-sessions/${RID}/current`, () =>
      json(200, task({ type: "listen_choice", options_pinyin: ["xièxie", "nǐ hǎo", "zàijiàn"], prompt: { ...task({}).prompt, speech_text: "谢谢" } })),
    );
    expect((await get(`/v1/memory/review-sessions/${RID}/current`)).json().options_pinyin).toEqual(["xièxie", "nǐ hǎo", "zàijiàn"]);
    h.fake.override("memory", "GET", `/internal/v1/review-sessions/${RID}`, () =>
      json(200, { session_id: RID, status: "active", total_tasks: 3, done_tasks: 0, cards: 3, new_cards: 3, checks: 0, started_at: "2026-12-05T08:00:00Z", finished_at: null, minutes: 0, mode: "learn", word_set_id: "zh-ws-hsk1-verbs", pair_id: "ru-zh" }),
    );
    expect((await get(`/v1/memory/review-sessions/${RID}`)).json().pair_id).toBe("ru-zh");
  });

  it("словарь и наборы: pinyin карточки, example_pinyin, слова набора с пиньинем и разбиением; диагностика — пиньинь задания", async () => {
    const CID = randomUUID();
    const card = { card_id: CID, kind: "word", text_en: "谢谢", gloss: L("спасибо"), gloss_source: "course", status: "learning", strength: "ok", due_at: null, last_reviewed_at: null, created_at: "2026-12-05T08:00:00Z", pinyin: "xièxie" };
    h.fake.override("memory", "GET", "/internal/v1/cards", () => json(200, { items: [card], next_cursor: null }));
    expect((await get("/v1/memory/cards")).json().items[0].pinyin).toBe("xièxie");
    h.fake.override("memory", "GET", `/internal/v1/cards/${CID}`, () =>
      json(200, { ...card, example_en: "谢谢你！", example_pinyin: "xièxie nǐ!", error: null, sources: [], history: [], next_review_in_days: 3, last_pronunciation: null }),
    );
    expect((await get(`/v1/memory/cards/${CID}`)).json()).toMatchObject({ pinyin: "xièxie", example_pinyin: "xièxie nǐ!" });
    h.fake.override("memory", "GET", "/internal/v1/word-sets/zh-ws-hsk1-verbs", () =>
      json(200, {
        set_id: "zh-ws-hsk1-verbs", version: 1, title: L("Глаголы"), description: L("HSK 1"), category: "pos", part_of_speech: "verb", topic: null, level: "A1",
        audience: ["teens", "adults"], icon: "verb", order: 1, words_count: 1, total: 1, new: 1, learning: 0, known: 0, due: 0,
        words: [{ word_id: "shuijiao", en: "睡觉", part_of_speech: "verb", forms: [], gloss: L("спать"), example_en: "我十点睡觉。", example_gloss: L("Я сплю в десять."),
                  pinyin: "shuìjiào", example_pinyin: "wǒ shí diǎn shuìjiào.", example_tokens: ["我", "十", "点", "睡觉", "。"], card_id: null, status: "new" }],
      }),
    );
    expect((await get("/v1/memory/word-sets/zh-ws-hsk1-verbs")).json().words[0]).toMatchObject({ pinyin: "shuìjiào", example_pinyin: "wǒ shí diǎn shuìjiào.", example_tokens: ["我", "十", "点", "睡觉", "。"] });
    const DX = randomUUID();
    h.fake.override("diagnostics", "GET", `/internal/v1/diagnostics/sessions/${DX}/next`, () =>
      json(200, { item_id: "zx1", area: "vocabulary", type: "single_choice", instruction: L("Что значит?"), prompt_en: "谢谢", passage_en: null, audio_text_en: null,
                  options: ["спасибо", "привет"], position: 1, prompt_pinyin: "xièxie", passage_pinyin: null, options_pinyin: null, answer: 0 }),
    );
    const dx = (await get(`/v1/diagnostics/sessions/${DX}/next`)).json();
    expect(dx).toMatchObject({ prompt_pinyin: "xièxie", passage_pinyin: null, options_pinyin: null });
    expect(dx).not.toHaveProperty("answer");
  });

  it("превью сценария китайского: opening.line_pinyin и replies[].example_pinyin проходят; граф и лишнее — нет", async () => {
    await useZh();
    h.fake.override("catalog", "GET", "/internal/v1/scenarios/zh-sc-a1-01-club", () =>
      json(200, {
        scenario_id: "zh-sc-a1-01-club", title: L("Клуб"), task: L("Познакомьтесь"), level: "A1", difficulty: 1, goals: ["travel"], topics: ["small_talk"],
        characters: [{ name: "李老师", role: L("учитель") }], access: "free", completion: L("Назовите имя"),
        opening: {
          speaker: "李老师", line_en: "你好！你叫什么名字？", line_pinyin: "nǐ hǎo! nǐ jiào shénme míngzi?", gloss: L("Привет! Как вас зовут?"),
          replies: [{ description: L("Назовите имя"), example_en: "我叫王丽。", example_pinyin: "wǒ jiào Wáng Lì.", intent: "name" }],
        },
        outcomes: [{ outcome: "success", summary: L("Познакомились") }],
        nodes: { start: {} },
      }),
    );
    const res = await get("/v1/scenarios/zh-sc-a1-01-club");
    expect(res.statusCode, res.body).toBe(200);
    const d = res.json() as Obj;
    expect(d.opening.line_pinyin).toBe("nǐ hǎo! nǐ jiào shénme míngzi?");
    expect(d.opening.replies).toEqual([{ description: L("Назовите имя"), example_en: "我叫王丽。", example_pinyin: "wǒ jiào Wáng Lì." }]);
    expect(d).not.toHaveProperty("nodes");
  });

  it("совместимость: английские ответы — без полей спринта 10 (нет lang, пиньиня, pair_id сессии)", async () => {
    const id = (await post(`/v1/lessons/${MICRO_LESSON}/sessions`, undefined, idem())).json().session_id as string;
    const session = (await get(`/v1/sessions/${id}`)).json();
    expect(session).not.toHaveProperty("lang");
    let step = (await get(`/v1/sessions/${id}/current`)).json() as Obj;
    for (let i = 0; i < 12; i++) {
      const text = JSON.stringify(step);
      for (const k of ["\"lang\"", "pinyin", "strokes", "left_pinyin"]) expect(text, `${step.type}: ${k}`).not.toContain(k);
      if (step.type === "done") break;
      const body = step.type === "item" ? (step.item.item_type === "match_pairs" ? { pairs: [[0, 1], [1, 2], [2, 0]] } : step.item.item_type === "assemble" ? { answer: ["Two", "coffees"] } : { answer: 0 }) : step.type === "roleplay" ? { choice_id: step.choices[0].choice_id } : {};
      const res = await post(`/v1/sessions/${id}/steps/${step.step_id}`, body);
      step = res.json().next;
    }
    const overview = await get("/v1/memory/review-sessions/active");
    expect(JSON.stringify(overview.json())).not.toContain("pair_id");
  });
});
