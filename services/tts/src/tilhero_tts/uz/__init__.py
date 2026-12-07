"""Узбекская озвучка (спринт 11, INTERNAL_API §6): движок за интерфейсом `UzSynthesizer` (base.py), нормализация
текста (text.py), порядок ответа, живой лимит и прогрев (speech.py), постоянное хранилище (tilhero_tts.store).

Движок — `TTS_UZ_ENGINE`:
- `remote` (по умолчанию) — отдельный сервис синтеза `TTS_UZ_ENGINE_URL` (remote.py, контракт — README);
- `fake` — детерминированный звук без модели (стенд e2e, CI; в stage/prod запрещён);
- иное имя — адаптер модели в процессе tts: модуль `tilhero_tts.uz.<engine>` с фабрикой `create(settings) ->
  UzSynthesizer` (поток V, после выбора модели владельцем).
Сбой загрузки движка не фатален (как Kokoro): английский, китайский и распознавание работают, `/health/voices` —
`uz: failed`, готовый звук из хранилища и Redis отдаётся, промах — 503 VOICE_UNAVAILABLE.
"""

from __future__ import annotations

import importlib
import logging
from collections.abc import Callable
from typing import Final

from tilhero_common.http_client import ServiceClient
from tilhero_tts.settings import Settings
from tilhero_tts.store import AudioStore
from tilhero_tts.uz.base import EngineError, EngineUnavailable, PcmUzSynthesizer, UzAudio, UzSynthesizer, encode_mp3
from tilhero_tts.uz.fake import FakeUzSynthesizer
from tilhero_tts.uz.remote import ENGINE_SERVICE, RemoteUzSynthesizer
from tilhero_tts.uz.speech import SpeechFailed, UzSpeech, VoiceNotPrepared, VoiceUnavailable
from tilhero_tts.uz.text import normalize_uz

log = logging.getLogger("tilhero.tts.uz")

# модули пакета, которые не адаптеры модели
_NOT_ENGINES: Final = frozenset({"autowarm", "base", "fake", "gate", "remote", "speech", "text"})


def create_engine(settings: Settings, client: Callable[[], ServiceClient] | None = None) -> UzSynthesizer:
    name = settings.tts_uz_engine
    if name == "fake":
        return FakeUzSynthesizer(settings)
    if name == "remote":
        return RemoteUzSynthesizer(settings, client)
    if name in _NOT_ENGINES:
        raise RuntimeError(f"TTS_UZ_ENGINE={name} is not an engine")
    module = importlib.import_module(f"tilhero_tts.uz.{name}")
    factory = getattr(module, "create", None)
    if not callable(factory):
        raise RuntimeError(f"tilhero_tts.uz.{name} has no create(settings)")
    engine = factory(settings)
    if not isinstance(engine, UzSynthesizer):
        raise RuntimeError(f"tilhero_tts.uz.{name}.create() is not a UzSynthesizer")
    return engine


def build_uz_speech(settings: Settings, client: Callable[[], ServiceClient] | None = None,
                    engine: UzSynthesizer | None = None) -> UzSpeech:
    """При старте, в потоке: хранилище открывается всегда (`uz_store` в /health/voices и при выключенном голосе),
    движок — только при TTS_UZ_ENABLED=true; сбой его загрузки — голос uz failed (сервис работает)."""
    store = AudioStore(settings.tts_uz_store_dir, settings.tts_uz_store_max_mb)
    store.open()
    speech = UzSpeech(settings=settings, store=store)
    if not settings.tts_uz_enabled:
        return speech
    try:
        candidate = engine if engine is not None else create_engine(settings, client)
        if not settings.uz_model_id:
            raise RuntimeError("TTS_UZ_MODEL is required (cache key)")
        candidate.load()
        speech.engine = candidate
        log.info("uz voice engine loaded", extra={"engine": candidate.name, "voice": settings.voice_key("uz-UZ")})
    except Exception as exc:  # MemoryError тоже: английский, китайский и распознавание должны работать
        speech.load_error = type(exc).__name__
        log.error("uz voice engine failed to load: Uzbek voice unavailable",
                  extra={"error_type": type(exc).__name__, "error": str(exc)[:200]})
    return speech


__all__ = [
    "ENGINE_SERVICE",
    "EngineError",
    "EngineUnavailable",
    "FakeUzSynthesizer",
    "PcmUzSynthesizer",
    "RemoteUzSynthesizer",
    "SpeechFailed",
    "UzAudio",
    "UzSpeech",
    "UzSynthesizer",
    "VoiceNotPrepared",
    "VoiceUnavailable",
    "build_uz_speech",
    "create_engine",
    "encode_mp3",
    "normalize_uz",
]
