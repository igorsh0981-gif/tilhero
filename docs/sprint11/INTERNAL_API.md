# Спринт 11 «Узбекский язык» — контракты

Формы — в `packages/contracts/src/{content,bff,admin,ai}.ts` (раздел «Спринт 11» в каждом файле), новый модуль
`packages/contracts/src/uz.ts` и его зеркало `packages/py-common/src/tilhero_common/uz.py` (§2). Как в спринте 10:
новые поля — **необязательные со значениями по умолчанию**; где пара не передана — `ru-en`; английский и китайский
работают байт-в-байт как раньше (R3, AT-142). Новых сервисов нет.

## 0. Термины
- **Целевой язык пары** — `pair.target`: `en | zh | uz` (справочник catalog `GET /internal/v1/pairs`). Без справочника
  — суффикс кода пары (`ru-uz` → `uz`), как уже делают memory и telegram-bff.
- **Текст на изучаемом языке** — поля `en`, `*_en` (К1). Для `uz` — узбекская латиница в каноне; новых полей
  транскрипции и разбиения (`pinyin`, `tokens`) у `uz` нет.
- **Канон апострофов** (К2): `ʻ` U+02BB — в `oʻ`, `gʻ` (и `Oʻ`, `Gʻ`); `ʼ` U+02BC — тутук белгиси (`sanʼat`,
  `maʼno`, `moʼjiza`). **Апострофоподобные знаки ввода**: `'` U+0027, `‘` U+2018, `’` U+2019, `` ` `` U+0060,
  `´` U+00B4, `ʻ` U+02BB, `ʼ` U+02BC.
- **Ключ сравнения узбекского** — `uz_key(text)` (§2): NFC → канон апострофов **по позиции** (после o/g — `ʻ`, иначе
  `ʼ`; знак в начале слова — кавычка, отбрасывается) → нижний регистр → схлопнутые пробелы → без концевых `. ! ? …`
  и кавычек по краям. Обе стороны сравнения (ключ контента и ввод ученика) проходят один и тот же `uz_key`, поэтому
  `moʼjiza` из контента и `mo'jiza` ученика совпадают.
- **Локали контента пары** — `pair.ui_locales` (К5): `ru-en`, `ru-zh` — `["ru","uz"]`, `ru-uz` — `["ru"]`. Это
  языки **текстов ученику внутри курса пары** (переводы, объяснения, инструкции заданий), а не языки интерфейса Mini
  App. Видимость пары от них не зависит. Локаль вне списка в контенте пары — **пустая строка** (форма `Localized`
  `{ru, uz}` не меняется).
- **Локаль контента сессии** — `content_locale(locale, pair) = locale, если она в ui_locales пары, иначе
  ui_locales[0]`. Для `ru-uz` — всегда `ru`. Ей выбираются переводы в вариантах ответа и `explain_locale` / `locale`
  ИИ; сессия по-прежнему хранит локаль интерфейса.
- **Голос пары** — `voice: "server" | "device" | null` = `languages[target].tts.provider` (null — `tts` не задан).
  Для не-английских пар это рычаг «есть ли озвучка» (К7, §6.1).
- **Основа слова** (К3) — только для проверки сида и словаря (§3.4); уроки и повторения словоформы не разбирают.

## 1. Что уже общее и что зашито — разбор кода (main 745b76c)
### 1.1 Уже обобщено в спринте 10 (не трогаем; подтверждаем тестом на третьей паре)
- Активная пара — `plan.course_pair` (learning-plan: CHECK по шаблону пары, `PATCH` с проверкой аудиторий,
  старт новой пары с `level_start`), кеш «пара|версия» в BFF (`services/telegram-bff/src/pairs.ts`).
- `GET /v1/languages`, `PUT /v1/languages/active`, `SESSION_ACTIVE`, `PAIR_NOT_AVAILABLE`, аудитории пары
  (`audiences`), сортировка пар, `choice_after_age`, `features` (`fullFeatures(target) = target === "en"` — у `uz`
  все пять `false`), отказ дуэлей/уроков вдвоём/медиа/чтения по `fullFeatures` в BFF.
- Траектория, «Все уроки», рабочий уровень, «Проверить уровень» (фильтр последней полосы — learning-plan
  `curriculum.py`), «Слишком сложно» по паре урока, `SCENARIO_PAIR_MISMATCH`, словарь/повторение/наборы по `pair_id`.
- Целевой язык сессии/контента берётся из справочника пар (catalog `pair_targets`, lessons `PairInfo.target`, memory
  `pairs.resolve`), уведомления получают пару плана в событиях learning-plan (`tick.py`).
- Mini App: «Мои языки» и переключатель в шапке работают с N парами (`languageSwitch.tsx`, `MyLanguages.tsx`),
  онбординг спрашивает язык при `> 1` доступной паре, `l(label)` = `label[lang] || label.ru` — запасной RU уже есть.
- Тексты по локали на сервере в большинстве мест уже с запасом RU: lessons `micro.gloss()`, memory `_gloss_text()`.

### 1.2 Зашито под `zh`, под «en или zh» или под две пары — меняется
Шаблон проблемы почти везде один: `"zh" if target == "zh" else "en"` — `uz` молча уходит в английский путь (голос
`en-GB`, английские буквы-названия, английские сокращения, сравнение без канона апострофов).

