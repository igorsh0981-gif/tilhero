# Деплой TilHero на Railway

## Prod (развёрнут 18.11.2026)
Проект Railway **TilHero**, окружение `production`, регион `europe-west4` (ближе к Узбекистану и серверам Telegram).
- Mini App: https://telegram-miniapp-production-c38e67a1.up.railway.app — зарегистрирован в @BotFather `/newapp` с short name `TilHero`.
- BFF: https://telegram-bff-production-76baa800.up.railway.app; webhook бота: https://telegram-bot-gateway-production-c5712e9c.up.railway.app/telegram/webhook.
- Бот: @TilHero_bot; ссылки `https://t.me/TilHero_bot/TilHero?startapp=…` (`TELEGRAM_APP_LINK` у social, telegram-bff, telegram-bot-gateway).
- `BOT_TOKEN` — общая переменная проекта (Project Settings → Shared Variables), её вводит владелец; сервисы ссылаются `${{shared.BOT_TOKEN}}`.
- Админка (спринт 2, 18.11.2026): https://admin-web-production-24a8d0dd.up.railway.app — admin-web (Caddy) проксирует `/admin/v1/*` на admin-bff по приватной сети; admin-bff, admin-identity, user-admin публичных доменов не имеют. Первый super_admin создан из `ADMIN_BOOTSTRAP_EMAIL/ADMIN_BOOTSTRAP_PASSWORD` (временный пароль действует 72 ч, при первом входе — смена пароля и подключение TOTP); после первого входа переменные удаляются. Тестовые чаты для тестовой отправки — `ADMIN_TEST_CHAT_IDS` у notifications (пусто — тест недоступен).
- Спринт 2 добавил издателей внутреннего JWT admin-identity и user-admin и заменил ключ admin-bff: `INTERNAL_JWT_PUBLIC_KEYS` обновлён у всех сервисов; пароли ролей `admin_identity`, `user_admin` (и `_owner`) заданы разовым `db-bootstrap`.
- Роли и схемы БД созданы разовым сервисом `db-bootstrap` (образ `postgres:18-alpine`, `psql` с `infra/db/bootstrap.sql` и паролями из `setup.py`); после `BOOTSTRAP_OK` в логе сервис удаляется вместе с переменными.

Одна среда Railway = один проект: `stage` и `prod` — разные проекты с одинаковым набором сервисов. Код приходит из GitHub (`igorsh0981-gif/tilhero`), ветка `main` — только через PR с зелёным CI.

## 1. Подготовка (один раз на среду)
1. В @BotFather: бот (токен) и Mini App с short name (ссылка `t.me/<bot>/<app>`).
2. Сгенерировать переменные (секреты остаются только в файлах `.dev/`, в git не попадают):
   ```bash
   uv run python infra/railway/setup.py --out .dev/railway-prod --env prod --bot-username TilHero_bot --app-name TilHero
   ```
   В каталоге: `<service>.env` для каждого сервиса, `db-passwords.sql`, `services.md` (Dockerfile, публичный домен, Pre-Deploy Command, healthcheck).
3. Railway: создать Postgres и Redis (шаблоны), `nats` (образ `nats:2.11-alpine`, команда `-js -sd /data`, том `/data`).
4. База: `psql "$DATABASE_PUBLIC_URL" -v ON_ERROR_STOP=1 -f infra/db/bootstrap.sql`, затем `-f .dev/railway-prod/db-passwords.sql`.
5. Сервисы по таблице `services.md`: источник — GitHub, `RAILWAY_DOCKERFILE_PATH` — путь к Dockerfile, корень сборки — корень репозитория; переменные — содержимое `<service>.env` (Raw Editor); `BOT_TOKEN` вписать вручную в telegram-bot-gateway и telegram-bff; Mini App — build arg `VITE_BFF_URL`.
6. Порядок первого запуска: identity-consent → остальные Python-сервисы (social — после identity-consent) → telegram-bff → telegram-miniapp → telegram-bot-gateway (`BOT_AUTO_SETUP=true` регистрирует webhook и кнопку меню) → n8n (расписания включаются, когда заданы адреса сервисов).

## 2. Каждый релиз
- Merge PR в `main` → Railway пересобирает изменённые сервисы; Pre-Deploy Command применяет миграции под ролью `<svc>_owner`, сервис работает под ролью `<svc>` без DDL.
- Проверка после выкладки: `/health/ready` каждого сервиса, вход в Mini App, «Что нового», напоминание тестовому ученику (n8n `plan-tick`), центр уведомлений.
- «Что нового» релиза (с 6.1, CONVENTIONS §10) публикует миграция experience-config при выкладке: experience-config — **последним**, после telegram-bff, telegram-miniapp и admin-web этого релиза (заметка показывается ученику один раз — до новой Mini App он увидел бы её без картинки и без кнопок в новые экраны). Снять заметку — админка «Что нового» → «В архив».
- Админка: вход сотрудника, обзор (4 блока с данными), карточка ученика, проверка цепочки аудита. Новые сервисы добавляются по `services.md` из `setup.py`; при добавлении издателя внутреннего JWT — новый `INTERNAL_JWT_PUBLIC_KEYS` у всех сервисов до запуска нового издателя.
- Проекции активности для сегментов рассылок (identity-consent, user-admin) наполняются событиями из NATS (хранение 7 дней): учеников, чья активность старше 7 дней на момент выкладки новой проекции, дозаполнить отдельно (ревью P2-5).

## 3. Секреты и ключи
- Ротация ключа внутреннего JWT сервиса: новый запуск `setup.py` в пустой каталог и замена `INTERNAL_JWT_PRIVATE_KEY` у сервиса и `INTERNAL_JWT_PUBLIC_KEYS` у всех (сначала открытые ключи, потом закрытый).
- `SCHEDULER_TOKEN` — одинаковый у n8n, learning-plan, notifications, social, catalog, lessons, assessment (не короче 32 символов; у lessons и assessment обязателен — от tick зависит стирание текстов учеников через 90 дней).
- `TELEGRAM_APP_LINK` — одинаковый у social, telegram-bff, telegram-bot-gateway.

## 4. Выкладка спринта 3 поверх спринта 2 (контент и диагностика)
Новые сервисы `catalog` (8110) и `diagnostics` (8111) — без публичных доменов. Разовый генератор `.dev/sprint3_extend.py` (вне git) берёт действующие секреты и открытые ключи и пишет в `.dev/railway-prod-s3/`: `catalog.env`, `diagnostics.env`, `db-passwords.sql`, `public-keys.json`, `updates.json` (что выставить существующим сервисам).
1. **База:** `bootstrap.sql` (идемпотентен — добавит схемы и роли `catalog`, `diagnostics` и `_owner`), затем `db-passwords.sql` из `railway-prod-s3` — разовым `db-bootstrap`, как в спринте 2.
2. **Открытые ключи:** `INTERNAL_JWT_PUBLIC_KEYS` (с ключами catalog и diagnostics) — у всех сервисов из `updates.json` **до** запуска новых издателей.
3. **catalog → diagnostics:** создать сервисы (Dockerfile `services/<svc>/Dockerfile`, Pre-Deploy `alembic upgrade head` — миграции загружают сид курса, сценариев, медиа и тестов диагностики как опубликованную v1). Проверка: `/health/ready`, в логе нет ошибок сида.
4. **Адреса:** `CATALOG_URL` — learning-plan, diagnostics, telegram-bff, admin-bff, n8n; `DIAGNOSTICS_URL` — telegram-bff, admin-bff (оба BFF без них в prod не стартуют). `SCHEDULER_TOKEN` у catalog — тот же, что у n8n. Затем выкладка learning-plan, notifications, experience-config, audit, admin-identity (миграция 0003: права контента, роль content_manager — **сессии методистов отзываются, при входе нужен TOTP**), BFF, Mini App, admin-web.
5. **n8n:** импорт `infra/n8n/workflows/catalog-tick.json` (каждый час в :05 — истечение прав медиа), включить.
6. **Проверка:** Mini App — «Мои языки», диагностика целиком, результат, план, карта навыков, практика (сценарии, медиа), заявка на песню; админка — раздел «Контент» (урок, сценарий, медиа, проверка), «Языки и курсы», обзор с блоками «Контент» и «Диагностика».
- Сага удаления: identity-consent ждёт подтверждения и от catalog, diagnostics — запросы на удаление, пришедшие до их запуска, догоняются из NATS (хранение 7 дней).
- Детские профили старше 7 дней не попадут в проекцию профилей diagnostics и learning-plan; детский сегмент для них держится на параметре `audience` и claims от telegram-bff (BFF всегда вычисляет kids для детского профиля).


## 5. Выкладка спринта 4 поверх спринта 3 (урок 20 минут и независимая оценка)
Новые сервисы `ai-gateway` (8114), `assessment` (8113), `lessons` (8112) — без публичных доменов. Генератор дозаполнения теперь в git — `infra/railway/extend.py` (секретов в нём нет; `setup.py` для работающего prod не годится — он генерирует **все** секреты заново):
```
uv run python infra/railway/extend.py --env-from .dev/railway-prod/learning-plan.env \
  --public-keys .dev/railway-prod-s3/public-keys.json --out .dev/railway-prod-s4 --only lessons,assessment,ai-gateway
```
Выход в `.dev/railway-prod-s4/` (вне git): `<svc>.env` трёх сервисов, `bootstrap.sql` (bootstrap + пароли новых ролей), `db-passwords.sql`, `public-keys.json`, `updates.json` (что выставить существующим сервисам).
1. **База:** разовый `db-bootstrap` (образ `postgres:18-alpine`, `BOOTSTRAP_SQL` = `bootstrap.sql` из `railway-prod-s4`) — добавит схемы и роли `lessons`, `assessment`, `ai_gateway` и `_owner` с паролями. После `BOOTSTRAP_OK` в логе — удалить сервис.
2. **Ключ провайдера ИИ:** общая переменная проекта `ANTHROPIC_API_KEY` (Project Settings → Shared Variables; вводит владелец, в чат и файлы не попадает). Ссылка `${{shared.ANTHROPIC_API_KEY}}` есть только у ai-gateway. Без ключа уроки идут без ИИ (выбор реплик, оценка по правилам).
3. **Открытые ключи:** `INTERNAL_JWT_PUBLIC_KEYS` из `updates.json` — **всем** существующим сервисам, дождаться перезапуска до старта новых издателей.
4. **Потребители и вызываемые (до новых сервисов):** **audit** — обязательно раньше новых издателей: запись аудита от неизвестного издателя подтверждается и теряется (R3-02); **catalog** (версии с ключами, упражнения медиа — без него не стартует ни одно занятие), **learning-plan** (миграции 0004, 0005), **diagnostics** (0003), **notifications** (шаблон `appeal_decided`).
5. **Новые сервисы:** `ai-gateway` → `assessment` → `lessons` (Dockerfile `services/<svc>/Dockerfile`, Pre-Deploy `alembic upgrade head`, healthcheck `/health/ready`, регион europe-west4, restart ON_FAILURE). ai-gateway: миграции загружают 17 агентов, золотые кейсы и версии; `AI_PROVIDER=anthropic` (fake в prod запрещён). assessment и lessons: `SCHEDULER_TOKEN` обязателен в prod; lessons — `USER_REF_SECRET`. Проверка: `/health/ready` каждого, в админке «Агенты» → провайдер «ключ задан».
6. **identity-consent** (новые домены саги удаления) — **после** шага 5: запросы на удаление, созданные раньше, новых доменов не ждут.
7. **admin-identity** (миграция 0004: права ai.*, qa.*, costs.*, роль qa_analyst; сессии отзываются только у ролей, ставших привилегированными) → **admin-bff** (`AI_GATEWAY_URL`, `LESSONS_URL`, `ASSESSMENT_URL` — без них в prod не стартует) → **admin-web**.
8. **telegram-bff** (`LESSONS_URL`, `ASSESSMENT_URL`; `LESSONS_TIMEOUT_MS=25000`, `LESSONS_FINISH_TIMEOUT_MS=45000` — значения по умолчанию) → **telegram-miniapp**.
9. **n8n:** `LESSONS_URL`, `ASSESSMENT_URL` → перезапуск: entrypoint импортирует и включает `lessons-tick` (каждые 15 мин) и `assessment-tick` (03:35 UTC). Ручной прогон обоих.
10. **Включение ИИ после проверки инструкций на реальной модели:** версии агентов v1/v2 опубликованы миграциями без прогона на anthropic. Сразу после выкладки в админке «Агенты» — запустить золотые тесты `teaching_coach`, `conversation_partner`, `independent_evaluator` (≈ $0,3–0,5 из месячного потолка; аварийная остановка их не блокирует). Если обязательный кейс провален — «Затраты» → аварийная остановка до исправления версии.
11. **Проверка:** Mini App — урок целиком (без ИИ и с ИИ), «Объясни проще», разговор с персонажем, итоги, «повторить» в плане, карта навыков, апелляция → решение → уведомление в Telegram; админка — «Агенты», «Контроль диалогов» (реплики с причиной → запись `qa.transcript_viewed` в аудите), «Затраты», обзор с блоками «Уроки» и «ИИ».
- Порог бюджета: потолок $20 в месяц, $0,05 на ученика в день, $0,03 на урок — правятся в «Затратах» (step-up). Лимит в Anthropic Console владелец ставит отдельно.

