# Спринт 8 «Деньги и контроль ИИ» — независимое ревью бэкенда (деньги, безопасность, анти-стиринг)

Ветка `sprint/8-money`, рабочее дерево поверх коммитов потока 0 (`0a79563`), незакоммиченные изменения на 28.11.2026.
Область: billing (ядро, провайдеры `payme` / `click` / `uzum` / `telegram_stars`, API), telegram-bot-gateway (Stars,
webhook, команды), payments-edge (Caddyfile), изменения спринта 8 в lessons и gamification (удержания, списание минут,
`til_orders`), ai-gateway (деградация, тарифы, стоимость), notifications (шаблоны billing, анти-стиринг),
identity-consent (`telegram-users/{id}/account`, `accounts/{id}/telegram-user`, сага billing, выгрузка `profiles`),
admin-identity 0008, user-admin 0004, experience-config 0010/0011, фильтр логов py-common, `infra/railway`
(`setup.py`, `extend.py`). Вне области: telegram-bff (в т. ч. `src/web/**`), admin-bff, фронтенды.

Режим: полный разбор по чек-листу AGENT_BRIEF «Чек-лист ревью». Ничего не исправлялось. Три находки подтверждены
временным тестом (`services/billing/tests/stars/test_tmp_review_s8.py`) — файл удалён, `git status` от него чист.
Уровни уверенности: ✅ — видно в коде или подтверждено тестом; ⚠️ — зависит от поведения внешней системы, проверить.

**Вердикт: ОТКЛОНИТЬ — 1 🔴.** Платёж Telegram Stars, который нельзя выдать, в ряде случаев не записывается вовсе
(в одном — падение `AssertionError` и бесконечная повторная доставка), а записанный — нельзя вернуть: инструмента
возврата нет. Это прямое нарушение пункта чек-листа «несоответствия — пункт сверки, не потеря денег» и риска R4.
Исправление локальное (ядро billing + сага детского профиля). Остальное — 🟡 и 🟢. Фиатный контур (Payme, Click,
Uzum), реестр минут, удержания, «четыре глаза», подписи, секреты и анти-стиринг серверной части — без блокеров.

## Прогоны

| Набор | Результат |
|---|---|
| billing | 444 passed, 23 skipped (живой прогон `caddy` в `test_payments_edge.py` — нет бинаря `caddy` на стенде) |
| telegram-bot-gateway / lessons / gamification | 163 / 170 / 126 passed |
| ai-gateway / notifications / identity-consent | 513 / 619 / 420 passed |
| admin-identity / user-admin / experience-config / py-common | 114 / 78 / 194 / 218 passed (py-common — 1 skipped) |
| infra/railway + infra/n8n | 38 passed (в т. ч. «`BOT_TOKEN` только у bot-gateway и telegram-bff») |
| ruff (billing, bot-gateway, lessons, gamification, ai-gateway, notifications, identity-consent); mypy billing, bot-gateway | чисто |
| Временный тест (3 сценария Stars через настоящий `PaymentService` и миграцию 0001) | все три дефекта воспроизведены (п. 1, 2) |

## 🔴 Блокеры

| № | Находка | Где | Исполнитель |
|---|---|---|---|
| 1 | Stars: деньги получены, платёж не записан или не может быть возвращён; при удалённом детском профиле — `AssertionError` 500 и бесконечная повторная доставка | `billing/domain/payments.py:120, 401-406, 420-432, 458-461`, `domain/saga.py:119-127`, `domain/refunds.py:180-186`, `providers/telegram_stars.py:441-444`, `bot-gateway/stars.py:276-277` | A (ядро) + G (Stars) |

**🔴 1. Stars: «деньги получены — пункт сверки» не выполняется: часть платежей не записывается, записанные нельзя
вернуть, у подписки с несоответствием продления списываются дальше.** ✅ (временный тест)

Деньги за Stars уже у бота в момент `successful_payment`; по §1.5 несоответствие не отвергается, а записывается
транзакцией и пунктом сверки → «возврат сотрудником». Фактически:

- **1а. Детский профиль удалён при открытом заказе тилов → падение.** Сага детского профиля (`saga._child`,
  `saga.py:119-127`) только обнуляет `beneficiary_id` у заказов и **не отменяет** `pending`-заказы с получателем-ребёнком.
  `_first_payment` проверяет удаление только плательщика (`payments.py:409`), затем `deliver` падает на
  `assert order.account_id is not None and order.beneficiary_id is not None` (`payments.py:120`). Временный тест:
  заказ `til_100` ребёнку → сага ребёнка → `POST /internal/v1/stars/payments` → **500 `AssertionError`**,
  `provider_transactions` — 0 строк, пункта сверки нет. bot-gateway на не-2xx отвечает Telegram 503
  (`webhook.py:149-153`), Telegram повторяет обновление «разумное число раз» и бросает его: платёж не записан нигде,
  кроме суточной сверки выписки (`stars_unmatched`). Payme и Click в том же состоянии отвечают -32400 / -7 — провайдер
  повторит и отменит попытку по своим правилам; у Stars деньги уже у бота.
- **1б. Второй платёж и «чужие» платежи не записываются, вернуть их нечем.** Второй успешный платёж по уже оплаченному
  заказу (`payments.py:401-406`), продление без подписки (`:458-461`) и платёж по неизвестному заказу (`:370-373`) —
  только пункт сверки, **транзакция не создаётся** (`uq_txn_order_performed` не даёт второй `performed`). Возврат
  сотрудником (`POST …/orders/{id}/refunds`) требует заказ `paid|fulfilled` и проведённую транзакцию этого заказа
  (`refunds.py:180-186`) — для таких платежей и для записанного платежа по отменённому заказу (`unmatched_settlement`,
  `payments.py:414-419` → `REFUND_NOT_ALLOWED not_paid`) инструмента возврата нет; разбор пункта — только «resolved /
  ignored» с заметкой. Если Telegram сам вернёт такой платёж (`refunded_payment`), billing отвечает 409
  `STARS_TXN_NOT_FOUND` (`telegram_stars.py:441-444`), bot-gateway считает 4xx «не доставлено» (`stars.py:276-277`) →
  503 → повторы до отказа Telegram. Временный тест: `refunds-received` по незаписанному charge → 409.
- **1в. Подписка с несоответствием продлевается и списывает деньги каждый месяц.** Первый платёж подписки с
  `payer_mismatch` / `unmatched_settlement` / `duplicate_payment` (`payments.py:420-432`) переводит заказ в `paid`, но
  строку `stars_subscriptions` не создаёт. Подписка в Telegram при этом живая: каждое продление → `SubscriptionNotFound`
  → пункт `unmatched_settlement`, транзакции нет (временный тест: после продления `provider_transactions` = 1).
  Возврат первого платежа подписку в Telegram не отменяет: `stars_subscription_of` → `None` → `sub_charge = None`
  (`refunds.py:271-273`), `editUserStarSubscription` не вызывается; отключить автопродление из Mini App тоже нельзя
  (404 `STARS_SUBSCRIPTION_NOT_FOUND`).

Нарушено: чек-лист AGENT_BRIEF («`successful_payment`: … несоответствия — пункт сверки, не потеря денег»), §1.5
(«транзакция записывается, заказ не выдаётся, пункт сверки → возврат сотрудником»), R4.

Предложение:
1. `deliver` и `_first_payment`: получатель `NULL` или удалён — транзакция записывается, заказ `paid` без выдачи, пункт
   `paid_after_deletion`, без `assert`. Сага детского профиля — как у аккаунта: `pending`-заказы с получателем-ребёнком →
   `cancelled`, их `created`-транзакции → `cancelled (order_closed)`.
2. Каждый полученный charge Stars — строка транзакции. Например, частичный индекс `uq_txn_order_performed … WHERE
   state = 'performed' AND provider <> 'telegram_stars'` плюс правило «выдача — только по первой проведённой» или
   отдельная таблица неразобранных платежей; возврат сотрудником — по транзакции (`POST
   …/transactions/{txn_id}/refunds`, `billing.refund` + step-up) для `duplicate_payment`, `unmatched_settlement`,
   `payer_mismatch`.
