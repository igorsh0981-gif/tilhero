import type {
  Appeal,
  CourseTree,
  EvaluationView,
  LearnerSessionKind,
  LessonCard,
  LessonCardDetail,
  LessonCheck,
  LessonCheckItem,
  LessonHistoryItem,
  LessonPart,
  LessonSession,
  LessonStatus,
  LessonStep,
  LessonSummary,
  LevelCheckResult,
  ReadingView,
  SessionStage,
  StepItem,
  StepResult,
  Trajectory,
} from "@tilhero/contracts/bff";
import type { SessionKind } from "@tilhero/contracts/ai";
import type { Band, Localized } from "@tilhero/contracts/content";
import { canon, scriptIssue, uzKey } from "@tilhero/contracts/uz";

/**
 * Sprint 4 part of the mock telegram-bff (bff.ts «Спринт 4»): a small lesson engine with server-side state — the
 * session status machine, steps in order (409 STEP_NOT_CURRENT), the same answer to the same step answered the same way,
 * a roleplay graph (choices and free text by keywords, a clarification after an unclear answer, only choices after two,
 * outcomes success / alt_success / fail with one retry), the check without hints (no correctness until the summary),
 * the summary with an evaluation by rules, appeals and their decision, history. Children: kids content, choices only,
 * free text → 403 KIDS_NOT_ALLOWED. Pure TS — used by Playwright (mock-bff.ts) and by vitest (screens tests).
 *
 * Sprint 9 (bff.ts «Спринт 9 · поток C / D»): every lesson card is a short lesson (three parts with minutes); the lesson
 * MICRO_LESSON plays in that format — word introduction, practice items with the correctness at once (the meaning, the
 * English word, «послушай и выбери», pairs), the pause between the parts, the tip, the assembly of a phrase, the gap, the
 * roleplay «choices first», the check without hints; two mistakes in a row → the easy mode (3 options and the hint).
 * The old lesson l-a1-03-cafe stays a classic session (started before the release). «Слишком сложно» lowers the
 * working level (one step below the lesson, not below A0) and offers the first lesson of the new level; «Как вам урок?»
 * once; «Проверить уровень» — 5 closed items, 80 % counts the level, one attempt a day; «Все уроки» — the course tree with
 * the statuses; the working level («Мой уровень»).
 */
export interface LessonsScenario {
  /** AI unavailable (budget, emergency stop): ai_degraded, choices only */
  aiDegraded?: boolean;
  /** an unfinished session exists at start */
  active?: "paused" | "in_progress";
  /** finish → evaluation null («оценка появится позже») */
  evaluationLater?: boolean;
  /** with evaluationLater: the evaluation is ready at this GET of the summary (1 — the first re-read) */
  evaluationAfterReads?: number;
  /** a completed lesson in the history, its appeal decided this way */
  decided?: "upheld" | "corrected";
  /** with decided: how long ago (default 2 days); more than 90 — the appeal text and the error fragments are erased
   *  (reason null, evidence and correction "") */
  decidedDaysAgo?: number;
  /** lessons answers 409 AI_BUSY this many times (the same answer is still processed) to a free text / «проще» */
  aiBusy?: number;
  /** a completed lesson in the history, evaluated this many days ago, no appeal (the 14-day appeal window) */
  evaluatedDaysAgo?: number;
  /** the AI goes away on the first free text of the roleplay (budget reached): «Let's choose an answer», choices only,
   *  the session becomes ai_degraded (lessons flow.py) */
  aiDropsOnText?: boolean;
  /** the listening step of a media session has the audio file (has_audio; the bytes — GET /v1/media/m-own-coffee/audio) */
  listenFile?: boolean;
  /** sprint 8 (paywall, BILLING_ENFORCED): a lesson / scenario of a learner 14+ goes with ready replies by the plan */
  aiLocked?: "no_subscription" | "feature_not_in_plan" | "minutes_exhausted" | "billing_unavailable";
  /** sprint 8: AI minutes left after the hold on a lesson / scenario with AI («ИИ: осталось N мин») */
  aiMinutesLeft?: number;
  /** sprint 9: the working level at start (absent — by the placement test: A1 for an adult, A0 for a child) */
  workingBand?: Band;
  /** sprint 9: «Проверить уровень» of these bands was taken less than a day ago (409 LEVEL_CHECK_TOO_SOON) */
  checkedToday?: Band[];
}

/** Sprint 9: the short lesson of the mock (format micro, A0, for adults and children). */
export const MICRO_LESSON = "l-a0-02-numbers";
const PARTS3: Array<{ part: LessonPart; minutes: number }> = [
  { part: "words", minutes: 5 },
  { part: "phrases", minutes: 4 },
  { part: "dialogue", minutes: 6 },
];
/** The practice fields of a StepItem (lessons sends them on every item). */
const ITEM9 = { speech_text: null, pairs: null, easy: false, auto_hint: null, practice: false } as const;

const L = (ru: string, uz: string): Localized => ({ ru, uz });
const DAY = 24 * 3600_000;
const STAGES5: Array<{ type: "retrieval" | "explanation" | "roleplay" | "assessment" | "summary"; minutes: number }> = [
  { type: "retrieval", minutes: 3 },
  { type: "explanation", minutes: 4 },
  { type: "roleplay", minutes: 8 },
  { type: "assessment", minutes: 3 },
  { type: "summary", minutes: 2 },
];

type Key = number | string | string[] | Array<[number, number]>;
interface ItemDef {
  item_id: string;
  item_type: Extract<LessonStep, { type: "item" }>["item"]["item_type"];
  instruction: Localized;
  prompt_en: string;
  options: string[];
  key: Key;
  right: string;
  hint?: Localized;
  /** sprint 9: a practice item of a short lesson (correctness at once) and what it carries */
  practice?: { speech_text?: string; pairs?: { left: string[]; right: string[] } };
  /** sprint 10: an item of Chinese — the pinyin of the prompt, of the options, of the left words of the pairs */
  zh?: { prompt_pinyin?: string | null; options_pinyin?: string[] | null; left_pinyin?: string[] };
  /** sprint 11: an item of Uzbek (lang uz; a typed gap is compared by uzKey — any apostrophe, any case) */
  uz?: true;
  /** sprint 11 · stream R: the type of a mistake of a check item (lessons lesson_check.error_type; by default — by the type) */
  etype?: string;
}
interface Node {
  speaker: string;
  line: string;
  gloss: Localized;
  clarify: string;
  hint: Localized;
  /** choice → next node or end */
  to: Array<{ id: string; text: string; next: string; words: string[]; py?: string }>;
  /** sprint 10: the pinyin of the line (Chinese) */
  py?: string;
}
interface Graph {
  scenario_id: string;
  character: { id: string; name: string; role: Localized; voice: "en-GB" | "en-US" | "zh-CN" | "zh-CN-m" | "uz-UZ" | "uz-UZ-m" };
  start: string;
  nodes: Record<string, Node>;
  ends: Record<string, { outcome: "success" | "alt_success" | "fail"; line: string; gloss: Localized; summary: Localized }>;
}
type Def =
  | { kind: "notice"; stage: SessionStage; text: Localized }
  | { kind: "explanation"; stage: SessionStage; instructions: Localized; examples: Array<{ en: string; gloss: Localized }>; key_words: Array<{ en: string; gloss: Localized; example_en: string }>; simpler: Array<{ en: string; gloss: Localized }> }
  | { kind: "item"; stage: SessionStage; item: ItemDef; graded: boolean }
  | { kind: "roleplay"; graph: Graph }
  | { kind: "roleplay_end" }
  | { kind: "listen"; stage: SessionStage }
  | { kind: "open_answer"; prompt: Localized }
  /** sprint 5: the text of a reading session (then the questions — items of the stage "questions", graded later) */
  | { kind: "reading"; reading: ReadingView }
  /** sprint 9: the steps of a short lesson */
  | { kind: "word_intro"; words: Array<{ word_id: string; en: string; gloss: Localized; example_en: string; example_gloss: Localized | null; pinyin?: string; example_pinyin?: string; strokes?: string[] }> }
  | { kind: "tip"; text: Localized; examples: Array<{ en: string; gloss: Localized; pinyin?: string }> }
  | { kind: "part_done"; part: LessonPart; index: number; next: LessonPart | null }
  | { kind: "done" };

/** A question to a reading text (mock catalog): single_choice / true_false (as single_choice ["True","False"]) / gap_fill. */
export interface ReadingQuestionDef {
  item_id: string;
  item_type: "single_choice" | "gap_fill";
  instruction: Localized;
  prompt_en: string;
  options: string[];
  key: number | string;
  right: string;
}

/* ---------------------------------------------------------------- content */

const CAFE: Graph = {
  scenario_id: "sc-cafe-order",
  character: { id: "tom", name: "Tom", role: L("Официант", "Ofitsiant"), voice: "en-GB" },
  start: "n1",
  nodes: {
    n1: {
      speaker: "tom",
      line: "Hi! What can I get you?",
      gloss: L("Привет! Что вам принести?", "Salom! Sizga nima olib kelay?"),
      clarify: "Sorry, what would you like to drink?",
      hint: L("Попросите вежливо: I’d like a …, please.", "Xushmuomala soʻrang: I’d like a …, please."),
      to: [
        { id: "c1", text: "I’d like a latte, please.", next: "n2", words: ["like", "latte", "coffee", "tea", "could"] },
        { id: "c2", text: "Give me coffee. Now.", next: "end_fail", words: ["give me", "now"] },
      ],
    },
    n2: {
      speaker: "tom",
      line: "Sure! Anything else?",
      gloss: L("Конечно! Что-нибудь ещё?", "Albatta! Yana biror narsa?"),
      clarify: "Sorry? Would you like anything else?",
      hint: L("Попросите счёт: Could I have the bill?", "Hisobni soʻrang: Could I have the bill?"),
      to: [
        { id: "c3", text: "No, thanks. Could I have the bill?", next: "end_ok", words: ["bill", "check"] },
        { id: "c4", text: "That’s all, thank you.", next: "end_alt", words: ["all", "thank"] },
      ],
    },
  },
  ends: {
    end_ok: { outcome: "success", line: "Here is your bill. Have a nice day!", gloss: L("Вот ваш счёт. Хорошего дня!", "Mana hisobingiz. Kuningiz xayrli oʻtsin!"), summary: L("Вы заказали латте и вежливо попросили счёт.", "Latte buyurtma qildingiz va hisobni xushmuomala soʻradingiz.") },
    end_alt: { outcome: "alt_success", line: "Great, enjoy your latte!", gloss: L("Отлично, приятного латте!", "Ajoyib, latte yoqimli boʻlsin!"), summary: L("Заказ сделан, но счёт вы не попросили.", "Buyurtma qilindi, lekin hisobni soʻramadingiz.") },
    end_fail: { outcome: "fail", line: "Hmm… I’ll come back later.", gloss: L("Хм… Я подойду позже.", "Hmm… Keyinroq kelaman."), summary: L("Официант обиделся на резкую просьбу.", "Ofitsiant qoʻpol iltimosdan xafa boʻldi.") },
  },
};

const ZOO: Graph = {
  scenario_id: "sc-kids-zoo",
  character: { id: "max", name: "Max", role: L("Смотритель зоопарка", "Hayvonot bogʻi xodimi"), voice: "en-GB" },
  start: "n1",
  nodes: {
    n1: {
      speaker: "max",
      line: "Look! What is this animal?",
      gloss: L("Смотри! Что это за животное?", "Qara! Bu qanday hayvon?"),
      clarify: "Is it a lion or a tiger?",
      hint: L("Это лев — a lion.", "Bu sher — a lion."),
      to: [
        { id: "c1", text: "It’s a lion!", next: "n2", words: ["lion"] },
        { id: "c2", text: "It’s a fish!", next: "n1b", words: ["fish"] },
      ],
    },
    n1b: {
      speaker: "max",
      line: "Hmm, look again. It has a big mane!",
      gloss: L("Посмотри ещё раз. У него большая грива!", "Yana qara. Uning katta yoli bor!"),
      clarify: "A lion or a fish?",
      hint: L("У льва есть грива.", "Sherning yoli bor."),
      to: [{ id: "c3", text: "Oh! It’s a lion!", next: "n2", words: ["lion"] }],
    },
    n2: {
      speaker: "max",
      line: "Yes! What colour is it?",
      gloss: L("Да! Какого он цвета?", "Ha! U qanday rangda?"),
      clarify: "Is it yellow?",
      hint: L("Жёлтый — yellow.", "Sariq — yellow."),
      to: [
        { id: "c4", text: "It’s yellow!", next: "end_ok", words: ["yellow"] },
        { id: "c5", text: "It’s blue!", next: "end_alt", words: ["blue"] },
      ],
    },
  },
  ends: {
    end_ok: { outcome: "success", line: "Great job! You know animals!", gloss: L("Молодец! Ты знаешь животных!", "Barakalla! Sen hayvonlarni bilasan!"), summary: L("Ты назвал животное и его цвет.", "Hayvonni va uning rangini aytding.") },
    end_alt: { outcome: "alt_success", line: "Ha-ha, a blue lion! Funny!", gloss: L("Ха-ха, синий лев! Смешно!", "Ha-ha, koʻk sher! Kulgili!"), summary: L("Ты назвал животное — цвет повторим.", "Hayvonni aytding — rangni takrorlaymiz.") },
    end_fail: { outcome: "fail", line: "Let’s try again later!", gloss: L("Попробуем позже!", "Keyinroq urinamiz!"), summary: L("Попробуем ещё раз.", "Yana urinib koʻramiz.") },
  },
};

const ITEMS = {
  bill: { item_id: "r-bill", item_type: "single_choice", instruction: L("Выберите перевод", "Tarjimani tanlang"), prompt_en: "the bill", options: ["счёт", "чек", "очередь"], key: 0, right: "счёт", hint: L("Его просят в конце ужина.", "Uni kechki ovqat oxirida soʻraydilar.") },
  order: { item_id: "r-order", item_type: "order_words", instruction: L("Соберите вопрос «Можно мне счёт?»", "«Hisobni bersangiz?» savolini tuzing"), prompt_en: "Put the words in order", options: ["the", "Could", "bill?", "I", "have"], key: ["Could", "I", "have", "the", "bill?"], right: "Could I have the bill?", hint: L("Начните с Could.", "Could bilan boshlang.") },
  meaning: { item_id: "m-like", item_type: "meaning_check", instruction: L("Проверим понимание", "Tushunishni tekshiramiz"), prompt_en: "What does «I’d like» mean?", options: ["я бы хотел", "мне нравится", "я люблю"], key: 0, right: "я бы хотел" },
  gap: { item_id: "a-gap", item_type: "gap_fill", instruction: L("Впишите пропущенное слово", "Tushib qolgan soʻzni yozing"), prompt_en: "I’d ___ a tea, please.", options: [], key: "like", right: "like", etype: "grammar" },
  trans: { item_id: "a-trans", item_type: "translate_choice", instruction: L("Выберите перевод фразы", "Ibora tarjimasini tanlang"), prompt_en: "Could I have some water?", options: ["Можно мне воды?", "Где вода?", "У меня есть вода."], key: 0, right: "Можно мне воды?" },
  kidColour: { item_id: "k-colour", item_type: "single_choice", instruction: L("Выбери перевод", "Tarjimani tanla"), prompt_en: "yellow", options: ["жёлтый", "синий", "красный"], key: 0, right: "жёлтый" },
  mxWhat: { item_id: "mx-what", item_type: "comprehension", instruction: L("Что заказал Азиз?", "Aziz nima buyurtma qildi?"), prompt_en: "What did Aziz order?", options: ["a tea", "a latte to go", "a cake"], key: 1, right: "a latte to go" },
  mxLines: { item_id: "mx-lines", item_type: "order_lines", instruction: L("Расставьте реплики по порядку", "Replikalarni tartib bilan joylashtiring"), prompt_en: "Put the lines in order", options: ["A latte to go, please.", "Hi! What would you like?"], key: ["Hi! What would you like?", "A latte to go, please."], right: "Hi! What would you like? / A latte to go, please." },
  mxGap: { item_id: "mx-gap", item_type: "gap_fill_media", instruction: L("Выберите пропущенное слово", "Tushib qolgan soʻzni tanlang"), prompt_en: "A latte ___ go, please.", options: ["to", "for", "at"], key: "to", right: "to" },
  mxPhrase: { item_id: "mx-phrase", item_type: "phrase_meaning", instruction: L("Что значит фраза?", "Ibora nimani anglatadi?"), prompt_en: "to go", options: ["с собой", "идти", "уйти"], key: 0, right: "с собой" },
} satisfies Record<string, ItemDef>;

