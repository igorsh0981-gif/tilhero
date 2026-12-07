# tts-uz — синтез узбекской речи (релиз 11.1 «Голос узбекского»)

Внутренний сервис синтеза для tts: tts с `TTS_UZ_ENGINE=remote` перенаправляет сюда варианты `uz-UZ` / `uz-UZ-m`
(контракт — [`services/tts/README.md`](../tts/README.md), «Контракт удалённого движка»), сам кеширует звук в Redis,
пишет его в постоянное хранилище и прогревает контент. Решение владельца 07.12.2026 по пробному стенду — модель
**SpeechT5-uz + HiFi-GAN**, голос — x-vector CMU ARCTIC `slt`, как на стенде
([`docs/sprint11/VOICE-DECISION.md`](../../docs/sprint11/VOICE-DECISION.md)).

| | |
|---|---|
| Порт | **8119** (приватный, без публичного домена) |
| Модель | [Beehzod/Uzbek_tts_model](https://huggingface.co/Beehzod/Uzbek_tts_model) @`664ef001` (MIT, SpeechT5) + [microsoft/speecht5_hifigan](https://huggingface.co/microsoft/speecht5_hifigan) @`bb6f4294` (MIT), 16 кГц, torch 2.6.0 CPU, transformers 4.46.3 |
| Голоса | `uz-UZ` — x-vector `slt` (женский, `cmu_us_slt_arctic-wav-arctic_a0508` — файл стенда), `uz-UZ-m` — `bdl` (мужской, та же фраза ARCTIC); [Matthijs/cmu-arctic-xvectors](https://huggingface.co/datasets/Matthijs/cmu-arctic-xvectors) @`5c1297a9` |
| Ресурсы (стенд, 2 vCPU) | загрузка 7–19 с, RTF ≈ 0,9–1,4 (слово ≈ 1 с, фраза 8–14 слов — 4–14 с), пик RSS ≈ 1,5–1,6 ГБ → **память 3 ГБ** |
| Без БД, Redis и шины | никого не вызывает; принимает только внутренний JWT издателя `tts` |

## API

`POST /internal/v1/synthesize` (внутренний JWT: издатель **только `tts`**, адресат `tts-uz`):
```json
{"text": "Oʻqituvchi keldi.", "voice": "uz-UZ-m", "speed": 0.85}
```
- `text` — в каноне апострофов (сервис ещё раз приводит к канону `tilhero_common.uz.canon`), ≤ `TTS_UZ_MAX_TEXT_CHARS`
  (200 — как `/speech/prepare` tts); нужна латинская буква, кириллица и иероглифы — **422 `TEXT_INVALID`**;
- `voice` — `uz-UZ` (или `null` / `""` — голос по умолчанию), `uz-UZ-m`; иной — **422 `VOICE_UNKNOWN`**;
- `speed` — 0,5…2 (`TTS_UZ_SPEED_SLOW` tts — 0,85); лишние поля — 422;
- **200 `audio/wav`** — PCM 16 бит моно 16 кГц без нормализации громкости (её, 150 мс тишины и MP3 делает tts),
  заголовок **`X-TTS-Model`** — идентификатор весов и голосов (tts сверяет с `TTS_UZ_MODEL`, чужой звук не кеширует);
- **503 `MODEL_NOT_READY`** (`details.state`: loading | failed) — tts ответит `VOICE_UNAVAILABLE`; **503 `ENGINE_BUSY`** —
  место в очереди не освободилось за `TTS_UZ_QUEUE_TIMEOUT_SECONDS`; **500 `SYNTHESIS_FAILED`** — сбой модели
  (tts → `SPEECH_UNAVAILABLE`); 401 / 403 — токен.

`GET /health/ready` (без авторизации; healthcheck Railway и проба tts) — 200, когда модель загружена **и тестовый
синтез** «Salom, doʻstim.» каждым голосом прошёл:
```json
{"status": "ok", "checks": {"model": "ok"}, "state": "ready", "model": "speecht5-uz-664ef00.hifigan-bb6f429.xv-slt-bdl",
 "voices": {"uz-UZ": "slt", "uz-UZ-m": "bdl"}}
```
иначе 503 (`checks.model` / `state`: `loading` | `failed`, `error` — класс ошибки загрузки). `/health/live` отвечает
сразу: модель грузится в фоне.

## Текст для модели (из стенда)

`textnorm.py` (перенос `infra/lab/tts-uz/lab/textnorm.py`): канон → цифры словами («12 000» → `oʻn ikki ming`, «9:30» →
`toʻqqiz oʻttiz`, «1991-yil» → `… toʻqson birinchi yil`) → кавычки убираются, тире — пауза, «…» — точки → апострофы
канона → ASCII «'» (словарь символов модели без «ʻ ʼ»; если нет и «'» — апостроф убирается, как решала обёртка
стенда) → символ вне словаря модели: буква с диакритикой — основа (`ş` → `s`), знак — пробел. Текст длиннее
`TTS_UZ_SEGMENT_CHARS` (150; самый длинный текст курса — 112 знаков) делится по предложениям, затем по запятым и
словам; части синтезируются по очереди и склеиваются с паузой `TTS_UZ_PAUSE_MS` (250 мс).

**Медленная скорость** (`speed` < 1) — растяжение мел-спектрограммы по времени между моделью и вокодером (линейная
интерполяция кадров, `audio.stretch_frames`): речь медленнее, высота тона та же. ffmpeg (`atempo`) в образе не нужен.

## Модель и идентификатор

`X-TTS-Model` = `speecht5-uz-<коммит модели[:7]>.hifigan-<коммит вокодера[:7]>.xv-<голос uz-UZ>-<голос uz-UZ-m>`
(без «@» и «+» — шаблон `TTS_UZ_MODEL` tts: он попадает в ключ Redis и путь хранилища). Смена голоса или весов — новый
идентификатор: tts перестаёт принимать звук (503 `SPEECH_UNAVAILABLE`, `/health/voices` → `uz: failed`), пока его
`TTS_UZ_MODEL` не обновлён, — звук прежнего голоса под новым ключом не окажется. После смены — повторный прогрев
(автопрогрев tts, `TTS_UZ_AUTOWARM`). `TTS_UZ_MODEL` у tts-uz необязателен: задан — должен совпасть с вычисленным
(иначе ошибка запуска с обоими значениями).

Голос — `TTS_UZ_VOICE_XVECTOR` / `TTS_UZ_VOICE_M_XVECTOR`: диктор CMU ARCTIC (`awb bdl clb jmk ksp rms slt`; без фразы —
его фраза `a0508`, если её нет — первая по алфавиту, в лог) или диктор и фраза (`rms-a0123`). Мужские: `bdl`, `rms`
(американский английский), `jmk` (канадский), `awb` (шотландский), `ksp` (индийский); женские — `slt`, `clb`. Смена —
без кода и сборки: переменная → Redeploy → `TTS_UZ_MODEL` tts (см. выше).

## Веса в образе (Dockerfile)

Стадия `weights`: файлы с `https://huggingface.co/<репозиторий>/resolve/<коммит>/…` по **закреплённым коммитам** (ARG
`SPEECHT5_UZ_COMMIT`, `HIFIGAN_COMMIT`, `XVECTORS_COMMIT`), каждый сверяется по SHA-256 из `weights.sha256`
(`sha256sum --strict`, лишний или недостающий файл — тоже ошибка). Коммит вокодера (на стенде — `main`) и все суммы
взяты из лога сборки стенда в Railway 05.12.2026 (`lab-tts-uz-chatterbox`, `LAB_FETCH`) — закреплены сразу, без
«закрепления следующим коммитом». Смена ревизии: новые ARG + суммы в `weights.sha256` одним коммитом; при
несовпадении сборка печатает суммы скачанного (`WEIGHTS_SHA256 mismatch`). Размер весов ≈ 0,65 ГБ, образ ≈ 1,6–1,8 ГБ.

Стек модели — `requirements-model.txt`: torch `2.6.0+cpu` из индекса PyTorch (в PyPI для Linux — сборка с CUDA),
transformers / tokenizers / sentencepiece — из PyPI, версии закреплены; пакеты окружения workspace (numpy и др.) —
ограничения из `uv.lock`, установка модели их не меняет. В workspace torch нет (lock-файл без индекса PyTorch).

**Проверка образа при сборке** — `python -m tilhero_tts_uz.selfcheck`: загрузка тем же кодом, синтез обоими голосами
на обычной и медленной скорости; в лог сборки — `SELFCHECK tts-uz: ok {…}` и `TTS_UZ_MODEL=<идентификатор>`. Сбой —
сборка падает (а не первый старт в Railway).

## Переменные

| Переменная | По умолчанию | |
|---|---|---|
| `TTS_UZ_ENGINE` | `speecht5` | `fake` — тон без весов и torch (тесты, стенд); в stage/prod запрещён |
| `TTS_UZ_MODEL_DIR` | `/app/model` | `speecht5/`, `hifigan/`, `xvectors/spkrec-xvect.zip` (образ) |
| `TTS_UZ_VOICE_XVECTOR` / `TTS_UZ_VOICE_M_XVECTOR` | `slt` / `bdl` | голоса `uz-UZ` / `uz-UZ-m` (см. выше) |
| `TTS_UZ_MODEL` | — | ожидаемый идентификатор (= `TTS_UZ_MODEL` tts); пусто — вычисленный |
| `TTS_UZ_THREADS` | ядра контейнера | потоков torch (квота cgroup учитывается) |
| `TTS_UZ_CONCURRENCY` / `TTS_UZ_QUEUE_TIMEOUT_SECONDS` | 1 / 30 | синтезов сразу / ожидание места (место освобождается, когда поток синтеза закончил) |
| `TTS_UZ_MAX_TEXT_CHARS` | 200 | длиннее — 422 |
| `TTS_UZ_SEGMENT_CHARS` / `TTS_UZ_PAUSE_MS` | 150 / 250 | деление длинного текста и пауза между частями |
| `TTS_UZ_SPEECHT5_COMMIT` / `TTS_UZ_HIFIGAN_COMMIT` | закреплённые | задаёт Dockerfile из ARG — вручную не менять |
| `INTERNAL_JWT_PRIVATE_KEY`, `INTERNAL_JWT_PUBLIC_KEYS` (`_EXTRA`), `INTERNAL_JWT_SECRET` | — | как у всех Python-сервисов; среди открытых ключей — ключ **tts** |

Текст в лог не пишется: длина, голос, скорость, число частей, длительность звука, время синтеза и RTF.

## Тесты

`uv run --offline pytest services/tts-uz` — на fake-модели: контракт (WAV, `X-TTS-Model`, голоса, скорость, строгое
тело), JWT (только tts, адресат tts-uz), 503 до готовности и при сбое загрузки или тестового синтеза, нормализация
(апострофы, числа, типографика, символы вне словаря), длинный текст и пауза, очередь (503 `ENGINE_BUSY`, место — до
конца потока), настройки (идентификатор модели принимает tts, защита `TTS_UZ_MODEL`, fake в prod), x-vector из архива,
закрепление весов в Dockerfile, selfcheck; **tts и tts-uz в одном процессе** (удалённый движок tts: JWT, `uz-UZ-m`,
`slow`, WAV → MP3, прогрев, проба со сверкой модели).

`test_tts_uz_model.py` — настоящий `SpeechT5Engine` на «игрушечных» весах той же архитектуры (как стенд): нужны torch,
transformers и sentencepiece, в CI пропускается. Проверен 07.12.2026 на torch 2.6.0, transformers 4.46.3,
sentencepiece 0.2.3, numpy 2.5.5, Python 3.13 (стек образа; torch — сборка PyPI вместо `+cpu`).
