"""Спринт 11 (INTERNAL_API §6, уточнения 4–6, К6, К7): узбекская озвучка tts без настоящей модели.

- Варианты uz-UZ / uz-UZ-m: текст — латиница в каноне апострофов (любой апостроф → один ключ кеша), кириллица и
  иероглифы — 422; голос uz-UZ-m без второго диктора — тот же голос и тот же ключ.
- Порядок ответа: Redis → постоянное хранилище → живой синтез; живой синтез в хранилище не пишет, прогрев
  (`/speech/prepare`) — пишет; переполнение — 507 STORE_FULL; нет хранилища — 503 STORE_UNAVAILABLE.
- Рычаги: TTS_UZ_ENABLED=false — 503 VOICE_UNAVAILABLE; TTS_UZ_LIVE=false — только готовый звук, промах — 503
  VOICE_NOT_PREPARED; живой лимит — 503 VOICE_NOT_PREPARED, досчитанный звук — в Redis, ждущий очереди — снимается.
- Сбой загрузки движка не роняет английский и китайский; смена модели — новый ключ (звук прежней не отдаётся).
- Удалённый движок (сервис синтеза tts-uz): тело вызова, внутренний JWT, WAV → MP3, MP3 как есть, чужая модель,
  503 сервиса, проба готовности.
- `/health/voices`: uz и uz_store; скрипты прогрева warm_uz.py и warm.py --lang.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import struct
import sys
import uuid
from collections.abc import AsyncIterator, Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest
from conftest import Env, make_settings

from tilhero_common.app import Runtime
from tilhero_common.internal_auth import HEADER, verify_token
from tilhero_tts.api import normalize
from tilhero_tts.asr import FakeRecognizer
from tilhero_tts.main import build_app
from tilhero_tts.settings import Settings
from tilhero_tts.store import AudioStore, StoreFull
from tilhero_tts.synth import FakeSynthesizer
from tilhero_tts.uz import (
    EngineError,
    FakeUzSynthesizer,
    PcmUzSynthesizer,
    UzAudio,
    build_uz_speech,
    create_engine,
    encode_mp3,
)
from tilhero_tts.uz.base import wav_to_audio
from tilhero_tts.wav import make_wav

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
SALOM = "Salom! Oʻzbekistonga xush kelibsiz."


class UzEnv(Env):
    def __init__(self, c: httpx.AsyncClient, settings: Settings, synth: FakeSynthesizer,
                 engine: Any, app: Any) -> None:
        super().__init__(c, settings, synth, FakeRecognizer())
        self.engine, self.app = engine, app

    async def prepare(self, text: str, variant: str = "uz-UZ", speed: str | None = None,
                      issuer: str = "telegram-bff") -> httpx.Response:
        body: dict[str, Any] = {"text": text, "variant": variant}
        if speed:
            body["speed"] = speed
        return await self.c.post("/internal/v1/speech/prepare", json=body, headers=self.h(issuer))

    async def voices(self) -> dict[str, Any]:
        data: dict[str, Any] = (await self.c.get("/health/voices")).json()
        return data

    async def cached(self, variant: str, text: str, speed: str = "normal") -> bytes | None:
        cache = self.app.state.audio_cache
        voice = self.settings.voice_key(variant)
        value: bytes | None = await cache.get(f"{self.settings.tts_cache_namespace}:{voice}:{speed}:"
                                              f"{__import__('hashlib').sha256(text.encode()).hexdigest()}")
        return value


async def uz_env(tmp_path: Path | None, *, engine: Any = None, transport: httpx.AsyncBaseTransport | None = None,
                 **kw: Any) -> AsyncIterator[UzEnv]:
    base: dict[str, Any] = {"tts_uz_enabled": True, "tts_uz_engine": "fake"}
    if tmp_path is not None:
        base["tts_uz_store_dir"] = str(tmp_path / "store")
    base.update(kw)
    settings = make_settings(**base)
    synth = FakeSynthesizer(settings)
    if engine is None and settings.tts_uz_engine == "fake":
        engine = FakeUzSynthesizer(settings)
    app = build_app(settings, Runtime(settings), synth=synth, recognizer=FakeRecognizer(), uz_engine=engine,
                    uz_engine_transport=transport)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://tts") as c:
            yield UzEnv(c, settings, synth, engine, app)


def _mp3(data: bytes) -> bool:
    return len(data) > 200 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0


def _files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file())


# ---------------------------------------------------------------- текст и голоса


@pytest.mark.parametrize("text", ["Salom", "O'zbekiston", "Oʻzbekiston", "Rahmat, Dilnoza!", "Soat 9:30 da",
                                  "José keldi."])
def test_uz_text_valid(text: str) -> None:
    assert normalize(text, 400, "uz-UZ")


@pytest.mark.parametrize("text", ["Салом", "Salom, Азиз", "你好", "123", "   ", "'", "s" * 401, "Salom\x00"])
def test_uz_text_invalid(text: str) -> None:
    with pytest.raises(Exception) as err:
        normalize(text, 400, "uz-UZ-m")
    assert getattr(err.value, "code", None) == "TEXT_INVALID"


def test_uz_text_canon_apostrophes() -> None:
    """Любой апострофоподобный знак — канон по позиции: один ключ кеша у «O'zbek», «O‘zbek», «O`zbek», «Oʻzbek»."""
    forms = ["O'zbekiston", "O‘zbekiston", "O’zbekiston", "O`zbekiston", "O´zbekiston", "Oʻzbekiston"]
    assert {normalize(f, 400, "uz-UZ") for f in forms} == {"Oʻzbekiston"}
    assert normalize("san'at  va   ma’no", 400, "uz-UZ") == "sanʼat va maʼno"
    assert normalize("moʼjiza", 400, "uz-UZ") == "moʼjiza"  # явный тутук после o сохраняется
    # английский и китайский — как раньше
    assert normalize("It's 5 o'clock.", 400) == "It's 5 o'clock."
    assert normalize("你好", 400, "zh-CN") == "你好"


