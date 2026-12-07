"""Голоса SpeechT5: x-vector диктора CMU ARCTIC из архива `spkrec-xvect.zip` датасета `Matthijs/cmu-arctic-xvectors`
(закреплённый коммит и SHA-256 — Dockerfile). x-vector — эмбеддинг диктора (512 чисел, SpeechBrain
`spkrec-xvect-voxceleb`), а не запись голоса.

Файлы архива — `spkrec-xvect/cmu_us_<диктор>_arctic-wav-arctic_<фраза>.npy`. Голос задаётся диктором (`slt` — его
фраза `arctic_a0508`, x-vector пробного стенда: индекс 7306 отсортированного списка, пример документации transformers)
или диктором и фразой (`bdl-b0001`). Нет фразы `a0508` у диктора, заданного без фразы, — первая фраза диктора по
алфавиту (в лог); нет явно заданной фразы или диктора — ошибка загрузки.
"""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from tilhero_tts_uz.settings import DEFAULT_UTTERANCE

DIM = 512


class XVectorError(RuntimeError):
    """Голоса нет в архиве или он не похож на x-vector."""


@dataclass(frozen=True)
class XVector:
    name: str  # файл архива без каталога и .npy: cmu_us_slt_arctic-wav-arctic_a0508
    vector: np.ndarray  # float32 (512,)
    fallback: bool = False  # фраза по умолчанию не нашлась — взята первая фраза диктора


def _stem(path: str) -> str:
    return path.rsplit("/", 1)[-1].removesuffix(".npy")


def load_xvector(archive: Path, spec: str) -> XVector:
    """x-vector голоса `spec` (`slt`, `bdl-b0001`) из архива."""
    speaker, _, utterance = spec.partition("-")
    prefix = f"cmu_us_{speaker}_arctic-wav-arctic_"
    with zipfile.ZipFile(archive) as zf:
        names = sorted(n for n in zf.namelist() if n.endswith(".npy") and _stem(n).startswith(prefix))
        if not names:
            raise XVectorError(f"no x-vectors of speaker {speaker!r} in {archive.name}")
        wanted = prefix + (utterance or DEFAULT_UTTERANCE)
        exact = [n for n in names if _stem(n) == wanted]
        if not exact and utterance:
            raise XVectorError(f"no x-vector {wanted} in {archive.name}")
        name = exact[0] if exact else names[0]
        vector = np.load(io.BytesIO(zf.read(name)), allow_pickle=False)
    vector = np.asarray(vector, dtype=np.float32).reshape(-1)
    if vector.shape != (DIM,) or not np.all(np.isfinite(vector)) or not np.any(vector):
        raise XVectorError(f"{_stem(name)} is not a {DIM}-dim x-vector")
    return XVector(_stem(name), vector, fallback=not exact)
