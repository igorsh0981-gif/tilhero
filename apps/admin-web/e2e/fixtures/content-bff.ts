/**
 * Content part of the mock admin-bff (sprint 3): catalog versions and their life cycle (admin.ts «Контент и
 * диагностика»), the scenario test run (port of services/catalog domain/scenario_test.py), rights approval, audio
 * blobs, learners' requests, languages and pairs (PAIR_NOT_READY), diagnostic tests. Permissions and step-up as
 * admin-bff + catalog: content.read / edit / review (not own: 409 SELF_REVIEW) / publish (step-up), media.rights
 * (step-up for rights and decisions; also the only right that reads the requests register), lang.manage (step-up).
 * Sprint 10: the Chinese course (zh-data.ts) — the checks of a payload whose course pair (or scenario pair) is zh are
 * the client mirror of the catalog rules (src/screens/content: zh.ts via validatePayload) with the catalog's codes;
 * the dry run also answers `warnings` (PINYIN_SUSPECT — here: the syllable «hāo», dubious for 好).
 * Sprint 11: the Uzbek course (uz-data.ts) — the pair ru-uz is published with its course (content locales RU only, К5:
 * a UZ text is LOCALE_NOT_ALLOWED, the UZ mark of a review is set by the system), the checks of an Uzbek payload are
 * the client mirror (uz.ts over `@tilhero/contracts/uz`) with the catalog's codes and messages, the dry run answers the
 * warnings UZ_SCRIPT_SUSPECT / UZ_APOSTROPHE_SUSPECT; the content locales of a pair with a course do not change (422
 * PAIR_INVALID {field: "ui_locales"}); the language en has its voice «server» (catalog 0009).
 */
import type { AdminCourseTree, AdminMediaRequest, ContentRow, ContentSummary, ContentVersion, ContentVersionMeta, DiagnosticTestRow, PairCard, Permission, Staff } from "@tilhero/contracts/admin";
import type { ContentKind, Language, LocaleCheck, ReadingPayload, ScenarioPayload, ScenarioTestRun, VersionStatus, WordSetPayload } from "@tilhero/contracts/content";
import { DAY, HOUR, ID, iso } from "./data";
import * as C from "./content-data";
import * as Z from "./zh-data";
import * as U from "./uz-data";
import { validatePayload } from "../../src/screens/content/model";
import { uzWarnings } from "../../src/screens/content/uz";
import { uzKey } from "@tilhero/contracts/uz";

type P = Record<string, unknown>;
interface Ver extends ContentVersion<P> {
  editors: string[];
  run: (ScenarioTestRun & { hash: string }) | null;
}

const KEY_FIELD: Record<ContentKind, string> = { course: "course_id", skill: "skill_id", module: "module_id", lesson: "lesson_id", rubric: "rubric_id", scenario: "scenario_id", media_asset: "asset_id", media_exercise: "exercise_id", reading: "reading_id", word_set: "set_id" };
const KINDS = Object.keys(KEY_FIELD) as ContentKind[];
const ID_RE = /^[a-z0-9][a-z0-9._-]{1,63}$/;

/**
 * The bytes of every stored audio file: an empty ID3v2 tag and four silent MPEG-1 Layer III frames (32 kbit/s, 48 kHz,
 * mono — 96 bytes each). Chromium decodes it (loadedmetadata, ≈ 0.1 s). Sprint 9: the former single truncated frame
 * (414 of 417 bytes) failed in the demuxer ~20 ms after the player appeared; the editor then swapped `ma-player` for
 * `ma-player-err`, and AT-29 «toBeVisible» passed or failed by whether a poll landed in that window (CI 28.11).
 */
const SILENT_MP3 = Buffer.concat([
  Buffer.from([0x49, 0x44, 0x33, 0x03, 0, 0, 0, 0, 0, 0]),
  ...Array.from({ length: 4 }, () => {
    const frame = Buffer.alloc(96);
    frame.set([0xff, 0xfb, 0x14, 0xc0]);
    return frame;
  }),
]);

export function hash(v: unknown): string {
  const s = JSON.stringify(v);
  let h1 = 0x811c9dc5;
  let h2 = 0x01000193;
  for (let i = 0; i < s.length; i++) {
    h1 = Math.imul(h1 ^ s.charCodeAt(i), 16777619) >>> 0;
    h2 = Math.imul(h2 + s.charCodeAt(i), 2654435761) >>> 0;
  }
  return (h1.toString(16).padStart(8, "0") + h2.toString(16).padStart(8, "0")).repeat(4);
}

export interface Ctx {
  me: Staff;
  perms: Set<Permission>;
  stepUpOk: () => boolean;
  nameOf: (id: string | null | undefined) => string | null;
  record: (action: string, type: string, id: string, after: Record<string, unknown> | null, reason?: string | null) => void;
  json: (status: number, data?: unknown, headers?: Record<string, string>) => Promise<void>;
  err: (status: number, code: string, details?: Record<string, unknown>) => Promise<void>;
  binary: (status: number, body: Buffer, contentType: string) => Promise<void>;
}

/* ---------------------------------------------------------------- validation (subset of catalog validation.py) */

interface Iss {
  path: string;
  code: string;
  message: string;
}

/** sprint 11 (К5): the learner texts by the content locales of the pair — a text outside them is LOCALE_NOT_ALLOWED. */
function localized(v: unknown, p: string, out: Iss[], locales: readonly ("ru" | "uz")[] = ["ru", "uz"]) {
  if (v && typeof v === "object" && !Array.isArray(v) && Object.keys(v).length === 2 && "ru" in v && "uz" in v) {
    for (const l of ["ru", "uz"] as const) {
      const text = String((v as P)[l] ?? "").trim();
      if (!locales.includes(l)) {
        if (text) out.push({ path: `${p}.${l}`, code: "LOCALE_NOT_ALLOWED", message: `Для пары ru-uz тексты ученику — только на русском: перевод на узбекский выдаёт ответ (К5). Очистите поле ${l.toUpperCase()}` });
      } else if (!text) out.push({ path: `${p}.${l}`, code: "LOCALE_MISSING", message: `Пустой текст на ${l.toUpperCase()}` });
    }
    if (locales.includes("uz") && /[Ѐ-ӿ]/.test(String((v as P).uz))) out.push({ path: `${p}.uz`, code: "LOCALE_SCRIPT", message: "Узбекский текст — только латиницей" });
    return;
  }
  if (Array.isArray(v)) v.forEach((x, i) => localized(x, `${p}[${i}]`, out, locales));
  else if (v && typeof v === "object") for (const [k, x] of Object.entries(v)) localized(x, `${p}.${k}`, out, locales);
}

/** sprint 11: the catalog's messages of the Uzbek codes (services/catalog domain/validation.py) */
const UZ_MESSAGES: Record<string, string> = {
  UZ_APOSTROPHE: "Апостроф не по канону: oʻ, gʻ — ʻ (U+02BB), тутук — ʼ (U+02BC) — «Привести апострофы»",
  UZ_SCRIPT: "Узбекский текст — только латиницей, без кириллицы",
  UZ_SCRIPT_SUSPECT: "Буква c в узбекском — только в ch (кроме имён и брендов): проверьте написание",
  UZ_APOSTROPHE_SUSPECT: "ʼ после o/g — обычно это oʻ/gʻ (ʻ U+02BB); тутук после o — в moʼjiza, moʼtadil, moʼmin…",
  EXAMPLE_NO_WORD: "В примере нет слова или его формы (с учётом аффиксов)",
  VOICE_MISMATCH: "Голос персонажа — uz-UZ или uz-UZ-m",
};

