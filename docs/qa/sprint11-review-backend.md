# Спринт 11 «Узбекский язык» — независимое ревью бэкенда

Ветка `sprint/11-uzbek`, `git diff main...HEAD` (main = `745b76c`; 12 коммитов `a46487d` … `d87205a`, последний — поток R
«Проверка урока»), 06.12.2026. Ревьюировался коммит `d87205a`, рабочее дерево чистое (`git status` пуст до и после
ревью).
Область: py-common (`tilhero_common/uz.py`, тест-векторы `packages/contracts/uz-text-cases.json` и зеркало
`packages/contracts/src/uz.ts`), catalog (0009, 0010, `text.py`, `validation.py`, `versions.py`, `languages.py`,
`glossary*.py`, `seed.py`), lessons (язык и локали сессии, `micro.py`, `flow.py`, `content.py`, поток R —
`lesson_check.py`, `start_fix`, `_finish_fix`, `tick.py`), assessment, diagnostics (0005, `testdef.py`), learning-plan,
memory (`normalize.py`, `pairs.py`, `review.py`, `tasks.py`, `cards.py`, `word_sets.py`, `explanations.py`,
`pronunciation.py`), notifications, gamification (`DUEL_PAIRS`), tts (`uz/*`, `store.py`, `api.py`, `settings.py`,
`main.py`, `scripts/warm*.py`, Dockerfile), ai-gateway (0011, `contracts.py`, `registry.py`, `safety.py`), experience-config
(0014, курсор ленты), telegram-bff (`pairs.ts`, `routes/{content,lessons,speech}.ts`, `schemas.ts`, `upstream.ts`),
admin-bff (кодеки), `packages/contracts`, `infra/railway/setup.py`, `.github/workflows/ci.yml`, `docs/DEPLOYMENT.md` §17.
Вне области: Mini App, admin-web, методика и качество узбекского контента (отдельный ревьюер), сервис синтеза `tts-uz`
(в репозитории его нет — только контракт в `services/tts/README.md`).

Режим: полный разбор по чек-листу AGENT_BRIEF «Чек-лист ревью — Бэкенд» и пунктам постановки (сравнение ответов на
узбекском, К5, К7, третья пара и en/zh, дуэли, миграции, поток R, безопасность, надёжность tts). Ничего не исправлялось.
Пограничные случаи подтверждены разовыми вызовами модулей через `python -c` (не файлом); pytest — с `-p no:cacheprovider`,
БД `tilhero_test`, Redis db 15. Стенд e2e (его параллельно гонял QA: `run_local.sh test`) и `infra/dev/stack.sh` не
трогались.
Уровни уверенности: ✅ — видно в коде или подтверждено прогоном; ⚠️ — зависит от внешней системы (Railway, данные prod)
или от решения владельца.

**Вердикт: СОГЛАСОВАТЬ — 🔴 нет.** Узбекский встроен по контракту через один общий модуль: ключ `uz_key` одинаков у
catalog (формы словаря), memory (ключи карточек и ввод), lessons и assessment (`gap_fill`), tts (ключ кеша и хранилища) и
ai-gateway (канон вывода), тест-векторы общие и зелёные с обеих сторон; пропущенный апостроф — «неверно» в
lessons/assessment и «почти» в memory (Уточнение 2). Английский и китайский путь не меняются, кроме осознанных изменений
потока R для всех языков (ниже). Миграции только новые, откат — без миграций вниз. Голос узбекского — за рычагом «Языки»
(К7) и аварийным `TTS_UZ_ENABLED`, без голоса шагов «на слух» нет ни в уроке, ни в повторении. Поток R авторизован
(чужая сессия — 404), идемпотентен, не даёт наград и стирает ответ ученика в проверке через 90 дней.
**Условия:** до мержа — 🟡 1 (К5: пустая подстановка `goal.uz` в открытом задании узбекского урока); до выкладки
в prod — 🟡 2 (том `/data/tts` не доступен на запись процессу tts с UID 10001) и 🟡 3 (проверить `ui_locales` пар
`ru-en` / `ru-zh` в prod: теперь поле действует, а исправить его в админке у пары с курсом уже нельзя). Остальное — 🟢.