| Где | Сейчас | Что меняется (§) |
|---|---|---|
| py-common | — | новый `tilhero_common/uz.py`: канон, `uz_key`, проверки письма, основа (§2) |
| contracts `content.ts` | `Voice` = en-GB, en-US, zh-CN, zh-CN-m | + `uz-UZ`, `uz-UZ-m`; смысл `ui_locales` (§3.2) |
| contracts `bff.ts` / `ai.ts` | `TargetLanguage = "en" \| "zh"`; `AgentId` + `*_zh` | + `"uz"`; + `*_uz`; `MyLanguages.pairs[].voice` (§8) |
| contracts `admin.ts` | `ContentIssueCodeZh`, `ContentWarningCode = PINYIN_SUSPECT` | + `ContentIssueCodeUz`, предупреждения uz (§3.4) |
| contracts | — | новый `src/uz.ts` (+ экспорт `./uz`) и `uz-text-cases.json` — общие тест-векторы (§2) |
| catalog `domain/text.py` | `Lang = "en" \| "zh"`; `APOSTROPHES` сводит `ʼ` к `'`, `ʻ` не трогает | `Lang` + `uz`: нормализация через `uz_key`, токены с `ʻ ʼ` как буквами (§3.4) |
| catalog `domain/validation.py` | `target_of()`: zh или en; `VOICE_PREFIX` en/zh; `locale_issues()` и `LOCALE_NOT_CHECKED` — всегда RU+UZ | uz-правила; локали контента по паре; `LOCALE_NOT_ALLOWED` (§3.3, §3.4) |
| catalog `domain/versions.py`, `domain/seed.py` | отметка проверки и сид — `{"ru":"checked","uz":"checked"}`, обе обязательны | по локалям контента пары (§3.3) |
| catalog `domain/languages.py` | готовность пары: `locales_checked_pct` по RU и UZ; `pair_view` без `voice` | по локалям пары; `voice` в справочнике; защита `ui_locales` (§3.1, §3.6) |
| catalog `domain/glossary.py` | `pair_lang()`: zh или en; поиск формы — точный | uz; поиск по основе для uz (§3.5) |
| catalog `domain/seed.py` | `load_zh_seed()` / `zh_entries()` (`ZH_DIR`) | общий загрузчик языка; имена для 0008 сохраняются (§3.7) |
| catalog миграции | 0002: `uz` без голоса, `ru-uz` planned, `ui_locales ["ru","uz"]`; `en.tts.provider = "device"` (устарело с релиза 4.1) | 0009, 0010 (§3.1, §3.7) |
| lessons `domain/sessions.py` | `_lang()`: zh или en; `micro` всегда только для zh; `plan.lang` только `"zh"`; `_meaning_unit()` берёт `gloss[locale]` без запаса | язык `uz`; `micro` для любой не-en пары; локаль контента (§4.1) |
| lessons `domain/flow.py` | `lang(s)`: `"zh"` или `"en"`; реплики «Повторите» / «Давайте выберем» — EN или ZH | `plan.lang` как есть; узбекские реплики; ИИ с `target_language: "uz"` (§4.1) |
| lessons `domain/micro.py` | `speech_text()` читает «A, B, C» английскими названиями букв; `find_keyword()` — граница `[A-Za-z'’]`; `assemble_source()` требует перевод на RU **и** UZ | названия букв — только en; граница с `ʻ ʼ`; переводы по локалям контента; шаги «на слух» по голосу пары (§4.1) |
| lessons `domain/content.py` | `VOICES` en/zh; `normalize_gap()` без апострофов; `lang` у задания только zh | `VOICES["uz"]`; `uz_key`; `lang: "uz"` (§4.1) |
| lessons `domain/checks.py`, `levels.py` | последняя полоса пары — `LEVEL_CHECK_NOT_AVAILABLE` только для zh | для любой не-en пары (§4.1) |
| lessons `catalog.py` | `PairInfo(pair_id, status, course_id, target)` | + `ui_locales`, `voice` (§4.1) |
| assessment `schemas.py`, `domain/rules.py` | `target_language: Literal["en","zh"]`; апострофы `’ ‘ ʼ ` → `'` | + `uz`: сравнение через `uz_key` (§4.2) |
| diagnostics `testdef.py` | инструкция — обязательно `{ru, uz}`; письмо текстов не проверяется | для пары `*-uz`: только RU, проверки латиницы и апострофов (§4.3) |
| diagnostics миграции | 0004 читает `seed/zh/*.json` | 0005 — `seed/uz/*.json` (§4.3) |
| memory `domain/normalize.py` | апострофы ``’ ‘ ` ʼ`` → `'`, `ʻ` не трогает; английские сокращения | для uz — `uz_key`, без сокращений; «почти» при пропущенном апострофе (§5.2) |
| memory `domain/pairs.py`, `review.py`, `tasks.py`, `settings.py` | `PairCtx.zh`; голос задания — `review_voice` (EN) или `review_voice_zh`; произношение недоступно только zh; `PAIR_COURSES` без `ru-uz` | язык пары, `REVIEW_VOICE_UZ`, «на слух» по голосу пары, произношение — только en (§5.2) |
| memory `domain/explanations.py` | коды ошибок — английская грамматика | + коды узбекской грамматики (§5.2) |
| notifications `templates.py` | `TargetLanguage = "en" \| "zh"`, `language_of_pair()` знает только zh | + uz (§5.3) |
| gamification `settings.py` | `NO_DUEL_PAIRS = ["ru-zh"]` | список разрешённых `DUEL_PAIRS = ["ru-en"]`, `NO_DUEL_PAIRS` пуст (§5.4) |
| learning-plan | общее | кода нет, тесты третьей пары (§5.1) |
| tts | `Variant` en/zh; китайский — Kokoro; кеш — Redis с TTL 30 дней; `/health/voices` en, zh | голос `uz-UZ` за интерфейсом модели, постоянное хранилище, `prepare`, рычаги (§6) |
| ai-gateway `contracts.py`, `registry.py`, `safety.py`, `messages.py`, `providers/fake.py` | `ZH_AGENTS`, `agent_language()`: zh или en; проверки zh | словарь агентов по языку, `*_uz`, проверки uz, миграция 0011 (§7) |
| telegram-bff `schemas.ts`, `routes/speech.ts`, `routes/content.ts` | `TargetLanguage`/`Voice` без uz; `ZH_VARIANTS`; `sessionOfOtherPair()` ищет пару занятия как `rows.find(p => p.target === target)` — для uz первой найдётся `en-uz` (planned) | uz в кодеках и речи; `voice` в «Мои языки»; поиск пары занятия — опубликованная с тем же `source` (§8) |
| Mini App `domain/zh.ts`, `state/study.ts`, `i18n/index.tsx` (`byTarget`), `tg/speech.ts`, `ui/zh.tsx` | `Target = "en" \| "zh"`; ключи `*.zh`; голос устройства — en или zh | общий `Target`, ключи `*.uz`, голос по языку, `lang="uz-Latn"`, быстрые клавиши (§9) |
| Mini App `screens/diagnostics/ItemView.tsx`, `screens/onboarding/Onboarding.tsx`, `screens/lessons/Roleplay.tsx`, `screens/memory/*` | язык задания диагностики — по иероглифам, голос `en-GB`; заметки онбординга en/zh | язык — по паре; ввод с `UzKeys` (§9) |
| admin-bff `schemas.ts` | `AGENT_IDS` с `*_zh` | + `*_uz` (§10) |
| admin-web `screens/content/{text,model,wordSets,refs,fields,zh}.ts(x)`, редакторы, `screens/langs/Langs.tsx`, `screens/news/catalog.ts` | `TargetLang = "en" \| "zh"`; `VOICE_SWAP` en↔zh; поля UZ всегда | uz-проверки-зеркала, скрытые UZ-поля для `ru-uz`, голоса, иллюстрация s11 (§10) |
| experience-config | 0013 `s10-zh` | 0014 `s11-uz` (§11) |
| infra/e2e `scenario_content.py` | C04 и C18 берут `ru-uz` как неопубликованную пару (409 / 422 PAIR_NOT_READY) | неопубликованная пара — `ru-kk` (§13) |
| infra/e2e | `scenario_zh.py`, `run_local.sh zh` | `scenario_uz.py`, `run_local.sh uz`, стенд tts с fake-голосом uz (§13) |
| infra/railway | tts без тома | кода нет; том `/data/tts` и память — шаг выкладки (§14) |

