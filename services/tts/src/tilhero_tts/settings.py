"""Настройки tts. Голоса Piper, модель Kokoro v1.1-zh (спринт 10) и модель распознавания faster-whisper лежат в образе
(`TTS_VOICES_DIR`, `TTS_ZH_MODEL_DIR`, `ASR_MODEL_DIR`; скачиваются при сборке Dockerfile)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from tilhero_common.settings import ServiceSettings

# спринт 10 (К12, content.ts Voice): + китайский zh-CN (женский голос Kokoro), zh-CN-m (мужской)
Variant = Literal["en-GB", "en-US", "zh-CN", "zh-CN-m"]
ZH_VARIANTS = frozenset({"zh-CN", "zh-CN-m"})
_KOKORO_VOICE = r"^z[fm]_[0-9]{3}$"


class Settings(ServiceSettings):
    service_name: str = "tts"
    port: int = 8115

    # piper — нейронный синтез (prod); fake — детерминированный MP3-заглушка без модели (dev/test, CI)
    tts_engine: Literal["piper", "fake"] = "piper"
    tts_voices_dir: str = "/app/voices"
    # голос по варианту: имя модели `<name>.onnx` (+ `.onnx.json`) в TTS_VOICES_DIR; выбор владельца 19.11.2026
    tts_voice_en_us: str = "en-us-ryan-high"
    tts_voice_en_gb: str = "en-gb-southern_english_female-low"
    # скорость: length_scale Piper (> 1 — медленнее); slow — дети 6–13
    tts_length_scale_normal: float = Field(default=1.0, gt=0.5, le=2.0)
    tts_length_scale_slow: float = Field(default=1.2, gt=0.5, le=2.0)
    tts_max_text_chars: int = Field(default=400, ge=10, le=2000)
    tts_mp3_bitrate_kbps: int = Field(default=64, ge=32, le=192)
    # одновременных синтезов (CPU); остальные ждут
    tts_concurrency: int = Field(default=2, ge=1, le=16)
    tts_synth_timeout_seconds: float = Field(default=12.0, gt=0, le=60)
    # кеш MP3 в Redis: фразы контента повторяются у всех учеников
    tts_cache_ttl_days: int = Field(default=30, ge=1, le=365)
    tts_cache_namespace: str = "tts:v1"

    # Спринт 10 (К12, INTERNAL_API §5): китайский — Kokoro-82M v1.1-zh (Apache-2.0), ONNX-экспорт
    # thewh1teagle/kokoro-onnx (релиз model-files-v1.1), ONNX Runtime CPU; G2P — tilhero_tts.zh_g2p (misaki zh).
    # Модель и голоса — в образе (Dockerfile, SHA-256); словарь фонем — встроен в модель (или TTS_ZH_VOCAB_CONFIG —
    # config.json v1.1-zh).
    # Выключено (false) — китайский 503 SPEECH_UNAVAILABLE (клиент — синтез устройства), английский не затронут.
    tts_zh_enabled: bool = True
    tts_zh_model_dir: str = "/app/kokoro"
    # fp32 (по умолчанию: качество тонов) | .fp16 (вдвое меньше, спектр 0,994 к fp32) | .int8 (114 МБ, 0,874)
    tts_zh_model: str = Field(default="kokoro-v1.1-zh.onnx", pattern=r"^kokoro-v1\.1-zh(\.fp16|\.int8)?\.onnx$")
    tts_zh_voices: str = "voices-v1.1-zh.bin"
    tts_zh_vocab_config: str | None = None
    # голоса из voices-v1.1-zh.bin (100 дикторов LongMaoData): zf_001 и zm_010 — образцы карточки модели (HEARME_*);
    # смена — переменной, без пересборки образа (все голоса — в файле)
    tts_voice_zh_cn: str = Field(default="zf_001", pattern=_KOKORO_VOICE)
    tts_voice_zh_cn_m: str = Field(default="zm_010", pattern=_KOKORO_VOICE)
    # скорость Kokoro (> 1 — быстрее); slow — повторное прослушивание (детям китайский недоступен, К15)
    tts_zh_speed_normal: float = Field(default=1.0, ge=0.5, le=2.0)
    tts_zh_speed_slow: float = Field(default=0.8, ge=0.5, le=2.0)
    # одновременных синтезов китайского и потоков ONNX Runtime на синтез (CPU; английский — своя очередь)
    tts_zh_concurrency: int = Field(default=1, ge=1, le=8)
    tts_zh_threads: int = Field(default=2, ge=1, le=16)
    # словарь фраз pypinyin_dict для G2P (как в misaki): ~+200 МБ памяти; false — экономия памяти ценой точности
    # пиньиня редких сочетаний многозначных иероглифов (лексика HSK 1–3 — в основном словаре pypinyin)
    tts_zh_large_pinyin: bool = True
    # Ревью фронтенда спринта 10 M10-2: авторский пиньинь контента вместо G2P для многочтений (长 cháng, 还 huán…) —
    # подсказки catalog `GET /internal/v1/tts/pinyin-hints` (CATALOG_URL; нет — G2P как раньше), обновление по ETag
    # раз в TTS_ZH_HINTS_REFRESH_SECONDS, после сбоя — через TTS_ZH_HINTS_RETRY_SECONDS
    catalog_url: str | None = None
    tts_zh_hints_enabled: bool = True
    tts_zh_hints_refresh_seconds: int = Field(default=600, ge=30, le=86_400)
    tts_zh_hints_retry_seconds: int = Field(default=60, ge=5, le=3_600)
    tts_zh_hints_timeout_seconds: float = Field(default=10.0, gt=0, le=60)

    # Распознавание речи (релиз 5.1, решение владельца 20.11.2026): оценка произношения на своём сервере.
    # whisper — faster-whisper (CTranslate2, CPU, int8), модель в образе; fake — детерминированная заглушка (dev/test)
    asr_engine: Literal["whisper", "fake"] = "whisper"
    # модель: каталог <ASR_MODEL_DIR>/<ASR_MODEL> (config.json, model.bin, tokenizer.json, vocabulary.txt)
    asr_model: str = Field(default="base.en", pattern=r"^[a-z0-9][a-z0-9._-]{0,40}$")
    asr_model_dir: str = "/app/asr"
    # 1 — жадное декодирование (быстрее на CPU), до 5 — поиск лучом (точнее, дольше)
    asr_beam_size: int = Field(default=1, ge=1, le=5)
    # одновременных распознаваний (CPU); остальные ждут в пределах таймаута
    asr_concurrency: int = Field(default=1, ge=1, le=8)
    asr_cpu_threads: int = Field(default=2, ge=1, le=16)
    # ожидание очереди + распознавание (ai-gateway ждёт попытку ≤ 12 с)
    asr_timeout_seconds: float = Field(default=10.0, gt=0, le=60)

    @model_validator(mode="after")
    def _engine_guard(self) -> Settings:
        if self.catalog_url is not None and not self.catalog_url.strip():
            self.catalog_url = None
        if self.catalog_url is not None and not self.catalog_url.startswith(("http://", "https://")):
            raise ValueError("CATALOG_URL must start with http:// or https://")
        if self.is_secure_env and self.tts_engine == "fake":
            raise ValueError("TTS_ENGINE=fake is not allowed in stage/prod")
        if self.is_secure_env and self.asr_engine == "fake":
            raise ValueError("ASR_ENGINE=fake is not allowed in stage/prod")
        return self

    @property
    def asr_model_path(self) -> Path:
        return Path(self.asr_model_dir) / self.asr_model

    def voice_for(self, variant: Variant) -> str:
        if variant == "zh-CN":
            return self.tts_voice_zh_cn
        if variant == "zh-CN-m":
            return self.tts_voice_zh_cn_m
        return self.tts_voice_en_us if variant == "en-US" else self.tts_voice_en_gb

    def voice_key(self, variant: Variant) -> str:
        """Голос в ключе кеша MP3: английский — имя голоса Piper (как до спринта 10); китайский — модель и голос
        («kokoro-v1.1-zh:zf_001»): смена модели (fp32 → int8) не отдаёт звук прежней модели из кеша."""
        voice = self.voice_for(variant)
        if variant in ZH_VARIANTS:
            return f"{self.tts_zh_model.removesuffix('.onnx')}:{voice}"
        return voice


@lru_cache
def get_settings() -> Settings:
    return Settings()
