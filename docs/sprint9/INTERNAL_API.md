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

## Уточнения исполнителя — поток C (lessons)
- **events.ts в репозитории нет** — формы событий `lesson.difficulty_reported.v1` и `lesson.level_check.completed.v1`
  — в каталоге `infra/scripts/gen_event_schemas.py` и JSON Schema `packages/contracts/events/` (как у всех событий).
  В `lesson.difficulty_reported.v1` причины «Слишком сложно» нет (как в §2.3) — она в счётчиках админки.
- **`LessonCard` (bff.ts) не менялся**: на его поля сверяется снимок курса catalog («без изменений формы», §1.2).
  `format`/`parts` — в `LessonCardDetail` (`GET …/lessons/{id}/card`); для карточек списков (Trajectory, CourseTree)
  — `GET /internal/v1/lessons/parts?ids=a,b` (≤ 50; telegram-bff, learning-plan) → `{items: LessonPartsInfo[]}`.
- **Вид занятия `level_check`** — в `bff.ts LearnerSessionKind = SessionKind | "level_check"` (`LessonSession.kind`);
  `ai.ts SessionKind` не менялся (ИИ проверку не вызывает; контрактный тест ai-gateway). Проверки уровня не входят в
  историю занятий и журнал «Контроля диалогов» (`SessionRow.kind`, `LessonStats.by_kind` — без изменений), своя
  статистика — `GET /admin/v1/level-checks/stats` (lessons, тот же путь; `attempts, finished, passed, avg_score_pct`).
- **«Как вам урок?» у lessons** отвечает 200 `LessonDifficulty {session_id, rating, lesson_level, suggested_band}`
  (BFF → 204): `lesson_level` нужен BFF для «Сложно → снизить уровень» (learning-plan level/lower).
- **`LevelCheckStatus`** (`GET /internal/v1/level-checks/status?band=&pair_id=`): `{band, available, reason:
  too_soon | not_available | null, next_attempt_at, active_session_id, last}`; `LevelCheckResult` + `session_id`,
  `mistakes[].item_id`. `LEVEL_CHECK_TOO_SOON` — `details {band, next_attempt_at}`, `LEVEL_CHECK_NOT_AVAILABLE` —
  `{band, items}`. Задания — только закрытые, проверяемые кодом (выбор, перевод, пропуск, порядок слов).
- **ИИ-минуты короткого урока (AT-106)**: удержание при старте — как в спринте 8 (резерв на занятие, сразу видно
  «свой ответ» доступен ли); к списанию (`billable_minutes`) — только время ответов своими словами (свободная реплика,
  понятая ИИ; открытое задание с текстом; «Объясни проще» с ИИ). Урок на вариантах — удержание закрывается с 0.
- **Ролевая игра (К5)**: шаг `roleplay` + `choices_first` (короткий урок A0–A1, ребёнок, «Слишком сложно») — Mini App
  показывает варианты, свободный ответ — кнопкой; после «Слишком сложно» `free_text_allowed = false` (и в classic).
- **Части**: пример длиннее 12 слов собирается по первому предложению (с первым предложением перевода, если их число
  совпадает); пример без ключевого слова — сборка вместо пропуска; «Фразы» без примеров — `tip` и `meaning_choice`
  по 3 ключевым словам. `match_pairs` в лёгком режиме — 4 пары (вместо 5). Повтор слова с ошибкой — другим типом
  задания (`meaning_choice` ↔ `en_choice`), ошибка в повторе нового повтора не даёт. «Не знаю» — ошибка.
- **Пропуск «освоено»** — серия из 5 верных без подсказок не сбрасывается пропуском: пока ответы верны, в следующих
  группах после первого задания остаток тоже пропускается. Пропущенные шаги записываются (`result: skipped`,
  причина `mastered`) — в `practice` запроса оценки и в карточке админки; в `part_done.total` не входят.
- **«Позже» на `part_done`** закрывает шаг и создаёт первый шаг следующей части до паузы (продолжение — с него).
- **assessment** принимает `EvaluationRequest.practice` (список, не оценивается и не хранится) — выкладывать вместе
  с lessons или раньше (старый assessment ответит 422 на поле `practice` → оценка «появится позже», повтор — tick).

## Уточнения исполнителя — поток D (learning-plan, memory, «С нуля»)
- **«С нуля» (§3.1)** — не хранится: самооценка плана `zero` (её уже хранит learning-plan, PATCH `/me/plan`) без
  диагностики даёт рабочий уровень A0 с источником `onboarding` при чтении. Самооценку поменяли — уровня «С нуля»
  нет; диагностика пройдена — уровень по ней. diagnostics и онбординг BFF не менялись; проверка уровня доступна.
  Причина первого урока — `no_diagnostic` (отдельного кода в контракте нет).
