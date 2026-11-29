# Спринт 9 — внутренние API и контракты

Дополняет INTERNAL_API спринтов 3–8. Источник истины форм — `packages/contracts/src/{content,bff,admin,events}.ts`
(поток 0 вносит формы ниже; исполнители реализуют их 1:1, контрактные тесты сверяют). Решения К1–К14 — PLAN.md.

## 0. Общее
- Новые маршруты ученика идут через telegram-bff (`/v1/...`) → сервис (`/internal/v1/...`, внутренний JWT EdDSA,
  claims ученика как в спринтах 4–8). Ошибки — `{code, message, details}`; новые коды перечислены у маршрутов.
- Аудитория: детский профиль видит только контент с `audience ∋ kids`, без свободного текста и ИИ.
- Ничего из нового не вызывает ИИ, кроме уже существующих «Ответить своими словами» и «Объясни проще» (К13).
- Новые события — `packages/contracts/src/events.ts` + схемы (`infra/scripts/gen_event_schemas.py`), outbox, как раньше.

## 1. catalog (8110)

### 1.1 Вид контента `word_set` (content.ts)
```ts
type WordSetCategory = "pos" | "topic";
interface WordSetWord {
  word_id: Id;                 // уникален в наборе, стабилен между версиями (ключ карточки memory)
  en: string;                  // ≤ 60, слово или устойчивое сочетание
  part_of_speech: PartOfSpeech;
  forms: string[];             // ≤ 4; неправильные глаголы — [V2, V3]; иначе []
  gloss: Localized;            // ru, uz ≤ 80
  example_en: string;          // ≤ 160, содержит en или одну из forms (без учёта регистра, по границе слова)
  example_gloss: Localized;    // ≤ 200
}
interface WordSetPayload {
  set_id: Id; course_id: Id;
  title: Localized;            // ≤ 40
  description: Localized;      // ≤ 160
  category: WordSetCategory;
  part_of_speech: PartOfSpeech | null;   // обязателен при category "pos"
  topic: TopicCode | WordTopicExtra | null; // обязателен при category "topic"
  level: Band;
  audience: AudienceSegment[];
  icon: WordSetIcon;           // код иконки из фиксированного списка (Mini App рисует сама)
  order: number;               // порядок внутри категории и уровня
  words: WordSetWord[];        // 8..30
}
type WordTopicExtra = "numbers" | "colors" | "family" | "body" | "clothes" | "house" | "city" | "weather"
  | "time" | "feelings" | "sport" | "school";
```
- Схема (`content.py`) и бизнес-правила (`domain/validation.py`): длины, 8–30 слов, уникальные `word_id` и `en` (без
  учёта регистра), пример содержит слово, `gloss` и `example_gloss` для ru и uz (uz может быть `draft`, как
  у остального контента), согласованность `category` ↔ `part_of_speech`/`topic`, детям нельзя тем из стоп-списка
  (как у сценариев). Коды ошибок — в стиле §1.2 спринта 3 (`WORDS_COUNT`, `WORD_DUPLICATE`, `EXAMPLE_NO_WORD`,
  `CATEGORY_MISMATCH`, …).
- Жизненный цикл — общий для контента: `/admin/v1/content/word_set/...` (черновик → проверка → отправка → ревью →
  публикация → архив/откат), права как у уроков (`content.*`). Блоки `rights` не нужны.
- Словарь курса (спринт 5, `domain/glossary.py`): опубликованные наборы — источник статей (`GlossaryRefKind`
  + `word_set`), чтобы перевод по тапу и карточки memory знали эти слова.
- События: публикация/архив — общее событие контента (как у других видов); memory и telegram-bff кешируют по нему.

### 1.2 Маршруты
- `GET /internal/v1/word-sets?course_id=&audience=` → `{items: WordSetSummary[]}` — опубликованные, без слов:
  `{set_id, version, title, description, category, part_of_speech, topic, level, audience, icon, order, words_count}`.
- `GET /internal/v1/word-sets/{set_id}` → `{set_id, version, payload: WordSetPayload}` — опубликованная версия;
  404 `WORD_SET_NOT_FOUND`. `GET /internal/v1/versions/word_set/{key}/{version}` — как у остальных видов.
