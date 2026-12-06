#!/usr/bin/env bash
# TilHero — сквозной локальный стенд спринтов 1–11: все сервисы на реальных PG/Redis/NATS + мок Telegram Bot API
# (спринт 8: + Stars), мок «Log In with Telegram» (OIDC), мок исходящих API провайдеров (Click Merchant API), Caddy
# payments-edge и web-pay.
# Перенесён из aievent (infra/e2e/run_local.sh) — только то, что нужно TilHero, без туристического контура.
#
#   infra/e2e/run_local.sh up        — ключи внутреннего JWT (Ed25519 на издателя, как в prod), bootstrap ролей БД
#                                      (infra/db/bootstrap.sql), миграции под <svc>_owner, запуск сервисов под ролью <svc>
#                                      (только DML) + telegram-bff и admin-bff (Node, tsx) + мок Telegram
#   infra/e2e/run_local.sh test [аргументы scenario.py] — сброс учёток admin-identity + up + infra/e2e/scenario.py
#                                      (спринт 1, Mini App) + infra/e2e/scenario_admin.py (спринт 2, админка через
#                                      admin-bff) + scenario_content.py (3) + scenario_lessons.py (4) + scenario_memory.py
#                                      (5) + scenario_game.py (6) + scenario_social.py (7) + scenario_words.py (9) +
#                                      scenario_zh.py (10) + scenario_uz.py (11) + scenario_money.py (8, последним,
#                                      BILLING_ENFORCED=true); у
#                                      каждого — PASS/FAIL по шагам и «Итого: N/M PASS»
#   infra/e2e/run_local.sh admin     — сброс учёток admin-identity + up + только infra/e2e/scenario_admin.py
#   infra/e2e/run_local.sh content   — сброс учёток admin-identity + up + только infra/e2e/scenario_content.py
#                                      (спринт 3: контент, диагностика, план, практика — Mini App и админка)
#   infra/e2e/run_local.sh lessons   — сброс учёток admin-identity + up + только infra/e2e/scenario_lessons.py
#                                      (спринт 4: урок, практика, оценка, апелляции, агенты ИИ, затраты; ИИ — fake)
#   infra/e2e/run_local.sh memory    — сброс учёток admin-identity + up + только infra/e2e/scenario_memory.py (спринт 5: словарь, «Повторение дня» и FSRS,
#                                      проверки удержания, чтение и перевод по тапу, произношение, вечернее напоминание,
#                                      «Память» и словарь курса в админке, сага; ИИ и речь — fake)
#   infra/e2e/run_local.sh game      — сброс учёток admin-identity + up + только infra/e2e/scenario_game.py (спринт 6)
#   infra/e2e/run_local.sh social    — сброс учёток admin-identity + up + только infra/e2e/scenario_social.py (спринт 7:
#                                      друзья → лига → дуэль → парный урок → реферал → жалоба и санкция → удаление)
#   infra/e2e/run_local.sh words     — сброс учёток admin-identity + up + только infra/e2e/scenario_words.py (спринт 9:
#                                      «С нуля» → m0-start, короткий урок A0 и подстройка, пауза частей, «Как вам урок?»,
#                                      «Слишком сложно», «Все уроки» и рабочий уровень, «Проверить уровень», наборы слов →
#                                      «Учить 5» → словарь и «Повторение дня», снятие набора в админке, дети, «Что нового» s9)
#   infra/e2e/run_local.sh zh        — сброс учёток admin-identity + up + только infra/e2e/scenario_zh.py (спринт 10:
#                                      «Мои языки» и смена пары, план «Пиньинь и тоны», короткий урок китайского, словарь
#                                      и наборы HSK по паре, проверка уровня и диагностика ru-zh, ИИ без агентов *_zh,
#                                      дуэли, «Что нового» s10, админка: проверка пиньиня и пара ru-zh)
#   infra/e2e/run_local.sh uz        — сброс учёток admin-identity + up + только infra/e2e/scenario_uz.py (спринт 11:
#                                      «Мои языки» с тремя парами, онбординг → узбекский «С нуля» → «Alifbo va tovushlar»,
#                                      короткий урок с вводом и разными апострофами, К5 при UZ-интерфейсе, кириллица →
#                                      422, наборы и «Повторение», проверка уровня и диагностика ru-uz, ИИ без агентов
#                                      *_uz, голос uz рычагом «Языки», дуэли, дети, «Что нового» s11, админка UZ_*)
#   infra/e2e/run_local.sh money     — сброс учёток admin-identity + up (BILLING_ENFORCED=true) + только
#                                      infra/e2e/scenario_money.py (спринт 8: Stars, сайт оплаты, минуты, контроль ИИ,
#                                      «четыре глаза», сверка, сага, анти-стиринг; в конце — прогон с выключенными флагами)
#   infra/e2e/run_local.sh reconfig  — без миграций перезапустить только сервисы, у которых изменилось окружение (флаги
#                                      E2E_*_ENABLED, E2E_BILLING_ENFORCED): так сценарий спринта 8 выключает и включает флаги
#   infra/e2e/run_local.sh ui [TGID] — дополнительно Mini App (vite :5173) с VITE_DEV_INIT_DATA для Telegram ID TGID
#   infra/e2e/run_local.sh status    — состояние процессов и /health/ready
#   infra/e2e/run_local.sh restart [name] — перезапустить один сервис (после правки кода) или всё
#   infra/e2e/run_local.sh stop [name] — остановить всё, что запустил этот скрипт (stack.sh не трогает), или один сервис
#
# Порты (docs/ARCHITECTURE.md): identity-consent 8101, learning-plan 8102, support 8103, notifications 8104, audit 8105,
# experience-config 8106, telegram-bot-gateway 8107 (публичный: webhook + health) + 8108 (внутренний API),
# social 8109, telegram-bff 8001, мок Telegram 8190, Mini App 5173; админ-контур (спринт 2): admin-identity 8120,
# user-admin 8121, admin-bff 8002 (Node, tsx; Origin admin-web — E2E_ADMIN_ORIGIN, сам admin-web не поднимается);
# контент (спринт 3): catalog 8110 (сид курса, сценариев и медиа — миграцией), diagnostics 8111 (сид тестов — миграцией).
# catalog:tick (истечение прав медиа) на стенде вызывает сценарий с E2E_SCHEDULER_TOKEN, как n8n.
# урок и оценка (спринт 4): ai-gateway 8114 (провайдер fake; E2E_AI_PROVIDER), assessment 8113, lessons 8112.
# память (спринт 5): memory 8116; memory:tick (истечение сессий, вечернее напоминание, проверки удержания) на стенде
# вызывает сценарий с E2E_SCHEDULER_TOKEN, как n8n `memory-tick`. Окно напоминания — как prod (19:00–22:00 по поясу
# плана, REMINDER_HOUR / REMINDER_UNTIL_HOUR): сценарий выбирает пояс плана, где сейчас 19:xx–20:xx.
# игра (спринт 6): gamification 8117; социальное (спринт 7): MEMBER_ID_KEY — общий ключ member_id у social, gamification
# и lessons; gamification → social, lessons; lessons → social, identity-consent; admin-bff → social.
# уровень и слова (спринт 9): learning-plan → lessons (LESSONS_URL — срок «Проверить уровень» в «Все уроки»,
# GET /internal/v1/level-checks/status) и → catalog (справочник пар); memory → catalog (наборы слов, кеш по событию
# публикации); telegram-bff → learning-plan (рабочий уровень, «Слишком сложно» → level/lower); admin-bff → lessons
# («Сложность», «Проверки уровня»). Новых сервисов и портов нет.
# китайский (спринт 10): новых сервисов и портов нет; миграции — catalog 0007–0008 (язык zh, пара ru-zh, сид zh-core из
# services/catalog/migrations/seed/zh/**), diagnostics 0004 (dx-zh-adult), ai-gateway 0010 (агенты *_zh — черновики),
# memory 0003, learning-plan 0009 (пара плана), experience-config 0013 («Что нового» s10). tts на стенде — fake-синтез
# для всех вариантов, в т. ч. zh-CN / zh-CN-m (модель Kokoro в песочнице не скачивается): проверка текста (иероглифы
# для zh-*, латиница для en-*) и кеш — настоящие, звук — детерминированная заглушка MP3; TTS_ZH_ENABLED=true явно.
# узбекский (спринт 11): новых сервисов и портов нет; миграции — catalog 0009–0010 (язык uz, пара ru-uz, сид uz-core из
# services/catalog/migrations/seed/uz/**), diagnostics 0005 (dx-uz-adult), ai-gateway 0011 (агенты *_uz — черновики),
# experience-config 0014 («Что нового» s11). tts на стенде — движок uz fake (TTS_UZ_ENGINE=fake, модели нет), включён
# (TTS_UZ_ENABLED=true), постоянное хранилище — временный каталог E2E_TTS_UZ_STORE_DIR (prod — том /data/tts). Голос
# пары ru-uz (languages.uz.tts) по умолчанию не задан (К7) — сценарий включает его в «Языках» на время шага и
# возвращает.
# Сценарий спринта 2 входит bootstrap-учёткой admin-identity (временный пароль → смена → TOTP), а bootstrap срабатывает
# только при старте admin-identity и только без активного super_admin, — поэтому `test` и `admin` перед прогоном
# сбрасывают сотрудников и заявки admin-identity (матрица ролей — сид миграции — остаётся) и их ключи Redis (reset_admin).
# Кэш конфигурации Mini App в telegram-bff на стенде — 5 с (prod 60, EXPERIENCE_CACHE_SECONDS): AT-24 проверяет откат
# темы без ожидания минуты.
# n8n на стенде не поднимается: plan:tick, notifications:dispatch и invites:tick вызывает сценарий с E2E_SCHEDULER_TOKEN
# (как n8n). Время слотов сценарий подбирает сдвигом часового пояса графика относительно реального now — часы сервисов
# не подменяются.
# Внутренний JWT: у каждого сервиса свой INTERNAL_JWT_PRIVATE_KEY, у всех — INTERNAL_JWT_PUBLIC_KEYS (как stage/prod,
# infra/scripts/gen_internal_keys.py); seed'ы — .dev/e2e/internal-keys.json (infra/e2e/internal_keys.py, не в git).
# Все Python-сервисы — ENV=dev (обязательная переменная).
# Деньги (спринт 8): billing 8118 (ключ JWT billing у всех — E2E_PUBLIC_KEYS, как setup.py; DEPLOYMENT §11 п. 8);
# мок Telegram шлёт платёжные обновления в webhook bot-gateway (pre_checkout_query — ответ из тела webhook); мок OIDC
# 8192 (TELEGRAM_OIDC_BASE telegram-bff, iss = этот адрес); мок провайдеров 8191 (Click Merchant API — CLICK_API_URL
# billing; колбэки Payme/Click/Uzum сценарий шлёт сам через payments-edge, infra/e2e/mock_payments.py); Caddy
# payments-edge 8193 → billing /provider/v1/* с X-Edge-Token и web-pay 5175 (статика apps/web-pay/dist + /api/* →
# telegram-bff /web/v1/*) — бинарь Caddy 2.10: CADDY_BIN, `caddy` в PATH или /tmp/caddy-dl/caddy (в репозиторий не
# кладётся); без него сценарий идёт в billing и telegram-bff напрямую. Флаги (E2E_*): PAYMENTS_ENABLED, STARS_ENABLED,
# PAYME_ENABLED, CLICK_ENABLED, UZUM_ENABLED (billing), WEB_PAY_ENABLED (telegram-bff) — по умолчанию true;
# BILLING_ENFORCED (lessons; он же PAYWALL_ENABLED ai-gateway) — false (сценарии спринтов 4–7 идут без пэйвола),
# `money` включает. Сервис с изменённым окружением `up`/`reconfig` перезапускает сам (подпись команды —
# .dev/run/<name>.sig).
# Логи: .dev/logs/<name>.log, PID: .dev/run/<name>.pid, перехват Telegram: .dev/e2e/telegram.jsonl, провайдеров —
# .dev/e2e/payments.jsonl.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
LOGS="$ROOT/.dev/logs"
RUN="$ROOT/.dev/run"
E2E="$ROOT/.dev/e2e"
mkdir -p "$LOGS" "$RUN" "$E2E"