## Прогоны

Окружение: `TEST_DATABASE_ADMIN_URL=postgresql://postgres@127.0.0.1:5432/tilhero_test`,
`TEST_REDIS_URL=redis://127.0.0.1:6379/15`, `TEST_NATS_URL=nats://127.0.0.1:4222`; параллельно работал стенд e2e QA.
Прогонялись тесты спринта 11 и затронутые им наборы, а не полные наборы всех сервисов (полную регрессию 1–11 даёт QA).

| Набор | Результат |
|---|---|
| ruff (`uv run --offline ruff check .`) | `All checks passed!` |
| mypy, как в CI (`mypy <svc>/src`): py-common, lessons, memory, tts, ai-gateway, assessment, catalog, diagnostics, experience-config, gamification, notifications, learning-plan, infra/railway | все `Success: no issues found` |
| py-common `tests/test_uz.py` | 176 passed |
| lessons `test_ls_check.py` (поток R) + `test_ls_uz.py` | 115 passed |
| tts (весь набор) | 109 passed, 4 skipped (тесты настоящей модели Kokoro) |
| assessment `test_as_uz.py` | 13 passed |
| memory `test_mem_uz.py` | 18 passed |
| ai-gateway `test_gw_uz.py` | 44 passed |
| gamification `test_social_duels_uz.py` + `test_social_duels_s10.py` | 8 passed |
| diagnostics `test_dx_uz.py` | 18 passed |
| experience-config `test_release_11.py` + `test_release_notes.py` | 80 passed |
| learning-plan `test_lp_uz.py` | 8 passed |
| notifications `test_notifications_uz.py` | 6 passed |
| catalog `test_catalog_uz.py` + `test_catalog_seed_uz.py` | 30 passed; сид: курс 1, модулей 11, уроков 66, сценариев 66, навыков 110, наборов 45, слов 716, предупреждений 0 |
| infra/railway | 24 passed |
| vitest telegram-bff `check11.test.ts` + `sprint11.test.ts` | 18 passed |
| vitest `packages/contracts` (зеркало `uz.ts` на общих векторах) | 174 passed |

## 🟡 Важно

| № | Находка | Исполнитель |
|---|---|---|
| 1 | К5: открытое задание урока узбекского подставляет `goal['uz']` без запасного RU — при узбекском интерфейсе ученик `ru-uz` видит «Dars vazifasi boʻyicha 2–3 ta gap yozing: «»»; задание выдаётся и до публикации `independent_evaluator_uz` (ответ никто не оценивает) | C (lessons) |
| 2 | tts работает от `USER app` (UID 10001), а тома Railway монтируются владельцем root: без `RAILWAY_RUN_UID=0` или смены владельца `/data/tts` хранилище — `uz_store: error`, прогрев и `/speech/prepare` невозможны; в `setup.py` и DEPLOYMENT §17 шага нет | E (tts) + I (DEPLOYMENT) |
| 3 | `ui_locales` пар с спринта 11 действует (проверка контента, локаль контента memory), а старая админка позволяла его менять; если у `ru-en` / `ru-zh` в prod не `["ru","uz"]` — английский контент перестанет публиковаться (LOCALE_NOT_ALLOWED), английское «Повторение» при UZ-интерфейсе получит RU-переводы, а исправить в админке нельзя (422 PAIR_INVALID у пары с курсом) | B (catalog) + I (DEPLOYMENT) |

**🟡 1. К5: пустая подстановка в открытом задании урока узбекского.** ✅

