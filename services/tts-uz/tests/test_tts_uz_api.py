"""tts-uz на fake-модели (без весов и torch): контракт удалённого движка tts (README tts, «Контракт удалённого
движка»), внутренний JWT (только издатель tts, адресат tts-uz), готовность после загрузки и тестового синтеза (503 до
неё), нормализация текста, два голоса, скорость, длинный текст, очередь и сбои; совместимость с клиентом tts (WAV →
MP3, проба готовности со сверкой модели) — tts и tts-uz в одном процессе."""

from __future__ import annotations

import asyncio
import contextlib
import struct
import threading
from pathlib import Path
from typing import Any

import httpx
import pytest
from conftest import SECRET, Env, make_env, make_settings
from pydantic import ValidationError

from tilhero_common.app import Runtime
from tilhero_tts_uz.engine import FakeEngine
from tilhero_tts_uz.main import build_app
from tilhero_tts_uz.settings import HIFIGAN_COMMIT, SPEECHT5_UZ_COMMIT, Settings, cpu_limit

SALOM = "Oʻqituvchi keldi."


def wav_info(data: bytes) -> tuple[int, int, int, int]:
    """(частота, каналы, бит, байт PCM) WAV-ответа."""
    assert data[:4] == b"RIFF" and data[8:12] == b"WAVE" and data[12:16] == b"fmt "
    fmt, channels, rate, _, _, bits = struct.unpack_from("<HHIIHH", data, 20)
    assert fmt == 1 and data[36:40] == b"data"
    (size,) = struct.unpack_from("<I", data, 40)
    assert size == len(data) - 44
    return rate, channels, bits, size


# ---------------------------------------------------------------- контракт


async def test_contract_wav_with_model_header(env: Env) -> None:
    r = await env.synth(SALOM, "uz-UZ", 1.0)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "audio/wav" and r.headers["cache-control"] == "no-store"
    assert r.headers["x-tts-model"] == env.settings.model_id == "fake-uz.xv-slt-bdl"
    rate, channels, bits, size = wav_info(r.content)
    assert (rate, channels, bits) == (16_000, 1, 16) and size > 1000
    # канон апострофов → ASCII «'» (написание модели), голос и скорость — как в запросе
    assert env.engine.calls[-1] == ("O'qituvchi keldi.", "uz-UZ", 1.0)


async def test_tts_client_accepts_the_wav(env: Env) -> None:
    """Ответ — тот WAV, который tts превращает в MP3 общим путём (частота 16 кГц есть у MP3)."""
    base = pytest.importorskip("tilhero_tts.uz.base")
    r = await env.synth("Salom, doʻstim!", None)
    audio = base.wav_to_audio(r.content)
    assert (audio.kind, audio.rate, audio.channels) == ("pcm16", 16_000, 1)
    mp3 = base.encode_mp3(audio, 64)
    assert len(mp3) > 200 and mp3[0] == 0xFF


@pytest.mark.parametrize("voice", [None, "", "uz-UZ"])
async def test_default_voice(env: Env, voice: str | None) -> None:
    assert (await env.synth("Rahmat", voice)).status_code == 200
    assert env.engine.calls[-1][1] == "uz-UZ"


async def test_two_voices_differ(env: Env) -> None:
    f = await env.synth("Assalomu alaykum!", "uz-UZ")
    m = await env.synth("Assalomu alaykum!", "uz-UZ-m")
    assert f.status_code == m.status_code == 200 and f.content != m.content
    assert [c[1] for c in env.engine.calls[-2:]] == ["uz-UZ", "uz-UZ-m"]
    r = await env.synth("Assalomu alaykum!", "dilnoza")
    assert r.status_code == 422 and r.json()["code"] == "VOICE_UNKNOWN"
    assert r.json()["details"]["voices"] == ["uz-UZ", "uz-UZ-m"]


