/**
 * Форматы учебного контента TilHero (спринт 3). ЕДИНСТВЕННЫЙ источник для catalog (pydantic-модели повторяют эти
 * интерфейсы 1:1, контрактный тест сверяет поля), сида контента (`services/catalog/seed/*.json`), admin-web и
 * telegram-bff. Тело каждой версии сущности контента — один из `*Payload` ниже.
 *
 * Общие правила:
 *  - Тексты для ученика — Localized {ru, uz}: оба непустые, без управляющих символов, UZ — латиница (oʻ, gʻ — U+02BB).
 *  - Учебный язык (EN) — поля `*_en`, без перевода.
 *  - Идентификаторы: [a-z0-9][a-z0-9._-]{1,63} (нижний регистр), стабильны между версиями.
 *  - Уровни — CEFR-подобные полосы A0 (нулевой), A1, A2, B1, B2. Это внутренняя шкала курса, не сертификат CEFR.
 *  - Аудитория — `audience`: kids (6–13), teens (14–17), adults (18+); пусто запрещено.
 *  - Спринт 10 (китайский, К1): поля `en` / `*_en` — «текст на изучаемом языке курса» (для пары ru-zh — упрощённые
 *    иероглифы); рядом необязательные `pinyin` / `*_pinyin` и разбиение на слова `tokens` / `*_tokens` (обязательны для
 *    курса с целевым языком zh, проверки — catalog INTERNAL_API §1.3). Все поля спринта 10 необязательны: в теле
 *    английского контента их нет (catalog не записывает пустые), старые клиенты работают без изменений.
 *  - Спринт 11 (узбекский, К1, К5; раздел «Спринт 11» в конце файла): для пары ru-uz поля `en` / `*_en` — узбекская
 *    латиница в каноне апострофов (oʻ, gʻ — U+02BB, тутук — U+02BC; правила — ./uz.ts), новых полей нет; тексты
 *    ученику (Localized) в контенте пары — только по `LanguagePair.ui_locales` (ru-uz — `uz: ""`).
 */

export interface Localized {
  ru: string;
  uz: string;
}

export type Band = "A0" | "A1" | "A2" | "B1" | "B2";
export const BANDS: readonly Band[] = ["A0", "A1", "A2", "B1", "B2"];
export type AudienceSegment = "kids" | "teens" | "adults";
/** Цели онбординга (learning-plan, bff.ts Goal). */
export type GoalCode = "work" | "career" | "travel" | "daily" | "study" | "exam";
/** Темы онбординга (learning-plan directory TOPICS). */
export type TopicCode =
  | "small_talk" | "travel" | "food" | "shopping" | "work" | "interview" | "study" | "health" | "home" | "hobbies"
  | "movies" | "tech";

export type ContentKind =
  | "course" | "skill" | "module" | "lesson" | "rubric" | "scenario" | "media_asset" | "media_exercise"
  | "reading" // спринт 5
  | "word_set"; // спринт 9

/** Статус версии. suspended — только media_asset (права истекли/отозваны). */
export type VersionStatus = "draft" | "in_review" | "approved" | "published" | "suspended" | "archived";
/** Проверка локализации по языку интерфейса. */
export type LocaleCheck = "missing" | "draft" | "checked";

// ---------------------------------------------------------------------------------------------------------------------
// Языки и пары (ADM-LANG-01/02, APP-LANG-01/02) — не версии контента, отдельный справочник catalog (lang.manage)
// ---------------------------------------------------------------------------------------------------------------------

export interface Language {
  code: string; // BCP 47: en, ru, uz, kk
  name: { ru: string; uz: string; en: string };
  script: "Latn" | "Cyrl" | "Hans"; // Hans — спринт 10 (zh)
  variants: string[]; // en-GB, en-US
  asr: { provider: string; model: string } | null;
  tts: { provider: string; voices: string[] } | null;
  limitations: string | null;
  status: "active" | "planned";
}

export type PairStatus = "planned" | "development" | "review" | "pilot" | "published" | "archived";