- Где: `services/lessons/src/tilhero_lessons/domain/flow.py:428-433` — `prompt = loc(f"Напишите 2–3 предложения по
  задаче урока: «{goal['ru']}»", f"Dars vazifasi boʻyicha 2–3 ta gap yozing: «{goal['uz']}»")`; у контента `ru-uz` все
  `Localized` — `{ru: "…", uz: ""}` (К5). Задание добавляется в план при `ai_mode == "full"`
  (`sessions.py:607-608`), а режим — по общей готовности ИИ (`_ai_mode`, `sessions.py:641-650`), не по публикации агента
  языка; тест `services/lessons/tests/test_ls_uz.py:412-432` подтверждает: при `refused` у собеседника шаг
  `open_answer` в узбекском уроке есть.
- Сценарий: взрослый с узбекским интерфейсом проходит урок `ru-uz` в первый день релиза (ИИ в целом доступен,
  `*_uz` — черновики). На шаге открытого задания Mini App показывает строку UZ (она непустая — запасной RU не
  срабатывает): «Dars vazifasi boʻyicha 2–3 ta gap yozing: «»» — задача урока не видна. Ученик пишет 2–3 предложения,
  оценщик `independent_evaluator_uz` отвечает `refused: agent_not_active`, ответ не оценивается и об этом не сказано.
  Нарушено: правило брифа «нигде нет `x[locale]` без запаса `x.ru`», AT-135 («пустых строк нет»), К8 («до публикации — без
  ИИ (готовые варианты)»).
- Предложение: подстановка — `goal.get("uz") or goal["ru"]` (или `micro.glosses(...)` по `flow.locales(s)`, как в
  остальных шагах); для не-английской пары `open_answer` — только если оценщик языка опубликован (статус агента у
  ai-gateway, как `ai_available`, или настройка вида `OPEN_ANSWER_LANGS`). Тест: UZ-интерфейс + `ru-uz` — `prompt.uz`
  не пустой и содержит задачу на русском; без опубликованного `*_uz` — шага `open_answer` нет.

**🟡 2. Том `/data/tts` недоступен на запись процессу tts.** ✅ код / ⚠️ поведение Railway (документировано:
«Volumes are mounted as the root user … If you run an image that uses a non-root user, you should set
RAILWAY_RUN_UID=0», docs.railway.com/guides/volumes).

- Где: `services/tts/Dockerfile:94-100` — `useradd --system --uid 10001 … app`, `USER app`;
  `services/tts/src/tilhero_tts/store.py:56-79` — `open()` пишет пробный файл в корень хранилища, `OSError` → `state
  error`; `infra/railway/setup.py:322-327` (переменные tts) и `docs/DEPLOYMENT.md:599-601` («До мержа» п. 3: создать том
  `/data/tts`) — ни `RAILWAY_RUN_UID=0`, ни смены владельца. Для n8n проект это уже знает:
  `infra/railway/setup.py:246` (`RAILWAY_RUN_UID=0`).
- Сценарий: том создан по DEPLOYMENT, tts перезапущен → `GET /health/voices` → `"uz_store": {"state": "error"}`
  (§17 «Порядок» п. 1 называет причину «том не смонтирован или недоступен на запись», но не даёт исправления). На шаге 4
  (голос): `warm_uz.py` выходит с кодом 2, `/speech/prepare` → 503 `STORE_UNAVAILABLE`; при `TTS_UZ_LIVE=true` звук идёт
  только живым синтезом тяжёлой модели с лимитом 4 с — большинство тапов → 503 `VOICE_NOT_PREPARED` (кнопка у ученика
  исчезает), при `TTS_UZ_LIVE=false` — голоса нет совсем. На английский и китайский не влияет (сбой хранилища не
  фатален).