## 6. Выкладка релиза 4.1 (серверная озвучка)
Новый сервис `tts` (8115) — без публичного домена, без БД и шины, только Redis-кеш MP3. Голоса Piper скачиваются при сборке образа (≈ 160 МБ моделей, ОЗУ ≈ 0,5 ГБ).
```
uv run python infra/railway/extend.py --env-from .dev/railway-prod/learning-plan.env \
  --public-keys .dev/railway-prod-s4/public-keys.json --out .dev/railway-prod-s41 --only tts
```
1. **tts:** создать сервис из `tts.env` (Dockerfile `services/tts/Dockerfile`, без Pre-Deploy, healthcheck `/health/ready`, регион europe-west4, restart ON_FAILURE). Открытые ключи остальных сервисов не меняются: tts только проверяет токены telegram-bff (`VERIFY_ONLY`). Проверка: `/health/ready`; в логе `voice loaded` для двух голосов.
2. **telegram-bff:** `TTS_URL` из `updates.json`. Без него `POST /v1/speech` отвечает 503, Mini App откатывается на синтез устройства — поэтому порядок 1 → 2 не критичен.
3. **telegram-miniapp** — тот же коммит.
4. **Проверка на телефонах (Android и iOS в Telegram):**
   - тест на уровень, задание на аудирование: звук на полной громкости, прослушивание списывается только при реальном воспроизведении;
   - урок → разговор → «Прослушать»;
   - медиа без файла.

## 7. Выкладка спринта 5 поверх релиза 4.1 (память и повторения, чтение, произношение)
Новый сервис `memory` (8116, схема `memory`) — без публичного домена. Остальное — обновления существующих сервисов (автодеплой с main) с миграциями: catalog 0004–0005 (чтение, словарь курса, сид 12 текстов), ai-gateway 0004–0005 (`teaching_coach` v2, речь, подлимит), lessons 0002, assessment 0003, admin-identity 0005, identity-consent — политика 1.1.
```
uv run python infra/railway/extend.py --env-from .dev/railway-prod/learning-plan.env \
  --public-keys .dev/railway-prod-s4/public-keys.json --out .dev/railway-prod-s5 --only memory
```
Порядок важен (enum событий расширен, новые consumers memory читают историю стрима, сага удаления ждёт memory):
1. **База:** разовый `db-bootstrap` с `bootstrap.sql` из `railway-prod-s5` (схема и роли `memory`, `memory_owner`) → `BOOTSTRAP_OK` → удалить сервис.
2. **Открытые ключи:** `INTERNAL_JWT_PUBLIC_KEYS` из `updates.json` — всем существующим сервисам (catalog, assessment, ai-gateway, identity-consent должны принимать токены издателя `memory`).
3. **audit** (издатель `memory`) → **admin-identity** (права `memory.*`, `glossary.manage`) → **learning-plan**, **diagnostics**, **notifications** (новые consumers и шаблон `reviews_due`).
4. **catalog** → **assessment** → **ai-gateway** → **lessons**. Перед ai-gateway: если в prod есть черновик `teaching_coach` от сотрудника — миграция 0004 не создаст v2 (предупреждение в логе); удалить черновик и повторить деплой.
5. **memory:** сервис из `memory.env` (Dockerfile `services/memory/Dockerfile`, Pre-Deploy `alembic upgrade head`, healthcheck `/health/ready`, europe-west4, restart ON_FAILURE). Проверка: `/health/ready`; в логе consumers без повторяющихся ошибок.
6. **identity-consent** — после memory (новый домен саги `memory` и политика 1.1: при следующем входе каждый пользователь один раз подтверждает согласие).
7. **admin-bff** (`MEMORY_URL`) → **admin-web**; **telegram-bff** (`MEMORY_URL`) → **telegram-miniapp**.
8. **n8n:** `MEMORY_URL` → перезапуск: включается `memory-tick` (каждые 15 мин). Ручной прогон.
9. **Владелец:**
   - Azure Speech: ресурс Speech (регион, например `westeurope`), общие переменные проекта `AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION` (в чат и файлы не попадают) → Deploy ai-gateway. Без них «Произнести» скрыто.
   - «Агенты» → `teaching_coach` v2 → прогон золотых тестов на anthropic → публикация. До публикации перевод по тапу отвечает «перевод недоступен» (словарь курса работает).
   - Подлимит речи $5 в месяц — «Затраты ИИ → Лимиты» (по умолчанию уже 5).
10. **Проверка:** Mini App — урок → слова в «Словаре», «Повторение дня» (выбор, ввод, «Не помню», итоги), чтение с переводом по тапу и «в словарь», вопросы к тексту; «Произнести» (после ключа Azure; ребёнок — после согласия родителя в «Семье»); вечернее напоминание; админка — «Словарь курса» (очередь ИИ), «Контент → Чтение», «Память» ученика, «Аналитика забывания», затраты речи.

## 8. Выкладка релиза 5.1 (оценка произношения на своём сервере, политика 1.2)
Azure Speech не используется: запись распознаёт сервис `tts` (faster-whisper `base.en`, int8, CPU), сравнение со словами эталона и баллы — ai-gateway (провайдер `whisper`). Аудио не сохраняется нигде, расход $0. Новых сервисов нет; миграция ai-gateway 0006 (провайдер `whisper`, модель `whisper-base-en`).
1. **tts:** новый образ скачивает модель на этапе сборки — Hugging Face `Systran/faster-whisper-base.en`, коммит `3d3d5dee26484f91867d81cb899cfcf72b96be6c`. После первой сборки взять из лога строки `ASR_SHA256 not pinned …` и закрепить суммы следующим коммитом (build-arg `ASR_SHA256_*`). Переменные: `ASR_ENGINE=whisper` (по умолчанию), `ASR_CONCURRENCY=1`, `ASR_TIMEOUT_SECONDS=10`. Память — не меньше 1 ГБ (модель ≈ 150 МБ + Piper), CPU — 1–2 vCPU. `INTERNAL_JWT_PUBLIC_KEYS` tts должен содержать ключ издателя `ai-gateway`.
2. **ai-gateway:** `SPEECH_PROVIDER=whisper`, `TTS_URL=http://${{tts.RAILWAY_PRIVATE_DOMAIN}}:8115`; переменные `AZURE_SPEECH_*` удалить. Pre-Deploy `alembic upgrade head` (0006).
3. **identity-consent:** политика 1.2 (текст «запись распознаётся на серверах TilHero и сразу удаляется»). При следующем входе пользователь один раз подтверждает согласие; согласие на голос по политике 1.1 действует.
4. **admin-bff → admin-web:** «Агенты → Модели и цены» показывают «Свой сервер (Whisper)»; цена часа не редактируется.
5. **Проверка:** `GET /internal/v1/status` ai-gateway → `speech_available: true`; в Mini App «Произнести» в словаре и чтении → баллы по словам; время ответа ≤ 10 с; в логах tts нет текста и аудио. Нагрузку tts смотреть в Railway Metrics первые дни.

## 9. Выкладка спринта 6 поверх релиза 5.1 (игра и герои)
Новый сервис `gamification` (8117, схема `gamification`) — без публичного домена. Остальное — обновления существующих сервисов (автодеплой с main) с миграциями: learning-plan 0006 (`frozen_days`), notifications 0004 (категория `game`), admin-identity 0006 (права `game.*`, `wallet.adjust`), ai-gateway 0007 (`gameplay_director` → code).
```
uv run python infra/railway/extend.py --env-from .dev/railway-prod/learning-plan.env \
  --public-keys .dev/railway-prod-s5/public-keys.json --out .dev/railway-prod-s6 --only gamification
```
Порядок:
1. **База:** разовый `db-bootstrap` с `bootstrap.sql` из `railway-prod-s6` (схема и роли `gamification`, `gamification_owner`) → `BOOTSTRAP_OK`.
2. **Открытые ключи:** `INTERNAL_JWT_PUBLIC_KEYS` из `updates.json` — существующим сервисам (издатель `gamification`).
3. **audit** (издатель `gamification`) → **admin-identity** (права, роли) → **learning-plan**, **notifications** (consumers `game.*`), **identity-consent** (домен саги `gamification`) — автодеплой с main.
4. **gamification:** сервис из `gamification.env` (Dockerfile `services/gamification/Dockerfile`, Pre-Deploy `alembic upgrade head` — сид правил v1, 9 героев, 27 картинок, магазин, значки; healthcheck `/health/ready`, europe-west4, restart ON_FAILURE). Consumers читают стрим с начала (7 дней): прошлые уроки и повторения начисляются задним числом по дате события, уведомления о значках и росте героя по событиям старше 60 минут не отправляются. Бонус 2 заморозки получает каждый ученик при первом ходе (событие или первый запрос).
5. **telegram-bff**, **admin-bff**: `GAMIFICATION_URL=http://${{gamification.RAILWAY_PRIVATE_DOMAIN}}:8117` → **telegram-miniapp**, **admin-web**.
6. **n8n:** `GAMIFICATION_URL` → перезапуск: включается `game-tick` (каждые 15 мин).
7. **Проверка:** Mini App — главная (герой, уровень, тилы, заморозки, задания), выбор героя, магазин, история, значки, награды после урока; админка — «Герои», «Геймификация», «События и сезоны», блок «Игра» на главной; `game:tick` в n8n без ошибок; логи gamification без повторяющихся ошибок consumers.

## 10. Релиз 6.1 («Что нового» с иллюстрацией, автопубликация)
Ученики не узнали о релизах 5, 5.1 и 6: заметки «Что нового» публиковал вручную сотрудник. Релиз 6.1 добавляет иллюстрацию заметки и публикует заметку о спринтах 5–6 при выкладке. Новых сервисов и переменных нет. Миграции: experience-config **0006** (колонка `release_notes.illustration`, триггер неизменности дополнен ею) и **0007** (`s6-heroes` для 14+ и `s6-heroes-kids` для 6–13 — опубликованы, `published_by = system:release`, иллюстрация `s6-heroes`; приветствию `welcome-1` — иллюстрация `welcome`; черновик `2026.11` — в архив).
Порядок (автодеплой с main — у experience-config на время выкладки отключить автодеплой или выкладывать его вручную последним):
1. **Перед выкладкой:** в админке «Что нового» нет действующих заметок с метками `s6-heroes`, `s6-heroes-kids` (иначе миграция 0007 упадёт с `label is taken` — архивировать и повторить деплой).
2. **notifications** (кнопки рассылок: `heroes`, `shop`, `badges`, `game_history`, `game_settings`, `dictionary`, `reading`) → **telegram-bff**, **admin-bff** (поле `illustration`, новые маршруты).
3. **telegram-miniapp** (иллюстрации `public/whatsnew/*.webp`, заставка, переходы) → **admin-web** (выбор иллюстрации и предпросмотр; Docker-сборка копирует `apps/telegram-miniapp/public/whatsnew`, `Dockerfile.dockerignore` обновлён).
4. **experience-config** — последним: Pre-Deploy `alembic upgrade head` (0006, 0007). В одной транзакции: заметки, события `experience.release_note.published.v1` (notifications кладёт запись в центр уведомлений, категория `product`) и аудит `release_note.publish | update | archive` (`actor_type system`, `system:release`).
5. **Проверка:**
   - `SELECT slug, status, illustration, published_by FROM experience_config.release_notes ORDER BY seq` — `welcome-1` published `welcome`; `2026.11` archived; `s6-heroes`, `s6-heroes-kids` published `s6-heroes`, `system:release`; outbox experience-config без зависших событий;
   - админка «Что нового» — обе заметки «опубликована», в предпросмотре — картинка; «Аудит» — `release_note.publish` от `system:release`;
   - Mini App тестовым учеником, занимающимся до выкладки: при входе — «Что изменилось» с иллюстрацией, 6 карточек, «Подробнее» → выбор героя; детский профиль — версия на «ты»; повторный вход — заставки нет; новичок — знакомство с иллюстрацией `welcome`; центр уведомлений — запись «Что нового».
6. **Telegram-сообщение** о заметке нынешний notifications не отправляет (событие публикации → только центр уведомлений, `in_app_only`). Если нужно сообщение в Telegram — рассылка в админке «Рассылки» (кнопка «Выбор героя», сегмент 14–17 / 18+, детям рассылки не адресуются).
7. **Откат:** снять заметку — админка → «В архив» (ученики её больше не видят). Полный откат данных — `alembic downgrade 0006` в experience-config: удаляет обе заметки и их отметки просмотра, неотправленные события публикации, возвращает черновик `2026.11` и снимает иллюстрацию приветствия (уже ушедшие события и записи центра уведомлений остаются).


