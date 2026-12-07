"""Озвучка узбекского (спринт 11, INTERNAL_API §6, уточнения 4–6): порядок ответа, живой лимит, прогрев.

`speak` (`POST /internal/v1/speech`, варианты `uz-*`):
1. `TTS_UZ_ENABLED=false` — 503 VOICE_UNAVAILABLE (аварийный рычаг; английский и китайский работают).
2. Redis (горячий кеш, ключ `tts:v1:<модель>:<голос>:<скорость>:<sha256>`) → постоянное хранилище (том; найденное
   кладётся в Redis) — готовый звук отдаётся, даже если движок сейчас недоступен (ключ — от модели, звук верный).
3. Промах: `TTS_UZ_LIVE=false` — 503 VOICE_NOT_PREPARED; движок не загрузился — 503 VOICE_UNAVAILABLE; иначе живой
   синтез в общей очереди (`TTS_UZ_CONCURRENCY`) не дольше `TTS_UZ_LIVE_TIMEOUT_SECONDS`. Не успел — 503
   VOICE_NOT_PREPARED (клиент — голос устройства или без звука, К7): уже идущий синтез досчитывается и ложится в Redis
   (следующий тап играет сразу), а ещё ждущий очереди — снимается (иначе очередь копила бы брошенные синтезы).
   Живой синтез в постоянное хранилище **не** пишет — туда попадает только прогрев.
Одинаковые запросы во время синтеза ждут один и тот же синтез (single-flight по ключу).

`prepare` (`POST /internal/v1/speech/prepare`, прогрев): уже в хранилище — `hit`; есть в Redis — переносится в
хранилище (`hit`); иначе синтез без живого лимита (`TTS_UZ_PREPARE_TIMEOUT_SECONDS`, очередь общая) → хранилище и
Redis (`miss`). Хранилища нет — 503 STORE_UNAVAILABLE, переполнено — 507 STORE_FULL.

Релиз 11.1: очередь общая, но с приоритетом (`gate.PriorityGate`): ждущий живой запрос получает место раньше прогрева
(HTTP-прогрев скриптом и автопрогрев tts — `uz/autowarm.py`); идущий синтез не прерывается.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import time
from dataclasses import dataclass, field
from typing import Literal

from redis.asyncio import Redis
from redis.exceptions import RedisError

from tilhero_tts.settings import UZ_VARIANTS, Settings, Variant
from tilhero_tts.store import AudioStore, StoreFull, StoreUnavailable
from tilhero_tts.uz.base import EngineUnavailable, UzSynthesizer, encode_mp3
from tilhero_tts.uz.gate import LIVE, WARM, PriorityGate, Ticket

log = logging.getLogger("tilhero.tts.uz")

UzState = Literal["ok", "disabled", "failed"]
Source = Literal["redis", "store", "live"]


class VoiceUnavailable(RuntimeError):
    """503 VOICE_UNAVAILABLE {variant}: узбекский выключен или движок не готов."""


class VoiceNotPrepared(RuntimeError):
    """503 VOICE_NOT_PREPARED: текст не озвучен заранее, живой синтез выключен или не уложился в лимит."""


class SpeechFailed(RuntimeError):
    """503 SPEECH_UNAVAILABLE: синтез не удался (сбой движка, таймаут прогрева)."""


@dataclass(frozen=True)
class UzKey:
    voice_key: str  # «модель:голос»
    speed: str
    digest: str  # sha256 нормализованного текста
    redis_key: str


@dataclass(frozen=True)
class UzResult:
    audio: bytes
    cache: Literal["hit", "miss"]
    source: Source


@dataclass
class _Job:
    ticket: Ticket  # место в очереди с приоритетом (живой запрос — впереди прогрева)
    started: bool = False  # синтез занял место в очереди
    waiters: int = 0  # живых запросов, ждущих этот синтез
    keep: bool = False  # его ждёт прогрев — не снимать
    task: asyncio.Task[bytes] = field(init=False)


@dataclass
class UzSpeech:
    settings: Settings
    store: AudioStore
    engine: UzSynthesizer | None = None
    load_error: str | None = None
    _jobs: dict[str, _Job] = field(default_factory=dict)
    _gate: PriorityGate | None = None
    closed: bool = False

    # ---------- состояние

    @property
    def enabled(self) -> bool:
        return self.settings.tts_uz_enabled

    async def state(self) -> UzState:
        """Для /health/voices: disabled — рычаг выключен; failed — движок не загрузился или его сервис не отвечает."""
        if not self.enabled:
            return "disabled"
        if self.engine is None:
            return "failed"
        try:
            return "ok" if await self.engine.probe() else "failed"
        except Exception:  # проба не должна ронять /health/voices
            return "failed"

    def store_status(self) -> dict[str, object]:
        return self.store.status(self.settings.uz_model_id)

    # ---------- ключ

    def key(self, variant: Variant, speed: str, text: str) -> UzKey:
        assert variant in UZ_VARIANTS
        voice_key = self.settings.voice_key(variant)
        digest = hashlib.sha256(text.encode()).hexdigest()
        return UzKey(voice_key, speed, digest, f"{self.settings.tts_cache_namespace}:{voice_key}:{speed}:{digest}")

    # ---------- кеш

    @staticmethod
    async def _cache_get(cache: Redis | None, key: str) -> bytes | None:
        if cache is None:
            return None
        try:
            value = await cache.get(key)
        except RedisError as exc:
            log.warning("tts cache read failed", extra={"error_type": type(exc).__name__})
            return None
        return value if isinstance(value, bytes) and value else None

    async def _cache_set(self, cache: Redis | None, key: str, audio: bytes) -> None:
        if cache is None:
            return
        try:
            await cache.set(key, audio, ex=self.settings.tts_cache_ttl_days * 86400)
        except RedisError as exc:
            log.warning("tts cache write failed", extra={"error_type": type(exc).__name__})

    # ---------- синтез (single-flight)

    def queue(self) -> PriorityGate:
        if self._gate is None:  # в цикле событий приложения, а не при сборке
            self._gate = PriorityGate(self.settings.tts_uz_concurrency)
        return self._gate

    async def _render(self, job: _Job, k: UzKey, text: str, variant: Variant, cache: Redis | None) -> bytes:
        assert self.engine is not None
        engine = self.engine
        async with job.ticket:
            job.started = True
            audio = await engine.synthesize(text, self.settings.voice_for(variant), self.settings.uz_speed(k.speed))
            mp3 = await asyncio.to_thread(encode_mp3, audio, self.settings.tts_mp3_bitrate_kbps)
        await self._cache_set(cache, k.redis_key, mp3)
        return mp3

    def _job(self, k: UzKey, text: str, variant: Variant, cache: Redis | None, priority: int) -> _Job:
        job = self._jobs.get(k.redis_key)
        if job is not None and not job.task.done() and not job.task.cancelling():
            if priority == LIVE:
                job.ticket.promote()  # ждущий синтез прогрева ждёт и ученик — вперёд
            return job  # снятый, но ещё не убранный синтез не переиспользуется
        job = _Job(self.queue().ticket(priority))
        job.task = asyncio.create_task(self._render(job, k, text, variant, cache), name="tts-uz-synth")
        self._jobs[k.redis_key] = job

        def done(task: asyncio.Task[bytes]) -> None:
            if self._jobs.get(k.redis_key) is job:
                del self._jobs[k.redis_key]
            if not task.cancelled() and task.exception() is not None:
                exc = task.exception()
                log.warning("uz synthesis failed", extra={"error_type": type(exc).__name__, "chars": len(text)})

        job.task.add_done_callback(done)
        return job

    @staticmethod
    def _result(task: asyncio.Task[bytes]) -> bytes:
        try:
            return task.result()
        except EngineUnavailable as exc:
            raise VoiceUnavailable(str(exc)) from exc
        except asyncio.CancelledError as exc:
            raise SpeechFailed("cancelled") from exc
        except Exception as exc:  # сбой модели, неожиданный ответ сервиса синтеза
            raise SpeechFailed(type(exc).__name__) from exc

    # ---------- озвучка ученику

    async def speak(self, text: str, variant: Variant, speed: str, cache: Redis | None) -> UzResult:
        if not self.enabled:
            raise VoiceUnavailable("disabled")
        k = self.key(variant, speed, text)
        hit = await self._cache_get(cache, k.redis_key)
        if hit is not None:
            return UzResult(hit, "hit", "redis")
        stored = await asyncio.to_thread(self.store.get, k.voice_key, k.speed, k.digest)
        if stored:
            await self._cache_set(cache, k.redis_key, stored)
            return UzResult(stored, "hit", "store")
        if not self.settings.tts_uz_live:
            raise VoiceNotPrepared("live synthesis is off")
        if self.engine is None or not self.engine.ready():
            raise VoiceUnavailable("engine is not loaded")
        job = self._job(k, text, variant, cache, LIVE)
        job.waiters += 1
        try:
            done, _ = await asyncio.wait({job.task}, timeout=self.settings.tts_uz_live_timeout_seconds)
        finally:
            job.waiters -= 1
        if job.task in done:
            return UzResult(self._result(job.task), "miss", "live")
        if not job.started and job.waiters == 0 and not job.keep:
            job.task.cancel()  # ещё в очереди — снять, а не копить
        raise VoiceNotPrepared("live synthesis timeout")

    # ---------- прогрев

    async def prepare(self, text: str, variant: Variant, speed: str, cache: Redis | None,
                      priority: int = WARM) -> dict[str, object]:
        """→ {stored: true, cache: hit | miss, ms}. StoreUnavailable / StoreFull / VoiceUnavailable / SpeechFailed.
        Синтез — с приоритетом прогрева: ждущие живые запросы получают место раньше."""
        started = time.monotonic()
        if not self.enabled:
            raise VoiceUnavailable("disabled")
        if self.store.state != "ok":
            raise StoreUnavailable(self.store.state)
        k = self.key(variant, speed, text)
        state: Literal["hit", "miss"] = "hit"
        if await asyncio.to_thread(self.store.has, k.voice_key, k.speed, k.digest):
            if await self._cache_get(cache, k.redis_key) is None:
                stored = await asyncio.to_thread(self.store.get, k.voice_key, k.speed, k.digest)
                if stored:
                    await self._cache_set(cache, k.redis_key, stored)
            return {"stored": True, "cache": state, "ms": _ms(started)}
        audio = await self._cache_get(cache, k.redis_key)
        if audio is None:
            if self.store.full():
                raise StoreFull("store is full")
            if self.engine is None or not self.engine.ready():
                raise VoiceUnavailable("engine is not loaded")
            job = self._job(k, text, variant, cache, priority)
            job.keep = True
            done, _ = await asyncio.wait({job.task}, timeout=self.settings.tts_uz_prepare_timeout_seconds)
            if job.task not in done:
                raise SpeechFailed("prepare timeout")  # досчитается в Redis: повтор прогрева перенесёт в хранилище
            audio = self._result(job.task)
            state = "miss"
        await asyncio.to_thread(self.store.put, k.voice_key, k.speed, k.digest, audio)
        return {"stored": True, "cache": state, "ms": _ms(started)}

    # ---------- остановка

    async def aclose(self) -> None:
        self.closed = True
        for job in list(self._jobs.values()):
            job.task.cancel()
        for job in list(self._jobs.values()):
            with contextlib.suppress(BaseException):
                await job.task
        self._jobs.clear()
        if self.engine is not None:
            await self.engine.aclose()


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
