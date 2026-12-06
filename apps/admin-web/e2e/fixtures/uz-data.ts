/**
 * Sprint 11 «Узбекский язык» fixtures of the mock admin-bff (INTERNAL_API §3.1–§3.4, §12): the language uz (Latn, no
 * voice yet — К7: the owner turns «server» on in «Языки» after the model is warmed up), the pair ru-uz (teens and adults,
 * content locales RU only — К5, course uz-core, published), the course uz-core with a module and a skill, a lesson
 * draft, a word set draft and a scenario draft with typical problems of a methodist: ASCII apostrophes (yo'q, o'g'il), a
 * sentence in Uzbek Cyrillic, a UZ translation left in a learner text (LOCALE_NOT_ALLOWED), an English voice of a
 * character, an example without its word; and one ʼ after o (moʼjiza — an exception, no warning) next to a dubious
 * «toʼg'ri». Texts follow the seed format (services/catalog/migrations/seed/uz): `Localized` — `{ru: "…", uz: ""}`.
 */
import type { PairCard } from "@tilhero/contracts/admin";
import type { CoursePayload, Language, LessonPayload, ModulePayload, ScenarioPayload, SkillPayload, WordSetPayload, WordSetWord } from "@tilhero/contracts/content";

/** A learner text of ru-uz: RU only (К5). */
const R = (ru: string) => ({ ru, uz: "" });

export const uzLanguage = (): Language => ({
  code: "uz",
  name: { ru: "Узбекский", uz: "Oʻzbek tili", en: "Uzbek" },
  script: "Latn",
  variants: ["uz-UZ"],
  asr: null,
  tts: null,
  limitations: "Озвучка — после выбора модели; проверки произношения нет",
  status: "active",
});

export const uzPair = (): PairCard => ({
  pair_id: "ru-uz",
  source: "ru",
  target: "uz",
  explanation_locales: ["ru"],
  ui_locales: ["ru"],
  title: { ru: "Узбекский (объяснения на русском)", uz: "Oʻzbek tili (rus tilida tushuntirish)" },
  status: "published",
  release_at: null,
  course_id: "uz-core",
  audiences: ["teens", "adults"],
  readiness: { skills: 1, lessons_published: 66, scenarios_published: 66, rubrics_published: 2, media_published: 0, diagnostic_test: "dx-uz-adult@1", locales_checked_pct: 100 },
  learners: 12,
});

export const uzCourse: CoursePayload = {
  course_id: "uz-core",
  pair_id: "ru-uz",
  title: R("Узбекский: с нуля до B1"),
  description: R("Алфавит и звуки, короткие уроки и живые диалоги — от первых слов до B1."),
  level_start: "A0",
  level_end: "B1",
  module_ids: ["uz-m0-alifbo"],
};

export const uzModule: ModulePayload = { module_id: "uz-m0-alifbo", course_id: "uz-core", title: R("Alifbo va tovushlar — алфавит и звуки"), goal: R("Буквы и звуки, которых нет в русском, первые слова"), theme: "small_talk", lesson_ids: ["uz-l-a0-01-salom"] };

export const uzSkill: SkillPayload = {
  skill_id: "uz.a0.function.greet",
  course_id: "uz-core",
  area: "function",
  title: R("Приветствие"),
  description: R("Поздороваться, поблагодарить, ответить «да» и «нет»"),
  level: "A0",
  prerequisites: [],
  rubric_id: null,
  diagnostic_tags: ["uz.greet"],
};

const stages = (): LessonPayload["stages"] =>
  (["retrieval", "explanation", "roleplay", "assessment", "summary"] as const).map((type, i) => ({
    type,
    minutes: [2, 4, 4, 3, 2][i]!,
    instructions: R(
      [
        "Вспомните, как здороваются по-русски",
        "Salom — «привет», assalomu alaykum — вежливо. oʻ — звук между «о» и «у»: yoʻq «нет». Ударение — на последний слог.",
        "Поздоровайтесь с соседкой",
        "Пять коротких заданий",
        "Повторите главные слова",
      ][i]!,
    ),
  }));

