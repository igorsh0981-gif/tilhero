"""Fake-движок узбекской озвучки (`TTS_UZ_ENGINE=fake`): стенд e2e и тесты без модели; в stage/prod запрещён.

Звук детерминирован: тон 16 кГц, частота и длительность зависят от (голос, скорость, текст) — тесты проверяют кеш,
хранилище и голоса по байтам MP3. `delay` (секунды) и `fail` — для тестов живого лимита и сбоя синтеза.
"""

from __future__ import annotations

import asyncio
import hashlib
import math
import struct

from tilhero_tts.settings import Settings
from tilhero_tts.uz.base import EngineError, EngineUnavailable, UzAudio

RATE = 16_000


class FakeUzSynthesizer:
    name = "fake"

    def __init__(self, settings: Settings | None = None, *, delay: float = 0.0) -> None:
        self.settings = settings
        self.delay = delay
        self.fail: BaseException | None = None
        self.loaded = False
        self.calls: list[tuple[str, str, float]] = []
        self.started = 0  # синтезов начато (с учётом ещё идущих)

    def load(self) -> None:
        self.loaded = True

    def ready(self) -> bool:
        return self.loaded

    async def synthesize(self, text: str, voice: str, speed: float) -> UzAudio:
        if not self.loaded:
            raise EngineUnavailable(self.name)
        self.started += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail is not None:
            raise self.fail
        self.calls.append((text, voice, speed))
        digest = hashlib.sha256(f"{voice}|{speed}|{text}".encode()).digest()
        freq = 180 + digest[0] * 2
        n = int(RATE * min(0.3 + 0.02 * len(text), 2.0) / speed)
        frames = b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * freq * i / RATE))) for i in range(n))
        if not frames:
            raise EngineError("empty synthesis")
        return UzAudio(frames, "pcm16", RATE)

    async def probe(self) -> bool:
        return self.loaded

    async def aclose(self) -> None:
        return None