def test_uz_settings_voices_and_keys() -> None:
    s = make_settings(tts_uz_engine="remote", tts_uz_model="navoiy-v1")
    assert (s.voice_for("uz-UZ"), s.voice_for("uz-UZ-m")) == ("", "")
    assert s.voice_key("uz-UZ") == s.voice_key("uz-UZ-m") == "navoiy-v1:default"  # один диктор — один ключ
    two = make_settings(tts_uz_model="m1", tts_voice_uz_uz="f1", tts_voice_uz_uz_m="m2")
    assert (two.voice_key("uz-UZ"), two.voice_key("uz-UZ-m")) == ("m1:f1", "m1:m2")
    one = make_settings(tts_uz_model="m1", tts_voice_uz_uz="f1")
    assert one.voice_key("uz-UZ-m") == "m1:f1"
    assert make_settings(tts_uz_engine="fake").voice_key("uz-UZ") == "fake:default"
    assert s.voice_key("en-GB") == "en-gb-southern_english_female-low" and s.voice_key("zh-CN") == \
        "kokoro-v1.1-zh:zf_001"
    assert not Settings(env="test").tts_uz_enabled  # по умолчанию выключен (К7)
    for bad in ({"tts_uz_model": "../x"}, {"tts_voice_uz_uz": "a/b"}, {"tts_uz_engine_url": "ftp://x"},
                {"tts_uz_engine": "Bad-Name"}, {"tts_uz_live_timeout_seconds": 0}):
        with pytest.raises(ValueError):
            make_settings(**bad)
    with pytest.raises(ValueError, match="TTS_UZ_ENGINE=fake"):
        Settings(env="prod", internal_jwt_secret="s" * 40, internal_jwt_private_key="a" * 43, tts_engine="piper",
                 asr_engine="whisper",
                 tts_uz_engine="fake")


