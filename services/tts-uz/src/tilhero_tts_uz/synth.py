"""Синтез tts-uz: загрузка модели при старте, готовность, очередь и сборка звука длинного текста.

Загрузка идёт в фоне (`/health/live` отвечает сразу): модель и оба голоса, затем **тестовый синтез** «Salom, doʻstim.»
каждым голосом — только после него сервис готов (`/health/ready` 200, синтез принимается). Сбой загрузки или тестового
синтеза — состояние `failed`: `/health/ready` 503 с причиной (класс ошибки), синтез — 503; healthcheck Railway не
пропустит такую выкладку (останется прежняя).

Синтез: текст в каноне → написание модели (`textnorm.model_text`) → части (`split_segments`, длинный текст — по
предложениям) → модель по части → склейка с паузой `TTS_UZ_PAUSE_MS` → WAV. Не больше `TTS_UZ_CONCURRENCY` синтезов
сразу (CPU); ждать места дольше `TTS_UZ_QUEUE_TIMEOUT_SECONDS` — 503 ENGINE_BUSY (tts присылает не больше своей
очереди, ожидание бывает, только если tts бросил долгий запрос по своему таймауту). Синтез в потоке не прерывается.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Literal

import numpy as np

from tilhero_tts_uz.audio import AudioError, check, join, to_wav
from tilhero_tts_uz.engine import Engine
from tilhero_tts_uz.settings import VOICES, Settings, Voice
from tilhero_tts_uz.textnorm import model_text, split_segments

log = logging.getLogger("tilhero.tts_uz")

State = Literal["loading", "ready", "failed"]
WARMUP_TEXT = "Salom, doʻstim."  # фраза прогрева стенда


class NotReady(RuntimeError):
    """Модель ещё грузится или не загрузилась — 503 MODEL_NOT_READY."""


class Busy(RuntimeError):
    """Очередь синтеза занята дольше TTS_UZ_QUEUE_TIMEOUT_SECONDS — 503 ENGINE_BUSY."""


class EmptyText(ValueError):
    """После перевода в написание модели не осталось текста — 422 TEXT_INVALID."""


@dataclass(frozen=True)
class Result:
    wav: bytes
    segments: int
    audio_ms: int
    synth_ms: int
    dropped: int  # символов вне словаря модели


class Synthesizer:
    def __init__(self, settings: Settings, engine: Engine) -> None:
        self.settings = settings
        self.engine = engine
        self.state: State = "loading"
        self.error: str | None = None
        self.info: dict[str, object] = {}
        self._sem: asyncio.Semaphore | None = None

    # ---------- загрузка

    def load(self) -> None:
        """В потоке при старте: модель, голоса, тестовый синтез каждым голосом."""
        started = time.monotonic()
        try:
            info = self.engine.load()
            loaded = time.monotonic()
            for voice in VOICES:
                self.render(WARMUP_TEXT, voice, 1.0)
        except Exception as exc:  # MemoryError и сбой торча тоже: сервис жив, готовность — 503 с причиной
            self.state, self.error = "failed", type(exc).__name__
            log.error("tts-uz model failed to load", extra={"error_type": type(exc).__name__,
                                                            "error": str(exc)[:300], "model": self.settings.model_id})
            return
        self.info = {**info, "load_seconds": round(loaded - started, 2),
                     "warmup_seconds": round(time.monotonic() - loaded, 2)}
        self.state = "ready"
        log.info("tts-uz model ready", extra={"model": self.settings.model_id, **self.info})

    # ---------- синтез

    def render(self, text: str, voice: Voice, speed: float) -> Result:
        """Синхронно (в потоке): текст в каноне → WAV."""
        started = time.monotonic()
        prepared, dropped = model_text(text, self.engine.style, self.engine.known_char)
        segments = split_segments(prepared, self.settings.tts_uz_segment_chars)
        if not segments:
            raise EmptyText("no text left for the model")
        parts = [check(self.engine.synth(segment, voice, speed)) for segment in segments]
        samples: np.ndarray = join(parts, self.settings.tts_uz_pause_ms, self.engine.sample_rate)
        wav = to_wav(samples, self.engine.sample_rate)
        return Result(wav, len(segments), int(samples.size * 1000 / self.engine.sample_rate),
                      int((time.monotonic() - started) * 1000), dropped)

    def _queue(self) -> asyncio.Semaphore:
        if self._sem is None:  # в цикле событий приложения
            self._sem = asyncio.Semaphore(self.settings.tts_uz_concurrency)
        return self._sem

    async def synthesize(self, text: str, voice: Voice, speed: float) -> Result:
        if self.state != "ready":
            raise NotReady(self.state)
        sem = self._queue()
        try:
            await asyncio.wait_for(sem.acquire(), self.settings.tts_uz_queue_timeout_seconds)
        except TimeoutError as exc:
            raise Busy("queue timeout") from exc
        job = asyncio.ensure_future(asyncio.to_thread(self.render, text, voice, speed))

        def done(task: asyncio.Future[Result]) -> None:
            # место в очереди освобождается, когда поток действительно закончил (вызывающий мог уйти по таймауту)
            sem.release()
            if not task.cancelled():
                task.exception()

        job.add_done_callback(done)
        return await asyncio.shield(job)


__all__ = ["AudioError", "Busy", "EmptyText", "NotReady", "Result", "State", "Synthesizer"]
