/**
 * Спринт 11 через BFF (INTERNAL_API спринта 11 §8, bff.ts «Спринт 11 · поток C / D / F»): третья пара ru-uz в «Мои
 * языки» (голос пары voice, аудитории — без детей, features — false), смена языка (пара занятия 409 SESSION_ACTIVE —
 * опубликованная пара с тем же source, а не en-uz из справочника), озвучка uz-UZ / uz-UZ-m (латиница; 503
 * VOICE_UNAVAILABLE / VOICE_NOT_PREPARED tts — как есть), строгие кодеки lang "uz" и голосов uz, 422 ANSWER_INVALID
 * {field: "text", reason: "script"} свободного ответа — как есть; английский и китайский — без изменений.
 */
import { randomUUID } from "node:crypto";
import { afterAll, afterEach, beforeEach, describe, expect, it } from "vitest";
import { MICRO_LESSON } from "./fakeLessons.js";
import { FAKE_MP3, bearer, closeRedis, domainError, idem, json, login, makeHarness, switchTo, type Harness, type LoggedIn } from "./helpers.js";
import { normalizeSpeechText } from "../src/routes/speech.js";
import { pairLocales, pairVoice } from "../src/pairs.js";

let h: Harness;
let s: LoggedIn;
beforeEach(async () => {
  h = await makeHarness({ RATE_LIMIT_USER_PER_MIN: "1000" });
  s = await login(h);
  h.fake.setAge(s.userId, "18+");
  h.fake.onboard(s.userId);
  publishUz();
});
afterEach(async () => {
  await h.close();
});
afterAll(closeRedis);

type Obj = Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
const L = (ru: string) => ({ ru, uz: `${ru} (uz)` });
const RU = (ru: string) => ({ ru, uz: "" });
const get = (url: string, token = s.access) => h.app.inject({ url, headers: bearer(token) });
const post = (url: string, payload?: unknown, headers: Record<string, string> = {}, token = s.access) =>
  h.app.inject({ method: "POST", url, headers: { ...bearer(token), ...headers }, ...(payload !== undefined ? { payload: payload as object } : {}) });
const put = (url: string, payload: unknown, token = s.access) => h.app.inject({ method: "PUT", url, headers: bearer(token), payload: payload as object });
const NONE = { duels: false, pair_lessons: false, media: false, reading: false, pronunciation: false };

/** Справочник catalog спринта 11: ru-uz опубликована (подростки и взрослые, ui_locales ["ru"], голос null), en-uz —
 *  planned и стоит в списке РАНЬШЕ ru-uz (как в сиде catalog), ru-zh — опубликована. */
function publishUz(voice: "server" | "device" | null = null): void {
  const pairs = h.fake.content.pairs;
  const i = pairs.findIndex((p) => p.pair_id === "ru-uz");
  pairs.splice(i, 1);
  pairs.push(
    { pair_id: "en-uz", source: "en", target: "uz", explanation_locales: ["en"], ui_locales: ["ru", "uz"], title: L("Узбекский (объяснения на английском)"), status: "planned", release_at: null, course_id: null },
    { pair_id: "ru-zh", source: "ru", target: "zh", explanation_locales: ["ru"], ui_locales: ["ru", "uz"], title: L("Китайский (объяснения на русском)"), status: "published", release_at: null, course_id: "zh-core", audiences: ["teens", "adults"] },
    { pair_id: "ru-uz", source: "ru", target: "uz", explanation_locales: ["ru"], ui_locales: ["ru"], title: L("Узбекский (объяснения на русском)"), status: "published", release_at: null, course_id: "uz-core", audiences: ["teens", "adults"], voice },
  );
}
const setVoice = (pairId: string, voice: unknown) => {
  const row = h.fake.content.pairs.find((p) => p.pair_id === pairId)! as Obj;
  row.voice = voice;
};