def test_store_dir_aliases(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TTS_STORE_DIR", "/data/a")
    monkeypatch.setenv("TTS_STORE_MAX_MB", "10")
    s = Settings(env="test")
    assert (s.tts_uz_store_dir, s.tts_uz_store_max_mb) == ("/data/a", 10)
    monkeypatch.setenv("TTS_UZ_STORE_DIR", "/data/b")
    assert Settings(env="test").tts_uz_store_dir == "/data/b"


# ---------------------------------------------------------------- порядок ответа и хранилище


async def test_live_then_cache_hit_and_voices(tmp_path: Path) -> None:
    async for e in uz_env(tmp_path):
        first = await e.speak(SALOM, "uz-UZ")
        assert first.status_code == 200 and first.headers["content-type"] == "audio/mpeg", first.text
        assert (first.headers["x-tts-cache"], first.headers["x-tts-source"]) == ("miss", "live")
        assert _mp3(first.content) and first.headers["cache-control"] == "private, max-age=86400"
        again = await e.speak("Salom!  O'zbekistonga xush kelibsiz.", "uz-UZ")  # ASCII-апостроф, пробелы
        assert (again.headers["x-tts-cache"], again.headers["x-tts-source"]) == ("hit", "redis")
        assert again.content == first.content
        # uz-UZ-m без второго диктора — тот же голос и ключ: звук из кеша
        male = await e.speak(SALOM, "uz-UZ-m")
        assert male.headers["x-tts-source"] == "redis" and male.content == first.content
        slow = await e.speak(SALOM, "uz-UZ", "slow")
        assert slow.headers["x-tts-source"] == "live" and slow.content != first.content
        assert [(c[0], c[1]) for c in e.engine.calls] == [(SALOM, ""), (SALOM, "")]
        assert [c[2] for c in e.engine.calls] == [1.0, 0.85]
        # живой синтез в постоянное хранилище не пишет
        assert _files(tmp_path / "store") == []
        assert "x-tts-reading" not in first.headers


async def test_two_voices_when_configured(tmp_path: Path) -> None:
    async for e in uz_env(tmp_path, tts_voice_uz_uz="f1", tts_voice_uz_uz_m="m1"):
        a = await e.speak("Rahmat!", "uz-UZ")
        b = await e.speak("Rahmat!", "uz-UZ-m")
        assert a.content != b.content and [c[1] for c in e.engine.calls] == ["f1", "m1"]


async def test_prepare_writes_store_then_store_serves(tmp_path: Path) -> None:
    async for e in uz_env(tmp_path):
        r = await e.prepare("Kitob")
        assert r.status_code == 200, r.text
        body = r.json()
        assert (body["stored"], body["cache"]) == (True, "miss") and isinstance(body["ms"], int)
        files = _files(tmp_path / "store")
        assert len(files) == 1 and files[0].suffix == ".mp3" and "fake/default/normal" in str(files[0])
        assert not any(p.name.endswith(".tmp") for p in files)
        again = await e.prepare("Kitob")
        assert again.json()["cache"] == "hit" and len(e.engine.calls) == 1
        # Redis вычищен (TTL, вытеснение) — звук из хранилища, без синтеза, и снова в Redis
        await e.app.state.audio_cache.flushdb()
        s = await e.speak("Kitob", "uz-UZ")
        assert (s.status_code, s.headers["x-tts-source"]) == (200, "store") and len(e.engine.calls) == 1
        assert s.content == files[0].read_bytes()
        assert (await e.speak("Kitob", "uz-UZ")).headers["x-tts-source"] == "redis"
        # прогрев текста, уже озвученного живым синтезом, — перенос из Redis в хранилище без синтеза
        await e.speak("Daftar", "uz-UZ")
        moved = await e.prepare("Daftar")
        assert moved.json()["cache"] == "hit" and len(e.engine.calls) == 2 and len(_files(tmp_path / "store")) == 2
        status = await e.voices()
        assert status["uz"] == "ok" and status["uz_store"] == {"state": "ok", "files": 2,
                                                               "bytes": sum(p.stat().st_size for p in _files(
                                                                   tmp_path / "store")), "model": "fake"}
        assert "Kitob" not in json.dumps(status)


async def test_prepare_rules(tmp_path: Path) -> None:
    async for e in uz_env(tmp_path):
        for body in ({"text": "Hello", "variant": "en-GB"}, {"text": "你好", "variant": "zh-CN"},
                     {"text": "Salom", "variant": "uz-UZ", "speed": "fast"},
                     {"text": "Salom", "variant": "uz-UZ", "x": 1}):
            r = await e.c.post("/internal/v1/speech/prepare", json=body, headers=e.h())
            assert r.status_code == 422, body
        assert (await e.prepare("Салом")).json()["code"] == "TEXT_INVALID"
        # ревью 🟢7: прогрев — только узбекская латиница без чужих букв и ≤ 200 знаков (озвучка ученика — как раньше)
        for text in ("Günaydın, nasılsın?", "Ça va?", "Salom " * 40):
            r = await e.prepare(text)
            assert r.status_code == 422 and r.json()["code"] == "TEXT_INVALID", text
        assert (await e.prepare("Salom " * 30)).status_code == 200  # 179 знаков — контент такой длины бывает
        assert (await e.c.post("/internal/v1/speech/prepare", json={"text": "Salom", "variant": "uz-UZ"})
                ).status_code == 401
        for issuer in ("admin-bff", "ai-gateway"):
            assert (await e.prepare("Salom", issuer=issuer)).status_code == 403
        assert len(e.engine.calls) == 1  # синтез — только у допустимого текста


async def test_prepare_store_full_and_unavailable(tmp_path: Path) -> None:
    async for e in uz_env(tmp_path, tts_uz_store_max_mb=1):
        store: AudioStore = e.app.state.uz.store
        store.bytes = store.max_bytes  # полно
        r = await e.prepare("Bir")
        assert r.status_code == 507 and r.json()["code"] == "STORE_FULL"
        assert e.engine.calls == []  # полное хранилище — без синтеза
        store.bytes = store.max_bytes - 100  # место есть «до синтеза», но не для файла
        r = await e.prepare("Ikki")
        assert r.status_code == 507 and e.engine.calls and await e.cached("uz-UZ", "Ikki") is not None
        assert _files(tmp_path / "store") == []
    async for e in uz_env(None):  # хранилища нет
        r = await e.prepare("Uch")
        assert r.status_code == 503 and r.json()["code"] == "STORE_UNAVAILABLE"
        assert (await e.voices())["uz_store"]["state"] == "off"
        assert (await e.speak("Uch", "uz-UZ")).status_code == 200  # озвучка без хранилища работает


# ---------------------------------------------------------------- рычаги и живой лимит


async def test_disabled_is_503_english_and_chinese_work(tmp_path: Path) -> None:
    async for e in uz_env(tmp_path, tts_uz_enabled=False):
        r = await e.speak(SALOM, "uz-UZ")
        assert r.status_code == 503 and r.json()["code"] == "VOICE_UNAVAILABLE"
        assert r.json()["details"] == {"variant": "uz-UZ"}
        assert (await e.prepare(SALOM)).json()["code"] == "VOICE_UNAVAILABLE"
        assert (await e.speak("Салом", "uz-UZ")).status_code == 422  # проверка текста — до рычага
        assert (await e.speak("Hello!", "en-GB")).status_code == 200
        assert (await e.speak("你好！", "zh-CN")).status_code == 200
        status = await e.voices()
        assert (status["uz"], status["uz_store"]["state"], status["en"], status["zh"]) == (
            "disabled", "ok", "ok", "ok")
        assert e.engine.calls == []


async def test_live_off_serves_only_prepared(tmp_path: Path) -> None:
    async for e in uz_env(tmp_path, tts_uz_live=False):
        assert (await e.prepare("Choy")).status_code == 200
        assert (await e.speak("Choy", "uz-UZ")).status_code == 200
        r = await e.speak("Non", "uz-UZ")
        assert r.status_code == 503 and r.json() == {**r.json(), "code": "VOICE_NOT_PREPARED",
                                                     "details": {"variant": "uz-UZ"}}
        assert [c[0] for c in e.engine.calls] == ["Choy"]


async def test_live_timeout_finishes_into_cache(tmp_path: Path) -> None:
    engine = FakeUzSynthesizer(delay=0.4)
    async for e in uz_env(tmp_path, engine=engine, tts_uz_live_timeout_seconds=0.1):
        r = await e.speak("Assalomu alaykum!", "uz-UZ")
        assert r.status_code == 503 and r.json()["code"] == "VOICE_NOT_PREPARED"
        assert r.json()["details"] == {"variant": "uz-UZ"}
        # повторный тап во время синтеза — тот же синтез (single-flight), не второй
        r2 = await e.speak("Assalomu alaykum!", "uz-UZ")
        assert r2.status_code == 503 and engine.started == 1
        await asyncio.sleep(0.5)
        hit = await e.speak("Assalomu alaykum!", "uz-UZ")
        assert (hit.status_code, hit.headers["x-tts-source"]) == (200, "redis") and engine.started == 1
        assert _files(tmp_path / "store") == []  # досчитанный живой синтез — только в Redis


async def test_live_timeout_drops_queued_synthesis(tmp_path: Path) -> None:
    """Очередь занята (TTS_UZ_CONCURRENCY=1): ждущий синтез, чей запрос не дождался, снимается — не копится."""
    engine = FakeUzSynthesizer(delay=0.5)
    async for e in uz_env(tmp_path, engine=engine, tts_uz_live_timeout_seconds=0.15):
        first, second = await asyncio.gather(e.speak("Birinchi gap.", "uz-UZ"), e.speak("Ikkinchi gap.", "uz-UZ"))
        assert first.status_code == second.status_code == 503
        await asyncio.sleep(0.6)
        # какой из двух запросов занял очередь первым — решает планировщик; второй синтез снят, не досчитан
        assert engine.started == 1 and len(engine.calls) == 1
        done = engine.calls[0][0]
        dropped = ({"Birinchi gap.", "Ikkinchi gap."} - {done}).pop()
        assert await e.cached("uz-UZ", done) is not None and await e.cached("uz-UZ", dropped) is None


async def test_prepare_has_no_live_limit_and_joins(tmp_path: Path) -> None:
    engine = FakeUzSynthesizer(delay=0.3)
    async for e in uz_env(tmp_path, engine=engine, tts_uz_live_timeout_seconds=0.05):
        live, prep = await asyncio.gather(e.speak("Yaxshi.", "uz-UZ"), e.prepare("Yaxshi."))
        assert live.json()["code"] == "VOICE_NOT_PREPARED" and prep.json()["cache"] == "miss"
        assert engine.started == 1 and len(_files(tmp_path / "store")) == 1


async def test_synthesis_failure_is_503(tmp_path: Path) -> None:
    engine = FakeUzSynthesizer()
    async for e in uz_env(tmp_path, engine=engine):
        engine.fail = RuntimeError("model crashed")
        r = await e.speak("Xayr!", "uz-UZ")
        assert r.status_code == 503 and r.json()["code"] == "SPEECH_UNAVAILABLE"
        r = await e.prepare("Xayr!")
        assert r.status_code == 503 and r.json()["code"] == "SPEECH_UNAVAILABLE"
        engine.fail = None
        assert (await e.speak("Xayr!", "uz-UZ")).status_code == 200  # сбой не кешируется


class BrokenEngine(PcmUzSynthesizer):
    name = "broken"

    def load(self) -> None:
        raise MemoryError("not enough memory for the model")

    def ready(self) -> bool:
        return False

    def pcm(self, text: str, voice: str, speed: float) -> tuple[bytes, int]:
        raise AssertionError("not loaded")


async def test_engine_load_failure_keeps_en_zh_and_store(tmp_path: Path) -> None:
    """Сбой загрузки движка не фатален: en и zh работают, uz — failed; готовый звук хранилища отдаётся, промах —
    503 VOICE_UNAVAILABLE."""
    async for e in uz_env(tmp_path):
        assert (await e.prepare("Olma")).status_code == 200
    async for e in uz_env(tmp_path, engine=BrokenEngine(make_settings())):
        assert (await e.speak("Hello!", "en-US")).status_code == 200
        assert (await e.speak("你好！", "zh-CN-m")).status_code == 200
        stored = await e.speak("Olma", "uz-UZ")  # модель ключа та же (fake) — звук верный
        assert (stored.status_code, stored.headers["x-tts-source"]) == (200, "store")
        miss = await e.speak("Nok", "uz-UZ")
        assert miss.status_code == 503 and miss.json()["code"] == "VOICE_UNAVAILABLE"
        assert (await e.prepare("Nok")).json()["code"] == "VOICE_UNAVAILABLE"
        status = await e.voices()
        assert (status["uz"], status["en"], status["zh"], status["uz_store"]["files"]) == ("failed", "ok", "ok", 1)
        assert e.app.state.uz.load_error == "MemoryError"


async def test_model_change_does_not_serve_old_audio(tmp_path: Path) -> None:
    async for e in uz_env(tmp_path, tts_uz_model="model-a"):
        assert (await e.prepare("Uy")).json()["cache"] == "miss"
    async for e in uz_env(tmp_path, tts_uz_model="model-b"):
        r = await e.speak("Uy", "uz-UZ")
        assert r.headers["x-tts-source"] == "live" and len(e.engine.calls) == 1
        assert (await e.prepare("Uy")).json()["cache"] == "hit"  # звук model-b из Redis — в хранилище
        assert {p.parts[-5] for p in _files(tmp_path / "store")} == {"model-a", "model-b"}


async def test_without_redis_store_and_live_work(tmp_path: Path) -> None:
    async for e in uz_env(tmp_path, redis_url=None):
        assert (await e.speak("Ona", "uz-UZ")).headers["x-tts-source"] == "live"
        assert (await e.speak("Ona", "uz-UZ")).headers["x-tts-source"] == "live"
        assert (await e.prepare("Ona")).json()["cache"] == "miss"
        assert (await e.speak("Ona", "uz-UZ")).headers["x-tts-source"] == "store"


def test_build_requires_model_for_real_engines(tmp_path: Path) -> None:
    speech = build_uz_speech(make_settings(tts_uz_enabled=True, tts_uz_engine="remote",
                                           tts_uz_engine_url="http://tts-uz:8116"))
    assert speech.engine is None and speech.load_error == "RuntimeError"
    with pytest.raises(RuntimeError, match="not an engine"):
        create_engine(make_settings(tts_uz_engine="speech"))
    with pytest.raises(ModuleNotFoundError):
        create_engine(make_settings(tts_uz_engine="nosuchmodel"))
    off = build_uz_speech(make_settings(tts_uz_store_dir=str(tmp_path / "s")))
    assert off.engine is None and off.store.state == "ok" and not off.enabled


# ---------------------------------------------------------------- MP3, WAV, хранилище


def test_encode_mp3_common_path() -> None:
    mono = UzAudio(struct.pack("<4800h", *([3000, -3000] * 2400)), "pcm16", 24_000)
    stereo = UzAudio(struct.pack("<9600h", *([3000, 3000, -3000, -3000] * 2400)), "pcm16", 24_000, 2)
    for audio in (mono, stereo):
        assert _mp3(encode_mp3(audio, 64))
    for bad in (UzAudio(b"\0\0" * 1000, "pcm16", 24_000), UzAudio(b"\1\0" * 10, "pcm16", 23_000),
                UzAudio(b"<html>", "mp3")):
        with pytest.raises(EngineError):
            encode_mp3(bad, 64)
    ready = b"ID3\x04" + b"\0" * 100
    assert encode_mp3(UzAudio(ready, "mp3"), 64) == ready
    wav = wav_to_audio(make_wav(1000, rate=22_050))
    assert (wav.kind, wav.rate, wav.channels, len(wav.data)) == ("pcm16", 22_050, 1, 22_050 * 2)
    for bad_wav in (b"RIFF", make_wav(500, bits=8), b"x" * 100):
        with pytest.raises(EngineError):
            wav_to_audio(bad_wav)


def test_store_atomic_counters_and_cleanup(tmp_path: Path) -> None:
    root = tmp_path / "s"
    store = AudioStore(str(root), 1)
    store.open()
    digest = "a" * 64
    assert store.put("m:v", "normal", digest, b"abc") is True
    assert store.put("m:v", "normal", digest, b"abc") is False  # уже есть
    assert store.get("m:v", "normal", digest) == b"abc" and (store.files, store.bytes) == (1, 3)
    assert store.path("m:v", "slow", digest) == root / "m" / "v" / "slow" / "aa" / f"{digest}.mp3"
    assert store.path("../../etc:x", "normal", digest).is_relative_to(root)
    with pytest.raises(ValueError):
        store.path("m:v", "normal", "../" + "a" * 61)
    with pytest.raises(StoreFull):
        store.put("m:v", "normal", "b" * 64, b"x" * (1024 * 1024))
    (root / "m" / "v" / "normal" / "aa" / ".leftover.tmp").write_bytes(b"partial")
    again = AudioStore(str(root), 1)
    again.open()  # недописанные *.tmp удаляются, счётчики — по файлам
    assert (again.state, again.files, again.bytes) == ("ok", 1, 3)
    assert not list(root.rglob("*.tmp"))
    # ревью 🟢6: параллельные записи одного файла (оба варианта голоса → один voice_key) учитываются один раз, место
    # резервируется до записи — лимит не превышается вместе и не «съедается» дублями
    race = AudioStore(str(tmp_path / "race"), 1)
    race.open()
    chunk = b"y" * (300 * 1024)
    with ThreadPoolExecutor(8) as pool:
        created = list(pool.map(lambda _: race.put("m:v", "normal", "c" * 64, chunk), range(8)))
    assert created.count(True) == 1 and (race.files, race.bytes, race._reserved) == (1, len(chunk), 0)
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda i: _put_or_full(race, f"{i:x}" * 64, chunk), range(1, 9)))
    assert results.count(True) == 2 and results.count(False) == 6  # 3 × 300 КБ ≤ 1 МБ < 4 × 300 КБ
    assert race.bytes == 3 * len(chunk) <= race.max_bytes and race._reserved == 0
    blocked = tmp_path / "file"
    blocked.write_text("x")
    broken = AudioStore(str(blocked / "sub"), 1)
    broken.open()
    assert broken.state == "error" and broken.get("m:v", "normal", digest) is None


