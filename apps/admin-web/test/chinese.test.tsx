/**
 * Sprint 10 «Китайский язык» in admin-web (INTERNAL_API §1.3, §9; AT-126/127): the client mirrors of the catalog rules
 * for a course with the target language zh — pinyin (domain/pinyin.py: the same syllables, erhua, tone marks; golden
 * answers of the catalog below), the Chinese text (domain/text.py: substring, keys without spaces, hanzi count), the
 * checks with the catalog's paths and codes (lesson, scenario, word set, course level labels) — on the catalog's own
 * Chinese sample (services/catalog/tests/fixtures/zh_sample: no zh issue) and on broken copies; English — unchanged.
 * Editors: the pinyin field (digits → marks, the live counter), the split helper (typed through spaces → tokens), the
 * word table of a Chinese set (pinyin cells, no forms, the id follows the pinyin).
 */
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { useState, type ReactNode } from "react";
import { afterEach, describe, expect, it } from "vitest";
import type { Permission } from "@tilhero/contracts/admin";
import type { CoursePayload, LessonPayload, ScenarioPayload, WordSetPayload, WordSetWord } from "@tilhero/contracts/content";
import { I18nProvider } from "../src/i18n";
import { SessionCtx, type Session } from "../src/state/session";
import { ToastProvider } from "../src/ui/toasts";
import { EdCtx } from "../src/screens/content/fields";
import { byPath, pairTarget, scenarioLang, validateCourse, validateLesson, validatePayload, validateScenario, type Issue } from "../src/screens/content/model";
import { countProblem, marksFromDigits, parse, problem } from "../src/screens/content/pinyin";
import { autoTokens, contains, formKey, hanziCount, joinTokens, normalizeForm, splitTokens, tokensMatch, wordCount } from "../src/screens/content/text";
import { exampleHasWord, idFollows, wordIdBase, wordIdFor, wordSetIssues } from "../src/screens/content/wordSets";
import { parseForms } from "../src/screens/content/glossary";
import { WordSetEditor, WordSetPreview } from "../src/screens/content/WordSetEditor";
import { alignPinyin, PinyinField, TokensField } from "../src/screens/content/zhFields";
import { AGENT_IDS, isZhAgent } from "../src/screens/ai/model";

afterEach(cleanup);

const FIX = resolve(__dirname, "../../../services/catalog/tests/fixtures/zh_sample");
const fixture = <T,>(name: string): T => JSON.parse(readFileSync(resolve(FIX, `${name}.json`), "utf8")) as T;
const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v)) as T;
/** the codes the target language zh adds (or uses in a new way) */
const ZH_CODES = new Set(["HANZI_SCRIPT", "PINYIN_MISSING", "PINYIN_FORMAT", "PINYIN_MISMATCH", "TOKENS_MISSING", "TOKENS_MISMATCH", "ITEM_TYPE_NOT_ALLOWED", "VOICE_MISMATCH", "EXAMPLE_NO_WORD", "FORMS_INVALID", "CATEGORY_MISMATCH", "LEVEL_RANGE"]);
const zhOnly = (xs: Issue[]) => xs.filter((x) => ZH_CODES.has(x.code)).map((x) => `${x.path} ${x.code}`);
const codes = (xs: Issue[]) => xs.map((x) => `${x.path} ${x.code}`);

/* ---------------------------------------------------------------- pinyin = catalog domain/pinyin.py */