export function testRun(p: ScenarioPayload, checked_at: string): ScenarioTestRun {
  const nodes = p.nodes ?? {};
  const ids = Object.keys(nodes).sort();
  const issues: ScenarioTestRun["issues"] = [];
  const add = (code: ScenarioTestRun["issues"][number]["code"], node_id: string | null, detail: string) => issues.push({ code, node_id, detail });
  const speakers = new Set(p.characters.map((c) => c.id));
  if (ids.length > 30) add("TOO_MANY_NODES", null, `Узлов ${ids.length}`);
  for (const id of ids) {
    const n = nodes[id]!;
    if (!speakers.has(n.speaker)) add("UNKNOWN_SPEAKER", id, "Неизвестный персонаж");
    if (!n.end) {
      n.transitions.forEach((t, i) => !(t.to in nodes) && add("UNKNOWN_NODE", id, `Переход ${i} ведёт в несуществующий узел`));
      if (!n.transitions.length) add("DEAD_END", id, "У узла нет переходов, но он не конечный");
    }
  }
  const edges: Record<string, string[]> = Object.fromEntries(ids.map((id) => [id, nodes[id]!.end ? [] : nodes[id]!.transitions.map((t) => t.to).filter((x) => x in nodes)]));
  const ends = ids.filter((id) => nodes[id]!.end);
  const success = new Set(ends.filter((id) => nodes[id]!.end!.outcome === "success"));
  const endStats = { success: 0, alt_success: 0, fail: 0 };
  for (const id of ends) endStats[nodes[id]!.end!.outcome] += 1;
  if (!(p.start_node in nodes)) {
    add("START_MISSING", null, "Стартовый узел не найден");
    return { ok: false, checked_at, issues, stats: { nodes: ids.length, ends: endStats, max_depth: 0, paths_to_success: 0 } };
  }
  const depth = new Map([[p.start_node, 0]]);
  const q = [p.start_node];
  while (q.length) {
    const c = q.shift()!;
    for (const n of edges[c]!) if (!depth.has(n)) (depth.set(n, depth.get(c)! + 1), q.push(n));
  }
  for (const id of ids) if (!depth.has(id)) add("UNREACHABLE_NODE", id, "Узел недостижим из стартового");
  const back = (targets: Set<string>) => {
    const seen = new Set(targets);
    let grew = true;
    while (grew) {
      grew = false;
      for (const id of ids) if (!seen.has(id) && edges[id]!.some((x) => seen.has(x))) (seen.add(id), (grew = true));
    }
    return seen;
  };
  const anyEnd = back(new Set(ends));
  for (const id of [...depth.keys()].sort()) if (!nodes[id]!.end && nodes[id]!.transitions.length && !anyEnd.has(id)) add("TRAP", id, "Из узла не дойти до конца");
  const toSuccess = back(success);
  if (!success.size || !toSuccess.has(p.start_node)) add("NO_SUCCESS_END", null, "Не достичь успешного завершения");
  const rec = ids.filter((id) => nodes[id]!.recovery_point && id !== p.start_node);
  if (ids.length > 6 && !rec.length) add("NO_RECOVERY_POINT", null, "Нужна точка восстановления");
  for (const id of [...(nodes[p.start_node]!.recovery_point ? [p.start_node] : []), ...rec]) if (depth.has(id) && !toSuccess.has(id)) add("RECOVERY_CANNOT_FINISH", id, "С точки восстановления не дойти до успеха");
  return { ok: !issues.length, checked_at, issues, stats: { nodes: ids.length, ends: endStats, max_depth: Math.max(...depth.values()), paths_to_success: success.size ? 1 : 0 } };
}

/* ---------------------------------------------------------------- reading texts (catalog validation.py, sprint 5) */

