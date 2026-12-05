# Пробный стенд озвучки узбекского (спринт 11, поток V)

**Временный** сервис для выбора открытой модели озвучки узбекского (латиница) по решению К6 спринта 11: модели
синтезируют одни и те же 12 фраз курса на CPU Railway, стенд меряет загрузку, время синтеза, RTF и память и
отдаёт страницу с плеерами. Владелец слушает и выбирает модель. **Не часть `services/tts`**; после выбора сервисы
стенда удалить. Сравнение кандидатов, рекомендация и план интеграции — [`docs/sprint11/VOICE.md`](../../../docs/sprint11/VOICE.md).

## Что внутри

| Образ (Dockerfile) | Кандидаты | Лицензия весов | Голос на стенде |
|---|---|---|---|
| `infra/lab/tts-uz/navoiy/Dockerfile` | `navoiy` — Navoiy TTS (aisha-org) на CosyVoice2-0.5B | Apache-2.0 | только по референсу: официальный промпт CosyVoice (Apache-2.0); свой — `NAVOIY_REF_URL` |
| `infra/lab/tts-uz/chatterbox/Dockerfile` | `speecht5-uz` — SpeechT5 Beehzod, затем `chatterbox-uz` — LoRA UAzimov поверх ResembleAI Chatterbox | MIT | встроенный: SpeechT5 — x-vector CMU ARCTIC, Chatterbox — `conds.pt` |

Два образа, потому что стеки несовместимы: CosyVoice закреплён на torch 2.3.1 / transformers 4.51, Chatterbox —
на torch 2.6 / transformers 4.46. Код стенда общий (`lab/`).

- `lab/fetch.py` — при сборке скачивает веса с Hugging Face по **закреплённым коммитам** и пишет в лог сборки коммит,
  размеры и SHA-256 файлов. Сбой скачивания не валит сборку: страница покажет «не удалось: причина».
- `lab/serve.py` — при старте: HTTP-сервер на `PORT` и в фоне замер. Каждый кандидат — отдельный процесс
  (`lab/worker.py`): падение или нехватка памяти одной модели не валит стенд, на странице — причина.
