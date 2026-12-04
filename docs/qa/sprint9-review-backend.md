# Спринт 9 «Уровень и слова» — независимое ревью бэкенда

Ветка `sprint/9-lessons`, `git diff origin/main..HEAD` (коммиты `fb02cc8` — спецификация, технический долг, контент;
`b65ae60` — волна 1; `c8f7309` — волна 2; `origin/main` влит в `48e2eea`), 29.11.2026.
Область: catalog (вид `word_set`, валидация, словарь курса, маршруты наборов с ETag, дерево курса для админки,
миграция 0006 — модуль A0 и 24 набора слов), lessons 0005 (`domain/micro.py`, `levels.py`, `checks.py`,
`difficulty.py`, маршруты too-hard / difficulty / level-checks / parts, `reader_auth`, ИИ-секунды короткого урока,
Idempotency-Key у «Объясни проще»), assessment (`practice`), learning-plan 0007–0008 (рабочий уровень,
`PUT /plan/level`, `POST /plan/level/lower`, `GET /plan/course`, потребитель `lesson.level_check.completed.v1`,
«С нуля» → A0, вызов lessons через `LESSONS_URL`, «пара → курс» из catalog), memory 0002 (наборы слов, `learn`,
`known`, кеш catalog), diagnostics (самооценка «С нуля», `details.reason` у 409), experience-config 0012,
notifications (`campaigns.ROUTES`), telegram-bff (серверная часть: маршруты §5, лимиты, оркестрация too-hard, строгие
кодеки, таймауты lessons), admin-bff (`word_set`, `routes/lessonQuality.ts`), ai-gateway (claim `seg`), audit
(`PermanentError` → DLQ), py-common (`body_limit()`, лимитер), `packages/contracts`, `infra/railway/setup.py`,
`docs/DEPLOYMENT.md` §15. Вне области: Mini App и admin-web (отдельный ревьюер).

Режим: полный разбор по чек-листу AGENT_BRIEF «Чек-лист ревью» и пунктам постановки (безопасность, корректность и
конкурентность, деньги и минуты, миграции, порядок выкладки, контракты). Ничего не исправлялось. Временные тесты не
понадобились (все находки видны в коде) — в репозитории ревью оставило только этот файл; pytest запускался с
`-p no:cacheprovider`, `__pycache__` в `.gitignore`. Стенд e2e не запускался и не останавливался.
Уровни уверенности: ✅ — видно в коде или подтверждено тестом; ⚠️ — зависит от внешней системы (Railway, Telegram) или
от решения владельца.

**Вердикт: СОГЛАСОВАТЬ — 🔴 нет.** Короткий урок, подстройка, «Слишком сложно», рабочий уровень, «Проверить уровень»
и наборы слов сделаны по контракту: ключи ответов наружу не уходят (ни в учебных заданиях, ни в проверке уровня), новые
ветки не вызывают ИИ и не тратят минуты (К13, пэйвол не расширен), понижение уровня идемпотентно и не бывает выше
текущего, повышение — только проверкой уровня или выбором ученика, все 32 урока сида собираются в три части, оценка
урока по смыслу не изменилась. Главный риск — выкладка: новый telegram-bff строго требует новые поля lessons и memory,
а §15 не задаёт порядок «домены → telegram-bff → Mini App» (🟡 1, исправить до мержа или закрепить порядок в
выкладке). Остальное — 🟢. **Оговорка:** ruff, mypy, tsc, vitest и `gen_event_schemas.py` в этой сессии не прогнаны
(см. «Прогоны») — согласование действует при их зелёном прогоне перед мержем.

## Прогоны

Окружение: `TEST_DATABASE_ADMIN_URL=postgresql://postgres@127.0.0.1:5432/tilhero_test`,
`TEST_REDIS_URL=redis://127.0.0.1:6379/15`, `TEST_NATS_URL=nats://127.0.0.1:4222`; параллельно работал стенд e2e
(БД `tilhero`, Redis db 0) — прогоны медленнее обычного, флейков не было.

