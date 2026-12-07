# tts — серверная озвучка (релиз 4.1, китайский — спринт 10, узбекский — спринт 11) и распознавание речи (релиз 5.1)

Озвучивает фразы контента в MP3 для Mini App (через telegram-bff) — английские (Piper), китайские (Kokoro, спринт 10) и
узбекские (движок за интерфейсом, модель выбирает владелец — спринт 11):
- аудирование теста на уровень;
- «Прослушать» в разговоре с персонажем;
- медиа без аудиофайла.

**Зачем.** Раньше фразы озвучивал синтез речи устройства (Web Speech). Во встроенном браузере Telegram на Android его нет: кнопка не играла. На iOS звук шёл по тихому каналу, громкость телефона на него не действовала. MP3 играет в `HTMLAudioElement` через динамик на обеих платформах.

| | |
|---|---|
| Порт | 8115 (приватный, без публичного домена) |
| Движок | [Piper](https://github.com/rhasspy/piper) (MIT), CPU, `onnxruntime` → MP3 (`lameenc`, 64 кбит/с, моно) |
| Голоса | en-US — `en-us-ryan-high` (мужской), en-GB — `en-gb-southern_english_female-low` (женский); выбор владельца 19.11.2026. Скачиваются при сборке образа (Dockerfile, rhasspy/piper v0.0.2) и сверяются по SHA-256 |
| Кеш | Redis, ключ `tts:v1:<голос>:<скорость>:<sha256 текста>`, TTL 30 дней — фразы контента одинаковы у всех учеников, синтез один раз |
| Без БД и шины | только Redis |
| Распознавание (5.1) | [faster-whisper](https://github.com/SYSTRAN/faster-whisper) (MIT), CPU, CTranslate2 `int8`, модель `Systran/faster-whisper-base.en` в образе (`/app/asr/base.en`) — для оценки произношения (ai-gateway) |
| Узбекский (спринт 11, релиз 11.1) | движок за интерфейсом `tilhero_tts.uz`: удалённый сервис синтеза [`tts-uz`](../tts-uz/README.md) (`TTS_UZ_ENGINE=remote`, по умолчанию; с релиза 11.1 — SpeechT5-uz + HiFi-GAN, голоса `uz-UZ` / `uz-UZ-m`), `fake` (стенд, CI) или адаптер модели в процессе; постоянное хранилище звука на томе (`TTS_UZ_STORE_DIR`), автопрогрев (`TTS_UZ_AUTOWARM`); по умолчанию выключен (`TTS_UZ_ENABLED=false`, К7) |
| Китайский (спринт 10) | [Kokoro-82M v1.1-zh](https://huggingface.co/hexgrad/Kokoro-82M-v1.1-zh) (Apache-2.0), ONNX-экспорт [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx) (MIT) релиз `model-files-v1.1`, ONNX Runtime CPU → MP3 24 кГц; G2P — китайский фронтенд misaki 0.9.4 (Apache-2.0, перенесён в `tilhero_tts/zh_g2p`). Голоса `zh-CN` — `zf_001` (женский), `zh-CN-m` — `zm_010` (мужской) |

## API

`POST /internal/v1/speech` (вызывающий — только **telegram-bff**, внутренний JWT) — тело `SpeechRequest` из bff.ts:
```json
{"text": "Excuse me, where is the train station?", "variant": "en-US", "speed": "normal"}
```
- **200 `audio/mpeg`** — заголовки `Cache-Control: private, max-age=86400`, `X-TTS-Cache: hit|miss`.
- **422 `TEXT_INVALID`** — пусто или больше 400 знаков после схлопывания пробелов, управляющие символы; для `en-*` —
  нет латиницы; для `zh-CN` / `zh-CN-m` (спринт 10) — нет иероглифов, есть латиница (в т. ч. пиньинь) или кириллица.
- **503 `SPEECH_UNAVAILABLE`** — синтез не удался (таймаут 12 с). Клиент тогда откатывается на синтез устройства.
- **503 `VOICE_UNAVAILABLE {variant}`** (спринт 10) — голос языка недоступен: китайский выключен (`TTS_ZH_ENABLED=false`)
  или модель Kokoro не загрузилась. Клиент — синтез устройства.
- **401 / 403** — нет токена или чужой вызывающий.

`speed: slow` — `length_scale` 1,2: для детей 6–13 и повторного прослушивания; у китайского — скорость Kokoro 0,8
(`TTS_ZH_SPEED_SLOW`).

### Китайский (спринт 10, К12, INTERNAL_API §5)
```json
{"text": "请问，火车站怎么走？", "variant": "zh-CN", "speed": "normal"}
```
- Варианты `zh-CN` (женский `zf_001`) и `zh-CN-m` (мужской `zm_010`) — образцы карточки модели (`HEARME_zf_001`,
  `HEARME_zm_010`; оценок качества отдельных голосов в карточке нет; 100 дикторов LongMaoData). Все голоса лежат в
  `voices-v1.1-zh.bin` — другой голос: `TTS_VOICE_ZH_CN` / `TTS_VOICE_ZH_CN_M` без пересборки.
- Конвейер: текст → цифры в иероглифы (cn2an) → сегментация jieba → пиньинь pypinyin (+ словарь фраз pypinyin_dict) →
  тоновые сандхи (不, 一, третий тон, лёгкий тон) и эрхуа → фонемы словаря v1.1 (бопомофо + цифры тонов) → Kokoro →
  пик 0,95 → 150 мс тишины + MP3 (64 кбит/с, моно, 24 кГц). Вывод G2P совпадает с `misaki.zh.ZHG2P(version="1.1")`
  (misaki объявляет Python < 3.13 — код перенесён, логика не менялась; проверено на 43 фразах).
- Кеш — как у английского, голос в ключе — «модель:голос» (`tts:v1:kokoro-v1.1-zh:zf_001:normal:<sha256>`): смена
  модели не отдаёт звук прежней. Английский ключ не изменился.
- Модель грузится при старте вместе с Piper. Сбой загрузки Kokoro (нет файла, не тот словарь, нет голоса) не
  останавливает сервис (ревью бэкенда 🟡4): английская озвучка и распознавание работают, китайский — 503
  `VOICE_UNAVAILABLE`; готовность (`/health/ready`) — по английскому, состояние китайского — `GET /health/voices`
  (`{en, zh: ok | disabled | failed, zh_pinyin_hints: {state, items, version, …}}`). `TTS_ZH_ENABLED=false` — то же с
  `zh: disabled`.
- Авторский пиньинь (ревью фронтенда M10-2): G2P читает многочтения не так, как в контенте (长 cháng → zhǎng, 还 huán →
  hái, 教 jiāo → jiào, 只 zhī → zhǐ, 塔什干 …gān → gàn). tts берёт у catalog (`GET /internal/v1/tts/pinyin-hints`,
  `CATALOG_URL`) тексты опубликованного китайского контента с чтением автора по иероглифам и обновляет их по ETag раз
  в `TTS_ZH_HINTS_REFRESH_SECONDS`. Точное совпадение текста (после нормализации пробелов) → фонемы из слогов автора
  (pypinyin `tone_convert` → та же таблица фонем; сандхи третьего тона — как у G2P, 一 / 不 и лёгкий тон — как
  написаны), иначе — G2P. Ключ кеша такого текста — с версией подсказки (`…:<sha256>:py<digest>`): звук прежнего чтения
  не отдаётся; у текстов без подсказки ключ прежний. Заголовок `X-TTS-Reading: content | g2p` (только zh; BFF его не
  пересылает). Нет CATALOG_URL или catalog недоступен — G2P (или последние загруженные подсказки).
- Прогрев кеша после выкладки (К19) — `scripts/warm_zh.py` (слова, примеры, задания, реплики сценариев и наборы
  китайского сида; реплики — голосом персонажа; повтор безопасен — hit). Перед прогревом — `GET /health/voices`:
  китайский голос недоступен или подсказки чтения не загружены — выход 2 (`--allow-g2p` — прогреть по G2P); в итоге —
  `reading` (content / g2p):
  ```
  railway run --service telegram-bff -- uv run --offline python services/tts/scripts/warm_zh.py \
      --url http://tts.railway.internal:8115            # ключ — INTERNAL_JWT_PRIVATE_KEY telegram-bff
  uv run --offline python services/tts/scripts/warm_zh.py --dry-run   # только посчитать тексты
  ```
- Ресурсы (замер в песочнице, 2 vCPU Xeon 2,1 ГГц, без файлов модели): загрузка G2P 2,6 с (холодный старт),
  G2P фразы ≤ 3 мс; память G2P ≈ +370 МБ (jieba ≈ 100, pypinyin ≈ 40, словарь фраз ≈ 215 — `TTS_ZH_LARGE_PINYIN=false`
  экономит ≈ 200 МБ ценой точности: «学生» → xuéshēng вместо xuésheng), модель fp32 — ещё ≈ 350–450 МБ. Время синтеза
  Kokoro — `TTS_TEST_KOKORO_DIR=<каталог> pytest -s services/tts/tests/test_tts_kokoro.py` (в песочнице модели нет).

`POST /internal/v1/recognize?language=…` (спринт 10): распознавание — только английский; `language` не обязателен
(`en`, `en-US`, `en-GB` — как без него), иной (`zh-CN`…) — **422 `LANGUAGE_NOT_SUPPORTED {language}`**.

`POST /internal/v1/recognize` (релиз 5.1; вызывающий — только **ai-gateway**) — распознавание записи для оценки
произношения (решение владельца 20.11.2026: свой сервер вместо Azure; ai-gateway сравнивает слова с эталоном). Тело —
`audio/wav` (PCM 16 бит, моно, 16 000 Гц, 0,5..15 с, ≤ 600 000 байт), эталон сюда **не передаётся**.
```json
{"text": "Good morning I have a reservation", "words": [{"word": "Good", "start_ms": 0, "end_ms": 420, "probability": 0.97}],
 "duration_ms": 2400, "model": "faster-whisper-base.en"}
```
- Тишина или неразборчивая речь — `200` с пустыми `text` и `words` (не ошибка: ai-gateway ответит «не удалось оценить»).
- **422 `AUDIO_INVALID {reason: format | too_short | too_long | too_large}`** — не RIFF/WAVE PCM 16 бит моно 16 кГц, не
  `audio/wav`, < 0,5 с, > 15 с, > 600 000 байт. Тело больше общего лимита сервисов (256 КиБ, `tilhero_common.app`)
  читает `AudioBodyMiddleware` — только этот маршрут.
- **503 `RECOGNITION_UNAVAILABLE`** — распознавание не удалось или не уложилось в `ASR_TIMEOUT_SECONDS` (вместе с
  ожиданием очереди).

Параметры faster-whisper: `language="en"`, `beam_size` = `ASR_BEAM_SIZE`, `word_timestamps=True`, `vad_filter=True`,
`temperature=0` (без повторов с «разогревом» — предсказуемое время), `condition_on_previous_text=False`, **без
`initial_prompt`**: эталон не подсказывается, иначе модель «исправит» произношение и пропущенные или искажённые слова
не будут видны. Не больше `ASR_CONCURRENCY` распознаваний сразу (CPU): место в очереди освобождается, когда поток
распознавания действительно закончил (после таймаута он досчитывает — второе распознавание не стартует параллельно).
Модель грузится при старте — без неё сервис не стартует (как с голосами Piper). Аудио — только в памяти на время
запроса; в лог — длительность, число слов, задержка и модель (без текста).

**Модель в образе** (Dockerfile, стадия `asr`): файлы `config.json`, `model.bin`, `tokenizer.json`, `vocabulary.txt` с
`https://huggingface.co/<ASR_REPO>/resolve/<ASR_COMMIT>/<файл>`, коммит закреплён (`3d3d5dee…be6c`). SHA-256 — build-arg
`ASR_SHA256_CONFIG`, `ASR_SHA256_MODEL`, `ASR_SHA256_TOKENIZER`, `ASR_SHA256_VOCABULARY`: заданы — сверяются (иначе
сборка падает); не заданы — `sha256sum` печатается в лог сборки («ASR_SHA256 not pinned …»), суммы закрепляются
следующим коммитом (со стенда разработки Hugging Face недоступен). Модель `small.en` — тем же механизмом: build-arg
`ASR_MODEL=small.en`, `ASR_REPO=Systran/faster-whisper-small.en`, `ASR_COMMIT=<коммит>` и её суммы (точнее, ~3× медленнее
на CPU). В рантайме `HF_HUB_OFFLINE=1` — сети к Hugging Face не нужно.

**Kokoro в образе** (спринт 10, Dockerfile, стадия `kokoro`): `kokoro-v1.1-zh.onnx` (fp32, 326 МБ; build-arg
`KOKORO_MODEL` — `.fp16.onnx` 164 МБ / `.int8.onnx` 114 МБ) и `voices-v1.1-zh.bin` (53 МБ) из
`https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/`. SHA-256 — build-arg
`KOKORO_SHA256_MODEL`, `KOKORO_SHA256_VOICES`: заданы — сверяются; **пока не заданы** (со стенда разработки GitHub
Releases недоступен) — суммы печатаются в лог сборки («KOKORO_SHA256 not pinned …»), их нужно закрепить в Dockerfile
следующим коммитом (файл модели в релизе уже однажды заменяли). Рост образа ≈ +0,5 ГБ (модель и голоса ≈ 380 МБ,
jieba / pypinyin / pypinyin_dict / espeakng-loader ≈ 110 МБ): ≈ 1,0–1,1 → ≈ 1,5–1,6 ГБ (fp16 — ≈ 1,4, int8 — ≈ 1,35).

### Узбекский (спринт 11, INTERNAL_API §6, уточнения 4–6, К6, К7)
```json
{"text": "Salom! Oʻzbekistonga xush kelibsiz.", "variant": "uz-UZ", "speed": "normal"}
```
Модель выбрана владельцем 07.12.2026 — SpeechT5-uz + HiFi-GAN в отдельном сервисе `tts-uz` (релиз 11.1,
`docs/sprint11/VOICE-DECISION.md`); tts по-прежнему зависит не от модели, а от интерфейса `UzSynthesizer`
(`tilhero_tts/uz/base.py`): движок получает текст в каноне апострофов, голос и скорость и возвращает PCM 16 бит или
MP3; MP3 собирается общим путём (моно, пик 0,95, 150 мс тишины, 64 кбит/с).
- Варианты `uz-UZ` и `uz-UZ-m` (уточнение 6): голоса — `TTS_VOICE_UZ_UZ`, `TTS_VOICE_UZ_UZ_M`; у модели с одним
  диктором оба пусты (голос движка по умолчанию) или `uz-UZ-m` не задан — звучит голос `uz-UZ`, ключ кеша — по
  фактическому голосу (один файл на оба варианта).
- Текст: NFC → канон апострофов `tilhero_common.uz.canon()` (любой из `' ‘ ’ ` ´ ʻ ʼ` по позиции: после o/g — `ʻ`,
  иначе — `ʼ`; явный тутук `moʼjiza` сохраняется) → пробелы → ≤ 400 знаков; нужна латинская буква, кириллица и
  иероглифы — **422 `TEXT_INVALID`**. «O'zbek» и «Oʻzbek» — один ключ и один звук.
- Ключ кеша и хранилища: `tts:v1:<модель>:<голос>:<скорость>:<sha256>` (модель — `TTS_UZ_MODEL`, голос `default` —
  голос движка по умолчанию): смена модели или голоса не отдаёт звук прежней.
- **Порядок ответа:** Redis (горячий кеш, 30 дней) → постоянное хранилище (том, без срока; найденное кладётся и в
  Redis) → живой синтез (если `TTS_UZ_LIVE=true`) в очереди `TTS_UZ_CONCURRENCY` не дольше
  `TTS_UZ_LIVE_TIMEOUT_SECONDS` (4 с; с релиза 11.1 ждущий живой запрос получает место в очереди раньше прогрева —
  `uz/gate.py`). Заголовки: `X-TTS-Cache: hit | miss`, `X-TTS-Source: redis | store | live`
  (BFF их не пересылает). Живой синтез в хранилище **не** пишет — только в Redis.
- Ошибки (Mini App при любой из них — голос устройства по префиксу `uz`, иначе кнопки нет, К7):
  - **503 `VOICE_UNAVAILABLE {variant}`** — `TTS_UZ_ENABLED=false`; движок не загрузился или сервис синтеза не отвечает
    (готовый звук из Redis и хранилища при этом отдаётся — его ключ от модели);
  - **503 `VOICE_NOT_PREPARED {variant}`** — текст не озвучен заранее, а живой синтез выключен (`TTS_UZ_LIVE=false`)
    или не уложился в лимит. Уже идущий синтез досчитывается и ложится в Redis (следующий тап играет сразу); ещё ждущий
    очереди — снимается. Одинаковые запросы ждут один синтез;
  - **503 `SPEECH_UNAVAILABLE`** — синтез не удался (сбой модели, чужая модель в ответе сервиса синтеза).

`POST /internal/v1/speech/prepare` (вызывающий — telegram-bff; им пользуется только скрипт прогрева) — то же тело,
только `uz-*` (иначе 422): синтез **без живого лимита** (очередь + `TTS_UZ_PREPARE_TIMEOUT_SECONDS`, 60 с) →
постоянное хранилище и Redis → **200 `{stored: true, cache: "hit" | "miss", ms}`** (`hit` — уже было в хранилище или в
Redis: перенесено без синтеза). **507 `STORE_FULL`** — запись превысила бы `TTS_UZ_STORE_MAX_MB` (звук остаётся в
Redis); **503 `STORE_UNAVAILABLE`** — хранилища нет (`TTS_UZ_STORE_DIR` пуст) или том недоступен; 503
`VOICE_UNAVAILABLE` / `SPEECH_UNAVAILABLE` — как выше (`SPEECH_UNAVAILABLE` и на таймаут прогрева: досчитанный звук
ляжет в Redis, повтор прогрева перенесёт его в хранилище).

**Постоянное хранилище** (`tilhero_tts/store.py`, уточнение 5): `<TTS_UZ_STORE_DIR>/<модель>/<голос>/<скорость>/
<sha256[:2]>/<sha256>.mp3`; запись атомарна (временный файл → fsync → rename; недописанные `*.tmp` удаляются при
старте), текстов в хранилище нет. Открывается при старте всегда (и при выключенном голосе): нет каталога — `off`,
каталог не пишется — `error` (озвучка работает через Redis и живой синтез). Объём — по замеру V (MP3 64 кбит/с: слово
≈ 6–10 КБ, фраза 10 слов ≈ 30–40 КБ; весь курс A0–B1 одним голосом и скоростью — порядка 50–100 МБ).

`GET /health/voices` += `"uz": "ok" | "disabled" | "failed"` (удалённый движок — ответ `GET /health/ready` его сервиса,
держится 15 с), `"uz_store": {"state": "ok" | "off" | "error", "files", "bytes", "model"}` — без текстов.

**Движок** — `TTS_UZ_ENGINE` (`tilhero_tts/uz/__init__.py`): `remote` (по умолчанию) — сервис синтеза; `fake` —
детерминированный тон (стенд e2e, CI; в stage/prod запрещён); иное имя — адаптер модели в процессе tts
`tilhero_tts/uz/<engine>.py` (поток V; база `PcmUzSynthesizer`, фабрика `create(settings)`). Сбой загрузки движка не
фатален (как Kokoro): английский, китайский и распознавание работают, `uz: failed`. `TTS_UZ_MODEL` обязателен для
всех движков, кроме fake (он в ключе кеша).

#### Контракт удалённого движка (сервис синтеза `tts-uz`)
Рекомендация стенда V: тяжёлая модель (torch, 4–6 ГБ памяти, долгий синтез на CPU) — в отдельном внутреннем сервисе,
чтобы не отнимать CPU и память у английского, китайского и распознавания; свой лимит памяти, перезапуск и масштаб.
- **Запрос:** `POST <TTS_UZ_ENGINE_URL>/internal/v1/synthesize`, заголовок `X-Internal-Token` — внутренний JWT
  (EdDSA, издатель `tts`, aud `tts-uz`, срок ≤ 60 с; `tilhero_common.http_client`, как все внутренние вызовы);
  `Accept: audio/wav, audio/mpeg`; тело JSON:
  ```json
  {"text": "Oʻqituvchi keldi.", "voice": "uz-UZ-m", "speed": 0.85}
  ```
  `text` — нормализованный текст в **каноне апострофов** (`oʻ gʻ` — U+02BB, тутук — U+02BC, ≤ 400 знаков; цифры как в
  контенте): перевод в написание модели (ASCII `'` и т. п.) и чисел в слова — забота сервиса синтеза (`textnorm.py`
  стенда V); `voice` — голос модели или `null` (голос по умолчанию); `speed` — множитель (`TTS_UZ_SPEED_NORMAL` 1,0 /
  `TTS_UZ_SPEED_SLOW` 0,85; модель без скорости его не учитывает). **tts-uz (релиз 11.1):** голоса `uz-UZ` (`null`) и
  `uz-UZ-m` — у tts `TTS_VOICE_UZ_UZ=uz-UZ`, `TTS_VOICE_UZ_UZ_M=uz-UZ-m`; текст ≤ 200 знаков (как `/speech/prepare`;
  длиннее — 422, tts → `SPEECH_UNAVAILABLE`); ответ — WAV 16 кГц; `X-TTS-Model` —
  `speecht5-uz-<коммит>.hifigan-<коммит>.xv-<голос>-<голос>` (печатается в лог сборки tts-uz: `TTS_UZ_MODEL=…`).
- **Ответ 200:** `audio/wav` (RIFF PCM 16 бит, 1–2 канала, 8–48 кГц из частот MP3) или `audio/mpeg`; заголовок
  `X-TTS-Model: <модель>` — должен совпадать с `TTS_UZ_MODEL` tts, иначе звук отбрасывается (503 `SPEECH_UNAVAILABLE`,
  в кеш не попадает); ≤ 8 МБ.
- **Ошибки:** 503 — модель грузится или занята (tts → `VOICE_UNAVAILABLE`); 401/403 — токен; 422 и прочее — tts →
  `SPEECH_UNAVAILABLE`. Сеть и таймаут — `VOICE_UNAVAILABLE`.
- **Готовность:** `GET <TTS_UZ_ENGINE_URL>/health/ready` → 200, когда модель загружена (JSON `{"model": …}` сверяется с
  `TTS_UZ_MODEL`), иначе 503.
- **Таймаут** HTTP-вызова — `TTS_UZ_PREPARE_TIMEOUT_SECONDS` (60 с; живой лимит 4 с держит tts, не обрывая синтез),
  повторов нет, после 5 сбоев подряд — пауза 30 с (circuit breaker клиента). Очередь — у tts (`TTS_UZ_CONCURRENCY`):
  сервис синтеза получает не больше этого числа запросов сразу.
- **Ключи:** у `tts-uz` в `INTERNAL_JWT_PUBLIC_KEYS` (или `_EXTRA`) — открытый ключ `tts` (tts уже издатель с
  спринта 10, ключ — `.dev/railway-prod-s10/tts.private`, открытый — `catalog-extra.json`); `tts-uz` никого не вызывает.

**Прогрев** (К6, уточнение 5) — `scripts/warm_uz.py` (или `scripts/warm.py --lang uz`): тексты сида
`services/catalog/migrations/seed/uz/**` и банка `services/diagnostics/migrations/seed/uz/` (слова, примеры, задания,
реплики сценариев — голосом персонажа, образцы ответов, наборы, аудирование) → `/speech/prepare`. Перед прогревом —
`/health/voices`: `uz` не `ok` или `uz_store` не `ok` — выход 2. Итог: тексты, `hit` / `miss`, ошибки по кодам, время
синтеза, объём хранилища. Повтор безопасен (`hit`). Хранилище полно (507) — прогрев останавливается.
```
uv run --offline python services/tts/scripts/warm_uz.py --dry-run          # число текстов и знаков
railway run --service telegram-bff -- uv run --offline python services/tts/scripts/warm_uz.py \
    --url http://tts.railway.internal:8115 --concurrency 1                 # вне пиковых часов
```
Правка контента в админке после прогрева — повторный прогрев (иначе новый текст звучит живым синтезом или, при
`TTS_UZ_LIVE=false`, не звучит). Тексты, правленные только в админке, скрипт из сида не увидит — нужен маршрут catalog
с текстами опубликованного узбекского контента (TECH_DEBT).

**Автопрогрев** (релиз 11.1, `tilhero_tts/uz/autowarm.py`): прогрев скриптом идёт по приватной сети Railway — из
песочницы и с машины владельца она недоступна, поэтому tts прогревает хранилище сам. `TTS_UZ_AUTOWARM=true` (и
`TTS_UZ_ENABLED=true`) — после старта в фоне: список `TTS_UZ_WARM_TEXTS` (в образе `/app/data/uz_texts.json`,
генерирует `scripts/gen_uz_texts.py` из того же сида и тем же сбором, что `warm_uz.py`: реплики сценариев — голосом
персонажа, остальное — `uz-UZ`; 3 671 текст) × `TTS_UZ_WARM_SPEEDS` (`normal`) → тот же путь, что `/speech/prepare`
(готовое — `hit` без синтеза, правила текста маршрута). Не больше `TTS_UZ_WARM_CONCURRENCY` (1) записей сразу, синтез —
в общей очереди с приоритетом ниже живых запросов. Сервис синтеза не готов или перезапускается — ожидание и повтор той
же записи; хранилище полно — остановка; сбой текста — один повтор в конце. Лог: `uz autowarm started`, `uz autowarm
progress` раз в `TTS_UZ_WARM_LOG_EVERY` (100) записей, итог `uz autowarm done` (`hit`, `miss`, `errors`, `skipped`,
`synth_ms`, `store`). Повторный старт проходит список заново: готовое пропускается за секунды — прогрев продолжается
с того места, где остановился. Сид поменяли — `gen_uz_texts.py` (CI: `test_texts_file_matches_seed`).

**Runbook рычагов** (порядок включения — DEPLOYMENT §17 п. 4; релиз 11.1 с сервисом `tts-uz` и автопрогревом — §18):
1. Модель выбрана, `tts-uz` выложен и `GET /health/ready` = 200 → tts: `TTS_UZ_ENGINE_URL`, `TTS_UZ_MODEL`, голоса,
   `TTS_UZ_STORE_DIR=/data/tts` (том) → `TTS_UZ_ENABLED=true` → `/health/voices`: `uz: ok`, `uz_store.state: ok`.
2. `warm_uz.py --dry-run` → прогрев вне пиковых часов `--concurrency 1` → повтор — только `hit`. С релиза 11.1 —
   автопрогрев: `TTS_UZ_AUTOWARM=true` → в логе tts `uz autowarm done` (`errors` пусто), повторный старт — только `hit`.
3. Админка «Языки» → `uz`: TTS `server`, голоса `uz-UZ`, `uz-UZ-m` — шаги «на слух» в новых сессиях и кнопка
   озвучки в Mini App (уточнение 4: «есть ли озвучка» решает этот рычаг, а не переменная tts).
4. Реплики ИИ звучат живым синтезом, если укладываются в 4 с; модель медленнее — `TTS_UZ_LIVE=false` (только готовый
   звук, реплики ИИ — голосом устройства или без звука, К6).
5. Авария: синтез мешает — `TTS_UZ_ENABLED=false` (uz — 503, клиенты — голос устройства; en и zh не затронуты) и/или
   «Языки» → `uz.tts = null` (новые сессии без шагов «на слух»). Хранилище при этом не теряется.
6. Смена модели — новый `TTS_UZ_MODEL` (новые ключи: прежний звук не отдаётся) и повторный прогрев; файлы прежней
   модели — удалить с тома вручную, когда не нужны.

Текст фраз в лог не пишется — только длина, голос, попадание в кеш и размер.

## Переменные

| Переменная | По умолчанию | |
|---|---|---|
| `TTS_ENGINE` | `piper` | `fake` — заглушка без моделей (dev/test, CI, e2e); в stage/prod запрещён |
| `TTS_VOICES_DIR` | `/app/voices` | каталог `<голос>.onnx` + `.onnx.json` |
| `TTS_VOICE_EN_US` / `TTS_VOICE_EN_GB` | см. выше | смена голоса — новый архив в Dockerfile (с SHA-256) |
| `TTS_ZH_ENABLED` | `true` | спринт 10: `false` — китайский 503, английский работает |
| `TTS_ZH_MODEL_DIR` / `TTS_ZH_MODEL` | `/app/kokoro` / `kokoro-v1.1-zh.onnx` | fp32; `kokoro-v1.1-zh.fp16.onnx` / `.int8.onnx` — вместе с build-arg `KOKORO_MODEL` |
| `TTS_ZH_VOICES` / `TTS_ZH_VOCAB_CONFIG` | `voices-v1.1-zh.bin` / — | словарь фонем встроен в модель релиза v1.1; config.json — только для старого экспорта |
| `TTS_VOICE_ZH_CN` / `TTS_VOICE_ZH_CN_M` | `zf_001` / `zm_010` | любой `zf_*` / `zm_*` из файла голосов; в prod с 07.12.2026 — `zf_040` / `zm_010` (выбор владельца по прослушиванию, `infra/railway/setup.py`) |
| `TTS_ZH_SPEED_NORMAL` / `_SLOW` | 1.0 / 0.8 | скорость Kokoro (> 1 — быстрее) |
| `TTS_ZH_CONCURRENCY` / `TTS_ZH_THREADS` | 1 / 2 | синтезов китайского одновременно (своя очередь) / потоков ONNX Runtime |
| `TTS_ZH_LARGE_PINYIN` | `true` | словарь фраз pypinyin_dict (≈ 200 МБ памяти) |
| `CATALOG_URL` | — | спринт 10 (M10-2): подсказки чтения китайского из catalog; нет — G2P |
| `TTS_ZH_HINTS_ENABLED` | `true` | `false` — подсказки не грузятся (чтение по G2P) |
| `TTS_ZH_HINTS_REFRESH_SECONDS` / `_RETRY_SECONDS` / `_TIMEOUT_SECONDS` | 600 / 60 / 10 | обновление подсказок (ETag), повтор после сбоя, таймаут запроса |
| `TTS_LENGTH_SCALE_NORMAL` / `_SLOW` | 1.0 / 1.2 | скорость речи |
| `TTS_MAX_TEXT_CHARS` | 400 | |
| `TTS_CONCURRENCY` | 2 | одновременных синтезов (CPU) |
| `TTS_SYNTH_TIMEOUT_SECONDS` | 12 | |
| `TTS_CACHE_TTL_DAYS` | 30 | |
| `ASR_ENGINE` | `whisper` | `fake` — заглушка без модели (dev/test, CI, стенд): тишина → слов нет, иначе слова из комментария WAV (`LIST/INFO/ICMT`); в stage/prod запрещён |
| `ASR_MODEL_DIR` / `ASR_MODEL` | `/app/asr` / `base.en` | модель — каталог `<ASR_MODEL_DIR>/<ASR_MODEL>` |
| `ASR_BEAM_SIZE` | 1 | 1 — жадное декодирование (быстрее), до 5 — поиск лучом (точнее, дольше) |
| `ASR_CONCURRENCY` | 1 | одновременных распознаваний (CPU) |
| `ASR_CPU_THREADS` | 2 | потоков CTranslate2 на распознавание |
| `ASR_TIMEOUT_SECONDS` | 10 | очередь + распознавание (ai-gateway ждёт попытку ≤ 12 с) |
| `TTS_UZ_ENABLED` | `false` | спринт 11: синтез узбекского; `false` — uz-* 503 `VOICE_UNAVAILABLE` (en, zh работают) |
| `TTS_UZ_ENGINE` | `remote` | `remote` — сервис синтеза; `fake` — заглушка (стенд, CI; в stage/prod запрещён); иное — адаптер `tilhero_tts.uz.<engine>` (поток V) |
| `TTS_UZ_ENGINE_URL` | — | адрес сервиса синтеза (`http://${{tts-uz.RAILWAY_PRIVATE_DOMAIN}}:<порт>`), только для `remote` |
| `TTS_UZ_MODEL` | — | идентификатор модели и версии в ключе кеша и пути хранилища (обязателен, кроме fake); для `remote` — равен `X-TTS-Model` сервиса |
| `TTS_VOICE_UZ_UZ` / `TTS_VOICE_UZ_UZ_M` | — / — | голоса движка; пусто — голос по умолчанию; `_M` пуст — тот же диктор, что `uz-UZ` |
| `TTS_UZ_SPEED_NORMAL` / `_SLOW` | 1.0 / 0.85 | скорость, передаваемая движку |
| `TTS_UZ_CONCURRENCY` / `TTS_UZ_THREADS` | 1 / 2 | синтезов узбекского одновременно (общая очередь живого синтеза и прогрева) / потоков адаптера в процессе |
| `TTS_UZ_LIVE` | `true` | `false` — только заранее озвученное, промах — 503 `VOICE_NOT_PREPARED` |
| `TTS_UZ_LIVE_TIMEOUT_SECONDS` | 4 | живой синтез (очередь + синтез); не уложился — 503 `VOICE_NOT_PREPARED`, звук досчитывается в Redis |
| `TTS_UZ_PREPARE_TIMEOUT_SECONDS` | 60 | прогрев (очередь + синтез) и таймаут HTTP-вызова сервиса синтеза |
| `TTS_UZ_STORE_DIR` (или `TTS_STORE_DIR`) | — | постоянное хранилище (том Railway `/data/tts`); пусто — хранилища нет |
| `TTS_UZ_STORE_MAX_MB` (или `TTS_STORE_MAX_MB`) | 2048 | лимит хранилища; запись сверх — 507 `STORE_FULL` |
| `TTS_UZ_AUTOWARM` | `false` | релиз 11.1: автопрогрев хранилища после старта (только при `TTS_UZ_ENABLED=true`) |
| `TTS_UZ_WARM_CONCURRENCY` | 1 | записей автопрогрева сразу (синтез — ещё и в общей очереди `TTS_UZ_CONCURRENCY`, ниже живых) |
| `TTS_UZ_WARM_TEXTS` | `/app/data/uz_texts.json` (образ) | список текстов автопрогрева (`scripts/gen_uz_texts.py`) |
| `TTS_UZ_WARM_SPEEDS` / `TTS_UZ_WARM_LOG_EVERY` | `normal` / 100 | скорости (`normal,slow` — только если нужно детям) / строка прогресса в лог раз в N записей |
| `REDIS_URL` | — | без Redis синтез идёт на каждый запрос |
| `INTERNAL_JWT_PRIVATE_KEY`, `INTERNAL_JWT_PUBLIC_KEYS`, `INTERNAL_JWT_SECRET` | — | как у всех Python-сервисов; принимает токены telegram-bff (`/speech`, `/speech/prepare`) и ai-gateway (`/recognize`); с спринта 10 tts — издатель (catalog, DEPLOYMENT §16), со спринта 11 — ещё и для сервиса синтеза `tts-uz` (его открытый ключ нужен `tts-uz`) |

## Тесты

`uv run --offline pytest services/tts` — API на fake-синтезе и fake-распознавании; `WhisperRecognizer` — на подменённой
модели (параметры распознавания, разбор слов, очередь и таймаут).

Тест настоящей модели распознавания — при `ASR_TEST_MODEL_DIR=<каталог с model.bin>` (с голосами Piper ещё и фраза
Piper → распознанные слова); в CI пропускается.

Китайский (спринт 10): `test_tts_zh.py` — API на fake-синтезе, Kokoro на подменённой модели, G2P, маршрутизация,
распознавание с `language`, скрипт прогрева; `test_tts_zh_hints.py` — авторский пиньинь (фонемы 长 cháng, 还 huán,
教 jiāo, 只 zhī, 塔什干 gān; сандхи, эризация), загрузка подсказок (ETag, сбой catalog), ключ кеша, сбой Kokoro; `test_tts_kokoro.py` — настоящая модель (`TTS_TEST_KOKORO_DIR=<каталог с
kokoro-v1.1-zh.onnx и voices-v1.1-zh.bin>`, печатает время синтеза слова и фразы с `-s`; без модели пропускается).

Узбекский (спринт 11): `test_tts_uz.py` — текст и канон апострофов, голоса и ключи, порядок Redis → хранилище → живой
синтез, прогрев и хранилище (атомарность, 507, нет хранилища), рычаги `TTS_UZ_ENABLED` / `TTS_UZ_LIVE`, живой лимит
(досчёт в Redis, снятие ждущего очереди, single-flight), сбой загрузки движка (en и zh работают, звук хранилища
отдаётся), смена модели, удалённый движок на подменённой сети (тело, JWT `tts → tts-uz`, WAV → MP3, MP3, чужая модель,
503, проба), скрипты `warm_uz.py` и `warm.py`. Настоящая модель — тесты потока V (пропускаются без файлов модели).
Релиз 11.1: `test_tts_uz_autowarm.py` — очередь с приоритетом живых запросов, автопрогрев (хранилище, пропуск по
правилам маршрута, повторный старт — только hit, хранилище полно, ожидание сервиса синтеза и повтор записи, повтор
сбоев, живой запрос впереди прогрева, запуск только при рычагах), синхронность `data/uz_texts.json` с сидом; сам
сервис синтеза с клиентом tts — `services/tts-uz/tests` (tts и tts-uz в одном процессе).

Тест настоящего Piper запускается, если голоса доступны (`TTS_TEST_VOICES_DIR=<каталог>`); в CI он пропускается. Голоса скачиваются так:
```
curl -fsSL -o v.tgz https://github.com/rhasspy/piper/releases/download/v0.0.2/voice-en-us-ryan-high.tar.gz && tar xzf v.tgz
```