const EXPLAIN: Extract<Def, { kind: "explanation" }> = {
  kind: "explanation",
  stage: "explanation",
  instructions: L(
    "«I want» в кафе звучит резко. Вежливо — I’d like (я бы хотел) или Could I have…? (можно мне…?).",
    "Kafeda «I want» qoʻpol eshitiladi. Xushmuomala — I’d like (men … xohlardim) yoki Could I have…? (menga … bersangiz?).",
  ),
  examples: [
    { en: "I’d like the soup, please.", gloss: L("Мне суп, пожалуйста.", "Menga shoʻrva, iltimos.") },
    { en: "Could I have some water?", gloss: L("Можно мне воды?", "Menga suv bersangiz?") },
    { en: "We’d like to order now.", gloss: L("Мы хотели бы заказать.", "Biz hozir buyurtma bermoqchimiz.") },
  ],
  key_words: [
    { en: "I’d like", gloss: L("я бы хотел", "men … xohlardim"), example_en: "I’d like a latte." },
    { en: "the bill", gloss: L("счёт", "hisob"), example_en: "Could I have the bill?" },
    { en: "to go", gloss: L("с собой", "olib ketish uchun"), example_en: "A coffee to go, please." },
  ],
  simpler: [
    { en: "I’d like a tea.", gloss: L("Мне чай.", "Menga choy.") },
    { en: "Could I have a cake?", gloss: L("Можно мне пирожное?", "Menga pirojniy bersangiz?") },
  ],
};

const KIDS_EXPLAIN: Extract<Def, { kind: "explanation" }> = {
  kind: "explanation",
  stage: "explanation",
  instructions: L("Животные по-английски: a lion — лев, a cat — кошка. Цвет говорим так: It’s yellow!", "Hayvonlar inglizcha: a lion — sher, a cat — mushuk. Rangni shunday aytamiz: It’s yellow!"),
  examples: [{ en: "It’s a lion!", gloss: L("Это лев!", "Bu sher!") }],
  key_words: [{ en: "yellow", gloss: L("жёлтый", "sariq"), example_en: "It’s yellow!" }],
  simpler: [{ en: "It’s a cat!", gloss: L("Это кошка!", "Bu mushuk!") }],
};

function lessonPlan(kids: boolean, full: boolean): Def[] {
  if (kids) {
    return [
      { kind: "notice", stage: "retrieval", text: L("Повторять пока нечего — сразу к новому.", "Hozircha takrorlash yoʻq — yangisiga oʻtamiz.") },
      KIDS_EXPLAIN,
      { kind: "roleplay", graph: ZOO },
      { kind: "roleplay_end" },
      { kind: "item", stage: "assessment", item: ITEMS.kidColour, graded: true },
      { kind: "done" },
    ];
  }
  return [
    { kind: "item", stage: "retrieval", item: ITEMS.bill, graded: false },
    { kind: "item", stage: "retrieval", item: ITEMS.order, graded: false },
    EXPLAIN,
    { kind: "item", stage: "explanation", item: ITEMS.meaning, graded: false },
    { kind: "roleplay", graph: CAFE },
    { kind: "roleplay_end" },
    { kind: "item", stage: "assessment", item: ITEMS.gap, graded: true },
    { kind: "item", stage: "assessment", item: ITEMS.trans, graded: true },
    ...(full ? [{ kind: "open_answer" as const, prompt: L("Напишите, как вы закажете кофе с собой и попросите счёт.", "Olib ketish uchun qahva buyurtma qilishni va hisobni soʻrashni yozing.") }] : []),
    { kind: "done" },
  ];
}

const MEDIA_PLAN: Def[] = [
  { kind: "listen", stage: "listen" },
  { kind: "item", stage: "exercises", item: ITEMS.mxWhat, graded: true },
  { kind: "item", stage: "exercises", item: ITEMS.mxLines, graded: true },
  { kind: "item", stage: "exercises", item: ITEMS.mxGap, graded: true },
  { kind: "item", stage: "exercises", item: ITEMS.mxPhrase, graded: true },
  { kind: "done" },
];

/** Sprint 9: the short lesson «Числа 0–20» (A0): the words, the phrases, the dialogue and the check. */
const NUMBERS_GRAPH: Graph = {
  scenario_id: "sc-a0-shop-numbers",
  character: { id: "ann", name: "Ann", role: L("Продавец", "Sotuvchi"), voice: "en-GB" },
  start: "n1",
  nodes: {
    n1: {
      speaker: "ann",
      line: "Hello! How many apples?",
      gloss: L("Здравствуйте! Сколько яблок?", "Salom! Nechta olma?"),
      clarify: "Sorry? How many?",
      hint: L("Скажите число: Two, please.", "Sonni ayting: Two, please."),
      to: [
        { id: "c-two", text: "Two, please.", next: "end_ok", words: ["two"] },
        { id: "c-ten", text: "Ten apples, please.", next: "end_alt", words: ["ten"] },
      ],
    },
  },
  ends: {
    end_ok: { outcome: "success", line: "Here you are. Two apples!", gloss: L("Пожалуйста. Два яблока!", "Mana. Ikkita olma!"), summary: L("Вы купили два яблока.", "Ikkita olma sotib oldingiz.") },
    end_alt: { outcome: "alt_success", line: "Ten? Wow! Here you are.", gloss: L("Десять? Ого! Пожалуйста.", "Oʻnta? Voy! Mana."), summary: L("Вы купили десять яблок.", "Oʻnta olma sotib oldingiz.") },
    end_fail: { outcome: "fail", line: "Let’s try again.", gloss: L("Попробуем ещё раз.", "Yana urinib koʻramiz."), summary: L("Попробуем ещё раз.", "Yana urinib koʻramiz.") },
  },
};
const MC_WORDS = [
  { word_id: "kw-1", en: "one", gloss: L("один", "bir"), example_en: "I have one cat.", example_gloss: L("У меня один кот.", "Mening bitta mushugim bor.") },
  { word_id: "kw-2", en: "two", gloss: L("два", "ikki"), example_en: "Two coffees, please.", example_gloss: null },
  { word_id: "kw-3", en: "three", gloss: L("три", "uch"), example_en: "Three books.", example_gloss: null },
];
const MICRO_ITEMS = {
  mc: { item_id: "mc-kw-1", item_type: "meaning_choice", instruction: L("Выберите перевод", "Tarjimani tanlang"), prompt_en: "one", options: ["два", "один", "три", "десять"], key: 1, right: "один", hint: L("Перевод начинается на «о».", "Tarjima «b» harfi bilan boshlanadi."), practice: {} },
  ec: { item_id: "ec-kw-3", item_type: "en_choice", instruction: L("Как сказать по-английски: «три»?", "Inglizcha qanday aytiladi: «uch»?"), prompt_en: "", options: ["ten", "two", "three", "one"], key: 2, right: "three", hint: L("Слово начинается на «t».", "Soʻz «t» harfi bilan boshlanadi."), practice: {} },
  lc: { item_id: "lc-kw-2", item_type: "listen_choice", instruction: L("Послушайте и выберите слово", "Tinglang va soʻzni tanlang"), prompt_en: "", options: ["three", "two", "one", "ten"], key: 1, right: "two", hint: L("Перевод: «два».", "Tarjimasi: «ikki»."), practice: { speech_text: "two" } },
  mp: { item_id: "mp-1", item_type: "match_pairs", instruction: L("Соедините пары", "Juftlarni toping"), prompt_en: "", options: [], key: [[0, 1], [1, 2], [2, 0]], right: "one — один; two — два; three — три", hint: L("Первая пара: one — один.", "Birinchi juftlik: one — bir."), practice: { pairs: { left: ["one", "two", "three"], right: ["три", "один", "два"] } } },
  as: { item_id: "as-ex-1", item_type: "assemble", instruction: L("Соберите фразу: «Два кофе, пожалуйста»", "Iborani tuzing: «Ikkita qahva, iltimos»"), prompt_en: "", options: ["please.", "Two", "coffees,"], key: ["Two", "coffees,", "please."], right: "Two coffees, please.", hint: L("Фраза начинается со слова «Two».", "Ibora «Two» soʻzi bilan boshlanadi."), practice: {} },
  gf: { item_id: "gf-ex-2", item_type: "gap_fill", instruction: L("Вставьте слово", "Soʻzni qoʻying"), prompt_en: "I have ___ cat.", options: ["two", "one", "three"], key: "one", right: "one", hint: L("Перевод фразы: «У меня один кот».", "Iboraning tarjimasi: «Mening bitta mushugim bor»."), practice: {} },
  check: { item_id: "c-num-1", item_type: "single_choice", instruction: L("Выберите перевод", "Tarjimani tanlang"), prompt_en: "three", options: ["три", "два", "десять"], key: 0, right: "три" },
} satisfies Record<string, ItemDef>;

const TIP_SIMPLER = [
  { en: "three books", gloss: L("три книги", "uchta kitob") },
  { en: "one cat", gloss: L("одна кошка", "bitta mushuk") },
];

function microPlan(): Def[] {
  return [
    { kind: "word_intro", words: MC_WORDS },
    { kind: "item", stage: "words", item: MICRO_ITEMS.mc, graded: false },
    { kind: "item", stage: "words", item: MICRO_ITEMS.lc, graded: false },
    { kind: "item", stage: "words", item: MICRO_ITEMS.ec, graded: false },
    { kind: "item", stage: "words", item: MICRO_ITEMS.mp, graded: false },
    { kind: "part_done", part: "words", index: 1, next: "phrases" },
    { kind: "tip", text: L("Число ставим перед словом: two coffees, three books.", "Son soʻzdan oldin keladi: two coffees, three books."), examples: [{ en: "two coffees", gloss: L("два кофе", "ikkita qahva") }] },
    { kind: "item", stage: "phrases", item: MICRO_ITEMS.as, graded: false },
    { kind: "item", stage: "phrases", item: MICRO_ITEMS.gf, graded: false },
    { kind: "part_done", part: "phrases", index: 2, next: "dialogue" },
    { kind: "roleplay", graph: NUMBERS_GRAPH },
    { kind: "roleplay_end" },
    { kind: "item", stage: "assessment", item: MICRO_ITEMS.check, graded: true },
    { kind: "done" },
  ];
}

/* ---------------------------------------------------------------- sprint 10: a short lesson of Chinese */

