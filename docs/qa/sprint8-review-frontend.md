# Спринт 8: независимое ревью фронтенда и BFF (Mini App, сайт оплаты, admin-web, telegram-bff, admin-bff)

Дата: 28.11.2026. Ревьюер: независимый агент, код не писал и не правил. Ветка `sprint/8-money`, HEAD `0a79563` (поток 0) плюс незакоммиченные изменения рабочего дерева (312 путей на начало ревью).

Объём:
- `services/telegram-bff`: `routes/billing.ts`, `contractBilling.ts`, `routes/game.ts` (`purchase_available`), `src/web/**` (OIDC, сессия, CSRF, Origin, Host, лимиты, кодеки), регистрация в `app.ts`, `config.ts`;
- `apps/telegram-miniapp`: `screens/billing/*`, `src/tg/invoice.ts`, `domain/billing.ts`, плашки урока (`Player.tsx`), урок вдвоём (`Pair.tsx`), детский профиль, «Вопрос по оплате» (`Support.tsx`), i18n `*.billing.ts`, анти-стиринг (код, словари, сборка), «Что нового» s8 (тексты миграции `0011_release_8.py` и иллюстрации);
- `apps/web-pay`: страницы, деньги, роутер, API-клиент, i18n, `Caddyfile`, `index.html`, `vite.config.ts`;
- `services/admin-bff`: `routes/billing.ts`, `routes/finance.ts`, `routes/ai.ts` (деградация, стоимость), `routes/dashboard.ts` (`money`), `money.ts`, кодеки, step-up, Idempotency-Key;
- `apps/admin-web`: `screens/money/*`, `screens/ai/Control.tsx`, вкладка «Тариф» и фильтр по тарифу в `Learners.tsx`.
- Для сценариев отказа — серверное поведение `services/billing` (заказы, повтор ключа, окно возврата Click), `services/lessons` (плашка тарифа), `services/support` (категории обращений).

Эталоны: `docs/sprint8/PLAN.md`, `INTERNAL_API.md` (§0, §1.3, §3, §11, §12, §14, §16), `AGENT_BRIEF.md` («Чек-лист ревью»), `packages/contracts/src/{bff,web,admin,ai}.ts`, формат и уроки `docs/qa/sprint7-review-frontend.md`.

Шкала: 🔴 блокирует мерж · 🟡 исправить до релиза · 🟢 можно позже. Уверенность: ✅ — подтверждено пробой или прогоном, ⚠️ — по коду, пробой не воспроизводилось. Предположения помечены словом «вероятно».

```
ИТОГ РЕВЬЮ
═══════════════════════════════════════════
🔴 0 · 🟡 4 · 🟢 6

🟡 F8-1  «Вопрос по оплате» и «Вопрос по заказу» не отправляются: Mini App создаёт обращение с категорией
         SUBSCRIPTION_PAYMENT, а support держит её available=false и отвечает 422 SUPPORT_CATEGORY_INVALID.
         Ученик с проблемой оплаты видит «Выберите тему обращения.» при уже выбранной теме.
🟡 F8-2  openInvoice: исход «busy» оставляет лист в фазе «invoice» навсегда (кнопка оплаты — вечный спиннер), а
         модульный флаг open без колбэка Telegram не сбрасывается — все покупки мертвы до перезапуска Mini App.
🟡 F8-3  Анти-стиринг: тексты-намёки на существование другого канала оплаты — «Здесь — оплаты звёздами Telegram
         Stars.», «Здесь оплата — звёздами…» (в сборке), «В приложении оплата — только Telegram Stars» (ответ BFF),
         «Оформите «Плюс» прямо в TilHero» (заметка s8). Автотесты анти-стиринга такие фразы не ловят.
🟡 F8-4  CI красный: services/telegram-bff/test/sprint8Skeleton.test.ts:129 (тест потока 0) ждёт 404 на
         /web/v1/me при WEB_PAY_ENABLED=true, а маршрут уже реализован (401).

Вердикт: НЕ ПРИНИМАТЬ в текущем виде. 🔴 нет, но F8-4 нарушает DoD («тесты … чисто»), а F8-1 — сломанная функция
         спринта (AGENT_BRIEF, поток E). Обе правки небольшие: после F8-1 и F8-4 — принимать. F8-2 и F8-3 закрыть
         до включения продаж в Mini App (STARS_ENABLED). Все четыре 🟡 прошли зелёный e2e из-за мягких моков
         (раздел «Пробелы e2e-моков»).
         В остальном сделано аккуратно: вход на сайт (OIDC, PKCE, JWKS, одноразовый state/flow, повтор code,
         cookie __Host-, CSRF + Origin + Host, отзыв сессии, ПДн вне URL и логов, CSP), деньги целыми числами
         («49 000 сум» / «49 000 soʻm», «⭐ 250», BigInt в обзоре), идемпотентность команд админки без версий
         в подписи ключа (урок спринта 7 учтён), step-up и «четыре глаза», дети и подростки без согласия.
```

## Прогоны

| Что | Результат |
|---|---|
| Mini App: `npx tsc -p tsconfig.json --noEmit` | ✅ без ошибок |
| Mini App: `npx vitest run` | ✅ 504/504 (31 файл), включая `test/antiSteering.test.ts` |
| Mini App: `npx playwright test e2e/sprint8.spec.ts` | ✅ 16/16 (3 вьюпорта, UZ, «Что нового» s8) |
| Mini App: `vite build --outDir /tmp/…` + поиск по сборке (Payme/Paycom, Click, Uzum, «сум»/«soʻm», UZS, tiyin, web-pay, /web/v1, «другим способом», «дешевле», «на сайте», `saytda`…) | ✅ ни одного совпадения; совпали только фразы «Здесь — оплаты…» и «Здесь оплата…» (см. F8-3) |
| web-pay: `tsc`, `vitest run` | ✅ 18 пройдено, 8 пропущено: `test/caddy.test.ts` требует бинарник Caddy (`CADDY_BIN`), на стенде его нет — заголовки Caddy проверены чтением `Caddyfile` и e2e под теми же заголовками (`vite preview`) |
| web-pay: `npx playwright test` | ✅ 34/34 (вход, покупка, заказы, адаптивность, CSP без нарушений, URL без ПДн) |
| telegram-bff: `tsc` | ✅ без ошибок |
| telegram-bff: `npx vitest run` | ⚠️ 542/543 (35 файлов). Упал `test/sprint8Skeleton.test.ts:129` — см. F8-4. Все тесты `test/web/*` и `test/billing.test.ts` зелёные |
| admin-bff: `tsc`, `vitest run` | ✅ 362/362 (11 файлов) |
| admin-web: `tsc`, `vitest run` | ✅ 316/316 (15 файлов) |
| admin-web: `npx playwright test` money-adjustments, money-finance, money-payments, money-tariffs, rbac, layout, a11y | ✅ 107/107 |
| support: `uv run pytest tests/test_support_client.py -k category_validation` | ✅ 1/1 — сервер сам подтверждает 422 на `SUBSCRIPTION_PAYMENT` (доказательство F8-1) |
| Пробы ревью | Mini App vitest — 7 сценариев (F8-1, F8-2 ×2, F8-5, потерянный ответ, 503, двойной тап); Mini App Playwright — 1 (дерево доступности Chromium); web-pay vitest — 2 (ключ после сети и 502, двойной клик); web-pay Playwright — 2 (F8-6, «Назад» с провайдера). Результаты — в находках и в разделе «Проверено» |

Код репозитория не менялся. Пробы лежали во временных файлах `apps/telegram-miniapp/test/zz_review8_probe.test.tsx`, `apps/telegram-miniapp/e2e/zz_review8_probe.spec.ts`, `apps/web-pay/test/zz_review8_probe.test.tsx`, `apps/web-pay/e2e/zz_review8_probe.spec.ts` и удалены после прогона; `test-results/.last-run.json` трёх приложений восстановлены в исходное состояние. Побочные артефакты прогонов — только игнорируемые git: `apps/web-pay/dist/` пересобран `webServer` Playwright из того же исходника, `apps/telegram-miniapp/e2e/shots/` перезаписан спеком `sprint8.spec.ts`. Сборка Mini App для проверки анти-стиринга делалась в `/tmp`, `apps/telegram-miniapp/dist/` не тронут.

---

## 🔴 Блокирует мерж

Нет.

## 🟡 До релиза

---
**🟡 F8-1 [Mini App + support] «Вопрос по оплате» и «Вопрос по заказу» не отправляются — 422 SUPPORT_CATEGORY_INVALID**

Уверенность: ✅ (проба S1 + тест самого support).

📍 Где:
- `apps/telegram-miniapp/src/screens/billing/Subscription.tsx:155-160` — строка «Вопрос по оплате» → `nav.push({name: "support", category: "SUBSCRIPTION_PAYMENT", …})`;
- `apps/telegram-miniapp/src/screens/billing/Payments.tsx:138-145` — «Вопрос по заказу» в каждой строке истории;
- `apps/telegram-miniapp/src/screens/support/Support.tsx:109-111` — категория подставляется, «даже если сервер её не отмечает»:
  ```ts
  // the preset category (sprint 8: SUBSCRIPTION_PAYMENT) is offered even when the server list does not mark it
  const options = preset && !listed.some((c) => c.code === preset) ? [{ code: preset, … }, ...listed] : listed;
  ```
- сервер: `services/support/src/tilhero_support/domain/constants.py:20` — `"SUBSCRIPTION_PAYMENT": {…, "available": False}` (комментарий в строках 12-13: «оплата появится в спринте 8»); `domain/tickets.py:227-230` — `if meta is None or not meta["available"]: raise unprocessable("SUPPORT_CATEGORY_INVALID", …)`. `services/support` не изменён ни одним потоком спринта 8 (в AGENT_BRIEF его нет ни у D, ни у E).

