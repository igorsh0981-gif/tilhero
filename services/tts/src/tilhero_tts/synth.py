"""Синтез речи: английский — Piper (нейронные голоса, CPU), китайский (спринт 10, К12) — Kokoro-82M v1.1-zh (ONNX
Runtime CPU, G2P tilhero_tts.zh_g2p) → MP3 (lameenc). Fake — детерминированная заглушка для dev/test (все варианты).

MP3 моно: играет в `HTMLAudioElement` на iOS (WKWebView) и Android (WebView) без перекодирования.
Громкость: Piper нормализует амплитуду (`normalize_audio`), поверх — небольшой запас до 0 dBFS (`volume`); Kokoro —
пик нормализуется до 0,95.

Prod: `RoutingSynthesizer` — варианты en-* → `PiperSynthesizer` (очередь `TTS_CONCURRENCY`), zh-* →
`KokoroZhSynthesizer` (своя очередь `TTS_ZH_CONCURRENCY`). Обе модели грузятся при старте. Без голосов Piper сервис
не стартует; сбой загрузки Kokoro (ревью бэкенда спринта 10 🟡4: нет файла, не тот словарь, нет голоса, нехватка
памяти) не фатален — английская озвучка и распознавание работают, китайский — 503 VOICE_UNAVAILABLE (клиент — синтез
устройства), состояние — `/health/voices` (`zh: failed`); `TTS_ZH_ENABLED=false` — то же с `zh: disabled`.
Готовность (`/health/ready`) — по английскому.

Спринт 10 (ревью фронтенда M10-2): `hint` — авторский пиньинь текста из catalog (tilhero_tts.hints): Kokoro строит
фонемы из него, а не из «иероглифы → пиньинь» G2P.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import logging
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Final, Literal, Protocol

from tilhero_tts.settings import ZH_VARIANTS, Settings, Variant

log = logging.getLogger("tilhero.tts.synth")

Speed = Literal["normal", "slow"]

# кадр MPEG-1 Layer III, 64 кбит/с, 22,05 кГц… — для fake достаточно валидного заголовка ID3 + данных
_FAKE_HEADER = b"ID3\x04\x00\x00\x00\x00\x00\x00"


Hint = Sequence[str]  # слоги авторского пиньиня по иероглифам (tilhero_tts.hints)


class Synthesizer(Protocol):
    def voices_ready(self) -> bool: ...

    async def mp3(self, text: str, variant: Variant, speed: Speed, hint: Hint | None = None) -> bytes: ...


class LanguageDisabled(RuntimeError):
    """Голос языка варианта недоступен: выключен настройкой (TTS_ZH_ENABLED=false) или модель не загрузилась — 503
    VOICE_UNAVAILABLE, клиент откатится на синтез устройства."""


class FakeSynthesizer:
    """dev/test: байты зависят от (голос, скорость, текст) — тесты проверяют кеш и маршрутизацию голосов."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.calls: list[tuple[str, str, str]] = []
        self.hints: list[tuple[str, ...] | None] = []  # подсказка каждого вызова (по порядку calls)

    def voices_ready(self) -> bool:
        return True

    async def mp3(self, text: str, variant: Variant, speed: Speed, hint: Hint | None = None) -> bytes:
        voice = self.settings.voice_for(variant)
        self.calls.append((text, voice, speed))
        self.hints.append(tuple(hint) if hint is not None else None)
        reading = "" if hint is None else "|" + " ".join(hint)  # без подсказки — те же байты, что раньше
        digest = hashlib.sha256(f"{voice}|{speed}|{text}{reading}".encode()).digest()
        return _FAKE_HEADER + digest * 8


