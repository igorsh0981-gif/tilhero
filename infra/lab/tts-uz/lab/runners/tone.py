"""Заглушка без весов: вместо речи — тон длиной по тексту. Проверяет стенд (замеры, файлы, страницу, сбои) локально."""

from __future__ import annotations

import hashlib
import os
import time
from typing import Any

import numpy as np

from lab.runners.base import Runner


class ToneRunner(Runner):
    sample_rate = 24000
    apostrophe_style = "canon"

    def load(self) -> dict[str, Any]:
        if os.environ.get("LAB_TONE_FAIL") == "load":
            raise RuntimeError("заглушка: сбой загрузки по LAB_TONE_FAIL=load")
        self.compute_ratio = float(os.environ.get("LAB_TONE_RTF", "0.05"))
        self.ballast = bytearray(int(os.environ.get("LAB_TONE_BALLAST_MB", "16")) * 1024 * 1024)  # «вес модели»
        time.sleep(float(os.environ.get("LAB_TONE_LOAD_SECONDS", "0.3")))
        return {"voice": "синусоида", "mode": f"RTF≈{self.compute_ratio}"}

    def synth(self, text: str) -> np.ndarray:
        fail = os.environ.get("LAB_TONE_FAIL", "")
        if fail and fail != "load" and fail in text:
            raise RuntimeError(f"заглушка: сбой фразы по LAB_TONE_FAIL={fail}")
        seconds = 0.3 + 0.06 * len(text)
        digest = hashlib.sha256(text.encode()).digest()
        freq = 220.0 + digest[0] * 2
        t = np.arange(int(seconds * self.sample_rate), dtype=np.float32) / self.sample_rate
        envelope = np.minimum(1.0, np.minimum(t, seconds - t) * 20.0)
        time.sleep(seconds * self.compute_ratio)
        return (0.3 * np.sin(2 * np.pi * freq * t) * envelope).astype(np.float32)

    def known_char(self, ch: str) -> bool | None:
        return ch.isascii() or ch in "ʻʼ"