- Предложение: сохранить работу без root — точка входа tts от root делает `install -d -o 10001 -g 10001 /data/tts` и
  `exec setpriv --reuid=10001 --regid=10001 --init-groups …` (или `gosu app …`); либо осознанно `RAILWAY_RUN_UID=0` у tts
  (хуже: tts разбирает недоверенное аудио — Whisper, ffmpeg). Шаг — в `setup.py` + `test_setup.py` и в DEPLOYMENT §17
  «До мержа» п. 3 вместе с размером тома (не меньше `TTS_UZ_STORE_MAX_MB` = 2048 МБ с запасом ≈ 20 %).

**🟡 3. `ui_locales` существующих пар теперь действует, а данные prod не проверены.** ✅ код / ⚠️ данные prod.

- Где: catalog — `domain/validation.py` (`RefContext.locales_of`, `locale_issues` → `LOCALE_NOT_ALLOWED` для локали вне
  `ui_locales`), `domain/versions.py` (`content_locales_of` — отметки локалей черновика), `domain/languages.py:190-194`
  (у пары с курсом смена `ui_locales` → 422 `PAIR_INVALID {field: "ui_locales"}`); memory —
  `domain/pairs.py:189-192` (`PairCtx.content_locale` для **любой** пары, в том числе английской) и
  `domain/review.py:380, 483` (локаль переводов в «Повторении» и «Учить»). До спринта 11 поле никто не читал
  (INTERNAL_API §15 п. 1), но старая админка давала его менять флажками
  (`git show main:apps/admin-web/src/screens/langs/Langs.tsx:362`).
- Сценарий: если у `ru-en` (или `ru-zh`) в prod `ui_locales` ≠ `["ru","uz"]` (например, `["ru"]`): после выкладки
  каждая новая версия английского урока, набора, сценария с UZ-текстами → 422 `CONTENT_INVALID` `LOCALE_NOT_ALLOWED` —
  методисты не публикуют английский контент; ученики английского с узбекским интерфейсом получают в «Повторении дня» и
  «Учить» варианты-переводы по-русски; готовность пары в админке считается по одной локали. Исправить поле в админке
  нельзя — новая защита К5 отвечает 422 `PAIR_INVALID` (у пары есть курс); остаётся только SQL. Нарушено: R3 / AT-142.
- Предложение: в DEPLOYMENT §17 «До мержа» — проверка только чтением `SELECT pair_id, ui_locales FROM
  catalog.language_pairs` (ожидание: `ru-en`, `ru-zh` — `["ru","uz"]`); надёжнее — 0009 приводит `ui_locales` пар
  `ru-en` и `ru-zh` к `["ru","uz"]`, если они другие (до спринта 11 поле ни на что не влияло — замена безопасна), с
  записью в журнал миграции.

## 🟢 Мелочи