def _put_or_full(store: AudioStore, digest: str, data: bytes) -> bool:
    try:
        return store.put("m:v", "normal", digest[:64], data)
    except StoreFull:
        return False


# ---------------------------------------------------------------- удалённый движок (сервис синтеза tts-uz)


class EngineServer:
    """Сервис синтеза на httpx.MockTransport: проверяет JWT tts → tts-uz и тело, отвечает WAV / MP3 / ошибкой."""

    def __init__(self, secret: str) -> None:
        self.secret = secret
        self.calls: list[dict[str, Any]] = []
        self.mode = "wav"
        self.model = "navoiy-v1"
        self.ready = True

    def __call__(self, request: httpx.Request) -> httpx.Response:
        principal = verify_token(request.headers[HEADER], self.secret, audience="tts-uz", allowed_issuers={"tts"})
        assert principal.issuer == "tts"
        if request.url.path == "/health/ready":
            return httpx.Response(200 if self.ready else 503, json={"status": "ok", "model": self.model})
        assert request.url.path == "/internal/v1/synthesize" and request.method == "POST"
        body = json.loads(request.content)
        self.calls.append(body)
        if self.mode == "busy":
            return httpx.Response(503, json={"code": "MODEL_LOADING", "message": "loading"})
        if self.mode == "bad":
            return httpx.Response(422, json={"code": "TEXT_INVALID", "message": "bad"})
        headers = {"X-TTS-Model": self.model}
        if self.mode == "mp3":
            return httpx.Response(200, content=b"ID3\x04" + b"\0" * 300, headers={**headers,
                                                                              "content-type": "audio/mpeg"})
        return httpx.Response(200, content=make_wav(800, rate=24_000), headers={**headers,
                                                                                 "content-type": "audio/wav"})


