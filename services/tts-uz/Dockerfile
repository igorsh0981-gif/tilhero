# syntax=docker/dockerfile:1.7
# tts-uz: сервис синтеза узбекской речи (релиз 11.1) — Python-сервис по шаблону TilHero + torch CPU + веса в образе.
# Модель — SpeechT5-uz (Beehzod/Uzbek_tts_model, MIT) + вокодер HiFi-GAN (microsoft/speecht5_hifigan, MIT), голоса —
# x-vector CMU ARCTIC (Matthijs/cmu-arctic-xvectors); решение владельца 07.12.2026 (docs/sprint11/VOICE-DECISION.md).
# Контекст сборки — корень репозитория (Railway: Root Directory пустой, Dockerfile Path = services/tts-uz/Dockerfile).
# Память сервиса — 3 ГБ (пик RSS на стенде ≈ 1,5–1,6 ГБ), сборщику — ≈ 2 ГБ на проверку образа (selfcheck).
FROM python:3.13-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
# окружение сразу по итоговому пути: shebang у uvicorn указывает на /app/.venv/bin/python
WORKDIR /repo
COPY . .
RUN uv sync --frozen --no-dev --no-editable --package tilhero-tts-uz
# Стек модели (requirements-model.txt): torch 2.6.0+cpu — из индекса PyTorch (в PyPI для Linux только сборка с CUDA),
# transformers и токенизатор — из PyPI, версии закреплены. Пакеты окружения workspace — ограничения из uv.lock: установка
# модели их не меняет (numpy, pyyaml, typing-extensions …).
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu
RUN set -eu; \
    uv pip freeze --python /app/.venv/bin/python | grep -v '^tilhero-' > /tmp/workspace-constraints.txt; \
    uv pip install --python /app/.venv/bin/python --index-strategy unsafe-best-match \
        --extra-index-url "$TORCH_INDEX_URL" -r services/tts-uz/requirements-model.txt \
        -c /tmp/workspace-constraints.txt; \
    uv pip freeze --python /app/.venv/bin/python | grep -iE '^(torch|transformers|tokenizers|sentencepiece|numpy)=='

# Веса — Hugging Face по закреплённым коммитам (коммит фиксирует и содержимое LFS-файлов), каждый файл сверяется по
# SHA-256 из services/tts-uz/weights.sha256 (суммы — лог сборки пробного стенда в Railway 05.12.2026, ветка
# lab/tts-uz; там же получен коммит вокодера, на стенде ревизия была `main`). Несовпадение или лишний/недостающий файл —
# сборка падает и печатает суммы скачанного (смена ревизии = новые ARG здесь + суммы в weights.sha256 одним коммитом).
FROM debian:bookworm-slim AS weights
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*
ARG HF=https://huggingface.co
ARG SPEECHT5_UZ_REPO=Beehzod/Uzbek_tts_model
ARG SPEECHT5_UZ_COMMIT=664ef00152815fd51817b00c5f6072fd14bd1714
ARG HIFIGAN_REPO=microsoft/speecht5_hifigan
ARG HIFIGAN_COMMIT=bb6f429406e86a9992357a972c0698b22043307d
ARG XVECTORS_REPO=Matthijs/cmu-arctic-xvectors
ARG XVECTORS_COMMIT=5c1297a9eb6c91714ea77c0d4ac5aca9b6a952e5
WORKDIR /model
COPY services/tts-uz/weights.sha256 /model/SHA256SUMS
RUN set -eu; \
    fetch() { mkdir -p "$(dirname "$2")"; curl -fsSL --retry 3 -o "$2" "$1"; }; \
    m="$HF/$SPEECHT5_UZ_REPO/resolve/$SPEECHT5_UZ_COMMIT"; \
    for f in added_tokens.json config.json generation_config.json model.safetensors preprocessor_config.json \
             special_tokens_map.json spm_char.model tokenizer_config.json; do fetch "$m/$f" "speecht5/$f"; done; \
    v="$HF/$HIFIGAN_REPO/resolve/$HIFIGAN_COMMIT"; \
    for f in config.json pytorch_model.bin; do fetch "$v/$f" "hifigan/$f"; done; \
    x="$HF/datasets/$XVECTORS_REPO/resolve/$XVECTORS_COMMIT"; \
    for f in README.md spkrec-xvect.zip; do fetch "$x/$f" "xvectors/$f"; done; \
    listed="$(wc -l < SHA256SUMS)"; got="$(find . -type f ! -name SHA256SUMS | wc -l)"; \
    if ! sha256sum --strict -c SHA256SUMS || [ "$listed" != "$got" ]; then \
        echo "WEIGHTS_SHA256 mismatch ($listed listed, $got downloaded) — sums of downloaded files:"; \
        find . -type f ! -name SHA256SUMS -exec sha256sum {} +; exit 1; fi; \
    ls -laR

FROM python:3.13-slim
ARG SPEECHT5_UZ_COMMIT=664ef00152815fd51817b00c5f6072fd14bd1714
ARG HIFIGAN_COMMIT=bb6f429406e86a9992357a972c0698b22043307d
# веса — только из образа: сети к Hugging Face в рантайме нет и не нужно; коммиты — в идентификаторе модели (X-TTS-Model)
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PATH="/app/.venv/bin:$PATH" HOME=/tmp \
    HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 \
    TTS_UZ_MODEL_DIR=/app/model TTS_UZ_SPEECHT5_COMMIT=${SPEECHT5_UZ_COMMIT} TTS_UZ_HIFIGAN_COMMIT=${HIFIGAN_COMMIT}
# torch и sentencepiece — C++: libstdc++, libgcc_s и OpenMP
RUN apt-get update && apt-get install -y --no-install-recommends libstdc++6 libgcc-s1 libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --no-create-home app
WORKDIR /app/service
COPY --from=build /app/.venv /app/.venv
COPY --from=weights /model /app/model
# Проверка образа: загрузка модели тем же кодом, что сервис, и синтез обоими голосами на обычной и медленной скорости;
# в лог сборки — `SELFCHECK tts-uz: ok {…}` и `TTS_UZ_MODEL=<идентификатор>` (то же значение — у tts). Сбой — сборка
# падает (а не первый старт в Railway). Кеши проверки (в т. ч. скрытые каталоги root в /tmp = HOME) удаляются: в
# рантайме процесс app пишет свои.
RUN python -m tilhero_tts_uz.selfcheck && find /tmp -mindepth 1 -delete
USER app
EXPOSE 8000
# Слушает :: в режиме dual-stack (IPv4 + IPv6): healthcheck Railway — IPv4, приватная сеть — оба. PORT — от платформы.
CMD ["python", "-m", "tilhero_common.serve", "tilhero_tts_uz.main:app"]