- `lab/phrases.py` — 12 фраз: слова `Salom`, `Rahmat`, `Oʻqituvchi`, `Gʻisht`, `Sanʼat` и фразы 5–14 слов с oʻ gʻ ʼ,
  вопросом, числами прописью. Текст в каноне контента (К2: ʻ U+02BB, ʼ U+02BC); `lab/textnorm.py` приводит его к
  апострофу модели (Chatterbox-uz — ASCII «'» по карточке) и пишет цифры словами; нормализатор из репозитория модели
  (`uztts` у Navoiy, `scripts/uz_normalize.py` у Chatterbox-uz) используется, если он есть.
- Замер на каждую фразу: время синтеза, длительность звука, **RTF** (время/длительность; < 1 — быстрее реального
  времени), CPU-секунды, RSS. На кандидата: время загрузки, RSS после загрузки, пик RSS (VmHWM), прогрев (первый
  вызов, в RTF не входит). Звук — WAV (без потерь) и MP3 64 кбит/с моно (формат prod-`tts`).

Страница `/`: «По моделям» (модель → фраза → плеер + цифры) и «Сравнение по фразам» (фраза → плееры всех моделей,
включая соседний стенд из `LAB_PEERS`). Ещё: `/results.json`, `/log`, `/audio/<кандидат>/<файл>`, `/health`.

## Поднять в Railway (координатор)

Два сервиса в проекте TilHero, оба из ветки **`lab/tts-uz`** этого репозитория:

| | `tts-lab-navoiy` | `tts-lab-chatterbox` |
|---|---|---|
| Root Directory | пусто (контекст — корень репозитория) | пусто |
| `RAILWAY_DOCKERFILE_PATH` | `infra/lab/tts-uz/navoiy/Dockerfile` | `infra/lab/tts-uz/chatterbox/Dockerfile` |
| Память (лимит) | **8 ГБ** | **8 ГБ** |
| vCPU | как у будущего `tts` (см. ниже) | так же |
| Регион | europe-west4 | europe-west4 |
| Healthcheck | `/health` | `/health` |
| Публичный домен | да — сгенерировать (порт берётся из `PORT`) | да |
| Restart | ON_FAILURE | ON_FAILURE |
| Pre-Deploy, БД, Redis, ключи | не нужны | не нужны |

Ожидаемо (оценка, не замер): сборка **15–25 мин** у Navoiy (≈ 5 ГБ весов, сборка pyworld, образ ≈ 7–8 ГБ) и
**12–20 мин** у Chatterbox (≈ 4,2 ГБ весов, образ ≈ 6 ГБ). Пик памяти: Navoiy ≈ 4–6 ГБ (LLM Qwen2.5-0.5B в fp32
грузится дважды: пустая база, затем чекпоинт), Chatterbox ≈ 4–5 ГБ, SpeechT5 ≈ 1 ГБ — поэтому 8 ГБ с запасом.
Нехватка памяти видна на странице как «процесс убит (SIGKILL) — вероятно, не хватило памяти: пик RSS ≈ …».

Переменные (все необязательные):

| Переменная | По умолчанию | |
|---|---|---|
| `LAB_THREADS` | квота CPU контейнера | потоков torch/ONNX на синтез. **Ставьте как у будущего `tts`** (сейчас 1–2 vCPU, DEPLOYMENT §8): `2` — честный замер; затем можно `4`/`8` + `LAB_RERUN=1` для сравнения |
| `LAB_CANDIDATES` | из Dockerfile | порядок и состав, через запятую (`navoiy`; `speecht5-uz,chatterbox-uz`) |
| `LAB_PEERS` | — | публичные URL соседних стендов через запятую — «Сравнение по фразам» покажет все модели на одной странице |
| `LAB_TIMEOUT_SECONDS` | 5400 | предел на кандидата (загрузка + 13 синтезов) |
| `LAB_RERUN` | 0 | `1` — синтезировать заново, даже если в `LAB_OUT_DIR` есть результат (нужно только с томом) |
| `LAB_OUT_DIR` | `/tmp/lab-out` | без тома результаты живут до перезапуска; том — `RAILWAY_RUN_UID=0` (процесс — не root) |
| `LAB_SEED` | 20261205 | фиксированный seed (сэмплирование у LLM-моделей) |
| `NAVOIY_REF_URL` + `NAVOIY_REF_TEXT` | — | **голос с согласием диктора** (https, WAV 10–20 с, ≤ 10 МБ) и его расшифровка: режим `zero_shot`; без текста — `cross_lingual` |
| `NAVOIY_MODE` | `auto` | `cross_lingual` / `zero_shot` / `instruct2` (+ `NAVOIY_INSTRUCT`) / `cli` (официальный `inference.py`, время с загрузкой) |
| `NAVOIY_NORMALIZER` | `auto` | `lab` — свой нормализатор вместо `uztts` модели |
| `NAVOIY_TRUST_PICKLE` | — | `1` — если чекпоинт не читается безопасно (`weights_only`): полный unpickle файла из репозитория модели |
| `CHATTERBOX_REF_URL` | — | голос с согласием вместо встроенного `conds.pt` |
| `CHATTERBOX_GEN` | — | JSON параметров `generate` (`{"cfg_weight": 0.3, "exaggeration": 0.5}`) |
| `SPEECHT5_XVECTOR_INDEX` | 7306 | диктор CMU ARCTIC (7306 — пример transformers) |

Build-arg (менять без нужды не надо): ревизии весов `NAVOIY_REVISION`, `COSYVOICE2_REVISION`,
`CHATTERBOX_BASE_REVISION`, `CHATTERBOX_UZ_REVISION`, `SPEECHT5_UZ_REVISION`, `SPEECHT5_HIFIGAN_REVISION` (пока `main`),
`XVECTORS_REVISION`; код — `COSYVOICE_COMMIT`, `CHATTERBOX_TOOLKIT_COMMIT`; `TORCH_INDEX_URL` (CPU-индекс PyTorch);
`LAB_FETCH_STRICT=1` — валить сборку при сбое скачивания; `LAB_SELFCHECK_DEEP=0` — без загрузки модели при сборке
(Navoiy; глубокая проверка добавляет к сборке ≈ 2–5 мин и ≈ 4–6 ГБ памяти сборщика).

## Что смотреть в логах

**Сборка:**
- `[fetch] <кандидат>/<источник>: <repo>@<ревизия>` → `коммит … (закреплён)`, затем строки `sha256  размер  файл` и
  `LAB_FETCH {...}`. У `speecht5-hifigan` ревизия `main` — строка «НЕ закреплён»: коммит из лога закрепить в ARG.
  `[fetch] FETCH_FAILED …` — источник не скачан (у `cmu-arctic-xvectors` — `FETCH_WARNING`: SpeechT5 возьмёт
  псевдослучайный голос).
- Navoiy: в лог печатаются `requirements.txt`, `inference.py` и `emotions_40h.json` из репозитория модели — по ним
  видно, как авторы вызывают CosyVoice (если режим стенда разойдётся с их скриптом — `NAVOIY_MODE=cli`).
- Chatterbox: `adapter_config.json`, `docs/ADAPTER_RECONSTRUCTION.md`, `scripts/uz_normalize.py` адаптера.
- `SELFCHECK <кандидат>: ok {...}` — импорты, версии, файлы на месте; `SELFCHECK <кандидат> ошибка: …` — по строке
  на ошибку (сборка не падает, но кандидат упадёт при старте с той же причиной). У Navoiy проверка полная:
  импорт всех модулей `cosyvoice` и `matcha` пути инференса (`walked_modules`), каждая ссылка `!new:`/`!name:` из
  `cosyvoice2.yaml` модели — тем же `pydoc.locate`, что у hyperpyyaml (`yaml.references`), и при
  `LAB_SELFCHECK_DEEP=1` (по умолчанию) — загрузка модели и синтез «Salom, doʻstim.» тем же кодом, что на стенде
  (`deep: load_seconds, synth_seconds, audio_seconds, peak_rss_mb`). `deep: …` в ошибках — модель не заработает.

**Работа** (Railway logs сервиса; строки `LAB {...}` — JSON):
- `[lab] старт: кандидаты [...], окружение {...}` — сколько ядер видно, квота cgroup, потоки, лимит памяти.
- `LAB {"event": "loaded", "load_seconds": …, "rss_after_load_mb": …, "oov": [...], "info": {...}}` — модель загружена;
  `oov` — символы фраз, которых нет в словаре модели (должно быть пусто).
- `LAB {"event": "warmup", …}`, затем 12 × `LAB {"event": "phrase", "id": "p01", "synth_seconds": …, "rtf": …}`.
- `LAB {"event": "done", "rtf_median": …, "peak_rss_mb": …}` и `[lab] готово: {...}` — итог по всем кандидатам.
- `LAB {"event": "failed", "error": …}` / `[lab] <кандидат>: failed …, причина: …` — сбой кандидата; остальные идут.

Время на кандидата (оценка): загрузка 0,5–2 мин, синтез 12 фраз — от 1 мин (SpeechT5) до 10–20 мин (LLM-модели при
2 потоках). Страница обновляется сама каждые 10 с, пока идёт замер (не во время прослушивания).

## Локальная проверка (без весов)

Из песочницы разработки Hugging Face недоступен, поэтому модели здесь не запускались. Проверено:
```
python -m pytest infra/lab/tts-uz/tests            # numpy + lameenc: нормализация, стенд на заглушке-тоне, HTTP, сбои
LAB_CANDIDATES=tone LAB_OUT_DIR=/tmp/lab PORT=8080 python -m lab.serve   # из infra/lab/tts-uz; страница на заглушке
```
`tests/test_runners.py` — обёртки моделей на «игрушечных» весах той же архитектуры (в окружении стека образа):
Chatterbox-uz — малый T3, случайный S3Gen, LoRA-адаптер, сохранённый PEFT, до синтеза звука; SpeechT5 — малая модель
и char-SentencePiece; Navoiy — подмена загрузки LLM и вызовы CosyVoice2 на подменённом классе. Импорты обоих стеков
(`python -m lab.selfcheck …`) проверены в venv python 3.11 с теми же версиями пакетов (torch — с PyPI, в образе — CPU).
`docker build` в песочнице невозможен (нет доступа к реестрам образов) — первая сборка будет в Railway.

## Голос и лицензии (R5)

- Модели — только Apache-2.0 / MIT. Исключены: Meta MMS `facebook/mms-tts-uzb-*` и F5-TTS uzbek (CC-BY-NC), OmniVoice
  (веса CC-BY-NC), `Tohirju/chatterbox-mtl-*` и `Tohirju/cosyvoice3-central-asian` (доступ по заявке), `abbos2332/uzbek-tts`
  («not licensed for redistribution», коммерция по договору).
- Клонирования реальных людей на стенде нет: Chatterbox — встроенный голос модели, SpeechT5 — x-vector свободного
  корпуса CMU ARCTIC. **Navoiy без референса не работает**: на стенде — официальный промпт CosyVoice (Apache-2.0,
  поставляется авторами базовой модели как промпт по умолчанию) — только для прослушивания. Для продукта нужен голос
  с согласием диктора — вопрос владельцу (VOICE.md).
- В звуке Chatterbox — неслышимый водяной знак Perth (так устроена библиотека).