export interface LanguagePair {
  pair_id: string; // ru-en
  source: string; // язык объяснений и методики
  target: string; // изучаемый
  explanation_locales: string[]; // ["ru"]
  /** спринт 11 (К5, INTERNAL_API §0): локали ТЕКСТОВ КОНТЕНТА курса пары (переводы, объяснения, инструкции заданий),
   *  а не языки интерфейса Mini App (имя историческое): ru-en, ru-zh — ["ru", "uz"], ru-uz — ["ru"]. Текст в локали вне
   *  списка — LOCALE_NOT_ALLOWED; у пары с курсом список не меняется (422 PAIR_INVALID {field: "ui_locales"}). */
  ui_locales: string[]; // ["ru", "uz"]
  title: Localized; // «Английский (объяснения на русском)»
  status: PairStatus;
  release_at: string | null;
  course_id: string | null;
  /** спринт 10: кому доступна пара (ru-zh — teens, adults); null или нет поля — всем */
  audiences?: AudienceSegment[] | null;
}

// ---------------------------------------------------------------------------------------------------------------------
// Курс, навыки, модули, уроки (ADM-CONT-01/02, APP-PLAN-01/02)
// ---------------------------------------------------------------------------------------------------------------------

export interface CoursePayload {
  course_id: string; // en-core
  pair_id: string; // ru-en
  title: Localized;
  description: Localized;
  level_start: Band;
  level_end: Band;
  /** порядок модулей */
  module_ids: string[];
  /** спринт 10: подписи полос уровня для ученика (zh-core: A0 «Пиньинь и тоны», A1 «HSK 1» …); null — коды полос */
  level_labels?: CourseLevelLabels | null;
}

export type SkillArea = "vocabulary" | "grammar" | "reading" | "listening" | "speaking" | "writing" | "function";

export interface SkillPayload {
  skill_id: string; // en.func.greet, en.gram.present-simple
  course_id: string;
  area: SkillArea;
  title: Localized;
  description: Localized;
  level: Band;
  /** предпосылки — skill_id этого курса; без циклов (проверка при публикации) */
  prerequisites: string[];
  rubric_id: string | null;
  /** теги заданий диагностики, которые свидетельствуют об этом навыке (diagnostics items[].tags) */
  diagnostic_tags: string[];
}

export interface ModulePayload {
  module_id: string;
  course_id: string;
  title: Localized;
  goal: Localized;
  theme: TopicCode;
  /** порядок уроков модуля */
  lesson_ids: string[];
}

export type LessonStageType = "retrieval" | "explanation" | "roleplay" | "assessment" | "summary";

export interface LessonStage {
  type: LessonStageType;
  minutes: number; // 1..10; сумма = duration_min
  instructions: Localized;
}

/** Спринт 11 (uz): своих форм у ключевого слова урока нет — формы (чередования основы: oʻgʻil → oʻgʻli, yurak →
 *  yuragi) берутся из `forms` того же слова (по uz_key) в наборах слов курса (WordSetWord.forms): ими пользуются
 *  проверка «слово в примере» EXAMPLE_NO_WORD (К3, INTERNAL_API §3.4) и словарь курса. */
export interface KeyWord {
  en: string; // слово или фраза ≤ 60
  gloss: Localized;
  example_en: string; // ≤ 160; uz — содержит слово с учётом аффиксов и forms слова из наборов курса
  pinyin?: string | null; // спринт 10 (zh)
  example_pinyin?: string | null; // спринт 10 (zh)
  example_tokens?: string[] | null; // спринт 10 (zh): разбиение примера, ≤ 30
}

export interface Example {
  en: string; // ≤ 200
  gloss: Localized;
  pinyin?: string | null; // спринт 10 (zh)
  tokens?: string[] | null; // спринт 10 (zh): разбиение на слова, ≤ 30
}

export type ControlItemType = "single_choice" | "gap_fill" | "order_words" | "translate_choice";

/** Контрольное задание урока (без подсказок). answer: single_choice/translate_choice — индекс в options;
 *  gap_fill — допустимые ответы (сравнение без регистра и концевой пунктуации); order_words — правильный порядок слов. */
export interface ControlItem {
  item_id: string;
  type: ControlItemType;
  skill_id: string;
  instruction: Localized;
  prompt_en: string;
  options: string[]; // для gap_fill/order_words — пусто или слова для порядка
  answer: number | string[];
  prompt_pinyin?: string | null; // спринт 10 (zh)
  options_pinyin?: string[] | null; // спринт 10 (zh): по одному на вариант
}