| Набор | Результат |
|---|---|
| catalog | 340 passed (6 мин 2 с) |
| lessons | 227 passed (8 мин 30 с) |
| assessment | 102 passed |
| learning-plan | 242 passed |
| memory | 178 passed (5 мин 22 с) |
| diagnostics / experience-config | 112 / 203 passed |
| notifications / ai-gateway / audit | 619 / 519 / 16 passed |
| py-common | 221 passed, 1 skipped |
| infra/railway / infra/scripts | 23 / 4 passed |
| ruff, mypy затронутых Python-сервисов | **не прогнаны** |
| tsc и vitest telegram-bff, admin-bff | **не прогнаны** |
| `uv run python infra/scripts/gen_event_schemas.py` без диффа | **не проверено**; схемы `lesson.difficulty_reported.v1`, `lesson.level_check.completed.v1` и `word_set` в `catalog.version.published.v1` в `packages/contracts/events/` есть, совпадение с генератором не сверено |

Почему не прогнаны: после первого неотвеченного запроса разрешения среда перестала выполнять команды оболочки
(пользователь недоступен) — pytest к этому моменту уже шёл одним фоновым запуском, остальные команды запустить не
удалось. Их нужно прогнать до мержа (CI это делает: `ruff check`, `mypy <цель>/src`, `git diff --exit-code
packages/contracts/events`, vitest и tsc воркспейсов).

## 🟡 Важно

| № | Находка | Исполнитель |
|---|---|---|
| 1 | Порядок выкладки и отката: новый telegram-bff отвергает ответы lessons и memory без полей спринта 9 (503 на всех уроках и «Повторении дня»), новый lessons сразу стартует короткие уроки, которые не понимают старые BFF и Mini App; §15 порядок «домены → BFF → Mini App» не обеспечивает | E (BFF) + I (§15), C (lessons) |

**🟡 1. Окно выкладки: строгие доменные схемы BFF без совместимости и короткий формат без переключателя.** ✅ код /
⚠️ порядок готовности сервисов в Railway.

- Где:
  - `services/telegram-bff/src/schemas.ts:1098-1120` — `LESSON_SESSION_PROPS`: `format`, `part`, `easy_mode`,
    `level_band` обязательны и в доменной `LessonSessionDomainSchema` (`:1131-1135`), хотя поля пэйвола спринта 8 там
    сделаны `Type.Optional` ровно ради выкладки «BFF раньше lessons»; `:1148-1159` — `StepItemSchema` (ей же
    проверяется шаг `item` ответа lessons): `speech_text`, `pairs`, `easy`, `auto_hint`, `practice` обязательны;
    `:1201` — `choices_first` у `roleplay`; `:1626-1640` — `ReviewSessionSchema` (ей сверяются ответы memory): `mode`,
    `word_set_id` обязательны. `src/check.ts:25-33` — нет обязательного поля → 503; `routes/lessons.ts:117-124` —
    неизвестный `type` шага → 503.
  - lessons: формат всех новых сессий урока — `micro` (`domain/sessions.py:105-107`); переключатель — только тестовый
    `app.state.lesson_format` (`api/common.py:70-74`), переменной окружения нет (README — тоже).
  - `docs/DEPLOYMENT.md:369-381` (§15): «Мерж → автоматическая выкладка»; порядок задан только для
    assessment ↔ lessons и catalog → memory/learning-plan; откат — «сервисы на предыдущий коммит» без порядка. При этом
    `docs/sprint9/INTERNAL_API.md` §8 требует `memory, lessons, learning-plan → telegram-bff, admin-bff → Mini App`.
