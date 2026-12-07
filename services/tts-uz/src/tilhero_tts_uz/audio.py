"""Звук tts-uz: WAV PCM 16 бит моно (его принимает tts — `wav_to_audio`, затем общий путь в MP3: пик 0,95, 150 мс
тишины, 64 кбит/с), склейка частей длинного текста с паузой и замедление без смены высоты тона.

Замедление (`speed` < 1, у tts `TTS_UZ_SPEED_SLOW` 0,85) — растяжение мел-спектрограммы по времени до вокодера
(линейная интерполяция кадров): высота тона задаётся содержимым кадра, а не их числом, поэтому звук медленнее, а голос
тот же. ffmpeg `atempo` (растяжение готового звука) в образе не нужен; `speed` > 1 — сжатие тем же способом.
"""

from __future__ import annotations

import struct

import numpy as np

RATE = 16_000


class AudioError(RuntimeError):
    """Синтез вернул пустой, тихий или испорченный звук."""


def stretch_frames(frames: np.ndarray, speed: float) -> np.ndarray:
    """Кадры (время × полосы) → round(время / speed) кадров линейной интерполяцией по времени; speed == 1 — как есть."""
    if speed == 1.0 or frames.shape[0] < 2:
        return frames
    count = max(2, round(frames.shape[0] / speed))
    src = np.arange(frames.shape[0], dtype=np.float64)
    dst = np.linspace(0.0, frames.shape[0] - 1, count)
    out = np.empty((count, *frames.shape[1:]), dtype=frames.dtype)
    flat_in = frames.reshape(frames.shape[0], -1)
    flat_out = out.reshape(count, -1)
    for band in range(flat_in.shape[1]):
        flat_out[:, band] = np.interp(dst, src, flat_in[:, band])
    return out


def join(parts: list[np.ndarray], pause_ms: int, rate: int = RATE) -> np.ndarray:
    """Части подряд с паузой между ними (тишина)."""
    if not parts:
        raise AudioError("no audio")
    gap = np.zeros(int(rate * pause_ms / 1000), dtype=np.float32)
    out: list[np.ndarray] = []
    for i, part in enumerate(parts):
        if i:
            out.append(gap)
        out.append(np.asarray(part, dtype=np.float32).reshape(-1))
    return np.concatenate(out)


def check(samples: np.ndarray) -> np.ndarray:
    """Звук моно float32: не пустой, конечный, не тишина."""
    samples = np.asarray(samples, dtype=np.float32).reshape(-1)
    if samples.size == 0 or not np.all(np.isfinite(samples)):
        raise AudioError("empty or non-finite synthesis")
    if float(np.max(np.abs(samples))) <= 1e-4:
        raise AudioError("silent synthesis")
    return samples


def to_wav(samples: np.ndarray, rate: int = RATE) -> bytes:
    """float32 [-1, 1] → RIFF/WAVE PCM 16 бит моно (без нормализации громкости: её делает tts)."""
    pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
    header = b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVE"
    fmt = b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
    return header + fmt + b"data" + struct.pack("<I", len(pcm)) + pcm