3. Первый платёж подписки с несоответствием: строка `stars_subscriptions` (`first_charge_id`, статус `canceled`) и сразу
   `editUserStarSubscription is_canceled=true` вне транзакции; сбой — пункт `stars_subscription_desync`.
4. `refunded_payment` по неизвестному charge: пункт сверки и 200 (или 409 только первые N минут), чтобы обновление не
   стало «ядовитым».
5. Тесты: каждая ветка `_first_payment` и `_renewal` с несоответствием → транзакция записана, возврат сотрудником
   проходит, продление после несоответствия не теряется.

## 🟡 Важно

| № | Находка | Исполнитель |
|---|---|---|
| 2 | Вторая подписка по ссылке первого заказа: pre-checkout отвечает `ok`, её продления засчитываются продлениями первой | A + G |
| 3 | Возврат подписки Stars: сбой отмены автопродления только в лог; продление «оживляет» возвращённую подписку | A |
| 4 | Сага: сбой отмены подписки Stars → ACK → Telegram ID стёрт → списания удалённому ученику каждый месяц | A (+ D identity-consent) |
| 5 | `BILLING_ENFORCED=false` не равно спринту 7: `paid_only` с 90 % выключает ИИ всем (подписчиков нет), `economy` с 80 % | D (ai-gateway) |
| 6 | Payme при выключенной оплате отвечает -32504 и на Perform/Cancel/Check уже созданных транзакций | B |
| 7 | n8n `billing-tick` и `billing-reconcile` выключены (`"active": false`) — нет tick, сверки и повтора начальной загрузки | I |

**🟡 2. Вторая подписка Stars по ссылке первого заказа.** ✅ код и временный тест / ⚠️ поведение Telegram.
- Где: `payments.py:275-283` (pre-checkout по payload заказа с живой подпиской — `ok` без проверки статуса заказа, решение
  §14 S2), `:401-406`, `_renewal` `:456-509`.
- Сценарий: подписка оформлена и оплачена; ученик повторно открывает ту же `invoice_link` (вторая вкладка, повторный
  `openInvoice` до обновления статуса). Временный тест: pre-checkout → `{ok: true}`; второй «первый» платёж → 200
  `duplicate_payment`, транзакции нет (п. 1б); продление **второй** подписки (тот же payload) → заказ `renewal`, новый
  период, `last_charge_id` первой подписки перезаписан. Итог — двойное списание каждый месяц, пункт сверки только один
  раз. Пустит ли Telegram оплатить ссылку подписки повторно тем же пользователем — не подтверждено (S2).
- Предложение: проверить S2 в тестовой среде; если pre-checkout на продление не приходит — отвечать на pre-checkout
  `already_paid` для оплаченного заказа. Иначе — в `_renewal` сверять `subscription_expiration_date` с `sub.expires_at`
  (продление раньше срока более чем на сутки — пункт `stars_subscription_desync`, без выдачи), а «первый» платёж по
  оплаченному заказу подписки — сразу `editUserStarSubscription is_canceled=true` (п. 1.3).

**🟡 3. Возврат подписки Stars: отмена автопродления не гарантирована.** ✅
- Где: `refunds.py:279-283` (`edit_star_subscription` — исключение только в лог), `refunds.py:101-109` (`complete`
  ставит подписке `refunded`), `payments.py:492-499` (продление при статусе ≠ `active` возвращает `active`).
- Сценарий: возврат по подписке, `refundStarPayment` прошёл, `editUserStarSubscription` упал (bot-gateway или Telegram
  недоступны). У нас подписка `refunded`, в Telegram — живая; через месяц продление → подписка снова `active`, новый
  период: ученик, получивший возврат, снова платит. Отключить из Mini App нельзя (`live_stars` не видит `refunded` → 404).
  Пункта сверки нет — сотрудник не узнает (AT-94: «`refundStarPayment` и отмена подписки»).
- Предложение: сбой отмены — пункт `stars_subscription_desync` (как в саге) и повтор из tick; продление по подписке
  `refunded` — пункт сверки без выдачи и без смены статуса.

**🟡 4. Сага удаления: сбой отмены подписки Stars делает её неотменяемой.** ✅
- Где: `consumers.py:100-102`, `saga.py:47-62, 86-93` (сбой → пункт `stars_subscription_desync`, ACK уходит);
  identity-consent снимает Telegram ID после ACK всех доменов (`identity-consent/settings.py:11-14`,
  `service.telegram_of_account`).
- Сценарий: ученик удаляет аккаунт, bot-gateway в этот момент недоступен → billing ACK → identity-consent стирает
  Telegram ID. Подписка в Telegram живёт, каждый месяц — списание, `_renewal` → `paid_after_deletion`, вернуть нельзя
  (`STARS_PAYER_UNKNOWN`), отменить нельзя (Telegram ID нет). Решение §1.16 «сага не блокируется» сознательное, но
  кратковременный сбой соседа даёт бессрочные списания у удалённого ученика.
- Предложение: отмену повторять (`TransientError`, ограниченно — например, до суток) до ACK billing; по исчерпании — ACK
  с пунктом сверки. Либо identity-consent хранит Telegram ID до отдельного подтверждения отмены от billing.

**🟡 5. `BILLING_ENFORCED=false` — не поведение спринта 7: ИИ выключается всем с 90 % месяца.** ✅
- Где: `ai-gateway/migrations/versions/0009_sprint8_ai_control.py:67-70` (`degradation_mode auto`, 80 / 90),
  `domain/degradation.py` (`auto_level`, `LevelState.refusal`: `paid_only` и ученик `free` → `degraded`),
  `domain/tiers.py` (нет строки — `free`); lessons с выключенным пэйволом стартует по `ai_available`, не по уровню
  (`sessions.py:507-515`, `clients.py:153-162`).
- Сценарий: выкладка в prod с выключенными флагами — billing событий `access.changed` не шлёт, все ученики `free`.
  При 80 % потолка всем — резервная модель, при 90 % — `paid_only`: каждый вызов ИИ любого ученика → `unavailable:
  degraded` (уроки стартуют `full` и деградируют на первом вызове; коуч урока вдвоём тоже). В спринте 7 ИИ работал до
  100 %. Решение В14 рассчитано на наличие подписчиков; AGENT_BRIEF требует при `BILLING_ENFORCED=false` поведения
  спринта 7.
- Предложение: до включения пэйвола — `paid_only_at_percent = 100` миграцией (или `paid_only` без подписчиков
  равен `economy`), включать порог вместе с `BILLING_ENFORCED`; пункт в чек-лист включения DEPLOYMENT §12.

**🟡 6. Payme: «выключено» отвечает -32504 и по уже созданным транзакциям.** ✅
- Где: `providers/payme.py:363-364` — проверка `enabled()` до разбора метода; Click и Uzum уже созданные транзакции
  обрабатывают и при выключенной оплате (`click.py:13-14`, `uzum.py:245`).
- Сценарий: `PAYMENTS_ENABLED=false` или `PAYME_ENABLED=false` (аварийное выключение продаж) при живых транзакциях
  Payme: `PerformTransaction` → -32504 (деньги покупателя вернёт таймаут Payme), а `CancelTransaction` state 2 после
  возврата в кабинете Payme Business → -32504 → возврат у нас не завершается, период остаётся активным, хотя деньги
  возвращены; `SetFiscalData` → -32504 — чек не сохраняется. §1.6 формально так и требует, но правило расходится с Click
  и Uzum и с runbook «выключение продаж».
- Предложение: -32504 по флагам — только `CheckPerformTransaction` и `CreateTransaction` новой транзакции; Perform,
  Cancel, CheckTransaction, GetStatement, SetFiscalData — обрабатывать (Basic и IP — как сейчас). Поправить §1.6.

**🟡 7. Планировщик billing выключен.** ✅
- Где: `infra/n8n/workflows/billing-tick.json:4`, `billing-reconcile.json:4` — `"active": false` (§16: «включение —
  вместе с выкладкой billing»).