async def remote_env(tmp_path: Path) -> AsyncIterator[tuple[UzEnv, EngineServer]]:
    server = EngineServer("t" * 40)
    async for e in uz_env(tmp_path, tts_uz_engine="remote", tts_uz_engine_url="http://tts-uz.internal:8116",
                          tts_uz_model="navoiy-v1", tts_voice_uz_uz="dilnoza",
                          transport=httpx.MockTransport(server)):
        yield e, server


async def test_remote_engine_contract(tmp_path: Path) -> None:
    async for e, server in remote_env(tmp_path):
        r = await e.speak("O'qituvchi  keldi.", "uz-UZ-m", "slow")
        assert r.status_code == 200 and _mp3(r.content), r.text
        # текст — в каноне апострофов, голос uz-UZ-m без своего — голос uz-UZ, скорость — число
        assert server.calls == [{"text": "Oʻqituvchi keldi.", "voice": "dilnoza", "speed": 0.85}]
        server.mode = "mp3"
        mp3 = await e.prepare("Ha")
        assert mp3.json()["cache"] == "miss"
        assert _files(tmp_path / "store")[0].read_bytes().startswith(b"ID3")
        assert (await e.voices())["uz"] == "ok"


async def test_remote_engine_errors(tmp_path: Path) -> None:
    async for e, server in remote_env(tmp_path):
        server.mode = "busy"  # модель грузится
        r = await e.speak("Bir", "uz-UZ")
        assert r.status_code == 503 and r.json()["code"] == "VOICE_UNAVAILABLE"
        server.mode = "bad"
        assert (await e.speak("Ikki", "uz-UZ")).json()["code"] == "SPEECH_UNAVAILABLE"
        server.mode, server.model = "wav", "other-model"  # звук чужой модели не отдаётся и не кешируется
        r = await e.speak("Uch", "uz-UZ")
        assert r.status_code == 503 and r.json()["code"] == "SPEECH_UNAVAILABLE"
        assert await e.cached("uz-UZ", "Uch") is None
        server.model = "navoiy-v1"
        assert (await e.speak("Uch", "uz-UZ")).status_code == 200


