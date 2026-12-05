"""Настоящая модель Kokoro v1.1-zh (если файлы доступны — TTS_TEST_KOKORO_DIR или /app/kokoro в образе): загрузка с
проверкой словаря и голосов, MP3 слова и фразы обоими голосами, slow длиннее normal; время синтеза — в вывод теста
(`pytest -s`). В CI и песочнице модели нет — тест пропускается; синтез проверяется сборкой образа и smoke после
выкладки (scripts/warm_zh.py)."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from tilhero_tts.settings import Settings
from tilhero_tts.synth import KokoroZhSynthesizer

KOKORO = os.environ.get("TTS_TEST_KOKORO_DIR", "/app/kokoro")
MODEL = os.environ.get("TTS_TEST_KOKORO_MODEL", "kokoro-v1.1-zh.onnx")
pytestmark = pytest.mark.skipif(
    not ((Path(KOKORO) / MODEL).is_file() and (Path(KOKORO) / "voices-v1.1-zh.bin").is_file()),
    reason="модель Kokoro v1.1-zh не установлена (TTS_TEST_KOKORO_DIR)")


async def test_kokoro_word_and_phrase_both_voices() -> None:
    synth = KokoroZhSynthesizer(Settings(env="test", tts_zh_model_dir=KOKORO, tts_zh_model=MODEL))
    started = time.perf_counter()
    synth.load()
    loaded = time.perf_counter() - started
    assert synth.ready()
    timings: dict[str, float] = {}
    sizes: dict[str, int] = {}
    for name, text, variant, speed in (("word", "谢谢", "zh-CN", "normal"),
                                       ("phrase", "请问，火车站怎么走？离这儿远吗？", "zh-CN", "normal"),
                                       ("phrase_m", "请问，火车站怎么走？离这儿远吗？", "zh-CN-m", "normal"),
                                       ("phrase_slow", "请问，火车站怎么走？离这儿远吗？", "zh-CN", "slow")):
        started = time.perf_counter()
        audio = await synth.mp3(text, variant, speed)  # type: ignore[arg-type]
        timings[name] = round(time.perf_counter() - started, 3)
        sizes[name] = len(audio)
        assert audio[0] == 0xFF and audio[1] & 0xE0 == 0xE0, name
    assert sizes["phrase"] > sizes["word"] and sizes["phrase_slow"] > sizes["phrase"]
    print(f"\nKokoro {MODEL}: load {loaded:.2f}s, synth {timings}, mp3 bytes {sizes}")