- **Диагностика — основа (§3.1)**: запись рабочего уровня действует, пока нет более поздней диагностики
  (`completed_at` > `set_at`); пройденная заново диагностика снова задаёт план по своим полосам.
- **«Повторить» ниже рабочего уровня** не прячется: в «Все уроки» — статус `repeat`, в плане — первым в
  `optional` (с причиной `repeat`), чтобы план всё равно начинался с рабочего уровня. Не ниже — на своём месте.
- **Засчитанные уровни** (`covered_bands`): выбор ученика и «Слишком сложно» снимают засчитанные уровни не ниже
  нового рабочего (ученик хочет учить их снова). «Проверка уровня» только повышает: рабочий = max(текущий, следующая
  ступень), верхняя ступень — по кешу снимка курса (без кеша — B2, при чтении зажимается в диапазон курса).
- **`POST /internal/v1/plan/level/lower`** — ответ `{previous_band, band, changed}`, где `band`/`previous_band` —
  рабочий уровень после/до, `null` — уровня нет (урок A0 у ученика без уровня → `{null, null, false}`). Форма —
  `PlanLevelLowerResult` в bff.ts (раздел «Спринт 9 · поток D»). Пара — `?pair_id=` (по умолчанию ru-en).
- **`PUT /internal/v1/plan/level`** — уровень вне `[level_start, level_end]` курса → 422 `LEVEL_NOT_IN_COURSE {band,
  level_start, level_end}`; `source` необязателен (только `learner`).
- **Статусы `CourseTree`** — приоритет `passed > next > repeat > in_plan > covered > new`; `covered` урока — ниже
  рабочего уровня, уровень засчитан или основной навык освоен. `LessonCard` в дереве — как в `Trajectory` (из снимка
  курса); если поток C добавит в `LessonCard` поля короткого формата, их дополняет BFF.
- **Новая переменная learning-plan `LESSONS_URL`** (`http://127.0.0.1:8112`; пусто — без срока проверки уровня) и
  `LESSONS_TIMEOUT_SECONDS` (1,5): новый вызов learning-plan → lessons `GET /internal/v1/level-checks/status?band=`
  (subject — ученик; lessons должен принимать `learning-plan`). Ответ читается терпимо: `{available: bool,
  next_attempt_at: string | null}`; иначе / недоступен — `{available: true, next_attempt_at: null}`.
- **memory: курс пары** для `GET /internal/v1/word-sets?course_id=` — настройка `PAIR_COURSES` (`{"ru-en":
  "en-core"}`; справочник пар catalog memory не читает). Кеш списка — `WORD_SETS_MAX_AGE_SECONDS` (300).
- **memory: слово ↔ карточка** — по нормализованному `en` (а не только по источнику `word_set`): слово из урока — та
  же карточка, дубля нет; источник набора дописывается при «Учить» и «Знаю это». Статус `learning` включает карточку
  `new` (в словаре, ещё не повторялась) и замороженную.
- **memory: «Учить»** — очередь: intro + meaning_choice по каждому слову → listen_choice по каждому →
  воспроизведение (порядок этапов слова сохранён, слова чередуются). Воспроизведение: слово — typed, фраза —
  assemble; детям (6–13) — assemble из букв (≤ 12), иначе meaning_choice. Первая оценка FSRS — одна на слово, после
  его последнего задания (ошибка → again; воспроизведение без подсказки → good; иначе hard). Лимит карточек — берётся
  сколько влезает (ни одной — 422 `CARDS_LIMIT`). `NOTHING_NEW.due` — слова набора к сроку до конца местного дня.
  Новые слова набора учитываются в дневном лимите новых «Повторения дня» (intro сегодня).
- **memory: ответ на слово набора** (замечание потока B) — только `en` слова (и варианты « / »); формы V2/V3 из
  словаря курса не засчитываются, даже если попали в допустимые ответы карточки.
- **`POST …/words/{word_id}/known`** → `DictionaryCard`; 404 `WORD_NOT_FOUND` — слова нет в наборе.

## Уточнения исполнителя — поток F (админка)
- **Наборы слов в admin-bff** — общий контентный CRUD без новых маршрутов: тело `POST /admin/v1/content/word_set` и
  `PUT …/word_set/{key}/versions/{v}` проверяется строго по `WordSetPayload` (мягкие пределы схемы catalog: ≤ 60 слов,
  ≤ 8 форм, тексты ≤ 1000/60/160; пустые переводы черновика допустимы) → `422 VALIDATION_ERROR {field:
  "payload.words.3.en"}` до catalog; admin-web показывает такую ошибку у поля (`payload.words[3].en`, код
  `SCHEMA_INVALID`). Тело версии `word_set` в ответах — строгим кодеком (лишние поля отбрасываются, ключ версии =
  `set_id`, иначе 503). Бизнес-правила (8–30 слов, дубли, пример со словом…) — только catalog, admin-web повторяет их
  для подсветки.
