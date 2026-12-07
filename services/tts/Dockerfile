# syntax=docker/dockerfile:1.7
# tts: Python-сервис по шаблону TilHero + голоса Piper в образе (скачиваются при сборке, проверяются по SHA-256) +
# модель распознавания речи faster-whisper (релиз 5.1; Hugging Face по закреплённому коммиту) + китайский синтез
# Kokoro-82M v1.1-zh (спринт 10; GitHub Releases thewh1teagle/kokoro-onnx, SHA-256 — build-arg).
# Контекст сборки — корень репозитория (Railway: Root Directory пустой, Dockerfile Path = services/tts/Dockerfile).
FROM python:3.13-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
# окружение сразу по итоговому пути: shebang у uvicorn указывает на /app/.venv/bin/python
WORKDIR /repo
COPY . .
RUN uv sync --frozen --no-dev --no-editable --package tilhero-tts

# Голоса Piper (MIT, rhasspy/piper v0.0.2): en-US — ryan (high), en-GB — southern english female (low).
# Выбор владельца 19.11.2026. Смена голоса — новый архив, его SHA-256 и TTS_VOICE_EN_* в settings.
FROM debian:bookworm-slim AS voices
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /voices
ARG PIPER_RELEASE=https://github.com/rhasspy/piper/releases/download/v0.0.2
RUN set -eu; \
    fetch() { curl -fsSL --retry 3 -o "$1.tgz" "$PIPER_RELEASE/voice-$1.tar.gz"; \
              echo "$2  $1.tgz" | sha256sum -c -; tar xzf "$1.tgz"; rm "$1.tgz"; }; \
    fetch en-us-ryan-high de346b054703a190782f49acb9b93c50678a884fede49cfd85429d204802d678; \
    fetch en-gb-southern_english_female-low 7c1bbe23e61a57bdb450b137f69a83ff5358159262e1ed7d2308fa14f4924da9; \
    rm -f MODEL_CARD; ls -la

# Модель распознавания (релиз 5.1, решение владельца 20.11.2026): Systran/faster-whisper-base.en (MIT; CTranslate2-
# конвертация openai/whisper base.en) по закреплённому коммиту. SHA-256 файлов задаются build-arg ASR_SHA256_* —
# заданы: сверяются (несовпадение — сборка падает); не заданы: sha256sum печатается в лог сборки, чтобы закрепить
# суммы следующим коммитом (Hugging Face недоступен со стенда разработки). Другая модель (small.en) — тем же
# механизмом: ASR_MODEL, ASR_REPO, ASR_COMMIT и суммы её файлов.
FROM debian:bookworm-slim AS asr
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*
ARG ASR_MODEL=base.en
ARG ASR_REPO=Systran/faster-whisper-base.en
ARG ASR_COMMIT=3d3d5dee26484f91867d81cb899cfcf72b96be6c
# суммы base.en@3d3d5dee закреплены по первой сборке в prod (20.11.2026); другая модель — свои ASR_SHA256_*
ARG ASR_SHA256_CONFIG=f3bc3821e9fc76a27bae538e11ae5b677dcdd352b4600429ce7951d398569aeb
ARG ASR_SHA256_MODEL=2a166925539a16005f14ff328359f9b9adb9dc4fb631bb3b227526862e93e2ef
ARG ASR_SHA256_TOKENIZER=929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df
ARG ASR_SHA256_VOCABULARY=ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf
WORKDIR /asr/${ASR_MODEL}
RUN set -eu; \
    fetch() { curl -fsSL --retry 3 -o "$1" "https://huggingface.co/$ASR_REPO/resolve/$ASR_COMMIT/$1"; \
              if [ -n "$2" ]; then echo "$2  $1" | sha256sum -c -; \
              else echo "ASR_SHA256 not pinned for $ASR_REPO@$ASR_COMMIT/$1:"; sha256sum "$1"; fi; }; \
    fetch config.json "$ASR_SHA256_CONFIG"; \
    fetch model.bin "$ASR_SHA256_MODEL"; \
    fetch tokenizer.json "$ASR_SHA256_TOKENIZER"; \
    fetch vocabulary.txt "$ASR_SHA256_VOCABULARY"; \
    ls -la