describe("«Мои языки»: третья пара ru-uz (AT-131, AT-132)", () => {
  it("взрослому: ru-uz доступна, все features — false, voice из справочника (null — К7); en — server без поля справочника", async () => {
    const body = (await get("/v1/languages")).json();
    const uz = body.pairs.find((p: Obj) => p.pair_id === "ru-uz");
    expect(uz).toEqual({
      pair_id: "ru-uz", source: "ru", target: "uz", title: L("Узбекский (объяснения на русском)"), status: "published", available: true,
      level_labels: null, features: NONE, voice: null,
    });
    expect(body.pairs.find((p: Obj) => p.pair_id === "ru-en").voice).toBe("server");
    expect(body.pairs.find((p: Obj) => p.pair_id === "ru-zh").voice).toBeNull();
    expect(body.pairs.find((p: Obj) => p.pair_id === "en-uz")).toMatchObject({ available: false, voice: null });
    // три доступных языка, английский первым
    expect(body.pairs.filter((p: Obj) => p.available).map((p: Obj) => p.pair_id)).toEqual(["ru-en", "ru-uz", "ru-zh"]);
  });

  it("голос включён в «Языках» (catalog voice server / device) — так и отдаётся; ui_locales не уходит ученику", async () => {
    await h.close();
    h = await makeHarness({ RATE_LIMIT_USER_PER_MIN: "1000", PAIRS_CACHE_SECONDS: "0" });
    s = await login(h);
    h.fake.setAge(s.userId, "18+");
    h.fake.onboard(s.userId);
    publishUz("server");
    let uz = (await get("/v1/languages")).json().pairs.find((p: Obj) => p.pair_id === "ru-uz");
    expect(uz.voice).toBe("server");
    expect(uz).not.toHaveProperty("ui_locales");
    setVoice("ru-uz", "device");
    uz = (await get("/v1/languages")).json().pairs.find((p: Obj) => p.pair_id === "ru-uz");
    expect(uz.voice).toBe("device");
    // голос не по контракту — пара отброшена (строгий кодек справочника), остальные пары на месте
    setVoice("ru-uz", "cloud");
    const pairs = (await get("/v1/languages")).json().pairs.map((p: Obj) => p.pair_id);
    expect(pairs).not.toContain("ru-uz");
    expect(pairs).toContain("ru-en");
  });

  it("детский профиль ru-uz не видит (аудитории пары); смена на ru-uz ребёнком — 409 PAIR_NOT_AVAILABLE learning-plan как есть", async () => {
    const child = h.fake.addChild(s.userId, "Мадина", "6-9");
    h.fake.onboard(child);
    const kid = await switchTo(h, s, child);
    const body = (await get("/v1/languages", kid.access)).json();
    expect(body.pairs.map((p: Obj) => p.pair_id)).not.toContain("ru-uz");
    h.fake.override("learningPlan", "PATCH", "/internal/v1/me/plan", () => domainError(409, "PAIR_NOT_AVAILABLE", { pair_id: "ru-uz" }));
    const res = await put("/v1/languages/active", { pair_id: "ru-uz" }, kid.access);
    expect([res.statusCode, res.json().code, res.json().details]).toEqual([409, "PAIR_NOT_AVAILABLE", { pair_id: "ru-uz" }]);
    expect(h.fake.callsTo("learningPlan", "PATCH", "/internal/v1/me/plan").at(-1)!.query).toEqual({ audience: "kids" });
  });

  it("смена en → uz → zh → en: пара плана во всех вызовах (уроки, словарь, наборы, диагностика)", async () => {
    expect((await put("/v1/languages/active", { pair_id: "ru-uz" })).json().active_pair_id).toBe("ru-uz");
    await get("/v1/memory/overview");
    await get("/v1/plan/trajectory");
    await get("/v1/diagnostics/state");
    expect(h.fake.callsTo("memory", "GET", "/internal/v1/overview").at(-1)?.query?.pair_id).toBe("ru-uz");
    expect(h.fake.callsTo("learningPlan", "GET", "/internal/v1/plan/trajectory").at(-1)?.query?.pair_id).toBe("ru-uz");
    expect((await put("/v1/languages/active", { pair_id: "ru-zh" })).json().active_pair_id).toBe("ru-zh");
    expect((await put("/v1/languages/active", { pair_id: "ru-en" })).json().active_pair_id).toBe("ru-en");
    expect(h.fake.callsTo("learningPlan", "PATCH", "/internal/v1/me/plan").map((c) => (c.body as Obj).course_pair)).toEqual(["ru-uz", "ru-zh", "ru-en"]);
  });

  it("дуэли и уроки вдвоём на ru-uz — 409 до вызова доменов; медиатека и чтение — пустые списки", async () => {
    expect((await put("/v1/languages/active", { pair_id: "ru-uz" })).statusCode).toBe(200);
    const duel = await post("/v1/game/duels", { opponent_member_id: "mb_" + "a".repeat(22) }, idem());
    expect([duel.statusCode, duel.json().code, duel.json().details]).toEqual([409, "DUELS_NOT_AVAILABLE", { pair_id: "ru-uz" }]);
    expect(h.fake.callsTo("gamification", "POST", "/internal/v1/game/duels")).toHaveLength(0);
    const room = await post("/v1/pair-rooms", { partner_member_id: "mb_" + "b".repeat(22), pair_id: "ru-uz", scenario_id: "uz-sc-a1-01-tanishuv", start: "now" }, idem());
    expect([room.statusCode, room.json().code, room.json().details]).toEqual([409, "PAIR_NOT_AVAILABLE", { pair_id: "ru-uz" }]);
  });
});