/** A0 lesson draft: «yo'q» and its example with an ASCII apostrophe, an example in Uzbek Cyrillic, the UZ goal left in
 *  (LOCALE_NOT_ALLOWED), a typed gap whose answer has an ASCII apostrophe. */
export function uzLessonDraft(): LessonPayload {
  return {
    lesson_id: "uz-l-a0-01-salom",
    course_id: "uz-core",
    module_id: "uz-m0-alifbo",
    title: R("Salom! Первые слова"),
    goal: { ru: "Поздороваться, поблагодарить, ответить «да» и «нет»", uz: "Salomlashish va rahmat aytish" },
    level: "A0",
    kind: "core",
    audience: ["teens", "adults"],
    goals: ["daily"],
    topics: ["small_talk"],
    primary_skill_id: "uz.a0.function.greet",
    secondary_skill_ids: [],
    prerequisite_skill_ids: [],
    duration_min: 15,
    stages: stages(),
    key_words: [
      { en: "salom", gloss: R("привет, здравствуйте"), example_en: "Salom, Dilnoza!" },
      { en: "rahmat", gloss: R("спасибо"), example_en: "Katta rahmat!" },
      { en: "ha", gloss: R("да"), example_en: "Ha, men Azizman." },
      { en: "yo'q", gloss: R("нет"), example_en: "Yo'q, rahmat." },
      { en: "kechirasiz", gloss: R("извините"), example_en: "Kechirasiz, ismingiz nima?" },
      { en: "iltimos", gloss: R("пожалуйста"), example_en: "Choy, iltimos." },
    ],
    examples: [
      { en: "Assalomu alaykum! Mening ismim Aziz.", gloss: R("Здравствуйте! Меня зовут Азиз.") },
      { en: "Исмингиз нима?", gloss: R("Как вас зовут?") },
      { en: "Rahmat, yaxshi. Bu moʼjiza!", gloss: R("Спасибо, хорошо. Это чудо!") },
    ],
    scenario_id: "uz-sc-a0-01-salom",
    rubric_id: "r-lesson-core",
    control_items: [
      { item_id: "uz-c1", type: "single_choice", skill_id: "uz.a0.function.greet", instruction: R("Выберите ответ на приветствие"), prompt_en: "Dilnoza: Salom!", options: ["Salom!", "Xayr!"], answer: 0 },
      { item_id: "uz-c2", type: "translate_choice", skill_id: "uz.a0.function.greet", instruction: R("Как сказать «спасибо»?"), prompt_en: "Aziz: …!", options: ["Rahmat", "Iltimos"], answer: 0 },
      { item_id: "uz-c3", type: "order_words", skill_id: "uz.a0.function.greet", instruction: R("Соберите фразу"), prompt_en: "Dilnoza: Ismingiz nima?", options: ["Aziz.", "ismim", "Mening"], answer: ["Mening", "ismim", "Aziz."] },
      { item_id: "uz-c4", type: "gap_fill", skill_id: "uz.a0.function.greet", instruction: R("Вставьте слово «нет»"), prompt_en: "___, rahmat.", options: [], answer: ["yo'q"] },
    ],
    hints: [R("oʻ пишется с ʻ: yoʻq")],
  };
}

const W = (word_id: string, en: string, ru: string, example_en: string, exRu: string, forms: string[] = [], uz = ""): WordSetWord => ({
  word_id,
  en,
  part_of_speech: "noun",
  forms,
  gloss: { ru, uz },
  example_en,
  example_gloss: R(exRu),
});

/** A1 family — a draft of 8 words: «bobo» with an ASCII apostrophe in its example, «qiz» with an example without it,
 *  a UZ translation left in «opa» (LOCALE_NOT_ALLOWED); oʻgʻil → oʻgʻli and singil → singlim are found by the rules. */