/** Sprint 10: the short lesson of Chinese (pair ru-zh, course zh-core, A0 «Пиньинь и тоны»). */
export const ZH_LESSON = "zh-l-a0-01-tones";
export const ZH_LABELS = { A0: L("Пиньинь и тоны", "Pinyin va tonlar"), A1: L("HSK 1", "HSK 1"), A2: L("HSK 2", "HSK 2"), B1: L("HSK 3", "HSK 3") };
const ZH_GRAPH: Graph = {
  scenario_id: "zh-sc-a0-01-hello",
  character: { id: "wang", name: "王方", role: L("Новый знакомый", "Yangi tanish"), voice: "zh-CN" },
  start: "n1",
  nodes: {
    n1: {
      speaker: "wang",
      line: "你好！你叫什么名字？",
      py: "nǐ hǎo! nǐ jiào shénme míngzi?",
      gloss: L("Привет! Как тебя зовут?", "Salom! Isming nima?"),
      clarify: "对不起，请再说一遍。",
      hint: L("Представьтесь: 我叫…", "Oʻzingizni tanishtiring: 我叫…"),
      to: [
        { id: "c-name", text: "你好！我叫阿齐兹。", py: "nǐ hǎo! wǒ jiào Āqízī.", next: "end_ok", words: ["我叫"] },
        { id: "c-bye", text: "再见！", py: "zàijiàn!", next: "end_alt", words: ["再见"] },
      ],
    },
  },
  ends: {
    end_ok: { outcome: "success", line: "很高兴认识你！", gloss: L("Рад знакомству!", "Tanishganimdan xursandman!"), summary: L("Вы поздоровались и назвали своё имя.", "Salomlashdingiz va ismingizni aytdingiz.") },
    end_alt: { outcome: "alt_success", line: "再见！", gloss: L("До свидания!", "Xayr!"), summary: L("Вы попрощались.", "Xayrlashdingiz.") },
    end_fail: { outcome: "fail", line: "对不起。", gloss: L("Извините.", "Kechirasiz."), summary: L("Попробуем ещё раз.", "Yana urinib koʻramiz.") },
  },
};
const ZH_WORDS = [
  { word_id: "zh-kw-1", en: "你好", pinyin: "nǐ hǎo", gloss: L("здравствуй, привет", "salom"), example_en: "你好，王方！", example_pinyin: "nǐ hǎo, Wáng Fāng!", example_gloss: L("Привет, Ван Фан!", "Salom, Van Fan!"), strokes: ["你", "好"] },
  { word_id: "zh-kw-2", en: "谢谢", pinyin: "xièxie", gloss: L("спасибо", "rahmat"), example_en: "谢谢你！", example_pinyin: "xièxie nǐ!", example_gloss: L("Спасибо тебе!", "Senga rahmat!"), strokes: ["谢"] },
  { word_id: "zh-kw-3", en: "再见", pinyin: "zàijiàn", gloss: L("до свидания", "xayr"), example_en: "老师，再见！", example_pinyin: "lǎoshī, zàijiàn!", example_gloss: L("До свидания, учитель!", "Xayr, ustoz!"), strokes: ["再", "见"] },
];
const ZH_ITEMS = {
  tc: { item_id: "tc-ma", item_type: "tone_choice", instruction: L("Послушайте и выберите тон", "Tinglang va tonni tanlang"), prompt_en: "妈", options: ["mā", "má", "mǎ", "mà"], key: 0, right: "mā", hint: L("Помните: 1-й тон — ровный и высокий.", "Eslang: 1-ton — tekis va baland."), practice: { speech_text: "妈" }, zh: { prompt_pinyin: null, options_pinyin: null } },
  pc: { item_id: "pc-xiexie", item_type: "pinyin_choice", instruction: L("Как читается?", "Qanday oʻqiladi?"), prompt_en: "谢谢", options: ["xiéxie", "xièxie", "zàijiàn", "nǐ hǎo"], key: 1, right: "xièxie", hint: L("Начинается на «xi…».", "«xi…» bilan boshlanadi."), practice: {}, zh: { prompt_pinyin: null, options_pinyin: null } },
  hc: { item_id: "hc-zaijian", item_type: "hanzi_choice", instruction: L("Выберите иероглифы: «до свидания»", "Iyerogliflarni tanlang: «xayr»"), prompt_en: "", options: ["你好", "再见", "谢谢"], key: 1, right: "再见", hint: L("Пиньинь: zàijiàn", "Pinyin: zàijiàn"), practice: {}, zh: { prompt_pinyin: "zàijiàn", options_pinyin: null } },
  mc: { item_id: "mc-nihao", item_type: "meaning_choice", instruction: L("Выберите перевод", "Tarjimani tanlang"), prompt_en: "你好", options: ["спасибо", "привет", "до свидания"], key: 1, right: "привет", hint: L("Так здороваются.", "Shunday salomlashiladi."), practice: {}, zh: { prompt_pinyin: "nǐ hǎo", options_pinyin: null } },
  lc: { item_id: "lc-xiexie", item_type: "listen_choice", instruction: L("Послушайте и выберите слово", "Tinglang va soʻzni tanlang"), prompt_en: "", options: ["再见", "谢谢", "你好"], key: 1, right: "谢谢", hint: L("Перевод: «спасибо».", "Tarjimasi: «rahmat»."), practice: { speech_text: "谢谢" }, zh: { prompt_pinyin: null, options_pinyin: ["zàijiàn", "xièxie", "nǐ hǎo"] } },
  mp: { item_id: "mp-zh", item_type: "match_pairs", instruction: L("Соедините пары", "Juftlarni toping"), prompt_en: "", options: [], key: [[0, 1], [1, 2], [2, 0]], right: "你好 — привет; 谢谢 — спасибо; 再见 — до свидания", hint: L("你好 — привет.", "你好 — salom."), practice: { pairs: { left: ["你好", "谢谢", "再见"], right: ["до свидания", "привет", "спасибо"] } }, zh: { left_pinyin: ["nǐ hǎo", "xièxie", "zàijiàn"] } },
  as: { item_id: "as-zh", item_type: "assemble", instruction: L("Соберите фразу: «Как тебя зовут?»", "Iborani tuzing: «Isming nima?»"), prompt_en: "", options: ["什么", "你", "名字", "叫"], key: ["你", "叫", "什么", "名字"], right: "你叫什么名字？", hint: L("Первый слог: nǐ", "Birinchi boʻgʻin: nǐ"), practice: {}, zh: { prompt_pinyin: null, options_pinyin: ["shénme", "nǐ", "míngzi", "jiào"] } },
  gf: { item_id: "gf-zh", item_type: "gap_fill", instruction: L("Вставьте слово: «Я — студент.»", "Soʻzni qoʻying: «Men talabaman.»"), prompt_en: "我___学生。", options: ["是", "叫", "好"], key: "是", right: "是", hint: L("Первый слог: shì", "Birinchi boʻgʻin: shì"), practice: {}, zh: { prompt_pinyin: "wǒ ___ xuésheng.", options_pinyin: ["shì", "jiào", "hǎo"] } },
  // review M11-1: the right option is not the first one (the server shuffles them; the client never assumes a place)
  check: { item_id: "c-zh-1", item_type: "single_choice", instruction: L("Выберите перевод", "Tarjimani tanlang"), prompt_en: "谢谢", options: ["привет", "спасибо", "пока"], key: 1, right: "спасибо", zh: { prompt_pinyin: "xièxie", options_pinyin: null } },
} satisfies Record<string, ItemDef>;

function zhPlan(): Def[] {
  return [
    { kind: "word_intro", words: ZH_WORDS },
    { kind: "item", stage: "words", item: ZH_ITEMS.tc, graded: false },
    { kind: "item", stage: "words", item: ZH_ITEMS.pc, graded: false },
    { kind: "item", stage: "words", item: ZH_ITEMS.hc, graded: false },
    { kind: "item", stage: "words", item: ZH_ITEMS.mc, graded: false },
    { kind: "item", stage: "words", item: ZH_ITEMS.lc, graded: false },
    { kind: "item", stage: "words", item: ZH_ITEMS.mp, graded: false },
    { kind: "part_done", part: "words", index: 1, next: "phrases" },
    { kind: "tip", text: L("Вопрос «как зовут?»: 你叫什么名字？ — порядок слов как в ответе 我叫…", "«Isming nima?» savoli: 你叫什么名字？ — soʻzlar tartibi javobdagidek: 我叫…"), examples: [{ en: "我叫王方。", pinyin: "wǒ jiào Wáng Fāng.", gloss: L("Меня зовут Ван Фан.", "Mening ismim Van Fan.") }] },
    { kind: "item", stage: "phrases", item: ZH_ITEMS.as, graded: false },
    { kind: "item", stage: "phrases", item: ZH_ITEMS.gf, graded: false },
    { kind: "part_done", part: "phrases", index: 2, next: "dialogue" },
    { kind: "roleplay", graph: ZH_GRAPH },
    { kind: "roleplay_end" },
    { kind: "item", stage: "assessment", item: ZH_ITEMS.check, graded: true },
    { kind: "done" },
  ];
}
const ZH_COURSE: typeof COURSE_EN = [
  { band: "A0", modules: [{ module_id: "zh-m0-pinyin", title: L("Пиньинь и тоны", "Pinyin va tonlar"), lessons: [ZH_LESSON] }] },
  { band: "A1", modules: [{ module_id: "zh-m1-meet", title: L("Знакомство", "Tanishuv"), lessons: ["zh-l-a1-01-name"] }] },
];

/* ---------------------------------------------------------------- sprint 11: a short lesson of Uzbek */

/** Sprint 11: the short lesson of Uzbek (pair ru-uz, course uz-core, A0 «Alifbo va tovushlar»). The texts of the content
 *  are Russian only (К5: `uz` empty), the words — Latin in the canon of apostrophes (oʻ gʻ — U+02BB). */
export const UZ_LESSON = "uz-l-a0-01-salom";
const R = (ru: string): Localized => ({ ru, uz: "" });
const UZ_GRAPH: Graph = {
  scenario_id: "uz-sc-a0-01-salom",
  character: { id: "aziz", name: "Aziz", role: R("Новый знакомый"), voice: "uz-UZ-m" },
  start: "n1",
  nodes: {
    n1: {
      speaker: "aziz",
      line: "Assalomu alaykum! Ismingiz nima?",
      gloss: R("Здравствуйте! Как вас зовут?"),
      clarify: "Kechirasiz, yana bir marta ayting.",
      hint: R("Представьтесь: Mening ismim…"),
      to: [
        { id: "c-name", text: "Vaalaykum assalom! Mening ismim Malika.", next: "end_ok", words: ["ismim", "mening"] },
        { id: "c-bye", text: "Xayr!", next: "end_alt", words: ["xayr"] },
      ],
    },
  },
  ends: {
    end_ok: { outcome: "success", line: "Tanishganimdan xursandman!", gloss: R("Рад знакомству!"), summary: R("Вы поздоровались и назвали своё имя.") },
    end_alt: { outcome: "alt_success", line: "Xayr!", gloss: R("До свидания!"), summary: R("Вы попрощались.") },
    end_fail: { outcome: "fail", line: "Kechirasiz.", gloss: R("Извините."), summary: R("Попробуем ещё раз.") },
  },
};
const UZ_WORDS = [
  { word_id: "uz-kw-1", en: "salom", gloss: R("привет"), example_en: "Salom, Aziz!", example_gloss: R("Привет, Азиз!") },
  { word_id: "uz-kw-2", en: "rahmat", gloss: R("спасибо"), example_en: "Katta rahmat!", example_gloss: R("Большое спасибо!") },
  { word_id: "uz-kw-3", en: "yoʻq", gloss: R("нет"), example_en: "Yoʻq, rahmat.", example_gloss: R("Нет, спасибо.") },
];
export const UZ_ITEMS = {
  mc: { item_id: "mc-rahmat", item_type: "meaning_choice", instruction: R("Выберите перевод"), prompt_en: "rahmat", options: ["привет", "спасибо", "нет", "да"], key: 1, right: "спасибо", hint: R("Так благодарят."), practice: {}, uz: true },
  lc: { item_id: "lc-salom", item_type: "listen_choice", instruction: R("Послушайте и выберите слово"), prompt_en: "", options: ["rahmat", "salom", "yoʻq"], key: 1, right: "salom", hint: R("Перевод: «привет»."), practice: { speech_text: "salom" }, uz: true },
  ec: { item_id: "ec-yoq", item_type: "en_choice", instruction: R("Выберите слово: «нет»"), prompt_en: "", options: ["ha", "yoʻq", "salom"], key: 1, right: "yoʻq", hint: R("Звук oʻ — между «о» и «у»."), practice: {}, uz: true },
  mp: { item_id: "mp-uz", item_type: "match_pairs", instruction: R("Соедините пары"), prompt_en: "", options: [], key: [[0, 1], [1, 2], [2, 0]], right: "salom — привет; rahmat — спасибо; yoʻq — нет", hint: R("salom — привет."), practice: { pairs: { left: ["salom", "rahmat", "yoʻq"], right: ["нет", "привет", "спасибо"] } }, uz: true },
  as: { item_id: "as-uz", item_type: "assemble", instruction: R("Соберите фразу: «Меня зовут Азиз»"), prompt_en: "", options: ["ismim", "Aziz.", "Mening"], key: ["Mening", "ismim", "Aziz."], right: "Mening ismim Aziz.", hint: R("Первое слово: Mening"), practice: {}, uz: true },
  gf: { item_id: "gf-uz", item_type: "gap_fill", instruction: R("Выберите слово"), prompt_en: "Katta ___!", options: ["rahmat", "yoʻq", "salom"], key: "rahmat", right: "rahmat", hint: R("Так благодарят."), practice: {}, uz: true },
  // review M11-1: the right option is not the first one (the server shuffles them; the client never assumes a place)
  check: { item_id: "c-uz-1", item_type: "single_choice", instruction: R("Выберите перевод"), prompt_en: "salom", options: ["спасибо", "привет", "нет"], key: 1, right: "привет", uz: true },
  // the typed gap of the check (К4): the answer in the canon; ' ‘ ’ ` ʻ ʼ and any case are right (uzKey)
  typed: { item_id: "c-uz-2", item_type: "gap_fill", instruction: R("Впишите слово «нет»"), prompt_en: "— Choy? — ___, rahmat.", options: [], key: "yoʻq", right: "yoʻq", uz: true },
} satisfies Record<string, ItemDef>;

/** К7: «на слух» (listen_choice) only when the pair has the server voice at the start of the session. */
function uzPlan(voice: "server" | "device" | null): Def[] {
  return [
    { kind: "word_intro", words: UZ_WORDS },
    { kind: "item", stage: "words", item: UZ_ITEMS.mc, graded: false },
    ...(voice === "server" ? [{ kind: "item" as const, stage: "words" as const, item: UZ_ITEMS.lc, graded: false }] : []),
    { kind: "item", stage: "words", item: UZ_ITEMS.ec, graded: false },
    { kind: "item", stage: "words", item: UZ_ITEMS.mp, graded: false },
    { kind: "part_done", part: "words", index: 1, next: "phrases" },
    { kind: "tip", text: R("Вопрос «как вас зовут?» — Ismingiz nima? Ответ: Mening ismim… (букв. «моё имя…»)."), examples: [{ en: "Mening ismim Malika.", gloss: R("Меня зовут Малика.") }] },
    { kind: "item", stage: "phrases", item: UZ_ITEMS.as, graded: false },
    { kind: "item", stage: "phrases", item: UZ_ITEMS.gf, graded: false },
    { kind: "part_done", part: "phrases", index: 2, next: "dialogue" },
    { kind: "roleplay", graph: UZ_GRAPH },
    { kind: "roleplay_end" },
    { kind: "item", stage: "assessment", item: UZ_ITEMS.check, graded: true },
    { kind: "item", stage: "assessment", item: UZ_ITEMS.typed, graded: true },
    { kind: "done" },
  ];
}
const UZ_COURSE: typeof COURSE_EN = [
  { band: "A0", modules: [{ module_id: "uz-m0-alifbo", title: L("Alifbo va tovushlar", "Alifbo va tovushlar"), lessons: [UZ_LESSON] }] },
  { band: "A1", modules: [{ module_id: "uz-m1-tanishuv", title: L("Tanishuv", "Tanishuv"), lessons: ["uz-l-a1-01-tanishuv"] }] },
];

/** «Проверить уровень»: 5 closed items without hints (graded later). */
function levelPlan(band: Band): Def[] {
  const mk = (n: number, en: string, ru: string[], key: number): ItemDef => ({ item_id: `lc-${band}-${n}`, item_type: "single_choice", instruction: L("Выберите перевод", "Tarjimani tanlang"), prompt_en: en, options: ru, key, right: ru[key]! });
  return [
    { kind: "item", stage: "assessment", graded: true, item: mk(1, "a cat", ["кошка", "собака", "птица"], 0) },
    { kind: "item", stage: "assessment", graded: true, item: mk(2, "a book", ["стол", "книга", "окно"], 1) },
    { kind: "item", stage: "assessment", graded: true, item: mk(3, "to read", ["читать", "писать", "петь"], 0) },
    { kind: "item", stage: "assessment", graded: true, item: mk(4, "big", ["маленький", "большой", "новый"], 1) },
    { kind: "item", stage: "assessment", graded: true, item: mk(5, "Thank you!", ["Спасибо!", "Привет!", "Пока!"], 0) },
    { kind: "done" },
  ];
}

/** The course of the mock by levels → modules → lessons (sprint 9, «Все уроки»). A child sees A0 only. */
const COURSE_EN: Array<{ band: Band; modules: Array<{ module_id: string; title: Localized; lessons: string[] }> }> = [
  { band: "A0", modules: [{ module_id: "m0-start", title: L("Первые шаги", "Birinchi qadamlar"), lessons: ["l-a0-01-letters", MICRO_LESSON] }] },
  { band: "A1", modules: [{ module_id: "m-a1-02", title: L("В городе", "Shaharda"), lessons: ["l-a1-03-cafe", "l-a1-04-shop", "l-a1-05-way"] }] },
  { band: "A2", modules: [{ module_id: "m-a2-01", title: L("Путешествия", "Sayohatlar"), lessons: ["l-a2-01-travel"] }] },
];
const BANDS9: readonly Band[] = ["A0", "A1", "A2", "B1", "B2"];
const COURSE = COURSE_EN;
/** Sprint 10: the course of the active pair. */
const courseOf = (pair: string) => (pair === "ru-zh" ? ZH_COURSE : pair === "ru-uz" ? UZ_COURSE : COURSE_EN);