**Доказательство.**
- Тест самого support `tests/test_support_client.py:121-136` прямо требует 422 для `SUBSCRIPTION_PAYMENT`; прогон на стенде — зелёный.
- Проба S1 на обвязке `test/billingScreens.test.tsx`: `Support category="SUBSCRIPTION_PAYMENT" subject="Вопрос по заказу №1001"`, категории — как у support (`SUBSCRIPTION_PAYMENT available: false`), `POST /v1/support/tickets` → 422 `SUPPORT_CATEGORY_INVALID`. Ушло тело `{"category":"SUBSCRIPTION_PAYMENT","subject":"Вопрос по заказу №1001",…}`, на форме — «Выберите тему обращения.».

e2e этого не видит: мок (`e2e/fixtures/mock-bff.ts:650-656`) не знает `SUBSCRIPTION_PAYMENT` в списке категорий и принимает обращение с любой категорией; unit-тест `billingScreens.test.tsx:417` проверяет только, что форма открылась.

**Сценарий отказа.** Звёзды списались, а подписка не появилась (или продление не прошло). Ученик открывает «Подписка» → «Вопрос по оплате» (или «История платежей» → «Вопрос по заказу №…»), пишет текст, нажимает «Отправить» и получает «Выберите тему обращения.», хотя тема «Оплата» уже выбрана. Повтор даёт то же. Обойти можно, только догадавшись сменить тему на «Другое». Это единственный путь в поддержку по оплате внутри Mini App (`/paysupport` есть только в боте).

**Рекомендация.** В support включить категорию: `available: True`, обновить `test_support_client.py:121-136`, `test_support_domain.py:93` и `test_support_at25_templates.py:235` (решает координатор: поток не назначен). До этого — скрыть оба входа в Mini App. В e2e-мок добавить `SUBSCRIPTION_PAYMENT` с признаком `available` и отказ 422 на недоступную категорию.
---

---
**🟡 F8-2 [Mini App, оплата Stars] `openInvoice` «busy» — вечная фаза «invoice»; флаг `open` без колбэка Telegram не сбрасывается**

Уверенность: ✅ (пробы R1 и R1b).

📍 Где:
- `apps/telegram-miniapp/src/screens/billing/purchase.tsx:65-68`:
  ```ts
  setPhase({ k: "invoice", order: o });
  const outcome = await openInvoice(o.invoice_link);
  if (ac.signal.aborted) return;
  if (outcome === "busy") return;          // фаза остаётся «invoice»
  ```
  Пока фаза `invoice`, `ready` ложно (`purchase.tsx:233`), а кнопка «Оплатить» в состоянии `busy` (`purchase.tsx:358`). Других выходов из этой фазы нет. Та же логика — в строке заказа «Истории платежей» (`Payments.tsx:129`).
- `apps/telegram-miniapp/src/tg/invoice.ts:30-53`: модульный `let open = false`; сбрасывается только в колбэке `openInvoice` и в `resetInvoiceForTests()`. Исключение Telegram с «Opened» в тексте (`WebAppInvoiceOpened`) превращается в `"busy"` (стр. 51).

**Доказательство.**
- Проба R1: Telegram-заглушка бросает `Error("WebAppInvoiceOpened")`. После «Оплатить» кнопка `disabled=true`, `aria-busy=true`, ни одного текста состояния (`pay-checking`, `pay-failed`, `pay-cancelled`, `pay-slow`, `pay-closed` нет).
- Проба R1b: `openInvoice` Telegram не вызывает колбэк (не пришёл `invoiceClosed`). Лист закрыт и открыт заново, снова «Оплатить»: заказ создан (второй `POST /v1/billing/orders`), счёт не открывается (`openInvoice` вызван один раз за оба листа), кнопка навсегда `disabled`.

**Сценарий отказа.** Telegram-клиент не прислал `invoice_closed` (статусы `openInvoice` и `invoiceClosed` не подтверждены документацией, INTERNAL_API §14 S5) или сам считает счёт открытым и бросает `WebAppInvoiceOpened`. Лист оплаты замирает со спиннером на кнопке без пояснений. Новая попытка — в том же или другом листе, на подписке или тилах — тоже: модульный флаг держит «счёт открыт» до перезапуска Mini App. Денег это не теряет (заказ остаётся `pending`), но покупка недоступна, а ученик не понимает почему.

**Рекомендация.**
- На «busy» не оставлять фазу `invoice`: показать «Окно оплаты уже открыто — закройте его и нажмите «Проверить»» и сразу опросить заказ, как после `pending`.
- Флаг `open` сбрасывать по событию `invoiceClosed` (через `src/tg`), по возврату видимости (`activated` / `visibilitychange`) и по таймауту, после которого опрашивать заказ: источник истины — billing.
- Тесты: `openInvoice` бросает `WebAppInvoiceOpened`; колбэк не пришёл → после возврата видимости или таймаута лист выходит в «Проверяем оплату…».
---

---
**🟡 F8-3 [Анти-стиринг] Фразы-намёки на другой канал оплаты в Mini App, ответе BFF и заметке s8; автотесты их не ловят**

Уверенность: ✅ (поиск по сборке Mini App и исходникам).

📍 Где:
- `apps/telegram-miniapp/src/i18n/ru.billing.ts:125` — `"bill.ord.note": "Здесь — оплаты звёздами Telegram Stars."` (UZ `uz.billing.ts:122` — «Bu yerda — …»), выводится над «Историей платежей» (`Payments.tsx:62`);
- `ru.billing.ts:215` — `"err.PROVIDER_NOT_ALLOWED": "Здесь оплата — звёздами Telegram Stars."` (UZ `uz.billing.ts:212` — «Bu yerda toʻlov — …»);
- `services/telegram-bff/src/contractBilling.ts:457` — `PROVIDER_NOT_ALLOWED: "В приложении оплата — только Telegram Stars"` уходит в `ErrorBody.message` ответа канала `miniapp`;
- `services/experience-config/migrations/versions/0011_release_8.py:70-72` — «Оформите «Плюс» прямо в TilHero и оплатите звёздами…» / «TilHero ichida rasmiylashtiring…».

**Доказательство.** Сборка Mini App (`vite build` во временный каталог) содержит обе фразы «Здесь — оплаты…» и «Здесь оплата…». Шаблоны `test/antiSteering.test.ts:21-28`, `e2e/sprint8.spec.ts:22` и `services/telegram-bff/test/fakeBilling.ts:20-21` ищут названия провайдеров, сумы, адрес сайта и слова «другим способом / дешевле / на сайте», но не «здесь / в приложении / прямо в … оплата».

**Почему важно.** PLAN, решение 3 и AGENT_BRIEF («Анти-стиринг»): Mini App не содержит «намёков на «другой способ оплаты»»; R1 — Mini App могут скрыть на мобильных. «Здесь — оплаты звёздами» над пустой историей у ученика, купившего подписку на сайте, читается как «а другие оплаты — где-то ещё». «Только в приложении — Stars» и «прямо в TilHero» подразумевают, что вне приложения способ другой. Названий и адресов нет, поэтому 🟡, а не 🔴.

**Рекомендация.** Нейтральные формулировки без противопоставления: «История оплат звёздами Telegram Stars» (или без подзаголовка), «Оплата — звёздами Telegram Stars», в BFF — «Оплата — Telegram Stars», в заметке — «Оформите «Плюс» в TilHero…». В три набора шаблонов анти-стиринга добавить `здесь\s*[—-]?\s*оплат|в приложении\s+оплат|прямо в TilHero|bu yerda.*toʻlov|ilova ichida`.
---

---
**🟡 F8-4 [telegram-bff, тесты] Красный тест каркаса потока 0**

Уверенность: ✅ (прогон).

📍 `services/telegram-bff/test/sprint8Skeleton.test.ts:127-131`:
```ts
it("WEB_PAY_ENABLED=true — область /web/v1 регистрируется (маршруты — поток H); BILLING_URL — клиент billing", async () => {
  h = await makeHarness({ WEB_PAY_ENABLED: "true", BILLING_URL: "http://billing.test:8118" });
  expect((await h.app.inject({ url: `${WEB_PREFIX}/me` })).statusCode).toBe(404);
```
Поток H реализовал `GET /web/v1/me`: без cookie он отвечает 401 `SESSION_EXPIRED` (так и должно быть, `test/web/session.test.ts:35`). Прогон: `AssertionError: expected 401 to be 404`, итог 542/543.

**Последствия.** CI telegram-bff красный, DoD («Тесты сервисов… tsc чисто») не выполнен. Повтор находки F7-7 спринта 7: тест соседнего потока не обновлён.

**Рекомендация.** Ожидать 401 `SESSION_EXPIRED` (область зарегистрирована) или проверять регистрацию через `GET /web/v1/auth/start` → 302.
---

## 🟢 Можно позже

---
**🟢 F8-5 [Mini App, оплата Stars] «Заказ закрыт — оформите заново» → «Оплатить» уходит с тем же ключом и получает тот же закрытый заказ**

Уверенность: ✅ (проба R2). 📍 `purchase.tsx:247-253`: `key.current = keyForDraft(key.current, body)` — после успешного `createOrder` ключ не сбрасывается, при фазе `closed` кнопка «Оплатить» активна (`purchase.tsx:233`). Billing на повтор ключа отдаёт прежний заказ (`services/billing/src/tilhero_billing/domain/orders.py:207-215`).

**Доказательство.** Счёт → `failed` → опрос → заказ `expired` → «Заказ закрыт — оформите заново.» → «Оплатить»: второй `POST` с тем же `Idempotency-Key`, ответ — тот же `expired`, снова «закрыт». Выйти можно, только закрыв лист.

**Сценарий.** Ученик оставил счёт Stars открытым дольше `stars_order_ttl_minutes` (60 мин) или заказ закрыли параллельно, и лист предлагает «оформить заново», чего сделать нельзя. **Рекомендация:** при фазе `closed` сбрасывать `key.current` (новый заказ — новый ключ).
---

---
**🟢 F8-6 [Сайт оплаты] После входа — всегда «/»: покупатель, вернувшийся с провайдера с истёкшей сессией, теряет страницу заказа**

Уверенность: ✅ (проба web-pay Playwright). 📍 `services/telegram-bff/src/web/index.ts:324` — `reply.redirect("/", 302)`; сессия — 30 минут простоя (`session.ts:20`).

**Доказательство.** `/orders/2042` без сессии → «Войти через Telegram» → после входа адрес `/`, карточки заказа нет (`order shown: 0`).