describe("pinyin: the catalog rules (golden answers of domain/pinyin.py)", () => {
  // generated with the catalog: parse() → syllables, erhua, tones; or PinyinError
  const GOLDEN: Record<string, [number, number, number[]] | null> = {
    "nǐ hǎo": [2, 0, [3, 3]],
    "nǐ hǎo!": [2, 0, [3, 3]],
    "ni3 hao3": null,
    lǎoshī: [2, 0, [3, 1]],
    xièxie: [2, 0, [4, 5]],
    "xī'ān": [2, 0, [1, 1]],
    xian: [1, 0, [5]],
    yìdiǎnr: [2, 1, [4, 3]],
    "nǚ'ér": [2, 0, [3, 2]],
    lǜ: [1, 0, [4]],
    "Wáng Míng!": [2, 0, [2, 2]],
    "hǎo, nǐ?": [2, 0, [3, 3]],
    "nǐ hǎo@": null,
    nǐhǎo: [2, 0, [3, 3]],
    nhǎo: null,
    hǎó: null,
    "hǎo ma?": [2, 0, [3, 5]],
    "Lǐ lǎoshī: …!": [3, 0, [3, 3, 1]],
    "lǎoshī, ___!": [2, 0, [3, 1]],
    "": null,
    "   ": null,
    zhōngguó: [2, 0, [1, 2]],
    Zhōngguó: [2, 0, [1, 2]],
    shuìjiào: [2, 0, [4, 4]],
    "bú kèqi": [3, 0, [2, 4, 5]],
    "méi guānxi": [3, 0, [2, 1, 5]],
    nüèdài: [2, 0, [4, 4]],
    "hǎo/hào": [2, 0, [3, 4]],
    "xiǎo péngyou": [3, 0, [3, 2, 5]],
    gēr: [1, 1, [1]],
    ér: [1, 0, [2]],
    wánr: [1, 1, [2]],
    shuǐguǒ: [2, 0, [3, 3]],
    Hànyǔ: [2, 0, [4, 3]],
  };
  it.each(Object.entries(GOLDEN))("%s", (text, want) => {
    if (want == null) {
      expect(problem(text)).not.toBeNull();
      return;
    }
    expect(problem(text)).toBeNull();
    const xs = parse(text);
    expect([xs.length, xs.filter((x) => x.erhua).length, xs.map((x) => x.tone)]).toEqual(want);
  });

  it("PINYIN_FORMAT reasons: digits, characters, a non-syllable, two marks, a mark on the wrong vowel, empty", () => {
    expect(problem("ni3 hao3")).toBe("digits");
    expect(problem("nǐ hǎo@")).toBe("chars");
    expect(problem("nǐ хорошо")).toBe("chars");
    expect(problem("nhǎo")).toBe("syllable");
    expect(problem("hǎó")).toBe("marks");
    expect(problem("haǒ")).toBe("mark_vowel");
    expect(problem("!?")).toBe("empty");
  });

  it("PINYIN_MISMATCH: syllables (erhua «r» for 儿) = hanzi; digits in the text or a broken format are not compared", () => {
    const ok = (t: string, p: string) => countProblem(t, p) == null;
    // golden answers of count_problem
    expect(ok("你好", "nǐ hǎo")).toBe(true);
    expect(ok("一点儿", "yìdiǎnr")).toBe(true);
    expect(ok("一点儿", "yì diǎn ér")).toBe(true);
    expect(ok("3点", "sān diǎn")).toBe(true);
    expect(ok("老师好！", "lǎoshī hǎo!")).toBe(true);
    expect(ok("老师", "lǎo")).toBe(false);
    expect(ok("你好", "ni3 hao3")).toBe(true);
    expect(ok("女儿", "nǚ'ér")).toBe(true);
    expect(ok("玩儿", "wánr")).toBe(true);
    expect(ok("小朋友", "xiǎo péngyou")).toBe(true);
    expect(countProblem("老师", "lǎo")).toEqual({ syllables: 1, erhua: 0, hanzi: 2 });
    // «r» not for 儿
    expect(ok("玩", "wánr")).toBe(false);
  });

  it("the helper: tone digits → marks (v / u: → ü, neutral 5 / 0 — no mark, capitals kept)", () => {
    expect(marksFromDigits("ni3 hao3")).toBe("nǐ hǎo");
    expect(marksFromDigits("lv4 lu:4 nü3")).toBe("lǜ lǜ nǚ");
    expect(marksFromDigits("xie4xie5")).toBe("xièxie");
    expect(marksFromDigits("Wang2 Ming2!")).toBe("Wáng Míng!");
    expect(marksFromDigits("liu2 gui4 zhou1 xue2sheng0")).toBe("liú guì zhōu xuésheng");
    expect(marksFromDigits("nǐ hǎo")).toBe("nǐ hǎo");
    expect(problem(marksFromDigits("lao3shi1"))).toBeNull();
  });
});

/* ---------------------------------------------------------------- text = catalog domain/text.py */