export interface LessonPayload {
  lesson_id: string; // l-a1-01-greetings
  course_id: string;
  module_id: string;
  title: Localized;
  /** коммуникативная задача урока («Представиться и спросить имя») */
  goal: Localized;
  level: Band;
  kind: "core" | "optional";
  audience: AudienceSegment[];
  goals: GoalCode[];
  topics: TopicCode[];
  primary_skill_id: string;
  secondary_skill_ids: string[]; // ≤ 3
  prerequisite_skill_ids: string[];
  duration_min: 10 | 15 | 20 | 30;
  stages: LessonStage[]; // все 5 типов по одному, в порядке retrieval → summary
  key_words: KeyWord[]; // 4..12
  examples: Example[]; // 2..8
  scenario_id: string | null;
  rubric_id: string;
  control_items: ControlItem[]; // ≥ 3 — без них публикация запрещена (ADM-CONT-01)
  hints: Localized[]; // ≤ 5
}

// ---------------------------------------------------------------------------------------------------------------------
// Рубрики (ADM-CONT-03)
// ---------------------------------------------------------------------------------------------------------------------

export interface RubricCriterion {
  code: "task" | "vocabulary" | "grammar" | "independence" | "pronunciation" | "fluency" | "comprehension";
  title: Localized;
  weight: number; // 0 < w ≤ 1, сумма весов = 1
  /** баллы 0..3 по возрастанию, все четыре */
  bands: Array<{ score: 0 | 1 | 2 | 3; descriptor: Localized }>;
}

export interface RubricPayload {
  rubric_id: string;
  title: Localized;
  applies_to: Array<"lesson" | "scenario" | "media_exercise">;
  criteria: RubricCriterion[]; // ≥ 2
  pass_rule: { min_weighted: number; min_per_criterion: 0 | 1 | 2 }; // min_weighted 0..3
}

// ---------------------------------------------------------------------------------------------------------------------
// Сценарии разговоров (ADM-CONT-04, APP-PLAN-04)
// ---------------------------------------------------------------------------------------------------------------------

export interface ScenarioCharacter {
  id: string;
  name: string; // имя персонажа (EN)
  role: Localized; // «Администратор гостиницы»
  voice: Voice; // спринт 10: + zh-CN, zh-CN-m (голос языка пары сценария); спринт 11: + uz-UZ, uz-UZ-m
}

export interface ScenarioTransition {
  /** код намерения ученика: greet, ask_price, confirm, decline, clarify, other… */
  intent: string;
  description: Localized; // что должен сделать ученик
  examples_en: string[]; // 1..4 образца реплик ученика
  to: string; // node_id
  examples_pinyin?: string[] | null; // спринт 10 (zh): по одному на образец
}

export interface ScenarioNode {
  speaker: string; // characters[].id
  line_en: string; // реплика персонажа ≤ 240
  gloss: Localized;
  hint: Localized | null;
  /** с этого узла урок можно продолжить после паузы (APP-LESS-08) */
  recovery_point: boolean;
  event: string | null; // сюжетное событие (`price_changed`, `room_unavailable`)
  transitions: ScenarioTransition[]; // пусто только у конечного узла
  end: { outcome: "success" | "alt_success" | "fail"; summary: Localized } | null;
  line_pinyin?: string | null; // спринт 10 (zh)
}

export interface ScenarioPayload {
  scenario_id: string; // sc-travel-hotel-checkin
  title: Localized;
  /** задача ученика в сценарии */
  task: Localized;
  goals: GoalCode[];
  topics: TopicCode[];
  level: Band;
  difficulty: 1 | 2 | 3 | 4 | 5;
  audience: AudienceSegment[];
  access: "free"; // premium — спринт 8
  characters: ScenarioCharacter[]; // ≥ 1
  start_node: string;
  nodes: Record<string, ScenarioNode>; // 5..30 узлов
  completion: { criteria: Localized };
  skill_ids: string[];
  rubric_id: string;
  /** спринт 10: языковая пара сценария (ru-zh); null или нет поля — ru-en */
  pair_id?: string | null;
}