**Сценарий.** Оплата в Payme или Click заняла больше 30 минут (SMS-код, смена карты). Провайдер вернул на `/orders/{no}`, сессия истекла: вход → главная, статус заказа надо искать в «Мои заказы». **Рекомендация:** запомнить путь (только `/orders/\d+` или `/buy/<код>`) в `sessionStorage` перед `startLogin()` и восстановить после входа. Открытого редиректа нет: сервер по-прежнему ведёт на «/», переход делает SPA по белому списку.
---

---
**🟢 F8-7 [Сайт оплаты, вход] Scope `openid profile` расходится с контрактом «scope openid, имя и username не запрашиваются»**

Уверенность: ✅ по коду. 📍 `services/telegram-bff/src/web/oidc.ts:18` — `OIDC_SCOPE = "openid profile"`; контракт `packages/contracts/src/web.ts:19` и INTERNAL_API §3 (стр. 1001-1002) — «scope `openid` (имя, username, телефон не запрашиваются)». В комментарии `oidc.ts:9-12` решение обосновано §14 L1 (`id` приходит только с `profile`), но L1 допускает `profile` как запасной путь «при отсутствии `id`», а код запрашивает его всегда.

**Последствия.** Имя, username и фото Telegram приходят в `id_token` к telegram-bff (не сохраняются и не логируются — проверено тестом `test/web/security.test.ts:59`), а контракт и PLAN обещают минимизацию ПДн. **Рекомендация:** проверить L1 на реальном боте; если без `profile` нельзя — исправить `web.ts` и §3 (минимизация: claims, кроме `id`, не читаются).
---

---
**🟢 F8-8 [Сайт оплаты] Мелочи доступности и текстов**

Уверенность: ✅ по коду и e2e.
- `apps/web-pay/src/pages/Home.tsx:93-105` — на главной нет `<h1>` (у прочих страниц есть): заголовки начинаются с `h2`.
- `apps/web-pay/src/ui.tsx:36` — `<nav aria-label="menu">`: английская подпись в RU и UZ интерфейсе.
- `apps/web-pay/src/i18n.ts:43, 45` — `"{days} дней"`, `"{til} тилов"` без склонения и группировки: «1200 тилов» (e2e `buy.spec.ts` закрепляет именно это), при «49 000 сум» рядом и «1 200 тилов» в Mini App.
- `apps/web-pay/src/pages/Order.tsx:173-175` — «Отменить заказ» стоит рядом с «Перейти к оплате» и срабатывает без подтверждения (в Mini App подтверждение есть).

**Рекомендация:** `h1` (визуально скрытый) на главной, подпись меню из словаря, склонение и NBSP-группы, как в `money.ts`, подтверждение отмены.
---

---
**🟢 F8-9 [telegram-bff, игра] `purchase_available` — запрос каталога billing на каждую сводку игры, без кеша и лимита**

Уверенность: ✅ по коду. 📍 `services/telegram-bff/src/routes/game.ts:220-221` (`Promise.all([work, purchaseAvailable(…)])`) — для `GET /v1/game/summary`, `PUT /v1/game/hero` и `PUT /v1/game/equipment`; `routes/billing.ts:141-156` — вызов без `limiter` и кеша, таймаут 1,5 с.

**Последствия.** Каждая главная, профиль и магазин ходят в billing за полным каталогом. При медленном billing ответ игры (и экипировки) ждёт до 1,5 с. **Рекомендация:** короткий кеш признака на аккаунт (30–60 с) или кеш каталога по версии, как `ExperienceCache`.
---

---
**🟢 F8-10 [admin-bff] Устаревший комментарий блока `money` дашборда**

📍 `services/admin-bff/src/routes/dashboard.ts:31-37`: описаны параллельные `GET …/refunds?limit=100` и `GET …/reconciliation/items?status=open&limit=100`, а `loadMoney` (стр. 114-142) берёт `refunds_count` и `recon_open` из одной сводки. Код верный, вводит в заблуждение только комментарий. **Рекомендация:** привести комментарий к коду.
---

## Пробелы e2e-моков

Все четыре 🟡 прошли зелёный e2e, потому что моки мягче серверов:
- **Категории поддержки** (F8-1). `apps/telegram-miniapp/e2e/fixtures/mock-bff.ts:650-656`: в списке нет `SUBSCRIPTION_PAYMENT`, у всех `available: true`; `POST /v1/support/tickets` принимает любую категорию. Support отвечает 422 `SUPPORT_CATEGORY_INVALID`.
- **Telegram `openInvoice`** (F8-2). Заглушка всегда вызывает колбэк со статусом сценария. Нет `WebAppInvoiceOpened`, нет пропавшего `invoiceClosed`, нет `WebAppInvoiceUrlInvalid` (у Telegram путь счёта — `^/(\$|invoice/)[A-Za-z0-9\-_=]+$`, у нашего `INVOICE_LINK` допустимы ещё `+` и `/`).
- **Заказы Stars** (F8-5). `e2e/fixtures/billing.ts`: заказы не истекают (`expired` не возникает), нет `ORDERS_LIMIT`. На новый ключ мок создаёт новый заказ, а billing возвращает тот же незавершённый (`orders.py:258-264`). Проверка оферты в моке идёт раньше повтора ключа, у billing — наоборот (`orders.py:207-215`): повтор с прежним ключом после смены оферты в моке даёт 409, у billing — прежний заказ.
- **Сайт оплаты.** `apps/web-pay/e2e/fixtures/mock-bff.ts:221-225` изображает весь вход одним 302 на «/». Межсайтовая цепочка `oauth.telegram.org → /api/auth/callback → /`, cookie `__Host-wp_oidc` (Lax) и `__Host-wp_session` (Strict) в браузере, проверка Host и `state` проверяются только unit-тестами telegram-bff (`inject`), но не браузером. Нет истечения сессии при возврате с провайдера (F8-6). `failOnce` срабатывает до проверки сессии и CSRF.
- **Анти-стиринг** (F8-3). Шаблоны в `antiSteering.test.ts`, `sprint8.spec.ts:22` и `fakeBilling.ts:20` не содержат намёков без названий: «здесь / в приложении / прямо в TilHero … оплата».

**Совет.** В Mini App-мок — реальные категории support и 422 на недоступную; режимы `invoice: "throw_opened" | "no_callback"` в `fixtures/telegram.ts`; истечение заказа и выдачу того же незавершённого заказа на новый ключ — в `fixtures/billing.ts`. В web-pay — e2e «возврат с провайдера после 30 минут». Шаблоны анти-стиринга — по F8-3.

## Проверено, замечаний нет

**telegram-bff `/web/v1/*`: вход на сайт (AT-86)**
- OIDC: Authorization Code + PKCE S256 (`verifier` 64 символа base64url, `state` 256 бит), `client_secret` — только в Basic при обмене `code` (`redirect: "error"`, таймаут 5 с, ответ ≤ 64 КиБ). `id_token` проверяется по JWKS (кеш 1 ч, перезагрузка при новом `kid` не чаще раза в 30 с): `iss` = база OIDC, `aud` = ID бота, `exp`, алгоритмы — только асимметричные (`none` и HS256 с секретом клиента отклоняются — тест). Telegram ID — только из claim `id`.
- Подделка `id_token` (чужая подпись при том же `kid`, другой `aud`, просрочен, чужой `iss`, `alg none`/HS256, нет `id`, неизвестный `kid`), повтор `state`/`code` (попытка сжигается `GETDEL` до любых проверок), нет cookie попытки, `state` из другого браузера, подменённый `code` (PKCE), истёкшая попытка, `?error=access_denied` — всё → 302 `/?login_error=auth_failed` без сессии (тесты `test/web/oidc.test.ts`, зелёные). Вход без `state` (§14 L1) держат cookie, одноразовая запись в Redis и PKCE: чужой `code` не обменяется с чужим `verifier` (CSRF входа невозможен).
- Только существующий аккаунт (`account_not_found` без создания), удаляемый — `not_allowed`, возраст 6–13 — `not_allowed`; подросток без согласия входит, но платить не может (`/me` `can_pay=false`, `POST /orders` → 403 `GUARDIAN_CONSENT_REQUIRED` до billing).
- Cookie: `__Host-` (Path=/, Secure, HttpOnly, без Domain), сессия — SameSite=Strict, попытка — Lax (межсайтовый возврат верхнего уровня). Strict-cookie после межсайтовой цепочки на первый документ не уходит, но SPA читает `/api/me` запросом с того же сайта — вход работает (разбор цепочки, в e2e не покрыт — см. «Пробелы»).
- Сессия: JWT HS256 `WEB_SESSION_SECRET` (≥ 32, ≠ секретам Mini App и внутреннего JWT, не dev-значение в stage/prod), `iss`/`aud`/`typ`, 30 мин скользящая, ≤ 2 ч от входа, продление — не чаще раза в минуту, тот же `jti`. Выход и удаление аккаунта (`/me`, `POST /orders` через identity) — `jti` в список отзыва Redis. Redis недоступен — вход и сессия fail-closed (тест). Любой 401 области удаляет cookie.
- CSRF: `X-CSRF-Token` = HMAC(`jti`) на производном ключе, сравнение за постоянное время; `Origin` = `WEB_PAY_ORIGIN` строго; выход — тоже с `Origin` и CSRF. Host (stage/prod) = домен сайта, иначе 404 на всей области. Caddy web-pay передаёт Host без изменений (`reverse_proxy` по http), адрес клиента — глубина 2 справа в `X-Forwarded-For` (`trusted_proxies` + Railway edge), лимит `web.auth_ip` — fail-closed. Остаточный риск, вероятно, нулевой: если Railway edge маршрутизирует по SNI, а не по Host, на публичный домен telegram-bff можно прийти с Host сайта и обойти лимит входа подменой XFF. Проверить на Railway при выкладке (поток I).
- ПДн и логи: в адресах только `code`/`state` на один переход, номер заказа и код ошибки входа; после входа — 302 на «/», SPA удаляет query и hash при загрузке (`router.ts cleanAddress`), в том числе параметры, которые провайдер добавляет к `return_url`. Открытых редиректов нет: все `Location` сервера — константы. Секрет клиента, `code`, `state`, `code_verifier`, `id_token`, cookie, CSRF, Telegram ID и имя в лог не попадают (тест `security.test.ts:59`). `Referrer-Policy: no-referrer` и `<meta name="referrer">`.
- Ответы сайта собираются кодеками поле за полем: только UZS, тийины — целые 100..10¹¹, только Payme/Click/Uzum, заказ Stars в канале `web` — 404, ссылки только https без userinfo. Вызов billing — `sub` = `lrn` = аккаунт, `chn: "web"`; получатель тилов — свой ребёнок, иначе 403 до billing. `WEB_PAY_ENABLED=false` — 404, `TELEGRAM_OIDC_BASE` ≠ `oauth.telegram.org` в stage/prod — сервис не стартует.

