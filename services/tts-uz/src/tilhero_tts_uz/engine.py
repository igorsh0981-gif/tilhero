"""Модель синтеза за интерфейсом `Engine`: `speecht5` — SpeechT5-uz + HiFi-GAN (speecht5.py, torch в образе), `fake` —
детерминированный звук без весов и torch (тесты, стенд; в stage/prod запрещён).

Движок синхронный: `load()` и `synth()` идут в потоке (`synth.py` держит очередь и таймаут). `synth()` получает текст
уже в написании модели (`textnorm.model_text`) — одну часть длинного текста — и возвращает моно float32 [-1, 1] с
частотой `sample_rate`; `speed` — множитель скорости (растяжение мел-спектрограммы, `audio.stretch_frames`).
"""

from __future__ import annotations

import hashlib
import time
from typing import Protocol

import numpy as np

from tilhero_tts_uz.audio import RATE, stretch_frames
from tilhero_tts_uz.settings import Settings, Voice
from tilhero_tts_uz.textnorm import ApostropheStyle


class Engine(Protocol):
    name: str
    sample_rate: int
    style: ApostropheStyle  # апостроф в написании модели: ascii — «'», drop — без апострофа

    def load(self) -> dict[str, object]:
        """Загрузить модель и голоса; → сведения для лога (голоса, словарь, потоки, версии)."""
        ...

    def known_char(self, ch: str) -> bool:
        """Есть ли символ в словаре модели."""
        ...

    def synth(self, text: str, voice: Voice, speed: float) -> np.ndarray: ...


class FakeEngine:
    """Тон вместо речи: частота — от голоса (мужской ниже) и текста, длительность — от длины текста и скорости
    (то же растяжение кадров, что у настоящей модели). `delay`, `fail`, `load_fail` — для тестов очереди и сбоев."""

    name = "fake"
    sample_rate = RATE
    style: ApostropheStyle = "ascii"
    HOP = 256  # отсчётов на кадр, как у HiFi-GAN SpeechT5

    def __init__(self, settings: Settings | None = None, *, delay: float = 0.0) -> None:
        self.settings = settings
        self.delay = delay
        self.fail: BaseException | None = None
        self.load_fail: BaseException | None = None
        self.loaded = False
        self.calls: list[tuple[str, Voice, float]] = []

    def load(self) -> dict[str, object]:
        if self.load_fail is not None:
            raise self.load_fail
        self.loaded = True
        voices = self.settings.xvectors if self.settings is not None else {}
        return {"voices": dict(voices), "apostrophe": self.style}

    def known_char(self, ch: str) -> bool:
        # как символьный словарь модели: латиница, цифры, апостроф ASCII и основные знаки
        return ch.isascii() and (ch.isalnum() or ch in "'.,!?-:; ")

    def synth(self, text: str, voice: Voice, speed: float) -> np.ndarray:
        if not self.loaded:
            raise RuntimeError("fake engine is not loaded")
        if self.delay:
            time.sleep(self.delay)
        if self.fail is not None:
            raise self.fail
        self.calls.append((text, voice, speed))
        digest = hashlib.sha256(f"{voice}|{text}".encode()).digest()
        freq = (110.0 if voice == "uz-UZ-m" else 220.0) + digest[0] / 4
        frames = np.full((4 + 3 * len(text), 1), freq, dtype=np.float32)  # «мел-спектрограмма» из одной полосы
        frames = stretch_frames(frames, speed)
        t = np.arange(frames.shape[0] * self.HOP, dtype=np.float32) / self.sample_rate
        return (0.3 * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def create_engine(settings: Settings) -> Engine:
    if settings.tts_uz_engine == "fake":
        return FakeEngine(settings)
    from tilhero_tts_uz.speecht5 import SpeechT5Engine  # torch и transformers — только в образе

    return SpeechT5Engine(settings)