- Сценарий:
  - (а) Новый telegram-bff готов раньше lessons/memory (у Node-сервиса нет preDeploy-миграций, а lessons применяет
    0005, catalog — сид 0006): ответы старого lessons без `format`/`part`/… → `GET /v1/sessions/active`,
    `GET /v1/sessions/{id}`, старт урока, шаги — 503 UPSTREAM_UNAVAILABLE у всех учеников, в том числе на классических
    сессиях, начатых до выкладки (R4); ответы старого memory без `mode` → `/v1/memory/review-sessions*` — 503. Длится
    до готовности доменов.
  - (б) Новый lessons готов раньше telegram-bff: каждая новая сессия урока — `micro`; шаги `word_intro`, `tip`,
    `part_done` старый BFF отвергает по дискриминатору (их нет в его `STEP_SCHEMAS`) → 503, урок не продвигается до
    выкладки BFF.
  - (в) Mini App, открытый у ученика до выкладки (старый бандл), получает от нового BFF шаги короткого урока, которых
    не умеет показывать; держать `classic` до выкладки Mini App нечем.
  - (г) Откат по §15 в любом порядке, кроме «Mini App → telegram-bff → домены», снова даёт (а).
- Нарушено: INTERNAL_API §8 (порядок выкладки), R4 («сессии, начатые до выкладки, доигрываются»), практика спринта 8
  (новые поля доменов в BFF — необязательные до выкладки домена).
- Предложение:
  1. BFF: новые поля доменов — `Type.Optional` в доменных схемах (`LessonSessionDomainSchema`, доменная схема шага и
     задания, `ReviewSessionDomainSchema`) с безопасными значениями в `sessionView` / `itemView` / `stepView` и в
     memory-маршрутах: `format: "classic"`, `part`, `level_band`, `speech_text`, `pairs`, `auto_hint`, `word_set_id` —
     `null`, `easy`, `easy_mode`, `practice`, `choices_first` — `false`, `mode: "review"`; тест «lessons и memory до
     спринта 9».
  2. lessons: настройка `LESSON_FORMAT` (`micro` | `classic`, по умолчанию `micro`) — в prod `classic` до выкладки
     Mini App, затем `micro`; либо явный шаг §15.
  3. §15: закрепить telegram-bff и telegram-miniapp на текущем коммите main вместе с experience-config; снять
     закрепление BFF после зелёного `/health/ready` catalog, lessons, memory, learning-plan, assessment, затем Mini App,
     затем experience-config. Откат — в обратном порядке: experience-config → Mini App → telegram-bff → домены.

## 🟢 Мелочи

| № | Находка | Исполнитель |
|---|---|---|
| 2 | learning-plan спрашивает у lessons статус «Проверить уровень» без `audience` и `pair_id`: lessons считает аудиторию сам, а без проекции профиля — `kids` (`learning-plan/domain/course_tree.py:53-70` → `lessons/domain/checks.py:100-117`, `users.py:64-79`). Взрослый, у которого в lessons нет проекции возраста (раньше BFF всегда передавал `audience`), увидит в «Все уроки» A2/B1 «недоступно» без срока (пул детских уроков < 6), хотя старт через BFF прошёл бы. ⚠️ — зависит от полноты проекции `learner_profiles` в prod. Предложение: передавать `audience` (`learner.audience` уже есть в `course_tree`) и `pair_id`; тест «взрослый без проекции» | D |
| 3 | `PUT /v1/plan/level` без своего лимита — только общий `tg.user` 120/мин (`telegram-bff/src/routes/content.ts:263-287`); каждая смена уровня — строка неизменяемой `working_level_history`, новая ревизия траектории и событие `learning.trajectory.updated.v1` (`learning-plan/api/trajectory.py:77-104`, `domain/levels.py:131-140`). Клиент, переключающий A0 ↔ A2 в цикле, пишет до 120 ревизий, строк истории и событий в минуту. Предложение: политика `tg.plan.level` (например, 20 в час) во всех трёх копиях каталога лимитов | D + E |
| 4 | Откат §15 неполон (`docs/DEPLOYMENT.md:379-381`): незавершённые короткие сессии старый lessons не доиграет, а инструмента «закрыть» нет (отмена ученика по одной); lessons 0005 вниз удаляет **все** сессии `micro` и `level_check`, в том числе завершённые с итогами (`lessons/migrations/versions/0005_sprint9.py:102-111`), хотя learning-plan и gamification их уже учли; catalog 0006 вниз удаляет все наборы (и созданные сотрудниками после выкладки) и откатывает курс, только если опубликован курс сида — если сотрудник опубликовал свою версию курса с `m0-start`, модуль удалится из-под опубликованного курса (`catalog/migrations/versions/0006_seed_a0_words.py:173-215`). Предложение: в §15 — команда отмены активных `micro`-сессий через домен (не SQL: события и снятие удержаний billing), предупреждение о потере завершённых коротких уроков при 0005 вниз; 0006 вниз — отказ, если опубликованный курс ссылается на `m0-start` | I + C + B |
| 5 | Ученики без диагностики и без рабочего уровня после выкладки получают в «Мой план» следующим уроком `l-a0-01-letters` и весь модуль A0 перед своим следующим уроком A1: `m0-start` теперь первый в курсе (`0006_seed_a0_words.py:87-96`), а без диагностики старт — первый core-урок курса, пропускаются только пройденные с зачётом и освоенные (`learning-plan/domain/curriculum.py:300-303, 333-340`). По контракту верно («нет диагностики — с начала курса»), но для учеников, уже прошедших уроки A1, выглядит регрессом — а отзыв спринта как раз про «не по уровню». ⚠️ — решение владельца: например, без диагностики и с пройденным уроком A1+ — уроки A0 «можно пропустить», либо подсказка «Мой уровень» в Mini App | D / владелец |