**telegram-bff `/v1/billing/*` (канал Mini App)**
- `provider` на входе — только `telegram_stars` (иное → 422 без вызова billing), строгие тела. Кодеки отбрасывают товары без цены в Stars, заказы не Stars (по провайдеру, валюте, `amount_tiyin`, каналу), ссылки на счёт не `https://t.me/…`, оферту на домене сайта (503). `details` ошибок — только поля контракта, текст — BFF (кроме F8-3). Детский профиль — 403 `PAYER_REQUIRED` до billing на командах и истории, каталог без цен и пробного, подписка без цены Stars. 503 `BILLING_UNAVAILABLE` / `STARS_UNAVAILABLE` различаются. Лимиты `tg.billing.*`. Контрактный тест анти-стиринга на все ответы — зелёный.

**Mini App: оплата Stars**
- Единственный путь оплаты — `Telegram.WebApp.openInvoice` через `src/tg/invoice.ts`, только ссылки `https://t.me/…`; вне Telegram или до Bot API 6.1 — «Обновите Telegram». Статус счёта — подсказка: `paid`/`pending` → опрос до 60 с (0, 1, 1,5, 2, 2, 2,5, 3 с…), `cancelled`/`failed` → одна проверка (платёж мог пройти), долго — «Проверить ещё раз»; тилы `paid` → короткий доопрос до `fulfilled`. Уход с экрана отменяет опрос.
- Потерянный ответ на создание заказа — повтор с тем же ключом (проба R3), `STARS_UNAVAILABLE` — тот же ключ, ссылка дочитывается до трёх раз. После 503 `BILLING_UNAVAILABLE` ключ новый (проба R4), но дубля нет: billing на новый ключ отдаёт тот же незавершённый заказ того же товара, получателя, режима и канала (`orders.py:258-264`). Двойной тап в одном кадре — один `POST` (проба R5, синхронный `lock`). 409 `FORFEIT_CONFIRMATION_REQUIRED` — подтверждение с минутами и днями, `OFFER_VERSION_MISMATCH` — перечитка каталога и согласие заново.
- Сумма не уходит с клиента: в заказе — код товара, `offer_version`, `start_mode`, `confirm_forfeit`, `beneficiary_id`. Цена — только «⭐ N» целыми, NBSP-группы (`starsText`). Подписка Stars при живой подписке или оплаченном периоде заблокирована словами, пробный заменяется только с подтверждением. «Плюс 90» — «после текущего» по умолчанию, «сейчас» — с подтверждением.
- Автопродление: выключение — с подтверждением и датой, `failed` — без переключателя, с объяснением.

**Mini App: дети, подростки, плашки**
- Детский профиль: «Подписка семьи активна до …» в профиле и на экране, без цен, кнопок и призывов. «Купить тилы» — «Тилы можно заработать…», в магазине кнопки нет, плашки урока нет, лист урока вдвоём — «с семьёй — бесплатно» без кнопки. Заметка `s8-plus-kids` — без цен, покупок и «попроси родителя»; иллюстрация `s8-plus-kids.webp` (1200×675, VP8) — девочка с книгами и дракончики, без звезды, цен и символов оплаты (просмотрено).
- Подросток без согласия: «Покупки — с согласия родителя» и переход к согласию, без планов и пробного, `purchase_available=false`.
- Плашка тарифа: причина словами, «О подписке» — кроме `billing_unavailable`; при плашке тарифа lessons ставит `ai_degraded=false` (`services/lessons/src/tilhero_lessons/domain/sessions.py:527-532`, `_billing_pending`), двух плашек нет. «ИИ: осталось N мин» — только на первом этапе, в дуэли — нет. Урок вдвоём: 403 `SUBSCRIPTION_REQUIRED {reason}` → лист «Уроки вдвоём — в подписке», ключ приглашения сбрасывается.

**Анти-стиринг (кроме F8-3)**
- Сборка, исходники, `public/`, словари RU/UZ: нет Payme/Paycom, Click, Uzum, «сум»/«soʻm», UZS, тийинов, адреса или маршрутов сайта, «другим способом», «дешевле», «на сайте». Ссылки на экране — только `t.me`, оферта — через `Telegram.openLink`. «История платежей» — только заказы Stars, покупка на сайте видна как статус и минуты («Начислено · оплата»). Иллюстрация `s8-plus.webp` — звезда Telegram, девочка и робот, без цен и надписей (просмотрено).

**Сайт оплаты (web-pay)**
- CSP и заголовки `Caddyfile` совпадают с §3 (плюс `X-Frame-Options: DENY`, `X-Robots-Tag`, `-Server`). e2e идёт под теми же заголовками (`vite preview`): нарушений CSP нет, запросов к чужим доменам нет, в разметке нет `style=""`. Нет Telegram SDK, сторонних скриптов, шрифтов, аналитики, `localStorage` — только язык. `/api/*` — `no-store`, бандлы — `immutable`, SPA — `no-cache`. Вход и переход к провайдеру — навигацией (`location.assign`), только https.
- Деньги: `formatSum` — целые тийины, без float и Intl, NBSP-группы, «сум» / «soʻm» (U+02BB проверен побайтно), неположительное или нецелое значение — ошибка. Цена заказа — с сервера, тело заказа без суммы.
- Идемпотентность: ключ — на содержимое формы, после сети и 502 без тела — тот же (проба web-pay), меняется только при смене товара, провайдера, получателя, режима, подтверждения или версии оферты. Двойной клик — один `POST` (проба). «Назад» со страницы провайдера в Chromium — форма в исходном состоянии (проба; Safari и iOS bfcache не проверялись).
- Подросток без согласия и неизвестный возраст — объяснение и неактивные кнопки. 401 в любом запросе — экран входа «Сессия истекла». 403 `CSRF_INVALID` — «обновите страницу». RU/UZ: одинаковые ключи, UZ — латиница с U+02BB. Адаптивность — `responsive.spec.ts`, `prefers-reduced-motion` гасит спиннер.

**admin-bff и admin-web: деньги и ИИ**
- Права — до домена, step-up и `X-Step-Up: ok` — ровно по INTERNAL_API §12 (активация, откат, массовый пробный, заявка, решение, возврат, закрытие возврата, `PUT /ai/degradation`, `PUT /ai/budget`). Ключи провайдеров не показываются и не принимаются (`/providers` — только «включён / задан»). Ответы — строгие кодеки («смешанные» деньги, не своя валюта или канал → 503). Даты фильтров — день Ташкента, «по» включительно. `daily` ≤ 92 дней.
- Финансовый обзор: только целые — тийины, Stars, микродоллары, BigInt и half-up. Оценка Stars в сумах — с пометкой. При Stars без курса маржа `null`, а не заниженная. Сайт и Stars не складываются. Источник недоступен — его блок `null`. Граница float — только ответ ai-gateway в USD (`usdToMicro` через `toFixed(6)`), задокументирована.
- Idempotency-Key (урок спринта 7 учтён): подпись — сама команда, без `updated_at` и версий, которые меняются после потерянного ответа. Возврат — заказ, причина и `force`; заявка — аккаунт и тело; решение — заявка и заметка; активация — номер черновика (не меняется до активации) и комментарий; откат — версия-источник и комментарий; деградация — тело. `CommandKey` хранит ключ при `status 0`/5xx и сбрасывает при успехе и 4xx. Потерянный ответ на возврат и на подтверждение — повтор с тем же ключом (unit и e2e `money-payments`, `money-adjustments`).
- «Четыре глаза»: `can_decide` / `can_cancel` считает admin-bff по сессии; автор видит только «Отозвать» и «ждёт решения другого сотрудника». Billing всё равно отвечает 409 `SELF_APPROVAL`, текст переведён. Возврат: предупреждение о тилах и второе подтверждение после `tils_spent`, окно Click — как у billing (текущий месяц, 1-го — и прошлый: `refunds.py:71-74`).
- Доступность и меню: a11y-спек зелёный, статусы — словами в плашках, таблицы с `caption`. Меню из 26 разделов на 1440×900 видно целиком, на 1280×720 прокручивается панель (`layout.spec.ts`). Фильтр и колонка «Тариф» у учеников (`null` → «бесплатный»).

**Повтор находок спринта 7.** Ключ, привязанный к версии (F7-9), не повторён ни в одной команде «Денег» и «Контроля ИИ». Двойной тап закрыт и в Mini App, и на сайте. Красный тест соседнего потока повторился (F8-4).

---

## Исправления

Дата: 28.11.2026. Исполнитель исправлений фронтенда и BFF (не ревьюер). Ветка `sprint/8-money` от `650d787`, рабочее дерево (не закоммичено). Параллельно в том же дереве работали исполнители бэкенда (billing, support, experience-config, bot-gateway, ai-gateway, infra, INTERNAL_API) — их правки здесь не описаны; где они касались фронтенда, это отмечено.