/** Результат тестового прогона сценария (catalog, AT-28). Публикация — только при ok=true. */
export interface ScenarioTestRun {
  ok: boolean;
  checked_at: string;
  issues: Array<{
    code:
      | "START_MISSING" | "UNKNOWN_NODE" | "UNREACHABLE_NODE" | "DEAD_END" | "NO_SUCCESS_END" | "TRAP"
      | "UNKNOWN_SPEAKER" | "NO_RECOVERY_POINT" | "RECOVERY_CANNOT_FINISH" | "TOO_MANY_NODES";
    node_id: string | null;
    detail: string;
  }>;
  stats: { nodes: number; ends: { success: number; alt_success: number; fail: number }; max_depth: number; paths_to_success: number };
}

// ---------------------------------------------------------------------------------------------------------------------
// Медиа с правами (ADM-MEDIA-01…03, APP-MEDIA-01)
// ---------------------------------------------------------------------------------------------------------------------

export type MediaType = "song" | "movie" | "interview" | "dialogue" | "own_scene";
/** platform_embed и licensed закрыты флагом media.external_sources (до решения владельца и юриста). */
export type MediaOrigin = "own_recording" | "public_domain" | "open_license" | "licensed" | "platform_embed";
export type MediaUse = "listen" | "show_transcript" | "exercises" | "dictionary" | "translation";

export interface MediaRights {
  owner: string; // правообладатель («TilHero» для своих)
  license_type: "own" | "cc0" | "cc_by" | "cc_by_sa" | "public_domain" | "contract";
  license_ref: string | null; // ссылка или номер договора
  attribution: string | null; // обязательна для cc_by*, отображается ученику
  territories: string[]; // ISO 3166-1 alpha-2, должна быть UZ
  valid_from: string; // YYYY-MM-DD
  valid_to: string | null; // null — бессрочно
  allowed_uses: MediaUse[];
}

export interface TranscriptLine {
  t_start_ms: number;
  t_end_ms: number;
  speaker: string;
  text_en: string; // ≤ 240
  gloss: Localized;
}

export interface MediaPayload {
  asset_id: string; // m-own-coffee-order
  type: MediaType;
  origin: MediaOrigin;
  title: Localized;
  original_title: string | null;
  language: string; // en
  level: Band;
  topics: TopicCode[];
  skill_ids: string[];
  audience: AudienceSegment[];
  duration_s: number; // 5..90
  transcript: TranscriptLine[]; // ≥ 1, по возрастанию времени, без перекрытий, в пределах duration
  phrases: Array<{ en: string; gloss: Localized; t_ms: number }>; // для словаря (спринт 5)
  /** id файла аудио в catalog (загрузка в админке); null — озвучка синтезом речи устройства */
  audio_blob_id: string | null;
  embed: { provider: "youtube"; video_id: string; start_s: number; end_s: number } | null;
  rights: MediaRights;
}

export type MediaExerciseType = "comprehension" | "gap_fill" | "order_lines" | "phrase_meaning" | "shadowing" | "roleplay";

export interface MediaExercisePayload {
  exercise_id: string;
  asset_id: string;
  type: MediaExerciseType;
  skill_id: string;
  level: Band;
  instruction: Localized;
  /** comprehension/phrase_meaning: вопрос и варианты (answer — индекс); gap_fill: строка с ___ и допустимые ответы;
   *  order_lines: реплики из транскрипта (answer — правильный порядок индексов); shadowing: line_index;
   *  roleplay: цель на Localized в instruction, answer — null */
  prompt_en: string | null;
  options: string[];
  answer: number | number[] | string[] | null;
  line_index: number | null;
  rubric_id: string | null;
}

/** Заявка ученика на песню или фильм (APP-MEDIA-04, ADM-MEDIA-04). Ничего не скачивается автоматически. */
export type MediaRequestStatus = "new" | "in_review" | "authored_alternative" | "licensed" | "rejected" | "duplicate";

// ---------------------------------------------------------------------------------------------------------------------
// Спринт 5 — тексты для чтения (APP-MEM, «Чтение» в практике) и словарь курса
// ---------------------------------------------------------------------------------------------------------------------

/** Предложение текста. s_id стабилен между версиями ([a-z0-9]{1,8}, уникален в тексте). */
export interface ReadingSentence {
  s_id: string;
  text_en: string; // ≤ 30 слов, ≤ 240 знаков
  gloss: Localized; // перевод предложения
}

export interface ReadingParagraph {
  p_id: string;
  sentences: ReadingSentence[]; // 1..8
}

