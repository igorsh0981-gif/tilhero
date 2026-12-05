"""Интерфейс обёртки модели для lab.worker."""

from __future__ import annotations

import logging
import os
import random
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np

from lab.candidates import Candidate
from lab.textnorm import normalize

log = logging.getLogger("lab")


class Runner:
    """Один кандидат. Порядок вызовов: load() → normalize()/synth() на каждую фразу.

    synth() возвращает моно float32 в [-1, 1] с частотой self.sample_rate. Исключение в synth() — сбой одной фразы,
    в load() — сбой кандидата; стенд при этом продолжает работу.
    """

    sample_rate: int = 24000
    apostrophe_style: str = "ascii"

    def __init__(self, candidate: Candidate, threads: int) -> None:
        self.candidate = candidate
        self.threads = threads
        self.model_dir = candidate.model_dir

    def load(self) -> dict[str, Any]:
        """Загрузить модель; вернуть сведения для страницы (голос, нормализатор, режим…)."""
        raise NotImplementedError

    def normalize(self, text: str) -> str:
        return normalize(text, self.apostrophe_style)

    def synth(self, text: str) -> np.ndarray:
        raise NotImplementedError

    def known_char(self, ch: str) -> bool | None:
        """Есть ли символ в словаре модели (для диагностики OOV); None — не проверяется."""
        return None

    def seed(self, value: int) -> None:
        random.seed(value)
        np.random.seed(value % (2**32))
        try:
            import torch
        except ImportError:
            return
        torch.manual_seed(value)


def set_torch_threads(threads: int) -> dict[str, Any]:
    import torch

    torch.set_num_threads(threads)
    torch.set_grad_enabled(False)
    return {"torch": torch.__version__, "torch_threads": torch.get_num_threads()}


MAX_REFERENCE_BYTES = 10 * 1024 * 1024


def reference_from_env(prefix: str) -> Path | None:
    """<prefix>_REF_URL (https, WAV ≤ 10 МБ) — скачать при старте; иначе <prefix>_REF_WAV — путь в образе; иначе None.

    Так владелец подставляет голос с согласием диктора без пересборки образа.
    """
    url = os.environ.get(f"{prefix}_REF_URL", "").strip()
    if url:
        if not url.startswith("https://"):
            raise ValueError(f"{prefix}_REF_URL: только https://")
        with urllib.request.urlopen(url, timeout=60) as resp:  # noqa: S310 — https, адрес задаёт владелец
            data = resp.read(MAX_REFERENCE_BYTES + 1)
        if len(data) > MAX_REFERENCE_BYTES:
            raise ValueError(f"{prefix}_REF_URL: файл больше {MAX_REFERENCE_BYTES // 1024 // 1024} МБ")
        fd, name = tempfile.mkstemp(prefix=f"{prefix.lower()}-ref-", suffix=".wav")
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        log.info("референс %s скачан: %s байт", prefix, len(data))
        return Path(name)
    path = os.environ.get(f"{prefix}_REF_WAV", "").strip()
    return Path(path) if path else None