- Сценарий: без tick не истекают удержания (80 ч) и заявки (72 ч), не заканчиваются подписки Stars без продления, нет
  `subscription.expiring`, повторов фискализации Click, сверки и **повтора начальной загрузки проекции `learners`**:
  она запускается один раз при старте (`bootstrap.on_start`); если identity-consent в этот момент перезапускается
  (выкладка вместе), проекция пуста до ручного `projections/bootstrap` → на сайте все `payer_required`, подростки с
  согласием в Mini App — `GUARDIAN_CONSENT_REQUIRED`, `access.changed` не доходит детским профилям.
- Предложение: включить оба потока в той же выкладке, что и billing (флаги продаж при этом выключены — tick безопасен),
  проверка в `infra/n8n/test_workflows.py`; пункт DEPLOYMENT §12.

## 🟢 Мелочи

| № | Находка | Исполнитель |
|---|---|---|
| 8 | `python -m tilhero_botgw.setup` по умолчанию сбрасывает ожидающие обновления (`setup.py:31, 86`) — вместе с необработанными `successful_payment`. В runbook — предупреждение или `drop_pending_updates=False` по умолчанию | G |
| 9 | gamification: возврат пакета тилов, который не начислялся (Stars с несоответствием — заказ `paid` без `order.paid`), — `TransientError` около суток и DLQ (`til_packs.py:161`); подтверждать `not_credited` / `tils_spent` | C |
| 10 | pre-checkout отказывает только `DELETION_REQUESTED` (`bot-gateway/stars.py:171`); аккаунт `DISABLED` (заблокирован сотрудником) платить может | G |
| 11 | `POST …/trials:grant-all` выполняется в HTTP-запросе (`api/admin.py:402-420`, `account.grant_trials_all`) — на тысячах аккаунтов дольше таймаута admin-bff; повтор запускает второй проход (дублей нет благодаря `uq_period_trial`, но двойная нагрузка). Фоном с отметкой прогона | A |
| 12 | Сверка `stale_created`: выборка `state = 'created' LIMIT 500` без порядка и фильтра по возрасту (`reconciliation.py:76-78`) — при большом числе свежих попыток старые не попадают | A |
| 13 | `account.settle_event`: `assert row is not None` после блокировки (`account.py:360-361`) — гонка с сагой (удержания удалены) роняет обработчик до повтора; вернуть «не найдено» | A |
| 14 | Удержание, полученное уже после завершения занятия (`sessions._billed` при гонке, `rooms._keep_hold` после `finish`), живёт 80 ч и даёт пункт `hold_expired`; снимать сразу (расчёт с 0) | C |
| 15 | `stars_subscription_state` с `account_id = null` меняет статус без проверки плательщика (`payments.py:553`) — риск низкий (вебхук с секретом), но логичнее пункт сверки | A |
| 16 | Сага не удаляет ключи идемпотентности сотрудников с ответами, где есть `account_id` ученика (`saga.py:116` — только ключи ученика); живут до 30 дней | A |
| 17 | Колбэк Payme > 64 КиБ → 413 вместо HTTP 200 JSON-RPC (`api/callbacks.py:163-164`); payments-edge режет раньше — косметика | B |
| 18 | Откат каталога при существующем черновике: черновик остаётся с номером меньше активной версии (`catalog.py:536-562`) — сбивает с толку в истории версий | A |
| 19 | `periods_guard` без проверки `INSERT` (`0001_initial.py:726`): вставка периода в любом статусе не ограничена триггером (код вставляет только `scheduled`/`active`) | A |
| 20 | Живой прогон `caddy` для payments-edge на стенде пропущен (23 skipped) — убедиться, что в CI бинарь есть и тесты не пропускаются | B / I |

## Проверено без замечаний

- **Деньги — целые (ADR-0001).** Во всём billing нет `float`/`Decimal` для сумм; тийины `BIGINT`, Stars `INTEGER`,
  ровно одно поле заполнено (CHECK в `orders`, `provider_transactions`, `refunds`), `XTR ⇔ telegram_stars`,
  `telegram_stars ⇔ miniapp|renewal`. Click: `parse_sum_string` по `[0-9]{1,12}(\.[0-9]{1,2})?` без float, ссылка —
  `format_sum`; Payme/Uzum — целые тийины, JSON провайдера — `parse_float=str`. НДС «внутри цены» — целочисленно.
- **Сумма только из каталога.** `orders.create` берёт цену канала из активной версии (`channel_price`), снимок товара
  неизменяем (`orders_guard`); Payme/Click/Uzum и pre-checkout сверяют сумму с заказом; `createInvoiceLink` — сумма
  заказа, `subscription_period` 2592000 только для `stars_mode: subscription` и ≤ 10 000 (billing и bot-gateway).
- **Идемпотентность и гонки.** `UNIQUE (provider, provider_txn_id)`, `uq_txn_order_performed`; повторная проверка
  транзакции под блокировками «аккаунт → заказ»; Payme — одна транзакция в ожидании (`OrderBusy`); тесты гонок есть и
  зелёные (две Perform Payme, две попытки Click, 6 параллельных `successful_payment`, продление против tick, возврат
  против проведения, два удержания пула, два решения по заявке, удаление против заказа). Повтор события занятия —
  `settle` по статусу удержания; повтор обновления Telegram — отметка `update_id` только после 2xx billing
  (`webhook._payment_update`), параллельный дубль — 503.
- **Машины состояний.** Триггеры `txn_guard` (`[*] → created`, Stars `[*] → performed`), `orders_guard` (§1.4, в т. ч.
  `expired → paid|fulfilled`), `periods_guard` (§1.10), `ledger_guard` (только добавление; в саге — DELETE и
  `learner_id → NULL`), `catalog_guard`; роли `billing_owner` / `billing` — тест под ролями.
- **Реестр минут.** Итоги и запись — одна транзакция; CHECK `granted − spent − removed ≥ 0`, `held ≤ доступно`;
  списание `min(billable, удержание + доступно)`, перерасход — в итоге, ученику не выставляется; поздний расчёт по
  истёкшему удержанию — один раз (ключ пункта сверки); сверка `balance_drift` пересчитывает из реестра.
- **Payme.** Всегда HTTP 200; Basic (логин и пароль за постоянное время, пустой ключ не совпадает); IP по CIDR;
  таймаут 43 200 000 мс от `time` Payme (отмена reason 4, -31008) в Create и Perform; повтор Create/Perform/Cancel — тот
  же ответ; -31007 не возвращается; `SetFiscalData` PERFORM/CANCEL — разные записи; `message` RU/UZ/EN.
- **Click.** Подпись MD5 по полям «как пришли», `compare_digest`; `service_id`; -2 по строке суммы; `error < 0` →
  отмена и -9; повтор Complete → -4; повтор Prepare — тот же `merchant_prepare_id`; чужой `click_trans_id` → -8.
  Reversal — только «соединение не установлено» повторяется; окно возврата — текущий месяц по Ташкенту.
- **payments-edge и вход колбэков.** `X-Edge-Token` подставляется Caddy, входящий вырезается; billing без верного
  токена — 404, неотличимый от отсутствия маршрута (`secret_equals`); тело ≤ 64 КиБ; адрес клиента — второй справа в
  `X-Forwarded-For`; лимит `pay.callback_ip` с псевдонимом IP; `provider_calls` — только метаданные.
- **Stars, bot-gateway.** Pre-checkout в теле webhook: identity 2 с + billing 3 с (валидатор настроек ≤ 9 с), billing
  укладывается в 2,5 с, любая ошибка — `ok: false` с текстом RU/UZ без упоминания других способов оплаты; внутренний API
  Stars — только `iss=billing` и только на `INTERNAL_PORT`; `refundStarPayment` «уже возвращён» → `{ok, already}`;
  `/paysupport`, `/support`, `/terms` (оферта только на домене Mini App — валидатор `TERMS_URL`); тело billing без
  Telegram ID (`extra=forbid`), логи — `charge_ref`, логгеры httpx заглушены (токен в URL Bot API).
- **Возвраты и «четыре глаза».** Возврат: `billing.refund` + step-up, причина ≥ 10, один живой возврат на заказ
  (частичный UNIQUE + проверка под блокировками), пред-проверка тилов, Payme/Uzum — `awaiting_provider` и завершение по
  `CancelTransaction` state 2 / `reverse`. Корректировки: автор ≠ решающий (код и CHECK), step-up у заявки и решения,
  проверки при подаче и применении, `before/after`, аудит обоих, истечение 72 ч.