/* ---------------------------------------------------------------- engine */

/** assessment rules.py closed_error_code: the error type of a wrong closed item */
const closedErrorCode = (t: string): string => (t === "gap_fill" ? "gap_fill" : t === "order_words" ? "word_order" : t === "order_lines" ? "line_order" : "wrong_choice");

/** lessons flow.py: the reply when the AI is unavailable on a free text */
const LETS_CHOOSE = { en: "Let's choose an answer.", gloss: L("Давайте выберем ответ", "Keling, javobni tanlaymiz") };

interface Turn {
  turn_id: string;
  speaker: "learner" | "character";
  text_en: string;
  character_id: string | null;
}

interface Run {
  view: LessonSession;
  owner: string;
  kids: boolean;
  plan: Def[];
  pi: number;
  emitted: LessonStep[];
  results: Map<string, StepResult>;
  answers: Map<string, { item: ItemDef; value: unknown; hinted: boolean; correct: boolean; stage: SessionStage }>;
  rp: { graph: Graph; node: string; unclear: number; hints: number; turns: Turn[]; outcome: "success" | "alt_success" | "fail" | null; retried: boolean; texts: string[] } | null;
  hinted: Set<string>;
  simplerAt: number;
  openText: string | null;
  summary: LessonSummary | null;
  sourceSession?: string;
  /** sprint 11 · stream R: «Исправить ошибки» (a review of the wrong check items, no evaluation) */
  fix?: boolean;
  /** the AI went away during this session (aiDropsOnText) */
  aiOff?: boolean;
  /** sprint 9: the easy mode (two mistakes in a row, «Слишком сложно»), mistakes in a row, «Как вам урок?», too-hard */
  easy?: boolean;
  errs?: number;
  oks?: number;
  rating?: "hard" | "ok" | "easy" | null;
  tooHard?: boolean;
  level?: Band;
  /** GETs of the summary while the evaluation is not there (evaluationAfterReads) */
  summaryReads?: number;
}

const isOpenSt = (s: LessonSession["status"]) => s === "ready" || s === "in_progress" || s === "paused";

export type Res = { status: number; body?: unknown; code?: string; details?: Record<string, unknown> };
const ok = (body: unknown, status = 200): Res => ({ status, body });
const fail = (status: number, code: string, details: Record<string, unknown> = {}): Res => ({ status, code, details });

export class MockLessons {
  readonly sc: LessonsScenario;
  /** sprint 11: the voice of the pair ru-uz (К7: «на слух» only with server) — set by the mock BFF */
  uzVoice: "server" | "device" | null = null;
  runs = new Map<string, Run>();
  /** sprint 9: the working level of a learner; the counted levels; the last level check of a band */
  working = new Map<string, Band>();
  covered = new Map<string, Set<Band>>();
  checkedAt = new Map<string, number>();
  /** sprint 9: calls of «Слишком сложно» and «Как вам урок?» */
  tooHardCalls: Array<{ session_id: string; reason: unknown }> = [];
  ratingCalls: Array<{ session_id: string; rating: unknown }> = [];
  /** sprint 11 · stream R: the sessions «Исправить ошибки» was started from */
  fixCalls: string[] = [];
  evaluations = new Map<string, EvaluationView & { owner: string; session_id: string }>();
  appeals = new Map<string, Appeal & { owner: string }>();
  idem = new Map<string, unknown>();
  private seq = 1;
  /** AI_BUSY answers left (LessonsScenario.aiBusy) */
  busyLeft = 0;

  constructor(sc: LessonsScenario = {}, owners: { self: string; kid?: string } = { self: "self" }) {
    this.sc = sc;
    this.busyLeft = sc.aiBusy ?? 0;
    if (sc.active) {
      const r = this.newRun(owners.self, false, "lesson", { lesson_id: "l-a1-03-cafe" });
      r.view.status = sc.active;
      r.view.started_at = new Date(Date.now() - 3600_000).toISOString();
      if (sc.active === "paused") {
        r.view.paused_at = new Date(Date.now() - 1800_000).toISOString();
        r.view.expires_at = new Date(Date.now() + 2 * DAY).toISOString();
      }
      // already answered the first step of the retrieval
      this.emit(r);
      this.answer(r, r.emitted[0]!.step_id, { answer: 0 });
    }
    if (sc.decided) this.seedDecided(owners.self, sc.decided, sc.decidedDaysAgo);
    if (sc.evaluatedDaysAgo !== undefined) this.seedCompleted(owners.self, sc.evaluatedDaysAgo);
    if (sc.workingBand) this.working.set(owners.self, sc.workingBand);
    for (const b of sc.checkedToday ?? []) this.checkedAt.set(`${owners.self}:${b}`, Date.now() - 3600_000);
  }

  private id(prefix = "5e550000"): string {
    return `${prefix}-aaaa-4bbb-8ccc-${String(this.seq++).padStart(12, "0")}`;
  }

  /* ---------- cards ---------- */
  card(id: string, kids: boolean, owner: string): LessonCardDetail | null {
    const meta = id === "l-a1-03-cafe" && !kids
      ? { title: L("В кафе: заказ напитков", "Kafeda: ichimlik buyurtma qilish"), goal: L("Заказать напиток и попросить счёт", "Ichimlik buyurtma qilish va hisobni soʻrash"), level: "A1" as const, skill: L("Вежливая просьба в кафе", "Kafeda xushmuomala iltimos"), skill_id: "en.func.order", scenario_id: "sc-cafe-order" }
      : id === "l-k-01-animals" && kids
        ? { title: L("Животные в зоопарке", "Hayvonot bogʻidagi hayvonlar"), goal: L("Назвать животное и его цвет", "Hayvon va uning rangini aytish"), level: "A0" as const, skill: L("Животные и цвета", "Hayvonlar va ranglar"), skill_id: "en.vocab.animals", scenario_id: "sc-kids-zoo" }
        : id === MICRO_LESSON
          ? { title: L("Числа 0–20", "Sonlar 0–20"), goal: L("Называть числа и считать предметы", "Sonlarni aytish va narsalarni sanash"), level: "A0" as const, skill: L("Числа", "Sonlar"), skill_id: "en.vocab.numbers", scenario_id: NUMBERS_GRAPH.scenario_id }
          : id === "l-a0-01-letters"
            ? { title: L("Буквы и звуки", "Harflar va tovushlar"), goal: L("Назвать имя по буквам", "Ismni harflab aytish"), level: "A0" as const, skill: L("Алфавит", "Alifbo"), skill_id: "en.vocab.letters", scenario_id: null }
            : id === "l-a2-01-travel" && !kids
              ? { title: L("В аэропорту", "Aeroportda"), goal: L("Пройти регистрацию", "Roʻyxatdan oʻtish"), level: "A2" as const, skill: L("Путешествия", "Sayohatlar"), skill_id: "en.func.travel", scenario_id: null }
              : ["l-a1-04-shop", "l-a1-05-way", "l-opt-small-talk", "l-opt-airport"].includes(id) && !kids
                ? { title: L(`Урок ${id}`, `Dars ${id}`), goal: L("Цель урока", "Dars maqsadi"), level: "A1" as const, skill: L("Навык", "Koʻnikma"), skill_id: "en.x", scenario_id: null }
                : id === ZH_LESSON && !kids
                  ? { title: L("Тоны и первые слова", "Tonlar va birinchi soʻzlar"), goal: L("Поздороваться и представиться по-китайски", "Xitoycha salomlashish va tanishtirish"), level: "A0" as const, skill: L("Тоны", "Tonlar"), skill_id: "zh.a0.pron.tones", scenario_id: ZH_GRAPH.scenario_id }
                  : id === "zh-l-a1-01-name" && !kids
                    ? { title: L("Как тебя зовут?", "Isming nima?"), goal: L("Спросить имя", "Ismni soʻrash"), level: "A1" as const, skill: L("Знакомство", "Tanishuv"), skill_id: "zh.a1.func.name", scenario_id: null }
                    // sprint 11: the content of ru-uz is Russian only (К5)
                    : id === UZ_LESSON && !kids
                      ? { title: R("Salom! Первые слова"), goal: R("Поздороваться и назвать своё имя по-узбекски"), level: "A0" as const, skill: R("Приветствия"), skill_id: "uz.a0.func.greet", scenario_id: UZ_GRAPH.scenario_id }
                      : id === "uz-l-a1-01-tanishuv" && !kids
                        ? { title: R("Знакомство"), goal: R("Рассказать о себе"), level: "A1" as const, skill: R("Знакомство"), skill_id: "uz.a1.func.meet", scenario_id: null }
                        : null;
    if (!meta) return null;
    const active = [...this.runs.values()].find((r) => r.owner === owner && isOpenSt(r.view.status) && r.view.lesson_id === id);
    return {
      lesson_id: id,
      module_id: "m-a1-02",
      title: meta.title,
      goal: meta.goal,
      level: meta.level,
      kind: "core",
      duration_min: 20,
      primary_skill_id: meta.skill_id,
      scenario_id: meta.scenario_id,
      stages: STAGES5,
      version: 3,
      primary_skill: { skill_id: meta.skill_id, title: meta.skill },
      stages_detail: STAGES5.map((s) => ({
        ...s,
        instructions:
          s.type === "retrieval"
            ? L("2 фразы из прошлых уроков", "Oʻtgan darslardan 2 ibora")
            : s.type === "explanation"
              ? L("I’d like и Could I…?", "I’d like va Could I…?")
              : s.type === "roleplay"
                ? L("Вы — гость в кафе, Том — официант", "Siz kafedagi mehmonsiz, Tom — ofitsiant")
                : s.type === "assessment"
                  ? L("Новая похожая ситуация — без подсказок", "Oʻxshash yangi vaziyat — yordamsiz")
                  : L("Ошибки, слова и следующее повторение", "Xatolar, soʻzlar va keyingi takrorlash"),
      })),
      key_words_count: 6,
      // as lessons: choices for a child and when the AI is off (emergency stop, budget)
      roleplay_mode: meta.scenario_id ? (kids || this.sc.aiDegraded ? "choices" : "full") : null,
      available: true,
      unavailable_reason: null,
      active_session_id: active?.view.session_id ?? null,
      // sprint 9: every new session of a lesson is a short lesson
      format: "micro",
      parts: PARTS3,
    };
  }

  /* ---------- sessions ---------- */
  private newRun(owner: string, kids: boolean, kind: LearnerSessionKind, ref: { lesson_id?: string; scenario_id?: string; asset_id?: string; title?: Localized; band?: Band }, plan?: Def[]): Run {
    const paywalled = !kids && (kind === "lesson" || kind === "scenario");
    const locked = paywalled ? (this.sc.aiLocked ?? null) : null;
    const full = !kids && !this.sc.aiDegraded && !locked;
    const zh = kind === "lesson" && ref.lesson_id === ZH_LESSON;
    const uz = kind === "lesson" && ref.lesson_id === UZ_LESSON;
    const micro = kind === "lesson" && (ref.lesson_id === MICRO_LESSON || zh || uz);
    const p = plan ?? (zh ? zhPlan() : uz ? uzPlan(this.uzVoice) : micro ? microPlan() : kind === "lesson" ? lessonPlan(kids, full) : kind === "scenario" ? [{ kind: "roleplay" as const, graph: kids ? ZOO : CAFE }, { kind: "roleplay_end" as const }, { kind: "done" as const }] : MEDIA_PLAN);
    const stageTypes: SessionStage[] =
      micro
        ? ["words", "phrases", "roleplay", "assessment", "summary"]
        : kind === "lesson"
        ? STAGES5.map((s) => s.type)
        : kind === "scenario"
          ? ["roleplay", "summary"]
          : kind === "media"
            ? ["listen", "exercises", "summary"]
            : kind === "reading"
              ? ["reading", "questions", "summary"]
              : ["assessment", "summary"];
    const title = ref.title ?? (
      kind === "lesson" && ref.lesson_id && ref.lesson_id !== "l-a1-03-cafe" && ref.lesson_id !== "l-k-01-animals" && this.card(ref.lesson_id, kids, owner)
        ? this.card(ref.lesson_id, kids, owner)!.title
        : kind === "lesson"
        ? kids
          ? L("Животные в зоопарке", "Hayvonot bogʻidagi hayvonlar")
          : L("В кафе: заказ напитков", "Kafeda: ichimlik buyurtma qilish")
        : kind === "scenario"
          ? kids
            ? L("В зоопарке", "Hayvonot bogʻida")
            : L("Заказ в кафе", "Kafeda buyurtma")
          : kind === "media"
            ? L("Кофе с собой", "Olib ketish uchun qahva")
            : L("Повторение: В кафе", "Takrorlash: Kafeda"));
    const view: LessonSession = {
      session_id: this.id(),
      kind,
      title,
      lesson_id: ref.lesson_id ?? null,
      scenario_id: ref.scenario_id ?? null,
      asset_id: ref.asset_id ?? null,
      status: "ready",
      stage: stageTypes[0]!,
      stages: stageTypes.map((t, i) => ({ type: t, status: i === 0 ? "current" : "pending" })),
      ai_mode: full ? "full" : "choices",
      ai_degraded: !!this.sc.aiDegraded,
      started_at: null,
      paused_at: null,
      finished_at: null,
      expires_at: null,
      minutes: 0,
      // спринт 8: пэйвол — урок «вариантами» по тарифу или остаток ИИ-минут после удержания
      ai_locked: locked ? { reason: locked } : null,
      ai_minutes_left: paywalled && !locked && full && this.sc.aiMinutesLeft != null ? this.sc.aiMinutesLeft : null,
      // sprint 9: the format (micro — the short lesson; the old cafe lesson was started before the release), the part
      format: micro ? "micro" : "classic",
      part: micro ? { code: "words", index: 1, total: 3 } : null,
      easy_mode: false,
      level_band: kind === "level_check" ? (ref.band ?? "A1") : null,
      // sprint 10: an occupation of Chinese; sprint 11 — of Uzbek
      ...(zh ? { lang: "zh" as const } : uz ? { lang: "uz" as const } : {}),
    };
    const level = ref.lesson_id ? (this.card(ref.lesson_id, kids, owner)?.level ?? "A1") : "A1";
    const r: Run = { view, owner, kids, plan: p, pi: 0, emitted: [], results: new Map(), answers: new Map(), rp: null, hinted: new Set(), simplerAt: 0, openText: null, summary: null, level };
    this.runs.set(view.session_id, r);
    return r;
  }

  private stageOf(d: Def): SessionStage {
    if (d.kind === "reading") return "reading";
    if (d.kind === "word_intro") return "words";
    if (d.kind === "tip") return "phrases";
    if (d.kind === "part_done") return d.part === "words" ? "words" : "phrases";
    if (d.kind === "roleplay" || d.kind === "roleplay_end") return "roleplay";
    if (d.kind === "open_answer") return "assessment";
    if (d.kind === "done") return "summary";
    return d.stage;
  }