describe("SESSION_ACTIVE: пара занятия по его языку (§8)", () => {
  it("урок uz при активной ru-zh → pair_id ru-uz (опубликованная с source ru), а не en-uz из справочника", async () => {
    expect((await put("/v1/languages/active", { pair_id: "ru-zh" })).statusCode).toBe(200);
    const started = await post(`/v1/lessons/${MICRO_LESSON}/sessions`, undefined, idem());
    expect(started.statusCode, started.body).toBe(201);
    const uzSession = { ...started.json(), lang: "uz" };
    h.fake.override("lessons", "GET", "/internal/v1/sessions/active", () => json(200, { session: uzSession }));
    const res = await put("/v1/languages/active", { pair_id: "ru-en" });
    expect(res.statusCode, res.body).toBe(409);
    expect(res.json()).toMatchObject({ code: "SESSION_ACTIVE", details: { source: "lesson", pair_id: "ru-uz", session_id: uzSession.session_id } });
    // переход на сам узбекский занятию uz не мешает
    expect((await put("/v1/languages/active", { pair_id: "ru-uz" })).statusCode).toBe(200);
    // теперь активна ru-uz: урок uz мешает переходу на китайский, пара — текущая
    const back = await put("/v1/languages/active", { pair_id: "ru-zh" });
    expect([back.statusCode, back.json().details.pair_id]).toEqual([409, "ru-uz"]);
  });

  it("catalog недоступен — последний полученный справочник: пара занятия uz — ru-uz", async () => {
    expect((await put("/v1/languages/active", { pair_id: "ru-zh" })).statusCode).toBe(200);
    const sid = randomUUID();
    const started = await post(`/v1/lessons/${MICRO_LESSON}/sessions`, undefined, idem());
    const uzSession = { ...started.json(), session_id: sid, lang: "uz" };
    h.fake.override("lessons", "GET", "/internal/v1/sessions/active", () => json(200, { session: uzSession }));
    h.fake.content.pairs.splice(0, h.fake.content.pairs.length);
    h.fake.down.add("catalog");
    const res = await put("/v1/languages/active", { pair_id: "ru-en" });
    expect([res.statusCode, res.json().details?.pair_id]).toEqual([409, "ru-uz"]);
  });
});