| Находка | Статус | Что сделано |
|---|---|---|
| F8-1 | ✅ (бэкенд + фронтенд) | support включил `SUBSCRIPTION_PAYMENT` (исполнитель бэкенда). Mini App: обход «подставлять категорию, даже если сервер её не отмечает» убран (`screens/support/Support.tsx`) — предустановленная тема учитывается, только если support её предлагает (`available`), иначе ученик выбирает тему сам, 422 не отправляется; `SUBSCRIPTION_PAYMENT` добавлена в запасной список категорий. e2e-мок отдаёт категории как support (подписи RU/UZ, `SUBSCRIPTION_PAYMENT available: true`) и отвечает 422 `SUPPORT_CATEGORY_INVALID` на непредложенную категорию |
| F8-2 | ✅ | Ожидание счёта Stars больше не зависает (подробности ниже) |
| F8-3 | ✅ (фронтенд, BFF) | Нейтральные тексты, расширенный анти-стиринг; заметка s8 в experience-config исправлена исполнителем бэкенда |
| F8-4 | ✅ (уже на HEAD) | `sprint8Skeleton.test.ts` на `650d787` уже ждёт 401 `SESSION_EXPIRED`; прогон зелёный |
| F8-5 | ✅ | Закрытый заказ → новый Idempotency-Key |
| F8-6 | ✅ | Возврат на исходную страницу после входа на сайт |
| F8-7 | — | Не в задании этого исполнителя (комментарий контракта `web.ts` о scope `openid profile` поправил другой исполнитель) |
| F8-8 | ✅ | `h1`, подпись меню, «1 200 тилов», подтверждение отмены |
| F8-9 | ✅ | Кеш `purchase_available` в telegram-bff |
| F8-10 | ✅ | Комментарий блока «Деньги» уточнён |

**F8-2 — окно оплаты Stars** (`apps/telegram-miniapp/src/tg/invoice.ts`, `screens/billing/purchase.tsx`, `Payments.tsx`).
- `openInvoice(url, {signal})` всегда заканчивается: колбэк Telegram или событие `invoiceClosed` этого счёта; без них — `"unknown"` по таймауту (`invoiceTiming.waitMs` = 2 мин), через 1,5 с после возврата приложения из фона (`visibilitychange`, Telegram `deactivated` → `activated`; колбэк в эти 1,5 с выигрывает) или сразу, когда экран перестал ждать (`signal`: ушли с листа, «Проверить оплату»). Модульный флаг «счёт открыт» живёт только пока идёт ожидание — второй счёт, пока ждём, по-прежнему `busy` (двойной тап), но после любого исхода покупки снова доступны без перезапуска.
- `WebAppInvoiceOpened` (SDK Telegram ещё держит этот счёт) и `"unknown"` → одна проверка заказа, затем фаза `unsure`: «Окно оплаты уже открыто. Завершите оплату или закройте окно, затем нажмите «Проверить оплату».» / «Telegram не сообщил, чем закончилась оплата. Если вы оплатили, нажмите «Проверить оплату».»; кнопка «Оплатить» не крутится.
- Пока счёт открыт, через 3 с под кнопкой — «Ждём ответа Telegram… нажмите «Проверить оплату»». «Проверить оплату» останавливает ожидание и опрашивает заказ до 15 с: оплачен — «Оплачено», нет — «Оплата пока не поступила. Если вы оплатили, проверьте ещё раз чуть позже.»
- Закрытие, о котором Telegram сообщил после того, как экран перестал ждать (поздний колбэк или `invoiceClosed`, `onInvoiceClosed`), — заказ проверяется сразу. Источник истины — по-прежнему billing.
- Строка «Истории платежей» — то же поведение; заказ закрылся во время оплаты — список перечитывается, «Оплатить» у него пропадает.

**F8-3 — анти-стиринг.** RU/UZ: `bill.ord.note` → «Покупки за Telegram Stars и продления подписки.» / «Telegram Stars evaziga xaridlar va obuna uzaytirishlari.»; `err.PROVIDER_NOT_ALLOWED` → «Не удалось оформить покупку. Закройте и снова откройте TilHero.» / «Xaridni rasmiylashtirib boʻlmadi. TilHero ilovasini yoping va qayta oching.» telegram-bff: `PROVIDER_NOT_ALLOWED` → «Покупку не удалось оформить» (`BILLING_MESSAGES` экспортирован). Шаблоны (Mini App `test/antiSteering.test.ts`, e2e `sprint8.spec.ts`, BFF `test/fakeBilling.ts`) ловят «здесь … оплат», «в приложении … оплат», «только (через/за) Telegram Stars / звёзд», «прямо в TilHero / приложении», «друг* способ*», «на сайт*», и узбекские «bu yerda … toʻlov», «ilovada / ilova ichida … toʻlov», «faqat Telegram Stars / yulduz», «TilHero ichida», «ilovaning oʻzida», «boshqa usul / yoʻl / toʻlov», «sayt*» (с ограниченным разрывом в 3–4 слова — без ложных срабатываний на «Отключить можно здесь…», «TilHero ichidagi…»). Проверяются исходники, `public/`, словари RU/UZ, сборка `dist/` и тексты ошибок BFF канала Mini App (Mini App-тест читает строки `contractBilling.ts` и `routes/billing.ts`; в telegram-bff — новый `test/antiSteering.test.ts`: все `BILLING_MESSAGES`, запасной текст, ошибки маршрутов и ответ с «доменным» текстом «на сайте — дешевле»). Самопроверка: фразы ревью в `STEERING_SAMPLES` ловятся, нейтральные — нет. Старая сборка (до правки) тестом `dist` ловилась («Здесь — оплаты…»), новая — чистая. Мок заметки s8 в e2e — текст сервера («Появилась подписка «Плюс» с оплатой звёздами Telegram.»).

**F8-5.** `PurchaseSheet.submit`: при фазе `closed` ключ сбрасывается — новая попытка идёт с новым Idempotency-Key (тело то же), billing создаёт новый заказ.

**F8-6 — возврат после входа.** web-pay: «Войти через Telegram» передаёт `GET /api/auth/start?return_to=<путь>` — только канонический путь сайта (`router.ts returnPathOf`: `/`, `/orders`, `/orders/{номер}`, `/buy/{код}`; query и hash не передаются). telegram-bff (`web/index.ts`): `return_to` проверяется белым списком `RETURN_PATH_RE` (≤ 64 символа; иначе — «/»), хранится в записи попытки входа в Redis (ключ — хеш `state`, рядом с `code_verifier`), в адрес Telegram не уходит; после успешного входа 302 на этот путь, неудача — по-прежнему `/?login_error=…`. Открытого перенаправления нет (`//host`, `https://…`, `/\…`, `%2F%2F…`, `?`, `#`, `..`, массив параметров → «/»), ПДн нет (номер заказа и код товара разрешены §3). Контракт `web.ts` дополнен. e2e-мок сайта повторяет белый список.

**F8-8.** Главная — визуально скрытый `h1` «Тарифы и пакеты тилов» / «Tariflar va til paketlari» (`.visually-hidden`); `nav aria-label` из словаря («Меню» / «Menyu»); количества — `countText`: группы NBSP и склонение («1 200 тилов», «1 день», «3 дня», «61 ИИ-минута»; UZ — одна форма); «Отменить заказ» → вопрос «Отменить заказ № N? Оплатить его будет нельзя…» с «Да, отменить» (фокус на ней) и «Не отменять» (фокус возвращается).

**F8-9.** `PurchaseCache` (`routes/billing.ts`, `ctx.purchases`): признак на ученика (аккаунт + профиль) в памяти инстанса на `PURCHASE_CACHE_SECONDS` (60 с; 0 — без кеша), сбой billing — на min(TTL, 15 с), одновременные запросы — один вызов billing; `GET /v1/billing/catalog` обновляет запись свежим ответом. README: переменная и поведение.

**F8-10.** Комментарий `dashboard.ts` уже описывал один вызов сводки; уточнено, какие поля за сегодня, а какие — снимок «сейчас» (`active_subscriptions`, `recon_open`), и что доля потолка ИИ берётся из уже загруженного блока ai.

**Дополнительно по просьбе координатора (после исправлений billing).**
- «Платёж без заказа»: контракт `admin.ts` — `AdminOrderPurpose` (`sale | unmatched`), в `AdminOrderRow` (и карточке) `purpose`, `ref_order_id`; кодек admin-bff принимает их (billing прошлой версии без полей → `sale`/`null`), отвергает несогласованное (unmatched не Stars или не оплачен/возвращён, ссылка у продажи или на себя → 503). admin-web: пометка «Платёж без заказа» / «Payment without an order» в списке и карточке, пояснение и ссылка «Исходный заказ …» (если найден); возврат — тем же «Возвратом».
- `POST …/trials:grant-all`: `TrialsGrantAllResult` + `status` (`running | completed | failed`), `started_at`, `updated_at`, `finished_at`, `requested_by` (старый ответ `{granted, skipped}` → «completed» без времён). «Тарифы»: блок «Выдача пробного идёт / завершена / прервалась» со счётчиками и временем; при `running` кнопка «Пробный всем 14+» недоступна, есть «Обновить статус» (та же команда — billing второй проход не запускает).
- Попутно в admin-web: устаревший тест выбора иллюстрации (на `650d787` в каталоге уже были `s8-plus`, `s8-plus-kids`) и парсер кодов §11 в `test/i18n.test.ts` (правка INTERNAL_API другим исполнителем добавила в §11 прозу с `GET`, `POST`, `TRIAL_ON_ENFORCEMENT=…`; теперь код — только `` `CODE` `` или `` `CODE {…}` ``); текст `err.CATALOG_VERSION_NOT_FOUND` RU/EN.

### Прогоны после исправлений

| Что | Результат |
|---|---|
| Mini App: `tsc --noEmit` | ✅ |
| Mini App: `npm run build` + `ANTI_STEERING_REQUIRE_DIST=1 npx vitest run` | ✅ 516/516 (31 файл; в том числе `dist/`) |
| Mini App: `npx playwright test e2e/sprint8.spec.ts e2e/profile.spec.ts` | ✅ 27/27 (+4 сценария: «уже открыт», нет колбэка + лист заново, возврат из фона + позднее закрытие, истёкший заказ с новым ключом) |
| Mini App: весь Playwright (`npx playwright test`) | ✅ 208/208 |
| web-pay: `tsc`, `vitest run` | ✅ 24 пройдено, 8 пропущено (`caddy.test.ts` без `CADDY_BIN`) |
| web-pay: `npx playwright test` | ✅ 36/36 |
| telegram-bff: `tsc`, `vitest run` | ✅ 549/549 (36 файлов) |
| admin-bff: `tsc`, `vitest run` | ✅ 364/364 |
| admin-web: `tsc`, `vitest run` | ✅ 317/317 |
| admin-web: Playwright money-payments, money-tariffs, money-finance, money-adjustments | ✅ 20/20 (в общем прогоне один раз упал «requests of one account from the tab» — гонка самого теста: читает перехваченные запросы без ожидания; отдельно 3/3) |
| admin-web: Playwright rbac, layout, a11y | ✅ 89/89 |