export UV_SYSTEM_CERTS=1
unset UV_NATIVE_TLS || true

# ---- общие параметры стенда (dev-значения, не секреты prod)
export E2E_BOT_TOKEN="${E2E_BOT_TOKEN:-123456789:dev-bot-token-change-me-0000000000}"
# секрет сервисов для HMAC (токены ссылок согласия родителя в identity-consent); ключи JWT из него НЕ выводятся
export E2E_INTERNAL_JWT_SECRET="${E2E_INTERNAL_JWT_SECRET:-e2e-internal-secret-0123456789abcdef-local}"
export E2E_SESSION_JWT_SECRET="${E2E_SESSION_JWT_SECRET:-e2e-session-secret-0123456789abcdef-local-xyz}"
export E2E_WEBHOOK_SECRET="${E2E_WEBHOOK_SECRET:-e2e-webhook-secret-0123456789abcdefXYZ}"
export E2E_INVITE_TOKEN_KEY="${E2E_INVITE_TOKEN_KEY:-e2e-invite-token-key-0123456789abcdef-local}"
# спринт 7: member_id ученика в социальном API — один ключ на social, gamification, lessons
export E2E_MEMBER_ID_KEY="${E2E_MEMBER_ID_KEY:-e2e-member-id-key-0123456789abcdef-local}"
export E2E_SCHEDULER_TOKEN="${E2E_SCHEDULER_TOKEN:-e2e-scheduler-token-0123456789abcdef-local}"
export E2E_MINIAPP_URL="${E2E_MINIAPP_URL:-https://miniapp.e2e.local}"
export E2E_MINIAPP_ORIGIN="${E2E_MINIAPP_ORIGIN:-http://127.0.0.1:5173}"
export E2E_TELEGRAM_APP_LINK="${E2E_TELEGRAM_APP_LINK:-https://t.me/tilhero_e2e_bot/app}"
export E2E_REDIS_URL="${E2E_REDIS_URL:-redis://127.0.0.1:6379/0}"
export E2E_NATS_URL="${E2E_NATS_URL:-nats://127.0.0.1:4222}"
export E2E_DB="${E2E_DB:-tilhero}"
# админ-контур (спринт 2): dev-значения стенда, не prod. Ключ шифрования TOTP-секретов — base64 32 байт; bootstrap —
# первый super_admin admin-identity (создаётся, только если активного super_admin нет; пароль временный — смена при
# первом входе); тестовый чат уведомлений — chat id мока Telegram (тестовая отправка шаблонов и рассылок).
export E2E_ADMIN_ORIGIN="${E2E_ADMIN_ORIGIN:-http://127.0.0.1:5174}"
export E2E_ADMIN_MFA_ENC_KEY="${E2E_ADMIN_MFA_ENC_KEY:-dGlsaGVyby1lMmUtYWRtaW4tbWZhLWVuYy1rZXktMzI=}"
export E2E_ADMIN_BOOTSTRAP_EMAIL="${E2E_ADMIN_BOOTSTRAP_EMAIL:-root.e2e@tilhero.local}"
export E2E_ADMIN_BOOTSTRAP_PASSWORD="${E2E_ADMIN_BOOTSTRAP_PASSWORD:-Bootstrap-e2e-2026-temp}"
export E2E_ADMIN_TEST_CHAT_IDS="${E2E_ADMIN_TEST_CHAT_IDS:-5550001001,5550001002}"
# деньги (спринт 8): dev-значения стенда, заведомо тестовые (не prod). Ключи провайдеров — те же строки, что в
# services/billing/tests/providers/simulators.py (infra/e2e/mock_payments.py подписывает ими колбэки)
export E2E_PAYMENTS_EDGE_TOKEN="${E2E_PAYMENTS_EDGE_TOKEN:-e2e-payments-edge-token-0123456789abcdef-local}"
export E2E_WEB_SESSION_SECRET="${E2E_WEB_SESSION_SECRET:-e2e-web-session-secret-0123456789abcdef-local-xyz}"
export E2E_WEB_PAY_ORIGIN="${E2E_WEB_PAY_ORIGIN:-http://127.0.0.1:5175}"
export E2E_OIDC_CLIENT_ID="${E2E_OIDC_CLIENT_ID:-${E2E_BOT_TOKEN%%:*}}"  # Client ID «Log In with Telegram» = ID бота
export E2E_OIDC_CLIENT_SECRET="${E2E_OIDC_CLIENT_SECRET:-e2e-oidc-client-secret-0123456789abcdef}"
export E2E_PAYME_MERCHANT_ID="${E2E_PAYME_MERCHANT_ID:-5e730e8e0b852a417aa49ceb}"
export E2E_PAYME_KEY="${E2E_PAYME_KEY:-test-payme-key-0123456789}"
export E2E_CLICK_SERVICE_ID="${E2E_CLICK_SERVICE_ID:-12345}"
export E2E_CLICK_MERCHANT_ID="${E2E_CLICK_MERCHANT_ID:-67890}"
export E2E_CLICK_MERCHANT_USER_ID="${E2E_CLICK_MERCHANT_USER_ID:-4321}"
export E2E_CLICK_SECRET_KEY="${E2E_CLICK_SECRET_KEY:-test-click-secret-0123456789}"
export E2E_UZUM_SERVICE_ID="${E2E_UZUM_SERVICE_ID:-498614}"
export E2E_UZUM_LOGIN="${E2E_UZUM_LOGIN:-test-uzum-login}"
export E2E_UZUM_PASSWORD="${E2E_UZUM_PASSWORD:-test-uzum-password-0123456789}"
# флаги запуска (INTERNAL_API спринта 8 §0.7): стенд — включены; пэйвол — только сценарием спринта 8 (`money`)
export E2E_PAYMENTS_ENABLED="${E2E_PAYMENTS_ENABLED:-true}"
export E2E_STARS_ENABLED="${E2E_STARS_ENABLED:-true}"
export E2E_PAYME_ENABLED="${E2E_PAYME_ENABLED:-true}"
export E2E_CLICK_ENABLED="${E2E_CLICK_ENABLED:-true}"
export E2E_UZUM_ENABLED="${E2E_UZUM_ENABLED:-true}"
export E2E_WEB_PAY_ENABLED="${E2E_WEB_PAY_ENABLED:-true}"
export E2E_BILLING_ENFORCED="${E2E_BILLING_ENFORCED:-false}"
# спринт 11: постоянное хранилище озвучки узбекского у tts (prod — том /data/tts); вне репозитория и .dev
export E2E_TTS_UZ_STORE_DIR="${E2E_TTS_UZ_STORE_DIR:-/tmp/tilhero-e2e-tts-uz}"
ADMIN_BFF_PORT="${ADMIN_BFF_PORT:-8002}"
MOCK_TG_PORT="${MOCK_TG_PORT:-8190}"
MOCK_PAY_PORT="${MOCK_PAY_PORT:-8191}"
MOCK_OIDC_PORT="${MOCK_OIDC_PORT:-8192}"
EDGE_PORT="${EDGE_PORT:-8193}"
WEB_PAY_PORT="${WEB_PAY_PORT:-5175}"
BOTGW_INTERNAL_PORT="${BOTGW_INTERNAL_PORT:-8108}"
# Caddy 2.10 (payments-edge, web-pay): официальный релиз с проверенной контрольной суммой; в репозиторий не кладётся
CADDY_BIN="${CADDY_BIN:-$(command -v caddy || true)}"
if [ -z "$CADDY_BIN" ] && [ -x /tmp/caddy-dl/caddy ]; then CADDY_BIN=/tmp/caddy-dl/caddy; fi
PG="127.0.0.1:5432"
KEYS_FILE="$E2E/internal-keys.json"