## 11. Выкладка спринта 7 поверх релиза 6.1 (социальное)
Новых сервисов нет. Миграции (Pre-Deploy `alembic upgrade head`): social **0002** (сообщество, друзья, блокировки, жалобы
и модерация, реферальные кампании и перенос рефералов спринта 6, реестр `member_id`), gamification **0002** (лиги, дуэли,
награды рефералов, дожитие pending спринта 6, проекции и `projection_loads`), lessons **0003** (наборы дуэлей, комнаты
уроков вдвоём), admin-identity **0007** (права `social.read`, `moderation.manage`, `referral.*`, `league.*`, `room.*`;
**support становится привилегированной**), ai-gateway **0008** (`cooperative_lesson_coach` — llm, черновик v1 с
golden-тестами, бюджет комнаты 0,10 $; `duel_host` → code; `referral_integrity_reviewer` → rules), identity-consent
**0005** и user-admin **0003** (категория уведомлений `game`), experience-config **0008** (меню админки 1.7.0 —
«Сообщество» после «Игры») и **0009** (заметки «Что нового» `s7-social` 14+ и `s7-social-kids` 6–13, иллюстрации
`s7-social` и `s7-family`).

**Переменные** (значения не в чат и не в репозиторий):
- `MEMBER_ID_KEY` — новый общий секрет ≥ 32 символов (`secrets.token_urlsafe(48)`), один на social, gamification и
  lessons: shared variable проекта и ссылка `${{shared.MEMBER_ID_KEY}}` в трёх сервисах. **Не менять после выкладки** —
  смена меняет все `member_id`. Без ключа social, gamification и lessons в prod не стартуют (и миграция social не идёт).
- gamification: `SOCIAL_URL` (:8109), `LESSONS_URL` (:8112), `DIAGNOSTICS_URL` (:8111), `IDENTITY_CONSENT_URL` (:8101).
- lessons: `SOCIAL_URL`, `IDENTITY_CONSENT_URL` (+ действующие `AI_GATEWAY_URL` и прочие).
- admin-bff: `SOCIAL_URL`.
- Новые callers в `infra/railway/setup.py` — открытые ключи JWT у всех уже есть (новых издателей нет).

Порядок:
1. **Перед мержем:** выставить переменные выше (автоперезапуск текущих деплоев безопасен — старый код их не читает);
   experience-config привязать к текущему коммиту main (`connect-service-source commitSha=<main>`), чтобы заметки
   «Что нового» опубликовались только после Mini App.
2. **Мерж → автодеплой** остальных сервисов. Зависимости разрешаются сами: начальная загрузка проекций gamification
   (семьи и дружбы — social, уровни — diagnostics, возраст и согласие — identity-consent) идёт в фоне и повторяется
   каждым `game:tick`, пока источники не ответят; learning-plan принимает `kind duel|pair` до первых уроков вдвоём.
3. **n8n** — перезапуск: `lessons-tick` теперь каждые 5 минут (обслуживание комнат).
4. **telegram-miniapp**, **admin-web** — по автодеплою; убедиться, что новая версия Mini App отдаётся
   (`/whatsnew/s7-social.webp`, `/whatsnew/s7-family.webp`).
5. **experience-config — последним:** снять привязку к коммиту (`connect-service-source` без `commitSha`) → 0008, 0009.
6. **Сотрудники support:** миграция admin-identity 0007 отзывает их сессии; при следующем входе — подключение TOTP.
   Предупредить заранее.
7. **Проверка:**
   - логи gamification: `projection bootstrap` без повторяющихся ошибок; `SELECT name, completed_at, items FROM
     gamification.projection_loads` — четыре строки (`families`, `friendships`, `levels`, `profiles`) завершены;
   - Mini App: профиль сообщества (ник, код друга), друзья и заявки, лиги (друзья, семья, общая 14+), дуэль, урок вдвоём,
     рефералы; детский профиль — только семья и выбор реплик; при входе — «Что изменилось» с иллюстрацией (детям —
     `s7-family`);
   - админка: «Сообщество» (друзья и жалобы, модерация, рефералы, лиги и дуэли, комнаты), права ролей, аудит;
   - ai-gateway: `cooperative_lesson_coach` v1 — черновик; до публикации владельцем комнаты идут по сценарию с выбором
     реплик.
8. **Факт выкладки 22.11.2026.** Начальная загрузка проекций gamification сначала падала с 401 у источников: открытый
   ключ издателя `gamification` (спринт 6) не был выставлен у social, diagnostics, identity-consent и lessons —
   `INTERNAL_JWT_PUBLIC_KEYS` из `.dev/railway-prod-s6/updates.json`, перезапуск gamification → все четыре загрузки
   завершены. **Правило:** при новом вызове «A → B» проверять, что у B в `INTERNAL_JWT_PUBLIC_KEYS` есть издатель A.
9. **Откат:** код — предыдущий деплой сервиса; данные — `alembic downgrade` соответствующих миграций (social 0001,
   gamification 0001 — `expired` → `void` у рефералов спринта 6, lessons 0002, experience-config 0007 — снимает заметки
   спринта 7). `MEMBER_ID_KEY` не удалять: при повторной выкладке нужен тот же ключ.

## 12. Выкладка спринта 8 (деньги и контроль ИИ) — продажи выключены
В этом релизе выкладывается только новый сервис **billing** (8118); **payments-edge** и **web-pay** — в будущем релизе
сайта оплаты (§14; решение владельца 29.11.2026 — релиз 8.1 продаёт только звёздами, §13): им нужны домен сайта,
настройка Login Widget в BotFather, договоры с провайдерами и реквизиты для чеков. Все флаги продаж выключены, поведение для учеников — как в спринте 7 (кроме того, что «Купить тилы» не
показывается, пока у товара нет цены в Stars).

Миграции (Pre-Deploy): billing **0001** (всё §1.1, каталог v1 черновиком), gamification **0003–0004** (`til_orders`),
lessons **0004** (удержания и ИИ-секунды), ai-gateway **0009** (уровни деградации, тариф ученика, стоимость занятий),
admin-identity **0008** (права `billing.*`, `subscriptions.override`, роль `finance`), user-admin **0004** (`tier`),
experience-config **0010** (меню 1.8.0 с «Деньгами» — включается, только если действующая версия 1.7.0 от
`system:release`; иначе включить вручную в «Конфигурации») и **0011** (заметки `s8-plus`, `s8-plus-kids` —
**черновики**, публикуются при включении продаж).

**Переменные** (генерирует `infra/railway/extend.py --only billing`, секреты — в `.dev/railway-prod-s8/`, не в чат):
- billing: БД (роли `billing_owner`/`billing` — db-bootstrap), ключ JWT издателя `billing`, `PAYMENTS_EDGE_TOKEN`,
  флаги `PAYMENTS_ENABLED`, `STARS_ENABLED`, `PAYME_ENABLED`, `CLICK_ENABLED`, `UZUM_ENABLED` — все `false`; ключи
  провайдеров — ссылки `${{shared.PAYME_KEY}}` и т. п. (общие переменные пустые до договоров, вводит владелец);
- `BILLING_URL` (:8118) — telegram-bff, admin-bff, lessons, telegram-bot-gateway, n8n (с ним включаются
  `billing-tick` и `billing-reconcile`); у billing — адреса identity-consent, gamification, telegram-bot-gateway (`BOTGW_URL`);
- lessons `BILLING_ENFORCED=false`, ai-gateway `PAYWALL_ENABLED=false`, telegram-bff `WEB_PAY_ENABLED=false`;
- **открытый ключ `billing`** — в `INTERNAL_JWT_PUBLIC_KEYS` всех сервисов, которые billing вызывает или которые
  вызывают billing (§11 п. 8: при новом вызове «A → B» у B должен быть ключ A). Проверить в логах первых вызовов, что
  нет 401.

Порядок:
1. Перед мержем — experience-config привязать к текущему коммиту main; billing — создать сервис, db-bootstrap
   (роли и схема `billing`), переменные; переменные `BILLING_URL`, `PAYWALL_ENABLED`, ключи — остальным (без
   перезапуска).
2. Мерж → автодеплой. **billing раньше telegram-bot-gateway** (повторное ревью, Н2): bot-gateway подтверждает
   Telegram платёжное обновление при 4xx billing.
3. Проверить: billing `/health/ready`, логи без 401 и DLQ; админка → «Деньги» открывается (каталог v1 черновиком);
   Mini App — экран «Подписка» показывает «пока недоступно», уроки идут как раньше.
4. experience-config — последним (снять привязку): меню 1.8.0; заметки s8 остаются черновиками.
5. Роль `finance` — назначить сотрудникам финансов; их вход — с TOTP.

**Включение продаж** — двумя релизами (решение владельца 29.11.2026): продажи за Telegram Stars — релиз 8.1 (§13:
цены в Stars, тестовый бот, оферта и тексты `/terms`, `/paysupport`, одним шагом `BILLING_ENFORCED` и `PAYWALL_ENABLED`,
`PAYMENTS_ENABLED`, `STARS_ENABLED`, заметки s8); сайт оплаты и Payme/Click/Uzum — будущий релиз (§14: фискальные
реквизиты, домен и Login Widget, договоры и ключи провайдеров, payments-edge и web-pay, флаги провайдеров и
`WEB_PAY_ENABLED`).

Откат: код — предыдущий деплой; данные — `alembic downgrade` (billing — удалить сервис после выгрузки; gamification
0002, lessons 0003, ai-gateway 0008, admin-identity 0007, user-admin 0003, experience-config 0009).

## 13. Релиз 8.1 — продажи звёздами
Решение владельца 29.11.2026: продажи — **только за Telegram Stars** в Mini App; сайт оплаты (web-pay), payments-edge и
Payme/Click/Uzum откладываются (§14). Цены (О1 закрыт): `plus_30d` — 250 ⭐ (нативная подписка Stars, 30 дней),
`plus_90d` — 650 ⭐ (разовый платёж), `til_100` — 25 ⭐, `til_550` — 125 ⭐, `til_1200` — 250 ⭐.

Что в релизе: новых сервисов, переменных и миграций, кроме **billing 0002**, нет.
- **billing:** миграция 0002 вписывает цены в Stars в черновик каталога v1 — только если черновик есть, это v1 и цены в
  Stars пусты (иначе ничего не трогает: правки сотрудника важнее); проверка каталога не требует фискальных реквизитов,
  пока ни один фиатный провайдер не включён флагом (`PAYME_ENABLED`, `CLICK_ENABLED`, `UZUM_ENABLED`), но сайт без
  реквизитов не продаёт — товара нет в каталоге сайта, заказ канала `web` — 409 `FISCAL_DATA_MISSING`, и это действует
  и тогда, когда провайдер включат позже (INTERNAL_API §1.2); §14 S2 — pre-checkout продления подписки Stars
  принимается только в окне ±3 суток от конца срока живой подписки, иначе `already_paid` (INTERNAL_API §1.5, §14);
  `GET …/trials:grant-all` — статус выдачи пробного (ревью F8-13).
- **admin-bff, admin-web:** статус «Пробный всем 14+» виден при загрузке «Тарифов» (и после перезагрузки), «Обновить
  статус» — чтение без TOTP; кнопка недоступна при `TRIAL_ON_ENFORCEMENT=false`.
- **telegram-miniapp:** закрытие счёта, пришедшее во время проверки после «неизвестно», не теряется (F8-11); счёт,
  который Telegram держит после потерянного закрытия, — «Окно оплаты не отвечает…» и «Отменить заказ» (F8-14).
- **telegram-bff:** текст ошибки `FISCAL_DATA_MISSING`. web-pay (текст той же ошибки) не выкладывается.

**До выкладки (владелец):**
1. **Правила использования (О6) — готово, выходят с релизом 9.** Решение владельца 04.12.2026: по образцу GymBot —
   «Правила использования TilHero» (RU/UZ) **без реквизитов юрлица**, простым языком: возраст и согласия, данные,
   подписка TilHero Плюс (250 ⭐ / 30 дней с автопродлением Telegram, 650 ⭐ / 90 дней разово), тилы, покупки и возврат
   (В11), поддержка `/paysupport`. Страница — `apps/telegram-miniapp/public/legal/offer.html`, адрес
   **`https://telegram-miniapp-production-c38e67a1.up.railway.app/legal/offer`** (Caddy `handle /legal/*`; адрес не
   менять — на него без `TERMS_URL` ведёт кнопка `/terms` бота). Тексты `/terms` бота и галочка на экране покупки
   Mini App называют документ «правила использования». Этот же адрес — в `offer.url` каталога («Порядок», шаг 2).
   Анти-стиринг проверяет и `public/`: без сайта, Payme, Click, Uzum, цен в сумах и «только звёздами». Сайт оплаты
   (§14) потребует отдельную оферту с реквизитами — когда появится юрлицо.
