/**
 * Спринт 11 «Узбекский язык» через admin-bff (docs/sprint11/INTERNAL_API.md §3.1, §3.3, §3.4, §10; AT-140, AT-141):
 * - агенты `*_uz` (поток E): реестр из 23 агентов проходит строгий кодек, карточка и золотые тесты `*_uz` открываются
 *   (AGENT_ID пути), английские и китайские — как раньше;
 * - узбекский контент проходит кодеки как есть: латиница в каноне апострофов (ʻ U+02BB, ʼ U+02BC) не портится по
 *   дороге, `Localized` пары ru-uz — `{ru, uz: ""}`, голоса uz-UZ / uz-UZ-m, формы слов набора (строгий кодек);
 * - сухая проверка: коды UZ_APOSTROPHE, UZ_SCRIPT, LOCALE_NOT_ALLOWED и предупреждения UZ_SCRIPT_SUSPECT /
 *   UZ_APOSTROPHE_SUSPECT — как есть; ревью ru-uz — отметка UZ передаётся как есть (catalog её игнорирует);
 * - «Языки»: язык uz (голос нет / сервер — рычаг Уточнения 4), пара ru-uz (ui_locales ["ru"], аудитории teens/adults);
 *   422 PAIR_INVALID {field: "ui_locales"} catalog — клиенту как есть (PairInvalidDetails);
 * - словарь ru-uz: пустой UZ перевода проходит в catalog (К5), пустой RU — 422 до catalog; 422 GLOSSARY_INVALID
 *   (LOCALE_MISSING у английской пары, LOCALE_NOT_ALLOWED у ru-uz) — как есть.
 */