# name | каталог | модуль uvicorn (или "-m пакет" — свой запуск) | порт | роль/схема БД ("" — без БД)
PY_SERVICES=(
  "audit|services/audit|tilhero_audit.main:app|8105|audit"
  "experience-config|services/experience-config|tilhero_experience.main:app|8106|experience_config"
  "identity-consent|services/identity-consent|tilhero_identity.main:app|8101|identity_consent"
  "learning-plan|services/learning-plan|tilhero_learning_plan.main:app|8102|learning_plan"
  "social|services/social|tilhero_social.main:app|8109|social"
  "support|services/support|tilhero_support.main:app|8103|support"
  "telegram-bot-gateway|apps/telegram-bot-gateway|-m tilhero_botgw|8107|"
  "notifications|services/notifications|tilhero_notifications.main:app|8104|notifications"
  "admin-identity|services/admin-identity|tilhero_admin_identity.main:app|8120|admin_identity"
  "user-admin|services/user-admin|tilhero_user_admin.main:app|8121|user_admin"
  "catalog|services/catalog|tilhero_catalog.main:app|8110|catalog"
  "diagnostics|services/diagnostics|tilhero_diagnostics.main:app|8111|diagnostics"
  "ai-gateway|services/ai-gateway|tilhero_ai_gateway.main:app|8114|ai_gateway"
  "assessment|services/assessment|tilhero_assessment.main:app|8113|assessment"
  "lessons|services/lessons|tilhero_lessons.main:app|8112|lessons"
  "tts|services/tts|tilhero_tts.main:app|8115|"
  "memory|services/memory|tilhero_memory.main:app|8116|memory"
  "gamification|services/gamification|tilhero_gamification.main:app|8117|gamification"
  "billing|services/billing|tilhero_billing.main:app|8118|billing"
)

log() { printf '\033[1;34m[e2e]\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m[e2e] %s\033[0m\n' "$*" >&2; exit 1; }

load_keys() {
  # Ed25519 на издателя (как prod): E2E_KEY_<ИЗДАТЕЛЬ>, E2E_PUBLIC_KEYS — JSON открытых ключей всех издателей
  local out
  out="$(cd "$ROOT" && uv run --quiet python infra/e2e/internal_keys.py --file "$KEYS_FILE" --shell)" \
    || die "не удалось подготовить ключи внутреннего JWT ($KEYS_FILE)"
  eval "$out"
}

key_of() {
  local var="E2E_KEY_$(echo "$1" | tr 'a-z-' 'A-Z_')"
  printf '%s' "${!var}"
}