  /** The step for plan position pi (emitted once; the roleplay emits a step per node and per clarification). */
  private emit(r: Run): LessonStep {
    const d = r.plan[Math.min(r.pi, r.plan.length - 1)]!;
    const stage = this.stageOf(d);
    const same = r.plan.filter((x) => this.stageOf(x) === stage && x.kind !== "roleplay_end");
    const position = Math.max(1, same.indexOf(d) + 1);
    const base = { step_id: `s${r.emitted.length + 1}`, stage, position: d.kind === "roleplay" || d.kind === "roleplay_end" ? 1 : position, stage_total: d.kind === "roleplay" || d.kind === "roleplay_end" ? 1 : Math.max(1, same.length) };
    let step: LessonStep;
    switch (d.kind) {
      case "notice":
        step = { ...base, type: "notice", text: d.text };
        break;
      case "explanation":
        step = { ...base, type: "explanation", instructions: d.instructions, examples: d.examples, key_words: d.key_words, can_simplify: true };
        break;
      case "item":
        step = {
          ...base,
          type: "item",
          item: this.itemView(r, d.item, d.graded, !!r.fix),
          hint_available: !d.graded && !!d.item.hint,
          hints_used: r.hinted.has(d.item.item_id) ? 1 : 0,
          graded_later: d.graded,
        };
        break;
      case "word_intro":
        step = { ...base, type: "word_intro", group: 1, groups: 1, words: d.words.map((w) => ({ ...w, speech_text: w.en })), ...(r.view.lang ? { lang: r.view.lang } : {}) };
        break;
      case "tip":
        step = { ...base, type: "tip", text: d.text, examples: d.examples, can_simplify: true, ...(r.view.lang ? { lang: r.view.lang } : {}) };
        break;
      case "part_done": {
        const items = [...r.answers.values()].filter((a) => a.stage === (d.part === "words" ? "words" : "phrases"));
        step = { ...base, type: "part_done", part: d.part, part_index: d.index, parts_total: 3, next_part: d.next, correct: items.filter((a) => a.correct).length, total: items.length };
        break;
      }
      case "roleplay": {
        r.rp ??= { graph: d.graph, node: d.graph.start, unclear: 0, hints: 0, turns: [], outcome: null, retried: false, texts: [] };
        const g = r.rp.graph;
        const n = g.nodes[r.rp.node]!;
        const last = r.rp.turns[r.rp.turns.length - 1];
        if (!last || last.speaker === "learner" || (last.text_en !== n.line && last.text_en !== n.clarify)) {
          r.rp.turns.push({ turn_id: `T${r.rp.turns.length + 1}`, speaker: "character", text_en: n.line, character_id: g.character.id });
        }
        const free = !r.kids && !this.sc.aiDegraded && !r.aiOff && r.view.ai_mode === "full";
        step = {
          ...base,
          type: "roleplay",
          node_id: r.rp.node,
          character: g.character,
          line_en: n.line,
          gloss: n.gloss,
          choices: n.to.map((c) => ({ choice_id: c.id, text_en: c.text, ...(c.py ? { text_pinyin: c.py } : {}) })),
          free_text_allowed: free && r.rp.unclear < 2 && !r.tooHard,
          hint_available: true,
          hints_used: r.rp.hints,
          history: r.rp.turns.slice(-6),
          unclear_attempts: r.rp.unclear,
          // sprint 9 (К5): a short lesson of A0–A1, a child, «Слишком сложно» — the replies first
          choices_first: r.view.format === "micro" || r.kids || !!r.tooHard,
          // sprint 10: Chinese — the language and the pinyin of the line; sprint 11: Uzbek — the language only
          ...(r.view.lang === "zh" ? { lang: r.view.lang, line_pinyin: n.py ?? null } : r.view.lang ? { lang: r.view.lang } : {}),
        };
        break;
      }
      case "roleplay_end": {
        const g = r.rp!.graph;
        const end = Object.values(g.ends).find((e) => e.outcome === r.rp!.outcome)!;
        step = { ...base, type: "roleplay_end", outcome: r.rp!.outcome!, summary: end.summary, can_retry: r.rp!.outcome === "fail" && !r.rp!.retried };
        break;
      }
      case "listen":
        step = {
          ...base,
          type: "listen",
          asset_id: "m-own-coffee",
          title: L("Кофе с собой", "Olib ketish uchun qahva"),
          has_audio: !!this.sc.listenFile,
          transcript: [
            { speaker: "Barista", text_en: "Hi! What would you like?", gloss: L("Привет! Что будете?", "Salom! Nima olasiz?") },
            { speaker: "Aziz", text_en: "A latte to go, please.", gloss: L("Латте с собой, пожалуйста.", "Olib ketish uchun latte, iltimos.") },
          ],
          voices: { Barista: "en-GB", Aziz: "en-US" },
          can_listen: true,
        };
        break;
      case "open_answer":
        step = { ...base, type: "open_answer", prompt: d.prompt, max_length: 300 };
        break;
      case "reading":
        step = { ...base, type: "reading", reading: d.reading };
        break;
      case "done":
        step = { ...base, type: "done" };
        break;
    }
    r.emitted.push(step);
    r.view.stage = stage;
    if (r.view.format === "micro") {
      const part: LessonPart = stage === "phrases" ? "phrases" : stage === "words" ? "words" : "dialogue";
      r.view.part = { code: part, index: part === "words" ? 1 : part === "phrases" ? 2 : 3, total: 3 };
    }
    const at = r.view.stages.findIndex((s) => s.type === stage);
    r.view.stages = r.view.stages.map((s, i) => ({ type: s.type, status: s.status === "skipped" ? "skipped" : i < at ? "done" : i === at ? "current" : "pending" }));
    return step;
  }

  current(r: Run): LessonStep {
    const last = r.emitted[r.emitted.length - 1];
    if (last && !r.results.has(last.step_id)) return last;
    return this.emit(r);
  }

  /** The item as the learner sees it: no key; sprint 9 — the practice fields, the easy mode (3 options, the hint). */
  private itemView(r: Run, it: ItemDef, graded: boolean, fix = false): StepItem {
    // sprint 11 · stream R: «Исправить ошибки» — the check item with the correctness at once (practice)
    const practice = (!!it.practice || fix) && !graded;
    const easy = practice && !!r.easy && it.item_type !== "match_pairs";
    let options = [...it.options];
    if (easy && typeof it.key === "number" && options.length > 3) {
      const right = options[it.key]!;
      options = [right, ...options.filter((o) => o !== right).slice(0, 2)].sort();
    }
    return {
      item_id: it.item_id,
      item_type: it.item_type,
      instruction: it.instruction,
      prompt_en: it.prompt_en,
      options,
      ...ITEM9,
      speech_text: practice && (it.item_type === "listen_choice" || it.item_type === "tone_choice") ? (it.practice?.speech_text ?? null) : null,
      pairs: practice && it.practice?.pairs ? { left: [...it.practice.pairs.left], right: [...it.practice.pairs.right], ...(it.zh?.left_pinyin ? { left_pinyin: [...it.zh.left_pinyin] } : {}) } : null,
      easy,
      auto_hint: easy ? (it.hint ?? null) : null,
      practice,
      // sprint 11: an item of Uzbek
      ...(it.uz ? { lang: "uz" as const } : {}),
      // sprint 10: an item of Chinese
      ...(it.zh
        ? {
            lang: "zh" as const,
            prompt_pinyin: it.zh.prompt_pinyin ?? null,
            options_pinyin: it.zh.options_pinyin ? options.map((o) => it.zh!.options_pinyin![it.options.indexOf(o)] ?? "") : null,
          }
        : {}),
    };
  }

  private check(item: ItemDef, value: unknown, shown?: StepItem): boolean {
    if (item.item_type === "match_pairs") {
      const pairs = Array.isArray(value) ? (value as Array<[number, number]>).map(([a, b]) => `${a}:${b}`).sort().join(",") : "";
      return pairs === (item.key as Array<[number, number]>).map(([a, b]) => `${a}:${b}`).sort().join(",");
    }
    // the easy mode shows 3 options of 4: the index is checked against what was shown
    if (shown && typeof item.key === "number" && typeof value === "number") return shown.options[value] === item.options[item.key];
    if (Array.isArray(item.key)) return Array.isArray(value) && value.join(" ") === item.key.join(" ");
    // sprint 11 (К2, AT-134): Uzbek — by uzKey (any apostrophe, any case); a left-out apostrophe — wrong (o ≠ oʻ)
    if (typeof item.key === "string" && item.uz) return typeof value === "string" && uzKey(value) === uzKey(item.key);
    if (typeof item.key === "string") return typeof value === "string" && value.trim().toLowerCase().replace(/[.!?]+$/, "") === item.key.toLowerCase();
    return value === item.key || (typeof value === "string" && value === item.options[item.key]);
  }

  answer(r: Run, stepId: string, b: Record<string, unknown>): Res {
    const done = r.results.get(stepId);
    if (done) return ok(done);
    const step = this.current(r);
    if (step.step_id !== stepId) return fail(409, "STEP_NOT_CURRENT", { current_step_id: step.step_id });
    const d = r.plan[r.pi]!;
    let feedback: StepResult["feedback"] = null;
    let reply: StepResult["reply"] = null;
    if (d.kind === "item") {
      const value = b.dont_know ? null : d.item.item_type === "match_pairs" ? b.pairs : b.answer;
      const shown = step.type === "item" ? step.item : undefined;
      if (d.item.item_type === "match_pairs" && !b.dont_know && (!Array.isArray(b.pairs) || b.pairs.length !== (d.item.practice?.pairs?.left.length ?? 0))) return fail(422, "ANSWER_INVALID", { field: "pairs" });
      const correct = value !== null && value !== undefined && this.check(d.item, value, shown);
      const shownValue = typeof value === "number" && shown ? shown.options[value] ?? value : value;
      r.answers.set(d.item.item_id, { item: d.item, value: shownValue, hinted: r.hinted.has(d.item.item_id), correct, stage: d.stage });
      if (!d.graded) feedback = { correct, correct_answer: correct ? null : d.item.item_type === "match_pairs" ? this.wrongPairs(d.item, value) : d.item.right };
      // sprint 9 (К4): two mistakes in a row → the easy mode; three right in a row turn it off (not after «Слишком сложно»)
      if (d.item.practice && !d.graded) {
        r.errs = correct ? 0 : (r.errs ?? 0) + 1;
        r.oks = correct ? (r.oks ?? 0) + 1 : 0;
        if ((r.errs ?? 0) >= 2) r.easy = true;
        if ((r.oks ?? 0) >= 3 && !r.tooHard) r.easy = false;
        r.view.easy_mode = !!r.easy;
      }
      r.pi += 1;
    } else if (d.kind === "roleplay") {
      const rp = r.rp!;
      const n = rp.graph.nodes[rp.node]!;
      let to = typeof b.choice_id === "string" ? n.to.find((c) => c.id === b.choice_id) : undefined;
      if (typeof b.choice_id === "string" && !to) return fail(422, "ANSWER_INVALID", { field: "choice_id" });
      let said = to?.text ?? "";
      if (typeof b.text === "string") {
        if (r.kids) return fail(403, "KIDS_NOT_ALLOWED");
        if (!(step.type === "roleplay" && step.free_text_allowed)) return fail(409, "FREE_TEXT_NOT_ALLOWED");
        said = b.text.trim();
        // sprint 11 (К8): the free answer of Uzbek — Latin only (lessons: 422 ANSWER_INVALID {field, reason: script})
        if (r.view.lang === "uz" && scriptIssue(said) && scriptIssue(said) !== "foreign_letter") return fail(422, "ANSWER_INVALID", { field: "text", reason: "script" });
        rp.texts.push(said);
        const low = r.view.lang === "uz" ? uzKey(said) : said.toLowerCase();
        to = n.to.find((c) => c.words.some((w) => low.includes(w)));
      }
      rp.turns.push({ turn_id: `T${rp.turns.length + 1}`, speaker: "learner", text_en: said, character_id: null });
      if (typeof b.text === "string" && this.sc.aiDropsOnText && !r.aiOff) {
        // the AI is unavailable: the learner does not see an error — the same node by choices, the session degraded
        r.aiOff = true;
        r.view.ai_degraded = true;
        rp.turns.push({ turn_id: `T${rp.turns.length + 1}`, speaker: "character", text_en: LETS_CHOOSE.en, character_id: rp.graph.character.id });
        reply = { character_id: rp.graph.character.id, text_en: LETS_CHOOSE.en, gloss: LETS_CHOOSE.gloss, clarification: true };
      } else if (!to) {
        rp.unclear += 1;
        rp.turns.push({ turn_id: `T${rp.turns.length + 1}`, speaker: "character", text_en: n.clarify, character_id: rp.graph.character.id });
        reply = { character_id: rp.graph.character.id, text_en: n.clarify, gloss: null, clarification: true };
      } else if (rp.graph.ends[to.next]) {
        const end = rp.graph.ends[to.next]!;
        rp.outcome = end.outcome;
        rp.turns.push({ turn_id: `T${rp.turns.length + 1}`, speaker: "character", text_en: end.line, character_id: rp.graph.character.id });
        reply = { character_id: rp.graph.character.id, text_en: end.line, gloss: end.gloss, clarification: false };
        r.pi += 1;
      } else {
        rp.node = to.next;
        rp.unclear = 0;
        const nn = rp.graph.nodes[to.next]!;
        reply = { character_id: rp.graph.character.id, text_en: nn.line, gloss: nn.gloss, clarification: false };
      }
    } else if (d.kind === "open_answer") {
      if (typeof b.text !== "string" || !b.text.trim()) {
        if (!b.dont_know) return fail(422, "ANSWER_INVALID", { field: "text" });
      } else {
        if (r.kids) return fail(403, "KIDS_NOT_ALLOWED");
        r.openText = b.text.trim();
      }
      r.pi += 1;
    } else if (d.kind === "done") {
      return fail(409, "SESSION_STATE", { status: r.view.status });
    } else {
      r.pi += 1;
    }
    r.view.minutes = Math.min(40, r.view.minutes + 1);
    // the step is answered first: the next one is a new step (a clarification stays on the node with a new step)
    const result: StepResult = { accepted: true, feedback, reply, next: step };
    r.results.set(stepId, result);
    result.next = this.current(r);
    return ok(result);
  }

  /** «en — перевод; …» of the wrong pairs (as lessons micro.py). */
  private wrongPairs(item: ItemDef, value: unknown): string {
    const left = item.practice?.pairs?.left ?? [];
    const right = item.practice?.pairs?.right ?? [];
    const key = new Map((item.key as Array<[number, number]>).map(([a, b]) => [a, b]));
    const given = new Map(Array.isArray(value) ? (value as Array<[number, number]>).map(([a, b]) => [a, b]) : []);
    return left
      .map((en, i) => (given.get(i) === key.get(i) ? null : `${en} — ${right[key.get(i)!]}`))
      .filter((x): x is string => !!x)
      .join("; ");
  }