describe("Chinese text: keys without spaces, substring, hanzi count, the split helper; English unchanged", () => {
  it("form key, substring, normalised form, word count", () => {
    expect(formKey("我叫……", "zh")).toBe("我叫");
    expect(formKey("老师， 您好！", "zh")).toBe("老师您好");
    expect(contains("我是学生。", "学生", "zh")).toBe(true);
    expect(contains("我是学生。", "学 生", "zh")).toBe(true);
    expect(contains("我是学生。", "老师", "zh")).toBe(false);
    expect(contains("我是学生。", "。", "zh")).toBe(false);
    expect(normalizeForm("我叫……", "zh")).toBe("我叫");
    expect(normalizeForm("「你好」！", "zh")).toBe("你好");
    expect(wordCount("我是学生。", "zh")).toBe(4);
    expect(hanziCount("3点了")).toBe(2);
    // English: the same as before
    expect(formKey("Excuse me, where…")).toBe("excuse me where");
    expect(contains("Nice to meet you, Tom.", "meet you")).toBe(true);
    expect(contains("Nice to meet you", "eet")).toBe(false);
    expect(wordCount("It is well-known.")).toBe(3);
    expect(normalizeForm("My name is …")).toBe("my name is");
  });

  it("the split: typed through spaces, a first split by hanzi, glued = the text without spaces", () => {
    expect(splitTokens(" 我 是  学生 。 ")).toEqual(["我", "是", "学生", "。"]);
    expect(autoTokens("我十点睡觉。")).toEqual(["我", "十", "点", "睡", "觉", "。"]);
    expect(autoTokens("我3点去北京, Anna!")).toEqual(["我", "3", "点", "去", "北", "京", ",", "Anna", "!"]);
    expect(joinTokens(["老师", "，", "您好", "！"])).toBe("老师，您好！");
    expect(tokensMatch("老师， 您好！", ["老师", "，", "您好", "！"])).toBe(true);
    expect(tokensMatch("老师，您好！", ["老师", "您好", "！"])).toBe(false);
    expect(tokensMatch("你好！", [])).toBe(false);
  });

  it("pinyin of options follows the options; the pair language by its code", () => {
    expect(alignPinyin(["你好", "再见"], ["nǐ hǎo", "zàijiàn"], ["再见", "谢谢", "你好"])).toEqual(["zàijiàn", "", "nǐ hǎo"]);
    expect(alignPinyin(["我", "我"], ["wǒ", "wǒ2"], ["我"])).toEqual(["wǒ"]);
    expect(alignPinyin([], null, ["好"])).toEqual([""]);
    expect(pairTarget("ru-zh")).toBe("zh");
    expect(pairTarget("ru-en")).toBe("en");
    expect(pairTarget(null)).toBe("en");
    expect(scenarioLang({ pair_id: "ru-zh" })).toBe("zh");
    expect(scenarioLang({})).toBe("en");
  });

  it("glossary forms of a Chinese pair: without spaces and the Chinese marks", () => {
    expect(parseForms("我叫……\n我 叫\n你好！", "我叫", "zh")).toEqual(["我叫", "你好"]);
    expect(parseForms("Excuse me, where…\nexcuse me where", "excuse me")).toEqual(["excuse me, where"]);
  });
});

/* ---------------------------------------------------------------- the checks on the catalog's sample */

