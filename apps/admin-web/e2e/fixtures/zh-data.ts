/**
 * Sprint 10 «Китайский язык» fixtures of the mock admin-bff (INTERNAL_API §1.1–§1.4): the language zh (script Hans),
 * the pair ru-zh (teens and adults, course zh-core), the course zh-core with its level labels (HSK), a module and a
 * skill, a lesson draft and a word set draft of HSK 1 with typical problems of a methodist (a pinyin with tone digits,
 * a split that misses a mark, a free-input item; a word without pinyin, an example without its word, an example
 * without its split) and one dubious tone (好 — hāo) that the catalog only warns about. Texts follow the seed format
 * (services/catalog/migrations/seed/zh).
 */
import type { PairCard } from "@tilhero/contracts/admin";
import type { CoursePayload, Language, LessonPayload, ModulePayload, SkillPayload, WordSetPayload, WordSetWord } from "@tilhero/contracts/content";
import { L } from "./content-data";

export const zhLanguage = (): Language => ({
  code: "zh",
  name: { ru: "Китайский", uz: "Xitoy tili", en: "Chinese" },
  script: "Hans",
  variants: ["zh-CN"],
  asr: null,
  tts: { provider: "server", voices: ["zh-CN", "zh-CN-m"] },
  limitations: "Проверка произношения — позже",
  status: "active",
});

export const zhPair = (): PairCard => ({
  pair_id: "ru-zh",
  source: "ru",
  target: "zh",
  explanation_locales: ["ru"],
  ui_locales: ["ru", "uz"],
  title: L("Китайский (объяснения на русском)", "Xitoy tili (izohlar rus tilida)"),
  status: "published",
  release_at: null,
  course_id: "zh-core",
  audiences: ["teens", "adults"],
  readiness: { skills: 1, lessons_published: 0, scenarios_published: 0, rubrics_published: 2, media_published: 0, diagnostic_test: "dx-zh-adult@1", locales_checked_pct: 100 },
  learners: 37,
});

export const zhCourse: CoursePayload = {
  course_id: "zh-core",
  pair_id: "ru-zh",
  title: L("Китайский: от нуля до HSK 3", "Xitoy tili: noldan HSK 3 gacha"),
  description: L("Пиньинь и тоны, иероглифы и живые диалоги — короткие уроки HSK 1–3.", "Pinyin va tonlar, iyerogliflar va jonli dialoglar — HSK 1–3 qisqa darslari."),
  level_start: "A0",
  level_end: "B1",
  module_ids: ["zh-m1-meet"],
  level_labels: { A0: L("Пиньинь и тоны", "Pinyin va tonlar"), A1: L("HSK 1", "HSK 1"), A2: L("HSK 2", "HSK 2"), B1: L("HSK 3", "HSK 3") },
};

export const zhModule: ModulePayload = { module_id: "zh-m1-meet", course_id: "zh-core", title: L("Знакомство", "Tanishuv"), goal: L("Поздороваться и представиться по-китайски", "Xitoycha salomlashish va tanishish"), theme: "small_talk", lesson_ids: ["zh-l-a1-01-nihao"] };

export const zhSkill: SkillPayload = {
  skill_id: "zh.a1.function.greet",
  course_id: "zh-core",
  area: "function",
  title: L("Приветствие", "Salomlashish"),
  description: L("Поздороваться, поблагодарить, попрощаться", "Salomlashish, rahmat aytish, xayrlashish"),
  level: "A1",
  prerequisites: [],
  rubric_id: null,
  diagnostic_tags: [],
};

const stages = (): LessonPayload["stages"] =>
  (["retrieval", "explanation", "roleplay", "assessment", "summary"] as const).map((type, i) => ({
    type,
    minutes: [2, 4, 4, 3, 2][i]!,
    instructions: L(
      ["Вспомните, как здороваются по-русски", "你好 — «привет», 您好 — вежливо", "Поздоровайтесь с учителем", "Три коротких задания", "Повторите главные фразы"][i]!,
      ["Ruscha qanday salomlashishni eslang", "你好 — «salom», 您好 — hurmat bilan", "Oʻqituvchi bilan salomlashing", "Uchta qisqa topshiriq", "Asosiy iboralarni takrorlang"][i]!,
    ),
  }));

/** HSK 1 lesson draft: «老师» with tone digits, an example split without its comma, a free-input item (gap_fill); 好 of
 *  «你好！» written hāo — the catalog's warning. */