2. **Тестовый бот (S1, S3–S5) — желательно.** Покупка подписки и пакета тилов в тестовой среде Telegram
   (`TELEGRAM_TEST_ENV=true` у bot-gateway stage); статусы `openInvoice` и события `deactivated`/`activated` на
   Android, iOS, Desktop (F8-11 и F8-14 закрыты в коде, источник истины — billing). S2 больше не блокирует запуск:
   правило безопасно в обоих случаях; на тестовом боте стоит посмотреть, приходит ли pre-checkout на продление (через
   30 дней — в логе bot-gateway `pre_checkout_query` по payload первого заказа).
3. В prod выключено: billing `PAYMENTS_ENABLED=false`, `STARS_ENABLED=false`, `PAYME_ENABLED=CLICK_ENABLED=UZUM_ENABLED=false`,
   `TRIAL_ON_ENFORCEMENT=false`; telegram-bff `WEB_PAY_ENABLED=false`; lessons `BILLING_ENFORCED=false`; ai-gateway
   `PAYWALL_ENABLED=false`. Сервисов payments-edge и web-pay нет.

**Порядок:**
1. **Мерж → автодеплой** billing (Pre-Deploy `alembic upgrade head` → 0002), admin-bff, admin-web, telegram-bff,
   telegram-miniapp. experience-config в релизе не меняется (заметки s8 уже черновики). Проверка:
   - billing `/health/ready`; в логе Pre-Deploy — `Running upgrade 0001 -> 0002`;
   - `SELECT version, status, validated_hash IS NULL AS needs_check, (SELECT jsonb_object_agg(p->>'code', p->'price_stars')
     FROM jsonb_array_elements(payload->'products') p) FROM billing.catalog_versions` → `1 | draft | t |
     {"plus_30d": 250, "plus_90d": 650, "til_100": 25, "til_550": 125, "til_1200": 250}`. Если цен нет — черновик уже
     правили в админке, 0002 его не тронул: вписать цены вручную («Тарифы и товары», поля «Цена, Stars»);
   - Mini App: «Подписка» — «пока недоступно», уроки как раньше; админка → «Деньги» открывается.
2. **Владелец активирует каталог:** админка → «Деньги» → «Тарифы и товары» → черновик v1: цены ⭐ 250 / 650 / 25 / 125 /
   250, у `plus_30d` «Как продаётся за Stars» — подписка Telegram; вписать «Ссылка на оферту» (`offer.url`, «До
   выкладки» п. 1 — заглушка `*.invalid` проверку в prod не пройдёт); «Сохранить» → «Проверить»: ошибок нет;
   предупреждения — фискальные
   реквизиты и ИНН (сайт выключен — ожидаемо), `provider_disabled:*` → «Активировать» (комментарий, TOTP). Проверка:
   версия v1 «активна», в «Аудите» `billing.catalog_activated`; в outbox billing — `billing.catalog.activated.v1`. Если
   «Проверить» требует реквизиты — у billing включён флаг провайдера сайта: выключить (шаг «До выкладки» п. 3).
3. **billing:** `PAYMENTS_ENABLED=true`, `STARS_ENABLED=true`; провайдеры сайта остаются выключены
   (`PAYME_ENABLED=CLICK_ENABLED=UZUM_ENABLED=false`), у telegram-bff `WEB_PAY_ENABLED=false`. Перезапуск billing.
   Проверка: админка → «Деньги» → «Финансовый обзор» → «Провайдеры» — Telegram Stars включён, Payme/Click/Uzum
   выключены; Mini App → «Подписка» — тарифы за ⭐ (250 — «продлевается каждые 30 дней», 650 — разовый), «Купить
   тилы» — 25 / 125 / 250 ⭐.
   Пэйвола ещё нет: уроки идут как раньше.
4. **Контрольная покупка владельцем:** Mini App в своём профиле (18+) → «Купить тилы» → `til_100` (25 ⭐) → окно
   Telegram → оплатить → «Зачислено: 100 тилов». Проверка: «Деньги» → «Заказы и платежи» — заказ `fulfilled`, Stars,
   25 ⭐; баланс тилов +100; пунктов сверки нет. **Возврат из админки:** карточка заказа → «Возврат» (причина, TOTP) →
   «выполнен»; звёзды вернулись на баланс владельца (Telegram присылает `refunded_payment`), тилы списаны (не тратить
   их до возврата — иначе `REFUND_NOT_ALLOWED tils_spent`).
5. **Одним шагом** `BILLING_ENFORCED=true` (lessons) и `PAYWALL_ENABLED=true` (ai-gateway): обе переменные — в
   одном наборе staged changes Railway, один Deploy (иначе с 90 % бюджета ИИ выключится всем — повторное ревью, Н4).
   Проверка: урок 14+ без подписки — с готовыми вариантами ответа и плашкой «О подписке»; админка → «Затраты и лимиты» —
   режим `auto`, уровень `normal`.
6. **«Пробный всем 14+»:** billing `TRIAL_ON_ENFORCEMENT=true` (перезапуск) → админка → «Тарифы и товары» → «Пробный
   всем 14+» (причина, TOTP) → блок «Выдача пробного идёт / завершена» (виден и после перезагрузки страницы, «Обновить
   статус» — без TOTP). После «завершена» — `TRIAL_ON_ENFORCEMENT=false` (повтор команды второй проход не запускает).
7. **Заметки «Что нового»:** админка → «Что нового» → `s8-plus` и `s8-plus-kids` (черновики миграции experience-config
   0011) → «Опубликовать». Тексты — только про подписку за звёзды Telegram, пробный период и тилы за звёзды (без сайта и
   других способов оплаты); детская — без цен и призывов купить.
8. **Проверка после запуска:** Mini App — оформление подписки 250 ⭐ поверх пробного (подтверждение замены пробного),
   «История платежей», автопродление выкл./вкл.; детский профиль — без цен и кнопок; бот `/paysupport` → «Написать в
   поддержку», `/terms` → правила использования открываются; поддержка — категория «Вопрос по оплате».

**Что смотреть в логах** (первые сутки):
- billing: нет 401 и DLQ; нет `STARS_UNMATCHED` (платёж без выдачи — пункт сверки, разбор в «Сверке»), `stars
  pre-checkout over budget`, `stars payment not recorded`; журнал `provider_calls` — `pre_checkout` `ok` и
  `ok:false:<код>` (ожидаемые отказы: `order_closed` — истёкший счёт, `already_paid` — повторная оплата той же ссылки);
  «Сверка» — без открытых пунктов после `billing-reconcile` (23:15 UTC);
- telegram-bot-gateway: `pre_checkout_query` отвечен (≤ 10 с), `successful_payment` и `refunded_payment` → billing
  2xx; нет повторяющихся 503 одного и того же обновления;
- gamification: зачисление тилов по `billing.order.paid.v1` и списание по возврату; lessons, ai-gateway — после шага 5
  уровень деградации не «только подписчики» для всех; n8n `billing-tick` (каждые 5 мин) без ошибок.

**Откат:**
- остановить продажи — billing `STARS_ENABLED=false`: новые заказы и pre-checkout новых заказов отклоняются, платёж по
  уже одобренному счёту записывается, живые подписки Stars продлеваются (S2); остановить и продления —
  `PAYMENTS_ENABLED=false` (pre-checkout продления — отказ, если Telegram его присылает). Покупки возвращаются из
  админки («Возврат»; подписка — с отменой автопродления);
- пэйвол — одним шагом `BILLING_ENFORCED=false` и `PAYWALL_ENABLED=false`;
- заметки — «Что нового» → «В архив»; каталог — новая версия («Тарифы и товары») или «Откатить» на архивную, если
  после v1 активировали другие (сам v1 остаётся активным — при выключенных флагах он ничего не продаёт);
- код — предыдущий деплой сервиса; данные 0002 — `alembic downgrade 0001` у billing возвращает пустые цены в Stars,
  только если черновик v1 не трогали и не активировали (активированный каталог миграция не меняет).

## 14. Будущий релиз — сайт оплаты и Payme/Click/Uzum (не в 8.1)
Пункты чек-листа §12, отложенные решением владельца 29.11.2026:
- **фискальные реквизиты** (О4): юрлицо, ИНН / ПИНФЛ, ИКПУ и код упаковки каждого товара, ставка НДС, схема
  (комиссионер, my.soliq.uz); вычитка оферты для сайта; округление НДС Click — с бухгалтером;
- **домен сайта оплаты** (О5), BotFather → Login Widget (Allowed URLs, Client ID/Secret — только в переменные
  telegram-bff: `TELEGRAM_LOGIN_CLIENT_ID`, `TELEGRAM_LOGIN_CLIENT_SECRET`), `WEB_PAY_ORIGIN` у billing и telegram-bff;
- **договоры и ключи** Payme/Click (Uzum — после спецификации, О7), URL колбэков `https://<payments-edge>/pay/...`,
  IP-адреса (О8); песочницы — P1–P6, C1–C4 (INTERNAL_API §14);
- создать **payments-edge** и **web-pay** (`extend.py --only payments-edge,web-pay`), `PAYMENTS_EDGE_TOKEN` у billing и
  payments-edge;
- **каталог:** новая версия с реквизитами и `merchant.tin` при уже включённом флаге провайдера (проверка потребует
  реквизиты всех товаров сайта; без них заказ сайта — 409 `FISCAL_DATA_MISSING`), активация со step-up;
- флаги провайдеров (`PAYME_ENABLED`, `CLICK_ENABLED`, затем `UZUM_ENABLED`), затем `WEB_PAY_ENABLED=true` у telegram-bff;
  контрольная оплата и возврат каждым провайдером; e2e-сценарий сайта — `infra/e2e/run_local.sh money` (шаги
  Payme/Click/Uzum).

## 15. Выкладка спринта 9 «Уровень и слова»

Новых сервисов нет. Новый вызов: **learning-plan → lessons** (статус «Проверить уровень»); открытый ключ learning-plan у
lessons уже есть (полный набор ключей с 29.11, §12) — ключи JWT не меняются.

**Миграции** (preDeploy): catalog 0006 (модуль «Первые шаги», 27 наборов слов, курс v2 с `m0-start` первым, CHECK вида
`word_set`), lessons 0005 (`kind level_check`, отзывы о сложности, попытки проверки уровня), learning-plan 0007 (кеш пар
catalog) и 0008 (рабочий уровень), memory 0002 (наборы слов, режим learn), experience-config 0012 (публикует «Что
нового» `s9-words` и `s9-words-kids`).

**Переменные:**
- lessons: **`LESSON_FORMAT`** (`micro` | `classic`, по умолчанию `micro`) — формат **новых** сессий урока. На время
  выкладки — `classic` (старые telegram-bff и Mini App не умеют шаги короткого урока); начатые сессии доигрываются в
  своём формате, «Проверка уровня» от настройки не зависит; при `classic` карточка урока и части для списков — без
  частей (Mini App показывает этапы урока);
- learning-plan: `LESSONS_URL=http://${{lessons.RAILWAY_PRIVATE_DOMAIN}}:8112` (без неё статус проверки уровня
  берётся по умолчанию «доступна»), `LESSONS_TIMEOUT_SECONDS` — по умолчанию;
- memory: `WORD_SETS_MAX_AGE_SECONDS` (по умолчанию 300), `PAIR_COURSES` — по умолчанию;
- telegram-bff: `LESSONS_READ_TIMEOUT_MS` (по умолчанию 8000) — технический долг спринта 9.

**Почему порядок важен (ревью бэкенда спринта 9, 🟡 1).** Railway выкладывает **все** сервисы на каждый push в main, и
порядок готовности не гарантирован. Новый telegram-bff терпит старые lessons и memory (поля спринта 9 необязательны,
подставляется прежнее поведение — `services/telegram-bff/README.md`, «Окно выкладки»), но старый telegram-bff
отвергает шаги короткого урока (503), а старый Mini App у открытого приложения их не покажет. Поэтому фронт ученика
закрепляется на текущем коммите, lessons до конца выкладки создаёт классические уроки, а новые части включаются по
одной, с проверкой после каждой.

**Порядок (без простоя):**
1. **До мержа:**
   - закрепить на текущем коммите main (`connect-service-source … commitSha=<текущий main>`) **telegram-bff,
     telegram-miniapp и experience-config** — мерж их не перевыложит;
   - lessons: `LESSON_FORMAT=classic`; learning-plan: `LESSONS_URL` — в staged changes **без перезапуска** (применятся
     при выкладке мержа; старый lessons переменную не читает).
2. **Мерж → автоматическая выкладка остальных.** Дождаться в логах Pre-Deploy миграций (catalog `0005 -> 0006`,
   lessons `0004 -> 0005`, learning-plan `0006 -> 0007 -> 0008`, memory `0001 -> 0002`) и зелёного `/health/ready`
   **catalog, assessment, lessons, learning-plan, memory, diagnostics**. Порядок между доменами не критичен: assessment
   принимает поле `practice` нового lessons (при `classic` его и нет); catalog желательно раньше memory и learning-plan
   (наборы и курс v2; до него «Наборы слов» недоступны, план — по курсу v1). admin-bff и admin-web выходят
   вместе с доменами (только сотрудники: пока catalog и lessons не готовы, новые блоки админки могут отвечать 503).
   Проверить: логи без 401 и 5xx; у learning-plan — вызовы lessons `level-checks/status` без 401; Mini App (ещё
   старый) — уроки идут как раньше (классический урок, «Повторение дня»).