describe("checks of zh content = the catalog: its sample passes, broken copies give the catalog's paths and codes", () => {
  const lessons = fixture<LessonPayload[]>("lessons");
  const sets = fixture<WordSetPayload[]>("word_sets");
  const scenarios = fixture<ScenarioPayload[]>("scenarios");
  const course = fixture<CoursePayload>("course");

  it("the sample of the catalog (lessons, word set, scenario, course) — no zh issue", () => {
    for (const l of lessons) expect(zhOnly(validateLesson(l, "zh")), l.lesson_id).toEqual([]);
    for (const s of sets) expect(zhOnly(wordSetIssues(s, "zh")), s.set_id).toEqual([]);
    for (const s of scenarios) expect(zhOnly(validateScenario(s)), s.scenario_id).toEqual([]);
    expect(zhOnly(validateCourse(course))).toEqual([]);
    expect(scenarios.every((s) => scenarioLang(s) === "zh")).toBe(true);
  });

  it("lesson: hanzi, pinyin, split, example with the word, item types — at the catalog's paths", () => {
    const l = clone(lessons[0]!);
    l.key_words[0]!.en = "ni";
    l.key_words[1]!.pinyin = null;
    l.key_words[2]!.pinyin = "lao3";
    l.key_words[3]!.example_pinyin = "nín";
    l.key_words[4]!.example_tokens = null;
    l.key_words[5]!.example_en = "再见！";
    l.key_words[5]!.example_tokens = ["再见", "！"];
    l.examples[0]!.tokens = ["你", "好"];
    l.examples[1]!.en = "Laoshi, 您好！";
    l.control_items[0]!.type = "gap_fill";
    l.control_items[1]!.options_pinyin = ["xièxie"];
    l.control_items[1]!.options[1] = "zaijian";
    const got = zhOnly(validateLesson(l, "zh"));
    expect(got).toEqual(
      expect.arrayContaining([
        "payload.key_words[0].en HANZI_SCRIPT",
        "payload.key_words[0].pinyin PINYIN_MISMATCH",
        "payload.key_words[1].pinyin PINYIN_MISSING",
        "payload.key_words[2].pinyin PINYIN_FORMAT",
        "payload.key_words[3].example_pinyin PINYIN_MISMATCH",
        "payload.key_words[4].example_tokens TOKENS_MISSING",
        "payload.key_words[5].example_en EXAMPLE_NO_WORD",
        "payload.examples[0].tokens TOKENS_MISMATCH",
        "payload.examples[1].en HANZI_SCRIPT",
        "payload.control_items[0].type ITEM_TYPE_NOT_ALLOWED",
        "payload.control_items[1].options[1] HANZI_SCRIPT",
        "payload.control_items[1].options_pinyin PINYIN_MISSING",
      ]),
    );
  });

  it("scenario: line pinyin, sample pinyin one per sample, voices of the pair's language", () => {
    const s = clone(scenarios[0]!);
    const start = s.nodes[s.start_node]!;
    start.line_pinyin = null;
    start.transitions[0]!.examples_pinyin = [start.transitions[0]!.examples_pinyin![0]!];
    start.transitions[1]!.examples_pinyin![0] = "wo3";
    s.characters[0]!.voice = "en-GB";
    const got = zhOnly(validateScenario(s));
    expect(got).toEqual(
      expect.arrayContaining([
        `payload.characters[0].voice VOICE_MISMATCH`,
        `payload.nodes.${s.start_node}.line_pinyin PINYIN_MISSING`,
        `payload.nodes.${s.start_node}.transitions[0].examples_pinyin PINYIN_MISSING`,
        `payload.nodes.${s.start_node}.transitions[1].examples_pinyin[0] PINYIN_FORMAT`,
      ]),
    );
    // the pair ru-en: a zh voice is the mismatch; no pinyin is asked for
    const en = { ...clone(scenarios[0]!), pair_id: null };
    expect(zhOnly(validateScenario(en)).filter((x) => x.includes("PINYIN"))).toEqual([]);
    expect(zhOnly(validateScenario(en))).toContain("payload.characters[0].voice VOICE_MISMATCH");
  });

  it("word set: pinyin, split, word in the example by substring, no forms, no «irregular»; the duplicate by the key", () => {
    const s = clone(sets[0]!);
    s.icon = "irregular";
    s.words[0]!.pinyin = null;
    s.words[1]!.example_tokens = ["我", "们"];
    s.words[2]!.forms = ["们"];
    s.words[3]!.example_en = "我是学生。";
    s.words[3]!.example_tokens = ["我", "是", "学生", "。"];
    s.words[4]!.en = s.words[5]!.en.split("").join(" ");
    const got = zhOnly(wordSetIssues(s, "zh"));
    expect(got).toEqual(
      expect.arrayContaining([
        "payload.icon CATEGORY_MISMATCH",
        "payload.words[0].pinyin PINYIN_MISSING",
        "payload.words[1].example_tokens TOKENS_MISMATCH",
        "payload.words[2].forms FORMS_INVALID",
        "payload.words[3].example_en EXAMPLE_NO_WORD",
      ]),
    );
    expect(codes(wordSetIssues(s, "zh"))).toContain("payload.words[5].en WORD_DUPLICATE");
    // LOCALE_SCRIPT of the target language is replaced by HANZI_SCRIPT
    s.words[6]!.en = "мы";
    expect(codes(wordSetIssues(s, "zh"))).toContain("payload.words[6].en HANZI_SCRIPT");
    expect(codes(wordSetIssues(s, "zh"))).not.toContain("payload.words[6].en LOCALE_SCRIPT");
    expect(exampleHasWord({ en: "学生", forms: [], example_en: "我是学生。" }, "zh")).toBe(true);
    expect(exampleHasWord({ en: "学生", forms: [], example_en: "我是学生。" })).toBe(false);
  });

  it("course: a label of a band outside the bands of the course is LEVEL_RANGE (any pair)", () => {
    expect(codes(validateCourse({ ...course, level_end: "A2" }))).toContain("payload.level_labels.B1 LEVEL_RANGE");
    expect(codes(validateCourse({ ...course, level_labels: { ...course.level_labels, B2: null } })).filter((x) => x.includes("LEVEL_RANGE"))).toEqual([]);
    const { level_labels: _l, ...en } = course;
    expect(codes(validateCourse({ ...en, pair_id: "ru-en" }))).toEqual(codes(validateCourse({ ...en, pair_id: "ru-en", level_labels: null })));
  });

  it("validatePayload takes the language from the context; without it — English (unchanged)", () => {
    const l = clone(lessons[0]!);
    l.key_words[0]!.pinyin = null;
    expect(codes(validatePayload("lesson", l, { lang: "zh" }))).toContain("payload.key_words[0].pinyin PINYIN_MISSING");
    expect(codes(validatePayload("lesson", l))).not.toContain("payload.key_words[0].pinyin PINYIN_MISSING");
    expect(codes(validatePayload("word_set", sets[0]!, { lang: "zh" }))).toEqual(codes(validatePayload("word_set", sets[0]!, { lang: "zh" })));
  });
});