export function uzWordSetDraft(): WordSetPayload {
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
    words: [
      W("ota", "ota", "отец", "Otam shifokor.", "Мой отец — врач."),
      W("ona", "ona", "мать", "Onam uyda.", "Мама дома."),
      W("aka", "aka", "старший брат", "Akamning mashinasi bor.", "У моего старшего брата есть машина."),
      W("opa", "opa", "старшая сестра", "Opam talaba.", "Моя старшая сестра — студентка.", [], "opa-singil"),
      W("singil", "singil", "младшая сестра", "Singlim kichkina.", "Моя младшая сестра маленькая."),
      W("ogil", "oʻgʻil", "сын", "Uning oʻgʻli maktabda.", "Его сын в школе."),
      W("qiz", "qiz", "дочь, девочка", "Ularning ikki farzandi bor.", "У них двое детей."),
      W("bobo", "bobo", "дедушка", "Bobom o'qituvchi edi.", "Мой дедушка был учителем."),
    ],
  };
}

/** The published version of the A0 scenario (voices uz-UZ / uz-UZ-m, the canon) — the lesson refers to it. */
export function uzScenarioPublished(): ScenarioPayload {
  const p = uzScenarioDraft();
  p.characters[1]!.voice = "uz-UZ-m";
  p.nodes.how!.transitions[0]!.examples_en = ["Yaxshi, rahmat. Oʻzingiz-chi?"];
  return p;
}

/** A0 scenario draft of the pair ru-uz: Aziz with an English voice, a line with «O'zingiz» (ASCII), RU glosses. */
export function uzScenarioDraft(): ScenarioPayload {
  const end = (summary: string) => ({ outcome: "success" as const, summary: R(summary) });
  return {
    scenario_id: "uz-sc-a0-01-salom",
    pair_id: "ru-uz",
    title: R("Знакомство с соседкой"),
    task: R("Поздоровайтесь с соседкой и представьтесь"),
    goals: ["daily"],
    topics: ["small_talk"],
    level: "A0",
    difficulty: 1,
    audience: ["teens", "adults"],
    access: "free",
    characters: [
      { id: "dilnoza", name: "Dilnoza", role: R("Соседка"), voice: "uz-UZ" },
      { id: "aziz", name: "Aziz", role: R("Сосед"), voice: "en-US" },
    ],
    start_node: "start",
    nodes: {
      start: { speaker: "dilnoza", line_en: "Assalomu alaykum! Ismingiz nima?", gloss: R("Здравствуйте! Как вас зовут?"), hint: R("Назовите имя: Mening ismim …"), recovery_point: true, event: null, transitions: [{ intent: "greet", description: R("Здоровается и называет имя"), examples_en: ["Vaalaykum assalom! Mening ismim Aziz."], to: "how" }], end: null },
      how: { speaker: "dilnoza", line_en: "Tanishganimdan xursandman! Yaxshimisiz?", gloss: R("Рада знакомству! Как дела?"), hint: null, recovery_point: false, event: null, transitions: [{ intent: "answer", description: R("Отвечает, как дела"), examples_en: ["Yaxshi, rahmat. O'zingiz-chi?"], to: "tea" }], end: null },
      tea: { speaker: "dilnoza", line_en: "Choy ichasizmi?", gloss: R("Будете чай?"), hint: null, recovery_point: true, event: null, transitions: [{ intent: "confirm", description: R("Соглашается"), examples_en: ["Ha, iltimos."], to: "yes" }, { intent: "decline", description: R("Отказывается"), examples_en: ["Yoʻq, rahmat."], to: "no" }], end: null },
      yes: { speaker: "dilnoza", line_en: "Marhamat!", gloss: R("Пожалуйста!"), hint: null, recovery_point: false, event: null, transitions: [], end: end("Вы познакомились и выпили чаю") },
      no: { speaker: "aziz", line_en: "Rahmat, keyinroq.", gloss: R("Спасибо, позже."), hint: null, recovery_point: false, event: null, transitions: [], end: end("Вы познакомились с соседкой") },
    },
    completion: { criteria: R("Поздоровался, назвал имя, ответил на вопрос") },
    skill_ids: ["uz.a0.function.greet"],
    rubric_id: "r-scenario",
  };
}