common_py_env() {
  # окружение, общее для всех Python-сервисов
  echo "ENV=dev LOG_LEVEL=INFO INTERNAL_JWT_SECRET=$E2E_INTERNAL_JWT_SECRET REDIS_URL=$E2E_REDIS_URL NATS_URL=$E2E_NATS_URL"
}

svc_env() {
  local name="$1" role="$2"
  local env
  env="$(common_py_env) INTERNAL_JWT_PRIVATE_KEY=$(key_of "$name") INTERNAL_JWT_PUBLIC_KEYS=$E2E_PUBLIC_KEYS"
  if [ -n "$role" ]; then
    # рантайм — роль сервиса (только DML), миграции — роль-владелец схемы (infra/db/bootstrap.sql)
    env="$env DATABASE_URL=postgresql://$role:dev@$PG/$E2E_DB DB_SCHEMA=$role"
    env="$env MIGRATION_DATABASE_URL=postgresql://${role}_owner:dev@$PG/$E2E_DB"
  fi
  case "$name" in
    identity-consent)
      # таймер саги удаления — раз в 5 с (prod 60); расписание повторов и DELETION_STUCK_HOURS — как в prod;
      # audit — синхронная запись sensitive.view при раскрытии Telegram ID сотрудником (спринт 2)
      env="$env NOTIFICATIONS_URL=http://127.0.0.1:8104 DELETION_SWEEP_SECONDS=${E2E_DELETION_SWEEP_SECONDS:-5}"
      env="$env AUDIT_URL=http://127.0.0.1:8105" ;;
    admin-identity)
      env="$env ADMIN_MFA_ENC_KEY=$E2E_ADMIN_MFA_ENC_KEY"
      env="$env ADMIN_BOOTSTRAP_EMAIL=$E2E_ADMIN_BOOTSTRAP_EMAIL ADMIN_BOOTSTRAP_PASSWORD=$E2E_ADMIN_BOOTSTRAP_PASSWORD" ;;
    user-admin)
      env="$env IDENTITY_CONSENT_URL=http://127.0.0.1:8101 LEARNING_PLAN_URL=http://127.0.0.1:8102"
      env="$env SCHEDULER_TOKEN=$E2E_SCHEDULER_TOKEN" ;;
    learning-plan)
      env="$env SCHEDULER_TOKEN=$E2E_SCHEDULER_TOKEN CATALOG_URL=http://127.0.0.1:8110"
      # спринт 9: «Все уроки» (CourseTree.levels[].level_check) — когда можно снова «Проверить уровень»: lessons
      # GET /internal/v1/level-checks/status (lessons принимает learning-plan); пусто — без срока проверки
      env="$env LESSONS_URL=http://127.0.0.1:8112 LESSONS_TIMEOUT_SECONDS=1.5" ;;
    catalog)
      env="$env SCHEDULER_TOKEN=$E2E_SCHEDULER_TOKEN" ;;
    diagnostics)
      env="$env CATALOG_URL=http://127.0.0.1:8110" ;;
    ai-gateway)  # стенд — детерминированный fake-провайдер; ключ провайдера не нужен
      # спринт 5: речь — fake (без ключа Azure функция была бы скрыта)
      env="$env AI_PROVIDER=${E2E_AI_PROVIDER:-fake} AI_ALLOW_FAKE_TEST_PUBLISH=true SPEECH_PROVIDER=${E2E_SPEECH_PROVIDER:-fake}"
      # спринт 8: авто-уровень paid_only — только с пэйволом; включается вместе с BILLING_ENFORCED у lessons (как prod)
      env="$env PAYWALL_ENABLED=$E2E_BILLING_ENFORCED" ;;
    tts)  # стенд — fake-синтез (детерминированный MP3 без моделей Piper); prod — Piper с голосами в образе
      env="$env TTS_ENGINE=fake ASR_ENGINE=fake"  # релиз 5.1: распознавание — fake без модели
      # спринт 10: китайский (zh-CN, zh-CN-m) — тот же fake-синтез вместо Kokoro (модели нет на стенде); normalize —
      # настоящий (иероглифы, без латиницы и кириллицы → иначе 422 TEXT_INVALID)
      env="$env TTS_ZH_ENABLED=true"
      # спринт 11: узбекский (uz-UZ, uz-UZ-m) — движок fake (модель выбирает владелец, поток V); проверка текста
      # (латиница, без кириллицы и иероглифов), кеш и постоянное хранилище (/speech/prepare) — настоящие
      env="$env TTS_UZ_ENABLED=true TTS_UZ_ENGINE=fake TTS_UZ_STORE_DIR=$E2E_TTS_UZ_STORE_DIR" ;;
    assessment)  # SCHEDULER_TOKEN — вход n8n assessment-tick (стирание текста апелляций по сроку, R3-04)
      env="$env SCHEDULER_TOKEN=$E2E_SCHEDULER_TOKEN CATALOG_URL=http://127.0.0.1:8110 AI_GATEWAY_URL=http://127.0.0.1:8114" ;;
    lessons)
      env="$env SCHEDULER_TOKEN=$E2E_SCHEDULER_TOKEN CATALOG_URL=http://127.0.0.1:8110 AI_GATEWAY_URL=http://127.0.0.1:8114"
      env="$env ASSESSMENT_URL=http://127.0.0.1:8113 LEARNING_PLAN_URL=http://127.0.0.1:8102 DIAGNOSTICS_URL=http://127.0.0.1:8111"
      # спринт 7: дуэли и парные комнаты — связь учеников (social), согласие на голос (identity-consent), member_id
      env="$env SOCIAL_URL=http://127.0.0.1:8109 IDENTITY_CONSENT_URL=http://127.0.0.1:8101 MEMBER_ID_KEY=$E2E_MEMBER_ID_KEY"
      # спринт 8: пэйвол (удержание минут при старте урока с ИИ и урока вдвоём; billing недоступен — без ИИ)
      env="$env BILLING_URL=http://127.0.0.1:8118 BILLING_ENFORCED=$E2E_BILLING_ENFORCED BILLING_TIMEOUT_SECONDS=2" ;;
    memory)  # спринт 5: SCHEDULER_TOKEN — вход n8n memory-tick (на стенде tick вызывает сценарий)
      env="$env SCHEDULER_TOKEN=$E2E_SCHEDULER_TOKEN CATALOG_URL=http://127.0.0.1:8110 ASSESSMENT_URL=http://127.0.0.1:8113"
      env="$env AI_GATEWAY_URL=http://127.0.0.1:8114 IDENTITY_CONSENT_URL=http://127.0.0.1:8101" ;;
    gamification)  # спринт 6: SCHEDULER_TOKEN — вход n8n game-tick (на стенде tick вызывает сценарий)
      env="$env SCHEDULER_TOKEN=$E2E_SCHEDULER_TOKEN"
      # спринт 7: лиги и дуэли — связь учеников (social), набор заданий дуэли (lessons), member_id
      env="$env SOCIAL_URL=http://127.0.0.1:8109 LESSONS_URL=http://127.0.0.1:8112 MEMBER_ID_KEY=$E2E_MEMBER_ID_KEY" ;;
    social)
      env="$env SCHEDULER_TOKEN=$E2E_SCHEDULER_TOKEN INVITE_TOKEN_KEY=$E2E_INVITE_TOKEN_KEY"
      env="$env TELEGRAM_APP_LINK=$E2E_TELEGRAM_APP_LINK IDENTITY_CONSENT_URL=http://127.0.0.1:8101"
      env="$env MEMBER_ID_KEY=$E2E_MEMBER_ID_KEY" ;;  # спринт 7
    notifications)
      # bot-gateway: только ВНУТРЕННИЙ порт (публичный 8107 отдаёт лишь webhook и health)
      env="$env IDENTITY_CONSENT_URL=http://127.0.0.1:8101 BOTGW_URL=http://127.0.0.1:$BOTGW_INTERNAL_PORT"
      env="$env DISPATCH_INTERVAL_SECONDS=0.5 SCHEDULER_TOKEN=$E2E_SCHEDULER_TOKEN"
      env="$env ADMIN_TEST_CHAT_IDS=$E2E_ADMIN_TEST_CHAT_IDS" ;;
    telegram-bot-gateway)
      env="$env BOT_TOKEN=$E2E_BOT_TOKEN TELEGRAM_WEBHOOK_SECRET=$E2E_WEBHOOK_SECRET MINIAPP_URL=$E2E_MINIAPP_URL"
      env="$env TELEGRAM_API_BASE=http://127.0.0.1:$MOCK_TG_PORT IDENTITY_CONSENT_URL=http://127.0.0.1:8101"
      env="$env TELEGRAM_APP_LINK=$E2E_TELEGRAM_APP_LINK HOST=127.0.0.1 INTERNAL_PORT=$BOTGW_INTERNAL_PORT"
      # спринт 8: платёжные обновления Stars → billing; внутренний API /internal/v1/stars/* (iss=billing)
      env="$env BILLING_URL=http://127.0.0.1:8118 TELEGRAM_TEST_ENV=false" ;;
    billing)  # спринт 8: Stars — через bot-gateway (внутренний порт), колбэки — через payments-edge (X-Edge-Token)
      env="$env SCHEDULER_TOKEN=$E2E_SCHEDULER_TOKEN PAYMENTS_EDGE_TOKEN=$E2E_PAYMENTS_EDGE_TOKEN TIMEZONE=Asia/Tashkent"
      env="$env IDENTITY_CONSENT_URL=http://127.0.0.1:8101 GAMIFICATION_URL=http://127.0.0.1:8117"
      env="$env BOTGW_URL=http://127.0.0.1:$BOTGW_INTERNAL_PORT WEB_PAY_ORIGIN=$E2E_WEB_PAY_ORIGIN"
      env="$env PAYMENTS_ENABLED=$E2E_PAYMENTS_ENABLED STARS_ENABLED=$E2E_STARS_ENABLED PAYME_ENABLED=$E2E_PAYME_ENABLED"
      env="$env CLICK_ENABLED=$E2E_CLICK_ENABLED UZUM_ENABLED=$E2E_UZUM_ENABLED TRIAL_ON_ENFORCEMENT=false"
      # ссылки оплаты — только строятся (https, не открываются); исходящие Click Merchant API — мок провайдеров
      env="$env PAYME_MERCHANT_ID=$E2E_PAYME_MERCHANT_ID PAYME_LOGIN=Paycom PAYME_KEY=$E2E_PAYME_KEY"
      env="$env PAYME_CHECKOUT_URL=https://checkout.test.paycom.uz"
      env="$env CLICK_SERVICE_ID=$E2E_CLICK_SERVICE_ID CLICK_MERCHANT_ID=$E2E_CLICK_MERCHANT_ID"
      env="$env CLICK_MERCHANT_USER_ID=$E2E_CLICK_MERCHANT_USER_ID CLICK_SECRET_KEY=$E2E_CLICK_SECRET_KEY"
      env="$env CLICK_PAY_URL=https://my.click.uz/services/pay CLICK_API_URL=http://127.0.0.1:$MOCK_PAY_PORT/click/v2/merchant"
      env="$env UZUM_SERVICE_ID=$E2E_UZUM_SERVICE_ID UZUM_LOGIN=$E2E_UZUM_LOGIN UZUM_PASSWORD=$E2E_UZUM_PASSWORD"
      env="$env UZUM_CHECKOUT_URL_TEMPLATE=https://checkout.uzum.e2e.invalid/pay/{service_id}/{order_no}/{amount_tiyin}" ;;
  esac
  echo "$env"
}