- Снимок курса (`GET /internal/v1/courses/{id}/snapshot`) — без изменений формы; модуль `m0-start` первым в
  `module_ids` курса.
- `GET /internal/v1/content/course/{id}/tree` — поток T (админка).

### 1.3 Контент (поток A, миграция `0006_seed_a0_words`)
- Модуль `m0-start` «Первые шаги» / «Birinchi qadamlar», тема `small_talk`, 8 уроков A0, `audience` — все три
  сегмента: `l-a0-01-letters` (буквы и звуки, имя по буквам), `l-a0-02-numbers` (0–20), `l-a0-03-colors` (цвета
  и предметы, it's / this is), `l-a0-04-to-be` (I am / you are / he/she is), `l-a0-05-family`, `l-a0-06-food-like`
  (I like / I don't like), `l-a0-07-days-time` (дни недели, today, What time is it?), `l-a0-08-polite` (please,
  thank you, sorry, excuse me). Каждый: 6–10 ключевых слов, 4–6 примеров, ≥ 4 контрольных задания, сценарий на
  3–5 узлов (варианты ответа, детям подходит), этапы как у остальных уроков (формат частей собирает lessons, К1).
- Навыки A0 для модуля (vocabulary/grammar/function), без `diagnostic_tags`, если диагностика их не меряет;
  предпосылки `l-01-greetings` не меняются.
- 24 набора слов (К11) ≈ 450 слов; `set_id` вида `ws-verbs-a0`, `ws-topic-food-a1`, … Слова наборов уровня A0
  и тем «числа, цвета, семья, тело, одежда, еда, дом, погода, дни и время, чувства» — с `kids`.
- Сид — данные в JSON рядом с сидами спринта 3 (`migrations/seed/word_sets.json`, `migrations/seed/a0/*.json`),
  публикация системным актёром `system:seed`, как в `0003`.

## 2. lessons (8112)

### 2.1 Короткий формат урока (К1–К5)
- Формат фиксируется в плане сессии при старте: `plan.format = "micro"` для всех новых сессий урока (`kind lesson`);
  сессии, начатые до выкладки, — `classic`, доигрываются по-старому (R4).
- Части и единицы плана (порядок, минимумы, запасные варианты):
  1. **`words` «Слова»**: 0–2 задания повторения (правила retrieval спринта 4) → ключевые слова группами по 3–4
     (порядок урока): шаг `word_intro` (группа) → по одному учебному заданию на слово, типы по кругу
     `meaning_choice` (англ. → перевод, 4 варианта из переводов других слов урока), `en_choice` (перевод → англ.),
     `listen_choice` (озвучка → англ.) → после всех групп `match_pairs` (4–5 пар англ. ↔ перевод) → слова с ошибкой —
     ещё раз, один раз каждое → `part_done`.
  2. **`phrases` «Фразы»**: шаг `tip` — первые ≤ 2 предложения инструкции этапа explanation и 1–2 примера,
     «Объясни проще» (как explanation спринта 4) → по примерам урока (до 4) попеременно `assemble` (сборка фразы из
     слов, показан перевод) и `gap_fill` (пример с пропуском ключевого слова, 3–4 варианта из ключевых слов) →
     `meaning_choice` по одной фразе → `part_done`.
  3. **`dialogue` «Диалог и проверка»**: ролевая игра (как в спринте 4; нет сценария — пропуск) → контрольные
     задания без подсказок (graded later) → `open_answer` при ИИ и не ребёнке (как раньше) → `done` → finish.
- Минимумы: < 4 ключевых слов → `match_pairs` по всем, что есть (≥ 3), иначе шаг пропускается; нет примеров →
  часть `phrases` состоит из `tip` и `meaning_choice` по ключевым словам; оценка (assessment) — как раньше по
  контрольным заданиям, ролевой игре и открытому ответу; учебные задания частей 1–2 идут в запрос оценки списком
  `practice` (не влияют на зачёт, видны в карточке сессии).
- Правильность заданий частей 1–2 показывается сразу (`StepResult.feedback`), подсказка доступна (отмечается).
- Ролевая игра (К5): на уровнях урока A0–A1 и у детей первый узел — варианты (`free_text_allowed` остаётся по
  прежним правилам, но Mini App показывает свободный ответ кнопкой «Ответить своими словами»); удержание минут —
  как в спринте 8 (по факту ИИ-секунд).
- Минуты карточки: оценка по числу шагов (20 с — учебное задание, 30 с — знакомство, 40 с — сборка и реплика,
  30 с — контрольное задание), округление до минуты; `LessonCard.parts`.

### 2.2 Подстройка (К4)
Состояние в `sessions.state.adapt = {err: n, ok: n, easy: bool, requeue: [word_id], skipped: [step_ref]}`.
- 2 ошибки подряд в частях 1–2 → `easy = true`: в следующих заданиях 3 варианта вместо 4, сразу показан перевод-
  подсказка (`auto_hint`, не считается подсказкой ученика), слово с ошибкой — в `requeue` (повтор в конце части).
- `easy` выключается после 3 верных подряд.
- 5 верных подряд без подсказок → оставшиеся учебные задания текущей группы слов пропускаются (знакомство и пары —
  нет); пропуск отмечается в шагах (`result = skipped`, причина `mastered`).
- Карточка сессии в админке показывает лёгкий режим, пропуски и повторы.

### 2.3 «Слишком сложно» и отзыв о сложности (К7)
- `POST /internal/v1/sessions/{id}/too-hard {reason: "words"|"grammar"|"speed"|"other"|null}` (сессия ученика
  `lesson`, не завершена; идемпотентно по сессии) → `{lesson_level, easy_mode: true, suggested_band}`:
  включает лёгкий режим до конца сессии, ролевую игру — только варианты; `suggested_band` = ступень ниже уровня
  урока (A0 → A0). Событие `lesson.difficulty_reported.v1 {user_id, pair_id, session_id, lesson_id, lesson_level,
  source: "too_hard"|"summary", rating: "hard"|"ok"|"easy", at}`.
- `POST /internal/v1/sessions/{id}/difficulty {rating}` — только для завершённой сессии урока, один раз (повтор
  с тем же значением — тот же ответ, с другим — 409 `DIFFICULTY_ALREADY_SET`); событие то же с `source: summary`.
- Админка: счётчики по уроку (`/admin/v1/lessons/{lesson_id}/difficulty` → `{too_hard, hard, ok, easy, by_reason}`
  за период) — поток F через admin-bff.

### 2.4 «Проверить уровень» (К9)
- `POST /internal/v1/level-checks {band}` (Idempotency-Key) → сессия `kind level_check` (`level_band`): 10 заданий —
  контрольные задания опубликованных уроков `core` уровня `band` аудитории ученика, равномерно по урокам, seed
  сессии; < 6 доступных заданий → 409 `LEVEL_CHECK_NOT_AVAILABLE`. Попытка уровня — раз в 24 ч (по старту) →
  409 `LEVEL_CHECK_TOO_SOON {next_attempt_at}`. Другая незавершённая сессия → 409 `SESSION_ACTIVE` (как раньше).
- Шаги — `item` без подсказок (`graded_later`), проверка кодом по ключам (без assessment и ИИ). `POST …/finish` →
  `LevelCheckResult {band, correct, total, passed (≥ 80 %), mistakes: [{prompt_en, your_answer, correct_answer}],
  next_attempt_at}`; событие `lesson.level_check.completed.v1 {user_id, pair_id, session_id, band, correct, total,
  passed, finished_at}`. Минуты не считаются, удержаний нет.

### 2.5 Формы шагов (bff.ts)
```ts
type StepItemType = ControlItemType | "meaning_choice" | "en_choice" | "listen_choice" | "match_pairs" | "assemble";
interface StepItem {            // + к спринту 4
  speech_text: string | null;   // listen_choice: что озвучить (/v1/speech), иначе null
  pairs: { left: string[]; right: string[] } | null;  // match_pairs: англ. и переводы, перемешаны
  easy: boolean;                // лёгкий режим (меньше вариантов, перевод-подсказка)
  auto_hint: Localized | null;  // подсказка лёгкого режима
  practice: boolean;            // учебное задание: правильность сразу
}
type LessonStep = …спринт 4…
  | (StepBase & { type: "word_intro"; group: number; groups: number;
      words: Array<{ word_id: string; en: string; gloss: Localized; example_en: string; example_gloss: Localized | null;
                     speech_text: string }> })
  | (StepBase & { type: "tip"; text: Localized; examples: Array<{ en: string; gloss: Localized }>; can_simplify: boolean })
  | (StepBase & { type: "part_done"; part: LessonPart; part_index: number; parts_total: number;
      next_part: LessonPart | null; correct: number; total: number });
type LessonPart = "words" | "phrases" | "dialogue";
interface StepAnswer { …; pairs?: Array<[number, number]> }   // match_pairs: индексы left → right
interface LessonCard { …; format: "micro"; parts: Array<{ part: LessonPart; minutes: number }> }
interface LessonSessionView { …; format: "micro" | "classic"; part: { code: LessonPart; index: number; total: number } | null;
                              easy_mode: boolean; level_band: Band | null /* level_check */ }
```
- `part_done`: ответ `{}` — следующая часть; «Позже» — существующий `POST …/pause` (сессия продолжится со следующей
  части). Детский профиль — без изменений правил (варианты, без текста).

## 3. learning-plan (8103)

### 3.1 Рабочий уровень (К8)
- Таблица `working_levels (user_id, pair_id, band, source learner|too_hard|level_check|onboarding, set_at,
  ref)` + история `working_level_history`. Нет записи → как в спринтах 3–8 (по диагностике).
- Правило траектории: рабочий уровень задан → для `level_gap` и выбора старта используется он вместо полос
  диагностики во всех областях; уроки ниже рабочего уровня — `covered` («можно пропустить»), если не пройдены;
  урок, пройденный без зачёта, — «повторить», как раньше. «С нуля» в онбординге (самооценка `zero`) без диагностики
  → рабочий уровень A0 (`onboarding`), план начинается с `m0-start`.
- `PUT /internal/v1/plan/level {band, source: "learner"}` → `Trajectory` (новая ревизия, событие траектории).
- `POST /internal/v1/plan/level/lower {session_id, lesson_level}` (вызывает telegram-bff после too-hard; идемпотентно
  по `session_id`) → `{previous_band, band, changed}`: band = ступень ниже `lesson_level`, не ниже A0 и не выше
  текущего рабочего уровня; на A0 `changed = false`.
- Потребитель `lesson.level_check.completed.v1` (passed) → band засчитан (`covered_bands`), рабочий уровень =
  следующая ступень (не выше верхней ступени курса), source `level_check`. Не passed — ничего.
- Причины в объяснении плана (`ReasonCode` + `working_level_learner | working_level_lowered | level_checked`).

### 3.2 Дерево курса ученика (К12)
`GET /internal/v1/plan/course?pair_id=` → `CourseTree`:
```ts
interface CourseTree {
  pair_id: string; course_id: string;
  working_band: Band | null; working_source: "diagnostic" | "learner" | "too_hard" | "level_check" | "onboarding" | null;
  levels: Array<{ band: Band; covered: boolean; level_check: { available: boolean; next_attempt_at: string | null };
    modules: Array<{ module_id: string; title: Localized; lessons: Array<LessonCard & { status: LessonStatus }> }> }>;
}
type LessonStatus = "passed" | "repeat" | "next" | "in_plan" | "covered" | "new";
```
- Только уроки аудитории ученика; `level_check.next_attempt_at` — от lessons (кеш последнего события или вызов
  lessons `GET /internal/v1/level-checks/status?band=`).

## 4. memory (8115) — наборы слов (К10)
- Кеш наборов из catalog (по событию контента и по ETag). Прогресс — по карточкам ученика с источником
  `{kind: "word_set", key: set_id, word_id}` (дописывается в `sources` существующих карточек, дубль не создаётся).
- `GET /internal/v1/word-sets?category=&level=` → `{items: WordSetProgress[]}`:
  `WordSetSummary & {total, new, learning, known, due}` (known — карточки в review со стабильностью ≥ 21 дня или
  «Знаю это»).
- `GET /internal/v1/word-sets/{set_id}` → `WordSetDetail {summary + words: Array<WordSetWord & {card_id: string|null,
  status: "new"|"learning"|"known"|"due"}>}`; 404 `WORD_SET_NOT_FOUND` (снят с публикации — не виден, карточки
  остаются).
- `POST /internal/v1/word-sets/{set_id}/learn {batch: 5|10}` (Idempotency-Key) → `ReviewSession` (201; есть
  активная сессия повторения — 409 `REVIEW_ACTIVE {session_id}`): берутся первые `batch` слов набора без карточки
  (порядок набора), создаются карточки (`kind word`/`phrase`, перевод и пример из набора), сессия `mode learn`:
  по каждой — `intro`, затем `meaning_choice`, `listen_choice`, `assemble` или `typed` (детям — без `typed`), ошибка
  — повтор в конце (как в «Повторении»); первая оценка FSRS — по итогам заданий. Все слова уже есть → 409
  `NOTHING_NEW {due}`. Лимит карточек — как раньше (`CARDS_LIMIT`).
- `POST /internal/v1/word-sets/{set_id}/words/{word_id}/known` → карточка со статусом known (как «Знаю это»).
- `ReviewSession` + `mode: "review" | "learn"`, `word_set_id: string | null`.

## 5. telegram-bff — маршруты ученика
| Маршрут | Сервис |
|---|---|
| `POST /v1/sessions/{id}/too-hard` → `TooHardResult {easy_mode, lesson_level, band, previous_band, changed, suggested: LessonCard | null}` | lessons too-hard → learning-plan level/lower → траектория (`next` как `suggested`, если уровень изменился) |
| `POST /v1/sessions/{id}/difficulty {rating}` → 204 | lessons |
| `POST /v1/level-checks {band}`; шаги — общий `/v1/sessions/{id}/…`; `POST /v1/sessions/{id}/finish` → `LevelCheckResult` для `kind level_check` | lessons |
| `GET /v1/plan/course` → `CourseTree`; `PUT /v1/plan/level {band}` → `Trajectory` | learning-plan |
| `GET /v1/memory/word-sets`, `GET /v1/memory/word-sets/{id}`, `POST /v1/memory/word-sets/{id}/learn`, `POST /v1/memory/word-sets/{id}/words/{word_id}/known` | memory |
Лимиты запросов (3 копии, как в спринтах 7–8): too-hard — 10/ч, level-checks — 5/ч, learn — 30/ч на ученика.
Детский профиль: всё доступно, кроме свободного текста (правила спринта 4).

## 6. admin-bff — маршруты админки
- Наборы слов — общий контентный CRUD `/admin/v1/content/word_set/...` (как уроки), строгие кодеки формы `WordSetPayload`.
- `GET /admin/v1/lessons/{lesson_id}/difficulty?from=&to=` (`content.read` | `qa.read`) → счётчики §2.3.
- `GET /admin/v1/level-checks/stats?from=&to=` (`qa.read`) → по уровням: попыток, сдано, средний балл.
- Карточка сессии урока (`/admin/v1/lesson-sessions/{id}`) — формат, часть, лёгкий режим, пропуски, повторы.

## 7. Что нового (К14)
Ключи `s9-words` (`teens`, `adults`) и `s9-words-kids`; иллюстрации `apps/telegram-miniapp/public/whatsnew/s9-words.webp`,
`s9-words-kids.webp` (16:9); переходы: «Все уроки», «Наборы слов»; публикация миграцией experience-config
(`system:release`) при выкладке; каталог `packages/contracts/release-notes.json`.

## 8. Совместимость и выкладка
- Миграции: catalog 0006 (сид), lessons — новые поля плана/состояния и kind `level_check` (CHECK), learning-plan —
  рабочий уровень, memory — `mode` сессии; прошлые миграции не правим.
- Порядок выкладки: catalog → memory, lessons, learning-plan → telegram-bff, admin-bff → Mini App, admin-web →
  experience-config последним. Новых сервисов и переменных нет; новые вызовы: telegram-bff → learning-plan
  (уже есть), memory → catalog (уже есть) — ключи JWT не меняются.
