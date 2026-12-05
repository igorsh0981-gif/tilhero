/**
 * Спринт 11 · поток R через BFF (bff.ts «Спринт 11 · поток R»): «Проверка урока» в итогах (LessonSummary.check) —
 * строгий кодек (только поля контракта; у верного задания нет верного ответа и типа ошибки — даже если домен прислал;
 * счёт и can_fix пересчитываются по заданиям; lang zh / uz; lessons до выкладки без поля — null; не по контракту —
 * 503), «Исправить ошибки» — POST /v1/sessions/{id}/fix (Idempotency-Key, kind review, 409 NOTHING_TO_REVIEW как есть).
 */
import { afterAll, afterEach, beforeEach, describe, expect, it } from "vitest";
import { SECRET } from "./fakeLessons.js";
import { bearer, closeRedis, idem, login, makeHarness, type Harness, type LoggedIn } from "./helpers.js";
import { checkView } from "../src/routes/lessons.js";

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
const RU = (ru: string) => ({ ru, uz: "" });
const get = (url: string) => h.app.inject({ url, headers: bearer(s.access) });
const post = (url: string, headers: Record<string, string> = {}) => h.app.inject({ method: "POST", url, headers: { ...bearer(s.access), ...headers } });

/** Как прислал lessons: верное задание — со «служебными» верным ответом и типом, лишние поля, неверный счёт. */
const DOMAIN_CHECK = {
  mode: "lesson",
  total: 99,
  correct: 0,
  rule: { ru: "I’d like — вежливая просьба.", uz: "I’d like — xushmuomala iltimos.", internal: "x" },
  items: [
    { item_id: "a-gap", prompt_en: "I’d ___ a tea.", instruction: { ru: "Впишите слово", uz: "Soʻzni yozing" }, your_answer: "like", correct: true, hinted: false, correct_answer: SECRET, error_type: "grammar", skill_id: "en.gram.x", answer: SECRET },
    { item_id: "a-order", prompt_en: "Put in order", instruction: { ru: "Соберите", uz: "Tuzing" }, your_answer: "bill the", correct: false, hinted: true, correct_answer: "the bill", error_type: "word_order" },
  ],
  can_fix: true,
  key: SECRET,
};

async function finished(): Promise<{ id: string; summary: Obj }> {
  const start = await h.app.inject({ method: "POST", url: "/v1/lessons/l-a1-03-cafe/sessions", headers: { ...bearer(s.access), ...idem() } });
  expect(start.statusCode, start.body).toBe(201);
  const id = start.json().session_id as string;
  for (let i = 0; i < 12; i++) {
    const step = (await get(`/v1/sessions/${id}/current`)).json();
    if (step.type === "done") break;
    const body = step.type === "item" ? { answer: 0 } : step.type === "roleplay" ? { choice_id: step.choices[0].choice_id } : step.type === "open_answer" ? { text: "I'd like a coffee" } : {};
    await h.app.inject({ method: "POST", url: `/v1/sessions/${id}/steps/${step.step_id}`, headers: bearer(s.access), payload: body });
  }
  const res = await post(`/v1/sessions/${id}/finish`);
  expect(res.statusCode, res.body).toBe(200);
  return { id, summary: res.json() };
}