# Время старта процесса (поле 22 /proc/<pid>/stat после «) »): PID после перезапуска машины переиспользуется, и
# устаревший .pid мог указывать на ДРУГОЙ живой процесс — тогда сервис «уже запущен» и не стартовал бы.
proc_start() { sed -E 's/^.*\) //' "/proc/$1/stat" 2>/dev/null | awk '{print $20}' || true; }
is_running() {
  local pid
  [ -f "$RUN/$1.pid" ] || return 1
  pid="$(cat "$RUN/$1.pid")"
  kill -0 "$pid" 2>/dev/null || return 1
  [ -f "$RUN/$1.start" ] && [ "$(cat "$RUN/$1.start")" = "$(proc_start "$pid")" ]
}

# запуск в отдельной группе процессов (uv/npx порождают дочерние) — stop гасит всю группу. Подпись (команда с
# окружением, sha256) — в .dev/run/<name>.sig: запущенный сервис с другой подписью (сменились флаги E2E_*) перезапускается
spawn() {
  local name="$1" dir="$2"; shift 2
  local sig; sig="$(printf '%s\n' "$dir" "$@" | sha256sum | cut -c1-64)"
  if is_running "$name"; then
    if [ "$(cat "$RUN/$name.sig" 2>/dev/null)" = "$sig" ]; then
      log "$name уже запущен (pid $(cat "$RUN/$name.pid"))"; return
    fi
    log "перезапуск $name: изменилось окружение"
    stop_one "$name"
  fi
  log "старт $name"
  ( cd "$ROOT/$dir" && exec setsid "$@" >>"$LOGS/$name.log" 2>&1 < /dev/null ) &
  echo $! > "$RUN/$name.pid"
  proc_start $! > "$RUN/$name.start"
  printf '%s' "$sig" > "$RUN/$name.sig"
}

wait_ready() {
  local name="$1" url="$2" timeout="${3:-60}"
  for _ in $(seq 1 $((timeout * 4))); do
    if curl -fsS "$url" >/dev/null 2>&1; then log "$name ready ($url)"; return 0; fi
    if ! is_running "$name"; then tail -n 40 "$LOGS/$name.log" >&2; die "$name упал при старте (лог: $LOGS/$name.log)"; fi
    sleep 0.25
  done
  curl -sS "$url" >&2 || true
  tail -n 40 "$LOGS/$name.log" >&2
  die "$name не стал ready за ${timeout}s"
}

bootstrap_db() {
  # Роли как в prod: <svc>_owner владеет схемой (миграции), <svc> — рантайм без DDL. Идемпотентно. Пароли dev
  # (локально trust-auth); bootstrap.sql создаёт роли без пароля — как на Railway, пароль задаётся отдельно.
  log "bootstrap ролей БД (infra/db/bootstrap.sql → $E2E_DB)"
  psql -h 127.0.0.1 -p 5432 -U postgres -d "$E2E_DB" -q -v ON_ERROR_STOP=1 -f "$ROOT/infra/db/bootstrap.sql" \
    >>"$LOGS/bootstrap.log" 2>&1 || { tail -n 20 "$LOGS/bootstrap.log" >&2; die "bootstrap.sql не прошёл"; }
  local spec name dir mod port role
  for spec in "${PY_SERVICES[@]}"; do
    IFS='|' read -r name dir mod port role <<<"$spec"
    [ -n "$role" ] || continue
    psql -h 127.0.0.1 -p 5432 -U postgres -d "$E2E_DB" -q -v ON_ERROR_STOP=1 \
      -c "ALTER ROLE $role PASSWORD 'dev'" -c "ALTER ROLE ${role}_owner PASSWORD 'dev'" >/dev/null
  done
}

