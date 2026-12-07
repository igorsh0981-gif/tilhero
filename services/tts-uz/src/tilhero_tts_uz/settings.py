"""Настройки tts-uz — сервиса синтеза узбекской речи (релиз 11.1, решение владельца 07.12.2026).

Модель — SpeechT5-uz (`Beehzod/Uzbek_tts_model`, MIT) с вокодером HiFi-GAN (`microsoft/speecht5_hifigan`, MIT), 16 кГц;
голос SpeechT5 задаёт x-vector диктора (512 чисел) из `Matthijs/cmu-arctic-xvectors`. Веса лежат в образе
(`TTS_UZ_MODEL_DIR`, скачиваются при сборке по закреплённым коммитам с проверкой SHA-256 — Dockerfile), сети к Hugging
Face в рантайме нет.

Голоса (контракт tts, уточнение 6 спринта 11): `uz-UZ` — x-vector `TTS_UZ_VOICE_XVECTOR` (по умолчанию `slt` — женский
голос CMU ARCTIC, выбор владельца по стенду), `uz-UZ-m` — `TTS_UZ_VOICE_M_XVECTOR` (по умолчанию `bdl` — мужской голос
той же записи ARCTIC, что и `slt`). Значение — диктор (`bdl`: его фраза `arctic_a0508`, та же, что у голоса стенда) или
диктор и фраза (`rms-a0123`, `bdl-b0001`).

Модель в ответе (`X-TTS-Model`, `/health/ready`) — `speecht5-uz-<коммит>.hifigan-<коммит>.xv-<голос>-<голос>`: смена
весов или голоса меняет идентификатор, и tts (ключ кеша и хранилища — от `TTS_UZ_MODEL`) не отдаст звук прежнего голоса
под новым ключом. `TTS_UZ_MODEL` здесь необязателен: задан — должен совпасть с вычисленным (иначе ошибка запуска с
обоими значениями), это защита от расхождения переменной tts с образом и голосами.
"""

from __future__ import annotations

import math
import os
from functools import lru_cache
from pathlib import Path
from typing import Final, Literal

from pydantic import Field, field_validator, model_validator

from tilhero_common.settings import ServiceSettings

# закреплённые коммиты Hugging Face (они же — build-arg Dockerfile; веса сверяются по SHA-256 при сборке)
SPEECHT5_UZ_COMMIT: Final = "664ef00152815fd51817b00c5f6072fd14bd1714"
HIFIGAN_COMMIT: Final = "bb6f429406e86a9992357a972c0698b22043307d"
# дикторы CMU ARCTIC с x-vector в Matthijs/cmu-arctic-xvectors
SPEAKERS: Final = ("awb", "bdl", "clb", "jmk", "ksp", "rms", "slt")
# фраза x-vector голоса стенда: cmu_us_slt_arctic-wav-arctic_a0508 (индекс 7306 — пример из документации transformers)
DEFAULT_UTTERANCE: Final = "a0508"
XVECTOR_PATTERN: Final = r"^(awb|bdl|clb|jmk|ksp|rms|slt)(-[ab][0-9]{4})?$"
_COMMIT: Final = r"^[0-9a-f]{40}$"
# как TTS_UZ_MODEL у tts: идентификатор попадает в ключ кеша Redis и путь файла хранилища
MODEL_ID_PATTERN: Final = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"
Voice = Literal["uz-UZ", "uz-UZ-m"]
VOICES: Final[tuple[Voice, ...]] = ("uz-UZ", "uz-UZ-m")


def xvector_tag(spec: str) -> str:
    """`slt` и `slt-a0508` — один голос (фраза по умолчанию), тег — `slt`; иначе — значение как есть."""
    return spec.removesuffix(f"-{DEFAULT_UTTERANCE}")


def cpu_limit() -> int:
    """Ядер для потоков torch: видимые процессу, но не больше квоты cgroup (Railway показывает ядра хоста, а лимит vCPU
    задаёт квотой — без поправки torch запустит потоков больше, чем есть ядер)."""
    try:
        cpus = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        cpus = os.cpu_count() or 1
    quota: float | None = None
    try:
        raw = Path("/sys/fs/cgroup/cpu.max").read_text().split()
        if len(raw) == 2 and raw[0] != "max":
            quota = int(raw[0]) / int(raw[1])
    except (OSError, ValueError):
        quota = None
    if quota:
        cpus = min(cpus, max(1, math.ceil(quota)))
    return max(1, cpus)