async def test_remote_probe(tmp_path: Path) -> None:
    async for e, server in remote_env(tmp_path):
        server.ready = False
        assert (await e.voices())["uz"] == "failed"
        server.ready = True
        engine = e.app.state.uz.engine
        engine._probe = None  # сброс кеша пробы
        assert (await e.voices())["uz"] == "ok"
        engine._probe, server.model = None, "other-model"
        assert (await e.voices())["uz"] == "failed"


async def test_remote_engine_unreachable(tmp_path: Path) -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    async for e in uz_env(tmp_path, tts_uz_engine="remote", tts_uz_engine_url="http://tts-uz.internal:8116",
                          tts_uz_model="navoiy-v1", transport=httpx.MockTransport(down)):
        r = await e.speak("Bir", "uz-UZ")
        assert r.status_code == 503 and r.json()["code"] == "VOICE_UNAVAILABLE"
        assert (await e.voices())["uz"] == "failed"
        assert (await e.speak("Hello!", "en-GB")).status_code == 200


# ---------------------------------------------------------------- скрипты прогрева


def _script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"tts_test_{name}", SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _content(root: Path) -> Path:
    uz = root / "uz" / "a0_a1"
    uz.mkdir(parents=True)
    (uz / "lessons.json").write_text(json.dumps([{
        "lesson_id": "uz-l-a0-01-salom", "title": {"ru": "Приветствие", "uz": ""},
        "key_words": [{"en": "salom", "gloss": {"ru": "привет", "uz": ""}, "example_en": "Salom, Aziz!"},
                      {"en": "oʻn", "gloss": {"ru": "десять", "uz": ""}, "example_en": "O'n bir"}],
        "examples": [{"en": "Mening ismim Dilnoza.", "gloss": {"ru": "Меня зовут Дилноза.", "uz": ""}}],
        "control_items": [{"prompt_en": "Salom!", "options": ["привет", "пока", "rahmat"],
                           "type": "translate_choice"}],
    }], ensure_ascii=False), "utf-8")
    (uz / "scenarios.json").write_text(json.dumps([{
        "scenario_id": "uz-sc-a1-01-choyxona", "pair_id": "ru-uz",
        "characters": [{"id": "jasur", "name": "Jasur", "voice": "uz-UZ-m"}],
        "nodes": {"start": {"speaker": "jasur", "line_en": "Assalomu alaykum! Nima ichasiz?",
                            "transitions": [{"intent": "order", "examples_en": ["Choy, iltimos.", "Salom!"]}]}},
    }], ensure_ascii=False), "utf-8")
    (uz / "word_sets.json").write_text(json.dumps([{"set_id": "uz-ws-a1-food", "words": [
        {"en": "non", "example_en": "Non oling.", "gloss": {"ru": "хлеб"}},
        {"en": "Хлеб", "example_en": "Хлеб"}]}], ensure_ascii=False), "utf-8")
    return root / "uz"