describe("English content: the checks give the same issues as before (no zh rules, no new codes)", () => {
  const en: LessonPayload = {
    lesson_id: "l-x",
    course_id: "en-core",
    module_id: "m1",
    title: { ru: "Т", uz: "T" },
    goal: { ru: "Ц", uz: "M" },
    level: "A1",
    kind: "core",
    audience: ["adults"],
    goals: [],
    topics: [],
    primary_skill_id: "s",
    secondary_skill_ids: [],
    prerequisite_skill_ids: [],
    duration_min: 20,
    stages: (["retrieval", "explanation", "roleplay", "assessment", "summary"] as const).map((type, i) => ({ type, minutes: [3, 5, 6, 4, 2][i]!, instructions: { ru: "и", uz: "i" } })),
    key_words: [{ en: "hello", gloss: { ru: "привет", uz: "salom" }, example_en: "Bye now." }],
    examples: [{ en: "Hi!", gloss: { ru: "Привет!", uz: "Salom!" } }],
    scenario_id: null,
    rubric_id: "r",
    control_items: [{ item_id: "c", type: "gap_fill", skill_id: "s", instruction: { ru: "в", uz: "q" }, prompt_en: "My name ___ Anna.", options: [], answer: ["is"] }],
    hints: [],
  };
  it("lesson: no pinyin, split or item type issues for English; a gap is fine", () => {
    const got = codes(validateLesson(en));
    expect(got).toEqual(codes(validateLesson(en, "en")));
    expect(got.filter((x) => /PINYIN|TOKENS|HANZI|ITEM_TYPE|EXAMPLE_NO_WORD/.test(x))).toEqual([]);
    expect(got).toEqual(["payload.key_words COUNT_OUT_OF_RANGE", "payload.examples COUNT_OUT_OF_RANGE", "payload.control_items NO_CONTROL_ITEMS"]);
  });
  it("scenario of ru-en with the English voices — no VOICE_MISMATCH; word ids from English as before", () => {
    const s: ScenarioPayload = { ...fixture<ScenarioPayload[]>("scenarios")[0]!, pair_id: null, characters: [{ id: "a", name: "Alex", role: { ru: "р", uz: "r" }, voice: "en-US" }] };
    expect(codes(validateScenario(s)).filter((x) => x.includes("VOICE"))).toEqual([]);
    expect(wordIdFor("Ice Cream!", new Set())).toBe("ice-cream");
    expect(wordIdBase("I")).toBe("w-i");
  });
});

describe("ids of Chinese words follow the pinyin without tones, spaces and apostrophes (as the seed)", () => {
  it("bú kèqi → bukeqi, nǚ'ér → nuer, taken → -2; a saved id does not follow", () => {
    expect(wordIdBase("bú kèqi", "zh")).toBe("bukeqi");
    expect(wordIdBase("nǚ'ér", "zh")).toBe("nuer");
    expect(wordIdBase("Hànyǔ", "zh")).toBe("hanyu");
    expect(wordIdFor("xuéxí", new Set(["xuexi"]), "zh")).toBe("xuexi-2");
    expect(idFollows("xuexi", "xuéxí", "zh")).toBe(true);
    expect(idFollows("study", "xuéxí", "zh")).toBe(false);
  });
});