3. **telegram-bff — снять закрепление** (`connect-service-source` без `commitSha`) → `/health/ready`. Проверить:
   логи без `domain response does not match the contract` и 503 `UPSTREAM_UNAVAILABLE`; старый Mini App — «Продолжить
   урок», старт урока, шаги, «Повторение дня» работают.
4. **telegram-miniapp — снять закрепление** → проверить: «Уроки» → «Все уроки» (уровни, «Мой уровень»), «Словарь» →
   «Наборы слов» → набор → «Учить 5»; карточка урока — прежние этапы (`classic`), урок проходится до итогов. Правила использования (§13 «До выкладки» п. 1):
   `GET /legal/offer` → 200, `/legal/nope` → 404, бот `/terms` → страница открывается.
5. **lessons: `LESSON_FORMAT=micro`** (перезапуск) → новый урок — короткий: карточка «3 части», шаги знакомства,
   «Часть 1 из 3 готова»; классические сессии, начатые раньше, доигрываются по-старому.
6. **experience-config — последним** (снять закрепление) → 0012 публикует заметки s9 (заметка ведёт в «Все уроки» и
   «Наборы слов» — они уже работают).

**Откат — в обратном порядке и без отката миграций:**
1. experience-config — заметки s9: «Что нового» → «В архив» (или закрепить предыдущий коммит и `alembic downgrade
   0011` — миграция вниз только снимает заметки).
2. lessons: **`LESSON_FORMAT=classic`** — новые уроки снова классические (главный рычаг: короткий урок выключается
   без отката кода; начатые короткие сессии доигрываются — код lessons остаётся новым).
3. telegram-miniapp — предыдущий деплой (новый telegram-bff старому Mini App не мешает).
4. telegram-bff — предыдущий деплой **только если** откатываются и домены: старый BFF не знает причин плана
   `working_level_*` / `level_checked` (503 «Мой план» у учеников, выбравших уровень) и вида занятия `level_check`
   (503 «Продолжить» у начатой проверки уровня), а при `LESSON_FORMAT=micro` — шагов короткого урока.
5. Домены (catalog, lessons, learning-plan, memory) — предыдущий деплой только при критической ошибке в них; новые
   таблицы и строки старый код не читает. Незавершённые короткие сессии и проверки уровня старый lessons не доиграет;
   инструмента массовой отмены нет — до отката кода lessons держать `LESSON_FORMAT=classic`, пока активных коротких
   сессий не останется (пауза живёт 72 ч; запрос — `SELECT count(*) FROM lessons.sessions WHERE status IN ('ready',
   'in_progress','paused') AND (plan->>'format' = 'micro' OR kind = 'level_check')`, только чтение), SQL-правок не
   делать (события, удержания billing).

**Миграции вниз — не делать** (ревью бэкенда спринта 9, 🟢 4): lessons 0005 вниз удаляет **все** сессии `micro` и
`level_check`, в том числе завершённые с итогами (learning-plan и gamification их уже учли — история ученика и XP
разойдутся); catalog 0006 вниз удаляет все наборы слов (и созданные сотрудниками после выкладки) и откатывает курс
только если опубликован курс сида — если сотрудник опубликовал свою версию курса с `m0-start`, модуль удалится из-под
опубликованного курса; learning-plan 0008 вниз стирает рабочие уровни и историю, memory 0002 вниз — кеш наборов и режим сессий
(сессии learn становятся обычными повторениями).
Вместо этого: откат кода фронта (шаги 1–4) + `LESSON_FORMAT=classic`; данные спринта 9 остаются и снова в деле при
повторной выкладке.

## 16. Выкладка спринта 10 «Китайский язык»

Новых сервисов нет. Новые вызовы: **memory → catalog** `GET /internal/v1/pairs` (адрес и ключ memory у catalog уже
есть) и **tts → catalog** `GET /internal/v1/tts/pinyin-hints` (авторский пиньинь китайского контента для озвучки, ревью
фронтенда M10-2). tts раньше только проверял токены (`VERIFY_ONLY`), теперь он **издатель** внутреннего JWT: его
открытый ключ должен быть в `INTERNAL_JWT_PUBLIC_KEYS` catalog (§11 п. 8: «при новом вызове A → B у B должен быть
издатель A»). Закрытый ключ tts заменён новым (см. ниже: прежний ничего не подписывал).

**Миграции** (preDeploy): catalog `0006 -> 0007 -> 0008` (0008 — самая долгая: 72 урока, 72 сценария с тестовым
прогоном графа, 49 наборов, словарь `ru-zh`; публикует курс `zh-core` и пару `ru-zh`), diagnostics `0003 -> 0004`,
learning-plan `0008 -> 0009`, memory `0002 -> 0003` (CHECK `review_tasks` сканирует таблицу под блокировкой — число
строк оценить заранее, только чтение: `SELECT count(*) FROM memory.review_tasks`), ai-gateway `0009 -> 0010`,
gamification `0004 -> 0005` (колонка `learners.course_pair` без значения по умолчанию — без перезаписи таблицы; пара
дуэли — пара плана, ревью бэкенда 🟡2), experience-config `0012 -> 0013`.

**Переменные и сборка:**
- tts: **`CATALOG_URL=http://${{catalog.RAILWAY_PRIVATE_DOMAIN}}:8110`** (новая; без неё озвучка китайского — по G2P,
  как до исправления M10-2); `TTS_ZH_HINTS_ENABLED` (по умолчанию `true`; `false` — рычаг: чтение по G2P),
  `TTS_ZH_HINTS_REFRESH_SECONDS` (600: правка контента в админке доходит до озвучки за ≤ 10 мин), `TTS_ZH_HINTS_RETRY_SECONDS`
  (60), `TTS_ZH_HINTS_TIMEOUT_SECONDS` (10) — по умолчанию. `TTS_ZH_ENABLED` — рычаг (`false` — китайский 503
  `VOICE_UNAVAILABLE`, Mini App — синтез устройства; английский и распознавание работают); `TTS_ZH_MODEL` должен совпадать
  с build-arg `KOKORO_MODEL` образа; голоса `TTS_VOICE_ZH_CN` / `TTS_VOICE_ZH_CN_M`, `TTS_ZH_LARGE_PINYIN`,
  `TTS_ZH_CONCURRENCY`, `TTS_ZH_THREADS` — по умолчанию, дальше по замеру.
- Ключ tts у catalog — **`INTERNAL_JWT_PUBLIC_KEYS_EXTRA`** (новая переменная py-common, JSON `{issuer: pub}`,
  объединяется с `INTERNAL_JWT_PUBLIC_KEYS`; тот же издатель с другим ключом — ошибка запуска). Причина: локальная
  копия действующего `public-keys.json` утрачена 05.12.2026 (сброс стенда удалял весь `.dev`, исправлено в
  `infra/dev/stack.sh`), а значения переменных Railway подключённому приложению не отдаются. Поэтому вместо
  `extend.py --issuer-env` (он перезаписывает набор целиком):
  - tts — **новый** `INTERNAL_JWT_PRIVATE_KEY` (`.dev/railway-prod-s10/tts.private`; прежний ключ tts ничего не
    подписывал — tts был только проверяющим, замена безопасна) и `CATALOG_URL`;
  - catalog — `INTERNAL_JWT_PUBLIC_KEYS_EXTRA` из `.dev/railway-prod-s10/catalog-extra.json` (`{"tts": "<pub>"}`).
  Обе — `set-variables skipDeploys:true` до мержа: старый catalog переменную не читает, старый tts новым ключом не
  подписывает. Действующий набор `INTERNAL_JWT_PUBLIC_KEYS` не трогается. Для будущих `extend.py` действующий
  `public-keys.json` восстановит владелец: скопировать значение `INTERNAL_JWT_PUBLIC_KEYS` любого сервиса из
  дашборда Railway (это открытые ключи) в `.dev/railway-prod/public-keys.json`, добавить `tts` из
  `catalog-extra.json` — тогда `EXTRA` можно убрать.
- gamification `NO_DUEL_PAIRS`, memory `PAIR_COURSES` / `REVIEW_VOICE_ZH` — по умолчанию; ai-gateway
  `AI_ALLOW_FAKE_TEST_PUBLISH` в prod не задавать.
- **SHA-256 Kokoro** (ревью бэкенда 🟡4 а): build-arg `KOKORO_SHA256_MODEL` / `KOKORO_SHA256_VOICES` пусты — первая
  сборка tts печатает `KOKORO_SHA256 not pinned for …/kokoro-v1.1-zh.onnx:` и `…/voices-v1.1-zh.bin:` с суммами (со
  стенда разработки GitHub Releases недоступен — как суммы модели распознавания 20.11.2026, §8). Суммы из лога —
  значениями по умолчанию `ARG` в `services/tts/Dockerfile` **следующим коммитом** (сверить размеры из `ls -la` лога:
  модель fp32 ≈ 326 МБ, голоса ≈ 53 МБ); после него в логе сборки строк `not pinned` нет, а замена файла в релизе
  GitHub валит сборку. До закрепления не пересобирать tts без нужды. **Закреплены 05.12.2026** (модель `859f9ded…e326`, голоса
  `14cb6186…3acd`).

**До мержа:**
1. Зелёный CI и e2e 1–10 на стенде (`infra/e2e/run_local.sh test`, `zh`).
2. tts: лимит памяти сервиса — с запасом на Kokoro (+0,7–0,8 ГБ к прежнему, §8 — не меньше 1 ГБ): нехватку памяти при
   загрузке процесс не переживёт (сбой загрузки Kokoro без OOM — не фатален: английский работает, `zh: failed`).
   Замер после выкладки (метрики Railway): RSS после старта, время синтеза фразы 10–30 иероглифов — решение fp32 / fp16.
3. Закрепить на текущем коммите main **telegram-bff, telegram-miniapp, experience-config** (как в §15).
4. `set-variables skipDeploys:true` (выше): tts — `INTERNAL_JWT_PRIVATE_KEY` (новый) и `CATALOG_URL`; catalog —
   `INTERNAL_JWT_PUBLIC_KEYS_EXTRA`. Без перезапуска; применятся при выкладке мержа.

**Порядок:**
1. **Мерж → домены.** Дождаться миграций в логах Pre-Deploy и зелёного `/health/ready` catalog, assessment, lessons,
   learning-plan, memory, diagnostics, gamification, notifications, ai-gateway, tts. Порядок между доменами: assessment
   не позже lessons (старый assessment — 422 на `target_language`); catalog — первым из читающих пары (lessons, memory,
   learning-plan, BFF берут из справочника `target` и `audiences`; tts — подсказки чтения, до catalog — G2P и повтор
   через минуту). Пока фронт закреплён, занятий `ru-zh` нет — окно доменов для учеников безопасно, кроме «Мои языки» (п. 2).
   Проверить:
   - английский путь старого Mini App — урок, «Повторение дня», наборы, **дуэль** (в т. ч. у ученика с диагностикой
     китайского — пара дуэли теперь пара плана), озвучка;
   - tts: в логе `voice loaded kokoro-v1.1-zh:zf_001` и `pinyin hints loaded {items ≈ 3350, skipped 0}`; в логе сборки —
     суммы Kokoro (закрепить, см. выше). `GET /health/voices` (без авторизации, из приватной сети) →
     `{"en": "ok", "zh": "ok", "zh_pinyin_hints": {"state": "ok", …}}`. `zh: failed` — в логе `Kokoro zh model failed to
     load` (английский и распознавание работают, китайский — синтез устройства): файлы образа, словарь, голоса, память;
     подсказки `error` / `pinyin hints refresh failed` с 401/403 — у catalog нет `INTERNAL_JWT_PUBLIC_KEYS_EXTRA` с ключом tts (до мержа п. 4);
   - ai-gateway — агенты `*_zh` в реестре, версии — черновики; gamification — миграция 0005.
2. **Сразу — telegram-bff** (снять закрепление): с публикации `ru-zh` (catalog 0008) до этого шага старый BFF и старый
   Mini App показывают «Китайский · Активный» всем, включая детей (ревью бэкенда 🟡5 а). Чтобы окно было нулевым —
   в админке «Языки» сразу после catalog перевести `ru-zh` в `planned` и вернуть `published` после этого шага. Проверить:
   `/v1/languages` — взрослому `ru-zh` доступна, ребёнку её нет; `PUT /v1/languages/active` ребёнком — 409
   `PAIR_NOT_AVAILABLE`; `PATCH /v1/plan {course_pair}` при начатом уроке другого языка — 409 `SESSION_ACTIVE`; логи без
   `domain response does not match the contract`. Ключ активной пары в Redis — теперь «пара|версия плана»
   (`<prefix>pair:<learner_id>`; старый ключ без версии читается и перезаписывается).