Не закоммичено. Остаётся: F8-7 (scope `openid` — проверка L1 на реальном боте); значения статусов `openInvoice` и поведение `deactivated`/`activated` при открытом счёте на реальных клиентах — проверить на тестовом боте (§14 S5).

---

## Повторное ревью

Дата: 28.11.2026, тот же ревьюер. Ветка `sprint/8-money`, HEAD `650d787` плюс незакоммиченное рабочее дерево после исправлений. Код я не менял. Каждый пункт F8-1…F8-10 и раздел «Пробелы e2e-моков» проверен заново: пробами на обвязке тестов (как в первом ревью — управляемый `fetch`, заглушка `Telegram.WebApp`, `inject` telegram-bff с моком OIDC, чистые функции), прогонами и чтением кода. Пробы лежали во временных файлах `apps/telegram-miniapp/test/zz_review8b_probe.test.tsx`, `…/zz_review8b_dist.test.ts`, `…/zz_review8b_texts.test.ts`, `services/telegram-bff/test/web/zz_review8b_probe.test.ts`, `apps/web-pay/test/zz_review8b_probe.test.tsx` и удалены после прогона; `test-results/.last-run.json` трёх приложений восстановлены. Сборка Mini App для анти-стиринга — во временный каталог, `apps/*/dist` не тронут (кроме `apps/web-pay/dist`, его пересобирает `webServer` Playwright).

```
ДО:    🔴 0 · 🟡 4 · 🟢 6
ПОСЛЕ: 🔴 0 · 🟡 0 · 🟢 открыто 4 новых (F8-11…F8-14), F8-1…F8-10 закрыты

🟢 F8-11 Счёт Stars: если «paid» от Telegram приходит, пока идёт единственная проверка заказа после «unknown»
         (таймаут или возврат из фона), он теряется — экран показывает «Telegram не сообщил…», оплату ученик
         видит только после «Проверить оплату».
🟢 F8-12 Шаблоны анти-стиринга не ловят часть намёков без опорных слов («Только Stars», «В этом приложении
         оплата…», «В Mini App оплата…», «в другом месте», «Bu yerda faqat Stars», «…tashqarida…»). Тексты продукта
         сейчас чистые — это запас прочности автотеста.
🟢 F8-13 Админка, «Пробный всем 14+»: статус фоновой выдачи живёт только в состоянии страницы (после перезагрузки
         не виден), а «Обновить статус» — та же привилегированная POST-команда со step-up и новым ключом.
🟢 F8-14 Счёт Stars, потерян invoice_closed: SDK Telegram держит счёт, повторная оплата того же заказа даёт
         «Окно оплаты уже открыто… закройте окно», хотя окна нет; новый лист получает тот же незавершённый заказ —
         снова busy. Выход — отменить заказ в «Истории платежей» или перезапустить Mini App; экран этого не
         подсказывает. Зависания (F8-2) больше нет.

Вердикт: ПРИНИМАТЬ. Все четыре 🟡 закрыты и не воспроизводятся теми же пробами; 🟢 первого ревью закрыты;
         регрессий уровня 🟡 и выше в новом коде нет. Четыре новых 🟢 можно закрыть позже (F8-11 и F8-14 — вместе
         с проверкой статусов openInvoice на тестовом боте, §14 S5). Красных прогонов, связанных со спринтом 8, нет:
         два единичных падения под нагрузкой стенда (см. «Прогоны») повторно зелёные.
```

### Статусы находок

| Находка | Статус | Доказательство |
|---|---|---|
| 🟡 F8-1 «Вопрос по оплате» → 422 | ✅ закрыта | support: `SUBSCRIPTION_PAYMENT available: True` (`domain/constants.py:22`), шаблон ответа `tpl_payment_check` без сайта и провайдеров; `uv run pytest services/support/tests` — 58/58. Mini App: обход убран, `chosen` учитывает категорию только если support её предлагает (`Support.tsx:112`). Проба B-S: support предлагает — уходит `{category: "SUBSCRIPTION_PAYMENT", subject: "Вопрос по заказу №1001", …}`; не предлагает (`available: false`) — **0 запросов**, «Выберите тему обращения.», в списке только «OTHER»; список не загрузился — запасной список с `SUBSCRIPTION_PAYMENT`. e2e-мок отдаёт категории как support и отвечает 422 на непредложенную |
| 🟡 F8-2 «busy» — вечная фаза «invoice», флаг без сброса | ✅ закрыта (остаток — 🟢 F8-14) | `tg/invoice.ts`: флаг `waiting` живёт только на время ожидания; ожидание кончается колбэком, `invoiceClosed` этого счёта, таймаутом `waitMs` (2 мин), возвратом из фона (+`graceMs`) или `signal`. «busy» и «unknown» → одна проверка заказа и фаза `unsure` с «Проверить оплату» (`purchase.tsx:92`). Проба B-R1: колбэка нет → по таймауту `pay-lost`, одна проверка, «Оплатить» активна, повторная оплата снова открывает счёт (`openInvoice` ×2). Проба B-R3: «Проверить оплату» во время ожидания → «Оплата пока не поступила» → поздний `paid` → автопроверка → «Оплачено». Тесты исполнителя: «уже открыт», нет колбэка + лист заново, возврат из фона + позднее закрытие, строка «Истории платежей» (`billingScreens.test.tsx:372-520`), e2e — 4 новых сценария. Сценарий R1b первого ревью (флаг не сбрасывается, все покупки мертвы) больше не воспроизводится |
| 🟡 F8-3 Намёки на другой канал | ✅ закрыта (остаток — 🟢 F8-12) | RU/UZ: «Покупки за Telegram Stars и продления подписки.», `err.PROVIDER_NOT_ALLOWED` — «Не удалось оформить покупку…»; BFF — «Покупку не удалось оформить»; заметка s8 — «Появилась подписка «Плюс» с оплатой звёздами Telegram…». Свежая сборка Mini App (`vite build` во временный каталог) по шаблонам проекта — **0 совпадений**, новые тексты в бандле есть. Заметка s8, шаблоны ответов и подписи категорий support по тем же шаблонам — 0 совпадений. Новый `services/telegram-bff/test/antiSteering.test.ts`: текст домена «…на сайте — дешевле» не уходит в ответ Mini App. Самопроверка шаблонов (`STEERING_SAMPLES`) — все фразы первого ревью ловятся; нейтральные тексты словарей RU/UZ не ловятся (проба B-R4: из всех строк словарей с «оплат/звёзд/Stars/toʻlov/yulduz» — ни одной) |
| 🟡 F8-4 Красный тест каркаса | ✅ закрыта | `sprint8Skeleton.test.ts:127-131` на HEAD ждёт 401 `SESSION_EXPIRED`; прогон telegram-bff — тест зелёный |
| 🟢 F8-5 Закрытый заказ — тот же ключ | ✅ закрыта | `purchase.tsx:332`: при фазе `closed` ключ сбрасывается. Тест исполнителя (`billingScreens.test.tsx` «Заказ закрыт — оформите заново»): второй `POST` с новым ключом и тем же телом, оплачен новый заказ 1002; e2e «истёкший заказ с новым ключом». Двойной тап и потерянный ответ по-прежнему держат один ключ (регрессии нет) |
| 🟢 F8-6 После входа — всегда «/» | ✅ закрыта | `?return_to=` хранится в записи попытки входа (Redis), в адрес Telegram не уходит, белый список `RETURN_PATH_RE` (`web/index.ts:117`). Проба на `inject` с сырыми query: `%2Forders%2F2042` → `/orders/2042`; CRLF (`%0d%0aSet-Cookie`), `%00`, `%252F%252F…`, `%2F%2F…`, `/ORDERS/…`, арабские цифры, пустое значение, `?x=1`, `%3Fu%3Dname`, `..`, повтор параметра, `return_to[]`, `/%09/evil`, 13 цифр → **«/»**; 12 цифр — допустимо. Ни в одном случае путь не попал в адрес Telegram; в логах нет ни номера заказа, ни «evil». Неудачный вход — по-прежнему `/?login_error=…` (тест исполнителя). Сайт: `returnPathOf` канонизирует путь (`/orders/2042/` → `/orders/2042`, `/orders/02042`, `/orders/%32%30`, `/buy/PLUS`, `//evil`, `../` → «/»), `startLogin("//evil.example")` и `startLogin("/orders/1?name=…")` → голый `/api/auth/start`. e2e: возврат с провайдера с параметрами при истёкшей сессии → вход → `/orders/2042` без параметров |
| 🟢 F8-7 Scope против контракта | ✅ закрыта (как расхождение) | `web.ts` и INTERNAL_API §3, §14 L1 теперь описывают `openid profile` и правило «из `id_token` читается только `id`». Проверка L1 на реальном боте (можно ли сузить до `openid`) — открытый вопрос плана, не дефект |
| 🟢 F8-8 Мелочи сайта | ✅ закрыта | Скрытый `h1` на главной, `aria-label` меню из словаря («Меню» / «Menyu»). Проба склонений: 1 тил / 2 тила / 5, 11, 12, 14 тилов / 21 тил / 22 тила / 101 тил / 111, 112 тилов / 121 тил / 1 000 001 тил; дни и «ИИ-минута/минуты/минут» — так же; группы — NBSP («1 200 тилов»); UZ — одна форма («1 200 til», «1 SI daqiqasi»). Отмена заказа: «Не отменять» — 0 запросов, фокус возвращается на «Отменить заказ»; «Да, отменить» — один запрос. Оговорка: после успешной отмены фокус уходит на `body` (кнопки исчезают) — мелочь доступности, отдельно не выношу |
| 🟢 F8-9 `purchase_available` без кеша | ✅ закрыта | `PurchaseCache` (`routes/billing.ts:147`). Проба на часах: попадание в течение 60 с без вызова, после TTL — новый вызов, сбой помнится 15 с, два одновременных запроса — один вызов billing, `PURCHASE_CACHE_SECONDS=0` — без кеша. Оговорка: проверка, начатая раньше, завершившись позже `GET /v1/billing/catalog`, перезаписывает его свежий признак (проба: `put(true)` во время проверки с `false` → итог `false` до 60 с). Признак — только подсказка кнопки, покупку проверяет billing; отдельно не выношу |
| 🟢 F8-10 Комментарий дашборда | ✅ закрыта | `dashboard.ts:31-38` описывает один вызов сводки и снимок «сейчас» для `active_subscriptions` и `recon_open` |
| Пробелы e2e-моков | ⚠️ закрыты частично | Закрыто: категории support как у сервера и 422 на непредложенную; режимы Telegram `throw_opened`, `no_callback`, `no_callback_paid` и поздний `__tgInvoiceLate`; истечение заказа (`expireUnpaid`); на сайте — `return_to` по белому списку и возврат с провайдера при истёкшей сессии; шаблоны анти-стиринга расширены. Осталось: заглушка Telegram не держит «открытый» счёт после потерянного `invoiceClosed`, как SDK (F8-14 в e2e не виден); мок billing по-прежнему создаёт новый заказ на новый ключ (billing отдаёт тот же незавершённый) и проверяет оферту раньше повтора ключа; межсайтовая цепочка cookie входа на сайте — только unit-тесты |

