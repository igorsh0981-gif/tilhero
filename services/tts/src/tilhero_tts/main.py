"""tts: серверная озвучка фраз контента (английский — Piper, китайский — Kokoro v1.1-zh, спринт 10) и распознавание
речи для оценки произношения (релиз 5.1). Без БД и шины: Redis — кеш MP3 (отдельный бинарный клиент: общий клиент
Runtime декодирует ответы в строки). Голоса Piper, модель Kokoro и модель faster-whisper грузятся при старте; без Piper
или Whisper сервис не стартует, без Kokoro — стартует без китайского голоса (503 VOICE_UNAVAILABLE, `/health/voices`).

Спринт 10 (ревью фронтенда M10-2): исходящий вызов — catalog `GET /internal/v1/tts/pinyin-hints`
(CATALOG_URL): авторский пиньинь китайского контента для озвучки, фоновое обновление по ETag.

Спринт 11 (INTERNAL_API §6): узбекский — `tilhero_tts.uz` (движок за интерфейсом, постоянное хранилище, прогрев).
Хранилище открывается при старте всегда, движок — при TTS_UZ_ENABLED=true (сбой загрузки не фатален: uz failed).
Удалённый движок (`TTS_UZ_ENGINE=remote`) — второй исходящий вызов: сервис синтеза `tts-uz` (TTS_UZ_ENGINE_URL,
внутренний JWT издателя tts). Релиз 11.1: `TTS_UZ_AUTOWARM=true` — после старта фоновый автопрогрев хранилища
(uz/autowarm.py)."""

from __future__ import annotations

import asyncio
import logging

import httpx
from fastapi import FastAPI
from redis.asyncio import Redis

from tilhero_common.app import Runtime, create_app
from tilhero_tts.api import health_router, router
from tilhero_tts.asr import FakeRecognizer, WhisperRecognizer, build_recognizer
from tilhero_tts.hints import CATALOG, PinyinHints
from tilhero_tts.recognize import AudioBodyMiddleware
from tilhero_tts.recognize import router as recognize_router
from tilhero_tts.settings import Settings, get_settings
from tilhero_tts.synth import Synthesizer, build_synthesizer, zh_state
from tilhero_tts.uz import ENGINE_SERVICE, UzSpeech, UzSynthesizer, build_uz_speech
from tilhero_tts.uz.autowarm import AutoWarm

log = logging.getLogger("tilhero.tts")


async def refresh_hints(runtime: Runtime, hints: PinyinHints, settings: Settings) -> None:
    """Фоновое обновление подсказок чтения: сразу, затем раз в TTS_ZH_HINTS_REFRESH_SECONDS (по ETag); сбой catalog —
    повтор через TTS_ZH_HINTS_RETRY_SECONDS, озвучка идёт с прежними подсказками или G2P."""
    client = runtime.client(CATALOG)
    while True:
        try:
            await hints.refresh(client)
            delay: float = settings.tts_zh_hints_refresh_seconds
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("pinyin hints refresh failed", extra={"error_type": type(exc).__name__,
                                                              "code": getattr(exc, "code", None)})
            delay = settings.tts_zh_hints_retry_seconds
        await asyncio.sleep(delay)


def build_app(settings: Settings | None = None, runtime: Runtime | None = None, *,
              synth: Synthesizer | None = None,
              recognizer: FakeRecognizer | WhisperRecognizer | None = None,
              hints: PinyinHints | None = None,
              catalog_transport: httpx.AsyncBaseTransport | None = None,
              uz_engine: UzSynthesizer | None = None,
              uz_engine_transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    """hints — для тестов (готовые подсказки без catalog), catalog_transport — подмена сети до catalog в тестах; в prod
    подсказки грузятся с CATALOG_URL при включённом китайском. Спринт 11: uz_engine — готовый движок узбекского
    (тесты; иначе по TTS_UZ_ENGINE), uz_engine_transport — подмена сети до сервиса синтеза tts-uz."""
    settings = settings or get_settings()
    runtime = runtime or Runtime(settings)
    app = create_app(settings, routers=[router, recognize_router, health_router], runtime=runtime,
                     title="TilHero tts-service")
    # WAV до 600 000 байт для маршрута распознавания при общем лимите тела 256 КиБ — снаружи общего middleware
    app.add_middleware(AudioBodyMiddleware)
    app.state.synth = synth
    app.state.recognizer = recognizer
    app.state.audio_cache = None
    app.state.uz = None
    app.state.uz_autowarm = None
    remote_uz = settings.tts_uz_enabled and uz_engine is None and settings.tts_uz_engine == "remote" \
        and settings.tts_uz_engine_url is not None
    if remote_uz:
        assert settings.tts_uz_engine_url is not None
        # синтез не повторяется (дорог); таймаут — прогрева: живой лимит держит tilhero_tts.uz.speech
        uz_extra = {"transport": uz_engine_transport} if uz_engine_transport is not None else {}
        runtime.register_client(ENGINE_SERVICE, settings.tts_uz_engine_url,
                                timeout=settings.tts_uz_prepare_timeout_seconds, retries=0, **uz_extra)
    fetch = hints is None and bool(settings.catalog_url) and settings.tts_zh_enabled and settings.tts_zh_hints_enabled
    app.state.pinyin_hints = hints if hints is not None else PinyinHints(enabled=fetch)
    if fetch:
        assert settings.catalog_url is not None
        extra = {"transport": catalog_transport} if catalog_transport is not None else {}
        runtime.register_client(CATALOG, settings.catalog_url, timeout=settings.tts_zh_hints_timeout_seconds,
                                retries=1, **extra)

    async def startup(rt: Runtime) -> None:
        if app.state.synth is None:
            # загрузка моделей (~1–3 с) — в потоке, чтобы не держать цикл событий
            app.state.synth = await asyncio.to_thread(build_synthesizer, settings)
        if app.state.recognizer is None:
            app.state.recognizer = await asyncio.to_thread(build_recognizer, settings)
        if app.state.uz is None:
            # спринт 11: хранилище (подсчёт файлов) и движок узбекского — в потоке; сбой движка не фатален
            client = (lambda: rt.client(ENGINE_SERVICE)) if remote_uz else None
            app.state.uz = await asyncio.to_thread(build_uz_speech, settings, client, uz_engine)
        if settings.redis_url:
            app.state.audio_cache = Redis.from_url(settings.redis_url, decode_responses=False)
        uz = app.state.uz
        if settings.tts_uz_enabled and settings.tts_uz_autowarm and isinstance(uz, UzSpeech):
            # релиз 11.1: автопрогрев узбекского в фоне (приоритет ниже живых запросов, uz/autowarm.py)
            if uz.engine is None:
                log.warning("uz autowarm skipped: uz voice engine is not loaded")
            else:
                app.state.uz_autowarm = AutoWarm(uz, settings, lambda: app.state.audio_cache)
                rt.spawn(app.state.uz_autowarm.run_safe(), "uz-autowarm")
        if fetch and zh_state(app.state.synth) == "ok":
            rt.spawn(refresh_hints(rt, app.state.pinyin_hints, settings), "pinyin-hints")
        elif fetch:
            app.state.pinyin_hints.state = "off"  # китайского голоса нет — подсказки не нужны

    async def shutdown(_: Runtime) -> None:
        uz = app.state.uz
        if isinstance(uz, UzSpeech):
            await uz.aclose()
            app.state.uz = None
        cache = app.state.audio_cache
        if cache is not None:
            await cache.aclose()
            app.state.audio_cache = None

    runtime.on_startup(startup)
    runtime.on_shutdown(shutdown)
    return app


app = build_app()