3. **telegram-miniapp** (снять закрепление) → AT-116, AT-117, AT-118 на prod-аккаунте сотрудника: онбординг с выбором
   языка, переключение, короткий урок китайского до итогов, словарь и наборы раздельно, озвучка zh — в уроке A2 «Сколько
   времени?» «多长时间» звучит **cháng** (а не zhǎng), в наборе «Прилагательные HSK 2» — 长 cháng.
4. **Прогрев кеша** (К19): `services/tts/scripts/warm_zh.py --dry-run` (число текстов), затем вне пиковых часов
   `--concurrency 1` (единственный слот синтеза китайского `TTS_ZH_CONCURRENCY=1` делится с учениками); `--speeds
   normal,slow` и `--all-voices` — только если хватает времени. Скрипт берёт закрытый ключ telegram-bff (переменные
   `railway run --service telegram-bff`) — не логировать, не запускать в CI; адрес tts — приватный, запуск — откуда он
   виден. Перед прогревом скрипт проверяет `/health/voices`: китайский голос недоступен или подсказки чтения ещё не
   загружены — выход 2 (повторить позже; иначе прогрев положил бы в кеш звук G2P). Итог: `errors` пусто, `reading` —
   почти всё `content` (по G2P — только тексты диагностики, у них подсказок нет); повторный запуск — только `hit`.
5. **experience-config — последним** (0013 публикует «Что нового» `s10-zh`, ведёт в «Мои языки»).
6. **Агенты `*_zh`** — отдельный шаг владельца: прогон золотых кейсов на anthropic → публикация в админке; до этого
   китайский идёт без ИИ (варианты), это норма (К13). После публикации — AT-125.

**Откат — в обратном порядке, без миграций вниз:**
1. experience-config — заметка `s10-zh` «В архив».
2. Китайский выключается без отката кода: в админке «Языки» пара `ru-zh` → `planned` (новые переключения — 409,
   «Мои языки» — «скоро»); tts: `TTS_ZH_ENABLED=false` при проблемах синтеза, `TTS_ZH_HINTS_ENABLED=false` — если
   подсказки чтения мешают (чтение по G2P; звук по ключам с подсказкой остаётся в кеше до TTL и не отдаётся). Ученики с
   активной `ru-zh` после перевода пары в `planned` получают 409 `PAIR_NOT_AVAILABLE` в «Мой план» — им нужно
   переключиться на английский (`PUT /v1/languages/active` `ru-en` работает); массового инструмента нет — заранее
   подготовить сообщение поддержки, SQL по `plans` не делать (события, кеш пары BFF).
3. telegram-miniapp, затем telegram-bff — предыдущий деплой только вместе с п. 2 (старый BFF не знает пару плана и
   поведёт ученика `ru-zh` по английскому). После любого ручного изменения пар — удалить ключи `<prefix>pair:*` в Redis
   (SCAN + DEL), иначе BFF до 24 ч использует прежнюю пару (старый BFF ключ нового формата «пара|версия» не читает и
   перечитывает план — это безопасно).
4. Домены — предыдущий деплой только при критической ошибке; новые колонки и таблицы старый код не читает. Старый
   gamification снова берёт пару дуэли из последней диагностики (🟡2 вернётся), старый lessons снова стартует сценарий
   другой пары (🟡3), старый tts валится целиком при сбое Kokoro (🟡4) и читает многочтения по G2P (M10-2). Откатывать
   tts — с `CATALOG_URL` (лишняя переменная старому tts не мешает).

**Миграции вниз — не делать:** learning-plan 0009 вниз падает, пока есть план не на `ru-en`; catalog 0008 вниз
удаляет весь сид `zh-core` и возвращает `ru-zh` в `planned` (у учеников остаются сессии, карточки и планы `ru-zh`);
memory 0003 вниз падает при заданиях китайского; diagnostics 0004 вниз удаляет тест, на который ссылаются сессии;
ai-gateway 0010 вниз удаляет версии, прогоны, кейсы и строки `usage` агентов `*_zh` (история расходов ИИ);
gamification 0005 вниз безопасна (только колонка), но не нужна — старый код колонку не читает.

## 17. Выкладка спринта 11 «Узбекский язык»

Новых сервисов и вызовов нет: lessons, memory, learning-plan, diagnostics и telegram-bff берут голос пары `voice` из
уже вызываемого справочника catalog `GET /internal/v1/pairs`, ключи внутреннего JWT не меняются. Новое в
инфраструктуре — **том Railway у tts** (`/data/tts`, постоянное хранилище озвучки узбекского, INTERNAL_API спринта 11
§6.2, уточнение 5) и, после выбора модели владельцем, движок синтеза (поток V): адаптер в образе tts или отдельный
сервис синтеза `tts-uz` (`TTS_UZ_ENGINE=remote`, по умолчанию). Если появится `tts-uz` — это отдельная выкладка: его
`INTERNAL_JWT_PUBLIC_KEYS` (или `INTERNAL_JWT_PUBLIC_KEYS_EXTRA`, §16) — с открытым ключом издателя tts
(`.dev/railway-prod-s10/tts.private`), сам `tts-uz` никого не вызывает (`services/tts/README.md`, «Контракт удалённого
движка»). Релиз без серверного голоса узбекского допустим (К7): озвучка устройством при наличии голоса, иначе кнопки
нет, шагов «на слух» нет.

**Миграции** (preDeploy):
- catalog `0008 -> 0009 -> 0010`. 0009 — язык `uz` (`variants ["uz-UZ"]`, `tts null` — голоса нет, К7), пара `ru-uz`
  (`ui_locales ["ru"]` — тексты контента только по-русски, К5; `audiences ["teens","adults"]`), у языка `en`
  `tts.provider` `device -> server` (только если строка равна значению сида 0002: с релиза 4.1 английский озвучивает
  tts, а с спринта 11 из этого поля строится `voice` пары). **`ui_locales` пар приводятся к верным значениям
  независимо от текущих** (ревью бэкенда 🟡3): `ru-en` и `ru-zh` → `["ru","uz"]`, `ru-uz` → `["ru"]`. Почему: до
  спринта 11 поле никто не читал, а старая админка давала менять его флажками; теперь это локали текстов контента
  (проверка `LOCALE_NOT_ALLOWED`, локаль переводов memory и lessons), и у пары с курсом в админке оно не меняется (422
  `PAIR_INVALID`) — другое значение у `ru-en` / `ru-zh` остановило бы публикацию английского и китайского контента с
  UZ-текстами и дало бы ученикам с UZ-интерфейсом русские переводы. Изменённые пары — в журнале Pre-Deploy
  (`0009: ui_locales пары …: было -> ["ru","uz"]`); откат 0009 их не возвращает. 0010 — **самая долгая**: публикует `uz-core` (66 уроков,
  66 сценариев с тестовым прогоном графа, 45 наборов, 716 слов, словарь `ru-uz`) и пару `ru-uz`. Сид должен быть
  **полным**: каталог `seed/uz/` есть, а потока или файла нет — миграция падает с перечнем недостающего.
- diagnostics `0004 -> 0005` — публикует `dx-uz-adult@1` из `services/diagnostics/migrations/seed/uz/dx-uz-adult.v1.json`
  (банк U4, закоммичен 405ee00). Без файла 0005 ничего не публикует и всё равно отмечается выполненной — тогда тест
  придётся публиковать в админке; поэтому файл в образе — условие мержа.
- ai-gateway `0010 -> 0011` — агенты `teaching_coach_uz`, `conversation_partner_uz`, `independent_evaluator_uz`:
  черновики v1 и золотые кейсы (≥ 10 на агента). До публикации владельцем — `refused: agent_not_active`, урок идёт
  вариантами (К8).
- experience-config `0013 -> 0014` — публикует «Что нового» релиза: `s11-uz` (14+, переход «Мои языки»; пункта про
  озвучку нет) и заметку о проверке урока по запросу ученика (поток R) — `s11-check` (14+) и `s11-check-kids` (6–13),
  переход «Уроки», иллюстрация `s11-check`. Метка любой из трёх занята действующей заметкой — не публикуется ни одна
  (миграция падает). В той же выкладке исправлен курсор ленты «Новости» (время с микросекундами): заметки, опубликованные
  в одну миллисекунду, больше не пропадают при листании.
- У lessons, assessment, learning-plan, memory, gamification, notifications, tts миграций нет.

**Переменные** (`infra/railway/setup.py` — значения для новой среды; в prod — `set-variables skipDeploys:true` до мержа):
- tts: `TTS_UZ_ENABLED=false` (по умолчанию; аварийный рычаг сервиса — «есть ли озвучка» для уроков решает «Языки»),
  `TTS_UZ_STORE_DIR=/data/tts` (то же — `TTS_STORE_DIR`), `TTS_UZ_STORE_MAX_MB` (2048, по замеру потока V),
  `TTS_UZ_ENGINE` (`remote`), `TTS_UZ_ENGINE_URL`, `TTS_UZ_MODEL`, `TTS_VOICE_UZ_UZ` / `TTS_VOICE_UZ_UZ_M`,
  `TTS_UZ_LIVE` (`true`), `TTS_UZ_LIVE_TIMEOUT_SECONDS` (4), `TTS_UZ_CONCURRENCY` / `TTS_UZ_THREADS` — пусто или по
  умолчанию до выбора модели (`uz: failed` при `TTS_UZ_ENABLED=true` без движка — не фатально, en и zh работают).
  `TTS_UZ_ENGINE=fake` в stage/prod запрещён (ошибка запуска). `TTS_UZ_STORE_MAX_MB=2048` задаётся явно (setup.py).
  **`RAILWAY_RUN_UID` у tts не задавать**: том монтируется владельцем root, а владельца каталога хранилища меняет
  точка входа образа (`services/tts/entrypoint.sh`: от root — только `chown` каталога под `/data/`, затем сервис от
  `app` через `setpriv --no-new-privs`); весь tts под root (как n8n с `RAILWAY_RUN_UID=0`) разбирал бы недоверенное
  аудио (Whisper, ffmpeg) с правами root — поэтому выбран вариант с точкой входа (ревью бэкенда 🟡2).
- lessons (ревью бэкенда спринта 11): `OPEN_ANSWER_LANGS` (по умолчанию `["en","zh"]`) — языки, у которых урок
  выдаёт открытое задание для оценщика; `uz` дописывается после публикации агентов `*_uz` (п. 6 «Порядка»), до этого
  урок узбекского — без открытого задания (К8: ответ некому оценить; отказ агента в занятии снимает задание и так).
  `LESSON_CHECK_ENABLED` (по умолчанию `true`) — рычаг потока R (см. «Откат»).
- memory: `REVIEW_VOICE_UZ` (`uz-UZ`, по умолчанию); `PAIR_COURSES` — по умолчанию (`ru-uz: uz-core` уже в нём). Если
  `PAIR_COURSES` задана в Railway явно — дописать `"ru-uz": "uz-core"`, иначе «Наборы слов» узбекского пусты до
  ответа catalog.
- gamification: **`DUEL_PAIRS`** (новая, по умолчанию `["ru-en"]`) — список пар, где дуэли открыты: `ru-zh`, `ru-uz` и
  будущие пары закрыты, пока их не добавят явно (К11). `NO_DUEL_PAIRS` (спринт 10) по умолчанию теперь пуст и остаётся
  аварийным рычагом поверх списка: пара доступна, если она в `DUEL_PAIRS` и не в `NO_DUEL_PAIRS`. Заданная в Railway
  `NO_DUEL_PAIRS` (например `["ru-zh"]`) работает как прежде — дописывать `ru-uz` не нужно.
- Кеши справочника пар (рычаг голоса доходит без деплоя): lessons `PAIRS_CACHE_TTL_SECONDS` (60), telegram-bff
  `PAIRS_CACHE_SECONDS` (60), memory — `WORD_SETS_MAX_AGE_SECONDS` (300) — по умолчанию.
- ai-gateway `AI_ALLOW_FAKE_TEST_PUBLISH` в prod не задавать.

**До мержа:**
1. Зелёный CI и e2e 1–11 на стенде (`infra/e2e/run_local.sh test`, `uz`).
2. Закрепить на текущем коммите main **telegram-bff, telegram-miniapp, experience-config** (`connect-service-source …
   commitSha=<текущий main>`, как в §15, §16).