  /* ---------- summary ---------- */
  private finish(r: Run, evaluatedArg = !this.sc.evaluationLater): LessonSummary {
    // sprint 11 · stream R: «Исправить ошибки» is never evaluated (lessons: kind review with mode fix, no assessment)
    const evaluated = evaluatedArg && !r.fix;
    const graded = [...r.answers.values()].filter((a) => a.stage === "assessment" || a.stage === "exercises" || a.stage === "questions");
    const rp = r.rp;
    const reading = r.view.kind === "reading";
    const practice = r.view.kind === "review" || reading;
    const right = graded.filter((a) => a.correct).length;
    const ratio = graded.length ? right / graded.length : 1;
    const task = rp?.outcome === "success" ? 3 : rp?.outcome === "alt_success" ? 2 : rp?.outcome === "fail" ? 1 : null;
    const usedText = !!rp?.texts.length || !!r.openText;
    const hints = (rp?.hints ?? 0) + [...r.answers.values()].filter((a) => a.hinted).length;
    const errors: EvaluationView["key_errors"] = [];
    for (const t of rp?.texts ?? []) {
      if (/\bi want\b/i.test(t)) errors.push({ turn_id: "T2", evidence: t.slice(0, 120), correction: t.replace(/\bI want\b/i, "I’d like"), error_code: "vocabulary", severity: "high" });
    }
    if (r.openText && /\bwant\b/i.test(r.openText)) errors.push({ turn_id: "open", evidence: r.openText.slice(0, 120), correction: r.openText.replace(/\bI want\b/i, "I’d like"), error_code: "vocabulary", severity: "medium" });
    for (const a of graded.filter((x) => !x.correct)) {
      errors.push({ turn_id: a.item.item_id, evidence: a.value === null || a.value === undefined ? "—" : Array.isArray(a.value) ? a.value.join(" ") : typeof a.value === "number" ? a.item.options[a.value] ?? String(a.value) : String(a.value), correction: a.item.right, error_code: closedErrorCode(a.item.item_type), severity: "medium" });
    }
    const scores: EvaluationView["scores"] = [];
    if (reading) {
      // assessment kind reading: only the comprehension criterion, practice only, no skill outcomes
      scores.push({ code: "comprehension", title: L("Понимание", "Tushunish"), score: graded.length ? (Math.round(ratio * 3) as 0 | 1 | 2 | 3) : null });
    } else if (r.view.kind !== "media") scores.push({ code: "task", title: L("Задача разговора", "Suhbat vazifasi"), score: task === null ? null : (task as 1 | 2 | 3) });
    if (!reading) {
      scores.push({ code: "vocabulary", title: L("Словарь", "Lugʻat"), score: usedText ? 2 : null });
      scores.push({ code: "grammar", title: L("Грамматика", "Grammatika"), score: usedText ? (errors.length ? 1 : 3) : null });
      if (r.view.kind !== "media") scores.push({ code: "independence", title: L("Самостоятельность", "Mustaqillik"), score: hints === 0 ? 3 : hints === 1 ? 2 : hints === 2 ? 1 : 0 });
      scores.push({ code: "comprehension", title: L("Понимание", "Tushunish"), score: graded.length ? (Math.round(ratio * 3) as 0 | 1 | 2 | 3) : null });
      scores.push({ code: "pronunciation", title: L("Произношение", "Talaffuz"), score: null });
    }
    const passed = practice ? null : (task === null || task >= 2) && ratio >= 2 / 3;
    const evaluation: EvaluationView | null = !evaluated
      ? null
      : {
          evaluation_id: this.id("e7a10000"),
          status: "ok",
          passed,
          task_completed: task === null ? null : task >= 2,
          scores,
          key_errors: errors.slice(0, 3),
          items: graded.map((a) => ({
            item_id: a.item.item_id,
            prompt_en: a.item.prompt_en,
            your_answer: a.value === null || a.value === undefined ? null : Array.isArray(a.value) ? a.value.join(" ") : typeof a.value === "number" ? a.item.options[a.value] ?? String(a.value) : String(a.value),
            correct: a.correct,
            hinted: a.hinted,
            correct_answer: a.correct ? null : a.item.right,
          })),
          practice_only: practice,
          rubric_version: reading ? "r-reading@1" : r.view.kind === "media" ? "r-media-a1@1" : "r-a1@2",
          evaluator: usedText ? { model_id: "fake", prompt_version: "independent_evaluator@1" } : null,
          superseded_by: null,
          appeal: null,
          created_at: new Date().toISOString(),
        };
    if (evaluation) this.evaluations.set(evaluation.evaluation_id, { ...evaluation, owner: r.owner, session_id: r.view.session_id });
    const skillTo = passed ? "demonstrated" : "learning";
    return {
      session_id: r.view.session_id,
      kind: r.view.kind as SessionKind,
      title: r.view.title,
      status: "completed",
      outcome: rp?.outcome ?? null,
      minutes: Math.max(1, r.view.minutes),
      evaluation,
      skills: practice || !evaluation ? [] : r.kids ? [{ skill_id: "en.vocab.animals", title: L("Животные и цвета", "Hayvonlar va ranglar"), from: "not_started", to: skillTo }] : [{ skill_id: "en.func.order", title: L("Вежливая просьба в кафе", "Kafeda xushmuomala iltimos"), from: "learning", to: skillTo }],
      key_words: reading ? [] : r.kids ? [{ en: "lion", gloss: L("лев", "sher") }, { en: "yellow", gloss: L("жёлтый", "sariq") }] : [{ en: "I’d like", gloss: L("я бы хотел", "men … xohlardim") }, { en: "the bill", gloss: L("счёт", "hisob") }, { en: "to go", gloss: L("с собой", "olib ketish uchun") }],
      next_lesson: r.view.kind === "lesson" && !r.kids ? { lesson_id: "l-a1-04-shop", module_id: "m-a1-02", title: L("В магазине: цены и размеры", "Doʻkonda: narx va oʻlchamlar"), goal: L("Спросить цену и размер", "Narx va oʻlchamni soʻrash"), level: "A1", kind: "core", duration_min: 20, primary_skill_id: "en.func.shop", scenario_id: null, stages: STAGES5 } : null,
      can_review: !practice && graded.some((a) => !a.correct),
      check: this.checkOf(r, graded),
    };
  }

  /** Sprint 11 · stream R: «Проверка урока» as lessons lesson_check — the check items of a lesson (or of «Исправить
   *  ошибки») with ✓ / ✗ at once, your answer → the right one, the type, the rule of the lesson. */
  private checkOf(r: Run, graded: Array<{ item: ItemDef; value: unknown; hinted: boolean; correct: boolean; stage: SessionStage }>): LessonCheck | null {
    if (r.view.kind !== "lesson" && !r.fix) return null;
    const items: LessonCheckItem[] = graded
      .filter((a) => a.stage === "assessment")
      .map((a) => {
        const your = a.value === null || a.value === undefined ? null : Array.isArray(a.value) ? a.value.join(" ") : typeof a.value === "number" ? a.item.options[a.value] ?? String(a.value) : String(a.value);
        return {
          item_id: a.item.item_id,
          prompt_en: a.item.prompt_en,
          instruction: a.item.instruction,
          your_answer: your !== null && a.item.uz ? canon(your) : your,
          correct: a.correct,
          hinted: a.hinted,
          correct_answer: a.correct ? null : a.item.right,
          error_type: a.correct ? null : (a.item.etype ?? closedErrorCode(a.item.item_type)),
        };
      });
    if (!items.length) return null;
    const correct = items.filter((i) => i.correct).length;
    return { mode: r.fix ? "fix" : "lesson", total: items.length, correct, rule: this.ruleOf(r), items, can_fix: correct < items.length, ...(r.view.lang ? { lang: r.view.lang } : {}) };
  }

  /** «Правило урока»: the explanation of the lesson (a short lesson — its tip); «Исправить ошибки» — of its lesson. */
  private ruleOf(r: Run): Localized | null {
    for (let x: Run | undefined = r, i = 0; x && i < 5; x = x.sourceSession ? this.runs.get(x.sourceSession) : undefined, i++) {
      const ex = x.plan.find((d): d is Extract<Def, { kind: "explanation" }> => d.kind === "explanation");
      if (ex) return ex.instructions;
      const tip = x.plan.find((d): d is Extract<Def, { kind: "tip" }> => d.kind === "tip");
      if (tip) return tip.text;
    }
    return null;
  }

  /* ---------- sprint 5: reading sessions (POST /v1/practice/readings/{id}/sessions, routed by MockMemory) ---------- */
  startReading(owner: string, kids: boolean, reading: ReadingView, questions: ReadingQuestionDef[], idemKey: string | undefined): Res {
    if (!idemKey) return fail(422, "IDEMPOTENCY_KEY_REQUIRED");
    const ik = `${owner}:${idemKey}`;
    if (this.idem.has(ik)) return ok(this.runs.get(this.idem.get(ik) as string)!.view, 201);
    const open = [...this.runs.values()].find((r) => r.owner === owner && isOpenSt(r.view.status) && r.view.kind !== "duel");
    if (open) return fail(409, "SESSION_ACTIVE", { session_id: open.view.session_id, kind: open.view.kind, title: open.view.title });
    const plan: Def[] = [
      { kind: "reading", reading },
      ...questions.map((q): Def => ({ kind: "item", stage: "questions", graded: true, item: { item_id: q.item_id, item_type: q.item_type, instruction: q.instruction, prompt_en: q.prompt_en, options: [...q.options], key: q.key, right: q.right } })),
      { kind: "done" },
    ];
    const r = this.newRun(owner, kids, "reading", { title: reading.title }, plan);
    this.readingOf.set(r.view.session_id, reading.reading_id);
    this.idem.set(ik, r.view.session_id);
    return ok(r.view, 201);
  }

  readingOf = new Map<string, string>();

  /* ---------- sprint 7: the tasks of a duel (POST /v1/duel-sessions, routed by MockSocial) ---------- */
  /** duel_id of a duel session */
  duelOf = new Map<string, string>();
  /** called once when a duel session is finished: the score goes to the duel (lesson.session.completed.v1 kind duel) */
  onDuelFinished: ((duelId: string, owner: string, score: { correct: number; total: number }) => void) | null = null;

  /** One session per participant of a duel: a repeat (any key) returns the same session. */
  startDuel(owner: string, kids: boolean, duelId: string, items: ReadingQuestionDef[]): { res: Res; created: boolean } {
    const mine = [...this.runs.values()].find((r) => r.owner === owner && r.view.kind === "duel" && this.duelOf.get(r.view.session_id) === duelId);
    if (mine) return { res: ok(mine.view, 200), created: false };
    const plan: Def[] = [
      ...items.map((q): Def => ({ kind: "item", stage: "assessment", graded: true, item: { item_id: q.item_id, item_type: q.item_type, instruction: q.instruction, prompt_en: q.prompt_en, options: [...q.options], key: q.key, right: q.right } })),
      { kind: "done" },
    ];
    const r = this.newRun(owner, kids, "duel", { title: L("Дуэль", "Duel") }, plan);
    r.view.ai_mode = "choices";
    r.view.ai_degraded = false;
    this.duelOf.set(r.view.session_id, duelId);
    return { res: ok(r.view, 201), created: true };
  }

  private finishDuel(r: Run): LessonSummary {
    const answers = [...r.answers.values()];
    const total = r.plan.filter((d) => d.kind === "item").length;
    const score = { correct: answers.filter((a) => a.correct).length, total };
    const duelId = this.duelOf.get(r.view.session_id);
    if (duelId) this.onDuelFinished?.(duelId, r.owner, score);
    return { session_id: r.view.session_id, kind: "duel", title: r.view.title, status: "completed", outcome: null, minutes: Math.max(1, r.view.minutes), evaluation: null, skills: [], key_words: [], next_lesson: null, can_review: false, check: null };
  }

  /** The session of a duel: my answers with the keys (only after the end of the duel — checked by the caller). */
  duelSession(owner: string, sessionId: string): { duelId: string; status: LessonSession["status"]; items: Array<{ item_id: string; prompt_en: string; your_answer: string | null; correct_answer: string; correct: boolean }>; score: { correct: number; total: number } } | null {
    const r = this.runs.get(sessionId);
    if (!r || r.owner !== owner || r.view.kind !== "duel") return null;
    const items = r.plan.flatMap((d) => (d.kind === "item" ? [d.item] : []));
    const out = items.map((it) => {
      const a = r.answers.get(it.item_id);
      const v = a?.value;
      const your = v === null || v === undefined ? null : Array.isArray(v) ? v.join(" ") : typeof v === "number" ? it.options[v] ?? String(v) : String(v);
      return { item_id: it.item_id, prompt_en: it.prompt_en, your_answer: your, correct_answer: it.right, correct: !!a?.correct };
    });
    return { duelId: this.duelOf.get(sessionId) ?? "", status: r.view.status, items: out, score: { correct: out.filter((x) => x.correct).length, total: out.length } };
  }

  /** ReadingCard.last_result: the last completed reading session of the learner per text. */
  readingResult(owner: string, readingId: string): { correct: number; total: number; finished_at: string } | null {
    let out: { correct: number; total: number; finished_at: string } | null = null;
    for (const r of this.runs.values()) {
      if (r.owner !== owner || r.view.kind !== "reading" || r.view.status !== "completed" || this.readingOf.get(r.view.session_id) !== readingId) continue;
      const items = r.summary?.evaluation?.items ?? [];
      out = { correct: items.filter((i) => i.correct).length, total: items.length, finished_at: r.view.finished_at ?? new Date().toISOString() };
    }
    return out;
  }

  /** A completed lesson of the history, evaluated `daysAgo` days ago (no appeal yet). */
  private seedCompleted(owner: string, daysAgo: number): Run {
    const r = this.newRun(owner, false, "lesson", { lesson_id: "l-a1-03-cafe" });
    r.rp = { graph: CAFE, node: "n2", unclear: 0, hints: 0, turns: [], outcome: "alt_success", retried: false, texts: ["I want a latte"] };
    r.answers.set("a-gap", { item: ITEMS.gap, value: "likes", hinted: false, correct: false, stage: "assessment" });
    r.answers.set("a-trans", { item: ITEMS.trans, value: 0, hinted: false, correct: true, stage: "assessment" });
    r.view.status = "completed";
    r.view.started_at = new Date(Date.now() - daysAgo * DAY - 1200_000).toISOString();
    r.view.finished_at = new Date(Date.now() - daysAgo * DAY).toISOString();
    r.view.minutes = 19;
    r.summary = this.finish(r, true);
    const created = r.view.finished_at;
    const stored = this.evaluations.get(r.summary.evaluation!.evaluation_id)!;
    r.summary.evaluation!.created_at = created;
    stored.created_at = created;
    if (daysAgo > 90) {
      // assessment: the copy older than 90 days keeps only the type of each error
      const erase = (e: EvaluationView["key_errors"][number]) => ({ ...e, evidence: "", correction: "" });
      stored.key_errors = stored.key_errors.map(erase);
      r.summary.evaluation!.key_errors = r.summary.evaluation!.key_errors.map(erase);
      // sprint 11 · stream R: lessons erases the learner's answers of the check too (the marks stay)
      if (r.summary.check) r.summary.check = { ...r.summary.check, items: r.summary.check.items.map((i) => ({ ...i, your_answer: null })) };
    }
    return r;
  }

