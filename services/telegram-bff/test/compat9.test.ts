/**
 * Спринт 9 — окно выкладки (ревью бэкенда спринта 9, 🟡 1; docs/DEPLOYMENT.md §15): новый telegram-bff со «старыми»
 * lessons и memory (ответы без полей спринта 9) не отвечает 503 — поля короткого урока, задания и сессии повторения
 * подставляются с прежним поведением (classic, без частей и лёгкого режима, «Повторение дня»). Контракт Mini App тот же.
 */
import { afterAll, afterEach, beforeEach, describe, expect, it } from "vitest";
import { bearer, closeRedis, idem, login, makeHarness, switchTo, type Harness, type LoggedIn } from "./helpers.js";

let h: Harness;
let s: LoggedIn;
beforeEach(async () => {
  h = await makeHarness({ RATE_LIMIT_USER_PER_MIN: "1000" });
  s = await login(h);
  h.fake.setAge(s.userId, "18+");
  h.fake.onboard(s.userId);
  h.fake.decorate = pre9;
});
afterEach(async () => {
  await h.close();
});
afterAll(closeRedis);

type Obj = Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
const get = (url: string, token = s.access) => h.app.inject({ url, headers: bearer(token) });
const post = (url: string, payload?: unknown, headers: Record<string, string> = {}, token = s.access) =>
  h.app.inject({ method: "POST", url, headers: { ...bearer(token), ...headers }, ...(payload !== undefined ? { payload: payload as object } : {}) });

/** Ответ домена до спринта 9: убрать поля спринта 9 у сессии урока, карточки, задания, ролевой игры и сессии повторения. */
function pre9(body: unknown): unknown {
  if (Array.isArray(body)) return body.map(pre9);
  if (!body || typeof body !== "object") return body;
  const o: Obj = Object.fromEntries(Object.entries(body as Obj).map(([k, v]) => [k, pre9(v)]));
  const drop = (...keys: string[]) => keys.forEach((k) => delete o[k]);
  if ("session_id" in o && "stages" in o && "ai_mode" in o) drop("format", "part", "easy_mode", "level_band");
  if ("stages_detail" in o) drop("format", "parts");
  if ("item_id" in o && "item_type" in o) drop("speech_text", "pairs", "easy", "auto_hint", "practice");
  if (o.type === "roleplay" && "node_id" in o) drop("choices_first");
  if ("total_tasks" in o && "done_tasks" in o) drop("mode", "word_set_id");
  return o;
}

describe("lessons до спринта 9", () => {
  it("карточка урока — parts [] (прежние этапы); сессия — classic без части и лёгкого режима; шаги — прежние задания", async () => {
    const card = await get("/v1/lessons/l-a1-01");
    expect(card.statusCode, card.body).toBe(200);
    expect(card.json()).toMatchObject({ format: "micro", parts: [] });
    expect(card.json().stages_detail.length).toBeGreaterThan(0);

    const started = await post("/v1/lessons/l-a1-01/sessions", undefined, idem());
    expect(started.statusCode, started.body).toBe(201);
    expect(started.json()).toMatchObject({ format: "classic", part: null, easy_mode: false, level_band: null });
    const id = started.json().session_id as string;
    const active = await get("/v1/sessions/active");
    expect(active.statusCode, active.body).toBe(200);
    expect(active.json().session).toMatchObject({ session_id: id, format: "classic", part: null, easy_mode: false, level_band: null });
    expect((await get(`/v1/sessions/${id}`)).statusCode).toBe(200);

    const step = await get(`/v1/sessions/${id}/current`);
    expect(step.statusCode, step.body).toBe(200);
    expect(step.json()).toMatchObject({ type: "item", item: { speech_text: null, pairs: null, easy: false, auto_hint: null, practice: false } });
    const answered = await post(`/v1/sessions/${id}/steps/${step.json().step_id}`, { answer: 0 });
    expect(answered.statusCode, answered.body).toBe(200);
    // объяснение → ролевая игра: choices_first у lessons до спринта 9 нет — взрослому false
    let next = answered.json().next as Obj;
    for (let i = 0; i < 5 && next.type !== "roleplay"; i++) {
      const r = await post(`/v1/sessions/${id}/steps/${next.step_id}`, {});
      expect(r.statusCode, r.body).toBe(200);
      next = r.json().next;
    }
    expect(next).toMatchObject({ type: "roleplay", choices_first: false });
    for (const action of ["pause", "resume", "cancel"]) {
      const r = await post(`/v1/sessions/${id}/${action}`);
      expect(r.statusCode, r.body).toBe(200);
      expect(r.json()).toMatchObject({ format: "classic", part: null, easy_mode: false });
    }
  });

  it("ребёнку ролевая игра — по-прежнему варианты сначала (choices_first true)", async () => {
    const child = h.fake.addChild(s.userId, "Мадина", "10-13");
    h.fake.onboard(child);
    const k = await switchTo(h, s, child);
    const started = await post("/v1/lessons/l-a1-01/sessions", undefined, idem(), k.access);
    expect(started.statusCode, started.body).toBe(201);
    const id = started.json().session_id as string;
    let step = (await get(`/v1/sessions/${id}/current`, k.access)).json() as Obj;
    for (let i = 0; i < 5 && step.type !== "roleplay"; i++) {
      const r = await post(`/v1/sessions/${id}/steps/${step.step_id}`, step.type === "item" ? { answer: 0 } : {}, {}, k.access);
      expect(r.statusCode, r.body).toBe(200);
      step = r.json().next;
    }
    expect(step).toMatchObject({ type: "roleplay", choices_first: true, free_text_allowed: false });
  });
});

describe("memory до спринта 9", () => {
  it("«Повторение дня»: старт, активная, по id, отмена — mode review, word_set_id null (не 503)", async () => {
    const started = await post("/v1/memory/review-sessions", undefined, idem());
    expect([200, 201], started.body).toContain(started.statusCode);
    expect(started.json()).toMatchObject({ mode: "review", word_set_id: null });
    const id = started.json().session_id as string;
    const active = await get("/v1/memory/review-sessions/active");
    expect(active.statusCode, active.body).toBe(200);
    expect(active.json().session).toMatchObject({ session_id: id, mode: "review", word_set_id: null });
    const byId = await get(`/v1/memory/review-sessions/${id}`);
    expect(byId.statusCode, byId.body).toBe(200);
    expect(byId.json()).toMatchObject({ mode: "review", word_set_id: null });
    const cancelled = await post(`/v1/memory/review-sessions/${id}/cancel`);
    expect(cancelled.statusCode, cancelled.body).toBe(200);
    expect(cancelled.json()).toMatchObject({ status: "cancelled", mode: "review", word_set_id: null });
  });
});

describe("новые домены — без подстановок", () => {
  it("поля спринта 9 от lessons и memory отдаются как есть", async () => {
    h.fake.decorate = null;
    const started = await post("/v1/memory/review-sessions", undefined, idem());
    expect(started.json()).toMatchObject({ mode: "review", word_set_id: null });
    const card = await get("/v1/lessons/l-a0-02-numbers");
    expect(card.json().parts).toHaveLength(3);
  });
});