async def test_slow_speed_is_longer_same_voice(env: Env) -> None:
    normal = await env.synth("Yoʻq, rahmat, men choy ichmayman.", "uz-UZ", 1.0)
    slow = await env.synth("Yoʻq, rahmat, men choy ichmayman.", "uz-UZ", 0.85)
    assert normal.status_code == slow.status_code == 200
    ratio = wav_info(slow.content)[3] / wav_info(normal.content)[3]
    assert 1.15 < ratio < 1.20  # 1 / 0,85 ≈ 1,18: растяжение кадров, высота тона та же (частота fake-тона от голоса)
    assert env.engine.calls[-1][2] == 0.85
    for bad in (0.4, 2.5):
        r = await env.synth("Ha", "uz-UZ", bad)
        assert r.status_code == 422 and r.json()["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("text", ["Привет", "你好 dunyo", "   ", "12 000", "x" * 201])
async def test_text_invalid(env: Env, text: str) -> None:
    r = await env.synth(text, "uz-UZ")
    assert r.status_code == 422 and r.json()["code"] == "TEXT_INVALID", r.text
    assert env.engine.calls[-1][0] == "Salom, do'stim."  # только тестовый синтез загрузки


async def test_body_is_strict(env: Env) -> None:
    r = await env.synth("Salom", "uz-UZ", variant="uz-UZ")
    assert r.status_code == 422 and r.json()["code"] == "VALIDATION_ERROR"


async def test_apostrophes_numbers_and_typography(env: Env) -> None:
    # любой апостроф — тот же текст модели (tts присылает канон, прямой вызов — как получится)
    for variant in ("O'zbekiston", "Oʻzbekiston", "O‘zbekiston", "O`zbekiston"):
        assert (await env.synth(variant, "uz-UZ")).status_code == 200
        assert env.engine.calls[-1][0] == "O'zbekiston"
    await env.synth("Narxi 12 000 soʻm, dars soat 9:30 da, 1991-yil.", "uz-UZ")
    assert env.engine.calls[-1][0] == ("Narxi o'n ikki ming so'm, dars soat to'qqiz o'ttiz da, bir ming to'qqiz yuz "
                                       "to'qson birinchi yil.")
    await env.synth("«Salom» — dedi u… Sanʼat!", "uz-UZ")
    assert env.engine.calls[-1][0] == "Salom, dedi u... San'at!"
    # буква вне словаря модели — её основа, знак — пауза-пробел
    await env.synth("Ayşe va Zoë € keldi", "uz-UZ")
    assert env.engine.calls[-1][0] == "Ayse va Zoe keldi"


async def test_long_text_split_by_sentences_with_pause() -> None:
    async for e in make_env(tts_uz_segment_chars=40, tts_uz_pause_ms=250):
        text = "Bugun havo yaxshi. Biz bozorga boramiz. Keyin choyxonada choy ichamiz, non yeymiz."
        r = await e.synth(text, "uz-UZ")
        assert r.status_code == 200
        parts = [c[0] for c in e.engine.calls[2:]]  # первые два — тестовый синтез загрузки
        # короткие предложения собираются в одну часть, длинное (42 > 40) — по запятой
        assert parts == ["Bugun havo yaxshi. Biz bozorga boramiz.", "Keyin choyxonada choy ichamiz,", "non yeymiz."]
        # длина WAV = части + пауза 250 мс между ними (PCM 16 бит — 2 байта на отсчёт)
        frames = sum(4 + 3 * len(p) for p in parts)
        assert wav_info(r.content)[3] == (frames * FakeEngine.HOP + (len(parts) - 1) * int(16_000 * 0.25)) * 2


async def test_health_ready_has_model_and_voices(env: Env) -> None:
    r = await env.c.get("/health/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "state": "ready", "model": "fake-uz.xv-slt-bdl",
                        "voices": {"uz-UZ": "slt", "uz-UZ-m": "bdl"}, "checks": {"model": "ok"}}
    assert (await env.c.get("/health/live")).json() == {"status": "ok"}


# ---------------------------------------------------------------- доступ


async def test_only_tts_may_call(env: Env) -> None:
    no_token = await env.c.post("/internal/v1/synthesize", json={"text": "Salom", "voice": None})
    assert no_token.status_code == 401
    bff = await env.synth("Salom", "uz-UZ", issuer="telegram-bff")
    assert bff.status_code == 403 and bff.json()["code"] == "CALLER_NOT_ALLOWED"
    wrong_aud = await env.c.post("/internal/v1/synthesize", json={"text": "Salom", "voice": None},
                                 headers=env.h("tts", audience="tts"))
    assert wrong_aud.status_code == 401 and wrong_aud.json()["code"] == "INTERNAL_TOKEN_INVALID"
    assert (await env.synth("Salom", "uz-UZ")).status_code == 200


# ---------------------------------------------------------------- готовность и сбои


class SlowLoad(FakeEngine):
    def __init__(self) -> None:
        super().__init__()
        self.gate = threading.Event()

    def load(self) -> dict[str, object]:
        self.gate.wait(5)
        return super().load()


async def test_not_ready_until_loaded_and_warmed() -> None:
    engine = SlowLoad()
    async for e in make_env(engine, wait=False):
        r = await e.c.get("/health/ready")
        assert r.status_code == 503 and r.json()["state"] == "loading" and r.json()["checks"] == {"model": "loading"}
        assert (await e.c.get("/health/live")).status_code == 200  # процесс жив, модель грузится в фоне
        s = await e.synth("Salom", "uz-UZ")
        assert s.status_code == 503 and s.json()["code"] == "MODEL_NOT_READY"
        assert s.json()["details"] == {"state": "loading"}
        engine.gate.set()
        await e.ready()
        # тестовый синтез — каждым голосом, до готовности
        assert [c[1] for c in engine.calls] == ["uz-UZ", "uz-UZ-m"]
        assert (await e.c.get("/health/ready")).status_code == 200
        assert (await e.synth("Salom", "uz-UZ")).status_code == 200


@pytest.mark.parametrize("stage", ["load", "warmup"])
async def test_load_or_warmup_failure_keeps_service_alive_not_ready(stage: str) -> None:
    engine = FakeEngine()
    if stage == "load":
        engine.load_fail = MemoryError()
    else:
        engine.fail = RuntimeError("bad weights")
    async for e in make_env(engine):
        r = await e.c.get("/health/ready")
        assert r.status_code == 503
        assert r.json()["state"] == "failed" and r.json()["error"] == ("MemoryError" if stage == "load"
                                                                       else "RuntimeError")
        s = await e.synth("Salom", "uz-UZ")
        assert s.status_code == 503 and s.json()["code"] == "MODEL_NOT_READY"


async def test_synthesis_failure_is_500_and_not_sticky(env: Env) -> None:
    env.engine.fail = RuntimeError("runaway")
    r = await env.synth("Salom", "uz-UZ")
    assert r.status_code == 500 and r.json()["code"] == "SYNTHESIS_FAILED"
    env.engine.fail = None
    assert (await env.synth("Salom", "uz-UZ")).status_code == 200


async def test_queue_busy_is_503() -> None:
    async for e in make_env(FakeEngine(delay=0.3), tts_uz_queue_timeout_seconds=0.05):
        a, b = await asyncio.gather(e.synth("Birinchi", "uz-UZ"), e.synth("Ikkinchi", "uz-UZ"))
        assert sorted([a.status_code, b.status_code]) == [200, 503]
        busy = a if a.status_code == 503 else b
        assert busy.json()["code"] == "ENGINE_BUSY"


async def test_queue_slot_held_until_thread_finishes() -> None:
    """Вызывающий ушёл (таймаут tts) — синтез в потоке досчитывается и держит место: второй не стартует параллельно."""
    async for e in make_env(FakeEngine(delay=0.3), tts_uz_queue_timeout_seconds=5):
        first = asyncio.create_task(e.app.state.synth.synthesize("Birinchi", "uz-UZ", 1.0))
        await asyncio.sleep(0.05)
        first.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await first
        started = asyncio.get_running_loop().time()
        r = await e.synth("Ikkinchi", "uz-UZ")
        assert r.status_code == 200 and asyncio.get_running_loop().time() - started >= 0.2
        assert [c[0] for c in e.engine.calls[-2:]] == ["Birinchi", "Ikkinchi"]


# ---------------------------------------------------------------- настройки


def test_model_id_from_commits_and_voices() -> None:
    s = make_settings(tts_uz_engine="speecht5")
    assert (s.tts_uz_speecht5_commit, s.tts_uz_hifigan_commit) == (SPEECHT5_UZ_COMMIT, HIFIGAN_COMMIT)
    assert s.model_id == "speecht5-uz-664ef00.hifigan-bb6f429.xv-slt-bdl"
    assert make_settings(tts_uz_engine="speecht5", tts_uz_voice_xvector="slt-a0508").model_id == s.model_id
    rms = make_settings(tts_uz_engine="speecht5", tts_uz_voice_m_xvector="rms-b0001")
    assert rms.model_id == "speecht5-uz-664ef00.hifigan-bb6f429.xv-slt-rms-b0001"
    # то же значение примет tts (TTS_UZ_MODEL — в ключе кеша и пути хранилища)
    tts = pytest.importorskip("tilhero_tts.settings")
    for model in (s.model_id, rms.model_id):
        assert tts.Settings(env="test", tts_uz_model=model).tts_uz_model == model


def test_expected_model_guard() -> None:
    ok = make_settings(tts_uz_engine="speecht5", tts_uz_model="speecht5-uz-664ef00.hifigan-bb6f429.xv-slt-bdl")
    assert ok.model_id == ok.tts_uz_model
    with pytest.raises(ValidationError, match="does not match"):
        make_settings(tts_uz_engine="speecht5", tts_uz_model="speecht5-uz-664ef00.hifigan-bb6f429.xv-slt-bdl",
                      tts_uz_voice_m_xvector="rms")


@pytest.mark.parametrize("field,value", [("tts_uz_voice_xvector", "dilnoza"), ("tts_uz_voice_m_xvector", "rms-x1"),
                                         ("tts_uz_hifigan_commit", "main"), ("tts_uz_max_text_chars", 401)])
def test_settings_reject(field: str, value: Any) -> None:
    with pytest.raises(ValidationError):
        make_settings(**{field: value})


def test_fake_engine_forbidden_in_prod() -> None:
    with pytest.raises(ValidationError, match="TTS_UZ_ENGINE=fake"):
        Settings(env="prod", internal_jwt_secret="s" * 40, internal_jwt_private_key="k" * 43, tts_uz_engine="fake")


def test_threads_default_to_container_cpus(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TTS_UZ_THREADS", "")
    s = make_settings()
    assert s.tts_uz_threads is None and s.threads == cpu_limit() >= 1
    assert make_settings(tts_uz_threads=2).threads == 2


# ---------------------------------------------------------------- вместе с клиентом tts


async def test_tts_remote_engine_against_tts_uz(tmp_path: Path) -> None:
    """tts (TTS_UZ_ENGINE=remote) вызывает tts-uz в том же процессе: JWT tts → tts-uz, голос uz-UZ-m, медленная
    скорость, WAV → MP3, проба /health/ready со сверкой модели (uz: ok); чужая модель в tts — uz: failed."""
    tts_main = pytest.importorskip("tilhero_tts.main")
    from tilhero_tts.asr import FakeRecognizer
    from tilhero_tts.settings import Settings as TtsSettings
    from tilhero_tts.synth import FakeSynthesizer

    uz_settings = make_settings()
    engine = FakeEngine(uz_settings)
    uz_app = build_app(uz_settings, engine=engine)

    async def tts_env(model: str) -> Any:
        settings = TtsSettings(env="test", internal_jwt_secret=SECRET, tts_engine="fake", asr_engine="fake",
                               tts_uz_enabled=True, tts_uz_engine="remote", tts_uz_model=model,
                               tts_uz_engine_url="http://tts-uz.internal:8119", tts_voice_uz_uz="uz-UZ",
                               tts_voice_uz_uz_m="uz-UZ-m", tts_uz_store_dir=str(tmp_path / model))
        (tmp_path / model).mkdir()
        app = tts_main.build_app(settings, Runtime(settings), synth=FakeSynthesizer(settings),
                                 recognizer=FakeRecognizer(), uz_engine_transport=httpx.ASGITransport(app=uz_app))
        return settings, app

    async with uz_app.router.lifespan_context(uz_app):
        for _ in range(500):
            if uz_app.state.synth.state != "loading":
                break
            await asyncio.sleep(0.01)
        _, app = await tts_env(uz_settings.model_id)
        async with app.router.lifespan_context(app), httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://tts") as c:
            from tilhero_common.internal_auth import HEADER, issue_token
            h = {HEADER: issue_token(SECRET, issuer="telegram-bff", audience="tts", subject="u")}
            r = await c.post("/internal/v1/speech", json={"text": "O'qituvchi keldi.", "variant": "uz-UZ-m",
                                                          "speed": "slow"}, headers=h)
            assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg", r.text
            assert engine.calls[-1] == ("O'qituvchi keldi.", "uz-UZ-m", 0.85)
            assert (await c.get("/health/voices")).json()["uz"] == "ok"
            p = await c.post("/internal/v1/speech/prepare", json={"text": "Rahmat", "variant": "uz-UZ"}, headers=h)
            assert p.status_code == 200 and p.json()["cache"] == "miss"
        _, other = await tts_env("speecht5-uz-0000000.hifigan-0000000.xv-slt-bdl")
        async with other.router.lifespan_context(other), httpx.AsyncClient(
                transport=httpx.ASGITransport(app=other), base_url="http://tts") as c:
            assert (await c.get("/health/voices")).json()["uz"] == "failed"  # модель tts-uz ≠ TTS_UZ_MODEL tts


def test_selfcheck_prints_model_for_tts(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """Проверка образа при сборке (Dockerfile): загрузка и синтез обоими голосами, в лог — TTS_UZ_MODEL для tts."""
    from tilhero_tts_uz import selfcheck

    monkeypatch.setenv("ENV", "test")
    monkeypatch.setenv("TTS_UZ_ENGINE", "fake")
    monkeypatch.setenv("TTS_UZ_VOICE_M_XVECTOR", "rms")
    assert selfcheck.main() == 0
    out = capsys.readouterr().out
    assert "SELFCHECK tts-uz: ok" in out and out.strip().endswith("TTS_UZ_MODEL=fake-uz.xv-slt-rms")
    monkeypatch.setenv("TTS_UZ_ENGINE", "speecht5")
    monkeypatch.setenv("TTS_UZ_MODEL_DIR", "/nonexistent")
    assert selfcheck.main() == 1  # нет весов (или torch) — сборка падает
    assert "SELFCHECK tts-uz: FAILED" in capsys.readouterr().out