### Прогоны после исправлений

| Что | Результат |
|---|---|
| Mini App: `tsc --noEmit` | ✅ |
| Mini App: `vitest run` | ✅ 516/516 (31 файл) |
| Mini App: `vite build` во временный каталог + шаблоны `STEERING` проекта по всем файлам сборки | ✅ 0 совпадений; новые тексты («Проверить оплату», «Покупки за Telegram Stars…») в бандле |
| Mini App: Playwright `sprint8.spec.ts`, `profile.spec.ts` | ✅ 27/27 |
| web-pay: `tsc`, `vitest run` | ✅ 24 пройдено, 8 пропущено (`caddy.test.ts` — нет бинарника Caddy) |
| web-pay: Playwright | ✅ 36/36 |
| telegram-bff: `tsc` | ✅ |
| telegram-bff: `vitest run` | ⚠️ 548/549 в общем прогоне: `test/family.test.ts` — `login failed: 503 RATE_LIMIT_UNAVAILABLE` (Redis под нагрузкой: параллельно шли повторное ревью бэкенда, pytest support и Playwright). Отдельный прогон `family.test.ts` — ✅ 14/14. С правками спринта не связано |
| admin-bff: `tsc`, `vitest run` | ✅ 364/364 |
| admin-web: `tsc`, `vitest run` | ✅ 317/317 |
| admin-web: Playwright money-adjustments, money-finance, money-payments, money-tariffs, rbac, layout, a11y | ⚠️ 107/109: `a11y.spec.ts` «#/content/course» и «#/content/lessons/l-01-greetings» не дождались экрана под той же нагрузкой; отдельный прогон — ✅ 2/2 (экраны контента спринтом 8 не менялись) |
| support: `uv run pytest services/support/tests` | ✅ 58/58 |
| Пробы повторного ревью | Mini App — 6 (B-R1…B-R5, B-S) + проверка сборки и текстов s8/support; telegram-bff — 3 (`return_to` на 16 сырых query, `returnPathOf`, `PurchaseCache`); web-pay — 3 (склонения, путь возврата, подтверждение отмены) |

### Проверено на регрессии

**Ожидание счёта Stars (F8-2)**
- Таймаут без вестей от Telegram (проба B-R1, `waitMs` уменьшен) — одна проверка заказа, «Telegram не сообщил…», кнопка «Оплатить» активна, следующий счёт открывается. Возврат из фона (`deactivated` → `activated`) — через `graceMs` то же; поздний колбэк выигрывает, если пришёл в эти 1,5 с.
- «Уже открыт» (`WebAppInvoiceOpened`) — «Окно оплаты уже открыто…», без спиннера; «Проверить оплату» — опрос до 15 с, оплачено → «Оплачено».
- «Проверить оплату» во время ожидания останавливает ожидание (`signal`), освобождает флаг — счёт можно открыть снова; позднее закрытие после «Оплата пока не поступила» ловится подпиской `onInvoiceClosed` (проба B-R3). Двойной тап по-прежнему не открывает два счёта (`waiting` → `busy`).
- «История платежей»: то же поведение в строке; заказ закрылся во время оплаты — список перечитан, «Оплатить» у него пропадает (тест исполнителя).
- Учёба, дети и подростки без изменений: плашки, детский профиль без цен и кнопок, подросток без согласия — те же прогоны зелёные.

**Анти-стиринг**
- Ни один текст продукта не содержит намёков: словари RU/UZ, свежая сборка, ответы BFF канала Mini App (включая подмену текста домена), заметка s8, шаблоны и подписи support. Расширенные шаблоны не ловят нейтральные фразы («Отключить можно здесь или в настройках Telegram», «Оплата звёздами работает в приложении Telegram», «TilHero ichidagi…», «TilHero ilovasida…») — проверено и в самопроверке теста, и в пробе на всех строках словарей. Единственное «лишнее» срабатывание из пробы — «Здесь пока нет оплат.», такой строки в продукте нет; перестраховка допустима. Пропуски — 🟢 F8-12.

**Новый Idempotency-Key после закрытого заказа (F8-5)** сбрасывается только при фазе `closed`; потерянный ответ, 503 `STARS_UNAVAILABLE`, «Проверить оплату» и повтор после `busy`/`lost` держат прежний ключ (тот же заказ, тот же счёт).

**Кеш `purchase_available` (F8-9)** — на пару «аккаунт + профиль», детский профиль не кешируется (всегда false), значение не зависит от языка; оговорка о гонке — в таблице.

**Возврат после входа на сайт (F8-6)** — открытого перенаправления, кодированных обходов, CRLF и ПДн нет (таблица). Номер заказа и код товара — в записи Redis попытки входа на 10 минут, как разрешено §3.

**Склонения и тексты сайта (F8-8)** — RU по правилам 1/2–4/5–20, 11–14 и 111–114 — «много»; UZ — одна форма; NBSP-группы в количествах, суммах и в Mini App одинаковы.

**Поддержка без обхода (F8-1)** — Mini App отправляет только категорию из списка support; список недоступен — запасной список (в нём теперь есть `SUBSCRIPTION_PAYMENT`, support её принимает).

**«Платёж без заказа» (admin)** — `AdminOrderPurpose` в контракте; кодек admin-bff строгий: `purpose` вне перечня — 503, `unmatched` не у Stars или не `paid/refunded` — 503, `ref_order_id` у продажи или на себя — 503; billing прошлой версии без полей — `sale`/`null` (`C.fallback` подставляет только при отсутствии поля, не при неверном значении). admin-web: пометка в списке и карточке, ссылка на исходный заказ, «Исходный заказ не найден» без ссылки, возврат — тем же «Возвратом», текст `STARS_PAYER_UNKNOWN` переведён. Ученику такие заказы не видны: billing отдаёт ученику только `purpose = sale` (`services/billing/src/tilhero_billing/domain/orders.py:298, 304-306`) — «История платежей» Mini App и сайт не меняются.

**Статус массовой выдачи пробного (admin)** — `running` блокирует повторный запуск (кнопка недоступна, подсказка), прогресс и время видны, `failed` — «продолжится с места остановки»; billing повтор (с любым ключом) второй проход не запускает и аудит пишет только при старте прогона (`services/billing/src/tilhero_billing/api/admin.py:404-428`); e2e `money-tariffs.spec.ts:105` — одна запись аудита на запуск и обновление. Оговорки — 🟢 F8-13.

### Новые находки

---
**🟢 F8-11 [Mini App, оплата Stars] Позднее закрытие счёта, пришедшее во время единственной проверки после «unknown», теряется**

Уверенность: ✅ (проба B-R2). 📍 `apps/telegram-miniapp/src/screens/billing/purchase.tsx:60-68` и `:145`: после «unknown» экран сначала уходит в `checking` (одна проверка заказа), а подписка на поздние закрытия `onInvoiceClosed` включается только в фазе `unsure`. Колбэк `openInvoice` после окончания ожидания уходит лишь текущим подписчикам `lateClosed` (`tg/invoice.ts`), событие `invoiceClosed` — тоже.

**Доказательство.** Возврат из фона → через `graceMs` проверка заказа (ответ billing задержан, заказ ещё `pending`) → в это время Telegram вызывает колбэк `"paid"` и шлёт `invoiceClosed` → проверка возвращает `pending` → итог `pay-lost` «Telegram не сообщил, чем закончилась оплата…», запросов заказа — 1, автопроверки нет.

**Сценарий.** На медленной сети ученик возвращается из приложения покупки Stars, оплачивает в окне счёта в первые секунды — экран просит «Проверить оплату», хотя Telegram уже сообщил об оплате. Денег не касается: «Проверить оплату» находит оплату. **Рекомендация:** подписываться на поздние закрытия с момента «unknown» (в фазах `checking` после него и `unsure`) или запоминать позднее закрытие до перехода в `unsure` и сразу проверять.
---

---
**🟢 F8-12 [Анти-стиринг, автотесты] Шаблоны не ловят часть намёков без опорных слов**

Уверенность: ✅ (проба B-R4). 📍 `apps/telegram-miniapp/test/antiSteering.test.ts:24-39` и копия в `services/telegram-bff/test/fakeBilling.ts` (`STEERING_HINTS`).

**Доказательство.** Не ловятся: «Только Stars», «В Mini App оплата — Telegram Stars», «В этом приложении оплата — звёздами», «Купить можно и без Telegram», «Оплатить картой можно в другом месте», «Bu yerda faqat Stars», «Telegramdan tashqarida arzon». Ловятся: «Оплата только звёздами Telegram.», «Здесь можно оплатить только звёздами», «В TilHero оплата — только звёздами», «Внутри Telegram оплата только звёздами», «Ilovada faqat yulduzlar bilan toʻlanadi», «Faqat Telegram Stars orqali».