| № | Находка | Исполнитель |
|---|---|---|
| 4 | У потока R нет рычага выключения: `finish` любого урока (en, zh, uz, classic и micro) строит `summary.check` и сразу пишет ошибки в очередь повторения (`sessions.py:1473-1477`), `/fix` открыт всегда; при сбое (неверная отметка, исключение в `lesson_check.build` на редкой версии урока) выключить можно только откатом lessons + BFF + Mini App, а `finish` — главный путь английского. Предложение: настройка lessons `LESSON_CHECK_ENABLED` (по умолчанию true; false — `check: null`, `/fix` → 409 `NOTHING_TO_REVIEW`) и пункт в откате §17; в «Порядок» §17 — проверка R на prod-аккаунте (урок en до итогов, «Исправить ошибки», детский профиль) | C (lessons) + I |
| 5 | Нормализация ввода расходится: lessons `normalize_gap` (`content.py:143-153`) снимает кавычки и скобки по краям, assessment (`rules.py:256-263`) — нет; `uz_key` не снимает концевые `, ; :` (`uz.py:123-134`, проверено: `uz_key("kitobni,") != uz_key("kitobni")`), а английский путь и memory (`normalize.py:44`) снимают. Итог: отметка «Проверки урока» может смениться после оценки, а запись очереди повторения из `finish` остаётся у задания, которое assessment засчитал. Предложение: один `normalize_gap` в py-common для lessons и assessment; в `uz_key`/`uzKey` — и концевые `, ; :` (с тест-векторами) | 0 (py-common) + C |
| 6 | `AudioStore.put` (`store.py:110-137`): проверка `target.is_file()` и лимита не атомарна с записью — два прогрева одного файла параллельно (`warm_uz.py --all-voices --concurrency ≥ 2` при `uz-UZ-m` без своего голоса: два варианта → один `voice_key` и путь) пишут файл дважды и дважды прибавляют `files`/`bytes` → 507 `STORE_FULL` раньше реального лимита; лимит не резервируется. Предложение: резерв байтов под блокировкой до записи, учёт только если `os.replace` создал новый файл; в `warm_uz.collect` — дедупликация по фактическому голосу | E (tts) |
| 7 | `POST /internal/v1/speech/prepare` (`api.py:218`) принимает любой текст от издателя `telegram-bff`, а закрытый ключ BFF на время прогрева лежит на машине сотрудника (`railway run --service telegram-bff`): с ним том (2 ГБ) заполняется произвольным текстом, прогрев встаёт на 507. Предложение: отдельный издатель для прогрева (`tts-warm`) со своим ключом или (TECH_DEBT) приём только текстов опубликованного контента по хешам из catalog | E (tts) |
| 8 | Поиск в словаре memory (`cards.py:597-598`): `canon(q)` сохраняет только явный тутук, поэтому «mo'jiza» → «moʻjiza» (проверено) не находит карточку «moʼjiza» (контент пишет тутук). Предложение: для `uz` искать по ключу карточки (`Card.key LIKE uz_key(q)`) | D (memory) |
| 9 | Проверка языка `*_uz` (`safety.py:217-224` `uz_text_ok`) пропускает английский без слов списка и турецкую латиницу: `uz_text_ok("Good morning! Nice weather today.")` и `uz_text_ok("Günaydın, nasılsın?")` — `True` (проверено). Предложение: `script_issue == "foreign_letter"` → `wrong_language`; доля английских слов — по словарю частотных слов, а не служебных (дополнение к записи TECH_DEBT про `it`) | E (ai-gateway) |
| 10 | Срок хранения: ответ ученика в `summary.check` стирается через `TEXT_RETENTION_DAYS` (`tick.py:92-104`), но исходник — `lessons.steps.answer` шагов `item` (введённый `gap_fill`) — нет: `tick.redact` стирает только `open_answer` (`tick.py:86-88`). Политика прежняя (закрытые задания), но контракт `bff.ts` «Ответ ученика через TEXT_RETENTION_DAYS — null» верен только для ответа API. Предложение: стирать и текстовые ответы шагов `item` (`gap_fill`) или уточнить формулировку | C (lessons) |
| 11 | BFF отдаёт `VOICE_UNAVAILABLE` как есть и для китайского (`routes/speech.ts` — `VOICE_CODES` без проверки варианта), раньше китайский получал `SPEECH_UNAVAILABLE`; контракт `SpeechRequest` описывает коды только для `uz-*`. Mini App (старый и новый) откатывается на голос устройства при любой ошибке — вреда нет. Предложение: дописать в контракт или ограничить `UZ_VARIANTS` | F (BFF) |

## Проверено без замечаний