class PiperSynthesizer:
    """Голоса грузятся при старте (сбой — сервис не стартует, healthcheck не пройдёт). Синтез — в потоке, не больше
    `tts_concurrency` одновременно; длинный синтез обрывается по таймауту ожидания (поток досчитает и освободится)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._voices: dict[str, Any] = {}
        self._sem = asyncio.Semaphore(settings.tts_concurrency)

    def load(self) -> None:
        from piper import PiperVoice  # тяжёлый импорт (onnxruntime) — только в prod-движке

        base = Path(self.settings.tts_voices_dir)
        for name in {self.settings.tts_voice_en_us, self.settings.tts_voice_en_gb}:
            model = base / f"{name}.onnx"
            config = base / f"{name}.onnx.json"
            if not model.is_file() or not config.is_file():
                raise RuntimeError(f"voice model not found: {name}")
            self._voices[name] = PiperVoice.load(model, config_path=config)
            log.info("voice loaded", extra={"voice": name})

    def voices_ready(self) -> bool:
        return {self.settings.tts_voice_en_us, self.settings.tts_voice_en_gb} <= set(self._voices)

    async def mp3(self, text: str, variant: Variant, speed: Speed, hint: Hint | None = None) -> bytes:
        voice = self._voices[self.settings.voice_for(variant)]
        scale = self.settings.tts_length_scale_slow if speed == "slow" else self.settings.tts_length_scale_normal
        async with self._sem:
            return await asyncio.wait_for(asyncio.to_thread(self._render, voice, text, scale),
                                          self.settings.tts_synth_timeout_seconds)

    def _render(self, voice: Any, text: str, length_scale: float) -> bytes:
        import lameenc
        from piper.config import SynthesisConfig

        cfg = SynthesisConfig(length_scale=length_scale, normalize_audio=True, volume=0.95)
        pcm = bytearray()
        rate = channels = 0
        for chunk in voice.synthesize(text, syn_config=cfg):
            rate, channels = chunk.sample_rate, chunk.sample_channels
            pcm += chunk.audio_int16_bytes
        if not pcm:
            raise RuntimeError("empty synthesis")
        # 150 мс тишины в начале: первые миллисекунды на мобильных WebView иногда «съедаются» при старте вывода
        lead = bytes(int(rate * 0.15) * 2 * channels)
        enc = lameenc.Encoder()
        enc.set_bit_rate(self.settings.tts_mp3_bitrate_kbps)
        enc.set_in_sample_rate(rate)
        enc.set_channels(channels)
        enc.set_quality(2)
        return bytes(enc.encode(lead + bytes(pcm)) + enc.flush())


# символы словаря фонем v1.1-zh (бопомофо, финали-иероглифы, тоны, граница слов): без них модель — не китайская
ZH_VOCAB_PROBE: Final = ("ㄅ", "ㄓ", "十", "我", "1", "5", "/")
# 150 мс тишины в начале MP3 (как у Piper): первые миллисекунды на мобильных WebView иногда «съедаются»
LEAD_SILENCE_S: Final = 0.15
PEAK: Final = 0.95


class KokoroZhSynthesizer:
    """Китайский: Kokoro-82M v1.1-zh (ONNX Runtime CPU). Текст → фонемы (G2P misaki zh) → звук 24 кГц → MP3. Модель,
    голоса и словарь фонем проверяются при загрузке (сбой — сервис не стартует). Синтез — в потоке, не больше
    `tts_zh_concurrency` одновременно, с таймаутом ожидания (поток досчитает и освободится)."""

    def __init__(self, settings: Settings, kokoro: Any | None = None,
                 g2p: Callable[..., str] | None = None) -> None:
        """kokoro, g2p — для тестов (подмена модели и фонемизатора); в prod загружаются `load()` при старте."""
        self.settings = settings
        self._kokoro = kokoro
        self._g2p = g2p
        self._sem = asyncio.Semaphore(settings.tts_zh_concurrency)

    def load(self) -> None:
        from kokoro_onnx import Kokoro  # тяжёлые импорты — только в prod-движке

        ort: Any = importlib.import_module("onnxruntime")  # без стабов типов

        from tilhero_tts.zh_g2p import ZHG2P

        base = Path(self.settings.tts_zh_model_dir)
        model, voices = base / self.settings.tts_zh_model, base / self.settings.tts_zh_voices
        if not model.is_file() or not voices.is_file():
            raise RuntimeError(f"Kokoro zh model not found: {self.settings.tts_zh_model}")
        options = ort.SessionOptions()
        options.intra_op_num_threads = self.settings.tts_zh_threads
        options.inter_op_num_threads = 1
        session = ort.InferenceSession(str(model), sess_options=options, providers=["CPUExecutionProvider"])
        kokoro = Kokoro.from_session(session, str(voices), vocab_config=self.settings.tts_zh_vocab_config)
        missing = [ch for ch in ZH_VOCAB_PROBE if ch not in kokoro.tokenizer.vocab]
        if missing:
            raise RuntimeError("Kokoro model vocabulary is not v1.1-zh (set TTS_ZH_VOCAB_CONFIG)")
        for voice in (self.settings.tts_voice_zh_cn, self.settings.tts_voice_zh_cn_m):
            if voice not in kokoro.voices:
                raise RuntimeError(f"Kokoro zh voice not found: {voice}")
        g2p = ZHG2P(large_dict=self.settings.tts_zh_large_pinyin)
        g2p("你好")  # словари jieba и pypinyin — при старте, а не на первом запросе
        self._kokoro, self._g2p = kokoro, g2p
        log.info("voice loaded", extra={"voice": self.settings.voice_key("zh-CN")})

    def ready(self) -> bool:
        return self._kokoro is not None and self._g2p is not None

    def voices_ready(self) -> bool:
        return self.ready()

    def phonemes(self, text: str, hint: Hint | None = None) -> str:
        """Фонемы словаря модели; неизвестные символы G2P (❓) отбрасываются. hint — авторский пиньинь (M10-2)."""
        assert self._g2p is not None
        from tilhero_tts.zh_g2p import UNKNOWN

        raw = self._g2p(text) if hint is None else self._g2p(text, hint)
        phonemes = " ".join(raw.replace(UNKNOWN, " ").split())
        if not phonemes:
            raise ValueError("no phonemes")
        return phonemes

    async def mp3(self, text: str, variant: Variant, speed: Speed, hint: Hint | None = None) -> bytes:
        if self._kokoro is None or self._g2p is None:
            raise RuntimeError("Kokoro zh model is not loaded")
        voice = self.settings.voice_for(variant)
        rate = self.settings.tts_zh_speed_slow if speed == "slow" else self.settings.tts_zh_speed_normal
        async with self._sem:
            return await asyncio.wait_for(asyncio.to_thread(self._render, text, voice, rate, hint),
                                          self.settings.tts_synth_timeout_seconds)

    def _render(self, text: str, voice: str, speed: float, hint: Hint | None = None) -> bytes:
        import lameenc
        import numpy as np

        assert self._kokoro is not None
        samples, rate = self._kokoro.create(self.phonemes(text, hint), voice=voice, speed=speed, is_phonemes=True)
        audio = np.asarray(samples, dtype=np.float32).reshape(-1)
        peak = float(np.max(np.abs(audio))) if audio.size else 0.0
        if peak <= 0.0:
            raise RuntimeError("empty synthesis")
        pcm = np.clip(audio * (PEAK / peak), -1.0, 1.0)
        lead = np.zeros(int(rate * LEAD_SILENCE_S), dtype=np.float32)
        frames = (np.concatenate([lead, pcm]) * 32767.0).astype("<i2").tobytes()
        enc = lameenc.Encoder()
        enc.set_bit_rate(self.settings.tts_mp3_bitrate_kbps)
        enc.set_in_sample_rate(int(rate))
        enc.set_channels(1)
        enc.set_quality(2)
        return bytes(enc.encode(frames) + enc.flush())


ZhState = Literal["ok", "disabled", "failed"]


class RoutingSynthesizer:
    """Варианты en-* → Piper, zh-* → Kokoro (спринт 10). zh=None — китайский недоступен: выключен
    (TTS_ZH_ENABLED=false, zh_state disabled) или модель не загрузилась (failed) — LanguageDisabled → 503."""

    def __init__(self, en: Synthesizer, zh: Synthesizer | None, zh_state: ZhState | None = None) -> None:
        self.en, self.zh = en, zh
        self.zh_state: ZhState = zh_state or ("ok" if zh is not None else "disabled")

    def voices_ready(self) -> bool:
        """Готовность — по английскому (китайский — отдельно, `zh_state`)."""
        return self.en.voices_ready()

    async def mp3(self, text: str, variant: Variant, speed: Speed, hint: Hint | None = None) -> bytes:
        if variant in ZH_VARIANTS:
            if self.zh is None:
                raise LanguageDisabled(variant)
            return await self.zh.mp3(text, variant, speed, hint)
        return await self.en.mp3(text, variant, speed)


def zh_state(synth: object) -> str:
    """Состояние китайского голоса для /health/voices: ok | disabled | failed (fake — ok)."""
    return str(getattr(synth, "zh_state", "ok"))


def build_synthesizer(settings: Settings) -> FakeSynthesizer | RoutingSynthesizer:
    if settings.tts_engine == "fake":
        return FakeSynthesizer(settings)
    en = PiperSynthesizer(settings)
    en.load()
    if not settings.tts_zh_enabled:
        return RoutingSynthesizer(en, None, "disabled")
    zh = KokoroZhSynthesizer(settings)
    try:
        zh.load()
    except Exception as exc:  # MemoryError тоже: английский и распознавание должны работать
        log.error("Kokoro zh model failed to load: Chinese voice unavailable",
                  extra={"error_type": type(exc).__name__, "error": str(exc)[:200]})
        return RoutingSynthesizer(en, None, "failed")
    return RoutingSynthesizer(en, zh, "ok")
