/**
 * Спринт 10 «Китайский язык» через admin-bff (docs/sprint10/INTERNAL_API.md §1.1–§1.3, §6, §9; AT-127):
 * - поля §1.2 проходят кодеки как есть: урок (pinyin / example_pinyin / example_tokens ключевых слов, pinyin / tokens
 *   примеров, prompt_pinyin / options_pinyin заданий), сценарий (pair_id, голоса zh-CN / zh-CN-m, line_pinyin,
 *   examples_pinyin), курс (level_labels) — тело JSON-объектом; набор слов — строгим кодеком WordSetPayload (pinyin,
 *   example_pinyin, example_tokens; лишнее или не того типа → 422 до catalog, испорченный ответ → 503);
 * - сухая проверка — необязательные `warnings` (PINYIN_SUSPECT); у английского ответа поля нет;
 * - «Языки»: письменность Hans, аудитории пары (audiences) — в ответе и в теле правки;
 * - агенты `*_zh` (поток E): реестр из 20 агентов проходит строгий кодек.
 */
import { afterAll, afterEach, beforeEach, describe, expect, it } from "vitest";
import type { AgentRow, PairCard } from "@tilhero/contracts/admin";
import type { CoursePayload, Example, KeyWord, ScenarioPayload, WordSetPayload } from "@tilhero/contracts/content";
import {
  AUTHOR_ID,
  agentRowDomain,
  browser,
  closeRedis,
  contentVersion,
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
const send = (s: Session, method: "POST" | "PUT", url: string, payload: unknown) => h.app.inject({ method, url, headers: browser(s), payload: payload as object });
const C = "/admin/v1/content";

/* ---------------------------------------------------------------- образцы (как сид zh-core) */

const keyWord: KeyWord = { en: "老师", gloss: { ru: "учитель", uz: "oʻqituvchi" }, example_en: "老师，您好！", pinyin: "lǎoshī", example_pinyin: "lǎoshī, nín hǎo!", example_tokens: ["老师", "，", "您好", "！"] };
const example: Example = { en: "我是学生。", gloss: { ru: "Я студент.", uz: "Men talabaman." }, pinyin: "wǒ shì xuésheng.", tokens: ["我", "是", "学生", "。"] };
const lessonZh = {
  lesson_id: "zh-l-a1-01-nihao",
  course_id: "zh-core",
  key_words: [keyWord],
  examples: [example],
  control_items: [
    { item_id: "c1", type: "single_choice", skill_id: "zh.a1.function.greet", instruction: { ru: "Выберите", uz: "Tanlang" }, prompt_en: "老师：你好！", options: ["老师好！", "再见！"], answer: 0, prompt_pinyin: "lǎoshī: nǐ hǎo!", options_pinyin: ["lǎoshī hǎo!", "zàijiàn!"] },
  ],
};
const scenarioZh: Partial<ScenarioPayload> = {
  scenario_id: "zh-sc-a1-01-club",
  pair_id: "ru-zh",
  characters: [
    { id: "li", name: "李老师", role: { ru: "Учительница", uz: "Oʻqituvchi" }, voice: "zh-CN" },
    { id: "wang", name: "王明", role: { ru: "Студент", uz: "Talaba" }, voice: "zh-CN-m" },
  ],
  start_node: "start",
  nodes: {
    start: {
      speaker: "li",
      line_en: "你好！我是李老师。",
      line_pinyin: "nǐ hǎo! wǒ shì Lǐ lǎoshī.",
      gloss: { ru: "Здравствуйте! Я учительница Ли.", uz: "Salom! Men Li oʻqituvchiman." },
      hint: null,
      recovery_point: true,
      event: null,
      end: null,
      transitions: [{ intent: "greet", description: { ru: "Поздоровайтесь", uz: "Salomlashing" }, examples_en: ["老师好！"], examples_pinyin: ["lǎoshī hǎo!"], to: "end" }],
    },
  },
};
const courseZh: Partial<CoursePayload> = {
  course_id: "zh-core",
  pair_id: "ru-zh",
  level_start: "A0",
  level_end: "B1",
  module_ids: ["zh-m1-meet"],
  level_labels: { A0: { ru: "Пиньинь и тоны", uz: "Pinyin va tonlar" }, A1: { ru: "HSK 1", uz: "HSK 1" }, A2: { ru: "HSK 2", uz: "HSK 2" }, B1: { ru: "HSK 3", uz: "HSK 3" } },
};

function zhWord(i: number, p: Partial<WordSetPayload["words"][number]> = {}): WordSetPayload["words"][number] {
  const w = [
    ["xuexi", "学习", "xuéxí", "我学习汉语。", "wǒ xuéxí Hànyǔ.", ["我", "学习", "汉语", "。"]],
    ["gongzuo", "工作", "gōngzuò", "她在医院工作。", "tā zài yīyuàn gōngzuò.", ["她", "在", "医院", "工作", "。"]],
  ][i % 2] as [string, string, string, string, string, string[]];
  return {
    word_id: `${w[0]}-${i}`,
    en: w[1],
    part_of_speech: "verb",
    forms: [],
    gloss: { ru: `слово ${i}`, uz: `soʻz ${i}` },
    example_en: w[3],
    example_gloss: { ru: "Пример", uz: "Misol" },
    pinyin: w[2],
    example_pinyin: w[4],
    example_tokens: w[5],
    ...p,
  };
}
function zhSet(p: Partial<WordSetPayload> = {}): WordSetPayload {
  return {
    set_id: "zh-ws-hsk1-verbs",
    course_id: "zh-core",
    title: { ru: "Глаголы HSK 1", uz: "HSK 1 feʼllari" },
    description: { ru: "Действия", uz: "Harakatlar" },
    category: "pos",
    part_of_speech: "verb",
    topic: null,
    level: "A1",
    audience: ["teens", "adults"],
    icon: "verb",
    order: 1,
    words: Array.from({ length: 8 }, (_, i) => zhWord(i)),
    ...p,
  };
}

/* ---------------------------------------------------------------- тела версий: урок, сценарий, курс */

describe("китайский контент: поля §1.2 проходят admin-bff как есть", () => {
  it("урок, сценарий и курс: черновик и правка — в catalog без изменений; версия от catalog — с теми же полями", async () => {
    const { s } = await loginAs(h, "methodist");
    for (const [kind, key, payload] of [
      ["lesson", "zh-l-a1-01-nihao", lessonZh],
      ["scenario", "zh-sc-a1-01-club", scenarioZh],
      ["course", "zh-core", courseZh],
    ] as const) {
      const created = await send(s, "POST", `${C}/${kind}`, { payload });
      expect(created.statusCode, kind).toBe(201);
      expect(h.fake.callsTo("catalog", "POST", `${C}/${kind}`)[0]!.body, kind).toEqual({ payload });
      expect(created.json().payload, kind).toEqual(payload);
      const put = await send(s, "PUT", `${C}/${kind}/${key}/versions/1`, { payload, expected_hash: "a".repeat(64) });
      expect(put.statusCode, kind).toBe(200);
      expect(h.fake.callsTo("catalog", "PUT", `${C}/${kind}/${key}/versions/1`)[0]!.body, kind).toEqual({ payload, expected_hash: "a".repeat(64) });
      h.fake.on("catalog", "GET", `${C}/${kind}/${key}/versions/2`, () => json(200, contentVersion({ kind, key, payload })));
      const read = await get(s, `${C}/${kind}/${key}/versions/2`);
      expect(read.statusCode, kind).toBe(200);
      expect(read.json().payload, kind).toEqual(payload);
    }
    // иероглифы и тоновые знаки не портятся по дороге (NFC, без экранирования)
    const v = (await get(s, `${C}/lesson/zh-l-a1-01-nihao/versions/2`)).json();
    expect(v.payload.key_words[0]).toEqual(keyWord);
    expect(v.payload.examples[0].tokens.join("")).toBe("我是学生。");
  });

  it("английский урок без полей спринта 10 — ответ прежний (новых ключей нет)", async () => {
    const { s } = await loginAs(h, "methodist");
    const payload = { lesson_id: "l-a1-01-greetings", key_words: [{ en: "hello", gloss: { ru: "привет", uz: "salom" }, example_en: "Hello, Tom!" }], examples: [{ en: "Hi!", gloss: { ru: "Привет!", uz: "Salom!" } }] };
    h.fake.on("catalog", "GET", `${C}/lesson/l-a1-01-greetings/versions/1`, () => json(200, contentVersion({ payload })));
    const r = (await get(s, `${C}/lesson/l-a1-01-greetings/versions/1`)).json();
    expect(r.payload).toEqual(payload);
    expect(JSON.stringify(r)).not.toMatch(/pinyin|tokens|level_labels|pair_id/);
  });
});

/* ---------------------------------------------------------------- набор слов: строгий кодек */

describe("набор слов на китайском: строгий кодек WordSetPayload с пиньинем и разбиением", () => {
  const WS = `${C}/word_set`;

  it("черновик и правка с pinyin / example_pinyin / example_tokens — в catalog как есть, ответ — строго по контракту", async () => {
    const { s } = await loginAs(h, "methodist");
    const created = await send(s, "POST", WS, { payload: zhSet() });
    expect(created.statusCode).toBe(201);
    expect(h.fake.callsTo("catalog", "POST", WS)[0]!.body).toEqual({ payload: zhSet() });
    expect(created.json().payload).toEqual(zhSet());
    // null у необязательных полей — допустим на входе (черновик, слово без пиньиня)
    const partial = zhSet({ words: [zhWord(0, { pinyin: null, example_pinyin: null, example_tokens: null })] });
    const put = await send(s, "PUT", `${WS}/zh-ws-hsk1-verbs/versions/1`, { payload: partial, expected_hash: "a".repeat(64) });
    expect(put.statusCode).toBe(200);
    // null необязательного поля в ответе — ключа нет (как у английских слов)
    expect(put.json().payload.words[0]).not.toHaveProperty("pinyin");
    expect(put.json().payload.words[0]).not.toHaveProperty("example_tokens");
  });

  it("не тот тип или предел новых полей → 422 VALIDATION_ERROR с путём, catalog не вызван", async () => {
    const { s } = await loginAs(h, "methodist");
    const cases: Array<[unknown, string]> = [
      [zhSet({ words: [zhWord(0, { pinyin: 3 as never })] }), "payload.words.0.pinyin"],
      [zhSet({ words: [zhWord(0, { pinyin: "a".repeat(241) })] }), "payload.words.0.pinyin"],
      [zhSet({ words: [zhWord(0, { example_tokens: "我 学习" as never })] }), "payload.words.0.example_tokens"],
      [zhSet({ words: [zhWord(0, { example_tokens: Array.from({ length: 31 }, () => "我") })] }), "payload.words.0.example_tokens"],
      [zhSet({ words: [zhWord(0, { example_tokens: ["我", 5 as never] })] }), "payload.words.0.example_tokens.1"],
      [zhSet({ words: [{ ...zhWord(0), tokens: ["我"] } as never] }), "payload.words.0.tokens"],
    ];
    for (const [payload, field] of cases) {
      const res = await send(s, "POST", WS, { payload });
      expect(res.statusCode, field).toBe(422);
      expect(res.json(), field).toMatchObject({ code: "VALIDATION_ERROR", details: { in: "body", field } });
    }
    expect(h.fake.callsTo("catalog", undefined, WS)).toHaveLength(0);
  });

  it("версия набора от catalog: новые поля сохраняются; не того типа → 503", async () => {
    const { s } = await loginAs(h, "methodist");
    const path = `${WS}/zh-ws-hsk1-verbs/versions/2`;
    h.fake.on("catalog", "GET", path, () => json(200, contentVersion({ kind: "word_set", key: "zh-ws-hsk1-verbs", payload: zhSet() })));
    const ok = await get(s, path);
    expect(ok.statusCode).toBe(200);
    expect(ok.json().payload).toEqual(zhSet());
    for (const bad of [zhSet({ words: [zhWord(0, { example_tokens: "我" as never })] }), zhSet({ words: [zhWord(0, { pinyin: ["xue"] as never })] })]) {
      h.fake.on("catalog", "GET", path, () => json(200, contentVersion({ kind: "word_set", key: "zh-ws-hsk1-verbs", payload: bad })));
      const r = await get(s, path);
      expect(r.statusCode).toBe(503);
      expect(r.json()).toMatchObject({ code: "UPSTREAM_UNAVAILABLE", details: { service: "catalog" } });
    }
  });
});

/* ---------------------------------------------------------------- сухая проверка: предупреждения */

describe("сухая проверка: warnings (PINYIN_SUSPECT) — необязательное поле ответа", () => {
  const path = `${C}/lesson/zh-l-a1-01-nihao/versions/2/validate`;

  it("ошибки и предупреждения catalog — как есть; ok от предупреждений не зависит", async () => {
    const { s } = await loginAs(h, "methodist");
    const errors = [
      { path: "payload.key_words[0].pinyin", code: "PINYIN_MISMATCH", message: "«老师»: Слогов пиньиня 1, иероглифов 2 — должно совпадать" },
      { path: "payload.examples[0].tokens", code: "TOKENS_MISMATCH", message: "Склейка слов «我是学。» не совпадает с текстом" },
      { path: "payload.control_items[0].type", code: "ITEM_TYPE_NOT_ALLOWED", message: "Для китайского — только задания с выбором" },
    ];
    const warnings = [{ path: "payload.examples[1].pinyin", code: "PINYIN_SUSPECT", message: "Проверьте тоны и слоги: 好 — hāo (словарь: hǎo, hào)" }];
    h.fake.on("catalog", "POST", path, () => json(200, { ok: false, errors, warnings }));
    expect((await send(s, "POST", path, {})).json()).toEqual({ ok: false, errors, warnings });
    h.fake.on("catalog", "POST", path, () => json(200, { ok: true, errors: [], warnings }));
    expect((await send(s, "POST", path, {})).json()).toEqual({ ok: true, errors: [], warnings });
  });

  it("нет поля или null (английский, catalog прошлой версии) → ключа нет; испорченное предупреждение → 503", async () => {
    const { s } = await loginAs(h, "methodist");
    h.fake.on("catalog", "POST", path, () => json(200, { ok: true, errors: [] }));
    expect((await send(s, "POST", path, {})).json()).toEqual({ ok: true, errors: [] });
    h.fake.on("catalog", "POST", path, () => json(200, { ok: true, errors: [], warnings: null }));
    expect((await send(s, "POST", path, {})).json()).toEqual({ ok: true, errors: [] });
    h.fake.on("catalog", "POST", path, () => json(200, { ok: true, errors: [], warnings: [{ path: "payload.x", code: "pinyin suspect", message: "" }] }));
    const bad = await send(s, "POST", path, {});
    expect(bad.statusCode).toBe(503);
    expect(bad.json()).toMatchObject({ code: "UPSTREAM_UNAVAILABLE", details: { service: "catalog" } });
  });
});

/* ---------------------------------------------------------------- языки и пары */

describe("«Языки»: письменность Hans и аудитории пары", () => {
  const zh = languageRow({ code: "zh", name: { ru: "Китайский", uz: "Xitoy tili", en: "Chinese" }, script: "Hans", variants: ["zh-CN"], tts: { provider: "server", voices: ["zh-CN", "zh-CN-m"] }, limitations: "Проверка произношения — позже" });
  const ruZh = pairCard({ pair_id: "ru-zh", target: "zh", title: { ru: "Китайский (объяснения на русском)", uz: "Xitoy tili (izohlar rus tilida)" }, course_id: "zh-core", audiences: ["teens", "adults"] });

  it("GET: язык Hans и пара с audiences; пара без поля или с null — ключа нет (всем)", async () => {
    const { s } = await loginAs(h, "methodist");
    h.fake.on("catalog", "GET", "/admin/v1/languages", () => json(200, { items: [languageRow(), zh] }));
    const langs = (await get(s, "/admin/v1/languages")).json() as { items: Array<{ code: string; script: string }> };
    expect(langs.items.map((l) => `${l.code}:${l.script}`)).toEqual(["en:Latn", "zh:Hans"]);
    h.fake.on("catalog", "GET", "/admin/v1/language-pairs", () => json(200, { items: [pairCard(), pairCard({ pair_id: "ru-uz", target: "uz", audiences: null }), ruZh] }));
    const pairs = ((await get(s, "/admin/v1/language-pairs")).json() as { items: PairCard[] }).items;
    expect(pairs.map((p) => p.audiences ?? "all")).toEqual(["all", "all", ["teens", "adults"]]);
    expect(pairs[0]).not.toHaveProperty("audiences");
    // аудитория не из перечисления → ответ домена испорчен
    h.fake.on("catalog", "GET", "/admin/v1/language-pairs", () => json(200, { items: [pairCard({ audiences: ["students"] })] }));
    expect((await get(s, "/admin/v1/language-pairs")).statusCode).toBe(503);
  });

  it("PUT: язык zh (Hans) и пара ru-zh с audiences — в catalog как есть; неизвестная письменность или аудитория → 422", async () => {
    const { s } = await loginAs(h, "super_admin");
    await stepUp(h, s);
    const { readiness: _r, learners: _l, updated_by: _u, ...pair } = ruZh;
    const lang = { ...zh };
    expect((await send(s, "PUT", "/admin/v1/languages/zh", lang)).statusCode).toBe(200);
    expect(h.fake.callsTo("catalog", "PUT", "/admin/v1/languages/zh")[0]!.body).toEqual(lang);
    const body: Record<string, unknown> = { ...pair, status: "development", reason: "пара китайского" };
    const ok = await send(s, "PUT", "/admin/v1/language-pairs/ru-zh", body);
    expect(ok.statusCode).toBe(200);
    expect(h.fake.callsTo("catalog", "PUT", "/admin/v1/language-pairs/ru-zh")[0]!.body).toEqual(body);
    expect(ok.json()).toMatchObject({ pair_id: "ru-zh", audiences: ["teens", "adults"] });
    // без поля (как раньше) — тоже можно
    const { audiences: _a, ...legacy } = body;
    expect((await send(s, "PUT", "/admin/v1/language-pairs/ru-zh", legacy)).statusCode).toBe(200);
    expect((await send(s, "PUT", "/admin/v1/languages/zh", { ...lang, script: "Hant" })).json()).toMatchObject({ code: "VALIDATION_ERROR", details: { field: "script" } });
    for (const audiences of [["students"], [], ["teens", "teens"]]) {
      const r = await send(s, "PUT", "/admin/v1/language-pairs/ru-zh", { ...body, audiences });
      expect(r.statusCode, JSON.stringify(audiences)).toBe(422);
    }
  });
});

/* ---------------------------------------------------------------- агенты китайского (поток E) */

describe("агенты *_zh: реестр из 20 агентов, черновики без опубликованной версии", () => {
  it("реестр проходит строгий кодек; карточка zh-агента открывается", async () => {
    const { s } = await loginAs(h, "methodist");
    const zh = ["teaching_coach_zh", "conversation_partner_zh", "independent_evaluator_zh"];
    const ids = [
      "learning_orchestrator", "diagnostic_assessor", "curriculum_planner", "teaching_coach", "conversation_partner", "independent_evaluator",
      "error_analyst", "spaced_repetition_coach", "pronunciation_coach", "evening_review_coach", "safety_quality_gate", "cooperative_lesson_coach",
      "gameplay_director", "duel_host", "referral_integrity_reviewer", "media_lesson_designer", "language_pathway_advisor", ...zh,
    ];
    h.fake.on("aiGateway", "GET", "/admin/v1/ai/agents", () =>
      json(200, {
        items: ids.map((agent_id) =>
          zh.includes(agent_id)
            ? agentRowDomain({ agent_id, rollout: { agent_id, published_version: null, canary_version: null, canary_percent: 0, previous_version: null }, published: null, draft_version: 1, last_test_run: null, calls_7d: 0, unavailable_pct_7d: null })
            : agentRowDomain({ agent_id, rollout: { agent_id, published_version: 1, canary_version: null, canary_percent: 0, previous_version: null } }),
        ),
      }),
    );
    const res = await get(s, "/admin/v1/ai/agents");
    expect(res.statusCode).toBe(200);
    const items = (res.json() as { items: AgentRow[] }).items;
    expect(items).toHaveLength(20);
    expect(items.filter((a) => a.agent_id.endsWith("_zh")).map((a) => [a.agent_id, a.published, a.draft_version])).toEqual(zh.map((id) => [id, null, 1]));
    expect((await get(s, "/admin/v1/ai/agents/conversation_partner_zh")).statusCode).not.toBe(422);
  });
});