- **Миграции.** `git diff --name-status main...HEAD -- '*/migrations/versions/*'` — только `A` (catalog 0009, 0010;
  diagnostics 0005; ai-gateway 0011; experience-config 0014), файлы, существовавшие в main, не менялись. 0009 — только
  данные, повтор безопасен, строку языка `uz` и пару `ru-uz`, правленные сотрудником, трогает минимально (`variants`;
  `ui_locales` + `audiences`), `en.tts` — только при значении сида 0002. 0010 — только полный сид: каталог есть, но нет
  `course.json`, файла потока или модуля — `UzSeedIncomplete` с перечнем (`missing_seed_parts`); проверка
  `apply_seed` с локалями пар и тестовым прогоном графов; имена `load_zh_seed` / `zh_entries` / `ZhSeed` для 0008
  сохранены (`seed.py`). diagnostics 0005 — банк `dx-uz-adult.v1.json` закоммичен (405ee00) и попадает в образ
  (`Dockerfile`: `COPY services/diagnostics/migrations`). ai-gateway 0011 — замена CHECK `ck_agents_id` (модель —
  `ALL_AGENT_IDS`, один CHECK), строки `ON CONFLICT DO NOTHING`, черновики накладкой; реестр 0001 заморожен. 0014 — три
  заметки; курсор ленты с микросекундами, `decode_feed_cursor` читает и прежний формат. DDL нет нигде — блокировок
  больших таблиц нет.
- **Английский и китайский не изменились (R3, AT-142).** lessons: для `en` `_pair_lang` не читает `ui_locales` и `voice`
  (`sessions.py:286-293`), `plan.lang` / `plan.locales` пишутся только у не-умолчаний, `target_language` в запросе оценки
  — только у не-en; ai-gateway: выбор агента по `LANG_AGENTS`, английские и китайские агенты, версии и кейсы не тронуты;
  memory: `_lang_stats` у китайского прежний (`listen` и `content_locale` не пишутся), ключ карточки английского —
  прежний `normalize`; tts: пути en/zh не менялись; BFF: `voice`, `ui_locales` — `Type.Optional`. Поиск ветвей «zh или
  en» (`"zh" if`, `is_zh`, `== "zh"`) по lessons, memory, assessment, catalog, ai-gateway, tts, BFF — оставшиеся ветви
  относятся к пиньиню и склейке без пробелов, узбекский в английский путь не уходит. **Осознанные изменения для всех
  языков (поток R, запрос ученика):** `LessonSummary.check`, очередь повторения — сразу при `finish`, R2-01 — пометка
  «видел ответ» и после проверки без оценки (ожидание `test_ls_review_fixes.py:197-209` изменено с объяснением),
  английский `normalize_gap` в повторении, проверке уровня и дуэли — `’ = '` и полноширинные знаки, как в assessment.
- **Апострофы и сравнение (К2, AT-134).** Один модуль `tilhero_common.uz`; Python и TS совпадают (явный список пробелов,
  категории Unicode по кодовым точкам), общие векторы зелёные с обеих сторон (176 / 174). Ключ одинаков у catalog
  (`text.form_key`/`normalize` для `uz`), memory (`card_key`, `word_key`, `check_gap`, `compare`), lessons
  (`normalize_gap(…, "uz")`, `micro.grade`), assessment (`_gap_key`, порядок слов, цитата оценщика по `uz_key`), tts
  (`normalize_uz` → `canon`; «O'zbekiston» / «Oʻzbekiston» — один sha256), ai-gateway (`canon` полей изучаемого языка до
  проверок). `moʼjiza` контента и `mo'jiza` ученика совпадают; `on` вместо `oʻn` — неверно (lessons, assessment) и «почти»
  с оценкой `hard` (memory, `_almost_apostrophe`). Формы словаря: catalog перенормализует присланные memory ключи
  (`by_forms`), memory сравнивает своим ключом — расхождения запятых в фразах не влияют.
- **К5.** Локаль контента сессии (`content_locale`) — в `_meaning_unit`, `make_item`, `glosses`, `tip_text`,
  `assemble_source`, подсказках, `lesson_check` (`instruction`, `rule`), memory (варианты, повтор карточки), ИИ
  (`explain_locale` коуча, `locale` оценщика — `ru`; `*_uz` с другой локалью — 422 `CONTEXT_INVALID`); `simpler` кладёт
  текст ИИ в обе локали. catalog: `LOCALE_NOT_ALLOWED`, отметки локалей по паре, защита `ui_locales`; learning-plan
  (`snapshot.Localized.uz` может быть пустым), admin-bff (`GLOSS.uz` — `str(0, 80)`), diagnostics (инструкция только RU),
  BFF (`Localized` без `minLength`) пустой `uz` не отбрасывают. Строгие `uz` с `min_length=1` остались только у вывода
  агентов и заказов billing — контент `ru-uz` туда не попадает. Исключение — 🟡 1.