/* ---------------------------------------------------------------- editors */

const session = (perms: Permission[]): Session => {
  const set = new Set(perms);
  return { me: null, can: (p) => set.has(p), canAny: (ps) => ps.some((p) => set.has(p)), refreshMe: async () => null, setMe: () => undefined, signOut: async () => undefined, reloadTheme: async () => undefined, themeVersion: null, adminLayout: null };
};
const ui = (node: ReactNode) =>
  render(
    <I18nProvider initial="ru">
      <SessionCtx.Provider value={session(["content.read", "content.edit"])}>
        <ToastProvider>{node}</ToastProvider>
      </SessionCtx.Provider>
    </I18nProvider>,
  );

function Pinyin({ start, text }: { start: string | null; text: string }) {
  const [v, setV] = useState<string | null>(start);
  return (
    <EdCtx.Provider value={{ lang: "ru", editable: true, issues: {}, tried: false, target: "zh" }}>
      <PinyinField path="payload.key_words[0].pinyin" label="Пиньинь" value={v} text={text} onChange={setV} testId="py" />
      <output data-testid="py-value">{v ?? "null"}</output>
    </EdCtx.Provider>
  );
}

function Tokens({ text, start }: { text: string; start: string[] | null }) {
  const [v, setV] = useState<string[] | null>(start);
  return (
    <EdCtx.Provider value={{ lang: "ru", editable: true, issues: {}, tried: false, target: "zh" }}>
      <TokensField path="payload.examples[0].tokens" text={text} value={v} onChange={setV} testId="tok" />
      <output data-testid="tok-value">{JSON.stringify(v)}</output>
    </EdCtx.Provider>
  );
}

describe("the pinyin field and the split helper", () => {
  it("pinyin: the live counter, «Цифры → знаки», empty → null, lang of pinyin", () => {
    ui(<Pinyin start="lao3shi1" text="老师" />);
    const input = screen.getByTestId("py");
    expect(input).toHaveAttribute("lang", "zh-Latn-pinyin");
    expect(screen.queryByTestId("py-count")).toBeNull();
    fireEvent.click(screen.getByTestId("py-marks"));
    expect(input).toHaveValue("lǎoshī");
    expect(screen.getByTestId("py-count")).toHaveTextContent("слогов 2 · иероглифов 2");
    expect(screen.queryByTestId("py-marks")).toBeNull();
    fireEvent.change(input, { target: { value: "lǎo" } });
    expect(screen.getByTestId("py-count")).toHaveClass("is-bad");
    fireEvent.change(input, { target: { value: " " } });
    expect(screen.getByTestId("py-value")).toHaveTextContent("null");
  });

  it("split: words through spaces → the list; the glued text and its state; «Разбить по иероглифам»", () => {
    ui(<Tokens text="老师，您好！" start={null} />);
    expect(screen.getByTestId("tok-state")).toHaveAttribute("data-state", "empty");
    fireEvent.click(screen.getByTestId("tok-auto"));
    expect(screen.getByTestId("tok-value")).toHaveTextContent(JSON.stringify(["老", "师", "，", "您", "好", "！"]));
    expect(screen.getByTestId("tok-state")).toHaveAttribute("data-state", "ok");
    const input = screen.getByTestId("tok");
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: "老师 您好 ！" } });
    expect(screen.getByTestId("tok-value")).toHaveTextContent(JSON.stringify(["老师", "您好", "！"]));
    expect(screen.getByTestId("tok-state")).toHaveAttribute("data-state", "bad");
    expect(screen.getByTestId("tok-state")).toHaveTextContent("老师您好！");
    // a trailing space while typing is kept in the input (the next word is on its way)
    fireEvent.change(input, { target: { value: "老师 ， 您好 ！ " } });
    expect(input).toHaveValue("老师 ， 您好 ！ ");
    expect(screen.getByTestId("tok-state")).toHaveAttribute("data-state", "ok");
  });
});

const zhWord = (word_id: string, en: string, pinyin: string, ex: string, exPy: string, tokens: string[]): WordSetWord => ({
  word_id,
  en,
  pinyin,
  part_of_speech: "verb",
  forms: [],
  gloss: { ru: "слово", uz: "soʻz" },
  example_en: ex,
  example_pinyin: exPy,
  example_tokens: tokens,
  example_gloss: { ru: "пример", uz: "misol" },
});