import { afterAll, afterEach, beforeEach, describe, expect, it } from "vitest";
import type { AgentRow, PairCard } from "@tilhero/contracts/admin";
import type { KeyWord, ScenarioPayload, WordSetPayload } from "@tilhero/contracts/content";
import {
  AUTHOR_ID,
  agentRowDomain,
  browser,
  closeRedis,
  contentVersion,
  domainError,
  json,
  languageRow,
  loginAs,
  makeHarness,
  pairCard,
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
const send = (s: Session, method: "POST" | "PUT" | "PATCH", url: string, payload: unknown, extra: Record<string, string> = {}) =>
  h.app.inject({ method, url, headers: browser(s, extra), payload: payload as object });
const C = "/admin/v1/content";
const R = (ru: string) => ({ ru, uz: "" });

/* ---------------------------------------------------------------- образцы (как сид uz-core) */

const keyWord: KeyWord = { en: "yoʻq", gloss: R("нет"), example_en: "Yoʻq, rahmat." };
const lessonUz = {
  lesson_id: "uz-l-a0-01-salom",
  course_id: "uz-core",
  title: R("Salom! Первые слова"),
  key_words: [keyWord, { en: "sanʼat", gloss: R("искусство"), example_en: "Bu moʼjiza — sanʼat!" }],
  examples: [{ en: "Oʻzbekiston — goʻzal.", gloss: R("Узбекистан красив.") }],
  control_items: [{ item_id: "c1", type: "gap_fill", skill_id: "uz.a0.function.greet", instruction: R("Вставьте слово"), prompt_en: "___, rahmat.", options: [], answer: ["yoʻq"] }],
};
const scenarioUz: Partial<ScenarioPayload> = {
  scenario_id: "uz-sc-a0-01-salom",
  pair_id: "ru-uz",
  characters: [
    { id: "dilnoza", name: "Dilnoza", role: R("Соседка"), voice: "uz-UZ" },
    { id: "aziz", name: "Aziz", role: R("Сосед"), voice: "uz-UZ-m" },
  ],
};
function uzSet(p: Partial<WordSetPayload> = {}): WordSetPayload {
  return {
    set_id: "uz-ws-a1-oila",
    course_id: "uz-core",
    title: R("Семья"),
    description: R("Мама, папа, братья и сёстры"),
    category: "topic",
    part_of_speech: null,
    topic: "family",
    level: "A1",
    audience: ["teens", "adults"],
    icon: "family",
    order: 3,
    words: Array.from({ length: 8 }, (_, i) => ({
      word_id: i ? `ogil-${i}` : "ogil",
      en: "oʻgʻil",
      part_of_speech: "noun" as const,
      forms: ["oʻgʻli"],
      gloss: R("сын"),
      example_en: "Uning oʻgʻli maktabda.",
      example_gloss: R("Его сын в школе."),
    })),
    ...p,
  };
}

/* ---------------------------------------------------------------- агенты *_uz (поток E) */

describe("агенты *_uz: реестр из 23 агентов, черновики без опубликованной версии", () => {
  it("реестр проходит строгий кодек; карточка и золотые тесты uz-агента открываются", async () => {
    const { s } = await loginAs(h, "methodist");
    const zh = ["teaching_coach_zh", "conversation_partner_zh", "independent_evaluator_zh"];
    const uz = ["teaching_coach_uz", "conversation_partner_uz", "independent_evaluator_uz"];
    const ids = [
      "learning_orchestrator", "diagnostic_assessor", "curriculum_planner", "teaching_coach", "conversation_partner", "independent_evaluator",
      "error_analyst", "spaced_repetition_coach", "pronunciation_coach", "evening_review_coach", "safety_quality_gate", "cooperative_lesson_coach",
      "gameplay_director", "duel_host", "referral_integrity_reviewer", "media_lesson_designer", "language_pathway_advisor", ...zh, ...uz,
    ];
    const draft = (agent_id: string) =>
      agentRowDomain({ agent_id, rollout: { agent_id, published_version: null, canary_version: null, canary_percent: 0, previous_version: null }, published: null, draft_version: 1, last_test_run: null, calls_7d: 0, unavailable_pct_7d: null });
    h.fake.on("aiGateway", "GET", "/admin/v1/ai/agents", () =>
      json(200, { items: ids.map((agent_id) => (agent_id.endsWith("_zh") || agent_id.endsWith("_uz") ? draft(agent_id) : agentRowDomain({ agent_id, rollout: { agent_id, published_version: 1, canary_version: null, canary_percent: 0, previous_version: null } }))) }),
    );
    const res = await get(s, "/admin/v1/ai/agents");
    expect(res.statusCode).toBe(200);
    const items = (res.json() as { items: AgentRow[] }).items;
    expect(items).toHaveLength(23);
    expect(items.filter((a) => a.agent_id.endsWith("_uz")).map((a) => [a.agent_id, a.published, a.draft_version])).toEqual(uz.map((id) => [id, null, 1]));
    for (const id of uz) {
      expect((await get(s, `/admin/v1/ai/agents/${id}`)).statusCode, id).not.toBe(422);
      expect((await get(s, `/admin/v1/ai/agents/${id}/golden-cases`)).statusCode, id).not.toBe(422);
    }
    // агент не из контракта — по-прежнему 422 до ai-gateway
    expect((await get(s, "/admin/v1/ai/agents/conversation_partner_kk")).statusCode).toBe(422);
  });
});

/* ---------------------------------------------------------------- узбекский контент: кодеки как есть */

describe("узбекский контент проходит admin-bff как есть (канон апострофов, пустой UZ у ru-uz, голоса uz-*)", () => {
  it("урок и сценарий: черновик и правка — в catalog без изменений; версия от catalog — те же байты (ʻ ʼ не портятся)", async () => {
    const { s } = await loginAs(h, "methodist");
    for (const [kind, key, payload] of [
      ["lesson", "uz-l-a0-01-salom", lessonUz],
      ["scenario", "uz-sc-a0-01-salom", scenarioUz],
    ] as const) {
      const created = await send(s, "POST", `${C}/${kind}`, { payload });
      expect(created.statusCode, kind).toBe(201);
      expect(h.fake.callsTo("catalog", "POST", `${C}/${kind}`)[0]!.body, kind).toEqual({ payload });
      h.fake.on("catalog", "GET", `${C}/${kind}/${key}/versions/2`, () => json(200, contentVersion({ kind, key, payload })));
      const read = await get(s, `${C}/${kind}/${key}/versions/2`);
      expect(read.statusCode, kind).toBe(200);
      expect(read.json().payload, kind).toEqual(payload);
    }
    const v = (await get(s, `${C}/lesson/uz-l-a0-01-salom/versions/2`)).json();
    expect(v.payload.key_words[0].en).toBe("yoʻq");
    expect(v.payload.key_words[1].example_en).toBe("Bu moʼjiza — sanʼat!");
    expect(v.payload.title).toEqual({ ru: "Salom! Первые слова", uz: "" });
  });

  it("набор слов (строгий кодек): формы, пустой UZ у переводов — в catalog как есть; ответ — строго по контракту", async () => {
    const { s } = await loginAs(h, "methodist");
    const WS = `${C}/word_set`;
    const created = await send(s, "POST", WS, { payload: uzSet() });
    expect(created.statusCode).toBe(201);
    expect(h.fake.callsTo("catalog", "POST", WS)[0]!.body).toEqual({ payload: uzSet() });
    expect(created.json().payload).toEqual(uzSet());
    // у слов uz полей пиньиня нет — ключей нет и в ответе
    expect(created.json().payload.words[0]).not.toHaveProperty("pinyin");
    // форм больше схемы (8) → 422 до catalog
    const many = uzSet({ words: [{ ...uzSet().words[0]!, forms: Array.from({ length: 9 }, (_, i) => `f${i}`) }] });
    const bad = await send(s, "POST", WS, { payload: many });
    expect(bad.statusCode).toBe(422);
    expect(bad.json()).toMatchObject({ code: "VALIDATION_ERROR", details: { in: "body", field: "payload.words.0.forms" } });
    expect(h.fake.callsTo("catalog", "POST", WS)).toHaveLength(1);
  });

  it("сухая проверка: коды uz и предупреждения — как есть; ok от предупреждений не зависит", async () => {
    const { s } = await loginAs(h, "methodist");
    const path = `${C}/lesson/uz-l-a0-01-salom/versions/2/validate`;
    const errors = [
      { path: "payload.key_words[0].en", code: "UZ_APOSTROPHE", message: "Апостроф не по канону: oʻ, gʻ — ʻ (U+02BB), тутук — ʼ (U+02BC) — «Привести апострофы»" },
      { path: "payload.examples[1].en", code: "UZ_SCRIPT", message: "Узбекский текст — только латиницей, без кириллицы" },
      { path: "payload.goal.uz", code: "LOCALE_NOT_ALLOWED", message: "Для пары ru-uz тексты ученику — только на русском: перевод на узбекский выдаёт ответ (К5). Очистите поле UZ" },
      { path: "payload.key_words[5].example_en", code: "EXAMPLE_NO_WORD", message: "В примере нет слова «demoq» или его формы (с учётом аффиксов)" },
    ];
    const warnings = [
      { path: "payload.examples[2].en", code: "UZ_SCRIPT_SUSPECT", message: "Буква c в узбекском — только в ch (кроме имён и брендов): проверьте написание" },
      { path: "payload.examples[3].en", code: "UZ_APOSTROPHE_SUSPECT", message: "ʼ после o/g — обычно это oʻ/gʻ (ʻ U+02BB); тутук после o — в moʼjiza, moʼtadil, moʼmin…" },
    ];
    h.fake.on("catalog", "POST", path, () => json(200, { ok: false, errors, warnings }));
    expect((await send(s, "POST", path, {})).json()).toEqual({ ok: false, errors, warnings });
    h.fake.on("catalog", "POST", path, () => json(200, { ok: true, errors: [], warnings }));
    expect((await send(s, "POST", path, {})).json()).toEqual({ ok: true, errors: [], warnings });
    // отправка на проверку: 422 CONTENT_INVALID catalog с кодами uz — клиенту как есть
    const submit = `${C}/lesson/uz-l-a0-01-salom/versions/2/submit`;
    h.fake.on("catalog", "POST", submit, () => domainError(422, "CONTENT_INVALID", { errors }));
    const r = await send(s, "POST", submit, {});
    expect(r.statusCode).toBe(422);
    expect(r.json()).toMatchObject({ code: "CONTENT_INVALID", details: { errors } });
  });
});

/* ---------------------------------------------------------------- языки и пары */

describe("«Языки»: язык uz с рычагом голоса, пара ru-uz (ui_locales RU, аудитории), PAIR_INVALID {field: ui_locales}", () => {
  const uz = languageRow({ code: "uz", name: { ru: "Узбекский", uz: "Oʻzbek tili", en: "Uzbek" }, script: "Latn", variants: ["uz-UZ"], tts: null, limitations: "Озвучка — после выбора модели; проверки произношения нет" });
  const ruUz = pairCard({ pair_id: "ru-uz", target: "uz", ui_locales: ["ru"], title: { ru: "Узбекский (объяснения на русском)", uz: "Oʻzbek tili (rus tilida tushuntirish)" }, course_id: "uz-core", audiences: ["teens", "adults"] });

  it("GET: язык uz без голоса и пара ru-uz с ui_locales [ru] и аудиториями — строго, как есть", async () => {
    const { s } = await loginAs(h, "methodist");
    h.fake.on("catalog", "GET", "/admin/v1/languages", () => json(200, { items: [languageRow({ tts: { provider: "server", voices: ["en-GB", "en-US"] } }), uz] }));
    const langs = (await get(s, "/admin/v1/languages")).json() as { items: Array<{ code: string; tts: unknown }> };
    expect(langs.items.map((l) => [l.code, l.tts])).toEqual([["en", { provider: "server", voices: ["en-GB", "en-US"] }], ["uz", null]]);
    h.fake.on("catalog", "GET", "/admin/v1/language-pairs", () => json(200, { items: [pairCard(), ruUz] }));
    const pairs = ((await get(s, "/admin/v1/language-pairs")).json() as { items: PairCard[] }).items;
    expect(pairs.map((p) => [p.pair_id, p.ui_locales, p.audiences ?? "all"])).toEqual([["ru-en", ["ru", "uz"], "all"], ["ru-uz", ["ru"], ["teens", "adults"]]]);
    // локаль не из перечисления — ответ домена испорчен
    h.fake.on("catalog", "GET", "/admin/v1/language-pairs", () => json(200, { items: [pairCard({ ui_locales: ["kk"] })] }));
    expect((await get(s, "/admin/v1/language-pairs")).statusCode).toBe(503);
  });

  it("PUT: голос uz «сервер» и обратно «нет» (Уточнение 4); пара ru-uz с ui_locales [ru] — в catalog как есть", async () => {
    const { s } = await loginAs(h, "super_admin");
    await stepUp(h, s);
    // пара уже опубликована (catalog 0010): правка — без проверки публикации
    h.fake.on("catalog", "GET", "/admin/v1/language-pairs", () => json(200, { items: [pairCard(), ruUz] }));
    const on = { ...uz, tts: { provider: "server", voices: ["uz-UZ", "uz-UZ-m"] } };
    expect((await send(s, "PUT", "/admin/v1/languages/uz", on)).statusCode).toBe(200);
    expect(h.fake.callsTo("catalog", "PUT", "/admin/v1/languages/uz").at(-1)!.body).toEqual(on);
    expect((await send(s, "PUT", "/admin/v1/languages/uz", uz)).statusCode).toBe(200);
    expect(h.fake.callsTo("catalog", "PUT", "/admin/v1/languages/uz").at(-1)!.body).toMatchObject({ tts: null });
    const { readiness: _r, learners: _l, updated_by: _u, ...pair } = ruUz;
    const body = { ...pair, reason: "Пилот узбекского — только взрослые", audiences: ["adults"] };
    const ok = await send(s, "PUT", "/admin/v1/language-pairs/ru-uz", body);
    expect(ok.statusCode).toBe(200);
    expect(h.fake.callsTo("catalog", "PUT", "/admin/v1/language-pairs/ru-uz").at(-1)!.body).toEqual(body);
    // пустой список локалей или чужая локаль — 422 до catalog
    for (const ui_locales of [[], ["kk"], ["ru", "ru"]]) {
      const r = await send(s, "PUT", "/admin/v1/language-pairs/ru-uz", { ...body, ui_locales });
      expect(r.statusCode, JSON.stringify(ui_locales)).toBe(422);
    }
  });

  it("смена ui_locales у пары с курсом: 422 PAIR_INVALID {field: ui_locales} catalog — клиенту как есть", async () => {
    const { s } = await loginAs(h, "super_admin");
    await stepUp(h, s);
    h.fake.on("catalog", "GET", "/admin/v1/language-pairs", () => json(200, { items: [pairCard(), ruUz] }));
    h.fake.on("catalog", "PUT", "/admin/v1/language-pairs/ru-uz", () => domainError(422, "PAIR_INVALID", { field: "ui_locales" }));
    const { readiness: _r, learners: _l, updated_by: _u, ...pair } = ruUz;
    const r = await send(s, "PUT", "/admin/v1/language-pairs/ru-uz", { ...pair, ui_locales: ["ru", "uz"], reason: "Добавить узбекский перевод" });
    expect(r.statusCode).toBe(422);
    expect(r.json()).toMatchObject({ code: "PAIR_INVALID", details: { field: "ui_locales" } });
  });
});

/* ---------------------------------------------------------------- ревью и словарь ru-uz (К5) */

describe("ревью и словарь пары ru-uz (К5): отметка и перевод UZ", () => {
  it("ревью: отметка UZ передаётся в catalog как есть (у ru-uz её ставит система)", async () => {
    h.fake.addStaff({ role: "methodist", staff_id: "4e9f5a6b-7c8d-4e0f-9a1b-2c3d4e5f6a7b", display_name: "Камила" });
    const { s } = await loginAs(h, "methodist", { staff_id: "4e9f5a6b-7c8d-4e0f-9a1b-2c3d4e5f6a7b" });
    const path = `${C}/lesson/uz-l-a0-01-salom/versions/1/review`;
    h.fake.on("catalog", "POST", path, () => json(200, contentVersion({ kind: "lesson", key: "uz-l-a0-01-salom", payload: lessonUz, status: "approved" })));
    const body = { decision: "approve", note: "Апострофы и латиница проверены", locale_checks: { ru: "checked", uz: "checked" } };
    const r = await send(s, "POST", path, body);
    expect(r.statusCode).toBe(200);
    expect(h.fake.callsTo("catalog", "POST", path).at(-1)!.body).toEqual(body);
  });

  it("словарь: перевод {ru, uz: \"\"} пары ru-uz — в catalog; пустой RU — 422 до catalog; GLOSSARY_INVALID — как есть", async () => {
    const { s } = await loginAs(h, "methodist");
    const G = "/admin/v1/glossary";
    const entry = { pair_id: "ru-uz", lemma: "kitob", forms: ["kitob", "kitobni"], part_of_speech: "noun", gloss: { ru: "книга", uz: "" }, example_en: "Bu mening kitobim.", reason: null };
    const ok = await send(s, "POST", G, entry, { "idempotency-key": "gloss-uz-0001" });
    expect(ok.statusCode).not.toBe(422);
    expect(h.fake.callsTo("catalog", "POST", G).at(-1)!.body).toEqual(entry);
    const before = h.fake.callsTo("catalog", "POST", G).length;
    const noRu = await send(s, "POST", G, { ...entry, gloss: { ru: "", uz: "" } }, { "idempotency-key": "gloss-uz-0002" });
    expect(noRu.statusCode).toBe(422);
    expect(noRu.json()).toMatchObject({ code: "VALIDATION_ERROR" });
    expect(h.fake.callsTo("catalog", "POST", G)).toHaveLength(before);
    // английская пара с пустым UZ — решает catalog (спринт 11): 422 GLOSSARY_INVALID LOCALE_MISSING с путём
    h.fake.on("catalog", "POST", G, () => domainError(422, "GLOSSARY_INVALID", { errors: [{ path: "gloss.uz", code: "LOCALE_MISSING", message: "Пустой перевод на UZ" }] }));
    const en = await send(s, "POST", G, { ...entry, pair_id: "ru-en", lemma: "book", forms: ["book"], example_en: null }, { "idempotency-key": "gloss-uz-0003" });
    expect(en.statusCode).toBe(422);
    expect(en.json()).toMatchObject({ code: "GLOSSARY_INVALID", details: { errors: [{ path: "gloss.uz", code: "LOCALE_MISSING" }] } });
    // ru-uz с UZ-переводом — LOCALE_NOT_ALLOWED catalog, как есть
    h.fake.on("catalog", "POST", G, () => domainError(422, "GLOSSARY_INVALID", { errors: [{ path: "gloss.uz", code: "LOCALE_NOT_ALLOWED", message: "Для пары ru-uz тексты ученику — только на русском" }] }));
    const banned = await send(s, "POST", G, { ...entry, gloss: { ru: "книга", uz: "kitob" } }, { "idempotency-key": "gloss-uz-0004" });
    expect(banned.json()).toMatchObject({ code: "GLOSSARY_INVALID", details: { errors: [{ code: "LOCALE_NOT_ALLOWED" }] } });
  });
});