describe("«Проверка урока» в итогах (LessonSummary.check)", () => {
  it("только поля контракта: у верного — без верного ответа и типа; счёт и can_fix — по заданиям; summary — тот же", async () => {
    h.fake.lessons.summaryCheck = DOMAIN_CHECK;
    const { id, summary } = await finished();
    expect(summary.check).toEqual({
      mode: "lesson",
      total: 2,
      correct: 1,
      rule: { ru: "I’d like — вежливая просьба.", uz: "I’d like — xushmuomala iltimos." },
      items: [
        { item_id: "a-gap", prompt_en: "I’d ___ a tea.", instruction: { ru: "Впишите слово", uz: "Soʻzni yozing" }, your_answer: "like", correct: true, hinted: false, correct_answer: null, error_type: null },
        { item_id: "a-order", prompt_en: "Put in order", instruction: { ru: "Соберите", uz: "Tuzing" }, your_answer: "bill the", correct: false, hinted: true, correct_answer: "the bill", error_type: "word_order" },
      ],
      can_fix: true,
    });
    expect(JSON.stringify(summary)).not.toContain(SECRET);
    expect((await get(`/v1/sessions/${id}/summary`)).json().check).toEqual(summary.check);
  });

  it("lessons до выкладки (поля нет) — check null; все верно — can_fix false; lang uz и mode fix проходят", async () => {
    const before = await finished();
    expect(before.summary.check).toBeNull();
    h.fake.lessons.summaryCheck = { ...DOMAIN_CHECK, items: [DOMAIN_CHECK.items[0]], can_fix: true };
    expect((await finished()).summary.check).toMatchObject({ total: 1, correct: 1, can_fix: false });
    h.fake.lessons.summaryCheck = { ...DOMAIN_CHECK, mode: "fix", lang: "uz", rule: null, items: [{ ...DOMAIN_CHECK.items[1], instruction: RU("Соберите"), your_answer: null }] };
    const fix = (await finished()).summary.check;
    expect(fix).toMatchObject({ mode: "fix", lang: "uz", rule: null, total: 1, correct: 0, can_fix: true });
    expect(fix.items[0]).toMatchObject({ instruction: { ru: "Соберите", uz: "" }, your_answer: null });
  });

  it("не по контракту (items) — 503 UPSTREAM_UNAVAILABLE и предупреждение без значений", async () => {
    const start = await h.app.inject({ method: "POST", url: "/v1/lessons/l-a1-03-cafe/sessions", headers: { ...bearer(s.access), ...idem() } });
    const id = start.json().session_id as string;
    h.fake.lessons.summaryCheck = { ...DOMAIN_CHECK, items: [{ item_id: "x", correct: "yes" }] };
    for (let i = 0; i < 12; i++) {
      const step = (await get(`/v1/sessions/${id}/current`)).json();
      if (step.type === "done") break;
      const body = step.type === "item" ? { answer: 0 } : step.type === "roleplay" ? { choice_id: step.choices[0].choice_id } : step.type === "open_answer" ? { text: "I'd like a coffee" } : {};
      await h.app.inject({ method: "POST", url: `/v1/sessions/${id}/steps/${step.step_id}`, headers: bearer(s.access), payload: body });
    }
    const res = await post(`/v1/sessions/${id}/finish`);
    expect(res.statusCode).toBe(503);
    expect(res.json()).toMatchObject({ code: "UPSTREAM_UNAVAILABLE", details: { service: "lessons" } });
    expect(h.logs.parsed().some((l) => l.check === "lesson_summary")).toBe(true);
    expect(h.logs.text).not.toContain("bill the");
  });

  it("checkView: у верного задания верный ответ и тип убираются, счёт пересчитывается", () => {
    const out = checkView({ mode: "lesson", total: 5, correct: 5, rule: null, can_fix: false, lang: "zh", items: [
      { item_id: "z", prompt_en: "你好", instruction: { ru: "Выберите", uz: "Tanlang" }, your_answer: "再见", correct: false, hinted: false, correct_answer: "你好", error_type: "vocabulary" },
    ] });
    expect(out).toMatchObject({ total: 1, correct: 0, can_fix: false, lang: "zh" });
    expect(checkView({ ...out, can_fix: true }).can_fix).toBe(true);
  });
});

describe("«Исправить ошибки» — POST /v1/sessions/{id}/fix", () => {
  it("Idempotency-Key обязателен; повтор ключа — та же сессия kind review; нечего исправлять — 409 NOTHING_TO_REVIEW", async () => {
    h.fake.lessons.summaryCheck = DOMAIN_CHECK;
    const { id } = await finished();
    expect((await post(`/v1/sessions/${id}/fix`)).json().code).toBe("IDEMPOTENCY_KEY_REQUIRED");
    const key = idem();
    const a = await post(`/v1/sessions/${id}/fix`, key);
    const b = await post(`/v1/sessions/${id}/fix`, key);
    expect(a.statusCode, a.body).toBe(201);
    expect(a.json()).toMatchObject({ kind: "review", lesson_id: "l-a1-03-cafe" });
    expect(b.json().session_id).toBe(a.json().session_id);
    const call = h.fake.callsTo("lessons", "POST", `/internal/v1/sessions/${id}/fix`)[0]!;
    expect(call.subject).toBe(s.userId);
    expect((await post(`/v1/sessions/${a.json().session_id}/cancel`)).statusCode).toBe(200);
    h.fake.lessons.summaryCheck = { ...DOMAIN_CHECK, can_fix: false };
    const other = await finished();
    const none = await post(`/v1/sessions/${other.id}/fix`, idem());
    expect(none.statusCode).toBe(409);
    expect(none.json().code).toBe("NOTHING_TO_REVIEW");
  });
});
