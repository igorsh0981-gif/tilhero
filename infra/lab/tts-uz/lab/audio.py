"""Запись результата: WAV (PCM 16 бит, без потерь — для слушания) и MP3 64 кбит/с моно (формат prod-сервиса tts)."""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np


def to_mono_float(audio: object) -> np.ndarray:
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim > 1:
        arr = arr.reshape(-1) if 1 in arr.shape else arr.mean(axis=0)
    return np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)


def to_pcm16(audio: np.ndarray) -> bytes:
    return (np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()


def write_wav(path: Path, audio: np.ndarray, sample_rate: int) -> None:
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(to_pcm16(audio))


def write_mp3(path: Path, audio: np.ndarray, sample_rate: int, bitrate: int = 64) -> bool:
    """MP3 через lameenc (как services/tts). Нет lameenc — False (страница играет WAV)."""
    try:
        import lameenc
    except ImportError:
        return False
    encoder = lameenc.Encoder()
    encoder.set_bit_rate(bitrate)
    encoder.set_in_sample_rate(sample_rate)
    encoder.set_channels(1)
    encoder.set_quality(2)
    data = encoder.encode(to_pcm16(audio)) + encoder.flush()
    path.write_bytes(bytes(data))
    return True


def stats(audio: np.ndarray, sample_rate: int) -> dict[str, float]:
    if audio.size == 0:
        return {"audio_seconds": 0.0, "peak": 0.0, "rms_dbfs": -120.0}
    rms = float(np.sqrt(np.mean(np.square(audio, dtype=np.float64))))
    return {
        "audio_seconds": round(audio.size / sample_rate, 3),
        "peak": round(float(np.max(np.abs(audio))), 3),
        "rms_dbfs": round(20 * np.log10(max(rms, 1e-6)), 1),
    }