**Последствия.** Сейчас таких текстов в продукте нет; риск — будущий текст пройдёт CI. **Рекомендация:** добавить `только\s+stars`, `в\s+(?:этом\s+)?(?:приложении|mini\s*app)\s*[—–-]?\s*(?:\p{L}+\s+){0,3}оплат`, `в\s+другом\s+месте`, `без\s+telegram`, `faqat\s+stars`, `tashqari`; держать одну копию шаблонов (сейчас их две — Mini App и telegram-bff, плюс e2e).
---

---
**🟢 F8-13 [admin-web, «Тарифы»] Статус выдачи пробного — только в состоянии страницы; «Обновить статус» — привилегированная команда**

Уверенность: ✅ по коду. 📍 `apps/admin-web/src/screens/money/TariffsPage.tsx:93-94` — прогресс в `useState`, после перезагрузки или в другом окне блока нет, кнопка «Пробный всем 14+» снова активна (billing защитит от второго прохода). `TariffsPage.tsx:134-153` — «Обновить статус» повторяет `POST …/trials:grant-all` (route со step-up, `services/admin-bff/src/routes/billing.ts:245`) с новым Idempotency-Key после каждого ответа: при истёкшем step-up обновление статуса просит TOTP.

**Последствия.** Оператор не видит идущую выдачу после обновления страницы и для «посмотреть прогресс» выполняет привилегированную команду. Аудит не засоряется (billing пишет его только при старте прогона). **Рекомендация:** `GET …/trials:grant-all` (или `…/trials/run`) с `billing.read` — статус при загрузке «Тарифов» и для «Обновить статус».
---

---
**🟢 F8-14 [Mini App, оплата Stars] Потерян `invoice_closed`: тот же заказ нельзя оплатить снова, экран просит «закрыть окно», которого нет**

Уверенность: ✅ (проба B-R5); поведение SDK — вероятно, по исходнику `telegram-web-app.js` и комментарию самого `tg/invoice.ts` («SDK Telegram ещё держит этот счёт»): счёт освобождается только по событию `invoice_closed`.

📍 `tg/invoice.ts` (исключение «Opened» → `busy`), `purchase.tsx:92`, текст `bill.pay.busy`. billing на новый ключ того же товара отдаёт тот же незавершённый заказ (`services/billing/src/tilhero_billing/domain/orders.py:258-264`) — ссылка, а значит и счёт в SDK, те же.

**Доказательство.** Заглушка, как SDK: `openInvoice` запоминает slug и бросает `WebAppInvoiceOpened` на повтор, `invoice_closed` не приходит. Ожидание → по таймауту «lost» → «Оплатить» → «Окно оплаты уже открыто. Завершите оплату или закройте окно…»; лист закрыт и открыт снова → тот же заказ → снова то же сообщение.

**Сценарий.** Тот самый случай F8-2 (клиент Telegram не прислал закрытие): экран больше не висит, другие товары покупаются, но этот товар — нет, пока заказ не истечёт (`stars_order_ttl_minutes`, 60 мин) или ученик сам не догадается отменить заказ в «Истории платежей» либо перезапустить Mini App. Текст ведёт в тупик («закройте окно»). **Рекомендация:** если `busy` пришёл на счёт, ожидание которого уже кончилось «unknown» (или повторно подряд), — текст «Окно оплаты не отвечает. Перезапустите TilHero или отмените заказ и оформите заново» и кнопка «Отменить заказ» (`POST …/cancel` → новый заказ и новый счёт). В e2e — режим заглушки, держащий slug, как SDK.
---

### Вердикт повторного ревью

**Принимать.** 🟡 F8-1…F8-4 закрыты: каждую находку я воспроизвёл заново тем же сценарием (или более жёстким), и она больше не воспроизводится. 🟢 F8-5…F8-10 закрыты (F8-7 — синхронизацией контракта; проверка L1 на реальном боте остаётся вопросом плана). В новом коде — ожидание счёта Stars, расширенный анти-стиринг, ключ после закрытого заказа, кеш `purchase_available`, возврат после входа на сайт, склонения, поддержка без обхода категории, «Платёж без заказа», статус массовой выдачи пробного — регрессий уровня 🟡 и выше нет. Открыто четыре 🟢 (F8-11…F8-14), их можно закрыть после мержа; F8-11 и F8-14 разумно закрыть вместе с проверкой статусов `openInvoice` и событий `deactivated`/`activated` на тестовом боте (§14 S5) до включения продаж.

---

## Закрытие F8-11…F8-14 (релиз 8.1 «Продажи звёздами», 29.11.2026)

Исполнитель релиза 8.1, ветка `release/8.1-stars` (от `main`, 32ac544). Анти-стиринг не ослаблен: шаблоны расширены,
проверка сборки `dist/` (`ANTI_STEERING_REQUIRE_DIST=1`) — зелёная.

| Находка | Статус | Что сделано | Тесты |
|---|---|---|---|
| 🟢 F8-11 Позднее закрытие счёта во время проверки после «unknown» | ✅ закрыта | `screens/billing/purchase.tsx`: с момента, когда исход счёта стал неизвестен («unknown» — таймаут, возврат из фона; «уже открыт»; «застрял»; «Проверить оплату»), до следующего запуска оплаты экран слушает поздние закрытия (`watchLate`, подписка привязана к `AbortController` запуска) — и во время единственной проверки заказа. Первое пришедшее закрытие останавливает идущую проверку и обрабатывается как пришедшее вовремя (`afterClose`): `paid` / `pending` — опрос до оплаты, `cancelled` — «Оплата не завершена…» и «Оплатить снова». Подписка «только в фазе unsure» убрана | vitest `billingScreens.test.tsx`: «review F8-11: «paid» from Telegram comes while the one check after «unknown» is going…» и «…«Проверить оплату» while waiting, then Telegram reports «cancelled»…» (оба падают на коде до исправления); Playwright `sprint8.spec.ts`: «ревью F8-11: закрытие счёта пришло, пока идёт проверка…» |
| 🟢 F8-12 Шаблоны анти-стиринга без опорных слов | ✅ закрыта | Одна копия шаблонов — `packages/contracts/anti-steering.json` (`patterns` с группами `names` / `hints`, `samples` — что обязано ловиться, `neutral` — тексты продукта, которые ловиться не должны); её читают `apps/telegram-miniapp/test/antiSteering.test.ts` (исходники, `public/`, словари, `dist/`), `apps/telegram-miniapp/e2e/sprint8.spec.ts` (текст экранов; плюс любое «сайт» / «sayt» / «click») и `services/telegram-bff/test/fakeBilling.ts` (`STEERING_HINTS` = группа `hints`). Добавлено: `только Stars`, `в этом приложении / в Mini App … оплат`, `в другом месте`, `без Telegram`, `оплат… вне Telegram` (только с «оплат/куп»: в исходниках «вне Telegram» — про запуск вне клиента), `faqat Stars`, `Telegram… / ilova… tashqari` («Limitdan tashqari» в словаре — не ловится) | все 7 фраз F8-12 — в `samples` и ловятся (Mini App и telegram-bff); `neutral` — без срабатываний; словари RU/UZ, исходники и `dist/` — чисто |
| 🟢 F8-13 Статус выдачи пробного только в состоянии страницы | ✅ закрыта | billing `GET /internal/v1/admin/billing/trials:grant-all` (billing.read, без step-up) → `{enabled: TRIAL_ON_ENFORCEMENT, run}`; admin-bff `GET /admin/v1/billing/trials:grant-all` (кодек `TRIALS_STATE`, контракт `admin.ts` `TrialsGrantState`); admin-web «Тарифы»: статус читается при загрузке (виден после перезагрузки и в другом окне), «Обновить статус» — этот GET (без TOTP и без повтора команды), кнопка «Пробный всем 14+» недоступна при `running` и при выключенном `TRIAL_ON_ENFORCEMENT` (подсказка) | pytest `services/billing/tests/test_release_81.py::test_trials_grant_status_is_a_read`; vitest admin-bff `billing.test.ts` (32 маршрута, GET — billing.read без step-up и ключа, испорченный ответ → 503), `routes.test.ts`; Playwright admin-web `money-tariffs.spec.ts`: фоновая выдача (одна команда, статус — GET), «уже идёт (другое окно, перезагрузка)», «выключен в billing» |
| 🟢 F8-14 Потерян `invoice_closed`: тот же заказ не оплатить | ✅ закрыта | `tg/invoice.ts`: новый исход `stuck` — «уже открыт» для ссылки, ожидание которой уже кончилось без сообщённого закрытия, или «уже открыт» второй раз подряд (ссылки, которые SDK может держать, — `held`; любое сообщённое закрытие ссылку освобождает). Экран: «Окно оплаты не отвечает. Если вы не оплатили, отмените заказ и оформите покупку заново или перезапустите TilHero.» (UZ — латиницей) вместо «закройте окно»; в листе покупки — «Проверить оплату» и «Отменить заказ» (`POST …/cancel` → «Заказ закрыт — оформите заново» → «Оплатить» с новым ключом — новый заказ и новая ссылка); в «Истории платежей» — тот же текст, отмена — своей кнопкой строки. Заказ оплатили, пока отменяли, — проверка находит оплату. e2e: режим заглушки Telegram `hold` держит ссылку, как SDK | vitest `billing.test.ts` (tg/invoice: busy → stuck; unknown → stuck; позднее закрытие освобождает ссылку), `billingScreens.test.tsx` («review F8-14: Telegram lost the close…», «…in «История платежей»»); Playwright `sprint8.spec.ts`: «ревью F8-14: Telegram потерял закрытие и держит счёт…» (снимок `s8_15_invoice_stuck`) |

Остаётся вне кода: значения статусов `openInvoice` и поведение `deactivated` / `activated` на реальных клиентах —
проверить на тестовом боте (§14 S5, DEPLOYMENT §13 «До выкладки» п. 2); источник истины — billing.