## 2. Общий модуль узбекского текста
Один источник правил для всех сервисов (иначе ключ карточки memory, форма словаря catalog и проверка ответа
assessment разойдутся). Python — `tilhero_common.uz` (py-common), TypeScript — `@tilhero/contracts/uz`; одинаковость
проверяют общие тест-векторы `packages/contracts/uz-text-cases.json` (тест py-common и vitest admin-web читают один
файл).
| Функция | Что делает |
|---|---|
| `OKINA = "ʻ"`, `TUTUK = "ʼ"`, `APOSTROPHE_LIKE` | константы §0 |
| `canon(text)` | NFC; апострофоподобный знак: в начале слова (перед ним не буква) — убрать; после `o O g G` — `ʻ`; после другой буквы — `ʼ`. Регистр сохраняется |
| `uz_key(text)` | ключ сравнения (§0) |
| `strip_apostrophes(key)` | ключ без `ʻ ʼ` — только для «почти верно» (§5.2) |
| `script_issue(text)` | `None` или причина: кириллица; буквы вне узбекской латиницы (`ş ğ ç ö ü ı` и любые с диакритикой); иероглифы |
| `script_suspect(text)` | предупреждение: `c` не в `ch`, буква `w` (бывают только в именах и брендах) |
| `apostrophe_issues(text)` | ошибки: не-канонический знак (``' ‘ ’ ` ´``); `ʻ` не после o/g. Предупреждение: `ʼ` после o/g вне списка исключений (`moʼjiza`, `moʼtadil`, `moʼmin`, `moʼl`, `moʼjaz`, `moʼtabar`) |
| `stems(word)` | варианты основы для К3 (§3.4) |
| `contains_word(text, word, forms=())` | есть ли слово в тексте с учётом аффиксов (§3.4) |

## 3. catalog
### 3.1 Язык и пара (миграция `0009_uz_language`)
- Язык `uz` (строка уже есть с 0002, `active`): `variants ["uz-UZ"]`, `tts null` (К7 по умолчанию: голос включает
  владелец после проверки модели, §14), `asr null`, `limitations` «Озвучка — после выбора модели; проверки
  произношения нет». Строку, изменённую сотрудником, миграция не трогает, кроме `variants`.
- Пара `ru-uz`: `ui_locales ["ru"]` (К5), `audiences ["teens","adults"]` (К11), `explanation_locales ["ru"]`, статус
  остаётся `planned`, `course_id null` — публикует 0010. Пару уже правили в админке — меняются только `ui_locales` и
  `audiences` (как 0007 с `ru-zh`).
- Язык `en`: `tts.provider` `device` → `server`, только если строка равна значению сида 0002 (с релиза 4.1 английский
  озвучивает tts; поле до спринта 11 никто не читал — теперь из него строится `voice`).
- Защита К5: `PUT /admin/v1/language-pairs/{id}` у пары с курсом — смена `ui_locales` → 422 `PAIR_INVALID
  {field: "ui_locales"}` (локали меняются только вместе с контентом).

### 3.2 Модель контента (`content.py` ↔ `content.ts`, раздел «Спринт 11»)
- `Voice` += `"uz-UZ" | "uz-UZ-m"` (`ScenarioCharacter.voice`): у модели с одним диктором оба варианта звучат одним
  голосом (§6.2), контент от этого не зависит.
- Других полей нет (К1). `ui_locales` в `LanguagePair` — комментарий о смысле §0.

### 3.3 Локали контента (К5)
Контент курса пары (курс, модуль, урок, навык, набор слов — по паре курса; сценарий — по `pair_id`; статьи словаря
пары) проверяется **по локалям пары**:
- `LOCALE_MISSING`, `LOCALE_SCRIPT`, `LOCALE_NOT_CHECKED`, отметка проверки сотрудником (`versions.py`), готовность
  пары `locales_checked_pct` — только по `ui_locales`;
- текст в локали вне `ui_locales` — ошибка **`LOCALE_NOT_ALLOWED`** «Для пары ru-uz тексты ученику — только на
  русском: перевод на узбекский выдаёт ответ (К5). Очистите поле UZ»;
- отметка локали вне пары не требуется; в `locale_checks` хранится `checked` (ставит система), чтобы старые читатели
  не показывали «не проверено»; админка такую отметку не показывает;
- рубрики (общие для курсов) и `title` самой пары — тексты интерфейса, остаются RU+UZ.
`RefContext` получает `pair_locales: dict[pair_id, list[str]]` (рядом с `pair_targets`).

### 3.4 Проверки контента с целевым языком `uz` (AT-140)
Где «текст изучаемого языка»: `KeyWord.en/example_en`, `Example.en`, `ControlItem.prompt_en/options/answer`
(строки), `ScenarioNode.line_en`, `ScenarioTransition.examples_en`, `ScenarioCharacter.name`, `WordSetWord.en/forms/
example_en`, `GlossaryEntry.lemma/forms/example_en`.
| Код | Что | Тип |
|---|---|---|
| `UZ_APOSTROPHE` | `apostrophe_issues()` — не-канонический апостроф или `ʻ` не после o/g | ошибка |
| `UZ_SCRIPT` | `script_issue()` — кириллица, иероглифы, чужие буквы (заменяет `LOCALE_SCRIPT` «EN-текст кириллицей») | ошибка |
| `EXAMPLE_NO_WORD` | у слова урока и набора — пример без слова с учётом аффиксов (ниже) | ошибка |
| `UZ_SCRIPT_SUSPECT`, `UZ_APOSTROPHE_SUSPECT` | `script_suspect()`, `ʼ` после o/g | предупреждения (в `warnings` сухой проверки, публикацию не блокируют) |
| `VOICE_MISMATCH` | голос персонажа не `uz-*` (`VOICE_PREFIX["uz"] = "uz-"`) | ошибка |
| `FORMS_INVALID` | форма слова набора — не uz-текст по правилам выше; `irregular` для uz — `CATEGORY_MISMATCH` (как zh) | ошибка |
| `LOCALE_NOT_ALLOWED` | §3.3 | ошибка |

**Слово в примере (К3).** `contains_word(example, word, forms)`: оба — `uz_key`; варианты слова через « / » и
`forms`; у многословного слова все слова, кроме последнего, совпадают точно, последнее — по основе. Формы — у слова
набора свои `forms`; у ключевого слова урока своих форм нет (`KeyWord` не меняется, К1) — берутся `forms` того же слова
(по `uz_key`) в наборах слов курса (`RefContext.word_forms`, последние и опубликованные версии наборов; интеграция).
Основы `stems(w)`: само слово; глагол на `-moq` — без `-moq` (`oʻqimoq` → `oʻqi`, `demoq` → `de`); конечные `k` → `g`
и `q` → `gʻ` (`yurak` → `yurag`, `qishloq` → `qishlogʻ`); выпадение гласной последнего слога у слов `…C[iua]C`
длиной ≥ 4 (`oʻgʻil` → `oʻgʻl`, `burun` → `burn`, `shahar` → `shahr`). Словоформа подходит, если начинается с основы и
основа не короче 3 знаков; основа короче — словоформа равна ей или основе с одним из коротких аффиксов (`ni ga da
dan ning lar im ing i si m miz ngiz man san mi`). Правило мягкое: ловит пример «не про то слово», а не грамматику.

Прочее без изменений: `ITEM_TYPE_NOT_ALLOWED` к uz не применяется (все четыре типа заданий, К4); счёт слов —
по пробелам и дефисам (`tez-tez` — одно слово); `en`-правила `LOCALE_SCRIPT` для изучаемого языка к uz не
применяются.

### 3.5 Словарь курса `ru-uz`
- Статьи строятся из ключевых слов и слов наборов (как zh); `gloss.uz` пустой; ключ формы — `uz_key`.
- Перевод по тапу (`POST /internal/v1/glossary/lookup`) для `uz`: точное совпадение, иначе **самая длинная форма
  статьи, с которой начинается словоформа** (≥ 3 знаков; `kitobni` → `kitob`), иначе «перевода нет». ИИ-статей для uz
  нет (memory не зовёт `gloss_word` для не-en — уже так).

### 3.6 Справочник пар
`GET /internal/v1/pairs` — у каждой пары `voice` (§0), `ui_locales` уже есть. Читатели: lessons, memory,
learning-plan, diagnostics, BFF (поле необязательное; нет поля — английская пара `server`, остальные `null`).

### 3.7 Сид `uz-core` (миграция `0010_seed_uz`)
- Загрузчик `load_lang_seed(seed_dir, lang)` / `lang_entries()` — обобщение `load_zh_seed` / `zh_entries` (**старые
  имена остаются** — их импортирует 0008). Каталоги `seed/uz/course.json` + `seed/uz/{a0_a1,a2,b1}/{modules,skills,
  lessons,scenarios,word_sets}.json`; частичный сид — как в 0008.
- Миграция: `ru-uz.course_id = uz-core` → публикация всего сида системным актёром (`apply_seed`, проверка §3.3–§3.4,
  тестовый прогон графов сценариев) → словарь `ru-uz` → `status published`. Повтор ничего не меняет. Откат — как 0008.
- Формат, объём и методика — §12.

## 4. lessons, assessment, diagnostics
### 4.1 lessons
- **Язык сессии**: `_lang()` → `pair.target`, если он в `{"en","zh","uz"}`, иначе `en`; `plan.lang` пишется для
  любого не-en языка, `flow.lang(s)` возвращает его как есть. Для `uz` формат всегда `micro` (К13): условия
  `lang == "zh"` → `lang != "en"` (`_parts`, старт урока).
- **Локаль контента** (§0) — для переводов в вариантах (`gloss(...)`, `_meaning_unit()` — сейчас `gloss[locale]`
  без запаса, при пустом `uz` варианты схлопнулись бы в один), для `assemble_source()` / `tip_text()` (только локали
  пары), для `explain_locale` коуча и `locale` оценщика. Интерфейсные тексты `loc(ru, uz)` остаются двуязычными.
- **Шаги**: английский путь (`meaning_choice`, `en_choice`, `listen_choice`, `match_pairs`, `assemble`, `gap_fill`
  выбором) + у каждого задания `lang: "uz"`. Без новых видов шагов и без миграции (`ck_steps_type` прежний).
  - «На слух» (`listen_choice`, озвучка во «знакомстве») — только если `pair.voice == "server"` на момент старта
    сессии (план фиксируется), иначе круг заданий на слово — `meaning_choice` / `en_choice` (К7, AT-133).
  - `speech_text()`: названия английских букв — только для `en`. Голоса — `VOICES["uz"] = ("uz-UZ", "uz-UZ-m")`.
  - Пропуск слова (`gap_fill`) и подсказки — по **точному** слову в примере (граница слова — буквы, цифры и
    `ʻ ʼ ' ’`); словоформа с аффиксом (`kitobni`) — пример идёт в сборку фразы. Разбор аффиксов в генерации шагов
    не делаем (Уточнение 3).
- **Проверка ввода**: `normalize_gap()` для `uz` — `uz_key` (повтор контрольных заданий `gap_fill`).
- **Проверка уровня**: последняя полоса пары — `LEVEL_CHECK_NOT_AVAILABLE` для любой не-en пары (сейчас только zh).
- **ИИ**: `context.target_language = "uz"` у conversation_partner и teaching_coach (без `*_pinyin`),
  `explain_locale = "ru"`; свободный ответ — `canon()` перед отправкой, текст с кириллицей → 422 `ANSWER_INVALID
  {field: "text", reason: "script"}` (К8 «латиницей»). Реплики персонажа при сбое ИИ — по-узбекски: «Kechirasiz, yana
  bir marta ayting.», «Keling, javoblardan birini tanlaymiz.»
- `catalog.PairInfo` += `ui_locales: tuple[str, ...] = ("ru","uz")`, `voice: str | None`; справочник недоступен —
  для `uz` локали `("ru",)`, голос `None`.

### 4.2 assessment
`EvaluationRequest.target_language: "en" | "zh" | "uz"` (по умолчанию `en`); у `uz` — `gap_fill` через `uz_key`,
`order_words` — через пробел (как en), оценщик `independent_evaluator_uz`, `locale` из запроса (lessons шлёт `ru`).
Выкладка — assessment не позже lessons (старый ответит 422 на `"uz"`).

### 4.3 diagnostics
- `testdef.validate`: у теста пары с целевым `uz` (по суффиксу `pair_id`) `instruction.uz` — пустая строка
  (`LOCALE_NOT_ALLOWED`), `ru` обязателен; `prompt_en`, `passage_en`, `audio_text_en` — `UZ_SCRIPT`,
  `UZ_APOSTROPHE`; варианты: кириллица допустима (переводы), латинские — `UZ_APOSTROPHE`; поля `*_pinyin` —
  `PINYIN_UNEXPECTED`.
- Миграция `0005_seed_uz_test` публикует `migrations/seed/uz/*.json` (копия схемы 0004; 0002 и 0004 не меняются).
- Банк `dx-uz-adult.v1` — §12.5. Аудирование: если у ученика нет ни серверного, ни голоса устройства, Mini App
  сообщает `listening-unavailable` (механизм уже есть) — область «аудирование» не оценивается (К7).

## 5. learning-plan, memory, notifications, gamification
### 5.1 learning-plan
Кода нет: пара, аудитории, старт с A0, самооценка онбординга — общие. Тесты на третьей паре: смена en → zh → uz →
en, у каждой свои уровень и траектория; ребёнку `ru-uz` — 409 `PAIR_NOT_AVAILABLE`; «Проверить уровень» на B1 не
предлагается (AT-131, AT-132, AT-138).

### 5.2 memory
- Язык пары: `PairCtx.lang` вместо `.zh`; `PAIR_COURSES` по умолчанию + `"ru-uz": "uz-core"`; `PairInfo` += `voice`,
  `ui_locales`; локаль контента сессии — §0.
- Задания `uz` — как у английского (К4): знакомство → узнавание (`meaning_choice`; `listen_choice` — только при
  `voice == "server"`) → воспроизведение `typed` / `cloze`, «Учить» — так же; `error_fix` / `typed` у карточек
  ошибок. Вид задания `lang: "uz"`, голос — `REVIEW_VOICE_UZ` (по умолчанию `uz-UZ`).
- Сравнение ввода (`normalize`, `canonical_tokens`, `compare`, `check_gap`, `locate`) для `uz` — через `uz_key`, без
  английских сокращений. **«Почти верно»**: кроме правила Левенштейна — ответ совпал с ключом после
  `strip_apostrophes()` обеих сторон (ученик пропустил `ʻ` / `ʼ`): оценка `hard`, верное написание показывается
  (Уточнение 2). Пропуск в `cloze` — точное слово в примере (как lessons §4.1).
- Ключи карточек и формы из словаря catalog — один `uz_key`, иначе слова наборов не найдут свои карточки.
- Произношение (`pron`) — `unavailable` для любой не-en пары.
- Коды ошибок оценщика uz: `case_suffix` (падежное окончание), `possessive_suffix` (притяжательный аффикс),
  `personal_ending` (личное окончание глагола) — в `explanations.py` с объяснением на RU (UZ-текст объяснения не
  нужен: локаль контента `ru-uz` — RU); остальные коды — общие (`word_order`, `vocabulary`, `spelling`, `plural`,
  `verb_form`, `question_form`, `pronoun`, `other`).

### 5.3 notifications
`TargetLanguage` + `uz`; `LANGUAGE_FORMS["uz"] = {ru_gen: "узбекского", ru_dat: "узбекскому", uz: "oʻzbek tili",
uz_dat: "oʻzbek tiliga"}`; `language_of_pair()` — любой целевой язык из `LANGUAGE_FORMS`, кроме `en`.

### 5.4 gamification
Список **разрешённых** пар `DUEL_PAIRS` (по умолчанию `["ru-en"]`, Уточнение 8 — реализовано в спринте 11): дуэли
`ru-zh`, `ru-uz` и любой будущей пары закрыты, пока пару не добавят явно (К11; BFF и так отказывает по `fullFeatures`);
вызов по другой паре — 409 `DUELS_NOT_AVAILABLE {pair_id}`. `NO_DUEL_PAIRS` (спринт 10) по умолчанию теперь пуст и
остаётся аварийным рычагом поверх списка: пара доступна, если она в `DUEL_PAIRS` и не в `NO_DUEL_PAIRS`. Заданная в
Railway `NO_DUEL_PAIRS` работает как прежде — дописывать `ru-uz` не нужно (DEPLOYMENT §17). Лиги — без изменений.

## 6. tts — озвучка узбекского (от модели не зависит)
### 6.1 Рычаги
| Рычаг | Где | Что делает |
|---|---|---|
| `TTS_UZ_ENABLED` | tts, по умолчанию `false` | синтез `uz-*`; `false` или модель не загрузилась — 503 `VOICE_UNAVAILABLE {variant}`, английский и китайский работают |
| `languages.uz.tts` | админка «Языки» | `{provider: "server", voices: ["uz-UZ", "uz-UZ-m"]}` — lessons и memory выдают шаги «на слух», Mini App показывает кнопку озвучки; `null` — К7: без шагов «на слух», кнопка — только при голосе устройства |
| `TTS_UZ_LIVE` | tts, по умолчанию `true` | `false` — отдаётся только заранее озвученное (кеш, хранилище), промах — 503 `VOICE_NOT_PREPARED` (клиент — голос устройства или без звука) |
Порядок включения — §14 п. 4: модель проверена и прогрета → `TTS_UZ_ENABLED=true` → голос в «Языках».

### 6.2 Контракт синтеза
- `POST /internal/v1/speech` (без изменений формы): `variant` += `uz-UZ`, `uz-UZ-m`. Нормализация `uz`: NFC, `canon()`,
  схлопнутые пробелы, ≤ `TTS_MAX_TEXT_CHARS`; нужна латинская буква, нет кириллицы и иероглифов — иначе 422
  `TEXT_INVALID`. Ключ кеша — из нормализованного текста, голос в ключе — «модель:голос» (как zh): смена модели не
  отдаёт старый звук.
- Порядок ответа: Redis (горячий кеш) → постоянное хранилище → живой синтез (если `TTS_UZ_LIVE`) не дольше
  `TTS_UZ_LIVE_TIMEOUT_SECONDS` (по умолчанию 4 с; не успел — 503 **`VOICE_NOT_PREPARED`** `{variant}`, как и промах
  при `TTS_UZ_LIVE=false`: для клиента это один случай «готового звука нет — голос устройства или без звука»; а
  досчитанный звук всё равно ложится в Redis — следующий тап играет сразу). Прочие 503: `VOICE_UNAVAILABLE`
  `{variant}` — `TTS_UZ_ENABLED=false`, движок не загрузился или сервис синтеза не отвечает; `SPEECH_UNAVAILABLE` —
  синтез не удался (сбой модели, чужая модель в ответе сервиса синтеза). Коды — `services/tts/README.md`. Живой синтез — для реплик ИИ и неподготовленного текста; в
  постоянное хранилище он **не** пишет.
- `POST /internal/v1/speech/prepare` (новый; вызывающий — telegram-bff, им пользуется только скрипт прогрева)
  `{text, variant, speed}` → синтез без живого лимита (`TTS_UZ_PREPARE_TIMEOUT_SECONDS`, 60 с), запись в хранилище
  и Redis → `200 {stored: true, cache: "hit" | "miss", ms}`; только `uz-*` (иначе 422); хранилище переполнено
  (`TTS_STORE_MAX_MB`) — 507 `STORE_FULL`.
- **Постоянное хранилище**: каталог `TTS_UZ_STORE_DIR` (или `TTS_STORE_DIR`; том Railway `/data/tts`; пусто —
  хранилища нет) —
  `<голос-ключ>/<speed>/<sha256[:2]>/<sha256>.mp3`, запись атомарно (tmp + rename), без срока жизни.
- **Интерфейс модели** (`tilhero_tts/uz/base.py`): `UzSynthesizer.load()`, `ready()`, `pcm(text, voice, speed) ->
  (bytes, rate)`; в MP3 — общий путь (моно, пик 0,95, 150 мс тишины в начале). Адаптер модели сам переводит канон в
  написание, которое знает модель (`ʻ` → `‘` и т. п.), и числа в слова, если модель их не читает; ключ кеша от этого
  не зависит. Голоса — `TTS_VOICE_UZ_UZ`, `TTS_VOICE_UZ_UZ_M` (пусто — тот же диктор); очередь — `TTS_UZ_CONCURRENCY`
  (1), потоки — `TTS_UZ_THREADS`. `TTS_UZ_ENGINE` — `fake` (стенд, CI) или имя адаптера потока V; `TTS_UZ_MODEL` —
  идентификатор модели для ключа. Файлы модели — в образе с SHA-256 (как Kokoro) или на томе с проверкой SHA-256 при
  старте — решение потока V по размеру. Сбой загрузки не фатален (как Kokoro, ревью спринта 10 🟡4).
- `GET /health/voices` += `"uz": "ok" | "disabled" | "failed"`, `"uz_store": {state: "ok" | "off" | "error", files,
  bytes, model}`.
- Распознавание речи для `uz` — 422 `LANGUAGE_NOT_SUPPORTED` (как zh).
- Лицензии (R5): модель и голос — только Apache-2.0 / MIT; клонирование — только встроенным голосом модели или
  голосом корпуса CC0 с согласием дикторов.

### 6.3 Прогрев
`services/tts/scripts/warm.py --lang uz` (общий скрипт; `warm_zh.py` остаётся обёрткой): тексты сида
`seed/uz/**` и банка `dx-uz-adult` → `/speech/prepare` (оба голоса — для реплик персонажей по их `voice`, `normal`;
`slow` — по флагу). Перед прогревом — `/health/voices`: `uz` не `ok` или `uz_store` не `ok` → выход 2. Итог: число
текстов, `hit` / `miss`, ошибки, объём. Правка контента в админке — повторный прогрев (иначе новый текст звучит живым
синтезом или не звучит при `TTS_UZ_LIVE=false`).

## 7. ai-gateway
- `TargetLanguage` += `uz`; `LANG_AGENTS = {"zh": {...}, "uz": {"teaching_coach": "teaching_coach_uz",
  "conversation_partner": "conversation_partner_uz", "independent_evaluator": "independent_evaluator_uz"}}`;
  `route_agent()`, `base_agent()`, `agent_language()` — по суффиксу. Прямой вызов `*_uz` — только с `"uz"`.
- Миграция `0011_sprint11_uz_agents`: CHECK `ck_agents_id` + три id, строки реестра, **черновики** v1 из накладки
  `seed/0011` и золотые кейсы (≥ 10 на агента), как 0010. До публикации владельцем — `refused: agent_not_active`
  (урок — вариантами, К8).
- Промпты: уровни A0–B1 по CEFR; объяснения только на русском (`explain_locale` у `*_uz` — только `ru`, иначе 422
  `CONTEXT_INVALID`); ответ ученика — латиницей с любыми апострофами; реплики собеседника — по-узбекски, на «siz» по
  умолчанию, на A0–A2 ≤ 25 слов; исправления — каноническая латиница; коды ошибок — §5.2.
- Проверки (`safety.py`, после `canon()` полей изучаемого языка — это единственное изменение вывода): `reply_en`,
  `example_en`, `correction` — есть латинская буква, нет кириллицы и иероглифов; `wrong_language` — доля слов из
  короткого списка английских служебных слов (`the is are you and to of what this that do have please i am a my
  it`; `i am a my it` — интеграция: «I am a doctor» не ловился) > 0,25;
  объяснение — доля кириллицы ≥ 0,5 (как en); `evidence` с кириллицей — отбрасывается. `CONSTRAINTS_UZ` — тексты
  ограничений повтора. Английские и китайские агенты не меняются.
- Fake-провайдер стенда отвечает uz-текстом.

## 8. telegram-bff
- Кодеки: `TargetLanguage`, `Voice` + uz (шаги, сессии, повторение, сценарии, речь).
- `POST /v1/speech`: `UZ_VARIANTS`; текст `uz-*` — есть латинская буква, нет кириллицы и иероглифов (иначе 422).
- `GET /v1/languages`: у пары `voice` (из справочника; нет — `server` для en, `null` для прочих).
- `sessionOfOtherPair()`: пара занятия по языку — опубликованная пара с тем же `source`, что у текущей (а не первая
  попавшаяся с этим `target`: сейчас для `uz` это `en-uz`, planned).
- Остальное (пара во все домены, отказы по `fullFeatures`) — без изменений.

## 9. Mini App
- `domain/zh.ts` → общий `Target = "en" | "zh" | "uz"` (`targetOfPair`, `textLangOf("uz") = "uz-Latn"`,
  `voiceOf("uz") = "uz-UZ"`, `joinWords` — пробел); `state/study.ts` — target из строки пары как есть.
- Тексты по языку: `byTarget(key, target)` → ключ `${key}.${target}`, если есть; ключи `.uz` (RU и UZ): цель и уровень
  в онбординге, курс, `ob.lang.uz.note`, `lang.uz`, `lang.uz.glyph` («Oʻ»), подписи «Мои языки», тексты приглашений,
  подписи поля свободного ответа («Ваша реплика по-узбекски — латиницей»).
- **К5**: тексты контента идут через `l()` (запасной RU уже есть) — проверить, что нигде нет `label[lang]` без
  запаса; запасной RU внутри UZ-интерфейса — с `lang="ru"`. Тест AT-135: UZ-интерфейс + `ru-uz` — ни одной пустой
  строки, варианты и переводы по-русски.
- **Ввод (К4)**: компонент `UzKeys` (`src/ui/uz.tsx`) — строка из трёх кнопок `oʻ`, `gʻ`, `ʼ` под полем, вставляет
  канон в позицию курсора, подписи для чтения с экрана («Вставить oʻ»); у поля `lang="uz-Latn"`,
  `autocapitalize="off"`, `autocorrect="off"`, `spellcheck={false}`. Где: «Повторение» и «Учить» (`typed`, `cloze`,
  `error_fix`), `gap_fill` контрольных заданий, свободный ответ ролевой игры. Кириллица в поле — подсказка «Пишите
  латиницей» и неактивная кнопка отправки.
- **Озвучка**: `tg/speech.ts` — вариант `uz-UZ` / `uz-UZ-m`, голос устройства по префиксу языка варианта (`uz`);
  кнопка озвучки у пары с `voice: null` — только если есть голос устройства (К7); 503 `VOICE_NOT_PREPARED` —
  как `VOICE_UNAVAILABLE`.
- Диагностика: язык и голос задания — по паре теста (активной паре), а не по иероглифам в тексте (`diagTarget`,
  `LISTEN_VARIANT`).
- Подписей уровней нет (К9); «Как пишется», пиньинь — только zh.

## 10. Админка
- admin-bff: `AGENT_IDS` + `*_uz`; формы — без изменений (новые коды проверок проходят как есть).
- admin-web: `TargetLang` + `uz`; `uz.ts` (рядом с `zh.ts`) — зеркала §3.3–§3.4 на `@tilhero/contracts/uz`; в
  редакторах урока, сценария, набора, словаря у пары `ru-uz` поля UZ скрыты (значение `""`), отметка «UZ проверено»
  скрыта; у полей изучаемого языка — кнопка «Привести апострофы» (`canon()`) и подсказки кодов `ci.UZ_*`,
  `ci.LOCALE_NOT_ALLOWED`; голоса `uz-UZ` / `uz-UZ-m`, `VOICE_SWAP` — по индексу голоса в списке языка; «Языки» —
  голос uz, `ui_locales` пары (с подсказкой К5); раздел «ИИ» — подписи агентов `*_uz`; `NOTE_ILLUSTRATIONS` +
  `s11-uz` (делает координатор, §11).

## 11. experience-config
Миграция `0014_release_11`: заметка `s11-uz` (`audience existing`, `age [teens, adults]`, на «вы», RU и UZ),
иллюстрация `s11-uz` (`apps/telegram-miniapp/public/whatsnew/s11-uz.webp`, 1200×675), переход `languages`. Пункты:
узбекский с нуля до B1 короткими уроками; алфавит и звуки, которых нет в русском; ввод с кнопками `oʻ gʻ ʼ`; наборы
слов по уровням и темам; переключение трёх языков без потери прогресса; пункт про озвучку — только если голос
включён к мержу (опубликованная заметка не меняется; к интеграции голос не выбран — пункта нет). Детской заметки об
узбекском нет (К12). Ключ — в `release-notes.json`, `ILLUSTRATIONS`, `NOTE_ILLUSTRATIONS`.

Та же миграция — вторая заметка релиза (интеграция, по запросу ученика; функция — поток R): **проверка урока** — в
итогах каждое задание проверки (верно или нет) и счёт, у ошибки — ответ ученика, верный ответ и правило урока, кнопка
«Исправить ошибки» сразу повторяет неверные задания. Две версии (CONVENTIONS §10): `s11-check` (`age [teens, adults]`,
на «вы») и `s11-check-kids` (`[kids]`, на «ты», проще и короче), переход `lessons`, иллюстрация `s11-check`
(одна на обе). Порядок вставки — заметки проверки, затем `s11-uz`: у 14+ первой показывается заметка о языке. Подпись
кнопки в заметке — «Исправить ошибки» / «Xatolarni tuzatish»: та же должна быть в Mini App (поток R).

## 12. Контент: курс `uz-core` и диагностика
### 12.1 Ключи и файлы
Курс `uz-core` (`ru-uz`, A0–B1, без `level_labels`); модули `uz-m<N>-<slug>`; уроки `uz-l-<a0|a1|a2|b1>-<NN>-<slug>`;
навыки `uz.<band>.<area>.<slug>` (`diagnostic_tags` — `uz.*`); сценарии `uz-sc-<band>-<NN>-<slug>`; наборы
`uz-ws-<band>-<slug>`; `word_id` — латиница ASCII без апострофов (`oʻgʻil` → `ogil`). Файлы — §3.7.

### 12.2 Модули (66 уроков)
| Модуль | Уровень | Уроков | Темы и грамматика |
|---|---|---|---|
| `uz-m0-alifbo` «Alifbo va tovushlar» | A0 | 6 | гласные и ударение на последний слог; `oʻ`/`gʻ` против o/g (`on`–`oʻn`, `tor`–`toʻr`); `q`, `x`, `h`; `sh`, `ch`, `ng`, тутук (`sanʼat`, `maʼno`); приветствия (`salom`, `rahmat`, `ha`, `yoʻq`, `kechirasiz`, `iltimos`); «Mening ismim…», вопрос `-mi` |
| `uz-m1-tanishuv` «Tanishuv» | A1 | 6 | личные окончания `-man/-san/-miz/-siz`, страна и `-lik`, профессия, семья и `-im/-ing/-i`, числа 1–100, возраст |
| `uz-m2-kun` «Kun va joy» | A1 | 6 | время и дни недели, `bugun/ertaga/kecha`, `-da` (где?), `-ga` (куда?), `bor/yoʻq`, `qayerda? qayerga?` |
| `uz-m3-xarid` «Ovqat va xarid» | A1 | 6 | еда и напитки, `qancha? soʻm`, базар, `-ni`, настоящее-будущее `-a/-y` + окончания, `-moqchiman`, `yoqadi` |
| `uz-m4-kundalik` «Kundalik hayot» | A2 | 6 | распорядок, транспорт, `-dan/-gacha`, прошедшее `-di`, `-yap-`, `-a olaman`, `kerak` |
| `uz-m5-odamlar` «Odamlar va salomatlik» | A2 | 6 | внешность, здоровье (`boshim ogʻriyapti`), спорт, увлечения, приглашение `-aylik`, сравнение `-roq`, `eng` |
| `uz-m6-shahar` «Shahar va sayohat» | A2 | 6 | гостиница, одежда и цены, ресторан, времена года, работа и учёба, `chunki`, `shuning uchun`, послелоги `bilan/uchun/haqida` |
| `uz-m7-uy` «Uy va turmush» | B1 | 6 | квартира, вещи, дела по дому, соседи, покупки онлайн, ремонт; причастия `-gan/-yotgan/-adigan` |
| `uz-m8-ish` «Ish va oʻqish» | B1 | 6 | экзамены, офис, встреча и опоздание, просьбы `-sangiz`, планы `-moqchi`, `-ganda` |
| `uz-m9-sayohat` «Sayohat» | B1 | 6 | вокзал и билеты, аэропорт, Самарканд и Бухара, дорога, впечатления `-gan edi`, проблемы в пути |
| `uz-m10-madaniyat` «Muloqot va madaniyat» | B1 | 6 | праздники (Navroʻz), гости и угощение, чувства, мнение (`menimcha`, `deb oʻylayman`), условие `-sa`, рассказ о прошлом `-ar edi` |

### 12.3 Формат урока, сценария, набора (как `seed/zh/`, без пиньиня и `tokens`)
- Урок: 6–10 ключевых слов (`en` — слово в каноне, глагол — в форме на `-moq`), 5–6 примеров, 5 контрольных
  заданий (`single_choice`, `translate_choice`, `order_words`, с A1 — хотя бы одно `gap_fill` с вводом; ответы `gap_fill`
  — в каноне, допустимые варианты списком), 15 минут, этапы `retrieval → explanation → roleplay → assessment →
  summary`, `audience ["teens","adults"]`, сценарий у каждого урока. Все `Localized` — `{ru: "…", uz: ""}`.
- Сценарий: `pair_id "ru-uz"`, 5 узлов (3 с переходами), 1–2 персонажа с голосами `uz-UZ` / `uz-UZ-m`, 2 перехода на
  узел, 1–4 образца ответа (`examples_en`), `gloss` и `hint` — только RU.
- Набор: 8–30 слов, `category pos | topic`, `level` = полоса; части речи — `noun` (через темы), `verb`, `adjective`,
  `adverb`, `pronoun`, `phrase`; `preposition` не используется (послелоги — в уроках); `forms` — только реальные формы
  с изменением основы (`oʻgʻil` → `oʻgʻli`, `yurak` → `yuragi`), ≤ 4.
- Объём: ≈40 наборов, ≈600 слов — A0 ≈3 / 40, A1 ≈12 / 180, A2 ≈12 / 180, B1 ≈13 / 200. Слово — ключевое и
  наборное только на своём первом уровне; примеры — из слов своего и более низких уровней.

### 12.4 Методические правила
- Письмо: официальная латиница, канон апострофов (§0), без кириллицы; `c` — только в `ch`, `w` — нет (кроме имён);
  заглавные `Oʻ`, `Gʻ`, `Sh`, `Ch`.
- Агглютинация — главная тема объяснений: порядок аффиксов «основа + `-lar` + притяжательный + падеж»
  (`kitob-lar-im-ni`), у глагола «основа + `-ma` + время + лицо» (`bor-ma-di-m`). Падежи — через вопрос и сравнение с
  русским: `-ni` (кого? что? — определённый объект), `-ga` (куда? кому?; `-ka`/`-qa` после k/q: `tilakka`,
  `qishloqqa`), `-da` (где?), `-dan` (откуда? от кого?), `-ning` (чей?, пара `-ning … -i`: `akamning mashinasi`).
- Чередования: `k`→`g`, `q`→`gʻ` перед гласной (`yuragim`, `qishlogʻi`), выпадение гласной (`oʻgʻlim`, `burni`),
  `-i`/`-si` после согласной/гласной (`kitobi`, `onasi`). Гармонии гласных в узбекском почти нет — аффикс один (это
  стоит сказать: облегчение по сравнению с казахским и турецким).
- Порядок слов SOV, определение перед существительным, послелоги после (`maktab uchun`, `uy oldida`), вопрос `-mi`,
  «у меня есть» — `menda … bor`.
- Звуки для русскоязычных: `oʻ` (между «о» и «у»), `q` (глубокое «к»), `gʻ` (фрикативное «г»), `x` (как «х»), `h`
  (лёгкий выдох), `ng` (носовой), тутук — разделительная пауза.
- Вежливость: с незнакомыми — `siz`, у подростков между собой — `sen`. Имена — узбекские (Aziz, Dilnoza, Jasur,
  Nilufar, Bekzod, Malika), места — Toshkent, Samarqand, Buxoro, Fargʻona, Xiva, Chorsu. Русские заимствования —
  в узбекском написании (`telefon`, `avtobus`, `kompyuter`), но не вместо обычных узбекских слов.
- Объяснения (`stages.instructions.ru`) — коротко, на примерах, со сравнением с русским; переводы — живой русский.
- Числа в текстах, которые озвучиваются, на A0–A1 — словами (`yetti`, `oʻn besh`); цифры — с A2 (цены, время).
- Контрольное задание не выдаёт ответ во фразе над вопросом (правило сида спринта 10, M10-1).

### 12.5 Диагностика `dx-uz-adult.v1`
`migrations/seed/uz/dx-uz-adult.v1.json`: `pair_id ru-uz`, `audience adults`, config как у `dx-zh-adult`
(`start_band A1`, 5 заданий на область, `min_correct_per_band 2`); ≈45 заданий A0 11 / A1 12 / A2 12 / B1 10:
`single_choice` (слово → перевод RU), `gap_choice` (падежный аффикс, личное окончание, лексика), `read_choice`
(короткий текст), `listen_choice` (`audio_text_en` — uz, голос `uz-UZ`; ≈8 заданий), `order_words` (SOV);
инструкции — только RU; теги `uz.*`.

## 13. infra
- `infra/e2e/scenario_uz.py` + `run_local.sh uz` (в `test` — после `zh`): «Мои языки» взрослого и ребёнка, онбординг
  «Узбекский → С нуля», переключение трёх пар, короткий урок до итогов без шагов «на слух» → голос включён
  в «Языках» (fake) → шаги «на слух» есть, ввод с каждым апострофом и регистром (memory и `gap_fill` через
  assessment), UZ-интерфейс + `ru-uz` (AT-135), наборы и «Учить 5», проверка уровня и диагностика, ИИ без агента и с
  агентом, кириллица в свободном ответе — 422, проверки админки, дуэли/вдвоём/медиа/чтение недоступны, `s11-uz`.
- Стенд: tts `TTS_UZ_ENABLED=true`, `TTS_UZ_ENGINE=fake`, `TTS_UZ_STORE_DIR` во временном каталоге
  (`E2E_TTS_UZ_STORE_DIR`, по умолчанию `/tmp/tilhero-e2e-tts-uz`); голос пары включается в сценарии рычагом «Языки»
  через admin-bff и возвращается.
- `scenario_content.py` C04, C18: неопубликованная пара — `ru-kk` вместо `ru-uz` (ожидание меняется по контракту
  спринта 11 — `ru-uz` опубликована).
- `infra/railway/setup.py`: новых сервисов и вызовов нет; tts — `TTS_UZ_ENABLED=false`, `TTS_UZ_STORE_DIR=/data/tts`
  (том — шаг выкладки), memory — `REVIEW_VOICE_UZ`, gamification — `DUEL_PAIRS=["ru-en"]`, `NO_DUEL_PAIRS=[]`.

## 14. Выкладка — набросок DEPLOYMENT §17 «Узбекский язык»
Новых сервисов и вызовов нет (lessons, memory, BFF читают `voice` из уже вызываемого справочника пар). Новое в
инфраструктуре — **том Railway у tts** (`/data/tts`, постоянное хранилище озвучки) и, после выбора модели, память tts.

**Миграции** (preDeploy): catalog `0008 -> 0009 -> 0010` (0010 — долгая: 66 уроков, 66 сценариев с тестовым прогоном,
≈40 наборов, словарь `ru-uz`; публикует `uz-core` и `ru-uz`), diagnostics `0004 -> 0005`, ai-gateway `0010 -> 0011`,
experience-config `0013 -> 0014`. У lessons, assessment, learning-plan, memory, gamification, notifications миграций нет.

**Переменные:** tts — `TTS_UZ_ENABLED` (`false`, пока модель не проверена), `TTS_UZ_ENGINE`, `TTS_UZ_MODEL`,
`TTS_VOICE_UZ_UZ[_M]`, `TTS_UZ_LIVE`, `TTS_UZ_LIVE_TIMEOUT_SECONDS`, `TTS_UZ_STORE_DIR=/data/tts`, `TTS_UZ_STORE_MAX_MB`
(по замеру потока V); memory — `REVIEW_VOICE_UZ`, `PAIR_COURSES` по умолчанию; gamification — `DUEL_PAIRS` по
умолчанию (`["ru-en"]`), `NO_DUEL_PAIRS` — как задана (§5.4).

**До мержа:**
1. Зелёный CI и e2e 1–11 (`run_local.sh test`, `uz`).
2. Закрепить на текущем main **telegram-bff, telegram-miniapp, experience-config** (как §15, §16).
3. tts: создать том `/data/tts`; лимит памяти — по замеру потока V (если модель едет в этом релизе); переменные —
   `set-variables skipDeploys:true`.
4. Решить пункт «озвучка» заметки `s11-uz` (§11) — голос к мержу готов или нет.

**Порядок:**
1. **Мерж → домены.** catalog — первым из читающих пары; assessment и ai-gateway — не позже lessons (старые отвечают
   422 на `target_language: "uz"`). Сразу после catalog 0010 — в админке «Языки» `ru-uz` → `planned` (старые BFF и
   Mini App показали бы «Узбекский · доступен» и детям, как §16 п. 2). Проверить: английский и китайский пути старого
   Mini App (урок, повторение, наборы, дуэль, озвучка); `/health/voices` → `uz: disabled` и `uz_store: ok`; агенты
   `*_uz` — черновики.
2. **telegram-bff** (снять закрепление) → `ru-uz` снова `published` → `/v1/languages`: взрослому `ru-uz` доступна с
   `voice: null`, ребёнку её нет; `PUT /v1/languages/active ru-uz` ребёнком — 409.
3. **telegram-miniapp** → AT-131…AT-135, AT-137 на prod-аккаунте сотрудника (UZ-интерфейс — тоже).
4. **Озвучка** (когда модель выбрана и в образе): `TTS_UZ_ENABLED=true` → `uz: ok` → `warm.py --lang uz --dry-run` →
   прогрев вне пиковых часов, `--concurrency 1` → повтор — только `hit` → «Языки» → `uz`: TTS `server`, голоса
   `uz-UZ`, `uz-UZ-m` → новый урок с шагами «на слух» (AT-136). До этого — К7, это норма.
5. **experience-config — последним** (0014, `s11-uz`).
6. **Агенты `*_uz`** — шаг владельца: золотые тесты → публикация → AT-139.

**Откат — в обратном порядке, без миграций вниз:**
1. experience-config — `s11-uz` «В архив».
2. Узбекский выключается без кода: «Языки» → `ru-uz` `planned` (ученикам с активной `ru-uz` — 409 в «Мой план»,
   переключиться на английский; сообщение поддержки — заранее, SQL по `plans` не делать) и SCAN+DEL `<prefix>pair:*`.
   Озвучка: `uz.tts` → `null` (шаги «на слух» и кнопка уходят у новых сессий), `TTS_UZ_ENABLED=false`.
3. telegram-miniapp, затем telegram-bff — предыдущий деплой только вместе с п. 2: старый BFF не знает `lang: "uz"` —
   503 на занятиях `ru-uz`.
4. Домены — только при критической ошибке: старый lessons поведёт занятие `uz` английским путём (голос `en-GB`),
   старый memory сравнит ввод без канона апострофов.

**Миграции вниз — не делать:** catalog 0010 вниз удаляет сид `uz-core` (у учеников остаются планы, сессии, карточки
`ru-uz`), 0009 вниз возвращает `ui_locales ["ru","uz"]` — весь контент `ru-uz` перестанет проходить проверку;
diagnostics 0005 вниз удаляет тест, на который ссылаются сессии; ai-gateway 0011 вниз удаляет версии, прогоны и
строки `usage` агентов `*_uz`; experience-config 0014 вниз только снимает заметку (допустимо). Файлы тома tts откат
не трогает.

## 15. Уточнения к плану
1. **К5 — что значит «только на русском».** `ui_locales` пары — это локали **текстов контента**, а не интерфейса
   (имя историческое, до спринта 11 поле никто не читал). Реализация — пустой `uz` в контенте `ru-uz` с проверкой
   `LOCALE_NOT_ALLOWED`, выбор переводов по «локали контента» в доменах и уже существующий запасной RU в Mini App.
   Инструкции шагов и кнопки, собранные из словаря интерфейса или `loc(ru, uz)`, остаются узбекскими; подставленный
   в них контент — русский. Так и ответ не раскрывается, и модель контента не меняется (К1). Плюс защита: `ui_locales`
   пары с курсом в админке не меняется.
2. **К2 — пропущенный апостроф — не «ошибка в апострофе».** `o` и `oʻ`, `g` и `gʻ` — разные буквы (`on`–`oʻn`,
   `tor`–`toʻr`, `bor`–`boʻr`), поэтому `ozbek` нельзя засчитать как `oʻzbek` целиком. Решение: другой знак
   апострофа — верно; апостроф пропущен — «почти верно» в memory (оценка `hard`, показ верного написания), в
   lessons/assessment (только верно/неверно) — неверно с показом написания. Знак в начале слова считается кавычкой.
   Канон «по позиции» — ключ сравнения обеих сторон, текст контента он не переписывает (`moʼjiza` пишется с `ʼ`).
3. **К3 — основа только в проверке.** Поиск по основе (с `-moq`, `k/g`, `q/gʻ`, выпадением гласной и `forms`) нужен
   проверке сида, админке и переводу по тапу. Уроки и повторения пропуск делают только по точному слову, иначе
   берут сборку фразы или ввод слова: разбор аффиксов в генерации шагов ошибался бы на чередованиях и давал неверные
   пропуски.
4. **К6/К7 — один рычаг «есть голос» в админке.** Шаги «на слух» и кнопка озвучки зависят от `languages.uz.tts`
   (поле `voice` справочника пар), а не только от переменной tts: так один шаг владельца включает озвучку в
   уроках, повторении и Mini App без деплоя. Миграция ставит `tts null` (К7 по умолчанию); `TTS_UZ_ENABLED` остаётся
   аварийным рычагом сервиса. Заодно исправляется устаревшее `en.tts.provider = "device"`.
5. **К6 — «хранится постоянно»** — это том Railway у tts, а не Redis (у Redis срок 30 дней и вытеснение). Прогрев идёт
   отдельным методом `/speech/prepare` без лимита живого синтеза; ученики получают либо готовый звук, либо живой синтез
   в пределах 4 с. Формат от модели не зависит.
6. **Голоса `uz-UZ` и `uz-UZ-m`.** План называет один вариант `uz-UZ`. Добавляем второй вариант сразу: диалогам
   сценариев нужны два голоса, а у модели с одним диктором оба варианта звучат одинаково — контент и контракты не
   придётся менять после выбора модели.
7. **К8 — «латиницей» на сервере.** Свободный ответ с кириллицей — 422 `ANSWER_INVALID {reason: "script"}` (код
   существующий), в Mini App — подсказка до отправки. Иначе кириллический ответ ушёл бы агенту и оценщику.
8. **К11 — e2e спринта 3 меняется.** `scenario_content.py` (C04, C18) использует `ru-uz` как образец неопубликованной
   пары; после публикации берём `ru-kk`. Это правка ожидания по контракту, а не ослабление регрессии (AT-142).
   Рекомендация выполнена в спринте 11 (поток D): список разрешённых `DUEL_PAIRS=["ru-en"]`, четвёртая пара дуэли по
   умолчанию не открывает (§5.4).
9. **К10 — ключевые «слова» модуля A0 — слова, а не буквы.** Буквы показываются через слова (`oʻ` — `oʻn`, `gʻ` —
   `togʻ`, `q` — `qiz`): строка «Q, X, H» сейчас озвучилась бы английскими названиями букв, а узбекских названий букв
   надёжно не прочтёт ни одна модель.
10. **Ошибки оценщика.** Для полезного «Повторения» после ИИ-оценки добавляем три кода узбекской грамматики (§5.2);
    без них ошибки падежей и окончаний ушли бы в `other` с английскими объяснениями.

## 16. Трассировка приёмки
| AT | Разделы | Потоки |
|---|---|---|
| AT-131 | §3.1, §5.1, §9, §12.2 | B, D, F, U1 |
| AT-132 | §5.1, §5.2, §8, §9 | D, F |
| AT-133 | §4.1, §9 | C, F |
| AT-134 | §2, §4.1, §4.2, §5.2, §9 | 0, C, D, F |
| AT-135 | §3.3, §4.1, §5.2, §9 | B, C, D, F |
| AT-136 | §6, §9, §14 п. 4 | E, V, F |
| AT-137 | §5.2, §12.3 | D, F, U1–U3 |
| AT-138 | §4.1, §4.3, §5.1, §12.5 | C, D, U4 |
| AT-139 | §4.1, §7 | C, E |
| AT-140 | §3.3, §3.4, §10 | B, G, U1–U3 |
| AT-141 | §3.1, §10 | B, G |
| AT-142 | §1.2, §13 | все |
| AT-143 | §11 | координатор |