- **Фильтр «Категория» списка наборов** — в admin-web: `ContentRow` категории не несёт, а catalog не фильтрует
  `?category=`; категория строки берётся из её последней версии (≤ 4 запроса одновременно, кеш по ключу и версии).
  Для 24–50 наборов достаточно; при росте — `category` в строке списка или фильтр catalog (см. отчёт потока F).
- **Период счётчиков** `GET /admin/v1/lessons/{id}/difficulty` и `GET /admin/v1/level-checks/stats` — время ISO-8601
  **с зоной** (без зоны lessons сравнил бы наивное время с `timestamptz`), `from ≤ to`, иначе 422 до lessons. Ответ
  сложности про другой урок, отрицательные счётчики, `finished > attempts`, `passed > finished`, повтор уровня → 503.
- **Карточка сессии**: ответ lessons без `lesson_format` и без новых полей шагов (lessons до спринта 9) читается как
  `classic` без подстройки (`practice/easy/repeat = false`, `skip_reason = null`); испорченный формат — блок lessons
  недоступен (`errors.lessons = UPSTREAM_BAD_RESPONSE`), как у остальных полей карточки.
- **«Что нового» и рассылки**: `all_lessons`, `word_sets` добавлены в `ReleaseNoteRoute` (admin.ts) и в общий список
  admin-bff — им пользуются и заметки, и кнопки рассылок; notifications `campaigns.ROUTES` должен их принять (поток E),
  иначе рассылка с такой кнопкой получит 422 домена.
- **admin-web**: тексты спринта 9 — свой раздел словаря `words` (`ru.words.ts` / `en.words.ts`), грузится с «Контентом»,
  «Контролем диалогов» и «Обзором»; «Проверки уровня» — вкладка «Контроля диалогов» (`#/qa/level-checks`),
  «Сложность» — блок карточки урока над вкладками редактора.

## Исправления по ревью спринта 9 (бэкенд и методика)
- **Окно выкладки (🟡 1).** telegram-bff: доменные схемы lessons и memory принимают ответы без полей спринта 9 —
  сессия `classic`, без части, лёгкого режима и уровня проверки; задание — не учебное, без озвучки, пар и подсказки;
  `choices_first` — `false` (ребёнку `true`); карточка урока — `parts: []`; сессия повторения — `mode: review`,
  `word_set_id: null`. Контракт Mini App не менялся. lessons: **`LESSON_FORMAT`** (`micro` | `classic`, по умолчанию
  `micro`) — формат новых сессий урока; при `classic` `LessonCardDetail.parts` и `LessonPartsInfo.parts` — `[]`.
  Порядок выкладки §8 уточнён в `docs/DEPLOYMENT.md` §15 (закрепление фронта, `classic` до выкладки Mini App).
- **Лимит `tg.plan.level`** — 20 в час на ученика у `PUT /v1/plan/level` (три копии каталога лимитов).
- **learning-plan → lessons `GET /internal/v1/level-checks/status`** — с `pair_id` и `audience` дерева курса (без них
  lessons без проекции возраста считал аудиторию `kids`). Уровень, выше которого у аудитории ученика нет core-уроков
  (детям — A1, взрослым — A2), «Проверить уровень» не предлагает: `level_check = {available: false, next_attempt_at:
  null}`, lessons не вызывается. Планировщик не поднимает рабочий уровень выше верхнего уровня уроков аудитории и не
  прячет уроки засчитанного верхнего уровня — план не бывает пустым из-за проверки или выбора уровня.
- **admin.ts `ContentRow.word_set?: WordSetRowInfo`** `{category, part_of_speech, topic, words_count}` — только у
  `word_set`, по последней версии (ревью F9-11); catalog шлёт `null` у остальных видов, admin-bff ключ не передаёт.
- **lessons, подсказка лёгкого режима `en_choice`** — начало слова, которого нет у других вариантов задания («th» среди
  two / ten / three; всё слово не раскрывается). **Озвучка букв:** ключевое «слово» из одних букв («A, E, I, O, U»,
  «T-O-M») — `speech_text` названиями букв («ay, ee, eye, oh, you»): синтез читает одиночное «A» как артикль.
- **Контент (сид 0006, ещё не выложен):** урок `l-a0-02-numbers` — «Числа от 1 до 10» (ключевые слова one…ten, «How
  many?» и «How old are you?» — в подсказке, примерах, диалоге и проверке); `l-a0-01-letters` — ключевые «слова»-буквы
  «A, B, C» и «A, E, I, O, U» с озвучкой; `l-a0-06-food-like` — объяснение «likes» про другого человека; «o'clock» в
  UZ-текстах — ASCII-апостроф (catalog допускает `o'clock` в UZ; узбекские oʻ/gʻ — по-прежнему U+02BB); «Тело» —
  «Touch your stomach.»; наборов **27** — плюс «Покупки» (A1), «Здоровье» (A1), «Путешествия» (A2), 14+.