migrate() {
  local name="$1" dir="$2" role="$3"
  [ -n "$role" ] || return 0
  log "миграции $name (роль ${role}_owner; рантайм — $role)"
  # shellcheck disable=SC2046
  ( cd "$ROOT/$dir" && env $(svc_env "$name" "$role") uv run --quiet alembic -c alembic.ini upgrade head ) \
    >>"$LOGS/$name.migrate.log" 2>&1 || { tail -n 30 "$LOGS/$name.migrate.log" >&2; die "миграции $name не прошли"; }
}

start_mocks() {
  spawn mock-telegram . uv run --quiet python infra/e2e/mock_telegram.py --port "$MOCK_TG_PORT" \
    --token "$E2E_BOT_TOKEN" --store "$E2E/telegram.jsonl" \
    --webhook "http://127.0.0.1:8107/telegram/webhook" --webhook-secret "$E2E_WEBHOOK_SECRET"
  # спринт 8: «Log In with Telegram» (OIDC: JWKS, /auth, /token) и исходящие API провайдеров (Click Merchant API)
  spawn mock-oidc . uv run --quiet python infra/e2e/mock_oidc.py --port "$MOCK_OIDC_PORT" \
    --client-id "$E2E_OIDC_CLIENT_ID" --client-secret-env E2E_OIDC_CLIENT_SECRET
  spawn mock-payments . uv run --quiet python infra/e2e/mock_payments.py --port "$MOCK_PAY_PORT" \
    --store "$E2E/payments.jsonl"
  wait_ready mock-telegram "http://127.0.0.1:$MOCK_TG_PORT/health" 30
  wait_ready mock-oidc "http://127.0.0.1:$MOCK_OIDC_PORT/health" 30
  wait_ready mock-payments "http://127.0.0.1:$MOCK_PAY_PORT/health" 30
}

start_services() {
  local spec name dir mod port role
  for spec in "${PY_SERVICES[@]}"; do
    IFS='|' read -r name dir mod port role <<<"$spec"
    if [[ "$mod" == "-m "* ]]; then  # собственная точка входа (bot-gateway: два порта в одном процессе)
      # shellcheck disable=SC2046,SC2086
      spawn "$name" "$dir" env $(svc_env "$name" "$role") PORT="$port" uv run --quiet python $mod
    else
      # shellcheck disable=SC2046
      spawn "$name" "$dir" env $(svc_env "$name" "$role") PORT="$port" \
        uv run --quiet uvicorn "$mod" --host 127.0.0.1 --port "$port" --no-access-log
    fi
  done

  # telegram-bff: ts-common собирается в dist (BFF импортирует собранный пакет), сам BFF — через tsx из src
  if ! is_running telegram-bff; then
    log "сборка ts-common → dist"
    ( cd "$ROOT" && npm run --silent build -w @tilhero/ts-common ) >>"$LOGS/telegram-bff.build.log" 2>&1 \
      || { tail -n 30 "$LOGS/telegram-bff.build.log" >&2; die "сборка ts-common не прошла"; }
  fi
  # спринт 8: billing (/v1/billing/* — канал miniapp, /web/v1/* — канал web); сайт оплаты: вход через мок OIDC
  # (TELEGRAM_OIDC_BASE — только dev/test), Origin сайта — Caddy web-pay
  spawn telegram-bff services/telegram-bff env ENV=dev NODE_ENV=development PORT=8001 HOST=127.0.0.1 LOG_LEVEL=info \
    TRUST_PROXY_HOPS=0 BOT_TOKEN="$E2E_BOT_TOKEN" SESSION_JWT_SECRET="$E2E_SESSION_JWT_SECRET" \
    INTERNAL_JWT_PRIVATE_KEY="$(key_of telegram-bff)" INTERNAL_JWT_PUBLIC_KEYS="$E2E_PUBLIC_KEYS" \
    REDIS_URL="$E2E_REDIS_URL" MINIAPP_ORIGIN="$E2E_MINIAPP_ORIGIN,http://localhost:5173" \
    TELEGRAM_APP_LINK="$E2E_TELEGRAM_APP_LINK" \
    IDENTITY_URL=http://127.0.0.1:8101 LEARNING_PLAN_URL=http://127.0.0.1:8102 SUPPORT_URL=http://127.0.0.1:8103 \
    NOTIFICATIONS_URL=http://127.0.0.1:8104 EXPERIENCE_URL=http://127.0.0.1:8106 SOCIAL_URL=http://127.0.0.1:8109 \
    CATALOG_URL=http://127.0.0.1:8110 DIAGNOSTICS_URL=http://127.0.0.1:8111 \
    LESSONS_URL=http://127.0.0.1:8112 ASSESSMENT_URL=http://127.0.0.1:8113 TTS_URL=http://127.0.0.1:8115 \
    MEMORY_URL=http://127.0.0.1:8116 GAMIFICATION_URL=http://127.0.0.1:8117 BILLING_URL=http://127.0.0.1:8118 \
    WEB_PAY_ENABLED="$E2E_WEB_PAY_ENABLED" WEB_PAY_ORIGIN="$E2E_WEB_PAY_ORIGIN" \
    TELEGRAM_LOGIN_CLIENT_ID="$E2E_OIDC_CLIENT_ID" TELEGRAM_LOGIN_CLIENT_SECRET="$E2E_OIDC_CLIENT_SECRET" \
    TELEGRAM_OIDC_BASE="http://127.0.0.1:$MOCK_OIDC_PORT" WEB_SESSION_SECRET="$E2E_WEB_SESSION_SECRET" \
    RATE_LIMIT_SESSION_IP_PER_MIN="${E2E_RATE_LIMIT_SESSION_IP_PER_MIN:-500}" \
    RATE_LIMIT_USER_PER_MIN="${E2E_RATE_LIMIT_USER_PER_MIN:-600}" \
    RATE_LIMIT_PUBLIC_IP_PER_MIN="${E2E_RATE_LIMIT_PUBLIC_IP_PER_MIN:-600}" \
    EXPERIENCE_CACHE_SECONDS="${E2E_EXPERIENCE_CACHE_SECONDS:-5}" \
    npx tsx src/main.ts

  # admin-bff (спринт 2) — как telegram-bff: собранный ts-common, сам BFF через tsx из src. Свой ключ внутреннего JWT
  # (actor-токены к доменам), Origin admin-web, адреса всех доменов. Все запросы сценария идут с 127.0.0.1 — лимиты
  # входа с одного IP подняты (как у telegram-bff); лимиты на email, TOTP и команды — по умолчанию (prod).
  spawn admin-bff services/admin-bff env ENV=dev NODE_ENV=development PORT="$ADMIN_BFF_PORT" HOST=127.0.0.1 \
    LOG_LEVEL=info TRUST_PROXY_HOPS=0 \
    INTERNAL_JWT_PRIVATE_KEY="$(key_of admin-bff)" INTERNAL_JWT_PUBLIC_KEYS="$E2E_PUBLIC_KEYS" \
    REDIS_URL="$E2E_REDIS_URL" ADMIN_ORIGIN="$E2E_ADMIN_ORIGIN" \
    ADMIN_IDENTITY_URL=http://127.0.0.1:8120 USER_ADMIN_URL=http://127.0.0.1:8121 \
    IDENTITY_URL=http://127.0.0.1:8101 SUPPORT_URL=http://127.0.0.1:8103 NOTIFICATIONS_URL=http://127.0.0.1:8104 \
    AUDIT_URL=http://127.0.0.1:8105 EXPERIENCE_URL=http://127.0.0.1:8106 \
    CATALOG_URL=http://127.0.0.1:8110 DIAGNOSTICS_URL=http://127.0.0.1:8111 \
    AI_GATEWAY_URL=http://127.0.0.1:8114 LESSONS_URL=http://127.0.0.1:8112 ASSESSMENT_URL=http://127.0.0.1:8113 \
    MEMORY_URL=http://127.0.0.1:8116 GAMIFICATION_URL=http://127.0.0.1:8117 SOCIAL_URL=http://127.0.0.1:8109 \
    BILLING_URL=http://127.0.0.1:8118 \
    RATE_LIMIT_LOGIN_IP_PER_MIN="${E2E_RATE_LIMIT_LOGIN_IP_PER_MIN:-60}" \
    RATE_LIMIT_AUTH_STEP_IP_PER_MIN="${E2E_RATE_LIMIT_AUTH_STEP_IP_PER_MIN:-120}" \
    npx tsx src/main.ts

  # спринт 8: Caddy payments-edge (колбэки провайдеров → billing с X-Edge-Token) и web-pay (сайт оплаты)
  if [ -n "$CADDY_BIN" ]; then
    spawn payments-edge . env PORT="$EDGE_PORT" BILLING_URL=http://127.0.0.1:8118 \
      PAYMENTS_EDGE_TOKEN="$E2E_PAYMENTS_EDGE_TOKEN" "$CADDY_BIN" run --config apps/payments-edge/Caddyfile \
      --adapter caddyfile
    if [ ! -f "$ROOT/apps/web-pay/dist/index.html" ]; then
      log "сборка web-pay → apps/web-pay/dist"
      ( cd "$ROOT" && npm run --silent build -w @tilhero/web-pay ) >>"$LOGS/web-pay.build.log" 2>&1 \
        || { tail -n 30 "$LOGS/web-pay.build.log" >&2; die "сборка web-pay не прошла"; }
    fi
    spawn web-pay . env PORT="$WEB_PAY_PORT" BFF_URL=http://127.0.0.1:8001 WEB_ROOT="$ROOT/apps/web-pay/dist" \
      "$CADDY_BIN" run --config apps/web-pay/Caddyfile --adapter caddyfile
  else
    log "Caddy не найден (CADDY_BIN): payments-edge и web-pay не подняты — сценарий спринта 8 пойдёт напрямую"
  fi
}

