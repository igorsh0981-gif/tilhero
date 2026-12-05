# tts — серверная озвучка (релиз 4.1, китайский — спринт 10) и распознавание речи (релиз 5.1)

Озвучивает фразы контента в MP3 для Mini App (через telegram-bff) — английские (Piper) и китайские (Kokoro, спринт 10):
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
| `TTS_VOICE_ZH_CN` / `TTS_VOICE_ZH_CN_M` | `zf_001` / `zm_010` | любой `zf_*` / `zm_*` из файла голосов |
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
| `REDIS_URL` | — | без Redis синтез идёт на каждый запрос |
| `INTERNAL_JWT_PRIVATE_KEY`, `INTERNAL_JWT_PUBLIC_KEYS`, `INTERNAL_JWT_SECRET` | — | как у всех Python-сервисов; tts сам никого не вызывает, его открытый ключ не раздаётся (`setup.py` `VERIFY_ONLY`); принимает токены telegram-bff (`/speech`) и ai-gateway (`/recognize`) |

## Тесты

`uv run --offline pytest services/tts` — API на fake-синтезе и fake-распознавании; `WhisperRecognizer` — на подменённой
модели (параметры распознавания, разбор слов, очередь и таймаут).

Тест настоящей модели распознавания — при `ASR_TEST_MODEL_DIR=<каталог с model.bin>` (с голосами Piper ещё и фраза
Piper → распознанные слова); в CI пропускается.

Китайский (спринт 10): `test_tts_zh.py` — API на fake-синтезе, Kokoro на подменённой модели, G2P, маршрутизация,
распознавание с `language`, скрипт прогрева; `test_tts_zh_hints.py` — авторский пиньинь (фонемы 长 cháng, 还 huán,
教 jiāo, 只 zhī, 塔什干 gān; сандхи, эризация), загрузка подсказок (ETag, сбой catalog), ключ кеша, сбой Kokoro; `test_tts_kokoro.py` — настоящая модель (`TTS_TEST_KOKORO_DIR=<каталог с
kokoro-v1.1-zh.onnx и voices-v1.1-zh.bin>`, печатает время синтеза слова и фразы с `-s`; без модели пропускается).

Тест настоящего Piper запускается, если голоса доступны (`TTS_TEST_VOICES_DIR=<каталог>`); в CI он пропускается. Голоса скачиваются так:
```
curl -fsSL -o v.tgz https://github.com/rhasspy/piper/releases/download/v0.0.2/voice-en-us-ryan-high.tar.gz && tar xzf v.tgz
```
