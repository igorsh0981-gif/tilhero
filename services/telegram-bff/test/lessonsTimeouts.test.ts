/**
 * Спринт 9, поток T (бэклог QA спринта 4): таймауты telegram-bff → lessons по маршрутам и «Объясни проще» без нового
 * платного вызова ИИ после таймаута BFF.
 *  - чтение (GET) lessons и assessment — короткий LESSONS_READ_TIMEOUT_MS; повтор GET (UPSTREAM_RETRIES) — только при
 *    ошибке соединения: таймаут и 5xx не повторяются (раньше зависший lessons держал ученика до 2 × 25 с);
 *  - команды с ИИ (шаг, «проще») — LESSONS_TIMEOUT_MS, без повторов; завершение — LESSONS_FINISH_TIMEOUT_MS;
 *  - «Объясни проще»: ключ идемпотентности BFF живёт, пока ответ не доставлен — повтор отдаёт сохранённое объяснение.
 */
import { randomUUID } from "node:crypto";
import { afterAll, afterEach, beforeEach, describe, expect, it } from "vitest";
import { INTERNAL_SECRET, bearer, closeRedis, domainError, idem, json, login, makeHarness, testRedis, type Harness, type LoggedIn } from "./helpers.js";
import { createDomains, type DomainsOptions } from "../src/upstream.js";

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

let h: Harness;
let s: LoggedIn;
afterEach(async () => {
  await h?.close();
});
afterAll(closeRedis);

async function harness(env: Record<string, string>): Promise<void> {
  h = await makeHarness(env);
  s = await login(h);
  h.fake.setAge(s.userId, "18+");
  h.fake.onboard(s.userId);
}

const get = (url: string) => h.app.inject({ url, headers: bearer(s.access) });
const post = (url: string, payload?: unknown, headers: Record<string, string> = {}) =>
  h.app.inject({ method: "POST", url, headers: { ...bearer(s.access), ...headers }, ...(payload !== undefined ? { payload: payload as object } : {}) });

async function startLesson(): Promise<string> {
  const res = await post("/v1/lessons/l-a1-03-cafe/sessions", undefined, idem());
  expect(res.statusCode, res.body).toBe(201);
  return res.json().session_id as string;
}

describe("таймауты по маршрутам: чтение короткое, команды с ИИ ждут ИИ", () => {
  beforeEach(async () => {
    await harness({ LESSONS_READ_TIMEOUT_MS: "300", LESSONS_TIMEOUT_MS: "3000", UPSTREAM_RETRIES: "1" });
  });

  it("зависший GET lessons — 503 за таймаут чтения, без повтора; 5xx — без повтора", async () => {
    const id = randomUUID();
    const path = `/internal/v1/sessions/${id}`;
    h.fake.override("lessons", "GET", path, async () => {
      await sleep(2000);
      return json(200, {});
    });
    const t0 = Date.now();
    const hung = await get(`/v1/sessions/${id}`);
    expect(hung.statusCode).toBe(503);
    expect(hung.json()).toMatchObject({ code: "UPSTREAM_UNAVAILABLE", details: { service: "lessons" } });
    expect(Date.now() - t0).toBeLessThan(1500);
    expect(h.fake.callsTo("lessons", "GET", path)).toHaveLength(1);
    expect(h.logs.text).toContain("UPSTREAM_TIMEOUT");

    h.fake.override("lessons", "GET", path, () => domainError(503, "UNAVAILABLE"));
    expect((await get(`/v1/sessions/${id}`)).statusCode).toBe(503);
    expect(h.fake.callsTo("lessons", "GET", path)).toHaveLength(2);

    // assessment — те же правила чтения
    const ev = `/internal/v1/evaluations/${id}`;
    h.fake.override("assessment", "GET", ev, async () => {
      await sleep(2000);
      return json(200, {});
    });
    expect((await get(`/v1/evaluations/${id}`)).statusCode).toBe(503);
    expect(h.fake.callsTo("assessment", "GET", ev)).toHaveLength(1);
  });

  it("ответ на шаг (ИИ) дольше таймаута чтения — ответ домена (LESSONS_TIMEOUT_MS), POST не повторяется", async () => {
    const id = randomUUID();
    const path = `/internal/v1/sessions/${id}/steps/s1`;
    h.fake.override("lessons", "POST", path, async () => {
      await sleep(800);
      return domainError(409, "STEP_NOT_CURRENT", { current_step_id: "s2" });
    });
    const res = await post(`/v1/sessions/${id}/steps/s1`, { choice_id: "c1" });
    expect(res.statusCode).toBe(409);
    expect(res.json()).toMatchObject({ code: "STEP_NOT_CURRENT" });
    expect(h.fake.callsTo("lessons", "POST", path)).toHaveLength(1);
  });
});