def test_warm_uz_collects_texts(tmp_path: Path) -> None:
    warm = _script("warm_uz")
    items = warm.collect([_content(tmp_path)])
    texts = sorted((i.text, i.variant) for i in items)
    # реплика персонажа — его голосом; кириллица (переводы) и повторы — пропущены; апостроф — канон
    assert texts == sorted([("salom", "uz-UZ"), ("Salom, Aziz!", "uz-UZ"), ("oʻn", "uz-UZ"), ("Oʻn bir", "uz-UZ"),
                            ("Mening ismim Dilnoza.", "uz-UZ"), ("Salom!", "uz-UZ"), ("rahmat", "uz-UZ"),
                            ("Assalomu alaykum! Nima ichasiz?", "uz-UZ-m"), ("Choy, iltimos.", "uz-UZ"),
                            ("non", "uz-UZ"), ("Non oling.", "uz-UZ")])
    both = warm.collect([tmp_path / "uz"], all_voices=True, speeds=("normal", "slow"))
    assert len(both) == len(texts) * 4
    assert warm.collect([tmp_path / "missing"]) == []


async def test_warm_uz_prepares_then_hits(tmp_path: Path) -> None:
    warm = _script("warm_uz")
    items = warm.collect([_content(tmp_path)])
    async for e in uz_env(tmp_path):
        tokens = warm.Tokens(secret=e.settings.internal_jwt_secret.get_secret_value())
        client = httpx.AsyncClient(transport=e.c._transport, base_url="http://tts")  # type: ignore[attr-defined]
        assert await warm.preflight(client) is None
        first = await warm.warm(items, client, tokens)
        again = await warm.warm(items, client, tokens, concurrency=2)
        assert (first.texts, first.miss, first.hit, first.errors) == (len(items), len(items), 0, {})
        assert (again.miss, again.hit, again.errors) == (0, len(items), {})
        assert len(_files(tmp_path / "store")) == len(items)
        bad = await warm.warm(items[:2], client, warm.Tokens(token="x"))
        assert bad.errors == {"401 INTERNAL_TOKEN_INVALID": 2}
        await client.aclose()
    async for e in uz_env(tmp_path, tts_uz_enabled=False):
        client = httpx.AsyncClient(transport=e.c._transport, base_url="http://tts")  # type: ignore[attr-defined]
        assert "uz: disabled" in str(await warm.preflight(client))
        await client.aclose()
    async for e in uz_env(None):
        client = httpx.AsyncClient(transport=e.c._transport, base_url="http://tts")  # type: ignore[attr-defined]
        assert "uz_store: off" in str(await warm.preflight(client))
        await client.aclose()