wait_all() {
  local spec name dir mod port role
  for spec in "${PY_SERVICES[@]}"; do
    IFS='|' read -r name dir mod port role <<<"$spec"
    wait_ready "$name" "http://127.0.0.1:$port/health/ready" 90
  done
  wait_ready telegram-bot-gateway "http://127.0.0.1:$BOTGW_INTERNAL_PORT/health/ready" 30
  wait_ready telegram-bff "http://127.0.0.1:8001/health/ready" 90
  wait_ready admin-bff "http://127.0.0.1:$ADMIN_BFF_PORT/health/ready" 90
  if [ -n "$CADDY_BIN" ]; then
    wait_ready payments-edge "http://127.0.0.1:$EDGE_PORT/healthz" 30
    wait_ready web-pay "http://127.0.0.1:$WEB_PAY_PORT/healthz" 30
  fi
}

up() {
  bash "$ROOT/infra/dev/stack.sh" up >/dev/null || die "stack.sh up не поднял PG/Redis/NATS"
  pg_isready -h 127.0.0.1 -p 5432 >/dev/null || die "PostgreSQL недоступен"
  load_keys
  start_mocks

  bootstrap_db
  local spec name dir mod port role
  for spec in "${PY_SERVICES[@]}"; do
    IFS='|' read -r name dir mod port role <<<"$spec"
    migrate "$name" "$dir" "$role"
  done
  start_services
  wait_all
  log "стенд поднят; логи: $LOGS"
}

reconfig() {
  # без bootstrap ролей и миграций: перезапуск только сервисов с изменённым окружением (флаги E2E_*)
  load_keys
  start_mocks
  start_services
  wait_all
  log "окружение применено (флаги: PAYMENTS=$E2E_PAYMENTS_ENABLED STARS=$E2E_STARS_ENABLED WEB_PAY=$E2E_WEB_PAY_ENABLED BILLING_ENFORCED=$E2E_BILLING_ENFORCED)"
}

reset_admin() {
  # Сценарий спринта 2 входит bootstrap-учёткой (временный пароль → смена → TOTP). Bootstrap срабатывает только при
  # старте admin-identity и только если активного super_admin нет — поэтому перед прогоном: остановить admin-identity
  # и admin-bff, удалить сотрудников и заявки (матрица ролей — сид миграции — остаётся), сбросить их ключи Redis
  # (счётчики попыток, challenge, сессии, кэш principal). Только dev-стенд; up затем поднимет оба сервиса заново.
  bash "$ROOT/infra/dev/stack.sh" up >/dev/null || die "stack.sh up не поднял PG/Redis/NATS"
  stop_one admin-bff
  stop_one admin-identity
  if psql -h 127.0.0.1 -p 5432 -U postgres -d "$E2E_DB" -tAc "SELECT to_regclass('admin_identity.staff')" \
       | grep -q staff; then
    log "сброс учёток admin-identity (dev-стенд)"
    psql -h 127.0.0.1 -p 5432 -U postgres -d "$E2E_DB" -q -v ON_ERROR_STOP=1 \
      -c "TRUNCATE admin_identity.approvals, admin_identity.staff CASCADE" >/dev/null
  fi
  local pat
  for pat in 'adminid:*' 'admin-bff:*'; do
    redis-cli -u "$E2E_REDIS_URL" --scan --pattern "$pat" | xargs -r redis-cli -u "$E2E_REDIS_URL" del >/dev/null
  done
}

ui() {
  local tgid="${1:-$((700000000 + RANDOM * 10 + RANDOM % 10))}"
  is_running telegram-bff || up
  local init
  init="$(cd "$ROOT" && uv run --quiet python infra/e2e/initdata.py --user-id "$tgid" --name "Игорь" \
          --username "e2e_ui_$tgid" --lang ru --bot-token "$E2E_BOT_TOKEN")"
  printf '{"telegram_user_id": %s}\n' "$tgid" > "$E2E/ui_user.json"
  if is_running miniapp; then stop_one miniapp; fi
  : > "$LOGS/miniapp.log"
  log "Mini App :5173 для Telegram ID $tgid"
  spawn miniapp apps/telegram-miniapp env VITE_BFF_URL=http://127.0.0.1:8001 VITE_DEV_INIT_DATA="$init" \
    npx vite --host 127.0.0.1 --port 5173 --strictPort
  wait_ready miniapp "http://127.0.0.1:5173/" 60
}

stop_one() {
  local name="$1" pid
  [ -f "$RUN/$name.pid" ] || return 0
  pid="$(cat "$RUN/$name.pid")"
  if ! is_running "$name"; then rm -f "$RUN/$name.pid" "$RUN/$name.start"; return 0; fi  # устаревший PID — не наш
  if kill -0 "$pid" 2>/dev/null; then
    kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
    for _ in $(seq 1 40); do kill -0 "$pid" 2>/dev/null || break; sleep 0.25; done
    kill -KILL -- "-$pid" 2>/dev/null || true
    log "остановлен $name"
  fi
  rm -f "$RUN/$name.pid" "$RUN/$name.start"
}