  private seedDecided(owner: string, decision: "upheld" | "corrected", daysAgo = 2): void {
    const r = this.seedCompleted(owner, daysAgo);
    const ev = r.summary!.evaluation!;
    const appeal = this.fileAppeal(owner, ev.evaluation_id, "Я написал «I’d like», а не «I want».");
    this.decide(appeal.appeal_id, decision, decision === "corrected" ? "Ошибка засчитана неверно — исправили оценку." : "Оценка верна: в реплике было «I want».");
    if (daysAgo > 90) {
      // 90 days after the decision the learner's text is erased everywhere
      this.appeals.get(appeal.appeal_id)!.reason = null;
      for (const e of this.evaluations.values()) if (e.appeal?.appeal_id === appeal.appeal_id) e.appeal = { ...e.appeal, reason: null };
    }
  }

  fileAppeal(owner: string, evaluationId: string, reason: string): Appeal {
    const a: Appeal & { owner: string } = {
      appeal_id: this.id("a9900000"),
      evaluation_id: evaluationId,
      status: "new",
      reason,
      decision_note: null,
      new_evaluation_id: null,
      created_at: new Date().toISOString(),
      decided_at: null,
      owner,
    };
    this.appeals.set(a.appeal_id, a);
    const ev = this.evaluations.get(evaluationId)!;
    const { owner: _o, ...view } = a;
    ev.appeal = view;
    return view;
  }

  /** The methodologist's decision (admin side): upheld — the same evaluation; corrected — a new one replaces it. */
  decide(appealId: string, decision: "upheld" | "corrected", note: string): void {
    const a = this.appeals.get(appealId)!;
    const ev = this.evaluations.get(a.evaluation_id)!;
    a.status = decision;
    a.decision_note = note;
    a.decided_at = new Date().toISOString();
    if (decision === "corrected") {
      const nid = this.id("e7a10000");
      const fixed = {
        ...ev,
        evaluation_id: nid,
        passed: true,
        key_errors: ev.key_errors.filter((e) => e.error_code !== "vocabulary"),
        scores: ev.scores.map((s) => (s.code === "grammar" ? { ...s, score: 3 as const } : s)),
        superseded_by: null,
        created_at: new Date().toISOString(),
      };
      a.new_evaluation_id = nid;
      ev.superseded_by = nid;
      this.evaluations.set(nid, fixed);
    }
    const { owner: _o, ...view } = a;
    ev.appeal = view;
    const latest = ev.superseded_by ? this.evaluations.get(ev.superseded_by) : null;
    if (latest) latest.appeal = view;
  }

  /** Lessons of the plan passed (trajectory.completed). */
  completed(owner: string): Trajectory["completed"] {
    const out: Trajectory["completed"] = [];
    for (const r of this.runs.values()) {
      if (r.owner !== owner || r.view.kind !== "lesson" || r.view.status !== "completed" || !r.view.lesson_id) continue;
      const card = this.card(r.view.lesson_id, r.kids, owner);
      if (!card) continue;
      const ev = r.summary?.evaluation ? this.evaluations.get(r.summary.evaluation.evaluation_id) : null;
      const actual = ev?.superseded_by ? this.evaluations.get(ev.superseded_by) ?? ev : ev;
      const { version: _v, primary_skill: _p, stages_detail: _s, key_words_count: _k, roleplay_mode: _r, available: _a, unavailable_reason: _u, active_session_id: _x, format: _f, parts: _pp, ...c } = card;
      out.unshift({ ...c, passed: actual?.passed ?? null, evaluation_id: ev?.evaluation_id ?? null, completed_at: r.view.finished_at ?? new Date().toISOString() });
    }
    return out.filter((c, i, all) => all.findIndex((x) => x.lesson_id === c.lesson_id) === i);
  }

  /* ---------- sprint 9 ---------- */
  levelResults = new Map<string, LevelCheckResult>();

  /** Sprint 10: the unfinished session of the learner (PUT /v1/languages/active — 409 SESSION_ACTIVE of another pair). */
  openRun(owner: string): LessonSession | null {
    return [...this.runs.values()].find((r) => r.owner === owner && isOpenSt(r.view.status) && r.view.kind !== "duel")?.view ?? null;
  }

  /** The working level of the learner (the placement test: A1 for an adult, A0 for a child). */
  band(owner: string, kids: boolean): Band {
    return this.working.get(owner) ?? (kids ? "A0" : "A1");
  }

  private plainCard(id: string, kids: boolean, owner: string): LessonCard | null {
    const c = this.card(id, kids, owner);
    if (!c) return null;
    const { version: _v, primary_skill: _p, stages_detail: _s, key_words_count: _k, roleplay_mode: _r, available: _a, unavailable_reason: _u, active_session_id: _x, format: _f, parts: _pp, ...card } = c;
    return { ...card, module_id: COURSE.flatMap((l) => l.modules).find((m) => m.lessons.includes(id))?.module_id ?? card.module_id };
  }

  /** «Все уроки»: levels → modules → lessons of the audience with the status. */
  tree(owner: string, kids: boolean, pair = "ru-en"): CourseTree {
    const band = this.working.get(owner) ?? null;
    const cur = this.band(owner, kids);
    const covered = this.covered.get(owner) ?? new Set<Band>();
    const done = new Map(this.completed(owner).map((c) => [c.lesson_id, c.passed]));
    let nextGiven = false;
    const levels = courseOf(pair).filter((l) => !kids || l.band === "A0").map((l) => {
      const below = BANDS9.indexOf(l.band) < BANDS9.indexOf(cur);
      const isCovered = below || covered.has(l.band);
      const at = this.checkedAt.get(`${owner}:${l.band}`);
      const wait = at !== undefined && Date.now() - at < 24 * 3600_000;
      return {
        band: l.band,
        covered: isCovered,
        level_check: { available: !wait, next_attempt_at: wait ? new Date(at! + 24 * 3600_000).toISOString() : null },
        modules: l.modules.map((m) => ({
          module_id: m.module_id,
          title: m.title,
          lessons: m.lessons.flatMap((id) => {
            const c = this.plainCard(id, kids, owner);
            if (!c) return [];
            const passed = done.get(id);
            let status: LessonStatus = passed === true ? "passed" : passed === false ? "repeat" : isCovered ? "covered" : l.band === cur ? "in_plan" : "new";
            if (status === "in_plan" && !nextGiven) {
              status = "next";
              nextGiven = true;
            }
            return [{ ...c, status }];
          }),
        })),
      };
    });
    return pair === "ru-zh"
      ? { pair_id: "ru-zh", course_id: "zh-core", working_band: band ?? "A0", working_source: band ? "learner" : "onboarding", levels, level_labels: ZH_LABELS }
      : pair === "ru-uz"
        ? { pair_id: "ru-uz", course_id: "uz-core", working_band: band ?? "A0", working_source: band ? "learner" : "onboarding", levels, level_labels: null }
        : { pair_id: "ru-en", course_id: "en-core", working_band: band, working_source: band ? "learner" : null, levels, level_labels: null };
  }

  /** The first lesson of a level for this learner (the «suggested» lesson, the next of the plan). */
  private firstOf(band: Band, owner: string, kids: boolean, skipPassed = false, pair = "ru-en"): LessonCard | null {
    const passed = new Set(skipPassed ? this.completed(owner).filter((c) => c.passed).map((c) => c.lesson_id) : []);
    const ids = courseOf(pair).find((l) => l.band === band)?.modules.flatMap((m) => m.lessons) ?? [];
    for (const id of ids) {
      const c = passed.has(id) ? null : this.plainCard(id, kids, owner);
      if (c) return c;
    }
    return null;
  }

  /** Sprint 10: the plan of Chinese starts at A0 «Пиньинь и тоны» (a new pair without a placement test). */
  trajectoryOf(owner: string, kids: boolean, pair = "ru-en"): Trajectory {
    const other = pair === "ru-zh" || pair === "ru-uz";
    const next = other ? this.firstOf(this.working.get(`${owner}:${pair.split("-")[1]}`) ?? "A0", owner, kids, true, pair) : this.firstOf(this.band(owner, kids), owner, kids, true);
    return {
      pair_id: pair,
      course_id: pair === "ru-zh" ? "zh-core" : pair === "ru-uz" ? "uz-core" : "en-core",
      revision: 9,
      basis: { diagnostic_result_id: null, goal: null, computed_at: new Date().toISOString() },
      next: next ? { ...next, reason_codes: ["working_level_learner"], explanation: L("Начинаем с выбранного уровня", "Tanlangan darajadan boshlaymiz") } : null,
      mandatory: next ? [{ ...next, reason_codes: ["working_level_learner"] }] : [],
      optional: [],
      completed: this.completed(owner),
      lessons_available: true,
    };
  }

  private tooHard(r: Run, b: Record<string, unknown>, owner: string, kids: boolean): Res {
    this.tooHardCalls.push({ session_id: r.view.session_id, reason: b.reason ?? null });
    if (r.view.kind !== "lesson") return fail(409, "SESSION_STATE", { status: r.view.status, kind: r.view.kind });
    let easy = true;
    if (!r.tooHard) {
      if (r.view.status === "completed") {
        // «Сложно» in «Как вам урок?» → «Снизить уровень» (telegram-bff saves the rating hard first)
        if (r.rating && r.rating !== "hard") return fail(409, "DIFFICULTY_ALREADY_SET", { rating: r.rating });
        r.rating = "hard";
        easy = false;
      } else if (!isOpenSt(r.view.status)) {
        return fail(409, "SESSION_STATE", { status: r.view.status, kind: r.view.kind });
      } else {
        r.easy = true;
        r.tooHard = true;
        r.view.easy_mode = true;
      }
    } else easy = r.view.status !== "completed";
    const lessonLevel = r.level ?? "A1";
    const prev = this.band(owner, kids);
    const target = BANDS9[Math.max(0, BANDS9.indexOf(lessonLevel) - 1)]!;
    const key = `lowered:${owner}:${r.view.session_id}`;
    const known = this.idem.get(key) as { previous_band: Band; band: Band; changed: boolean } | undefined;
    const lowered = known ?? { previous_band: prev, band: BANDS9.indexOf(target) < BANDS9.indexOf(prev) ? target : prev, changed: BANDS9.indexOf(target) < BANDS9.indexOf(prev) };
    if (!known) {
      this.idem.set(key, lowered);
      if (lowered.changed) this.working.set(owner, lowered.band);
    }
    return ok({ easy_mode: easy, lesson_level: lessonLevel, band: lowered.band, previous_band: lowered.previous_band, changed: lowered.changed, suggested: lowered.changed ? this.firstOf(lowered.band, owner, kids) : null });
  }

  private finishLevel(r: Run): LevelCheckResult {
    const items = r.plan.flatMap((d) => (d.kind === "item" ? [d.item] : []));
    const answers = items.map((it) => r.answers.get(it.item_id));
    const correct = answers.filter((a) => a?.correct).length;
    const band = r.view.level_band ?? "A1";
    const passed = correct * 10 >= items.length * 8;
    if (passed) {
      const set = this.covered.get(r.owner) ?? new Set<Band>();
      set.add(band);
      this.covered.set(r.owner, set);
      const up = BANDS9[Math.min(2, BANDS9.indexOf(band) + 1)]!;
      if (BANDS9.indexOf(up) > BANDS9.indexOf(this.band(r.owner, r.kids))) this.working.set(r.owner, up);
    }
    const at = this.checkedAt.get(`${r.owner}:${band}`) ?? Date.now();
    return {
      session_id: r.view.session_id,
      band,
      correct,
      total: items.length,
      passed,
      mistakes: items
        .map((it, i) => ({ it, a: answers[i] }))
        .filter((x) => !x.a?.correct)
        .map(({ it, a }) => ({ item_id: it.item_id, prompt_en: it.prompt_en, your_answer: a?.value === null || a?.value === undefined ? null : typeof a.value === "number" ? it.options[a.value] ?? String(a.value) : String(a.value), correct_answer: it.right })),
      next_attempt_at: new Date(at + 24 * 3600_000).toISOString(),
    };
  }

  /** Sprint 9 routes: the parts of the cards, the course tree, the working level, «Проверить уровень». */
  private handle9(method: string, path: string, q: URLSearchParams, b: Record<string, unknown>, idemKey: string | undefined, owner: string, kids: boolean, pair = "ru-en"): Res | null {
    const key = `${method} ${path}`;
    // sprint 10: the plan and «Все уроки» of Chinese
    if ((pair === "ru-zh" || pair === "ru-uz") && key === "GET /v1/plan/trajectory") return ok(this.trajectoryOf(owner, kids, pair));
    if (key === "GET /v1/lessons/parts") {
      const ids = (q.get("ids") ?? "").split(",").filter(Boolean);
      return ok({ items: ids.flatMap((id) => (this.card(id, kids, owner) ? [{ lesson_id: id, version: 3, format: "micro" as const, parts: PARTS3 }] : [])) });
    }
    if (key === "GET /v1/plan/course") return ok(this.tree(owner, kids, pair));
    // the working level set by the learner (or lowered by «Слишком сложно»): learning-plan recomputes the plan from it
    if (key === "GET /v1/plan/trajectory" && this.working.has(owner)) return ok(this.trajectoryOf(owner, kids));
    if (key === "PUT /v1/plan/level") {
      const band = b.band as Band;
      if (!["A0", "A1", "A2"].includes(band)) return fail(422, "LEVEL_NOT_IN_COURSE", { band, level_start: "A0", level_end: "A2" });
      this.working.set(owner, band);
      // the learner wants to study the levels from here: counted levels not lower are cleared
      const set = this.covered.get(owner);
      if (set) for (const x of [...set]) if (BANDS9.indexOf(x) >= BANDS9.indexOf(band)) set.delete(x);
      return ok(this.trajectoryOf(owner, kids));
    }
    if (key === "POST /v1/level-checks") {
      if (!idemKey) return fail(422, "IDEMPOTENCY_KEY_REQUIRED");
      const ik = `${owner}:${idemKey}`;
      if (this.idem.has(ik)) return ok(this.runs.get(this.idem.get(ik) as string)!.view, 200);
      const band = b.band as Band;
      const at = this.checkedAt.get(`${owner}:${band}`);
      if (at !== undefined && Date.now() - at < 24 * 3600_000) return fail(409, "LEVEL_CHECK_TOO_SOON", { band, next_attempt_at: new Date(at + 24 * 3600_000).toISOString() });
      const open = [...this.runs.values()].find((r) => r.owner === owner && isOpenSt(r.view.status) && r.view.kind !== "duel");
      if (open) return fail(409, "SESSION_ACTIVE", { session_id: open.view.session_id, kind: open.view.kind, title: open.view.title });
      const r = this.newRun(owner, kids, "level_check", { title: L(`Проверка уровня ${band}`, `${band} darajasini tekshirish`), band }, levelPlan(band));
      r.view.ai_mode = "choices";
      this.checkedAt.set(`${owner}:${band}`, Date.now());
      this.idem.set(ik, r.view.session_id);
      return ok(r.view, 201);
    }
    return null;
  }