async def test_warm_uz_stops_when_store_full(tmp_path: Path) -> None:
    warm = _script("warm_uz")
    items = warm.collect([_content(tmp_path)])
    async for e in uz_env(tmp_path, tts_uz_store_max_mb=1):
        store: AudioStore = e.app.state.uz.store
        store.bytes = store.max_bytes
        tokens = warm.Tokens(secret=e.settings.internal_jwt_secret.get_secret_value())
        client = httpx.AsyncClient(transport=e.c._transport, base_url="http://tts")  # type: ignore[attr-defined]
        report = await warm.warm(items, client, tokens)
        await client.aclose()
        assert report.errors == {"507 STORE_FULL": 1} and report.miss == report.hit == 0


def test_warm_dry_run_and_dispatcher(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    content = _content(tmp_path)
    dispatcher = _script("warm")
    assert dispatcher.main(["--lang", "uz", "--content", str(content), "--dry-run", "--all-voices"]) == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[0])
    assert out["texts"] == 22 and out["by_voice"] == {"uz-UZ": 11, "uz-UZ-m": 11}
    # zh — прежний скрипт с прежними флагами
    assert dispatcher.main(["--lang", "zh", "--content", str(content), "--dry-run"]) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[0])["texts"] == 0
    with pytest.raises(SystemExit):
        dispatcher.main(["--lang", "kk"])
    with pytest.raises(SystemExit):
        _script("warm_uz").Tokens()


def test_engine_factory_names() -> None:
    assert isinstance(create_engine(make_settings(tts_uz_engine="fake")), FakeUzSynthesizer)
    assert create_engine(make_settings(tts_uz_engine="remote")).name == "remote"
    unique = f"t{uuid.uuid4().hex[:8]}"
    module = ModuleType(f"tilhero_tts.uz.{unique}")
    factory: Callable[[Settings], Any] = lambda s: FakeUzSynthesizer(s)  # noqa: E731
    module.create = factory  # type: ignore[attr-defined]
    sys.modules[module.__name__] = module
    try:
        assert isinstance(create_engine(make_settings(tts_uz_engine=unique)), FakeUzSynthesizer)
        module.create = lambda s: object()  # type: ignore[attr-defined]
        with pytest.raises(RuntimeError, match="not a UzSynthesizer"):
            create_engine(make_settings(tts_uz_engine=unique))
    finally:
        del sys.modules[module.__name__]
