# syntax=docker/dockerfile:1.7
# Пробный стенд озвучки узбекского (спринт 11, поток V, К6): Chatterbox-uz (UAzimov/Uzbek-tts-chatterbox, MIT, LoRA
# поверх ResembleAI/chatterbox) и SpeechT5-uz (Beehzod/Uzbek_tts_model, MIT) — один стек (torch 2.6, transformers
# 4.46), прогон по очереди, каждый в своём процессе. Только CPU. ВРЕМЕННЫЙ сервис, не часть services/tts.
# Контекст сборки — корень репозитория (Railway: Root Directory пустой, Dockerfile Path =
# infra/lab/tts-uz/chatterbox/Dockerfile). Веса — при сборке, замер и страница — при старте. Память сервиса — 8 ГБ.
ARG PY_IMAGE=python:3.11-slim
FROM ${PY_IMAGE}

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HUB_DISABLE_PROGRESS_BARS=1 HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_ETAG_TIMEOUT=60 HF_HUB_DOWNLOAD_TIMEOUT=120
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates libsndfile1 \
    && rm -rf /var/lib/apt/lists/*

# 1. PyTorch CPU 2.6.0 (версия chatterbox-tts 0.1.2); ограничение не даёт зависимостям подтянуть CUDA-сборку с PyPI.
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu
RUN pip install --index-url "$TORCH_INDEX_URL" torch==2.6.0 torchaudio==2.6.0 \
    && printf 'torch==2.6.0\ntorchaudio==2.6.0\n' > /tmp/torch-constraints.txt
COPY infra/lab/tts-uz/chatterbox/requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt -c /tmp/torch-constraints.txt \
    && pip list 2>/dev/null | grep -iE "^(torch|torchaudio|transformers|peft|chatterbox-tts|s3tokenizer|numpy) "

# 2. Инструментарий дообучения (Apache-2.0): его код модели (src/chatterbox_, режим Standard) — тот, на котором обучен
#    адаптер. Коммит из карточки адаптера не опубликован — закреплён текущий main (2026-11-04).
ARG CHATTERBOX_TOOLKIT_COMMIT=2a6aba38365782fce8258a6f51708ac19c8093ce
RUN git clone -q https://github.com/gokhaneraslan/chatterbox-finetuning /opt/chatterbox-finetuning \
    && cd /opt/chatterbox-finetuning && git checkout -q "$CHATTERBOX_TOOLKIT_COMMIT" \
    && git log -1 --format='chatterbox-finetuning %H %ci' \
    && rm -rf .git MyTTSDataset FileBasedDataset speaker_reference

# 3. Веса (Hugging Face, ревизии закреплены; SpeechT5 HiFi-GAN — main: коммит печатается в лог, закрепить следующим
#    коммитом). Сбой скачивания не валит сборку — страница покажет причину (LAB_FETCH_STRICT=1 — валить).
ARG CHATTERBOX_BASE_REVISION=5bb1f6ee58e50c3b8d408bc82a6d3740c2db6e18
ARG CHATTERBOX_UZ_REVISION=5b0c928a68894bd0c33ea7773d8a30ff191a9ef5
ARG SPEECHT5_UZ_REVISION=664ef00152815fd51817b00c5f6072fd14bd1714
ARG SPEECHT5_HIFIGAN_REVISION=main
ARG XVECTORS_REVISION=5c1297a9eb6c91714ea77c0d4ac5aca9b6a952e5
ARG LAB_FETCH_STRICT=0
COPY infra/lab/tts-uz/lab/fetch.py /opt/lab-fetch.py
RUN python /opt/lab-fetch.py speecht5-uz chatterbox-uz && du -sh /models/*/*

# 4. Стенд: сначала лёгкий SpeechT5 (страница наполняется за минуты), затем Chatterbox-uz
COPY infra/lab/tts-uz/lab /app/lab
ENV LAB_CANDIDATES=speecht5-uz,chatterbox-uz LAB_MODELS_DIR=/models LAB_OUT_DIR=/tmp/lab-out \
    LAB_TITLE="Chatterbox-uz + SpeechT5-uz" HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
    CHATTERBOX_TOOLKIT_DIR=/opt/chatterbox-finetuning CHATTERBOX_TOOLKIT_COMMIT=${CHATTERBOX_TOOLKIT_COMMIT} \
    CHATTERBOX_BASE_REVISION=${CHATTERBOX_BASE_REVISION} CHATTERBOX_UZ_REVISION=${CHATTERBOX_UZ_REVISION} \
    SPEECHT5_UZ_REVISION=${SPEECHT5_UZ_REVISION} SPEECHT5_HIFIGAN_REVISION=${SPEECHT5_HIFIGAN_REVISION} \
    XVECTORS_REVISION=${XVECTORS_REVISION}
# процесс — не root: кеши библиотек в /tmp (librosa/numba с cache=True иначе падают «no locator available»)
ENV HOME=/tmp NUMBA_CACHE_DIR=/tmp/numba-cache MPLCONFIGDIR=/tmp/matplotlib HF_HOME=/tmp/hf
WORKDIR /app
RUN python -m lab.selfcheck speecht5-uz chatterbox-uz || echo "SELFCHECK: есть ошибки — см. выше"
RUN useradd --system --uid 10001 --no-create-home app
USER app
EXPOSE 8080
CMD ["python", "-m", "lab.serve"]