export function zhLessonDraft(): LessonPayload {
  return {
    lesson_id: "zh-l-a1-01-nihao",
    course_id: "zh-core",
    module_id: "zh-m1-meet",
    title: L("你好！Привет по-китайски", "你好! Xitoycha salom"),
    goal: L("Поздороваться, поблагодарить и попрощаться", "Salomlashish, rahmat aytish va xayrlashish"),
    level: "A1",
    kind: "core",
    audience: ["teens", "adults"],
    goals: ["daily"],
    topics: ["small_talk"],
    primary_skill_id: "zh.a1.function.greet",
    secondary_skill_ids: [],
    prerequisite_skill_ids: [],
    duration_min: 15,
    stages: stages(),
    key_words: [
      { en: "你好", gloss: L("здравствуй, привет", "salom"), example_en: "你好，王明！", pinyin: "nǐ hǎo", example_pinyin: "nǐ hǎo, Wáng Míng!", example_tokens: ["你好", "，", "王明", "！"] },
      { en: "老师", gloss: L("учитель", "oʻqituvchi"), example_en: "老师好！", pinyin: "lao3shi1", example_pinyin: "lǎoshī hǎo!", example_tokens: ["老师", "好", "！"] },
      { en: "谢谢", gloss: L("спасибо", "rahmat"), example_en: "谢谢老师！", pinyin: "xièxie", example_pinyin: "xièxie lǎoshī!", example_tokens: ["谢谢", "老师", "！"] },
      { en: "再见", gloss: L("до свидания", "xayr"), example_en: "老师再见！", pinyin: "zàijiàn", example_pinyin: "lǎoshī zàijiàn!", example_tokens: ["老师", "再见", "！"] },
    ],
    examples: [
      { en: "老师，您好！", gloss: L("Здравствуйте, учитель!", "Assalomu alaykum, ustoz!"), pinyin: "lǎoshī, nín hǎo!", tokens: ["老师", "您好", "！"] },
      { en: "你好！", gloss: L("Привет!", "Salom!"), pinyin: "nǐ hāo!", tokens: ["你好", "！"] },
    ],
    scenario_id: null,
    rubric_id: "r-lesson-core",
    control_items: [
      { item_id: "zh-c1", type: "single_choice", skill_id: "zh.a1.function.greet", instruction: L("Выберите ответ на приветствие", "Salomga javobni tanlang"), prompt_en: "老师：你好！", options: ["老师好！", "再见！"], answer: 0, prompt_pinyin: "lǎoshī: nǐ hǎo!", options_pinyin: ["lǎoshī hǎo!", "zàijiàn!"] },
      { item_id: "zh-c2", type: "translate_choice", skill_id: "zh.a1.function.greet", instruction: L("Как сказать «спасибо»?", "«Rahmat» qanday aytiladi?"), prompt_en: "王明：……！", options: ["谢谢", "再见"], answer: 0, prompt_pinyin: "Wáng Míng: …!", options_pinyin: ["xièxie", "zàijiàn"] },
      { item_id: "zh-c3", type: "gap_fill", skill_id: "zh.a1.function.greet", instruction: L("Вставьте слово", "Soʻzni qoʻying"), prompt_en: "老师，___！", options: [], answer: ["您好"], prompt_pinyin: "lǎoshī, ___!" },
    ],
    hints: [],
  };
}

const W = (word_id: string, en: string, pinyin: string | null, ru: string, uz: string, example_en: string, example_pinyin: string, example_tokens: string[] | null, exRu: string, exUz: string): WordSetWord => ({
  word_id,
  en,
  part_of_speech: "verb",
  forms: [],
  gloss: L(ru, uz),
  example_en,
  example_gloss: L(exRu, exUz),
  ...(pinyin ? { pinyin } : {}),
  example_pinyin,
  ...(example_tokens ? { example_tokens } : {}),
});

/** HSK 1 verbs — a draft of 7 words: 睡觉 without pinyin, 吃 with an example without it, 买 without the split. */
export function zhWordSetDraft(): WordSetPayload {
  return {
    set_id: "zh-ws-hsk1-verbs",
    course_id: "zh-core",
    title: L("Глаголы HSK 1", "HSK 1 feʼllari"),
    description: L("Учиться, работать, спать, есть, пить, смотреть, покупать", "Oʻqish, ishlash, uxlash, yeyish, ichish, koʻrish, sotib olish"),
    category: "pos",
    part_of_speech: "verb",
    topic: null,
    level: "A1",
    audience: ["teens", "adults"],
    icon: "verb",
    order: 1,
    words: [
      W("xuexi", "学习", "xuéxí", "учиться", "oʻqimoq", "我学习汉语。", "wǒ xuéxí Hànyǔ.", ["我", "学习", "汉语", "。"], "Я изучаю китайский.", "Men xitoy tilini oʻrganaman."),
      W("gongzuo", "工作", "gōngzuò", "работать", "ishlamoq", "她在医院工作。", "tā zài yīyuàn gōngzuò.", ["她", "在", "医院", "工作", "。"], "Она работает в больнице.", "U kasalxonada ishlaydi."),
      W("shuijiao", "睡觉", null, "спать", "uxlamoq", "我十点睡觉。", "wǒ shí diǎn shuìjiào.", ["我", "十", "点", "睡觉", "。"], "Я ложусь спать в десять.", "Men soat oʻnda uxlayman."),
      W("he", "喝", "hē", "пить", "ichmoq", "我喝茶。", "wǒ hē chá.", ["我", "喝", "茶", "。"], "Я пью чай.", "Men choy ichaman."),
      W("chi", "吃", "chī", "есть", "yemoq", "我喝水。", "wǒ hē shuǐ.", ["我", "喝", "水", "。"], "Я ем рис.", "Men guruch yeyman."),
      W("kan", "看", "kàn", "смотреть, читать", "koʻrmoq", "我看书。", "wǒ kàn shū.", ["我", "看", "书", "。"], "Я читаю книгу.", "Men kitob oʻqiyman."),
      W("mai", "买", "mǎi", "покупать", "sotib olmoq", "我买水果。", "wǒ mǎi shuǐguǒ.", null, "Я покупаю фрукты.", "Men meva sotib olaman."),
    ],
  };
}
