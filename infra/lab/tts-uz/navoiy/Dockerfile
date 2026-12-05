# syntax=docker/dockerfile:1.7
# Пробный стенд озвучки узбекского (спринт 11, поток V, К6): Navoiy TTS (aisha-org/navoiy-tts, Apache-2.0) на
# CosyVoice2-0.5B, только CPU. ВРЕМЕННЫЙ сервис, не часть services/tts — удалить после выбора модели.
# Контекст сборки — корень репозитория (Railway: Root Directory пустой, Dockerfile Path =
# infra/lab/tts-uz/navoiy/Dockerfile). Веса скачиваются при сборке (Hugging Face, ревизии закреплены ARG), замер и
# страница — при старте (python -m lab.serve, порт PORT). Память сервиса — 8 ГБ (см. infra/lab/tts-uz/README.md).
ARG PY_IMAGE=python:3.11-slim
FROM ${PY_IMAGE}

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HUB_DISABLE_PROGRESS_BARS=1 HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_ETAG_TIMEOUT=60 HF_HUB_DOWNLOAD_TIMEOUT=120
# g++ — сборка pyworld из исходников (колёс под Linux нет); libsndfile — для soundfile/torchaudio
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates g++ libsndfile1 \
    && rm -rf /var/lib/apt/lists/*

# 1. PyTorch CPU — версия CosyVoice @074ca6dc; CUDA-колёса не нужны (у Railway нет GPU), CPU-сборка в разы меньше.
#    Ограничение версий не даёт зависимостям подтянуть другой torch с PyPI.
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu
RUN pip install --index-url "$TORCH_INDEX_URL" torch==2.3.1 torchaudio==2.3.1 \
    && printf 'torch==2.3.1\ntorchaudio==2.3.1\n' > /tmp/torch-constraints.txt
COPY infra/lab/tts-uz/navoiy/requirements.txt /tmp/requirements.txt
# openai-whisper 20231117 собирается через pkg_resources: setuptools < 81 и без изоляции сборки
RUN pip install -r /tmp/requirements.txt -c /tmp/torch-constraints.txt \
    && pip install "setuptools<81" wheel \
    && pip install --no-deps --no-build-isolation openai-whisper==20231117 \
    && (pip install -c /tmp/torch-constraints.txt pyworld==0.3.4 \
        || echo "pyworld не собрался — обёртка подставит заглушку (нужен только для обучения)") \
    && (pip check || echo "pip check: есть расхождения версий — см. выше") \
    && pip list 2>/dev/null | grep -iE "^(torch|torchaudio|transformers|onnxruntime|numpy|diffusers|hydra-core|lightning|wetext|modelscope|openai-whisper|pyworld) "

# 2. Код CosyVoice — коммит из карточки Navoiy; Matcha-TTS — подмодуль по коммиту, записанному в CosyVoice.
ARG COSYVOICE_COMMIT=074ca6dc9e80a2f424f1f74b48bdd7d3fea531cc
RUN git clone -q https://github.com/FunAudioLLM/CosyVoice /opt/CosyVoice \
    && cd /opt/CosyVoice && git checkout -q "$COSYVOICE_COMMIT" \
    && git submodule update -q --init third_party/Matcha-TTS \
    && git log -1 --format='CosyVoice %H %ci' && git -C third_party/Matcha-TTS log -1 --format='Matcha-TTS %H' \
    && cp examples/libritts/cosyvoice2/conf/cosyvoice2.yaml reference-cosyvoice2.yaml \
    && rm -rf .git third_party/Matcha-TTS/.git examples runtime docker

# 3. Веса. Navoiy — коммит последней версии репозитория; CosyVoice2-0.5B — ревизия из карточки Navoiy (без llm.pt:
#    его заменяет чекпоинт Navoiy). Сбой скачивания не валит сборку: страница покажет «не удалось: причина»
#    (LAB_FETCH_STRICT=1 — валить). В лог сборки — коммиты, размеры и SHA-256 файлов (строки LAB_FETCH).
ARG NAVOIY_REVISION=9445f41ee5f38bd3a34eb16b0279dc05f9997fc2
ARG COSYVOICE2_REVISION=eec1ae6c79877dbd9379285cf8789c9e0879293d
ARG LAB_FETCH_STRICT=0
COPY infra/lab/tts-uz/lab/fetch.py /opt/lab-fetch.py
# Референс по умолчанию — официальный промпт CosyVoice (Apache-2.0); голос для продукта — вопрос владельцу (README)
RUN python /opt/lab-fetch.py navoiy \
    && mkdir -p /models/navoiy/ref && cp /opt/CosyVoice/asset/zero_shot_prompt.wav /models/navoiy/ref/ \
    && du -sh /models/navoiy/* /opt/CosyVoice
# FST нормализатора wetext (фронтенд CosyVoice берёт их из ModelScope при создании модели) — заранее, в образ: старт
# без сети. Стенд синтезирует с text_frontend=False (узбекский нормализует uztts / lab.textnorm), wetext не нужен для
# звука, но без файлов CosyVoice ходил бы в сеть при каждом старте. Сбой — не фатален (фронтенд CosyVoice без wetext).
ENV MODELSCOPE_CACHE=/models/navoiy/modelscope
RUN (python -c "from wetext import Normalizer; Normalizer(); print('wetext: FST в образе')" \
     || echo "wetext: FST не скачаны — CosyVoice обойдётся без своего нормализатора") \
    && chmod -R a+rwX /models/navoiy/modelscope 2>/dev/null || true

# 4. Стенд
COPY infra/lab/tts-uz/lab /app/lab
ENV LAB_CANDIDATES=navoiy LAB_MODELS_DIR=/models LAB_OUT_DIR=/tmp/lab-out LAB_TITLE="Navoiy (CosyVoice2)" \
    HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 NAVOIY_COSYVOICE_DIR=/opt/CosyVoice \
    COSYVOICE_COMMIT=${COSYVOICE_COMMIT} NAVOIY_REVISION=${NAVOIY_REVISION} COSYVOICE2_REVISION=${COSYVOICE2_REVISION}
# процесс — не root: кеши библиотек в /tmp (librosa/numba с cache=True иначе падают «no locator available»)
ENV HOME=/tmp NUMBA_CACHE_DIR=/tmp/numba-cache MPLCONFIGDIR=/tmp/matplotlib HF_HOME=/tmp/hf
WORKDIR /app
# Проверка образа (лог сборки, строки SELFCHECK): импорт всех модулей пути инференса CosyVoice2 и Matcha, ссылки
# !new/!name из cosyvoice2.yaml тем же pydoc.locate, что у hyperpyyaml, и (LAB_SELFCHECK_DEEP=1) загрузка модели с
# синтезом одного слова — тем же кодом, что на стенде. Сбой не валит сборку: страница покажет ту же причину.
ARG LAB_SELFCHECK_DEEP=1
# /tmp очищается в том же слое: кеши numba/matplotlib от root иначе не дали бы процессу app писать свои
RUN deep=""; [ "$LAB_SELFCHECK_DEEP" = "1" ] && deep="--deep"; \
    timeout 1800 python -m lab.selfcheck $deep navoiy || echo "SELFCHECK: есть ошибки — см. строки SELFCHECK выше"; \
    rm -rf /tmp/* /tmp/.[!.]* 2>/dev/null; true
RUN useradd --system --uid 10001 --no-create-home app
USER app
EXPOSE 8080
CMD ["python", "-m", "lab.serve"]