function Editor({ start, saved }: { start: WordSetPayload; saved?: WordSetPayload }) {
  const [p, setP] = useState(start);
  const issues = byPath(wordSetIssues(p, "zh"));
  return (
    <EdCtx.Provider value={{ lang: "ru", editable: true, issues, tried: true, target: "zh" }}>
      <WordSetEditor payload={p} set={(fn) => setP(fn)} ver={saved ? ({ payload: saved } as never) : null} isNew={!saved} dirty focus={null} goTo={() => undefined} onVersion={() => undefined} onIssues={() => undefined} />
      <output data-testid="payload">{JSON.stringify(p)}</output>
    </EdCtx.Provider>
  );
}

describe("the word table of a Chinese set", () => {
  const set: WordSetPayload = {
    set_id: "zh-ws-x",
    course_id: "zh-core",
    title: { ru: "Глаголы", uz: "Feʼllar" },
    description: { ru: "", uz: "" },
    category: "pos",
    part_of_speech: "verb",
    topic: null,
    level: "A1",
    audience: ["teens", "adults"],
    icon: "verb",
    order: 1,
    words: [zhWord("xuexi", "学习", "xuéxí", "我学习汉语。", "wǒ xuéxí Hànyǔ.", ["我", "学习", "汉语", "。"])],
  };
  it("pinyin cells, no forms, an example without its word, the id of a new word follows its pinyin", () => {
    ui(<Editor start={set} saved={set} />);
    expect(screen.getByTestId("wse-editor")).toHaveAttribute("data-target", "zh");
    expect(screen.getByTestId("zh-note")).toBeInTheDocument();
    expect(screen.getByTestId("wse-en-0")).toHaveAttribute("lang", "zh-Hans");
    expect(screen.getByTestId("wse-py-0")).toHaveValue("xuéxí");
    expect(screen.queryByTestId("wse-forms-0")).toBeNull();
    // «irregular» is not offered for Chinese
    expect(within(screen.getByTestId("wse-icon")).getByRole("option", { name: /Неправильные/ })).toBeDisabled();
    fireEvent.change(screen.getByTestId("wse-ex-0"), { target: { value: "我是学生。" } });
    expect(screen.getByTestId("wse-noword-0")).toBeInTheDocument();
    expect(screen.getByTestId("err-payload.words[0].example_en")).toHaveTextContent("Пример без слова");
    // the saved word keeps its id; a new one follows its pinyin
    fireEvent.change(screen.getByTestId("wse-py-0"), { target: { value: "xuéxi" } });
    expect(screen.getByTestId("wse-id-0")).toHaveValue("xuexi");
    fireEvent.click(screen.getByTestId("wse-add-word"));
    fireEvent.change(screen.getByTestId("wse-en-1"), { target: { value: "说" } });
    fireEvent.change(screen.getByTestId("wse-py-1"), { target: { value: "shuō" } });
    expect(screen.getByTestId("wse-id-1")).toHaveValue("shuo");
    const p = JSON.parse(screen.getByTestId("payload").textContent!) as WordSetPayload;
    expect(p.words[1]).toMatchObject({ word_id: "shuo", en: "说", pinyin: "shuō", forms: [], example_tokens: [] });
    expect(screen.getByTestId("err-payload.words[1].example_en")).toHaveTextContent("Заполните поле");
  });

  it("the preview: hanzi with pinyin, lang zh-Hans", () => {
    ui(<WordSetPreview payload={set} target="zh" />);
    const card = screen.getByTestId("wse-pv-en");
    expect(within(card).getByText("学习")).toHaveAttribute("lang", "zh-Hans");
    expect(within(card).getByText("xuéxí")).toHaveAttribute("lang", "zh-Latn-pinyin");
    expect(screen.getByTestId("wse-pv-ex")).toHaveTextContent("wǒ xuéxí Hànyǔ.");
  });
});

describe("agents of the Chinese course (sprint 10, stream E)", () => {
  it("20 agents; *_zh are marked", () => {
    // sprint 11 (ai.ts AgentId): + teaching_coach_uz, conversation_partner_uz, independent_evaluator_uz
    expect(AGENT_IDS).toHaveLength(23);
    expect(AGENT_IDS.filter(isZhAgent)).toEqual(["teaching_coach_zh", "conversation_partner_zh", "independent_evaluator_zh"]);
  });
});