- **К7.** `voice` пары = `languages[target].tts.provider` (`languages.pair_directory`); lessons — `listen_choice` только у
  `uz` с `server`, план фиксируется при старте, повтор слова (`rq_kind`) никогда не «на слух»; memory — `stats.listen`
  (повтор карточки с ошибкой по тому же правилу); tts — `TTS_UZ_ENABLED=false` → 503 `VOICE_UNAVAILABLE`, промах при
  `TTS_UZ_LIVE=false` и живой синтез дольше лимита → 503 `VOICE_NOT_PREPARED`, готовый звук (Redis, хранилище) отдаётся и
  при недоступном движке, сбой загрузки движка не фатален, `TTS_UZ_ENGINE=fake` в stage/prod — ошибка запуска;
  `/health/voices` — без текстов. BFF передаёт оба кода 503 как есть, Mini App сужает режим озвучки только для `uz`.
- **Поток R.** `POST /internal/v1/sessions/{id}/fix`: источник — `own()` (чужая → 404 `SESSION_NOT_FOUND`), только
  завершённый с `check.can_fix`, `Idempotency-Key` обязателен (`_request_hash("fix", id)`, повтор ключа — та же сессия,
  другой источник — `IdempotencyReused`), одна активная сессия под блокировкой ученика (`_insert` → 409
  `SESSION_ACTIVE`). `finish` урока — под блокировкой, повтор идемпотентен, `evaluation.apply` сохраняет
  `summary.check` (копирует `summary`), очередь повторения — upsert одной открытой записи. «Исправить ошибки» — kind
  `review`, `practice_only`, без assessment и ИИ; kind `review` не в `LESSON_KINDS` gamification — наград за цепочку
  исправлений нет. Наружу у верного задания нет ни ответа, ни типа ошибки (lessons `view` и BFF `checkView`). Совместимость
  выкладки: старый BFF + новый lessons — лишнее поле `check` допустимо (`check.ts`: дополнительные свойства разрешены,
  ответ сериализуется по схеме BFF); новый BFF + старый lessons — `LessonSummaryDomainSchema.check` необязательное
  (`null`), кнопки нет; откат lessons при активной сессии «Исправить ошибки» — старый код ведёт её как обычный повтор с
  оценкой.
- **Безопасность.** `/speech/prepare` — `InternalAuth({"telegram-bff"})`, BFF его не проксирует; `PrepareIn`
  `extra="forbid"`, только `uz-*`, ≤ 2000 → нормализация ≤ 400; путь хранилища — только `[A-Za-z0-9._-]` и sha256 по
  шаблону (обхода каталога нет). tts → `tts-uz`: `ServiceClient` с внутренним JWT (издатель `tts`, aud `tts-uz`), без
  повторов, circuit breaker, ответ чужой модели (`X-TTS-Model`) не кешируется. Свободный ответ `uz` — 422 при кириллице и
  иероглифах до ИИ, `canon()` перед агентом; цитата оценщика с кириллицей отбрасывается, сверка — после канона обеих
  сторон; «sertifikat» ловится. В логах tts, lessons, warm-скрипта — длины, коды, голоса, без текстов.
- **Дуэли и пары.** `duels_available = pair in DUEL_PAIRS and pair not in NO_DUEL_PAIRS`: заданный в prod
  `NO_DUEL_PAIRS=["ru-zh"]` работает как прежде; не заданный — по умолчанию `[]`, `ru-zh`/`ru-uz` закрыты списком
  `["ru-en"]`; проверка — после повтора ключа (тот же ключ с другим телом — по-прежнему 422). Дети не видят и не
  выбирают `ru-uz` (аудитории пары в learning-plan, контент `teens, adults`, тест диагностики только `adults`); BFF ищет
  пару занятия по `source` (`ru-uz`, а не `en-uz`).