stop() {
  local f
  for f in miniapp web-pay payments-edge admin-bff telegram-bff billing gamification memory tts lessons assessment ai-gateway \
           diagnostics catalog user-admin admin-identity notifications telegram-bot-gateway social support \
           learning-plan identity-consent experience-config audit mock-payments mock-oidc mock-telegram; do
    stop_one "$f"
  done
}

status() {
  local spec name dir mod port role
  printf '%-22s %-8s %s\n' service pid ready
  for spec in "${PY_SERVICES[@]}" "telegram-bot-gateway(int)|.|.|$BOTGW_INTERNAL_PORT|" "telegram-bff|.|.|8001|" \
              "admin-bff|.|.|$ADMIN_BFF_PORT|" "mock-telegram|.|.|$MOCK_TG_PORT|" "mock-oidc|.|.|$MOCK_OIDC_PORT|" \
              "mock-payments|.|.|$MOCK_PAY_PORT|" "payments-edge|.|.|$EDGE_PORT|" "web-pay|.|.|$WEB_PAY_PORT|" \
              "miniapp|.|.|5173|"; do
    IFS='|' read -r name dir mod port role <<<"$spec"
    local path="/health/ready"; [[ "$name" == mock-* ]] && path="/health"; [ "$name" = miniapp ] && path="/"
    [[ "$name" == payments-edge || "$name" == web-pay ]] && path="/healthz"
    local pid="-"; is_running "${name%(int)}" && pid="$(cat "$RUN/${name%(int)}.pid")"
    local code; code="$(curl -sS -o /dev/null -w '%{http_code}' "http://127.0.0.1:$port$path" 2>/dev/null || true)"
    [ "$code" = "000" ] || [ -z "$code" ] && code=down
    printf '%-22s %-8s %s\n' "$name" "$pid" "$code"
  done
}

case "${1:-up}" in
  up) up ;;
  ui) shift; ui "${1:-}" ;;
  test)
    reset_admin; up; cd "$ROOT"
    rc=0
    # остатки прерванного прогона (шаблон, заметка, рассылка, тема) — до сценария спринта 1, который их бы увидел
    uv run --quiet python infra/e2e/scenario_admin.py --cleanup || rc=1
    uv run --quiet python infra/e2e/scenario.py "${@:2}" || rc=1
    echo
    uv run --quiet python infra/e2e/scenario_admin.py || rc=1
    # сценарий спринта 3 тоже входит bootstrap-учёткой, а scenario_admin уже сменил её пароль — свежий bootstrap
    if [ -f infra/e2e/scenario_content.py ]; then
      echo; reset_admin; up; cd "$ROOT"; uv run --quiet python infra/e2e/scenario_content.py || rc=1
    fi
    # сценарий спринта 4 — тоже со свежей bootstrap-учёткой
    if [ -f infra/e2e/scenario_lessons.py ]; then
      echo; reset_admin; up; cd "$ROOT"; uv run --quiet python infra/e2e/scenario_lessons.py || rc=1
    fi
    # сценарий спринта 5 — тоже со свежей bootstrap-учёткой
    if [ -f infra/e2e/scenario_memory.py ]; then
      echo; reset_admin; up; cd "$ROOT"; uv run --quiet python infra/e2e/scenario_memory.py || rc=1
    fi
    if [ -f infra/e2e/scenario_game.py ]; then
      echo; reset_admin; up; cd "$ROOT"; uv run --quiet python infra/e2e/scenario_game.py || rc=1
    fi
    # сценарий спринта 7 — тоже со свежей bootstrap-учёткой
    if [ -f infra/e2e/scenario_social.py ]; then
      echo; reset_admin; up; cd "$ROOT"; uv run --quiet python infra/e2e/scenario_social.py || rc=1
    fi
    # сценарий спринта 9 — тоже со свежей bootstrap-учёткой (до сценария спринта 8: тот остаётся последним)
    if [ -f infra/e2e/scenario_words.py ]; then
      echo; reset_admin; up; cd "$ROOT"; uv run --quiet python infra/e2e/scenario_words.py || rc=1
    fi
    # сценарий спринта 10 — тоже со свежей bootstrap-учёткой (до сценария спринта 8: тот остаётся последним)
    if [ -f infra/e2e/scenario_zh.py ]; then
      echo; reset_admin; up; cd "$ROOT"; uv run --quiet python infra/e2e/scenario_zh.py || rc=1
    fi
    # сценарий спринта 11 — со свежей bootstrap-учёткой, после китайского и до сценария спринта 8
    if [ -f infra/e2e/scenario_uz.py ]; then
      echo; reset_admin; up; cd "$ROOT"; uv run --quiet python infra/e2e/scenario_uz.py || rc=1
    fi
    # сценарий спринта 8 — со свежей bootstrap-учёткой и пэйволом (lessons перезапускается с BILLING_ENFORCED=true)
    if [ -f infra/e2e/scenario_money.py ]; then
      echo; reset_admin; E2E_BILLING_ENFORCED=true up; cd "$ROOT"
      E2E_BILLING_ENFORCED=true uv run --quiet python infra/e2e/scenario_money.py || rc=1
    fi
    exit $rc ;;
  content) shift; reset_admin; up; cd "$ROOT"; uv run --quiet python infra/e2e/scenario_content.py "$@" ;;
  lessons) shift; reset_admin; up; cd "$ROOT"; uv run --quiet python infra/e2e/scenario_lessons.py "$@" ;;  # уборка — в шаге L00
  memory) shift; reset_admin; up; cd "$ROOT"; uv run --quiet python infra/e2e/scenario_memory.py "$@" ;;  # уборка — в шаге M00
  game) shift; reset_admin; up; cd "$ROOT"; uv run --quiet python infra/e2e/scenario_game.py "$@" ;;  # спринт 6
  social) shift; reset_admin; up; cd "$ROOT"; uv run --quiet python infra/e2e/scenario_social.py "$@" ;;  # спринт 7
  words) shift; reset_admin; up; cd "$ROOT"; uv run --quiet python infra/e2e/scenario_words.py "$@" ;;  # спринт 9; уборка — W00
  zh) shift; reset_admin; up; cd "$ROOT"; uv run --quiet python infra/e2e/scenario_zh.py "$@" ;;  # спринт 10; уборка — Z00
  uz) shift; reset_admin; up; cd "$ROOT"; uv run --quiet python infra/e2e/scenario_uz.py "$@" ;;  # спринт 11; уборка — U00
  money) shift; export E2E_BILLING_ENFORCED=true; reset_admin; up; cd "$ROOT"
    uv run --quiet python infra/e2e/scenario_money.py "$@" ;;  # спринт 8; выключенные флаги — шаг M16 (reconfig)
  reconfig) reconfig ;;
  admin) shift; reset_admin; up; cd "$ROOT"; uv run --quiet python infra/e2e/scenario_admin.py "$@" ;;  # уборка — в шаге A00
  stop|down) shift; if [ -n "${1:-}" ]; then stop_one "$1"; else stop; fi ;;
  restart) shift; if [ -n "${1:-}" ]; then stop_one "$1"; else stop; fi; up ;;
  status) status ;;
  *) echo "usage: $0 up|test [аргументы scenario.py]|admin [аргументы scenario_admin.py]|content [аргументы]|lessons [аргументы]|memory [аргументы]|game [аргументы]|social [аргументы]|words [аргументы]|zh [аргументы]|uz [аргументы]|money [аргументы]|reconfig|ui [tg_id]|status|stop [name]|restart [name]"
     exit 2 ;;
esac