3. tts: создать том Railway, точка монтирования **`/data/tts`** (без тома звук пропадает при каждой выкладке, а прогрев
   идёт часами), размер — **не меньше 3 ГБ**: лимит хранилища `TTS_UZ_STORE_MAX_MB=2048` + ≈ 20 % на служебное место
   файловой системы и временные файлы записи (иначе том кончится раньше лимита — ENOSPC вместо 507 `STORE_FULL`).
   Оценка содержимого: ≈ 3 700 текстов uz-core (`warm_uz.py --dry-run`) × 2 голоса × 2 скорости ≈ 14 700 MP3; средний
   текст ≈ 22 знака ≈ 2 с речи (с 150 мс тишины), MP3 64 кбит/с ≈ 8 КБ/с → ≈ 16 КБ (normal) / ≈ 21 КБ (slow) + блок
   файловой системы ≈ 19 КБ на файл → **≈ 0,3 ГБ на одну модель**; 2048 МБ — запас на смену модели или голоса (звук
   прежней модели остаётся в своём каталоге) и правки контента. Том меньше 3 ГБ — `TTS_UZ_STORE_MAX_MB` ≈ 80 % тома.
   Права: том монтируется от root, процесс tts — `app` (UID 10001); владельца каталога меняет точка входа образа при
   каждом старте, `RAILWAY_RUN_UID` **не задавать**. `TTS_UZ_STORE_DIR=/data/tts` (только под `/data/` — иначе точка
   входа владельца не меняет), `TTS_UZ_STORE_MAX_MB=2048`, `TTS_UZ_ENABLED=false` — `skipDeploys:true`. Лимит памяти
   tts — только если модель едет в этом релизе (по замеру потока V).
4. gamification и memory: `list-variables` — заданы ли явно `NO_DUEL_PAIRS`, `DUEL_PAIRS`, `PAIR_COURSES` (см. выше);
   `DUEL_PAIRS` не задавать (значение по умолчанию — `["ru-en"]`).
5. Заметка `s11-uz` — без пункта об озвучке (голос — отдельным шагом 4); опубликованная заметка неизменна.
6. Проверка урока (поток R: итоги проверки по заданиям, разбор ошибки, «Исправить ошибки») — в этом же мерже; если
   R не успевает — убрать `s11-check` и `s11-check-kids` из 0014 до мержа (иначе заметка обещает то, чего нет).

**Порядок:**
1. **Мерж → домены.** Дождаться миграций в логах Pre-Deploy и зелёного `/health/ready` catalog, assessment, lessons,
   learning-plan, memory, diagnostics, gamification, notifications, ai-gateway, tts. catalog — первым из читающих пары
   (lessons, memory, learning-plan, diagnostics, BFF берут из справочника `target`, `ui_locales`, `voice`);
   **assessment и ai-gateway — не позже lessons** (старые отвечают 422 на `target_language: "uz"`). Сразу после catalog
   0010 — в админке «Языки» `ru-uz` → `planned`: старые telegram-bff и Mini App показали бы «Узбекский · доступен» всем,
   включая детей (как §16 п. 2). Проверить:
   - английский и китайский пути старого Mini App — урок, «Повторение дня», наборы, дуэль (английская), озвучка en и zh;
   - «Языки» → `en`: TTS `server` (0009; если строку правили — значение прежнее: выставить `server`, иначе новый BFF
     отдаст английскому `voice: device`), `uz`: TTS не задан; пара `ru-uz` — 66 уроков, тест `dx-uz-adult@1`;
   - tts `GET /health/voices` (без авторизации, из приватной сети) → `"uz": "disabled"`, `"uz_store": {"state": "ok"}`
     (`off` — нет `TTS_UZ_STORE_DIR`, `error` — том не смонтирован или недоступен на запись). При `error`: том
     смонтирован именно в `/data/tts` (Settings → Volumes), `TTS_UZ_STORE_DIR` — путь под `/data/`, в логах старта
     нет `tts entrypoint: …` (каталог не подготовлен), образ tts — с точкой входа (`ENTRYPOINT /app/entrypoint.sh`),
     `RAILWAY_RUN_UID` не задан и том не переполнен → Redeploy tts. Английский и китайский от этого не зависят;
   - ai-gateway — агенты `*_uz` в реестре, версии — черновики; diagnostics — `dx-uz-adult` опубликован.
2. **telegram-bff** (снять закрепление) → «Языки» `ru-uz` снова `published` → `/v1/languages`: взрослому `ru-uz`
   доступна с `voice: null` и без дуэлей, медиа и чтения; ребёнку её нет; `PUT /v1/languages/active ru-uz` ребёнком —
   409 `PAIR_NOT_AVAILABLE`. Логи без `domain response does not match the contract`.
3. **telegram-miniapp** (снять закрепление) → AT-131…AT-135, AT-137 на prod-аккаунте сотрудника: онбординг «Узбекский →
   С нуля», три языка в «Мои языки» и шапке «Уроков», короткий урок до итогов (без шагов «на слух»), ввод с кнопками
   `oʻ gʻ ʼ` и с апострофом клавиатуры, «Наборы слов» → «Учить 5» → «Повторение»; то же с узбекским интерфейсом —
   контент по-русски, пустых строк нет. Поток R (ревью бэкенда 🟢4): урок en до итогов с одной ошибкой → блок
   «Проверка урока» (✓/✗, ваш ответ → верный, «Правило урока») → «Исправить ошибки» → «Исправлено N из M»; то же у
   детского профиля (детская версия) — R для всех языков. Задания с выбором (ревью фронтенда M11-1): в «Проверке без
   подсказок» узбекского и китайского верный вариант не всегда первый, у двух сессий одного урока порядок разный,
   после перезагрузки экрана — тот же.
4. **Озвучка — отдельным шагом**, когда владелец выбрал модель (поток V) и она в образе tts или выложен `tts-uz`; до
   этого — К7, это норма. **Модель выбрана 07.12.2026 — выкладка по §18** (релиз 11.1: сервис `tts-uz` и автопрогрев
   в tts вместо прогрева скриптом). tts: `TTS_UZ_ENGINE_URL` / адаптер, `TTS_UZ_MODEL`, голоса → `TTS_UZ_ENABLED=true` →
   `/health/voices`: `uz: ok`, `uz_store.state: ok` → `services/tts/scripts/warm_uz.py --dry-run` (число текстов) →
   прогрев вне пиковых часов, `--concurrency 1` (ключ telegram-bff через `railway run --service telegram-bff`, адрес tts —
   приватный; не логировать, не в CI) → повтор — только `hit` → админка «Языки» → `uz`: TTS `server`, голоса `uz-UZ`,
   `uz-UZ-m` → через ≤ 1 мин новый урок узбекского с шагами «на слух», кнопка озвучки в Mini App (AT-136). Прогрев
   берёт тексты сида из репозитория (TECH_DEBT): текст, правленный в админке после выкладки, звучит живым синтезом
   (≤ 4 с) или не звучит при `TTS_UZ_LIVE=false`.
5. **experience-config — последним** (снять закрепление): 0014 публикует `s11-uz` (ведёт в «Мои языки» — экран уже с
   узбекским) и `s11-check` / `s11-check-kids` (ведут в «Уроки» — итоги проверки урока потока R уже в Mini App).
6. **Агенты `*_uz`** — шаг владельца: прогон золотых кейсов на anthropic → публикация в админке → lessons
   `OPEN_ANSWER_LANGS=["en","zh","uz"]` (Redeploy lessons; открытое задание урока для `independent_evaluator_uz`) →
   AT-139 (свободный ответ латиницей, открытое задание в уроке узбекского). До этого узбекский идёт вариантами и без
   открытого задания (К8), это норма. Вычитка промптов и кейсов носителем — до публикации.

**Откат — в обратном порядке, без миграций вниз:**
1. experience-config — заметки `s11-uz`, `s11-check`, `s11-check-kids` «В архив» (по отдельности: откат проверки
   урока — только её заметки).
2. Узбекский выключается без отката кода: «Языки» → `ru-uz` `planned` (новые переключения — 409, «Мои языки» —
   «скоро»; ученики с активной `ru-uz` получают 409 `PAIR_NOT_AVAILABLE` в «Мой план» и переключаются на английский —
   сообщение поддержки подготовить заранее, SQL по `plans` не делать) и SCAN+DEL `<prefix>pair:*` в Redis. Озвучка:
   «Языки» → `uz.tts` = не задан (шаги «на слух» и кнопка уходят у новых сессий) и/или `TTS_UZ_ENABLED=false`
   (uz — 503 `VOICE_UNAVAILABLE`, клиенты — голос устройства; en и zh не затронуты).
   Поток R без отката кода (ревью бэкенда 🟢4): lessons `LESSON_CHECK_ENABLED=false` (Redeploy lessons) — в итогах
   `check: null` (и у уже сохранённых проверок), очередь повторения — только после оценки (как до спринта 11),
   «Исправить ошибки» — 404 `SESSION_NOT_FOUND` (кнопки у ученика нет); заметки `s11-check*` — «В архив» (п. 1).
3. telegram-miniapp, затем telegram-bff — предыдущий деплой только вместе с п. 2: старый BFF не знает `lang: "uz"` —
   503 на занятиях `ru-uz`.
4. Домены — предыдущий деплой только при критической ошибке: старый lessons поведёт занятие `uz` английским путём
   (голос `en-GB`, английские названия букв), старый memory сравнит ввод без канона апострофов, старый assessment
   ответит 422 на `target_language: "uz"`, старый gamification снова закроет дуэли только по `NO_DUEL_PAIRS`
   (`ru-uz` закрыта BFF по `features`). Новые строки и версии старый код не читает. Откат lessons при незавершённых
   сессиях: задания с выбором, показанные новым кодом перемешанными (M11-1, порядок — в `steps.ref`), старый lessons
   проверит по индексу показа — такие ответы могут засчитаться неверно (только незаконченные в момент отката занятия;
   откатывать вне пиковых часов). Откат tts на образ без точки входа: том, уже подготовленный новой точкой входа,
   остаётся доступен на запись (владелец каталога — `app`, как процесс старого образа).

**Миграции вниз — не делать:** catalog 0010 вниз удаляет сид `uz-core` и возвращает `ru-uz` в `planned` (у учеников
остаются планы, сессии и карточки `ru-uz`); 0009 вниз возвращает `ui_locales ["ru","uz"]` — весь контент `ru-uz` с
пустым UZ перестанет проходить проверку, а `en.tts` — `device`; diagnostics 0005 вниз удаляет тест, на который
ссылаются сессии; ai-gateway 0011 вниз удаляет версии, прогоны, кейсы и строки `usage` агентов `*_uz`;
experience-config 0014 вниз только снимает три заметки (допустимо, но «В архив» проще). Файлы тома tts откат не трогает.

## 18. Релиз 11.1 «Голос узбекского»

Решение владельца 07.12.2026 по пробному стенду: озвучка узбекского — **SpeechT5-uz (`Beehzod/Uzbek_tts_model`) +
вокодер HiFi-GAN (`microsoft/speecht5_hifigan`)**, голос `uz-UZ` — x-vector CMU ARCTIC `slt`, как на стенде; второй
голос диалогов `uz-UZ-m` — `bdl` (`docs/sprint11/VOICE-DECISION.md`). Это пункт 4 «Озвучка — отдельным шагом» §17.

Новое: **сервис синтеза `tts-uz`** (`services/tts-uz`, порт **8119**, приватный, torch CPU, веса в образе по
закреплённым коммитам с SHA-256; README сервиса) — tts вызывает его как удалённый движок (`TTS_UZ_ENGINE=remote`).
**Автопрогрев в tts** (`TTS_UZ_AUTOWARM`): прогрев скриптом идёт по приватной сети Railway, а из песочницы и с машины
владельца она недоступна, — теперь tts после старта сам озвучивает тексты узбекского сида в постоянное хранилище
(`/data/tts`), с приоритетом ниже живых запросов учеников. Очередь узбекского в tts — с приоритетом: ждущий живой
запрос получает место раньше прогрева. Новый вызов **tts → tts-uz**: у tts-uz — открытый ключ издателя tts.
Миграции: только experience-config `0014 -> 0015` (заметка «Что нового» `s11-voice`, 14+, переход «Уроки»).
**Китайский голос (07.12.2026, тот же релиз):** владелец выбрал новый женский голос китайского по прослушиванию всех
100 дикторов Kokoro v1.1-zh — `zf_040` вместо `zf_001` (мужской — прежний `zm_010`). У tts — переменная
`TTS_VOICE_ZH_CN=zf_040` (`infra/railway/setup.py`, `TTS_ZH_VOICES`), пересборка не нужна; голос входит в ключ кеша, поэтому
прежняя озвучка не отдаётся — каждая фраза при первом запросе синтезируется заново (≈ 1 с). Заметка `s11-voice` —
с четвёртым пунктом «Новый голос китайского» и заголовком об обоих языках.

**Сервис tts-uz** (Railway → New Service → GitHub, этот репозиторий):
- Root Directory пусто, `RAILWAY_DOCKERFILE_PATH=services/tts-uz/Dockerfile`; без публичного домена, тома, Pre-Deploy,
  БД, Redis и шины; регион — как у tts; **лимит 4 vCPU** (решение владельца 31.12.2026: без лимита прогрев держал
  ≈ 20 vCPU, не ускоряясь; потоки torch — по квоте, `torch_threads: 4` в `tts-uz model ready`); **память 3 ГБ** (пик
  RSS модели ≈ 1,5–1,6 ГБ); healthcheck
  `/health/ready` (200 — после загрузки модели и тестового синтеза обоими голосами: ≈ 20–60 с после старта);
  `RAILWAY_RUN_UID` не задавать (процесс — `app`).