## Проверено без замечаний

- **Сборка частей и минимумы (R1).** `lessons/domain/micro.py:189-269`: группы по 3–4 слова в порядке урока, учебное
  задание на слово по кругу `meaning_choice` / `en_choice` / `listen_choice`, пары при ≥ 3 словах (лёгкий режим — 4),
  повтор слов с ошибкой; «Фразы» — `tip` (≤ 2 предложения, скобки не рвутся), сборка / пропуск по примерам с запасными
  вариантами (пример без ключевого слова — сборка, длинный — первое предложение с первым предложением перевода, без
  примеров — `tip` + `meaning_choice` по 3 словам). Параметризованный тест на всех 32 уроках сида
  (`tests/test_ls_micro.py:40-90`) — зелёный.
- **Совместимость classic (R4).** Формат фиксируется в `plan.format` при старте; план без поля — classic; шаги, показанные
  до выкладки, получают поля `StepItem` по умолчанию (`flow.render`: `{**ITEM_DEFAULTS, **p["item"]}`); `_retrieval`
  с прежним лимитом; тест классической сессии зелёный.
- **Смысл оценки урока не изменился.** В `answers` запроса оценки — только `src lesson | exercise | reading`
  (`lessons/domain/evaluation.py:51-56`); учебные задания — отдельным списком `practice` (`:85-97`), assessment его
  принимает и не оценивает (`assessment/schemas.py:98-127`, `extra="forbid"` на остальном); контрольные задания части 3
  — `graded_later`, без подсказок и без лёгкого режима.
- **Ключи ответов.** `micro.make_item` отдаёт вид задания без ключа и `ref` с ключом (`micro.py:347-441`); ответ
  учебного задания — `{correct, correct_answer}` только после ответа; задания «Проверить уровень» — `control_item_view`
  без ключа, `graded_later: true`, `hint_available: false`, `feedback: null`, подсказка и «Объясни проще» — 409, разбор
  ошибок — только после `finish`. BFF собирает задание поле за полем: `speech_text` — только у `listen_choice`, `pairs` —
  только у `match_pairs`, `auto_hint` — только у учебного, у `graded_later` правильность и подсказки не отдаются
  никогда (`telegram-bff/src/routes/lessons.ts:203-217, 395-401, 654-661`).
- **Подстройка.** 2 ошибки подряд → `easy`; 3 верных подряд → выключение, кроме `forced` после «Слишком сложно» (только
  до конца этой сессии) — «вечного лёгкого режима» нет (`micro.py:553-583`, `difficulty.py:65-69`); 5 верных без
  подсказок → оставшиеся задания группы `skipped / mastered`, знакомство и пары не пропускаются, в `part_done.total` и
  зачёт пропуски не входят (`micro.py:563-565, 590-592`, `flow.part_score`); повтор слова — один раз, другим типом.