const words = (t: string) => (t.toLowerCase().replace(/[\u2019\u2018`]/g, "'").match(/[\p{L}\p{N}]+(?:['-][\p{L}\p{N}]+)*/gu) ?? []).length;
const toks = (t: string) => t.toLowerCase().replace(/[\u2019\u2018`]/g, "'").match(/[\p{L}\p{N}]+(?:'[\p{L}\p{N}]+)*/gu) ?? [];
const inText = (text: string, q: string) => {
  const h = toks(text);
  const n = toks(q);
  return n.length > 0 && h.some((_, i) => n.every((w, j) => h[i + j] === w));
};

export function readingIssues(p: ReadingPayload): Iss[] {
  const out: Iss[] = [];
  const add = (path: string, code: string, message: string) => out.push({ path, code, message });
  if (p.audience.includes("kids") && p.audience.length > 1) add("payload.audience", "KIDS_CONTENT", "Детский текст — только для аудитории kids");
  let total = 0;
  p.paragraphs.forEach((para, i) =>
    para.sentences.forEach((s, j) => {
      const n = words(s.text_en);
      total += n;
      if (n > 30) add(`payload.paragraphs[${i}].sentences[${j}].text_en`, "SENTENCE_TOO_LONG", `В предложении ${n} слов — не больше 30`);
    }),
  );
  if (total < 60 || total > 250) add("payload.paragraphs", "READING_WORDS", `В тексте ${total} слов — нужно 60..250`);
  if (p.glossary.length < 3 || p.glossary.length > 20) add("payload.glossary", "COUNT_OUT_OF_RANGE", `Слов глоссария: ${p.glossary.length}, нужно 3..20`);
  const sentences = p.paragraphs.flatMap((x) => x.sentences.map((s) => s.text_en));
  p.glossary.forEach((g, i) => {
    if (!sentences.some((t) => inText(t, g.en))) add(`payload.glossary[${i}].en`, "GLOSSARY_NOT_IN_TEXT", `«${g.en}» не встречается в тексте`);
    for (const l of ["ru", "uz"] as const) if (g.gloss[l].length > 80) add(`payload.glossary[${i}].gloss.${l}`, "TEXT_TOO_LONG", "Перевод — до 80 знаков");
  });
  if (p.questions.length < 3 || p.questions.length > 8) add("payload.questions", "COUNT_OUT_OF_RANGE", `Вопросов: ${p.questions.length}, нужно 3..8`);
  return out;
}

/* ---------------------------------------------------------------- word sets (catalog validation.py, sprint 9) */

const WORD_SET_KEYS = ["set_id", "course_id", "title", "description", "category", "part_of_speech", "topic", "level", "audience", "icon", "order", "words"];
// sprint 10: + pinyin, example_pinyin, example_tokens (optional, admin-bff schemas.ts WORD_SET_WORD)
const WORD_KEYS = ["word_id", "en", "part_of_speech", "forms", "gloss", "example_en", "example_gloss", "pinyin", "example_pinyin", "example_tokens"];

/** admin-bff strict form of a word set body (schemas.ts WORD_SET_PAYLOAD): a missing or unknown field → the field path. */
export function wordSetShape(p: P): string | null {
  for (const k of Object.keys(p)) if (!WORD_SET_KEYS.includes(k)) return `payload.${k}`;
  for (const k of WORD_SET_KEYS) if (!(k in p)) return `payload.${k}`;
  const words = Array.isArray(p.words) ? (p.words as P[]) : [];
  for (let i = 0; i < words.length; i++) {
    for (const k of Object.keys(words[i]!)) if (!WORD_KEYS.includes(k)) return `payload.words.${i}.${k}`;
    if (!/^[a-z0-9][a-z0-9._-]{1,63}$/.test(String(words[i]!.word_id))) return `payload.words.${i}.word_id`;
  }
  return null;
}

export function wordSetIssues(p: WordSetPayload): Iss[] {
  const out: Iss[] = [];
  const add = (path: string, code: string, message: string) => out.push({ path, code, message });
  if (p.category === "pos" && !p.part_of_speech) add("payload.part_of_speech", "CATEGORY_MISMATCH", "Набор «Части речи» — укажите часть речи");
  if (p.category === "topic" && !p.topic) add("payload.topic", "CATEGORY_MISMATCH", "Набор «Темы» — укажите тему");
  for (const l of ["ru", "uz"] as const) if (p.title[l].length > 40) add(`payload.title.${l}`, "TEXT_TOO_LONG", "Название набора — до 40 знаков");
  if (p.words.length < 8 || p.words.length > 30) add("payload.words", "WORDS_COUNT", `Слов в наборе: ${p.words.length}, нужно 8..30`);
  const ens = new Set<string>();
  p.words.forEach((w, i) => {
    const path = `payload.words[${i}]`;
    const key = toks(w.en).join(" ");
    if (key && ens.has(key)) add(`${path}.en`, "WORD_DUPLICATE", `Слово «${w.en}» повторяется в наборе`);
    ens.add(key);
    if (p.icon === "irregular" && w.forms.length !== 2) add(`${path}.forms`, "FORMS_INVALID", "Неправильный глагол — две формы: [V2, V3]");
    if (p.category === "pos" && p.part_of_speech && w.part_of_speech !== p.part_of_speech) add(`${path}.part_of_speech`, "POS_MISMATCH", "Часть речи слова ≠ части речи набора");
    if (w.example_en.trim() && key && ![w.en, ...w.forms].some((v) => inText(w.example_en, v))) add(`${path}.example_en`, "EXAMPLE_NO_WORD", `В примере нет слова «${w.en}» или его формы`);
  });
  return out;
}

/* ---------------------------------------------------------------- store */

export class ContentStore {
  vers: Record<ContentKind, Record<string, Ver[]>> = Object.fromEntries(KINDS.map((k) => [k, {}])) as never;
  blobs = new Map<string, { content_type: string; size: number; sha256: string }>([["b0000000-0000-4000-8000-00000000c0ff", { content_type: "audio/mpeg", size: 48_213, sha256: "c0ff".repeat(16) }]]);
  requests: AdminMediaRequest[] = C.mediaRequests();
  // sprint 11: uz — the language of the course (catalog 0009: variants uz-UZ, no voice yet); en — the voice «server»
  languages: Language[] = [...C.languages().map((l) => (l.code === "uz" ? U.uzLanguage() : l.code === "en" ? { ...l, tts: { provider: "server", voices: ["en-GB", "en-US"] } } : l)), Z.zhLanguage()];
  // sprint 11: ru-uz — published with the course uz-core (catalog 0010), content locales RU only (К5)
  pairs: PairCard[] = [C.pairs()[0]!, Z.zhPair(), ...C.pairs().slice(1).map((p) => (p.pair_id === "ru-uz" ? U.uzPair() : p))];
  tests: DiagnosticTestRow[] = [
    { test_id: "dx-en-adult", pair_id: "ru-en", audience: "adults", published_version: 1, versions: [{ version: 2, status: "draft", items: C.dxItems(2).length, published_at: null }, { version: 1, status: "published", items: C.dxItems(1).length, published_at: iso(-9 * DAY) }] },
    { test_id: "dx-en-kids", pair_id: "ru-en", audience: "kids", published_version: 1, versions: [{ version: 1, status: "published", items: 36, published_at: iso(-9 * DAY) }] },
  ];
  private seq = 0;

  constructor() {
    const pub = (kind: ContentKind, payload: object, extra: Partial<Ver> = {}) => this.put(kind, payload as P, { status: "published", author_id: C.SEED, published_by: C.SEED, published_at: iso(-10 * DAY), locale_checks: { ru: "checked", uz: "checked" }, ...extra });
    pub("course", C.course);
    C.modules.forEach((m) => pub("module", m));
    C.skills.forEach((s) => pub("skill", s));
    C.rubrics.forEach((r) => pub("rubric", r));
    this.put("rubric", C.rubricDraft as unknown as P, { status: "draft", author_id: ID.methodist, locale_checks: { ru: "draft", uz: "draft" } });
    // lesson 1: published v1 (archived later by publication), draft v2 with empty UZ texts
    pub("lesson", C.lessonGreetings());
    this.put("lesson", C.lessonGreetingsDraft() as unknown as P, { status: "draft", author_id: ID.methodist, created_at: iso(-3 * HOUR), locale_checks: { ru: "draft", uz: "missing" } });
    this.put("lesson", C.lessonNumbers() as unknown as P, { status: "in_review", author_id: ID.methodist2, submitted_at: iso(-HOUR), locale_checks: { ru: "draft", uz: "draft" } });
    this.put("lesson", C.lessonCafe() as unknown as P, { status: "approved", author_id: ID.methodist, submitted_at: iso(-DAY), reviewer_id: ID.methodist2, reviewed_at: iso(-20 * HOUR), review_note: "Проверила RU и UZ", locale_checks: { ru: "checked", uz: "checked" } });
    const sc = pub("scenario", C.scenarioCafe());
    sc.run = { ...testRun(C.scenarioCafe(), iso(-10 * DAY)), hash: sc.payload_hash };
    this.put("scenario", C.scenarioCafeDraft() as unknown as P, { status: "draft", author_id: ID.methodist, locale_checks: { ru: "draft", uz: "draft" } });
    this.put("scenario", C.scenarioHotel() as unknown as P, { status: "in_review", author_id: ID.methodist2, submitted_at: iso(-2 * HOUR), locale_checks: { ru: "draft", uz: "draft" } });
    const rights = { rights_approved_by: ID.content, rights_approved_at: iso(-12 * DAY) };
    pub("media_asset", C.mediaCoffee(), rights);
    pub("media_asset", C.mediaBus(), rights);
    pub("media_asset", C.mediaMarket(), { ...rights, status: "suspended", suspended_at: iso(-2 * DAY), suspend_reason: "rights_expired" });
    this.put("media_asset", C.mediaTrain() as unknown as P, { status: "draft", author_id: ID.content, locale_checks: { ru: "draft", uz: "draft" } });
    pub("media_exercise", C.exerciseCoffee());
    // sprint 5: reading texts — one published, one draft with problems (words, a long sentence, a glossary word)
    pub("reading", C.readingCoffee());
    this.put("reading", C.readingMarket() as unknown as P, { status: "draft", author_id: ID.methodist, created_at: iso(-2 * HOUR), locale_checks: { ru: "draft", uz: "draft" } });
    // sprint 9: word sets — two published (verbs A0, food A0) and a draft with problems (irregular verbs A1)
    pub("word_set", C.wordSetVerbs());
    pub("word_set", C.wordSetFood());
    this.put("word_set", C.wordSetIrregularDraft() as unknown as P, { status: "draft", author_id: ID.methodist, created_at: iso(-HOUR), locale_checks: { ru: "draft", uz: "missing" } });
    // sprint 10: the Chinese course (pair ru-zh) — course, module, skill published; a lesson and a word set draft
    pub("course", Z.zhCourse);
    pub("module", Z.zhModule);
    pub("skill", Z.zhSkill);
    this.put("lesson", Z.zhLessonDraft() as unknown as P, { status: "draft", author_id: ID.methodist, created_at: iso(-2 * HOUR), locale_checks: { ru: "draft", uz: "draft" } });
    this.put("word_set", Z.zhWordSetDraft() as unknown as P, { status: "draft", author_id: ID.methodist, created_at: iso(-HOUR), locale_checks: { ru: "draft", uz: "draft" } });
    // sprint 11: the Uzbek course (pair ru-uz) — course, module, skill published; a lesson, a word set and a scenario draft
    // (the UZ mark of ru-uz content is set by the system: `checked`)
    const ruOnly = { ru: "checked" as const, uz: "checked" as const };
    pub("course", U.uzCourse, { locale_checks: ruOnly });
    pub("module", U.uzModule, { locale_checks: ruOnly });
    pub("skill", U.uzSkill, { locale_checks: ruOnly });
    this.put("lesson", U.uzLessonDraft() as unknown as P, { status: "draft", author_id: ID.methodist, created_at: iso(-2 * HOUR), locale_checks: { ru: "draft", uz: "checked" } });
    this.put("word_set", U.uzWordSetDraft() as unknown as P, { status: "draft", author_id: ID.methodist, created_at: iso(-HOUR), locale_checks: { ru: "draft", uz: "checked" } });
    const usc = pub("scenario", U.uzScenarioPublished(), { locale_checks: ruOnly });
    usc.run = { ...testRun(U.uzScenarioPublished(), iso(-10 * DAY)), hash: usc.payload_hash };
    this.put("scenario", U.uzScenarioDraft() as unknown as P, { status: "draft", author_id: ID.methodist, created_at: iso(-HOUR), locale_checks: { ru: "draft", uz: "checked" } });
  }

  /** sprint 11 (К5): the content locales of a payload — the ui_locales of its pair (ru-uz: RU only) */
  localesOf(kind: ContentKind, p: P): readonly ("ru" | "uz")[] {
    const pair = this.pairOf(kind, p);
    if (!pair) return ["ru", "uz"];
    const card = this.pairs.find((x) => x.pair_id === pair);
    if (card) return (["ru", "uz"] as const).filter((l) => card.ui_locales.includes(l));
    return pair.split("-").pop() === "uz" ? ["ru"] : ["ru", "uz"];
  }

  /** the pair of a payload as the catalog resolves it (course / scenario — its own; lesson, word set, skill, module — the
   *  pair of the course); null — no pair (rubric, media, reading) */
  pairOf(kind: ContentKind, p: P): string | null {
    if (kind === "course" || kind === "scenario") return String(p.pair_id ?? "ru-en");
    if (!["lesson", "word_set", "skill", "module"].includes(kind)) return null;
    const course = this.vers.course[String(p.course_id ?? "")]?.at(-1)?.payload;
    return course ? String(course.pair_id ?? "ru-en") : null;
  }

  /** sprint 10: the target language of a payload as the catalog resolves it (course / scenario pair, else the pair of
   *  the course of a lesson, word set, skill, module) */
  targetOf(kind: ContentKind, p: P): "en" | "zh" | "uz" {
    const pair = this.pairOf(kind, p);
    const target = pair ? (this.pairs.find((x) => x.pair_id === pair)?.target ?? pair.split("-").pop()) : "en";
    return target === "zh" || target === "uz" ? target : "en";
  }

  /** sprint 10: PINYIN_SUSPECT of the mock — a pinyin with «hāo» (好 is hǎo / hào) */
  warnings(kind: ContentKind, p: P): Iss[] {
    // sprint 11: the warnings of the Uzbek texts — the client mirror (uz.ts uzWarnings) with the catalog's messages
    if (this.targetOf(kind, p) === "uz") return uzWarnings(kind, p).map((w) => ({ ...w, message: UZ_MESSAGES[w.code] ?? "" }));
    if (this.targetOf(kind, p) !== "zh") return [];
    const out: Iss[] = [];
    const walk = (v: unknown, path: string, key: string) => {
      if (typeof v === "string") {
        if (/pinyin$/.test(key) && /hāo/i.test(v)) out.push({ path, code: "PINYIN_SUSPECT", message: "Проверьте тоны и слоги: 好 — hāo (словарь: hǎo, hào)" });
      } else if (Array.isArray(v)) v.forEach((x, i) => walk(x, `${path}[${i}]`, key));
      else if (v && typeof v === "object") for (const [k, x] of Object.entries(v)) walk(x, `${path}.${k}`, k);
    };
    walk(p, "payload", "");
    return out;
  }

  private put(kind: ContentKind, payload: P, extra: Partial<Ver>): Ver {
    const key = String(payload[KEY_FIELD[kind]]);
    const list = (this.vers[kind][key] ??= []);
    const v: Ver = {
      kind,
      key,
      version: list.length + 1,
      status: "draft",
      payload: JSON.parse(JSON.stringify(payload)) as P,
      payload_hash: hash(payload),
      author_id: ID.methodist,
      author_name: null,
      created_at: iso(-(5 - list.length) * DAY),
      submitted_at: null,
      reviewer_id: null,
      reviewer_name: null,
      reviewed_at: null,
      review_note: null,
      locale_checks: { ru: "draft", uz: "draft" },
      rights_approved_by: null,
      rights_approved_by_name: null,
      rights_approved_at: null,
      published_by: null,
      published_by_name: null,
      published_at: null,
      archived_at: null,
      suspended_at: null,
      suspend_reason: null,
      test_run: null,
      editors: [],
      run: null,
      ...extra,
    };
    if (!v.editors.includes(v.author_id)) v.editors.push(v.author_id);
    list.push(v);
    return v;
  }

  private nameOf: (id: string | null | undefined) => string | null = () => null;
  private view(v: Ver): ContentVersion<P> {
    const name = (id: string | null) => (id === C.SEED ? "Сид (начальное наполнение)" : this.nameOf(id));
    const { editors: _e, run, ...rest } = v;
    void _e;
    return {
      ...rest,
      author_name: name(v.author_id),
      reviewer_name: name(v.reviewer_id),
      rights_approved_by_name: name(v.rights_approved_by),
      published_by_name: name(v.published_by),
      test_run: run && run.hash === v.payload_hash ? { ok: run.ok, checked_at: run.checked_at, issues: run.issues, stats: run.stats } : null,
    };
  }
  private meta(v: Ver): ContentVersionMeta {
    const { kind: _k, key: _y, payload: _p, payload_hash: _h, test_run: _t, ...m } = this.view(v);
    void [_k, _y, _p, _h, _t];
    return m;
  }
  private published(kind: ContentKind, key: string): Ver | undefined {
    return this.vers[kind][key]?.find((v) => v.status === "published");
  }
  /** GET /content/course/{id}/tree (sprint 9, like catalog): the latest versions (any status) of the course, its
   *  modules (course order), their lessons (module order) and the skills of the course; keys without versions — absent. */
  tree(courseId: string): AdminCourseTree | null {
    const latest = (kind: ContentKind, key: string) => this.vers[kind][key]?.at(-1);
    const band = (b: unknown) => (typeof b === "string" && ["A0", "A1", "A2", "B1", "B2"].includes(b) ? (b as AdminCourseTree["course"]["level_start"]) : null);
    const ids = (v: unknown) => [...new Set(Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [])];
    const node = (kind: ContentKind, v: Ver) => {
      const t = (v.payload as { title?: { ru: string; uz: string } }).title;
      return { key: v.key, title: { ru: t?.ru ?? "", uz: t?.uz ?? "" }, latest_version: v.version, latest_status: v.status, published_version: this.published(kind, v.key)?.version ?? null };
    };
    const c = latest("course", courseId);
    if (!c) return null;
    const moduleIds = ids(c.payload.module_ids);
    const modules = moduleIds.flatMap((id) => {
      const v = latest("module", id);
      return v ? [{ ...node("module", v), theme: typeof v.payload.theme === "string" ? v.payload.theme : null, lesson_ids: ids(v.payload.lesson_ids) }] : [];
    });
    const lessons: AdminCourseTree["lessons"] = [...new Set(modules.flatMap((m) => m.lesson_ids))].flatMap((id) => {
      const v = latest("lesson", id);
      const kind = v?.payload.kind;
      return v ? [{ ...node("lesson", v), level: band(v.payload.level), kind: kind === "core" || kind === "optional" ? (kind as "core" | "optional") : null }] : [];
    });
    const skills = Object.keys(this.vers.skill)
      .sort()
      .flatMap((k) => {
        const v = latest("skill", k)!;
        if (v.payload.course_id !== courseId) return [];
        return [{ ...node("skill", v), level: band(v.payload.level), area: (typeof v.payload.area === "string" ? v.payload.area : null) as AdminCourseTree["skills"][number]["area"], prerequisites: ids(v.payload.prerequisites) }];
      });
    return { course: { ...node("course", c), level_start: band(c.payload.level_start), level_end: band(c.payload.level_end), module_ids: moduleIds }, modules, lessons, skills };
  }

  row(kind: ContentKind, key: string): ContentRow {
    const list = this.vers[kind][key]!;
    const latest = list[list.length - 1]!;
    const pub = this.published(kind, key);
    const shown = (pub ?? latest).payload as { title?: { ru: string; uz: string }; level?: string; rights?: { valid_to: string | null } };
    let rw: ContentRow["rights_warning"] = null;
    if (kind === "media_asset") {
      if (list.some((v) => v.status === "suspended")) rw = "expired";
      else {
        const to = (pub ?? latest).payload as { rights?: { valid_to: string | null } };
        const vt = to.rights?.valid_to;
        if (vt && vt < C.today()) rw = "expired";
        else if (vt && vt <= C.today(14)) rw = "expiring";
      }
    }
    return {
      kind,
      key,
      title: (latest.payload as { title?: { ru: string; uz: string } }).title ?? shown.title ?? { ru: key, uz: key },
      published_version: pub?.version ?? null,
      latest_version: latest.version,
      latest_status: latest.status,
      level: ((latest.payload as { level?: string }).level ?? null) as ContentRow["level"],
      updated_at: latest.reviewed_at ?? latest.submitted_at ?? latest.created_at,
      updated_by_name: latest.author_id === C.SEED ? "Сид (начальное наполнение)" : this.nameOf(latest.author_id),
      rights_warning: rw,
    };
  }

  private validate(kind: ContentKind, v: Ver, mode: "submit" | "publish"): Iss[] {
    const p = v.payload;
    const out: Iss[] = [];
    const locales = this.localesOf(kind, p);
    localized(p, "payload", out, locales);
    const add = (path: string, code: string, message: string) => out.push({ path, code, message });
    if (kind === "lesson") {
      const stages = (p.stages as Array<{ minutes: number }>) ?? [];
      const sum = stages.reduce((a, s) => a + s.minutes, 0);
      if (sum !== p.duration_min) add("payload.stages", "STAGES_INVALID", `Сумма минут этапов ${sum} ≠ длительности урока ${String(p.duration_min)}`);
      if (((p.control_items as unknown[]) ?? []).length < 3) add("payload.control_items", "NO_CONTROL_ITEMS", "Контрольных заданий меньше 3");
      const kw = ((p.key_words as unknown[]) ?? []).length;
      if (kw < 4 || kw > 12) add("payload.key_words", "COUNT_OUT_OF_RANGE", `Опорных слов: ${kw}, нужно 4..12`);
      if (mode === "publish" && p.scenario_id && !this.published("scenario", String(p.scenario_id))) add("payload.scenario_id", "UNKNOWN_REF", `scenario «${String(p.scenario_id)}» не опубликован`);
    }
    if (kind === "rubric") {
      const cr = (p.criteria as Array<{ weight: number }>) ?? [];
      const s = Math.round(cr.reduce((a, c) => a + c.weight, 0) * 10_000) / 10_000;
      if (Math.abs(s - 1) > 1e-6) add("payload.criteria", "RUBRIC_WEIGHTS", `Сумма весов ${s} ≠ 1`);
    }
    if (kind === "scenario") {
      for (const i of testRun(p as unknown as ScenarioPayload, "").issues) add(i.node_id ? `payload.nodes.${i.node_id}` : "payload.nodes", i.code, i.detail);
      if (mode === "publish" && !(v.run && v.run.ok && v.run.hash === v.payload_hash)) add("test_run", "SCENARIO_TEST_FAILED", "Нужен успешный тестовый прогон этой версии");
    }
    if (kind === "media_asset") out.push(...this.rights(v, mode));
    if (kind === "reading") out.push(...readingIssues(p as unknown as ReadingPayload));
    const target = this.targetOf(kind, p);
    const zh = target === "zh";
    if (kind === "word_set" && target === "en") out.push(...wordSetIssues(p as unknown as WordSetPayload));
    // sprint 10: a Chinese payload — the catalog's zh rules (the client mirror), locale checks are made above;
    // sprint 11: an Uzbek one — the uz rules (UZ_SCRIPT, UZ_APOSTROPHE, EXAMPLE_NO_WORD with affixes, uz-* voices)
    if ((zh || target === "uz") && (kind === "lesson" || kind === "word_set" || kind === "scenario")) {
      const seen = new Set(out.map((i) => `${i.path}|${i.code}`));
      // sprint 11: the forms of the key words of a lesson — from the sets of its course (catalog word_forms)
      const forms = (w: string) => Object.values(this.vers.word_set).flatMap((l) => {
        const set = l.at(-1)?.payload as unknown as WordSetPayload | undefined;
        return set && set.course_id === p.course_id ? set.words.filter((x) => uzKey(x.en) === uzKey(w)).flatMap((x) => x.forms) : [];
      });
      for (const i of validatePayload(kind, p, { lang: target, locales, wordForms: target === "uz" ? forms : undefined })) {
        if (i.code.startsWith("LOCALE_") || seen.has(`${i.path}|${i.code}`)) continue;
        seen.add(`${i.path}|${i.code}`);
        out.push({ path: i.path, code: i.code, message: zh ? "" : (UZ_MESSAGES[i.code] ?? "") });
      }
    }
    if (mode === "publish") for (const l of locales) if (v.locale_checks[l] !== "checked") add(`locale_checks.${l}`, "LOCALE_NOT_CHECKED", `Локализация ${l.toUpperCase()} не проверена`);
    return out;
  }

  private rights(v: Ver, mode: "submit" | "publish"): Iss[] {
    const p = v.payload as { origin: string; rights: { owner: string; territories: string[]; allowed_uses: string[]; valid_to: string | null; license_type: string; attribution: string | null } };
    const out: Iss[] = [];
    const need = (f: string, m: string) => out.push({ path: `payload.rights.${f}`, code: "RIGHTS_REQUIRED", message: m });
    if (!p.rights.owner.trim()) need("owner", "Укажите правообладателя");
    if (!p.rights.territories.includes("UZ")) need("territories", "Права должны действовать в Узбекистане (UZ)");
    if (!p.rights.allowed_uses.length) need("allowed_uses", "Укажите разрешённые действия");
    if (p.rights.valid_to && p.rights.valid_to < C.today()) need("valid_to", "Срок прав истёк");
    if (p.rights.license_type.startsWith("cc_by") && !p.rights.attribution) need("attribution", "Для CC BY нужна атрибуция");
    if (p.origin === "licensed" || p.origin === "platform_embed") out.push({ path: "payload.origin", code: "EXTERNAL_SOURCE_DISABLED", message: "Закрыто флагом" });
    if (mode === "publish" && !v.rights_approved_at) out.push({ path: "rights_approved", code: "RIGHTS_REQUIRED", message: "Права не подтверждены (media.rights)" });
    return out;
  }

  summary(): ContentSummary {
    const by_kind = Object.fromEntries(
      KINDS.map((k) => {
        const all = Object.values(this.vers[k]);
        return [k, { published: all.filter((l) => l.some((v) => v.status === "published")).length, drafts: all.filter((l) => l.some((v) => v.status === "draft")).length, in_review: all.filter((l) => l.some((v) => v.status === "in_review")).length }];
      }),
    ) as ContentSummary["by_kind"];
    const expiring = Object.values(this.vers.media_asset)
      .map((l) => l.find((v) => v.status === "published"))
      .filter((v): v is Ver => !!v)
      .map((v) => ({ v, to: (v.payload as { rights: { valid_to: string | null } }).rights.valid_to }))
      .filter((x) => x.to && x.to >= C.today() && x.to <= C.today(14))
      .map((x) => ({ asset_id: x.v.key, title: (x.v.payload as { title: { ru: string; uz: string } }).title, valid_to: x.to! }));
    return {
      by_kind,
      in_review: KINDS.reduce((a, k) => a + by_kind[k].in_review, 0),
      rights_expiring: expiring,
      suspended_media: Object.values(this.vers.media_asset).filter((l) => l.some((v) => v.status === "suspended")).length,
      new_media_requests: this.requests.filter((r) => r.status === "new").length,
    };
  }

  /** answers a /content, /languages, /language-pairs or /diagnostics route; false — not ours */
  async handle(method: string, path: string, body: P, q: URLSearchParams, _idem: string | undefined, x: Ctx): Promise<boolean> {
    this.nameOf = x.nameOf;
    const has = (p: Permission) => x.perms.has(p);
    const deny = (p: Permission) => x.err(403, "PERMISSION_DENIED", { permission: p });
    const need = async (p: Permission | Permission[], stepUp = false): Promise<boolean> => {
      const ps = Array.isArray(p) ? p : [p];
      if (!ps.some(has)) {
        await deny(ps[0]!);
        return false;
      }
      if (stepUp && !x.stepUpOk()) {
        await x.err(403, "STEP_UP_REQUIRED", { permission: ps[0] });
        return false;
      }
      return true;
    };
    let m: RegExpMatchArray | null;
    const key = `${method} ${path}`;

    /* ---------- summary, queue, blobs, requests ---------- */
    if (key === "GET /content/summary") {
      // a denied read is answered once (403): the route is handled — no 404 after it
      if (await need(["dashboard.read", "content.read"])) await x.json(200, this.summary());
      return true;
    }
    if (key === "GET /content/review-queue") {
      if (!(await need("content.review"))) return true;
      const kind = q.get("kind");
      const items: ContentRow[] = [];
      for (const k of KINDS) {
        if (kind && k !== kind) continue;
        for (const [k2, list] of Object.entries(this.vers[k])) {
          const v = list.find((y) => y.status === "in_review");
          if (v && !v.editors.includes(x.me.staff_id)) items.push(this.row(k, k2));
        }
      }
      await x.json(200, { items, next_cursor: null });
      return true;
    }
    if (key === "POST /content/blobs") {
      if (!(await need("content.edit"))) return true;
      const data = String(body.data_base64 ?? "");
      const buf = Buffer.from(data, "base64");
      const ct = String(body.content_type);
      const okSig = (ct === "audio/mpeg" && (buf.subarray(0, 3).toString() === "ID3" || (buf[0] === 0xff && (buf[1]! & 0xe0) === 0xe0))) || (ct === "audio/ogg" && buf.subarray(0, 4).toString() === "OggS") || (ct === "audio/mp4" && buf.subarray(4, 8).toString() === "ftyp");
      if (!buf.length || buf.length > 3 * 1024 * 1024 || !okSig) return x.err(422, "AUDIO_INVALID", { reason: !okSig ? "signature" : "size" }).then(() => true);
      const sha = hash(data);
      const existing = [...this.blobs.entries()].find(([, b]) => b.sha256 === sha);
      const id = existing?.[0] ?? `b0000000-0000-4000-8000-${String(++this.seq).padStart(12, "0")}`;
      if (!existing) this.blobs.set(id, { content_type: ct, size: buf.length, sha256: sha });
      x.record("content.blob_uploaded", "media_blob", id, { size: buf.length });
      await x.json(existing ? 200 : 201, { blob_id: id, content_type: ct, size: buf.length, sha256: sha, created_at: iso(0) });
      return true;
    }
    if ((m = path.match(/^\/content\/blobs\/([^/]+)$/)) && method === "GET") {
      if (!(await need("content.read"))) return true;
      const b = this.blobs.get(m[1]!);
      if (!b) return x.err(404, "NOT_FOUND").then(() => true);
      await x.binary(200, SILENT_MP3, b.content_type);
      return true;
    }
    if (key === "GET /content/media-requests") {
      // review of sprint 3: the register is media.rights only (not content.read)
      if (!(await need("media.rights"))) return true;
      const st = q.get("status");
      const qs = (q.get("q") ?? "").toLowerCase();
      await x.json(200, { items: this.requests.filter((r) => (!st || r.status === st) && (!qs || r.title.toLowerCase().includes(qs))), next_cursor: null });
      return true;
    }
    if ((m = path.match(/^\/content\/media-requests\/([^/]+)\/(take|decide)$/)) && method === "POST") {
      const r = this.requests.find((y) => y.request_id === m![1]);
      if (!(await need("media.rights", m[2] === "decide"))) return true;
      if (!r) return x.err(404, "MEDIA_REQUEST_NOT_FOUND").then(() => true);
      if (!["new", "in_review"].includes(r.status)) return x.err(409, "MEDIA_REQUEST_DECIDED", { status: r.status }).then(() => true);
      if (m[2] === "take") {
        r.status = "in_review";
        x.record("media_request.taken", "media_request", r.request_id, null);
        return x.json(200, r).then(() => true);
      }
      const status = String(body.status);
      const note = String(body.note ?? "").trim();
      const asset = body.linked_asset_id as string | undefined;
      if (note.length < 3) return x.err(422, "VALIDATION_ERROR", { in: "body", field: "note", errors: [] }).then(() => true);
      if ((status === "authored_alternative" || status === "licensed") && !asset) return x.err(422, "LINKED_ASSET_REQUIRED").then(() => true);
      if (asset && !this.published("media_asset", asset)) return x.err(422, "LINKED_ASSET_NOT_PUBLISHED").then(() => true);
      Object.assign(r, { status, decision_note: note, linked_asset_id: asset ?? null, decided_by: x.me.staff_id, decided_by_name: x.me.display_name, decided_at: iso(0) });
      x.record("media_request.decided", "media_request", r.request_id, { status });
      return x.json(200, r).then(() => true);
    }

    /* ---------- languages and pairs ---------- */
    if (key === "GET /languages") {
      // a denied read is answered once (403): the route is handled — no 404 after it
      if (await need("content.read")) await x.json(200, { items: this.languages });
      return true;
    }
    if (key === "GET /language-pairs") {
      // a denied read is answered once (403): the route is handled — no 404 after it
      if (await need("content.read")) await x.json(200, { items: this.pairs });
      return true;
    }
    if ((m = path.match(/^\/languages\/([^/]+)$/)) && method === "PUT") {
      if (!(await need("lang.manage", true))) return true;
      if (body.code !== m[1]) return x.err(422, "LANGUAGE_CODE_MISMATCH").then(() => true);
      const i = this.languages.findIndex((l) => l.code === m![1]);
      if (i >= 0) this.languages[i] = body as unknown as Language;
      else this.languages.push(body as unknown as Language);
      x.record("lang.language_updated", "language", m[1]!, null);
      return x.json(200, body).then(() => true);
    }
    if ((m = path.match(/^\/language-pairs\/([^/]+)$/)) && method === "PUT") {
      if (!(await need("lang.manage", true))) return true;
      const { reason, ...pair } = body as P & { reason?: string };
      if (pair.pair_id !== m[1]) return x.err(422, "PAIR_ID_MISMATCH").then(() => true);
      if (pair.source === pair.target) return x.err(422, "PAIR_INVALID").then(() => true);
      const cur = this.pairs.find((p) => p.pair_id === m![1]);
      // sprint 11 (К5): the content locales of a pair with a course change only together with the content
      const locs = (xs: unknown) => (Array.isArray(xs) ? [...xs].map(String).sort().join(",") : "");
      if (cur?.course_id && locs(pair.ui_locales) !== locs(cur.ui_locales)) return x.err(422, "PAIR_INVALID", { field: "ui_locales" }).then(() => true);
      if (pair.status === "published" && cur?.status !== "published") {
        const missing: string[] = [];
        if (!pair.course_id || pair.course_id !== "en-core" || pair.pair_id !== "ru-en") missing.push("course");
        if (!cur || cur.readiness.lessons_published === 0) missing.push("lessons");
        if (!cur || cur.readiness.rubrics_published === 0) missing.push("rubrics");
        if (!cur || cur.readiness.locales_checked_pct < 100) missing.push("locales");
        if (!cur?.readiness.diagnostic_test) missing.push("diagnostic_test");
        if (missing.length) return x.err(422, "PAIR_NOT_READY", { missing }).then(() => true);
      }
      const card: PairCard = { ...(cur ?? { readiness: { skills: 0, lessons_published: 0, scenarios_published: 0, rubrics_published: 0, media_published: 0, diagnostic_test: null, locales_checked_pct: 0 }, learners: 0 }), ...(pair as unknown as PairCard) };
      if (cur) Object.assign(cur, card);
      else this.pairs.push(card);
      x.record("lang.pair_updated", "language_pair", m[1]!, { status: pair.status }, String(reason ?? ""));
      return x.json(200, card).then(() => true);
    }

    /* ---------- diagnostics ---------- */
    if (key === "GET /diagnostics/tests") {
      // a denied read is answered once (403): the route is handled — no 404 after it
      if (await need("content.read")) await x.json(200, { items: this.tests });
      return true;
    }
    if (key === "GET /diagnostics/stats") {
      // a denied read is answered once (403): the route is handled — no 404 after it
      if (await need("dashboard.read")) await x.json(200, C.dxStats(q.get("period") ?? "today"));
      return true;
    }
    if ((m = path.match(/^\/diagnostics\/tests\/([^/]+)\/versions\/(\d+)(\/publish)?$/))) {
      const t = this.tests.find((y) => y.test_id === m![1]);
      const v = Number(m[2]);
      const meta = t?.versions.find((y) => y.version === v);
      if (method === "GET") {
        if (!(await need("content.read"))) return true;
        if (!t || !meta) return x.err(404, "TEST_NOT_FOUND").then(() => true);
        const items = C.dxItems(v);
        const coverage: Record<string, Record<string, number>> = {};
        for (const it of items) ((coverage[String(it.area)] ??= {})[String(it.band)] = (coverage[String(it.area)]?.[String(it.band)] ?? 0) + 1);
        for (const a of ["vocabulary", "grammar", "reading", "listening"]) for (const b of ["A0", "A1", "A2", "B1", "B2"]) (coverage[a] ??= {})[b] ??= 0;
        return x.json(200, { test_id: t.test_id, version: v, status: meta.status, config: { items_per_area: 6 }, items, coverage }).then(() => true);
      }
      if (method === "POST" && m[3]) {
        if (!(await need("content.publish", true))) return true;
        if (!t || !meta) return x.err(404, "TEST_NOT_FOUND").then(() => true);
        if (meta.status !== "draft") return x.err(409, "TEST_VERSION_NOT_DRAFT").then(() => true);
        for (const y of t.versions) if (y.status === "published") y.status = "archived";
        Object.assign(meta, { status: "published", published_at: iso(0) });
        t.published_version = v;
        x.record("diagnostics.test_published", "diagnostic_test", t.test_id, { version: v }, String(body.reason ?? ""));
        return x.json(200, t).then(() => true);
      }
    }

    /* ---------- sprint 9: the course structure in one request ---------- */
    if ((m = path.match(/^\/content\/course\/([^/]+)\/tree$/)) && method === "GET") {
      if (!(await need("content.read"))) return true;
      const t = this.tree(decodeURIComponent(m[1]!));
      return (t ? x.json(200, t) : x.err(404, "CONTENT_NOT_FOUND")).then(() => true);
    }

    /* ---------- content entities ---------- */
    if (!path.startsWith("/content/")) return false;
    const [, , kindRaw, k2, sub, vRaw, action] = path.split("/");
    const kind = kindRaw as ContentKind;
    if (!KINDS.includes(kind)) return x.err(404, "CONTENT_KIND_UNKNOWN").then(() => true);
    const list = k2 ? this.vers[kind][k2] : undefined;

    if (!k2 && method === "GET") {
      if (!(await need("content.read"))) return true;
      const st = q.get("status");
      const lv = q.get("level");
      const qs = (q.get("q") ?? "").toLowerCase();
      const items = Object.keys(this.vers[kind])
        .sort()
        .map((k) => this.row(kind, k))
        .filter((r) => (!st || (st === "published" ? r.published_version != null : r.latest_status === st)) && (!lv || r.level === lv) && (!qs || r.key.includes(qs) || r.title.ru.toLowerCase().includes(qs) || r.title.uz.toLowerCase().includes(qs)));
      return x.json(200, { items, next_cursor: null }).then(() => true);
    }
    if (!k2 && method === "POST") {
      if (!(await need("content.edit"))) return true;
      const payload = (body.payload ?? {}) as P;
      const shape = kind === "word_set" ? wordSetShape(payload) : null;
      if (shape) return x.err(422, "VALIDATION_ERROR", { in: "body", field: shape, errors: [{ field: shape, rule: "additionalProperties", message: "", params: {} }] }).then(() => true);
      const kk = String(payload[KEY_FIELD[kind]] ?? "");
      if (!ID_RE.test(kk)) return x.err(422, "CONTENT_INVALID", { errors: [{ path: `payload.${KEY_FIELD[kind]}`, code: "SCHEMA_INVALID", message: "id" }] }).then(() => true);
      if (this.vers[kind][kk]) return x.err(409, "CONTENT_KEY_EXISTS").then(() => true);
      const v = this.put(kind, payload, { status: "draft", author_id: x.me.staff_id, created_at: iso(0) });
      x.record("content.version_created", kind, kk, { version: 1 });
      return x.json(201, this.view(v)).then(() => true);
    }
    if (!list) return x.err(404, "CONTENT_NOT_FOUND").then(() => true);

    if (!sub && method === "GET") {
      if (!(await need("content.read"))) return true;
      return x.json(200, { row: this.row(kind, k2!), versions: [...list].reverse().map((v) => this.meta(v)) }).then(() => true);
    }
    if (sub === "versions" && !vRaw && method === "POST") {
      if (!(await need("content.edit"))) return true;
      const open = list.find((v) => v.status === "draft" || v.status === "in_review");
      if (open) return x.err(409, "DRAFT_EXISTS", { version: open.version }).then(() => true);
      const from = list.find((v) => v.version === Number(body.from_version));
      if (!from) return x.err(404, "VERSION_NOT_FOUND").then(() => true);
      const lo = this.localesOf(kind, from.payload);
      const v = this.put(kind, from.payload, { status: "draft", author_id: x.me.staff_id, created_at: iso(0), locale_checks: { ru: lo.includes("ru") ? "draft" : "checked", uz: lo.includes("uz") ? "draft" : "checked" } });
      x.record("content.version_created", kind, k2!, { version: v.version, from: from.version });
      return x.json(201, this.view(v)).then(() => true);
    }
    if (sub === "archive" && method === "POST") {
      if (!(await need("content.publish", true))) return true;
      const pub = this.published(kind, k2!);
      if (!pub) return x.err(409, "CONTENT_NOT_PUBLISHED").then(() => true);
      if (kind === "scenario" && Object.values(this.vers.lesson).some((l) => l.some((v) => v.status === "published" && v.payload.scenario_id === k2)))
        return x.err(409, "CONTENT_IN_USE", { refs: [{ kind: "lesson", key: "l-03-cafe" }] }).then(() => true);
      Object.assign(pub, { status: "archived", archived_at: iso(0) });
      x.record("content.archived", kind, k2!, { version: pub.version }, String(body.reason ?? ""));
      return x.json(200, { row: this.row(kind, k2!) }).then(() => true);
    }
    if (sub === "rollback" && method === "POST") {
      if (!(await need("content.publish", true))) return true;
      const target = list.find((v) => v.version === Number(body.to_version));
      if (!target || target.status !== "archived" || !target.published_at) return x.err(409, "ROLLBACK_TARGET_INVALID", { status: target?.status ?? null }).then(() => true);
      const cur = this.published(kind, k2!);
      if (cur) Object.assign(cur, { status: "archived", archived_at: iso(0) });
      Object.assign(target, { status: "published", published_by: x.me.staff_id, published_at: iso(0), archived_at: null });
      x.record("content.rolled_back", kind, k2!, { published_version: target.version }, String(body.reason ?? ""));
      return x.json(200, this.view(target)).then(() => true);
    }
    if (sub !== "versions" || !vRaw) return x.err(404, "NOT_FOUND", { path }).then(() => true);
    const v = list.find((y) => y.version === Number(vRaw));
    if (!v) return x.err(404, "VERSION_NOT_FOUND").then(() => true);

    if (!action && method === "GET") {
      // a denied read is answered once (403): the route is handled — no 404 after it
      if (await need("content.read")) await x.json(200, this.view(v));
      return true;
    }
    if (!action && method === "PUT") {
      if (!(await need("content.edit"))) return true;
      if (v.status !== "draft") return x.err(409, "VERSION_NOT_DRAFT", { status: v.status }).then(() => true);
      if (body.expected_hash !== v.payload_hash) return x.err(409, "VERSION_CONFLICT", { payload_hash: v.payload_hash }).then(() => true);
      const payload = body.payload as P;
      const shape = kind === "word_set" ? wordSetShape(payload) : null;
      if (shape) return x.err(422, "VALIDATION_ERROR", { in: "body", field: shape, errors: [{ field: shape, rule: "pattern", message: "", params: {} }] }).then(() => true);
      if (payload[KEY_FIELD[kind]] !== k2) return x.err(422, "CONTENT_INVALID", { errors: [{ path: `payload.${KEY_FIELD[kind]}`, code: "KEY_CHANGED", message: "Идентификатор менять нельзя" }] }).then(() => true);
      const before = v.payload_hash;
      v.payload = payload;
      v.payload_hash = hash(payload);
      const rightsReset = kind === "media_asset" && !!v.rights_approved_at && before !== v.payload_hash;
      if (rightsReset) Object.assign(v, { rights_approved_by: null, rights_approved_at: null });
      const miss: Iss[] = [];
      const locales = this.localesOf(kind, payload);
      localized(payload, "payload", miss, locales);
      // sprint 11 (К5): a locale outside the pair is `checked` (the system sets it)
      const mark = (l: "ru" | "uz"): LocaleCheck => (!locales.includes(l) ? "checked" : miss.some((i) => i.code === "LOCALE_MISSING" && i.path.endsWith(`.${l}`)) ? "missing" : "draft");
      v.locale_checks = { ru: mark("ru"), uz: mark("uz") };
      if (!v.editors.includes(x.me.staff_id)) v.editors.push(x.me.staff_id);
      x.record("content.version_updated", kind, k2!, { rights_reset: rightsReset });
      return x.json(200, this.view(v)).then(() => true);
    }
    if (action === "validate" && method === "POST") {
      if (!(await need("content.read"))) return true;
      const errors = this.validate(kind, v, "publish");
      const warnings = this.warnings(kind, v.payload);
      return x.json(200, { ok: !errors.length, errors, ...(warnings.length ? { warnings } : {}) }).then(() => true);
    }
    if (action === "submit" && method === "POST") {
      if (!(await need("content.edit"))) return true;
      if (v.status !== "draft") return x.err(409, "VERSION_NOT_DRAFT", { status: v.status }).then(() => true);
      const errors = this.validate(kind, v, "submit");
      if (errors.length) return x.err(422, "CONTENT_INVALID", { errors }).then(() => true);
      Object.assign(v, { status: "in_review", submitted_at: iso(0) });
      x.record("content.submitted", kind, k2!, { version: v.version });
      return x.json(200, this.view(v)).then(() => true);
    }
    if (action === "review" && method === "POST") {
      if (!(await need("content.review"))) return true;
      if (v.status !== "in_review") return x.err(409, "VERSION_NOT_IN_REVIEW", { status: v.status }).then(() => true);
      if (v.editors.includes(x.me.staff_id) || v.author_id === x.me.staff_id) return x.err(409, "SELF_REVIEW").then(() => true);
      const lc = body.locale_checks as { ru: LocaleCheck; uz: LocaleCheck };
      // sprint 11 (К5): the UZ mark of ru-uz content is ignored — the system sets it
      const locales = this.localesOf(kind, v.payload);
      if (body.decision === "approve") {
        const miss = locales.filter((l) => lc?.[l] !== "checked").map((l) => ({ path: `locale_checks.${l}`, code: "LOCALE_NOT_CHECKED", message: `Отметьте проверку ${l.toUpperCase()}` }));
        if (miss.length) return x.err(422, "CONTENT_INVALID", { errors: miss }).then(() => true);
        Object.assign(v, { status: "approved", locale_checks: { ru: "checked", uz: "checked" } });
      } else Object.assign(v, { status: "draft", locale_checks: { ru: locales.includes("ru") ? lc.ru : "checked", uz: locales.includes("uz") ? lc.uz : "checked" } });
      Object.assign(v, { reviewer_id: x.me.staff_id, reviewed_at: iso(0), review_note: String(body.note ?? "") });
      x.record(body.decision === "approve" ? "content.reviewed" : "content.returned", kind, k2!, { version: v.version });
      return x.json(200, this.view(v)).then(() => true);
    }
    if (action === "publish" && method === "POST") {
      if (!(await need("content.publish", true))) return true;
      if (v.status === "published") return x.json(200, this.view(v)).then(() => true);
      if (v.status !== "approved") return x.err(409, "VERSION_NOT_APPROVED", { status: v.status }).then(() => true);
      const errors = this.validate(kind, v, "publish");
      if (errors.length) return x.err(422, "CONTENT_INVALID", { errors }).then(() => true);
      for (const y of list) if (y.status === "published" || (y.status === "approved" && y.version < v.version)) Object.assign(y, { status: "archived", archived_at: iso(0) });
      Object.assign(v, { status: "published", published_by: x.me.staff_id, published_at: iso(0) });
      x.record("content.published", kind, k2!, { published_version: v.version }, String(body.reason ?? ""));
      return x.json(200, this.view(v)).then(() => true);
    }
    if (action === "test-run" && method === "POST" && kind === "scenario") {
      if (!(await need("content.edit"))) return true;
      const r = testRun(v.payload as unknown as ScenarioPayload, iso(0));
      v.run = { ...r, hash: v.payload_hash };
      x.record("content.test_run", kind, k2!, { ok: r.ok, issues: r.issues.length });
      return x.json(200, r).then(() => true);
    }
    if (action === "rights-approve" && method === "POST" && kind === "media_asset") {
      if (!(await need("media.rights", true))) return true;
      if (!["draft", "in_review", "approved"].includes(v.status)) return x.err(409, "VERSION_IMMUTABLE", { status: v.status }).then(() => true);
      const errors = this.rights(v, "submit");
      if (errors.length) return x.err(422, "CONTENT_INVALID", { errors }).then(() => true);
      Object.assign(v, { rights_approved_by: x.me.staff_id, rights_approved_at: iso(0) });
      x.record("content.rights_approved", kind, k2!, null, String(body.note ?? ""));
      return x.json(200, this.view(v)).then(() => true);
    }
    await x.err(404, "NOT_FOUND", { path });
    return true;
  }

  /** e2e helper: the statuses of the versions of a key, oldest first */
  states(kind: ContentKind, key: string): VersionStatus[] {
    return (this.vers[kind][key] ?? []).map((v) => v.status);
  }
}