describe("повтор GET lessons и assessment — только при ошибке соединения", () => {
  const urls = Object.fromEntries(
    ["identity", "learningPlan", "support", "notifications", "experience", "social", "catalog", "diagnostics", "lessons", "assessment", "memory"].map((k) => [k, `http://${k}.test`]),
  ) as DomainsOptions["urls"];

  function domainsWith(plan: Array<"refuse" | "hang" | "500" | "ok">) {
    const attempts: string[] = [];
    let i = 0;
    const fetchImpl = (async (input: URL | string, init?: RequestInit) => {
      const step = plan[Math.min(i++, plan.length - 1)]!;
      attempts.push(`${new URL(String(input)).host} ${step}`);
      if (step === "refuse") throw new TypeError("fetch failed: ECONNREFUSED");
      if (step === "hang") {
        return new Promise<Response>((_, reject) => init?.signal?.addEventListener("abort", () => reject(init.signal!.reason), { once: true }));
      }
      if (step === "500") return json(500, { code: "INTERNAL_ERROR", message: "x", details: {} });
      return json(200, { ok: true });
    }) as typeof fetch;
    const d = createDomains({ key: INTERNAL_SECRET, urls, timeoutMs: 2000, lessonsTimeoutMs: 5000, lessonsReadTimeoutMs: 200, retries: 1, fetchImpl });
    return { d, attempts };
  }

  it("lessons: отказ соединения — повтор; таймаут и 5xx — без повтора; команды — без повтора", async () => {
    let t = domainsWith(["refuse", "ok"]);
    expect(await t.d.lessons.json("GET", "/internal/v1/sessions/active")).toEqual({ ok: true });
    expect(t.attempts).toEqual(["lessons.test refuse", "lessons.test ok"]);

    t = domainsWith(["hang", "ok"]);
    const t0 = Date.now();
    await expect(t.d.lessons.json("GET", "/internal/v1/sessions/active")).rejects.toMatchObject({ status: 503, code: "UPSTREAM_UNAVAILABLE" });
    expect(Date.now() - t0).toBeLessThan(1000);
    expect(t.attempts).toEqual(["lessons.test hang"]);

    t = domainsWith(["500", "ok"]);
    await expect(t.d.assessment.json("GET", "/internal/v1/appeals")).rejects.toMatchObject({ status: 503 });
    expect(t.attempts).toEqual(["assessment.test 500"]);

    t = domainsWith(["refuse", "ok"]);
    await expect(t.d.lessons.json("POST", "/internal/v1/sessions/x/pause")).rejects.toMatchObject({ status: 503 });
    expect(t.attempts).toEqual(["lessons.test refuse"]);
  });

  it("свой timeoutMs вызова важнее таймаута чтения (long-poll парной комнаты); остальные домены — прежние правила", async () => {
    let t = domainsWith(["hang"]);
    const t0 = Date.now();
    await expect(t.d.lessons.json("GET", "/internal/v1/me/pair-rooms/x/state", { timeoutMs: 600, retries: 0 })).rejects.toMatchObject({ status: 503 });
    expect(Date.now() - t0).toBeGreaterThanOrEqual(550);
    // memory: GET по-прежнему повторяется и после 5xx
    t = domainsWith(["500", "ok"]);
    expect(await t.d.memory.json("GET", "/internal/v1/cards")).toEqual({ ok: true });
    expect(t.attempts).toEqual(["memory.test 500", "memory.test ok"]);
  });
});