- **Деньги и минуты (К13, AT-106).** У короткого урока ИИ-секунды копятся только за ответ своими словами (реплика,
  понятая ИИ; открытое задание с текстом) и «Объясни проще» с ИИ (`machine.py:89-106`, `sessions.answer` `own_words`,
  `simpler`); выбор вариантов и учебные задания не списывают; удержание — как в спринте 8. «Проверить уровень»:
  `minutes = 0`, без billing, ИИ, assessment и событий `lesson.session.*` (`machine.py:64-71, 113-114, 176-178`; тест
  `env.ai.requests == []`). Свободный ответ — по прежним правилам; после «Слишком сложно» — только варианты, проверка и
  в `answer`, и в `_converse`.
- **«Слишком сложно» и «Как вам урок?».** lessons: отзыв `(session_id, source)` — первичный ключ, повтор — тот же ответ
  без события, под блокировкой сессии (`difficulty.py:54-90`); «Как вам урок?» — только завершённый урок, другая оценка
  — 409. learning-plan `level/lower` — под блокировкой ученика, ответ сохранён в `level_lower_requests (user_id,
  session_id)`, уровень = min(текущий, ступень ниже урока), урок A0 уровень не меняет, повышения нет
  (`levels.py:143-165`). BFF зовёт learning-plan только после успеха lessons (владение сессией проверено там), лимит
  `tg.lessons.too_hard`; завершённый урок — через «Сложно» (`difficulty hard`), двойного понижения нет. Понижение
  считается от уровня урока: ученик A2 в уроке A1 из «Все уроки» получит A0 — это §3.1 («ступень ниже уровня урока»).
- **Рабочий уровень.** Повышение — только `PUT /plan/level` (ученик, `LEVEL_NOT_IN_COURSE` вне курса) и
  `lesson.level_check.completed.v1` (только `passed`, только вверх, повтор — `uq_working_level_history_ref`)
  (`levels.py:131-189`); новая диагностика главнее записи (`effective`, `:77-90`); «повторить» ниже рабочего уровня не
  прячется — первым в `optional`, в дереве `repeat` раньше `covered` (`curriculum.py:249-260, 342-366`,
  `course_tree.py:73-87`); «С нуля» — из самооценки `zero` без диагностики, не хранится.
- **Проверка уровня.** До 10 закрытых заданий core-уроков уровня и аудитории ученика, равномерно по урокам
  (`levels.py:54-91`); < 6 — 409 `LEVEL_CHECK_NOT_AVAILABLE`; одна попытка в 24 ч от старта, проверка повторяется под
  `lock_user`, отмена и истечение попытку закрывают (`checks.py:43-97`, `machine.terminate`); засчитано при
  `correct * 100 ≥ 80 * total`; событие — один раз в транзакции завершения, повтор `finish` — сохранённый итог; не
  в истории занятий и не в журнале «Контроля диалогов»; сага обезличивает попытки и отзывы.
- **Наборы слов.** Валидация (`catalog/domain/validation.py:732-797`: 8–30 слов, дубли `word_id` и `en` по `form_key`,
  пример со словом или формой по границе слова, категория ↔ часть речи / тема, V2/V3 у неправильных, длины, кириллица в
  EN, детский стоп-лист тем); жизненный цикл и права `content.*` — общие; список и набор — только опубликованное, детский
  профиль по claims — `kids`, ETag (`catalog/domain/word_sets.py`, `api/internal.py:375-411`). memory: кеш списка по ETag
  и пометка устаревшим по событию `word_set`, снятый набор — 404, карточки остаются; карточка — по нормализованному `en`
  (слово из урока — та же карточка), источник набора дописывается; `CARDS_LIMIT` — сколько влезает, ни одной — 422;
  детям — без `typed` (`memory/domain/review.py:396-404`); новые слова учитываются в дневном лимите новых.
