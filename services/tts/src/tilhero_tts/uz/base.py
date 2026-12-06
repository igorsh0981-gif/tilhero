"""Интерфейс движка узбекской озвучки (спринт 11, INTERNAL_API §6.2, уточнения 4–6): сервис tts не знает, какая
модель озвучивает узбекский — её выбирает владелец по пробному стенду (поток V, docs/sprint11/VOICE.md).

Движок получает текст **в каноне апострофов** (`tilhero_common.uz.canon`: `oʻ gʻ` — U+02BB, тутук — U+02BC), голос
(пусто — голос движка по умолчанию) и скорость (> 1 — быстрее) и возвращает звук: PCM 16 бит (`UzAudio.pcm16`) или
готовый MP3. Перевод канона в написание, которое знает модель (`ʻ` → `'` и т. п.), и чисел в слова — забота адаптера
модели; ключ кеша от этого не зависит. PCM приводится к MP3 общим путём `encode_mp3`: моно, пик 0,95, 150 мс тишины в
начале (первые миллисекунды на мобильных WebView иногда «съедаются»), `TTS_MP3_BITRATE_KBPS`.

Реализации: `remote` — HTTP-вызов отдельного сервиса синтеза (`TTS_UZ_ENGINE_URL`, контракт — README tts),
`fake` — детерминированный звук для стенда и тестов, адаптер модели в процессе (поток V) — `PcmUzSynthesizer`
в модуле `tilhero_tts.uz.<engine>` с фабрикой `create(settings)`. Очередь (`TTS_UZ_CONCURRENCY`), таймауты живого
синтеза и прогрева, кеш и хранилище — у вызывающего (`tilhero_tts.uz.speech`), не у движка.
"""

from __future__ import annotations

import asyncio
import struct
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Final, Literal, Protocol, runtime_checkable

from tilhero_tts.settings import Settings

PEAK: Final = 0.95
LEAD_SILENCE_S: Final = 0.15
# частоты, которые принимает MP3-кодер (MPEG-1/2/2.5 Layer III)
MP3_RATES: Final = frozenset({8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000})
MAX_AUDIO_BYTES: Final = 8 * 1024 * 1024  # фраза ≤ 400 знаков: ≈ 30 с PCM 48 кГц — с большим запасом


class EngineUnavailable(RuntimeError):
    """Движок не готов (модель не загружена, удалённый сервис недоступен или не готов) — 503 VOICE_UNAVAILABLE."""


class EngineError(RuntimeError):
    """Синтез не удался (сбой модели, неожиданный ответ, чужая модель) — 503 SPEECH_UNAVAILABLE."""


@dataclass(frozen=True)
class UzAudio:
    """Звук движка: pcm16 — PCM 16 бит little-endian (rate, channels), mp3 — готовый MP3."""

    data: bytes
    kind: Literal["pcm16", "mp3"]
    rate: int = 0
    channels: int = 1


@runtime_checkable
class UzSynthesizer(Protocol):
    """Движок узбекской озвучки. load() — при старте в потоке (сбой не фатален: голос uz — failed); ready() — можно
    звать synthesize(); probe() — состояние для /health/voices (удалённый движок спрашивает свой сервис)."""

    name: str

    def load(self) -> None: ...

    def ready(self) -> bool: ...

    async def synthesize(self, text: str, voice: str, speed: float) -> UzAudio: ...

    async def probe(self) -> bool: ...

    async def aclose(self) -> None: ...


class PcmUzSynthesizer(ABC):
    """База адаптера модели в процессе tts (поток V): `load()` грузит модель и проверяет файлы (SHA-256), `pcm()` —
    синхронный синтез (идёт в потоке), `text_for_model()` — канон → написание модели и числа словами."""

    name = "pcm"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @abstractmethod
    def load(self) -> None: ...

    @abstractmethod
    def ready(self) -> bool: ...

    @abstractmethod
    def pcm(self, text: str, voice: str, speed: float) -> tuple[bytes, int]:
        """PCM 16 бит моно little-endian и частота дискретизации."""

    def text_for_model(self, text: str) -> str:
        return text

    async def synthesize(self, text: str, voice: str, speed: float) -> UzAudio:
        if not self.ready():
            raise EngineUnavailable(self.name)
        data, rate = await asyncio.to_thread(self.pcm, self.text_for_model(text), voice, speed)
        return UzAudio(data, "pcm16", rate)

    async def probe(self) -> bool:
        return self.ready()

    async def aclose(self) -> None:
        return None


def encode_mp3(audio: UzAudio, bitrate_kbps: int) -> bytes:
    """Общий путь в MP3: PCM → моно → пик 0,95 → 150 мс тишины → MP3; готовый MP3 — как есть (после проверки
    заголовка). Пустой или тихий звук, неподдерживаемая частота — EngineError."""
    if audio.kind == "mp3":
        head = audio.data[:3]
        if head != b"ID3" and not (len(head) >= 2 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0):
            raise EngineError("not an MP3")
        return audio.data
    import lameenc
    import numpy as np

    if audio.rate not in MP3_RATES or audio.channels not in (1, 2):
        raise EngineError(f"unsupported PCM format: {audio.rate} Hz, {audio.channels} ch")
    usable = len(audio.data) - len(audio.data) % (2 * audio.channels)
    samples = np.frombuffer(audio.data[:usable], dtype="<i2").astype(np.float32) / 32768.0
    if audio.channels == 2:
        samples = samples.reshape(-1, 2).mean(axis=1)
    peak = float(np.max(np.abs(samples))) if samples.size else 0.0
    if peak <= 0.0:
        raise EngineError("empty synthesis")
    pcm = np.clip(samples * (PEAK / peak), -1.0, 1.0)
    lead = np.zeros(int(audio.rate * LEAD_SILENCE_S), dtype=np.float32)
    frames = (np.concatenate([lead, pcm]) * 32767.0).astype("<i2").tobytes()
    enc = lameenc.Encoder()
    enc.set_bit_rate(bitrate_kbps)
    enc.set_in_sample_rate(audio.rate)
    enc.set_channels(1)
    enc.set_quality(2)
    return bytes(enc.encode(frames) + enc.flush())


def wav_to_audio(body: bytes) -> UzAudio:
    """WAV удалённого движка → PCM: RIFF/WAVE, PCM 16 бит, 1–2 канала, любая частота из MP3_RATES."""
    if len(body) > MAX_AUDIO_BYTES or len(body) < 44 or body[0:4] != b"RIFF" or body[8:12] != b"WAVE":
        raise EngineError("not a WAV")
    offset, fmt = 12, None
    for _ in range(32):
        if offset + 8 > len(body):
            break
        chunk_id = body[offset:offset + 4]
        (size,) = struct.unpack_from("<I", body, offset + 4)
        start = offset + 8
        if chunk_id == b"fmt " and size >= 16 and start + 16 <= len(body):
            fmt = struct.unpack_from("<HHIIHH", body, start)
        elif chunk_id == b"data":
            if fmt is None:
                break
            audio_format, channels, rate, _, _, bits = fmt
            if audio_format != 1 or bits != 16 or channels not in (1, 2):
                raise EngineError("WAV is not PCM 16 bit")
            available = len(body) - start
            data_size = available if size in (0, 0xFFFFFFFF) else min(size, available)
            return UzAudio(body[start:start + data_size], "pcm16", rate, channels)
        offset = start + size + (size & 1)
    raise EngineError("WAV without fmt/data")