describe("озвучка узбекского (AT-136, К7)", () => {
  it("uz-UZ / uz-UZ-m — латиница с любыми апострофами уходит в tts; кириллица, иероглифы, без латинской буквы — 422", async () => {
    let body: Obj | null = null;
    h.fake.override("tts", "POST", "/internal/v1/speech", (r) => {
      body = r.body;
      return new Response(new Uint8Array(FAKE_MP3), { status: 200, headers: { "content-type": "audio/mpeg" } });
    });
    const ok = await post("/v1/speech", { text: "  Oʻzbekiston   — goʻzal! ", variant: "uz-UZ" });
    expect(ok.statusCode, ok.body).toBe(200);
    expect(body).toEqual({ text: "Oʻzbekiston — goʻzal!", variant: "uz-UZ", speed: "normal" });
    expect((await post("/v1/speech", { text: "san'at, ma’no", variant: "uz-UZ-m", speed: "slow" })).statusCode).toBe(200);
    expect(body).toEqual({ text: "san'at, ma’no", variant: "uz-UZ-m", speed: "slow" });
    for (const [text, variant] of [["Салом", "uz-UZ"], ["salom дўст", "uz-UZ"], ["salom 你好", "uz-UZ-m"], ["123 !", "uz-UZ"], ["ʻʼ", "uz-UZ"], ["Ғ", "uz-UZ"]] as const) {
      const res = await post("/v1/speech", { text, variant });
      expect([res.statusCode, res.json().code], `${variant} ${text}`).toEqual([422, "TEXT_INVALID"]);
    }
    expect((await post("/v1/speech", { text: "salom", variant: "uz-Cyrl" })).statusCode).toBe(422);
    // английский и китайский — прежние правила
    expect(normalizeSpeechText("salom", "en-GB")).toBe("salom");
    expect(normalizeSpeechText("你好", "zh-CN")).toBe("你好");
    expect(normalizeSpeechText("salom", "zh-CN")).toBeNull();
  });

  it("503 VOICE_UNAVAILABLE / VOICE_NOT_PREPARED tts — клиенту как есть {variant}; прочие 503 — SPEECH_UNAVAILABLE", async () => {
    h.fake.override("tts", "POST", "/internal/v1/speech", () => domainError(503, "VOICE_UNAVAILABLE", { variant: "uz-UZ" }));
    let res = await post("/v1/speech", { text: "salom", variant: "uz-UZ" });
    expect([res.statusCode, res.json().code, res.json().details]).toEqual([503, "VOICE_UNAVAILABLE", { variant: "uz-UZ" }]);
    h.fake.override("tts", "POST", "/internal/v1/speech", () => domainError(503, "VOICE_NOT_PREPARED"));
    res = await post("/v1/speech", { text: "yaxshi", variant: "uz-UZ-m" });
    expect([res.statusCode, res.json().code, res.json().details]).toEqual([503, "VOICE_NOT_PREPARED", { variant: "uz-UZ-m" }]);
    h.fake.override("tts", "POST", "/internal/v1/speech", () => domainError(503, "INTERNAL_ERROR"));
    res = await post("/v1/speech", { text: "yaxshi", variant: "uz-UZ" });
    expect([res.statusCode, res.json().code]).toEqual([503, "SPEECH_UNAVAILABLE"]);
    // английский и китайский — прежний SPEECH_UNAVAILABLE даже при коде голоса от tts (ревью бэкенда 🟢11)
    h.fake.override("tts", "POST", "/internal/v1/speech", () => domainError(503, "VOICE_UNAVAILABLE", { variant: "zh-CN" }));
    res = await post("/v1/speech", { text: "你好", variant: "zh-CN" });
    expect([res.statusCode, res.json().code]).toEqual([503, "SPEECH_UNAVAILABLE"]);
  });
});