- Переменные (`setup.py`, сервис `tts-uz`; сопутствующие у tts — `COMPANION_VARS`):
  - `ENV=prod`, `PORT=8119`;
  - `TTS_UZ_ENGINE=speecht5`, `TTS_UZ_VOICE_XVECTOR=slt`, `TTS_UZ_VOICE_M_XVECTOR=bdl`,
    `TTS_UZ_MODEL=speecht5-uz-664ef00.hifigan-bb6f429.xv-slt-bdl` (должен совпасть с вычисленным из весов образа и
    голосов — иначе tts-uz не стартует и пишет оба значения; это же значение tts берёт ссылкой);
  - `INTERNAL_JWT_PUBLIC_KEYS` — с открытым ключом **tts**: значение `.dev/railway-prod-s10/catalog-extra.json`
    (`{"tts": "<pub>"}` — тот же ключ, что у catalog в `INTERNAL_JWT_PUBLIC_KEYS_EXTRA`, §16). Если владелец восстановил
    действующий `public-keys.json` (§16) — `extend.py --only tts-uz` (полный набор, ключ и сопутствующие переменные tts в
    `updates.json`);
  - `INTERNAL_JWT_PRIVATE_KEY` — новый ключ (tts-uz им ничего не подписывает, его открытый ключ никому не нужен, но
    `ServiceSettings` в prod его требует): `uv run python -c "import base64,os;print(base64.urlsafe_b64encode(
    os.urandom(32)).decode().rstrip('='))"` — не логировать и не сохранять вне `.dev/`;
  - `INTERNAL_JWT_SECRET` — общий секрет Python-сервисов (как у learning-plan, ≥ 32 символов);
  - по умолчанию: `TTS_UZ_THREADS` (ядра контейнера по квоте cgroup), `TTS_UZ_CONCURRENCY=1`,
    `TTS_UZ_MAX_TEXT_CHARS=200`, `TTS_UZ_SEGMENT_CHARS=150`, `TTS_UZ_PAUSE_MS=250`.
- Сборка ≈ 10–15 мин: torch 2.6.0+cpu из индекса PyTorch, веса Hugging Face ≈ 0,65 ГБ (сверка SHA-256 — несовпадение
  валит сборку), проверка образа. В логе сборки — `SELFCHECK tts-uz: ok {…}` и **`TTS_UZ_MODEL=speecht5-uz-664ef00.
  hifigan-bb6f429.xv-slt-bdl`**; после старта — `tts-uz model ready` (`load_seconds`, `warmup_seconds`, голоса
  `cmu_us_slt_arctic-wav-arctic_a0508` / `cmu_us_bdl_arctic-wav-arctic_a0508`, `apostrophe: ascii`).

**tts** (переменные; `TTS_UZ_STORE_DIR=/data/tts`, `TTS_UZ_STORE_MAX_MB=2048`, том — как в §17):
`TTS_UZ_ENGINE=remote`, **`TTS_UZ_ENGINE_URL=http://${{tts-uz.RAILWAY_PRIVATE_DOMAIN}}:8119`**,
**`TTS_UZ_MODEL=${{tts-uz.TTS_UZ_MODEL}}`** (ссылка — одно значение на оба сервиса; применяется при деплое tts),
`TTS_VOICE_UZ_UZ=uz-UZ`, `TTS_VOICE_UZ_UZ_M=uz-UZ-m`, **`TTS_UZ_AUTOWARM=true`**, `TTS_UZ_ENABLED` — по шагам ниже;
`TTS_UZ_LIVE=true`, `TTS_UZ_WARM_CONCURRENCY=1`, `TTS_UZ_WARM_SPEEDS=normal` (медленную скорость просят только дети, а
курс узбекского — 14+), `TTS_UZ_WARM_LOG_EVERY=100` — по умолчанию. Лимит памяти tts не меняется (модель — в tts-uz).

**До мержа:**
1. Зелёный CI, в том числе `docker · services/tts-uz` (образ собирается, selfcheck проходит).
2. Закрепить **experience-config** на текущем коммите main (`connect-service-source … commitSha=<текущий main>`, как
   §15–§17): заметка `s11-voice` обещает звук — она выходит последней, когда голос включён.
3. tts: `set-variables skipDeploys:true` — `TTS_UZ_ENABLED=false` (как сейчас), `TTS_UZ_ENGINE_URL`, `TTS_UZ_MODEL`,
   `TTS_VOICE_UZ_UZ`, `TTS_VOICE_UZ_UZ_M`, `TTS_UZ_AUTOWARM=true`. С `TTS_UZ_ENABLED=false` автопрогрев не стартует.

**Порядок:**
1. **Мерж → tts** (новый образ: очередь с приоритетом, автопрогрев, `/app/data/uz_texts.json`). Узбекский выключен —
   английский, китайский и распознавание как прежде; в логе нет `uz autowarm`.
2. **tts-uz** — создать и выложить (выше). Дождаться зелёного healthcheck и `tts-uz model ready`; метрики Railway —
   память ≈ 1,5–1,6 ГБ. Сбой: `tts-uz model failed to load` (`error_type`: нет весов, `MemoryError` — мало памяти) —
   healthcheck не пропустит выкладку.
3. **tts: `TTS_UZ_ENABLED=true`** → Redeploy tts. В логе: `uz voice engine loaded` (engine `remote`, голос
   `speecht5-uz-664ef00.hifigan-bb6f429.xv-slt-bdl:uz-UZ`), через ≈ 5 с — `uz autowarm started` (`total: 3671`,
   `store.state: ok`). Если tts-uz ещё не готов — `uz autowarm waits for the voice engine` (ждёт, не пропускает).
   `tts-uz probe failed` с `EngineError` — модель tts-uz ≠ `TTS_UZ_MODEL` tts (ссылка не применилась: Redeploy tts).
4. **Ждать итог прогрева** в логах tts: `uz autowarm progress` раз в 100 записей, затем **`uz autowarm done`**:
   `hit + miss + skipped = 3671`, `errors: {}`, `skipped: 0`, `stopped: null`, `store.files` ≈ 3 671. Оценка по RTF
   стенда: 3 671 текст одним голосом и скоростью (`uz-UZ` 3 501, реплики персонажей `uz-UZ-m` 170), средний текст
   22 знака ≈ 1,8 с речи, RTF ≈ 1–1,4 на 2 vCPU + обвязка ≈ 0,2 с → **≈ 2–3 часа** (с `normal,slow` — вдвое дольше);
   объём ≈ 3 671 × ≈ 16 КБ ≈ 60 МБ + блоки ФС — далеко до 2048 МБ. Перезапуск tts посреди прогрева не страшен:
   следующий старт быстро пропускает готовое (`hit`) и продолжает. Ученики прогрев не видят: голос в «Языках» ещё не
   включён, а живые запросы идут впереди прогрева. `errors` не пусто — повторить: Redeploy tts (повторный проход —
   только недостающее); `stopped: store_full` — лимит/том (§17 «До мержа» п. 3).
5. **Владелец**: админка «Языки» → `uz` → «Озвучка: сервер», голоса `uz-UZ`, `uz-UZ-m` (через ≤ 1 мин — у новых
   сессий). Сразу на prod-аккаунте сотрудника послушать **мужской голос** `bdl` в диалоге сценария (на стенде он не
   звучал); не подходит — смена голоса (ниже) до experience-config.
6. **Проверка урока «на слух»** (AT-136) на prod-аккаунте сотрудника: новый урок узбекского — шаги «на слух» есть,
   кнопка звука играет серверный голос (в логе tts `speech` с `source: store` или `redis`, не `live`), реплики
   персонажа-мужчины — голосом `uz-UZ-m`; «Повторение дня» и «Наборы слов» → «Учить 5» — задания на слух; английский и
   китайский звучат как прежде.
7. **experience-config — последним** (снять закрепление): 0015 публикует `s11-voice` (14+, «Уроки»: слова, фразы и
   диалоги озвучены, задания на слух). Метка занята действующей заметкой — миграция падает (архивировать и повторить).

**Смена голоса** (без кода и сборки): tts-uz — `TTS_UZ_VOICE_M_XVECTOR` (`rms`, `jmk`, `awb`, `ksp` или
`<диктор>-<фраза>`) и новый `TTS_UZ_MODEL` (`…xv-slt-rms`; неверный — tts-uz не стартует и пишет верный) → Redeploy
tts-uz → Redeploy tts (ссылка) → автопрогрев озвучивает всё заново под новым ключом (часы; пока не готово — живой
синтез ≤ 4 с или голос устройства). Лучше вне пиковых часов или с «Озвучка» не задана на время прогрева. Файлы прежней
модели на томе — удалить вручную, когда не нужны.

**Откат — в обратном порядке, без миграций вниз:**
1. experience-config — `s11-voice` «В архив».
2. «Языки» → `uz` → «Озвучка» не задана: шаги «на слух» и серверная кнопка уходят у новых сессий (К7).
3. tts: `TTS_UZ_ENABLED=false` (uz — 503 `VOICE_UNAVAILABLE`, клиенты — голос устройства; en и zh не затронуты),
   `TTS_UZ_AUTOWARM=false` — остановить прогрев. tts-uz можно остановить (tts: `uz: failed`). Хранилище на томе
   сохраняется — повторное включение звучит сразу.
4. tts — предыдущий деплой при ошибке нового образа: лишние переменные (`TTS_UZ_AUTOWARM`, `TTS_UZ_WARM_*`) старый
   образ игнорирует; очередь станет без приоритета.

**Миграции вниз — не делать:** experience-config 0015 вниз только снимает `s11-voice` (допустимо, но «В архив» проще).

## 19. «Итоги 2026 года» (31.12.2026)

Личные итоги года ученика: экран **«Итоги года»** в Mini App (страницы-история: дни и лучшая серия, занятия и языки
года, слова года, XP / уровень / значки / герой, дуэли — только 14+), заставка «Что нового» при входе и рассылка в
Telegram. Новое: внутренние эндпоинты `GET /internal/v1/year/{year}` (lessons, memory) и `GET /internal/v1/game/year/{year}`
(gamification) — только чтение, без миграций; BFF `GET /v1/year-review/{year}` (год 2026…текущий по Ташкенту, раздел
`null` — источник недоступен, все три недоступны — 503); маршрут `year_review` в каталоге переходов (release-notes.json,
кнопка рассылки, deep link `?startapp=year_review`). Миграции: experience-config `0015 -> 0016` (заметки `y2026`
— 14+, `y2026-kids` — 6–13, переход «Итоги года», иллюстрации `y2026` / `y2026-kids`) и notifications `0004 -> 0005`
(рассылка «Итоги 2026 года», запланированная от `system:release`, — ниже).

**До мержа:** зелёный CI; закрепить **experience-config** и **notifications** на текущем коммите main
(`connect-service-source … commitSha`, как §15–§18) — заметки и кнопка рассылки ведут на экран, которого до выкладки
Mini App нет.

**Порядок:** мерж → **lessons, memory, gamification** (новые эндпоинты; старые клиенты их не зовут) → **telegram-bff** →
**telegram-miniapp** (экран, строка «Профиля» «Итоги 2026 года») → admin-bff, admin-web (маршрут `year_review` в
каталогах) → **experience-config** (снять закрепление): 0016 публикует обе заметки; метка занята действующей заметкой —
миграция падает (архивировать и повторить) → **notifications — последним** (снять закрепление): 0005 заводит рассылку.

**Проверка:** prod-аккаунт сотрудника — «Профиль» → «Итоги 2026 года»: страницы листаются кнопками, стрелками и свайпом,
числа совпадают с «Прогрессом»/«Словарём»; детский профиль — на «ты», без дуэлей; при следующем входе — заставка
`y2026` (`y2026-kids` у ребёнка), «Подробнее» открывает итоги.

**Рассылка** — по поручению владельца (31.12.2026 12:58: доступа к админке нет, запускать при выкладке) заводится
миграцией notifications `0005` сразу запланированной: название «Итоги 2026 года», сегмент — «Подростки» и «Взрослые»
(детям рассылок нет), кнопка — «Итоги года» (`year_review`), тексты RU/UZ — `docs/year-2026/CAMPAIGN.md`; та же
проверка содержимого, что в админке, аудит `campaign.created` / `campaign.scheduled` от `system:release`. Старт —
31.12.2026 15:00 по Ташкенту (выкладка позже — через 15 минут после неё) ближайшим `:dispatch` (n8n, 5 мин). Получают
только ученики с согласием на новости продукта (подростки — с согласием родителя), с учётом тихих часов и лимита
частоты. В админке «Рассылки» она видна как обычная: «Снять с плана» до старта, «Остановить» после.

**Откат:** experience-config — `y2026` и `y2026-kids` «В архив»; рассылку — «Снять с плана» / «Остановить» в админке
(отправленные не отзываются; миграция вниз снимает её, только пока не запущена);
Mini App / BFF — предыдущий деплой (эндпоинты доменов безвредны, остаются).