/** Вопрос на понимание (закрытый). single_choice/true_false — answer: индекс в options (true_false: ["True", "False"]);
 *  gap_fill — допустимые ответы (сравнение без регистра и концевой пунктуации). */
export type ReadingQuestionType = "single_choice" | "true_false" | "gap_fill";

export interface ReadingQuestion {
  question_id: string;
  type: ReadingQuestionType;
  instruction: Localized;
  prompt_en: string; // ≤ 200
  options: string[]; // single_choice 3..4, true_false 2, gap_fill — пусто
  answer: number | string[];
}

/** Статья глоссария текста: слово или выражение, подсвечивается в тексте; перевод по тапу берётся отсюда
 *  (через словарь курса — статьи source=course строятся при публикации). */
export interface ReadingGlossaryItem {
  en: string; // ≤ 60, встречается в тексте (без учёта регистра, по границам слов)
  gloss: Localized; // ≤ 80
  note: Localized | null; // ≤ 160 — пояснение («фразовый глагол», «вежливая форма»)
}

export interface ReadingPayload {
  reading_id: string; // r-a1-coffee-shop
  title: Localized;
  level: Band;
  audience: AudienceSegment[]; // kids — только [kids]
  topics: TopicCode[];
  skill_ids: string[]; // ≤ 3, обычно навык reading уровня
  paragraphs: ReadingParagraph[]; // 1..8; всего 60..250 слов
  glossary: ReadingGlossaryItem[]; // 3..20
  questions: ReadingQuestion[]; // 3..8
  /** озвучка — серверный синтез (tts) по предложениям */
  voice: "en-GB" | "en-US";
  est_minutes: number; // 3..15
}

/** Словарь курса (catalog glossary_entries). Не версия контента: правка действует сразу, история — glossary_history.
 *  source: course — из ключевых слов уроков, фраз медиа и глоссариев текстов (правятся через версию контента, в словаре —
 *  только override); methodist — статья методиста; ai — перевод teaching_coach (gloss_word) для слова из контента,
 *  которого нет в словаре: выдаётся ученикам с пометкой, пока методист не решит (approve/correct/reject). */
export type GlossarySource = "course" | "methodist" | "ai";
export type GlossaryReviewStatus = "not_required" | "pending" | "approved" | "rejected";
export type PartOfSpeech =
  | "noun" | "verb" | "adjective" | "adverb" | "pronoun" | "preposition" | "conjunction" | "interjection"
  | "determiner" | "phrase" | "other";

export interface GlossaryRef {
  kind: "lesson" | "media_asset" | "reading" | "scenario" | "word_set"; // word_set — спринт 9
  key: string;
  version: number;
}

export interface GlossaryEntry {
  entry_id: string;
  pair_id: string;
  lemma: string; // ≤ 60
  /** нормализованные формы (нижний регистр, апостроф ', без концевой пунктуации), уникальны в паре среди действующих;
   *  спринт 11: у пары с изучаемым uz — ключ uz_key (./uz.ts: канон апострофов по позиции, ʻ и ʼ — не ') */
  forms: string[]; // 1..8
  part_of_speech: PartOfSpeech | null;
  gloss: Localized; // действующий перевод (с учётом override)
  example_en: string | null;
  source: GlossarySource;
  review_status: GlossaryReviewStatus;
  /** ai: уверенность модели; < 0.5 — ученикам не выдаётся */
  confidence: number | null;
  agent_version: string | null; // "teaching_coach@2"
  refs: GlossaryRef[]; // ≤ 50
  /** правка методиста поверх статьи course */
  override: { gloss: Localized; example_en: string | null; by: string; at: string } | null;
  /** исправлено методистом при модерации ИИ (review_status approved) */
  corrected: boolean;
  archived_at: string | null;
  updated_by: string | null;
  updated_at: string;
  /** спринт 10: пиньинь леммы (статьи пары с изучаемым zh — из контента); у английских статей — null */
  pinyin?: string | null;
}

// ---------------------------------------------------------------------------------------------------------------------
// Спринт 9 — наборы слов (раздел «Слова» в «Словаре», К10–К11): вид контента word_set — версии, проверка, публикация,
// архив и откат как у остального контента (/admin/v1/content/word_set/…, права content.*, без блока прав медиа).
// Опубликованный набор — источник статей словаря курса (GlossaryRef kind word_set; формы статьи — en и forms слова).
// ---------------------------------------------------------------------------------------------------------------------