describe("строгие кодеки узбекского (lang uz, голоса uz)", () => {
  const SID = randomUUID();
  const base = { step_id: "s3", stage: "words", position: 1, stage_total: 6 };

  it("задание урока lang uz (варианты по-русски, К5), знакомство, ролевая игра с голосом uz-UZ-m", async () => {
    h.fake.override("lessons", "GET", `/internal/v1/sessions/${SID}/current`, () =>
      json(200, {
        ...base, type: "item", hint_available: false, hints_used: 0, graded_later: false,
        item: { item_id: "mc1", item_type: "meaning_choice", instruction: RU("Что значит слово?"), prompt_en: "rahmat", options: ["спасибо", "привет", "да"],
                speech_text: null, pairs: null, easy: false, auto_hint: null, practice: true, lang: "uz" },
      }),
    );
    const step = (await get(`/v1/sessions/${SID}/current`)).json();
    expect([step.item.lang, step.item.instruction, step.item.options]).toEqual(["uz", RU("Что значит слово?"), ["спасибо", "привет", "да"]]);
    expect(step.item).not.toHaveProperty("prompt_pinyin");

    h.fake.override("lessons", "GET", `/internal/v1/sessions/${SID}/current`, () =>
      json(200, { ...base, type: "word_intro", group: 1, groups: 1, lang: "uz", words: [{ word_id: "w1", en: "oʻn", gloss: RU("десять"), example_en: "Oʻn olma.", example_gloss: RU("Десять яблок."), speech_text: "oʻn" }] }),
    );
    expect((await get(`/v1/sessions/${SID}/current`)).json()).toEqual({
      ...base, type: "word_intro", group: 1, groups: 1, lang: "uz", words: [{ word_id: "w1", en: "oʻn", gloss: RU("десять"), example_en: "Oʻn olma.", example_gloss: RU("Десять яблок."), speech_text: "oʻn" }],
    });

    h.fake.override("lessons", "GET", `/internal/v1/sessions/${SID}/current`, () =>
      json(200, {
        ...base, stage: "roleplay", type: "roleplay", node_id: "n1", character: { id: "aziz", name: "Aziz", role: RU("продавец"), voice: "uz-UZ-m" },
        line_en: "Nima olasiz?", gloss: RU("Что возьмёте?"), choices: [{ choice_id: "c1", text_en: "Choy, iltimos." }], free_text_allowed: true,
        hint_available: false, hints_used: 0, history: [], unclear_attempts: 0, choices_first: false, lang: "uz",
      }),
    );
    const rp = (await get(`/v1/sessions/${SID}/current`)).json();
    expect([rp.character.voice, rp.lang, rp.choices[0].text_en]).toEqual(["uz-UZ-m", "uz", "Choy, iltimos."]);
    // язык не по контракту — 503 (строгий кодек), как и раньше
    h.fake.override("lessons", "GET", `/internal/v1/sessions/${SID}/current`, () =>
      json(200, { ...base, type: "word_intro", group: 1, groups: 1, lang: "kk", words: [] }),
    );
    expect((await get(`/v1/sessions/${SID}/current`)).statusCode).toBe(503);
  });

  it("свободный ответ кириллицей: 422 ANSWER_INVALID {field: text, reason: script} lessons — клиенту как есть", async () => {
    h.fake.override("lessons", "POST", `/internal/v1/sessions/${SID}/steps/s3`, () => domainError(422, "ANSWER_INVALID", { field: "text", reason: "script" }));
    const res = await post(`/v1/sessions/${SID}/steps/s3`, { text: "Чой, илтимос" });
    expect([res.statusCode, res.json().code, res.json().details]).toEqual([422, "ANSWER_INVALID", { field: "text", reason: "script" }]);
  });

  it("сессия урока lang uz; задание «Повторения» uz — ввод, голос uz-UZ; сессия повторения ru-uz", async () => {
    const started = (await post(`/v1/lessons/${MICRO_LESSON}/sessions`, undefined, idem())).json();
    const id = started.session_id as string;
    h.fake.override("lessons", "GET", `/internal/v1/sessions/${id}`, () => json(200, { ...started, title: RU("Салом!"), lang: "uz" }));
    const sess = await get(`/v1/sessions/${id}`);
    expect(sess.statusCode, sess.body).toBe(200);
    expect([sess.json().lang, sess.json().title]).toEqual(["uz", RU("Салом!")]);

    const RID = randomUUID();
    const prompt = { text_en: null, gloss: RU("сын"), example_en: null, example_gap: "Mening … bor.", speech_text: null, explanation: null, evidence: null, instruction: null, prompt_en: null };
    h.fake.override("memory", "GET", `/internal/v1/review-sessions/${RID}/current`, () =>
      json(200, { task_id: randomUUID(), index: 1, total: 3, card_id: randomUUID(), check: null, type: "typed", prompt, options: [], tiles: [], answer_kind: "text", hints: ["first_letter", "reveal"], hints_used: [], voice: "uz-UZ", lang: "uz" }),
    );
    const task = await get(`/v1/memory/review-sessions/${RID}/current`);
    expect(task.statusCode, task.body).toBe(200);
    expect([task.json().type, task.json().lang, task.json().voice, task.json().prompt.gloss]).toEqual(["typed", "uz", "uz-UZ", RU("сын")]);
  });
});

describe("справочник пар без полей спринта 11 (catalog до спринта 11)", () => {
  it("голос: en — server, прочие — null; локали контента: uz — только ru, прочие — ru и uz", () => {
    expect(pairVoice({ target: "en" })).toBe("server");
    expect(pairVoice({ target: "zh" })).toBeNull();
    expect(pairVoice({ target: "uz" })).toBeNull();
    expect(pairVoice({ target: "uz", voice: "server" })).toBe("server");
    expect(pairVoice({ target: "en", voice: null })).toBeNull();
    expect(pairLocales({ target: "uz" })).toEqual(["ru"]);
    expect(pairLocales({ target: "zh" })).toEqual(["ru", "uz"]);
    expect(pairLocales({ target: "uz", ui_locales: ["ru"] })).toEqual(["ru"]);
  });
});