  /* ---------- router ---------- */
  /**
   * A sprint 4 call → its answer, or null when the path is not a sprint 4 route. `owner` — the active learner,
   * `kids` — the child profile.
   */
  handle(method: string, path: string, q: URLSearchParams, b: Record<string, unknown>, headers: Record<string, string>, ctx: { owner: string; kids: boolean; pair?: string }): Res | null {
    const key = `${method} ${path}`;
    const { owner, kids } = ctx;
    const idemKey = headers["idempotency-key"];
    // ---- sprint 9 (before the card: /v1/lessons/parts is not a lesson) ----
    const s9 = this.handle9(method, path, q, b, idemKey, owner, kids, ctx.pair);
    if (s9) return s9;
    let m = /^\/v1\/lessons\/([a-z0-9._-]+)$/.exec(path);
    if (m && method === "GET") {
      const c = this.card(m[1]!, kids, owner);
      return c ? ok(c) : fail(404, "LESSON_NOT_AVAILABLE");
    }
    m = /^\/v1\/(lessons|scenarios|media)\/([a-z0-9._-]+)\/sessions$/.exec(path);
    if (m && method === "POST") {
      if (!idemKey) return fail(422, "IDEMPOTENCY_KEY_REQUIRED");
      const ik = `${owner}:${idemKey}`;
      if (this.idem.has(ik)) return ok(this.runs.get(this.idem.get(ik) as string)!.view, 201);
      const kind: SessionKind = m[1] === "lessons" ? "lesson" : m[1] === "scenarios" ? "scenario" : "media";
      if (kind === "lesson" && !this.card(m[2]!, kids, owner)) return fail(404, "LESSON_NOT_AVAILABLE");
      if (kind === "scenario" && (kids ? m[2] !== "sc-kids-zoo" : m[2] === "sc-kids-zoo")) return fail(404, "SCENARIO_NOT_FOUND");
      if (kind === "media" && m[2] !== "m-own-coffee") return fail(404, "NO_EXERCISES");
      const open = [...this.runs.values()].find((r) => r.owner === owner && isOpenSt(r.view.status) && r.view.kind !== "duel");
      if (open) return fail(409, "SESSION_ACTIVE", { session_id: open.view.session_id, kind: open.view.kind, title: open.view.title });
      const r = this.newRun(owner, kids, kind, kind === "lesson" ? { lesson_id: m[2]! } : kind === "scenario" ? { scenario_id: m[2]! } : { asset_id: m[2]! });
      this.idem.set(ik, r.view.session_id);
      return ok(r.view, 201);
    }
    if (key === "GET /v1/sessions/active") {
      const open = [...this.runs.values()].find((r) => r.owner === owner && isOpenSt(r.view.status) && r.view.kind !== "duel");
      return ok({ session: open ? open.view : null });
    }
    if (key === "GET /v1/sessions") {
      const kind = q.get("kind");
      const items: LessonHistoryItem[] = [...this.runs.values()]
        .filter((r) => r.owner === owner && r.view.kind !== "duel" && r.view.kind !== "level_check" && (!kind || r.view.kind === kind))
        .reverse()
        .map((r) => ({
          session_id: r.view.session_id,
          kind: r.view.kind as SessionKind,
          title: r.view.title,
          status: r.view.status,
          outcome: r.summary?.outcome ?? null,
          passed: r.summary?.evaluation?.passed ?? null,
          minutes: r.view.minutes,
          evaluation_id: r.summary?.evaluation?.evaluation_id ?? null,
          finished_at: r.view.finished_at,
          started_at: r.view.started_at,
        }));
      return ok({ items, next_cursor: null });
    }
    if (key === "GET /v1/appeals") return ok({ items: [...this.appeals.values()].filter((a) => a.owner === owner).map(({ owner: _o, ...a }) => a) });
    m = /^\/v1\/evaluations\/([0-9a-f-]{36})(\/appeal)?$/.exec(path);
    if (m) {
      const ev = this.evaluations.get(m[1]!);
      if (!ev || ev.owner !== owner) return fail(404, "EVALUATION_NOT_FOUND");
      if (!m[2] && method === "GET") {
        const { owner: _o, session_id: _s, ...view } = ev;
        return ok(view);
      }
      if (m[2] && method === "POST") {
        if (!idemKey) return fail(422, "IDEMPOTENCY_KEY_REQUIRED");
        const ik = `ap:${owner}:${idemKey}`;
        if (this.idem.has(ik)) return ok(this.idem.get(ik), 201);
        if (ev.practice_only) return fail(409, "APPEAL_NOT_ALLOWED");
        if (ev.appeal) return fail(409, "APPEAL_EXISTS", { appeal_id: ev.appeal.appeal_id });
        const a = this.fileAppeal(owner, ev.evaluation_id, String(b.reason ?? ""));
        this.idem.set(ik, a);
        return ok(a, 201);
      }
    }
    m = /^\/v1\/sessions\/([0-9a-f-]{36})(?:\/(.+))?$/.exec(path);
    if (!m) return null;
    const r = this.runs.get(m[1]!);
    if (!r || r.owner !== owner) return fail(404, "SESSION_NOT_FOUND");
    const action = m[2] ?? "";
    const st = r.view.status;
    const open = isOpenSt(st);
    const touch = () => {
      if (r.view.status === "ready" || r.view.status === "paused") {
        r.view.status = "in_progress";
        r.view.paused_at = null;
        r.view.expires_at = null;
        r.view.started_at ??= new Date().toISOString();
      }
    };
    if (action === "" && method === "GET") return ok(r.view);
    if (action === "current" && method === "GET") {
      if (!open) return fail(409, "SESSION_STATE", { status: st });
      touch();
      return ok(this.current(r));
    }
    if (action === "pause" && method === "POST") {
      if (st !== "in_progress" && st !== "ready") return fail(409, "SESSION_STATE", { status: st });
      // sprint 9: «Позже» on part_done — the step is closed, the session goes on with the next part (lessons sessions.py)
      const last = r.emitted[r.emitted.length - 1];
      if (r.view.format === "micro" && last?.type === "part_done" && !r.results.has(last.step_id)) this.answer(r, last.step_id, {});
      r.view.status = "paused";
      r.view.paused_at = new Date().toISOString();
      r.view.expires_at = new Date(Date.now() + 3 * DAY).toISOString();
      return ok(r.view);
    }
    if (action === "resume" && method === "POST") {
      if (st !== "paused") return fail(409, "SESSION_STATE", { status: st });
      touch();
      return ok(r.view);
    }
    if (action === "cancel" && method === "POST") {
      if (!open || r.view.kind === "duel") return fail(409, "SESSION_STATE", { status: st });
      r.view.status = "cancelled";
      r.view.finished_at = new Date().toISOString();
      return ok(r.view);
    }
    // the AI is still thinking about the same answer: 409 AI_BUSY, the same request later gets the result
    const busy = () => (this.busyLeft > 0 ? (this.busyLeft--, fail(409, "AI_BUSY")) : null);
    m = /^steps\/(s\d+)(\/hint)?$/.exec(action);
    if (m && method === "POST") {
      if (!open && !r.results.has(m[1]!)) return fail(409, "SESSION_STATE", { status: st });
      if (!m[2] && typeof b.text === "string") {
        const wait = busy();
        if (wait) return wait;
      }
      touch();
      if (m[2]) {
        const step = this.current(r);
        if (step.step_id !== m[1]) return fail(409, "STEP_NOT_CURRENT", { current_step_id: step.step_id });
        const d = r.plan[r.pi]!;
        if (d.kind === "item") {
          if (d.graded) return fail(409, "HINTS_NOT_ALLOWED");
          r.hinted.add(d.item.item_id);
          return ok({ hint: d.item.hint ?? L("Подумайте о правиле урока.", "Dars qoidasi haqida oʻylang.") });
        }
        if (d.kind === "roleplay" && r.rp) {
          r.rp.hints += 1;
          return ok({ hint: r.rp.graph.nodes[r.rp.node]!.hint });
        }
        return fail(409, "HINTS_NOT_ALLOWED");
      }
      return this.answer(r, m[1]!, b);
    }
    if (action === "simpler" && method === "POST") {
      const wait = busy();
      if (wait) return wait;
      // sprint 9: «Объясни проще» on the tip of the part «Фразы» — the AI (or the next example of the tip)
      const cur = this.current(r);
      if (cur.type === "tip") {
        const ai = r.view.ai_mode === "full" && !this.sc.aiDegraded && !r.kids;
        const ex = TIP_SIMPLER[r.simplerAt % TIP_SIMPLER.length]!;
        r.simplerAt += 1;
        return ok({ explanation: ai ? L("Проще: сначала число, потом слово — «три книги» = three books.", "Soddaroq: avval son, keyin soʻz — «uchta kitob» = three books.") : null, example_en: ex.en, example_gloss: ex.gloss, source: ai ? "ai" : "lesson" });
      }
      const d = r.plan.find((x): x is Extract<Def, { kind: "explanation" }> => x.kind === "explanation");
      if (!d || cur.stage !== "explanation") return fail(409, "SIMPLER_NOT_AVAILABLE");
      const ex = d.simpler[r.simplerAt % d.simpler.length]!;
      r.simplerAt += 1;
      const ai = r.view.ai_mode === "full" && !this.sc.aiDegraded;
      return ok({
        explanation: ai ? L("Проще: «I’d like» — это как «мне, пожалуйста». Начинайте просьбу с него.", "Soddaroq: «I’d like» — «menga, iltimos» degani. Iltimosni shu bilan boshlang.") : null,
        example_en: ex.en,
        example_gloss: ex.gloss,
        source: ai ? "ai" : "lesson",
      });
    }
    if (action === "roleplay/retry" && method === "POST") {
      const step = this.current(r);
      if (step.type !== "roleplay_end" || !step.can_retry || !r.rp) return fail(409, "RETRY_NOT_AVAILABLE");
      r.rp.retried = true;
      r.rp.node = r.rp.graph.start;
      r.rp.unclear = 0;
      r.rp.outcome = null;
      r.rp.turns = [];
      r.pi = r.plan.findIndex((x) => x.kind === "roleplay");
      // the roleplay_end step is replaced by a fresh node step
      r.results.set(step.step_id, { accepted: true, feedback: null, reply: null, next: step });
      return ok(this.emit(r));
    }
    if (action === "finish" && method === "POST") {
      if (r.summary) return ok(r.summary);
      if (this.levelResults.has(r.view.session_id)) return ok(this.levelResults.get(r.view.session_id));
      if (!open) return fail(409, "SESSION_STATE", { status: st });
      if (this.current(r).type !== "done") return fail(409, "STEP_NOT_CURRENT", { current_step_id: this.current(r).step_id });
      r.view.status = "completed";
      r.view.stage = "summary";
      r.view.finished_at = new Date().toISOString();
      if (r.view.kind === "duel") {
        r.summary = this.finishDuel(r);
        return ok(r.summary);
      }
      if (r.view.kind === "level_check") {
        const res = this.finishLevel(r);
        this.levelResults.set(r.view.session_id, res);
        return ok(res);
      }
      r.summary = this.finish(r);
      return ok(r.summary);
    }
    if (action === "summary" && method === "GET") {
      const lv = this.levelResults.get(r.view.session_id);
      if (lv) return ok(lv);
      if (!r.summary) return fail(409, "SESSION_STATE", { status: st });
      // «оценка появится позже»: the evaluation is ready at the N-th re-read
      if (!r.summary.evaluation && this.sc.evaluationAfterReads !== undefined) {
        r.summaryReads = (r.summaryReads ?? 0) + 1;
        if (r.summaryReads >= this.sc.evaluationAfterReads) r.summary = this.finish(r, true);
      }
      return ok(r.summary);
    }
    // ---- sprint 9: «Слишком сложно», «Как вам урок?» ----
    if (action === "too-hard" && method === "POST") return this.tooHard(r, b, owner, kids);
    if (action === "difficulty" && method === "POST") {
      this.ratingCalls.push({ session_id: r.view.session_id, rating: b.rating });
      if (r.view.kind !== "lesson" || st !== "completed") return fail(409, "SESSION_STATE", { status: st, kind: r.view.kind });
      const rating = b.rating as "hard" | "ok" | "easy";
      if (!["hard", "ok", "easy"].includes(rating)) return fail(422, "VALIDATION_ERROR", { field: "rating" });
      if (r.rating && r.rating !== rating) return fail(409, "DIFFICULTY_ALREADY_SET", { rating: r.rating });
      r.rating = rating;
      return ok(undefined, 204);
    }
    // ---- sprint 11 · stream R: «Исправить ошибки» — the wrong items of the check once more, no evaluation ----
    if (action === "fix" && method === "POST") {
      if (!idemKey) return fail(400, "IDEMPOTENCY_KEY_REQUIRED");
      const ik = `${owner}:fix:${idemKey}`;
      if (this.idem.has(ik)) return ok(this.runs.get(this.idem.get(ik) as string)!.view, 201);
      const check = r.summary?.check;
      if (!check?.can_fix) return fail(409, "NOTHING_TO_REVIEW");
      const openRun = [...this.runs.values()].find((x) => x.owner === owner && isOpenSt(x.view.status));
      if (openRun) return fail(409, "SESSION_ACTIVE", { session_id: openRun.view.session_id, kind: openRun.view.kind, title: openRun.view.title });
      this.fixCalls.push(r.view.session_id);
      const wrong = check.items.filter((i) => !i.correct).map((i) => r.answers.get(i.item_id)!.item);
      const plan: Def[] = [...wrong.map((item) => ({ kind: "item" as const, stage: "assessment" as const, item, graded: false })), { kind: "done" }];
      const fx = this.newRun(owner, kids, "review", { lesson_id: r.view.lesson_id ?? undefined, title: r.view.title }, plan);
      fx.fix = true;
      fx.sourceSession = r.view.session_id;
      if (r.view.lang) fx.view.lang = r.view.lang;
      this.idem.set(ik, fx.view.session_id);
      return ok(fx.view, 201);
    }
    if (action === "review" && method === "POST") {
      if (!idemKey) return fail(422, "IDEMPOTENCY_KEY_REQUIRED");
      const ik = `${owner}:${idemKey}`;
      if (this.idem.has(ik)) return ok(this.runs.get(this.idem.get(ik) as string)!.view, 201);
      if (!r.summary?.can_review) return fail(409, "NOTHING_TO_REVIEW");
      const openRun = [...this.runs.values()].find((x) => x.owner === owner && isOpenSt(x.view.status));
      if (openRun) return fail(409, "SESSION_ACTIVE", { session_id: openRun.view.session_id, kind: openRun.view.kind, title: openRun.view.title });
      const wrong = [...r.answers.values()].filter((a) => (a.stage === "assessment" || a.stage === "exercises") && !a.correct);
      const plan: Def[] = [...wrong.map((a) => ({ kind: "item" as const, stage: "assessment" as const, item: a.item, graded: false })), { kind: "done" }];
      const rv = this.newRun(owner, kids, "review", { lesson_id: r.view.lesson_id ?? undefined }, plan);
      rv.sourceSession = r.view.session_id;
      this.idem.set(ik, rv.view.session_id);
      return ok(rv.view, 201);
    }
    return fail(404, "NOT_FOUND");
  }
}