/** pos — часть речи (глаголы, прилагательные…), topic — тема (еда, семья…). */
export type WordSetCategory = "pos" | "topic";
/** Темы наборов слов сверх TopicCode онбординга. */
export type WordTopicExtra = "numbers" | "colors" | "family" | "body" | "clothes" | "house" | "city" | "weather"
  | "time" | "feelings" | "sport" | "school";
/** Код иконки набора — фиксированный список, рисует Mini App (travel, health, shopping, school — запас). */
export type WordSetIcon =
  | "verb" | "irregular" | "adjective" | "preposition" | "adverb" | "pronoun" | "numbers" | "colors" | "family"
  | "body" | "clothes" | "food" | "house" | "weather" | "time" | "feelings" | "city" | "work" | "sport"
  | "travel" | "health" | "shopping" | "school";

export interface WordSetWord {
  /** уникален в наборе, стабилен между версиями (ключ карточки memory: {kind: word_set, key: set_id, word_id}) */
  word_id: string;
  en: string; // ≤ 60, слово или устойчивое сочетание
  part_of_speech: PartOfSpeech; // в наборе category pos — как у набора
  /** ≤ 4; неправильные глаголы — [V2, V3] (в наборе icon irregular — обязательно); иначе []; спринт 11, uz — только
   *  реальные формы с изменением основы (oʻgʻil → oʻgʻli, yurak → yuragi) */
  forms: string[];
  gloss: Localized; // ≤ 80
  /** ≤ 160, содержит en или одну из forms (без учёта регистра, по границе слова); спринт 11, uz — с учётом аффиксов
   *  (contains_word ./uz.ts: kitob → kitoblarim, oʻgʻil → oʻgʻlim) */
  example_en: string;
  example_gloss: Localized; // ≤ 200
  pinyin?: string | null; // спринт 10 (zh)
  example_pinyin?: string | null; // спринт 10 (zh)
  example_tokens?: string[] | null; // спринт 10 (zh): разбиение примера, ≤ 30
}

export interface WordSetPayload {
  set_id: string; // ws-verbs-a0, ws-topic-food-a0
  course_id: string;
  title: Localized; // ≤ 40
  description: Localized; // ≤ 160
  category: WordSetCategory;
  part_of_speech: PartOfSpeech | null; // обязателен при category pos, иначе null
  topic: TopicCode | WordTopicExtra | null; // обязателен при category topic, иначе null
  level: Band;
  /** детям (kids) — без тем стоп-списка (work, interview) */
  audience: AudienceSegment[];
  icon: WordSetIcon;
  order: number; // порядок внутри категории и уровня (0..999)
  words: WordSetWord[]; // 8..30
}

/** GET /internal/v1/word-sets?course_id=&audience= → {items: WordSetSummary[]} — опубликованные наборы без слов
 *  (порядок: категория pos → topic, уровень, order, set_id); ETag — по версиям наборов (If-None-Match → 304). */
export interface WordSetSummary {
  set_id: string;
  version: number;
  title: Localized;
  description: Localized;
  category: WordSetCategory;
  part_of_speech: PartOfSpeech | null;
  topic: TopicCode | WordTopicExtra | null;
  level: Band;
  audience: AudienceSegment[];
  icon: WordSetIcon;
  order: number;
  words_count: number;
}

/** GET /internal/v1/word-sets/{set_id}?audience= → опубликованная версия набора; снят с публикации, нет ключа или
 *  недетский набор для kids — 404 WORD_SET_NOT_FOUND. ETag = «версия.payload_hash». */
export interface PublishedWordSet {
  set_id: string;
  version: number;
  payload: WordSetPayload;
}

// ---------------------------------------------------------------------------------------------------------------------
// Спринт 10 — китайский язык (пара ru-zh, курс zh-core, HSK 1–3; INTERNAL_API спринта 10 §1). Поля `en` / `*_en` —
// текст на изучаемом языке (К1): у курса с целевым языком zh — упрощённые иероглифы; пиньинь — авторский, тоновыми
// знаками (К3); `tokens` — слова предложения в порядке текста, знаки препинания — отдельными элементами,
// `tokens.join("")` = текст без пробелов (К2). Чтение и медиа — только английский (без изменений).
// ---------------------------------------------------------------------------------------------------------------------