- **Авторизация и IDOR.** lessons: `reader_auth` (telegram-bff, learning-plan) — только `GET /level-checks/status` и
  `GET /lessons/parts`, остальное — `client_auth`; ученик — только из токена, чужая сессия — 404. learning-plan:
  `level/lower`, `PUT /plan/level`, `GET /plan/course` — только telegram-bff, ученик — `sub`. catalog:
  `word_set_readers` (memory, telegram-bff), memory читает версии `word_set`. ai-gateway: аудитория — из claim `seg`,
  детский профиль по claims строже `seg`, расхождение с телом — 400 (`ai-gateway/api/common.py:119-144`); lessons,
  assessment и memory кладут `seg` равным аудитории тела — расхождения у штатных вызовов нет; старый вызывающий без
  `seg` работает по телу.
- **Входы и лимиты BFF.** `TooHardRequest`, `DifficultyRequest`, `LevelCheckRequest`, `PlanLevelRequest`,
  `WordSetLearnRequest`, параметры набора и слова по шаблону id, `pairs` — пары целых: `additionalProperties: false`
  (`schemas.ts:2486-2612`); ответы — явная сборка и сериализация по схеме. Лимиты `tg.lessons.too_hard` 10/ч,
  `tg.lessons.level_check` 5/ч, `tg.memory.learn` 30/ч на ученика — в `packages/contracts/rate-limit-policies.json:247-279`
  (сверку копий py-common проверяют его тесты; ts-common — vitest, не прогнан).
- **Миграции.** Только новые. lessons 0005 — расширение `varchar` без перезаписи таблицы, новые CHECK, таблицы с CHECK и
  индексами; learning-plan 0008 — история с триггером запрета UPDATE, уникальный индекс `ref`; memory 0002 — колонка с
  константным default (без перезаписи); catalog 0006 — сид через `apply_seed` с полной проверкой опубликованного;
  experience-config 0012. Сага: lessons обезличивает отзывы и попытки (`users.py:127-129`), learning-plan удаляет рабочий
  уровень, историю и ответы понижения (`plans.py:439-442`). Обратимость — п. 4.
- **Технический долг.** «Объясни проще»: ключ BFF живёт до доставки ответа (`lessons.ts:416-437, 708-728`), lessons
  хранит ответы трёх последних ключей и выводит `request_id` ИИ из ключа — повтор после таймаута и параллельный дубль
  второго платного вызова не делают; таймауты BFF → lessons по маршрутам (`LESSONS_READ_TIMEOUT_MS`); `body_limit()` —
  лимит маршрута по OpenAPI и по фактически прочитанным байтам (`py-common app.py:212-273`); audit — издатель вне списка
  → `PermanentError` → DLQ без повторов (`audit/consumers.py:47-67`); дерево курса — только admin-bff с `content.read`;
  learning-plan «пара → курс» из catalog с кешем и запасным `PAIR_COURSES`; `LESSONS_URL` learning-plan генерирует
  `infra/railway/setup.py:62`.
- **События.** `lesson.level_check.completed.v1` — отдельный durable learning-plan (фильтр существующего не меняется),
  издатель проверяется, повтор доставки — inbox, повторная публикация — история по `ref`; `lesson.session.*` для
  проверки уровня не публикуется — потребители спринтов 4–8 его не увидят; memory помечает кеш наборов по
  `catalog.version.published.v1` только для `kind word_set`.

## Что подтвердить вне кода (⚠️)

- Порядок готовности сервисов при автовыкладке одного мержа в Railway (п. 1) — на stage до prod.
- Сколько живёт старый бандл Mini App у открытого приложения в Telegram (п. 1 в).
- Полнота проекции `learner_profiles` в lessons у взрослых в prod (п. 2).
- Решение владельца о плане учеников без диагностики (п. 5).
- Прогоны, не выполненные здесь: ruff, mypy, tsc, vitest (telegram-bff, admin-bff), `gen_event_schemas.py` без диффа.
