"""Спринт 10 (INTERNAL_API §5, К12, К19): китайская озвучка tts.

- `POST /internal/v1/speech`: варианты zh-CN (женский голос Kokoro) и zh-CN-m (мужской), MP3 и кеш как у английского
  (ключ — «модель:голос»), текст — иероглифы без латиницы (и пиньиня) и кириллицы, иначе 422; английский — как раньше.
- Маршрутизация en-* → Piper, zh-* → Kokoro; китайский выключен (TTS_ZH_ENABLED=false) — 503, английский работает.
- KokoroZhSynthesizer на подменённой модели: фонемы G2P, голос и скорость по варианту, MP3 24 кГц, нормализация пика.
- G2P (перенесённый misaki zh v1.1): тоновые сандхи 不 / 一 / третьего тона, цифры → иероглифы.
- Распознавание: `?language=zh-CN` — 422 LANGUAGE_NOT_SUPPORTED; en / en-US / без параметра — как раньше.
- Скрипт прогрева `scripts/warm_zh.py`: тексты контента → tts (голос персонажа у реплик), повтор — из кеша.
Настоящая модель Kokoro — test_tts_kokoro.py (пропускается без файлов модели).
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import httpx
import numpy as np
import pytest
from conftest import Env, _env, make_settings

from tilhero_tts.api import normalize
from tilhero_tts.settings import Settings
from tilhero_tts.synth import FakeSynthesizer, KokoroZhSynthesizer, LanguageDisabled, RoutingSynthesizer
from tilhero_tts.wav import make_wav
from tilhero_tts.zh_g2p import ZHG2P

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "warm_zh.py"


# ---------------------------------------------------------------- API


async def test_zh_variants_mp3_voices_and_cache(env: Env) -> None:
    female = await env.speak("你好！我叫王明。", "zh-CN")
    male = await env.speak("你好！我叫王明。", "zh-CN-m")
    slow = await env.speak("你好！我叫王明。", "zh-CN", "slow")
    again = await env.speak("  你好！我叫王明。 ", "zh-CN")
    for r in (female, male, slow):
        assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg", r.text
        assert r.headers["x-tts-cache"] == "miss" and r.content.startswith(b"ID3")
    assert again.headers["x-tts-cache"] == "hit" and again.content == female.content
    assert len({female.content, male.content, slow.content}) == 3
    assert [c[1:] for c in env.synth.calls] == [("zf_001", "normal"), ("zm_010", "normal"), ("zf_001", "slow")]
    cache = env.c._transport.app.state.audio_cache  # type: ignore[attr-defined]
    keys = [k.decode() async for k in cache.scan_iter(match=f"{env.settings.tts_cache_namespace}:*")]
    assert any(":kokoro-v1.1-zh:zf_001:normal:" in k for k in keys)
    assert any(":kokoro-v1.1-zh:zm_010:normal:" in k for k in keys)


@pytest.mark.parametrize("text", ["Hello!", "nǐ hǎo", "ni hao", "Привет", "你好 hello", "你好，Анна！", "   ", "123",
                                  "你" * 401, "你好\x00"])
async def test_zh_text_must_be_chinese(env: Env, text: str) -> None:
    r = await env.speak(text, "zh-CN")
    assert r.status_code == 422 and r.json()["code"] in ("TEXT_INVALID", "VALIDATION_ERROR"), r.text
    assert env.synth.calls == []


async def test_english_variant_unchanged(env: Env) -> None:
    r = await env.speak("你好！", "en-GB")  # английский голос — нужна латиница, как раньше
    assert r.status_code == 422 and r.json()["code"] == "TEXT_INVALID"
    r = await env.speak("Good morning!", "en-GB")
    assert r.status_code == 200 and env.synth.calls == [("Good morning!", "en-gb-southern_english_female-low",
                                                          "normal")]
    assert normalize("Hi,\n  Tom!", 400) == "Hi, Tom!"
    assert normalize("你好，\n 王明！", 400, "zh-CN") == "你好， 王明！"
    assert normalize("三点见。", 400, "zh-CN-m") == "三点见。"


async def test_zh_disabled_is_503_english_works(monkeypatch: pytest.MonkeyPatch) -> None:
    async for e in _env():
        fake = e.synth
        e.c._transport.app.state.synth = RoutingSynthesizer(fake, None)  # type: ignore[attr-defined]
        r = await e.speak("你好！", "zh-CN")
        assert r.status_code == 503 and r.json()["code"] == "VOICE_UNAVAILABLE"
        assert r.json()["details"] == {"variant": "zh-CN"}
        assert (await e.speak("Hello!", "en-US")).status_code == 200
        assert (await e.c.get("/health/voices")).json()["zh"] == "disabled"


async def test_routing_synthesizer() -> None:
    settings = make_settings()
    en, zh = FakeSynthesizer(settings), FakeSynthesizer(settings)
    router = RoutingSynthesizer(en, zh)
    await router.mp3("Hello", "en-US", "normal")
    await router.mp3("你好", "zh-CN-m", "normal")
    assert [c[1] for c in en.calls] == ["en-us-ryan-high"] and [c[1] for c in zh.calls] == ["zm_010"]
    assert router.voices_ready() and router.zh_state == "ok"
    with pytest.raises(LanguageDisabled):
        await RoutingSynthesizer(en, None).mp3("你好", "zh-CN", "normal")
    assert RoutingSynthesizer(en, None).zh_state == "disabled" and RoutingSynthesizer(en, None).voices_ready()


def test_zh_settings() -> None:
    s = Settings(env="test")
    assert (s.voice_for("zh-CN"), s.voice_for("zh-CN-m"), s.voice_key("zh-CN")) == (
        "zf_001", "zm_010", "kokoro-v1.1-zh:zf_001")
    assert s.voice_key("en-GB") == "en-gb-southern_english_female-low"  # английский ключ кеша не изменился
    assert Settings(env="test", tts_zh_model="kokoro-v1.1-zh.int8.onnx").voice_key("zh-CN-m") == \
        "kokoro-v1.1-zh.int8:zm_010"
    for bad in ({"tts_zh_model": "../evil.onnx"}, {"tts_voice_zh_cn": "af_heart"}, {"tts_zh_speed_slow": 0.1}):
        with pytest.raises(ValueError):
            Settings(env="test", **bad)


# ---------------------------------------------------------------- Kokoro на подменённой модели


class FakeKokoro:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, float, bool]] = []
        self.voices = {"zf_001": None, "zm_010": None}
        self.tokenizer = SimpleNamespace(vocab={ch: i for i, ch in enumerate("ㄅㄓ十我15/")})

    def create(self, phonemes: str, *, voice: str, speed: float, is_phonemes: bool) -> tuple[Any, int]:
        self.calls.append((phonemes, voice, speed, is_phonemes))
        t = np.arange(int(24_000 * 0.5)) / 24_000
        return (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32), 24_000


async def test_kokoro_synth_on_fake_model() -> None:
    settings = Settings(env="test")
    kokoro = FakeKokoro()
    synth = KokoroZhSynthesizer(settings, kokoro=kokoro, g2p=lambda text: f"ㄋㄧ2ㄏㄠ3 ❓ {len(text)}")
    assert synth.ready() and synth.voices_ready()
    normal = await synth.mp3("你好", "zh-CN", "normal")
    slow = await synth.mp3("你好", "zh-CN-m", "slow")
    assert kokoro.calls == [("ㄋㄧ2ㄏㄠ3 2", "zf_001", 1.0, True), ("ㄋㄧ2ㄏㄠ3 2", "zm_010", 0.8, True)]
    for audio in (normal, slow):
        # MPEG audio (MPEG-2 Layer III, 24 кГц): синхрослово 0xFFE / 0xFFF; 150 мс тишины + 0,5 с звука
        assert audio[0] == 0xFF and audio[1] & 0xE0 == 0xE0 and len(audio) > 3_000
    with pytest.raises(ValueError, match="no phonemes"):
        KokoroZhSynthesizer(settings, kokoro=kokoro, g2p=lambda _: "❓ ❓").phonemes("？")
    with pytest.raises(RuntimeError, match="not loaded"):
        await KokoroZhSynthesizer(settings).mp3("你好", "zh-CN", "normal")


def test_kokoro_load_without_model_fails(tmp_path: Path) -> None:
    synth = KokoroZhSynthesizer(Settings(env="test", tts_zh_model_dir=str(tmp_path)))
    with pytest.raises(RuntimeError, match="Kokoro zh model not found"):
        synth.load()
    assert not synth.ready()


# ---------------------------------------------------------------- G2P (misaki zh v1.1)


def test_g2p_tone_sandhi_and_numbers() -> None:
    g2p = ZHG2P()
    assert g2p("你好！我叫王明。") == "ㄋㄧ2ㄏㄠ3! 我3/ㄐ要4/王2ㄇ应2."  # 你好: третий тон перед третьим → второй
    assert g2p("我不是学生。") == "我3/ㄅㄨ2ㄕ十4/ㄒ月2ㄕㄥ5."  # 不 перед четвёртым — bú; лёгкий тон — 5
    assert g2p("一个苹果") == "ㄧ2ㄍㄜ5/ㄆ应2ㄍ我3"  # 一 перед четвёртым (个) — yí
    assert g2p("这个十块钱。") == "ㄓㄜ4ㄍㄜ5/ㄕ十2ㄎ外4ㄑ言2."
    assert g2p("我8点起床。") == g2p("我八点起床。")  # цифры → иероглифы (cn2an)
    assert g2p("") == "" and g2p("你好 OK").endswith("❓")


# ---------------------------------------------------------------- распознавание: только английский


async def test_recognize_language(env: Env) -> None:
    for language in ("zh-CN", "zh", "ru"):
        r = await env.c.post(f"/internal/v1/recognize?language={language}", content=make_wav(1000, comment="你好"),
                             headers={"Content-Type": "audio/wav", **env.h("ai-gateway")})
        assert r.status_code == 422 and r.json()["code"] == "LANGUAGE_NOT_SUPPORTED", r.text
        assert r.json()["details"] == {"language": language}
    for query in ("?language=en-US", "?language=en", ""):
        r = await env.c.post(f"/internal/v1/recognize{query}", content=make_wav(1000, comment="Hello"),
                             headers={"Content-Type": "audio/wav", **env.h("ai-gateway")})
        assert r.status_code == 200 and r.json()["text"] == "Hello", query
    assert env.recognizer.calls == 3  # type: ignore[union-attr]


# ---------------------------------------------------------------- скрипт прогрева


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("tts_warm_zh", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["tts_warm_zh"] = module
    spec.loader.exec_module(module)
    return module


def _content(root: Path) -> Path:
    zh = root / "zh" / "a0_a1"
    zh.mkdir(parents=True)
    (zh / "lessons.json").write_text(json.dumps([{
        "lesson_id": "zh-l-a1-01-greetings", "title": {"ru": "Приветствие", "uz": "Salomlashish"},
        "key_words": [{"en": "你好", "pinyin": "nǐ hǎo", "gloss": {"ru": "привет", "uz": "salom"},
                       "example_en": "你好！我叫王明。", "example_pinyin": "Nǐ hǎo! Wǒ jiào Wáng Míng."}],
        "examples": [{"en": "你叫什么名字？", "pinyin": "Nǐ jiào shénme míngzi?", "gloss": {"ru": "Как тебя зовут?"}}],
        "control_items": [{"prompt_en": "你好！", "options": ["привет", "пока"], "type": "translate_choice"}],
    }], ensure_ascii=False), "utf-8")
    (zh / "scenarios.json").write_text(json.dumps([{
        "scenario_id": "zh-sc-a1-01-cafe", "pair_id": "ru-zh",
        "characters": [{"id": "wang", "name": "王芳", "voice": "zh-CN-m"}],
        "nodes": {"start": {"speaker": "wang", "line_en": "你好！你想喝什么？",
                            "transitions": [{"intent": "order", "examples_en": ["我想喝茶。", "你好"]}]}},
    }], ensure_ascii=False), "utf-8")
    (zh / "word_sets.json").write_text(json.dumps([{"set_id": "zh-ws-hsk1-food", "words": [
        {"en": "茶", "example_en": "我想喝茶。", "gloss": {"ru": "чай"}},
        {"en": "Wi-Fi", "example_en": "Wi-Fi 在哪儿？"}]}], ensure_ascii=False), "utf-8")
    return root / "zh"


def test_warm_collects_chinese_texts(tmp_path: Path) -> None:
    warm = _script()
    items = warm.collect([_content(tmp_path)])
    texts = [(i.text, i.variant) for i in items]
    # реплика персонажа — его голосом; латиница, кириллица и повторы — пропущены
    assert ("你好！你想喝什么？", "zh-CN-m") in texts
    assert sorted(texts) == sorted([("你好", "zh-CN"), ("你好！我叫王明。", "zh-CN"), ("你叫什么名字？", "zh-CN"),
                                    ("你好！", "zh-CN"), ("你好！你想喝什么？", "zh-CN-m"), ("我想喝茶。", "zh-CN"),
                                    ("茶", "zh-CN")])
    both = warm.collect([tmp_path / "zh"], all_voices=True, speeds=("normal", "slow"))
    assert len(both) == len(texts) * 2 * 2  # 7 текстов × 2 голоса × 2 скорости
    assert warm.collect([tmp_path / "missing"]) == []


async def test_warm_fills_cache_then_hits(tmp_path: Path) -> None:
    warm = _script()
    items = warm.collect([_content(tmp_path)])
    async for e in _env():
        tokens = warm.Tokens(secret=e.settings.internal_jwt_secret.get_secret_value())
        client = httpx.AsyncClient(transport=e.c._transport, base_url="http://tts")  # type: ignore[attr-defined]
        first = await warm.warm(items, client, tokens, concurrency=3)
        again = await warm.warm(items, client, tokens, concurrency=3)
        await client.aclose()
        assert (first.texts, first.miss, first.hit, first.errors) == (len(items), len(items), 0, {})
        assert (again.miss, again.hit, again.errors) == (0, len(items), {})
        assert first.reading == {"g2p": len(items)}  # подсказок чтения нет (нет CATALOG_URL)
        assert await warm.preflight(e.c) is None  # подсказки выключены — прогрев по G2P с предупреждением
        assert sorted(c[1] for c in e.synth.calls) == sorted(["zf_001"] * (len(items) - 1) + ["zm_010"])
        # чужой издатель (не telegram-bff) — 403 на каждый текст
        wrong = warm.Tokens(token="x")
        client = httpx.AsyncClient(transport=e.c._transport, base_url="http://tts")  # type: ignore[attr-defined]
        bad = await warm.warm(items[:2], client, wrong)
        await client.aclose()
        assert bad.errors == {"401": 2}


def test_warm_requires_credentials_and_dry_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    warm = _script()
    with pytest.raises(SystemExit):
        warm.Tokens()
    content = _content(tmp_path)
    code = asyncio.run(warm.main(["--content", str(content), "--dry-run", "--all-voices"]))
    out = json.loads(capsys.readouterr().out.strip().splitlines()[0])
    assert code == 0 and out["texts"] == 14 and out["by_voice"] == {"zh-CN": 7, "zh-CN-m": 7}