describe("«Объясни проще» после таймаута BFF — без нового платного вызова ИИ", () => {
  beforeEach(async () => {
    await harness({ LESSONS_TIMEOUT_MS: "1000" });
  });

  const simplerCalls = (id: string) => h.fake.callsTo("lessons", "POST", `/internal/v1/sessions/${id}/simpler`);
  const keyOf = (id: string, i: number) => simplerCalls(id)[i]!.headers["idempotency-key"];
  const passThrough = (id: string) => h.fake.override("lessons", "POST", `/internal/v1/sessions/${id}/simpler`, (r) => h.fake.lessons.lessons(r));

  it("ответ не дошёл (таймаут BFF) → следующее нажатие — тот же ключ и сохранённое объяснение; доставленный — новый ключ", async () => {
    const id = await startLesson();
    await get(`/v1/sessions/${id}/current`);
    // lessons ответил (ИИ вызван и оплачен), но позже таймаута BFF
    h.fake.override("lessons", "POST", `/internal/v1/sessions/${id}/simpler`, async (r) => {
      const res = h.fake.lessons.lessons(r);
      await sleep(1500);
      return res;
    });
    const late = await post(`/v1/sessions/${id}/simpler?locale=ru`);
    expect(late.statusCode).toBe(503);
    expect(h.fake.lessons.simplerAiCalls).toBe(1);

    passThrough(id);
    const again = await post(`/v1/sessions/${id}/simpler?locale=ru`);
    expect(again.statusCode).toBe(200);
    expect(again.json()).toMatchObject({ source: "ai", example_en: "I'd like a coffee." });
    expect(again.json()).not.toHaveProperty("call");
    expect(h.fake.lessons.simplerAiCalls).toBe(1);
    expect(keyOf(id, 1)).toBe(keyOf(id, 0));
    expect(keyOf(id, 0)).toMatch(/^[0-9a-f-]{36}$/);

    // ответ доставлен — следующее нажатие просит новое объяснение
    expect((await post(`/v1/sessions/${id}/simpler?locale=ru`)).statusCode).toBe(200);
    expect(keyOf(id, 2)).not.toBe(keyOf(id, 1));
    expect(h.fake.lessons.simplerAiCalls).toBe(2);
    expect(await testRedis().exists(`${h.config.redisKeyPrefix}lsn:simpler:${s.userId}:${id}`)).toBe(0);
  });

  it("AI_BUSY и 503 ключ сохраняют; отказ домена (SIMPLER_NOT_AVAILABLE) — снимает; свой ключ клиента — как есть", async () => {
    const id = await startLesson();
    const path = `/internal/v1/sessions/${id}/simpler`;
    h.fake.override("lessons", "POST", path, () => domainError(409, "AI_BUSY"));
    expect((await post(`/v1/sessions/${id}/simpler`)).json().code).toBe("AI_BUSY");
    h.fake.override("lessons", "POST", path, () => domainError(500, "INTERNAL_ERROR"));
    expect((await post(`/v1/sessions/${id}/simpler`)).statusCode).toBe(503);
    passThrough(id);
    expect((await post(`/v1/sessions/${id}/simpler`)).statusCode).toBe(200);
    expect(new Set([keyOf(id, 0), keyOf(id, 1), keyOf(id, 2)]).size).toBe(1);

    h.fake.override("lessons", "POST", path, () => domainError(409, "SIMPLER_NOT_AVAILABLE"));
    expect((await post(`/v1/sessions/${id}/simpler`)).json().code).toBe("SIMPLER_NOT_AVAILABLE");
    passThrough(id);
    expect((await post(`/v1/sessions/${id}/simpler`)).statusCode).toBe(200);
    expect(keyOf(id, 4)).not.toBe(keyOf(id, 3));

    const own = randomUUID();
    expect((await post(`/v1/sessions/${id}/simpler`, undefined, { "idempotency-key": own })).statusCode).toBe(200);
    expect(keyOf(id, 5)).toBe(own);
    expect((await post(`/v1/sessions/${id}/simpler`, undefined, { "idempotency-key": "not a key!" })).statusCode).toBe(422);
  });

  it("ключ — свой у каждой сессии", async () => {
    const a = await startLesson();
    h.fake.override("lessons", "POST", `/internal/v1/sessions/${a}/simpler`, () => domainError(409, "AI_BUSY"));
    await post(`/v1/sessions/${a}/simpler`);
    await post(`/v1/sessions/${a}/cancel`);
    const b = await startLesson();
    expect((await post(`/v1/sessions/${b}/simpler`)).statusCode).toBe(200);
    expect(keyOf(b, 0)).not.toBe(keyOf(a, 0));
  });
});