- **Контракты и CI.** `packages/contracts` добавлен в матрицу vitest CI; `LessonCheck` ↔ `LessonCheckSchema`
  (`assertSame`), `PairVoice`, `TargetLanguage`, `VOICES` сверены; ruff и mypy (как в CI) зелёные.

## Раздел по DEPLOYMENT §17

**Полнота.** Есть: миграции с длительностью 0010 и условием полного сида, файл банка 0005 как условие мержа, переменные
tts / memory / gamification с поведением по умолчанию, закрепление фронта, том `/data/tts`, окно «`ru-uz` видна всем»,
шаг голоса отдельно, experience-config последним, агенты `*_uz` — шаг владельца, откат без миграций вниз с причинами.
Не хватает:
- права на том для процесса tts (UID 10001) и его размер — 🟡 2;
- проверки `ui_locales` пар `ru-en` / `ru-zh` до мержа — 🟡 3;
- проверки потока R после Mini App (урок en до итогов → блок «Проверка» → «Исправить ошибки» → «Исправлено N из M»;
  детский профиль) и способа выключить R без отката кода — 🟢 4;
- (мелко) в п. 1 «Проверить» — что делать при `uz_store: error` (см. 🟡 2), а не только причина.

**Порядок.** Верен. «assessment и ai-gateway не позже lessons» в Railway при одном мерже не обеспечить (домены
выкладываются одновременно), но окно безопасно: до шага 2 занятий `ru-uz` нет (пара переводится в `planned`, а старый BFF
занятие с `lang: "uz"` не пропустит — 503 по кодеку). Остаточный риск окна «0010 выполнена → `planned` в админке»: старый
BFF и Mini App показывают «Узбекский» всем (дети выбрать не смогут — learning-plan проверяет аудитории), взрослый,
успевший переключиться, получит 503 на уроке до шага 2 и 409 `PAIR_NOT_AVAILABLE` после `planned`. Окно можно убрать
совсем: 0010 публикует курс, но оставляет `ru-uz` в `planned`, а `published` ставит владелец на шаге 2 (сейчас это и так
ручной шаг) — e2e `scenario_uz.py` тогда публикует пару сам.

**Риски выкладки.**
- 0010 — долгая (66 уроков и 66 тестовых прогонов графов); у 0008 с 72 уроками preDeploy уложился — ⚠️ замерить время.
- Голос (шаг 4) зависит от сервиса `tts-uz` вне репозитория: его `InternalAuth({"tts"})`, aud `tts-uz`, отсутствие
  исходящих вызовов и заголовок `X-TTS-Model` проверить при его выкладке (⚠️).
- Прогрев берёт тексты сида из репозитория (TECH_DEBT): правка контента в админке после выкладки звучит живым синтезом
  или не звучит.
- Откат: `ru-uz` → `planned` + SCAN/DEL `<prefix>pair:*` — верно; заметки `s11-check*` в архив — отдельно от `s11-uz` —
  верно; откат доменов при активных сессиях `uz` поведёт их английским путём (описано).

## Что подтвердить вне кода (⚠️)

- Права тома Railway для tts (UID 10001) и размер тома на текущем плане (🟡 2).
- `catalog.language_pairs.ui_locales` пар `ru-en` и `ru-zh` в prod (🟡 3).
- Переменные prod `NO_DUEL_PAIRS`, `DUEL_PAIRS`, `PAIR_COURSES` (DEPLOYMENT §17 «До мержа» п. 4).
- Длительность 0010 на prod.
- Сервис `tts-uz` (поток V): внутренняя аутентификация и контракт — при его выкладке.