# Китайский синтез (спринт 10, К12): Kokoro-82M v1.1-zh (Apache-2.0, hexgrad), ONNX-экспорт thewh1teagle/kokoro-onnx,
# релиз model-files-v1.1 (переэкспорт: скорость — float, словарь фонем встроен в модель — config.json не нужен).
# Модель по умолчанию — fp32 kokoro-v1.1-zh.onnx (326 МБ: качество тонов важнее размера; синтез — один раз на фразу,
# дальше кеш Redis и прогрев scripts/warm_zh.py); kokoro-v1.1-zh.fp16.onnx (164 МБ, спектральная корреляция 0,994 к
# fp32) и .int8.onnx (114 МБ, 0,874) — build-arg KOKORO_MODEL (и TTS_ZH_MODEL — его же имя в рантайме). Голоса — все
# 100 дикторов в voices-v1.1-zh.bin (53 МБ): смена голоса — переменной TTS_VOICE_ZH_CN / TTS_VOICE_ZH_CN_M без сборки.
# SHA-256 — build-arg KOKORO_SHA256_MODEL / KOKORO_SHA256_VOICES: заданы — сверяются (несовпадение — сборка падает);
# не заданы — sha256sum печатается в лог сборки («KOKORO_SHA256 not pinned …»). Суммы ниже закреплены 05.12.2026 по
# логу первой сборки в Railway (kokoro-v1.1-zh.onnx 325 506 167 байт, voices-v1.1-zh.bin 53 815 880 байт). Файл
# kokoro-v1.1-zh.onnx в релизе уже заменяли (файл от 1.03.2025 → переэкспорт) — поэтому суммы обязательны. Сумма модели —
# для fp32 kokoro-v1.1-zh.onnx: другой KOKORO_MODEL (например .int8.onnx) — только вместе с его KOKORO_SHA256_MODEL.
FROM debian:bookworm-slim AS kokoro
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*
ARG KOKORO_RELEASE=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1
ARG KOKORO_MODEL=kokoro-v1.1-zh.onnx
ARG KOKORO_SHA256_MODEL=859f9ded9f53be16c24857cdab3254a45da53c3afd5ba6ef134c7de3f822e326
ARG KOKORO_SHA256_VOICES=14cb6186c99e4f6016871405f62046c5df863ae27465cbdc4ee08be7dd703acd
WORKDIR /kokoro
RUN set -eu; \
    fetch() { curl -fsSL --retry 3 -o "$1" "$KOKORO_RELEASE/$1"; \
              if [ -n "$2" ]; then echo "$2  $1" | sha256sum -c -; \
              else echo "KOKORO_SHA256 not pinned for $KOKORO_RELEASE/$1:"; sha256sum "$1"; fi; }; \
    fetch "$KOKORO_MODEL" "$KOKORO_SHA256_MODEL"; \
    fetch voices-v1.1-zh.bin "$KOKORO_SHA256_VOICES"; \
    ls -la

FROM python:3.13-slim
ARG ASR_MODEL=base.en
ARG KOKORO_MODEL=kokoro-v1.1-zh.onnx
# HF_HUB_OFFLINE: модель — только из образа, сети к Hugging Face в рантайме нет и не нужно
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PATH="/app/.venv/bin:$PATH" TTS_VOICES_DIR=/app/voices \
    ASR_MODEL_DIR=/app/asr ASR_MODEL=${ASR_MODEL} HF_HUB_OFFLINE=1 \
    TTS_ZH_MODEL_DIR=/app/kokoro TTS_ZH_MODEL=${KOKORO_MODEL}
# onnxruntime (Piper, Kokoro, VAD faster-whisper) и ctranslate2 — C++: libstdc++ и libgcc_s; espeak-ng (зависимость
# kokoro-onnx, для китайского не используется) — своя библиотека в колесе espeakng-loader
RUN apt-get update && apt-get install -y --no-install-recommends libstdc++6 libgcc-s1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --no-create-home app
WORKDIR /app/service
COPY --from=build /app/.venv /app/.venv
COPY --from=voices /voices /app/voices
COPY --from=asr /asr /app/asr
COPY --from=kokoro /kokoro /app/kokoro
# Релиз 11.1: список текстов автопрогрева узбекского (TTS_UZ_AUTOWARM) — генерируется scripts/gen_uz_texts.py из сида
COPY services/tts/data/uz_texts.json /app/data/uz_texts.json
ENV TTS_UZ_WARM_TEXTS=/app/data/uz_texts.json
# Спринт 11 (ревью бэкенда 🟡2): том Railway /data/tts монтируется владельцем root, а сервис работает от app (UID
# 10001). Контейнер стартует от root только ради точки входа: она передаёт каталог хранилища (TTS_UZ_STORE_DIR, только
# под /data/) пользователю app и запускает сервис от app через setpriv (util-linux), без новых привилегий.
# RAILWAY_RUN_UID=0 не нужен и не задаётся (весь tts работал бы под root).
COPY --chmod=0555 services/tts/entrypoint.sh /app/entrypoint.sh
EXPOSE 8000
ENTRYPOINT ["/app/entrypoint.sh"]
# Слушает :: в режиме dual-stack (IPv4 + IPv6): healthcheck Railway — IPv4, приватная сеть — оба. PORT — от платформы.
CMD ["python", "-m", "tilhero_common.serve", "tilhero_tts.main:app"]