- **Права (0008).** Роль `finance` (без `subscriptions.override`), `support` + `billing.read` и `subscriptions.override`,
  `operations` — всё, `analyst`/`auditor` — `billing.read`; привилегированность по правам со step-up, сессии
  ставших привилегированными отзываются; откат симметричен.
- **Флаги.** `PAYMENTS_ENABLED` не задан → `false` в stage/prod (проверено запуском `Settings` с `ENV=prod`), `true` в
  dev/test; в stage/prod флаг провайдера без ключа и реквизитов — сервис не стартует; `setup.py` выставляет все флаги
  `false`, `BILLING_ENFORCED=false`; `STARS_ENABLED=false` — pre-checkout отказывает, платёж по одобренному счёту и
  продление принимаются.
- **`BILLING_ENFORCED=false` в lessons.** billing не вызывается (`_billable`, `_payer`), режим — как в спринте 7;
  ИИ-секунды и `billable_minutes` только пишутся в событие, без `billing_hold_id` billing ничего не списывает
  (оговорка по ai-gateway — п. 5).
- **Ключи JWT новых вызовов.** billing — в `JWT_ISSUERS`; `extend.py` раздаёт новый `INTERNAL_JWT_PUBLIC_KEYS` всем
  издателям (gamification, identity-consent, telegram-bot-gateway получают ключ billing; billing — все ключи); адреса:
  `BOTGW_URL` → внутренний порт 8108, `BILLING_URL` у bot-gateway, lessons, telegram-bff, admin-bff, n8n; разрешённые
  вызывающие: identity-consent `export/profiles` — gamification и billing, `telegram-users/{id}/account` — bot-gateway и
  telegram-bff, `accounts/{id}/telegram-user` — только bot-gateway; gamification `by-order` — только billing.
- **Начальная загрузка проекции `learners`.** Выгрузка `profiles` + `guardian_user_id`, «вставить, если нет; обновить,
  если новее», удалённые — после блокировки, одна загрузка за раз (сессионная блокировка), повтор с курсора (оговорка —
  п. 7). `learner_tiers` ai-gateway и `tier` user-admin начинают с нуля по новым событиям — загрузка не нужна (нет
  строки = `free`).
- **Сага.** Блокировка аккаунта и `SET LOCAL tilhero.deletion`; минуты, удержания, остатки, периоды, заявки,
  `learners` удаляются; заказы, транзакции, возвраты, подписки Stars, чеки — обезличены; Payme/Click по заказу,
  отменённому сагой, получают -31008 / -9; платёж Stars после удаления — `paid_after_deletion` (оговорки — п. 1а, 4).
- **Анти-стиринг на сервере.** Канал `miniapp` видит только заказы `miniapp|renewal`, цены и провайдер только Stars,
  подписку без источника и цены периодов сайта; валидатор каталога запрещает названия Payme/Click/Uzum и адрес сайта в
  названиях, описаниях и заголовке счёта, `offer.url` — не на домене сайта; шаблоны notifications для заказов `web`
  нейтральны (без суммы и способа), автотест каталога шаблонов есть; тексты бота — автотест
  `test_bot_texts_have_no_steering`; заметка «Что нового» s8 — только о Stars, детская версия без цен и призывов,
  создаётся черновиком (публикация — решение 20).
- **Секреты и PII.** Ключи провайдеров — `SecretStr`, ссылки `${{shared.*}}` только у billing; `BOT_TOKEN` — только у
  двух сервисов (тест `setup.py`); фильтр логов py-common дополнен (`key`, `sign_string`, `secret_key`, `code_verifier`,
  `id_token`, `client_secret`); `provider_meta` чистится от ключей вида секретов, карт и Telegram ID; события и пункты
  сверки — без Telegram ID и ПДн.

## Что подтвердить вне кода (⚠️)

- §14 S2 — приходит ли `pre_checkout_query` на продление и можно ли повторно оплатить ссылку подписки (влияет на п. 2).
- Поведение Telegram при постоянном 503 на платёжное обновление: сколько попыток и задерживает ли оно последующие
  обновления бота (влияет на тяжесть п. 1а и 1б) — проверить на тестовом боте.
- Живой прогон `caddy validate` и маршрутов payments-edge (на стенде бинаря нет).

## Исправления (28.11.2026, участок billing + Telegram Stars + Payme)

Поверх `650d787`, без коммита. Решения координатора — в постановке; миграция 0001 исправлена на месте (в prod её не
было). Деньги — целые; секреты, Telegram ID и charge id в логи не пишутся (в логах — коды и `charge_ref`). Вне участка
(другие исполнители): 🟡5 (ai-gateway), 🟡7 (n8n), 🟢9 и 🟢14 (gamification, lessons), 🟢20 (CI). Тесты новых пунктов —
`services/billing/tests/test_review_s8_fixes.py` (далее — `fixes`), остальные указаны полностью.