/** Голос озвучки: английский en-GB / en-US; китайский zh-CN (женский) / zh-CN-m (мужской) — Kokoro в tts (К12);
 *  спринт 11 (раздел «Спринт 11»): узбекский uz-UZ / uz-UZ-m (UzVoice). */
export type Voice = "en-GB" | "en-US" | "zh-CN" | "zh-CN-m" | "uz-UZ" | "uz-UZ-m";

/** Подписи полос уровня курса (К4): уровни — те же полосы A0–B2, ученику показывается подпись («HSK 1» вместо A1). */
export interface CourseLevelLabels {
  A0?: Localized | null;
  A1?: Localized | null;
  A2?: Localized | null;
  B1?: Localized | null;
  B2?: Localized | null;
}

// ---------------------------------------------------------------------------------------------------------------------
// Спринт 11 — узбекский язык (язык uz, письменность Latn, пара ru-uz, курс uz-core A0–B1; docs/sprint11/INTERNAL_API.md
// §0, §3). Модель контента не меняется (К1): поля `en` / `*_en` (KeyWord.en/example_en, Example.en, ControlItem.
// prompt_en/options/answer, ScenarioNode.line_en, ScenarioTransition.examples_en, ScenarioCharacter.name,
// WordSetWord.en/forms/example_en, GlossaryEntry.lemma/forms/example_en) — узбекская латиница в каноне апострофов:
// oʻ, gʻ — U+02BB (ʻ), тутук белгиси — U+02BC (ʼ); без кириллицы; `pinyin` / `tokens` у uz нет. Правила текста —
// ./uz.ts (@tilhero/contracts/uz) и его зеркало tilhero_common.uz, общие тест-векторы — ../uz-text-cases.json.
//
// Локали контента (К5, §3.3): контент курса пары (курс, модуль, урок, навык, набор слов — по паре курса; сценарий —
// по pair_id; статьи словаря пары) проверяется по `LanguagePair.ui_locales`: у ru-uz — только RU, все Localized —
// `{ru: "…", uz: ""}` (перевод на узбекский выдавал бы ответ); текст в локали вне списка — LOCALE_NOT_ALLOWED;
// LOCALE_MISSING / LOCALE_SCRIPT / LOCALE_NOT_CHECKED, отметка проверки и locales_checked_pct — только по ui_locales;
// в locale_checks локаль вне пары — `checked` (ставит система). Рубрики (общие для курсов) и title самой пары —
// тексты интерфейса, остаются RU+UZ. Сценарий ru-uz: голоса персонажей — uz-UZ / uz-UZ-m (VOICE_MISMATCH иначе).
// Набор слов uz: `irregular` — CATEGORY_MISMATCH (как zh); счёт слов — по пробелам и дефисам (tez-tez — одно слово).
// ---------------------------------------------------------------------------------------------------------------------

/** Голос узбекского (поле Voice): uz-UZ — основной, uz-UZ-m — второй голос диалогов. У модели tts с одним диктором
 *  оба варианта звучат одним голосом (Уточнение 6) — контент от выбора модели не зависит. */
export type UzVoice = "uz-UZ" | "uz-UZ-m";

/** Голос пары (§0) = `languages[target].tts.provider`: server — серверная озвучка tts (шаги «на слух» в уроке и
 *  повторении, кнопка озвучки); device — только голос устройства; null — `tts` языка не задан (К7: шагов «на слух»
 *  нет, кнопка — только при голосе устройства). Рычаг включения озвучки uz — «Языки» в админке (Уточнение 4). */
export type PairVoice = "server" | "device" | null;

/** GET /internal/v1/pairs (catalog; читают lessons, memory, learning-plan, diagnostics, telegram-bff) →
 *  {items: PairDirectoryItem[]}. Спринт 11 (§3.6): + `voice` (необязательное: нет поля — английская пара `server`,
 *  остальные `null`); `ui_locales` — локали контента пары (справочник недоступен — для uz `["ru"]`, голос null). */
export interface PairDirectoryItem extends LanguagePair {
  voice?: PairVoice;
}