class Settings(ServiceSettings):
    service_name: str = "tts-uz"
    port: int = 8119

    # speecht5 — модель в образе (prod); fake — детерминированный тон без весов и torch (тесты, стенд); в stage/prod
    # запрещён
    tts_uz_engine: Literal["speecht5", "fake"] = "speecht5"
    # каталог весов образа: speecht5/ (модель и токенизатор), hifigan/ (вокодер), xvectors/spkrec-xvect.zip
    tts_uz_model_dir: str = "/app/model"
    tts_uz_speecht5_commit: str = Field(default=SPEECHT5_UZ_COMMIT, pattern=_COMMIT)
    tts_uz_hifigan_commit: str = Field(default=HIFIGAN_COMMIT, pattern=_COMMIT)
    # ожидаемая модель (то же значение, что TTS_UZ_MODEL у tts); пусто — вычисленная из весов и голосов
    tts_uz_model: str = Field(default="", pattern=r"^([A-Za-z0-9][A-Za-z0-9._-]{0,63})?$")
    # голоса: x-vector диктора CMU ARCTIC (диктор или диктор-фраза)
    tts_uz_voice_xvector: str = Field(default="slt", pattern=XVECTOR_PATTERN)
    tts_uz_voice_m_xvector: str = Field(default="bdl", pattern=XVECTOR_PATTERN)
    # потоков torch на синтез; пусто — ядер контейнера (квота cgroup)
    tts_uz_threads: int | None = Field(default=None, ge=1, le=64)
    # синтезов одновременно (CPU; tts и так присылает не больше TTS_UZ_CONCURRENCY своих) и ожидание места в очереди
    tts_uz_concurrency: int = Field(default=1, ge=1, le=4)
    tts_uz_queue_timeout_seconds: float = Field(default=30.0, gt=0, le=600)
    # текст запроса после канона апострофов — не длиннее (как /speech/prepare у tts: 200 знаков ≈ 15 с синтеза на
    # 2 vCPU; длиннее — 422, tts ответит SPEECH_UNAVAILABLE, клиент — голос устройства)
    tts_uz_max_text_chars: int = Field(default=200, ge=10, le=400)
    # длинный текст делится на части не длиннее (по предложениям, затем по запятым и словам) и склеивается с паузой
    tts_uz_segment_chars: int = Field(default=150, ge=20, le=400)
    tts_uz_pause_ms: int = Field(default=250, ge=0, le=2000)

    @field_validator("tts_uz_threads", mode="before")
    @classmethod
    def _empty_threads(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @model_validator(mode="after")
    def _guard(self) -> Settings:
        if self.is_secure_env and self.tts_uz_engine == "fake":
            raise ValueError("TTS_UZ_ENGINE=fake is not allowed in stage/prod")
        model = self.model_id
        if len(model) > 64:
            raise ValueError(f"model id is longer than 64 chars: {model}")
        if self.tts_uz_model and self.tts_uz_model != model:
            raise ValueError(f"TTS_UZ_MODEL={self.tts_uz_model} does not match the image weights and voices: {model} "
                             "(TTS_UZ_VOICE_XVECTOR / TTS_UZ_VOICE_M_XVECTOR changed? update TTS_UZ_MODEL here and "
                             "in tts, then warm the store again)")
        return self

    @property
    def model_id(self) -> str:
        """`X-TTS-Model`: коммиты весов и голоса (шаблон TTS_UZ_MODEL у tts — без «@» и «+»)."""
        if self.tts_uz_engine == "fake":
            base = "fake-uz"
        else:
            base = f"speecht5-uz-{self.tts_uz_speecht5_commit[:7]}.hifigan-{self.tts_uz_hifigan_commit[:7]}"
        return f"{base}.xv-{xvector_tag(self.tts_uz_voice_xvector)}-{xvector_tag(self.tts_uz_voice_m_xvector)}"

    @property
    def xvectors(self) -> dict[Voice, str]:
        return {"uz-UZ": self.tts_uz_voice_xvector, "uz-UZ-m": self.tts_uz_voice_m_xvector}

    @property
    def threads(self) -> int:
        return self.tts_uz_threads or cpu_limit()


@lru_cache
def get_settings() -> Settings:
    return Settings()