| № | Что сделано | Тест |
|---|---|---|
| 🔴1 (общее) | **Каждый** платёж Stars — проведённая транзакция и возврат сотрудником. Платёж, который нельзя выдать, пишется на **служебный заказ** `orders.purpose = 'unmatched'` (`paid`, `account_id` — фактический плательщик, `ref_order_id` — заказ из payload, снимок — из него; ученику не показывается) + пункт сверки; возврат — обычный `POST …/orders/{id}/refunds` (refundStarPayment через адаптер — фактическому плательщику). `orders_guard`: служебный заказ вставляется сразу `paid`, `purpose`/`ref_order_id` неизменны; CHECK — только Stars, только `paid`/`refunded`. Блокировка по charge id (`lock_charge`) — раньше «аккаунт → заказ»: параллельные доставки пишутся один раз. Адаптер Stars отвечает 2xx на все несоответствия (`{ok, reconciliation: <вид>}`), 409 на платёжные обновления больше нет; bot-gateway отвечает Telegram 503 только при временном сбое (сеть, 5xx, 401/403/404/408/425/429), прочие 4xx — лог и подтверждение | `fixes::test_every_stars_charge_is_a_refundable_record`, `::test_parallel_deliveries_of_one_unmatched_charge_record_once`, `::test_parallel_charges_for_one_order_one_delivery_rest_refundable`; `test_payments.py::test_stars_mismatches_are_recorded_not_rejected`, `::test_stars_til_pack_paid_then_credited`; `test_schema.py::test_orders_guard_unmatched_service_orders`; `stars/test_stars_core_integration.py::test_one_time_stars_purchase_through_core`; bot-gateway `test_botgw_stars_webhook.py::test_billing_permanent_rejection_is_acknowledged`, `::test_billing_transient_4xx_is_not_retried_but_not_marked` |
| 🔴1а | Сага детского профиля: `pending`-заказы с получателем-ребёнком → `cancelled`, `created`-транзакции их и истёкших заказов → `cancelled (order_closed)`. `deliver` без `assert`: плательщик/получатель удалён — заказ `paid` без выдачи, пункт `paid_after_deletion`, возврат по заказу. `_payable` (pre-checkout, Payme/Click/Uzum) — получатель удалён → `OrderClosed`. Платёж Stars по такому заказу — служебный заказ на родителя (`paid_after_deletion`, `reason beneficiary_deleted`), через настоящий адаптер — 200 вместо 500 | `fixes::test_child_deleted_with_open_order_payment_recorded_and_refundable`, `::test_deliver_without_beneficiary_marks_paid_without_assert` |
| 🔴1б | Второй платёж по оплаченному заказу, продление без подписки, платёж по неизвестному заказу (и отменённому/возвращённому заказу, чужой плательщик, сумма) — служебный заказ с транзакцией и пунктом; возврат сотрудником проходит. `refunded_payment` по такой транзакции — 2xx, возврат `initiated_by provider` + `refund_without_request`; по **неизвестному** charge — пункт `refund_without_request` и 200 `{ok, matched: false}` (раньше 409 и бесконечный повтор); платёж с этим charge, пришедший позже, сразу оформляется возвращённым | `fixes::test_every_stars_charge_is_a_refundable_record`, `::test_telegram_refund_of_unmatched_payment_is_recorded`, `::test_refund_before_payment_recorded_then_applied`; `stars/test_stars_api.py::test_refund_received` |
| 🔴1в | Первый платёж подписки с несоответствием (чужой плательщик, сумма, дубль) — строка `stars_subscriptions` с `purpose = 'unmatched'` (account — фактический плательщик; не «живая»: `uq_stars_sub_live` и `live_stars` — только `sale`) и сразу `edit … is_canceled=true` фоном после фиксации (`stars_tasks.kick`); сбой — задача с повтором tick'ом и пункт `stars_subscription_desync` сразу. Продления и обновления ищутся по `stars_subscriptions.invoice_payload` и плательщику (несколько у одного — по `subscription_expiration_date`): продление такой подписки — служебный заказ `renewal`, без выдачи, возвратно, отмена — ещё раз; `subscription active` по ней — снова отмена. Владелец заказа после чужой оплаты может оплатить свой заказ | `fixes::test_first_subscription_payment_mismatch_records_and_cancels_autorenew[payer_mismatch\|amount\|duplicate]`, `::test_owner_still_buys_after_stranger_paid_his_subscription_link`, `::test_unmatched_subscription_cancel_retried_by_tick` |
| 🟡2 | Откат: pre-checkout по payload оплаченного заказа (в т. ч. первого заказа подписки) — `already_paid` (флаги проверяются первыми — `payments_disabled`). §14 S2 — проверка владельцем в тестовой среде (чек-лист S2) | `test_ops.py::test_stars_renewal_pre_checkout_and_auto_renew`, `fixes::test_pre_checkout_for_paid_subscription_link_is_already_paid` |
| 🟡3 | Возврат подписки Stars: сбой отмены автопродления — задача `stars_subscription_tasks` (reason refund, повтор tick'ом с паузой 5 → 60 мин) и пункт `stars_subscription_desync` сразу; успех закрывает задачу и разбирает пункт. Продление возвращённой подписки — служебный заказ без выдачи и без смены статуса (пункт `stars_subscription_desync`, `renewal_after_refund`), снова отмена автопродления; `subscription active` по возвращённой — тоже | `fixes::test_subscription_refund_cancel_failure_is_retried_and_renewal_after_refund_not_delivered`; `test_refunds.py::test_stars_refund_completes_and_cancels_subscription` |
| 🟡4 | Сага: отмена подписки Stars не удалась — данные удаляются, **ACK billing не отправляется**; задача (reason deletion, `account_id` удаляемого) повторяется tick'ом; после `STARS_CANCEL_ATTEMPTS` (6, ≈ 2 ч 15 мин — раньше порога «зависло» identity-consent 24 ч) или при постоянной ошибке (`TELEGRAM_ERROR`, `STARS_PAYER_UNKNOWN`) — пункт сверки; ACK — после успешной отмены или решения сотрудника (разбор пункта). Сага ждёт и живые задачи отмены по подпискам аккаунта (возврат, несоответствие); повтор события до этого ACK не шлёт. bot-gateway: отмена и возврат для аккаунта в `DELETION_REQUESTED` работают (статус не проверяется; identity-consent отдаёт Telegram ID до ACK billing) — покрыто тестом | `fixes::test_deletion_ack_waits_for_stars_cancel_retries`, `::test_deletion_ack_after_staff_decision_on_permanent_cancel_error`, `::test_deletion_waits_for_pending_unmatched_cancel_too`; `test_ops.py::test_deletion_saga_anonymizes_and_cancels_stars_first`; bot-gateway `test_botgw_stars_internal.py::test_edit_subscription_for_account_being_deleted` |
| 🟡6 | Payme: -32504 по флагам — только `CheckPerformTransaction` и `CreateTransaction` новой транзакции (ядро — `PaymentsDisabled`); Perform, Cancel (возврат из кабинета), CheckTransaction, GetStatement, SetFiscalData, повтор Create обрабатываются. §1.6 поправлен | `providers/test_payme.py::test_disabled_rejects_only_new_transactions[payments_enabled\|payme_enabled]`, `providers/test_core_integration.py::test_payme_sales_off_keeps_started_transactions_through_core` |
| 🟢8 | `setup`: `drop_pending_updates=False` по умолчанию (`plan`, `run_setup`, CLI); сброс — только `--drop-pending-updates` с предупреждением; README — предупреждение о потере необработанных `successful_payment` | bot-gateway `test_botgw_setup.py::test_setup_configures_bot` (поле `drop_pending_updates: False`), `::test_main_drops_pending_updates_only_on_explicit_flag`, `::test_main_exit_codes` |
| 🟢10 | pre-checkout: аккаунт `DISABLED` — отказ без billing, текст `account_disabled` RU/UZ (без других способов оплаты); платёж по одобренному счёту уходит в billing | bot-gateway `test_botgw_stars_webhook.py::test_pre_checkout_disabled_account_is_refused` (+ `test_bot_texts_have_no_steering`) |
| 🟢11 | `trials:grant-all` — фоном: таблица `bulk_runs` (курсор, счётчики, `worker_id`, отметка жизни), ответ 200 `{granted, skipped, status, …}` ждёт до `TRIALS_GRANT_WAIT_SECONDS` (10 с); повтор (в т. ч. параллельный) — текущий прогресс, второй проход не запускается; завершён — тот же итог; оборванный (нет отметки > `TRIALS_GRANT_STALE_MINUTES`) или упавший — продолжается с курсора. Аудит: `billing.trials_granted` (сотрудник, при запуске) + `billing.trials_grant_completed` (итог) | `fixes::test_trials_grant_all_runs_in_background_once`, `::test_trials_grant_all_stale_run_resumes_from_cursor`; `test_adjustments.py` (повтор с ключом) |
| 🟢12 | Сверка `stale_created`: только старше порога провайдера (Payme 12 ч 15 мин, иначе `STALE_CLICK_MINUTES`), `ORDER BY created_at`, без уже заведённого пункта; `paid_not_fulfilled` — так же, без служебных заказов и заказов удалённого получателя | `fixes::test_stale_created_oldest_first_and_only_old`, `::test_deliver_without_beneficiary_marks_paid_without_assert` |
| 🟢13 | `settle_event`: удержание исчезло, пока ждали блокировку (сага) — «не найдено», без `assert` | `fixes::test_settle_event_after_hold_removed_while_waiting_for_lock` (гонка) |
| 🟢15 | `stars_subscription_state` с `account_id = null` (или чужим) — пункт `stars_subscription_desync` (`payer_unknown` / `payer_mismatch`), статус не меняется; совпадающее с известным — без пункта | `test_payments.py::test_stars_subscription_first_payment_renewal_and_state` |
| 🟢16 | Сага (аккаунт и детский профиль) удаляет сохранённые ответы команд сотрудников (Idempotency-Key), где есть id ученика | `fixes::test_deletion_removes_staff_idempotent_responses_with_learner_id` |
| 🟢17 | Колбэк Payme > 64 КиБ — HTTP 200, JSON-RPC -32600, `id: null` (тело не разбирается); Click и Uzum — 413 как раньше | `providers/test_callbacks.py::test_body_over_64_kib_payme_json_rpc_others_413` |
| 🟢18 | Откат каталога при черновике: активная получает номер черновика, черновик (содержимое, автор, `updated_at` для If-Match) — следующий номер | `fixes::test_rollback_with_existing_draft_keeps_draft_after_active`; `test_catalog.py::test_versions_draft_validate_activate_rollback` |
| 🟢19 | `periods_guard` — `BEFORE INSERT OR UPDATE OR DELETE`: вставка только `scheduled`/`active` без `closed_at`/`close_reason` | `test_schema.py::test_periods_guard_checks_insert` |

**Схема (миграция 0001 на месте):** `orders.purpose`, `orders.ref_order_id` (+ 3 CHECK, `orders_guard`);
`stars_subscriptions.purpose`, `stars_subscriptions.invoice_payload` (+ индекс; `uq_stars_sub_live` — только `sale`);
новые `stars_subscription_tasks` (отложенная отмена автопродления) и `bulk_runs` (фоновые массовые операции);
`periods_guard` проверяет INSERT. Модели — зеркало (`schema_drift` чист). Настройки: `STARS_CANCEL_ATTEMPTS` (6),
`STARS_CANCEL_RETRY_MINUTES` (5), `STARS_CANCEL_RETRY_MAX_MINUTES` (60), `TRIALS_GRANT_WAIT_SECONDS` (10),
`TRIALS_GRANT_STALE_MINUTES` (10). tick — шаг `stars_cancel {done, postponed}`.

**Для интеграции (другие исполнители):**
- admin-bff / admin-web: служебные заказы видны в «Заказы и платежи» обычными заказами Stars (`paid`, возврат —
  тем же маршрутом); billing отдаёт сверх admin.ts `purpose` и `ref_order_id` в строке и карточке заказа (admin-bff их
  пока отбрасывает — стоит показать «Платёж без заказа» и ссылку на исходный заказ). `trials:grant-all` отвечает 200
  `{granted, skipped}` + `status: running | completed | failed`, `started_at`, `updated_at`, `finished_at`,
  `requested_by`, `reason`: при `running` счётчики — промежуточные, повтор команды показывает прогресс. Разбор пункта
  `stars_task:*` закрывает задачу отмены (в аудите `after.stars_task_closed: true`).
- gamification (🟢9, исполнитель C): `billing.order.refunded.v1` приходит и по служебным заказам `til_pack` (тилы не
  начислялись, `order.paid` не было) — нужен ответ `not_credited`, а не `TransientError`.
- identity-consent: ACK billing может прийти через часы (до решения сотрудника) — заявка будет помечена «зависла»
  через 24 ч, это ожидаемо; Telegram ID снимается только после ACK — на нём держится повтор отмены.

**Дополнение — финальный e2e (scenario_money, шаг M16):**

| № | Что сделано | Тест |
|---|---|---|
| 🔴 M16 | Запланированный период нельзя было отозвать: CHECK `ck_periods_scheduled` `(status = 'scheduled') = (starts_at IS NULL)` запрещал `revoked` без дат, хотя по §1.10 `scheduled → revoked` разрешён (`periods_guard`, `periods.revoke`). Возврат заказа «после текущего» (Payme CancelTransaction reason 5 → -32400, возврат завис в `awaiting_provider`, период оставался `scheduled`), отзыв корректировкой — падали. CHECK по машине состояний: `CASE status WHEN 'scheduled' THEN starts_at IS NULL WHEN 'revoked' THEN true ELSE starts_at IS NOT NULL END` (у `revoked` даты — как до отзыва: из `scheduled` — нет, из `active` — есть); `periods_guard`: `scheduled → revoked` — только без дат. Миграция 0001 — на месте | `fixes::test_refund_after_current_order_payme_revokes_scheduled_period`, `::…_click_…`, `::…_stars_…`, `::test_staff_revokes_scheduled_period_by_adjustment`; `test_schema.py::test_periods_and_ledger_guards` |
| 🟢 | Служебный заказ (`purpose unmatched`): `beneficiary_id` = фактический плательщик (как `account_id`): выдачи не было, деньги и возврат — его, тилы нигде не начислялись. `billing.order.refunded.v1` пакета тилов несёт `beneficiary_user_id` — gamification подтверждает `not_credited`, а не пропускает событие как обезличенное. Плательщик неизвестен или удалён — оба поля NULL (обезличен) | `fixes::test_unmatched_til_refund_event_carries_payer_as_beneficiary`, `::test_every_stars_charge_is_a_refundable_record`, `::test_child_deleted_with_open_order_payment_recorded_and_refundable` |
| 🟢 | `services/billing/README.md`: n8n `billing-tick` / `billing-reconcile` включены и запускаются при `BILLING_URL` у n8n | — |

**Прогоны после исправлений:** billing — 478 passed, 23 skipped (живой `caddy` нет на стенде); telegram-bot-gateway —
174 passed; ruff (billing, bot-gateway) и mypy (`services/billing/src`, `apps/telegram-bot-gateway/src`) — чисто.

## Повторное ревью (28.11.2026)

Независимая проверка исправлений по пунктам 1–20 и всего нового кода (рабочее дерево, без коммита). Ничего не
исправлялось. Два временных теста — `services/billing/tests/test_tmp_rereview_s8.py` (неизвестный плательщик подписки,
возврат его платежа, `trials:grant-all` до активации каталога) и `services/gamification/tests/test_tmp_rereview_s8.py`
(миграция 0004 вниз и вверх с данными) — удалены вместе с `__pycache__`, `git status` от них чист.

**Вердикт: СОГЛАСОВАТЬ — 🔴 нет.** Блокер 1 закрыт полностью (1а, 1б, 1в): каждый платёж Stars теперь — проведённая
транзакция на заказе (обычном или служебном `purpose = 'unmatched'`) и пункт сверки, возврат — обычным маршрутом
сотрудника; 500 и бесконечной повторной доставки больше нет. Пункты 2–10, 12–20 закрыты; 11 — частично: фоновый
прогон работает, но появился новый дефект 🟡 Н1 — `trials:grant-all`, нажатый до активации каталога, навсегда
«завершён» с нулём выдач. Н1 не касается денег и не блокирует выкладку при выключенных флагах, но его нужно исправить
до первого использования команды (её включают вместе с пэйволом). Остальное новое — 🟢 Н2–Н6.

### Прогоны

| Набор | Результат |
|---|---|
| billing | 473 passed, 23 skipped (живая часть payments-edge без `caddy`); `test_payments_edge.py` с `CADDY_BIN` (caddy 2.10.2, локально) — 25 passed |
| telegram-bot-gateway / gamification / lessons | 174 / 135 / 172 passed; в lessons при полном прогоне под нагрузкой один раз упал `test_ls_review_fixes.py::test_summary_aux_calls_are_bounded` (замер времени), отдельно проходит — нестабильный тест, к исправлениям не относится |
| ai-gateway / support / learning-plan / memory / social | 514 / 58 / 208 / 165 / 130 passed |
| infra/railway / infra/n8n / infra/scripts | 23 / 17 / 4 passed |
| ruff (billing, bot-gateway, gamification, lessons, ai-gateway, support); mypy billing (44 файла), bot-gateway (15), gamification (42), lessons (33), ai-gateway (41) | чисто |
| Временный тест billing | неизвестный плательщик → служебный заказ и пункты записаны, возврат — 409 `STARS_PAYER_UNKNOWN` (Н3); `trials:grant-all` до активации каталога → `completed`, 0 выдач, повтор после активации — снова 0 (Н1) |
| Временный тест gamification | 0004: CHECK держит NULL только у `not_credited`; вниз до 0003 — строки `not_credited` удалены, `credited` сохранены; снова вверх — без ошибок |

### Статус пунктов 1–20

| № | Статус | Доказательство |
|---|---|---|
| 🔴1 (общее) | закрыт | `payments.paid` (`payments.py:414-453`): `lock_charge` (`common.py:193`, до «аккаунт → заказ») — повторы одного charge по очереди; `_first_mismatch` (`:470-482`) → `_unmatched` (`:529-578`) — служебный заказ `paid` с транзакцией `performed` и пунктом сверки. Схема: `ck_orders_purpose`, `ck_orders_unmatched` (только `telegram_stars`, только `paid`/`refunded`), `ck_orders_ref` (`0001_initial.py:190-193`); `orders_guard` вставляет служебный заказ только `paid`, `purpose`/`ref_order_id` неизменны. Адаптер отвечает 200 `{ok, reconciliation}` на все несоответствия; возврат сотрудником по служебному заказу проходит (`fixes::test_every_stars_charge_is_a_refundable_record` и параллельные варианты — зелёные). Остаток — Н3 |
| 🔴1а | закрыт | `deliver` (`payments.py:176-188`) без `assert`: удалён плательщик или получатель — `paid` без выдачи и пункт `paid_after_deletion`; сага ребёнка отменяет `pending`-заказы и `created`-транзакции; `_payable` — получатель удалён → `OrderClosed` (pre-checkout, Payme/Click/Uzum) |
| 🔴1б | закрыт | второй платёж, продление без подписки, неизвестный/отменённый заказ, чужой плательщик, сумма — служебный заказ; `refunded` по неизвестному charge — пункт `refund_without_request` и 200 `{ok, matched: false}` (`telegram_stars.py:460, 473`), платёж с этим charge позже — сразу возвращённым (`_early_refund`, `payments.py:592`) |
| 🔴1в | закрыт | несоответствующий первый платёж подписки — `stars_subscriptions.purpose = 'unmatched'` (вне `uq_stars_sub_live`), отмена автопродления фоном после фиксации, сбой — задача + пункт `stars_subscription_desync`; продление ищется по `invoice_payload` и плательщику (`pick_subscription`, `:136-150`), продление такой подписки — служебный заказ без выдачи. Владелец заказа после чужой оплаты по-прежнему проходит pre-checkout (проверено временным тестом) |
| 🟡2 | закрыт | `check` (`payments.py:339-351`): сначала флаги (`PaymentsDisabled`), затем оплаченный заказ — `already_paid`, особого случая «продление» больше нет. ⚠️ S2 остаётся: если Telegram присылает pre-checkout и на продления, они будут отвергнуты — проверить до `STARS_ENABLED=true` |
| 🟡3 | закрыт | `refunds.py:318` — сбой отмены → `stars_tasks.schedule(reason="refund")` + пункт сразу; `complete` меняет статус только у подписок `sale`; продление возвращённой — служебный заказ `renewal_after_refund` (`payments.py:624`) и повторная отмена |
| 🟡4 | закрыт | `saga.py:92-95`: есть живые задачи отмены (`attach_deletion`) — ACK не отправляется; ACK — в `stars_tasks._ack` после последней закрытой задачи (успех или разбор пункта сотрудником, `on_item_resolved`); постоянные коды (`PERMANENT`, `stars_tasks.py:53`) и исчерпание `STARS_CANCEL_ATTEMPTS` — пункт сверки. identity-consent держит Telegram ID и повторяет запрос удаления до всех ACK; bot-gateway отменяет подписку аккаунта в `DELETION_REQUESTED` |
| 🟡5 | закрыт | ai-gateway `auto_level(..., paywall=)` (`degradation.py:116-124`): без пэйвола `paid_only` не наступает, `economy` до 100 %, затем `off`; `PAYWALL_ENABLED=false` по умолчанию, все вызовы передают флаг; `infra/railway/setup.py:156, 300` — переменная заведена. Связка с `BILLING_ENFORCED` — Н4 |
| 🟡6 | закрыт | `payme.py:373` — до разбора метода только авторизация; -32504 — из ядра (`PaymentsDisabled`) только в `check` и `create` новой транзакции (`payments.py:344, 359`); Perform, Cancel, CheckTransaction, GetStatement, SetFiscalData и повтор Create обрабатываются |
| 🟡7 | закрыт | `infra/n8n/workflows/billing-tick.json`, `billing-reconcile.json` — `"active": true`; тесты infra/n8n зелёные |
| 🟢8 | закрыт | `setup.py`: `drop_pending_updates=False` по умолчанию, сброс только флагом с предупреждением |
| 🟢9 | закрыт | миграция 0004 и `til_packs.py:173-176` — запись-надгробие `not_credited`, повтор события идемпотентен, `TransientError` нет; вниз/вверх с данными — временный тест |
| 🟢10 | закрыт | `bot-gateway/stars.py:181` — `DISABLED` получает отказ `account_disabled` без вызова billing; тексты RU/UZ без иных способов оплаты |
| 🟢11 | **частично** | фоновый прогон `bulk_runs`, повтор — прогресс, оборванный продолжается с курсора — работает; но прогон без активного каталога навсегда `completed` — Н1 |
| 🟢12 | закрыт | `stale_created` — порог провайдера, `ORDER BY created_at`, без уже заведённых пунктов |
| 🟢13 | закрыт | `settle_event` — «не найдено» вместо `assert` |
| 🟢14 | закрыт | lessons `machine.release_late_hold` (`machine.py:177`), `pair.release_late_hold` (`pair.py:583`), `rooms._keep_hold` → bool, `sessions._finished_meanwhile`: позднее удержание снимается сразу. Повтор `lesson.session.completed.v1` для `cancelled`/`failed` — потребители без побочных эффектов (см. ниже) |
| 🟢15 | закрыт | `stars_subscription_state` (`payments.py:713`): плательщик неизвестен или чужой — пункт, статус не меняется |
| 🟢16 | закрыт | сага удаляет ответы идемпотентности сотрудников, содержащие id ученика |
| 🟢17 | закрыт | Payme > 64 КиБ — HTTP 200, -32600, `id: null` |
| 🟢18 | закрыт | откат каталога при черновике — черновик получает следующий номер |
| 🟢19 | закрыт | `periods_guard` — `BEFORE INSERT OR UPDATE OR DELETE` (`0001_initial.py:813`), вставка только `scheduled`/`active` |
| 🟢20 | закрыт | `.github/workflows/ci.yml` — Caddy 2.10.2 с проверкой SHA-512 → `CADDY_BIN`; локальный живой прогон payments-edge — 25 passed |

### Новые находки

**🟡 Н1. `trials:grant-all` до активации каталога — прогон навсегда «завершён», пробный никому не выдан.** ✅ (временный тест)
- Где: `services/billing/src/tilhero_billing/domain/account.py:286-290` (`cat is None` → `status = "completed"`,
  `error = "CATALOG_NOT_ACTIVE"`), `:242` (`start_trials_grant`: `completed` → `return run, None`, новый проход не
  запускается), `:220-224` (`trials_run_view` не отдаёт `error`), `api/admin.py:404-429`. Прогон один на всю систему
  (`bulk_runs.name = 'trials_grant_all'`).
- Сценарий: при включении пэйвола сотрудник жмёт «Выдать пробный всем» раньше, чем активирует каталог (или каталог
  откатили). Ответ — 200 `{granted: 0, skipped: 0, status: "completed"}`, ошибка не видна, аудит
  `billing.trials_grant_completed` — тоже с нулями. После активации каталога повтор возвращает тот же `completed`, и
  выдать пробный штатно уже нельзя — только правкой БД. До исправления синхронная команда отвечала бы ошибкой, и её
  можно было повторить. Ученики, которым обещан пробный при включении пэйвола, остаются без доступа.
- Предложение: проверять активный каталог в `start_trials_grant` до вставки прогона (409 `CATALOG_NOT_ACTIVE`, прогон
  не создаётся) или завершать такой прогон `failed` (его повтор продолжает с курсора); отдавать `error` в ответе и
  аудите; тест «нажали до активации → активировали → повтор выдаёт».

**🟢 Н2. bot-gateway подтверждает Telegram любой «непостоянный по списку» 4xx billing.** `bot-gateway/stars.py:127,
284-288`: 400/409/422 → `return True`, лог без Telegram ID. Billing на все несоответствия теперь отвечает 2xx, поэтому
4xx возможен только при ошибке контракта (например, при выкладке bot-gateway с новым полем раньше billing — модели с
`extra="forbid"` дают 422). Тогда `successful_payment` теряется для billing, и его увидит только суточная сверка выписки
(`stars_unmatched` со стороны Telegram), а у такого пункта нет заказа, а значит, и маршрута возврата. Предложение: для
`payment` считать 400/422 временными (503, Telegram повторит) или дать сверке выписки создавать служебный заказ для
`stars_unmatched`; в runbook выкладки — сначала billing, потом bot-gateway.

**🟢 Н3. Служебный заказ неизвестного плательщика нельзя вернуть и нельзя отменить его автопродление.** Временный тест:
первый платёж подписки с `account_id = null` → служебный заказ, пункты `payer_mismatch` и `stars_subscription_desync`
(`cancel_impossible_payer_unknown`); продление → снова служебный заказ; возврат сотрудником → 409
`STARS_PAYER_UNKNOWN`. Так задумано: Telegram ID не хранится, а возврат и отмена идут через identity-consent по
`account_id`. Случай редкий: pre-checkout с неизвестным плательщиком billing отвергает, так что это гонка удаления
аккаунта между pre-checkout и платежом или продление без pre-checkout. Предложение: раздел runbook «возврат и отмена
вручную через Bot API по charge id» (Telegram ID взять из `getStarTransactions`), разбор пункта — с заметкой.

**🟢 Н4. `PAYWALL_ENABLED` (ai-gateway) и `BILLING_ENFORCED` (lessons) — два независимых флага одного решения.**
Защиты от расхождения нет. `PAYWALL_ENABLED=true` при `BILLING_ENFORCED=false` возвращает 🟡5: `paid_only` с 90 % при
нуле подписчиков, ИИ выключен всем. Обратная комбинация лишает платящих ИИ на 100 % бюджета наравне со всеми.
Предложение: в `infra/railway/setup.py` (или проверке при старте) требовать одинаковые значения, в runbook включения
пэйвола переключать оба флага одним шагом.

**🟢 Н5. Отчёты Stars считают служебные заказы продажами.** `reports.py`: выручка, `orders_paid` и `by_product` по
Stars включают `purpose = 'unmatched'`, и деньги, подлежащие возврату, выглядят как продажи продукта. Предложение:
отдельная строка «платежи без заказа» или фильтр `purpose = 'sale'` с отдельным итогом служебных.

**🟢 Н6. Устаревший docstring `providers/telegram_stars._payment`** («любая ошибка — не 2xx»): теперь несоответствия
отвечают 2xx. Поправить, чтобы следующий исполнитель не вернул 409.

Вне области (admin-bff): `purpose` и `ref_order_id` отбрасываются, и сотрудник видит служебный заказ как обычный
оплаченный заказ Stars. Стоит показать «Платёж без заказа» и ссылку на исходный заказ (уже записано исполнителями в
«Для интеграции»).

### Проверено без замечаний (новое)

- **Служебные заказы и их возврат.** Ученик их не видит (`orders.py:305` и выдача заказа — только `purpose = 'sale'`);
  поиск заказа по payload (`_find`) — только `sale`, поэтому повторная оплата ссылки не «попадает» в служебный заказ;
  `ref_order_id` ставится только на `sale` (`payments.py:551`); возврат — тем же `POST …/orders/{id}/refunds`,
  `refundStarPayment` — фактическому плательщику (`account_id` служебного заказа); суммы — целые Stars, снимок цены
  берётся из исходного заказа. Параллельная доставка одного charge пишется один раз (тест исполнителей и `lock_charge`).
- **`stars_subscription_tasks`.** Одна живая задача на подписку (`pending_for`), пауза 5 → 60 мин (`backoff`), запуск
  фоном после фиксации (`kick`), шаг tick `stars_cancel`, `drain`/`on_shutdown`; успех закрывает задачу и разбирает
  пункт, разбор пункта сотрудником закрывает задачу (`on_item_resolved`, в аудите `stars_task_closed`).
- **Сага удаления.** Нет ACK, пока по подпискам аккаунта есть живые задачи отмены (в том числе возврат и несоответствие);
  повтор события ACK не шлёт; сага ребёнка отменяет открытые заказы и `created`-транзакции; ответы идемпотентности
  сотрудников с id ученика удаляются.
- **Коды `api/stars.py` и bot-gateway.** 503 — только `BILLING_NOT_READY` и тайм-аут pre-checkout; несоответствия — 200
  с видом сверки; неизвестный возврат — 200 `{matched: false}`. bot-gateway не отмечает `update_id` при сети, 5xx,
  тайм-ауте, 401/403/404/408/425/429 и недоступности identity-consent (Telegram повторит); логи — без Telegram ID и
  charge id (`charge_ref`).
- **Payme при выключенной оплате** — см. 🟡6; колбэк > 64 КиБ — корректный JSON-RPC.
- **ai-gateway `PAYWALL_ENABLED`.** По умолчанию `false`, флаг передаётся во все вызовы `degradation.sync`/`view` (invoke,
  speech, transcribe, internal, админка затрат); ручной режим и аварийное отключение не зависят от флага.
- **gamification 0004 `not_credited`.** CHECK согласован с моделью; вниз и вверх с данными проходит (временный тест);
  возврат неначисленного пакета — надгробие, повтор и позднее `order.paid` после надгробия тилы не начисляют.
- **lessons — снятие поздних удержаний.** Повтор `lesson.session.completed.v1` для `cancelled`/`failed` безопасен:
  learning-plan игнорирует статус не `completed`, memory (`on_lesson_completed`) и social (рефералы) обрабатывают только
  `completed`, gamification `earning.on_lesson` для не-`completed` только обновляет запись сессии (upsert, без тилов),
  ai-gateway `unit_costs` — `on_conflict_do_nothing`, gamification `PairAward` и notifications `pair_stopped` —
  дедупликация по (комната, пользователь).
- **support `SUBSCRIPTION_PAYMENT`.** Категория доступна (`constants.py:22`), шаблон `tpl_payment_check`
  (`reply_templates.py:110`) — без ссылок на иные способы оплаты (анти-стиринг).
- **Миграции на месте.** billing 0001: `test_schema.py::test_migration_down_and_up` (вверх → вниз → вверх) и сверка
  моделей с миграцией — зелёные; downgrade удаляет `bulk_runs` и `stars_subscription_tasks`. gamification
  0004 — временный тест (см. выше).

### Что подтвердить вне кода (⚠️)

- §14 S2: приходит ли `pre_checkout_query` на продление подписки. Если приходит, `already_paid` из 🟡2 откажет в
  продлении. Проверить на тестовом боте до `STARS_ENABLED=true`.
- Поведение Telegram при 503 на платёжное обновление (число попыток, задержка остальных обновлений) теперь касается
  только временных сбоев, но в runbook его стоит зафиксировать.
- Порядок выкладки billing → bot-gateway (Н2) и одновременное переключение `PAYWALL_ENABLED` с `BILLING_ENFORCED` (Н4).

### Исправления повторного ревью (29.11.2026, billing)

| № | Что сделано | Тест (`services/billing/tests/test_review_s8_fixes.py`) |
|---|---|---|
| 🟡 Н1 | `trials:grant-all` без активного каталога — 409 `CATALOG_NOT_ACTIVE` и аудит `billing.trials_grant_rejected`, прогон не создаётся (`account.start_trials_grant`). Каталог пропал посреди прогона — прогон `failed` с `error CATALOG_NOT_ACTIVE` (курсор не сдвигается) и аудит `billing.trials_grant_failed`; повтор после активации продолжает и выдаёт. Ответ команды отдаёт `error` | `test_trials_grant_all_before_catalog_activation_is_rejected_then_works`, `test_trials_grant_all_catalog_gone_mid_run_fails_and_resumes` |
| 🟢 Н3 | `services/billing/README.md`, runbook «Возврат Stars плательщику, которого нет в TilHero»: charge id из пункта/карточки, Telegram ID — из `getStarTransactions` в терминале владельца токена, `refundStarPayment` и `editUserStarSubscription` вручную, `refunded_payment` записывается billing по charge id, разбор пункта с заметкой; Telegram ID нигде не сохраняется | `test_unknown_payer_payment_refunded_manually_is_recorded` |
| 🟢 Н5 | Отчёты: продажи Stars (`revenue_stars`, `orders_paid`, `renewals`, `refunds_stars`, `net_stars`, `est_net_tiyin`, `by_product`, дневные `stars_revenue_stars`/`stars_refunds_stars`/`orders_paid`) — только `purpose = 'sale'`; служебные — отдельно: `stars.unmatched {payments, amount_stars, refunds_stars}` и дневное `stars_unmatched_stars` (admin-bff пока отбрасывает новые поля) | `test_reports_do_not_count_unmatched_stars_payments_as_sales` |
| 🟢 Н6 | Docstring `providers/telegram_stars._payment`: несоответствия — 200 `{ok, reconciliation}`, не 2xx — только временный сбой, 409 на платёж не возвращать | — |

Прогон: billing — 482 passed, 23 skipped; `tests/stars` — 63 passed; ruff и mypy billing — чисто.
